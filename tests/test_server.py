import numpy as np
import soundfile as sf
from fastapi.testclient import TestClient

from voicebook.audio import policy
from voicebook.server import create_app
from voicebook.system import recommended_tts_model
from voicebook.voices.store import Store


def client(tmp_path):
    return TestClient(create_app(Store(tmp_path / "db.json"), autostart=False))


def test_status_and_ui(tmp_path):
    c = client(tmp_path)
    r = c.get("/api/status")
    assert r.status_code == 200 and "gpu" in r.json()
    assert "Voicebook" in c.get("/").text
    assert c.get("/static/app.js").status_code == 200


def test_voice_lifecycle(tmp_path):
    c = client(tmp_path)
    v = c.post("/api/voices/demo").json()
    assert v["status"] == "detected"
    v = c.patch(f"/api/voices/{v['id']}", json={"name": "Max", "status": "confirmed"}).json()
    assert v["name"] == "Max" and v["status"] == "confirmed"
    assert c.patch(f"/api/voices/{v['id']}", json={"status": "x"}).status_code == 400
    assert c.delete(f"/api/voices/{v['id']}").status_code == 200
    assert c.get("/api/voices").json() == []


def test_phrases_and_persistence(tmp_path):
    c = client(tmp_path)
    p = c.post("/api/phrases", json={"text": "Hallo zusammen"}).json()
    c.patch(f"/api/phrases/{p['id']}", json={"hotkey": "Ctrl+F1"})
    again = Store(tmp_path / "db.json").list_phrases()
    assert again[0]["hotkey"] == "Ctrl+F1"
    assert c.post(f"/api/phrases/{p['id']}/render").status_code == 400  # keine Stimme


def test_raw_audio_is_untouched(tmp_path):
    sr = 48000
    audio = (np.random.default_rng(0).standard_normal(sr) * 0.01).astype(np.float32)
    clip = policy.cut_raw(audio, sr, 0.25, 0.5)
    policy.save_raw(tmp_path / "c.wav", clip, sr)
    back, sr2 = sf.read(tmp_path / "c.wav", dtype="float32")
    assert sr2 == sr and np.array_equal(back, audio[12000:24000])


def test_model_choice():
    assert recommended_tts_model(15.9).endswith("1.7B-Base")  # 5070 Ti
    assert recommended_tts_model(8.0).endswith("0.6B-Base")  # 3050
    assert recommended_tts_model(None).endswith("0.6B-Base")
