# SPDX-License-Identifier: AGPL-3.0-or-later
import os
import sys
from pathlib import Path


def data_dir() -> Path:
    """Where Marmalade keeps its data. Override with MARMALADE_DATA_DIR."""
    override = os.environ.get("MARMALADE_DATA_DIR")
    if override:
        path = Path(override)
    elif sys.platform == "win32":
        path = Path(os.environ["LOCALAPPDATA"]) / "Marmalade"
    else:
        path = Path.home() / ".local" / "share" / "marmalade"
    path.mkdir(parents=True, exist_ok=True)
    return path


def engine_url() -> str:
    """Base URL of the local OpenAI-compatible engine. Override with MARMALADE_ENGINE_URL."""
    return os.environ.get("MARMALADE_ENGINE_URL", "http://127.0.0.1:8081/v1").rstrip("/")
