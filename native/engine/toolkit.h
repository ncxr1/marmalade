// SPDX-License-Identifier: AGPL-3.0-or-later
// What the assistant's tools are made of: tables and charts, reading what the model gave, and describing it all to it.
#pragma once

#include <QDate>

#include "query.h"
#include "tools.h"

namespace Toolkit {
[[noreturn]] void wrong(const QString &said);

QString cell(const QVariant &value);
QString tableText(const Table &table, int most);
QJsonObject tableView(const QString &title, const Table &table, const QStringList &units);
struct Series {
    QString name;
    QList<double> values;
};
QJsonObject chartView(const QString &kind, const QString &title, const QStringList &labels, const QList<Series> &series,
                      const QString &unit = QStringLiteral("money"));
QJsonObject calcView(const QString &text);
/// What the numbers in a column are.
QString unitOf(const Table &table, qsizetype index);
bool isNumber(const QVariant &value);

/// A number the model gave, kept between two others.
int numberOf(const QJsonObject &args, const QString &name, int otherwise, int low, int high);

QJsonObject text(const QString &about);
QJsonObject whole(const QString &about);
using Label = std::function<QString(const QJsonObject &)>;
Label says(const QString &label);
/// A label with something the model gave in it.
Label says(const QString &label, const QString &name, const QString &otherwise);
}
