"""Start: python -m voicebook"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import threading
import webbrowser

from . import paths  # setzt die Cache-Ordner, bevor irgendetwas anderes lädt

import uvicorn  # noqa: E402

from . import settings  # noqa: E402
from .server import create_app


def _setup_logging() -> None:
    import logging  # noqa: PLC0415
    from logging.handlers import RotatingFileHandler  # noqa: PLC0415

    fh = RotatingFileHandler(paths.DATA_DIR / "voicebook.log", maxBytes=2_000_000, backupCount=2, encoding="utf-8")
    fh.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
    logging.basicConfig(level=logging.INFO, handlers=[fh, logging.StreamHandler()])


START_SCRIPT = "Starten.sh" if sys.platform.startswith("linux") else "Starten.bat"


def _open_browser(url: str) -> None:
    if sys.platform.startswith("linux") and shutil.which("xdg-open"):
        # Unsere Cache-Ordner gelten nur für Voicebook, nicht für einen dadurch gestarteten Browser
        env = {k: v for k, v in os.environ.items() if v != str(paths.CACHE_ENV.get(k))}
        subprocess.Popen(["xdg-open", url], env=env, start_new_session=True,
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    else:
        webbrowser.open(url)


def main() -> None:
    paths.ensure_dirs()
    _setup_logging()
    cfg = settings.load()
    url = f"http://{cfg['host']}:{cfg['port']}"
    import socket  # noqa: PLC0415

    with socket.socket() as sock:
        if sock.connect_ex((cfg["host"], cfg["port"])) == 0:
            print(f"Auf {url} läuft schon ein Voicebook (evtl. eine alte Version).")
            print(f"Bitte das andere Voicebook-Fenster schließen und {START_SCRIPT} erneut ausführen.")
            raise SystemExit(1)
    print(f"Voicebook läuft auf {url}  (Fenster offen lassen, Strg+C beendet)")
    if cfg["open_browser"]:
        threading.Timer(1.5, lambda: _open_browser(url)).start()
    uvicorn.run(create_app(), host=cfg["host"], port=cfg["port"], log_level="warning")


if __name__ == "__main__":
    main()
