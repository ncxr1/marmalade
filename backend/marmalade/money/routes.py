# SPDX-License-Identifier: AGPL-3.0-or-later
"""The API behind the Money and Portfolio pages."""

from contextlib import closing
from typing import Any

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from marmalade import settings
from marmalade.db import connect
from marmalade.money import accounts, insights, market, portfolio, sample
from marmalade.money.categories import CATEGORIES
from marmalade.money.simplefin import SimpleFinError
from marmalade.money.worth import current_accounts

router = APIRouter(prefix="/api")


class Overview(BaseModel):
    connection: accounts.Connection | None
    totals: insights.Totals
    accounts: list[accounts.Account]
    months: list[insights.Month]
    pace: insights.Pace
    cash: list[insights.Point]
    net_worth: list[insights.Point]
    recurring: list[insights.Recurring]
    budgets: list[insights.Budget]
    notices: list[insights.Notice]
    categories: list[str]
    history_from: str | None


@router.get("/money")
def overview() -> Overview:
    live = settings.load().market_data
    with closing(connect()) as conn:
        oldest = insights.oldest_day(conn)
        return Overview(
            connection=accounts.connection(conn),
            totals=insights.totals(conn, live),
            accounts=current_accounts(conn, live),
            months=insights.months(conn, 13),
            pace=insights.pace(conn),
            cash=insights.cash_history(conn),
            net_worth=insights.net_worth_history(conn, live),
            recurring=insights.recurring(conn),
            budgets=insights.budgets(conn),
            notices=insights.notices(conn),
            categories=CATEGORIES,
            history_from=oldest.isoformat() if oldest else None,
        )


@router.get("/money/transactions")
def transactions(
    search: str = "",
    category: str = "",
    account: int | None = None,
    period: str = "",
    offset: int = 0,
    limit: int = 100,
) -> insights.TransactionPage:
    with closing(connect()) as conn:
        return insights.transactions(
            conn, search, category, account, period, max(0, offset), max(1, min(limit, 5000))
        )


class CategoryChange(BaseModel):
    category: str
    every: bool = False  # every transaction from this merchant, now and later


@router.patch("/money/transactions/{transaction_id}")
def change_transaction(transaction_id: int, body: CategoryChange) -> dict[str, int]:
    if body.category not in CATEGORIES:
        raise HTTPException(422, "No such category")
    with closing(connect()) as conn:
        changed = accounts.set_category(conn, transaction_id, body.category, body.every)
    if changed is None:
        raise HTTPException(404, "No such transaction")
    return {"changed": changed}


@router.post("/money/accounts", status_code=201)
def add_account(body: accounts.NewAccount) -> dict[str, int]:
    with closing(connect()) as conn:
        currency = insights.main_currency(accounts.list_accounts(conn))
        return {"id": accounts.add_account(conn, body, currency)}


@router.patch("/money/accounts/{account_id}")
def change_account(account_id: int, body: accounts.AccountChange) -> dict[str, bool]:
    with closing(connect()) as conn:
        try:
            found = accounts.change_account(conn, account_id, body)
        except accounts.AccountError as error:
            raise HTTPException(422, str(error)) from error
    if not found:
        raise HTTPException(404, "No such account")
    return {"changed": True}


@router.delete("/money/accounts/{account_id}", status_code=204)
def remove_account(account_id: int) -> None:
    with closing(connect()) as conn:
        if not accounts.remove_account(conn, account_id):
            raise HTTPException(404, "No such account added by hand")


@router.put("/money/bills")
def change_bill(body: insights.BillChange) -> dict[str, bool]:
    with closing(connect()) as conn:
        try:
            insights.set_bill(conn, body)
        except insights.BillError as error:
            raise HTTPException(422, str(error)) from error
    return {"changed": True}


@router.get("/money/payees")
def payees() -> list[insights.Payee]:
    with closing(connect()) as conn:
        return insights.payees(conn)


class BudgetChange(BaseModel):
    category: str
    monthly: float | None = Field(default=None, ge=0, le=1e9)


@router.put("/money/budgets")
def change_budget(body: BudgetChange) -> dict[str, bool]:
    if body.category not in CATEGORIES:
        raise HTTPException(422, "No such category")
    with closing(connect()) as conn:
        insights.set_budget(conn, body.category, body.monthly)
    return {"changed": True}


class SetupToken(BaseModel):
    token: str = Field(min_length=1, max_length=4000)


@router.post("/money/connect")
def connect_bank(body: SetupToken) -> accounts.Connection:
    """Use a setup token, then bring everything in. If only the first sync fails, the bank stays
    connected and the problem is on the connection."""
    try:
        accounts.connect_bank(body.token)
    except SimpleFinError as error:
        raise HTTPException(400, str(error)) from error
    try:
        return accounts.sync(first=True)
    except SimpleFinError:
        with closing(connect()) as conn:
            found = accounts.connection(conn)
        assert found is not None
        return found


@router.post("/money/sync")
def sync() -> accounts.Connection:
    try:
        return accounts.sync()
    except SimpleFinError as error:
        raise HTTPException(409, str(error)) from error


@router.delete("/money/connection", status_code=204)
def disconnect() -> None:
    accounts.disconnect()


@router.post("/money/sample", status_code=201)
def load_sample() -> dict[str, bool]:
    with closing(connect()) as conn:
        if accounts.connection_row(conn) is not None:
            raise HTTPException(409, "There are already accounts here.")
        sample.load(conn)
    return {"loaded": True}


@router.get("/portfolio")
def read_portfolio(refresh: bool = False) -> dict[str, Any]:
    live = settings.load().market_data
    with closing(connect()) as conn:
        found = portfolio.portfolio(conn, live, refresh)
        typed = portfolio.typed_holdings(conn)
        link = accounts.connection(conn)
    return {"portfolio": found, "typed": typed, "market_data": live, "connection": link}


def _market_symbol(symbol: str, kind: str) -> str:
    if not settings.load().market_data:
        raise HTTPException(409, "Market data is off.")
    return market.yahoo_symbol(symbol, kind)


@router.get("/portfolio/details")
def holding_details(symbol: str, kind: str = "") -> market.Details:
    """What a holding is, for the window that opens when it is clicked."""
    try:
        return market.details(_market_symbol(symbol, kind))
    except market.MarketError as error:
        raise HTTPException(404, str(error)) from error


@router.get("/portfolio/prices")
def holding_prices(symbol: str, kind: str = "", period: str = "1y") -> list[insights.Point]:
    """Past closing prices of one holding."""
    if period not in market.RANGES:
        raise HTTPException(422, "No such period")
    wanted = _market_symbol(symbol, kind)
    with closing(connect()) as conn:
        found = market.history(conn, [wanted], market.RANGES[period])
    return [insights.Point(date=day, value=close) for day, close in found.get(wanted, [])]


@router.get("/portfolio/performance")
def portfolio_performance(period: str = "all") -> portfolio.Performance | None:
    if not settings.load().market_data:
        raise HTTPException(409, "Market data is off.")
    if period != "all" and period not in portfolio.PERIODS:
        raise HTTPException(422, "No such period")
    with closing(connect()) as conn:
        return portfolio.performance(conn, portfolio.PERIODS.get(period))


@router.post("/portfolio/holdings", status_code=201)
def add_holding(body: portfolio.TypedHolding) -> dict[str, int]:
    with closing(connect()) as conn:
        try:
            return {"id": portfolio.add_holding(conn, body, settings.load().market_data)}
        except portfolio.HoldingError as error:
            raise HTTPException(422, str(error)) from error


@router.delete("/portfolio/holdings/{holding_id}", status_code=204)
def remove_holding(holding_id: int) -> None:
    with closing(connect()) as conn:
        if not portfolio.remove_holding(conn, holding_id):
            raise HTTPException(404, "No such holding")
