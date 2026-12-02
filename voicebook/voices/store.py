"""Einfacher JSON-Speicher für Stimmen, Sätze und Tastenbelegungen."""

from __future__ import annotations

import json
import threading
import time
import uuid
from pathlib import Path
from typing import Any

from .. import paths

_EMPTY: dict[str, Any] = {"voices": {}, "phrases": {}, "keybinds": {}, "emotions": {}}


class Store:
    def __init__(self, file: Path | None = None) -> None:
        self.file = file or paths.DB_FILE
        self._lock = threading.Lock()
        self._data = self._load()

    def _load(self) -> dict[str, Any]:
        if self.file.exists():
            data = json.loads(self.file.read_text(encoding="utf-8"))
            for k, v in _EMPTY.items():
                data.setdefault(k, type(v)())
            return data
        return json.loads(json.dumps(_EMPTY))

    def _save(self) -> None:
        self.file.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.file.with_suffix(".tmp")
        tmp.write_text(json.dumps(self._data, indent=2, ensure_ascii=False), encoding="utf-8")
        tmp.replace(self.file)

    # --- Stimmen -------------------------------------------------------
    def list_voices(self) -> list[dict]:
        return sorted(self._data["voices"].values(), key=lambda v: v["created"])

    def get_voice(self, vid: str) -> dict | None:
        return self._data["voices"].get(vid)

    def add_voice(self, name: str | None = None, clips: list[dict] | None = None) -> dict:
        with self._lock:
            vid = uuid.uuid4().hex[:12]
            n = len(self._data["voices"]) + 1
            voice = {
                "id": vid,
                "name": name or f"Sprecher {n}",
                "status": "detected",  # detected -> confirmed
                # [{file, start, end, text, emotion_auto, emotion_score, emotion}]
                "clips": clips or [],
                "created": time.time(),
            }
            self._data["voices"][vid] = voice
            self._save()
            return voice

    def update_voice(self, vid: str, **fields: Any) -> dict | None:
        with self._lock:
            v = self._data["voices"].get(vid)
            if v is None:
                return None
            v.update({k: val for k, val in fields.items() if val is not None})
            self._save()
            return v

    def set_clip_emotion(self, vid: str, idx: int, emotion: str | None) -> dict | None:
        """emotion=None setzt auf die automatische Erkennung zurück."""
        with self._lock:
            v = self._data["voices"].get(vid)
            if v is None or not 0 <= idx < len(v["clips"]):
                return None
            v["clips"][idx]["emotion"] = emotion
            self._save()
            return v

    def delete_voice(self, vid: str) -> bool:
        with self._lock:
            ok = self._data["voices"].pop(vid, None) is not None
            if ok:
                self._save()
            return ok

    # --- Eigene Emotionen ----------------------------------------------
    def custom_emotions(self) -> dict[str, dict]:
        return self._data["emotions"]

    def add_emotion(self, eid: str, label: str, emoji: str | None, fallback: str) -> dict:
        with self._lock:
            e = {"label": label, "emoji": emoji, "fallback": fallback}
            self._data["emotions"][eid] = e
            self._save()
            return e

    def delete_emotion(self, eid: str) -> bool:
        with self._lock:
            if self._data["emotions"].pop(eid, None) is None:
                return False
            for v in self._data["voices"].values():  # Clips zurück auf automatisch
                for c in v["clips"]:
                    if c.get("emotion") == eid:
                        c["emotion"] = None
            for p in self._data["phrases"].values():
                if p.get("emotion") == eid:
                    p["emotion"] = "neutral"
            self._save()
            return True

    # --- Sätze / Sounds ------------------------------------------------
    def list_phrases(self) -> list[dict]:
        return sorted(self._data["phrases"].values(), key=lambda p: p["created"])

    def add_phrase(self, text: str, voice_id: str | None, emotion: str = "neutral") -> dict:
        with self._lock:
            pid = uuid.uuid4().hex[:12]
            p = {"id": pid, "text": text, "voice_id": voice_id, "emotion": emotion,
                 "file": None, "hotkey": None, "created": time.time()}
            self._data["phrases"][pid] = p
            self._save()
            return p

    def phrase_with_hotkey(self, hotkey: str) -> dict | None:
        return next((p for p in self._data["phrases"].values() if p.get("hotkey") == hotkey), None)

    def update_phrase(self, pid: str, **fields: Any) -> dict | None:
        with self._lock:
            p = self._data["phrases"].get(pid)
            if p is None:
                return None
            p.update(fields)
            self._save()
            return p

    def delete_phrase(self, pid: str) -> bool:
        with self._lock:
            ok = self._data["phrases"].pop(pid, None) is not None
            if ok:
                self._save()
            return ok
