# SPDX-License-Identifier: AGPL-3.0-or-later
import os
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
from tests import native

NATIVE = os.environ.get("MARMALADE_NATIVE")  # the C++ engine's test server, to check that instead


def pytest_collection_modifyitems(items: list[pytest.Item]) -> None:
    for item in items:
        if NATIVE and item.get_closest_marker("python_only"):
            item.add_marker(pytest.mark.skip(reason="About the insides of the Python engine"))


class Offline:
    """Stands in for the network library. A test puts in what it wants answered."""

    HTTPError = httpx2.HTTPError
    Response = httpx2.Response

    def __init__(self, answer: Callable[..., Any]) -> None:
        self.request = self.get = self.post = answer


Script = Callable[[list[list[Delta]]], list[Request]]
SCRIPT = pytest.StashKey[Script]()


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


@pytest.fixture(autouse=bool(NATIVE))
def outside(
    data_dir: Path, request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch
) -> Iterator[Any]:
    """The C++ engine, standing in for the Python one."""
    assert NATIVE
    with native.service() as (url, use):
        monkeypatch.setenv("MARMALADE_ENGINE_URL", url)
        request.config.stash[SCRIPT] = use
        with native.engine(NATIVE) as running:
            native.stand_in(running, request.module, monkeypatch)
            yield running


@pytest.fixture
def client(data_dir: Path, request: pytest.FixtureRequest) -> Iterator[Any]:
    if NATIVE:
        yield request.getfixturevalue("outside")
        return
    with TestClient(app, base_url="http://127.0.0.1") as test_client:
        yield test_client


@pytest.fixture
def script(
    data_dir: Path, request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch
) -> Iterator[Script]:
    """Replace the engine with one that gives these answers in order. Returns what it was sent."""
    settings.change({"engine_source": "external"})
    if NATIVE:
        request.getfixturevalue("outside")
        yield request.config.stash[SCRIPT]
        return
    seen: list[Request] = []

    def use(answers: list[list[Delta]]) -> list[Request]:
        waiting = iter(answers)

        async def stream(request: Request) -> AsyncIterator[Delta]:
            seen.append(request)
            for delta in next(waiting):
                yield delta

        monkeypatch.setattr(chat, "stream_chat", stream)
        return seen

    yield use


@pytest.fixture
def broken_engine(data_dir: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    settings.change({"engine_source": "external"})

    async def stream(request: Request) -> AsyncIterator[Delta]:
        raise EngineError("Can't reach the engine")
        yield Delta()  # pragma: no cover

    monkeypatch.setattr(chat, "stream_chat", stream)
