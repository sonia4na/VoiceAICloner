"""System info, settings, app-wide events, engine control."""

from __future__ import annotations

import os
import subprocess
import sys
import threading
from dataclasses import asdict
from typing import Any

from fastapi import APIRouter, Depends, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel

from .. import __version__
from ..config import LANGUAGES, PROJECT_ROOT, Settings
from ..jobs import sse_events
from ..models_catalog import CATALOG
from ..state import AppState
from .deps import get_state

router = APIRouter()


def _settings_payload(state: AppState) -> dict:
    return asdict(state.settings.get())


@router.get("/system")
def system(state: AppState = Depends(get_state)) -> dict:
    s = state.settings.get()
    backend = state.engine.files_backend
    return {
        "version": __version__,
        "device": state.engine.device(),
        "engine": state.engine.info(),
        "settings": asdict(s),
        "first_run": not s.first_run_complete,
        "languages": LANGUAGES,
        "data_dir": str(state.paths.root),
        "voice_count": len(state.voices.list()),
        "models": state.downloads.all_status(backend),
        "fake": state.fake,
        "platform": sys.platform,
    }


@router.get("/events")
async def events(request: Request, state: AppState = Depends(get_state)):
    start = state.events.last_seq
    return StreamingResponse(
        sse_events(state.events, request.is_disconnected, start_seq=start, stop_on_terminal=False, should_stop=state.stopping),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


class SettingsPatch(BaseModel):
    model_config = {"extra": "ignore"}
    model_key: str | None = None
    language: str | None = None
    temperature: float | None = None
    sentence_pause_ms: int | None = None
    paragraph_pause_ms: int | None = None
    normalize: bool | None = None
    clone_mode: str | None = None
    auto_transcribe: bool | None = None
    default_voice_id: str | None = None
    first_run_complete: bool | None = None
    output_format: str | None = None


@router.put("/settings")
def update_settings(patch: SettingsPatch, state: AppState = Depends(get_state)) -> dict:
    changes: dict[str, Any] = {k: v for k, v in patch.model_dump(exclude_unset=True).items() if k in Settings.field_names()}
    changes = {k: v for k, v in changes.items() if v is not None or k == "default_voice_id"}
    if "model_key" in changes and (changes["model_key"] not in CATALOG or CATALOG[changes["model_key"]].kind != "base"):
        raise ValueError("Unknown model.")
    if "language" in changes and changes["language"] not in LANGUAGES:
        raise ValueError("Unsupported language.")
    if "clone_mode" in changes and changes["clone_mode"] not in ("icl", "xvec"):
        raise ValueError("Unknown voice match mode.")
    if "output_format" in changes and changes["output_format"] not in ("wav", "mp3"):
        raise ValueError("Unknown output format.")
    if "temperature" in changes:
        changes["temperature"] = float(min(1.5, max(0.1, changes["temperature"])))
    for key in ("sentence_pause_ms", "paragraph_pause_ms"):
        if key in changes:
            changes[key] = int(min(3000, max(0, changes[key])))
    s = state.settings.update(changes)
    if "model_key" in changes and not state.fake:
        state.preload()
    return asdict(s)


class LoadRequest(BaseModel):
    model_key: str | None = None


@router.post("/engine/load")
def engine_load(req: LoadRequest, state: AppState = Depends(get_state)) -> dict:
    key = req.model_key or state.settings.get().model_key
    if key not in CATALOG or CATALOG[key].kind == "asr":
        raise ValueError("Unknown model.")

    def task() -> None:
        try:
            state.engine.ensure(key)
        except Exception:  # noqa: BLE001
            pass

    state.worker.submit(task, priority=15)
    return state.engine.info()


@router.post("/engine/reload")
def engine_reload(state: AppState = Depends(get_state)) -> dict:
    key = state.engine.model_key or state.settings.get().model_key

    def task() -> None:
        state.engine.unload()
        state.engine.reset_fallback()
        try:
            state.engine.ensure(key)
        except Exception:  # noqa: BLE001
            pass

    state.worker.submit(task, priority=15)
    return state.engine.info()


class FolderRequest(BaseModel):
    which: str = "data"


@router.post("/open-folder")
def open_folder(req: FolderRequest, state: AppState = Depends(get_state)) -> dict:
    target = {"data": state.paths.root, "history": state.paths.history, "voices": state.paths.voices, "models": state.paths.models}.get(req.which, state.paths.root)
    target.mkdir(parents=True, exist_ok=True)
    if sys.platform == "win32":
        os.startfile(str(target))  # noqa: S606
    elif sys.platform == "darwin":
        subprocess.Popen(["open", str(target)])
    else:
        subprocess.Popen(["xdg-open", str(target)])
    return {"ok": True, "path": str(target)}


@router.post("/shortcut")
def create_shortcut() -> dict:
    script = PROJECT_ROOT / "scripts" / "create-shortcut.ps1"
    if sys.platform != "win32" or not script.is_file():
        raise ValueError("Shortcuts can only be created on Windows.")
    try:
        result = subprocess.run(
            ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(script), "-Quiet"],
            capture_output=True,
            text=True,
            timeout=30,
            creationflags=0x08000000,  # CREATE_NO_WINDOW
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise ValueError(f"Couldn't create the shortcut: {exc}") from exc
    if result.returncode != 0:
        raise ValueError("Couldn't create the shortcut: " + (result.stderr.strip().splitlines() or ["unknown error"])[-1])
    return {"ok": True}


@router.post("/shutdown")
def shutdown(state: AppState = Depends(get_state)) -> dict:
    state.shutdown_requested = True
    server = getattr(state, "server", None)
    if server is not None:
        threading.Timer(0.5, lambda: setattr(server, "should_exit", True)).start()
    return {"ok": True}


@router.get("/health")
def health() -> dict:
    return {"ok": True, "app": "voiceaicloner", "version": __version__}
