# SPDX-License-Identifier: AGPL-3.0-or-later
"""How a question is written for a model, and how its answer is read.

Models and the services that run them differ in small ways: which options they take, how they show
their thoughts, how they ask for a lookup. All of that is settled here, from what a model says and
does and never from its name, so the rest of Marmalade deals with one kind of model.
"""

import json
import re
from collections.abc import Iterator
from dataclasses import dataclass, field, replace
from typing import Any, Literal, cast

Json = dict[str, Any]


class EngineError(Exception):
    """The engine could not be reached or refused the request."""


class TooLong(EngineError):
    """The conversation is longer than the model can take."""

    def __init__(self, limit: int | None) -> None:
        super().__init__(
            "This chat is too long for the model's conversation length. Start a new chat or "
            "raise it in Settings, Model."
        )
        self.limit = limit  # in tokens, if the engine said


@dataclass
class ToolPart:
    """A piece of a tool call. The engine sends the arguments bit by bit."""

    index: int  # -1: the engine didn't say
    id: str = ""
    name: str = ""
    arguments: str = ""
    extra: Json = field(default_factory=dict[str, Any])  # what the engine wants back with it


@dataclass
class Delta:
    content: str = ""
    reasoning: str = ""
    tools: list[ToolPart] = field(default_factory=list[ToolPart])
    cut_off: bool = False  # the reply hit the length limit
    thought: bool = False  # all it said until now was thinking, not the answer
    source: str = field(default="", compare=False)  # the field the reasoning came in


@dataclass(frozen=True)
class Target:
    """Which engine to talk to."""

    url: str
    model: str | None = None  # by the engine's own name for it
    key: str | None = field(default=None, repr=False)

    def headers(self) -> dict[str, str]:
        return {"Authorization": f"Bearer {self.key}"} if self.key else {}


@dataclass(frozen=True)
class Request:
    """One question to the engine."""

    target: Target
    messages: list[Json]
    temperature: float
    thinking: bool | None  # None: the model has no such choice
    max_tokens: int
    tools: list[Json] = field(default_factory=list[Json])
    may_call: bool = True  # false: the tools are only there for the earlier calls to make sense
    tools_in_text: bool = False  # the model says it has no way of its own to call tools


# --- Writing a question ---

OPTIONS = (
    "temperature",
    "max_tokens",
    "max_completion_tokens",
    "reasoning_effort",
    "chat_template_kwargs",
    "tool_choice",
)
EFFORTS: dict[bool | None, tuple[str, ...]] = {True: ("medium", "high"), False: ("none", "low")}
THOUGHT_FIELDS = ("reasoning_content", "reasoning")
# A plain code block, because services look for the marks that models are trained on and take
# them out of the answer, even when they weren't offered any tools.
HOW_TO_CALL = """You have the tools listed below. To use one, write only a block like this and stop:
```tool
{"name": "the tool", "arguments": {"name": "value"}}
```
The result comes in the next message. Then use another tool or give your answer. Never answer \
before you have the results you need."""
NO_MORE_CALLS = "You can't use more tools now. Answer with the results above."


@dataclass(frozen=True)
class Manner:
    """How a model takes its questions. It starts with everything, and `adapt` takes away what the
    model turned down."""

    without: frozenset[str] = frozenset()  # options it doesn't take
    limit: Literal["max_tokens", "max_completion_tokens"] = "max_tokens"
    effort: int = 0  # which of the EFFORTS it takes
    thoughts: Literal["own", "all", "none"] = "own"  # which come back to it with its lookups
    # native: with tool calls. text: with calls and results as text. plain: also without a
    # system message.
    form: Literal["native", "text", "plain"] = "native"


def _renumbered(messages: list[Json]) -> list[Json]:
    """The same messages with a new id for every call. Some services only take nine letters and
    digits, and none take the same id twice."""
    out: list[Json] = []
    ids: dict[str, str] = {}
    count = 0
    for message in messages:
        if calls := cast(list[Json], message.get("tool_calls") or []):
            ids = {}
            for call in calls:
                count += 1
                ids[call["id"]] = f"call{count:05d}"
            message = {**message, "tool_calls": [{**c, "id": ids[c["id"]]} for c in calls]}
        elif message["role"] == "tool":
            message = {**message, "tool_call_id": ids.get(message["tool_call_id"], "call00000")}
        out.append(message)
    return out


def _as_text(messages: list[Json], tools: list[Json], may_call: bool) -> list[Json]:
    """Calls and results written into ordinary messages, for a model that only knows those."""
    out: list[Json] = []

    def add(role: str, text: str) -> None:
        if not text:
            return
        if out and out[-1]["role"] == role:
            out[-1] = {"role": role, "content": f"{out[-1]['content']}\n\n{text}"}
        else:
            out.append({"role": role, "content": text})

    for message in messages:
        role, text = str(message["role"]), str(message.get("content") or "")
        calls = cast(list[Json], message.get("tool_calls") or []) if tools else []
        if role == "tool":
            role, text = "user", f"Result:\n{text}"
        elif role == "system" and tools:
            listed = (json.dumps(tool["function"], ensure_ascii=False) for tool in tools)
            text = "\n\n".join([text, HOW_TO_CALL, "\n".join(listed)])
        for call in calls:
            name, given = call["function"]["name"], call["function"]["arguments"]
            text += f'\n```tool\n{{"name": "{name}", "arguments": {given}}}\n```'
        add(role, text.strip())
    if tools and not may_call:
        add("user", NO_MORE_CALLS)
    return out


def _without_system(messages: list[Json]) -> list[Json]:
    if len(messages) < 2 or messages[0]["role"] != "system" or messages[1]["role"] != "user":
        return messages
    first = f"{messages[0]['content']}\n\n{messages[1]['content']}"
    return [{"role": "user", "content": first}, *messages[2:]]


def _with_thoughts(messages: list[Json], which: str) -> list[Json]:
    if which == "none":
        return [{k: v for k, v in m.items() if k not in THOUGHT_FIELDS} for m in messages]
    if which == "all":
        blank = {"reasoning_content": ""}
        return [{**blank, **m} if m["role"] == "assistant" else m for m in messages]
    return messages


def write(request: Request, manner: Manner) -> Json:
    """The request as this model takes it."""
    messages = request.messages
    looked_up = any(message["role"] == "tool" for message in messages)
    if manner.form != "native" or (looked_up and not request.tools):
        messages = _as_text(messages, request.tools, request.may_call)
        if manner.form == "plain":
            messages = _without_system(messages)
    else:
        messages = _with_thoughts(_renumbered(messages), manner.thoughts)
    body: Json = {"messages": messages, "stream": True}
    if request.target.model:
        body["model"] = request.target.model
    options: Json = {"temperature": request.temperature, manner.limit: request.max_tokens}
    if request.thinking is not None:
        efforts = EFFORTS[request.thinking]
        if manner.effort < len(efforts):
            options["reasoning_effort"] = efforts[manner.effort]
        # Engines that run open models pass these to the model's own template, and a template
        # only looks at the name it knows.
        options["chat_template_kwargs"] = {
            "enable_thinking": request.thinking,
            "thinking": request.thinking,
        }
    if request.tools and manner.form == "native":
        body["tools"] = request.tools
        if not request.may_call:
            options["tool_choice"] = "none"
    body.update({name: value for name, value in options.items() if name not in manner.without})
    return body


# --- After a refusal ---

ROLES = re.compile(
    r"\b(system|developer)\b.{0,40}\b(role|message|prompt|instruction)|"
    r"\broles?\b.{0,80}(alternat|support|allowed|expected)",
    re.DOTALL,
)
LIMITS = re.compile(
    r"context (?:length|window|size|limit)\D{0,40}(\d[\d,]{3,})|"
    r"(?:allowed|maximum(?: of)?)\D{0,12}(\d[\d,]{3,})|> (\d[\d,]{3,}) max"
)


def is_too_long(said: str) -> bool:
    text = said.lower()
    size = any(word in text for word in ("exceed", "larger", "maximum", "too long", "too large"))
    return ("context" in text and size) or (
        "too long" in text or "too many tokens" in text or ("token" in text and "exceed" in text)
    )


def stated_limit(said: str) -> int | None:
    """The conversation length named in a refusal."""
    found = LIMITS.search(said.lower())
    return int(next(g for g in found.groups() if g).replace(",", "")) if found else None


def adapt(manner: Manner, sent: Json, status: int, said: str) -> Manner | None:
    """How to ask instead after a refusal, or None if asking differently won't help. Every step
    takes something away, so this always comes to an end."""
    if status not in (400, 404, 413, 422, 500, 501):
        return None
    text = said.lower()

    def drop(names: list[str]) -> Manner:
        return replace(manner, without=manner.without | set(names))

    if "max_completion_tokens" in text and "max_tokens" in sent:
        return replace(manner, limit="max_completion_tokens")
    if is_too_long(said):  # the room asked for the answer counts too
        return drop([manner.limit]) if manner.limit in sent else None
    messages = cast(list[Json], sent["messages"])
    if "reasoning_content" in text and manner.thoughts != "none":
        missing = any(m["role"] == "assistant" and "reasoning_content" not in m for m in messages)
        return replace(manner, thoughts="all" if missing and manner.thoughts == "own" else "none")
    named = [name for name in OPTIONS if name in sent and name in text]
    if "enable_thinking" in text and "chat_template_kwargs" in sent:
        named.append("chat_template_kwargs")
    if [name for name in named if name != "reasoning_effort"]:
        return drop([name for name in named if name != "reasoning_effort"])
    if "reasoning_effort" in sent and re.search("reasoning|thinking|effort", text):
        return replace(manner, effort=manner.effort + 1)
    with_tools = "tools" in sent or any(m["role"] == "tool" for m in messages)
    if with_tools and manner.form == "native" and re.search(r"\btools?\b|function", text):
        return replace(manner, form="text")
    if manner.form != "plain" and ROLES.search(text):
        return replace(manner, form="plain")
    left = [name for name in OPTIONS if name in sent]
    return drop(left) if left and status in (400, 422) else None


def service_says(body: str) -> str:
    """The message inside an error answer, whichever way it is packed."""
    try:
        value: Any = json.loads(body)
    except ValueError:
        return "" if body.lstrip().startswith("<") else body.strip()[:300]
    while isinstance(value, dict | list):
        if isinstance(value, list):
            value = cast(list[Any], value)[0] if value else ""
        else:
            inside = cast(Json, value)
            named = [key for key in ("error", "message", "detail", "msg") if inside.get(key)]
            value = inside[named[0]] if named else ""
    return str(cast(object, value))[:300]


# --- Reading an answer ---

THOUGHTS = {
    "<think>": "</think>",
    "<thinking>": "</thinking>",
    "<thought>": "</thought>",
    "<reasoning>": "</reasoning>",
    "[THINK]": "[/THINK]",
}
UNOPENED = "</think>"  # some templates open the thoughts themselves, so only the end is sent
CALLS = ("```tool", "<tool_call", "<function=", "[TOOL_CALLS]", "<|python_tag|>")
BARE_CALLS = ("{", "```json")  # only when the answer starts with one


def _split(value: Any) -> tuple[str, str]:
    """What is said and what is thought in a message's content, which may come in parts."""
    if isinstance(value, str):
        return value, ""
    said = thought = ""
    for part in cast(list[Any], value) if isinstance(value, list) else []:
        if not isinstance(part, dict):
            continue
        inside = cast(Json, part)
        kind = str(inside.get("type") or "")
        if "think" in kind or "reason" in kind:
            within = inside.get("thinking") or inside.get("text") or ""
            thought += "".join(_split(within))
        else:
            said += str(inside.get("text") or "")
    return said, thought


def _tool_part(call: Json) -> ToolPart:
    function = cast(Json, call.get("function") or {})
    index, given = call.get("index"), function.get("arguments")
    return ToolPart(
        index=index if isinstance(index, int) else -1,
        id=str(call.get("id") or ""),
        name=str(function.get("name") or ""),
        arguments=given if isinstance(given, str) else json.dumps(given) if given else "",
        extra={k: v for k, v in call.items() if k not in ("index", "id", "type", "function")},
    )


def parse_chunk(data: str) -> Delta | None:
    """Turn one streamed `data:` payload into what it adds, if anything."""
    try:
        value: Any = json.loads(data)
    except ValueError:
        return None
    if isinstance(value, list) and value:  # some send an error inside a list
        value = cast(list[Any], value)[0]
    if not isinstance(value, dict):
        return None
    chunk = cast(Json, value)
    if chunk.get("error"):
        raise EngineError(f"The engine stopped: {service_says(data)}")
    choices = cast(list[Json], chunk.get("choices") or [])
    if not choices:
        return None
    delta = cast(Json, choices[0].get("delta") or choices[0].get("message") or {})
    content, thought = _split(delta.get("content"))
    source = next((name for name in THOUGHT_FIELDS if delta.get(name)), "")
    found = Delta(
        content=content,
        reasoning=str(delta[source]) if source else thought,
        tools=[_tool_part(call) for call in cast(list[Json], delta.get("tool_calls") or [])],
        cut_off=choices[0].get("finish_reason") == "length",
        source=source,
    )
    return found if found != Delta() else None


def _tail(text: str, marks: tuple[str, ...]) -> int:
    """How many characters at the end of `text` could be the start of one of `marks`."""
    sizes = (n for mark in marks for n in range(1, len(mark)) if text.endswith(mark[:n]))
    return max(sizes, default=0)


def _json_values(text: str) -> Iterator[Any]:
    decoder, at = json.JSONDecoder(), 0
    while (start := next((i for i in range(at, len(text)) if text[i] in "{["), None)) is not None:
        try:
            value, at = decoder.raw_decode(text, start)
            yield value
        except ValueError:
            at = start + 1


def _calls_in(value: Any) -> Iterator[tuple[str, Any]]:
    if isinstance(value, list):
        for one in cast(list[Any], value):
            yield from _calls_in(one)
    elif isinstance(value, dict):
        call = cast(Json, value)
        if isinstance(call.get("function"), dict) or isinstance(call.get("tool_calls"), list):
            yield from _calls_in(call.get("tool_calls") or call.get("function"))
        elif isinstance(call.get("name"), str):
            keys = ("arguments", "parameters", "args", "input")
            yield call["name"], next((call[key] for key in keys if key in call), None)


def _loose(value: str) -> Any:
    try:
        return json.loads(value)
    except ValueError:
        return value


def written_calls(text: str, names: set[str]) -> list[ToolPart]:
    """The tool calls in what a model wrote, in any of the ways models write them."""
    found: list[tuple[str, Any]] = []
    for name, inside in re.findall(r"(?s)<function=([\w.-]+)>(.*?)(?:</function>|$)", text):
        pairs = re.findall(r"(?s)<parameter=([\w.-]+)>\s*(.*?)\s*</parameter>", inside)
        found.append((name, {k: _loose(v) for k, v in pairs} if pairs else inside.strip()))
    for name, inside in re.findall(
        r"(?s)<tool_call>\s*([\w.-]+)\s*(<arg_key>.*?)(?:</tool_call>|$)", text
    ):
        pairs = re.findall(
            r"(?s)<arg_key>\s*(.*?)\s*</arg_key>\s*<arg_value>\s*(.*?)\s*</arg_value>", inside
        )
        found.append((name, {k: _loose(v) for k, v in pairs}))
    for name, inside in re.findall(
        r"(?s)([\w.-]+)\[ARGS\]\s*(\{.*?\})\s*(?=\[TOOL_CALLS\]|[\w.-]+\[ARGS\]|$)", text
    ):
        found.append((name.removeprefix("TOOL_CALLS"), inside))
    if not found:
        marked = any(mark in text for mark in CALLS)
        for value in _json_values(text):
            found += [call for call in _calls_in(value) if marked or call[0] in names]
    return [
        ToolPart(n, "", name, given if isinstance(given, str) else json.dumps(given or {}))
        for n, (name, given) in enumerate(found)
    ]


class Reader:
    """Sorts what a model streams into thoughts, answer and calls. Text that could still turn out
    to be the start of a mark is held back until it is clear."""

    def __init__(self, names: set[str]) -> None:
        self._names = names  # the tools it was offered
        self._rest = ""
        self._state: Literal["start", "thinking", "answer", "calling"] = "start"
        self._close = ""
        self._has_thought = False
        self._slots: list[str] = []  # the ids of the calls so far
        self._slot_of: dict[int, int] = {}  # by the engine's own index

    def read(self, delta: Delta) -> Iterator[Delta]:
        if delta.reasoning:
            self._has_thought = True
            yield Delta(reasoning=delta.reasoning, source=delta.source)
        if delta.content:
            self._rest += delta.content
            yield from self._sorted()
        if delta.tools:
            yield Delta(tools=[self._placed(part) for part in delta.tools])
        if delta.cut_off:
            yield Delta(cut_off=True)

    def end(self) -> Iterator[Delta]:
        rest, self._rest = self._rest, ""
        if self._state == "thinking":
            if rest:
                yield Delta(reasoning=rest)
        elif self._state == "calling" and (calls := written_calls(rest, self._names)):
            yield Delta(tools=calls)
        elif rest.strip():
            yield Delta(content=rest)

    def _placed(self, part: ToolPart) -> ToolPart:
        """The part with the number of the call it belongs to. Some engines give every call the
        same number, or none."""
        if part.id and part.id in self._slots:
            slot = self._slots.index(part.id)
        elif not self._slots or (part.name and (part.id or part.index not in self._slot_of)):
            self._slots.append(part.id)
            slot = len(self._slots) - 1
        else:
            slot = self._slot_of.get(part.index, len(self._slots) - 1)
        self._slot_of[part.index] = slot
        return replace(part, index=slot)

    def _sorted(self) -> Iterator[Delta]:
        while self._rest:
            state = self._state
            if state == "start":
                self._rest = self._rest.lstrip()
                yield from self._start()
            elif state == "thinking":
                yield from self._thinking()
            elif state == "answer":
                yield from self._answer()
            if self._state == state:
                return

    def _start(self) -> Iterator[Delta]:
        rest = self._rest
        opened = next((mark for mark in THOUGHTS if rest.startswith(mark)), None)
        bare = BARE_CALLS if self._names else ()
        if opened:
            self._state, self._close = "thinking", THOUGHTS[opened]
            self._rest = rest[len(opened) :].lstrip()
        elif rest.startswith(bare):
            self._state = "calling"
        elif not any(mark.startswith(rest) for mark in (*THOUGHTS, *bare)):
            self._state = "answer"
        yield from ()

    def _thinking(self) -> Iterator[Delta]:
        self._has_thought = True
        thought, closed, after = self._rest.partition(self._close)
        if closed:
            self._state, self._rest = "start", after
        else:
            keep = _tail(thought, (self._close,))
            self._rest = thought[len(thought) - keep :]
            thought = thought[: len(thought) - keep]
        if thought:
            yield Delta(reasoning=thought)

    def _answer(self) -> Iterator[Delta]:
        rest = self._rest
        marks = (*(CALLS if self._names else ()), *(() if self._has_thought else (UNOPENED,)))
        found = min((at for mark in marks if (at := rest.find(mark)) >= 0), default=None)
        if found is None:
            keep = _tail(rest, marks)
            said, self._rest = rest[: len(rest) - keep], rest[len(rest) - keep :]
        elif rest.startswith(UNOPENED, found) and not self._has_thought:
            said, self._rest = rest[:found], rest[found + len(UNOPENED) :]
            self._state, self._has_thought = "start", True
            if said:
                yield Delta(content=said)
            yield Delta(thought=True)
            return
        else:
            said, self._rest, self._state = rest[:found], rest[found:], "calling"
        if said:
            yield Delta(content=said)
