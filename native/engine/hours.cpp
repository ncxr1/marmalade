// SPDX-License-Identifier: AGPL-3.0-or-later
#include "hours.h"

#include <QDateTime>
#include <QHash>
#include <QJsonDocument>
#include <QJsonObject>
#include <QMutex>

#include "http.h"

using namespace Qt::StringLiterals;

namespace {

// In seconds.
constexpr int UNKNOWN = 15 * 60; // when there is no saying whether it was open
constexpr int SETTLE = 20 * 60; // after the close, for the last price to come through
constexpr int SETTLE_FUND = 4 * 60 * 60; // a fund's price is published in the evening

/// The calendar of the exchange in a time zone that Yahoo names.
QString calendarOf(const QString &zone)
{
    static const QHash<QString, QString> all{
        {u"America/New_York"_s, u"XNYS"_s}, {u"America/Toronto"_s, u"XTSE"_s}, {u"Europe/Amsterdam"_s, u"XAMS"_s}, {u"Europe/Berlin"_s, u"XETR"_s},
        {u"Europe/Brussels"_s, u"XBRU"_s},  {u"Europe/Dublin"_s, u"XDUB"_s},   {u"Europe/Lisbon"_s, u"XLIS"_s},    {u"Europe/London"_s, u"XLON"_s},
        {u"Europe/Oslo"_s, u"XOSL"_s},      {u"Europe/Paris"_s, u"XPAR"_s},    {u"Europe/Rome"_s, u"XMIL"_s}};
    return all.value(zone);
}

/// One tool of Time Regulator. Nothing when it can't be reached or won't answer.
std::optional<QJsonObject> call(const QString &tool, const QJsonObject &arguments)
{
    const QJsonObject body{{u"jsonrpc"_s, u"2.0"_s},
                           {u"id"_s, 1},
                           {u"method"_s, u"tools/call"_s},
                           {u"params"_s, QJsonObject{{u"name"_s, tool}, {u"arguments"_s, arguments}}}};
    const Http got = Http::ask({.url = QUrl(u"https://mcp.appliedhorology.com/mcp"_s),
                                .method = "POST",
                                .headers = {{"Content-Type", "application/json"}, {"Accept", "application/json, text/event-stream"}},
                                .body = QJsonDocument(body).toJson(QJsonDocument::Compact),
                                .patience = 4});
    const QJsonValue result = QJsonDocument::fromJson(got.body).object().value(u"result"_s);
    if (got.status != 200 || result[u"isError"].toBool() || !result[u"structuredContent"].isObject())
        return std::nullopt;
    return result[u"structuredContent"].toObject();
}

/// The same question is only asked again after a few minutes.
std::optional<QJsonObject> ask(const QString &tool, const QJsonObject &arguments)
{
    struct Answer {
        QDateTime when;
        std::optional<QJsonObject> said;
    };
    static QMutex guard;
    static QHash<QByteArray, Answer> answers;
    const QByteArray key = tool.toUtf8() + QJsonDocument(arguments).toJson(QJsonDocument::Compact);
    const QDateTime now = QDateTime::currentDateTimeUtc();
    const QMutexLocker lock(&guard); // held while asking, so nobody else asks the same meanwhile
    answers.removeIf([&now](const auto &one) { return one.value().when.secsTo(now) >= Hours::EVERY; });
    if (!answers.contains(key))
        answers[key] = {now, call(tool, arguments)};
    return answers[key].said;
}

} // namespace

bool Hours::due(const QString &zone, const QString &kind, const QString &fetchedAt)
{
    const QDateTime fetched = QDateTime::fromString(fetchedAt, Qt::ISODate).toUTC();
    const qint64 age = fetched.secsTo(QDateTime::currentDateTimeUtc());
    if (age < EVERY)
        return false;
    if (kind == u"crypto")
        return true;
    if (const QString calendar = calendarOf(zone); !calendar.isEmpty()) {
        // A price from just after the close may not be the last one yet.
        const QString since = fetched.addSecs(kind == u"fund" ? -SETTLE_FUND : -SETTLE).toString(u"yyyy-MM-ddTHH:mm:00+00:00"_s);
        if (const auto answer = ask(u"staleness"_s, {{u"timestamp"_s, since}, {u"max_age"_s, u"1s"_s}, {u"exchange"_s, calendar}}))
            return answer->value(u"is_stale"_s).toBool();
    }
    return age >= UNKNOWN;
}

std::optional<bool> Hours::isOpen(const QString &zone)
{
    const QString calendar = calendarOf(zone);
    if (calendar.isEmpty())
        return std::nullopt;
    const auto answer = ask(u"market_status"_s, {{u"exchange"_s, calendar}});
    return answer ? std::optional(answer->value(u"is_open"_s).toBool()) : std::nullopt;
}
