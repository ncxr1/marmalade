// SPDX-License-Identifier: AGPL-3.0-or-later
// Prices from elsewhere, for when Yahoo Finance has no answer: CoinGecko for crypto and TradingView's public screener for
// what is traded in the United States. Neither needs a key.
#pragma once

#include <QDate>
#include <QJsonObject>
#include <QList>

using Closes = QList<std::pair<QString, double>>; // a day and its closing price, oldest first

namespace Backup {
/// What is known about a symbol, written the way Yahoo does. Empty when nothing is.
QJsonObject lookUp(const QString &symbol);
/// Daily closing prices of a coin. Empty for anything else, or further back than there are prices for.
Closes past(const QString &symbol, const QDate &start);
}
