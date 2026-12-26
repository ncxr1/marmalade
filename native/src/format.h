// SPDX-License-Identifier: AGPL-3.0-or-later
#pragma once

#include <QList>
#include <QString>
#include <QVariant>

namespace format {

QString money(double value, const QString &currency = QStringLiteral("USD"), int digits = 2);
/// 0.1234 as 12.3%
QString percent(double rate, int digits = 1, bool sign = false);
/// Up to this many decimals.
QString number(double value, int most);
/// A fact about a holding, such as its size or its yearly fee.
QString fact(const QVariant &value, const QString &unit, const QString &currency);
/// A short number for an axis: $1.2K, 40%. `most` is the largest on that axis.
QString axis(double value, const QString &unit, double most, const QString &currency = QStringLiteral("USD"));
QString cell(const QVariant &value, const QString &unit, const QString &currency = QStringLiteral("USD"));
/// Dates and months are written out, anything else stays.
QString label(const QString &text);
QString shortDate(const QString &iso);
/// Round numbers covering the values, for an axis.
QList<double> ticks(double low, double high, int count = 4);
/// Which labels to print along the bottom so that they don't touch.
QList<int> spaced(int count, double room, double each);

} // namespace format
