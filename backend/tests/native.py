# SPDX-License-Identifier: AGPL-3.0-or-later
"""Runs the checks against the C++ engine: its test server, a pretend service that holds the
model and gives scripted answers, and a pretend internet."""

import asyncio
import json
import os
import subprocess
import threading
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import replace
from datetime import date
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from types import ModuleType, SimpleNamespace
from typing import Any
from urllib.parse import parse_qsl, urlsplit

import httpx2
import pytest

from marmalade import (
    agent,
    calc,
    chat,
    engines,
    figures,
    gguf,
    hardware,
    helper,
    library,
    plan,
    settings,
    tools,
    websearch,
    wire,
)  # fmt: skip
from marmalade import engine as python_engine
from marmalade.money import (
    accounts,
    backup,
    calendar,
    categories,
    hours,
    insights,
    market,
    portfolio,
    simplefin,
    worth,
)  # fmt: skip
from marmalade.wire import Delta, Request, Target, ToolPart

LOOK_UP, RAM, CARDS = backup.look_up, hardware.ram, hardware.cards
DAYS = {module: module.today for module in (tools, market, portfolio, insights)}
KINDS = {"stock": "EQUITY", "etf": "ETF", "fund": "MUTUALFUND", "crypto": "CRYPTOCURRENCY"}


def _info(symbol: str) -> dict[str, Any]:
    """What a test has Yahoo say, as its library would or as a whole quote."""
    try:
        return dict(market._library().Ticker(symbol).info)
    except AssertionError:
        found = market._fetch_quote(symbol)
    return {} if found is None else {
        "regularMarketPrice": found.price, "regularMarketPreviousClose": found.previous_close,
        "longName": found.name, "quoteType": KINDS[found.kind], "sector": found.sector,
        "currency": found.currency, "exchangeTimezoneName": found.zone,
    }  # fmt: skip


def _pretend(what: str, given: list[Any]) -> Any:
    """What the Python helper and the programs of the computer do for the app."""
    if what == "open":
        return engines.subprocess.Popen([given[0], *given[1]]) and None
    if what == "info":
        return _info(given[0])
    if what == "closes":
        return market._download(given[0], date.fromisoformat(given[1]))
    if what == "dividends":
        return market.dividends(given[0])
    from marmalade import yahoo

    yahoo.library = market._library()
    return yahoo.statements(*given)


def _elsewhere(host: str, method: str, url: str, body: bytes) -> Any:
    """The answer of a site that only gives JSON, or None when it has nothing to say."""
    sent: Any = json.loads(body) if body else {}
    if host == "pretend":
        return {"value": helper.plain(_pretend(url.rsplit("/", 1)[1], sent))}
    if "appliedhorology" in host:
        said = hours._call(sent["params"]["name"], sent["params"]["arguments"])
        return said and {"result": {"structuredContent": said}}
    if "faireconomy" in host:
        return calendar._fetch()
    if backup.look_up is not LOOK_UP:
        return None
    query = dict(parse_qsl(urlsplit(url).query))
    more: dict[str, Any] = {"json": sent} if body else {"params": query}
    return backup.httpx2.request(method, url.split("?")[0], **more).json()


@contextmanager
def _serving(handler: type[BaseHTTPRequestHandler]) -> Iterator[str]:
    server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        yield f"http://127.0.0.1:{server.server_port}"
    finally:
        server.shutdown()
        server.server_close()


class Internet(BaseHTTPRequestHandler):
    """Gives what a test put in place of the network library. The site is the first part of the
    path."""

    def log_message(self, format: str, *args: Any) -> None:
        pass

    def _answer(self) -> None:
        body = self.rfile.read(int(self.headers.get("Content-Length") or 0))
        url = "https:/" + self.path
        headers = {k.lower(): v for k, v in self.headers.items() if k.lower() != "host"}
        host = urlsplit(url).hostname or ""
        plain = ("pretend", "appliedhorology.com", "faireconomy.media", "coingecko.com", "view.com")
        try:
            if host.endswith(plain):
                said = _elsewhere(host, self.command, url, body)
                got = httpx2.Response(200 if said is not None else 404, json=said)
            elif host.endswith("simplefin.org"):
                asked = httpx2.Request(self.command, url, headers=headers, content=body)
                got = simplefin._transport.handle_request(asked)  # type: ignore[union-attr]
                got.read()
            else:
                module: Any = library if host.endswith("firecrawl.dev") else websearch
                more: dict[str, Any] = {"headers": headers}
                if body:
                    more["json"] = json.loads(body)
                elif query := urlsplit(url).query:
                    if "google.com" not in host:
                        url, more["params"] = url.split("?")[0], dict(parse_qsl(query))
                ask = module.httpx2.post if self.command == "POST" else module.httpx2.get
                got = ask(url, **more)
        except (httpx2.HTTPError, AttributeError, AssertionError, market.MarketError):
            self.close_connection = True
            return
        self.send_response(got.status_code)
        for name in ("location", "content-type", "retry-after"):
            if name in got.headers:
                self.send_header(name, got.headers[name])
        self.send_header("Content-Length", str(len(got.content)))
        self.end_headers()
        self.wfile.write(got.content)

    do_GET = do_POST = _answer


@contextmanager
def engine(program: str) -> Iterator[httpx2.Client]:
    with (
        _serving(Internet) as internet,
        subprocess.Popen(
            [program],
            stdout=subprocess.PIPE,
            text=True,
            env=os.environ | {"MARMALADE_INTERNET": internet},
        ) as running,
    ):
        assert running.stdout
        port = running.stdout.readline().strip()
        try:
            with httpx2.Client(base_url=f"http://127.0.0.1:{port}", timeout=60) as client:
                yield client
        finally:
            running.terminate()


def _chunk(delta: Delta) -> bytes:
    said: dict[str, Any] = {}
    if delta.content:
        said["content"] = delta.content
    if delta.reasoning:
        said["reasoning_content"] = delta.reasoning
    if delta.tools:
        said["tool_calls"] = [
            {"index": t.index, "id": t.id, "function": {"name": t.name, "arguments": t.arguments}}
            for t in delta.tools
        ]
    choice = {"delta": said, "finish_reason": "length" if delta.cut_off else None}
    return b"data: " + json.dumps({"choices": [choice]}).encode() + b"\n\n"


@contextmanager
def service() -> Iterator[tuple[str, Callable[[list[list[Delta]]], list[Request]]]]:
    """Its address, and a way to script it. Without a script it gives what a test put in the place
    of the Python call to the model, and without that it isn't there."""
    seen: list[Request] = []
    waiting: list[list[Delta]] = []
    scripted = False
    guard = threading.Lock()

    class Answers(BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: Any) -> None:
            pass

        def _send(self, kind: str, body: bytes) -> None:
            self.send_response(200)
            self.send_header("Content-Type", kind)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def _nobody_home(self) -> bool:
            if scripted or chat.stream_chat is not python_engine.stream_chat:
                return False
            self.close_connection = True
            return True

        def do_GET(self) -> None:
            if self._nobody_home():
                return
            if self.path.endswith("/props"):
                props = {"n_ctx": 131072, "chat_template": "{{ tools }} {{ enable_thinking }}"}
                return self._send("application/json", json.dumps(props).encode())
            self._send("application/json", b'{"data": [{"id": "pretend"}]}')

        def do_POST(self) -> None:
            sent = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            url = f"http://127.0.0.1:{server.server_port}/v1"
            if self._nobody_home():
                return
            with guard:
                asked = Request(
                    target=Target(url, sent.get("model")),
                    messages=sent["messages"],
                    tools=sent.get("tools", []),
                    temperature=sent.get("temperature", 0.3),
                    thinking=(sent.get("chat_template_kwargs") or {}).get("enable_thinking"),
                    max_tokens=sent.get("max_tokens", 0),
                    may_call=sent.get("tool_choice") != "none",
                )
                seen.append(asked)
                answer = waiting.pop(0) if waiting else []
            if not scripted:

                async def listen() -> list[Delta]:
                    return [delta async for delta in chat.stream_chat(asked)]

                try:
                    answer = asyncio.run(listen())
                except wire.EngineError as problem:
                    self.send_response(400)
                    self.end_headers()
                    self.wfile.write(json.dumps({"error": {"message": str(problem)}}).encode())
                    return
            self._send("text/event-stream", b"".join(map(_chunk, answer)) + b"data: [DONE]\n\n")

    server = ThreadingHTTPServer(("127.0.0.1", 0), Answers)
    threading.Thread(target=server.serve_forever, daemon=True).start()

    def use(answers: list[list[Delta]]) -> list[Request]:
        nonlocal scripted
        scripted = True
        waiting.extend(answers)
        return seen

    try:
        yield f"http://127.0.0.1:{server.server_port}/v1", use
    finally:
        server.shutdown()
        server.server_close()


Pieces = Callable[..., Any]


def stand_in(engine: httpx2.Client, test: ModuleType, patch: pytest.MonkeyPatch) -> None:
    """Puts the C++ pieces in the place of the Python ones they were made from."""
    if hasattr(test, "PLAIN"):
        return

    def ask(name: str, *given: Any, problem: type[Exception] = ValueError) -> Any:
        answer = engine.post(f"/probe/{name}", json=given).json()
        if "error" in answer:
            raise problem(answer["error"])
        return answer["value"]

    def keep_waits(request: httpx2.Request) -> None:
        if request.url.path.endswith(("/waits", "/pretend")):
            return
        day = next((m.today() for m, real in DAYS.items() if m.today is not real), None)
        scene = {
            "memory": vars(hardware.memory()),
            "ram": hardware.ram() if hardware.ram is not RAM else None,
            "cards": [vars(c) for c in hardware.cards()] if hardware.cards is not cards else None,
            "today": day and day.isoformat(),
            "minute": 0 if ours._last_used < 0 else 60,
            "engine": os.environ["MARMALADE_ENGINE_URL"],
        }
        if scene != pretended:
            pretended.update(scene)
            engine.post("/probe/pretend", json=[scene])
        now = [
            python_engine.BUSY_WAITS,
            websearch.BUSY_WAITS,
            simplefin.SHORTEST_GAP.total_seconds(),
            tools.QUERY_SECONDS,
        ]
        if now != waits:
            waits[:] = now
            engine.post("/probe/waits", json=now)

    def cards() -> list[hardware.Card]:
        report = hardware.subprocess.run(["nvidia-smi", "-q", "-x"]).stdout
        return [
            hardware.Card(**{**c, "processes": {int(p): n for p, n in c["processes"].items()}})
            for c in ask("cards", report)
        ]

    class Engines:
        """The engine that the C++ side started."""

        _last_used = 0.0

        def running(self) -> SimpleNamespace | None:
            now = ask("running")
            return now and SimpleNamespace(model=now[0])

        def managed(self) -> bool:
            return ask("running") is not None

        def stop(self) -> None:
            ask("stop")

        def stop_if_idle(self, minutes: int) -> bool:
            return ask("stop_if_idle", minutes)

        @property
        def _process(self) -> SimpleNamespace:
            process = Path(f"/proc/{ask('running')[1]}")
            return SimpleNamespace(poll=lambda: None if process.exists() else 0)

        def __getattr__(self, name: str) -> Any:
            return getattr(engines, name)

    ours = Engines()
    if hasattr(test, "engines"):
        patch.setattr(test, "engines", ours)
    pretended: dict[str, Any] = {}
    waits: list[Any] = []
    engine.event_hooks = {"request": [keep_waits]}

    def put(module: Any, name: str, piece: Pieces) -> None:
        old = getattr(module, name)
        patch.setattr(module, name, piece)
        for known, value in list(vars(test).items()):
            if value is old:
                patch.setattr(test, known, piece)

    def parts(found: list[dict[str, Any]]) -> list[ToolPart]:
        return [ToolPart(**one) for one in found]

    def delta(found: dict[str, Any]) -> Delta:
        return Delta(**{**found, "tools": parts(found["tools"])})

    def packed(one: Delta) -> dict[str, Any]:
        return vars(one) | {"tools": [vars(part) for part in one.tools]}

    class Reader:
        """Starts over each time, as nothing stays on the other side."""

        def __init__(self, names: set[str]) -> None:
            self.names, self.given, self.told = sorted(names), list[Any](), 0

        def _more(self, all_of_it: bool) -> list[Delta]:
            found = ask("read", self.names, self.given, all_of_it)
            new, self.told = found[self.told :], len(found)
            return [delta(d) for d in new]

        def read(self, one: Delta) -> list[Delta]:
            self.given.append(packed(one))
            return self._more(False)

        def end(self) -> list[Delta]:
            return self._more(True)

    def with_run(tool: tools.Tool) -> tools.Tool:
        def run(args: dict[str, Any], setup: tools.Setup) -> tools.Result:
            got = ask("tool", tool.name, args, sorted(setup.seen), setup.project, setup.room,
                      setup.abilities.market_data, problem=tools.ToolError)  # fmt: skip
            setup.seen |= set(got["seen"])
            args |= got["args"]
            return tools.Result(got["text"], got["view"])

        return made.setdefault(tool.name, replace(tool, run=run))

    made: dict[str, tools.Tool] = {}

    def available(*given: Any, **more: Any) -> dict[str, tools.Tool]:
        return {name: with_run(tool) for name, tool in known(*given, **more).items()}

    def find_tool(name: str, among: dict[str, tools.Tool]) -> tools.Tool | None:
        return among.get(ask("find_tool", name))

    def read_bank(body: dict[str, Any], today: date) -> simplefin.Answer:
        got = ask("read_bank", body, today.isoformat())
        found: list[simplefin.RemoteAccount] = []
        rows: list[list[Any]] = got["accounts"]
        for row in rows:
            facts, moved, held = row[:7], row[7], row[8]
            found.append(
                simplefin.RemoteAccount(
                    *facts,
                    transactions=[simplefin.RemoteTransaction(*one) for one in moved],
                    holdings=[simplefin.RemoteHolding(*one) for one in held],
                )
            )
        return simplefin.Answer(found, got["notices"])

    known = tools.available
    put(tools, "available", available)
    for group in ("OWN", "MARKET"):
        patch.setattr(tools, group, [with_run(tool) for tool in getattr(tools, group)])
    put(tools, "query", lambda sql, live=False: tuple(
        ask("query", sql, live, problem=tools.ToolError)))  # fmt: skip
    put(calc, "calculate", lambda text: ask("calculate", text, problem=calc.CalcError))
    put(categories, "merchant_of", lambda text: ask("merchant_of", text))
    put(categories, "categorize", lambda *given: ask("categorize", *given))
    put(figures, "unmatched", lambda answer, sources, said=(): ask(
        "unmatched", answer, list(sources), [[text, list(d)] for text, d in said]))  # fmt: skip
    put(figures, "count", lambda answer: ask("count", answer))
    put(agent, "fit", lambda messages, room: tuple(ask("fit", messages, room)))
    put(agent, "unstuck", lambda text: ask("unstuck", text))
    put(agent, "find_tool", find_tool)
    put(simplefin, "claim_url", lambda t: ask("claim_url", t, problem=simplefin.SimpleFinError))
    put(simplefin, "read", read_bank)

    def parse_chunk(text: str) -> Any:
        found = ask("parse_chunk", text, problem=wire.EngineError)
        return found and delta(found)

    put(wire, "Reader", Reader)
    put(
        wire,
        "parse_chunk",
        lambda text: (d := ask("parse_chunk", text, problem=wire.EngineError)) and delta(d),
    )
    put(wire, "written_calls", lambda text, names: parts(ask("written_calls", text, sorted(names))))
    put(python_engine, "parse_models", lambda data: [
        python_engine.Offer(**one) for one in ask("parse_models", data)])  # fmt: skip

    # Prices and the portfolio. The database is the one in the test's own folder.
    put(market, "yahoo_symbol", lambda symbol, kind="": ask("yahoo_symbol", symbol, kind))
    put(market, "quotes", lambda _, symbols, fresh=False: {
        name: market.Quote(**one) for name, one in ask("quotes", list(symbols), fresh).items()
    })  # fmt: skip
    put(market, "history", lambda _, symbols, days: {
        name: [(day, close) for day, close in points]
        for name, points in ask("history", list(symbols), days).items()
    })  # fmt: skip
    put(market, "details", lambda symbol: market.Details(
        **ask("details", symbol, problem=market.MarketError)))  # fmt: skip
    put(hours, "due", lambda *given: ask("due", *given))
    put(hours, "is_open", lambda zone: ask("is_open", zone))
    put(portfolio, "portfolio", lambda _, live, fresh=False: portfolio.Portfolio(
        **ask("portfolio", live, fresh)))  # fmt: skip
    put(portfolio, "performance", lambda _, days: (found := ask("performance", days)) and (
        portfolio.Performance(**found)))  # fmt: skip
    put(insights, "totals", lambda _, live=False: insights.Totals(**ask("totals", live)))
    put(insights, "net_worth_history", lambda _, live=False: [
        insights.Point(**one) for one in ask("net_worth_history", live)])  # fmt: skip
    put(worth, "current_accounts", lambda _, live, hidden=True: [
        accounts.Account(**one) for one in ask("current_accounts", live, hidden)])  # fmt: skip

    # Local models.
    def given(chosen: settings.Settings, about: plan.Situation, **more: Any) -> dict[str, Any]:
        return {
            "settings": chosen.model_dump(),
            "model": about.model and vars(about.model) | {
                "facts": about.model.facts and vars(about.model.facts)},
            "plan": about.engine and about.engine.model_dump(),
            "context": about.running_context, "bank": about.bank_connected,
            "holdings": about.has_holdings, "box": about.sandbox, **more,
        }  # fmt: skip

    put(gguf, "model_facts", lambda path: (found := ask("model_facts", str(path))) and (
        gguf.ModelFacts("tiny", **found)))  # fmt: skip
    put(plan, "plan_engine", lambda model, chosen, memory: plan.EnginePlan(**ask(
        "plan", given(chosen, plan.Situation(model=model), memory=vars(memory)))))  # fmt: skip
    put(plan, "notes", lambda chosen, about: [
        plan.Note(**one) for one in ask("notes", given(chosen, about))])  # fmt: skip
    put(plan, "abilities", lambda chosen, about: plan.Abilities(
        **ask("abilities", given(chosen, about))))  # fmt: skip
    put(hardware, "cards", cards)
