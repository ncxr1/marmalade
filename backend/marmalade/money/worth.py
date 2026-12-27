# SPDX-License-Identifier: AGPL-3.0-or-later
"""What accounts are worth right now.

A bank's balance has the prices of its last sync in it. With market data on, holdings are worth
their current price instead, and everything that shows a balance has to agree on that: the Money
and Portfolio pages, the tools and the tables the assistant can query.
"""

import sqlite3
from collections import defaultdict

from marmalade.money import market
from marmalade.money.accounts import Account, list_accounts
from marmalade.money.simplefin import is_cash


def symbols(rows: list[sqlite3.Row]) -> dict[int, str]:
    """The Yahoo symbol of each holding that has one."""
    return {
        r["id"]: market.yahoo_symbol(r["symbol"], r["kind"])
        for r in rows
        if r["symbol"] and r["kind"] != "cash" and not is_cash(r["symbol"], r["name"])
    }


def saved_price(row: sqlite3.Row) -> float:
    """The price a holding had when the bank last sent it."""
    return row["price"] or row["cost_per_share"] or 0


def live_quotes(
    conn: sqlite3.Connection, rows: list[sqlite3.Row], live: bool, fresh: bool = False
) -> dict[int, market.Quote]:
    """The current quote of each holding, where there is one in its account's currency."""
    if not live:
        return {}
    currency = {r["id"]: r["currency"] for r in conn.execute("SELECT id, currency FROM accounts")}
    named = symbols(rows)
    found = market.quotes(conn, named.values(), fresh)
    return {
        r["id"]: quote
        for r in rows
        if (quote := found.get(named.get(r["id"], "")))
        and quote.currency == currency[r["account_id"]]
    }


def live_prices(conn: sqlite3.Connection, live: bool) -> list[tuple[int, int, float, float]]:
    """For each holding with a current price: its id, account, price, and how much its value
    differs from what is in the account's balance."""
    rows = conn.execute("SELECT * FROM holdings ORDER BY id").fetchall()
    quotes = live_quotes(conn, rows, live)
    return [
        (r["id"], r["account_id"], q.price, r["shares"] * (q.price - (saved_price(r) or q.price)))
        for r in rows
        if (q := quotes.get(r["id"]))
    ]


def current_accounts(conn: sqlite3.Connection, live: bool, hidden: bool = True) -> list[Account]:
    """The accounts, with investments at current prices when market data is on."""
    moved: dict[int, float] = defaultdict(float)
    for _, account, _, change in live_prices(conn, live):
        moved[account] += change
    return [
        a.model_copy(update={"balance": round(a.balance + moved[a.id], 2)}) if a.id in moved else a
        for a in list_accounts(conn, hidden)
    ]
