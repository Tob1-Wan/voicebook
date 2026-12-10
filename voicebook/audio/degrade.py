"""Vertonte Sätze so klingen lassen wie das schlechte Headset-Mikro der Vorlage.

Qwen übernimmt den Mikro-Charakter des Referenz-Clips nur teilweise, die
Vertonung klingt oft sauberer als die Person im Voicechat. Für Ingame-Stimmen
(und auf Wunsch auch sonst) gleicht Voicebook deshalb nach dem Vertonen an:

* "match"   - an den Referenz-Clip angleichen: Klangfarbe/Bandbreite (Langzeit-
              Spektrum), Lautstärke und Grundrauschen der Vorlage
* "headset" - wie "match", zusätzlich typischer Billig-Headset-/Voicechat-Klang:
              Bandpass ~250-3600 Hz, harter Kompressor, 16 kHz, leichte Übersteuerung

Reine numpy/scipy-Logik, läuft im Hauptprozess ohne GPU.
"""

from __future__ import annotations

import numpy as np
from scipy import signal

from .. import ml

NFFT = 1024
HOP = 256
MODES = ("off", "match", "headset")


def _stft(x: np.ndarray, sr: int):
    return signal.stft(x, sr, nperseg=NFFT, noverlap=NFFT - HOP, boundary="even", padded=True)


def _frame_power(z: np.ndarray) -> np.ndarray:
    return np.mean(np.abs(z) ** 2, axis=0)


def _profiles(x: np.ndarray, sr: int):
    """Spektrum der Sprache (laute Frames) und des Grundrauschens (leise Frames), plus Pegel."""
    _, _, z = _stft(x, sr)
    p = _frame_power(z)
    if p.size == 0 or not np.any(p > 0):
        flat = np.full(z.shape[0], 1e-12)
        return flat, flat, 1e-12, 1e-12
    hi = p >= np.percentile(p, 60)
    lo = p <= np.percentile(p, 10)
    speech = np.mean(np.abs(z[:, hi]) ** 2, axis=1) + 1e-12
    noise = np.mean(np.abs(z[:, lo]) ** 2, axis=1) + 1e-12
    return speech, noise, float(np.mean(p[hi])), float(np.mean(p[lo]))


def _smooth(v: np.ndarray, width: int = 9) -> np.ndarray:
    k = np.ones(width) / width
    return np.convolve(np.pad(v, width // 2, mode="edge"), k, mode="valid")


def _active_rms(x: np.ndarray) -> float:
    n = len(x) // HOP
    if n == 0:
        return float(np.sqrt(np.mean(x ** 2)) + 1e-9)
    fr = np.sqrt(np.mean(x[: n * HOP].reshape(n, HOP) ** 2, axis=1))
    act = fr[fr >= np.percentile(fr, 60)]
    return float(np.mean(act) + 1e-9)


def match_reference(gen: np.ndarray, sr: int, ref: np.ndarray, ref_sr: int, seed: int = 0) -> np.ndarray:
    """Gleicht Klangfarbe, Bandbreite, Lautstärke und Rauschen von `gen` an `ref` an (beide Mono)."""
    gen = np.asarray(gen, dtype=np.float32).reshape(-1)
    ref = ml.resample(ml.to_mono(ref), ref_sr, sr) if ref_sr != sr else ml.to_mono(ref)
    if len(gen) < NFFT or len(ref) < NFFT:
        return gen
    rs, rn, _, rnoise = _profiles(ref, sr)
    gs, _, _, _ = _profiles(gen, sr)
    # EQ-Kurve: Verhältnis der Sprach-Spektren, geglättet. Absenken bis -40 dB (Bandbreite der
    # Vorlage, z. B. 8-kHz-Voicechat), anheben höchstens +12 dB (sonst wird Rauschen hochgezogen).
    gain_db = 10 * np.log10(_smooth(rs) / _smooth(gs))
    gain_db -= np.median(gain_db)  # nur Form, Lautstärke kommt unten
    gain = 10 ** (np.clip(gain_db, -40, 12) / 20)
    _, _, z = _stft(gen, sr)
    _, y = signal.istft(z * gain[:, None], sr, nperseg=NFFT, noverlap=NFFT - HOP, boundary=True)
    y = y[: len(gen)].astype(np.float32)
    if len(y) < len(gen):
        y = np.pad(y, (0, len(gen) - len(y)))
    # Lautstärke der Sprache wie in der Vorlage
    y *= _active_rms(ref) / _active_rms(y)
    # Grundrauschen der Vorlage (Mikro-Rauschen, Lüfter ...) mit dessen Klangfarbe darunterlegen
    _, _, _, ynoise = _profiles(y, sr)
    if rnoise > ynoise * 1.5:
        rng = np.random.default_rng(seed)
        _, _, wz = _stft(rng.standard_normal(len(y)).astype(np.float32), sr)
        shaped = wz * np.sqrt(rn / np.mean(np.abs(wz) ** 2, axis=1).clip(1e-12))[:, None]
        _, noise = signal.istft(shaped, sr, nperseg=NFFT, noverlap=NFFT - HOP, boundary=True)
        noise = noise[: len(y)]
        # Pegel im selben Maß (mittlere STFT-Leistung) messen wie das Rauschen der Vorlage
        _, _, nz = _stft(noise, sr)
        npow = float(np.mean(_frame_power(nz))) + 1e-20
        noise *= np.sqrt((rnoise - ynoise) / npow)
        y[: len(noise)] += noise.astype(np.float32)
    return np.clip(y, -1.0, 1.0).astype(np.float32)


def headset(x: np.ndarray, sr: int) -> np.ndarray:
    """Typischer Billig-Headset-/Voicechat-Klang."""
    x = np.asarray(x, dtype=np.float32).reshape(-1)
    level = _active_rms(x)
    # Schmalband wie Voicechat (16 kHz), Bandpass wie kleine Mikrokapsel
    y = ml.resample(x, sr, 16000) if sr != 16000 else x.copy()
    sos = signal.butter(4, [250, 3600], btype="bandpass", fs=16000, output="sos")
    y = signal.sosfilt(sos, y).astype(np.float32)
    # Harter Kompressor (Auto-Gain der Headsets): Hüllkurve, Schwelle -30 dBFS relativ, Ratio 4
    env = signal.lfilter([0.02], [1, -0.98], np.abs(y))
    thr = level * 0.5
    over = np.maximum(env / (thr + 1e-9), 1.0)
    y = y / over ** (1 - 1 / 4)
    y *= level / _active_rms(y)
    # Leichte Übersteuerung (Mikro zu nah am Mund)
    y = np.tanh(y * 1.8) / np.tanh(1.8)
    y *= level / _active_rms(y)
    y = ml.resample(y, 16000, sr) if sr != 16000 else y
    return np.clip(y[: len(x)], -1.0, 1.0).astype(np.float32)


def apply(gen: np.ndarray, sr: int, ref: np.ndarray | None, ref_sr: int | None, mode: str) -> np.ndarray:
    if mode not in MODES or mode == "off":
        return np.asarray(gen, dtype=np.float32)
    y = match_reference(gen, sr, ref, ref_sr) if ref is not None else np.asarray(gen, dtype=np.float32)
    if mode == "headset":
        y = headset(y, sr)
    return y
