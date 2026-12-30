// SPDX-License-Identifier: AGPL-3.0-or-later
// Saving bank data: connections, accounts, transactions, holdings and what the user changed.
#pragma once

#include <QDate>
#include <QJsonObject>
#include <QList>
#include <optional>

#include "db.h"
#include "given.h"
#include "simplefin.h"

struct Account {
    qint64 id;
    QString institution, name, kind, currency;
    double balance;
    QJsonValue available;
    QString balanceDate;
    bool owed, hidden, byHand, byFile; // by hand: added by the user, who keeps its balance
    QJsonObject json() const;
};

namespace Accounts {
QDate today();
/// What an account is, going by its name.
QString guessKind(const QString &name, double balance, bool hasHoldings);

/// The one live connection: a bank, or the sample data. Null when there is none.
QJsonValue connection(const Db &db);
qint64 addConnection(const Db &db, const QString &kind);
QList<Account> list(const Db &db, bool hidden = true);

/// An account for a bank or lender that can't be connected.
qint64 add(const Db &db, const Given &given, const QString &currency);
void change(const Db &db, qint64 id, const Given &given);
/// An account that files from its bank fill. The name and kind are in what is given.
qint64 addFromFile(const Db &db, const Given &given, const QString &institution, const QString &currency, double balance, const QString &day);
/// Saves payments, sorted into categories. The numbers they came with are made unique.
void addTransactions(const Db &db, qint64 account, const QString &kind, const QList<SimpleFin::Transaction> &found);
void setHoldings(const Db &db, qint64 account, const SimpleFin::Account &found);
void setBalance(const Db &db, qint64 account, double balance, const QString &day);
/// The sample data and its budgets make room for real accounts.
void forgetSample(const Db &db);
/// Only one added by hand or from a file. A bank's accounts go when the bank is disconnected.
bool remove(const Db &db, qint64 id);
/// The connection that holds them goes with the last one.
void forgetEmptyManual(const Db &db);
/// Changes one transaction, or every one from that merchant now and later. How many changed, or nothing if there is no
/// such transaction.
std::optional<int> setCategory(const Db &db, qint64 transaction, const QString &category, bool every);

/// Writes what a sync brought, in one step. Names, types and categories the user chose stay.
void save(const Db &db, qint64 connection, const QList<SimpleFin::Account> &found, const QDate &day);
void markTransfers(const Db &db);
/// Keeps what is held on this day.
void rememberHoldings(const Db &db, const QDate &day);
/// Applies today's rules to what is already saved, leaving what the user filed. A bank only sends recent payments again,
/// so older ones would otherwise keep an old mistake for ever.
void sortAgain(const Db &db);

/// Uses a setup token and remembers the connection. The first sync is a separate step.
void connectBank(const QString &token);
/// Forgets the connection and deletes everything it brought from this device.
void disconnect();
/// Brings in what is new. SimpleFIN limits requests per day, so too many are refused here.
QJsonValue sync(bool first = false, const Stop &stop = {});
/// Whether the daily sync should run now. After a failure it waits a few hours.
bool due(const Db &db);
}
