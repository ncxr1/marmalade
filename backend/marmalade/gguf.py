# SPDX-License-Identifier: AGPL-3.0-or-later
"""Reading what a model can do from its own file, so settings can follow the model."""

import struct
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Any, BinaryIO

SCALARS = {
    0: "<B", 1: "<b", 2: "<H", 3: "<h", 4: "<I", 5: "<i", 6: "<f", 7: "<?", 10: "<Q", 11: "<q",
    12: "<d",
}  # fmt: skip
STRING, ARRAY = 8, 9
KEPT_ARRAY = 1024  # longer arrays are vocabularies, which nothing here needs


@dataclass(frozen=True)
class ModelFacts:
    architecture: str
    context: int | None  # the longest context it was trained for
    layers: int | None
    kv_bytes_per_token: int | None  # memory each token of context takes
    tools: bool
    thinking: bool


def _unpack(file: BinaryIO, code: str) -> Any:
    raw = file.read(struct.calcsize(code))
    return struct.unpack(code, raw)[0]


def _string(file: BinaryIO) -> str:
    length = _unpack(file, "<Q")
    if length > 1 << 24:
        raise ValueError("not a sensible string")
    return file.read(length).decode("utf-8", "replace")


def _value(file: BinaryIO, kind: int) -> Any:
    if kind in SCALARS:
        return _unpack(file, SCALARS[kind])
    if kind == STRING:
        return _string(file)
    if kind != ARRAY:
        raise ValueError(f"unknown value type {kind}")
    inner, count = _unpack(file, "<I"), _unpack(file, "<Q")
    if inner in SCALARS:
        width = struct.calcsize(SCALARS[inner])
        if count > KEPT_ARRAY:
            file.seek(width * count, 1)
            return None
        return [_unpack(file, SCALARS[inner]) for _ in range(count)]
    if inner == STRING:
        for _ in range(count):
            file.seek(_unpack(file, "<Q"), 1)
        return None
    return [_value(file, inner) for _ in range(count)]


def read_metadata(path: Path) -> dict[str, Any]:
    with open(path, "rb") as file:
        if file.read(4) != b"GGUF" or _unpack(file, "<I") < 2:
            raise ValueError("not a GGUF file")
        _unpack(file, "<Q")  # how many tensors
        count = _unpack(file, "<Q")
        return {_string(file): _value(file, _unpack(file, "<I")) for _ in range(count)}


def _number(value: Any) -> int | None:
    if isinstance(value, list):
        numbers = [int(x) for x in value if isinstance(x, int | float)]  # pyright: ignore[reportUnknownVariableType, reportUnknownArgumentType]
        return max(numbers) if numbers else None
    return int(value) if isinstance(value, int | float) and value > 0 else None


def template_abilities(template: str) -> tuple[bool, bool]:
    """Whether a chat template has a place for tools, and one for thinking first."""
    thinking = any(m in template for m in ("enable_thinking", "reasoning_effort", "thinking"))
    return "tools" in template, thinking


def facts_from(meta: dict[str, Any]) -> ModelFacts:
    architecture = str(meta.get("general.architecture") or "")

    def field(name: str) -> int | None:
        return _number(meta.get(f"{architecture}.{name}"))

    layers, width = field("block_count"), field("embedding_length")
    heads = field("attention.head_count")
    kv_heads = field("attention.head_count_kv") or heads
    per_token = None
    if layers and kv_heads:
        head = field("attention.key_length") or (width // heads if width and heads else None)
        if head:
            per_token = 2 * 2 * layers * kv_heads * head  # keys and values, two bytes each
    tools, thinking = template_abilities(str(meta.get("tokenizer.chat_template") or ""))
    return ModelFacts(
        architecture=architecture,
        context=field("context_length"),
        layers=layers,
        kv_bytes_per_token=per_token,
        tools=tools,
        thinking=thinking,
    )


@lru_cache(maxsize=64)
def _cached(path: str, _size: int, _modified: int) -> ModelFacts | None:
    try:
        return facts_from(read_metadata(Path(path)))
    except (OSError, ValueError, struct.error, MemoryError):
        return None


def model_facts(path: Path) -> ModelFacts | None:
    """What the model file says about itself, or None if it can't be read."""
    try:
        stat = path.stat()
    except OSError:
        return None
    return _cached(str(path), stat.st_size, stat.st_mtime_ns)
