"""Auswertung einer Aufnahme: Stimmen finden, Clips schneiden, transkribieren,
Emotion erkennen. Discord: Clips kommen unbearbeitet aus dem Original. Ingame:
zuerst werden die Spielgeräusche entfernt (Demucs), geschnitten wird dann aus
der Stimmen-Spur."""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Callable

import numpy as np
import soundfile as sf

from .. import ml, paths, settings
from ..audio import capture, policy
from ..voices.store import Store
from . import diarize

log = logging.getLogger(__name__)
Progress = Callable[[float, str], None]


def analyze_recording(path: Path, store: Store, progress: Progress = lambda p, m: None, backend=ml,
                      n_speakers: int | None = None) -> dict:
    cfg = settings.load()
    threshold = float(cfg["speaker_threshold"])
    max_clips = int(cfg["max_clips_per_voice"])

    source = path
    if capture.is_ingame_recording(path.name) and cfg.get("separate_game_audio", True):
        sep = paths.separated_path(path.name)
        if not sep.exists() or sep.stat().st_mtime < path.stat().st_mtime:
            progress(0.02, "Entferne Spielgeräusche (dauert etwa 1/10 der Aufnahmelänge)")
            backend.separate_voices(path, sep)
        source = sep

    progress(0.04, "Lade Aufnahme")
    raw, sr = sf.read(str(source), dtype="float32", always_2d=True)
    mono = ml.to_mono(raw)
    a16 = backend.resample(mono, sr, 16000)

    progress(0.08, "Suche Sprache")
    segments = backend.speech_segments(a16)
    windows = diarize.make_windows(segments)
    if not windows:
        return {"voices": 0, "clips": 0, "message": "Keine Sprache gefunden"}

    progress(0.15, f"Sprecher-Merkmale für {len(windows)} Abschnitte")
    embs = []
    for i, w in enumerate(windows):
        embs.append(backend.speaker_embedding(a16[int(w.start * 16000):int(w.end * 16000)]))
        if i % 20 == 0:
            progress(0.15 + 0.35 * i / len(windows), f"Sprecher-Merkmale {i}/{len(windows)}")
    embs = np.stack(embs)

    progress(0.5, "Trenne Stimmen")
    labels = diarize.cluster(embs, threshold, n_speakers=n_speakers)
    cents = diarize.centroids(embs, labels)
    counts = np.bincount(labels)
    # Alte Clips dieser Aufnahme zuerst entfernen (erneutes Auswerten). Dabei können
    # Stimmen verschwinden, deshalb erst danach mit bekannten Stimmen abgleichen.
    store.remove_recording_clips(path.name)
    # Nur Stimmen aus demselben Merkmal-Modell vergleichen (alte Qwen-Merkmale passen nicht)
    existing = {v["id"]: np.asarray(v["embedding"], dtype=np.float32)
                for v in store.list_voices()
                if v.get("embedding") and v.get("embedding_model") == ml.EMBEDDING_MODEL}
    mapping = diarize.match_existing(cents, existing, threshold)

    # Kandidaten-Clips je Sprecher, nach Passgenauigkeit sortiert
    turns = diarize.build_turns(windows, labels)
    unit = diarize.normalize(embs)
    candidates: dict[int, list[tuple[float, float, float]]] = {}
    for t in turns:
        q = float(np.mean(unit[t.windows] @ cents[t.label]))
        for a, b in diarize.split_turn(t.start, t.end):
            candidates.setdefault(t.label, []).append((q, a, b))

    diag = {
        "speech_s": round(sum(b - a for a, b in segments), 1),
        "windows": len(windows),
        "speakers_found": int(len(counts)),
        "windows_per_speaker": [int(c) for c in counts],
        "clips_per_speaker": [len(candidates.get(lab, [])) for lab in range(len(counts))],
        "threshold": threshold, "n_speakers": n_speakers,
    }
    log.info("Auswertung %s: %s", path.name, diag)

    jobs = [(lab, c) for lab, cl in candidates.items() for c in sorted(cl, reverse=True)[:max_clips]]
    voice_ids: dict[int, str] = {}
    n_clips = 0
    for k, (lab, (q, a, b)) in enumerate(jobs):
        progress(0.55 + 0.43 * k / max(1, len(jobs)), f"Clip {k + 1}/{len(jobs)}: Text und Emotion")
        if lab not in voice_ids:
            vid = mapping.get(lab)
            if vid is not None and store.get_voice(vid) is None:  # inzwischen gelöscht
                vid = None
            if vid is None:
                vid = store.add_voice(embedding=cents[lab].tolist(), embedding_n=int(counts[lab]))["id"]
                store.update_voice(vid, embedding_model=ml.EMBEDDING_MODEL)
            else:
                store.merge_embedding(vid, cents[lab].tolist(), int(counts[lab]))
            voice_ids[lab] = vid
        vid = voice_ids[lab]
        seg = policy.cut_raw(raw, sr, a, b)
        rel = f"{vid}/{path.stem}_{a:08.2f}.wav"
        policy.save_raw(paths.VOICES_DIR / rel, seg, sr)
        seg16 = a16[int(a * 16000):int(b * 16000)]
        try:
            text = backend.transcribe(seg16)
        except Exception as e:  # noqa: BLE001
            log.warning("Transkription fehlgeschlagen: %s", e)
            text = ""
        try:
            emo, score = backend.classify_emotion(seg16)
        except Exception as e:  # noqa: BLE001  (z. B. funasr nicht installiert)
            log.info("Emotionserkennung nicht verfügbar: %s", e)
            emo, score = None, None
        store.add_clip(vid, {"file": rel, "recording": path.name, "start": round(a, 2), "end": round(b, 2),
                             "text": text, "quality": round(q, 3), "emotion_auto": emo,
                             "emotion_score": score, "emotion": None})
        n_clips += 1

    if hasattr(backend, "release_analysis_models"):
        backend.release_analysis_models()  # Whisper/emotion2vec raus, der KI-Prozess endet danach ganz
    progress(1.0, "Fertig")
    lost = diag["speakers_found"] - len(voice_ids)
    msg = f"{diag['speakers_found']} Sprecher erkannt, {len(voice_ids)} mit Clips ({n_clips} Clips)"
    if lost:
        msg += f", {lost} ohne brauchbaren Clip"
    return {"voices": len(voice_ids), "new_voices": len([1 for lab in voice_ids if lab not in mapping]),
            "clips": n_clips, "diagnostics": diag, "message": msg}
