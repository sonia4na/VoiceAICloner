"""Model downloads and removal."""

from __future__ import annotations

from fastapi import APIRouter, Depends

from ..models_catalog import get_spec
from ..state import AppState
from .deps import get_state

router = APIRouter()


@router.get("/models")
def list_models(state: AppState = Depends(get_state)) -> dict:
    return {"backend": state.engine.files_backend, "models": state.downloads.all_status(state.engine.files_backend)}


@router.post("/models/{key}/download")
def download(key: str, state: AppState = Depends(get_state)) -> dict:
    get_spec(key)
    return state.downloads.start(key, state.engine.files_backend)


@router.post("/models/{key}/cancel")
def cancel(key: str, state: AppState = Depends(get_state)) -> dict:
    get_spec(key)
    state.downloads.cancel(key)
    return state.downloads.status(key, state.engine.files_backend)


@router.delete("/models/{key}")
def delete(key: str, state: AppState = Depends(get_state)) -> dict:
    spec = get_spec(key)

    def release() -> None:
        if spec.kind == "asr":
            state.transcriber.unload()
        elif state.engine.model_key == key:
            state.engine.unload()

    state.worker.submit(release, priority=1).result(timeout=600)
    state.downloads.delete(key, state.engine.files_backend)
    return state.downloads.status(key, state.engine.files_backend)
