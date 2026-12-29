# SPDX-License-Identifier: AGPL-3.0-or-later
"""The investment accounts: what is held, what it is worth, what it gained, how it moved."""

import sqlite3
from bisect import bisect_left, bisect_right
from collections import defaultdict
from datetime import date, timedelta
from itertools import accumulate, pairwise
from statistics import covariance, stdev, variance
from typing import Any

from pydantic import BaseModel, Field

from marmalade.money import hours, market, worth
from marmalade.money.accounts import (
    Account,
    add_connection,
    forget_empty_manual,
    list_accounts,
    remember_holdings,
    today,
)
from marmalade.money.insights import Point, cents, main_currency
from marmalade.money.simplefin import is_cash

KIND_NAMES = {
    "stock": "Stocks",
    "etf": "ETFs",
    "fund": "Mutual funds",
    "bond": "Bonds",
    "crypto": "Crypto",
    "cash": "Cash and equivalents",
    "equivalent": "Cash and equivalents",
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


class Part(BaseModel):
    label: str
    name: str  # in full, where the label is a ticker symbol
    value: float


class Slice(BaseModel):
    name: str
    value: float
    weight: float
    holdings: list[Part]  # what is in it, largest first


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
    market_open: bool | None  # None when there is no saying
    accounts: list[Account]


def _slices(groups: dict[str, list[Part]], whole: float) -> list[Slice]:
    totals = {name: sum(part.value for part in parts) for name, parts in groups.items()}
    return [
        Slice(
            name=name,
            value=cents(total),
            weight=total / whole if whole else 0,
            holdings=sorted(groups[name], key=lambda part: -part.value),
        )
        for name, total in sorted(totals.items(), key=lambda item: -item[1])
        if total > 0
    ]


def _part(entry: dict[str, Any], value: float) -> Part:
    symbol, name = entry["symbol"], entry["name"]
    return Part(label=symbol or name, name=name if symbol else "", value=cents(value))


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
    prices = worth.live_quotes(conn, rows, live, fresh)

    merged: dict[str, dict[str, Any]] = {}
    held: dict[int, float] = defaultdict(float)  # by account, at the bank's own prices
    by_account: dict[str, dict[str, float]] = defaultdict(lambda: defaultdict(float))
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
        by_account[fields["account"]][key] += fields["worth"]
        if fields["paid"] is None:
            entry["known"] = False
        else:
            entry["cost"] += fields["paid"]
        if fields["day"] is not None:
            entry["change"] += fields["day"]

    for row in rows:
        quote = prices.get(row["id"])
        price = quote.price if quote else worth.saved_price(row)
        shares, each = row["shares"], row["cost_per_share"]
        cash = row["kind"] == "cash" or (quote is not None and quote.kind == "cash")
        held[row["account_id"]] += shares * (worth.saved_price(row) or price)
        dates.append(row["as_of"])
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
    kinds: dict[str, list[Part]] = defaultdict(list)
    sectors: dict[str, list[Part]] = defaultdict(list)
    for p in positions:
        part = Part(label=p.symbol or p.name, name=p.name if p.symbol else "", value=p.value)
        kinds[KIND_NAMES.get(p.kind, "Not itemized")].append(part)
        if p.kind == "stock" and p.sector:
            sectors[p.sector].append(part)
    in_accounts = {
        account: [_part(merged[key], value) for key, value in held_there.items()]
        for account, held_there in by_account.items()
    }
    zone = next((q.zone for q in prices.values() if q.kind != "crypto" and q.zone), "")
    weights = [p.weight for p in noncash if p.kind != "equivalent"]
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
        by_sector=_slices(sectors, sum(x.value for parts in sectors.values() for x in parts)),
        by_account=_slices(in_accounts, whole),
        top_weight=weights[0] if weights else 0,
        top_five_weight=sum(weights[:5]),
        prices="live" if prices else "last sync",
        # When the prices were fetched; without any, the day the bank gave its own.
        as_of=max((q.fetched_at for q in prices.values()), default=max(dates, default=None)),
        market_open=hours.is_open(zone),
        accounts=accounts,
    )


class Performance(BaseModel):
    """What the holdings returned that were really there on each day, beside the S&P 500. Money
    put in or taken out is neither a gain nor a loss."""

    since: str  # the first day there is a record of
    portfolio: list[Point]  # percent change since the start of what is shown
    benchmark: list[Point]
    change: float
    benchmark_change: float
    covered: float  # share of the latest holdings that has price history
    days: int  # trading days with a return
    volatility: float | None  # a year's worth of daily swings; None until there are enough days
    beta: float | None  # against the S&P 500; None until there are enough days
    worst_drop: float  # the largest fall from a high point, as a negative share


PERIODS = {"1d": 1, "1w": 7, **market.RANGES}  # days
RISK_DAYS = 15  # three weeks: swings measured over fewer days are mostly chance


def _returns(values: list[float]) -> list[float]:
    return [after / before - 1 for before, after in pairwise(values)]


def _records(conn: sqlite3.Connection) -> dict[str, list[tuple[str | None, float]]]:
    """For each day on record, the value of each holding by its Yahoo symbol. Cash is "", and a
    holding that has no symbol to price it by is None."""
    everything = list_accounts(conn, hidden=False)
    currency = main_currency(everything)
    ids = {a.id for a in everything if a.kind == "investment" and a.currency == currency}
    if not conn.execute("SELECT 1 FROM held LIMIT 1").fetchone():
        # Holdings from before records were kept: they are known as of the last sync.
        latest = conn.execute("SELECT max(as_of) FROM holdings").fetchone()[0]
        if latest:
            with conn:
                remember_holdings(conn, date.fromisoformat(latest[:10]))
    found: dict[str, list[tuple[str | None, float]]] = defaultdict(list)
    for row in conn.execute("SELECT * FROM held ORDER BY date"):
        if row["account_id"] not in ids:
            continue
        symbol = row["symbol"]
        if row["kind"] != "cash":
            symbol = market.yahoo_symbol(symbol, row["kind"]) if symbol else None
        found[row["date"]].append((symbol, row["value"]))
    return found


def _carried(points: list[tuple[str, float]], dates: list[str]) -> list[float | None]:
    """The close on each of these days, or the last one before it."""
    days = [day for day, _ in points]
    return [points[i - 1][1] if (i := bisect_right(days, day)) else None for day in dates]


def performance(conn: sqlite3.Connection, days: int | None) -> Performance | None:
    """Each day's return is that of what was held going into it, and the days are chained."""
    records = _records(conn)
    if not records:
        return None
    known = sorted(records)
    oldest = date.fromisoformat(known[0])
    start = max(oldest, today() - timedelta(days=days)) if days else oldest
    symbols = sorted({symbol for rows in records.values() for symbol, _ in rows if symbol})
    # A couple of weeks more, to have a close to start from.
    span = (today() - start).days + 14
    series = market.history(conn, [*symbols, market.BENCHMARK], span)
    benchmark = series.get(market.BENCHMARK, [])
    if not benchmark:
        return None
    traded = [day for day, _ in benchmark]
    # Never less than the last trading day, or a single day would be empty on a weekend.
    latest_start = max(len(traded) - 2, bisect_right(traded, known[0]) - 1)
    first = max(min(bisect_right(traded, start.isoformat()) - 1, latest_start), 0)
    dates = [day for day, _ in benchmark[first:]]
    others = [close for _, close in benchmark[first:]]
    prices = {symbol: _carried(series.get(symbol, []), dates) for symbol in symbols}

    index = [1.0]
    for i in range(1, len(dates)):
        rows = records[known[max(bisect_left(known, dates[i]) - 1, 0)]]
        whole, moved = 0.0, 0.0
        for symbol, value in rows:
            if symbol is None:
                continue
            ratio = 0.0
            if symbol:
                before, after = prices[symbol][i - 1], prices[symbol][i]
                if not before or after is None:
                    continue
                ratio = after / before - 1
            whole += value
            moved += value * ratio
        index.append(index[-1] * (1 + moved / whole if whole else 1))

    latest = records[known[-1]]
    total = sum(value for _, value in latest)
    priced = sum(v for symbol, v in latest if symbol == "" or (symbol and symbol in series))

    own, market_returns = _returns(index), _returns(others)
    enough = len(own) >= RISK_DAYS
    spread = variance(market_returns) if enough else 0

    def percent(values: list[float]) -> list[Point]:
        return [
            Point(date=day, value=round((value / values[0] - 1) * 100, 3))
            for day, value in zip(dates, values, strict=True)
        ]

    return Performance(
        since=known[0],
        portfolio=percent(index),
        benchmark=percent(others),
        change=index[-1] - 1,
        benchmark_change=others[-1] / others[0] - 1,
        covered=priced / total if total else 0,
        days=len(own),
        volatility=stdev(own) * 252**0.5 if enough else None,
        beta=covariance(own, market_returns) / spread if spread > 0 else None,
        worst_drop=min(v / peak - 1 for v, peak in zip(index, accumulate(index, max), strict=True)),
    )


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
        "WHERE c.kind = 'manual' AND a.source_id = 'manual'"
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
    """The account that collects typed holdings is worth what they are."""
    for row in conn.execute(
        "SELECT a.id, (SELECT coalesce(sum(shares * coalesce(price, cost_per_share, 0)), 0) "
        "FROM holdings WHERE account_id = a.id) AS worth FROM accounts a "
        "JOIN connections c ON c.id = a.connection_id "
        "WHERE c.kind = 'manual' AND a.source_id = 'manual'"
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
        remember_holdings(conn, today())
    assert cursor.lastrowid is not None
    return cursor.lastrowid


def remove_holding(conn: sqlite3.Connection, holding_id: int) -> bool:
    with conn:
        gone = conn.execute(
            "DELETE FROM holdings WHERE id = ? AND typed = 1", (holding_id,)
        ).rowcount
        conn.execute(
            "DELETE FROM accounts WHERE source_id = 'manual' AND connection_id IN "
            "(SELECT id FROM connections WHERE kind = 'manual') AND NOT EXISTS "
            "(SELECT 1 FROM holdings h WHERE h.account_id = accounts.id)"
        )
        forget_empty_manual(conn)
        _refresh_typed_balance(conn)
        remember_holdings(conn, today())
    return gone > 0


def typed_holdings(conn: sqlite3.Connection) -> list[dict[str, Any]]:
    return [
        dict(r)
        for r in conn.execute(
            "SELECT h.id, h.symbol, h.name, h.shares, h.cost_per_share, h.price, a.name AS account "
            "FROM holdings h JOIN accounts a ON a.id = h.account_id WHERE h.typed = 1 ORDER BY h.id"
        )
    ]
