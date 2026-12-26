# SPDX-License-Identifier: AGPL-3.0-or-later
"""This week's economic events and what is expected of them, from Forex Factory's public list."""

from datetime import datetime, timedelta
from typing import Any, cast

import httpx2
from pydantic import BaseModel, ValidationError

from marmalade.money.accounts import now

URL = "https://nfs.faireconomy.media/ff_calendar_thisweek.json"
EVERY = timedelta(hours=1)  # the list changes a few times a day, and asks not to be read often


class CalendarError(Exception):
    """The events could not be fetched. The message is meant for the user."""


class Event(BaseModel):
    title: str
    currency: str
    at: str  # with its time zone
    impact: str  # High, Medium, Low or Holiday
    forecast: str = ""
    previous: str = ""


_kept: tuple[datetime, list[Event]] | None = None


def _fetch() -> Any:
    reply = httpx2.get(URL, headers={"User-Agent": "Marmalade"}, timeout=10)
    return reply.raise_for_status().json()


def this_week() -> list[Event]:
    global _kept
    if _kept and now() - _kept[0] < EVERY:
        return _kept[1]
    try:
        listed = _fetch()
        found = [
            Event(
                title=str(e["title"]),
                currency=str(e["country"]).upper(),
                at=datetime.fromisoformat(str(e["date"])).isoformat(),
                impact=str(e["impact"]),
                forecast=str(e.get("forecast") or ""),
                previous=str(e.get("previous") or ""),
            )
            for e in cast(list[dict[str, Any]], listed)
        ]
    except (httpx2.HTTPError, ValueError, KeyError, TypeError, ValidationError) as error:
        raise CalendarError("Forex Factory didn't answer. Try again later.") from error
    _kept = now(), found
    return found
