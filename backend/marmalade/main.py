# SPDX-License-Identifier: AGPL-3.0-or-later
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles

from marmalade import engines
from marmalade.chat import router as chat_router
from marmalade.engine_routes import router as engine_router
from marmalade.settings import router as settings_router


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncGenerator[None]:
    yield
    engines.stop()  # an engine Marmalade started goes away with Marmalade


app = FastAPI(title="Marmalade", lifespan=lifespan)
app.include_router(chat_router)
app.include_router(engine_router)
app.include_router(settings_router)


@app.get("/api/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


# In the built app the backend serves the frontend, so it is one local process.
FRONTEND_DIST = Path(__file__).resolve().parents[2] / "frontend" / "dist"
if FRONTEND_DIST.is_dir():
    app.mount("/", StaticFiles(directory=FRONTEND_DIST, html=True), name="frontend")
