"""Ausgabe in Discord bzw. den Ingame-Voicechat: Headset-Mikro + Clips -> virtuelles Kabel (VB-CABLE).

In Discord bzw. in den Audio-Einstellungen des Spiels stellst du als Eingabegerät
"CABLE Output (VB-Audio Virtual Cable)" ein. Im Ingame-Modus kann ein eigenes
Kabel gewählt werden (z. B. ein zweites VB-CABLE), damit Discord die Clips nicht hört.
Voicebook leitet dein Mikro dorthin weiter und mischt Clips dazu, wenn du eine
Tastenkombi drückst. Optional hörst du die Clips selbst auf dem Kopfhörer mit.
"""

from __future__ import annotations

import logging
import threading
from pathlib import Path

import numpy as np
import soundfile as sf

from .. import ml, settings
from .mixer import ClipPlayer, MicBuffer, mix

log = logging.getLogger(__name__)
RATE = 48000
BLOCK = 480  # 10 ms
CABLE_HINTS = ("cable input", "vb-audio virtual cable", "voicemeeter input")


def _sd():
    import sounddevice as sd  # noqa: PLC0415

    return sd


def _hostapi_name(sd, dev: dict) -> str:
    return sd.query_hostapis(dev["hostapi"])["name"]


def list_devices() -> dict:
    """Ein- und Ausgabegeräte (bevorzugt WASAPI, sonst MME), nach Namen."""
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


class AudioRouter:
    def __init__(self) -> None:
        self.cable = ClipPlayer(2)
        self.monitor = ClipPlayer(2)
        self.mic = MicBuffer()
        self._streams: list = []
        self._lock = threading.Lock()
        self.error: str | None = None
        self.devices: dict = {}
        self._cache: dict[str, tuple[float, np.ndarray]] = {}
        self._monitor_on = False

    @property
    def running(self) -> bool:
        return bool(self._streams)

    def status(self) -> dict:
        return {"running": self.running, "error": self.error, "devices": self.devices,
                "playing": self.cable.playing() or self.monitor.playing()}

    def start(self) -> dict:
        with self._lock:
            if self.running:
                return self.status()
            sd = _sd()
            cfg = settings.load()
            out_name = output_name(cfg) or list_devices()["cable"]
            if not out_name:
                self.error = "Kein virtuelles Kabel gefunden. Bitte VB-CABLE installieren (vb-audio.com/Cable)."
                raise RuntimeError(self.error)
            out_idx = _find(out_name, "output")
            if out_idx is None:
                self.error = f"Ausgabegerät '{out_name}' nicht gefunden"
                raise RuntimeError(self.error)
            mic_idx = _find(cfg["mic_device"], "input") if cfg["mic_device"] else sd.default.device[0]
            mon_idx = _find(cfg["monitor_device"], "output") if cfg["monitor_device"] else None
            mic_gain, clip_gain, mon_gain = float(cfg["mic_gain"]), float(cfg["clip_gain"]), float(cfg["monitor_gain"])

            def on_mic(indata, frames, t, status):  # noqa: ARG001
                self.mic.push(indata)

            def on_cable(outdata, frames, t, status):  # noqa: ARG001
                outdata[:] = mix(self.mic.pull(frames, outdata.shape[1]), self.cable.render(frames), mic_gain, clip_gain)

            def on_monitor(outdata, frames, t, status):  # noqa: ARG001
                outdata[:] = np.clip(self.monitor.render(frames) * mon_gain, -1, 1)

            try:
                streams = []
                if mic_idx is not None and mic_idx >= 0:
                    streams.append(sd.InputStream(device=mic_idx, samplerate=RATE, channels=1, dtype="float32",
                                                  blocksize=BLOCK, latency="low", callback=on_mic,
                                                  extra_settings=_extra(sd, mic_idx)))
                streams.append(sd.OutputStream(device=out_idx, samplerate=RATE, channels=2, dtype="float32",
                                               blocksize=BLOCK, latency="low", callback=on_cable,
                                               extra_settings=_extra(sd, out_idx)))
                if mon_idx is not None:
                    streams.append(sd.OutputStream(device=mon_idx, samplerate=RATE, channels=2, dtype="float32",
                                                   blocksize=BLOCK, latency="low", callback=on_monitor,
                                                   extra_settings=_extra(sd, mon_idx)))
                for s in streams:
                    s.start()
            except Exception as e:
                for s in locals().get("streams", []):
                    try:
                        s.close()
                    except Exception:  # noqa: BLE001
                        pass
                self.error = f"Audio konnte nicht starten: {e}"
                raise RuntimeError(self.error) from e
            self._streams = streams
            self._monitor_on = mon_idx is not None
            self.error = None
            self.devices = {"mic": sd.query_devices(mic_idx)["name"] if mic_idx is not None and mic_idx >= 0 else None,
                            "output": sd.query_devices(out_idx)["name"],
                            "monitor": sd.query_devices(mon_idx)["name"] if mon_idx is not None else None}
            return self.status()

    def stop(self) -> None:
        with self._lock:
            for s in self._streams:
                try:
                    s.stop()
                    s.close()
                except Exception:  # noqa: BLE001
                    pass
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
