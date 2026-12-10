"""Ingame-Modus: Spiel-Mitschnitt, Spielgeräusche entfernen, Klang angleichen, Ausgabe-Kabel."""

import numpy as np
import pytest
import soundfile as sf
from fastapi.testclient import TestClient
from scipy import signal

from voicebook import paths, settings
from voicebook.analysis.pipeline import analyze_recording
from voicebook.audio import capture, degrade
from voicebook.audio.capture import CaptureError, Recorder
from voicebook.jobs import JobManager
from voicebook.playback.router import output_name
from voicebook.server import create_app, fx_mode, voice_source
from voicebook.voices.store import Store

from test_pipeline import SR, FakeBackend, make_recording


class FakeSource:
    def __init__(self, pid, cb):
        self.pid, self.cb = pid, cb

    def start(self):
        self.cb(np.full((480, 2), 0.1, dtype=np.float32).tobytes(), 480)

    def close(self):
        pass


def test_recording_names():
    assert capture.recording_prefix("discord") == "discord"
    assert capture.recording_prefix("ingame", "cs2.exe") == "ingame_cs2"
    assert capture.recording_prefix("ingame", "Hunt Showdown 1896.exe") == "ingame_Hunt-Showdown-1896"
    assert capture.is_ingame_recording("ingame_cs2_2026-12-10_18-00-00.wav")
    assert not capture.is_ingame_recording("discord_2026-12-10_18-00-00.wav")


def test_recorder_ingame_mode():
    r = Recorder(source_factory=FakeSource)
    with pytest.raises(CaptureError, match="Spiel auswählen"):
        r.start(mode="ingame", game=None)
    r.start(pid=4321, mode="ingame", game="cs2.exe")
    assert r.status()["mode"] == "ingame" and r.status()["target"] == "cs2.exe"
    path = r.stop()
    assert path.name.startswith("ingame_cs2_")


class SeparatingBackend(FakeBackend):
    """Wie FakeBackend, die "Trennung" schreibt die saubere Aufnahme (ohne Spielgeräusche)."""

    calls = 0
    clean = None

    @classmethod
    def separate_voices(cls, src, dst):
        cls.calls += 1
        dst.parent.mkdir(parents=True, exist_ok=True)
        sf.write(str(dst), cls.clean, SR, subtype="FLOAT")
        return str(dst)


def _ingame_recording(tmp_path):
    clean = make_recording(tmp_path / "clean.wav")
    noise = (np.random.default_rng(3).standard_normal(clean.shape) * 0.05).astype(np.float32)
    path = paths.RECORDINGS_DIR / "ingame_cs2_2026-12-10_18-00-00.wav"
    sf.write(str(path), clean + noise, SR, subtype="FLOAT")
    SeparatingBackend.clean, SeparatingBackend.calls = clean, 0
    return path, clean


def test_ingame_analysis_cuts_clips_from_voice_track(tmp_path):
    path, clean = _ingame_recording(tmp_path)
    store = Store()
    res = analyze_recording(path, store, backend=SeparatingBackend)
    assert res["voices"] == 2 and SeparatingBackend.calls == 1
    assert paths.separated_path(path.name).exists()
    clip = store.list_voices()[0]["clips"][0]
    audio, sr = sf.read(str(paths.VOICES_DIR / clip["file"]), dtype="float32", always_2d=True)
    a = int(round(clip["start"] * sr))
    assert np.array_equal(audio, clean[a:a + len(audio)])  # aus der Stimmen-Spur, ohne Spielgeräusche
    assert clip["recording"] == path.name
    # Erneut auswerten: Trennung wird wiederverwendet
    analyze_recording(path, store, backend=SeparatingBackend)
    assert SeparatingBackend.calls == 1
    assert {voice_source(v) for v in store.list_voices()} == {"ingame"}


def test_ingame_without_separation(tmp_path):
    path, _ = _ingame_recording(tmp_path)
    settings.save({"separate_game_audio": False})
    analyze_recording(path, Store(), backend=SeparatingBackend)
    assert SeparatingBackend.calls == 0 and not paths.separated_path(path.name).exists()


def _band_db(x, sr, lo, hi):
    f, p = signal.welch(x, sr, nperseg=2048)
    m = (f >= lo) & (f < hi)
    return 10 * np.log10(p[m].mean())


def _speechlike(sr, secs):
    t = np.arange(int(sr * secs)) / sr
    env = (np.sin(2 * np.pi * 1.5 * t) > 0).astype(np.float32)
    x = sum(np.sin(2 * np.pi * f * t) / (k + 1) for k, f in enumerate(range(150, 9000, 150)))
    return (0.2 * x / np.max(np.abs(x)) * env).astype(np.float32)


def test_match_reference_copies_headset_quality():
    gen = _speechlike(24000, 5)
    ref = _speechlike(48000, 6)
    ref = signal.sosfilt(signal.butter(8, 3500, fs=48000, output="sos"), ref) * 0.4
    ref = (ref + 0.003 * np.random.default_rng(0).standard_normal(len(ref))).astype(np.float32)
    out = degrade.apply(gen, 24000, ref, 48000, "match")
    assert out.shape == gen.shape and out.dtype == np.float32
    # Höhen wie in der Vorlage abgeschnitten, Lautstärke und Grundrauschen übernommen
    assert _band_db(out, 24000, 5000, 10000) < _band_db(gen, 24000, 5000, 10000) - 8
    assert abs(np.sqrt(np.mean(out ** 2)) / np.sqrt(np.mean(ref ** 2)) - 1) < 0.35
    assert np.percentile(np.abs(out), 5) > np.percentile(np.abs(gen), 5)
    head = degrade.apply(gen, 24000, ref, 48000, "headset")
    assert head.shape == gen.shape and np.max(np.abs(head)) <= 1.0
    assert _band_db(head, 24000, 5000, 10000) < _band_db(gen, 24000, 5000, 10000) - 20
    assert np.array_equal(degrade.apply(gen, 24000, ref, 48000, "off"), gen)


def test_fx_mode_and_output_device():
    ingame = {"clips": [{"recording": "ingame_cs2_x.wav"}]}
    discord = {"clips": [{"recording": "discord_x.wav"}]}
    assert fx_mode(ingame) == "match" and fx_mode(discord) == "off"
    settings.save({"voice_fx": "headset"})
    assert fx_mode(discord) == "headset"
    assert output_name({"mode": "discord", "output_device": "CABLE Input", "ingame_output_device": "CABLE-A Input"}) == "CABLE Input"
    assert output_name({"mode": "ingame", "output_device": "CABLE Input", "ingame_output_device": "CABLE-A Input"}) == "CABLE-A Input"
    assert output_name({"mode": "ingame", "output_device": None, "ingame_output_device": None}) is None


def test_ingame_api_flow(tmp_path):
    path, _ = _ingame_recording(tmp_path)

    def renderer(phrase, voice, cat, out, progress):
        sf.write(str(out), _speechlike(24000, 2), 24000, subtype="FLOAT")
        return {"seconds": 2.0, "message": "ok", "reference": voice["clips"][0]["file"]}

    jm = JobManager()
    app = create_app(Store(), jobs=jm, renderer=renderer, autostart=False,
                     analyzer=lambda p, s, pr, **kw: analyze_recording(p, s, pr, backend=SeparatingBackend, **kw))
    with TestClient(app) as c:
        assert c.put("/api/settings", json={"mode": "spiel"}).status_code == 400
        s = c.put("/api/settings", json={"mode": "ingame", "game_process": r"C:\Games\CS2\cs2.exe"}).json()
        assert s["mode"] == "ingame" and s["game_process"] == "cs2.exe"
        st = c.get("/api/capture").json()
        assert st["mode"] == "ingame" and st["game"] == "cs2.exe"
        assert c.get("/api/status").json()["mode"] == "ingame"
        assert isinstance(c.get("/api/capture/apps").json(), list)

        recs = c.get("/api/recordings").json()
        assert recs[0]["ingame"] and not recs[0]["separated"]
        job = c.post(f"/api/recordings/{path.name}/analyze").json()
        assert jm.wait(job["id"])["status"] == "done", jm.jobs[job["id"]]
        assert c.get("/api/recordings").json()[0]["separated"]
        assert c.get(f"/api/recordings/{path.name}/voices_audio").status_code == 200

        v = c.get("/api/voices").json()[0]
        assert v["source"] == "ingame"
        p = c.post("/api/phrases", json={"text": "Rush B", "voice_id": v["id"]}).json()
        job = c.post(f"/api/phrases/{p['id']}/render").json()
        assert jm.wait(job["id"])["status"] == "done", jm.jobs[job["id"]]
        p = next(x for x in c.get("/api/phrases").json() if x["id"] == p["id"])
        assert p["rendered"]["fx"] == "match"
        out, _ = sf.read(str(paths.SOUNDS_DIR / p["file"]), dtype="float32")
        assert not np.allclose(out, _speechlike(24000, 2))  # angeglichen

        assert c.delete(f"/api/recordings/{path.name}").status_code == 200
        assert not paths.separated_path(path.name).exists()
