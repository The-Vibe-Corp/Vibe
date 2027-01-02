"""Tests für den Projektassistenten (F9).

Der Assistent führt durch das fachliche Setup eines Projekts. Er erzeugt die
fachlichen Pflichtdateien (SPEC.md, AGENTS.md, .vibe/project.env, README.md),
ohne vorhandene Inhalte still zu überschreiben. TICKETS.md und FEEDBACK.md
sind lokale, git-ignorierte Ledger und liegen außerhalb dieses Vertrags.
Fehlende Angaben kann ein Agent als Entwurf ergänzen; der Entwurf wird erst
nach ausdrücklicher Bestätigung übernommen.

Geprüft wird auf echten Dateien in temporären Verzeichnissen. Die API-Tests
starten bin/vibe-web.py auf einem eigenen Port. Es werden keine echten
Modellaufrufe ausgeführt.
"""
import contextlib
import datetime
import importlib
import inspect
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
from tests.unit import runner_support as support
from tests.unit.fixture_support import cleanup_temporary

REPO = Path(__file__).resolve().parents[2]
BIN = REPO / "bin"
SRC = REPO / "src"
PKG = SRC / "vibe"
WEB = BIN / "vibe-web.py"

sys.path.insert(0, str(SRC))
guide = importlib.import_module("vibe.vibe_guide")
sandbox = importlib.import_module("vibe.vibe_sandbox")
vibe_paths = importlib.import_module("vibe.vibe_paths")


def make_project(root, name="proj", env="TYPE=generic\nAGENT=test-agent\n"):
    project = Path(root) / name
    (project / ".vibe").mkdir(parents=True)
    (project / ".vibe" / "project.env").write_text(env, encoding="utf-8")
    return project


def free_port():
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


class ProjectGuideModelTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.project = make_project(self.root)

    def tearDown(self):
        cleanup_temporary(self.tmp)

    def spec(self):
        return (self.project / "SPEC.md").read_text(encoding="utf-8")

    def answers(self, **overrides):
        values = {
            "ziel": "Eine lokale Entwicklungszentrale für KI-Projekte.",
            "nutzer": "Entwicklerinnen und Entwickler am Arbeitsplatz.",
            "umfang": "- Projekte verwalten\n- Agenten starten",
            "nicht_umfang": "- Öffentlicher Remotezugriff",
            "umgebung": "Linux, Distrobox-Container, Python 3",
            "qualitaet": "Automatisierte Tests und ein dokumentierter Review.",
        }
        values.update(overrides)
        return values

    # ---------- Zustand lesen ----------

    def test_state_reports_missing_spec_and_files(self):
        state = guide.state(self.project, name="proj")

        self.assertEqual(state["name"], "proj")
        self.assertFalse(state["complete"])
        self.assertEqual(state["next"], "ziel")
        self.assertEqual(state["filled"], 0)
        self.assertGreaterEqual(state["total"], 1)
        self.assertEqual(
            set(state["missing_files"]), {"SPEC.md", "AGENTS.md", "README.md"}
        )
        # TICKETS.md ist ein lokales Ledger, kein vom Assistenten
        # verwaltetes Feld — es darf die Vollständigkeit nicht blockieren.
        self.assertNotIn("TICKETS.md", state["missing_files"])
        self.assertIn(".vibe/project.env", {
            entry["path"] for entry in state["files"] if entry["exists"]
        })
        statuses = {step["id"]: step["status"] for step in state["steps"]}
        self.assertEqual(statuses["ziel"], "fehlt")

    def test_state_reads_filled_sections_and_reports_completion(self):
        self.project.joinpath("SPEC.md").write_text(
            "# proj\n\n## Product goal\n\nEin fertiges Ziel.\n\n"
            "## Functional scope\n\n- Eine Funktion\n\n"
            "## Target environment\n\nLinux\n",
            encoding="utf-8",
        )
        for name in ("TICKETS.md", "AGENTS.md", "FEEDBACK.md", "README.md"):
            self.project.joinpath(name).write_text("Inhalt\n", encoding="utf-8")

        state = guide.state(self.project, name="proj")

        statuses = {step["id"]: step["status"] for step in state["steps"]}
        self.assertEqual(statuses["ziel"], "gefüllt")
        self.assertEqual(statuses["umfang"], "gefüllt")
        self.assertEqual(statuses["umgebung"], "gefüllt")
        self.assertEqual(statuses["nutzer"], "offen")
        self.assertEqual(state["next"], "nutzer")
        self.assertFalse(state["complete"])

    # ---------- Dateien anlegen und Abschnitte schreiben ----------

    def test_apply_creates_spec_and_all_missing_fachliche_files(self):
        result = guide.apply(
            self.project,
            self.answers(),
            name="proj",
            templates_dir=REPO / "templates",
        )

        self.assertTrue(result["state"]["complete"],
                        "Assistent meldet trotz vollständiger Angaben keine Vollständigkeit")
        for name in ("SPEC.md", "AGENTS.md", ".vibe/project.env", "README.md"):
            self.assertTrue(self.project.joinpath(name).is_file(), name + " fehlt")
        # Die lokalen Ledger gehören nicht zum Vertrag des Assistenten.
        for name in ("TICKETS.md", "FEEDBACK.md"):
            self.assertFalse(self.project.joinpath(name).exists(), name)
        text = self.spec()
        for heading in ("Product goal", "Audience and use", "Functional scope",
                        "Out of scope", "Target environment",
                        "Quality and acceptance", "Locked decisions",
                        "Open questions"):
            self.assertIn("## " + heading, text)
        for heading in ("Produktziel", "Zielgruppe und Nutzung",
                        "Funktionsumfang", "Nicht im Umfang", "Zielumgebung",
                        "Qualität und Abnahme", "Decisions Locked",
                        "Offene Fragen"):
            self.assertNotIn("## " + heading, text)
        self.assertIn("Eine lokale Entwicklungszentrale für KI-Projekte.", text)
        env = self.project.joinpath(".vibe", "project.env").read_text(encoding="utf-8")
        self.assertIn("TYPE=generic", env)
        agents = self.project.joinpath("AGENTS.md").read_text(encoding="utf-8")
        self.assertNotIn("{{NAME}}", agents)
        readme = self.project.joinpath("README.md").read_text(encoding="utf-8")
        self.assertIn("proj", readme)
        self.assertIn("Eine lokale Entwicklungszentrale für KI-Projekte.", readme)
        self.assertIn("Projektassistent", result["message"])

    def test_new_spec_uses_exactly_the_eight_english_section_headings(self):
        guide.apply(self.project, self.answers(), name="proj")

        headings = re.findall(r"(?m)^##[ \t]+(.+?)[ \t]*$", self.spec())

        self.assertEqual(
            [
                "Product goal",
                "Audience and use",
                "Functional scope",
                "Out of scope",
                "Target environment",
                "Quality and acceptance",
                "Locked decisions",
                "Open questions",
            ],
            headings,
        )

    def test_state_pulls_sections_from_english_spec_headings(self):
        (self.project / "SPEC.md").write_text(
            "# proj — Produktspezifikation\n\n"
            "## Product goal\n\nEin bestehendes Ziel.\n\n"
            "## Audience and use\n\nEntwicklerinnen und Entwickler.\n\n"
            "## Functional scope\n\n- Bestehende Funktion\n\n"
            "## Out of scope\n\n- Kein öffentlicher Zugriff\n\n"
            "## Target environment\n\nLinux-Container\n\n"
            "## Quality and acceptance\n\nAutomatisierte Tests\n\n"
            "## Locked decisions\n\n- Bleibt so\n\n"
            "## Open questions\n\n- Noch zu klären\n",
            encoding="utf-8",
        )

        state = guide.state(self.project, name="proj")
        values = {step["id"]: step["value"] for step in state["steps"]}

        self.assertEqual("Ein bestehendes Ziel.", values["ziel"])
        self.assertEqual("Entwicklerinnen und Entwickler.", values["nutzer"])
        self.assertEqual("- Bestehende Funktion", values["umfang"])
        self.assertEqual("- Kein öffentlicher Zugriff", values["nicht_umfang"])
        self.assertEqual("Linux-Container", values["umgebung"])
        self.assertEqual("Automatisierte Tests", values["qualitaet"])
        self.assertEqual("- Bleibt so", values["entscheidungen"])
        self.assertEqual("- Noch zu klären", values["offene_fragen"])
        self.assertEqual([], state["open"])
        self.assertTrue(all(step["status"] == "gefüllt" for step in state["steps"]))

    def test_apply_preserves_and_updates_english_spec_sections(self):
        (self.project / "SPEC.md").write_text(
            "# proj — Produktspezifikation\n\n"
            "## Product goal\n\nEin bestehendes Ziel.\n\n"
            "## Audience and use\n\nEntwicklerinnen und Entwickler.\n\n"
            "## Functional scope\n\n- Bestehende Funktion\n\n"
            "## Out of scope\n\n- Kein öffentlicher Zugriff\n\n"
            "## Target environment\n\nLinux-Container\n\n"
            "## Quality and acceptance\n\nAutomatisierte Tests\n\n"
            "## Locked decisions\n\n- Bleibt so\n\n"
            "## Open questions\n\n- Noch zu klären\n",
            encoding="utf-8",
        )

        kept = guide.apply(self.project, {"ziel": "Neues Ziel."}, name="proj")
        self.assertIn("ziel", kept["sections_kept"])
        self.assertIn("Ein bestehendes Ziel.", self.spec())

        updated = guide.apply(
            self.project,
            {"umfang": "- Neue Funktion"},
            replace=["umfang"],
            name="proj",
        )

        self.assertIn("umfang", updated["sections_written"])
        text = self.spec()
        self.assertIn("## Functional scope\n\n- Neue Funktion", text)
        self.assertNotIn("- Bestehende Funktion", text)
        self.assertIn("## Product goal\n\nEin bestehendes Ziel.", text)
        self.assertEqual(
            [
                "Product goal",
                "Audience and use",
                "Functional scope",
                "Out of scope",
                "Target environment",
                "Quality and acceptance",
                "Locked decisions",
                "Open questions",
            ],
            re.findall(r"(?m)^##[ \t]+(.+?)[ \t]*$", text),
        )

    def test_existing_files_are_kept_and_never_overwritten(self):
        self.project.joinpath("AGENTS.md").write_text("EIGENE REGEL\n", encoding="utf-8")
        self.project.joinpath("TICKETS.md").write_text("EIGENE TICKETS\n", encoding="utf-8")

        result = guide.apply(self.project, self.answers(), name="proj",
                             templates_dir=REPO / "templates")

        self.assertEqual(
            self.project.joinpath("AGENTS.md").read_text(encoding="utf-8"),
            "EIGENE REGEL\n",
        )
        self.assertEqual(
            self.project.joinpath("TICKETS.md").read_text(encoding="utf-8"),
            "EIGENE TICKETS\n",
        )
        self.assertIn("AGENTS.md", result["files_kept"])
        # Ein vorhandenes TICKETS.md bleibt byte-gleich, wird aber nicht als
        # verwaltete Pflichtdatei gemeldet (lokales Ledger).
        self.assertNotIn("TICKETS.md", result["files_kept"])
        self.assertNotIn("AGENTS.md", result["files_created"])
        self.assertNotIn("TICKETS.md", result["files_created"])

    def test_existing_filled_section_is_not_overwritten_without_replace(self):
        self.project.joinpath("SPEC.md").write_text(
            "# proj\n\n## Product goal\n\nBestehendes Ziel.\n", encoding="utf-8"
        )

        result = guide.apply(
            self.project, {"ziel": "Neues Ziel."}, name="proj",
            templates_dir=REPO / "templates",
        )

        self.assertIn("Bestehendes Ziel.", self.spec())
        self.assertNotIn("Neues Ziel.", self.spec())
        self.assertIn("ziel", result["sections_kept"])

    def test_explicit_replace_overwrites_the_selected_section_only(self):
        self.project.joinpath("SPEC.md").write_text(
            "# proj\n\n## Product goal\n\nBestehendes Ziel.\n\n"
            "## Target environment\n\nBestehende Umgebung.\n",
            encoding="utf-8",
        )

        guide.apply(
            self.project,
            {"ziel": "Neues Ziel.", "umgebung": "Neue Umgebung."},
            replace=["ziel"],
            name="proj",
            templates_dir=REPO / "templates",
        )

        text = self.spec()
        self.assertIn("Neues Ziel.", text)
        self.assertNotIn("Bestehendes Ziel.", text)
        self.assertIn("Bestehende Umgebung.", text)
        self.assertNotIn("Neue Umgebung.", text)

    def test_empty_answers_create_visible_open_placeholders(self):
        result = guide.apply(self.project, {}, name="proj",
                             templates_dir=REPO / "templates")

        text = self.spec()
        self.assertIn(guide.PLACEHOLDER, text)
        self.assertFalse(result["state"]["complete"])
        statuses = {step["id"]: step["status"] for step in result["state"]["steps"]}
        self.assertEqual(statuses["ziel"], "offen")

    def test_apply_rejects_unknown_steps_and_non_string_answers(self):
        self.project.joinpath("SPEC.md").write_text("# proj\n", encoding="utf-8")
        before = self.spec()

        with self.assertRaisesRegex(ValueError, "Unbekannter Schritt"):
            guide.apply(self.project, {"gibt-es-nicht": "x"}, name="proj")
        with self.assertRaisesRegex(ValueError, "Text"):
            guide.apply(self.project, {"ziel": 42}, name="proj")

        self.assertEqual(self.spec(), before)

    def test_apply_rejects_spec_symlink_leaving_the_project(self):
        outside = self.root / "aussen.md"
        outside.write_text("NICHT ÄNDERN\n", encoding="utf-8")
        os.symlink(outside, self.project / "SPEC.md")

        with self.assertRaisesRegex(ValueError, "verlässt das Projekt"):
            guide.apply(self.project, {"ziel": "Neu"}, name="proj")

        self.assertEqual(outside.read_text(encoding="utf-8"), "NICHT ÄNDERN\n")

    def test_apply_without_templates_still_writes_spec_and_readme(self):
        result = guide.apply(self.project, self.answers(), name="proj")

        self.assertTrue(self.project.joinpath("SPEC.md").is_file())
        self.assertTrue(self.project.joinpath("README.md").is_file())
        # Nur AGENTS.md braucht eine Vorlage; README.md wird direkt erzeugt.
        self.assertEqual(result["files_without_template"], ["AGENTS.md"])
        self.assertFalse(self.project.joinpath("TICKETS.md").exists())


class ProjectGuideCommitTest(unittest.TestCase):
    """Neue Assistenten-Dokumente werden beim Anlegen committet."""

    COMMIT_MESSAGE = (
        "chore: Projektassistent-Dokumente (README.md, SPEC.md) übernehmen"
    )

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.project = make_project(self.root)
        support.init_repo(self.project)
        support.commit_all(self.project, "Ausgangsstand")

    def tearDown(self):
        cleanup_temporary(self.tmp)

    def answers(self):
        return {
            "ziel": "Eine lokale Entwicklungszentrale für KI-Projekte.",
            "nutzer": "Entwicklerinnen und Entwickler am Arbeitsplatz.",
            "umfang": "- Projekte verwalten\n- Agenten starten",
            "nicht_umfang": "- Öffentlicher Remotezugriff",
            "umgebung": "Linux, Distrobox-Container, Python 3",
            "qualitaet": "Automatisierte Tests und ein dokumentierter Review.",
        }

    def head(self):
        return support.git(self.project, "rev-parse", "HEAD").stdout.strip()

    def subject(self):
        return support.git(
            self.project, "log", "-1", "--pretty=%s"
        ).stdout.strip()

    def commit_files(self):
        output = support.git(
            self.project, "show", "--pretty=format:", "--name-only", "HEAD"
        ).stdout
        return sorted(line for line in output.splitlines() if line.strip())

    def test_apply_commits_new_readme_and_spec_with_exact_message(self):
        guide.apply(
            self.project,
            self.answers(),
            name="proj",
            templates_dir=REPO / "templates",
        )

        self.assertEqual(self.subject(), self.COMMIT_MESSAGE)
        self.assertEqual(self.commit_files(), ["README.md", "SPEC.md"])
        # AGENTS.md stammt aus der Vorlage, gehört aber nicht zu den beiden
        # committeten Assistenten-Dokumenten.
        self.assertTrue(self.project.joinpath("AGENTS.md").is_file())
        status = support.git(
            self.project, "status", "--porcelain"
        ).stdout.splitlines()
        self.assertIn("?? AGENTS.md", status)
        self.assertNotIn("README.md", "\n".join(status))
        self.assertNotIn("SPEC.md", "\n".join(status))

    def test_apply_commits_only_created_spec_when_readme_preexists(self):
        readme = self.project / "README.md"
        readme.write_text("Meine eigene README\n", encoding="utf-8")

        guide.apply(
            self.project,
            self.answers(),
            name="proj",
            templates_dir=REPO / "templates",
        )

        self.assertEqual(
            self.subject(),
            "chore: Projektassistent-Dokumente (SPEC.md) übernehmen",
        )
        self.assertEqual(self.commit_files(), ["SPEC.md"])
        self.assertEqual(readme.read_text(encoding="utf-8"), "Meine eigene README\n")
        self.assertNotEqual(
            support.git(self.project, "cat-file", "-e", "HEAD:README.md").returncode,
            0,
        )
        self.assertIn(
            "?? README.md",
            support.git(self.project, "status", "--porcelain").stdout.splitlines(),
        )

    def test_apply_leaves_preexisting_spec_uncommitted_when_readme_is_new(self):
        spec = self.project / "SPEC.md"
        spec.write_text("# proj\n\n", encoding="utf-8")
        support.commit_all(self.project, "Bestehende SPEC")
        before_spec = support.git(
            self.project, "show", "HEAD:SPEC.md"
        ).stdout

        guide.apply(
            self.project,
            self.answers(),
            name="proj",
            templates_dir=REPO / "templates",
        )

        self.assertEqual(
            self.subject(),
            "chore: Projektassistent-Dokumente (README.md) übernehmen",
        )
        self.assertEqual(self.commit_files(), ["README.md"])
        self.assertIn("Product goal", spec.read_text(encoding="utf-8"))
        self.assertEqual(
            support.git(self.project, "show", "HEAD:SPEC.md").stdout,
            before_spec,
        )
        self.assertIn(
            " M SPEC.md",
            support.git(self.project, "status", "--porcelain").stdout.splitlines(),
        )

    def test_apply_without_new_documents_creates_no_commit(self):
        (self.project / "README.md").write_text(
            "Meine eigene README\n", encoding="utf-8"
        )
        (self.project / "SPEC.md").write_text(
            "# proj\n\n## Product goal\n\nAltes Ziel.\n", encoding="utf-8"
        )
        support.commit_all(self.project, "Bestehende Dokumente")
        before = self.head()

        guide.apply(
            self.project,
            {"ziel": "Neues Ziel."},
            replace=["ziel"],
            name="proj",
            templates_dir=REPO / "templates",
        )

        self.assertEqual(self.head(), before)
        self.assertEqual(self.subject(), "Bestehende Dokumente")

    def test_apply_commit_excludes_unrelated_dirty_and_staged_files(self):
        notes = self.project / "notiz.txt"
        notes.write_text("alt\n", encoding="utf-8")
        support.commit_all(self.project, "Notiz")
        notes.write_text("neu\n", encoding="utf-8")
        support.git(self.project, "add", "notiz.txt")
        (self.project / "unfertig.txt").write_text("x\n", encoding="utf-8")

        guide.apply(
            self.project,
            self.answers(),
            name="proj",
            templates_dir=REPO / "templates",
        )

        self.assertEqual(self.subject(), self.COMMIT_MESSAGE)
        self.assertEqual(self.commit_files(), ["README.md", "SPEC.md"])
        self.assertEqual(
            support.git(self.project, "show", "HEAD:notiz.txt").stdout, "alt\n"
        )
        self.assertEqual(
            sorted(
                support.git(
                    self.project, "diff", "--cached", "--name-only"
                ).stdout.splitlines()
            ),
            ["notiz.txt"],
        )
        self.assertNotEqual(
            support.git(
                self.project, "cat-file", "-e", "HEAD:unfertig.txt"
            ).returncode,
            0,
        )
        self.assertIn(
            "?? unfertig.txt",
            support.git(self.project, "status", "--porcelain").stdout.splitlines(),
        )

    def test_draft_apply_commits_new_documents_and_not_the_draft(self):
        draft = guide.draft_path(self.project, "umfang")
        draft.parent.mkdir(parents=True, exist_ok=True)
        draft.write_text(
            "## Functional scope\n\n- Projekte verwalten\n", encoding="utf-8"
        )

        result = guide.draft_apply(
            self.project,
            "umfang",
            name="proj",
            templates_dir=REPO / "templates",
        )

        self.assertEqual(self.subject(), self.COMMIT_MESSAGE)
        self.assertEqual(self.commit_files(), ["README.md", "SPEC.md"])
        self.assertFalse(draft.exists())
        self.assertIn("umfang", result["sections_written"])
        self.assertNotIn(".vibe/guide/umfang.md", self.commit_files())

    def test_commit_failure_keeps_apply_successful_and_files_written(self):
        before = self.head()
        lock = self.project / ".git" / "index.lock"
        lock.write_text("blockiert\n", encoding="utf-8")
        try:
            result = guide.apply(
                self.project,
                self.answers(),
                name="proj",
                templates_dir=REPO / "templates",
            )
        finally:
            lock.unlink(missing_ok=True)

        self.assertIn("README.md", result["files_created"])
        self.assertIn("SPEC.md", result["files_created"])
        self.assertTrue((self.project / "README.md").is_file())
        self.assertTrue((self.project / "SPEC.md").is_file())
        self.assertEqual(self.head(), before)

    def test_commit_failure_after_add_unstages_created_documents(self):
        before = self.head()
        self.block_commits()

        result = guide.apply(
            self.project,
            self.answers(),
            name="proj",
            templates_dir=REPO / "templates",
        )

        self.assertIn("README.md", result["files_created"])
        self.assertIn("SPEC.md", result["files_created"])
        self.assertEqual(self.head(), before)
        self.assertTrue((self.project / "README.md").is_file())
        self.assertTrue((self.project / "SPEC.md").is_file())
        status = support.git(
            self.project, "status", "--porcelain"
        ).stdout.splitlines()
        self.assertIn("?? README.md", status)
        self.assertIn("?? SPEC.md", status)
        self.assertEqual(
            support.git(
                self.project, "diff", "--cached", "--name-only"
            ).stdout.strip(),
            "",
        )

    def test_commit_failure_after_add_in_unborn_repository_unstages_created_documents(self):
        project = make_project(self.root, name="ohne-commit")
        support.init_repo(project)
        self.block_commits(project)

        result = guide.apply(
            project,
            self.answers(),
            name="ohne-commit",
            templates_dir=REPO / "templates",
        )

        self.assertIn("README.md", result["files_created"])
        self.assertIn("SPEC.md", result["files_created"])
        self.assertTrue((project / "README.md").is_file())
        self.assertTrue((project / "SPEC.md").is_file())
        self.assertNotEqual(
            support.git(project, "rev-parse", "--verify", "HEAD").returncode, 0
        )
        status = support.git(project, "status", "--porcelain").stdout.splitlines()
        self.assertIn("?? README.md", status)
        self.assertIn("?? SPEC.md", status)
        self.assertEqual(
            support.git(project, "diff", "--cached", "--name-only").stdout.strip(),
            "",
        )

    def block_commits(self, project=None):
        """Lässt jeden Commit scheitern, ohne ``git add`` zu behindern."""
        project = self.project if project is None else project
        hook = project / ".git" / "hooks" / "pre-commit"
        hook.parent.mkdir(parents=True, exist_ok=True)
        hook.write_text("#!/bin/sh\nexit 1\n", encoding="utf-8")
        hook.chmod(0o755)

    def test_apply_without_git_repository_does_not_create_repository(self):
        project = make_project(self.root, name="ohne-git")

        result = guide.apply(
            project,
            self.answers(),
            name="ohne-git",
            templates_dir=REPO / "templates",
        )

        self.assertIn("README.md", result["files_created"])
        self.assertIn("SPEC.md", result["files_created"])
        self.assertFalse((project / ".git").exists())


class ProjectGuideAgentTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.project = make_project(self.root)
        self.logs = self.root / "logs"
        self.logs.mkdir()
        self.calls = []
        # Der Assistent läuft mit dem globalen Vibe-Agenten (GH-280), nicht
        # mit AGENT aus .vibe/project.env. Die Fixture stellt ihn bereit;
        # einzelne Fälle überschreiben ihn ausdrücklich.
        self.set_global_vibe_agent("vibe-agent")

    def tearDown(self):
        cleanup_temporary(self.tmp)

    def set_global_vibe_agent(self, name):
        """Setzt den globalen Vibe-Agenten unabhängig von der Importform."""
        patcher = mock.patch(
            "vibe.vibe_agents.vibe_agent_name", return_value=name
        )
        patcher.start()
        self.addCleanup(patcher.stop)
        if hasattr(guide, "vibe_agent_name"):
            patcher = mock.patch.object(
                guide, "vibe_agent_name", return_value=name
            )
            patcher.start()
            self.addCleanup(patcher.stop)

    def runner(self, argv):
        self.calls.append(list(argv))
        return 0, ""

    def test_agent_prompt_contains_context_and_rules(self):
        self.project.joinpath("SPEC.md").write_text(
            "# proj\n\n## Functional scope\n\nBisheriger Stand.\n", encoding="utf-8"
        )

        prompt = guide.agent_prompt(
            self.project, "umfang", name="proj", note="Bitte knapp halten."
        )

        self.assertIn("proj", prompt)
        self.assertIn("Funktionsumfang", prompt)
        self.assertIn("Welche Funktionen", prompt)
        self.assertIn("Bisheriger Stand.", prompt)
        self.assertIn("Bitte knapp halten.", prompt)
        self.assertIn("UNBEKANNT", prompt)
        self.assertIn("Ändere keine anderen Dateien", prompt)
        self.assertIn(guide.DRAFT_REL.format(step="umfang"), prompt)

    def test_start_agent_uses_argument_list_and_creates_draft_folder(self):
        started = guide.start_agent(
            self.project,
            "ziel",
            name="proj",
            note="Kurz",
            log_dir=self.logs,
            runner=self.runner,
            tmux_has=lambda session: False,
        )

        self.assertEqual(len(self.calls), 1)
        argv = self.calls[0]
        self.assertEqual(argv[0], "tmux")
        self.assertIn("new-session", argv)
        self.assertIn("vibe-agent", argv)
        self.assertNotIn("test-agent", argv)
        self.assertIn("unset AGENT", " ".join(argv))
        self.assertEqual("vibe-agent", started["agent"])
        self.assertEqual(started["session"], "vibe-guide~proj")
        self.assertTrue(self.project.joinpath(".vibe", "guide").is_dir())
        self.assertTrue(any("Entwirf ausschließlich den Abschnitt" in arg for arg in argv))
        self.assertIn(str(self.logs), started["log"])

    def test_start_agent_prefers_the_global_vibe_agent_over_the_project_agent(self):
        """GH-280: Auch mit anderem AGENT in project.env läuft der globale Vibe-Agent.

        Vorbedingung: project.env nennt ``project-agent``, die globale Vibe-Rolle
        trägt ``global-vibe``.
        Aktion: ``start_agent`` ohne ausdrücklichen Agenten.
        Erwartung: Der Agentenlauf und das Ergebnis nennen ``global-vibe``;
        ``project-agent`` taucht weder im Befehl noch im Ergebnis auf.
        """
        (self.project / ".vibe" / "project.env").write_text(
            "TYPE=generic\nAGENT=project-agent\n", encoding="utf-8"
        )
        self.set_global_vibe_agent("global-vibe")

        started = guide.start_agent(
            self.project,
            "ziel",
            name="proj",
            log_dir=self.logs,
            runner=self.runner,
            tmux_has=lambda session: False,
        )

        argv = self.calls[0]
        self.assertIn("global-vibe", argv)
        self.assertNotIn("project-agent", argv)
        self.assertEqual("global-vibe", started["agent"])

    def test_start_agent_without_global_vibe_agent_ignores_the_project_agent(self):
        """GH-280: Ohne globalen Vibe-Agenten darf project.env nicht einspringen.

        Vorbedingung: project.env enthält weiterhin ``AGENT=test-agent``, die
        globale Vibe-Rolle ist leer.
        Aktion: ``start_agent`` ohne ausdrücklichen Agenten.
        Erwartung: ValueError mit Verweis auf die globale Vibe-Rolle, kein
        Hinweis auf ``AGENT in .vibe/project.env`` und kein Agentenlauf.
        """
        self.set_global_vibe_agent("")

        with self.assertRaises(ValueError) as raised:
            guide.start_agent(
                self.project,
                "ziel",
                name="proj",
                log_dir=self.logs,
                runner=self.runner,
                tmux_has=lambda session: False,
            )

        message = str(raised.exception)
        self.assertNotIn("project.env", message)
        self.assertNotIn("AGENT in", message)
        self.assertIn("vibe", message.lower())
        self.assertTrue(
            "global" in message.lower() or "rolle" in message.lower(), message
        )
        self.assertEqual([], self.calls, "Es wurde trotzdem ein Agent gestartet")

    def test_start_agent_error_names_the_global_role_when_project_agent_is_missing(self):
        """GH-280: Die alte Fehlermeldung nannte fälschlich .vibe/project.env.

        Vorbedingung: project.env hat keinen AGENT, globale Vibe-Rolle ist leer.
        Aktion: ``start_agent`` ohne ausdrücklichen Agenten.
        Erwartung: Die Meldung verweist auf die globale Vibe-Rolle und nicht
        auf ``AGENT in .vibe/project.env``.
        """
        (self.project / ".vibe" / "project.env").write_text(
            "TYPE=generic\n", encoding="utf-8"
        )
        self.set_global_vibe_agent("")

        with self.assertRaises(ValueError) as raised:
            guide.start_agent(
                self.project,
                "ziel",
                name="proj",
                log_dir=self.logs,
                runner=self.runner,
                tmux_has=lambda session: False,
            )

        message = str(raised.exception)
        self.assertNotIn("project.env", message)
        self.assertNotIn("AGENT in", message)
        self.assertIn("vibe", message.lower())
        self.assertTrue(
            "global" in message.lower() or "rolle" in message.lower(), message
        )
        self.assertEqual([], self.calls)

    def test_agent_status_reports_the_global_vibe_agent(self):
        """GH-280: agent_status meldet den globalen Agenten, nicht AGENT aus project.env."""
        status = guide.agent_status(
            self.project, name="proj", tmux_has=lambda session: False
        )

        self.assertEqual("vibe-agent", status["agent"])
        self.assertNotEqual("test-agent", status["agent"])

    def test_agent_status_without_global_vibe_agent_reports_no_agent(self):
        """GH-280: Ohne globale Vibe-Rolle meldet agent_status keinen Agenten."""
        self.set_global_vibe_agent("")

        status = guide.agent_status(
            self.project, name="proj", tmux_has=lambda session: False
        )

        self.assertEqual("", status["agent"])

    def test_default_runner_reports_a_missing_program_without_shell(self):
        code, output = guide._default_runner(["gibt-es-nicht-f9", "a;b"])

        self.assertEqual(code, 127)
        self.assertIn("gibt-es-nicht-f9", output)

    def test_guide_session_cannot_collide_with_a_package_run(self):
        # Projekt "guide-proj" läuft als Paket in "vibe-guide-proj".
        started = guide.start_agent(
            self.project,
            "ziel",
            name="proj",
            log_dir=self.logs,
            runner=self.runner,
            tmux_has=lambda session: session == "vibe-guide-proj",
        )

        self.assertEqual(started["session"], "vibe-guide~proj")
        self.assertNotEqual(started["session"], "vibe-guide-proj")
        self.assertEqual(len(self.calls), 1)

    def test_start_agent_fails_closed_when_the_sandbox_is_not_startable(self):
        with (
            mock.patch.object(sandbox, "status", return_value={"enabled": True}),
            mock.patch.object(
                sandbox, "check", return_value={"ok": False, "message": "bwrap fehlt"}
            ),
        ):
            with self.assertRaisesRegex(ValueError, "nicht startbar"):
                guide.start_agent(
                    self.project,
                    "ziel",
                    name="proj",
                    log_dir=self.logs,
                    runner=self.runner,
                    tmux_has=lambda session: False,
                )

        self.assertEqual(self.calls, [])

    def test_failed_start_keeps_an_existing_draft(self):
        folder = self.project / ".vibe" / "guide"
        folder.mkdir(parents=True)
        draft = folder / "ziel.md"
        draft.write_text("Alter Entwurf\n", encoding="utf-8")

        def failing(argv):
            self.calls.append(argv)
            return 1, "tmux: Start fehlgeschlagen"

        with self.assertRaisesRegex(ValueError, "Start fehlgeschlagen"):
            guide.start_agent(
                self.project,
                "ziel",
                name="proj",
                log_dir=self.logs,
                runner=failing,
                tmux_has=lambda session: False,
            )

        self.assertTrue(draft.is_file())
        self.assertEqual(draft.read_text(encoding="utf-8"), "Alter Entwurf\n")

    def test_started_run_keeps_the_draft_the_agent_has_already_written(self):
        """Ein schneller Agent darf seinen frischen Entwurf nicht verlieren.

        Ein alter Entwurf wird beim Start aufgeräumt. Passiert das erst nach
        dem Start, kann es den Entwurf löschen, den der Agent in der
        Zwischenzeit geschrieben hat.
        """
        folder = self.project / ".vibe" / "guide"
        folder.mkdir(parents=True)
        draft = folder / "ziel.md"
        draft.write_text("Alter Entwurf\n", encoding="utf-8")

        def fast_agent(argv):
            self.calls.append(argv)
            draft.write_text("Neuer Entwurf des Agenten\n", encoding="utf-8")
            return 0, ""

        started = guide.start_agent(
            self.project,
            "ziel",
            name="proj",
            log_dir=self.logs,
            runner=fast_agent,
            tmux_has=lambda session: False,
        )

        self.assertEqual(started["draft"], ".vibe/guide/ziel.md")
        self.assertTrue(
            draft.is_file(), "der frisch geschriebene Entwurf wurde gelöscht"
        )
        self.assertEqual(
            draft.read_text(encoding="utf-8"), "Neuer Entwurf des Agenten\n"
        )

    def write_sandbox_env(self):
        (self.project / ".vibe" / "project.env").write_text(
            'TYPE=generic\nAGENT=test-agent\nSANDBOX=on\nSANDBOX_TOOLS=""\n',
            encoding="utf-8",
        )

    def test_agent_command_stays_direct_when_the_sandbox_is_off(self):
        command = guide._agent_command(self.project, "test-agent", "titel", "prompt")

        self.assertEqual(command[0], "opencode")
        self.assertNotIn("bwrap", command)

    @env_support.requires_linux_namespaces
    def test_agent_command_is_wrapped_when_the_sandbox_is_on(self):
        self.assertIsNotNone(shutil.which("bwrap"), "bubblewrap (bwrap) fehlt")
        self.write_sandbox_env()
        folder = self.project / ".vibe" / "guide"
        folder.mkdir(parents=True)

        command = guide._agent_command(self.project, "test-agent", "titel", "prompt")

        self.assertEqual(command[0], sandbox.status(self.project)["bwrap"])
        marker = command.index("--")
        self.assertIn("opencode", command[marker + 1:])
        self.assertEqual(command[marker - 3:marker], ["--bind", str(folder), str(folder)])

    @env_support.requires_linux_namespaces
    def test_sandboxed_command_can_write_the_draft_but_not_the_configuration(self):
        self.assertIsNotNone(shutil.which("bwrap"), "bubblewrap (bwrap) fehlt")
        self.write_sandbox_env()
        folder = self.project / ".vibe" / "guide"
        folder.mkdir(parents=True)
        self.addCleanup(
            lambda: shutil.rmtree(sandbox.state_dir(self.project), ignore_errors=True)
        )
        before = (self.project / ".vibe" / "project.env").read_text(encoding="utf-8")
        script = (
            "if echo entwurf > .vibe/guide/probe.md; then echo DRAFT_OK; "
            "else echo DRAFT_DENIED; fi; "
            "if echo x >> .vibe/project.env 2>/dev/null; then echo ENV_OPEN; "
            "else echo ENV_DENIED; fi"
        )

        command = guide._sandbox_command(self.project, ["/bin/sh", "-c", script])
        result = subprocess.run(
            command,
            capture_output=True,
            text=True,
            env=dict(os.environ, HOME=os.path.expanduser("~")),
            timeout=60,
        )

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("DRAFT_OK", result.stdout)
        self.assertIn("ENV_DENIED", result.stdout)
        self.assertTrue((folder / "probe.md").is_file())
        self.assertEqual(
            (self.project / ".vibe" / "project.env").read_text(encoding="utf-8"), before
        )

    def test_start_agent_refuses_when_a_guide_run_is_active(self):
        with self.assertRaisesRegex(ValueError, "läuft bereits"):
            guide.start_agent(
                self.project,
                "ziel",
                name="proj",
                log_dir=self.logs,
                runner=self.runner,
                tmux_has=lambda session: True,
            )

        self.assertEqual(self.calls, [])

    def test_start_agent_rejects_an_invalid_explicit_agent_name(self):
        # GH-280: AGENT aus .vibe/project.env wird nicht mehr gelesen. Die
        # Namensprüfung gilt weiterhin für einen ausdrücklich übergebenen
        # Agenten (und für den globalen Vibe-Agenten).
        with self.assertRaisesRegex(ValueError, "Agentenname"):
            guide.start_agent(
                self.project,
                "ziel",
                name="proj",
                agent="boese shell; rm -rf /",
                log_dir=self.logs,
                runner=self.runner,
                tmux_has=lambda session: False,
            )

        self.assertEqual(self.calls, [])

    def test_start_agent_rejects_unknown_step(self):
        with self.assertRaisesRegex(ValueError, "Unbekannter Schritt"):
            guide.start_agent(
                self.project,
                "gibt-es-nicht",
                name="proj",
                log_dir=self.logs,
                runner=self.runner,
                tmux_has=lambda session: False,
            )

        self.assertEqual(self.calls, [])

    def test_draft_can_be_applied_and_is_removed(self):
        folder = self.project / ".vibe" / "guide"
        folder.mkdir(parents=True)
        guide.draft_path(self.project, "umfang").write_text(
            "## Functional scope\n\n- Projekte verwalten\n- Agenten starten\n",
            encoding="utf-8",
        )

        result = guide.draft_apply(self.project, "umfang", name="proj")

        text = self.project.joinpath("SPEC.md").read_text(encoding="utf-8")
        self.assertIn("- Projekte verwalten", text)
        self.assertEqual(text.count("## Functional scope"), 1)
        self.assertIn("umfang", result["sections_written"])
        self.assertFalse(guide.draft_path(self.project, "umfang").exists())

    def test_inner_heading_in_a_draft_does_not_become_a_spec_section(self):
        """Ein Agentenentwurf darf die Abschnittsstruktur der SPEC nicht aufbrechen."""
        folder = self.project / ".vibe" / "guide"
        folder.mkdir(parents=True)
        guide.draft_path(self.project, "umfang").write_text(
            "## Functional scope\n\n- Rechnungen einlesen\n\n"
            "## Zusatzhinweis\n\nNur ein Unterpunkt des Entwurfs.\n",
            encoding="utf-8",
        )

        guide.draft_apply(self.project, "umfang", name="proj")

        text = self.project.joinpath("SPEC.md").read_text(encoding="utf-8")
        self.assertEqual(
            text.count("\n## Zusatzhinweis"), 0, "Entwurf erzeugte einen eigenen Abschnitt"
        )
        self.assertIn("### Zusatzhinweis", text)
        self.assertIn("Nur ein Unterpunkt des Entwurfs.", text)
        state = guide.state(self.project, name="proj")
        self.assertNotIn("Zusatzhinweis", [item["heading"] for item in state["steps"]])

    def test_headings_inside_a_fenced_block_stay_unchanged(self):
        """Codebeispiele im Entwurf bleiben wortgleich, auch mit ##-Zeilen."""
        folder = self.project / ".vibe" / "guide"
        folder.mkdir(parents=True)
        guide.draft_path(self.project, "umfang").write_text(
            "Der Aufruf sieht so aus:\n\n"
            "```\n"
            "## Beispiel\n"
            "```\n",
            encoding="utf-8",
        )

        guide.draft_apply(self.project, "umfang", name="proj")

        text = self.project.joinpath("SPEC.md").read_text(encoding="utf-8")
        self.assertIn("```\n## Beispiel\n```", text, "Codebeispiel wurde verfälscht")
        self.assertNotIn("### Beispiel", text)

    def test_draft_discard_removes_only_the_draft(self):
        folder = self.project / ".vibe" / "guide"
        folder.mkdir(parents=True)
        draft = guide.draft_path(self.project, "ziel")
        draft.write_text("Entwurf\n", encoding="utf-8")

        self.assertTrue(guide.draft_discard(self.project, "ziel"))
        self.assertFalse(draft.exists())
        with self.assertRaisesRegex(ValueError, "Kein Entwurf"):
            guide.draft_discard(self.project, "ziel")


class ProjectGuideLanguageTest(unittest.TestCase):
    """Generated SPEC.md headings/boilerplate follow the global UI language.

    The generator resolves the effective UI language (explicit ``language``
    argument when accepted, otherwise ``<state>/ui.json``, default ``en``).
    Legacy English-heading SPEC files stay readable and fillable; German
    headings work in German mode.
    """

    ENGLISH_HEADINGS = [
        "Product goal",
        "Audience and use",
        "Functional scope",
        "Out of scope",
        "Target environment",
        "Quality and acceptance",
        "Locked decisions",
        "Open questions",
    ]

    class _GuidePaths:
        def __init__(self, state):
            self.state = str(state)
            self.runtime = str(state)
            self.workspace = str(state)
            self.data = str(state)
            self.install = str(state)
            self.verify_dir = str(state)
            self.agents_dir = str(state)
            self.templates = str(REPO / "templates")
            self.guides_data = str(REPO / "data" / "guides")
            self.container = "vibe-test"
            self.ui_port = None
            self.ui_bind = "127.0.0.1"

        def __getattr__(self, _name):
            return self.state

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(cleanup_temporary, self.tmp)
        self.root = Path(self.tmp.name)

    def _answers(self, lang):
        if lang == "de":
            return {
                "ziel": "Wert eins.",
                "nutzer": "Wert zwei.",
                "umfang": "- Eintrag",
                "nicht_umfang": "- Grenze",
                "umgebung": "Linux",
                "qualitaet": "Wert drei.",
            }
        return {
            "ziel": "Value one.",
            "nutzer": "Value two.",
            "umfang": "- Item",
            "nicht_umfang": "- Limit",
            "umgebung": "Linux",
            "qualitaet": "Value three.",
        }

    @contextlib.contextmanager
    def _ui_language(self, lang):
        state = self.root / ("ui-state-" + lang)
        state.mkdir(parents=True, exist_ok=True)
        (state / "ui.json").write_text(
            json.dumps({"language": lang}), encoding="utf-8")
        fake_paths = self._GuidePaths(state)
        with mock.patch.dict(
                os.environ, {
                    "VIBE_UI_LANGUAGE": lang,
                    "VIBE_LANGUAGE": lang,
                }), mock.patch.object(
                    vibe_paths, "current", return_value=fake_paths):
            yield

    def _call_guide(self, lang, func, *args, **kwargs):
        try:
            parameters = inspect.signature(func).parameters
        except (TypeError, ValueError):
            parameters = {}
        if "language" in parameters:
            kwargs["language"] = lang
        elif "lang" in parameters:
            kwargs["lang"] = lang
        return func(*args, **kwargs)

    def _create_spec(self, lang, name):
        project = make_project(self.root, name)
        with self._ui_language(lang):
            self._call_guide(
                lang, guide.apply, project, self._answers(lang),
                name=name, templates_dir=REPO / "templates")
        text = (project / "SPEC.md").read_text(encoding="utf-8")
        headings = re.findall(r"(?m)^##[ \t]+(.+?)[ \t]*$", text)
        return project, text, headings

    def test_german_spec_uses_german_headings_and_consistent_boilerplate(self):
        """German UI language produces eight German headings and German
        boilerplate/placeholder/README -- no legacy English heading and no
        English fragment in the generated files."""
        from tests.unit.test_ui_language_consistency import foreign_hits

        project, text, headings = self._create_spec("de", "proj-de")
        self.assertEqual(8, len(headings), headings)
        self.assertEqual(8, len(set(headings)), headings)
        self.assertEqual(
            [
                "Produktziel",
                "Zielgruppe und Nutzung",
                "Funktionsumfang",
                "Nicht im Umfang",
                "Zielumgebung",
                "Qualität und Abnahme",
            ],
            headings[:6],
        )
        self.assertRegex(
            headings[6], r"(?i)^(?:festgelegte\s+)?entscheidungen$")
        self.assertEqual("Offene Fragen", headings[7])
        for heading in headings:
            self.assertNotIn(heading, self.ENGLISH_HEADINGS)
            self.assertEqual(
                [], foreign_hits("de", heading),
                "German SPEC heading contains English: %r" % heading)
        for heading in self.ENGLISH_HEADINGS:
            self.assertNotIn("## " + heading, text)
        self.assertEqual([], foreign_hits("de", text),
                         "German SPEC contains English boilerplate")
        readme = (project / "README.md").read_text(encoding="utf-8")
        self.assertEqual([], foreign_hits("de", readme),
                         "German README contains English boilerplate")

    def test_english_spec_uses_english_headings_and_consistent_boilerplate(self):
        """English UI language produces the eight English headings and
        English boilerplate/placeholder/README -- no German boilerplate."""
        from tests.unit.test_ui_language_consistency import foreign_hits

        project, text, headings = self._create_spec("en", "proj-en")
        self.assertEqual(self.ENGLISH_HEADINGS, headings)
        self.assertEqual([], foreign_hits("en", text),
                         "English SPEC contains German boilerplate")
        self.assertNotIn("Noch offen", text)
        self.assertNotIn("Sprache: Deutsch", text)
        readme = (project / "README.md").read_text(encoding="utf-8")
        self.assertEqual([], foreign_hits("en", readme),
                         "English README contains German boilerplate")

    def test_legacy_english_spec_headings_stay_readable_and_fillable(self):
        """Existing SPEC.md files with the legacy English headings are read
        and updated in both languages without duplicating sections."""
        legacy = (
            "# proj — Produktspezifikation\n\n"
            "## Product goal\n\nEin bestehendes Ziel.\n\n"
            "## Audience and use\n\nEntwicklerinnen und Entwickler.\n\n"
            "## Functional scope\n\n- Bestehende Funktion\n\n"
            "## Out of scope\n\n- Kein öffentlicher Zugriff\n\n"
            "## Target environment\n\nLinux-Container\n\n"
            "## Quality and acceptance\n\nAutomatisierte Tests\n\n"
            "## Locked decisions\n\n- Bleibt so\n\n"
            "## Open questions\n\n- Noch zu klären\n"
        )
        expected = {
            "ziel": "Ein bestehendes Ziel.",
            "nutzer": "Entwicklerinnen und Entwickler.",
            "umfang": "- Bestehende Funktion",
            "nicht_umfang": "- Kein öffentlicher Zugriff",
            "umgebung": "Linux-Container",
            "qualitaet": "Automatisierte Tests",
            "entscheidungen": "- Bleibt so",
            "offene_fragen": "- Noch zu klären",
        }
        for lang in ("en", "de"):
            with self.subTest(lang=lang):
                project = make_project(
                    self.root, "legacy-" + lang)
                (project / "SPEC.md").write_text(legacy, encoding="utf-8")
                with self._ui_language(lang):
                    state = self._call_guide(
                        lang, guide.state, project, name="proj")
                    values = {
                        step["id"]: step["value"]
                        for step in state["steps"]
                    }
                    for step_id, value in expected.items():
                        self.assertEqual(
                            value, values[step_id],
                            "legacy English heading not read: %s" % step_id)
                    result = self._call_guide(
                        lang, guide.apply,
                        project, {"ziel": "Neues Ziel."},
                        replace=["ziel"], name="proj",
                        templates_dir=REPO / "templates")
                    self.assertIn("ziel", result["sections_written"])
                updated = (project / "SPEC.md").read_text(encoding="utf-8")
                self.assertIn("Neues Ziel.", updated)
                goal_headings = [
                    heading for heading in re.findall(
                        r"(?m)^##[ \t]+(.+?)[ \t]*$", updated)
                    if heading in ("Product goal", "Produktziel")
                ]
                self.assertEqual(
                    1, len(goal_headings),
                    "legacy section duplicated or lost: %r" % goal_headings)
                self.assertEqual(
                    8, len(re.findall(r"(?m)^##[ \t]+", updated)),
                    "updating a legacy SPEC must keep exactly eight sections")

    def test_german_spec_headings_work_in_german_mode(self):
        """A SPEC.md using the generated German headings is read and updated
        when German is the active UI language."""
        generated_project, generated_text, headings = self._create_spec(
            "de", "proj-de-source")
        self.assertEqual(8, len(headings))
        self.assertIn(
            "Produktziel", headings,
            "precondition: the German generator emitted English headings: "
            + repr(headings))
        project = make_project(self.root, "german-headings")
        lines = ["# proj — Produktspezifikation", ""]
        values = {
            "Produktziel": "Ein Ziel.",
            "Zielgruppe und Nutzung": "Nutzer.",
            "Funktionsumfang": "- Funktion",
            "Nicht im Umfang": "- Nichts",
            "Zielumgebung": "Linux",
            "Qualität und Abnahme": "Tests",
            headings[6]: "- Bleibt so",
            "Offene Fragen": "- Zu klären",
        }
        for heading in headings:
            lines += ["## " + heading, "", values.get(heading, "Wert."), ""]
        (project / "SPEC.md").write_text(
            "\n".join(lines), encoding="utf-8")
        with self._ui_language("de"):
            state = self._call_guide(
                "de", guide.state, project, name="proj")
            read = {step["id"]: step["value"] for step in state["steps"]}
            self.assertEqual("Ein Ziel.", read["ziel"])
            self.assertEqual("Tests", read["qualitaet"])
            self.assertEqual("- Bleibt so", read["entscheidungen"])
            self.assertEqual("- Zu klären", read["offene_fragen"])
            result = self._call_guide(
                "de", guide.apply, project, {"ziel": "Neues Ziel."},
                replace=["ziel"], name="proj",
                templates_dir=REPO / "templates")
            self.assertIn("ziel", result["sections_written"])
        updated = (project / "SPEC.md").read_text(encoding="utf-8")
        self.assertIn("Neues Ziel.", updated)
        self.assertEqual(
            8, len(re.findall(r"(?m)^##[ \t]+", updated)),
            "updating a German SPEC must keep exactly eight sections")
        self.assertEqual(
            headings, re.findall(r"(?m)^##[ \t]+(.+?)[ \t]*$", updated))


class GuideApiFixture(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.root = Path(cls.tmp.name)
        cls.project = make_project(cls.root)
        toolchain = cls.root / "_toolchain"
        toolchain.mkdir()
        shutil.copytree(REPO / "templates", toolchain / "templates")
        # GH-280: Die Agentenhilfe nutzt ausschließlich den globalen Agenten
        # mit der reservierten Rolle ``vibe``. Der isolierte Zustand und das
        # isolierte HOME erhalten daher einen solchen Agenten. AGENT in
        # project.env bleibt bewusst auf einen anderen Namen gesetzt, damit
        # die Tests nicht von der Projektkonfiguration abhängen.
        agents_dir = cls.root / "home" / ".config" / "opencode" / "agents"
        agents_dir.mkdir(parents=True)
        (agents_dir / "vibe-agent.md").write_text(
            "---\n"
            "description: Vibe-Standardagent\n"
            "mode: primary\n"
            "model: opencode/vibe-modell\n"
            "---\n\n"
            "Du unterstützt den Nutzer.\n",
            encoding="utf-8",
        )
        (toolchain / "profiles.json").write_text(
            json.dumps({"rollen": {"vibe-agent": "vibe"}}, ensure_ascii=False),
            encoding="utf-8",
        )
        cls.log_dir = cls.root / "_logs"
        cls.log_dir.mkdir()
        cls.data_dir = cls.root / "_data"
        cls.data_dir.mkdir()
        cls.port = free_port()
        # Instanzvariablen nicht erben: Der Testserver muss auf 127.0.0.1
        # binden, und eine geerbte persönliche config.json darf Laufzeit/State
        # nicht auf produktive Pfade legen (EROFS im Läufer).
        env = env_support.isolated_environ(
            VIBE=cls.root,
            VIBE_DATA=str(cls.data_dir),
            VIBE_NO_CONTAINER="1",
            VIBE_UI_PORT=cls.port,
            VIBE_RUNTIME=cls.log_dir,
            VIBE_STATE=cls.root / "_toolchain",
            HOME=cls.root / "home",
            VIBE_CONFIG_FILE=(
                cls.root / "home" / ".config" / "vibe" / "config.json"
            ),
        )
        cls.proc = subprocess.Popen(
            [sys.executable, str(WEB)],
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
        )
        token_file = cls.log_dir / "web.token"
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
        # Kein Fall erbt einen vermerkten Projektleitfaden aus einem
        # vorherigen Fall desselben Testservers.
        (self.data_dir / "setup.json").unlink(missing_ok=True)
        for name in ("SPEC.md", "TICKETS.md", "AGENTS.md", "FEEDBACK.md", "README.md"):
            path = self.project / name
            if path.exists():
                path.unlink()
        shutil.rmtree(self.project / ".vibe" / "guide", ignore_errors=True)
        (self.project / ".vibe" / "project.env").write_text(
            "TYPE=generic\nAGENT=test-agent\n", encoding="utf-8"
        )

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
        timeout = 60 if path.startswith("/api/setup") else 10
        try:
            with urllib.request.urlopen(req, timeout=timeout) as response:
                return response.status, response.read().decode("utf-8")
        except urllib.error.HTTPError as error:
            body = error.read().decode("utf-8")
            code = error.code
            error.close()
            return code, body


class ProjectGuideApiTest(GuideApiFixture):
    def test_api_returns_steps_files_and_drafts(self):
        status, body = self.request("/api/guide?name=proj")

        self.assertEqual(status, 200, body)
        data = json.loads(body)
        self.assertFalse(data["complete"])
        self.assertEqual(data["next"], "ziel")
        self.assertIn("SPEC.md", data["missing_files"])
        self.assertEqual(len(data["steps"]), len(guide.steps()))
        self.assertIn("agent", data)

    def test_api_saves_answers_and_creates_fachliche_files(self):
        status, body = self.request(
            "/api/guide",
            {
                "name": "proj",
                "action": "save",
                "answers": {
                    "ziel": "Ein Ziel.",
                    "nutzer": "Nutzer.",
                    "umfang": "- Funktion",
                    "nicht_umfang": "- Nichts",
                    "umgebung": "Linux",
                    "qualitaet": "Tests",
                },
            },
        )

        self.assertEqual(status, 200, body)
        self.assertTrue((self.project / "SPEC.md").is_file())
        for name in ("AGENTS.md", "README.md"):
            self.assertTrue((self.project / name).is_file(), name)
        self.assertFalse((self.project / "TICKETS.md").exists())
        self.assertIn("Ein Ziel.", (self.project / "SPEC.md").read_text(encoding="utf-8"))
        self.assertTrue(json.loads(body)["guide"]["state"]["complete"])

    def test_api_rejects_unknown_step_without_writing(self):
        status, body = self.request(
            "/api/guide",
            {"name": "proj", "action": "save", "answers": {"gibt-es-nicht": "x"}},
        )

        self.assertEqual(status, 400, body)
        self.assertIn("Unbekannter Schritt", body)
        self.assertFalse((self.project / "SPEC.md").exists())

    def test_api_generates_german_spec_when_ui_language_is_german(self):
        """A German dashboard UI creates a German SPEC.md through the API."""
        from tests.unit.test_ui_language_consistency import foreign_hits

        status, body = self.request(
            "/api/language", {"language": "de"})
        self.assertEqual(status, 200, body)
        try:
            status, body = self._save_guide()
            self.assertEqual(status, 200, body)
            text = (self.project / "SPEC.md").read_text(encoding="utf-8")
            headings = re.findall(
                r"(?m)^##[ \t]+(.+?)[ \t]*$", text)
            self.assertEqual(8, len(headings), headings)
            self.assertEqual("Produktziel", headings[0])
            for heading in ProjectGuideLanguageTest.ENGLISH_HEADINGS:
                self.assertNotIn("## " + heading, text)
            self.assertEqual(
                [], foreign_hits("de", " ".join(headings)),
                "API-generated German SPEC contains English headings")
        finally:
            self.request("/api/language", {"language": "en"})

    # ---------- Vermerkter offener Leitfaden im Setup-Fortschritt ----------
    #
    # Der Setup-Assistent vermerkt beim Anlegen eines Projekts dessen
    # Leitfaden als ``open`` in ``setup.json`` (``POST /api/setup``,
    # ``action='project_guide'``). Ein erfolgreiches Speichern über
    # ``/api/guide`` desselben Projekts muss den Vermerk auf ``saved``
    # drehen, damit ein Neuladen den Leitfaden nicht wieder öffnet; ein
    # fremder oder fehlgeschlagener Speicherlauf lässt ihn unverändert.

    def _track_project_guide(self, name, state="open"):
        status, body = self.request(
            "/api/setup",
            {"action": "project_guide", "name": name, "state": state},
        )
        self.assertEqual(status, 200, body)
        return json.loads(body)["project_guide"]

    def _tracked_project_guide(self):
        status, body = self.request("/api/setup")
        self.assertEqual(status, 200, body)
        return json.loads(body).get("project_guide")

    def _guide_answers(self):
        return {
            "ziel": "Ein Ziel.",
            "nutzer": "Nutzer.",
            "umfang": "- Funktion",
            "nicht_umfang": "- Nichts",
            "umgebung": "Linux",
            "qualitaet": "Tests",
        }

    def _save_guide(self, name="proj"):
        return self.request(
            "/api/guide",
            {"name": name, "action": "save", "answers": self._guide_answers()},
        )

    def test_guide_save_marks_the_matching_open_project_guide_saved(self):
        tracked = self._track_project_guide("proj", "open")
        self.assertEqual("proj", tracked["name"])
        self.assertEqual("open", tracked["state"])

        status, body = self._save_guide("proj")

        self.assertEqual(status, 200, body)
        self.assertTrue((self.project / "SPEC.md").is_file())
        after = self._tracked_project_guide()
        self.assertEqual("proj", after["name"])
        self.assertEqual(
            "saved", after["state"],
            "Das Speichern markierte den vermerkten Leitfaden nicht: "
            + repr(after))
        datetime.datetime.fromisoformat(after["updated"])

    def test_guide_save_leaves_an_unrelated_tracked_project_guide_untouched(self):
        other = make_project(self.root, "other")
        try:
            # Die Projektliste des Servers ist kurz zwischengespeichert;
            # erst warten, bis ``other`` erkannt wird, dann vermerken.
            deadline = time.time() + 15
            while time.time() < deadline:
                status, body = self.request("/api/projects")
                names = []
                if status == 200:
                    try:
                        names = [str(row.get("name") or "")
                                 for row in json.loads(body or "[]")
                                 if isinstance(row, dict)]
                    except ValueError:
                        names = []
                if "other" in names:
                    break
                time.sleep(0.2)
            else:
                self.fail("Das zweite Projekt wurde nicht erkannt")

            tracked = self._track_project_guide("other", "open")

            status, body = self._save_guide("proj")

            self.assertEqual(status, 200, body)
            self.assertEqual(
                tracked, self._tracked_project_guide(),
                "Das Speichern eines anderen Projekts berührte den "
                "vermerkten offenen Leitfaden")
        finally:
            shutil.rmtree(other, ignore_errors=True)

    def test_failed_guide_save_keeps_the_open_project_guide_open(self):
        tracked = self._track_project_guide("proj", "open")

        status, body = self.request(
            "/api/guide",
            {"name": "proj", "action": "save",
             "answers": {"gibt-es-nicht": "x"}},
        )

        self.assertEqual(status, 400, body)
        self.assertFalse((self.project / "SPEC.md").exists())
        self.assertEqual(
            tracked, self._tracked_project_guide(),
            "Ein fehlgeschlagener Speicherlauf schloss den Leitfaden")

    def test_api_applies_and_discards_an_agent_draft(self):
        folder = self.project / ".vibe" / "guide"
        folder.mkdir(parents=True)
        guide.draft_path(self.project, "ziel").write_text(
            "Entwurfsziel aus dem Agenten.\n", encoding="utf-8"
        )

        status, body = self.request(
            "/api/guide", {"name": "proj", "action": "draft_apply", "step": "ziel"}
        )
        self.assertEqual(status, 200, body)
        self.assertIn(
            "Entwurfsziel aus dem Agenten.",
            (self.project / "SPEC.md").read_text(encoding="utf-8"),
        )

        status, body = self.request(
            "/api/guide", {"name": "proj", "action": "draft_discard", "step": "umfang"}
        )
        self.assertEqual(status, 400, body)

    def test_api_rejects_agent_run_for_unknown_step_without_starting_tmux(self):
        status, body = self.request(
            "/api/guide",
            {"name": "proj", "action": "agent", "step": "gibt-es-nicht"},
        )

        self.assertEqual(status, 400, body)
        self.assertIn("Unbekannter Schritt", body)
        self.assertFalse((self.project / ".vibe" / "guide").exists())

    def test_api_rejects_a_too_long_agent_note(self):
        status, body = self.request(
            "/api/guide",
            {"name": "proj", "action": "agent", "step": "ziel", "note": "x" * 2001},
        )

        self.assertEqual(status, 400, body)
        self.assertIn("zu lang", body)

    def test_api_rejects_a_non_text_agent_note(self):
        status, body = self.request(
            "/api/guide",
            {"name": "proj", "action": "agent", "step": "ziel", "note": ["x"]},
        )

        self.assertEqual(status, 400, body)
        self.assertIn("Hinweis muss Text sein", body)

    def test_api_requires_a_valid_token(self):
        status, body = self.request("/api/guide?name=proj", token=False)

        self.assertEqual(status, 403, body)


if __name__ == "__main__":
    unittest.main()
