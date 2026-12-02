"""Hardware-Erkennung und Modellwahl (RTX 5070 Ti, RTX 3050, ...)."""

from __future__ import annotations

import shutil
import subprocess
from functools import lru_cache


@lru_cache(maxsize=1)
def gpu_info() -> dict:
    """Infos zur ersten NVIDIA-GPU; bevorzugt aus torch, sonst aus nvidia-smi."""
    info: dict = {"available": False, "name": None, "vram_gb": None, "compute_capability": None,
                  "driver": None, "torch": None, "torch_cuda": None}
    try:
        import torch  # noqa: PLC0415

        info["torch"] = torch.__version__
        info["torch_cuda"] = torch.version.cuda
        if torch.cuda.is_available():
            p = torch.cuda.get_device_properties(0)
            info.update(available=True, name=p.name, vram_gb=round(p.total_memory / 1024**3, 1),
                        compute_capability=f"{p.major}.{p.minor}")
    except Exception:  # torch fehlt (noch) oder kaputt
        pass

    smi = shutil.which("nvidia-smi")
    if smi:
        try:
            out = subprocess.run(
                [smi, "--query-gpu=name,memory.total,driver_version", "--format=csv,noheader,nounits"],
                capture_output=True, text=True, timeout=5, check=True,
            ).stdout.strip().splitlines()[0]
            name, mem, driver = (s.strip() for s in out.split(","))
            info["driver"] = driver
            info["name"] = info["name"] or name
            info["vram_gb"] = info["vram_gb"] or round(float(mem) / 1024, 1)
        except Exception:
            pass
    return info


def recommended_tts_model(vram_gb: float | None) -> str:
    """1.7B auf großen Karten (5070 Ti, 16 GB), 0.6B auf kleinen (3050, 4-8 GB)."""
    if vram_gb is not None and vram_gb >= 10:
        return "Qwen/Qwen3-TTS-12Hz-1.7B-Base"
    return "Qwen/Qwen3-TTS-12Hz-0.6B-Base"
