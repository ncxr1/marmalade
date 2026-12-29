# SPDX-License-Identifier: AGPL-3.0-or-later
"""An online service: its key, its models and what it is told. A small server stands in for it."""

import asyncio
import json
import threading
import time
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

import httpx2
import pytest
from fastapi.testclient import TestClient

from marmalade import engine, engine_key, line, plan, secrets_store, settings, websearch, wire
from marmalade.settings import Settings
from marmalade.wire import Request, Target
from tests.test_chat import new_conversation, read_events

KEY = "test-0123456789"
MODELS = [
    {
        "id": "Big-One",
        "context_length": 100_000,
        "capabilities": {"tools": True, "reasoning": True},
    },
    {"id": "Plain-One", "context_length": 32_000, "capabilities": {"tools": False}},
]


class Service:
    def __init__(self) -> None:
        self.url = ""
        self.asked: list[dict[str, Any]] = []  # the chat requests it got
        self.lists = 0  # how often it was asked for its models
        self.busy = 0  # how many more requests it turns away
        self.most = 0  # how many it answers at once, if it matters
        self.now = self.turned_down = 0


@pytest.fixture
def service(client: TestClient) -> Iterator[Service]:
    state = Service()

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: Any) -> None:
            pass

        def answer(self, status: int, body: str, kind: str = "application/json") -> None:
            data = body.encode()
            self.send_response(status)
            self.send_header("Content-Type", kind)
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def refused(self) -> bool:
            if self.headers.get("Authorization") == f"Bearer {KEY}":
                return False
            self.answer(401, '{"error": {"message": "bad key"}}')
            return True

        def do_GET(self) -> None:
            state.lists += 1
            if not self.refused():
                found = self.path == "/v1/models"
                self.answer(200 if found else 404, json.dumps({"data": MODELS}) if found else "{}")

        def do_POST(self) -> None:
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            if self.refused():
                return
            if self.path.endswith("/web_search") and not body:
                self.answer(422, '{"error": "query is missing"}')
                return
            if state.most and state.now >= state.most:
                state.turned_down += 1
                self.answer(429, '{"error": {"message": "too many at once"}}')
                return
            if state.busy:
                state.busy -= 1
                self.answer(429, '{"error": {"message": "slow down"}}')
                return
            state.asked.append(body)
            state.now += 1
            time.sleep(0.15 if state.most else 0)
            state.now -= 1
            if self.path.endswith("/web_search"):
                self.answer(200, '{"results": [{"title": "A", "url": "https://a.example"}]}')
                return
            self.answer(
                200,
                'data: {"choices":[{"delta":{"content":"Hello."}}]}\n\ndata: [DONE]\n\n',
                "text/event-stream",
            )

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, args=(0.02,), daemon=True).start()
    state.url = f"http://127.0.0.1:{server.server_port}/v1"
    client.patch("/api/settings", json={"engine_source": "external", "engine_url": state.url})
    yield state
    server.shutdown()
    server.server_close()


def ask(client: TestClient) -> dict[str, Any]:
    chat = new_conversation(client)
    reply = client.post(f"/api/conversations/{chat}/messages", json={"content": "Hi"})
    return dict(read_events(reply.text))


def test_a_key_connects_and_is_never_shown(
    client: TestClient, service: Service, data_dir: Path
) -> None:
    before = client.get("/api/settings").json()
    assert not before["engine_key"] and before["engine"]["state"] == "stopped"
    assert "needs your key" in before["engine"]["error"]
    assert "needs your key" in ask(client)["error"]["message"]

    saved = client.put("/api/engine/key", json={"key": f"  {KEY}\n"})
    after = saved.json()
    assert after["engine_key"] and after["engine"]["state"] == "running"
    assert [m["id"] for m in after["engine_offers"]] == ["Big-One", "Plain-One"]
    assert KEY not in saved.text and KEY not in client.get("/api/settings").text
    assert KEY not in (data_dir / "settings.json").read_text()

    assert (
        "wasn't accepted"
        in client.put("/api/engine/key", json={"key": "wrong"}).json()["engine"]["error"]
    )
    assert not client.delete("/api/engine/key").json()["engine_key"]


def test_the_chosen_model_is_used_with_its_own_abilities(
    client: TestClient, service: Service
) -> None:
    client.put("/api/engine/key", json={"key": KEY})
    none = client.patch("/api/settings", json={"thinking": True}).json()
    assert none["engine_model"] is None and none["engine"]["state"] == "running"
    assert "Choose a model" in ask(client)["error"]["message"]
    first = client.patch("/api/settings", json={"engine_model": "Big-One"}).json()
    assert first["engine_model"] == "Big-One" and first["engine"]["context"] == 100_000
    assert first["abilities"]["tools"] and first["abilities"]["thinking"]
    second = client.patch("/api/settings", json={"engine_model": "Plain-One"}).json()
    assert second["engine"]["model"] == "Plain-One"
    assert not second["abilities"]["tools"]
    assert "done" in ask(client)
    assert service.asked[-1]["model"] == "Plain-One"


def test_a_busy_service_is_tried_again(
    client: TestClient, service: Service, monkeypatch: pytest.MonkeyPatch
) -> None:
    client.put("/api/engine/key", json={"key": KEY})
    client.patch("/api/settings", json={"engine_model": "Big-One"})
    monkeypatch.setattr(engine, "BUSY_WAITS", (0.0, 0.0))
    service.busy = 2
    assert "done" in ask(client)
    service.busy = 3
    assert "too many requests" in ask(client)["error"]["message"]


def test_questions_wait_their_turn_when_a_service_only_takes_a_few(
    service: Service, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(engine, "BUSY_WAITS", ())
    monkeypatch.setattr(line, "LOOK", 0.01)
    service.most = 2
    asked = Request(Target(service.url, "Big-One", KEY), [], 0.3, None, 100, [], False)

    async def one() -> str:
        return "".join([delta.content async for delta in engine.stream_chat(asked)])

    monkeypatch.setattr(websearch, "httpx2", httpx2)
    monkeypatch.setattr(websearch, "is_local", lambda _: False)
    online = Settings(engine_source="external", web_search=True)
    own = websearch.services(online, asked.target)[0]
    assert own.id == "own"
    monkeypatch.setattr(websearch, "BUSY_WAITS", ())

    async def look() -> str:
        found, _ = await asyncio.to_thread(websearch.search, [own], "x")
        return found[0].title

    async def all_at_once() -> list[str]:
        return await asyncio.gather(*(one() for _ in range(5)), *(look() for _ in range(5)))

    assert asyncio.run(all_at_once()) == ["Hello."] * 5 + ["A"] * 5
    assert service.turned_down <= 12  # it learns how many go at once


@pytest.mark.python_only
def test_an_online_service_is_not_asked_every_few_seconds(
    client: TestClient, service: Service, monkeypatch: pytest.MonkeyPatch
) -> None:
    client.put("/api/engine/key", json={"key": KEY})
    monkeypatch.setattr(engine, "is_local", lambda _: False)
    service.lists = 0
    for _ in range(5):
        assert client.get("/api/engine").json()["state"] == "running"
    assert service.lists == 1


def test_each_address_has_its_own_key(data_dir: Path) -> None:
    engine_key.save("https://one.example/v1", KEY)
    engine_key.save("https://two.example/v1", "second-key")
    assert engine_key.load("https://one.example/v1") == KEY
    assert engine_key.load("https://two.example/v1") == "second-key"
    engine_key.remove("https://two.example/v1")
    assert engine_key.load("https://one.example/v1") == KEY
    engine_key.remove("https://one.example/v1")
    assert engine_key.load("https://one.example/v1") is None


def test_a_key_saved_before_there_could_be_several_still_works(data_dir: Path) -> None:
    old = json.dumps({"for": "https://one.example", "key": KEY})
    secrets_store.put(engine_key.NAME, old)
    assert engine_key.load("https://one.example/v1") == KEY
    engine_key.save("https://two.example/v1", "second-key")
    assert engine_key.load("https://one.example/v1") == KEY


def test_an_address_saved_by_an_older_version_is_remembered_too(data_dir: Path) -> None:
    old = {"engine_url": "https://one.example/v1", "engine_model": "a"}
    (data_dir / "settings.json").write_text(json.dumps(old))
    assert settings.change({"engine_url": "https://two.example/v1"}).engine_model is None
    assert settings.change({"engine_url": "https://one.example/v1"}).engine_model == "a"


def test_each_address_remembers_its_model(client: TestClient) -> None:
    def change(**patch: str) -> Any:
        return client.patch("/api/settings", json=patch).json()

    change(engine_source="external", engine_url="http://127.0.0.1:9/v1", engine_model="a")
    second = change(engine_url="http://localhost:9/v1")
    assert second["settings"]["engine_model"] is None
    assert "http://127.0.0.1:9/v1" in second["engine_places"]
    change(engine_model="b")
    assert change(engine_url="http://127.0.0.1:9/v1")["settings"]["engine_model"] == "a"
    assert change(engine_url="http://localhost:9/v1")["settings"]["engine_model"] == "b"


@pytest.mark.parametrize(
    ("typed", "address"),
    [
        ("api.one.example", "https://api.one.example/v1"),
        ("https://api.one.example/", "https://api.one.example/v1"),
        (" https://api.one.example/v1/chat/completions ", "https://api.one.example/v1"),
        ("https://one.example/v1beta/openai/", "https://one.example/v1beta/openai"),
        ("localhost:1234", "http://localhost:1234/v1"),
    ],
)
def test_an_address_can_be_typed_loosely(typed: str, address: str) -> None:
    assert Settings.model_validate({"engine_url": typed}).engine_url == address


def test_a_key_stays_with_its_address(data_dir: Path) -> None:
    engine_key.save("https://one.example/v1", KEY)
    assert engine_key.load("https://one.example/v2") == KEY
    for other in ("https://two.example/v1", "http://one.example/v1", "https://one.example:8443/v1"):
        assert engine_key.load(other) is None
    with pytest.raises(engine_key.KeyProblem, match="https"):
        engine_key.save("http://one.example/v1", KEY)
    for bad in ("", "two words", "é" * 20, "x" * 501):
        with pytest.raises(engine_key.KeyProblem):
            engine_key.save("https://one.example/v1", bad)
    assert KEY not in repr(wire.Target("https://one.example/v1", None, KEY))


def test_the_assistant_only_says_it_is_private_when_it_is(client: TestClient) -> None:
    from contextlib import closing

    from marmalade.db import connect
    from marmalade.money.accounts import today
    from marmalade.prompts import system_prompt

    online = Settings(engine_source="external", engine_url="https://one.example/v1")
    can = plan.abilities(online, plan.Situation())
    for mode in ("chat", "finance"):
        with closing(connect()) as conn:
            away = system_prompt(conn, mode, "", online, can, today())
            home = system_prompt(conn, mode, "", settings.load(), can, today())
        assert "run privately" in home and "run privately" not in away
