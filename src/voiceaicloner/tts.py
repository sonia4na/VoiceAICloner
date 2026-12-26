"""TTS jobs: long-form generation, segment redo, voice design previews."""

from __future__ import annotations

import random
import time
from dataclasses import asdict, dataclass, replace

import numpy as np

from . import audio as A
from .config import write_json_atomic
from .downloads import ModelMissing
from .engine.base import GenParams
from .jobs import Job, JobCancelled
from .models_catalog import CATALOG
from .state import AppState
from .text import max_new_tokens_for, plan_segments, strip_tags

MAX_TEXT_CHARS = 50_000


@dataclass
class GenerateRequest:
    voice_id: str
    text: str
    style_id: str | None = None
    language: str | None = None
    model_key: str | None = None
    temperature: float | None = None
    seed: int | None = None
    clone_mode: str | None = None
    instruct: str | None = None
    sentence_pause_ms: int | None = None
    paragraph_pause_ms: int | None = None
    normalize: bool | None = None


def _new_seed() -> int:
    return random.randrange(1, 2**31 - 1)


def _params(state: AppState, req: GenerateRequest, voice: dict, seed: int) -> GenParams:
    s = state.settings.get()
    language = req.language or (voice.get("language") if voice.get("language") not in (None, "") else s.language)
    return GenParams(
        language=language or "Auto",
        temperature=float(req.temperature if req.temperature is not None else s.temperature),
        seed=seed,
        clone_mode=req.clone_mode or s.clone_mode,
        instruct=(req.instruct or "").strip() or None,
    )


def _check_model(state: AppState, key: str, kind: str) -> None:
    spec = CATALOG.get(key)
    if spec is None or spec.kind != kind:
        raise ValueError(f"'{key}' can't be used here.")
    if not state.downloads.is_installed(key, state.engine.files_backend):
        raise ModelMissing(key)


def _stream_segment(job: Job, engine, index: int, text: str, ref_path, ref_text: str, params: GenParams) -> np.ndarray:
    job.emit("segment_start", index=index)
    chunks: list[np.ndarray] = []
    for n, chunk in enumerate(engine.stream_clone(text, ref_path, ref_text, params, max_new_tokens_for(text), job.cancel_event)):
        if chunk.size == 0:
            continue
        chunks.append(chunk)
        job.emit("audio", index=index, chunk=n, pcm=A.pcm16_b64(chunk))
    if job.cancelled:
        raise JobCancelled()
    raw = np.concatenate(chunks) if chunks else np.zeros(0, dtype=np.float32)
    trimmed = A.trim_silence(raw)
    final = trimmed if trimmed.size else raw
    job.emit("segment_done", index=index, duration=A.duration(final))
    return final


def start_generate(state: AppState, req: GenerateRequest) -> Job:
    text = (req.text or "").strip()
    if not text:
        raise ValueError("Type something to say first.")
    if len(text) > MAX_TEXT_CHARS:
        raise ValueError(f"That's a lot of text — please keep it under {MAX_TEXT_CHARS:,} characters per generation.")
    voice, style, ref_path = state.voices.resolve(req.voice_id, req.style_id)
    s = state.settings.get()
    model_key = req.model_key or s.model_key
    _check_model(state, model_key, "base")
    sentence_ms = req.sentence_pause_ms if req.sentence_pause_ms is not None else s.sentence_pause_ms
    paragraph_ms = req.paragraph_pause_ms if req.paragraph_pause_ms is not None else s.paragraph_pause_ms
    plan = plan_segments(text, sentence_pause_ms=sentence_ms, paragraph_pause_ms=paragraph_ms)
    if not plan.segments:
        raise ValueError("There are no words to read in that text.")
    seed = req.seed if req.seed is not None else _new_seed()
    params = _params(state, req, voice, seed)
    normalize = s.normalize if req.normalize is None else req.normalize
    state.settings.update({"last_voice_id": voice["id"]})

    job = Job("generate", {"voice_id": voice["id"], "segments": len(plan.segments)})

    def run(job: Job) -> None:
        engine = state.engine.ensure(model_key, lambda m: job.emit("status", message=m))
        job.emit("plan", lead_ms=plan.lead_ms, seed=seed, segments=[seg.to_dict() for seg in plan.segments])
        t0 = time.perf_counter()
        audios = []
        for seg in plan.segments:
            if job.cancelled:
                raise JobCancelled()
            p = replace(params, seed=seed + seg.index)
            audios.append(_stream_segment(job, engine, seg.index, seg.text, ref_path, style["ref_text"], p))
        elapsed = time.perf_counter() - t0
        item = {
            "text": text,
            "title": None,
            "voice_id": voice["id"],
            "voice_name": voice["name"],
            "style_id": style["id"],
            "style_label": style.get("label"),
            "model_key": model_key,
            "language": params.language,
            "params": asdict(params),
            "seed": seed,
            "lead_ms": plan.lead_ms,
            "normalize": normalize,
            "engine": engine.info().engine,
            "segments": [
                {"index": seg.index, "text": seg.text, "pause_after_ms": seg.pause_after_ms, "seed": seed + seg.index}
                for seg in plan.segments
            ],
        }
        speech_seconds = sum(len(a) for a in audios) / A.SAMPLE_RATE
        item["gen_seconds"] = round(elapsed, 2)
        item["speed"] = round(speech_seconds / elapsed, 2) if elapsed > 0 else None
        saved = state.history.create(item, audios)
        job.emit("done", item=saved)

    return state.jobs.start(job, run)


def start_regenerate_segment(state: AppState, item_id: str, index: int, text: str | None = None, seed: int | None = None) -> Job:
    item = state.history.get(item_id)
    seg = next((s for s in item["segments"] if s["index"] == index), None)
    if seg is None:
        raise ValueError("That part doesn't exist any more.")
    try:
        voice, style, ref_path = state.voices.resolve(item["voice_id"], item.get("style_id"))
    except Exception:
        raise ValueError("The voice used for this clip was deleted, so this part can't be redone.") from None
    seg_text = (text or "").strip() or seg["takes"][seg["active"]].get("text") or seg["text"]
    new_seed = seed if seed is not None else _new_seed()
    params = GenParams(**{**item.get("params", {}), "seed": new_seed})
    model_key = item.get("model_key") or state.settings.get().model_key
    _check_model(state, model_key, "base")

    job = Job("regenerate", {"item_id": item_id, "index": index})

    def run(job: Job) -> None:
        engine = state.engine.ensure(model_key, lambda m: job.emit("status", message=m))
        job.emit("plan", lead_ms=0, seed=new_seed, segments=[{"index": index, "text": seg_text, "pause_after_ms": 0}])
        audio = _stream_segment(job, engine, index, seg_text, ref_path, style["ref_text"], params)
        saved = state.history.add_take(item_id, index, audio, new_seed, seg_text)
        job.emit("done", item=saved)

    return state.jobs.start(job, run)


def start_design(state: AppState, instruct: str, text: str, language: str = "Auto", seed: int | None = None) -> Job:
    instruct = (instruct or "").strip()
    text = strip_tags(text or "")
    if not instruct:
        raise ValueError("Describe the voice you want first.")
    if not text:
        raise ValueError("Add a sentence for the new voice to say.")
    if len(text) > 400:
        raise ValueError("Keep the sample sentence short (under 400 characters).")
    seed = seed if seed is not None else _new_seed()
    _check_model(state, "design-1.7b", "design")
    params = GenParams(language=language or "Auto", seed=seed)
    job = Job("design", {"instruct": instruct})

    def run(job: Job) -> None:
        engine = state.engine.ensure("design-1.7b", lambda m: job.emit("status", message=m))
        job.emit("plan", lead_ms=0, seed=seed, segments=[{"index": 0, "text": text, "pause_after_ms": 0}])
        job.emit("segment_start", index=0)
        chunks = []
        for n, chunk in enumerate(engine.stream_design(text, instruct, params, max_new_tokens_for(text), job.cancel_event)):
            chunks.append(chunk)
            job.emit("audio", index=0, chunk=n, pcm=A.pcm16_b64(chunk))
        if job.cancelled:
            raise JobCancelled()
        raw = np.concatenate(chunks) if chunks else np.zeros(0, dtype=np.float32)
        audio = A.prepare_reference(raw)
        A.write_wav(state.paths.tmp / f"design-{job.id}.wav", audio)
        preview = {"id": job.id, "text": text, "instruct": instruct, "language": params.language, "duration": A.duration(audio), "seed": seed}
        write_json_atomic(state.paths.tmp / f"design-{job.id}.json", preview)
        job.emit("segment_done", index=0, duration=A.duration(audio))
        job.emit("done", preview=preview)

    return state.jobs.start(job, run)
