#!/usr/bin/env python3
"""Nutzungstexte, Zeitgrenzen und Editor-Aufruf der CLI (CORE-104).

Die Texte gehören zur Kommandooberfläche und nicht in den gemeinsamen
Laufzeitkern. ``vibe_gates`` bleibt optional, damit eine Teilinstallation
ohne dieses Modul weiterhin startet.
"""

import os
import shutil
import subprocess
from types import ModuleType
from typing import Optional

vibe_gates: Optional[ModuleType]
try:  # AP10: Ältere Installationen ohne vibe_gates.py dürfen weiterhin starten.
    from vibe import vibe_gates
except ImportError:  # pragma: no cover - unvollständige Installation
    vibe_gates = None

GATES_USAGE = (
    "Aufruf: vibe gates [--project <projekt>] [status] "
    "[<schranke> <wert>]  Schranken: " + ", ".join(vibe_gates.DEFAULTS)
    if vibe_gates
    else "Aufruf: vibe gates — vibe_gates.py fehlt in der Installation"
)

UI_PASSWORD_USAGE = "Aufruf: vibe ui password [set [--stdin]|clear|status]"

ASK_DEFAULT_TIMEOUT = 90.0

ASK_AUTONOMOUS_HINT = (
    "Der Nutzer ist nicht erreichbar. Entscheide selbst und "
    "dokumentiere die Entscheidung in deinem Abschlussbericht."
)


def _editor(path):
    ed = os.environ.get("EDITOR") or shutil.which("nano") or shutil.which("vi") or "vi"
    subprocess.run([ed, path])
