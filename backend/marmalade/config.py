# SPDX-License-Identifier: AGPL-3.0-or-later
import os
from pathlib import Path


def data_dir() -> Path:
    """Where Marmalade keeps its data. Override with MARMALADE_DATA_DIR."""
    override = os.environ.get("MARMALADE_DATA_DIR")
    path = Path(override) if override else Path.home() / ".local" / "share" / "marmalade"
    path.mkdir(parents=True, exist_ok=True)
    return path


def engine_url() -> str:
    """Base URL of the local OpenAI-compatible engine. Override with MARMALADE_ENGINE_URL."""
    return os.environ.get("MARMALADE_ENGINE_URL", "http://127.0.0.1:8081/v1").rstrip("/")


def thinking_enabled() -> bool:
    """Whether reasoning models should think before answering. Off by default: it is much slower."""
    return os.environ.get("MARMALADE_THINKING", "off").lower() in {"1", "on", "true", "yes"}


def temperature() -> float:
    """Sampling temperature. Low, because answers about money should stay on the facts."""
    return float(os.environ.get("MARMALADE_TEMPERATURE", "0.3"))
