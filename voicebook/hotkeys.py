"""Tastenkombinationen: einheitliches Format, Prüfung, Windows-Keycodes.

Format: Modifier in fester Reihenfolge, dann genau eine Haupttaste, getrennt mit "+":
    "Ctrl+Shift+F1", "Alt+Numpad3", "Ctrl+Alt+K", "F13"
Die Namen der Haupttasten entsprechen `KeyboardEvent.code` im Browser
("KeyA" -> "A", "Digit1" -> "1"), damit die WebUI sie direkt aufnehmen kann.
Die globale Registrierung machen playback/hotkeys_win.py (nutzt `to_vk`) und playback/hotkeys_linux.py.
"""

from __future__ import annotations

MODIFIERS = ("Ctrl", "Alt", "Shift", "Win")
_MOD_ALIASES = {"ctrl": "Ctrl", "control": "Ctrl", "strg": "Ctrl", "alt": "Alt", "shift": "Shift",
                "win": "Win", "meta": "Win", "super": "Win"}
# Windows MOD_* Flags für RegisterHotKey
MOD_FLAGS = {"Alt": 0x0001, "Ctrl": 0x0002, "Shift": 0x0004, "Win": 0x0008}

_VK: dict[str, int] = {}
_VK.update({chr(c): c for c in range(ord("A"), ord("Z") + 1)})
_VK.update({str(d): 0x30 + d for d in range(10)})
_VK.update({f"F{n}": 0x6F + n for n in range(1, 25)})
_VK.update({f"Numpad{d}": 0x60 + d for d in range(10)})
_VK.update({
    "NumpadMultiply": 0x6A, "NumpadAdd": 0x6B, "NumpadSubtract": 0x6D, "NumpadDecimal": 0x6E,
    "NumpadDivide": 0x6F, "Space": 0x20, "Enter": 0x0D, "Tab": 0x09, "Backspace": 0x08,
    "Insert": 0x2D, "Delete": 0x2E, "Home": 0x24, "End": 0x23, "PageUp": 0x21, "PageDown": 0x22,
    "ArrowLeft": 0x25, "ArrowUp": 0x26, "ArrowRight": 0x27, "ArrowDown": 0x28,
    "Pause": 0x13, "ScrollLock": 0x91, "PrintScreen": 0x2C,
    "Minus": 0xBD, "Equal": 0xBB, "Comma": 0xBC, "Period": 0xBE, "Slash": 0xBF, "Backslash": 0xDC,
    "Semicolon": 0xBA, "Quote": 0xDE, "BracketLeft": 0xDB, "BracketRight": 0xDD, "Backquote": 0xC0,
    "IntlBackslash": 0xE2,
})

# Tasten, die allein gedrückt werden dürfen, ohne beim Tippen/Zocken zu stören
_SOLO_OK = {f"F{n}" for n in range(1, 25)} | {f"Numpad{d}" for d in range(10)} | {
    "NumpadMultiply", "NumpadAdd", "NumpadSubtract", "NumpadDecimal", "NumpadDivide",
    "Pause", "ScrollLock", "Insert", "Home", "End", "PageUp", "PageDown"}

# Vom System belegt oder gefährlich
_RESERVED = {"Alt+F4", "Alt+Tab", "Ctrl+Alt+Delete", "Ctrl+Shift+Escape", "Alt+Escape", "Ctrl+Escape",
             "Win+L", "Win+D", "Win+R", "Win+E", "Win+Tab", "Ctrl+C", "Ctrl+V", "Ctrl+X", "Ctrl+Z",
             "Ctrl+A", "Ctrl+S", "F12"}


class HotkeyError(ValueError):
    pass


def _key_name(raw: str) -> str:
    k = raw.strip()
    if k.startswith("Key") and len(k) == 4:
        k = k[3]
    elif k.startswith("Digit") and len(k) == 6:
        k = k[5]
    elif len(k) == 1:
        k = k.upper()
    elif k.lower().startswith("f") and k[1:].isdigit():
        k = "F" + k[1:]
    return k


def normalize(combo: str) -> str:
    """Bringt eine Kombi in das einheitliche Format und prüft sie."""
    if not combo or not combo.strip():
        raise HotkeyError("Leere Tastenkombination")
    parts = [p for p in combo.replace(" ", "").split("+") if p]
    mods: set[str] = set()
    keys: list[str] = []
    for p in parts:
        m = _MOD_ALIASES.get(p.lower()) or _MOD_ALIASES.get(p.lower().removesuffix("left").removesuffix("right"))
        if m:
            mods.add(m)
        else:
            keys.append(_key_name(p))
    if len(keys) != 1:
        raise HotkeyError("Eine Kombi braucht genau eine Haupttaste (z. B. Strg+Shift+1)")
    key = keys[0]
    if key not in _VK:
        raise HotkeyError(f"Taste '{key}' wird nicht unterstützt")
    out = "+".join([m for m in MODIFIERS if m in mods] + [key])
    if not mods and key not in _SOLO_OK:
        raise HotkeyError(f"'{key}' allein würde beim Tippen und Zocken auslösen. Bitte mit Strg/Alt/Shift kombinieren.")
    if mods == {"Shift"} and key not in _SOLO_OK:
        raise HotkeyError("Shift + Buchstabe/Zahl ist ein normales Großschreiben. Bitte Strg oder Alt dazunehmen.")
    if out in _RESERVED:
        raise HotkeyError(f"{out} ist vom System oder von Programmen belegt")
    return out


def to_vk(combo: str) -> tuple[int, int]:
    """(MOD-Flags, Virtual-Key) für RegisterHotKey."""
    parts = normalize(combo).split("+")
    flags = 0
    for m in parts[:-1]:
        flags |= MOD_FLAGS[m]
    return flags, _VK[parts[-1]]
