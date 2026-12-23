"""Aufnahme -> Auswertung -> Vertonen -> Abspielen, mit Fake-Modellen (ohne GPU)."""

import numpy as np
import soundfile as sf
from fastapi.testclient import TestClient

from voicebook import paths
from voicebook.analysis import diarize
from voicebook.analysis.pipeline import analyze_recording
from voicebook.audio.capture import Recorder
from voicebook.jobs import JobManager
from voicebook.playback.mixer import ClipPlayer, MicBuffer, mix
from voicebook.server import create_app
from voicebook.voices.store import Store

SR = 48000
rng = np.random.default_rng(1)
SPK = {0: rng.standard_normal(64), 1: rng.standard_normal(64)}
# Sprecher A: 0-6 s, Pause, Sprecher B: 7-13 s, Sprecher A: 14-18 s
TIMELINE = [(0.0, 6.0, 0), (7.0, 13.0, 1), (14.0, 18.0, 0)]


def make_recording(path):
    t = np.arange(int(19 * SR)) / SR
    audio = np.zeros((len(t), 2), dtype=np.float32)
    for a, b, spk in TIMELINE:
        m = (t >= a) & (t < b)
        audio[m, :] = (0.1 * np.sin(2 * np.pi * (150 + 100 * spk) * t[m]))[:, None]
    sf.write(str(path), audio, SR, subtype="FLOAT")
    return audio


class FakeBackend:
    """Liefert Sprecher-Merkmale passend zur Zeitachse (über die Tonhöhe)."""

    resample = staticmethod(__import__("voicebook.ml", fromlist=["resample"]).resample)

    @staticmethod
    def speech_segments(a16):
        return [(a, b) for a, b, _ in TIMELINE]

    @staticmethod
    def speaker_embedding(seg16):
        spec = np.abs(np.fft.rfft(seg16))
        f = np.argmax(spec) * 16000 / len(seg16)
        spk = 0 if f < 200 else 1
        return SPK[spk] + 0.05 * rng.standard_normal(64)

    @staticmethod
    def transcribe(a16):
        return "Hallo das ist ein Test"

    @staticmethod
    def classify_emotion(a16):
        return "happy", 0.9


def test_diarize_helpers():
    w = diarize.make_windows([(0, 5), (6, 6.5), (7, 8.5)])
    assert all(x.end - x.start <= 2.0 + 1e-9 for x in w)
    assert not any(x.seg == 1 for x in w)  # 0,5 s zu kurz
    labels = np.array([0] * (len(w) - 1) + [1])
    turns = diarize.build_turns(w, labels)
    assert turns[0].label == 0 and turns[-1].label == 1
    assert diarize.split_turn(0, 31) == [(0, 31 / 3), (31 / 3, 62 / 3), (62 / 3, 31)]
    assert diarize.split_turn(0, 1.0) == []


def test_cluster_counts_speakers_automatically():
    e = np.stack([SPK[i % 3 if i % 3 < 2 else 0] + 0.05 * rng.standard_normal(64) for i in range(30)])
    e[::3] = SPK[1] * -1 + 0.05 * rng.standard_normal((10, 64))  # dritter Sprecher
    labels = diarize.cluster(e, 0.45)
    assert len(set(labels)) == 3


def test_analyze_recording_finds_two_voices_and_keeps_raw_audio(tmp_path):
    store = Store()
    rec = paths.RECORDINGS_DIR / "discord_test.wav"
    raw = make_recording(rec)
    res = analyze_recording(rec, store, backend=FakeBackend)
    voices = store.list_voices()
    assert res["voices"] == 2 and len(voices) == 2
    a = max(voices, key=lambda v: len(v["clips"]))
    clip = a["clips"][0]
    assert clip["text"] and clip["emotion_auto"] == "happy" and clip["recording"] == rec.name
    data, sr = sf.read(str(paths.VOICES_DIR / clip["file"]), dtype="float32", always_2d=True)
    s = int(round(clip["start"] * SR))
    assert sr == SR and data.shape[1] == 2  # Originalrate, Stereo, unbearbeitet
    np.testing.assert_allclose(data, raw[s:s + len(data)], atol=1e-6)

    # Zweite Aufnahme derselben Leute -> keine neuen Stimmen, sondern zugeordnet
    rec2 = paths.RECORDINGS_DIR / "discord_test2.wav"
    make_recording(rec2)
    res2 = analyze_recording(rec2, store, backend=FakeBackend)
    assert res2["new_voices"] == 0 and len(store.list_voices()) == 2

    # Erneutes Auswerten ersetzt die alten Clips dieser Aufnahme
    before = sum(len(v["clips"]) for v in store.list_voices())
    analyze_recording(rec2, store, backend=FakeBackend)
    assert sum(len(v["clips"]) for v in store.list_voices()) == before


def test_recorder_writes_raw_float_wav():
    class FakeSource:
        def __init__(self, pid, cb):
            self.cb = cb

        def start(self):
            self.cb(np.full((480, 2), 0.25, dtype=np.float32).tobytes(), 480)

        def close(self):
            pass

    r = Recorder(source_factory=FakeSource)
    r.start(pid=1234)
    assert r.status()["running"] and r.level == 0.25
    path = r.stop()
    data, sr = sf.read(str(path), dtype="float32")
    assert sr == 48000 and data.shape == (480, 2) and np.all(data == 0.25)


def test_mixer():
    p = ClipPlayer(2)
    p.play("a", np.ones(100, dtype=np.float32) * 0.5)
    assert p.playing("a")
    out = p.render(60)
    assert out.shape == (60, 2) and np.all(out == 0.5)
    out = p.render(60)
    assert np.all(out[:40] == 0.5) and np.all(out[40:] == 0)
    assert not p.playing()
    m = MicBuffer(max_frames=100)
    m.push(np.ones((80, 1), dtype=np.float32))
    m.push(np.ones((80, 1), dtype=np.float32) * 2)  # Überlauf -> ältester Block fliegt raus
    got = m.pull(100, 2)
    assert np.all(got[:80] == 2) and np.all(got[80:] == 0)
    assert np.all(mix(np.full((4, 2), 0.8), np.full((4, 2), 0.8)) == 1.0)


class FakeRouter:
    def __init__(self):
        self.running = False
        self.played = []
        self._cache = {}

    def start(self):
        self.running = True
        return self.status()

    def stop(self):
        self.running = False

    def status(self):
        return {"running": self.running, "error": None}

    def toggle(self, key, path):
        assert path.exists()
        self.played.append(key)
        return True

    def stop_all(self):
        self.played.append("STOP")


class FakeHotkeys:
    def __init__(self, cb):
        self.cb = cb
        self.combos = []
        self.registered = {}

    def supported(self):
        return True

    def set_combos(self, combos):
        self.combos = combos

    def stop(self):
        pass


def test_full_flow_api(tmp_path):
    rec = paths.RECORDINGS_DIR / "discord_flow.wav"
    make_recording(rec)
    router = FakeRouter()
    hk = {}

    def renderer(phrase, voice, cat, out, progress):
        sf.write(str(out), np.zeros(2400, dtype=np.float32), 24000)
        return {"seconds": 0.1, "message": "ok"}

    def hotkeys(cb):
        hk["obj"] = FakeHotkeys(cb)
        return hk["obj"]

    jm = JobManager()
    app = create_app(Store(), jobs=jm, analyzer=lambda p, s, pr, **kw: analyze_recording(p, s, pr, backend=FakeBackend, **kw),
                     renderer=renderer, router_factory=lambda: router, hotkey_factory=hotkeys)
    with TestClient(app) as c:
        assert [r["name"] for r in c.get("/api/recordings").json()] == [rec.name]
        job = c.post(f"/api/recordings/{rec.name}/analyze").json()
        assert jm.wait(job["id"])["status"] == "done", jm.jobs[job["id"]]
        voices = c.get("/api/voices").json()
        assert len(voices) == 2 and "embedding" not in voices[0]

        # Zusammenführen
        merged = c.post(f"/api/voices/{voices[0]['id']}/merge", json={"source": voices[1]["id"]}).json()
        assert len(merged["clips"]) == len(voices[0]["clips"]) + len(voices[1]["clips"])
        vid = merged["id"]
        c.patch(f"/api/voices/{vid}", json={"status": "confirmed", "name": "Max"})

        p = c.post("/api/phrases", json={"text": "Na toll", "voice_id": vid, "emotion": "annoyed"}).json()
        assert c.post(f"/api/phrases/{p['id']}/play").status_code == 409  # noch nicht vertont
        job = c.post(f"/api/phrases/{p['id']}/render").json()
        assert jm.wait(job["id"])["status"] == "done"
        assert c.get(f"/api/phrases/{p['id']}/audio").status_code == 200

        c.patch(f"/api/phrases/{p['id']}", json={"hotkey": "Ctrl+Shift+Digit1"})
        assert "Ctrl+Shift+1" in hk["obj"].combos
        hk["obj"].cb("Ctrl+Shift+1")  # Tastenkombi gedrückt
        assert router.played == [p["id"]] and router.running

        c.put("/api/settings", json={"stop_hotkey": "Ctrl+Shift+Digit0"})
        assert "Ctrl+Shift+0" in hk["obj"].combos
        hk["obj"].cb("Ctrl+Shift+0")
        assert router.played[-1] == "STOP"
        assert c.patch(f"/api/phrases/{p['id']}", json={"hotkey": "Ctrl+Shift+0"}).status_code == 409

        assert c.patch(f"/api/phrases/{p['id']}", json={"text": "Na super"}).json()["stale"] is True
        assert c.delete(f"/api/recordings/{rec.name}").status_code == 200
        assert c.get("/api/recordings/..%5Cx.wav/audio").status_code in (400, 404)


def test_short_pauses_of_same_speaker_are_joined():
    w = diarize.make_windows([(0, 1.5), (2.0, 3.5), (5.0, 6.5)])
    turns = diarize.build_turns(w, np.zeros(len(w), dtype=int))
    assert [(t.start, t.end) for t in turns] == [(0, 3.5), (5.0, 6.5)]


def test_find_discord_root_pid(monkeypatch):
    import sys

    import psutil

    from voicebook.audio import capture

    class P:
        def __init__(self, pid, name, ppid, t):
            self.pid, self._n, self._pp, self._t = pid, name, ppid, t

        def name(self):
            return self._n

        def ppid(self):
            return self._pp

        def create_time(self):
            return self._t

    exe = "Discord.exe" if sys.platform == "win32" else "Discord"
    procs = [P(10, exe, 1, 5.0), P(11, exe, 10, 6.0), P(12, exe, 10, 7.0), P(20, "game.exe", 1, 1.0)]
    monkeypatch.setattr(psutil, "process_iter", lambda *a, **k: iter(procs))
    assert capture.find_discord_pids() == [10, 11, 12]
    assert capture.find_discord_root_pid() == 10


def test_reanalyze_same_recording_twice_in_a_row():
    """Regression: Auto-Auswertung + manuelles 'Auswerten' derselben Aufnahme (KeyError)."""
    store = Store()
    rec = paths.RECORDINGS_DIR / "discord_twice.wav"
    make_recording(rec)
    analyze_recording(rec, store, backend=FakeBackend)
    res = analyze_recording(rec, store, backend=FakeBackend)
    assert res["voices"] == 2 and len(store.list_voices()) == 2
    assert all(v["clips"] for v in store.list_voices())


def test_fixed_speaker_count():
    store = Store()
    rec = paths.RECORDINGS_DIR / "discord_n.wav"
    make_recording(rec)
    assert analyze_recording(rec, store, backend=FakeBackend, n_speakers=1)["voices"] == 1


def test_auto_cluster_picks_one_for_single_speaker_and_many_for_many():
    one = SPK[0] + 0.3 * rng.standard_normal((30, 64))
    assert len(set(diarize.cluster(one, 0, method="auto"))) == 1
    three = np.concatenate([SPK[0] + 0.3 * rng.standard_normal((15, 64)), SPK[1] + 0.3 * rng.standard_normal((15, 64)),
                            -SPK[0] + 0.3 * rng.standard_normal((15, 64))])
    assert len(set(diarize.cluster(three, 0, method="auto"))) == 3


def test_merge_old_qwen_voice_with_new_wespeaker_voice():
    store = Store()
    old = store.add_voice("Max", embedding=[0.1] * 2048, embedding_n=5)
    store.update_voice(old["id"], status="confirmed")
    new = store.add_voice(embedding=[0.2] * 256, embedding_n=3)
    store.update_voice(new["id"], embedding_model="wespeaker-resnet34")
    t = store.merge_voices(old["id"], new["id"])
    assert t["name"] == "Max" and t["embedding_model"] == "wespeaker-resnet34" and len(t["embedding"]) == 256
