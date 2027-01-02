"""Tests für Paketauswahl, Preflight, Abschlussschranke und Fehlerklassen.

Die Tests arbeiten mit echten, kleinen Git-Repositories und prüfen die
versionierte Läuferlogik in ``bin/vibe_packages.py``. Es werden keine
Modellaufrufe oder externen Dienste verwendet.
"""
import importlib.machinery
import json
import importlib.util
import os
import sys
import tempfile
import unittest
from pathlib import Path
from tests.unit.fixture_support import cleanup_temporary

sys.path.insert(0, str(Path(__file__).resolve().parent))
import runner_support as support

REPO = Path(__file__).resolve().parents[2]
SRC = REPO / "src"
PKG = SRC / "vibe"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))
MODULE = PKG / "vibe_packages.py"


def load_module():
    loader = importlib.machinery.SourceFileLoader(
        "vibe_packages_under_test", str(MODULE)
    )
    spec = importlib.util.spec_from_loader(loader.name, loader)
    module = importlib.util.module_from_spec(spec)
    loader.exec_module(module)
    return module


class PackageTestCase(unittest.TestCase):
    """Gemeinsames echtes Repository mit Agenten und Prüfbefehl."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.project = self.root / "proj"
        support.init_repo(self.project)
        self.agents = self.root / "agents"
        support.write_agents(self.agents, "test-agent", "code-reviewer")
        support.write_project(
            self.project,
            "TYPE=generic\n"
            "AGENT=tester\n"
            "TESTER=test-agent\n"
            "REVIEWER=code-reviewer\n"
            'VERIFY_PACKAGE="true"\n'
            'VERIFY_FULL="true"\n'
            'VERIFY_TESTS="tests"\n',
        )
        support.commit_all(self.project)
        self.module = load_module()

    def tearDown(self):
        cleanup_temporary(self.tmp)

    def write_feedback(self, records):
        """GH-48: Feedback/Bugs sind Ticketdatensätze im Speicher."""
        self.write_store(records)

    def write_tickets(self, records):
        self.write_store(records)

    def write_store(self, records):
        support.write_ticket_store(self.project, list(records))

    def commit(self, message):
        support.commit_all(self.project, message)
        return support.git(self.project, "rev-parse", "--short", "HEAD").stdout.strip()


class PackageSelectionTest(PackageTestCase):
    def select(self, skip=None):
        return self.module.select_package(
            str(self.project), skip=skip, state_path=self.root / "state.json"
        )

    def test_store_order_selects_the_first_ready_ticket(self):
        """GH-48: Es gibt eine Quelle (Speicher); die Reihenfolge entscheidet."""
        self.write_store([
            support.ticket_record("T1", "Ticket zuerst"),
            support.ticket_record("F1", "Feedback danach", type="feedback"),
        ])

        selected = self.select()

        self.assertIsNotNone(selected)
        self.assertEqual(selected["id"], "T1")
        self.assertNotIn("source", selected)

    def test_dependencies_block_a_ticket_until_the_dependency_is_done(self):
        self.write_store([
            support.ticket_record("T1", "Abhängig", dependencies=["T2"]),
            support.ticket_record("T2", "Grundlage"),
        ])

        first = self.select()
        self.assertEqual(first["id"], "T2")

        self.write_store([
            support.ticket_record("T1", "Abhängig", dependencies=["T2"]),
            support.ticket_record("T2", "Grundlage", state="done",
                                  commit="abcdef1", test="test_t2"),
        ])

        second = self.select()
        self.assertEqual(second["id"], "T1")

    def test_an_open_ticket_is_a_candidate_even_without_proof(self):
        """GH-48: Der alte Zustand „ohne Nachweis" existiert nicht mehr; ein
        offenes Ticket ist arbeitbar, done verlangt Commit und Test."""
        self.write_store([support.ticket_record("T1", "Ohne Nachweis")])

        selected = self.select()

        self.assertIsNotNone(selected)
        self.assertEqual(selected["id"], "T1")

    def test_a_done_ticket_with_proof_counts_as_done(self):
        self.write_store([support.ticket_record(
            "T1", "Mit Nachweis", state="done", commit="abcdef1",
            test="test_t1")])

        self.assertIsNone(self.select())

    def test_blocked_entries_are_skipped(self):
        self.write_store([
            support.ticket_record("T1", "Blockiert", state="blocked",
                                  blocked_reason="externer Dienst fehlt"),
            support.ticket_record("T2", "Offen"),
        ])

        selected = self.select()

        self.assertEqual(selected["id"], "T2")

    def test_priority_orders_tickets(self):
        self.write_store([
            support.ticket_record("T1", "Später", priority="P2"),
            support.ticket_record("T2", "Sofort", priority="P0"),
        ])

        selected = self.select()

        self.assertEqual(selected["id"], "T2")

    def test_skip_list_is_honoured(self):
        self.write_store([support.ticket_record("T1", "Eins"),
                          support.ticket_record("T2", "Zwei")])

        selected = self.select(skip={"T1"})

        self.assertEqual(selected["id"], "T2")

    def test_selection_state_is_written_inside_the_project(self):
        self.write_store([support.ticket_record("F1", "Feedback",
                                                type="feedback")])
        state = self.project / ".vibe" / "tmp" / "next-package.json"

        selected = self.module.select_package(str(self.project))

        self.assertEqual(selected["id"], "F1")
        self.assertTrue(state.is_file())


class ClassificationTest(unittest.TestCase):
    def setUp(self):
        self.module = load_module()

    def test_success_is_ok(self):
        self.assertEqual(self.module.classify_output(0, ""), "ok")

    def test_quota_is_detected(self):
        self.assertEqual(
            self.module.classify_output(1, "429 rate limit exceeded"), "quota"
        )

    def test_auth_is_detected(self):
        self.assertEqual(
            self.module.classify_output(1, "401 Unauthorized"), "auth"
        )

    def test_network_is_detected(self):
        self.assertEqual(
            self.module.classify_output(1, "ECONNRESET connection reset"), "network"
        )

    def test_unknown_failure_is_other(self):
        self.assertEqual(self.module.classify_output(1, "kaputt"), "other")

    def test_quota_wins_over_network_words(self):
        self.assertEqual(
            self.module.classify_output(
                1, "network error: 429 too many requests"
            ),
            "quota",
        )

    def test_reconnect_opencode_console_is_auth(self):
        """Die Meldung aus dem Lauf meldet eine Anmeldung, kein Netzwerkproblem."""
        for text in (
            "Reconnect OpenCode Console to continue.",
            "[Fehler] Reconnect OpenCode Console to continue.",
            "reconnect opencode console to continue",
            "RECONNECT OPENCODE CONSOLE TO CONTINUE.",
        ):
            with self.subTest(text=text):
                self.assertEqual("auth", self.module.classify_output(1, text))

    def test_clear_auth_wordings_are_auth(self):
        for text in (
            "Invalid token",
            "invalid_token",
            "Login required",
            "login required — please sign in again",
        ):
            with self.subTest(text=text):
                self.assertEqual("auth", self.module.classify_output(1, text))

    def test_generic_reconnect_alone_is_not_auth(self):
        """Ein bloßes „reconnect“ darf keinen Abbruch ohne Wiederholung auslösen."""
        self.assertEqual(
            "other", self.module.classify_output(1, "Please reconnect and retry")
        )
        self.assertEqual(
            "network",
            self.module.classify_output(
                1, "Reconnecting failed: connection reset by peer"
            ),
        )


class PreflightTest(PackageTestCase):
    def errors(self, language="de"):
        # GH-376: Geprüft wird die Zurückweisung, nicht die Sprache. Ohne
        # Konfiguration gilt der englische UI-Standard; die deutschen
        # Erwartungen bleiben mit gepinnter Sprache aussagekräftig.
        return self.module.preflight_errors(
            str(self.project),
            agents_dir=str(self.agents),
            tester="test-agent",
            reviewer="code-reviewer",
            language=language,
        )

    def write_verify_env(self, *lines):
        (self.project / ".vibe" / "project.env").write_text(
            "TYPE=generic\nTESTER=test-agent\nREVIEWER=code-reviewer\n"
            + "".join(line + "\n" for line in lines),
            encoding="utf-8",
        )

    def test_clean_repository_passes(self):
        self.assertEqual(self.errors(), [])

    def test_dirty_working_tree_is_rejected(self):
        (self.project / "unfertig.txt").write_text("x\n", encoding="utf-8")

        errors = self.errors()

        self.assertTrue(any("Arbeitsbaum" in error for error in errors), errors)

    def test_missing_repository_is_rejected(self):
        other = self.root / "ohne-git"
        other.mkdir()

        errors = self.module.preflight_errors(
            str(other),
            agents_dir=str(self.agents),
            tester="test-agent",
            reviewer="code-reviewer",
            language="de",
        )

        self.assertTrue(any("Git-Repository" in error for error in errors), errors)

    def test_missing_test_agent_is_rejected(self):
        (self.agents / "test-agent.md").unlink()

        errors = self.errors()

        self.assertTrue(any("TESTER" in error for error in errors), errors)

    def test_missing_review_agent_is_rejected(self):
        (self.agents / "code-reviewer.md").unlink()

        errors = self.errors()

        self.assertTrue(any("REVIEWER" in error for error in errors), errors)

    def test_missing_package_check_is_rejected_when_neither_is_set(self):
        # VERIFY_TESTS ist gültig gesetzt, damit nur der Paketbefund zählt;
        # das fehlende VERIFY_TESTS prüft ein eigener Fall unten.
        self.write_verify_env('VERIFY_TESTS="tests"')

        errors = self.errors()

        self.assertEqual(
            [
                "Paketprüfung fehlt: VERIFY_PACKAGE oder VERIFY_FULL muss in "
                ".vibe/project.env einen echten Prüfbefehl enthalten "
                "(TODO ersetzen)."
            ],
            errors,
        )

    def test_missing_package_check_english_message_is_unchanged(self):
        self.write_verify_env('VERIFY_TESTS="tests"')

        errors = self.errors(language="en")

        self.assertEqual(
            [
                "Package check is missing: VERIFY_PACKAGE or VERIFY_FULL "
                "must contain a real verification command in "
                ".vibe/project.env (replace TODO)."
            ],
            errors,
        )

    def test_missing_verify_tests_is_rejected_even_with_valid_package_and_full(self):
        # VERIFY_TESTS ist Pflicht: Gültige Paket-/Vollprüfung ersetzen sie nicht.
        self.write_verify_env(
            'VERIFY_PACKAGE="true"',
            'VERIFY_FULL="true"',
        )

        errors = self.errors()

        self.assertEqual(
            [
                "Testkonfiguration fehlt: VERIFY_TESTS muss in "
                ".vibe/project.env Testverzeichnisse oder Spezifikationen "
                "nennen (TODO ersetzen)."
            ],
            errors,
        )

    def test_placeholder_full_check_is_rejected_as_placeholder(self):
        self.write_verify_env('VERIFY_FULL="echo TODO"', 'VERIFY_TESTS="tests"')

        errors = self.errors()

        self.assertEqual(
            [
                "VERIFY_FULL (.vibe/project.env): Dieser Befehl prüft nichts (Platzhalter). "
                "Bitte einen echten Test- oder Build-Befehl eintragen."
            ],
            errors,
        )

    def test_placeholder_package_check_has_no_missing_package_error(self):
        self.write_verify_env('VERIFY_PACKAGE="echo TODO"', 'VERIFY_TESTS="tests"')

        errors = self.errors()

        self.assertEqual(
            [
                "VERIFY_PACKAGE (.vibe/project.env): Dieser Befehl prüft nichts (Platzhalter). "
                "Bitte einen echten Test- oder Build-Befehl eintragen."
            ],
            errors,
        )

    def test_placeholder_full_blocks_even_with_a_valid_package(self):
        # Kernfall: Ein gültiges VERIFY_PACKAGE darf einen
        # Full-Platzhalter nicht als bestandene Paketprüfung durchgehen
        # lassen.
        self.write_verify_env(
            'VERIFY_PACKAGE="true"',
            'VERIFY_FULL="echo TODO"',
            'VERIFY_TESTS="tests"',
        )

        errors = self.errors()

        self.assertEqual(
            [
                "VERIFY_FULL (.vibe/project.env): Dieser Befehl prüft nichts (Platzhalter). "
                "Bitte einen echten Test- oder Build-Befehl eintragen."
            ],
            errors,
        )

    def test_placeholder_quick_check_blocks_preflight(self):
        self.write_verify_env(
            'VERIFY_QUICK="echo TODO"',
            'VERIFY_PACKAGE="true"',
            'VERIFY_FULL="true"',
            'VERIFY_TESTS="tests"',
        )

        errors = self.errors()

        self.assertEqual(
            [
                "VERIFY_QUICK (.vibe/project.env): Dieser Befehl prüft nichts (Platzhalter). "
                "Bitte einen echten Test- oder Build-Befehl eintragen."
            ],
            errors,
        )

    def test_placeholder_errors_follow_quick_package_full_order(self):
        self.write_verify_env(
            'VERIFY_QUICK="echo TODO"',
            'VERIFY_PACKAGE="echo TODO"',
            'VERIFY_FULL="echo TODO"',
            'VERIFY_TESTS="tests"',
        )

        errors = self.errors()

        self.assertEqual(
            [
                "VERIFY_QUICK (.vibe/project.env): Dieser Befehl prüft nichts (Platzhalter). "
                "Bitte einen echten Test- oder Build-Befehl eintragen.",
                "VERIFY_PACKAGE (.vibe/project.env): Dieser Befehl prüft nichts (Platzhalter). "
                "Bitte einen echten Test- oder Build-Befehl eintragen.",
                "VERIFY_FULL (.vibe/project.env): Dieser Befehl prüft nichts (Platzhalter). "
                "Bitte einen echten Test- oder Build-Befehl eintragen.",
            ],
            errors,
        )

    def test_only_a_quick_placeholder_also_reports_the_missing_package_check(self):
        self.write_verify_env('VERIFY_QUICK="echo TODO"', 'VERIFY_TESTS="tests"')

        errors = self.errors()

        self.assertIn(
            "VERIFY_QUICK (.vibe/project.env): Dieser Befehl prüft nichts (Platzhalter). "
            "Bitte einen echten Test- oder Build-Befehl eintragen.",
            errors,
        )
        self.assertIn(
            "Paketprüfung fehlt: VERIFY_PACKAGE oder VERIFY_FULL muss in "
            ".vibe/project.env einen echten Prüfbefehl enthalten "
            "(TODO ersetzen).",
            errors,
        )

    def test_placeholder_full_check_english_message(self):
        self.write_verify_env(
            'VERIFY_PACKAGE="true"',
            'VERIFY_FULL="echo TODO"',
            'VERIFY_TESTS="tests"',
        )

        errors = self.errors(language="en")

        self.assertEqual(
            [
                "VERIFY_FULL (.vibe/project.env): This command checks nothing (placeholder). "
                "Enter a real test or build command."
            ],
            errors,
        )

    def test_project_local_temp_files_do_not_dirty_the_tree(self):
        temp = self.project / ".vibe" / "tmp"
        temp.mkdir(parents=True)
        (temp / "next-package.json").write_text("{}\n", encoding="utf-8")

        self.assertEqual(self.errors(), [])
        status = support.git(self.project, "status", "--porcelain").stdout
        self.assertEqual(status, "")


class GateTest(PackageTestCase):
    def setUp(self):
        super().setUp()
        self.base = support.git(self.project, "rev-parse", "HEAD").stdout.strip()

    def create_package(
        self,
        pid="F1",
        commit_prefix=True,
        ticket_done=True,
        ticket_proof=True,
        docs=True,
        review="Verdict: PASS",
        proof_commit=None,
    ):
        """Legt Commits, Doku, Review und die sichtbare TICKET-Datei an."""
        (self.project / "impl.txt").write_text(pid + "\n", encoding="utf-8")
        support.commit_all(
            self.project, (pid + ": Umsetzung") if commit_prefix else "Umsetzung"
        )
        hash_value = support.git(
            self.project, "rev-parse", "--short", "HEAD"
        ).stdout.strip()
        if docs:
            (self.project / "docs" / "features").mkdir(parents=True, exist_ok=True)
            (self.project / "docs" / "features" / (pid + ".md")).write_text(
                "# " + pid + "\n", encoding="utf-8"
            )
        if review is not None:
            (self.project / "docs" / "reviews").mkdir(parents=True, exist_ok=True)
            (self.project / "docs" / "reviews" / (pid + "-review-1.md")).write_text(
                "# Review\n\n" + review + "\n", encoding="utf-8"
            )
        support.commit_all(
            self.project, (pid + ": Nachweis") if commit_prefix else "Nachweis"
        )
        record = support.ticket_record(
            pid, "Testpaket",
            state="done" if ticket_done else "in-progress",
            commit=(proof_commit if proof_commit is not None else hash_value)
            if ticket_proof else "",
            test=("test_" + pid.lower().replace("-", "_"))
            if ticket_proof else "",
        )
        path = self.project / ("TICKET-" + pid + ".json")
        path.write_text(json.dumps(record, ensure_ascii=False, indent=1) + "\n",
                        encoding="utf-8")

    def errors(self, pid="F1"):
        return self.module.gate_errors(str(self.project), pid, self.base)

    def test_complete_package_passes(self):
        self.create_package()

        self.assertEqual(self.errors(), [])

    def test_missing_commit_prefix_is_rejected(self):
        self.create_package(commit_prefix=False)

        errors = self.errors()

        self.assertTrue(any("Präfix" in error for error in errors), errors)

    def test_missing_feature_documentation_is_rejected(self):
        self.create_package(docs=False)

        errors = self.errors()

        self.assertTrue(any("docs/features" in error for error in errors), errors)

    def test_missing_review_is_rejected(self):
        self.create_package(review=None)

        errors = self.errors()

        self.assertTrue(any("Review" in error for error in errors), errors)

    def test_review_without_pass_is_rejected(self):
        self.create_package(review="Verdict: CHANGES REQUIRED")

        errors = self.errors()

        self.assertTrue(any("PASS" in error for error in errors), errors)

    def test_newer_review_without_pass_blocks_an_older_pass(self):
        self.create_package(review="Verdict: PASS")
        (self.project / "docs" / "reviews" / "F1-review-2.md").write_text(
            "# Review\n\nVerdict: CHANGES REQUIRED\n", encoding="utf-8"
        )
        support.commit_all(self.project, "F1: neues Review")

        errors = self.errors()

        self.assertTrue(any("PASS" in error for error in errors), errors)

    def test_newer_pass_after_an_older_failure_is_accepted(self):
        self.create_package(review="Verdict: CHANGES REQUIRED")
        (self.project / "docs" / "reviews" / "F1-review-2.md").write_text(
            "# Review\n\nVerdict: PASS\n", encoding="utf-8"
        )
        support.commit_all(self.project, "F1: Review behoben")

        self.assertEqual(self.errors(), [])

    def test_ticket_without_proof_is_rejected(self):
        self.create_package(ticket_proof=False)

        errors = self.errors()

        self.assertTrue(any("test" in error.lower() or "Nachweis" in error
                            for error in errors), errors)

    def test_ticket_must_be_done(self):
        self.create_package(ticket_done=False)

        errors = self.errors()

        self.assertTrue(any("state" in error for error in errors), errors)

    def test_proof_commit_missing_in_the_repository_is_rejected(self):
        self.create_package(proof_commit="deadbee")

        errors = self.errors()

        self.assertTrue(any("commit" in error.lower() or "Nachweis" in error
                            for error in errors), errors)

    def test_uncommitted_worktree_is_rejected(self):
        self.create_package()
        (self.project / "offen.txt").write_text("x\n", encoding="utf-8")

        errors = self.errors()

        self.assertTrue(any("sauber" in error for error in errors), errors)


class StatusReportTest(PackageTestCase):
    def test_report_distinguishes_open_blocked_and_done(self):
        self.write_store([
            support.ticket_record("F1", "Fertig", state="done",
                                  commit="abcdef1", test="test_f1"),
            support.ticket_record("F2", "Blockiert", state="blocked",
                                  blocked_reason="extern"),
            support.ticket_record("F3", "Offen"),
        ])

        report = self.module.status_report(str(self.project))

        self.assertEqual(report["done"], ["F1"])
        self.assertEqual(report["blocked"], ["F2"])
        self.assertEqual(report["open"], ["F3"])


if __name__ == "__main__":
    unittest.main()
