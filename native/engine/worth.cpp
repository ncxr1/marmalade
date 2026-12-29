// SPDX-License-Identifier: AGPL-3.0-or-later
#include "worth.h"

#include "insights.h"
#include "simplefin.h"

using namespace Qt::StringLiterals;

double Worth::savedPrice(const Db::Row &holding)
{
    const double price = holding[u"price"].toDouble();
    return price ? price : holding[u"cost_per_share"].toDouble();
}

QHash<qint64, Quote> Worth::liveQuotes(const Db &db, const QList<Db::Row> &holdings, bool live, bool fresh)
{
    if (!live)
        return {};
    QHash<qint64, QString> currencies, symbols;
    for (const Db::Row &row : db.rows("SELECT id, currency FROM accounts"))
        currencies[row[u"id"].toInteger()] = row[u"currency"].toString();
    QStringList wanted;
    for (const Db::Row &row : holdings) {
        const QString symbol = row[u"symbol"].toString(), kind = row[u"kind"].toString();
        if (!symbol.isEmpty() && kind != u"cash" && !SimpleFin::isCash(symbol, row[u"name"].toString()))
            wanted << (symbols[row[u"id"].toInteger()] = Market::yahooSymbol(symbol, kind));
    }
    const QHash<QString, Quote> found = Market::quotes(db, wanted, fresh);
    QHash<qint64, Quote> all;
    for (const Db::Row &row : holdings) {
        const qint64 id = row[u"id"].toInteger();
        const auto quote = found.constFind(symbols.value(id));
        if (quote != found.constEnd() && quote->currency == currencies.value(row[u"account_id"].toInteger()))
            all[id] = *quote;
    }
    return all;
}

QList<Worth::Moved> Worth::livePrices(const Db &db, bool live)
{
    if (!live)
        return {};
    const QList<Db::Row> holdings = db.rows("SELECT * FROM holdings ORDER BY id");
    const QHash<qint64, Quote> quotes = liveQuotes(db, holdings, live);
    QList<Moved> all;
    for (const Db::Row &row : holdings) {
        const auto quote = quotes.constFind(row[u"id"].toInteger());
        if (quote == quotes.constEnd())
            continue;
        const double before = savedPrice(row);
        all << Moved{quote.key(), row[u"account_id"].toInteger(), quote->price,
                     row[u"shares"].toDouble() * (quote->price - (before ? before : quote->price))};
    }
    return all;
}

QList<Account> Worth::accounts(const Db &db, bool live, bool hidden)
{
    QHash<qint64, double> moved;
    for (const Moved &one : livePrices(db, live))
        moved[one.account] += one.change;
    QList<Account> all = Accounts::list(db, hidden);
    for (Account &account : all)
        if (moved.contains(account.id))
            account.balance = Insights::cents(account.balance + moved[account.id]);
    return all;
}
