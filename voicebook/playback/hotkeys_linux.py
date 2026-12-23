"""Globale Tastenkombis unter Linux. Zwei Wege, der beste verfügbare wird genommen:

1. evdev: liest die Tastatur direkt (/dev/input). Geht überall, auch unter Wayland und in
   Vollbild-Spielen. Braucht Leserechte (Gruppe "input", richtet Installieren.sh auf Wunsch ein).
2. X11: XGrabKey, ohne besondere Rechte. Unter Wayland löst das nur aus, solange ein
   X11-Programm (z. B. ein Proton-Spiel) im Vordergrund ist.

Die Tasten sind Positionen (wie `KeyboardEvent.code` im Browser), das Tastaturlayout ist also egal.
"""

from __future__ import annotations

import logging
import os
import re
import select
import struct
import threading
from pathlib import Path
from typing import Callable

from .. import hotkeys

log = logging.getLogger(__name__)

# Linux-Keycodes (input-event-codes.h). X11-Keycode = dieser Wert + 8.
KEYS: dict[str, int] = {}
for _start, _row in ((2, "1234567890"), (16, "QWERTYUIOP"), (30, "ASDFGHJKL"), (44, "ZXCVBNM")):
    KEYS.update({c: _start + i for i, c in enumerate(_row)})
KEYS.update({f"F{n}": 58 + n for n in range(1, 11)})
KEYS.update({"F11": 87, "F12": 88, **{f"F{n}": 170 + n for n in range(13, 25)}})
KEYS.update({f"Numpad{d}": c for d, c in zip("7894561230", (71, 72, 73, 75, 76, 77, 79, 80, 81, 82))})
KEYS.update({
    "NumpadMultiply": 55, "NumpadSubtract": 74, "NumpadAdd": 78, "NumpadDecimal": 83, "NumpadDivide": 98,
    "Space": 57, "Enter": 28, "Tab": 15, "Backspace": 14, "Insert": 110, "Delete": 111, "Home": 102, "End": 107,
    "PageUp": 104, "PageDown": 109, "ArrowLeft": 105, "ArrowUp": 103, "ArrowRight": 106, "ArrowDown": 108,
    "Pause": 119, "ScrollLock": 70, "PrintScreen": 99, "Minus": 12, "Equal": 13, "Comma": 51, "Period": 52,
    "Slash": 53, "Backslash": 43, "Semicolon": 39, "Quote": 40, "BracketLeft": 26, "BracketRight": 27,
    "Backquote": 41, "IntlBackslash": 86,
})
MOD_KEYS = {29: "Ctrl", 97: "Ctrl", 56: "Alt", 100: "Alt", 42: "Shift", 54: "Shift", 125: "Win", 126: "Win"}
EVENT = struct.Struct("llHHi")  # struct input_event
EV_KEY = 1

WAYLAND_NOTE = ("Wayland: Kombis lösen nur aus, solange ein X11-Programm (z. B. ein Proton-Spiel) im Vordergrund ist. "
                "Für überall: „Installieren.sh --hotkeys“ ausführen, dann ab- und wieder anmelden.")


def parse(combo: str) -> tuple[frozenset[str], int]:
    """(Modifier, Linux-Keycode) einer Kombi."""
    *mods, key = hotkeys.normalize(combo).split("+")
    return frozenset(mods), KEYS[key]


def is_wayland() -> bool:
    return bool(os.environ.get("WAYLAND_DISPLAY")) or os.environ.get("XDG_SESSION_TYPE") == "wayland"


def keyboard_devices(listing: str) -> list[str]:
    """Tastaturen aus dem Inhalt von /proc/bus/input/devices."""
    return [f"/dev/input/{m.group(1)}" for ln in listing.splitlines()
            if ln.startswith("H: Handlers=") and "kbd" in ln.split("=", 1)[1].split()
            and (m := re.search(r"\b(event\d+)\b", ln))]


def _readable_keyboards() -> list[str]:
    try:
        devs = keyboard_devices(Path("/proc/bus/input/devices").read_text(errors="replace"))
    except OSError:
        return []
    return [d for d in devs if os.access(d, os.R_OK)]


class KeyState:
    """Verfolgt gedrückte Tasten (evdev) und meldet, wenn eine Kombi vollständig ist."""

    def __init__(self) -> None:
        self.combos: dict[tuple[frozenset[str], int], str] = {}
        self._down: dict[object, set[int]] = {}  # je Tastatur

    def event(self, dev: object, code: int, value: int) -> str | None:
        down = self._down.setdefault(dev, set())
        if value == 0:
            down.discard(code)
            return None
        if value != 1:  # 2 = Tastenwiederholung
            return None
        down.add(code)
        mods = frozenset(MOD_KEYS[c] for keys in self._down.values() for c in keys if c in MOD_KEYS)
        return self.combos.get((mods, code))

    def forget(self, dev: object) -> None:
        self._down.pop(dev, None)


class HotkeyListener:
    def __init__(self, on_hotkey: Callable[[str], None]) -> None:
        self.on_hotkey = on_hotkey
        self._combos: list[str] = []
        self._thread: threading.Thread | None = None
        self._wake_r, self._wake_w = os.pipe()
        self._stop = False
        self._applied = threading.Event()
        self.registered: dict[str, bool] = {}  # Kombi -> aktiv?
        self.backend = "evdev" if _readable_keyboards() else "x11" if os.environ.get("DISPLAY") else None

    def supported(self) -> bool:
        return self.backend is not None

    @property
    def note(self) -> str | None:
        """Hinweis für die WebUI, wenn Kombis nicht oder nur eingeschränkt gehen."""
        if self.backend == "evdev" or (self.backend == "x11" and not is_wayland()):
            return None
        if self.backend == "x11":
            return WAYLAND_NOTE
        return ("Tastenkombis sind nicht aktiv. „Installieren.sh --hotkeys“ ausführen, "
                "dann ab- und wieder anmelden.")

    def set_combos(self, combos: list[str]) -> None:
        self._combos = sorted({c for c in combos if c})
        if not self.supported():
            return
        self._applied.clear()
        if self._thread is None:
            target = self._run_evdev if self.backend == "evdev" else self._run_x11
            self._thread = threading.Thread(target=self._guarded, args=(target,), daemon=True, name="hotkeys")
            self._thread.start()
        else:
            os.write(self._wake_w, b"r")
        self._applied.wait(2)

    def stop(self) -> None:
        self._stop = True
        os.write(self._wake_w, b"q")
        if self._thread is not None:
            self._thread.join(2)

    def _guarded(self, target: Callable[[], None]) -> None:
        try:
            target()
        except Exception:  # noqa: BLE001
            log.exception("Tastenkombis (%s) nicht mehr aktiv", self.backend)
            self.backend = None
            self.registered = {}
            self._applied.set()

    def _fire(self, combo: str) -> None:
        try:
            self.on_hotkey(combo)
        except Exception:  # noqa: BLE001
            log.exception("Fehler beim Auslösen von %s", combo)

    def _parsed(self) -> dict[tuple[frozenset[str], int], str]:
        out = {}
        for c in self._combos:
            try:
                out[parse(c)] = c
            except (hotkeys.HotkeyError, KeyError):
                self.registered[c] = False
        return out

    # --- evdev ---------------------------------------------------------------------
    def _run_evdev(self) -> None:
        state = KeyState()
        fds: dict[int, str] = {}

        def reload() -> None:
            self.registered = {}
            state.combos = self._parsed()
            self.registered.update({c: True for c in state.combos.values()})
            self._applied.set()

        def drop(fd: int) -> None:
            os.close(fd)
            fds.pop(fd)
            state.forget(fd)

        reload()
        try:
            while not self._stop:
                for path in set(_readable_keyboards()) - set(fds.values()):  # auch später angesteckte Tastaturen
                    try:
                        fds[os.open(path, os.O_RDONLY | os.O_NONBLOCK)] = path
                    except OSError:
                        pass
                ready, _, _ = select.select([self._wake_r, *fds], [], [], 3)
                for fd in ready:
                    if fd == self._wake_r:
                        os.read(fd, 64)
                        reload()
                        continue
                    try:
                        data = os.read(fd, EVENT.size * 64)
                    except BlockingIOError:
                        continue
                    except OSError:  # Tastatur abgezogen
                        data = b""
                    if not data:
                        drop(fd)
                        continue
                    for _s, _us, typ, code, value in EVENT.iter_unpack(data[:len(data) // EVENT.size * EVENT.size]):
                        if typ == EV_KEY and (combo := state.event(fd, code, value)):
                            self._fire(combo)
        finally:
            for fd in list(fds):
                drop(fd)

    # --- X11 -----------------------------------------------------------------------
    def _run_x11(self) -> None:
        from Xlib import X, display, error  # noqa: PLC0415

        d = display.Display()
        root = d.screen().root
        flags = {"Ctrl": X.ControlMask, "Alt": X.Mod1Mask, "Shift": X.ShiftMask, "Win": X.Mod4Mask}
        relevant = sum(flags.values())
        locks = (0, X.LockMask, X.Mod2Mask, X.LockMask | X.Mod2Mask)  # Feststell-/Num-Taste egal
        active: dict[tuple[int, int], str] = {}

        def reload() -> None:
            root.ungrab_key(X.AnyKey, X.AnyModifier)
            active.clear()
            self.registered = {}
            for (mods, code), combo in self._parsed().items():
                mask, failed = sum(flags[m] for m in mods), error.CatchError(error.BadAccess)
                for lock in locks:
                    root.grab_key(code + 8, mask | lock, False, X.GrabModeAsync, X.GrabModeAsync, onerror=failed)
                d.sync()
                ok = failed.get_error() is None
                self.registered[combo] = ok
                if ok:
                    active[(code + 8, mask)] = combo
                else:
                    log.warning("Kombi %s ist schon von einem anderen Programm belegt", combo)
            self._applied.set()

        reload()
        released: dict[int, int] = {}
        while not self._stop:
            if not d.pending_events():
                ready, _, _ = select.select([self._wake_r, d.fileno()], [], [])
                if self._wake_r in ready:
                    os.read(self._wake_r, 64)
                    if not self._stop:
                        reload()
                    continue
                if not d.pending_events():
                    continue
            ev = d.next_event()
            if ev.type == X.KeyRelease:
                released[ev.detail] = ev.time
            elif ev.type == X.KeyPress:
                # Gedrückt halten erzeugt Release+Press mit gleichem Zeitstempel: kein neuer Druck
                if abs(ev.time - released.get(ev.detail, -1000)) <= 1:
                    continue
                combo = active.get((ev.detail, ev.state & relevant))
                if combo:
                    self._fire(combo)
        d.close()
