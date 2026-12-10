"""Ingame-Modus: Spielgeräusche entfernen, nur Stimmen behalten (Demucs, lokal).

Die Aufnahme des Spielprozesses enthält Schüsse, Schritte, Musik UND den
Voicechat. Demucs (Hybrid Transformer, Meta) trennt Musik eigentlich in
Gesang/Schlagzeug/Bass/Rest; die Gesangs-Spur ("vocals") enthält auch gesprochene
Stimmen und lässt die meisten Spielgeräusche weg. Das ist die einzige Stelle, an
der Voicebook das Audio bewusst bearbeitet (siehe audio/policy.py): ohne Trennung
würden die geklonten Stimmen Schüsse und Explosionen nachahmen.

Grenzen: Stimmen von NPCs/Ansagen im Spiel landen ebenfalls in der Stimmen-Spur
(werden dann eigene "Sprecher", einfach löschen). Laute Effekte genau während
gesprochen wird hinterlassen leise Reste/Artefakte.

Läuft im KI-Prozess (GPU, wenn vorhanden) und arbeitet in Stücken, damit auch
lange Aufnahmen nicht den Arbeitsspeicher sprengen.
"""

from __future__ import annotations

import logging
from pathlib import Path

import numpy as np
import soundfile as sf

from .. import ml, settings

log = logging.getLogger(__name__)
CHUNK_S = 60.0  # Stückgröße für die Trennung
CONTEXT_S = 3.0  # Überlappung links/rechts, wird nach der Trennung wieder abgeschnitten

_model = None
_model_name: str | None = None


def _load(name: str):
    global _model, _model_name
    if _model is None or _model_name != name:
        from demucs.pretrained import get_model  # noqa: PLC0415  (lädt nach TORCH_HOME, also data/models/torch)

        m = get_model(name)
        m.eval()
        _model, _model_name = m, name
    return _model


def unload() -> None:
    global _model, _model_name
    _model, _model_name = None, None


def separate_array(audio: np.ndarray, sr: int, model=None) -> np.ndarray:
    """Gibt die Stimmen-Spur zurück, gleiche Länge, Rate und Kanalzahl wie `audio`."""
    import torch  # noqa: PLC0415
    from demucs.apply import apply_model  # noqa: PLC0415

    model = model if model is not None else _load(settings.load().get("separation_model") or "htdemucs")
    audio = np.asarray(audio, dtype=np.float32)
    if audio.ndim == 1:
        audio = audio[:, None]
    n, ch = audio.shape
    msr, mch = int(model.samplerate), int(model.audio_channels)
    x = ml.resample(audio, sr, msr) if sr != msr else audio
    x = x[:, :mch] if x.shape[1] >= mch else np.repeat(x[:, :1], mch, axis=1)
    vi = list(model.sources).index("vocals")
    dev = "cuda" if torch.cuda.is_available() else "cpu"
    chunk, ctx = int(CHUNK_S * msr), int(CONTEXT_S * msr)
    out = np.zeros_like(x)
    for a in range(0, len(x), chunk):
        b = min(len(x), a + chunk)
        lo, hi = max(0, a - ctx), min(len(x), b + ctx)
        seg = torch.from_numpy(np.ascontiguousarray(x[lo:hi].T))[None]
        # Demucs erwartet normalisierte Eingabe; Ergebnis danach zurückskalieren (Pegel bleibt wie im Original)
        ref = seg.mean(1)
        mean, std = ref.mean(), ref.std().clamp_min(1e-4)
        with torch.no_grad():
            est = apply_model(model, (seg - mean) / std, device=dev, split=True, overlap=0.25, progress=False)
        voc = (est[0, vi] * std + mean).cpu().numpy().T
        out[a:b] = voc[a - lo:a - lo + (b - a)]
    y = ml.resample(out, msr, sr) if sr != msr else out
    if y.shape[0] < n:
        y = np.pad(y, ((0, n - y.shape[0]), (0, 0)))
    y = y[:n]
    if y.shape[1] != ch:
        y = y[:, :ch] if y.shape[1] > ch else np.repeat(y[:, :1], ch, axis=1)
    return np.clip(y, -1.0, 1.0).astype(np.float32)


def separate_file(src: str | Path, dst: str | Path) -> str:
    """Liest eine Aufnahme, schreibt nur die Stimmen nach dst (float32-WAV, Originalrate)."""
    audio, sr = sf.read(str(src), dtype="float32", always_2d=True)
    voc = separate_array(audio, sr)
    dst = Path(dst)
    dst.parent.mkdir(parents=True, exist_ok=True)
    tmp = dst.with_suffix(".part.wav")
    sf.write(str(tmp), voc, sr, subtype="FLOAT")
    tmp.replace(dst)
    log.info("Spielgeräusche entfernt: %s -> %s", Path(src).name, dst)
    return str(dst)
