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
import importlib.machinery
import importlib.util
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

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
    ):
        if name in argv:
            return name
    return ""


class PackagePhaseTestCase(unittest.TestCase):
    """Gemeinsame, vollständig vorbelegte Laufobjekte und Attrappen."""

    def setUp(self):
        self.module = load_runner_module()
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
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
        self.assertEqual((), config.curl_auth)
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
    GLOBALS = {"AGENT_PID", "_AGENT_PROC", "EXTERN_ENDED"}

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

    def test_only_documented_process_handles_are_global(self):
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


if __name__ == "__main__":
    unittest.main()
