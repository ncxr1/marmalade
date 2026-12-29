// SPDX-License-Identifier: AGPL-3.0-or-later
#include "chat.h"

#include "llama.h"
#include "prompts.h"
#include "research.h"
#include "store.h"

using namespace Qt::StringLiterals;

namespace {

constexpr qsizetype KEEP_STEPS = 2; // how many earlier answers go back to the model with their lookups

QString titleFrom(const QString &text)
{
    const QString title = text.simplified();
    return title.size() <= 50 ? title : title.left(49).trimmed() + u'…';
}

Agent::Steps stepsOf(const QJsonValue &message)
{
    Agent::Steps steps;
    for (const QJsonValue &step : message[u"steps"].toArray())
        steps << step.toObject();
    return steps;
}

QJsonObject need(const Db &db, const QString &chat)
{
    if (const auto found = Store::chat(db, chat))
        return *found;
    throw Problem{404, u"No such conversation"_s};
}

bool isBy(const QJsonValue &message, QStringView role)
{
    return message[u"role"].toString() == role;
}

Agent::Turn prepare(const QString &id, const Stop &stop)
{
    const Now now = State::now();
    if (now.engine.online && now.target.model.isEmpty() && now.settings.outside())
        throw Problem{409, u"Choose a model first, from the list at the top of a chat."_s};
    const Db db = Db::open();
    const auto chat = Store::chat(db, id);
    if (!chat)
        throw Problem{404, u"This chat was deleted."_s};
    const QString space = chat->value(u"project_id"_s).toString();
    const bool finance = chat->value(u"mode"_s) == u"finance"_s, research = chat->value(u"research"_s).toBool();
    Prompts::About about{finance, chat->value(u"place"_s).toString()};
    if (!space.isEmpty()) {
        about.space = Store::space(db, space).value_or(QJsonObject());
        for (const QJsonValue &file : Store::files(db, space))
            about.files << file[u"name"].toString();
    }

    Agent::Turn turn{.target = now.target,
                     .system = Prompts::system(db, now, about, research ? Prompts::Writer : Prompts::Assistant),
                     .tools = Toolbox::available(now.abilities, finance, !about.files.isEmpty()),
                     .setup = {.abilities = now.abilities, .web = now.web, .library = now.library, .space = space, .stop = stop},
                     .rounds = now.settings.number(u"tool_rounds"),
                     .temperature = now.settings[u"temperature"].toDouble(),
                     .context = now.abilities.context,
                     .toolsInText = !now.abilities.tools,
                     .check = finance || research,
                     .isLong = research};
    if (now.engine.thinking.value_or(true))
        turn.thinking = now.abilities.thinking;
    turn.setup.rows = turn.context >= 16384 ? 60 : 25;
    turn.setup.room = Agent::resultRoom(turn.context);

    const QJsonArray messages = chat->value(u"messages"_s).toArray();
    qsizetype replies = std::ranges::count_if(messages, [](const QJsonValue &one) { return isBy(one, u"assistant"); });
    for (const QJsonValue &message : messages) {
        const QString content = message[u"content"].toString();
        const Agent::Steps steps = stepsOf(message);
        const bool own = isBy(message, u"assistant"), recent = own && replies-- <= KEEP_STEPS;
        for (const QJsonObject &one : Agent::past(message[u"role"].toString(), content, steps, recent)) {
            if (!isBy(one, u"assistant")) // its own answers don't count: an address in one may be made up
                turn.setup.seen.unite(Web::links(one[u"content"].toString()));
            turn.history << one;
        }
        if (!own) {
            turn.given << content;
            continue;
        }
        if (recent)
            turn.given += Agent::results(steps);
        turn.said << Figures::Said{content, message[u"figures"][u"missing"].toVariant().toStringList()};
        turn.said += Agent::findings(steps);
    }
    if (research) {
        if (turn.tools.isEmpty())
            throw Problem{409, u"Research needs somewhere to look. Turn on Web or Finance."_s};
        const auto [own, theirs] = Toolbox::forResearch(turn.tools);
        turn.tools = own;
        Researchers crew{Prompts::system(db, now, about, Prompts::Researcher), theirs};
        if (isLocal(now.target.url))
            crew.together = 1; // a model on this device would only get slower with several questions at once
        turn.crew = crew;
    }
    return turn;
}

std::optional<qint64> save(const QString &chat, const Agent::Turn &turn)
{
    QJsonArray steps;
    for (const QJsonObject &step : turn.steps)
        steps << step;
    return Store::addMessage(Db::open(), chat, u"assistant"_s, turn.content, turn.reasoning.trimmed(), steps, turn.checked);
}

/// Keeps what there is of an answer that didn't get to its end.
void saveRest(const QString &chat, const Agent::Turn &turn)
{
    if (turn.content.isEmpty() && turn.steps.isEmpty() && turn.reasoning.isEmpty())
        return;
    try {
        save(chat, turn);
    } catch (const Problem &problem) {
        qWarning("An answer wasn't saved: %s", qPrintable(problem.said));
    }
}

} // namespace

void Chat::take(const QString &chat, const Given &given)
{
    const QString content = given.text(u"content", 1, 200'000);
    const Db db = Db::open();
    const QJsonObject found = need(db, chat);
    const QJsonArray messages = found[u"messages"].toArray();
    bool first = messages.isEmpty();
    if (given.has(u"replaces")) {
        const qint64 id = given.all()[u"replaces"].toInteger();
        const auto old = std::ranges::find_if(messages, [id](const QJsonValue &one) { return one[u"id"].toInteger() == id; });
        if (old == messages.end() || !isBy(*old, u"user"))
            throw Problem{404, u"No such message"_s};
        Store::removeFrom(db, chat, id);
        first = old == messages.begin();
    }
    Store::addMessage(db, chat, u"user"_s, content);
    const QString title = found[u"title"].toString();
    if (first && (title == Store::NEW_CHAT || (!messages.isEmpty() && title == titleFrom(messages.first()[u"content"].toString()))))
        Store::change(db, chat, titleFrom(content));
}

void Chat::again(const QString &chat)
{
    const Db db = Db::open();
    const QJsonArray messages = need(db, chat)[u"messages"].toArray();
    qsizetype last = messages.size() - 1;
    while (last >= 0 && !isBy(messages[last], u"user"))
        --last;
    if (last < 0)
        throw Problem{409, u"There is no question to answer yet"_s};
    if (last + 1 < messages.size())
        Store::removeFrom(db, chat, messages[last + 1][u"id"].toInteger());
}

void Chat::reply(const QString &chat, const Stop &stop, const Agent::Tell &tell)
{
    Agent::Turn turn;
    try {
        const Settings settings = Settings::load();
        if (!settings.outside()) {
            if (State::needsStart(settings, Model::info(State::target(settings)).online)) {
                tell(u"status"_s, {{u"text"_s, u"Loading the model…"_s}});
                Llama::start();
            }
            if (Llama::managed())
                Llama::waitUntilReady(stop);
        }
        turn = prepare(chat, stop);
        tell(u"status"_s, {{u"text"_s, u""_s}});
        Agent::run(turn, [&tell](const QString &name, const QJsonObject &data) {
            Llama::touch();
            tell(name, data);
        });
        const auto id = save(chat, turn);
        tell(u"done"_s, {{u"message_id"_s, id ? QJsonValue(*id) : QJsonValue(QJsonValue::Null)}});
    } catch (const Problem &problem) {
        saveRest(chat, turn);
        tell(u"error"_s, {{u"message"_s, problem.said}});
    } catch (const Stopped &) {
        saveRest(chat, turn);
    }
}
