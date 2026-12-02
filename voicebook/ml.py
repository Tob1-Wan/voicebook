"""Gemeinsame KI-Modelle mit sparsamer VRAM-Nutzung (wichtig für die RTX 3050).

Alles wird erst bei Bedarf geladen. Nach der Auswertung werden Whisper und
emotion2vec wieder entladen, damit fürs Vertonen genug Grafikspeicher bleibt.
"""

from __future__ import annotations

import gc
import threading

import numpy as np

from . import settings, system

_lock = threading.RLock()
_vad = None
_asr = None
_asr_id: str | None = None


def cuda() -> bool:
    try:
        import torch  # noqa: PLC0415

        return torch.cuda.is_available()
    except Exception:  # noqa: BLE001
        return False


def resample(x: np.ndarray, sr: int, target: int) -> np.ndarray:
    """Nur für Analysekopien bzw. wenn ein Modell/Gerät die Rate zwingend verlangt."""
    if sr == target:
        return np.asarray(x, dtype=np.float32)
    from math import gcd  # noqa: PLC0415

    from scipy.signal import resample_poly  # noqa: PLC0415

    g = gcd(sr, target)
    return resample_poly(np.asarray(x, dtype=np.float32), target // g, sr // g, axis=0).astype(np.float32)


def to_mono(x: np.ndarray) -> np.ndarray:
    x = np.asarray(x, dtype=np.float32)
    return x.mean(axis=1) if x.ndim > 1 else x


# --- Sprach-Erkennung (VAD) --------------------------------------------------
def speech_segments(audio16k: np.ndarray, min_speech_s: float = 0.5, min_silence_s: float = 0.3) -> list[tuple[float, float]]:
    global _vad
    import torch  # noqa: PLC0415
    from silero_vad import get_speech_timestamps, load_silero_vad  # noqa: PLC0415

    with _lock:
        if _vad is None:
            _vad = load_silero_vad(onnx=True)
        ts = get_speech_timestamps(torch.from_numpy(audio16k), _vad, sampling_rate=16000,
                                   min_speech_duration_ms=int(min_speech_s * 1000),
                                   min_silence_duration_ms=int(min_silence_s * 1000),
                                   return_seconds=True)
    return [(float(t["start"]), float(t["end"])) for t in ts]


# --- Sprecher-Merkmale ---------------------------------------------------------
def speaker_embedding(audio24k_mono: np.ndarray) -> np.ndarray:
    """Nutzt den Sprecher-Encoder des Qwen-Klonmodells selbst: Was hier gleich
    klingt, klingt auch fürs Klonen gleich."""
    from .tts.engine import engine  # noqa: PLC0415

    model = engine.load()
    emb = model.model.extract_speaker_embedding(audio=np.ascontiguousarray(audio24k_mono, dtype=np.float32), sr=24000)
    return emb.float().cpu().numpy().reshape(-1)


# --- Transkription (Whisper) -----------------------------------------------
def asr_model_id() -> str:
    cfg = settings.load()["asr_model"]
    if cfg and cfg != "auto":
        return cfg
    vram = system.gpu_info()["vram_gb"] or 0
    return "openai/whisper-large-v3-turbo" if vram >= 6 or not cuda() else "openai/whisper-small"


def transcribe(audio16k: np.ndarray) -> str:
    global _asr, _asr_id
    with _lock:
        mid = asr_model_id()
        if _asr is None or _asr_id != mid:
            import torch  # noqa: PLC0415
            from transformers import pipeline  # noqa: PLC0415

            _asr = pipeline("automatic-speech-recognition", model=mid,
                            torch_dtype=torch.float16 if cuda() else torch.float32,
                            device=0 if cuda() else -1)
            _asr_id = mid
        lang = settings.load()["language"]
        kw = {"task": "transcribe"}
        if lang and lang.lower() != "auto":
            kw["language"] = lang.lower()
        out = _asr({"raw": audio16k, "sampling_rate": 16000}, generate_kwargs=kw)
    return (out.get("text") or "").strip()


def classify_emotion(audio16k: np.ndarray) -> tuple[str, float]:
    from .emotions import detector  # noqa: PLC0415

    return detector.classify(audio16k, 16000)


def release_analysis_models() -> None:
    """Whisper/emotion2vec entladen, Qwen bleibt (wird fürs Vertonen gebraucht)."""
    global _asr, _asr_id
    from .emotions import detector  # noqa: PLC0415

    with _lock:
        _asr, _asr_id = None, None
        detector.unload()
    gc.collect()
    if cuda():
        import torch  # noqa: PLC0415

        torch.cuda.empty_cache()
