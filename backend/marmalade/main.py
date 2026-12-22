# SPDX-License-Identifier: AGPL-3.0-or-later
from pathlib import Path

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles

from marmalade.chat import router as chat_router
from marmalade.settings import router as settings_router

app = FastAPI(title="Marmalade")
app.include_router(chat_router)
app.include_router(settings_router)


@app.get("/api/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


# In the built app the backend serves the frontend, so it is one local process.
FRONTEND_DIST = Path(__file__).resolve().parents[2] / "frontend" / "dist"
if FRONTEND_DIST.is_dir():
    app.mount("/", StaticFiles(directory=FRONTEND_DIST, html=True), name="frontend")
