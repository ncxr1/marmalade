# SPDX-License-Identifier: AGPL-3.0-or-later
"""The SimpleFIN client (https://www.simplefin.org/protocol.html): read-only bank data.

A setup token is traded once for an access address that carries its own credentials. That
address is a secret: it lives in the keyring and never appears in an error, a log or the API.
"""

import base64
import binascii
import re
import time
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal, InvalidOperation
from typing import Any, cast
from urllib.parse import unquote, urlsplit, urlunsplit

import httpx2

HOST = "simplefin.org"
AGENT = "Marmalade"
WINDOW = timedelta(days=45)  # what SimpleFIN recommends; 90 is the most it allows
OVERLAP = timedelta(days=7)  # banks post late, so each sync looks back over the last days
FIRST_WINDOWS = 8  # about a year, if the bank has it
DAILY_REQUESTS = 20  # SimpleFIN expects 24 or fewer
SHORTEST_GAP = timedelta(minutes=5)

_transport: httpx2.BaseTransport | None = None  # tests put a fake server here


class SimpleFinError(Exception):
    """Something went wrong. The message is meant for the user and holds no secrets."""


MOVED = SimpleFinError(
    "SimpleFIN has moved to a new address and this one no longer works. Make a new token on "
    "their website and connect with it."
)


@dataclass
class RemoteTransaction:
    source_id: str
    date: str
    amount: float
    description: str
    pending: bool


@dataclass
class RemoteHolding:
    symbol: str
    name: str
    shares: float
    value: float | None
    cost_per_share: float | None


@dataclass
class RemoteAccount:
    source_id: str
    institution: str
    name: str
    currency: str
    balance: float
    available: float | None
    balance_date: str
    transactions: list[RemoteTransaction] = field(default_factory=list[RemoteTransaction])
    holdings: list[RemoteHolding] = field(default_factory=list[RemoteHolding])


@dataclass
class Answer:
    accounts: list[RemoteAccount]
    notices: list[str]


def clean(text: object, limit: int = 200) -> str:
    """Text from outside, safe to show: one line, no control characters, no credentials."""
    line = " ".join("".join(c if c.isprintable() else " " for c in str(text or "")).split())
    line = re.sub(r"[A-Za-z][A-Za-z0-9+.\-]*://[^/\s@]*@", "", line)
    return line[:limit]


def _trusted(url: str) -> bool:
    parts = urlsplit(url)
    host = (parts.hostname or "").lower()
    return parts.scheme == "https" and (host == HOST or host.endswith("." + HOST))


def claim_url(token: str) -> str:
    """The address inside a setup token."""
    bad = SimpleFinError("That isn't a SimpleFIN setup token. Copy the whole token and try again.")
    squeezed = "".join(token.split()).rstrip("=")
    try:
        padded = squeezed + "=" * (-len(squeezed) % 4)
        url = base64.b64decode(padded.replace("-", "+").replace("_", "/"), validate=True).decode()
    except (binascii.Error, ValueError) as error:
        raise bad from error
    url = url.strip()
    if "/claim/" not in url:
        raise bad
    if not _trusted(url) or "@" in urlsplit(url).netloc:
        raise SimpleFinError("That token doesn't point to SimpleFIN, so it was not used.")
    return url


def _client() -> httpx2.Client:
    return httpx2.Client(
        timeout=httpx2.Timeout(60, connect=15),
        follow_redirects=False,
        headers={"User-Agent": AGENT},
        transport=_transport,
    )


def _network_problem(error: httpx2.HTTPError) -> SimpleFinError:
    what = (
        "took too long to answer"
        if isinstance(error, httpx2.TimeoutException)
        else ("could not be reached")
    )
    return SimpleFinError(f"SimpleFIN {what}. Check your internet connection and try again.")


def claim(token: str) -> str:
    """Trade a setup token for the access address. A token works once."""
    url = claim_url(token)
    try:
        with _client() as client:
            response = client.post(url, headers={"Content-Length": "0"})
    except httpx2.HTTPError as error:
        raise _network_problem(error) from None
    if response.is_redirect:
        raise MOVED
    if response.status_code == 403:
        raise SimpleFinError(
            "This token was already used or doesn't exist. If you didn't use it yourself, someone "
            "else may have: turn it off on the SimpleFIN website and make a new one."
        )
    if response.status_code != 200:
        raise SimpleFinError(f"SimpleFIN refused the token (error {response.status_code}).")
    access = response.text.strip()
    parts = urlsplit(access)
    if not _trusted(access) or not parts.username or parts.password is None:
        raise SimpleFinError("SimpleFIN sent back something unexpected. Try a new token.")
    return access


def _get(access: str, params: dict[str, str]) -> dict[str, Any]:
    parts = urlsplit(access)
    if not _trusted(access) or not parts.username:
        raise SimpleFinError("The saved SimpleFIN connection is damaged. Connect again.")
    host = parts.hostname or ""
    netloc = f"{host}:{parts.port}" if parts.port else host
    url = urlunsplit((parts.scheme, netloc, parts.path.rstrip("/") + "/accounts", "", ""))
    login = (unquote(parts.username), unquote(parts.password or ""))
    try:
        with _client() as client:
            response = client.get(url, params=params, auth=login)
    except httpx2.HTTPError as error:
        raise _network_problem(error) from None
    if response.is_redirect:
        raise MOVED
    if response.status_code == 402:
        raise SimpleFinError("Your SimpleFIN subscription needs a payment before it will sync.")
    if response.status_code in (401, 403):
        raise SimpleFinError(
            "SimpleFIN no longer accepts this connection. Disconnect, then connect with a new "
            "token."
        )
    if response.status_code != 200:
        raise SimpleFinError(f"SimpleFIN had a problem (error {response.status_code}).")
    try:
        body = response.json()
    except ValueError:
        body = None
    if not isinstance(body, dict):
        raise SimpleFinError("SimpleFIN sent back something that can't be read.")
    return cast(dict[str, Any], body)


def _amount(value: object) -> float | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        number = Decimal(str(value).replace(",", "").strip())
    except InvalidOperation:
        return None
    return float(number) if number.is_finite() else None


def _day(value: object) -> str | None:
    seconds = _amount(value)
    if not seconds or seconds < 0:
        return None
    try:
        return datetime.fromtimestamp(seconds, UTC).date().isoformat()
    except (OverflowError, OSError, ValueError):
        return None


def mask(name: str) -> str:
    """Account numbers inside a name are cut to their last four digits."""
    return re.sub(r"\d{5,}", lambda m: "••" + m[0][-4:], name)


def _objects(value: object) -> Iterable[dict[str, Any]]:
    items = cast(list[object], value) if isinstance(value, list) else []
    return (cast(dict[str, Any], item) for item in items if isinstance(item, dict))


CASH_SYMBOLS = {"US DOLLAR", "US DOLLARS", "USD", "CASH", "$", "CUR:USD"}
MONEY_FUNDS = {"SPAXX", "FDRXX", "FZFXX", "SWVXX", "VMFXX", "CORE"}


def is_cash(symbol: str, name: str) -> bool:
    return (
        symbol.upper() in CASH_SYMBOLS | MONEY_FUNDS
        or name.upper() in CASH_SYMBOLS
        or "money market" in name.lower()
    )


def cost_per_share(
    shares: float, value: float | None, basis: float | None, bought_at: float | None
) -> float | None:
    """What one share cost. Brokerages send the basis either for the whole position or per share
    and SimpleFIN passes it on as is, so it is read whichever way is plausible at today's price."""
    basis = basis if basis and basis > 0 else None
    bought_at = bought_at if bought_at and bought_at > 0 else None
    if basis is None:
        return bought_at
    whole, each = basis / shares, basis
    if bought_at:
        return bought_at
    if not value or value <= 0:
        return whole
    price = value / shares

    def plausible(cost: float) -> bool:
        return price / 5 <= cost <= price * 5

    return each if plausible(each) and not plausible(whole) else whole


def _holding(raw: dict[str, Any]) -> RemoteHolding | None:
    symbol = clean(raw.get("symbol"), 20).upper()
    name = clean(raw.get("description"), 80) or symbol
    shares = next(
        (n for key in ("shares", "quantity", "units") if (n := _amount(raw.get(key)))), None
    )
    value = _amount(raw.get("market_value"))
    if not name or not shares or shares <= 0:
        return None
    if is_cash(symbol, name):
        return RemoteHolding(symbol or "CASH", name, shares, value or shares, None)
    basis = _amount(raw.get("cost_basis"))
    return RemoteHolding(
        symbol, name, shares, value,
        cost_per_share(shares, value, basis, _amount(raw.get("purchase_price"))),
    )  # fmt: skip


def _transaction(raw: dict[str, Any], today: str) -> RemoteTransaction | None:
    amount = _amount(raw.get("amount"))
    source_id = str(raw.get("id") or "")
    if amount is None or not source_id:
        return None
    pending = bool(raw.get("pending"))
    # Days are read in UTC, as banks send them, so in the evening one can be tomorrow here.
    day = min(_day(raw.get("posted")) or _day(raw.get("transacted_at")) or today, today)
    text = clean(raw.get("description")) or clean(raw.get("payee")) or "No description"
    return RemoteTransaction(source_id, day, amount, text, pending)


def read(body: dict[str, Any], today: date) -> Answer:
    """Turn an answer, in version 1 or 2 of the protocol, into accounts and notices."""
    names = {
        str(c.get("conn_id")): clean(c.get("org_name") or c.get("name") or c.get("org_url"), 60)
        for c in _objects(body.get("connections"))
    }
    accounts: list[RemoteAccount] = []
    for raw in _objects(body.get("accounts")):
        balance, source_id = _amount(raw.get("balance")), str(raw.get("id") or "")
        if balance is None or not source_id:
            continue
        org: Any = raw.get("org")
        old = clean(org.get("name") or org.get("domain"), 60) if isinstance(org, dict) else ""  # pyright: ignore[reportUnknownMemberType, reportUnknownArgumentType]
        currency = clean(raw.get("currency"), 60) or "USD"
        moves = (_transaction(t, today.isoformat()) for t in _objects(raw.get("transactions")))
        held = (_holding(h) for h in _objects(raw.get("holdings")))
        accounts.append(
            RemoteAccount(
                source_id=source_id,
                institution=names.get(str(raw.get("conn_id"))) or old or "Bank",
                name=mask(clean(raw.get("name"), 80)) or "Account",
                currency=currency.upper() if len(currency) == 3 else currency,
                balance=balance,
                available=_amount(raw.get("available-balance")),
                balance_date=min(_day(raw.get("balance-date")) or "9", today.isoformat()),
                transactions=[t for t in moves if t],
                holdings=[h for h in held if h],
            )
        )
    notices = [clean(e.get("msg")) for e in _objects(body.get("errlist"))]
    errors = body.get("errors")
    if not notices and isinstance(errors, list):
        notices = [clean(e) for e in cast(list[object], errors)]
    return Answer(accounts, [n for n in dict.fromkeys(notices) if n])


def fetch(access: str, since: date | None, today: date) -> tuple[Answer, int]:
    """Everything since a day, or as far back as the bank goes the first time. Returns the
    answer and how many requests it took."""
    tomorrow = datetime(today.year, today.month, today.day, tzinfo=UTC) + timedelta(days=1)
    merged: dict[str, RemoteAccount] = {}
    notices: list[str] = []
    requests = empty = 0
    end = tomorrow
    oldest = (
        datetime(since.year, since.month, since.day, tzinfo=UTC)
        if since
        else tomorrow - WINDOW * FIRST_WINDOWS
    )
    while end > oldest and requests < FIRST_WINDOWS + 1:
        start = max(oldest, end - WINDOW)
        params = {
            "version": "2",
            "pending": "1",
            "start-date": str(int(start.timestamp())),
            "end-date": str(int(end.timestamp())),
        }
        try:
            answer = read(_get(access, params), today)
        except SimpleFinError:
            if not merged:
                raise
            break  # the newest part arrived; older history can come with a later sync
        requests += 1
        found = 0
        for account in answer.accounts:
            found += len(account.transactions)
            if account.source_id in merged:
                known = {t.source_id for t in merged[account.source_id].transactions}
                merged[account.source_id].transactions += [
                    t for t in account.transactions if t.source_id not in known
                ]
            else:
                merged[account.source_id] = account
        if requests == 1:
            notices = answer.notices  # about now; older windows only repeat them or complain
        empty = 0 if found else empty + 1
        if empty == 2 and since is None:
            break  # the bank has nothing older
        end = start
        if end > oldest:
            time.sleep(0.2)
    return Answer(list(merged.values()), notices), requests
