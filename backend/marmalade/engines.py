# SPDX-License-Identifier: AGPL-3.0-or-later
"""Finding, starting and stopping the local engine.

Marmalade only ever stops an engine that it started itself. Only one runs at a time:
starting a new one waits for the old one to exit first.
"""

import os
import shutil
import socket
import subprocess
import sys
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlparse

from marmalade import hardware, settings
from marmalade.config import data_dir, engine_url
from marmalade.gguf import model_facts
from marmalade.plan import EnginePlan, Model, away, plan_engine

WINDOWS = sys.platform == "win32"
SERVER = "llama-server.exe" if WINDOWS else "llama-server"
LIBRARIES = "PATH" if WINDOWS else "LD_LIBRARY_PATH"  # where programs look for their libraries
STOP_TIMEOUT = 20.0


class EngineBusy(Exception):
    """The engine could not be started or stopped. The message is meant for the user."""


@dataclass
class LlamaBuild:
    binary: Path
    libraries: list[Path]
    kind: str


@dataclass(frozen=True)
class Running:
    """What the engine Marmalade started was started with."""

    model: str
    context: int
    gpu_layers: int
    device: str
    needed: int  # MiB of memory it takes


_process: subprocess.Popen[bytes] | None = None
_running: Running | None = None
_lock = threading.RLock()
_last_used = 0.0


def touch() -> None:
    """Note that the engine is in use, for stopping it when idle."""
    global _last_used
    _last_used = time.monotonic()


def stop_if_idle(minutes: int) -> bool:
    """Stop an engine that nothing used for a while, to give its memory back."""
    if not minutes or not managed() or time.monotonic() - _last_used < minutes * 60:
        return False
    stop()
    return True


def models_dir() -> Path:
    return data_dir() / "models"


def open_models_dir() -> None:
    """Show the models folder in the computer's own file manager."""
    folder = models_dir()
    folder.mkdir(parents=True, exist_ok=True)
    try:
        if sys.platform == "win32":
            os.startfile(folder)
        else:
            opener = "open" if sys.platform == "darwin" else "xdg-open"
            subprocess.Popen([opener, str(folder)], start_new_session=True)
    except OSError as error:
        raise EngineBusy(f"Couldn't open it. The folder is {folder}.") from error


def list_models() -> list[Model]:
    folder = models_dir()
    if not folder.is_dir():
        return []
    return [
        Model(file=path.name, name=path.stem, size=path.stat().st_size, facts=model_facts(path))
        for path in sorted(folder.glob("*.gguf"))
    ]


def chosen_model(chosen: settings.Settings) -> Model | None:
    """The model that is set, or the only one there is."""
    models = list_models()
    match = next((m for m in models if m.file == chosen.model_file), None)
    return match or (models[0] if len(models) == 1 else None)


def find_llama() -> LlamaBuild | None:
    """The llama.cpp build to use: the CUDA build if it is installed, else the Vulkan one."""
    root = data_dir() / "engines" / "llama.cpp"
    cuda = root / "cuda"
    for folder in sorted(cuda.glob("llama-*"), reverse=True) if cuda.is_dir() else []:
        binary = folder / SERVER
        if binary.is_file():
            runtimes = [p for p in cuda.glob("cudart-*") if p.is_dir()]
            return LlamaBuild(binary, [*runtimes, folder], "CUDA")
    for folder in sorted(root.glob("llama-*"), reverse=True) if root.is_dir() else []:
        binary = folder / SERVER
        if binary.is_file():
            return LlamaBuild(binary, [folder], "Vulkan")
    return None


def _port(url: str) -> int:
    parsed = urlparse(url)
    return parsed.port or (443 if parsed.scheme == "https" else 80)


def _port_in_use(port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
        probe.settimeout(0.5)
        return probe.connect_ex(("127.0.0.1", port)) == 0


def managed() -> bool:
    return _process is not None and _process.poll() is None


def running() -> Running | None:
    return _running if managed() else None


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


def restart_reason(chosen: settings.Settings) -> str | None:
    """Why the running engine no longer matches the settings, or None if it does."""
    live = running()
    if live is None:
        return None
    if chosen.engine_source == "external":
        return None
    if chosen.model_file and chosen.model_file != live.model:
        return "A different model is chosen."
    if chosen.device == "cpu" and live.device != "cpu":
        return "It is still running on the graphics card."
    if chosen.device == "gpu" and live.device == "cpu":
        return "It is still running on the CPU."
    model = chosen_model(chosen)
    longest = model.facts.context if model and model.facts else None
    if chosen.context:
        wanted = min(chosen.context, longest) if longest else chosen.context
        if wanted != live.context:
            return "The conversation length changed."
    return None


def processes(chosen: settings.Settings) -> set[int]:
    """The processes of the engine on this computer, whoever started it."""
    if _process is not None and managed():
        return hardware.family({_process.pid})
    if away(chosen):
        return set()
    url = engine_url() if chosen.engine_source == "managed" else chosen.engine_url
    return hardware.family(hardware.listening(_port(url)))


def stop() -> None:
    """Stop the engine Marmalade started, and wait until it has exited."""
    global _process, _running
    with _lock:
        process, _process, _running = _process, None, None
        if process is None or process.poll() is not None:
            return
        process.terminate()
        try:
            process.wait(timeout=STOP_TIMEOUT)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait(timeout=5)


def _command(build: LlamaBuild, model: Model, plan: EnginePlan, port: int) -> list[str]:
    return [
        str(build.binary),
        "-m",
        str(models_dir() / model.file),
        "--host",
        "127.0.0.1",
        "--port",
        str(port),
        "-c",
        str(plan.context),
        "-np",
        "1",
        "--jinja",
        "-ngl",
        str(plan.gpu_layers),
        "-t",
        str(hardware.threads()),
    ]


def start(model_file: str | None = None) -> EnginePlan:
    """Start llama.cpp with the chosen model as planned from the settings, replacing the engine
    Marmalade started before."""
    global _process, _running
    with _lock:
        chosen = settings.load()
        if model_file:
            chosen = chosen.model_copy(update={"model_file": model_file})
        if chosen.engine_source == "external" and not model_file:
            raise EngineBusy("Marmalade is set to use an engine you run yourself.")
        build = find_llama()
        if build is None:
            raise EngineBusy("llama.cpp is not installed in Marmalade's data folder.")
        model = chosen_model(chosen)
        if model_file and (model is None or model.file != model_file):
            raise EngineBusy("That model file is not in the models folder.")
        if model is None:
            raise EngineBusy(
                "Choose a model in Settings, Model."
                if list_models()
                else f"There is no model yet. Put a GGUF file in {models_dir()}."
            )

        stop()  # first, so the memory it held counts as free
        plan = plan_engine(model, chosen, hardware.memory(fresh=True))
        if not plan.fits:
            raise EngineBusy(plan.problem or "That model does not fit.")
        port = _port(engine_url())
        if _port_in_use(port):
            raise EngineBusy(
                f"Something else is already using port {port}, probably an engine you started "
                "yourself. Stop it, or tell Marmalade to use it in Settings, Model."
            )

        environment = dict(os.environ)
        libraries = [str(path) for path in build.libraries]
        if environment.get(LIBRARIES):
            libraries.append(environment[LIBRARIES])
        environment[LIBRARIES] = os.pathsep.join(libraries)
        with open(log_path(), "wb") as log:
            _process = subprocess.Popen(
                _command(build, model, plan, port),
                stdin=subprocess.DEVNULL,
                stdout=log,
                stderr=subprocess.STDOUT,
                env=environment,
                start_new_session=True,
            )
        _running = Running(model.file, plan.context, plan.gpu_layers, plan.device, plan.needed)
        touch()
        settings.change({"model_file": model.file, "engine_source": "managed"})
        return plan


def others() -> list[str]:
    """Addresses of engines that are installed here and that the user starts themself."""
    strata = shutil.which("strata") or (Path.home() / ".local/bin/strata").is_file()
    return ["http://127.0.0.1:8089/v1"] if strata else []
