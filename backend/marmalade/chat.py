# SPDX-License-Identifier: AGPL-3.0-or-later
"""The chat API: saved conversations and streamed replies."""

import json
import sqlite3
from collections.abc import AsyncGenerator
from contextlib import closing
from typing import Any

from fastapi import APIRouter, HTTPException
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from marmalade import engines, settings, store
from marmalade.db import connect
from marmalade.engine import EngineError, engine_info, stream_chat

router = APIRouter(prefix="/api")


class NewMessage(BaseModel):
    content: str = Field(min_length=1)


class Rename(BaseModel):
    title: str = Field(min_length=1, max_length=200)


def _sse(event: str, data: dict[str, Any]) -> str:
    return f"event: {event}\ndata: {json.dumps(data)}\n\n"


def _title_from(text: str) -> str:
    title = " ".join(text.split())
    return title if len(title) <= 50 else title[:49].rstrip() + "…"


class EngineStatus(BaseModel):
    online: bool
    model: str | None
    state: str
    error: str | None = None


@router.get("/engine")
async def engine_status() -> EngineStatus:
    online, model = await engine_info()
    if online:
        state = "running"
    elif engines.managed():
        state = "loading"
    elif problem := engines.exit_problem():
        return EngineStatus(online=False, model=None, state="failed", error=problem)
    else:
        state = "stopped"
    return EngineStatus(online=online, model=model, state=state)


@router.get("/conversations")
def list_conversations() -> list[store.Conversation]:
    with closing(connect()) as conn:
        return store.list_conversations(conn)


@router.post("/conversations", status_code=201)
def create_conversation() -> store.Conversation:
    with closing(connect()) as conn:
        return store.create_conversation(conn)


@router.get("/conversations/{conversation_id}")
def get_conversation(conversation_id: str) -> store.ConversationDetail:
    with closing(connect()) as conn:
        conversation = store.get_conversation(conn, conversation_id)
    if conversation is None:
        raise HTTPException(404, "No such conversation")
    return conversation


@router.patch("/conversations/{conversation_id}")
def rename_conversation(conversation_id: str, body: Rename) -> dict[str, str]:
    with closing(connect()) as conn:
        if not store.rename_conversation(conn, conversation_id, body.title.strip()):
            raise HTTPException(404, "No such conversation")
    return {"title": body.title.strip()}


@router.delete("/conversations/{conversation_id}", status_code=204)
def delete_conversation(conversation_id: str) -> None:
    with closing(connect()) as conn:
        if not store.delete_conversation(conn, conversation_id):
            raise HTTPException(404, "No such conversation")


def _save_reply(conversation_id: str, content: str, reasoning: str) -> int:
    with closing(connect()) as conn:
        return store.add_message(conn, conversation_id, "assistant", content, reasoning)


async def reply_events(conversation_id: str, history: list[dict[str, str]]) -> AsyncGenerator[str]:
    """Stream the model's reply as server-sent events and save it.

    If the browser stops listening (the stop button), whatever was written so far is kept.
    """
    content = ""
    reasoning = ""
    saved = False
    try:
        async for delta in stream_chat(
            [{"role": "system", "content": settings.load().system_prompt}, *history]
        ):
            content += delta.content
            reasoning += delta.reasoning
            yield _sse("delta", {"content": delta.content, "reasoning": delta.reasoning})
        message_id = _save_reply(conversation_id, content, reasoning)
        saved = True
        yield _sse("done", {"message_id": message_id})
    except EngineError as error:
        if content or reasoning:
            _save_reply(conversation_id, content, reasoning)
            saved = True
        yield _sse("error", {"message": str(error)})
    finally:
        if not saved and (content or reasoning):
            _save_reply(conversation_id, content, reasoning)


@router.post("/conversations/{conversation_id}/messages")
def send_message(conversation_id: str, body: NewMessage) -> StreamingResponse:
    with closing(connect()) as conn:
        conversation = store.get_conversation(conn, conversation_id)
        if conversation is None:
            raise HTTPException(404, "No such conversation")
        store.add_message(conn, conversation_id, "user", body.content)
        if conversation.title == store.DEFAULT_TITLE:
            store.rename_conversation(conn, conversation_id, _title_from(body.content))
        history = _history(conn, conversation_id)
    return StreamingResponse(
        reply_events(conversation_id, history),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


def _history(conn: sqlite3.Connection, conversation_id: str) -> list[dict[str, str]]:
    return [
        {"role": message.role, "content": message.content}
        for message in store.get_messages(conn, conversation_id)
    ]
