"""Eigener Prozess für alle KI-Modelle.

Das Hauptprogramm (WebUI, Mitschnitt, Soundboard, Tastenkombis) lädt nie torch
und belegt nie die GPU. Erst wenn du aktiv auswertest oder vertonst, startet
dieser Arbeitsprozess, lädt die Modelle und rechnet. Ist er eine Weile
unbeschäftigt (Einstellung `gpu_idle_unload_s`, Standard 60 s), wird er beendet:
Damit sind Grafikspeicher UND CUDA-Kontext komplett frei, und ein Spiel hat die
GPU wieder für sich. Der Prozess läuft außerdem mit niedriger CPU-Priorität.
"""

from __future__ import annotations

import importlib
import logging
import multiprocessing as mp
import sys
import threading
import time
import traceback

from . import settings

log = logging.getLogger(__name__)

# Erlaubte Aufrufe: Name -> "modul:funktion"
REGISTRY = {
    "ping": "voicebook.gpu_worker:_ping",
    "speech_segments": "voicebook.ml:speech_segments",
    "speaker_embedding": "voicebook.ml:speaker_embedding",
    "transcribe": "voicebook.ml:transcribe",
    "classify_emotion": "voicebook.ml:classify_emotion",
    "separate_voices": "voicebook.ml:separate_voices",
    "release_analysis_models": "voicebook.ml:release_analysis_models",
    "clone": "voicebook.gpu_worker:_clone",
}


def _ping(x=None):
    return x


def _clone(text, voice, emotion, cat, out_path):
    from .tts.engine import engine  # noqa: PLC0415

    return engine.clone(text, voice, emotion, cat, out_path)


def _lower_priority() -> None:
    try:
        import psutil  # noqa: PLC0415

        p = psutil.Process()
        p.nice(psutil.BELOW_NORMAL_PRIORITY_CLASS if sys.platform == "win32" else 10)
    except Exception:  # noqa: BLE001
        pass


def _worker_main(conn, registry: dict[str, str]) -> None:
    from . import paths  # noqa: F401,PLC0415  (Cache-Ordner setzen, bevor torch lädt)

    _lower_priority()
    funcs: dict = {}
    while True:
        try:
            msg = conn.recv()
        except EOFError:
            break
        if msg is None:
            break
        name, args, kwargs = msg
        try:
            if name not in funcs:
                mod, fn = registry[name].split(":")
                funcs[name] = getattr(importlib.import_module(mod), fn)
            conn.send(("ok", funcs[name](*args, **kwargs)))
        except Exception as e:  # noqa: BLE001
            conn.send(("err", f"{type(e).__name__}: {e}", traceback.format_exc()))


class WorkerError(RuntimeError):
    pass


class GpuWorker:
    def __init__(self, registry: dict[str, str] | None = None, idle_s: float | None = None) -> None:
        self.registry = registry or REGISTRY
        self._idle_s = idle_s
        self._proc = None
        self._conn = None
        self._lock = threading.Lock()  # ein Aufruf zur Zeit
        self._busy = 0
        self._last = 0.0
        self.started_at: float | None = None
        self._watch = threading.Thread(target=self._idle_loop, daemon=True, name="gpu-idle")
        self._watch.start()

    @property
    def idle_s(self) -> float:
        return float(self._idle_s if self._idle_s is not None else settings.load()["gpu_idle_unload_s"])

    @property
    def running(self) -> bool:
        return self._proc is not None and self._proc.is_alive()

    def status(self) -> dict:
        left = None
        if self.running and not self._busy:
            left = max(0, round(self.idle_s - (time.time() - self._last)))
        return {"running": self.running, "busy": bool(self._busy), "unload_in_s": left}

    def _start(self) -> None:
        ctx = mp.get_context("spawn")
        parent, child = ctx.Pipe()
        self._proc = ctx.Process(target=_worker_main, args=(child, self.registry), daemon=True, name="voicebook-ki")
        self._proc.start()
        child.close()
        self._conn = parent
        self.started_at = time.time()
        log.info("KI-Prozess gestartet (PID %s)", self._proc.pid)

    def call(self, name: str, *args, **kwargs):
        with self._lock:
            self._busy += 1
            try:
                if not self.running:
                    self._start()
                self._conn.send((name, args, kwargs))
                try:
                    res = self._conn.recv()
                except EOFError as e:
                    self._kill()
                    raise WorkerError("KI-Prozess ist abgestürzt (zu wenig Grafikspeicher?)") from e
            finally:
                self._busy -= 1
                self._last = time.time()
        if res[0] == "ok":
            return res[1]
        log.error("Fehler im KI-Prozess:\n%s", res[2])
        raise WorkerError(res[1])

    def _kill(self) -> None:
        if self._proc is not None:
            self._proc.kill()
            self._proc.join(5)
        self._proc, self._conn = None, None

    def shutdown(self) -> None:
        """KI-Prozess beenden -> Grafikspeicher und CUDA komplett frei."""
        with self._lock:
            if self._proc is None:
                return
            try:
                self._conn.send(None)
                self._proc.join(10)
            except Exception:  # noqa: BLE001
                pass
            if self._proc.is_alive():
                self._proc.kill()
                self._proc.join(5)
            self._proc, self._conn = None, None
            log.info("KI-Prozess beendet, GPU frei")

    def _idle_loop(self) -> None:
        while True:
            time.sleep(1)
            try:
                if self.running and not self._busy and time.time() - self._last > self.idle_s:
                    self.shutdown()
            except Exception:  # noqa: BLE001
                log.exception("Idle-Prüfung")


class RemoteBackend:
    """Backend für die Auswertung: rechenintensive Teile im KI-Prozess,
    leichte numpy-Teile (Resampling) hier."""

    def __init__(self, worker: GpuWorker) -> None:
        self.w = worker
        from . import ml  # noqa: PLC0415  (ohne torch-Import)

        self.resample = ml.resample

    def speech_segments(self, a16):
        return self.w.call("speech_segments", a16)

    def speaker_embedding(self, a16):
        return self.w.call("speaker_embedding", a16)

    def transcribe(self, a16):
        return self.w.call("transcribe", a16)

    def classify_emotion(self, a16):
        return self.w.call("classify_emotion", a16)

    def separate_voices(self, src, dst):
        return self.w.call("separate_voices", str(src), str(dst))

    def release_analysis_models(self):
        return self.w.call("release_analysis_models")


_worker: GpuWorker | None = None


def get_worker() -> GpuWorker:
    global _worker
    if _worker is None:
        _worker = GpuWorker()
    return _worker
