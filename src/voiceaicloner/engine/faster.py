"""faster-qwen3-tts adapter: CUDA graphs on NVIDIA, GGML/Metal on Apple Silicon."""

from __future__ import annotations

import gc
import logging
import threading
from pathlib import Path
from typing import Iterator

import numpy as np

from .base import EngineInfo, GenParams, import_sox_quietly, language_arg, seed_everything

log = logging.getLogger(__name__)


class FasterEngine:
    sample_rate = 24000

    def __init__(self, backend: str = "torch", chunk_size: int = 8):
        if backend not in ("torch", "ggml"):
            raise ValueError(backend)
        self.backend = backend
        self.chunk_size = chunk_size
        self.model = None
        self.kind = "base"

    def info(self) -> EngineInfo:
        if self.backend == "torch":
            return EngineInfo(backend="cuda", engine="faster-torch", label="NVIDIA GPU · fast streaming", streaming=True)
        return EngineInfo(backend="metal", engine="faster-ggml", label="Apple Metal · GGML", streaming=True)

    def load(self, source: str, kind: str = "base") -> None:
        import_sox_quietly()
        from faster_qwen3_tts import FasterQwen3TTS

        self.kind = kind
        if self.backend == "torch":
            import torch

            self.model = FasterQwen3TTS.from_pretrained(
                source,
                device="cuda",
                dtype=torch.bfloat16,
                attn_implementation="sdpa",
                max_seq_len=2048,
                backend="torch",
            )
        else:
            self.model = FasterQwen3TTS.from_pretrained(source, backend="ggml", quant="BF16", local_files_only=True)

    def warmup(self) -> None:
        self.model.warmup(prefill_len=100)

    def unload(self) -> None:
        self.model = None
        gc.collect()
        if self.backend == "torch":
            import torch

            torch.cuda.empty_cache()

    def _iterate(self, gen, cancel: threading.Event) -> Iterator[np.ndarray]:
        try:
            for chunk, _sr, _timing in gen:
                yield np.asarray(chunk, dtype=np.float32).reshape(-1)
                if cancel.is_set():
                    break
        finally:
            gen.close()

    def stream_clone(self, text: str, ref_wav: Path, ref_text: str, params: GenParams, max_new_tokens: int, cancel: threading.Event) -> Iterator[np.ndarray]:
        seed_everything(params.seed)
        xvec = params.clone_mode == "xvec"
        kwargs = dict(
            text=text,
            language=language_arg(params.language),
            ref_audio=str(ref_wav),
            ref_text="" if xvec else ref_text,
            max_new_tokens=max_new_tokens,
            temperature=params.temperature,
            top_k=params.top_k,
            top_p=params.top_p,
            repetition_penalty=params.repetition_penalty,
            chunk_size=self.chunk_size,
            xvec_only=xvec,
        )
        if params.instruct and self.backend == "torch":
            kwargs["instruct"] = params.instruct
        gen = self.model.generate_voice_clone_streaming(**kwargs)
        yield from self._iterate(gen, cancel)

    def stream_design(self, text: str, instruct: str, params: GenParams, max_new_tokens: int, cancel: threading.Event) -> Iterator[np.ndarray]:
        seed_everything(params.seed)
        gen = self.model.generate_voice_design_streaming(
            text=text,
            instruct=instruct,
            language=language_arg(params.language),
            max_new_tokens=max_new_tokens,
            temperature=params.temperature,
            top_k=params.top_k,
            top_p=params.top_p,
            repetition_penalty=params.repetition_penalty,
            chunk_size=self.chunk_size,
        )
        yield from self._iterate(gen, cancel)
