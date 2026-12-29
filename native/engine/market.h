// SPDX-License-Identifier: AGPL-3.0-or-later
// Market prices and company figures from Yahoo Finance, which the Python helper reads. What it has no answer for comes
// from backup.cpp.
//
// Only used while market data is turned on. What is sent is the ticker symbols asked about, and never amounts, shares or
// anything else about the user.
#pragma once

#include <QDate>
#include <QHash>
#include <QJsonArray>
#include <QJsonObject>
#include <optional>

#include "backup.h"
#include "db.h"
#include "http.h"

struct Quote {
    QString symbol, name, kind, sector, currency;
    double price = 0;
    std::optional<double> before; // the previous close
    QString fetchedAt, zone, source; // the zone is the exchange's
};

/// One thing known about a company, fund or coin.
struct Fact {
    QString name;
    QJsonValue value; // a number, or text
    QString unit; // price, money, percent, number, date or text
    QString shown(const QString &currency) const;
};

struct Details {
    struct Grown {
        QString name;
        std::optional<double> quarter, year; // as fractions, against the same time a year before
    };
    QString symbol, name, kind, currency, sector, industry, about, source, fetchedAt;
    QList<Fact> facts, more; // more: what only the assistant needs
    QString quarter, year; // the days the latest ones ended
    QList<Grown> growth;
    QJsonObject json() const;
};

struct Financials {
    QString symbol, name, currency;
    QStringList periods; // the newest first
    QList<std::pair<QString, QList<std::optional<double>>>> rows;
    QList<std::pair<QString, double>> facts;
};

/// What a valuation starts from. Amounts are for one share unless they say otherwise.
struct Basis {
    QString name, currency;
    double price = 0;
    bool lends = false; // a bank or an insurer, for which Yahoo has no free cash flow
    std::optional<double> earned; // over the last 12 months
    std::optional<double> expected; // next year
    std::optional<double> book, returns; // returns: on equity, as a fraction
    double paidOut = 0;
    std::optional<double> cashFlow; // the whole company's, like the ones below
    double netDebt = 0;
    std::optional<double> shares;
};

namespace Market {
inline const QString BENCHMARK = QStringLiteral("SPY");
struct Range {
    QString name, spoken;
    int days;
};
const QList<Range> &ranges();
/// The days in a range, or nothing when there is no such range.
std::optional<int> daysIn(const QString &range);
QString spoken(const QString &range);
bool isSymbol(const QString &text);
/// How Yahoo writes a symbol: BRK.B is BRK-B and bitcoin is BTC-USD.
QString yahooSymbol(const QString &symbol, const QString &kind = {});

/// Quotes for Yahoo symbols, fetched again when their market has been open since. When a fetch fails the last saved
/// quote is given, with its real time on it.
QHash<QString, Quote> quotes(const Db &db, const QStringList &symbols, bool fresh = false);
/// Daily closing prices, with dividends counted as reinvested. Fetched again when the market has been open since.
QHash<QString, Closes> history(const Db &db, const QStringList &symbols, int days);

// These throw a Problem when there is nothing.
/// What a stock, fund or coin is, and its main figures.
Details details(const QString &symbol);
/// What one share has been paid.
Closes dividends(const QString &symbol);
/// The main lines of a company's statements.
Financials financials(const QString &symbol, bool quarterly = false);
Basis basis(const QString &symbol);
}
