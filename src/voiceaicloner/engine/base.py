"""Engine protocol shared by all TTS backends."""

from __future__ import annotations

import threading
from dataclasses import dataclass, field
from pathlib import Path
from typing import Iterator, Protocol

import numpy as np


@dataclass
class GenParams:
    language: str = "Auto"
    temperature: float = 0.9
    top_k: int = 50
    top_p: float = 1.0
    repetition_penalty: float = 1.05
    seed: int | None = None
    clone_mode: str = "icl"  # "icl" (most similar) | "xvec" (speaker embedding only)
    instruct: str | None = None


@dataclass
class EngineInfo:
    backend: str  # "cuda" | "metal" | "cpu" | "mps" | "fake"
    engine: str  # "faster-torch" | "faster-ggml" | "reference" | "fake"
    label: str
    streaming: bool
    extra: dict = field(default_factory=dict)


class Engine(Protocol):
    sample_rate: int
    kind: str  # model kind loaded: "base" | "design"

    def info(self) -> EngineInfo: ...

    def load(self, source: str, kind: str = "base") -> None: ...

    def warmup(self) -> None: ...

    def unload(self) -> None: ...

    def stream_clone(
        self,
        text: str,
        ref_wav: Path,
        ref_text: str,
        params: GenParams,
        max_new_tokens: int,
        cancel: threading.Event,
    ) -> Iterator[np.ndarray]: ...

    def stream_design(
        self,
        text: str,
        instruct: str,
        params: GenParams,
        max_new_tokens: int,
        cancel: threading.Event,
    ) -> Iterator[np.ndarray]: ...


def seed_everything(seed: int | None) -> None:
    if seed is None:
        return
    import random

    random.seed(seed)
    np.random.seed(seed % (2**32))
    try:
        import torch

        torch.manual_seed(seed)
    except ImportError:
        pass


def language_arg(language: str | None) -> str:
    return (language or "Auto").strip() or "Auto"


def import_sox_quietly() -> None:
    """qwen_tts imports the `sox` package, which runs `sox -h` in a shell at import time. SoX isn't
    needed, but without it the shell prints "'sox' is not recognized..." straight to the console."""
    import os
    import sys

    if "sox" in sys.modules:
        return
    try:
        saved = os.dup(2)
    except OSError:
        saved = None
    devnull = os.open(os.devnull, os.O_WRONLY)
    try:
        os.dup2(devnull, 2)
        import sox  # noqa: F401
    except Exception:  # noqa: BLE001
        pass
    finally:
        if saved is not None:
            os.dup2(saved, 2)
            os.close(saved)
        os.close(devnull)
