# SPDX-License-Identifier: AGPL-3.0-or-later
"""Saving and loading conversations."""

import json
import sqlite3
import uuid
from datetime import UTC, datetime
from typing import Any, Literal

from pydantic import BaseModel

DEFAULT_TITLE = "New chat"
Mode = Literal["chat", "finance"]
Place = Literal["", "money", "portfolio"]  # the page a conversation belongs to


class Message(BaseModel):
    id: int
    role: str
    content: str
    reasoning: str
    steps: list[dict[str, Any]]  # what was looked up for it, see agent.Step
    figures: dict[str, Any] | None  # how its figures checked out
    created_at: str


class Conversation(BaseModel):
    id: str
    title: str
    mode: str
    place: str
    project_id: str | None
    research: bool  # whether its questions get a researched report
    created_at: str
    updated_at: str


class ConversationDetail(Conversation):
    messages: list[Message]


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="milliseconds")


def _conversation(row: sqlite3.Row) -> Conversation:
    return Conversation(**{key: row[key] for key in Conversation.model_fields})


def create_conversation(
    conn: sqlite3.Connection,
    mode: Mode = "chat",
    place: Place = "",
    project_id: str | None = None,
    research: bool = False,
) -> Conversation:
    conversation_id = uuid.uuid4().hex
    now = _now()
    with conn:
        conn.execute(
            "INSERT INTO conversations (id, title, mode, place, project_id, research, created_at, "
            "updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (conversation_id, DEFAULT_TITLE, mode, place, project_id, research, now, now),
        )
    return Conversation(
        id=conversation_id, title=DEFAULT_TITLE, mode=mode, place=place, project_id=project_id,
        research=research, created_at=now, updated_at=now,
    )  # fmt: skip


def list_conversations(conn: sqlite3.Connection, search: str = "") -> list[Conversation]:
    if not search:
        rows = conn.execute("SELECT * FROM conversations ORDER BY updated_at DESC").fetchall()
    else:
        escaped = search.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
        rows = conn.execute(
            "SELECT * FROM conversations c WHERE title LIKE ? ESCAPE '\\' OR EXISTS (SELECT 1 "
            "FROM messages WHERE conversation_id = c.id AND content LIKE ? ESCAPE '\\') "
            "ORDER BY updated_at DESC",
            (f"%{escaped}%", f"%{escaped}%"),
        ).fetchall()
    return [_conversation(row) for row in rows]


def get_conversation(conn: sqlite3.Connection, conversation_id: str) -> ConversationDetail | None:
    row = conn.execute("SELECT * FROM conversations WHERE id = ?", (conversation_id,)).fetchone()
    if row is None:
        return None
    return ConversationDetail(
        **_conversation(row).model_dump(), messages=get_messages(conn, conversation_id)
    )


def get_messages(conn: sqlite3.Connection, conversation_id: str) -> list[Message]:
    rows = conn.execute(
        "SELECT * FROM messages WHERE conversation_id = ? ORDER BY id", (conversation_id,)
    ).fetchall()
    return [
        Message(
            id=row["id"],
            role=row["role"],
            content=row["content"],
            reasoning=row["reasoning"],
            steps=json.loads(row["steps"]),
            figures=json.loads(row["figures"]) if row["figures"] else None,
            created_at=row["created_at"],
        )
        for row in rows
    ]


def change_conversation(
    conn: sqlite3.Connection,
    conversation_id: str,
    title: str | None = None,
    mode: Mode | None = None,
    research: bool | None = None,
) -> bool:
    with conn:
        cursor = conn.execute(
            "UPDATE conversations SET title = coalesce(?, title), mode = coalesce(?, mode), "
            "research = coalesce(?, research) WHERE id = ?",
            (title, mode, research, conversation_id),
        )
    return cursor.rowcount > 0


def move_conversation(
    conn: sqlite3.Connection, conversation_id: str, project_id: str | None
) -> None:
    """Put a conversation in a project, or with None take it out of the one it is in."""
    with conn:
        conn.execute(
            "UPDATE conversations SET project_id = ? WHERE id = ?", (project_id, conversation_id)
        )


def delete_conversation(conn: sqlite3.Connection, conversation_id: str) -> bool:
    with conn:
        cursor = conn.execute("DELETE FROM conversations WHERE id = ?", (conversation_id,))
    return cursor.rowcount > 0


def delete_from(conn: sqlite3.Connection, conversation_id: str, message_id: int) -> None:
    """Drop a message and everything after it."""
    with conn:
        conn.execute(
            "DELETE FROM messages WHERE conversation_id = ? AND id >= ?",
            (conversation_id, message_id),
        )


def add_message(
    conn: sqlite3.Connection,
    conversation_id: str,
    role: str,
    content: str,
    reasoning: str = "",
    steps: list[dict[str, Any]] | None = None,
    figures: dict[str, Any] | None = None,
) -> int | None:
    """Save a message. None if the conversation was deleted in the meantime."""
    now = _now()
    with conn:
        if not conn.execute(
            "UPDATE conversations SET updated_at = ? WHERE id = ?", (now, conversation_id)
        ).rowcount:
            return None
        cursor = conn.execute(
            "INSERT INTO messages (conversation_id, role, content, reasoning, steps, figures, "
            "created_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
            (conversation_id, role, content, reasoning, json.dumps(steps or [], default=str),
             json.dumps(figures) if figures else None, now),
        )  # fmt: skip
    return cursor.lastrowid
