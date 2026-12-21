# SPDX-License-Identifier: AGPL-3.0-or-later
from collections.abc import AsyncIterator, Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from marmalade import chat
from marmalade.engine import Delta, EngineError
from marmalade.main import app


@pytest.fixture(autouse=True)
def data_dir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Every test gets its own empty data folder."""
    monkeypatch.setenv("MARMALADE_DATA_DIR", str(tmp_path))
    return tmp_path


@pytest.fixture
def client() -> Iterator[TestClient]:
    with TestClient(app) as test_client:
        yield test_client


@pytest.fixture
def fake_engine(monkeypatch: pytest.MonkeyPatch) -> list[list[dict[str, str]]]:
    """Replace the engine with one that answers 'Hello there'. Returns the requests it saw."""
    seen: list[list[dict[str, str]]] = []

    async def stream(messages: list[dict[str, str]]) -> AsyncIterator[Delta]:
        seen.append(messages)
        yield Delta(reasoning="Thinking. ")
        yield Delta(content="Hello ")
        yield Delta(content="there")

    monkeypatch.setattr(chat, "stream_chat", stream)
    return seen


@pytest.fixture
def broken_engine(monkeypatch: pytest.MonkeyPatch) -> None:
    async def stream(messages: list[dict[str, str]]) -> AsyncIterator[Delta]:
        raise EngineError("Can't reach the engine")
        yield Delta()  # pragma: no cover

    monkeypatch.setattr(chat, "stream_chat", stream)
