// SPDX-License-Identifier: AGPL-3.0-or-later
#include "calc.h"

#include <QHash>
#include <QList>
#include <QRegularExpression>
#include <cmath>
#include <functional>
#include <variant>

#include "problem.h"

using namespace Qt::StringLiterals;

namespace {

constexpr int LONGEST = 2000;
constexpr int DEEPEST = 200; // brackets inside brackets

[[noreturn]] void wrong(const QString &said)
{
    throw Problem{422, said};
}

struct Value {
    double number = 0;
    QList<Value> list = {};
    bool isList = false;
};
using Values = QList<Value>;

double one(const Value &value)
{
    if (value.isList)
        wrong(u"That can't be worked out: a list was given where a number is needed."_s);
    return value.number;
}

void flatten(const Values &values, QList<double> &out)
{
    for (const Value &value : values) {
        if (value.isList)
            flatten(value.list, out);
        else
            out << value.number;
    }
}

QList<double> flat(const Values &values)
{
    QList<double> out;
    flatten(values, out);
    if (out.isEmpty())
        wrong(u"Give at least one number."_s);
    return out;
}

/// A sum without the small errors that adding many numbers brings.
double total(const QList<double> &numbers)
{
    double sum = 0, lost = 0;
    for (const double number : numbers) {
        const double next = sum + number;
        lost += std::abs(sum) >= std::abs(number) ? (sum - next) + number : (number - next) + sum;
        sum = next;
    }
    return sum + lost;
}

double divide(double a, double b)
{
    if (b == 0)
        wrong(u"That divides by zero."_s);
    return a / b;
}

double power(double base, double exponent)
{
    if (std::abs(exponent) > 5000 || std::abs(base) > 1e100)
        wrong(u"That power is too large."_s);
    if (base == 0 && exponent < 0)
        wrong(u"That divides by zero."_s);
    const double result = std::pow(base, exponent);
    if (std::isnan(result))
        wrong(u"That has no real answer."_s);
    return result;
}

/// How many payments it takes to pay off `present`.
double nper(double rate, double payment, double present)
{
    if (rate == 0)
        return divide(present, payment);
    if (payment <= present * rate)
        wrong(u"That payment never pays it off: it doesn't cover the interest."_s);
    return -std::log(1 - present * rate / payment) / std::log(1 + rate);
}

double npv(double rate, const QList<double> &flows)
{
    QList<double> worth;
    for (int n = 0; const double flow : flows)
        worth << divide(flow, std::pow(1 + rate, n++));
    return total(worth);
}

/// The rate at which npv is zero.
double irr(const QList<double> &flows)
{
    double low = -0.9999, high = 1;
    if (!std::ranges::any_of(flows, [](double f) { return f > 0; }) || !std::ranges::any_of(flows, [](double f) { return f < 0; }))
        wrong(u"irr needs at least one payment out and one in."_s);
    while (npv(low, flows) * npv(high, flows) > 0) {
        high *= 2;
        if (high > 1e6)
            wrong(u"No rate fits those flows."_s);
    }
    for (int turn = 0; turn < 200; ++turn) {
        const double middle = (low + high) / 2;
        if (npv(low, flows) * npv(middle, flows) <= 0)
            high = middle;
        else
            low = middle;
    }
    return (low + high) / 2;
}

/// Rounds the way people write it: half goes to the even neighbor, going by the number as it is written.
double rounded(double value, int digits)
{
    if (digits < 0) {
        const double unit = std::pow(10, -digits);
        return std::nearbyint(value / unit) * unit;
    }
    return QString::number(value, 'f', qMin(digits, 15)).toDouble();
}

struct Function {
    int least, most;
    std::function<double(const Values &)> work;
};

/// The numbers of a call, with what was left out filled in.
double at(const Values &given, int index, double otherwise = 0)
{
    return index < given.size() ? one(given[index]) : otherwise;
}

const QList<std::pair<QString, Function>> &functions()
{
    constexpr int ANY = 10000;
    static const auto average = [](const Values &v) {
        const QList<double> all = flat(v);
        return total(all) / double(all.size());
    };
    static const auto log = [](const Values &v) {
        if (at(v, 0) <= 0)
            wrong(u"That can't be worked out: expected a positive input"_s);
        return v.size() > 1 ? divide(std::log(at(v, 0)), std::log(at(v, 1))) : std::log(at(v, 0));
    };
    static const QList<std::pair<QString, Function>> all{
        {u"sum"_s, {0, ANY, [](const Values &v) { return total(flat(v)); }}},
        {u"min"_s, {0, ANY, [](const Values &v) { return std::ranges::min(flat(v)); }}},
        {u"max"_s, {0, ANY, [](const Values &v) { return std::ranges::max(flat(v)); }}},
        {u"average"_s, {0, ANY, average}},
        {u"avg"_s, {0, ANY, average}},
        {u"mean"_s, {0, ANY, average}},
        {u"abs"_s, {1, 1, [](const Values &v) { return std::abs(at(v, 0)); }}},
        {u"round"_s, {1, 2, [](const Values &v) { return rounded(at(v, 0), int(at(v, 1))); }}},
        {u"sqrt"_s,
         {1, 1,
          [](const Values &v) {
              if (at(v, 0) < 0)
                  wrong(u"That can't be worked out: expected a nonnegative input"_s);
              return std::sqrt(at(v, 0));
          }}},
        {u"ln"_s, {1, 2, log}},
        {u"log"_s, {1, 2, log}},
        {u"exp"_s, {1, 1, [](const Values &v) { return std::exp(at(v, 0)); }}},
        // Payment each period that pays off a present value. The rate is per period, 0.06/12 for 6%.
        {u"pmt"_s,
         {3, 4,
          [](const Values &v) {
              const double rate = at(v, 0), periods = at(v, 1), present = at(v, 2), future = at(v, 3);
              if (rate == 0)
                  return divide(present + future, periods);
              const double growth = std::pow(1 + rate, periods);
              return divide((present * growth + future) * rate, growth - 1);
          }}},
        // What a start amount and equal payments at the end of each period grow to.
        {u"fv"_s,
         {3, 4,
          [](const Values &v) {
              const double rate = at(v, 0), periods = at(v, 1), payment = at(v, 2), present = at(v, 3);
              if (rate == 0)
                  return present + payment * periods;
              const double growth = std::pow(1 + rate, periods);
              return present * growth + payment * (growth - 1) / rate;
          }}},
        // What equal future payments are worth today.
        {u"pv"_s,
         {3, 4,
          [](const Values &v) {
              const double rate = at(v, 0), periods = at(v, 1), payment = at(v, 2), future = at(v, 3);
              if (rate == 0)
                  return payment * periods + future;
              const double growth = std::pow(1 + rate, -periods);
              return payment * (1 - growth) / rate + future * growth;
          }}},
        {u"nper"_s, {3, 3, [](const Values &v) { return nper(at(v, 0), at(v, 1), at(v, 2)); }}},
        // All the interest paid until it is paid off. The last payment is only what is left.
        {u"interest"_s,
         {3, 3,
          [](const Values &v) {
              const double rate = at(v, 0), payment = at(v, 1), present = at(v, 2);
              const double whole = std::floor(nper(rate, payment, present) + 1e-9), grown = std::pow(1 + rate, whole);
              const double left = present * grown - payment * (rate != 0 ? (grown - 1) / rate : whole);
              return payment * whole + left * (1 + rate) - present;
          }}},
        {u"npv"_s, {2, ANY, [](const Values &v) { return npv(at(v, 0), flat(v.mid(1))); }}},
        {u"irr"_s, {1, ANY, [](const Values &v) { return irr(flat(v)); }}},
        // Yearly growth rate between two values.
        {u"cagr"_s,
         {3, 3,
          [](const Values &v) {
              if (at(v, 0) <= 0 || at(v, 1) <= 0 || at(v, 2) <= 0)
                  wrong(u"cagr needs positive values and years."_s);
              return std::pow(at(v, 1) / at(v, 0), 1 / at(v, 2)) - 1;
          }}},
        {u"pct_change"_s, {2, 2, [](const Values &v) { return divide(at(v, 1) - at(v, 0), std::abs(at(v, 0))); }}},
    };
    return all;
}

/// Reads and works out an expression from left to right.
class Work {
public:
    explicit Work(const QString &text) : m_text(text) {}

    Value all()
    {
        const Value value = sum();
        skip();
        if (m_at < m_text.size())
            invalid();
        return value;
    }

private:
    [[noreturn]] static void invalid() { wrong(u"That isn't a valid expression."_s); }

    void skip()
    {
        while (m_at < m_text.size() && m_text[m_at].isSpace())
            ++m_at;
    }

    bool take(QStringView mark)
    {
        skip();
        if (!QStringView(m_text).sliced(m_at).startsWith(mark))
            return false;
        m_at += mark.size();
        return true;
    }

    Value sum()
    {
        Value value = product();
        while (true) {
            if (take(u"+"))
                value = {one(value) + one(product())};
            else if (take(u"-"))
                value = {one(value) - one(product())};
            else
                return value;
        }
    }

    Value product()
    {
        Value value = sign();
        while (true) {
            if (take(u"//"))
                value = {std::floor(divide(one(value), one(sign())))};
            else if (take(u"/"))
                value = {divide(one(value), one(sign()))};
            else if (take(u"%")) {
                const double a = one(value), b = one(sign());
                value = {a - b * std::floor(divide(a, b))};
            } else if (!QStringView(m_text).sliced(m_at).trimmed().startsWith(u"**") && take(u"*"))
                value = {one(value) * one(sign())};
            else
                return value;
        }
    }

    Value sign()
    {
        const Deeper deeper(*this);
        if (take(u"-"))
            return {-one(sign())};
        if (take(u"+"))
            return {one(sign())};
        const Value base = part();
        if (take(u"**"))
            return {power(one(base), one(sign()))};
        return base;
    }

    Value part()
    {
        skip();
        if (m_at >= m_text.size())
            invalid();
        const QChar next = m_text[m_at];
        if (next == u'(' || next == u'[') {
            ++m_at;
            const QStringView close = next == u'(' ? QStringView(u")") : QStringView(u"]");
            bool commas = false;
            Values inside = listed(close, commas);
            if (next == u'(' && !commas) {
                if (inside.isEmpty())
                    invalid();
                return inside.first();
            }
            return {0, inside, true};
        }
        static const QRegularExpression number(uR"((?:\d[\d_]*\.?\d*|\.\d+)(?:[eE][+-]?\d+)?)"_s), word(uR"([^\W\d]\w*)"_s);
        const auto options = QRegularExpression::AnchorAtOffsetMatchOption;
        if (const auto found = number.match(m_text, m_at, QRegularExpression::NormalMatch, options); found.hasMatch()) {
            m_at = found.capturedEnd();
            if (m_at < m_text.size() && (m_text[m_at].isLetter() || m_text[m_at].isDigit()))
                invalid();
            return {found.captured().remove(u'_').toDouble()};
        }
        if (const auto found = word.match(m_text, m_at, QRegularExpression::NormalMatch, options); found.hasMatch()) {
            m_at = found.capturedEnd();
            if (!take(u"("))
                wrong(u"Only numbers, + - * / ** ( ) and the listed functions work."_s);
            bool commas = false;
            return {call(found.captured(), listed(u")", commas))};
        }
        invalid();
    }

    Values listed(QStringView close, bool &commas)
    {
        Values inside;
        while (!take(close)) {
            inside << sum();
            if (take(u","))
                commas = true;
            else if (!take(close))
                invalid();
            else
                break;
        }
        return inside;
    }

    static double call(const QString &name, const Values &given)
    {
        QStringList names;
        for (const auto &[known, function] : functions()) {
            if (known == name) {
                if (given.size() < function.least || given.size() > function.most)
                    wrong(u"That can't be worked out: %1 was given %2 values"_s.arg(name).arg(given.size()));
                return function.work(given);
            }
            names << known;
        }
        wrong(u"There is no function %1. There are: %2."_s.arg(name, names.join(u", ")));
    }

    struct Deeper {
        explicit Deeper(Work &work) : m_work(work)
        {
            if (++m_work.m_deep > DEEPEST)
                invalid();
        }
        ~Deeper() { --m_work.m_deep; }
        Work &m_work;
    };

    QString m_text;
    qsizetype m_at = 0;
    int m_deep = 0;
};

} // namespace

double calculate(const QString &expression)
{
    QString text = expression.trimmed();
    if (text.startsWith(u'='))
        text.remove(0, 1);
    if (text.size() > LONGEST)
        wrong(u"That is too long."_s);
    text.replace(u'×', u'*').replace(u'÷', u'/').replace(u'−', u'-').replace(u"^"_s, u"**"_s);
    static const QRegularExpression currency(u"[$€£]"_s), thousands(uR"((?<=\d),(?=\d{3}(?!\d))(?![^\[(]*\)))"_s),
        percent(uR"((\d+(?:\.\d+)?)\s*%(?!\s*[\d(]))"_s);
    text.remove(currency).remove(thousands).replace(percent, uR"((\1/100))"_s);
    const Value result = Work(text).all();
    if (result.isList || !std::isfinite(result.number))
        wrong(u"The result is not one number."_s);
    return result.number;
}
