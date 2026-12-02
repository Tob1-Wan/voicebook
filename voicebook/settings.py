from __future__ import annotations

import json
from typing import Any

from . import paths

DEFAULTS: dict[str, Any] = {
    "host": "127.0.0.1",
    "port": 7861,
    "open_browser": True,
    "tts_model": "auto",  # "auto" = nach VRAM, sonst HF-Modell-ID
    "asr_model": "auto",  # Whisper für die Transkripte der Clips
    "language": "German",  # Sprache für Whisper und Qwen ("auto" möglich)
    # Sprechertrennung
    "speaker_threshold": 0.45,  # Kosinus-Abstand: kleiner = mehr verschiedene Stimmen
    "max_clips_per_voice": 40,  # pro Aufnahme, die besten zuerst
    "auto_analyze": True,  # nach dem Stoppen automatisch auswerten
    # Ausgabe in Discord
    "mic_device": None,  # Headset-Mikro (Name), None = Windows-Standard
    "output_device": None,  # None = automatisch "CABLE Input"
    "monitor_device": None,  # optional: Clips zusätzlich auf dem eigenen Kopfhörer
    "mic_gain": 1.0,
    "clip_gain": 1.0,
    "monitor_gain": 0.6,
    "router_autostart": True,
    "stop_hotkey": None,  # Kombi, die alle laufenden Clips stoppt
}


def load() -> dict[str, Any]:
    data = dict(DEFAULTS)
    if paths.SETTINGS_FILE.exists():
        data.update(json.loads(paths.SETTINGS_FILE.read_text(encoding="utf-8")))
    return data


def save(data: dict[str, Any]) -> dict[str, Any]:
    merged = {**load(), **{k: v for k, v in data.items() if k in DEFAULTS}}
    paths.SETTINGS_FILE.parent.mkdir(parents=True, exist_ok=True)
    paths.SETTINGS_FILE.write_text(json.dumps(merged, indent=2), encoding="utf-8")
    return merged
