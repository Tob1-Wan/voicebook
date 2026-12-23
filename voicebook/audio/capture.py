"""Mitschnitt per Prozess-Loopback: nur Discord (Modus Discord) oder nur das Spiel
(Modus Ingame), kein Bot, nichts im Spiel verändert.

Nutzt ProcTap (WASAPI `ActivateAudioInterfaceAsync` mit
PROCESS_LOOPBACK_MODE_INCLUDE_TARGET_PROCESS_TREE, ab Windows 10 2004). Ziel ist
der Hauptprozess (Discord bzw. Spiel), damit alle Unterprozesse (die den Ton
ausgeben) mit erfasst werden. Unter Linux übernimmt das `linux/pulse.py` (PipeWire/PulseAudio). Im Ingame-Modus landen Spielgeräusche UND
Voicechat in der Aufnahme, die Trennung passiert erst beim Auswerten. Format: 48 kHz, Stereo, float32, wird 1:1 als WAV gespeichert.
"""

from __future__ import annotations

import re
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
LINUX = sys.platform.startswith("linux")
DISCORD_NAMES = {"discord.exe", "discordptb.exe", "discordcanary.exe"}
if LINUX:  # offizielle Clients (deb, Flatpak, Snap) und verbreitete Alternativen
    DISCORD_NAMES = {"discord", "discordptb", "discordcanary", "vesktop", "vesktop.bin", "webcord", "legcord",
                     "armcord", "equibop"}


def _procs(names: set[str]) -> list:
    import psutil

    names = {n.lower() for n in names}
    out = []
    for p in psutil.process_iter():
        try:
            name = p.name().lower()
            if name in names or (LINUX and _linux_match(p, name, names)):
                out.append(p)
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            pass
    return out


def _linux_match(p, name: str, names: set[str]) -> bool:
    if len(name) == 15 and any(n[:15] == name for n in names):  # Linux kürzt Prozessnamen auf 15 Zeichen
        return True
    if name.startswith("electron") and names == DISCORD_NAMES:  # z. B. Vesktop unter Arch: "electron .../vesktop/app.asar"
        return any(n in part.lower().split("/") for part in p.cmdline()[1:3] for n in names)
    return False


def _linux_streams(names: set[str]) -> list[dict]:
    """Wiedergabe-Ströme mit diesem Programmnamen (falls der Prozess selbst nicht zu finden ist)."""
    from ..linux import pulse  # noqa: PLC0415

    try:
        return pulse.match_streams(pulse.playback_streams(), set(), names)
    except pulse.PulseError:
        return []


def _discord_procs() -> list:
    return _procs(DISCORD_NAMES)


def find_discord_pids() -> list[int]:
    return [p.pid for p in _discord_procs()]


def find_pids(exe: str) -> list[int]:
    pids = [p.pid for p in _procs({exe})]
    if not pids and LINUX:
        from ..linux import pulse  # noqa: PLC0415

        pids = [pulse.stream_pid(s["props"]) or 0 for s in _linux_streams({exe})]
    return pids


def find_discord_root_pid() -> int | None:
    """Haupt-Discord-Prozess (dessen Elternprozess kein Discord ist)."""
    return _root_pid(_discord_procs())


def find_root_pid(exe: str) -> int | None:
    """Hauptprozess eines Programms (z. B. Spiel), dessen Elternprozess nicht dasselbe Programm ist."""
    return _root_pid(_procs({exe}))


# Prozesse, die nie das Spiel sind (Windows-Dienste, Voicebook selbst usw.)
_NOT_GAMES = {"audiodg.exe", "svchost.exe", "explorer.exe", "system", "idle", "python.exe", "pythonw.exe",
              "shellexperiencehost.exe", "searchhost.exe", "startmenuexperiencehost.exe", "msedgewebview2.exe",
              "runtimebroker.exe", "textinputhost.exe"}


def list_audio_apps() -> list[dict]:
    """Programme, die gerade eine Audio-Sitzung haben (Spiel, Browser, Discord ...), für die Auswahl
    im Ingame-Modus. Leer, wenn die Abfrage nicht geht, dann tippt man den Programmnamen ein."""
    if LINUX:
        return _list_audio_apps_linux()
    try:
        from pycaw.pycaw import AudioUtilities  # noqa: PLC0415
    except Exception:  # noqa: BLE001
        return []
    out: dict[str, dict] = {}
    try:
        sessions = AudioUtilities.GetAllSessions()
    except Exception:  # noqa: BLE001
        return []
    for s in sessions:
        try:
            proc = s.Process
            if proc is None:
                continue
            name = proc.name()
        except Exception:  # noqa: BLE001
            continue
        if name.lower() in _NOT_GAMES:
            continue
        out.setdefault(name.lower(), {"exe": name, "pid": proc.pid, "discord": name.lower() in DISCORD_NAMES})
    return sorted(out.values(), key=lambda a: (a["discord"], a["exe"].lower()))


def _list_audio_apps_linux() -> list[dict]:
    from ..linux import pulse  # noqa: PLC0415

    out: dict[str, dict] = {}
    try:
        streams = pulse.playback_streams()
    except pulse.PulseError:
        return []
    for s in streams:
        name = pulse.stream_label(s["props"])
        if name and name.lower() not in pulse.OWN_BINARIES:
            out.setdefault(name.lower(), {"exe": name, "pid": pulse.stream_pid(s["props"]),
                                          "discord": name.lower() in DISCORD_NAMES})
    return sorted(out.values(), key=lambda a: (a["discord"], a["exe"].lower()))


def _root_pid(procs: list) -> int | None:
    import psutil

    info = []
    for p in procs:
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
    return problem() is None


def problem() -> str | None:
    """Warum der Mitschnitt auf diesem PC nicht geht (None = geht)."""
    if sys.platform == "win32":
        return None
    if LINUX:
        from ..linux import pulse  # noqa: PLC0415

        return pulse.problem()
    return "Mitschnitt geht nur unter Windows und Linux"


class CaptureError(RuntimeError):
    pass


def _default_source_factory(pid: int, on_data, names: set[str] | None = None):
    if LINUX:
        from ..linux import pulse  # noqa: PLC0415

        return pulse.AppCapture(pid, on_data, names)
    import proctap  # noqa: PLC0415

    # Die Klasse heißt im Paket ProcessAudioCapture (ältere Doku nennt sie ProcTap)
    cls = getattr(proctap, "ProcessAudioCapture", None) or getattr(proctap, "ProcTap")
    return cls(pid, on_data=on_data)


def recording_prefix(mode: str, game: str | None = None) -> str:
    if mode != "ingame":
        return "discord"
    stem = re.sub(r"[^A-Za-z0-9]+", "-", Path(game or "spiel").stem).strip("-")[:24] or "spiel"
    return f"ingame_{stem}"


def is_ingame_recording(name: str) -> bool:
    return name.startswith("ingame_")


class Recorder:
    """Schreibt den Ton von Discord bzw. dem Spiel fortlaufend in eine WAV-Datei."""

    def __init__(self, source_factory=None) -> None:
        self._factory = source_factory or (lambda pid, cb: _default_source_factory(pid, cb, self._names))
        self._names: set[str] = set()  # Programmnamen des Ziels (Linux: Ströme aus Flatpak/Wine finden)
        self._lock = threading.Lock()
        self._source = None
        self._file: sf.SoundFile | None = None
        self.path: Path | None = None
        self.started: float | None = None
        self.frames = 0
        self.level = 0.0  # Spitzenpegel des letzten Blocks (nur Anzeige)
        self.error: str | None = None
        self.mode = "discord"
        self.target: str | None = None  # exe, die mitgeschnitten wird

    @property
    def running(self) -> bool:
        return self._source is not None

    def status(self) -> dict:
        return {"running": self.running, "file": self.path.name if self.path else None,
                "seconds": round(self.frames / SAMPLE_RATE, 1), "level": round(self.level, 3),
                "error": self.error, "mode": self.mode, "target": self.target}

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

    def start(self, pid: int | None = None, mode: str = "discord", game: str | None = None) -> dict:
        if self.running:
            return self.status()
        if mode == "ingame":
            if not game:
                raise CaptureError("Bitte zuerst das Spiel auswählen (Prozess, der den Voicechat abspielt).")
            self._names = {game}
            pid = pid or find_root_pid(game)
            if pid is None and LINUX and _linux_streams(self._names):
                pid = 0  # nur der Ton-Strom ist sichtbar, der reicht
            if pid is None:
                raise CaptureError(f"{game} läuft nicht. Bitte das Spiel starten und dem Voicechat beitreten.")
        else:
            self._names = DISCORD_NAMES
            pid = pid or find_discord_root_pid()
            if pid is None:
                raise CaptureError("Discord läuft nicht. Bitte Discord starten und einem Sprachkanal beitreten.")
        self.mode, self.target = ("ingame", game) if mode == "ingame" else ("discord", "Discord")
        paths.RECORDINGS_DIR.mkdir(parents=True, exist_ok=True)
        self.path = paths.RECORDINGS_DIR / f"{recording_prefix(mode, game)}_{datetime.now():%Y-%m-%d_%H-%M-%S}.wav"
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
