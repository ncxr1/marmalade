# SPDX-License-Identifier: AGPL-3.0-or-later
from collections import OrderedDict
from collections.abc import AsyncIterator, Callable, Iterator
from pathlib import Path
from typing import Any

import httpx2
import pytest
from fastapi.testclient import TestClient

from marmalade import chat, engine, hardware, library, settings, websearch
from marmalade.main import app
from marmalade.money import backup, calendar, hours, market
from marmalade.wire import Delta, EngineError, Request


class Offline:
    """Stands in for the network library. A test puts in what it wants answered."""

    HTTPError = httpx2.HTTPError
    Response = httpx2.Response

    def __init__(self, answer: Callable[..., Any]) -> None:
        self.request = self.get = self.post = answer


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

    def closed(*_: Any, **__: Any) -> None:
        raise httpx2.ConnectError("A test tried to reach the internet")

    monkeypatch.setattr(engine, "_latest", None)
    monkeypatch.setattr(engine, "_checking", None)
    for module in (websearch, library, backup, calendar):
        monkeypatch.setattr(module, "httpx2", Offline(closed))
    monkeypatch.setattr(websearch, "_offers", {})
    monkeypatch.setattr(websearch, "_pages", OrderedDict())
    monkeypatch.setattr(library, "_offers", {})
    monkeypatch.setattr(library, "_answers", OrderedDict())
    monkeypatch.setattr(calendar, "_kept", None)
    monkeypatch.setattr(market, "_details", {})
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
