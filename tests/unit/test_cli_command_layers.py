"""CLI-Schichtung: Parser, Renderer und Handler der drei großen Befehle.

GH-184 teilt ``cmd_github``, ``cmd_run``/``cmd_run_cli`` und ``cmd_sessions``
in eigene Module auf. Diese Tests pinnen die vereinbarte Schnittstelle:

* ``bin/vibe_cli_github.py``, ``bin/vibe_cli_run.py`` und
  ``bin/vibe_cli_sessions.py`` existieren und importieren nicht ``vibe_cli``.
* Die Parser lesen gültige und ungültige Aufrufe mit den bisherigen
  Fehlermeldungen; die Renderer bilden die Ausgabe aus reinen Daten.
* ``bin/vibe_cli.py`` behält die Dispatch-Namen und leitet an die Parser
  weiter; ``runner_inner`` trägt die bisherigen Exporte.
* ``vibe_runs.migrate_project_sessions`` verschiebt die Migrationsschleife aus
  der CLI in den Service.

Die Testmethoden laden die neuen Module erst zur Laufzeit: Fehlen sie noch,
wird jeder Fall einzeln rot, statt die Sammlung zu verhindern. Es werden keine
echten Prozesse, Modelle oder Netze verwendet.

Aufruf: python3 -m unittest tests.unit.test_cli_command_layers -v
"""

import ast
import contextlib
import dataclasses
import importlib.machinery
import importlib.util
import inspect
import io
import os
import shlex
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from tests.unit import env_support
from tests.unit.fixture_support import cleanup_temporary

REPO = Path(__file__).resolve().parents[2]
BIN = REPO / "bin"
SRC = REPO / "src"
PKG = SRC / "vibe"

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(SRC))
import runner_support as support  # noqa: E402

GITHUB_MODULE = "vibe_cli_github.py"
RUN_MODULE = "vibe_cli_run.py"
SESSIONS_MODULE = "vibe_cli_sessions.py"
NEW_MODULES = (GITHUB_MODULE, RUN_MODULE, SESSIONS_MODULE)

# GH-235: Der Usage-Text lebt als Blattmodul unterhalb der CLI-Schicht.
# ``vibe_cli_github`` darf ihn lesen, ohne die Dispatch-Schicht ``vibe_cli``
# oder eine ihrer Geschwistermodule zu importieren.
SHARED_CLI_TEXT_MODULES = ("vibe_cli_usage", "vibe.vibe_cli_usage")


def imports_cli_layer(module_name):
    """True für ``vibe_cli`` und seine Geschwister, nicht für den Usage-Text."""
    if module_name in SHARED_CLI_TEXT_MODULES:
        return False
    return module_name in ("vibe_cli", "vibe.vibe_cli") or module_name.startswith(
        "vibe.vibe_cli"
    )

# Symbole, die das jeweilige Modul auf oberster Ebene bereitstellt.
MODULE_SYMBOLS = {
    GITHUB_MODULE: {
        "GithubCommand",
        "parse_github_cli",
        "render_github_status",
        "render_github_branches",
        "handle_github",
        "cmd_github",
        "github_cli",
    },
    RUN_MODULE: {
        "RunCommand",
        "parse_run_args",
        "validate_resume_ids",
        "runner_inner",
        "render_pending_changes",
        "render_pause_requested",
        "render_started",
        "render_watch",
    },
    SESSIONS_MODULE: {
        "SESSIONS_USAGE",
        "SessionsCommand",
        "parse_sessions_command",
        "parse_sessions_list",
        "render_session_rows",
        "render_limit",
        "render_migrated",
        "handle_sessions",
        "cmd_sessions",
    },
}

# Exakt der bisherige Usage-Text aus cmd_sessions.
OLD_SESSIONS_USAGE = (
    "vibe sessions [list] [--limit N] [--project NAME] [suchtext]\n"
    "       vibe sessions limit [N]\n"
    "       vibe sessions resume <projekt> (--session ID | --last | --aborted)\n"
    "       vibe sessions attach <projekt> <paket> <session>\n"
    "       vibe sessions for-package <projekt> <paket>\n"
    "       vibe sessions finish-package <projekt> <paket>\n"
    "       vibe sessions migrate <projekt>"
)

PROJECT_ENV = (
    "TYPE=generic\n"
    "AGENT=test-agent\n"
    "TESTER=test-agent\n"
    "REVIEWER=code-reviewer\n"
    'VERIFY_PACKAGE="true"\n'
    'VERIFY_FULL="true"\n'
    "MAX_RETRIES=1\n"
)

_CACHE = {}


def parse(path):
    return ast.parse(path.read_text(encoding="utf-8"), filename=str(path))


def top_level_names(tree):
    """Namen aller Funktionen, Klassen und Zuweisungen auf oberster Ebene."""
    names = set()
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            names.add(node.name)
        elif isinstance(node, ast.Assign):
            for target in node.targets:
                if isinstance(target, ast.Name):
                    names.add(target.id)
        elif isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
            names.add(node.target.id)
    return names


class LayerFixture(unittest.TestCase):
    """Temporäre Umgebung; lädt ``bin``-Module ohne Installation."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(cleanup_temporary, self.tmp)
        self.root = Path(self.tmp.name)
        self.home = self.root / "home"
        self.home.mkdir()
        self.workspace = self.root / "vibe"
        self.workspace.mkdir()
        self.runtime = self.root / "runtime"
        self.runtime.mkdir()
        self.state = self.root / "state"
        self.state.mkdir()
        self.tmpdir = self.root / "tmp"
        self.tmpdir.mkdir()

    @contextlib.contextmanager
    def isolated(self):
        with env_support.isolated_process_environment(
            VIBE=str(self.workspace),
            HOME=str(self.home),
            VIBE_RUNTIME=str(self.runtime),
            VIBE_STATE=str(self.state),
            VIBE_NO_CONTAINER="1",
            TMPDIR=str(self.tmpdir),
        ):
            yield

    def module_path(self, name):
        path = PKG / name
        self.assertTrue(path.is_file(), f"vibe/{name} fehlt")
        return path

    def load(self, name):
        """Lädt ein ``bin``-Modul; ein fehlendes Modul ist ein Testfehler."""
        if name in _CACHE:
            return _CACHE[name]
        path = self.module_path(name)
        if str(SRC) not in sys.path:
            sys.path.insert(0, str(SRC))
        module_name = "gh184_" + name.replace(".", "_").replace("-", "_")
        with self.isolated():
            loader = importlib.machinery.SourceFileLoader(module_name, str(path))
            spec = importlib.util.spec_from_loader(loader.name, loader)
            module = importlib.util.module_from_spec(spec)
            sys.modules[spec.name] = module
            loader.exec_module(module)
        _CACHE[name] = module
        return module

    def load_github(self):
        return self.load(GITHUB_MODULE)

    def load_run(self):
        return self.load(RUN_MODULE)

    def load_sessions(self):
        return self.load(SESSIONS_MODULE)


# ------------------------------------------------------------- Schichtgrenzen
class ModuleLayoutTest(LayerFixture):
    """Die drei neuen Module existieren, exportieren ihre Schicht und bleiben
    unterhalb von ``vibe_cli``."""

    def test_modules_exist_and_import_without_vibe_cli(self):
        for name in NEW_MODULES:
            with self.subTest(module=name):
                path = self.module_path(name)
                tree = parse(path)
                self.assertTrue(
                    MODULE_SYMBOLS[name] <= top_level_names(tree),
                    f"bin/{name} fehlt: "
                    + ", ".join(sorted(MODULE_SYMBOLS[name] - top_level_names(tree))),
                )
                offenders = []
                for node in ast.walk(tree):
                    if isinstance(node, ast.Import):
                        for alias in node.names:
                            if imports_cli_layer(alias.name):
                                offenders.append(alias.name)
                    elif isinstance(node, ast.ImportFrom):
                        module = node.module or ""
                        if imports_cli_layer(module):
                            offenders.append(module)
                self.assertEqual(
                    offenders,
                    [],
                    f"bin/{name} darf die CLI-Schicht nicht importieren: {offenders}",
                )
                self.load(name)  # importierbar ohne Installation

    def test_command_dataclasses_carry_the_agreed_fields(self):
        cases = (
            (GITHUB_MODULE, "GithubCommand", ("project", "action", "value", "state", "options")),
            (RUN_MODULE, "RunCommand", ("name", "agent", "keep_changes")),
            (SESSIONS_MODULE, "SessionsCommand", ("action", "rest")),
        )
        for module_name, class_name, expected in cases:
            with self.subTest(module=module_name, dataclass=class_name):
                module = self.load(module_name)
                cls = getattr(module, class_name, None)
                self.assertIsNotNone(cls, f"{class_name} fehlt in bin/{module_name}")
                self.assertTrue(dataclasses.is_dataclass(cls), f"{class_name} ist keine dataclass")
                self.assertEqual(tuple(f.name for f in dataclasses.fields(cls)), expected)


# ------------------------------------------------------------------ Parser
class GithubParserTest(LayerFixture):
    """``parse_github_cli`` liefert Projekt, Aktion, Werte und Optionen."""

    def test_command_defaults_to_status(self):
        module = self.load_github()
        command = module.parse_github_cli(["proj"])

        self.assertEqual(command.project, "proj")
        self.assertEqual(command.action, "status")
        self.assertIsNone(command.value)
        self.assertIsNone(command.state)
        self.assertIsInstance(command.options, dict)
        self.assertEqual(
            set(command.options), {"label", "title", "base", "branch", "confirm_on"}
        )
        self.assertIsNone(command.options["label"])
        self.assertIsNone(command.options["title"])
        self.assertIsNone(command.options["base"])
        self.assertIsNone(command.options["branch"])
        self.assertFalse(command.options["confirm_on"])

    def test_positional_action_value_and_state(self):
        module = self.load_github()

        branches = module.parse_github_cli(["proj", "branches"])
        self.assertEqual((branches.action, branches.value, branches.state),
                         ("branches", None, None))

        state = module.parse_github_cli(["proj", "issues-state", "7", "ready"])
        self.assertEqual((state.action, state.value, state.state),
                         ("issues-state", "7", "ready"))

    def test_options_are_read_before_and_after_positionals(self):
        module = self.load_github()
        command = module.parse_github_cli(
            [
                "--confirm",
                "proj",
                "pr",
                "--title",
                "Titel",
                "--base",
                "main",
                "--branch",
                "feature/x",
                "--label",
                "vibe",
            ]
        )

        self.assertEqual(command.project, "proj")
        self.assertEqual(command.action, "pr")
        self.assertTrue(command.options["confirm_on"])
        self.assertEqual(command.options["title"], "Titel")
        self.assertEqual(command.options["base"], "main")
        self.assertEqual(command.options["branch"], "feature/x")
        self.assertEqual(command.options["label"], "vibe")

    def test_missing_project_and_valueless_options_raise(self):
        module = self.load_github()
        for rest in ([], ["--confirm"]):
            with self.subTest(rest=rest):
                with self.assertRaises(ValueError) as caught:
                    module.parse_github_cli(rest)
                self.assertEqual(
                    str(caught.exception),
                    "Projekt fehlt: vibe github <projekt> [aktion]",
                )
        for option in ("--label", "--title", "--base", "--branch"):
            with self.subTest(option=option):
                with self.assertRaises(ValueError) as caught:
                    module.parse_github_cli(["proj", "pr", option])
                self.assertEqual(
                    str(caught.exception), f"Option {option} erwartet einen Wert"
                )


class RunParserTest(LayerFixture):
    """``parse_run_args`` akzeptiert die Option vor oder nach dem Agenten."""

    def test_project_and_agent_are_parsed(self):
        module = self.load_run()

        bare = module.parse_run_args(["proj"])
        self.assertEqual((bare.name, bare.agent, bare.keep_changes), ("proj", None, False))

        with_agent = module.parse_run_args(["proj", "test-agent"])
        self.assertEqual(
            (with_agent.name, with_agent.agent, with_agent.keep_changes),
            ("proj", "test-agent", False),
        )

    def test_keep_changes_is_accepted_before_and_after_the_agent(self):
        module = self.load_run()
        for args in (
            ["--keep-changes", "proj"],
            ["proj", "--keep-changes"],
            ["proj", "test-agent", "--keep-changes"],
            ["--keep-changes", "proj", "test-agent"],
        ):
            with self.subTest(args=args):
                command = module.parse_run_args(args)
                self.assertEqual(command.name, "proj")
                self.assertEqual(command.agent, "test-agent" if "test-agent" in args else None)
                self.assertTrue(command.keep_changes)

    def test_invalid_invocations_keep_their_messages(self):
        module = self.load_run()
        cases = (
            ([], "Projektname fehlt: vibe run <projekt> [agent] [--keep-changes]"),
            (["a", "b", "c"], "Aufruf: vibe run <projekt> [agent] [--keep-changes]"),
            (["proj", "-x"], "Unbekannte Option für vibe run: -x"),
            (
                ["--keep-changes", "--keep-changes", "proj"],
                "--keep-changes darf nur einmal angegeben werden.",
            ),
        )
        for args, message in cases:
            with self.subTest(args=args):
                with self.assertRaises(ValueError) as caught:
                    module.parse_run_args(args)
                self.assertEqual(str(caught.exception), message)

    def test_resume_ids_are_validated_with_the_previous_messages(self):
        module = self.load_run()

        module.validate_resume_ids(None, None)
        module.validate_resume_ids("ses_1", "AP-1")

        with self.assertRaises(ValueError) as caught:
            module.validate_resume_ids("ses 1", None)
        self.assertEqual(
            str(caught.exception), "Ungültige Session-Kennung für die Fortsetzung: ses 1"
        )
        with self.assertRaises(ValueError) as caught:
            module.validate_resume_ids(None, "AP 1")
        self.assertEqual(
            str(caught.exception), "Ungültige Paket-Kennung für die Fortsetzung: AP 1"
        )


class SessionsParserTest(LayerFixture):
    """``parse_sessions_command``/``parse_sessions_list`` validieren die CLI."""

    def test_usage_text_is_unchanged(self):
        module = self.load_sessions()
        self.assertEqual(module.SESSIONS_USAGE, OLD_SESSIONS_USAGE)

    def test_action_and_rest_are_split(self):
        module = self.load_sessions()
        cases = (
            ([], ("list", [])),
            (["list", "--limit", "2"], ("list", ["--limit", "2"])),
            (["--limit", "2"], ("list", ["--limit", "2"])),
            (["limit", "7"], ("limit", ["7"])),
            (["attach", "proj", "AP1", "ses_1"], ("attach", ["proj", "AP1", "ses_1"])),
            (["migrate", "proj"], ("migrate", ["proj"])),
        )
        for args, expected in cases:
            with self.subTest(args=args):
                command = module.parse_sessions_command(args)
                self.assertEqual((command.action, command.rest), expected)

    def test_unknown_action_raises_the_usage_text(self):
        module = self.load_sessions()
        with self.assertRaises(ValueError) as caught:
            module.parse_sessions_command(["gibtesnicht"])
        self.assertEqual(str(caught.exception), module.SESSIONS_USAGE)

    def test_list_options_and_search_are_parsed(self):
        module = self.load_sessions()

        self.assertEqual(module.parse_sessions_list([]), (None, None, []))
        self.assertEqual(
            module.parse_sessions_list(["--limit", "3", "alpha", "beta"]),
            (3, None, ["alpha", "beta"]),
        )

    def test_list_rejects_unknown_options_and_bad_values(self):
        module = self.load_sessions()
        cases = (
            (["--limit"], "--limit braucht einen Wert"),
            (["--unknown"], "Unbekannte Option für vibe sessions: --unknown"),
            (["--limit", "viele"], "Ungültiges Session-Limit: 'viele'"),
        )
        for rest, message in cases:
            with self.subTest(rest=rest):
                with self.assertRaises(ValueError) as caught:
                    module.parse_sessions_list(rest)
                self.assertEqual(str(caught.exception), message)


# ----------------------------------------------------------------- Renderer
def joined(lines):
    return "\n".join(lines)


class GithubRendererTest(LayerFixture):
    """Die GitHub-Renderer bilden Status und Branches aus reinen Daten."""

    def status(self, **overrides):
        base = {
            "repo": "owner/name",
            "enabled": True,
            "label": "vibe",
            "api": "https://api.github.com",
            "branch": "main",
            "ahead": 1,
            "behind": 2,
            "unpushed": True,
            "remotes": [{"name": "origin", "url": "file:///tmp/origin.git"}],
            "auth": {"source": "env", "set": True},
            "auto_merge": False,
            "issues_enabled": True,
            "issues_in_progress_label": "in-progress",
            "issues_ready_label": "ready",
        }
        base.update(overrides)
        return base

    def test_status_lines_show_the_essential_github_and_remote_facts(self):
        module = self.load_github()
        lines = module.render_github_status("proj", self.status())
        text = joined(lines)

        self.assertTrue(all(isinstance(line, str) for line in lines), lines)
        for fragment in (
            "GitHub für proj: ",
            "verknüpft mit owner/name",
            "Aktiv:",
            "ja",
            "Label: vibe",
            "API: https://api.github.com",
            "Branch: main",
            "Ahead/Behind: 1/2",
            "ungesendete Commits",
            "Remote origin: file:///tmp/origin.git",
            "Zugangstoken:",
            "hinterlegt",
            "Auto-Merge:",
            "nein",
            "Issues-Sync:",
            "in-progress",
            "ready",
            "Branchübersicht: vibe github proj branches",
        ):
            self.assertIn(fragment, text, fragment)

    def test_unlinked_and_disabled_status_is_reported_as_such(self):
        module = self.load_github()
        status = self.status(
            repo="",
            enabled=False,
            auth={"source": "", "set": False},
            auto_merge=False,
            issues_enabled=False,
            remotes=[],
            unpushed=False,
            ahead=0,
            behind=0,
        )
        text = joined(module.render_github_status("proj", status))

        self.assertIn("nicht verknüpft", text)
        self.assertIn("Aktiv:", text)
        self.assertIn("nein", text)
        self.assertIn("kein Token", text)
        self.assertIn("aus (GITHUB_ISSUES_ENABLED=1)", text)

    def test_branches_render_marker_ahead_behind_and_last_commit(self):
        module = self.load_github()
        rows = [
            {"current": True, "name": "main", "ahead": 0, "behind": 0, "last": "kurz"},
            {"current": False, "name": "feature/x", "ahead": 1, "behind": 2,
             "last": "x" * 90},
        ]
        lines = module.render_github_branches(rows)

        self.assertEqual(len(lines), 2, lines)
        self.assertTrue(lines[0].startswith("* main"), lines[0])
        self.assertIn("Ahead/Behind: 0/0", lines[0])
        self.assertIn("kurz", lines[0])
        self.assertTrue(lines[1].startswith("  feature/x"), lines[1])
        self.assertIn("Ahead/Behind: 1/2", lines[1])
        self.assertIn("x" * 60, lines[1])
        self.assertNotIn("x" * 61, lines[1])

    def test_no_branches_yields_the_known_message(self):
        module = self.load_github()
        self.assertEqual(
            module.render_github_branches([]), ["Keine lokalen Branches."]
        )


class SessionsRendererTest(LayerFixture):
    """Sitzungszeilen, Limit und Migrationsergebnis sind reine Ausgabe."""

    def test_session_rows_carry_identifier_label_agent_and_project(self):
        module = self.load_sessions()
        entries = [
            {"session": "ses_1", "state_label": "läuft", "agent": "vibe-agent",
             "name": "proj", "project": "/pfad/proj"},
            {"session": "ses_2", "state_label": "abgeschlossen",
             "agent": "code-reviewer", "project": "zwei"},
            {"session": "ses_3", "state_label": "abgebrochen", "agent": "",
             "name": "", "project": ""},
        ]
        lines = module.render_session_rows(entries)

        self.assertEqual(len(lines), 3, lines)
        self.assertIn("ses_1", lines[0])
        self.assertIn("läuft", lines[0])
        self.assertIn("vibe-agent", lines[0])
        self.assertIn("proj", lines[0])
        self.assertIn("ses_2", lines[1])
        self.assertIn("abgeschlossen", lines[1])
        self.assertIn("zwei", lines[1])
        # Fehlende Angaben werden als "?" gezeigt, nicht als "None".
        self.assertIn("ses_3", lines[2])
        self.assertIn("?", lines[2])
        self.assertNotIn("None", lines[2])

    def test_limit_and_migration_lines(self):
        module = self.load_sessions()
        self.assertEqual(module.render_limit(5), "Standardlimit für Sessions: 5")

        lines = module.render_migrated(["ses_neu"], ["ses_alt"])
        text = joined(lines)
        self.assertIn("Übernommen: ses_neu", text)
        self.assertIn("Nicht übernommen (mehrdeutig oder fremd): ses_alt", text)
        self.assertIn("Migration: 1 übernommen, 1 nicht übernommen.", text)


class RunRendererTest(LayerFixture):
    """``runner_inner`` und die Laufmeldungen sind reine Zeichenketten."""

    CHILD_MARKER = "export VIBE_TEST_CHILD=1;"
    TAIL = (
        ' export VIBE_PREFLIGHT_ASSIST=1 VIBE_LOGNAME="$1" VIBE_RUN_ID="$2" '
        'VIBE_SESSION="$3" VIBE_MODEL="$7"; bash "$4" "$5" "$6" "$7"'
    )

    def runner_inner(self, module, **kwargs):
        """Ruft ``runner_inner`` mit einer festen ``child_exports``-Attrappe."""
        patches = []
        if hasattr(module, "child_exports"):
            patches.append(mock.patch.object(
                module, "child_exports", lambda: self.CHILD_MARKER))
        tmux = sys.modules.get("vibe_tmux")
        if tmux is not None and hasattr(tmux, "child_exports"):
            patches.append(mock.patch.object(
                tmux, "child_exports", lambda: self.CHILD_MARKER))
        with contextlib.ExitStack() as stack:
            for patcher in patches:
                stack.enter_context(patcher)
            return module.runner_inner(**kwargs)

    def test_runner_inner_carries_child_exports_and_preflight_assist(self):
        module = self.load_run()
        inner = self.runner_inner(
            module,
            keep_changes=False,
            continue_session=None,
            resume_package=None,
            resume_worktree=None,
            resume_branch=None,
        )

        self.assertTrue(
            inner.startswith("if [ -f ~/.bashrc ]; then source ~/.bashrc; fi; "),
            inner)
        self.assertEqual(
            inner,
            "if [ -f ~/.bashrc ]; then source ~/.bashrc; fi; "
            + self.CHILD_MARKER + self.TAIL)

    def test_runner_inner_exports_keep_changes_and_continue_session(self):
        module = self.load_run()
        inner = self.runner_inner(
            module,
            keep_changes=True,
            continue_session="ses_1",
            resume_package=None,
            resume_worktree=None,
            resume_branch=None,
        )

        self.assertIn(" export VIBE_KEEP_CHANGES=1;", inner)
        self.assertIn(" export VIBE_CONTINUE_SESSION=ses_1;", inner)
        self.assertNotIn("VIBE_RESUME_", inner)

    def test_runner_inner_quotes_resume_worktree_and_branch(self):
        module = self.load_run()
        worktree = "/tmp/worktree mit leerzeichen"
        branch = "feature/it's here"
        inner = self.runner_inner(
            module,
            keep_changes=False,
            continue_session=None,
            resume_package="AP-1",
            resume_worktree=worktree,
            resume_branch=branch,
        )

        self.assertIn(
            " export VIBE_RESUME_WORKTREE=" + shlex.quote(worktree) + ";", inner
        )
        self.assertIn(" export VIBE_RESUME_PACKAGE=AP-1;", inner)
        self.assertIn(
            " export VIBE_RESUME_BRANCH=" + shlex.quote(branch) + ";", inner
        )

    def test_run_messages_are_rendered_from_values(self):
        module = self.load_run()

        self.assertIn("nicht committeter Änderungen", module.render_pending_changes("M a"))
        self.assertIn("M a", module.render_pending_changes("M a"))
        self.assertIn("Pause angefordert", module.render_pause_requested("proj"))
        self.assertIn("vibe pause proj off", module.render_pause_requested("proj"))
        started = module.render_started("lauf-1", "vibe-proj", "test-agent")
        self.assertIn("lauf-1", started)
        self.assertIn("vibe-proj", started)
        self.assertIn("test-agent", started)
        watch = module.render_watch("proj")
        self.assertIn("vibe attach proj", watch)
        self.assertIn("vibe logs proj", watch)

    def test_render_started_shows_the_model_without_a_warning_for_a_healthy_model(self):
        """Vorbedingung: Laufkennung, Sitzung, Agent und ein nutzbares Modell.

        Aktion: ``render_started`` mit dem Modell. Erwartung: Die Meldung
        nennt Agent und Modell und enthält keine Warnung. Fehlerfall:
        Der Agent startet mit einem für den Nutzer unsichtbaren Modell.
        """
        module = self.load_run()

        started = module.render_started(
            "lauf-1", "vibe-proj", "test-agent", "opencode/free-test"
        )

        self.assertIn("test-agent", started)
        self.assertIn("opencode/free-test", started)
        self.assertNotIn("Warnung", started)
        self.assertNotIn("model_removed", started)
        self.assertNotIn("provider_not_connected", started)

    def test_render_started_warns_when_the_resolved_model_is_known_broken(self):
        """Vorbedingung: das aufgelöste Modell ist als entfernt bzw.
        nicht nutzbar bekannt; die Aufbereitung liefert den Warnhinweis.

        Aktion: ``render_started`` mit Modell und Warnhinweis.
        Erwartung: Die Meldung nennt Agent, Modell und Warnung, damit
        ein blockierender Lauf nicht ohne Erklärung startet.
        Fehlerfall: Der Hinweis geht verloren und der Lauf wirkt
        unverdächtig gestartet.
        """
        module = self.load_run()
        warning = "Warnung: Modell opencode/old-test ist nicht nutzbar (model_removed)."

        started = module.render_started(
            "lauf-1", "vibe-proj", "test-agent", "opencode/old-test", warning
        )

        self.assertIn("test-agent", started)
        self.assertIn("opencode/old-test", started)
        self.assertIn("Warnung", started)
        self.assertIn("model_removed", started)

    def test_render_started_colors_success_green_and_warning_yellow(self):
        """Vorbedingung: Startmeldung mit Modell und Warnhinweis, die
        Farbfunktion ``col`` ist als Spion verdrahtet.

        Aktion: ``render_started`` mit Warnung und danach ohne.
        Erwartung: die Erfolgszeile wird eigenständig grün (``g``) ohne
        den Warnungstext und die Warnzeile eigenständig gelb (``y``);
        ohne Warnung gibt es keinen Gelb-Aufruf. Fehlerfall: Warnung
        und Erfolg teilen sich eine grüne Färbung, sodass ein
        blockierender Lauf wie ein gesunder startet.
        """
        module = self.load_run()
        warning = "Warnung: Modell opencode/old-test ist nicht nutzbar (model_removed)."
        calls = []

        def fake_col(color, text, *args, **kwargs):
            calls.append((color, str(text)))
            return str(text)

        with mock.patch.object(module, "col", fake_col):
            started = module.render_started(
                "lauf-1", "vibe-proj", "test-agent", "opencode/old-test", warning
            )
            self.assertIn("Gestartet:", started)
            self.assertIn(warning, started)
            green = [text for color, text in calls if color == "g"]
            yellow = [text for color, text in calls if color == "y"]
            self.assertTrue(
                any("Gestartet:" in text and warning not in text for text in green),
                "Die Erfolgszeile muss eigenständig grün sein: " + repr(calls),
            )
            self.assertIn(
                warning, yellow,
                "Die Warnzeile muss eigenständig gelb sein: " + repr(calls),
            )

            calls.clear()
            module.render_started(
                "lauf-1", "vibe-proj", "test-agent", "opencode/free-test"
            )
        self.assertEqual(
            [], [text for color, text in calls if color == "y"],
            "Ohne Warnung darf nichts gelb gefärbt werden: " + repr(calls),
        )


# ---------------------------------------------------------------- Delegation
class CliDelegationTest(LayerFixture):
    """``bin/vibe_cli.py`` behält die Dispatch-Namen und nutzt den Parser."""

    def load_cli(self):
        return self.load("vibe_cli.py")

    def test_dispatch_names_remain_callable(self):
        cli = self.load_cli()
        for name in ("cmd_github", "github_cli", "cmd_sessions", "cmd_run_cli", "cmd_run"):
            self.assertTrue(callable(getattr(cli, name, None)), name)

    def test_cmd_run_cli_passes_keep_changes_in_both_positions(self):
        cli = self.load_cli()
        calls = []

        def record_run(*args, **kwargs):
            calls.append((args, kwargs))

        with mock.patch.object(cli, "cmd_run", record_run):
            cli.cmd_run_cli(["proj", "test-agent", "--keep-changes"])
            cli.cmd_run_cli(["--keep-changes", "proj", "test-agent"])
            cli.cmd_run_cli(["proj"])

        self.assertEqual(len(calls), 3, calls)

        def agent_of(args, kwargs):
            return args[1] if len(args) > 1 else kwargs.get("agent")

        for args, kwargs in calls[:2]:
            self.assertEqual(args[0], "proj", args)
            self.assertEqual(agent_of(args, kwargs), "test-agent", args)
            self.assertTrue(kwargs.get("keep_changes"), kwargs)
        self.assertEqual(calls[2][0][0], "proj", calls[2])
        self.assertIsNone(agent_of(*calls[2]), calls[2])
        self.assertFalse(calls[2][1].get("keep_changes"), calls[2])

    def test_cmd_run_cli_rejects_invalid_invocations(self):
        cli = self.load_cli()
        calls = []

        with mock.patch.object(cli, "cmd_run", lambda *a, **k: calls.append(a)):
            for args, message in (
                ([], "Projektname fehlt: vibe run <projekt> [agent] [--keep-changes]"),
                (["a", "b", "c"], "Aufruf: vibe run <projekt> [agent] [--keep-changes]"),
                (["proj", "-x"], "Unbekannte Option für vibe run: -x"),
                (
                    ["--keep-changes", "--keep-changes", "proj"],
                    "--keep-changes darf nur einmal angegeben werden.",
                ),
            ):
                with self.subTest(args=args):
                    with self.assertRaises(SystemExit) as caught:
                        cli.cmd_run_cli(args)
                    self.assertEqual(str(caught.exception.code), message)

        self.assertEqual(calls, [], "Ungültige Aufrufe dürfen keinen Lauf starten")


class GithubHandlerTest(LayerFixture):
    """Unbekannte Aktionen sind ein Fehler: ``handle_github`` wirft, die CLI
    beendet sich mit der Meldung als Exit-Text."""

    def test_unknown_action_raises_the_message_and_cmd_github_exits_with_it(self):
        module = self.load_github()
        command = module.parse_github_cli(["proj", "gibtesnicht"])
        message = (
            'Aktion unbekannt: "gibtesnicht" (status|link|unlink|branches|'
            "fetch|pull|push|checkout|test|"
            "issues-sync|issues-state|token|pr)"
        )
        out = io.StringIO()

        with self.assertRaises(ValueError) as caught:
            module.handle_github(command, out)
        self.assertEqual(str(caught.exception), message)
        self.assertEqual(out.getvalue(), "")

        cli_out = io.StringIO()
        with self.assertRaises(SystemExit) as caught:
            module.cmd_github("proj", "gibtesnicht", out=cli_out)
        self.assertEqual(caught.exception.code, message)
        self.assertEqual(cli_out.getvalue(), "")


# ------------------------------------------------------- Migrationsservice
class CommitOutputTest(LayerFixture):
    """``vibe list`` and ``vibe status`` print the full formatted commit."""

    LONG_MESSAGE = (
        "Langer Commit-Betreff für die Projektübersicht mit Klammern (GH-461), "
        "der weder in der Liste noch im Status abgeschnitten werden darf"
    )
    COMMIT = {
        "hash": "abc1234",
        "message": LONG_MESSAGE,
        "relative": "11 minutes ago",
    }
    EXPECTED = "abc1234 " + LONG_MESSAGE + " (11 minutes ago)"

    def load_cli(self):
        return self.load("vibe_cli.py")

    def test_status_prints_commit_hash_message_and_relative_time_in_full(self):
        cli = self.load_cli()
        output = io.StringIO()
        with mock.patch.object(
                cli, "git_info", return_value=("main", 2, dict(self.COMMIT))), \
                mock.patch.object(cli, "ptype", return_value="generic"), \
                mock.patch.object(cli, "ppath", return_value="/tmp/proj"), \
                mock.patch.object(
                    cli, "run_state", return_value={"running": False, "run_id": None}), \
                mock.patch.object(cli, "sandbox_status", return_value={"enabled": False}), \
                mock.patch.object(cli, "pause_after_active", return_value=False), \
                mock.patch.object(cli, "is_init", return_value=True), \
                mock.patch.object(cli, "open_items", return_value=[]), \
                mock.patch.object(cli, "logpath", return_value="/tmp/fehlt.log"), \
                contextlib.redirect_stdout(output):
            cli.cmd_status("proj")

        text = output.getvalue()
        self.assertIn(self.EXPECTED, text)
        self.assertNotIn("…", text)

    def test_list_prints_commit_hash_message_and_relative_time_in_full(self):
        cli = self.load_cli()
        output = io.StringIO()
        with mock.patch.object(cli, "projects", return_value=["proj"]), \
                mock.patch.object(cli, "git_info", return_value=("main", 2, dict(self.COMMIT))), \
                mock.patch.object(cli, "tmux_has", return_value=False), \
                mock.patch.object(cli, "is_init", return_value=True), \
                mock.patch.object(cli, "ptype", return_value="generic"), \
                mock.patch.object(cli, "open_items", return_value=[]), \
                contextlib.redirect_stdout(output):
            cli.cmd_list()

        text = output.getvalue()
        self.assertIn(self.EXPECTED, text)
        self.assertNotIn("…", text)


class MigrationServiceTest(LayerFixture):
    """``vibe_runs.migrate_project_sessions`` übernimmt eindeutige Altdaten
    und lässt mehrdeutige/fremde Einträge liegen – ohne Prozesse."""

    def setUp(self):
        super().setUp()
        self.project = self.root / "proj"
        self.foreign = self.root / "fremd"
        support.write_project(
            self.project,
            PROJECT_ENV,
            tickets=[
                support.ticket_record("AP1", "Erster Auftrag", sessions=["ses_alt"]),
                support.ticket_record("AP2", "Zweiter Auftrag"),
            ],
        )
        support.write_project(
            self.foreign,
            PROJECT_ENV,
            tickets=[support.ticket_record("AP1", "Ausländisches Paket")],
        )
        self.runs = self.load_runs()
        registry = self.runs.SessionRegistry(str(self.runtime))
        real = str(self.project.resolve())
        foreign_real = str(self.foreign.resolve())
        registry.observe("ses_eindeutig", project=real, name="proj",
                         run_id="", agent="vibe-agent", harness="opencode",
                         now=100, package_id="AP1")
        registry.observe("ses_mehrdeutig", project=real, name="proj",
                         run_id="", agent="vibe-agent", harness="opencode",
                         now=200)
        registry.observe("ses_ausland", project=foreign_real, name="fremd",
                         run_id="", agent="vibe-agent", harness="opencode",
                         now=300, package_id="AP1")
        registry.observe("ses_fehlt", project=real, name="proj",
                         run_id="", agent="vibe-agent", harness="opencode",
                         now=400, package_id="AP9")

    def load_runs(self):
        if "vibe_runs.py" in _CACHE:
            return _CACHE["vibe_runs.py"]
        path = PKG / "vibe_runs.py"
        self.assertTrue(path.is_file(), "bin/vibe_runs.py fehlt")
        if str(SRC) not in sys.path:
            sys.path.insert(0, str(SRC))
        with self.isolated():
            loader = importlib.machinery.SourceFileLoader(
                "gh184_vibe_runs_service", str(path))
            spec = importlib.util.spec_from_loader(loader.name, loader)
            module = importlib.util.module_from_spec(spec)
            sys.modules[spec.name] = module
            loader.exec_module(module)
        _CACHE["vibe_runs.py"] = module
        return module

    def migrate(self):
        service = getattr(self.runs, "migrate_project_sessions", None)
        self.assertTrue(callable(service), "vibe_runs.migrate_project_sessions fehlt")
        parameters = list(inspect.signature(service).parameters.values())
        with contextlib.ExitStack() as stack:
            stack.enter_context(mock.patch.dict(
                os.environ,
                {
                    "VIBE": str(self.workspace),
                    "VIBE_RUNTIME": str(self.runtime),
                    "VIBE_STATE": str(self.state),
                    "VIBE_NO_CONTAINER": "1",
                },
            ))
            if len(parameters) >= 2 and parameters[1].name in (
                "runtime", "logs", "log_dir", "runtime_dir"
            ):
                return service(str(self.project), **{parameters[1].name: str(self.runtime)})
            return service(str(self.project))

    def sessions_of(self, tid):
        return support_tickets().sessions_of(
            support_tickets().find(support_tickets().load(self.project), tid))

    def test_service_exists_and_returns_adopted_and_skipped(self):
        result = self.migrate()

        self.assertIsInstance(result, tuple, result)
        self.assertEqual(len(result), 2, result)
        adopted, skipped = result
        self.assertIsInstance(adopted, (list, tuple))
        self.assertIsInstance(skipped, (list, tuple))
        self.assertEqual(list(adopted), ["ses_eindeutig"])
        self.assertEqual(set(skipped), {"ses_mehrdeutig", "ses_ausland", "ses_fehlt"})

    def test_adopted_session_is_persisted_on_the_package(self):
        self.migrate()

        self.assertIn("ses_eindeutig", self.sessions_of("AP1"))
        self.assertIn("ses_alt", self.sessions_of("AP1"))
        self.assertEqual([], self.sessions_of("AP2"))


def support_tickets():
    """Lädt ``vibe_tickets`` für die Speicherprüfung (kein Prozess)."""
    if "vibe_tickets.py" in _CACHE:
        return _CACHE["vibe_tickets.py"]
    path = PKG / "vibe_tickets.py"
    if str(SRC) not in sys.path:
        sys.path.insert(0, str(SRC))
    loader = importlib.machinery.SourceFileLoader(
        "gh184_vibe_tickets_support", str(path))
    spec = importlib.util.spec_from_loader(loader.name, loader)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    loader.exec_module(module)
    _CACHE["vibe_tickets.py"] = module
    return module


if __name__ == "__main__":
    unittest.main()
