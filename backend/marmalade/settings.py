# SPDX-License-Identifier: AGPL-3.0-or-later
"""User settings, kept in a small JSON file in the data folder."""

import json
import os
from typing import Annotated, Literal

from fastapi import APIRouter
from pydantic import BaseModel, Field, ValidationError

from marmalade import config

router = APIRouter(prefix="/api")

DEFAULT_SYSTEM_PROMPT = (
    "You are Marmalade, a private assistant for personal finance and investment research. "
    "Answer in one to three short sentences. Give a longer answer only when the user asks for "
    "detail, steps or a list. Never open with a greeting or an apology, and never end with a "
    "summary or an offer to help more. Do not use lists or headings unless asked. "
    "If you are not sure of a fact or a number, say so instead of guessing."
)


class Settings(BaseModel):
    temperature: Annotated[float, Field(ge=0, le=2)] = Field(default_factory=config.temperature)
    thinking: bool = Field(default_factory=config.thinking_enabled)
    system_prompt: Annotated[str, Field(min_length=1, max_length=4000)] = DEFAULT_SYSTEM_PROMPT
    engine_url: Annotated[str, Field(pattern=r"^https?://\S+$")] = Field(
        default_factory=config.engine_url
    )
    engine: Literal["llama.cpp", "strata"] = "llama.cpp"
    model_file: str | None = None
    device: Literal["gpu", "cpu"] = "gpu"


def _path() -> str:
    return str(config.data_dir() / "settings.json")


def load() -> Settings:
    """The saved settings. A missing or damaged file means the defaults."""
    try:
        with open(_path(), encoding="utf-8") as file:
            return Settings.model_validate(json.load(file))
    except (OSError, ValueError, ValidationError):
        return Settings()


def save(settings: Settings) -> None:
    path = _path()
    temporary = f"{path}.tmp"
    descriptor = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(descriptor, "w", encoding="utf-8") as file:
        json.dump(settings.model_dump(), file, indent=2)
    os.replace(temporary, path)


class SettingsView(BaseModel):
    settings: Settings
    defaults: Settings
    data_dir: str


def _view() -> SettingsView:
    return SettingsView(settings=load(), defaults=Settings(), data_dir=str(config.data_dir()))


@router.get("/settings")
def get_settings() -> SettingsView:
    return _view()


@router.put("/settings")
def put_settings(body: Settings) -> SettingsView:
    body = body.model_copy(update={"engine_url": body.engine_url.rstrip("/")})
    save(body)
    return _view()
