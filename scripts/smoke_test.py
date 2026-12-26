"""Real-engine smoke test / benchmark.

Usage:  .venv\\Scripts\\python scripts\\smoke_test.py [--model base-1.7b] [--whisper]
Downloads the model if needed, clones the official Qwen sample voice, and reports speed.
"""

from __future__ import annotations

import argparse
import logging
import sys
import threading
import time
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from voiceaicloner import audio as A  # noqa: E402
from voiceaicloner.engine.base import GenParams  # noqa: E402
from voiceaicloner.state import AppState  # noqa: E402
from voiceaicloner.text import max_new_tokens_for, plan_segments  # noqa: E402

SAMPLE_URL = "https://qianwen-res.oss-cn-beijing.aliyuncs.com/Qwen3-TTS-Repo/clone.wav"
SAMPLE_TEXT = "Okay. Yeah. I resent you. I love you. I respect you. But you know what? You blew it! And thanks to you."
SAY = (
    "Hello! This is a quick test of my new local voice studio. "
    "It should sound natural, keep a steady pace, and finish every sentence cleanly. "
    "If you can hear this clearly, everything is working."
)


def wait_download(state: AppState, key: str, backend: str) -> None:
    if state.downloads.is_installed(key, backend):
        print(f"[ok] {key} already installed")
        return
    state.downloads.start(key, backend)
    last = -1
    while True:
        st = state.downloads.status(key, backend)
        pct = int(st["progress"] * 100)
        if pct != last:
            print(f"  downloading {key}: {pct}% ({st['downloaded_mb']}/{st['total_mb']} MB, {st['speed_mbps']} MB/s)", flush=True)
            last = pct
        if st["installed"]:
            print(f"[ok] {key} installed")
            return
        if st["error"]:
            raise SystemExit(f"download failed: {st['error']}")
        time.sleep(2)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", default="base-1.7b")
    ap.add_argument("--whisper", action="store_true")
    ap.add_argument("--text", default=SAY)
    args = ap.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")

    state = AppState(fake=False)
    print("device:", state.engine.device())
    backend = state.engine.files_backend
    wait_download(state, args.model, backend)

    ref = state.paths.tmp / "qwen_clone_sample.wav"
    if not ref.exists():
        urllib.request.urlretrieve(SAMPLE_URL, ref)
    ref24 = state.paths.tmp / "qwen_clone_sample_24k.wav"
    A.write_wav(ref24, A.prepare_reference(A.read_audio(ref)))
    print("reference analysis:", A.analyze(A.read_audio(ref))["overall"])

    t0 = time.perf_counter()
    engine = state.worker.submit(lambda: state.engine.ensure(args.model, print)).result()
    print(f"[ok] engine {engine.info().engine} ready in {time.perf_counter() - t0:.1f}s")

    def run() -> None:
        plan = plan_segments(args.text)
        out = []
        total_t0 = time.perf_counter()
        for seg in plan.segments:
            t_start = time.perf_counter()
            first = None
            chunks = []
            for chunk in engine.stream_clone(seg.text, ref24, SAMPLE_TEXT, GenParams(language="English", seed=1234 + seg.index), max_new_tokens_for(seg.text), threading.Event()):
                if first is None:
                    first = time.perf_counter() - t_start
                chunks.append(chunk)
            import numpy as np

            audio = np.concatenate(chunks)
            dt = time.perf_counter() - t_start
            print(f"  segment {seg.index}: {len(seg.text)} chars -> {len(audio) / 24000:.2f}s audio in {dt:.2f}s (first audio {first * 1000:.0f} ms, speed x{len(audio) / 24000 / dt:.2f})")
            out.append(A.trim_silence(audio))
        full = A.normalize(A.concat_with_pauses(out, [s.pause_after_ms for s in plan.segments]))
        dest = state.paths.tmp / f"smoke_{args.model}.wav"
        A.write_wav(dest, full)
        total = time.perf_counter() - total_t0
        print(f"[ok] {len(full) / 24000:.1f}s of speech in {total:.1f}s -> {dest}")

    state.worker.submit(run).result()

    if args.whisper:
        wait_download(state, "whisper", "torch")
        audio16 = A.read_audio(ref, 16000)
        t0 = time.perf_counter()
        res = state.worker.submit(lambda: state.transcriber.transcribe(audio16)).result()
        print(f"[ok] whisper in {time.perf_counter() - t0:.1f}s: {res}")
    state.close()


if __name__ == "__main__":
    main()
