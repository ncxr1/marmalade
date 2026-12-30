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
