// SPDX-License-Identifier: AGPL-3.0-or-later
// What accounts are worth right now.
//
// A bank's balance has the prices of its last sync in it. With market data on, holdings are worth their current price
// instead, and everything that shows a balance has to agree on that: the Money and Portfolio pages, the tools and the
// tables the assistant can query.
#pragma once

#include "accounts.h"
#include "market.h"

namespace Worth {
/// The price a holding had when the bank last sent it.
double savedPrice(const Db::Row &holding);
/// The current quote of each holding, by its id, where there is one in its account's currency.
QHash<qint64, Quote> liveQuotes(const Db &db, const QList<Db::Row> &holdings, bool live, bool fresh = false);
struct Moved {
    qint64 holding, account;
    double price;
    double change; // how much its value differs from what is in the account's balance
};
QList<Moved> livePrices(const Db &db, bool live);
/// The accounts, with investments at current prices when market data is on.
QList<Account> accounts(const Db &db, bool live, bool hidden = true);
}
