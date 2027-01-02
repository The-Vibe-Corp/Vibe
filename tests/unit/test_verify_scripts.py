"""Prüf-Makros: Zustand, Vorlagen, Speichern, Prompt-Bau und KI-Auftrag (GH-272).

Aufruf: python3 -m unittest tests.unit.test_verify_scripts -v
"""
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock
from tests.unit.fixture_support import cleanup_temporary

REPO = Path(__file__).resolve().parents[2]
SRC = REPO / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from vibe import vibe_verify_ai, vibe_verify_scripts  # noqa: E402

ENV_BASE = (
    "# Projekt\n"
    "TYPE=web\n"
    "AGENT=vibe-agent\n"
    'VERIFY_QUICK="npm test"\n'
    'VERIFY_PACKAGE="echo TODO"\n'
    "GITHUB_TOKEN=geheim-4711\n"
    'PACKAGE_ORDER=""\n'
)


class ProjectFixture(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.project = Path(self.tmp.name) / "proj"
        (self.project / ".vibe").mkdir(parents=True)
        self.env_path = self.project / ".vibe" / "project.env"
        self.env_path.write_text(ENV_BASE, encoding="utf-8")

    def tearDown(self):
        cleanup_temporary(self.tmp)


class StatusTest(unittest.TestCase):
    def test_status_distinguishes_missing_todo_and_valid(self):
        self.assertEqual("missing", vibe_verify_scripts.status(""))
        self.assertEqual("missing", vibe_verify_scripts.status("   "))
        self.assertEqual("todo", vibe_verify_scripts.status("echo TODO"))
        # Groß-/Kleinschreibung zählt: die Abschlussschranke prüft exakt "TODO".
        self.assertEqual("valid", vibe_verify_scripts.status("npm run todo:check"))
        self.assertEqual("valid", vibe_verify_scripts.status("pytest -q"))

    def test_validate_rejects_empty_and_todo(self):
        self.assertEqual(
            "Der Prüfbefehl darf nicht leer sein.",
            vibe_verify_scripts.validate(""),
        )
        self.assertEqual(
            "Der Prüfbefehl darf nicht leer sein.",
            vibe_verify_scripts.validate("  "),
        )
        self.assertEqual(
            "Dieser Befehl prüft nichts (Platzhalter). "
            "Bitte einen echten Test- oder Build-Befehl eintragen.",
            vibe_verify_scripts.validate("echo TODO"),
        )
        self.assertIsNone(vibe_verify_scripts.validate("npm run todo:check"))
        self.assertIsNone(vibe_verify_scripts.validate("pytest -q"))

    def test_validate_for_tests_uses_test_wording(self):
        # VERIFY_TESTS nennt Testverzeichnisse/Spezifikationen, keinen Befehl;
        # die Ablehnungsmeldungen sprechen deshalb von der Testangabe.
        self.assertEqual(
            "Die Testangabe darf nicht leer sein.",
            vibe_verify_scripts.validate("", key="tests"),
        )
        self.assertEqual(
            "Die Testangabe darf nicht leer sein.",
            vibe_verify_scripts.validate("  \n ", key="tests"),
        )
        self.assertEqual(
            "Die Testangabe enthält noch einen TODO-Platzhalter.",
            vibe_verify_scripts.validate("tests TODO", key="tests"),
        )
        self.assertIsNone(
            vibe_verify_scripts.validate("tests/unit tests/browser", key="tests"))
        # Die übrigen Stufen behalten ihre Befehlswortlaut-Meldungen.
        for key in ("quick", "package", "full"):
            with self.subTest(key=key):
                self.assertEqual(
                    "Der Prüfbefehl darf nicht leer sein.",
                    vibe_verify_scripts.validate("", key=key),
                )
                self.assertEqual(
                    vibe_verify_scripts.PLACEHOLDER_MESSAGE_DE,
                    vibe_verify_scripts.validate("echo TODO", key=key),
                )

    def test_normalize_for_tests_collapses_whitespace_without_shell_join(self):
        # Alle Whitespace-/Zeilenumbrüche werden zu einzelnen Leerzeichen;
        # anders als bei den Befehlsstufen entsteht kein "&&".
        self.assertEqual(
            "tests/unit tests/browser",
            vibe_verify_scripts.normalize(
                "  tests/unit\n\n  tests/browser  \n", key="tests"),
        )
        self.assertEqual(
            "tests/unit tests/browser",
            vibe_verify_scripts.normalize(
                "tests/unit\t tests/browser", key="tests"),
        )
        self.assertEqual("", vibe_verify_scripts.normalize("\n \n", key="tests"))

    def test_placeholder_detection_is_case_sensitive_and_ignores_empty(self):
        self.assertTrue(vibe_verify_scripts.is_placeholder("echo TODO"))
        self.assertTrue(vibe_verify_scripts.is_placeholder("  echo TODO  "))
        self.assertFalse(vibe_verify_scripts.is_placeholder(""))
        self.assertFalse(vibe_verify_scripts.is_placeholder("   "))
        # Groß-/Kleinschreibung zählt: Nur das exakte "TODO" ist ein Platzhalter;
        # ein No-op wie "true" bleibt ein (aus anderen Gründen) gültiger Befehl.
        self.assertFalse(vibe_verify_scripts.is_placeholder("npm run todo:check"))
        self.assertFalse(vibe_verify_scripts.is_placeholder("true"))
        self.assertFalse(vibe_verify_scripts.is_placeholder("pytest -q"))

    def test_placeholder_keys_follow_script_key_order(self):
        scripts = {"full": "echo TODO", "package": "make", "quick": "echo TODO"}
        self.assertEqual(
            ["quick", "full"],
            vibe_verify_scripts.placeholder_keys(scripts),
        )
        self.assertEqual(
            [],
            vibe_verify_scripts.placeholder_keys(
                {"quick": "npm run todo:check", "package": "", "full": "make"}
            ),
        )
        self.assertEqual([], vibe_verify_scripts.placeholder_keys({}))

    def test_normalize_joins_multiline_values(self):
        self.assertEqual(
            "ruff check . && pytest -q",
            vibe_verify_scripts.normalize("  ruff check .\n\n  pytest -q  \n"),
        )
        self.assertEqual("", vibe_verify_scripts.normalize("\n \n"))
        self.assertEqual(
            "npm ci && npm test",
            vibe_verify_scripts.normalize("npm ci &&\nnpm test"),
        )


class DetectTest(ProjectFixture):
    def test_explicit_type_wins_over_markers(self):
        (self.project / "pyproject.toml").write_text("", encoding="utf-8")
        result = vibe_verify_scripts.detect(self.project)
        self.assertEqual({"type": "web", "marker": None, "source": "env"}, result)

    def test_generic_type_falls_back_to_markers(self):
        self.env_path.write_text("TYPE=generic\n", encoding="utf-8")
        (self.project / "pyproject.toml").write_text("", encoding="utf-8")
        result = vibe_verify_scripts.detect(self.project)
        self.assertEqual("python", result["type"])
        self.assertEqual("pyproject.toml", result["marker"])
        self.assertEqual("marker", result["source"])

    def test_each_marker_family_is_recognized(self):
        cases = {
            "package.json": "web",
            "pom.xml": "java-maven",
            "build.gradle": "java-gradle",
            "go.mod": "go",
            "Cargo.toml": "rust",
            "composer.json": "php",
            "Dockerfile": "docker",
        }
        for marker, expected in cases.items():
            with self.subTest(marker=marker):
                for child in self.project.iterdir():
                    if child.name != ".vibe":
                        if child.is_dir():
                            shutil.rmtree(child)
                        else:
                            child.unlink()
                self.env_path.write_text("TYPE=generic\n", encoding="utf-8")
                (self.project / marker).write_text("", encoding="utf-8")
                self.assertEqual(expected, vibe_verify_scripts.detect(self.project)["type"])

    def test_gradle_project_with_wrapper_stays_java_gradle(self):
        # gradlew liegt in jedem Gradle-Projekt; build.gradle entscheidet.
        self.env_path.write_text("TYPE=generic\n", encoding="utf-8")
        (self.project / "gradlew").write_text("", encoding="utf-8")
        (self.project / "build.gradle").write_text("", encoding="utf-8")
        result = vibe_verify_scripts.detect(self.project)
        self.assertEqual("java-gradle", result["type"])
        self.assertEqual("build.gradle", result["marker"])

    def test_csproj_glob_is_recognized(self):
        self.env_path.write_text("TYPE=generic\n", encoding="utf-8")
        (self.project / "App.csproj").write_text("", encoding="utf-8")
        result = vibe_verify_scripts.detect(self.project)
        self.assertEqual("dotnet", result["type"])
        self.assertEqual("App.csproj", result["marker"])

    def test_unknown_type_without_marker(self):
        self.env_path.write_text("TYPE=generic\n", encoding="utf-8")
        result = vibe_verify_scripts.detect(self.project)
        self.assertEqual({"type": "generic", "marker": None, "source": "unknown"}, result)


class DefaultsTest(unittest.TestCase):
    def test_script_keys_include_tests_as_fourth_key(self):
        # VERIFY_TESTS ist die vierte gespeicherte Prüfkonfiguration.
        self.assertEqual(
            ("quick", "package", "full", "tests"),
            tuple(vibe_verify_scripts.SCRIPT_KEYS),
        )
        self.assertEqual("VERIFY_TESTS", vibe_verify_scripts.ENV_KEYS["tests"])

    def test_known_type_defaults_are_complete_and_layered(self):
        for project_type in ("web", "python", "go", "docker"):
            with self.subTest(project_type=project_type):
                values = vibe_verify_scripts.defaults(project_type)
                self.assertTrue(values["quick"])
                self.assertTrue(values["package"])
                self.assertTrue(values["full"])
                self.assertIn('eval "$VERIFY_QUICK"', values["package"])
                self.assertIn('eval "$VERIFY_PACKAGE"', values["full"])
                # Für Testverzeichnisse gibt es typunabhängig keinen Vorschlag.
                self.assertEqual("", values["tests"])

    def test_unknown_type_has_empty_defaults(self):
        self.assertEqual(
            {"quick": "", "package": "", "full": "", "tests": ""},
            vibe_verify_scripts.defaults("generic"),
        )
        self.assertEqual(
            {"quick": "", "package": "", "full": "", "tests": ""},
            vibe_verify_scripts.defaults("unbekannt"),
        )


class ViewAndSaveTest(ProjectFixture):
    def test_view_warns_while_package_and_full_are_not_valid(self):
        view = vibe_verify_scripts.view(self.project)
        self.assertTrue(view["warning"])
        self.assertFalse(view["package_ok"])
        self.assertFalse(view["tests_ok"])
        self.assertEqual(["package"], view["placeholders"])
        self.assertEqual("valid", view["scripts"]["quick"]["status"])
        self.assertEqual("todo", view["scripts"]["package"]["status"])
        self.assertEqual("missing", view["scripts"]["full"]["status"])
        self.assertEqual("VERIFY_QUICK", view["scripts"]["quick"]["key"])
        self.assertEqual(
            {"key": "VERIFY_TESTS", "value": "", "status": "missing"},
            view["scripts"]["tests"],
        )

    def test_view_lists_placeholders_in_script_key_order(self):
        self.env_path.write_text(
            "TYPE=web\n"
            'VERIFY_QUICK="echo TODO"\n'
            'VERIFY_PACKAGE="npm run build"\n'
            'VERIFY_FULL="echo TODO"\n',
            encoding="utf-8",
        )
        view = vibe_verify_scripts.view(self.project)
        self.assertEqual(["quick", "full"], view["placeholders"])
        self.assertTrue(view["warning"])
        self.assertFalse(view["package_ok"])
        self.assertFalse(view["tests_ok"])

    def test_view_warns_when_full_is_a_placeholder_despite_valid_package(self):
        # Kernfall: Ein gültiges VERIFY_PACKAGE darf einen Full-Platzhalter
        # nicht verdecken.
        self.env_path.write_text(
            "TYPE=web\n"
            'VERIFY_QUICK="npm test"\n'
            'VERIFY_PACKAGE="npm run build"\n'
            'VERIFY_FULL="echo TODO"\n',
            encoding="utf-8",
        )
        view = vibe_verify_scripts.view(self.project)
        self.assertEqual(["full"], view["placeholders"])
        self.assertTrue(view["warning"])
        self.assertFalse(view["package_ok"])
        self.assertFalse(view["tests_ok"])

    def test_saving_valid_package_alone_does_not_clear_the_warning(self):
        # Die Warnung erlischt erst, wenn Paketprüfung UND VERIFY_TESTS
        # gültig sind; ein gültiges Paket allein genügt nicht mehr.
        view = vibe_verify_scripts.save_script(self.project, "package", "npm run build")
        self.assertTrue(view["warning"])
        self.assertTrue(view["package_ok"])
        self.assertFalse(view["tests_ok"])
        self.assertEqual([], view["placeholders"])
        self.assertEqual("valid", view["scripts"]["package"]["status"])

        view = vibe_verify_scripts.save_script(
            self.project, "tests", "tests/unit\ntests/browser")
        self.assertFalse(view["warning"])
        self.assertTrue(view["package_ok"])
        self.assertTrue(view["tests_ok"])
        self.assertEqual([], view["placeholders"])
        self.assertEqual("valid", view["scripts"]["package"]["status"])
        self.assertEqual("valid", view["scripts"]["tests"]["status"])
        self.assertEqual(
            "tests/unit tests/browser", view["scripts"]["tests"]["value"])
        text = self.env_path.read_text(encoding="utf-8")
        self.assertIn("VERIFY_TESTS='tests/unit tests/browser'", text)
        self.assertIn("VERIFY_PACKAGE='npm run build'", text)
        self.assertIn('VERIFY_QUICK="npm test"', text)

    def test_saving_valid_full_alone_waits_for_verify_tests_to_clear_warning(self):
        # Ein gültiger Full-Befehl trägt die Paketprüfung, wenn VERIFY_PACKAGE
        # leer ist; die Warnung bleibt aber stehen, bis VERIFY_TESTS gültig ist.
        self.env_path.write_text("TYPE=web\n", encoding="utf-8")
        view = vibe_verify_scripts.save_script(self.project, "full", "bash scripts/ci.sh")
        self.assertTrue(view["warning"])
        self.assertTrue(view["package_ok"])
        self.assertFalse(view["tests_ok"])
        self.assertEqual([], view["placeholders"])
        self.assertTrue(view["scripts"]["full"]["status"] == "valid")

        view = vibe_verify_scripts.save_script(self.project, "tests", "tests")
        self.assertFalse(view["warning"])
        self.assertTrue(view["package_ok"])
        self.assertTrue(view["tests_ok"])
        self.assertEqual([], view["placeholders"])

    def test_todo_package_still_shadows_full_like_the_gate(self):
        # Die Abschlussschranke nimmt VERIFY_PACKAGE, wenn es nicht leer ist;
        # ein gültiger Full-Wert darf die TODO-Warnung daher nicht verstecken.
        view = vibe_verify_scripts.save_script(self.project, "full", "bash scripts/ci.sh")
        self.assertTrue(view["warning"])
        self.assertFalse(view["package_ok"])
        self.assertEqual(["package"], view["placeholders"])

        # Auch eine gültige VERIFY_TESTS-Angabe versteckt das TODO-Paket nicht.
        view = vibe_verify_scripts.save_script(self.project, "tests", "tests")
        self.assertTrue(view["tests_ok"])
        self.assertTrue(view["warning"])
        self.assertFalse(view["package_ok"])

    def test_package_check_matches_the_gate_fallback(self):
        cases = [
            ({"package": "", "full": ""}, False),
            ({"package": "echo TODO", "full": "make"}, False),
            ({"package": "", "full": "make"}, True),
            ({"package": "make", "full": "echo TODO"}, False),
            ({"package": "npm run todo:check", "full": "echo TODO"}, False),
            # Ein nur aus Leerzeichen bestehendes Paket zählt als nicht
            # gesetzt; der gültige Full-Befehl trägt die Paketprüfung.
            ({"package": " ", "full": "make"}, True),
            ({"package": "npm run todo:check", "full": ""}, True),
        ]
        for scripts, expected in cases:
            with self.subTest(scripts=scripts):
                self.assertEqual(expected, vibe_verify_scripts.package_check(scripts))

    def test_tests_check_requires_a_non_empty_value_without_todo(self):
        cases = [
            ({}, False),
            ({"tests": None}, False),
            ({"tests": ""}, False),
            ({"tests": "   "}, False),
            ({"tests": "tests TODO"}, False),
            ({"tests": "TODO"}, False),
            ({"tests": "tests"}, True),
            ({"tests": "tests/unit tests/browser"}, True),
            # Wie beim Status zählt nur das exakte "TODO".
            ({"tests": "npm run todo:check"}, True),
        ]
        for scripts, expected in cases:
            with self.subTest(scripts=scripts):
                self.assertEqual(expected, vibe_verify_scripts.tests_check(scripts))

    def test_save_tests_keeps_other_lines_comments_and_line_endings(self):
        self.env_path.write_bytes(ENV_BASE.replace("\n", "\r\n").encode("utf-8"))
        vibe_verify_scripts.save_script(
            self.project, "tests", "tests/unit\n  tests/browser\n")
        text = self.env_path.read_bytes().decode("utf-8")
        self.assertIn("# Projekt\r\n", text)
        self.assertIn("TYPE=web\r\n", text)
        self.assertIn("GITHUB_TOKEN=geheim-4711\r\n", text)
        self.assertIn('VERIFY_QUICK="npm test"\r\n', text)
        self.assertIn('VERIFY_PACKAGE="echo TODO"\r\n', text)
        # Leerzeichen-getrennt, kein Shell-"&&", CRLF bleibt erhalten.
        self.assertIn("VERIFY_TESTS='tests/unit tests/browser'\r\n", text)
        self.assertNotIn("&&", text.split("VERIFY_TESTS=")[1].splitlines()[0])
        self.assertNotIn("\n", text.replace("\r\n", ""))
        scripts = vibe_verify_scripts.read_scripts(self.project)
        self.assertEqual(
            {"quick", "package", "full", "tests"}, set(scripts))
        self.assertEqual("tests/unit tests/browser", scripts["tests"])

    def test_save_tests_rejects_empty_and_todo_without_writing(self):
        before = self.env_path.read_bytes()
        cases = [
            ("", "Die Testangabe darf nicht leer sein."),
            ("   \n", "Die Testangabe darf nicht leer sein."),
            ("tests TODO", "Die Testangabe enthält noch einen TODO-Platzhalter."),
        ]
        for value, message in cases:
            with self.subTest(value=value):
                with self.assertRaises(ValueError) as caught:
                    vibe_verify_scripts.save_script(self.project, "tests", value)
                self.assertEqual(message, str(caught.exception))
                self.assertEqual(before, self.env_path.read_bytes())

    def test_save_keeps_other_lines_comments_and_line_endings(self):
        self.env_path.write_bytes(ENV_BASE.replace("\n", "\r\n").encode("utf-8"))
        vibe_verify_scripts.save_script(self.project, "full", "flake8\npytest -q")
        text = self.env_path.read_bytes().decode("utf-8")
        self.assertIn("# Projekt\r\n", text)
        self.assertIn("TYPE=web\r\n", text)
        self.assertIn("GITHUB_TOKEN=geheim-4711\r\n", text)
        self.assertIn('VERIFY_QUICK="npm test"\r\n', text)
        self.assertIn("VERIFY_FULL='flake8 && pytest -q'\r\n", text)
        self.assertNotIn("\n", text.replace("\r\n", ""))

    def test_quotes_round_trip_through_project_env(self):
        value = 'eval "$VERIFY_QUICK" && python3 -c \'print(1)\''
        vibe_verify_scripts.save_script(self.project, "package", value)
        self.assertEqual(value, vibe_verify_scripts.read_scripts(self.project)["package"])
        text = self.env_path.read_text(encoding="utf-8")
        self.assertIn("VERIFY_PACKAGE='eval \"$VERIFY_QUICK\"", text)
        self.assertIn("'\\''print(1)'\\''", text)

    def test_invalid_save_changes_nothing(self):
        before = self.env_path.read_bytes()
        for value in ("", "   ", "echo TODO"):
            with self.subTest(value=value):
                with self.assertRaises(ValueError):
                    vibe_verify_scripts.save_script(self.project, "package", value)
                self.assertEqual(before, self.env_path.read_bytes())

    def test_unknown_key_is_rejected(self):
        with self.assertRaises(ValueError):
            vibe_verify_scripts.save_script(self.project, "other", "true")

    def test_missing_project_env_is_rejected(self):
        self.env_path.unlink()
        with self.assertRaises(ValueError) as caught:
            vibe_verify_scripts.save_script(self.project, "quick", "true")
        self.assertIn("Nicht für vibe vorbereitet", str(caught.exception))


class PromptTest(ProjectFixture):
    def test_prompt_contains_context_and_never_secrets(self):
        prompt = vibe_verify_scripts.build_prompt(
            self.project, "package", "Docker-Image bauen und Smoke-Test ausführen"
        )
        self.assertIn("proj", prompt)
        self.assertIn(str(self.project.resolve()), prompt)
        self.assertIn("Erkannter Projekttyp: web", prompt)
        self.assertIn("VERIFY_PACKAGE", prompt)
        self.assertIn("VERIFY_QUICK: npm test", prompt)
        self.assertIn("VERIFY_FULL: nicht gesetzt", prompt)
        self.assertIn("VERIFY_TESTS: nicht gesetzt", prompt)
        self.assertIn("Docker-Image bauen und Smoke-Test ausführen", prompt)
        self.assertIn("eval \"$VERIFY_QUICK\"", prompt)
        self.assertIn("Projektwurzelverzeichnis", prompt)
        self.assertNotIn("geheim-4711", prompt)
        self.assertNotIn("GITHUB_TOKEN", prompt)

    def test_prompt_for_tests_asks_for_test_directories_not_a_shell_command(self):
        prompt = vibe_verify_scripts.build_prompt(
            self.project, "tests", "Unit- und Browser-Tests eintragen"
        )
        self.assertIn("proj", prompt)
        self.assertIn(str(self.project.resolve()), prompt)
        self.assertIn("Erkannter Projekttyp: web", prompt)
        self.assertIn("Zielschlüssel: VERIFY_TESTS", prompt)
        self.assertIn("VERIFY_QUICK: npm test", prompt)
        self.assertIn("Unit- und Browser-Tests eintragen", prompt)
        # Gefragt sind durch Leerzeichen getrennte Testverzeichnisse/Specs,
        # nicht ein auszuführender Shell-Befehl.
        self.assertIn("Testverzeichnisse", prompt)
        self.assertIn("Leerzeichen", prompt)
        self.assertNotIn("Gib ausschließlich den fertigen Shell-Befehl", prompt)
        self.assertNotIn("geheim-4711", prompt)
        self.assertNotIn("GITHUB_TOKEN", prompt)

    def test_unknown_key_is_rejected(self):
        with self.assertRaises(ValueError):
            vibe_verify_scripts.build_prompt(self.project, "other", "text")


class ExtractTest(unittest.TestCase):
    def test_fenced_block_wins(self):
        text = "Erklärung\n```bash\nnpm ci && npm test\n```\nEnde"
        self.assertEqual("npm ci && npm test", vibe_verify_scripts.extract_script(text))

    def test_last_line_and_shell_prefix(self):
        self.assertEqual("pytest -q", vibe_verify_scripts.extract_script("Hinweis\n$ pytest -q\n"))

    def test_ansi_is_removed(self):
        self.assertEqual(
            "make test", vibe_verify_scripts.extract_script("\x1b[32mmake test\x1b[0m")
        )

    def test_empty_input(self):
        self.assertEqual("", vibe_verify_scripts.extract_script(""))
        self.assertEqual("", vibe_verify_scripts.extract_script("  \n"))


class FakeProcess:
    """Ersatz für subprocess.Popen mit steuerbarem communicate()."""

    def __init__(self, output="", code=0, timeout_first=False, block=False):
        self.output = output
        self.code = code
        self.returncode = None
        self.pid = None
        self.terminated = False
        self.timeout_first = timeout_first
        self.release = threading.Event()
        if not block:
            self.release.set()

    def communicate(self, timeout=None):
        if self.timeout_first:
            self.timeout_first = False
            raise subprocess.TimeoutExpired("opencode", timeout)
        if not self.release.wait(timeout):
            raise subprocess.TimeoutExpired("opencode", timeout)
        if self.returncode is None:
            self.returncode = self.code
        return self.output, None

    def terminate(self):
        self.terminated = True
        self.returncode = -15
        self.release.set()

    def kill(self):
        self.terminate()


def wait_state(job, expected, timeout=3):
    deadline = time.time() + timeout
    while time.time() < deadline:
        current = vibe_verify_ai.status(job)["state"]
        if current == expected:
            return current
        time.sleep(0.01)
    return vibe_verify_ai.status(job)["state"]


class AiJobTest(ProjectFixture):
    def setUp(self):
        super().setUp()
        patcher = mock.patch.object(
            vibe_verify_ai.vibe_agents, "vibe_agent_name", return_value="vibe-agent"
        )
        patcher.start()
        self.addCleanup(patcher.stop)
        model = mock.patch.object(
            vibe_verify_ai.vibe_agents,
            "vibe_agent_status",
            return_value={"name": "vibe-agent", "model": "provider/model"},
        )
        model.start()
        self.addCleanup(model.stop)

    def start(self, proc, captured=None, timeout=120):
        def fake_popen(argv, **kwargs):
            if captured is not None:
                captured.append((argv, kwargs))
            return proc

        return vibe_verify_ai.start(
            self.project, "quick", "Tests ausführen", timeout=timeout, popen=fake_popen
        )

    def test_done_extracts_the_command(self):
        captured = []
        job = self.start(FakeProcess(output="Vorschlag:\n```\nnpm test -- --run\n```\n"), captured)
        self.assertEqual("done", wait_state(job, "done"))
        self.assertEqual("npm test -- --run", vibe_verify_ai.status(job)["script"])
        argv, kwargs = captured[0]
        self.assertEqual("opencode", argv[0])
        self.assertIn("run", argv)
        self.assertIn("--standalone", argv)
        self.assertIn("--agent", argv)
        self.assertIn("vibe-agent", argv)
        self.assertIn("--model", argv)
        self.assertIn("provider/model", argv)
        self.assertEqual(str(self.project), kwargs["cwd"])

    def test_error_exit_is_reported(self):
        job = self.start(FakeProcess(output="kaputt", code=2))
        self.assertEqual("error", wait_state(job, "error"))
        self.assertIn("Exit 2", vibe_verify_ai.status(job)["message"])

    def test_timeout_is_reported_and_stops_the_process(self):
        proc = FakeProcess(output="", timeout_first=True)
        job = self.start(proc, timeout=1)
        self.assertEqual("error", wait_state(job, "error"))
        self.assertTrue(proc.terminated)
        self.assertIn("Zeitüberschreitung", vibe_verify_ai.status(job)["message"])

    def test_cancel_stops_a_running_job(self):
        proc = FakeProcess(output="", block=True)
        job = self.start(proc, timeout=30)
        self.assertEqual("running", vibe_verify_ai.status(job)["state"])
        result = vibe_verify_ai.cancel(job)
        self.assertEqual("cancelled", result["state"])
        self.assertTrue(proc.terminated)

    def test_empty_answer_is_an_error(self):
        job = self.start(FakeProcess(output="   \n"))
        self.assertEqual("error", wait_state(job, "error"))
        self.assertIn("keinen Befehl", vibe_verify_ai.status(job)["message"])

    def test_unknown_job_is_an_error(self):
        self.assertEqual("error", vibe_verify_ai.status("vs_unbekannt")["state"])
        self.assertEqual("error", vibe_verify_ai.cancel("vs_unbekannt")["state"])

    def test_missing_vibe_agent_is_rejected(self):
        with mock.patch.object(vibe_verify_ai.vibe_agents, "vibe_agent_name", return_value=""):
            with self.assertRaises(ValueError):
                vibe_verify_ai.start(self.project, "quick", "text", popen=lambda *a, **k: None)


if __name__ == "__main__":
    unittest.main()
