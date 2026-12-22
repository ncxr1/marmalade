# SPDX-License-Identifier: AGPL-3.0-or-later
"""Talking to the local engine (llama.cpp, Strata) through its OpenAI-compatible API."""

import json
from collections.abc import AsyncIterator
from dataclasses import dataclass
from typing import Any

import httpx2

from marmalade import settings


class EngineError(Exception):
    """The engine could not be reached or refused the request."""


@dataclass
class Delta:
    content: str = ""
    reasoning: str = ""


def parse_chunk(data: str) -> Delta | None:
    """Turn one streamed `data:` payload into the text it adds, if any."""
    chunk: dict[str, Any] = json.loads(data)
    choices: list[dict[str, Any]] = chunk.get("choices") or []
    if not choices:
        return None
    delta: dict[str, Any] = choices[0].get("delta") or {}
    content: str = delta.get("content") or ""
    reasoning: str = delta.get("reasoning_content") or delta.get("reasoning") or ""
    if not content and not reasoning:
        return None
    return Delta(content=content, reasoning=reasoning)


async def stream_chat(messages: list[dict[str, str]]) -> AsyncIterator[Delta]:
    current = settings.load()
    timeout = httpx2.Timeout(connect=5, read=600, write=30, pool=5)
    try:
        async with httpx2.AsyncClient(timeout=timeout) as client:
            async with client.stream(
                "POST",
                f"{current.engine_url}/chat/completions",
                json={
                    "messages": messages,
                    "stream": True,
                    "temperature": current.temperature,
                    "chat_template_kwargs": {"enable_thinking": current.thinking},
                },
            ) as response:
                if response.status_code != 200:
                    body = (await response.aread()).decode(errors="replace")[:300]
                    raise EngineError(f"The engine answered {response.status_code}: {body}")
                async for line in response.aiter_lines():
                    if not line.startswith("data:"):
                        continue
                    data = line.removeprefix("data:").strip()
                    if data == "[DONE]":
                        return
                    delta = parse_chunk(data)
                    if delta is not None:
                        yield delta
    except httpx2.HTTPError as error:
        raise EngineError(
            f"Can't reach the engine at {current.engine_url}. Is it running?"
        ) from error


def parse_models(data: dict[str, Any]) -> str | None:
    """The name of the loaded model from the engine's /models answer, without the file ending."""
    models: list[dict[str, Any]] = data.get("data") or []
    if not models:
        return None
    name = str(models[0].get("id") or "").replace("\\", "/").rsplit("/", 1)[-1]
    return name.removesuffix(".gguf") or None


async def engine_info() -> tuple[bool, str | None]:
    """Whether the engine answers, and which model it has loaded."""
    try:
        async with httpx2.AsyncClient(timeout=httpx2.Timeout(2)) as client:
            response = await client.get(f"{settings.load().engine_url}/models")
        if response.status_code != 200:
            return False, None
        return True, parse_models(response.json())
    except (httpx2.HTTPError, ValueError):
        return False, None
