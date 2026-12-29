// SPDX-License-Identifier: AGPL-3.0-or-later
// What the saved transactions and balances add up to.
//
// The screens and the assistant both get their numbers from here, so they can't disagree. Hidden accounts and accounts
// in another currency are left out of every total.
#pragma once

#include <QDate>
#include <QJsonArray>
#include <QJsonObject>
#include <QUrlQuery>

#include "accounts.h"

namespace Insights {
double cents(double value);
/// A number with commas in it.
QString commas(double value, int decimals);
/// An amount the way it is written.
QString money(double value, const QString &currency);
QDate monthStart(const QDate &day, int back = 0);
QDate monthEnd(const QDate &day);
QString mainCurrency(const QList<Account> &accounts);

struct Totals {
    double netWorth = 0, cash = 0, invested = 0, owed = 0;
    QString currency;
    QStringList others; // other currencies
    QJsonObject json() const;
};
/// With `live`, investments are at current prices.
Totals totals(const Db &db, bool live = false);

struct Month {
    QString month; // 2026-12
    double income = 0, spending = 0;
    QList<std::pair<QString, double>> categories; // the most spent first
    bool partial = false; // still going, or before the saved history starts
    double spent(const QString &category) const;
    QJsonObject json() const;
};
QDate oldestDay(const Db &db);
/// Income and spending by month, oldest first, up to `count` months with this one last.
QList<Month> months(const Db &db, int count, const QDate &day = Accounts::today());

/// This month so far beside the same days of last month.
struct Pace {
    double thisMonth = 0, lastMonthSameDay = 0, lastMonth = 0;
    bool comparable = false; // false when last month's history is incomplete
    QJsonObject json() const;
};
Pace pace(const Db &db, const QDate &day = Accounts::today());

/// Cash on hand by day, worked back from today's balances through the transactions. It starts where the history of every
/// bank involved starts.
QJsonArray cashHistory(const Db &db, const QDate &day = Accounts::today());
/// Net worth on the days Marmalade saw every balance, and now. It is never guessed backwards.
QJsonArray netWorthHistory(const Db &db, bool live = false);

struct Recurring {
    QString merchant;
    QString category; // empty for a bill typed in that no payment matches
    QString cadence; // or varies, or once
    double amount = 0; // what it last cost, or what the user typed
    double monthly = 0; // nothing while it has only been paid once
    QDate last, next;
    std::optional<double> was; // what it cost before, if it went up
    QJsonObject choice; // what the user said about it. Null means: go by the payments
    bool quiet = false; // not paid for so long that it looks stopped, so it isn't counted
    QJsonObject json() const;
};
/// Bills and subscriptions. Everything in Utilities and Subscriptions is one, so is anything paid at regular gaps for
/// about the same amount, and whatever the user added. What the user took off the list stays off.
QList<Recurring> recurring(const Db &db, const QDate &day = Accounts::today());
/// Adds a bill, changes one, or takes one off the list.
void setBill(const Db &db, const Given &given);
/// Who has been paid and isn't on the bills list, to pick a new bill from.
QJsonArray payees(const Db &db);

struct Budget {
    QString category;
    double monthly = 0, spent = 0, left = 0;
    QJsonObject json() const;
};
QList<Budget> budgets(const Db &db, const QDate &day = Accounts::today());
void setBudget(const Db &db, const Given &given);

/// The few things worth knowing without asking.
QJsonArray notices(const Db &db, const QDate &day = Accounts::today());
QJsonObject transactions(const Db &db, const QUrlQuery &query);
/// Everything the Money page shows.
QJsonObject overview(const Db &db);
}
