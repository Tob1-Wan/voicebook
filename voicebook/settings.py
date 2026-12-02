from __future__ import annotations

import json
from typing import Any

from . import paths

DEFAULTS: dict[str, Any] = {
    "host": "127.0.0.1",
    "port": 7861,
    "open_browser": True,
    "tts_model": "auto",  # "auto" = nach VRAM, sonst HF-Modell-ID
    "output_device": None,  # Schritt 4: z. B. "CABLE Input (VB-Audio Virtual Cable)"
    "mic_device": None,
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
