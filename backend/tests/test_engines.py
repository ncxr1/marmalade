# SPDX-License-Identifier: AGPL-3.0-or-later
import socket
import stat
import time
from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from marmalade import engines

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
def fake_llama(data_dir: Path, client: TestClient) -> Iterator[int]:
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
    current = client.get("/api/settings").json()["settings"]
    client.put("/api/settings", json={**current, "engine_url": f"http://127.0.0.1:{port}/v1"})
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
    return client.post(
        "/api/engine/start", json={"engine": "llama.cpp", "model_file": model, "device": "cpu"}
    ).status_code


def test_lists_models_and_engines(client: TestClient, fake_llama: int) -> None:
    body = client.get("/api/engines").json()
    assert [m["file"] for m in body["models"]] == ["other.gguf", "small.gguf"]
    llama, strata = body["engines"]
    assert llama["ready"] is True
    assert strata["ready"] is False


def test_start_then_stop(client: TestClient, fake_llama: int) -> None:
    assert start(client, "small.gguf") == 202
    status = wait_for(client, "running")
    assert status["model"] is not None and str(status["model"]).endswith("small")
    assert client.get("/api/engines").json()["managed"] is True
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
        response = client.post(
            "/api/engine/start",
            json={"engine": "llama.cpp", "model_file": "small.gguf", "device": "cpu"},
        )
    assert response.status_code == 409
    assert "already using port" in response.json()["detail"]


def test_will_not_stop_an_engine_it_did_not_start(client: TestClient, fake_llama: int) -> None:
    assert client.post("/api/engine/stop").status_code == 409


def test_unknown_model_and_strata_are_refused(client: TestClient, fake_llama: int) -> None:
    assert start(client, "missing.gguf") == 409
    response = client.post(
        "/api/engine/start", json={"engine": "strata", "model_file": "small.gguf", "device": "cpu"}
    )
    assert response.status_code == 409
