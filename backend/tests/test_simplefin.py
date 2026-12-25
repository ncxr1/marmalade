# SPDX-License-Identifier: AGPL-3.0-or-later
import base64
import json
from collections.abc import Callable
from contextlib import closing
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any

import httpx2
import pytest
from fastapi.testclient import TestClient

from marmalade.db import connect
from marmalade.money import accounts, simplefin
from marmalade.money.simplefin import SimpleFinError, claim_url, cost_per_share, mask, read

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


@pytest.fixture
def server(monkeypatch: pytest.MonkeyPatch) -> list[httpx2.Request]:
    """A stand-in SimpleFIN server. Change `answers` to change what it says."""
    seen: list[httpx2.Request] = []

    def handle(request: httpx2.Request) -> httpx2.Response:
        seen.append(request)
        if request.method == "POST":
            return httpx2.Response(200, text=ACCESS)
        return httpx2.Response(200, json=answers[min(len(seen), len(answers)) - 1])

    monkeypatch.setattr(simplefin, "_transport", httpx2.MockTransport(handle))
    answers.clear()
    answers.append(body())
    return seen


answers: list[dict[str, Any]] = []


def respond(monkeypatch: pytest.MonkeyPatch, reply: Callable[[], httpx2.Response]) -> None:
    monkeypatch.setattr(simplefin, "_transport", httpx2.MockTransport(lambda _: reply()))


def test_only_simplefin_addresses_are_used() -> None:
    assert claim_url(f" {token()[:20]}\n{token()[20:]} ") == CLAIM
    assert claim_url(token().rstrip("=")) == CLAIM
    for bad in (
        "http://bridge.simplefin.org/simplefin/claim/abc",
        "https://simplefin.org.evil.example/claim/abc",
        "https://evilsimplefin.org/claim/abc",
        "https://bridge.simplefin.org@evil.example/claim/abc",
    ):
        with pytest.raises(SimpleFinError):
            claim_url(token(bad))
    with pytest.raises(SimpleFinError):
        claim_url("hello")


def test_connecting_brings_everything_in_and_never_shows_the_secret(
    client: TestClient, server: list[httpx2.Request], data_dir: Path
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
    server: list[httpx2.Request], monkeypatch: pytest.MonkeyPatch
) -> None:
    accounts.connect_bank(token())
    accounts.sync(first=True)
    with closing(connect()) as conn:
        first = conn.execute("SELECT id FROM transactions WHERE source_id = 't1'").fetchone()["id"]
        accounts.set_category(conn, first, "Gifts and donations", every=False)

    later = body()
    items = later["accounts"][0]["transactions"]
    items[1] = {"id": "t2-posted", "posted": at(0), "amount": "-9.99", "description": "SPOTIFY"}
    answers[:] = [later]
    monkeypatch.setattr(simplefin, "SHORTEST_GAP", timedelta(0))
    accounts.sync()
    with closing(connect()) as conn:
        rows = conn.execute(
            "SELECT source_id, category, pending FROM transactions ORDER BY source_id"
        ).fetchall()
    assert [tuple(r) for r in rows] == [
        ("t1", "Gifts and donations", 0),  # what the user chose stays
        ("t2-posted", "Subscriptions", 0),  # and the pending copy is gone
    ]
    span = dict(server[-1].url.params)
    assert int(span["end-date"]) - int(span["start-date"]) <= 9 * 86400  # only the last days


def test_syncing_too_often_is_refused(server: list[httpx2.Request]) -> None:
    accounts.connect_bank(token())
    accounts.sync(first=True)
    with pytest.raises(SimpleFinError, match="Just synced"):
        accounts.sync()
    many = [(accounts.now() - timedelta(hours=1)).isoformat()] * simplefin.DAILY_REQUESTS
    with closing(connect()) as conn, conn:
        conn.execute("UPDATE connections SET requests = ?", (json.dumps(many),))
    count = len(server)
    with pytest.raises(SimpleFinError, match="tomorrow"):
        accounts.sync()
    assert len(server) == count


@pytest.mark.parametrize(
    ("status", "words"), [(402, "payment"), (403, "no longer accepts"), (500, "error 500")]
)
def test_a_failed_sync_keeps_what_was_there(
    client: TestClient,
    server: list[httpx2.Request],
    monkeypatch: pytest.MonkeyPatch,
    status: int,
    words: str,
) -> None:
    accounts.connect_bank(token())
    accounts.sync(first=True)
    monkeypatch.setattr(simplefin, "SHORTEST_GAP", timedelta(0))
    respond(monkeypatch, lambda: httpx2.Response(status, text="user:s3cret"))
    response = client.post("/api/money/sync")
    assert response.status_code == 409
    assert words in response.json()["detail"] and "s3cret" not in response.text
    after = client.get("/api/money").json()
    assert after["totals"]["cash"] == 1500.25
    assert words in after["connection"]["last_error"]
    with closing(connect()) as conn:
        assert accounts.due(conn) is False  # it doesn't try again right away


def test_a_used_token_warns_the_user(monkeypatch: pytest.MonkeyPatch, client: TestClient) -> None:
    respond(monkeypatch, lambda: httpx2.Response(403))
    client.post("/api/money/sample")
    response = client.post("/api/money/connect", json={"token": token()})
    assert response.status_code == 400
    assert "someone else may have" in response.json()["detail"].replace("\n", " ")
    assert client.get("/api/money").json()["connection"]["kind"] == "sample"  # nothing changed


def test_disconnecting_deletes_everything(client: TestClient, server: Any) -> None:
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
        },
        TODAY,
    )
    assert [(a.source_id, a.institution) for a in answer.accounts] == [("x", "Old Bank")]
    assert "pw" not in answer.notices[0]


def test_first_sync_walks_back_in_windows(server: list[httpx2.Request]) -> None:
    old = body()
    old["accounts"][0]["transactions"] = [
        {"id": "t0", "posted": at(100), "amount": "-5", "description": "KROGER"}
    ]
    empty = body()
    empty["accounts"][0]["transactions"] = []
    answers[:] = [body(), empty, old, empty, empty]
    answer, requests = simplefin.fetch(ACCESS, None, TODAY)
    assert requests == 5  # it stops after two empty windows
    assert {t.source_id for t in answer.accounts[0].transactions} == {"t0", "t1", "t2"}
    assert answer.accounts[0].balance == 1500.25  # from the newest window


def test_cost_basis_is_read_either_way() -> None:
    assert cost_per_share(10, 1000, 800, None) == 80  # for the whole position
    assert cost_per_share(100, 10000, 80, None) == 80  # already per share
    assert cost_per_share(10, 1000, 800, 79) == 79
    assert cost_per_share(10, 1000, None, None) is None


def test_a_day_is_never_in_the_future() -> None:
    late = body()
    late["accounts"][0]["balance-date"] = at(-1)
    late["accounts"][0]["transactions"][0]["posted"] = at(-1)
    found = read(late, TODAY).accounts[0]
    assert found.balance_date == found.transactions[0].date == TODAY.isoformat()


def test_a_moved_address_is_explained(monkeypatch: pytest.MonkeyPatch) -> None:
    respond(monkeypatch, lambda: httpx2.Response(302, headers={"location": "https://x.example"}))
    with pytest.raises(SimpleFinError, match="moved"):
        simplefin.claim(token())


def test_long_numbers_are_masked() -> None:
    assert mask("Checking 000123456789") == "Checking ••6789"
    assert mask("401k 2024") == "401k 2024"
