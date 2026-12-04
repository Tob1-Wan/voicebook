"""Discord-Mitschnitt per Prozess-Loopback (nur Discord, kein Spiel-Sound, kein Bot).

Nutzt ProcTap (WASAPI `ActivateAudioInterfaceAsync` mit
PROCESS_LOOPBACK_MODE_INCLUDE_TARGET_PROCESS_TREE, ab Windows 10 2004). Ziel ist
der Haupt-Discord-Prozess, damit alle Unterprozesse (die den Ton ausgeben) mit
erfasst werden. Format: 48 kHz, Stereo, float32, wird 1:1 als WAV gespeichert.
"""

from __future__ import annotations

import sys
import threading
import time
from datetime import datetime
from pathlib import Path

import numpy as np
import soundfile as sf

from .. import paths

SAMPLE_RATE = 48000
CHANNELS = 2
DISCORD_NAMES = {"discord.exe", "discordptb.exe", "discordcanary.exe"}


def _discord_procs() -> list:
    import psutil

    out = []
    for p in psutil.process_iter():
        try:
            if p.name().lower() in DISCORD_NAMES:
                out.append(p)
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            pass
    return out


def find_discord_pids() -> list[int]:
    return [p.pid for p in _discord_procs()]


def find_discord_root_pid() -> int | None:
    """Haupt-Discord-Prozess (dessen Elternprozess kein Discord ist)."""
    import psutil

    info = []
    for p in _discord_procs():
        try:
            info.append((p.pid, p.ppid(), p.create_time()))
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            info.append((p.pid, None, 0.0))
    if not info:
        return None
    pids = {pid for pid, _, _ in info}
    roots = [i for i in info if i[1] not in pids] or info
    return min(roots, key=lambda i: i[2] or 0)[0]


def is_supported() -> bool:
    return sys.platform == "win32"


class CaptureError(RuntimeError):
    pass


def _default_source_factory(pid: int, on_data):
    import proctap  # noqa: PLC0415

    # Die Klasse heißt im Paket ProcessAudioCapture (ältere Doku nennt sie ProcTap)
    cls = getattr(proctap, "ProcessAudioCapture", None) or getattr(proctap, "ProcTap")
    return cls(pid, on_data=on_data)


class Recorder:
    """Schreibt den Discord-Ton fortlaufend in eine WAV-Datei."""

    def __init__(self, source_factory=_default_source_factory) -> None:
        self._factory = source_factory
        self._lock = threading.Lock()
        self._source = None
        self._file: sf.SoundFile | None = None
        self.path: Path | None = None
        self.started: float | None = None
        self.frames = 0
        self.level = 0.0  # Spitzenpegel des letzten Blocks (nur Anzeige)
        self.error: str | None = None

    @property
    def running(self) -> bool:
        return self._source is not None

    def status(self) -> dict:
        return {"running": self.running, "file": self.path.name if self.path else None,
                "seconds": round(self.frames / SAMPLE_RATE, 1), "level": round(self.level, 3),
                "error": self.error}

    def _on_data(self, pcm: bytes, frames: int | None = None) -> None:
        data = np.frombuffer(pcm, dtype=np.float32)
        if data.size == 0:
            return
        data = data.reshape(-1, CHANNELS)
        with self._lock:
            if self._file is None:
                return
            self._file.write(data)
            self.frames += len(data)
            self.level = float(np.max(np.abs(data)))

    def start(self, pid: int | None = None) -> dict:
        if self.running:
            return self.status()
        pid = pid or find_discord_root_pid()
        if pid is None:
            raise CaptureError("Discord läuft nicht. Bitte Discord starten und einem Sprachkanal beitreten.")
        paths.RECORDINGS_DIR.mkdir(parents=True, exist_ok=True)
        self.path = paths.RECORDINGS_DIR / f"discord_{datetime.now():%Y-%m-%d_%H-%M-%S}.wav"
        self._file = sf.SoundFile(str(self.path), "w", SAMPLE_RATE, CHANNELS, subtype="FLOAT")
        self.frames, self.level, self.error = 0, 0.0, None
        self.started = time.time()
        try:
            self._source = self._factory(pid, self._on_data)
            self._source.start()
        except Exception as e:  # noqa: BLE001
            self._source = None
            self._close_file()
            self.error = str(e)
            raise CaptureError(f"Mitschnitt konnte nicht starten: {e}") from e
        return self.status()

    def _close_file(self) -> None:
        with self._lock:
            if self._file is not None:
                self._file.close()
                self._file = None

    def stop(self) -> Path | None:
        src, self._source = self._source, None
        if src is not None:
            try:
                src.close()
            except Exception:  # noqa: BLE001
                pass
        self._close_file()
        path = self.path
        if path is not None and self.frames == 0:
            path.unlink(missing_ok=True)  # leere Aufnahme (niemand hat gesprochen)
            return None
        return path
