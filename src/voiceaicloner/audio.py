"""Audio helpers: WAV/MP3 I/O, trimming, normalization, quality analysis."""

from __future__ import annotations

import base64
import io
from pathlib import Path

import numpy as np
import soundfile as sf

from .config import SAMPLE_RATE

EPS = 1e-9


def db(x: float) -> float:
    return float(20.0 * np.log10(max(float(x), EPS)))


def to_mono_float(audio: np.ndarray) -> np.ndarray:
    a = np.asarray(audio)
    if a.ndim > 1:
        a = a.mean(axis=1)
    if np.issubdtype(a.dtype, np.integer):
        a = a.astype(np.float32) / float(np.iinfo(a.dtype).max)
    return np.ascontiguousarray(a, dtype=np.float32)


def resample(audio: np.ndarray, sr_from: int, sr_to: int = SAMPLE_RATE) -> np.ndarray:
    if sr_from == sr_to or audio.size == 0:
        return audio.astype(np.float32, copy=False)
    try:
        import soxr

        return soxr.resample(audio, sr_from, sr_to).astype(np.float32)
    except ImportError:
        n = int(round(len(audio) * sr_to / sr_from))
        x_old = np.linspace(0.0, 1.0, num=len(audio), endpoint=False)
        x_new = np.linspace(0.0, 1.0, num=n, endpoint=False)
        return np.interp(x_new, x_old, audio).astype(np.float32)


def read_audio(source: str | Path | bytes, target_sr: int = SAMPLE_RATE) -> np.ndarray:
    """Read WAV/FLAC/OGG (anything libsndfile supports) into mono float32 at target_sr."""
    data = io.BytesIO(source) if isinstance(source, (bytes, bytearray)) else str(source)
    audio, sr = sf.read(data, dtype="float32", always_2d=False)
    return resample(to_mono_float(audio), int(sr), target_sr)


def write_wav(path: str | Path, audio: np.ndarray, sr: int = SAMPLE_RATE) -> None:
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    sf.write(str(path), np.clip(audio, -1.0, 1.0), sr, subtype="PCM_16")


def wav_bytes(audio: np.ndarray, sr: int = SAMPLE_RATE) -> bytes:
    buf = io.BytesIO()
    sf.write(buf, np.clip(audio, -1.0, 1.0), sr, format="WAV", subtype="PCM_16")
    return buf.getvalue()


def pcm16(audio: np.ndarray) -> bytes:
    return (np.clip(audio, -1.0, 1.0) * 32767.0).astype("<i2").tobytes()


def pcm16_b64(audio: np.ndarray) -> str:
    return base64.b64encode(pcm16(audio)).decode("ascii")


def mp3_bytes(audio: np.ndarray, sr: int = SAMPLE_RATE, bitrate: int = 192) -> bytes:
    import lameenc

    enc = lameenc.Encoder()
    enc.set_bit_rate(bitrate)
    enc.set_in_sample_rate(sr)
    enc.set_channels(1)
    enc.set_quality(2)
    return bytes(enc.encode(pcm16(audio)) + enc.flush())


def frame_rms(audio: np.ndarray, sr: int, frame_ms: float = 20.0) -> np.ndarray:
    n = max(1, int(sr * frame_ms / 1000))
    usable = (len(audio) // n) * n
    if usable == 0:
        return np.array([float(np.sqrt(np.mean(audio**2))) if audio.size else 0.0])
    frames = audio[:usable].reshape(-1, n)
    return np.sqrt(np.mean(frames**2, axis=1) + EPS)


def trim_silence(audio: np.ndarray, sr: int = SAMPLE_RATE, pad_ms: float = 40.0, floor_db: float = -50.0) -> np.ndarray:
    if audio.size == 0:
        return audio
    frame_ms = 10.0
    rms = frame_rms(audio, sr, frame_ms)
    threshold = max(db(rms.max()) - 40.0, floor_db)
    active = np.where(20 * np.log10(rms + EPS) > threshold)[0]
    if active.size == 0:
        return audio[:0]
    n = int(sr * frame_ms / 1000)
    pad = int(sr * pad_ms / 1000)
    start = max(0, active[0] * n - pad)
    end = min(len(audio), (active[-1] + 1) * n + pad)
    return fade(audio[start:end], sr)


def fade(audio: np.ndarray, sr: int = SAMPLE_RATE, ms: float = 8.0) -> np.ndarray:
    n = min(int(sr * ms / 1000), len(audio) // 2)
    if n <= 0:
        return audio
    out = audio.copy()
    ramp = np.linspace(0.0, 1.0, n, dtype=np.float32)
    out[:n] *= ramp
    out[-n:] *= ramp[::-1]
    return out


def active_rms_db(audio: np.ndarray, sr: int = SAMPLE_RATE) -> float:
    rms = frame_rms(audio, sr, 20.0)
    if rms.size == 0:
        return -120.0
    loud = rms[rms >= np.percentile(rms, 50)]
    return db(float(np.sqrt(np.mean(loud**2)))) if loud.size else -120.0


def normalize(audio: np.ndarray, sr: int = SAMPLE_RATE, target_db: float = -18.0, peak_db: float = -1.0, max_gain_db: float = 18.0) -> np.ndarray:
    if audio.size == 0:
        return audio
    peak = float(np.max(np.abs(audio)))
    if peak < 1e-5:
        return audio
    gain_db = min(target_db - active_rms_db(audio, sr), max_gain_db)
    gain_db = min(gain_db, peak_db - db(peak))
    return (audio * (10 ** (gain_db / 20.0))).astype(np.float32)


def silence(ms: float, sr: int = SAMPLE_RATE) -> np.ndarray:
    return np.zeros(int(sr * max(0.0, ms) / 1000), dtype=np.float32)


def concat_with_pauses(parts: list[np.ndarray], pauses_ms: list[int], sr: int = SAMPLE_RATE, lead_ms: int = 0) -> np.ndarray:
    pieces = [silence(lead_ms, sr)] if lead_ms else []
    for part, pause in zip(parts, pauses_ms):
        pieces.append(part.astype(np.float32, copy=False))
        if pause:
            pieces.append(silence(pause, sr))
    return np.concatenate(pieces) if pieces else np.zeros(0, dtype=np.float32)


def duration(audio: np.ndarray, sr: int = SAMPLE_RATE) -> float:
    return round(len(audio) / float(sr), 3)


def peaks(audio: np.ndarray, n: int = 400) -> list[float]:
    if audio.size == 0:
        return []
    n = min(n, audio.size)
    usable = (audio.size // n) * n
    blocks = np.abs(audio[:usable]).reshape(n, -1).max(axis=1)
    top = float(blocks.max()) or 1.0
    return [round(float(v) / top, 3) for v in blocks]


def analyze(audio: np.ndarray, sr: int = SAMPLE_RATE) -> dict:
    """Quality report for a voice reference clip."""
    dur = len(audio) / float(sr)
    trimmed = trim_silence(audio, sr)
    speech_dur = len(trimmed) / float(sr)
    peak = float(np.max(np.abs(audio))) if audio.size else 0.0
    clip_pct = float(np.mean(np.abs(audio) >= 0.995) * 100) if audio.size else 0.0
    rms = frame_rms(audio, sr, 20.0)
    noise_db = db(float(np.percentile(rms, 10))) if rms.size else -120.0
    speech_db = active_rms_db(audio, sr)
    snr = speech_db - noise_db

    checks = []

    def check(key: str, label: str, status: str, message: str) -> None:
        checks.append({"key": key, "label": label, "status": status, "message": message})

    if speech_dur < 3:
        check("duration", "Length", "bad", "Too short — record at least 8 seconds of speech.")
    elif speech_dur < 6:
        check("duration", "Length", "warn", "A bit short — 8 to 20 seconds gives the best match.")
    elif speech_dur > 30:
        check("duration", "Length", "warn", "Long clip — trim it to about 20 seconds for the best results.")
    else:
        check("duration", "Length", "ok", f"{speech_dur:.0f} seconds of speech — great.")

    if speech_db < -38:
        check("volume", "Volume", "bad", "Very quiet — move closer to the microphone or raise its level.")
    elif speech_db < -30:
        check("volume", "Volume", "warn", "A little quiet — it will be boosted, but closer is better.")
    else:
        check("volume", "Volume", "ok", "Good level.")

    if clip_pct > 0.1 or peak >= 0.999 and clip_pct > 0.02:
        check("clipping", "Distortion", "bad" if clip_pct > 0.5 else "warn", "Too loud in places (clipping) — move back a little or lower the mic level.")
    else:
        check("clipping", "Distortion", "ok", "No distortion.")

    if snr < 15 or noise_db > -40:
        check("noise", "Background", "warn" if snr >= 10 else "bad", "Noticeable background noise — a quieter room will sound better.")
    else:
        check("noise", "Background", "ok", "Quiet background.")

    statuses = [c["status"] for c in checks]
    overall = "bad" if "bad" in statuses else ("warn" if "warn" in statuses else "ok")
    return {
        "duration": round(dur, 2),
        "speech_duration": round(speech_dur, 2),
        "peak_db": round(db(peak), 1),
        "speech_db": round(speech_db, 1),
        "noise_db": round(noise_db, 1),
        "snr_db": round(snr, 1),
        "clipping_pct": round(clip_pct, 3),
        "overall": overall,
        "checks": checks,
    }


def prepare_reference(audio: np.ndarray, sr: int = SAMPLE_RATE) -> np.ndarray:
    """Trim edge silence and normalize a voice reference clip (never cuts speech: it must match the transcript)."""
    out = trim_silence(audio, sr, pad_ms=60.0)
    if out.size == 0:
        out = audio
    return normalize(out, sr, target_db=-20.0, peak_db=-1.5)
