# SPDX-License-Identifier: AGPL-3.0-or-later
import sqlite3
from collections.abc import Iterator
from contextlib import closing
from datetime import UTC, date, datetime, timedelta
from itertools import pairwise
from statistics import stdev
from typing import Any

import httpx2
import pandas
import pytest
from fastapi.testclient import TestClient

from marmalade import settings, tools
from marmalade.db import connect
from marmalade.money import (
    accounts,
    backup,
    calendar,
    hours,
    insights,
    market,
    portfolio,
    worth,
)
from marmalade.money.categories import categorize, merchant_of
from marmalade.money.simplefin import RemoteAccount, RemoteHolding, RemoteTransaction
from marmalade.plan import Abilities
from tests.conftest import Offline

DAY = date(2026, 6, 20)


def tools_setup() -> tools.Setup:
    return tools.Setup(
        Abilities(
            thinking=False,
            tools=True,
            market_data=False,
            code_tool=False,
            auto_sync=False,
            context=16384,
        )
    )


@pytest.fixture
def conn() -> Iterator[sqlite3.Connection]:
    with closing(connect()) as opened:
        yield opened


def account(
    source: str, name: str, balance: float, items: list[tuple[str, float, str]] | None = None,
    holdings: list[RemoteHolding] | None = None, currency: str = "USD",
) -> RemoteAccount:  # fmt: skip
    moves = [
        RemoteTransaction(f"{source}{i}", day, amount, text, False)
        for i, (day, amount, text) in enumerate(items or [])
    ]
    return RemoteAccount(
        source, "Bank", name, currency, balance, None, DAY.isoformat(), moves, holdings or []
    )


def fill(conn: sqlite3.Connection, *found: RemoteAccount) -> None:
    accounts.save(conn, accounts.add_connection(conn, "simplefin"), list(found), DAY)
    accounts.mark_transfers(conn)


@pytest.mark.parametrize(
    ("description", "merchant", "category"),
    [
        ("SQ *BLUE BOTTLE COFFEE 0412 OAKLAND CA", "Blue Bottle Coffee", "Dining"),
        ("POS PURCHASE TRADER JOE'S #512 SAN JOSE", "Trader Joe's", "Groceries"),
        ("AMAZON.COM*2K4LT91 SEATTLE", "Amazon", "Shopping"),
        ("NETFLIX.COM", "Netflix", "Subscriptions"),
        ("UBER *TRIP", "Uber Trip", "Transport"),
        ("UBER EATS", "Uber Eats", "Dining"),
        ("CHASE CREDIT CRD AUTOPAY", "Chase Credit Crd Autopay", "Transfers"),
        ("ONLINE TRANSFER TO SAVINGS", "Online Transfer To Savings", "Transfers"),
        ("OVERDRAFT FEE", "Overdraft Fee", "Fees and interest"),
        ("CHECK 1021", "Check", "Other"),
    ],
)
def test_descriptions_become_merchants_and_categories(
    description: str, merchant: str, category: str
) -> None:
    assert merchant_of(description) == merchant
    assert categorize(description, -10, "cash") == category


def test_income_and_refunds() -> None:
    assert categorize("ACME PAYROLL", 2000, "cash") == "Income"
    assert categorize("AMAZON REFUND", 20, "credit") == "Shopping"


def test_totals_leave_out_hidden_and_foreign_accounts(conn: sqlite3.Connection) -> None:
    fill(
        conn,
        account("a", "Checking", 1000),
        account("b", "Savings", 5000),
        account("c", "Visa Card", -300),
        account("d", "Euro Checking", 999, currency="EUR"),
        account("e", "Old Checking", 77),
    )
    ids = {a.name: a.id for a in accounts.list_accounts(conn)}
    accounts.change_account(conn, ids["Old Checking"], accounts.AccountChange(hidden=True))
    t = insights.totals(conn)
    assert (t.net_worth, t.cash, t.owed) == (5700, 6000, 300)
    assert t.other_currencies == ["EUR"]


def test_an_account_marked_as_owed_counts_against_net_worth(conn: sqlite3.Connection) -> None:
    fill(conn, account("a", "Checking", 1000), account("c", "Visa Card", 300))
    card = next(a for a in accounts.list_accounts(conn) if a.kind == "credit")
    accounts.change_account(conn, card.id, accounts.AccountChange(owed=True))
    assert insights.totals(conn).net_worth == 700
    row = accounts.connection_row(conn)
    assert row is not None
    accounts.save(conn, row["id"], [account("c", "Visa Card", 350)], DAY)  # and stays so
    assert insights.totals(conn).net_worth == 650


def test_moving_money_is_not_spending(conn: sqlite3.Connection) -> None:
    fill(
        conn,
        account(
            "a", "Checking", 1000,
            [("2026-06-01", 3000.0, "ACME PAYROLL"), ("2026-06-02", -500.0, "WITHDRAWAL 8821"),
             ("2026-06-05", -120.0, "EPAY 99"), ("2026-06-06", -60.0, "KROGER")],
        ),
        account("b", "Savings", 500, [("2026-06-03", 500.0, "ONLINE TRANSFER FROM CHK")]),
        account("c", "Visa Card", -80,
                [("2026-06-04", -200.0, "BEST BUY"), ("2026-06-06", 120.0, "THANK YOU PAYMENT"),
                 ("2026-06-07", 50.0, "BEST BUY RETURN")]),
    )  # fmt: skip
    june = insights.months(conn, 1, DAY)[-1]
    assert (june.income, june.spending) == (3000, 210)  # 60 of food, 200 - 50 of shopping
    assert {c.category: c.amount for c in june.categories} == {"Shopping": 150, "Groceries": 60}


def test_cash_history_works_back_from_the_balance(conn: sqlite3.Connection) -> None:
    fill(conn, account("a", "Checking", 100, [("2026-06-10", -30.0, "X"), ("2026-06-15", 50, "Y")]))
    points = {p.date: p.value for p in insights.cash_history(conn, DAY)}
    assert points["2026-06-20"] == 100 and points["2026-06-14"] == 50
    assert points["2026-06-10"] == 50 and min(points) == "2026-06-10"


def test_recurring_bills_are_found(conn: sqlite3.Connection) -> None:
    items = [(f"2026-0{m}-05", -15.49 if m < 6 else -17.99, "NETFLIX.COM") for m in range(1, 7)]
    items += [(f"2026-0{m}-0{m}", -20.0 * m, "KROGER") for m in range(1, 7)]
    items += [(f"2026-0{m}-11", -9.0, "OLD DOJO") for m in range(1, 4)]  # stopped in March
    fill(conn, account("a", "Checking", 100, items))
    found = insights.recurring(conn, DAY)
    assert [(r.merchant, r.cadence, r.amount, r.was) for r in found] == [
        ("Netflix", "monthly", 17.99, 15.49)
    ]
    assert found[0].next == "2026-07-05"
    assert "Netflix went up" in insights.notices(conn, DAY)[0].text


def test_budgets_and_pace(conn: sqlite3.Connection) -> None:
    fill(conn, account("a", "Checking", 100, [
        ("2026-05-01", -10.0, "KROGER"), ("2026-05-10", -40.0, "KROGER"),
        ("2026-05-28", -70.0, "KROGER"), ("2026-06-10", -90.0, "KROGER")]))  # fmt: skip
    insights.set_budget(conn, "Groceries", 80)
    assert insights.budgets(conn, DAY)[0].left == -10
    pace = insights.pace(conn, DAY)
    assert (pace.this_month, pace.last_month_same_day, pace.last_month) == (90, 50, 120)
    insights.set_budget(conn, "Groceries", None)
    assert insights.budgets(conn, DAY) == []


def test_a_rule_covers_old_and_new_transactions(conn: sqlite3.Connection) -> None:
    fill(
        conn,
        account(
            "a", "Checking", 1, [("2026-06-01", -5.0, "ZORP 101"), ("2026-06-02", -6.0, "ZORP 102")]
        ),
    )
    first = insights.transactions(conn, "zorp").items[0]
    assert first.category == "Other"
    assert accounts.set_category(conn, first.id, "Dining", every=True) == 2
    row = accounts.connection_row(conn)
    assert row is not None
    accounts.save(
        conn, row["id"], [account("n", "Savings", 1, [("2026-06-03", -7.0, "ZORP 109")])], DAY
    )
    assert {t.category for t in insights.transactions(conn, "zorp").items} == {"Dining"}
    assert insights.transactions(conn, "", "Dining", period="2026-06").total == -18


def test_utilities_and_subscriptions_are_bills_before_they_repeat(
    conn: sqlite3.Connection,
) -> None:
    items = [("2026-06-01", -12.0, "NETFLIX.COM"), ("2026-06-05", -40.0, "KROGER")]
    items += [
        ("2026-04-03", -80.0, "CITY ELECTRIC"),
        ("2026-05-04", -210.0, "CITY ELECTRIC"),
        ("2026-06-02", -60.0, "CITY ELECTRIC"),
    ]
    items += [("2026-06-01", -3.0, "SPOTIFY"), ("2026-06-03", -10.0, "SPOTIFY")]
    items += [("2026-06-18", -5.0, "SPOTIFY")]
    fill(conn, account("a", "Checking", 100, items))
    found = {r.merchant: r for r in insights.recurring(conn, DAY)}
    assert {m: (r.cadence, r.amount, r.monthly) for m, r in found.items()} == {
        "City Electric": ("monthly", 60, 60),
        "Netflix": ("once", 12, 0),
        "Spotify": ("varies", 5, 5),
    }
    assert found["City Electric"].next == "2026-07-02" and found["Netflix"].next is None


def test_every_utility_and_subscription_is_listed_however_it_is_paid(
    conn: sqlite3.Connection,
) -> None:
    items = [(f"2026-0{m}-03", -70.0, "VERIZON WIRELESS AUTOPAY") for m in range(4, 7)]
    items += [(f"2026-0{m}-04", -50.0, "SPRINGFIELD WATER AUTO PAY") for m in range(4, 7)]
    items += [(f"2026-0{m}-05", -11.0, "SPOTIFY AUTOPAY") for m in range(1, 4)]  # quiet since
    # Filed by hand, one payment only, with newer ones from the same name left as they were.
    items += [("2026-05-07", -30.0, "ZORP 101"), ("2026-06-07", -99.0, "ZORP 102")]
    fill(conn, account("a", "Checking", 100, items))
    older = min(insights.transactions(conn, "zorp").items, key=lambda t: t.date)
    accounts.set_category(conn, older.id, "Subscriptions", every=False)
    found = {r.merchant: r for r in insights.recurring(conn, DAY)}
    assert {m: (r.amount, r.monthly, r.quiet) for m, r in found.items()} == {
        "Verizon Wireless Autopay": (70, 70, False),
        "Springfield Water Auto Pay": (50, 50, False),
        "Spotify Autopay": (11, 0, True),
        "Zorp": (30, 0, False),
    }
    assert found["Spotify Autopay"].next is None
    insights.set_bill(conn, insights.BillChange(merchant="Spotify Autopay"))  # it is still paid
    kept = {r.merchant: r for r in insights.recurring(conn, DAY)}["Spotify Autopay"]
    assert (kept.monthly, kept.quiet) == (11, False)


@pytest.mark.parametrize(
    ("description", "amount", "kind", "category"),
    [
        ("UBER *EATS", -20, "credit", "Dining"),
        ("UBER   *EATS PENDING", -20, "credit", "Dining"),
        ("UBER* EATS HELP.UBER.COM", -20, "credit", "Dining"),
        ("UBER *TRIP", -20, "credit", "Transport"),
        ("UBER *ONE", -10, "credit", "Subscriptions"),
        ("XFINITY AUTOPAY", -80, "cash", "Utilities"),
        ("GEICO AUTO PAY", -80, "cash", "Insurance"),
        ("CHASE CREDIT CRD AUTOPAY", -80, "cash", "Transfers"),
        ("TARGET CARD AUTOPAY", -80, "cash", "Transfers"),
        ("SYNCHRONY BANK AUTOPAY", -80, "cash", "Transfers"),
        ("AUTOPAY RECEIVED", 80, "credit", "Transfers"),
    ],
)
def test_how_payments_are_sorted(description: str, amount: int, kind: str, category: str) -> None:
    assert categorize(description, amount, kind) == category


def test_dividends_are_added_up_by_year(monkeypatch: pytest.MonkeyPatch) -> None:
    paid = [("2024-03-01", 0.5), ("2025-03-01", 0.25), ("2025-09-01", 0.35), ("2026-03-01", 0.4)]
    monkeypatch.setattr(tools, "today", lambda: DAY)
    monkeypatch.setattr(market, "dividends", lambda s: paid if s == "ZZZ" else [])
    setup = tools_setup()
    found = tools.MARKET[[t.name for t in tools.MARKET].index("get_dividends")].run(
        {"symbols": "ZZZ, QQQQ", "years": 2}, setup
    )
    assert "2024: 0.5000 (1 payment); 2025: 0.6000 (2 payments); 2026: 0.4000" in found.text
    assert "QQQQ: no dividends on record" in found.text and found.view
    assert found.view["rows"] == [["ZZZ", 0.5, 0.6, 0.4]]


def test_a_wallet_prefix_is_not_the_name_of_the_shop(conn: sqlite3.Connection) -> None:
    assert merchant_of("AplPay 86 STILLWELL BROOKLYN NY") == "86 Stillwell Brooklyn Ny"
    assert merchant_of("APPLE PAY SQ *BLUE BOTTLE 0412 OAKLAND CA") == "Blue Bottle"
    fill(conn, account("a", "Checking", 100, [("2026-06-01", -9.0, "AplPay 86 STILLWELL NY")]))
    with conn:  # as an earlier version left it
        conn.execute("UPDATE transactions SET merchant = 'AplPay'")
    accounts.sort_again(conn)
    assert insights.transactions(conn).items[0].merchant == "86 Stillwell Ny"


def test_saved_payments_are_sorted_again_but_not_the_ones_filed_by_hand(
    conn: sqlite3.Connection,
) -> None:
    items = [("2026-06-01", -20.0, "UBER *EATS"), ("2026-06-02", -80.0, "XFINITY AUTOPAY")]
    items += [("2026-06-03", -5.0, "UBER *EATS MARKET")]
    fill(conn, account("a", "Checking", 100, items))
    hand = insights.transactions(conn, "market").items[0]
    accounts.set_category(conn, hand.id, "Groceries", every=False)
    with conn:  # as an earlier version left them
        conn.execute("UPDATE transactions SET category = 'Transport' WHERE category_chosen = 0")
    assert accounts.sort_again(conn) == 2
    assert {t.description: t.category for t in insights.transactions(conn).items} == {
        "UBER *EATS": "Dining",
        "XFINITY AUTOPAY": "Utilities",
        "UBER *EATS MARKET": "Groceries",
    }
    assert accounts.sort_again(conn) == 0


def test_an_amount_the_user_sets_is_what_a_month_costs(conn: sqlite3.Connection) -> None:
    items = [("2026-05-01", -150.0, "ZORP LOAN"), ("2026-05-13", -50.0, "ZORP LOAN")]
    items += [("2026-06-10", -77.0, "ZORP LOAN"), ("2026-06-11", -35.0, "CRICKET WIRELESS")]
    fill(conn, account("a", "Checking", 100, items))
    insights.set_bill(conn, insights.BillChange(merchant="Zorp Loan", amount=120))
    found = {r.merchant: (r.cadence, r.amount, r.monthly) for r in insights.recurring(conn, DAY)}
    assert found == {"Zorp Loan": ("varies", 120, 120), "Cricket Wireless": ("once", 35, 0)}
    insights.set_bill(conn, insights.BillChange(merchant="Cricket Wireless", amount=35))
    assert {r.monthly for r in insights.recurring(conn, DAY)} == {120, 35}


def test_one_month_can_be_asked_for_with_everything_in_it(
    conn: sqlite3.Connection, monkeypatch: pytest.MonkeyPatch
) -> None:
    shops = ["CITY ELECTRIC", "NETFLIX.COM", "CHIPOTLE", "SHELL", "TARGET", "CVS PHARMACY"]
    items = [("2026-05-03", -100.0 - n, shop) for n, shop in enumerate(shops)]
    items += [("2026-05-04", -7.0, "KROGER"), ("2026-06-02", -3.0, "KROGER")]
    fill(conn, account("a", "Checking", 100, items))
    monkeypatch.setattr(insights, "today", lambda: DAY)
    monkeypatch.setattr(tools, "today", lambda: DAY)
    spending = tools.available(tools_setup().abilities)["get_spending"]
    one = spending.run({"month": "2026-05"}, tools_setup())
    may = one.text
    assert one.view and one.view["title"] == "Spending in May 2026"
    # The seventh biggest category is still there, and nothing from another month.
    assert "Groceries $7.00" in may and "Jun" not in may and "added together" not in may
    both = spending.run({"months": 2}, tools_setup()).text
    assert "Groceries $7.00" in both and "Groceries $3.00" in both
    assert "2 months added together, May 2026 to Jun 2026 (not any one month)" in both
    with pytest.raises(tools.ToolError, match="YYYY-MM"):
        spending.run({"month": "November"}, tools_setup())


def test_bills_can_be_added_changed_and_taken_off(client: TestClient) -> None:
    client.post("/api/money/sample")

    def bills() -> dict[str, Any]:
        return {r["merchant"]: r for r in client.get("/api/money").json()["recurring"]}

    def save(**change: Any) -> int:
        return client.put("/api/money/bills", json=change).status_code

    def payees() -> set[str]:
        return {p["merchant"] for p in client.get("/api/money/payees").json()}

    assert "Trader Joe's" not in bills() and "Trader Joe's" in payees()
    assert save(merchant="trader joe's") == 200  # the name as the bank writes it is used
    assert "Trader Joe's" in bills() and "Trader Joe's" not in payees()

    assert save(merchant="Netflix", wanted=False) == 200
    assert "Netflix" not in bills() and "Netflix" in payees()
    assert save(merchant="Netflix") == 200 and "Netflix" in bills()

    assert save(merchant="Cherry") == 422  # nothing says what it costs
    due = (accounts.today() + timedelta(days=10)).isoformat()
    assert save(merchant="Cherry", amount=85, cadence="monthly", due=due) == 200
    cherry = bills()["Cherry"]
    assert (cherry["monthly"], cherry["next"], cherry["last"]) == (85, due, None)
    assert save(merchant="cherry", wanted=False) == 200 and "Cherry" not in bills()


def test_a_due_date_comes_round_again(conn: sqlite3.Connection) -> None:
    typed = insights.BillChange(
        merchant="Cherry", amount=85, cadence="monthly", due=date(2026, 1, 31)
    )
    insights.set_bill(conn, typed)
    assert insights.recurring(conn, DAY)[0].next == "2026-06-30"
    assert insights.recurring(conn, date(2026, 7, 1))[0].next == "2026-07-31"


def test_an_account_added_by_hand(client: TestClient) -> None:
    def held() -> list[tuple[str, float]]:
        return [(a["name"], a["balance"]) for a in client.get("/api/money").json()["accounts"]]

    def change(number: int, **body: Any) -> int:
        return client.patch(f"/api/money/accounts/{number}", json=body).status_code

    new = {"name": "Cherry", "kind": "loan", "balance": 1200}
    made = client.post("/api/money/accounts", json=new).json()["id"]
    assert held() == [("Cherry", -1200)]
    assert client.get("/api/money").json()["totals"]["owed"] == 1200
    assert change(made, balance=900) == 200 and change(made, name="Cherry loan") == 200
    assert held() == [("Cherry loan", -900)]
    assert change(made, kind="savings") == 200 and held() == [("Cherry loan", 900)]
    assert change(made, kind="loan") == 200

    # Typing a stock in and out again leaves it alone.
    stock = {"symbol": "VTI", "shares": 1, "price": 100}
    holding = client.post("/api/portfolio/holdings", json=stock).json()["id"]
    assert ("Cherry loan", -900) in held() and ("My investments", 100) in held()
    client.delete(f"/api/portfolio/holdings/{holding}")
    assert held() == [("Cherry loan", -900)]

    assert client.delete(f"/api/money/accounts/{made}").status_code == 204
    assert held() == []


def test_a_banks_account_keeps_its_balance(client: TestClient) -> None:
    client.post("/api/money/sample")
    number = client.get("/api/money").json()["accounts"][0]["id"]
    assert client.patch(f"/api/money/accounts/{number}", json={"balance": 1}).status_code == 422
    assert client.delete(f"/api/money/accounts/{number}").status_code == 404


def test_the_last_so_many_days(conn: sqlite3.Connection) -> None:
    items = [("2026-06-20", -1.0, "A"), ("2026-05-22", -2.0, "B")]
    items += [("2026-05-21", -4.0, "C"), ("2026-03-01", -8.0, "D")]
    fill(conn, account("a", "Checking", 1, items))

    def total(period: str) -> float:
        return insights.transactions(conn, period=period, day=DAY).total

    assert (total("30d"), total("60d"), total("180d"), total("")) == (-3, -7, -15, -15)


def test_month_ends_are_handled() -> None:
    assert insights.month_start(date(2026, 1, 31), 2) == date(2025, 11, 1)
    assert insights.month_end(date(2028, 2, 1)) == date(2028, 2, 29)


# --- Investments ---

HELD = [
    RemoteHolding("VTI", "Vanguard Total Stock Market ETF", 10, 3000, 200),
    RemoteHolding("AAPL", "Apple Inc.", 4, 1000, None),
]


def quote(symbol: str, price: float, before: float, kind: str = "stock") -> market.Quote:
    return market.Quote(
        symbol=symbol, name=symbol, kind=kind, sector="Technology" if kind == "stock" else "",
        currency="USD", price=price, previous_close=before, fetched_at=accounts.now().isoformat(),
    )  # fmt: skip


def test_portfolio_from_the_last_sync(conn: sqlite3.Connection) -> None:
    fill(conn, account("i", "Brokerage", 4500, holdings=HELD))
    p = portfolio.portfolio(conn, live=False)
    assert p.value == 4500  # with 500 of cash that isn't itemized
    assert [(x.symbol, x.value) for x in p.positions] == [("VTI", 3000), ("AAPL", 1000), ("", 500)]
    assert (p.gain, p.gain_rate) == (1000, 0.5)  # only what has a known cost
    assert p.cost_coverage == 0.75
    assert p.day_change is None and p.prices == "last sync"
    assert sum(x.weight for x in p.positions) == pytest.approx(1)


def test_portfolio_with_live_prices(
    conn: sqlite3.Connection, monkeypatch: pytest.MonkeyPatch
) -> None:
    fill(conn, account("i", "Brokerage", 4500, holdings=HELD))
    live = {"VTI": quote("VTI", 330, 300, "etf"), "AAPL": quote("AAPL", 240, 250)}
    monkeypatch.setattr(market, "_fetch_quote", live.get)
    p = portfolio.portfolio(conn, live=True)
    assert p.value == 3300 + 960 + 500  # the cash is still 500, not 500 less the price moves
    assert p.day_change == 300 - 40 and p.prices == "live"
    assert [s.name for s in p.by_sector] == ["Technology"]
    monkeypatch.setattr(market, "_fetch_quote", lambda _: None)  # a later failure keeps them
    assert portfolio.portfolio(conn, live=True, fresh=True).value == p.value


def test_live_prices_are_the_same_everywhere(
    conn: sqlite3.Connection, monkeypatch: pytest.MonkeyPatch
) -> None:
    fill(conn, account("c", "Checking", 1000), account("i", "Brokerage", 4500, holdings=HELD))
    live = {"VTI": quote("VTI", 330, 300, "etf"), "AAPL": quote("AAPL", 240, 250)}
    monkeypatch.setattr(market, "_fetch_quote", live.get)
    value = portfolio.portfolio(conn, live=True).value
    totals = insights.totals(conn, live=True)
    assert (totals.invested, totals.net_worth) == (value, value + 1000)
    assert insights.net_worth_history(conn, live=True)[-1].value == totals.net_worth
    sql = "SELECT sum(balance) FROM accounts WHERE type = 'investment'"
    assert tools.query(sql, live=True)[1] == [[value]]
    assert tools.query("SELECT sum(value) FROM holdings", live=True)[1] == [[3300 + 960]]
    # Without market data everything goes back to the bank's own numbers.
    assert insights.totals(conn).invested == 4500
    assert tools.query(sql)[1] == [[4500]]
    with pytest.raises(tools.ToolError):
        tools.query("SELECT * FROM live", live=True)


def test_the_same_symbol_in_two_accounts_is_one_position(conn: sqlite3.Connection) -> None:
    fill(conn, account("i", "Brokerage", 4000, holdings=HELD),
         account("r", "Roth IRA", 3000, holdings=[HELD[0]]))  # fmt: skip
    top = portfolio.portfolio(conn, live=False).positions[0]
    assert (top.symbol, top.value, top.shares, len(top.accounts)) == ("VTI", 6000, 20, 2)
    there = portfolio.portfolio(conn, live=False).by_account
    assert [(a.name, [(h.label, h.value) for h in a.holdings]) for a in there] == [
        ("Brokerage", [("VTI", 3000), ("AAPL", 1000)]),
        ("Roth IRA", [("VTI", 3000)]),
    ]


def prices(monkeypatch: pytest.MonkeyPatch, **series: list[float]) -> list[str]:
    """Closing prices for the days up to today, and the dates they are on."""
    count = len(series["SPY"])
    days = [(date.today() - timedelta(days=count - 1 - n)).isoformat() for n in range(count)]

    def download(symbols: list[str], start: date) -> dict[str, list[tuple[str, float]]]:
        return {s: list(zip(days, series[s], strict=True)) for s in symbols if s in series}

    monkeypatch.setattr(market, "_download", download)
    return days


def test_performance_is_that_of_what_was_held_each_day(
    conn: sqlite3.Connection, monkeypatch: pytest.MonkeyPatch
) -> None:
    fill(conn, account("i", "Brokerage", 4000, holdings=HELD))
    days = prices(
        monkeypatch, VTI=[100, 110, 121, 121], AAPL=[100, 100, 100, 200], SPY=[100, 101, 102, 103]
    )
    held = conn.execute("SELECT id FROM accounts").fetchone()[0]
    with conn:
        conn.execute("DELETE FROM held")
        conn.executemany(
            "INSERT INTO held VALUES (?, ?, ?, ?, ?)",
            [(days[0], held, "VTI", "etf", 1000), (days[2], held, "VTI", "etf", 1000),
             (days[2], held, "AAPL", "stock", 1000)],
        )  # fmt: skip
    found = portfolio.performance(conn, None)
    assert found is not None and found.since == days[0]
    # Two days of VTI alone, then one of both. What AAPL did before it was bought, and the
    # money that bought it, count for nothing.
    assert found.change == pytest.approx(1.1 * 1.1 * 1.5 - 1)
    assert found.benchmark_change == pytest.approx(0.03)
    assert [p.date for p in found.portfolio] == days and found.portfolio[0].value == 0


def test_the_assistant_can_chart_the_return(
    conn: sqlite3.Connection, monkeypatch: pytest.MonkeyPatch
) -> None:
    fill(conn, account("i", "Brokerage", 3000, holdings=HELD[:1]))
    days = prices(monkeypatch, VTI=[100, 110, 121], SPY=[100, 101, 102])
    monkeypatch.setattr(tools, "today", lambda: date.fromisoformat(days[-1]))
    live = tools_setup().abilities.model_copy(update={"market_data": True})
    history = tools.available(live)["get_return_history"]
    with conn:
        conn.execute("UPDATE held SET date = ?", (days[-1],))
    with pytest.raises(tools.ToolError, match="too short"):
        history.run({}, tools_setup())
    with conn:
        conn.execute("UPDATE held SET date = ?", (days[0],))
    drawn = history.run({}, tools_setup())
    page = portfolio.performance(conn, None)
    assert drawn.view is not None and page is not None and "the user 21.0%" in drawn.text
    assert "19.0 percentage points apart" in drawn.text
    assert drawn.view["labels"] == days
    assert [s["values"] for s in drawn.view["series"]] == [
        [p.value for p in page.portfolio],
        [p.value for p in page.benchmark],
    ]
    with pytest.raises(tools.ToolError, match="YYYY-MM-DD"):
        history.run({"since": "January"}, tools_setup())
    assert "get_return_history" not in tools.available(tools_setup().abilities)


def test_risk_comes_from_the_record_once_it_is_long_enough(
    conn: sqlite3.Connection, monkeypatch: pytest.MonkeyPatch
) -> None:
    fill(conn, account("i", "Brokerage", 3000, holdings=HELD[:1]))
    spy = [100.0]
    for n in range(20):
        spy.append(spy[-1] * (0.98 if n % 4 == 3 else 1.01))
    swings = [2 * (after / before - 1) for before, after in pairwise(spy)]
    vti = [100.0]  # moves twice as far as the market each day
    for swing in swings:
        vti.append(vti[-1] * (1 + swing))
    days = prices(monkeypatch, VTI=vti, SPY=spy)
    with conn:
        conn.execute("UPDATE held SET date = ?", (days[0],))
    found = portfolio.performance(conn, None)
    assert found is not None and found.days == 20
    assert found.beta == pytest.approx(2)
    assert found.volatility == pytest.approx(stdev(swings) * 252**0.5)
    assert found.worst_drop == pytest.approx(0.96 - 1)
    short = portfolio.performance(conn, 5)
    assert short is not None and (short.volatility, short.beta) == (None, None)


def test_a_single_day_is_the_last_the_market_traded(
    conn: sqlite3.Connection, monkeypatch: pytest.MonkeyPatch
) -> None:
    fill(conn, account("i", "Brokerage", 3000, holdings=HELD[:1]))
    days = prices(monkeypatch, VTI=[100, 110, 121], SPY=[100, 101, 102])
    with conn:
        conn.execute("UPDATE held SET date = ?", (days[0],))
    for later in range(4):  # the day itself, then a long weekend
        day = date.fromisoformat(days[-1]) + timedelta(days=later)
        monkeypatch.setattr(portfolio, "today", lambda day=day: day)
        monkeypatch.setattr(market, "today", lambda day=day: day)
        found = portfolio.performance(conn, portfolio.PERIODS["1d"])
        assert found is not None and [p.date for p in found.portfolio] == days[-2:]
        assert found.change == pytest.approx(0.1)


def test_performance_starts_with_the_first_record(
    conn: sqlite3.Connection, monkeypatch: pytest.MonkeyPatch
) -> None:
    fill(conn, account("i", "Brokerage", 4500, holdings=HELD))
    days = prices(monkeypatch, VTI=[100, 90, 80], AAPL=[1, 2, 3], SPY=[100, 101, 102])
    with conn:
        conn.execute("UPDATE held SET date = ?", (days[-1],))
    found = portfolio.performance(conn, None)
    assert found is not None
    assert (found.since, len(found.portfolio), found.change) == (days[-1], 1, 0)


def test_a_sync_and_typed_holdings_are_put_on_record(
    conn: sqlite3.Connection, client: TestClient
) -> None:
    fill(conn, account("i", "Brokerage", 4500, holdings=HELD))
    rows = conn.execute("SELECT date, symbol, kind, value FROM held ORDER BY value").fetchall()
    assert [tuple(r) for r in rows] == [
        (DAY.isoformat(), "", "cash", 500),  # what the balance has beyond the holdings
        (DAY.isoformat(), "AAPL", "stock", 1000),
        (DAY.isoformat(), "VTI", "etf", 3000),
    ]
    client.post("/api/portfolio/holdings", json={"symbol": "BND", "shares": 2, "price": 70})
    today = date.today().isoformat()
    sql = "SELECT value FROM held WHERE date = ? AND symbol = 'BND'"
    assert conn.execute(sql, (today,)).fetchone()[0] == 140


def test_prices_are_only_fetched_after_the_market_was_open(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    asked: list[dict[str, str]] = []
    answer = {"is_stale": False}

    def call(tool: str, arguments: dict[str, str]) -> dict[str, Any]:
        asked.append(arguments)
        return answer

    monkeypatch.setattr(hours, "_call", call)

    def ago(**since: float) -> str:
        return (accounts.now() - timedelta(**since)).isoformat()

    assert not hours.due("America/New_York", "stock", ago(minutes=4))  # too soon to even ask
    assert asked == []
    old = ago(days=3)
    assert not hours.due("America/New_York", "stock", old)
    assert not hours.due("America/New_York", "stock", old)
    assert [a["exchange"] for a in asked] == ["XNYS"]  # the answer is kept for a while
    since = datetime.fromisoformat(old) - datetime.fromisoformat(asked[0]["timestamp"])
    assert hours.SETTLE <= since < hours.SETTLE + timedelta(minutes=1)
    answer = {"is_stale": True}
    assert hours.due("America/Toronto", "stock", old)
    assert hours.due("", "crypto", ago(minutes=6))  # never closes


def test_prices_without_word_on_the_market_wait_a_quarter_hour() -> None:
    def ago(minutes: int) -> str:
        return (accounts.now() - timedelta(minutes=minutes)).isoformat()

    assert not hours.due("America/New_York", "stock", ago(10))
    assert hours.due("America/New_York", "stock", ago(20))
    assert hours.is_open("America/New_York") is None


def test_a_symbol_without_a_price_is_left_alone_for_a_while(
    conn: sqlite3.Connection, monkeypatch: pytest.MonkeyPatch
) -> None:
    asked: list[str] = []

    def nothing(symbol: str) -> None:
        asked.append(symbol)

    monkeypatch.setattr(market, "_fetch_quote", nothing)
    market.quotes(conn, ["GONE"])
    market.quotes(conn, ["GONE"])
    assert asked == ["GONE"]


def test_typed_holdings(client: TestClient) -> None:
    def add(**item: Any) -> Any:
        return client.post("/api/portfolio/holdings", json=item)

    assert "price" in add(symbol="VTI", shares=2).json()["detail"]
    assert add(symbol="bad symbol!", shares=2, price=1).status_code == 422
    made = add(symbol="vti", shares=2, price=300, cost_per_share=250).json()["id"]
    body = client.get("/api/portfolio").json()
    assert body["portfolio"]["value"] == 600 and body["portfolio"]["gain"] == 100
    assert client.get("/api/money").json()["totals"]["invested"] == 600
    assert client.delete(f"/api/portfolio/holdings/{made}").status_code == 204
    assert client.get("/api/money").json()["accounts"] == []


def test_the_sample_data_works_and_goes_away(client: TestClient) -> None:
    assert client.post("/api/money/sample").status_code == 201
    assert client.post("/api/money/sample").status_code == 409
    body = client.get("/api/money").json()
    t = body["totals"]
    assert t["net_worth"] == pytest.approx(t["cash"] + t["invested"] - t["owed"])
    assert len(body["months"]) == 13 and all(m["income"] > 0 for m in body["months"][:12])
    assert client.get("/api/portfolio").json()["portfolio"]["value"] == t["invested"]
    client.delete("/api/money/connection")
    after = client.get("/api/money").json()
    assert after["accounts"] == [] and after["budgets"] == []


def test_market_data_off_means_no_lookups(client: TestClient) -> None:
    client.post("/api/money/sample")
    assert settings.load().market_data is False
    assert client.get("/api/portfolio").status_code == 200  # conftest fails on any lookup
    assert client.get("/api/portfolio/performance").status_code == 409


@pytest.mark.parametrize(
    ("given", "yahoo"), [("BRK.B", "BRK-B"), ("btc", "BTC-USD"), ("$aapl", "AAPL"), ("VTI", "VTI")]
)
def test_yahoo_symbols(given: str, yahoo: str) -> None:
    assert market.yahoo_symbol(given) == yahoo


# --- When Yahoo has no answer ---

SCREENER = {
    "description": "Coca-Cola Company", "close": 100.0, "change": 25.0, "type": "stock",
    "typespecs": ["common"], "sector": "Consumer", "industry": "Beverages", "currency": "USD",
    "market_cap_basic": 4e11, "price_earnings_ttm": 27.5, "dividends_yield_current": 2.2,
    "beta_1_year": 0.4, "price_52_week_high": 110.0, "price_52_week_low": 70.0,
}  # fmt: skip


def elsewhere(method: str, url: str, **more: Any) -> httpx2.Response:
    def answer(value: Any) -> httpx2.Response:
        return httpx2.Response(200, json=value, request=httpx2.Request(method, url))

    if "tradingview" in url:
        assert "NYSE:KO" in more["json"]["symbols"]["tickers"]
        row = {"s": "NYSE:KO", "d": [SCREENER[name] for name in more["json"]["columns"]]}
        return answer({"data": [row]})
    if url.endswith("/search"):
        coins = [
            {"id": "fake-bitcoin", "symbol": "BTC", "market_cap_rank": None},
            {"id": "bitcoin", "symbol": "BTC", "market_cap_rank": 1},
        ]
        return answer({"coins": coins})
    if url.endswith("/coins/markets"):
        return answer([{"name": "Bitcoin", "current_price": 50000, "price_change_24h": -1000}])
    assert url.endswith("/coins/bitcoin/market_chart")
    midnight = datetime.now(UTC).timestamp() // 86400 * 86400
    days = [(midnight - 86400) * 1000, midnight * 1000]
    return answer({"prices": [[days[0], 48000.0], [days[1], 50000.0]]})


@pytest.fixture
def backups(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(market, "_fetch_quote", lambda _: None)
    monkeypatch.setattr(market, "_download", lambda *_: {})
    monkeypatch.setattr(backup, "httpx2", Offline(elsewhere))


def test_prices_come_from_elsewhere_when_yahoo_has_none(
    conn: sqlite3.Connection, backups: None
) -> None:
    found = market.quotes(conn, ["KO", "BTC-USD", "RY.TO"])
    assert {s: (q.price, q.previous_close, q.source) for s, q in found.items()} == {
        "KO": (100, 80, "TradingView"),
        "BTC-USD": (50000, 51000, "CoinGecko"),
    }
    assert market.saved_quotes(conn)["KO"].source == "TradingView"


def test_what_yahoo_knew_before_is_kept(
    conn: sqlite3.Connection, monkeypatch: pytest.MonkeyPatch, backups: None
) -> None:
    monkeypatch.setattr(market, "_fetch_quote", {"KO": quote("KO", 90, 89)}.get)
    before = market.quotes(conn, ["KO"])["KO"]
    monkeypatch.setattr(market, "_fetch_quote", lambda _: None)
    after = market.quotes(conn, ["KO"], fresh=True)["KO"]
    assert (after.price, after.source) == (100, "TradingView")
    assert (after.name, after.sector, after.zone) == (before.name, before.sector, before.zone)


def test_nobody_else_is_asked_while_yahoo_answers(
    conn: sqlite3.Connection, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(market, "_fetch_quote", {"KO": quote("KO", 90, 89)}.get)
    assert market.quotes(conn, ["KO"])["KO"].source == "Yahoo Finance"


def test_past_prices_of_a_coin(conn: sqlite3.Connection, backups: None) -> None:
    assert market.history(conn, ["BTC-USD"], 1827) == {}  # further back than it goes
    found = market.history(conn, ["BTC-USD"], 92)["BTC-USD"]
    assert [price for _, price in found] == [48000, 50000]
    assert market.history(conn, ["KO"], 92) == {}


class Ticker:
    def __init__(self, info: dict[str, Any]) -> None:
        self.info = info


def test_details_of_a_holding(
    client: TestClient, monkeypatch: pytest.MonkeyPatch, backups: None
) -> None:
    assert client.get("/api/portfolio/details", params={"symbol": "KO"}).status_code == 409
    settings.change({"market_data": True})
    infos: dict[str, Any] = {
        "VTI": {"quoteType": "ETF", "longName": "Total Market", "netExpenseRatio": 0.03,
                "yield": 0.011, "totalAssets": 5e11, "fiftyTwoWeekLow": 200},
        "OLD": {"quoteType": "EQUITY", "trailingPE": float("nan"), "marketCap": 1e9,
                "earningsTimestampStart": 1000000000, "dividendYield": 2.5},
        "FRAC": {"quoteType": "EQUITY", "dividendYield": 0.02, "dividendRate": 1.0,
                 "currentPrice": 50.0, "currency": "USD"},
        "PENCE": {"quoteType": "EQUITY", "dividendYield": 4.0, "dividendRate": 1.0,
                  "currentPrice": 2500.0, "currency": "GBp"},
    }  # fmt: skip

    class Library:
        def Ticker(self, symbol: str) -> Ticker:  # noqa: N802
            return Ticker(infos.get(symbol, {}))

    monkeypatch.setattr(market, "_library", Library)

    def facts(symbol: str) -> dict[str, Any]:
        found = client.get("/api/portfolio/details", params={"symbol": symbol}).json()
        return {"source": found["source"], **{f["name"]: f["value"] for f in found["facts"]}}

    assert facts("VTI") == {
        "source": "Yahoo Finance", "Yearly fee": 0.03, "Yield": pytest.approx(1.1),
        "Fund size": 5e11, "52-week low": 200,
    }  # fmt: skip
    # What isn't known is left out, and so is an earnings date that has passed.
    assert facts("OLD") == {"source": "Yahoo Finance", "Market value": 1e9, "Dividend yield": 2.5}
    assert facts("FRAC")["Dividend yield"] == 2.0 and facts("PENCE")["Dividend yield"] == 4.0
    assert facts("KO")["source"] == "TradingView" and facts("KO")["Beta"] == 0.4
    assert client.get("/api/portfolio/details", params={"symbol": "RY.TO"}).status_code == 404
    shown = tools.available(tools_setup().abilities.model_copy(update={"market_data": True}))
    text = shown["get_details"].run({"symbols": "VTI, RY.TO"}, tools_setup()).text
    assert "Yearly fee: 0.03%" in text and "$500.00 billion" in text and "Not found: RY.TO" in text


BANK: dict[str, Any] = {
    "quoteType": "EQUITY", "sector": "Financial Services", "longName": "Some Bank",
    "currentPrice": 100.0, "bookValue": 60.0, "payoutRatio": 0.8, "returnOnEquity": 0.15,
    "trailingEps": 9.0, "forwardEps": 10.0, "trailingPE": 11.1, "forwardPE": 10.0,
    "priceToBook": 1.67, "fullExchangeName": "TXSE", "targetMeanPrice": 120.0,
}  # fmt: skip


class Companies:
    """Yahoo's library, for a few made-up companies."""

    infos: dict[str, dict[str, Any]] = {
        "BNK": BANK,
        "MAKE": {"quoteType": "EQUITY", "sector": "Technology", "longName": "Maker",
                 "currentPrice": 50.0, "freeCashflow": 1000.0, "impliedSharesOutstanding": 100.0,
                 "totalDebt": 500.0, "totalCash": 200.0, "forwardEps": 2.0},
        "LOSS": {"quoteType": "EQUITY", "sector": "Technology", "currentPrice": 5.0,
                 "freeCashflow": -10.0, "impliedSharesOutstanding": 100.0},
        "ADR": {"quoteType": "EQUITY", "currentPrice": 5.0, "currency": "USD",
                "financialCurrency": "JPY"},
        "FUND": {"quoteType": "ETF", "regularMarketPrice": 5.0},
        **{f"P{n}": {**BANK, "forwardPE": 8.0 + n, "trailingPE": 10.0 + n, "priceToBook": 1.0 + n}
           for n in range(1, 7)},
    }  # fmt: skip

    def Ticker(self, symbol: str) -> Ticker:  # noqa: N802
        return Ticker(self.infos.get(symbol, {}))


@pytest.fixture
def companies(monkeypatch: pytest.MonkeyPatch, backups: None) -> dict[str, tools.Tool]:
    monkeypatch.setattr(market, "_library", Companies)
    return tools.available(tools_setup().abilities.model_copy(update={"market_data": True}))


@pytest.mark.parametrize("written", ["BNK, P1", '["BNK", "P1"]', ["BNK", "P1"], "(BNK) 'P1' BNK"])
def test_symbols_however_they_are_written(companies: dict[str, tools.Tool], written: Any) -> None:
    text = companies["get_details"].run({"symbols": written}, tools_setup()).text
    assert "BNK Some Bank" in text and "P1 Some Bank" in text and "Not found" not in text


def test_no_company_is_left_out_without_a_word(companies: dict[str, tools.Tool]) -> None:
    asked = {"symbols": "P1, P2, P3, P4, P5, P6"}
    text = companies["get_details"].run(asked, tools_setup()).text
    assert all(f"\nP{n} Some Bank" in text for n in range(1, 7)) and "Exchange: TXSE" in text
    assert "P/E, next 12 months: without P1 12.00, with it 11.50" in text
    assert "Return on equity: without P1 15.00%, with it 15.00%" in text
    many = {"symbols": " ".join(f"A{n}" for n in range(11))}
    for name in ("get_details", "get_quote", "get_price_history"):
        with pytest.raises(tools.ToolError, match="That is 11 symbols"):
            companies[name].run(many, tools_setup())


def test_a_bank_is_valued_by_its_returns(companies: dict[str, tools.Tool]) -> None:
    asked = {
        "symbol": "BNK", "discount_rate": "9%", "long_growth": 3,
        "return_on_equity": "10, 15, 18", "peers": "P1, P2, P3, RY.TO, BNK",
    }  # fmt: skip
    with pytest.raises(tools.ToolError, match="return_on_equity is missing"):
        companies["value_company"].run({**asked, "return_on_equity": ""}, tools_setup())
    done = companies["value_company"].run(asked, tools_setup())
    assert done.view is not None
    worth = {row[0]: (row[2], row[3]) for row in done.view["rows"]}
    # 15% earned with 80% paid out grows by 3% for good: 60 * (15% - 3%) / (9% - 3%).
    assert worth["Middle case"] == (120.0, 20.0)
    assert worth[tools.AS_NOW] == (120.0, 20.0) and "It earns 15.0% on its equity now" in done.text
    assert worth["Low case"][0] < 120 < worth["High case"][0]
    # The peers average 10 times next year's 10, 12 times last year's 9 and 3 times the book's 60.
    assert worth["P/E, next 12 months"] == (100.0, 0.0)
    assert worth["P/E, last 12 months"] == (108.0, 8.0)
    assert worth["Price to book"] == (180.0, 80.0)
    assert "Peers: P1, P2, P3. Not found: RY.TO." in done.text and "$120.00, +20.0%" in done.text


def test_other_companies_are_valued_by_their_cash(companies: dict[str, tools.Tool]) -> None:
    value = companies["value_company"]
    asked = {"symbol": "MAKE", "discount_rate": 8, "long_growth": 3, "growth": 3}
    done = value.run(asked, tools_setup())
    # 1,000 growing by 3% for good is worth 1,030 / 5%, less 300 of debt, over 100 shares.
    assert done.view is not None and done.view["rows"][1][2] == 203.0
    for symbol, more, problem in (
        ("MAKE", {"growth": ""}, "growth is missing"),
        ("MAKE", {"growth": "2, 5"}, "or three"),
        ("MAKE", {"long_growth": 9}, "higher than the long-run growth"),
        ("LOSS", {}, "no positive free cash flow"),
        ("ADR", {}, "another currency"),
        ("FUND", {}, "isn't a company"),
    ):
        with pytest.raises(tools.ToolError, match=problem):
            value.run({**asked, "symbol": symbol, **more}, tools_setup())


def test_a_banks_statements_have_its_income_and_buybacks(
    companies: dict[str, tools.Tool], monkeypatch: pytest.MonkeyPatch
) -> None:
    ends = [datetime(2025, 12, 31), datetime(2024, 12, 31), datetime(2021, 12, 31)]
    empty = float("nan")
    bank = Ticker(BANK)
    tables = {
        "income_stmt": {"Operating Revenue": [2.2e9, 2.0e9, empty],
                        "Net Interest Income": [1.7e9, 1.6e9, empty]},
        "balance_sheet": {"Stockholders Equity": [4.5e9, 3.9e9, empty]},
        "cashflow": {"Repurchase Of Capital Stock": [-1.5e8, -6e7, empty]},
    }  # fmt: skip
    for name, rows in tables.items():
        setattr(bank, name, pandas.DataFrame.from_dict(rows, orient="index", columns=ends))
    monkeypatch.setattr(Companies, "Ticker", lambda *_: bank)
    text = companies["get_financials"].run({"symbol": "BNK"}, tools_setup()).text
    assert "period ending | 2025-12-31 | 2024-12-31\n" in text  # 2021 has nothing
    assert "has no more than these 2 periods" in text
    assert "Operating Revenue | 2,200M | 2,000M" in text and "Net Interest Income | 1,700M" in text
    assert "Repurchase Of Capital Stock | -150M | -60M" in text
    tables["income_stmt"]["Total Revenue"] = [2.4e9, 2.1e9, empty]
    bank.income_stmt = pandas.DataFrame.from_dict(  # pyright: ignore
        tables["income_stmt"], orient="index", columns=ends
    )
    text = companies["get_financials"].run({"symbol": "BNK"}, tools_setup()).text
    assert "Total Revenue | 2,400M" in text and "Operating Revenue" not in text


def test_this_weeks_events(monkeypatch: pytest.MonkeyPatch) -> None:
    listed = [
        {"title": "CPI m/m", "country": "CAD", "date": "2026-06-22T08:30:00-04:00",
         "impact": "High", "forecast": "0.3%", "previous": "0.1%"},
        {"title": "Small talk", "country": "USD", "date": "2026-06-22T09:00:00-04:00",
         "impact": "Low", "forecast": "", "previous": ""},
    ]  # fmt: skip
    able = tools_setup().abilities.model_copy(update={"market_data": True})
    events = tools.available(able)["get_economic_events"]
    with pytest.raises(tools.ToolError, match="didn't answer"):
        events.run({}, tools_setup())
    monkeypatch.setattr(calendar, "_fetch", lambda: listed)
    text = events.run({"currency": "cad"}, tools_setup()).text
    assert "CPI m/m" in text and "0.3%" in text and "Small talk" not in text
    with pytest.raises(tools.ToolError, match="CAD, USD"):
        events.run({"currency": "EUR"}, tools_setup())


def test_types_come_from_what_a_holding_is(monkeypatch: pytest.MonkeyPatch) -> None:
    infos: dict[str, dict[str, Any]] = {
        "MMFXX": {"quoteType": "MONEYMARKET", "regularMarketPrice": 1.0},
        "BILLS": {"quoteType": "ETF", "category": "Ultrashort Bond", "regularMarketPrice": 100.0},
        "INDEX": {"quoteType": "MUTUALFUND", "regularMarketPrice": 50.0},
        "PENNY": {"quoteType": "EQUITY", "regularMarketPrice": 1.0},
    }

    class Library:
        def Ticker(self, symbol: str) -> Ticker:  # noqa: N802
            return Ticker(infos.get(symbol, {}))

    monkeypatch.setattr(market, "_library", Library)
    monkeypatch.setattr(backup, "look_up", lambda _: None)
    holdings = [
        RemoteHolding("QSWEEP", "Bank Deposit Sweep Account", 250.5, 250.5, None),
        RemoteHolding("MMFXX", "Reserves", 100, None, None),
        RemoteHolding("BILLS", "Short Bills", 2, 200, 99),
        RemoteHolding("INDEX", "Whole Market", 1, 50, 40),
        RemoteHolding("PENNY", "Penny Inc.", 30, 30, 2),
    ]
    with closing(connect()) as conn:
        market.quotes(conn, ["PENNY"])  # it was held before, at another price
        fill(conn, account("inv", "Brokerage", 630.5, holdings=holdings))
        found = portfolio.portfolio(conn, live=True)
        # One that came without a price isn't counted twice.
        assert worth.current_accounts(conn, live=True)[0].balance == found.value == 630.5
    assert {s.name: s.value for s in found.by_kind} == {
        "Cash and equivalents": 550.5, "Mutual funds": 50, "Stocks": 30,
    }  # fmt: skip
    gains = {p.symbol or p.name: p.gain for p in found.positions}
    assert gains == {"Cash": None, "BILLS": 2, "INDEX": 10, "PENNY": -30}


def test_growth_over_a_year_before(monkeypatch: pytest.MonkeyPatch, backups: None) -> None:
    import pandas  # pyright: ignore[reportMissingTypeStubs]

    days = [pandas.Timestamp("2025-12-31"), pandas.Timestamp("2024-12-31")]
    statement: Any = pandas.DataFrame(
        [[120.0, 100.0], [5.0, -3.0]], index=["Operating Revenue", "Net Income"], columns=days
    )
    made = Ticker({
        "quoteType": "EQUITY", "trailingPE": 9.0, "revenueGrowth": 0.5, "earningsGrowth": -0.2,
        "mostRecentQuarter": 1790726400,
    })  # fmt: skip
    made.income_stmt = statement  # pyright: ignore[reportAttributeAccessIssue]

    class Library:
        def Ticker(self, symbol: str) -> Ticker:  # noqa: N802
            return made

    monkeypatch.setattr(market, "_library", Library)
    growth = market.details("GROW").growth
    assert growth and (growth.quarter, growth.year) == ("2026-09-30", "2025-12-31")
    # From a loss to a profit has no percentage.
    assert [(r.name, r.quarter, r.year) for r in growth.rows] == [
        ("Revenue", 0.5, pytest.approx(0.2)), ("Earnings per share", -0.2, None),
    ]  # fmt: skip
