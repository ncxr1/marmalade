# SPDX-License-Identifier: AGPL-3.0-or-later
"""Filings, earnings calls and economic figures from Firecrawl's finance library."""

import json
from collections import OrderedDict
from typing import Any, cast

import httpx2

from marmalade import engine_key
from marmalade.websearch import AGENT, SearchProblem
from marmalade.wire import Json

HOME = "https://api.firecrawl.dev"
NAME = "Firecrawl"
FINDER = ("firecrawl", "find-tools")
OFFERED = 6


def key() -> str | None:
    return engine_key.load(HOME)


def _problem(status: int, said: Json) -> SearchProblem:
    code, reason = str(said.get("code") or ""), said.get("error")
    if isinstance(reason, dict):
        reason = cast(Json, reason).get("message")
    if code == "THIRD_PARTY_DATA_TERMS_REQUIRED":
        where = cast(Json, said.get("requiresAction") or {}).get("url") or "firecrawl.dev"
        return SearchProblem(
            f"This source has terms the user has to accept first, at {where}. Use another one."
        )
    if status == 401:
        return SearchProblem("Firecrawl didn't accept the key.")
    if status == 402:
        return SearchProblem("Firecrawl says this month's credits are used up.")
    if status == 429:
        return SearchProblem("Firecrawl says there are too many lookups right now.")
    return SearchProblem(f"Firecrawl couldn't do it: {reason or code or status}")


def _call(secret: str, provider: str, capability: str, options: Json) -> Json:
    body = {
        "alexandria": {"provider": provider, "capability": capability, "options": options},
    }
    headers = {**AGENT, "Authorization": f"Bearer {secret}"}
    try:
        reply = httpx2.post(f"{HOME}/v2/scrape", json=body, headers=headers, timeout=90)
    except httpx2.HTTPError as error:
        raise SearchProblem("Firecrawl couldn't be reached.") from error
    try:
        said: Any = reply.json()
    except ValueError:
        said = {}
    answer = cast(Json, said) if isinstance(said, dict) else {}
    if reply.status_code != 200 or answer.get("success") is False:
        raise _problem(reply.status_code, answer)
    results = cast(Json, answer.get("data") or {}).get("alexandria")
    first = cast(list[Any], results)[0] if isinstance(results, list) and results else None
    if not isinstance(first, dict):
        raise SearchProblem("Firecrawl gave an answer that can't be read.")
    result = cast(Json, first)
    if failed := result.get("error"):
        detail = cast(Json, failed) if isinstance(failed, dict) else {"error": failed}
        raise _problem(
            0, {**detail, "error": detail.get("message") or detail.get("error") or "no reason"}
        )
    return result


def check(secret: str) -> None:
    """Raises SearchProblem if the key doesn't open the library. Costs nothing."""
    _call(secret, *FINDER, {"categories": ["finance"], "level": "tools", "expand": [], "limit": 1})


# What was found and answered lately, so that nothing is paid for twice.
_offers: dict[tuple[str, str], Json] = {}
_answers: OrderedDict[str, tuple[str, float]] = OrderedDict()
KEPT = 20


def _find(secret: str, **options: Any) -> list[Json]:
    result = _call(
        secret, *FINDER,
        {"categories": ["finance"], "level": "tools", "expand": ["options", "response"], **options},
    )  # fmt: skip
    data = result.get("data")
    items = cast(Json, data).get("items") if isinstance(data, dict) else None
    found = [
        cast(Json, item)
        for item in (cast(list[Any], items) if isinstance(items, list) else [])
        if isinstance(item, dict) and "provider" in item and "capability" in item
    ]
    for item in found:
        _offers[str(item["provider"]), str(item["capability"])] = item
    return found


def find(secret: str, need: str) -> list[Json]:
    """The sources that fit a need, each with its price and what it has to be given."""
    return _find(secret, query=need, limit=OFFERED)


def price(offer: Json) -> str:
    cost = offer.get("creditsCost")
    if cost is None:
        return "price not stated"
    return f"{cost} credits{' for each record' if offer.get('perRecord') else ''}"


def fetch(secret: str, provider: str, capability: str, options: Json) -> tuple[str, float]:
    """What a source says, as text, and what it cost. The same question is only paid for once."""
    asked = json.dumps([provider, capability, options], sort_keys=True)
    if asked in _answers:
        return _answers[asked][0], 0
    if (provider, capability) not in _offers:
        _find(secret, providers=[provider], limit=100)
    if (provider, capability) not in _offers:
        raise SearchProblem(
            f"There is no {provider}/{capability}. Use find_finance_data to see what there is."
        )
    result = _call(secret, provider, capability, options)
    data = result.get("data")
    text = data if isinstance(data, str) else json.dumps(data, ensure_ascii=False, indent=0)
    cost = float(result.get("creditsCost") or 0)
    _answers[asked] = text, cost
    while len(_answers) > KEPT:
        _answers.popitem(last=False)
    return text, cost
