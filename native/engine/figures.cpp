// SPDX-License-Identifier: AGPL-3.0-or-later
#include "figures.h"

#include <QHash>
#include <QRegularExpression>
#include <QSet>
#include <algorithm>
#include <cmath>
#include <optional>
#include <set>
#include <vector>

using namespace Qt::StringLiterals;

namespace {

constexpr double CHANCE = 0.25; // the most accidental matches expected near a figure for a match to mean much

QRegularExpression pattern(const QString &what, QRegularExpression::PatternOptions options = {})
{
    return QRegularExpression(what, options | QRegularExpression::UseUnicodePropertiesOption);
}

const QHash<QString, double> &scales()
{
    static const QHash<QString, double> all{{u"k"_s, 1e3},         {u"t"_s, 1e12},       {u"m"_s, 1e6},         {u"b"_s, 1e9},
                                            {u"thousand"_s, 1e3},  {u"million"_s, 1e6},  {u"billion"_s, 1e9},   {u"trillion"_s, 1e12},
                                            {u"mn"_s, 1e6},        {u"mm"_s, 1e6},       {u"bn"_s, 1e9},        {u"tn"_s, 1e12}};
    return all;
}

struct Figure {
    QString text;
    double value;
    double step; // the size of its last written digit
    bool money, percent;
    bool unsure; // 12m is as likely months as millions
};

struct Traced {
    Figure figure;
    int line;
    double value; // exact, where the answer may have rounded it
};

QList<Figure> find(const QString &text)
{
    static const QRegularExpression number = pattern(
        uR"((?:(?<![\w.,-])|(?<=\d-)(?=[$€£]))(?<sign>[-−+]?)\s?(?<symbol>[$€£]?)\s?)"_s
        uR"((?<digits>\d{1,3}(?:,\d{3})+|\d+|(?=\.\d)))"_s
        uR"((?<decimals>\.\d+)?(?<scale>\s?(?:thousand|million|billion|trillion|(?:[KkMmBbTt]|[BbMmTt]n|MM)(?!\w)))?)"_s
        uR"((?<percent>\s?%|\s?percent\b)?(?!\w|[.,]\d))"_s);
    static const QRegularExpression looseSign = pattern(uR"(^[-−+]\s+)"_s); // a list's dash, or a plus between two figures
    QList<Figure> found;
    for (const auto &match : number.globalMatch(text)) {
        const QString decimals = match.captured(u"decimals"), scale = match.captured(u"scale");
        const double value = (match.captured(u"digits").remove(u',') + decimals).toDouble();
        const double times = scales().value(scale.trimmed().toLower(), 1);
        const double step = std::pow(10, -(decimals.isEmpty() ? 0 : double(decimals.size()) - 1)) * times;
        const bool money = !match.captured(u"symbol").isEmpty();
        found << Figure{match.captured().trimmed().remove(looseSign), value * times, step, money, !match.captured(u"percent").isEmpty(),
                        scale == u"m" && !money};
    }
    return found;
}

/// Amounts and percentages are checked. A bare small number or a year is ordinary prose.
bool matters(const Figure &figure)
{
    if (figure.unsure)
        return false;
    if (figure.money || figure.percent)
        return figure.value != 0;
    return figure.step < 1 || (figure.value >= 1000 && !(figure.value >= 1900 && figure.value <= 2100));
}

const QRegularExpression &dates()
{
    static const QRegularExpression all = pattern(uR"(\b\d{4}-\d{2}(?:-\d{2})?\b|\b\d{1,2}/\d{1,2}(?:/\d{2,4})?\b|\b\d{1,2}:\d{2}\b|)"_s
                                                  uR"(\b(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*\.? \d{1,2}(?:st|nd|rd|th)?)"_s
                                                  uR"((?:, \d{4})?\b)"_s);
    return all;
}

QString prose(QString answer)
{
    static const QRegularExpression links = pattern(uR"(https?://[^\s)]+)"_s),
                                    code = pattern(u"```.*?```|`[^`]*`"_s, QRegularExpression::DotMatchesEverythingOption),
                                    marks = pattern(uR"(^\s*(?:\d+[.)]|#+)\s)"_s, QRegularExpression::MultilineOption);
    return answer.replace(code, u" "_s).replace(links, u" "_s).replace(dates(), u" "_s).replace(marks, u" "_s);
}

/// The figures in a result. Company statements say that theirs are in thousands or millions.
void given(QString source, std::set<double> &values)
{
    // Text taken from slides and tables runs together, as in "$361.6$27,199.3Deposits".
    static const QRegularExpression glued = pattern(uR"((?<=\d)(?=[$€£]|[A-Z][a-z]{2}))"_s),
                                    statedIn = pattern(uR"(\bin (thousands|millions|billions)\b)"_s, QRegularExpression::CaseInsensitiveOption);
    source = source.replace(glued, u" "_s).replace(dates(), u" "_s);
    double unit = 1;
    qsizetype from = 0;
    const auto take = [&](qsizetype to) {
        for (const Figure &figure : find(source.sliced(from, to - from))) {
            values.insert(figure.value);
            values.insert(figure.value * unit);
        }
    };
    for (const auto &stated : statedIn.globalMatch(source)) {
        take(stated.capturedStart());
        from = stated.capturedEnd();
        unit = scales().value(stated.captured(1).toLower().chopped(1));
    }
    take(source.size());
}

using Known = std::vector<double>;

/// The known value closest to a figure. In between two, the smaller.
std::optional<double> nearest(const Known &sorted, double value)
{
    const auto above = std::lower_bound(sorted.begin(), sorted.end(), value);
    if (above == sorted.begin())
        return above == sorted.end() ? std::nullopt : std::optional(*above);
    const double below = *std::prev(above);
    return above == sorted.end() || value - below <= *above - value ? below : *above;
}

/// The exact value behind a figure, which the answer may have rounded.
std::optional<double> lookedUp(const Figure &figure, const Known &known)
{
    double slack = figure.step * 0.5 + 1e-9 + figure.value * 1e-9;
    if (figure.step == 1 && std::fmod(figure.value, 10) == 0 && !figure.percent)
        slack = qMax(slack, qMin(5.0, figure.value * 0.01)); // $550 for 550.87
    if (const auto near = nearest(known, figure.value); near && std::abs(figure.value - *near) <= slack)
        return near;
    // Results may hold 0.25 for 25%.
    if (figure.percent)
        if (const auto near = nearest(known, figure.value / 100); near && std::abs(figure.value / 100 - *near) <= slack / 100)
            return figure.value;
    return std::nullopt;
}

/// The same for a bare figure in an answer with a table in, say, $m.
std::optional<double> headed(Figure figure, const std::set<double> &units, const Known &known)
{
    if (!figure.text.back().isDigit())
        return std::nullopt;
    for (const double unit : units) {
        Figure scaled = figure;
        scaled.value *= unit;
        scaled.step *= unit;
        if (const auto value = lookedUp(scaled, known); value && *value != 0)
            return value;
    }
    return std::nullopt;
}

/// The figure worked out again, if one simple step on trusted figures gives it.
///
/// A long answer has so many figures that some step lands on almost any small number. So a match only counts if the
/// results around it are sparse enough that luck is an unlikely reason.
std::optional<double> oneStep(const Figure &figure, int line, const QList<Traced> &trusted)
{
    std::vector<double> amounts, counts, percents, beside;
    for (const Traced &one : trusted)
        (one.figure.percent ? percents : matters(one.figure) ? amounts : counts).push_back(one.value);
    const std::set<double> known(amounts.begin(), amounts.end());
    for (const Traced &one : trusted)
        if (one.line == line && known.contains(one.value))
            beside.push_back(one.value);
    std::set<double> around; // the results that aren't far off
    const auto add = [&](double result) {
        if (result >= figure.value / 2 && result <= figure.value * 2)
            around.insert(std::round(result * 1e6) / 1e6);
    };
    if (figure.percent) {
        const double whole = amounts.empty() ? 0 : std::ranges::max(amounts);
        if (whole != 0)
            for (const double a : amounts)
                add(100 * a / whole);
        for (size_t i = 0; i < beside.size(); ++i)
            for (size_t j = 0; j < beside.size(); ++j)
                if (i != j && beside[j] != 0) {
                    add(100 * beside[i] / beside[j]);
                    add(100 * std::abs(beside[i] - beside[j]) / beside[j]);
                }
        for (const double p : percents) {
            add(p * 12);
            add(p / 12);
        }
    } else {
        for (size_t i = 0; i < amounts.size(); ++i)
            for (size_t j = i + 1; j < amounts.size(); ++j) {
                add(amounts[i] + amounts[j]);
                add(std::abs(amounts[i] - amounts[j]));
            }
        std::set<double> times(counts.begin(), counts.end());
        times.insert(12);
        times.erase(0);
        for (const double a : amounts) {
            for (const double n : times) {
                add(a * n);
                add(a / n);
            }
            for (const double p : percents)
                add(a * p / 100);
        }
        QHash<int, double> lines;
        for (const Traced &one : trusted)
            if (known.contains(one.value))
                lines[one.line] += one.value;
        for (const double sum : std::as_const(lines))
            add(sum);
    }
    const double slack = figure.step * 0.5 + 1e-6;
    std::optional<double> near;
    for (const double result : around)
        if (!near || std::abs(figure.value - result) < std::abs(figure.value - *near))
            near = result;
    if (!near || std::abs(figure.value - *near) > slack)
        return std::nullopt;
    const double byLuck = double(around.size() - 1) * 2 * slack / (figure.value * 1.5);
    return byLuck <= CHANCE ? near : std::nullopt;
}

} // namespace

QStringList Figures::unmatched(const QString &answer, const QStringList &sources, const QList<Said> &said)
{
    std::set<double> values;
    for (const QString &source : sources)
        given(source, values);
    for (const Said &earlier : said)
        for (const Figure &figure : find(prose(earlier.text)))
            if (!earlier.doubted.contains(figure.text))
                values.insert(figure.value);
    const Known known(values.begin(), values.end());

    static const QRegularExpression heading =
        pattern(uR"([$€£]\s?(thousand|million|billion|k|mm|mn|m|bn|b)s?\b)"_s, QRegularExpression::CaseInsensitiveOption);
    std::set<double> units;
    for (const auto &unit : heading.globalMatch(answer))
        units.insert(scales().value(unit.captured(1).toLower()));

    QList<Traced> trusted;
    QList<std::pair<Figure, int>> left;
    for (int line = 0; const QString &text : prose(answer).split(u'\n')) {
        for (const Figure &figure : find(text)) {
            std::optional<double> value = matters(figure) ? lookedUp(figure, known) : figure.value;
            if (!value)
                value = headed(figure, units, known);
            if (value)
                trusted << Traced{figure, line, *value};
            else
                left << std::pair{figure, line};
        }
        ++line;
    }
    while (!left.isEmpty()) {
        QList<Traced> solved;
        QList<std::pair<Figure, int>> still;
        for (const auto &[figure, line] : std::as_const(left)) {
            if (const auto value = oneStep(figure, line, trusted))
                solved << Traced{figure, line, *value};
            else
                still << std::pair{figure, line};
        }
        if (solved.isEmpty())
            break;
        trusted += solved;
        left = still;
    }
    QStringList found;
    for (const auto &[figure, line] : std::as_const(left))
        if (!found.contains(figure.text))
            found << figure.text;
    return found;
}

int Figures::count(const QString &answer)
{
    const QList<Figure> all = find(prose(answer));
    return int(std::ranges::count_if(all, matters));
}
