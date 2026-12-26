"""Voices, their reference samples, audio analysis and transcription."""

from __future__ import annotations

import asyncio

from fastapi import APIRouter, Depends, File, Form, UploadFile
from fastapi.responses import FileResponse
from pydantic import BaseModel

from .. import audio as A
from ..config import LANGUAGES, read_json
from ..state import AppState
from ..storage import NotFound, check_id
from .deps import decode_audio, get_state, read_upload

router = APIRouter()

MIN_REF_SECONDS = 1.0
MAX_REF_SECONDS = 60.0


def _clean_language(language: str | None) -> str:
    return language if language in LANGUAGES else "Auto"


def _prepare(data: bytes):
    raw = decode_audio(data)
    seconds = A.duration(raw)
    if seconds < MIN_REF_SECONDS:
        raise ValueError("That sample is too short. Please use 5–20 seconds of clear speech.")
    if seconds > MAX_REF_SECONDS:
        raise ValueError("That sample is too long. Trim it to under a minute (10–20 seconds works best).")
    return A.prepare_reference(raw), raw


def _require_consent(consent: bool) -> None:
    if not consent:
        raise ValueError("Please confirm this is your voice or that you have permission to use it.")


@router.get("/voices")
def list_voices(state: AppState = Depends(get_state)) -> list[dict]:
    return state.voices.list()


@router.post("/voices")
async def create_voice(
    name: str = Form(...),
    ref_text: str = Form(...),
    language: str = Form("Auto"),
    label: str = Form("Default"),
    consent: bool = Form(False),
    audio: UploadFile = File(...),
    state: AppState = Depends(get_state),
) -> dict:
    _require_consent(consent)
    if not ref_text.strip():
        raise ValueError("Add the words spoken in the sample (or use Auto-transcribe).")
    ref, raw = _prepare(await read_upload(audio))
    voice = state.voices.create(name, ref, ref_text, language=_clean_language(language), label=label, original=raw)
    if not state.settings.get().default_voice_id:
        state.settings.update({"default_voice_id": voice["id"]})
    return voice


@router.get("/voices/{voice_id}")
def get_voice(voice_id: str, state: AppState = Depends(get_state)) -> dict:
    return state.voices.get(voice_id)


class VoicePatch(BaseModel):
    name: str | None = None
    language: str | None = None
    favorite: bool | None = None
    default_style_id: str | None = None


@router.patch("/voices/{voice_id}")
def update_voice(voice_id: str, patch: VoicePatch, state: AppState = Depends(get_state)) -> dict:
    changes = patch.model_dump(exclude_unset=True)
    if "language" in changes:
        changes["language"] = _clean_language(changes["language"])
    if "name" in changes and changes["name"] is not None and not changes["name"].strip():
        raise ValueError("The voice needs a name.")
    return state.voices.update(voice_id, changes)


@router.delete("/voices/{voice_id}")
def delete_voice(voice_id: str, state: AppState = Depends(get_state)) -> dict:
    state.voices.delete(voice_id)
    s = state.settings.get()
    changes = {}
    if s.default_voice_id == voice_id:
        remaining = state.voices.list()
        changes["default_voice_id"] = remaining[0]["id"] if remaining else None
    if s.last_voice_id == voice_id:
        changes["last_voice_id"] = None
    if changes:
        state.settings.update(changes)
    return {"ok": True}


@router.post("/voices/{voice_id}/styles")
async def add_style(
    voice_id: str,
    ref_text: str = Form(...),
    label: str = Form("New sample"),
    consent: bool = Form(False),
    audio: UploadFile = File(...),
    state: AppState = Depends(get_state),
) -> dict:
    _require_consent(consent)
    state.voices.get(voice_id)
    if not ref_text.strip():
        raise ValueError("Add the words spoken in the sample.")
    ref, raw = _prepare(await read_upload(audio))
    state.voices.add_style(voice_id, ref, ref_text, label, original=raw)
    return state.voices.get(voice_id)


class StylePatch(BaseModel):
    label: str | None = None
    ref_text: str | None = None


@router.patch("/voices/{voice_id}/styles/{style_id}")
def update_style(voice_id: str, style_id: str, patch: StylePatch, state: AppState = Depends(get_state)) -> dict:
    if patch.ref_text is not None and not patch.ref_text.strip():
        raise ValueError("The transcript can't be empty.")
    state.voices.update_style(voice_id, style_id, patch.model_dump(exclude_unset=True))
    return state.voices.get(voice_id)


@router.delete("/voices/{voice_id}/styles/{style_id}")
def delete_style(voice_id: str, style_id: str, state: AppState = Depends(get_state)) -> dict:
    return state.voices.delete_style(voice_id, style_id)


@router.get("/voices/{voice_id}/styles/{style_id}/audio")
def style_audio(voice_id: str, style_id: str, original: bool = False, state: AppState = Depends(get_state)):
    path = state.voices.style_path(voice_id, style_id, original=original)
    if not path.is_file():
        raise NotFound("Audio not found")
    return FileResponse(path, media_type="audio/wav")


class FromDesign(BaseModel):
    preview_id: str
    name: str
    language: str | None = None
    consent: bool = True


@router.post("/voices/from-design")
def voice_from_design(req: FromDesign, state: AppState = Depends(get_state)) -> dict:
    pid = check_id(req.preview_id)
    wav = state.paths.tmp / f"design-{pid}.wav"
    meta_path = state.paths.tmp / f"design-{pid}.json"
    if not wav.is_file() or not meta_path.is_file():
        raise NotFound("That preview has expired. Please generate it again.")
    meta = read_json(meta_path)
    ref = A.read_audio(wav)
    voice = state.voices.create(
        req.name or "Designed voice",
        ref,
        meta["text"],
        language=_clean_language(req.language or meta.get("language")),
        source="design",
        label="Designed",
        design_prompt=meta.get("instruct"),
    )
    if not state.settings.get().default_voice_id:
        state.settings.update({"default_voice_id": voice["id"]})
    return voice


@router.get("/design/{preview_id}/audio")
def design_audio(preview_id: str, state: AppState = Depends(get_state)):
    wav = state.paths.tmp / f"design-{check_id(preview_id)}.wav"
    if not wav.is_file():
        raise NotFound("Preview not found")
    return FileResponse(wav, media_type="audio/wav")


@router.post("/audio/analyze")
async def analyze(audio: UploadFile = File(...)) -> dict:
    raw = decode_audio(await read_upload(audio))
    return A.analyze(raw)


@router.post("/transcribe")
async def transcribe(audio: UploadFile = File(...), language: str = Form("Auto"), state: AppState = Depends(get_state)) -> dict:
    data = await read_upload(audio)
    audio16k = decode_audio(data, 16000)
    if A.duration(audio16k, 16000) > 120:
        raise ValueError("That clip is too long to transcribe (2 minutes max).")
    fut = state.worker.submit(lambda: state.transcriber.transcribe(audio16k, _clean_language(language)), priority=5)
    return await asyncio.wrap_future(fut)
