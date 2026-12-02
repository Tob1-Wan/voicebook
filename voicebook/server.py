"""FastAPI-Backend + statische WebUI."""

from __future__ import annotations

import platform
import re
import sys
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from . import __version__, emotions, hotkeys, paths, settings, system
from .audio import capture
from .tts.engine import engine
from .voices.store import Store

WEB_DIR = Path(__file__).parent / "web"


class VoicePatch(BaseModel):
    name: str | None = None
    status: str | None = None


class PhraseIn(BaseModel):
    text: str
    voice_id: str | None = None
    emotion: str = "neutral"


class PhrasePatch(BaseModel):
    text: str | None = None
    voice_id: str | None = None
    emotion: str | None = None
    hotkey: str | None = None  # "" oder null entfernt die Kombi


class ClipPatch(BaseModel):
    emotion: str | None = None  # null = automatische Erkennung verwenden


class EmotionIn(BaseModel):
    label: str
    emoji: str | None = None
    fallback: str = "neutral"


def create_app(store: Store | None = None) -> FastAPI:
    paths.ensure_dirs()
    db = store or Store()

    def cat() -> dict[str, dict]:
        return emotions.catalog(db.custom_emotions())

    def _check_emotion(e: str | None) -> None:
        if e is not None and e not in cat():
            raise HTTPException(400, f"Unbekannte Emotion: {e}")
    app = FastAPI(title="Voicebook", version=__version__)

    # --- Status --------------------------------------------------------
    @app.get("/api/status")
    def status():
        gpu = system.gpu_info()
        return {
            "version": __version__,
            "python": sys.version.split()[0],
            "os": platform.platform(),
            "gpu": gpu,
            "tts": {"model": engine.model_id, "loaded": engine.loaded},
            "capture": {"supported": capture.is_supported(), "discord_pids": capture.find_discord_pids()},
            "data_dir": str(paths.DATA_DIR),
        }

    @app.get("/api/emotions")
    def list_emotions():
        return list(cat().values())

    @app.post("/api/emotions")
    def add_emotion(e: EmotionIn):
        label = e.label.strip()
        if not label:
            raise HTTPException(400, "Name fehlt")
        if any(x["label"].lower() == label.lower() for x in cat().values()):
            raise HTTPException(409, f"Emotion '{label}' gibt es schon")
        base = cat().get(e.fallback)
        if base is None or not base["auto"]:
            raise HTTPException(400, "Ersatz muss eine Grund-Emotion sein")
        eid = "c_" + re.sub(r"[^a-z0-9]+", "_", label.lower()).strip("_")[:24] or "c_emotion"
        db.add_emotion(eid, label, (e.emoji or "").strip() or None, e.fallback)
        return cat()[eid]

    @app.delete("/api/emotions/{eid}")
    def delete_emotion(eid: str):
        if not db.delete_emotion(eid):
            raise HTTPException(404, "Nur selbst angelegte Emotionen lassen sich löschen")
        return {"ok": True}

    @app.post("/api/hotkeys/check")
    def check_hotkey(data: dict):
        try:
            combo = hotkeys.normalize(data.get("hotkey", ""))
        except hotkeys.HotkeyError as e:
            raise HTTPException(400, str(e)) from e
        used = db.phrase_with_hotkey(combo)
        return {"hotkey": combo, "used_by": used["id"] if used else None}

    @app.get("/api/settings")
    def get_settings():
        return settings.load()

    @app.put("/api/settings")
    def put_settings(data: dict):
        return settings.save(data)

    # --- Stimmen -------------------------------------------------------
    def _voice_out(v: dict) -> dict:
        return {**v, "emotions": emotions.summary(v["clips"]),
                "clips": [{**c, "emotion_effective": emotions.clip_emotion(c)} for c in v["clips"]]}

    @app.get("/api/voices")
    def list_voices():
        return [_voice_out(v) for v in db.list_voices()]

    @app.patch("/api/voices/{vid}/clips/{idx}")
    def patch_clip(vid: str, idx: int, patch: ClipPatch):
        _check_emotion(patch.emotion)
        v = db.set_clip_emotion(vid, idx, patch.emotion)
        if v is None:
            raise HTTPException(404, "Clip nicht gefunden")
        return _voice_out(v)

    @app.get("/api/voices/{vid}/clips/{idx}/audio")
    def clip_audio(vid: str, idx: int):
        v = db.get_voice(vid)
        if v is None or not 0 <= idx < len(v["clips"]):
            raise HTTPException(404, "Clip nicht gefunden")
        f = paths.VOICES_DIR / v["clips"][idx]["file"]
        if not f.exists():
            raise HTTPException(404, "Audiodatei fehlt")
        return FileResponse(f, media_type="audio/wav")

    @app.patch("/api/voices/{vid}")
    def patch_voice(vid: str, patch: VoicePatch):
        if patch.status not in (None, "detected", "confirmed"):
            raise HTTPException(400, "status muss detected oder confirmed sein")
        v = db.update_voice(vid, **patch.model_dump())
        if v is None:
            raise HTTPException(404, "Stimme nicht gefunden")
        return _voice_out(v)

    @app.delete("/api/voices/{vid}")
    def delete_voice(vid: str):
        if not db.delete_voice(vid):
            raise HTTPException(404, "Stimme nicht gefunden")
        return {"ok": True}

    @app.post("/api/voices/demo")
    def demo_voice():
        """Legt eine Platzhalter-Stimme an, um die UI ohne Aufnahme zu testen."""
        demo = [("neutral", 0.8, 6), ("neutral", 0.7, 9), ("happy", 0.9, 5), ("angry", 0.6, 4)]
        clips = [{"file": "demo.wav", "start": 0.0, "end": float(d), "text": "Demo",
                  "emotion_auto": e, "emotion_score": sc, "emotion": None} for e, sc, d in demo]
        return _voice_out(db.add_voice(clips=clips))

    # --- Sätze ---------------------------------------------------------
    @app.get("/api/phrases")
    def list_phrases():
        return db.list_phrases()

    @app.post("/api/phrases")
    def add_phrase(p: PhraseIn):
        if not p.text.strip():
            raise HTTPException(400, "Text fehlt")
        _check_emotion(p.emotion)
        return db.add_phrase(p.text.strip(), p.voice_id, p.emotion)

    @app.patch("/api/phrases/{pid}")
    def patch_phrase(pid: str, patch: PhrasePatch):
        fields = patch.model_dump(exclude_unset=True)
        _check_emotion(fields.get("emotion"))
        if "hotkey" in fields:
            if fields["hotkey"]:
                try:
                    fields["hotkey"] = hotkeys.normalize(fields["hotkey"])
                except hotkeys.HotkeyError as e:
                    raise HTTPException(400, str(e)) from e
                other = db.phrase_with_hotkey(fields["hotkey"])
                if other and other["id"] != pid:
                    raise HTTPException(409, f"{fields['hotkey']} ist schon belegt: \"{other['text']}\"")
            else:
                fields["hotkey"] = None
        p = db.update_phrase(pid, **fields)
        if p is None:
            raise HTTPException(404, "Satz nicht gefunden")
        return p

    @app.delete("/api/phrases/{pid}")
    def delete_phrase(pid: str):
        if not db.delete_phrase(pid):
            raise HTTPException(404, "Satz nicht gefunden")
        return {"ok": True}

    # --- Platzhalter für Schritt 2-4 -----------------------------------
    @app.post("/api/capture/start")
    def capture_start():
        raise HTTPException(501, "Discord-Mitschnitt kommt in Schritt 2.")

    @app.get("/api/phrases/{pid}/reference")
    def phrase_reference(pid: str):
        """Welcher Clip würde für diesen Satz (Stimme + Emotion) als Vorlage dienen?"""
        p = next((x for x in db.list_phrases() if x["id"] == pid), None)
        if p is None:
            raise HTTPException(404, "Satz nicht gefunden")
        v = db.get_voice(p["voice_id"]) if p["voice_id"] else None
        if v is None:
            return {"clip_index": None, "exact": False}
        clip, exact = emotions.pick_reference(v["clips"], p.get("emotion"), cat())
        return {"clip_index": v["clips"].index(clip) if clip else None, "exact": exact,
                "emotion": emotions.clip_emotion(clip) if clip else None}

    @app.post("/api/phrases/{pid}/render")
    def render_phrase(pid: str):
        raise HTTPException(501, "Vertonen kommt in Schritt 3.")

    @app.post("/api/phrases/{pid}/play")
    def play_phrase(pid: str):
        raise HTTPException(501, "Abspielen in Discord kommt in Schritt 4.")

    # --- WebUI ---------------------------------------------------------
    @app.get("/")
    def index():
        return FileResponse(WEB_DIR / "index.html")

    app.mount("/static", StaticFiles(directory=WEB_DIR), name="static")
    return app
