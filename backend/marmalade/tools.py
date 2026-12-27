# SPDX-License-Identifier: AGPL-3.0-or-later
"""What the assistant can look up and work out: on the web in any chat, and in Finance mode also in
the user's own accounts and on the market.

Every tool answers with text for the model and, where it helps, a table or chart for the screen.
Charts are always drawn from the looked-up rows, never from numbers the model typed.
"""

import json
import re
import sqlite3
import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from dataclasses import dataclass, field
from datetime import date, datetime
from statistics import fmean
from typing import Any, cast

import sqlcipher3  # pyright: ignore[reportMissingTypeStubs]

from marmalade import files, library, sandbox, websearch
from marmalade.calc import CalcError, calculate
from marmalade.db import DatabaseError, connect
from marmalade.money import calendar, insights, market, portfolio, valuation
from marmalade.money.accounts import list_accounts, today
from marmalade.money.categories import CATEGORIES
from marmalade.money.insights import NOT_SPENDING_SQL, cents, money
from marmalade.money.worth import current_accounts, live_prices
from marmalade.plan import Abilities

Json = dict[str, Any]
cipher: Any = sqlcipher3
SHOWN_ROWS = 500  # on screen
QUERY_SECONDS = 5.0
QUESTIONS = 8  # that can be researched at once


class ToolError(Exception):
    """The tool could not do it. The message tells the model what to change."""


@dataclass
class Result:
    text: str  # for the model. Its own words aren't repeated: every figure here was looked up
    view: Json | None = None  # for the screen


@dataclass
class Setup:
    """What the tools may use right now."""

    abilities: Abilities
    rows: int = 40  # how many rows of a table the model gets to read
    room: int = 8000  # how many characters of a result it gets to read
    web: list[websearch.Service] = field(default_factory=list[websearch.Service])
    # The only addresses it may open: what the user wrote and what a search or page showed. One it
    # makes up itself could carry something about the user to somebody else's website.
    seen: set[str] = field(default_factory=set[str])
    library: str | None = field(default=None, repr=False)  # the key to the finance library
    project: str | None = None  # whose files it may read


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
    wanted = str(args.get("month") or "").strip()
    last_day = None
    if wanted:
        try:
            first = date.fromisoformat(f"{wanted}-01")
        except ValueError:
            raise ToolError("Give the month as YYYY-MM.") from None
        last_day, count = min(insights.month_end(first), today()), 1
    with closing(connect()) as conn:
        _need_accounts(conn)
        found = insights.months(conn, count, last_day)
        currency = insights.totals(conn).currency
    if wanted:
        found = [m for m in found if m.month == wanted]
    if not found:
        raise ToolError(f"There are no transactions {f'for {wanted}' if wanted else 'yet'}.")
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
        lines = ["Month | income | spending | spending by category"]
        for name, note, m in zip(names, notes, found, strict=True):
            top = ", ".join(f"{c.category} {money(c.amount, currency)}" for c in m.categories)
            lines.append(
                f"{name}{note} | {money(m.income, currency)} | {money(m.spending, currency)} | "
                f"{top}"
            )
        totals: dict[str, float] = {}
        for m in found:
            for c in m.categories:
                totals[c.category] = totals.get(c.category, 0) + c.amount
        ranked = sorted(totals, key=lambda c: -totals[c])
        # A sum over several months is easily taken for one of them, so it says what it is.
        if len(found) > 1:
            each = ", ".join(f"{c} {money(totals[c], currency)}" for c in ranked)
            lines.append(
                f"{len(found)} months added together, {names[0]} to {names[-1]} (not any one "
                f"month): income {money(sum(m.income for m in found), currency)}, spending "
                f"{money(sum(m.spending for m in found), currency)}; {each}"
            )
        if len(whole) > 1:
            income = sum(m.income for m in whole) / len(whole)
            spending = sum(m.spending for m in whole) / len(whole)
            lines.append(
                f"Average of the {len(whole)} full months: income {money(income, currency)}, "
                f"spending {money(spending, currency)}, "
                f"left over {money(income - spending, currency)}"
            )
        kept, rest = ranked[:6], ranked[6:]
        by_month = [{c.category: c.amount for c in m.categories} for m in found]
        series = [{"name": c, "values": [b.get(c, 0) for b in by_month]} for c in kept]
        if rest:
            series.append(
                {"name": "Everything else",
                 "values": [cents(sum(b.get(c, 0) for c in rest)) for b in by_month]}
            )  # fmt: skip
        chart = "stacked"
    title = f"{category or 'Spending'} by month"
    if len(found) == 1 and not category:
        title = f"Spending in {names[0]}"
        series = [{"name": "Spent", "values": [c.amount for c in found[0].categories]}]
        names, chart = [c.category for c in found[0].categories], "bar"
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

    def often(r: insights.Recurring) -> str:
        if r.quiet:
            return f"looks stopped, last paid {r.last}, not in the total"
        return "once so far" if r.cadence == "once" else r.cadence

    rows: list[list[Any]] = [
        [r.merchant, r.category, often(r), r.amount, r.monthly, r.next or ""] for r in found
    ]
    columns = ["Merchant", "Category", "How often", "Amount", "Per month", "Next expected"]
    text = _table_text(columns, rows, 60)
    text += f"\nTotal per month: {money(sum(r.monthly for r in found), currency)}"
    text += (
        "\nAmount is what the user's Recurring page shows. Per month is that amount, converted "
        "for how often it is paid."
    )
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
    return Result(f"= {shown}", {"type": "calc", "text": f"{expression} = {shown}"})


def _python(args: Json, _setup: Setup) -> Result:
    code = str(args.get("code") or "")
    if not code.strip():
        raise ToolError("code is missing.")
    done = sandbox.run_python(code)
    view = {"type": "code", "code": code, "output": done.output}
    if not done.ok:
        raise ToolError(done.output)
    return Result(done.output, view)


SYMBOLS = 10  # at once


def _symbols(args: Json, name: str = "symbols", most: int = SYMBOLS) -> list[str]:
    """The ticker symbols in an argument, whether it is a list, plain text or a list as text."""
    raw = str(args.get(name) or args.get("symbol") or "")
    written = re.findall(r"[^\s,;|()\[\]{}\"'`]+", raw)
    found = list(dict.fromkeys(market.yahoo_symbol(s) for s in written))
    if not found:
        raise ToolError(f"{name} is missing.")
    if len(found) > most:
        raise ToolError(f"That is {len(found)} symbols. Give at most {most} at once.")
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
            f"{q.kind}{', ' + q.sector if q.sector else ''} ({q.source}, {_when(q.fetched_at)})"
        )
    if missing:
        lines.append(f"Not found: {', '.join(missing)}")
    view = _table("Prices", ["Symbol", "Name", "Price", "Today"], rows,
                  ["text", "text", "money", "percent"])  # fmt: skip
    return Result("\n".join(lines), view)


def _price_history(args: Json, _setup: Setup) -> Result:
    symbols = _symbols(args, most=6)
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
    title = f"{', '.join(found)}, last {market.SPOKEN[period]}"
    view = {"type": "chart", "chart": "line", "title": title,
            "labels": dates, "series": series,
            "unit": "percent" if len(found) > 1 else "money"}  # fmt: skip
    return Result("\n".join(lines), view)


def _return_history(args: Json, _setup: Setup) -> Result:
    since = str(args.get("since") or "").strip()
    try:
        days = max(1, (today() - date.fromisoformat(since)).days) if since else None
    except ValueError:
        raise ToolError("Give since as YYYY-MM-DD.") from None
    with closing(connect()) as conn:
        found = portfolio.performance(conn, days)
    if found is None:
        raise ToolError("There is no record of the user's investments or their prices yet.")
    if len(found.portfolio) < 2:
        raise ToolError(f"Performance has only been recorded since {found.since}, too short.")
    gap = abs(found.change - found.benchmark_change) * 100
    lines = [
        f"The chart is on screen. {found.portfolio[0].date} to {found.portfolio[-1].date}: the "
        f"user {_percent(found.change)}, S&P 500 {_percent(found.benchmark_change)}, "
        f"{gap:.1f} percentage points apart. The record starts on {found.since}. Money put in or "
        "taken out doesn't count as a gain or a loss.",
        "Each month's own return:",
        "month | user | S&P 500",
    ]
    ends = {p.date[:7]: (p, q) for p, q in zip(found.portfolio, found.benchmark, strict=True)}
    before = (found.portfolio[0], found.benchmark[0])
    for month, end in ends.items():
        if end == before:
            continue  # only the day it starts from
        own = [
            _percent((100 + now.value) / (100 + then.value) - 1)
            for now, then in zip(end, before, strict=True)
        ]
        lines.append(f"{month} | {' | '.join(own)}")
        before = end
    series = [("You", found.portfolio), ("S&P 500", found.benchmark)]
    view = {"type": "chart", "chart": "line", "title": "Your return and the S&P 500",
            "labels": [p.date for p in found.portfolio],
            "series": [{"name": n, "values": [p.value for p in points]} for n, points in series],
            "unit": "percent"}  # fmt: skip
    return Result("\n".join(lines), view)


def _dividends(args: Json, _setup: Setup) -> Result:
    symbols = _symbols(args)
    this_year = today().year
    years = list(range(this_year - _number(args, "years", 5, 1, 20), this_year + 1))
    lines = [f"Dividends per share, by calendar year. {this_year} is only up to today."]
    rows: list[list[Any]] = []
    for symbol in symbols:
        try:
            paid = market.dividends(symbol)
        except market.MarketError as error:
            raise ToolError(str(error)) from error
        if not paid:
            lines.append(f"{symbol}: no dividends on record")
            continue
        totals: list[float | None] = []
        parts: list[str] = []
        for year in years:
            amounts = [v for day, v in paid if day.startswith(f"{year}-")]
            totals.append(round(sum(amounts), 4) if amounts else None)
            times = f"{len(amounts)} payment{'s' * (len(amounts) != 1)}"
            parts.append(f"{year}: {sum(amounts):.4f} ({times})")
        day, last = paid[-1]
        lines.append(f"{symbol}: {'; '.join(parts)}. Last paid {last:.4f} on {day}")
        rows.append([symbol, *totals])
    view = _table("Dividends per share", ["Symbol", *map(str, years)], rows,
                  ["text", *["money"] * len(years)])  # fmt: skip
    return Result("\n".join(lines), view if rows else None)


def _financials(args: Json, _setup: Setup) -> Result:
    symbol = _symbols(args)[0]
    try:
        f = market.financials(symbol, str(args.get("period")) == "quarterly")
    except market.MarketError as error:
        raise ToolError(str(error)) from error
    lines = [f"{f.name} ({f.symbol}), {f.currency}, from Yahoo Finance, which has no more than "
             f"these {len(f.periods)} periods",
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


def _all_details(symbols: list[str]) -> tuple[list[market.Details], list[str]]:
    """What there is on each, and the ones there is nothing on."""

    def look(symbol: str) -> market.Details | None:
        try:
            return market.details(symbol)
        except market.MarketError:
            return None

    with ThreadPoolExecutor(5) as pool:
        found = list(zip(symbols, pool.map(look, symbols), strict=True))
    return [d for _, d in found if d], [symbol for symbol, d in found if d is None]


COMPARABLE = (
    "P/E, last 12 months", "P/E, next 12 months", "Price to book", "Return on equity",
    "EV/EBITDA", "Dividend yield", "Profit margin",
)  # fmt: skip


def _comparable(found: list[market.Details]) -> dict[str, list[market.Fact]]:
    """Each measure that companies are compared by, for the ones that have it."""
    facts = [f for d in found if d.kind == "stock" for f in [*d.facts, *d.more]]
    return {name: [f for f in facts if f.name == name] for name in COMPARABLE}


def _averages(found: list[market.Details]) -> list[str]:
    """The averages of several companies, and without the first, which is often the one that the
    others are compared with."""
    others = _comparable(found[1:])
    lines: list[str] = []
    for name, facts in _comparable(found).items():
        everyone = [f.value for f in facts if isinstance(f.value, float)]
        rest = [f.value for f in others[name] if isinstance(f.value, float)]
        if len(rest) > 1:
            unit = "%" if facts[0].unit == "percent" else ""
            lines.append(
                f"{name}: without {found[0].symbol} {fmean(rest):.2f}{unit}, "
                f"with it {fmean(everyone):.2f}{unit}"
            )
    return ["\n".join(["Averages:", *lines])] if lines else []


def _rates(args: Json, name: str, needed: str = "") -> list[float]:
    """Percentages for a low, a middle and a high case, as fractions."""
    given = [float(n) for n in re.findall(r"-?\d+(?:\.\d+)?", str(args.get(name) or ""))]
    if not given and needed:
        raise ToolError(f"{name} is missing. {needed}")
    if len(given) not in (1, 3):
        raise ToolError(f"Give {name} as one percentage, or three: low, middle and high case.")
    return [n / 100 for n in (given * 3 if len(given) == 1 else given)]


Way = tuple[str, str, float]  # what it is called, what it is based on, and a share's worth
CASES = ("Low case", "Middle case", "High case")
AS_NOW = "If its return stays as it is"


def _modelled(args: Json, b: market.Basis) -> tuple[str, list[Way]]:
    """What a share is worth by the model that fits the company, in each case."""
    discounts = _rates(args, "discount_rate", "It is the yearly return shareholders require.")
    settled = _rates(args, "long_growth", "It is the yearly growth after the first five years.")
    if b.lends:
        chosen = _rates(
            args, "return_on_equity", "A bank or insurer is valued by what it earns on its equity."
        )
        if not b.book:
            raise ToolError(f"Yahoo Finance has no book value for {b.name}.")
        about = (
            f"Model for a bank or insurer: book value of {money(b.book, b.currency)} a share plus "
            f"what it earns above the required return, paying out {_percent(b.paid_out)} of it."
        )
    else:
        chosen = _rates(args, "growth", "It is the yearly growth of free cash flow for five years.")
        if not b.cash_flow or b.cash_flow < 0 or not b.shares:
            raise ToolError(
                f"{b.name} has no positive free cash flow to value it by. Compare it with "
                "similar companies through get_details and say that a cash flow model doesn't fit."
            )
        about = (
            f"Model: later free cash flow in today's money, from {money(b.cash_flow, b.currency)} "
            f"over the last 12 months, less net debt of {money(b.net_debt, b.currency)}, over "
            f"{b.shares:,.0f} shares."
        )
    cases: list[tuple[str, float, float, float]] = list(
        zip(CASES, chosen, discounts, settled, strict=True)
    )
    if b.lends and b.returns is not None:
        about += (
            f" It earns {_percent(b.returns)} on its equity now. Give a reason for a case above it."
        )
        cases.insert(0, (AS_NOW, b.returns, discounts[1], settled[1]))
    ways: list[Way] = []
    for case, rate, discount, growth in cases:
        try:
            if b.lends:
                what = "return on equity"
                worth = valuation.from_returns(b.book or 0, rate, b.paid_out, discount, growth)
            else:
                what = "growth for five years"
                worth = valuation.from_cash(
                    b.cash_flow or 0, rate, discount, growth, b.net_debt, b.shares or 1
                )
        except valuation.ValuationError as error:
            raise ToolError(str(error)) from error
        basis = f"{_percent(rate)} {what}, {_percent(growth)} later, {_percent(discount)} required"
        ways.append((case, basis, worth))
    return about, ways


def _by_peers(symbols: list[str], b: market.Basis) -> tuple[str, list[Way]]:
    """What a share is worth at the average multiples of similar companies."""
    found, missing = _all_details(symbols)
    measures = _comparable(found)
    ways: list[Way] = []
    for name, what, amount in (
        ("P/E, next 12 months", "expected earnings", b.expected),
        ("P/E, last 12 months", "earnings", b.earned),
        ("Price to book", "book value", b.book if b.lends else None),
    ):
        values = [f.value for f in measures[name] if isinstance(f.value, float)]
        if amount and amount > 0 and values:
            multiple = fmean(values)
            basis = f"Peers' average of {multiple:.2f} times {what} of {money(amount, b.currency)}"
            ways.append((name, basis, multiple * amount))
    about = f"Peers: {', '.join(d.symbol for d in found) or 'none found'}."
    return about + (f" Not found: {', '.join(missing)}." if missing else ""), ways


def _value(args: Json, _setup: Setup) -> Result:
    symbol = _symbols(args, "symbol")[0]
    try:
        b = market.basis(symbol)
    except market.MarketError as error:
        raise ToolError(str(error)) from error
    about, ways = _modelled(args, b)
    notes = [about]
    if args.get("peers"):
        about, more = _by_peers([s for s in _symbols(args, "peers") if s != symbol], b)
        notes.append(about)
        ways += more
    rows = [(way, basis, round(w, 2), round((w / b.price - 1) * 100, 1)) for way, basis, w in ways]
    lines = [f"{b.name} ({symbol}) is at {money(b.price, b.currency)}. A share may be worth:"]
    lines += [
        f"{way}: {money(w, b.currency)}, {off:+.1f}% ({basis})" for way, basis, w, off in rows
    ]
    notes.append("The rates are your own assumptions: say so. This table is on the user's screen.")
    view = _table(f"What a share of {symbol} may be worth",
                  ["Way", "Based on", "Worth", "Against the price"], [list(r) for r in rows],
                  ["text", "text", "money", "percent"])  # fmt: skip
    return Result("\n".join([*lines, *notes]), view)


def _details(args: Json, _setup: Setup) -> Result:
    symbols = _symbols(args)
    found, missing = _all_details(symbols)
    texts = _averages(found)
    rows: list[list[Any]] = []
    for d in found:
        facts = [(f.name, market.fact_text(f, d.currency)) for f in [*d.facts, *d.more]]
        if d.growth:
            facts += [
                (f"{r.name}, growth over a year before, {span} to {end}", f"{rate:+.1%}")
                for r in d.growth.rows
                for span, end, rate in (
                    ("quarter", d.growth.quarter, r.quarter), ("year", d.growth.year, r.year)
                )
                if rate is not None
            ]  # fmt: skip
        head = f"{d.symbol} {d.name}: {d.kind}{', ' + d.industry if d.industry else ''}"
        lines = [f"{head} ({d.source}, {_when(d.fetched_at)})"]
        lines += [f"{name}: {shown}" for name, shown in facts]
        texts.append("\n".join([*lines, d.about[: 600 // len(found)]]).strip())
        rows += [[d.symbol, name, shown] for name, shown in facts]
    if not found:
        raise ToolError(f"Nothing found for {', '.join(missing)}. Check the ticker symbol.")
    if missing:
        texts.append(f"Not found: {', '.join(missing)}")
    view = _table("Details", ["Symbol", "", "Value"], rows, ["text", "text", "text"])
    return Result("\n\n".join(texts), view)


def _events(args: Json, _setup: Setup) -> Result:
    country = str(args.get("currency") or "").strip().upper()
    try:
        found = calendar.this_week()
    except calendar.CalendarError as error:
        raise ToolError(str(error)) from error
    shown = [e for e in found if e.impact != "Low" and (not country or e.currency == country)]
    if not shown:
        raise ToolError(
            f"Nothing important this week for {country or 'any country'}. There are events for: "
            f"{', '.join(sorted({e.currency for e in found}))}."
        )
    columns = ["When", "Currency", "Event", "Importance", "Forecast", "Previous"]
    rows: list[list[Any]] = [
        [_when(e.at), e.currency, e.title, e.impact, e.forecast, e.previous] for e in shown
    ]
    text = f"This week's economic events (Forex Factory), in the user's time. Now: {_when_now()}\n"
    text += _table_text(columns, rows, 80)
    return Result(text, _table("This week's events", columns, rows, ["text"] * len(columns)))


def _when_now() -> str:
    return f"{datetime.now():%Y-%m-%d %H:%M}"


# --- The web ---


def _links(found: list[websearch.Found], by: str) -> Json:
    items = [{"title": f.title or f.url, "url": f.url, "date": f.date} for f in found]
    return {"type": "links", "items": items, "by": by}


def _part_size(setup: Setup) -> int:
    return max(1000, int(setup.room * 0.9))


def _part(text: str, args: Json, setup: Setup) -> tuple[str, str]:
    """As much of a long text as the model has room for, and where it is in the whole."""
    size = _part_size(setup)
    count = max(1, -(-len(text) // size))
    part = _number(args, "part", 1, 1, count)
    where = f"part {part} of {count}" if count > 1 else ""
    return text[(part - 1) * size : part * size], where


def _search_web(args: Json, setup: Setup) -> Result:
    query = str(args.get("query") or "").strip()
    try:
        found, service = websearch.search(setup.web, query)
    except websearch.SearchProblem as problem:
        raise ToolError(str(problem)) from problem
    each = max(300, setup.room // len(found) - 200)
    lines = [f"Web results, through {service.name}:"]
    for number, f in enumerate(found, 1):
        lines += [f"{number}. {f.title}{f' ({f.date})' if f.date else ''}", f.url]
        lines += [f.text.strip()[:each], ""]
    setup.seen |= websearch.links("\n".join(lines))
    return Result("\n".join(lines).strip(), _links(found, service.name))


def _read_page(args: Json, setup: Setup) -> Result:
    url = str(args.get("url") or "").strip().strip("<>")
    if url not in setup.seen:
        raise ToolError(
            "Only addresses from a search, from a page you read or from the user can be opened, "
            "written exactly as they were given. Use search_web to find the page."
        )
    try:
        page, by = websearch.read(setup.web, url)
    except websearch.SearchProblem as problem:
        raise ToolError(str(problem)) from problem
    text, where = _part(page.text, args, setup)
    setup.seen |= websearch.links(text)
    head = f"{page.title or url}{f', {where}' if where else ''}\n{url}\n\n"
    return Result(head + text, _links([websearch.Found(page.title, url)], by))


# --- The files of a project ---


def _read_file(args: Json, setup: Setup) -> Result:
    name = str(args.get("file") or "")
    with closing(connect()) as conn:
        text = files.text_of(conn, setup.project or "", name)
        there = [file.name for file in files.listed(conn, setup.project or "")]
    if text is None:
        raise ToolError(f"There is no file called {name}. There are: {', '.join(there)}")
    shown, where = _part(text, args, setup)
    setup.seen |= websearch.links(shown)
    return Result(f"{name}{f', {where}' if where else ''}\n\n{shown}")


def _search_files(args: Json, setup: Setup) -> Result:
    words = str(args.get("words") or "")
    with closing(connect()) as conn:
        found = files.search(conn, setup.project or "", words)
    if not found:
        raise ToolError("None of the files have those words. Try others, or use read_file.")
    pieces: list[str] = []
    left = setup.room
    for passage in found:
        part = passage.start // _part_size(setup) + 1
        piece = f"{passage.file}, part {part}:\n{passage.text.strip()}"
        left -= len(piece)
        if pieces and left < 0:
            break
        pieces.append(piece)
    text = "\n\n---\n\n".join(pieces)
    setup.seen |= websearch.links(text)
    return Result(text)


# --- The finance library ---


def _find_data(args: Json, setup: Setup) -> Result:
    try:
        offers = library.find(setup.library or "", str(args.get("need") or ""))
    except websearch.SearchProblem as problem:
        raise ToolError(str(problem)) from problem
    if not offers:
        raise ToolError("Nothing in the library fits that. Say it another way.")
    each = max(400, setup.room // len(offers) - 50)
    lines: list[str] = []
    rows: list[list[Any]] = []
    for offer in offers:
        name = f"{offer['provider']}/{offer['capability']}"
        about = str(offer.get("description") or "")
        needs = compact(offer.get("options") or [])
        lines.append(f"{name} ({library.price(offer)}): {about[:300]}\noptions: {needs}"[:each])
        rows.append([str(offer.get("name") or name), offer["provider"], library.price(offer)])
    lines.append("Use the cheapest one that answers the question.")
    view = _table("Sources found", ["Source", "From", "Price"], rows, ["text"] * 3)
    return Result("\n\n".join(lines), view)


def _get_data(args: Json, setup: Setup) -> Result:
    provider, _, capability = str(args.get("source") or "").strip().strip("/").partition("/")
    options: Any = args.get("options") or {}
    if isinstance(options, str):
        try:
            options = json.loads(options)
        except ValueError as error:
            raise ToolError("options must be an object.") from error
    if not capability or not isinstance(options, dict):
        raise ToolError("Give source as provider/capability, and options as an object.")
    try:
        text, cost = library.fetch(setup.library or "", provider, capability, cast(Json, options))
    except websearch.SearchProblem as problem:
        raise ToolError(str(problem)) from problem
    shown, where = _part(text, args, setup)
    setup.seen |= websearch.links(shown)
    paid = f"{cost:g} Firecrawl credits" if cost else "no credits"
    head = f"{provider}/{capability}{f', {where}' if where else ''} (used {paid})\n"
    return Result(head + shown, {"type": "calc", "text": f"{provider}/{capability}, used {paid}"})


def _research(args: Json, _setup: Setup) -> Result:
    """Only settles the questions. They are looked into by the researchers in research.py."""
    given = args.get("questions")
    if isinstance(given, str):
        given = given.splitlines()
    listed = cast(list[Any], given) if isinstance(given, list) else []
    # Some models wrap each one in an object of its own.
    plain = [
        " ".join(map(str, cast(Json, q).values())) if isinstance(q, dict) else q for q in listed
    ]
    questions = [text for q in plain if (text := str(q).strip(" -\n"))]
    if not questions:
        raise ToolError("Give questions as a list, each a whole question.")
    if len(questions) > QUESTIONS:
        raise ToolError(f"At most {QUESTIONS} at a time. Join the ones that belong together.")
    args["questions"] = questions
    return Result("")


def _text(value: str) -> Json:
    return {"type": "string", "description": value}


def _named(args: Json) -> str:
    """The symbols a call is about, however they were given."""
    given = args.get("symbols") or args.get("symbol") or ""
    named = ", ".join(map(str, cast(list[Any], given))) if isinstance(given, list) else str(given)
    return re.sub(r"[\[\]\"']", "", named)


PART = {"type": "integer", "description": "Which part of a long result to read, 1 if not said"}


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
        "Income and spending by month and category, with a chart. Transfers are left out. For "
        "one particular month, such as last month, give month rather than months.",
        {
            "month": _text("Only this month, as YYYY-MM"),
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
        lambda a: f"Checking the price of {_named(a)}",
        ("symbols",),
    ),
    Tool(
        "get_details",
        "Facts about a stock, fund or coin: size, exchange, P/E, price to book, return on equity, "
        "dividends, yearly fee, 52-week range, insider ownership, analysts' price targets, next "
        "earnings date and what it does. With several companies it also gives their averages.",
        {"symbols": _text(f"Up to {SYMBOLS} ticker symbols, for example AAPL, VTI")},
        _details,
        lambda a: f"Looking up {_named(a)}",
        ("symbols",),
    ),
    Tool(
        "get_economic_events",
        "This week's economic events with forecasts, such as rate decisions, inflation and jobs "
        "reports.",
        {"currency": _text("Only events for this currency, for example USD or CAD")},
        _events,
        lambda _: "Checking this week's economic events",
    ),
    Tool(
        "get_price_history",
        "Past prices with a chart. With several symbols it compares their growth.",
        {
            "symbols": _text("Ticker symbols, for example AAPL, SPY"),
            "period": {"type": "string", "enum": list(market.RANGES)},
        },
        _price_history,
        lambda a: f"Getting past prices of {_named(a)}",
        ("symbols",),
    ),
    Tool(
        "get_return_history",
        "The user's real investment return day by day beside the S&P 500, with a chart. For how "
        "their investments did over time or against the market.",
        {"since": _text("First day as YYYY-MM-DD. Leave out for the whole record")},
        _return_history,
        lambda _: "Comparing your return with the S&P 500",
    ),
    Tool(
        "get_dividends",
        "Dividends one share of each stock or fund has paid, added up by year. For dividend "
        "history, income and yield questions.",
        {
            "symbols": _text("Ticker symbols, for example AAPL, VTI"),
            "years": {"type": "integer", "description": "Whole years to go back, 5 if not said"},
        },
        _dividends,
        lambda a: f"Getting dividends paid by {_named(a)}",
        ("symbols",),
    ),
    Tool(
        "value_company",
        "Work out what a company's share may be worth in a low, a middle and a high case, and by "
        "what similar companies trade at. The only source for a price target or fair value. The "
        "assumptions are yours to choose, from what you looked up.",
        {
            "symbol": _text("Ticker symbol"),
            "discount_rate": _text("Yearly return required, in %: low, middle, high: 10, 9, 8.5"),
            "long_growth": _text("Yearly growth after five years, in %, for example 2.5"),
            "return_on_equity": _text("Banks and insurers only, in %: low, middle, high"),
            "growth": _text("Other companies only: yearly growth for five years, in %: 2, 5, 8"),
            "peers": _text("Five or more companies in the same business and of a similar size"),
        },
        _value,
        lambda a: f"Valuing {a.get('symbol') or 'the company'}",
        ("symbol", "discount_rate", "long_growth"),
    ),
    Tool(
        "get_financials",
        "A company's revenue, profit, cash flow, buybacks, dividends, debt and valuation ratios.",
        {
            "symbol": _text("Ticker symbol"),
            "period": {"type": "string", "enum": ["annual", "quarterly"]},
        },
        _financials,
        lambda a: f"Reading {a.get('symbol') or 'the company'}'s financials",
        ("symbol",),
    ),
]

WEB = [
    Tool(
        "search_web",
        "Search the web, for news, current facts and anything you aren't sure of. Gives titles, "
        "addresses and what each page says about it.",
        {"query": _text("What to search for. Never put anything about the user in it")},
        _search_web,
        lambda a: f"Searching the web for {a.get('query') or ''}"[:120],
        ("query",),
    ),
    Tool(
        "read_page",
        "Read a web page from a search result, or one the user gave, when the search result "
        "doesn't say enough.",
        {"url": _text("The address, exactly as it was given"), "part": PART},
        _read_page,
        lambda a: f"Reading {websearch.site(str(a.get('url') or 'a page'))}",
        ("url",),
    ),
]
FILES = [
    Tool(
        "search_files",
        "Find something in the files of the user's space. Gives the pieces that fit best, with "
        "the file and the part each is in.",
        {"words": _text("Words the piece is likely to have")},
        _search_files,
        lambda a: f"Searching the space's files for {a.get('words') or 'this'}"[:120],
        ("words",),
    ),
    Tool(
        "read_file",
        "Read a file of the user's space from the start, or one part of a long one.",
        {"file": _text("Its name, exactly as listed"), "part": PART},
        _read_file,
        lambda a: f"Reading {a.get('file') or 'a file'}"[:120],
        ("file",),
    ),
]
LIBRARY = [
    Tool(
        "find_finance_data",
        "Find a source for company filings, earnings call transcripts, insider trades, interest "
        "rates, inflation and other economic figures. Lists sources with their options and price. "
        "Free. Use it before get_finance_data.",
        {"need": _text("What you need, for example the risk factors in a company's latest 10-K")},
        _find_data,
        lambda a: f"Finding a source for {a.get('need') or 'this'}"[:120],
        ("need",),
    ),
    Tool(
        "get_finance_data",
        "Get data from a source that find_finance_data listed. Each use is paid from the user's "
        "monthly credits. Another part of the same result is free.",
        {
            "source": _text("As listed, for example provider/capability"),
            "options": {"type": "object", "description": "What the source needs, as listed"},
            "part": PART,
        },
        _get_data,
        lambda a: f"Getting data from {str(a.get('source') or 'a source').split('/')[0]}",
        ("source",),
    ),
]


RESEARCH = Tool(
    "research",
    "Have several questions researched at the same time, each by its own researcher who searches, "
    "reads and looks things up at length. Gives back their findings with figures, dates and links.",
    {
        "questions": {
            "type": "array",
            "items": {"type": "string"},
            "description": "Whole questions. A researcher sees only their own, so each names the "
            "company, place, product and period it is about, and what to bring back",
        }
    },
    _research,
    lambda a: "Researching",
    ("questions",),
)


def available(abilities: Abilities, finance: bool = True, files: bool = False) -> dict[str, Tool]:
    """The tools the current settings allow in a chat. `files` is whether its project has any."""
    tools = [*OWN] if finance else []
    if finance and abilities.code_tool:
        tools.append(PYTHON)
    if finance and abilities.market_data:
        tools += MARKET
    if finance and abilities.library:
        tools += LIBRARY
    if files:
        tools += FILES
    if abilities.web:
        tools += WEB
    return {tool.name: tool for tool in tools}


def for_research(tools: dict[str, Tool]) -> tuple[dict[str, Tool], dict[str, Tool]]:
    """The tools of whoever writes a report, and those of the researchers. The writer only works
    things out, so that everything else is really researched."""
    sums = {tool.name: tool for tool in OWN if tool.name == "calculate"}
    writer = {n: t for n, t in tools.items() if n in ("run_python", "value_company")}
    theirs = {n: t for n, t in tools.items() if n != "value_company"}
    return {RESEARCH.name: RESEARCH, **sums, **writer}, {**sums, **theirs}


def compact(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"), default=str)
