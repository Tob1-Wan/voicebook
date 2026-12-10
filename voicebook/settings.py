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
    "speaker_threshold": 0.6,  # Kosinus-Abstand (WeSpeaker): kleiner = mehr verschiedene Stimmen
    "max_clips_per_voice": 40,  # pro Aufnahme, die besten zuerst
    "auto_analyze": False,  # nach dem Stoppen automatisch auswerten (aus: nur auf Knopfdruck)
    "gpu_idle_unload_s": 60,  # KI-Prozess so viele Sekunden nach der letzten Aufgabe beenden
    # Ausgabe in Discord
    "mic_device": None,  # Headset-Mikro (Name), None = Windows-Standard
    "output_device": None,  # None = automatisch "CABLE Input"
    "monitor_device": None,  # optional: Clips zusätzlich auf dem eigenen Kopfhörer
    "mic_gain": 1.0,
    "clip_gain": 1.0,
    "monitor_gain": 0.6,
    "router_autostart": True,
    "stop_hotkey": None,  # Kombi, die alle laufenden Clips stoppt
    # Modus: "discord" = Discord mitschneiden/zurückspielen, "ingame" = Spiel-Audio + Ingame-Voicechat
    "mode": "discord",
    "game_process": None,  # exe des Spiels (bzw. des Programms, das den Voicechat abspielt)
    "separate_game_audio": True,  # Ingame: Spielgeräusche per Demucs entfernen, nur Stimmen behalten
    "separation_model": "htdemucs",  # Demucs-Modell (htdemucs_ft: etwas besser, ca. 4x langsamer)
    "ingame_output_device": None,  # None = gleiches Kabel wie für Discord
    # Klang der Vertonung an die Vorlage angleichen: "auto" (bei Ingame-Stimmen), "off", "match", "headset"
    "voice_fx": "auto",
}


SETTINGS_VERSION = 3


def load() -> dict[str, Any]:
    data = dict(DEFAULTS)
    if paths.SETTINGS_FILE.exists():
        stored = json.loads(paths.SETTINGS_FILE.read_text(encoding="utf-8"))
        if stored.get("settings_version", 1) < 2:
            # v2: KI nur noch auf Knopfdruck, damit beim Zocken nichts im Hintergrund rechnet
            stored["auto_analyze"] = False
        if stored.get("settings_version", 1) < 3 and stored.get("speaker_threshold") == 0.45:
            # v3: neues Stimmmerkmal (WeSpeaker), alter Standardwert passt nicht mehr
            stored["speaker_threshold"] = DEFAULTS["speaker_threshold"]
        data.update(stored)
    data["settings_version"] = SETTINGS_VERSION
    return data


def save(data: dict[str, Any]) -> dict[str, Any]:
    merged = {**load(), **{k: v for k, v in data.items() if k in DEFAULTS}, "settings_version": SETTINGS_VERSION}
    paths.SETTINGS_FILE.parent.mkdir(parents=True, exist_ok=True)
    paths.SETTINGS_FILE.write_text(json.dumps(merged, indent=2), encoding="utf-8")
    return merged
