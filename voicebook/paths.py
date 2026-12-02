"""Alle Pfade relativ zum portablen Ordner, damit er sich verschieben/kopieren lässt."""

from __future__ import annotations

import os
from pathlib import Path

# Ordner, in dem Installieren.bat / Starten.bat liegen
APP_ROOT = Path(os.environ.get("VOICEBOOK_ROOT", Path(__file__).resolve().parent.parent))
# Nutzerdaten (bleiben bei Updates erhalten, einfach mitkopieren für anderen PC)
DATA_DIR = Path(os.environ.get("VOICEBOOK_DATA", APP_ROOT / "data"))

RECORDINGS_DIR = DATA_DIR / "recordings"  # Rohmitschnitte aus Discord
VOICES_DIR = DATA_DIR / "voices"  # erkannte Stimmen + Referenz-Clips
SOUNDS_DIR = DATA_DIR / "sounds"  # vertonte Sätze (Soundboard)
MODELS_DIR = DATA_DIR / "models"  # Hugging-Face-Cache (Qwen-Modelle)
DB_FILE = DATA_DIR / "voicebook.json"
SETTINGS_FILE = DATA_DIR / "settings.json"


def ensure_dirs() -> None:
    for d in (DATA_DIR, RECORDINGS_DIR, VOICES_DIR, SOUNDS_DIR, MODELS_DIR):
        d.mkdir(parents=True, exist_ok=True)
    # Modelle im portablen Ordner halten statt im Benutzerprofil
    os.environ.setdefault("HF_HOME", str(MODELS_DIR))
