# SPDX-License-Identifier: AGPL-3.0-or-later
"""The API for choosing, starting and stopping the engine."""

from typing import Literal

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from marmalade import engines, settings

router = APIRouter(prefix="/api")


class EngineOption(BaseModel):
    id: str
    name: str
    ready: bool
    note: str | None = None


class ModelOption(BaseModel):
    file: str
    name: str
    size: int


class EngineList(BaseModel):
    engines: list[EngineOption]
    models: list[ModelOption]
    engine: str
    model_file: str | None
    device: str
    managed: bool


class StartRequest(BaseModel):
    engine: Literal["llama.cpp", "strata"]
    model_file: str
    device: Literal["gpu", "cpu"]


@router.get("/engines")
def list_engines() -> EngineList:
    saved = settings.load()
    build = engines.find_llama()
    llama = EngineOption(
        id="llama.cpp",
        name="llama.cpp",
        ready=build is not None,
        note=None if build is None else f"{build.kind} build",
    )
    if build is None:
        llama.note = "Not installed in Marmalade's data folder."
    strata_problem = engines.strata_problem()
    strata = EngineOption(id="strata", name="Strata", ready=False, note=strata_problem)
    return EngineList(
        engines=[llama, strata],
        models=[ModelOption(file=m.file, name=m.name, size=m.size) for m in engines.list_models()],
        engine=saved.engine,
        model_file=saved.model_file,
        device=saved.device,
        managed=engines.managed(),
    )


@router.post("/engine/start", status_code=202)
def start_engine(body: StartRequest) -> dict[str, bool]:
    try:
        engines.start(body.engine, body.model_file, body.device)
    except engines.EngineBusy as error:
        raise HTTPException(409, str(error)) from error
    return {"starting": True}


@router.post("/engine/stop", status_code=202)
def stop_engine() -> dict[str, bool]:
    if not engines.managed():
        raise HTTPException(
            409,
            "This engine was not started by Marmalade, so Marmalade will not stop it. "
            "Stop it in the terminal where you started it.",
        )
    engines.stop()
    return {"stopped": True}
