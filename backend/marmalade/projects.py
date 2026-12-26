# SPDX-License-Identifier: AGPL-3.0-or-later
"""Spaces, called projects in the code: chats about one thing, with instructions they follow."""

import sqlite3
import uuid
from contextlib import closing
from datetime import UTC, datetime
from urllib.parse import unquote

import anyio.to_thread
from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field

from marmalade import files
from marmalade.db import connect

router = APIRouter(prefix="/api/projects")
LARGEST = 100 * 1024 * 1024  # a file is held in memory while it is read


class Project(BaseModel):
    id: str
    name: str
    instructions: str
    created_at: str


class NewProject(BaseModel):
    name: str = Field(min_length=1, max_length=100)


class Change(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=100)
    instructions: str | None = Field(default=None, max_length=8000)


def find(conn: sqlite3.Connection, project_id: str) -> Project | None:
    row = conn.execute("SELECT * FROM projects WHERE id = ?", (project_id,)).fetchone()
    return Project(**{key: row[key] for key in Project.model_fields}) if row else None


def _name(typed: str) -> str:
    name = " ".join(typed.split())
    if not name:
        raise HTTPException(422, "A space needs a name.")
    return name


@router.get("")
def list_projects() -> list[Project]:
    with closing(connect()) as conn:
        rows = conn.execute("SELECT * FROM projects ORDER BY name COLLATE NOCASE").fetchall()
    return [Project(**{key: row[key] for key in Project.model_fields}) for row in rows]


@router.post("", status_code=201)
def create_project(body: NewProject) -> Project:
    project = Project(
        id=uuid.uuid4().hex,
        name=_name(body.name),
        instructions="",
        created_at=datetime.now(UTC).isoformat(timespec="milliseconds"),
    )
    with closing(connect()) as conn, conn:
        conn.execute(
            "INSERT INTO projects (id, name, instructions, created_at) "
            "VALUES (:id, :name, :instructions, :created_at)",
            project.model_dump(),
        )
    return project


@router.patch("/{project_id}")
def change_project(project_id: str, body: Change) -> Project:
    name = _name(body.name) if body.name is not None else None
    with closing(connect()) as conn:
        with conn:
            conn.execute(
                "UPDATE projects SET name = coalesce(?, name), "
                "instructions = coalesce(?, instructions) WHERE id = ?",
                (name, body.instructions, project_id),
            )
        found = find(conn, project_id)
    if found is None:
        raise HTTPException(404, "No such space")
    return found


@router.delete("/{project_id}", status_code=204)
def delete_project(project_id: str) -> None:
    """Its files go with it. Its chats stay, outside of any project."""
    with closing(connect()) as conn, conn:
        if not conn.execute("DELETE FROM projects WHERE id = ?", (project_id,)).rowcount:
            raise HTTPException(404, "No such space")


@router.get("/{project_id}/files")
def list_files(project_id: str) -> list[files.File]:
    with closing(connect()) as conn:
        return files.listed(conn, project_id)


@router.post("/{project_id}/files", status_code=201)
async def add_file(project_id: str, request: Request) -> files.File:
    """The file is the body of the request and its name is in a header, so nothing is written to
    disk on the way."""
    name = files.tidy(unquote(request.headers.get("x-file-name", "")))
    if not name:
        raise HTTPException(422, "The file needs a name.")
    data = bytearray()
    async for piece in request.stream():
        data += piece
        if len(data) > LARGEST:
            raise HTTPException(413, f"{name} is over {LARGEST // 1024**2} MB.")

    def keep() -> files.File:
        with closing(connect()) as conn:
            if find(conn, project_id) is None:
                raise HTTPException(404, "No such space")
            text = files.read(name, bytes(data))
            with conn:
                return files.add(conn, project_id, name, len(data), text)

    try:
        return await anyio.to_thread.run_sync(keep)
    except files.FileProblem as problem:
        raise HTTPException(422, str(problem)) from problem


@router.delete("/{project_id}/files/{file_id}", status_code=204)
def remove_file(project_id: str, file_id: int) -> None:
    with closing(connect()) as conn, conn:
        if not files.remove(conn, project_id, file_id):
            raise HTTPException(404, "No such file")
