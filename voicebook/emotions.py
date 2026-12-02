"""Emotionen der Stimmen.

Qwen3-TTS-Base (das Klon-Modell) hat keinen Emotions-Regler: Es übernimmt
Klangfarbe UND Sprechweise aus dem Referenz-Clip. Deshalb steuern wir die
Emotion über die Wahl des Referenz-Clips: Jeder Clip einer Stimme bekommt eine
Emotion (automatisch erkannt, manuell änderbar), und beim Vertonen nimmt das
Programm einen Clip der gewünschten Emotion. So bleibt es die echte Stimme
inklusive Mikrofonklang, nur eben wütend, fröhlich usw.

Automatische Erkennung: emotion2vec+ (über funasr). Läuft auf einer
Analysekopie (Mono, 16 kHz); der Clip selbst bleibt unverändert.
"""

from __future__ import annotations

import threading

import numpy as np

# Reihenfolge = Anzeige in der UI
EMOTIONS: dict[str, str] = {
    "neutral": "Neutral",
    "happy": "Fröhlich",
    "angry": "Wütend",
    "sad": "Traurig",
    "surprised": "Überrascht",
    "fearful": "Ängstlich",
    "disgusted": "Angeekelt",
}
EMOJI = {"neutral": "😐", "happy": "😄", "angry": "😠", "sad": "😢", "surprised": "😲",
         "fearful": "😨", "disgusted": "🤢"}

MODEL_ID = "emotion2vec/emotion2vec_plus_large"
MIN_SCORE = 0.45  # darunter gilt ein Clip als "neutral"

# Clips dieser Länge eignen sich am besten als Klon-Referenz
REF_MIN_S, REF_MAX_S, REF_IDEAL_S = 3.0, 15.0, 8.0


def clip_emotion(clip: dict) -> str:
    """Manuelle Wahl schlägt automatische Erkennung."""
    return clip.get("emotion") or clip.get("emotion_auto") or "neutral"


def summary(clips: list[dict]) -> dict[str, int]:
    out: dict[str, int] = {}
    for c in clips:
        e = clip_emotion(c)
        out[e] = out.get(e, 0) + 1
    return out


def pick_reference(clips: list[dict], emotion: str | None) -> tuple[dict | None, bool]:
    """Bester Referenz-Clip für eine Emotion.

    Rückgabe: (Clip, exakt_gefunden). Fällt auf neutral und dann auf irgendeinen
    Clip zurück, wenn es die Emotion für diese Stimme (noch) nicht gibt.
    """
    usable = [c for c in clips if c.get("text")] or clips  # ICL-Modus braucht Transkript
    if not usable:
        return None, False

    def score(c: dict) -> float:
        dur = float(c.get("end", 0)) - float(c.get("start", 0))
        length_penalty = abs(dur - REF_IDEAL_S) / REF_IDEAL_S
        if not REF_MIN_S <= dur <= REF_MAX_S:
            length_penalty += 2
        confidence = 1.0 if c.get("emotion") else float(c.get("emotion_score") or 0.5)
        return confidence - 0.5 * length_penalty

    for wanted in (emotion or "neutral", "neutral"):
        matches = [c for c in usable if clip_emotion(c) == wanted]
        if matches:
            return max(matches, key=score), wanted == (emotion or "neutral")
    return max(usable, key=score), False


class EmotionDetector:
    """Lädt emotion2vec+ erst bei Bedarf (Schritt 2 ruft das pro Clip auf)."""

    _labels = {"生气/angry": "angry", "厌恶/disgusted": "disgusted", "恐惧/fearful": "fearful",
               "开心/happy": "happy", "中立/neutral": "neutral", "难过/sad": "sad",
               "吃惊/surprised": "surprised"}

    def __init__(self) -> None:
        self._model = None
        self._lock = threading.Lock()

    def _load(self):
        with self._lock:
            if self._model is None:
                from funasr import AutoModel  # noqa: PLC0415

                self._model = AutoModel(model=MODEL_ID, hub="hf", disable_update=True)
            return self._model

    def classify(self, audio: np.ndarray, sample_rate: int) -> tuple[str, float]:
        # Nur Analysekopie: Mono + 16 kHz, das Original bleibt unangetastet
        x = np.asarray(audio, dtype=np.float32)
        if x.ndim > 1:
            x = x.mean(axis=1)
        if sample_rate != 16000:
            import librosa  # noqa: PLC0415

            x = librosa.resample(x, orig_sr=sample_rate, target_sr=16000)
        res = self._load().generate(x, granularity="utterance", extract_embedding=False)[0]
        best_label, best = "neutral", 0.0
        for label, s in zip(res["labels"], res["scores"]):
            key = self._labels.get(label) or label.split("/")[-1]
            if key in EMOTIONS and s > best:
                best_label, best = key, float(s)
        if best < MIN_SCORE:
            best_label = "neutral"
        return best_label, best


detector = EmotionDetector()
