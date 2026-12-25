# SPDX-License-Identifier: AGPL-3.0-or-later
"""An online engine: its key, its models and what it is told. A small server stands in for it."""

import json
import threading
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from marmalade import engine, engine_key, plan, settings
from marmalade.settings import Settings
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
            if state.busy:
                state.busy -= 1
                self.answer(429, '{"error": {"message": "slow down"}}')
                return
            state.asked.append(body)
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
    assert [m["id"] for m in after["engine_models"]] == ["Big-One", "Plain-One"]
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
    first = client.patch("/api/settings", json={"thinking": True}).json()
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
    monkeypatch.setattr(engine, "BUSY_WAITS", (0.0, 0.0))
    service.busy = 2
    assert "done" in ask(client)
    service.busy = 3
    assert "too many requests" in ask(client)["error"]["message"]


def test_an_online_service_is_not_asked_every_few_seconds(
    client: TestClient, service: Service, monkeypatch: pytest.MonkeyPatch
) -> None:
    client.put("/api/engine/key", json={"key": KEY})
    monkeypatch.setattr(engine, "is_local", lambda _: False)
    service.lists = 0
    for _ in range(5):
        assert client.get("/api/engine").json()["state"] == "running"
    assert service.lists == 1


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
    assert KEY not in repr(engine.Target("https://one.example/v1", None, KEY))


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
