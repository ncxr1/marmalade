# SPDX-License-Identifier: AGPL-3.0-or-later
"""The finance harness: the tools, the loop around the model and the check on figures."""

import json
from contextlib import closing
from datetime import date
from typing import Any

import pytest
from fastapi.testclient import TestClient

from marmalade import figures, sandbox, settings, tools
from marmalade.agent import find_tool, fit, tokens
from marmalade.calc import CalcError, calculate
from marmalade.db import connect
from marmalade.money import insights, sample
from marmalade.plan import Abilities
from marmalade.wire import Delta, ToolPart
from tests.conftest import Script
from tests.test_chat import read_events

ABLE = Abilities(
    thinking=False, tools=True, market_data=False, code_tool=False, auto_sync=False, context=8192
)
SETUP = tools.Setup(ABLE)


@pytest.fixture
def money() -> None:
    with closing(connect()) as conn:
        sample.load(conn)


def call(name: str, **args: Any) -> list[Delta]:
    raw = json.dumps(args)
    return [
        Delta(tools=[ToolPart(0, "x", name, raw[:5])]),
        Delta(tools=[ToolPart(0, "", "", raw[5:])]),
    ]


def ask(client: TestClient, text: str = "How am I doing?", mode: str = "finance") -> Any:
    chat = client.post("/api/conversations", json={"mode": mode}).json()["id"]
    response = client.post(f"/api/conversations/{chat}/messages", json={"content": text})
    events = [e for e in read_events(response.text) if e[0] != "status"]
    return events, client.get(f"/api/conversations/{chat}").json()["messages"]


# --- SQL ---


def test_sql_matches_the_screen(money: None, client: TestClient) -> None:
    _, rows, _ = tools.query("SELECT month, sum(spent), sum(income) FROM transactions GROUP BY 1")
    screen = client.get("/api/money").json()["months"]
    found = {r[0]: (round(r[1], 2), round(r[2], 2)) for r in rows}
    assert found == {m["month"]: (m["spending"], m["income"]) for m in screen}


@pytest.mark.parametrize(
    "sql",
    [
        "DELETE FROM transactions",
        "UPDATE main.accounts SET balance = 1",
        "INSERT INTO budgets VALUES ('x', 1)",
        "DROP TABLE messages",
        "SELECT * FROM messages",
        "SELECT * FROM main.transactions",
        "SELECT * FROM main.connections",
        "SELECT (SELECT content FROM messages) FROM accounts",
        "SELECT * FROM sqlite_master",
        "PRAGMA key",
        "PRAGMA user_version = 9",
        "ATTACH DATABASE '/tmp/x.db' AS x",
        "SELECT load_extension('x')",
        "SELECT 1; DELETE FROM accounts",
        "CREATE TABLE x (y)",
        "VACUUM INTO '/tmp/copy.db'",
        "",
    ],
)
def test_sql_can_only_read_the_money_tables(money: None, sql: str) -> None:
    before = tools.query("SELECT count(*) FROM transactions")[1]
    with pytest.raises(tools.ToolError):
        tools.query(sql)
    assert tools.query("SELECT count(*) FROM transactions")[1] == before


def test_sql_leaves_out_hidden_accounts(money: None, client: TestClient) -> None:
    card = next(a for a in client.get("/api/money").json()["accounts"] if a["kind"] == "credit")
    client.patch(f"/api/money/accounts/{card['id']}", json={"hidden": True})
    assert tools.query("SELECT count(*) FROM transactions WHERE account LIKE '%Card%'")[1] == [[0]]


def test_a_slow_query_is_stopped(money: None, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(tools, "QUERY_SECONDS", 0.1)
    with pytest.raises(tools.ToolError, match="too long"):
        tools.query(
            "WITH RECURSIVE n(i) AS (SELECT 1 UNION ALL SELECT i + 1 FROM n) SELECT sum(i) FROM n"
        )


# --- Tools ---


def test_every_tool_answers_on_the_sample_data(money: None) -> None:
    for name in ("get_overview", "get_spending", "get_recurring", "get_portfolio"):
        result = tools.available(ABLE)[name].run({}, SETUP)
        assert len(result.text) > 80 and result.view


def test_without_accounts_the_tools_say_so() -> None:
    with pytest.raises(tools.ToolError, match="no accounts"):
        tools.available(ABLE)["get_overview"].run({}, SETUP)


def test_a_chart_is_drawn_from_the_rows(money: None) -> None:
    chart = tools.available(ABLE)["show_chart"]
    sql = (
        "SELECT month, category, sum(spent) FROM transactions "
        "WHERE category IN ('Dining', 'Groceries') GROUP BY 1, 2"
    )
    view = chart.run({"sql": sql, "kind": "line", "title": "Food"}, SETUP).view
    assert view and [s["name"] for s in view["series"]] == ["Dining", "Groceries"]
    assert len(view["labels"]) == 13 and view["unit"] == "money"
    with pytest.raises(tools.ToolError, match="number"):
        chart.run({"sql": "SELECT name, type FROM accounts", "kind": "bar", "title": "x"}, SETUP)


def test_tools_follow_the_settings() -> None:
    assert "get_quote" not in tools.available(ABLE)
    more = ABLE.model_copy(update={"market_data": True, "code_tool": True})
    assert {"get_quote", "run_python"} <= set(tools.available(more))
    unable = ABLE.model_copy(update={"tools": False})  # it is told to write its calls instead
    assert tools.available(unable) == tools.available(ABLE)


@pytest.mark.skipif(not sandbox.available(), reason="needs the sealed Python")
def test_python_runs_in_a_sandbox() -> None:
    assert sandbox.run_python("print(sum(range(5)))").output == "10"
    assert not sandbox.run_python("open('/home/x', 'w')").ok
    assert not sandbox.run_python("import urllib.request as u; u.urlopen('http://1.1.1.1')").ok
    for escape in ("open('/lib/x', 'w')", "open('/lib/../../etc/passwd')", "import os; os.fork()"):
        assert not sandbox.run_python(escape).ok
    endless = sandbox.run_python("while True: pass", timeout=0.5)
    assert (endless.ok, endless.reason) == (False, "timed out")
    assert not sandbox.run_python("import time; time.sleep(60)", timeout=0.5).ok
    assert sandbox.run_python("while True: print('x' * 9999)").reason == "printed too much"
    assert sandbox.run_python("x = 'x' * (1 << 30)").reason == "used too much memory"


# --- The loop ---


def test_a_question_is_looked_up_then_answered(
    client: TestClient, script: Script, money: None
) -> None:
    seen = script(
        [
            [Delta(content="Let me check."), *call("get_spending", months=1, category="Dining")],
            [Delta(content="You spent a lot.")],
        ]
    )
    events, messages = ask(client)
    assert [name for name, _ in events] == ["delta", "aside", "step", "step", "delta", "done"]
    assert events[2][1]["label"] == "Adding up Dining by month"
    reply = messages[1]
    assert reply["content"] == "You spent a lot."
    assert reply["reasoning"] == "Let me check."
    assert reply["steps"][0]["ok"] and reply["steps"][0]["view"]["type"] == "chart"
    assert [m["role"] for m in seen[1].messages] == ["system", "user", "assistant", "tool"]
    own: set[str] = {"run_python"} if sandbox.available() else set()
    assert {t["function"]["name"] for t in seen[0].tools} == set(tools.available(ABLE)) | own


def test_a_follow_up_still_has_the_earlier_results(
    client: TestClient, script: Script, money: None
) -> None:
    seen = script([call("get_overview"), [Delta(content="Fine.")], [Delta(content="Still fine.")]])
    chat = client.post("/api/conversations", json={"mode": "finance"}).json()["id"]
    for text in ("How am I?", "Sure?"):
        client.post(f"/api/conversations/{chat}/messages", json={"content": text})
    roles = [m["role"] for m in seen[2].messages]
    assert roles == ["system", "user", "assistant", "tool", "assistant", "user"]


def test_mistakes_go_back_to_the_model(client: TestClient, script: Script, money: None) -> None:
    script(
        [
            [Delta(tools=[ToolPart(0, "a", "query_data", '{"sql": ')])],
            call("query_data", sql="SELECT nope FROM accounts"),
            call("GetOverview"),
            call("get_overview"),
            [Delta(content="Done.")],
        ]
    )
    _, messages = ask(client)
    steps = messages[1]["steps"]
    assert [s["ok"] for s in steps] == [False, False, True, False]
    assert "valid JSON" in steps[0]["result"]
    assert "no such column" in steps[1]["result"]
    assert steps[2]["name"] == "get_overview"
    assert "already did" in steps[3]["result"]
    assert messages[1]["content"] == "Done."


def test_the_loop_ends(client: TestClient, script: Script, money: None) -> None:
    settings.change({"tool_rounds": 2})
    seen = script(
        [call("calculate", expression=f"{n}+1") for n in range(2)] + [[Delta(content="Three.")]]
    )
    _, messages = ask(client)
    assert [r.may_call for r in seen] == [True, True, False]
    assert messages[1]["content"] == "Three."


def test_a_model_that_goes_quiet_is_asked_once_more(
    client: TestClient, script: Script, money: None
) -> None:
    seen = script([call("get_overview"), [], [Delta(content="Here it is.")]])
    _, messages = ask(client)
    assert messages[1]["content"] == "Here it is."
    assert seen[2].may_call is False


def test_figures_that_were_not_looked_up_are_named(
    client: TestClient, script: Script, money: None
) -> None:
    seen = script(
        [
            call("calculate", expression="1200 * 1.5"),
            [Delta(content="That is $1,800.00, or about 73% more than the $950 you had.")],
            [Delta(content="That is $1,800.00, or about 73% more than the $950 you had.")],
        ]
    )
    events, messages = ask(client, "What is 1,200 and a half more?")
    assert messages[1]["figures"] == {"checked": 3, "missing": ["73%", "$950"], "links": []}
    assert dict(events)["figures"]["missing"] == ["73%", "$950"]
    # It got one chance to put the amount right.
    assert "has these amounts: $950." in seen[2].messages[-1]["content"] and len(seen) == 3


def test_a_number_the_model_typed_itself_was_not_looked_up(
    client: TestClient, script: Script, money: None
) -> None:
    answer = [Delta(content="My target is $155, which is 18.9% above $130.33.")]
    script([call("calculate", expression="(155 - 130.33) / 130.33 * 100"), answer, answer])
    _, messages = ask(client, "The price is $130.33. What is your target?")
    assert messages[1]["figures"]["missing"] == ["$155"]


def test_an_amount_that_gets_looked_up_after_all_is_fine(
    client: TestClient, script: Script, money: None
) -> None:
    seen = script(
        [
            call("calculate", expression="100 * 2"),
            [Delta(content="It is $200, or $2,350 with tax.")],
            call("calculate", expression="200 * 13"),
            [Delta(content="It is $200, or $2,600 with tax.")],
        ]
    )
    _, messages = ask(client, "What is it?")
    assert messages[1]["content"].endswith("$2,600 with tax.") and len(seen) == 4
    assert messages[1]["figures"]["missing"] == []


def test_amounts_given_without_looking_are_sent_back(
    client: TestClient, script: Script, money: None
) -> None:
    seen = script(
        [
            [Delta(content="You spent $1,150.39 on food.")],
            call("get_spending", months=2),
            [Delta(content="Here it is.")],
        ]
    )
    events, messages = ask(client, "What did I spend on food last month?")
    assert [name for name, _ in events] == ["delta", "aside", "step", "step", "delta", "done"]
    _, _, guessed, nudge = seen[1].messages[:4]
    assert guessed == {"role": "assistant", "content": "You spent $1,150.39 on food."}
    assert nudge["role"] == "user" and "$1,150.39" in nudge["content"]
    assert messages[1]["content"] == "Here it is." and messages[1]["steps"][0]["ok"]


def test_amounts_the_user_gave_are_not_sent_back(
    client: TestClient, script: Script, money: None
) -> None:
    seen = script([[Delta(content="Yes, $500 a month is $6,000 a year.")]])
    ask(client, "Is $500 a month a lot?")
    assert len(seen) == 1


def test_plain_chat_gets_no_tools_and_no_figure_check(
    client: TestClient, script: Script, money: None
) -> None:
    seen = script([[Delta(content="About $5.")]])
    _, messages = ask(client, mode="chat")
    assert seen[0].tools == [] and messages[1]["figures"] is None
    assert "Checking" not in seen[0].messages[0]["content"]


def test_settings_reach_the_request(client: TestClient, script: Script) -> None:
    settings.change({"temperature": 0.8, "reply_length": "short", "instructions": "Be kind."})
    seen = script([[Delta(content="Ok")]])
    ask(client, mode="chat")
    assert seen[0].temperature == 0.8
    assert "Be kind." in seen[0].messages[0]["content"]
    assert "Keep answers short" in seen[0].messages[0]["content"]


# --- Pieces ---


def test_old_messages_make_room_for_new_ones() -> None:
    messages: list[dict[str, Any]] = [{"role": "system", "content": "s"}]
    for n in range(6):
        messages += [
            {"role": "user", "content": f"question {n} " + "x" * 900},
            {"role": "assistant", "content": "y" * 900},
        ]
    messages.append({"role": "user", "content": "last"})
    kept, trimmed = fit(messages, 1500)
    assert trimmed and sum(tokens(m) for m in kept) <= 1500
    assert kept[0]["role"] == "system" and kept[1]["role"] == "user"
    assert kept[-1]["content"] == "last"
    assert fit(messages, 99999) == (messages, False)


def test_long_results_are_shortened_when_room_runs_out() -> None:
    messages: list[dict[str, Any]] = [
        {"role": "system", "content": "s"},
        {"role": "user", "content": "q"},
        {"role": "assistant", "content": "", "tool_calls": []},
        {"role": "tool", "tool_call_id": "a", "content": "z" * 5000},
        {"role": "tool", "tool_call_id": "b", "content": "short"},
    ]
    kept, trimmed = fit(messages, 500)
    assert not trimmed and kept[3]["content"].endswith("(shortened)")
    assert len(messages[3]["content"]) == 5000  # the original is untouched


def test_tool_names_are_repaired() -> None:
    known = tools.available(ABLE)
    for name in ("getSpending", "get-spending", "get_spendings", "functions.get_spending"):
        found = find_tool(name, known)
        assert found is not None and found.name == "get_spending"
    assert find_tool("rm_rf", known) is None


@pytest.mark.parametrize(
    ("expression", "value"),
    [
        ("1,200 * 3", 3600),
        ("$5,000 / 4", 1250),
        ("15% * 200", 30),
        ("(4200 - 3650) / 3650", 0.1506849),
        ("2^10", 1024),
        ("pmt(0.06/12, 360, 400000)", 2398.2021),
        ("fv(0.07/12, 360, 500)", 609985.4982),
        ("nper(0.2/12, 200, 5000)", 32.60855),
        ("interest(0.055/12, 400, 14555)", 1404.70),
        ("interest(0, 400, 1000)", 0),
        ("irr([-100, 60, 60])", 0.1306624),
        ("cagr(100, 200, 10)", 0.0717735),
        ("sum([1, 2], 3)", 6),
        ("10 % 3", 1),
    ],
)
def test_calculator(expression: str, value: float) -> None:
    assert calculate(expression) == pytest.approx(value, rel=1e-5)


@pytest.mark.parametrize(
    "expression",
    ["__import__('os')", "1/0", "9**9**9", "(-8)**0.5", "x + 1", "", "nper(0.2/12, 50, 5000)"],
)
def test_calculator_refuses(expression: str) -> None:
    with pytest.raises(CalcError):
        calculate(expression)


def test_figures_match_through_rounding_and_format() -> None:
    sources = ["Net worth: $76,641.93", "rate 0.2537", "2026-12-24 spent -1234.5"]
    fine = "You have $76,641.93, about $76.6K or $77 thousand. It rose 25.4% and 1,234.50 went out."
    assert figures.unmatched(fine, sources) == []
    assert figures.unmatched("On Dec 24, 2026 you had 3 accounts:\n1. One", sources) == []
    assert figures.unmatched("You have $76,642.93", sources) == ["$76,642.93"]
    assert figures.unmatched("It is $500", ["nothing"]) == ["$500"]
    assert figures.unmatched("Usually $550-$720", ["550.87", "718.58"]) == []


def test_short_words_for_large_amounts() -> None:
    assert figures.unmatched("$4.57bn, $18tn and $178.5mn", ["4,573M", "178.5 million"]) == [
        "$18tn"
    ]
    page = "2026-09-30 (In thousands) Fees 49,472 ($ in millions) Deposits 44,222"
    assert figures.unmatched("$49.5m of fees on $44.2bn, or $44,222 million", [page]) == []
    assert figures.unmatched("$49.5bn of fees", [page]) == ["$49.5bn"]
    slide = (
        "Dollars in millions -1%)($361.6$27,199.3Deposits 9%$2.53 charge-offs of .20% annualized"
    )
    said = "Deposits of $27,199.3 million, down $361.6 million, and 0.20% of loans"
    assert figures.unmatched(said, [slide]) == []
    assert figures.unmatched("0.21% of loans", [slide]) == ["0.21%"]
    assert figures.unmatched("| | $m |\n|---|---|\n| Fees | 49.5 |\n| Tax | 12.3 |", [page]) == [
        "12.3"
    ]
    assert figures.unmatched("Fees were 49.5", [page]) == ["49.5"]
    assert figures.unmatched("- 20% cut + 30% cut, -5%", ["nothing"]) == ["20%", "30%", "-5%"]
    # Without a currency sign it may be months.
    assert figures.unmatched("Target (12m), $12m", ["nothing"]) == ["$12m"]
    assert figures.unmatched("It made $180m", ["Net Income | 180M"]) == []


def test_figures_are_read_whole_before_a_slash() -> None:
    assert [f.text for f in figures.find("$2.50/month, $1,350/mo")] == ["$2.50", "$1,350"]
    assert figures.unmatched("It costs $68.98/month", ["68.98"]) == []
    assert figures.unmatched("It costs $68.98/month", ["68.10"]) == ["$68.98"]


def test_figures_one_step_from_a_looked_up_one_are_worked_out_again() -> None:
    sources = ["7276.42 3729.75 | 3515.07 | 1650.00", "39.00 17.99 11.99", "145409.3562 500 6%"]
    row = "| Jul | $7,276.42 | $3,729.75 | {} | {} |"
    assert figures.unmatched(row.format("$3,546.67", "48.7%"), sources) == []
    assert figures.unmatched(row.format("$3,456.67", "47.8%"), sources) == ["$3,456.67", "47.8%"]
    rent = "You spent $3,515.07.\n\nRent was $1,650.00.\n\nThat is {} of it."
    assert figures.unmatched(rent.format("47%"), sources) == []
    assert figures.unmatched(rent.format("57%"), sources) == ["57%"]
    bills = "Gym $39.00, films $17.99, music $11.99.\nTogether {}."
    assert figures.unmatched(bills.format("$68.98"), sources) == []
    assert figures.unmatched(bills.format("$86.98"), sources) == ["$86.98"]
    grown = "$500 for 180 months becomes $145,409. You put in $90,000, so {} is growth."
    assert figures.unmatched(grown.format("$55,409"), sources) == []
    assert figures.unmatched(grown.format("$65,409"), sources) == ["$65,409"]


def test_a_sum_that_could_be_luck_does_not_count() -> None:
    few, many = "$31.10 and $12.67", "$" + " and $".join(f"{n}.27" for n in range(3, 90, 4))
    assert figures.unmatched(f"{few}, so $44", [few]) == []
    assert figures.unmatched(f"{many}, so $44", [many]) == ["$44"]


def test_a_doubted_figure_stays_doubted_when_repeated(
    client: TestClient, script: Script, money: None
) -> None:
    script(
        [
            call("calculate", expression="1200 * 1.5"),
            [Delta(content="That is $1,800.00, and you had $950.")],
            [Delta(content="That is $1,800.00, and you had $950.")],  # sent back, no change
            [Delta(content="As I said, $1,800.00, and you had $950.")],
            [Delta(content="As I said, $1,800.00, and you had $950.")],  # and again
        ]
    )
    chat = client.post("/api/conversations", json={"mode": "finance"}).json()["id"]
    for question in ("What is half more?", "Say it again"):
        client.post(f"/api/conversations/{chat}/messages", json={"content": question})
    messages = client.get(f"/api/conversations/{chat}").json()["messages"]
    assert [m["figures"]["missing"] for m in messages if m["role"] == "assistant"] == [["$950"]] * 2


def test_a_month_can_be_compared_with_a_date(money: None) -> None:
    query = "SELECT DISTINCT month FROM transactions WHERE month {} ORDER BY month"
    months = [r[0] for r in tools.query(query.format("IS NOT NULL"))[1]]
    start = months[-3]
    assert [r[0] for r in tools.query(query.format(f">= '{start}-01'"))[1]] == months[-3:]
    assert [r[0] for r in tools.query(query.format(f"= '{start}'"))[1]] == [start]
    assert [r[0] for r in tools.query(query.format(f"< '{start}-01'"))[1]] == months[:-3]


def test_now_in_a_query_is_the_users_own_day(money: None, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(tools, "today", lambda: date(2026, 1, 31))
    for now in ("'now'", "'now', 'localtime'"):
        assert tools.query(f"SELECT date({now}), date({now}, 'start of month')")[1] == [
            ["2026-01-31", "2026-01-01"]
        ]


def test_net_worth_in_a_query_is_the_one_on_the_screen(money: None) -> None:
    with closing(connect()) as conn:
        points = insights.net_worth_history(conn)
    found = tools.query("SELECT date, net_worth FROM net_worth_history ORDER BY date")[1]
    assert found == [[p.date, p.value] for p in points] and found


def test_a_line_needs_more_than_one_point(client: TestClient, script: Script, money: None) -> None:
    sql = "SELECT 'Dec' AS month, 5 AS amount"
    script([call("show_chart", sql=sql, kind="line", title="Worth"), [Delta(content="Not yet.")]])
    _, messages = ask(client)
    step = messages[1]["steps"][0]
    assert not step["ok"] and "only one point" in step["result"]


def test_spending_averages_leave_out_the_unfinished_month(money: None) -> None:
    with closing(connect()) as conn:
        full = [m for m in insights.months(conn, 4) if not m.partial]
    result = tools.OWN[1].run({"months": 4}, SETUP).text
    spending = insights.money(sum(m.spending for m in full) / len(full), "USD")
    assert f"Average of the {len(full)} full months: income" in result
    assert f"spending {spending}, left over" in result
