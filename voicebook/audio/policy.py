"""Audio-Grundregel für das ganze Projekt.

Die geklonten Stimmen sollen exakt wie im Discord klingen, inklusive schlechter
Mikrofonqualität, Rauschen und Kompression. Deshalb gilt überall:

* KEIN Denoise, keine Rauschunterdrückung, kein Noise-Gate
* KEINE Lautheits-Normalisierung, kein Kompressor/Limiter, kein EQ
* KEIN Resampling, außer ein Modell verlangt zwingend eine Abtastrate
  (dann nur verlustarm und nur an genau dieser Stelle)
* Speichern verlustfrei als WAV (float32) in Originalrate

Ausnahmen (bewusst, weil es sonst nicht geht):
* Ingame-Modus: Spielgeräusche werden vor dem Schneiden per Demucs entfernt
  (audio/separate.py), geschnitten wird dann aus der Stimmen-Spur.
* Vertonte Sätze dürfen nachträglich an den Referenz-Clip angeglichen werden
  (audio/degrade.py), damit sie dieselbe schlechte Headset-Qualität haben.

Diarization/VAD dürfen intern eine *Analysekopie* bearbeiten (z. B. Mono, 16 kHz),
aber geschnitten und gespeichert wird immer aus dem unbearbeiteten Original.
"""

from __future__ import annotations

from pathlib import Path

import numpy as np
import soundfile as sf

RAW_SUBTYPE = "FLOAT"


def save_raw(path: Path, audio: np.ndarray, sample_rate: int) -> None:
    """Speichert Audio unverändert (float32-WAV, Originalrate)."""
    path.parent.mkdir(parents=True, exist_ok=True)
    sf.write(str(path), np.asarray(audio, dtype=np.float32), sample_rate, subtype=RAW_SUBTYPE)


def cut_raw(audio: np.ndarray, sample_rate: int, start_s: float, end_s: float) -> np.ndarray:
    """Schneidet ein Segment aus dem Original, ohne Fades oder sonstige Bearbeitung."""
    a = max(0, int(round(start_s * sample_rate)))
    b = min(len(audio), int(round(end_s * sample_rate)))
    return audio[a:b].copy()
