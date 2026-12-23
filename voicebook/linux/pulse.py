"""Audio unter Linux über die PulseAudio-Schnittstelle (PipeWire oder PulseAudio).

Benutzt nur die Programme `pactl`, `parec` und `pacat` (Paket pulseaudio-utils bzw.
libpulse), die auf fast jedem Desktop schon da sind. Damit geht alles, was unter
Windows ProcTap und VB-CABLE erledigen, ohne Treiber und ohne Adminrechte:

* Programm-Mitschnitt: `parec --monitor-stream` nimmt genau einen Wiedergabe-Strom auf
* virtuelles Kabel: Null-Senke "Voicebook-Kabel" + Aufnahmegerät "Voicebook-Mikrofon"
"""

from __future__ import annotations

import fcntl
import logging
import os
import shutil
import subprocess
import threading
import time
from typing import Callable

import numpy as np

from ..playback.mixer import MicBuffer

log = logging.getLogger(__name__)
RATE = 48000
CABLE_SINK = "voicebook_cable"
CABLE_MIC = "voicebook_mic"
CABLE_LABEL = "Voicebook-Kabel"
MIC_LABEL = "Voicebook-Mikrofon"
TOOLS = ("pactl", "parec", "pacat")
F_SETPIPE_SZ = 1031


class PulseError(RuntimeError):
    pass


def problem() -> str | None:
    """Warum Audio unter Linux nicht geht (None = alles da)."""
    missing = [t for t in TOOLS if shutil.which(t) is None]
    if missing:
        return f"{', '.join(missing)} fehlt. Bitte Installieren.sh ausführen (Paket pulseaudio-utils bzw. libpulse)."
    return None


def _env() -> dict[str, str]:
    # Feste englische Ausgabe zum Auswerten, aber UTF-8 für Gerätenamen wie "Kopfhörer"
    return {**os.environ, "LC_ALL": "C.UTF-8"}


def pactl(*args: str) -> str:
    if (p := problem()):
        raise PulseError(p)
    try:
        r = subprocess.run(["pactl", *args], capture_output=True, text=True, encoding="utf-8", errors="replace",
                           timeout=5, env=_env())
    except subprocess.TimeoutExpired as e:
        raise PulseError("Der Audiodienst (PipeWire/PulseAudio) antwortet nicht") from e
    if r.returncode != 0:
        raise PulseError(f"PipeWire/PulseAudio: {r.stderr.strip() or 'pactl fehlgeschlagen'}")
    return r.stdout


def parse_list(text: str) -> list[dict]:
    """Liest die Textausgabe von `pactl list sinks|sources|sink-inputs`.

    Bewusst nicht `-f json`: pactl 16 ersetzt dort Texte mit Umlauten durch "(null)".
    """
    out: list[dict] = []
    in_props = False
    for line in text.splitlines():
        if line and not line[0].isspace():
            head, _, num = line.rpartition("#")
            if head and num.strip().isdigit():
                out.append({"index": int(num), "props": {}})
            in_props = False
            continue
        if not out:
            continue
        if line.startswith("\t\t") and in_props:
            k, sep, v = line.strip().partition(" = ")
            if sep:
                out[-1]["props"][k] = v[1:-1] if v.startswith('"') and v.endswith('"') else v
        elif line.startswith("\t") and not line.startswith(("\t\t", "\t ")):
            k, _, v = line.strip().partition(":")
            in_props = k == "Properties"
            if not in_props:
                out[-1][k.lower()] = v.strip()
    return out


# --- Geräte ---------------------------------------------------------------------
def _labelled(kind: str) -> list[tuple[str, str]]:
    """(Anzeigename, interner Name) aller Geräte; doppelte Anzeigenamen werden eindeutig gemacht."""
    items = []
    for d in parse_list(pactl("list", kind)):
        name = d.get("name", "")
        if kind == "sources" and (name == CABLE_MIC or name.endswith(".monitor")
                                  or d["props"].get("device.class") == "monitor"):
            continue  # Mithör-Quellen und das eigene virtuelle Mikro sind keine Headsets
        items.append((d.get("description") or name, name))
    labels = [label for label, _ in items]
    return [(f"{label} ({name})" if labels.count(label) > 1 else label, name) for label, name in items]


def list_devices() -> dict:
    ensure_cable()
    return {"hostapi": "PipeWire/PulseAudio", "inputs": [x for x, _ in _labelled("sources")],
            "outputs": [x for x, _ in _labelled("sinks")], "cable": CABLE_LABEL}


def find_device(label: str | None, kind: str) -> tuple[str, str] | None:
    """(Anzeigename, interner Name) zu einem gespeicherten Gerät; None = nicht (mehr) da."""
    if not label:
        return None
    return next((d for d in _labelled("sources" if kind == "input" else "sinks") if label in d), None)


def default_input() -> tuple[str, str] | None:
    """System-Standard-Mikro. Ist das eigene virtuelle Mikro Standard, das erste echte (sonst Rückkopplung)."""
    default = next((ln.partition(":")[2].strip() for ln in pactl("info").splitlines()
                    if ln.startswith("Default Source:")), "")
    real = _labelled("sources")
    return next((d for d in real if d[1] == default), real[0] if real else None)


# --- Virtuelles Kabel -------------------------------------------------------------
def ensure_cable() -> None:
    """Legt Kabel und virtuelles Mikro an, falls es sie noch nicht gibt (bleiben bis zum Abmelden)."""
    names = {ln.split("\t")[1] for k in ("sinks", "sources") for ln in pactl("list", "short", k).splitlines()
             if "\t" in ln}
    if CABLE_SINK not in names:
        pactl("load-module", "module-null-sink", f"sink_name={CABLE_SINK}", f"rate={RATE}", "channels=2",
              f"sink_properties=device.description={CABLE_LABEL}")
    if CABLE_MIC not in names:
        # Discord blendet Monitor-Quellen aus, deshalb ein richtiges Aufnahmegerät davor
        pactl("load-module", "module-remap-source", f"master={CABLE_SINK}.monitor", f"source_name={CABLE_MIC}",
              f"source_properties=device.description={MIC_LABEL}")


def remove_cable() -> int:
    """Entfernt die virtuellen Geräte wieder (Deinstallieren.sh)."""
    n = 0
    lines = pactl("list", "short", "modules").splitlines()
    for ln in reversed(lines):  # erst das Mikro, dann die Senke
        if f"source_name={CABLE_MIC}" in ln or f"sink_name={CABLE_SINK}" in ln:
            pactl("unload-module", ln.split("\t")[0])
            n += 1
    return n


# --- Ein- und Ausgabe (gleiche Callbacks wie sounddevice) ----------------------------
def _cmd(tool: str, channels: int, latency_ms: int, *extra: str) -> list[str]:
    return [tool, "--raw", "--format=float32le", f"--rate={RATE}", f"--channels={channels}",
            f"--latency-msec={latency_ms}", "--client-name=Voicebook", *extra]


class _Stream:
    def __init__(self, cmd: list[str], **popen) -> None:
        self._cmd, self._popen = cmd, popen
        self._proc: subprocess.Popen | None = None
        self._thread: threading.Thread | None = None
        self._stop = threading.Event()

    @property
    def alive(self) -> bool:
        return (self._proc is not None and self._proc.poll() is None
                and self._thread is not None and self._thread.is_alive())

    def start(self) -> None:
        self._proc = subprocess.Popen(self._cmd, stderr=subprocess.DEVNULL, bufsize=0, env=_env(), **self._popen)
        self._thread = threading.Thread(target=self._guarded, daemon=True, name=self._cmd[0])
        self._thread.start()

    def _guarded(self) -> None:
        try:
            self._run()
        except (OSError, ValueError):  # Programm beendet / Pipe geschlossen
            if not self._stop.is_set():
                log.warning("%s wurde unerwartet beendet", self._cmd[0])

    def _run(self) -> None:
        raise NotImplementedError

    def stop(self) -> None:
        self._stop.set()
        if self._proc is not None and self._proc.poll() is None:
            self._proc.kill()  # nicht terminate: pacat würde erst den Puffer leerspielen
        if self._proc is not None:
            self._proc.wait(5)
        if self._thread is not None and self._thread is not threading.current_thread():
            self._thread.join(2)

    def close(self) -> None:
        self.stop()
        if self._proc is not None:
            for pipe in (self._proc.stdin, self._proc.stdout):
                if pipe is not None:
                    try:
                        pipe.close()
                    except OSError:
                        pass


class InputStream(_Stream):
    """Nimmt ein Gerät (device) oder genau einen Wiedergabe-Strom (monitor_stream) auf."""

    def __init__(self, callback: Callable, channels: int, device: str | None = None,
                 monitor_stream: int | None = None, latency_ms: int = 20) -> None:
        extra = [f"--monitor-stream={monitor_stream}"] if monitor_stream is not None else []
        if device:
            extra.append(f"--device={device}")
        super().__init__(_cmd("parec", channels, latency_ms, *extra), stdout=subprocess.PIPE)
        self.callback, self.channels = callback, channels

    def _run(self) -> None:
        size = 4 * self.channels
        rest = b""
        while not self._stop.is_set():
            chunk = os.read(self._proc.stdout.fileno(), 65536)
            if not chunk:
                break
            rest += chunk
            n = len(rest) // size * size
            if n:
                data = np.frombuffer(rest[:n], dtype="<f4").reshape(-1, self.channels)
                rest = rest[n:]
                self.callback(data, len(data), None, None)


class OutputStream(_Stream):
    BLOCK = 480  # 10 ms

    def __init__(self, callback: Callable, device: str, channels: int = 2, latency_ms: int = 30) -> None:
        # dont-reconnect: verschwindet das Kabel, darf das Mikro nicht auf den Lautsprechern landen
        super().__init__(_cmd("pacat", channels, latency_ms, "--playback", f"--device={device}",
                              "--property=node.dont-reconnect=true"), stdin=subprocess.PIPE)
        self.callback, self.channels = callback, channels

    def _run(self) -> None:
        fd = self._proc.stdin.fileno()
        try:
            fcntl.fcntl(fd, F_SETPIPE_SZ, 4096)  # kleiner Puffer = wenig Verzögerung
        except OSError:
            pass
        out = np.zeros((self.BLOCK, self.channels), dtype="<f4")
        while not self._stop.is_set():
            self.callback(out, self.BLOCK, None, None)
            data = memoryview(out.tobytes())
            while data:
                data = data[os.write(fd, data):]


# --- Mitschnitt eines Programms -------------------------------------------------------
OWN_BINARIES = {"pacat", "parec", "parecord", "paplay"}


def stream_names(props: dict) -> set[str]:
    """Unter welchen Namen ein Wiedergabe-Strom bekannt ist. Unter Wine/Proton ist das Programm immer
    "wine64-preloader", der exe-Name steht dann in application.name."""
    return {props[k].lower() for k in ("application.process.binary", "application.name") if props.get(k)}


def stream_label(props: dict) -> str | None:
    app, binary = props.get("application.name"), props.get("application.process.binary")
    if app and app.lower().endswith(".exe"):
        return app
    return binary or app


def stream_pid(props: dict) -> int | None:
    v = props.get("application.process.id", "")
    return int(v) if v.isdigit() else None


def playback_streams() -> list[dict]:
    """Alle Programme, die gerade Ton ausgeben (ohne Voicebook selbst)."""
    return [s for s in parse_list(pactl("list", "sink-inputs"))
            if s["props"].get("application.name") != "Voicebook"]


def process_tree(pid: int) -> set[int]:
    import psutil  # noqa: PLC0415

    if not pid:
        return set()
    try:
        return {pid, *(c.pid for c in psutil.Process(pid).children(recursive=True))}
    except psutil.Error:
        return {pid}


def match_streams(streams: list[dict], pids: set[int], names: set[str]) -> list[dict]:
    """Ströme des Zielprogramms: über den Prozessbaum, sonst über den Namen (Flatpak/Snap melden
    eine Prozessnummer, die nur in ihrer Sandbox gilt)."""
    names = {n.lower() for n in names}
    return [s for s in streams if stream_pid(s["props"]) in pids or stream_names(s["props"]) & names]


class AppCapture:
    """Nimmt alle Wiedergabe-Ströme eines Programms auf und mischt sie zu einer Spur.

    Discord öffnet und schließt Ströme laufend (Kanalwechsel, Hinweistöne), deshalb wird
    regelmäßig neu geschaut. Dazwischen steht Stille, damit die Zeitachse stimmt."""

    CHANNELS = 2
    POLL_S = 0.5
    PREBUFFER = RATE // 5  # 200 ms Vorrat gegen Aussetzer

    def __init__(self, pid: int, on_data: Callable[[bytes, int], None], names: set[str] | None = None) -> None:
        self.pid, self.on_data, self.names = pid, on_data, names or set()
        self._streams: dict[int, tuple[InputStream, MicBuffer]] = {}
        self._primed: set[int] = set()
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._threads: list[threading.Thread] = []
        self._seen = False

    def start(self) -> None:
        self._refresh()  # Fehler (kein Audiodienst) gleich melden
        for fn in (self._watch, self._write):
            t = threading.Thread(target=fn, daemon=True, name=f"capture-{fn.__name__}")
            t.start()
            self._threads.append(t)

    def _refresh(self) -> None:
        hits = {s["index"] for s in match_streams(playback_streams(), process_tree(self.pid), self.names)}
        with self._lock:
            gone = [i for i, (s, _) in self._streams.items() if i not in hits or not s.alive]
            old = [self._streams.pop(i)[0] for i in gone]
            self._primed.difference_update(gone)
            new = [i for i in hits if i not in self._streams]
        for s in old:
            s.close()
        for i in new:
            buf = MicBuffer(max_frames=RATE * 2)
            s = InputStream(lambda data, *_a, b=buf: b.push(data), self.CHANNELS, monitor_stream=i, latency_ms=50)
            s.start()
            with self._lock:
                self._streams[i] = (s, buf)
            self._seen = True

    def _watch(self) -> None:
        while not self._stop.wait(self.POLL_S):
            try:
                self._refresh()
            except PulseError as e:
                log.warning("Mitschnitt: %s", e)

    def _mix(self, frames: int) -> np.ndarray:
        out = np.zeros((frames, self.CHANNELS), dtype=np.float32)
        with self._lock:
            for i, (_, buf) in self._streams.items():
                if i not in self._primed:
                    if buf.frames < self.PREBUFFER:
                        continue
                    self._primed.add(i)
                if buf.frames < frames:  # leergelaufen (Programm pausiert): neu ansammeln
                    self._primed.discard(i)
                out += buf.pull(frames, self.CHANNELS)
        return out

    def _write(self) -> None:
        written, t0 = 0, None
        while not self._stop.wait(0.02):
            if not self._seen:
                continue  # vor dem ersten Ton nichts schreiben (leere Aufnahme wird verworfen)
            t0 = t0 or time.monotonic()
            n = int((time.monotonic() - t0) * RATE) - written
            if n > 0:
                written += n
                self.on_data(self._mix(n).tobytes(), n)

    def close(self) -> None:
        self._stop.set()
        for t in self._threads:
            t.join(6)
        with self._lock:
            streams, self._streams = list(self._streams.values()), {}
        for s, _ in streams:
            s.close()
