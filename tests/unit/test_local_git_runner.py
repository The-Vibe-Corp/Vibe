"""Lokaler Git-Remote im Paketläufer (GH-161), Ende-zu-Ende.

Aufruf: python3 -m unittest tests.unit.test_local_git_runner -v

Der Test nutzt die AP9-Läuferfixture (echtes Git, Attrappen-Agent, isolierte
HOME/VIBE-Pfade). Ein Projekt ohne ``origin`` wird in einem Lauf über den
lokalen Bare-Remote abgeschlossen; es gibt keine Netz- oder Modellzugriffe.
"""

import ast
import importlib.machinery
import importlib.util
import inspect
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from tests.unit.fixture_support import cleanup_temporary

REPO = Path(__file__).resolve().parents[2]
# GH-150: Der Läufer liegt als Python-Modul vor; der Wrapper ist nur Einstieg.
RUNNER_SOURCE = REPO / "src" / "vibe" / "vibe_runner.py"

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


def sandbox_wrapper_index(argv):
    """Position des Sandbox-Wrappers: Datei oder Paketmodul ``vibe.vibe_sandbox``."""
    for index, argument in enumerate(argv):
        text = str(argument)
        if text.endswith("vibe_sandbox.py") or text == "vibe.vibe_sandbox":
            return index
    return None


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
        self.addCleanup(cleanup_temporary, self.tmp)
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
        self.config = support.runner_config(
            self.module,
            project=str(self.worktree),
            runtime=str(self.root),
            bin_dir=str(REPO / "bin"),
            sandbox_state="on",
            server_json=str(self.server_json),
            server_pid_file=str(self.server_pid),
            server_log=str(self.server_log),
            opencode_server_password="geheim",
            password_file=str(self.password),
            packages_py=str(REPO / "src" / "vibe" / "vibe_packages.py"),
        )
        self.state = support.runner_state(
            self.module,
            worktree=str(self.worktree),
            baseline=str(self.baseline),
            package_base="0" * 40,
        )
        self._saved_attributes = {}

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
        self._patch(
            self.module, "_server_responds", lambda url, password=None: True)

        def capture(argv, *args, **kwargs):
            self.launched.append(list(argv))
            return subprocess.CompletedProcess(argv, 0)

        def capture_popen(argv, *args, **kwargs):
            self.launched.append(list(argv))
            return None

        self._patch(self.module.subprocess, "run", capture)
        self._patch(self.module.subprocess, "Popen", capture_popen)

    def _call_with_optional_state(self, function, directory):
        """Ruft eine Serverfunktion mit ``config`` und optional ``state`` auf.

        Die Server-Helfer lesen die Baseline; der Vertrag nennt sie mit
        ``config`` und Verzeichnis, die Baseline liegt aber im Paketzustand.
        Solange diese Zuordnung offen ist, toleriert der Test beide Formen.
        """
        parameters = inspect.signature(function).parameters
        if "state" in parameters:
            return function(self.config, self.state, str(directory))
        return function(self.config, str(directory))

    def start_server(self):
        self.install_fakes()
        self.assertTrue(
            self._call_with_optional_state(
                self.module.start_private_server, self.worktree),
            "Der private Server wurde nicht gestartet")
        self.assertTrue(self.launched, "Kein Serverstart beobachtet")

    def server_healthy(self, directory=None):
        return self._call_with_optional_state(
            self.module.private_server_healthy, directory or self.worktree)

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
                    if sandbox_wrapper_index(argv) is not None]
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

    def test_server_sandbox_makes_the_project_read_only(self):
        """AP9-T1: Der private Server setzt ``--project-read-only``.

        Vorbedingung: Sandbox aktiv; Portwahl und Prozessstart sind Attrappen.
        Aktion: ``start_private_server(<Arbeitskopie>)``.
        Erwartung: Der Sandbox-Wrapper erhält ``--project-read-only``; P bleibt
        Projekt-Positional und die Arbeitskopie bleibt beschreibbar.
        Fehlerfall: P bleibt im Server-Sandbox beschreibbar.
        """
        self.start_server()
        launches = [argv for argv in self.launched
                    if sandbox_wrapper_index(argv) is not None]
        self.assertTrue(launches, "Kein Sandbox-Wrapper beobachtet: "
                        + repr(self.launched))
        argv = launches[0]
        self.assertIn("--project-read-only", argv)
        wrapper = sandbox_wrapper_index(argv)
        self.assertIsNotNone(wrapper, "Sandbox-Wrapper fehlt: " + repr(argv))
        self.assertEqual(
            argv[wrapper + 1], self.config.project,
            "P muss Projekt-Positional bleiben: " + repr(argv))
        self.assertIn(
            ("--write-dir", os.path.realpath(str(self.worktree))),
            {(path, os.path.realpath(str(target)))
             for path, target in pairs(argv) if path == "--write-dir"},
            "Die Arbeitskopie muss weiterhin beschreibbar bleiben: " + repr(argv))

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
            self.server_healthy(),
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
        self.state.baseline = str(other)
        self.assertFalse(
            self.server_healthy(),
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
            self.server_healthy(),
            "Server mit ersetztem Baseline-Inode wurde als gesund gewertet")

    def test_server_without_baseline_is_not_reused_after_a_baseline_appears(self):
        """Ohne Baseline gestartet, jetzt mit Baseline → ungesund.

        Vorbedingung: ``BASELINE`` leer; Server gestartet.
        Aktion: Arbeitspaket erhält eine Baseline; Health prüfen.
        Erwartung: ungesund, damit der nächste Server die Baseline bindet.
        Fehlerfall: Der Server ohne Baseline bleibt in Benutzung und die
        Baseline ist dort nicht schreibbar.
        """
        self.state.baseline = ""
        self.start_server()
        self.state.baseline = str(self.baseline)
        self.assertFalse(
            self.server_healthy(),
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
        self.state.baseline = ""
        self.assertFalse(
            self.server_healthy(),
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
        self.assertTrue(self.module.ensure_baseline(self.config, self.state),
                        "Baseline-Neuerzeugung schlug fehl")
        self.assertFalse(
            self.server_healthy(),
            "Der laufende Server blieb nach der Baseline-Neuerzeugung gesund")


class RunnerModuleFixture(unittest.TestCase):
    """Geladenes Läufermodul mit echter Integrationskopie und Arbeitskopie."""

    def setUp(self):
        self.module = load_runner_module()
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(cleanup_temporary, self.tmp)
        self.root = Path(self.tmp.name)
        self.project = support.init_repo(self.root / "proj")
        (self.project / "README.md").write_text("start\n", encoding="utf-8")
        support.commit_all(self.project)
        self.worktree = self.root / "worktree"
        added = support.git(
            self.project, "worktree", "add", "-q", "-b", "test-wt",
            str(self.worktree))
        self.assertEqual(0, added.returncode, added.stdout + added.stderr)
        self.bin = self.root / "bin"
        self.bin.mkdir()
        self.runtime = self.root / "runtime"
        self.runtime.mkdir()
        self.log_path = self.root / "runner.log"
        self.config = support.runner_config(
            self.module,
            project=str(self.project),
            runtime=str(self.runtime),
            bin_dir=str(self.bin),
            log=str(self.log_path),
            sandbox_state="on",
            packages_py=str(REPO / "src" / "vibe" / "vibe_packages.py"),
            name="proj",
            private_server=0,
            harness="opencode",
            agent="test-agent",
        )
        self.state = support.runner_state(
            self.module,
            package_id="F1",
            worktree=str(self.worktree),
            package_base=support.git(
                self.project, "rev-parse", "HEAD").stdout.strip(),
        )
        self.summary = support.runner_summary(self.module, server_args=[])
        self._saved_attributes = {}

    def _patch(self, owner, name, value):
        key = (id(owner), name)
        if key not in self._saved_attributes:
            self._saved_attributes[key] = getattr(owner, name)
            self.addCleanup(
                setattr, owner, name, self._saved_attributes[key])
        setattr(owner, name, value)


class VerifyRunSandboxWiringTest(RunnerModuleFixture):
    """AP9-T4: Paketprüfung ohne P-Schreibrecht, Abschlussprüfung auf P mit."""

    def capture_run(self):
        calls = []

        def run(argv, *args, **kwargs):
            calls.append(list(argv))
            return subprocess.CompletedProcess(argv, 0, "", "")

        self._patch(self.module.subprocess, "run", run)
        return calls

    def test_package_verification_binds_only_the_worktree_writable(self):
        calls = self.capture_run()

        code, _output = self.module.verify_run(
            self.config, str(self.worktree), "true", capture=True)

        self.assertEqual(code, 0)
        self.assertTrue(calls, "verify_run hat keinen Prozess gestartet")
        argv = calls[-1]
        self.assertIn("--project-read-only", argv)
        pairs = list(zip(argv, argv[1:]))
        self.assertIn(("--write-dir", str(self.worktree)), pairs)
        self.assertNotIn(("--write-dir", str(self.project)), pairs)

    def test_final_verification_keeps_the_project_writable(self):
        calls = self.capture_run()

        code, _output = self.module.verify_run(
            self.config, str(self.project), "true", capture=True)

        self.assertEqual(code, 0)
        argv = calls[-1]
        pairs = list(zip(argv, argv[1:]))
        self.assertIn(("--write-dir", str(self.project)), pairs)


class AgentSandboxWiringTest(RunnerModuleFixture):
    """AP9-T1: Der Agentenlauf setzt P im Sandbox read-only."""

    def test_run_agent_in_passes_project_read_only(self):
        calls = []

        class FakeAgent:
            pid = 4242
            stdout = None
            returncode = 0

            def wait(self):
                return 0

        def popen(argv, *args, **kwargs):
            calls.append(list(argv))
            return FakeAgent()

        self._patch(self.module.subprocess, "Popen", popen)
        self._patch(self.module, "_stream_agent_output", lambda *args: 0)

        code = self.module.run_agent_in(
            self.config, self.state, self.summary, str(self.worktree), "prompt")

        self.assertEqual(code, 0)
        self.assertTrue(calls, "run_agent_in hat keinen Prozess gestartet")
        argv = calls[-1]
        self.assertIn("--project-read-only", argv)
        pairs = list(zip(argv, argv[1:]))
        self.assertIn(("--write-dir", str(self.worktree)), pairs)
        self.assertNotIn(("--write-dir", str(self.project)), pairs)


class RunnerKeySyncCleanupTest(RunnerModuleFixture):
    """GH-419: Die Aufräum-Synchronisation nach dem Lauf behält den Store.

    Vorbedingung: ``vibe_keys.py`` liegt im (sonst leeren) Attrappen-Bin,
    der Agentenlauf ist eine Attrappe. Erwartung: der Vorlauf-Sync läuft
    unverändert ohne Flags, der Nachlauf (`sync --reset`) trägt zusätzlich
    ``--keep-store`` – so bleibt die OpenCode-Registrierung bestehen,
    während Vibe seine auth.json- und Sitzungsdatei weiter aufräumt.
    Fehlerfall: der Nachlauf entfernt den Store-Eintrag wieder und der
    Anbieter gilt nach dem Lauf erneut als nicht verbunden.
    """

    def test_post_run_cleanup_passes_keep_store(self):
        class FakeAgent:
            def __init__(self):
                self.proc = object()
                self.pid = 4242
                self.group = 4242
                self.stdout = None
                self.starts = []

            def start(self, argv, env, log_path, *, cwd=None):
                self.starts.append(list(argv))

            def wait(self):
                return 0

            def stop(self):
                pass

        agent = FakeAgent()
        self._patch(self.module, "_active_agent", agent)
        self._patch(self.module, "_stream_agent_output", lambda *args: 0)
        calls = []

        def fake_logged(config, argv, *args, **kwargs):
            calls.append(list(argv))
            return 0

        self._patch(self.module, "_run_logged", fake_logged)
        (self.bin / "vibe_keys.py").write_text("# Anwesenheitsmarker\n",
                                                encoding="utf-8")

        code = self.module.run_agent_in(
            self.config, self.state, self.summary, str(self.worktree), "prompt")

        self.assertEqual(0, code)
        key_calls = [
            argv for argv in calls
            if any("vibe_keys" in str(arg) for arg in argv)
        ]
        self.assertEqual(2, len(key_calls), repr(calls))
        pre_run, post_run = key_calls
        self.assertIn("sync", pre_run)
        self.assertNotIn("--reset", pre_run)
        self.assertNotIn("--keep-store", pre_run)
        self.assertIn("--reset", post_run)
        self.assertIn("--keep-store", post_run,
                      "Der Nachlauf muss --keep-store tragen: " + repr(post_run))


class RunAgentInSignalHandlingTest(RunnerModuleFixture):
    """Abbruchsignale im Agentenlauf räumen auf und propagieren.

    GH-190: Früher fing ``except BaseException`` im Stream-Block auch
    ``KeyboardInterrupt`` und ``SystemExit``. Die Prozessgruppe muss trotzdem
    gezielt gestoppt werden, die Signale dürfen aber nicht als normaler
    Agentenfehler verschluckt werden.

    GH-237: Die Prozessgruppe lebt in ``AgentProcess``; der Fehlerpfad ruft
    ``agent.stop()`` auf der aktiven Instanz auf, nicht mehr eine Modulfunktion.
    """

    def _start_agent_and_record_stop(self):
        """Startet den Läufer mit Attrappen und zählt Stopps der Agenteninstanz."""

        class FakeAgentProcess:
            def __init__(self):
                self.proc = object()
                self.pid = 4242
                self.group = 4242
                self.ended = False
                self.stops = []
                self.starts = []

            def start(self, argv, env, log_path, *, cwd=None):
                self.starts.append((argv, env, log_path, cwd))

            def wait(self):
                return 0

            def stop(self):
                self.stops.append("stop")

        agent = FakeAgentProcess()
        self._patch(self.module, "_active_agent", agent)
        self._patch(self.module, "AgentProcess", lambda: agent)

        def no_real_popen(*args, **kwargs):
            raise OSError("Im Test wird kein echter Agent gestartet")

        self._patch(self.module.subprocess, "Popen", no_real_popen)
        return agent

    def _assert_stream_error_cleans_up_and_reraises(self, error, error_type):
        agent = self._start_agent_and_record_stop()

        def stream(*args, **kwargs):
            raise error

        self._patch(self.module, "_stream_agent_output", stream)
        with self.assertRaises(error_type):
            self.module.run_agent_in(
                self.config, self.state, self.summary,
                str(self.worktree), "prompt")
        self.assertEqual(
            ["stop"], agent.stops,
            "agent.stop() muss im Fehlerpfad genau einmal laufen")
        self.assertIsNone(
            agent.proc, "proc bleibt nach dem Fehler gesetzt")
        self.assertEqual(
            "", agent.pid, "pid bleibt nach dem Fehler gesetzt")
        self.assertEqual(
            "", agent.group, "group bleibt nach dem Fehler gesetzt")

    def test_keyboard_interrupt_stops_the_agent_group_and_propagates(self):
        """KeyboardInterrupt während des Streams räumt auf und propagiert.

        Vorbedingung: Agentenstart und ``AgentProcess.stop`` sind Attrappen.
        Aktion: ``_stream_agent_output`` wirft ``KeyboardInterrupt``.
        Erwartung: ``agent.stop()`` läuft genau einmal, die Ausnahme erreicht
        den Aufrufer, die Agentenfelder sind zurückgesetzt.
        Fehlerfall: Der Abbruch wird verschluckt oder die Prozessgruppe bleibt
        zurück, weil eine zu breite Ausnahme die Signale mitfängt.
        """
        self._assert_stream_error_cleans_up_and_reraises(
            KeyboardInterrupt(), KeyboardInterrupt)

    def test_system_exit_stops_the_agent_group_and_propagates(self):
        """SystemExit während des Streams räumt auf und propagiert.

        Vorbedingung: Agentenstart und ``AgentProcess.stop`` sind Attrappen.
        Aktion: ``_stream_agent_output`` wirft ``SystemExit``.
        Erwartung: ``agent.stop()`` läuft genau einmal, die Ausnahme erreicht
        den Aufrufer, die Agentenfelder sind zurückgesetzt.
        Fehlerfall: Der Abbruch wird verschluckt oder die Prozessgruppe bleibt
        zurück, weil eine zu breite Ausnahme die Signale mitfängt.
        """
        self._assert_stream_error_cleans_up_and_reraises(
            SystemExit(3), SystemExit)

    def test_stream_oserror_stops_the_agent_group_and_propagates(self):
        """OSError beim Streamen räumt auf und propagiert.

        Vorbedingung: Agentenstart und ``AgentProcess.stop`` sind Attrappen.
        Aktion: ``_stream_agent_output`` wirft ``OSError`` (z. B. eine
        geschlossene Pty).
        Erwartung: ``agent.stop()`` läuft genau einmal, der Fehler erreicht
        den Aufrufer, die Agentenfelder sind zurückgesetzt.
        Fehlerfall: Ein echter Streamfehler lässt die Prozessgruppe zurück.
        """
        self._assert_stream_error_cleans_up_and_reraises(
            OSError("pty weg"), OSError)

    def test_stream_value_error_stops_the_agent_group_and_propagates(self):
        """ValueError beim Streamen räumt auf und propagiert.

        Vorbedingung: Agentenstart und ``AgentProcess.stop`` sind Attrappen.
        Aktion: ``_stream_agent_output`` wirft ``ValueError``.
        Erwartung: ``agent.stop()`` läuft genau einmal, der Fehler erreicht
        den Aufrufer, die Agentenfelder sind zurückgesetzt.
        Fehlerfall: Ein echter Streamfehler lässt die Prozessgruppe zurück.
        """
        self._assert_stream_error_cleans_up_and_reraises(
            ValueError("kaputter Stream"), ValueError)

    def test_stream_subprocess_error_stops_the_agent_group_logs_and_propagates(
            self):
        """SubprocessError beim Streamen räumt auf, loggt und propagiert.

        Vorbedingung: Agentenstart und ``AgentProcess.stop`` sind Attrappen.
        Aktion: ``_stream_agent_output`` wirft ``subprocess.SubprocessError``.
        Erwartung: ``agent.stop()`` läuft genau einmal, der Fehler steht im
        Laufprotokoll, die Exception erreicht den Aufrufer und die
        Agentenfelder sind zurückgesetzt.
        Fehlerfall: RUN-106: Der erwartete Prozessfehler wird pauschal
        behandelt und bleibt ohne Logeintrag.
        """
        agent = self._start_agent_and_record_stop()
        error = subprocess.SubprocessError("kaputte Prozess-Pipe")

        def stream(*args, **kwargs):
            raise error

        self._patch(self.module, "_stream_agent_output", stream)
        with self.assertRaises(subprocess.SubprocessError):
            self.module.run_agent_in(
                self.config, self.state, self.summary,
                str(self.worktree), "prompt")

        self.assertEqual(
            ["stop"], agent.stops,
            "agent.stop() muss im Fehlerpfad genau einmal laufen")
        self.assertIsNone(agent.proc)
        self.assertEqual("", agent.pid)
        self.assertEqual("", agent.group)
        self.assertTrue(
            self.log_path.is_file(),
            "Der Streamfehler wurde nicht protokolliert")
        self.assertIn(
            str(error),
            self.log_path.read_text(encoding="utf-8", errors="replace"),
            "Der Fehlertext fehlt im Laufprotokoll")

    def test_returning_stream_keeps_the_agent_group_and_resets_state(self):
        """Der Normalpfad stoppt die Prozessgruppe nicht.

        Vorbedingung: Agentenstart und ``AgentProcess.stop`` sind Attrappen.
        Aktion: ``_stream_agent_output`` liefert einen Exitcode zurück.
        Erwartung: ``run_agent_in`` liefert den Code, ``agent.stop()`` läuft
        nicht, die Agentenfelder sind zurückgesetzt.
        Fehlerfall: Der Normalfall beendet die Prozessgruppe oder liefert einen
        falschen Code.
        """
        agent = self._start_agent_and_record_stop()
        self._patch(self.module, "_stream_agent_output", lambda *args: 7)

        code = self.module.run_agent_in(
            self.config, self.state, self.summary, str(self.worktree), "prompt")

        self.assertEqual(7, code)
        self.assertEqual(
            [], agent.stops,
            "agent.stop() darf im Normalpfad nicht aufgerufen werden")
        self.assertIsNone(agent.proc)
        self.assertEqual("", agent.pid)
        self.assertEqual("", agent.group)

    def _agent_run_nodes(self):
        tree = ast.parse(RUNNER_SOURCE.read_text(encoding="utf-8"))
        nodes = {
            node.name: node for node in ast.walk(tree)
            if isinstance(node, ast.FunctionDef)
        }
        for name in ("run_agent_in", "_wait_and_collect"):
            self.assertIn(
                name, nodes, "%s fehlt in %s" % (name, RUNNER_SOURCE))
        return nodes

    def _stream_try_node(self):
        """Liefert den AST-Try-Knoten um ``_stream_agent_output``."""
        wait_and_collect = self._agent_run_nodes()["_wait_and_collect"]
        for try_node in ast.walk(wait_and_collect):
            if not isinstance(try_node, ast.Try):
                continue
            for statement in try_node.body:
                for inner in ast.walk(statement):
                    if (
                        isinstance(inner, ast.Call)
                        and isinstance(inner.func, ast.Name)
                        and inner.func.id == "_stream_agent_output"
                    ):
                        return try_node
        self.fail(
            "_wait_and_collect enthält keinen try-Block um "
            "_stream_agent_output")

    def test_stream_failure_handling_does_not_catch_base_exception(self):
        """Der Stream-Block fängt keine ``BaseException`` mehr.

        Vorbedingung: ``_wait_and_collect`` aus ``src/vibe/vibe_runner.py``.
        Aktion: Der Try-Knoten um ``_stream_agent_output`` wird per AST geprüft.
        Erwartung: Kein Handler nennt ``BaseException`` und es gibt kein
        nacktes ``except:``; beide fangen ``KeyboardInterrupt``/``SystemExit``.
        Fehlerfall: Abbruchsignale werden wie normale Streamfehler behandelt.
        """
        try_node = self._stream_try_node()
        self.assertTrue(
            try_node.handlers, "Der Stream-try-Block hat keinen Handler")
        for handler in try_node.handlers:
            if handler.type is None:
                self.fail(
                    "Ein nacktes 'except:' fängt auch "
                    "KeyboardInterrupt/SystemExit")
            names = {
                node.id for node in ast.walk(handler.type)
                if isinstance(node, ast.Name)
            }
            self.assertNotIn(
                "BaseException", names,
                "except BaseException fängt KeyboardInterrupt/SystemExit")

    def test_stream_failure_handling_names_abort_signals_and_cleans_up(self):
        """Signal-Handler nennen die Signale und rufen ``agent.stop()``.

        Vorbedingung: ``_wait_and_collect`` aus ``src/vibe/vibe_runner.py``.
        Aktion: Die Handler des Try-Blocks um ``_stream_agent_output`` werden
        per AST nach ``KeyboardInterrupt``/``SystemExit`` und einem
        ``.stop()``-Aufruf durchsucht.
        Erwartung: Beide Signalnamen kommen vor; der Fehlerpfad des Blocks
        (Handler oder ``finally``) ruft ``agent.stop()`` auf. Wann genau
        aufgeräumt wird, sichern die Verhaltenstests ab.
        Fehlerfall: Signale werden nur über eine fremde/zu breite Ausnahme
        behandelt und die Prozessgruppe wird nicht gezielt gestoppt.
        """
        try_node = self._stream_try_node()
        all_names = set()
        for handler in try_node.handlers:
            if handler.type is None:
                continue
            names = {
                node.id for node in ast.walk(handler.type)
                if isinstance(node, ast.Name)
            }
            all_names |= names
        self.assertIn(
            "KeyboardInterrupt", all_names,
            "KeyboardInterrupt wird nicht ausdrücklich behandelt")
        self.assertIn(
            "SystemExit", all_names,
            "SystemExit wird nicht ausdrücklich behandelt")
        cleanup_scopes = [*try_node.handlers, *try_node.finalbody]
        cleaned = [
            inner
            for scope in cleanup_scopes
            for inner in ast.walk(scope)
            if isinstance(inner, ast.Call)
            and isinstance(inner.func, ast.Attribute)
            and inner.func.attr == "stop"
        ]
        self.assertTrue(
            cleaned,
            "Der Fehlerpfad muss agent.stop() aufrufen")

    def test_agent_run_functions_declare_no_globals(self):
        """Agentenlauf und Aufräumpfad kommen ohne ``global`` aus.

        Vorbedingung: ``run_agent_in``/``_wait_and_collect`` aus
        ``src/vibe/vibe_runner.py``.
        Aktion: Beide Funktionen werden per AST auf ``global``-Anweisungen
        geprüft.
        Erwartung: Keine ``global``-Anweisung; der Prozesszustand liegt in der
        ``AgentProcess``-Instanz.
        Fehlerfall: Signal-Handler und Lauf greifen wieder über Modul-Globals
        auf Prozesszustand zu.
        """
        nodes = self._agent_run_nodes()
        for name in ("run_agent_in", "_wait_and_collect"):
            self.assertFalse(
                [inner for inner in ast.walk(nodes[name])
                 if isinstance(inner, ast.Global)],
                "%s enthält eine globale Anweisung" % name)


class MergePackageGitConfigGuardTest(RunnerModuleFixture):
    """AP9-T2: Ein verändertes P/.git/config blockiert den Runner-Merge."""

    def setUp(self):
        super().setUp()
        self.merge_calls = []
        self._patch(
            self.module, "_capture_stdout",
            lambda *args, **kwargs: (0, "feature/test/f1"))

        def fake_logged(*args, **kwargs):
            os.makedirs(self.state.baseline, exist_ok=True)
            return 0

        self._patch(self.module, "_run_logged", fake_logged)
        self._patch(self.module.git, "diff_name_only", lambda *a, **k: "")
        self._patch(self.module.git, "checkout_head_file", lambda *a, **k: True)

        def merge(project, branch, log=None):
            self.merge_calls.append((project, branch))
            return True

        self._patch(self.module.git, "merge_ff_only", merge)

    def create_worktree(self):
        self.assertTrue(
            self.module.create_worktree(self.config, self.state),
            "Arbeitskopie konnte nicht angelegt werden")

    def test_unchanged_git_config_allows_the_merge(self):
        self.create_worktree()

        self.assertTrue(self.module.merge_package(self.config, self.state))
        self.assertEqual(len(self.merge_calls), 1)

    def test_changed_git_config_blocks_the_merge(self):
        self.create_worktree()
        config = self.project / ".git" / "config"
        config.write_text(
            config.read_text(encoding="utf-8")
            + "\n[core]\n\thooksPath = /tmp/evil-hooks\n",
            encoding="utf-8",
        )

        self.assertFalse(self.module.merge_package(self.config, self.state))
        self.assertEqual(
            self.merge_calls, [],
            "Der Merge wurde trotz veränderter Git-Config ausgeführt")


if __name__ == "__main__":
    unittest.main()
