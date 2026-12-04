"""Hardware-Erkennung und Modellwahl (RTX 5070 Ti, RTX 3050, ...).

Wichtig: Das Hauptprogramm fasst die GPU NICHT an (kein torch-Import, kein
CUDA-Kontext), damit beim Zocken kein Grafikspeicher und keine Rechenzeit
belegt ist. Infos kommen nur aus nvidia-smi.
"""

from __future__ import annotations

import shutil
import subprocess
import sys
from functools import lru_cache
from importlib.metadata import PackageNotFoundError, version


@lru_cache(maxsize=1)
def gpu_info() -> dict:
    info: dict = {"available": False, "name": None, "vram_gb": None, "compute_capability": None,
                  "driver": None, "torch": None, "torch_cuda": None}
    try:
        tv = version("torch")
        info["torch"] = tv
        info["torch_cuda"] = tv.split("+", 1)[1] if "+" in tv else None
    except PackageNotFoundError:
        pass
    smi = shutil.which("nvidia-smi")
    if smi:
        try:
            flags = {"creationflags": 0x08000000} if sys.platform == "win32" else {}  # kein Konsolenfenster
            out = subprocess.run(
                [smi, "--query-gpu=name,memory.total,driver_version,compute_cap", "--format=csv,noheader,nounits"],
                capture_output=True, text=True, timeout=5, check=True, **flags,
            ).stdout.strip().splitlines()[0]
            name, mem, driver, cc = (s.strip() for s in out.split(","))
            info.update(available=True, name=name, vram_gb=round(float(mem) / 1024, 1), driver=driver,
                        compute_capability=cc)
        except Exception:  # noqa: BLE001
            pass
    return info


def recommended_tts_model(vram_gb: float | None) -> str:
    """1.7B auf großen Karten (5070 Ti, 16 GB), 0.6B auf kleinen (3050, 4-8 GB)."""
    if vram_gb is not None and vram_gb >= 10:
        return "Qwen/Qwen3-TTS-12Hz-1.7B-Base"
    return "Qwen/Qwen3-TTS-12Hz-0.6B-Base"
