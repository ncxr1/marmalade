# SPDX-License-Identifier: AGPL-3.0-or-later
"""What the settings come to on this computer, with this model.

Settings depend on each other: how much conversation fits depends on the model, on which chip it
runs and on how much memory is free; thinking and the finance tools depend on what the model can
do; live prices depend on market data being on. This is the one place those links are worked
out. The engine is started from the plan, chat reads it, and the settings screen shows it, so
all three always agree.
"""

from dataclasses import dataclass
from typing import Any, Literal
from urllib.parse import urlsplit

from pydantic import BaseModel

from marmalade.gguf import ModelFacts
from marmalade.hardware import MIB, Memory
from marmalade.settings import AUTO_CONTEXT, Settings, is_local

CONTEXT_STEPS = (4096, 8192, 16384, 32768, 65536, 131072)
AUTO_MAX = 32768  # past this a laptop spends minutes reading the conversation back
SMALLEST = 4096
OVERHEAD = 500  # MiB the engine needs beyond the model and the conversation
LEAVE_RAM = 1500  # MiB kept free so the rest of the computer stays usable
FALLBACK_KV = 200_000  # bytes per token when the model file doesn't say
FINANCE_CONTEXT = 8192  # the finance tools and their results need at least this
ONLINE_CONTEXT = 32768  # for a service that doesn't say. If it is less, it is learned on the way


def away(settings: Settings) -> str | None:
    """Who runs the model, when that isn't this computer."""
    if settings.engine_source == "managed" or is_local(settings.engine_url):
        return None
    return urlsplit(settings.engine_url).hostname


@dataclass(frozen=True)
class Model:
    file: str
    name: str
    size: int  # bytes
    facts: ModelFacts | None


class EnginePlan(BaseModel):
    """How a model would be started."""

    fits: bool
    device: Literal["gpu", "split", "cpu"]
    gpu_layers: int
    context: int
    needed: int  # MiB
    summary: str
    problem: str | None = None


class Note(BaseModel):
    """Something the user should know about one setting, and a change that would settle it."""

    setting: str
    kind: Literal["info", "warning"]
    text: str
    fix_label: str | None = None
    fix: dict[str, Any] | None = None


def size_label(tokens: int) -> str:
    return f"{tokens // 1024}K" if tokens >= 1024 else str(tokens)


def _gb(mib: float) -> str:
    return f"{mib / 1024:.1f} GB"


def plan_engine(model: Model, settings: Settings, memory: Memory) -> EnginePlan:
    facts = model.facts
    weights = model.size / MIB
    per_token = (facts.kv_bytes_per_token if facts else None) or FALLBACK_KV
    longest = (facts.context if facts else None) or CONTEXT_STEPS[-1]
    layers = (facts.layers if facts else None) or 0

    def needed(context: int) -> int:
        return round(weights + context * per_token / MIB + OVERHEAD)

    def largest(room: float) -> int | None:
        """The longest conversation that fits in `room`, up to the one that was asked for."""
        if settings.context != AUTO_CONTEXT:
            wanted = min(settings.context, longest)
            return wanted if needed(wanted) <= room else None
        fitting = [c for c in CONTEXT_STEPS if c <= min(longest, AUTO_MAX) and needed(c) <= room]
        if fitting:
            return fitting[-1]
        return longest if longest < SMALLEST and needed(longest) <= room else None

    gpu_room = memory.gpu_free or 0
    ram_room = (memory.ram_free - LEAVE_RAM) if memory.ram_free is not None else 1 << 30
    asked = min(settings.context, longest) if settings.context != AUTO_CONTEXT else SMALLEST

    if settings.device != "cpu" and memory.gpu_total:
        context = largest(gpu_room)
        if context:
            return EnginePlan(
                fits=True,
                device="gpu",
                gpu_layers=999,
                context=context,
                needed=needed(context),
                summary=f"Runs on the graphics card with a {size_label(context)} conversation, "
                f"using about {_gb(needed(context))}.",
            )
        # Part on the card, the rest in memory.
        context = largest(gpu_room + ram_room)
        if context and layers and settings.device == "auto":
            each = (weights + context * per_token / MIB) / layers
            count = int(max(0, gpu_room - OVERHEAD) // each)
            if count >= max(1, layers // 8):
                return EnginePlan(
                    fits=True,
                    device="split",
                    gpu_layers=count,
                    context=context,
                    needed=needed(context),
                    summary=f"Too big for the graphics card alone, so {count} of {layers} layers "
                    f"run there and the rest on the CPU, with a {size_label(context)} "
                    "conversation.",
                )
        if settings.device == "gpu":
            return EnginePlan(
                fits=False,
                device="gpu",
                gpu_layers=0,
                context=asked,
                needed=needed(asked),
                summary="Does not fit on the graphics card right now.",
                problem=f"{model.name} needs about {_gb(needed(asked))} and the graphics card has "
                f"{_gb(gpu_room)} free. Set it to run automatically, or choose a smaller model.",
            )

    context = largest(ram_room)
    if context is None:
        free = _gb(max(0, ram_room))
        shorter = settings.context != AUTO_CONTEXT and needed(SMALLEST) <= ram_room
        return EnginePlan(
            fits=False,
            device="cpu",
            gpu_layers=0,
            context=asked,
            needed=needed(asked),
            summary="Does not fit in memory right now.",
            problem=f"{model.name} with a {size_label(asked)} conversation needs about "
            f"{_gb(needed(asked))} and {free} can be used. "
            + (
                "Set conversation length to automatic."
                if shorter
                else "Close some apps or choose a smaller model."
            ),
        )
    return EnginePlan(
        fits=True,
        device="cpu",
        gpu_layers=0,
        context=context,
        needed=needed(context),
        summary=f"Runs on the CPU with a {size_label(context)} conversation, "
        f"using about {_gb(needed(context))} of memory.",
    )


@dataclass(frozen=True)
class Situation:
    """Everything outside the settings file that the settings depend on."""

    model: Model | None = None
    engine: EnginePlan | None = None
    running_context: int | None = None  # what the running engine reports
    bank_connected: bool = False
    has_holdings: bool = False
    sandbox: bool = False


class Abilities(BaseModel):
    """What is really on, after every setting it depends on is taken into account."""

    thinking: bool
    tools: bool  # the model has its own way to call tools. If not, it is told to write them out
    market_data: bool
    code_tool: bool
    auto_sync: bool
    context: int
    web: bool = False  # the web can be searched
    library: bool = False  # filings, transcripts and economic figures, with the user's own key


def abilities(settings: Settings, situation: Situation) -> Abilities:
    managed = settings.engine_source == "managed"
    facts = situation.model.facts if managed and situation.model else None
    planned = situation.engine.context if managed and situation.engine else None
    if not managed:
        planned = settings.context or (ONLINE_CONTEXT if away(settings) else None)
    return Abilities(
        thinking=settings.thinking and (facts is None or facts.thinking),
        tools=facts is None or facts.tools,
        market_data=settings.market_data,
        code_tool=settings.code_tool and situation.sandbox,
        auto_sync=settings.auto_sync and situation.bank_connected,
        context=situation.running_context or planned or FINANCE_CONTEXT,
    )


def notes(settings: Settings, situation: Situation) -> list[Note]:
    """Where one setting changes what another does."""
    found: list[Note] = []

    def add(
        setting: str,
        kind: Literal["info", "warning"],
        text: str,
        fix_label: str | None = None,
        fix: dict[str, Any] | None = None,
    ) -> None:
        found.append(Note(setting=setting, kind=kind, text=text, fix_label=fix_label, fix=fix))

    managed = settings.engine_source == "managed"
    model, engine = situation.model, situation.engine
    facts = model.facts if managed and model else None

    if facts and model:
        if not facts.thinking:
            add("thinking", "info", f"{model.name} can't think first, so this has no effect.")
        if not facts.tools:
            add(
                "default_mode",
                "info",
                f"{model.name} wasn't made for looking things up, so Finance may be less reliable.",
            )
        if facts.context and settings.context > facts.context:
            add(
                "context",
                "info",
                f"{model.name} can follow {size_label(facts.context)} at most, "
                "so that is what it gets.",
                "Set to automatic",
                {"context": AUTO_CONTEXT},
            )
    if managed and engine:
        if not engine.fits and engine.problem:
            setting, fix = "model_file", None
            if settings.context != AUTO_CONTEXT and "conversation length" in engine.problem:
                setting, fix = "context", {"context": AUTO_CONTEXT}
            elif settings.device == "gpu":
                setting, fix = "device", {"device": "auto"}
            add(
                setting,
                "warning",
                engine.problem,
                "Set to automatic" if fix else None,
                fix,
            )
        elif engine.context < FINANCE_CONTEXT:
            add(
                "context",
                "warning",
                "This is short for Finance mode. Long results will be cut.",
                "Set to automatic" if settings.context != AUTO_CONTEXT else None,
                {"context": AUTO_CONTEXT} if settings.context != AUTO_CONTEXT else None,
            )
    if situation.has_holdings and not settings.market_data:
        add(
            "market_data",
            "info",
            "Your portfolio shows the prices from your last sync until this is on.",
        )
    if not situation.bank_connected:
        add("auto_sync", "info", "Starts once you connect a bank.")
    if settings.code_tool and not situation.sandbox:
        add(
            "code_tool",
            "info",
            "Needs bubblewrap, which isn't available here. Calculations use the built-in "
            "calculator instead.",
        )
    return found
