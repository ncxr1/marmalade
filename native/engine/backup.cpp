// SPDX-License-Identifier: AGPL-3.0-or-later
#include "backup.h"

#include <QDateTime>
#include <QJsonArray>
#include <QJsonDocument>
#include <QMap>
#include <QRegularExpression>
#include <QTimeZone>
#include <QUrlQuery>

#include "http.h"

using namespace Qt::StringLiterals;

namespace {

const QString COINGECKO = u"https://api.coingecko.com/api/v3"_s;
constexpr int LONGEST = 365; // days of past prices CoinGecko gives without a key

/// The answer, or null when there isn't one.
QJsonValue ask(const QString &address, const QList<std::pair<QString, QString>> &query = {}, const QJsonObject &body = {})
{
    QUrl url(address);
    if (!query.isEmpty()) {
        QUrlQuery all;
        all.setQueryItems(query);
        url.setQuery(all);
    }
    Http::Ask ask{.url = url, .patience = 10};
    if (!body.isEmpty()) {
        ask.method = "POST";
        ask.headers["Content-Type"] = "application/json";
        ask.body = QJsonDocument(body).toJson(QJsonDocument::Compact);
    }
    const Http got = Http::ask(ask);
    if (got.status < 200 || got.status >= 300)
        return QJsonValue::Null;
    const QJsonDocument read = QJsonDocument::fromJson(got.body);
    return read.isArray() ? QJsonValue(read.array()) : QJsonValue(read.object());
}

QJsonValue numberOr(const QJsonValue &value)
{
    return value.isDouble() ? value : QJsonValue(QJsonValue::Null);
}

QString textOr(const QJsonValue &value, const QString &otherwise = {})
{
    const QString text = value.toString();
    return text.isEmpty() ? otherwise : text;
}

bool isCoin(const QString &symbol)
{
    static const QRegularExpression form(u"^[A-Z0-9]+-USD$"_s);
    return form.match(symbol).hasMatch();
}

/// CoinGecko's name for a coin. Many share a symbol, and the largest comes first.
QString coin(const QString &symbol)
{
    const QString letters = symbol.chopped(4);
    for (const QJsonValue &one : ask(COINGECKO + u"/search"_s, {{u"query"_s, letters}})[u"coins"].toArray())
        if (one[u"symbol"].toString().toUpper() == letters && one[u"market_cap_rank"].toInt())
            return one[u"id"].toString();
    return {};
}

QJsonObject crypto(const QString &symbol)
{
    const QString id = coin(symbol);
    if (id.isEmpty())
        return {};
    const QJsonValue found = ask(COINGECKO + u"/coins/markets"_s, {{u"vs_currency"_s, u"usd"_s}, {u"ids"_s, id}}).toArray().first();
    if (!found[u"current_price"].isDouble())
        return {};
    const double price = found[u"current_price"].toDouble();
    const QJsonValue change = found[u"price_change_24h"];
    return {{u"name"_s, textOr(found[u"name"], symbol)}, {u"kind"_s, u"crypto"_s},
            {u"sector"_s, u""_s},                         {u"industry"_s, u""_s},
            {u"currency"_s, u"USD"_s},                    {u"price"_s, price},
            {u"source"_s, u"CoinGecko"_s},                {u"previous_close"_s, change.isDouble() ? QJsonValue(price - change.toDouble()) : QJsonValue()},
            {u"size"_s, numberOr(found[u"market_cap"])},  {u"supply"_s, numberOr(found[u"circulating_supply"])},
            {u"peak"_s, numberOr(found[u"ath"])}};
}

QJsonObject american(const QString &symbol)
{
    static const QRegularExpression form(u"^[A-Z]{1,5}(-[A-Z])?$"_s);
    if (!form.match(symbol).hasMatch())
        return {}; // an index, or traded elsewhere
    // Theirs, and ours.
    static const QList<std::pair<QString, QString>> columns{
        {u"description"_s, u"name"_s}, {u"close"_s, u"price"_s}, {u"change"_s, u"change"_s}, {u"type"_s, u"type"_s}, {u"typespecs"_s, u"specs"_s},
        {u"sector"_s, u"sector"_s}, {u"industry"_s, u"industry"_s}, {u"currency"_s, u"currency"_s}, {u"market_cap_basic"_s, u"size"_s},
        {u"price_earnings_ttm"_s, u"pe"_s}, {u"dividends_yield_current"_s, u"yield"_s}, {u"beta_1_year"_s, u"beta"_s},
        {u"price_52_week_high"_s, u"high"_s}, {u"price_52_week_low"_s, u"low"_s}};
    QJsonArray tickers, asked;
    for (const QString &exchange : {u"NASDAQ"_s, u"NYSE"_s, u"AMEX"_s, u"CBOE"_s, u"OTC"_s})
        tickers << exchange + u':' + QString(symbol).replace(u'-', u'.');
    for (const auto &[theirs, ours] : columns)
        asked << theirs;
    const QJsonValue answer =
        ask(u"https://scanner.tradingview.com/america/scan"_s, {}, {{u"symbols"_s, QJsonObject{{u"tickers"_s, tickers}}}, {u"columns"_s, asked}});
    const QJsonArray row = answer[u"data"].toArray().first()[u"d"].toArray();
    if (row.size() != columns.size())
        return {};
    QJsonObject found;
    for (qsizetype at = 0; at < columns.size(); ++at)
        found[columns[at].second] = row[at];
    if (!found.value(u"price").isDouble())
        return {};
    const QString type = found.take(u"type").toString();
    const QJsonArray specs = found.take(u"specs").toArray();
    const QJsonValue change = found.take(u"change");
    const bool stock = type == u"stock" || type == u"dr";
    found[u"name"] = textOr(found.value(u"name"), symbol);
    found[u"kind"] = stock ? u"stock"_s : specs.contains(u"etf"_s) ? u"etf"_s : u"fund"_s;
    for (const QString &name : {u"sector"_s, u"industry"_s})
        found[name] = stock ? textOr(found.value(name)) : QString();
    found[u"currency"] = textOr(found.value(u"currency"), u"USD"_s);
    found[u"source"] = u"TradingView"_s;
    found[u"previous_close"] = change.isDouble() ? QJsonValue(found.value(u"price").toDouble() / (1 + change.toDouble() / 100)) : QJsonValue();
    return found;
}

} // namespace

QJsonObject Backup::lookUp(const QString &symbol)
{
    return isCoin(symbol) ? crypto(symbol) : american(symbol);
}

Closes Backup::past(const QString &symbol, const QDate &start)
{
    const qint64 days = start.daysTo(QDateTime::currentDateTimeUtc().date());
    if (!isCoin(symbol) || days <= 0 || days > LONGEST)
        return {};
    const QString id = coin(symbol);
    if (id.isEmpty())
        return {};
    const QJsonValue answer = ask(COINGECKO + u"/coins/%1/market_chart"_s.arg(id),
                                  {{u"vs_currency"_s, u"usd"_s}, {u"days"_s, QString::number(days)}, {u"interval"_s, u"daily"_s}});
    QMap<QString, double> byDay;
    for (const QJsonValue &point : answer[u"prices"].toArray())
        byDay[QDateTime::fromMSecsSinceEpoch(qint64(point[0].toDouble()), QTimeZone::UTC).date().toString(Qt::ISODate)] = point[1].toDouble();
    Closes all;
    for (auto one = byDay.begin(); one != byDay.end(); ++one)
        all << std::pair{one.key(), one.value()};
    return all;
}
