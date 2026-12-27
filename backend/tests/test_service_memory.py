# SPDX-License-Identifier: AGPL-3.0-or-later
import asyncio

import pytest

from marmalade import engine
from marmalade.engine import EngineInfo, Offer
from marmalade.wire import Target

FAR = Target("https://models.example/v1", "big", "key")


def test_nobody_waits_for_a_service_that_answered_before(monkeypatch: pytest.MonkeyPatch) -> None:
    asked: list[Target] = []
    now = EngineInfo(True, "big", 1000, model_id="big", offers=(Offer("big", "Big", tools=True),))

    async def ask(target: Target) -> EngineInfo:
        asked.append(target)
        return now

    async def go() -> None:
        nonlocal now
        first = now
        assert await engine.engine_info(FAR) == first

        # Marmalade is opened again, and the service has changed since.
        engine._latest = None  # pyright: ignore[reportPrivateUsage]
        now = EngineInfo(True, "big", 2000, model_id="big")
        assert await engine.engine_info(FAR) == first
        assert len(asked) == 1
        await asyncio.sleep(0)
        assert await engine.engine_info(FAR) == now
        assert len(asked) == 2

        # Another key is another question, and a service that is down is asked again.
        now = EngineInfo(problem="down")
        other = Target(FAR.url, FAR.model, "other")
        assert await engine.engine_info(other) == now

    monkeypatch.setattr(engine, "_ask", ask)
    asyncio.run(go())
