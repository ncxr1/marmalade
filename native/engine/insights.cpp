// SPDX-License-Identifier: AGPL-3.0-or-later
#include "insights.h"

#include <QHash>
#include <QLocale>
#include <QMap>
#include <QRegularExpression>
#include <QSet>
#include <algorithm>
#include <cmath>
#include <numeric>

#include "categories.h"
#include "place.h"
#include "settings.h"
#include "worth.h"

using namespace Qt::StringLiterals;

namespace Insights {
namespace {

// Transactions that count: everyday accounts, not hidden, in the main currency. What happens inside an investment
// account is neither spending nor income.
const QByteArray COUNTED = "FROM transactions t JOIN accounts a ON a.id = t.account_id "
                           "WHERE a.hidden = 0 AND a.kind != 'investment' AND a.currency = ? ";

QString iso(const QDate &day)
{
    return day.toString(Qt::ISODate);
}

QDate dayOf(const QJsonValue &value)
{
    return QDate::fromString(value.toString(), Qt::ISODate);
}

QJsonValue maybe(const QDate &day)
{
    return day.isValid() ? QJsonValue(iso(day)) : QJsonValue(QJsonValue::Null);
}

QString currencyOf(const Db &db)
{
    return mainCurrency(Accounts::list(db, false));
}

QJsonObject point(const QString &day, double value)
{
    return {{u"date"_s, day}, {u"value"_s, value}};
}

double spentBetween(const Db &db, const QDate &first, const QDate &last)
{
    const QByteArray sql = "SELECT coalesce(sum(-t.amount), 0) AS total " + COUNTED + "AND t.category NOT IN (" + Categories::NOT_SPENDING_SQL
        + ") AND t.date BETWEEN ? AND ?";
    return cents(db.row(sql.constData(), {currencyOf(db), iso(first), iso(last)})->value(u"total"_s).toDouble());
}

struct Cadence {
    QString name;
    int days, slack;
    double timesAMonth;
};

const QList<Cadence> &cadences()
{
    static const QList<Cadence> all{{u"weekly"_s, 7, 2, 52.0 / 12},
                                    {u"every two weeks"_s, 14, 3, 26.0 / 12},
                                    {u"monthly"_s, 30, 5, 1},
                                    {u"quarterly"_s, 91, 10, 1.0 / 3},
                                    {u"yearly"_s, 365, 15, 1.0 / 12}};
    return all;
}

const Cadence *cadenceOf(const QString &name)
{
    const auto found = std::ranges::find(cadences(), name, &Cadence::name);
    return found == cadences().end() ? nullptr : &*found;
}

constexpr int ONCE_DAYS = 400; // how long one payment stays on the list, so a yearly one is still there
constexpr int VARIES_DAYS = 100; // and how long after the last of several irregular ones

/// A day, moved on by that many of the cadence.
QDate stepped(const QDate &day, const QString &cadence, int times = 1)
{
    static const QHash<QString, int> months{{u"monthly"_s, 1}, {u"quarterly"_s, 3}, {u"yearly"_s, 12}};
    if (!months.contains(cadence))
        return day.addDays((cadence == u"weekly" ? 7 : 14) * times);
    const QDate first = monthStart(day, -months[cadence] * times);
    return QDate(first.year(), first.month(), qMin(day.day(), first.daysInMonth()));
}

/// The first time from a day on that something comes round.
QDate coming(const QDate &due, const QString &cadence, const QDate &day)
{
    int times = 0;
    while (stepped(due, cadence, times) < day)
        ++times;
    return stepped(due, cadence, times);
}

double median(QList<double> values)
{
    std::ranges::sort(values);
    const qsizetype half = values.size() / 2;
    return values.size() % 2 ? values[half] : (values[half - 1] + values[half]) / 2;
}

struct Payment {
    QDate date;
    double amount;
    QString category;
};
using Payments = QList<Payment>;

/// The cadence the payments follow, if they follow one.
QString patternOf(const Payments &items)
{
    QList<double> gaps;
    for (qsizetype at = 1; at < items.size(); ++at)
        gaps << double(items[at - 1].date.daysTo(items[at].date));
    if (gaps.isEmpty())
        return {};
    const double typical = median(gaps);
    for (const Cadence &one : cadences())
        if (std::abs(typical - one.days) <= one.slack) {
            const auto near = std::ranges::count_if(gaps, [&one](double gap) { return std::abs(gap - one.days) <= one.slack; });
            return double(near) >= 0.75 * double(gaps.size()) ? one.name : QString();
        }
    return {};
}

/// Whether enough payments of about the same amount make this a bill on their own.
bool alike(const Payments &items)
{
    if (items.size() < 3)
        return false;
    QList<double> amounts;
    for (const Payment &one : items)
        amounts << one.amount;
    const double usual = median(amounts), spread = items.last().category == u"Insurance" ? 0.35 : 0.2;
    const auto near = std::ranges::count_if(amounts, [&](double amount) { return std::abs(amount - usual) <= spread * usual; });
    return double(near) >= 0.8 * double(amounts.size());
}

/// One merchant's payments as a bill, or nothing if they aren't one.
std::optional<Recurring> bill(const QString &merchant, Payments items, const std::optional<Db::Row> &rule, const QDate &day)
{
    if (!rule) { // moving money and taking cash out are only bills when the user says so
        items.removeIf([](const Payment &one) { return one.category == Categories::TRANSFER || one.category == u"Cash"; });
        if (items.isEmpty())
            return std::nullopt;
    }
    // What is paid in these is a bill, even before it has come round often enough to show a pattern. All of it is
    // listed, however old or irregular.
    Payments billed = items;
    billed.removeIf([](const Payment &one) { return one.category != u"Utilities" && one.category != u"Subscriptions"; });
    if (!billed.isEmpty() && !rule)
        items = billed; // other things bought from the same name are no part of the bill
    const QString pattern = patternOf(items);
    if (!rule && billed.isEmpty() && (pattern.isEmpty() || !alike(items)))
        return std::nullopt;

    Recurring found;
    found.merchant = merchant;
    found.category = items.isEmpty() ? QString() : items.last().category;
    for (const QString &field : {u"cadence"_s, u"amount"_s, u"due"_s})
        found.choice[field] = rule ? rule->value(field) : QJsonValue(QJsonValue::Null);
    const double typed = found.choice[u"amount"].toDouble();
    const QDate due = dayOf(found.choice[u"due"]);
    found.cadence = found.choice[u"cadence"].toString();
    if (found.cadence.isEmpty())
        found.cadence = !pattern.isEmpty() ? pattern : items.size() == 1 ? u"once"_s : u"varies"_s;
    const Cadence *known = cadenceOf(found.cadence);
    if (!items.isEmpty())
        found.last = items.last().date;
    if (!rule && found.last.isValid()) { // it looks stopped
        const double allowed = known ? known->days * 1.5 + known->slack : found.cadence == u"once" ? ONCE_DAYS : VARIES_DAYS;
        found.quiet = double(found.last.daysTo(day)) > allowed;
        if (found.quiet && billed.isEmpty())
            return std::nullopt;
    }
    const double amount = typed != 0 ? typed : items.isEmpty() ? 0 : items.last().amount;
    // What a month costs comes from the amount shown, so the list and its total always agree. With no set rhythm that
    // amount counts once a month. A single payment the user hasn't put an amount on counts for nothing yet.
    const double times = known ? known->timesAMonth : found.cadence == u"varies" || typed != 0 ? 1 : 0;
    found.amount = cents(amount);
    found.monthly = found.quiet ? 0 : cents(amount * times);
    if (known && !found.quiet) {
        if (due.isValid())
            found.next = coming(due, known->name, day);
        else if (found.last.isValid())
            found.next = qMax(stepped(found.last, known->name), day);
    } else if (due.isValid() && due >= day) {
        found.next = due;
    }
    if (const qsizetype count = items.size(); count >= 3 && !found.quiet && found.choice[u"amount"].isNull()) {
        double low = items[count - 2].amount, high = low; // the three before the last
        for (qsizetype at = qMax(qsizetype(0), count - 4); at < count - 1; ++at) {
            low = qMin(low, items[at].amount);
            high = qMax(high, items[at].amount);
        }
        if (high - low < 0.01 && items.last().amount > items[count - 2].amount * 1.02)
            found.was = cents(items[count - 2].amount);
    }
    return found;
}

/// Everything paid out, by who it went to, oldest first.
QMap<QString, Payments> payments(const Db &db)
{
    QMap<QString, Payments> found;
    for (const Db::Row &row : db.rows(("SELECT t.merchant, t.date, -t.amount AS amount, t.category " + COUNTED
                                       + "AND t.amount < 0 ORDER BY t.date, t.id")
                                          .constData(),
                                      {currencyOf(db)}))
        found[row[u"merchant"].toString()] << Payment{dayOf(row[u"date"]), row[u"amount"].toDouble(), row[u"category"].toString()};
    return found;
}

} // namespace

double cents(double value)
{
    return QString::number(value, 'f', 2).toDouble() + 0.0; // + 0.0 turns -0.0 into 0.0
}

QString commas(double value, int decimals)
{
    static const QLocale english(QLocale::English, QLocale::UnitedStates);
    return english.toString(value, 'f', decimals);
}

QString money(double value, const QString &currency)
{
    static const QHash<QString, QString> symbols{{u"USD"_s, u"$"_s}, {u"CAD"_s, u"$"_s}, {u"AUD"_s, u"$"_s}, {u"EUR"_s, u"€"_s}, {u"GBP"_s, u"£"_s}};
    const QString sign = value < 0 ? u"-"_s : QString(), number = commas(std::abs(value), 2);
    return symbols.contains(currency) ? sign + symbols[currency] + number : sign + number + u' ' + currency;
}

QDate monthStart(const QDate &day, int back)
{
    return QDate(day.year(), day.month(), 1).addMonths(-back);
}

QDate monthEnd(const QDate &day)
{
    return QDate(day.year(), day.month(), day.daysInMonth());
}

QString mainCurrency(const QList<Account> &accounts)
{
    QList<std::pair<QString, int>> counts; // in the order they come up
    for (const Account &account : accounts) {
        const auto known = std::ranges::find(counts, account.currency, &std::pair<QString, int>::first);
        if (known == counts.end())
            counts << std::pair{account.currency, 1};
        else
            ++known->second;
    }
    std::pair<QString, int> most{u"USD"_s, 0};
    for (const auto &one : std::as_const(counts))
        if (one.second > most.second || (one.second == most.second && one.first == u"USD"))
            most = one;
    return most.first;
}

QJsonObject Totals::json() const
{
    return {{u"net_worth"_s, netWorth}, {u"cash"_s, cash},         {u"invested"_s, invested},
            {u"owed"_s, owed},          {u"currency"_s, currency}, {u"other_currencies"_s, QJsonArray::fromStringList(others)}};
}

Totals totals(const Db &db, bool live)
{
    const QList<Account> accounts = Worth::accounts(db, live, false);
    Totals found;
    found.currency = mainCurrency(accounts);
    for (const Account &account : accounts) {
        if (account.currency != found.currency) {
            if (!found.others.contains(account.currency))
                found.others << account.currency;
            continue;
        }
        found.netWorth += account.balance;
        if (account.kind == u"cash" || account.kind == u"savings")
            found.cash += account.balance;
        else if (account.kind == u"investment")
            found.invested += account.balance;
        else if (account.kind == u"credit" || account.kind == u"loan")
            found.owed -= account.balance;
    }
    found.others.sort();
    for (double *amount : {&found.netWorth, &found.cash, &found.invested, &found.owed})
        *amount = cents(*amount);
    return found;
}

double Month::spent(const QString &category) const
{
    const auto found = std::ranges::find(categories, category, &std::pair<QString, double>::first);
    return found == categories.end() ? 0 : found->second;
}

QJsonObject Month::json() const
{
    QJsonArray list;
    for (const auto &[category, amount] : categories)
        list << QJsonObject{{u"category"_s, category}, {u"amount"_s, amount}};
    return {{u"month"_s, month}, {u"income"_s, income}, {u"spending"_s, spending}, {u"categories"_s, list}, {u"partial"_s, partial}};
}

QDate oldestDay(const Db &db)
{
    return dayOf(db.row("SELECT min(date) AS day FROM transactions")->value(u"day"_s));
}

QList<Month> months(const Db &db, int count, const QDate &day)
{
    const QDate oldest = oldestDay(db);
    if (!oldest.isValid())
        return {};
    const QDate first = qMax(monthStart(day, count - 1), monthStart(oldest));
    QHash<QString, QList<std::pair<QString, double>>> found;
    for (const Db::Row &row : db.rows(("SELECT substr(t.date, 1, 7) AS month, t.category, sum(t.amount) AS total " + COUNTED
                                       + "AND t.date >= ? GROUP BY 1, 2")
                                          .constData(),
                                      {currencyOf(db), iso(first)}))
        found[row[u"month"].toString()] << std::pair{row[u"category"].toString(), row[u"total"].toDouble()};
    QList<Month> all;
    for (QDate current = first; current <= day; current = current.addMonths(1)) {
        Month month;
        month.month = current.toString(u"yyyy-MM"_s);
        for (const auto &[category, total] : found.value(month.month)) {
            if (category == Categories::INCOME)
                month.income = cents(total);
            if (Categories::NOT_SPENDING.contains(category) || std::abs(total) < 0.005)
                continue;
            month.categories << std::pair{category, cents(-total)};
            month.spending += cents(-total);
        }
        month.spending = cents(month.spending);
        std::ranges::stable_sort(month.categories, std::greater(), &std::pair<QString, double>::second);
        month.partial = monthEnd(current) > day || oldest > current.addDays(3);
        all << month;
    }
    return all;
}

QJsonObject Pace::json() const
{
    return {{u"this_month"_s, thisMonth}, {u"last_month_same_day"_s, lastMonthSameDay}, {u"last_month"_s, lastMonth}, {u"comparable"_s, comparable}};
}

Pace pace(const Db &db, const QDate &day)
{
    const QDate now = monthStart(day), before = monthStart(day, 1), oldest = oldestDay(db);
    return {spentBetween(db, now, day), spentBetween(db, before, qMin(before.addDays(day.day() - 1), monthEnd(before))),
            spentBetween(db, before, monthEnd(before)), oldest.isValid() && oldest <= before.addDays(3)};
}

QJsonArray cashHistory(const Db &db, const QDate &day)
{
    const QList<Account> accounts = Accounts::list(db, false);
    const QString currency = mainCurrency(accounts);
    QHash<QString, QString> starts;
    for (const Db::Row &row : db.rows("SELECT a.institution, min(t.date) AS first FROM transactions t "
                                      "JOIN accounts a ON a.id = t.account_id GROUP BY a.institution"))
        starts[row[u"institution"].toString()] = row[u"first"].toString();
    double value = 0;
    QString start;
    QVariantList ids;
    for (const Account &account : accounts) {
        if (account.currency != currency || (account.kind != u"cash" && account.kind != u"savings"))
            continue;
        ids << account.id;
        value += account.balance;
        start = qMax(start, starts.value(account.institution));
    }
    if (start.isEmpty())
        return {};
    QHash<QString, double> moves;
    const QByteArray marks = QByteArray("?,").repeated(ids.size()).chopped(1);
    for (const Db::Row &row :
         db.rows(("SELECT date, sum(amount) AS total FROM transactions WHERE pending = 0 AND account_id IN (" + marks + ") GROUP BY date").constData(), ids))
        moves[row[u"date"].toString()] = row[u"total"].toDouble();
    const QDate first = qMax(QDate::fromString(start, Qt::ISODate), day.addDays(-366));
    QList<QJsonObject> points;
    for (QDate current = day; current >= first; current = current.addDays(-1)) {
        points << point(iso(current), cents(value));
        value -= moves.value(iso(current));
    }
    QJsonArray all;
    for (auto one = points.crbegin(); one != points.crend(); ++one)
        all << *one;
    return all;
}

QJsonArray netWorthHistory(const Db &db, bool live)
{
    const QList<Account> accounts = Accounts::list(db, false);
    const QString currency = mainCurrency(accounts);
    QVariantList ids;
    for (const Account &account : accounts)
        if (account.currency == currency)
            ids << account.id;
    if (ids.isEmpty())
        return {};
    const QByteArray marks = QByteArray("?,").repeated(ids.size()).chopped(1);
    QMap<qint64, double> latest;
    QMap<QString, double> byDay;
    for (const Db::Row &row :
         db.rows(("SELECT account_id, date, balance FROM balances WHERE account_id IN (" + marks + ") ORDER BY date").constData(), ids)) {
        latest[row[u"account_id"].toInteger()] = row[u"balance"].toDouble();
        if (latest.size() == ids.size()) {
            const QList<double> values = latest.values();
            byDay[row[u"date"].toString()] = cents(std::accumulate(values.begin(), values.end(), 0.0));
        }
    }
    if (!byDay.isEmpty())
        byDay[iso(Accounts::today())] = totals(db, live).netWorth;
    QJsonArray all;
    for (auto one = byDay.begin(); one != byDay.end(); ++one)
        all << point(one.key(), one.value());
    return all;
}

QJsonObject Recurring::json() const
{
    return {{u"merchant"_s, merchant}, {u"category"_s, category},   {u"cadence"_s, cadence},
            {u"amount"_s, amount},     {u"monthly"_s, monthly},     {u"last"_s, maybe(last)},
            {u"next"_s, maybe(next)},  {u"was"_s, was ? QJsonValue(*was) : QJsonValue(QJsonValue::Null)},
            {u"choice"_s, choice},     {u"quiet"_s, quiet}};
}

QList<Recurring> recurring(const Db &db, const QDate &day)
{
    QMap<QString, Payments> paid = payments(db);
    QHash<QString, Db::Row> rules;
    for (const Db::Row &row : db.rows("SELECT * FROM bills")) {
        const QString merchant = row[u"merchant"].toString();
        if (row[u"wanted"].toInt()) {
            rules[merchant] = row;
            paid[merchant]; // listed even when nothing was paid
        } else {
            paid.remove(merchant);
        }
    }
    QList<Recurring> found;
    for (auto one = paid.cbegin(); one != paid.cend(); ++one)
        if (const auto listed = bill(one.key(), one.value(), rules.contains(one.key()) ? std::optional(rules[one.key()]) : std::nullopt, day))
            found << *listed;
    std::ranges::stable_sort(found, [](const Recurring &a, const Recurring &b) {
        return std::tie(b.monthly, b.amount, a.merchant) < std::tie(a.monthly, a.amount, b.merchant);
    });
    return found;
}

void setBill(const Db &db, const Given &given)
{
    const QString name = given.text(u"merchant", 1, 60).simplified();
    if (name.isEmpty())
        Given::wrong(u"merchant"_s);
    const bool wanted = given.on(u"wanted", true);
    QVariant cadence, amount, due;
    if (given.has(u"cadence")) {
        cadence = given.text(u"cadence");
        if (!cadenceOf(given.text(u"cadence")))
            Given::wrong(u"cadence"_s);
    }
    if (given.has(u"amount")) {
        amount = given.all()[u"amount"].toDouble();
        if (amount.toDouble() <= 0 || amount.toDouble() > 1e9)
            Given::wrong(u"amount"_s);
    }
    if (given.has(u"due")) {
        due = given.text(u"due");
        if (!QDate::fromString(due.toString(), Qt::ISODate).isValid())
            Given::wrong(u"due"_s);
    }
    const auto paid = db.row("SELECT merchant FROM transactions WHERE merchant = ? COLLATE NOCASE LIMIT 1", {name});
    const auto saved = db.row("SELECT merchant FROM bills WHERE merchant = ? COLLATE NOCASE", {name});
    const QString merchant = paid ? paid->value(u"merchant"_s).toString() : saved ? saved->value(u"merchant"_s).toString() : name;
    if (wanted && !paid && (amount.isNull() || cadence.isNull()))
        throw Problem{422, u"Say how much it is and how often."_s};
    if (!wanted && !paid) {
        db.run("DELETE FROM bills WHERE merchant = ?", {merchant});
        return;
    }
    if (!wanted)
        cadence = amount = due = QVariant();
    db.run("INSERT INTO bills (merchant, wanted, cadence, amount, due) VALUES (?,?,?,?,?) "
           "ON CONFLICT DO UPDATE SET wanted = excluded.wanted, cadence = excluded.cadence, amount = excluded.amount, due = excluded.due",
           {merchant, wanted, cadence, amount, due});
}

QJsonArray payees(const Db &db)
{
    QSet<QString> listed;
    for (const Recurring &one : recurring(db))
        listed << one.merchant;
    const QMap<QString, Payments> paid = payments(db);
    QStringList names = paid.keys();
    std::ranges::stable_sort(names, {}, [](const QString &name) { return name.toLower(); });
    QJsonArray all;
    for (const QString &name : std::as_const(names))
        if (!listed.contains(name))
            all << QJsonObject{{u"merchant"_s, name}, {u"amount"_s, cents(paid[name].last().amount)}, {u"last"_s, iso(paid[name].last().date)}};
    return all;
}

QJsonObject Budget::json() const
{
    return {{u"category"_s, category}, {u"monthly"_s, monthly}, {u"spent"_s, spent}, {u"left"_s, left}};
}

QList<Budget> budgets(const Db &db, const QDate &day)
{
    const QList<Month> now = months(db, 1, day);
    QList<Budget> all;
    for (const Db::Row &row : db.rows("SELECT * FROM budgets ORDER BY category")) {
        Budget one{row[u"category"].toString(), row[u"monthly"].toDouble()};
        one.spent = now.isEmpty() ? 0 : now.last().spent(one.category);
        one.left = cents(one.monthly - one.spent);
        all << one;
    }
    return all;
}

void setBudget(const Db &db, const Given &given)
{
    const QString category = given.text(u"category");
    if (!Categories::all().contains(category))
        throw Problem{422, u"No such category"_s};
    const double monthly = given.all()[u"monthly"].toDouble();
    if (monthly < 0 || monthly > 1e9 || (given.has(u"monthly") && !given.all()[u"monthly"].isDouble()))
        Given::wrong(u"monthly"_s);
    if (monthly == 0)
        db.run("DELETE FROM budgets WHERE category = ?", {category});
    else
        db.run("INSERT INTO budgets VALUES (?, ?) ON CONFLICT DO UPDATE SET monthly = excluded.monthly", {category, cents(monthly)});
}

QJsonArray notices(const Db &db, const QDate &day)
{
    const QString currency = currencyOf(db);
    QJsonArray found;
    const auto add = [&found](const QString &kind, const QString &text, const QJsonValue &merchant = QJsonValue::Null) {
        found << QJsonObject{{u"kind"_s, kind}, {u"text"_s, text}, {u"merchant"_s, merchant}};
    };
    for (const Budget &one : budgets(db, day))
        if (one.left < 0)
            add(u"budget"_s, u"%1 is %2 over its %3 budget this month."_s.arg(one.category, money(-one.left, currency), money(one.monthly, currency)));
    for (const Recurring &one : recurring(db, day))
        if (one.was && one.last.isValid() && one.last.daysTo(day) <= 35)
            add(u"price"_s, u"%1 went up from %2 to %3."_s.arg(one.merchant, money(*one.was, currency), money(one.amount, currency)), one.merchant);
    for (const Db::Row &row : db.rows(("SELECT t.merchant, t.date, -t.amount AS amount, count(*) AS times " + COUNTED
                                       + "AND t.amount <= -10 AND t.pending = 0 AND t.date >= ? "
                                         "AND t.category NOT IN ('Transfers', 'Cash', 'Transport') "
                                         "GROUP BY t.account_id, t.merchant, t.date, t.amount HAVING count(*) = 2 "
                                         "ORDER BY t.date DESC LIMIT 3")
                                          .constData(),
                                      {currency, iso(day.addDays(-30))})) {
        const QDate when = dayOf(row[u"date"]);
        const QString merchant = row[u"merchant"].toString();
        add(u"duplicate"_s,
            u"%1 charged %2 twice on %3 %4."_s.arg(merchant, money(row[u"amount"].toDouble(), currency), QLocale::c().monthName(when.month())).arg(when.day()),
            merchant);
    }
    return found;
}

QJsonObject transactions(const Db &db, const QUrlQuery &query)
{
    const auto asked = [&query](const QString &name) { return query.queryItemValue(name, QUrl::FullyDecoded).replace(u'+', u' '); };
    const auto number = [&asked](const QString &name, int otherwise) {
        bool good = false;
        const int value = asked(name).toInt(&good);
        return good ? value : otherwise;
    };
    QStringList where{u"a.hidden = 0"_s};
    QVariantList values;
    for (const QString &word : asked(u"search"_s).simplified().split(u' ', Qt::SkipEmptyParts)) {
        where << u"(t.description LIKE ? ESCAPE '\\' OR t.merchant LIKE ? ESCAPE '\\')"_s;
        QString safe = word;
        safe.replace(u'\\', u"\\\\"_s).replace(u'%', u"\\%"_s).replace(u'_', u"\\_"_s);
        values << u'%' + safe + u'%' << u'%' + safe + u'%';
    }
    if (const QString category = asked(u"category"_s); !category.isEmpty()) {
        where << u"t.category = ?"_s;
        values << category;
    }
    if (const QString account = asked(u"account"_s); !account.isEmpty()) {
        where << u"t.account_id = ?"_s;
        values << account.toLongLong();
    }
    static const QRegularExpression days(u"^([1-9]\\d{0,3})d$"_s);
    const QString period = asked(u"period"_s); // a month as 2026-12, or the last so many days as 30d
    if (const auto recent = days.match(period); recent.hasMatch()) {
        where << u"t.date BETWEEN ? AND ?"_s;
        values << iso(Accounts::today().addDays(1 - recent.captured(1).toInt())) << iso(Accounts::today());
    } else if (!period.isEmpty()) {
        where << u"substr(t.date, 1, 7) = ?"_s;
        values << period;
    }
    const QByteArray source = (u"FROM transactions t JOIN accounts a ON a.id = t.account_id WHERE "_s + where.join(u" AND ")).toUtf8();
    const Db::Row sums = *db.row(("SELECT count(*) AS n, coalesce(sum(t.amount), 0) AS total " + source).constData(), values);
    QJsonArray items;
    for (Db::Row row : db.rows(("SELECT t.id, t.date, t.amount, t.merchant, t.description, t.category, t.pending, a.name AS account, a.currency "
                                + source + " ORDER BY t.date DESC, t.id DESC LIMIT ? OFFSET ?")
                                   .constData(),
                               values + QVariantList{qBound(1, number(u"limit"_s, 100), 5000), qMax(0, number(u"offset"_s, 0))})) {
        row[u"pending"] = row[u"pending"].toInt() != 0;
        items << row;
    }
    return {{u"items"_s, items}, {u"count"_s, sums[u"n"]}, {u"total"_s, cents(sums[u"total"].toDouble())}};
}

QJsonObject overview(const Db &db)
{
    const auto listed = [](const auto &all) {
        QJsonArray list;
        for (const auto &one : all)
            list << one.json();
        return list;
    };
    const bool live = Settings::load().on(u"market_data");
    return {{u"connection"_s, Accounts::connection(db)},
            {u"totals"_s, totals(db, live).json()},
            {u"accounts"_s, listed(Worth::accounts(db, live))},
            {u"months"_s, listed(months(db, 13))},
            {u"pace"_s, pace(db).json()},
            {u"cash"_s, cashHistory(db)},
            {u"net_worth"_s, netWorthHistory(db, live)},
            {u"recurring"_s, listed(recurring(db))},
            {u"budgets"_s, listed(budgets(db))},
            {u"notices"_s, notices(db)},
            {u"categories"_s, QJsonArray::fromStringList(Categories::all())},
            {u"history_from"_s, maybe(oldestDay(db))}};
}

} // namespace Insights
