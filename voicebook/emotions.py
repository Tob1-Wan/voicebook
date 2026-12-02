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

# Grund-Emotionen: werden automatisch erkannt (emotion2vec+ kennt genau diese)
BASE: dict[str, tuple[str, str]] = {
    "neutral": ("Neutral", "😐"),
    "happy": ("Fröhlich", "😄"),
    "angry": ("Wütend", "😠"),
    "sad": ("Traurig", "😢"),
    "surprised": ("Überrascht", "😲"),
    "fearful": ("Ängstlich", "😨"),
    "disgusted": ("Angeekelt", "🤢"),
}

# Feinere Emotionen: setzt du per Hand an Clips. Fehlt ein passender Clip,
# wird die Grund-Emotion in Klammern genommen (genervt -> wütend -> neutral).
EXTRA: dict[str, tuple[str, str, str]] = {
    "annoyed": ("Genervt", "😒", "angry"),
    "shouting": ("Schreiend", "📢", "angry"),
    "frustrated": ("Frustriert", "😤", "angry"),
    "sarcastic": ("Sarkastisch", "🙄", "neutral"),
    "bored": ("Gelangweilt", "🥱", "neutral"),
    "tired": ("Müde", "😪", "sad"),
    "disappointed": ("Enttäuscht", "😞", "sad"),
    "whispering": ("Flüsternd", "🤫", "neutral"),
    "relaxed": ("Entspannt", "😌", "neutral"),
    "excited": ("Aufgeregt", "🤩", "happy"),
    "laughing": ("Lachend", "😂", "happy"),
    "proud": ("Stolz", "😎", "happy"),
    "affectionate": ("Liebevoll", "🥰", "happy"),
    "confused": ("Verwirrt", "😕", "surprised"),
    "shocked": ("Schockiert", "😱", "surprised"),
    "nervous": ("Nervös", "😬", "fearful"),
}


def catalog(custom: dict[str, dict] | None = None) -> dict[str, dict]:
    """Alle Emotionen: Grund + fein + selbst angelegte (aus dem Speicher)."""
    out = {k: {"id": k, "label": l, "emoji": e, "fallback": None, "auto": True, "custom": False}
           for k, (l, e) in BASE.items()}
    out.update({k: {"id": k, "label": l, "emoji": e, "fallback": f, "auto": False, "custom": False}
                for k, (l, e, f) in EXTRA.items()})
    for k, c in (custom or {}).items():
        out[k] = {"id": k, "label": c["label"], "emoji": c.get("emoji") or "🎭",
                  "fallback": c.get("fallback") or "neutral", "auto": False, "custom": True}
    return out


def fallback_chain(emotion: str | None, cat: dict[str, dict] | None = None) -> list[str]:
    cat = cat or catalog()
    chain: list[str] = []
    e = emotion or "neutral"
    while e and e not in chain:
        chain.append(e)
        e = (cat.get(e) or {}).get("fallback")
    if "neutral" not in chain:
        chain.append("neutral")
    return chain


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


def pick_reference(clips: list[dict], emotion: str | None,
                   cat: dict[str, dict] | None = None) -> tuple[dict | None, bool]:
    """Bester Referenz-Clip für eine Emotion.

    Rückgabe: (Clip, exakt_gefunden). Fällt über die Grund-Emotion auf neutral
    und dann auf irgendeinen Clip zurück, wenn es die Emotion (noch) nicht gibt.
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

    for wanted in fallback_chain(emotion, cat):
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

                from .ml import cuda  # noqa: PLC0415

                self._model = AutoModel(model=MODEL_ID, hub="hf", disable_update=True,
                                        device="cuda:0" if cuda() else "cpu")
            return self._model

    def unload(self) -> None:
        with self._lock:
            self._model = None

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
            if key in BASE and s > best:
                best_label, best = key, float(s)
        if best < MIN_SCORE:
            best_label = "neutral"
        return best_label, best


detector = EmotionDetector()
