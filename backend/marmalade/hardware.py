# SPDX-License-Identifier: AGPL-3.0-or-later
"""What memory this computer has free for a model, and what is using it."""

import os
import shutil
import subprocess
import time
from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path
from xml.etree import ElementTree

MIB = 1024 * 1024
PROC = Path("/proc")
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
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            timeout=5,
            check=True,
        ).stdout
        free, total = out.strip().splitlines()[0].split(",")
        return int(free), int(total)
    except (OSError, subprocess.SubprocessError, ValueError, IndexError):
        return None, None


def ram() -> tuple[int | None, int | None]:
    """MiB free for use and MiB in all. In use is the difference, which is what `free` shows."""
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
    reading = Memory(*ram(), *_gpu())
    _last = (now, reading)
    return reading


@dataclass(frozen=True)
class Card:
    name: str
    load: int | None  # percent of the time it was busy
    used: int  # MiB of its memory
    total: int
    processes: dict[int, int]  # MiB of that memory, by process
    free: int  # MiB; less than total minus used, as the driver keeps some for itself


def _number(node: ElementTree.Element, path: str) -> int | None:
    """The figure in text such as "956 MiB" or "52 %"."""
    try:
        return int(float(node.findtext(path, "").split()[0]))
    except (ValueError, IndexError):
        return None


def cards() -> list[Card]:
    """The NVIDIA cards as they are now, with every program on them, drawing or computing."""
    nvidia = shutil.which("nvidia-smi")
    if nvidia is None:
        return []
    try:
        out = subprocess.run(
            [nvidia, "-q", "-x"],
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            timeout=5,
            check=True,
        ).stdout
        report = ElementTree.fromstring(out)
    except (OSError, subprocess.SubprocessError, ElementTree.ParseError):
        return []
    found: list[Card] = []
    for gpu in report.findall("gpu"):
        used = _number(gpu, "fb_memory_usage/used")
        total = _number(gpu, "fb_memory_usage/total")
        if used is None or total is None:
            continue
        processes: dict[int, int] = {}
        for entry in gpu.findall("processes/process_info"):
            pid, held = _number(entry, "pid"), _number(entry, "used_memory")
            if pid is not None and held is not None:
                processes[pid] = processes.get(pid, 0) + held
        name = gpu.findtext("product_name", "Graphics card")
        load = _number(gpu, "utilization/gpu_util")
        free = _number(gpu, "fb_memory_usage/free")
        free = total - used if free is None else free
        found.append(Card(name, load, used, total, processes, free))
    return found


def family(roots: set[int]) -> set[int]:
    """These processes and every process they started."""
    children: defaultdict[int, list[int]] = defaultdict(list)
    for stat in PROC.glob("[0-9]*/stat"):
        try:
            # The name, in brackets, may hold spaces. The parent is the second field after it.
            parent = int(stat.read_text().rpartition(")")[2].split()[1])
        except (OSError, ValueError, IndexError):
            continue
        children[parent].append(int(stat.parent.name))
    found: set[int] = set()
    waiting = list(roots)
    while waiting:
        pid = waiting.pop()
        if pid not in found:
            found.add(pid)
            waiting += children.get(pid, [])
    return found


def resident(pids: set[int]) -> int:
    """MiB of memory these processes hold."""
    kib = 0
    for pid in pids:
        try:
            for line in (PROC / str(pid) / "status").read_text().splitlines():
                if line.startswith("VmRSS:"):
                    kib += int(line.split()[1])
        except (OSError, ValueError):
            continue
    return kib // 1024


def listening(port: int) -> set[int]:
    """The processes taking connections on this port. Only the user's own can be seen."""
    sockets: set[str] = set()
    for table in ("net/tcp", "net/tcp6"):
        try:
            lines = (PROC / table).read_text().splitlines()[1:]
        except OSError:
            continue
        for line in lines:
            fields = line.split()
            # 0A is a socket that is listening.
            if len(fields) > 9 and fields[3] == "0A":
                if int(fields[1].rpartition(":")[2], 16) == port:
                    sockets.add(f"socket:[{fields[9]}]")
    found: set[int] = set()
    if sockets:
        for handle in PROC.glob("[0-9]*/fd/*"):
            try:
                if os.readlink(handle) in sockets:
                    found.add(int(handle.parent.parent.name))
            except OSError:
                continue
    return found


def threads() -> int:
    """Threads for the engine: the real cores, not the doubled count, and never every one."""
    return max(1, min(8, (os.cpu_count() or 4) * 2 // 3))
