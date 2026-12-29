# SPDX-License-Identifier: AGPL-3.0-or-later
"""Research: the questions of a report, looked into side by side."""

import asyncio
import json
from collections.abc import AsyncIterator
from contextlib import closing
from typing import Any

import pytest
from fastapi.testclient import TestClient

from marmalade import agent, chat, settings, store
from marmalade.db import connect
from marmalade.money import sample
from marmalade.wire import Delta, EngineError, Request
from tests.conftest import Script
from tests.test_chat import read_events
from tests.test_finance import call


@pytest.fixture(autouse=True)
def money() -> None:
    with closing(connect()) as conn:
        sample.load(conn)


def start(client: TestClient, mode: str = "finance") -> str:
    made = client.post("/api/conversations", json={"mode": mode, "research": True}).json()
    assert made["research"] is True
    return made["id"]


def send(client: TestClient, chat_id: str, text: str) -> tuple[list[Any], dict[str, Any]]:
    reply = client.post(f"/api/conversations/{chat_id}/messages", json={"content": text})
    messages = client.get(f"/api/conversations/{chat_id}").json()["messages"]
    return read_events(reply.text), messages[-1]


def names(request: Request) -> set[str]:
    return {t["function"]["name"] for t in request.tools}


def test_each_question_is_looked_into_and_then_the_report_is_written(
    client: TestClient, script: Script
) -> None:
    guess = [Delta(content="They spend $123.45 a month on dining.")]
    seen = script(
        [
            call("research", questions=["What is there?", {"question": "What goes to dining?"}]),
            call("calculate", expression="4000 * 2"),
            [Delta(content="- It comes to 8,000.")],
            call("get_spending", category="Dining"),
            guess,
            guess,
            [Delta(content="# Money\n\nIt is $8,000, and dining takes $123.45.")],
            [Delta(content="# Money\n\nIt is $8,000, and dining takes $123.45.")],
        ]
    )
    events, reply = send(client, start(client), "Look into my money")

    writer, researcher = names(seen[0]), names(seen[1])
    assert "research" in writer and "calculate" in writer and "get_spending" not in writer
    assert "research" not in researcher and "get_spending" in researcher
    assert "Look into my money" in seen[1].messages[1]["content"]
    assert "Your question:\nWhat is there?" in seen[1].messages[1]["content"]
    assert "alone:\n- What goes to dining?" in seen[1].messages[1]["content"]
    assert "8,000" not in str(seen[3].messages)  # nothing of the others gets in the way

    (step,) = reply["steps"]
    assert [p["label"] for p in step["parts"]] == ["What is there?", "What goes to dining?"]
    assert [s["name"] for p in step["parts"] for s in p["steps"]] == ["calculate", "get_spending"]
    assert all(p["ok"] for p in step["parts"])
    found = seen[6].messages[3]["content"]
    assert "## What is there?\n- It comes to 8,000." in found
    assert "couldn't be traced, so leave out: $123.45." in found and "[chart: " in found
    # What a researcher made up stays made up, and what one found is known.
    assert reply["figures"]["missing"] == ["$123.45"]

    parts = [data for name, data in events if name == "part"]
    assert [p["part"] for p in parts if "result" in p] == [0, 1]
    assert [data.get("ok") for name, data in events if name == "step"][-1] is True


def test_a_follow_up_has_the_findings(client: TestClient, script: Script) -> None:
    seen = script(
        [
            call("research", questions=["One?"]),
            [Delta(content="- The answer is blue.")],
            [Delta(content="# Report")],
            [Delta(content="Blue.")],
        ]
    )
    chat_id = start(client)
    send(client, chat_id, "Look into it")
    client.patch(f"/api/conversations/{chat_id}", json={"research": False})
    _, reply = send(client, chat_id, "Which color?")
    assert reply["content"] == "Blue." and reply["steps"] == []
    assert "- The answer is blue." in str(seen[3].messages) and "research" not in names(seen[3])


def replies(monkeypatch: pytest.MonkeyPatch, answer: Any) -> None:
    settings.change({"engine_source": "external"})

    async def stream(request: Request) -> AsyncIterator[Delta]:
        for delta in answer(request):
            yield delta
            await asyncio.sleep(0)

    monkeypatch.setattr(chat, "stream_chat", stream)


@pytest.mark.python_only
def test_one_that_fails_does_not_take_the_others_along(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    broken = {"Bad?"}

    def answer(request: Request) -> list[Delta]:
        asked = str(request.messages[1]["content"])
        if "Your question:" not in asked:
            done = request.messages[-1]["role"] == "tool"
            return (
                [Delta(content="Report")] if done else call("research", questions=["Bad?", "Ok?"])
            )
        if any(f"Your question:\n{question}" in asked for question in broken):
            raise EngineError("It fell over.")
        return [Delta(content="Found it.")]

    replies(monkeypatch, answer)
    chat_id = start(client)
    _, reply = send(client, chat_id, "Go")
    first, second = reply["steps"][0]["parts"]
    assert not first["ok"] and "It fell over." in first["result"]
    assert second["ok"] and reply["content"] == "Report"

    broken.add("Ok?")
    events, _ = send(client, chat_id, "Go again")
    assert dict(events)["error"]["message"] == "It fell over."


@pytest.mark.python_only
def test_stopping_keeps_what_was_found(monkeypatch: pytest.MonkeyPatch) -> None:
    def answer(request: Request) -> list[Delta]:
        if "Your question:" not in str(request.messages[1]["content"]):
            return call("research", questions=["One?", "Two?"])
        return [Delta(content="Found it.")]

    replies(monkeypatch, answer)
    with closing(connect()) as conn:
        made = store.create_conversation(conn, "finance", research=True)
        store.add_message(conn, made.id, "user", "Go")

    async def stop_early() -> None:
        events = chat.reply_events(made.id)
        async for event in events:
            if event.startswith("event: part") and '"result"' in event:
                await events.aclose()
                return

    asyncio.run(stop_early())
    with closing(connect()) as conn:
        reply = store.get_messages(conn, made.id)[-1]
    assert [p["result"] for p in reply.steps[0]["parts"]] == ["Found it.", ""]
    assert "Found it." in reply.steps[0]["result"] and not reply.steps[0]["ok"]


def test_research_needs_somewhere_to_look(client: TestClient, script: Script) -> None:
    script([])
    reply = client.post(
        f"/api/conversations/{start(client, 'chat')}/messages", json={"content": "Go"}
    )
    assert "Turn on Web or Finance" in dict(read_events(reply.text))["error"]["message"]


def test_too_many_questions_go_back(client: TestClient, script: Script) -> None:
    seen = script(
        [
            call("research", questions=[f"{n}?" for n in range(9)]),
            call("research", questions=[]),
            [Delta(content="Fine.")],
        ]
    )
    _, reply = send(client, start(client), "Go")
    assert "At most 8" in seen[1].messages[3]["content"]
    assert [s["ok"] for s in reply["steps"]] == [False, False]
    assert json.dumps(reply["steps"])


def test_an_answer_that_repeats_itself_is_stopped(client: TestClient, script: Script) -> None:
    stuck = [Delta(content="6dGaq9kL6SMLoUoM") for _ in range(500)]
    seen = script(
        [
            call("research", questions=["One?"]),
            [Delta(content="- It is blue.\n- [Here](https://a.example/"), *stuck],
            [Delta(content="# Report")],
        ]
    )
    _, reply = send(client, start(client), "Look into it")
    assert reply["steps"][0]["parts"][0]["result"] == "- It is blue."
    assert "6SML" not in str(seen[2].messages) and reply["content"] == "# Report"


def test_a_very_long_link_comes_back_whole(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    long = "https://www.google.com/goto?url=" + "CAESkAEB" * 40
    sent: list[str] = []

    def answer(request: Request) -> list[Delta]:
        sent.append(str(request.messages[-1]["content"]))
        return [Delta(content=f"It is [here]({sent[-1].split()[-1]}).")]

    replies(monkeypatch, answer)
    chat_id = client.post("/api/conversations", json={"mode": "chat"}).json()["id"]
    _, reply = send(client, chat_id, f"What is at {long}")
    assert len(sent[0]) < 70 and reply["content"] == f"It is [here]({long})."


def test_a_table_is_not_taken_for_an_answer_that_repeats_itself() -> None:
    assert agent.unstuck("|" + "---|" * 200) is None
    assert agent.unstuck("".join(f"| {n} | $5 |\n" for n in range(200))) is None
