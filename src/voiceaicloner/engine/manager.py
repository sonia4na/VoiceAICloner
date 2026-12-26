"""Owns the loaded TTS engine: device detection, backend choice, loading, fallback."""

from __future__ import annotations

import logging
import platform
import sys
import threading
import time
from typing import Callable

from ..downloads import DownloadManager, ModelMissing
from ..jobs import EventLog
from ..models_catalog import get_spec

log = logging.getLogger(__name__)

StatusCallback = Callable[[str], None]


class EngineManager:
    def __init__(self, events: EventLog, downloads: DownloadManager, fake: bool = False):
        self.events = events
        self.downloads = downloads
        self.fake = fake
        self.engine = None
        self.model_key: str | None = None
        self.state = "idle"  # idle | loading | warming | ready | error
        self.message = ""
        self.error: str | None = None
        self.fallback_reason: str | None = None
        self._device: dict | None = None
        self._device_lock = threading.Lock()
        self._force_reference = False
        self._status_cb: StatusCallback | None = None

    # ---------- device ----------
    def device(self) -> dict:
        with self._device_lock:
            if self._device is None:
                self._device = self._detect()
            return self._device

    def _detect(self) -> dict:
        info = {"platform": f"{platform.system()} {platform.machine()}", "python": sys.version.split()[0]}
        if self.fake:
            return {**info, "backend": "fake", "name": "Demo mode", "vram_gb": None, "speed": "fast", "label": "Demo mode (no AI model)"}
        try:
            import torch

            info["torch"] = torch.__version__
            if torch.cuda.is_available():
                props = torch.cuda.get_device_properties(0)
                vram = round(props.total_memory / 1024**3, 1)
                return {
                    **info,
                    "backend": "cuda",
                    "name": props.name,
                    "vram_gb": vram,
                    "cuda": torch.version.cuda,
                    "speed": "fast",
                    "label": f"{props.name} · {vram:g} GB",
                }
        except Exception as exc:  # noqa: BLE001
            log.warning("torch/CUDA detection failed: %s", exc)
        if sys.platform == "darwin" and platform.machine() == "arm64":
            try:
                import qwentts_cpp  # noqa: F401

                return {**info, "backend": "metal", "name": "Apple Silicon", "vram_gb": None, "speed": "fast", "label": "Apple Silicon · Metal"}
            except Exception as exc:  # noqa: BLE001
                log.warning("GGML/Metal backend unavailable: %s", exc)
            try:
                import torch

                if torch.backends.mps.is_available():
                    return {**info, "backend": "mps", "name": "Apple Silicon", "vram_gb": None, "speed": "ok", "label": "Apple Silicon · MPS"}
            except Exception:  # noqa: BLE001
                pass
        return {**info, "backend": "cpu", "name": platform.processor() or "CPU", "vram_gb": None, "speed": "slow", "label": "CPU only (slow)"}

    @property
    def files_backend(self) -> str:
        """Which weight format the current device needs: 'ggml' (GGUF) or 'torch' (HF safetensors)."""
        if self._force_reference:
            return "torch"
        return "ggml" if self.device()["backend"] == "metal" else "torch"

    # ---------- state ----------
    def info(self) -> dict:
        eng = self.engine.info().__dict__ if self.engine is not None else None
        return {
            "state": self.state,
            "message": self.message,
            "model_key": self.model_key,
            "error": self.error,
            "fallback_reason": self.fallback_reason,
            "engine": eng,
        }

    def _set(self, state: str, message: str = "", error: str | None = None) -> None:
        self.state = state
        self.message = message
        self.error = error
        self.events.emit("engine", engine=self.info())
        if message and self._status_cb is not None:
            self._status_cb(message)

    # ---------- loading (worker thread only) ----------
    def ensure(self, model_key: str, status: StatusCallback | None = None):
        if self.engine is not None and self.model_key == model_key and self.state == "ready":
            return self.engine
        spec = get_spec(model_key)
        if not self.downloads.is_installed(model_key, self.files_backend):
            raise ModelMissing(model_key)
        self.unload()
        self._status_cb = status
        try:
            return self._ensure_load(spec)
        finally:
            self._status_cb = None

    def _ensure_load(self, spec):
        self._set("loading", "Loading the voice model… (about 20–60 seconds)")
        t0 = time.perf_counter()
        try:
            self.engine = self._load(spec)
        except Exception as exc:  # noqa: BLE001
            log.exception("Engine load failed")
            self.engine = None
            self.model_key = None
            self._set("error", "", f"Couldn't load the model: {exc}")
            raise
        self.model_key = spec.key
        log.info("Engine ready: %s %s in %.1fs", self.engine.info().engine, spec.key, time.perf_counter() - t0)
        self._set("ready", "Ready")
        return self.engine

    def _new_engine(self, device_backend: str):
        if self.fake:
            from .fake import FakeEngine

            return FakeEngine()
        if self._force_reference:
            from .reference import ReferenceEngine

            return ReferenceEngine("cuda" if device_backend == "cuda" else ("mps" if device_backend in ("metal", "mps") else "cpu"))
        if device_backend == "cuda":
            from .faster import FasterEngine

            return FasterEngine("torch")
        if device_backend == "metal":
            from .faster import FasterEngine

            return FasterEngine("ggml")
        from .reference import ReferenceEngine

        return ReferenceEngine("mps" if device_backend == "mps" else "cpu")

    def _source(self, spec, engine) -> str:
        if self.fake:
            return spec.key
        if getattr(engine, "backend", None) == "ggml":
            return spec.repo_id
        return self.downloads.local_path(spec.key)

    def _load(self, spec):
        backend = self.device()["backend"]
        engine = self._new_engine(backend)
        engine.load(self._source(spec, engine), spec.kind)
        self._set("warming", "Warming up the engine…")
        try:
            engine.warmup()
            return engine
        except Exception as exc:  # noqa: BLE001
            if backend != "cuda" or self.fake:
                raise
            log.exception("CUDA graph warmup failed; falling back to compatibility mode")
            self.fallback_reason = f"Fast mode failed ({exc.__class__.__name__}); using compatibility mode."
            engine.unload()
            self._force_reference = True
            engine = self._new_engine(backend)
            engine.load(self._source(spec, engine), spec.kind)
            return engine

    def unload(self) -> None:
        if self.engine is not None:
            try:
                self.engine.unload()
            finally:
                self.engine = None
                self.model_key = None
                self._set("idle", "")

    def reset_fallback(self) -> None:
        self._force_reference = False
        self.fallback_reason = None
