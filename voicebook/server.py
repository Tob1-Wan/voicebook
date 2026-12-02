"""FastAPI-Backend + statische WebUI."""

from __future__ import annotations

import platform
import sys
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from . import __version__, paths, settings, system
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


class PhrasePatch(BaseModel):
    text: str | None = None
    voice_id: str | None = None
    hotkey: str | None = None


def create_app(store: Store | None = None) -> FastAPI:
    paths.ensure_dirs()
    db = store or Store()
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

    @app.get("/api/settings")
    def get_settings():
        return settings.load()

    @app.put("/api/settings")
    def put_settings(data: dict):
        return settings.save(data)

    # --- Stimmen -------------------------------------------------------
    @app.get("/api/voices")
    def list_voices():
        return db.list_voices()

    @app.patch("/api/voices/{vid}")
    def patch_voice(vid: str, patch: VoicePatch):
        if patch.status not in (None, "detected", "confirmed"):
            raise HTTPException(400, "status muss detected oder confirmed sein")
        v = db.update_voice(vid, **patch.model_dump())
        if v is None:
            raise HTTPException(404, "Stimme nicht gefunden")
        return v

    @app.delete("/api/voices/{vid}")
    def delete_voice(vid: str):
        if not db.delete_voice(vid):
            raise HTTPException(404, "Stimme nicht gefunden")
        return {"ok": True}

    @app.post("/api/voices/demo")
    def demo_voice():
        """Legt eine Platzhalter-Stimme an, um die UI ohne Aufnahme zu testen."""
        return db.add_voice()

    # --- Sätze ---------------------------------------------------------
    @app.get("/api/phrases")
    def list_phrases():
        return db.list_phrases()

    @app.post("/api/phrases")
    def add_phrase(p: PhraseIn):
        if not p.text.strip():
            raise HTTPException(400, "Text fehlt")
        return db.add_phrase(p.text.strip(), p.voice_id)

    @app.patch("/api/phrases/{pid}")
    def patch_phrase(pid: str, patch: PhrasePatch):
        p = db.update_phrase(pid, **patch.model_dump(exclude_unset=True))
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
