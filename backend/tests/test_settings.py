# SPDX-License-Identifier: AGPL-3.0-or-later
import struct
from pathlib import Path
from typing import Any

import httpx2
import pytest

from tests.engine import Row, ask, change, settings, world

MIB = 1024 * 1024
FACTS = {
    "context": 131072, "layers": 40, "kv_bytes_per_token": 81920, "tools": True, "thinking": False
}  # fmt: skip
SMALL = {"file": "small.gguf", "name": "small", "size": 2000 * MIB, "facts": FACTS}
BIG = {"file": "big.gguf", "name": "big", "size": 9000 * MIB, "facts": FACTS}
LAPTOP = {"ram_free": 9000, "ram_total": 16000, "gpu_free": 5800, "gpu_total": 6000}


def plan(model: dict[str, Any], memory: dict[str, int] = LAPTOP, **chosen: Any) -> Row:
    return ask("plan", {"model": model, "memory": memory, "settings": chosen})


def notes(model: dict[str, Any], planned: Row | None = None, **chosen: Any) -> list[Row]:
    return ask("notes", {"model": model, "plan": planned, "settings": chosen})


def abilities(model: dict[str, Any], context: int | None = None, **chosen: Any) -> Row:
    return ask("abilities", {
        "model": model, "plan": plan(model, **chosen), "context": context, "settings": chosen,
    })  # fmt: skip


def test_defaults_are_returned_when_nothing_is_saved(client: httpx2.Client) -> None:
    body = client.get("/api/settings").json()
    assert body["settings"] == body["defaults"]
    assert body["key_place"] == "file"


def test_one_change_leaves_the_rest_alone(data_dir: Path) -> None:
    change(temperature=0.9)
    change(engine_url="http://127.0.0.1:9/v1/")
    loaded = settings()
    assert loaded.temperature == 0.9
    assert loaded.engine_url == "http://127.0.0.1:9/v1"
    assert (data_dir / "settings.json").stat().st_mode & 0o777 == 0o600


@pytest.mark.parametrize(
    "patch",
    [
        {"temperature": 5}, {"engine_url": "nope"}, {"theme": "pink"}, {"no_such_setting": 1},
        {"reply_length": "endless"}, {"context": "x"},
    ],
)  # fmt: skip
def test_bad_values_are_refused_and_nothing_is_saved(
    client: httpx2.Client, patch: dict[str, Any]
) -> None:
    assert client.patch("/api/settings", json=patch).status_code == 422
    assert settings() == client.get("/api/settings").json()["defaults"]


def test_a_damaged_file_falls_back_to_the_defaults(client: httpx2.Client, data_dir: Path) -> None:
    file = data_dir / "settings.json"
    file.write_text("{ nope")
    assert settings() == client.get("/api/settings").json()["defaults"]
    file.write_text('{"temperature": "hot", "theme": "dark", "old_setting": 1}')
    loaded = settings()
    assert (loaded.temperature, loaded.theme) == (0.3, "dark")


# --- How the settings affect each other ---


def test_automatic_length_is_the_longest_that_fits() -> None:
    found = plan(SMALL)
    assert (found.device, found.context) == ("gpu", 32768)
    found = plan(SMALL, LAPTOP | {"gpu_free": 3300})
    assert (found.device, found.context) == ("gpu", 8192)


def test_choosing_the_cpu_changes_what_fits() -> None:
    found = plan(SMALL, LAPTOP | {"ram_free": 4500}, device="cpu")
    assert (found.device, found.gpu_layers, found.context) == ("cpu", 0, 4096)


def test_a_model_too_big_for_the_card_is_split_or_refused() -> None:
    found = plan(BIG)
    assert found.fits and found.device == "split" and 0 < found.gpu_layers < 40
    found = plan(BIG, device="gpu")
    assert not found.fits and "graphics card" in found.problem
    assert not plan(BIG, LAPTOP | {"ram_free": 3000, "gpu_free": 300}).fits


def test_a_length_past_the_models_limit_is_lowered() -> None:
    short = {"file": "s.gguf", "name": "s", "size": 500 * MIB, "facts": {
        "context": 4096, "layers": 20, "kv_bytes_per_token": 40000, "tools": False,
        "thinking": True,
    }}  # fmt: skip
    assert plan(short, context=65536).context == 4096
    found = notes(short, context=65536)
    assert any(n.setting == "context" and n.fix == {"context": 0} for n in found)


def test_abilities_follow_the_model() -> None:
    assert abilities(SMALL, thinking=True).thinking is False
    plain = SMALL | {"facts": FACTS | {"tools": False, "thinking": True}}
    able = abilities(plain, thinking=True)
    assert (able.thinking, able.tools) == (True, False)
    assert any("less reliable" in n.text for n in notes(plain, thinking=True))


def test_the_context_the_engine_reports_wins() -> None:
    assert abilities(SMALL, 16384).context == 16384


def test_every_fix_settles_its_note() -> None:
    chosen: dict[str, Any] = {"context": 131072, "device": "gpu"}
    fixes = [n for n in notes(SMALL, plan(SMALL, **chosen), **chosen) if n.fix]
    assert fixes
    for note in fixes:
        fixed = chosen | note.fix
        again = notes(SMALL, plan(SMALL, **fixed), **fixed)
        assert note.text not in [n.text for n in again]


# --- Reading model files ---


def _string(text: str) -> bytes:
    return struct.pack("<Q", len(text)) + text.encode()


def write_model(path: Path, template: str) -> None:
    entries = [
        _string("general.architecture") + struct.pack("<I", 8) + _string("tiny"),
        _string("tiny.context_length") + struct.pack("<II", 4, 8192),
        _string("tiny.block_count") + struct.pack("<II", 4, 10),
        _string("tiny.embedding_length") + struct.pack("<II", 4, 512),
        _string("tiny.attention.head_count") + struct.pack("<II", 4, 8),
        _string("tokenizer.ggml.tokens") + struct.pack("<IIQ", 9, 8, 2) + _string("a") * 2,
        _string("tokenizer.ggml.scores") + struct.pack("<IIQ", 9, 6, 5000) + b"\0" * 20000,
        _string("tokenizer.chat_template") + struct.pack("<I", 8) + _string(template),
    ]
    path.write_bytes(b"GGUF" + struct.pack("<IQQ", 3, 0, len(entries)) + b"".join(entries))


def test_a_model_file_says_what_it_can_do(tmp_path: Path) -> None:
    file = tmp_path / "tiny.gguf"
    write_model(file, "{% if tools %}{% endif %}{% if enable_thinking %}{% endif %}")
    assert ask("model_facts", file) == {
        "context": 8192, "layers": 10, "kv_bytes_per_token": 10 * 8 * 64 * 4, "tools": True,
        "thinking": True,
    }  # fmt: skip
    file.write_bytes(b"GGUF broken")
    assert ask("model_facts", file) is None
    assert ask("model_facts", tmp_path / "missing.gguf") is None


def test_a_file_with_little_in_it_still_reads(tmp_path: Path) -> None:
    file = tmp_path / "bare.gguf"
    file.write_bytes(b"GGUF" + struct.pack("<IQQ", 3, 0, 0))
    assert ask("model_facts", file) == {
        "context": None, "layers": None, "kv_bytes_per_token": None, "tools": False,
        "thinking": False,
    }  # fmt: skip


def test_a_model_that_cannot_fit_says_so_where_it_is_chosen() -> None:
    huge = SMALL | {"file": "huge.gguf", "size": 60_000 * MIB}
    found = notes(huge, plan(huge))
    assert "model_file" in [n.setting for n in found if n.kind == "warning"]


def test_the_models_folder_can_be_opened(client: httpx2.Client, data_dir: Path) -> None:
    assert client.post("/api/engine/models/open").status_code == 204
    models = data_dir / "models"
    assert world.opened == [["xdg-open", str(models)]] and models.is_dir()
