// SPDX-License-Identifier: AGPL-3.0-or-later
#include "imports.h"

#include <QFileInfo>
#include <QHash>
#include <QJsonArray>
#include <QMutex>
#include <algorithm>
#include <cmath>
#include <functional>

#include "accounts.h"
#include "bankfile.h"
#include "insights.h"
#include "place.h"

using namespace Qt::StringLiterals;
using BankFile::Columns;
using BankFile::Found;
using SimpleFin::Transaction;

namespace {

constexpr int NEAR = 3; // days between when a payment was made and when it was booked

struct Opened {
    QString id, name;
    BankFile::Sheet sheet; // of a CSV file
    Columns columns;
    QList<Found> accounts;
    int left = 0; // rows that aren't payments
};

QMutex guard;
Opened opened;

qint64 cents(double amount)
{
    return std::llround(amount * 100);
}

QString familyOf(const QString &id)
{
    return id.startsWith(u"ofx:") ? u"ofx"_s : id.startsWith(u"csv:") ? u"csv"_s : u"bank"_s;
}

struct Plan {
    QList<Transaction> fresh;
    int known = 0;
    double later = 0; // what the new ones after the account's balance add up to
};

/// Which payments of a file an account doesn't have yet. Each saved one stands for one in the file, so two coffees on a
/// day stay two. The same payment can carry another number, name or day when it came another way.
Plan plan(const Db &db, qint64 account, const QString &balanceDate, const QList<Transaction> &items)
{
    struct Saved {
        QString id, text;
        QDate date;
        bool used = false;
    };
    QHash<qint64, QList<Saved>> saved;
    for (const Db::Row &row : db.rows("SELECT source_id, date, amount, description FROM transactions WHERE account_id = ?", {account}))
        saved[cents(row[u"amount"].toDouble())] << Saved{row[u"source_id"].toString(), row[u"description"].toString().simplified().toLower(),
                                                         QDate::fromString(row[u"date"].toString(), Qt::ISODate)};
    QList<bool> known(items.size(), false);
    const auto match = [&](const std::function<bool(const Transaction &, const Saved &, qint64 days)> &same) {
        for (qsizetype i = 0; i < items.size(); ++i) {
            const auto there = known[i] ? saved.end() : saved.find(cents(items[i].amount));
            if (there == saved.end())
                continue;
            const QDate day = QDate::fromString(items[i].date, Qt::ISODate);
            Saved *best = nullptr;
            for (Saved &one : *there)
                if (const qint64 days = std::abs(one.date.daysTo(day));
                    !one.used && same(items[i], one, days) && (!best || days < std::abs(best->date.daysTo(day))))
                    best = &one;
            if (best)
                known[i] = best->used = true;
        }
    };
    match([](const Transaction &item, const Saved &one, qint64) { return item.id != u"csv:" && item.id == one.id; });
    match([](const Transaction &item, const Saved &one, qint64 days) { return !days && item.description.simplified().toLower() == one.text; });
    match([](const Transaction &, const Saved &, qint64 days) { return !days; });
    match([](const Transaction &item, const Saved &one, qint64 days) { return days <= NEAR && familyOf(item.id) != familyOf(one.id); });

    Plan made;
    for (qsizetype i = 0; i < items.size(); ++i) {
        if (known[i]) {
            ++made.known;
            continue;
        }
        made.fresh << items[i];
        if (items[i].date > balanceDate)
            made.later += items[i].amount;
    }
    return made;
}

struct Target {
    qint64 id;
    QString name, currency, kind, balanceDate;
    double balance;
    bool kept, owed; // kept: its bank says what the balance is
};

QList<Target> targets(const Db &db)
{
    QList<Target> all;
    for (const Db::Row &row : db.rows("SELECT a.*, c.kind AS link FROM accounts a JOIN connections c ON c.id = a.connection_id "
                                      "WHERE c.kind != 'sample' AND a.source_id != 'manual' ORDER BY a.name, a.id"))
        all << Target{row[u"id"].toInteger(),       row[u"name"].toString(),        row[u"currency"].toString(),
                      row[u"kind"].toString(),      row[u"balance_date"].toString(), row[u"balance"].toDouble(),
                      row[u"link"].toString() == u"simplefin", row[u"owed"].toInt() != 0};
    return all;
}

/// What an account's balance is after the import, and from which day. Nothing when the bank keeps it.
std::optional<std::pair<double, QString>> balanceAfter(const Target &target, const Found &found, const Plan &made, bool sheet)
{
    if (target.kept)
        return {};
    const bool debt = target.kind == u"credit" || target.kind == u"loan";
    // A running balance in a CSV file can be what is owed as a plain number, so for debt the payments are added up.
    if (found.balanced && !(sheet && debt)) {
        if (found.account.balanceDate < target.balanceDate)
            return {};
        return std::pair{target.owed ? -std::abs(found.account.balance) : found.account.balance, found.account.balanceDate};
    }
    if (!cents(made.later))
        return {};
    QString last = target.balanceDate;
    for (const Transaction &one : made.fresh)
        last = std::max(last, one.date);
    return std::pair{Insights::cents(target.balance + made.later), last};
}

qint64 suggested(const Db &db, const Found &found, const QList<std::pair<qint64, int>> &overlaps)
{
    QList<qint64> before;
    for (const Db::Row &row : db.rows("SELECT account_id FROM imported WHERE source = ?", {found.source}))
        before << row[u"account_id"].toInteger();
    qint64 best = 0;
    int most = 0;
    bool fits = false;
    for (const auto &[account, same] : overlaps) {
        fits |= before.size() == 1 && account == before[0];
        if ((before.contains(account) || same >= 3) && same > most) {
            best = account;
            most = same;
        }
    }
    return best ? best : fits ? before[0] : 0;
}

QJsonObject described(const Db &db)
{
    const bool sheet = !opened.sheet.rows.isEmpty();
    const QList<Target> all = targets(db);
    QJsonArray accounts;
    for (const Found &found : std::as_const(opened.accounts)) {
        const SimpleFin::Account &one = found.account;
        QJsonArray places;
        QList<std::pair<qint64, int>> overlaps;
        for (const Target &target : all) {
            if (!one.currency.isEmpty() && one.currency != target.currency)
                continue;
            const Plan made = plan(db, target.id, target.balanceDate, one.transactions);
            const auto balance = balanceAfter(target, found, made, sheet);
            overlaps << std::pair{target.id, made.known};
            places << QJsonObject{{u"id"_s, target.id},
                                  {u"name"_s, target.name},
                                  {u"currency"_s, target.currency},
                                  {u"fresh"_s, made.fresh.size()},
                                  {u"balance"_s, balance ? QJsonValue(balance->first) : QJsonValue::Null}};
        }
        QString from, to;
        for (const Transaction &payment : one.transactions) {
            from = from.isEmpty() ? payment.date : std::min(from, payment.date);
            to = std::max(to, payment.date);
        }
        QJsonArray sample;
        for (const Transaction &payment : one.transactions.mid(0, 4))
            sample << QJsonObject{{u"date"_s, payment.date}, {u"text"_s, payment.description}, {u"amount"_s, payment.amount}};
        accounts << QJsonObject{{u"name"_s, one.name},
                                {u"kind"_s, found.kind},
                                {u"currency"_s, one.currency},
                                {u"count"_s, one.transactions.size()},
                                {u"holdings"_s, one.holdings.size()},
                                {u"from"_s, from},
                                {u"to"_s, to},
                                {u"balance"_s, found.balanced ? QJsonValue(one.balance) : QJsonValue::Null},
                                {u"balance_date"_s, one.balanceDate},
                                {u"sample"_s, sample},
                                {u"account"_s, suggested(db, found, overlaps)},
                                {u"targets"_s, places}};
    }
    return {{u"id"_s, opened.id},
            {u"name"_s, opened.name},
            {u"head"_s, QJsonArray::fromStringList(opened.sheet.head)},
            {u"columns"_s, sheet ? QJsonValue(opened.columns.json()) : QJsonValue::Null},
            {u"left"_s, opened.left},
            {u"accounts"_s, accounts}};
}

void readSheet()
{
    auto [found, left] = BankFile::readRows(opened.sheet, opened.columns);
    found.account.name = QFileInfo(opened.name).completeBaseName().left(80);
    opened.accounts = {found};
    opened.left = left;
}

void needOpen(const QString &id)
{
    if (id.isEmpty() || id != opened.id)
        throw Problem{409, u"Choose the file again."_s};
}

} // namespace

QJsonObject Imports::open(const Db &db, const QString &name, const QByteArray &data)
{
    const QMutexLocker lock(&guard);
    const auto text = BankFile::textOf(data);
    if (!text || text->trimmed().isEmpty())
        throw Problem{422, name + u" isn't a bank file. OFX, QFX and CSV files work."_s};
    Opened next{newId(), name, {}, {}, {}, 0};
    if (BankFile::isOfx(*text)) {
        next.accounts = BankFile::readOfx(*text);
        if (next.accounts.isEmpty())
            throw Problem{422, u"There are no accounts in %1."_s.arg(name)};
    } else {
        next.sheet = BankFile::readSheet(*text);
        if (next.sheet.rows.isEmpty())
            throw Problem{422, u"There are no payments with a date and an amount in %1."_s.arg(name)};
        next.columns = BankFile::guess(next.sheet);
    }
    opened = next;
    if (!opened.sheet.rows.isEmpty()) {
        // The columns that were chosen for a file like this before.
        readSheet();
        if (const auto row = db.row("SELECT columns FROM imported WHERE source = ? AND columns != '' ORDER BY rowid DESC", {opened.accounts[0].source})) {
            const bool dayFirst = opened.columns.dayFirst, unsure = opened.columns.unsure;
            opened.columns = Columns::from(readJson(row->value(u"columns"_s).toString()).toObject(), int(opened.sheet.head.size()));
            if (!unsure) // this file shows it
                opened.columns.dayFirst = dayFirst;
            opened.columns.unsure = unsure;
            readSheet();
        }
    }
    return described(db);
}

QJsonObject Imports::look(const Db &db, const QString &id, const Given &given)
{
    const QMutexLocker lock(&guard);
    needOpen(id);
    if (!opened.sheet.rows.isEmpty()) {
        opened.columns = Columns::from(given.all()[u"columns"].toObject(), int(opened.sheet.head.size()));
        readSheet();
    }
    return described(db);
}

QJsonObject Imports::save(const Db &db, const QString &id, const Given &given)
{
    const QMutexLocker lock(&guard);
    needOpen(id);
    const QJsonArray chosen = given.all()[u"accounts"].toArray();
    if (chosen.size() != opened.accounts.size())
        Given::wrong(u"accounts"_s);
    const bool sheet = !opened.sheet.rows.isEmpty();
    if (sheet && !opened.columns.complete())
        throw Problem{422, u"Choose the columns with the date and the amount."_s};
    const QList<Target> all = targets(db);
    qint64 added = 0, known = 0;
    int accounts = 0;
    Together together(db);
    for (qsizetype i = 0; i < chosen.size(); ++i) {
        const Given one(QJsonDocument(chosen[i].toObject()).toJson());
        if (one.on(u"skip"))
            continue;
        const Found &found = opened.accounts[i];
        qint64 account = one.all()[u"account"].toInteger();
        Target target{};
        if (account) {
            const auto there = std::ranges::find(all, account, &Target::id);
            if (there == all.end() || (!found.account.currency.isEmpty() && there->currency != found.account.currency))
                throw Problem{404, u"No such account"_s};
            target = *there;
        } else {
            Accounts::forgetSample(db);
            const QString currency = found.account.currency.isEmpty() ? Insights::mainCurrency(Accounts::list(db)) : found.account.currency;
            const bool typed = one.has(u"balance");
            if (!typed && !found.balanced)
                throw Problem{422, u"Give it a name and a balance."_s};
            account = Accounts::addFromFile(db, one, found.account.institution, currency,
                                            typed ? one.all()[u"balance"].toDouble() : found.account.balance,
                                            typed ? Accounts::today().toString(Qt::ISODate) : found.account.balanceDate);
            // Its balance is right as it is, so payments don't change it.
            target = {account, {}, currency, one.text(u"kind"), u"9999"_s, 0, true, false};
        }
        const Plan made = plan(db, account, target.balanceDate, found.account.transactions);
        Accounts::addTransactions(db, account, target.kind, made.fresh);
        added += made.fresh.size();
        known += made.known;
        ++accounts;
        const auto balance = balanceAfter(target, found, made, sheet);
        if (balance)
            Accounts::setBalance(db, account, balance->first, balance->second);
        if (!found.account.holdings.isEmpty() && (balance || target.balanceDate == u"9999"))
            Accounts::setHoldings(db, account, found.account);
        db.run("INSERT INTO imported (source, account_id, columns) VALUES (?, ?, ?) ON CONFLICT DO UPDATE SET columns = excluded.columns",
               {found.source, account, sheet ? compact(opened.columns.json()) : QString()});
    }
    if (!accounts)
        throw Problem{422, u"Choose at least one account."_s};
    Accounts::rememberHoldings(db, Accounts::today());
    together.keep();
    Accounts::markTransfers(db);
    opened = {};
    return {{u"added"_s, added}, {u"known"_s, known}, {u"accounts"_s, accounts}};
}
