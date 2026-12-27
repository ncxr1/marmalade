# SPDX-License-Identifier: AGPL-3.0-or-later
"""Run model-written Python sealed off from the computer.

The program runs in a Python built for WebAssembly, which can reach nothing it isn't handed. It
gets Python's own library to read and a place to print, so there are no files, no network and no
other programs. Time, memory and output are capped. The build fetches that Python (see
native/CMakeLists.txt). Without it nothing runs: there is no fallback outside the box.
"""

import threading
from dataclasses import dataclass
from pathlib import Path
from typing import Any

HOME = Path(__file__).resolve().parents[1] / "wasi-python"
TIMEOUT_SECONDS = 20
MEMORY_BYTES = 1 << 30
OUTPUT_LIMIT_BYTES = 1 << 20
FEEDBACK_CHARS = 4000
NOT_SUPPORTED = 58  # what WASI calls ENOTSUP


@dataclass(frozen=True)
class SandboxResult:
    output: str
    ok: bool
    reason: str = ""


def available() -> bool:
    return (HOME / "python.wasm").is_file()


def _run(code: str, timeout: float, printed: bytearray) -> str:
    """Run it to its end. Gives why it ended, or nothing if all went well."""
    import wasmtime  # only here, as it takes a while to load

    config = wasmtime.Config()
    config.epoch_interruption = True
    config.cache = True  # the first run on a computer takes a second longer
    # The clock that stops a program belongs to the engine, so each run has its own.
    engine = wasmtime.Engine(config)
    module = wasmtime.Module.from_file(  # pyright: ignore[reportUnknownMemberType]
        engine, str(HOME / "python.wasm")
    )

    def take(data: bytes) -> int:
        printed.extend(data)
        if len(printed) > OUTPUT_LIMIT_BYTES:
            engine.increment_epoch()
        return len(data)

    box = wasmtime.WasiConfig()
    box.argv = ["python", "-I", "-B", "-c", code]
    box.env = [("PYTHONHOME", "/")]
    box.preopen_dir(str(HOME / "lib"), "/lib", False)
    box.stdout_custom = take
    box.stderr_custom = take

    linker = wasmtime.Linker(engine)
    linker.define_wasi()
    # The clock can't stop a program that sleeps, so there is no sleeping.
    linker.allow_shadowing = True
    whole = wasmtime.ValType.i32()
    linker.define_func(
        "wasi_snapshot_preview1",
        "poll_oneoff",
        wasmtime.FuncType([whole] * 4, [whole]),
        lambda *_: NOT_SUPPORTED,
    )
    store = wasmtime.Store(engine)
    store.set_limits(memory_size=MEMORY_BYTES)
    store.set_wasi(box)
    store.set_epoch_deadline(1)
    clock = threading.Timer(timeout, engine.increment_epoch)
    clock.start()
    try:
        start: Any = linker.instantiate(store, module).exports(store)["_start"]
        start(store)
    except wasmtime.ExitTrap as end:
        return "failed" if end.code else ""
    except wasmtime.Trap as stop:
        return "timed out" if stop.trap_code == wasmtime.TrapCode.INTERRUPT else "failed"
    finally:
        clock.cancel()
        store.close()
    return ""


def run_python(code: str, timeout: float = TIMEOUT_SECONDS) -> SandboxResult:
    """Execute `code` and return what it printed, trimmed to what a model should read."""
    if not available():
        raise RuntimeError(f"The Python that runs model code is missing from {HOME}")
    printed = bytearray()
    ended = _run(code, timeout, printed)
    raw = printed.decode("utf-8", "replace")
    text = raw.strip()
    reason = "" if ended == "failed" else ended
    if len(printed) > OUTPUT_LIMIT_BYTES:
        reason = "printed too much"
    elif ended and "MemoryError" in raw:
        reason = "used too much memory"
    if len(text) > FEEDBACK_CHARS:
        text = text[:FEEDBACK_CHARS] + "\n... (output cut)"
    if not text:
        text = "(no output)"
    if reason:
        note = f"(stopped: {reason})"
        text = note if text == "(no output)" else f"{text}\n{note}"
    return SandboxResult(text, not ended and not reason, reason)
