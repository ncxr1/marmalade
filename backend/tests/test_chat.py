# SPDX-License-Identifier: AGPL-3.0-or-later
import json
import time
from typing import Any

import httpx2
import pytest

from tests.engine import (
    Delta,
    Refused,
    Request,
    Script,
    World,
    ask,
    change,
    messages,
    read_events,
)


def new_conversation(client: httpx2.Client) -> str:
    return client.post("/api/conversations").json()["id"]


def test_conversations_can_be_created_listed_renamed_and_deleted(client: httpx2.Client) -> None:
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


def send(client: httpx2.Client, conversation_id: str, text: str, **more: Any) -> list[Any]:
    response = client.post(
        f"/api/conversations/{conversation_id}/messages", json={"content": text, **more}
    )
    assert response.status_code == 200
    return [e for e in read_events(response.text) if e[0] != "status"]


def test_reply_streams_and_is_saved(client: httpx2.Client, script: Script) -> None:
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


def test_history_is_sent_to_the_engine(client: httpx2.Client, script: Script) -> None:
    seen = script([HELLO, HELLO])
    conversation_id = new_conversation(client)
    send(client, conversation_id, "First")
    send(client, conversation_id, "Second")

    assert [m["role"] for m in seen[1].messages] == ["system", "user", "assistant", "user"]


def test_editing_a_message_drops_what_came_after(client: httpx2.Client, script: Script) -> None:
    script([HELLO, HELLO, HELLO])
    conversation_id = new_conversation(client)
    send(client, conversation_id, "First")
    send(client, conversation_id, "Second")
    first = client.get(f"/api/conversations/{conversation_id}").json()["messages"][0]["id"]

    send(client, conversation_id, "First, better", replaces=first)
    after = client.get(f"/api/conversations/{conversation_id}").json()
    assert [m["content"] for m in after["messages"]] == ["First, better", "Hello there"]
    assert after["title"] == "First, better"


def test_retry_answers_the_last_question_again(client: httpx2.Client, script: Script) -> None:
    script([HELLO, [Delta(content="Second try")]])
    conversation_id = new_conversation(client)
    assert client.post(f"/api/conversations/{conversation_id}/retry").status_code == 409
    send(client, conversation_id, "Hi")
    client.post(f"/api/conversations/{conversation_id}/retry")
    messages = client.get(f"/api/conversations/{conversation_id}").json()["messages"]
    assert [m["content"] for m in messages] == ["Hi", "Second try"]


def test_search_looks_in_titles_and_messages(client: httpx2.Client, script: Script) -> None:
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


def test_engine_error_is_reported_and_the_question_is_kept(
    client: httpx2.Client, outside: World
) -> None:
    def broken(_: Request) -> list[Delta]:
        raise Refused("It fell over.")

    outside.model = broken
    change(engine_source="external")
    conversation_id = new_conversation(client)
    [(name, data)] = send(client, conversation_id, "Hi")
    assert name == "error" and "It fell over." in data["message"]
    assert [m["role"] for m in messages(conversation_id)] == ["user"]


def test_sending_to_a_missing_conversation_is_a_404(client: httpx2.Client) -> None:
    response = client.post("/api/conversations/nope/messages", json={"content": "Hi"})
    assert response.status_code == 404


def test_empty_message_is_rejected(client: httpx2.Client) -> None:
    conversation_id = new_conversation(client)
    response = client.post(f"/api/conversations/{conversation_id}/messages", json={"content": ""})
    assert response.status_code == 422


def test_stopping_midway_keeps_what_was_written(client: httpx2.Client, script: Script) -> None:
    script([[Delta(content="One. "), Delta(content="Two.")]])
    chat = new_conversation(client)
    url = f"/api/conversations/{chat}/messages"
    with client.stream("POST", url, json={"content": "Go"}) as reply:
        for line in reply.iter_lines():
            if "One." in line:
                break
    said = messages(chat)
    for _ in range(50):
        if len(said) == 2:
            break
        time.sleep(0.05)
        said = messages(chat)
    assert said[1]["content"].startswith("One.")


def parsed(**choice: Any) -> Any:
    return ask("parse_chunk", json.dumps({"choices": [choice]}))


def test_a_piece_of_an_answer_is_read() -> None:
    assert parsed(delta={"content": "Hi"}).content == "Hi"
    assert parsed(delta={"reasoning_content": "hmm"}).reasoning == "hmm"
    assert parsed(delta={}) is None
    assert ask("parse_chunk", '{"choices":[]}') is None


def test_model_name_comes_from_the_engine_models_answer() -> None:
    def named(*ids: str) -> list[str]:
        return [offer.name for offer in ask("parse_models", {"data": [{"id": i} for i in ids]})]

    assert named("some-model-Q4_K_M.gguf") == ["some-model-Q4_K_M"]
    assert named("/home/me/models/some.gguf", "Other") == ["some", "Other"]
    assert named() == []


def test_tool_calls_errors_and_length_are_read() -> None:
    asked = {"index": 0, "id": "a", "function": {"name": "calculate", "arguments": '{"exp'}}
    [part] = parsed(delta={"tool_calls": [asked]}).tools
    assert (part.index, part.id, part.name, part.arguments) == (0, "a", "calculate", '{"exp')
    assert parsed(delta={}, finish_reason="length").cut_off
    with pytest.raises(Refused, match="out of memory"):
        ask("parse_chunk", '{"error":{"message":"out of memory"}}')


def test_without_an_engine_the_answer_says_what_is_missing(client: httpx2.Client) -> None:
    events = send(client, new_conversation(client), "Hi")
    assert events == [
        ("error", {"message": "llama.cpp is not installed in Marmalade's data folder."})
    ]
