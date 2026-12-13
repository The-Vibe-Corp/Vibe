"""ON-2 OpenCode-Schritt: HTTP-API gegen einen isolierten vibe-web-Prozess.

Aufruf: python3 -m unittest tests.unit.test_setup_opencode_api -v

Der Server läuft auf einem freien Port mit temporärem VIBE/HOME/STATE/DATA,
einem eigenen ``opencode``- und ``npm``-Attrappenverzeichnis im PATH und
einem künstlichen Tresorschlüssel. Es gibt keine echten Modell- oder
Netzaufrufe; der ``run``-Zweig der Attrappe wird in diesen Fällen nie
ausgelöst.
"""

import base64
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

from tests.unit import env_support

REPO = Path(__file__).resolve().parents[2]
WEB = REPO / "bin" / "vibe-web.py"

NO_TOKEN = object()
USE_TOKEN = object()

# Zusammengesetzt, damit diese Testdatei selbst kein Geheimnis trägt.
FAKE_SECRET = "ghp_" + "ABCDEFGHIJ" + "KLMNOPQRST" + "UVWXYZabcd"
VAULT_KEY = base64.b64encode(b"a" * 32).decode("ascii")
FAKE_VERSION = "9.8.7"

# Die Attrappe erscheint erst nach dem (attrappenhaften) npm-Lauf im PATH.
# Vorher findet ``which`` kein opencode und die Probe meldet korrekt 'missing'.
FAKE_OPENCODE = """#!/usr/bin/env bash
case "$1" in
  --version)
    printf 'opencode v9.8.7\\n'
    exit 0 ;;
  auth)
    # Leere Anmeldeliste: nach der Installation soll Zustand D folgen.
    printf '[]\\n'
    exit 0 ;;
  models)
    printf 'opencode/free-test\\n'
    exit 0 ;;
  run)
    printf 'OK\\n'
    exit 0 ;;
esac
printf 'unerwarteter Aufruf: %s\\n' "$*" >&2
exit 2
"""

FAKE_NPM = """#!/usr/bin/env bash
cp "$VIBE_FAKE_OC_TEMPLATE" "$VIBE_FAKE_OC_BIN/opencode"
chmod 755 "$VIBE_FAKE_OC_BIN/opencode"
printf 'added 1 package\\n'
exit 0
"""


def _free_port():
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def _write_fake(path, body):
    path.write_text(body, encoding="utf-8")
    path.chmod(0o755)
    return path


class OpencodeApiTest(unittest.TestCase):
    """Echtes vibe-web auf eigenem Port mit Attrappen-Binaries."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        cls.root = Path(cls.tmp.name)
        cls.home = cls.root / "home"
        (cls.home / ".config" / "opencode" / "agents").mkdir(parents=True)
        # GH-315: deterministischer models.dev-Cache im temporären HOME. Damit
        # ist ``access.catalog`` auch über die echte HTTP-API prüfbar, ohne
        # OpenCode, Modell- oder Netzaufruf.
        cache_dir = cls.home / ".cache" / "opencode"
        cache_dir.mkdir(parents=True, exist_ok=True)
        (cache_dir / "models.json").write_text(
            json.dumps({
                "opencode": {"name": "OpenCode"},
                "anthropic": {"name": "Anthropic"},
                "openai": {"name": "OpenAI"},
                "opencode-go": {"name": "OpenCode Go"},
            }, ensure_ascii=False),
            encoding="utf-8",
        )
        cls.toolchain = cls.root / "_toolchain"
        cls.toolchain.mkdir()
        cls.runtime = cls.root / "_logs"
        cls.runtime.mkdir()
        cls.data = cls.root / "_data"
        cls.data.mkdir()
        cls.fakebin = cls.root / "_bin"
        cls.fakebin.mkdir()
        cls.template = cls.root / "opencode.template"
        _write_fake(cls.template, FAKE_OPENCODE)
        _write_fake(cls.fakebin / "npm", FAKE_NPM)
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
            VIBE_KEYS_VAULT_KEY=VAULT_KEY,
            VIBE_FAKE_OC_TEMPLATE=str(cls.template),
            VIBE_FAKE_OC_BIN=str(cls.fakebin),
            HOME=str(cls.home),
            # Nur die Attrappen und Systemwerkzeuge: der Runner hat ein
            # echtes opencode in ~/.local/bin, das sonst angerufen würde.
            PATH=str(cls.fakebin) + os.pathsep + "/usr/bin:/bin",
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
        # Jeder Fall beginnt ohne opencode, ohne Fortschritt und ohne Tresor.
        (self.fakebin / "opencode").unlink(missing_ok=True)
        (self.data / "setup.json").unlink(missing_ok=True)
        (self.toolchain / "keys.json").unlink(missing_ok=True)
        (self.toolchain / "teams.json").unlink(missing_ok=True)

    def make_ready(self):
        """Simuliert den Effekt des npm-Attrappenlaufs ohne Netzwerk."""
        _write_fake(self.fakebin / "opencode", self.template.read_text(encoding="utf-8"))

    def request(self, method, path, body=None, token=USE_TOKEN):
        if token is USE_TOKEN:
            token = self.token
        data = (
            json.dumps(body, ensure_ascii=False).encode("utf-8")
            if body is not None else None
        )
        headers = {"Host": "127.0.0.1:" + str(self.port)}
        if token is not NO_TOKEN:
            headers["X-Token"] = token
        if data is not None:
            headers["Content-Type"] = "application/json"
            headers["Origin"] = "http://127.0.0.1:" + str(self.port)
            headers["Sec-Fetch-Site"] = "same-origin"
        connection = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        try:
            connection.request(method, path, body=data, headers=headers)
            response = connection.getresponse()
            return response.status, response.read().decode("utf-8", "replace")
        finally:
            connection.close()

    def get_state(self):
        status, body = self.request("GET", "/api/setup/opencode")
        self.assertEqual(200, status, body)
        return json.loads(body)

    def error(self, body):
        return json.loads(body)["error"]

    def test_get_opencode_requires_token(self):
        """Vorbedingung: kein Token. Erwartung: 403 mit stabilem Code."""
        status, body = self.request(
            "GET", "/api/setup/opencode", token=NO_TOKEN
        )

        self.assertEqual(403, status, body)
        self.assertEqual("unauthorized", self.error(body)["code"])

    def test_post_opencode_requires_token(self):
        """Vorbedingung: schreibende Anfrage ohne Token."""
        status, body = self.request(
            "POST", "/api/setup/opencode",
            {"action": "test_auth"}, token=NO_TOKEN,
        )

        self.assertEqual(403, status, body)
        self.assertEqual("unauthorized", self.error(body)["code"])

    def test_get_reports_missing_opencode_before_install(self):
        """Vorbedingung: kein opencode im PATH. Erwartung: Zustand A."""
        data = self.get_state()

        self.assertTrue(data["ok"])
        self.assertEqual("A", data["state"])
        self.assertEqual("opencode_missing", data["state_code"])
        self.assertFalse(data["opencode"]["installed"])
        self.assertNotIn(FAKE_SECRET, json.dumps(data, ensure_ascii=False))

    def test_install_without_consent_is_rejected(self):
        """Vorbedingung: ``install`` ohne Zustimmung. Erwartung: 400."""
        status, body = self.request(
            "POST", "/api/setup/opencode", {"action": "install"}
        )

        self.assertEqual(400, status, body)
        self.assertEqual("consent_required", self.error(body)["code"])
        self.assertFalse((self.fakebin / "opencode").exists(),
                         "Ohne Zustimmung wurde installiert")

    def test_test_request_without_consent_is_rejected(self):
        """Vorbedingung: Testanfrage ohne Zustimmung. Erwartung: 400."""
        status, body = self.request(
            "POST", "/api/setup/opencode", {"action": "test_request"}
        )

        self.assertEqual(400, status, body)
        self.assertEqual("consent_required", self.error(body)["code"])

    def test_invalid_provider_is_rejected(self):
        """Vorbedingung: unbekannter Anbieter bei ``add_key``."""
        status, body = self.request(
            "POST", "/api/setup/opencode",
            {"action": "add_key", "provider": "unknown-provider-xyz",
             "secret": FAKE_SECRET},
        )

        self.assertEqual(400, status, body)
        self.assertEqual("invalid_provider", self.error(body)["code"])
        self.assertNotIn(FAKE_SECRET, body)

    def test_connected_provider_without_model_is_ready_and_lists_models(self):
        """GH-339: Nach dem Schlüssel ist der Schritt ohne Modellwahl bereit.

        Vorbedingung: OpenCode-Attrappe bereit, noch kein Zugang, Modelle im
        Attrappenkatalog. Aktion: Schlüssel speichern, dann GET. Erwartung:
        die POST-Antwort ist schlank (``refresh: true``, kein ``state``, keine
        Modellliste, kein Geheimnis); das folgende GET zeigt Zustand F
        ("ready"), ``model.selected`` leer und die Modellliste im Payload.
        Fehlerfall: der frühere Blocker E ("model_missing") oder ein voller
        GET-Zustand in der Schreibantwort.
        """
        self.make_ready()
        status, body = self.request(
            "POST", "/api/setup/opencode",
            {"action": "add_key", "provider": "opencode", "secret": FAKE_SECRET},
        )
        self.assertEqual(200, status, body)

        answer = json.loads(body)
        self.assertTrue(answer["ok"], body)
        self.assertEqual("add_key", answer["action"])
        self.assertIs(True, answer.get("refresh"),
                      "Die Antwort muss den Nachladeauftrag tragen")
        self.assertNotIn("state", answer)
        self.assertNotIn("models", answer)
        self.assertNotIn(FAKE_SECRET, body)

        data = self.get_state()
        self.assertEqual("F", data["state"], json.dumps(data, ensure_ascii=False))
        self.assertEqual("ready", data["state_code"])
        self.assertEqual("", data["model"]["selected"])
        self.assertNotEqual("model_missing", data["state_code"])
        self.assertIn(
            "opencode/free-test", [row["id"] for row in data["models"]]
        )

    def test_select_model_answers_without_state_and_the_get_keeps_the_model(self):
        """Vorbedingung: OpenCode bereit, Anbieter über den Tresor verbunden.

        Aktion: ``add_key``, dann ``select_model``, dann GET. Erwartung: die
        Modellwahl antwortet schlank (``refresh: true``, kein ``state``, keine
        Modellliste) und meldet die geschriebenen Rollenagenten; erst das
        folgende GET zeigt das gewählte Modell. Fehlerfall: auch die
        Modellwahl liefert den vollständigen GET-Zustand oder das GET kennt die
        Wahl nicht.
        """
        self.make_ready()
        status, body = self.request(
            "POST", "/api/setup/opencode",
            {"action": "add_key", "provider": "opencode", "secret": FAKE_SECRET},
        )
        self.assertEqual(200, status, body)

        status, body = self.request(
            "POST", "/api/setup/opencode",
            {"action": "select_model", "model": "opencode/free-test"},
        )
        self.assertEqual(200, status, body)

        answer = json.loads(body)
        self.assertEqual("select_model", answer["action"])
        self.assertIs(True, answer.get("refresh"),
                      "Die Antwort muss den Nachladeauftrag tragen")
        self.assertNotIn("state", answer)
        self.assertNotIn("models", answer)
        self.assertIn("coder", answer.get("updated") or [])
        self.assertIn("reviewer", answer.get("updated") or [])

        data = self.get_state()
        self.assertEqual("F", data["state"], json.dumps(data, ensure_ascii=False))
        self.assertEqual("opencode/free-test", data["model"]["selected"])

    def test_invalid_model_is_rejected(self):
        """Vorbedingung: Modell nicht im Live-Katalog und Anbieter unbekannt."""
        status, body = self.request(
            "POST", "/api/setup/opencode",
            {"action": "select_model", "model": "unknown-provider-xyz/model"},
        )

        self.assertEqual(400, status, body)
        self.assertIn(
            self.error(body)["code"], ("invalid_model", "model_not_usable"), body
        )

    def test_get_never_contains_the_secret(self):
        """Vorbedingung: Geheimnis nur im POST-Body von ``add_key``.

        Aktion: GET vor und nach dem Speichern des Schlüssels. Erwartung:
        das Geheimnis erscheint in keiner Antwort — auch nicht in
        ``original``, im Tresor oder in Fehlermeldungen.
        """
        self.make_ready()
        first = self.get_state()
        self.assertNotIn(FAKE_SECRET, json.dumps(first, ensure_ascii=False))

        status, body = self.request(
            "POST", "/api/setup/opencode",
            {"action": "add_key", "provider": "opencode", "secret": FAKE_SECRET},
        )
        self.assertEqual(200, status, body)
        second = self.get_state()
        self.assertNotIn(FAKE_SECRET, json.dumps(second, ensure_ascii=False))
        self.assertNotIn(FAKE_SECRET, (self.toolchain / "keys.json").read_text(
            encoding="utf-8"))

    def test_add_key_selects_the_new_vault_entry(self):
        """Vorbedingung: OpenCode bereit, Tresorschlüssel vorhanden."""
        self.make_ready()
        status, _body = self.request(
            "POST", "/api/setup/opencode",
            {"action": "add_key", "provider": "opencode", "secret": FAKE_SECRET},
        )

        self.assertEqual(200, status, str(status))
        data = self.get_state()
        self.assertEqual("opencode", data["vault"]["selected"]["name"])
        self.assertEqual("vault", data["access"]["source"])

    def test_get_exposes_catalog_and_add_key_accepts_a_catalog_provider(self):
        """Vorbedingung: models.dev-Cache im temporären HOME, OpenCode bereit.

        Aktion: GET, ``add_key`` für ``anthropic``, erneutes GET. Erwartung:
        der Katalog enthält ``anthropic`` mit Quellkennung ``opencode``; die
        Aktion ist erfolgreich und kein Geheimnis erscheint in beiden GETs.
        Fehlerfall: ``invalid_provider`` oder ein Secret in der Antwort.
        """
        self.make_ready()
        first = self.get_state()
        catalog = first["access"]["catalog"]

        self.assertEqual("opencode", first["access"]["catalog_source"])
        self.assertIn("anthropic", {row["id"] for row in catalog})
        self.assertNotIn(
            "anthropic", {row["id"] for row in first["access"]["providers"]}
        )
        self.assertNotIn(FAKE_SECRET, json.dumps(first, ensure_ascii=False))

        status, body = self.request(
            "POST", "/api/setup/opencode",
            {"action": "add_key", "provider": "anthropic", "secret": FAKE_SECRET},
        )
        self.assertEqual(200, status, body)
        self.assertNotIn(FAKE_SECRET, body)

        second = self.get_state()
        self.assertEqual("anthropic", second["vault"]["selected"]["name"])
        self.assertNotIn(FAKE_SECRET, json.dumps(second, ensure_ascii=False))

    def test_fake_npm_install_moves_the_following_get_to_state_d(self):
        """Vorbedingung: OpenCode fehlt, npm-Attrappe im PATH.

        Aktion: GET, ``install`` mit Zustimmung, erneutes GET. Erwartung:
        die Attrappe erzeugt das Programm und der Zustand wechselt ohne
        Neuladen von A nach D (Zugang fehlt). Fehlerfall: Installationsbefehl
        ohne Zustimmung oder kein Zustandswechsel.
        """
        before = self.get_state()
        self.assertEqual("A", before["state"])

        status, body = self.request(
            "POST", "/api/setup/opencode",
            {"action": "install", "consent": True},
        )
        self.assertEqual(200, status, body)
        self.assertTrue(json.loads(body)["ok"], body)
        self.assertTrue((self.fakebin / "opencode").exists(),
                        "Die npm-Attrappe hat kein opencode erzeugt")

        after = self.get_state()
        self.assertEqual("D", after["state"], json.dumps(after, ensure_ascii=False))
        self.assertEqual(FAKE_VERSION, after["opencode"]["version"])
        self.assertTrue(after["opencode"]["installed"])
        self.assertNotIn(FAKE_SECRET, json.dumps(after, ensure_ascii=False))


if __name__ == "__main__":
    unittest.main()
