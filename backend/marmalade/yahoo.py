# SPDX-License-Identifier: AGPL-3.0-or-later
"""Yahoo Finance's answers as plain data, for the app (see helper.py)."""

import logging
from typing import Any, cast

import yfinance  # pyright: ignore[reportMissingTypeStubs]

from marmalade.config import data_dir

Json = dict[str, Any]
library = cast(Any, yfinance)
logging.getLogger("yfinance").setLevel(logging.CRITICAL)  # a symbol without prices is no error
library.set_tz_cache_location(str(data_dir() / "market-cache"))


def _ticker(symbol: str) -> Any:
    return library.Ticker(symbol)


def info(symbol: str) -> Json:
    """Everything it says about a symbol. Empty when it has no answer."""
    return dict(_ticker(symbol).info or {})


def closes(symbols: list[str], start: str) -> dict[str, list[tuple[str, float]]]:
    """Daily closing prices, with dividends counted as reinvested."""
    frame = library.download(
        symbols, start=start, auto_adjust=True, progress=False, threads=4,
        group_by="column", multi_level_index=True,
    )  # fmt: skip
    if frame is None or frame.empty:
        return {}
    prices = frame["Close"]
    found = {str(name): _dated(prices[name]) for name in prices.columns}
    return {symbol: points for symbol, points in found.items() if points}


def dividends(symbol: str) -> list[tuple[str, float]]:
    return _dated(_ticker(symbol).dividends)


def statements(symbol: str, names: list[str]) -> dict[str, Json]:
    """The lines of a company's statements: when each period ended, and its figures."""
    ticker = _ticker(symbol)
    found: dict[str, Json] = {}
    for name in names:
        table = getattr(ticker, name)
        if table is None or table.empty:
            found[name] = {"ended": [], "rows": {}}
            continue
        found[name] = {
            "ended": [str(day.date()) for day in table.columns],
            "rows": {str(line): [float(v) for v in table.loc[line]] for line in table.index},
        }
    return found


def _dated(series: Any) -> list[tuple[str, float]]:
    return [(str(day.date()), float(value)) for day, value in series.dropna().items()]
