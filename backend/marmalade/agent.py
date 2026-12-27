# SPDX-License-Identifier: AGPL-3.0-or-later
"""Answering one message: asking the model, running the tools it calls, and asking again until
it has what it needs."""

import difflib
import json
import re
from collections.abc import AsyncGenerator, AsyncIterator, Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any, Protocol, cast

import anyio.to_thread

from marmalade import figures, websearch
from marmalade.engine import learn_length
from marmalade.tools import Json, Setup, Tool, ToolError, compact
from marmalade.wire import THOUGHT_FIELDS, Delta, Request, Target, TooLong

CHARS_PER_TOKEN = 3.2  # on the low side, because figures take more tokens than words
ANSWER_NOW = "Answer my question now, using only the results above."
LOOK_IT_UP = (
    "This is an automatic check, not a message from me. Your answer gave amounts that nothing "
    "was looked up for: {}. Get anything about my money from a tool, never from memory, then "
    "answer my last question. Don't mention this check or apologize. If an amount isn't from my "
    "accounts, say where it comes from."
)
CORRECT_IT = (
    "This is an automatic check, not a message from me. {} Look up or work out what you can with a "
    "tool. If a figure is your own assumption or example, mark it as yours right beside it. Then "
    "write the whole answer again, and don't mention this check or apologize."
)
STUCK = 400  # characters that are the same few words over and over
UNIT = 60  # how long those few words may be
SHORTEST = 2048  # tokens; a model that follows less than this can't hold a conversation


@dataclass
class Event:
    """Something for the screen: see `reply_events` in chat.py for how each is sent."""

    kind: str
    data: Json


@dataclass
class Turn:
    """One question and everything needed to answer it."""

    target: Target
    system: str
    history: list[Json]  # ends with the user's message
    tools: dict[str, Tool]
    setup: Setup
    rounds: int
    temperature: float
    thinking: bool | None
    context: int
    tools_in_text: bool = False
    given: list[str] = field(default_factory=list[str])  # what the user wrote and earlier results
    said: list[figures.Said] = field(default_factory=list[figures.Said])  # its earlier answers
    check: bool = True  # whether its figures are checked against what was looked up
    long: bool = False  # whether it writes a whole report
    second_try: bool = True  # whether an answer with figures from nowhere goes back to it
    crew: "Crew | None" = None  # who looks into the parts of a report

    # Filled in while it runs, so a stopped answer can still be saved.
    content: str = ""
    reasoning: str = ""
    steps: list[Json] = field(default_factory=list[Json])
    checked: Json | None = None


Stream = Callable[[Request], AsyncIterator[Delta]]


class Crew(Protocol):
    """Those who look into the questions of a research step. They fill it in as they go."""

    def work(self, step: Json, turn: Turn, stream: Stream) -> AsyncGenerator[Event]: ...


def tokens(value: Any) -> int:
    text = value if isinstance(value, str) else compact(value)
    return int(len(text) / CHARS_PER_TOKEN) + 4


def result_room(context: int) -> int:
    """How many characters one lookup may take up."""
    return int(context * 0.25 * CHARS_PER_TOKEN)


def reply_room(context: int, thinking: bool | None, long: bool = False) -> int:
    most = 16384 if context >= 131072 else 8192 if thinking or long else 4096
    return max(512, min(most, context // (3 if thinking else 4)))


def fit(messages: list[Json], room: int) -> tuple[list[Json], bool]:
    """Keep the messages within `room` tokens. The oldest exchanges go first, then the thoughts
    behind earlier lookups, and then the oldest tool results of the current one are shortened.
    Returns whether any exchange went."""
    system, rest = messages[0], messages[1:]
    size = sum(tokens(m) for m in messages)
    starts = [i for i, m in enumerate(rest) if m["role"] == "user"]
    dropped = 0
    for following in starts[1:]:
        if size <= room:
            break
        size -= sum(tokens(m) for m in rest[dropped:following])
        dropped = following
    kept = [dict(m) for m in rest[dropped:]]
    if size > room:
        kept = [{k: v for k, v in m.items() if k not in THOUGHT_FIELDS} for m in kept]
        size = tokens(system) + sum(tokens(m) for m in kept)
    for message in kept[:-1]:
        if size <= room:
            break
        if message["role"] == "tool" and len(message["content"]) > 400:
            before = tokens(message)
            message["content"] = message["content"][:300] + "\n(shortened)"
            size -= before - tokens(message)
    return [system, *kept], dropped > 0


def past(role: str, content: str, steps: list[Json], keep_steps: bool) -> list[Json]:
    """A saved message the way the engine expects it, with the lookups it was based on."""
    done = [s for s in steps if s.get("result")] if keep_steps else []
    if not done:
        return [{"role": role, "content": content}]
    calls = [
        {"id": s["id"], "type": "function",
         "function": {"name": s["name"], "arguments": compact(s.get("args") or {})}}
        for s in done
    ]  # fmt: skip
    return [
        {"role": "assistant", "content": "", "tool_calls": calls},
        *({"role": "tool", "tool_call_id": s["id"], "content": s["result"]} for s in done),
        *([{"role": role, "content": content}] if content else []),
    ]


def unstuck(text: str) -> str | None:
    """What an answer said before it got stuck repeating itself, or None if it didn't."""
    tail = text[-STUCK:]
    if len(tail) < STUCK or not re.search(r"\w", tail):
        return None
    unit = next((n for n in range(1, UNIT + 1) if tail[n:] == tail[:-n]), 0)
    if not unit:
        return None
    start = len(text) - STUCK
    while start and text[start - 1] == text[start - 1 + unit]:
        start -= 1
    whole, _, _ = text[:start].rpartition("\n")  # the line it got stuck in makes no sense
    return whole.rstrip()


@dataclass
class Call:
    id: str = ""
    name: str = ""
    raw: str = ""  # the arguments as the model wrote them
    extra: Json = field(default_factory=dict[str, Any])


def _arguments(raw: str) -> Json:
    try:
        value: Any = json.loads(raw or "{}")
        if isinstance(value, str):  # some models encode them twice
            value = json.loads(value)
    except ValueError as error:
        raise ToolError(f"The arguments aren't valid JSON: {error}") from error
    if value is None:
        return {}
    if not isinstance(value, dict):
        raise ToolError("The arguments must be a JSON object.")
    return cast(Json, value)


def find_tool(name: str, tools: dict[str, Tool]) -> Tool | None:
    """The tool a model means, allowing for small slips like GetSpending or get-spending."""
    if name in tools:
        return tools[name]
    plain = re.sub(r"(?<=[a-z])(?=[A-Z])|[\s.\-]+", "_", name).lower().removeprefix("functions_")
    if plain in tools:
        return tools[plain]
    close = difflib.get_close_matches(plain, tools, n=1, cutoff=0.82)
    return tools[close[0]] if close else None


async def _use(call: Call, turn: Turn, seen: set[str]) -> Json:
    """Run one call and describe what happened. Never raises for a bad call."""
    step: Json = {"id": call.id, "name": call.name, "args": {}, "ok": False, "view": None}
    tool = find_tool(call.name, turn.tools)
    try:
        if tool is None:
            raise ToolError(f"There is no tool {call.name}. There are: {', '.join(turn.tools)}.")
        step["name"] = tool.name
        args = step["args"] = _arguments(call.raw)
        missing = [name for name in tool.required if not args.get(name)]
        if missing and not (missing == ["symbols"] and args.get("symbol")):
            raise ToolError(f"Missing: {', '.join(missing)}.")
        key = tool.name + compact(dict(sorted(args.items())))
        if key in seen:
            step["repeat"] = True
            raise ToolError("You already did exactly this. Use the result above.")
        seen.add(key)
        result = await anyio.to_thread.run_sync(tool.run, args, turn.setup)
    except ToolError as error:
        step["result"] = f"Error: {error}"
        return step
    except Exception as error:
        step["result"] = f"Error: this tool failed ({type(error).__name__})."
        return step
    most, text = result_room(turn.context), result.text
    step.update(
        ok=True,
        result=text if len(text) <= most else text[:most] + "\n(cut, ask for less)",
        view=result.view,
    )
    return step


def _label(call: Call, tools: dict[str, Tool]) -> str:
    tool = find_tool(call.name, tools)
    if tool is None:
        return "Looking something up"
    try:
        return tool.label(_arguments(call.raw))
    except ToolError:
        return tool.label({})


def results(steps: list[Json]) -> list[str]:
    """What was looked up. Findings aren't, as a model wrote those."""
    return [str(s["result"]) for s in steps if s.get("ok") and not s.get("parts")]


def findings(steps: list[Json]) -> list[figures.Said]:
    """What research brought back, each with the figures in it that couldn't be traced."""
    parts = [part for step in steps for part in cast(list[Json], step.get("parts") or [])]
    return [(str(part["result"]), part["missing"]) for part in parts if part["ok"]]


def _untraced(turn: Turn) -> list[str]:
    """The figures in the answer that nothing looked up or written by the user accounts for."""
    sources, said = turn.given + results(turn.steps), turn.said + findings(turn.steps)
    return figures.unmatched(turn.content, sources, said)


def _unknown_links(turn: Turn) -> list[str]:
    """The links in the answer that it wasn't given, in a chat that can use the web."""
    return websearch.unknown(turn.content, turn.setup.seen) if turn.setup.web else []


def _objection(turn: Turn) -> str:
    """What to send an answer back with: amounts of money and links that come from nowhere."""
    made_up = _untraced(turn) if turn.check else []
    amounts = ", ".join(text for text in made_up if set(text) & set("$€£"))
    if amounts and not any(s["ok"] for s in turn.steps):
        return LOOK_IT_UP.format(amounts)
    wrong: list[str] = []
    if amounts:
        wrong.append(f"Nothing you looked up or worked out has these amounts: {amounts}.")
    if links := _unknown_links(turn):
        wrong.append(
            f"These links weren't in any result: {' '.join(links)}. Use an address exactly as it "
            "was given, or leave the link out."
        )
    return CORRECT_IT.format(" ".join(wrong)) if wrong else ""


def _aside(turn: Turn) -> Event:
    """Move what was said so far to the thoughts."""
    said, turn.content = turn.content.strip(), ""
    turn.reasoning += ("\n" if turn.reasoning else "") + said + "\n"
    return Event("aside", {"content": said})


def _with_short_links(message: Json, short: websearch.ShortLinks) -> Json:
    sent = dict(message)
    if isinstance(sent.get("content"), str):
        sent["content"] = short.shorten(sent["content"])
    if calls := cast(list[Json], sent.get("tool_calls") or []):
        sent["tool_calls"] = [
            {**call, "function": {**call["function"],
             "arguments": short.shorten(call["function"]["arguments"])}}
            for call in calls
        ]  # fmt: skip
    return sent


@dataclass
class Heard:
    """What came with one reply, next to its text."""

    calls: dict[int, Call] = field(default_factory=dict[int, Call])
    thoughts: str = ""
    source: str = ""  # which field the thoughts came in
    cut_off: bool = False


async def _listen(
    turn: Turn, replies: AsyncIterator[Delta], heard: Heard, short: websearch.ShortLinks
) -> AsyncGenerator[Event]:
    """Take in one reply as it is written."""
    looked = 0
    try:
        async for delta in replies:
            for part in delta.tools:
                call = heard.calls.setdefault(part.index, Call())
                call.id = part.id or call.id
                call.name += part.name if part.name != call.name else ""
                call.raw += part.arguments
                call.extra |= part.extra
            heard.cut_off = heard.cut_off or delta.cut_off
            if delta.thought and turn.content.strip():
                yield _aside(turn)
            if delta.content or delta.reasoning:
                turn.content += delta.content
                turn.reasoning += delta.reasoning
                heard.thoughts += delta.reasoning
                heard.source = delta.source or heard.source
                yield Event("delta", {"content": delta.content, "reasoning": delta.reasoning})
            if len(turn.content) + len(heard.thoughts) - looked > STUCK // 2:
                looked = len(turn.content) + len(heard.thoughts)
                before = unstuck(turn.content or heard.thoughts)
                if before is not None:
                    turn.content = before if turn.content else ""
                    heard.cut_off = True
                    break
        close: Callable[[], Awaitable[None]] | None = getattr(replies, "aclose", None)
        if close:
            await close()  # the service needn't go on
    finally:  # also when the user stops it
        turn.content = short.restore(turn.content)
        turn.reasoning = short.restore(turn.reasoning)
        for call in heard.calls.values():
            call.raw = short.restore(call.raw)


async def run(turn: Turn, stream: Stream) -> AsyncGenerator[Event]:
    schemas = [tool.schema() for tool in turn.tools.values()]

    def room(context: int) -> int:
        reply = reply_room(context, turn.thinking, turn.long)
        return context - reply - (tokens(schemas) if schemas else 0)

    messages: list[Json] = [{"role": "system", "content": turn.system}, *turn.history]
    seen: set[str] = set()
    short, rounds = websearch.ShortLinks(), turn.rounds
    told_trimmed = asked_again = sent_back = shortened = False
    failures = round_number = 0
    while True:
        may_call = bool(schemas) and round_number < rounds and failures < 3
        reply = reply_room(turn.context, turn.thinking, turn.long)
        messages, trimmed = fit(messages, room(turn.context))
        if trimmed and not told_trimmed:
            told_trimmed = True
            yield Event("trimmed", {})
        sent = [_with_short_links(message, short) for message in messages]
        request = Request(
            turn.target, sent, turn.temperature, turn.thinking, reply, schemas, may_call,
            turn.tools_in_text,
        )  # fmt: skip
        heard = Heard()
        try:
            async for event in _listen(turn, stream(request), heard, short):
                yield event
        except TooLong as error:
            # It follows less than it says, or it counts differently. Leave more out and go on.
            shorter = min(error.limit or turn.context, turn.context * 3 // 4)
            while shorter >= SHORTEST and fit(messages, room(shorter))[0] == messages:
                shorter = shorter * 3 // 4
            if shorter < SHORTEST:
                raise
            turn.context, shortened = shorter, True
            continue
        if shortened:
            learn_length(turn.target, turn.context)
        calls = [heard.calls[i] for i in sorted(heard.calls) if heard.calls[i].name]
        if calls and may_call:
            said = turn.content.strip()
            if said:  # what it said before looking something up is working-out
                yield _aside(turn)
            turn.content = ""
            round_number += 1
            for number, call in enumerate(calls):
                call.id = f"call{len(turn.steps) + number + 1}"
            asked: Json = {
                "role": "assistant",
                "content": said,
                "tool_calls": [
                    {**c.extra, "id": c.id, "type": "function",
                     "function": {"name": c.name, "arguments": _valid(c.raw)}}
                    for c in calls
                ],
            }  # fmt: skip
            if heard.source:  # some models need their own thoughts back to go on from a lookup
                asked[heard.source] = heard.thoughts
            messages.append(asked)
            worked = False
            for call in calls:
                label = _label(call, turn.tools)
                yield Event("step", {"id": call.id, "name": call.name, "label": label})
                step = await _use(call, turn, seen)
                step["label"] = label
                turn.steps.append(step)
                if turn.crew and step["ok"] and step["name"] == "research":
                    async for event in turn.crew.work(step, turn, stream):
                        yield event
                worked = worked or step["ok"]
                messages.append(
                    {"role": "tool", "tool_call_id": call.id, "content": step["result"]}
                )
                yield Event("step", step)
            failures = 0 if worked else failures + 1
            continue
        if not turn.content.strip() and turn.steps and not asked_again:
            asked_again = True  # some models go quiet after a lookup
            round_number = rounds
            messages.append({"role": "user", "content": ANSWER_NOW})
            continue
        again = turn.second_try and may_call and not sent_back and not heard.cut_off
        if again and (objection := _objection(turn)):
            sent_back = True
            answer: Json = {"role": "assistant", "content": turn.content.strip()}
            if heard.source:
                answer[heard.source] = heard.thoughts
            messages += [answer, {"role": "user", "content": objection}]
            yield _aside(turn)
            yield Event("status", {"text": "Checking its figures and links"})
            continue
        if heard.cut_off:
            yield Event("cut_off", {})
        break
    if turn.tools and turn.content.strip():
        checked, links = figures.count(turn.content) if turn.check else 0, _unknown_links(turn)
        if checked or links:
            missing = _untraced(turn) if checked else []
            turn.checked = {"checked": checked, "missing": missing, "links": links}
            yield Event("figures", turn.checked)


def _valid(raw: str) -> str:
    """Arguments that can go back to the engine, whose template expects valid JSON."""
    try:
        return compact(_arguments(raw))
    except ToolError:
        return "{}"
