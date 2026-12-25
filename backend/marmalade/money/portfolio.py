# SPDX-License-Identifier: AGPL-3.0-or-later
"""The investment accounts: what is held, what it is worth, what it gained, how it moved."""

import sqlite3
from collections import defaultdict
from typing import Any

import numpy as np
from pydantic import BaseModel, Field

from marmalade.money import market
from marmalade.money.accounts import Account, add_connection, list_accounts, today
from marmalade.money.insights import Point, cents, main_currency
from marmalade.money.simplefin import is_cash

KIND_NAMES = {
    "stock": "Stocks",
    "etf": "ETFs",
    "fund": "Funds",
    "bond": "Bonds",
    "crypto": "Crypto",
    "cash": "Cash",
    "other": "Not itemized",
}


class Position(BaseModel):
    symbol: str
    name: str
    kind: str
    sector: str
    accounts: list[str]
    shares: float
    price: float | None
    value: float
    weight: float  # share of the portfolio, 0 to 1
    cost: float | None
    gain: float | None
    gain_rate: float | None
    day_change: float | None
    day_rate: float | None


class Slice(BaseModel):
    name: str
    value: float
    weight: float


class Portfolio(BaseModel):
    currency: str
    value: float
    cost: float | None  # of the positions whose cost is known
    gain: float | None
    gain_rate: float | None
    cost_coverage: float  # share of the invested value with a known cost
    day_change: float | None
    day_rate: float | None
    positions: list[Position]
    by_kind: list[Slice]
    by_sector: list[Slice]
    by_account: list[Slice]
    top_weight: float
    top_five_weight: float
    prices: str  # "live" or "last sync"
    as_of: str | None
    accounts: list[Account]


def _slices(amounts: dict[str, float], whole: float) -> list[Slice]:
    ordered = sorted(amounts.items(), key=lambda item: -item[1])
    return [
        Slice(name=n, value=cents(v), weight=v / whole if whole else 0) for n, v in ordered if v > 0
    ]


def _symbols(rows: list[sqlite3.Row]) -> dict[int, str]:
    """The Yahoo symbol of each holding that has one."""
    return {
        r["id"]: market.yahoo_symbol(r["symbol"], r["kind"])
        for r in rows
        if r["symbol"] and r["kind"] != "cash" and not is_cash(r["symbol"], r["name"])
    }


def _holding_rows(conn: sqlite3.Connection, ids: list[int]) -> list[sqlite3.Row]:
    marks = ",".join("?" * len(ids))
    return conn.execute(
        f"SELECT * FROM holdings WHERE account_id IN ({marks}) ORDER BY id",
        ids,
    ).fetchall()


def portfolio(conn: sqlite3.Connection, live: bool, fresh: bool = False) -> Portfolio:
    """Everything held. With `live`, prices come from the market; without, from the last sync."""
    everything = list_accounts(conn, hidden=False)
    currency = main_currency(everything)
    accounts = [a for a in everything if a.kind == "investment" and a.currency == currency]
    names = {a.id: a.name for a in accounts}
    rows = _holding_rows(conn, list(names))
    symbols = _symbols(rows)
    prices = market.quotes(conn, symbols.values(), fresh) if live else {}

    merged: dict[str, dict[str, Any]] = {}
    held: dict[int, float] = defaultdict(float)  # by account, at the bank's own prices
    by_account: dict[str, float] = defaultdict(float)
    dates: list[str] = []

    def add(key: str, **fields: Any) -> None:
        entry = merged.setdefault(
            key,
            {**fields, "accounts": [], "shares": 0.0, "value": 0.0, "cost": 0.0, "known": True,
             "change": 0.0, "moves": fields["day"] is not None},
        )  # fmt: skip
        if fields["account"] not in entry["accounts"]:
            entry["accounts"].append(fields["account"])
        entry["shares"] += fields["count"]
        entry["value"] += fields["worth"]
        by_account[fields["account"]] += fields["worth"]
        if fields["paid"] is None:
            entry["known"] = False
        else:
            entry["cost"] += fields["paid"]
        if fields["day"] is not None:
            entry["change"] += fields["day"]

    for row in rows:
        quote = prices.get(symbols.get(row["id"], ""))
        if quote and quote.currency != currency:
            quote = None
        price = quote.price if quote else row["price"]
        if price is None:
            price = row["cost_per_share"] or 0
        shares, each = row["shares"], row["cost_per_share"]
        cash = row["kind"] == "cash"
        held[row["account_id"]] += shares * (row["price"] or row["cost_per_share"] or 0)
        dates.append(quote.fetched_at if quote else row["as_of"])
        before = quote.previous_close if quote else None
        add(
            "CASH" if cash else row["symbol"] or row["name"],
            symbol="" if cash else row["symbol"],
            name="Cash" if cash else quote.name if quote else row["name"],
            kind="cash" if cash else quote.kind if quote and quote.kind != "other" else row["kind"],
            sector=quote.sector if quote else "",
            price=None if cash else price,
            count=shares,
            worth=shares * price,
            paid=shares * price if cash else shares * each if each else None,
            day=shares * (quote.price - before) if quote and before else None,
            account=names[row["account_id"]],
        )
    for account in accounts:
        rest = account.balance - held[account.id]
        if rest <= max(1.0, 0.002 * abs(account.balance)):
            continue
        itemized = held[account.id] > 0
        add(
            "CASH" if itemized else f"account {account.id}",
            symbol="",
            name="Cash" if itemized else account.name,
            kind="cash" if itemized else "other",
            sector="",
            price=None,
            count=0,
            worth=rest,
            paid=rest if itemized else None,
            day=None,
            account=account.name,
        )

    whole = sum(e["value"] for e in merged.values())
    positions: list[Position] = []
    for entry in merged.values():
        value, cash = entry["value"], entry["kind"] == "cash"
        cost = entry["cost"] if entry["known"] and entry["cost"] > 0 else None
        gain = value - cost if cost is not None and not cash else None
        before = value - entry["change"]
        moves = entry["moves"] and before > 0
        positions.append(
            Position(
                symbol=entry["symbol"],
                name=entry["name"],
                kind=entry["kind"],
                sector=entry["sector"],
                accounts=entry["accounts"],
                shares=entry["shares"],
                price=entry["price"],
                value=cents(value),
                weight=value / whole if whole else 0,
                cost=cents(cost) if cost is not None and not cash else None,
                gain=cents(gain) if gain is not None else None,
                gain_rate=gain / cost if gain is not None and cost else None,
                day_change=cents(entry["change"]) if moves else None,
                day_rate=entry["change"] / before if moves else None,
            )
        )
    positions.sort(key=lambda p: -p.value)
    priced = [p for p in positions if p.gain is not None and p.cost]
    cost = sum(p.cost or 0 for p in priced)
    gain = sum(p.gain or 0 for p in priced)
    noncash = [p for p in positions if p.kind != "cash"]
    invested = sum(p.value for p in noncash)
    moving = [p for p in positions if p.day_change is not None]
    change = sum(p.day_change or 0 for p in moving)
    kinds: dict[str, float] = defaultdict(float)
    sectors: dict[str, float] = defaultdict(float)
    for p in positions:
        kinds[KIND_NAMES.get(p.kind, "Not itemized")] += p.value
        if p.kind == "stock" and p.sector:
            sectors[p.sector] += p.value
    weights = [p.weight for p in noncash]
    return Portfolio(
        currency=currency,
        value=cents(whole),
        cost=cents(cost) if priced else None,
        gain=cents(gain) if priced else None,
        gain_rate=gain / cost if cost else None,
        cost_coverage=sum(p.value for p in priced) / invested if invested else 0,
        day_change=cents(change) if moving else None,
        day_rate=change / (whole - change) if moving and whole > change else None,
        positions=positions,
        by_kind=_slices(kinds, whole),
        by_sector=_slices(sectors, sum(sectors.values())),
        by_account=_slices(by_account, whole),
        top_weight=weights[0] if weights else 0,
        top_five_weight=sum(weights[:5]),
        prices="live" if prices else "last sync",
        as_of=max(dates, default=None),
        accounts=accounts,
    )


class History(BaseModel):
    """How today's holdings would have moved, beside the S&P 500. Buying and selling in between
    is not in it, so it is not the return the user actually had."""

    portfolio: list[Point]  # percent change since the start
    benchmark: list[Point]
    covered: float  # share of the holdings, without cash, that has price history
    change: float
    benchmark_change: float
    volatility: float  # a year's worth, 0 to 1
    beta: float | None
    worst_drop: float


def measure(values: Any, benchmark: Any) -> dict[str, float | None]:
    """Volatility, beta and worst drop from two series of daily values."""
    lib: Any = np  # numpy's own types say little about what these return
    returns = lib.diff(values) / values[:-1]
    others = lib.diff(benchmark) / benchmark[:-1]
    variance = lib.var(others, ddof=1)
    peak = lib.maximum.accumulate(values)
    return {
        "volatility": float(lib.std(returns, ddof=1)) * 252**0.5,
        "beta": float(lib.cov(returns, others, ddof=1)[0, 1] / variance) if variance > 0 else None,
        "worst_drop": float(lib.min(values / peak - 1)),
    }


def history(conn: sqlite3.Connection, days: int) -> History | None:
    everything = list_accounts(conn, hidden=False)
    currency = main_currency(everything)
    ids = [a.id for a in everything if a.kind == "investment" and a.currency == currency]
    rows = _holding_rows(conn, ids)
    symbols = _symbols(rows)
    if not symbols:
        return None
    series = market.history(conn, [*symbols.values(), market.BENCHMARK], days)
    benchmark = dict(series.get(market.BENCHMARK, []))
    dates = sorted(benchmark)
    if len(dates) < 5:
        return None
    total, covered, whole = np.zeros(len(dates)), 0.0, 0.0
    for row in rows:
        price = row["price"] or row["cost_per_share"] or 0
        if row["id"] not in symbols:
            continue
        points = dict(series.get(symbols[row["id"]], []))
        worth = row["shares"] * price
        whole += worth
        line = _fill([points.get(d) for d in dates])
        if line is None:
            continue  # it didn't trade for the whole period
        covered += worth
        total += row["shares"] * np.array(line)
    if covered <= 0:
        return None
    base = np.array([benchmark[d] for d in dates])
    found = measure(total, base)

    def percent(values: Any) -> list[Point]:
        return [
            Point(date=d, value=round(float(v) * 100, 3))
            for d, v in zip(dates, values / values[0] - 1, strict=True)
        ]

    return History(
        portfolio=percent(total),
        benchmark=percent(base),
        covered=covered / whole if whole else 0,
        change=float(total[-1] / total[0] - 1),
        benchmark_change=float(base[-1] / base[0] - 1),
        volatility=found["volatility"] or 0,
        beta=found["beta"],
        worst_drop=found["worst_drop"] or 0,
    )


def _fill(values: list[float | None], most: int = 5) -> list[float] | None:
    """Carry prices over the odd missing day. None if the series starts late or has a long gap."""
    first = next((i for i, v in enumerate(values) if v is not None), None)
    if first is None or first > most:
        return None
    last, gap, out = values[first] or 0.0, 0, list[float]()
    for value in values:
        gap = 0 if value is not None else gap + 1
        if gap > most:
            return None
        last = value if value is not None else last
        out.append(last)
    return out


class TypedHolding(BaseModel):
    """A holding the user types in, for a brokerage that doesn't share them."""

    account_id: int | None = None
    symbol: str = Field(min_length=1, max_length=15)
    name: str = Field(default="", max_length=80)
    shares: float = Field(gt=0, le=1e12)
    cost_per_share: float | None = Field(default=None, ge=0, le=1e9)
    price: float | None = Field(default=None, gt=0, le=1e9)


class HoldingError(Exception):
    """The holding can't be changed. The message is meant for the user."""


def _typed_account(conn: sqlite3.Connection, account_id: int | None) -> int:
    if account_id is not None:
        account = conn.execute(
            "SELECT id FROM accounts WHERE id = ? AND kind = 'investment'", (account_id,)
        ).fetchone()
        if account is None:
            raise HoldingError("Choose one of your investment accounts.")
        synced = conn.execute(
            "SELECT 1 FROM holdings WHERE account_id = ? AND typed = 0", (account_id,)
        ).fetchone()
        if synced:
            raise HoldingError("That account's holdings come from your brokerage already.")
        return account_id
    existing = conn.execute(
        "SELECT a.id FROM accounts a JOIN connections c ON c.id = a.connection_id "
        "WHERE c.kind = 'manual'"
    ).fetchone()
    if existing:
        return existing["id"]
    cursor = conn.execute(
        "INSERT INTO accounts (connection_id, source_id, institution, name, kind, kind_chosen, "
        "currency, balance, balance_date) VALUES (?, 'manual', 'Typed in', 'My investments', "
        "'investment', 1, ?, 0, ?)",
        (add_connection(conn, "manual"), main_currency(list_accounts(conn)), today().isoformat()),
    )
    assert cursor.lastrowid is not None
    return cursor.lastrowid


def _refresh_typed_balance(conn: sqlite3.Connection) -> None:
    """An account that only exists here is worth what is typed into it."""
    for row in conn.execute(
        "SELECT a.id, (SELECT coalesce(sum(shares * coalesce(price, cost_per_share, 0)), 0) "
        "FROM holdings WHERE account_id = a.id) AS worth FROM accounts a "
        "JOIN connections c ON c.id = a.connection_id WHERE c.kind = 'manual'"
    ).fetchall():
        day = today().isoformat()
        conn.execute(
            "UPDATE accounts SET balance = ?, balance_date = ? WHERE id = ?",
            (cents(row["worth"]), day, row["id"]),
        )
        conn.execute(
            "INSERT INTO balances VALUES (?, ?, ?) "
            "ON CONFLICT DO UPDATE SET balance = excluded.balance",
            (row["id"], day, cents(row["worth"])),
        )


def add_holding(conn: sqlite3.Connection, item: TypedHolding, live: bool) -> int:
    symbol = item.symbol.strip().upper()
    if not market.SYMBOL.match(symbol):
        raise HoldingError("That isn't a ticker symbol.")
    price, name, kind = item.price, item.name.strip(), "cash" if is_cash(symbol, "") else "stock"
    if live and kind != "cash":
        quote = next(iter(market.quotes(conn, [market.yahoo_symbol(symbol)]).values()), None)
        if quote:
            price, name, kind = price or quote.price, name or quote.name, quote.kind
    if kind == "cash":
        price = 1.0
    if price is None and item.cost_per_share is None:
        raise HoldingError("Add a price, or turn on market data so Marmalade can look it up.")
    with conn:
        account_id = _typed_account(conn, item.account_id)
        cursor = conn.execute(
            "INSERT INTO holdings (account_id, symbol, name, kind, shares, cost_per_share, price, "
            "as_of, typed) VALUES (?,?,?,?,?,?,?,?,1)",
            (account_id, symbol, name or symbol, kind, item.shares, item.cost_per_share, price,
             today().isoformat()),
        )  # fmt: skip
        _refresh_typed_balance(conn)
    assert cursor.lastrowid is not None
    return cursor.lastrowid


def remove_holding(conn: sqlite3.Connection, holding_id: int) -> bool:
    with conn:
        gone = conn.execute(
            "DELETE FROM holdings WHERE id = ? AND typed = 1", (holding_id,)
        ).rowcount
        conn.execute(
            "DELETE FROM connections WHERE kind = 'manual' AND NOT EXISTS (SELECT 1 FROM "
            "accounts a JOIN holdings h ON h.account_id = a.id WHERE "
            "a.connection_id = connections.id)"
        )
        _refresh_typed_balance(conn)
    return gone > 0


def typed_holdings(conn: sqlite3.Connection) -> list[dict[str, Any]]:
    return [
        dict(r)
        for r in conn.execute(
            "SELECT h.id, h.symbol, h.name, h.shares, h.cost_per_share, h.price, a.name AS account "
            "FROM holdings h JOIN accounts a ON a.id = h.account_id WHERE h.typed = 1 ORDER BY h.id"
        )
    ]
