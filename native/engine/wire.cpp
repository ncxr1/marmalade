// SPDX-License-Identifier: AGPL-3.0-or-later
#include "wire.h"

#include <QJsonDocument>
#include <QRegularExpression>

#include "place.h"

using namespace Qt::StringLiterals;

namespace {

const QStringList OPTIONS{u"temperature"_s, u"max_tokens"_s, u"max_completion_tokens"_s,
                          u"reasoning_effort"_s, u"chat_template_kwargs"_s, u"tool_choice"_s};
// A plain code block, because services look for the marks that models are trained on and take them out of the answer,
// even when they weren't offered any tools.
const QString HOW_TO_CALL = uR"(You have the tools listed below. To use one, write only a block like this and stop:
```tool
{"name": "the tool", "arguments": {"name": "value"}}
```
The result comes in the next message. Then use another tool or give your answer. Never answer before you have the results you need.)"_s;
const QString NO_MORE_CALLS = u"You can't use more tools now. Answer with the results above."_s;

QJsonObject message(const QString &role, const QString &text)
{
    return {{u"role"_s, role}, {u"content"_s, text}};
}

/// The same messages with a new id for every call. Some services only take nine letters and digits, and none take the
/// same id twice.
QList<QJsonObject> renumbered(QList<QJsonObject> messages)
{
    QHash<QString, QString> ids;
    int count = 0;
    for (QJsonObject &one : messages) {
        if (const QJsonArray calls = one.value(u"tool_calls").toArray(); !calls.isEmpty()) {
            ids.clear();
            QJsonArray renamed;
            for (const QJsonValue &each : calls) {
                QJsonObject call = each.toObject();
                const QString id = u"call%1"_s.arg(++count, 5, 10, QChar(u'0'));
                ids[call[u"id"].toString()] = id;
                call[u"id"] = id;
                renamed << call;
            }
            one[u"tool_calls"] = renamed;
        } else if (one.value(u"role") == u"tool"_s) {
            one[u"tool_call_id"] = ids.value(one.value(u"tool_call_id").toString(), u"call00000"_s);
        }
    }
    return messages;
}

/// Calls and results written into ordinary messages, for a model that only knows those.
QList<QJsonObject> asText(const QList<QJsonObject> &messages, const QList<QJsonObject> &tools, bool mayCall)
{
    QList<QJsonObject> out;
    const auto add = [&out](const QString &role, const QString &text) {
        if (text.isEmpty())
            return;
        if (!out.isEmpty() && out.last()[u"role"] == role)
            out.last() = message(role, out.last()[u"content"].toString() + u"\n\n"_s + text);
        else
            out << message(role, text);
    };
    for (const QJsonObject &one : messages) {
        QString role = one[u"role"].toString(), text = one[u"content"].toString();
        const QJsonArray calls = tools.isEmpty() ? QJsonArray() : one[u"tool_calls"].toArray();
        if (role == u"tool") {
            role = u"user"_s;
            text.prepend(u"Result:\n"_s);
        } else if (role == u"system" && !tools.isEmpty()) {
            QStringList listed;
            for (const QJsonObject &tool : tools)
                listed << compact(tool[u"function"]);
            text = QStringList{text, HOW_TO_CALL, listed.join(u'\n')}.join(u"\n\n"_s);
        }
        for (const QJsonValue &call : calls) {
            const QJsonObject function = call[u"function"].toObject();
            text += u"\n```tool\n{\"name\": \"%1\", \"arguments\": %2}\n```"_s.arg(function[u"name"].toString(),
                                                                                   function[u"arguments"].toString());
        }
        add(role, text.trimmed());
    }
    if (!tools.isEmpty() && !mayCall)
        add(u"user"_s, NO_MORE_CALLS);
    return out;
}

QList<QJsonObject> withoutSystem(QList<QJsonObject> messages)
{
    if (messages.size() < 2 || messages[0][u"role"] != u"system"_s || messages[1][u"role"] != u"user"_s)
        return messages;
    messages[1] = message(u"user"_s, messages[0][u"content"].toString() + u"\n\n"_s + messages[1][u"content"].toString());
    messages.removeFirst();
    return messages;
}

QList<QJsonObject> withThoughts(QList<QJsonObject> messages, const QString &which)
{
    for (QJsonObject &one : messages) {
        if (which == u"none")
            for (const QString &field : THOUGHT_FIELDS)
                one.remove(field);
        else if (which == u"all" && one[u"role"] == u"assistant"_s && !one.contains(u"reasoning_content"))
            one[u"reasoning_content"] = u""_s;
    }
    return messages;
}

} // namespace

TooLong::TooLong(std::optional<int> most)
    : Problem{502, u"This chat is too long for the model's conversation length. Start a new chat or raise it in Settings, Model."_s},
      limit(most)
{
}

QHash<QByteArray, QByteArray> Target::headers() const
{
    if (key.isEmpty())
        return {};
    return {{"Authorization", "Bearer " + key.toUtf8()}};
}

QJsonObject Wire::write(const Request &request, const Manner &manner)
{
    QList<QJsonObject> messages = request.messages;
    const bool lookedUp = std::ranges::any_of(messages, [](const QJsonObject &one) { return one[u"role"] == u"tool"_s; });
    if (manner.form != Manner::Native || (lookedUp && request.tools.isEmpty())) {
        messages = asText(messages, request.tools, request.mayCall);
        if (manner.form == Manner::Plain)
            messages = withoutSystem(messages);
    } else {
        messages = withThoughts(renumbered(messages), manner.thoughts);
    }
    QJsonArray sent;
    for (const QJsonObject &one : std::as_const(messages))
        sent << one;
    QJsonObject body{{u"messages"_s, sent}, {u"stream"_s, true}};
    if (!request.target.model.isEmpty())
        body[u"model"] = request.target.model;
    QJsonObject options{{u"temperature"_s, request.temperature}, {manner.limit, request.maxTokens}};
    if (request.thinking) {
        const QStringList efforts = *request.thinking ? QStringList{u"medium"_s, u"high"_s} : QStringList{u"none"_s, u"low"_s};
        if (manner.effort < efforts.size())
            options[u"reasoning_effort"] = efforts[manner.effort];
        // Engines that run open models pass these to the model's own template, and a template only looks at the name it
        // knows.
        options[u"chat_template_kwargs"] = QJsonObject{{u"enable_thinking"_s, *request.thinking}, {u"thinking"_s, *request.thinking}};
    }
    if (!request.tools.isEmpty() && manner.form == Manner::Native) {
        QJsonArray tools;
        for (const QJsonObject &tool : request.tools)
            tools << tool;
        body[u"tools"] = tools;
        if (!request.mayCall)
            options[u"tool_choice"] = u"none"_s;
    }
    for (auto option = options.begin(); option != options.end(); ++option)
        if (!manner.without.contains(option.key()))
            body[option.key()] = option.value();
    return body;
}

bool Wire::isTooLong(const QString &said)
{
    const QString text = said.toLower();
    const auto has = [&text](QStringView word) { return text.contains(word); };
    const bool size = has(u"exceed") || has(u"larger") || has(u"maximum") || has(u"too long") || has(u"too large");
    return (has(u"context") && size) || has(u"too long") || has(u"too many tokens") || (has(u"token") && has(u"exceed"));
}

std::optional<int> Wire::statedLimit(const QString &said)
{
    static const QRegularExpression limits(uR"(context (?:length|window|size|limit)\D{0,40}(\d[\d,]{3,})|(?:allowed|maximum(?: of)?)\D{0,12}(\d[\d,]{3,})|> (\d[\d,]{3,}) max)"_s);
    const auto match = limits.match(said.toLower());
    for (int at = 1; at <= 3; ++at)
        if (QString number = match.captured(at); !number.isEmpty())
            return number.remove(u',').toInt();
    return std::nullopt;
}

std::optional<Manner> Wire::adapt(const Manner &manner, const QJsonObject &sent, int status, const QString &said)
{
    static const QSet<int> refusals{400, 404, 413, 422, 500, 501};
    if (!refusals.contains(status))
        return std::nullopt;
    const QString text = said.toLower();
    Manner changed = manner;
    const auto drop = [&changed](const QStringList &names) {
        changed.without.unite(QSet(names.begin(), names.end()));
        return changed;
    };
    if (text.contains(u"max_completion_tokens") && sent.contains(u"max_tokens")) {
        changed.limit = u"max_completion_tokens"_s;
        return changed;
    }
    if (isTooLong(said)) // the room asked for the answer counts too
        return sent.contains(manner.limit) ? std::optional(drop({manner.limit})) : std::nullopt;
    const QJsonArray messages = sent[u"messages"].toArray();
    const auto any = [&messages](auto test) {
        return std::any_of(messages.begin(), messages.end(), [&](const QJsonValue &one) { return test(one.toObject()); });
    };
    if (text.contains(u"reasoning_content") && manner.thoughts != u"none") {
        const bool missing = any([](const QJsonObject &one) {
            return one[u"role"] == u"assistant"_s && !one.contains(u"reasoning_content");
        });
        changed.thoughts = missing && manner.thoughts == u"own" ? u"all"_s : u"none"_s;
        return changed;
    }
    QStringList named, left;
    for (const QString &name : OPTIONS) {
        if (!sent.contains(name))
            continue;
        left << name;
        if (text.contains(name))
            named << name;
    }
    if (text.contains(u"enable_thinking") && sent.contains(u"chat_template_kwargs"))
        named << u"chat_template_kwargs"_s;
    named.removeAll(u"reasoning_effort"_s);
    if (!named.isEmpty())
        return drop(named);
    static const QRegularExpression effort(u"reasoning|thinking|effort"_s), tools(u"\\btools?\\b|function"_s),
        roles(uR"(\b(system|developer)\b.{0,40}\b(role|message|prompt|instruction)|\broles?\b.{0,80}(alternat|support|allowed|expected))"_s,
              QRegularExpression::DotMatchesEverythingOption);
    if (sent.contains(u"reasoning_effort") && text.contains(effort)) {
        ++changed.effort;
        return changed;
    }
    const bool withTools = sent.contains(u"tools") || any([](const QJsonObject &one) { return one[u"role"] == u"tool"_s; });
    if (withTools && manner.form == Manner::Native && text.contains(tools)) {
        changed.form = Manner::Text;
        return changed;
    }
    if (manner.form != Manner::Plain && text.contains(roles)) {
        changed.form = Manner::Plain;
        return changed;
    }
    return !left.isEmpty() && (status == 400 || status == 422) ? std::optional(drop(left)) : std::nullopt;
}

QString Wire::serviceSays(const QString &body)
{
    QJsonValue value = readJson(body);
    if (value.isUndefined())
        return body.trimmed().startsWith(u'<') ? QString() : body.trimmed().left(300);
    while (value.isArray() || value.isObject()) {
        if (value.isArray()) {
            value = value.toArray().isEmpty() ? QJsonValue(u""_s) : value.toArray().first();
            continue;
        }
        QJsonValue inside = u""_s;
        for (const QString &key : {u"error"_s, u"message"_s, u"detail"_s, u"msg"_s})
            if (filled(value[key])) {
                inside = value[key];
                break;
            }
        value = inside;
    }
    return (value.isString() ? value.toString() : compact(value)).left(300);
}

// --- Reading an answer ---

namespace {

const QList<std::pair<QString, QString>> THOUGHTS{
    {u"<think>"_s, u"</think>"_s},         {u"<thinking>"_s, u"</thinking>"_s}, {u"<thought>"_s, u"</thought>"_s},
    {u"<reasoning>"_s, u"</reasoning>"_s}, {u"[THINK]"_s, u"[/THINK]"_s},
};
const QString UNOPENED = u"</think>"_s; // some templates open the thoughts themselves, so only the end is sent
const QStringList CALLS{u"```tool"_s, u"<tool_call"_s, u"<function="_s, u"[TOOL_CALLS]"_s, u"<|python_tag|>"_s};
const QStringList BARE_CALLS{u"{"_s, u"```json"_s}; // only when the answer starts with one

/// What is said and what is thought in a message's content, which may come in parts.
std::pair<QString, QString> split(const QJsonValue &value)
{
    if (value.isString())
        return {value.toString(), {}};
    QString said, thought;
    for (const QJsonValue &part : value.toArray()) {
        const QString kind = part[u"type"].toString();
        if (kind.contains(u"think") || kind.contains(u"reason")) {
            const auto [first, second] = split(filled(part[u"thinking"]) ? part[u"thinking"] : part[u"text"]);
            thought += first + second;
        } else {
            said += part[u"text"].toString();
        }
    }
    return {said, thought};
}

ToolPart toolPart(const QJsonObject &call)
{
    const QJsonObject function = call[u"function"].toObject();
    ToolPart part{call[u"index"].isDouble() ? call[u"index"].toInt() : -1, textOf(call[u"id"]), textOf(function[u"name"]),
                  textOf(function[u"arguments"]), call};
    for (const QString &known : {u"index"_s, u"id"_s, u"type"_s, u"function"_s})
        part.extra.remove(known);
    return part;
}

/// How many characters at the end of the text could be the start of one of the marks.
qsizetype tail(const QString &text, const QStringList &marks)
{
    qsizetype most = 0;
    for (const QString &mark : marks)
        for (qsizetype size = qMin(mark.size() - 1, text.size()); size > most; --size)
            if (text.endsWith(QStringView(mark).first(size)))
                most = size;
    return most;
}

QList<QJsonValue> jsonValues(const QString &text)
{
    QList<QJsonValue> found;
    const QByteArray bytes = text.toUtf8();
    for (qsizetype at = 0; at < bytes.size();) {
        if (bytes[at] != '{' && bytes[at] != '[') {
            ++at;
            continue;
        }
        QByteArray rest = bytes.mid(at);
        QJsonParseError error;
        QJsonDocument read = QJsonDocument::fromJson(rest, &error);
        if (error.error == QJsonParseError::GarbageAtEnd) {
            rest.truncate(error.offset);
            read = QJsonDocument::fromJson(rest, &error);
        }
        if (error.error != QJsonParseError::NoError) {
            ++at;
            continue;
        }
        found << (read.isArray() ? QJsonValue(read.array()) : QJsonValue(read.object()));
        at += rest.size();
    }
    return found;
}

using Written = std::pair<QString, QJsonValue>;

void callsIn(const QJsonValue &value, QList<Written> &found)
{
    if (value.isArray()) {
        for (const QJsonValue &one : value.toArray())
            callsIn(one, found);
    } else if (value.isObject()) {
        if (value[u"function"].isObject() || value[u"tool_calls"].isArray()) {
            callsIn(filled(value[u"tool_calls"]) ? value[u"tool_calls"] : value[u"function"], found);
        } else if (value[u"name"].isString()) {
            QJsonValue given;
            for (const QString &key : {u"arguments"_s, u"parameters"_s, u"args"_s, u"input"_s})
                if (value.toObject().contains(key)) {
                    given = value[key];
                    break;
                }
            found << Written{value[u"name"].toString(), given};
        }
    }
}

QJsonValue loose(const QString &value)
{
    const QJsonValue read = readJson(value);
    return read.isUndefined() ? QJsonValue(value) : read;
}

} // namespace

std::optional<Delta> Wire::parseChunk(const QByteArray &data)
{
    const QJsonDocument read = QJsonDocument::fromJson(data);
    const QJsonObject chunk = read.isArray() ? read.array().first().toObject() : read.object(); // some send an error inside a list
    if (filled(chunk[u"error"]))
        throw Problem{502, u"The engine stopped: "_s + serviceSays(QString::fromUtf8(data))};
    const QJsonArray choices = chunk[u"choices"].toArray();
    if (choices.isEmpty())
        return std::nullopt;
    const QJsonValue choice = choices.first();
    const QJsonObject delta = (filled(choice[u"delta"]) ? choice[u"delta"] : choice[u"message"]).toObject();
    Delta found;
    std::tie(found.content, found.reasoning) = split(delta[u"content"]);
    for (const QString &field : THOUGHT_FIELDS)
        if (filled(delta[field])) {
            found.source = field;
            found.reasoning = textOf(delta[field]);
            break;
        }
    for (const QJsonValue &call : delta[u"tool_calls"].toArray())
        found.tools << toolPart(call.toObject());
    found.cutOff = choice[u"finish_reason"] == u"length"_s;
    if (found.content.isEmpty() && found.reasoning.isEmpty() && found.tools.isEmpty() && !found.cutOff)
        return std::nullopt;
    return found;
}

QList<ToolPart> Wire::writtenCalls(const QString &text, const QSet<QString> &names)
{
    static const auto pattern = [](const QString &what) {
        return QRegularExpression(what, QRegularExpression::DotMatchesEverythingOption | QRegularExpression::UseUnicodePropertiesOption);
    };
    static const QRegularExpression function = pattern(uR"(<function=([\w.-]+)>(.*?)(?:</function>|$))"_s),
                                    parameter = pattern(uR"(<parameter=([\w.-]+)>\s*(.*?)\s*</parameter>)"_s),
                                    keyed = pattern(uR"(<tool_call>\s*([\w.-]+)\s*(<arg_key>.*?)(?:</tool_call>|$))"_s),
                                    pair = pattern(uR"(<arg_key>\s*(.*?)\s*</arg_key>\s*<arg_value>\s*(.*?)\s*</arg_value>)"_s),
                                    args = pattern(uR"(([\w.-]+)\[ARGS\]\s*(\{.*?\})\s*(?=\[TOOL_CALLS\]|[\w.-]+\[ARGS\]|$))"_s);
    QList<Written> found;
    const auto pairs = [](const QRegularExpression &each, const QString &inside) {
        QJsonObject all;
        for (const auto &one : each.globalMatch(inside))
            all[one.captured(1)] = loose(one.captured(2));
        return all;
    };
    for (const auto &one : function.globalMatch(text)) {
        const QJsonObject given = pairs(parameter, one.captured(2));
        found << Written{one.captured(1), given.isEmpty() ? QJsonValue(one.captured(2).trimmed()) : QJsonValue(given)};
    }
    for (const auto &one : keyed.globalMatch(text))
        found << Written{one.captured(1), pairs(pair, one.captured(2))};
    for (const auto &one : args.globalMatch(text)) {
        QString name = one.captured(1);
        if (name.startsWith(u"TOOL_CALLS"))
            name.remove(0, 10);
        found << Written{name, one.captured(2)};
    }
    if (found.isEmpty()) {
        const bool marked = std::ranges::any_of(CALLS, [&text](const QString &mark) { return text.contains(mark); });
        for (const QJsonValue &value : jsonValues(text)) {
            QList<Written> inside;
            callsIn(value, inside);
            for (const Written &call : std::as_const(inside))
                if (marked || names.contains(call.first))
                    found << call;
        }
    }
    QList<ToolPart> parts;
    for (const auto &[name, given] : std::as_const(found)) {
        ToolPart part;
        part.index = int(parts.size());
        part.name = name;
        part.arguments = given.isString() ? given.toString() : filled(given) ? compact(given) : u"{}"_s;
        parts << part;
    }
    return parts;
}

QList<Delta> Reader::read(const Delta &delta)
{
    QList<Delta> out;
    if (!delta.reasoning.isEmpty()) {
        m_hasThought = true;
        out << Delta{.reasoning = delta.reasoning, .source = delta.source};
    }
    if (!delta.content.isEmpty()) {
        m_rest += delta.content;
        sort(out);
    }
    if (!delta.tools.isEmpty()) {
        Delta calls;
        for (const ToolPart &part : delta.tools)
            calls.tools << placed(part);
        out << calls;
    }
    if (delta.cutOff)
        out << Delta{.cutOff = true};
    return out;
}

QList<Delta> Reader::end()
{
    const QString rest = std::exchange(m_rest, {});
    if (m_state == Thinking)
        return rest.isEmpty() ? QList<Delta>() : QList{Delta{.reasoning = rest}};
    if (m_state == Calling)
        if (const QList<ToolPart> calls = Wire::writtenCalls(rest, m_names); !calls.isEmpty())
            return {Delta{.tools = calls}};
    return rest.trimmed().isEmpty() ? QList<Delta>() : QList{Delta{.content = rest}};
}

/// The part with the number of the call it belongs to. Some engines give every call the same number, or none.
ToolPart Reader::placed(ToolPart part)
{
    int slot = 0;
    if (!part.id.isEmpty() && m_slots.contains(part.id)) {
        slot = int(m_slots.indexOf(part.id));
    } else if (m_slots.isEmpty() || (!part.name.isEmpty() && (!part.id.isEmpty() || !m_slotOf.contains(part.index)))) {
        m_slots << part.id;
        slot = int(m_slots.size()) - 1;
    } else {
        slot = m_slotOf.value(part.index, int(m_slots.size()) - 1);
    }
    m_slotOf[part.index] = slot;
    part.index = slot;
    return part;
}

void Reader::sort(QList<Delta> &out)
{
    while (!m_rest.isEmpty()) {
        const State before = m_state;
        if (before == Start) {
            while (!m_rest.isEmpty() && m_rest.front().isSpace())
                m_rest.remove(0, 1);
            start();
        } else if (before == Thinking) {
            thinking(out);
        } else if (before == Answer) {
            answer(out);
        }
        if (m_state == before)
            return;
    }
}

void Reader::start()
{
    const QStringList bare = m_names.isEmpty() ? QStringList() : BARE_CALLS;
    for (const auto &[open, close] : THOUGHTS)
        if (m_rest.startsWith(open)) {
            m_state = Thinking;
            m_close = close;
            m_rest = m_rest.mid(open.size());
            while (!m_rest.isEmpty() && m_rest.front().isSpace())
                m_rest.remove(0, 1);
            return;
        }
    if (std::ranges::any_of(bare, [this](const QString &mark) { return m_rest.startsWith(mark); })) {
        m_state = Calling;
        return;
    }
    const bool open = std::ranges::any_of(THOUGHTS, [this](const auto &mark) { return mark.first.startsWith(m_rest); })
        || std::ranges::any_of(bare, [this](const QString &mark) { return mark.startsWith(m_rest); });
    if (!open)
        m_state = Answer;
}

void Reader::thinking(QList<Delta> &out)
{
    m_hasThought = true;
    QString thought;
    if (const qsizetype end = m_rest.indexOf(m_close); end >= 0) {
        thought = m_rest.left(end);
        m_rest = m_rest.mid(end + m_close.size());
        m_state = Start;
    } else {
        const qsizetype keep = tail(m_rest, {m_close});
        thought = m_rest.chopped(keep);
        m_rest = m_rest.right(keep);
    }
    if (!thought.isEmpty())
        out << Delta{.reasoning = thought};
}

void Reader::answer(QList<Delta> &out)
{
    QStringList marks = m_names.isEmpty() ? QStringList() : CALLS;
    if (!m_hasThought)
        marks << UNOPENED;
    qsizetype found = -1;
    for (const QString &mark : std::as_const(marks))
        if (const qsizetype at = m_rest.indexOf(mark); at >= 0 && (found < 0 || at < found))
            found = at;
    QString said;
    if (found < 0) {
        const qsizetype keep = tail(m_rest, marks);
        said = m_rest.chopped(keep);
        m_rest = m_rest.right(keep);
    } else if (!m_hasThought && QStringView(m_rest).mid(found).startsWith(UNOPENED)) {
        said = m_rest.left(found);
        m_rest = m_rest.mid(found + UNOPENED.size());
        m_state = Start;
        m_hasThought = true;
        if (!said.isEmpty())
            out << Delta{.content = said};
        out << Delta{.thought = true};
        return;
    } else {
        said = m_rest.left(found);
        m_rest = m_rest.mid(found);
        m_state = Calling;
    }
    if (!said.isEmpty())
        out << Delta{.content = said};
}
