"""Hintergrund-Aufgaben (Auswerten, Vertonen) nacheinander auf einem Thread,
damit sich die Modelle nicht um den Grafikspeicher streiten."""

from __future__ import annotations

import logging
import queue
import threading
import time
import traceback
import uuid
from typing import Callable

log = logging.getLogger(__name__)


class JobManager:
    def __init__(self) -> None:
        self.jobs: dict[str, dict] = {}
        self._q: queue.Queue = queue.Queue()
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()

    def submit(self, kind: str, title: str, fn: Callable[[Callable[[float, str], None]], dict], ref: str | None = None,
               meta: dict | None = None) -> dict:
        jid = uuid.uuid4().hex[:10]
        job = {"id": jid, "kind": kind, "title": title, "ref": ref, "status": "queued", "progress": 0.0,
               "message": "Wartet", "result": None, "error": None, "created": time.time(),
               "started": None, "finished": None, "meta": meta if meta is not None else {}}
        self.jobs[jid] = job
        self._q.put((job, fn))
        return job

    def list(self, limit: int = 30) -> list[dict]:
        return sorted(self.jobs.values(), key=lambda j: -j["created"])[:limit]

    def wait(self, jid: str, timeout: float = 30) -> dict:
        end = time.time() + timeout
        while time.time() < end and self.jobs[jid]["status"] in ("queued", "running"):
            time.sleep(0.02)
        return self.jobs[jid]

    def _run(self) -> None:
        while True:
            job, fn = self._q.get()
            job.update(status="running", started=time.time())

            def progress(p: float, msg: str, job=job) -> None:
                job["progress"], job["message"] = round(float(p), 3), msg

            try:
                job["result"] = fn(progress)
                job.update(status="done", progress=1.0, finished=time.time(), message=(job["result"] or {}).get("message", "Fertig"))
            except Exception as e:  # noqa: BLE001
                log.error("Job %s fehlgeschlagen:\n%s", job["title"], traceback.format_exc())
                job.update(status="error", finished=time.time(), error=str(e) or type(e).__name__, message="Fehler")
