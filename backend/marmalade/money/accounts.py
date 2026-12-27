# SPDX-License-Identifier: AGPL-3.0-or-later
"""Saving bank data: connections, accounts, transactions, holdings and what the user changed."""

import json
import secrets
import sqlite3
import threading
from contextlib import closing
from datetime import UTC, date, datetime, timedelta
from typing import Any, Literal

from pydantic import BaseModel, Field

from marmalade import secrets_store
from marmalade.db import connect
from marmalade.money import simplefin
from marmalade.money.categories import categorize, merchant_of

ACCESS = "simplefin-access"
KINDS = ("cash", "savings", "credit", "loan", "investment", "other")
Kind = Literal["cash", "savings", "credit", "loan", "investment", "other"]
DEBTS = ("credit", "loan")
FRESH = timedelta(hours=20)
# `by_hand`: added by the user, who keeps its balance. The account that collects typed holdings
# is worth what those holdings are, so it isn't one.
ACCOUNTS = (
    "SELECT a.*, c.kind = 'manual' AND a.source_id != 'manual' AS by_hand "
    "FROM accounts a JOIN connections c ON c.id = a.connection_id"
)

_syncing = threading.Lock()


class Connection(BaseModel):
    kind: str
    connected_at: str
    last_sync: str | None
    last_error: str | None
    notices: list[str]
    accounts: int


class Account(BaseModel):
    id: int
    institution: str
    name: str
    kind: str
    currency: str
    balance: float
    available: float | None
    balance_date: str
    owed: bool
    hidden: bool
    by_hand: bool


class NewAccount(BaseModel):
    name: str = Field(min_length=1, max_length=80, pattern=r"\S")
    kind: Kind
    balance: float = Field(ge=-1e12, le=1e12)  # for a card or loan, what is owed


class AccountError(Exception):
    pass


class AccountChange(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=80)
    kind: Kind | None = None
    owed: bool | None = None
    hidden: bool | None = None
    balance: float | None = Field(default=None, ge=-1e12, le=1e12)  # only one kept by hand


def now() -> datetime:
    return datetime.now(UTC)


def today() -> date:
    return date.today()


def guess_kind(name: str, balance: float, has_holdings: bool) -> str:
    text = name.lower()

    def has(*words: str) -> bool:
        return any(word in text for word in words)

    if has_holdings or has(
        "brokerage", "invest", " ira", "ira ", "roth", "401", "403(b)", "529", "stock", "hsa",
        "retirement", "crypto", "individual -",
    ) or text == "ira":  # fmt: skip
        return "investment"
    if has("mortgage", "loan", "heloc", "line of credit"):
        return "loan"
    if has("credit", "visa", "mastercard", "amex", "american express", "platinum", "rewards"):
        return "credit"
    if has("card") and not has("debit"):
        return "credit"
    if has("saving", "money market", "certificate", "cd ", "reserve", "vault"):
        return "savings"
    if has("checking", "chequing", "spend", "debit", "cash", "current"):
        return "cash"
    return "credit" if balance < 0 else "cash"


def connection_row(conn: sqlite3.Connection) -> sqlite3.Row | None:
    """The one live connection: a bank, or the sample data."""
    return conn.execute(
        "SELECT * FROM connections WHERE kind IN ('simplefin', 'sample') LIMIT 1"
    ).fetchone()


def connection(conn: sqlite3.Connection) -> Connection | None:
    row = connection_row(conn)
    if row is None:
        return None
    count = conn.execute(
        "SELECT count(*) FROM accounts WHERE connection_id = ?", (row["id"],)
    ).fetchone()[0]
    return Connection(
        kind=row["kind"],
        connected_at=row["created_at"],
        last_sync=row["last_sync"],
        last_error=row["last_error"],
        notices=json.loads(row["notices"]),
        accounts=count,
    )


def add_connection(conn: sqlite3.Connection, kind: str) -> int:
    cursor = conn.execute(
        "INSERT INTO connections (kind, created_at) VALUES (?, ?)",
        (kind, now().isoformat(timespec="seconds")),
    )
    assert cursor.lastrowid is not None
    return cursor.lastrowid


def _account(row: sqlite3.Row) -> Account:
    return Account(**{key: row[key] for key in Account.model_fields})


def list_accounts(conn: sqlite3.Connection, hidden: bool = True) -> list[Account]:
    where = "" if hidden else "WHERE a.hidden = 0"
    rows = conn.execute(f"{ACCOUNTS} {where} ORDER BY a.institution, a.name, a.id").fetchall()
    return [_account(row) for row in rows]


def _signed(balance: float, owed: bool) -> float:
    """Some banks report what you owe as a plain positive number. When an account is marked as
    money owed, its balance always counts against you."""
    return -abs(balance) if owed else balance


def _owing(amount: float, kind: str) -> float:
    """A card or loan typed in by hand counts against you, however the number was written."""
    return -abs(amount) if kind in DEBTS else amount


def _keep_balance(conn: sqlite3.Connection, account_id: int, balance: float) -> None:
    day = today().isoformat()
    conn.execute(
        "UPDATE accounts SET balance = ?, balance_date = ? WHERE id = ?",
        (balance, day, account_id),
    )
    conn.execute(
        "INSERT INTO balances VALUES (?, ?, ?) "
        "ON CONFLICT DO UPDATE SET balance = excluded.balance",
        (account_id, day, balance),
    )


def add_account(conn: sqlite3.Connection, new: NewAccount, currency: str) -> int:
    """An account for a bank or lender that can't be connected."""
    with conn:
        row = conn.execute("SELECT id FROM connections WHERE kind = 'manual' LIMIT 1").fetchone()
        connection_id = row["id"] if row else add_connection(conn, "manual")
        cursor = conn.execute(
            "INSERT INTO accounts (connection_id, source_id, institution, name, kind, "
            "kind_chosen, currency, balance, balance_date, owed) VALUES (?,?,?,?,?,1,?,0,?,?)",
            (connection_id, f"hand-{secrets.token_hex(8)}", "Added by you", new.name.strip(),
             new.kind, currency, today().isoformat(), int(new.kind in DEBTS)),
        )  # fmt: skip
        assert cursor.lastrowid is not None
        _keep_balance(conn, cursor.lastrowid, _owing(new.balance, new.kind))
    return cursor.lastrowid


def change_account(conn: sqlite3.Connection, account_id: int, change: AccountChange) -> bool:
    row = conn.execute(f"{ACCOUNTS} WHERE a.id = ?", (account_id,)).fetchone()
    if row is None:
        return False
    values = change.model_dump(exclude_none=True)
    typed = values.pop("balance", None)
    balance = None
    if row["by_hand"]:
        # Its sign follows from what it is, so there is no separate "money I owe" to set.
        kind = values.get("kind", row["kind"])
        before = abs(row["balance"]) if row["kind"] in DEBTS else row["balance"]
        balance = _owing(before if typed is None else typed, kind)
        values["owed"] = int(kind in DEBTS)
    elif typed is not None:
        raise AccountError("That balance comes from your bank.")
    elif "owed" in values:
        values["owed"] = int(values["owed"])
        # Turning it off gives back the plain number until the next sync brings the bank's own.
        values["balance"] = -abs(row["balance"]) if values["owed"] else abs(row["balance"])
    if "kind" in values:
        values["kind_chosen"] = 1
    if "hidden" in values:
        values["hidden"] = int(values["hidden"])
    if values:
        columns = ", ".join(f"{name} = ?" for name in values)
        with conn:
            conn.execute(
                f"UPDATE accounts SET {columns} WHERE id = ?",
                (*values.values(), account_id),
            )
            if "balance" in values:
                conn.execute(
                    "UPDATE balances SET balance = CASE WHEN ? THEN -abs(balance) "
                    "ELSE abs(balance) END WHERE account_id = ?",
                    (values["owed"], account_id),
                )
            if balance is not None and balance != row["balance"]:
                _keep_balance(conn, account_id, balance)
    return True


def remove_account(conn: sqlite3.Connection, account_id: int) -> bool:
    """Only one added by hand. A bank's accounts go when the bank is disconnected."""
    row = conn.execute(f"{ACCOUNTS} WHERE a.id = ?", (account_id,)).fetchone()
    if row is None or not row["by_hand"]:
        return False
    with conn:
        conn.execute("DELETE FROM accounts WHERE id = ?", (account_id,))
        forget_empty_manual(conn)
    return True


def forget_empty_manual(conn: sqlite3.Connection) -> None:
    conn.execute(
        "DELETE FROM connections WHERE kind = 'manual' AND NOT EXISTS "
        "(SELECT 1 FROM accounts a WHERE a.connection_id = connections.id)"
    )


def rules(conn: sqlite3.Connection) -> dict[str, str]:
    return {r["merchant"]: r["category"] for r in conn.execute("SELECT * FROM category_rules")}


def save(
    conn: sqlite3.Connection, connection_id: int, remote: list[simplefin.RemoteAccount], day: date
) -> None:
    """Write what a sync brought, in one step. Names, types and categories the user chose stay."""
    chosen = rules(conn)
    with conn:
        for found in remote:
            kind = guess_kind(found.name, found.balance, bool(found.holdings))
            known = conn.execute(
                "SELECT * FROM accounts WHERE connection_id = ? AND source_id = ?",
                (connection_id, found.source_id),
            ).fetchone()
            if known is None:
                cursor = conn.execute(
                    "INSERT INTO accounts (connection_id, source_id, institution, name, kind, "
                    "currency, balance, available, balance_date) VALUES (?,?,?,?,?,?,?,?,?)",
                    (connection_id, found.source_id, found.institution, found.name, kind,
                     found.currency, found.balance, found.available, found.balance_date),
                )  # fmt: skip
                account_id = cursor.lastrowid
                balance = found.balance
            else:
                account_id = known["id"]
                kind = known["kind"] if known["kind_chosen"] or not found.holdings else kind
                balance = _signed(found.balance, bool(known["owed"]))
                conn.execute(
                    "UPDATE accounts SET institution = ?, currency = ?, balance = ?, "
                    "available = ?, balance_date = ?, kind = ? WHERE id = ?",
                    (found.institution, found.currency, balance, found.available,
                     found.balance_date, kind, account_id),
                )  # fmt: skip
            conn.execute(
                "INSERT INTO balances (account_id, date, balance) VALUES (?, ?, ?) "
                "ON CONFLICT DO UPDATE SET balance = excluded.balance",
                (account_id, day.isoformat(), balance),
            )
            _save_transactions(conn, account_id, kind, found.transactions, chosen)
            _save_holdings(conn, account_id, found)
        remember_holdings(conn, day)


def _save_transactions(
    conn: sqlite3.Connection,
    account_id: int | None,
    kind: str,
    found: list[simplefin.RemoteTransaction],
    chosen: dict[str, str],
) -> None:
    # A pending item often comes back under a new id once it posts, so all of them are replaced.
    conn.execute("DELETE FROM transactions WHERE account_id = ? AND pending = 1", (account_id,))
    for item in found:
        merchant = merchant_of(item.description)
        category = chosen.get(merchant) or categorize(item.description, item.amount, kind)
        conn.execute(
            "INSERT INTO transactions (account_id, source_id, date, amount, description, "
            "merchant, category, category_chosen, pending) VALUES (?,?,?,?,?,?,?,?,?) "
            "ON CONFLICT (account_id, source_id) DO UPDATE SET date = excluded.date, "
            "amount = excluded.amount, description = excluded.description, "
            "merchant = excluded.merchant, pending = excluded.pending, "
            "category = CASE WHEN category_chosen THEN category ELSE excluded.category END",
            (account_id, item.source_id, item.date, item.amount, item.description, merchant,
             category, int(merchant in chosen), int(item.pending)),
        )  # fmt: skip


def _holding_kind(symbol: str, name: str) -> str:
    text = name.lower()
    if simplefin.is_cash(symbol, name):
        return "cash"
    if any(word in text for word in ("bitcoin", "ethereum", "crypto")):
        return "crypto"
    if "etf" in text.split():
        return "etf"
    if any(word in text for word in ("fund", "index", "target date", "admiral")):
        return "fund"
    if any(word in text for word in ("bond", "treasury", "note due")):
        return "bond"
    return "stock"


def _is_dollars(holding: simplefin.RemoteHolding, listed: set[str]) -> bool:
    """A deposit sweep or a money market fund: a share is always worth one dollar. A stock can
    be too for a day, but that one has had a price from the market before."""
    return (
        holding.value is not None
        and abs(holding.value - holding.shares) <= 0.01
        and holding.symbol not in listed
    )


def _save_holdings(
    conn: sqlite3.Connection, account_id: int | None, found: simplefin.RemoteAccount
) -> None:
    if not found.holdings:
        return  # some banks leave them out now and then; keep what is there
    listed = {r["symbol"] for r in conn.execute("SELECT symbol FROM quotes WHERE kind != 'cash'")}
    conn.execute("DELETE FROM holdings WHERE account_id = ?", (account_id,))
    conn.executemany(
        "INSERT INTO holdings (account_id, symbol, name, kind, shares, cost_per_share, price, "
        "as_of) VALUES (?,?,?,?,?,?,?,?)",
        [
            (account_id, h.symbol, h.name,
             "cash" if _is_dollars(h, listed) else _holding_kind(h.symbol, h.name), h.shares,
             h.cost_per_share, h.value / h.shares if h.value is not None else None,
             found.balance_date)
            for h in found.holdings
        ],
    )  # fmt: skip


def remember_holdings(conn: sqlite3.Connection, day: date) -> None:
    """Keep what is held on this day. Performance can only be worked out from these records, as
    a bank says what is held now and never what was held before."""
    rows = conn.execute(
        "SELECT h.account_id, h.symbol, h.name, h.kind, a.balance, "
        "h.shares * coalesce(h.price, h.cost_per_share, 0) AS value "
        "FROM holdings h JOIN accounts a ON a.id = h.account_id WHERE a.kind = 'investment'"
    ).fetchall()
    held: dict[tuple[int, str, str], float] = {}
    rest: dict[int, float] = {}  # what a balance has beyond its holdings, which is cash
    for row in rows:
        account = row["account_id"]
        cash = row["kind"] == "cash" or simplefin.is_cash(row["symbol"], row["name"])
        key = (account, "" if cash else row["symbol"], "cash" if cash else row["kind"])
        held[key] = held.get(key, 0) + row["value"]
        rest[account] = rest.get(account, row["balance"]) - row["value"]
    for account, amount in rest.items():
        if amount > 0:
            held[(account, "", "cash")] = held.get((account, "", "cash"), 0) + amount
    conn.execute("DELETE FROM held WHERE date = ?", (day.isoformat(),))
    conn.executemany(
        "INSERT INTO held VALUES (?, ?, ?, ?, ?)",
        [(day.isoformat(), *key, value) for key, value in held.items()],
    )


def mark_transfers(conn: sqlite3.Connection) -> int:
    """Money moved between the user's own accounts is not spending or income. Two entries of
    opposite amounts, in different accounts, within four days are a transfer when at least one of
    them reads like one or a card or loan is on one side."""
    rows = conn.execute(
        "SELECT t.id, t.account_id, t.date, t.amount, t.category, a.kind FROM transactions t "
        "JOIN accounts a ON a.id = t.account_id WHERE t.category_chosen = 0 ORDER BY t.date, t.id"
    ).fetchall()
    incoming: dict[int, list[sqlite3.Row]] = {}
    for row in rows:
        if row["amount"] > 0:
            incoming.setdefault(round(row["amount"] * 100), []).append(row)
    used: set[int] = set()
    changed: list[tuple[int]] = []
    for row in rows:
        if row["amount"] >= 0:
            continue
        day = date.fromisoformat(row["date"])
        best: tuple[int, sqlite3.Row] | None = None
        for other in incoming.get(round(-row["amount"] * 100), []):
            if other["id"] in used or other["account_id"] == row["account_id"]:
                continue
            gap = abs((date.fromisoformat(other["date"]) - day).days)
            reads_like_one = "Transfers" in (row["category"], other["category"])
            pays_a_debt = other["kind"] in ("credit", "loan") and row["kind"] in ("cash", "savings")
            invests = other["kind"] == "investment" and row["category"] == "Investments"
            if gap <= 4 and (reads_like_one or pays_a_debt or invests):
                if best is None or gap < best[0]:
                    best = (gap, other)
        if best:
            used.add(best[1]["id"])
            changed += [(row["id"],), (best[1]["id"],)]
    with conn:
        conn.executemany("UPDATE transactions SET category = 'Transfers' WHERE id = ?", changed)
    return len(changed) // 2


def sort_again(conn: sqlite3.Connection) -> int:
    """Apply today's rules to what is already saved, leaving what the user filed. A bank only
    sends recent payments again, so older ones would otherwise keep an old mistake for ever."""
    rows = conn.execute(
        "SELECT t.id, t.description, t.amount, t.merchant, t.category, t.category_chosen, "
        "a.kind FROM transactions t JOIN accounts a ON a.id = t.account_id"
    ).fetchall()
    chosen = rules(conn)
    changed: list[tuple[str, str, int, int]] = []
    for row in rows:
        merchant = merchant_of(row["description"])
        category, filed = row["category"], row["category_chosen"]
        if not filed:
            category = chosen.get(merchant) or categorize(
                row["description"], row["amount"], row["kind"]
            )
            filed = int(merchant in chosen)
        if (merchant, category) != (row["merchant"], row["category"]):
            changed.append((merchant, category, filed, row["id"]))
    with conn:
        conn.executemany(
            "UPDATE transactions SET merchant = ?, category = ?, category_chosen = ? WHERE id = ?",
            changed,
        )
    mark_transfers(conn)
    return len(changed)


def set_category(
    conn: sqlite3.Connection, transaction_id: int, category: str, every: bool
) -> int | None:
    """Change one transaction, or every one from that merchant now and later. Returns how many
    changed, or None if there is no such transaction."""
    row = conn.execute(
        "SELECT merchant FROM transactions WHERE id = ?", (transaction_id,)
    ).fetchone()
    if row is None:
        return None
    with conn:
        if not every:
            conn.execute(
                "UPDATE transactions SET category = ?, category_chosen = 1 WHERE id = ?",
                (category, transaction_id),
            )
            return 1
        conn.execute(
            "INSERT INTO category_rules (merchant, category) VALUES (?, ?) "
            "ON CONFLICT DO UPDATE SET category = excluded.category",
            (row["merchant"], category),
        )
        cursor = conn.execute(
            "UPDATE transactions SET category = ?, category_chosen = 1 WHERE merchant = ?",
            (category, row["merchant"]),
        )
        return cursor.rowcount


def connect_bank(token: str) -> None:
    """Claim a setup token and remember the connection. The first sync is a separate step."""
    with closing(connect()) as conn:
        row = connection_row(conn)
        if row is not None and row["kind"] == "simplefin":
            raise simplefin.SimpleFinError("A bank connection is already set up. Disconnect first.")
    simplefin.claim_url(token)  # refuse a bad token before anything is changed
    access = simplefin.claim(token)
    secrets_store.put(ACCESS, access)
    with closing(connect()) as conn, conn:
        if row is not None:  # the sample data and its budgets
            conn.execute("DELETE FROM connections WHERE kind = 'sample'")
            conn.execute("DELETE FROM budgets")
        add_connection(conn, "simplefin")


def disconnect() -> None:
    """Forget the connection and delete everything it brought from this computer."""
    secrets_store.remove(ACCESS)
    with closing(connect()) as conn, conn:
        row = connection_row(conn)
        if row is not None and row["kind"] == "sample":
            conn.execute("DELETE FROM budgets")
        conn.execute("DELETE FROM connections WHERE kind IN ('simplefin', 'sample')")


def _recent(requests: list[str], moment: datetime) -> list[str]:
    return [r for r in requests if moment - datetime.fromisoformat(r) < timedelta(days=1)]


def sync(first: bool = False) -> Connection:
    """Bring in what is new. SimpleFIN limits requests per day, so too many are refused here."""
    if not _syncing.acquire(blocking=False):
        raise simplefin.SimpleFinError("A sync is already running.")
    try:
        with closing(connect()) as conn:
            row = connection_row(conn)
            if row is None or row["kind"] != "simplefin":
                raise simplefin.SimpleFinError("No bank is connected.")
            access = secrets_store.get(ACCESS)
            if not access:
                raise simplefin.SimpleFinError(
                    "The connection's access key is missing from your keyring. Disconnect, then "
                    "connect with a new token."
                )
            moment = now()
            made = _recent(json.loads(row["requests"]), moment)
            if made and not first:
                wait = simplefin.SHORTEST_GAP - (moment - datetime.fromisoformat(made[-1]))
                if wait > timedelta(0):
                    minutes = int(wait.total_seconds() // 60) + 1
                    raise simplefin.SimpleFinError(
                        f"Just synced. You can sync again in {minutes} min."
                    )
            if len(made) >= simplefin.DAILY_REQUESTS:
                raise simplefin.SimpleFinError(
                    "That's as often as SimpleFIN allows in a day. Try again tomorrow."
                )
            since = None
            if row["last_sync"]:
                since = datetime.fromisoformat(row["last_sync"]).date() - simplefin.OVERLAP
            try:
                answer, requests = simplefin.fetch(access, since, today())
            except simplefin.SimpleFinError as error:
                with conn:
                    conn.execute(
                        "UPDATE connections SET last_error = ?, requests = ? WHERE id = ?",
                        (str(error), json.dumps([*made, moment.isoformat()]), row["id"]),
                    )
                raise
            save(conn, row["id"], answer.accounts, today())
            mark_transfers(conn)
            with conn:
                conn.execute(
                    "UPDATE connections SET last_sync = ?, last_error = NULL, notices = ?, "
                    "requests = ? WHERE id = ?",
                    (moment.isoformat(timespec="seconds"), json.dumps(answer.notices),
                     json.dumps([*made, *[moment.isoformat()] * requests]), row["id"]),
                )  # fmt: skip
            result = connection(conn)
            assert result is not None
            return result
    finally:
        _syncing.release()


def due(conn: sqlite3.Connection) -> bool:
    """Whether the daily sync should run now. After a failure it waits a few hours."""
    row = connection_row(conn)
    if row is None or row["kind"] != "simplefin":
        return False
    moment = now()
    made: list[str] = json.loads(row["requests"])
    if row["last_error"] and made:
        if moment - datetime.fromisoformat(made[-1]) < timedelta(hours=3):
            return False
    if row["last_sync"] is None:
        return True
    return moment - datetime.fromisoformat(row["last_sync"]) >= FRESH


def summary_row(conn: sqlite3.Connection) -> dict[str, Any]:
    """Counts other parts of the app need to know what there is to work with."""
    accounts = conn.execute("SELECT count(*) FROM accounts").fetchone()[0]
    holdings = conn.execute("SELECT count(*) FROM holdings").fetchone()[0]
    return {"accounts": accounts, "holdings": holdings}
