"""Start: python -m voicebook"""

from __future__ import annotations

import threading
import webbrowser

from . import paths  # setzt die Cache-Ordner, bevor irgendetwas anderes lädt

import uvicorn  # noqa: E402

from . import settings  # noqa: E402
from .server import create_app


def main() -> None:
    paths.ensure_dirs()
    cfg = settings.load()
    url = f"http://{cfg['host']}:{cfg['port']}"
    print(f"Voicebook läuft auf {url}  (Fenster offen lassen, Strg+C beendet)")
    if cfg["open_browser"]:
        threading.Timer(1.5, lambda: webbrowser.open(url)).start()
    uvicorn.run(create_app(), host=cfg["host"], port=cfg["port"], log_level="warning")


if __name__ == "__main__":
    main()
