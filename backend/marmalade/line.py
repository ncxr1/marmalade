# SPDX-License-Identifier: AGPL-3.0-or-later
"""Waiting for a turn at a service that only takes so many requests at once.

That shows when it turns one down while others are under way. The rest then wait until one ends.
Questions to a model and web searches at the same address share a line.
"""

import threading
import time
from collections import defaultdict
from dataclasses import dataclass, field

import anyio

LOOK = 0.2  # seconds between looks at whether it is this one's turn
ONE_MORE = 15.0  # seconds after a refusal before it is tried whether another one fits


@dataclass
class Line:
    going: int = 0
    waiting: int = 0
    most: int | None = None
    settled: float = 0  # when that number last changed
    lock: threading.Lock = field(default_factory=threading.Lock)

    def _goes(self) -> bool:
        with self.lock:
            if self.most is not None and self.going >= self.most:
                if time.monotonic() - self.settled <= ONE_MORE:
                    return False
                self.most, self.settled = self.most + 1, time.monotonic()
            self.going += 1
            self.waiting -= 1
            return True

    def _joins(self) -> None:
        with self.lock:
            self.waiting += 1

    def _gives_up(self) -> None:
        with self.lock:
            self.waiting -= 1

    async def enter(self) -> None:
        self._joins()
        try:
            while not self._goes():
                await anyio.sleep(LOOK)
        except BaseException:
            self._gives_up()
            raise

    def enter_in_thread(self) -> None:
        self._joins()
        while not self._goes():
            time.sleep(LOOK)

    def leave(self, turned_down: bool = False) -> bool:
        """Returns whether waiting for another to end may help."""
        with self.lock:
            self.going -= 1
            if turned_down and self.going:
                self.most, self.settled = self.going, time.monotonic()
            elif not self.going and not self.waiting:
                self.most = None  # it may take more another time
            return self.going > 0


_lines: defaultdict[str, Line] = defaultdict(Line)


def at(address: str) -> Line:
    return _lines[address]
