# SPDX-License-Identifier: AGPL-3.0-or-later
"""How much memory this computer has free for a model."""

import os
import shutil
import subprocess
import time
from dataclasses import dataclass
from pathlib import Path

MIB = 1024 * 1024
_KEEP = 5.0  # seconds a reading stays good, so opening settings doesn't run nvidia-smi repeatedly


@dataclass(frozen=True)
class Memory:
    ram_free: int | None  # MiB
    ram_total: int | None
    gpu_free: int | None
    gpu_total: int | None


_last: tuple[float, Memory] | None = None


def _gpu() -> tuple[int | None, int | None]:
    nvidia = shutil.which("nvidia-smi")
    if nvidia is None:
        return None, None
    try:
        out = subprocess.run(
            [nvidia, "--query-gpu=memory.free,memory.total", "--format=csv,noheader,nounits"],
            capture_output=True,
            text=True,
            timeout=5,
            check=True,
        ).stdout
        free, total = out.strip().splitlines()[0].split(",")
        return int(free), int(total)
    except (OSError, subprocess.SubprocessError, ValueError, IndexError):
        return None, None


def _ram() -> tuple[int | None, int | None]:
    found: dict[str, int] = {}
    try:
        for line in Path("/proc/meminfo").read_text().splitlines():
            name, _, rest = line.partition(":")
            if name in ("MemAvailable", "MemTotal"):
                found[name] = int(rest.split()[0]) // 1024
    except (OSError, ValueError):
        return None, None
    return found.get("MemAvailable"), found.get("MemTotal")


def memory(fresh: bool = False) -> Memory:
    global _last
    now = time.monotonic()
    if not fresh and _last and now - _last[0] < _KEEP:
        return _last[1]
    reading = Memory(*_ram(), *_gpu())
    _last = (now, reading)
    return reading


def threads() -> int:
    """Threads for the engine: the real cores, not the doubled count, and never every one."""
    return max(1, min(8, (os.cpu_count() or 4) * 2 // 3))
