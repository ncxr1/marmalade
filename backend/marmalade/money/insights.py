# SPDX-License-Identifier: AGPL-3.0-or-later
"""What the saved transactions and balances add up to.

The screens and the assistant both get their numbers from here, so they can't disagree.
Hidden accounts and accounts in another currency are left out of every total.
"""

import calendar
import sqlite3
from collections import defaultdict
from datetime import date, timedelta
from statistics import median
from typing import Literal

from pydantic import BaseModel

from marmalade.money.accounts import Account, list_accounts, today
from marmalade.money.categories import INCOME, NOT_SPENDING, TRANSFER
from marmalade.money.worth import current_accounts

NOT_SPENDING_SQL = ", ".join(f"'{name}'" for name in sorted(NOT_SPENDING))


def cents(value: float) -> float:
    return round(value, 2) + 0.0  # + 0.0 turns -0.0 into 0.0


def month_start(day: date, back: int = 0) -> date:
    index = day.year * 12 + day.month - 1 - back
    return date(index // 12, index % 12 + 1, 1)


def month_end(first: date) -> date:
    return first.replace(day=calendar.monthrange(first.year, first.month)[1])


def main_currency(accounts: list[Account]) -> str:
    counts: dict[str, int] = defaultdict(int)
    for account in accounts:
        counts[account.currency] += 1
    return max(counts, key=lambda c: (counts[c], c == "USD")) if counts else "USD"


class Totals(BaseModel):
    net_worth: float
    cash: float
    invested: float
    owed: float
    currency: str
    other_currencies: list[str]


def totals(conn: sqlite3.Connection, live: bool = False) -> Totals:
    accounts = current_accounts(conn, live, hidden=False)
    currency = main_currency(accounts)
    counted = [a for a in accounts if a.currency == currency]
    return Totals(
        net_worth=cents(sum(a.balance for a in counted)),
        cash=cents(sum(a.balance for a in counted if a.kind in ("cash", "savings"))),
        invested=cents(sum(a.balance for a in counted if a.kind == "investment")),
        owed=cents(-sum(a.balance for a in counted if a.kind in ("credit", "loan"))),
        currency=currency,
        other_currencies=sorted({a.currency for a in accounts} - {currency}),
    )


# Transactions that count: everyday accounts, not hidden, in the main currency. What happens
# inside an investment account is neither spending nor income.
COUNTED = (
    "FROM transactions t JOIN accounts a ON a.id = t.account_id "
    "WHERE a.hidden = 0 AND a.kind != 'investment' AND a.currency = ? "
)


def _currency(conn: sqlite3.Connection) -> str:
    return main_currency(list_accounts(conn, hidden=False))


class CategoryAmount(BaseModel):
    category: str
    amount: float


class Month(BaseModel):
    month: str  # 2026-12
    income: float
    spending: float
    categories: list[CategoryAmount]
    partial: bool  # still going, or before the saved history starts


def oldest_day(conn: sqlite3.Connection) -> date | None:
    day = conn.execute("SELECT min(date) FROM transactions").fetchone()[0]
    return date.fromisoformat(day) if day else None


def months(conn: sqlite3.Connection, count: int, day: date | None = None) -> list[Month]:
    """Income and spending by month, oldest first, up to `count` months with this one last."""
    day = day or today()
    oldest = oldest_day(conn)
    if oldest is None:
        return []
    first = max(month_start(day, count - 1), oldest.replace(day=1))
    rows = conn.execute(
        "SELECT substr(t.date, 1, 7) AS month, t.category, sum(t.amount) AS total "
        f"{COUNTED} AND t.date >= ? GROUP BY 1, 2",
        (_currency(conn), first.isoformat()),
    ).fetchall()
    found: dict[str, dict[str, float]] = defaultdict(dict)
    for row in rows:
        found[row["month"]][row["category"]] = row["total"]
    out: list[Month] = []
    current = first
    while current <= day:
        name = current.strftime("%Y-%m")
        amounts = found.get(name, {})
        spent = [
            CategoryAmount(category=c, amount=cents(-total))
            for c, total in amounts.items()
            if c not in NOT_SPENDING and abs(total) >= 0.005
        ]
        out.append(
            Month(
                month=name,
                income=cents(amounts.get(INCOME, 0)),
                spending=cents(sum(c.amount for c in spent)),
                categories=sorted(spent, key=lambda c: -c.amount),
                partial=month_end(current) > day or oldest > current + timedelta(days=3),
            )
        )
        current = month_end(current) + timedelta(days=1)
    return out


def spent_between(conn: sqlite3.Connection, first: date, last: date) -> float:
    total = conn.execute(
        f"SELECT coalesce(sum(-t.amount), 0) {COUNTED} "
        f"AND t.category NOT IN ({NOT_SPENDING_SQL}) AND t.date BETWEEN ? AND ?",
        (_currency(conn), first.isoformat(), last.isoformat()),
    ).fetchone()[0]
    return cents(total)


class Pace(BaseModel):
    """This month so far beside the same days of last month."""

    this_month: float
    last_month_same_day: float
    last_month: float
    comparable: bool  # false when last month's history is incomplete


def pace(conn: sqlite3.Connection, day: date | None = None) -> Pace:
    day = day or today()
    this, before = month_start(day), month_start(day, 1)
    same = min(before.replace(day=1) + timedelta(days=day.day - 1), month_end(before))
    oldest = oldest_day(conn)
    return Pace(
        this_month=spent_between(conn, this, day),
        last_month_same_day=spent_between(conn, before, same),
        last_month=spent_between(conn, before, month_end(before)),
        comparable=oldest is not None and oldest <= before + timedelta(days=3),
    )


class Point(BaseModel):
    date: str
    value: float


def cash_history(conn: sqlite3.Connection, day: date | None = None) -> list[Point]:
    """Cash on hand by day, worked back from today's balances through the transactions. It
    starts where the history of every bank involved starts."""
    day = day or today()
    accounts = list_accounts(conn, hidden=False)
    currency = main_currency(accounts)
    cash = [a for a in accounts if a.kind in ("cash", "savings") and a.currency == currency]
    if not cash:
        return []
    starts: dict[str, str] = {}
    for row in conn.execute(
        "SELECT a.institution, min(t.date) AS first FROM transactions t "
        "JOIN accounts a ON a.id = t.account_id GROUP BY a.institution"
    ):
        starts[row["institution"]] = row["first"]
    known = [starts[a.institution] for a in cash if a.institution in starts]
    if not known:
        return []
    marks = ",".join("?" * len(cash))
    moves = {
        row["date"]: row["total"]
        for row in conn.execute(
            f"SELECT date, sum(amount) AS total FROM transactions WHERE pending = 0 "
            f"AND account_id IN ({marks}) GROUP BY date",
            [a.id for a in cash],
        )
    }
    value = sum(a.balance for a in cash)
    first = max(date.fromisoformat(max(known)), day - timedelta(days=366))
    points: list[Point] = []
    current = day
    while current >= first:
        points.append(Point(date=current.isoformat(), value=cents(value)))
        value -= moves.get(current.isoformat(), 0)
        current -= timedelta(days=1)
    return points[::-1]


def net_worth_history(conn: sqlite3.Connection, live: bool = False) -> list[Point]:
    """Net worth on the days Marmalade saw every balance, and now. It is never guessed
    backwards."""
    accounts = list_accounts(conn, hidden=False)
    currency = main_currency(accounts)
    ids = [a.id for a in accounts if a.currency == currency]
    if not ids:
        return []
    marks = ",".join("?" * len(ids))
    rows = conn.execute(
        f"SELECT account_id, date, balance FROM balances WHERE account_id IN ({marks}) "
        "ORDER BY date",
        ids,
    ).fetchall()
    latest: dict[int, float] = {}
    by_day: dict[str, float] = {}
    for row in rows:
        latest[row["account_id"]] = row["balance"]
        if len(latest) == len(ids):
            by_day[row["date"]] = cents(sum(latest.values()))
    if by_day:
        by_day[today().isoformat()] = totals(conn, live).net_worth
    return [Point(date=d, value=v) for d, v in by_day.items()]


Cadence = Literal["weekly", "every two weeks", "monthly", "quarterly", "yearly"]
CADENCES: list[tuple[Cadence, int, int, float]] = [  # name, days, tolerance, times a month
    ("weekly", 7, 2, 52 / 12),
    ("every two weeks", 14, 3, 26 / 12),
    ("monthly", 30, 5, 1),
    ("quarterly", 91, 10, 1 / 3),
    ("yearly", 365, 15, 1 / 12),
]


class Recurring(BaseModel):
    merchant: str
    category: str
    cadence: Cadence
    amount: float  # what it last cost
    monthly: float
    last: str
    next: str
    was: float | None  # what it cost before, if it went up


def recurring(conn: sqlite3.Connection, day: date | None = None) -> list[Recurring]:
    """Bills and subscriptions: the same merchant, at regular gaps, for about the same amount."""
    day = day or today()
    rows = conn.execute(
        f"SELECT t.merchant, t.date, -t.amount AS amount, t.category {COUNTED} "
        f"AND t.amount < 0 AND t.category NOT IN ('{TRANSFER}', 'Cash') ORDER BY t.date",
        (_currency(conn),),
    ).fetchall()
    by_merchant: dict[str, list[sqlite3.Row]] = defaultdict(list)
    for row in rows:
        by_merchant[row["merchant"]].append(row)
    found: list[Recurring] = []
    for merchant, items in by_merchant.items():
        if len(items) < 3:
            continue
        days = [date.fromisoformat(item["date"]) for item in items]
        gaps = [(b - a).days for a, b in zip(days, days[1:], strict=False)]
        typical_gap = median(gaps)
        cadence = next((c for c in CADENCES if abs(typical_gap - c[1]) <= c[2]), None)
        if cadence is None:
            continue
        name, length, slack, per_month = cadence
        if sum(abs(gap - length) <= slack for gap in gaps) < 0.75 * len(gaps):
            continue
        amounts = [float(item["amount"]) for item in items]
        usual = median(amounts)
        spread = 0.35 if items[-1]["category"] in ("Utilities", "Insurance") else 0.2
        if sum(abs(a - usual) <= spread * usual for a in amounts) < 0.8 * len(amounts):
            continue
        if (day - days[-1]).days > length * 1.5 + slack:
            continue  # it stopped
        steady = len(amounts) >= 3 and max(amounts[-4:-1]) - min(amounts[-4:-1]) < 0.01
        rise = steady and amounts[-1] > amounts[-2] * 1.02
        following = days[-1] + timedelta(days=length)
        if name == "monthly":
            following = _month_later(days[-1])
        found.append(
            Recurring(
                merchant=merchant,
                category=items[-1]["category"],
                cadence=name,
                amount=cents(amounts[-1]),
                monthly=cents(amounts[-1] * per_month),
                last=days[-1].isoformat(),
                next=max(following, day).isoformat(),
                was=cents(amounts[-2]) if rise else None,
            )
        )
    return sorted(found, key=lambda r: -r.monthly)


def _month_later(day: date) -> date:
    following = month_end(day) + timedelta(days=1)
    return min(following.replace(day=1) + timedelta(days=day.day - 1), month_end(following))


class Budget(BaseModel):
    category: str
    monthly: float
    spent: float
    left: float


def budgets(conn: sqlite3.Connection, day: date | None = None) -> list[Budget]:
    day = day or today()
    this = months(conn, 1, day)
    spent = {c.category: c.amount for c in this[-1].categories} if this else {}
    return [
        Budget(
            category=row["category"],
            monthly=row["monthly"],
            spent=spent.get(row["category"], 0),
            left=cents(row["monthly"] - spent.get(row["category"], 0)),
        )
        for row in conn.execute("SELECT * FROM budgets ORDER BY category")
    ]


def set_budget(conn: sqlite3.Connection, category: str, monthly: float | None) -> None:
    with conn:
        if not monthly:
            conn.execute("DELETE FROM budgets WHERE category = ?", (category,))
        else:
            conn.execute(
                "INSERT INTO budgets VALUES (?, ?) "
                "ON CONFLICT DO UPDATE SET monthly = excluded.monthly",
                (category, cents(monthly)),
            )


class Notice(BaseModel):
    kind: Literal["budget", "price", "duplicate"]
    text: str
    merchant: str | None = None


def money(value: float, currency: str = "USD") -> str:
    sign = "-" if value < 0 else ""
    symbol = {"USD": "$", "CAD": "$", "AUD": "$", "EUR": "€", "GBP": "£"}.get(currency)
    number = f"{abs(value):,.2f}"
    return f"{sign}{symbol}{number}" if symbol else f"{sign}{number} {currency}"


def notices(conn: sqlite3.Connection, day: date | None = None) -> list[Notice]:
    """The few things worth knowing without asking."""
    day = day or today()
    currency = _currency(conn)
    found = [
        Notice(
            kind="budget",
            text=f"{b.category} is {money(-b.left, currency)} over its "
            f"{money(b.monthly, currency)} budget this month.",
        )
        for b in budgets(conn, day)
        if b.left < 0
    ]
    found += [
        Notice(
            kind="price",
            merchant=r.merchant,
            text=f"{r.merchant} went up from {money(r.was, currency)} to "
            f"{money(r.amount, currency)}.",
        )
        for r in recurring(conn, day)
        if r.was is not None and (day - date.fromisoformat(r.last)).days <= 35
    ]
    rows = conn.execute(
        f"SELECT t.merchant, t.date, -t.amount AS amount, count(*) AS times {COUNTED} "
        f"AND t.amount <= -10 AND t.pending = 0 AND t.date >= ? "
        f"AND t.category NOT IN ('{TRANSFER}', 'Cash', 'Transport') "
        "GROUP BY t.account_id, t.merchant, t.date, t.amount HAVING count(*) = 2 "
        "ORDER BY t.date DESC LIMIT 3",
        (currency, (day - timedelta(days=30)).isoformat()),
    ).fetchall()
    found += [
        Notice(
            kind="duplicate",
            merchant=r["merchant"],
            text=f"{r['merchant']} charged {money(r['amount'], currency)} twice on "
            f"{date.fromisoformat(r['date']):%B %-d}.",
        )
        for r in rows
    ]
    return found


class Transaction(BaseModel):
    id: int
    date: str
    amount: float
    merchant: str
    description: str
    category: str
    pending: bool
    account: str
    currency: str


class TransactionPage(BaseModel):
    items: list[Transaction]
    count: int
    total: float


def transactions(
    conn: sqlite3.Connection,
    search: str = "",
    category: str = "",
    account_id: int | None = None,
    month: str = "",
    offset: int = 0,
    limit: int = 100,
) -> TransactionPage:
    where, values = ["a.hidden = 0"], list[str | int]()
    for word in search.split():
        where.append("(t.description LIKE ? ESCAPE '\\' OR t.merchant LIKE ? ESCAPE '\\')")
        escaped = word.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
        values += [f"%{escaped}%"] * 2
    if category:
        where.append("t.category = ?")
        values.append(category)
    if account_id is not None:
        where.append("t.account_id = ?")
        values.append(account_id)
    if month:
        where.append("substr(t.date, 1, 7) = ?")
        values.append(month)
    source = (
        f"FROM transactions t JOIN accounts a ON a.id = t.account_id WHERE {' AND '.join(where)}"
    )
    count, total = conn.execute(
        f"SELECT count(*), coalesce(sum(t.amount), 0) {source}",
        values,
    ).fetchone()
    rows = conn.execute(
        f"SELECT t.*, a.name AS account, a.currency {source} "
        "ORDER BY t.date DESC, t.id DESC LIMIT ? OFFSET ?",
        [*values, limit, offset],
    ).fetchall()
    return TransactionPage(
        items=[Transaction(**{k: r[k] for k in Transaction.model_fields}) for r in rows],
        count=count,
        total=cents(total),
    )
