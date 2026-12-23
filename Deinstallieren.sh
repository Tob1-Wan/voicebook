#!/usr/bin/env bash
# Voicebook - entfernt alles, was die Installation außerhalb dieses Ordners verändert hat.
# Danach kannst du den Ordner einfach löschen.
exec bash "$(dirname "$(readlink -f "$0")")/scripts/uninstall.sh" "$@"
