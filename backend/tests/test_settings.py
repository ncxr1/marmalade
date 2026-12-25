# SPDX-License-Identifier: AGPL-3.0-or-later
import struct
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from marmalade import engines, settings
from marmalade.gguf import ModelFacts, facts_from, model_facts
from marmalade.hardware import Memory
from marmalade.plan import MIB, Model, Situation, abilities, notes, plan_engine
from marmalade.settings import Settings

FACTS = ModelFacts("some", 131072, 40, 81920, tools=True, thinking=False)
SMALL = Model("small.gguf", "small", 2000 * MIB, FACTS)
BIG = Model("big.gguf", "big", 9000 * MIB, FACTS)
LAPTOP = Memory(ram_free=9000, ram_total=16000, gpu_free=5800, gpu_total=6000)


def test_defaults_are_returned_when_nothing_is_saved(client: TestClient) -> None:
    body = client.get("/api/settings").json()
    assert body["settings"] == body["defaults"]
    assert body["key_place"] == "file"


def test_one_change_leaves_the_rest_alone(client: TestClient, data_dir: Path) -> None:
    client.patch("/api/settings", json={"temperature": 0.9})
    client.patch("/api/settings", json={"engine_url": "http://127.0.0.1:9/v1/"})
    loaded = settings.load()
    assert loaded.temperature == 0.9
    assert loaded.engine_url == "http://127.0.0.1:9/v1"
    assert (data_dir / "settings.json").stat().st_mode & 0o777 == 0o600


@pytest.mark.parametrize(
    "patch",
    [{"temperature": 5}, {"engine_url": "nope"}, {"theme": "pink"}, {"no_such_setting": 1}],
)
def test_bad_values_are_refused_and_nothing_is_saved(
    client: TestClient, patch: dict[str, Any]
) -> None:
    assert client.patch("/api/settings", json=patch).status_code == 422
    assert settings.load() == Settings()


def test_a_damaged_file_falls_back_to_the_defaults(data_dir: Path) -> None:
    file = data_dir / "settings.json"
    file.write_text("{ nope")
    assert settings.load() == Settings()
    file.write_text('{"temperature": "hot", "theme": "dark", "old_setting": 1}')
    loaded = settings.load()
    assert (loaded.temperature, loaded.theme) == (0.3, "dark")


# --- How the settings affect each other ---


def test_automatic_length_is_the_longest_that_fits() -> None:
    plan = plan_engine(SMALL, Settings(), LAPTOP)
    assert (plan.device, plan.context) == ("gpu", 32768)
    tight = Memory(ram_free=9000, ram_total=16000, gpu_free=3300, gpu_total=6000)
    plan = plan_engine(SMALL, Settings(), tight)
    assert (plan.device, plan.context) == ("gpu", 8192)


def test_choosing_the_cpu_changes_what_fits() -> None:
    low = Memory(ram_free=4500, ram_total=16000, gpu_free=5800, gpu_total=6000)
    plan = plan_engine(SMALL, Settings(device="cpu"), low)
    assert (plan.device, plan.gpu_layers, plan.context) == ("cpu", 0, 4096)


def test_a_model_too_big_for_the_card_is_split_or_refused() -> None:
    memory = Memory(ram_free=9000, ram_total=16000, gpu_free=5800, gpu_total=6000)
    plan = plan_engine(BIG, Settings(), memory)
    assert plan.fits and plan.device == "split" and 0 < plan.gpu_layers < 40
    plan = plan_engine(BIG, Settings(device="gpu"), memory)
    assert not plan.fits and "graphics card" in (plan.problem or "")
    nothing = Memory(ram_free=3000, ram_total=16000, gpu_free=300, gpu_total=6000)
    assert not plan_engine(BIG, Settings(), nothing).fits


def test_a_length_past_the_models_limit_is_lowered() -> None:
    short = Model("s.gguf", "s", 500 * MIB, ModelFacts("x", 4096, 20, 40000, False, True))
    assert plan_engine(short, Settings(context=65536), LAPTOP).context == 4096
    found = notes(Settings(context=65536), Situation(model=short))
    assert any(n.setting == "context" and n.fix == {"context": 0} for n in found)


def test_abilities_follow_the_model() -> None:
    chosen = Settings(thinking=True)
    assert abilities(chosen, Situation(model=SMALL)).thinking is False
    plain = Model("p.gguf", "p", 1, ModelFacts("x", 4096, 20, 40000, tools=False, thinking=True))
    able = abilities(chosen, Situation(model=plain))
    assert (able.thinking, able.tools) == (True, False)
    assert any("less reliable" in n.text for n in notes(chosen, Situation(model=plain)))


def test_the_context_the_engine_reports_wins() -> None:
    plan = plan_engine(SMALL, Settings(), LAPTOP)
    situation = Situation(model=SMALL, engine=plan, running_context=16384)
    assert abilities(Settings(), situation).context == 16384


def test_every_fix_settles_its_note() -> None:
    chosen = Settings(context=131072, device="gpu")
    situation = Situation(model=SMALL, engine=plan_engine(SMALL, chosen, LAPTOP))
    fixes = [n for n in notes(chosen, situation) if n.fix]
    assert fixes
    for note in fixes:
        assert note.fix
        fixed = Settings.model_validate({**chosen.model_dump(), **note.fix})
        again = notes(fixed, Situation(model=SMALL, engine=plan_engine(SMALL, fixed, LAPTOP)))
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
    assert model_facts(file) == ModelFacts("tiny", 8192, 10, 10 * 8 * 64 * 4, True, True)
    file.write_bytes(b"GGUF broken")
    assert model_facts(file) is None
    assert model_facts(tmp_path / "missing.gguf") is None


def test_a_file_with_little_in_it_still_reads() -> None:
    assert facts_from({}) == ModelFacts("", None, None, None, False, False)


def test_a_model_that_cannot_fit_says_so_where_it_is_chosen() -> None:
    huge = Model("huge.gguf", "huge", 60_000 * MIB, FACTS)
    situation = Situation(model=huge, engine=plan_engine(huge, Settings(), LAPTOP))
    assert "model_file" in [n.setting for n in notes(Settings(), situation) if n.kind == "warning"]


def test_the_models_folder_can_be_opened(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    opened: list[list[str]] = []
    monkeypatch.setattr(engines.subprocess, "Popen", lambda args, **_: opened.append(args))
    monkeypatch.setattr(engines.sys, "platform", "linux")
    assert client.post("/api/engine/models/open").status_code == 204
    assert opened == [["xdg-open", str(engines.models_dir())]] and engines.models_dir().is_dir()
