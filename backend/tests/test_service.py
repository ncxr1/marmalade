# SPDX-License-Identifier: AGPL-3.0-or-later
"""An online service: its key, its models and what it is told. A small server stands in for it."""

import json
import time
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

import httpx2
import pytest

from tests.engine import (
    Quiet,
    Refused,
    World,
    ask,
    change,
    program,
    serving,
    settings,
    talk,
    waits,
)

KEY = "test-0123456789"
MODELS: list[dict[str, Any]] = [
    {
        "id": "Big-One",
        "context_length": 100_000,
        "capabilities": {"tools": True, "reasoning": True},
    },
    {"id": "Plain-One", "context_length": 32_000, "capabilities": {"tools": False}},
]


class Service:
    def __init__(self) -> None:
        self.url = ""
        self.models = MODELS
        self.asked: list[dict[str, Any]] = []  # the chat requests it got
        self.lists = 0  # how often it was asked for its models
        self.busy = 0  # how many more requests it turns away
        self.most = 0  # how many it answers at once, if it matters
        self.now = self.turned_down = 0


@pytest.fixture
def service() -> Iterator[Service]:
    state = Service()

    class Handler(Quiet):
        def answer(self, status: int, body: str, kind: str = "application/json") -> None:
            self.send(status, body.encode(), Content_Type=kind)

        def refused(self) -> bool:
            if self.headers.get("Authorization") == f"Bearer {KEY}":
                return False
            self.answer(401, '{"error": {"message": "bad key"}}')
            return True

        def do_GET(self) -> None:
            state.lists += 1
            if not self.refused():
                found = self.path == "/v1/models"
                self.answer(
                    200 if found else 404, json.dumps({"data": state.models}) if found else "{}"
                )

        def do_POST(self) -> None:
            body = json.loads(self.body())
            if self.refused():
                return
            if self.path.endswith("/web_search") and not body:
                self.answer(422, '{"error": "query is missing"}')
                return
            if state.most and state.now >= state.most:
                state.turned_down += 1
                self.answer(429, '{"error": {"message": "too many at once"}}')
                return
            if state.busy:
                state.busy -= 1
                self.answer(429, '{"error": {"message": "slow down"}}')
                return
            state.asked.append(body)
            state.now += 1
            time.sleep(0.15 if state.most else 0)
            state.now -= 1
            if self.path.endswith("/web_search"):
                self.answer(200, '{"results": [{"title": "A", "url": "https://a.example"}]}')
                return
            self.answer(
                200,
                'data: {"choices":[{"delta":{"content":"Hello."}}]}\n\ndata: [DONE]\n\n',
                "text/event-stream",
            )

    with serving(Handler) as url:
        state.url = f"{url}/v1"
        change(engine_source="external", engine_url=state.url)
        yield state


@pytest.fixture
def far(service: Service, outside: World) -> Service:
    """The same service, but on the internet, where it isn't asked for everything twice."""

    def web(method: str, url: str, **more: Any) -> httpx2.Response:
        base = service.url.removesuffix("/v1")
        return httpx2.request(method, base + url.removeprefix("https://far.example"), **more)

    outside.web = web
    change(engine_url="https://far.example/v1")
    ask("save_key", "https://far.example/v1", KEY)
    return service


def said() -> dict[str, Any]:
    """What a chat gives back when it is asked something."""
    return dict(talk("Hi", mode="chat")[0])


def test_a_key_connects_and_is_never_shown(
    client: httpx2.Client, service: Service, data_dir: Path
) -> None:
    before = client.get("/api/settings").json()
    assert not before["engine_key"] and before["engine"]["state"] == "stopped"
    assert "needs your key" in before["engine"]["error"]
    assert "needs your key" in said()["error"]["message"]

    saved = client.put("/api/engine/key", json={"key": f"  {KEY}\n"})
    after = saved.json()
    assert after["engine_key"] and after["engine"]["state"] == "running"
    assert [m["id"] for m in after["engine_offers"]] == ["Big-One", "Plain-One"]
    assert KEY not in saved.text and KEY not in client.get("/api/settings").text
    assert KEY not in (data_dir / "settings.json").read_text()

    assert (
        "wasn't accepted"
        in client.put("/api/engine/key", json={"key": "wrong"}).json()["engine"]["error"]
    )
    assert not client.delete("/api/engine/key").json()["engine_key"]


def test_the_chosen_model_is_used_with_its_own_abilities(
    client: httpx2.Client, service: Service
) -> None:
    client.put("/api/engine/key", json={"key": KEY})
    none = client.patch("/api/settings", json={"thinking": True}).json()
    assert none["engine_model"] is None and none["engine"]["state"] == "running"
    assert "Choose a model" in said()["error"]["message"]
    first = client.patch("/api/settings", json={"engine_model": "Big-One"}).json()
    assert first["engine_model"] == "Big-One" and first["engine"]["context"] == 100_000
    assert first["abilities"]["tools"] and first["abilities"]["thinking"]
    second = client.patch("/api/settings", json={"engine_model": "Plain-One"}).json()
    assert second["engine"]["model"] == "Plain-One"
    assert not second["abilities"]["tools"]
    assert "done" in said()
    assert service.asked[-1]["model"] == "Plain-One"


def test_a_busy_service_is_tried_again(client: httpx2.Client, service: Service) -> None:
    client.put("/api/engine/key", json={"key": KEY})
    client.patch("/api/settings", json={"engine_model": "Big-One"})
    waits(model=(0, 0))
    service.busy = 2
    assert "done" in said()
    service.busy = 3
    assert "too many requests" in said()["error"]["message"]


def test_questions_wait_their_turn_when_a_service_only_takes_a_few(far: Service) -> None:
    waits(model=(), search=())
    change(engine_model="Big-One", web_search=True)
    online = {"engine_source": "external", "web_search": True}
    address = "https://far.example/v1"
    assert ask("services", online, address, KEY)[0] == "own"
    far.most = 2

    def one(_: int) -> str:
        return talk("Hi", mode="chat")[1][-1]["content"]

    def look(_: int) -> str:
        return ask("search", online, address, KEY, "x", "own")[0][0].title

    with ThreadPoolExecutor(10) as pool:
        answers, found = pool.map(one, range(5)), pool.map(look, range(5))
        assert [*answers, *found] == ["Hello."] * 5 + ["A"] * 5
    assert far.turned_down <= 12  # it learns how many go at once


def test_an_online_service_is_not_asked_every_few_seconds(
    client: httpx2.Client, far: Service
) -> None:
    client.get("/api/engine")
    far.lists = 0
    for _ in range(5):
        assert client.get("/api/engine").json()["state"] == "running"
    assert far.lists == 0


def test_nobody_waits_for_a_service_that_answered_before(
    client: httpx2.Client, far: Service, internet: str
) -> None:
    def length(app: httpx2.Client) -> int:
        return app.get("/api/engine").json()["context"]

    change(engine_model="Big-One")
    assert length(client) == 100_000
    # Marmalade is opened again, and the service has changed since.
    far.models = [MODELS[0] | {"context_length": 200_000}]
    with program(internet) as again:
        assert length(again) == 100_000
        for _ in range(100):
            if length(again) != 100_000:
                break
            time.sleep(0.02)
        assert length(again) == 200_000
    # Another key is another question.
    ask("save_key", "https://far.example/v1", "wrong")
    assert "wasn't accepted" in client.get("/api/engine").json()["error"]


ONE, TWO = "https://one.example/v1", "https://two.example/v1"


def test_each_address_has_its_own_key() -> None:
    ask("save_key", ONE, KEY)
    ask("save_key", TWO, "second-key")
    assert (ask("load_key", ONE), ask("load_key", TWO)) == (KEY, "second-key")
    ask("remove_key", TWO)
    assert ask("load_key", ONE) == KEY
    ask("remove_key", ONE)
    assert ask("load_key", ONE) is None


def test_a_key_saved_before_there_could_be_several_still_works(data_dir: Path) -> None:
    old = json.dumps({"for": "https://one.example", "key": KEY})
    (data_dir / "secrets.json").write_text(json.dumps({"engine-key": old}))
    assert ask("load_key", ONE) == KEY
    ask("save_key", TWO, "second-key")
    assert ask("load_key", ONE) == KEY


def test_an_address_saved_by_an_older_version_is_remembered_too(data_dir: Path) -> None:
    old = {"engine_url": "https://one.example/v1", "engine_model": "a"}
    (data_dir / "settings.json").write_text(json.dumps(old))
    assert change(engine_url=TWO)["settings"]["engine_model"] is None
    assert change(engine_url=ONE)["settings"]["engine_model"] == "a"


def test_each_address_remembers_its_model() -> None:
    change(engine_source="external", engine_url="http://127.0.0.1:9/v1", engine_model="a")
    second = change(engine_url="http://localhost:9/v1")
    assert second["settings"]["engine_model"] is None
    assert "http://127.0.0.1:9/v1" in second["engine_places"]
    change(engine_model="b")
    assert change(engine_url="http://127.0.0.1:9/v1")["settings"]["engine_model"] == "a"
    assert change(engine_url="http://localhost:9/v1")["settings"]["engine_model"] == "b"


@pytest.mark.parametrize(
    ("typed", "address"),
    [
        ("api.one.example", "https://api.one.example/v1"),
        ("https://api.one.example/", "https://api.one.example/v1"),
        (" https://api.one.example/v1/chat/completions ", "https://api.one.example/v1"),
        ("https://one.example/v1beta/openai/", "https://one.example/v1beta/openai"),
        ("localhost:1234", "http://localhost:1234/v1"),
    ],
)
def test_an_address_can_be_typed_loosely(typed: str, address: str) -> None:
    change(engine_url=typed)
    assert settings().engine_url == address


def test_a_key_stays_with_its_address() -> None:
    ask("save_key", ONE, KEY)
    assert ask("load_key", "https://one.example/v2") == KEY
    for other in (TWO, "http://one.example/v1", "https://one.example:8443/v1"):
        assert ask("load_key", other) is None
    with pytest.raises(Refused, match="https"):
        ask("save_key", "http://one.example/v1", KEY)
    for bad in ("", "two words", "é" * 20, "x" * 501):
        with pytest.raises(Refused):
            ask("save_key", ONE, bad)


def test_the_assistant_only_says_it_is_private_when_it_is() -> None:
    def told() -> list[str]:
        return [ask("prompt", finance, "", {}, [], 0) for finance in (False, True)]

    assert all("run privately" in text for text in told())
    change(engine_source="external", engine_url=ONE)
    assert not any("run privately" in text for text in told())
