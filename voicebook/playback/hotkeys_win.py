"""Globale Tastenkombis unter Windows (RegisterHotKey), funktionieren auch,
wenn ein Spiel im Vordergrund ist. Keine Adminrechte, kein Tastatur-Hook.

Hinweis: Eine registrierte Kombi wird von Windows abgefangen und kommt nicht
mehr beim Spiel an. Deshalb lieber Kombis wählen, die das Spiel nicht nutzt.
"""

from __future__ import annotations

import ctypes
import logging
import sys
import threading
from typing import Callable

from .. import hotkeys

log = logging.getLogger(__name__)
WM_HOTKEY = 0x0312
WM_APP_RELOAD = 0x8000 + 1
WM_QUIT = 0x0012
MOD_NOREPEAT = 0x4000


class HotkeyListener:
    def __init__(self, on_hotkey: Callable[[str], None]) -> None:
        self.on_hotkey = on_hotkey
        self._combos: list[str] = []
        self._thread: threading.Thread | None = None
        self._thread_id: int | None = None
        self._ready = threading.Event()
        self.registered: dict[str, bool] = {}  # Kombi -> erfolgreich registriert?

    @staticmethod
    def supported() -> bool:
        return sys.platform == "win32"

    def set_combos(self, combos: list[str]) -> None:
        self._combos = sorted(set(c for c in combos if c))
        if not self.supported():
            return
        if self._thread is None:
            self._thread = threading.Thread(target=self._run, daemon=True, name="hotkeys")
            self._thread.start()
            self._ready.wait(2)
        else:
            ctypes.windll.user32.PostThreadMessageW(self._thread_id, WM_APP_RELOAD, 0, 0)

    def stop(self) -> None:
        if self._thread_id:
            ctypes.windll.user32.PostThreadMessageW(self._thread_id, WM_QUIT, 0, 0)

    def _register_all(self, user32, ids: dict[int, str]) -> None:
        for hid in list(ids):
            user32.UnregisterHotKey(None, hid)
        ids.clear()
        self.registered = {}
        for n, combo in enumerate(self._combos, start=1):
            try:
                mods, vk = hotkeys.to_vk(combo)
            except hotkeys.HotkeyError:
                self.registered[combo] = False
                continue
            ok = bool(user32.RegisterHotKey(None, n, mods | MOD_NOREPEAT, vk))
            self.registered[combo] = ok
            if ok:
                ids[n] = combo
            else:
                log.warning("Kombi %s ist schon von einem anderen Programm belegt", combo)

    def _run(self) -> None:
        from ctypes import wintypes  # noqa: PLC0415

        user32 = ctypes.windll.user32
        kernel32 = ctypes.windll.kernel32
        self._thread_id = kernel32.GetCurrentThreadId()
        msg = wintypes.MSG()
        # Message-Queue anlegen, bevor andere Threads Nachrichten schicken
        user32.PeekMessageW(ctypes.byref(msg), None, 0, 0, 0)
        ids: dict[int, str] = {}
        self._register_all(user32, ids)
        self._ready.set()
        while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
            if msg.message == WM_HOTKEY and msg.wParam in ids:
                try:
                    self.on_hotkey(ids[msg.wParam])
                except Exception:  # noqa: BLE001
                    log.exception("Fehler beim Auslösen von %s", ids.get(msg.wParam))
            elif msg.message == WM_APP_RELOAD:
                self._register_all(user32, ids)
        for hid in ids:
            user32.UnregisterHotKey(None, hid)
