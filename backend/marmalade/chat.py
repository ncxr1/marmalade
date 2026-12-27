# SPDX-License-Identifier: AGPL-3.0-or-later
"""The chat API: saved conversations and streamed replies."""

import json
import sqlite3
from collections.abc import AsyncGenerator
from contextlib import closing
from typing import Any

import anyio.to_thread
from fastapi import APIRouter, HTTPException
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from marmalade import agent, engines, files, projects, research, state, store, websearch
from marmalade.db import connect
from marmalade.engine import stream_chat
from marmalade.money.accounts import today
from marmalade.prompts import Role, system_prompt
from marmalade.settings import is_local
from marmalade.tools import Setup, available, for_research
from marmalade.wire import EngineError

router = APIRouter(prefix="/api")
KEEP_STEPS = 2  # how many earlier answers go back to the model with their lookups


class NewConversation(BaseModel):
    mode: store.Mode = "chat"
    place: store.Place = ""
    project_id: str | None = None
    research: bool = False


class NewMessage(BaseModel):
    content: str = Field(min_length=1, max_length=200_000)
    replaces: int | None = None  # an earlier message to rewrite, dropping what came after


class Change(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=200)
    mode: store.Mode | None = None
    project_id: str | None = None  # "" takes it out of its project
    research: bool | None = None


def _need_project(conn: sqlite3.Connection, project_id: str | None) -> None:
    if project_id and projects.find(conn, project_id) is None:
        raise HTTPException(404, "No such space")


def _sse(event: str, data: dict[str, Any]) -> str:
    return f"event: {event}\ndata: {json.dumps(data, default=str)}\n\n"


def _title_from(text: str) -> str:
    title = " ".join(text.split())
    return title if len(title) <= 50 else title[:49].rstrip() + "…"


@router.get("/conversations")
def list_conversations(search: str = "") -> list[store.Conversation]:
    with closing(connect()) as conn:
        return store.list_conversations(conn, search.strip())


@router.post("/conversations", status_code=201)
def create_conversation(body: NewConversation | None = None) -> store.Conversation:
    body = body or NewConversation()
    with closing(connect()) as conn:
        _need_project(conn, body.project_id)
        return store.create_conversation(
            conn, body.mode, body.place, body.project_id, body.research
        )


@router.get("/conversations/{conversation_id}")
def get_conversation(conversation_id: str) -> store.ConversationDetail:
    with closing(connect()) as conn:
        conversation = store.get_conversation(conn, conversation_id)
    if conversation is None:
        raise HTTPException(404, "No such conversation")
    return conversation


@router.patch("/conversations/{conversation_id}")
def change_conversation(conversation_id: str, body: Change) -> store.Conversation:
    title = body.title.strip() if body.title else None
    with closing(connect()) as conn:
        _need_project(conn, body.project_id)
        store.change_conversation(conn, conversation_id, title or None, body.mode, body.research)
        if body.project_id is not None:
            store.move_conversation(conn, conversation_id, body.project_id or None)
        found = store.get_conversation(conn, conversation_id)
    if found is None:
        raise HTTPException(404, "No such conversation")
    return store.Conversation(**found.model_dump(exclude={"messages"}))


@router.delete("/conversations/{conversation_id}", status_code=204)
def delete_conversation(conversation_id: str) -> None:
    with closing(connect()) as conn:
        if not store.delete_conversation(conn, conversation_id):
            raise HTTPException(404, "No such conversation")


def _history(messages: list[store.Message]) -> list[dict[str, Any]]:
    replies = [m.id for m in messages if m.role == "assistant"]
    recent = set(replies[-KEEP_STEPS:])
    out: list[dict[str, Any]] = []
    for message in messages:
        out += agent.past(message.role, message.content, message.steps, message.id in recent)
    return out


async def _prepare(conversation_id: str) -> agent.Turn:
    now = await state.now()
    if now.engine.online and not now.target.model and now.settings.engine_source == "external":
        raise EngineError("Choose a model first, from the list at the top of a chat.")
    with closing(connect()) as conn:
        conversation = store.get_conversation(conn, conversation_id)
        if conversation is None:
            raise EngineError("This chat was deleted.")
        project = conversation.project_id
        kept = [file.name for file in files.listed(conn, project)] if project else []
        space = projects.find(conn, project) if project else None

        def told(role: Role) -> str:
            return system_prompt(
                conn, conversation.mode, conversation.place, now.settings, now.abilities, today(),
                space, kept, role,
            )  # fmt: skip

        prompt = told("writer" if conversation.research else "assistant")
        theirs = told("researcher") if conversation.research else ""
    finance = conversation.mode == "finance"
    context = now.abilities.context
    history = _history(conversation.messages)
    # Its own answers don't count: an address in one may be made up.
    shown = [str(m["content"]) for m in history if m["role"] != "assistant"]
    replies = [m for m in conversation.messages if m.role == "assistant"]
    given = [m.content for m in conversation.messages if m.role == "user"]
    given += [text for m in replies[-KEEP_STEPS:] for text in agent.results(m.steps)]
    tools = available(now.abilities, finance, bool(kept))
    crew = None
    if conversation.research:
        if not tools:
            raise EngineError("Research needs somewhere to look. Turn on Web or Finance.")
        tools, others = for_research(tools)
        # A model on this computer would only get slower with several questions at once.
        alone = now.settings.engine_source == "managed" or is_local(now.target.url)
        crew = research.Researchers(theirs, others, 1 if alone else research.TOGETHER)
    return agent.Turn(
        target=now.target,
        system=prompt,
        history=history,
        tools=tools,
        setup=Setup(
            now.abilities,
            rows=60 if context >= 16384 else 25,
            room=agent.result_room(context),
            web=now.web,
            seen=websearch.links("\n".join(shown)),
            library=now.library,
            project=project,
        ),
        check=finance or conversation.research,
        long=conversation.research,
        crew=crew,
        given=given,
        rounds=now.settings.tool_rounds,
        temperature=now.settings.temperature,
        thinking=None if now.engine.thinking is False else now.abilities.thinking,
        tools_in_text=not now.abilities.tools,
        context=context,
        said=[
            *((m.content, (m.figures or {}).get("missing", [])) for m in replies),
            *(said for m in replies for said in agent.findings(m.steps)),
        ],
    )


def _save(conversation_id: str, turn: agent.Turn) -> int | None:
    with closing(connect()) as conn:
        return store.add_message(
            conn, conversation_id, "assistant", turn.content, turn.reasoning.strip(),
            turn.steps, turn.checked,
        )  # fmt: skip


async def reply_events(conversation_id: str) -> AsyncGenerator[str]:
    """Stream the model's reply as server-sent events and save it.

    If the window stops listening (the stop button), whatever was written so far is kept.
    """
    turn: agent.Turn | None = None
    saved = False
    try:
        now = await state.now()
        if state.needs_start(now.settings, now.engine.online):
            yield _sse("status", {"text": "Loading the model…"})
            try:
                await anyio.to_thread.run_sync(engines.start)
            except engines.EngineBusy as error:
                raise EngineError(str(error)) from error
        if engines.managed():
            await state.wait_until_ready()
        engines.touch()
        turn = await _prepare(conversation_id)
        yield _sse("status", {"text": ""})
        async for event in agent.run(turn, stream_chat):
            engines.touch()
            yield _sse(event.kind, event.data)
        message_id = _save(conversation_id, turn)
        saved = True
        yield _sse("done", {"message_id": message_id})
    except EngineError as error:
        if turn and (turn.content or turn.steps):
            _save(conversation_id, turn)
        saved = True
        yield _sse("error", {"message": str(error)})
    finally:
        if not saved and turn and (turn.content or turn.reasoning or turn.steps):
            _save(conversation_id, turn)


def _stream(conversation_id: str) -> StreamingResponse:
    return StreamingResponse(
        reply_events(conversation_id),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@router.post("/conversations/{conversation_id}/messages")
def send_message(conversation_id: str, body: NewMessage) -> StreamingResponse:
    with closing(connect()) as conn:
        conversation = store.get_conversation(conn, conversation_id)
        if conversation is None:
            raise HTTPException(404, "No such conversation")
        first = not conversation.messages
        if body.replaces is not None:
            old = next((m for m in conversation.messages if m.id == body.replaces), None)
            if old is None or old.role != "user":
                raise HTTPException(404, "No such message")
            store.delete_from(conn, conversation_id, old.id)
            first = old.id == conversation.messages[0].id
        store.add_message(conn, conversation_id, "user", body.content)
        if first and conversation.title in (
            store.DEFAULT_TITLE,
            _title_from(conversation.messages[0].content) if conversation.messages else "",
        ):
            store.change_conversation(conn, conversation_id, _title_from(body.content))
    return _stream(conversation_id)


@router.post("/conversations/{conversation_id}/retry")
def retry(conversation_id: str) -> StreamingResponse:
    """Answer the last question again."""
    with closing(connect()) as conn:
        conversation = store.get_conversation(conn, conversation_id)
        if conversation is None:
            raise HTTPException(404, "No such conversation")
        asked = [m for m in conversation.messages if m.role == "user"]
        if not asked:
            raise HTTPException(409, "There is no question to answer yet")
        after = [m for m in conversation.messages if m.id > asked[-1].id]
        if after:
            store.delete_from(conn, conversation_id, after[0].id)
    return _stream(conversation_id)
