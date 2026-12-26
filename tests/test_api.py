import json
import threading
import time

import numpy as np
import pytest
from fastapi.testclient import TestClient

from voiceaicloner import audio as A
from voiceaicloner.app import create_app
from voiceaicloner.state import AppState


@pytest.fixture
def client(tmp_path):
    state = AppState(tmp_path / "data", fake=True)
    app = create_app(state, preload=False)
    with TestClient(app, base_url="http://127.0.0.1:7865") as c:
        c.app_state = state
        yield c


def sample_wav(seconds: float = 8.0) -> bytes:
    t = np.arange(int(seconds * 24000)) / 24000
    clip = 0.2 * np.sin(2 * np.pi * 180 * t) * (0.6 + 0.4 * np.abs(np.sin(3 * t)))
    return A.wav_bytes(clip.astype(np.float32))


def install(client, key: str) -> None:
    client.post(f"/api/models/{key}/download").raise_for_status()
    for _ in range(100):
        models = {m["key"]: m for m in client.get("/api/models").json()["models"]}
        if models[key]["installed"]:
            return
        time.sleep(0.05)
    raise AssertionError(f"{key} never installed")


def create_voice(client, name: str = "Me", consent: bool = True):
    return client.post(
        "/api/voices",
        data={"name": name, "ref_text": "This is what I said in the sample.", "language": "English", "consent": str(consent).lower()},
        files={"audio": ("sample.wav", sample_wav(), "audio/wav")},
    )


def job_events(client, job_id: str) -> list[dict]:
    events = []
    with client.stream("GET", f"/api/jobs/{job_id}/events") as r:
        for line in r.iter_lines():
            if line.startswith("data: "):
                events.append(json.loads(line[6:]))
    return events


def test_rejects_foreign_host_header(client):
    assert client.get("/api/health").status_code == 200
    assert client.get("/api/health", headers={"host": "evil.example"}).status_code == 403


def test_voice_requires_consent_and_becomes_default(client):
    assert create_voice(client, consent=False).status_code == 400
    voice = create_voice(client).json()
    assert voice["styles"][0]["ref_text"] == "This is what I said in the sample."
    assert client.get("/api/system").json()["settings"]["default_voice_id"] == voice["id"]
    audio = client.get(f"/api/voices/{voice['id']}/styles/{voice['default_style_id']}/audio")
    assert audio.status_code == 200 and audio.headers["content-type"] == "audio/wav"


def test_generate_reports_missing_model(client):
    voice = create_voice(client).json()
    r = client.post("/api/generate", json={"voice_id": voice["id"], "text": "Hello."})
    assert r.status_code == 409
    assert r.json()["code"] == "model_missing"


def test_generate_streams_saves_history_and_redoes_a_segment(client):
    install(client, "base-1.7b")
    voice = create_voice(client, name="Sonia").json()
    text = "Hello there. [pause 1s] Second sentence here.\n\nNew paragraph."
    job = client.post("/api/generate", json={"voice_id": voice["id"], "text": text, "seed": 42}).json()
    events = job_events(client, job["id"])
    types = [e["type"] for e in events]
    assert types[-1] == "done", events[-1]
    plan = next(e for e in events if e["type"] == "plan")
    assert [s["pause_after_ms"] for s in plan["segments"]] == [1000, 650, 0]
    assert types.count("segment_done") == 3 and "audio" in types

    item = events[-1]["item"]
    assert item["seed"] == 42 and item["voice_name"] == "Sonia"
    seg_total = sum(s["takes"][0]["duration"] for s in item["segments"])
    assert abs(item["duration"] - (seg_total + 1.65)) < 0.01

    wav = client.get(f"/api/history/{item['id']}/audio.wav")
    assert wav.status_code == 200 and wav.content[:4] == b"RIFF"
    mp3 = client.get(f"/api/history/{item['id']}/audio.mp3")
    assert mp3.headers["content-type"] == "audio/mpeg"
    assert "Sonia - Hello there" in mp3.headers["content-disposition"]

    redo = client.post(f"/api/history/{item['id']}/segments/1/regenerate", json={"text": "A better second sentence."}).json()
    assert job_events(client, redo["id"])[-1]["type"] == "done"
    seg = client.get(f"/api/history/{item['id']}").json()["segments"][1]
    assert len(seg["takes"]) == 2 and seg["active"] == 1
    assert seg["takes"][1]["text"] == "A better second sentence."
    back = client.put(f"/api/history/{item['id']}/segments/1/active", json={"take": 0}).json()
    assert back["segments"][1]["active"] == 0

    client.patch(f"/api/history/{item['id']}", json={"title": "Greeting", "favorite": True})
    listing = client.get("/api/history", params={"q": "greeting"}).json()
    assert listing["total"] == 1 and listing["items"][0]["favorite"] is True


def test_cancel_queued_job(client):
    install(client, "base-1.7b")
    voice = create_voice(client).json()
    gate = threading.Event()
    client.app_state.worker.submit(gate.wait, priority=0)
    job = client.post("/api/generate", json={"voice_id": voice["id"], "text": "This will be cancelled."}).json()
    assert client.post(f"/api/jobs/{job['id']}/cancel").status_code == 200
    gate.set()
    events = job_events(client, job["id"])
    assert events[0]["type"] == "queued" and events[0]["position"] >= 1
    assert events[-1]["type"] == "cancelled"
    assert client.get("/api/history").json()["total"] == 0


def test_design_preview_can_be_saved_as_voice(client):
    install(client, "design-1.7b")
    job = client.post("/api/design", json={"instruct": "A warm, deep narrator voice", "text": "Welcome to the story."}).json()
    done = job_events(client, job["id"])[-1]
    assert done["type"] == "done"
    preview = done["preview"]
    assert client.get(f"/api/design/{preview['id']}/audio").status_code == 200
    voice = client.post("/api/voices/from-design", json={"preview_id": preview["id"], "name": "Narrator"}).json()
    assert voice["source"] == "design" and voice["design_prompt"] == "A warm, deep narrator voice"
    assert voice["styles"][0]["ref_text"] == "Welcome to the story."


def test_settings_validation_and_persistence(client):
    assert client.put("/api/settings", json={"language": "Klingon"}).status_code == 400
    assert client.put("/api/settings", json={"model_key": "whisper"}).status_code == 400
    s = client.put("/api/settings", json={"language": "French", "temperature": 9}).json()
    assert s["language"] == "French" and s["temperature"] == 1.5
    assert json.loads((client.app_state.paths.settings).read_text())["language"] == "French"


def test_deleting_default_voice_picks_another(client):
    first = create_voice(client, name="One").json()
    second = create_voice(client, name="Two").json()
    client.delete(f"/api/voices/{first['id']}").raise_for_status()
    assert client.get("/api/system").json()["settings"]["default_voice_id"] == second["id"]
    assert client.get(f"/api/voices/{first['id']}").status_code == 404


def test_transcribe_in_demo_mode(client):
    r = client.post("/api/transcribe", files={"audio": ("s.wav", sample_wav(4), "audio/wav")}, data={"language": "Auto"})
    assert r.status_code == 200 and r.json()["text"]


def test_spa_fallback_serves_html(client):
    r = client.get("/studio")
    assert r.status_code == 200 and "text/html" in r.headers["content-type"]
    assert client.get("/api/nope").status_code == 404

def test_event_stream_ends_when_app_quits(tmp_path):
    import asyncio

    from voiceaicloner.jobs import sse_events

    state = AppState(tmp_path / "data", fake=True)

    async def connected():
        return False

    async def consume():
        chunks = []
        async for chunk in sse_events(state.events, connected, stop_on_terminal=False, should_stop=state.stopping):
            chunks.append(chunk)
            state.shutdown_requested = True
        return chunks

    try:
        assert asyncio.run(asyncio.wait_for(consume(), timeout=2)) == [b"retry: 2000\n\n"]
    finally:
        state.close()
