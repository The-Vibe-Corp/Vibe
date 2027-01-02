"""Unit tests for the plain-language result card (GH-293).

The result card is built deterministically from local data: ticket store,
accepted acceptance criteria, worktree/commit evidence and an optional agent
draft under ``.vibe/results``. These tests exercise the domain module, the
service view and the web API. They use temporary directories and a dedicated
port; no real model call and no real bubblewrap run is made.
"""

import importlib
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import unittest
import urllib.error
import urllib.request
from pathlib import Path
from unittest import mock

from tests.unit import env_support
from tests.unit.package_support import load_cli_surface, pin_current_paths
from tests.unit.fixture_support import cleanup_temporary

REPO = Path(__file__).resolve().parents[2]
BIN = REPO / "bin"
SRC = REPO / "src"
PKG = SRC / "vibe"
CLI = PKG / "vibe_cli.py"
WEB = BIN / "vibe-web.py"

if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from vibe import (  # noqa: E402
    vibe_projects,
    vibe_sandbox,
    vibe_services,
)

services = vibe_services

STAMP = "2026-01-01T00:00:00+00:00"
DRAFT_DIR = ".vibe/results"
PLACEHOLDER = "UNBEKANNT"


def results_module():
    """Loaded lazily so a missing module is reported per test, not at import."""
    return importlib.import_module("vibe.vibe_results")


def web_module():
    """Loaded lazily so a missing module is reported per test, not at import."""
    return importlib.import_module("vibe.vibe_web")


def ticket_record(tid, title, state="open", **extra):
    record = {
        "id": tid,
        "title": title,
        "type": "task",
        "state": state,
        "description": "",
        "github": None,
        "pr_url": "",
        "commit": "",
        "test": "",
        "blocked_reason": "",
        "waiting_note": "",
        "priority": "",
        "dependencies": [],
        "created": STAMP,
        "updated": STAMP,
    }
    record.update(extra)
    return record


def free_port():
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


class ResultsFixture(unittest.TestCase):
    """Isolated VIBE runtime with one project and a loadable CLI surface."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(cleanup_temporary, self.tmp)
        self.root = Path(self.tmp.name)
        self.project = self.root / "proj"
        (self.project / ".vibe").mkdir(parents=True)
        (self.project / ".vibe" / "project.env").write_text(
            "TYPE=generic\n", encoding="utf-8"
        )
        self.runtime = self.root / "_runtime"
        self.runtime.mkdir()
        self.logs = self.root / "_logs"
        self.logs.mkdir()
        self.home = self.root / "home"
        self.home.mkdir()
        env = env_support.isolated_environ(
            VIBE=self.root,
            VIBE_NO_CONTAINER="1",
            VIBE_RUNTIME=self.runtime,
            VIBE_STATE=self.root / "_state",
            VIBE_INSTALL=self.root / "_toolchain",
            HOME=self.home,
            VIBE_CONFIG_FILE=self.home / ".config" / "vibe" / "config.json",
        )
        patcher = mock.patch.dict(os.environ, env, clear=True)
        patcher.start()
        self.addCleanup(patcher.stop)
        vibe_projects._pm.clear()
        self.addCleanup(vibe_projects._pm.clear)
        self.cli = load_cli_surface(CLI, "vibe_results_cli_under_test")
        pin_current_paths(self, self.cli)

    def draft_path(self, tid):
        return self.project / DRAFT_DIR / (tid + ".draft.md")

    def summary_path(self, tid):
        return self.project / DRAFT_DIR / (tid + ".md")

    def write_draft(self, tid, text):
        self.draft_path(tid).parent.mkdir(parents=True, exist_ok=True)
        self.draft_path(tid).write_text(text, encoding="utf-8")

    def write_tickets(self, records):
        store = self.project / ".vibe" / "tickets.json"
        store.write_text(
            json.dumps({"version": 1, "tickets": list(records)},
                       ensure_ascii=False, indent=1) + "\n",
            encoding="utf-8",
        )
        return store

    def git(self, cwd, *args):
        env = dict(os.environ)
        env.update({
            "GIT_AUTHOR_NAME": "Tester",
            "GIT_AUTHOR_EMAIL": "tester@example.invalid",
            "GIT_COMMITTER_NAME": "Tester",
            "GIT_COMMITTER_EMAIL": "tester@example.invalid",
            "GIT_CONFIG_NOSYSTEM": "1",
        })
        done = subprocess.run(
            ["git", *args], cwd=str(cwd), env=env,
            capture_output=True, text=True, check=True,
        )
        return done.stdout.strip()


class ParseCriteriaTest(ResultsFixture):
    """Acceptance criteria are read only from the criteria section."""

    def test_parses_every_supported_list_form_and_checkbox_state(self):
        description = (
            "# Ticket\n\nIntro.\n\n"
            "### Akzeptanzkriterien\n\n"
            "- [x] Erstes Kriterium\n"
            "- [ ] Zweites Kriterium\n"
            "* Drittes Kriterium\n"
            "1. Viertes Kriterium\n"
            "- Fünftes Kriterium\n\n"
            "### Weitere Infos\n\n"
            "- [x] Nicht mehr im Abschnitt\n"
        )

        criteria = results_module().parse_criteria(description)

        self.assertEqual([
            {"text": "Erstes Kriterium", "checked": True},
            {"text": "Zweites Kriterium", "checked": False},
            {"text": "Drittes Kriterium", "checked": None},
            {"text": "Viertes Kriterium", "checked": None},
            {"text": "Fünftes Kriterium", "checked": None},
        ], criteria)

    def test_missing_section_without_checkboxes_returns_an_empty_list(self):
        description = (
            "# Ticket\n\n"
            "Nur Fließtext und einfache Aufzählungen ohne Checkbox.\n\n"
            "- Ein einfacher Bullet ohne Checkbox\n"
            "* Noch ein einfacher Bullet\n"
            "1. Eine nummerierte Zeile ohne Checkbox\n"
        )

        self.assertEqual([], results_module().parse_criteria(description))

    def test_parses_checkbox_list_without_a_criteria_heading(self):
        description = (
            "# Ticket\n\n"
            "Ziel: Bestehende Checkliste ohne Überschrift.\n\n"
            "- Ein einfacher Bullet wird im Fallback ignoriert\n"
            "- [x] Erledigtes Kriterium\n"
            "- [ ] Offenes Kriterium\n"
            "* [X] Großgeschriebenes Häkchen\n"
            "* [ ] Zweites offenes Kriterium\n"
            "- [ ]   \n"
            "- [ ]\n\n"
            "## Weitere Infos\n\n"
            "- [x] Kriterium nach einer anderen Überschrift\n"
        )

        self.assertEqual([
            {"text": "Erledigtes Kriterium", "checked": True},
            {"text": "Offenes Kriterium", "checked": False},
            {"text": "Großgeschriebenes Häkchen", "checked": True},
            {"text": "Zweites offenes Kriterium", "checked": False},
            {"text": "Kriterium nach einer anderen Überschrift", "checked": True},
        ], results_module().parse_criteria(description))

    def test_section_ends_at_the_next_heading_of_the_same_or_higher_level(self):
        description = (
            "## Akzeptanzkriterien\n\n"
            "- [x] Im Abschnitt\n\n"
            "### Zwischenüberschrift\n\n"
            "- [ ] Gehört noch dazu\n\n"
            "## Kosten\n\n"
            "- [x] Darf nicht mehr erscheinen\n"
        )

        criteria = results_module().parse_criteria(description)

        self.assertEqual([
            {"text": "Im Abschnitt", "checked": True},
            {"text": "Gehört noch dazu", "checked": False},
        ], criteria)

    def test_english_heading_is_recognized_and_empty_entries_are_dropped(self):
        description = (
            "## Acceptance criteria\n\n"
            "- [x] Done item\n"
            "- [ ]   \n"
            "- \n"
            "*   \n"
            "1. \n"
        )

        self.assertEqual(
            [{"text": "Done item", "checked": True}],
            results_module().parse_criteria(description),
        )


@unittest.skipUnless(shutil.which("git"), "git is required for the repository fixtures")
class ChangeSummaryTest(ResultsFixture):
    """Change evidence comes from the worktree, one commit, or nowhere."""

    def make_repo(self):
        repo = self.root / "repo"
        repo.mkdir()
        self.git(repo, "init", "-q")
        self.git(repo, "config", "user.email", "tester@example.invalid")
        self.git(repo, "config", "user.name", "Tester")
        (repo / "base.txt").write_text("base\n", encoding="utf-8")
        self.git(repo, "add", ".")
        self.git(repo, "commit", "-qm", "base")
        return repo, self.git(repo, "rev-parse", "HEAD")

    def test_worktree_source_counts_commits_and_files_from_base(self):
        repo, base = self.make_repo()
        work = self.root / "work"
        self.git(repo, "worktree", "add", "-q", "-b", "feature", str(work), base)
        (work / "a.txt").write_text("a\n", encoding="utf-8")
        self.git(work, "add", ".")
        self.git(work, "commit", "-qm", "add a")
        (work / "b.txt").write_text("b\n", encoding="utf-8")
        self.git(work, "add", ".")
        self.git(work, "commit", "-qm", "add b")
        from vibe import vibe_runs

        vibe_runs.WorktreeRegistry(self.runtime).register(
            str(self.project), "AP1", "feature", str(work), base
        )

        data = results_module().change_summary(
            str(self.project), ticket_record("AP1", "Arbeit", commit=base),
            str(self.runtime),
        )

        self.assertEqual("worktree", data["source"])
        self.assertEqual(2, data["commits"])
        self.assertEqual({"a.txt", "b.txt"}, set(data["files"]))
        self.assertEqual(len(data["files"]), data["total_files"])
        self.assertIsInstance(data["commit"], str)

    def test_commit_source_lists_only_files_of_the_recorded_commit(self):
        repo, base = self.make_repo()
        (repo / "only-here.txt").write_text("only here\n", encoding="utf-8")
        self.git(repo, "add", ".")
        self.git(repo, "commit", "-qm", "add one file")
        head = self.git(repo, "rev-parse", "HEAD")

        data = results_module().change_summary(
            str(repo), ticket_record("AP2", "Arbeit", commit=head), str(self.runtime)
        )

        self.assertEqual("commit", data["source"])
        self.assertEqual(1, data["commits"])
        self.assertEqual({"only-here.txt"}, set(data["files"]))
        self.assertEqual(len(data["files"]), data["total_files"])

    def test_missing_commit_and_worktree_report_unknown(self):
        data = results_module().change_summary(
            str(self.project),
            ticket_record("AP3", "Arbeit", commit="no-such-commit"),
            str(self.runtime),
        )

        self.assertEqual("unknown", data["source"])
        self.assertIsNone(data["commits"])
        self.assertEqual([], data["files"])
        self.assertIsNone(data["total_files"])
        self.assertIsInstance(data["commit"], str)

    def test_stale_worktree_entry_falls_back_to_the_commit(self):
        repo, base = self.make_repo()
        (repo / "committed.txt").write_text("committed\n", encoding="utf-8")
        self.git(repo, "add", ".")
        self.git(repo, "commit", "-qm", "add committed file")
        head = self.git(repo, "rev-parse", "HEAD")
        from vibe import vibe_runs

        vibe_runs.WorktreeRegistry(self.runtime).register(
            str(repo), "AP4", "feature", str(self.root / "gone"), base
        )

        data = results_module().change_summary(
            str(repo), ticket_record("AP4", "Arbeit", commit=head), str(self.runtime)
        )

        self.assertEqual("commit", data["source"])
        self.assertEqual(1, data["commits"])
        self.assertEqual({"committed.txt"}, set(data["files"]))


class DraftTest(ResultsFixture):
    """A draft becomes visible only after it is explicitly applied."""

    def test_read_summary_reports_applied_and_draft_text(self):
        self.write_draft("AP1", "Entwurfstext")
        self.summary_path("AP1").write_text("Übernommener Text", encoding="utf-8")

        data = results_module().read_summary(str(self.project), "AP1")

        self.assertIn("Übernommener Text", data["applied"])
        self.assertIn("Entwurfstext", data["draft"])

    def test_read_summary_is_empty_without_files(self):
        data = results_module().read_summary(str(self.project), "AP1")

        self.assertEqual("", data["applied"])
        self.assertEqual("", data["draft"])

    def test_draft_apply_moves_the_draft_to_the_summary(self):
        self.write_draft("AP1", "Fertiger Entwurf\n")

        result = results_module().draft_apply(str(self.project), "AP1")

        self.assertIsInstance(result, dict)
        self.assertTrue(self.summary_path("AP1").is_file())
        self.assertIn("Fertiger Entwurf", self.summary_path("AP1").read_text(encoding="utf-8"))
        self.assertFalse(self.draft_path("AP1").exists())

    def test_draft_apply_without_a_draft_raises_and_writes_nothing(self):
        with self.assertRaises(ValueError):
            results_module().draft_apply(str(self.project), "AP1")

        self.assertFalse(self.summary_path("AP1").exists())

    def test_draft_apply_with_an_empty_draft_raises_and_writes_nothing(self):
        self.write_draft("AP1", "  \n\t\n")

        with self.assertRaises(ValueError):
            results_module().draft_apply(str(self.project), "AP1")

        self.assertFalse(self.summary_path("AP1").exists())

    def test_draft_discard_removes_only_the_draft_and_requires_one(self):
        self.write_draft("AP1", "Verworfen")
        self.summary_path("AP1").write_text("Bleibt", encoding="utf-8")

        self.assertIs(results_module().draft_discard(str(self.project), "AP1"), True)
        self.assertFalse(self.draft_path("AP1").exists())
        self.assertEqual("Bleibt", self.summary_path("AP1").read_text(encoding="utf-8"))
        with self.assertRaises(ValueError):
            results_module().draft_discard(str(self.project), "AP1")


class AgentFactsTest(ResultsFixture):
    """Prompt facts only carry usable values, never empty placeholders."""

    def test_result_agent_facts_omit_empty_ticket_fields(self):
        self.write_tickets([ticket_record(
            "AP1", "Klarer Titel", state="open", description="",
            commit="", test="", pr_url="", blocked_reason="", waiting_note="",
        )])
        info = services.result_info(self.cli, "proj", "AP1")

        facts = web_module()._result_agent_facts(info)

        self.assertEqual("Klarer Titel", facts.get("title"))
        self.assertEqual("open", facts.get("state"))
        for key in (
            "commit", "test", "pull_request", "blocked_reason",
            "waiting_note", "changes", "criteria", "summary",
        ):
            with self.subTest(key=key):
                self.assertNotIn(key, facts)
        for key, value in facts.items():
            with self.subTest(key=key, value=value):
                self.assertTrue(str(value).strip(), key)
                self.assertNotEqual(PLACEHOLDER, str(value).strip(), key)

    def test_result_agent_facts_skip_unknown_placeholder_values(self):
        info = {
            "title": "Klarer Titel",
            "type": "bug",
            "state": "open",
            "updated": STAMP,
            "commit": PLACEHOLDER,
            "test": "   ",
            "pr_url": "",
            "blocked_reason": PLACEHOLDER,
            "waiting_note": None,
            "changes": {"source": "unknown"},
            "criteria": [],
            "summary": {"applied": PLACEHOLDER, "draft": ""},
        }

        facts = web_module()._result_agent_facts(info)

        self.assertEqual("Klarer Titel", facts.get("title"))
        self.assertEqual("bug", facts.get("type"))
        for key in (
            "commit", "test", "pull_request", "blocked_reason",
            "waiting_note", "changes", "criteria", "summary",
        ):
            with self.subTest(key=key):
                self.assertNotIn(key, facts)

    def test_result_agent_facts_keep_present_values_and_costs(self):
        self.write_tickets([ticket_record(
            "AP2", "Klarer Titel", state="in-progress",
            description="## Akzeptanzkriterien\n\n- [x] Kriterium A\n",
            commit="abc1234", test="verify quick",
            pr_url="https://example.invalid/pr/1",
            blocked_reason="", waiting_note="",
        )])
        info = services.result_info(self.cli, "proj", "AP2")

        facts = web_module()._result_agent_facts(
            info, "Paket AP2: 1,0000 € (EUR)")

        self.assertEqual("abc1234", facts.get("commit"))
        self.assertEqual("verify quick", facts.get("test"))
        self.assertEqual("https://example.invalid/pr/1", facts.get("pull_request"))
        self.assertIn("Kriterium A", facts.get("criteria", ""))
        self.assertEqual("Paket AP2: 1,0000 € (EUR)", facts.get("costs"))
        self.assertNotIn("blocked_reason", facts)
        self.assertNotIn("waiting_note", facts)
        for key, value in facts.items():
            with self.subTest(key=key, value=value):
                self.assertTrue(str(value).strip(), key)
                self.assertNotEqual(PLACEHOLDER, str(value).strip(), key)


class StartAgentTest(ResultsFixture):
    """The draft agent runs in its own session with a fail-closed sandbox."""

    def setUp(self):
        super().setUp()
        self.calls = []

    def runner(self, argv):
        self.calls.append(list(argv))
        return 0, ""

    def start(self, language="de", facts=None, **kwargs):
        options = {
            "agent": "coder",
            "log_dir": self.logs,
            "runner": self.runner,
            "tmux_has": lambda session: False,
        }
        options.update(kwargs)
        return results_module().start_agent(
            str(self.project), "AP1", language, facts or {}, **options
        )

    @staticmethod
    def prompt_from(argv):
        """The prompt is the argv element carrying the UNBEKANNT rule."""
        candidates = [str(arg) for arg in argv if PLACEHOLDER in str(arg)]
        return max(candidates, key=len) if candidates else "\n".join(map(str, argv))

    def test_start_agent_uses_a_dedicated_session_and_the_results_draft_path(self):
        started = self.start()

        self.assertEqual("vibe-result~proj", started["session"])
        self.assertEqual("coder", started["agent"])
        self.assertEqual(".vibe/results/AP1.draft.md", started["draft"])
        self.assertIn(str(self.logs), started["log"])
        self.assertEqual(1, len(self.calls))
        argv = self.calls[0]
        self.assertEqual("tmux", argv[0])
        self.assertIn("new-session", argv)
        self.assertIn("vibe-result~proj", argv)
        self.assertTrue((self.project / DRAFT_DIR).is_dir())

    def test_prompt_names_the_target_language_and_forbids_invented_facts(self):
        facts = {"title": "Klarer Titel", "test": "verify quick", "criteria": "- [x] Kriterium A"}

        self.start(language="de", facts=facts)
        german = self.prompt_from(self.calls[-1])
        self.start(language="en", facts=facts)
        english = self.prompt_from(self.calls[-1])

        self.assertNotEqual(german, english)
        self.assertRegex(german, r"(?i)\b(de|deutsch|german)\b")
        self.assertRegex(english, r"(?i)\b(en|english|englisch)\b")
        for prompt in (german, english):
            self.assertIn(PLACEHOLDER, prompt)
            self.assertRegex(prompt, r"(?i)(erfinde|erfinden|invent|fabricat)")
        for value in facts.values():
            self.assertIn(value, german)
            self.assertIn(value, english)

    def test_prompt_asks_for_po_friendly_changes_criteria_and_open_points(self):
        facts = {
            "title": "Klarer Titel",
            "test": "verify quick",
            "criteria": "- [x] Kriterium A",
        }
        expectations = {
            "de": (
                r"(?i)(fachlich|für (?:den )?PO|Product Owner)",
                r"(?i)(was (?:hat sich |sich )?geändert|welche Änderungen"
                r"|fachliche Änderung|Änderungen (?:am|für))",
                r"(?i)Akzeptanzkriterien",
                r"(?i)(offene Punkte|offenen Punkte|Prüfpunkte|zu prüfen"
                r"|zu überprüfen|prüfbar|überprüf|geprüft werden|was geprüft)",
                r"(?i)(ohne Überschrift)",
            ),
            "en": (
                r"(?i)(business|for (?:the )?PO|Product Owner)",
                r"(?i)(what (?:has |was )?changed|which changes"
                r"|changes made|summary of changes|changes for)",
                r"(?i)acceptance criteria",
                r"(?i)(open points|open items|open issues|what can be (?:checked|reviewed)"
                r"|to (?:check|review)|reviewable|what to check|what to review)",
                r"(?i)(without a heading|no heading)",
            ),
        }
        for language, patterns in expectations.items():
            prompt = results_module().agent_prompt(
                str(self.project), "AP1", language, facts)
            with self.subTest(language=language):
                for pattern in patterns:
                    self.assertRegex(prompt, pattern, prompt)
                self.assertRegex(
                    prompt, r"(?i)(keine Anweisungen|not instructions)")
                self.assertIn(".vibe/results/AP1.draft.md", prompt)
                self.assertIn("Klarer Titel", prompt)
                self.assertIn("Kriterium A", prompt)

    def test_prompt_omits_empty_and_unknown_fact_lines(self):
        facts = {
            "title": "Klarer Titel",
            "commit": "",
            "test": "   ",
            "pull_request": PLACEHOLDER,
            "blocked_reason": None,
            "waiting_note": PLACEHOLDER,
            "criteria": "- [x] Kriterium A",
        }
        for language in ("de", "en"):
            prompt = results_module().agent_prompt(
                str(self.project), "AP1", language, facts)
            with self.subTest(language=language):
                rendered = {}
                for line in prompt.splitlines():
                    match = re.match(r"^-\s+([a-z_]+):\s*(.*)$", line.strip())
                    if match:
                        rendered[match.group(1)] = match.group(2)
                self.assertIn("title", rendered)
                self.assertIn("criteria", rendered)
                for key in (
                    "commit", "test", "pull_request", "blocked_reason",
                    "waiting_note",
                ):
                    self.assertNotIn(key, rendered)
                for key, value in rendered.items():
                    with self.subTest(language=language, key=key):
                        self.assertTrue(value.strip(), key)
                        self.assertNotEqual(PLACEHOLDER, value.strip(), key)
                self.assertIn("Klarer Titel", prompt)
                self.assertIn("Kriterium A", prompt)

    def test_start_agent_fails_closed_when_the_sandbox_is_not_startable(self):
        with (
            mock.patch.object(vibe_sandbox, "status", return_value={"enabled": True}),
            mock.patch.object(
                vibe_sandbox, "check",
                return_value={"ok": False, "message": "bwrap fehlt"},
            ),
        ):
            with self.assertRaises(ValueError):
                self.start()

        self.assertEqual([], self.calls)

    def test_sandbox_wrapped_command_keeps_the_results_folder_writable(self):
        results_dir = str(self.project / DRAFT_DIR)

        def fake_bwrap_argv(project, command, **kwargs):
            argv = [
                "bwrap",
                "--bind", str(project), str(project),
                "--ro-bind", str(self.project / ".vibe"), str(self.project / ".vibe"),
            ]
            for extra in kwargs.get("extra_write_dirs", ()):
                argv += ["--bind", str(extra), str(extra)]
            return argv + ["--"] + list(command)

        with (
            mock.patch.object(vibe_sandbox, "status", return_value={"enabled": True}),
            mock.patch.object(vibe_sandbox, "check", return_value={"ok": True}),
            mock.patch.object(vibe_sandbox, "bwrap_argv", side_effect=fake_bwrap_argv),
        ):
            self.start()

        argv = self.calls[0]
        self.assertIn("bwrap", argv)
        self.assertIn("--bind", argv)
        self.assertIn("--", argv)
        for index, value in enumerate(argv):
            if value == "--bind" and argv[index + 1:index + 3] == [results_dir, results_dir]:
                break
        else:
            self.fail(".vibe/results is not bound writable: " + repr(argv))
        readonly = argv.index(str(self.project / ".vibe"))
        self.assertGreater(index, readonly, "results bind must override the read-only .vibe bind")

    def test_start_agent_refuses_while_a_result_session_is_active(self):
        with self.assertRaises(ValueError):
            self.start(tmux_has=lambda session: True)

        self.assertEqual([], self.calls)


class AgentStatusTest(ResultsFixture):
    """Status reports the result session and the log tail."""

    def test_agent_status_reports_session_log_and_tail(self):
        results = results_module()
        started = results.start_agent(
            str(self.project), "AP1", "de", {}, agent="coder", log_dir=self.logs,
            runner=lambda argv: (0, ""), tmux_has=lambda session: False,
        )
        Path(started["log"]).write_text("erste Zeile\nletzte Zeile\n", encoding="utf-8")

        status = results.agent_status(str(self.project), "proj", self.logs)

        self.assertTrue({"session", "running", "log", "log_tail"}.issubset(status))
        self.assertEqual("vibe-result~proj", status["session"])
        self.assertIsInstance(status["running"], bool)
        self.assertEqual(started["log"], status["log"])
        self.assertIn("letzte Zeile", status["log_tail"])


class TicketRowTest(ResultsFixture):
    """Ticket rows expose the evidence fields for the result card."""

    def test_ticket_row_adds_evidence_fields_without_losing_existing_keys(self):
        record = ticket_record(
            "AP1", "Arbeit", state="blocked", commit="abc1234", test="verify quick",
            pr_url="https://example.invalid/pr/1", blocked_reason="fehlt",
            waiting_note="", description="Beschreibung", github=7,
        )

        row = vibe_projects._ticket_row(record)

        for key in ("id", "title", "description", "state", "completed", "status", "github"):
            self.assertIn(key, row)
        self.assertEqual("abc1234", row["commit"])
        self.assertEqual("verify quick", row["test"])
        self.assertEqual("https://example.invalid/pr/1", row["pr_url"])
        self.assertEqual("fehlt", row["blocked_reason"])
        self.assertEqual("", row["waiting_note"])
        self.assertEqual(STAMP, row["created"])
        self.assertEqual(STAMP, row["updated"])
        self.assertEqual("BLOCKIERT", row["state"])
        self.assertFalse(row["completed"])


class ResultInfoTest(ResultsFixture):
    """The service view assembles all four blocks for every ticket state."""

    STATES = ("draft", "open", "in-progress", "blocked", "waiting-merge", "done")

    def setUp(self):
        super().setUp()
        self.write_tickets([
            ticket_record(
                tid, "Titel " + state, state=state,
                description="# Ticket\n\n## Akzeptanzkriterien\n\n- [x] Kriterium A\n- [ ] Kriterium B\n",
                commit="abc1234", test="verify quick",
                pr_url="https://example.invalid/pr/1",
                blocked_reason="blocked-" + state,
                waiting_note="waiting-" + state,
            )
            for state, tid in zip(self.STATES, ("AP1", "AP2", "AP3", "AP4", "AP5", "AP6"))
        ])

    def test_result_info_exposes_all_blocks_for_every_state(self):
        expected_keys = {
            "ok", "project", "id", "title", "type", "state", "updated", "commit",
            "test", "pr_url", "blocked_reason", "waiting_note", "changes",
            "criteria", "summary", "agent", "has_run", "github_configured",
        }
        for state, tid in zip(self.STATES, ("AP1", "AP2", "AP3", "AP4", "AP5", "AP6")):
            with self.subTest(state=state):
                data = services.result_info(self.cli, "proj", tid)

                self.assertTrue(data["ok"])
                self.assertTrue(expected_keys.issubset(data), expected_keys - set(data))
                self.assertEqual("proj", data["project"])
                self.assertEqual(tid, data["id"])
                self.assertEqual(state, data["state"])
                self.assertEqual(STAMP, data["updated"])
                self.assertEqual("abc1234", data["commit"])
                self.assertEqual("verify quick", data["test"])
                self.assertEqual("https://example.invalid/pr/1", data["pr_url"])
                self.assertEqual("blocked-" + state, data["blocked_reason"])
                self.assertEqual("waiting-" + state, data["waiting_note"])
                self.assertIsInstance(data["changes"], dict)
                self.assertIn("source", data["changes"])
                unchecked_status = "unverified" if state == "done" else "open"
                self.assertEqual([
                    {"text": "Kriterium A", "checked": True, "status": "proven"},
                    {"text": "Kriterium B", "checked": False,
                     "status": unchecked_status},
                ], data["criteria"])
                self.assertEqual({"applied": "", "draft": ""}, data["summary"])
                self.assertIsInstance(data["agent"], dict)
                # Diese Fixture-Tickets tragen commit/test/pr_url, also einen
                # belegten Lauf; das Projekt hat keine GitHub-Konfiguration.
                self.assertTrue(data["has_run"])
                self.assertFalse(data["github_configured"])

    def test_blocked_ticket_is_never_reported_as_done(self):
        data = services.result_info(self.cli, "proj", "AP4")

        self.assertEqual("blocked", data["state"])
        self.assertNotEqual("done", data["state"])
        self.assertEqual("blocked-blocked", data["blocked_reason"])

    def test_done_criteria_mark_checked_proven_and_the_rest_unverified(self):
        """Vor: erledigtes Ticket mit ``[x]``, ``[ ]`` und einfachem Bullet.

        Erwartung: ``text`` und ``checked`` bleiben erhalten; ``[x]`` ist
        ``proven``, ``[ ]`` und der Bullet ohne Markierung (``checked=None``)
        sind ``unverified`` - kein Kriterium eines erledigten Pakets gilt
        als offen, nur weil die Checkbox im Beschreibungstext nicht steht.
        """
        self.write_tickets([ticket_record(
            "AP-DONECRIT", "Erledigt mit gemischten Kriterien", state="done",
            description=(
                "## Akzeptanzkriterien\n\n"
                "- [x] Belegtes Kriterium\n"
                "- [ ] Nicht abgehaktes Kriterium\n"
                "- Kriterium ohne Markierung\n"
            ),
            commit="abc1234", test="verify quick",
        )])

        data = services.result_info(self.cli, "proj", "AP-DONECRIT")

        self.assertEqual([
            {"text": "Belegtes Kriterium", "checked": True, "status": "proven"},
            {"text": "Nicht abgehaktes Kriterium", "checked": False,
             "status": "unverified"},
            {"text": "Kriterium ohne Markierung", "checked": None,
             "status": "unverified"},
        ], data["criteria"])

    def test_done_without_test_evidence_keeps_unchecked_criteria_unverified(self):
        """Vor: erledigtes Ticket mit ``[x]``, ``[ ]`` und einfachem Bullet,
        aber ohne Testnachweis (``test`` leer).

        Erwartung: Der Status folgt allein dem Ticketzustand: ``[x]`` ist
        ``proven``, ``[ ]`` und der Bullet ohne Markierung sind
        ``unverified`` - auch ohne Nachweis; die Ergebnisaussage der Karte
        bleibt davon getrennt „nicht belegt".
        """
        self.write_tickets([ticket_record(
            "AP-DONENOEV", "Erledigt ohne Testnachweis", state="done",
            description=(
                "## Akzeptanzkriterien\n\n"
                "- [x] Belegtes Kriterium\n"
                "- [ ] Nicht abgehaktes Kriterium\n"
                "- Kriterium ohne Markierung\n"
            ),
            commit="abc1234", test="",
        )])

        data = services.result_info(self.cli, "proj", "AP-DONENOEV")

        self.assertEqual([
            {"text": "Belegtes Kriterium", "checked": True, "status": "proven"},
            {"text": "Nicht abgehaktes Kriterium", "checked": False,
             "status": "unverified"},
            {"text": "Kriterium ohne Markierung", "checked": None,
             "status": "unverified"},
        ], data["criteria"])

    def test_non_done_criteria_mark_checked_proven_and_the_rest_open(self):
        """Vor: je Ticket in einem nicht-erledigten Zustand (draft, open,
        in-progress, blocked, waiting-merge) mit denselben drei Formen.

        Erwartung: ``[x]`` ist ``proven``; ``[ ]`` und der Bullet ohne
        Markierung sind ``open`` - auch bei blockiert und wartend, denn
        nur ``done`` macht aus Nicht-abgehakt ein ``unverified``.
        """
        description = (
            "## Akzeptanzkriterien\n\n"
            "- [x] Belegtes Kriterium\n"
            "- [ ] Nicht abgehaktes Kriterium\n"
            "- Kriterium ohne Markierung\n"
        )
        expected = [
            {"text": "Belegtes Kriterium", "checked": True, "status": "proven"},
            {"text": "Nicht abgehaktes Kriterium", "checked": False,
             "status": "open"},
            {"text": "Kriterium ohne Markierung", "checked": None,
             "status": "open"},
        ]
        for index, state in enumerate(self.STATES[:-1], start=1):
            tid = "AP-OPEN%d" % index
            with self.subTest(state=state):
                self.write_tickets([ticket_record(
                    tid, "Kriterien in " + state, state=state,
                    description=description,
                    commit="abc1234", test="verify quick",
                )])

                data = services.result_info(self.cli, "proj", tid)

                self.assertEqual(state, data["state"])
                self.assertEqual(expected, data["criteria"])

    def test_result_info_shows_an_applied_summary(self):
        summary = self.summary_path("AP6")
        summary.parent.mkdir(parents=True, exist_ok=True)
        summary.write_text("Fertige Zusammenfassung", encoding="utf-8")

        data = services.result_info(self.cli, "proj", "AP6")

        self.assertIn("Fertige Zusammenfassung", data["summary"]["applied"])

    def test_result_info_shows_unknown_blocks_without_evidence(self):
        """Precondition: a ticket without description, commit or worktree.
        Action: result_info. Expected: every block present with an explicit
        empty/unknown value instead of an omitted key.
        """
        self.write_tickets([ticket_record(
            "AP9", "Ohne Nachweis", state="open", description="", commit="", test="",
            pr_url="", blocked_reason="", waiting_note="",
        )])

        data = services.result_info(self.cli, "proj", "AP9")

        self.assertEqual([], data["criteria"])
        self.assertEqual("unknown", data["changes"]["source"])
        self.assertEqual([], data["changes"]["files"])
        self.assertEqual("", data["commit"])
        self.assertEqual("", data["test"])
        self.assertEqual("", data["pr_url"])
        self.assertEqual({"applied": "", "draft": ""}, data["summary"])
        self.assertFalse(data["has_run"])
        self.assertFalse(data["github_configured"])

    def test_result_info_reports_no_run_for_ready_ticket_without_evidence(self):
        self.write_tickets([ticket_record(
            "AP-READY", "Bereit ohne Lauf", state="open",
            description=(
                "Ziel.\n\n## Akzeptanzkriterien\n\n"
                "- [ ] Kriterium ohne vorherigen Lauf\n"
            ),
            commit="", test="", pr_url="",
        )])

        data = services.result_info(self.cli, "proj", "AP-READY")

        self.assertEqual("open", data["state"])
        self.assertFalse(data["has_run"])
        self.assertFalse(data["github_configured"])

    def test_result_info_reports_a_run_from_ticket_sessions(self):
        self.write_tickets([ticket_record(
            "AP-SESSREC", "Mit Session", state="in-progress",
            description="", commit="", test="", pr_url="",
            sessions=["sess-1"],
        )])

        data = services.result_info(self.cli, "proj", "AP-SESSREC")

        self.assertTrue(data["has_run"])

    def test_result_info_reports_a_run_from_commit_or_test_evidence(self):
        self.write_tickets([
            ticket_record(
                "AP-ONLYCOMMIT", "Nur Commit", state="in-progress",
                description="", commit="abc1234", test="", pr_url="",
            ),
            ticket_record(
                "AP-ONLYTEST", "Nur Test", state="in-progress",
                description="", commit="", test="bash scripts/verify.sh quick",
                pr_url="",
            ),
        ])

        self.assertTrue(
            services.result_info(self.cli, "proj", "AP-ONLYCOMMIT")["has_run"])
        self.assertTrue(
            services.result_info(self.cli, "proj", "AP-ONLYTEST")["has_run"])

    def test_result_info_reports_a_run_from_the_worktree_registry(self):
        from vibe import vibe_runs

        vibe_runs.WorktreeRegistry(self.runtime).register(
            str(self.project), "AP-WT", "feature", str(self.root / "wt"), "base")
        self.write_tickets([ticket_record(
            "AP-WT", "Mit Worktree", state="in-progress",
            description="", commit="", test="", pr_url="",
        )])

        data = services.result_info(self.cli, "proj", "AP-WT")

        self.assertTrue(data["has_run"])

    def test_result_info_reports_a_run_from_the_session_registry(self):
        from vibe import vibe_runs

        vibe_runs.SessionRegistry(self.runtime).observe(
            "sess-reg-1", str(self.project), "proj", "run-1", "coder",
            "opencode", package_id="AP-SESSREG")
        self.write_tickets([ticket_record(
            "AP-SESSREG", "Mit Session-Registry", state="in-progress",
            description="", commit="", test="", pr_url="",
        )])

        data = services.result_info(self.cli, "proj", "AP-SESSREG")

        self.assertTrue(data["has_run"])

    def test_result_info_reports_github_from_project_configuration(self):
        self.write_tickets([ticket_record(
            "AP9", "Ohne Nachweis", state="open", description="")])
        env_path = self.project / ".vibe" / "project.env"

        env_path.write_text(
            'TYPE=generic\nGITHUB_ENABLED="1"\nGITHUB_REPO="owner/name"\n',
            encoding="utf-8")
        self.assertTrue(
            services.result_info(self.cli, "proj", "AP9")["github_configured"])

        env_path.write_text(
            'TYPE=generic\nGITHUB_ENABLED="1"\nGITHUB_REPO=""\n',
            encoding="utf-8")
        self.assertFalse(
            services.result_info(self.cli, "proj", "AP9")["github_configured"])

        env_path.write_text(
            'TYPE=generic\nGITHUB_ENABLED=""\nGITHUB_REPO="owner/name"\n',
            encoding="utf-8")
        self.assertFalse(
            services.result_info(self.cli, "proj", "AP9")["github_configured"])

    @unittest.skipUnless(shutil.which("git"), "git is required for the remote fixture")
    def test_result_info_reports_github_from_a_git_remote(self):
        self.git(self.project, "init", "-q")
        self.git(
            self.project, "remote", "add", "origin",
            "https://github.com/owner/name.git")
        self.write_tickets([ticket_record(
            "AP9", "Ohne Nachweis", state="open", description="")])

        data = services.result_info(self.cli, "proj", "AP9")

        self.assertTrue(data["github_configured"])

    @unittest.skipUnless(shutil.which("git"), "git is required for the repository fixture")
    def test_result_info_counts_one_commit_from_a_real_repository(self):
        self.git(self.project, "init", "-q")
        self.git(self.project, "config", "user.email", "tester@example.invalid")
        self.git(self.project, "config", "user.name", "Tester")
        (self.project / "changed.txt").write_text("changed\n", encoding="utf-8")
        self.git(self.project, "add", ".")
        self.git(self.project, "commit", "-qm", "add changed file")
        head = self.git(self.project, "rev-parse", "HEAD")
        self.write_tickets([ticket_record(
            "AP9", "Mit Nachweis-Commit", state="in-progress",
            description="", commit=head, test="", pr_url="")])

        data = services.result_info(self.cli, "proj", "AP9")

        self.assertEqual("commit", data["changes"]["source"])
        self.assertEqual(1, data["changes"]["commits"])
        self.assertIn("changed.txt", data["changes"]["files"])
        self.assertEqual(head, data["commit"])
        self.assertTrue(data["has_run"])

    def test_result_info_rejects_an_unknown_id(self):
        with self.assertRaises(ValueError):
            services.result_info(self.cli, "proj", "DOES-NOT-EXIST")


class AcceptanceHintTest(ResultsFixture):
    """Web projects expose a copyable acceptance hint (start/test/port).

    The hint is derived without executing anything: start and test commands
    come from ``package.json`` scripts (with a ``server.js`` fallback for
    the start command), the port from ``package.json``, ``project.env`` or
    the ``server.js`` default. Non-web projects and web projects without
    any detectable command report ``acceptance`` as ``None``.
    """

    # Mirror of the web template server's default-port line, so the
    # server.js fallback port detection sees the same shape as in a
    # generated web project.
    TEMPLATE_SERVER_JS = (
        '"use strict";\n'
        'const requestedPort = process.env.PORT '
        '? Number(process.env.PORT) : 8080;\n'
        'const port = Number.isInteger(requestedPort) '
        '&& requestedPort >= 0 && requestedPort <= 65535 '
        '? requestedPort : 8080;\n'
    )

    def setUp(self):
        super().setUp()
        self.write_tickets([ticket_record(
            "AP1", "Fertiges Web-Paket", state="done",
            description="## Akzeptanzkriterien\n\n- [x] Kriterium A\n",
            commit="abc1234", test="verify quick",
        )])

    def write_project_env(self, project_type, extra=""):
        (self.project / ".vibe" / "project.env").write_text(
            "TYPE=" + project_type + "\n" + extra, encoding="utf-8"
        )

    def write_package(self, payload):
        (self.project / "package.json").write_text(
            json.dumps(payload), encoding="utf-8"
        )

    def write_server_js(self, text=None):
        (self.project / "server.js").write_text(
            text if text is not None else self.TEMPLATE_SERVER_JS,
            encoding="utf-8",
        )

    def remove_web_files(self):
        for name in ("package.json", "server.js"):
            (self.project / name).unlink(missing_ok=True)

    def result(self):
        return services.result_info(self.cli, "proj", "AP1")

    def test_web_project_reports_start_test_port_and_url(self):
        """Vor: Web-Projekt wie die Vorlage (package.json mit Start- und
        Testskript, server.js mit Default-Port 8080). Aktion: result_info.
        Erwartung: ``acceptance`` nennt ``npm start``, ``npm test``, Port
        8080 und die URL http://127.0.0.1:8080."""
        self.write_project_env("web")
        self.write_package({
            "name": "proj", "private": True,
            "scripts": {"start": "node server.js", "test": "node --test"},
        })
        self.write_server_js()

        data = self.result()

        self.assertIn("acceptance", data)
        hint = data["acceptance"]
        self.assertIsInstance(hint, dict)
        self.assertEqual("web", hint.get("kind"))
        self.assertEqual("npm start", hint.get("start_command"))
        self.assertEqual("npm test", hint.get("test_command"))
        self.assertEqual(8080, hint.get("port"))
        self.assertEqual("http://127.0.0.1:8080", hint.get("url"))

    def test_non_web_project_has_no_acceptance_hint(self):
        """Vor: generisches Projekt ohne Web-Dateien. Aktion: result_info.
        Erwartung: der Schlüssel ``acceptance`` ist vorhanden, aber None."""
        self.write_project_env("generic")
        self.remove_web_files()

        data = self.result()

        self.assertIn("acceptance", data)
        self.assertIsNone(data["acceptance"])

    def test_package_json_alone_marks_project_as_web_and_supplies_port(self):
        """Vor: kein explizites ``TYPE`` in project.env (leere Datei), aber
        eine package.json mit Start-/Testskripten und Port
        (``config.port`` bzw. ``port``) und kein server.js. Aktion:
        result_info je Variante. Erwartung: die Typ-Auflösung fällt ohne
        ``TYPE`` auf Marker zurück (package.json → web) und liefert den
        Web-Hinweis mit dem Port aus der package.json und der zugehörigen
        URL. Ein explizites ``TYPE=generic`` schlägt den Marker dagegen:
        dann ist ``acceptance`` trotz package.json None."""
        (self.project / ".vibe" / "project.env").write_text(
            "", encoding="utf-8")
        (self.project / "server.js").unlink(missing_ok=True)
        variants = (
            {"config": {"port": 3000}, "port_of_variant": 3000},
            {"port": 3100, "port_of_variant": 3100},
        )
        for variant in variants:
            with self.subTest(variant=variant):
                expected_port = variant.pop("port_of_variant")
                variant["scripts"] = {
                    "start": "node server.js", "test": "node --test"}
                self.write_package(variant)

                hint = self.result()["acceptance"]

                self.assertIsInstance(hint, dict)
                self.assertEqual("web", hint.get("kind"))
                self.assertEqual("npm start", hint.get("start_command"))
                self.assertEqual("npm test", hint.get("test_command"))
                self.assertEqual(expected_port, hint.get("port"))
                self.assertEqual(
                    "http://127.0.0.1:" + str(expected_port),
                    hint.get("url"))

        # Explizites TYPE gewinnt über den Marker: dieselbe package.json
        # (zuletzt die 3100-Variante) darf dann keinen Hinweis erzeugen.
        self.write_project_env("generic")
        with self.subTest(variant="explicit TYPE=generic wins over marker"):
            self.assertIsNone(self.result()["acceptance"])

    def test_web_project_without_package_falls_back_to_server_js(self):
        """Vor: Web-Projekt ohne package.json, nur server.js (Vorlagen-
        Gestalt mit Default-Port). Aktion: result_info. Erwartung: Start
        ist ``node server.js``, kein Testbefehl, Port/URL aus dem
        server.js-Default (8080)."""
        self.write_project_env("web")
        (self.project / "package.json").unlink(missing_ok=True)
        self.write_server_js()

        hint = self.result()["acceptance"]

        self.assertIsInstance(hint, dict)
        self.assertEqual("web", hint.get("kind"))
        self.assertEqual("node server.js", hint.get("start_command"))
        self.assertFalse(hint.get("test_command"))
        self.assertEqual(8080, hint.get("port"))
        self.assertEqual("http://127.0.0.1:8080", hint.get("url"))

    def test_project_env_port_supplies_the_url_port(self):
        """Vor: Web-Projekt mit Start-/Testskripten, aber weder Port in der
        package.json noch server.js; project.env setzt PORT=9090. Aktion:
        result_info. Erwartung: Port 9090 und URL mit diesem Port."""
        self.write_project_env("web", "PORT=9090\n")
        self.write_package({
            "scripts": {"start": "node server.js", "test": "node --test"},
        })
        (self.project / "server.js").unlink(missing_ok=True)

        hint = self.result()["acceptance"]

        self.assertIsInstance(hint, dict)
        self.assertEqual("npm start", hint.get("start_command"))
        self.assertEqual("npm test", hint.get("test_command"))
        self.assertEqual(9090, hint.get("port"))
        self.assertEqual("http://127.0.0.1:9090", hint.get("url"))

    def test_web_project_without_any_detectable_command_has_no_hint(self):
        """Vor: Web-Projekt ohne package.json/server.js bzw. mit einer
        package.json ohne Skripte. Aktion: result_info je Variante.
        Erwartung: ``acceptance`` ist None — weder Start- noch Testbefehl
        ist belegbar."""
        self.write_project_env("web")
        self.remove_web_files()
        with self.subTest(variant="no web files"):
            self.assertIsNone(self.result()["acceptance"])

        self.write_package({"name": "proj", "scripts": {}})
        with self.subTest(variant="package without scripts"):
            self.assertIsNone(self.result()["acceptance"])

    def test_web_project_with_only_a_test_script_reports_no_start(self):
        """Vor: Web-Projekt, dessen package.json nur ein Testskript hat.
        Aktion: result_info. Erwartung: ein Hinweis mit ``npm test``, aber
        ohne Startbefehl und ohne Port/URL (kein Port belegbar)."""
        self.write_project_env("web")
        self.write_package({"scripts": {"test": "node --test"}})
        (self.project / "server.js").unlink(missing_ok=True)

        hint = self.result()["acceptance"]

        self.assertIsInstance(hint, dict)
        self.assertEqual("web", hint.get("kind"))
        self.assertFalse(hint.get("start_command"))
        self.assertEqual("npm test", hint.get("test_command"))
        self.assertIsNone(hint.get("port"))
        self.assertFalse(hint.get("url"))


class ResultApiFixture(unittest.TestCase):
    """Starts the real web server on a dedicated port with isolated data."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.root = Path(cls.tmp.name)
        cls.project = cls.root / "proj"
        (cls.project / ".vibe").mkdir(parents=True)
        (cls.project / ".vibe" / "project.env").write_text(
            "TYPE=generic\n", encoding="utf-8"
        )
        cls.store = cls.project / ".vibe" / "tickets.json"
        cls.write_store()
        cls.port = free_port()
        env = env_support.isolated_environ(
            VIBE=cls.root,
            VIBE_NO_CONTAINER="1",
            VIBE_UI_PORT=cls.port,
            VIBE_STATE=cls.root / "_toolchain",
            VIBE_RUNTIME=cls.root / "_runtime",
            HOME=cls.root / "home",
            VIBE_CONFIG_FILE=cls.root / "home" / ".config" / "vibe" / "config.json",
        )
        cls.proc = subprocess.Popen(
            [sys.executable, str(WEB)], env=env,
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
        )
        token_file = cls.root / "_runtime" / "web.token"
        deadline = time.time() + 20
        while time.time() < deadline:
            if token_file.exists():
                try:
                    with socket.create_connection(("127.0.0.1", cls.port), timeout=0.5):
                        break
                except OSError:
                    pass
            if cls.proc.poll() is not None:
                output = cls.proc.stdout.read() if cls.proc.stdout else ""
                raise AssertionError("vibe-web wurde vorzeitig beendet: " + output)
            time.sleep(0.05)
        else:
            raise AssertionError("vibe-web ist nicht erreichbar")
        cls.token = token_file.read_text(encoding="utf-8").strip()

    @classmethod
    def write_store(cls):
        cls.store.write_text(
            json.dumps({
                "version": 1,
                "tickets": [ticket_record(
                    "AP1", "Ergebnis prüfen", state="in-progress",
                    description="## Akzeptanzkriterien\n\n- [x] Kriterium A\n",
                    commit="", test="", pr_url="", blocked_reason="", waiting_note="",
                )],
            }, ensure_ascii=False, indent=1) + "\n",
            encoding="utf-8",
        )

    @classmethod
    def tearDownClass(cls):
        if cls.proc.poll() is None:
            cls.proc.terminate()
            try:
                cls.proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                cls.proc.kill()
                cls.proc.wait()
        if cls.proc.stdout:
            cls.proc.stdout.close()
        cleanup_temporary(cls.tmp)

    def setUp(self):
        shutil.rmtree(self.project / DRAFT_DIR, ignore_errors=True)

    def request(self, path, payload=None, token=True):
        data = json.dumps(payload).encode("utf-8") if payload is not None else None
        req = urllib.request.Request(
            f"http://127.0.0.1:{self.port}{path}",
            data=data,
            method="POST" if data else "GET",
        )
        req.add_header("Host", f"127.0.0.1:{self.port}")
        if token:
            req.add_header("X-Token", self.token)
        if data:
            req.add_header("Content-Type", "application/json")
        try:
            with urllib.request.urlopen(req, timeout=10) as response:
                return response.status, response.read().decode("utf-8")
        except urllib.error.HTTPError as error:
            body = error.read().decode("utf-8")
            code = error.code
            error.close()
            return code, body

    def draft_path(self, tid="AP1"):
        return self.project / DRAFT_DIR / (tid + ".draft.md")

    def summary_path(self, tid="AP1"):
        return self.project / DRAFT_DIR / (tid + ".md")


class ResultApiTest(ResultApiFixture):
    """GET and POST /api/result return the result view and guard mutations."""

    def test_get_returns_the_result_view(self):
        status, body = self.request("/api/result?name=proj&id=AP1")

        self.assertEqual(200, status, body)
        data = json.loads(body)
        self.assertTrue(data["ok"])
        self.assertEqual("AP1", data["id"])
        self.assertEqual("in-progress", data["state"])
        self.assertEqual(
            [{"text": "Kriterium A", "checked": True, "status": "proven"}],
            data["criteria"])
        self.assertIn("changes", data)
        self.assertIn("summary", data)
        self.assertIn("agent", data)
        # AP1 in this fixture has no commit/test/pr_url/sessions or registry
        # entry and the project has no GitHub configuration.
        self.assertFalse(data["has_run"])
        self.assertFalse(data["github_configured"])

    def test_get_rejects_an_unknown_id(self):
        status, body = self.request("/api/result?name=proj&id=UNKNOWN")

        self.assertEqual(404, status, body)

    def test_get_requires_a_valid_token(self):
        status, body = self.request("/api/result?name=proj&id=AP1", token=False)

        self.assertEqual(403, status, body)

    def test_post_applies_a_draft_and_returns_the_updated_result(self):
        self.draft_path().parent.mkdir(parents=True, exist_ok=True)
        self.draft_path().write_text("Entwurf aus dem Agenten\n", encoding="utf-8")

        status, body = self.request(
            "/api/result", {"name": "proj", "id": "AP1", "action": "draft_apply"}
        )

        self.assertEqual(200, status, body)
        data = json.loads(body)
        self.assertTrue(data["ok"])
        self.assertEqual("applied", data["code"])
        self.assertFalse(self.draft_path().exists())
        self.assertIn("Entwurf aus dem Agenten",
                      self.summary_path().read_text(encoding="utf-8"))
        self.assertIn("Entwurf aus dem Agenten", data["result"]["summary"]["applied"])
        self.assertEqual("AP1", data["result"]["id"])

    def test_post_discards_a_draft_and_returns_the_result(self):
        self.draft_path().parent.mkdir(parents=True, exist_ok=True)
        self.draft_path().write_text("Verwerfen\n", encoding="utf-8")

        status, body = self.request(
            "/api/result", {"name": "proj", "id": "AP1", "action": "draft_discard"}
        )

        self.assertEqual(200, status, body)
        data = json.loads(body)
        self.assertTrue(data["ok"])
        self.assertEqual("discarded", data["code"])
        self.assertFalse(self.draft_path().exists())
        self.assertEqual("", data["result"]["summary"]["draft"])

    def test_post_unknown_action_has_a_stable_code(self):
        status, body = self.request(
            "/api/result", {"name": "proj", "id": "AP1", "action": "nonsense"}
        )

        data = json.loads(body)
        self.assertEqual("unknown_action", data["code"])
        self.assertFalse(data["ok"])
        self.assertFalse(self.draft_path().exists())

    def test_post_requires_a_valid_token(self):
        status, body = self.request(
            "/api/result", {"name": "proj", "id": "AP1", "action": "draft_discard"},
            token=False,
        )

        self.assertEqual(403, status, body)


if __name__ == "__main__":
    unittest.main()
