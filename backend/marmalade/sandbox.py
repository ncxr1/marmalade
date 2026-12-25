# SPDX-License-Identifier: AGPL-3.0-or-later
"""Run model-written Python in a locked-down bubblewrap sandbox.

The code sees a read-only copy of /usr and an empty scratch /tmp. It has no network, no home
folder, no other processes, no environment variables, and it dies with the runner. CPU time,
memory, output size and the number of tasks it may start are capped, and a syscall filter blocks
calls that load kernel code, mount, trace other programs or create namespaces. If anything the
sandbox needs is missing nothing runs: there is no unsandboxed fallback.
"""

import functools
import os
import shutil
import signal
import subprocess
import tempfile
from dataclasses import dataclass

from marmalade import seccomp

PYTHON = "/usr/bin/python3"
TIMEOUT_SECONDS = 10
MEMORY_BYTES = 1 << 30
OUTPUT_LIMIT_BYTES = 1 << 20
FEEDBACK_CHARS = 4000
MAX_TASKS = 32


@dataclass(frozen=True)
class SandboxResult:
    output: str
    ok: bool
    reason: str = ""


@functools.cache
def _task_cap_works() -> bool:
    """True when systemd can run a program under a cap on how many tasks it may start."""
    if not shutil.which("systemd-run"):
        return False
    probe = subprocess.run(
        ["systemd-run", "--user", "--scope", "--quiet", "-p", "TasksMax=8", "true"],
        capture_output=True,
        check=False,
    )
    return probe.returncode == 0


def available() -> bool:
    return bool(
        shutil.which("bwrap")
        and shutil.which("prlimit")
        and os.path.exists(PYTHON)
        and seccomp.supported()
        and _task_cap_works()
    )


def _command(filter_fd: int) -> list[str]:
    args = [
        "systemd-run",
        "--user",
        "--scope",
        "--quiet",
        "-p",
        f"TasksMax={MAX_TASKS}",
        "--",
        "prlimit",
        f"--as={MEMORY_BYTES}",
        f"--cpu={TIMEOUT_SECONDS}",
        f"--fsize={OUTPUT_LIMIT_BYTES}",
        "--nofile=64",
        "--",
        "bwrap",
        "--die-with-parent",
        "--new-session",
        "--unshare-all",
        "--seccomp",
        str(filter_fd),
        "--cap-drop",
        "ALL",
        "--clearenv",
        "--ro-bind",
        "/usr",
        "/usr",
        "--symlink",
        "usr/bin",
        "/bin",
        "--symlink",
        "usr/lib",
        "/lib",
    ]
    if os.path.isdir("/usr/lib64"):
        args += ["--symlink", "usr/lib64", "/lib64"]
    args += [
        "--proc",
        "/proc",
        "--dev",
        "/dev",
        "--tmpfs",
        "/tmp",
        "--chdir",
        "/tmp",
        "--setenv",
        "PATH",
        "/usr/bin",
        "--setenv",
        "HOME",
        "/tmp",
        "--setenv",
        "LANG",
        "C.UTF-8",
        "--setenv",
        "PYTHONDONTWRITEBYTECODE",
        "1",
        PYTHON,
        "-I",
        "-",
    ]
    return args


def run_python(code: str, timeout: float = TIMEOUT_SECONDS + 5) -> SandboxResult:
    """Execute `code` and return what it printed, trimmed to what a model should read."""
    if not available():
        raise RuntimeError(
            "bubblewrap, prlimit and systemd-run (user) on x86-64 are required to run model code"
        )
    filter_fd = os.memfd_create("seccomp")
    os.write(filter_fd, seccomp.build_filter())
    os.lseek(filter_fd, 0, os.SEEK_SET)
    with tempfile.TemporaryFile() as capture:
        process = subprocess.Popen(
            _command(filter_fd),
            stdin=subprocess.PIPE,
            stdout=capture,
            stderr=subprocess.STDOUT,
            start_new_session=True,
            pass_fds=(filter_fd,),
        )
        reason = ""
        try:
            process.communicate(code.encode(), timeout=timeout)
        except subprocess.TimeoutExpired:
            os.killpg(process.pid, signal.SIGKILL)
            process.communicate()
            reason = "timed out"
        os.close(filter_fd)
        capture.seek(0)
        raw = capture.read(OUTPUT_LIMIT_BYTES + 1).decode("utf-8", "replace")
    if not reason:
        reason = _reason(process.returncode, raw)
    text = raw.strip()
    if len(text) > FEEDBACK_CHARS:
        text = text[:FEEDBACK_CHARS] + "\n... (output cut)"
    if not text:
        text = "(no output)"
    if reason:
        note = f"(stopped: {reason})"
        text = note if text == "(no output)" else f"{text}\n{note}"
    return SandboxResult(text, process.returncode == 0 and not reason, reason)


def _reason(returncode: int, raw: str) -> str:
    """Why the program was stopped, if a limit stopped it. bwrap reports 128 + the signal."""
    if len(raw) > OUTPUT_LIMIT_BYTES or returncode in (128 + signal.SIGXFSZ, 120):
        return "printed too much"
    if returncode in (128 + signal.SIGXCPU, 128 + signal.SIGKILL):
        return "ran out of CPU time"
    if "MemoryError" in raw:
        return "used too much memory"
    return ""
