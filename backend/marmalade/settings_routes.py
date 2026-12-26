# SPDX-License-Identifier: AGPL-3.0-or-later
"""The API for settings and the engine. One answer holds the choices and what they come to."""

from dataclasses import replace
from typing import Any, Literal

import anyio.to_thread
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, ValidationError

from marmalade import (
    engine_key,
    engines,
    hardware,
    library,
    secrets_store,
    settings,
    state,
    websearch,
)
from marmalade.config import data_dir
from marmalade.engine import EngineInfo, engine_info
from marmalade.plan import Abilities, EnginePlan, Note, away, notes, plan_engine

router = APIRouter(prefix="/api")


class ModelOption(BaseModel):
    file: str
    name: str
    size: int
    context: int | None
    tools: bool | None
    thinking: bool | None
    fits: bool
    summary: str


class EngineState(BaseModel):
    state: Literal["running", "loading", "stopped", "failed"]
    model: str | None
    error: str | None = None
    managed: bool
    context: int | None = None
    restart: str | None = None  # why it should restart to match the settings


class OfferedModel(BaseModel):
    id: str
    name: str
    context: int | None
    tools: bool | None
    thinking: bool | None


class SearchChoice(BaseModel):
    id: str
    name: str


class Everything(BaseModel):
    settings: settings.Settings
    defaults: settings.Settings
    abilities: Abilities
    notes: list[Note]
    engine: EngineState
    engine_away: str | None  # who runs the model, if not this computer
    engine_key: bool  # whether a key is saved for the address. The key itself is never shown
    engine_model: str | None  # the one that will be used
    engine_offers: list[OfferedModel]
    engine_places: list[str]  # other addresses to switch to: used before, or installed here
    engine_build: str | None
    model_file: str | None  # the model that will be used
    models: list[ModelOption]
    plan: EnginePlan | None
    memory: dict[str, int | None]
    data_dir: str
    models_dir: str
    key_place: Literal["keyring", "file"]
    searches: list[SearchChoice]  # what the web can be searched with, in the order it is tried
    keys: dict[str, bool]  # whether there is a key for each service that takes one


def _engine(chosen: settings.Settings, info: EngineInfo) -> EngineState:
    managed = engines.managed()
    problem = engines.exit_problem()
    outside = chosen.engine_source == "external"
    if info.online:
        kind = "running"
    elif managed:
        kind = "loading"
    else:
        kind = "failed" if problem else "stopped"
    return EngineState(
        state=kind,
        model=info.model,
        error=problem if kind == "failed" else info.problem if outside else None,
        managed=managed,
        context=info.context,
        restart=engines.restart_reason(chosen),
    )


@router.get("/engine")
async def engine_status() -> EngineState:
    """Asked for every few seconds, so it leaves out anything slow."""
    chosen = settings.load()
    return _engine(chosen, await engine_info(await state.target(chosen)))


@router.get("/settings")
async def read_settings() -> Everything:
    now = await state.now()
    build, free = engines.find_llama(), state.memory()
    options: list[ModelOption] = []
    for model in engines.list_models():
        plan = plan_engine(model, now.settings, free)
        facts = model.facts
        options.append(
            ModelOption(
                file=model.file,
                name=model.name,
                size=model.size,
                context=facts.context if facts else None,
                tools=facts.tools if facts else None,
                thinking=facts.thinking if facts else None,
                fits=plan.fits,
                summary=plan.summary,
            )
        )
    raw = hardware.memory()
    anything = now.settings.model_copy(update={"web_search": True, "search_service": "auto"})
    searches = await anyio.to_thread.run_sync(websearch.services, anything, now.target)
    return Everything(
        settings=now.settings,
        defaults=settings.Settings(),
        abilities=now.abilities,
        notes=notes(now.settings, now.situation),
        engine=_engine(now.settings, now.engine),
        engine_away=away(now.settings),
        engine_key=now.target.key is not None,
        engine_model=now.target.model if now.settings.engine_source == "external" else None,
        engine_offers=[
            OfferedModel(
                id=o.id, name=o.name, context=o.context, tools=o.tools, thinking=o.thinking
            )
            for o in now.engine.offers
        ]
        if now.settings.engine_source == "external"
        else [],
        engine_build=build.kind if build else None,
        engine_places=[
            place
            for place in dict.fromkeys([*now.settings.engine_models, *engines.others()])
            if place != now.settings.engine_url
        ],
        model_file=now.situation.model.file if now.situation.model else None,
        models=options,
        plan=now.situation.engine,
        memory={
            "ram_free": raw.ram_free,
            "ram_total": raw.ram_total,
            "gpu_free": raw.gpu_free,
            "gpu_total": raw.gpu_total,
        },
        data_dir=str(data_dir()),
        models_dir=str(engines.models_dir()),
        key_place="file" if secrets_store.uses_file() else "keyring",
        searches=[SearchChoice(id=s.id, name=s.name) for s in searches],
        keys={name: engine_key.load(home) is not None for name, home in KEY_HOMES.items()},
    )


@router.patch("/settings")
async def change_settings(patch: dict[str, Any]) -> Everything:
    """Save some changes and return what everything comes to with them."""
    unknown = set(patch) - set(settings.Settings.model_fields)
    if unknown:
        raise HTTPException(422, f"There is no setting called {', '.join(sorted(unknown))}.")
    try:
        saved = settings.change(patch)
    except ValidationError as error:
        problem = error.errors()[0]
        raise HTTPException(422, f"{problem['loc'][0]}: {problem['msg']}") from error
    if saved.engine_source == "external":
        engines.stop()  # only one engine at a time
    return await read_settings()


class Key(BaseModel):
    key: str


@router.put("/engine/key")
async def save_key(body: Key) -> Everything:
    """Keep a key for the address that is set."""
    try:
        engine_key.save(settings.load().engine_url, body.key)
    except engine_key.KeyProblem as error:
        raise HTTPException(422, str(error)) from error
    return await read_settings()


@router.delete("/engine/key")
async def remove_key() -> Everything:
    engine_key.remove(settings.load().engine_url)
    return await read_settings()


KEY_HOMES = {s.id: s.home for s in websearch.KEYED} | {"firecrawl": library.HOME}


@router.put("/keys/{service}")
async def save_service_key(service: str, body: Key) -> Everything:
    """Keep a key for a search or data service, once it has been seen to work."""
    if service not in KEY_HOMES:
        raise HTTPException(404, "No such service")
    try:
        key = engine_key.tidy(body.key)
        if service == "firecrawl":
            await anyio.to_thread.run_sync(library.check, key)
        else:
            found = next(s for s in websearch.KEYED if s.id == service)
            await anyio.to_thread.run_sync(websearch.check, replace(found, key=key))
        engine_key.save(KEY_HOMES[service], key)
        if service != "firecrawl":
            settings.change({"web_search": True})  # nobody adds a search they don't want used
    except (engine_key.KeyProblem, websearch.SearchProblem) as error:
        raise HTTPException(422, str(error)) from error
    return await read_settings()


@router.delete("/keys/{service}")
async def remove_service_key(service: str) -> Everything:
    if service not in KEY_HOMES:
        raise HTTPException(404, "No such service")
    engine_key.remove(KEY_HOMES[service])
    return await read_settings()


class Amount(BaseModel):
    used: int  # MiB
    free: int
    total: int


class CardReading(Amount):
    name: str
    load: int | None
    engine: int  # MiB of its memory that the engine holds


class HardwareReading(BaseModel):
    ram: Amount | None
    cards: list[CardReading]
    running: bool  # an engine is running on this computer
    engine_ram: int
    away: str | None  # who runs the model, if not this computer


@router.get("/hardware")
def read_hardware() -> HardwareReading:
    """What is in use right now. Asked for every few seconds while it is on screen."""
    chosen = settings.load()
    pids = engines.processes(chosen)
    free, total = hardware.ram()
    ram = None
    if free is not None and total:
        ram = Amount(used=total - free, free=free, total=total)
    return HardwareReading(
        ram=ram,
        cards=[
            CardReading(
                name=card.name,
                load=card.load,
                used=card.used,
                free=card.free,
                total=card.total,
                engine=sum(mib for pid, mib in card.processes.items() if pid in pids),
            )
            for card in hardware.cards()
        ],
        running=bool(pids),
        engine_ram=hardware.resident(pids),
        away=away(chosen),
    )


@router.post("/engine/models/open", status_code=204)
def open_models() -> None:
    try:
        engines.open_models_dir()
    except engines.EngineBusy as error:
        raise HTTPException(409, str(error)) from error


class StartRequest(BaseModel):
    model_file: str | None = None


@router.post("/engine/start", status_code=202)
def start_engine(body: StartRequest) -> EnginePlan:
    try:
        return engines.start(body.model_file)
    except engines.EngineBusy as error:
        raise HTTPException(409, str(error)) from error


@router.post("/engine/stop", status_code=202)
def stop_engine() -> dict[str, bool]:
    if not engines.managed():
        raise HTTPException(
            409,
            "Marmalade didn't start this engine, so it won't stop it. Stop it where you "
            "started it.",
        )
    engines.stop()
    return {"stopped": True}
