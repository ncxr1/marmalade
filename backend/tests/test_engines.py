# SPDX-License-Identifier: AGPL-3.0-or-later
import socket
import stat
import time
from collections.abc import AsyncIterator, Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from marmalade import chat, engines
from marmalade.wire import Delta, Request

FAKE_SERVER = """#!/usr/bin/env python3
import http.server, json, signal, sys
port = int(sys.argv[sys.argv.index("--port") + 1])
model = sys.argv[sys.argv.index("-m") + 1]
class Handler(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        body = json.dumps({"data": [{"id": model}]}).encode()
        self.send_response(200)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)
    def do_POST(self):
        self.rfile.read(int(self.headers["Content-Length"]))
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.end_headers()
        said = b'{"choices": [{"delta": {"content": "Hi"}}]}'
        self.wfile.write(b"data: " + said + b"\\n\\ndata: [DONE]\\n\\n")
    def log_message(self, *args):
        pass
signal.signal(signal.SIGTERM, lambda *a: sys.exit(0))
http.server.HTTPServer(("127.0.0.1", port), Handler).serve_forever()
"""


def free_port() -> int:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return int(probe.getsockname()[1])


@pytest.fixture
def fake_llama(
    data_dir: Path, client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> Iterator[int]:
    build = data_dir / "engines" / "llama.cpp" / "llama-b1"
    build.mkdir(parents=True)
    binary = build / "llama-server"
    binary.write_text(FAKE_SERVER)
    binary.chmod(binary.stat().st_mode | stat.S_IEXEC)
    models = data_dir / "models"
    models.mkdir()
    (models / "small.gguf").write_bytes(b"x" * 1024)
    (models / "other.gguf").write_bytes(b"x" * 2048)
    port = free_port()
    monkeypatch.setenv("MARMALADE_ENGINE_URL", f"http://127.0.0.1:{port}/v1")
    client.patch("/api/settings", json={"device": "cpu"})
    yield port
    engines.stop()


def wait_for(client: TestClient, state: str) -> dict[str, object]:
    status: dict[str, object] = {}
    for _ in range(100):
        status = client.get("/api/engine").json()
        if status["state"] == state:
            return status  # type: ignore[no-any-return]
        time.sleep(0.1)
    raise AssertionError(f"never reached {state}: {status}")


def start(client: TestClient, model: str) -> int:
    return client.post("/api/engine/start", json={"model_file": model}).status_code


def test_lists_models_and_the_build(client: TestClient, fake_llama: int) -> None:
    body = client.get("/api/settings").json()
    assert [m["file"] for m in body["models"]] == ["other.gguf", "small.gguf"]
    assert body["engine_build"] == "Vulkan"
    assert body["model_file"] is None  # two models and none chosen


def test_start_then_stop(client: TestClient, fake_llama: int) -> None:
    assert start(client, "small.gguf") == 202
    status = wait_for(client, "running")
    assert status["model"] is not None and str(status["model"]).endswith("small")
    assert client.get("/api/engine").json()["managed"] is True
    assert client.post("/api/engine/stop").status_code == 202
    wait_for(client, "stopped")


def test_switching_models_stops_the_old_one_first(client: TestClient, fake_llama: int) -> None:
    assert start(client, "small.gguf") == 202
    wait_for(client, "running")
    first = engines._process  # pyright: ignore[reportPrivateUsage]
    assert first is not None
    assert start(client, "other.gguf") == 202
    assert first.poll() is not None  # the old engine had fully exited
    status = wait_for(client, "running")
    assert str(status["model"]).endswith("other")
    settings_now = client.get("/api/settings").json()["settings"]
    assert settings_now["model_file"] == "other.gguf"


def test_refuses_when_something_else_holds_the_port(client: TestClient, fake_llama: int) -> None:
    with socket.socket() as squatter:
        squatter.bind(("127.0.0.1", fake_llama))
        squatter.listen()
        response = client.post("/api/engine/start", json={"model_file": "small.gguf"})
    assert response.status_code == 409
    assert "already using port" in response.json()["detail"]


def test_will_not_stop_an_engine_it_did_not_start(client: TestClient, fake_llama: int) -> None:
    assert client.post("/api/engine/stop").status_code == 409


def test_an_unknown_model_is_refused(client: TestClient, fake_llama: int) -> None:
    assert start(client, "missing.gguf") == 409


def test_changed_settings_ask_for_a_restart(client: TestClient, fake_llama: int) -> None:
    assert start(client, "small.gguf") == 202
    assert wait_for(client, "running")["restart"] is None

    def restart(patch: dict[str, object]) -> str | None:
        return client.patch("/api/settings", json=patch).json()["engine"]["restart"]

    assert restart({"temperature": 0.7}) is None
    assert restart({"context": 4096}) == "The conversation length changed."
    assert restart({"context": 0}) is None
    assert restart({"model_file": "other.gguf"}) == "A different model is chosen."


def test_a_message_starts_the_engine_with_the_settings(
    client: TestClient, fake_llama: int, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def stream(request: Request) -> AsyncIterator[Delta]:
        yield Delta(content="Hi")

    monkeypatch.setattr(chat, "stream_chat", stream)
    client.patch("/api/settings", json={"model_file": "small.gguf"})
    conversation = client.post("/api/conversations").json()["id"]
    url = f"/api/conversations/{conversation}/messages"

    text = client.post(url, json={"content": "Hello"}).text
    assert "Loading the model" in text and "event: done" in text
    live = engines.running()
    assert live is not None and live.model == "small.gguf"

    assert "Loading" not in client.post(url, json={"content": "Again"}).text
    client.patch("/api/settings", json={"model_file": "other.gguf"})
    assert "Loading" in client.post(url, json={"content": "And now"}).text
    live = engines.running()
    assert live is not None and live.model == "other.gguf"


def test_using_another_engine_stops_ours(client: TestClient, fake_llama: int) -> None:
    assert start(client, "small.gguf") == 202
    online = {"engine_source": "external", "engine_url": "https://one.example/v1"}
    client.patch("/api/settings", json=online)
    assert not engines.managed()
    # And back: the address of the other one has nothing to do with ours.
    client.patch("/api/settings", json={"engine_source": "managed"})
    assert start(client, "small.gguf") == 202
    wait_for(client, "running")


def test_an_idle_engine_is_stopped(client: TestClient, fake_llama: int) -> None:
    assert start(client, "small.gguf") == 202
    assert engines.stop_if_idle(5) is False
    engines._last_used -= 301  # pyright: ignore[reportPrivateUsage]
    assert engines.stop_if_idle(0) is False
    assert engines.stop_if_idle(5) is True
    assert not engines.managed()
