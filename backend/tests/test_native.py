# SPDX-License-Identifier: AGPL-3.0-or-later
"""The C++ engine beside the Python one: the same data has to give the same answers."""

import asyncio
import random
import re
import time
from collections.abc import Iterator
from contextlib import closing
from datetime import date, timedelta
from types import SimpleNamespace
from typing import Any

import pandas  # pyright: ignore[reportMissingTypeStubs]
import pytest
from fastapi.testclient import TestClient

from marmalade import plan, prompts, state, store, tools
from marmalade.db import connect
from marmalade.main import app
from marmalade.money import accounts, calendar, market, sample
from marmalade.money.categories import categorize, merchant_of
from marmalade.money.insights import BillChange, main_currency, set_bill
from marmalade.money.simplefin import RemoteAccount, RemoteTransaction
from marmalade.projects import Project
from marmalade.wire import Delta, Request
from tests.conftest import NATIVE, Script
from tests.test_money import Companies
from tests.test_research import call, replies, start

pytestmark = pytest.mark.skipif(not NATIVE, reason="Only with the C++ engine")
PLAIN = True  # the Python pieces stay as they are

SAID = """PAYPAL *SPOTIFY 402-935-7733|SQ *BLUE BOTTLE 0412 OAKLAND CA
CHECKCARD 1204 TRADER JOE'S #12|TST* THE NOODLE BAR 8831|AMZN Mktp US*2K4AB1CD3
ONLINE TRANSFER TO SAV ...1234|ATM WITHDRAWAL 5TH AVE|AMERICAN EXPRESS ACH PMT
ACME MUTUAL INS PREMIUM 12-1234|INTEREST CHARGE ON PURCHASES|Payroll ADP
SHELL OIL 57442191|Zelle payment to Pat|WM SUPERCENTER #1234 SPRINGFIELD
UBER   *EATS|UBER *ONE|APPLE.COM/BILL 866-712-7753|CITY OF EXAMPLE UTILITIES
VENMO *JO 01/02|DISCOVER E-PAYMENT 7788|CAFÉ ROUGE 12/24/2026|McDonald's F2211
IRS USATAXPYMT|MORTGAGE PMT 001|DELTA AIR 0062|*|a   b|COMCAST AUTOPAY
CAR LOAN AUTO PAY|7-ELEVEN 33012|GOOGLE *YouTube Premium|CVS/PHARMACY #0123
Interest Paid|DIVIDEND RECEIVED|ROBINHOOD DEBITS|WHOLEFDS MKT 10233 GIFT
DOORDASH*THAI GARDEN|HOTEL BOOKING.COM|TAX REFUND|UNIVERSITY BOOKSTORE
GOFUNDME CHARITY|overdraft fee|Rent payment May|THE HOME DEPOT #0411
TOLL ROAD 55-1234567|NETFLIX.COM|12345|X9999999999|E*TRADE ACH TRNSFR"""
SORTS = [(-20, "cash"), (20, "cash"), (20, "credit"), (-5, "loan"), (9, "loan")]
DESCRIPTIONS = [text.strip() for line in SAID.split("\n") for text in line.split("|")]


@pytest.fixture
def both(data_dir: Any, client: Any) -> Iterator[tuple[TestClient, Any]]:
    """One data folder with a year of money in it, seen through each engine."""
    pick, today = random.Random(3), accounts.today()
    odd = [
        RemoteTransaction(
            f"o{n}",
            (today - timedelta(days=pick.randrange(0, 200))).isoformat(),
            round(pick.uniform(-240, 90), 2),
            pick.choice(DESCRIPTIONS),
            pick.random() < 0.05,
        )
        for n in range(400)
    ]
    twice = RemoteTransaction("d1", today.isoformat(), -61.20, "CORNER BOOKS", False)
    odd += [twice, RemoteTransaction("d2", *list(vars(twice).values())[1:])]
    more = [
        RemoteAccount("x1", "Other Bank", "Everyday Checking", "USD", 812.4, 800.0,
                      today.isoformat(), odd),
        RemoteAccount("x2", "Other Bank", "Euro Account", "EUR", 100.0, None, today.isoformat()),
        RemoteAccount("x3", "Other Bank", "Old Card", "USD", 55.5, None, today.isoformat()),
    ]  # fmt: skip
    with closing(connect()) as conn:
        sample.load(conn)
        link = accounts.connection_row(conn)
        assert link
        accounts.save(conn, link["id"], more, today)
        accounts.mark_transfers(conn)
        listed = {a.name: a.id for a in accounts.list_accounts(conn)}
        change = accounts.AccountChange
        accounts.change_account(conn, listed["Old Card"], change(owed=True, kind="credit"))
        accounts.change_account(conn, listed["Student Loan"], change(hidden=True))
        new = accounts.NewAccount(name="Car loan", kind="loan", balance=9000)
        accounts.add_account(conn, new, main_currency(accounts.list_accounts(conn)))
        for bill in (
            BillChange(merchant="Gardener", cadence="monthly", amount=80, due=date(2026, 1, 31)),
            BillChange(merchant="Netflix", wanted=False),
            BillChange(merchant="Xfinity Internet", cadence="quarterly"),
        ):
            set_bill(conn, bill)
    with TestClient(app, base_url="http://127.0.0.1") as python:
        yield python, client


def close(a: Any, b: Any, where: str = "") -> None:
    """The same, with whole numbers and tiny rounding aside."""
    if isinstance(a, dict) and isinstance(b, dict):
        assert set(a) == set(b), where
        for key in a:
            close(a[key], b[key], f"{where}.{key}")
    elif isinstance(a, list) and isinstance(b, list):
        assert len(a) == len(b), (where, a, b)
        for at, (one, other) in enumerate(zip(a, b, strict=True)):
            close(one, other, f"{where}[{at}]")
    elif isinstance(a, float) or isinstance(b, float):
        assert a == pytest.approx(b, abs=1e-6), where
    else:
        assert a == b, where


PATHS = [
    "/api/money",
    "/api/money/payees",
    "/api/money/transactions",
    "/api/money/transactions?limit=3&offset=5",
    "/api/money/transactions?search=blue+bottle",
    "/api/money/transactions?search=100%25",
    "/api/money/transactions?category=Dining&period=30d",
    "/api/money/transactions?period=" + date.today().strftime("%Y-%m"),
    "/api/money/transactions?account=1",
    "/api/conversations",
    "/api/projects",
    "/api/portfolio",
    "/api/portfolio/performance",
]


def test_the_screens_get_the_same(both: tuple[TestClient, Any]) -> None:
    python, native = both
    for path in PATHS:
        close(python.get(path).json(), native.get(path).json(), path)


def test_settings_come_to_the_same(both: tuple[TestClient, Any]) -> None:
    python, native = both
    for change in (
        {}, {"engine_source": "external", "web_search": True}, {"context": 4096, "thinking": True},
        {"instructions": "Be kind.", "reply_length": "detailed", "temperature": 0.7},
        {"auto_sync": True, "tool_rounds": 4},
    ):  # fmt: skip
        native.patch("/api/settings", json=change)
        a, b = python.get("/api/settings").json(), native.get("/api/settings").json()
        for name in ("settings", "defaults", "searches", "keys", "engine_key", "data_dir"):
            close(a[name], b[name], name)
        assert set(a) == set(b)
    for wrong in ({"nope": 1}, {"temperature": 9}, {"reply_length": "endless"}, {"context": "x"}):
        assert native.patch("/api/settings", json=wrong).status_code == 422
        assert python.patch("/api/settings", json=wrong).status_code == 422


def probe(native: Any, name: str, *given: Any) -> Any:
    return native.post(f"/probe/{name}", json=given).json()


def test_payments_are_sorted_the_same(client: Any) -> None:
    for text in (
        DESCRIPTIONS + [t.lower() for t in DESCRIPTIONS] + [f"POS DEBIT {t}" for t in DESCRIPTIONS]
    ):
        assert probe(client, "merchant_of", text)["value"] == merchant_of(text), text
        for amount, kind in (
            (-20, "cash"),
            (20, "cash"),
            (20, "credit"),
            (-5, "loan"),
            (9, "loan"),
        ):
            found = probe(client, "categorize", text, amount, kind)["value"]
            assert found == categorize(text, amount, kind), (text, amount, kind)


ASKED: list[tuple[str, dict[str, Any]]] = [
    ("get_overview", {}),
    ("get_spending", {}),
    ("get_spending", {"months": 1}),
    ("get_spending", {"months": 24}),
    ("get_spending", {"category": "dining", "months": 3}),
    ("get_spending", {"month": "2026-11"}),
    ("get_spending", {"month": "1990-01"}),
    ("get_spending", {"category": "Nonsense"}),
    ("get_recurring", {}),
    ("get_portfolio", {}),
    ("query_data", {"sql": "SELECT name, type, balance FROM accounts ORDER BY name"}),
    ("query_data", {"sql": "SELECT * FROM transactions ORDER BY date, amount LIMIT 90"}),
    ("query_data", {"sql": "SELECT category, sum(spent) AS total, count(*) AS n, avg(spent) "
                           "FROM transactions GROUP BY 1 ORDER BY 1", "title": "By category"}),
    ("query_data", {"sql": "SELECT * FROM holdings ORDER BY account, symbol"}),
    ("query_data", {"sql": "SELECT * FROM net_worth_history"}),
    ("query_data", {"sql": "SELECT * FROM budgets; DROP TABLE accounts"}),
    ("query_data", {"sql": "DELETE FROM accounts"}),
    ("query_data", {"sql": "SELECT * FROM main.accounts"}),
    ("query_data", {"sql": "SELECT * FROM sqlite_master"}),
    ("query_data", {"sql": "SELECT 1 WHERE 0"}),
    ("show_chart", {"sql": "SELECT month, sum(spent), sum(income) FROM transactions GROUP BY 1",
                    "kind": "bar", "title": "In and out"}),
    ("show_chart", {"sql": "SELECT month, category, sum(spent) FROM transactions WHERE category IN "
                           "('Dining', 'Cash') GROUP BY 1, 2", "kind": "stacked", "title": "T"}),
    ("show_chart", {"sql": "SELECT name, type FROM accounts", "kind": "bar", "title": "x"}),
    ("show_chart", {"sql": "SELECT 1, 2", "kind": "pie", "title": "x"}),
    ("calculate", {"expression": "pmt(0.06/12, 360, 400000)"}),
    ("calculate", {"expression": "1/3"}),
]  # fmt: skip


def test_lookups_give_the_same(both: tuple[TestClient, Any]) -> None:
    _, native = both
    able = plan.Abilities(
        thinking=False, tools=True, market_data=False, code_tool=False, auto_sync=False,
        context=8192, web=True, library=True,
    )  # fmt: skip
    known, setup = tools.available(able), tools.Setup(able)
    for name, args in ASKED:
        got = probe(native, "tool", name, args, [], None)
        try:
            result = known[name].run(dict(args), setup)
        except tools.ToolError as error:
            assert "error" in got, (name, args, got)
            if "sql" not in args:
                assert got["error"] == str(error), (name, args)
            continue
        assert got["value"]["text"] == result.text, (name, args)
        close(result.view, got["value"]["view"], f"{name} {args}")
        assert got["value"]["label"] == known[name].label(args)


PRICED: list[tuple[str, dict[str, Any]]] = [
    ("get_overview", {}),
    ("get_portfolio", {}),
    ("get_quote", {"symbols": "BNK, MAKE, GONE"}),
    ("get_quote", {"symbols": "GONE"}),
    ("get_details", {"symbols": ["BNK", "P1", "P2", "P3"]}),
    ("get_details", {"symbols": "MAKE FUND"}),
    ("get_price_history", {"symbols": "VTI", "period": "3m"}),
    ("get_price_history", {"symbols": "VTI, SPY"}),
    ("get_price_history", {"symbols": "VTI", "period": "2w"}),
    ("get_return_history", {}),
    ("get_return_history", {"since": date.today().isoformat()}),
    ("get_dividends", {"symbols": "BNK"}),
    ("get_financials", {"symbol": "BNK"}),
    ("value_company", {"symbol": "BNK", "discount_rate": "9, 8.5, 8", "long_growth": 2,
                       "return_on_equity": "11, 14, 16", "peers": "P1 P2 P3 P4 GONE"}),
    ("value_company", {"symbol": "MAKE", "discount_rate": 8, "long_growth": 3, "growth": "1,4,9"}),
    ("value_company", {"symbol": "LOSS", "discount_rate": 8, "long_growth": 3, "growth": 3}),
    ("get_economic_events", {}),
    ("run_python", {"code": "print(sum(range(10)))"}),
    ("run_python", {"code": "open('x')"}),
]  # fmt: skip


def test_prices_and_companies_give_the_same(
    both: tuple[TestClient, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    python, native = both
    native.patch("/api/settings", json={"market_data": True})
    days = [(date.today() - timedelta(days=n)).isoformat() for n in range(400, -1, -1)]
    pick = random.Random(5)

    def download(symbols: list[str], start: date) -> dict[str, list[tuple[str, float]]]:
        pick.seed(5)
        return {s: [(day, round(100 + pick.uniform(-9, 9) + n / 8, 2)) for n, day in
                    enumerate(days) if day >= start.isoformat()] for s in symbols}  # fmt: skip

    ends = [pandas.Timestamp("2025-12-31"), pandas.Timestamp("2024-12-31")]
    rows = {"Total Revenue": [2.4e9, 2.1e9], "Net Income": [5e8, 4e8], "Diluted EPS": [9.0, 8.0]}
    table = pandas.DataFrame.from_dict(rows, orient="index", columns=ends)
    paid = pandas.Series(
        [0.5, 0.625], index=[pandas.Timestamp(days[9]), pandas.Timestamp(days[-9])]
    )

    class Library:
        def Ticker(self, symbol: str) -> Any:  # noqa: N802
            info = Companies.infos.get(symbol, {})
            if symbol in ("VTI", "AAPL", "MSFT", "VXUS", "BND"):
                info = {"quoteType": "ETF", "regularMarketPrice": 251.25, "longName": symbol,
                        "regularMarketPreviousClose": 250.0, "sector": "Technology"}  # fmt: skip
            return SimpleNamespace(info=info, income_stmt=table, balance_sheet=table,
                                   cashflow=table, dividends=paid)  # fmt: skip

    listed = [{"title": "CPI", "country": "CAD", "date": "2026-06-22T08:30:00-04:00",
               "impact": "High", "forecast": "0.3%", "previous": None}]  # fmt: skip
    monkeypatch.setattr(market, "_library", Library)
    monkeypatch.setattr(market, "_download", download)
    monkeypatch.setattr(calendar, "_fetch", lambda: listed)
    with closing(connect()) as conn, conn:  # some weeks on record
        conn.execute(
            "INSERT OR REPLACE INTO held SELECT ?, account_id, symbol, kind, value * 0.9 FROM held "
            "WHERE date = (SELECT max(date) FROM held)", (days[-60],),
        )  # fmt: skip
    able = plan.Abilities(thinking=False, tools=True, market_data=True, code_tool=True,
                          auto_sync=False, context=8192)  # fmt: skip
    known, setup = tools.available(able), tools.Setup(able)

    def timeless(text: str) -> str:
        return re.sub(r"\d\d:\d\d", "", text)

    for name, args in PRICED:
        got = probe(native, "tool", name, args, [], None, 8000, True)
        try:
            result = known[name].run(dict(args), setup)
        except tools.ToolError as error:
            assert got.get("error") == str(error), (name, args, got)
            continue
        assert "value" in got, (name, args, got)
        assert timeless(got["value"]["text"]) == timeless(result.text), (name, args)
        close(result.view, got["value"]["view"], f"{name} {args}")
        assert got["value"]["label"] == known[name].label(args)
    paths = [f"/api/portfolio/performance?period={p}" for p in ("1d", "1w", "1m", "1y", "all")]
    paths += [
        "/api/portfolio/prices?symbol=VTI&period=6m",
        "/api/portfolio/prices?symbol=VTI&period=9y",
    ]
    for path in ["/api/money", *paths]:
        close(python.get(path).json(), native.get(path).json(), path)
    a, b = python.get("/api/portfolio").json(), native.get("/api/portfolio").json()
    assert a["portfolio"]["prices"] == "live"
    close(a, b, "portfolio")
    path = "/api/portfolio/details?symbol=BNK"
    a, b = python.get(path).json(), native.get(path).json()
    close({**a, "fetched_at": ""}, {**b, "fetched_at": ""}, "details")


def test_the_model_is_told_the_same(both: tuple[TestClient, Any]) -> None:
    python, native = both
    python.patch("/api/settings", json={"engine_source": "external", "code_tool": True})
    space = {"name": "House", "instructions": " Think of the roof. ", "id": "s", "created_at": ""}
    for web in (False, True):
        about = {"web_search": web, "market_data": web, "instructions": "Be kind."}
        python.patch("/api/settings", json=about)
        now = asyncio.run(state.now())
        for finance in (False, True):
            kept = ["a.pdf"] * 61 if web else ["b.csv"]
            tools_there = probe(native, "schemas", finance, True)["value"]
            known = tools.available(now.abilities, finance, True).values()
            close([t.schema() for t in known], tools_there, "schemas")
            place = "money" if web else "portfolio"
            for number, role in enumerate(("assistant", "writer", "researcher")):
                with closing(connect()) as conn:
                    text = prompts.system_prompt(
                        conn, "finance" if finance else "chat", place, now.settings,
                        now.abilities, accounts.today(), Project(**space), kept, role,
                    )  # fmt: skip
                told = probe(native, "prompt", finance, place, space, kept, number)["value"]
                assert told == text


def test_stopping_keeps_what_was_written(client: Any, script: Script) -> None:
    script([[Delta(content="One. "), Delta(content="Two.")]])
    chat = client.post("/api/conversations", json={}).json()["id"]
    url = f"/api/conversations/{chat}/messages"
    with client.stream("POST", url, json={"content": "Go"}) as reply:
        for line in reply.iter_lines():
            if "One." in line:
                break
    said: list[store.Message] = []
    for _ in range(50):
        with closing(connect()) as conn:
            said = store.get_messages(conn, chat)
        if len(said) == 2:
            break
        time.sleep(0.05)
    assert said[1].content.startswith("One.")


def test_python_reads_what_it_writes(client: Any) -> None:
    client.post("/api/money/sample")
    client.post("/api/money/accounts", json={"name": "Jar", "kind": "cash", "balance": 20})
    client.put("/api/money/budgets", json={"category": "Travel", "monthly": 90})
    client.put("/api/money/bills", json={"merchant": "Maid", "cadence": "weekly", "amount": 40})
    with TestClient(app, base_url="http://127.0.0.1") as python:
        for path in PATHS:
            close(python.get(path).json(), client.get(path).json(), path)


def test_stopping_research_keeps_what_was_found(
    client: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    def answer(request: Request) -> list[Delta]:
        asked = str(request.messages[1]["content"])
        if "Your question:" not in asked:
            return call("research", questions=["One?", "Two?"])
        if "Two?" in asked.partition("Your question:")[2]:
            time.sleep(1)
        return [Delta(content="Found it.")]

    replies(monkeypatch, answer)
    chat = start(client)
    url = f"/api/conversations/{chat}/messages"
    with client.stream("POST", url, json={"content": "Go"}) as reply:
        for line in reply.iter_lines():
            if '"result"' in line and "Found it." in line:
                break
    said: list[store.Message] = []
    for _ in range(100):
        with closing(connect()) as conn:
            said = store.get_messages(conn, chat)
        if len(said) == 2:
            break
        time.sleep(0.05)
    step = said[1].steps[0]
    assert [p["result"] for p in step["parts"]] == ["Found it.", ""]
    assert "Found it." in step["result"] and not step["ok"]


def test_a_file_over_the_limit(client: Any) -> None:
    space = client.post("/api/projects", json={"name": "Big"}).json()["id"]
    url, name = f"/api/projects/{space}/files", {"X-File-Name": "big.txt"}
    reply = client.post(url, content=b"a" * (100 * 1024 * 1024 + 1), headers=name)
    assert reply.status_code == 413 and "100 MB" in reply.json()["detail"]
    assert client.get(url).json() == []


def test_each_budget_that_goes_over_is_told_about_once(client: Any) -> None:
    client.post("/api/money/sample")

    def told() -> list[str]:
        return [title for title, _ in probe(client, "alerts")["value"]]

    def limit(category: str, monthly: float) -> None:
        client.put("/api/money/budgets", json={"category": category, "monthly": monthly})

    spent = {b["category"]: b["spent"] for b in client.get("/api/money").json()["budgets"]}
    for category in spent:
        limit(category, 1e6)
    category = max(spent, key=lambda name: spent[name])
    assert spent[category] > 2 and told() == []
    limit(category, spent[category] - 1)
    [[title, text]] = probe(client, "alerts")["value"]
    assert title == f"{category} is over budget" and text.startswith("$1.00 over your $")
    assert told() == []
    limit(category, 1e6)
    assert told() == []
    client.patch("/api/settings", json={"hide_amounts": True})
    limit(category, spent[category] - 2)
    [[_, text]] = probe(client, "alerts")["value"]
    assert "$" not in text and told() == []
