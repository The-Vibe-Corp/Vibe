#!/usr/bin/env bash
# Allgemeiner Paket-Läufer. Aufruf: vibe-run.sh <projektordner> [agent] [modell]
#
# GH-150/GH-182: Die Logik liegt im Paket src/vibe (vibe_runner.py sowie
# vibe_runner_git.py und vibe_runner_tmux.py). Dieses Skript findet nur den
# Interpreter, reicht Argumente und Umgebung unverändert weiter und übernimmt
# den Exit-Code.
set -u
SCRIPT_SOURCE="${BASH_SOURCE[0]}"
SCRIPT_DIR="${SCRIPT_SOURCE%/*}"
if [ "$SCRIPT_DIR" = "$SCRIPT_SOURCE" ]; then
    SCRIPT_DIR="."
fi
SOURCE_DIR="$SCRIPT_DIR/../src"
RUNNER="$SOURCE_DIR/vibe/vibe_runner.py"
if [ ! -f "$RUNNER" ]; then
    echo "ABBRUCH: $RUNNER fehlt. Installation aktualisieren (Setup --update)." >&2
    exit 2
fi
if command -v python3 >/dev/null 2>&1; then
    PYTHON=python3
elif command -v python >/dev/null 2>&1; then
    PYTHON=python
else
    echo "ABBRUCH: python3 fehlt. Installation aktualisieren (Setup --update)." >&2
    exit 2
fi
export PYTHONPATH="$SOURCE_DIR${PYTHONPATH:+:$PYTHONPATH}"
exec "$PYTHON" -m vibe.vibe_runner "$@"
