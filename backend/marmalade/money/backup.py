# SPDX-License-Identifier: AGPL-3.0-or-later
"""Prices from elsewhere, for when Yahoo Finance has no answer: CoinGecko for crypto and
TradingView's public screener for what is traded in the United States. Neither needs a key."""

import math
import re
from datetime import UTC, date, datetime
from typing import Any, cast

import httpx2

Json = dict[str, Any]
AGENT = {"User-Agent": "Marmalade"}
COINGECKO = "https://api.coingecko.com/api/v3"
TRADINGVIEW = "https://scanner.tradingview.com/america/scan"
EXCHANGES = ("NASDAQ", "NYSE", "AMEX", "CBOE", "OTC")
COLUMNS = {
    "description": "name", "close": "price", "change": "change", "type": "type",
    "typespecs": "specs", "sector": "sector", "industry": "industry", "currency": "currency",
    "market_cap_basic": "size", "price_earnings_ttm": "pe", "dividends_yield_current": "yield",
    "beta_1_year": "beta", "price_52_week_high": "high", "price_52_week_low": "low",
}  # fmt: skip
LONGEST = 365  # days of past prices CoinGecko gives without a key


def _ask(method: str, url: str, **more: Any) -> Any:
    """The answer, or None when there isn't one."""
    try:
        reply = httpx2.request(method, url, headers=AGENT, timeout=10, **more)
        return reply.raise_for_status().json()
    except (httpx2.HTTPError, ValueError):
        return None


def _number(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, int | float):
        return None
    return float(value) if math.isfinite(value) else None


def is_coin(symbol: str) -> bool:
    return re.fullmatch(r"[A-Z0-9]+-USD", symbol) is not None


def _coin(symbol: str) -> Json | None:
    """CoinGecko's entry for a coin. Many share a symbol, and the largest comes first."""
    letters = symbol.removesuffix("-USD")
    answer = _ask("GET", f"{COINGECKO}/search", params={"query": letters})
    coins = cast(Json, answer).get("coins") if isinstance(answer, dict) else None
    for coin in cast(list[Json], coins or []):
        if str(coin.get("symbol")).upper() == letters and coin.get("market_cap_rank"):
            return coin
    return None


def _crypto(symbol: str) -> Json | None:
    coin = _coin(symbol)
    if coin is None:
        return None
    asked = {"vs_currency": "usd", "ids": coin["id"]}
    answer = _ask("GET", f"{COINGECKO}/coins/markets", params=asked)
    if not isinstance(answer, list) or not answer:
        return None
    found = cast(Json, answer[0])
    price = _number(found.get("current_price"))
    if price is None:
        return None
    change = _number(found.get("price_change_24h"))
    return {
        "name": str(found.get("name") or symbol), "kind": "crypto", "sector": "", "industry": "",
        "currency": "USD", "price": price, "source": "CoinGecko",
        "previous_close": price - change if change is not None else None,
        "size": _number(found.get("market_cap")),
        "supply": _number(found.get("circulating_supply")),
        "peak": _number(found.get("ath")),
    }  # fmt: skip


def _american(symbol: str) -> Json | None:
    if not re.fullmatch(r"[A-Z]{1,5}(-[A-Z])?", symbol):
        return None  # an index, or traded elsewhere
    written = symbol.replace("-", ".")
    body = {
        "symbols": {"tickers": [f"{exchange}:{written}" for exchange in EXCHANGES]},
        "columns": list(COLUMNS),
    }
    answer = _ask("POST", TRADINGVIEW, json=body)
    rows = cast(Json, answer).get("data") if isinstance(answer, dict) else None
    if not rows:
        return None
    found = dict(zip(COLUMNS.values(), cast(list[Json], rows)[0]["d"], strict=True))
    price, change = _number(found["price"]), _number(found["change"])
    if price is None:
        return None
    specs = cast(list[str], found["specs"] or [])
    kind = "stock" if found["type"] in ("stock", "dr") else "etf" if "etf" in specs else "fund"
    return {
        "name": str(found["name"] or symbol), "kind": kind,
        "sector": str(found["sector"] or "") if kind == "stock" else "",
        "industry": str(found["industry"] or "") if kind == "stock" else "",
        "currency": str(found["currency"] or "USD"), "price": price, "source": "TradingView",
        "previous_close": price / (1 + change / 100) if change is not None else None,
        **{key: _number(found[key]) for key in ("size", "pe", "yield", "beta", "high", "low")},
    }  # fmt: skip


def look_up(symbol: str) -> Json | None:
    """What is known about a symbol, written the way Yahoo does."""
    return _crypto(symbol) if is_coin(symbol) else _american(symbol)


def past(symbol: str, start: date) -> list[tuple[str, float]]:
    """Daily closing prices of a coin, oldest first. Empty for anything else, or further back
    than there are prices for."""
    days = (datetime.now(UTC).date() - start).days
    if not is_coin(symbol) or not 0 < days <= LONGEST:
        return []
    coin = _coin(symbol)
    if coin is None:
        return []
    asked = {"vs_currency": "usd", "days": days, "interval": "daily"}
    answer = _ask("GET", f"{COINGECKO}/coins/{coin['id']}/market_chart", params=asked)
    points = cast(Json, answer).get("prices") if isinstance(answer, dict) else None
    by_day = {
        datetime.fromtimestamp(moment / 1000, UTC).date().isoformat(): float(price)
        for moment, price in cast(list[tuple[float, float]], points or [])
    }
    return sorted(by_day.items())
