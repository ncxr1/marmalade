# SPDX-License-Identifier: AGPL-3.0-or-later
"""The key for an engine that asks for one, such as an online service.

It is kept with the address it was given for. If the address changes, the key stays behind instead
of being sent to somebody else.
"""

import json
from urllib.parse import urlsplit

from marmalade import secrets_store
from marmalade.plan import is_local

NAME = "engine-key"


class KeyProblem(Exception):
    """The key can't be used. The message is meant for the user and never holds the key."""


def _place(url: str) -> str:
    parts = urlsplit(url)
    return f"{parts.scheme}://{parts.netloc}".lower()


def _safe(url: str) -> bool:
    return url.lower().startswith("https://") or is_local(url)


def save(url: str, key: str) -> None:
    key = key.strip().removeprefix("Bearer ").strip()
    if not key or len(key) > 500 or any(not "!" <= letter <= "~" for letter in key):
        raise KeyProblem("That doesn't look like a key. Copy it again and paste all of it.")
    if not _safe(url):
        raise KeyProblem("The address has to start with https before a key can be sent to it.")
    secrets_store.put(NAME, json.dumps({"for": _place(url), "key": key}))


def load(url: str) -> str | None:
    """The key for this address, if there is one."""
    saved = secrets_store.get(NAME)
    if not saved or not _safe(url):
        return None
    try:
        kept = json.loads(saved)
        return str(kept["key"]) if kept["for"] == _place(url) else None
    except (ValueError, KeyError, TypeError):
        return None


def remove() -> None:
    secrets_store.remove(NAME)
