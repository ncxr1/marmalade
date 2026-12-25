# SPDX-License-Identifier: AGPL-3.0-or-later
"""What the model is told before a conversation."""

import sqlite3
from datetime import date

from marmalade.money.accounts import connection, list_accounts
from marmalade.money.categories import CATEGORIES
from marmalade.money.insights import oldest_day
from marmalade.plan import Abilities, away
from marmalade.settings import Settings
from marmalade.tools import SCHEMA_TEXT

LENGTHS = {
    "short": "Keep answers short: a few sentences unless more is asked for.",
    "normal": "Answer directly first, then add only what helps.",
    "detailed": "Answer directly first, then explain your reasoning and the details fully.",
}
CHAT = "You are Marmalade, a helpful assistant."
HOME = "You run privately on the user's own computer."
NO_LOOKUP = (
    "You can't see the user's accounts or the internet in this chat. If they ask about their own "
    "money, tell them to turn on Finance below the message box."
)
FINANCE = """You are Marmalade, a careful personal finance assistant. You can look things up in \
the user's own accounts with tools.

Rules:
- Get every figure from a tool or from what the user wrote. Never guess or recall one.
- Do arithmetic with calculate, not in your head.
- Pick the tool that answers the question directly. Use query_data only when none does.
- If a tool gives an error, fix the call. If the data isn't there, say so plainly.
- Say which period and accounts a figure covers. This month is not over, so call it "so far".
- Charts and tables from tools are already on the user's screen. Don't repeat them as text.
- Explain choices and their trade-offs. Don't tell the user which security to buy or sell."""
PLACES = {
    "money": "The user is on their Money page: balances, spending, budgets and bills.",
    "portfolio": "The user is on their Portfolio page: investments, allocation, gains and risk.",
}


def _data_line(conn: sqlite3.Connection) -> str:
    accounts = list_accounts(conn, hidden=False)
    if not accounts:
        return "No accounts are connected yet, so there is nothing to look up about the user."
    names = ", ".join(f"{a.name} ({a.kind})" for a in accounts[:20])
    link, oldest = connection(conn), oldest_day(conn)
    line = f"Accounts: {names}."
    if oldest:
        line += f" Transactions go back to {oldest.isoformat()}."
    if link and link.kind == "sample":
        line += " This is made-up sample data, not the user's real money."
    return line


def system_prompt(
    conn: sqlite3.Connection,
    mode: str,
    place: str,
    settings: Settings,
    abilities: Abilities,
    today: date,
) -> str:
    finance = mode == "finance" and abilities.tools
    parts = [FINANCE if finance else CHAT, LENGTHS[settings.reply_length]]
    if not away(settings):
        parts.insert(1, HOME)
    parts.append(f"Today is {today:%A}, {today.isoformat()}.")
    if finance:
        parts += [_data_line(conn), SCHEMA_TEXT, f"Categories: {', '.join(CATEGORIES)}."]
        if not abilities.market_data:
            parts.append(
                "Market data is off, so you can't look up current prices or companies. If that is "
                "needed, say it can be turned on in Settings, Finance."
            )
        if place in PLACES:
            parts.append(PLACES[place])
    else:
        parts.append(NO_LOOKUP)
    if settings.instructions.strip():
        parts.append(f"The user's own instructions:\n{settings.instructions.strip()}")
    return "\n\n".join(parts)
