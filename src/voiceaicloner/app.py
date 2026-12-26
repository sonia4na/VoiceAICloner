"""FastAPI application factory."""

from __future__ import annotations

import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from . import __version__
from .config import WEB_DIR
from .downloads import ModelMissing
from .state import AppState
from .storage import NotFound

log = logging.getLogger(__name__)

LOCAL_HOSTS = {"127.0.0.1", "localhost", "[::1]"}

NOT_BUILT = """<!doctype html><meta charset=utf-8><title>VoiceAICloner</title>
<body style="font-family:system-ui;padding:40px"><h1>VoiceAICloner</h1>
<p>The user interface hasn't been built yet. Run <code>npm install</code> and <code>npm run build</code> in <code>frontend/</code>.</p>"""


def _hostname(header: str) -> str:
    """Host header without the port (DNS-rebinding guard: only local names are accepted)."""
    if header.startswith("["):
        return header.split("]")[0] + "]"
    return header.rsplit(":", 1)[0]


def create_app(state: AppState | None = None, *, extra_hosts: set[str] | None = None, preload: bool = True) -> FastAPI:
    state = state or AppState()
    allowed = LOCAL_HOSTS | (extra_hosts or set())

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        if preload:
            state.preload()
        yield
        state.close()

    app = FastAPI(title="VoiceAICloner", version=__version__, lifespan=lifespan, docs_url="/api/docs", openapi_url="/api/openapi.json")
    app.state.s = state

    @app.middleware("http")
    async def host_guard(request: Request, call_next):
        if _hostname(request.headers.get("host") or "") not in allowed:
            return JSONResponse({"detail": "Forbidden host"}, status_code=403)
        response = await call_next(request)
        if request.url.path.startswith("/api/"):
            response.headers.setdefault("Cache-Control", "no-store")
        return response

    @app.exception_handler(NotFound)
    async def not_found(_request: Request, exc: NotFound):
        return JSONResponse({"detail": str(exc)}, status_code=404)

    @app.exception_handler(ModelMissing)
    async def model_missing(_request: Request, exc: ModelMissing):
        return JSONResponse({"detail": str(exc), "model_key": exc.key, "code": "model_missing"}, status_code=409)

    @app.exception_handler(ValueError)
    async def bad_value(_request: Request, exc: ValueError):
        return JSONResponse({"detail": str(exc)}, status_code=400)

    from .api import generate, history, models, system, voices

    for module in (system, models, voices, generate, history):
        app.include_router(module.router, prefix="/api")

    assets = WEB_DIR / "assets"
    if assets.is_dir():
        app.mount("/assets", StaticFiles(directory=assets), name="assets")

    @app.get("/{path:path}", include_in_schema=False)
    async def spa(path: str):
        if path.startswith("api/"):
            return JSONResponse({"detail": "Not found"}, status_code=404)
        candidate = (WEB_DIR / path).resolve()
        if path and candidate.is_file() and WEB_DIR.resolve() in candidate.parents:
            return FileResponse(candidate)
        index = WEB_DIR / "index.html"
        if index.is_file():
            return FileResponse(index, headers={"Cache-Control": "no-cache"})
        return HTMLResponse(NOT_BUILT)

    return app
