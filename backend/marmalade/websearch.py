# SPDX-License-Identifier: AGPL-3.0-or-later
"""Web search: the model service's own, then services with a key, then Exa's free one."""

import hashlib
import json
import re
import time
from collections import OrderedDict
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field, replace
from typing import Any, cast
from urllib.parse import parse_qs, urlsplit

import httpx2

from marmalade import engine_key
from marmalade import line as lines
from marmalade.settings import Settings, is_local
from marmalade.wire import Json, Target

RESULTS = 6
AGENT = {"User-Agent": "Marmalade"}
LINK = re.compile(r"https?://[^\s<>\"'`|\\^{}]+")
CODE = re.compile(r"```.*?```|`[^`]*`", re.DOTALL)
BUSY_WAITS = (2.0, 5.0, 10.0)  # seconds between tries when every service is too busy
LONGEST_LINK = 200  # characters; a longer one gets a short name for the model
PICTURE = re.compile(r"!\[[^\]]*\]\([^)]*\)")


class SearchProblem(Exception):
    """The web couldn't be searched or read. The message is meant for the user."""


class TooBusy(SearchProblem):
    """The service takes no more searches for the moment."""


@dataclass(frozen=True)
class Found:
    title: str
    url: str
    text: str = ""
    date: str = ""


@dataclass(frozen=True)
class Page:
    url: str
    title: str
    text: str


@dataclass(frozen=True)
class Service:
    id: str
    name: str
    home: str  # where its questions go, which is also what its key is saved for
    search: Callable[["Service", str], list[Found]]
    read: Callable[["Service", str], Page]
    key: str | None = field(default=None, repr=False)


def _refused(service: Service, status: int) -> SearchProblem:
    if status in (401, 403):
        return SearchProblem(f"{service.name} didn't accept the key.")
    if status in (402, 432, 433):
        return SearchProblem(f"{service.name} says what your plan includes is used up.")
    if status == 429:
        return TooBusy(f"{service.name} says there are too many searches right now.")
    return SearchProblem(f"{service.name} answered with an error ({status}).")


def ask(
    service: Service, method: str, url: str, headers: Json, body: Json | None = None,
    params: Json | None = None, seconds: float = 20,
) -> httpx2.Response:  # fmt: skip
    """One request to a service. Raises SearchProblem for anything but a good answer."""
    line = lines.at(service.home)
    while True:
        line.enter_in_thread()
        turned_down = False
        try:
            reply = httpx2.request(
                method, url, headers={**AGENT, **headers}, json=body, params=params, timeout=seconds
            )
            turned_down = reply.status_code == 429
        except httpx2.HTTPError as error:
            raise SearchProblem(f"{service.name} couldn't be reached.") from error
        finally:
            others = line.leave(turned_down)
        if reply.status_code == 200:
            return reply
        if not (turned_down and others):
            raise _refused(service, reply.status_code)


def _items(value: Any) -> list[Json]:
    listed = cast(list[Any], value) if isinstance(value, list) else []
    return [cast(Json, item) for item in listed if isinstance(item, dict)]


def _json(reply: httpx2.Response, service: Service) -> Json:
    try:
        value: Any = reply.json()
    except ValueError as error:
        raise SearchProblem(f"{service.name} gave an answer that can't be read.") from error
    return cast(Json, value) if isinstance(value, dict) else {}


def _nothing_there(service: Service, url: str) -> SearchProblem:
    return SearchProblem(f"{service.name} couldn't read {url}.")


# --- The search that comes with a model ---


def _own_search(service: Service, query: str) -> list[Found]:
    body = {"query": query, "num_results": RESULTS}
    data = _json(
        ask(service, "POST", f"{service.home}/tools/web_search", _bearer(service), body), service
    )
    return [
        Found(str(r.get("title") or ""), str(r.get("url") or ""), str(r.get("snippet") or ""))
        for r in _items(data.get("results"))
    ]


def _own_read(service: Service, url: str) -> Page:
    body = {"url": url, "max_chars": 40000}
    data = _json(
        ask(service, "POST", f"{service.home}/tools/web_fetch", _bearer(service), body), service
    )
    page = cast(Json, data.get("page") or {})
    text = str(page.get("markdown") or "")
    if not text.strip():
        raise _nothing_there(service, url)
    return Page(url, str(page.get("title") or ""), text)


def _bearer(service: Service) -> Json:
    return {"Authorization": f"Bearer {service.key}"}


# Whether the service that runs the model has a search, by address and key, and until when that
# answer counts.
_offers: dict[Target, tuple[bool, float]] = {}


def comes_with(target: Target) -> bool:
    """Whether the service that runs the model can also search the web. It is asked with an empty
    search, which costs nothing: one that can search says what is missing."""
    known = _offers.get(target)
    if known and time.monotonic() < known[1]:
        return known[0]
    try:
        reply = httpx2.post(
            f"{target.url}/tools/web_search", json={}, headers={**AGENT, **target.headers()},
            timeout=6,
        )  # fmt: skip
        able = reply.status_code in (400, 422) and "query" in reply.text
        lasts = 24 * 3600.0
    except httpx2.HTTPError:
        able, lasts = False, 60.0
    _offers[target] = able, time.monotonic() + lasts
    return able


# --- TinyFish ---


def _tinyfish_key(service: Service) -> Json:
    return {"X-API-Key": service.key or ""}


def _tinyfish_search(service: Service, query: str) -> list[Found]:
    reply = ask(service, "GET", service.home, _tinyfish_key(service), params={"query": query})
    return [
        Found(
            str(r.get("title") or ""), str(r.get("url") or ""), str(r.get("snippet") or ""),
            str(r.get("date") or ""),
        )
        for r in _items(_json(reply, service).get("results"))[:RESULTS]
    ]  # fmt: skip


def _tinyfish_read(service: Service, url: str) -> Page:
    body = {"urls": [url], "format": "markdown"}
    reply = ask(
        service, "POST", "https://api.fetch.tinyfish.ai", _tinyfish_key(service), body, seconds=90
    )
    for result in _items(_json(reply, service).get("results")):
        if text := str(result.get("text") or "").strip():
            return Page(url, str(result.get("title") or ""), text)
    raise _nothing_there(service, url)


# --- Tavily ---


def _tavily_search(service: Service, query: str) -> list[Found]:
    body = {"query": query, "max_results": RESULTS}
    reply = ask(service, "POST", f"{service.home}/search", _bearer(service), body)
    return [
        Found(
            str(r.get("title") or ""), str(r.get("url") or ""), str(r.get("content") or ""),
            str(r.get("published_date") or ""),
        )
        for r in _items(_json(reply, service).get("results"))
    ]  # fmt: skip


def _tavily_read(service: Service, url: str) -> Page:
    reply = ask(service, "POST", f"{service.home}/extract", _bearer(service), {"urls": [url]})
    for result in _items(_json(reply, service).get("results")):
        if text := str(result.get("raw_content") or "").strip():
            return Page(url, "", text)
    raise _nothing_there(service, url)


# --- Exa, which answers with or without a key ---


def _exa(service: Service, tool: str, arguments: Json) -> str:
    body = {
        "jsonrpc": "2.0", "id": 1, "method": "tools/call",
        "params": {"name": tool, "arguments": arguments},
    }  # fmt: skip
    headers = {"Accept": "application/json, text/event-stream"}
    if service.key:
        headers["x-api-key"] = service.key
    reply = ask(service, "POST", f"{service.home}/mcp", headers, body)
    lines = [x.removeprefix("data:").strip() for x in reply.text.splitlines() if x[:5] == "data:"]
    try:
        result: Json = json.loads(lines[-1] if lines else reply.text)["result"]
        text = "\n".join(str(part.get("text") or "") for part in _items(result["content"]))
    except (ValueError, KeyError, TypeError) as error:
        raise SearchProblem(f"{service.name} gave an answer that can't be read.") from error
    if result.get("isError") or re.match(r"[\w ]*error \(\d{3}\)", text):
        status = re.search(r"\b([45]\d\d)\b", text)
        if status is None:
            raise SearchProblem(f"{service.name} couldn't do that.")
        raise _refused(service, int(status[1]))
    return text


def _line(block: str, name: str) -> str:
    match = re.search(rf"^{name}: (.*)$", block, re.MULTILINE)
    value = match[1].strip() if match else ""
    return "" if value == "N/A" else value


def _exa_search(service: Service, query: str) -> list[Found]:
    text = _exa(
        service, "web_search_exa", {"query": query, "objective": query, "numResults": RESULTS}
    )
    found: list[Found] = []
    for block in re.split(r"\n+---\n+(?=Title: )", text):
        head, _, body = block.partition("\nHighlights:\n")
        if url := _line(head, "URL"):
            found.append(Found(_line(head, "Title"), url, body, _line(head, "Published")[:10]))
    return found


def _exa_read(service: Service, url: str) -> Page:
    text = _exa(service, "web_fetch_exa", {"urls": [url], "maxCharacters": 40000})
    text = re.sub(r"\n*\[Showing characters [^\]]*\]?\s*$", "", text).strip()
    head = re.match(r"# (.*)\nURL: .*\n*", text)
    if head:
        text = text[head.end() :]
    if not text:
        raise _nothing_there(service, url)
    return Page(url, head[1] if head else "", text)


EXA = Service("exa", "Exa", "https://mcp.exa.ai", _exa_search, _exa_read)
# The ones that take a key, in the order they are used.
KEYED = (
    Service(
        "tinyfish", "TinyFish", "https://api.search.tinyfish.ai", _tinyfish_search, _tinyfish_read
    ),
    EXA,
    Service("tavily", "Tavily", "https://api.tavily.com", _tavily_search, _tavily_read),
)


def services(settings: Settings, target: Target) -> list[Service]:
    """What can be searched with right now, best first. When one can't answer, the next does."""
    if not settings.web_search:
        return []
    found: list[Service] = []
    away = settings.engine_source == "external" and not is_local(target.url)
    if away and target.key and comes_with(target):
        name = urlsplit(target.url).hostname or target.url
        found.append(Service("own", name, target.url, _own_search, _own_read, target.key))
    found += [replace(s, key=key) for s in KEYED if (key := engine_key.load(s.home))]
    found.append(replace(EXA, id="free", name="Exa (no key)"))
    chosen = [s for s in found if s.id == settings.search_service]
    # A choice whose key was taken away again falls back to what there is.
    return chosen or found


def check(service: Service) -> None:
    """Raises SearchProblem if a key doesn't work."""
    if service.id == "tavily":  # it has a question that costs nothing
        ask(service, "GET", f"{service.home}/usage", _bearer(service))
    else:
        service.search(service, "Bank of Canada")


# --- What the assistant uses ---


def _host(url: str) -> str:
    try:
        return urlsplit(url).hostname or ""
    except ValueError:  # pages and models come up with addresses that can't be one
        return ""


def _google(url: str) -> bool:
    return f".{_host(url)}".endswith(".google.com")


def _real_address(url: str) -> str:
    """Where a link that goes through Google leads. Those are too long for a model to copy without
    a slip. Google is only asked when the link itself doesn't say."""
    if not _google(url) or (parts := urlsplit(url)).path not in ("/goto", "/url"):
        return url
    for name in ("url", "q"):
        for value in parse_qs(parts.query).get(name, []):
            if value.startswith(("https://", "http://")):
                return value
    try:
        reply = httpx2.get(url, headers=AGENT, timeout=6, follow_redirects=False)
    except httpx2.HTTPError:
        return url
    leads = str(reply.headers.get("location") or "")
    return leads if leads.startswith(("https://", "http://")) and not _google(leads) else url


def site(url: str) -> str:
    return (_host(url) or url).removeprefix("www.")


def links(text: str) -> set[str]:
    """Every web address in a text, without the punctuation that follows it."""
    found: set[str] = set()
    for match in LINK.findall(text):
        url = match.rstrip(".,;:!?*_")
        while url and url[-1] in ")]" and url.count(url[-1]) > url.count("(["[")]".index(url[-1])]):
            url = url[:-1].rstrip(".,;:!?*_")
        found.add(url)
    return found


class ShortLinks:
    """Short names for very long addresses while a model works with them. It can't copy those
    without a slip, and may get stuck in one."""

    def __init__(self) -> None:
        self._full: dict[str, str] = {}

    def shorten(self, text: str) -> str:
        for url in sorted(links(text), key=len, reverse=True):
            if len(url) > LONGEST_LINK:
                short = (
                    f"{'/'.join(url.split('/')[:3])}/{hashlib.sha256(url.encode()).hexdigest()[:8]}"
                )
                self._full[short] = url
                text = text.replace(url, short)
        return text

    def restore(self, text: str) -> str:
        for short, url in self._full.items():
            text = text.replace(short, url)
        return text


def _same(url: str) -> str:
    """An address without what doesn't change where it leads."""
    return re.sub(r"^https?://(www\.)?", "", url.partition("#")[0]).rstrip("/")


def unknown(text: str, seen: set[str]) -> list[str]:
    """The links in an answer that no search, page or message had."""
    known = {_same(url) for url in seen}
    return sorted(url for url in links(CODE.sub(" ", text)) if _same(url) not in known)


def _first_answer[T](
    using: list[Service], job: Callable[[Service], T], empty: str
) -> tuple[T, Service]:
    problems: dict[str, SearchProblem] = {}
    for wait in (*BUSY_WAITS, None):
        busy: list[Service] = []
        for service in using:
            try:
                if answer := job(service):
                    return answer, service
            except SearchProblem as problem:
                problems[service.name] = problem
                if isinstance(problem, TooBusy):
                    busy.append(service)
        if wait is None or not busy:
            break
        using = busy  # the others already gave their answer
        time.sleep(wait)
    raise SearchProblem(" ".join(map(str, problems.values())) or empty)


def search(using: list[Service], query: str) -> tuple[list[Found], Service]:
    def job(service: Service) -> list[Found]:
        listed = service.search(service, query)
        with ThreadPoolExecutor(RESULTS) as pool:
            addresses = list(pool.map(_real_address, [r.url for r in listed]))
        found = [replace(r, url=url) for r, url in zip(listed, addresses, strict=True)]
        return [r for r in found if r.url.startswith(("https://", "http://"))]

    return _first_answer(using, job, "Nothing was found. Try other words.")


_pages: OrderedDict[str, tuple[Page, str]] = OrderedDict()  # read lately, and by which service
KEPT = 20


def read(using: list[Service], url: str) -> tuple[Page, str]:
    """A page as text and the name of the service that read it."""
    if url not in _pages:
        page, service = _first_answer(using, lambda s: s.read(s, url), f"{url} couldn't be read.")
        text = re.sub(r"\n{3,}", "\n\n", PICTURE.sub("", page.text)).strip()
        _pages[url] = replace(page, text=text), service.name
        while len(_pages) > KEPT:
            _pages.popitem(last=False)
    return _pages[url]
