# SPDX-License-Identifier: AGPL-3.0-or-later
"""A project's files. They are read on this computer and only their text is kept."""

import math
import re
import shutil
import sqlite3
import subprocess
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import PurePath

import anydoc
from pydantic import BaseModel

KINDS = "PDF, Word, Excel, PowerPoint, CSV and text files work."
PASSAGE = 700  # characters in what a search shows of a file


class FileProblem(Exception):
    """A file that can't be added. The message is meant for the user."""


class File(BaseModel):
    id: int
    name: str
    size: int  # of the file itself, in bytes
    added_at: str


@dataclass(frozen=True)
class Passage:
    file: str
    start: int  # where it begins in the file's text
    text: str


def tidy(name: str) -> str:
    """A file's own name, without folders or anything that can't be written on a line."""
    name = PurePath(name.replace("\\", "/")).name
    return " ".join("".join(c if c.isprintable() else " " for c in name).split())[:200]


def _plain(data: bytes) -> str | None:
    """The text of a file that is nothing but text."""
    wide = data.startswith((b"\xff\xfe", b"\xfe\xff"))
    try:
        text = data.decode("utf-16" if wide else "utf-8-sig")
    except UnicodeDecodeError:
        return None
    return None if "\0" in text else text


def _rows(data: bytes) -> str | None:
    """The text of a PDF laid out as on the page, from Poppler's pdftotext if it is installed."""
    tool = shutil.which("pdftotext")
    if tool is None:
        return None
    command = [tool, "-layout", "-enc", "UTF-8", "-", "-"]
    try:
        done = subprocess.run(command, input=data, capture_output=True, timeout=60, check=True)
    except (OSError, subprocess.SubprocessError):
        return None
    lines = [line.rstrip() for line in done.stdout.decode("utf-8", "replace").splitlines()]
    return "\n".join(line for line in lines if line)


def read(name: str, data: bytes) -> str:
    """What a file says. Never sent anywhere: a scan needs a service to read it, so it's refused."""
    kind = anydoc.format_from_bytes(data) or anydoc.format_from_extension(PurePath(name).suffix)
    try:
        text = anydoc.to_markdown_bytes(data, kind) if kind else _plain(data)
    except anydoc.NeedsOcrError as problem:
        some = 0 < len(problem.pages) < problem.page_count
        pages = ", ".join(str(page) for page in problem.pages[:10])
        where = f"These pages are scans or pictures: {pages}." if some else "It is a scan."
        raise FileProblem(f"{name} can't be read. {where}") from problem
    except anydoc.EncryptedError as problem:
        raise FileProblem(
            f"{name} is locked with a password. Save a copy without one and add that."
        ) from problem
    except anydoc.ConvertError as problem:
        raise FileProblem(f"{name} can't be read. It may be damaged.") from problem
    if text and kind == "pdf" and "\n|--" in text:
        # Amounts can end up away from their dates. The page's layout keeps each row together.
        text = _rows(data) or text
    if text is None:
        raise FileProblem(f"{name} can't be read. {KINDS}")
    if not text.strip():
        raise FileProblem(f"There is no text in {name}.")
    return text.strip()


def listed(conn: sqlite3.Connection, project_id: str) -> list[File]:
    rows = conn.execute(
        "SELECT id, name, size, added_at FROM files WHERE project_id = ? ORDER BY name "
        "COLLATE NOCASE",
        (project_id,),
    ).fetchall()
    return [File(**dict(row)) for row in rows]


def add(conn: sqlite3.Connection, project_id: str, name: str, size: int, text: str) -> File:
    """Keep a file's text. A file with the same name takes the place of the older one."""
    row = conn.execute(
        "INSERT INTO files (project_id, name, size, text, added_at) VALUES (?, ?, ?, ?, ?) "
        "ON CONFLICT (project_id, name) DO UPDATE SET size = excluded.size, "
        "text = excluded.text, added_at = excluded.added_at RETURNING id, name, size, added_at",
        (project_id, name, size, text, datetime.now(UTC).isoformat(timespec="milliseconds")),
    ).fetchone()
    return File(**dict(row))


def remove(conn: sqlite3.Connection, project_id: str, file_id: int) -> bool:
    gone = conn.execute("DELETE FROM files WHERE id = ? AND project_id = ?", (file_id, project_id))
    return gone.rowcount > 0


def text_of(conn: sqlite3.Connection, project_id: str, name: str) -> str | None:
    row = conn.execute(
        "SELECT text FROM files WHERE project_id = ? AND name = ? COLLATE NOCASE",
        (project_id, name.strip()),
    ).fetchone()
    return row["text"] if row else None


def _passages(name: str, text: str) -> list[Passage]:
    """A text in pieces that end where a line or a sentence does, if there is one."""
    found: list[Passage] = []
    start = 0
    while start < len(text):
        end = start + PASSAGE
        if end < len(text):
            half = start + PASSAGE // 2
            line, sentence = text.rfind("\n", half, end), text.rfind(". ", half, end)
            end = line + 1 if line > 0 else sentence + 2 if sentence > 0 else end
        found.append(Passage(name, start, text[start:end]))
        start = end
    return found


def search(conn: sqlite3.Connection, project_id: str, words: str) -> list[Passage]:
    """The pieces of a project's files that fit the words, best first. A word that few pieces have
    says more than one that most of them have."""
    rows = conn.execute("SELECT name, text FROM files WHERE project_id = ?", (project_id,))
    pieces = [piece for row in rows for piece in _passages(row["name"], row["text"])]
    lowered = [f"{piece.file}\n{piece.text}".lower() for piece in pieces]
    scores = [0.0] * len(pieces)
    for word in set(re.findall(r"\w+", words.lower())):
        having = [index for index, text in enumerate(lowered) if word in text]
        for index in having:
            scores[index] += math.log((len(pieces) + 1) / len(having))
    ranked = sorted(range(len(pieces)), key=lambda index: -scores[index])
    return [pieces[index] for index in ranked if scores[index] > 0]
