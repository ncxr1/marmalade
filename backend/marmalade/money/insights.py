# SPDX-License-Identifier: AGPL-3.0-or-later
"""What the saved transactions and balances add up to.

The screens and the assistant both get their numbers from here, so they can't disagree.
Hidden accounts and accounts in another currency are left out of every total.
"""

import calendar
import re
import sqlite3
from collections import defaultdict
from datetime import date, timedelta
from statistics import median
from typing import Literal

from pydantic import BaseModel, Field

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
# What is paid in these is a bill, even before it has come round often enough to show a pattern.
BILL_CATEGORIES = ("Utilities", "Subscriptions")
ONCE_DAYS = 400  # how long one payment stays on the list, so a yearly one is still there
VARIES_DAYS = 100  # and how long after the last of several irregular ones


class BillChoice(BaseModel):
    """What the user said about a bill. None means: go by the payments."""

    cadence: Cadence | None = None
    amount: float | None = None
    due: str | None = None


class Recurring(BaseModel):
    merchant: str
    category: str  # empty for a bill typed in that no payment matches
    cadence: Cadence | Literal["varies", "once"]
    amount: float  # what it last cost, or what the user typed
    monthly: float  # nothing while it has only been paid once
    last: str | None
    next: str | None
    was: float | None  # what it cost before, if it went up
    choice: BillChoice
    quiet: bool = False  # not paid for so long that it looks stopped, so it isn't counted


def _step(day: date, cadence: Cadence, times: int = 1) -> date:
    """`day`, moved on by that many of the cadence."""
    months = {"monthly": 1, "quarterly": 3, "yearly": 12}.get(cadence)
    if months is None:
        return day + timedelta(days=(7 if cadence == "weekly" else 14) * times)
    first = month_start(day, -months * times)
    return first.replace(day=min(day.day, month_end(first).day))


def _coming(due: date, cadence: Cadence, day: date) -> date:
    """The first time from `day` on that something due on `due` comes round."""
    times = 0
    while _step(due, cadence, times) < day:
        times += 1
    return _step(due, cadence, times)


def _pattern(days: list[date]) -> Cadence | None:
    """The cadence the payments follow, if they follow one."""
    gaps = [(b - a).days for a, b in zip(days, days[1:], strict=False)]
    if not gaps:
        return None
    typical = median(gaps)
    for name, length, slack, _ in CADENCES:
        if abs(typical - length) <= slack:
            steady = sum(abs(gap - length) <= slack for gap in gaps) >= 0.75 * len(gaps)
            return name if steady else None
    return None


def _alike(items: list[sqlite3.Row]) -> bool:
    """Whether enough payments of about the same amount make this a bill on their own."""
    if len(items) < 3:
        return False
    amounts = [float(item["amount"]) for item in items]
    usual = median(amounts)
    spread = 0.35 if items[-1]["category"] == "Insurance" else 0.2
    return sum(abs(a - usual) <= spread * usual for a in amounts) >= 0.8 * len(amounts)


def _bill(
    merchant: str, items: list[sqlite3.Row], rule: sqlite3.Row | None, day: date
) -> Recurring | None:
    """One merchant's payments as a bill, or None if they aren't one."""
    if rule is None:  # moving money and taking cash out are only bills when the user says so
        items = [i for i in items if i["category"] not in (TRANSFER, "Cash")]
        if not items:
            return None
    # Everything filed under Utilities or Subscriptions is listed, however old or irregular.
    billed = [i for i in items if i["category"] in BILL_CATEGORIES]
    if billed and rule is None:
        items = billed  # other things bought from the same name are no part of the bill
    days = [date.fromisoformat(item["date"]) for item in items]
    pattern = _pattern(days)
    category = items[-1]["category"] if items else ""
    if rule is None and not billed and not (pattern and _alike(items)):
        return None
    choice = BillChoice(
        **({k: rule[k] for k in ("cadence", "amount", "due")} if rule is not None else {})
    )
    cadence = choice.cadence or pattern or ("once" if len(items) == 1 else "varies")
    known = next((c for c in CADENCES if c[0] == cadence), None)
    last = days[-1] if days else None
    quiet = False
    if rule is None and last:  # it looks stopped
        allowed = ONCE_DAYS if cadence == "once" else VARIES_DAYS
        if known:
            allowed = known[1] * 1.5 + known[2]
        quiet = (day - last).days > allowed
        if quiet and not billed:
            return None
    amounts = [float(item["amount"]) for item in items]
    amount = choice.amount or (amounts[-1] if amounts else 0)
    # What a month costs comes from the amount shown, so the list and its total always agree.
    # With no set rhythm that amount counts once a month. A single payment the user hasn't put
    # an amount on counts for nothing yet.
    monthly = amount * (known[3] if known else 1 if cadence == "varies" or choice.amount else 0)
    if quiet:
        monthly = 0
    due = date.fromisoformat(choice.due) if choice.due else None
    following = None
    if known and not quiet:
        if due:
            following = _coming(due, known[0], day)
        elif last:
            following = max(_step(last, known[0]), day)
    elif due and due >= day:
        following = due
    steady = len(amounts) >= 3 and max(amounts[-4:-1]) - min(amounts[-4:-1]) < 0.01
    rise = steady and not quiet and choice.amount is None and amounts[-1] > amounts[-2] * 1.02
    return Recurring(
        merchant=merchant,
        category=category,
        cadence=cadence,
        amount=cents(amount),
        monthly=cents(monthly),
        last=last.isoformat() if last else None,
        next=following.isoformat() if following else None,
        was=cents(amounts[-2]) if rise else None,
        choice=choice,
        quiet=quiet,
    )


def _payments(conn: sqlite3.Connection) -> dict[str, list[sqlite3.Row]]:
    """Everything paid out, by who it went to, oldest first."""
    rows = conn.execute(
        f"SELECT t.merchant, t.date, -t.amount AS amount, t.category {COUNTED} "
        "AND t.amount < 0 ORDER BY t.date, t.id",
        (_currency(conn),),
    ).fetchall()
    found: dict[str, list[sqlite3.Row]] = defaultdict(list)
    for row in rows:
        found[row["merchant"]].append(row)
    return found


def recurring(conn: sqlite3.Connection, day: date | None = None) -> list[Recurring]:
    """Bills and subscriptions. Everything in Utilities and Subscriptions is one, so is anything
    paid at regular gaps for about the same amount, and whatever the user added. What the user
    took off the list stays off."""
    day = day or today()
    paid = _payments(conn)
    rules = {r["merchant"]: r for r in conn.execute("SELECT * FROM bills")}
    removed = {merchant for merchant, rule in rules.items() if not rule["wanted"]}
    found = [
        bill
        for merchant in (paid.keys() | rules.keys()) - removed
        if (bill := _bill(merchant, paid.get(merchant, []), rules.get(merchant), day))
    ]
    return sorted(found, key=lambda r: (-r.monthly, -r.amount, r.merchant))


class BillChange(BaseModel):
    merchant: str = Field(min_length=1, max_length=60, pattern=r"\S")
    wanted: bool = True  # False takes it off the list
    cadence: Cadence | None = None
    amount: float | None = Field(default=None, gt=0, le=1e9)
    due: date | None = None


class BillError(Exception):
    pass


def set_bill(conn: sqlite3.Connection, change: BillChange) -> None:
    """Add a bill, change one, or take one off the list."""
    name = " ".join(change.merchant.split())
    paid = conn.execute(
        "SELECT merchant FROM transactions WHERE merchant = ? COLLATE NOCASE LIMIT 1", (name,)
    ).fetchone()
    saved = conn.execute(
        "SELECT merchant FROM bills WHERE merchant = ? COLLATE NOCASE", (name,)
    ).fetchone()
    merchant = (paid or saved or {"merchant": name})["merchant"]
    if change.wanted and not paid and (change.amount is None or change.cadence is None):
        raise BillError("Say how much it is and how often.")
    with conn:
        if not change.wanted and not paid:
            conn.execute("DELETE FROM bills WHERE merchant = ?", (merchant,))
            return
        chosen = (change.cadence, change.amount, change.due and change.due.isoformat())
        conn.execute(
            "INSERT INTO bills (merchant, wanted, cadence, amount, due) VALUES (?,?,?,?,?) "
            "ON CONFLICT DO UPDATE SET wanted = excluded.wanted, cadence = excluded.cadence, "
            "amount = excluded.amount, due = excluded.due",
            (merchant, int(change.wanted), *(chosen if change.wanted else (None, None, None))),
        )


class Payee(BaseModel):
    merchant: str
    amount: float
    last: str


def payees(conn: sqlite3.Connection, day: date | None = None) -> list[Payee]:
    """Who has been paid and isn't on the bills list, to pick a new bill from."""
    listed = {r.merchant for r in recurring(conn, day)}
    return [
        Payee(merchant=merchant, amount=cents(items[-1]["amount"]), last=items[-1]["date"])
        for merchant, items in sorted(_payments(conn).items(), key=lambda p: p[0].lower())
        if merchant not in listed
    ]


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
        if r.was is not None and r.last and (day - date.fromisoformat(r.last)).days <= 35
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
            f"{date.fromisoformat(r['date']):%B} {date.fromisoformat(r['date']).day}.",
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
    period: str = "",  # a month as 2026-12, or the last so many days as 30d
    offset: int = 0,
    limit: int = 100,
    day: date | None = None,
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
    if recent := re.fullmatch(r"([1-9]\d{0,3})d", period):
        day = day or today()
        where.append("t.date BETWEEN ? AND ?")
        values += [(day - timedelta(days=int(recent[1]) - 1)).isoformat(), day.isoformat()]
    elif period:
        where.append("substr(t.date, 1, 7) = ?")
        values.append(period)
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
