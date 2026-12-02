"""Qwen3-TTS Voice Cloning (Schritt 3, hier nur Gerüst + Laden).

Nutzt das Paket `qwen-tts` mit den Base-Modellen (Voice-Clone):
  - Qwen/Qwen3-TTS-12Hz-1.7B-Base  (5070 Ti)
  - Qwen/Qwen3-TTS-12Hz-0.6B-Base  (3050)
Referenz-Clips gehen unbearbeitet ins Modell (siehe audio/policy.py).
"""

from __future__ import annotations

import threading

from .. import emotions, settings, system


class TTSEngine:
    def __init__(self) -> None:
        self._model = None
        self._model_id: str | None = None
        self._lock = threading.Lock()

    @property
    def model_id(self) -> str:
        cfg = settings.load()["tts_model"]
        if cfg and cfg != "auto":
            return cfg
        return system.recommended_tts_model(system.gpu_info()["vram_gb"])

    @property
    def loaded(self) -> bool:
        return self._model is not None

    def load(self):
        with self._lock:
            if self._model is not None and self._model_id == self.model_id:
                return self._model
            import torch  # noqa: PLC0415
            from qwen_tts import Qwen3TTSModel  # noqa: PLC0415

            cuda = torch.cuda.is_available()
            self._model = Qwen3TTSModel.from_pretrained(
                self.model_id,
                device_map="cuda:0" if cuda else "cpu",
                dtype=torch.bfloat16 if cuda else torch.float32,
                # FlashAttention ist unter Windows mühsam, SDPA reicht hier
                attn_implementation="sdpa",
            )
            self._model_id = self.model_id
            return self._model

    def clone(self, text: str, voice: dict, emotion: str = "neutral", language: str = "German"):
        """Emotion = Wahl des Referenz-Clips (siehe emotions.py), das Modell
        übernimmt dessen Sprechweise im ICL-Modus (ref_audio + ref_text)."""
        ref, _exact = emotions.pick_reference(voice["clips"], emotion)
        if ref is None:
            raise ValueError("Diese Stimme hat noch keine Clips")
        raise NotImplementedError("Vertonen kommt in Schritt 3.")


engine = TTSEngine()
