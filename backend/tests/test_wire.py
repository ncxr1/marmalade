# SPDX-License-Identifier: AGPL-3.0-or-later
"""One Marmalade for every model: services that each want something else, and models that each
show their thoughts and their lookups in their own way."""

import json
import re
import threading
from collections.abc import Callable, Iterator
from contextlib import closing
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

import pytest
from fastapi.testclient import TestClient

from marmalade.db import connect
from marmalade.engine import parse_models
from marmalade.money import sample
from marmalade.wire import Delta, Reader, ToolPart, parse_chunk, written_calls
from tests.test_chat import read_events

Body = dict[str, Any]
Rule = Callable[[Body], tuple[int, Any] | None]  # why a service turns a request down, if it does


def complaint(message: str, status: int = 400) -> tuple[int, Any]:
    return status, {"error": {"message": message}}


def only_the_basics(body: Body) -> tuple[int, Any] | None:
    known = {"messages", "stream", "model", "tools", "tool_choice", "temperature", "max_tokens"}
    extra = sorted(set(body) - known)
    if not extra:
        return None
    detail = [{"loc": ["body", name], "msg": "Extra inputs are not permitted"} for name in extra]
    return 422, {"detail": detail}


def reasoning_model(body: Body) -> tuple[int, Any] | None:
    if "chat_template_kwargs" in body:
        return complaint("Unrecognized request argument supplied: chat_template_kwargs")
    if "max_tokens" in body:
        return complaint(
            "Unsupported parameter: 'max_tokens' is not supported with this model. "
            "Use 'max_completion_tokens' instead."
        )
    if "temperature" in body:
        return complaint("Unsupported value: 'temperature' does not support 0.3 with this model.")
    if body.get("reasoning_effort") == "none":
        return complaint("Unsupported value: 'none'. Supported values are 'low' and 'high'.")
    return None


def always_thinks(body: Body) -> tuple[int, Any] | None:
    if body.get("reasoning_effort") == "none":
        return complaint("Reasoning is mandatory for this endpoint and cannot be disabled.")
    return None


def no_tools(body: Body) -> tuple[int, Any] | None:
    if "tools" in body or any(m["role"] == "tool" for m in body["messages"]):
        return complaint("this model does not support tools")
    return None


def no_tools_said_oddly(body: Body) -> tuple[int, Any] | None:
    if "tools" in body:
        return 404, [{"error": {"message": "No endpoints found that support tool use."}}]
    return None


def old_template(body: Body) -> tuple[int, Any] | None:
    if refused := no_tools(body):
        return refused
    roles = [m["role"] for m in body["messages"]]
    if "system" in roles:
        return 500, {"error": "System role not supported"}
    if any(a == b for a, b in zip(roles, roles[1:], strict=False)):
        return 500, {"error": "Conversation roles must alternate user/assistant/user/assistant"}
    return None


def picky_ids(body: Body) -> tuple[int, Any] | None:
    ids = [c["id"] for m in body["messages"] for c in m.get("tool_calls", [])]
    if any(not re.fullmatch("[a-zA-Z0-9]{9}", i) for i in ids) or len(ids) != len(set(ids)):
        return complaint("Tool call id must be a-z, A-Z, 0-9, with a length of 9.")
    return None


def wants_thoughts_back(body: Body) -> tuple[int, Any] | None:
    said = [m for m in body["messages"] if m["role"] == "assistant"]
    if any("reasoning_content" not in m for m in said):
        return complaint("The `reasoning_content` in the thinking mode must be passed back.")
    return None


def no_thoughts_back(body: Body) -> tuple[int, Any] | None:
    if any("reasoning_content" in m for m in body["messages"]):
        return complaint("property 'reasoning_content' is unsupported in messages")
    return None


def says_nothing_useful(body: Body) -> tuple[int, Any] | None:
    return complaint("Bad request") if "chat_template_kwargs" in body else None


RULES: list[Rule] = [
    only_the_basics,
    reasoning_model,
    always_thinks,
    no_tools,
    no_tools_said_oddly,
    old_template,
    picky_ids,
    wants_thoughts_back,
    no_thoughts_back,
    says_nothing_useful,
]


class Service:
    def __init__(self) -> None:
        self.rule: Rule = lambda _: None
        self.models: Any = {"data": [{"id": "some-model"}]}
        self.taken: list[Body] = []  # requests it answered
        self.refused = 0
        self.longest = 0  # characters it follows, 0 for no limit
        self.in_stream = False  # whether it refuses inside a 200 answer


@pytest.fixture
def service(client: TestClient) -> Iterator[Service]:
    state = Service()

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: Any) -> None:
            pass

        def answer(self, status: int, body: str, kind: str = "application/json") -> None:
            data = body.encode()
            self.send_response(status)
            self.send_header("Content-Type", kind)
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def stream(self, *chunks: Any) -> None:
            lines = [f"data: {json.dumps(chunk)}\n\n" for chunk in chunks]
            self.answer(200, ": hello\n\n" + "".join(lines), "text/event-stream")

        def do_GET(self) -> None:
            if self.path == "/v1/models" and state.models is not None:
                self.answer(200, json.dumps(state.models))
            else:
                self.answer(404, "{}")

        def do_POST(self) -> None:
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            refusal = state.rule(body)
            size = len(json.dumps(body["messages"]))
            if not refusal and state.longest and size > state.longest:
                refusal = complaint("Request exceeds the model's maximum context length.")
            if refusal:
                state.refused += 1
                if state.in_stream:
                    self.stream(refusal[1] if "error" in str(refusal[1]) else {"error": refusal[1]})
                else:
                    self.answer(refusal[0], json.dumps(refusal[1]))
                return
            state.taken.append(body)
            last = body["messages"][-1]
            if "42" in last["content"]:
                self.stream(say("It is 42."))
            elif "tools" in body:
                call = {
                    "id": "whatever",
                    "function": {"name": "calculate", "arguments": '{"expression": "2*21"}'},
                    "extra_content": {"signature": "abc"},
                }
                self.stream(
                    {"choices": [{"delta": {"reasoning_content": "Hmm."}}]},
                    {"choices": [{"delta": {"tool_calls": [call]}}]},
                )
            elif "```tool" in json.dumps(body["messages"]):
                written = {"name": "calculate", "arguments": {"expression": "2*21"}}
                self.stream(say(f"```tool\n{json.dumps(written)}\n```"))
            else:
                self.stream(say("Hello."))

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, args=(0.02,), daemon=True).start()
    url = f"http://127.0.0.1:{server.server_port}/v1"
    client.patch("/api/settings", json={"engine_source": "external", "engine_url": url})
    yield state
    server.shutdown()
    server.server_close()


def say(text: str) -> Body:
    return {"choices": [{"delta": {"content": text}}]}


def ask(client: TestClient, *questions: str, mode: str = "finance") -> list[Any]:
    chat = client.post("/api/conversations", json={"mode": mode}).json()["id"]
    events: list[Any] = []
    for question in questions:
        reply = client.post(f"/api/conversations/{chat}/messages", json={"content": question})
        events = [e for e in read_events(reply.text) if e[0] != "status"]
        assert "error" not in dict(events), events
    return events


@pytest.mark.parametrize("in_stream", [False, True], ids=["refused", "refused-in-stream"])
@pytest.mark.parametrize("rule", RULES, ids=lambda rule: rule.__name__)
def test_every_kind_of_service_gets_a_question_it_takes(
    client: TestClient, service: Service, rule: Rule, in_stream: bool
) -> None:
    with closing(connect()) as conn:
        sample.load(conn)
    service.rule, service.in_stream = rule, in_stream
    events = ask(client, "What is twice twenty-one?", "And again, twice twenty-one?")
    steps = [data for name, data in events if name == "step" and "ok" in data]
    assert [s["result"] for s in steps] == ["2*21 = 42"]
    written = "".join(data["content"] for name, data in events if name == "delta")
    assert written == "It is 42."  # and no half of a call on the screen

    # What it takes is remembered, so the next chat isn't turned down first.
    refused = service.refused
    ask(client, "Once more, twice twenty-one?")
    assert service.refused == refused
    assert ask(client, "Hi", mode="chat")


def test_what_came_with_a_call_goes_back_with_it(client: TestClient, service: Service) -> None:
    ask(client, "What is twice twenty-one?")
    asked = service.taken[1]["messages"][2]
    assert asked["tool_calls"][0]["extra_content"] == {"signature": "abc"}
    assert asked["reasoning_content"] == "Hmm."


def test_a_chat_that_is_too_long_is_shortened_and_the_length_remembered(
    client: TestClient, service: Service
) -> None:
    chat = client.post("/api/conversations").json()["id"]
    url = f"/api/conversations/{chat}/messages"
    for number in range(8):
        client.post(url, json={"content": f"{number} " + "words " * 1500})
    client.patch("/api/settings", json={"context": 65536})  # more than it really follows
    service.longest = 30_000
    events = dict(read_events(client.post(url, json={"content": "Still there?"}).text))
    assert "done" in events and "trimmed" in events
    assert service.taken[-1]["messages"][-1]["content"] == "Still there?"
    assert client.get("/api/settings").json()["engine"]["context"] < 16_384

    alone = client.post("/api/conversations").json()["id"]
    reply = client.post(
        f"/api/conversations/{alone}/messages", json={"content": "words " * 9000}
    ).text
    assert "too long" in dict(read_events(reply))["error"]["message"]


def test_a_service_without_a_list_uses_the_name_that_is_typed(
    client: TestClient, service: Service
) -> None:
    service.models = None
    found = client.patch("/api/settings", json={"engine_model": "typed-model"}).json()
    assert found["engine"] | {"state": "running", "model": "typed-model"} == found["engine"]
    ask(client, "Hi", mode="chat")
    assert service.taken[-1]["model"] == "typed-model"


def test_model_lists_are_read_the_way_each_service_writes_them() -> None:
    offers = parse_models(
        [
            {"id": "a", "context_window": 1000, "supported_parameters": ["tools", "temperature"]},
            {"id": "org/b", "max_model_len": 2000, "capabilities": ["completion", "thinking"]},
            {
                "id": "c",
                "display_name": "Model C",
                "max_context_length": 3000,
                "capabilities": {"completion_chat": True, "function_calling": True},
            },
            {"id": "d", "type": "embedding"},
            {"id": "e", "architecture": {"output_modalities": ["image"]}},
            {"id": "f", "capabilities": {"completion_chat": False}},
            {"id": "g"},
        ]
    )
    assert [(o.name, o.context, o.tools, o.thinking) for o in offers] == [
        ("a", 1000, True, False),
        ("b", 2000, False, True),
        ("Model C", 3000, True, None),
        ("g", None, None, None),
    ]


# --- Reading answers ---

CALL = '{"name": "calculate", "arguments": {"expression": "1+1"}}'
WRITTEN = {
    "asked for": f"```tool\n{CALL}\n```",
    "tagged": f"<tool_call>\n{CALL}\n</tool_call>",
    "left open": f"<tool_call>{CALL}",
    "bare": CALL,
    "fenced": f"```json\n{CALL}\n```",
    "parameters": '<|python_tag|>{"name": "calculate", "parameters": {"expression": "1+1"}}',
    "function": '<function=calculate>{"expression": "1+1"}</function>',
    "xml": "<tool_call>\n<function=calculate>\n<parameter=expression>\n1+1\n</parameter>\n"
    "</function>\n</tool_call>",
    "pairs": "<tool_call>calculate\n<arg_key>expression</arg_key>\n<arg_value>1+1</arg_value>\n"
    "</tool_call>",
    "list": f"[TOOL_CALLS][{CALL}]",
    "args": '[TOOL_CALLS]calculate[ARGS]{"expression": "1+1"}',
}


def read(text: str, size: int, names: set[str]) -> tuple[str, str, list[ToolPart]]:
    """What comes out when the text streams in pieces of this size: answer, thoughts, calls."""
    reader, content, thoughts = Reader(names), "", ""
    calls: list[ToolPart] = []
    pieces = [Delta(content=text[at : at + size]) for at in range(0, len(text), size)]
    for delta in [d for piece in pieces for d in reader.read(piece)] + list(reader.end()):
        if delta.thought:
            thoughts, content = thoughts + content, ""
        content += delta.content
        thoughts += delta.reasoning
        calls += delta.tools
    return content, thoughts.strip(), calls


@pytest.mark.parametrize("size", [1, 3, 7, 1000])
@pytest.mark.parametrize("written", WRITTEN.values(), ids=WRITTEN.keys())
def test_a_call_is_understood_however_it_is_written(written: str, size: int) -> None:
    for before in ("", "<think>Let me see.</think>\n\n"):
        content, thoughts, calls = read(before + written, size, {"calculate"})
        assert content.strip() == "" and thoughts == ("Let me see." if before else "")
        assert [(c.name, json.loads(c.arguments)) for c in calls] == [
            ("calculate", {"expression": "1+1"})
        ]


@pytest.mark.parametrize("size", [1, 4, 1000])
@pytest.mark.parametrize(
    "text",
    [
        "<think>Hmm, 1 < 2.</think>\n\nYes.",
        "<thinking>\nHmm, 1 < 2.</thinking>Yes.",
        "[THINK]Hmm, 1 < 2.[/THINK]Yes.",
        "Hmm, 1 < 2.\n</think>\n\nYes.",
    ],
)
def test_thoughts_are_kept_out_of_the_answer(text: str, size: int) -> None:
    assert read(text, size, {"calculate"}) == ("Yes.", "Hmm, 1 < 2.", [])


@pytest.mark.parametrize("size", [1, 5, 1000])
@pytest.mark.parametrize(
    "text",
    [
        "If a < b then <b>stop</b>.",
        '{"total": 5}',
        '{"name": "Ann", "arguments": {}}',
        "```json\n[1, 2]\n```",
        "Ends with <tool",
    ],
)
def test_ordinary_text_is_left_alone(text: str, size: int) -> None:
    assert read(text, size, {"calculate"}) == (text, "", [])
    assert read(CALL, size, set()) == (CALL, "", [])  # nothing was offered, so it is just text


def test_several_calls_are_told_apart() -> None:
    def numbers(*parts: ToolPart) -> list[int]:
        reader = Reader(set())
        return [
            p.index for part in parts for d in reader.read(Delta(tools=[part])) for p in d.tools
        ]

    assert numbers(ToolPart(0, "a", "x"), ToolPart(0, "", "", "{}"), ToolPart(1, "b", "y")) == [
        0,
        0,
        1,
    ]
    assert numbers(ToolPart(0, "a", "x", "{}"), ToolPart(0, "b", "y", "{}")) == [0, 1]
    assert numbers(ToolPart(-1, "a", "x", "{}"), ToolPart(-1, "b", "y", "{}")) == [0, 1]
    assert numbers(ToolPart(0, "a", "x"), ToolPart(0, "z", "", "{}")) == [0, 0]
    two = written_calls(f"<tool_call>{CALL}</tool_call><tool_call>{CALL}</tool_call>", set())
    assert [c.index for c in two] == [0, 1]


def test_answers_in_parts_or_all_at_once_are_read() -> None:
    parts = [{"type": "thinking", "thinking": [{"type": "text", "text": "Hm"}]}, {"text": "Yes"}]
    assert parse_chunk(json.dumps({"choices": [{"delta": {"content": parts}}]})) == Delta(
        content="Yes", reasoning="Hm"
    )
    whole = {"choices": [{"message": {"content": "Yes", "tool_calls": None}}]}
    assert parse_chunk(json.dumps(whole)) == Delta(content="Yes")
    given = {"function": {"name": "x", "arguments": {"a": 1}}}
    found = parse_chunk(json.dumps({"choices": [{"delta": {"tool_calls": [given]}}]}))
    assert found and found.tools == [ToolPart(-1, "", "x", '{"a": 1}')]
    assert parse_chunk("not json") is None
