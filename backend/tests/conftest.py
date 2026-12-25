# SPDX-License-Identifier: AGPL-3.0-or-later
from collections.abc import AsyncIterator, Callable, Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from marmalade import chat, engine, hardware, settings
from marmalade.main import app
from marmalade.money import hours, market
from marmalade.wire import Delta, EngineError, Request

Script = Callable[[list[list[Delta]]], list[Request]]


@pytest.fixture(autouse=True)
def data_dir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Every test gets its own empty data folder, never the real keyring, engine or market."""
    monkeypatch.setenv("MARMALADE_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("MARMALADE_KEYRING", "file")
    monkeypatch.setenv("MARMALADE_ENGINE_URL", "http://127.0.0.1:9/v1")
    roomy = hardware.Memory(ram_free=16000, ram_total=16000, gpu_free=6000, gpu_total=6000)

    def memory(fresh: bool = False) -> hardware.Memory:
        return roomy

    def offline() -> None:
        raise AssertionError("A test tried to reach the market")

    monkeypatch.setattr(engine, "_manners", {})
    monkeypatch.setattr(engine, "_lengths", {})
    monkeypatch.setattr(hardware, "memory", memory)
    monkeypatch.setattr(market, "_library", offline)
    monkeypatch.setattr(market, "_nothing", {})
    monkeypatch.setattr(hours, "_call", lambda *_: None)  # as if Time Regulator can't be reached
    monkeypatch.setattr(hours, "_answers", {})
    return tmp_path


@pytest.fixture
def client() -> Iterator[TestClient]:
    with TestClient(app, base_url="http://127.0.0.1") as test_client:
        yield test_client


@pytest.fixture
def script(monkeypatch: pytest.MonkeyPatch) -> Script:
    """Replace the engine with one that gives these answers in order. Returns what it was sent."""
    settings.change({"engine_source": "external"})
    seen: list[Request] = []

    def use(answers: list[list[Delta]]) -> list[Request]:
        waiting = iter(answers)

        async def stream(request: Request) -> AsyncIterator[Delta]:
            seen.append(request)
            for delta in next(waiting):
                yield delta

        monkeypatch.setattr(chat, "stream_chat", stream)
        return seen

    return use


@pytest.fixture
def broken_engine(monkeypatch: pytest.MonkeyPatch) -> None:
    settings.change({"engine_source": "external"})

    async def stream(request: Request) -> AsyncIterator[Delta]:
        raise EngineError("Can't reach the engine")
        yield Delta()  # pragma: no cover

    monkeypatch.setattr(chat, "stream_chat", stream)
