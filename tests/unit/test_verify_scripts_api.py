"""Web-API der Prüf-Makros: Anzeigen, Speichern, Ablehnen und KI-Zustand (GH-272).

Aufruf: python3 -m unittest tests.unit.test_verify_scripts_api -v
"""
import http.client
import json
import os
import socket
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from tests.unit.fixture_support import cleanup_temporary

REPO = Path(__file__).resolve().parents[2]
WEB = REPO / "bin" / "vibe-web.py"
VERIFY_SH = REPO / "scripts" / "verify.sh"
PROJECT = "proj"

ENV_TEXT = (
    "# Projekt\n"
    "TYPE=web\n"
    "AGENT=vibe-agent\n"
    'VERIFY_QUICK="npm test"\n'
    'VERIFY_PACKAGE="echo TODO"\n'
)


def free_port():
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


class VerifyScriptsApiTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.root = Path(cls.tmp.name)
        cls.ws = cls.root / "ws"
        cls.project = cls.ws / PROJECT
        (cls.project / ".vibe").mkdir(parents=True)
        (cls.project / ".vibe" / "project.env").write_text(ENV_TEXT, encoding="utf-8")
        (cls.project / ".vibe" / "tickets.json").write_text(
            '{"version": 1, "tickets": []}\n', encoding="utf-8")
        cls.home = cls.root / "home"
        cls.agents = cls.home / ".config" / "opencode" / "agents"
        cls.agents.mkdir(parents=True)
        (cls.agents / "vibe-agent.md").write_text(
            "---\ndescription: vibe\nmodel: provider/model\n---\nVibe\n", encoding="utf-8")
        cls.state = cls.root / "state"
        cls.state.mkdir()
        cls.logs = cls.ws / "_logs"
        cls.logs.mkdir()
        cls.port = free_port()
        env = os.environ.copy()
        for key in list(env):
            if key.startswith("VIBE") or key.startswith("SANDBOX"):
                env.pop(key, None)
        env.update({
            "VIBE": str(cls.ws),
            "VIBE_NO_CONTAINER": "1",
            "VIBE_STATE": str(cls.state),
            "VIBE_RUNTIME": str(cls.logs),
            "VIBE_AGENTS_DIR": str(cls.agents),
            "VIBE_UI_PORT": str(cls.port),
            "HOME": str(cls.home),
            "NO_PROXY": "127.0.0.1,localhost",
            "PYTHONDONTWRITEBYTECODE": "1",
        })
        cls.proc = subprocess.Popen(
            [sys.executable, str(WEB)], env=env,
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        token_file = cls.logs / "web.token"
        deadline = time.time() + 30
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
        (self.project / ".vibe" / "project.env").write_text(ENV_TEXT, encoding="utf-8")

    def request(self, method, path, body=None):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=30)
        try:
            headers = {"Host": f"127.0.0.1:{self.port}", "X-Token": self.token}
            payload = None
            if body is not None:
                payload = json.dumps(body).encode("utf-8")
                headers["Content-Type"] = "application/json"
            conn.request(method, path, body=payload, headers=headers)
            response = conn.getresponse()
            data = response.read().decode("utf-8")
            return response.status, json.loads(data) if data else {}
        finally:
            conn.close()

    def post(self, body):
        return self.request("POST", "/api/verify-scripts", body)

    def env_text(self):
        return (self.project / ".vibe" / "project.env").read_text(encoding="utf-8")

    def test_project_view_contains_verify_scripts(self):
        status, body = self.request("GET", "/api/project?name=" + PROJECT)
        self.assertEqual(200, status, body)
        scripts = body["verify_scripts"]
        self.assertEqual("web", scripts["detected_type"])
        self.assertEqual("valid", scripts["scripts"]["quick"]["status"])
        self.assertEqual("todo", scripts["scripts"]["package"]["status"])
        self.assertEqual(
            {"key": "VERIFY_TESTS", "value": "", "status": "missing"},
            scripts["scripts"]["tests"],
        )
        self.assertFalse(scripts["tests_ok"])
        self.assertEqual(["package"], scripts["placeholders"])
        self.assertTrue(scripts["warning"])
        self.assertTrue(scripts["defaults"]["package"])
        self.assertEqual("", scripts["defaults"]["tests"])

    def test_save_valid_package_does_not_clear_warning_until_tests_are_saved(self):
        status, body = self.post({
            "name": PROJECT, "action": "save", "script": "package",
            "value": "npm run build\nnpm run smoke",
        })
        self.assertEqual(200, status, body)
        self.assertTrue(body["ok"])
        # Paket gültig, VERIFY_TESTS aber noch fehlt: Die Warnung bleibt.
        self.assertTrue(body["verify_scripts"]["warning"])
        self.assertTrue(body["verify_scripts"]["package_ok"])
        self.assertFalse(body["verify_scripts"]["tests_ok"])
        self.assertEqual([], body["verify_scripts"]["placeholders"])
        text = self.env_text()
        self.assertIn("VERIFY_PACKAGE='npm run build && npm run smoke'", text)
        self.assertIn('VERIFY_QUICK="npm test"', text)
        self.assertIn("# Projekt", text)

        status, body = self.post({
            "name": PROJECT, "action": "save", "script": "tests",
            "value": "tests/unit\ntests/browser",
        })
        self.assertEqual(200, status, body)
        self.assertTrue(body["ok"])
        self.assertFalse(body["verify_scripts"]["warning"])
        self.assertTrue(body["verify_scripts"]["package_ok"])
        self.assertTrue(body["verify_scripts"]["tests_ok"])
        self.assertEqual([], body["verify_scripts"]["placeholders"])
        self.assertEqual(
            "tests/unit tests/browser",
            body["verify_scripts"]["scripts"]["tests"]["value"],
        )
        text = self.env_text()
        self.assertIn("VERIFY_TESTS='tests/unit tests/browser'", text)
        self.assertIn("VERIFY_PACKAGE='npm run build && npm run smoke'", text)
        self.assertIn('VERIFY_QUICK="npm test"', text)
        self.assertIn("# Projekt", text)

    def test_saving_tests_rejects_empty_and_todo_without_writing(self):
        before = self.env_text()
        cases = [
            ("", "Die Testangabe darf nicht leer sein."),
            ("   ", "Die Testangabe darf nicht leer sein."),
            ("tests TODO", "Die Testangabe enthält noch einen TODO-Platzhalter."),
        ]
        for value, message in cases:
            with self.subTest(value=value):
                status, body = self.post({
                    "name": PROJECT, "action": "save", "script": "tests",
                    "value": value,
                })
                self.assertEqual(400, status, body)
                self.assertFalse(body["ok"])
                self.assertEqual(message, body.get("message"))
                self.assertEqual(before, self.env_text())

    def test_saving_tests_via_api_makes_verify_full_run_the_configured_tests(self):
        """Ende-zu-Ende: Ohne VERIFY_TESTS endet ``verify.sh full`` mit
        Exit 6; nach dem Speichern über die API (der UI-Weg) läuft das
        konfigurierte Testmodul und der Lauf endet mit Exit 0."""
        tests_dir = self.project / "tests"
        tests_dir.mkdir(parents=True, exist_ok=True)
        (tests_dir / "test_tiny.py").write_text(
            "import unittest\n\n\n"
            "class TinyTest(unittest.TestCase):\n"
            "    def test_summe(self):\n"
            "        self.assertEqual(1 + 1, 2)\n",
            encoding="utf-8",
        )
        env = os.environ.copy()
        for key in list(env):
            if key.startswith("VIBE") or key.startswith("SANDBOX"):
                env.pop(key, None)
        env.update({
            "HOME": str(self.home),
            "PYTHONDONTWRITEBYTECODE": "1",
        })

        def run_full():
            return subprocess.run(
                ["bash", str(VERIFY_SH), "full", "--project", str(self.project)],
                cwd=str(REPO), capture_output=True, text=True, timeout=120,
                env=env,
            )

        before = run_full()
        self.assertEqual(6, before.returncode, before.stdout + before.stderr)
        self.assertIn("VERIFY_TESTS", before.stdout + before.stderr)

        status, body = self.post({
            "name": PROJECT, "action": "save", "script": "tests",
            "value": "tests",
        })
        self.assertEqual(200, status, body)
        self.assertTrue(body["ok"])
        self.assertTrue(body["verify_scripts"]["tests_ok"])
        self.assertIn("VERIFY_TESTS='tests'", self.env_text())

        after = run_full()
        self.assertEqual(0, after.returncode, after.stdout + after.stderr)
        self.assertRegex(after.stdout, r"(?m)^VERIFY_RESULT: .*\btests=1\b")
        self.assertIn("OK: Prüfung 'full'", after.stdout)

    def test_empty_and_todo_are_rejected_without_writing(self):
        before = self.env_text()
        cases = (
            ("", "Der Prüfbefehl darf nicht leer sein."),
            ("   ", "Der Prüfbefehl darf nicht leer sein."),
            (
                "bash build.sh # TODO ersetzen",
                "Dieser Befehl prüft nichts (Platzhalter). "
                "Bitte einen echten Test- oder Build-Befehl eintragen.",
            ),
        )
        for value, expected_message in cases:
            with self.subTest(value=value):
                status, body = self.post({
                    "name": PROJECT, "action": "save", "script": "package", "value": value,
                })
                self.assertEqual(400, status, body)
                self.assertFalse(body["ok"])
                self.assertEqual(expected_message, body["message"])
                self.assertEqual(before, self.env_text())

    def test_unknown_action_is_rejected(self):
        status, body = self.post({"name": PROJECT, "action": "run-everything"})
        self.assertEqual(400, status, body)
        self.assertFalse(body["ok"])

    def test_unknown_project_is_rejected(self):
        status, body = self.post({
            "name": "gibt-es-nicht", "action": "save", "script": "quick", "value": "true",
        })
        self.assertEqual(400, status, body)
        self.assertFalse(body["ok"])

    def test_saving_never_executes_the_script(self):
        marker = self.project / "executed-marker"
        status, body = self.post({
            "name": PROJECT, "action": "save", "script": "quick",
            "value": "touch executed-marker",
        })
        self.assertEqual(200, status, body)
        self.assertFalse(marker.exists(), "Speichern hat den Prüfbefehl ausgeführt")

    def test_ai_start_without_vibe_agent_reports_an_error(self):
        status, body = self.post({
            "name": PROJECT, "action": "ai_start", "script": "package", "text": "build it",
        })
        self.assertEqual(400, status, body)
        self.assertFalse(body["ok"])
        self.assertIn("Vibe-Agent", body["message"])

    def test_ai_status_and_cancel_handle_unknown_jobs(self):
        for action in ("ai_status", "ai_cancel"):
            with self.subTest(action=action):
                status, body = self.post({"name": PROJECT, "action": action, "job": "vs_unbekannt"})
                self.assertEqual(200, status, body)
                self.assertEqual("error", body["ai"]["state"])
        status, body = self.post({"name": PROJECT, "action": "ai_status"})
        self.assertEqual(400, status, body)


if __name__ == "__main__":
    unittest.main()
