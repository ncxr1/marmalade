# SPDX-License-Identifier: AGPL-3.0-or-later
import base64
import json
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any

import httpx2
import pytest

from tests.engine import Refused, Row, World, ask, sql, waits

TODAY = date.today()
CLAIM = "https://bridge.simplefin.org/simplefin/claim/abc"
ACCESS = "https://user:s3cret@bridge.simplefin.org/simplefin"


def token(url: str = CLAIM) -> str:
    return base64.b64encode(url.encode()).decode()


def at(days_ago: int) -> int:
    day = datetime.now(UTC) - timedelta(days=days_ago)
    return int(day.replace(hour=12).timestamp())


def body(**more: Any) -> dict[str, Any]:
    return {
        "errlist": [],
        "connections": [{"conn_id": "c1", "name": "My Bank"}],
        "accounts": [
            {
                "id": "a1", "conn_id": "c1", "name": "Checking 123456789", "currency": "USD",
                "balance": "1500.25", "balance-date": at(0),
                "transactions": [
                    {"id": "t1", "posted": at(3), "amount": "-42.10", "description": "KROGER #12"},
                    {"id": "t2", "posted": 0, "amount": "-9.99", "description": "SPOTIFY",
                     "pending": True, "transacted_at": at(1)},
                ],
            }
        ],
        **more,
    }  # fmt: skip


answers: list[dict[str, Any]] = []


@pytest.fixture
def server(outside: World) -> list[httpx2.Request]:
    """A stand-in SimpleFIN server. Change `answers` to change what it says."""
    seen: list[httpx2.Request] = []

    def handle(request: httpx2.Request) -> httpx2.Response:
        seen.append(request)
        if request.method == "POST":
            return httpx2.Response(200, text=ACCESS)
        return httpx2.Response(200, json=answers[min(len(seen), len(answers)) - 1])

    outside.bank = handle
    answers[:] = [body()]
    return seen


@pytest.fixture
def connected(client: httpx2.Client, server: list[httpx2.Request]) -> list[httpx2.Request]:
    assert client.post("/api/money/connect", json={"token": token()}).status_code == 200
    return server


def read(bank: dict[str, Any]) -> Row:
    return ask("read_bank", bank, TODAY)


def test_only_simplefin_addresses_are_used() -> None:
    assert ask("claim_url", f" {token()[:20]}\n{token()[20:]} ") == CLAIM
    assert ask("claim_url", token().rstrip("=")) == CLAIM
    for bad in (
        "http://bridge.simplefin.org/simplefin/claim/abc",
        "https://simplefin.org.evil.example/claim/abc",
        "https://evilsimplefin.org/claim/abc",
        "https://bridge.simplefin.org@evil.example/claim/abc",
    ):
        with pytest.raises(Refused):
            ask("claim_url", token(bad))
    with pytest.raises(Refused):
        ask("claim_url", "hello")


def test_connecting_brings_everything_in_and_never_shows_the_secret(
    client: httpx2.Client, server: list[httpx2.Request], data_dir: Path
) -> None:
    client.post("/api/money/sample")
    response = client.post("/api/money/connect", json={"token": token()})
    assert response.status_code == 200, response.text
    assert response.json()["accounts"] == 1

    money = client.get("/api/money")
    assert money.json()["totals"]["net_worth"] == 1500.25  # the sample data is gone
    assert money.json()["budgets"] == []
    assert money.json()["accounts"][0]["name"] == "Checking ••6789"
    assert money.json()["accounts"][0]["institution"] == "My Bank"
    everything = response.text + money.text + client.get("/api/settings").text
    assert "s3cret" not in everything
    assert b"s3cret" not in (data_dir / "marmalade.db").read_bytes()

    fetched = [r for r in server if r.method == "GET"]
    assert "s3cret" not in str(fetched[0].url)
    assert fetched[0].headers["authorization"].startswith("Basic ")
    for request in fetched:
        query = dict(request.url.params)
        assert int(query["end-date"]) - int(query["start-date"]) <= 45 * 86400
        assert query["version"] == "2"


def test_syncing_again_updates_without_duplicates(
    client: httpx2.Client, connected: list[httpx2.Request]
) -> None:
    [[first]] = sql("SELECT id FROM transactions WHERE source_id = 't1'")
    client.patch(f"/api/money/transactions/{first}", json={"category": "Gifts and donations"})

    later = body()
    items = later["accounts"][0]["transactions"]
    items[1] = {"id": "t2-posted", "posted": at(0), "amount": "-9.99", "description": "SPOTIFY"}
    answers[:] = [later]
    waits(sync=0)
    assert client.post("/api/money/sync").status_code == 200
    assert sql("SELECT source_id, category, pending FROM transactions ORDER BY source_id") == [
        ("t1", "Gifts and donations", 0),  # what the user chose stays
        ("t2-posted", "Subscriptions", 0),  # and the pending copy is gone
    ]
    span = dict(connected[-1].url.params)
    assert int(span["end-date"]) - int(span["start-date"]) <= 9 * 86400  # only the last days


def test_syncing_too_often_is_refused(
    client: httpx2.Client, connected: list[httpx2.Request]
) -> None:
    def refused() -> str:
        reply = client.post("/api/money/sync")
        assert reply.status_code == 409
        return reply.json()["detail"]

    assert "Just synced" in refused()
    many = [(datetime.now(UTC) - timedelta(hours=1)).isoformat()] * 20
    sql("UPDATE connections SET requests = ?", json.dumps(many))
    count = len(connected)
    assert "tomorrow" in refused()
    assert len(connected) == count


@pytest.mark.parametrize(
    ("status", "words"), [(402, "payment"), (403, "no longer accepts"), (500, "error 500")]
)
def test_a_failed_sync_keeps_what_was_there(
    client: httpx2.Client,
    connected: list[httpx2.Request],
    outside: World,
    status: int,
    words: str,
) -> None:
    waits(sync=0)
    outside.bank = lambda _: httpx2.Response(status, text="user:s3cret")
    response = client.post("/api/money/sync")
    assert response.status_code == 409
    assert words in response.json()["detail"] and "s3cret" not in response.text
    after = client.get("/api/money").json()
    assert after["totals"]["cash"] == 1500.25
    assert words in after["connection"]["last_error"]
    assert ask("chores") is False  # it doesn't try again right away


def test_a_used_token_warns_the_user(client: httpx2.Client, outside: World) -> None:
    outside.bank = lambda _: httpx2.Response(403)
    client.post("/api/money/sample")
    response = client.post("/api/money/connect", json={"token": token()})
    assert response.status_code == 400
    assert "someone else may have" in response.json()["detail"].replace("\n", " ")
    assert client.get("/api/money").json()["connection"]["kind"] == "sample"  # nothing changed


def test_disconnecting_deletes_everything(client: httpx2.Client, server: Any) -> None:
    client.post("/api/money/connect", json={"token": token()})
    assert client.delete("/api/money/connection").status_code == 204
    after = client.get("/api/money").json()
    assert after["connection"] is None and after["accounts"] == []
    assert client.get("/api/money/transactions").json()["count"] == 0


def test_reads_the_older_format_and_skips_what_is_broken() -> None:
    answer = read(
        {
            "errors": ["Reconnect https://user:pw@bridge.simplefin.org/x <b>now</b>\n"],
            "accounts": [
                {"id": "x", "org": {"name": "Old Bank"}, "name": "Savings", "balance": "10"},
                {"id": "y", "name": "No balance"},
                {"id": "z", "name": "Bad", "balance": "NaN"},
                "nonsense",
            ],
        }
    )
    assert [(a[0], a[1]) for a in answer.accounts] == [("x", "Old Bank")]
    assert "pw" not in answer.notices[0]


def test_first_sync_walks_back_in_windows(
    client: httpx2.Client, server: list[httpx2.Request]
) -> None:
    old = body()
    old["accounts"][0]["transactions"] = [
        {"id": "t0", "posted": at(100), "amount": "-5", "description": "KROGER"}
    ]
    empty = body()
    empty["accounts"][0]["transactions"] = []
    claimed: dict[str, Any] = {}
    answers[:] = [claimed, body(), empty, old, empty, empty]
    client.post("/api/money/connect", json={"token": token()})
    assert len([r for r in server if r.method == "GET"]) == 5  # it stops after two empty windows
    assert {row[0] for row in sql("SELECT source_id FROM transactions")} == {"t0", "t1", "t2"}
    assert client.get("/api/money").json()["totals"]["cash"] == 1500.25  # from the newest window


def test_cost_basis_is_read_either_way() -> None:
    def cost(shares: float, value: float, basis: float | None, price: float | None) -> float | None:
        bank = body()
        held = {"id": "h", "symbol": "ZZZ", "shares": shares, "market_value": value,
                "cost_basis": basis, "purchase_price": price}  # fmt: skip
        bank["accounts"][0]["holdings"] = [held]
        return read(bank).accounts[0][8][0][4]

    assert cost(10, 1000, 800, None) == 80  # for the whole position
    assert cost(100, 10000, 80, None) == 80  # already per share
    assert cost(10, 1000, 800, 79) == 79
    assert cost(10, 1000, None, None) is None


def test_a_day_is_never_in_the_future() -> None:
    late = body()
    late["accounts"][0]["balance-date"] = at(-1)
    late["accounts"][0]["transactions"][0]["posted"] = at(-1)
    found = read(late).accounts[0]
    assert found[6] == found[7][0][1] == TODAY.isoformat()


def test_a_moved_address_is_explained(client: httpx2.Client, outside: World) -> None:
    outside.bank = lambda _: httpx2.Response(302, headers={"location": "https://x.example"})
    refused = client.post("/api/money/connect", json={"token": token()})
    assert refused.status_code == 400 and "moved" in refused.json()["detail"]


def test_long_numbers_are_masked() -> None:
    bank = body()
    for name, shown in (("Checking 000123456789", "Checking ••6789"), ("401k 2024", "401k 2024")):
        bank["accounts"][0]["name"] = name
        assert read(bank).accounts[0][2] == shown
