# SPDX-License-Identifier: AGPL-3.0-or-later
import sqlite3
from contextlib import closing
from pathlib import Path

import pytest

from marmalade import secrets_store, store
from marmalade.db import MIGRATIONS, connect, database_path


def test_the_file_is_unreadable_without_the_key(data_dir: Path) -> None:
    with closing(connect()) as conn:
        chat = store.create_conversation(conn)
        store.add_message(conn, chat.id, "user", "my salary is a secret")
    raw = database_path().read_bytes()
    assert not raw.startswith(b"SQLite format 3") and b"salary" not in raw
    assert database_path().stat().st_mode & 0o777 == 0o600
    with closing(sqlite3.connect(database_path())) as plain:
        with pytest.raises(sqlite3.DatabaseError):
            plain.execute("SELECT * FROM conversations")


def test_an_old_plain_database_is_encrypted_with_everything_in_it(data_dir: Path) -> None:
    with closing(sqlite3.connect(database_path())) as old:
        old.executescript(MIGRATIONS[0])
        old.execute("PRAGMA user_version = 1")
        old.execute("INSERT INTO conversations VALUES ('a', 'Old chat', '2026', '2026')")
        old.execute(
            "INSERT INTO messages (conversation_id, role, content, created_at) "
            "VALUES ('a', 'user', 'remember this', '2026')"
        )
        old.commit()
    with closing(connect()) as conn:
        found = store.get_conversation(conn, "a")
    assert found is not None and found.title == "Old chat" and found.mode == "chat"
    assert found.messages[0].content == "remember this" and found.messages[0].steps == []
    assert b"remember this" not in database_path().read_bytes()
    assert not list(data_dir.glob("*.encrypting"))


def test_a_lost_key_never_replaces_the_database(data_dir: Path) -> None:
    connect().close()
    before = database_path().read_bytes()
    secrets_store.remove("database-key")
    with pytest.raises(secrets_store.SecretsUnavailable, match="missing"):
        connect()
    assert database_path().read_bytes() == before
    assert secrets_store.get("database-key") is None
