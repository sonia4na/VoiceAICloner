"""Shared helpers for routers."""

from __future__ import annotations

from fastapi import Request, UploadFile

from ..state import AppState

MAX_UPLOAD_BYTES = 50 * 1024 * 1024


def get_state(request: Request) -> AppState:
    return request.app.state.s


async def read_upload(file: UploadFile) -> bytes:
    data = await file.read(MAX_UPLOAD_BYTES + 1)
    if len(data) > MAX_UPLOAD_BYTES:
        raise ValueError("That file is too large (50 MB max).")
    if not data:
        raise ValueError("The audio file is empty.")
    return data


def decode_audio(data: bytes, sr: int = 24000):
    from .. import audio as A

    try:
        return A.read_audio(data, sr)
    except Exception:  # noqa: BLE001
        raise ValueError("Couldn't read that audio. Please use a WAV file (the app converts other formats for you).") from None
