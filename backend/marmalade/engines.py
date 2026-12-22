# SPDX-License-Identifier: AGPL-3.0-or-later
"""Finding, starting and stopping the local engine.

Marmalade only ever stops an engine that it started itself. Only one runs at a time:
starting a new one waits for the old one to exit first.
"""

import os
import shutil
import signal
import socket
import subprocess
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlparse

from marmalade import settings
from marmalade.config import data_dir

STOP_TIMEOUT = 20.0


class EngineBusy(Exception):
    """The engine could not be started or stopped. The message is meant for the user."""


@dataclass
class ModelFile:
    file: str
    name: str
    size: int


@dataclass
class LlamaBuild:
    binary: Path
    libraries: list[Path]
    kind: str


_process: subprocess.Popen[bytes] | None = None
_started: dict[str, str] = {}


def models_dir() -> Path:
    return data_dir() / "models"


def list_models() -> list[ModelFile]:
    folder = models_dir()
    if not folder.is_dir():
        return []
    return [
        ModelFile(file=path.name, name=path.stem, size=path.stat().st_size)
        for path in sorted(folder.glob("*.gguf"))
    ]


def find_llama() -> LlamaBuild | None:
    """The llama.cpp build to use: the CUDA build if it is installed, else the Vulkan one."""
    root = data_dir() / "engines" / "llama.cpp"
    cuda = root / "cuda"
    for folder in sorted(cuda.glob("llama-*"), reverse=True) if cuda.is_dir() else []:
        binary = folder / "llama-server"
        if binary.is_file():
            runtimes = [p for p in cuda.glob("cudart-*") if p.is_dir()]
            return LlamaBuild(binary, [*runtimes, folder], "CUDA")
    for folder in sorted(root.glob("llama-*"), reverse=True) if root.is_dir() else []:
        binary = folder / "llama-server"
        if binary.is_file():
            return LlamaBuild(binary, [folder], "Vulkan")
    return None


def strata_problem() -> str | None:
    """Why Strata cannot be started, or None if it can."""
    if shutil.which("strata") is None and not (Path.home() / ".local/bin/strata").is_file():
        return "Strata is not installed."
    return "Strata has no model set up yet. Finish its setup, then it can be started here."


def _port() -> int:
    parsed = urlparse(settings.load().engine_url)
    return parsed.port or (443 if parsed.scheme == "https" else 80)


def _port_in_use(port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
        probe.settimeout(0.5)
        return probe.connect_ex(("127.0.0.1", port)) == 0


def managed() -> bool:
    return _process is not None and _process.poll() is None


def log_path() -> Path:
    return data_dir() / "engine.log"


def exit_problem() -> str | None:
    """If the engine we started has exited by itself, the last lines of its log."""
    if _process is None or _process.poll() is None or _process.returncode == 0:
        return None
    try:
        tail = log_path().read_text(errors="replace").strip().splitlines()[-4:]
    except OSError:
        tail = []
    return "The engine stopped on its own. " + " ".join(tail)


def current() -> dict[str, str]:
    return dict(_started) if managed() else {}


def _free_vram_mib() -> int | None:
    nvidia = shutil.which("nvidia-smi")
    if nvidia is None:
        return None
    try:
        out = subprocess.run(
            [nvidia, "--query-gpu=memory.free", "--format=csv,noheader,nounits"],
            capture_output=True,
            text=True,
            timeout=5,
            check=True,
        ).stdout
        return int(out.strip().splitlines()[0])
    except (OSError, subprocess.SubprocessError, ValueError, IndexError):
        return None


def _available_ram_mib() -> int | None:
    try:
        for line in Path("/proc/meminfo").read_text().splitlines():
            if line.startswith("MemAvailable:"):
                return int(line.split()[1]) // 1024
    except (OSError, ValueError):
        return None
    return None


def fit_problem(model: ModelFile, device: str) -> str | None:
    """A warning if the model clearly will not fit in free memory, else None."""
    needed = int(model.size / 1024 / 1024 * 1.25)
    if device == "gpu":
        free = _free_vram_mib()
        if free is not None and needed > free:
            return (
                f"{model.name} needs about {needed} MiB of graphics memory and only {free} MiB "
                "is free. Choose a smaller model or run it on the CPU."
            )
    else:
        free = _available_ram_mib()
        if free is not None and needed > free:
            return f"{model.name} needs about {needed} MiB of memory and only {free} MiB is free."
    return None


def stop() -> None:
    """Stop the engine Marmalade started, and wait until it has exited."""
    global _process
    process = _process
    if process is None or process.poll() is not None:
        _process = None
        _started.clear()
        return
    process.terminate()
    try:
        process.wait(timeout=STOP_TIMEOUT)
    except subprocess.TimeoutExpired:
        process.send_signal(signal.SIGKILL)
        process.wait(timeout=5)
    _process = None
    _started.clear()


def start(engine: str, model_file: str, device: str) -> None:
    """Start the chosen engine with the chosen model, replacing the one Marmalade started."""
    global _process
    if engine != "llama.cpp":
        raise EngineBusy(strata_problem() or "That engine cannot be started yet.")
    build = find_llama()
    if build is None:
        raise EngineBusy("llama.cpp is not installed in Marmalade's data folder.")
    model = next((m for m in list_models() if m.file == model_file), None)
    if model is None:
        raise EngineBusy("That model file is not in the models folder.")
    problem = fit_problem(model, device)
    if problem:
        raise EngineBusy(problem)

    stop()
    port = _port()
    if _port_in_use(port):
        raise EngineBusy(
            f"Something else is already using port {port}, probably an engine you started "
            "yourself. Stop it first, then try again."
        )

    environment = dict(os.environ)
    libraries = [str(path) for path in build.libraries]
    if environment.get("LD_LIBRARY_PATH"):
        libraries.append(environment["LD_LIBRARY_PATH"])
    environment["LD_LIBRARY_PATH"] = ":".join(libraries)
    command = [
        str(build.binary),
        "-m",
        str(models_dir() / model.file),
        "--host",
        "127.0.0.1",
        "--port",
        str(port),
        "-c",
        "8192",
        "--jinja",
        "-ngl",
        "99" if device == "gpu" else "0",
        "-t",
        "8",
    ]
    with open(log_path(), "wb") as log:
        _process = subprocess.Popen(
            command, stdout=log, stderr=subprocess.STDOUT, env=environment, start_new_session=True
        )
    _started.update({"engine": engine, "model": model.file, "device": device})

    saved = settings.load()
    settings.save(
        saved.model_copy(update={"engine": "llama.cpp", "model_file": model.file, "device": device})
    )
