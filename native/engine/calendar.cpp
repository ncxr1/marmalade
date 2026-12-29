// SPDX-License-Identifier: AGPL-3.0-or-later
#include "calendar.h"

#include <QDateTime>
#include <QJsonArray>
#include <QJsonDocument>
#include <QMutex>

#include "http.h"
#include "place.h"
#include "problem.h"

using namespace Qt::StringLiterals;

namespace {
constexpr int EVERY = 60 * 60; // seconds. The list changes a few times a day, and asks not to be read often
}

QList<Event> eventsThisWeek()
{
    static QMutex guard;
    static QDateTime when;
    static QList<Event> kept;
    const QMutexLocker lock(&guard);
    const QDateTime now = QDateTime::currentDateTimeUtc();
    if (when.isValid() && when.secsTo(now) < EVERY)
        return kept;
    const Http got = Http::ask({.url = QUrl(u"https://nfs.faireconomy.media/ff_calendar_thisweek.json"_s), .patience = 10});
    const QJsonDocument listed = QJsonDocument::fromJson(got.body);
    QList<Event> found;
    bool good = got.status == 200 && listed.isArray();
    for (const QJsonValue &one : listed.array()) {
        const Event event{one[u"title"].toString(),   one[u"country"].toString().toUpper(), one[u"date"].toString(),
                          one[u"impact"].toString(), textOf(one[u"forecast"]),              textOf(one[u"previous"])};
        good = good && !event.title.isEmpty() && !event.impact.isEmpty() && QDateTime::fromString(event.at, Qt::ISODate).isValid();
        found << event;
    }
    if (!good)
        throw Problem{502, u"Forex Factory didn't answer. Try again later."_s};
    when = now;
    return kept = found;
}
