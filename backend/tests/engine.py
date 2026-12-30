# SPDX-License-Identifier: AGPL-3.0-or-later
"""The app's engine as the tests use it: its test server (native/tests), a pretend service that
holds the model, and a pretend internet."""

import json
import os
import sqlite3
import subprocess
import threading
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, cast
from urllib.parse import parse_qsl, urlsplit

import httpx2
import pandas
import sqlcipher3  # pyright: ignore[reportMissingTypeStubs]

from marmalade import helper, yahoo

ROOT = Path(__file__).resolve().parents[2]
PROGRAM = os.environ.get("MARMALADE_ENGINE", str(ROOT / "native" / "build" / "engine_server"))
ROOMY = {"ram_free": 16000, "ram_total": 16000, "gpu_free": 6000, "gpu_total": 6000}


class Refused(Exception):
    """What the engine said instead of doing what it was asked."""


class Row(dict[str, Any]):
    """An answer whose parts can be read as row.name."""

    def __getattr__(self, name: str) -> Any:
        try:
            return self[name]
        except KeyError:
            raise AttributeError(name) from None


# --- What goes to a model and comes back ---


@dataclass
class ToolPart:
    index: int
    id: str
    name: str
    arguments: str = ""
    extra: dict[str, Any] = field(default_factory=dict[str, Any])


@dataclass
class Delta:
    content: str = ""
    reasoning: str = ""
    tools: list[ToolPart] = field(default_factory=list[ToolPart])
    cut_off: bool = False
    thought: bool = False
    source: str = ""


@dataclass
class Request:
    messages: list[dict[str, Any]]
    tools: list[dict[str, Any]]
    temperature: float
    may_call: bool


Script = Callable[[list[list[Delta]]], list[Request]]


def call(name: str, **args: Any) -> list[Delta]:
    """A model asking for a tool, in two pieces."""
    raw = json.dumps(args)
    return [
        Delta(tools=[ToolPart(0, "x", name, raw[:5])]),
        Delta(tools=[ToolPart(0, "", "", raw[5:])]),
    ]


def read_events(text: str) -> list[tuple[str, dict[str, Any]]]:
    events: list[tuple[str, dict[str, Any]]] = []
    for block in text.strip().split("\n\n"):
        lines = block.split("\n")
        events.append(
            (lines[0].removeprefix("event: "), json.loads(lines[1].removeprefix("data: ")))
        )
    return events


# --- Outside ---


class Yahoo:
    """In the place of Yahoo's library, with what a test puts in it."""

    def __init__(self) -> None:
        self.infos: dict[str, dict[str, Any]] = {}
        self.closes: dict[str, list[tuple[str, float]]] = {}
        self.paid: dict[str, list[tuple[str, float]]] = {}
        self.tables: dict[str, pandas.DataFrame] = {}  # the same for every company
        self.asked: list[str] = []

    def Ticker(self, symbol: str) -> Any:  # noqa: N802
        self.asked.append(symbol)
        paid = self.paid.get(symbol, [])
        nothing = pandas.DataFrame()
        return Row(
            info=self.infos.get(symbol, {}),
            dividends=pandas.Series(
                [amount for _, amount in paid], index=pandas.to_datetime([day for day, _ in paid])
            ),
            **{
                name: self.tables.get(name, nothing)
                for name in ("income_stmt", "balance_sheet", "cashflow")
            },
        )

    def download(self, symbols: list[str], start: str, **_: Any) -> Any:
        found = {
            symbol: pandas.Series({pandas.Timestamp(day): close for day, close in points})
            for symbol, points in self.closes.items()
            if symbol in symbols
        }
        if not found:
            return pandas.DataFrame()
        whole = pandas.concat({"Close": pandas.DataFrame(found)}, axis=1)
        return whole[whole.index >= start]


class World:
    """Everything outside the app. Nothing answers until a test says what it does."""

    def __init__(self) -> None:
        self.reset()

    def reset(self) -> None:
        self.yahoo = Yahoo()
        self.web: Callable[..., httpx2.Response] | None = None  # search, pages, the library, models
        self.bank: Callable[[httpx2.Request], httpx2.Response] | None = None
        self.prices: Callable[..., Any] | None = None  # where they come from without Yahoo
        self.events: list[dict[str, Any]] | None = None  # the economic calendar
        self.hours: Callable[[dict[str, Any]], dict[str, Any] | None] | None = None
        self.model: Callable[[Request], list[Delta]] | None = None
        self.opened: list[list[str]] = []  # programs the app started
        self.seen: list[Request] = []  # what the model was sent
        self.waiting: list[list[Delta]] = []  # what it says to that
        self.scripted = False

    def script(self, answers: list[list[Delta]]) -> list[Request]:
        self.scripted = True
        self.waiting.extend(answers)
        return self.seen

    def answer(self, method: str, url: str, headers: dict[str, str], body: bytes) -> Any:
        """A site's answer, or None when it isn't there."""
        host = urlsplit(url).hostname or ""
        sent: Any = json.loads(body) if body and "simplefin" not in host else {}
        if host == "pretend":
            what = url.rsplit("/", 1)[1]
            if what == "open":
                self.opened.append([sent[0], *sent[1]])
                return _json({"value": None})
            yahoo.library = self.yahoo
            return _json({"value": helper.plain(getattr(yahoo, what)(*sent))})
        if host.endswith("simplefin.org"):
            asked = httpx2.Request(method, url, headers=headers, content=body)
            return self.bank and self.bank(asked)
        if host.endswith("appliedhorology.com"):
            said = self.hours and self.hours(sent["params"]["arguments"])
            return said and _json({"result": {"structuredContent": said}})
        if host.endswith("faireconomy.media"):
            return self.events and _json(self.events)
        more: dict[str, Any] = {"json": sent} if body else {}
        if not body and urlsplit(url).query and "google.com" not in host:
            more["params"] = dict(parse_qsl(urlsplit(url).query))
            url = url.split("?")[0]
        if host.endswith(("coingecko.com", "tradingview.com")):
            return self.prices and _json(self.prices(url, **more))
        return self.web and self.web(method, url, headers=headers, **more)


world = World()


def _json(value: Any) -> httpx2.Response:
    return httpx2.Response(200, json=value)


class Quiet(BaseHTTPRequestHandler):
    def log_message(self, format: str, *args: Any) -> None:
        pass

    def body(self) -> bytes:
        return self.rfile.read(int(self.headers.get("Content-Length") or 0))

    def send(self, status: int, body: bytes, **headers: str) -> None:
        self.send_response(status)
        for name, value in headers.items():
            self.send_header(name.replace("_", "-"), value)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


class Internet(Quiet):
    """The site is the first part of the path."""

    def _answer(self) -> None:
        headers = {k.lower(): v for k, v in self.headers.items() if k.lower() != "host"}
        try:
            got = world.answer(self.command, "https:/" + self.path, headers, self.body())
        except httpx2.HTTPError:
            got = None
        if got is None:
            self.close_connection = True
            return
        kept = ("location", "content-type", "retry-after")
        self.send(
            got.status_code, got.content, **{k: got.headers[k] for k in kept if k in got.headers}
        )

    do_GET = do_POST = _answer


class Model(Quiet):
    """A service that gives what a test scripted. Without that it isn't there."""

    def _nobody_home(self) -> bool:
        self.close_connection = True
        return not (world.scripted or world.model)

    def do_GET(self) -> None:
        if self._nobody_home():
            return
        said: Any = {"data": [{"id": "pretend"}]}
        if self.path.endswith("/props"):
            said = {"n_ctx": 131072, "chat_template": "{{ tools }} {{ enable_thinking }}"}
        self.send(200, json.dumps(said).encode())

    def do_POST(self) -> None:
        sent = json.loads(self.body())
        if self._nobody_home():
            return
        asked = Request(
            messages=sent["messages"],
            tools=sent.get("tools", []),
            temperature=sent.get("temperature", 0.3),
            may_call=sent.get("tool_choice") != "none",
        )
        with lock:
            world.seen.append(asked)
            answer = world.waiting.pop(0) if world.waiting else []
        try:
            if world.model:
                answer = world.model(asked)
        except Refused as problem:
            self.send(400, json.dumps({"error": {"message": str(problem)}}).encode())
            return
        body = b"".join(map(_chunk, answer)) + b"data: [DONE]\n\n"
        self.send(200, body, Content_Type="text/event-stream")


lock = threading.Lock()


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
def serving(handler: type[BaseHTTPRequestHandler]) -> Iterator[str]:
    server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    threading.Thread(target=server.serve_forever, args=(0.02,), daemon=True).start()
    try:
        yield f"http://127.0.0.1:{server.server_port}"
    finally:
        server.shutdown()
        server.server_close()


# --- The engine itself ---

_client: httpx2.Client | None = None
_scene: dict[str, Any] = {}


@contextmanager
def program(internet: str) -> Iterator[httpx2.Client]:
    """The engine, started on the data folder of the test."""
    settled = os.environ | {"MARMALADE_INTERNET": internet}
    with subprocess.Popen([PROGRAM], stdout=subprocess.PIPE, text=True, env=settled) as running:
        assert running.stdout
        port = running.stdout.readline().strip()
        try:
            with httpx2.Client(base_url=f"http://127.0.0.1:{port}", timeout=60) as client:
                yield client
        finally:
            running.terminate()


@contextmanager
def running(internet: str) -> Iterator[httpx2.Client]:
    """The engine that the functions below talk to."""
    global _client
    with program(internet) as _client:
        _scene.clear()
        pretend(engine=os.environ["MARMALADE_ENGINE_URL"])
        yield _client


def client() -> httpx2.Client:
    assert _client
    return _client


def ask(piece: str, *given: Any) -> Any:
    """Calls one piece of the engine (native/tests/probe.cpp)."""
    reply = client().post(f"/probe/{piece}", content=json.dumps(given, default=str))
    answer = json.loads(reply.text, object_hook=Row)
    if "error" in answer:
        raise Refused(answer["error"])
    return answer["value"]


def pretend(**scene: Any) -> None:
    """Sets the memory, ram, cards, today, the engine's address or how long a minute is."""
    _scene.update({"memory": ROOMY, "minute": 60} | _scene | scene)
    ask("pretend", _scene)


def waits(
    model: tuple[float, ...] = (1, 3, 6),
    search: tuple[float, ...] = (2, 5, 10),
    sync: float = 300,
    query: float = 5,
) -> None:
    ask("waits", model, search, sync, query)


def change(**settings: Any) -> dict[str, Any]:
    reply = client().patch("/api/settings", json=settings)
    assert reply.status_code == 200, reply.text
    return reply.json()


def settings() -> Row:
    return Row(client().get("/api/settings").json()["settings"])


def database() -> Path:
    return Path(os.environ["MARMALADE_DATA_DIR"]) / "marmalade.db"


def connect() -> sqlite3.Connection:
    """The app's database, as it is on the disk."""
    client().get("/api/money")
    key = json.loads((database().parent / "secrets.json").read_text())["database-key"]
    conn = cast(Any, sqlcipher3).connect(str(database()), timeout=15)
    conn.execute(f"PRAGMA key = \"x'{key}'\"")
    return conn


def sql(text: str, *values: Any) -> list[tuple[Any, ...]]:
    conn = connect()
    try:
        with conn:
            return conn.execute(text, values).fetchall()
    finally:
        conn.close()


def tool(
    name: str, args: dict[str, Any] | None = None, *, seen: set[str] | None = None,
    room: int = 8000, market: bool = False,
) -> Row:  # fmt: skip
    """What a lookup gives the model. Adds the addresses it showed to `seen`."""
    known: set[str] = set() if seen is None else seen
    found = ask("tool", name, args or {}, sorted(known), None, room, market)
    known |= set(found.seen)
    return found


def query(text: str, live: bool = False) -> list[list[Any]]:
    return ask("query", text, live)[1]


def offered(finance: bool = True) -> set[str]:
    """The tools a chat has with the settings as they are."""
    return {one.function.name for one in ask("schemas", finance, False)}


def new_chat(**more: Any) -> str:
    return client().post("/api/conversations", json=more).json()["id"]


def messages(chat: str) -> list[dict[str, Any]]:
    return client().get(f"/api/conversations/{chat}").json()["messages"]


def talk(
    text: str = "How am I doing?", mode: str = "finance", chat: str = ""
) -> tuple[list[tuple[str, dict[str, Any]]], list[dict[str, Any]]]:
    """Sends a message. Gives what streamed back and the messages of the chat."""
    chat = chat or new_chat(mode=mode)
    reply = client().post(f"/api/conversations/{chat}/messages", json={"content": text})
    assert reply.status_code == 200, reply.text
    return [e for e in read_events(reply.text) if e[0] != "status"], messages(chat)
