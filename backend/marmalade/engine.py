# SPDX-License-Identifier: AGPL-3.0-or-later
"""Talking to whatever runs the model, through the OpenAI-compatible API that engines and online
services share. What differs between them is settled in wire.py."""

import asyncio
import json
import re
import time
from collections.abc import AsyncIterator
from dataclasses import asdict, dataclass, replace
from typing import Any, cast

import anyio
import httpx2

from marmalade import config
from marmalade import line as lines
from marmalade.gguf import template_abilities
from marmalade.secrets_store import write_private
from marmalade.settings import is_local
from marmalade.wire import (
    Delta,
    EngineError,
    Json,
    Manner,
    Reader,
    Request,
    Target,
    TooLong,
    adapt,
    is_too_long,
    parse_chunk,
    service_says,
    stated_limit,
    write,
)

BUSY = {429, 502, 503, 529}
BUSY_WAITS = (1.0, 3.0, 6.0)  # seconds between tries when a service says it is too busy
LONGEST_WAIT = 20.0  # past this it is better to tell the user than to wait
ASK_AGAIN = 60.0  # seconds before an online service is asked what it offers again
RETRY = 10.0  # the same, after it didn't answer

# What was learned about a model while Marmalade is open: how it takes its questions, and how
# long a conversation it turned out to follow.
_manners: dict[tuple[str, str | None, bool | None], Manner] = {}
_lengths: dict[tuple[str, str | None], int] = {}


def _refusal(status: int, body: str, target: Target) -> EngineError:
    if status in (401, 403):
        return EngineError(f"{_key_problem(target)} Go to Settings, Model.")
    said = service_says(body)
    if status == 429:
        return EngineError(
            f"The service says there are too many requests right now. Try again in a moment. {said}"
        )
    if status in (400, 413, 422, 500) and is_too_long(body):
        return TooLong(stated_limit(body))
    return EngineError(f"The engine answered {status}: {said or 'it gave no reason'}")


def _key_problem(target: Target) -> str:
    if target.key:
        return "Your key wasn't accepted."
    return "This service needs your key."


def _unreachable(target: Target) -> str:
    if is_local(target.url):
        return f"Can't reach the engine at {target.url}. Is it running?"
    return f"Can't reach {target.url}. Check the address and your internet connection."


async def _pieces(response: httpx2.Response) -> AsyncIterator[Delta]:
    if "application/json" in response.headers.get("content-type", ""):  # it doesn't stream
        whole = parse_chunk((await response.aread()).decode(errors="replace"))
        if whole:
            yield whole
        return
    async for line in response.aiter_lines():
        if not line.startswith("data:"):
            continue
        data = line.removeprefix("data:").strip()
        if data == "[DONE]":
            return
        piece = parse_chunk(data)
        if piece:
            yield piece


async def stream_chat(request: Request) -> AsyncIterator[Delta]:
    """The model's answer as it comes in. If the model turns the request down, it is asked again
    in a way it takes, and that way is remembered."""
    target = request.target
    known = (target.url, target.model, request.thinking)
    manner = _manners.get(known) or Manner(form="text" if request.tools_in_text else "native")
    names = {str(tool["function"]["name"]) for tool in request.tools}
    waits = iter(BUSY_WAITS)
    timeout = httpx2.Timeout(connect=10, read=600, write=60, pool=10)
    line, inside = lines.at(target.url), False
    try:
        async with httpx2.AsyncClient(timeout=timeout, headers=target.headers()) as client:
            while True:
                body = write(request, manner)
                wait: float | None = None
                await line.enter()
                inside = True
                async with client.stream(
                    "POST", f"{target.url}/chat/completions", json=body
                ) as response:
                    status = response.status_code
                    if status == 200:
                        reader, begun = Reader(names), False
                        try:
                            async for piece in _pieces(response):
                                for delta in reader.read(piece):
                                    if not begun:
                                        begun, _manners[known] = True, manner
                                    yield delta
                            for delta in reader.end():
                                yield delta
                            return
                        except EngineError as error:
                            if begun:
                                raise
                            status, said = 400, str(error)  # a refusal sent as an answer
                    else:
                        said = (await response.aread()).decode(errors="replace")
                        if status in BUSY:
                            inside = False
                            if line.leave(turned_down=True):
                                continue
                            wait = next(waits, None)
                            asked = response.headers.get("retry-after", "")
                            if wait is not None and re.fullmatch(r"\d+(\.\d+)?", asked):
                                wait = max(wait, float(asked))
                if inside:
                    inside = False
                    line.leave()
                if wait is not None and wait <= LONGEST_WAIT:
                    await anyio.sleep(wait)
                    continue
                changed = adapt(manner, body, status, said)
                if changed is None:
                    raise _refusal(status, said, target)
                manner = changed
    except httpx2.HTTPError as error:
        raise EngineError(_unreachable(target)) from error
    finally:
        if inside:
            line.leave()


def learn_length(target: Target, length: int) -> None:
    """Remember that a model follows no more than this."""
    _lengths[target.url, target.model] = length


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


CONTEXT_FIELDS = ("context_length", "max_model_len", "context_window", "max_context_length")


def _can(entry: Json, *names: str) -> bool | None:
    """Whether a model has an ability, from the lists or the yes and no that services give."""
    listed = [entry.get("capabilities"), entry.get("supported_parameters")]
    for given in listed:
        if isinstance(given, list) and given:
            return any(name in given for name in names)
        if isinstance(given, dict):
            answers = [cast(Json, given).get(name) for name in names]
            stated = [answer for answer in answers if isinstance(answer, bool)]
            if stated:
                return any(stated)
    return None


def _writes_text(entry: Json) -> bool:
    """False for models that make pictures, sound or search vectors, as far as the service says."""
    architecture = cast(Json, entry.get("architecture") or {})
    makes = architecture.get("output_modalities")
    if isinstance(makes, list) and makes and "text" not in makes:
        return False
    if _can(entry, "completion_chat", "completion", "chat") is False and isinstance(
        entry.get("capabilities"), dict
    ):
        return False
    kind = str(entry.get("type") or "").lower()
    return not any(word in kind for word in ("embed", "image", "audio", "rerank", "moderation"))


def parse_models(data: Any) -> tuple[Offer, ...]:
    """The models in the engine's /models answer. A file is named without its folder and ending."""
    listed: Any = cast(Json, data).get("data") if isinstance(data, dict) else data
    found: list[Offer] = []
    for entry in cast(list[Any], listed) if isinstance(listed, list) else []:
        if not isinstance(entry, dict) or not _writes_text(cast(Json, entry)):
            continue
        one = cast(Json, entry)
        model_id = str(one.get("id") or "")
        name = model_id.replace("\\", "/").rsplit("/", 1)[-1].removesuffix(".gguf")
        if not name:
            continue
        lengths = (one.get(key) for key in CONTEXT_FIELDS)
        found.append(
            Offer(
                model_id,
                str(one.get("display_name") or name),
                next((n for n in lengths if isinstance(n, int) and n > 0), None),
                _can(one, "tools", "function_calling", "tool_use"),
                _can(one, "reasoning", "thinking", "reasoning_effort"),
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
            if response.status_code in (404, 405, 501):  # it keeps no list
                return EngineInfo(online=True, model=target.model, model_id=target.model)
            if response.status_code != 200:
                return EngineInfo(problem=f"{target.url} answered {response.status_code}.")
            try:
                offers = parse_models(response.json())
            except ValueError:
                return EngineInfo(
                    problem=f"Something answers at {target.url}, but it doesn't offer models. "
                    "Check the address."
                )
            if local:
                try:  # only llama.cpp has this one
                    props = await client.get(f"{target.url.removesuffix('/v1')}/props")
                    if props.status_code == 200:
                        context, template = parse_props(props.json())
                except (httpx2.HTTPError, ValueError, AttributeError):
                    pass
    except (httpx2.HTTPError, httpx2.InvalidURL):
        return EngineInfo(problem=_unreachable(target))
    used = next((offer for offer in offers if offer.id == target.model), None)
    if used is None and len(offers) == 1:
        used = offers[0]
    if used is None:  # nothing chosen yet, or an engine without a list
        model = None if offers else target.model
        return EngineInfo(online=True, model=model, model_id=model, offers=offers)
    tools, thinking = template_abilities(template) if template else (used.tools, used.thinking)
    return EngineInfo(True, used.name, context or used.context, tools, thinking, used.id, offers)


_latest: tuple[Target, float, EngineInfo] | None = None
_checking: asyncio.Task[EngineInfo] | None = None


def _remember(target: Target, info: EngineInfo) -> None:
    """Keep what an online service said for the next time Marmalade opens."""
    said = {"url": target.url, "model": target.model, "info": asdict(info)}
    write_private(config.data_dir() / "service.json", json.dumps(said))


def _recall(target: Target) -> EngineInfo | None:
    try:
        said: Any = json.loads((config.data_dir() / "service.json").read_text("utf-8"))
        if (said["url"], said["model"]) != (target.url, target.model):
            return None
        offers = tuple(Offer(**offer) for offer in said["info"].pop("offers"))
        return EngineInfo(**said["info"], offers=offers)
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return None


async def _ask_service(target: Target, again: bool = False) -> EngineInfo:
    global _latest
    info = await _ask(target)
    if again and _latest and _latest[0] != target:  # another one was chosen in the meantime
        return info
    if info.online and (_latest is None or _latest[0] != target or _latest[2] != info):
        _remember(target, info)
    _latest = (target, time.monotonic() + (ASK_AGAIN if info.online else RETRY), info)
    return info


async def engine_info(target: Target) -> EngineInfo:
    """Whether the engine answers, which model it uses and what that model can do.

    The screen asks every few seconds. That is fine for an engine on this computer, but an online
    service only gets the question once in a while. Nobody waits for it: what it said last holds
    until the new answer is in.
    """
    global _latest, _checking
    if _latest is None and not is_local(target.url) and (known := _recall(target)):
        _latest = (target, 0, known)
    if is_local(target.url):
        info = await _ask(target)
    elif _latest and _latest[0] == target and (_latest[2].online or time.monotonic() < _latest[1]):
        info = _latest[2]
        if time.monotonic() >= _latest[1] and (_checking is None or _checking.done()):
            _checking = asyncio.create_task(_ask_service(target, again=True))
    else:
        info = await _ask_service(target)
    learned = _lengths.get((target.url, info.model_id))
    if learned and learned < (info.context or learned + 1):
        return replace(info, context=learned)
    return info
