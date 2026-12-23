#!/usr/bin/env bash
# Voicebook - One-Click-Installation für Linux (einmal pro PC ausführen)
exec bash "$(dirname "$(readlink -f "$0")")/scripts/install.sh" "$@"
