// SPDX-License-Identifier: AGPL-3.0-or-later
#include "state.h"

#include <QJsonArray>
#include <QUrl>

#include "accounts.h"
#include "box.h"
#include "keys.h"
#include "library.h"
#include "llama.h"
#include "place.h"
#include "secrets.h"

using namespace Qt::StringLiterals;

namespace {

constexpr int ONLINE_CONTEXT = 32768; // for a service that doesn't say. If it is less, it is learned on the way

QJsonValue maybe(const QString &text)
{
    return text.isEmpty() ? QJsonValue(QJsonValue::Null) : QJsonValue(text);
}

template<typename T> QJsonValue maybe(const std::optional<T> &value)
{
    return value ? QJsonValue(*value) : QJsonValue(QJsonValue::Null);
}

/// Where each service's key is sent.
QString homeOf(const QString &service)
{
    if (service == u"firecrawl")
        return Library::HOME.toString();
    for (const Web::Service &one : Web::keyed())
        if (one.id == service)
            return one.home;
    throw Problem{404, u"No such service"_s};
}

QJsonObject shown(const Settings &settings, const EngineInfo &info)
{
    const bool managed = Llama::managed();
    const QString problem = Llama::exitProblem();
    const QString state = info.online ? u"running"_s : managed ? u"loading"_s : problem.isEmpty() ? u"stopped"_s : u"failed"_s;
    return {{u"state"_s, state},
            {u"model"_s, maybe(info.model)},
            {u"error"_s, maybe(state == u"failed" ? problem : settings.outside() ? info.problem : QString())},
            {u"managed"_s, managed},
            {u"context"_s, maybe(info.context)},
            {u"restart"_s, maybe(Llama::restartReason(settings))}};
}

QJsonObject shown(const LocalModel &model, const Settings &settings, const Memory &memory)
{
    const Plan plan = planFor(model, settings, memory);
    const auto fact = [&](auto what) { return model.facts ? QJsonValue(std::invoke(what, *model.facts)) : QJsonValue(QJsonValue::Null); };
    return {{u"file"_s, model.file},
            {u"name"_s, model.name},
            {u"size"_s, model.size},
            {u"context"_s, model.facts ? maybe(model.facts->context) : QJsonValue(QJsonValue::Null)},
            {u"tools"_s, fact(&ModelFacts::tools)},
            {u"thinking"_s, fact(&ModelFacts::thinking)},
            {u"fits"_s, plan.fits},
            {u"summary"_s, plan.summary}};
}

Situation situationNow(const Settings &settings)
{
    const Db db = Db::open();
    Situation now{.model = Llama::chosen(settings),
                  .bank = Accounts::connection(db)[u"kind"] == u"simplefin"_s,
                  .holdings = db.row("SELECT 1 FROM holdings LIMIT 1").has_value(),
                  .box = Box::available()};
    if (now.model)
        now.plan = planFor(*now.model, settings, Llama::memory());
    return now;
}

} // namespace

QJsonObject Abilities::json() const
{
    return {{u"thinking"_s, thinking}, {u"tools"_s, tools},     {u"market_data"_s, marketData}, {u"code_tool"_s, codeTool},
            {u"auto_sync"_s, autoSync}, {u"context"_s, context}, {u"web"_s, web},           {u"library"_s, library}};
}

Target State::target(const Settings &settings)
{
    if (!settings.outside())
        return {Llama::address()};
    const QString url = settings.text(u"engine_url");
    return {url, settings.text(u"engine_model"), Keys::load(url)};
}

QString State::away(const Settings &settings)
{
    const QString url = settings.text(u"engine_url");
    return !settings.outside() || isLocal(url) ? QString() : QUrl(url).host();
}

Now State::now()
{
    Now now{.settings = Settings::load()};
    now.situation = situationNow(now.settings);
    now.target = target(now.settings);
    now.engine = Model::info(now.target);
    now.target.model = now.engine.modelId;
    now.web = Web::services(now.settings, now.target);
    now.library = Library::key();
    now.abilities = abilities(now);
    return now;
}

Abilities State::abilities(const Now &now)
{
    Abilities able;
    // A running engine knows best what its model can do, and else its file does.
    const bool ours = !now.settings.outside();
    const auto &facts = now.situation.model ? now.situation.model->facts : std::nullopt;
    able.tools = now.engine.tools.value_or(!ours || !facts || facts->tools);
    able.thinking = now.settings.on(u"thinking") && now.engine.thinking.value_or(!ours || !facts || facts->thinking);
    able.marketData = now.settings.on(u"market_data");
    able.codeTool = now.settings.on(u"code_tool") && now.situation.box;
    able.autoSync = now.settings.on(u"auto_sync") && now.situation.bank;
    const int planned = ours ? (now.situation.plan ? now.situation.plan->context : 0)
                             : now.settings.number(u"context") ? now.settings.number(u"context") : away(now.settings).isEmpty() ? 0 : ONLINE_CONTEXT;
    const int known = now.engine.online ? now.engine.context.value_or(0) : 0;
    able.context = known ? known : planned ? planned : FINANCE_CONTEXT;
    able.web = !now.web.isEmpty();
    able.library = !now.library.isEmpty();
    return able;
}

QJsonObject State::engine()
{
    const Settings settings = Settings::load();
    return shown(settings, Model::info(target(settings)));
}

bool State::needsStart(const Settings &settings, bool online)
{
    if (settings.outside())
        return false;
    return Llama::managed() ? !Llama::restartReason(settings).isEmpty() : !online;
}

QJsonObject State::hardware()
{
    const Settings settings = Settings::load();
    const QSet<qint64> engine = Llama::processes(settings);
    const auto [free, total] = Hardware::ram();
    QJsonArray cards;
    for (const Card &card : Hardware::cards()) {
        int held = 0;
        for (auto one = card.processes.begin(); one != card.processes.end(); ++one)
            if (engine.contains(one.key()))
                held += one.value();
        cards << QJsonObject{{u"name"_s, card.name}, {u"load"_s, maybe(card.load)}, {u"used"_s, card.used},
                             {u"free"_s, card.free}, {u"total"_s, card.total},      {u"engine"_s, held}};
    }
    const QJsonValue ram = free && total.value_or(0) ? QJsonValue(QJsonObject{{u"used"_s, *total - *free}, {u"free"_s, *free}, {u"total"_s, *total}})
                                                     : QJsonValue(QJsonValue::Null);
    return {{u"ram"_s, ram},
            {u"cards"_s, cards},
            {u"running"_s, !engine.isEmpty()}, // on this computer
            {u"engine_ram"_s, Hardware::resident(engine)},
            {u"away"_s, maybe(away(settings))}};
}

QJsonObject State::everything()
{
    const Now now = State::now();
    const bool outside = now.settings.outside();
    QJsonArray offers, places, searches, models;
    if (outside)
        for (const Offer &offer : now.engine.offers)
            offers << offer.json();
    const Memory memory = Hardware::memory(), room = Llama::memory();
    for (const LocalModel &model : Llama::models())
        models << shown(model, now.settings, room);
    const QString url = now.settings.text(u"engine_url");
    for (const QString &place : now.settings[u"engine_models"].toObject().keys() + Llama::others()) // used before or installed here
        if (place != url && !places.contains(place))
            places << place;
    for (const Web::Service &service : Web::services(now.settings.with({{u"web_search"_s, true}, {u"search_service"_s, u"auto"_s}}), now.target))
        searches << QJsonObject{{u"id"_s, service.id}, {u"name"_s, service.name}};
    QJsonObject keys{{u"firecrawl"_s, !now.library.isEmpty()}};
    for (const Web::Service &service : Web::keyed())
        keys[service.id] = !Keys::load(service.home).isEmpty();
    return {{u"settings"_s, now.settings.all()},
            {u"defaults"_s, Settings().all()},
            {u"abilities"_s, now.abilities.json()},
            {u"notes"_s, notesOn(now.settings, now.situation)},
            {u"engine"_s, shown(now.settings, now.engine)},
            {u"engine_away"_s, maybe(away(now.settings))},
            {u"engine_key"_s, !now.target.key.isEmpty()}, // the key itself is never shown
            {u"engine_model"_s, maybe(outside ? now.target.model : QString())},
            {u"engine_offers"_s, offers},
            {u"engine_places"_s, places},
            {u"engine_build"_s, maybe(Llama::build())},
            {u"model_file"_s, maybe(now.situation.model ? now.situation.model->file : QString())},
            {u"models"_s, models},
            {u"plan"_s, now.situation.plan ? QJsonValue(now.situation.plan->json()) : QJsonValue(QJsonValue::Null)},
            {u"memory"_s, QJsonObject{{u"ram_free"_s, maybe(memory.ramFree)}, {u"ram_total"_s, maybe(memory.ramTotal)},
                                      {u"gpu_free"_s, maybe(memory.gpuFree)}, {u"gpu_total"_s, maybe(memory.gpuTotal)}}},
            {u"data_dir"_s, dataDir().absolutePath()},
            {u"models_dir"_s, Llama::modelsDir()},
            {u"key_place"_s, PHONE ? u"phone"_s : Secrets::usesFile() ? u"file"_s : u"keyring"_s},
            {u"searches"_s, searches},
            {u"keys"_s, keys}};
}

void State::saveKey(const QString &service, const QString &typed)
{
    const QString home = homeOf(service), key = Keys::tidy(typed);
    if (service == u"firecrawl") {
        Library::check(key);
        Keys::save(home, key);
        return;
    }
    for (Web::Service one : Web::keyed())
        if (one.id == service) {
            one.key = key;
            Web::check(one);
        }
    Keys::save(home, key);
    Settings::change({{u"web_search"_s, true}}); // nobody adds a search they don't want used
}

void State::removeKey(const QString &service)
{
    Keys::remove(homeOf(service));
}
