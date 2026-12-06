import threading
import time

from fastapi.testclient import TestClient

from voicebook.eta import DEFAULT_LOAD, DEFAULT_RATE, RenderTimes
from voicebook.jobs import JobManager
from voicebook.server import create_app
from voicebook.voices.store import Store


def test_estimate_learns_from_history(tmp_path):
    f = tmp_path / "t.json"
    rt = RenderTimes(f)
    assert rt.estimate(100) == round(100 * DEFAULT_RATE, 1)
    assert rt.estimate(100, cold=True) == round(100 * DEFAULT_RATE + DEFAULT_LOAD, 1)
    rt.record(50, 5.0)   # 0.1 s/Zeichen
    rt.record(100, 10.0)
    rt.record(20, 12.0, cold=True)  # 2 s Text + 10 s Laden
    assert rt.estimate(30) == 3.0
    assert rt.estimate(30, cold=True) == 13.0
    assert RenderTimes(f).estimate(30) == 3.0  # bleibt gespeichert


def test_jobs_report_queue_estimates(tmp_path):
    gate = threading.Event()

    def renderer(phrase, voice, cat, out, progress):
        gate.wait(5)
        out.write_bytes(b"")
        return {"seconds": 1.0, "message": "ok"}

    jm = JobManager()
    rt = RenderTimes(tmp_path / "t.json")
    c = TestClient(create_app(Store(tmp_path / "db.json"), jobs=jm, renderer=renderer, autostart=False, render_times=rt))
    v = c.post("/api/voices/demo").json()
    c.patch(f"/api/voices/{v['id']}", json={"status": "confirmed"})
    a = c.post("/api/phrases", json={"text": "x" * 100, "voice_id": v["id"]}).json()
    b = c.post("/api/phrases", json={"text": "y" * 50, "voice_id": v["id"]}).json()
    ja = c.post(f"/api/phrases/{a['id']}/render").json()
    jb = c.post(f"/api/phrases/{b['id']}/render").json()
    time.sleep(0.2)
    jobs = {j["id"]: j for j in c.get("/api/jobs").json()}
    ra, rb = jobs[ja["id"]], jobs[jb["id"]]
    assert ra["status"] == "running" and rb["status"] == "queued"
    assert ra["estimate_s"] == round(100 * DEFAULT_RATE + DEFAULT_LOAD, 1)  # KI noch aus -> mit Ladezeit
    assert rb["estimate_s"] == round(50 * DEFAULT_RATE, 1)
    assert rb["wait_s"] > 0 and ra["wait_s"] == 0
    gate.set()
    assert jm.wait(jb["id"])["status"] == "done"
    assert len(rt.samples) == 2 and rt.samples[0]["chars"] == 100
