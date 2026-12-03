"""Lokaler Git-Remote im Paketläufer (GH-161), Ende-zu-Ende.

Aufruf: python3 -m unittest tests.unit.test_local_git_runner -v

Der Test nutzt die AP9-Läuferfixture (echtes Git, Attrappen-Agent, isolierte
HOME/VIBE-Pfade). Ein Projekt ohne ``origin`` wird in einem Lauf über den
lokalen Bare-Remote abgeschlossen; es gibt keine Netz- oder Modellzugriffe.
"""

import re
import sys
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
# GH-150: Der Läufer liegt als Python-Modul vor; der Wrapper ist nur Einstieg.
RUNNER_SOURCE = REPO / "bin" / "vibe_runner.py"

sys.path.insert(0, str(Path(__file__).resolve().parent))
import runner_support as support  # noqa: E402

from tests.unit.test_github_runner import (  # noqa: E402
    AP9WiringFixture,
    RunnerFixtureMixin,
)


class LocalGitRunnerTest(RunnerFixtureMixin, AP9WiringFixture):
    """Ein sauberes lokales Projekt wird über das Bare-Repo geschlossen."""

    def test_clean_local_project_is_closed_through_the_bare_remote(self):
        project = self.make_project()
        data = self.root / "data"
        baseline_record = self.root / "baseline-paths.txt"

        result = self.run_runner(
            project,
            VIBE_DATA=str(data),
            FAKE_REQUIRE_BASELINE_SIBLING="1",
            FAKE_BASELINE_RECORD=str(baseline_record),
        )

        output = result.stdout + result.stderr
        self.assertEqual(result.returncode, 0, output)
        log = self.log(project)

        # 1. Bare-Repo unter VIBE_DATA angelegt, mit ``main`` geseedet, origin gesetzt.
        bares = list(data.glob("git/*/*.git"))
        self.assertEqual(len(bares), 1,
                         "Genau ein Bare-Repo unter VIBE_DATA erwartet:\n" + output)
        bare = bares[0]
        origin = support.git(project, "remote", "get-url", "origin").stdout.strip()
        self.assertIn(str(bare), origin.replace("file://", ""), origin)
        self.assertEqual(
            support.git(bare, "rev-parse", "--is-bare-repository").stdout.strip(),
            "true",
        )

        # 2. Nach dem Abschluss enthält der Bare-Integrationsbranch die Paketänderung.
        self.assertEqual(
            0,
            support.git(bare, "cat-file", "-e", "main:impl-F1.txt").returncode,
            "Paketstand fehlt im Bare-Repo:\n" + log,
        )
        self.assertEqual(
            support.git(project, "rev-parse", "HEAD").stdout.strip(),
            support.git(bare, "rev-parse", "main").stdout.strip(),
            "Der Integrationsstand muss dem Bare-Branch entsprechen",
        )

        # 3. Arbeitskopie, Branch, Registry und Baseline sind aufgeräumt.
        self.assertEqual([], self.worktrees(),
                         "Arbeitskopie wurde nicht entfernt")
        self.assertEqual(
            "", support.git(project, "branch", "--list", "feature/*").stdout.strip(),
            "Paketbranch wurde nicht entfernt",
        )
        registry = self.worktree_registry()
        self.assertIsNone(registry.get(project, "F1"), "Registry-Eintrag blieb")
        self.assertEqual([], registry.all(project))

        self.assertTrue(baseline_record.is_file(),
                        "Der Agent hat keine Baseline gesehen:\n" + log)
        baseline_paths = [line.strip()
                          for line in baseline_record.read_text(encoding="utf-8").splitlines()
                          if line.strip()]
        self.assertTrue(baseline_paths)
        for path in baseline_paths:
            self.assertTrue(path.endswith("-baseline"),
                            "Baseline ist kein Sibling der Arbeitskopie: " + path)
            self.assertFalse(Path(path).exists(),
                             "Baseline wurde nicht aufgeräumt: " + path)

        # 4. Der lokale Modus ist im Laufprotokoll sichtbar.
        self.assertRegex(log + "\n" + output, r"(?m)^REMOTE:\s*local\b")


class LocalBaselineReconnectTest(RunnerFixtureMixin, AP9WiringFixture):
    """Ein Reconnect darf einen Baseline-Symlink nicht wiederverwenden."""

    def test_reconnect_replaces_a_symlinked_baseline(self):
        project = self.make_project()
        data = self.root / "data"
        worktree = self.runtime / "worktrees" / "reconnect-F1"
        worktree.parent.mkdir(parents=True, exist_ok=True)
        head = support.git(project, "rev-parse", "HEAD").stdout.strip()
        added = support.git(
            project, "worktree", "add", "-q", "-b", "feature/test/f1",
            str(worktree), "HEAD")
        self.assertEqual(0, added.returncode, added.stdout + added.stderr)
        self.worktree_registry().register(
            project=str(project), id="F1", branch="feature/test/f1",
            path=str(worktree), base_commit=head)

        payload = self.root / "payload"
        (payload / ".vibe").mkdir(parents=True)
        marker = payload / ".vibe" / "marker"
        marker.write_text("payload\n", encoding="utf-8")
        baseline = Path(str(worktree) + "-baseline")
        baseline.symlink_to(payload, target_is_directory=True)
        record = self.root / "baseline-paths.txt"

        result = self.run_runner(
            project,
            VIBE_DATA=str(data),
            FAKE_REQUIRE_BASELINE_SIBLING="1",
            FAKE_BASELINE_RECORD=str(record),
        )

        output = result.stdout + result.stderr
        log = self.log(project)
        self.assertEqual(0, result.returncode, output)
        self.assertNotIn(
            "BASELINE-FEHLER", output + "\n" + log,
            "Der Agent hat den Baseline-Symlink mit .vibe/ gesehen:\n" + output)
        self.assertFalse(baseline.is_symlink(),
                         "Der Baseline-Symlink wurde wiederverwendet:\n" + output)
        self.assertTrue(marker.is_file(),
                        "Der Inhalt des Links wurde entfernt:\n" + output)
        self.assertTrue(record.is_file(),
                        "Der Agent hat keine Baseline gesehen:\n" + log)


class BaselineWiringTest(unittest.TestCase):
    """Die Baseline wird Agent und Prüfung als zusätzliches Schreibziel gegeben."""

    def test_runner_passes_the_baseline_as_an_additional_writable_directory(self):
        text = RUNNER_SOURCE.read_text(encoding="utf-8")

        # GH-150: Die Shell übergab ``--write-dir "$BASELINE"``; im
        # Python-Läufer ist das ein Argumentlisten-Eintrag, gefolgt von der
        # Baseline-Variablen (ggf. über ``str()``).
        matches = re.findall(
            r'"--write-dir"\s*,\s*(?:[A-Za-z_][\w.]*\(\s*)?'
            r'[\w.]*baseline[\w]*',
            text, re.IGNORECASE)
        self.assertGreaterEqual(
            len(matches), 2,
            "Baseline muss an Agent und Verifikation als --write-dir gehen "
            "(GH-161, F2-Korrektur: schreibbar).\nGefunden: " + repr(matches),
        )


if __name__ == "__main__":
    unittest.main()
