# SPDX-License-Identifier: AGPL-3.0-or-later
"""Market prices and company figures from Yahoo Finance, through yfinance.

Only used while market data is turned on. What is sent is the ticker symbols asked about, and
never amounts, shares or anything else about the user.
"""

import logging
import math
import re
import sqlite3
from collections.abc import Iterable
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta
from typing import Any

from pydantic import BaseModel

from marmalade.config import data_dir
from marmalade.money.accounts import now, today

FRESH_QUOTE = timedelta(minutes=15)
BENCHMARK = "SPY"
SYMBOL = re.compile(r"^[A-Z0-9^][A-Z0-9.\-=^]{0,14}$")
RANGES = {"1m": 31, "3m": 92, "6m": 183, "1y": 366, "5y": 1827}
COINS = {"BTC", "ETH", "SOL", "ADA", "XRP", "DOGE", "LTC", "DOT", "AVAX", "LINK"}


class MarketError(Exception):
    """Market data could not be fetched. The message is meant for the user."""


class Quote(BaseModel):
    symbol: str
    name: str
    kind: str
    sector: str
    currency: str
    price: float
    previous_close: float | None
    fetched_at: str


def yahoo_symbol(symbol: str, kind: str = "") -> str:
    """How Yahoo writes a symbol: BRK.B is BRK-B and bitcoin is BTC-USD."""
    symbol = symbol.upper().strip().lstrip("$")
    if kind == "crypto" or (symbol in COINS and kind in ("", "other")):
        return symbol if "-" in symbol else f"{symbol}-USD"
    return re.sub(r"^([A-Z]+)[./]([A-Z])$", r"\1-\2", symbol)


def _library() -> Any:
    import yfinance  # pyright: ignore[reportMissingTypeStubs] - slow to load, so only when used

    logging.getLogger("yfinance").setLevel(logging.CRITICAL)
    cache = data_dir() / "market-cache"
    cache.mkdir(exist_ok=True)
    yfinance.set_tz_cache_location(str(cache))
    return yfinance


def _number(value: Any) -> float | None:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None


KINDS = {"EQUITY": "stock", "ETF": "etf", "MUTUALFUND": "fund", "CRYPTOCURRENCY": "crypto"}


def _fetch_quote(symbol: str) -> Quote | None:
    try:
        info: dict[str, Any] = _library().Ticker(symbol).info or {}
    except Exception:
        return None
    price = _number(info.get("regularMarketPrice") or info.get("currentPrice"))
    if price is None:
        return None
    return Quote(
        symbol=symbol,
        name=str(info.get("longName") or info.get("shortName") or symbol)[:80],
        kind=KINDS.get(str(info.get("quoteType")), "other"),
        sector=str(info.get("sector") or ""),
        currency=str(info.get("currency") or "USD"),
        price=price,
        previous_close=_number(info.get("regularMarketPreviousClose") or info.get("previousClose")),
        fetched_at=now().isoformat(timespec="seconds"),
    )


def saved_quotes(conn: sqlite3.Connection) -> dict[str, Quote]:
    rows = conn.execute("SELECT * FROM quotes").fetchall()
    return {r["symbol"]: Quote(**{k: r[k] for k in Quote.model_fields}) for r in rows}


def quotes(
    conn: sqlite3.Connection, symbols: Iterable[str], fresh: bool = False
) -> dict[str, Quote]:
    """Quotes for Yahoo symbols, fetched again after a quarter of an hour. When a fetch fails
    the last saved quote is given, with its real time on it."""
    wanted = [s for s in dict.fromkeys(symbols) if SYMBOL.match(s)]
    saved = saved_quotes(conn)
    moment = now()
    stale = [
        s for s in wanted
        if fresh or s not in saved
        or moment - datetime.fromisoformat(saved[s].fetched_at) > FRESH_QUOTE
    ]  # fmt: skip
    if stale:
        with ThreadPoolExecutor(4) as pool:
            found = [q for q in pool.map(_fetch_quote, stale) if q]
        with conn:
            conn.executemany(
                "INSERT OR REPLACE INTO quotes (symbol, name, kind, sector, currency, price, "
                "previous_close, fetched_at) VALUES (:symbol, :name, :kind, :sector, :currency, "
                ":price, :previous_close, :fetched_at)",
                [q.model_dump() for q in found],
            )
        saved.update({q.symbol: q for q in found})
    return {s: saved[s] for s in wanted if s in saved}


def _download(symbols: list[str], start: date) -> dict[str, list[tuple[str, float]]]:
    try:
        table = _library().download(
            symbols, start=start.isoformat(), auto_adjust=True, progress=False, threads=4,
            group_by="column", multi_level_index=True,
        )["Close"]  # fmt: skip
    except Exception:
        return {}
    out: dict[str, list[tuple[str, float]]] = {}
    for symbol in symbols:
        if symbol in table:
            column = table[symbol].dropna()
            out[symbol] = [(d.date().isoformat(), float(v)) for d, v in column.items()]
    return out


def history(
    conn: sqlite3.Connection, symbols: Iterable[str], days: int
) -> dict[str, list[tuple[str, float]]]:
    """Daily closing prices, with dividends counted as reinvested. Saved for the day."""
    wanted = [s for s in dict.fromkeys(symbols) if SYMBOL.match(s)]
    since = today() - timedelta(days=days)
    known = {r["symbol"]: r for r in conn.execute("SELECT * FROM price_ranges")}
    moment = now()

    def missing(symbol: str) -> bool:
        row = known.get(symbol)
        return (
            row is None
            or row["since"] > since.isoformat()
            or moment - datetime.fromisoformat(row["fetched_at"]) > timedelta(hours=8)
        )

    needed = [s for s in wanted if missing(s)]
    if needed:
        found = _download(needed, since)
        with conn:
            for symbol, points in found.items():
                if not points:
                    continue
                conn.execute("DELETE FROM prices WHERE symbol = ?", (symbol,))
                conn.executemany(
                    "INSERT INTO prices VALUES (?, ?, ?)", [(symbol, d, c) for d, c in points]
                )
                conn.execute(
                    "INSERT OR REPLACE INTO price_ranges VALUES (?, ?, ?)",
                    (symbol, since.isoformat(), moment.isoformat(timespec="seconds")),
                )
    out: dict[str, list[tuple[str, float]]] = {}
    for symbol in wanted:
        rows = conn.execute(
            "SELECT date, close FROM prices WHERE symbol = ? AND date >= ? ORDER BY date",
            (symbol, since.isoformat()),
        ).fetchall()
        if rows:
            out[symbol] = [(r["date"], r["close"]) for r in rows]
    return out


FIGURES = {
    "income_stmt": [
        "Total Revenue", "Gross Profit", "Operating Income", "Net Income", "Diluted EPS",
        "EBITDA",
    ],
    "balance_sheet": [
        "Cash Cash Equivalents And Short Term Investments", "Total Assets", "Total Debt",
        "Total Liabilities Net Minority Interest", "Stockholders Equity",
    ],
    "cashflow": ["Operating Cash Flow", "Capital Expenditure", "Free Cash Flow"],
}  # fmt: skip
RATIOS = {
    "marketCap": "Market cap",
    "trailingPE": "P/E (last 12 months)",
    "forwardPE": "P/E (next 12 months)",
    "priceToBook": "Price to book",
    "dividendRate": "Dividend per share",
    "beta": "Beta",
    "fiftyTwoWeekHigh": "52-week high",
    "fiftyTwoWeekLow": "52-week low",
}


class Financials(BaseModel):
    symbol: str
    name: str
    currency: str
    periods: list[str]
    rows: list[tuple[str, list[float | None]]]
    facts: dict[str, float]


def financials(symbol: str, quarterly: bool = False) -> Financials:
    """The main lines of a company's statements, newest period first."""
    if not SYMBOL.match(symbol):
        raise MarketError(f"{symbol} isn't a ticker symbol.")
    try:
        ticker = _library().Ticker(symbol)
        info: dict[str, Any] = ticker.info or {}
        prefix = "quarterly_" if quarterly else ""
        tables = {name: getattr(ticker, prefix + name) for name in FIGURES}
    except Exception as error:
        raise MarketError("Yahoo Finance didn't answer. Try again in a moment.") from error
    income = tables["income_stmt"]
    if income is None or income.empty:
        raise MarketError(f"There are no company statements for {symbol}. Funds don't have any.")
    columns = list(income.columns)[:5]
    rows: list[tuple[str, list[float | None]]] = []
    for name, lines in FIGURES.items():
        table = tables[name]
        for line in lines:
            if table is not None and line in table.index:
                values = [
                    _number(table.at[line, c]) if c in table.columns else None for c in columns
                ]
                if any(v is not None for v in values):
                    rows.append((line, values))
    facts = {label: n for key, label in RATIOS.items() if (n := _number(info.get(key))) is not None}
    return Financials(
        symbol=symbol,
        name=str(info.get("longName") or symbol),
        currency=str(info.get("financialCurrency") or "USD"),
        periods=[c.date().isoformat() for c in columns],
        rows=rows,
        facts=facts,
    )
