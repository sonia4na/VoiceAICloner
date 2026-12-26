"""Synthetic engine for tests and UI development (no GPU, no model files)."""

from __future__ import annotations

import threading
import time
import zlib
from pathlib import Path
from typing import Iterator

import numpy as np

from .base import EngineInfo, GenParams

SR = 24000


class FakeEngine:
    sample_rate = SR

    def __init__(self, delay: float = 0.0):
        self.delay = delay
        self.kind = "base"
        self.source: str | None = None

    def info(self) -> EngineInfo:
        return EngineInfo(backend="fake", engine="fake", label="Demo engine (no AI model)", streaming=True)

    def load(self, source: str, kind: str = "base") -> None:
        self.source = source
        self.kind = kind

    def warmup(self) -> None:
        pass

    def unload(self) -> None:
        self.source = None

    def _speechlike(self, text: str, seed: int | None, pitch: float) -> np.ndarray:
        rng = np.random.default_rng(seed if seed is not None else zlib.crc32(text.encode()))
        seconds = max(0.6, len(text) / 14.0)
        n = int(seconds * SR)
        t = np.arange(n) / SR
        syllable = 0.18
        env = np.abs(np.sin(np.pi * t / syllable)) ** 1.5
        f0 = pitch * (1 + 0.08 * np.sin(2 * np.pi * 0.7 * t + rng.uniform(0, 6)))
        phase = 2 * np.pi * np.cumsum(f0) / SR
        wave = sum((0.5 / k) * np.sin(k * phase) for k in range(1, 6))
        return (0.25 * env * wave + 0.003 * rng.standard_normal(n)).astype(np.float32)

    def _stream(self, audio: np.ndarray, cancel: threading.Event) -> Iterator[np.ndarray]:
        step = int(SR * 0.5)
        for i in range(0, len(audio), step):
            if cancel.is_set():
                return
            if self.delay:
                time.sleep(self.delay)
            yield audio[i : i + step]

    def stream_clone(self, text: str, ref_wav: Path, ref_text: str, params: GenParams, max_new_tokens: int, cancel: threading.Event) -> Iterator[np.ndarray]:
        pitch = 110 + (zlib.crc32(str(ref_wav).encode()) % 120)
        yield from self._stream(self._speechlike(text, params.seed, pitch), cancel)

    def stream_design(self, text: str, instruct: str, params: GenParams, max_new_tokens: int, cancel: threading.Event) -> Iterator[np.ndarray]:
        pitch = 100 + (zlib.crc32(instruct.encode()) % 160)
        yield from self._stream(self._speechlike(text, params.seed, pitch), cancel)
