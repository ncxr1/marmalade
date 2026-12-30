# SPDX-License-Identifier: AGPL-3.0-or-later
"""Files from a bank, all made up."""

from datetime import date, timedelta
from typing import Any
from urllib.parse import quote

import httpx2
import pytest

from tests.engine import ask, sql

HEAD = "OFXHEADER:100\r\nDATA:OFXSGML\r\nVERSION:102\r\nENCODING:USASCII\r\nCHARSET:1252\r\n\r\n"
DAY = date(2026, 3, 20)


def ofx(
    items: list[tuple[str, str, str, str]], balance: str = "1500.25", day: str = "20260320"
) -> bytes:
    """A checking account the way older files have it, with values that aren't closed."""
    rows = "".join(
        f"<STMTTRN>\r\n<TRNTYPE>DEBIT\r\n<DTPOSTED>{when}120000[-5:EST]\r\n<TRNAMT>{amount}\r\n"
        f"<FITID>{number}\r\n<NAME>{name}\r\n<MEMO>\r\n</STMTTRN>\r\n"
        for number, when, amount, name in items
    )
    return (
        HEAD
        + "<OFX><SIGNONMSGSRSV1><SONRS><STATUS><CODE>0<SEVERITY>INFO</STATUS><FI><ORG>Birch Bank"
        "<FID>1</FI></SONRS></SIGNONMSGSRSV1><BANKMSGSRSV1><STMTTRNRS><STMTRS><CURDEF>USD"
        "<BANKACCTFROM><BANKID>011<ACCTID>000111222<ACCTTYPE>CHECKING</BANKACCTFROM>"
        f"<BANKTRANLIST><DTSTART>20260301<DTEND>20260320\r\n{rows}</BANKTRANLIST>"
        f"<LEDGERBAL><BALAMT>{balance}<DTASOF>{day}</LEDGERBAL></STMTRS></STMTTRNRS></BANKMSGSRSV1></OFX>"
    ).encode("cp1252")


FIRST = [
    ("1", "20260302", "-42.10", "KROGER #12"),
    ("2", "20260305", "-4.50", "CAF\xc9 &amp; CO"),
    ("3", "20260305", "-4.50", "CAF\xc9 &amp; CO"),
    ("4", "20260306", "2000.00", "ACME PAYROLL"),
]


def send(client: httpx2.Client, name: str, data: bytes | str) -> httpx2.Response:
    body = data.encode() if isinstance(data, str) else data
    return client.post("/api/money/imports", content=body, headers={"X-File-Name": quote(name)})


def opened(client: httpx2.Client, name: str, data: bytes | str) -> dict[str, Any]:
    reply = send(client, name, data)
    assert reply.status_code == 200, reply.text
    return reply.json()


def keep(client: httpx2.Client, file: dict[str, Any], *accounts: dict[str, Any]) -> dict[str, Any]:
    reply = client.post(f"/api/money/imports/{file['id']}/save", json={"accounts": accounts})
    assert reply.status_code == 200, reply.text
    return reply.json()


def held(client: httpx2.Client) -> list[dict[str, Any]]:
    return client.get("/api/money").json()["accounts"]


def paid(client: httpx2.Client) -> list[tuple[str, str, float]]:
    items = client.get("/api/money/transactions").json()["items"]
    return sorted((t["date"], t["description"], t["amount"]) for t in items)


NEW = {"account": 0, "name": "Everyday", "kind": "cash"}


def test_an_ofx_file_becomes_an_account(client: httpx2.Client) -> None:
    file = opened(client, "a.qfx", ofx(FIRST))
    [one] = file["accounts"]
    assert (one["name"], one["kind"], one["count"]) == ("Checking 1222", "cash", 4)
    assert (one["from"], one["to"]) == ("2026-03-02", "2026-03-06")
    assert (one["balance"], one["balance_date"], one["account"]) == (1500.25, "2026-03-20", 0)
    assert keep(client, file, NEW) == {"added": 4, "known": 0, "accounts": 1}
    [account] = held(client)
    assert (account["name"], account["institution"], account["balance"]) == (
        "Everyday",
        "Birch Bank",
        1500.25,
    )
    assert (account["by_file"], account["by_hand"], account["balance_date"]) == (
        True,
        False,
        "2026-03-20",
    )
    assert paid(client) == [
        ("2026-03-02", "KROGER #12", -42.1),
        ("2026-03-05", "CAFÉ & CO", -4.5),
        ("2026-03-05", "CAFÉ & CO", -4.5),
        ("2026-03-06", "ACME PAYROLL", 2000),
    ]
    assert "000111222" not in str(sql("SELECT * FROM imported") + sql("SELECT * FROM accounts"))
    # A file is saved once.
    again = client.post(f"/api/money/imports/{file['id']}/save", json={"accounts": [NEW]})
    assert again.status_code == 409


def test_files_that_overlap_add_only_what_is_new(client: httpx2.Client) -> None:
    keep(client, opened(client, "a.ofx", ofx(FIRST)), NEW)
    account = held(client)[0]["id"]
    later = ofx([*FIRST[2:], ("5", "20260325", "-4.50", "CAF\xc9 &amp; CO")], "1495.75", "20260325")
    file = opened(client, "b.ofx", later)
    [one] = file["accounts"]
    assert one["account"] == account  # it knows the account again
    [target] = one["targets"]
    assert (target["fresh"], target["balance"]) == (1, 1495.75)
    assert keep(client, file, {"account": account}) == {"added": 1, "known": 2, "accounts": 1}
    assert len(paid(client)) == 5 and held(client)[0]["balance"] == 1495.75
    # An older file adds what came before, and leaves the newer balance.
    older = ofx([("0", "20260201", "-9.00", "SHELL"), FIRST[0]], "1.00", "20260302")
    assert keep(client, opened(client, "c.ofx", older), {"account": account})["added"] == 1
    assert held(client)[0]["balance"] == 1495.75


def test_a_bank_that_changes_its_numbers_brings_nothing_twice(client: httpx2.Client) -> None:
    keep(client, opened(client, "a.ofx", ofx(FIRST)), NEW)
    other = [(f"x{number}", when, amount, name) for number, when, amount, name in FIRST]
    file = opened(client, "a.ofx", ofx(other))
    assert keep(client, file, {"account": held(client)[0]["id"]})["added"] == 0


def test_one_number_for_several_payments(client: httpx2.Client) -> None:
    items = [
        ("7", "20260302", "-1.00", "ASH"),
        ("7", "20260303", "-2.00", "ELM"),
        ("7", "20260303", "-2.00", "ELM"),
    ]
    file = opened(client, "a.ofx", ofx(items))
    assert keep(client, file, NEW)["added"] == 2  # the last one is in the file twice


def bank(items: list[tuple[str, str, float, str, bool]]) -> dict[str, Any]:
    return {
        "id": "s", "institution": "Birch", "name": "Checking", "currency": "USD", "balance": 900.0,
        "available": None, "balance_date": DAY, "transactions": items, "holdings": [],
    }  # fmt: skip


def test_older_history_goes_into_a_connected_account(client: httpx2.Client) -> None:
    ask(
        "save",
        [
            bank(
                [
                    ("t1", "2026-03-04", -42.1, "Kroger", False),
                    ("t2", "2026-03-06", 2000.0, "Payroll", False),
                ]
            )
        ],
        DAY,
    )
    account = held(client)[0]["id"]
    file = opened(client, "a.ofx", ofx(FIRST))
    [target] = file["accounts"][0]["targets"]
    # The bank wrote two of them another way, one two days off. The balance stays the bank's.
    assert (target["id"], target["fresh"], target["balance"]) == (account, 2, None)
    assert keep(client, file, {"account": account}) == {"added": 2, "known": 2, "accounts": 1}
    assert held(client)[0]["balance"] == 900
    # When the bank then sends one that came with the file, it isn't there twice, and keeps
    # the category the user chose.
    [[number]] = sql("SELECT min(id) FROM transactions WHERE description LIKE 'CAF%'")
    client.patch(
        f"/api/money/transactions/{number}",
        json={"category": "Gifts and donations", "every": False},
    )
    ask("save", [bank([("t3", "2026-03-06", -4.5, "Cafe", False)])], DAY)
    assert len(paid(client)) == 4
    assert sql("SELECT category FROM transactions WHERE source_id = 't3'") == [
        ("Gifts and donations",)
    ]


def test_a_card_and_investments(client: httpx2.Client) -> None:
    text = """<?xml version="1.0"?><?OFX OFXHEADER="200" VERSION="211"?><OFX>
<CREDITCARDMSGSRSV1><CCSTMTTRNRS><CCSTMTRS><CURDEF>USD</CURDEF><CCACCTFROM><ACCTID>4000111122223333</ACCTID>
</CCACCTFROM><BANKTRANLIST><STMTTRN><TRNTYPE>DEBIT</TRNTYPE><DTPOSTED>20260301</DTPOSTED><TRNAMT>-20,50</TRNAMT>
<FITID>a</FITID><NAME>SHELL</NAME></STMTTRN></BANKTRANLIST><LEDGERBAL><BALAMT>-20.50</BALAMT>
<DTASOF>20260302</DTASOF></LEDGERBAL></CCSTMTRS></CCSTMTTRNRS></CREDITCARDMSGSRSV1>
<INVSTMTMSGSRSV1><INVSTMTTRNRS><INVSTMTRS><DTASOF>20260302</DTASOF><CURDEF>USD</CURDEF>
<INVACCTFROM><BROKERID>elm</BROKERID><ACCTID>99887766</ACCTID></INVACCTFROM><INVTRANLIST>
<BUYSTOCK><INVBUY><INVTRAN><FITID>b</FITID><DTTRADE>20260227</DTTRADE></INVTRAN><SECID><UNIQUEID>111</UNIQUEID>
</SECID><UNITS>2</UNITS><UNITPRICE>50</UNITPRICE><TOTAL>-100.00</TOTAL></INVBUY></BUYSTOCK>
<INCOME><INVTRAN><FITID>c</FITID><DTTRADE>20260228</DTTRADE></INVTRAN><SECID><UNIQUEID>111</UNIQUEID></SECID>
<INCOMETYPE>DIV</INCOMETYPE><TOTAL>3.00</TOTAL></INCOME></INVTRANLIST><INVPOSLIST><POSSTOCK><INVPOS><SECID>
<UNIQUEID>111</UNIQUEID></SECID><UNITS>2</UNITS><UNITPRICE>60</UNITPRICE><MKTVAL>120</MKTVAL></INVPOS></POSSTOCK>
</INVPOSLIST><INVBAL><AVAILCASH>30</AVAILCASH><MARGINBALANCE>0</MARGINBALANCE></INVBAL>
</INVSTMTRS></INVSTMTTRNRS>
</INVSTMTMSGSRSV1><SECLISTMSGSRSV1><SECLIST><STOCKINFO><SECINFO>
<SECID><UNIQUEID>111</UNIQUEID></SECID>
<SECNAME>Zebra Works</SECNAME><TICKER>ZZZ</TICKER></SECINFO></STOCKINFO></SECLIST>
</SECLISTMSGSRSV1></OFX>"""
    file = opened(client, "all.ofx", text)
    card, broker = file["accounts"]
    assert (card["name"], card["kind"], card["balance"]) == ("Card 3333", "credit", -20.5)
    assert (broker["kind"], broker["balance"], broker["holdings"], broker["count"]) == (
        "investment",
        150,
        1,
        2,
    )
    made = keep(
        client, file, {"skip": True}, {"account": 0, "name": "Broker", "kind": "investment"}
    )
    assert made == {"added": 2, "known": 0, "accounts": 1}
    positions = client.get("/api/portfolio").json()["portfolio"]["positions"]
    assert [(p["symbol"], p["value"]) for p in positions] == [("ZZZ", 120), ("", 30)]
    assert ("2026-02-28", "Dividend ZZZ", 3) in paid(client)


def rows(client: httpx2.Client, text: str) -> tuple[dict[str, Any], list[tuple[str, str, float]]]:
    file = opened(client, "bank.csv", text)
    sample = file["accounts"][0]["sample"]
    return file, [(s["date"], s["text"], s["amount"]) for s in sample]


@pytest.mark.parametrize(
    ("text", "found", "balance"),
    [
        (  # money out is negative, and the newest is first
            "Details,Posting Date,Description,Amount,Type,Balance,Check or Slip #\n"
            'DEBIT,03/13/2026,"ELM, INC",-20.00,ACH_DEBIT,1180.00,,\n'
            "CREDIT,03/12/2026,PAYROLL,1000.00,ACH_CREDIT,1200.00,,\n"
            "DEBIT,03/11/2026,ASH,-50.00,DEBIT_CARD,200.00,,\n",
            [("2026-03-13", "ELM, INC", -20), ("2026-03-12", "PAYROLL", 1000),
             ("2026-03-11", "ASH", -50)],
            1180,
        ),
        (  # a card, where money out is a plain number
            "Date,Description,Card Member,Account #,Amount\n"
            "03/13/2026,ASH,A PERSON,-41001,12.00\n03/14/2026,ELM,A PERSON,-41001,\"1,030.50\"\n"
            "03/15/2026,PAYMENT THANK YOU,A PERSON,-41001,-500.00\n",
            [("2026-03-13", "ASH", -12), ("2026-03-14", "ELM", -1030.5),
             ("2026-03-15", "PAYMENT THANK YOU", 500)],
            None,
        ),
        (  # two columns
            "Transaction Date,Posted Date,Card No.,Description,Category,Debit,Credit\n"
            "2026-03-13,2026-03-14,1234,ASH,Food,12.00,\n2026-03-20,2026-03-21,1234,REFUND,Food,,5.00\n",
            [("2026-03-14", "ASH", -12), ("2026-03-21", "REFUND", 5)],
            None,
        ),
        (  # a column with the way it went
            "Account Number,Transaction Description,Transaction Date,"
            "Transaction Type,Transaction Amount,Balance\n"
            "1234,ASH,03/13/26,Debit,12.00,88.00\n1234,GIFT,03/12/26,Credit,50.00,100.00\n",
            [("2026-03-13", "ASH", -12), ("2026-03-12", "GIFT", 50)],
            88,
        ),
        (  # European, with lines above the head and a balance that only its movement gives away
            "Konto;DE00\n\nBuchungstag;Text;Betrag;Saldo\n13.03.2026;Esche;-12,50;1.087,50\n"
            "14.03.2026;Ulme;-87,50;1.000,00\n15.03.2026;Lohn;2.000,00;3.000,00\n",
            [("2026-03-13", "Esche", -12.5), ("2026-03-14", "Ulme", -87.5),
             ("2026-03-15", "Lohn", 2000)],
            3000,
        ),
        (  # without a head
            "03/13/2026,-12.00,*,,ASH\n03/12/2026,-7.00,*,,ELM\n",
            [("2026-03-13", "ASH", -12), ("2026-03-12", "ELM", -7)],
            None,
        ),
    ],
)  # fmt: skip
def test_columns_are_found(
    client: httpx2.Client, text: str, found: list[tuple[str, str, float]], balance: float | None
) -> None:
    file, sample = rows(client, text)
    assert sample == found, file["columns"]
    assert file["accounts"][0]["balance"] == balance


def test_columns_can_be_chosen_and_are_remembered(client: httpx2.Client) -> None:
    text = "When,Who,Note,Sum\n03/04/2026,Ash,one,12.00\n05/04/2026,Elm,two,8.00\nTotal,,,20.00\n"
    file, sample = rows(client, text)
    assert file["columns"]["unsure"] and file["left"] == 1
    columns = file["columns"] | {"text": 2, "flipped": False, "day_first": True}
    url = f"/api/money/imports/{file['id']}/look"
    seen = client.post(url, json={"columns": columns}).json()
    assert [(s["date"], s["text"], s["amount"]) for s in seen["accounts"][0]["sample"]] == [
        ("2026-04-03", "one", 12),
        ("2026-04-05", "two", 8),
    ]
    refused = client.post(f"/api/money/imports/{file['id']}/save", json={"accounts": [NEW]})
    assert refused.status_code == 422  # nothing says what the balance is
    assert held(client) == []
    keep(client, file, NEW | {"balance": 100})
    # The next one from there is read the same way, and its payments change the balance.
    soon = (date.today() + timedelta(days=1)).strftime("%d/%m/%Y")
    more = f"When,Who,Note,Sum\n05/04/2026,Elm,two,8.00\n{soon},Fir,three,30.00\n"
    file, sample = rows(client, more)
    [target] = file["accounts"][0]["targets"]
    assert sample[0] == ("2026-04-05", "two", 8)
    assert (file["accounts"][0]["account"], target["fresh"], target["balance"]) == (
        target["id"],
        1,
        130,
    )
    keep(client, file, {"account": target["id"]})
    assert held(client)[0]["balance"] == 130


def test_an_imported_account_can_be_changed_and_deleted(client: httpx2.Client) -> None:
    keep(client, opened(client, "a.ofx", ofx(FIRST)), NEW)
    url = f"/api/money/accounts/{held(client)[0]['id']}"
    assert client.patch(url, json={"balance": 12.5, "name": "Bills"}).status_code == 200
    assert client.patch(url, json={"balance": 13.5}).status_code == 200
    [account] = held(client)
    assert (account["name"], account["balance"]) == ("Bills", 13.5)
    client.patch(url, json={"owed": True})
    assert held(client)[0]["balance"] == -13.5
    assert client.delete(url).status_code == 204
    assert held(client) == [] and sql("SELECT count(*) FROM imported") == [(0,)]


def test_real_files_take_the_place_of_the_sample(client: httpx2.Client, money: None) -> None:
    file = opened(client, "a.ofx", ofx(FIRST))
    assert file["accounts"][0]["targets"] == []
    keep(client, file, NEW)
    assert [a["name"] for a in held(client)] == ["Everyday"]


@pytest.mark.parametrize(
    ("name", "data", "said"),
    [
        ("a.pdf", b"%PDF\x00\x01", "isn't a bank file"),
        ("a.csv", b"Name,Age\nAsh,12\n", "no payments with a date"),
        ("a.ofx", b"OFXHEADER:100\n<OFX></OFX>", "no accounts"),
        ("a.ofx", b"", "isn't a bank file"),
    ],
)
def test_what_is_no_bank_file(client: httpx2.Client, name: str, data: bytes, said: str) -> None:
    reply = send(client, name, data)
    assert reply.status_code == 422 and said in reply.json()["detail"]
