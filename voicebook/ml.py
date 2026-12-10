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
def speaker_embedding_qwen(audio24k_mono: np.ndarray) -> np.ndarray:
    """Sprecher-Encoder des Qwen-Klonmodells. Taugt NICHT zur Sprechertrennung:
    verschiedene Personen liegen bei Kosinus ~0,99 (gemessen am pyannote-Beispiel)."""
    from .tts.engine import engine  # noqa: PLC0415

    model = engine.load()
    emb = model.model.extract_speaker_embedding(audio=np.ascontiguousarray(audio24k_mono, dtype=np.float32), sr=24000)
    return emb.float().cpu().numpy().reshape(-1)


_wespeaker = None
WESPEAKER_REPO = "Wespeaker/wespeaker-voxceleb-resnet34-LM"
WESPEAKER_FILE = "voxceleb_resnet34_LM.onnx"


def _fbank(audio16k: np.ndarray) -> np.ndarray:
    """80-dim Kaldi-Fbank wie in WeSpeaker (25 ms / 10 ms, ohne Dither), mittelwertbereinigt."""
    import kaldi_native_fbank as knf  # noqa: PLC0415

    opts = knf.FbankOptions()
    opts.frame_opts.samp_freq = 16000
    opts.frame_opts.dither = 0.0
    opts.frame_opts.frame_length_ms = 25.0
    opts.frame_opts.frame_shift_ms = 10.0
    opts.mel_opts.num_bins = 80
    opts.energy_floor = 0.0
    fb = knf.OnlineFbank(opts)
    fb.accept_waveform(16000, (np.asarray(audio16k, dtype=np.float32) * 32768.0).tolist())
    fb.input_finished()
    feats = np.stack([fb.get_frame(i) for i in range(fb.num_frames_ready)]).astype(np.float32)
    return feats - feats.mean(axis=0, keepdims=True)


EMBEDDING_MODEL = "wespeaker-resnet34"


def speaker_embedding(audio16k: np.ndarray) -> np.ndarray:
    """Sprecher-Merkmal für die Sprechertrennung (16 kHz)."""
    return speaker_embedding_wespeaker(audio16k)


def speaker_embedding_wespeaker(audio16k: np.ndarray) -> np.ndarray:
    """Sprecher-Merkmal von WeSpeaker ResNet34 (VoxCeleb, 7000+ Sprecher), ONNX auf der CPU.
    Speziell fürs Unterscheiden von Sprechern trainiert, klein (26 MB) und ohne GPU schnell."""
    global _wespeaker
    with _lock:
        if _wespeaker is None:
            import onnxruntime as ort  # noqa: PLC0415
            from huggingface_hub import hf_hub_download  # noqa: PLC0415

            path = hf_hub_download(WESPEAKER_REPO, WESPEAKER_FILE)
            so = ort.SessionOptions()
            so.intra_op_num_threads = 2  # beim Zocken nicht alle Kerne belegen
            _wespeaker = ort.InferenceSession(path, so, providers=["CPUExecutionProvider"])
        sess = _wespeaker
    feats = _fbank(audio16k)[None]
    out = sess.run(None, {sess.get_inputs()[0].name: feats})[0]
    return np.asarray(out, dtype=np.float32).reshape(-1)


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


def separate_voices(src, dst) -> str:
    """Ingame: Spielgeräusche entfernen (Demucs), nur die Stimmen nach dst schreiben."""
    from .audio.separate import separate_file  # noqa: PLC0415

    with _lock:
        out = separate_file(src, dst)
    from .audio import separate  # noqa: PLC0415

    separate.unload()  # Grafikspeicher für Whisper/emotion2vec frei machen
    if cuda():
        import torch  # noqa: PLC0415

        torch.cuda.empty_cache()
    return out


def release_analysis_models() -> None:
    """Whisper/emotion2vec/Demucs entladen, Qwen bleibt (wird fürs Vertonen gebraucht)."""
    global _asr, _asr_id
    from .audio import separate  # noqa: PLC0415
    from .emotions import detector  # noqa: PLC0415

    with _lock:
        _asr, _asr_id = None, None
        detector.unload()
        separate.unload()
    gc.collect()
    if cuda():
        import torch  # noqa: PLC0415

        torch.cuda.empty_cache()
