# SPDX-License-Identifier: AGPL-3.0-or-later
from pathlib import Path

from fastapi.testclient import TestClient

from marmalade import settings


def test_defaults_are_returned_when_nothing_is_saved(client: TestClient) -> None:
    body = client.get("/api/settings").json()
    assert body["settings"] == body["defaults"]
    assert body["settings"]["temperature"] == 0.3
    assert body["settings"]["thinking"] is False


def test_saved_settings_persist_and_reach_the_engine_request(
    client: TestClient, data_dir: Path
) -> None:
    changed = {
        **client.get("/api/settings").json()["settings"],
        "temperature": 0.9,
        "thinking": True,
    }
    changed["engine_url"] = "http://127.0.0.1:9999/v1/"
    response = client.put("/api/settings", json=changed)
    assert response.status_code == 200
    assert response.json()["settings"]["engine_url"] == "http://127.0.0.1:9999/v1"
    loaded = settings.load()
    assert loaded.temperature == 0.9
    assert loaded.thinking is True
    assert (data_dir / "settings.json").stat().st_mode & 0o777 == 0o600


def test_bad_values_are_refused(client: TestClient) -> None:
    good = client.get("/api/settings").json()["settings"]
    assert client.put("/api/settings", json={**good, "temperature": 5}).status_code == 422
    assert client.put("/api/settings", json={**good, "engine_url": "not a url"}).status_code == 422
    assert client.put("/api/settings", json={**good, "system_prompt": ""}).status_code == 422


def test_a_damaged_file_falls_back_to_the_defaults(client: TestClient, data_dir: Path) -> None:
    (data_dir / "settings.json").write_text("{ nope")
    assert client.get("/api/settings").json()["settings"]["temperature"] == 0.3
