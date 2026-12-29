# SPDX-License-Identifier: AGPL-3.0-or-later
import asyncio
import json
from collections.abc import AsyncIterator
from contextlib import closing
from typing import Any

import pytest
from fastapi.testclient import TestClient

from marmalade import chat, settings, store
from marmalade.db import connect
from marmalade.engine import parse_props
from marmalade.wire import Delta, EngineError, Request, ToolPart, parse_chunk
from tests.conftest import Script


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


HELLO = [Delta(reasoning="Thinking. "), Delta(content="Hello "), Delta(content="there")]


def send(client: TestClient, conversation_id: str, text: str, **more: Any) -> list[Any]:
    response = client.post(
        f"/api/conversations/{conversation_id}/messages", json={"content": text, **more}
    )
    assert response.status_code == 200
    return [e for e in read_events(response.text) if e[0] != "status"]


def test_reply_streams_and_is_saved(client: TestClient, script: Script) -> None:
    seen = script([HELLO])
    conversation_id = new_conversation(client)

    events = send(client, conversation_id, "Hi")

    assert [name for name, _ in events] == ["delta", "delta", "delta", "done"]
    assert "".join(data["content"] for name, data in events if name == "delta") == "Hello there"

    conversation = client.get(f"/api/conversations/{conversation_id}").json()
    assert conversation["title"] == "Hi"
    assert [(m["role"], m["content"]) for m in conversation["messages"]] == [
        ("user", "Hi"),
        ("assistant", "Hello there"),
    ]
    assert conversation["messages"][1]["reasoning"] == "Thinking."
    assert seen[0].messages[0]["role"] == "system"
    assert seen[0].messages[-1] == {"role": "user", "content": "Hi"}
    assert seen[0].tools == []  # plain chat can't look at the user's money


def test_history_is_sent_to_the_engine(client: TestClient, script: Script) -> None:
    seen = script([HELLO, HELLO])
    conversation_id = new_conversation(client)
    send(client, conversation_id, "First")
    send(client, conversation_id, "Second")

    assert [m["role"] for m in seen[1].messages] == ["system", "user", "assistant", "user"]


def test_editing_a_message_drops_what_came_after(client: TestClient, script: Script) -> None:
    script([HELLO, HELLO, HELLO])
    conversation_id = new_conversation(client)
    send(client, conversation_id, "First")
    send(client, conversation_id, "Second")
    first = client.get(f"/api/conversations/{conversation_id}").json()["messages"][0]["id"]

    send(client, conversation_id, "First, better", replaces=first)
    after = client.get(f"/api/conversations/{conversation_id}").json()
    assert [m["content"] for m in after["messages"]] == ["First, better", "Hello there"]
    assert after["title"] == "First, better"


def test_retry_answers_the_last_question_again(client: TestClient, script: Script) -> None:
    script([HELLO, [Delta(content="Second try")]])
    conversation_id = new_conversation(client)
    assert client.post(f"/api/conversations/{conversation_id}/retry").status_code == 409
    send(client, conversation_id, "Hi")
    client.post(f"/api/conversations/{conversation_id}/retry")
    messages = client.get(f"/api/conversations/{conversation_id}").json()["messages"]
    assert [m["content"] for m in messages] == ["Hi", "Second try"]


def test_search_looks_in_titles_and_messages(client: TestClient, script: Script) -> None:
    script([HELLO, HELLO])
    one, two = new_conversation(client), new_conversation(client)
    send(client, one, "About rent 100%")
    send(client, two, "Something else")

    def found(text: str) -> list[str]:
        response = client.get("/api/conversations", params={"search": text})
        return [c["id"] for c in response.json()]

    assert found("rent") == [one]
    assert found("0%") == [one]
    assert sorted(found("hello")) == sorted([one, two])


@pytest.mark.python_only
def test_engine_error_is_reported_and_the_question_is_kept(
    client: TestClient, broken_engine: None
) -> None:
    conversation_id = new_conversation(client)
    assert send(client, conversation_id, "Hi") == [("error", {"message": "Can't reach the engine"})]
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

    settings.change({"engine_source": "external"})
    with closing(connect()) as conn:
        store.add_message(conn, conversation_id, "user", "Hi")

    async def slow_stream(request: Request) -> AsyncIterator[Delta]:
        yield Delta(content="Half an ans")
        await asyncio.sleep(60)
        yield Delta(content="wer")

    monkeypatch.setattr(chat, "stream_chat", slow_stream)

    async def stop_after_first_event() -> None:
        events = chat.reply_events(conversation_id)
        while "Half an ans" not in await anext(events):
            pass
        await events.aclose()  # what happens when the browser stops listening

    asyncio.run(stop_after_first_event())

    with closing(connect()) as conn:
        messages = store.get_messages(conn, conversation_id)
    assert [(m.role, m.content) for m in messages] == [
        ("user", "Hi"),
        ("assistant", "Half an ans"),
    ]


def test_parse_chunk_reads_content_and_reasoning() -> None:
    assert parse_chunk('{"choices":[{"delta":{"content":"Hi"}}]}') == Delta(content="Hi")
    assert parse_chunk('{"choices":[{"delta":{"reasoning_content":"hmm"}}]}') == Delta(
        reasoning="hmm"
    )
    assert parse_chunk('{"choices":[{"delta":{}}]}') is None
    assert parse_chunk('{"choices":[]}') is None


@pytest.mark.python_only
def test_data_survives_reconnecting(client: TestClient, script: Script) -> None:
    script([HELLO])
    send(client, new_conversation(client), "Remember me")

    with TestClient(client.app, base_url="http://127.0.0.1") as second_client:
        titles = [c["title"] for c in second_client.get("/api/conversations").json()]
    assert titles == ["Remember me"]


def test_model_name_comes_from_the_engine_models_answer() -> None:
    from marmalade.engine import parse_models

    def named(*ids: str) -> list[str]:
        return [offer.name for offer in parse_models({"data": [{"id": i} for i in ids]})]

    assert named("some-model-Q4_K_M.gguf") == ["some-model-Q4_K_M"]
    assert named("/home/me/models/some.gguf", "Other") == ["some", "Other"]
    assert named() == []


def test_parse_chunk_reads_tool_calls_errors_and_length() -> None:
    found = parse_chunk(
        '{"choices":[{"delta":{"tool_calls":[{"index":0,"id":"a","function":'
        '{"name":"calculate","arguments":"{\\"exp"}}]}}]}'
    )
    assert found == Delta(tools=[ToolPart(0, "a", "calculate", '{"exp')])
    ended = parse_chunk('{"choices":[{"delta":{},"finish_reason":"length"}]}')
    assert ended is not None and ended.cut_off
    with pytest.raises(EngineError, match="out of memory"):
        parse_chunk('{"error":{"message":"out of memory"}}')


def test_parse_props() -> None:
    props = {"default_generation_settings": {"n_ctx": 8192}, "chat_template": "{{ tools }}"}
    assert parse_props(props) == (8192, "{{ tools }}")
    assert parse_props({}) == (None, None)


def test_without_an_engine_the_answer_says_what_is_missing(client: TestClient) -> None:
    events = send(client, new_conversation(client), "Hi")
    assert events == [
        ("error", {"message": "llama.cpp is not installed in Marmalade's data folder."})
    ]


@pytest.mark.python_only
@pytest.mark.parametrize(
    "headers",
    [
        {"host": "evil.example"},
        {"origin": "https://evil.example"},
        {"sec-fetch-site": "cross-site"},
        {"origin": "null"},
    ],
)
def test_other_websites_are_refused(client: TestClient, headers: dict[str, str]) -> None:
    assert client.get("/api/money", headers=headers).status_code == 403
    assert client.delete("/api/money/connection", headers=headers).status_code == 403


def test_the_apps_own_page_is_allowed(client: TestClient) -> None:
    headers = {"origin": "http://localhost:5173", "host": "localhost:8000"}
    assert client.get("/api/health", headers=headers).status_code == 200
