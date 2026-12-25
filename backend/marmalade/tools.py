# SPDX-License-Identifier: AGPL-3.0-or-later
"""What the assistant can look up and work out in Finance mode.

Every tool answers with text for the model and, where it helps, a table or chart for the screen.
Charts are always drawn from the looked-up rows, never from numbers the model typed.
"""

import json
import re
import sqlite3
import time
from collections.abc import Callable
from contextlib import closing
from dataclasses import dataclass, field
from datetime import date, datetime
from typing import Any

import sqlcipher3  # pyright: ignore[reportMissingTypeStubs]

from marmalade import sandbox
from marmalade.calc import CalcError, calculate
from marmalade.db import DatabaseError, connect
from marmalade.money import insights, market, portfolio
from marmalade.money.accounts import list_accounts, today
from marmalade.money.categories import CATEGORIES
from marmalade.money.insights import NOT_SPENDING_SQL, cents, money
from marmalade.money.worth import current_accounts, live_prices
from marmalade.plan import Abilities

Json = dict[str, Any]
cipher: Any = sqlcipher3
SHOWN_ROWS = 500  # on screen
QUERY_SECONDS = 5.0


class ToolError(Exception):
    """The tool could not do it. The message tells the model what to change."""


@dataclass
class Result:
    text: str  # for the model
    view: Json | None = None  # for the screen


@dataclass
class Setup:
    """What the tools may use right now."""

    abilities: Abilities
    rows: int = 40  # how many rows of a table the model gets to read


@dataclass(frozen=True)
class Tool:
    name: str
    description: str
    parameters: Json
    run: Callable[[Json, Setup], Result]
    label: Callable[[Json], str]  # what the user sees while it runs
    required: tuple[str, ...] = field(default=())

    def schema(self) -> Json:
        return {
            "type": "function",
            "function": {
                "name": self.name,
                "description": self.description,
                "parameters": {
                    "type": "object",
                    "properties": self.parameters,
                    "required": list(self.required),
                },
            },
        }


# --- The read-only view of the database that query_data and show_chart use ---

VIEWS = f"""
CREATE TEMP TABLE live (holding INTEGER PRIMARY KEY, account INTEGER, price REAL, moved REAL);
CREATE TEMP VIEW accounts AS
    SELECT id, institution, name, kind AS type, currency,
        round(balance + coalesce((SELECT sum(moved) FROM live WHERE account = id), 0), 2)
            AS balance,
        balance_date
    FROM main.accounts WHERE hidden = 0;
CREATE TEMP VIEW transactions AS
    SELECT t.date, substr(t.date, 1, 7) COLLATE month AS month, a.name AS account,
        t.merchant, t.description, t.category, t.amount,
        CASE WHEN a.kind != 'investment' AND t.category NOT IN ({NOT_SPENDING_SQL})
            THEN -t.amount ELSE 0 END AS spent,
        CASE WHEN a.kind != 'investment' AND t.category = 'Income'
            THEN t.amount ELSE 0 END AS income,
        t.pending
    FROM main.transactions t JOIN main.accounts a ON a.id = t.account_id WHERE a.hidden = 0;
CREATE TEMP VIEW holdings AS
    SELECT a.name AS account, h.symbol, h.name, h.kind AS type, h.shares,
        coalesce(l.price, h.price) AS price,
        h.shares * coalesce(l.price, h.price) AS value,
        h.shares * h.cost_per_share AS cost,
        h.shares * (coalesce(l.price, h.price) - h.cost_per_share) AS gain
    FROM main.holdings h JOIN main.accounts a ON a.id = h.account_id
    LEFT JOIN live l ON l.holding = h.id WHERE a.hidden = 0;
CREATE TEMP TABLE worth_by_day (date TEXT PRIMARY KEY, net_worth REAL);
CREATE TEMP VIEW net_worth_history AS SELECT date, net_worth FROM worth_by_day;
CREATE TEMP VIEW budgets AS SELECT category, monthly FROM main.budgets;
CREATE TEMP VIEW balance_history AS
    SELECT b.date, a.name AS account, b.balance
    FROM main.balances b JOIN main.accounts a ON a.id = b.account_id WHERE a.hidden = 0;
"""
VIEW_NAMES = {
    "accounts", "transactions", "holdings", "budgets", "balance_history", "net_worth_history",
}  # fmt: skip
NOW = re.compile(r"'now'(?:\s*,\s*'localtime')?", re.IGNORECASE)
SCHEMA_TEXT = """Tables for SQL (SQLite, read only):
accounts(id, institution, name, type, currency, balance, balance_date) - type is cash, savings, \
credit, loan, investment or other; money owed is a negative balance
transactions(date, month, account, merchant, description, category, amount, spent, income, \
pending) - date is YYYY-MM-DD, month is YYYY-MM; sum(spent) is spending and sum(income) is \
income, both already leave out transfers
holdings(account, symbol, name, type, shares, price, value, cost, gain)
budgets(category, monthly)
balance_history(date, account, balance)
net_worth_history(date, net_worth) - both histories start the day the user connected"""
SAFE_ACTIONS = {cipher.SQLITE_SELECT, cipher.SQLITE_RECURSIVE}
REFUSED_FUNCTIONS = {"load_extension", "sqlcipher_export", "randomblob", "zeroblob"}


def _allow(action: int, first: str | None, second: str | None, _db: str | None, via: str | None):
    if action in SAFE_ACTIONS:
        return cipher.SQLITE_OK
    if action == cipher.SQLITE_FUNCTION:
        refused = (second or "").lower() in REFUSED_FUNCTIONS
        return cipher.SQLITE_DENY if refused else cipher.SQLITE_OK
    # A real table can only be read through one of the views above.
    if action == cipher.SQLITE_READ and (via in VIEW_NAMES or first in VIEW_NAMES and not second):
        return cipher.SQLITE_OK
    if action == cipher.SQLITE_READ and _db == "temp" and first in VIEW_NAMES:
        return cipher.SQLITE_OK
    return cipher.SQLITE_DENY


def _by_month(a: str, b: str) -> int:
    """Compares only the year and month, so month >= '2026-07-01' keeps all of July."""
    return (a[:7] > b[:7]) - (a[:7] < b[:7])


def query(sql: str, live: bool = False) -> tuple[list[str], list[list[Any]], bool]:
    """Run one SELECT over the money tables. Returns columns, rows and whether rows were cut."""
    with closing(connect()) as conn:
        priced = any(name in sql.lower() for name in ("holdings", "accounts"))
        prices = live_prices(conn, live and priced)
        worth = insights.net_worth_history(conn, live) if "net_worth" in sql.lower() else []
        conn.create_collation("month", _by_month)
        conn.executescript(VIEWS)
        with conn:
            conn.executemany("INSERT INTO live VALUES (?, ?, ?, ?)", prices)
            conn.executemany(
                "INSERT INTO worth_by_day VALUES (?, ?)", [(p.date, p.value) for p in worth]
            )
        conn.execute("PRAGMA query_only = ON")
        conn.set_authorizer(_allow)
        deadline = time.monotonic() + QUERY_SECONDS
        conn.set_progress_handler(lambda: int(time.monotonic() > deadline), 5000)
        try:
            # SQLite's own 'now' is in UTC, which is already tomorrow on a North American evening.
            cursor = conn.execute(NOW.sub(f"'{today().isoformat()}'", sql).strip().rstrip(";"))
            rows = cursor.fetchmany(SHOWN_ROWS + 1)
        except (DatabaseError, cipher.Warning, cipher.ProgrammingError) as error:
            message = str(error)
            if "not authorized" in message or "prohibited" in message or "readonly" in message:
                message = (
                    "Only reading is allowed, and only these tables: "
                    + ", ".join(sorted(VIEW_NAMES))
                    + "."
                )
            elif "interrupted" in message:
                message = "That query took too long. Make it simpler."
            raise ToolError(message) from error
        if cursor.description is None:
            raise ToolError("Only SELECT queries work.")
        columns = [str(c[0]) for c in cursor.description]
        return columns, [list(r) for r in rows[:SHOWN_ROWS]], len(rows) > SHOWN_ROWS


def _cell(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, float):
        return f"{value:.2f}" if abs(value) >= 1 else f"{value:.4f}".rstrip("0").rstrip(".") or "0"
    return str(value).replace("|", "/").replace("\n", " ")[:120]


def _table_text(columns: list[str], rows: list[list[Any]], most: int, more: bool = False) -> str:
    if not rows:
        return "No rows."
    lines = [" | ".join(columns)] + [" | ".join(_cell(v) for v in row) for row in rows[:most]]
    if len(rows) > most or more:
        count = f"more than {len(rows)}" if more else str(len(rows))
        lines.append(f"({most} of {count} rows shown. Use GROUP BY or LIMIT for totals.)")
    return "\n".join(lines)


def _table(title: str, columns: list[str], rows: list[list[Any]], units: list[str]) -> Json:
    return {"type": "table", "title": title, "columns": columns, "rows": rows, "units": units}


MONEY_WORDS = {
    "amount", "spent", "spending", "income", "balance", "value", "cost", "gain", "price", "total",
    "budget", "average", "avg", "monthly", "saved", "net", "cash", "left", "worth",
}  # fmt: skip


def _unit(column: str, rows: list[list[Any]], index: int) -> str:
    values = [r[index] for r in rows if r[index] is not None]
    if not values or not all(isinstance(v, int | float) for v in values):
        return "text"
    words = set(column.lower().replace("(", " ").replace(")", " ").replace("_", " ").split())
    if words & {"pct", "percent", "share", "rate"}:
        return "percent"
    if words & {"count", "number", "times", "n", "shares"}:
        return "number"
    return "money" if words & MONEY_WORDS or any(isinstance(v, float) for v in values) else "number"


# --- The tools ---


def _number(args: Json, name: str, default: int, low: int, high: int) -> int:
    try:
        return min(high, max(low, int(float(args.get(name, default)))))
    except (TypeError, ValueError) as error:
        raise ToolError(f"{name} must be a number.") from error


def _need_accounts(conn: sqlite3.Connection) -> None:
    if not list_accounts(conn, hidden=False):
        raise ToolError("There are no accounts yet. The user can connect a bank on the Money page.")


def _overview(_args: Json, setup: Setup) -> Result:
    with closing(connect()) as conn:
        _need_accounts(conn)
        t = insights.totals(conn, setup.abilities.market_data)
        accounts = current_accounts(conn, setup.abilities.market_data, hidden=False)
        this = insights.months(conn, 1)
        pace = insights.pace(conn)
        budgets = insights.budgets(conn)
        notices = insights.notices(conn)
    lines = [
        f"Net worth: {money(t.net_worth, t.currency)} = cash {money(t.cash, t.currency)} + "
        f"investments {money(t.invested, t.currency)} - owed {money(t.owed, t.currency)}",
        "Accounts:",
        *(f"- {a.name} ({a.institution}, {a.kind}): {money(a.balance, a.currency)}"
          for a in accounts),
    ]  # fmt: skip
    if this:
        lines.append(
            f"This month so far: income {money(this[-1].income, t.currency)}, "
            f"spending {money(this[-1].spending, t.currency)}"
        )
    if pace.comparable:
        lines.append(
            f"Spending by this day last month: {money(pace.last_month_same_day, t.currency)}; "
            f"all of last month: {money(pace.last_month, t.currency)}"
        )
    lines += [
        f"Budget {b.category}: {money(b.spent, t.currency)} of {money(b.monthly, t.currency)} spent"
        for b in budgets
    ]
    lines += [f"Notice: {n.text}" for n in notices]
    rows = [[a.name, a.institution, a.kind, a.balance] for a in accounts]
    view = _table("Accounts", ["Account", "Bank", "Type", "Balance"], rows,
                  ["text", "text", "text", "money"])  # fmt: skip
    return Result("\n".join(lines), view)


def _when(moment: str) -> str:
    """A saved time on the user's own clock. A plain date stays as it is."""
    return (
        f"{datetime.fromisoformat(moment).astimezone():%Y-%m-%d %H:%M}" if "T" in moment else moment
    )


def _month_name(month: str) -> str:
    return date.fromisoformat(month + "-01").strftime("%b %Y")


def _spending(args: Json, _setup: Setup) -> Result:
    count = _number(args, "months", 6, 1, 24)
    category = str(args.get("category") or "").strip()
    if category:
        match = next((c for c in CATEGORIES if c.lower() == category.lower()), None)
        if match is None:
            raise ToolError(f"No such category. There are: {', '.join(CATEGORIES)}.")
        category = match
    with closing(connect()) as conn:
        _need_accounts(conn)
        found = insights.months(conn, count)
        currency = insights.totals(conn).currency
    if not found:
        raise ToolError("There are no transactions yet.")
    names = [_month_name(m.month) for m in found]
    notes = [" (incomplete)" if m.partial else "" for m in found]
    whole = [m for m in found if not m.partial]
    if category:
        values = [
            next((c.amount for c in m.categories if c.category == category), 0) for m in found
        ]
        lines = [f"{category} by month:"]
        lines += [
            f"{name}{note}: {money(value, currency)}"
            for name, note, value in zip(names, notes, values, strict=True)
        ]
        full = [v for v, m in zip(values, found, strict=True) if not m.partial]
        if len(full) > 1:
            lines.append(
                f"Average of the {len(full)} full months: {money(sum(full) / len(full), currency)}"
            )
        series = [{"name": category, "values": values}]
        chart = "bar"
    else:
        lines = ["Month | income | spending | biggest categories"]
        for name, note, m in zip(names, notes, found, strict=True):
            top = ", ".join(f"{c.category} {money(c.amount, currency)}" for c in m.categories[:6])
            lines.append(
                f"{name}{note} | {money(m.income, currency)} | {money(m.spending, currency)} | "
                f"{top}"
            )
        totals: dict[str, float] = {}
        for m in found:
            for c in m.categories:
                totals[c.category] = totals.get(c.category, 0) + c.amount
        lines.append(
            f"All {len(found)} months: income {money(sum(m.income for m in found), currency)}, "
            f"spending {money(sum(m.spending for m in found), currency)}"
        )
        if len(whole) > 1:
            income = sum(m.income for m in whole) / len(whole)
            spending = sum(m.spending for m in whole) / len(whole)
            lines.append(
                f"Average of the {len(whole)} full months: income {money(income, currency)}, "
                f"spending {money(spending, currency)}, "
                f"left over {money(income - spending, currency)}"
            )
        ranked = sorted(totals, key=lambda c: -totals[c])
        lines += [f"Total {c}: {money(totals[c], currency)}" for c in ranked]
        kept, rest = ranked[:6], ranked[6:]
        by_month = [{c.category: c.amount for c in m.categories} for m in found]
        series = [{"name": c, "values": [b.get(c, 0) for b in by_month]} for c in kept]
        if rest:
            series.append(
                {"name": "Everything else",
                 "values": [cents(sum(b.get(c, 0) for c in rest)) for b in by_month]}
            )  # fmt: skip
        chart = "stacked"
    if len(found) == 1 and not category:
        series = [{"name": "Spent", "values": [c.amount for c in found[0].categories]}]
        names, chart = [c.category for c in found[0].categories], "bar"
    title = f"{category or 'Spending'} by {'category' if names and len(found) == 1 else 'month'}"
    view = {"type": "chart", "chart": chart, "title": title, "labels": names, "series": series,
            "unit": "money"}  # fmt: skip
    return Result("\n".join(lines), view)


def _recurring(_args: Json, _setup: Setup) -> Result:
    with closing(connect()) as conn:
        _need_accounts(conn)
        found = insights.recurring(conn)
        currency = insights.totals(conn).currency
    if not found:
        return Result("No regular bills or subscriptions found in the saved transactions.")
    rows: list[list[Any]] = [
        [r.merchant, r.category, "once so far" if r.cadence == "once" else r.cadence, r.amount,
         r.monthly, r.next or ""]
        for r in found
    ]  # fmt: skip
    columns = ["Merchant", "Category", "How often", "Amount", "Per month", "Next expected"]
    text = _table_text(columns, rows, 60)
    text += f"\nTotal per month: {money(sum(r.monthly for r in found), currency)}"
    for r in found:
        if r.was is not None:
            text += f"\n{r.merchant} went up from {money(r.was, currency)}"
    units = ["text", "text", "text", "money", "money", "text"]
    return Result(text, _table("Bills and subscriptions", columns, rows, units))


def _query(args: Json, setup: Setup) -> Result:
    sql = str(args.get("sql") or "")
    if not sql.strip():
        raise ToolError("sql is missing.")
    columns, rows, more = query(sql, setup.abilities.market_data)
    units = [_unit(c, rows, i) for i, c in enumerate(columns)]
    view = _table(str(args.get("title") or "Result"), columns, rows, units)
    view["sql"] = sql
    return Result(_table_text(columns, rows, setup.rows, more), view if rows else None)


def _chart(args: Json, setup: Setup) -> Result:
    kind = str(args.get("kind") or "bar")
    if kind not in ("bar", "line", "stacked"):
        raise ToolError("kind must be bar, line or stacked.")
    sql = str(args.get("sql") or "")
    columns, rows, _ = query(sql, setup.abilities.market_data)
    if not rows:
        raise ToolError("That query found nothing to draw.")
    if len(columns) < 2:
        raise ToolError("The query needs a label column first and then one or more number columns.")
    # Label, group, number: turn the groups into series.
    if len(columns) == 3 and all(isinstance(r[1], str) for r in rows):
        labels = list(dict.fromkeys(str(r[0]) for r in rows))
        groups = list(dict.fromkeys(str(r[1]) for r in rows))
        table = {(str(r[0]), str(r[1])): r[2] or 0 for r in rows}
        series = [{"name": g, "values": [table.get((n, g), 0) for n in labels]} for g in groups]
    else:
        labels = [str(r[0]) for r in rows]
        series = [
            {"name": name, "values": [r[i] or 0 for r in rows]}
            for i, name in enumerate(columns)
            if i and all(isinstance(r[i], int | float | None) for r in rows)
        ]
    if not series:
        raise ToolError("Every column after the first must be a number.")
    if len(series) > 8:
        raise ToolError("At most 8 lines or bars per label. Group the rest together.")
    if kind == "line" and len(labels) == 1:
        raise ToolError(f"There is only one point, {labels[0]}, so there is no line to draw yet.")
    if len(labels) > 400:
        raise ToolError("That is too many points. Group by week or month.")
    view = {
        "type": "chart",
        "chart": kind,
        "title": str(args.get("title") or "Chart"),
        "labels": labels,
        "series": series,
        "unit": _unit(columns[-1], rows, len(columns) - 1),
        "sql": sql,
    }
    return Result("The chart is on screen. Its data:\n" + _table_text(columns, rows, setup.rows),
                  view)  # fmt: skip


def _percent(value: float | None) -> str:
    return "unknown" if value is None else f"{value * 100:.1f}%"


def _portfolio(_args: Json, setup: Setup) -> Result:
    with closing(connect()) as conn:
        p = portfolio.portfolio(conn, setup.abilities.market_data)
        past = portfolio.performance(conn, None) if setup.abilities.market_data else None
    if not p.positions:
        raise ToolError("There are no investments yet.")
    c = p.currency
    lines = [f"Portfolio value: {money(p.value, c)} ({p.prices} prices, {_when(p.as_of or '')})"]
    if p.gain is not None and p.cost is not None:
        lines.append(
            f"Unrealized gain: {money(p.gain, c)} ({_percent(p.gain_rate)}) on "
            f"{money(p.cost, c)} of cost, known for {_percent(p.cost_coverage)} of holdings"
        )
    if p.day_change is not None:
        lines.append(f"Today: {money(p.day_change, c)} ({_percent(p.day_rate)})")
    lines.append(
        f"Largest position: {_percent(p.top_weight)}; top five: {_percent(p.top_five_weight)}"
    )
    lines.append("By type: " + ", ".join(f"{s.name} {_percent(s.weight)}" for s in p.by_kind))
    if p.by_sector:
        lines.append(
            "Single stocks by sector: "
            + ", ".join(f"{s.name} {_percent(s.weight)}" for s in p.by_sector)
        )
    if past and len(past.portfolio) > 1:
        lines.append(
            f"Actual return since {past.since}: {_percent(past.change)}, S&P 500 over the same "
            f"days {_percent(past.benchmark_change)}. There is no record of what was held "
            f"before {past.since}."
        )
        risk = [f"worst drop {_percent(past.worst_drop)}"]
        if past.volatility is not None:
            risk.append(f"yearly volatility {_percent(past.volatility)}")
        if past.beta is not None:
            risk.append(f"beta {past.beta:.2f}")
        lines.append(f"Risk over those {past.days} trading days: " + ", ".join(risk))
    elif past:
        lines.append(f"Performance has only been recorded since {past.since}, too short to show.")
    lines.append("symbol | name | shares | price | value | weight | cost | gain | gain %")
    for x in p.positions[: setup.rows]:
        lines.append(
            f"{x.symbol or '-'} | {x.name} | {x.shares:g} | {_cell(x.price)} | {x.value:.2f} | "
            f"{_percent(x.weight)} | {_cell(x.cost)} | {_cell(x.gain)} | {_percent(x.gain_rate)}"
        )
    rows: list[list[Any]] = [
        [x.symbol, x.name, x.value, x.weight * 100, x.gain,
         x.gain_rate * 100 if x.gain_rate is not None else None]
        for x in p.positions
    ]  # fmt: skip
    view = _table("Holdings", ["Symbol", "Name", "Value", "Weight", "Gain", "Gain %"], rows,
                  ["text", "text", "money", "percent", "money", "percent"])  # fmt: skip
    return Result("\n".join(lines), view)


def _calculate(args: Json, _setup: Setup) -> Result:
    expression = str(args.get("expression") or "")
    try:
        value = calculate(expression)
    except CalcError as error:
        raise ToolError(str(error)) from error
    shown = f"{value:.10g}"
    return Result(f"{expression} = {shown}", {"type": "calc", "text": f"{expression} = {shown}"})


def _python(args: Json, _setup: Setup) -> Result:
    code = str(args.get("code") or "")
    if not code.strip():
        raise ToolError("code is missing.")
    done = sandbox.run_python(code)
    view = {"type": "code", "code": code, "output": done.output}
    if not done.ok:
        raise ToolError(done.output)
    return Result(done.output, view)


def _symbols(args: Json) -> list[str]:
    raw: Any = args.get("symbols") or args.get("symbol") or ""
    items: list[Any] = raw if isinstance(raw, list) else str(raw).replace(",", " ").split()  # pyright: ignore[reportUnknownVariableType]
    found = [market.yahoo_symbol(str(s)) for s in items][:10]
    if not found:
        raise ToolError("symbols is missing.")
    return found


def _quote(args: Json, _setup: Setup) -> Result:
    symbols = _symbols(args)
    with closing(connect()) as conn:
        found = market.quotes(conn, symbols)
    missing = [s for s in symbols if s not in found]
    if not found:
        raise ToolError(f"No price found for {', '.join(missing)}. Check the ticker symbol.")
    rows: list[list[Any]] = []
    lines: list[str] = []
    for q in found.values():
        change = q.price / q.previous_close - 1 if q.previous_close else None
        rows.append([q.symbol, q.name, q.price, change * 100 if change is not None else None])
        lines.append(
            f"{q.symbol} {q.name}: {money(q.price, q.currency)}, today {_percent(change)}, "
            f"{q.kind}{', ' + q.sector if q.sector else ''} (Yahoo Finance, {_when(q.fetched_at)})"
        )
    if missing:
        lines.append(f"Not found: {', '.join(missing)}")
    view = _table("Prices", ["Symbol", "Name", "Price", "Today"], rows,
                  ["text", "text", "money", "percent"])  # fmt: skip
    return Result("\n".join(lines), view)


def _price_history(args: Json, _setup: Setup) -> Result:
    symbols = _symbols(args)[:6]
    period = str(args.get("period") or "1y").lower()
    if period not in market.RANGES:
        raise ToolError(f"period must be one of {', '.join(market.RANGES)}.")
    with closing(connect()) as conn:
        found = market.history(conn, symbols, market.RANGES[period])
    if not found:
        raise ToolError(f"No price history found for {', '.join(symbols)}.")
    traded = [{day for day, _ in points} for points in found.values()]
    dates = sorted(day for day in traded[0] if all(day in days for days in traded))
    step = max(1, len(dates) // 260)
    dates = sorted({*dates[::step], *dates[-1:]})
    lines: list[str] = []
    series: list[Json] = []
    for symbol, points in found.items():
        closes = dict(points)
        values = [closes[d] for d in dates]
        low, high = min(points, key=lambda p: p[1]), max(points, key=lambda p: p[1])
        lines.append(
            f"{symbol}: {values[0]:.2f} on {dates[0]} to {values[-1]:.2f} on {dates[-1]}, "
            f"{_percent(values[-1] / values[0] - 1)} with dividends; low {low[1]:.2f} on {low[0]}, "
            f"high {high[1]:.2f} on {high[0]}"
        )
        many = len(found) > 1
        series.append(
            {
                "name": symbol,
                "values": [
                    round((v / values[0] - 1) * 100, 2) if many else round(v, 2) for v in values
                ],
            }
        )
    view = {"type": "chart", "chart": "line", "title": f"{', '.join(found)} over {period}",
            "labels": dates, "series": series,
            "unit": "percent" if len(found) > 1 else "money"}  # fmt: skip
    return Result("\n".join(lines), view)


def _financials(args: Json, _setup: Setup) -> Result:
    symbol = _symbols(args)[0]
    try:
        f = market.financials(symbol, str(args.get("period")) == "quarterly")
    except market.MarketError as error:
        raise ToolError(str(error)) from error
    lines = [f"{f.name} ({f.symbol}), {f.currency}, from Yahoo Finance",
             "period ending | " + " | ".join(f.periods)]  # fmt: skip
    for name, values in f.rows:
        shown = [
            "" if v is None else f"{v:,.2f}" if abs(v) < 1000 else f"{v / 1e6:,.0f}M"
            for v in values
        ]
        lines.append(f"{name} | " + " | ".join(shown))
    lines += [f"{name}: {value:,.2f}" for name, value in f.facts.items()]
    rows: list[list[Any]] = [[name, *values] for name, values in f.rows]
    view = _table(f"{f.name}", ["", *f.periods], rows, ["text", *["big"] * len(f.periods)])
    return Result("\n".join(lines), view)


def _text(value: str) -> Json:
    return {"type": "string", "description": value}


OWN = [
    Tool(
        "get_overview",
        "Net worth, every account balance, this month's income and spending, budgets and notices.",
        {},
        _overview,
        lambda _: "Looking at your accounts",
    ),
    Tool(
        "get_spending",
        "Income and spending by month and category, with a chart. Transfers are left out.",
        {
            "months": {"type": "integer", "description": "How many months back, this one included"},
            "category": _text("Only this category, for example Dining"),
        },
        _spending,
        lambda a: f"Adding up {a.get('category') or 'spending'} by month",
    ),
    Tool(
        "get_recurring",
        "Regular bills and subscriptions, what each costs a month and when it is due next.",
        {},
        _recurring,
        lambda _: "Finding bills and subscriptions",
    ),
    Tool(
        "get_portfolio",
        "Investments: value, holdings, weights, cost, gains and how concentrated they are.",
        {},
        _portfolio,
        lambda _: "Looking at your investments",
    ),
    Tool(
        "query_data",
        "Run one SQL SELECT over the money tables, for anything the other tools don't cover.",
        {"sql": _text("A SQLite SELECT statement"), "title": _text("A short name for the result")},
        _query,
        lambda a: f"Looking up {str(a.get('title') or 'your data')}",
        ("sql",),
    ),
    Tool(
        "show_chart",
        "Draw a chart from a SQL SELECT over the money tables.",
        {
            "sql": _text("First column: label. Then number columns, or a series name and a number"),
            "kind": {"type": "string", "enum": ["bar", "line", "stacked"]},
            "title": _text("The chart's title"),
        },
        _chart,
        lambda a: f"Drawing {str(a.get('title') or 'a chart')}",
        ("sql", "kind", "title"),
    ),
    Tool(
        "calculate",
        "Work out one expression exactly. Has + - * / **, sum, average, min, max, round, "
        "pmt(rate, periods, present), fv(rate, periods, payment, present), "
        "pv(rate, periods, payment), nper(rate, payment, present) for how many payments clear a "
        "loan, interest(rate, payment, present) for all its interest, npv(rate, [flows]), "
        "irr([flows]), cagr(start, end, years), pct_change(old, new). Rates are per period: "
        "0.06/12 for 6% a year paid monthly.",
        {"expression": _text("For example (4200 - 3650) / 3650")},
        _calculate,
        lambda a: f"Working out {str(a.get('expression') or '')[:60]}",
        ("expression",),
    ),
]
PYTHON = Tool(
    "run_python",
    "Run a short Python program for longer calculations such as a simulation. For loans use "
    "calculate. Standard library only, no files, no internet. Print the result.",
    {"code": _text("The program")},
    _python,
    lambda _: "Running a calculation",
    ("code",),
)
MARKET = [
    Tool(
        "get_quote",
        "Current price and today's change for stocks, ETFs, funds or crypto.",
        {"symbols": _text("Ticker symbols, for example AAPL, VTI")},
        _quote,
        lambda a: f"Checking the price of {a.get('symbols') or a.get('symbol') or ''}",
        ("symbols",),
    ),
    Tool(
        "get_price_history",
        "Past prices with a chart. With several symbols it compares their growth.",
        {
            "symbols": _text("Ticker symbols, for example AAPL, SPY"),
            "period": {"type": "string", "enum": list(market.RANGES)},
        },
        _price_history,
        lambda a: f"Getting past prices of {a.get('symbols') or a.get('symbol') or ''}",
        ("symbols",),
    ),
    Tool(
        "get_financials",
        "A company's revenue, profit, cash flow, debt and valuation ratios.",
        {
            "symbol": _text("Ticker symbol"),
            "period": {"type": "string", "enum": ["annual", "quarterly"]},
        },
        _financials,
        lambda a: f"Reading {a.get('symbol') or 'the company'}'s financials",
        ("symbol",),
    ),
]


def available(abilities: Abilities) -> dict[str, Tool]:
    """The tools the current settings allow."""
    tools = [*OWN]
    if abilities.code_tool:
        tools.append(PYTHON)
    if abilities.market_data:
        tools += MARKET
    return {tool.name: tool for tool in tools}


def compact(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"), default=str)
