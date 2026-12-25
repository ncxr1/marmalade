# SPDX-License-Identifier: AGPL-3.0-or-later
"""Talking to the local engine (llama.cpp, Strata) through its OpenAI-compatible API."""

import json
from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from typing import Any, cast

import httpx2

from marmalade.gguf import template_abilities

Json = dict[str, Any]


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
class Request:
    """One question to the engine."""

    url: str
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


def _refusal(status: int, body: str) -> EngineError:
    lowered = body.lower()
    if "context" in lowered and ("exceed" in lowered or "larger" in lowered):
        return EngineError(
            "This chat is too long for the model's conversation length. Start a new chat or "
            "raise it in Settings, Model."
        )
    return EngineError(f"The engine answered {status}: {body[:300]}")


async def stream_chat(request: Request) -> AsyncIterator[Delta]:
    timeout = httpx2.Timeout(connect=5, read=600, write=30, pool=5)
    try:
        async with httpx2.AsyncClient(timeout=timeout) as client:
            async with client.stream(
                "POST", f"{request.url}/chat/completions", json=request.body()
            ) as response:
                if response.status_code != 200:
                    body = (await response.aread()).decode(errors="replace")
                    raise _refusal(response.status_code, body)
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
        raise EngineError(f"Can't reach the engine at {request.url}. Is it running?") from error


@dataclass(frozen=True)
class EngineInfo:
    """What the engine that is answering right now says about itself. None: it doesn't say."""

    online: bool = False
    model: str | None = None
    context: int | None = None
    tools: bool | None = None
    thinking: bool | None = None


def parse_models(data: Json) -> str | None:
    """The name of the loaded model from the engine's /models answer, without the file ending."""
    models: list[Json] = data.get("data") or []
    if not models:
        return None
    name = str(models[0].get("id") or "").replace("\\", "/").rsplit("/", 1)[-1]
    return name.removesuffix(".gguf") or None


def parse_props(data: Json) -> tuple[int | None, str | None]:
    """The conversation length and chat template from llama.cpp's /props answer."""
    generation: Json = data.get("default_generation_settings") or {}
    context = generation.get("n_ctx") or data.get("n_ctx")
    template = data.get("chat_template")
    return (
        int(context) if isinstance(context, int) and context > 0 else None,
        template if isinstance(template, str) and template else None,
    )


async def engine_info(url: str) -> EngineInfo:
    """Whether the engine answers, which model it has loaded and what that model can do."""
    try:
        async with httpx2.AsyncClient(timeout=httpx2.Timeout(2)) as client:
            response = await client.get(f"{url}/models")
            if response.status_code != 200:
                return EngineInfo()
            model = parse_models(response.json())
            context: int | None = None
            template: str | None = None
            try:  # only llama.cpp has this one
                props = await client.get(f"{url.removesuffix('/v1')}/props")
                if props.status_code == 200:
                    context, template = parse_props(props.json())
            except (httpx2.HTTPError, ValueError, AttributeError):
                pass
    except (httpx2.HTTPError, ValueError, AttributeError):
        return EngineInfo()
    tools, thinking = template_abilities(template) if template else (None, None)
    return EngineInfo(True, model, context, tools, thinking)
