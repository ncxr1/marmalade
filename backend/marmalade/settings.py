# SPDX-License-Identifier: AGPL-3.0-or-later
"""What the user has chosen, kept in a small JSON file in the data folder.

This module only stores choices. What they come to on this computer with this model is worked
out in plan.py.
"""

import json
import threading
from typing import Annotated, Any, Literal
from urllib.parse import urlsplit

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator

from marmalade import config
from marmalade.secrets_store import write_private

Device = Literal["auto", "gpu", "cpu"]
AUTO_CONTEXT = 0


class Settings(BaseModel):
    model_config = ConfigDict(extra="ignore")

    # Appearance
    theme: Literal["system", "light", "dark"] = "system"
    hide_amounts: bool = False

    # Chat
    default_mode: Literal["chat", "finance"] = "chat"
    reply_length: Literal["short", "normal", "detailed"] = "normal"
    instructions: Annotated[str, Field(max_length=4000)] = ""
    temperature: Annotated[float, Field(ge=0, le=1.5)] = 0.3
    thinking: bool = False

    # Engine
    engine_source: Literal["managed", "external"] = "managed"
    engine_url: Annotated[str, Field(pattern=r"^https?://\S+$")] = Field(
        default_factory=config.engine_url
    )
    engine_model: str | None = None  # which one to use, from an engine that offers several
    engine_models: dict[str, str] = Field(
        default_factory=dict[str, str]
    )  # by address, as last used
    model_file: str | None = None
    device: Device = "auto"
    context: Annotated[int, Field(ge=0, le=1_048_576)] = AUTO_CONTEXT
    start_on_open: bool = False
    stop_when_idle: Annotated[int, Field(ge=0, le=240)] = 0  # minutes, 0 is never

    # Looking things up
    web_search: bool = False
    search_service: Literal["auto", "own", "tinyfish", "exa", "tavily", "free"] = "auto"

    # Finance
    market_data: bool = False
    auto_sync: bool = True
    code_tool: bool = True
    tool_rounds: Annotated[int, Field(ge=1, le=20)] = 8

    @field_validator("engine_url", mode="before")
    @classmethod
    def _tidy_address(cls, value: Any) -> Any:
        """The base address, however much of it was typed or pasted."""
        if not isinstance(value, str) or "." not in value and ":" not in value:
            return value
        url = value.strip()
        if "://" not in url:
            url = ("http://" if is_local(f"http://{url}") else "https://") + url
        url = url.rstrip("/")
        for ending in ("/chat/completions", "/models"):
            url = url.removesuffix(ending)
        return url if urlsplit(url).path.strip("/") else f"{url.rstrip('/')}/v1"

    @field_validator("context")
    @classmethod
    def _usable_context(cls, value: int) -> int:
        return value if value == AUTO_CONTEXT else max(value, 2048)


def is_local(url: str) -> bool:
    return urlsplit(url).hostname in {"localhost", "127.0.0.1", "::1"}


_lock = threading.RLock()


def load() -> Settings:
    """The saved settings. A setting that is missing or damaged falls back to its default and
    leaves the others alone."""
    try:
        saved: Any = json.loads((config.data_dir() / "settings.json").read_text("utf-8"))
        assert isinstance(saved, dict)
        values: dict[str, Any] = saved  # pyright: ignore[reportUnknownVariableType]
    except (OSError, ValueError, AssertionError):
        return Settings()
    try:
        return Settings.model_validate(values)
    except ValidationError as error:
        bad = {str(problem["loc"][0]) for problem in error.errors() if problem["loc"]}
        try:
            return Settings.model_validate({k: v for k, v in values.items() if k not in bad})
        except ValidationError:
            return Settings()


def save(settings: Settings) -> None:
    write_private(config.data_dir() / "settings.json", json.dumps(settings.model_dump(), indent=2))


def change(patch: dict[str, Any]) -> Settings:
    """Apply some changes on top of what is saved. Raises ValidationError if one is not valid."""
    with _lock:
        before = load()
        changed = Settings.model_validate({**before.model_dump(), **patch})
        url = changed.engine_url
        if url != before.engine_url and "engine_model" not in patch:
            changed.engine_model = changed.engine_models.get(url)
        for one in (before, changed):
            if one.engine_model:
                changed.engine_models[one.engine_url] = one.engine_model
        save(changed)
        return changed
