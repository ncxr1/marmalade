// SPDX-License-Identifier: AGPL-3.0-or-later
#include "toolkit.h"

#include <algorithm>
#include <cmath>

#include "place.h"
#include "problem.h"

using namespace Qt::StringLiterals;

namespace Toolkit {

[[noreturn]] void wrong(const QString &said)
{
    throw Problem{422, said};
}

// --- Tables and charts ---

bool isNumber(const QVariant &value)
{
    return value.typeId() == QMetaType::LongLong || value.typeId() == QMetaType::Double;
}

QString cell(const QVariant &value)
{
    if (value.typeId() == QMetaType::Nullptr || !value.isValid())
        return {};
    if (value.typeId() == QMetaType::Double) {
        const double number = value.toDouble();
        if (std::abs(number) >= 1)
            return QString::number(number, 'f', 2);
        QString text = QString::number(number, 'f', 4);
        while (text.endsWith(u'0'))
            text.chop(1);
        if (text.endsWith(u'.'))
            text.chop(1);
        return text;
    }
    return value.toString().replace(u'|', u'/').replace(u'\n', u' ').left(120);
}

QString tableText(const Table &table, int most)
{
    if (table.rows.isEmpty())
        return u"No rows."_s;
    QStringList lines{table.columns.join(u" | ")};
    for (const QVariantList &row : table.rows.mid(0, most)) {
        QStringList cells;
        for (const QVariant &value : row)
            cells << cell(value);
        lines << cells.join(u" | ");
    }
    if (table.rows.size() > most || table.more)
        lines << u"(%1 of %2%3 rows shown. Use GROUP BY or LIMIT for totals.)"_s.arg(most)
                     .arg(table.more ? u"more than "_s : QString())
                     .arg(table.rows.size());
    return lines.join(u'\n');
}

QJsonObject tableView(const QString &title, const Table &table, const QStringList &units)
{
    QJsonArray rows;
    for (const QVariantList &row : table.rows)
        rows << QJsonArray::fromVariantList(row);
    return {{u"type"_s, u"table"_s},
            {u"title"_s, title},
            {u"columns"_s, QJsonArray::fromStringList(table.columns)},
            {u"rows"_s, rows},
            {u"units"_s, QJsonArray::fromStringList(units)}};
}

QJsonObject chartView(const QString &kind, const QString &title, const QStringList &labels, const QList<Series> &series,
                      const QString &unit)
{
    QJsonArray all;
    for (const Series &one : series) {
        QJsonArray values;
        for (const double value : one.values)
            values << value;
        all << QJsonObject{{u"name"_s, one.name}, {u"values"_s, values}};
    }
    return {{u"type"_s, u"chart"_s}, {u"chart"_s, kind}, {u"title"_s, title}, {u"labels"_s, QJsonArray::fromStringList(labels)},
            {u"series"_s, all},      {u"unit"_s, unit}};
}

QString unitOf(const Table &table, qsizetype index)
{
    static const QSet<QString> parts{u"pct"_s, u"percent"_s, u"share"_s, u"rate"_s}, counts{u"count"_s, u"number"_s, u"times"_s, u"n"_s, u"shares"_s},
        amounts{u"amount"_s, u"spent"_s, u"spending"_s, u"income"_s, u"balance"_s, u"value"_s, u"cost"_s, u"gain"_s, u"price"_s, u"total"_s,
                u"budget"_s, u"average"_s, u"avg"_s, u"monthly"_s, u"saved"_s, u"net"_s, u"cash"_s, u"left"_s, u"worth"_s};
    bool any = false, fractions = false;
    for (const QVariantList &row : table.rows) {
        const QVariant &value = row[index];
        if (value.typeId() == QMetaType::Nullptr)
            continue;
        if (!isNumber(value))
            return u"text"_s;
        any = true;
        fractions = fractions || value.typeId() == QMetaType::Double;
    }
    if (!any)
        return u"text"_s;
    const QStringList words =
        table.columns[index].toLower().replace(u'(', u' ').replace(u')', u' ').replace(u'_', u' ').split(u' ', Qt::SkipEmptyParts);
    const auto has = [&words](const QSet<QString> &named) { return std::ranges::any_of(words, [&](const QString &word) { return named.contains(word); }); };
    if (has(parts))
        return u"percent"_s;
    if (has(counts))
        return u"number"_s;
    return has(amounts) || fractions ? u"money"_s : u"number"_s;
}

QJsonObject calcView(const QString &text)
{
    return {{u"type"_s, u"calc"_s}, {u"text"_s, text}};
}

// --- What the model gives, and what it is told ---

int numberOf(const QJsonObject &args, const QString &name, int otherwise, int low, int high)
{
    const QJsonValue value = args[name];
    if (value.isUndefined())
        return otherwise;
    bool good = value.isDouble();
    const double number = good ? value.toDouble() : value.toString().trimmed().toDouble(&good);
    if (!good || !std::isfinite(number))
        wrong(name + u" must be a number."_s);
    return int(qBound(double(low), std::trunc(number), double(high)));
}

QJsonObject text(const QString &about)
{
    return {{u"type"_s, u"string"_s}, {u"description"_s, about}};
}

QJsonObject whole(const QString &about)
{
    return {{u"type"_s, u"integer"_s}, {u"description"_s, about}};
}

Label says(const QString &label)
{
    return [label](const QJsonObject &) { return label; };
}

Label says(const QString &label, const QString &name, const QString &otherwise)
{
    return [=](const QJsonObject &args) { return label.arg(filled(args[name]) ? textOf(args[name]) : otherwise).left(120); };
}

} // namespace Toolkit
