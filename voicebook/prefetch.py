"""Lädt alle Modelle vorab in data/models (vom Installer aufgerufen).

    python -m voicebook.prefetch [--tts MODEL] [--asr MODEL]
"""

from __future__ import annotations

import argparse
import sys

from . import ml, paths, system


def main() -> int:
    paths.ensure_dirs()
    ap = argparse.ArgumentParser()
    ap.add_argument("--tts", default=None)
    ap.add_argument("--asr", default=None)
    args = ap.parse_args()
    from huggingface_hub import snapshot_download  # noqa: PLC0415

    ok = True
    tts = args.tts or system.recommended_tts_model(system.gpu_info()["vram_gb"])
    asr = args.asr or ml.asr_model_id()
    for label, repo in (("Qwen3-TTS", tts), ("Qwen3-TTS-Tokenizer", "Qwen/Qwen3-TTS-Tokenizer-12Hz"),
                        ("Whisper", asr)):
        print(f"- {label}: {repo}", flush=True)
        try:
            snapshot_download(repo)
        except Exception as e:  # noqa: BLE001
            print(f"  fehlgeschlagen: {e}", flush=True)
            ok = ok and label == "Qwen3-TTS-Tokenizer"  # Tokenizer evtl. im Modell enthalten
    try:
        print(f"- WeSpeaker: {ml.WESPEAKER_REPO}", flush=True)
        from huggingface_hub import hf_hub_download  # noqa: PLC0415

        hf_hub_download(ml.WESPEAKER_REPO, ml.WESPEAKER_FILE)
    except Exception as e:  # noqa: BLE001
        print(f"  fehlgeschlagen: {e}", flush=True)
        ok = False
    try:
        from .emotions import MODEL_ID  # noqa: PLC0415

        print(f"- emotion2vec: {MODEL_ID}", flush=True)
        snapshot_download(MODEL_ID)
    except Exception as e:  # noqa: BLE001
        print(f"  übersprungen: {e}", flush=True)
    try:
        from demucs.pretrained import get_model  # noqa: PLC0415

        print("- Demucs (Ingame: Spielgeräusche entfernen): htdemucs", flush=True)
        get_model("htdemucs")
    except Exception as e:  # noqa: BLE001
        print(f"  übersprungen: {e}", flush=True)
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
