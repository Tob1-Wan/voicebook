"""Mischt Headset-Mikro und Soundboard-Clips (reine numpy-Logik, testbar).

Keine Bearbeitung außer Lautstärke-Faktor (Standard 1.0) und Begrenzung auf
[-1, 1], damit es beim Zusammenmischen nicht digital übersteuert.
"""

from __future__ import annotations

import threading
from collections import deque

import numpy as np


class Voice:
    def __init__(self, key: str, audio: np.ndarray) -> None:
        self.key = key
        self.audio = audio  # (n, channels) float32
        self.pos = 0

    @property
    def done(self) -> bool:
        return self.pos >= len(self.audio)


class ClipPlayer:
    """Spielt mehrere Clips gleichzeitig. Für jeden Ausgang ein eigener Player."""

    def __init__(self, channels: int = 2) -> None:
        self.channels = channels
        self._voices: list[Voice] = []
        self._lock = threading.Lock()

    def play(self, key: str, audio: np.ndarray) -> None:
        a = np.asarray(audio, dtype=np.float32)
        if a.ndim == 1:
            a = a[:, None]
        if a.shape[1] != self.channels:
            a = np.repeat(a[:, :1], self.channels, axis=1)
        with self._lock:
            self._voices.append(Voice(key, a))

    def stop(self, key: str | None = None) -> None:
        with self._lock:
            self._voices = [v for v in self._voices if key is not None and v.key != key]

    def playing(self, key: str | None = None) -> bool:
        with self._lock:
            return any(not v.done and (key is None or v.key == key) for v in self._voices)

    def render(self, frames: int) -> np.ndarray:
        out = np.zeros((frames, self.channels), dtype=np.float32)
        with self._lock:
            for v in self._voices:
                chunk = v.audio[v.pos:v.pos + frames]
                out[:len(chunk)] += chunk
                v.pos += frames
            self._voices = [v for v in self._voices if not v.done]
        return out


class MicBuffer:
    """Puffer zwischen Mikro-Eingang und Kabel-Ausgang (zwei Geräte, zwei Takte).
    Läuft er über, werden die ältesten Samples verworfen; läuft er leer, Stille.
    Mit `prebuffer` wird erst (und nach jedem Leerlaufen erneut) so viel Vorrat gesammelt, das
    überbrückt ungleichmäßig ankommende Blöcke ohne Aussetzer."""

    def __init__(self, max_frames: int = 48000 // 5, prebuffer: int = 0) -> None:
        self._buf: deque[np.ndarray] = deque()
        self._n = 0
        self.max_frames = max_frames
        self.prebuffer = prebuffer
        self._primed = prebuffer == 0
        self._lock = threading.Lock()

    def push(self, data: np.ndarray) -> None:
        with self._lock:
            self._buf.append(np.asarray(data, dtype=np.float32).copy())
            self._n += len(data)
            while self._n > self.max_frames and self._buf:
                self._n -= len(self._buf.popleft())

    def pull(self, frames: int, channels: int) -> np.ndarray:
        out = np.zeros((frames, channels), dtype=np.float32)
        filled = 0
        with self._lock:
            if not self._primed and self._n < self.prebuffer:
                return out
            self._primed = self.prebuffer == 0 or self._n >= frames
            while filled < frames and self._buf:
                head = self._buf[0]
                take = min(frames - filled, len(head))
                src = head[:take]
                if src.ndim == 1:
                    src = src[:, None]
                out[filled:filled + take] = src if src.shape[1] == channels else np.repeat(src[:, :1], channels, 1)
                filled += take
                self._n -= take
                if take == len(head):
                    self._buf.popleft()
                else:
                    self._buf[0] = head[take:]
        return out


def mix(mic: np.ndarray, clips: np.ndarray, mic_gain: float = 1.0, clip_gain: float = 1.0) -> np.ndarray:
    return np.clip(mic * mic_gain + clips * clip_gain, -1.0, 1.0).astype(np.float32)
