// SPDX-License-Identifier: AGPL-3.0-or-later
#include "alerts.h"

#include <QFile>
#include <QJsonArray>
#include <QJsonDocument>
#include <QJsonObject>

#include "accounts.h"
#include "insights.h"
#include "place.h"
#include "settings.h"

using namespace Qt::StringLiterals;

QList<Alert> Alerts::fresh(const Db &db)
{
    const QString path = dataDir().filePath(u"told.json"_s), month = Accounts::today().toString(u"yyyy-MM"_s);
    QFile file(path);
    const QJsonObject before = file.open(QIODevice::ReadOnly) ? QJsonDocument::fromJson(file.readAll()).object() : QJsonObject();
    QJsonArray told = before.value(u"month") == month ? before.value(u"told").toArray() : QJsonArray();
    const bool hidden = Settings::load().on(u"hide_amounts");
    const QString currency = Insights::mainCurrency(Accounts::list(db, false));
    QList<Alert> found;
    for (const Insights::Budget &one : Insights::budgets(db)) {
        const QString key = u"%1 %2"_s.arg(one.category).arg(one.monthly);
        if (one.left >= 0 || told.contains(key))
            continue;
        told << key;
        found << Alert{u"%1 is over budget"_s.arg(one.category),
                       hidden ? u"Open Marmalade to see by how much."_s
                              : u"%1 over your %2 for this month."_s.arg(Insights::money(-one.left, currency), Insights::money(one.monthly, currency))};
    }
    if (!found.isEmpty())
        writePrivate(path, QJsonDocument(QJsonObject{{u"month"_s, month}, {u"told"_s, told}}).toJson());
    return found;
}
