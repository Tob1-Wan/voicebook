"""Qwen3-TTS Voice Cloning.

Base-Modelle (Voice-Clone):
  - Qwen/Qwen3-TTS-12Hz-1.7B-Base  (5070 Ti)
  - Qwen/Qwen3-TTS-12Hz-0.6B-Base  (3050)

ICL-Modus: Referenz-Clip + dessen Transkript. Das Modell übernimmt Klang,
Mikrofon-Charakter UND Sprechweise des Clips, darum steuern wir die Emotion
über die Wahl des Clips (siehe emotions.py). Der Clip geht unbearbeitet hinein,
nur auf Mono heruntergemischt (das Modell kennt nur Mono).
"""

from __future__ import annotations

import threading
from pathlib import Path

import numpy as np
import soundfile as sf

from .. import emotions, paths, settings, system


class TTSEngine:
    def __init__(self) -> None:
        self._model = None
        self._model_id: str | None = None
        self._lock = threading.RLock()
        self._prompts: dict[str, object] = {}  # Cache: Clip-Datei -> Klon-Prompt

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
            self._model = None
            self._prompts.clear()
            self._model = Qwen3TTSModel.from_pretrained(
                self.model_id,
                device_map="cuda:0" if cuda else "cpu",
                dtype=torch.bfloat16 if cuda else torch.float32,
                # FlashAttention ist unter Windows mühsam, SDPA reicht hier
                attn_implementation="sdpa",
            )
            self._model_id = self.model_id
            return self._model

    def _prompt(self, clip: dict):
        key = clip["file"]
        if key not in self._prompts:
            wav, sr = sf.read(str(paths.VOICES_DIR / clip["file"]), dtype="float32", always_2d=True)
            mono = wav.mean(axis=1)
            text = (clip.get("text") or "").strip()
            self._prompts[key] = self.load().create_voice_clone_prompt(
                ref_audio=(mono, sr), ref_text=text or None, x_vector_only_mode=not text)
        return self._prompts[key]

    def clone(self, text: str, voice: dict, emotion: str = "neutral",
              cat: dict | None = None, out_path: Path | None = None) -> dict:
        ref, exact = emotions.pick_reference(voice["clips"], emotion, cat)
        if ref is None:
            raise ValueError("Diese Stimme hat noch keine Clips")
        lang = settings.load()["language"] or "Auto"
        with self._lock:
            model = self.load()
            wavs, sr = model.generate_voice_clone(
                text=text, language="Auto" if lang.lower() == "auto" else lang,
                voice_clone_prompt=self._prompt(ref))
        audio = np.asarray(wavs[0], dtype=np.float32)
        if out_path is not None:
            out_path.parent.mkdir(parents=True, exist_ok=True)
            sf.write(str(out_path), audio, sr, subtype="FLOAT")
        return {"sample_rate": sr, "seconds": round(len(audio) / sr, 2), "reference": ref["file"],
                "reference_emotion": emotions.clip_emotion(ref), "exact": exact}


engine = TTSEngine()
