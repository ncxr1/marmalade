# SPDX-License-Identifier: AGPL-3.0-or-later
"""What the app needs Python for: Yahoo Finance, and the sealed box for programs a model writes.

The app starts this when it first needs it (native/engine/helper.cpp). Each line it sends is a job
and each line it gets back is an answer, in whatever order they are done.
"""

import json
import math
import os
import sys
import threading
from concurrent.futures import ThreadPoolExecutor
from typing import Any, cast


def _run(code: str) -> dict[str, Any]:
    from marmalade import sandbox

    done = sandbox.run_python(code)
    return {"output": done.output, "ok": done.ok}


def _work(what: str, given: list[Any]) -> Any:
    if what == "run":
        return _run(*given)
    from marmalade import yahoo  # only here, as it takes a while to load

    return getattr(yahoo, what)(*given)


def plain(value: Any) -> Any:
    """The same with only what JSON has a word for."""
    if isinstance(value, dict):
        return {str(k): plain(v) for k, v in cast(dict[Any, Any], value).items()}
    if isinstance(value, list | tuple):
        return [plain(v) for v in cast(list[Any], value)]
    if isinstance(value, float):
        return float(value) if math.isfinite(value) else None
    return value if isinstance(value, str | int | None) else str(value)


def main() -> None:
    answers, sys.stdout = sys.stdout, sys.stderr  # nothing else may print between the answers
    turn = threading.Lock()

    def do(job: dict[str, Any]) -> None:
        try:
            answer = {"value": plain(_work(job["what"], job["given"]))}
        except Exception as error:
            answer = {"error": f"{type(error).__name__}: {error}"}
        with turn:
            print(json.dumps({"id": job["id"], **answer}), file=answers, flush=True)

    with ThreadPoolExecutor(8) as pool:
        for line in sys.stdin:
            pool.submit(do, json.loads(line))
        os._exit(0)  # the app is gone, so nobody waits for the rest


if __name__ == "__main__":
    main()
