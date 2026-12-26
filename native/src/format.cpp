// SPDX-License-Identifier: AGPL-3.0-or-later
#include "format.h"

#include <QDate>
#include <QHash>
#include <QLocale>
#include <cmath>

using namespace Qt::StringLiterals;

namespace format {
namespace {

const QLocale US(QLocale::English, QLocale::UnitedStates);

const QHash<QString, QString> SYMBOLS{
    {u"USD"_s, u"$"_s},   {u"EUR"_s, u"€"_s},   {u"GBP"_s, u"£"_s},   {u"JPY"_s, u"¥"_s},   {u"CAD"_s, u"CA$"_s},
    {u"AUD"_s, u"A$"_s},  {u"NZD"_s, u"NZ$"_s}, {u"HKD"_s, u"HK$"_s}, {u"MXN"_s, u"MX$"_s}, {u"BRL"_s, u"R$"_s},
    {u"INR"_s, u"₹"_s},   {u"KRW"_s, u"₩"_s},   {u"CNY"_s, u"CN¥"_s}, {u"ILS"_s, u"₪"_s},
};

QString symbol(const QString &currency) { return SYMBOLS.value(currency, currency + u' '); }

QString trimmed(double value, int most)
{
    QString text = US.toString(value, 'f', most);
    if (text.contains(u'.')) {
        while (text.endsWith(u'0'))
            text.chop(1);
        if (text.endsWith(u'.'))
            text.chop(1);
    }
    return text;
}

QString compact(double value, int digits = 1)
{
    static const QList<std::pair<double, QString>> units{{1e12, u"T"_s}, {1e9, u"B"_s}, {1e6, u"M"_s}, {1e3, u"K"_s}};
    for (const auto &[size, name] : units) {
        if (std::abs(value) >= size)
            return trimmed(value / size, digits) + name;
    }
    return trimmed(value, digits);
}

} // namespace

QString number(double value, int most) { return trimmed(value, most); }

QString percent(double rate, int digits, bool sign)
{
    const QString text = US.toString(rate * 100, 'f', digits);
    const bool zero = text.toDouble() == 0;
    return (sign && !zero && rate > 0 ? u"+"_s : QString()) + (zero ? US.toString(0.0, 'f', digits) : text) + u'%';
}

QString fact(const QVariant &value, const QString &unit, const QString &currency)
{
    if (value.typeId() == QMetaType::QString)
        return label(value.toString());
    const double n = value.toDouble();
    if (unit == u"percent")
        return US.toString(n, 'f', 2) + u'%';
    if (unit == u"price")
        return money(n, currency, std::abs(n) < 1 ? 4 : 2);
    const QString size = std::abs(n) >= 1e6 ? compact(std::abs(n), 2) : trimmed(std::abs(n), 2);
    return (n < 0 ? u"-"_s : QString()) + (unit == u"money" ? symbol(currency) : QString()) + size;
}

QString money(double value, const QString &currency, int digits)
{
    const double shown = std::abs(value) < 0.5 / std::pow(10, digits) ? 0 : value;
    return (shown < 0 ? u"-"_s : QString()) + symbol(currency) + US.toString(std::abs(shown), 'f', digits);
}

QString axis(double value, const QString &unit, double most, const QString &currency)
{
    if (unit == u"percent")
        return trimmed(value, 2) + u'%';
    const QString size = most >= 10000 ? compact(std::abs(value)) : trimmed(std::abs(value), 3);
    return (value < 0 ? u"-"_s : QString()) + (unit == u"money" ? symbol(currency) : QString()) + size;
}

QString cell(const QVariant &value, const QString &unit, const QString &currency)
{
    if (value.isNull() || !value.isValid())
        return {};
    if (value.typeId() == QMetaType::QString)
        return label(value.toString());
    const double n = value.toDouble();
    if (unit == u"money")
        return money(n, currency);
    if (unit == u"percent")
        return US.toString(n, 'f', 1) + u'%';
    if (unit == u"big")
        return std::abs(n) >= 10000 ? compact(n) : trimmed(n, 2);
    return trimmed(n, 4);
}

QString shortDate(const QString &iso) { return US.toString(QDate::fromString(iso.left(10), Qt::ISODate), u"MMM d"_s); }

QString label(const QString &text)
{
    if (text.size() == 7) {
        if (const QDate month = QDate::fromString(text + u"-01"_s, Qt::ISODate); month.isValid())
            return US.toString(month, u"MMM yyyy"_s);
    }
    if (text.size() == 10) {
        if (const QDate day = QDate::fromString(text, Qt::ISODate); day.isValid())
            return US.toString(day, u"MMM d, yyyy"_s);
    }
    return text;
}

QList<double> ticks(double low, double high, int count)
{
    if (low == high) {
        if (low == 0)
            return {0, 1};
        low = std::min(0.0, low);
        high = std::max(0.0, high);
    }
    const double rough = (high - low) / count;
    const double power = std::pow(10, std::floor(std::log10(rough)));
    double step = 10 * power;
    for (const double n : {1.0, 2.0, 2.5, 5.0}) {
        if (n * power >= rough) {
            step = n * power;
            break;
        }
    }
    QList<double> out;
    for (double n = std::floor(low / step); n <= std::ceil(high / step - 1e-9); ++n)
        out << QString::number(n * step, 'g', 12).toDouble();
    return out;
}

QList<int> spaced(int count, double room, double each)
{
    const int most = std::max(1, int(room / each));
    const int step = std::max(1, (count + most - 1) / most);
    QList<int> out;
    for (int i = count - 1; i >= 0; i -= step)
        out.prepend(i); // the newest one is always named
    return out;
}

} // namespace format
