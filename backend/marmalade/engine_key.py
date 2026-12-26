# SPDX-License-Identifier: AGPL-3.0-or-later
"""The keys for engines, search and data services that ask for one.

Each is kept with the address it was given for and is never sent to another one, so changing the
address doesn't hand a key to somebody else, and changing it back finds the key again.
"""

import json
from typing import Any, cast
from urllib.parse import urlsplit

from marmalade import secrets_store
from marmalade.settings import is_local

NAME = "engine-key"


class KeyProblem(Exception):
    """The key can't be used. The message is meant for the user and never holds the key."""


def _place(url: str) -> str:
    parts = urlsplit(url)
    return f"{parts.scheme}://{parts.netloc}".lower()


def _safe(url: str) -> bool:
    return url.lower().startswith("https://") or is_local(url)


def _all() -> dict[str, str]:
    try:
        kept: Any = json.loads(secrets_store.get(NAME) or "{}")
    except ValueError:
        return {}
    if not isinstance(kept, dict):
        return {}
    keys = {str(place): str(key) for place, key in cast(dict[str, Any], kept).items()}
    # Before there could be several, the one key was kept as {"for": place, "key": key}.
    return {keys["for"]: keys["key"]} if set(keys) == {"for", "key"} else keys


def tidy(key: str) -> str:
    """A key as it was meant to be pasted."""
    key = key.strip().removeprefix("Bearer ").strip()
    if not key or len(key) > 500 or any(not "!" <= letter <= "~" for letter in key):
        raise KeyProblem("That doesn't look like a key. Copy it again and paste all of it.")
    return key


def save(url: str, key: str) -> None:
    key = tidy(key)
    if not _safe(url):
        raise KeyProblem("The address has to start with https before a key can be sent to it.")
    secrets_store.put(NAME, json.dumps({**_all(), _place(url): key}))


def load(url: str) -> str | None:
    """The key for this address, if there is one."""
    return _all().get(_place(url)) if _safe(url) else None


def remove(url: str) -> None:
    left = {place: key for place, key in _all().items() if place != _place(url)}
    if left:
        secrets_store.put(NAME, json.dumps(left))
    else:
        secrets_store.remove(NAME)
