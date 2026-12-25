# SPDX-License-Identifier: AGPL-3.0-or-later
"""Made-up accounts for trying the app without connecting a bank. Nothing is downloaded, and
connecting a real bank removes all of it."""

import random
import sqlite3
from datetime import date, timedelta

from marmalade.money import accounts
from marmalade.money.insights import month_start, set_budget
from marmalade.money.simplefin import RemoteAccount, RemoteHolding, RemoteTransaction

THANKS = "PAYMENT THANK YOU"
BANK, CARD, BROKER = "Sample Bank", "Sample Card", "Sample Brokerage"


def _monthly(first: date, day: int) -> date:
    return first + timedelta(days=day - 1)


def build(today: date) -> list[RemoteAccount]:
    pick = random.Random(7)  # the same every time
    checking: list[RemoteTransaction] = []
    savings: list[RemoteTransaction] = []
    card: list[RemoteTransaction] = []
    loan: list[RemoteTransaction] = []

    def add(where: list[RemoteTransaction], day: date, amount: float, text: str) -> None:
        if day <= today:
            where.append(RemoteTransaction(f"s{len(where)}", day.isoformat(), amount, text, False))

    start = month_start(today, 12)
    for back in range(12, -1, -1):
        first = month_start(today, back)
        add(checking, _monthly(first, 1), -1650.00, "MAPLE COURT APARTMENTS RENT")
        add(checking, _monthly(first, 9), -round(pick.uniform(78, 128), 2), "CITY POWER & ELECTRIC")
        add(checking, _monthly(first, 12), -64.99, "XFINITY INTERNET")
        add(checking, _monthly(first, 18), -118.40, "GEICO INSURANCE")
        add(checking, _monthly(first, 20), -400.00, "ONLINE TRANSFER TO SAVINGS")
        add(savings, _monthly(first, 20), 400.00, "ONLINE TRANSFER FROM CHECKING")
        add(checking, _monthly(first, 22), -500.00, "SAMPLE BROKERAGE TRANSFER")
        add(checking, _monthly(first, 15), -215.00, "STUDENT LOAN PAYMENT")
        add(loan, _monthly(first, 15), 215.00, "PAYMENT RECEIVED")
        add(savings, _monthly(first, 28), round(pick.uniform(38, 44), 2), "INTEREST PAID")
        add(card, _monthly(first, 5), -(17.99 if back == 0 else 15.49), "NETFLIX.COM")
        add(card, _monthly(first, 7), -11.99, "SPOTIFY USA")
        add(card, _monthly(first, 3), -39.00, "PLANET FITNESS MEMBERSHIP")
    day = start + timedelta(days=(4 - start.weekday()) % 7)
    while day <= today:
        add(checking, day, 2412.36, "ACME CORP PAYROLL DIRECT DEP")
        day += timedelta(days=14)

    groceries = ["TRADER JOE'S #512", "WHOLE FOODS MKT 10233", "KROGER #0417", "ALDI 68012"]
    dining = ["CHIPOTLE 1842", "SQ *BLUE BOTTLE COFFEE", "TST* NOODLE KITCHEN", "STARBUCKS 04411",
              "DOORDASH*THAI GARDEN", "SWEETGREEN 55"]  # fmt: skip
    shops = ["AMAZON.COM*2K4LT91", "TARGET 00021", "UNIQLO USA", "BEST BUY 1108", "IKEA 211"]
    moving = ["SHELL OIL 57442", "UBER *TRIP", "METRO TRANSIT FARE"]
    fun = ["AMC THEATRES 0221", "STEAM PURCHASE", "TICKETMASTER"]
    day = start
    while day <= today:
        if day.weekday() in (1, 5):
            add(card, day, -round(pick.uniform(38, 112), 2), pick.choice(groceries))
        if pick.random() < 0.42:
            add(card, day, -round(pick.uniform(6, 46), 2), pick.choice(dining))
        if pick.random() < 0.13:
            add(card, day, -round(pick.uniform(14, 160), 2), pick.choice(shops))
        if pick.random() < 0.17:
            add(card, day, -round(pick.uniform(4, 52), 2), pick.choice(moving))
        if pick.random() < 0.04:
            add(card, day, -round(pick.uniform(12, 85), 2), pick.choice(fun))
        if pick.random() < 0.02:
            add(card, day, -round(pick.uniform(8, 60), 2), "CVS PHARMACY 7721")
        day += timedelta(days=1)
    trip = month_start(today, 5) + timedelta(days=11)
    add(card, trip, -412.80, "DELTA AIR LINES 00623")
    add(card, trip + timedelta(days=20), -538.14, "MARRIOTT DENVER")
    add(card, month_start(today, 2) + timedelta(days=16), 64.50, "AMAZON.COM*REFUND")

    # The card is paid off each month with what was charged the month before.
    for back in range(11, -1, -1):
        first = month_start(today, back)
        before = month_start(today, back + 1)
        charged = [t for t in card if before.isoformat() <= t.date < first.isoformat()]
        due = -sum(t.amount for t in charged if t.description != THANKS)
        when = _monthly(first, 10)
        if when <= today:
            add(checking, when, -round(due, 2), "SAMPLE CARD AUTOPAY PAYMENT")
            add(card, when, round(due, 2), THANKS)

    def balance(opening: float, items: list[RemoteTransaction]) -> float:
        return round(opening + sum(t.amount for t in items), 2)

    stamp = today.isoformat()
    account = RemoteAccount
    taxable = [
        RemoteHolding("VTI", "Vanguard Total Stock Market ETF", 62.0, 62.0 * 338.20, 241.75),
        RemoteHolding("AAPL", "Apple Inc.", 24.0, 24.0 * 271.40, 168.90),
        RemoteHolding("NVDA", "NVIDIA Corporation", 40.0, 40.0 * 184.60, 61.20),
        RemoteHolding("COST", "Costco Wholesale Corporation", 5.0, 5.0 * 884.50, 712.00),
        RemoteHolding("DIS", "The Walt Disney Company", 30.0, 30.0 * 108.75, 121.30),
        RemoteHolding("SPAXX", "Fidelity Government Money Market", 1284.55, 1284.55, None),
    ]
    roth = [
        RemoteHolding("VTI", "Vanguard Total Stock Market ETF", 21.5, 21.5 * 338.20, 262.10),
        RemoteHolding("VXUS", "Vanguard Total International Stock ETF", 88.0, 88.0 * 76.10, 60.45),
        RemoteHolding("BND", "Vanguard Total Bond Market ETF", 70.0, 70.0 * 74.30, 76.85),
    ]
    return [
        account("s-check", BANK, "Checking ••4821", "USD", balance(5200, checking), None, stamp,
                checking),
        account("s-save", BANK, "High-Yield Savings ••9034", "USD", balance(11800, savings), None,
                stamp, savings),
        account("s-card", CARD, "Rewards Credit Card ••1177", "USD", balance(-640, card), None,
                stamp, card),
        account("s-loan", BANK, "Student Loan", "USD", balance(-17350, loan), None, stamp, loan),
        account("s-tax", BROKER, "Individual Brokerage", "USD",
                round(sum(h.value or 0 for h in taxable), 2), None, stamp, [], taxable),
        account("s-roth", BROKER, "Roth IRA", "USD", round(sum(h.value or 0 for h in roth), 2),
                None, stamp, [], roth),
    ]  # fmt: skip


def load(conn: sqlite3.Connection) -> None:
    today = accounts.today()
    connection_id = accounts.add_connection(conn, "sample")
    accounts.save(conn, connection_id, build(today), today)
    accounts.mark_transfers(conn)
    with conn:
        # As if the sample holdings had been watched for a year, so there is a chart to see.
        accounts.remember_holdings(conn, month_start(today, 12))
        conn.execute(
            "UPDATE connections SET last_sync = ? WHERE id = ?",
            (accounts.now().isoformat(timespec="seconds"), connection_id),
        )
    for category, monthly in {"Dining": 350, "Groceries": 650, "Shopping": 300}.items():
        set_budget(conn, category, monthly)
