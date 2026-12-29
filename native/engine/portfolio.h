// SPDX-License-Identifier: AGPL-3.0-or-later
// The investment accounts: what is held, what it is worth, what it gained, how it moved.
#pragma once

#include "accounts.h"
#include "given.h"
#include "market.h"

namespace Portfolio {

using Number = std::optional<double>;

struct Position {
    QString symbol, name, kind, sector;
    QStringList accounts;
    double shares = 0;
    Number price;
    double value = 0;
    double weight = 0; // share of the portfolio, 0 to 1
    Number cost, gain, gainRate, dayChange, dayRate;
};

struct Slice {
    struct Part {
        QString label;
        QString name; // in full, where the label is a ticker symbol
        double value;
    };
    QString name;
    double value = 0, weight = 0;
    QList<Part> holdings; // what is in it, largest first
};

struct Whole {
    QString currency;
    double value = 0;
    Number cost, gain, gainRate; // of the positions whose cost is known
    double costCoverage = 0; // share of the invested value with a known cost
    Number dayChange, dayRate;
    QList<Position> positions;
    QList<Slice> byKind, bySector, byAccount;
    double topWeight = 0, topFiveWeight = 0;
    bool live = false; // prices from the market, not the last sync
    QString asOf;
    std::optional<bool> open; // whether the market is. Nothing when there is no saying
    QList<Account> accounts;
    QJsonObject json() const;
};
/// Everything held. With `live`, prices come from the market; without, from the last sync.
Whole whole(const Db &db, bool live, bool fresh = false);

/// What the holdings returned that were really there on each day, beside the S&P 500. Money put in or taken out is
/// neither a gain nor a loss.
struct Performance {
    QString since; // the first day there is a record of
    Closes own, benchmark; // percent change since the start of what is shown
    double change = 0, benchmarkChange = 0;
    double covered = 0; // share of the latest holdings that has price history
    int days = 0; // trading days with a return
    Number volatility; // a year's worth of daily swings, once there are enough days
    Number beta; // against the S&P 500, once there are enough days
    double worstDrop = 0; // the largest fall from a high point, as a negative share
    QJsonObject json() const;
};
/// Over this many days, or the whole record. Nothing when there is no record or no prices.
std::optional<Performance> performance(const Db &db, std::optional<int> days);
/// The days in a period of the Portfolio page, or nothing when there is no such period.
std::optional<int> daysIn(const QString &period);

/// A holding the user types in, for a brokerage that doesn't share them. Gives its id.
qint64 add(const Db &db, const Given &given, bool live);
bool remove(const Db &db, qint64 id);
QJsonArray typed(const Db &db);
}
