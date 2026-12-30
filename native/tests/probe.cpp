// SPDX-License-Identifier: AGPL-3.0-or-later
#include "engine.h"
#include "probe.h"

#include <QHash>
#include <QJsonDocument>
#include <functional>

#include "agent.h"
#include "calc.h"
#include "categories.h"
#include "figures.h"
#include "files.h"
#include "hours.h"
#include "insights.h"
#include "keys.h"
#include "llama.h"
#include "market.h"
#include "place.h"
#include "portfolio.h"
#include "prompts.h"
#include "query.h"
#include "reader.h"
#include "simplefin.h"
#include "tools.h"
#include "waits.h"
#include "websearch.h"
#include "wire.h"
#include "worth.h"

using namespace Qt::StringLiterals;

namespace {

QStringList texts(const QJsonValue &value)
{
    return value.toVariant().toStringList();
}

QList<QJsonObject> objects(const QJsonValue &value)
{
    QList<QJsonObject> all;
    for (const QJsonValue &one : value.toArray())
        all << one.toObject();
    return all;
}

template<typename T> QJsonValue maybe(const std::optional<T> &value)
{
    return value ? QJsonValue(*value) : QJsonValue(QJsonValue::Null);
}

QJsonObject shown(const Delta &delta)
{
    QJsonArray tools;
    for (const ToolPart &part : delta.tools)
        tools << QJsonObject{{u"index"_s, part.index}, {u"id"_s, part.id}, {u"name"_s, part.name}, {u"arguments"_s, part.arguments}, {u"extra"_s, part.extra}};
    return {{u"content"_s, delta.content}, {u"reasoning"_s, delta.reasoning}, {u"tools"_s, tools},
            {u"cut_off"_s, delta.cutOff},  {u"thought"_s, delta.thought},     {u"source"_s, delta.source}};
}

Delta deltaOf(const QJsonValue &value)
{
    Delta delta{.content = value[u"content"].toString(), .reasoning = value[u"reasoning"].toString()};
    for (const QJsonValue &part : value[u"tools"].toArray())
        delta.tools << ToolPart{part[u"index"].toInt(), part[u"id"].toString(), part[u"name"].toString(), part[u"arguments"].toString(), part[u"extra"].toObject()};
    delta.cutOff = value[u"cut_off"].toBool();
    delta.source = value[u"source"].toString();
    return delta;
}

QJsonObject shown(const SimpleFin::Answer &answer)
{
    QJsonArray accounts;
    for (const SimpleFin::Account &one : answer.accounts) {
        QJsonArray transactions, holdings;
        for (const SimpleFin::Transaction &item : one.transactions)
            transactions << QJsonArray{item.id, item.date, item.amount, item.description, item.pending};
        for (const SimpleFin::Holding &item : one.holdings)
            holdings << QJsonArray{item.symbol, item.name, item.shares, maybe(item.value), maybe(item.costPerShare)};
        accounts << QJsonArray{one.id, one.institution, one.name, one.currency, one.balance, maybe(one.available), one.balanceDate, transactions, holdings};
    }
    return {{u"accounts"_s, accounts}, {u"notices"_s, QJsonArray::fromStringList(answer.notices)}};
}

template<typename T> std::optional<T> number(const QJsonValue &value)
{
    return value.isDouble() ? std::optional(T(value.toDouble())) : std::nullopt;
}

QJsonArray points(const Closes &closes)
{
    QJsonArray all;
    for (const auto &[day, value] : closes)
        all << QJsonArray{day, value};
    return all;
}

QJsonObject shown(const Quote &one)
{
    return {{u"symbol"_s, one.symbol},     {u"name"_s, one.name},   {u"kind"_s, one.kind},   {u"sector"_s, one.sector},
            {u"currency"_s, one.currency}, {u"price"_s, one.price}, {u"previous_close"_s, maybe(one.before)},
            {u"fetched_at"_s, one.fetchedAt}, {u"zone"_s, one.zone}, {u"source"_s, one.source}};
}

QJsonValue shown(const std::optional<ModelFacts> &facts)
{
    if (!facts)
        return QJsonValue::Null;
    return QJsonObject{{u"context"_s, maybe(facts->context)}, {u"layers"_s, maybe(facts->layers)}, {u"kv_bytes_per_token"_s, maybe(facts->bytesPerToken)},
                       {u"tools"_s, facts->tools}, {u"thinking"_s, facts->thinking}};
}

QJsonObject shown(const Card &card)
{
    QJsonObject held;
    for (auto one = card.processes.begin(); one != card.processes.end(); ++one)
        held[QString::number(one.key())] = one.value();
    return {{u"name"_s, card.name}, {u"load"_s, maybe(card.load)}, {u"used"_s, card.used}, {u"total"_s, card.total}, {u"free"_s, card.free}, {u"processes"_s, held}};
}

Memory memoryOf(const QJsonValue &value)
{
    return {number<int>(value[u"ram_free"]), number<int>(value[u"ram_total"]), number<int>(value[u"gpu_free"]), number<int>(value[u"gpu_total"])};
}

/// The settings, the situation and the memory a plan starts from.
struct Given {
    Settings settings;
    Situation situation;
    Memory memory;
    std::optional<int> context; // of the running engine

    explicit Given(const QJsonValue &value)
        : settings(Settings().with(value[u"settings"].toObject())), memory(memoryOf(value[u"memory"])), context(number<int>(value[u"context"]))
    {
        situation.bank = value[u"bank"].toBool();
        situation.holdings = value[u"holdings"].toBool();
        situation.box = value[u"box"].toBool();
        if (const QJsonValue model = value[u"model"]; model.isObject()) {
            situation.model = LocalModel{model[u"file"].toString(), model[u"name"].toString(), model[u"size"].toInteger()};
            if (const QJsonValue facts = model[u"facts"]; facts.isObject())
                situation.model->facts = ModelFacts{number<qint64>(facts[u"context"]), number<qint64>(facts[u"layers"]),
                                                    number<qint64>(facts[u"kv_bytes_per_token"]), facts[u"tools"].toBool(), facts[u"thinking"].toBool()};
        }
        if (const QJsonValue plan = value[u"plan"]; plan.isObject())
            situation.plan = Plan{plan[u"fits"].toBool(), plan[u"device"].toString(), plan[u"gpu_layers"].toInt(), plan[u"context"].toInt(),
                                  plan[u"needed"].toInt(), plan[u"summary"].toString(), plan[u"problem"].toString()};
    }
};

QList<SimpleFin::Account> banksOf(const QJsonValue &value)
{
    QList<SimpleFin::Account> all;
    for (const QJsonValue &one : value.toArray()) {
        SimpleFin::Account account{one[u"id"].toString(), one[u"institution"].toString(), one[u"name"].toString(), one[u"currency"].toString(),
                                   one[u"balance"].toDouble(), number<double>(one[u"available"]), one[u"balance_date"].toString()};
        for (const QJsonValue &item : one[u"transactions"].toArray())
            account.transactions << SimpleFin::Transaction{item[0].toString(), item[1].toString(), item[2].toDouble(), item[3].toString(), item[4].toBool()};
        for (const QJsonValue &item : one[u"holdings"].toArray())
            account.holdings << SimpleFin::Holding{item[0].toString(), item[1].toString(), item[2].toDouble(), number<double>(item[3]), number<double>(item[4])};
        all << account;
    }
    return all;
}

/// What the web is searched with, for these settings and the service at this address.
QList<Web::Service> servicesFor(const QJsonArray &a)
{
    return Web::services(Settings().with(a[0].toObject()), Target{a[1].toString(), u"some"_s, a[2].toString()});
}

/// Every tool there is, whatever the settings say.
Tools allTools()
{
    Abilities able = State::now().abilities;
    able.web = able.library = able.marketData = able.codeTool = true;
    return Toolbox::available(able, true, true);
}

using Piece = std::function<QJsonValue(const QJsonArray &)>;

const QHash<QString, Piece> &pieces()
{
    static const QHash<QString, Piece> all{
        {u"calculate"_s, [](const QJsonArray &a) { return calculate(a[0].toString()); }},
        {u"merchant_of"_s, [](const QJsonArray &a) { return Categories::merchantOf(a[0].toString()); }},
        {u"categorize"_s, [](const QJsonArray &a) { return Categories::guess(a[0].toString(), a[1].toDouble(), a[2].toString()); }},
        {u"unmatched"_s,
         [](const QJsonArray &a) {
             QList<Figures::Said> said;
             for (const QJsonValue &one : a[2].toArray())
                 said << Figures::Said{one[0].toString(), texts(one[1])};
             return QJsonArray::fromStringList(Figures::unmatched(a[0].toString(), texts(a[1]), said));
         }},
        {u"count"_s, [](const QJsonArray &a) { return Figures::count(a[0].toString()); }},
        {u"fit"_s,
         [](const QJsonArray &a) {
             const auto [kept, trimmed] = Agent::fit(objects(a[0]), a[1].toInt());
             QJsonArray list;
             for (const QJsonObject &one : kept)
                 list << one;
             return QJsonArray{list, trimmed};
         }},
        {u"unstuck"_s, [](const QJsonArray &a) { return maybe(Agent::unstuck(a[0].toString())); }},
        {u"find_tool"_s,
         [](const QJsonArray &a) {
             const Tools tools = allTools();
             const Tool *found = Agent::findTool(a[0].toString(), tools);
             return found ? QJsonValue(found->name) : QJsonValue(QJsonValue::Null);
         }},
        {u"query"_s,
         [](const QJsonArray &a) {
             const Table found = query(a[0].toString(), a[1].toBool());
             QJsonArray rows;
             for (const QVariantList &row : found.rows)
                 rows << QJsonArray::fromVariantList(row);
             return QJsonArray{QJsonArray::fromStringList(found.columns), rows, found.more};
         }},
        {u"tool"_s, // name, arguments, addresses seen, space, room, whether prices are looked up
         [](const QJsonArray &a) {
             const Now now = State::now();
             const QStringList seen = texts(a[2]);
             Setup setup{.abilities = now.abilities, .web = now.web, .seen = {seen.begin(), seen.end()}, .library = now.library, .space = a[3].toString()};
             if (a.size() > 4)
                 setup.room = a[4].toInt();
             if (a.size() > 5)
                 setup.abilities.marketData = a[5].toBool();
             const Tools tools = allTools();
             const Tool *tool = Agent::findTool(a[0].toString(), tools);
             if (!tool)
                 throw Problem{404, u"No such tool"_s};
             const QJsonObject args = a[1].toObject();
             const Result result = tool->run(args, setup);
             return QJsonObject{{u"text"_s, result.text}, {u"view"_s, result.view}, {u"label"_s, tool->label(args)}, {u"args"_s, result.args.isEmpty() ? args : result.args},
                                {u"seen"_s, QJsonArray::fromStringList(setup.seen.values())}};
         }},
        {u"schemas"_s, // finance, files
         [](const QJsonArray &a) {
             QJsonArray list;
             for (const Tool &tool : Toolbox::available(State::now().abilities, a[0].toBool(), a[1].toBool()))
                 list << tool.schema();
             return list;
         }},
        {u"prompt"_s, // finance, place, space, files, role
         [](const QJsonArray &a) {
             return Prompts::system(Db::open(), State::now(), {a[0].toBool(), a[1].toString(), a[2].toObject(), texts(a[3])}, Prompts::Role(a[4].toInt()));
         }},
        {u"claim_url"_s, [](const QJsonArray &a) { return SimpleFin::claimUrl(a[0].toString()); }},
        {u"read_bank"_s, [](const QJsonArray &a) { return shown(SimpleFin::read(a[0].toObject(), QDate::fromString(a[1].toString(), Qt::ISODate))); }},
        {u"document"_s,
         [](const QJsonArray &a) {
             const Document found = readDocument(QByteArray::fromBase64(a[0].toString().toLatin1()), a[1].toString());
             return QJsonObject{{u"is"_s, found.is}, {u"text"_s, found.text}, {u"count"_s, found.count}};
         }},
        {u"parse_chunk"_s,
         [](const QJsonArray &a) {
             const auto found = Wire::parseChunk(a[0].toString().toUtf8());
             return found ? QJsonValue(shown(*found)) : QJsonValue(QJsonValue::Null);
         }},
        {u"read"_s, // names, deltas, whether that is all
         [](const QJsonArray &a) {
             const QStringList names = texts(a[0]);
             Reader reader({names.begin(), names.end()});
             QJsonArray list;
             const auto keep = [&list](const QList<Delta> &some) {
                 for (const Delta &one : some)
                     list << shown(one);
             };
             for (const QJsonValue &one : a[1].toArray())
                 keep(reader.read(deltaOf(one)));
             if (a[2].toBool())
                 keep(reader.end());
             return list;
         }},
        {u"written_calls"_s,
         [](const QJsonArray &a) {
             const QStringList names = texts(a[1]);
             return shown(Delta{.tools = Wire::writtenCalls(a[0].toString(), {names.begin(), names.end()})}).value(u"tools");
         }},
        {u"parse_models"_s,
         [](const QJsonArray &a) {
             QJsonArray list;
             for (const Offer &one : Model::parseModels(a[0]))
                 list << one.json();
             return list;
         }},
        {u"yahoo_symbol"_s, [](const QJsonArray &a) { return Market::yahooSymbol(a[0].toString(), a[1].toString()); }},
        {u"quotes"_s,
         [](const QJsonArray &a) {
             QJsonObject all;
             for (const Quote &one : Market::quotes(Db::open(), texts(a[0]), a[1].toBool()))
                 all[one.symbol] = shown(one);
             return all;
         }},
        {u"history"_s,
         [](const QJsonArray &a) {
             QJsonObject all;
             const QHash<QString, Closes> found = Market::history(Db::open(), texts(a[0]), a[1].toInt());
             for (auto one = found.begin(); one != found.end(); ++one)
                 all[one.key()] = points(one.value());
             return all;
         }},
        {u"details"_s, [](const QJsonArray &a) { return Market::details(a[0].toString()).json(); }},
        {u"due"_s, [](const QJsonArray &a) { return Hours::due(a[0].toString(), a[1].toString(), a[2].toString()); }},
        {u"is_open"_s, [](const QJsonArray &a) { return maybe(Hours::isOpen(a[0].toString())); }},
        {u"portfolio"_s, [](const QJsonArray &a) { return Portfolio::whole(Db::open(), a[0].toBool(), a[1].toBool()).json(); }},
        {u"performance"_s,
         [](const QJsonArray &a) {
             const auto found = Portfolio::performance(Db::open(), number<int>(a[0]));
             return found ? QJsonValue(found->json()) : QJsonValue(QJsonValue::Null);
         }},
        {u"totals"_s, [](const QJsonArray &a) { return Insights::totals(Db::open(), a[0].toBool()).json(); }},
        {u"net_worth_history"_s, [](const QJsonArray &a) { return Insights::netWorthHistory(Db::open(), a[0].toBool()); }},
        {u"current_accounts"_s,
         [](const QJsonArray &a) {
             QJsonArray all;
             for (const Account &one : Worth::accounts(Db::open(), a[0].toBool(), a[1].toBool()))
                 all << one.json();
             return all;
         }},
        {u"model_facts"_s, [](const QJsonArray &a) { return shown(modelFacts(a[0].toString())); }},
        {u"plan"_s,
         [](const QJsonArray &a) {
             const Given given(a[0]);
             return planFor(*given.situation.model, given.settings, given.memory).json();
         }},
        {u"notes"_s,
         [](const QJsonArray &a) {
             const Given given(a[0]);
             return notesOn(given.settings, given.situation);
         }},
        {u"abilities"_s,
         [](const QJsonArray &a) {
             const Given given(a[0]);
             Now now{.settings = given.settings, .situation = given.situation};
             now.engine.online = given.context.has_value();
             now.engine.context = given.context;
             return State::abilities(now).json();
         }},
        {u"cards"_s,
         [](const QJsonArray &a) {
             QJsonArray all;
             for (const Card &one : Hardware::readReport(a[0].toString().toUtf8()))
                 all << shown(one);
             return all;
         }},
        {u"running"_s,
         [](const QJsonArray &) {
             const auto now = Llama::running();
             return now ? QJsonValue(QJsonArray{now->model, now->process}) : QJsonValue(QJsonValue::Null);
         }},
        {u"stop"_s,
         [](const QJsonArray &) {
             Llama::stop();
             return true;
         }},
        {u"stop_if_idle"_s, [](const QJsonArray &a) { return Llama::stopIfIdle(a[0].toInt()); }},
        {u"pretend"_s, // the computer, the day, the engine's address and how long a minute is
         [](const QJsonArray &a) {
             Hardware::pretend = {.memory = memoryOf(a[0][u"memory"])};
             if (const QJsonValue ram = a[0][u"ram"]; ram.isArray())
                 Hardware::pretend.ram = std::pair{ram[0].toInt(), ram[1].toInt()};
             if (const QJsonValue cards = a[0][u"cards"]; cards.isArray()) {
                 Hardware::pretend.cards.emplace();
                 for (const QJsonValue &one : cards.toArray()) {
                     Card card{one[u"name"].toString(), number<int>(one[u"load"]), one[u"used"].toInt(), one[u"total"].toInt(), one[u"free"].toInt()};
                     const QJsonObject held = one[u"processes"].toObject();
                     for (auto process = held.begin(); process != held.end(); ++process)
                         card.processes[process.key().toLongLong()] = process.value().toInt();
                     *Hardware::pretend.cards << card;
                 }
             }
             Waits::today = QDate::fromString(a[0][u"today"].toString(), Qt::ISODate);
             Waits::minute = a[0][u"minute"].toDouble();
             qputenv("MARMALADE_ENGINE_URL", a[0][u"engine"].toString().toUtf8());
             return true;
         }},
        {u"waits"_s, // as in waits.h
         [](const QJsonArray &a) {
             const auto list = [](const QJsonValue &some) {
                 QList<double> all;
                 for (const QJsonValue &one : some.toArray())
                     all << one.toDouble();
                 return all;
             };
             Waits::model = list(a[0]);
             Waits::search = list(a[1]);
             Waits::sync = a[2].toDouble();
             Waits::query = a[3].toDouble();
             return true;
         }},
        {u"chores"_s,
         [](const QJsonArray &) {
             const Db db = Db::open();
             Accounts::sortAgain(db);
             return Accounts::due(db);
         }},
        {u"alerts"_s, [](const QJsonArray &) -> QJsonValue {
             QJsonArray all;
             for (const Alert &one : Engine::check())
                 all << QJsonArray{one.title, one.text};
             return all;
         }},
        {u"day"_s, // recurring, months, budgets and notices as on some day
         [](const QJsonArray &a) {
             const Db db = Db::open();
             const QDate day = QDate::fromString(a[0].toString(), Qt::ISODate);
             QJsonArray bills, months, budgets;
             for (const Insights::Recurring &one : Insights::recurring(db, day))
                 bills << one.json();
             for (const Insights::Month &one : Insights::months(db, 13, day))
                 months << one.json();
             for (const Insights::Budget &one : Insights::budgets(db, day))
                 budgets << one.json();
             return QJsonObject{{u"recurring"_s, bills}, {u"months"_s, months}, {u"notices"_s, Insights::notices(db, day)},
                                {u"pace"_s, Insights::pace(db, day).json()}, {u"cash"_s, Insights::cashHistory(db, day)},
                                {u"budgets"_s, budgets}};
         }},
        {u"save"_s, // what a bank sent, and the day it did
         [](const QJsonArray &a) {
             const Db db = Db::open();
             const QJsonValue there = Accounts::connection(db);
             const qint64 link = there.isObject() ? db.row("SELECT id FROM connections")->value(u"id"_s).toInteger() : Accounts::addConnection(db, u"simplefin"_s);
             Accounts::save(db, link, banksOf(a[0]), QDate::fromString(a[1].toString(), Qt::ISODate));
             Accounts::markTransfers(db);
             return true;
         }},
        {u"month"_s,
         [](const QJsonArray &a) {
             const QDate day = QDate::fromString(a[0].toString(), Qt::ISODate);
             return QJsonArray{Insights::monthStart(day, a[1].toInt()).toString(Qt::ISODate), Insights::monthEnd(day).toString(Qt::ISODate)};
         }},
        {u"file"_s, // its name and what is in it
         [](const QJsonArray &a) { return QJsonArray{Files::tidy(a[0].toString()), Files::read(a[0].toString(), QByteArray::fromBase64(a[1].toString().toLatin1()))}; }},
        {u"save_key"_s,
         [](const QJsonArray &a) {
             Keys::save(a[0].toString(), a[1].toString());
             return true;
         }},
        {u"load_key"_s,
         [](const QJsonArray &a) {
             const QString key = Keys::load(a[0].toString());
             return key.isEmpty() ? QJsonValue(QJsonValue::Null) : QJsonValue(key);
         }},
        {u"remove_key"_s,
         [](const QJsonArray &a) {
             Keys::remove(a[0].toString());
             return true;
         }},
        {u"services"_s, // settings, the model's address and its key
         [](const QJsonArray &a) {
             QJsonArray all;
             for (const Web::Service &one : servicesFor(a))
                 all << one.id;
             return all;
         }},
        {u"search"_s, // the same, then the question and maybe the one service to ask
         [](const QJsonArray &a) {
             QList<Web::Service> with = servicesFor(a);
             if (const QString only = a[4].toString(); !only.isEmpty())
                 with.removeIf([&only](const Web::Service &one) { return one.id != only; });
             const auto [found, by] = Web::search(with, a[3].toString(), {});
             QJsonArray all;
             for (const Web::Found &one : found)
                 all << QJsonObject{{u"title"_s, one.title}, {u"url"_s, one.url}, {u"text"_s, one.text}, {u"date"_s, one.date}};
             return QJsonArray{all, by};
         }},
        {u"links"_s, [](const QJsonArray &a) { return QJsonArray::fromStringList(Web::links(a[0].toString()).values()); }},
        {u"site"_s, [](const QJsonArray &a) { return Web::site(a[0].toString()); }},
        {u"short_links"_s, // shortened, shortened again and put back
         [](const QJsonArray &a) {
             Web::ShortLinks names;
             const QString sent = names.shorten(a[0].toString()), again = names.shorten(a[0].toString());
             return QJsonArray{sent, again, names.restore(sent)};
         }},
    };
    return all;
}

} // namespace

QByteArray probe(const QString &name, const QByteArray &given)
{
    QJsonObject answer;
    try {
        answer[u"value"] = pieces().value(name)(QJsonDocument::fromJson(given).array());
    } catch (const Problem &problem) {
        answer[u"error"] = problem.said;
    }
    return QJsonDocument(answer).toJson(QJsonDocument::Compact);
}
