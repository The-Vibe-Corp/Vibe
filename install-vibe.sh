#!/usr/bin/env bash
# Kompatibler Einstieg für Linux: installiert/aktualisiert vibe ohne Rückfragen.
# Der eigentliche, plattformübergreifende Setup liegt in scripts/setup-vibe.py.
# Ohne VIBE gilt der dokumentierte Standard ~/vibe-workspace; ein gesetztes
# VIBE hat weiterhin immer Vorrang. "$@" wird unverändert durchgereicht
# (z. B. --no-start).
set -e
KIT="$(cd "$(dirname "$0")" && pwd)"
if [ -n "${VIBE:-}" ]; then
  exec python3 "$KIT/scripts/setup-vibe.py" --yes --update --vibe "$VIBE" --source "$KIT" "$@"
fi
exec python3 "$KIT/scripts/setup-vibe.py" --yes --update --source "$KIT" "$@"
