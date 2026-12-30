// SPDX-License-Identifier: AGPL-3.0-or-later
// How the database came to be, step by step. A step that has been released never changes.
#pragma once

inline constexpr const char *MIGRATIONS[] = {
    R"sql(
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
CREATE INDEX messages_by_conversation ON messages (conversation_id, id)
)sql",
    R"sql(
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
)
)sql",
    R"sql(
CREATE TABLE bills (
    merchant TEXT PRIMARY KEY,
    wanted INTEGER NOT NULL,
    cadence TEXT,
    amount REAL,
    due TEXT
)
)sql",
    R"sql(
ALTER TABLE quotes ADD COLUMN zone TEXT NOT NULL DEFAULT '';
CREATE TABLE held (
    date TEXT NOT NULL,
    account_id INTEGER NOT NULL REFERENCES accounts(id) ON DELETE CASCADE,
    symbol TEXT NOT NULL,
    kind TEXT NOT NULL,
    value REAL NOT NULL,
    PRIMARY KEY (date, account_id, symbol, kind)
)
)sql",
    R"sql(
CREATE TABLE projects (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    instructions TEXT NOT NULL,
    created_at TEXT NOT NULL
);
ALTER TABLE conversations ADD COLUMN project_id TEXT
    REFERENCES projects(id) ON DELETE SET NULL;
ALTER TABLE quotes ADD COLUMN source TEXT NOT NULL DEFAULT 'Yahoo Finance'
)sql",
    R"sql(
CREATE TABLE files (
    id INTEGER PRIMARY KEY,
    project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    name TEXT NOT NULL,
    size INTEGER NOT NULL,
    text TEXT NOT NULL,
    added_at TEXT NOT NULL,
    UNIQUE (project_id, name)
)
)sql",
    R"sql(
ALTER TABLE conversations ADD COLUMN research INTEGER NOT NULL DEFAULT 0
)sql",
    R"sql(
DELETE FROM quotes
)sql",
    R"sql(
CREATE TABLE imported (
    source TEXT NOT NULL,
    account_id INTEGER NOT NULL REFERENCES accounts(id) ON DELETE CASCADE,
    columns TEXT NOT NULL DEFAULT '',
    PRIMARY KEY (source, account_id)
)
)sql",
};
