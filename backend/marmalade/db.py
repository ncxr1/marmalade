# SPDX-License-Identifier: AGPL-3.0-or-later
"""The local database: SQLite encrypted with SQLCipher.

Every part of the app gets its connection from `connect()`. The key is a random 256-bit value
kept in the system keyring (see secrets_store.py).
"""

import os
import secrets
import sqlite3
import threading
from pathlib import Path
from typing import Any, cast

import sqlcipher3  # pyright: ignore[reportMissingTypeStubs]

from marmalade import secrets_store
from marmalade.config import data_dir

cipher: Any = sqlcipher3
DatabaseError: type[Exception] = cipher.DatabaseError
PLAIN_HEADER = b"SQLite format 3\x00"

MIGRATIONS = [
    """
    CREATE TABLE conversations (
        id TEXT PRIMARY KEY,
        title TEXT NOT NULL,
        created_at TEXT NOT NULL,
        updated_at TEXT NOT NULL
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
    """,
    """
    ALTER TABLE conversations ADD COLUMN mode TEXT NOT NULL DEFAULT 'chat';
    ALTER TABLE conversations ADD COLUMN place TEXT NOT NULL DEFAULT '';
    ALTER TABLE messages ADD COLUMN steps TEXT NOT NULL DEFAULT '[]';
    ALTER TABLE messages ADD COLUMN figures TEXT;

    CREATE TABLE connections (
        id INTEGER PRIMARY KEY,
        kind TEXT NOT NULL CHECK (kind IN ('simplefin', 'sample', 'manual')),
        created_at TEXT NOT NULL,
        last_sync TEXT,
        last_error TEXT,
        notices TEXT NOT NULL DEFAULT '[]',
        requests TEXT NOT NULL DEFAULT '[]'
    );
    CREATE TABLE accounts (
        id INTEGER PRIMARY KEY,
        connection_id INTEGER NOT NULL REFERENCES connections(id) ON DELETE CASCADE,
        source_id TEXT NOT NULL,
        institution TEXT NOT NULL,
        name TEXT NOT NULL,
        kind TEXT NOT NULL,
        kind_chosen INTEGER NOT NULL DEFAULT 0,
        currency TEXT NOT NULL DEFAULT 'USD',
        balance REAL NOT NULL,
        available REAL,
        balance_date TEXT NOT NULL,
        owed INTEGER NOT NULL DEFAULT 0,
        hidden INTEGER NOT NULL DEFAULT 0,
        UNIQUE (connection_id, source_id)
    );
    CREATE TABLE balances (
        account_id INTEGER NOT NULL REFERENCES accounts(id) ON DELETE CASCADE,
        date TEXT NOT NULL,
        balance REAL NOT NULL,
        PRIMARY KEY (account_id, date)
    );
    CREATE TABLE transactions (
        id INTEGER PRIMARY KEY,
        account_id INTEGER NOT NULL REFERENCES accounts(id) ON DELETE CASCADE,
        source_id TEXT NOT NULL,
        date TEXT NOT NULL,
        amount REAL NOT NULL,
        description TEXT NOT NULL,
        merchant TEXT NOT NULL,
        category TEXT NOT NULL,
        category_chosen INTEGER NOT NULL DEFAULT 0,
        pending INTEGER NOT NULL DEFAULT 0,
        UNIQUE (account_id, source_id)
    );
    CREATE INDEX transactions_by_date ON transactions (date);
    CREATE TABLE category_rules (merchant TEXT PRIMARY KEY, category TEXT NOT NULL);
    CREATE TABLE budgets (category TEXT PRIMARY KEY, monthly REAL NOT NULL);
    CREATE TABLE holdings (
        id INTEGER PRIMARY KEY,
        account_id INTEGER NOT NULL REFERENCES accounts(id) ON DELETE CASCADE,
        symbol TEXT NOT NULL,
        name TEXT NOT NULL,
        kind TEXT NOT NULL,
        shares REAL NOT NULL,
        cost_per_share REAL,
        price REAL,
        as_of TEXT NOT NULL,
        typed INTEGER NOT NULL DEFAULT 0
    );
    CREATE TABLE quotes (
        symbol TEXT PRIMARY KEY,
        name TEXT NOT NULL,
        kind TEXT NOT NULL,
        sector TEXT NOT NULL DEFAULT '',
        currency TEXT NOT NULL DEFAULT 'USD',
        price REAL NOT NULL,
        previous_close REAL,
        fetched_at TEXT NOT NULL
    );
    CREATE TABLE prices (
        symbol TEXT NOT NULL,
        date TEXT NOT NULL,
        close REAL NOT NULL,
        PRIMARY KEY (symbol, date)
    );
    CREATE TABLE price_ranges (
        symbol TEXT PRIMARY KEY,
        since TEXT NOT NULL,
        fetched_at TEXT NOT NULL
    );
    """,
    """
    CREATE TABLE bills (
        merchant TEXT PRIMARY KEY,
        wanted INTEGER NOT NULL,
        cadence TEXT,
        amount REAL,
        due TEXT
    );
    """,
    """
    ALTER TABLE quotes ADD COLUMN zone TEXT NOT NULL DEFAULT '';
    CREATE TABLE held (
        date TEXT NOT NULL,
        account_id INTEGER NOT NULL REFERENCES accounts(id) ON DELETE CASCADE,
        symbol TEXT NOT NULL,
        kind TEXT NOT NULL,
        value REAL NOT NULL,
        PRIMARY KEY (date, account_id, symbol, kind)
    );
    """,
    """
    CREATE TABLE projects (
        id TEXT PRIMARY KEY,
        name TEXT NOT NULL,
        instructions TEXT NOT NULL,
        created_at TEXT NOT NULL
    );
    ALTER TABLE conversations ADD COLUMN project_id TEXT
        REFERENCES projects(id) ON DELETE SET NULL;
    ALTER TABLE quotes ADD COLUMN source TEXT NOT NULL DEFAULT 'Yahoo Finance';
    """,
    """
    CREATE TABLE files (
        id INTEGER PRIMARY KEY,
        project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
        name TEXT NOT NULL,
        size INTEGER NOT NULL,
        text TEXT NOT NULL,
        added_at TEXT NOT NULL,
        UNIQUE (project_id, name)
    );
    """,
    "ALTER TABLE conversations ADD COLUMN research INTEGER NOT NULL DEFAULT 0;",
    # Kept prices are fetched once more, as they now say which funds are as good as cash.
    """
    DELETE FROM quotes;
    """,
]

_opening = threading.Lock()


def database_path() -> Path:
    return data_dir() / "marmalade.db"


def _is_plain(path: Path) -> bool:
    try:
        with open(path, "rb") as file:
            return file.read(16) == PLAIN_HEADER
    except OSError:
        return False


def _key(path: Path) -> str:
    """The database key. A new one is only made when there is no encrypted database yet, so a
    keyring that lost its key can never lead to an existing database being overwritten."""
    key = secrets_store.get("database-key")
    if key:
        return key
    if path.exists() and path.stat().st_size > 0 and not _is_plain(path):
        raise secrets_store.SecretsUnavailable(
            "The key to your Marmalade data is missing from your system's keyring, so the "
            f"database at {path} can't be opened."
        )
    key = secrets.token_hex(32)
    secrets_store.put("database-key", key)
    return key


def _open(path: Path, key: str) -> sqlite3.Connection:
    conn = cipher.connect(str(path), timeout=15, check_same_thread=False)
    conn.execute(f"PRAGMA key = \"x'{key}'\"")
    conn.row_factory = cipher.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return cast(sqlite3.Connection, conn)


def _tables(conn: sqlite3.Connection) -> dict[str, int]:
    names = conn.execute(
        "SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%'"
    ).fetchall()
    return {
        str(row[0]): int(conn.execute(f'SELECT count(*) FROM "{row[0]}"').fetchone()[0])
        for row in names
    }


def _encrypt(path: Path, key: str) -> None:
    """Turn a database from before encryption into an encrypted one. The old file is replaced
    only after the new one opens with the key and holds the same rows."""
    encrypted = path.with_suffix(".encrypting")
    encrypted.unlink(missing_ok=True)
    os.close(os.open(encrypted, os.O_WRONLY | os.O_CREAT, 0o600))
    plain = cipher.connect(str(path))
    try:
        before = _tables(plain)
        version = int(plain.execute("PRAGMA user_version").fetchone()[0])
        plain.execute(f"ATTACH DATABASE ? AS encrypted KEY \"x'{key}'\"", (str(encrypted),))
        plain.execute("SELECT sqlcipher_export('encrypted')")
        plain.execute(f"PRAGMA encrypted.user_version = {version}")
        plain.commit()
        plain.execute("DETACH DATABASE encrypted")
    finally:
        plain.close()
    check = _open(encrypted, key)
    try:
        after = _tables(check)
    finally:
        check.close()
    if after != before:
        encrypted.unlink()
        raise RuntimeError("Encrypting the database did not copy every row, so it was left as is.")
    os.replace(encrypted, path)


def connect() -> sqlite3.Connection:
    path = database_path()
    with _opening:
        key = _key(path)
        if _is_plain(path):
            _encrypt(path, key)
        if not path.exists():
            os.close(os.open(path, os.O_WRONLY | os.O_CREAT, 0o600))
        conn = _open(path, key)
        migrate(conn)
    return conn


def migrate(conn: sqlite3.Connection) -> None:
    version: int = conn.execute("PRAGMA user_version").fetchone()[0]
    for number, script in enumerate(MIGRATIONS[version:], start=version + 1):
        # One transaction per step, so a failure part way leaves the previous version intact.
        conn.executescript(f"BEGIN; {script} PRAGMA user_version = {number}; COMMIT;")
