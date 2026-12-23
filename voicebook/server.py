"""FastAPI-Backend + statische WebUI."""

from __future__ import annotations

import logging
import platform
import re
import sys
import time
from contextlib import asynccontextmanager
from pathlib import Path, PureWindowsPath

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from . import __version__, emotions, hotkeys, paths, settings, system
from .audio import capture, degrade
from .eta import RenderTimes
from .jobs import JobManager
from .tts.engine import engine
from .voices.store import Store, prune_empty_voice_dirs

log = logging.getLogger(__name__)
WEB_DIR = Path(__file__).parent / "web"


class VoicePatch(BaseModel):
    name: str | None = None
    status: str | None = None


class MergeIn(BaseModel):
    source: str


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


def _default_analyzer(path: Path, store: Store, progress, n_speakers: int | None = None):
    from .analysis.pipeline import analyze_recording  # noqa: PLC0415
    from .gpu_worker import RemoteBackend, get_worker  # noqa: PLC0415

    w = get_worker()
    if not w.running:
        progress(0.01, "Starte KI (lädt Modelle auf die GPU)")
    return analyze_recording(path, store, progress, backend=RemoteBackend(w), n_speakers=n_speakers)


def _default_renderer(phrase: dict, voice: dict, cat: dict, out: Path, progress):
    from .gpu_worker import get_worker  # noqa: PLC0415

    w = get_worker()
    progress(0.1, "Starte KI und lade Modell" if not w.running else "Vertone")
    res = w.call("clone", phrase["text"], voice, phrase.get("emotion") or "neutral", cat, out)
    res["message"] = f"{res['seconds']} s vertont"
    return res


def voice_source(v: dict) -> str:
    """Woher die Clips einer Stimme stammen: discord, ingame oder mixed."""
    kinds = {"ingame" if capture.is_ingame_recording(c.get("recording") or "") else "discord" for c in v["clips"]}
    return kinds.pop() if len(kinds) == 1 else ("mixed" if kinds else "discord")


def fx_mode(voice: dict) -> str:
    """Welche Klang-Angleichung nach dem Vertonen: Einstellung, bei "auto" nur für Ingame-Stimmen."""
    m = settings.load().get("voice_fx") or "auto"
    if m == "auto":
        return "match" if voice_source(voice) != "discord" else "off"
    return m if m in degrade.MODES else "off"


def apply_voice_fx(out: Path, ref_file: str | None, mode: str) -> bool:
    """Gleicht eine fertige Vertonung an den Referenz-Clip an (überschreibt die Datei)."""
    import soundfile as sf  # noqa: PLC0415

    if mode == "off":
        return False
    gen, sr = sf.read(str(out), dtype="float32")
    ref, ref_sr = None, None
    if ref_file and (paths.VOICES_DIR / ref_file).exists():
        ref, ref_sr = sf.read(str(paths.VOICES_DIR / ref_file), dtype="float32", always_2d=True)
    y = degrade.apply(gen if gen.ndim == 1 else gen.mean(axis=1), sr, ref, ref_sr, mode)
    sf.write(str(out), y, sr, subtype="FLOAT")
    return True


def _worker_status() -> dict:
    from . import gpu_worker  # noqa: PLC0415

    return gpu_worker._worker.status() if gpu_worker._worker else {"running": False, "busy": False, "unload_in_s": None}


def _default_router():
    from .playback.router import router  # noqa: PLC0415

    return router


def _default_hotkeys(cb):
    if sys.platform.startswith("linux"):
        from .playback.hotkeys_linux import HotkeyListener  # noqa: PLC0415
    else:
        from .playback.hotkeys_win import HotkeyListener  # noqa: PLC0415

    return HotkeyListener(cb)


def create_app(store: Store | None = None, recorder: capture.Recorder | None = None, jobs: JobManager | None = None,
               analyzer=_default_analyzer, renderer=_default_renderer, router_factory=_default_router,
               hotkey_factory=_default_hotkeys, autostart: bool = True,
               render_times: RenderTimes | None = None) -> FastAPI:
    paths.ensure_dirs()
    db = store or Store()
    if (n := prune_empty_voice_dirs()):
        log.info("%d leere Stimmen-Ordner entfernt", n)
    rec = recorder or capture.Recorder()
    jm = jobs or JobManager()
    times = render_times or RenderTimes()
    state: dict = {"router": None, "hotkeys": None}

    def router():
        if state["router"] is None:
            state["router"] = router_factory()
        return state["router"]

    def cat() -> dict[str, dict]:
        return emotions.catalog(db.custom_emotions())

    def _check_emotion(e: str | None) -> None:
        if e is not None and e not in cat():
            raise HTTPException(400, f"Unbekannte Emotion: {e}")

    # --- Tastenkombis -> Abspielen ---------------------------------------
    def play_phrase_now(p: dict) -> bool:
        if not p.get("file"):
            raise HTTPException(409, "Satz ist noch nicht vertont")
        r = router()
        if not r.running:
            r.start()
        return r.toggle(p["id"], paths.SOUNDS_DIR / p["file"])

    def on_hotkey(combo: str) -> None:
        if combo == settings.load().get("stop_hotkey"):
            router().stop_all()
            return
        p = db.phrase_with_hotkey(combo)
        if p and p.get("file"):
            play_phrase_now(p)

    def reload_hotkeys() -> None:
        if state["hotkeys"] is None:
            state["hotkeys"] = hotkey_factory(on_hotkey)
        combos = [p["hotkey"] for p in db.list_phrases() if p.get("hotkey")]
        if settings.load().get("stop_hotkey"):
            combos.append(settings.load()["stop_hotkey"])
        state["hotkeys"].set_combos(combos)

    @asynccontextmanager
    async def lifespan(_app):
        if autostart:
            try:
                reload_hotkeys()
            except Exception as e:  # noqa: BLE001
                log.warning("Tastenkombis nicht aktiv: %s", e)
            if settings.load()["router_autostart"] and capture.is_supported():
                try:
                    router().start()
                except Exception as e:  # noqa: BLE001
                    log.warning("Ausgabe nicht gestartet: %s", e)
        yield
        rec.stop()
        if state["router"] is not None:
            state["router"].stop()
        if state["hotkeys"] is not None:
            state["hotkeys"].stop()
        from . import gpu_worker  # noqa: PLC0415

        if gpu_worker._worker:
            gpu_worker._worker.shutdown()

    app = FastAPI(title="Voicebook", version=__version__, lifespan=lifespan)

    @app.exception_handler(Exception)
    async def unexpected_error(_request, exc: Exception):
        # Statt "Internal Server Error" die echte Ursache zeigen; Details stehen in data/voicebook.log
        log.exception("Unerwarteter Fehler")
        return JSONResponse(status_code=500, content={"detail": f"{type(exc).__name__}: {exc}"})

    # --- Status --------------------------------------------------------
    @app.get("/api/status")
    def status():
        r = state["router"]
        hk = state["hotkeys"]
        return {
            "version": __version__,
            "python": sys.version.split()[0],
            "os": platform.platform(),
            "platform": "linux" if sys.platform.startswith("linux") else "windows",
            "gpu": system.gpu_info(),
            "tts": {"model": engine.model_id},
            "ki": _worker_status(),
            "mode": settings.load().get("mode", "discord"),
            "capture": {"supported": capture.is_supported(), **rec.status()},
            "router": r.status() if r else {"running": False, "error": None},
            "hotkeys": {"registered": getattr(hk, "registered", {}),
                        "supported": bool(hk and hk.supported()),
                        "note": getattr(hk, "note", None)},
            "data_dir": str(paths.DATA_DIR),
        }

    @app.get("/api/settings")
    def get_settings():
        return settings.load()

    @app.put("/api/settings")
    def put_settings(data: dict):
        if data.get("mode") not in (None, "discord", "ingame"):
            raise HTTPException(400, "mode muss discord oder ingame sein")
        if data.get("voice_fx") not in (None, "auto", *degrade.MODES):
            raise HTTPException(400, "Unbekannte Klang-Einstellung")
        if data.get("game_process"):
            data["game_process"] = PureWindowsPath(str(data["game_process"]).strip()).name
        if data.get("stop_hotkey"):
            try:
                data["stop_hotkey"] = hotkeys.normalize(data["stop_hotkey"])
            except hotkeys.HotkeyError as e:
                raise HTTPException(400, str(e)) from e
            if db.phrase_with_hotkey(data["stop_hotkey"]):
                raise HTTPException(409, "Diese Kombi ist schon einem Satz zugewiesen")
        old = settings.load()
        new = settings.save(data)
        if state["hotkeys"] is not None and old.get("stop_hotkey") != new.get("stop_hotkey"):
            reload_hotkeys()
        audio_keys = ("mic_device", "output_device", "monitor_device", "mic_gain", "clip_gain", "monitor_gain",
                      "mode", "ingame_output_device")
        r = state["router"]
        if r is not None and r.running and any(old[k] != new[k] for k in audio_keys):
            r.stop()
            try:
                r.start()
            except Exception as e:  # noqa: BLE001
                log.warning("Neustart der Ausgabe fehlgeschlagen: %s", e)
        return new

    # --- Emotionen -----------------------------------------------------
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
        eid = "c_" + (re.sub(r"[^a-z0-9]+", "_", label.lower()).strip("_")[:24] or "emotion")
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

    # --- Mitschnitt (Discord oder Spiel) --------------------------------
    @app.get("/api/capture")
    def capture_status():
        cfg = settings.load()
        game = cfg.get("game_process")
        return {"supported": capture.is_supported(), "problem": capture.problem(),
                "discord_pids": capture.find_discord_pids(),
                "game": game, "game_pids": capture.find_pids(game) if game else [],
                **rec.status(), "mode": rec.mode if rec.running else cfg.get("mode", "discord")}

    @app.get("/api/capture/apps")
    def capture_apps():
        """Programme mit Ton (für die Spiel-Auswahl im Ingame-Modus)."""
        return capture.list_audio_apps()

    @app.post("/api/capture/start")
    def capture_start():
        cfg = settings.load()
        try:
            return rec.start(mode=cfg.get("mode", "discord"), game=cfg.get("game_process"))
        except capture.CaptureError as e:
            log.exception("Mitschnitt-Start fehlgeschlagen")
            raise HTTPException(409, str(e)) from e

    @app.post("/api/capture/stop")
    def capture_stop():
        path = rec.stop()
        job = None
        if path is not None and settings.load()["auto_analyze"]:
            job = _analyze(path)
        return {**rec.status(), "saved": path.name if path else None, "job": job}

    # --- Aufnahmen -----------------------------------------------------
    def _rec_path(name: str) -> Path:
        if Path(name).name != name or not name.endswith(".wav"):
            raise HTTPException(400, "Ungültiger Dateiname")
        p = paths.RECORDINGS_DIR / name
        if not p.exists():
            raise HTTPException(404, "Aufnahme nicht gefunden")
        return p

    def _analyze(path: Path, n_speakers: int | None = None) -> dict:
        busy = next((j for j in jm.list() if j["kind"] == "analyze" and j["ref"] == path.name
                     and j["status"] in ("queued", "running")), None)
        if busy:  # läuft schon, nicht doppelt auswerten
            return busy
        return jm.submit("analyze", f"Auswerten: {path.name}",
                         lambda progress: analyzer(path, db, progress, **({"n_speakers": n_speakers} if n_speakers else {})),
                         ref=path.name)

    @app.get("/api/recordings")
    def list_recordings():
        import soundfile as sf  # noqa: PLC0415

        out = []
        used = {c.get("recording") for v in db.list_voices() for c in v["clips"]}
        for p in sorted(paths.RECORDINGS_DIR.glob("*.wav"), reverse=True):
            if rec.running and rec.path == p:
                continue
            try:
                seconds = round(sf.info(str(p)).duration, 1)
            except Exception:  # noqa: BLE001
                seconds = None
            out.append({"name": p.name, "seconds": seconds, "mb": round(p.stat().st_size / 1e6, 1),
                        "analyzed": p.name in used, "ingame": capture.is_ingame_recording(p.name),
                        "separated": paths.separated_path(p.name).exists()})
        return out

    @app.post("/api/recordings/{name}/analyze")
    def analyze(name: str, data: dict | None = None):
        n = (data or {}).get("n_speakers")
        if n is not None and not (isinstance(n, int) and 1 <= n <= 20):
            raise HTTPException(400, "Anzahl Sprecher muss 1 bis 20 sein")
        return _analyze(_rec_path(name), n)

    @app.get("/api/recordings/{name}/audio")
    def recording_audio(name: str):
        return FileResponse(_rec_path(name), media_type="audio/wav")

    @app.get("/api/recordings/{name}/voices_audio")
    def recording_voices_audio(name: str):
        """Ingame: Stimmen-Spur nach dem Entfernen der Spielgeräusche (zum Probehören)."""
        _rec_path(name)
        sep = paths.separated_path(name)
        if not sep.exists():
            raise HTTPException(404, "Noch nicht ausgewertet")
        return FileResponse(sep, media_type="audio/wav")

    @app.delete("/api/recordings/{name}")
    def delete_recording(name: str):
        _rec_path(name).unlink()
        paths.separated_path(name).unlink(missing_ok=True)
        return {"ok": True}

    # --- KI-Prozess -----------------------------------------------------
    @app.get("/api/ki")
    def ki_status():
        return _worker_status()

    @app.post("/api/ki/unload")
    def ki_unload():
        from . import gpu_worker  # noqa: PLC0415

        if any(j["status"] in ("queued", "running") for j in jm.list()):
            raise HTTPException(409, "Es läuft noch eine Auswertung oder Vertonung")
        if gpu_worker._worker:
            gpu_worker._worker.shutdown()
        return _worker_status()

    # --- Jobs ----------------------------------------------------------
    ANALYZE_GUESS = 60.0  # Sekunden, solange eine Auswertung noch keinen Fortschritt meldet

    @app.get("/api/jobs")
    def list_jobs():
        """Aufgaben mit Schätzung: estimate_s (Gesamtdauer), elapsed_s, wait_s (bis zum Start)."""
        now = time.time()
        model = settings.load().get("tts_model")
        ki_on = _worker_status()["running"]
        out = [{**j, "meta": dict(j["meta"])} for j in jm.list()]
        ahead = 0.0  # geschätzte Restzeit aller Aufgaben davor
        for j in sorted((j for j in out if j["status"] in ("queued", "running")), key=lambda j: j["created"]):
            running = j["status"] == "running"
            j["elapsed_s"] = round(now - j["started"], 1) if running and j["started"] else 0.0
            if j["kind"] == "render":
                cold = j["meta"].get("cold") if running else (not ki_on and ahead == 0)
                j["estimate_s"] = times.estimate(j["meta"].get("chars", 0), bool(cold), model)
            elif running and j["progress"] >= 0.05:
                j["estimate_s"] = round(j["elapsed_s"] / j["progress"], 1)
            else:
                j["estimate_s"] = ANALYZE_GUESS
            j["wait_s"] = 0.0 if running else round(ahead, 1)
            ahead += max(1.0, j["estimate_s"] - j["elapsed_s"])
        return out

    # --- Stimmen -------------------------------------------------------
    def _voice_out(v: dict) -> dict:
        clips = [{**c, "emotion_effective": emotions.clip_emotion(c)} for c in v["clips"]]
        return {**{k: val for k, val in v.items() if k != "embedding"}, "emotions": emotions.summary(v["clips"]),
                "clips": clips, "source": voice_source(v)}

    @app.get("/api/voices")
    def list_voices():
        return [_voice_out(v) for v in db.list_voices()]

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

    @app.post("/api/voices/{vid}/merge")
    def merge_voice(vid: str, m: MergeIn):
        v = db.merge_voices(vid, m.source)
        if v is None:
            raise HTTPException(404, "Stimme nicht gefunden")
        return _voice_out(v)

    @app.patch("/api/voices/{vid}/clips/{idx}")
    def patch_clip(vid: str, idx: int, patch: ClipPatch):
        _check_emotion(patch.emotion)
        v = db.set_clip_emotion(vid, idx, patch.emotion)
        if v is None:
            raise HTTPException(404, "Clip nicht gefunden")
        return _voice_out(v)

    @app.delete("/api/voices/{vid}/clips/{idx}")
    def delete_clip(vid: str, idx: int):
        v = db.delete_clip(vid, idx)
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
                if fields["hotkey"] == settings.load().get("stop_hotkey"):
                    raise HTTPException(409, f"{fields['hotkey']} ist die Stopp-Kombi")
            else:
                fields["hotkey"] = None
        # Text/Stimme/Emotion geändert -> alte Vertonung passt nicht mehr
        before = db.get_phrase(pid)
        if before and any(k in fields and fields[k] != before.get(k) for k in ("text", "voice_id", "emotion")):
            fields["stale"] = True
        p = db.update_phrase(pid, **fields)
        if p is None:
            raise HTTPException(404, "Satz nicht gefunden")
        if "hotkey" in fields and state["hotkeys"] is not None:
            reload_hotkeys()
        return p

    @app.delete("/api/phrases/{pid}")
    def delete_phrase(pid: str):
        if not db.delete_phrase(pid):
            raise HTTPException(404, "Satz nicht gefunden")
        if state["hotkeys"] is not None:
            reload_hotkeys()
        return {"ok": True}

    @app.get("/api/phrases/{pid}/reference")
    def phrase_reference(pid: str):
        """Welcher Clip würde für diesen Satz (Stimme + Emotion) als Vorlage dienen?"""
        p = db.get_phrase(pid)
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
        p = db.get_phrase(pid)
        if p is None:
            raise HTTPException(404, "Satz nicht gefunden")
        v = db.get_voice(p["voice_id"]) if p.get("voice_id") else None
        if v is None:
            raise HTTPException(400, "Bitte zuerst eine Stimme wählen")
        if not v["clips"]:
            raise HTTPException(400, "Diese Stimme hat noch keine Clips")
        snapshot = dict(p)
        meta = {"chars": len(p["text"])}

        def run(progress):
            name = f"{pid}.wav"
            meta["cold"] = cold = not _worker_status()["running"]
            t0 = time.perf_counter()
            res = renderer(snapshot, v, cat(), paths.SOUNDS_DIR / name, progress)
            times.record(meta["chars"], time.perf_counter() - t0, cold, settings.load().get("tts_model"))
            fx = fx_mode(v)
            if fx != "off" and (paths.SOUNDS_DIR / name).exists():
                try:
                    apply_voice_fx(paths.SOUNDS_DIR / name, res.get("reference"), fx)
                    res["fx"] = fx
                    res["message"] = f"{res.get('message', 'vertont')}, Klang an Vorlage angeglichen"
                except Exception as e:  # noqa: BLE001
                    log.warning("Klang-Angleichung fehlgeschlagen: %s", e)
            db.update_phrase(pid, file=name, stale=False, rendered=res)
            if state["router"] is not None:
                state["router"]._cache.pop(str(paths.SOUNDS_DIR / name), None)
            return res

        return jm.submit("render", f"Vertonen: {p['text'][:40]}", run, ref=pid, meta=meta)

    @app.get("/api/phrases/{pid}/audio")
    def phrase_audio(pid: str):
        p = db.get_phrase(pid)
        if p is None or not p.get("file") or not (paths.SOUNDS_DIR / p["file"]).exists():
            raise HTTPException(404, "Noch nicht vertont")
        return FileResponse(paths.SOUNDS_DIR / p["file"], media_type="audio/wav")

    @app.post("/api/phrases/{pid}/play")
    def play_phrase(pid: str):
        p = db.get_phrase(pid)
        if p is None:
            raise HTTPException(404, "Satz nicht gefunden")
        try:
            return {"playing": play_phrase_now(p)}
        except RuntimeError as e:
            raise HTTPException(409, str(e)) from e

    # --- Audio-Ausgabe -------------------------------------------------
    @app.get("/api/audio/devices")
    def audio_devices():
        try:
            from .playback.router import list_devices  # noqa: PLC0415

            return list_devices()
        except Exception as e:  # noqa: BLE001
            raise HTTPException(503, f"Audiogeräte nicht verfügbar: {e}") from e

    @app.post("/api/audio/start")
    def audio_start():
        try:
            return router().start()
        except Exception as e:  # noqa: BLE001
            raise HTTPException(409, str(e)) from e

    @app.post("/api/audio/stop")
    def audio_stop():
        router().stop()
        return router().status()

    @app.post("/api/audio/stop_clips")
    def audio_stop_clips():
        router().stop_all()
        return {"ok": True}

    # --- WebUI ---------------------------------------------------------
    @app.get("/")
    def index():
        return FileResponse(WEB_DIR / "index.html")

    app.mount("/static", StaticFiles(directory=WEB_DIR), name="static")
    return app
