"""Schätzt, wie lange das Vertonen eines Satzes dauert.

Gelernt wird aus den letzten Vertonungen (Sekunden pro Zeichen). Der erste Satz nach
einem KI-Start braucht zusätzlich die Ladezeit des Modells; die wird getrennt gemerkt.
Die Werte liegen in data/render_times.json und bleiben über Neustarts erhalten.
"""

from __future__ import annotations

import json
import logging
import statistics
import threading
import time

from . import paths

log = logging.getLogger(__name__)

DEFAULT_RATE = 0.12  # Sekunden pro Zeichen, solange es noch keine Messung gibt
DEFAULT_LOAD = 25.0  # Sekunden für KI-Start + Modell laden
MIN_SECONDS = 1.0
KEEP = 40  # so viele Messungen werden behalten


class RenderTimes:
    def __init__(self, file=None) -> None:
        self._file = file
        self._lock = threading.Lock()
        self.samples: list[dict] = []
        try:
            if self.file.exists():
                self.samples = list(json.loads(self.file.read_text(encoding="utf-8")))[-KEEP:]
        except Exception:  # noqa: BLE001
            log.warning("render_times.json unlesbar, starte ohne Messwerte")

    @property
    def file(self):
        return self._file or paths.DATA_DIR / "render_times.json"

    def _pick(self, cold: bool, model: str | None) -> list[dict]:
        s = [x for x in self.samples if bool(x.get("cold")) == cold]
        same = [x for x in s if x.get("model") == model]
        return same if len(same) >= 2 else s

    def rate(self, model: str | None = None) -> float:
        warm = self._pick(False, model)
        if not warm:
            return DEFAULT_RATE
        return statistics.median(x["seconds"] / max(1, x["chars"]) for x in warm)

    def load_time(self, model: str | None = None) -> float:
        cold = self._pick(True, model)
        if not cold:
            return DEFAULT_LOAD
        r = self.rate(model)
        return max(0.0, statistics.median(x["seconds"] - r * max(1, x["chars"]) for x in cold))

    def estimate(self, chars: int, cold: bool = False, model: str | None = None) -> float:
        est = max(MIN_SECONDS, self.rate(model) * max(1, chars))
        if cold:
            est += self.load_time(model)
        return round(est, 1)

    def record(self, chars: int, seconds: float, cold: bool = False, model: str | None = None) -> None:
        if seconds <= 0:
            return
        with self._lock:
            self.samples.append({"chars": int(chars), "seconds": round(float(seconds), 2), "cold": bool(cold),
                                 "model": model, "at": round(time.time())})
            self.samples = self.samples[-KEEP:]
            try:
                self.file.parent.mkdir(parents=True, exist_ok=True)
                self.file.write_text(json.dumps(self.samples), encoding="utf-8")
            except OSError:
                log.warning("Konnte render_times.json nicht speichern")
