// SPDX-License-Identifier: AGPL-3.0-or-later
#include "portfolio.h"

#include <QMap>
#include <algorithm>
#include <cmath>
#include <numeric>

#include "hours.h"
#include "insights.h"
#include "worth.h"

using namespace Qt::StringLiterals;
using Insights::cents;

namespace Portfolio {
namespace {

constexpr int RISK_DAYS = 15; // three weeks: swings measured over fewer days are mostly chance
const QString OTHER = u"Not itemized"_s;

QJsonValue maybe(const Number &value)
{
    return value ? QJsonValue(*value) : QJsonValue(QJsonValue::Null);
}

QString kindName(const QString &kind)
{
    static const QHash<QString, QString> names{{u"stock"_s, u"Stocks"_s}, {u"etf"_s, u"ETFs"_s}, {u"fund"_s, u"Mutual funds"_s},
                                               {u"bond"_s, u"Bonds"_s}, {u"crypto"_s, u"Crypto"_s}, {u"cash"_s, u"Cash and equivalents"_s},
                                               {u"equivalent"_s, u"Cash and equivalents"_s}};
    return names.value(kind, OTHER);
}

using Groups = QList<std::pair<QString, QList<Slice::Part>>>; // in the order they came up

void put(Groups &groups, const QString &name, const Slice::Part &part)
{
    const auto known = std::ranges::find(groups, name, &Groups::value_type::first);
    if (known == groups.end())
        groups << std::pair{name, QList{part}};
    else
        known->second << part;
}

double sumOf(const QList<Slice::Part> &parts)
{
    return std::accumulate(parts.begin(), parts.end(), 0.0, [](double sum, const Slice::Part &part) { return sum + part.value; });
}

QList<Slice> slices(const Groups &groups, double whole)
{
    QList<Slice> all;
    for (const auto &[name, parts] : groups) {
        const double total = sumOf(parts);
        if (total <= 0)
            continue;
        Slice slice{name, cents(total), whole ? total / whole : 0, parts};
        std::ranges::stable_sort(slice.holdings, std::greater(), &Slice::Part::value);
        all << slice;
    }
    std::ranges::stable_sort(all, std::greater(), &Slice::value);
    return all;
}

QJsonArray json(const QList<Slice> &slices)
{
    QJsonArray all;
    for (const Slice &slice : slices) {
        QJsonArray parts;
        for (const Slice::Part &part : slice.holdings)
            parts << QJsonObject{{u"label"_s, part.label}, {u"name"_s, part.name}, {u"value"_s, part.value}};
        all << QJsonObject{{u"name"_s, slice.name}, {u"value"_s, slice.value}, {u"weight"_s, slice.weight}, {u"holdings"_s, parts}};
    }
    return all;
}

QJsonObject json(const Position &one)
{
    return {{u"symbol"_s, one.symbol},
            {u"name"_s, one.name},
            {u"kind"_s, one.kind},
            {u"sector"_s, one.sector},
            {u"accounts"_s, QJsonArray::fromStringList(one.accounts)},
            {u"shares"_s, one.shares},
            {u"price"_s, maybe(one.price)},
            {u"value"_s, one.value},
            {u"weight"_s, one.weight},
            {u"cost"_s, maybe(one.cost)},
            {u"gain"_s, maybe(one.gain)},
            {u"gain_rate"_s, maybe(one.gainRate)},
            {u"day_change"_s, maybe(one.dayChange)},
            {u"day_rate"_s, maybe(one.dayRate)}};
}

/// Shares of the same thing in different accounts, on their way to being one position.
struct Merged {
    QString key;
    Position position;
    double cost = 0, change = 0;
    bool known = true; // what was paid
    bool moves = false;
};

/// What is held somewhere.
struct Held {
    QString key, symbol, name, kind, sector, account;
    Number price;
    double count = 0, worth = 0;
    Number paid, day; // day: how much it changed today
};

class Merger {
public:
    void add(const Held &held)
    {
        auto entry = std::ranges::find(all, held.key, &Merged::key);
        if (entry == all.end()) {
            all << Merged{held.key, {.symbol = held.symbol, .name = held.name, .kind = held.kind, .sector = held.sector, .price = held.price}};
            entry = all.end() - 1;
            entry->moves = held.day.has_value();
        }
        if (!entry->position.accounts.contains(held.account))
            entry->position.accounts << held.account;
        entry->position.shares += held.count;
        entry->position.value += held.worth;
        entry->known = entry->known && held.paid;
        entry->cost += held.paid.value_or(0);
        entry->change += held.day.value_or(0);
        const QString &symbol = entry->position.symbol, &name = entry->position.name;
        const Slice::Part part{symbol.isEmpty() ? name : symbol, symbol.isEmpty() ? QString() : name, held.worth};
        auto &there = byAccount[held.account];
        if (const auto known = std::ranges::find(there, held.key, &std::pair<QString, Slice::Part>::first); known != there.end())
            known->second.value += held.worth;
        else
            there << std::pair{held.key, part};
        if (!order.contains(held.account))
            order << held.account;
    }
    Groups accounts() const
    {
        Groups groups;
        for (const QString &account : order)
            for (const auto &[key, part] : byAccount[account])
                put(groups, account, {part.label, part.name, cents(part.value)});
        return groups;
    }

    QList<Merged> all;

private:
    QHash<QString, QList<std::pair<QString, Slice::Part>>> byAccount;
    QStringList order;
};

Position finished(const Merged &entry, double whole)
{
    Position one = entry.position;
    const bool cash = one.kind == u"cash";
    const double value = one.value, before = value - entry.change;
    one.value = cents(value);
    one.weight = whole ? value / whole : 0;
    if (entry.known && entry.cost > 0 && !cash) {
        one.cost = cents(entry.cost);
        one.gain = cents(value - entry.cost);
        one.gainRate = (value - entry.cost) / entry.cost;
    }
    if (entry.moves && before > 0) {
        one.dayChange = cents(entry.change);
        one.dayRate = entry.change / before;
    }
    return one;
}

QList<Account> investments(const Db &db, QString *currency)
{
    QList<Account> all = Accounts::list(db, false);
    *currency = Insights::mainCurrency(all);
    all.removeIf([currency](const Account &one) { return one.kind != u"investment" || one.currency != *currency; });
    return all;
}

} // namespace

QJsonObject Whole::json() const
{
    QJsonArray listed, held;
    for (const Position &one : positions)
        listed << Portfolio::json(one);
    for (const Account &one : accounts)
        held << one.json();
    return {{u"currency"_s, currency},
            {u"value"_s, value},
            {u"cost"_s, maybe(cost)},
            {u"gain"_s, maybe(gain)},
            {u"gain_rate"_s, maybe(gainRate)},
            {u"cost_coverage"_s, costCoverage},
            {u"day_change"_s, maybe(dayChange)},
            {u"day_rate"_s, maybe(dayRate)},
            {u"positions"_s, listed},
            {u"by_kind"_s, Portfolio::json(byKind)},
            {u"by_sector"_s, Portfolio::json(bySector)},
            {u"by_account"_s, Portfolio::json(byAccount)},
            {u"top_weight"_s, topWeight},
            {u"top_five_weight"_s, topFiveWeight},
            {u"prices"_s, live ? u"live"_s : u"last sync"_s},
            {u"as_of"_s, asOf.isEmpty() ? QJsonValue(QJsonValue::Null) : QJsonValue(asOf)},
            {u"market_open"_s, open ? QJsonValue(*open) : QJsonValue(QJsonValue::Null)},
            {u"accounts"_s, held}};
}

Whole whole(const Db &db, bool live, bool fresh)
{
    Whole found;
    found.accounts = investments(db, &found.currency);
    QHash<qint64, QString> names;
    QVariantList ids;
    for (const Account &account : std::as_const(found.accounts)) {
        names[account.id] = account.name;
        ids << account.id;
    }
    QList<Db::Row> rows;
    if (!ids.isEmpty()) {
        const QByteArray marks = QByteArray("?,").repeated(ids.size()).chopped(1);
        rows = db.rows(("SELECT * FROM holdings WHERE account_id IN (" + marks + ") ORDER BY id").constData(), ids);
    }
    const QHash<qint64, Quote> quotes = Worth::liveQuotes(db, rows, live, fresh);

    Merger merger;
    QHash<qint64, double> held; // by account, at the bank's own prices
    QString last, zone;
    for (const Db::Row &row : std::as_const(rows)) {
        const auto known = quotes.constFind(row[u"id"].toInteger());
        const Quote *quote = known == quotes.constEnd() ? nullptr : &*known;
        const double saved = Worth::savedPrice(row), price = quote ? quote->price : saved, shares = row[u"shares"].toDouble(),
                     each = row[u"cost_per_share"].toDouble();
        const QString symbol = row[u"symbol"].toString(), name = row[u"name"].toString(), kind = row[u"kind"].toString();
        const bool cash = kind == u"cash" || (quote && quote->kind == u"cash");
        const qint64 account = row[u"account_id"].toInteger();
        held[account] += shares * (saved ? saved : price);
        last = qMax(last, row[u"as_of"].toString());
        if (quote && zone.isEmpty() && quote->kind != u"crypto")
            zone = quote->zone;
        Held one{.key = cash ? u"CASH"_s : symbol.isEmpty() ? name : symbol,
                 .symbol = cash ? QString() : symbol,
                 .name = cash ? u"Cash"_s : quote ? quote->name : name,
                 .kind = cash ? u"cash"_s : quote && quote->kind != u"other" ? quote->kind : kind,
                 .sector = quote ? quote->sector : QString(),
                 .account = names[account],
                 .count = shares,
                 .worth = shares * price};
        if (!cash)
            one.price = price;
        if (cash)
            one.paid = shares * price;
        else if (each)
            one.paid = shares * each;
        if (quote && quote->before.value_or(0))
            one.day = shares * (quote->price - *quote->before);
        merger.add(one);
    }
    for (const Account &account : std::as_const(found.accounts)) {
        const double rest = account.balance - held.value(account.id);
        if (rest <= qMax(1.0, 0.002 * std::abs(account.balance)))
            continue;
        const bool itemized = held.value(account.id) > 0;
        merger.add({.key = itemized ? u"CASH"_s : u"account %1"_s.arg(account.id),
                    .name = itemized ? u"Cash"_s : account.name,
                    .kind = itemized ? u"cash"_s : u"other"_s,
                    .account = account.name,
                    .worth = rest,
                    .paid = itemized ? Number(rest) : std::nullopt});
    }

    double all = 0;
    for (const Merged &entry : std::as_const(merger.all))
        all += entry.position.value;
    for (const Merged &entry : std::as_const(merger.all))
        found.positions << finished(entry, all);
    std::ranges::stable_sort(found.positions, std::greater(), &Position::value);

    double cost = 0, gain = 0, priced = 0, invested = 0, change = 0;
    bool costs = false, moving = false;
    QList<double> weights;
    Groups kinds, sectors;
    for (const Position &one : std::as_const(found.positions)) {
        if (one.gain && one.cost.value_or(0)) {
            costs = true;
            cost += *one.cost;
            gain += *one.gain;
            priced += one.value;
        }
        if (one.kind != u"cash") {
            invested += one.value;
            if (one.kind != u"equivalent")
                weights << one.weight;
        }
        if (one.dayChange) {
            moving = true;
            change += *one.dayChange;
        }
        const Slice::Part part{one.symbol.isEmpty() ? one.name : one.symbol, one.symbol.isEmpty() ? QString() : one.name, one.value};
        put(kinds, kindName(one.kind), part);
        if (one.kind == u"stock" && !one.sector.isEmpty())
            put(sectors, one.sector, part);
    }
    found.value = cents(all);
    if (costs) {
        found.cost = cents(cost);
        found.gain = cents(gain);
        found.gainRate = gain / cost;
    }
    found.costCoverage = invested ? priced / invested : 0;
    if (moving) {
        found.dayChange = cents(change);
        if (all > change)
            found.dayRate = change / (all - change);
    }
    double inSectors = 0;
    for (const auto &[name, parts] : std::as_const(sectors))
        inSectors += sumOf(parts);
    found.byKind = slices(kinds, all);
    found.bySector = slices(sectors, inSectors);
    found.byAccount = slices(merger.accounts(), all);
    found.topWeight = weights.isEmpty() ? 0 : weights.first();
    const QList<double> five = weights.mid(0, 5);
    found.topFiveWeight = std::accumulate(five.begin(), five.end(), 0.0);
    found.live = !quotes.isEmpty();
    // When the prices were fetched; without any, the day the bank gave its own.
    for (const Quote &quote : quotes)
        found.asOf = qMax(found.asOf, quote.fetchedAt);
    if (quotes.isEmpty())
        found.asOf = last;
    found.open = Hours::isOpen(zone);
    return found;
}

// --- How it moved ---

namespace {

/// What each holding was worth on a day, by its Yahoo symbol. Cash is "", and a holding that has no symbol to price it by
/// is null.
using Day = QList<std::pair<QString, double>>;

QMap<QString, Day> records(const Db &db)
{
    QString currency;
    QSet<qint64> ids;
    for (const Account &account : investments(db, &currency))
        ids << account.id;
    if (!db.row("SELECT 1 FROM held LIMIT 1")) {
        // Holdings from before records were kept: they are known as of the last sync.
        const QString latest = db.row("SELECT max(as_of) AS day FROM holdings")->value(u"day"_s).toString();
        if (!latest.isEmpty()) {
            Together all(db);
            Accounts::rememberHoldings(db, QDate::fromString(latest.left(10), Qt::ISODate));
            all.keep();
        }
    }
    QMap<QString, Day> found;
    for (const Db::Row &row : db.rows("SELECT * FROM held ORDER BY date")) {
        if (!ids.contains(row[u"account_id"].toInteger()))
            continue;
        QString symbol = row[u"symbol"].toString();
        const QString kind = row[u"kind"].toString();
        if (kind == u"cash")
            symbol = u""_s;
        else
            symbol = symbol.isEmpty() ? QString() : Market::yahooSymbol(symbol, kind);
        found[row[u"date"].toString()] << std::pair{symbol, row[u"value"].toDouble()};
    }
    return found;
}

/// How many of these days are up to and including this one.
qsizetype upTo(const Closes &points, const QString &day)
{
    return std::ranges::upper_bound(points, day, {}, &std::pair<QString, double>::first) - points.begin();
}

/// The close on each of these days, or the last one before it.
QList<Number> carried(const Closes &points, const QStringList &days)
{
    QList<Number> all;
    for (const QString &day : days) {
        const qsizetype known = upTo(points, day);
        all << (known ? Number(points[known - 1].second) : std::nullopt);
    }
    return all;
}

QList<double> returns(const QList<double> &values)
{
    QList<double> all;
    for (qsizetype at = 1; at < values.size(); ++at)
        all << values[at] / values[at - 1] - 1;
    return all;
}

double covariance(const QList<double> &one, const QList<double> &other)
{
    const double count = double(one.size()), a = std::accumulate(one.begin(), one.end(), 0.0) / count,
                 b = std::accumulate(other.begin(), other.end(), 0.0) / count;
    double sum = 0;
    for (qsizetype at = 0; at < one.size(); ++at)
        sum += (one[at] - a) * (other[at] - b);
    return sum / (count - 1);
}

Closes percent(const QStringList &days, const QList<double> &values)
{
    Closes all;
    for (qsizetype at = 0; at < days.size(); ++at)
        all << std::pair{days[at], std::nearbyint((values[at] / values.first() - 1) * 1e5) / 1e3};
    return all;
}

QJsonArray points(const Closes &closes)
{
    QJsonArray all;
    for (const auto &[day, value] : closes)
        all << QJsonObject{{u"date"_s, day}, {u"value"_s, value}};
    return all;
}

} // namespace

QJsonObject Performance::json() const
{
    return {{u"since"_s, since},
            {u"portfolio"_s, points(own)},
            {u"benchmark"_s, points(benchmark)},
            {u"change"_s, change},
            {u"benchmark_change"_s, benchmarkChange},
            {u"covered"_s, covered},
            {u"days"_s, days},
            {u"volatility"_s, maybe(volatility)},
            {u"beta"_s, maybe(beta)},
            {u"worst_drop"_s, worstDrop}};
}

std::optional<int> daysIn(const QString &period)
{
    return period == u"1d" ? std::optional(1) : period == u"1w" ? std::optional(7) : Market::daysIn(period);
}

std::optional<Performance> performance(const Db &db, std::optional<int> days)
{
    const QMap<QString, Day> kept = records(db);
    if (kept.isEmpty())
        return std::nullopt;
    const QStringList known = kept.keys();
    const QDate today = Accounts::today(), oldest = QDate::fromString(known.first(), Qt::ISODate);
    const QDate start = days ? qMax(oldest, today.addDays(-*days)) : oldest;
    QStringList symbols;
    for (const Day &day : kept)
        for (const auto &[symbol, value] : day)
            if (!symbol.isEmpty() && !symbols.contains(symbol))
                symbols << symbol;
    symbols.sort();
    // A couple of weeks more, to have a close to start from.
    const QHash<QString, Closes> series = Market::history(db, symbols + QStringList{Market::BENCHMARK}, int(start.daysTo(today)) + 14);
    const Closes market = series.value(Market::BENCHMARK);
    if (market.isEmpty())
        return std::nullopt;
    // Never less than the last trading day, or a single day would be empty on a weekend.
    const qsizetype latest = qMax(market.size() - 2, upTo(market, known.first()) - 1);
    const qsizetype first = qMax(qMin(upTo(market, start.toString(Qt::ISODate)) - 1, latest), qsizetype(0));
    QStringList dates;
    QList<double> others;
    for (const auto &[day, close] : market.mid(first)) {
        dates << day;
        others << close;
    }
    QHash<QString, QList<Number>> prices;
    for (const QString &symbol : std::as_const(symbols))
        prices[symbol] = carried(series.value(symbol), dates);

    // Each day's return is that of what was held going into it, and the days are chained.
    QList<double> index{1};
    for (qsizetype at = 1; at < dates.size(); ++at) {
        const qsizetype before = std::ranges::lower_bound(known, dates[at]) - known.begin();
        double all = 0, moved = 0;
        for (const auto &[symbol, value] : kept[known[qMax(before - 1, qsizetype(0))]]) {
            if (symbol.isNull())
                continue;
            double ratio = 0;
            if (!symbol.isEmpty()) {
                const Number was = prices[symbol][at - 1], is = prices[symbol][at];
                if (!was.value_or(0) || !is)
                    continue;
                ratio = *is / *was - 1;
            }
            all += value;
            moved += value * ratio;
        }
        index << index.last() * (all ? 1 + moved / all : 1);
    }

    Performance found{.since = known.first(),
                      .own = percent(dates, index),
                      .benchmark = percent(dates, others),
                      .change = index.last() - 1,
                      .benchmarkChange = others.last() / others.first() - 1};
    double total = 0, priced = 0;
    for (const auto &[symbol, value] : kept.last()) {
        total += value;
        if (!symbol.isNull() && (symbol.isEmpty() || series.contains(symbol)))
            priced += value;
    }
    found.covered = total ? priced / total : 0;
    const QList<double> own = returns(index), theirs = returns(others);
    found.days = int(own.size());
    if (found.days >= RISK_DAYS) {
        found.volatility = std::sqrt(covariance(own, own)) * std::sqrt(252);
        if (const double spread = covariance(theirs, theirs); spread > 0)
            found.beta = covariance(own, theirs) / spread;
    }
    double peak = 0;
    for (const double value : std::as_const(index)) {
        peak = qMax(peak, value);
        found.worstDrop = qMin(found.worstDrop, value / peak - 1);
    }
    return found;
}

// --- Holdings typed in by hand ---

namespace {

[[noreturn]] void refuse(const QString &said)
{
    throw Problem{422, said};
}

Number numberIn(const Given &given, const QString &name, double most)
{
    if (!given.has(name))
        return std::nullopt;
    const QJsonValue value = given.all()[name];
    if (!value.isDouble() || value.toDouble() < 0 || value.toDouble() > most)
        Given::wrong(name);
    return value.toDouble();
}

// The account that collects typed holdings.
const char *OURS = "FROM accounts a JOIN connections c ON c.id = a.connection_id WHERE c.kind = 'manual' AND a.source_id = 'manual'";

qint64 accountFor(const Db &db, const Given &given)
{
    if (given.has(u"account_id")) {
        const qint64 id = given.all()[u"account_id"].toInteger();
        if (!db.row("SELECT id FROM accounts WHERE id = ? AND kind = 'investment'", {id}))
            refuse(u"Choose one of your investment accounts."_s);
        if (db.row("SELECT 1 FROM holdings WHERE account_id = ? AND typed = 0", {id}))
            refuse(u"That account's holdings come from your brokerage already."_s);
        return id;
    }
    if (const auto known = db.row((QByteArray("SELECT a.id ") + OURS).constData()))
        return known->value(u"id"_s).toInteger();
    const QString currency = Insights::mainCurrency(Accounts::list(db));
    db.run("INSERT INTO accounts (connection_id, source_id, institution, name, kind, kind_chosen, currency, balance, balance_date) "
           "VALUES (?, 'manual', 'Typed in', 'My investments', 'investment', 1, ?, 0, ?)",
           {Accounts::addConnection(db, u"manual"_s), currency, Accounts::today().toString(Qt::ISODate)});
    return db.lastId();
}

/// That account is worth what its holdings are.
void refreshBalance(const Db &db)
{
    const QString day = Accounts::today().toString(Qt::ISODate);
    for (const Db::Row &row : db.rows((QByteArray("SELECT a.id, (SELECT coalesce(sum(shares * coalesce(price, cost_per_share, 0)), 0) "
                                                  "FROM holdings WHERE account_id = a.id) AS worth ")
                                       + OURS)
                                          .constData())) {
        const qint64 id = row[u"id"].toInteger();
        const double worth = cents(row[u"worth"].toDouble());
        db.run("UPDATE accounts SET balance = ?, balance_date = ? WHERE id = ?", {worth, day, id});
        db.run("INSERT INTO balances VALUES (?, ?, ?) ON CONFLICT DO UPDATE SET balance = excluded.balance", {id, day, worth});
    }
}

} // namespace

qint64 add(const Db &db, const Given &given, bool live)
{
    const QString symbol = given.text(u"symbol", 1, 15).trimmed().toUpper();
    const Number shares = numberIn(given, u"shares"_s, 1e12), cost = numberIn(given, u"cost_per_share"_s, 1e9);
    if (!shares.value_or(0))
        Given::wrong(u"shares"_s);
    if (!Market::isSymbol(symbol))
        refuse(u"That isn't a ticker symbol."_s);
    Number price = numberIn(given, u"price"_s, 1e9);
    if (price && !*price)
        Given::wrong(u"price"_s);
    QString name = given.has(u"name") ? given.text(u"name", 0, 80).trimmed() : QString();
    QString kind = SimpleFin::isCash(symbol, {}) ? u"cash"_s : u"stock"_s;
    if (live && kind != u"cash") {
        const QHash<QString, Quote> found = Market::quotes(db, {Market::yahooSymbol(symbol)});
        if (!found.isEmpty()) {
            const Quote quote = *found.begin();
            price = price.value_or(quote.price);
            name = name.isEmpty() ? quote.name : name;
            kind = quote.kind;
        }
    }
    if (kind == u"cash")
        price = 1;
    if (!price && !cost)
        refuse(u"Add a price, or turn on market data so Marmalade can look it up."_s);
    const auto value = [](const Number &one) { return one ? QVariant(*one) : QVariant(); };
    Together all(db);
    const qint64 account = accountFor(db, given);
    db.run("INSERT INTO holdings (account_id, symbol, name, kind, shares, cost_per_share, price, as_of, typed) VALUES (?,?,?,?,?,?,?,?,1)",
           {account, symbol, name.isEmpty() ? symbol : name, kind, *shares, value(cost), value(price), Accounts::today().toString(Qt::ISODate)});
    const qint64 id = db.lastId();
    refreshBalance(db);
    Accounts::rememberHoldings(db, Accounts::today());
    all.keep();
    return id;
}

bool remove(const Db &db, qint64 id)
{
    Together all(db);
    const bool gone = db.run("DELETE FROM holdings WHERE id = ? AND typed = 1", {id}) > 0;
    db.run("DELETE FROM accounts WHERE source_id = 'manual' AND connection_id IN (SELECT id FROM connections WHERE kind = 'manual') "
           "AND NOT EXISTS (SELECT 1 FROM holdings h WHERE h.account_id = accounts.id)");
    Accounts::forgetEmptyManual(db);
    refreshBalance(db);
    Accounts::rememberHoldings(db, Accounts::today());
    all.keep();
    return gone;
}

QJsonArray typed(const Db &db)
{
    QJsonArray all;
    for (const Db::Row &row : db.rows("SELECT h.id, h.symbol, h.name, h.shares, h.cost_per_share, h.price, a.name AS account "
                                      "FROM holdings h JOIN accounts a ON a.id = h.account_id WHERE h.typed = 1 ORDER BY h.id"))
        all << row;
    return all;
}

} // namespace Portfolio
