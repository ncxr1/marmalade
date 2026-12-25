# SPDX-License-Identifier: AGPL-3.0-or-later
"""Where Marmalade keeps its two secrets: the database key and the SimpleFIN access address.

They live in the operating system's keyring. On a machine with no keyring, setting
MARMALADE_KEYRING=file keeps them in a private file in the data folder instead. That is weaker,
because the key then sits next to the data, so it is never chosen silently.
"""

import json
import os
from pathlib import Path

import keyring
from keyring.errors import KeyringError, PasswordDeleteError

from marmalade.config import data_dir

SERVICE = "Marmalade"


class SecretsUnavailable(Exception):
    """The keyring can't be used. The message is meant for the user."""


def uses_file() -> bool:
    return os.environ.get("MARMALADE_KEYRING", "").lower() == "file"


def _name(name: str) -> str:
    return f"{name}:{data_dir()}"  # each data folder has its own secrets


def _file() -> Path:
    return data_dir() / "secrets.json"


def _read_file() -> dict[str, str]:
    try:
        return {str(k): str(v) for k, v in json.loads(_file().read_text()).items()}
    except (OSError, ValueError, AttributeError):
        return {}


def _write_file(values: dict[str, str]) -> None:
    write_private(_file(), json.dumps(values))


def write_private(path: Path, text: str) -> None:
    """Replace a file in one step, readable only by this user."""
    temporary = path.with_name(path.name + ".tmp")
    descriptor = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(descriptor, "w", encoding="utf-8") as file:
        file.write(text)
    os.replace(temporary, path)


def _unavailable(error: Exception) -> SecretsUnavailable:
    return SecretsUnavailable(
        "Marmalade can't reach your system's keyring, where it keeps the key to your data. "
        f"Unlock it and try again. ({error})"
    )


def get(name: str) -> str | None:
    if uses_file():
        return _read_file().get(name)
    try:
        return keyring.get_password(SERVICE, _name(name))
    except KeyringError as error:
        raise _unavailable(error) from error


def put(name: str, value: str) -> None:
    if uses_file():
        _write_file({**_read_file(), name: value})
        return
    try:
        keyring.set_password(SERVICE, _name(name), value)
    except KeyringError as error:
        raise _unavailable(error) from error


def remove(name: str) -> None:
    if uses_file():
        _write_file({k: v for k, v in _read_file().items() if k != name})
        return
    try:
        keyring.delete_password(SERVICE, _name(name))
    except PasswordDeleteError:
        pass  # it was not there
    except KeyringError as error:
        raise _unavailable(error) from error
