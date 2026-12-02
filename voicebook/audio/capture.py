"""Discord-Mitschnitt per Prozess-Loopback (nur der Discord-Prozess, kein Spiel-Sound).

Kommt in Schritt 2. Geplant: Windows-API `ActivateAudioInterfaceAsync` mit
`AUDIOCLIENT_ACTIVATION_TYPE_PROCESS_LOOPBACK` (ab Windows 10 2004), Ziel ist
der Prozessbaum von Discord.exe. Kein Bot, keine Aktion der anderen nötig.
"""

from __future__ import annotations

import sys


def find_discord_pids() -> list[int]:
    import psutil

    names = {"discord.exe", "discordptb.exe", "discordcanary.exe"}
    return [p.pid for p in psutil.process_iter(["name"]) if (p.info["name"] or "").lower() in names]


def is_supported() -> bool:
    return sys.platform == "win32"


class CaptureNotImplemented(RuntimeError):
    pass


def start_capture(*_args, **_kwargs):
    raise CaptureNotImplemented("Discord-Mitschnitt kommt in Schritt 2.")
