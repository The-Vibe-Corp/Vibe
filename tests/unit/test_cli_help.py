"""CLI-Hilfe: ``vibe --help`` liefert die vollständige Befehlsübersicht.

Aufruf: python3 -m unittest tests.unit.test_cli_help -v

Der Test beobachtet den echten Prozess (``python3 bin/vibe ...``) in einer
isolierten Umgebung: temporäres HOME sowie eigene Laufzeit-, Zustands- und
Datenordner, ``VIBE_NO_CONTAINER=1``. So bleibt die laufende Installation
unberührt und das Ergebnis hängt nur an der beobachtbaren Ausgabe.
"""

import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from tests.unit.fixture_support import cleanup_temporary

REPO = Path(__file__).resolve().parents[2]
CLI = REPO / "bin" / "vibe"

# Dokumentierte Befehle, die eine vollständige Übersicht zeigen muss. Die
# Auswahl deckt die Hauptbereiche ab (Projekte, Läufe, Prüfung, Umgebung)
# und ist bewusst eine Teilmenge — nicht jede Zeile der Übersicht.
DOCUMENTED_COMMANDS = (
    "vibe list",
    "vibe status",
    "vibe remote-clone",
    "vibe run",
    "vibe verify",
    "vibe agents",
    "vibe models",
    "vibe mcp",
    "vibe doctor",
)

# Die frühere Kurzfassung (nur der Modul-Docstring der CLI) umfasste zwei
# Zeilen. Eine echte Übersicht ist deutlich länger.
SHORT_FALLBACK_MAX_LINES = 3


class CliHelpTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(cleanup_temporary, self.tmp)
        base = Path(self.tmp.name)
        self.home = base / "home"
        self.home.mkdir()

    def run_cli(self, *args):
        """Führt ``bin/vibe`` mit isolierter Umgebung aus."""
        env = dict(os.environ)
        for key in (
            "VIBE",
            "VIBE_UI_BIND",
            "VIBE_UI_PORT",
            "VIBE_OPENCODE_PORT",
            "VIBE_INSTALL",
            "VIBE_PROFILE",
            "VIBE_AGENTS_DIR",
            "VIBE_CONFIG_FILE",
            "VIBE_CONFIG_DIR",
            "VIBE_STORAGE_LOCK_DIR",
            "VIBE_CONTAINER",
            "VIBE_MANAGED",
            "VIBE_RUN_ID",
            "VIBE_SESSION",
            "VIBE_LOGNAME",
        ):
            env.pop(key, None)
        env.update(
            HOME=str(self.home),
            VIBE=str(Path(self.tmp.name) / "vibe"),
            VIBE_RUNTIME=str(Path(self.tmp.name) / "runtime"),
            VIBE_STATE=str(Path(self.tmp.name) / "state"),
            VIBE_DATA=str(Path(self.tmp.name) / "data"),
            VIBE_NO_CONTAINER="1",
        )
        return subprocess.run(
            [sys.executable, str(CLI), *args],
            cwd=str(REPO),
            env=env,
            capture_output=True,
            text=True,
            timeout=120,
        )

    def assert_command_overview(self, output):
        missing = [command for command in DOCUMENTED_COMMANDS if command not in output]
        self.assertEqual(
            [],
            missing,
            "CLI-Übersicht ohne dokumentierte Befehle: %r\nAusgabe:\n%s"
            % (missing, output),
        )
        lines = [line for line in output.splitlines() if line.strip()]
        self.assertGreater(
            len(lines),
            SHORT_FALLBACK_MAX_LINES,
            "CLI-Hilfe zeigt nur die kurze Fallback-Fassung:\n%s" % output,
        )

    def test_help_lists_documented_commands(self):
        result = self.run_cli("--help")
        self.assertEqual(0, result.returncode, result.stderr)
        self.assert_command_overview(result.stdout)

    def test_unknown_command_prints_command_overview(self):
        result = self.run_cli("gibt-es-nicht")
        self.assertEqual(0, result.returncode, result.stderr)
        self.assert_command_overview(result.stdout)

    def test_help_lists_ui_status_action(self):
        result = self.run_cli("--help")
        self.assertEqual(0, result.returncode, result.stderr)
        lines = [
            line for line in result.stdout.splitlines()
            if line.strip().startswith("vibe ui [")
        ]
        self.assertTrue(lines, "CLI-Übersicht ohne vibe-ui-Zeile:\n" + result.stdout)
        self.assertIn(
            "status",
            lines[0],
            "Die vibe-ui-Nutzung muss die Status-Aktion nennen",
        )


if __name__ == "__main__":
    unittest.main()
