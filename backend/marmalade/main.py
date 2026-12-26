# SPDX-License-Identifier: AGPL-3.0-or-later
import logging
from collections.abc import AsyncGenerator, Awaitable, Callable
from contextlib import asynccontextmanager, closing
from pathlib import Path
from urllib.parse import urlsplit

import anyio
import anyio.to_thread
from fastapi import FastAPI, Request, Response
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles

from marmalade import engines, settings
from marmalade.chat import router as chat_router
from marmalade.db import connect
from marmalade.money import accounts
from marmalade.money.routes import router as money_router
from marmalade.money.simplefin import SimpleFinError
from marmalade.projects import router as projects_router
from marmalade.secrets_store import SecretsUnavailable
from marmalade.settings_routes import router as settings_router

log = logging.getLogger("marmalade")
LOCAL = {"127.0.0.1", "localhost", "::1"}
CHORES_EVERY = 60  # seconds


def _sync_if_due() -> None:
    with closing(connect()) as conn:
        due = accounts.due(conn)
    if due:
        accounts.sync()


def _chores(first: bool) -> None:
    """What the settings ask to happen by itself: the daily sync, stopping an idle engine and
    starting one when the app opens."""
    chosen = settings.load()
    if first and chosen.start_on_open and chosen.engine_source == "managed":
        try:
            engines.start()
        except engines.EngineBusy as error:
            log.info("The engine was not started: %s", error)
    engines.stop_if_idle(chosen.stop_when_idle)
    if chosen.auto_sync:
        try:
            _sync_if_due()
        except (SimpleFinError, SecretsUnavailable) as error:
            log.info("The daily sync did not run: %s", error)


async def _keep_doing_chores() -> None:
    first = True
    while True:
        await anyio.sleep(2 if first else CHORES_EVERY)
        try:
            await anyio.to_thread.run_sync(_chores, first)
        except Exception:
            log.exception("A background task failed")
        first = False


def _sort_again() -> None:
    """The sorting rules improve between versions, so saved payments are sorted by them again."""
    try:
        with closing(connect()) as conn:
            accounts.sort_again(conn)
    except Exception:
        log.exception("Saved payments were not sorted again")


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncGenerator[None]:
    await anyio.to_thread.run_sync(_sort_again)
    async with anyio.create_task_group() as group:
        group.start_soon(_keep_doing_chores)
        yield
        group.cancel_scope.cancel()
    engines.stop()  # an engine Marmalade started goes away with Marmalade


app = FastAPI(title="Marmalade", lifespan=lifespan, docs_url=None, redoc_url=None)


def _is_local(host: str) -> bool:
    return (urlsplit(f"//{host}").hostname or "") in LOCAL


@app.middleware("http")
async def only_this_computer(
    request: Request, call_next: Callable[[Request], Awaitable[Response]]
) -> Response:
    """Other websites open in the browser must not reach the user's data through localhost: the
    address has to be a local one, and so does the page a request comes from."""
    origin = request.headers.get("origin")
    foreign = origin is not None and not _is_local(urlsplit(origin).netloc)
    if (
        not _is_local(request.headers.get("host", ""))
        or foreign
        or request.headers.get("sec-fetch-site") == "cross-site"
        and request.url.path.startswith("/api")
    ):
        return JSONResponse({"detail": "Marmalade only answers this computer."}, 403)
    response = await call_next(request)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "SAMEORIGIN"
    response.headers["Referrer-Policy"] = "no-referrer"
    return response


@app.exception_handler(SecretsUnavailable)
async def secrets_unavailable(_: Request, error: Exception) -> JSONResponse:
    return JSONResponse({"detail": str(error)}, 503)


app.include_router(chat_router)
app.include_router(projects_router)
app.include_router(settings_router)
app.include_router(money_router)


@app.get("/api/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


# In the built app the backend serves the frontend, so it is one local process.
FRONTEND_DIST = Path(__file__).resolve().parents[2] / "frontend" / "dist"
if FRONTEND_DIST.is_dir():
    app.mount("/", StaticFiles(directory=FRONTEND_DIST, html=True), name="frontend")
