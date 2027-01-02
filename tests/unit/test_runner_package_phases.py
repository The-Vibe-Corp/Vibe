"""Phasenvertrag des Paketläufers: expliziter Laufzustand statt Modul-Globals.

Aufruf: python3 -m unittest tests.unit.test_runner_package_phases -v

Die Phasenfunktionen lesen und schreiben ausschließlich ``RunConfig``,
``PackageState`` und ``RunSummary``. Die Tests belegen (a) die Datenmodell-
Invarianten, (b) jede Phase einzeln mit Attrappen für Git, Prozesse und
Prüfungen (kein Prozessstart, kein Modell, kein Server), (c) die
Architektur-Schranke (keine ``global``-Anweisung in den Phasen) und (d) die
Reihenfolge der Phasen im Paketloop.
"""

import ast
import dataclasses
import hashlib
import importlib.machinery
import importlib.util
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock
from tests.unit.fixture_support import cleanup_temporary

REPO = Path(__file__).resolve().parents[2]
SRC = REPO / "src"
RUNNER_SOURCE = SRC / "vibe" / "vibe_runner.py"

sys.path.insert(0, str(SRC))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import runner_support as support  # noqa: E402

RUNNER_MODULE = None


def load_runner_module():
    """Lädt ``src/vibe/vibe_runner.py`` als Testunterlage (ohne Installation)."""
    global RUNNER_MODULE
    if RUNNER_MODULE is None:
        loader = importlib.machinery.SourceFileLoader(
            "vibe_runner_package_phases_under_test", str(RUNNER_SOURCE))
        spec = importlib.util.spec_from_loader(loader.name, loader)
        module = importlib.util.module_from_spec(spec)
        sys.modules[loader.name] = module
        loader.exec_module(module)
        RUNNER_MODULE = module
    return RUNNER_MODULE


def _argv(args):
    """Erstes Listen-/Tupelargument eines Helfers (die Kommandozeile)."""
    for value in args:
        if isinstance(value, (list, tuple)):
            return [str(item) for item in value]
    return []


def _subcommand(argv):
    for name in (
        "remote-prepare",
        "github-pull",
        "worktree-register",
        "mark-start",
        "copy-notes",
        "mark-blocked",
        "github-complete",
        "github-merge",
        "github-push",
        "ensure-mergeable",
        "classify",
        "remote-ff-pull",
        "sessions-forget-worktree",
    ):
        if name in argv:
            return name
    return ""


def _flag_value(argv, flag):
    return argv[argv.index(flag) + 1] if flag in argv else None


class PackagePhaseTestCase(unittest.TestCase):
    """Gemeinsame, vollständig vorbelegte Laufobjekte und Attrappen."""

    def setUp(self):
        self.module = load_runner_module()
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(cleanup_temporary, self.tmp)
        self.root = Path(self.tmp.name)
        self.config = self.build_config()
        self.state = self.module.PackageState(package_id="F1")
        self.summary = self.module.RunSummary()
        self._patched = []

    def build_config(self, **overrides):
        values = dict(
            project=str(self.root / "proj"),
            vibe_root=str(self.root / "vibe"),
            install=str(self.root / "toolchain"),
            runtime=str(self.root / "runtime"),
            verify_dir=str(self.root / "verify"),
            bin_dir=str(self.root / "bin"),
            runs_py="",
            packages_py=str(self.root / "bin" / "vibe_packages.py"),
            opencode_port="4096",
            password_file=str(self.root / "opencode.password"),
            name="proj",
            log=str(self.root / "proj.log"),
            verify_log=str(self.root / "proj.verify.log"),
            pause_flag=str(self.root / "proj.pause"),
            report_path=str(self.root / "proj.report.txt"),
            server_json=str(self.root / "proj.server.json"),
            server_log=str(self.root / "proj.server.log"),
            server_pid_file=str(self.root / "proj.server.pid"),
            server_failed_file=str(self.root / "proj.server.failed"),
            agent="coder",
            harness="opencode",
            state_dir=str(self.root / "state"),
            gate_override="ask",
            max_packages=80,
            max_retries=2,
            retry_delay=0,
            tries_per_item=3,
        )
        values.update(overrides)
        return support.runner_config(self.module, **values)

    def patch(self, owner, name, value):
        old = getattr(owner, name)
        self.addCleanup(setattr, owner, name, old)
        setattr(owner, name, value)
        self._patched.append((owner, name, old))
        return value

    def patch_argv_helpers(self, capture=None, logged=None, both=None):
        """Ersetzt die Prozesshelfer und protokolliert ihre Kommandozeilen."""
        self.capture_calls = []
        self.logged_calls = []
        self.both_calls = []

        def default_capture(*args, **kwargs):
            return 0, ""

        def default_logged(*args, **kwargs):
            return 0

        def default_both(*args, **kwargs):
            return 0, ""

        def wrap(recorder, implementation):
            def fake(*args, **kwargs):
                argv = _argv(args)
                recorder.append(argv)
                return implementation(argv) if implementation else 0
            return fake

        capture = capture or default_capture
        logged = logged or default_logged
        both = both or default_both
        self.patch(
            self.module, "_capture_stdout",
            wrap(self.capture_calls, capture))
        self.patch(
            self.module, "_run_logged",
            wrap(self.logged_calls, logged))
        self.patch(self.module, "_capture_both", wrap(self.both_calls, both))

    def logged_subcommands(self):
        return [_subcommand(argv) for argv in self.logged_calls]

    def blocked_ids(self):
        return [
            getattr(entry, "package_id", entry) for entry in self.summary.blocked
        ]

    def block_reason(self, result=None):
        return " ".join(
            part for part in (
                getattr(result, "block_reason", "") if result else "",
                self.summary.block_reason,
            ) if part
        )


# ===========================================================================
# Datenmodell
# ===========================================================================


class RunStateModelTest(unittest.TestCase):
    """RunConfig/PackageState/RunSummary und Ergebnisobjekte sind Vertrag."""

    @classmethod
    def setUpClass(cls):
        cls.module = load_runner_module()

    def config(self, **overrides):
        return support.runner_config(self.module, **overrides)

    def test_run_config_is_frozen(self):
        config = self.config()

        with self.assertRaises(dataclasses.FrozenInstanceError):
            config.run_id = "lauf-1"

        changed = dataclasses.replace(config, run_id="lauf-1")
        self.assertEqual("lauf-1", changed.run_id)
        self.assertEqual(config.project, changed.project)
        self.assertEqual(config.log, changed.log)
        self.assertEqual(config.harness, changed.harness)
        self.assertIsNot(config, changed)

    def test_run_config_defaults_match_the_runner_contract(self):
        config = self.config()

        self.assertEqual("opencode", config.harness)
        self.assertEqual("ask", config.gate_override)
        self.assertEqual(80, config.max_packages)
        self.assertEqual(2, config.max_retries)
        self.assertEqual(3, config.tries_per_item)
        self.assertEqual(0, config.retry_delay)
        # RUN-104: Das Kennwort gehört nicht in eine curl-Kommandozeile;
        # RunConfig trägt deshalb kein Authentifizierungsargument mehr.
        self.assertFalse(
            hasattr(config, "curl_auth"),
            "RunConfig darf kein curl-Authentifizierungsargument tragen",
        )
        self.assertEqual((), config.base_model_args)

    def test_package_state_has_independent_mutable_defaults(self):
        first = self.module.PackageState()
        second = self.module.PackageState()

        first.model_args.extend(["--model", "team/ticket"])
        self.assertEqual([], second.model_args)
        self.assertEqual("", second.model)
        self.assertEqual("", second.package_id)
        self.assertEqual("", second.worktree)

    def test_run_summary_has_independent_mutable_defaults(self):
        first = self.module.RunSummary()
        second = self.module.RunSummary()

        first.stream_filter.append("--extra")
        first.server_args.append("--more")
        first.closed.append(self.module.ClosedPackage("F1", "b", "c", ""))
        first.blocked.append(self.module.BlockedPackage("F1", "Grund"))
        first.waiting_merge.append("F1")

        self.assertEqual(["cat"], second.stream_filter)
        self.assertEqual(["--standalone"], second.server_args)
        self.assertEqual([], second.closed)
        self.assertEqual([], second.blocked)
        self.assertEqual([], second.waiting_merge)

    def test_result_dataclasses_are_frozen_and_compare_by_value(self):
        values = {
            "PackageSelection": (
                ("F1", "task", "Titel", "Text", "hoch", True), {}),
            "SelectResult": ((), {"action": "proceed"}),
            "PrepareResult": ((), {"action": "proceed"}),
            "PrepareStepResult": ((), {"ok": True}),
            "FinishStepResult": ((), {"ok": True}),
            "CommandResult": ((0, "aus"), {}),
            "GuardResult": ((), {"ok": True}),
            "RepairResult": ((), {"ok": True}),
            "AttemptResult": ((), {"outcome": "finished"}),
            "VerifyResult": ((), {"status": "ready"}),
            "RetryResult": ((), {"action": "retry"}),
            "FinishResult": ((), {"status": "finished"}),
            "PreflightResult": ((), {}),
            "MergeConfigResult": ((None,), {}),
            "RemotePullResult": ((), {"ok": True}),
            "ClosedPackage": (("F1", "branch", "commit", ""), {}),
            "BlockedPackage": (("F1", "Grund"), {}),
        }
        for name, (args, kwargs) in values.items():
            with self.subTest(result=name):
                result_type = getattr(self.module, name)
                value = result_type(*args, **kwargs)
                with self.assertRaises(dataclasses.FrozenInstanceError):
                    value.status = "kaputt"
                self.assertEqual(
                    value, result_type(*args, **kwargs),
                    "%s ist nicht wertgleich" % name)


# ===========================================================================
# Auswahlphase
# ===========================================================================


class SelectPhaseTest(PackagePhaseTestCase):
    def setUp(self):
        super().setUp()
        self.patch(self.module, "check_hash", lambda *args, **kwargs: None)
        self.patch(
            self.module.git, "status_porcelain", lambda *args, **kwargs: "")

    def test_pause_flag_breaks_before_a_package_is_selected(self):
        Path(self.config.pause_flag).write_text("", encoding="utf-8")

        result = self.module._package_select_phase(
            self.config, self.state, self.summary)

        self.assertEqual("break", result.action)
        self.assertEqual(1, self.summary.paused)
        self.assertEqual(0, self.summary.stop)
        self.assertFalse(
            os.path.exists(self.config.pause_flag), "Pause-Flag blieb liegen")

    def test_dirty_integration_tree_blocks_and_stops_the_run(self):
        self.patch(
            self.module.git, "status_porcelain",
            lambda *args, **kwargs: " M offen.txt")

        with mock.patch.dict(os.environ, {"VIBE_KEEP_CHANGES": "0"}):
            result = self.module._package_select_phase(
                self.config, self.state, self.summary)

        self.assertEqual("break", result.action)
        self.assertEqual(1, self.summary.stop)
        self.assertIn("nicht sauber", self.block_reason(result))
        self.assertIn("INTEGRATION", self.blocked_ids())

    def test_empty_selection_breaks_without_stopping(self):
        self.patch(
            self.module, "select_item",
            lambda *args, **kwargs: self.module.SelectResult(action="break"))

        result = self.module._package_select_phase(
            self.config, self.state, self.summary)

        self.assertEqual("break", result.action)
        self.assertEqual(0, self.summary.stop)
        self.assertEqual(0, self.summary.paused)

    def test_selected_package_is_written_into_the_state(self):
        selection = self.module.PackageSelection(
            package_id="F1", ticket_type="task", title="Titel",
            description="Beschreibung", priority="hoch", ordered=True)
        self.patch(
            self.module, "select_item",
            lambda *args, **kwargs: self.module.SelectResult(
                action="proceed", selected=True, selection=selection))

        result = self.module._package_select_phase(
            self.config, self.state, self.summary)

        self.assertEqual("proceed", result.action)
        self.assertTrue(result.selected)
        self.assertEqual("F1", self.state.package_id)
        self.assertEqual("task", self.state.ticket_type)
        self.assertEqual("Titel", self.state.title)
        self.assertEqual("Beschreibung", self.state.description)
        self.assertEqual("hoch", self.state.priority)
        self.assertEqual(1, self.state.ordered)
        self.assertEqual(0, self.summary.stop)


# ===========================================================================
# Vorbereitungsphase
# ===========================================================================


class PreparePhaseTest(PackagePhaseTestCase):
    def setUp(self):
        super().setUp()
        self.worktree = self.root / "worktree"
        self.worktree.mkdir()
        self.created = []

    def fake_create_worktree(self, *args, **kwargs):
        self.created.append("create")
        self.state.worktree = str(self.worktree)
        self.state.branch = "feature/test/f1"
        self.state.package_base = "abc123"
        self.state.baseline = str(self.worktree) + "-baseline"
        return True

    def test_remote_failure_blocks_before_a_worktree_is_created(self):
        self.patch(
            self.module, "_capture_stdout",
            lambda *args, **kwargs: (1, "REMOTE-FEHLER: kaputt"))
        self.patch(
            self.module, "create_worktree", self.fake_create_worktree)

        result = self.module._package_prepare_phase(
            self.config, self.state, self.summary)

        self.assertEqual("break", result.action)
        self.assertEqual(1, self.summary.stop)
        self.assertEqual([], self.created)
        self.assertIn("Git-Remote", self.block_reason(result))
        self.assertIn("F1", self.blocked_ids())

    def test_success_creates_the_worktree_and_preserves_the_command_order(self):
        self.config = self.build_config(
            runs_py=str(self.root / "vibe_runs.py"))
        Path(self.config.runs_py).write_text("", encoding="utf-8")
        self.state.title = "Titel"
        self.state.description = "Beschreibung"
        self.state.ticket_type = "task"

        def capture(argv):
            if "remote-prepare" in argv:
                return 0, "REMOTE: local"
            return 0, ""

        self.patch_argv_helpers(capture=capture)
        self.patch(self.module, "create_worktree", self.fake_create_worktree)
        self.patch(
            self.module, "_build_stream_filter",
            lambda *args, **kwargs: ["cat"])
        self.patch(
            self.module.git, "rev_parse",
            lambda *args, **kwargs: subprocess.CompletedProcess(
                [], 0, stdout="abc123\n", stderr=""))

        result = self.module._package_prepare_phase(
            self.config, self.state, self.summary)

        self.assertEqual("proceed", result.action)
        self.assertEqual(["create"], self.created)
        self.assertEqual(1, self.summary.packages)
        self.assertEqual("abc123", self.state.package_base)
        self.assertEqual("feature/test/f1", self.state.branch)
        self.assertEqual(str(self.worktree), self.state.worktree)
        self.assertIn("F1", self.state.prompt)
        self.assertIn("Titel", self.state.prompt)
        # Worktree-Registrierung vor mark-start, Notizen danach.
        subcommands = self.logged_subcommands()
        self.assertIn("worktree-register", subcommands)
        self.assertIn("mark-start", subcommands)
        self.assertIn("copy-notes", subcommands)
        self.assertLess(
            subcommands.index("worktree-register"),
            subcommands.index("mark-start"))
        self.assertLess(
            subcommands.index("mark-start"),
            subcommands.index("copy-notes"))

    def test_copy_notes_failure_blocks_the_package(self):
        def logged(argv):
            return 1 if "copy-notes" in argv else 0

        self.patch_argv_helpers(
            capture=lambda argv: (0, "REMOTE: local"), logged=logged)
        self.patch(self.module, "create_worktree", self.fake_create_worktree)

        result = self.module._package_prepare_phase(
            self.config, self.state, self.summary)

        self.assertEqual("break", result.action)
        self.assertEqual(1, self.summary.stop)
        self.assertIn("Arbeitsnotizen", self.block_reason(result))
        self.assertIn("F1", self.blocked_ids())


class PrepareTestBase(PackagePhaseTestCase):
    """Gemeinsame Attrappen für die Vorbereitungs-Abschnitte."""

    def setUp(self):
        super().setUp()
        self.worktree = self.root / "worktree"
        self.worktree.mkdir()
        self.created = []
        self.rev_parse_calls = []
        self.patch(
            self.module, "create_worktree", self.fake_create_worktree)
        self.patch(self.module.git, "rev_parse", self.fake_rev_parse)

    def fake_create_worktree(self, *args, **kwargs):
        self.created.append("create")
        state = args[1]
        state.worktree = str(self.worktree)
        state.branch = "feature/test/f1"
        state.baseline = str(self.worktree) + "-baseline"
        return True

    def fake_rev_parse(self, project, *args, **kwargs):
        self.rev_parse_calls.append((project,) + args)
        return subprocess.CompletedProcess([], 0, stdout="abc123\n", stderr="")

    def log_text(self):
        try:
            return Path(self.config.log).read_text(encoding="utf-8")
        except OSError:
            return ""


class PrepareSectionTest(PrepareTestBase):
    """Die Vorbereitungsphase ist in benannte Abschnitte zerlegt."""

    # -- _prepare_remote -------------------------------------------------

    def test_remote_section_records_mode_and_runs_github_pull(self):
        self.patch_argv_helpers(
            capture=lambda argv: (0, "REMOTE: local"))

        result = self.module._prepare_remote(
            self.config, self.state, self.summary)

        self.assertTrue(result.ok)
        self.assertEqual("local", result.remote_mode)
        self.assertEqual(0, result.remote_rc)
        self.assertEqual("REMOTE: local", result.remote_output)
        self.assertEqual(
            ["remote-prepare"],
            [_subcommand(argv) for argv in self.capture_calls])
        self.assertEqual(["github-pull"], self.logged_subcommands())
        self.assertEqual(0, self.summary.stop)
        self.assertEqual([], self.summary.blocked)

    def test_remote_prepare_failure_blocks_before_github_pull(self):
        self.patch_argv_helpers(
            capture=lambda argv: (
                1, "REMOTE-FEHLER: kaputt\nweitere Zeile"))

        result = self.module._prepare_remote(
            self.config, self.state, self.summary)

        self.assertFalse(result.ok)
        self.assertEqual(1, result.remote_rc)
        self.assertEqual(1, self.summary.stop)
        self.assertEqual(
            "Git-Remote für F1 nicht bereit: REMOTE-FEHLER: kaputt",
            self.summary.block_reason)
        self.assertEqual(["F1"], self.blocked_ids())
        self.assertNotIn("github-pull", self.logged_subcommands())

    def test_github_pull_failure_only_warns_and_continues(self):
        self.patch_argv_helpers(
            capture=lambda argv: (0, "REMOTE: local"),
            logged=lambda argv: 1 if "github-pull" in argv else 0)

        result = self.module._prepare_remote(
            self.config, self.state, self.summary)

        self.assertTrue(result.ok)
        self.assertEqual(0, self.summary.stop)
        self.assertEqual([], self.summary.blocked)
        self.assertIn("HINWEIS", self.log_text())
        self.assertIn("GitHub-Pull", self.log_text())

    # -- _prepare_worktree -----------------------------------------------

    def worktree_config(self):
        runs_py = self.root / "vibe_runs.py"
        runs_py.write_text("", encoding="utf-8")
        self.config = self.build_config(runs_py=str(runs_py))

    def test_worktree_section_creates_registers_and_builds_filter(self):
        self.worktree_config()
        self.patch_argv_helpers()
        self.patch(
            self.module, "_build_stream_filter",
            lambda *args, **kwargs: ["cat"])

        result = self.module._prepare_worktree(
            self.config, self.state, self.summary)

        self.assertTrue(result.ok)
        self.assertEqual(["create"], self.created)
        self.assertEqual(1, self.summary.packages)
        self.assertEqual("abc123", self.state.package_base)
        self.assertEqual(
            str(self.worktree) + "-baseline", self.summary.baseline)
        self.assertEqual((self.config.project, "HEAD"), self.rev_parse_calls[0])
        self.assertEqual(["cat"], self.summary.stream_filter)
        self.assertEqual(0, self.summary.stop)
        subcommands = self.logged_subcommands()
        self.assertIn("worktree-register", subcommands)
        self.assertIn("mark-start", subcommands)
        self.assertLess(
            subcommands.index("worktree-register"),
            subcommands.index("mark-start"))
        self.assertIn("Arbeitspaket F1", self.log_text())

    def test_worktree_creation_failure_blocks_after_counting_the_package(self):
        self.patch(self.module, "create_worktree", lambda *args, **kwargs: False)
        self.patch_argv_helpers()

        result = self.module._prepare_worktree(
            self.config, self.state, self.summary)

        self.assertFalse(result.ok)
        self.assertEqual(1, self.summary.stop)
        self.assertEqual(1, self.summary.packages)
        self.assertEqual(
            "Arbeitskopie/Branch für F1 konnte nicht angelegt werden.",
            self.summary.block_reason)
        self.assertEqual(["F1"], self.blocked_ids())
        self.assertNotIn("worktree-register", self.logged_subcommands())
        self.assertNotIn("mark-start", self.logged_subcommands())

    # -- _prepare_notes --------------------------------------------------

    def prepare_env(self, content="VIBE=1\n"):
        vibe = self.worktree / ".vibe"
        vibe.mkdir(exist_ok=True)
        (vibe / "project.env").write_text(content, encoding="utf-8")
        return content

    def test_notes_section_copies_notes_and_hashes_project_env(self):
        self.state.worktree = str(self.worktree)
        content = self.prepare_env()
        self.patch_argv_helpers()
        self.patch(
            self.module, "package_file_hash", lambda path: "hash-1")

        result = self.module._prepare_notes(
            self.config, self.state, self.summary)

        self.assertTrue(result.ok)
        self.assertEqual(["copy-notes"], self.logged_subcommands())
        self.assertEqual("hash-1", self.state.project_env_hash)
        self.assertEqual(0, self.summary.stop)
        self.assertEqual(content, (self.worktree / ".vibe" / "project.env")
                         .read_text(encoding="utf-8"))

    def test_reconnect_skips_copy_notes_but_still_hashes_project_env(self):
        self.state.worktree = str(self.worktree)
        self.state.reconnect = 1
        self.prepare_env()
        self.patch_argv_helpers()
        self.patch(
            self.module, "package_file_hash", lambda path: "hash-2")

        result = self.module._prepare_notes(
            self.config, self.state, self.summary)

        self.assertTrue(result.ok)
        self.assertNotIn("copy-notes", self.logged_subcommands())
        self.assertIn("RECONNECT", self.log_text())
        self.assertIn("copy-notes übersprungen", self.log_text())
        self.assertEqual("hash-2", self.state.project_env_hash)

    def test_notes_failure_blocks_the_package(self):
        self.state.worktree = str(self.worktree)
        self.patch_argv_helpers(
            logged=lambda argv: 1 if "copy-notes" in argv else 0)

        result = self.module._prepare_notes(
            self.config, self.state, self.summary)

        self.assertFalse(result.ok)
        self.assertEqual(1, self.summary.stop)
        self.assertEqual(
            "Arbeitsnotizen konnten nicht in die Arbeitskopie "
            "übernommen werden.",
            self.summary.block_reason)
        self.assertEqual(["F1"], self.blocked_ids())

    def test_notes_without_project_env_leave_the_hash_empty(self):
        self.state.worktree = str(self.worktree)
        self.patch_argv_helpers()

        result = self.module._prepare_notes(
            self.config, self.state, self.summary)

        self.assertTrue(result.ok)
        self.assertEqual("", self.state.project_env_hash)

    # -- _prepare_prompt -------------------------------------------------

    def test_prompt_section_builds_the_agent_contract_only(self):
        self.config = self.build_config(question_hint="FRAGE-HINWEIS")
        self.state.title = "Titel"
        self.state.description = "Beschreibung"
        self.state.worktree = str(self.worktree)
        self.state.branch = "feature/test/f1"
        self.state.baseline = str(self.worktree) + "-baseline"
        self.state.prompt = ""

        result = self.module._prepare_prompt(self.config, self.state)

        self.assertTrue(result.ok)
        prompt = self.state.prompt
        for fragment in (
            "Arbeitspaket F1",
            "Titel",
            "Beschreibung",
            str(self.worktree) + "/TICKET-F1.json",
            self.state.branch,
            self.config.project,
            self.state.baseline,
            "docs/features/F1.md",
            "docs/reviews/F1-review",
            "FRAGE-HINWEIS",
        ):
            self.assertIn(fragment, prompt)
        self.assertEqual("F1", self.state.package_id)
        self.assertEqual("Titel", self.state.title)
        self.assertNotEqual("", self.state.prompt)

    def test_prompt_without_instruction_has_no_follow_up_section(self):
        """Ohne Anschluss-Anweisung bleibt der Prompt frei von einem
        Anschluss-Abschnitt (die Fachanweisung steht nur im ersten Paket
        eines Laufs mit Anweisung und wird dort genau einmal ergänzt)."""
        self.state.title = "Titel"
        self.state.description = "Beschreibung"
        self.state.worktree = str(self.worktree)
        self.state.branch = "feature/test/f1"
        self.state.baseline = str(self.worktree) + "-baseline"
        self.state.prompt = ""

        result = self.module._prepare_prompt(self.config, self.state)

        self.assertTrue(result.ok)
        self.assertNotIn("Anschluss-Anweisung", self.state.prompt)


# ===========================================================================
# Frühe Abbruchpfade der beiden alten Phasenfunktionen
# ===========================================================================

# Jede Zeile steht für einen ``return``-Pfad der alten Funktionen. Die Tests
# unten prüfen je Zeile dieselben beobachtbaren Statusübergänge, unabhängig
# davon, in welchen Abschnitt der Code verschoben wurde.
EARLY_RETURN_PATHS = (
    {
        "name": "prepare_remote_failure",
        "phase": "prepare",
        "arrange": "arrange_prepare_remote_failure",
        "expected": {
            "action": "break",
            "stop": 1,
            "blocked": ["F1"],
            "block_reason_exact":
                "Git-Remote für F1 nicht bereit: REMOTE-FEHLER: kaputt",
            "waiting_merge": [],
            "package_done": 0,
        },
    },
    {
        "name": "prepare_worktree_failure",
        "phase": "prepare",
        "arrange": "arrange_prepare_worktree_failure",
        "expected": {
            "action": "break",
            "stop": 1,
            "blocked": ["F1"],
            "block_reason_exact":
                "Arbeitskopie/Branch für F1 konnte nicht angelegt werden.",
            "waiting_merge": [],
            "package_done": 0,
        },
    },
    {
        "name": "prepare_copy_notes_failure",
        "phase": "prepare",
        "arrange": "arrange_prepare_copy_notes_failure",
        "expected": {
            "action": "break",
            "stop": 1,
            "blocked": ["F1"],
            "block_reason_exact":
                "Arbeitsnotizen konnten nicht in die Arbeitskopie "
                "übernommen werden.",
            "waiting_merge": [],
            "package_done": 0,
        },
    },
    {
        "name": "finish_integration_failure",
        "phase": "finish",
        "arrange": "arrange_finish_integration_failure",
        "expected": {
            "status": "blocked",
            "stop": 1,
            "blocked": ["F1"],
            "block_reason_exact": "Merge-Konflikt mit der Basis",
            "waiting_merge": [],
            "package_done": 0,
        },
    },
    {
        "name": "finish_complete_local_failure",
        "phase": "finish",
        "arrange": "arrange_finish_complete_local_failure",
        "expected": {
            "status": "blocked",
            "stop": 1,
            "blocked": ["F1"],
            "block_reason_exact":
                "Lokaler Git-Abschluss für F1 fehlgeschlagen: "
                "Lokaler Git-Abschluss kaputt",
            "waiting_merge": [],
            "package_done": 0,
        },
    },
    {
        "name": "finish_complete_github_failure",
        "phase": "finish",
        "arrange": "arrange_finish_complete_github_failure",
        "expected": {
            "status": "blocked",
            "stop": 1,
            "blocked": ["F1"],
            "block_reason_exact":
                "GitHub-Abschluss für F1 fehlgeschlagen "
                "(Push/Merge-Request): Push abgelehnt",
            "waiting_merge": [],
            "package_done": 0,
        },
    },
    {
        "name": "finish_local_ff_pull_failure",
        "phase": "finish",
        "arrange": "arrange_finish_local_ff_pull_failure",
        "expected": {
            "status": "blocked",
            "stop": 1,
            "blocked": ["F1"],
            "block_reason_exact":
                "Lokaler Git-Abschluss für F1 fehlgeschlagen "
                "(Fast-Forward): FF-PULL kaputt",
            "waiting_merge": [],
            "package_done": 0,
        },
    },
    {
        "name": "finish_local_close_failure",
        "phase": "finish",
        "arrange": "arrange_finish_local_close_failure",
        "expected": {
            "status": "blocked",
            "stop": 1,
            "blocked": ["F1"],
            "block_reason_exact":
                "Ticket-Nachweis für F1 konnte nicht in den Projektordner "
                "geschrieben werden.",
            "waiting_merge": [],
            "package_done": 0,
        },
    },
    {
        "name": "finish_auto_merge_close_failure",
        "phase": "finish",
        "arrange": "arrange_finish_auto_merge_close_failure",
        "env": {"GITHUB_AUTO_MERGE": "1"},
        "expected": {
            "status": "blocked",
            "stop": 1,
            "blocked": ["F1"],
            "block_reason_exact":
                "Kosten/Sessions für F1 konnten nicht abgeschlossen werden.",
            "waiting_merge": [],
            "package_done": 0,
        },
    },
    {
        "name": "finish_auto_merge_waiting",
        "phase": "finish",
        "arrange": "arrange_finish_auto_merge_waiting",
        "env": {"GITHUB_AUTO_MERGE": "1"},
        "expected": {
            "status": "waiting",
            "stop": 1,
            "blocked": ["F1"],
            "waiting_merge_contains": ["F1"],
            "package_done": 0,
        },
    },
    {
        "name": "finish_no_auto_merge_waiting",
        "phase": "finish",
        "arrange": "arrange_finish_no_auto_merge_waiting",
        "env": {"GITHUB_AUTO_MERGE": ""},
        "expected": {
            "status": "waiting",
            "stop": 1,
            "blocked": ["F1"],
            "waiting_merge_contains": ["F1"],
            "package_done": 0,
        },
    },
    {
        "name": "finish_direct_merge_failure",
        "phase": "finish",
        "arrange": "arrange_finish_direct_merge_failure",
        "expected": {
            "status": "blocked",
            "stop": 1,
            "blocked": ["F1"],
            "block_reason_exact": "Merge für F1 fehlgeschlagen.",
            "waiting_merge": [],
            "package_done": 0,
        },
    },
    {
        "name": "finish_direct_close_failure",
        "phase": "finish",
        "arrange": "arrange_finish_direct_close_failure",
        "expected": {
            "status": "blocked",
            "stop": 1,
            "blocked": ["F1"],
            "block_reason_exact":
                "Ticket-Nachweis für F1 konnte nicht in den Projektordner "
                "geschrieben werden.",
            "waiting_merge": [],
            "package_done": 0,
        },
    },
)


def early_return_cases(phase):
    return tuple(
        case for case in EARLY_RETURN_PATHS if case["phase"] == phase)


def _assert_status_case(testcase, case, result):
    expected = case["expected"]
    if "action" in expected:
        testcase.assertEqual(expected["action"], result.action)
    if "status" in expected:
        testcase.assertEqual(expected["status"], result.status)
    testcase.assertEqual(expected["stop"], testcase.summary.stop)
    testcase.assertEqual(expected["blocked"], testcase.blocked_ids())
    if "block_reason_exact" in expected:
        testcase.assertEqual(
            expected["block_reason_exact"], testcase.summary.block_reason)
    if "waiting_merge" in expected:
        testcase.assertEqual(
            expected["waiting_merge"], testcase.summary.waiting_merge)
    for fragment in expected.get("waiting_merge_contains", ()):
        testcase.assertTrue(
            any(fragment in entry for entry in testcase.summary.waiting_merge),
            "%r fehlt in %r" % (fragment, testcase.summary.waiting_merge))
    testcase.assertEqual(expected["package_done"], testcase.state.package_done)


class PrepareEarlyReturnPathTest(PrepareTestBase):
    """Tabellenzeilen: jeder frühe Abbruch der Vorbereitung bleibt erhalten."""

    def run_case(self, name):
        case = next(
            entry for entry in early_return_cases("prepare")
            if entry["name"] == name)
        getattr(self, case["arrange"])()
        result = self.module._package_prepare_phase(
            self.config, self.state, self.summary)
        _assert_status_case(self, case, result)

    def arrange_prepare_remote_failure(self):
        self.patch_argv_helpers(
            capture=lambda argv: (1, "REMOTE-FEHLER: kaputt"))

    def arrange_prepare_worktree_failure(self):
        self.patch_argv_helpers(
            capture=lambda argv: (0, "REMOTE: local"))
        self.patch(self.module, "create_worktree", lambda *args, **kwargs: False)

    def arrange_prepare_copy_notes_failure(self):
        self.patch_argv_helpers(
            capture=lambda argv: (0, "REMOTE: local"),
            logged=lambda argv: 1 if "copy-notes" in argv else 0)

    def test_prepare_remote_failure(self):
        self.run_case("prepare_remote_failure")

    def test_prepare_worktree_failure(self):
        self.run_case("prepare_worktree_failure")

    def test_prepare_copy_notes_failure(self):
        self.run_case("prepare_copy_notes_failure")


# ===========================================================================
# Versuchszustand und Fortsetzungskette
# ===========================================================================


class PrepareAttemptStateTest(PackagePhaseTestCase):
    def setUp(self):
        super().setUp()
        self.runs_py = self.root / "vibe_runs.py"
        self.runs_py.write_text("", encoding="utf-8")
        self.config = self.build_config(runs_py=str(self.runs_py))
        self.state.worktree = str(self.root / "worktree")

    def run_phase(self):
        self.module._package_prepare_attempt_state(
            self.config, self.state, self.summary)

    def test_pending_session_is_consumed_by_the_first_package(self):
        self.summary.continue_pending = "ses_1"

        self.run_phase()

        self.assertEqual("ses_1", self.state.resume_session)
        self.assertEqual("", self.summary.continue_pending)

    def test_pending_session_waits_for_the_named_resume_package(self):
        self.config = self.build_config(
            runs_py=str(self.runs_py), resume_package="F2")
        self.summary.continue_pending = "ses_1"

        self.run_phase()

        self.assertEqual("", self.state.resume_session)
        self.assertEqual("ses_1", self.summary.continue_pending)

    def test_named_resume_package_consumes_the_pending_session(self):
        self.config = self.build_config(
            runs_py=str(self.runs_py), resume_package="F1")
        self.summary.continue_pending = "ses_1"

        self.run_phase()

        self.assertEqual("ses_1", self.state.resume_session)
        self.assertEqual("", self.summary.continue_pending)

    def test_session_from_another_worktree_is_not_continued(self):
        self.config = self.build_config(
            runs_py=str(self.runs_py),
            resume_worktree=str(self.root / "andere-arbeitskopie"))
        self.summary.continue_pending = "ses_1"
        self.patch_argv_helpers(capture=lambda argv: (0, ""))

        self.run_phase()

        self.assertEqual("", self.state.resume_session)

    def test_stored_session_is_resumed_instead(self):
        self.patch_argv_helpers(
            capture=lambda argv: (0, "ses_gespeichert"))

        self.run_phase()

        self.assertEqual("ses_gespeichert", self.state.stored_session)
        self.assertEqual("ses_gespeichert", self.state.resume_session)

    def test_attempt_counters_are_reset_for_the_package(self):
        self.state.attempt = 5
        self.state.package_done = 1

        self.run_phase()

        self.assertEqual(0, self.state.attempt)
        self.assertEqual(0, self.state.package_done)


# ===========================================================================
# Versuchsphase
# ===========================================================================


class RunAttemptsTest(PackagePhaseTestCase):
    def setUp(self):
        super().setUp()
        self.run_agent_calls = []
        self.verify_calls = []
        self.finish_calls = []
        self.classify_calls = []
        self.patch(self.module, "read_state_session", lambda *args, **kwargs: "")

    def verify(self, status="ready"):
        def fake(*args, **kwargs):
            self.verify_calls.append(status)
            return self.module.VerifyResult(status=status, package_ok=1)
        return self.patch(self.module, "_package_verify_phase", fake)

    def finish(self, status="finished"):
        def fake(*args, **kwargs):
            self.finish_calls.append(status)
            return self.module.FinishResult(status=status)
        return self.patch(self.module, "_package_finish_phase", fake)

    def classify(self, action="break"):
        def fake(*args, **kwargs):
            self.classify_calls.append(action)
            return self.module.RetryResult(
                action=action, error_class="network")
        return self.patch(self.module, "_package_classify_retry", fake)

    def test_successful_agent_runs_verify_and_finish(self):
        self.patch(
            self.module, "run_agent",
            lambda *args, **kwargs: self.run_agent_calls.append("run") or 0)
        self.verify("ready")
        self.finish("finished")

        result = self.module._package_run_attempts(
            self.config, self.state, self.summary)

        self.assertEqual(1, len(self.run_agent_calls))
        self.assertEqual(["ready"], self.verify_calls)
        self.assertEqual(["finished"], self.finish_calls)
        self.assertEqual(1, self.state.attempt)
        self.assertEqual(0, self.summary.stop)
        self.assertEqual(0, result.agent_rc)

    def test_failed_private_server_blocks_without_verification(self):
        Path(self.config.server_failed_file).write_text(
            "Quota-Fehler\n", encoding="utf-8")
        self.patch(
            self.module, "run_agent",
            lambda *args, **kwargs: self.run_agent_calls.append("run") or 0)
        self.verify("ready")

        result = self.module._package_run_attempts(
            self.config, self.state, self.summary)

        self.assertEqual(1, self.summary.stop)
        self.assertIn("Quota-Fehler", self.block_reason(result))
        self.assertIn("F1", self.blocked_ids())
        self.assertEqual([], self.verify_calls)

    def test_agent_error_is_classified(self):
        self.patch(
            self.module, "run_agent",
            lambda *args, **kwargs: self.run_agent_calls.append("run") or 7)
        self.classify(action="break")
        self.verify("ready")

        self.module._package_run_attempts(
            self.config, self.state, self.summary)

        self.assertEqual(1, len(self.run_agent_calls))
        self.assertEqual(["break"], self.classify_calls)
        self.assertEqual([], self.verify_calls)
        self.assertEqual(1, self.state.attempt)


# ===========================================================================
# Prüfphase
# ===========================================================================


class VerifyPhaseTest(PackagePhaseTestCase):
    def setUp(self):
        super().setUp()
        self.repairs = []
        self.patch_argv_helpers(logged=lambda argv: 0)
        self.patch(
            self.module, "guard_transported_files",
            lambda *args, **kwargs: self.module.GuardResult(ok=True))
        self.patch(
            self.module, "run_package_tests",
            lambda *args, **kwargs: self.module.CommandResult(0, ""))
        self.patch(
            self.module, "gate_ok",
            lambda *args, **kwargs: self.module.CommandResult(0, ""))

    def repair(self, result):
        def fake(*args, **kwargs):
            self.repairs.append(args)
            return result
        self.patch(self.module, "repair_package_finding", fake)

    def test_tampered_transport_blocks_the_package(self):
        self.patch(
            self.module, "guard_transported_files",
            lambda *args, **kwargs: self.module.GuardResult(
                ok=False, tampered_file=".vibe/project.env"))

        result = self.module._package_verify_phase(
            self.config, self.state, self.summary)

        self.assertEqual("blocked", result.status)
        self.assertEqual(1, self.summary.stop)
        self.assertIn(".vibe/project.env", self.block_reason(result))
        self.assertIn("F1", self.blocked_ids())

    def test_red_package_tests_start_a_repair_round(self):
        outcomes = iter([self.module.CommandResult(1, "kaputt")])
        self.patch(
            self.module, "run_package_tests",
            lambda *args, **kwargs: next(
                outcomes, self.module.CommandResult(0, "")))
        self.repair(self.module.RepairResult(ok=True))

        result = self.module._package_verify_phase(
            self.config, self.state, self.summary)

        self.assertEqual(["ready"], [result.status])
        self.assertEqual(1, len(self.repairs))
        self.assertEqual(0, self.summary.stop)

    def test_red_gate_starts_a_repair_round(self):
        gates = iter([self.module.CommandResult(1, "Schranke rot")])
        self.patch(
            self.module, "gate_ok",
            lambda *args, **kwargs: next(
                gates, self.module.CommandResult(0, "")))
        self.repair(self.module.RepairResult(ok=True))

        result = self.module._package_verify_phase(
            self.config, self.state, self.summary)

        self.assertEqual("ready", result.status)
        self.assertEqual(1, len(self.repairs))

    def test_repair_returncode_two_skips_the_package(self):
        outcomes = iter([self.module.CommandResult(1, "kaputt")])
        self.patch(
            self.module, "run_package_tests",
            lambda *args, **kwargs: next(
                outcomes, self.module.CommandResult(0, "")))
        self.repair(self.module.RepairResult(
            ok=False, returncode=2,
            barrier_note="auf Nutzerentscheidung übersprungen"))

        result = self.module._package_verify_phase(
            self.config, self.state, self.summary)

        self.assertEqual("skip", result.status)
        self.assertIn("F1", self.summary.skip)
        self.assertIn("F1", self.blocked_ids())
        self.assertEqual(0, self.summary.stop)

    def test_green_package_is_ready_without_repair(self):
        result = self.module._package_verify_phase(
            self.config, self.state, self.summary)

        self.assertEqual("ready", result.status)
        self.assertEqual(1, result.package_ok)
        self.assertEqual([], self.repairs)
        self.assertEqual(0, self.summary.stop)


# ===========================================================================
# Abschlussphase
# ===========================================================================


class FinishPhaseTest(PackagePhaseTestCase):
    def setUp(self):
        super().setUp()
        self.finished = []
        self.fallbacks = []
        self.patch(
            self.module, "_append_text", lambda *args, **kwargs: None)
        self.patch(
            self.module, "ensure_mergeable_package",
            lambda *args, **kwargs: self.module.RepairResult(ok=True))
        self.patch(
            self.module, "finish_closed_package",
            self.fake_finish_closed)
        self.patch(
            self.module, "pr_only_fallback", self.fake_pr_only_fallback)
        self.patch(
            self.module, "_remote_ff_pull",
            lambda *args, **kwargs: self.module.RemotePullResult(
                ok=True, output="REMOTE: local"))

    def fake_finish_closed(self, *args, **kwargs):
        self.finished.append("closed")
        return self.module.FinishResult(status="finished")

    def fake_pr_only_fallback(self, *args, **kwargs):
        self.fallbacks.append("waiting")
        self.summary.waiting_merge.append("F1")
        self.summary.stop = 1

    def capture(self, responses):
        def fake(*args, **kwargs):
            argv = _argv(args)
            return responses.get(_subcommand(argv), (0, ""))
        self.patch(self.module, "_capture_stdout", fake)

    def test_non_mergeable_package_blocks(self):
        def not_mergeable(config, state, summary, *args, **kwargs):
            state.repair_error = "Merge-Konflikt mit der Basis"
            return self.module.RepairResult(
                ok=False, error=state.repair_error)

        self.patch(
            self.module, "ensure_mergeable_package", not_mergeable)

        result = self.module._package_finish_phase(
            self.config, self.state, self.summary)

        self.assertEqual("blocked", result.status)
        self.assertEqual(1, self.summary.stop)
        self.assertIn("Merge-Konflikt", self.block_reason(result))
        self.assertEqual([], self.finished)

    def test_github_complete_failure_blocks(self):
        self.capture({"github-complete": (1, "GitHub-Abschluss kaputt")})

        result = self.module._package_finish_phase(
            self.config, self.state, self.summary)

        self.assertEqual("blocked", result.status)
        self.assertEqual(1, self.summary.stop)
        self.assertIn("GitHub-Abschluss", self.block_reason(result))
        self.assertEqual([], self.finished)

    def test_local_completion_closes_the_package(self):
        self.capture({"github-complete": (0, "REMOTE: local")})

        result = self.module._package_finish_phase(
            self.config, self.state, self.summary)

        self.assertEqual("finished", result.status)
        self.assertEqual("local", result.remote_out)
        self.assertEqual(["closed"], self.finished)
        self.assertEqual([], self.fallbacks)

    def test_open_merge_request_waits_instead_of_closing(self):
        self.capture({
            "github-complete": (
                0,
                "REMOTE: github\n"
                "ABGABE: Paket fertig, Merge-Request https://example.test/pr/7",
            ),
        })

        with mock.patch.dict(os.environ, {"GITHUB_AUTO_MERGE": ""}):
            result = self.module._package_finish_phase(
                self.config, self.state, self.summary)

        self.assertEqual("waiting", result.status)
        self.assertEqual(["waiting"], self.fallbacks)
        self.assertEqual(["F1"], self.summary.waiting_merge)
        self.assertEqual([], self.finished)


class FinishTestBase(PackagePhaseTestCase):
    """Gemeinsame Attrappen für die Abschluss-Abschnitte."""

    def setUp(self):
        super().setUp()
        self.finished = []
        self.fallbacks = []
        self.ensure_calls = 0
        self.merge_calls = []
        self.session = ""
        self.finish_status = "finished"
        self.finish_block_reason = ""
        self.ensure_result = self.module.RepairResult(ok=True)
        self.ensure_results = []
        self.remote_pull_result = self.module.RemotePullResult(
            ok=True, output="REMOTE: local")
        self.merge_result = True
        self.patch(self.module, "_append_text", lambda *args, **kwargs: None)
        self.patch(self.module, "ensure_mergeable_package", self.fake_ensure)
        self.patch(self.module, "finish_closed_package", self.fake_finish_closed)
        self.patch(self.module, "pr_only_fallback", self.fake_pr_only_fallback)
        self.patch(self.module, "_remote_ff_pull", self.fake_remote_pull)
        self.patch(self.module, "merge_package", self.fake_merge)
        self.patch(
            self.module, "read_state_session",
            lambda *args, **kwargs: self.session)

    def fake_ensure(self, config, state, summary):
        self.ensure_calls += 1
        if self.ensure_results:
            return self.ensure_results.pop(0)
        return self.ensure_result

    def fake_finish_closed(self, config, state, summary):
        self.finished.append("closed")
        if self.finish_status == "finished":
            state.package_done = 1
            return self.module.FinishResult(
                status="finished", pr_url=state.pr_url,
                verified_squash=state.verified_squash)
        summary.block_reason = self.finish_block_reason
        self.module.record_block(
            summary, state.package_id, summary.block_reason)
        return self.module.FinishResult(
            status="blocked", block_reason=summary.block_reason)

    def fake_pr_only_fallback(self, config, state, summary, reason=""):
        self.fallbacks.append(reason)
        self.module.record_block(
            summary, state.package_id, "PR-only: wartet auf Merge")
        summary.waiting_merge.append(
            "%s — Merge-Request %s" % (state.package_id, state.pr_url))
        summary.stop = 1

    def fake_remote_pull(self, config):
        return self.remote_pull_result

    def fake_merge(self, config, state):
        self.merge_calls.append("merge")
        return self.merge_result

    def runs_config(self):
        runs_py = self.root / "vibe_runs.py"
        runs_py.write_text("", encoding="utf-8")
        self.config = self.build_config(runs_py=str(runs_py))

    def capture_sequence(self, sequences):
        queues = {name: list(values) for name, values in sequences.items()}

        def fake(*args, **kwargs):
            argv = _argv(args)
            queue = queues.get(_subcommand(argv))
            if queue:
                return queue.pop(0)
            return 0, ""

        self.patch_argv_helpers(capture=fake)


class FinishSectionTest(FinishTestBase):
    """Die Abschlussphase ist in benannte Abschnitte zerlegt."""

    # -- _finish_integration_state ---------------------------------------

    def test_integration_section_passes_when_mergeable(self):
        result = self.module._finish_integration_state(
            self.config, self.state, self.summary)

        self.assertTrue(result.ok)
        self.assertEqual(1, self.ensure_calls)
        self.assertEqual(0, self.summary.stop)
        self.assertEqual([], self.summary.blocked)

    def test_integration_section_blocks_with_the_repair_error(self):
        self.state.repair_error = "Merge-Konflikt mit der Basis"
        self.ensure_result = self.module.RepairResult(ok=False)

        result = self.module._finish_integration_state(
            self.config, self.state, self.summary)

        self.assertFalse(result.ok)
        self.assertEqual(1, self.summary.stop)
        self.assertEqual(
            "Merge-Konflikt mit der Basis", self.summary.block_reason)
        self.assertEqual(["F1"], self.blocked_ids())

    # -- _finish_delivery ------------------------------------------------

    def test_delivery_section_reports_the_local_completion(self):
        self.patch_argv_helpers(
            capture=lambda argv: (0, "REMOTE: local"))

        result = self.module._finish_delivery(
            self.config, self.state, self.summary)

        self.assertTrue(result.ok)
        self.assertEqual("local", result.remote_out)
        self.assertEqual(0, result.complete_rc)
        self.assertEqual("REMOTE: local", result.complete_output)
        self.assertEqual("", result.worktree_session)
        self.assertEqual("", self.state.pr_url)
        self.assertEqual([], self.summary.blocked)

    def test_delivery_section_parses_merge_requests_and_keeps_none_empty(self):
        cases = (
            ("ABGABE: Paket fertig, Merge-Request https://example.test/pr/7",
             "https://example.test/pr/7"),
            ("ABGABE: Paket fertig, Merge-Request keine", ""),
            ("ABGABE: Paket fertig, Merge-Request https://example.test/pr/1\n"
             "ABGABE: Paket fertig, Merge-Request https://example.test/pr/2",
             "https://example.test/pr/2"),
        )
        for output, expected in cases:
            with self.subTest(output=output):
                self.state = self.module.PackageState(package_id="F1")
                self.summary = self.module.RunSummary()
                self.patch_argv_helpers(
                    capture=lambda argv, value=output: (0, value))

                result = self.module._finish_delivery(
                    self.config, self.state, self.summary)

                self.assertTrue(result.ok)
                self.assertEqual(expected, self.state.pr_url)

    def test_delivery_section_blocks_local_failures_with_the_local_text(self):
        self.patch_argv_helpers(
            capture=lambda argv: (
                1, "Lokaler Git-Abschluss kaputt\nREMOTE: local"))

        result = self.module._finish_delivery(
            self.config, self.state, self.summary)

        self.assertFalse(result.ok)
        self.assertEqual("local", result.remote_out)
        self.assertEqual(1, result.complete_rc)
        self.assertEqual(1, self.summary.stop)
        self.assertEqual(
            "Lokaler Git-Abschluss für F1 fehlgeschlagen: "
            "Lokaler Git-Abschluss kaputt",
            self.summary.block_reason)
        self.assertEqual(["F1"], self.blocked_ids())

    def test_delivery_section_blocks_github_failures_with_the_github_text(self):
        self.patch_argv_helpers(
            capture=lambda argv: (1, "Push abgelehnt\nREMOTE: github"))

        result = self.module._finish_delivery(
            self.config, self.state, self.summary)

        self.assertFalse(result.ok)
        self.assertEqual("github", result.remote_out)
        self.assertEqual(
            "GitHub-Abschluss für F1 fehlgeschlagen "
            "(Push/Merge-Request): Push abgelehnt",
            self.summary.block_reason)

    def test_delivery_section_explains_an_empty_failure_output(self):
        self.patch_argv_helpers(capture=lambda argv: (1, ""))

        result = self.module._finish_delivery(
            self.config, self.state, self.summary)

        self.assertFalse(result.ok)
        self.assertEqual(1, result.complete_rc)
        self.assertEqual("", result.complete_output)
        self.assertIn("keine Ausgabe des Unterbefehls", self.summary.block_reason)
        self.assertIn("vibe_github.py", self.summary.block_reason)

    def test_delivery_section_registers_worktree_with_session_and_pr_url(self):
        self.runs_config()
        self.session = "ses_42"
        url = "https://example.test/pr/9"
        self.state.worktree = str(self.root / "worktree")
        self.state.branch = "feature/test/f1"
        self.state.package_base = "abc123"
        self.patch_argv_helpers(
            capture=lambda argv: (
                0, "REMOTE: github\nABGABE: Paket fertig, Merge-Request "
                + url))

        result = self.module._finish_delivery(
            self.config, self.state, self.summary)

        self.assertTrue(result.ok)
        self.assertEqual(url, self.state.pr_url)
        self.assertEqual("ses_42", result.worktree_session)
        registration = next(
            argv for argv in self.logged_calls
            if "worktree-register" in argv)
        self.assertEqual(url, _flag_value(registration, "--pr-url"))
        self.assertEqual("ses_42", _flag_value(registration, "--session"))
        self.assertEqual(
            self.state.branch, _flag_value(registration, "--branch"))
        self.assertEqual(
            self.state.worktree, _flag_value(registration, "--path"))
        self.assertEqual(
            self.state.package_base, _flag_value(registration, "--base-commit"))

    # -- _finish_local_integration ---------------------------------------

    def test_local_integration_fast_forwards_and_closes(self):
        self.state.verified_squash = 1
        self.remote_pull_result = self.module.RemotePullResult(
            ok=True, output="REMOTE: local")

        result = self.module._finish_local_integration(
            self.config, self.state, self.summary)

        self.assertTrue(result.ok)
        self.assertEqual("REMOTE: local", result.remote_pull_output)
        self.assertEqual(0, self.state.verified_squash)
        self.assertEqual(["closed"], self.finished)
        self.assertEqual(1, self.state.package_done)
        self.assertEqual(0, self.summary.stop)

    def test_local_integration_blocks_when_the_fast_forward_fails(self):
        self.remote_pull_result = self.module.RemotePullResult(
            ok=False, output="FF-PULL kaputt")

        result = self.module._finish_local_integration(
            self.config, self.state, self.summary)

        self.assertFalse(result.ok)
        self.assertEqual(1, self.summary.stop)
        self.assertEqual(
            "Lokaler Git-Abschluss für F1 fehlgeschlagen (Fast-Forward): "
            "FF-PULL kaputt",
            self.summary.block_reason)
        self.assertEqual(["F1"], self.blocked_ids())
        self.assertEqual([], self.finished)

    def test_local_integration_propagates_a_blocked_close_without_second_block(self):
        self.finish_status = "blocked"
        self.finish_block_reason = (
            "Ticket-Nachweis für F1 konnte nicht in den Projektordner "
            "geschrieben werden.")

        result = self.module._finish_local_integration(
            self.config, self.state, self.summary)

        self.assertFalse(result.ok)
        self.assertEqual(1, self.summary.stop)
        self.assertEqual(self.finish_block_reason, self.summary.block_reason)
        self.assertEqual(["F1"], self.blocked_ids())
        self.assertEqual(["closed"], self.finished)
        self.assertEqual(0, self.state.package_done)

    # -- _finish_merge_request -------------------------------------------

    def merge_request_env(self, value="1"):
        return mock.patch.dict(os.environ, {"GITHUB_AUTO_MERGE": value})

    def test_auto_merge_success_pulls_closes_and_forgets_the_worktree(self):
        self.runs_config()
        self.state.pr_url = "https://example.test/pr/1"
        self.patch_argv_helpers(capture=lambda argv: {
            "github-merge": (0, "Merge ok"),
            "github-pull": (0, ""),
        }.get(_subcommand(argv), (0, "")))

        with self.merge_request_env():
            result = self.module._finish_merge_request(
                self.config, self.state, self.summary)

        self.assertTrue(result.ok)
        self.assertFalse(result.waiting)
        self.assertEqual(0, result.merge_rc)
        self.assertEqual("Merge ok", result.merge_output)
        self.assertEqual(1, self.state.verified_squash)
        self.assertEqual(["closed"], self.finished)
        subcommands = self.logged_subcommands()
        self.assertIn("github-pull", subcommands)
        self.assertIn("sessions-forget-worktree", subcommands)
        self.assertEqual(0, self.summary.stop)

    def test_auto_merge_close_failure_stops_without_forgetting(self):
        self.runs_config()
        self.state.pr_url = "https://example.test/pr/1"
        self.finish_status = "blocked"
        self.finish_block_reason = (
            "Kosten/Sessions für F1 konnten nicht abgeschlossen werden.")
        self.patch_argv_helpers(capture=lambda argv: {
            "github-merge": (0, "Merge ok"),
            "github-pull": (0, ""),
        }.get(_subcommand(argv), (0, "")))

        with self.merge_request_env():
            result = self.module._finish_merge_request(
                self.config, self.state, self.summary)

        self.assertFalse(result.ok)
        self.assertFalse(result.waiting)
        self.assertEqual(1, self.summary.stop)
        self.assertEqual(1, self.state.verified_squash)
        self.assertEqual(self.finish_block_reason, self.summary.block_reason)
        self.assertNotIn(
            "sessions-forget-worktree", self.logged_subcommands())

    def test_auto_merge_conflict_retries_once_after_a_push(self):
        self.runs_config()
        self.state.pr_url = "https://example.test/pr/1"
        self.capture_sequence({
            "github-merge": [(2, "Merge-Konflikt"), (0, "Merge ok")],
            "github-pull": [(0, "")],
        })

        with self.merge_request_env():
            result = self.module._finish_merge_request(
                self.config, self.state, self.summary)

        self.assertTrue(result.ok)
        self.assertEqual(0, result.merge_rc)
        self.assertEqual("Merge ok", result.merge_output)
        self.assertEqual(1, self.state.verified_squash)
        self.assertEqual(1, self.ensure_calls)
        self.assertEqual(
            2, [_subcommand(argv) for argv in self.capture_calls].count(
                "github-merge"))
        subcommands = self.logged_subcommands()
        self.assertIn("github-push", subcommands)
        self.assertIn("github-pull", subcommands)
        self.assertIn("sessions-forget-worktree", subcommands)

    def test_auto_merge_still_unmergeable_falls_back_to_waiting(self):
        self.state.pr_url = "https://example.test/pr/1"
        self.ensure_result = self.module.RepairResult(ok=False)
        self.capture_sequence({"github-merge": [(2, "Merge-Konflikt")]})

        with self.merge_request_env():
            result = self.module._finish_merge_request(
                self.config, self.state, self.summary)

        reason = "Auto-Merge nicht möglich (Merge-Request steht offen)"
        self.assertTrue(result.waiting)
        self.assertEqual(reason, result.waiting_reason)
        self.assertEqual([reason], self.fallbacks)
        self.assertEqual(2, result.merge_rc)
        self.assertEqual(1, self.summary.stop)
        self.assertEqual(1, len(self.summary.waiting_merge))
        self.assertIn("F1", self.summary.waiting_merge[0])
        self.assertIn(
            "https://example.test/pr/1", self.summary.waiting_merge[0])
        self.assertNotIn("github-push", self.logged_subcommands())
        self.assertNotIn(
            "sessions-forget-worktree", self.logged_subcommands())

    def test_auto_merge_other_returncode_falls_back_to_waiting(self):
        self.state.pr_url = "https://example.test/pr/1"
        self.capture_sequence({"github-merge": [(1, "GitHub-Merge kaputt")]})

        with self.merge_request_env():
            result = self.module._finish_merge_request(
                self.config, self.state, self.summary)

        reason = "Auto-Merge nicht möglich (Merge-Request steht offen)"
        self.assertTrue(result.waiting)
        self.assertEqual(reason, result.waiting_reason)
        self.assertEqual(1, result.merge_rc)
        self.assertEqual("GitHub-Merge kaputt", result.merge_output)
        self.assertEqual([reason], self.fallbacks)
        self.assertNotIn("github-push", self.logged_subcommands())

    def test_without_auto_merge_the_open_request_waits(self):
        self.state.pr_url = "https://example.test/pr/1"
        self.patch_argv_helpers()

        with self.merge_request_env(""):
            result = self.module._finish_merge_request(
                self.config, self.state, self.summary)

        self.assertTrue(result.waiting)
        self.assertEqual("", result.waiting_reason)
        self.assertEqual([""], self.fallbacks)
        self.assertEqual(1, len(self.summary.waiting_merge))
        self.assertIn("F1", self.summary.waiting_merge[0])
        self.assertIn(
            "https://example.test/pr/1", self.summary.waiting_merge[0])
        self.assertEqual(1, self.summary.stop)
        self.assertEqual([], self.capture_calls)

    # -- _finish_direct_merge --------------------------------------------

    def test_direct_merge_closes_the_package(self):
        self.state.verified_squash = 1

        result = self.module._finish_direct_merge(
            self.config, self.state, self.summary)

        self.assertTrue(result.ok)
        self.assertEqual(["merge"], self.merge_calls)
        self.assertEqual(0, self.state.verified_squash)
        self.assertEqual(["closed"], self.finished)
        self.assertEqual(1, self.state.package_done)
        self.assertEqual(0, self.summary.stop)

    def test_direct_merge_failure_blocks(self):
        self.merge_result = False

        result = self.module._finish_direct_merge(
            self.config, self.state, self.summary)

        self.assertFalse(result.ok)
        self.assertEqual(1, self.summary.stop)
        self.assertEqual(
            "Merge für F1 fehlgeschlagen.", self.summary.block_reason)
        self.assertEqual(["F1"], self.blocked_ids())
        self.assertEqual([], self.finished)

    def test_direct_merge_close_failure_stops_without_second_block(self):
        self.finish_status = "blocked"
        self.finish_block_reason = (
            "Ticket-Nachweis für F1 konnte nicht in den Projektordner "
            "geschrieben werden.")

        result = self.module._finish_direct_merge(
            self.config, self.state, self.summary)

        self.assertFalse(result.ok)
        self.assertEqual(1, self.summary.stop)
        self.assertEqual(self.finish_block_reason, self.summary.block_reason)
        self.assertEqual(["F1"], self.blocked_ids())
        self.assertEqual(0, self.state.package_done)


class FinishEarlyReturnPathTest(FinishTestBase):
    """Tabellenzeilen: jeder frühe Abschluss der Finish-Phase bleibt erhalten."""

    def run_case(self, name):
        case = next(
            entry for entry in early_return_cases("finish")
            if entry["name"] == name)
        getattr(self, case["arrange"])()
        with mock.patch.dict(os.environ, case.get("env", {})):
            result = self.module._package_finish_phase(
                self.config, self.state, self.summary)
        _assert_status_case(self, case, result)

    def arrange_finish_integration_failure(self):
        self.state.repair_error = "Merge-Konflikt mit der Basis"
        self.ensure_result = self.module.RepairResult(ok=False)

    def arrange_finish_complete_local_failure(self):
        self.patch_argv_helpers(
            capture=lambda argv: (
                1, "Lokaler Git-Abschluss kaputt\nREMOTE: local"))

    def arrange_finish_complete_github_failure(self):
        self.patch_argv_helpers(
            capture=lambda argv: (1, "Push abgelehnt\nREMOTE: github"))

    def arrange_finish_local_ff_pull_failure(self):
        self.patch_argv_helpers(capture=lambda argv: (0, "REMOTE: local"))
        self.remote_pull_result = self.module.RemotePullResult(
            ok=False, output="FF-PULL kaputt")

    def arrange_finish_local_close_failure(self):
        self.patch_argv_helpers(capture=lambda argv: (0, "REMOTE: local"))
        self.finish_status = "blocked"
        self.finish_block_reason = (
            "Ticket-Nachweis für F1 konnte nicht in den Projektordner "
            "geschrieben werden.")

    def arrange_finish_auto_merge_close_failure(self):
        self.state.pr_url = "https://example.test/pr/1"
        self.patch_argv_helpers(capture=lambda argv: {
            "github-complete": (
                0, "REMOTE: github\nABGABE: Paket fertig, Merge-Request "
                "https://example.test/pr/1"),
            "github-merge": (0, "Merge ok"),
            "github-pull": (0, ""),
        }.get(_subcommand(argv), (0, "")))
        self.finish_status = "blocked"
        self.finish_block_reason = (
            "Kosten/Sessions für F1 konnten nicht abgeschlossen werden.")

    def arrange_finish_auto_merge_waiting(self):
        self.state.pr_url = "https://example.test/pr/1"
        self.ensure_results = [
            self.module.RepairResult(ok=True),
            self.module.RepairResult(ok=False),
        ]
        self.capture_sequence({
            "github-complete": [(
                0, "REMOTE: github\nABGABE: Paket fertig, Merge-Request "
                "https://example.test/pr/1")],
            "github-merge": [(2, "Merge-Konflikt")],
        })

    def arrange_finish_no_auto_merge_waiting(self):
        self.state.pr_url = "https://example.test/pr/1"
        self.patch_argv_helpers(capture=lambda argv: {
            "github-complete": (
                0, "REMOTE: github\nABGABE: Paket fertig, Merge-Request "
                "https://example.test/pr/1"),
        }.get(_subcommand(argv), (0, "")))

    def arrange_finish_direct_merge_failure(self):
        self.patch_argv_helpers(capture=lambda argv: (0, "REMOTE: github"))
        self.merge_result = False

    def arrange_finish_direct_close_failure(self):
        self.patch_argv_helpers(capture=lambda argv: (0, "REMOTE: github"))
        self.finish_status = "blocked"
        self.finish_block_reason = (
            "Ticket-Nachweis für F1 konnte nicht in den Projektordner "
            "geschrieben werden.")

    def test_finish_integration_failure(self):
        self.run_case("finish_integration_failure")

    def test_finish_complete_local_failure(self):
        self.run_case("finish_complete_local_failure")

    def test_finish_complete_github_failure(self):
        self.run_case("finish_complete_github_failure")

    def test_finish_local_ff_pull_failure(self):
        self.run_case("finish_local_ff_pull_failure")

    def test_finish_local_close_failure(self):
        self.run_case("finish_local_close_failure")

    def test_finish_auto_merge_close_failure(self):
        self.run_case("finish_auto_merge_close_failure")

    def test_finish_auto_merge_waiting(self):
        self.run_case("finish_auto_merge_waiting")

    def test_finish_no_auto_merge_waiting(self):
        self.run_case("finish_no_auto_merge_waiting")

    def test_finish_direct_merge_failure(self):
        self.run_case("finish_direct_merge_failure")

    def test_finish_direct_close_failure(self):
        self.run_case("finish_direct_close_failure")


# ===========================================================================
# Abschnittsreihenfolge der beiden Phasen-Orchestratoren
# ===========================================================================


class PreparePhaseOrchestrationTest(PackagePhaseTestCase):
    def setUp(self):
        super().setUp()
        self.calls = []

    def section(self, name, result):
        def fake(*args, **kwargs):
            self.calls.append(name)
            return result
        self.patch(self.module, name, fake)

    def test_sections_run_in_order_and_remote_fields_survive(self):
        self.section(
            "_prepare_remote",
            self.module.PrepareStepResult(
                ok=True, remote_mode="local", remote_rc=0,
                remote_output="REMOTE: local"))
        self.section("_prepare_worktree", self.module.PrepareStepResult(ok=True))
        self.section("_prepare_notes", self.module.PrepareStepResult(ok=True))
        self.section("_prepare_prompt", self.module.PrepareStepResult(ok=True))

        result = self.module._package_prepare_phase(
            self.config, self.state, self.summary)

        self.assertEqual(
            ["_prepare_remote", "_prepare_worktree", "_prepare_notes",
             "_prepare_prompt"],
            self.calls)
        self.assertEqual("proceed", result.action)
        self.assertEqual("local", result.remote_mode)
        self.assertEqual(0, result.remote_rc)
        self.assertEqual("REMOTE: local", result.remote_output)
        self.assertEqual(0, self.summary.stop)

    def test_a_failing_remote_section_stops_the_orchestrator(self):
        def remote_failure(config, state, summary):
            self.calls.append("_prepare_remote")
            summary.block_reason = "Git-Remote kaputt"
            summary.stop = 1
            return self.module.PrepareStepResult(
                ok=False, message="Git-Remote kaputt", remote_rc=1)

        self.patch(self.module, "_prepare_remote", remote_failure)
        self.section("_prepare_worktree", self.module.PrepareStepResult(ok=True))
        self.section("_prepare_notes", self.module.PrepareStepResult(ok=True))
        self.section("_prepare_prompt", self.module.PrepareStepResult(ok=True))

        result = self.module._package_prepare_phase(
            self.config, self.state, self.summary)

        self.assertEqual(["_prepare_remote"], self.calls)
        self.assertEqual("break", result.action)
        self.assertEqual(1, self.summary.stop)
        self.assertEqual("Git-Remote kaputt", self.summary.block_reason)

    def test_a_failing_worktree_section_stops_the_orchestrator(self):
        self.section("_prepare_remote", self.module.PrepareStepResult(ok=True))

        def worktree_failure(config, state, summary):
            self.calls.append("_prepare_worktree")
            summary.block_reason = "Arbeitskopie kaputt"
            summary.stop = 1
            return self.module.PrepareStepResult(
                ok=False, message="Arbeitskopie kaputt")

        self.patch(self.module, "_prepare_worktree", worktree_failure)
        self.section("_prepare_notes", self.module.PrepareStepResult(ok=True))
        self.section("_prepare_prompt", self.module.PrepareStepResult(ok=True))

        result = self.module._package_prepare_phase(
            self.config, self.state, self.summary)

        self.assertEqual(
            ["_prepare_remote", "_prepare_worktree"], self.calls)
        self.assertEqual("break", result.action)
        self.assertEqual(1, self.summary.stop)


class FinishPhaseOrchestrationTest(PackagePhaseTestCase):
    def setUp(self):
        super().setUp()
        self.calls = []

    def section(self, name, result):
        def fake(*args, **kwargs):
            self.calls.append(name)
            return result
        self.patch(self.module, name, fake)

    def prepare(self, delivery_result):
        self.section(
            "_finish_integration_state",
            self.module.FinishStepResult(ok=True))
        self.section("_finish_delivery", delivery_result)

    def test_local_path_closes_and_maps_the_result_fields(self):
        self.state.pr_url = ""
        self.state.verified_squash = 0
        self.prepare(self.module.FinishStepResult(
            ok=True, remote_out="local", complete_rc=0,
            complete_output="REMOTE: local", worktree_session="ses_1"))
        self.section("_finish_local_integration", self.module.FinishStepResult(
            ok=True, remote_pull_output="REMOTE: local"))

        result = self.module._package_finish_phase(
            self.config, self.state, self.summary)

        self.assertEqual(
            ["_finish_integration_state", "_finish_delivery",
             "_finish_local_integration"],
            self.calls)
        self.assertEqual("finished", result.status)
        self.assertEqual("local", result.remote_out)
        self.assertEqual(0, result.complete_rc)
        self.assertEqual("REMOTE: local", result.complete_output)
        self.assertEqual("ses_1", result.worktree_session)
        self.assertEqual("REMOTE: local", result.remote_pull_output)
        self.assertEqual(0, result.verified_squash)
        self.assertEqual("", result.pr_url)

    def test_pr_path_reports_waiting(self):
        url = "https://example.test/pr/7"
        self.state.pr_url = url
        self.prepare(self.module.FinishStepResult(
            ok=True, remote_out="github", complete_rc=0,
            complete_output="REMOTE: github"))
        self.section("_finish_merge_request", self.module.FinishStepResult(
            ok=True, waiting=True, merge_rc=2, merge_output="Merge-Konflikt",
            waiting_reason="Auto-Merge nicht möglich"))

        result = self.module._package_finish_phase(
            self.config, self.state, self.summary)

        self.assertEqual(
            ["_finish_integration_state", "_finish_delivery",
             "_finish_merge_request"],
            self.calls)
        self.assertEqual("waiting", result.status)
        self.assertEqual(url, result.pr_url)
        self.assertEqual(2, result.merge_rc)
        self.assertEqual("Merge-Konflikt", result.merge_output)
        self.assertEqual("Auto-Merge nicht möglich", result.waiting_reason)

    def test_direct_path_closes_without_a_merge_request(self):
        self.state.pr_url = ""
        self.state.verified_squash = 0
        self.prepare(self.module.FinishStepResult(
            ok=True, remote_out="github", complete_rc=0,
            complete_output="REMOTE: github"))
        self.section("_finish_direct_merge", self.module.FinishStepResult(
            ok=True))

        result = self.module._package_finish_phase(
            self.config, self.state, self.summary)

        self.assertEqual(
            ["_finish_integration_state", "_finish_delivery",
             "_finish_direct_merge"],
            self.calls)
        self.assertEqual("finished", result.status)
        self.assertEqual("", result.pr_url)

    def test_integration_failure_stops_before_delivery(self):
        def integration_failure(config, state, summary):
            self.calls.append("_finish_integration_state")
            summary.block_reason = "Merge-Konflikt"
            summary.stop = 1
            return self.module.FinishStepResult(
                ok=False, message="Merge-Konflikt")

        self.patch(self.module, "_finish_integration_state", integration_failure)
        self.section("_finish_delivery", self.module.FinishStepResult(ok=True))

        result = self.module._package_finish_phase(
            self.config, self.state, self.summary)

        self.assertEqual(["_finish_integration_state"], self.calls)
        self.assertEqual("blocked", result.status)
        self.assertEqual("Merge-Konflikt", result.block_reason)

    def test_delivery_failure_stops_before_the_completion_step(self):
        self.section(
            "_finish_integration_state",
            self.module.FinishStepResult(ok=True))

        def delivery_failure(config, state, summary):
            self.calls.append("_finish_delivery")
            summary.block_reason = "GitHub-Abschluss kaputt"
            summary.stop = 1
            return self.module.FinishStepResult(
                ok=False, message="GitHub-Abschluss kaputt",
                remote_out="github", complete_rc=1)

        self.patch(self.module, "_finish_delivery", delivery_failure)
        self.section("_finish_direct_merge", self.module.FinishStepResult(ok=True))

        result = self.module._package_finish_phase(
            self.config, self.state, self.summary)

        self.assertEqual(
            ["_finish_integration_state", "_finish_delivery"], self.calls)
        self.assertEqual("blocked", result.status)
        self.assertEqual("GitHub-Abschluss kaputt", result.block_reason)


# ===========================================================================
# Geschlossen-Marker bis zur erneuten Auswahl
# ===========================================================================


class ClosedPendingLifecycleTest(PackagePhaseTestCase):
    """``finish_closed_package`` schreibt, ``select_item`` entfernt die ID."""

    def setUp(self):
        super().setUp()
        self.project = self.root / "proj"
        (self.project / ".vibe" / "tmp").mkdir(parents=True)
        self.config = self.build_config(project=str(self.project))
        self.marker = self.project / ".vibe" / "tmp" / "closed-pending.json"
        self.patch(self.module.git, "short_head",
                   lambda *args, **kwargs: "abc123")

    def test_finish_closed_package_appends_closed_ids_to_the_marker(self):
        """Vor: kein Marker. Aktion: zwei Pakete abschließen.
        Erwartet: closed-pending.json enthält beide IDs in Reihenfolge."""
        first = self.module.PackageState(
            package_id="F1", branch="feature/test/f1")
        second = self.module.PackageState(
            package_id="F2", branch="feature/test/f2")

        result1 = self.module.finish_closed_package(
            self.config, first, self.summary)
        self.assertEqual("finished", result1.status)
        self.assertTrue(
            self.marker.is_file(),
            "finish_closed_package legt .vibe/tmp/closed-pending.json nicht an")
        self.assertEqual(
            ["F1"], json.loads(self.marker.read_text(encoding="utf-8")),
            "finish_closed_package schreibt die erste ID nicht in den Marker")

        result2 = self.module.finish_closed_package(
            self.config, second, self.summary)
        self.assertEqual("finished", result2.status)
        self.assertEqual(
            ["F1", "F2"], json.loads(self.marker.read_text(encoding="utf-8")),
            "finish_closed_package verliert die bereits geschlossene ID")

    def test_select_item_removes_reselected_package_from_closed_pending(self):
        """Vor: Marker [F1, F2]. Aktion: select_item wählt F1 erneut.
        Erwartet: F1 ist aus dem Marker entfernt, F2 bleibt."""
        self.marker.write_text(json.dumps(["F1", "F2"]) + "\n",
                               encoding="utf-8")
        next_path = self.project / ".vibe" / "tmp" / "next-package.json"

        def fake_run_logged(*args, **kwargs):
            next_path.write_text(
                json.dumps({"id": "F1", "title": "Titel", "type": "feature",
                            "description": "", "priority": "P1",
                            "ordered": True}),
                encoding="utf-8")
            return 0

        self.patch(self.module, "_run_logged", fake_run_logged)

        result = self.module.select_item(self.config, self.summary)

        self.assertEqual("proceed", result.action)
        self.assertEqual("F1", result.selection.package_id)
        self.assertEqual(
            ["F2"], json.loads(self.marker.read_text(encoding="utf-8")),
            "select_item entfernt die erneut gewählte ID nicht aus dem "
            "Geschlossen-Marker")


# ===========================================================================
# Fehlerklassifikation und Wiederholung
# ===========================================================================


class ClassifyRetryTest(PackagePhaseTestCase):
    def setUp(self):
        super().setUp()
        self.patch(self.module, "_write_raw", lambda *args, **kwargs: None)
        self.patch(self.module, "read_state_session", lambda *args, **kwargs: "")

    def classify_as(self, error_class):
        self.patch(
            self.module, "_capture_stdout",
            lambda *args, **kwargs: (0, error_class))

    def attempt(self, base_session=""):
        return self.module.AttemptResult(
            outcome="retry", agent_rc=7, attempts=self.state.attempt,
            base_session=base_session)

    def test_quota_stops_the_run_immediately(self):
        self.classify_as("quota")

        result = self.module._package_classify_retry(
            self.config, self.state, self.summary, self.attempt())

        self.assertEqual("break", result.action)
        self.assertEqual(1, self.summary.stop)
        self.assertIn("Quota", self.block_reason(result))
        self.assertIn("F1", self.blocked_ids())

    def test_auth_error_stops_the_run_immediately(self):
        self.classify_as("auth")

        result = self.module._package_classify_retry(
            self.config, self.state, self.summary, self.attempt())

        self.assertEqual("break", result.action)
        self.assertEqual(1, self.summary.stop)
        self.assertIn("Anmeldung", self.block_reason(result))

    def test_retry_limit_skips_the_package(self):
        self.state.attempt = self.config.tries_per_item
        self.classify_as("network")

        result = self.module._package_classify_retry(
            self.config, self.state, self.summary,
            self.attempt())

        self.assertEqual("break", result.action)
        self.assertIn("F1", self.summary.skip)
        self.assertIn("F1", self.blocked_ids())
        self.assertEqual(0, self.summary.stop)

    def test_retry_continues_the_new_attempt_session(self):
        self.state.attempt = 1
        self.patch(
            self.module, "read_state_session",
            lambda *args, **kwargs: "ses_2")
        self.classify_as("network")

        result = self.module._package_classify_retry(
            self.config, self.state, self.summary,
            self.attempt(base_session="ses_1"))

        self.assertEqual("retry", result.action)
        self.assertEqual("ses_2", result.attempt_session)
        self.assertEqual("ses_2", result.resume_session)

    def test_retry_without_a_new_session_keeps_the_current_one(self):
        self.state.attempt = 1
        self.patch(
            self.module, "read_state_session",
            lambda *args, **kwargs: "ses_1")
        self.classify_as("network")

        result = self.module._package_classify_retry(
            self.config, self.state, self.summary,
            self.attempt(base_session="ses_1"))

        self.assertEqual("retry", result.action)
        self.assertEqual("", result.resume_session)


# ===========================================================================
# Modell im Laufregister (register_start / set-model vor dem Agentenstart)
# ===========================================================================


class RegisterModelTest(PackagePhaseTestCase):
    """Der Läufer führt das wirksame Modell im Register mit."""

    def setUp(self):
        super().setUp()
        self.runs_py = self.root / "vibe_runs.py"
        self.runs_py.write_text("# Attrappe\n", encoding="utf-8")
        # patch_argv_helpers ersetzt _capture_stdout/_run_logged/_capture_both
        # und protokolliert die Kommandozeilen in capture_calls/logged_calls.
        self.patch_argv_helpers(capture=lambda argv: (0, "lauf-42"))
        # Die Modellwarnung der Einrichtungs-Schicht ist eine neutrale
        # Attrappe: run_agent darf weder die volle Zustandsmaschine noch
        # einen echten Anbieter-/Modellprozess auslösen. Die Naht liegt
        # bei vibe_setup_opencode.model_warning; eine allfällige direkt
        # gebundene Funktion im Läufermodul wird zusätzlich ersetzt.
        from vibe import vibe_setup_opencode

        self.model_warning_calls = []

        def fake_model_warning(*args, **kwargs):
            self.model_warning_calls.append((args, kwargs))
            return ""

        warning_patch = mock.patch.object(
            vibe_setup_opencode, "model_warning", fake_model_warning, create=True
        )
        warning_patch.start()
        self.addCleanup(warning_patch.stop)
        if hasattr(self.module, "model_warning"):
            self.patch(self.module, "model_warning", fake_model_warning)

    def config_with_model(self, model, run_id=""):
        return self.build_config(
            runs_py=str(self.runs_py), run_id=run_id,
            base_model=model,
            base_model_args=(["--model", model] if model else ()))

    def test_register_start_passes_the_base_model(self):
        """Vorbedingung: ``base_model`` gesetzt. Aktion: ``register_start``
        für neuen und für bekannten Lauf. Erwartung: Die Register-CLI
        erhält ``--model <base_model>``. Fehlerfall: Die Ausgabe kennt das
        Modell des Laufs nicht und zeigt „–“.
        """
        self.module.register_start(
            self.config_with_model("opencode/big-pickle"))
        argv_calls = self.capture_calls + self.logged_calls
        self.assertTrue(
            any("--model" in argv
                and argv[argv.index("--model") + 1] == "opencode/big-pickle"
                for argv in argv_calls),
            "register_start übergibt kein --model: %r" % argv_calls)

        self.capture_calls.clear()
        self.logged_calls.clear()
        self.module.register_start(
            self.config_with_model("opencode/big-pickle", run_id="lauf-42"))
        argv_calls = self.capture_calls + self.logged_calls
        self.assertTrue(
            any("--model" in argv
                and argv[argv.index("--model") + 1] == "opencode/big-pickle"
                for argv in argv_calls),
            "register_start (bekannter Lauf) übergibt kein --model: %r" % argv_calls)

    def test_register_start_omits_the_model_when_empty(self):
        """Vorbedingung: kein ``base_model``. Aktion: ``register_start``.
        Erwartung: kein ``--model``-Argument (kein leerer Wert).
        Fehlerfall: Ein leeres Modell wird als Argument übergeben und
        überschreibt oder verwirft die Anzeige.
        """
        self.module.register_start(self.config_with_model(""))
        argv_calls = self.capture_calls + self.logged_calls
        self.assertTrue(argv_calls, "register_start hat nichts aufgerufen")
        self.assertFalse(
            any("--model" in argv for argv in argv_calls), repr(argv_calls))

    def test_run_agent_sets_the_final_model_before_starting_the_agent(self):
        """Vorbedingung: ``_apply_package_team`` macht ``state.model`` final.
        Aktion: ``run_agent`` mit attrapiertem Agentenstart. Erwartung:
        Vor dem Agentenstart geht ``set-model`` mit dem finalen Modell an
        das Register. Fehlerfall: Ein Team-Modell taucht in der Ausgabe nie
        auf, weil nur das Basis-Modell registriert wurde.
        """
        config = self.config_with_model("base/modell", run_id="lauf-42")
        order = []

        def apply_team(cfg, state):
            state.model = "team/finales-modell"
            state.model_args = ["--model", state.model]
            order.append("apply")
            return 0

        def fake_agent_in(cfg, state, summary, *args, **kwargs):
            order.append("agent")
            return 7

        real_logged = self.module._run_logged

        def logged(cfg, argv, *args, **kwargs):
            if "set-model" in argv:
                order.append("set-model")
            return real_logged(cfg, argv, *args, **kwargs)

        self.patch(self.module, "_apply_package_team", apply_team)
        self.patch(self.module, "run_agent_in", fake_agent_in)
        self.patch(self.module, "_run_logged", logged)

        result = self.module.run_agent(config, self.state, self.summary)

        self.assertEqual(7, result)
        argv_calls = self.capture_calls + self.logged_calls
        set_model_calls = [argv for argv in argv_calls if "set-model" in argv]
        self.assertEqual(
            1, len(set_model_calls),
            "genau ein set-model-Aufruf erwartet: %r" % argv_calls)
        argv = set_model_calls[0]
        self.assertIn("--model", argv, argv)
        self.assertEqual(
            "team/finales-modell", argv[argv.index("--model") + 1], argv)
        self.assertLess(
            order.index("set-model"), order.index("agent"),
            "set-model muss vor dem Agentenstart laufen: %r" % order)

    def test_run_agent_starts_even_when_the_registry_write_fails(self):
        """Vorbedingung: Registerschreibzugriff schlägt fehl (Ausnahme).
        Aktion: ``run_agent``. Erwartung: Der Agent startet trotzdem
        (fail-open). Fehlerfall: Ein Registerfehler blockiert den Lauf.
        """
        config = self.config_with_model("base/modell", run_id="lauf-42")
        agent_calls = []

        def apply_team(cfg, state):
            state.model = "team/finales-modell"
            return 0

        def boom(*args, **kwargs):
            raise OSError("Register nicht erreichbar")

        self.patch(self.module, "_apply_package_team", apply_team)
        self.patch(
            self.module, "run_agent_in",
            lambda cfg, state, summary, *a, **kw: agent_calls.append(state.model) or 7)
        self.patch(self.module, "_run_logged", boom)
        self.patch(self.module, "_capture_stdout", boom)
        self.patch(self.module, "_capture_both", boom)

        result = self.module.run_agent(config, self.state, self.summary)

        self.assertEqual(7, result)
        self.assertEqual(["team/finales-modell"], agent_calls)

    def test_run_agent_logs_the_agent_and_final_model_before_starting(self):
        """Vorbedingung: ``_apply_package_team`` macht ``state.model`` final.

        Aktion: ``run_agent`` mit attrapiertem Agentenstart.
        Erwartung: Vor dem Start steht eine Protokollzeile mit Agent und
        finalem Modell im Laufprotokoll, damit ein still mit altem Modell
        gestarteter Lauf sichtbar ist. Fehlerfall: Weder Toast noch
        Protokoll nennen das wirksame Modell.
        """
        config = self.config_with_model("base/modell", run_id="lauf-42")
        messages = []
        order = []

        def apply_team(cfg, state):
            state.model = "team/finales-modell"
            state.model_args = ["--model", state.model]
            order.append("apply")
            return 0

        def fake_agent_in(cfg, state, summary, *args, **kwargs):
            order.append("agent")
            return 7

        def record(kind):
            def recorder(cfg, message, *extra):
                messages.append(str(message))
                order.append(kind)
            return recorder

        self.patch(self.module, "_apply_package_team", apply_team)
        self.patch(self.module, "run_agent_in", fake_agent_in)
        self.patch(self.module, "tee", record("tee"))
        self.patch(self.module, "log_only", record("log"))

        result = self.module.run_agent(config, self.state, self.summary)

        self.assertEqual(7, result)
        log_path = Path(config.log)
        if log_path.is_file():
            messages.extend(log_path.read_text(encoding="utf-8", errors="replace").splitlines())
        agent_line = [
            message for message in messages
            if config.agent in message and "team/finales-modell" in message
        ]
        self.assertTrue(
            agent_line,
            "Keine Protokollzeile mit Agent %r und finalem Modell: %r"
            % (config.agent, messages),
        )
        log_kinds = [kind for kind in ("tee", "log") if kind in order]
        if log_kinds:
            self.assertLess(
                min(order.index(kind) for kind in log_kinds),
                order.index("agent"),
                "Die Agent-/Modellzeile muss vor dem Agentenstart stehen: %r" % order,
            )

    def test_run_agent_with_empty_model_does_not_log_an_empty_model(self):
        """Vorbedingung: das Team macht ``state.model`` leer (kein Modell).

        Aktion: ``run_agent`` mit attrapiertem Agentenstart.
        Erwartung: Die Startzeile nennt den Agenten weiterhin, aber ohne
        Modellteil — kein ``Modell ''`` und kein leeres Modell-Paar.
        Fehlerfall: das Protokoll behauptet, der Agent laufe mit einem
        leeren Modell, und verdeckt, dass gar keins aufgelöst wurde.
        """
        config = self.config_with_model("", run_id="lauf-42")
        messages = []

        def apply_team(cfg, state):
            state.model = ""
            state.model_args = []
            return 0

        def fake_agent_in(cfg, state, summary, *args, **kwargs):
            return 7

        def record(kind):
            def recorder(cfg, message, *extra):
                messages.append(str(message))
            return recorder

        self.patch(self.module, "_apply_package_team", apply_team)
        self.patch(self.module, "run_agent_in", fake_agent_in)
        self.patch(self.module, "tee", record("tee"))
        self.patch(self.module, "log_only", record("log"))

        result = self.module.run_agent(config, self.state, self.summary)

        self.assertEqual(7, result)
        agent_lines = [message for message in messages if config.agent in message]
        self.assertTrue(
            agent_lines,
            "Ohne Modell muss die Startzeile den Agenten trotzdem nennen: "
            + repr(messages),
        )
        for message in messages:
            self.assertNotIn("Modell ''", message, message)
        for line in agent_lines:
            self.assertNotIn("mit Modell", line, line)
            self.assertNotIn("''", line, line)

    def test_run_agent_logs_the_model_warning_for_a_known_broken_model(self):
        """Vorbedingung: ``_apply_package_team`` macht ``state.model``
        zum finalen Modell; die leichte Warnprüfung meldet dieses
        Modell als bekannt nicht nutzbar.

        Aktion: ``run_agent`` mit attrapiertem Agentenstart.
        Erwartung: Die Warnung wird mit dem finalen Modell abgefragt
        und steht als eigene Protokollzeile vor dem Agentenstart,
        damit ein blockierender Lauf nicht unverdächtig startet.
        Fehlerfall: Die Warnung bleibt im Läufer ungenutzt und nur die
        CLI-Anzeige warnt — Läufe über den Läufer starten still mit
        dem defekten Modell.
        """
        from vibe import vibe_setup_opencode

        config = self.config_with_model("base/modell", run_id="lauf-42")
        warning = (
            "Warnung: Modell opencode/old-test ist nicht nutzbar "
            "(model_removed)."
        )
        messages = []
        events = []
        warning_calls = []

        def apply_team(cfg, state):
            state.model = "opencode/old-test"
            state.model_args = ["--model", state.model]
            return 0

        def fake_warning(*args, **kwargs):
            warning_calls.append((args, kwargs))
            return warning

        def fake_agent_in(cfg, state, summary, *args, **kwargs):
            events.append(("agent", ""))
            return 7

        def record(kind):
            def recorder(cfg, message, *extra):
                messages.append(str(message))
                events.append((kind, str(message)))
            return recorder

        self.patch(self.module, "_apply_package_team", apply_team)
        self.patch(self.module, "run_agent_in", fake_agent_in)
        self.patch(self.module, "tee", record("tee"))
        self.patch(self.module, "log_only", record("log"))

        with mock.patch.object(
            vibe_setup_opencode, "model_warning", fake_warning, create=True
        ):
            result = self.module.run_agent(config, self.state, self.summary)

        self.assertEqual(7, result)
        self.assertEqual(
            [(("opencode/old-test",), {})], warning_calls,
            "Die Warnung muss für das finale Modell abgefragt werden",
        )
        self.assertIn(warning, messages)
        self.assertTrue(
            any(
                config.agent in message and "opencode/old-test" in message
                for message in messages
            ),
            "Keine Protokollzeile mit Agent und Modell: %r" % messages,
        )
        warning_at = [
            index for index, (_kind, text) in enumerate(events)
            if text == warning
        ]
        agent_at = [
            index for index, (kind, _text) in enumerate(events)
            if kind == "agent"
        ]
        self.assertTrue(warning_at, "Warnzeile fehlt: %r" % events)
        self.assertTrue(agent_at, "Agentenstart fehlt: %r" % events)
        self.assertLess(
            warning_at[0], agent_at[0],
            "Die Warnzeile muss vor dem Agentenstart stehen: %r" % events,
        )

    def test_run_agent_without_setup_module_logs_the_model_without_a_warning_and_starts(self):
        """Vorbedingung: minimale Installation ohne ``vibe_setup_opencode``
        (der Import im Modellzweig schlägt fehl, simuliert über
        ``sys.modules`` und das Paketattribut, damit ``from vibe import``
        nicht den zwischengespeicherten Submodul-Eintrag erneut nutzt);
        ``_apply_package_team`` macht ``state.model`` zum finalen Modell.

        Aktion: ``run_agent`` mit attrapiertem Agentenstart.
        Erwartung: Der Agent startet trotzdem, die Startzeile nennt Agent
        und finales Modell vor dem Start, es erscheint keine Warnzeile
        und die Warnfunktion wird nicht aufgerufen. Fehlerfall: Ein
        unbedingter Top-Level-Import bricht minimale/ältere Installationen
        bereits beim Laden ab, oder die Startzeile entfällt mit der Warnung.
        """
        import vibe as vibe_pkg

        config = self.config_with_model("base/modell", run_id="lauf-42")
        messages = []
        events = []
        self.model_warning_calls.clear()

        def apply_team(cfg, state):
            state.model = "team/finales-modell"
            state.model_args = ["--model", state.model]
            return 0

        def fake_agent_in(cfg, state, summary, *args, **kwargs):
            events.append(("agent", state.model))
            return 7

        def record(cfg, message, *extra):
            messages.append(str(message))
            events.append(("tee", str(message)))

        self.patch(self.module, "_apply_package_team", apply_team)
        self.patch(self.module, "run_agent_in", fake_agent_in)
        self.patch(self.module, "tee", record)

        missing = object()
        saved_module = sys.modules.get("vibe.vibe_setup_opencode", missing)
        saved_attr = getattr(vibe_pkg, "vibe_setup_opencode", missing)
        try:
            if saved_attr is not missing:
                delattr(vibe_pkg, "vibe_setup_opencode")
            sys.modules["vibe.vibe_setup_opencode"] = None
            result = self.module.run_agent(config, self.state, self.summary)
        finally:
            if saved_module is missing:
                sys.modules.pop("vibe.vibe_setup_opencode", None)
            else:
                sys.modules["vibe.vibe_setup_opencode"] = saved_module
            if saved_attr is missing:
                if hasattr(vibe_pkg, "vibe_setup_opencode"):
                    delattr(vibe_pkg, "vibe_setup_opencode")
            else:
                setattr(vibe_pkg, "vibe_setup_opencode", saved_attr)

        self.assertEqual(7, result)
        self.assertEqual(
            [], self.model_warning_calls,
            "Ohne Setup-Modul darf keine Warnfunktion laufen")
        expected_line = "Agent '%s' läuft mit Modell '%s'." % (
            config.agent, "team/finales-modell")
        self.assertIn(
            expected_line, messages,
            "Die Startzeile mit Agent und Modell fehlt: %r" % messages)
        self.assertEqual(
            [], [message for message in messages
                 if message.startswith("Warnung:")],
            "Ohne Setup-Modul darf keine Warnzeile erscheinen: %r" % messages)
        line_at = [
            index for index, (_kind, text) in enumerate(events)
            if text == expected_line
        ]
        agent_at = [
            index for index, (kind, _text) in enumerate(events)
            if kind == "agent"
        ]
        self.assertTrue(agent_at, "Agentenstart fehlt: %r" % events)
        self.assertTrue(line_at, "Startzeile fehlt: %r" % events)
        self.assertLess(
            line_at[0], agent_at[0],
            "Die Startzeile muss vor dem Agentenstart stehen: %r" % events)


# ===========================================================================
# Architektur-Schranke und Phasenreihenfolge
# ===========================================================================


class RunnerArchitectureGuardTest(unittest.TestCase):
    """Der Laufzustand darf nicht über Modul-Globals fließen."""

    PHASES = (
        "_package_select_phase",
        "_package_prepare_phase",
        "_package_prepare_attempt_state",
        "_package_run_attempts",
        "_package_verify_phase",
        "_package_finish_phase",
    )
    # GH-237: Der Prozesszustand lebt in ``AgentProcess``; es bleibt keine
    # zulässige ``global``-Anweisung mehr im Läufermodul.
    GLOBALS = set()
    SECTION_FUNCTIONS = (
        "_prepare_remote",
        "_prepare_worktree",
        "_prepare_notes",
        "_prepare_prompt",
        "_finish_integration_state",
        "_finish_delivery",
        "_finish_local_integration",
        "_finish_merge_request",
        "_finish_direct_merge",
    )
    SECTION_PREFIXES = ("_package_", "_prepare_", "_finish_")
    MAX_PHASE_LINES = 100

    @classmethod
    def setUpClass(cls):
        cls.tree = ast.parse(RUNNER_SOURCE.read_text(encoding="utf-8"))
        cls.top_level = {
            node.name: node for node in cls.tree.body
            if isinstance(node, ast.FunctionDef)
        }

    def test_phase_functions_remain_top_level(self):
        for name in self.PHASES:
            self.assertIn(
                name, self.top_level,
                "%s ist nicht mehr eine Funktion auf Modulebene" % name)

    def test_phase_functions_have_config_and_state_without_global(self):
        for name in self.PHASES:
            node = self.top_level[name]
            with self.subTest(phase=name):
                self.assertFalse(
                    [inner for inner in ast.walk(node)
                     if isinstance(inner, ast.Global)],
                    "%s enthält eine globale Anweisung" % name)
                arguments = [argument.arg for argument in node.args.args]
                self.assertIn("config", arguments, name)
                self.assertIn("state", arguments, name)

    def test_classify_retry_has_no_global(self):
        node = self.top_level.get("_package_classify_retry")
        self.assertIsNotNone(node, "_package_classify_retry fehlt")
        self.assertFalse(
            [inner for inner in ast.walk(node)
             if isinstance(inner, ast.Global)],
            "_package_classify_retry enthält eine globale Anweisung")

    def test_package_phase_and_section_functions_stay_at_most_100_lines(self):
        oversized = []
        for name, node in self.top_level.items():
            if not name.startswith(self.SECTION_PREFIXES):
                continue
            length = node.end_lineno - node.lineno + 1
            if length > self.MAX_PHASE_LINES:
                oversized.append((name, length))
        self.assertEqual(
            [], oversized,
            "Paketphasenfunktionen über %s Zeilen: %s"
            % (self.MAX_PHASE_LINES, oversized))

    def test_named_section_functions_exist(self):
        for name in self.SECTION_FUNCTIONS:
            with self.subTest(section=name):
                self.assertIn(
                    name, self.top_level,
                    "%s fehlt als Funktion auf Modulebene" % name)
                node = self.top_level[name]
                arguments = [argument.arg for argument in node.args.args]
                self.assertIn("config", arguments, name)
                self.assertIn("state", arguments, name)

    def test_module_declares_no_global_statements(self):
        declared = set()
        for node in ast.walk(self.tree):
            if isinstance(node, ast.Global):
                declared.update(node.names)
        self.assertLessEqual(
            declared, self.GLOBALS,
            "Unzulässige Modul-Globals: %s" % sorted(declared - self.GLOBALS))


class PackageLoopOrderTest(PackagePhaseTestCase):
    def test_loop_calls_selection_preparation_and_attempts_once_per_package(self):
        calls = []

        def select(config, state, summary):
            calls.append("select")
            state.package_id = "F1"
            return self.module.SelectResult(
                action="proceed", selected=True,
                selection=self.module.PackageSelection(
                    package_id="F1", ticket_type="task", title="Titel",
                    description="", priority="", ordered=False))

        def prepare(config, state, summary):
            calls.append("prepare")
            return self.module.PrepareResult(action="proceed")

        def prepare_attempt(config, state, summary):
            calls.append("prepare_attempt")

        def run_attempts(config, state, summary):
            calls.append("run_attempts")
            summary.stop = 1
            return self.module.AttemptResult(outcome="finished")

        self.patch(self.module, "_package_select_phase", select)
        self.patch(self.module, "_package_prepare_phase", prepare)
        self.patch(
            self.module, "_package_prepare_attempt_state", prepare_attempt)
        self.patch(self.module, "_package_run_attempts", run_attempts)

        self.module._run_package_loop(
            self.config, self.state, self.summary)

        self.assertEqual(
            ["select", "prepare", "prepare_attempt", "run_attempts"], calls)
        self.assertEqual("F1", self.summary.last_id)


# ===========================================================================
# Android-Abnahme: Hashdatei der Installation und sichtbare Abbrüche
# ===========================================================================


class AndroidAcceptanceHashTest(PackagePhaseTestCase):
    """Die Prüfsumme liegt unter ``<install>/verify``, nicht im HOME.

    ``verify.sha256`` beschreibt ``verify-marker.txt`` in ``verify_dir``;
    der Läufer prüft sie mit ``cwd=config.verify_dir``. Ein Abbruch muss im
    Lauflog stehen und das Laufregister mit dem echten Exit-Code schließen.
    """

    ABORT = "ABBRUCH: Abnahme-Dateien fehlen oder wurden verändert."

    def setUp(self):
        super().setUp()
        self.install = self.root / "toolchain"
        self.verify_dir = self.install / "verify"
        self.verify_dir.mkdir(parents=True)
        self.marker = self.verify_dir / "verify-marker.txt"
        self.marker.write_text("ok\n", encoding="utf-8")
        self.hash_file = self.verify_dir / "verify.sha256"
        self.write_hash(self.hash_file)
        self.home = self.root / "home"
        self.home.mkdir()

    def write_hash(self, path):
        digest = hashlib.sha256(self.marker.read_bytes()).hexdigest()
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("%s  verify-marker.txt\n" % digest, encoding="utf-8")
        return path

    def acceptance_config(self, **overrides):
        values = {
            "install": str(self.install),
            "verify_dir": str(self.verify_dir),
            "hash_file": str(self.hash_file),
        }
        values.update(overrides)
        return self.build_config(**values)

    def android_environment(self, **extra):
        values = {"HOME": str(self.home), "TYPE": "android"}
        values.update(extra)
        patcher = mock.patch.dict(os.environ, values)
        patcher.start()
        self.addCleanup(patcher.stop)
        if "VERIFY_HASH_FILE" not in extra:
            os.environ.pop("VERIFY_HASH_FILE", None)
        return values

    def log_text(self, config=None):
        path = Path((config or self.config).log)
        return path.read_text(encoding="utf-8") if path.is_file() else ""

    def load_settings(self, **extra):
        packages_py = self.root / "bin" / "vibe_packages.py"
        packages_py.parent.mkdir(parents=True, exist_ok=True)
        packages_py.write_text("", encoding="utf-8")
        config = self.build_config(
            install=str(self.install),
            verify_dir=str(self.verify_dir),
            packages_py=str(packages_py),
            runs_py="",
        )
        values = {
            "HOME": str(self.home),
            "PATH": os.environ.get("PATH", ""),
            "TYPE": "android",
        }
        values.update(extra)
        with mock.patch.dict(os.environ, values, clear=True):
            return self.module._load_settings(
                [str(self.root / "proj"), "tester"], config)

    def test_non_android_project_needs_no_acceptance_artifacts(self):
        config = self.acceptance_config(
            verify_dir=str(self.root / "verify-fehlt"),
            hash_file=str(self.root / "verify-fehlt" / "verify.sha256"),
        )
        with mock.patch.dict(os.environ, {"TYPE": "generic"}):
            os.environ.pop("VERIFY_HASH_FILE", None)
            result = self.module.check_hash(config)

        self.assertIsNone(result)
        self.assertNotIn("ABBRUCH", self.log_text(config))

    def test_android_project_accepts_valid_hash_from_install_verify_dir(self):
        config = self.acceptance_config()
        self.android_environment()

        self.assertIsNone(self.module.check_hash(config))
        self.assertNotIn("ABBRUCH", self.log_text(config))

    def test_default_hash_file_is_in_install_verify_dir_without_home(self):
        loaded = self.load_settings()

        self.assertIsNotNone(loaded)
        self.assertEqual(str(self.hash_file), loaded.hash_file)
        self.assertNotIn(str(self.home), loaded.hash_file)
        self.android_environment()
        self.assertIsNone(self.module.check_hash(loaded))

    def test_verify_hash_file_override_is_used_for_android_check(self):
        custom = self.root / "custom" / "verify.sha256"
        self.write_hash(custom)
        self.hash_file.unlink()

        loaded = self.load_settings(VERIFY_HASH_FILE=str(custom))
        self.assertIsNotNone(loaded)
        self.android_environment(VERIFY_HASH_FILE=str(custom))
        self.assertIsNone(self.module.check_hash(loaded))

    def test_missing_hash_file_aborts_with_reason_in_run_log(self):
        config = self.acceptance_config(
            hash_file=str(self.verify_dir / "fehlt.sha256"))
        self.android_environment()

        with self.assertRaises(SystemExit) as caught:
            self.module.check_hash(config)

        self.assertEqual(3, caught.exception.code)
        self.assertIn(self.ABORT, self.log_text(config))

    def test_modified_artifact_aborts_with_reason_in_run_log(self):
        config = self.acceptance_config()
        self.marker.write_text("veraendert\n", encoding="utf-8")
        self.android_environment()

        with self.assertRaises(SystemExit) as caught:
            self.module.check_hash(config)

        self.assertEqual(3, caught.exception.code)
        self.assertIn(self.ABORT, self.log_text(config))

    def test_abort_before_package_work_finishes_register_with_real_exit_code(self):
        project = self.root / "proj"
        project.mkdir(parents=True, exist_ok=True)
        record = self.root / "runs-calls.jsonl"
        register_state = self.root / "runs.json"
        fake_runs = self.root / "fake" / "vibe_runs.py"
        fake_runs.parent.mkdir(parents=True, exist_ok=True)
        # Die Attrappe spiegelt den echten Registervertrag: eine unbekannte
        # --error-class wird wie ``clean_error_class`` in ``vibe_runs`` mit
        # Exit 2 abgelehnt, ohne den Eintrag zu schließen (der Eintrag bliebe
        # running/Exit None). Die erlaubten Klassen werden zur Laufzeit aus
        # dem echten ``ERROR_CLASSES`` des geladenen Moduls übernommen.
        allowed_classes = (
            "auth", "quota", "network", "other", "signal", "opencode_version")
        runs_module = getattr(self.module, "vibe_runs", None)
        if runs_module is not None and getattr(
                runs_module, "ERROR_CLASSES", None):
            allowed_classes = tuple(runs_module.ERROR_CLASSES)
        fake_lines = [
            "#!/usr/bin/env python3\n",
            "import json, os, sys\n",
            "ERROR_CLASSES = " + repr(allowed_classes) + "\n",
            "record = os.environ.get('FAKE_RUNS_RECORD')\n",
            "if record:\n",
            "    with open(record, 'a', encoding='utf-8') as handle:\n",
            "        handle.write(json.dumps(sys.argv[1:]) + '\\n')\n",
            "def _value(flag):\n",
            "    return sys.argv[sys.argv.index(flag) + 1] if flag in sys.argv else ''\n",
            "state_path = os.environ.get('FAKE_RUNS_STATE')\n",
            "if sys.argv[1:2] == ['start']:\n",
            "    print('lauf-355')\n",
            "    if state_path:\n",
            "        with open(state_path, 'w', encoding='utf-8') as handle:\n",
            "            json.dump({'id': 'lauf-355', 'state': 'running', 'exit_code': None, 'error_class': '', 'note': ''}, handle)\n",
            "elif sys.argv[1:2] == ['finish']:\n",
            "    error_class = _value('--error-class')\n",
            "    if error_class and error_class not in ERROR_CLASSES:\n",
            "        sys.stderr.write('Unbekannte Fehlerklasse: ' + repr(error_class) + '\\n')\n",
            "        sys.exit(2)\n",
            "    if state_path:\n",
            "        with open(state_path, 'w', encoding='utf-8') as handle:\n",
            "            json.dump({'id': _value('--id'), 'state': _value('--state'), 'exit_code': int(_value('--exit-code') or 0), 'error_class': error_class, 'note': _value('--note')}, handle)\n",
        ]
        fake_runs.write_text("".join(fake_lines), encoding="utf-8")
        self.hash_file.unlink()
        config = self.acceptance_config(
            project=str(project),
            runs_py=str(fake_runs),
            bin_dir=str(self.root / "bin"),
            hash_file=str(self.hash_file),
        )
        self.addCleanup(os.chdir, os.getcwd())
        self.patch(self.module, "_setup_paths", lambda argv: config)
        self.patch(self.module, "_load_settings", lambda argv, cfg: cfg)
        self.patch(
            self.module, "_setup_environment", lambda cfg, summary: cfg)
        self.patch(self.module, "_install_signal_handlers",
                   lambda *args, **kwargs: None)
        self.patch(self.module, "load_project_env",
                   lambda *args, **kwargs: None)
        self.patch(
            self.module, "preflight_with_assist",
            lambda *args, **kwargs: self.module.PreflightResult(returncode=0))
        self.patch(self.module, "_stop_agent_and_server",
                   lambda *args, **kwargs: None)
        self.patch(self.module.git, "symbolic_ref_short",
                   lambda *args, **kwargs: "main")
        self.patch(self.module.git, "worktree_prune",
                   lambda *args, **kwargs: None)

        raised = None
        result = None
        values = {
            "TYPE": "android",
            "HOME": str(self.home),
            "FAKE_RUNS_RECORD": str(record),
            "FAKE_RUNS_STATE": str(register_state),
        }
        with mock.patch.dict(os.environ, values):
            os.environ.pop("VERIFY_HASH_FILE", None)
            try:
                result = self.module._main([str(project)])
            except SystemExit as error:
                raised = error.code

        self.assertIsNone(
            raised,
            "_main propagiert SystemExit(%r) statt das Register zu schließen"
            % raised)
        self.assertEqual(3, result)
        self.assertIn(self.ABORT, self.log_text(config))

        calls = []
        if record.is_file():
            calls = [
                json.loads(line)
                for line in record.read_text(encoding="utf-8").splitlines()
                if line.strip()
            ]
        finishes = [call for call in calls if call[:1] == ["finish"]]
        self.assertEqual(1, len(finishes), calls)
        finish = finishes[0]
        self.assertEqual("lauf-355", finish[finish.index("--id") + 1])
        self.assertEqual("3", finish[finish.index("--exit-code") + 1])
        self.assertEqual("blocked", finish[finish.index("--state") + 1])
        # "other" ist die gueltige Klasse fuer Abbrueche ausserhalb der
        # Agentenklassifikation; "abort" wuerde das echte CLI ablehnen.
        self.assertEqual(
            "other", finish[finish.index("--error-class") + 1], finish)

        # Effektives Registerergebnis: Die Attrappe hat den Finish nur
        # angenommen, weil die Klasse gueltig war; der Eintrag traegt den
        # echten Exit-Code, den Zustand blocked und den Abbruchhinweis.
        # Bei einer ungueltigen Klasse bliebe er running/None stehen.
        register = json.loads(register_state.read_text(encoding="utf-8"))
        self.assertEqual(3, register["exit_code"], register)
        self.assertEqual("blocked", register["state"], register)
        self.assertEqual("other", register["error_class"], register)
        self.assertIn("ABBRUCH", register["note"], register)


if __name__ == "__main__":
    unittest.main()
