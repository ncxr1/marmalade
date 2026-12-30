# SPDX-License-Identifier: AGPL-3.0-or-later
import json
import sqlite3
from contextlib import closing
from pathlib import Path

import httpx2
import pytest

from tests.engine import Delta, Script, database, program, talk

FIRST = """
    CREATE TABLE conversations (
        id TEXT PRIMARY KEY, title TEXT NOT NULL, created_at TEXT NOT NULL, updated_at TEXT NOT NULL
    );
    CREATE TABLE messages (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        conversation_id TEXT NOT NULL REFERENCES conversations(id) ON DELETE CASCADE,
        role TEXT NOT NULL CHECK (role IN ('user', 'assistant')),
        content TEXT NOT NULL,
        reasoning TEXT NOT NULL DEFAULT '',
        created_at TEXT NOT NULL
    );
    CREATE INDEX messages_by_conversation ON messages (conversation_id, id);
    PRAGMA user_version = 1;
    INSERT INTO conversations VALUES ('a', 'Old chat', '2026', '2026');
    INSERT INTO messages (conversation_id, role, content, created_at)
        VALUES ('a', 'user', 'remember this', '2026');
"""


def test_the_file_is_unreadable_without_the_key(script: Script) -> None:
    script([[Delta(content="Noted.")]])
    talk("my salary is a secret", mode="chat")
    raw = database().read_bytes()
    assert not raw.startswith(b"SQLite format 3") and b"salary" not in raw
    assert database().stat().st_mode & 0o777 == 0o600
    with closing(sqlite3.connect(database())) as plain:
        with pytest.raises(sqlite3.DatabaseError):
            plain.execute("SELECT * FROM conversations")


def test_an_old_plain_database_is_encrypted_with_everything_in_it(
    client: httpx2.Client, data_dir: Path
) -> None:
    with closing(sqlite3.connect(database())) as old:
        old.executescript(FIRST)
    found = client.get("/api/conversations/a").json()
    assert found["title"] == "Old chat" and found["mode"] == "chat"
    assert found["messages"][0]["content"] == "remember this"
    assert found["messages"][0]["steps"] == []
    assert b"remember this" not in database().read_bytes()
    assert not list(data_dir.glob("*.encrypting"))


def test_a_lost_key_never_replaces_the_database(client: httpx2.Client, data_dir: Path) -> None:
    client.get("/api/money")
    before, secrets = database().read_bytes(), data_dir / "secrets.json"
    secrets.write_text("{}")
    refused = client.get("/api/money")
    assert refused.status_code == 503 and "missing" in refused.json()["detail"]
    assert database().read_bytes() == before
    assert "database-key" not in json.loads(secrets.read_text())


def test_chats_are_there_the_next_time(script: Script, internet: str) -> None:
    script([[Delta(content="Hello")]])
    talk("Remember me", mode="chat")
    with program(internet) as again:
        assert [c["title"] for c in again.get("/api/conversations").json()] == ["Remember me"]
