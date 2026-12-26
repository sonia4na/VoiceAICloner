import numpy as np

from voiceaicloner import audio as A

SR = 24000


def tone(seconds: float, amp: float = 0.3, freq: float = 220.0) -> np.ndarray:
    t = np.arange(int(seconds * SR)) / SR
    return (amp * np.sin(2 * np.pi * freq * t)).astype(np.float32)


def test_trim_silence_removes_edges_but_keeps_sound():
    clip = np.concatenate([A.silence(1000), tone(2.0), A.silence(1500)])
    trimmed = A.trim_silence(clip)
    assert 2.0 <= A.duration(trimmed) <= 2.2


def test_trim_silence_of_pure_silence_is_empty():
    assert A.trim_silence(A.silence(500)).size == 0


def test_normalize_respects_peak_ceiling_and_max_gain():
    loud = A.normalize(tone(1.0, amp=0.9))
    assert np.max(np.abs(loud)) <= 10 ** (-1 / 20) + 1e-4
    quiet = A.normalize(tone(1.0, amp=0.001))
    assert np.max(np.abs(quiet)) <= 0.001 * 10 ** (18 / 20) + 1e-4


def test_concat_with_pauses_inserts_silence():
    out = A.concat_with_pauses([tone(1.0), tone(1.0)], [500, 0], lead_ms=250)
    assert A.duration(out) == 2.75


def test_wav_roundtrip_and_resample():
    data = A.wav_bytes(tone(1.0), SR)
    back16 = A.read_audio(data, 16000)
    assert abs(A.duration(back16, 16000) - 1.0) < 0.01


def test_mp3_export_produces_mpeg_frames():
    mp3 = A.mp3_bytes(tone(1.0))
    assert len(mp3) > 1000
    assert mp3[:3] == b"ID3" or mp3[0] == 0xFF


def test_analyze_flags_short_and_quiet_clips():
    report = A.analyze(tone(1.0, amp=0.005))
    status = {c["key"]: c["status"] for c in report["checks"]}
    assert status["duration"] == "bad"
    assert status["volume"] == "bad"
    assert report["overall"] == "bad"


def test_analyze_accepts_good_clip():
    rng = np.random.default_rng(0)
    bursts = [np.concatenate([tone(0.35, amp=0.2, freq=150 + 20 * i), A.silence(150)]) for i in range(24)]
    clip = np.concatenate(bursts)
    clip = (clip + 0.0003 * rng.standard_normal(clip.size)).astype(np.float32)
    report = A.analyze(clip)
    assert report["overall"] == "ok", report["checks"]


def test_prepare_reference_trims_and_normalizes():
    clip = np.concatenate([A.silence(800), tone(3.0, amp=0.05), A.silence(800)])
    ref = A.prepare_reference(clip)
    assert A.duration(ref) < 3.3
    assert np.max(np.abs(ref)) > 0.05
