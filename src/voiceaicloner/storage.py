"""File-based storage for voices and generation history."""

from __future__ import annotations

import hashlib
import re
import secrets
import shutil
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import numpy as np

from . import audio as A
from .config import SAMPLE_RATE, read_json, write_json_atomic

_ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,64}$")


class NotFound(Exception):
    pass


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def new_id(prefix: str = "") -> str:
    return prefix + secrets.token_hex(5)


def check_id(value: str) -> str:
    if not isinstance(value, str) or not _ID_RE.match(value):
        raise NotFound(f"Invalid id: {value!r}")
    return value


def _hash8(audio: np.ndarray) -> str:
    return hashlib.sha1(A.pcm16(audio)).hexdigest()[:8]


class VoiceStore:
    """voices/<id>/voice.json + styles/<style_id>-<hash>.wav (+ .original.wav)."""

    def __init__(self, root: Path):
        self.root = root
        self._lock = threading.RLock()

    def _dir(self, voice_id: str) -> Path:
        return self.root / check_id(voice_id)

    def _write(self, voice: dict) -> dict:
        voice["updated_at"] = now_iso()
        write_json_atomic(self._dir(voice["id"]) / "voice.json", voice)
        return voice

    def list(self) -> list[dict]:
        out = []
        with self._lock:
            if not self.root.exists():
                return []
            for d in self.root.iterdir():
                f = d / "voice.json"
                if f.is_file():
                    try:
                        out.append(read_json(f))
                    except (OSError, ValueError):
                        continue
        out.sort(key=lambda v: v.get("created_at", ""), reverse=True)
        return out

    def get(self, voice_id: str) -> dict:
        f = self._dir(voice_id) / "voice.json"
        if not f.is_file():
            raise NotFound(f"Voice not found: {voice_id}")
        return read_json(f)

    def create(
        self,
        name: str,
        audio: np.ndarray,
        ref_text: str,
        *,
        language: str = "Auto",
        source: str = "recording",
        label: str = "Default",
        original: np.ndarray | None = None,
        design_prompt: str | None = None,
    ) -> dict:
        with self._lock:
            voice_id = new_id("v")
            voice = {
                "id": voice_id,
                "name": name.strip() or "My voice",
                "language": language,
                "source": source,
                "design_prompt": design_prompt,
                "created_at": now_iso(),
                "updated_at": now_iso(),
                "default_style_id": None,
                "favorite": False,
                "styles": [],
            }
            self._dir(voice_id).mkdir(parents=True, exist_ok=True)
            style = self._save_style_files(voice_id, audio, ref_text, label, original)
            voice["styles"].append(style)
            voice["default_style_id"] = style["id"]
            return self._write(voice)

    def _save_style_files(self, voice_id: str, audio: np.ndarray, ref_text: str, label: str, original: np.ndarray | None) -> dict:
        style_id = new_id("s")
        styles_dir = self._dir(voice_id) / "styles"
        filename = f"{style_id}-{_hash8(audio)}.wav"
        A.write_wav(styles_dir / filename, audio)
        original_name = None
        if original is not None:
            original_name = f"{style_id}.original.wav"
            A.write_wav(styles_dir / original_name, original)
        return {
            "id": style_id,
            "label": label.strip() or "Default",
            "ref_text": ref_text.strip(),
            "file": f"styles/{filename}",
            "original": f"styles/{original_name}" if original_name else None,
            "duration": A.duration(audio),
            "created_at": now_iso(),
        }

    def update(self, voice_id: str, changes: dict[str, Any]) -> dict:
        with self._lock:
            voice = self.get(voice_id)
            for key in ("name", "language", "favorite"):
                if key in changes and changes[key] is not None:
                    voice[key] = changes[key]
            if changes.get("default_style_id"):
                self._find_style(voice, changes["default_style_id"])
                voice["default_style_id"] = changes["default_style_id"]
            return self._write(voice)

    def delete(self, voice_id: str) -> None:
        with self._lock:
            d = self._dir(voice_id)
            if not d.exists():
                raise NotFound(f"Voice not found: {voice_id}")
            shutil.rmtree(d)

    def add_style(self, voice_id: str, audio: np.ndarray, ref_text: str, label: str, original: np.ndarray | None = None) -> dict:
        with self._lock:
            voice = self.get(voice_id)
            style = self._save_style_files(voice_id, audio, ref_text, label, original)
            voice["styles"].append(style)
            self._write(voice)
            return style

    def update_style(self, voice_id: str, style_id: str, changes: dict[str, Any]) -> dict:
        with self._lock:
            voice = self.get(voice_id)
            style = self._find_style(voice, style_id)
            if changes.get("label"):
                style["label"] = str(changes["label"]).strip()
            if changes.get("ref_text") is not None:
                style["ref_text"] = str(changes["ref_text"]).strip()
            self._write(voice)
            return style

    def delete_style(self, voice_id: str, style_id: str) -> dict:
        with self._lock:
            voice = self.get(voice_id)
            style = self._find_style(voice, style_id)
            if len(voice["styles"]) <= 1:
                raise ValueError("A voice needs at least one sample.")
            voice["styles"] = [s for s in voice["styles"] if s["id"] != style_id]
            for key in ("file", "original"):
                if style.get(key):
                    (self._dir(voice_id) / style[key]).unlink(missing_ok=True)
            if voice["default_style_id"] == style_id:
                voice["default_style_id"] = voice["styles"][0]["id"]
            return self._write(voice)

    @staticmethod
    def _find_style(voice: dict, style_id: str | None) -> dict:
        sid = style_id or voice.get("default_style_id")
        for s in voice["styles"]:
            if s["id"] == sid:
                return s
        if style_id is None and voice["styles"]:
            return voice["styles"][0]
        raise NotFound(f"Sample not found: {style_id}")

    def resolve(self, voice_id: str, style_id: str | None = None) -> tuple[dict, dict, Path]:
        voice = self.get(voice_id)
        style = self._find_style(voice, style_id)
        return voice, style, self._dir(voice_id) / style["file"]

    def style_path(self, voice_id: str, style_id: str, original: bool = False) -> Path:
        voice = self.get(voice_id)
        style = self._find_style(voice, style_id)
        rel = style.get("original") if original and style.get("original") else style["file"]
        return self._dir(voice_id) / rel


class HistoryStore:
    """history/<id>/item.json + audio.wav + segments/NNN-tK.wav."""

    def __init__(self, root: Path):
        self.root = root
        self._lock = threading.RLock()

    def _dir(self, item_id: str) -> Path:
        return self.root / check_id(item_id)

    @staticmethod
    def new_item_id() -> str:
        return datetime.now().strftime("%Y%m%d-%H%M%S-") + secrets.token_hex(2)

    def create(self, item: dict, segment_audio: list[np.ndarray]) -> dict:
        with self._lock:
            item_id = item.get("id") or self.new_item_id()
            item["id"] = item_id
            item.setdefault("created_at", now_iso())
            item.setdefault("favorite", False)
            d = self._dir(item_id)
            (d / "segments").mkdir(parents=True, exist_ok=True)
            for seg, audio in zip(item["segments"], segment_audio):
                name = f"segments/{seg['index']:03d}-t1.wav"
                A.write_wav(d / name, audio)
                seg["takes"] = [{"file": name, "duration": A.duration(audio), "seed": seg.pop("seed", None), "text": seg["text"]}]
                seg["active"] = 0
            return self._assemble(item)

    def _assemble(self, item: dict) -> dict:
        d = self._dir(item["id"])
        parts = []
        for seg in item["segments"]:
            take = seg["takes"][seg["active"]]
            parts.append(A.read_audio(d / take["file"]))
        pauses = [int(s.get("pause_after_ms", 0)) for s in item["segments"]]
        full = A.concat_with_pauses(parts, pauses, SAMPLE_RATE, int(item.get("lead_ms", 0)))
        if item.get("normalize", True):
            full = A.normalize(full)
        A.write_wav(d / "audio.wav", full)
        item["duration"] = A.duration(full)
        item["peaks"] = A.peaks(full, 300)
        item["updated_at"] = now_iso()
        write_json_atomic(d / "item.json", item)
        return item

    def list(self, voice_id: str | None = None, query: str | None = None, limit: int = 100, offset: int = 0) -> dict:
        items = []
        with self._lock:
            if self.root.exists():
                for d in sorted(self.root.iterdir(), reverse=True):
                    f = d / "item.json"
                    if not f.is_file():
                        continue
                    try:
                        item = read_json(f)
                    except (OSError, ValueError):
                        continue
                    if voice_id and item.get("voice_id") != voice_id:
                        continue
                    if query and query.lower() not in (item.get("text", "") + " " + (item.get("title") or "")).lower():
                        continue
                    items.append(item)
        total = len(items)
        page = [self._summary(i) for i in items[offset : offset + limit]]
        return {"total": total, "items": page}

    @staticmethod
    def _summary(item: dict) -> dict:
        keys = ("id", "created_at", "title", "text", "voice_id", "voice_name", "style_id", "duration", "favorite", "model_key", "language", "peaks", "seed")
        return {k: item.get(k) for k in keys}

    def get(self, item_id: str) -> dict:
        f = self._dir(item_id) / "item.json"
        if not f.is_file():
            raise NotFound(f"Item not found: {item_id}")
        return read_json(f)

    def update(self, item_id: str, changes: dict[str, Any]) -> dict:
        with self._lock:
            item = self.get(item_id)
            if "title" in changes:
                item["title"] = (changes["title"] or "").strip() or None
            if "favorite" in changes and changes["favorite"] is not None:
                item["favorite"] = bool(changes["favorite"])
            write_json_atomic(self._dir(item_id) / "item.json", item)
            return item

    def delete(self, item_id: str) -> None:
        with self._lock:
            d = self._dir(item_id)
            if not d.exists():
                raise NotFound(f"Item not found: {item_id}")
            shutil.rmtree(d)

    def clear(self) -> int:
        with self._lock:
            n = 0
            if self.root.exists():
                for d in self.root.iterdir():
                    if d.is_dir():
                        shutil.rmtree(d, ignore_errors=True)
                        n += 1
            return n

    def audio_path(self, item_id: str) -> Path:
        p = self._dir(item_id) / "audio.wav"
        if not p.is_file():
            raise NotFound(f"Audio not found: {item_id}")
        return p

    def segment_take_path(self, item_id: str, index: int, take: int | None = None) -> Path:
        item = self.get(item_id)
        seg = self._segment(item, index)
        t = seg["active"] if take is None else take
        if not 0 <= t < len(seg["takes"]):
            raise NotFound("Take not found")
        return self._dir(item_id) / seg["takes"][t]["file"]

    @staticmethod
    def _segment(item: dict, index: int) -> dict:
        for seg in item["segments"]:
            if seg["index"] == index:
                return seg
        raise NotFound(f"Segment not found: {index}")

    def add_take(self, item_id: str, index: int, audio: np.ndarray, seed: int | None, text: str | None = None) -> dict:
        with self._lock:
            item = self.get(item_id)
            seg = self._segment(item, index)
            name = f"segments/{index:03d}-t{len(seg['takes']) + 1}.wav"
            A.write_wav(self._dir(item_id) / name, audio)
            seg["takes"].append({"file": name, "duration": A.duration(audio), "seed": seed, "text": text or seg["text"]})
            seg["active"] = len(seg["takes"]) - 1
            return self._assemble(item)

    def set_active_take(self, item_id: str, index: int, take: int) -> dict:
        with self._lock:
            item = self.get(item_id)
            seg = self._segment(item, index)
            if not 0 <= take < len(seg["takes"]):
                raise NotFound("Take not found")
            seg["active"] = take
            return self._assemble(item)

    def disk_usage(self) -> int:
        total = 0
        if self.root.exists():
            for p in self.root.rglob("*"):
                if p.is_file():
                    total += p.stat().st_size
        return total
