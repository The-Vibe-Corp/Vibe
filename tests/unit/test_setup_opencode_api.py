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
    # GH-419: zustandsbehafteter Store als Zeilen
    # <integrationID>|<credentialID>|<label> in $VIBE_FAKE_OC_BIN. Das
    # Geheimnis wird aus dem stdin-JSON nie gespeichert oder ausgegeben;
    # die Feldnamen werden einzeln herausgesucht. "import" ohne --help
    # liest das JSON von stdin, "--help" meldet die belegte Fundstelle.
    STORE="${VIBE_FAKE_OC_BIN:-.}/opencode.store.tsv"
    if [ "$2" = "import" ]; then
      case " $* " in
        *" --help "*)
          printf 'import credentials exported by auth export\\n'
          exit 0 ;;
      esac
      data=$(cat)
      printf 'import\\n' >> "${VIBE_FAKE_OC_BIN:-.}/opencode.import.log"
      integ=$(printf '%s' "$data" | sed -n 's/.*"integrationID"[[:space:]]*:[[:space:]]*"\\([^"]*\\)".*/\\1/p' | head -n 1)
      cred=$(printf '%s' "$data" | sed -n 's/.*"id"[[:space:]]*:[[:space:]]*"\\([^"]*\\)".*/\\1/p' | head -n 1)
      label=$(printf '%s' "$data" | sed -n 's/.*"label"[[:space:]]*:[[:space:]]*"\\([^"]*\\)".*/\\1/p' | head -n 1)
      if [ -n "$integ" ] && [ -n "$cred" ] && ! grep -q "^$integ|$cred|" "$STORE" 2>/dev/null; then
        printf '%s|%s|%s\\n' "$integ" "$cred" "${label:-vibe}" >> "$STORE"
      fi
      printf 'imported\\n'
      exit 0
    fi
    if [ "$2" = "logout" ]; then
      if [ -f "$STORE" ]; then
        grep -v "^$4|$5|" "$STORE" > "$STORE.tmp" || true
        mv "$STORE.tmp" "$STORE"
      fi
      printf 'removed\\n'
      exit 0
    fi
    if [ ! -s "$STORE" ]; then
      printf '[]\\n'
      exit 0
    fi
    awk -F'|' 'BEGIN { printf "[" } { printf "%s{\\"id\\":\\"%s\\",\\"name\\":\\"%s\\",\\"connections\\":[{\\"type\\":\\"credential\\",\\"id\\":\\"%s\\",\\"label\\":\\"%s\\",\\"method\\":\\"key\\"}]}", (NR > 1 ? "," : ""), $1, $1, $2, $3 } END { print "]" }' "$STORE"
    exit 0 ;;
  models)
    printf 'opencode/free-test\\n'
    exit 0 ;;
  run)
    # Marker files steer the fake run outcome per test: an auth rejection
    # (401) or an offline network failure instead of the default OK.
    if [ -f "$VIBE_FAKE_OC_BIN/opencode.run-auth-error" ]; then
      printf '401 Unauthorized: api key rejected\\n' >&2
      exit 1
    fi
    if [ -f "$VIBE_FAKE_OC_BIN/opencode.run-network-error" ]; then
      printf 'network connection failed: offline\\n' >&2
      exit 1
    fi
    printf 'OK\\n'
    exit 0 ;;
esac
printf 'unerwarteter Aufruf: %s\\n' "$*" >&2
exit 2
"""

# Die npm-Attrappe protokolliert ihre Argumente in ``npm.argv.log``. Liegt
# der Marker ``npm.fail`` daneben, scheitert der globale Lauf mit EACCES auf
# /usr/local (Exit 13); nur ein Lauf mit ``--prefix`` (nutzerlokale Variante)
# erzeugt dann das Programm. Der Marker ``npm.fail-empty`` lässt den
# globalen Lauf stattdessen stumm mit Exit 13 enden (keine Ausgabe). Ohne
# Marker verhält sich die Attrappe wie bisher: Erfolg und Programm im PATH.
# Das Programm landet in der Attrappe immer im PATH-Verzeichnis, damit die
# Probe es findet.
FAKE_NPM = """#!/usr/bin/env bash
printf '%s\\n' "$*" >> "$VIBE_FAKE_OC_BIN/npm.argv.log"
if [ -f "$VIBE_FAKE_OC_BIN/npm.fail-empty" ]; then
  for arg in "$@"; do
    if [ "$arg" = "--prefix" ]; then
      cp "$VIBE_FAKE_OC_TEMPLATE" "$VIBE_FAKE_OC_BIN/opencode"
      chmod 755 "$VIBE_FAKE_OC_BIN/opencode"
      printf 'added 1 package (prefix)\\n'
      exit 0
    fi
  done
  exit 13
fi
if [ -f "$VIBE_FAKE_OC_BIN/npm.fail" ]; then
  for arg in "$@"; do
    if [ "$arg" = "--prefix" ]; then
      cp "$VIBE_FAKE_OC_TEMPLATE" "$VIBE_FAKE_OC_BIN/opencode"
      chmod 755 "$VIBE_FAKE_OC_BIN/opencode"
      printf 'added 1 package (prefix)\\n'
      exit 0
    fi
  done
  printf "npm error code EACCES\\n" >&2
  printf "npm error syscall mkdir\\n" >&2
  printf "npm error path /usr/local/lib/node_modules/@opencode/cli\\n" >&2
  printf "npm error errno -13\\n" >&2
  printf "npm error EACCES: permission denied, mkdir '/usr/local/lib/node_modules/@opencode/cli'\\n" >&2
  exit 13
fi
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
        (self.fakebin / "npm.fail").unlink(missing_ok=True)
        (self.fakebin / "npm.fail-empty").unlink(missing_ok=True)
        (self.fakebin / "npm.argv.log").unlink(missing_ok=True)
        (self.fakebin / "opencode.run-auth-error").unlink(missing_ok=True)
        (self.fakebin / "opencode.run-network-error").unlink(missing_ok=True)
        (self.fakebin / "opencode.store.tsv").unlink(missing_ok=True)
        (self.fakebin / "opencode.import.log").unlink(missing_ok=True)
        (self.data / "setup.json").unlink(missing_ok=True)
        (self.toolchain / "keys.json").unlink(missing_ok=True)
        (self.toolchain / "teams.json").unlink(missing_ok=True)
        (self.toolchain / "key_check.json").unlink(missing_ok=True)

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

    def post_action(self, body):
        """POST an OpenCode action and return ``(status, raw body)``."""
        return self.request("POST", "/api/setup/opencode", body)

    def check_key(self, consent=True):
        """Run the key check and return ``(status, parsed answer)``."""
        status, body = self.post_action(
            {"action": "check_key", "consent": consent}
        )
        return status, json.loads(body), body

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
        Attrappenkatalog. Aktion: Schlüssel speichern, GET (noch ``pending``),
        ``check_key`` mit Zustimmung, dann GET. Erwartung: die POST-Antworten
        sind schlank (``refresh: true``, kein ``state``, keine Modellliste,
        kein Geheimnis); vor der Prüfung zeigt das GET Zustand D mit
        ``pending``-Datensatz, danach Zustand F ("ready"),
        ``model.selected`` leer und die Modellliste im Payload.
        Fehlerfall: der frühere Blocker E ("model_missing"), ein voller
        GET-Zustand in der Schreibantwort oder ein „Connected“ vor der
        Prüfung.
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
        # GH-419: add_key registriert den Schlüssel im OpenCode-Store und
        # meldet das Ergebnis; ein Fehlschlag wäre hier sichtbar statt
        # still "Verbunden" zu zeigen.
        self.assertEqual({"ok": True}, {"ok": answer.get("sync", {}).get("ok")},
                         "add_key meldet kein erfolgreiches sync: " + body)
        self.assertNotIn("state", answer)
        self.assertNotIn("models", answer)
        self.assertNotIn(FAKE_SECRET, body)

        pending = self.get_state()
        self.assertEqual(
            "D", pending["state"], json.dumps(pending, ensure_ascii=False)
        )
        self.assertFalse(pending["access"]["connected"])
        self.assertEqual(
            "pending", pending["access"]["check"]["result"], pending["access"]
        )

        status, check_answer, check_body = self.check_key()
        self.assertEqual(200, status, check_body)
        self.assertEqual("check_key", check_answer["action"])
        self.assertIs(True, check_answer.get("refresh"))
        self.assertNotIn("state", check_answer)
        self.assertEqual("ok", check_answer["check"]["result"], check_body)
        self.assertNotIn(FAKE_SECRET, check_body)

        data = self.get_state()
        self.assertEqual("F", data["state"], json.dumps(data, ensure_ascii=False))
        self.assertEqual("ready", data["state_code"])
        self.assertEqual("", data["model"]["selected"])
        self.assertNotEqual("model_missing", data["state_code"])
        self.assertIn(
            "opencode/free-test", [row["id"] for row in data["models"]]
        )

    def test_check_key_without_consent_is_rejected(self):
        """Vorbedingung: OpenCode bereit und ein Schlüssel gespeichert.

        Aktion: ``check_key`` ohne Zustimmung. Erwartung: 400 mit
        ``consent_required`` und kein ``ok``-Datensatz; das folgende GET
        bleibt beim ``pending``-Stand (D), statt einen Lauf auszulösen.
        """
        self.make_ready()
        status, body = self.post_action(
            {"action": "add_key", "provider": "opencode", "secret": FAKE_SECRET}
        )
        self.assertEqual(200, status, body)

        status, body = self.post_action({"action": "check_key"})
        self.assertEqual(400, status, body)
        self.assertEqual("consent_required", self.error(body)["code"])

        data = self.get_state()
        self.assertEqual("D", data["state"], json.dumps(data, ensure_ascii=False))
        self.assertEqual("pending", data["access"]["check"]["result"])

    def test_rejected_key_never_shows_connected_over_http(self):
        """Ein vom Anbieter abgelehnter Schlüssel ergibt kein „Connected“.

        Vorbedingung: OpenCode-Attrappe meldet im ``run``-Lauf 401.
        Aktion: ``add_key``, ``check_key`` mit Zustimmung, GET. Erwartung:
        die Prüfung antwortet ``rejected`` (schlank, ohne Secret) und das
        GET zeigt Zustand D mit ``access.connected`` falsch und dem
        ``rejected``-Datensatz. Fehlerfall: Das alte Verhalten „Key
        saved“ → „Connected“/F trotz Ablehnung.
        """
        (self.fakebin / "opencode.run-auth-error").write_text(
            "auth-error\n", encoding="utf-8"
        )
        self.make_ready()
        status, body = self.post_action(
            {"action": "add_key", "provider": "opencode", "secret": FAKE_SECRET}
        )
        self.assertEqual(200, status, body)

        status, answer, raw = self.check_key()
        self.assertEqual(200, status, raw)
        self.assertIs(True, answer.get("refresh"))
        self.assertNotIn("state", answer)
        self.assertEqual("rejected", answer["check"]["result"], raw)
        self.assertNotIn(FAKE_SECRET, raw)

        data = self.get_state()
        self.assertEqual("D", data["state"], json.dumps(data, ensure_ascii=False))
        self.assertFalse(data["access"]["connected"])
        self.assertEqual("rejected", data["access"]["check"]["result"])
        self.assertNotIn(FAKE_SECRET, json.dumps(data, ensure_ascii=False))

    def test_unchecked_key_stays_not_checked_over_http(self):
        """Offline-Fall: kein Urteil, Status bleibt „nicht geprüft“ (D).

        Vorbedingung: OpenCode-Attrappe meldet im ``run``-Lauf einen
        Netzwerkfehler. Aktion wie im Ablehnungsfall. Erwartung: Die
        Prüfung antwortet ``unchecked``, das GET zeigt D ohne Verbindung;
        weder „Connected“ noch eine Ablehnung wird behauptet.
        """
        (self.fakebin / "opencode.run-network-error").write_text(
            "network-error\n", encoding="utf-8"
        )
        self.make_ready()
        status, body = self.post_action(
            {"action": "add_key", "provider": "opencode", "secret": FAKE_SECRET}
        )
        self.assertEqual(200, status, body)

        status, answer, raw = self.check_key()
        self.assertEqual(200, status, raw)
        self.assertEqual("unchecked", answer["check"]["result"], raw)
        self.assertNotIn(FAKE_SECRET, raw)

        data = self.get_state()
        self.assertEqual("D", data["state"], json.dumps(data, ensure_ascii=False))
        self.assertFalse(data["access"]["connected"])
        self.assertEqual("unchecked", data["access"]["check"]["result"])
        self.assertNotIn(FAKE_SECRET, json.dumps(data, ensure_ascii=False))

    def test_provider_guide_card_reflects_the_key_check_over_http(self):
        """Die Anbieter-Karte übernimmt den Prüfstand über ``/api/guides``.

        Vorbedingung je Fall: OpenCode-Attrappe bereit; der ``run``-Lauf
        endet mit OK, 401 oder Netzwerkfehler. Aktion: Schlüssel speichern,
        ``check_key`` mit Zustimmung, dann GET der Anbieter-Karte.
        Erwartung: ``ok`` bleibt ``done``/``provider_connected``;
        ``rejected`` wird ``blocked``/``provider_key_rejected`` (Schritt
        nicht erledigt); ``unchecked`` bleibt ``open`` /
        ``provider_key_unchecked`` („nicht geprüft“). Fehlerfall: Die
        Web-Verdrahtung reicht den Prüfstand nicht an die Karte weiter und
        ein abgelehnter Schlüssel zählt als erledigt oder verbunden.
        """
        scenarios = (
            ("ok", None, "done", "provider_connected"),
            ("rejected", "opencode.run-auth-error",
             "blocked", "provider_key_rejected"),
            ("unchecked", "opencode.run-network-error",
             "open", "provider_key_unchecked"),
        )
        for label, marker, state, code in scenarios:
            with self.subTest(result=label):
                for name in ("opencode.run-auth-error",
                             "opencode.run-network-error"):
                    (self.fakebin / name).unlink(missing_ok=True)
                (self.toolchain / "keys.json").unlink(missing_ok=True)
                (self.toolchain / "key_check.json").unlink(missing_ok=True)
                if marker:
                    (self.fakebin / marker).write_text(
                        marker + "\n", encoding="utf-8"
                    )
                self.make_ready()
                status, body = self.post_action(
                    {"action": "add_key", "provider": "opencode",
                     "secret": FAKE_SECRET}
                )
                self.assertEqual(200, status, body)

                status, answer, raw = self.check_key()
                self.assertEqual(200, status, raw)
                self.assertEqual(label, answer["check"]["result"], raw)

                status, body = self.request(
                    "GET", "/api/guides?guide=provider&lang=de"
                )
                self.assertEqual(200, status, body)
                guides = json.loads(body)["guides"]
                self.assertEqual(1, len(guides), body)
                self.assertEqual("provider", guides[0]["id"], body)
                self.assertEqual(
                    {"state": state, "code": code, "params": {}},
                    guides[0]["return_state"],
                    body,
                )
                self.assertNotIn(FAKE_SECRET, body)

    def test_select_model_answers_without_state_and_the_get_keeps_the_model(self):
        """Vorbedingung: OpenCode bereit, Anbieter über den Tresor verbunden.

        Aktion: ``add_key``, ``check_key`` (Prüfung muss ``ok`` sein, damit
        der Anbieter als verbunden zählt), dann ``select_model``, dann GET.
        Erwartung: die Modellwahl antwortet schlank (``refresh: true``, kein
        ``state``, keine Modellliste) und meldet die geschriebenen
        Rollenagenten; erst das folgende GET zeigt das gewählte Modell.
        Fehlerfall: auch die Modellwahl liefert den vollständigen
        GET-Zustand, das GET kennt die Wahl nicht, oder die Modellwahl ist
        vor bestandener Schlüsselprüfung schon nutzbar.
        """
        self.make_ready()
        status, body = self.request(
            "POST", "/api/setup/opencode",
            {"action": "add_key", "provider": "opencode", "secret": FAKE_SECRET},
        )
        self.assertEqual(200, status, body)

        status, check_answer, check_body = self.check_key()
        self.assertEqual(200, status, check_body)
        self.assertEqual("ok", check_answer["check"]["result"], check_body)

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
        self.assertIn("tester", answer.get("updated") or [])
        self.assertIn("reviewer", answer.get("updated") or [])
        self.assertIn(
            "deviating_agents", answer,
            "Die Antwort muss abweichende Agenten gesondert unter "
            "``deviating_agents`` melden: " + repr(sorted(answer)),
        )
        self.assertIsInstance(answer["deviating_agents"], list)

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

    def test_failed_install_is_an_error_with_cause_and_original_output(self):
        """Vorbedingung: npm-Attrappe scheitert global mit EACCES (Exit 13).

        Aktion: ``install`` mit Zustimmung, dann GET. Erwartung: kein
        Erfolg (HTTP >= 400, ``ok: false``) mit dem stabilen Code
        ``install_failed``; die Antwort nennt die verständliche Ursache
        (Schreibrechte auf /usr/local), den Exit-Code und die
        Originalausgabe nicht leer; das folgende GET bleibt in Zustand A,
        weil OpenCode nicht installiert ist. Fehlerfall: „Installation
        abgeschlossen“ trotz Exit != 0 oder eine leere Originalmeldung.
        Die rohe Attrappen-Ausgabe enthält die menschlichen Worte
        „Schreibrecht“/„write permission“ bewusst nicht, sodass ihr
        Auftreten in der Antwort eine echte Übersetzung beweist.
        """
        (self.fakebin / "npm.fail").write_text("fail\n", encoding="utf-8")

        status, body = self.request(
            "POST", "/api/setup/opencode",
            {"action": "install", "consent": True},
        )

        self.assertGreaterEqual(status, 400, body)
        payload = json.loads(body)
        self.assertFalse(payload["ok"], body)
        self.assertEqual("install_failed", self.error(body)["code"], body)
        self.assertRegex(
            body, r"(?i)schreibrecht|schreibzugriff|write permission|cannot write")
        self.assertIn("/usr/local", body)
        self.assertIn("EACCES", body)
        self.assertIn("/usr/local/lib/node_modules", body)
        self.assertIn("13", body)
        self.assertFalse((self.fakebin / "opencode").exists(),
                         "Trotz gescheiterter Installation liegt ein Programm da")

        after = self.get_state()
        self.assertEqual("A", after["state"], json.dumps(after, ensure_ascii=False))
        self.assertFalse(after["opencode"]["installed"])

    def test_failed_install_with_empty_output_still_returns_original_text(self):
        """Vorbedingung: npm-Attrappe scheitert stumm mit Exit 13.

        Aktion: ``install`` mit Zustimmung, dann GET. Erwartung: die
        Fehlerantwort ist ``install_failed`` und trägt in ``output``
        eine nicht leere Originalmeldung mit dem Exit-Code, obwohl der
        Installer keine Ausgabe erzeugt hat; das folgende GET bleibt in
        Zustand A. Fehlerfall: fehlendes oder leeres ``output`` und
        damit eine leere „Original message“.
        """
        (self.fakebin / "npm.fail-empty").write_text("fail\n", encoding="utf-8")

        status, body = self.request(
            "POST", "/api/setup/opencode",
            {"action": "install", "consent": True},
        )

        self.assertGreaterEqual(status, 400, body)
        payload = json.loads(body)
        self.assertFalse(payload["ok"], body)
        self.assertEqual("install_failed", self.error(body)["code"], body)
        output = payload.get("output") or ""
        self.assertTrue(output.strip(),
                        "Die Originalmeldung fehlt in der Fehlerantwort: " + body)
        self.assertIn("13", output)

        after = self.get_state()
        self.assertEqual("A", after["state"], json.dumps(after, ensure_ascii=False))
        self.assertFalse(after["opencode"]["installed"])

    def test_local_install_variant_uses_the_user_prefix_and_installs(self):
        """Vorbedingung: global scheitert npm mit EACCES, lokal gelingt es.

        Aktion: ``install_local`` mit Zustimmung, dann GET. Erwartung: die
        Attrappe wird mit ``--prefix`` auf exakt das expandierte
        Nutzerverzeichnis (``$HOME/.local`` des Servers) aufgerufen und
        der Zustand wechselt von A nach D (installiert, Zugang fehlt
        weiterhin). Fehlerfall: die lokale Variante läuft ohne
        ``--prefix`` oder installiert nicht.
        """
        (self.fakebin / "npm.fail").write_text("fail\n", encoding="utf-8")

        status, body = self.request(
            "POST", "/api/setup/opencode",
            {"action": "install_local", "consent": True},
        )
        self.assertEqual(200, status, body)
        self.assertTrue(json.loads(body)["ok"], body)
        self.assertTrue((self.fakebin / "opencode").exists(),
                        "Die lokale Attrappen-Installation fehlt")

        argv_log = (self.fakebin / "npm.argv.log").read_text(encoding="utf-8")
        self.assertIn("--prefix", argv_log, argv_log)
        # Nicht die letzte Zeile ist maßgeblich: Nach einer frischen
        # Installation probt B3 den Prefix noch einmal ("npm config get
        # prefix"). Gesucht wird daher in allen Zeilen diejenige, die
        # "--prefix" trägt — der lokale Installaufruf.
        prefixed_calls = [
            line.split() for line in argv_log.strip().splitlines()
            if "--prefix" in line.split()
        ]
        self.assertTrue(prefixed_calls, argv_log)
        call = prefixed_calls[-1]
        prefix = call[call.index("--prefix") + 1]
        self.assertEqual(str(self.home / ".local"), prefix,
                         "Kein expandiertes Nutzerverzeichnis als prefix: "
                         + repr(prefix) + " in " + argv_log)

        after = self.get_state()
        self.assertEqual("D", after["state"], json.dumps(after, ensure_ascii=False))
        self.assertTrue(after["opencode"]["installed"])
        self.assertEqual(FAKE_VERSION, after["opencode"]["version"])

    def test_pinned_version_installs_global_and_local_with_the_tested_spec(self):
        """Vorbedingung: OpenCode fehlt, npm-Attrappe im PATH.

        Aktion: ``install`` mit ``version="2.1.4"`` (die getestete Version),
        danach ``install_local`` mit derselben Version. Erwartung: beide
        Läufe protokollieren die gepinnte Spezifikation
        ``@opencode/cli@2.1.4``; der lokale Lauf trägt zusätzlich
        ``--prefix`` auf das expandierte ``$HOME/.local`` und läuft auch,
        obwohl nach dem globalen Lauf bereits ein Programm im PATH liegt
        (der Downgrade-Pfad darf nicht als „bereits installiert“ enden).
        Fehlerfall: die Version wird ignoriert, die lokale Variante pinnt
        nicht oder der zweite Lauf startet npm gar nicht.
        """
        status, body = self.request(
            "POST", "/api/setup/opencode",
            {"action": "install", "consent": True, "version": "2.1.4"},
        )
        self.assertEqual(200, status, body)
        self.assertTrue(json.loads(body)["ok"], body)
        self.assertTrue((self.fakebin / "opencode").exists(), body)

        status, body = self.request(
            "POST", "/api/setup/opencode",
            {"action": "install_local", "consent": True, "version": "2.1.4"},
        )
        self.assertEqual(200, status, body)
        self.assertTrue(json.loads(body)["ok"], body)

        argv_log = (self.fakebin / "npm.argv.log").read_text(encoding="utf-8")
        lines = [line.split() for line in argv_log.strip().splitlines()]
        pinned = [line for line in lines if "@opencode/cli@2.1.4" in line]
        self.assertGreaterEqual(
            len(pinned), 2,
            "Globale und lokale gepinnte Installation fehlen: " + argv_log)
        prefixed = [line for line in pinned if "--prefix" in line]
        self.assertTrue(
            prefixed,
            "Kein gepinnter Lauf mit --prefix (lokal): " + argv_log)
        local_call = prefixed[-1]
        self.assertEqual(
            str(self.home / ".local"),
            local_call[local_call.index("--prefix") + 1], argv_log)

    def test_local_install_flag_reflects_the_binary_location(self):
        """Vorbedingung: Server-HOME und PATH-Attrappe wie im übrigen Fall.

        Aktion/Erwartung in drei Dateilagen, jeweils per GET geprüft:
        (1) Binary nur unter ``<HOME>/.local/bin`` → ``local_install`` ist
        ``true`` (die UI-Aktion „getestete Version installieren“ muss
        dann lokal installieren); (2) Binary nur in der PATH-Attrappe →
        ``false``; (3) kein Binary → ``false`` bei Zustand A. Die
        übrigen Payload-Felder (``tested_version`` u. a.) bleiben
        unverändert. Fehlerfall: die UI kennt den Installationsort nicht
        und pinnt die getestete Version wirkungslos global.
        """
        local_bin = self.home / ".local" / "bin" / "opencode"
        local_bin.parent.mkdir(parents=True, exist_ok=True)
        _write_fake(local_bin, self.template.read_text(encoding="utf-8"))

        def cleanup_local():
            local_bin.unlink(missing_ok=True)

        self.addCleanup(cleanup_local)
        data = self.get_state()
        self.assertTrue(data["opencode"]["installed"], json.dumps(data))
        self.assertIs(True, data["opencode"].get("local_install"))
        self.assertEqual("2.1.4", data["opencode"]["tested_version"])

        # Ort wechseln: PATH-Attrappe statt lokaler Datei.
        cleanup_local()
        self.make_ready()
        data = self.get_state()
        self.assertTrue(data["opencode"]["installed"], json.dumps(data))
        self.assertIs(False, data["opencode"].get("local_install"))
        self.assertEqual("2.1.4", data["opencode"]["tested_version"])

        # Kein Binary an irgendeinem Ort.
        (self.fakebin / "opencode").unlink(missing_ok=True)
        data = self.get_state()
        self.assertEqual("A", data["state"], json.dumps(data, ensure_ascii=False))
        self.assertFalse(data["opencode"]["installed"])
        self.assertIs(False, data["opencode"].get("local_install"))

    def test_invalid_version_is_rejected_before_any_installer_run(self):
        """Vorbedingung: OpenCode fehlt, npm-Attrappe im PATH.

        Aktion: ``install`` und ``install_local`` mit je einer fehlerhaften
        ``version`` (u. a. ``latest``, Injektion, ``v``-Präfix).
        Erwartung: HTTP 400 mit Code ``invalid_version``, npm läuft nicht
        (kein argv-Log) und es entsteht kein Programm; das folgende GET
        bleibt in Zustand A. Fehlerfall: die Angabe erreicht die
        npm-Spezifikation ungeprüft oder wird still ignoriert.
        """
        for action_name in ("install", "install_local"):
            for version in ("latest", "v2.1.4", "2.1.4; rm -rf /",
                            "2.1.4 --prefix /tmp/evil"):
                with self.subTest(action=action_name, version=version):
                    status, body = self.request(
                        "POST", "/api/setup/opencode",
                        {"action": action_name, "consent": True,
                         "version": version},
                    )
                    self.assertEqual(400, status, body)
                    self.assertEqual(
                        "invalid_version", self.error(body)["code"], body)
                    self.assertFalse(
                        (self.fakebin / "npm.argv.log").exists(),
                        "npm lief trotz ungültiger Version: " + body)
                    self.assertFalse(
                        (self.fakebin / "opencode").exists(),
                        "Trotz abgelehnter Version liegt ein Programm da")

        after = self.get_state()
        self.assertEqual("A", after["state"], json.dumps(after, ensure_ascii=False))
        self.assertFalse(after["opencode"]["installed"])


if __name__ == "__main__":
    unittest.main()
