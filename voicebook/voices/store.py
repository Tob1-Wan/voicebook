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


def _remove_if_empty(d: Path) -> None:
    """Leeren Stimmen-Unterordner entfernen (nie VOICES_DIR selbst)."""
    try:
        if d.resolve() != paths.VOICES_DIR.resolve() and d.is_dir() and not any(d.iterdir()):
            d.rmdir()
    except OSError:
        pass  # z. B. gerade wieder befüllt oder von Windows gesperrt


def _delete_clip_file(rel: str | None) -> None:
    """Clip-Datei löschen und ihren Ordner gleich mit, wenn er dadurch leer wird."""
    if not rel or rel == "demo.wav":
        return
    f = paths.VOICES_DIR / rel
    f.unlink(missing_ok=True)
    _remove_if_empty(f.parent)


def prune_empty_voice_dirs() -> int:
    """Beim Start: leere Ordner unter data/voices aufräumen (auch Altlasten). Gibt die Anzahl zurück."""
    if not paths.VOICES_DIR.is_dir():
        return 0
    n = 0
    for d in sorted((p for p in paths.VOICES_DIR.rglob("*") if p.is_dir()),
                    key=lambda p: len(p.parts), reverse=True):  # tiefste zuerst
        if not any(d.iterdir()):
            try:
                d.rmdir()
                n += 1
            except OSError:
                pass
    return n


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

    def add_voice(self, name: str | None = None, clips: list[dict] | None = None,
                  embedding: list[float] | None = None, embedding_n: int = 0) -> dict:
        with self._lock:
            vid = uuid.uuid4().hex[:12]
            names = {v["name"] for v in self._data["voices"].values()}
            n = 1
            while f"Sprecher {n}" in names:
                n += 1
            voice = {
                "id": vid,
                "name": name or f"Sprecher {n}",
                "status": "detected",  # detected -> confirmed
                # [{file, start, end, text, emotion_auto, emotion_score, emotion}]
                "clips": clips or [],
                "embedding": embedding,  # Sprecher-Merkmal (Mittelwert), zum Wiedererkennen
                "embedding_n": embedding_n,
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

    def add_clip(self, vid: str, clip: dict) -> None:
        with self._lock:
            self._data["voices"][vid]["clips"].append(clip)
            self._save()

    def merge_embedding(self, vid: str, emb: list[float], n: int) -> None:
        with self._lock:
            v = self._data["voices"][vid]
            old, m = v.get("embedding"), v.get("embedding_n") or 0
            if old is None or m == 0:
                v["embedding"], v["embedding_n"] = emb, n
            else:
                v["embedding"] = [(a * m + b * n) / (m + n) for a, b in zip(old, emb)]
                v["embedding_n"] = m + n
            self._save()

    def remove_recording_clips(self, recording: str) -> None:
        """Vor erneuter Auswertung: alte Clips dieser Aufnahme entfernen. Erkannte
        (unbestätigte) Stimmen, die dadurch leer werden, verschwinden ganz."""
        with self._lock:
            for vid, v in list(self._data["voices"].items()):
                keep = [c for c in v["clips"] if c.get("recording") != recording]
                for c in v["clips"]:
                    if c.get("recording") == recording:
                        _delete_clip_file(c.get("file"))
                v["clips"] = keep
                if not keep and v["status"] == "detected" and v.get("embedding") is not None:
                    del self._data["voices"][vid]
                    _remove_if_empty(paths.VOICES_DIR / vid)
            self._save()

    def delete_clip(self, vid: str, idx: int) -> dict | None:
        with self._lock:
            v = self._data["voices"].get(vid)
            if v is None or not 0 <= idx < len(v["clips"]):
                return None
            c = v["clips"].pop(idx)
            _delete_clip_file(c.get("file"))
            self._save()
            return v

    def merge_voices(self, target: str, source: str) -> dict | None:
        """Zwei Stimmen sind dieselbe Person: Clips und Merkmal zusammenführen."""
        with self._lock:
            t, s = self._data["voices"].get(target), self._data["voices"].get(source)
            if t is None or s is None or target == source:
                return None
            t["clips"].extend(s["clips"])
            if s.get("embedding") is not None:
                m, n = t.get("embedding_n") or 0, s.get("embedding_n") or 1
                same_model = t.get("embedding_model") == s.get("embedding_model")
                if t.get("embedding") is None or m == 0 or not same_model:
                    # anderes Merkmal-Modell (z. B. alte Qwen-Stimme): das neuere übernehmen
                    if s.get("embedding_model") or t.get("embedding") is None or m == 0:
                        t["embedding"], t["embedding_n"] = s["embedding"], n
                        t["embedding_model"] = s.get("embedding_model")
                else:
                    t["embedding"] = [(a * m + b * n) / (m + n) for a, b in zip(t["embedding"], s["embedding"])]
                    t["embedding_n"] = m + n
            for p in self._data["phrases"].values():
                if p.get("voice_id") == source:
                    p["voice_id"] = target
            del self._data["voices"][source]
            self._save()
            return t

    def delete_voice(self, vid: str) -> bool:
        with self._lock:
            v = self._data["voices"].pop(vid, None)
            if v is None:
                return False
            for c in v["clips"]:
                _delete_clip_file(c.get("file"))
            _remove_if_empty(paths.VOICES_DIR / vid)  # auch ohne Clips angelegte Ordner
            for p in self._data["phrases"].values():
                if p.get("voice_id") == vid:
                    p["voice_id"] = None
            self._save()
            return True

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

    def get_phrase(self, pid: str) -> dict | None:
        return self._data["phrases"].get(pid)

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
            p = self._data["phrases"].pop(pid, None)
            if p is None:
                return False
            if p.get("file"):
                (paths.SOUNDS_DIR / p["file"]).unlink(missing_ok=True)
            self._save()
            return True
