"""Ende-zu-Ende-Test mit echten Modellen (läuft in der CI unter Windows und Linux auf der CPU).

1. Referenz-Clip (Beispiel aus dem Qwen-Repo) als Stimme anlegen
2. Satz mit Qwen3-TTS 0.6B vertonen
3. Referenz + Vertonung + andere Stimme als "Discord-Aufnahme" auswerten
   (VAD, Sprecher-Merkmale, Clustering, Whisper, Emotion)

    python scripts/smoke_test.py            # nur Importe prüfen
    python scripts/smoke_test.py --models   # zusätzlich echte Modelle
"""

from __future__ import annotations

import argparse
import importlib
import io
import json
import sys
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import voicebook.paths  # noqa: E402,F401  (Cache-Ordner setzen, bevor torch/transformers laden)

REF_URL = "https://qianwen-res.oss-cn-beijing.aliyuncs.com/Qwen3-TTS-Repo/clone.wav"
REF_TEXT = "Okay. Yeah. I resent you. I love you. I respect you. But you know what? You blew it! And thanks to you."


LINUX = sys.platform.startswith("linux")
PLATFORM_MODULES = (["Xlib", "voicebook.linux.pulse", "voicebook.playback.hotkeys_linux"] if LINUX
                    else ["proctap", "sounddevice", "voicebook.playback.hotkeys_win"])


def check_imports() -> None:
    for mod in ["torch", "torchaudio", "transformers", "qwen_tts", "silero_vad", "demucs.apply", "demucs.pretrained", "voicebook.audio.separate", "voicebook.audio.degrade", "sklearn",
                "scipy", "soundfile", "fastapi", "voicebook.server", "voicebook.analysis.pipeline",
                "voicebook.playback.router", *PLATFORM_MODULES]:
        importlib.import_module(mod)
        print("import ok:", mod, flush=True)
    # Die Klasse, die der Mitschnitt wirklich benutzt, muss es geben
    from voicebook.audio.capture import Recorder

    from voicebook.audio.capture import find_discord_root_pid

    print("Discord-Suche ok:", find_discord_root_pid(), flush=True)  # None im CI, darf nur nicht abstürzen
    rec = Recorder()
    if not LINUX:
        import proctap

        assert getattr(proctap, "ProcessAudioCapture", None) or getattr(proctap, "ProcTap", None), "proctap-Klasse fehlt"
    import os

    try:  # Echter Start auf den eigenen Prozess (CI hat evtl. kein Audiogerät, dann nur Hinweis)
        rec.start(pid=os.getpid())
        import time

        time.sleep(1)
        print("Mitschnitt-Test:", rec.status(), flush=True)
    except Exception as e:  # noqa: BLE001
        print("Mitschnitt-Start im CI nicht möglich:", e, flush=True)
        assert "import" not in str(e).lower(), f"Importfehler im Mitschnitt: {e}"
    finally:
        rec.stop()
    try:
        importlib.import_module("funasr")
        print("import ok: funasr", flush=True)
    except Exception as e:  # noqa: BLE001
        print("funasr fehlt (optional):", e, flush=True)
    from voicebook.playback.router import list_devices

    try:
        print("Audiogeräte:", json.dumps(list_devices())[:300], flush=True)
    except Exception as e:  # noqa: BLE001
        print("Audiogeräte nicht abfragbar (CI ohne Soundkarte):", e, flush=True)


def run_models() -> None:
    import numpy as np
    import soundfile as sf

    from voicebook import paths, settings
    from voicebook.analysis.pipeline import analyze_recording
    from voicebook.voices.store import Store

    paths.ensure_dirs()
    settings.save({"tts_model": "Qwen/Qwen3-TTS-12Hz-0.6B-Base", "asr_model": "openai/whisper-tiny",
                   "language": "English"})
    store = Store()

    raw = urllib.request.urlopen(REF_URL, timeout=60).read()
    ref, sr = sf.read(io.BytesIO(raw), dtype="float32", always_2d=True)
    rel = "smoke/ref.wav"
    (paths.VOICES_DIR / "smoke").mkdir(parents=True, exist_ok=True)
    sf.write(str(paths.VOICES_DIR / rel), ref, sr, subtype="FLOAT")
    voice = store.add_voice("Smoke", clips=[{"file": rel, "start": 0, "end": len(ref) / sr, "text": REF_TEXT,
                                             "emotion_auto": "angry", "emotion_score": 0.9, "emotion": None}])

    t = time.time()
    out = paths.SOUNDS_DIR / "smoke.wav"
    from voicebook.gpu_worker import RemoteBackend, get_worker

    w = get_worker()
    res = w.call("clone", "This is a short test of the voice cloning.", voice, "angry", None, out)
    print("Vertont:", res, f"{time.time() - t:.0f}s", flush=True)
    gen, gsr = sf.read(str(out), dtype="float32")
    assert gsr == res["sample_rate"] and len(gen) > gsr * 0.5, "Vertonung zu kurz"
    assert np.max(np.abs(gen)) > 0.01, "Vertonung ist still"

    # Fake-"Discord"-Aufnahme: Original, Pause, Klon, Pause, Original (48 kHz Stereo)
    from voicebook.ml import resample

    r48 = resample(ref.mean(axis=1), sr, 48000)
    g48 = resample(gen, gsr, 48000)
    pause = np.zeros(48000, dtype=np.float32)
    mono = np.concatenate([r48, pause, g48, pause, r48])
    rec = paths.RECORDINGS_DIR / "discord_smoke.wav"
    sf.write(str(rec), np.stack([mono, mono], axis=1), 48000, subtype="FLOAT")
    t = time.time()
    res = analyze_recording(rec, store, lambda p, m: print(f"  {p:4.0%} {m}", flush=True), backend=RemoteBackend(w))
    print("Auswertung:", res, f"{time.time() - t:.0f}s", flush=True)
    clips = [c for v in store.list_voices() for c in v["clips"] if c.get("recording") == rec.name]
    assert clips, "keine Clips geschnitten"
    print("Beispiel-Clip:", {k: clips[0][k] for k in ("start", "end", "text", "emotion_auto", "quality")}, flush=True)
    assert any(c["text"] for c in clips), "Whisper hat nichts erkannt"

    # Ingame: dieselbe Aufnahme mit "Spielgeräuschen" (Schüsse = Rauschstöße, Musik = Akkord)
    rng = np.random.default_rng(0)
    t_ax = np.arange(len(mono)) / 48000
    game = 0.05 * (np.sin(2 * np.pi * 110 * t_ax) + np.sin(2 * np.pi * 165 * t_ax))
    for s in np.arange(0.5, len(mono) / 48000 - 0.3, 1.3):
        a = int(s * 48000)
        game[a:a + 4800] += 0.4 * rng.standard_normal(len(game[a:a + 4800])) * np.exp(-np.arange(len(game[a:a + 4800])) / 800)
    noisy = (mono + game).astype(np.float32)
    rec2 = paths.RECORDINGS_DIR / "ingame_smoke_2026-01-01_00-00-00.wav"
    sf.write(str(rec2), np.stack([noisy, noisy], axis=1), 48000, subtype="FLOAT")
    t = time.time()
    res = analyze_recording(rec2, store, lambda p, m: print(f"  {p:4.0%} {m}", flush=True), backend=RemoteBackend(w))
    print("Ingame-Auswertung:", res, f"{time.time() - t:.0f}s", flush=True)
    sep, _ = sf.read(str(paths.separated_path(rec2.name)), dtype="float32", always_2d=True)
    game_left = float(np.mean((sep[:, 0] - mono[:len(sep)]) ** 2))
    print(f"Spielgeräusche: vorher {float(np.mean(game ** 2)):.5f}, nach Trennung Rest {game_left:.5f}", flush=True)
    assert game_left < float(np.mean(game ** 2)), "Trennung hat nichts entfernt"
    assert [c for v in store.list_voices() for c in v["clips"] if c.get("recording") == rec2.name], "keine Ingame-Clips"

    from voicebook.server import apply_voice_fx

    apply_voice_fx(out, rel, "headset")
    fx, _ = sf.read(str(out), dtype="float32")
    assert len(fx) == len(gen) and np.max(np.abs(fx)) > 0.01, "Klang-Angleichung kaputt"
    print("Klang-Angleichung ok", flush=True)
    assert w.running
    w.shutdown()
    assert not w.running, "KI-Prozess läuft nach shutdown noch"
    print("KI-Prozess beendet, GPU frei", flush=True)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--models", action="store_true")
    a = ap.parse_args()
    check_imports()
    if a.models:
        run_models()
    print("SMOKE OK")
