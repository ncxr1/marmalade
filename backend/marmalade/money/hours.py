# SPDX-License-Identifier: AGPL-3.0-or-later
"""Whether a market has been open, from Time Regulator.

Prices only move while their market does, so this decides when they are fetched again. What is
sent is an exchange's code and the time of the last fetch, and nothing about the user.
"""

from datetime import datetime, timedelta
from typing import Any

import httpx2

from marmalade.money.accounts import now

URL = "https://mcp.appliedhorology.com/mcp"
EVERY = timedelta(minutes=5)  # how often at most, while a market is open
UNKNOWN = timedelta(minutes=15)  # when there is no saying whether it was
SETTLE = timedelta(minutes=20)  # after the close, for the last price to come through
SETTLE_FUND = timedelta(hours=4)  # a fund's price is published in the evening
# The calendar of the exchange in each time zone Yahoo names.
CALENDARS = {
    "America/New_York": "XNYS",
    "America/Toronto": "XTSE",
    "Europe/Amsterdam": "XAMS",
    "Europe/Berlin": "XETR",
    "Europe/Brussels": "XBRU",
    "Europe/Dublin": "XDUB",
    "Europe/Lisbon": "XLIS",
    "Europe/London": "XLON",
    "Europe/Oslo": "XOSL",
    "Europe/Paris": "XPAR",
    "Europe/Rome": "XMIL",
}

_answers: dict[tuple[str, ...], tuple[datetime, dict[str, Any] | None]] = {}


def _call(tool: str, arguments: dict[str, str]) -> dict[str, Any] | None:
    """One tool of Time Regulator. None when it can't be reached or won't answer."""
    body = {
        "jsonrpc": "2.0",
        "id": 1,
        "method": "tools/call",
        "params": {"name": tool, "arguments": arguments},
    }
    try:
        reply = httpx2.post(
            URL, json=body, headers={"Accept": "application/json, text/event-stream"}, timeout=4
        )
        result = reply.raise_for_status().json()["result"]
        return None if result.get("isError") else dict(result["structuredContent"])
    except (httpx2.HTTPError, ValueError, KeyError, TypeError):
        return None


def _ask(tool: str, arguments: dict[str, str]) -> dict[str, Any] | None:
    """The same question is only asked again after a few minutes."""
    key = (tool, *arguments.values())
    moment = now()
    for old, (when, _) in list(_answers.items()):
        if moment - when >= EVERY:
            _answers.pop(old, None)
    if key not in _answers:
        _answers[key] = (moment, _call(tool, arguments))
    return _answers[key][1]


def due(zone: str, kind: str, fetched_at: str) -> bool:
    """Whether a price fetched then is worth fetching again."""
    fetched = datetime.fromisoformat(fetched_at)
    age = now() - fetched
    if age < EVERY:
        return False
    if kind == "crypto":
        return True
    if calendar := CALENDARS.get(zone):
        # A price from just after the close may not be the last one yet.
        since = (fetched - (SETTLE_FUND if kind == "fund" else SETTLE)).replace(second=0)
        answer = _ask(
            "staleness",
            {"timestamp": since.isoformat(timespec="seconds"), "max_age": "1s",
             "exchange": calendar},
        )  # fmt: skip
        if answer is not None:
            return bool(answer.get("is_stale"))
    return age >= UNKNOWN


def is_open(zone: str) -> bool | None:
    """Whether the market in this time zone is open now. None if there is no saying."""
    if not (calendar := CALENDARS.get(zone)):
        return None
    answer = _ask("market_status", {"exchange": calendar})
    return None if answer is None else bool(answer.get("is_open"))
