"""Ausgabe in Discord bzw. den Ingame-Voicechat: Headset-Mikro + Clips -> virtuelles Kabel (VB-CABLE).

In Discord bzw. in den Audio-Einstellungen des Spiels stellst du als Eingabegerät
"CABLE Output (VB-Audio Virtual Cable)" ein. Im Ingame-Modus kann ein eigenes
Kabel gewählt werden (z. B. ein zweites VB-CABLE), damit Discord die Clips nicht hört.
Voicebook leitet dein Mikro dorthin weiter und mischt Clips dazu, wenn du eine
Tastenkombi drückst. Unter Linux legt Voicebook das Kabel selbst an ("Voicebook-Mikrofon",
siehe linux/pulse.py). Optional hörst du die Clips selbst auf dem Kopfhörer mit.
"""

from __future__ import annotations

import logging
import sys
import threading
import time
from pathlib import Path

import numpy as np
import soundfile as sf

from .. import ml, settings
from .mixer import ClipPlayer, MicBuffer, mix

log = logging.getLogger(__name__)
RATE = 48000
BLOCK = 480  # 10 ms
LINUX = sys.platform.startswith("linux")
MIC_PREBUFFER = RATE * 40 // 1000  # 40 ms
CABLE_HINTS = ("cable input", "vb-audio virtual cable", "voicemeeter input")


def _sd():
    import sounddevice as sd  # noqa: PLC0415

    return sd


def _hostapi_name(sd, dev: dict) -> str:
    return sd.query_hostapis(dev["hostapi"])["name"]


def list_devices() -> dict:
    """Ein- und Ausgabegeräte (bevorzugt WASAPI, sonst MME), nach Namen."""
    if LINUX:
        from ..linux import pulse  # noqa: PLC0415

        return pulse.list_devices()
    sd = _sd()
    devs = sd.query_devices()
    apis = [a["name"] for a in sd.query_hostapis()]
    pref = "Windows WASAPI" if "Windows WASAPI" in apis else apis[0]
    ins, outs = [], []
    for d in devs:
        if _hostapi_name(sd, d) != pref:
            continue
        if d["max_input_channels"] > 0:
            ins.append(d["name"])
        if d["max_output_channels"] > 0:
            outs.append(d["name"])
    cable = next((o for o in outs if any(h in o.lower() for h in CABLE_HINTS)), None)
    return {"hostapi": pref, "inputs": ins, "outputs": outs, "cable": cable}


def _find(name: str | None, kind: str) -> int | None:
    """Geräte-Index nach Name (WASAPI bevorzugt); None = Windows-Standard."""
    sd = _sd()
    if not name:
        return None
    key = "max_input_channels" if kind == "input" else "max_output_channels"
    hits = [(i, d) for i, d in enumerate(sd.query_devices()) if d["name"] == name and d[key] > 0]
    if not hits:
        hits = [(i, d) for i, d in enumerate(sd.query_devices()) if name.lower() in d["name"].lower() and d[key] > 0]
    hits.sort(key=lambda h: _hostapi_name(sd, h[1]) != "Windows WASAPI")
    return hits[0][0] if hits else None


def output_name(cfg: dict) -> str | None:
    """Kabel für den aktuellen Modus (None = automatisch erkanntes VB-CABLE)."""
    if cfg.get("mode") == "ingame" and cfg.get("ingame_output_device"):
        return cfg["ingame_output_device"]
    return cfg.get("output_device")


def _extra(sd, idx: int | None):
    if idx is None:
        return None
    if _hostapi_name(sd, sd.query_devices(idx)) == "Windows WASAPI":
        return sd.WasapiSettings(auto_convert=True)  # Windows passt die Rate an, falls nötig
    return None


def _open_sounddevice(cfg: dict, on_mic, on_cable, on_monitor) -> tuple[list, dict]:
    """Windows: Streams über PortAudio/WASAPI öffnen und starten."""
    sd = _sd()
    out_name = output_name(cfg) or list_devices()["cable"]
    if not out_name:
        raise RuntimeError("Kein virtuelles Kabel gefunden. Bitte VB-CABLE installieren (vb-audio.com/Cable).")
    out_idx = _find(out_name, "output")
    if out_idx is None:
        raise RuntimeError(f"Ausgabegerät '{out_name}' nicht gefunden")
    mic_idx = _find(cfg["mic_device"], "input") if cfg["mic_device"] else sd.default.device[0]
    mon_idx = _find(cfg["monitor_device"], "output") if cfg["monitor_device"] else None
    has_mic = mic_idx is not None and mic_idx >= 0
    streams: list = []
    try:
        if has_mic:
            streams.append(sd.InputStream(device=mic_idx, samplerate=RATE, channels=1, dtype="float32",
                                          blocksize=BLOCK, latency="low", callback=on_mic,
                                          extra_settings=_extra(sd, mic_idx)))
        for idx, callback in ((out_idx, on_cable), (mon_idx, on_monitor)):
            if idx is not None:
                streams.append(sd.OutputStream(device=idx, samplerate=RATE, channels=2, dtype="float32",
                                               blocksize=BLOCK, latency="low", callback=callback,
                                               extra_settings=_extra(sd, idx)))
        for s in streams:
            s.start()
    except Exception as e:
        _close_all(streams)
        raise RuntimeError(f"Audio konnte nicht starten: {e}") from e
    return streams, {"mic": sd.query_devices(mic_idx)["name"] if has_mic else None,
                     "output": sd.query_devices(out_idx)["name"],
                     "monitor": sd.query_devices(mon_idx)["name"] if mon_idx is not None else None}


def _open_pulse(cfg: dict, on_mic, on_cable, on_monitor) -> tuple[list, dict]:
    """Linux: Streams über PipeWire/PulseAudio. Unbekannte Gerätenamen (z. B. aus einem data-Ordner
    vom Windows-PC) fallen auf Standard-Mikro bzw. das eigene Kabel zurück."""
    from ..linux import pulse  # noqa: PLC0415

    pulse.ensure_cable()
    out = pulse.find_device(output_name(cfg), "output") or (pulse.CABLE_LABEL, pulse.CABLE_SINK)
    mic = pulse.find_device(cfg["mic_device"], "input") or pulse.default_input()
    mon = pulse.find_device(cfg["monitor_device"], "output")
    streams: list = []
    try:
        if mic:
            streams.append(pulse.InputStream(on_mic, channels=1, device=mic[1]))
        streams.append(pulse.OutputStream(on_cable, out[1]))
        if mon:
            streams.append(pulse.OutputStream(on_monitor, mon[1]))
        for s in streams:
            s.start()
    except Exception as e:
        _close_all(streams)
        raise RuntimeError(f"Audio konnte nicht starten: {e}") from e
    return streams, {"mic": mic[0] if mic else None, "output": out[0], "monitor": mon[0] if mon else None}


def _close_all(streams: list) -> None:
    for s in streams:
        try:
            s.stop()
            s.close()
        except Exception:  # noqa: BLE001
            pass


class AudioRouter:
    def __init__(self) -> None:
        self.cable = ClipPlayer(2)
        self.monitor = ClipPlayer(2)
        # Linux liefert das Mikro in größeren, ungleichmäßigen Blöcken als WASAPI
        self.mic = MicBuffer(prebuffer=MIC_PREBUFFER if LINUX else 0)
        self._streams: list = []
        self._lock = threading.Lock()
        self.error: str | None = None
        self.devices: dict = {}
        self._cache: dict[str, tuple[float, np.ndarray]] = {}
        self._monitor_on = False
        self._wanted = False  # soll laufen (für _watch)
        self._watchdog: threading.Thread | None = None

    @property
    def running(self) -> bool:
        # Unter Linux kann ein Stream wegfallen (Audiodienst neu gestartet), siehe _watch
        return bool(self._streams) and all(getattr(s, "alive", True) for s in self._streams)

    def status(self) -> dict:
        return {"running": self.running, "error": self.error, "devices": self.devices,
                "playing": self.cable.playing() or self.monitor.playing()}

    def start(self) -> dict:
        with self._lock:
            if self.running:
                return self.status()
            _close_all(self._streams)
            self._streams = []
            cfg = settings.load()
            mic_gain, clip_gain, mon_gain = float(cfg["mic_gain"]), float(cfg["clip_gain"]), float(cfg["monitor_gain"])

            def on_mic(indata, frames, t, status):  # noqa: ARG001
                self.mic.push(indata)

            def on_cable(outdata, frames, t, status):  # noqa: ARG001
                outdata[:] = mix(self.mic.pull(frames, outdata.shape[1]), self.cable.render(frames), mic_gain, clip_gain)

            def on_monitor(outdata, frames, t, status):  # noqa: ARG001
                outdata[:] = np.clip(self.monitor.render(frames) * mon_gain, -1, 1)

            try:
                self._streams, self.devices = (_open_pulse if LINUX else _open_sounddevice)(
                    cfg, on_mic, on_cable, on_monitor)
            except Exception as e:
                self.error = str(e)
                raise
            self._monitor_on = self.devices["monitor"] is not None
            self.error = None
            self._wanted = True
            if LINUX and self._watchdog is None:
                self._watchdog = threading.Thread(target=self._watch, daemon=True, name="audio-watchdog")
                self._watchdog.start()
            return self.status()

    def _watch(self) -> None:
        """Linux: Audiodienst neu gestartet? Dann Kabel und Mikro von selbst wieder verbinden."""
        while True:
            time.sleep(2)
            if self._wanted and not self.running:
                try:
                    self.start()
                    log.info("Audio-Ausgabe neu verbunden")
                except Exception as e:  # noqa: BLE001
                    log.warning("Audio-Ausgabe unterbrochen: %s", e)

    def stop(self) -> None:
        with self._lock:
            self._wanted = False
            _close_all(self._streams)
            self._streams = []
            self._monitor_on = False

    def _load(self, path: Path) -> np.ndarray:
        mtime = path.stat().st_mtime
        hit = self._cache.get(str(path))
        if hit and hit[0] == mtime:
            return hit[1]
        audio, sr = sf.read(str(path), dtype="float32", always_2d=True)
        audio = ml.resample(audio, sr, RATE)  # nur Abtastraten-Anpassung fürs Gerät (24k -> 48k)
        self._cache[str(path)] = (mtime, audio)
        return audio

    def toggle(self, key: str, path: Path) -> bool:
        """Spielt den Clip; läuft er schon, wird er gestoppt. True = spielt jetzt."""
        if self.cable.playing(key):
            self.cable.stop(key)
            self.monitor.stop(key)
            return False
        audio = self._load(path)
        self.cable.play(key, audio)
        if self._monitor_on:
            self.monitor.play(key, audio)
        return True

    def stop_all(self) -> None:
        self.cable.stop()
        self.monitor.stop()


router = AudioRouter()
