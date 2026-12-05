"""Lokaler Git-Remote im Paketläufer (GH-161), Ende-zu-Ende.

Aufruf: python3 -m unittest tests.unit.test_local_git_runner -v

Der Test nutzt die AP9-Läuferfixture (echtes Git, Attrappen-Agent, isolierte
HOME/VIBE-Pfade). Ein Projekt ohne ``origin`` wird in einem Lauf über den
lokalen Bare-Remote abgeschlossen; es gibt keine Netz- oder Modellzugriffe.
"""

import importlib.machinery
import importlib.util
import os
import subprocess
import sys
import tempfile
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


RUNNER_MODULE = None


def load_runner_module():
    """Lädt ``bin/vibe_runner.py`` als Testunterlage (ohne Installation)."""
    global RUNNER_MODULE
    if RUNNER_MODULE is None:
        loader = importlib.machinery.SourceFileLoader(
            "vibe_runner_baseline_under_test", str(RUNNER_SOURCE))
        spec = importlib.util.spec_from_loader(loader.name, loader)
        module = importlib.util.module_from_spec(spec)
        sys.modules[loader.name] = module
        loader.exec_module(module)
        RUNNER_MODULE = module
    return RUNNER_MODULE


def pairs(argv):
    return [(argv[index], argv[index + 1])
            for index in range(len(argv) - 1)]


class PrivateServerBaselineSandboxTest(unittest.TestCase):
    """Die Baseline gehört zum privaten Server-Sandbox und zu seinem Zustand.

    Der private opencode-Server führt die Agentenwerkzeuge in seiner eigenen
    Sandbox aus. Die Baseline ist deshalb nur nutzbar, wenn schon
    ``start_private_server()`` sie als zusätzliches ``--write-dir`` bindet und
    die Serverdatei die erzeugte Baseline festhält: Nach einem Reconnect
    ersetzt ``ensure_baseline()`` das Verzeichnis durch einen neuen Inode, und
    ein weiterlaufender Server würde sonst in die gelöschte Baseline schreiben.
    """

    def setUp(self):
        self.module = load_runner_module()
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.worktree = self.root / "worktree"
        self.worktree.mkdir()
        self.baseline = self.root / "worktree-baseline"
        self.baseline.mkdir()
        self.server_json = self.root / "worktree.log.server.json"
        self.server_pid = self.root / "worktree.log.server.pid"
        self.server_log = self.root / "worktree.log.server.log"
        self.password = self.root / "opencode.password"
        self.password.write_text("geheim\n", encoding="utf-8")
        self.port = 43987
        self._saved_globals = {}
        for name, value in (
            ("P", str(self.worktree)),
            ("RUNTIME", str(self.root)),
            ("BIN", str(REPO / "bin")),
            ("SANDBOX_STATE", "on"),
            ("BASELINE", str(self.baseline)),
            ("SERVER_JSON", str(self.server_json)),
            ("SERVER_PID_FILE", str(self.server_pid)),
            ("SERVER_LOG", str(self.server_log)),
            ("OPENCODE_SERVER_PASSWORD", "geheim"),
            ("PASSWORD_FILE", str(self.password)),
            ("PACKAGES_PY", str(REPO / "bin" / "vibe_packages.py")),
            ("PACKAGE_BASE", "0" * 40),
        ):
            self._set_module_global(name, value)
        self._saved_attributes = {}

    def _set_module_global(self, name, value):
        if name not in self._saved_globals:
            self._saved_globals[name] = getattr(self.module, name)
            self.addCleanup(
                setattr, self.module, name, self._saved_globals[name])
        setattr(self.module, name, value)

    def _patch(self, owner, name, value):
        key = (id(owner), name)
        if key not in self._saved_attributes:
            self._saved_attributes[key] = getattr(owner, name)
            self.addCleanup(setattr, owner, name, self._saved_attributes[key])
        setattr(owner, name, value)

    def install_fakes(self):
        """Ersetzt Portwahl, Health-Probe und Prozessstart durch Attrappen."""
        self.launched = []
        self._patch(self.module, "private_free_port", lambda: self.port)
        self._patch(self.module, "_curl_ok", lambda argv: True)

        def capture(argv, *args, **kwargs):
            self.launched.append(list(argv))
            return subprocess.CompletedProcess(argv, 0)

        def capture_popen(argv, *args, **kwargs):
            self.launched.append(list(argv))
            return None

        self._patch(self.module.subprocess, "run", capture)
        self._patch(self.module.subprocess, "Popen", capture_popen)

    def start_server(self):
        self.install_fakes()
        self.assertTrue(self.module.start_private_server(str(self.worktree)),
                        "Der private Server wurde nicht gestartet")
        self.assertTrue(self.launched, "Kein Serverstart beobachtet")

    def test_server_sandbox_binds_the_worktree_and_the_baseline_writable(self):
        """start_private_server übergibt die Baseline dem Sandbox-Wrapper.

        Vorbedingung: Sandbox aktiv; Arbeitskopie und Baseline sind
        existierende Verzeichnisse; Portwahl und Prozessstart sind Attrappen.
        Aktion: ``start_private_server(<Arbeitskopie>)``.
        Erwartung: Der Sandbox-Wrapper ``vibe_sandbox.py`` erhält
        ``--write-dir <Arbeitskopie>`` und ``--write-dir <Baseline>``; der
        bisherige Arbeitskopie-Schreibpfad bleibt also erhalten.
        Fehlerfall: Die Baseline fehlt in der Bindliste und ist im
        Agenten-Sandbox nur lesbar.
        """
        self.start_server()
        launches = [argv for argv in self.launched
                    if any(str(argument).endswith("vibe_sandbox.py")
                           for argument in argv)]
        self.assertTrue(
            launches,
            "Der private Server lief nicht hinter dem Sandbox-Wrapper: "
            + repr(self.launched))
        argv = launches[0]
        writable = {(path, os.path.realpath(str(target)))
                    for path, target in pairs(argv) if path == "--write-dir"}
        self.assertIn(
            ("--write-dir", os.path.realpath(str(self.worktree))),
            writable,
            "Arbeitskopie fehlt als Schreibziel: " + repr(argv))
        self.assertIn(
            ("--write-dir", os.path.realpath(str(self.baseline))),
            writable,
            "Baseline fehlt als Schreibziel der Server-Sandbox: " + repr(argv))

    def test_server_started_against_the_current_baseline_is_reused(self):
        """Ein Server mit passender Baseline bleibt gesund.

        Vorbedingung: Server über ``start_private_server()`` gestartet;
        Health-Probe und Prozessstart sind Attrappen.
        Aktion: ``private_server_healthy(<Arbeitskopie>)``.
        Erwartung: gesund — Kontrolle dafür, dass die Baseline-Prüfung nicht
        jede Serverdatei verwirft.
        Fehlerfall: Ein gültiger Server wird unnötig neu gestartet.
        """
        self.start_server()
        self.assertTrue(
            self.module.private_server_healthy(str(self.worktree)),
            "Server mit aktueller Baseline gilt nicht als gesund")

    def test_server_started_against_another_baseline_is_not_reused(self):
        """Emphatic: fremde Baseline → ungesund.

        Vorbedingung: Server für Baseline A gestartet.
        Aktion: ``BASELINE`` zeigt auf ein anderes Verzeichnis B; Health prüfen.
        Erwartung: ungesund, damit der nächste Server B bindet.
        Fehlerfall: Der Server für A wird für B wiederverwendet.
        """
        self.start_server()
        other = self.root / "other-baseline"
        other.mkdir()
        self.module.BASELINE = str(other)
        self.assertFalse(
            self.module.private_server_healthy(str(self.worktree)),
            "Server für eine andere Baseline wurde als gesund gewertet")

    def test_server_is_not_reused_when_the_baseline_inode_is_replaced(self):
        """Reconnect: neuer Baseline-Inode → ungesund.

        Vorbedingung: Server für Baseline A gestartet.
        Aktion: A wird wie bei ``ensure_baseline()`` gelöscht und neu erzeugt
        (gleicher Pfad, neuer Inode); Health prüfen.
        Erwartung: ungesund, damit der nächste Server den neuen Inode bindet.
        Fehlerfall: Ein weiterlaufender Server schreibt in die gelöschte
        Baseline.
        """
        self.start_server()
        old_inode = self.baseline.stat().st_ino
        archived = self.root / "baseline-old"
        os.rename(self.baseline, archived)
        self.baseline.mkdir()
        self.assertNotEqual(old_inode, self.baseline.stat().st_ino,
                            "Vorbedingung: neuer Inode muss sich unterscheiden")
        self.assertFalse(
            self.module.private_server_healthy(str(self.worktree)),
            "Server mit ersetztem Baseline-Inode wurde als gesund gewertet")

    def test_server_without_baseline_is_not_reused_after_a_baseline_appears(self):
        """Ohne Baseline gestartet, jetzt mit Baseline → ungesund.

        Vorbedingung: ``BASELINE`` leer; Server gestartet.
        Aktion: Arbeitspaket erhält eine Baseline; Health prüfen.
        Erwartung: ungesund, damit der nächste Server die Baseline bindet.
        Fehlerfall: Der Server ohne Baseline bleibt in Benutzung und die
        Baseline ist dort nicht schreibbar.
        """
        self.module.BASELINE = ""
        self.start_server()
        self.module.BASELINE = str(self.baseline)
        self.assertFalse(
            self.module.private_server_healthy(str(self.worktree)),
            "Server ohne Baseline wurde trotz vorhandener Baseline verwendet")

    def test_server_with_baseline_is_not_reused_after_the_baseline_disappears(self):
        """Mit Baseline gestartet, Baseline weg → ungesund.

        Vorbedingung: Server für Baseline A gestartet.
        Aktion: ``BASELINE`` leeren (keine Baseline mehr); Health prüfen.
        Erwartung: ungesund; der nächste Server bindet keine Baseline.
        Fehlerfall: Ein Server bindet weiter eine nicht mehr erwartete
        Baseline.
        """
        self.start_server()
        self.module.BASELINE = ""
        self.assertFalse(
            self.module.private_server_healthy(str(self.worktree)),
            "Server mit Baseline wurde ohne Baseline weiterverwendet")

    def test_recreating_the_baseline_invalidates_the_running_server(self):
        """ensure_baseline() macht einen laufenden Server unbrauchbar.

        Vorbedingung: Server für Baseline A gestartet.
        Aktion: ``ensure_baseline()`` mit Attrappe, die die Baseline unter
        demselben Pfad neu anlegt (neuer Inode).
        Erwartung: ``ensure_baseline()`` gelingt und der alte Server gilt
        danach nicht mehr als gesund; der nächste Start bindet den neuen
        Inode.
        Fehlerfall: Der Server bleibt nach der Baseline-Neuerzeugung in
        Benutzung und schreibt in die gelöschte Baseline.
        """
        self.start_server()

        def fake_logged(argv, cwd=None, env=None):
            self.baseline.mkdir()
            return 0

        self._patch(self.module, "_run_logged", fake_logged)
        self.assertTrue(self.module.ensure_baseline(),
                        "Baseline-Neuerzeugung schlug fehl")
        self.assertFalse(
            self.module.private_server_healthy(str(self.worktree)),
            "Der laufende Server blieb nach der Baseline-Neuerzeugung gesund")


if __name__ == "__main__":
    unittest.main()
