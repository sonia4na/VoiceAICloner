"""Speech-to-text for voice samples (Whisper large-v3-turbo), loaded on demand."""

from __future__ import annotations

import gc
import logging
import threading
import time

import numpy as np

from .downloads import DownloadManager, ModelMissing

log = logging.getLogger(__name__)

WHISPER_TO_LANGUAGE = {
    "en": "English",
    "zh": "Chinese",
    "ja": "Japanese",
    "ko": "Korean",
    "de": "German",
    "fr": "French",
    "ru": "Russian",
    "pt": "Portuguese",
    "es": "Spanish",
    "it": "Italian",
}
LANGUAGE_TO_WHISPER = {v: k for k, v in WHISPER_TO_LANGUAGE.items()}
IDLE_UNLOAD_SECONDS = 180


class Transcriber:
    def __init__(self, downloads: DownloadManager, fake: bool = False):
        self.downloads = downloads
        self.fake = fake
        self.model = None
        self.processor = None
        self.device = "cpu"
        self.dtype = None
        self.last_used = 0.0
        self._timer: threading.Timer | None = None
        self.submit_unload = None  # set by AppState: schedules unload_if_idle on the GPU worker

    def available(self) -> bool:
        return self.downloads.is_installed("whisper", "torch")

    def _load(self, prefer_gpu: bool = True) -> None:
        import torch
        from transformers import WhisperForConditionalGeneration, WhisperProcessor

        path = self.downloads.local_path("whisper")
        if prefer_gpu and torch.cuda.is_available():
            self.device, self.dtype = "cuda", torch.float16
        elif prefer_gpu and torch.backends.mps.is_available():
            self.device, self.dtype = "mps", torch.float16
        else:
            self.device, self.dtype = "cpu", torch.float32
        self.processor = WhisperProcessor.from_pretrained(path)
        self.model = WhisperForConditionalGeneration.from_pretrained(path, dtype=self.dtype).to(self.device)
        self.model.eval()

    def transcribe(self, audio16k: np.ndarray, language: str | None = None) -> dict:
        """Run on the GPU worker thread."""
        if self.fake:
            return {"text": "This is a demo transcript of my voice sample.", "language": "English"}
        if not self.available():
            raise ModelMissing("whisper")
        if self.model is None:
            self._load()
        try:
            result = self._run(audio16k, language)
        except RuntimeError as exc:
            if "out of memory" not in str(exc).lower() or self.device == "cpu":
                raise
            log.warning("Whisper OOM on %s; retrying on CPU", self.device)
            self.unload()
            self._load(prefer_gpu=False)
            result = self._run(audio16k, language)
        self.last_used = time.time()
        self._schedule_unload()
        return result

    def _run(self, audio16k: np.ndarray, language: str | None) -> dict:
        import torch

        long_form = len(audio16k) > 30 * 16000
        feats = self.processor(
            audio16k,
            sampling_rate=16000,
            return_tensors="pt",
            truncation=not long_form,
            padding="longest" if long_form else "max_length",
            return_attention_mask=True,
        )
        input_features = feats.input_features.to(self.device, self.dtype)
        kwargs = {"task": "transcribe"}
        if long_form:
            kwargs["attention_mask"] = feats.attention_mask.to(self.device)
        detected = None
        code = LANGUAGE_TO_WHISPER.get(language or "")
        with torch.inference_mode():
            if code is None:
                try:
                    lang_ids = self.model.detect_language(input_features[..., :3000])
                    token = self.processor.tokenizer.decode(lang_ids[0]).strip("<|>")
                    detected = token
                    code = token
                except Exception as exc:  # noqa: BLE001
                    log.debug("language detection failed: %s", exc)
            if code:
                kwargs["language"] = code
            ids = self.model.generate(input_features, **kwargs)
        text = self.processor.batch_decode(ids, skip_special_tokens=True)[0].strip()
        lang_name = language if language and language != "Auto" else WHISPER_TO_LANGUAGE.get(detected or "", "Auto")
        return {"text": text, "language": lang_name, "detected": detected}

    def _schedule_unload(self) -> None:
        if self._timer:
            self._timer.cancel()
        if self.submit_unload is None:
            return
        self._timer = threading.Timer(IDLE_UNLOAD_SECONDS + 1, self.submit_unload)
        self._timer.daemon = True
        self._timer.start()

    def unload_if_idle(self) -> None:
        if self.model is not None and time.time() - self.last_used >= IDLE_UNLOAD_SECONDS:
            self.unload()

    def unload(self) -> None:
        self.model = None
        self.processor = None
        gc.collect()
        try:
            import torch

            if torch.cuda.is_available():
                torch.cuda.empty_cache()
        except Exception:  # noqa: BLE001
            pass
