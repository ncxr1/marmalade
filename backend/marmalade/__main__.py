# SPDX-License-Identifier: AGPL-3.0-or-later
"""Runs Marmalade's server: `python -m marmalade`. With --window it stops when its input closes,
which happens however the window that started it goes away, on any system."""

import gc

gc.disable()  # nothing can be cleaned up while everything loads, and looking takes time

import argparse  # noqa: E402
import os  # noqa: E402
import threading  # noqa: E402

import uvicorn  # noqa: E402

from marmalade.main import app  # noqa: E402

gc.freeze()
gc.enable()


def _follow_window(server: uvicorn.Server) -> None:
    while os.read(0, 1024):
        pass
    server.should_exit = True


def main() -> None:
    ask = argparse.ArgumentParser(prog="marmalade")
    ask.add_argument("--port", type=int, default=8000)
    ask.add_argument("--window", action="store_true")
    chosen = ask.parse_args()
    # An answer that is still being written doesn't hold up closing.
    config = uvicorn.Config(app, host="127.0.0.1", port=chosen.port, timeout_graceful_shutdown=2)
    server = uvicorn.Server(config)
    if chosen.window:
        threading.Thread(target=_follow_window, args=(server,), daemon=True).start()
    server.run()


if __name__ == "__main__":
    main()
