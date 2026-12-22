# SPDX-License-Identifier: AGPL-3.0-or-later
import asyncio
import json
from collections.abc import AsyncIterator
from contextlib import closing
from typing import Any

import pytest
from fastapi.testclient import TestClient

from marmalade import chat, store
from marmalade.db import connect
from marmalade.engine import Delta, parse_chunk


def read_events(text: str) -> list[tuple[str, dict[str, Any]]]:
    events: list[tuple[str, dict[str, Any]]] = []
    for block in text.strip().split("\n\n"):
        lines = block.split("\n")
        events.append(
            (lines[0].removeprefix("event: "), json.loads(lines[1].removeprefix("data: ")))
        )
    return events


def new_conversation(client: TestClient) -> str:
    return client.post("/api/conversations").json()["id"]


def test_conversations_can_be_created_listed_renamed_and_deleted(client: TestClient) -> None:
    assert client.get("/api/conversations").json() == []

    conversation_id = new_conversation(client)
    assert [c["title"] for c in client.get("/api/conversations").json()] == ["New chat"]

    assert (
        client.patch(f"/api/conversations/{conversation_id}", json={"title": "Budget"}).status_code
        == 200
    )
    assert client.get(f"/api/conversations/{conversation_id}").json()["title"] == "Budget"

    assert client.delete(f"/api/conversations/{conversation_id}").status_code == 204
    assert client.get(f"/api/conversations/{conversation_id}").status_code == 404
    assert client.delete(f"/api/conversations/{conversation_id}").status_code == 404


def test_reply_streams_and_is_saved(
    client: TestClient, fake_engine: list[list[dict[str, str]]]
) -> None:
    conversation_id = new_conversation(client)

    response = client.post(f"/api/conversations/{conversation_id}/messages", json={"content": "Hi"})
    events = read_events(response.text)

    assert [name for name, _ in events] == ["delta", "delta", "delta", "done"]
    assert "".join(data["content"] for name, data in events if name == "delta") == "Hello there"

    conversation = client.get(f"/api/conversations/{conversation_id}").json()
    assert conversation["title"] == "Hi"
    assert [(m["role"], m["content"]) for m in conversation["messages"]] == [
        ("user", "Hi"),
        ("assistant", "Hello there"),
    ]
    assert conversation["messages"][1]["reasoning"] == "Thinking. "
    assert fake_engine[0][0]["role"] == "system"
    assert fake_engine[0][-1] == {"role": "user", "content": "Hi"}


def test_history_is_sent_to_the_engine(
    client: TestClient, fake_engine: list[list[dict[str, str]]]
) -> None:
    conversation_id = new_conversation(client)
    client.post(f"/api/conversations/{conversation_id}/messages", json={"content": "First"})
    client.post(f"/api/conversations/{conversation_id}/messages", json={"content": "Second"})

    roles = [m["role"] for m in fake_engine[1]]
    assert roles == ["system", "user", "assistant", "user"]


def test_engine_error_is_reported_and_the_question_is_kept(
    client: TestClient, broken_engine: None
) -> None:
    conversation_id = new_conversation(client)
    response = client.post(f"/api/conversations/{conversation_id}/messages", json={"content": "Hi"})

    assert read_events(response.text) == [("error", {"message": "Can't reach the engine"})]
    messages = client.get(f"/api/conversations/{conversation_id}").json()["messages"]
    assert [m["role"] for m in messages] == ["user"]


def test_sending_to_a_missing_conversation_is_a_404(client: TestClient) -> None:
    response = client.post("/api/conversations/nope/messages", json={"content": "Hi"})
    assert response.status_code == 404


def test_empty_message_is_rejected(client: TestClient) -> None:
    conversation_id = new_conversation(client)
    response = client.post(f"/api/conversations/{conversation_id}/messages", json={"content": ""})
    assert response.status_code == 422


def test_stopping_midway_keeps_what_was_written(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    conversation_id = new_conversation(client)

    async def slow_stream(messages: list[dict[str, str]]) -> AsyncIterator[Delta]:
        yield Delta(content="Half an ans")
        await asyncio.sleep(60)
        yield Delta(content="wer")

    monkeypatch.setattr(chat, "stream_chat", slow_stream)

    async def stop_after_first_event() -> None:
        events = chat.reply_events(conversation_id, [{"role": "user", "content": "Hi"}])
        assert "Half an ans" in await anext(events)
        await events.aclose()  # what happens when the browser stops listening

    asyncio.run(stop_after_first_event())

    with closing(connect()) as conn:
        messages = store.get_messages(conn, conversation_id)
    assert [(m.role, m.content) for m in messages] == [("assistant", "Half an ans")]


def test_parse_chunk_reads_content_and_reasoning() -> None:
    assert parse_chunk('{"choices":[{"delta":{"content":"Hi"}}]}') == Delta(content="Hi")
    assert parse_chunk('{"choices":[{"delta":{"reasoning_content":"hmm"}}]}') == Delta(
        reasoning="hmm"
    )
    assert parse_chunk('{"choices":[{"delta":{}}]}') is None
    assert parse_chunk('{"choices":[]}') is None


def test_data_survives_reconnecting(
    client: TestClient, fake_engine: list[list[dict[str, str]]]
) -> None:
    conversation_id = new_conversation(client)
    client.post(f"/api/conversations/{conversation_id}/messages", json={"content": "Remember me"})

    with TestClient(client.app) as second_client:  # a fresh start of the app, same data folder
        titles = [c["title"] for c in second_client.get("/api/conversations").json()]
    assert titles == ["Remember me"]


def test_model_name_comes_from_the_engine_models_answer() -> None:
    from marmalade.engine import parse_models

    assert (
        parse_models({"data": [{"id": "granite-4.0-micro-Q4_K_M.gguf"}]})
        == "granite-4.0-micro-Q4_K_M"
    )
    assert parse_models({"data": [{"id": "/home/me/models/granite.gguf"}]}) == "granite"
    assert parse_models({"data": []}) is None
