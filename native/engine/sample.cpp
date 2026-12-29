// SPDX-License-Identifier: AGPL-3.0-or-later
#include "sample.h"

#include <QRandomGenerator>

#include "accounts.h"
#include "insights.h"
#include "place.h"

using namespace Qt::StringLiterals;
using Insights::cents;
using Insights::monthStart;
using SimpleFin::Holding;
using SimpleFin::Transaction;

namespace {

const QString THANKS = u"PAYMENT THANK YOU"_s;

double sum(const QList<Transaction> &items)
{
    double all = 0;
    for (const Transaction &one : items)
        all += one.amount;
    return all;
}

QList<SimpleFin::Account> build(const QDate &today)
{
    QRandomGenerator pick(7); // the same every time
    const auto between = [&pick](double low, double high) { return cents(low + pick.generateDouble() * (high - low)); };
    const auto oneOf = [&pick](const QStringList &list) { return list[pick.bounded(list.size())]; };
    QList<Transaction> checking, savings, card, loan;
    const auto add = [&today](QList<Transaction> &where, const QDate &day, double amount, const QString &text) {
        if (day <= today)
            where << Transaction{u"s%1"_s.arg(where.size()), day.toString(Qt::ISODate), amount, text, false};
    };

    const QDate start = monthStart(today, 12);
    for (int back = 12; back >= 0; --back) {
        const auto on = [first = monthStart(today, back)](int day) { return first.addDays(day - 1); };
        add(checking, on(1), -1650, u"MAPLE COURT APARTMENTS RENT"_s);
        add(checking, on(9), -between(78, 128), u"CITY POWER & ELECTRIC"_s);
        add(checking, on(12), -64.99, u"XFINITY INTERNET"_s);
        add(checking, on(18), -118.40, u"GEICO INSURANCE"_s);
        add(checking, on(20), -400, u"ONLINE TRANSFER TO SAVINGS"_s);
        add(savings, on(20), 400, u"ONLINE TRANSFER FROM CHECKING"_s);
        add(checking, on(22), -500, u"SAMPLE BROKERAGE TRANSFER"_s);
        add(checking, on(15), -215, u"STUDENT LOAN PAYMENT"_s);
        add(loan, on(15), 215, u"PAYMENT RECEIVED"_s);
        add(savings, on(28), between(38, 44), u"INTEREST PAID"_s);
        add(card, on(5), back ? -15.49 : -17.99, u"NETFLIX.COM"_s);
        add(card, on(7), -11.99, u"SPOTIFY USA"_s);
        add(card, on(3), -39, u"PLANET FITNESS MEMBERSHIP"_s);
    }
    for (QDate day = start.addDays((12 - start.dayOfWeek()) % 7); day <= today; day = day.addDays(14)) // every other Friday
        add(checking, day, 2412.36, u"ACME CORP PAYROLL DIRECT DEP"_s);

    const QStringList groceries{u"TRADER JOE'S #512"_s, u"WHOLE FOODS MKT 10233"_s, u"KROGER #0417"_s, u"ALDI 68012"_s},
        dining{u"CHIPOTLE 1842"_s,   u"SQ *BLUE BOTTLE COFFEE"_s, u"TST* NOODLE KITCHEN"_s,
               u"STARBUCKS 04411"_s, u"DOORDASH*THAI GARDEN"_s,   u"SWEETGREEN 55"_s},
        shops{u"AMAZON.COM*2K4LT91"_s, u"TARGET 00021"_s, u"UNIQLO USA"_s, u"BEST BUY 1108"_s, u"IKEA 211"_s},
        moving{u"SHELL OIL 57442"_s, u"UBER *TRIP"_s, u"METRO TRANSIT FARE"_s}, fun{u"AMC THEATRES 0221"_s, u"STEAM PURCHASE"_s, u"TICKETMASTER"_s};
    for (QDate day = start; day <= today; day = day.addDays(1)) {
        const auto maybe = [&](double chance, double low, double high, const QStringList &where) {
            if (pick.generateDouble() < chance)
                add(card, day, -between(low, high), oneOf(where));
        };
        if (day.dayOfWeek() == Qt::Tuesday || day.dayOfWeek() == Qt::Saturday)
            maybe(1, 38, 112, groceries);
        maybe(0.42, 6, 46, dining);
        maybe(0.13, 14, 160, shops);
        maybe(0.17, 4, 52, moving);
        maybe(0.04, 12, 85, fun);
        maybe(0.02, 8, 60, {u"CVS PHARMACY 7721"_s});
    }
    const QDate trip = monthStart(today, 5).addDays(11);
    add(card, trip, -412.80, u"DELTA AIR LINES 00623"_s);
    add(card, trip.addDays(20), -538.14, u"MARRIOTT DENVER"_s);
    add(card, monthStart(today, 2).addDays(16), 64.50, u"AMAZON.COM*REFUND"_s);

    // The card is paid off each month with what was charged the month before.
    for (int back = 11; back >= 0; --back) {
        const QDate first = monthStart(today, back), when = first.addDays(9);
        const QString from = monthStart(today, back + 1).toString(Qt::ISODate), until = first.toString(Qt::ISODate);
        double due = 0;
        for (const Transaction &one : std::as_const(card))
            if (one.date >= from && one.date < until && one.description != THANKS)
                due -= one.amount;
        add(checking, when, -cents(due), u"SAMPLE CARD AUTOPAY PAYMENT"_s);
        add(card, when, cents(due), THANKS);
    }

    const QString bank = u"Sample Bank"_s, broker = u"Sample Brokerage"_s, dollars = u"USD"_s, stamp = today.toString(Qt::ISODate);
    const auto account = [&](const QString &id, const QString &where, const QString &name, double opening, const QList<Transaction> &items,
                             const QList<Holding> &held = {}) {
        double balance = opening + sum(items);
        for (const Holding &one : held)
            balance += *one.value;
        return SimpleFin::Account{id, where, name, dollars, cents(balance), std::nullopt, stamp, items, held};
    };
    const auto shares = [](const QString &symbol, const QString &name, double count, double price, std::optional<double> cost) {
        return Holding{symbol, name, count, count * price, cost};
    };
    const QString everything = u"Vanguard Total Stock Market ETF"_s;
    return {account(u"s-check"_s, bank, u"Checking ••4821"_s, 5200, checking),
            account(u"s-save"_s, bank, u"High-Yield Savings ••9034"_s, 11800, savings),
            account(u"s-card"_s, u"Sample Card"_s, u"Rewards Credit Card ••1177"_s, -640, card),
            account(u"s-loan"_s, bank, u"Student Loan"_s, -17350, loan),
            account(u"s-tax"_s, broker, u"Individual Brokerage"_s, 0, {},
                    {shares(u"VTI"_s, everything, 62, 338.20, 241.75), shares(u"AAPL"_s, u"Apple Inc."_s, 24, 271.40, 168.90),
                     shares(u"NVDA"_s, u"NVIDIA Corporation"_s, 40, 184.60, 61.20),
                     shares(u"COST"_s, u"Costco Wholesale Corporation"_s, 5, 884.50, 712),
                     shares(u"DIS"_s, u"The Walt Disney Company"_s, 30, 108.75, 121.30),
                     shares(u"SPAXX"_s, u"Fidelity Government Money Market"_s, 1284.55, 1, std::nullopt)}),
            account(u"s-roth"_s, broker, u"Roth IRA"_s, 0, {},
                    {shares(u"VTI"_s, everything, 21.5, 338.20, 262.10),
                     shares(u"VXUS"_s, u"Vanguard Total International Stock ETF"_s, 88, 76.10, 60.45),
                     shares(u"BND"_s, u"Vanguard Total Bond Market ETF"_s, 70, 74.30, 76.85)})};
}

} // namespace

void Sample::load(const Db &db)
{
    const QDate today = Accounts::today();
    const qint64 connection = Accounts::addConnection(db, u"sample"_s);
    Accounts::save(db, connection, build(today), today);
    Accounts::markTransfers(db);
    // As if the sample holdings had been watched for a year, so there is a chart to see.
    Accounts::rememberHoldings(db, monthStart(today, 12));
    db.run("UPDATE connections SET last_sync = ? WHERE id = ?", {stampSeconds(), connection});
    db.run("INSERT INTO budgets VALUES ('Dining', 350), ('Groceries', 650), ('Shopping', 300) "
           "ON CONFLICT DO UPDATE SET monthly = excluded.monthly");
}
