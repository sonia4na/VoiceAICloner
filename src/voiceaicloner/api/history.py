"""Generation history: browse, rename, favourite, download, pick takes."""

from __future__ import annotations

import re
from urllib.parse import quote

from fastapi import APIRouter, Depends
from fastapi.responses import FileResponse, Response
from pydantic import BaseModel

from .. import audio as A
from ..state import AppState
from .deps import get_state

router = APIRouter()


def download_name(item: dict, ext: str) -> str:
    base = item.get("title") or " ".join((item.get("text") or "").split()[:8])
    base = re.sub(r"\[[^\]]*\]", "", base)
    base = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "", base).strip(" .")[:60] or "speech"
    voice = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "", item.get("voice_name") or "").strip(" .")[:30]
    return f"{voice} - {base}.{ext}" if voice else f"{base}.{ext}"


def _disposition(name: str) -> str:
    ascii_name = name.encode("ascii", "ignore").decode() or "speech"
    return f"attachment; filename=\"{ascii_name}\"; filename*=UTF-8''{quote(name)}"


@router.get("/history")
def list_history(voice_id: str | None = None, q: str | None = None, limit: int = 50, offset: int = 0, state: AppState = Depends(get_state)) -> dict:
    return state.history.list(voice_id=voice_id, query=q, limit=max(1, min(limit, 500)), offset=max(0, offset))


@router.delete("/history")
def clear_history(state: AppState = Depends(get_state)) -> dict:
    return {"deleted": state.history.clear()}


@router.get("/history/{item_id}")
def get_item(item_id: str, state: AppState = Depends(get_state)) -> dict:
    return state.history.get(item_id)


class ItemPatch(BaseModel):
    title: str | None = None
    favorite: bool | None = None


@router.patch("/history/{item_id}")
def update_item(item_id: str, patch: ItemPatch, state: AppState = Depends(get_state)) -> dict:
    return state.history.update(item_id, patch.model_dump(exclude_unset=True))


@router.delete("/history/{item_id}")
def delete_item(item_id: str, state: AppState = Depends(get_state)) -> dict:
    state.history.delete(item_id)
    return {"ok": True}


@router.get("/history/{item_id}/audio.wav")
def audio_wav(item_id: str, download: bool = False, state: AppState = Depends(get_state)):
    path = state.history.audio_path(item_id)
    headers = {"Cache-Control": "no-cache"}
    if download:
        headers["Content-Disposition"] = _disposition(download_name(state.history.get(item_id), "wav"))
    return FileResponse(path, media_type="audio/wav", headers=headers)


@router.get("/history/{item_id}/audio.mp3")
def audio_mp3(item_id: str, state: AppState = Depends(get_state)):
    path = state.history.audio_path(item_id)
    data = A.mp3_bytes(A.read_audio(path))
    name = download_name(state.history.get(item_id), "mp3")
    return Response(data, media_type="audio/mpeg", headers={"Content-Disposition": _disposition(name)})


@router.get("/history/{item_id}/segments/{index}/takes/{take}/audio")
def take_audio(item_id: str, index: int, take: int, state: AppState = Depends(get_state)):
    return FileResponse(state.history.segment_take_path(item_id, index, take), media_type="audio/wav")


class ActiveTake(BaseModel):
    take: int


@router.put("/history/{item_id}/segments/{index}/active")
def set_active(item_id: str, index: int, body: ActiveTake, state: AppState = Depends(get_state)) -> dict:
    return state.history.set_active_take(item_id, index, body.take)
