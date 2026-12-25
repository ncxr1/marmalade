# SPDX-License-Identifier: AGPL-3.0-or-later
"""Talking to the engine through its OpenAI-compatible API: llama.cpp, Strata or an online one."""

import json
import time
from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from typing import Any, cast

import anyio
import httpx2

from marmalade.gguf import template_abilities
from marmalade.plan import is_local

Json = dict[str, Any]
BUSY_WAITS = (1.0, 3.0, 6.0)  # seconds between tries when a service says it is too busy
ASK_AGAIN = 60.0  # seconds before an online service is asked what it offers again
RETRY = 10.0  # the same, after it didn't answer


class EngineError(Exception):
    """The engine could not be reached or refused the request."""


@dataclass
class ToolPart:
    """A piece of a tool call. The engine sends the arguments bit by bit."""

    index: int
    id: str = ""
    name: str = ""
    arguments: str = ""


@dataclass
class Delta:
    content: str = ""
    reasoning: str = ""
    tools: list[ToolPart] = field(default_factory=list[ToolPart])
    cut_off: bool = False  # the reply hit the length limit


@dataclass(frozen=True)
class Target:
    """Which engine to talk to."""

    url: str
    model: str | None = None  # by the engine's own name for it, for one that offers several
    key: str | None = field(default=None, repr=False)

    def headers(self) -> dict[str, str]:
        return {"Authorization": f"Bearer {self.key}"} if self.key else {}


@dataclass(frozen=True)
class Request:
    """One question to the engine."""

    target: Target
    messages: list[Json]
    temperature: float
    thinking: bool
    max_tokens: int
    tools: list[Json] = field(default_factory=list[Json])
    may_call: bool = True  # false: the tools are only there for the earlier calls to make sense

    def body(self) -> Json:
        body: Json = {
            "messages": self.messages,
            "stream": True,
            "temperature": self.temperature,
            "max_tokens": self.max_tokens,
            "cache_prompt": True,
            "chat_template_kwargs": {"enable_thinking": self.thinking},
        }
        if self.target.model:
            body["model"] = self.target.model
        if self.tools:
            body["tools"] = self.tools
            body["tool_choice"] = "auto" if self.may_call else "none"
        return body


def parse_chunk(data: str) -> Delta | None:
    """Turn one streamed `data:` payload into what it adds, if anything."""
    chunk: Json = json.loads(data)
    error: Any = chunk.get("error")
    if error:
        details = cast(Json, error) if isinstance(error, dict) else {"message": error}
        raise EngineError(f"The engine stopped: {str(details.get('message'))[:300]}")
    choices: list[Json] = chunk.get("choices") or []
    if not choices:
        return None
    delta: Json = choices[0].get("delta") or {}
    calls: list[Json] = delta.get("tool_calls") or []
    parts = [
        ToolPart(
            index=int(call.get("index") or 0),
            id=str(call.get("id") or ""),
            name=str(call.get("function", {}).get("name") or ""),
            arguments=str(call.get("function", {}).get("arguments") or ""),
        )
        for call in calls
    ]
    found = Delta(
        content=delta.get("content") or "",
        reasoning=delta.get("reasoning_content") or delta.get("reasoning") or "",
        tools=parts,
        cut_off=choices[0].get("finish_reason") == "length",
    )
    return found if found.content or found.reasoning or found.tools or found.cut_off else None


def _refusal(status: int, body: str, target: Target) -> EngineError:
    lowered = body.lower()
    if status in (401, 403):
        return EngineError(f"{_key_problem(target)} Go to Settings, Model.")
    if status == 429:
        return EngineError(
            "The service says there are too many requests on your account right now. Try again in "
            "a moment."
        )
    if "context" in lowered and ("exceed" in lowered or "larger" in lowered):
        return EngineError(
            "This chat is too long for the model's conversation length. Start a new chat or "
            "raise it in Settings, Model."
        )
    try:
        body = str(json.loads(body)["error"]["message"])
    except (ValueError, KeyError, TypeError):
        pass
    return EngineError(f"The engine answered {status}: {body[:300]}")


def _key_problem(target: Target) -> str:
    if target.key:
        return "Your key wasn't accepted."
    return "This service needs your key."


def _unreachable(target: Target) -> str:
    if is_local(target.url):
        return f"Can't reach the engine at {target.url}. Is it running?"
    return f"Can't reach {target.url}. Check your internet connection."


async def stream_chat(request: Request) -> AsyncIterator[Delta]:
    target, waits = request.target, iter(BUSY_WAITS)
    timeout = httpx2.Timeout(connect=5, read=600, write=30, pool=5)
    try:
        async with httpx2.AsyncClient(timeout=timeout, headers=target.headers()) as client:
            while True:
                async with client.stream(
                    "POST", f"{target.url}/chat/completions", json=request.body()
                ) as response:
                    wait = next(waits, None) if response.status_code == 429 else None
                    if response.status_code != 200 and wait is None:
                        body = (await response.aread()).decode(errors="replace")
                        raise _refusal(response.status_code, body, target)
                    if wait is None:
                        async for line in response.aiter_lines():
                            if not line.startswith("data:"):
                                continue
                            data = line.removeprefix("data:").strip()
                            if data == "[DONE]":
                                return
                            delta = parse_chunk(data)
                            if delta is not None:
                                yield delta
                        return
                await anyio.sleep(wait)
    except httpx2.HTTPError as error:
        raise EngineError(_unreachable(target)) from error


@dataclass(frozen=True)
class Offer:
    """One model an engine has. None: it doesn't say."""

    id: str
    name: str
    context: int | None = None
    tools: bool | None = None
    thinking: bool | None = None


@dataclass(frozen=True)
class EngineInfo:
    """What the engine that is answering right now says about itself. None: it doesn't say."""

    online: bool = False
    model: str | None = None
    context: int | None = None
    tools: bool | None = None
    thinking: bool | None = None
    model_id: str | None = None  # the engine's own name for the model
    offers: tuple[Offer, ...] = ()
    problem: str | None = None  # why it isn't online


def parse_models(data: Json) -> tuple[Offer, ...]:
    """The models in the engine's /models answer. A file is named without its folder and ending."""
    found: list[Offer] = []
    listed: list[Json] = data.get("data") or []
    for entry in listed:
        model_id = str(entry.get("id") or "")
        name = model_id.replace("\\", "/").rsplit("/", 1)[-1].removesuffix(".gguf")
        if not name:
            continue
        context, can = entry.get("context_length"), entry.get("capabilities")
        abilities = cast(Json, can) if isinstance(can, dict) else {}
        tools, thinking = abilities.get("tools"), abilities.get("reasoning")
        found.append(
            Offer(
                model_id,
                name,
                context if isinstance(context, int) and context > 0 else None,
                tools if isinstance(tools, bool) else None,
                thinking if isinstance(thinking, bool) else None,
            )
        )
    return tuple(found)


def parse_props(data: Json) -> tuple[int | None, str | None]:
    """The conversation length and chat template from llama.cpp's /props answer."""
    generation: Json = data.get("default_generation_settings") or {}
    context = generation.get("n_ctx") or data.get("n_ctx")
    template = data.get("chat_template")
    return (
        int(context) if isinstance(context, int) and context > 0 else None,
        template if isinstance(template, str) and template else None,
    )


async def _ask(target: Target) -> EngineInfo:
    local = is_local(target.url)
    context: int | None = None
    template: str | None = None
    try:
        async with httpx2.AsyncClient(
            timeout=httpx2.Timeout(2 if local else 8), headers=target.headers()
        ) as client:
            response = await client.get(f"{target.url}/models")
            if response.status_code in (401, 403):
                return EngineInfo(problem=_key_problem(target))
            if response.status_code != 200:
                return EngineInfo(problem=f"{target.url} answered {response.status_code}.")
            offers = parse_models(response.json())
            if local:
                try:  # only llama.cpp has this one
                    props = await client.get(f"{target.url.removesuffix('/v1')}/props")
                    if props.status_code == 200:
                        context, template = parse_props(props.json())
                except (httpx2.HTTPError, ValueError, AttributeError):
                    pass
    except (httpx2.HTTPError, ValueError, AttributeError):
        return EngineInfo(problem=_unreachable(target))
    if not offers:
        return EngineInfo(online=True)
    used = next((o for o in offers if o.id == target.model), offers[0])
    tools, thinking = template_abilities(template) if template else (used.tools, used.thinking)
    return EngineInfo(True, used.name, context or used.context, tools, thinking, used.id, offers)


_latest: tuple[Target, float, EngineInfo] | None = None


async def engine_info(target: Target) -> EngineInfo:
    """Whether the engine answers, which model it uses and what that model can do.

    The screen asks every few seconds. That is fine for an engine on this computer, but an online
    service only gets the question once in a while.
    """
    global _latest
    if is_local(target.url):
        return await _ask(target)
    if _latest and _latest[0] == target and time.monotonic() < _latest[1]:
        return _latest[2]
    info = await _ask(target)
    _latest = (target, time.monotonic() + (ASK_AGAIN if info.online else RETRY), info)
    return info
