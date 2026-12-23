#!/usr/bin/env bash
# Voicebook starten (öffnet die WebUI im Browser)
cd "$(dirname "$(readlink -f "$0")")" || exit 1
PY="runtime/python/bin/python3"
if [ ! -x "$PY" ]; then
  echo "Voicebook ist auf diesem PC noch nicht installiert."
  echo "Bitte zuerst ./Installieren.sh ausführen."
  exit 1
fi
export VOICEBOOK_ROOT="$PWD"
exec "$PY" -m voicebook
