# SPDX-License-Identifier: AGPL-3.0-or-later
"""Saving and loading conversations."""

import sqlite3
import uuid
from datetime import UTC, datetime

from pydantic import BaseModel

DEFAULT_TITLE = "New chat"


class Message(BaseModel):
    id: int
    role: str
    content: str
    reasoning: str
    created_at: str


class Conversation(BaseModel):
    id: str
    title: str
    created_at: str
    updated_at: str


class ConversationDetail(Conversation):
    messages: list[Message]


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="milliseconds")


def _conversation(row: sqlite3.Row) -> Conversation:
    return Conversation(
        id=row["id"],
        title=row["title"],
        created_at=row["created_at"],
        updated_at=row["updated_at"],
    )


def create_conversation(conn: sqlite3.Connection) -> Conversation:
    now = _now()
    conversation_id = uuid.uuid4().hex
    with conn:
        conn.execute(
            "INSERT INTO conversations (id, title, created_at, updated_at) VALUES (?, ?, ?, ?)",
            (conversation_id, DEFAULT_TITLE, now, now),
        )
    return Conversation(id=conversation_id, title=DEFAULT_TITLE, created_at=now, updated_at=now)


def list_conversations(conn: sqlite3.Connection) -> list[Conversation]:
    rows = conn.execute("SELECT * FROM conversations ORDER BY updated_at DESC").fetchall()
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
        "SELECT id, role, content, reasoning, created_at FROM messages "
        "WHERE conversation_id = ? ORDER BY id",
        (conversation_id,),
    ).fetchall()
    return [
        Message(
            id=row["id"],
            role=row["role"],
            content=row["content"],
            reasoning=row["reasoning"],
            created_at=row["created_at"],
        )
        for row in rows
    ]


def rename_conversation(conn: sqlite3.Connection, conversation_id: str, title: str) -> bool:
    with conn:
        cursor = conn.execute(
            "UPDATE conversations SET title = ? WHERE id = ?", (title, conversation_id)
        )
    return cursor.rowcount > 0


def delete_conversation(conn: sqlite3.Connection, conversation_id: str) -> bool:
    with conn:
        cursor = conn.execute("DELETE FROM conversations WHERE id = ?", (conversation_id,))
    return cursor.rowcount > 0


def add_message(
    conn: sqlite3.Connection,
    conversation_id: str,
    role: str,
    content: str,
    reasoning: str = "",
) -> int:
    now = _now()
    with conn:
        cursor = conn.execute(
            "INSERT INTO messages (conversation_id, role, content, reasoning, created_at) "
            "VALUES (?, ?, ?, ?, ?)",
            (conversation_id, role, content, reasoning, now),
        )
        conn.execute("UPDATE conversations SET updated_at = ? WHERE id = ?", (now, conversation_id))
    message_id = cursor.lastrowid
    assert message_id is not None
    return message_id
