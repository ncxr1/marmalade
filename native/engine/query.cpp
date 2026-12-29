// SPDX-License-Identifier: AGPL-3.0-or-later
#include "query.h"

#include <QElapsedTimer>
#include <QRegularExpression>
#include <QSet>
#include <sqlite3.h>

#include "categories.h"
#include "insights.h"
#include "waits.h"
#include "worth.h"

using namespace Qt::StringLiterals;

namespace {

constexpr int SHOWN_ROWS = 500; // on screen

const QByteArray VIEWS = QByteArray(R"sql(
CREATE TEMP TABLE live (holding INTEGER PRIMARY KEY, account INTEGER, price REAL, moved REAL);
CREATE TEMP VIEW accounts AS
    SELECT id, institution, name, kind AS type, currency,
        round(balance + coalesce((SELECT sum(moved) FROM live WHERE account = id), 0), 2) AS balance, balance_date
    FROM main.accounts WHERE hidden = 0;
CREATE TEMP VIEW transactions AS
    SELECT t.date, substr(t.date, 1, 7) COLLATE month AS month, a.name AS account,
        t.merchant, t.description, t.category, t.amount,
        CASE WHEN a.kind != 'investment' AND t.category NOT IN (@) THEN -t.amount ELSE 0 END AS spent,
        CASE WHEN a.kind != 'investment' AND t.category = 'Income' THEN t.amount ELSE 0 END AS income,
        t.pending
    FROM main.transactions t JOIN main.accounts a ON a.id = t.account_id WHERE a.hidden = 0;
CREATE TEMP VIEW holdings AS
    SELECT a.name AS account, h.symbol, h.name, h.kind AS type, h.shares, coalesce(l.price, h.price) AS price,
        h.shares * coalesce(l.price, h.price) AS value, h.shares * h.cost_per_share AS cost,
        h.shares * (coalesce(l.price, h.price) - h.cost_per_share) AS gain
    FROM main.holdings h JOIN main.accounts a ON a.id = h.account_id LEFT JOIN live l ON l.holding = h.id WHERE a.hidden = 0;
CREATE TEMP TABLE worth_by_day (date TEXT PRIMARY KEY, net_worth REAL);
CREATE TEMP VIEW net_worth_history AS SELECT date, net_worth FROM worth_by_day;
CREATE TEMP VIEW budgets AS SELECT category, monthly FROM main.budgets;
CREATE TEMP VIEW balance_history AS
    SELECT b.date, a.name AS account, b.balance
    FROM main.balances b JOIN main.accounts a ON a.id = b.account_id WHERE a.hidden = 0;
)sql")
                              .replace("@", Categories::NOT_SPENDING_SQL);

bool isView(const char *name)
{
    static const QSet<QByteArray> names{"accounts", "transactions", "holdings", "budgets", "balance_history", "net_worth_history"};
    return name && names.contains(name);
}

int allow(void *, int action, const char *first, const char *second, const char *where, const char *via)
{
    switch (action) {
    case SQLITE_SELECT:
    case SQLITE_RECURSIVE:
        return SQLITE_OK;
    case SQLITE_FUNCTION: {
        static const QSet<QByteArray> refused{"load_extension", "sqlcipher_export", "randomblob", "zeroblob"};
        return refused.contains(QByteArray(second).toLower()) ? SQLITE_DENY : SQLITE_OK;
    }
    case SQLITE_READ: // a real table can only be read through one of the views above
        return isView(via) || (isView(first) && (!second || !*second || qstrcmp(where, "temp") == 0)) ? SQLITE_OK : SQLITE_DENY;
    default:
        return SQLITE_DENY;
    }
}

/// Compares only the year and month, so month >= '2026-07-01' keeps all of July.
int byMonth(void *, int sizeA, const void *a, int sizeB, const void *b)
{
    return QByteArrayView(static_cast<const char *>(a), qMin(sizeA, 7)).compare(QByteArrayView(static_cast<const char *>(b), qMin(sizeB, 7)));
}

[[noreturn]] void refuse(sqlite3 *db)
{
    QString said = QString::fromUtf8(sqlite3_errmsg(db));
    if (said.contains(u"not authorized") || said.contains(u"prohibited") || said.contains(u"readonly"))
        said = u"Only reading is allowed, and only these tables: accounts, balance_history, budgets, holdings, net_worth_history, transactions."_s;
    else if (said.contains(u"interrupted"))
        said = u"That query took too long. Make it simpler."_s;
    throw Problem{422, said};
}

struct Finish {
    void operator()(sqlite3_stmt *one) const { sqlite3_finalize(one); }
};

} // namespace

Table query(const QString &asked, bool live)
{
    static const QRegularExpression now(uR"('now'(?:\s*,\s*'localtime')?)"_s, QRegularExpression::CaseInsensitiveOption), ending(u"[;\\s]+$"_s);
    const Db db = Db::open();
    const auto about = [&asked](QStringView table) { return asked.contains(table, Qt::CaseInsensitive); };
    const QList<Worth::Moved> prices = Worth::livePrices(db, live && (about(u"holdings") || about(u"accounts")));
    const QJsonArray worth = about(u"net_worth") ? Insights::netWorthHistory(db, live) : QJsonArray();
    sqlite3 *raw = db.raw();
    sqlite3_create_collation(raw, "month", SQLITE_UTF8, nullptr, byMonth);
    db.script(VIEWS);
    for (const Worth::Moved &one : prices)
        db.run("INSERT INTO live VALUES (?, ?, ?, ?)", {one.holding, one.account, one.price, one.change});
    for (const QJsonValue &point : worth)
        db.run("INSERT INTO worth_by_day VALUES (?, ?)", {point[u"date"].toString(), point[u"value"].toDouble()});
    db.script("PRAGMA query_only = ON");
    sqlite3_set_authorizer(raw, allow, nullptr);
    QElapsedTimer clock;
    clock.start();
    sqlite3_progress_handler(raw, 5000, [](void *since) { return int(static_cast<QElapsedTimer *>(since)->elapsed() > Waits::query * 1000); }, &clock);

    // SQLite's own 'now' is in UTC, which is already tomorrow on a North American evening.
    QString text = asked;
    text.replace(now, u'\'' + Accounts::today().toString(Qt::ISODate) + u'\'').remove(ending);
    const QByteArray sql = text.toUtf8();
    sqlite3_stmt *made = nullptr;
    const char *rest = nullptr;
    if (sqlite3_prepare_v2(raw, sql.constData(), -1, &made, &rest) != SQLITE_OK)
        refuse(raw);
    const std::unique_ptr<sqlite3_stmt, Finish> statement(made);
    if (!QByteArrayView(rest).trimmed().isEmpty())
        throw Problem{422, u"You can only execute one statement at a time."_s};
    const int width = made ? sqlite3_column_count(made) : 0;
    if (!width)
        throw Problem{422, u"Only SELECT queries work."_s};
    Table found;
    for (int at = 0; at < width; ++at)
        found.columns << QString::fromUtf8(sqlite3_column_name(made, at));
    int step = 0;
    while ((step = sqlite3_step(made)) == SQLITE_ROW) {
        if (found.rows.size() == SHOWN_ROWS) {
            found.more = true;
            return found;
        }
        QVariantList row;
        for (int at = 0; at < width; ++at)
            switch (sqlite3_column_type(made, at)) {
            case SQLITE_INTEGER:
                row << qint64(sqlite3_column_int64(made, at));
                break;
            case SQLITE_FLOAT:
                row << sqlite3_column_double(made, at);
                break;
            case SQLITE_NULL:
                row << QVariant::fromValue(nullptr);
                break;
            default:
                row << QString::fromUtf8(reinterpret_cast<const char *>(sqlite3_column_text(made, at)), sqlite3_column_bytes(made, at));
            }
        found.rows << row;
    }
    if (step != SQLITE_DONE)
        refuse(raw);
    return found;
}
