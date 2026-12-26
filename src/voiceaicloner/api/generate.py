"""Generation jobs (TTS, segment redo, voice design) and their event streams."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Header, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from .. import tts
from ..jobs import sse_events
from ..state import AppState
from ..storage import NotFound
from ..text import estimate_seconds, plan_segments
from .deps import get_state

router = APIRouter()


class GenerateBody(BaseModel):
    voice_id: str
    text: str = Field(max_length=tts.MAX_TEXT_CHARS + 1000)
    style_id: str | None = None
    language: str | None = None
    model_key: str | None = None
    temperature: float | None = Field(default=None, ge=0.1, le=1.5)
    seed: int | None = Field(default=None, ge=0, le=2**31 - 1)
    clone_mode: str | None = None
    instruct: str | None = Field(default=None, max_length=500)
    sentence_pause_ms: int | None = Field(default=None, ge=0, le=3000)
    paragraph_pause_ms: int | None = Field(default=None, ge=0, le=5000)
    normalize: bool | None = None


@router.post("/generate")
def generate(body: GenerateBody, state: AppState = Depends(get_state)) -> dict:
    job = tts.start_generate(state, tts.GenerateRequest(**body.model_dump()))
    return job.to_dict()


class PlanBody(BaseModel):
    text: str
    sentence_pause_ms: int | None = None
    paragraph_pause_ms: int | None = None


@router.post("/plan")
def plan(body: PlanBody, state: AppState = Depends(get_state)) -> dict:
    s = state.settings.get()
    p = plan_segments(
        body.text,
        sentence_pause_ms=body.sentence_pause_ms if body.sentence_pause_ms is not None else s.sentence_pause_ms,
        paragraph_pause_ms=body.paragraph_pause_ms if body.paragraph_pause_ms is not None else s.paragraph_pause_ms,
    )
    return {**p.to_dict(), "estimate_seconds": round(estimate_seconds(body.text), 1)}


class DesignBody(BaseModel):
    instruct: str = Field(max_length=1000)
    text: str = Field(max_length=1000)
    language: str = "Auto"
    seed: int | None = Field(default=None, ge=0, le=2**31 - 1)


@router.post("/design")
def design(body: DesignBody, state: AppState = Depends(get_state)) -> dict:
    return tts.start_design(state, body.instruct, body.text, body.language, body.seed).to_dict()


class RegenerateBody(BaseModel):
    text: str | None = Field(default=None, max_length=1000)
    seed: int | None = Field(default=None, ge=0, le=2**31 - 1)


@router.post("/history/{item_id}/segments/{index}/regenerate")
def regenerate(item_id: str, index: int, body: RegenerateBody, state: AppState = Depends(get_state)) -> dict:
    return tts.start_regenerate_segment(state, item_id, index, body.text, body.seed).to_dict()


@router.get("/jobs/{job_id}")
def job_info(job_id: str, state: AppState = Depends(get_state)) -> dict:
    job = state.jobs.get(job_id)
    if job is None:
        raise NotFound("Job not found")
    return job.to_dict()


@router.get("/jobs/{job_id}/events")
async def job_events(job_id: str, request: Request, after: int = 0, last_event_id: str | None = Header(default=None), state: AppState = Depends(get_state)):
    job = state.jobs.get(job_id)
    if job is None:
        raise NotFound("Job not found")
    start = after
    if last_event_id and last_event_id.isdigit():
        start = max(start, int(last_event_id))
    return StreamingResponse(
        sse_events(job.events, request.is_disconnected, start_seq=start, should_stop=state.stopping),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@router.post("/jobs/{job_id}/cancel")
def cancel(job_id: str, state: AppState = Depends(get_state)) -> dict:
    if not state.jobs.cancel(job_id):
        raise NotFound("Job not found")
    return {"ok": True}
