// SPDX-License-Identifier: AGPL-3.0-or-later
#include "agent.h"

#include <QJsonDocument>
#include <QMap>
#include <QRegularExpression>
#include <QScopeGuard>
#include <algorithm>

#include "place.h"

using namespace Qt::StringLiterals;

namespace Agent {
namespace {

const QString ANSWER_NOW = u"Answer my question now, using only the results above."_s;
const QString LOOK_IT_UP =
    u"This is an automatic check, not a message from me. Your answer gave amounts that nothing was looked up for: %1. Get anything about my "
    "money from a tool, never from memory, then answer my last question. Don't mention this check or apologize. If an amount isn't from my "
    "accounts, say where it comes from."_s;
const QString CORRECT_IT =
    u"This is an automatic check, not a message from me. %1 Look up or work out what you can with a tool. If a figure is your own assumption "
    "or example, mark it as yours right beside it. Then write the whole answer again, and don't mention this check or apologize."_s;
constexpr qsizetype STUCK = 400; // characters that are the same few words over and over
constexpr qsizetype UNIT = 60; // how long those few words may be
constexpr int SHORTEST = 2048; // tokens; a model that follows less than this can't hold a conversation

int tokens(qsizetype characters)
{
    return int(double(characters) / CHARS_PER_TOKEN) + 4;
}

int tokens(const QJsonObject &message)
{
    return tokens(compact(message).size());
}

int replyRoom(int context, std::optional<bool> thinking, bool isLong)
{
    const bool thinks = thinking.value_or(false);
    const int most = context >= 131072 ? 16384 : thinks || isLong ? 8192 : 4096;
    return qMax(512, qMin(most, context / (thinks ? 3 : 4)));
}

struct Call {
    QString id, name;
    QString raw; // the arguments as the model wrote them
    QJsonObject extra;
};

QJsonObject argumentsOf(const QString &raw)
{
    const auto read = [](const QString &text) {
        QJsonParseError error;
        const QJsonDocument all = QJsonDocument::fromJson("[" + (text.trimmed().isEmpty() ? "{}" : text.toUtf8()) + "]", &error);
        if (error.error != QJsonParseError::NoError || all.array().size() != 1)
            throw Problem{422, u"The arguments aren't valid JSON: "_s + error.errorString()};
        return all.array().first();
    };
    QJsonValue value = read(raw);
    if (value.isString()) // some models encode them twice
        value = read(value.toString());
    if (!value.isObject() && !value.isNull())
        throw Problem{422, u"The arguments must be a JSON object."_s};
    return value.toObject();
}

/// Arguments that can go back to the engine, whose template expects valid JSON.
QString valid(const QString &raw)
{
    try {
        return compact(argumentsOf(raw));
    } catch (const Problem &) {
        return u"{}"_s;
    }
}

/// How alike two names are, from 0 to 1, by the pieces they share.
qsizetype shared(QStringView a, QStringView b)
{
    qsizetype best = 0, atA = 0, atB = 0;
    for (qsizetype i = 0; i < a.size(); ++i)
        for (qsizetype j = 0; j < b.size(); ++j) {
            qsizetype size = 0;
            while (i + size < a.size() && j + size < b.size() && a[i + size] == b[j + size])
                ++size;
            if (size > best) {
                best = size;
                atA = i;
                atB = j;
            }
        }
    return best ? best + shared(a.first(atA), b.first(atB)) + shared(a.sliced(atA + best), b.sliced(atB + best)) : 0;
}

/// Runs one call and says what happened. A bad call is only an answer to the model.
QJsonObject use(const Call &call, Turn &turn, QSet<QString> &seen)
{
    QJsonObject step{{u"id"_s, call.id}, {u"name"_s, call.name}, {u"args"_s, QJsonObject()}, {u"ok"_s, false}, {u"view"_s, QJsonValue::Null}};
    const Tool *tool = findTool(call.name, turn.tools);
    try {
        if (!tool) {
            QStringList names;
            for (const Tool &one : std::as_const(turn.tools))
                names << one.name;
            throw Problem{422, u"There is no tool %1. There are: %2."_s.arg(call.name, names.join(u", "))};
        }
        step[u"name"] = tool->name;
        const QJsonObject args = argumentsOf(call.raw);
        step[u"args"] = args;
        QStringList missing;
        for (const QString &name : tool->required)
            if (!filled(args[name]))
                missing << name;
        if (!missing.isEmpty())
            throw Problem{422, u"Missing: %1."_s.arg(missing.join(u", "))};
        const QString key = tool->name + compact(args);
        if (seen.contains(key)) {
            step[u"repeat"] = true;
            throw Problem{422, u"You already did exactly this. Use the result above."_s};
        }
        seen << key;
        const Result result = tool->run(args, turn.setup);
        const int most = resultRoom(turn.context);
        if (!result.args.isEmpty())
            step[u"args"] = result.args;
        step[u"ok"] = true;
        step[u"result"] = result.text.size() <= most ? result.text : result.text.left(most) + u"\n(cut, ask for less)"_s;
        step[u"view"] = result.view;
    } catch (const Problem &problem) {
        step[u"result"] = u"Error: "_s + problem.said;
    } catch (const std::exception &) {
        step[u"result"] = u"Error: this tool failed."_s;
    }
    return step;
}

QString labelOf(const Call &call, const Tools &tools)
{
    const Tool *tool = findTool(call.name, tools);
    if (!tool)
        return u"Looking something up"_s;
    try {
        return tool->label(argumentsOf(call.raw));
    } catch (const Problem &) {
        return tool->label({});
    }
}

/// The figures in the answer that nothing looked up or written by the user accounts for.
QStringList untraced(const Turn &turn)
{
    return Figures::unmatched(turn.content, turn.given + results(turn.steps), turn.said + findings(turn.steps));
}

/// The links in the answer that it wasn't given, in a chat that can use the web.
QStringList unknownLinks(const Turn &turn)
{
    return turn.setup.web.isEmpty() ? QStringList() : Web::unknown(turn.content, turn.setup.seen);
}

/// What to send an answer back with: amounts of money and links that come from nowhere.
QString objection(const Turn &turn)
{
    QStringList amounts, wrong;
    if (turn.check)
        for (const QString &text : untraced(turn))
            if (text.contains(u'$') || text.contains(u'€') || text.contains(u'£'))
                amounts << text;
    const auto worked = [](const QJsonObject &step) { return step[u"ok"].toBool(); };
    if (!amounts.isEmpty() && std::ranges::none_of(turn.steps, worked))
        return LOOK_IT_UP.arg(amounts.join(u", "));
    if (!amounts.isEmpty())
        wrong << u"Nothing you looked up or worked out has these amounts: %1."_s.arg(amounts.join(u", "));
    if (const QStringList links = unknownLinks(turn); !links.isEmpty())
        wrong << u"These links weren't in any result: "_s + links.join(u' ')
                + u". Use an address exactly as it was given, or leave the link out."_s;
    return wrong.isEmpty() ? QString() : CORRECT_IT.arg(wrong.join(u' '));
}

/// Moves what was said so far to the thoughts.
void aside(Turn &turn, const Tell &tell)
{
    const QString said = turn.content.trimmed();
    turn.content.clear();
    turn.reasoning += (turn.reasoning.isEmpty() ? QString() : u"\n"_s) + said + u'\n';
    tell(u"aside"_s, {{u"content"_s, said}});
}

QJsonObject withShortLinks(QJsonObject message, Web::ShortLinks &links)
{
    if (const QJsonValue content = message.value(u"content"); content.isString())
        message[u"content"] = links.shorten(content.toString());
    if (message.contains(u"tool_calls")) {
        QJsonArray calls;
        for (const QJsonValue &one : message[u"tool_calls"].toArray()) {
            QJsonObject call = one.toObject(), function = call[u"function"].toObject();
            function[u"arguments"] = links.shorten(function[u"arguments"].toString());
            call[u"function"] = function;
            calls << call;
        }
        message[u"tool_calls"] = calls;
    }
    return message;
}

/// What came with one reply, next to its text.
struct Heard {
    QMap<int, Call> calls;
    QString thoughts;
    QString source; // which field the thoughts came in
    bool cutOff = false;
};

/// Takes in one reply as it is written.
void listen(Turn &turn, const Request &request, Heard &heard, const Web::ShortLinks &links, const Tell &tell)
{
    const auto restore = qScopeGuard([&] { // also when the user stops it
        turn.content = links.restore(turn.content);
        turn.reasoning = links.restore(turn.reasoning);
        for (Call &call : heard.calls)
            call.raw = links.restore(call.raw);
    });
    qsizetype looked = 0;
    Model::stream(request, turn.setup.stop, [&](const Delta &delta) {
        for (const ToolPart &part : delta.tools) {
            Call &call = heard.calls[part.index];
            if (!part.id.isEmpty())
                call.id = part.id;
            if (part.name != call.name)
                call.name += part.name;
            call.raw += part.arguments;
            for (auto one = part.extra.begin(); one != part.extra.end(); ++one)
                call.extra[one.key()] = one.value();
        }
        heard.cutOff = heard.cutOff || delta.cutOff;
        if (delta.thought && !turn.content.trimmed().isEmpty())
            aside(turn, tell);
        if (!delta.content.isEmpty() || !delta.reasoning.isEmpty()) {
            turn.content += delta.content;
            turn.reasoning += delta.reasoning;
            heard.thoughts += delta.reasoning;
            if (!delta.source.isEmpty())
                heard.source = delta.source;
            tell(u"delta"_s, {{u"content"_s, delta.content}, {u"reasoning"_s, delta.reasoning}});
        }
        if (const qsizetype size = turn.content.size() + heard.thoughts.size(); size - looked > STUCK / 2) {
            looked = size;
            if (const auto before = unstuck(turn.content.isEmpty() ? heard.thoughts : turn.content)) {
                if (!turn.content.isEmpty())
                    turn.content = *before;
                heard.cutOff = true;
                return false;
            }
        }
        return true;
    });
}

} // namespace

int resultRoom(int context)
{
    return int(context * 0.25 * CHARS_PER_TOKEN);
}

/// Keeps the messages within that many tokens. The oldest exchanges go first, then the thoughts behind earlier lookups,
/// and then the oldest tool results of the current one are shortened. Also says whether any exchange went.
std::pair<QList<QJsonObject>, bool> fit(const QList<QJsonObject> &messages, int room)
{
    const auto sizeOf = [](const QList<QJsonObject> &all) {
        int size = 0;
        for (const QJsonObject &one : all)
            size += tokens(one);
        return size;
    };
    const auto is = [](const QJsonObject &message, QStringView role) { return message[u"role"].toString() == role; };
    QList<QJsonObject> kept = messages.mid(1);
    int size = sizeOf(messages);
    bool dropped = false;
    while (size > room) { // the first exchange goes, if another follows it
        qsizetype next = 0, users = 0;
        for (; next < kept.size(); ++next)
            if (is(kept[next], u"user") && ++users == 2)
                break;
        if (users < 2)
            break;
        size -= sizeOf(kept.first(next));
        kept = kept.sliced(next);
        dropped = true;
    }
    if (size > room) {
        for (QJsonObject &one : kept)
            for (const QString &field : THOUGHT_FIELDS)
                one.remove(field);
        size = tokens(messages.first()) + sizeOf(kept);
    }
    for (qsizetype at = 0; at + 1 < kept.size() && size > room; ++at) {
        const QString content = kept[at][u"content"].toString();
        if (!is(kept[at], u"tool") || content.size() <= 400)
            continue;
        size -= tokens(kept[at]);
        kept[at][u"content"] = content.left(300) + u"\n(shortened)"_s;
        size += tokens(kept[at]);
    }
    kept.prepend(messages.first());
    return {kept, dropped};
}

QList<QJsonObject> past(const QString &role, const QString &content, const Steps &steps, bool keepSteps)
{
    QJsonArray calls;
    QList<QJsonObject> all;
    if (keepSteps)
        for (const QJsonObject &step : steps)
            if (const QString result = step[u"result"].toString(); !result.isEmpty()) {
                calls << QJsonObject{
                    {u"id"_s, step[u"id"]},
                    {u"type"_s, u"function"_s},
                    {u"function"_s, QJsonObject{{u"name"_s, step[u"name"]}, {u"arguments"_s, compact(step[u"args"].toObject())}}}};
                all << QJsonObject{{u"role"_s, u"tool"_s}, {u"tool_call_id"_s, step[u"id"]}, {u"content"_s, result}};
            }
    if (!calls.isEmpty())
        all.prepend(QJsonObject{{u"role"_s, u"assistant"_s}, {u"content"_s, u""_s}, {u"tool_calls"_s, calls}});
    if (calls.isEmpty() || !content.isEmpty())
        all << QJsonObject{{u"role"_s, role}, {u"content"_s, content}};
    return all;
}

/// What an answer said before it got stuck repeating itself, or nothing if it didn't.
std::optional<QString> unstuck(const QString &text)
{
    static const QRegularExpression word(u"\\w"_s, QRegularExpression::UseUnicodePropertiesOption);
    const QStringView tail = QStringView(text).last(qMin(STUCK, text.size()));
    if (tail.size() < STUCK || !word.matchView(tail).hasMatch())
        return std::nullopt;
    qsizetype unit = 1;
    while (unit <= UNIT && tail.sliced(unit) != tail.chopped(unit))
        ++unit;
    if (unit > UNIT)
        return std::nullopt;
    qsizetype start = text.size() - STUCK;
    while (start && text[start - 1] == text[start - 1 + unit])
        --start;
    QString whole = text.left(qMax(qsizetype(0), text.left(start).lastIndexOf(u'\n'))); // the line it got stuck in makes no sense
    while (!whole.isEmpty() && whole.back().isSpace())
        whole.chop(1);
    return whole;
}

/// The tool a model means, allowing for small slips like GetSpending or get-spending.
const Tool *findTool(const QString &name, const Tools &tools)
{
    static const QRegularExpression slips(uR"((?<=[a-z])(?=[A-Z])|[\s.\-]+)"_s);
    const auto named = [&tools](const QString &one) {
        const auto found = std::ranges::find(tools, one, &Tool::name);
        return found == tools.end() ? nullptr : &*found;
    };
    if (const Tool *found = named(name))
        return found;
    QString plain = QString(name).replace(slips, u"_"_s).toLower();
    if (plain.startsWith(u"functions_"))
        plain.remove(0, 10);
    if (const Tool *found = named(plain))
        return found;
    const Tool *best = nullptr;
    double most = 0.82;
    for (const Tool &tool : tools)
        if (const double alike = 2.0 * double(shared(tool.name, plain)) / double(tool.name.size() + plain.size()); alike >= most) {
            most = alike;
            best = &tool;
        }
    return best;
}

QStringList results(const Steps &steps)
{
    QStringList all;
    for (const QJsonObject &step : steps)
        if (step[u"ok"].toBool() && step[u"parts"].toArray().isEmpty())
            all << step[u"result"].toString();
    return all;
}

QList<Figures::Said> findings(const Steps &steps)
{
    QList<Figures::Said> all;
    for (const QJsonObject &step : steps)
        for (const QJsonValue &part : step[u"parts"].toArray())
            if (part[u"ok"].toBool())
                all << Figures::Said{part[u"result"].toString(), part[u"missing"].toVariant().toStringList()};
    return all;
}

void run(Turn &turn, const Tell &tell)
{
    QList<QJsonObject> schemas;
    int taken = 0;
    for (const Tool &tool : std::as_const(turn.tools)) {
        schemas << tool.schema();
        taken += int(compact(schemas.last()).size()) + 2;
    }
    if (taken)
        taken = tokens(qsizetype(taken));
    const auto room = [&](int context) { return context - replyRoom(context, turn.thinking, turn.isLong) - taken; };

    QList<QJsonObject> messages{QJsonObject{{u"role"_s, u"system"_s}, {u"content"_s, turn.system}}};
    messages += turn.history;
    QSet<QString> seen;
    Web::ShortLinks links;
    bool toldTrimmed = false, askedAgain = false, sentBack = false, shortened = false;
    int failures = 0, round = 0;
    while (true) {
        const bool mayCall = !schemas.isEmpty() && round < turn.rounds && failures < 3;
        bool trimmed = false;
        std::tie(messages, trimmed) = fit(messages, room(turn.context));
        if (trimmed && !std::exchange(toldTrimmed, true))
            tell(u"trimmed"_s, {});
        QList<QJsonObject> sent;
        for (const QJsonObject &message : std::as_const(messages))
            sent << withShortLinks(message, links);
        const Request request{turn.target, sent,    turn.temperature, turn.thinking, replyRoom(turn.context, turn.thinking, turn.isLong),
                              schemas,     mayCall, turn.toolsInText};
        Heard heard;
        try {
            listen(turn, request, heard, links, tell);
        } catch (const TooLong &problem) {
            // It follows less than it says, or it counts differently. Leave more out and go on.
            int shorter = qMin(problem.limit.value_or(turn.context), turn.context * 3 / 4);
            while (shorter >= SHORTEST && fit(messages, room(shorter)).first == messages)
                shorter = shorter * 3 / 4;
            if (shorter < SHORTEST)
                throw;
            turn.context = shorter;
            shortened = true;
            continue;
        }
        if (shortened)
            Model::learnLength(turn.target, turn.context);
        QList<Call> calls;
        for (const Call &call : std::as_const(heard.calls))
            if (!call.name.isEmpty())
                calls << call;

        if (!calls.isEmpty() && mayCall) {
            const QString said = turn.content.trimmed();
            if (!said.isEmpty()) // what it said before looking something up is working-out
                aside(turn, tell);
            turn.content.clear();
            ++round;
            QJsonArray made;
            for (qsizetype at = 0; at < calls.size(); ++at) {
                Call &call = calls[at];
                call.id = u"call%1"_s.arg(turn.steps.size() + at + 1);
                QJsonObject one = call.extra;
                one[u"id"] = call.id;
                one[u"type"] = u"function"_s;
                one[u"function"] = QJsonObject{{u"name"_s, call.name}, {u"arguments"_s, valid(call.raw)}};
                made << one;
            }
            QJsonObject asked{{u"role"_s, u"assistant"_s}, {u"content"_s, said}, {u"tool_calls"_s, made}};
            if (!heard.source.isEmpty()) // some models need their own thoughts back to go on from a lookup
                asked[heard.source] = heard.thoughts;
            messages << asked;
            bool worked = false;
            for (const Call &call : std::as_const(calls)) {
                turn.setup.stop.check();
                const QString label = labelOf(call, turn.tools);
                tell(u"step"_s, {{u"id"_s, call.id}, {u"name"_s, call.name}, {u"label"_s, label}});
                turn.steps << use(call, turn, seen);
                QJsonObject &step = turn.steps.last();
                step[u"label"] = label;
                if (turn.crew && step[u"ok"].toBool() && step[u"name"] == u"research"_s)
                    turn.crew(step, turn, tell);
                worked = worked || step[u"ok"].toBool();
                messages << QJsonObject{{u"role"_s, u"tool"_s}, {u"tool_call_id"_s, call.id}, {u"content"_s, step[u"result"]}};
                tell(u"step"_s, step);
            }
            failures = worked ? 0 : failures + 1;
            continue;
        }
        if (turn.content.trimmed().isEmpty() && !turn.steps.isEmpty() && !std::exchange(askedAgain, true)) {
            round = turn.rounds; // some models go quiet after a lookup
            messages << QJsonObject{{u"role"_s, u"user"_s}, {u"content"_s, ANSWER_NOW}};
            continue;
        }
        if (turn.secondTry && mayCall && !sentBack && !heard.cutOff)
            if (const QString wrong = objection(turn); !wrong.isEmpty()) {
                sentBack = true;
                QJsonObject answer{{u"role"_s, u"assistant"_s}, {u"content"_s, turn.content.trimmed()}};
                if (!heard.source.isEmpty())
                    answer[heard.source] = heard.thoughts;
                messages << answer << QJsonObject{{u"role"_s, u"user"_s}, {u"content"_s, wrong}};
                aside(turn, tell);
                tell(u"status"_s, {{u"text"_s, u"Checking its figures and links"_s}});
                continue;
            }
        if (heard.cutOff)
            tell(u"cut_off"_s, {});
        break;
    }
    if (turn.tools.isEmpty() || turn.content.trimmed().isEmpty())
        return;
    const int checked = turn.check ? Figures::count(turn.content) : 0;
    const QStringList unknown = unknownLinks(turn);
    if (checked || !unknown.isEmpty()) {
        turn.checked = {{u"checked"_s, checked},
                        {u"missing"_s, QJsonArray::fromStringList(checked ? untraced(turn) : QStringList())},
                        {u"links"_s, QJsonArray::fromStringList(unknown)}};
        tell(u"figures"_s, turn.checked);
    }
}

} // namespace Agent
