// SPDX-License-Identifier: AGPL-3.0-or-later
#include "library.h"

#include <QJsonDocument>
#include <QMutex>

#include "keys.h"
#include "place.h"
#include "websearch.h"

using namespace Qt::StringLiterals;
using Web::Trouble;

namespace {

constexpr int OFFERED = 6;
constexpr int KEPT = 20;

// What was found and answered lately, so that nothing is paid for twice.
QMutex guard;
QSet<QString> known;
QList<std::pair<QString, std::pair<QString, double>>> answers;

Trouble trouble(int status, const QJsonObject &said)
{
    const QString code = said[u"code"].toString();
    const QJsonValue given = said[u"error"];
    const QString reason = given.isObject() ? given[u"message"].toString() : given.toString();
    if (code == u"THIRD_PARTY_DATA_TERMS_REQUIRED") {
        const QString where = said[u"requiresAction"][u"url"].toString(u"firecrawl.dev"_s);
        return Trouble(u"This source has terms the user has to accept first, at %1. Use another one."_s.arg(where));
    }
    if (status == 401)
        return Trouble(u"Firecrawl didn't accept the key."_s);
    if (status == 402)
        return Trouble(u"Firecrawl says this month's credits are used up."_s);
    if (status == 429)
        return Trouble(u"Firecrawl says there are too many lookups right now."_s);
    return Trouble(u"Firecrawl couldn't do it: %1"_s.arg(!reason.isEmpty() ? reason : !code.isEmpty() ? code : QString::number(status)));
}

QJsonObject call(const QString &key, const QString &provider, const QString &capability, const QJsonObject &options, const Stop &stop)
{
    const QJsonObject body{{u"alexandria"_s, QJsonObject{{u"provider"_s, provider}, {u"capability"_s, capability}, {u"options"_s, options}}}};
    const Http reply = Http::ask({.url = QUrl(Library::HOME.toString() + u"/v2/scrape"_s),
                                  .method = "POST",
                                  .headers = {{"Content-Type", "application/json"}, {"Authorization", "Bearer " + key.toUtf8()}},
                                  .body = QJsonDocument(body).toJson(QJsonDocument::Compact),
                                  .patience = 90},
                                 stop);
    if (!reply.reached())
        throw Trouble(u"Firecrawl couldn't be reached."_s);
    const QJsonObject answer = readJson(QString::fromUtf8(reply.body)).toObject();
    if (reply.status != 200 || answer[u"success"] == false)
        throw trouble(reply.status, answer);
    const QJsonObject result = answer[u"data"][u"alexandria"].toArray().first().toObject();
    if (result.isEmpty())
        throw Trouble(u"Firecrawl gave an answer that can't be read."_s);
    if (const QJsonValue failed = result[u"error"]; failed.isObject() || !failed.toString().isEmpty()) {
        QJsonObject detail = failed.toObject();
        QString reason = failed.isObject() ? failed[u"message"].toString() : failed.toString();
        if (reason.isEmpty())
            reason = failed[u"error"].toString();
        detail[u"error"] = reason.isEmpty() ? u"no reason"_s : reason;
        throw trouble(0, detail);
    }
    return result;
}

QList<QJsonObject> offers(const QString &key, QJsonObject options, const Stop &stop)
{
    options[u"categories"] = QJsonArray{u"finance"_s};
    options[u"level"] = u"tools"_s;
    options[u"expand"] = QJsonArray{u"options"_s, u"response"_s};
    QList<QJsonObject> found;
    for (const QJsonValue &item : call(key, u"firecrawl"_s, u"find-tools"_s, options, stop)[u"data"][u"items"].toArray())
        if (item.toObject().contains(u"provider") && item.toObject().contains(u"capability"))
            found << item.toObject();
    const QMutexLocker lock(&guard);
    for (const QJsonObject &item : std::as_const(found))
        known << item[u"provider"].toString() + u'/' + item[u"capability"].toString();
    return found;
}

} // namespace

QString Library::key()
{
    return Keys::load(HOME.toString());
}

void Library::check(const QString &key)
{
    call(key, u"firecrawl"_s, u"find-tools"_s,
         {{u"categories"_s, QJsonArray{u"finance"_s}}, {u"level"_s, u"tools"_s}, {u"expand"_s, QJsonArray()}, {u"limit"_s, 1}}, {});
}

QList<QJsonObject> Library::find(const QString &key, const QString &need, const Stop &stop)
{
    return offers(key, {{u"query"_s, need}, {u"limit"_s, OFFERED}}, stop);
}

QString Library::price(const QJsonObject &offer)
{
    const QJsonValue cost = offer[u"creditsCost"];
    if (cost.isUndefined() || cost.isNull())
        return u"price not stated"_s;
    return u"%1 credits%2"_s.arg(cost.isString() ? cost.toString() : compact(cost), offer[u"perRecord"].toBool() ? u" for each record"_s : QString());
}

std::pair<QString, double> Library::fetch(const QString &key, const QString &provider, const QString &capability, const QJsonObject &options,
                                          const Stop &stop)
{
    const QString name = provider + u'/' + capability, asked = name + compact(options);
    const auto listed = [&name] {
        const QMutexLocker lock(&guard);
        return known.contains(name);
    };
    {
        const QMutexLocker lock(&guard);
        for (const auto &[question, answer] : std::as_const(answers))
            if (question == asked)
                return {answer.first, 0};
    }
    if (!listed())
        offers(key, {{u"providers"_s, QJsonArray{provider}}, {u"limit"_s, 100}}, stop);
    if (!listed())
        throw Trouble(u"There is no %1. Use find_finance_data to see what there is."_s.arg(name));
    const QJsonObject result = call(key, provider, capability, options, stop);
    const QJsonValue data = result[u"data"];
    const QString text = data.isString() ? data.toString()
        : data.isArray()                 ? QString::fromUtf8(QJsonDocument(data.toArray()).toJson())
        : data.isObject()                ? QString::fromUtf8(QJsonDocument(data.toObject()).toJson())
                                         : compact(data);
    const double cost = result[u"creditsCost"].toDouble();
    const QMutexLocker lock(&guard);
    answers << std::pair{asked, std::pair{text, cost}};
    if (answers.size() > KEPT)
        answers.removeFirst();
    return {text, cost};
}
