# SPDX-License-Identifier: AGPL-3.0-or-later
from collections.abc import Iterator
from pathlib import Path

import httpx2
import pytest

from tests import engine
from tests.engine import Script, World, world


@pytest.fixture(autouse=True)
def data_dir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Every test gets its own empty data folder, never the real keyring, engine or market."""
    monkeypatch.setenv("MARMALADE_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("MARMALADE_KEYRING", "file")
    return tmp_path


@pytest.fixture(scope="session")
def internet() -> Iterator[str]:
    with engine.serving(engine.Internet) as url:
        yield url


@pytest.fixture(scope="session")
def model() -> Iterator[str]:
    with engine.serving(engine.Model) as url:
        yield f"{url}/v1"


@pytest.fixture(autouse=True)
def client(
    data_dir: Path, internet: str, model: str, monkeypatch: pytest.MonkeyPatch
) -> Iterator[httpx2.Client]:
    """The engine, on that folder and with nothing outside it."""
    world.reset()
    monkeypatch.setenv("MARMALADE_ENGINE_URL", model)
    with engine.running(internet) as running:
        yield running


@pytest.fixture
def outside() -> World:
    return world


@pytest.fixture
def script() -> Script:
    """Has the model give these answers in order. Returns what it was sent."""
    engine.change(engine_source="external")
    return world.script


@pytest.fixture
def money(client: httpx2.Client) -> None:
    client.post("/api/money/sample")
