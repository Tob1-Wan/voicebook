import sys
import time

import numpy as np

from voicebook.gpu_worker import GpuWorker, WorkerError

REG = {"ping": "voicebook.gpu_worker:_ping", "sum": "numpy:sum", "boom": "math:sqrt"}


def test_worker_starts_on_demand_and_frees_when_idle():
    w = GpuWorker(REG, idle_s=1.0)
    assert not w.running  # nichts läuft, bevor eine Aufgabe kommt
    assert w.call("ping", 42) == 42
    assert w.running
    assert w.call("sum", np.arange(10)) == 45
    try:
        w.call("boom", -1)
        raise AssertionError("Fehler erwartet")
    except WorkerError as e:
        assert "ValueError" in str(e)
    assert w.running  # Fehler beendet den Prozess nicht
    deadline = time.time() + 10
    while w.running and time.time() < deadline:
        time.sleep(0.2)
    assert not w.running  # nach Leerlauf beendet -> GPU frei


def test_main_process_never_imports_torch(tmp_path):
    from fastapi.testclient import TestClient

    from voicebook.server import create_app
    from voicebook.voices.store import Store

    with TestClient(create_app(Store(tmp_path / "db.json"), autostart=False)) as c:
        st = c.get("/api/status").json()
        assert st["ki"]["running"] is False
        c.post("/api/ki/unload")
    assert "torch" not in sys.modules
