// SPDX-License-Identifier: AGPL-3.0-or-later
#include "market.h"

#include <QDateTime>
#include <QMutex>
#include <QRegularExpression>
#include <QTimeZone>
#include <algorithm>
#include <cmath>

#include "accounts.h"
#include "helper.h"
#include "hours.h"
#include "insights.h"
#include "place.h"
#include "problem.h"
#include "programs.h"

using namespace Qt::StringLiterals;

namespace {

using Number = std::optional<double>;

const QString YAHOO = u"Yahoo Finance"_s, NEW_YORK = u"America/New_York"_s;
constexpr int DETAILS_EVERY = 60 * 60; // seconds

Number numberIn(const QJsonValue &value)
{
    if (value.isDouble())
        return value.toDouble();
    bool good = false;
    const double number = value.toString().toDouble(&good);
    return good && std::isfinite(number) ? Number(number) : std::nullopt;
}

/// The first of these that is there.
Number numberOf(const QJsonObject &info, const QStringList &names)
{
    for (const QString &name : names)
        if (const Number found = numberIn(info[name]))
            return found;
    return std::nullopt;
}

/// The first that says something.
QString wordOf(const QJsonObject &info, const QStringList &names, const QString &otherwise = {})
{
    for (const QString &name : names)
        if (const QString found = textOf(info[name]); !found.isEmpty())
            return found;
    return otherwise;
}

QJsonValue maybe(const Number &value)
{
    return value ? QJsonValue(*value) : QJsonValue(QJsonValue::Null);
}

QString dayOf(double seconds)
{
    return QDateTime::fromSecsSinceEpoch(qint64(seconds), QTimeZone::UTC).date().toString(Qt::ISODate);
}

QString kindOf(const QJsonObject &info)
{
    if (info[u"category"] == u"Ultrashort Bond"_s) // Treasury bills and the like
        return u"equivalent"_s;
    static const QHash<QString, QString> kinds{{u"EQUITY"_s, u"stock"_s}, {u"ETF"_s, u"etf"_s}, {u"MUTUALFUND"_s, u"fund"_s},
                                               {u"CRYPTOCURRENCY"_s, u"crypto"_s}, {u"MONEYMARKET"_s, u"cash"_s}};
    return kinds.value(info[u"quoteType"].toString(), u"other"_s);
}

/// Everything Yahoo says about a symbol. Empty when it has no answer.
QJsonObject infoOn(const QString &symbol)
{
    try {
        return Helper::ask(u"info"_s, {symbol}).toObject();
    } catch (const Problem &) {
        return {};
    }
}

void needSymbol(const QString &symbol)
{
    if (!Market::isSymbol(symbol))
        throw Problem{404, u"%1 isn't a ticker symbol."_s.arg(symbol)};
}

[[noreturn]] void silent()
{
    throw Problem{404, u"Yahoo Finance didn't answer. Try again in a moment."_s};
}

// --- Prices ---

std::optional<Quote> fetchQuote(const QString &symbol)
{
    const QJsonObject info = infoOn(symbol);
    const Number price = numberOf(info, {u"regularMarketPrice"_s, u"currentPrice"_s});
    if (!price)
        return std::nullopt;
    return Quote{.symbol = symbol,
                 .name = wordOf(info, {u"longName"_s, u"shortName"_s}, symbol).left(80),
                 .kind = kindOf(info),
                 .sector = wordOf(info, {u"sector"_s}),
                 .currency = wordOf(info, {u"currency"_s}, u"USD"_s),
                 .price = *price,
                 .before = numberOf(info, {u"regularMarketPreviousClose"_s, u"previousClose"_s}),
                 .fetchedAt = stampSeconds(),
                 .zone = wordOf(info, {u"exchangeTimezoneName"_s}),
                 .source = YAHOO};
}

/// From Yahoo, or from elsewhere when it has no answer.
std::optional<Quote> findQuote(const QString &symbol, const std::optional<Quote> &old)
{
    if (const auto found = fetchQuote(symbol))
        return found;
    const QJsonObject other = Backup::lookUp(symbol);
    if (other.isEmpty())
        return std::nullopt;
    const QString kind = other[u"kind"].toString();
    // Yahoo may have answered before, and then knew more about it.
    Quote quote = old.value_or(Quote{.symbol = symbol,
                                     .name = other[u"name"].toString().left(80),
                                     .kind = kind,
                                     .sector = other[u"sector"].toString(),
                                     .zone = kind == u"crypto" ? QString() : NEW_YORK});
    quote.price = other[u"price"].toDouble();
    quote.before = numberIn(other[u"previous_close"]);
    quote.currency = other[u"currency"].toString();
    quote.source = other[u"source"].toString();
    quote.fetchedAt = stampSeconds();
    return quote;
}

QHash<QString, Quote> savedQuotes(const Db &db)
{
    QHash<QString, Quote> all;
    for (const Db::Row &row : db.rows("SELECT * FROM quotes")) {
        const auto text = [&row](QStringView name) { return row[name].toString(); };
        const QString symbol = text(u"symbol");
        all[symbol] = {symbol, text(u"name"), text(u"kind"), text(u"sector"), text(u"currency"), row[u"price"].toDouble(),
                       numberIn(row[u"previous_close"]), text(u"fetched_at"), text(u"zone"), text(u"source")};
    }
    return all;
}

/// What nobody had anything for, and when, so that it isn't asked about on every look.
class Nothing {
public:
    bool lately(const QString &key)
    {
        const QMutexLocker lock(&m_guard);
        return m_when.contains(key) && m_when[key].secsTo(QDateTime::currentDateTimeUtc()) < Hours::EVERY;
    }
    void note(const QString &key)
    {
        const QMutexLocker lock(&m_guard);
        m_when[key] = QDateTime::currentDateTimeUtc();
    }

private:
    QMutex m_guard;
    QHash<QString, QDateTime> m_when;
};
Nothing nothing;

QStringList known(const QStringList &symbols)
{
    QStringList all;
    for (const QString &symbol : symbols)
        if (Market::isSymbol(symbol) && !all.contains(symbol))
            all << symbol;
    return all;
}

Closes closesOf(const QJsonValue &value)
{
    Closes all;
    for (const QJsonValue &one : value.toArray())
        all << std::pair{one[0].toString(), one[1].toDouble()};
    return all;
}

// --- Facts ---

struct Line {
    const char *key; // Yahoo's name
    QString name, unit; // ours
    double times = 1; // to get from Yahoo's number to ours
};
using Lines = QList<Line>;

const QString PRICE = u"price"_s, MONEY = u"money"_s, PERCENT = u"percent"_s, NUMBER = u"number"_s, DATE = u"date"_s, TEXT = u"text"_s;

const Lines COMPANY{{"marketCap", u"Market value"_s, MONEY},
                    {"trailingPE", u"P/E, last 12 months"_s, NUMBER},
                    {"forwardPE", u"P/E, next 12 months"_s, NUMBER},
                    {"trailingEps", u"Earnings per share"_s, PRICE},
                    {"dividendYield", u"Dividend yield"_s, PERCENT},
                    {"dividendRate", u"Dividend per share, yearly"_s, PRICE},
                    {"exDividendDate", u"Ex-dividend date"_s, DATE},
                    {"totalRevenue", u"Revenue, last 12 months"_s, MONEY},
                    {"profitMargins", u"Profit margin"_s, PERCENT, 100},
                    {"earningsTimestampStart", u"Next earnings"_s, DATE}};
const Lines MORE{{"fullExchangeName", u"Exchange"_s, TEXT},
                 {"priceToBook", u"Price to book"_s, NUMBER},
                 {"returnOnEquity", u"Return on equity"_s, PERCENT, 100},
                 {"enterpriseToEbitda", u"EV/EBITDA"_s, NUMBER},
                 {"bookValue", u"Book value per share"_s, PRICE},
                 {"payoutRatio", u"Earnings paid out as dividends"_s, PERCENT, 100},
                 {"epsCurrentYear", u"Expected earnings per share, this year"_s, PRICE},
                 {"forwardEps", u"Expected earnings per share, next year"_s, PRICE},
                 {"freeCashflow", u"Free cash flow, last 12 months"_s, MONEY},
                 {"heldPercentInsiders", u"Held by insiders"_s, PERCENT, 100},
                 {"targetLowPrice", u"Analysts' lowest price target"_s, PRICE},
                 {"targetMeanPrice", u"Analysts' average price target"_s, PRICE},
                 {"targetHighPrice", u"Analysts' highest price target"_s, PRICE},
                 {"numberOfAnalystOpinions", u"Analysts with a target"_s, TEXT}};
const Lines FUND{{"netExpenseRatio", u"Yearly fee"_s, PERCENT},
                 {"yield", u"Yield"_s, PERCENT, 100},
                 {"totalAssets", u"Fund size"_s, MONEY},
                 {"ytdReturn", u"Return this year"_s, PERCENT},
                 {"threeYearAverageReturn", u"3-year return, per year"_s, PERCENT, 100},
                 {"fiveYearAverageReturn", u"5-year return, per year"_s, PERCENT, 100},
                 {"category", u"Category"_s, TEXT},
                 {"fundFamily", u"Run by"_s, TEXT}};
const Lines COIN{{"marketCap", u"Market value"_s, MONEY},
                 {"circulatingSupply", u"Coins in circulation"_s, NUMBER},
                 {"volume24Hr", u"Traded in the last day"_s, MONEY}};
const Lines EVERYTHING{{"fiftyTwoWeekLow", u"52-week low"_s, PRICE}, {"fiftyTwoWeekHigh", u"52-week high"_s, PRICE}};
const Lines MOVES{{"beta", u"Beta"_s, NUMBER}, {"beta3Year", u"Beta"_s, NUMBER}};
const Lines ELSEWHERE{{"size", u"Market value"_s, MONEY},
                      {"pe", u"P/E, last 12 months"_s, NUMBER},
                      {"yield", u"Dividend yield"_s, PERCENT},
                      {"supply", u"Coins in circulation"_s, NUMBER},
                      {"low", u"52-week low"_s, PRICE},
                      {"high", u"52-week high"_s, PRICE},
                      {"peak", u"Highest price ever"_s, PRICE},
                      {"beta", u"Beta"_s, NUMBER}};

QList<Fact> factsFrom(const QJsonObject &info, const Lines &lines)
{
    QList<Fact> all;
    for (const Line &line : lines) {
        const QJsonValue given = info[QLatin1StringView(line.key)];
        if (line.unit == TEXT) {
            if (filled(given))
                all << Fact{line.name, given.isDouble() ? QString::number(given.toDouble(), 'g', 15) : textOf(given), TEXT};
            continue;
        }
        const Number number = numberIn(given);
        if (!number)
            continue;
        if (line.unit != DATE) {
            all << Fact{line.name, *number * line.times, line.unit};
            continue;
        }
        const QString day = dayOf(*number);
        // When the next earnings are is only known some time before.
        if (qstrcmp(line.key, "earningsTimestampStart") != 0 || day >= Accounts::today().toString(Qt::ISODate))
            all << Fact{line.name, day, DATE};
    }
    return all;
}

/// The lines of a statement, as [day the period ended, …] and a list of values for each line.
struct Statement {
    QStringList ended;
    QJsonObject lines;
    Number at(const QString &line, qsizetype period) const { return numberIn(lines[line].toArray().at(period)); }
};

Statement statementIn(const QJsonValue &value)
{
    return {value[u"ended"].toVariant().toStringList(), value[u"rows"].toObject()};
}

void addGrowth(Details &found, const QJsonObject &info)
{
    // Ours, Yahoo's for the latest quarter, and the lines of the yearly statement.
    struct Grows {
        QString name, key;
        QStringList lines;
    };
    static const QList<Grows> all{{u"Revenue"_s, u"revenueGrowth"_s, {u"Total Revenue"_s, u"Operating Revenue"_s}},
                                  {u"Earnings"_s, u"earningsQuarterlyGrowth"_s, {u"Net Income"_s}},
                                  {u"Earnings per share"_s, u"earningsGrowth"_s, {u"Diluted EPS"_s}}};
    Statement years;
    try {
        years = statementIn(Helper::ask(u"statements"_s, {found.symbol, QJsonArray{u"income_stmt"_s}})[u"income_stmt"]);
    } catch (const Problem &) { // then there is only the quarter
    }
    bool yearly = false;
    for (const Grows &one : all) {
        Number year;
        const auto line = std::ranges::find_if(one.lines, [&](const QString &name) { return years.lines.contains(name); });
        if (years.ended.size() >= 2 && line != one.lines.end()) {
            const Number after = years.at(*line, 0), before = years.at(*line, 1);
            // From a loss there is no saying by how many percent it grew.
            if (after && before && *before > 0)
                year = *after / *before - 1;
        }
        const Number quarter = numberIn(info[one.key]);
        if (quarter || year)
            found.growth << Details::Grown{one.name, quarter, year};
        yearly = yearly || year;
    }
    if (const Number ended = numberIn(info[u"mostRecentQuarter"]); ended && *ended)
        found.quarter = dayOf(*ended);
    if (yearly)
        found.year = years.ended.first();
}

std::optional<Details> yahooDetails(const QString &symbol)
{
    QJsonObject info = infoOn(symbol);
    Details found{.symbol = symbol,
                  .name = wordOf(info, {u"longName"_s, u"shortName"_s}, symbol),
                  .kind = kindOf(info),
                  .currency = wordOf(info, {u"currency"_s}, u"USD"_s),
                  .sector = wordOf(info, {u"sector"_s}),
                  .industry = wordOf(info, {u"industry"_s}),
                  .about = wordOf(info, {u"longBusinessSummary"_s, u"description"_s}),
                  .source = YAHOO,
                  .fetchedAt = stampSeconds()};
    const Number rate = numberIn(info[u"dividendRate"]), price = numberIn(info[u"currentPrice"]);
    // Yahoo gives some yields as 0.02 and others as 2.0. This can't be used for a price in pence.
    if (rate.value_or(0) && price.value_or(0) && found.currency == found.currency.toUpper() && found.currency != u"ILA")
        info[u"dividendYield"] = *rate / *price * 100;
    const bool stock = found.kind == u"stock", coin = found.kind == u"crypto";
    Lines lines = stock ? COMPANY : coin ? COIN : found.kind == u"etf" || found.kind == u"fund" || found.kind == u"equivalent" ? FUND : Lines();
    lines += EVERYTHING;
    if (!coin)
        lines += MOVES;
    found.facts = factsFrom(info, lines);
    if (found.facts.isEmpty())
        return std::nullopt;
    if (stock) {
        found.more = factsFrom(info, MORE);
        addGrowth(found, info);
    }
    return found;
}

std::optional<Details> otherDetails(const QString &symbol)
{
    const QJsonObject other = Backup::lookUp(symbol);
    if (other.isEmpty())
        return std::nullopt;
    const auto text = [&other](QStringView name) { return other[name].toString(); };
    return Details{.symbol = symbol,
                   .name = text(u"name"),
                   .kind = text(u"kind"),
                   .currency = text(u"currency"),
                   .sector = text(u"sector"),
                   .industry = text(u"industry"),
                   .source = text(u"source"),
                   .fetchedAt = stampSeconds(),
                   .facts = factsFrom(other, ELSEWHERE)};
}

} // namespace

QString Fact::shown(const QString &currency) const
{
    if (value.isString())
        return value.toString();
    const double number = value.toDouble();
    const QString sign = currency == u"USD" ? u"$"_s : currency + u' ';
    if (unit == PERCENT)
        return QString::number(number, 'f', 2) + u'%';
    if (unit == PRICE)
        return sign + (number >= 1 ? Insights::commas(number, 2) : QString::number(number, 'g', 4));
    const QString before = unit == MONEY ? sign : QString();
    for (const auto &[size, word] : {std::pair{1e12, u" trillion"_s}, std::pair{1e9, u" billion"_s}, std::pair{1e6, u" million"_s}})
        if (std::abs(number) >= size)
            return before + Insights::commas(number / size, 2) + word;
    return before + Insights::commas(number, 2);
}

QJsonObject Details::json() const
{
    const auto listed = [](const QList<Fact> &all) {
        QJsonArray list;
        for (const Fact &one : all)
            list << QJsonObject{{u"name"_s, one.name}, {u"value"_s, one.value}, {u"unit"_s, one.unit}};
        return list;
    };
    const auto day = [](const QString &text) { return text.isEmpty() ? QJsonValue(QJsonValue::Null) : QJsonValue(text); };
    QJsonArray rows;
    for (const Grown &one : growth)
        rows << QJsonObject{{u"name"_s, one.name}, {u"quarter"_s, maybe(one.quarter)}, {u"year"_s, maybe(one.year)}};
    return {{u"symbol"_s, symbol},
            {u"name"_s, name},
            {u"kind"_s, kind},
            {u"currency"_s, currency},
            {u"sector"_s, sector},
            {u"industry"_s, industry},
            {u"about"_s, about},
            {u"facts"_s, listed(facts)},
            {u"more"_s, listed(more)},
            {u"growth"_s, rows.isEmpty() ? QJsonValue(QJsonValue::Null)
                                         : QJsonValue(QJsonObject{{u"quarter"_s, day(quarter)}, {u"year"_s, day(year)}, {u"rows"_s, rows}})},
            {u"source"_s, source},
            {u"fetched_at"_s, fetchedAt}};
}

const QList<Market::Range> &Market::ranges()
{
    static const QList<Range> all{{u"1m"_s, u"month"_s, 31},
                                  {u"3m"_s, u"3 months"_s, 92},
                                  {u"6m"_s, u"6 months"_s, 183},
                                  {u"1y"_s, u"year"_s, 366},
                                  {u"5y"_s, u"5 years"_s, 1827}};
    return all;
}

std::optional<int> Market::daysIn(const QString &range)
{
    const auto found = std::ranges::find(ranges(), range, &Range::name);
    return found == ranges().end() ? std::nullopt : std::optional(found->days);
}

QString Market::spoken(const QString &range)
{
    return std::ranges::find(ranges(), range, &Range::name)->spoken;
}

bool Market::isSymbol(const QString &text)
{
    static const QRegularExpression form(u"^[A-Z0-9^][A-Z0-9.\\-=^]{0,14}$"_s);
    return form.match(text).hasMatch();
}

QString Market::yahooSymbol(const QString &given, const QString &kind)
{
    static const QSet<QString> coins{u"BTC"_s, u"ETH"_s, u"SOL"_s, u"ADA"_s, u"XRP"_s, u"DOGE"_s, u"LTC"_s, u"DOT"_s, u"AVAX"_s, u"LINK"_s};
    static const QRegularExpression share(u"^([A-Z]+)[./]([A-Z])$"_s);
    QString symbol = given.toUpper().trimmed();
    while (symbol.startsWith(u'$'))
        symbol.remove(0, 1);
    if (kind == u"crypto" || (coins.contains(symbol) && (kind.isEmpty() || kind == u"other")))
        return symbol.contains(u'-') ? symbol : symbol + u"-USD"_s;
    return symbol.replace(share, u"\\1-\\2"_s);
}

QHash<QString, Quote> Market::quotes(const Db &db, const QStringList &symbols, bool fresh)
{
    const QStringList wanted = known(symbols);
    QHash<QString, Quote> saved = savedQuotes(db);
    QStringList stale;
    for (const QString &symbol : wanted) {
        const auto old = saved.constFind(symbol);
        if (fresh || (!nothing.lately(symbol) && (old == saved.constEnd() || Hours::due(old->zone, old->kind, old->fetchedAt))))
            stale << symbol;
    }
    if (!stale.isEmpty()) {
        QList<std::optional<Quote>> olds, found(stale.size());
        for (const QString &symbol : std::as_const(stale))
            olds << (saved.contains(symbol) ? std::optional(saved[symbol]) : std::nullopt);
        std::optional<Quote> *const places = found.data();
        Programs::together(stale.size(), 4, [&](qsizetype at) { places[at] = findQuote(stale.at(at), olds.at(at)); });
        Together all(db);
        for (qsizetype at = 0; at < stale.size(); ++at) {
            if (!found.at(at)) {
                nothing.note(stale.at(at));
                continue;
            }
            const Quote &one = *found.at(at);
            db.run("INSERT OR REPLACE INTO quotes (symbol, name, kind, sector, currency, price, previous_close, fetched_at, zone, source) "
                   "VALUES (?,?,?,?,?,?,?,?,?,?)",
                   {one.symbol, one.name, one.kind, one.sector, one.currency, one.price, one.before ? QVariant(*one.before) : QVariant(), one.fetchedAt,
                    one.zone, one.source});
            saved[one.symbol] = one;
        }
        all.keep();
    }
    saved.removeIf([&wanted](const auto &one) { return !wanted.contains(one.key()); });
    return saved;
}

QHash<QString, Closes> Market::history(const Db &db, const QStringList &symbols, int days)
{
    const QStringList wanted = known(symbols);
    const QDate start = Accounts::today().addDays(-days);
    const QString since = start.toString(Qt::ISODate);
    const QHash<QString, Quote> quoted = savedQuotes(db);
    const auto key = [&since](const QString &symbol) { return u"history %1 %2"_s.arg(symbol, since); };
    QStringList needed;
    for (const QString &symbol : wanted) {
        if (nothing.lately(key(symbol)))
            continue;
        const auto row = db.row("SELECT * FROM price_ranges WHERE symbol = ?", {symbol});
        const Quote quote = quoted.value(symbol);
        if (!row || row->value(u"since"_s).toString() > since
            || Hours::due(symbol == BENCHMARK ? NEW_YORK : quote.zone, quote.kind, row->value(u"fetched_at"_s).toString()))
            needed << symbol;
    }
    if (!needed.isEmpty()) {
        QJsonObject found;
        try {
            found = Helper::ask(u"closes"_s, {QJsonArray::fromStringList(needed), since}).toObject();
        } catch (const Problem &) { // the backup may still have something
        }
        QHash<QString, Closes> fetched;
        for (const QString &symbol : std::as_const(needed)) {
            Closes points = closesOf(found[symbol]);
            if (points.isEmpty())
                points = Backup::past(symbol, start);
            if (points.isEmpty())
                nothing.note(key(symbol));
            else
                fetched[symbol] = points;
        }
        Together all(db);
        for (auto one = fetched.cbegin(); one != fetched.cend(); ++one) {
            db.run("DELETE FROM prices WHERE symbol = ?", {one.key()});
            for (const auto &[day, close] : one.value())
                db.run("INSERT INTO prices VALUES (?, ?, ?)", {one.key(), day, close});
            db.run("INSERT OR REPLACE INTO price_ranges VALUES (?, ?, ?)", {one.key(), since, stampSeconds()});
        }
        all.keep();
    }
    QHash<QString, Closes> all;
    for (const QString &symbol : wanted)
        for (const Db::Row &row : db.rows("SELECT date, close FROM prices WHERE symbol = ? AND date >= ? ORDER BY date", {symbol, since}))
            all[symbol] << std::pair{row[u"date"].toString(), row[u"close"].toDouble()};
    return all;
}

Details Market::details(const QString &symbol)
{
    static QMutex guard;
    static QHash<QString, std::pair<QDateTime, Details>> kept;
    needSymbol(symbol);
    const QDateTime now = QDateTime::currentDateTimeUtc();
    {
        const QMutexLocker lock(&guard);
        if (const auto known = kept.constFind(symbol); known != kept.constEnd() && known->first.secsTo(now) < DETAILS_EVERY)
            return known->second;
    }
    auto found = yahooDetails(symbol);
    if (!found)
        found = otherDetails(symbol);
    if (!found)
        throw Problem{404, u"There is nothing on %1 right now."_s.arg(symbol)};
    const QMutexLocker lock(&guard);
    kept[symbol] = {now, *found};
    return *found;
}

Closes Market::dividends(const QString &symbol)
{
    needSymbol(symbol);
    try {
        return closesOf(Helper::ask(u"dividends"_s, {symbol}));
    } catch (const Problem &) {
        silent();
    }
}

Financials Market::financials(const QString &symbol, bool quarterly)
{
    needSymbol(symbol);
    static const QList<std::pair<QString, QStringList>> figures{
        {u"income_stmt"_s,
         {u"Total Revenue"_s, u"Operating Revenue"_s, u"Net Interest Income"_s, u"Gross Profit"_s, u"Operating Income"_s, u"Net Income"_s,
          u"Diluted EPS"_s, u"Dividend Per Share"_s, u"EBITDA"_s}},
        {u"balance_sheet"_s,
         {u"Cash Cash Equivalents And Short Term Investments"_s, u"Total Assets"_s, u"Total Debt"_s, u"Total Liabilities Net Minority Interest"_s,
          u"Stockholders Equity"_s, u"Net Loan"_s, u"Ordinary Shares Number"_s}},
        {u"cashflow"_s,
         {u"Operating Cash Flow"_s, u"Capital Expenditure"_s, u"Free Cash Flow"_s, u"Repurchase Of Capital Stock"_s, u"Cash Dividends Paid"_s}}};
    static const QList<std::pair<QString, QString>> ratios{{u"marketCap"_s, u"Market cap"_s},
                                                           {u"trailingPE"_s, u"P/E (last 12 months)"_s},
                                                           {u"forwardPE"_s, u"P/E (next 12 months)"_s},
                                                           {u"priceToBook"_s, u"Price to book"_s},
                                                           {u"dividendRate"_s, u"Dividend per share"_s},
                                                           {u"beta"_s, u"Beta"_s},
                                                           {u"fiftyTwoWeekHigh"_s, u"52-week high"_s},
                                                           {u"fiftyTwoWeekLow"_s, u"52-week low"_s}};
    const QString prefix = quarterly ? u"quarterly_"_s : QString();
    QJsonArray names;
    for (const auto &[name, lines] : figures)
        names << prefix + name;
    QJsonObject info;
    QJsonValue tables;
    try {
        info = Helper::ask(u"info"_s, {symbol}).toObject();
        tables = Helper::ask(u"statements"_s, {symbol, names});
    } catch (const Problem &) {
        silent();
    }
    const Statement income = statementIn(tables[prefix + figures.first().first]);
    if (income.lines.isEmpty())
        throw Problem{404, u"There are no company statements for %1. Funds don't have any."_s.arg(symbol)};
    Financials found{symbol, wordOf(info, {u"longName"_s}, symbol), wordOf(info, {u"financialCurrency"_s}, u"USD"_s), income.ended.mid(0, 5)};
    for (const auto &[name, lines] : figures) {
        const Statement table = statementIn(tables[prefix + name]);
        for (const QString &line : lines) {
            if (!table.lines.contains(line))
                continue;
            QList<Number> values;
            for (const QString &period : std::as_const(found.periods)) {
                const qsizetype at = table.ended.indexOf(period);
                values << (at < 0 ? std::nullopt : table.at(line, at));
            }
            if (std::ranges::any_of(values, [](const Number &one) { return one.has_value(); }))
                found.rows << std::pair{line, values};
        }
    }
    if (std::ranges::any_of(found.rows, [](const auto &row) { return row.first == u"Total Revenue"; })) // banks only have the other one
        found.rows.removeIf([](const auto &row) { return row.first == u"Operating Revenue"; });
    for (qsizetype at = found.periods.size() - 1; at >= 0; --at) {
        if (std::ranges::any_of(found.rows, [at](const auto &row) { return row.second[at].has_value(); }))
            continue;
        found.periods.removeAt(at);
        for (auto &row : found.rows)
            row.second.removeAt(at);
    }
    for (const auto &[key, label] : ratios)
        if (const Number value = numberIn(info[key]))
            found.facts << std::pair{label, *value};
    return found;
}

Basis Market::basis(const QString &symbol)
{
    needSymbol(symbol);
    QJsonObject info;
    try {
        info = Helper::ask(u"info"_s, {symbol}).toObject();
    } catch (const Problem &) {
        silent();
    }
    const Number price = numberOf(info, {u"currentPrice"_s, u"regularMarketPrice"_s});
    if (info[u"quoteType"] != u"EQUITY"_s || !price.value_or(0))
        throw Problem{404, u"%1 isn't a company with a share price on Yahoo Finance."_s.arg(symbol)};
    const QString currency = wordOf(info, {u"currency"_s}, u"USD"_s);
    if (currency != wordOf(info, {u"financialCurrency"_s}, currency))
        throw Problem{404, u"%1 reports in another currency than its shares trade in."_s.arg(symbol)};
    const Number cash = numberIn(info[u"freeCashflow"]);
    return {.name = wordOf(info, {u"longName"_s}, symbol),
            .currency = currency,
            .price = *price,
            .lends = !cash && info[u"sector"] == u"Financial Services"_s,
            .earned = numberIn(info[u"trailingEps"]),
            .expected = numberIn(info[u"forwardEps"]),
            .book = numberIn(info[u"bookValue"]),
            .returns = numberIn(info[u"returnOnEquity"]),
            .paidOut = qBound(0.0, numberIn(info[u"payoutRatio"]).value_or(0), 1.0),
            .cashFlow = cash,
            .netDebt = numberIn(info[u"totalDebt"]).value_or(0) - numberIn(info[u"totalCash"]).value_or(0),
            .shares = numberOf(info, {u"impliedSharesOutstanding"_s, u"sharesOutstanding"_s})};
}
