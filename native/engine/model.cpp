// SPDX-License-Identifier: AGPL-3.0-or-later
#include "model.h"

#include <QFile>
#include <QJsonDocument>
#include <QMutex>
#include <QRegularExpression>
#include <QThreadPool>
#include <chrono>

#include "line.h"
#include "place.h"
#include "settings.h"
#include "waits.h"

using namespace Qt::StringLiterals;
using Clock = std::chrono::steady_clock;

namespace {

constexpr double LONGEST_WAIT = 20; // past this it is better to tell the user than to wait
constexpr std::chrono::seconds ASK_AGAIN(60); // before an online service is asked what it offers again
constexpr std::chrono::seconds RETRY(10); // the same, after it didn't answer

// What was learned about a model while Marmalade is open: how it takes its questions, and how long a conversation it
// turned out to follow.
QMutex guard;
QHash<QString, Manner> manners;
QHash<QString, int> lengths;

struct Latest {
    Target target;
    Clock::time_point until;
    EngineInfo info;
};
std::optional<Latest> latest;
bool checking = false;

QString named(const Target &target)
{
    return target.url + u'\n' + target.model;
}

QString keyProblem(const Target &target)
{
    return target.key.isEmpty() ? u"This service needs your key."_s : u"Your key wasn't accepted."_s;
}

QString unreachable(const Target &target)
{
    if (isLocal(target.url))
        return u"Can't reach the engine at %1. Is it running?"_s.arg(target.url);
    return u"Can't reach %1. Check the address and your internet connection."_s.arg(target.url);
}

[[noreturn]] void refuse(int status, const QString &body, const Target &target)
{
    if (status == 401 || status == 403)
        throw Problem{502, keyProblem(target) + u" Go to Settings, Model."_s};
    const QString said = Wire::serviceSays(body);
    if (status == 429)
        throw Problem{502, u"The service says there are too many requests right now. Try again in a moment. "_s + said};
    if ((status == 400 || status == 413 || status == 422 || status == 500) && Wire::isTooLong(body))
        throw TooLong(Wire::statedLimit(body));
    throw Problem{502, u"The engine answered %1: %2"_s.arg(status).arg(said.isEmpty() ? u"it gave no reason"_s : said)};
}

/// A refusal sent as if it were an answer.
struct Refused {
    QString said;
};

} // namespace

void Model::stream(const Request &request, const Stop &stop, const std::function<bool(const Delta &)> &heard)
{
    const Target &target = request.target;
    const QString known = named(target) + (request.thinking ? *request.thinking ? u"\n1"_s : u"\n0"_s : u"\n-"_s);
    Manner manner;
    {
        const QMutexLocker lock(&guard);
        manner = manners.value(known, Manner{.form = request.toolsInText ? Manner::Text : Manner::Native});
    }
    QSet<QString> names;
    for (const QJsonObject &tool : request.tools)
        names << tool[u"function"][u"name"].toString();
    qsizetype tries = 0;
    Line &line = Line::at(target.url);
    while (true) {
        const QJsonObject body = Wire::write(request, manner);
        Turnstile turn(line, stop);
        Reader reader(names);
        bool begun = false, enough = false;
        QByteArray rest;
        const auto tell = [&](const QList<Delta> &pieces) {
            for (const Delta &piece : pieces) {
                if (!begun) {
                    begun = true;
                    const QMutexLocker lock(&guard);
                    manners[known] = manner;
                }
                if (!enough && !heard(piece))
                    enough = true;
            }
        };
        const auto take = [&](const QByteArray &data) {
            try {
                if (const auto piece = Wire::parseChunk(data))
                    tell(reader.read(*piece));
            } catch (const Problem &problem) {
                if (begun)
                    throw;
                throw Refused{problem.said};
            }
        };
        bool done = false, streams = false;
        Http::Ask ask{.url = QUrl(target.url + u"/chat/completions"_s),
                      .method = "POST",
                      .headers = target.headers(),
                      .body = QJsonDocument(body).toJson(QJsonDocument::Compact),
                      .patience = 600};
        ask.headers["Content-Type"] = "application/json";
        ask.piece = [&](const QByteArray &more) {
            rest += more;
            for (qsizetype end; !done && !enough && (end = rest.indexOf('\n')) >= 0;) {
                const QByteArray one = rest.left(end).trimmed();
                rest.remove(0, end + 1);
                if (!one.startsWith("data:"))
                    continue;
                streams = true;
                const QByteArray data = one.mid(5).trimmed();
                if (data == "[DONE]")
                    done = true;
                else
                    take(data);
            }
            return !done && !enough;
        };
        int status = 0;
        QString said;
        QByteArray later;
        try {
            const Http got = Http::ask(ask, stop);
            if (!got.reached())
                throw Problem{502, unreachable(target)};
            status = got.status;
            said = QString::fromUtf8(got.body);
            later = got.headers.value("retry-after");
            if (status == 200) {
                if (!done && !enough && !rest.trimmed().isEmpty()) {
                    if (rest.startsWith("data:"))
                        take(rest.mid(5).trimmed());
                    else if (!streams) // it doesn't stream
                        take(rest);
                }
                if (!enough)
                    tell(reader.end());
                return;
            }
        } catch (const Refused &refused) {
            status = 400;
            said = refused.said;
        }
        std::optional<double> wait;
        if (status == 429 || status == 502 || status == 503 || status == 529) {
            if (turn.leave(true))
                continue;
            if (tries < Waits::model.size())
                wait = Waits::model[tries++];
            static const QRegularExpression number(uR"(^\d+(\.\d+)?$)"_s);
            if (wait && number.match(QString::fromLatin1(later)).hasMatch())
                wait = qMax(*wait, later.toDouble());
        }
        turn.leave();
        if (wait && *wait <= LONGEST_WAIT) {
            stop.wait(*wait);
            continue;
        }
        const auto changed = Wire::adapt(manner, body, status, said);
        if (!changed)
            refuse(status, said, target);
        manner = *changed;
    }
}

void Model::learnLength(const Target &target, int length)
{
    const QMutexLocker lock(&guard);
    lengths[named(target)] = length;
}

// --- What an engine offers ---

namespace {

/// Whether a model has an ability, from the lists or the yes and no that services give.
std::optional<bool> can(const QJsonObject &entry, const QStringList &names)
{
    for (const QJsonValue &given : {entry[u"capabilities"], entry[u"supported_parameters"]}) {
        if (const QJsonArray list = given.toArray(); !list.isEmpty())
            return std::ranges::any_of(names, [&list](const QString &name) { return list.contains(name); });
        if (const QJsonObject answers = given.toObject(); !answers.isEmpty()) {
            bool stated = false, yes = false;
            for (const QString &name : names)
                if (answers[name].isBool()) {
                    stated = true;
                    yes = yes || answers[name].toBool();
                }
            if (stated)
                return yes;
        }
    }
    return std::nullopt;
}

/// False for models that make pictures, sound or search vectors, as far as the service says.
bool writesText(const QJsonObject &entry)
{
    const QJsonArray makes = entry[u"architecture"][u"output_modalities"].toArray();
    if (!makes.isEmpty() && !makes.contains(u"text"_s))
        return false;
    if (entry[u"capabilities"].isObject() && can(entry, {u"completion_chat"_s, u"completion"_s, u"chat"_s}) == false)
        return false;
    const QString kind = entry[u"type"].toString().toLower();
    static const QStringList others{u"embed"_s, u"image"_s, u"audio"_s, u"rerank"_s, u"moderation"_s};
    return std::ranges::none_of(others, [&kind](const QString &word) { return kind.contains(word); });
}

template<typename T>
QJsonValue maybe(const std::optional<T> &value)
{
    return value ? QJsonValue(*value) : QJsonValue(QJsonValue::Null);
}

QJsonValue maybe(const QString &text)
{
    return text.isEmpty() ? QJsonValue(QJsonValue::Null) : QJsonValue(text);
}

std::optional<int> count(const QJsonValue &value)
{
    return value.isDouble() && value.toInt() > 0 ? std::optional(value.toInt()) : std::nullopt;
}

std::optional<bool> truth(const QJsonValue &value)
{
    return value.isBool() ? std::optional(value.toBool()) : std::nullopt;
}

EngineInfo askNow(const Target &target)
{
    const bool local = isLocal(target.url);
    const double patience = local ? 2 : 8;
    const auto get = [&](const QString &url) {
        return Http::ask({.url = QUrl(url), .headers = target.headers(), .patience = patience});
    };
    const Http got = get(target.url + u"/models"_s);
    if (!got.reached())
        return {.problem = unreachable(target)};
    if (got.status == 401 || got.status == 403)
        return {.problem = keyProblem(target)};
    if (got.status == 404 || got.status == 405 || got.status == 501) // it keeps no list
        return {.online = true, .model = target.model, .modelId = target.model};
    if (got.status != 200)
        return {.problem = u"%1 answered %2."_s.arg(target.url).arg(got.status)};
    const QJsonValue read = readJson(QString::fromUtf8(got.body));
    if (read.isUndefined())
        return {.problem = u"Something answers at %1, but it doesn't offer models. Check the address."_s.arg(target.url)};
    EngineInfo info{.online = true, .offers = Model::parseModels(read)};
    QString shape;
    std::optional<int> context;
    if (local) { // only llama.cpp has this one
        QString base = target.url;
        if (base.endsWith(u"/v1"))
            base.chop(3);
        if (const Http props = get(base + u"/props"_s); props.status == 200) {
            const QJsonObject said = readJson(QString::fromUtf8(props.body)).toObject();
            const auto length = count(said[u"default_generation_settings"][u"n_ctx"]);
            context = length ? length : count(said[u"n_ctx"]);
            shape = said[u"chat_template"].toString();
        }
    }
    const Offer *used = nullptr;
    for (const Offer &offer : std::as_const(info.offers))
        if (offer.id == target.model)
            used = &offer;
    if (!used && info.offers.size() == 1)
        used = &info.offers.constFirst();
    if (!used) { // nothing chosen yet, or an engine without a list
        info.model = info.modelId = info.offers.isEmpty() ? target.model : QString();
        return info;
    }
    info.model = used->name;
    info.modelId = used->id;
    info.context = context ? context : used->context;
    info.tools = shape.isEmpty() ? used->tools : std::optional(shape.contains(u"tools"));
    info.thinking = shape.isEmpty() ? used->thinking : std::optional(shape.contains(u"thinking") || shape.contains(u"reasoning_effort"));
    return info;
}

QString kept()
{
    return dataDir().filePath(u"service.json"_s);
}

/// Keeps what an online service said for the next time Marmalade opens.
void remember(const Target &target, const EngineInfo &info)
{
    QJsonArray offers;
    for (const Offer &offer : info.offers)
        offers << offer.json();
    const QJsonObject said{{u"online"_s, info.online},     {u"model"_s, maybe(info.model)},       {u"context"_s, maybe(info.context)},
                           {u"tools"_s, maybe(info.tools)}, {u"thinking"_s, maybe(info.thinking)}, {u"model_id"_s, maybe(info.modelId)},
                           {u"offers"_s, offers},           {u"problem"_s, maybe(info.problem)}};
    writePrivate(kept(), QJsonDocument(QJsonObject{{u"url"_s, target.url}, {u"model"_s, maybe(target.model)}, {u"info"_s, said}}).toJson());
}

std::optional<EngineInfo> recall(const Target &target)
{
    QFile file(kept());
    if (!file.open(QIODevice::ReadOnly))
        return std::nullopt;
    const QJsonObject said = QJsonDocument::fromJson(file.readAll()).object(), info = said[u"info"].toObject();
    if (said[u"url"].toString() != target.url || said[u"model"].toString() != target.model || info.isEmpty())
        return std::nullopt;
    EngineInfo found{info[u"online"].toBool(),  info[u"model"].toString(),    count(info[u"context"]), truth(info[u"tools"]),
                     truth(info[u"thinking"]), info[u"model_id"].toString(), {},                      info[u"problem"].toString()};
    for (const QJsonValue &one : info[u"offers"].toArray())
        found.offers << Offer{one[u"id"].toString(), one[u"name"].toString(), count(one[u"context"]), truth(one[u"tools"]),
                              truth(one[u"thinking"])};
    return found;
}

EngineInfo askService(const Target &target, bool again)
{
    const EngineInfo info = askNow(target);
    const QMutexLocker lock(&guard);
    if (again && latest && latest->target != target) // another one was chosen in the meantime
        return info;
    if (info.online && (!latest || latest->target != target || latest->info != info))
        remember(target, info);
    latest = Latest{target, Clock::now() + (info.online ? ASK_AGAIN : RETRY), info};
    return info;
}

} // namespace

QJsonObject Offer::json() const
{
    return {{u"id"_s, id}, {u"name"_s, name}, {u"context"_s, maybe(context)}, {u"tools"_s, maybe(tools)}, {u"thinking"_s, maybe(thinking)}};
}

/// A file is named without its folder and ending.
QList<Offer> Model::parseModels(const QJsonValue &data)
{
    QList<Offer> found;
    for (const QJsonValue &one : data.isObject() ? data[u"data"].toArray() : data.toArray()) {
        const QJsonObject entry = one.toObject();
        if (entry.isEmpty() || !writesText(entry))
            continue;
        Offer offer{.id = entry[u"id"].toString()};
        QString name = QString(offer.id).replace(u'\\', u'/').section(u'/', -1);
        if (name.endsWith(u".gguf"))
            name.chop(5);
        if (name.isEmpty())
            continue;
        const QString shown = entry[u"display_name"].toString();
        offer.name = shown.isEmpty() ? name : shown;
        for (const QString &field : {u"context_length"_s, u"max_model_len"_s, u"context_window"_s, u"max_context_length"_s})
            if ((offer.context = count(entry[field])))
                break;
        offer.tools = can(entry, {u"tools"_s, u"function_calling"_s, u"tool_use"_s});
        offer.thinking = can(entry, {u"reasoning"_s, u"thinking"_s, u"reasoning_effort"_s});
        found << offer;
    }
    return found;
}

EngineInfo Model::info(const Target &target)
{
    EngineInfo info;
    if (isLocal(target.url)) {
        info = askNow(target);
    } else {
        QMutexLocker lock(&guard);
        if (!latest)
            if (const auto known = recall(target))
                latest = Latest{target, Clock::time_point(), *known};
        if (latest && latest->target == target && (latest->info.online || Clock::now() < latest->until)) {
            info = latest->info;
            if (Clock::now() >= latest->until && !std::exchange(checking, true))
                QThreadPool::globalInstance()->start([target] {
                    askService(target, true);
                    const QMutexLocker lock(&guard);
                    checking = false;
                });
        } else {
            lock.unlock();
            info = askService(target, false);
        }
    }
    const QMutexLocker lock(&guard);
    const int learned = lengths.value(target.url + u'\n' + info.modelId);
    if (learned && learned < info.context.value_or(learned + 1))
        info.context = learned;
    return info;
}
