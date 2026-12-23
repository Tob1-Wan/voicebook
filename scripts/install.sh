#!/usr/bin/env bash
#  Voicebook One-Click-Installer (Linux, x86_64 mit PipeWire oder PulseAudio)
#
#  Legt alles im Voicebook-Ordner an:
#    runtime/uv/       uv (Paketmanager)
#    runtime/python/   eigenes Python 3.12 inkl. aller Pakete
#    data/models/      KI-Modelle (Hugging-Face-Cache)
#
#  Außerhalb des Ordners nur nach Rückfrage (steht danach in install-state.json,
#  Deinstallieren.sh macht es rückgängig):
#    pulseaudio-utils / libpulse   Programme pactl, parec, pacat, falls sie fehlen
#    Gruppe "input"                Tastenkombis überall, auch unter Wayland
#
#  Parameter:
#    --skip-models   Modelle nicht vorab herunterladen (passiert sonst beim ersten Vertonen)
#    --reinstall     runtime/ löschen und neu aufsetzen
#    --hotkeys       nur Tastenkombis für Wayland einrichten (Gruppe "input")
set -uo pipefail

ROOT="$(dirname "$(dirname "$(readlink -f "$0")")")"
RUNTIME="$ROOT/runtime"
UV="$RUNTIME/uv/uv"
PYDIR="$RUNTIME/python"
PY="$PYDIR/bin/python3"
STATE="$ROOT/install-state.json"

SKIP_MODELS=0 REINSTALL=0 HOTKEYS_ONLY=0
for a in "$@"; do
  case "$a" in
    --skip-models) SKIP_MODELS=1 ;;
    --reinstall) REINSTALL=1 ;;
    --hotkeys) HOTKEYS_ONLY=1 ;;
    *) echo "Unbekannter Parameter: $a (erlaubt: --skip-models, --reinstall, --hotkeys)"; exit 2 ;;
  esac
done

step() { printf '\n\033[36m==> %s\033[0m\n' "$1"; }
warn() { printf '\033[33m%s\033[0m\n' "$1"; }
fail() { printf '\n\033[31mFEHLER: %s\033[0m\n' "$1"; exit 1; }
ask() {  # Frage mit Standard "nein"; ohne Terminal immer nein
  [ -t 0 ] || return 1
  local r; read -rp "$1 [j/N] " r; [[ "$r" =~ ^[jJyY] ]]
}
fetch() {  # URL Zieldatei
  if command -v curl >/dev/null; then curl -fL --retry 3 -sS -o "$2" "$1"
  elif command -v wget >/dev/null; then wget -q -O "$2" "$1"
  else fail "Bitte curl oder wget installieren."; fi
}
save_state() {  # Schlüssel Wert
  "$PY" - "$STATE" "$1" "$2" <<'PYEOF'
import json, pathlib, sys
p = pathlib.Path(sys.argv[1])
s = json.loads(p.read_text(encoding="utf-8-sig")) if p.exists() else {}
s[sys.argv[2]] = sys.argv[3]
p.write_text(json.dumps(s, indent=2), encoding="utf-8")
PYEOF
}

setup_hotkeys() {
  step "Tastenkombis für Wayland"
  local me; me="$(id -un)"
  if id -nG "$me" | tr ' ' '\n' | grep -qx input; then
    echo "Du bist schon in der Gruppe \"input\". Falls Kombis noch nicht gehen: einmal ab- und wieder anmelden."
    return 0
  fi
  echo "Wayland lässt Programme keine globalen Tastenkombis abfragen. Voicebook kann die Tastatur"
  echo "stattdessen direkt lesen, wenn dein Benutzer in der Gruppe \"input\" ist."
  warn "Wichtig: Danach dürfen ALLE Programme deines Benutzers Tastatureingaben mitlesen, nicht nur Voicebook."
  if ask "Benutzer \"$me\" zur Gruppe \"input\" hinzufügen (fragt nach dem Passwort)?"; then
    if sudo usermod -aG input "$me"; then
      save_state input_group "$me"
      echo "Erledigt. Bitte einmal ab- und wieder anmelden."
    else
      warn "Hat nicht geklappt."
    fi
  else
    echo "Übersprungen. Später nachholen: ./Installieren.sh --hotkeys"
  fi
}

if [ "$(id -u)" = 0 ]; then
  warn "Bitte ohne sudo starten. Voicebook gehört sonst root und findet deinen Ton nicht."
fi
if [ "$HOTKEYS_ONLY" = 1 ]; then
  [ -x "$PY" ] || fail "Bitte zuerst ./Installieren.sh ohne Parameter ausführen."
  setup_hotkeys
  exit 0
fi

printf '\033[32mVoicebook Installation in %s\033[0m\n' "$ROOT"
case "$(uname -m)" in
  x86_64) UV_ARCH=x86_64 ;;
  *) fail "Voicebook unterstützt unter Linux nur x86_64 (gefunden: $(uname -m))." ;;
esac

export UV_CACHE_DIR="$RUNTIME/cache" UV_PYTHON_INSTALL_DIR="$RUNTIME/pythons" UV_LINK_MODE=copy UV_HTTP_TIMEOUT=300
export HF_HOME="$ROOT/data/models" MODELSCOPE_CACHE="$ROOT/data/models/modelscope" TORCH_HOME="$ROOT/data/models/torch"
export XDG_CACHE_HOME="$RUNTIME/cache"

if [ "$REINSTALL" = 1 ] && [ -d "$RUNTIME" ]; then
  step "Entferne alte Laufzeit"
  rm -rf "$RUNTIME"
fi
mkdir -p "$RUNTIME" "$ROOT/data" || fail "Der Ordner ist nicht beschreibbar."

# --- 1. uv ------------------------------------------------------------------
if [ ! -x "$UV" ]; then
  step "Lade uv herunter"
  mkdir -p "$RUNTIME/uv"
  fetch "https://github.com/astral-sh/uv/releases/latest/download/uv-$UV_ARCH-unknown-linux-gnu.tar.gz" "$RUNTIME/uv.tar.gz" \
    || fail "uv konnte nicht geladen werden (Internet?)."
  tar -xzf "$RUNTIME/uv.tar.gz" -C "$RUNTIME/uv" --strip-components=1 || fail "uv konnte nicht entpackt werden."
  rm -f "$RUNTIME/uv.tar.gz"
fi

# --- 2. Eigenes Python 3.12 -------------------------------------------------
if [ ! -x "$PY" ]; then
  step "Installiere portables Python 3.12"
  "$UV" python install 3.12 --no-bin || fail "Python-Installation fehlgeschlagen."
  found=""
  for d in "$UV_PYTHON_INSTALL_DIR"/cpython-3.12*; do
    [ ! -L "$d" ] && [ -x "$d/bin/python3" ] && found="$d" && break   # uv legt auch Verknüpfungen an
  done
  [ -n "$found" ] || fail "Installiertes Python nicht gefunden."
  mv "$found" "$PYDIR" && rm -rf "$UV_PYTHON_INSTALL_DIR"
fi
"$PY" -c "import sys; print('Python', sys.version.split()[0], 'in', sys.prefix)" \
  || fail "Portables Python startet nicht. Bitte mit --reinstall erneut versuchen."
find "$PYDIR" -name EXTERNALLY-MANAGED -delete

uv_pip() { "$UV" pip install --python "$PY" --break-system-packages "$@"; }

# --- 3. Audio-Programme (pactl, parec, pacat) ---------------------------------
if ! { command -v pactl && command -v parec && command -v pacat; } >/dev/null; then
  step "Audio-Programme pactl/parec/pacat fehlen"
  if command -v apt-get >/dev/null; then pkg=pulseaudio-utils; inst=(sudo apt-get install -y "$pkg")
  elif command -v dnf >/dev/null; then pkg=pulseaudio-utils; inst=(sudo dnf install -y "$pkg")
  elif command -v pacman >/dev/null; then pkg=libpulse; inst=(sudo pacman -S --needed --noconfirm "$pkg")
  elif command -v zypper >/dev/null; then pkg=pulseaudio-utils; inst=(sudo zypper install -y "$pkg")
  else pkg=""; fi
  if [ -n "$pkg" ] && ask "Paket \"$pkg\" jetzt installieren (${inst[*]})?"; then
    if "${inst[@]}"; then save_state audio_package "$pkg"; else warn "Paket konnte nicht installiert werden."; fi
  fi
  command -v pactl >/dev/null || warn "Ohne diese Programme gehen Mitschnitt und Soundboard nicht. Paket: pulseaudio-utils bzw. libpulse (Arch)."
fi

# --- 4. GPU erkennen und passendes PyTorch ---------------------------------
step "Erkenne Grafikkarte"
gpu="" ; driver=0
if command -v nvidia-smi >/dev/null; then
  line="$(nvidia-smi --query-gpu=name,driver_version --format=csv,noheader 2>/dev/null | head -n1)" || line=""
  if [[ "$line" == *,* ]]; then
    gpu="${line%%,*}"
    driver="$(sed 's/^[^0-9]*\([0-9]*\).*/\1/' <<<"${line##*,}")"
  fi
fi
candidates=()
if [ -n "$gpu" ]; then
  echo "Gefunden: $gpu (Treiber $driver)"
  [ "$driver" -ge 580 ] && candidates+=(cu130)
  [ "$driver" -ge 570 ] && candidates+=(cu128)
  if ! [[ "$gpu" =~ RTX\ *50[0-9][0-9]|Blackwell ]] && [ "$driver" -ge 560 ]; then candidates+=(cu126); fi
  [ ${#candidates[@]} -gt 0 ] || fail "Der NVIDIA-Treiber ($driver) ist zu alt. Bitte mindestens Version 570 installieren und erneut starten."
else
  warn "Keine NVIDIA-GPU (mit NVIDIA-Treiber) gefunden, installiere CPU-Version (sehr langsam)."
  candidates=(cpu)
fi

torch_ok=0
for c in "${candidates[@]}"; do
  step "Installiere PyTorch ($c)"
  if uv_pip torch torchaudio --index-url "https://download.pytorch.org/whl/$c"; then torch_ok=1; break; fi
  warn "PyTorch $c nicht verfügbar, versuche nächste Variante ..."
done
[ "$torch_ok" = 1 ] || fail "PyTorch konnte nicht installiert werden."

# torch/torchaudio festnageln, damit die restlichen Pakete sie nicht ersetzen
constraints="$RUNTIME/torch-constraints.txt"
"$PY" -c "import torch, torchaudio; print(f'torch=={torch.__version__}'); print(f'torchaudio=={torchaudio.__version__}')" \
  > "$constraints" || fail "PyTorch startet nicht."

# --- 5. Restliche Pakete -----------------------------------------------------
step "Installiere Voicebook-Pakete"
uv_pip -r "$ROOT/requirements/base.txt" -r "$ROOT/requirements/ml.txt" -c "$constraints" || fail "Paketinstallation fehlgeschlagen."

step "Installiere Emotionserkennung (optional)"
uv_pip -r "$ROOT/requirements/emotion.txt" -c "$constraints" \
  || warn "Emotionserkennung nicht installiert, Emotionen lassen sich dann nur manuell setzen."

# --- 6. Test -----------------------------------------------------------------
step "Prüfe GPU in PyTorch"
"$PY" - <<'PYEOF' || fail "PyTorch-GPU-Test fehlgeschlagen. Treiber aktualisieren und mit --reinstall erneut versuchen."
import torch
print('PyTorch', torch.__version__, '| CUDA', torch.version.cuda)
if torch.cuda.is_available():
    p = torch.cuda.get_device_properties(0)
    print('GPU OK:', p.name, f'{p.total_memory/1024**3:.1f} GB', f'sm_{p.major}{p.minor}')
    torch.ones(1, device='cuda').add_(1)  # echter Kernel-Test (schlägt bei falschem Build fehl)
else:
    print('Keine CUDA-GPU nutzbar, Voicebook läuft auf der CPU.')
PYEOF

# --- 7. Modelle vorab laden -------------------------------------------------
if [ "$SKIP_MODELS" = 0 ]; then
  step "Lade KI-Modelle (einmalig, einige GB): Qwen3-TTS, Whisper, emotion2vec, Demucs"
  (cd "$ROOT" && VOICEBOOK_ROOT="$ROOT" "$PY" -m voicebook.prefetch) \
    || warn "Modell-Download unvollständig, fehlende Modelle werden beim ersten Gebrauch geladen."
fi

# --- 8. Tastenkombis ----------------------------------------------------------
if [ "${XDG_SESSION_TYPE:-}" = wayland ] || [ -n "${WAYLAND_DISPLAY:-}" ]; then setup_hotkeys; fi

rm -rf "$UV_CACHE_DIR"   # spart mehrere GB
printf '\n\033[32mFertig! Voicebook mit ./Starten.sh öffnen.\033[0m\n'
