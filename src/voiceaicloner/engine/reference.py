"""Stock qwen_tts implementation: slower and non-streaming, but runs anywhere (CUDA, MPS, CPU)."""

from __future__ import annotations

import gc
import threading
from pathlib import Path
from typing import Iterator

import numpy as np
import soundfile as sf

from .base import EngineInfo, GenParams, import_sox_quietly, language_arg, seed_everything

LABELS = {
    "cuda": "NVIDIA GPU · compatibility mode",
    "mps": "Apple GPU (MPS) · compatibility mode",
    "cpu": "CPU · slow",
}


class ReferenceEngine:
    sample_rate = 24000

    def __init__(self, device: str = "cpu"):
        self.device = device
        self.model = None
        self.kind = "base"
        self._prompts: dict[tuple, object] = {}

    def info(self) -> EngineInfo:
        return EngineInfo(backend=self.device, engine="reference", label=LABELS.get(self.device, self.device), streaming=False)

    def load(self, source: str, kind: str = "base") -> None:
        import_sox_quietly()
        import torch
        from qwen_tts import Qwen3TTSModel

        self.kind = kind
        dtype = torch.float32 if self.device == "cpu" else torch.bfloat16
        self.model = Qwen3TTSModel.from_pretrained(source, device_map=self.device, dtype=dtype, attn_implementation="sdpa")
        self._prompts.clear()

    def warmup(self) -> None:
        pass

    def unload(self) -> None:
        self.model = None
        self._prompts.clear()
        gc.collect()
        try:
            import torch

            if self.device == "cuda":
                torch.cuda.empty_cache()
            elif self.device == "mps":
                torch.mps.empty_cache()
        except Exception:  # noqa: BLE001
            pass

    def _prompt(self, ref_wav: Path, ref_text: str, xvec: bool):
        key = (str(ref_wav), ref_text, xvec)
        if key not in self._prompts:
            audio, sr = sf.read(str(ref_wav), dtype="float32", always_2d=False)
            if audio.ndim > 1:
                audio = audio.mean(axis=1)
            if not xvec:
                audio = np.concatenate([audio, np.zeros(int(0.5 * sr), dtype=np.float32)])
            self._prompts[key] = self.model.create_voice_clone_prompt(
                ref_audio=(audio, sr), ref_text=None if xvec else ref_text, x_vector_only_mode=xvec
            )
        return self._prompts[key]

    def _sampling(self, params: GenParams, max_new_tokens: int) -> dict:
        return dict(
            max_new_tokens=max_new_tokens,
            temperature=params.temperature,
            top_k=params.top_k,
            top_p=params.top_p,
            repetition_penalty=params.repetition_penalty,
            do_sample=True,
        )

    def stream_clone(self, text: str, ref_wav: Path, ref_text: str, params: GenParams, max_new_tokens: int, cancel: threading.Event) -> Iterator[np.ndarray]:
        seed_everything(params.seed)
        prompt = self._prompt(ref_wav, ref_text, params.clone_mode == "xvec")
        kwargs = self._sampling(params, max_new_tokens)
        if params.instruct:
            kwargs["instruct"] = params.instruct
        wavs, _sr = self.model.generate_voice_clone(
            text=text, language=language_arg(params.language), voice_clone_prompt=prompt, **kwargs
        )
        if not cancel.is_set():
            yield np.asarray(wavs[0], dtype=np.float32).reshape(-1)

    def stream_design(self, text: str, instruct: str, params: GenParams, max_new_tokens: int, cancel: threading.Event) -> Iterator[np.ndarray]:
        seed_everything(params.seed)
        wavs, _sr = self.model.generate_voice_design(
            text=text, instruct=instruct, language=language_arg(params.language), **self._sampling(params, max_new_tokens)
        )
        if not cancel.is_set():
            yield np.asarray(wavs[0], dtype=np.float32).reshape(-1)
