# SPDX-License-Identifier: AGPL-3.0-or-later
"""Looking into the questions of a report side by side.

Whoever writes the report picks the questions. Each one is looked into in a conversation of its
own, so what it reads doesn't crowd out the rest, and only its findings come back.
"""

import asyncio
from collections.abc import AsyncGenerator
from dataclasses import dataclass, replace
from typing import cast

from marmalade import agent
from marmalade.tools import Json, Tool
from marmalade.wire import EngineError

ROUNDS = 8  # how many times each researcher may look things up
TOGETHER = 4  # researchers at work at once
SHARE = 0.3  # of the conversation that the findings of one round of research may fill
MOST_WORDS = 700
CHARS_PER_WORD = 9  # with the links


@dataclass(frozen=True)
class Researchers:
    system: str  # what each is told
    tools: dict[str, Tool]
    together: int = TOGETHER

    async def work(
        self, step: Json, turn: agent.Turn, stream: agent.Stream
    ) -> AsyncGenerator[agent.Event]:
        """Look into every question of a research step. The step is filled in on the way, so a
        stopped answer keeps what was found."""
        questions: list[str] = step["args"]["questions"]
        room = int(turn.context * SHARE * agent.CHARS_PER_TOKEN) // len(questions)
        words = min(MOST_WORDS, room // CHARS_PER_WORD)
        parts: list[Json] = [
            {"label": question, "ok": None, "result": "", "missing": [], "steps": []}
            for question in questions
        ]
        step.update(ok=None, parts=parts)
        yield agent.Event("step", step)
        yield agent.Event("status", {"text": "Researching"})

        news: asyncio.Queue[agent.Event | None] = asyncio.Queue()
        free = asyncio.Semaphore(self.together)
        problems: list[EngineError] = []

        def tell(number: int, change: Json) -> None:
            news.put_nowait(agent.Event("part", {"id": step["id"], "part": number, **change}))

        async def look_into(number: int, part: Json) -> None:
            async with free:
                own = self._turn(turn, _brief(turn, questions, number, words))
                part["steps"] = own.steps
                trouble = ""
                try:
                    async for event in agent.run(own, stream):
                        if event.kind == "step":
                            tell(number, {"step": event.data})
                except EngineError as problem:
                    problems.append(problem)
                    trouble = str(problem)
                found = own.content.strip()
                part["ok"] = bool(found)
                part["result"] = (
                    found[: room * 5 // 4] or f"This wasn't answered. {trouble}".strip()
                )
                part["missing"] = own.checked["missing"] if own.checked else []
                turn.setup.seen |= own.setup.seen
                turn.context = min(turn.context, own.context)
                step["result"] = _together(parts)
                tell(number, {k: part[k] for k in ("ok", "result", "missing")})

        jobs = [asyncio.create_task(look_into(n, part)) for n, part in enumerate(parts)]
        everyone = asyncio.gather(*jobs)
        everyone.add_done_callback(lambda _: news.put_nowait(None))
        try:
            while event := await news.get():
                yield event
            await everyone
        finally:
            for job in jobs:
                job.cancel()
        if len(problems) == len(parts):
            raise problems[0]
        step["ok"] = True
        yield agent.Event("step", {k: v for k, v in step.items() if k != "parts"})
        yield agent.Event("status", {"text": "Going through the findings"})

    def _turn(self, turn: agent.Turn, brief: str) -> agent.Turn:
        return agent.Turn(
            target=turn.target,
            system=self.system,
            history=[{"role": "user", "content": brief}],
            tools=self.tools,
            setup=replace(turn.setup, seen=set(turn.setup.seen)),
            rounds=ROUNDS,
            temperature=turn.temperature,
            thinking=turn.thinking,
            context=turn.context,
            tools_in_text=turn.tools_in_text,
            given=[brief],
            second_try=False,  # the one who writes hears which figures to leave out
        )


def _brief(turn: agent.Turn, questions: list[str], number: int, words: int) -> str:
    asked = next((str(m["content"]) for m in reversed(turn.history) if m["role"] == "user"), "")
    others = "\n".join(f"- {q}" for n, q in enumerate(questions) if n != number)
    parts = [
        f"The report is for this request:\n{asked[:4000]}",
        f"Your question:\n{questions[number]}",
        f"Others look into these, so leave them alone:\n{others}" if others else "",
        f"Give your findings in at most {words} words.",
    ]
    return "\n\n".join(part for part in parts if part)


def _together(parts: list[Json]) -> str:
    """The findings so far, for whoever writes the report."""
    out: list[str] = []
    for part in parts:
        if part["ok"] is None:
            continue
        out.append(f"## {part['label']}\n{part['result']}")
        if part["missing"]:
            out.append(
                f"These figures couldn't be traced, so leave out: {', '.join(part['missing'])}."
            )
    if titles := charts(parts):
        out.append("Charts that were made: " + " ".join(f"[chart: {title}]" for title in titles))
    return "\n\n".join(out)


def charts(parts: list[Json]) -> list[str]:
    """The titles of the charts made on the way."""
    steps = cast(list[Json], [step for part in parts for step in part["steps"]])
    views = [cast(Json, step["view"]) for step in steps if step.get("view")]
    return list(dict.fromkeys(str(v["title"]) for v in views if v.get("type") == "chart"))
