# SPDX-License-Identifier: AGPL-3.0-or-later
from collections.abc import Iterable
from datetime import UTC, date, datetime, timedelta
from itertools import pairwise
from statistics import stdev
from typing import Any

import httpx2
import pandas
import pytest

from tests.engine import (
    Refused,
    Row,
    World,
    ask,
    change,
    offered,
    pretend,
    query,
    sql,
    tool,
    world,
)

DAY = date(2026, 6, 20)


def account(
    source: str, name: str, balance: float, items: list[tuple[str, float, str]] | None = None,
    holdings: Iterable[tuple[Any, ...]] = (), currency: str = "USD",
) -> dict[str, Any]:  # fmt: skip
    moves = [
        (f"{source}{i}", day, amount, text, False)
        for i, (day, amount, text) in enumerate(items or [])
    ]
    return {
        "id": source, "institution": "Bank", "name": name, "currency": currency,
        "balance": balance, "available": None, "balance_date": DAY, "transactions": moves,
        "holdings": list(holdings),
    }  # fmt: skip


def fill(*accounts: dict[str, Any]) -> None:
    ask("save", accounts, DAY)


def on(day: date = DAY) -> Row:
    """The bills, months, budgets and so on, as they are on a day."""
    return ask("day", day)


def bills(day: date = DAY) -> dict[str, Row]:
    return {r.merchant: r for r in on(day).recurring}


def found(client: httpx2.Client, search: str = "", **more: str) -> Row:
    reply = client.get("/api/money/transactions", params={"search": search, **more}).json()
    return Row(rows=[Row(one) for one in reply["items"]], total=reply["total"])


def file(client: httpx2.Client, number: int, category: str, every: bool) -> int:
    body = {"category": category, "every": every}
    return client.patch(f"/api/money/transactions/{number}", json=body).json()["changed"]


def bill(client: httpx2.Client, **change: Any) -> int:
    return client.put("/api/money/bills", json=change).status_code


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
    assert ask("merchant_of", description) == merchant
    assert ask("categorize", description, -10, "cash") == category


def test_income_and_refunds() -> None:
    assert ask("categorize", "ACME PAYROLL", 2000, "cash") == "Income"
    assert ask("categorize", "AMAZON REFUND", 20, "credit") == "Shopping"


def test_totals_leave_out_hidden_and_foreign_accounts(client: httpx2.Client) -> None:
    fill(
        account("a", "Checking", 1000),
        account("b", "Savings", 5000),
        account("c", "Visa Card", -300),
        account("d", "Euro Checking", 999, currency="EUR"),
        account("e", "Old Checking", 77),
    )
    ids = {a["name"]: a["id"] for a in client.get("/api/money").json()["accounts"]}
    client.patch(f"/api/money/accounts/{ids['Old Checking']}", json={"hidden": True})
    t = ask("totals", False)
    assert (t.net_worth, t.cash, t.owed) == (5700, 6000, 300)
    assert t.other_currencies == ["EUR"]


def test_an_account_marked_as_owed_counts_against_net_worth(client: httpx2.Client) -> None:
    fill(account("a", "Checking", 1000), account("c", "Visa Card", 300))
    listed = client.get("/api/money").json()["accounts"]
    card = next(a for a in listed if a["kind"] == "credit")
    client.patch(f"/api/money/accounts/{card['id']}", json={"owed": True})
    assert ask("totals", False).net_worth == 700
    fill(account("c", "Visa Card", 350))  # and stays so
    assert ask("totals", False).net_worth == 650


def test_moving_money_is_not_spending() -> None:
    fill(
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
    june = on().months[-1]
    assert (june.income, june.spending) == (3000, 210)  # 60 of food, 200 - 50 of shopping
    assert {c.category: c.amount for c in june.categories} == {"Shopping": 150, "Groceries": 60}


def test_cash_history_works_back_from_the_balance() -> None:
    fill(account("a", "Checking", 100, [("2026-06-10", -30.0, "X"), ("2026-06-15", 50, "Y")]))
    points = {p.date: p.value for p in on().cash}
    assert points["2026-06-20"] == 100 and points["2026-06-14"] == 50
    assert points["2026-06-10"] == 50 and min(points) == "2026-06-10"


def test_recurring_bills_are_found() -> None:
    items = [(f"2026-0{m}-05", -15.49 if m < 6 else -17.99, "NETFLIX.COM") for m in range(1, 7)]
    items += [(f"2026-0{m}-0{m}", -20.0 * m, "KROGER") for m in range(1, 7)]
    items += [(f"2026-0{m}-11", -9.0, "OLD DOJO") for m in range(1, 4)]  # stopped in March
    fill(account("a", "Checking", 100, items))
    assert [(r.merchant, r.cadence, r.amount, r.was, r.next) for r in on().recurring] == [
        ("Netflix", "monthly", 17.99, 15.49, "2026-07-05")
    ]
    assert "Netflix went up" in on().notices[0].text


def test_budgets_and_pace(client: httpx2.Client) -> None:
    fill(account("a", "Checking", 100, [
        ("2026-05-01", -10.0, "KROGER"), ("2026-05-10", -40.0, "KROGER"),
        ("2026-05-28", -70.0, "KROGER"), ("2026-06-10", -90.0, "KROGER")]))  # fmt: skip
    client.put("/api/money/budgets", json={"category": "Groceries", "monthly": 80})
    assert on().budgets[0].left == -10
    pace = on().pace
    assert (pace.this_month, pace.last_month_same_day, pace.last_month) == (90, 50, 120)
    client.put("/api/money/budgets", json={"category": "Groceries", "monthly": None})
    assert on().budgets == []


def test_each_budget_that_goes_over_is_told_about_once(client: httpx2.Client, money: None) -> None:
    def limit(category: str, monthly: float) -> None:
        client.put("/api/money/budgets", json={"category": category, "monthly": monthly})

    spent = {b["category"]: b["spent"] for b in client.get("/api/money").json()["budgets"]}
    for category in spent:
        limit(category, 1e6)
    category = max(spent, key=lambda name: spent[name])
    assert spent[category] > 2 and ask("alerts") == []
    limit(category, spent[category] - 1)
    [[title, text]] = ask("alerts")
    assert title == f"{category} is over budget" and text.startswith("$1.00 over your $")
    assert ask("alerts") == []
    limit(category, 1e6)
    assert ask("alerts") == []
    change(hide_amounts=True)
    limit(category, spent[category] - 2)
    [[_, text]] = ask("alerts")
    assert "$" not in text and ask("alerts") == []


def test_a_rule_covers_old_and_new_transactions(client: httpx2.Client) -> None:
    items = [("2026-06-01", -5.0, "ZORP 101"), ("2026-06-02", -6.0, "ZORP 102")]
    fill(account("a", "Checking", 1, items))
    first = found(client, "zorp").rows[0]
    assert first.category == "Other"
    assert file(client, first.id, "Dining", every=True) == 2
    fill(account("n", "Savings", 1, [("2026-06-03", -7.0, "ZORP 109")]))
    assert {t.category for t in found(client, "zorp").rows} == {"Dining"}
    assert found(client, category="Dining", period="2026-06").total == -18


def test_utilities_and_subscriptions_are_bills_before_they_repeat() -> None:
    items = [("2026-06-01", -12.0, "NETFLIX.COM"), ("2026-06-05", -40.0, "KROGER")]
    items += [
        ("2026-04-03", -80.0, "CITY ELECTRIC"),
        ("2026-05-04", -210.0, "CITY ELECTRIC"),
        ("2026-06-02", -60.0, "CITY ELECTRIC"),
    ]
    items += [("2026-06-01", -3.0, "SPOTIFY"), ("2026-06-03", -10.0, "SPOTIFY")]
    items += [("2026-06-18", -5.0, "SPOTIFY")]
    fill(account("a", "Checking", 100, items))
    listed = bills()
    assert {m: (r.cadence, r.amount, r.monthly) for m, r in listed.items()} == {
        "City Electric": ("monthly", 60, 60),
        "Netflix": ("once", 12, 0),
        "Spotify": ("varies", 5, 5),
    }
    assert listed["City Electric"].next == "2026-07-02" and listed["Netflix"].next is None


def test_every_utility_and_subscription_is_listed_however_it_is_paid(client: httpx2.Client) -> None:
    items = [(f"2026-0{m}-03", -70.0, "VERIZON WIRELESS AUTOPAY") for m in range(4, 7)]
    items += [(f"2026-0{m}-04", -50.0, "SPRINGFIELD WATER AUTO PAY") for m in range(4, 7)]
    items += [(f"2026-0{m}-05", -11.0, "SPOTIFY AUTOPAY") for m in range(1, 4)]  # quiet since
    # Filed by hand, one payment only, with newer ones from the same name left as they were.
    items += [("2026-05-07", -30.0, "ZORP 101"), ("2026-06-07", -99.0, "ZORP 102")]
    fill(account("a", "Checking", 100, items))
    older = min(found(client, "zorp").rows, key=lambda t: t.date)
    file(client, older.id, "Subscriptions", every=False)
    listed = bills()
    assert {m: (r.amount, r.monthly, r.quiet) for m, r in listed.items()} == {
        "Verizon Wireless Autopay": (70, 70, False),
        "Springfield Water Auto Pay": (50, 50, False),
        "Spotify Autopay": (11, 0, True),
        "Zorp": (30, 0, False),
    }
    assert listed["Spotify Autopay"].next is None
    bill(client, merchant="Spotify Autopay")  # it is still paid
    kept = bills()["Spotify Autopay"]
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
    assert ask("categorize", description, amount, kind) == category


def test_dividends_are_added_up_by_year(outside: World) -> None:
    pretend(today=DAY)
    outside.yahoo.paid["ZZZ"] = [
        ("2024-03-01", 0.5), ("2025-03-01", 0.25), ("2025-09-01", 0.35), ("2026-03-01", 0.4),
    ]  # fmt: skip
    result = tool("get_dividends", {"symbols": "ZZZ, QQQQ", "years": 2})
    assert "2024: 0.5000 (1 payment); 2025: 0.6000 (2 payments); 2026: 0.4000" in result.text
    assert "QQQQ: no dividends on record" in result.text
    assert result.view["rows"] == [["ZZZ", 0.5, 0.6, 0.4]]


def test_a_wallet_prefix_is_not_the_name_of_the_shop(client: httpx2.Client) -> None:
    assert ask("merchant_of", "AplPay 86 STILLWELL BROOKLYN NY") == "86 Stillwell Brooklyn Ny"
    assert ask("merchant_of", "APPLE PAY SQ *BLUE BOTTLE 0412 OAKLAND CA") == "Blue Bottle"
    fill(account("a", "Checking", 100, [("2026-06-01", -9.0, "AplPay 86 STILLWELL NY")]))
    sql("UPDATE transactions SET merchant = 'AplPay'")  # as an earlier version left it
    ask("chores")
    assert found(client).rows[0].merchant == "86 Stillwell Ny"


def test_saved_payments_are_sorted_again_but_not_the_ones_filed_by_hand(
    client: httpx2.Client,
) -> None:
    items = [("2026-06-01", -20.0, "UBER *EATS"), ("2026-06-02", -80.0, "XFINITY AUTOPAY")]
    items += [("2026-06-03", -5.0, "UBER *EATS MARKET")]
    fill(account("a", "Checking", 100, items))
    file(client, found(client, "market").rows[0].id, "Groceries", every=False)
    # As an earlier version left them.
    sql("UPDATE transactions SET category = 'Transport' WHERE category_chosen = 0")
    ask("chores")
    assert {t.description: t.category for t in found(client).rows} == {
        "UBER *EATS": "Dining",
        "XFINITY AUTOPAY": "Utilities",
        "UBER *EATS MARKET": "Groceries",
    }


def test_an_amount_the_user_sets_is_what_a_month_costs(client: httpx2.Client) -> None:
    items = [("2026-05-01", -150.0, "ZORP LOAN"), ("2026-05-13", -50.0, "ZORP LOAN")]
    items += [("2026-06-10", -77.0, "ZORP LOAN"), ("2026-06-11", -35.0, "CRICKET WIRELESS")]
    fill(account("a", "Checking", 100, items))
    bill(client, merchant="Zorp Loan", amount=120)
    assert {m: (r.cadence, r.amount, r.monthly) for m, r in bills().items()} == {
        "Zorp Loan": ("varies", 120, 120),
        "Cricket Wireless": ("once", 35, 0),
    }
    bill(client, merchant="Cricket Wireless", amount=35)
    assert {r.monthly for r in bills().values()} == {120, 35}


def test_one_month_can_be_asked_for_with_everything_in_it() -> None:
    shops = ["CITY ELECTRIC", "NETFLIX.COM", "CHIPOTLE", "SHELL", "TARGET", "CVS PHARMACY"]
    items = [("2026-05-03", -100.0 - n, shop) for n, shop in enumerate(shops)]
    items += [("2026-05-04", -7.0, "KROGER"), ("2026-06-02", -3.0, "KROGER")]
    fill(account("a", "Checking", 100, items))
    pretend(today=DAY)
    one = tool("get_spending", {"month": "2026-05"})
    may = one.text
    assert one.view["title"] == "Spending in May 2026"
    # The seventh biggest category is still there, and nothing from another month.
    assert "Groceries $7.00" in may and "Jun" not in may and "added together" not in may
    both = tool("get_spending", {"months": 2}).text
    assert "Groceries $7.00" in both and "Groceries $3.00" in both
    assert "2 months added together, May 2026 to Jun 2026 (not any one month)" in both
    with pytest.raises(Refused, match="YYYY-MM"):
        tool("get_spending", {"month": "November"})


def test_bills_can_be_added_changed_and_taken_off(client: httpx2.Client, money: None) -> None:
    def listed() -> dict[str, Any]:
        return {r["merchant"]: r for r in client.get("/api/money").json()["recurring"]}

    def payees() -> set[str]:
        return {p["merchant"] for p in client.get("/api/money/payees").json()}

    assert "Trader Joe's" not in listed() and "Trader Joe's" in payees()
    assert bill(client, merchant="trader joe's") == 200  # the name as the bank writes it is used
    assert "Trader Joe's" in listed() and "Trader Joe's" not in payees()

    assert bill(client, merchant="Netflix", wanted=False) == 200
    assert "Netflix" not in listed() and "Netflix" in payees()
    assert bill(client, merchant="Netflix") == 200 and "Netflix" in listed()

    assert bill(client, merchant="Cherry") == 422  # nothing says what it costs
    due = (date.today() + timedelta(days=10)).isoformat()
    assert bill(client, merchant="Cherry", amount=85, cadence="monthly", due=due) == 200
    cherry = listed()["Cherry"]
    assert (cherry["monthly"], cherry["next"], cherry["last"]) == (85, due, None)
    assert bill(client, merchant="cherry", wanted=False) == 200 and "Cherry" not in listed()


def test_a_due_date_comes_round_again(client: httpx2.Client) -> None:
    bill(client, merchant="Cherry", amount=85, cadence="monthly", due="2026-01-31")
    assert bills()["Cherry"].next == "2026-06-30"
    assert bills(date(2026, 7, 1))["Cherry"].next == "2026-07-31"


def test_an_account_added_by_hand(client: httpx2.Client) -> None:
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


def test_a_banks_account_keeps_its_balance(client: httpx2.Client) -> None:
    client.post("/api/money/sample")
    number = client.get("/api/money").json()["accounts"][0]["id"]
    assert client.patch(f"/api/money/accounts/{number}", json={"balance": 1}).status_code == 422
    assert client.delete(f"/api/money/accounts/{number}").status_code == 404


def test_the_last_so_many_days(client: httpx2.Client) -> None:
    items = [("2026-06-20", -1.0, "A"), ("2026-05-22", -2.0, "B")]
    items += [("2026-05-21", -4.0, "C"), ("2026-03-01", -8.0, "D")]
    fill(account("a", "Checking", 1, items))
    pretend(today=DAY)
    totals = [found(client, period=period).total for period in ("30d", "60d", "180d", "")]
    assert totals == [-3, -7, -15, -15]


def test_month_ends_are_handled() -> None:
    assert ask("month", "2026-01-31", 2)[0] == "2025-11-01"
    assert ask("month", "2028-02-01", 0)[1] == "2028-02-29"


# --- Investments ---

HELD = [
    ("VTI", "Vanguard Total Stock Market ETF", 10, 3000, 200),
    ("AAPL", "Apple Inc.", 4, 1000, None),
]


def quote(price: float, before: float, kind: str = "EQUITY") -> dict[str, Any]:
    return {
        "regularMarketPrice": price, "regularMarketPreviousClose": before, "quoteType": kind,
        "sector": "Technology" if kind == "EQUITY" else "", "currency": "USD",
    }  # fmt: skip


LIVE = {"VTI": quote(330, 300, "ETF"), "AAPL": quote(240, 250)}


def whole(live: bool = True, fresh: bool = False) -> Row:
    return ask("portfolio", live, fresh)


def test_portfolio_from_the_last_sync() -> None:
    fill(account("i", "Brokerage", 4500, holdings=HELD))
    p = whole(live=False)
    assert p.value == 4500  # with 500 of cash that isn't itemized
    assert [(x.symbol, x.value) for x in p.positions] == [("VTI", 3000), ("AAPL", 1000), ("", 500)]
    assert (p.gain, p.gain_rate) == (1000, 0.5)  # only what has a known cost
    assert p.cost_coverage == 0.75
    assert p.day_change is None and p.prices == "last sync"
    assert sum(x.weight for x in p.positions) == pytest.approx(1)


def test_portfolio_with_live_prices(outside: World) -> None:
    fill(account("i", "Brokerage", 4500, holdings=HELD))
    outside.yahoo.infos = LIVE
    p = whole()
    assert p.value == 3300 + 960 + 500  # the cash is still 500, not 500 less the price moves
    assert p.day_change == 300 - 40 and p.prices == "live"
    assert [s.name for s in p.by_sector] == ["Technology"]
    outside.yahoo.infos = {}  # a later failure keeps them
    assert whole(fresh=True).value == p.value


def test_live_prices_are_the_same_everywhere(outside: World) -> None:
    fill(account("c", "Checking", 1000), account("i", "Brokerage", 4500, holdings=HELD))
    outside.yahoo.infos = LIVE
    value = whole().value
    totals = ask("totals", True)
    assert (totals.invested, totals.net_worth) == (value, value + 1000)
    assert ask("net_worth_history", True)[-1].value == totals.net_worth
    invested = "SELECT sum(balance) FROM accounts WHERE type = 'investment'"
    assert query(invested, live=True) == [[value]]
    assert query("SELECT sum(value) FROM holdings", live=True) == [[3300 + 960]]
    # Without market data everything goes back to the bank's own numbers.
    assert ask("totals", False).invested == 4500
    assert query(invested) == [[4500]]
    with pytest.raises(Refused):
        query("SELECT * FROM live", live=True)


def test_the_same_symbol_in_two_accounts_is_one_position() -> None:
    fill(account("i", "Brokerage", 4000, holdings=HELD),
         account("r", "Roth IRA", 3000, holdings=[HELD[0]]))  # fmt: skip
    p = whole(live=False)
    top = p.positions[0]
    assert (top.symbol, top.value, top.shares, len(top.accounts)) == ("VTI", 6000, 20, 2)
    assert [(a.name, [(h.label, h.value) for h in a.holdings]) for a in p.by_account] == [
        ("Brokerage", [("VTI", 3000), ("AAPL", 1000)]),
        ("Roth IRA", [("VTI", 3000)]),
    ]


def prices(**series: list[float]) -> list[str]:
    """Closing prices for the days up to today, and the dates they are on."""
    count = len(series["SPY"])
    days = [(date.today() - timedelta(days=count - 1 - n)).isoformat() for n in range(count)]
    world.yahoo.closes = {s: list(zip(days, series[s], strict=True)) for s in series}
    return days


def held_since(day: str) -> None:
    sql("UPDATE held SET date = ?", day)


def test_performance_is_that_of_what_was_held_each_day() -> None:
    fill(account("i", "Brokerage", 4000, holdings=HELD))
    days = prices(VTI=[100, 110, 121, 121], AAPL=[100, 100, 100, 200], SPY=[100, 101, 102, 103])
    [[held]] = sql("SELECT id FROM accounts")
    sql("DELETE FROM held")
    for day, symbol, kind in (
        (days[0], "VTI", "etf"), (days[2], "VTI", "etf"), (days[2], "AAPL", "stock"),
    ):  # fmt: skip
        sql("INSERT INTO held VALUES (?, ?, ?, ?, 1000)", day, held, symbol, kind)
    done = ask("performance", None)
    assert done.since == days[0]
    # Two days of VTI alone, then one of both. What AAPL did before it was bought, and the
    # money that bought it, count for nothing.
    assert done.change == pytest.approx(1.1 * 1.1 * 1.5 - 1)
    assert done.benchmark_change == pytest.approx(0.03)
    assert [p.date for p in done.portfolio] == days and done.portfolio[0].value == 0


def test_the_assistant_can_chart_the_return() -> None:
    fill(account("i", "Brokerage", 3000, holdings=HELD[:1]))
    days = prices(VTI=[100, 110, 121], SPY=[100, 101, 102])
    held_since(days[-1])
    with pytest.raises(Refused, match="too short"):
        tool("get_return_history", market=True)
    held_since(days[0])
    drawn = tool("get_return_history", market=True)
    page = ask("performance", None)
    assert "the user 21.0%" in drawn.text and "19.0 percentage points apart" in drawn.text
    assert drawn.view["labels"] == days
    assert [s["values"] for s in drawn.view["series"]] == [
        [p.value for p in page.portfolio],
        [p.value for p in page.benchmark],
    ]
    with pytest.raises(Refused, match="YYYY-MM-DD"):
        tool("get_return_history", {"since": "January"}, market=True)
    assert "get_return_history" not in offered()


def test_risk_comes_from_the_record_once_it_is_long_enough() -> None:
    fill(account("i", "Brokerage", 3000, holdings=HELD[:1]))
    spy = [100.0]
    for n in range(20):
        spy.append(spy[-1] * (0.98 if n % 4 == 3 else 1.01))
    swings = [2 * (after / before - 1) for before, after in pairwise(spy)]
    vti = [100.0]  # moves twice as far as the market each day
    for swing in swings:
        vti.append(vti[-1] * (1 + swing))
    held_since(prices(VTI=vti, SPY=spy)[0])
    done = ask("performance", None)
    assert done.days == 20
    assert done.beta == pytest.approx(2)
    assert done.volatility == pytest.approx(stdev(swings) * 252**0.5)
    assert done.worst_drop == pytest.approx(0.96 - 1)
    short = ask("performance", 5)
    assert (short.volatility, short.beta) == (None, None)


def test_a_single_day_is_the_last_the_market_traded() -> None:
    fill(account("i", "Brokerage", 3000, holdings=HELD[:1]))
    days = prices(VTI=[100, 110, 121], SPY=[100, 101, 102])
    held_since(days[0])
    for later in range(4):  # the day itself, then a long weekend
        pretend(today=date.fromisoformat(days[-1]) + timedelta(days=later))
        done = ask("performance", 1)
        assert [p.date for p in done.portfolio] == days[-2:]
        assert done.change == pytest.approx(0.1)


def test_performance_starts_with_the_first_record() -> None:
    fill(account("i", "Brokerage", 4500, holdings=HELD))
    days = prices(VTI=[100, 90, 80], AAPL=[1, 2, 3], SPY=[100, 101, 102])
    held_since(days[-1])
    done = ask("performance", None)
    assert (done.since, len(done.portfolio), done.change) == (days[-1], 1, 0)


def test_a_sync_and_typed_holdings_are_put_on_record(client: httpx2.Client) -> None:
    fill(account("i", "Brokerage", 4500, holdings=HELD))
    assert sql("SELECT date, symbol, kind, value FROM held ORDER BY value") == [
        (DAY.isoformat(), "", "cash", 500),  # what the balance has beyond the holdings
        (DAY.isoformat(), "AAPL", "stock", 1000),
        (DAY.isoformat(), "VTI", "etf", 3000),
    ]
    client.post("/api/portfolio/holdings", json={"symbol": "BND", "shares": 2, "price": 70})
    today = date.today().isoformat()
    assert sql("SELECT value FROM held WHERE date = ? AND symbol = 'BND'", today) == [(140,)]


def ago(**since: float) -> str:
    return (datetime.now(UTC) - timedelta(**since)).isoformat()


def test_prices_are_only_fetched_after_the_market_was_open(outside: World) -> None:
    asked: list[dict[str, str]] = []
    answer = {"is_stale": False}

    def hours(arguments: dict[str, str]) -> dict[str, Any]:
        asked.append(arguments)
        return answer

    outside.hours = hours
    assert not ask("due", "America/New_York", "stock", ago(minutes=4))  # too soon to even ask
    assert asked == []
    old = ago(days=3)
    assert not ask("due", "America/New_York", "stock", old)
    assert not ask("due", "America/New_York", "stock", old)
    assert [a["exchange"] for a in asked] == ["XNYS"]  # the answer is kept for a while
    since = datetime.fromisoformat(old) - datetime.fromisoformat(asked[0]["timestamp"])
    assert timedelta(minutes=20) <= since < timedelta(minutes=21)  # for the last price to settle
    answer = {"is_stale": True}
    assert ask("due", "America/Toronto", "stock", old)
    assert ask("due", "", "crypto", ago(minutes=6))  # never closes


def test_prices_without_word_on_the_market_wait_a_quarter_hour() -> None:
    assert not ask("due", "America/New_York", "stock", ago(minutes=10))
    assert ask("due", "America/New_York", "stock", ago(minutes=20))
    assert ask("is_open", "America/New_York") is None


def test_a_symbol_without_a_price_is_left_alone_for_a_while(outside: World) -> None:
    ask("quotes", ["GONE"], False)
    ask("quotes", ["GONE"], False)
    assert outside.yahoo.asked == ["GONE"]


def test_typed_holdings(client: httpx2.Client) -> None:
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


def test_the_sample_data_works_and_goes_away(client: httpx2.Client) -> None:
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


def test_market_data_off_means_no_lookups(
    client: httpx2.Client, money: None, outside: World
) -> None:
    assert client.get("/api/portfolio").status_code == 200
    assert client.get("/api/portfolio/performance").status_code == 409
    assert outside.yahoo.asked == []


@pytest.mark.parametrize(
    ("given", "yahoo"), [("BRK.B", "BRK-B"), ("btc", "BTC-USD"), ("$aapl", "AAPL"), ("VTI", "VTI")]
)
def test_yahoo_symbols(given: str, yahoo: str) -> None:
    assert ask("yahoo_symbol", given, "") == yahoo


# --- When Yahoo has no answer ---

SCREENER = {
    "description": "Coca-Cola Company", "close": 100.0, "change": 25.0, "type": "stock",
    "typespecs": ["common"], "sector": "Consumer", "industry": "Beverages", "currency": "USD",
    "market_cap_basic": 4e11, "price_earnings_ttm": 27.5, "dividends_yield_current": 2.2,
    "beta_1_year": 0.4, "price_52_week_high": 110.0, "price_52_week_low": 70.0,
}  # fmt: skip


def elsewhere(url: str, **more: Any) -> Any:
    if "tradingview" in url:
        assert "NYSE:KO" in more["json"]["symbols"]["tickers"]
        row = {"s": "NYSE:KO", "d": [SCREENER[name] for name in more["json"]["columns"]]}
        return {"data": [row]}
    if url.endswith("/search"):
        coins = [
            {"id": "fake-bitcoin", "symbol": "BTC", "market_cap_rank": None},
            {"id": "bitcoin", "symbol": "BTC", "market_cap_rank": 1},
        ]
        return {"coins": coins}
    if url.endswith("/coins/markets"):
        return [{"name": "Bitcoin", "current_price": 50000, "price_change_24h": -1000}]
    assert url.endswith("/coins/bitcoin/market_chart")
    midnight = datetime.now(UTC).timestamp() // 86400 * 86400
    days = [(midnight - 86400) * 1000, midnight * 1000]
    return {"prices": [[days[0], 48000.0], [days[1], 50000.0]]}


@pytest.fixture
def backups(outside: World) -> None:
    outside.prices = elsewhere


def test_prices_come_from_elsewhere_when_yahoo_has_none(backups: None) -> None:
    given = ask("quotes", ["KO", "BTC-USD", "RY.TO"], False)
    assert {s: (q.price, q.previous_close, q.source) for s, q in given.items()} == {
        "KO": (100, 80, "TradingView"),
        "BTC-USD": (50000, 51000, "CoinGecko"),
    }
    assert sql("SELECT source FROM quotes WHERE symbol = 'KO'") == [("TradingView",)]


def test_what_yahoo_knew_before_is_kept(outside: World, backups: None) -> None:
    outside.yahoo.infos = {"KO": quote(90, 89)}
    before = ask("quotes", ["KO"], False)["KO"]
    assert before.source == "Yahoo Finance"  # nobody else is asked while it answers
    outside.yahoo.infos = {}
    after = ask("quotes", ["KO"], True)["KO"]
    assert (after.price, after.source) == (100, "TradingView")
    assert (after.name, after.sector, after.zone) == (before.name, before.sector, before.zone)


def test_past_prices_of_a_coin(backups: None) -> None:
    assert ask("history", ["BTC-USD"], 1827) == {}  # further back than it goes
    points = ask("history", ["BTC-USD"], 92)["BTC-USD"]
    assert [price for _, price in points] == [48000, 50000]
    assert ask("history", ["KO"], 92) == {}


def test_details_of_a_holding(client: httpx2.Client, outside: World, backups: None) -> None:
    assert client.get("/api/portfolio/details", params={"symbol": "KO"}).status_code == 409
    change(market_data=True)
    outside.yahoo.infos = {
        "VTI": {"quoteType": "ETF", "longName": "Total Market", "netExpenseRatio": 0.03,
                "yield": 0.011, "totalAssets": 5e11, "fiftyTwoWeekLow": 200},
        "OLD": {"quoteType": "EQUITY", "trailingPE": float("nan"), "marketCap": 1e9,
                "earningsTimestampStart": 1000000000, "dividendYield": 2.5},
        "FRAC": {"quoteType": "EQUITY", "dividendYield": 0.02, "dividendRate": 1.0,
                 "currentPrice": 50.0, "currency": "USD"},
        "PENCE": {"quoteType": "EQUITY", "dividendYield": 4.0, "dividendRate": 1.0,
                  "currentPrice": 2500.0, "currency": "GBp"},
    }  # fmt: skip

    def facts(symbol: str) -> dict[str, Any]:
        known = client.get("/api/portfolio/details", params={"symbol": symbol}).json()
        return {"source": known["source"], **{f["name"]: f["value"] for f in known["facts"]}}

    assert facts("VTI") == {
        "source": "Yahoo Finance", "Yearly fee": 0.03, "Yield": pytest.approx(1.1),
        "Fund size": 5e11, "52-week low": 200,
    }  # fmt: skip
    # What isn't known is left out, and so is an earnings date that has passed.
    assert facts("OLD") == {"source": "Yahoo Finance", "Market value": 1e9, "Dividend yield": 2.5}
    assert facts("FRAC")["Dividend yield"] == 2.0 and facts("PENCE")["Dividend yield"] == 4.0
    assert facts("KO")["source"] == "TradingView" and facts("KO")["Beta"] == 0.4
    assert client.get("/api/portfolio/details", params={"symbol": "RY.TO"}).status_code == 404
    text = tool("get_details", {"symbols": "VTI, RY.TO"}).text
    assert "Yearly fee: 0.03%" in text and "$500.00 billion" in text and "Not found: RY.TO" in text


BANK: dict[str, Any] = {
    "quoteType": "EQUITY", "sector": "Financial Services", "longName": "Some Bank",
    "currentPrice": 100.0, "bookValue": 60.0, "payoutRatio": 0.8, "returnOnEquity": 0.15,
    "trailingEps": 9.0, "forwardEps": 10.0, "trailingPE": 11.1, "forwardPE": 10.0,
    "priceToBook": 1.67, "fullExchangeName": "TXSE", "targetMeanPrice": 120.0,
}  # fmt: skip


COMPANIES: dict[str, dict[str, Any]] = {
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


@pytest.fixture
def companies(outside: World, backups: None) -> None:
    outside.yahoo.infos = COMPANIES


@pytest.mark.parametrize("written", ["BNK, P1", '["BNK", "P1"]', ["BNK", "P1"], "(BNK) 'P1' BNK"])
def test_symbols_however_they_are_written(companies: None, written: Any) -> None:
    text = tool("get_details", {"symbols": written}).text
    assert "BNK Some Bank" in text and "P1 Some Bank" in text and "Not found" not in text


def test_no_company_is_left_out_without_a_word(companies: None) -> None:
    asked = {"symbols": "P1, P2, P3, P4, P5, P6"}
    text = tool("get_details", asked).text
    assert all(f"\nP{n} Some Bank" in text for n in range(1, 7)) and "Exchange: TXSE" in text
    assert "P/E, next 12 months: without P1 12.00, with it 11.50" in text
    assert "Return on equity: without P1 15.00%, with it 15.00%" in text
    many = {"symbols": " ".join(f"A{n}" for n in range(11))}
    for name in ("get_details", "get_quote", "get_price_history"):
        with pytest.raises(Refused, match="That is 11 symbols"):
            tool(name, many)


def test_a_bank_is_valued_by_its_returns(companies: None) -> None:
    asked = {
        "symbol": "BNK", "discount_rate": "9%", "long_growth": 3,
        "return_on_equity": "10, 15, 18", "peers": "P1, P2, P3, RY.TO, BNK",
    }  # fmt: skip
    with pytest.raises(Refused, match="return_on_equity is missing"):
        tool("value_company", {**asked, "return_on_equity": ""})
    done = tool("value_company", asked)
    assert done.view is not None
    worth = {row[0]: (row[2], row[3]) for row in done.view["rows"]}
    # 15% earned with 80% paid out grows by 3% for good: 60 * (15% - 3%) / (9% - 3%).
    assert worth["Middle case"] == (120.0, 20.0)
    assert (
        worth["If its return stays as it is"] == (120.0, 20.0)
        and "It earns 15.0% on its equity now" in done.text
    )
    assert worth["Low case"][0] < 120 < worth["High case"][0]
    # The peers average 10 times next year's 10, 12 times last year's 9 and 3 times the book's 60.
    assert worth["P/E, next 12 months"] == (100.0, 0.0)
    assert worth["P/E, last 12 months"] == (108.0, 8.0)
    assert worth["Price to book"] == (180.0, 80.0)
    assert "Peers: P1, P2, P3. Not found: RY.TO." in done.text and "$120.00, +20.0%" in done.text


def test_other_companies_are_valued_by_their_cash(companies: None) -> None:
    asked = {"symbol": "MAKE", "discount_rate": 8, "long_growth": 3, "growth": 3}
    done = tool("value_company", asked)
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
        with pytest.raises(Refused, match=problem):
            tool("value_company", {**asked, "symbol": symbol, **more})


ENDS = ["2025-12-31", "2024-12-31"]


def table(ends: list[str], **rows: list[float]) -> pandas.DataFrame:
    named = {name.replace("_", " "): values for name, values in rows.items()}
    return pandas.DataFrame.from_dict(named, orient="index", columns=pandas.to_datetime(ends))


def test_a_banks_statements_have_its_income_and_buybacks(outside: World, companies: None) -> None:
    ends, empty = [*ENDS, "2021-12-31"], float("nan")
    income = {"Operating_Revenue": [2.2e9, 2.0e9, empty],
              "Net_Interest_Income": [1.7e9, 1.6e9, empty]}  # fmt: skip
    outside.yahoo.tables = {
        "income_stmt": table(ends, **income),
        "balance_sheet": table(ends, Stockholders_Equity=[4.5e9, 3.9e9, empty]),
        "cashflow": table(ends, Repurchase_Of_Capital_Stock=[-1.5e8, -6e7, empty]),
    }
    text = tool("get_financials", {"symbol": "BNK"}).text
    assert "period ending | 2025-12-31 | 2024-12-31\n" in text  # 2021 has nothing
    assert "has no more than these 2 periods" in text
    assert "Operating Revenue | 2,200M | 2,000M" in text and "Net Interest Income | 1,700M" in text
    assert "Repurchase Of Capital Stock | -150M | -60M" in text
    outside.yahoo.tables["income_stmt"] = table(ends, **income, Total_Revenue=[2.4e9, 2.1e9, empty])
    text = tool("get_financials", {"symbol": "BNK"}).text
    assert "Total Revenue | 2,400M" in text and "Operating Revenue" not in text


def test_this_weeks_events(outside: World) -> None:
    with pytest.raises(Refused, match="didn't answer"):
        tool("get_economic_events")
    outside.events = [
        {"title": "CPI m/m", "country": "CAD", "date": "2026-06-22T08:30:00-04:00",
         "impact": "High", "forecast": "0.3%", "previous": "0.1%"},
        {"title": "Small talk", "country": "USD", "date": "2026-06-22T09:00:00-04:00",
         "impact": "Low", "forecast": "", "previous": ""},
    ]  # fmt: skip
    text = tool("get_economic_events", {"currency": "cad"}).text
    assert "CPI m/m" in text and "0.3%" in text and "Small talk" not in text
    with pytest.raises(Refused, match="CAD, USD"):
        tool("get_economic_events", {"currency": "EUR"})


def test_types_come_from_what_a_holding_is(outside: World) -> None:
    outside.yahoo.infos = {
        "MMFXX": {"quoteType": "MONEYMARKET", "regularMarketPrice": 1.0},
        "BILLS": {"quoteType": "ETF", "category": "Ultrashort Bond", "regularMarketPrice": 100.0},
        "INDEX": {"quoteType": "MUTUALFUND", "regularMarketPrice": 50.0},
        "PENNY": {"quoteType": "EQUITY", "regularMarketPrice": 1.0},
    }
    holdings = [
        ("QSWEEP", "Bank Deposit Sweep Account", 250.5, 250.5, None),
        ("MMFXX", "Reserves", 100, None, None),
        ("BILLS", "Short Bills", 2, 200, 99),
        ("INDEX", "Whole Market", 1, 50, 40),
        ("PENNY", "Penny Inc.", 30, 30, 2),
    ]
    ask("quotes", ["PENNY"], False)  # it was held before, at another price
    fill(account("inv", "Brokerage", 630.5, holdings=holdings))
    p = whole()
    # One that came without a price isn't counted twice.
    assert ask("current_accounts", True, True)[0].balance == p.value == 630.5
    assert {s.name: s.value for s in p.by_kind} == {
        "Cash and equivalents": 550.5, "Mutual funds": 50, "Stocks": 30,
    }  # fmt: skip
    gains = {x.symbol or x.name: x.gain for x in p.positions}
    assert gains == {"Cash": None, "BILLS": 2, "INDEX": 10, "PENNY": -30}


def test_growth_over_a_year_before(outside: World) -> None:
    outside.yahoo.infos["GROW"] = {
        "quoteType": "EQUITY", "trailingPE": 9.0, "revenueGrowth": 0.5, "earningsGrowth": -0.2,
        "mostRecentQuarter": 1790726400,
    }  # fmt: skip
    outside.yahoo.tables["income_stmt"] = table(
        ENDS, Operating_Revenue=[120.0, 100.0], Net_Income=[5.0, -3.0]
    )
    growth = ask("details", "GROW").growth
    assert (growth.quarter, growth.year) == ("2026-09-30", "2025-12-31")
    # From a loss to a profit has no percentage.
    assert [(r.name, r.quarter, r.year) for r in growth.rows] == [
        ("Revenue", 0.5, pytest.approx(0.2)), ("Earnings per share", -0.2, None),
    ]  # fmt: skip


def test_prices_are_told_to_the_model(outside: World, money: None) -> None:
    days = prices(VTI=[100, 110, 121], SPY=[100, 101, 102])
    outside.yahoo.infos = LIVE
    assert "330" in tool("get_quote", {"symbols": "VTI, GONE"}, market=True).text
    history = tool("get_price_history", {"symbols": "VTI, SPY", "period": "3m"}, market=True)
    assert history.view["labels"] == days and "21.0%" in history.text
    with pytest.raises(Refused, match="GONE"):
        tool("get_quote", {"symbols": "GONE"}, market=True)
