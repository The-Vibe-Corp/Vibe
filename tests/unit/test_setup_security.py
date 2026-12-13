"""Sicherheits-Schritt: Sandbox-Zustimmung, Schema-Migration und Web-API.

Alle Prüfungen laufen mit temporärem HOME/VIBE/VIBE_DATA und einem eigenen
vibe-web auf einem freien Port. Es gibt keine Netz-, Modell- oder
Paketmanager-Aufrufe und keine echte Sandbox-Ausführung.

Aufruf: python3 -m unittest tests.unit.test_setup_security -v
"""

import hashlib
import http.client
import json
import socket
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from tests.unit import env_support
from tests.unit.test_setup import (
    NO_TOKEN,
    SECRET_PATTERNS,
    USE_TOKEN,
    _free_port,
    _is_iso_timestamp,
    _paths,
    _probes,
    _step,
)

REPO = Path(__file__).resolve().parents[2]
SRC = REPO / "src"
WEB = REPO / "bin" / "vibe-web.py"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from vibe import (  # noqa: E402
    vibe_paths,
    vibe_setup,
)


def _checksum(payload):
    """Unabhängig vom Modul dieselbe kanonische Prüfsumme berechnen."""
    canonical = json.dumps(
        payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False
    ).encode("utf-8")
    return "sha256:" + hashlib.sha256(canonical).hexdigest()


class ConsentFixture(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        (self.root / "home").mkdir()
        self.paths = _paths(self.root)

    def progress_file(self):
        return Path(vibe_setup.progress_path(self.paths))

    def stored(self):
        return json.loads(self.progress_file().read_text(encoding="utf-8"))

    def assert_valid_checksum(self, stored):
        body = {key: value for key, value in stored.items() if key != "checksum"}
        self.assertEqual(_checksum(body), stored["checksum"])

    def assert_no_secrets(self, text):
        for label, pattern in SECRET_PATTERNS:
            with self.subTest(pattern=label):
                self.assertIsNone(pattern.search(text), text)


class ConsentStorageTest(ConsentFixture):
    """Zustimmung wird mit Zeitstempel gespeichert und kann widerrufen werden."""

    def test_sync_writes_schema_two_without_consent(self):
        vibe_setup.update("sync", paths=self.paths, probes=_probes())

        stored = self.stored()
        self.assertEqual(2, stored["schema"])
        self.assertIsNone(stored["sandbox_consent"])
        self.assert_valid_checksum(stored)

    def test_acknowledge_stores_an_iso_timestamp(self):
        vibe_setup.set_sandbox_consent(True, paths=self.paths)

        stored = self.stored()
        self.assertEqual(2, stored["schema"])
        consent = stored["sandbox_consent"]
        self.assertIsInstance(consent, dict)
        self.assertIn("at", consent)
        self.assertTrue(_is_iso_timestamp(consent["at"]), consent)
        self.assert_valid_checksum(stored)

    def test_revoke_clears_the_timestamp_and_keeps_the_checksum_valid(self):
        vibe_setup.set_sandbox_consent(True, paths=self.paths)
        vibe_setup.set_sandbox_consent(False, paths=self.paths)

        stored = self.stored()
        self.assertIsNone(stored["sandbox_consent"])
        self.assert_valid_checksum(stored)

    def test_consent_survives_a_fresh_state_call(self):
        vibe_setup.set_sandbox_consent(True, paths=self.paths)
        before = self.stored()["sandbox_consent"]

        vibe_setup.state(paths=self.paths, probes=_probes())

        self.assertEqual(before, self.stored()["sandbox_consent"])

    def test_default_paths_argument_uses_the_current_paths(self):
        with mock.patch.object(vibe_paths, "current", return_value=self.paths):
            vibe_setup.set_sandbox_consent(True)

        stored = self.stored()
        self.assertTrue(_is_iso_timestamp(stored["sandbox_consent"]["at"]))
        self.assert_valid_checksum(stored)

    def test_progress_file_still_contains_no_secrets(self):
        vibe_setup.set_sandbox_consent(True, paths=self.paths)

        self.assert_no_secrets(self.progress_file().read_text(encoding="utf-8"))


class SchemaOneMigrationTest(ConsentFixture):
    """Eine Schema-1-Datei bleibt mit ihren Schritten lesbar."""

    def write_schema_one(self):
        body = {
            "schema": 1,
            "steps": {
                "security": {
                    "state": "skipped",
                    "updated": "2020-01-01T00:00:00+00:00",
                },
                "project": {
                    "state": "skipped",
                    "updated": "2020-01-01T00:00:00+00:00",
                },
            },
            "opencode_version": "1.2.3",
            "seen": True,
            "updated": "2020-01-01T00:00:00+00:00",
        }
        payload = {**body, "checksum": _checksum(body)}
        self.progress_file().write_text(
            json.dumps(payload, indent=1, ensure_ascii=False, sort_keys=True) + "\n",
            encoding="utf-8",
        )

    def test_schema_one_keeps_known_steps_and_drops_the_removed_project_step(self):
        self.write_schema_one()

        progress = vibe_setup.load_progress(paths=self.paths)

        self.assertFalse(progress["conflict"])
        # GH-341: ``project`` ist kein Schritt mehr; sein alter Zustand wird
        # beim Laden verworfen. Bekannte Schritte bleiben unverändert lesbar.
        # GH-339: Der Vibe-Agent steht als Pflichtschritt an Position 3.
        self.assertEqual({"security"}, set(progress["steps"]))
        self.assertFalse(progress.get("sandbox_consent"))
        result = vibe_setup.state(paths=self.paths, probes=_probes())
        self.assertEqual("skipped", _step(result, "security")["state"])
        self.assertEqual(
            ["systemcheck", "opencode", "vibe_agent", "security", "workspace",
             "finish"],
            [step["id"] for step in result["steps"]],
        )

    def test_sync_upgrades_schema_one_to_two_without_inventing_consent(self):
        self.write_schema_one()

        vibe_setup.update("sync", paths=self.paths, probes=_probes())

        stored = self.stored()
        self.assertEqual(2, stored["schema"])
        self.assertIsNone(stored["sandbox_consent"])
        self.assertIn("security", stored["steps"])
        self.assert_valid_checksum(stored)


class SecurityApiTest(unittest.TestCase):
    """Echtes vibe-web auf eigenem Port, isoliertem VIBE und Token."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        cls.root = Path(cls.tmp.name)
        cls.home = cls.root / "home"
        (cls.home / ".config" / "opencode" / "agents").mkdir(parents=True)
        cls.toolchain = cls.root / "_toolchain"
        cls.toolchain.mkdir()
        cls.runtime = cls.root / "_logs"
        cls.runtime.mkdir()
        cls.data = cls.root / "_data"
        cls.data.mkdir()
        cls.port = _free_port()
        env = env_support.isolated_environ(
            VIBE=str(cls.root),
            VIBE_NO_CONTAINER="1",
            VIBE_UI_PORT=str(cls.port),
            VIBE_INSTALL=str(cls.toolchain),
            VIBE_STATE=str(cls.toolchain),
            VIBE_RUNTIME=str(cls.runtime),
            VIBE_DATA=str(cls.data),
            VIBE_AGENTS_DIR=str(cls.home / ".config" / "opencode" / "agents"),
            VIBE_CONFIG_FILE=str(cls.home / ".config" / "vibe" / "config.json"),
            VIBE_STORAGE_LOCK_DIR=str(cls.root / "locks"),
            HOME=str(cls.home),
            PYTHONDONTWRITEBYTECODE="1",
        )
        cls.log_path = cls.root / "server.log"
        cls.log_file = open(cls.log_path, "w", encoding="utf-8")
        cls.proc = subprocess.Popen(
            [sys.executable, str(WEB)],
            env=env,
            stdout=cls.log_file,
            stderr=subprocess.STDOUT,
            text=True,
        )
        token_file = cls.runtime / "web.token"
        deadline = time.time() + 30
        while time.time() < deadline:
            if token_file.exists():
                try:
                    with socket.create_connection(("127.0.0.1", cls.port), timeout=0.5):
                        break
                except OSError:
                    pass
            if cls.proc.poll() is not None:
                raise AssertionError("vibe-web vorzeitig beendet: " + cls.server_log())
            time.sleep(0.05)
        else:
            raise AssertionError("vibe-web nicht erreichbar: " + cls.server_log())
        cls.token = token_file.read_text(encoding="utf-8").strip()

    @classmethod
    def server_log(cls):
        try:
            return cls.log_path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            return ""

    @classmethod
    def tearDownClass(cls):
        if cls.proc.poll() is None:
            cls.proc.terminate()
            try:
                cls.proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                cls.proc.kill()
                cls.proc.wait()
        cls.log_file.close()
        cls.tmp.cleanup()

    def setUp(self):
        (self.data / "setup.json").unlink(missing_ok=True)

    def request(self, method, path, body=None, token=USE_TOKEN, headers=None):
        if token is USE_TOKEN:
            token = self.token
        final_headers = {"Host": "127.0.0.1:" + str(self.port)}
        if token is not NO_TOKEN:
            final_headers["X-Token"] = token
        data = None
        if body is not None:
            data = json.dumps(body, ensure_ascii=False).encode("utf-8")
            final_headers["Content-Type"] = "application/json"
            final_headers["Origin"] = "http://127.0.0.1:" + str(self.port)
            final_headers["Sec-Fetch-Site"] = "same-origin"
        if headers:
            final_headers.update(headers)
        connection = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        try:
            connection.request(method, path, body=data, headers=final_headers)
            response = connection.getresponse()
            return response.status, response.read().decode("utf-8", "replace")
        finally:
            connection.close()

    def test_get_security_requires_token(self):
        status, body = self.request("GET", "/api/setup/security", token=NO_TOKEN)

        self.assertEqual(403, status, body)
        self.assertEqual("unauthorized", json.loads(body)["error"]["code"])

    def test_post_security_requires_token(self):
        status, body = self.request(
            "POST", "/api/setup/security", {"action": "acknowledge"}, token=NO_TOKEN
        )

        self.assertEqual(403, status, body)
        self.assertEqual("unauthorized", json.loads(body)["error"]["code"])

    def test_get_security_returns_the_contract_shape(self):
        status, body = self.request("GET", "/api/setup/security")

        self.assertEqual(200, status, body)
        data = json.loads(body)
        for key in ("ok", "platform", "consent", "projects"):
            self.assertIn(key, data)
        self.assertIsInstance(data["platform"], dict)
        self.assertTrue({"state", "available"} <= set(data["platform"]))
        self.assertTrue({"given", "at"} <= set(data["consent"]))
        self.assertIsInstance(data["projects"], list)
        for project in data["projects"]:
            self.assertTrue({"name", "path", "sandbox"} <= set(project), project)
            self.assertIsInstance(project["sandbox"], dict)

    def test_acknowledge_then_revoke_round_trip(self):
        status, body = self.request("POST", "/api/setup/security", {"action": "acknowledge"})
        self.assertEqual(200, status, body)

        status, body = self.request("GET", "/api/setup/security")
        self.assertEqual(200, status, body)
        consent = json.loads(body)["consent"]
        self.assertTrue(consent["given"], consent)
        self.assertTrue(_is_iso_timestamp(consent["at"]), consent)

        status, body = self.request("POST", "/api/setup/security", {"action": "revoke"})
        self.assertEqual(200, status, body)
        status, body = self.request("GET", "/api/setup/security")
        self.assertEqual(200, status, body)
        consent = json.loads(body)["consent"]
        self.assertFalse(consent["given"], consent)
        self.assertIsNone(consent["at"], consent)

    def test_post_security_rejects_an_unknown_action_with_a_stable_code(self):
        status, body = self.request("POST", "/api/setup/security", {"action": "gibtsnicht"})

        self.assertEqual(400, status, body)
        error = json.loads(body)["error"]
        self.assertEqual("unknown_action", error["code"])
        self.assertTrue(error["message"])

    def test_post_security_rejects_a_foreign_origin(self):
        status, body = self.request(
            "POST", "/api/setup/security", {"action": "acknowledge"},
            headers={"Origin": "https://example.invalid"},
        )

        self.assertEqual(403, status, body)
        self.assertEqual("forbidden_origin", json.loads(body)["error"]["code"])

    def test_post_security_rejects_a_foreign_host(self):
        status, body = self.request(
            "POST", "/api/setup/security", {"action": "acknowledge"},
            headers={"Host": "example.invalid"},
        )

        self.assertEqual(403, status, body)
        self.assertEqual("forbidden_host", json.loads(body)["error"]["code"])

    def test_acknowledge_writes_no_secrets_to_the_progress_file(self):
        status, body = self.request("POST", "/api/setup/security", {"action": "acknowledge"})
        self.assertEqual(200, status, body)

        target = self.data / "setup.json"
        self.assertTrue(target.exists())
        stored = json.loads(target.read_text(encoding="utf-8"))
        self.assertEqual(2, stored["schema"])
        self.assertTrue(_is_iso_timestamp(stored["sandbox_consent"]["at"]))
        for label, pattern in SECRET_PATTERNS:
            with self.subTest(pattern=label):
                self.assertIsNone(pattern.search(target.read_text(encoding="utf-8")))


if __name__ == "__main__":
    unittest.main()
