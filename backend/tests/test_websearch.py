# SPDX-License-Identifier: AGPL-3.0-or-later
"""Searching the web and the finance library, with every service played by a stand-in."""

import json
from typing import Any

import httpx2
import pytest

from tests.engine import (
    Delta,
    Refused,
    Row,
    Script,
    World,
    ask,
    call,
    change,
    messages,
    new_chat,
    talk,
    tool,
    waits,
)

EXA_FOUND = """Title: Rates go up
URL: https://news.example/2026/12/rates
Published: 2026-12-09T00:00:00.000Z
Author: N/A
Highlights:
The rate is now 2.75%.
---
More in the [full note](https://bank.example/note).

---

Title: Another page
URL: https://www.other.example/a
Published: N/A
Author: N/A
Highlights:
Nothing new."""


class Web:
    """The internet as the tests know it."""

    def __init__(self) -> None:
        self.asked: list[tuple[str, dict[str, Any], dict[str, str]]] = []
        self.refuse: dict[str, int] = {}  # which addresses answer with an error
        self.comes_with_search = False
        self.exa = EXA_FOUND
        self.leads: dict[str, str] = {}  # where Google says a link of its own goes

    def request(self, method: str, url: str, **more: Any) -> httpx2.Response:
        body: dict[str, Any] = more.get("json") or more.get("params") or {}
        self.asked.append((url, body, more.get("headers") or {}))
        for start, status in self.refuse.items():
            if url.startswith(start):
                return httpx2.Response(status, json={"error": "no"})
        if "google.com" in url:
            return httpx2.Response(302, headers={"location": self.leads[url]})
        if "mcp.exa.ai" in url:
            said = {"result": {"content": [{"type": "text", "text": self.exa}]}}
            return httpx2.Response(200, text=f"event: message\ndata: {json.dumps(said)}\n")
        if url.endswith("/tools/web_search"):
            if not self.comes_with_search:
                return httpx2.Response(404, json={"detail": "Not Found"})
            if not body:
                return httpx2.Response(400, json={"error": "'query' must be a non-empty string"})
        found = [{"title": "T", "url": "https://t.example/x", "snippet": "S", "content": "C"}]
        return httpx2.Response(200, json={"results": found})

    def places(self) -> list[str]:
        return [url.split("/")[2] for url, _, _ in self.asked]


@pytest.fixture
def web(outside: World) -> Web:
    found = Web()
    change(web_search=True)
    outside.web = found.request
    return found


HERE = ({"web_search": True}, "http://127.0.0.1:9/v1", "")
MODEL = "https://models.example/v1"


def away(**more: Any) -> tuple[dict[str, Any], str, str]:
    """The settings, address and key of a model that an online service runs."""
    chosen = {"engine_source": "external", "engine_url": MODEL, "web_search": True, **more}
    return chosen, MODEL, "secret"


def ids(where: tuple[dict[str, Any], str, str]) -> list[str]:
    return ask("services", *where)


def search(only: str | None = None) -> tuple[list[Row], str]:
    """What is found, and who found it."""
    found, by = ask("search", *HERE, "policy rate", only)
    return found, by


def test_without_any_key_the_free_search_is_used(web: Web) -> None:
    found, _ = search()
    assert web.places() == ["mcp.exa.ai"] and "x-api-key" not in web.asked[0][2]
    assert [(f.title, f.url, f.date) for f in found] == [
        ("Rates go up", "https://news.example/2026/12/rates", "2026-12-09"),
        ("Another page", "https://www.other.example/a", ""),
    ]
    assert "2.75%" in found[0].text and "full note" in found[0].text


def test_the_models_own_search_comes_first_and_only_while_it_runs_the_model(web: Web) -> None:
    web.comes_with_search = True
    ask("save_key", "https://api.tavily.com", "tvly-key")
    ask("save_key", "https://api.search.tinyfish.ai", "fish-key")
    assert ids(away()) == ["own", "tinyfish", "tavily", "free"]
    assert ids(HERE) == ["tinyfish", "tavily", "free"]
    asked = len(web.asked)
    assert ids(away())[0] == "own" and len(web.asked) == asked  # asked once and remembered


def test_a_service_without_a_search_is_not_searched_with(web: Web) -> None:
    assert ids(away()) == ["free"]
    assert ids(away(web_search=False)) == []


def test_a_chosen_service_is_the_only_one(web: Web) -> None:
    ask("save_key", "https://api.tavily.com", "tvly-key")
    assert ids(away(search_service="tavily")) == ["tavily"]
    ask("remove_key", "https://api.tavily.com")
    assert ids(away(search_service="tavily")) == ["free"]  # its key is gone


def test_the_next_service_answers_when_one_cannot(web: Web) -> None:
    ask("save_key", "https://api.search.tinyfish.ai", "fish-key")
    web.refuse = {"https://api.search.tinyfish.ai": 429}
    assert search()[0][0].title == "Rates go up"
    assert web.places()[-1] == "mcp.exa.ai"
    web.refuse["https://mcp.exa.ai"] = 500
    waits(search=(0, 0))
    web.asked.clear()
    with pytest.raises(Refused, match="too many searches.*500"):
        search()
    assert len(web.asked) == 4  # only the busy one is tried again


def test_a_key_only_goes_to_its_own_service(web: Web) -> None:
    ask("save_key", "https://api.search.tinyfish.ai", "fish-key")
    ask("save_key", "https://mcp.exa.ai", "exa-key")
    ask("save_key", "https://api.tavily.com", "tvly-key")
    for service in ids(HERE):
        search(service)
    assert len(set(web.places())) == 3
    for url, _, headers in web.asked:
        sent = json.dumps(headers)
        for name, key in (("tinyfish", "fish-key"), ("exa", "exa-key"), ("tavily", "tvly-key")):
            assert key not in sent or name in url


@pytest.mark.parametrize(
    ("text", "found"),
    [
        ("See https://a.example/x.", {"https://a.example/x"}),
        ("[a](https://a.example/b_(c)) and", {"https://a.example/b_(c)"}),
        (
            "<https://a.example/?q=1>, http://b.example!",
            {"https://a.example/?q=1", "http://b.example"},
        ),
        ("nothing", set[str]()),
    ],
)
def test_addresses_in_a_text(text: str, found: set[str]) -> None:
    assert set(ask("links", text)) == found


def test_links_through_google_lead_to_the_page_itself(web: Web) -> None:
    web.exa = "Title: A\nURL: https://www.google.com/url?q=https://a.example/b&x=1\nHighlights:\nT"
    assert search()[0][0].url == "https://a.example/b"
    assert web.places() == ["mcp.exa.ai"]  # it said so itself
    coded = "https://www.google.com/goto?url=CAES123"
    web.exa = f"Title: A\nURL: {coded}\nHighlights:\nT"
    for leads, shown in (
        ("https://a.example/c", "https://a.example/c"),
        ("https://www.google.com/sorry/index", coded),  # it won't say
        ("javascript:alert(1)", coded),
    ):
        web.leads = {coded: leads}
        assert search()[0][0].url == shown
    web.refuse = {"https://www.google.com": 500}
    assert search()[0][0].url == coded


# --- In a chat ---


def test_a_plain_chat_can_search_and_read(script: Script, web: Web) -> None:
    seen = script(
        [
            call("search_web", query="policy rate"),
            call("read_page", url="https://bank.example/note"),
            [Delta(content="It is $2.75 ([news](https://news.example/2026/12/rates)).")],
        ]
    )
    events, said = talk("What is the policy rate?", mode="chat")
    steps = said[1]["steps"]
    assert [s["ok"] for s in steps] == [True, True]
    assert events[0][1]["label"] == "Searching the web for policy rate"
    assert steps[0]["view"]["items"][0]["url"] == "https://news.example/2026/12/rates"
    assert said[1]["figures"] is None  # only finance answers are checked
    assert "search_web" in seen[0].messages[0]["content"]
    assert len(json.dumps(seen[0].tools)) < 2000


def test_only_addresses_that_were_shown_can_be_opened(web: Web) -> None:
    seen = {"https://a.example/"}
    web.exa = "# A page\nURL: https://a.example/\n\nHello, see https://b.example/more."
    first = tool("read_page", {"url": "https://a.example/"}, seen=seen)
    assert first.text.startswith("A page\n")
    asked = len(web.asked)
    with pytest.raises(Refused, match="Only addresses"):
        tool("read_page", {"url": "https://evil.example/?balance=1234"}, seen=seen)
    assert len(web.asked) == asked
    tool("read_page", {"url": "https://b.example/more"}, seen=seen)  # it was on the page


def test_an_address_the_model_made_up_earlier_is_not_shown_by_the_user(
    script: Script, web: Web
) -> None:
    script(
        [
            [Delta(content="Look at https://made.up/page")],
            [Delta(content="Look at https://made.up/page")],  # sent back, no change
            call("read_page", url="https://made.up/page"),
            [Delta(content="I can't.")],
        ]
    )
    chat = new_chat(mode="chat")
    for text in ("Hi", "Open it"):
        talk(text, chat=chat)
    steps = messages(chat)[-1]["steps"]
    assert not steps[0]["ok"]


def test_a_link_from_nowhere_is_sent_back_and_named(script: Script, web: Web) -> None:
    given, wrong = "https://news.example/2026/12/rates", "https://news.example/2026/12/rate-cut"
    seen = script(
        [
            call("search_web", query="policy rate"),
            [Delta(content=f"It fell ([news]({wrong})).")],
            [Delta(content=f"It fell ([news]({given}/#top)).")],
        ]
    )
    _, said = talk("What is the policy rate?", mode="chat")
    assert f"These links weren't in any result: {wrong}" in seen[2].messages[-1]["content"]
    assert said[1]["content"].endswith("#top)).") and said[1]["figures"] is None
    script([[Delta(content=f"See {wrong}")]] * 2)
    _, said = talk("And now?", mode="chat")
    assert said[1]["figures"] == {"checked": 0, "missing": [], "links": [wrong]}
    change(web_search=False)
    script([[Delta(content=f"See {wrong}")]])
    _, said = talk("Without the web?", mode="chat")
    assert said[1]["figures"] is None


def test_a_long_page_is_read_in_parts_and_fetched_once(web: Web) -> None:
    text = "".join(f"Line {n}.\n" for n in range(2000))
    web.exa = f"# Long\nURL: https://a.example/\n\n{text}"
    page, seen = {"url": "https://a.example/"}, {"https://a.example/"}
    read = [tool("read_page", page | {"part": n}, seen=seen, room=6000).text for n in (1, 2, 99)]
    assert "part 1 of 4" in read[0] and "part 2 of 4" in read[1] and "part 4 of 4" in read[2]
    assert "Line 0." in read[0] and "Line 1999." in read[2]
    assert all(len(r) < 6000 for r in read) and len(web.asked) == 1


# --- Keys ---


def test_a_key_is_saved_once_it_works(client: httpx2.Client, web: Web) -> None:
    change(web_search=False)
    web.refuse = {"https://api.tavily.com": 401}
    refused = client.put("/api/keys/tavily", json={"key": "wrong"})
    assert refused.status_code == 422 and "didn't accept" in refused.json()["detail"]
    before = client.get("/api/settings").json()
    assert not before["keys"]["tavily"] and not before["settings"]["web_search"]
    web.refuse = {}
    saved = client.put("/api/keys/tavily", json={"key": " tvly-good "})
    assert saved.json()["keys"] == {
        "tinyfish": False, "exa": False, "tavily": True, "firecrawl": False,
    }  # fmt: skip
    assert "tvly-good" not in saved.text
    assert saved.json()["settings"]["web_search"]  # adding a search turns searching on
    assert [s["id"] for s in saved.json()["searches"]] == ["tavily", "free"]
    assert client.delete("/api/keys/tavily").json()["keys"]["tavily"] is False
    assert client.put("/api/keys/nobody", json={"key": "x"}).status_code == 404


# --- The finance library ---

OFFER = {
    "provider": "sec-gov", "capability": "filings/sections", "description": "Parts of a 10-K.",
    "creditsCost": 5, "options": [{"name": "ticker", "type": "string"}],
}  # fmt: skip


class Library:
    def __init__(self) -> None:
        self.asked: list[dict[str, Any]] = []
        self.answer: Any = {"sections": [{"item": "1A", "text": "Risks. " * 900}]}
        self.status, self.error = 200, {}

    def post(self, url: str, **more: Any) -> httpx2.Response:
        asked = more["json"]["alexandria"]
        self.asked.append(asked)
        if self.status != 200:
            return httpx2.Response(self.status, json={"success": False, **self.error})
        finding = asked["capability"] == "find-tools"
        data = {"items": [OFFER]} if finding else self.answer
        result = {"data": data, "creditsCost": 0 if finding else 5}
        return httpx2.Response(200, json={"success": True, "data": {"alexandria": [result]}})


@pytest.fixture
def shelf(outside: World) -> Library:
    found = Library()
    outside.web = lambda _, url, **more: found.post(url, **more)
    return found


def test_a_source_is_found_with_its_price_and_paid_for_once(shelf: Library) -> None:
    listed = tool("find_finance_data", {"need": "risk factors"}).text
    assert "sec-gov/filings/sections (5 credits)" in listed and "ticker" in listed
    get = {"source": "sec-gov/filings/sections", "options": {"ticker": "KO"}}
    first = tool("get_finance_data", get, room=4000).text
    assert "part 1 of 2 (used 5 Firecrawl credits)" in first
    second = tool("get_finance_data", {**get, "part": 2}, room=4000).text
    assert "part 2 of 2 (used no credits)" in second
    assert [a["capability"] for a in shelf.asked] == ["find-tools", "filings/sections"]


def test_a_source_that_is_not_there_costs_nothing(shelf: Library) -> None:
    with pytest.raises(Refused, match="There is no made/up"):
        tool("get_finance_data", {"source": "made/up"})
    assert [a["capability"] for a in shelf.asked] == ["find-tools"]


@pytest.mark.parametrize(
    ("status", "error", "said"),
    [
        (401, {"error": "Unauthorized"}, "didn't accept the key"),
        (402, {"error": "Payment Required"}, "credits are used up"),
        (403, {"code": "THIRD_PARTY_DATA_TERMS_REQUIRED", "error": "Terms",
               "requiresAction": {"url": "https://firecrawl.dev/terms"}}, "firecrawl.dev/terms"),
        (403, {"error": "Not enabled for this team"}, "Not enabled for this team"),
    ],
)  # fmt: skip
def test_why_the_library_would_not_answer(
    client: httpx2.Client, shelf: Library, status: int, error: dict[str, Any], said: str
) -> None:
    shelf.status, shelf.error = status, error
    answer = client.put("/api/keys/firecrawl", json={"key": "fc-key"})
    assert answer.status_code == 422 and said in answer.json()["detail"]
    assert not client.get("/api/settings").json()["abilities"]["library"]


def test_the_library_is_only_there_with_a_key_and_in_finance(
    client: httpx2.Client, script: Script, shelf: Library
) -> None:
    seen = script([[Delta(content="Hi")]] * 3)
    talk()
    client.put("/api/keys/firecrawl", json={"key": "fc-key"})
    talk()
    talk(mode="chat")
    given = [{t["function"]["name"] for t in s.tools} for s in seen]
    assert ["get_finance_data" in names for names in given] == [False, True, False]


def test_a_plain_chat_can_search_and_not_see_money(script: Script, web: Web) -> None:
    seen = script([[Delta(content="Hi")]])
    talk(mode="chat")
    assert [t["function"]["name"] for t in seen[0].tools] == ["search_web", "read_page"]


def test_a_very_long_address_gets_a_short_name_for_the_model() -> None:
    long = "https://www.google.com/goto?url=" + "CAESkAEB" * 40
    text = f"[A]({long}) and [B]({long}xyz), see https://b.example/x."
    sent, again, restored = ask("short_links", text)
    assert "CAESkAEB" not in sent and "https://b.example/x." in sent and len(sent) < 160
    assert again == sent and restored == text
    broken = "https://[a" + "b" * 300
    assert ask("short_links", broken)[2] == broken
    assert ask("site", broken) == broken
