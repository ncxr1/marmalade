// SPDX-License-Identifier: AGPL-3.0-or-later
#include "accounts.h"

#include <QDateTime>
#include <QHash>
#include <QJsonArray>
#include <QJsonDocument>
#include <QMutex>
#include <QSet>
#include <algorithm>
#include <cmath>
#include <map>
#include <mutex>

#include "categories.h"
#include "place.h"
#include "secrets.h"
#include "waits.h"

using namespace Qt::StringLiterals;
using SimpleFin::Trouble;

namespace {

const QString ACCESS = u"simplefin-access"_s;
const QStringList KINDS{u"cash"_s, u"savings"_s, u"credit"_s, u"loan"_s, u"investment"_s, u"other"_s};
constexpr qint64 HOUR = 3600, FRESH = 20 * HOUR;
constexpr double MOST = 1e12;
// The account that collects typed holdings is worth what those holdings are, so it isn't one kept by hand.
const QByteArray ACCOUNTS = "SELECT a.*, c.kind = 'manual' AND a.source_id LIKE 'hand-%' AS by_hand, "
                            "c.kind = 'manual' AND a.source_id LIKE 'file-%' AS by_file "
                            "FROM accounts a JOIN connections c ON c.id = a.connection_id ";

bool isDebt(const QString &kind)
{
    return kind == u"credit" || kind == u"loan";
}

/// Some banks report what you owe as a plain positive number. When an account is marked as money owed, or is a card or
/// loan typed in by hand, its balance always counts against you.
double signedBalance(double balance, bool owed)
{
    return owed ? -std::abs(balance) : balance;
}

QVariant maybe(const std::optional<double> &value)
{
    return value ? QVariant(*value) : QVariant();
}

QString iso(const QDate &day)
{
    return day.toString(Qt::ISODate);
}

double numberIn(const Given &given, const QString &name)
{
    const QJsonValue value = given.all()[name];
    if (!value.isDouble() || std::abs(value.toDouble()) > MOST)
        Given::wrong(name);
    return value.toDouble();
}

std::optional<Db::Row> connectionRow(const Db &db)
{
    return db.row("SELECT * FROM connections WHERE kind IN ('simplefin', 'sample') LIMIT 1");
}

void keepBalance(const Db &db, qint64 id, double balance, const QString &day = iso(Accounts::today()))
{
    db.run("UPDATE accounts SET balance = ?, balance_date = ? WHERE id = ?", {balance, day, id});
    db.run("INSERT INTO balances VALUES (?, ?, ?) ON CONFLICT DO UPDATE SET balance = excluded.balance", {id, day, balance});
}

QHash<QString, QString> rules(const Db &db)
{
    QHash<QString, QString> found;
    for (const Db::Row &row : db.rows("SELECT * FROM category_rules"))
        found[row[u"merchant"].toString()] = row[u"category"].toString();
    return found;
}

/// A payment that came in with a file earlier becomes the one the bank sends now, so that it isn't there twice.
void takeOver(const Db &db, qint64 id, const QList<SimpleFin::Transaction> &found)
{
    const char *FILED = "account_id = ? AND (source_id LIKE 'ofx:%' OR source_id LIKE 'csv:%')";
    if (!db.row((QByteArray("SELECT 1 FROM transactions WHERE ") + FILED).constData(), {id}))
        return;
    const QByteArray sql = QByteArray("UPDATE transactions SET source_id = ? WHERE id = (SELECT id FROM transactions WHERE ") + FILED
        + " AND abs(amount - ?) < 0.005 AND abs(julianday(date) - julianday(?)) <= ? ORDER BY abs(julianday(date) - julianday(?)), id LIMIT 1)";
    QSet<QString> known;
    for (const Db::Row &row : db.rows("SELECT source_id FROM transactions WHERE account_id = ?", {id}))
        known << row[u"source_id"].toString();
    for (const int days : {0, 3}) // the ones on the same day first
        for (const SimpleFin::Transaction &item : found)
            if (!known.contains(item.id) && db.run(sql.constData(), {item.id, id, item.amount, item.date, days, item.date}))
                known << item.id;
}

void saveTransactions(const Db &db, qint64 id, const QString &kind, const QList<SimpleFin::Transaction> &found,
                      const QHash<QString, QString> &chosen)
{
    for (const SimpleFin::Transaction &item : found) {
        const QString merchant = Categories::merchantOf(item.description);
        const bool filed = chosen.contains(merchant);
        const QString category = filed ? chosen[merchant] : Categories::guess(item.description, item.amount, kind);
        db.run("INSERT INTO transactions (account_id, source_id, date, amount, description, merchant, category, "
               "category_chosen, pending) VALUES (?,?,?,?,?,?,?,?,?) "
               "ON CONFLICT (account_id, source_id) DO UPDATE SET date = excluded.date, amount = excluded.amount, "
               "description = excluded.description, merchant = excluded.merchant, pending = excluded.pending, "
               "category = CASE WHEN category_chosen THEN category ELSE excluded.category END",
               {id, item.id, item.date, item.amount, item.description, merchant, category, filed, item.pending});
    }
}

QString holdingKind(const SimpleFin::Holding &holding)
{
    const QString text = holding.name.toLower();
    const auto has = [&text](std::initializer_list<QStringView> words) {
        return std::ranges::any_of(words, [&text](QStringView word) { return text.contains(word); });
    };
    if (SimpleFin::isCash(holding.symbol, holding.name))
        return u"cash"_s;
    if (has({u"bitcoin", u"ethereum", u"crypto"}))
        return u"crypto"_s;
    if (text.simplified().split(u' ').contains(u"etf"_s))
        return u"etf"_s;
    if (has({u"fund", u"index", u"target date", u"admiral"}))
        return u"fund"_s;
    return has({u"bond", u"treasury", u"note due"}) ? u"bond"_s : u"stock"_s;
}

void saveHoldings(const Db &db, qint64 id, const SimpleFin::Account &found)
{
    if (found.holdings.isEmpty())
        return; // some banks leave them out now and then; keep what is there
    QSet<QString> listed;
    for (const Db::Row &row : db.rows("SELECT symbol FROM quotes WHERE kind != 'cash'"))
        listed << row[u"symbol"].toString();
    db.run("DELETE FROM holdings WHERE account_id = ?", {id});
    for (const SimpleFin::Holding &one : found.holdings) {
        // In a deposit sweep or a money market fund a share is always worth one dollar. A stock can be too for a day,
        // but that one has had a price from the market before.
        const bool dollars = one.value && std::abs(*one.value - one.shares) <= 0.01 && !listed.contains(one.symbol);
        db.run("INSERT INTO holdings (account_id, symbol, name, kind, shares, cost_per_share, price, as_of) VALUES (?,?,?,?,?,?,?,?)",
               {id, one.symbol, one.name, dollars ? u"cash"_s : holdingKind(one), one.shares, maybe(one.costPerShare),
                one.value ? QVariant(*one.value / one.shares) : QVariant(), found.balanceDate});
    }
}

/// The connection that holds what the user added.
qint64 manual(const Db &db)
{
    const auto known = db.row("SELECT id FROM connections WHERE kind = 'manual' LIMIT 1");
    return known ? known->value(u"id"_s).toInteger() : Accounts::addConnection(db, u"manual"_s);
}

QStringList recentRequests(const Db::Row &connection)
{
    QStringList found;
    for (const QJsonValue &one : readJson(connection[u"requests"].toString()).toArray())
        if (QDateTime::fromString(one.toString(), Qt::ISODateWithMs).secsTo(QDateTime::currentDateTimeUtc()) < 24 * HOUR)
            found << one.toString();
    return found;
}

QString packed(const QStringList &list)
{
    return compact(QJsonArray::fromStringList(list));
}

qint64 secondsSince(const QString &moment)
{
    return QDateTime::fromString(moment, Qt::ISODateWithMs).secsTo(QDateTime::currentDateTimeUtc());
}

} // namespace

QJsonObject Account::json() const
{
    return {{u"id"_s, id},           {u"institution"_s, institution}, {u"name"_s, name},   {u"kind"_s, kind},
            {u"currency"_s, currency}, {u"balance"_s, balance},       {u"available"_s, available}, {u"balance_date"_s, balanceDate},
            {u"owed"_s, owed},       {u"hidden"_s, hidden},           {u"by_hand"_s, byHand},
            {u"by_file"_s, byFile}};
}

namespace Accounts {

qint64 addConnection(const Db &db, const QString &kind)
{
    db.run("INSERT INTO connections (kind, created_at) VALUES (?, ?)", {kind, stampSeconds()});
    return db.lastId();
}

QDate today()
{
    return Waits::today.isValid() ? Waits::today : QDate::currentDate();
}

QString guessKind(const QString &name, double balance, bool hasHoldings)
{
    const QString text = name.toLower();
    const auto has = [&text](std::initializer_list<QStringView> words) {
        return std::ranges::any_of(words, [&text](QStringView word) { return text.contains(word); });
    };
    if (hasHoldings || text == u"ira"
        || has({u"brokerage", u"invest", u" ira", u"ira ", u"roth", u"401", u"403(b)", u"529", u"stock", u"hsa", u"retirement", u"crypto",
                u"individual -"}))
        return u"investment"_s;
    if (has({u"mortgage", u"loan", u"heloc", u"line of credit"}))
        return u"loan"_s;
    if (has({u"credit", u"visa", u"mastercard", u"amex", u"american express", u"platinum", u"rewards"}) || (has({u"card"}) && !has({u"debit"})))
        return u"credit"_s;
    if (has({u"saving", u"money market", u"certificate", u"cd ", u"reserve", u"vault"}))
        return u"savings"_s;
    if (has({u"checking", u"chequing", u"spend", u"debit", u"cash", u"current"}))
        return u"cash"_s;
    return balance < 0 ? u"credit"_s : u"cash"_s;
}

QJsonValue connection(const Db &db)
{
    const auto row = connectionRow(db);
    if (!row)
        return QJsonValue::Null;
    const auto count = db.row("SELECT count(*) AS n FROM accounts WHERE connection_id = ?", {row->value(u"id"_s).toInteger()});
    return QJsonObject{{u"kind"_s, row->value(u"kind"_s)},
                       {u"connected_at"_s, row->value(u"created_at"_s)},
                       {u"last_sync"_s, row->value(u"last_sync"_s)},
                       {u"last_error"_s, row->value(u"last_error"_s)},
                       {u"notices"_s, readJson(row->value(u"notices"_s).toString()).toArray()},
                       {u"accounts"_s, count->value(u"n"_s)}};
}

QList<Account> list(const Db &db, bool hidden)
{
    QList<Account> found;
    for (const Db::Row &row :
         db.rows((ACCOUNTS + (hidden ? "" : "WHERE a.hidden = 0 ") + "ORDER BY a.institution, a.name, a.id").constData()))
        found << Account{row[u"id"].toInteger(),          row[u"institution"].toString(), row[u"name"].toString(),
                         row[u"kind"].toString(),         row[u"currency"].toString(),    row[u"balance"].toDouble(),
                         row[u"available"],               row[u"balance_date"].toString(), row[u"owed"].toInt() != 0,
                         row[u"hidden"].toInt() != 0,     row[u"by_hand"].toInt() != 0,
                         row[u"by_file"].toInt() != 0};
    return found;
}

qint64 addFromFile(const Db &db, const Given &given, const QString &institution, const QString &currency, double balance, const QString &day)
{
    const QString name = given.text(u"name", 1, 80).trimmed(), kind = given.text(u"kind");
    if (name.isEmpty())
        Given::wrong(u"name"_s);
    if (!KINDS.contains(kind))
        Given::wrong(u"kind"_s);
    db.run("INSERT INTO accounts (connection_id, source_id, institution, name, kind, kind_chosen, currency, balance, balance_date) "
           "VALUES (?,?,?,?,?,1,?,0,?)",
           {manual(db), u"file-"_s + newId().left(16), institution.isEmpty() ? u"From a file"_s : institution, name, kind, currency, day});
    const qint64 id = db.lastId();
    keepBalance(db, id, balance, day);
    return id;
}

void addTransactions(const Db &db, qint64 account, const QString &kind, const QList<SimpleFin::Transaction> &found)
{
    QSet<QString> taken;
    for (const Db::Row &row : db.rows("SELECT source_id FROM transactions WHERE account_id = ?", {account}))
        taken << row[u"source_id"].toString();
    QList<SimpleFin::Transaction> named = found;
    for (SimpleFin::Transaction &one : named) {
        if (one.id.endsWith(u':') || taken.contains(one.id))
            one.id += u'#' + newId();
        taken << one.id;
    }
    saveTransactions(db, account, kind, named, rules(db));
}

void setHoldings(const Db &db, qint64 account, const SimpleFin::Account &found)
{
    saveHoldings(db, account, found);
}

void setBalance(const Db &db, qint64 account, double balance, const QString &day)
{
    keepBalance(db, account, balance, day);
}

void forgetSample(const Db &db)
{
    if (db.run("DELETE FROM connections WHERE kind = 'sample'"))
        db.run("DELETE FROM budgets");
}

qint64 add(const Db &db, const Given &given, const QString &currency)
{
    const QString name = given.text(u"name", 1, 80).trimmed(), kind = given.text(u"kind");
    if (name.isEmpty())
        Given::wrong(u"name"_s);
    if (!KINDS.contains(kind))
        Given::wrong(u"kind"_s);
    const double balance = numberIn(given, u"balance"_s);
    Together all(db);
    const qint64 connection = manual(db);
    db.run("INSERT INTO accounts (connection_id, source_id, institution, name, kind, kind_chosen, currency, balance, "
           "balance_date, owed) VALUES (?,?,?,?,?,1,?,0,?,?)",
           {connection, u"hand-"_s + newId().left(16), u"Added by you"_s, name, kind, currency, iso(today()), isDebt(kind)});
    const qint64 id = db.lastId();
    keepBalance(db, id, signedBalance(balance, isDebt(kind)));
    all.keep();
    return id;
}

void change(const Db &db, qint64 id, const Given &given)
{
    QMap<QString, QVariant> values;
    if (given.has(u"name"))
        values[u"name"_s] = given.text(u"name", 1, 80);
    if (given.has(u"kind")) {
        values[u"kind"_s] = given.text(u"kind");
        if (!KINDS.contains(given.text(u"kind")))
            Given::wrong(u"kind"_s);
        values[u"kind_chosen"_s] = 1;
    }
    if (given.has(u"hidden"))
        values[u"hidden"_s] = given.on(u"hidden");
    if (given.has(u"owed"))
        values[u"owed"_s] = given.on(u"owed");
    std::optional<double> typed, kept;
    if (given.has(u"balance"))
        typed = numberIn(given, u"balance"_s);

    const auto row = db.row((ACCOUNTS + "WHERE a.id = ?").constData(), {id});
    if (!row)
        throw Problem{404, u"No such account"_s};
    const double balance = row->value(u"balance"_s).toDouble();
    if (row->value(u"by_hand"_s).toInt()) {
        // Its sign follows from what it is, so there is no separate "money I owe" to set.
        const QString before = row->value(u"kind"_s).toString(), kind = values.value(u"kind"_s, before).toString();
        kept = signedBalance(typed.value_or(isDebt(before) ? std::abs(balance) : balance), isDebt(kind));
        values[u"owed"_s] = isDebt(kind);
    } else {
        if (typed && !row->value(u"by_file"_s).toInt())
            throw Problem{422, u"That balance comes from your bank."_s};
        // Turning it off gives back the plain number until the next sync brings the bank's own.
        if (values.contains(u"owed"_s))
            values[u"balance"_s] = values[u"owed"_s].toBool() ? -std::abs(balance) : std::abs(balance);
        if (typed)
            kept = signedBalance(*typed, values.value(u"owed"_s, row->value(u"owed"_s).toInt() != 0).toBool());
    }
    QStringList columns;
    for (const QString &name : values.keys())
        columns << name + u" = ?"_s;
    Together all(db);
    if (!values.isEmpty())
        db.run(u"UPDATE accounts SET %1 WHERE id = ?"_s.arg(columns.join(u", ")).toUtf8().constData(), values.values() + QVariantList{id});
    if (values.contains(u"balance"_s))
        db.run("UPDATE balances SET balance = CASE WHEN ? THEN -abs(balance) ELSE abs(balance) END WHERE account_id = ?",
               {values[u"owed"_s], id});
    if (kept && *kept != balance)
        keepBalance(db, id, *kept);
    all.keep();
}

bool remove(const Db &db, qint64 id)
{
    const auto row = db.row((ACCOUNTS + "WHERE a.id = ?").constData(), {id});
    if (!row || (!row->value(u"by_hand"_s).toInt() && !row->value(u"by_file"_s).toInt()))
        return false;
    Together all(db);
    db.run("DELETE FROM accounts WHERE id = ?", {id});
    forgetEmptyManual(db);
    all.keep();
    return true;
}

void forgetEmptyManual(const Db &db)
{
    db.run("DELETE FROM connections WHERE kind = 'manual' AND NOT EXISTS "
           "(SELECT 1 FROM accounts a WHERE a.connection_id = connections.id)");
}

std::optional<int> setCategory(const Db &db, qint64 transaction, const QString &category, bool every)
{
    const auto row = db.row("SELECT merchant FROM transactions WHERE id = ?", {transaction});
    if (!row)
        return std::nullopt;
    if (!every)
        return db.run("UPDATE transactions SET category = ?, category_chosen = 1 WHERE id = ?", {category, transaction});
    const QString merchant = row->value(u"merchant"_s).toString();
    Together all(db);
    db.run("INSERT INTO category_rules (merchant, category) VALUES (?, ?) ON CONFLICT DO UPDATE SET category = excluded.category",
           {merchant, category});
    const int changed = db.run("UPDATE transactions SET category = ?, category_chosen = 1 WHERE merchant = ?", {category, merchant});
    all.keep();
    return changed;
}

void save(const Db &db, qint64 connection, const QList<SimpleFin::Account> &all, const QDate &day)
{
    const QHash<QString, QString> chosen = rules(db);
    Together together(db);
    for (const SimpleFin::Account &found : all) {
        QString kind = guessKind(found.name, found.balance, !found.holdings.isEmpty());
        double balance = found.balance;
        qint64 id = 0;
        if (const auto known = db.row("SELECT * FROM accounts WHERE connection_id = ? AND source_id = ?", {connection, found.id})) {
            id = known->value(u"id"_s).toInteger();
            if (known->value(u"kind_chosen"_s).toInt() || found.holdings.isEmpty())
                kind = known->value(u"kind"_s).toString();
            balance = signedBalance(found.balance, known->value(u"owed"_s).toInt() != 0);
            db.run("UPDATE accounts SET institution = ?, currency = ?, balance = ?, available = ?, balance_date = ?, kind = ? "
                   "WHERE id = ?",
                   {found.institution, found.currency, balance, maybe(found.available), found.balanceDate, kind, id});
        } else {
            db.run("INSERT INTO accounts (connection_id, source_id, institution, name, kind, currency, balance, available, "
                   "balance_date) VALUES (?,?,?,?,?,?,?,?,?)",
                   {connection, found.id, found.institution, found.name, kind, found.currency, balance, maybe(found.available),
                    found.balanceDate});
            id = db.lastId();
        }
        db.run("INSERT INTO balances (account_id, date, balance) VALUES (?, ?, ?) ON CONFLICT DO UPDATE SET balance = excluded.balance",
               {id, iso(day), balance});
        // A pending item often comes back under a new id once it posts, so all of them are replaced.
        db.run("DELETE FROM transactions WHERE account_id = ? AND pending = 1", {id});
        takeOver(db, id, found.transactions);
        saveTransactions(db, id, kind, found.transactions, chosen);
        saveHoldings(db, id, found);
    }
    rememberHoldings(db, day);
    together.keep();
}

/// Performance can only be worked out from these records, as a bank says what is held now and never what was held before.
void rememberHoldings(const Db &db, const QDate &day)
{
    std::map<std::tuple<qint64, QString, QString>, double> held;
    std::map<qint64, double> rest; // what a balance has beyond its holdings, which is cash
    for (const Db::Row &row : db.rows("SELECT h.account_id, h.symbol, h.name, h.kind, a.balance, "
                                      "h.shares * coalesce(h.price, h.cost_per_share, 0) AS value "
                                      "FROM holdings h JOIN accounts a ON a.id = h.account_id WHERE a.kind = 'investment'")) {
        const qint64 account = row[u"account_id"].toInteger();
        const QString symbol = row[u"symbol"].toString(), kind = row[u"kind"].toString();
        const double value = row[u"value"].toDouble();
        const bool cash = kind == u"cash" || SimpleFin::isCash(symbol, row[u"name"].toString());
        held[{account, cash ? u""_s : symbol, cash ? u"cash"_s : kind}] += value;
        rest.try_emplace(account, row[u"balance"].toDouble()).first->second -= value;
    }
    for (const auto &[account, amount] : rest)
        if (amount > 0)
            held[{account, u""_s, u"cash"_s}] += amount;
    db.run("DELETE FROM held WHERE date = ?", {iso(day)});
    for (const auto &[key, value] : held)
        db.run("INSERT INTO held VALUES (?, ?, ?, ?, ?)", {iso(day), std::get<0>(key), std::get<1>(key), std::get<2>(key), value});
}

/// Money moved between the user's own accounts is not spending or income. Two entries of opposite amounts, in different
/// accounts, within four days are a transfer when at least one of them reads like one or a card or loan is on one side.
void markTransfers(const Db &db)
{
    Together all(db); // nothing may change between reading and writing
    struct Entry {
        qint64 id, account;
        QDate date;
        double amount;
        QString category, kind;
    };
    QList<Entry> entries;
    for (const Db::Row &row : db.rows("SELECT t.id, t.account_id, t.date, t.amount, t.category, a.kind FROM transactions t "
                                      "JOIN accounts a ON a.id = t.account_id WHERE t.category_chosen = 0 ORDER BY t.date, t.id"))
        entries << Entry{row[u"id"].toInteger(),       row[u"account_id"].toInteger(), QDate::fromString(row[u"date"].toString(), Qt::ISODate),
                         row[u"amount"].toDouble(),    row[u"category"].toString(),    row[u"kind"].toString()};
    const auto cents = [](double amount) { return std::llround(std::abs(amount) * 100); };
    QHash<qint64, QList<const Entry *>> incoming;
    for (const Entry &entry : std::as_const(entries))
        if (entry.amount > 0)
            incoming[cents(entry.amount)] << &entry;
    QSet<qint64> used;
    QList<qint64> changed;
    for (const Entry &entry : std::as_const(entries)) {
        if (entry.amount >= 0)
            continue;
        const Entry *best = nullptr;
        qint64 closest = 5;
        for (const Entry *other : incoming.value(cents(entry.amount))) {
            if (used.contains(other->id) || other->account == entry.account)
                continue;
            const qint64 gap = std::abs(entry.date.daysTo(other->date));
            const bool readsLikeOne = entry.category == Categories::TRANSFER || other->category == Categories::TRANSFER;
            const bool paysDebt = isDebt(other->kind) && (entry.kind == u"cash" || entry.kind == u"savings");
            const bool invests = other->kind == u"investment" && entry.category == u"Investments";
            if (gap < closest && (readsLikeOne || paysDebt || invests)) {
                closest = gap;
                best = other;
            }
        }
        if (best) {
            used << best->id;
            changed << entry.id << best->id;
        }
    }
    for (const qint64 id : std::as_const(changed))
        db.run("UPDATE transactions SET category = 'Transfers' WHERE id = ? AND category != 'Transfers'", {id});
    all.keep();
}

void sortAgain(const Db &db)
{
    Together all(db);
    const QHash<QString, QString> chosen = rules(db);
    const QList<Db::Row> rows = db.rows("SELECT t.id, t.description, t.amount, t.merchant, t.category, t.category_chosen, a.kind "
                                        "FROM transactions t JOIN accounts a ON a.id = t.account_id");
    if (rows.isEmpty())
        return;
    QList<QVariantList> changed;
    for (const Db::Row &row : rows) {
        const QString text = row[u"description"].toString(), merchant = Categories::merchantOf(text), before = row[u"category"].toString();
        QString category = before;
        bool filed = row[u"category_chosen"].toInt() != 0;
        if (!filed) {
            filed = chosen.contains(merchant);
            category = filed ? chosen[merchant] : Categories::guess(text, row[u"amount"].toDouble(), row[u"kind"].toString());
        }
        if (merchant != row[u"merchant"].toString() || category != before)
            changed << QVariantList{merchant, category, filed, row[u"id"].toInteger()};
    }
    for (const QVariantList &values : std::as_const(changed))
        db.run("UPDATE transactions SET merchant = ?, category = ?, category_chosen = ? WHERE id = ?", values);
    all.keep();
    markTransfers(db);
}

void connectBank(const QString &token)
{
    if (const auto row = connectionRow(Db::open()); row && row->value(u"kind"_s) == u"simplefin"_s)
        throw Problem{400, u"A bank connection is already set up. Disconnect first."_s};
    try {
        Secrets::put(ACCESS, SimpleFin::claim(token));
    } catch (const Trouble &trouble) {
        throw Problem{400, trouble.said};
    }
    const Db db = Db::open();
    Together all(db);
    forgetSample(db);
    addConnection(db, u"simplefin"_s);
    all.keep();
}

void disconnect()
{
    Secrets::remove(ACCESS);
    const Db db = Db::open();
    Together all(db);
    if (const auto row = connectionRow(db); row && row->value(u"kind"_s) == u"sample"_s)
        db.run("DELETE FROM budgets");
    db.run("DELETE FROM connections WHERE kind IN ('simplefin', 'sample')");
    all.keep();
}

QJsonValue sync(bool first, const Stop &stop)
{
    static QMutex syncing;
    const std::unique_lock lock(syncing, std::try_to_lock);
    if (!lock)
        throw Trouble(u"A sync is already running."_s);
    const Db db = Db::open();
    const auto row = connectionRow(db);
    if (!row || row->value(u"kind"_s) != u"simplefin"_s)
        throw Trouble(u"No bank is connected."_s);
    const QString access = Secrets::get(ACCESS);
    if (access.isEmpty())
        throw Trouble(u"The connection's access key is missing. Disconnect, then connect with a new token."_s);
    const qint64 id = row->value(u"id"_s).toInteger();
    const QString moment = stamp();
    QStringList made = recentRequests(*row);
    if (!made.isEmpty() && !first)
        if (const qint64 wait = qint64(Waits::sync) - secondsSince(made.last()); wait > 0)
            throw Trouble(u"Just synced. You can sync again in %1 min."_s.arg(wait / 60 + 1));
    if (made.size() >= SimpleFin::DAILY_REQUESTS)
        throw Trouble(u"That's as often as SimpleFIN allows in a day. Try again tomorrow."_s);
    QDate since;
    if (const QString last = row->value(u"last_sync"_s).toString(); !last.isEmpty())
        since = QDateTime::fromString(last, Qt::ISODateWithMs).toUTC().date().addDays(-SimpleFin::OVERLAP);
    std::pair<SimpleFin::Answer, int> got;
    try {
        got = SimpleFin::fetch(access, since, today(), stop);
    } catch (const Trouble &trouble) {
        made << moment;
        db.run("UPDATE connections SET last_error = ?, requests = ? WHERE id = ?", {trouble.said, packed(made), id});
        throw;
    }
    save(db, id, got.first.accounts, today());
    markTransfers(db);
    made += QStringList(got.second, moment);
    db.run("UPDATE connections SET last_sync = ?, last_error = NULL, notices = ?, requests = ? WHERE id = ?",
           {stampSeconds(), packed(got.first.notices), packed(made), id});
    return connection(db);
}

bool due(const Db &db)
{
    const auto row = connectionRow(db);
    if (!row || row->value(u"kind"_s) != u"simplefin"_s)
        return false;
    const QJsonArray made = readJson(row->value(u"requests"_s).toString()).toArray();
    if (row->value(u"last_error"_s).isString() && !made.isEmpty() && secondsSince(made.last().toString()) < 3 * HOUR)
        return false;
    const QString last = row->value(u"last_sync"_s).toString();
    return last.isEmpty() || secondsSince(last) >= FRESH;
}

} // namespace Accounts
