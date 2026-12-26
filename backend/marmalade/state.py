# SPDX-License-Identifier: AGPL-3.0-or-later
"""Where everything stands right now: the settings, the engine, and what they come to."""

import time
from contextlib import closing
from dataclasses import dataclass, field, replace

import anyio
import anyio.to_thread

from marmalade import config, engine_key, engines, hardware, library, sandbox, settings, websearch
from marmalade.db import connect
from marmalade.engine import EngineInfo, engine_info
from marmalade.money.accounts import connection_row, summary_row
from marmalade.plan import Abilities, Situation, abilities, plan_engine
from marmalade.wire import EngineError, Target

LOAD_SECONDS = 300


@dataclass(frozen=True)
class Now:
    settings: settings.Settings
    engine: EngineInfo
    target: Target
    situation: Situation
    abilities: Abilities
    web: list[websearch.Service]  # what the web is searched with, best first
    library: str | None = field(default=None, repr=False)  # the key to the finance library


def memory() -> hardware.Memory:
    """Free memory as it would be with Marmalade's own engine stopped, since starting a model
    stops the old one first."""
    free, live = hardware.memory(), engines.running()
    if live is None:
        return free
    on_card = {"gpu": live.needed, "cpu": 0}.get(live.device, live.needed // 2)
    in_ram = live.needed - on_card
    return replace(
        free,
        gpu_free=min(free.gpu_free + on_card, free.gpu_total or 0) if free.gpu_free else None,
        ram_free=free.ram_free + in_ram if free.ram_free is not None else None,
    )


def _situation(chosen: settings.Settings) -> Situation:
    model = engines.chosen_model(chosen)
    with closing(connect()) as conn:
        row = connection_row(conn)
        holdings = summary_row(conn)["holdings"] > 0
    return Situation(
        model=model,
        engine=plan_engine(model, chosen, memory()) if model else None,
        bank_connected=row is not None and row["kind"] == "simplefin",
        has_holdings=holdings,
        sandbox=sandbox.available(),
    )


async def target(chosen: settings.Settings) -> Target:
    """The engine the settings point at, with the key saved for it."""
    if chosen.engine_source == "managed":
        return Target(config.engine_url())
    key = await anyio.to_thread.run_sync(engine_key.load, chosen.engine_url)
    return Target(chosen.engine_url, chosen.engine_model, key)


async def now() -> Now:
    chosen = settings.load()
    situation = await anyio.to_thread.run_sync(_situation, chosen)
    aim = await target(chosen)
    info = await engine_info(aim)
    aim = replace(aim, model=info.model_id)
    situation = replace(situation, running_context=info.context if info.online else None)
    able = abilities(chosen, situation)
    # A running engine knows best what its model can do.
    if info.tools is not None:
        able = able.model_copy(update={"tools": info.tools})
    if info.thinking is not None:
        able = able.model_copy(update={"thinking": chosen.thinking and info.thinking})
    web = await anyio.to_thread.run_sync(websearch.services, chosen, aim)
    secret = await anyio.to_thread.run_sync(library.key)
    able = able.model_copy(update={"web": bool(web), "library": secret is not None})
    return Now(chosen, info, aim, situation, able, web, secret)


def needs_start(chosen: settings.Settings, online: bool) -> bool:
    """Whether Marmalade should start or restart its engine before the next answer."""
    if chosen.engine_source != "managed":
        return False
    if engines.managed():
        return engines.restart_reason(chosen) is not None
    return not online


async def wait_until_ready() -> None:
    """Wait for a model that is loading."""
    deadline = time.monotonic() + LOAD_SECONDS
    while time.monotonic() < deadline:
        if (await engine_info(Target(config.engine_url()))).online:
            return
        if not engines.managed():
            raise EngineError(engines.exit_problem() or "The engine stopped before it was ready.")
        await anyio.sleep(0.5)
    raise EngineError("The model is taking too long to load.")
