"""Alle Pfade relativ zum portablen Ordner, damit er sich verschieben/kopieren lässt."""

from __future__ import annotations

import os
from pathlib import Path

# Ordner, in dem Installieren.bat / Starten.bat liegen
APP_ROOT = Path(os.environ.get("VOICEBOOK_ROOT", Path(__file__).resolve().parent.parent))
# Nutzerdaten (bleiben bei Updates erhalten, einfach mitkopieren für anderen PC)
DATA_DIR = Path(os.environ.get("VOICEBOOK_DATA", APP_ROOT / "data"))

RECORDINGS_DIR = DATA_DIR / "recordings"  # Rohmitschnitte (Discord / Spiel)
VOICES_DIR = DATA_DIR / "voices"  # erkannte Stimmen + Referenz-Clips
SOUNDS_DIR = DATA_DIR / "sounds"  # vertonte Sätze (Soundboard)
MODELS_DIR = DATA_DIR / "models"  # Hugging-Face-Cache (Qwen-Modelle)
CACHE_DIR = APP_ROOT / "runtime" / "cache"  # sonstige Caches von Bibliotheken
DB_FILE = DATA_DIR / "voicebook.json"
SETTINGS_FILE = DATA_DIR / "settings.json"


# Alle Downloads und Caches im portablen Ordner halten, nichts im Benutzerprofil
# (~/.cache, AppData). Muss vor dem Import der KI-Bibliotheken passieren.
CACHE_ENV = {
    "HF_HOME": MODELS_DIR,  # Hugging Face (Qwen, Whisper, emotion2vec)
    "MODELSCOPE_CACHE": MODELS_DIR / "modelscope",  # funasr/modelscope
    "TORCH_HOME": MODELS_DIR / "torch",  # torch.hub
    "XDG_CACHE_HOME": CACHE_DIR,  # sonstige Bibliotheken
    "NUMBA_CACHE_DIR": CACHE_DIR / "numba",  # librosa
    "MPLCONFIGDIR": CACHE_DIR / "matplotlib",
}
for _k, _v in CACHE_ENV.items():
    os.environ.setdefault(_k, str(_v))


def separated_path(recording_name: str) -> Path:
    """Ingame: Stimmen-Spur einer Aufnahme (Spielgeräusche entfernt), liegt neben den Aufnahmen."""
    return RECORDINGS_DIR / "separated" / recording_name


def ensure_dirs() -> None:
    for d in (DATA_DIR, RECORDINGS_DIR, VOICES_DIR, SOUNDS_DIR, MODELS_DIR):
        d.mkdir(parents=True, exist_ok=True)
