# SPDX-License-Identifier: AGPL-3.0-or-later
"""The finance harness: the tools, the loop around the model and the check on figures."""

import json
from contextlib import closing
from typing import Any

import pytest
from fastapi.testclient import TestClient

from marmalade import figures, sandbox, settings, tools
from marmalade.agent import find_tool, fit, tokens, written_calls
from marmalade.calc import CalcError, calculate
from marmalade.db import connect
from marmalade.engine import Delta, ToolPart
from marmalade.money import sample
from marmalade.plan import Abilities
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
    assert tools.available(ABLE.model_copy(update={"tools": False})) == {}


@pytest.mark.skipif(not sandbox.available(), reason="needs bubblewrap")
def test_python_runs_in_a_sandbox() -> None:
    assert sandbox.run_python("print(sum(range(5)))").output == "10"
    assert not sandbox.run_python("open('/home/x', 'w')").ok
    assert not sandbox.run_python("import urllib.request as u; u.urlopen('http://1.1.1.1')").ok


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
    assert {t["function"]["name"] for t in seen[0].tools} == set(tools.available(ABLE)) | (
        {"run_python"} if sandbox.available() else set()
    )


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


def test_a_call_written_as_text_is_run(client: TestClient, script: Script, money: None) -> None:
    written = '<tool_call>{"name": "calculate", "arguments": {"expression": "2*21"}}</tool_call>'
    script([[Delta(content=written)], [Delta(content="It is 42.")]])
    events, messages = ask(client)
    assert "retract" in [name for name, _ in events]
    assert messages[1]["steps"][0]["result"] == "2*21 = 42"
    assert messages[1]["content"] == "It is 42."


def test_figures_that_were_not_looked_up_are_named(
    client: TestClient, script: Script, money: None
) -> None:
    script(
        [
            call("calculate", expression="1200 * 1.5"),
            [Delta(content="That is $1,800.00, or about 73% more than the $950 you had.")],
        ]
    )
    events, messages = ask(client, "What is 1,200 and a half more?")
    assert messages[1]["figures"] == {"checked": 3, "missing": ["73%", "$950"]}
    assert dict(events)["figures"]["missing"] == ["73%", "$950"]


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
    assert written_calls('{"name": "rm_rf", "arguments": {}}', known) == []
    assert written_calls('{"total": 5}', known) == []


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
