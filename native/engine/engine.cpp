// SPDX-License-Identifier: AGPL-3.0-or-later
#include "engine.h"

#include <QJsonArray>
#include <QJsonDocument>
#include <QRegularExpression>
#include <functional>
#include <thread>

#include "accounts.h"
#include "categories.h"
#include "chat.h"
#include "files.h"
#include "given.h"
#include "helper.h"
#include "imports.h"
#include "insights.h"
#include "keys.h"
#include "llama.h"
#include "market.h"
#include "place.h"
#include "portfolio.h"
#include "problem.h"
#include "programs.h"
#include "sample.h"
#include "state.h"
#include "store.h"

using namespace Qt::StringLiterals;

namespace {

using Parts = QStringList; // what stood in the gaps of the path

struct Route {
    QString method;
    QRegularExpression path;
    int status;
    std::function<QJsonValue(const Ask &, const Parts &)> answer;
};

const QStringList MODES{u"chat"_s, u"finance"_s};
const QStringList PLACES{u""_s, u"money"_s, u"portfolio"_s};

void needSpace(const Db &db, const QString &id)
{
    if (!id.isEmpty() && !Store::space(db, id))
        throw Problem{404, u"No such space"_s};
}

QJsonValue newChat(const Ask &ask, const Parts &)
{
    const Given given(ask.body);
    const QString space = given.has(u"project_id") ? given.text(u"project_id") : QString();
    const Db db = Db::open();
    if (given.has(u"project_id") && !Store::space(db, space))
        throw Problem{404, u"No such space"_s};
    return Store::create(db, given.word(u"mode", MODES), given.word(u"place", PLACES), space, given.on(u"research"));
}

QJsonValue oneChat(const Ask &, const Parts &parts)
{
    if (const auto found = Store::chat(Db::open(), parts[0]))
        return *found;
    throw Problem{404, u"No such conversation"_s};
}

QJsonValue changeChat(const Ask &ask, const Parts &parts)
{
    const Given given(ask.body);
    QVariant title, mode, research;
    if (given.has(u"title"))
        if (const QString typed = given.text(u"title", 1, 200).trimmed(); !typed.isEmpty())
            title = typed;
    if (given.has(u"mode"))
        mode = given.word(u"mode", MODES);
    if (given.has(u"research"))
        research = given.on(u"research");
    const Db db = Db::open();
    if (given.has(u"project_id"))
        needSpace(db, given.text(u"project_id"));
    Store::change(db, parts[0], title, mode, research);
    if (given.has(u"project_id")) {
        const QString space = given.text(u"project_id");
        Store::move(db, parts[0], space);
    }
    auto found = Store::chat(db, parts[0]);
    if (!found)
        throw Problem{404, u"No such conversation"_s};
    found->remove(u"messages"_s);
    return *found;
}

QString spaceName(const QString &typed)
{
    const QString name = typed.simplified();
    if (name.isEmpty())
        throw Problem{422, u"A space needs a name."_s};
    return name;
}

QJsonValue newSpace(const Ask &ask, const Parts &)
{
    const QJsonObject space{{u"id"_s, newId()},
                            {u"name"_s, spaceName(Given(ask.body).text(u"name", 1, 100))},
                            {u"instructions"_s, u""_s},
                            {u"created_at"_s, stamp()}};
    Db::open().run("INSERT INTO projects (id, name, instructions, created_at) VALUES (?, ?, ?, ?)",
                   {space[u"id"].toString(), space[u"name"].toString(), u""_s, space[u"created_at"].toString()});
    return space;
}

QJsonValue changeSpace(const Ask &ask, const Parts &parts)
{
    const Given given(ask.body);
    QVariant name, instructions;
    if (given.has(u"name"))
        name = spaceName(given.text(u"name", 1, 100));
    if (given.has(u"instructions"))
        instructions = given.text(u"instructions", 0, 8000);
    const Db db = Db::open();
    db.run("UPDATE projects SET name = coalesce(?, name), instructions = coalesce(?, instructions) WHERE id = ?",
           {name, instructions, parts[0]});
    if (const auto found = Store::space(db, parts[0]))
        return *found;
    throw Problem{404, u"No such space"_s};
}

QJsonValue gone(bool was, const QString &what)
{
    if (!was)
        throw Problem{404, u"No such %1"_s.arg(what)};
    return {};
}

/// The name of a file that was sent, once it is sure that it isn't too large.
QString nameOf(const Ask &ask)
{
    const QString name = Files::tidy(QUrl::fromPercentEncoding(ask.headers.value("x-file-name")));
    if (name.isEmpty())
        throw Problem{422, u"The file needs a name."_s};
    if (ask.body.size() > Engine::LARGEST_FILE)
        throw Problem{413, u"%1 is over %2 MB."_s.arg(name).arg(Engine::LARGEST_FILE / 1024 / 1024)};
    return name;
}

QJsonValue addFile(const Ask &ask, const Parts &parts)
{
    const QString name = nameOf(ask);
    const Db db = Db::open();
    needSpace(db, parts[0]);
    return Files::add(db, parts[0], name, ask.body.size(), Files::read(name, ask.body));
}

QJsonValue connectBank(const Ask &ask, const Parts &)
{
    Accounts::connectBank(Given(ask.body).text(u"token", 1, 4000));
    try {
        return Accounts::sync(true);
    } catch (const SimpleFin::Trouble &) { // the bank stays connected and the problem is on the connection
        return Accounts::connection(Db::open());
    }
}

QJsonValue changeTransaction(const Ask &ask, const Parts &parts)
{
    const Given given(ask.body);
    const QString category = given.text(u"category");
    if (!Categories::all().contains(category))
        throw Problem{422, u"No such category"_s};
    if (const auto changed = Accounts::setCategory(Db::open(), parts[0].toLongLong(), category, given.on(u"every")))
        return QJsonObject{{u"changed"_s, *changed}};
    throw Problem{404, u"No such transaction"_s};
}

QJsonValue loadSample(const Ask &, const Parts &)
{
    const Db db = Db::open();
    if (Accounts::connection(db).isObject())
        throw Problem{409, u"There are already accounts here."_s};
    Sample::load(db);
    return QJsonObject{{u"loaded"_s, true}};
}

QJsonValue wholePortfolio(const Ask &ask, const Parts &)
{
    const bool live = Settings::load().on(u"market_data"), fresh = ask.query.queryItemValue(u"refresh"_s) == u"true";
    const Db db = Db::open();
    return QJsonObject{{u"portfolio"_s, Portfolio::whole(db, live, fresh).json()},
                       {u"typed"_s, Portfolio::typed(db)},
                       {u"market_data"_s, live},
                       {u"connection"_s, Accounts::connection(db)}};
}

void needMarket()
{
    if (!Settings::load().on(u"market_data"))
        throw Problem{409, u"Market data is off."_s};
}

QString symbolIn(const Ask &ask)
{
    needMarket();
    const auto item = [&ask](const QString &name) { return ask.query.queryItemValue(name, QUrl::FullyDecoded); };
    return Market::yahooSymbol(item(u"symbol"_s), item(u"kind"_s));
}

/// The days in the period that was asked for.
std::optional<int> daysIn(const Ask &ask, const QString &otherwise, std::optional<int> (*days)(const QString &))
{
    const QString asked = ask.query.queryItemValue(u"period"_s), period = asked.isEmpty() ? otherwise : asked;
    if (period == u"all")
        return std::nullopt;
    if (const auto found = days(period))
        return found;
    throw Problem{422, u"No such period"_s};
}

QJsonValue pastPrices(const Ask &ask, const Parts &)
{
    const auto days = daysIn(ask, u"1y"_s, Market::daysIn);
    const QString symbol = symbolIn(ask);
    QJsonArray points;
    for (const auto &[day, close] : Market::history(Db::open(), {symbol}, days.value_or(Market::ranges().last().days)).value(symbol))
        points << QJsonObject{{u"date"_s, day}, {u"value"_s, close}};
    return points;
}

QJsonValue performance(const Ask &ask, const Parts &)
{
    needMarket();
    const auto found = Portfolio::performance(Db::open(), daysIn(ask, u"all"_s, Portfolio::daysIn));
    return found ? QJsonValue(found->json()) : QJsonValue(QJsonValue::Null);
}

const QList<Route> &routes()
{
    static const auto route = [](const QString &method, const QString &path, auto answer, int status = 200) {
        QString pattern = path;
        pattern.replace(u"*"_s, u"([^/]+)"_s);
        return Route{method, QRegularExpression(u'^' + pattern + u'$'), status, answer};
    };
    static const QList<Route> all{
        route(u"GET"_s, u"/api/health"_s, [](auto &, auto &) { return QJsonObject{{u"status"_s, u"ok"_s}}; }),

        route(u"GET"_s, u"/api/conversations"_s,
              [](const Ask &ask, auto &) {
                  return Store::list(Db::open(), ask.query.queryItemValue(u"search"_s, QUrl::FullyDecoded).trimmed());
              }),
        route(u"POST"_s, u"/api/conversations"_s, newChat, 201),
        route(u"GET"_s, u"/api/conversations/*"_s, oneChat),
        route(u"PATCH"_s, u"/api/conversations/*"_s, changeChat),
        route(u"DELETE"_s, u"/api/conversations/*"_s,
              [](auto &, const Parts &parts) { return gone(Store::remove(Db::open(), parts[0]), u"conversation"_s); }, 204),

        route(u"GET"_s, u"/api/projects"_s, [](auto &, auto &) { return Store::spaces(Db::open()); }),
        route(u"POST"_s, u"/api/projects"_s, newSpace, 201),
        route(u"PATCH"_s, u"/api/projects/*"_s, changeSpace),
        route(u"DELETE"_s, u"/api/projects/*"_s, // its files go with it, its chats stay
              [](auto &, const Parts &parts) {
                  return gone(Db::open().run("DELETE FROM projects WHERE id = ?", {parts[0]}) > 0, u"space"_s);
              }, 204),
        route(u"GET"_s, u"/api/projects/*/files"_s,
              [](auto &, const Parts &parts) { return Store::files(Db::open(), parts[0]); }),
        route(u"DELETE"_s, u"/api/projects/*/files/*"_s,
              [](auto &, const Parts &parts) {
                  return gone(Db::open().run("DELETE FROM files WHERE id = ? AND project_id = ?", {parts[1].toLongLong(), parts[0]}) > 0,
                              u"file"_s);
              }, 204),
        route(u"POST"_s, u"/api/projects/*/files"_s, addFile, 201),

        route(u"POST"_s, u"/api/conversations/*/messages"_s,
              [](const Ask &ask, const Parts &parts) {
                  Chat::take(parts[0], Given(ask.body));
                  return QJsonValue();
              }),
        route(u"POST"_s, u"/api/conversations/*/retry"_s,
              [](auto &, const Parts &parts) {
                  Chat::again(parts[0]);
                  return QJsonValue();
              }),

        route(u"GET"_s, u"/api/settings"_s, [](auto &, auto &) { return State::everything(); }),
        route(u"PATCH"_s, u"/api/settings"_s,
              [](const Ask &ask, auto &) {
                  if (Settings::change(Given(ask.body).all()).outside())
                      Llama::stop(); // only one engine at a time
                  return State::everything();
              }),
        route(u"GET"_s, u"/api/engine"_s, [](auto &, auto &) { return State::engine(); }),
        route(u"GET"_s, u"/api/hardware"_s, [](auto &, auto &) { return State::hardware(); }),
        route(u"POST"_s, u"/api/engine/models/open"_s,
              [](auto &, auto &) {
                  Llama::openModelsDir();
                  return QJsonValue();
              }, 204),
        route(u"POST"_s, u"/api/engine/start"_s,
              [](const Ask &ask, auto &) {
                  const Given given(ask.body);
                  return Llama::start(given.has(u"model_file") ? given.text(u"model_file") : QString()).json();
              }, 202),
        route(u"POST"_s, u"/api/engine/stop"_s,
              [](auto &, auto &) {
                  if (!Llama::managed())
                      throw Problem{409, u"Marmalade didn't start this engine, so it won't stop it. Stop it where you started it."_s};
                  Llama::stop();
                  return QJsonObject{{u"stopped"_s, true}};
              }, 202),
        route(u"PUT"_s, u"/api/engine/key"_s, // for the address that is set
              [](const Ask &ask, auto &) {
                  Keys::save(Settings::load().text(u"engine_url"), Given(ask.body).text(u"key"));
                  return State::everything();
              }),
        route(u"DELETE"_s, u"/api/engine/key"_s,
              [](auto &, auto &) {
                  Keys::remove(Settings::load().text(u"engine_url"));
                  return State::everything();
              }),
        route(u"PUT"_s, u"/api/keys/*"_s,
              [](const Ask &ask, const Parts &parts) {
                  State::saveKey(parts[0], Given(ask.body).text(u"key"));
                  return State::everything();
              }),
        route(u"DELETE"_s, u"/api/keys/*"_s,
              [](auto &, const Parts &parts) {
                  State::removeKey(parts[0]);
                  return State::everything();
              }),

        route(u"GET"_s, u"/api/money"_s, [](auto &, auto &) { return Insights::overview(Db::open()); }),
        route(u"GET"_s, u"/api/money/transactions"_s,
              [](const Ask &ask, auto &) { return Insights::transactions(Db::open(), ask.query); }),
        route(u"PATCH"_s, u"/api/money/transactions/*"_s, changeTransaction),
        route(u"POST"_s, u"/api/money/accounts"_s,
              [](const Ask &ask, auto &) {
                  const Db db = Db::open();
                  return QJsonObject{{u"id"_s, Accounts::add(db, Given(ask.body), Insights::mainCurrency(Accounts::list(db)))}};
              }, 201),
        route(u"PATCH"_s, u"/api/money/accounts/*"_s,
              [](const Ask &ask, const Parts &parts) {
                  Accounts::change(Db::open(), parts[0].toLongLong(), Given(ask.body));
                  return QJsonObject{{u"changed"_s, true}};
              }),
        route(u"DELETE"_s, u"/api/money/accounts/*"_s,
              [](auto &, const Parts &parts) {
                  return gone(Accounts::remove(Db::open(), parts[0].toLongLong()), u"account added by hand"_s);
              }, 204),
        route(u"POST"_s, u"/api/money/imports"_s, [](const Ask &ask, auto &) { return Imports::open(Db::open(), nameOf(ask), ask.body); }),
        route(u"POST"_s, u"/api/money/imports/*/look"_s,
              [](const Ask &ask, const Parts &parts) { return Imports::look(Db::open(), parts[0], Given(ask.body)); }),
        route(u"POST"_s, u"/api/money/imports/*/save"_s,
              [](const Ask &ask, const Parts &parts) { return Imports::save(Db::open(), parts[0], Given(ask.body)); }),
        route(u"PUT"_s, u"/api/money/bills"_s,
              [](const Ask &ask, auto &) {
                  Insights::setBill(Db::open(), Given(ask.body));
                  return QJsonObject{{u"changed"_s, true}};
              }),
        route(u"GET"_s, u"/api/money/payees"_s, [](auto &, auto &) { return Insights::payees(Db::open()); }),
        route(u"PUT"_s, u"/api/money/budgets"_s,
              [](const Ask &ask, auto &) {
                  Insights::setBudget(Db::open(), Given(ask.body));
                  return QJsonObject{{u"changed"_s, true}};
              }),
        route(u"POST"_s, u"/api/money/connect"_s, connectBank),
        route(u"POST"_s, u"/api/money/sync"_s, [](auto &, auto &) { return Accounts::sync(); }),
        route(u"POST"_s, u"/api/money/sample"_s, loadSample, 201),
        route(u"DELETE"_s, u"/api/money/connection"_s,
              [](auto &, auto &) {
                  Accounts::disconnect();
                  return QJsonValue();
              }, 204),

        route(u"GET"_s, u"/api/portfolio"_s, wholePortfolio),
        route(u"GET"_s, u"/api/portfolio/details"_s, // for the window that opens when a holding is clicked
              [](const Ask &ask, auto &) { return Market::details(symbolIn(ask)).json(); }),
        route(u"GET"_s, u"/api/portfolio/prices"_s, pastPrices),
        route(u"GET"_s, u"/api/portfolio/performance"_s, performance),
        route(u"POST"_s, u"/api/portfolio/holdings"_s,
              [](const Ask &ask, auto &) {
                  return QJsonObject{{u"id"_s, Portfolio::add(Db::open(), Given(ask.body), Settings::load().on(u"market_data"))}};
              }, 201),
        route(u"DELETE"_s, u"/api/portfolio/holdings/*"_s,
              [](auto &, const Parts &parts) { return gone(Portfolio::remove(Db::open(), parts[0].toLongLong()), u"holding"_s); }, 204),
    };
    return all;
}

QByteArray json(const QJsonValue &value)
{
    if (value.isArray())
        return QJsonDocument(value.toArray()).toJson(QJsonDocument::Compact);
    if (value.isObject())
        return QJsonDocument(value.toObject()).toJson(QJsonDocument::Compact);
    return "null";
}

void syncIfDue(const Stop &stop)
{
    try {
        if (Settings::load().on(u"auto_sync") && Accounts::due(Db::open()))
            Accounts::sync(false, stop);
    } catch (const Problem &problem) {
        qWarning("The daily sync did not run: %s", qPrintable(problem.said));
    }
}

/// What the settings ask to happen by itself: the daily sync, stopping an idle engine and starting one when the app
/// opens. And once at the start the sorting of saved payments: its rules improve between versions.
void doChores(const Stop &stop)
{
    try {
        Accounts::sortAgain(Db::open());
    } catch (const Problem &problem) {
        qWarning("Saved payments were not sorted again: %s", qPrintable(problem.said));
    }
    stop.wait(2);
    try {
        if (const Settings settings = Settings::load(); settings.on(u"start_on_open") && !settings.outside())
            Llama::start();
    } catch (const Problem &problem) {
        qWarning("The engine was not started: %s", qPrintable(problem.said));
    }
    for (;; stop.wait(60)) {
        Llama::stopIfIdle(Settings::load().number(u"stop_when_idle"));
        Helper::rest();
        syncIfDue(stop);
    }
}

struct Chores {
    Stop stop;
    std::thread thread;
};
std::unique_ptr<Chores> chores;

} // namespace

QString Engine::chatToAnswer(const QString &method, const QString &path)
{
    static const QRegularExpression asking(u"^/api/conversations/([^/]+)/(?:messages|retry)$"_s);
    return method == u"POST" ? asking.match(path).captured(1) : QString();
}

void Engine::write(const QString &chat, const Stop &stop, const std::function<void(const QString &, const QJsonObject &)> &tell)
{
    pretend.write ? pretend.write(stop, tell) : Chat::reply(chat, stop, tell);
}

void Engine::begin()
{
    if (pretend.answer)
        return;
    chores = std::make_unique<Chores>();
    chores->thread = std::thread([stop = chores->stop] {
        try {
            doChores(stop);
        } catch (const Stopped &) {
        }
    });
}

void Engine::end()
{
    if (!chores)
        return;
    Programs::closing = true;
    chores->stop.now();
    Llama::stop(); // an engine Marmalade started goes away with Marmalade
    Helper::end();
    chores->thread.join();
    chores.reset();
}

QList<Alert> Engine::check()
{
    syncIfDue({});
    try {
        return Alerts::fresh(Db::open());
    } catch (const Problem &problem) {
        qWarning("The budgets were not looked at: %s", qPrintable(problem.said));
        return {};
    }
}

bool Engine::knows(const QString &method, const QString &path)
{
    return std::ranges::any_of(routes(), [&](const Route &one) { return one.method == method && one.path.match(path).hasMatch(); });
}

Reply Engine::answer(const Ask &ask)
{
    if (pretend.answer)
        return pretend.answer(ask);
    const auto refuse = [](int status, const QString &said) { return Reply{status, json(QJsonObject{{u"detail"_s, said}})}; };
    try {
        for (const Route &one : routes()) {
            if (one.method != ask.method)
                continue;
            if (const auto match = one.path.match(ask.path); match.hasMatch()) {
                const QJsonValue answer = one.answer(ask, match.capturedTexts().mid(1));
                return {one.status, one.status == 204 ? QByteArray() : json(answer)};
            }
        }
        return refuse(404, u"Not Found"_s);
    } catch (const Problem &problem) {
        return refuse(problem.status, problem.said);
    } catch (const Stopped &) {
        return refuse(503, u"Marmalade is closing."_s);
    }
}
