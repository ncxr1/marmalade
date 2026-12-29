// SPDX-License-Identifier: AGPL-3.0-or-later
#include "market_tools.h"

#include <QRegularExpression>
#include <algorithm>
#include <cmath>
#include <numeric>

#include "accounts.h"
#include "box.h"
#include "calendar.h"
#include "insights.h"
#include "market.h"
#include "place.h"
#include "portfolio.h"
#include "problem.h"
#include "programs.h"
#include "toolkit.h"
#include "valuation.h"

using namespace Qt::StringLiterals;
using namespace Toolkit;
using Insights::cents;
using Insights::commas;
using Insights::money;

namespace {

using Number = std::optional<double>;

constexpr int SYMBOLS = 10; // at once
const QString TEXT = u"text"_s, MONEY = u"money"_s, PERCENT = u"percent"_s;

QString percent(const Number &value)
{
    return value ? QString::number(*value * 100, 'f', 1) + u'%' : u"unknown"_s;
}

QString signedPercent(double value) // already in percent
{
    return (value < 0 ? QString() : u"+"_s) + QString::number(value, 'f', 1) + u'%';
}

QVariant maybe(const Number &value)
{
    return value ? QVariant(*value) : QVariant::fromValue(nullptr);
}

/// A saved time on the user's own clock. A plain date stays as it is.
QString when(const QString &moment)
{
    return moment.contains(u'T') ? QDateTime::fromString(moment, Qt::ISODate).toLocalTime().toString(u"yyyy-MM-dd HH:mm"_s) : moment;
}

/// The ticker symbols in an argument, whether it is a list, plain text or a list as text.
QStringList symbolsIn(const QJsonObject &args, const QString &name = u"symbols"_s, int most = SYMBOLS)
{
    static const QRegularExpression written(u"[^\\s,;|()\\[\\]{}\"'`]+"_s);
    QStringList found;
    for (const auto &one : written.globalMatch(textOf(filled(args[name]) ? args[name] : args[u"symbol"])))
        if (const QString symbol = Market::yahooSymbol(one.captured()); !found.contains(symbol))
            found << symbol;
    if (found.isEmpty())
        wrong(name + u" is missing."_s);
    if (found.size() > most)
        wrong(u"That is %1 symbols. Give at most %2 at once."_s.arg(found.size()).arg(most));
    return found;
}

QStringList missingFrom(const QStringList &symbols, const auto &found)
{
    QStringList missing = symbols;
    missing.removeIf([&found](const QString &symbol) { return found.contains(symbol); });
    return missing;
}

Result quote(const QJsonObject &args, Setup &)
{
    const QStringList symbols = symbolsIn(args);
    const QHash<QString, Quote> found = Market::quotes(Db::open(), symbols);
    const QStringList missing = missingFrom(symbols, found);
    if (found.isEmpty())
        wrong(u"No price found for %1. Check the ticker symbol."_s.arg(missing.join(u", ")));
    Table table{{u"Symbol"_s, u"Name"_s, u"Price"_s, u"Today"_s}, {}};
    QStringList lines;
    for (const QString &symbol : symbols) {
        if (!found.contains(symbol))
            continue;
        const Quote one = found[symbol];
        const Number change = one.before.value_or(0) ? Number(one.price / *one.before - 1) : std::nullopt;
        table.rows << QVariantList{one.symbol, one.name, one.price, maybe(change ? Number(*change * 100) : std::nullopt)};
        lines << one.symbol + u' ' + one.name + u": "_s + money(one.price, one.currency) + u", today "_s + percent(change) + u", "_s + one.kind
                     + (one.sector.isEmpty() ? QString() : u", "_s + one.sector) + u" ("_s + one.source + u", "_s + when(one.fetchedAt) + u')';
    }
    if (!missing.isEmpty())
        lines << u"Not found: "_s + missing.join(u", ");
    return {lines.join(u'\n'), tableView(u"Prices"_s, table, {TEXT, TEXT, MONEY, PERCENT})};
}

Result priceHistory(const QJsonObject &args, Setup &)
{
    const QStringList symbols = symbolsIn(args, u"symbols"_s, 6);
    const QString period = filled(args[u"period"]) ? textOf(args[u"period"]).toLower() : u"1y"_s;
    const auto days = Market::daysIn(period);
    if (!days) {
        QStringList names;
        for (const Market::Range &range : Market::ranges())
            names << range.name;
        wrong(u"period must be one of %1."_s.arg(names.join(u", ")));
    }
    const QHash<QString, Closes> found = Market::history(Db::open(), symbols, *days);
    if (found.isEmpty())
        wrong(u"No price history found for %1."_s.arg(symbols.join(u", ")));
    QStringList there = symbols, all;
    there.removeIf([&found](const QString &symbol) { return !found.contains(symbol); });
    QHash<QString, QHash<QString, double>> closes;
    for (const QString &symbol : std::as_const(there))
        for (const auto &[day, close] : found[symbol])
            closes[symbol][day] = close;
    for (const auto &[day, close] : found[there.first()]) // the days every one of them traded
        if (std::ranges::all_of(there, [&](const QString &symbol) { return closes[symbol].contains(day); }))
            all << day;
    if (all.isEmpty())
        wrong(u"These were never traded on the same day. Ask about them one at a time."_s);
    const qsizetype step = qMax(qsizetype(1), all.size() / 260);
    QStringList dates;
    for (qsizetype at = 0; at < all.size(); at += step)
        dates << all[at];
    if (dates.last() != all.last())
        dates << all.last();
    const bool many = there.size() > 1;
    QStringList lines;
    QList<Series> series;
    for (const QString &symbol : std::as_const(there)) {
        const Closes points = found[symbol];
        const auto low = std::ranges::min_element(points, {}, &std::pair<QString, double>::second),
                   high = std::ranges::max_element(points, {}, &std::pair<QString, double>::second);
        const double first = closes[symbol][dates.first()], last = closes[symbol][dates.last()];
        const auto on = [](double value, const QString &day) { return QString::number(value, 'f', 2) + u" on "_s + day; };
        lines << symbol + u": "_s + on(first, dates.first()) + u" to "_s + on(last, dates.last()) + u", "_s + percent(last / first - 1)
                     + u" with dividends; low "_s + on(low->second, low->first) + u", high "_s + on(high->second, high->first);
        QList<double> values;
        for (const QString &day : std::as_const(dates))
            values << cents(many ? (closes[symbol][day] / first - 1) * 100 : closes[symbol][day]);
        series << Series{symbol, values};
    }
    const QString title = u"%1, last %2"_s.arg(there.join(u", "), Market::spoken(period));
    return {lines.join(u'\n'), chartView(u"line"_s, title, dates, series, many ? PERCENT : MONEY)};
}

Result returnHistory(const QJsonObject &args, Setup &)
{
    const QString since = textOf(args[u"since"]).trimmed();
    std::optional<int> days;
    if (!since.isEmpty()) {
        const QDate first = QDate::fromString(since, Qt::ISODate);
        if (!first.isValid())
            wrong(u"Give since as YYYY-MM-DD."_s);
        days = int(qMax(qint64(1), first.daysTo(Accounts::today())));
    }
    const auto found = Portfolio::performance(Db::open(), days);
    if (!found)
        wrong(u"There is no record of the user's investments or their prices yet."_s);
    if (found->own.size() < 2)
        wrong(u"Performance has only been recorded since %1, too short."_s.arg(found->since));
    const Closes &own = found->own, &market = found->benchmark;
    QStringList lines{u"The chart is on screen. %1 to %2: the user %3, S&P 500 %4, %5 percentage points apart. The record starts on %6. Money put "
                      "in or taken out doesn't count as a gain or a loss."_s.arg(own.first().first, own.last().first, percent(found->change),
                                                                                 percent(found->benchmarkChange),
                                                                                 QString::number(std::abs(found->change - found->benchmarkChange) * 100, 'f', 1),
                                                                                 found->since),
                      u"Each month's own return:"_s, u"month | user | S&P 500"_s};
    qsizetype before = 0;
    for (qsizetype at = 0; at < own.size(); ++at) {
        const QString month = own[at].first.left(7);
        if (at == 0 || (at + 1 < own.size() && own[at + 1].first.startsWith(month)))
            continue; // only the last day of each month, and not the day it starts from
        const auto grown = [&](const Closes &points) { return percent((100 + points[at].second) / (100 + points[before].second) - 1); };
        lines << month + u" | "_s + grown(own) + u" | "_s + grown(market);
        before = at;
    }
    QStringList dates;
    Series user{u"You"_s, {}}, other{u"S&P 500"_s, {}};
    for (qsizetype at = 0; at < own.size(); ++at) {
        dates << own[at].first;
        user.values << own[at].second;
        other.values << market[at].second;
    }
    return {lines.join(u'\n'), chartView(u"line"_s, u"Your return and the S&P 500"_s, dates, {user, other}, PERCENT)};
}

Result dividends(const QJsonObject &args, Setup &)
{
    const QStringList symbols = symbolsIn(args);
    const int thisYear = Accounts::today().year(), first = thisYear - numberOf(args, u"years"_s, 5, 1, 20);
    QStringList lines{u"Dividends per share, by calendar year. %1 is only up to today."_s.arg(thisYear)}, units{TEXT};
    Table table{{u"Symbol"_s}, {}};
    for (int year = first; year <= thisYear; ++year) {
        table.columns << QString::number(year);
        units << MONEY;
    }
    for (const QString &symbol : symbols) {
        const Closes paid = Market::dividends(symbol);
        if (paid.isEmpty()) {
            lines << symbol + u": no dividends on record"_s;
            continue;
        }
        QVariantList row{symbol};
        QStringList parts;
        for (int year = first; year <= thisYear; ++year) {
            double sum = 0;
            int count = 0;
            for (const auto &[day, value] : paid) {
                if (day.startsWith(u"%1-"_s.arg(year))) {
                    sum += value;
                    ++count;
                }
            }
            row << maybe(count ? Number(QString::number(sum, 'f', 4).toDouble()) : std::nullopt);
            parts << u"%1: %2 (%3 payment%4)"_s.arg(QString::number(year), QString::number(sum, 'f', 4), QString::number(count),
                                                   count == 1 ? QString() : u"s"_s);
        }
        lines << u"%1: %2. Last paid %3 on %4"_s.arg(symbol, parts.join(u"; "), QString::number(paid.last().second, 'f', 4), paid.last().first);
        table.rows << row;
    }
    return {lines.join(u'\n'), table.rows.isEmpty() ? QJsonValue() : QJsonValue(tableView(u"Dividends per share"_s, table, units))};
}

Result financials(const QJsonObject &args, Setup &)
{
    const Financials found = Market::financials(symbolsIn(args).first(), textOf(args[u"period"]) == u"quarterly");
    QStringList lines{u"%1 (%2), %3, from Yahoo Finance, which has no more than these %4 periods"_s.arg(found.name, found.symbol, found.currency)
                          .arg(found.periods.size()),
                      u"period ending | "_s + found.periods.join(u" | ")},
        units{TEXT};
    Table table{QStringList{QString()} + found.periods, {}};
    for (qsizetype at = 0; at < found.periods.size(); ++at)
        units << u"big"_s;
    for (const auto &[name, values] : found.rows) {
        QVariantList row{name};
        QStringList shown;
        for (const Number &value : values) {
            row << maybe(value);
            shown << (!value ? QString() : std::abs(*value) < 1000 ? commas(*value, 2) : commas(*value / 1e6, 0) + u'M');
        }
        table.rows << row;
        lines << name + u" | "_s + shown.join(u" | ");
    }
    for (const auto &[name, value] : found.facts)
        lines << name + u": "_s + commas(value, 2);
    return {lines.join(u'\n'), tableView(found.name, table, units)};
}

// --- Companies ---

/// What there is on each, and the ones there is nothing on.
std::pair<QList<Details>, QStringList> allDetails(const QStringList &symbols)
{
    QList<std::optional<Details>> found(symbols.size());
    std::optional<Details> *const places = found.data();
    Programs::together(symbols.size(), 5, [&](qsizetype at) {
        try {
            places[at] = Market::details(symbols.at(at));
        } catch (const Problem &) {
        }
    });
    QList<Details> there;
    QStringList missing;
    for (qsizetype at = 0; at < symbols.size(); ++at) {
        if (found.at(at))
            there << *found.at(at);
        else
            missing << symbols.at(at);
    }
    return {there, missing};
}

/// A measure that companies are compared by, for the ones that have it.
QList<Fact> measure(const QString &name, const QList<Details> &found)
{
    QList<Fact> all;
    for (const Details &one : found)
        if (one.kind == u"stock")
            for (const Fact &fact : one.facts + one.more)
                if (fact.name == name && fact.value.isDouble())
                    all << fact;
    return all;
}

double averageOf(const QList<Fact> &facts)
{
    return std::accumulate(facts.begin(), facts.end(), 0.0, [](double sum, const Fact &one) { return sum + one.value.toDouble(); })
        / double(facts.size());
}

/// The averages of several companies, and without the first, which is often the one that the others are compared with.
QString averages(const QList<Details> &found)
{
    static const QStringList names{u"P/E, last 12 months"_s, u"P/E, next 12 months"_s, u"Price to book"_s, u"Return on equity"_s,
                                   u"EV/EBITDA"_s, u"Dividend yield"_s, u"Profit margin"_s};
    QStringList lines;
    for (const QString &name : names) {
        const QList<Fact> everyone = measure(name, found), others = measure(name, found.mid(1));
        if (others.size() < 2)
            continue;
        const QString unit = everyone.first().unit == PERCENT ? u"%"_s : QString();
        lines << u"%1: without %2 %3%4, with it %5%4"_s.arg(name, found.first().symbol, QString::number(averageOf(others), 'f', 2), unit,
                                                           QString::number(averageOf(everyone), 'f', 2));
    }
    return lines.isEmpty() ? QString() : u"Averages:\n"_s + lines.join(u'\n');
}

Result details(const QJsonObject &args, Setup &)
{
    const auto [found, missing] = allDetails(symbolsIn(args));
    if (found.isEmpty())
        wrong(u"Nothing found for %1. Check the ticker symbol."_s.arg(missing.join(u", ")));
    QStringList texts;
    if (const QString compared = averages(found); !compared.isEmpty())
        texts << compared;
    Table table{{u"Symbol"_s, QString(), u"Value"_s}, {}};
    for (const Details &one : found) {
        QList<std::pair<QString, QString>> facts;
        for (const Fact &fact : one.facts + one.more)
            facts << std::pair{fact.name, fact.shown(one.currency)};
        for (const Details::Grown &grown : one.growth) {
            const auto add = [&](const QString &span, const QString &ended, const Number &rate) {
                if (rate)
                    facts << std::pair{u"%1, year-over-year growth, %2 ended %3"_s.arg(grown.name, span, ended), signedPercent(*rate * 100)};
            };
            add(u"quarter"_s, one.quarter, grown.quarter);
            add(u"year"_s, one.year, grown.year);
        }
        QStringList lines{one.symbol + u' ' + one.name + u": "_s + one.kind + (one.industry.isEmpty() ? QString() : u", "_s + one.industry) + u" ("_s
                          + one.source + u", "_s + when(one.fetchedAt) + u')'};
        for (const auto &[name, shown] : std::as_const(facts)) {
            lines << name + u": "_s + shown;
            table.rows << QVariantList{one.symbol, name, shown};
        }
        lines << one.about.left(600 / found.size());
        texts << lines.join(u'\n').trimmed();
    }
    if (!missing.isEmpty())
        texts << u"Not found: "_s + missing.join(u", ");
    return {texts.join(u"\n\n"), tableView(u"Details"_s, table, {TEXT, TEXT, TEXT})};
}

/// Percentages for a low, a middle and a high case, as fractions.
QList<double> rates(const QJsonObject &args, const QString &name, const QString &needed)
{
    static const QRegularExpression number(u"-?\\d+(?:\\.\\d+)?"_s);
    QList<double> given;
    for (const auto &one : number.globalMatch(args[name].isDouble() ? QString::number(args[name].toDouble()) : textOf(args[name])))
        given << one.captured().toDouble() / 100;
    if (given.isEmpty())
        wrong(name + u" is missing. "_s + needed);
    if (given.size() != 1 && given.size() != 3)
        wrong(u"Give %1 as one percentage, or three: low, middle and high case."_s.arg(name));
    return given.size() == 1 ? QList<double>(3, given.first()) : given;
}

struct Way {
    QString name, basis;
    double worth; // of a share
};

/// What a share is worth by the model that fits the company, in each case.
std::pair<QString, QList<Way>> modelled(const QJsonObject &args, const Basis &basis)
{
    const QList<double> discounts = rates(args, u"discount_rate"_s, u"It is the yearly return shareholders require."_s),
                        settled = rates(args, u"long_growth"_s, u"It is the yearly growth after the first five years."_s);
    const auto amount = [&basis](double value) { return money(value, basis.currency); };
    QList<double> chosen;
    QString about;
    if (basis.lends) {
        chosen = rates(args, u"return_on_equity"_s, u"A bank or insurer is valued by what it earns on its equity."_s);
        if (!basis.book.value_or(0))
            wrong(u"Yahoo Finance has no book value for %1."_s.arg(basis.name));
        about = u"Model for a bank or insurer: book value of %1 a share plus what it earns above the required return, paying out %2 of it."_s.arg(
            amount(*basis.book), percent(basis.paidOut));
    } else {
        chosen = rates(args, u"growth"_s, u"It is the yearly growth of free cash flow for five years."_s);
        if (basis.cashFlow.value_or(0) <= 0 || !basis.shares.value_or(0))
            wrong(basis.name + u" has no positive free cash flow to value it by. Compare it with similar companies through get_details and say that "
                               "a cash flow model doesn't fit."_s);
        about = u"Model: later free cash flow in today's money, from %1 over the last 12 months, less net debt of %2, over %3 shares."_s.arg(
            amount(*basis.cashFlow), amount(basis.netDebt), commas(*basis.shares, 0));
    }
    struct Case {
        QString name;
        double rate, discount, growth;
    };
    QList<Case> cases;
    if (basis.lends && basis.returns) {
        about += u" It earns %1 on its equity now. Give a reason for a case above it."_s.arg(percent(basis.returns));
        cases << Case{u"If its return stays as it is"_s, *basis.returns, discounts[1], settled[1]};
    }
    const QStringList names{u"Low case"_s, u"Middle case"_s, u"High case"_s};
    for (qsizetype at = 0; at < names.size(); ++at)
        cases << Case{names[at], chosen[at], discounts[at], settled[at]};
    QList<Way> ways;
    for (const Case &one : std::as_const(cases)) {
        const double worth = basis.lends ? Valuation::fromReturns(*basis.book, one.rate, basis.paidOut, one.discount, one.growth)
                                         : Valuation::fromCash(*basis.cashFlow, one.rate, one.discount, one.growth, basis.netDebt, *basis.shares);
        const QString what = basis.lends ? u"return on equity"_s : u"growth for five years"_s;
        ways << Way{one.name, u"%1 %2, %3 later, %4 required"_s.arg(percent(one.rate), what, percent(one.growth), percent(one.discount)), worth};
    }
    return {about, ways};
}

/// What a share is worth at the average multiples of similar companies.
std::pair<QString, QList<Way>> byPeers(const QStringList &symbols, const Basis &basis)
{
    const auto [found, missing] = allDetails(symbols);
    struct Measure {
        QString name, what;
        Number amount;
    };
    QList<Way> ways;
    for (const Measure &one : {Measure{u"P/E, next 12 months"_s, u"expected earnings"_s, basis.expected},
                               Measure{u"P/E, last 12 months"_s, u"earnings"_s, basis.earned},
                               Measure{u"Price to book"_s, u"book value"_s, basis.lends ? basis.book : std::nullopt}}) {
        const QList<Fact> values = measure(one.name, found);
        if (one.amount.value_or(0) <= 0 || values.isEmpty())
            continue;
        const double multiple = averageOf(values);
        ways << Way{one.name,
                    u"Peers' average of %1 times %2 of %3"_s.arg(QString::number(multiple, 'f', 2), one.what, money(*one.amount, basis.currency)),
                    multiple * *one.amount};
    }
    QStringList names;
    for (const Details &one : found)
        names << one.symbol;
    return {u"Peers: %1."_s.arg(names.isEmpty() ? u"none found"_s : names.join(u", "))
                + (missing.isEmpty() ? QString() : u" Not found: %1."_s.arg(missing.join(u", "))),
            ways};
}

Result value(const QJsonObject &args, Setup &)
{
    const QString symbol = symbolsIn(args, u"symbol"_s).first();
    const Basis basis = Market::basis(symbol);
    auto [about, ways] = modelled(args, basis);
    QStringList notes{about};
    if (filled(args[u"peers"])) {
        QStringList peers = symbolsIn(args, u"peers"_s);
        peers.removeAll(symbol);
        const auto [told, more] = byPeers(peers, basis);
        notes << told;
        ways += more;
    }
    QStringList lines{u"%1 (%2) is at %3. A share may be worth:"_s.arg(basis.name, symbol, money(basis.price, basis.currency))};
    Table table{{u"Way"_s, u"Based on"_s, u"Worth"_s, u"Against the price"_s}, {}};
    for (const Way &way : std::as_const(ways)) {
        const double worth = cents(way.worth), off = QString::number((way.worth / basis.price - 1) * 100, 'f', 1).toDouble();
        table.rows << QVariantList{way.name, way.basis, worth, off};
        lines << u"%1: %2, %3 (%4)"_s.arg(way.name, money(worth, basis.currency), signedPercent(off), way.basis);
    }
    notes << u"The rates are your own assumptions: say so. This table is on the user's screen."_s;
    return {(lines + notes).join(u'\n'), tableView(u"What a share of %1 may be worth"_s.arg(symbol), table, {TEXT, TEXT, MONEY, PERCENT})};
}

Result events(const QJsonObject &args, Setup &)
{
    const QString currency = textOf(args[u"currency"]).trimmed().toUpper();
    const QList<Event> found = eventsThisWeek();
    Table table{{u"When"_s, u"Currency"_s, u"Event"_s, u"Importance"_s, u"Forecast"_s, u"Previous"_s}, {}};
    QStringList known;
    for (const Event &one : found) {
        if (!known.contains(one.currency))
            known << one.currency;
        if (one.impact != u"Low" && (currency.isEmpty() || one.currency == currency))
            table.rows << QVariantList{when(one.at), one.currency, one.title, one.impact, one.forecast, one.previous};
    }
    known.sort();
    if (table.rows.isEmpty())
        wrong(u"Nothing important this week for %1. There are events for: %2."_s.arg(currency.isEmpty() ? u"any country"_s : currency, known.join(u", ")));
    return {u"This week's economic events (Forex Factory), in the user's time. Now: %1\n"_s.arg(
                QDateTime::currentDateTime().toString(u"yyyy-MM-dd HH:mm"_s))
                + tableText(table, 80),
            tableView(u"This week's events"_s, table, QStringList(table.columns.size(), TEXT))};
}

Result runProgram(const QJsonObject &args, Setup &setup)
{
    const QString code = textOf(args[u"code"]);
    if (code.trimmed().isEmpty())
        wrong(u"code is missing."_s);
    const Box::Ran done = Box::run(code, setup.stop);
    if (!done.ok)
        wrong(done.output);
    return {done.output, QJsonObject{{u"type"_s, u"code"_s}, {u"code"_s, code}, {u"output"_s, done.output}}};
}

} // namespace

Result MarketTools::portfolio(const QJsonObject &, Setup &setup)
{
    const bool live = setup.abilities.marketData;
    const Db db = Db::open();
    const Portfolio::Whole whole = Portfolio::whole(db, live);
    if (whole.positions.isEmpty())
        wrong(u"There are no investments yet."_s);
    const auto past = live ? Portfolio::performance(db, std::nullopt) : std::nullopt;
    const auto amount = [&whole](double value) { return money(value, whole.currency); };
    const auto shares = [](const QList<Portfolio::Slice> &slices) {
        QStringList all;
        for (const Portfolio::Slice &slice : slices)
            all << slice.name + u' ' + percent(slice.weight);
        return all.join(u", ");
    };
    QStringList lines{u"Portfolio value: %1 (%2 prices, %3)"_s.arg(amount(whole.value), whole.live ? u"live"_s : u"last sync"_s, when(whole.asOf))};
    if (whole.gain && whole.cost)
        lines << u"Unrealized gain: %1 (%2) on %3 of cost, known for %4 of holdings"_s.arg(amount(*whole.gain), percent(whole.gainRate),
                                                                                          amount(*whole.cost), percent(whole.costCoverage));
    if (whole.dayChange)
        lines << u"Today: %1 (%2)"_s.arg(amount(*whole.dayChange), percent(whole.dayRate));
    lines << u"Largest position: %1; top five: %2"_s.arg(percent(whole.topWeight), percent(whole.topFiveWeight))
          << u"By type: "_s + shares(whole.byKind);
    if (!whole.bySector.isEmpty())
        lines << u"Single stocks by sector: "_s + shares(whole.bySector);
    if (past && past->own.size() > 1) {
        lines << u"Actual return since %1: %2, S&P 500 over the same days %3. There is no record of what was held before %1."_s.arg(
            past->since, percent(past->change), percent(past->benchmarkChange));
        QStringList risk{u"worst drop "_s + percent(past->worstDrop)};
        if (past->volatility)
            risk << u"yearly volatility "_s + percent(past->volatility);
        if (past->beta)
            risk << u"beta "_s + QString::number(*past->beta, 'f', 2);
        lines << u"Risk over those %1 trading days: "_s.arg(past->days) + risk.join(u", ");
    } else if (past) {
        lines << u"Performance has only been recorded since %1, too short to show."_s.arg(past->since);
    }
    lines << u"symbol | name | shares | price | value | weight | cost | gain | gain %"_s;
    Table table{{u"Symbol"_s, u"Name"_s, u"Value"_s, u"Weight"_s, u"Gain"_s, u"Gain %"_s}, {}};
    for (const Portfolio::Position &one : whole.positions) {
        if (table.rows.size() < setup.rows)
            lines << QStringList{one.symbol.isEmpty() ? u"-"_s : one.symbol, one.name, QString::number(one.shares, 'g', 6), cell(maybe(one.price)),
                                 QString::number(one.value, 'f', 2), percent(one.weight), cell(maybe(one.cost)), cell(maybe(one.gain)),
                                 percent(one.gainRate)}
                         .join(u" | ");
        table.rows << QVariantList{one.symbol,      one.name, one.value, one.weight * 100, maybe(one.gain),
                                   maybe(one.gainRate ? Number(*one.gainRate * 100) : std::nullopt)};
    }
    return {lines.join(u'\n'), tableView(u"Holdings"_s, table, {TEXT, TEXT, MONEY, PERCENT, MONEY, PERCENT})};
}

const Tool &MarketTools::program()
{
    static const Tool one{u"run_python"_s,
                          u"Run a short Python program for longer calculations such as a simulation. For loans use calculate. Standard library only, "
                          "no files, no internet. Print the result."_s,
                          {{u"code"_s, text(u"The program"_s)}},
                          runProgram,
                          says(u"Running a calculation"_s),
                          {u"code"_s}};
    return one;
}

const Tools &MarketTools::all()
{
    const auto oneOf = [](const QStringList &values) {
        return QJsonObject{{u"type"_s, u"string"_s}, {u"enum"_s, QJsonArray::fromStringList(values)}};
    };
    const auto about = [](const QString &label) {
        return [label](const QJsonObject &args) {
            static const QRegularExpression marks(u"[\\[\\]\"']"_s);
            const QJsonValue given = filled(args[u"symbols"]) ? args[u"symbols"] : args[u"symbol"];
            QStringList names;
            for (const QJsonValue &one : given.toArray())
                names << textOf(one);
            return label.arg(given.isArray() ? names.join(u", ") : textOf(given)).remove(marks).left(120);
        };
    };
    static const Tools tools{
        {u"get_quote"_s, u"Current price and today's change for stocks, ETFs, funds or crypto."_s,
         {{u"symbols"_s, text(u"Ticker symbols, for example AAPL, VTI"_s)}}, quote, about(u"Checking the price of %1"_s), {u"symbols"_s}},
        {u"get_details"_s,
         u"Facts about a stock, fund or coin: size, exchange, P/E, price to book, return on equity, dividends, yearly fee, 52-week range, insider "
         "ownership, analysts' price targets, next earnings date and what it does. With several companies it also gives their averages."_s,
         {{u"symbols"_s, text(u"Up to %1 ticker symbols, for example AAPL, VTI"_s.arg(SYMBOLS))}}, details, about(u"Looking up %1"_s),
         {u"symbols"_s}},
        {u"get_economic_events"_s, u"This week's economic events with forecasts, such as rate decisions, inflation and jobs reports."_s,
         {{u"currency"_s, text(u"Only events for this currency, for example USD or CAD"_s)}}, events, says(u"Checking this week's economic events"_s)},
        {u"get_price_history"_s, u"Past prices with a chart. With several symbols it compares their growth."_s,
         {{u"symbols"_s, text(u"Ticker symbols, for example AAPL, SPY"_s)}, {u"period"_s, oneOf({u"1m"_s, u"3m"_s, u"6m"_s, u"1y"_s, u"5y"_s})}},
         priceHistory, about(u"Getting past prices of %1"_s), {u"symbols"_s}},
        {u"get_return_history"_s,
         u"The user's real investment return day by day beside the S&P 500, with a chart. For how their investments did over time or against the "
         "market."_s,
         {{u"since"_s, text(u"First day as YYYY-MM-DD. Leave out for the whole record"_s)}}, returnHistory,
         says(u"Comparing your return with the S&P 500"_s)},
        {u"get_dividends"_s,
         u"Dividends one share of each stock or fund has paid, added up by year. For dividend history, income and yield questions."_s,
         {{u"symbols"_s, text(u"Ticker symbols, for example AAPL, VTI"_s)}, {u"years"_s, whole(u"Whole years to go back, 5 if not said"_s)}},
         dividends, about(u"Getting dividends paid by %1"_s), {u"symbols"_s}},
        {u"value_company"_s,
         u"Work out what a company's share may be worth in a low, a middle and a high case, and by what similar companies trade at. The only source "
         "for a price target or fair value. The assumptions are yours to choose, from what you looked up."_s,
         {{u"symbol"_s, text(u"Ticker symbol"_s)},
          {u"discount_rate"_s, text(u"Yearly return required, in %: low, middle, high: 10, 9, 8.5"_s)},
          {u"long_growth"_s, text(u"Yearly growth after five years, in %, for example 2.5"_s)},
          {u"return_on_equity"_s, text(u"Banks and insurers only, in %: low, middle, high"_s)},
          {u"growth"_s, text(u"Other companies only: yearly growth for five years, in %: 2, 5, 8"_s)},
          {u"peers"_s, text(u"Five or more companies in the same business and of a similar size"_s)}},
         value, says(u"Valuing %1"_s, u"symbol"_s, u"the company"_s), {u"symbol"_s, u"discount_rate"_s, u"long_growth"_s}},
        {u"get_financials"_s, u"A company's revenue, profit, cash flow, buybacks, dividends, debt and valuation ratios."_s,
         {{u"symbol"_s, text(u"Ticker symbol"_s)}, {u"period"_s, oneOf({u"annual"_s, u"quarterly"_s})}}, financials,
         says(u"Reading %1's financials"_s, u"symbol"_s, u"the company"_s), {u"symbol"_s}},
    };
    return tools;
}
