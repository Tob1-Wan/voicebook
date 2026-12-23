#!/usr/bin/env bash
#  Voicebook Deinstallation (Linux)
#
#  Macht rückgängig, was Voicebook AUSSERHALB seines Ordners verändert hat:
#    virtuelles Kabel + Mikrofon   werden entfernt
#    Gruppe "input"                nur, wenn der Installer dich hinzugefügt hat
#    pulseaudio-utils / libpulse   nur, wenn vom Installer installiert, nach Rückfrage
#
#  Alles andere liegt im Ordner selbst. Den löschst du danach einfach.
set -uo pipefail
ROOT="$(dirname "$(dirname "$(readlink -f "$0")")")"
PYDIR="$ROOT/runtime/python"
PY="$PYDIR/bin/python3"
STATE="$ROOT/install-state.json"

step() { printf '\n\033[36m==> %s\033[0m\n' "$1"; }
state_get() { [ -f "$STATE" ] && sed -n "s/.*\"$1\": *\"\([^\"]*\)\".*/\1/p" "$STATE" | head -n1; }
state_del() {
  [ -x "$PY" ] || return 0
  "$PY" - "$STATE" "$1" <<'PYEOF'
import json, pathlib, sys
p = pathlib.Path(sys.argv[1])
s = json.loads(p.read_text(encoding="utf-8-sig"))
s.pop(sys.argv[2], None)
p.write_text(json.dumps(s, indent=2), encoding="utf-8") if s else p.unlink()
PYEOF
}

printf '\033[32mVoicebook Deinstallation (%s)\033[0m\n' "$ROOT"

step "Beende Voicebook, falls es läuft"
for p in /proc/[0-9]*; do
  exe="$(readlink "$p/exe" 2>/dev/null)" || continue
  case "$exe" in "$PYDIR"/*) kill "${p#/proc/}" 2>/dev/null && echo "Beendet: PID ${p#/proc/}" ;; esac
done
sleep 1

step "Entferne virtuelles Kabel"
if command -v pactl >/dev/null; then
  LC_ALL=C pactl list short modules 2>/dev/null | grep -E 'source_name=voicebook_mic|sink_name=voicebook_cable' | sort -rn | cut -f1 |
    while read -r id; do pactl unload-module "$id" && echo "Entfernt: Modul $id"; done
fi

user="$(state_get input_group)"
if [ -n "$user" ]; then
  step "Entferne \"$user\" aus der Gruppe \"input\" (fragt nach dem Passwort)"
  if sudo gpasswd -d "$user" input; then state_del input_group; fi
fi

pkg="$(state_get audio_package)"
if [ -n "$pkg" ]; then
  step "Paket \"$pkg\""
  echo "Voicebook hat es installiert, andere Programme können es inzwischen aber auch nutzen."
  r=""; [ -t 0 ] && read -rp "Trotzdem entfernen? [j/N] " r
  if [[ "$r" =~ ^[jJyY] ]]; then
    if command -v apt-get >/dev/null; then sudo apt-get remove "$pkg"
    elif command -v dnf >/dev/null; then sudo dnf remove "$pkg"
    elif command -v pacman >/dev/null; then sudo pacman -R "$pkg"
    elif command -v zypper >/dev/null; then sudo zypper remove "$pkg"
    fi && state_del audio_package
  else
    echo "\"$pkg\" bleibt installiert."
  fi
fi

printf '\n\033[32mFertig. Jetzt kannst du den Ordner löschen:\033[0m\n  %s\n' "$ROOT"
echo "Darin liegen auch deine Aufnahmen, Stimmen und Sounds (data/). Vorher sichern, falls du sie behalten willst."
echo "In Discord ggf. das Eingabegerät wieder auf dein Headset stellen."
