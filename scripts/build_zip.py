"""Baut dist/Voicebook-<version>.zip (ohne runtime/ und data/).

    python scripts/build_zip.py
"""

from __future__ import annotations

import re
import subprocess
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CRLF = {".bat", ".cmd", ".ps1"}


def main() -> None:
    version = re.search(r'__version__ = "([^"]+)"', (ROOT / "voicebook/__init__.py").read_text()).group(1)
    files = subprocess.run(["git", "ls-files"], cwd=ROOT, capture_output=True, text=True, check=True).stdout.split()
    skip = (".github/", "tests/", ".git")
    out = ROOT / "dist" / f"Voicebook-{version}.zip"
    out.parent.mkdir(exist_ok=True)
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        for f in files:
            if f.startswith(skip):
                continue
            data = (ROOT / f).read_bytes()
            if Path(f).suffix in CRLF:  # Windows-Skripte brauchen CRLF
                data = data.replace(b"\r\n", b"\n").replace(b"\n", b"\r\n")
            z.writestr(f"Voicebook/{f}", data)
    print(out)


if __name__ == "__main__":
    sys.exit(main())
