# SPDX-License-Identifier: AGPL-3.0-or-later
from fastapi.testclient import TestClient

from marmalade.wire import Delta
from tests.conftest import Script


def test_a_project_can_be_made_changed_and_listed(client: TestClient) -> None:
    made = client.post("/api/projects", json={"name": "  Buying   a house "}).json()
    assert made["name"] == "Buying a house" and made["instructions"] == ""
    client.post("/api/projects", json={"name": "a trip"})
    changed = client.patch(f"/api/projects/{made['id']}", json={"instructions": "Use CAD."})
    assert changed.json()["instructions"] == "Use CAD."
    assert client.patch(f"/api/projects/{made['id']}", json={"name": "Home"}).json() == {
        **made, "name": "Home", "instructions": "Use CAD.",
    }  # fmt: skip
    assert [p["name"] for p in client.get("/api/projects").json()] == ["a trip", "Home"]
    assert client.post("/api/projects", json={"name": "   "}).status_code == 422
    assert client.patch("/api/projects/none", json={"name": "x"}).status_code == 404


def test_its_chats_follow_its_instructions(client: TestClient, script: Script) -> None:
    seen = script([[Delta(content="Hi")], [Delta(content="Hi")]])
    project = client.post("/api/projects", json={"name": "Home"}).json()["id"]
    client.patch(f"/api/projects/{project}", json={"instructions": "Answer in rhyme."})
    chat = client.post("/api/conversations", json={"project_id": project}).json()
    assert chat["project_id"] == project
    url = f"/api/conversations/{chat['id']}"
    client.post(f"{url}/messages", json={"content": "Hello"})
    assert client.patch(url, json={"project_id": ""}).json()["project_id"] is None
    client.post(f"{url}/messages", json={"content": "Hello"})
    told = ["Answer in rhyme." in s.messages[0]["content"] for s in seen]
    assert told == [True, False]


def test_deleting_a_project_keeps_its_chats(client: TestClient) -> None:
    project = client.post("/api/projects", json={"name": "Home"}).json()["id"]
    chat = client.post("/api/conversations").json()["id"]
    moved = client.patch(f"/api/conversations/{chat}", json={"project_id": project})
    assert moved.json()["project_id"] == project
    renamed = client.patch(f"/api/conversations/{chat}", json={"title": "Mine"}).json()
    assert renamed["project_id"] == project  # changing something else leaves it there
    assert client.delete(f"/api/projects/{project}").status_code == 204
    assert client.get(f"/api/conversations/{chat}").json()["project_id"] is None
    assert client.delete(f"/api/projects/{project}").status_code == 404


def test_a_chat_needs_a_project_that_is_there(client: TestClient) -> None:
    assert client.post("/api/conversations", json={"project_id": "none"}).status_code == 404
    chat = client.post("/api/conversations").json()["id"]
    answer = client.patch(f"/api/conversations/{chat}", json={"project_id": "none"})
    assert answer.status_code == 404
