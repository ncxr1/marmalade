# SPDX-License-Identifier: AGPL-3.0-or-later
"""Market prices and company figures from Yahoo Finance, through yfinance. What it has no answer
for comes from backup.py.

Only used while market data is turned on. What is sent is the ticker symbols asked about, and
never amounts, shares or anything else about the user.
"""

import logging
import math
import re
import sqlite3
from collections.abc import Iterable
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, date, datetime, timedelta
from typing import Any, Literal

from pydantic import BaseModel

from marmalade.config import data_dir
from marmalade.money import backup, hours
from marmalade.money.accounts import now, today

BENCHMARK = "SPY"
BENCHMARK_ZONE = "America/New_York"
SYMBOL = re.compile(r"^[A-Z0-9^][A-Z0-9.\-=^]{0,14}$")
RANGES = {"1m": 31, "3m": 92, "6m": 183, "1y": 366, "5y": 1827}
SPOKEN = {"1m": "month", "3m": "3 months", "6m": "6 months", "1y": "year", "5y": "5 years"}
YAHOO = "Yahoo Finance"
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
    zone: str = ""  # the exchange's time zone
    source: str = YAHOO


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


KINDS = {
    "EQUITY": "stock", "ETF": "etf", "MUTUALFUND": "fund", "CRYPTOCURRENCY": "crypto",
    "MONEYMARKET": "cash",
}  # fmt: skip


def _kind(info: dict[str, Any]) -> str:
    if info.get("category") == "Ultrashort Bond":  # Treasury bills and the like
        return "equivalent"
    return KINDS.get(str(info.get("quoteType")), "other")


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
        kind=_kind(info),
        sector=str(info.get("sector") or ""),
        currency=str(info.get("currency") or "USD"),
        price=price,
        previous_close=_number(info.get("regularMarketPreviousClose") or info.get("previousClose")),
        fetched_at=now().isoformat(timespec="seconds"),
        zone=str(info.get("exchangeTimezoneName") or ""),
    )


def _find_quote(symbol: str, old: Quote | None) -> Quote | None:
    """From Yahoo, or from elsewhere when it has no answer."""
    quote = _fetch_quote(symbol)
    if quote is not None or (other := backup.look_up(symbol)) is None:
        return quote
    fields = {key: other[key] for key in ("price", "previous_close", "currency", "source")}
    fields["fetched_at"] = now().isoformat(timespec="seconds")
    if old is not None:  # Yahoo has answered before, and knew more about it
        return old.model_copy(update=fields)
    return Quote(
        symbol=symbol,
        name=str(other["name"])[:80],
        kind=other["kind"],
        sector=other["sector"],
        zone="" if other["kind"] == "crypto" else BENCHMARK_ZONE,
        **fields,
    )


def saved_quotes(conn: sqlite3.Connection) -> dict[str, Quote]:
    rows = conn.execute("SELECT * FROM quotes").fetchall()
    return {r["symbol"]: Quote(**{k: r[k] for k in Quote.model_fields}) for r in rows}


# What nobody had anything for, and when, so that it isn't asked about on every look.
_nothing: dict[str, datetime] = {}


def _asked_lately(key: str) -> bool:
    return key in _nothing and now() - _nothing[key] < hours.EVERY


def quotes(
    conn: sqlite3.Connection, symbols: Iterable[str], fresh: bool = False
) -> dict[str, Quote]:
    """Quotes for Yahoo symbols, fetched again when their market has been open since. When a
    fetch fails the last saved quote is given, with its real time on it."""
    wanted = [s for s in dict.fromkeys(symbols) if SYMBOL.match(s)]
    saved = saved_quotes(conn)

    def due(symbol: str) -> bool:
        if _asked_lately(symbol):
            return False
        old = saved.get(symbol)
        return old is None or hours.due(old.zone, old.kind, old.fetched_at)

    stale = [s for s in wanted if fresh or due(s)]
    if stale:
        with ThreadPoolExecutor(4) as pool:
            olds = [saved.get(symbol) for symbol in stale]
            found = [q for q in pool.map(_find_quote, stale, olds) if q]
        with conn:
            conn.executemany(
                "INSERT OR REPLACE INTO quotes (symbol, name, kind, sector, currency, price, "
                "previous_close, fetched_at, zone, source) VALUES (:symbol, :name, :kind, "
                ":sector, :currency, :price, :previous_close, :fetched_at, :zone, :source)",
                [q.model_dump() for q in found],
            )
        saved.update({q.symbol: q for q in found})
        for symbol in set(stale) - {q.symbol for q in found}:
            _nothing[symbol] = now()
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
    """Daily closing prices, with dividends counted as reinvested. Fetched again when the
    market has been open since."""
    wanted = [s for s in dict.fromkeys(symbols) if SYMBOL.match(s)]
    since = today() - timedelta(days=days)
    known = {r["symbol"]: r for r in conn.execute("SELECT * FROM price_ranges")}
    quoted = saved_quotes(conn)
    moment = now()

    def missing(symbol: str) -> bool:
        if _asked_lately(f"history {symbol} {since}"):
            return False
        row = known.get(symbol)
        if row is None or row["since"] > since.isoformat():
            return True
        quote = quoted.get(symbol)
        zone = BENCHMARK_ZONE if symbol == BENCHMARK else quote.zone if quote else ""
        return hours.due(zone, quote.kind if quote else "", row["fetched_at"])

    needed = [s for s in wanted if missing(s)]
    if needed:
        found = _download(needed, since)
        with conn:
            for symbol in needed:
                points = found.get(symbol) or backup.past(symbol, since)
                if not points:
                    _nothing[f"history {symbol} {since}"] = moment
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
        "Total Revenue", "Operating Revenue", "Net Interest Income", "Gross Profit",
        "Operating Income", "Net Income", "Diluted EPS", "Dividend Per Share", "EBITDA",
    ],
    "balance_sheet": [
        "Cash Cash Equivalents And Short Term Investments", "Total Assets", "Total Debt",
        "Total Liabilities Net Minority Interest", "Stockholders Equity", "Net Loan",
        "Ordinary Shares Number",
    ],
    "cashflow": [
        "Operating Cash Flow", "Capital Expenditure", "Free Cash Flow",
        "Repurchase Of Capital Stock", "Cash Dividends Paid",
    ],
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


class Fact(BaseModel):
    name: str
    value: float | str
    unit: Literal["price", "money", "percent", "number", "date", "text"]


class Grown(BaseModel):
    name: str
    quarter: float | None  # as a fraction, against the same quarter a year before
    year: float | None


class Growth(BaseModel):
    quarter: str | None  # the day the latest one ended
    year: str | None
    rows: list[Grown]


class Details(BaseModel):
    symbol: str
    name: str
    kind: str
    currency: str
    sector: str = ""
    industry: str = ""
    about: str = ""
    facts: list[Fact]
    more: list[Fact] = []  # what only the assistant needs
    growth: Growth | None = None
    source: str = YAHOO
    fetched_at: str


# Yahoo's name, ours, the unit, and what to multiply by to get it.
Line = tuple[str, str, Literal["price", "money", "percent", "number", "date", "text"], float]
COMPANY: list[Line] = [
    ("marketCap", "Market value", "money", 1),
    ("trailingPE", "P/E, last 12 months", "number", 1),
    ("forwardPE", "P/E, next 12 months", "number", 1),
    ("trailingEps", "Earnings per share", "price", 1),
    ("dividendYield", "Dividend yield", "percent", 1),
    ("dividendRate", "Dividend per share, yearly", "price", 1),
    ("exDividendDate", "Ex-dividend date", "date", 1),
    ("totalRevenue", "Revenue, last 12 months", "money", 1),
    ("profitMargins", "Profit margin", "percent", 100),
    ("earningsTimestampStart", "Next earnings", "date", 1),
]
COMPARED: list[Line] = [
    ("priceToBook", "Price to book", "number", 1),
    ("returnOnEquity", "Return on equity", "percent", 100),
    ("enterpriseToEbitda", "EV/EBITDA", "number", 1),
]
MORE: list[Line] = [
    ("fullExchangeName", "Exchange", "text", 1),
    *COMPARED,
    ("bookValue", "Book value per share", "price", 1),
    ("payoutRatio", "Earnings paid out as dividends", "percent", 100),
    ("epsCurrentYear", "Expected earnings per share, this year", "price", 1),
    ("forwardEps", "Expected earnings per share, next year", "price", 1),
    ("freeCashflow", "Free cash flow, last 12 months", "money", 1),
    ("heldPercentInsiders", "Held by insiders", "percent", 100),
    ("targetLowPrice", "Analysts' lowest price target", "price", 1),
    ("targetMeanPrice", "Analysts' average price target", "price", 1),
    ("targetHighPrice", "Analysts' highest price target", "price", 1),
    ("numberOfAnalystOpinions", "Analysts with a target", "text", 1),
]
FUND: list[Line] = [
    ("netExpenseRatio", "Yearly fee", "percent", 1),
    ("yield", "Yield", "percent", 100),
    ("totalAssets", "Fund size", "money", 1),
    ("ytdReturn", "Return this year", "percent", 1),
    ("threeYearAverageReturn", "3-year return, per year", "percent", 100),
    ("fiveYearAverageReturn", "5-year return, per year", "percent", 100),
    ("category", "Category", "text", 1),
    ("fundFamily", "Run by", "text", 1),
]
COIN: list[Line] = [
    ("marketCap", "Market value", "money", 1),
    ("circulatingSupply", "Coins in circulation", "number", 1),
    ("volume24Hr", "Traded in the last day", "money", 1),
]
EVERYTHING: list[Line] = [
    ("fiftyTwoWeekLow", "52-week low", "price", 1),
    ("fiftyTwoWeekHigh", "52-week high", "price", 1),
]
MOVES: list[Line] = [("beta", "Beta", "number", 1), ("beta3Year", "Beta", "number", 1)]


def _facts(info: dict[str, Any], lines: list[Line]) -> list[Fact]:
    found: list[Fact] = []
    for key, name, unit, times in lines:
        given = info.get(key)
        if unit == "text":
            if given:
                found.append(Fact(name=name, value=str(given), unit=unit))
        elif (number := _number(given)) is not None:
            value: float | str = number * times
            if unit == "date":
                value = datetime.fromtimestamp(number, UTC).date().isoformat()
                if key == "earningsTimestampStart" and value < today().isoformat():
                    continue  # the next one isn't known yet
            found.append(Fact(name=name, value=value, unit=unit))
    return found


# Ours, Yahoo's for the latest quarter, and the lines of the yearly statement.
GROWS = [
    ("Revenue", "revenueGrowth", ("Total Revenue", "Operating Revenue")),
    ("Earnings", "earningsQuarterlyGrowth", ("Net Income",)),
    ("Earnings per share", "earningsGrowth", ("Diluted EPS",)),
]


def _growth(info: dict[str, Any], ticker: Any) -> Growth | None:
    try:
        table = ticker.income_stmt
        years = list(table.columns)[:2]
    except Exception:
        table, years = None, []

    def yearly(lines: tuple[str, ...]) -> float | None:
        if table is None or len(years) < 2:
            return None
        line = next((x for x in lines if x in table.index), None)
        if line is None:
            return None
        after, before = (_number(table.at[line, y]) for y in years)
        # From a loss there is no saying by how many percent it grew.
        return after / before - 1 if after is not None and before and before > 0 else None

    rows = [
        Grown(name=name, quarter=_number(info.get(key)), year=yearly(lines))
        for name, key, lines in GROWS
    ]
    rows = [r for r in rows if r.quarter is not None or r.year is not None]
    ended = _number(info.get("mostRecentQuarter"))
    return (
        Growth(
            quarter=datetime.fromtimestamp(ended, UTC).date().isoformat() if ended else None,
            year=years[0].date().isoformat() if any(r.year is not None for r in rows) else None,
            rows=rows,
        )
        if rows
        else None
    )


def _yahoo_details(symbol: str) -> Details | None:
    try:
        ticker = _library().Ticker(symbol)
        info: dict[str, Any] = ticker.info or {}
    except Exception:
        return None
    kind = _kind(info)
    currency = str(info.get("currency") or "USD")
    rate, price = _number(info.get("dividendRate")), _number(info.get("currentPrice"))
    # Yahoo gives some yields as 0.02 and others as 2.0. This can't be used for a price in pence.
    if rate and price and currency.isupper() and currency != "ILA":
        info["dividendYield"] = rate / price * 100
    lines = {"stock": COMPANY, "crypto": COIN, "etf": FUND, "fund": FUND, "equivalent": FUND}.get(
        kind, []
    )
    facts = _facts(info, [*lines, *EVERYTHING, *(MOVES if kind != "crypto" else [])])
    if not facts:
        return None
    return Details(
        symbol=symbol,
        name=str(info.get("longName") or info.get("shortName") or symbol),
        kind=kind,
        currency=currency,
        sector=str(info.get("sector") or ""),
        industry=str(info.get("industry") or ""),
        about=str(info.get("longBusinessSummary") or info.get("description") or ""),
        facts=facts,
        more=_facts(info, MORE) if kind == "stock" else [],
        growth=_growth(info, ticker) if kind == "stock" else None,
        fetched_at=now().isoformat(timespec="seconds"),
    )


BACKUP: list[Line] = [
    ("size", "Market value", "money", 1),
    ("pe", "P/E, last 12 months", "number", 1),
    ("yield", "Dividend yield", "percent", 1),
    ("supply", "Coins in circulation", "number", 1),
    ("low", "52-week low", "price", 1),
    ("high", "52-week high", "price", 1),
    ("peak", "Highest price ever", "price", 1),
    ("beta", "Beta", "number", 1),
]
_details: dict[str, tuple[datetime, Details]] = {}
DETAILS_EVERY = timedelta(hours=1)


def details(symbol: str) -> Details:
    """What a stock, fund or coin is, and its main figures."""
    if not SYMBOL.match(symbol):
        raise MarketError(f"{symbol} isn't a ticker symbol.")
    if symbol in _details and now() - _details[symbol][0] < DETAILS_EVERY:
        return _details[symbol][1]
    found = _yahoo_details(symbol)
    if found is None and (other := backup.look_up(symbol)):
        found = Details(
            symbol=symbol,
            fetched_at=now().isoformat(timespec="seconds"),
            facts=_facts(other, BACKUP),
            **{k: other[k] for k in ("name", "kind", "currency", "sector", "industry", "source")},
        )
    if found is None:
        raise MarketError(f"There is nothing on {symbol} right now.")
    _details[symbol] = now(), found
    return found


def fact_text(fact: Fact, currency: str) -> str:
    if isinstance(fact.value, str):
        return fact.value
    if fact.unit == "percent":
        return f"{fact.value:.2f}%"
    sign = "$" if currency == "USD" else f"{currency} "
    if fact.unit == "price":
        return f"{sign}{fact.value:,.2f}" if fact.value >= 1 else f"{sign}{fact.value:.4g}"
    before = sign if fact.unit == "money" else ""
    for size, word in ((1e12, "trillion"), (1e9, "billion"), (1e6, "million")):
        if abs(fact.value) >= size:
            return f"{before}{fact.value / size:,.2f} {word}"
    return f"{before}{fact.value:,.2f}"


class Financials(BaseModel):
    symbol: str
    name: str
    currency: str
    periods: list[str]
    rows: list[tuple[str, list[float | None]]]
    facts: dict[str, float]


def dividends(symbol: str) -> list[tuple[str, float]]:
    """What one share has been paid, oldest first."""
    if not SYMBOL.match(symbol):
        raise MarketError(f"{symbol} isn't a ticker symbol.")
    try:
        paid = _library().Ticker(symbol).dividends
        return [(d.date().isoformat(), float(v)) for d, v in paid.items() if math.isfinite(v)]
    except Exception as error:
        raise MarketError("Yahoo Finance didn't answer. Try again in a moment.") from error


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
    if "Total Revenue" in dict(rows):  # banks only have the other one
        rows = [row for row in rows if row[0] != "Operating Revenue"]
    known = [n for n in range(len(columns)) if any(values[n] is not None for _, values in rows)]
    columns = [columns[n] for n in known]
    rows = [(line, [values[n] for n in known]) for line, values in rows]
    facts = {label: n for key, label in RATIOS.items() if (n := _number(info.get(key))) is not None}
    return Financials(
        symbol=symbol,
        name=str(info.get("longName") or symbol),
        currency=str(info.get("financialCurrency") or "USD"),
        periods=[c.date().isoformat() for c in columns],
        rows=rows,
        facts=facts,
    )


class Basis(BaseModel):
    """What a valuation starts from. Amounts are for one share unless they say otherwise."""

    name: str
    currency: str
    price: float
    lends: bool  # a bank or an insurer, for which Yahoo has no free cash flow
    earned: float | None  # over the last 12 months
    expected: float | None  # next year
    book: float | None
    returns: float | None  # on equity, as a fraction
    paid_out: float
    cash_flow: float | None  # the whole company's, like the ones below
    net_debt: float
    shares: float | None


def basis(symbol: str) -> Basis:
    if not SYMBOL.match(symbol):
        raise MarketError(f"{symbol} isn't a ticker symbol.")
    try:
        info: dict[str, Any] = _library().Ticker(symbol).info or {}
    except Exception as error:
        raise MarketError("Yahoo Finance didn't answer. Try again in a moment.") from error

    def get(*keys: str) -> float | None:
        return next((n for key in keys if (n := _number(info.get(key))) is not None), None)

    price = get("currentPrice", "regularMarketPrice")
    if info.get("quoteType") != "EQUITY" or not price:
        raise MarketError(f"{symbol} isn't a company with a share price on Yahoo Finance.")
    currency = str(info.get("currency") or "USD")
    if currency != str(info.get("financialCurrency") or currency):
        raise MarketError(f"{symbol} reports in another currency than its shares trade in.")
    cash_flow = get("freeCashflow")
    return Basis(
        name=str(info.get("longName") or symbol),
        currency=currency,
        price=price,
        lends=cash_flow is None and info.get("sector") == "Financial Services",
        earned=get("trailingEps"),
        expected=get("forwardEps"),
        book=get("bookValue"),
        returns=get("returnOnEquity"),
        paid_out=min(max(get("payoutRatio") or 0, 0), 1),
        cash_flow=cash_flow,
        net_debt=(get("totalDebt") or 0) - (get("totalCash") or 0),
        shares=get("impliedSharesOutstanding", "sharesOutstanding"),
    )
