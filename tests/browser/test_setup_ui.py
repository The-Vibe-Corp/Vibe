"""ON-1 Erststart-Assistent: Browserabnahme der Route ``#/setup``.

Der Test startet eine isolierte vibe-web-Instanz mit eigenem Port, temporärem
``VIBE`` und einer opencode-Attrappe (HTTP + ausführbares ``opencode`` im PATH).
Es werden keine echten Modelle oder MCP-Werkzeuge aufgerufen.

Aufruf: python3 -m unittest tests.browser.test_setup_ui -v
"""

import base64
import http.client
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

_BROWSERS = os.environ.get("PLAYWRIGHT_BROWSERS_PATH")
if not _BROWSERS:
    _DEFAULT = Path.home() / ".cache" / "ms-playwright"
    if _DEFAULT.is_dir():
        os.environ["PLAYWRIGHT_BROWSERS_PATH"] = str(_DEFAULT)

from playwright.sync_api import sync_playwright  # noqa: E402

REPO = Path(__file__).resolve().parents[2]
WEB = REPO / "bin" / "vibe-web.py"

# GH-339: fünf Pflichtschritte (seit GH-339 mit dem Vibe-Agenten) plus der
# Abschlussschritt.
STEP_IDS = ("systemcheck", "opencode", "vibe_agent", "security", "workspace",
            "finish")
# Die Standard-Attrappe meldet eine beliebige Version; jede installierte
# Version gilt als ok (es gibt keine geprüfte oder gepinnte Version mehr).
# Abweichende und unbekannte Versionen setzen die Fälle über
# ``VIBE_FAKE_OPENCODE_VERSION_FILE``.
FAKE_VERSION = "2.1.4"
ARBITRARY_VERSION = "2.6.0"
# Dauerhinweis während der npm-Installation (nur im Busy-Zustand sichtbar).
INSTALL_DURATION_DE_RE = r"(?i)1\s*[–-]\s*3\s*Minuten"
INSTALL_DURATION_EN_RE = r"(?i)1\s*[–-]\s*3\s*minutes"

# Die Attrappe ist ab Startup im PATH, liefert aber nur dann eine Version,
# wenn der Marker existiert. So kann derselbe Server both Zustände
# ("opencode fehlt" / "opencode bereit") hermetisch abdecken. Die Marker
# ``VIBE_FAKE_AUTH_DELAY``/``VIBE_FAKE_MODELS_DELAY`` verzögern die beiden
# langsamen Abfragen des Erststarts; nur die Rückmeldungs-Fälle legen sie an.
# ``VIBE_FAKE_MODELS_FAIL`` lässt die Modellliste scheitern (leere Liste) und
# ``VIBE_FAKE_MODELS_EXTRA`` ergänzt ein Modell, um einen frischen Nachlade-
# stand von einer hängengebliebenen Liste zu unterscheiden. Die Marker
# ``VIBE_FAKE_RUN_REJECTED`` (401/auth), ``VIBE_FAKE_RUN_NETWORK``
# (Netzfehler, Exit 124) und ``VIBE_FAKE_RUN_SUBSCRIPTION``
# („Your OpenCode Go subscription has ended.“, Exit 1) steuern den
# ``run``-Zweig der Schlüssel- und Modellprüfung; ihre Argumente landen
# zeilenweise in ``$VIBE_FAKE_RUN_LOG``. ``VIBE_FAKE_RUN_DELAY`` enthält
# wie die Auth-/Modell-Verzögerungen die Wartezeit in Sekunden, um die
# laufende Schlüsselprüfung im Browser beobachten zu können.
FAKE_OPENCODE = """#!/usr/bin/env bash
if [ -z "${VIBE_FAKE_OPENCODE_READY:-}" ] || [ ! -f "$VIBE_FAKE_OPENCODE_READY" ]; then
  exit 127
fi
if [ "$1" = "--version" ]; then
  fake_version="2.1.4"
  if [ -n "${VIBE_FAKE_OPENCODE_VERSION_FILE:-}" ] && [ -f "$VIBE_FAKE_OPENCODE_VERSION_FILE" ]; then
    fake_version="$(cat "$VIBE_FAKE_OPENCODE_VERSION_FILE")"
  fi
  printf 'opencode v%s\\n' "$fake_version"
  exit 0
fi
if [ "$1" = "auth" ]; then
  # GH-419: zustandsbehafteter Credential-Store wie in der API-Attrappe.
  # Zeilen <integrationID>|<credentialID>|<label> in opencode.store.tsv
  # neben dem Auth-Marker. Der Marker meldet zusaetzlich einen
  # OAuth-Eintrag fuer "opencode" (Label oauth: Vibe-Cleanups loeschen
  # ihn nicht). Der Import liest das JSON von stdin und speichert das
  # Geheimnis nie; liegt der Import-Fehler-Marker, scheitert er.
  store_file="$(dirname "${VIBE_FAKE_AUTH_READY:-${VIBE_FAKE_OPENCODE_READY:-.}}")/opencode.store.tsv"
  if [ "$2" = "import" ]; then
    case " $* " in
      *" --help "*)
        printf 'import credentials exported by auth export\\n'
        exit 0 ;;
    esac
    data=$(cat)
    if [ -n "${VIBE_FAKE_AUTH_IMPORT_DELAY:-}" ] && [ -f "$VIBE_FAKE_AUTH_IMPORT_DELAY" ]; then
      # GH-496: Einmalige Verzoegerung nur fuer den ersten echten Import.
      # ``add_key``/``select_key`` schreiben vor dem Sync den ``pending``-
      # Stand; der Import haelt den Schreibvorgang danach offen, waehrend
      # die Anmeldeliste (GET/Poll) sofort antwortet. Der Marker wird
      # verbraucht, damit die spaetere ``check_key``-Synchronisation und
      # alle Polls schnell bleiben.
      import_delay="$(cat "$VIBE_FAKE_AUTH_IMPORT_DELAY")"
      rm -f "$VIBE_FAKE_AUTH_IMPORT_DELAY"
      sleep "$import_delay"
    fi
    if [ -n "${VIBE_FAKE_AUTH_IMPORT_FAIL:-}" ] && [ -f "$VIBE_FAKE_AUTH_IMPORT_FAIL" ]; then
      printf 'import failed\\n' >&2
      exit 1
    fi
    integ=$(printf '%s' "$data" | sed -n 's/.*"integrationID"[[:space:]]*:[[:space:]]*"\\([^"]*\\)".*/\\1/p' | head -n 1)
    cred=$(printf '%s' "$data" | sed -n 's/.*"id"[[:space:]]*:[[:space:]]*"\\([^"]*\\)".*/\\1/p' | head -n 1)
    label=$(printf '%s' "$data" | sed -n 's/.*"label"[[:space:]]*:[[:space:]]*"\\([^"]*\\)".*/\\1/p' | head -n 1)
    if [ -n "$integ" ] && [ -n "$cred" ] && ! grep -q "^$integ|$cred|" "$store_file" 2>/dev/null; then
      printf '%s|%s|%s\\n' "$integ" "$cred" "${label:-vibe}" >> "$store_file"
    fi
    printf 'imported\\n'
    exit 0
  fi
  if [ "$2" = "logout" ]; then
    if [ -f "$store_file" ]; then
      grep -v "^$4|$5|" "$store_file" > "$store_file.tmp" || true
      mv "$store_file.tmp" "$store_file"
    fi
    printf 'removed\\n'
    exit 0
  fi
  if [ -n "${VIBE_FAKE_AUTH_DELAY:-}" ] && [ -f "$VIBE_FAKE_AUTH_DELAY" ]; then
    sleep "$(cat "$VIBE_FAKE_AUTH_DELAY")"
  fi
  marker_entry=""
  if [ -n "${VIBE_FAKE_AUTH_READY:-}" ] && [ -f "$VIBE_FAKE_AUTH_READY" ]; then
    marker_entry='{"id":"opencode","name":"opencode","connections":[{"type":"oauth","id":"cred-fake-auth-marker","label":"oauth","method":"oauth"}]}'
  fi
  extra_entry=""
  if [ -n "${VIBE_FAKE_AUTH_READY:-}" ] && [ -f "$VIBE_FAKE_AUTH_READY" ] && [ -n "${VIBE_FAKE_AUTH_EXTRA:-}" ] && [ -f "$VIBE_FAKE_AUTH_EXTRA" ]; then
    extra_entry='{"id":"openai","name":"openai","connections":[{"type":"credential","id":"cred-fake-auth-extra","label":"key","method":"key"}]}'
  fi
  if [ ! -s "$store_file" ]; then
    if [ -n "$marker_entry" ] && [ -n "$extra_entry" ]; then
      printf '[%s,%s]\\n' "$marker_entry" "$extra_entry"
    elif [ -n "$marker_entry" ]; then printf '[%s]\\n' "$marker_entry"
    elif [ -n "$extra_entry" ]; then printf '[%s]\\n' "$extra_entry"
    else printf '[]\\n'
    fi
    exit 0
  fi
  rows=$(awk -F'|' 'BEGIN { printf "[" } { printf "%s{\\"id\\":\\"%s\\",\\"name\\":\\"%s\\",\\"connections\\":[{\\"type\\":\\"credential\\",\\"id\\":\\"%s\\",\\"label\\":\\"%s\\",\\"method\\":\\"key\\"}]}", (NR > 1 ? "," : ""), $1, $1, $2, $3 } END { print "]" }' "$store_file")
  if [ -n "$marker_entry" ] && [ -n "$extra_entry" ]; then
    printf '[%s,%s,%s\\n' "$marker_entry" "$extra_entry" "${rows#[}"
  elif [ -n "$marker_entry" ]; then
    printf '[%s,%s\\n' "$marker_entry" "${rows#[}"
  else
    printf '%s\\n' "$rows"
  fi
  exit 0
fi
if [ "$1" = "models" ]; then
  if [ -n "${VIBE_FAKE_MODELS_DELAY:-}" ] && [ -f "$VIBE_FAKE_MODELS_DELAY" ]; then
    sleep "$(cat "$VIBE_FAKE_MODELS_DELAY")"
  fi
  if [ -n "${VIBE_FAKE_MODELS_FAIL:-}" ] && [ -f "$VIBE_FAKE_MODELS_FAIL" ]; then
    printf 'Modelle nicht lesbar\\n' >&2
    exit 1
  fi
  printf 'opencode/free-test\\nopenai/foreign-test\\n'
  if [ -n "${VIBE_FAKE_MODELS_EXTRA:-}" ] && [ -f "$VIBE_FAKE_MODELS_EXTRA" ]; then
    printf 'opencode/extra-test\\n'
  fi
  if [ -n "${VIBE_FAKE_MODELS_FREE:-}" ] && [ -f "$VIBE_FAKE_MODELS_FREE" ]; then
    printf 'opencode/deepseek-v4.1-flash-free\\n'
  fi
  exit 0
fi
if [ "$1" = "run" ]; then
  if [ -n "${VIBE_FAKE_RUN_LOG:-}" ]; then
    printf '%s\\n' "$*" >> "$VIBE_FAKE_RUN_LOG"
  fi
  if [ -n "${VIBE_FAKE_RUN_DELAY:-}" ] && [ -f "$VIBE_FAKE_RUN_DELAY" ]; then
    sleep "$(cat "$VIBE_FAKE_RUN_DELAY")"
  fi
  if [ -n "${VIBE_FAKE_RUN_REJECTED:-}" ] && [ -f "$VIBE_FAKE_RUN_REJECTED" ]; then
    printf '401 unauthorized: invalid api key\\n' >&2
    exit 1
  fi
  if [ -n "${VIBE_FAKE_RUN_NETWORK:-}" ] && [ -f "$VIBE_FAKE_RUN_NETWORK" ]; then
    printf 'network error: connection failed\\n' >&2
    exit 124
  fi
  if [ -n "${VIBE_FAKE_RUN_SUBSCRIPTION:-}" ] && [ -f "$VIBE_FAKE_RUN_SUBSCRIPTION" ]; then
    printf 'Your OpenCode Go subscription has ended.\\n' >&2
    exit 1
  fi
  printf 'OK\\n'
  exit 0
fi
exit 2
"""

# ON-2: Der npm-Attrappenlauf erzeugt den Bereitschaftsmarker. Er wird von der
# Oberfläche nur nach Zustimmung aufgerufen und startet kein echtes Paket.
# Liegt der Marker ``VIBE_FAKE_NPM_FAIL``, scheitert der globale Lauf mit
# EACCES auf /usr/local (Exit 13); nur ein Lauf mit ``--prefix`` (die
# nutzerlokale Variante) erzeugt den Bereitschaftsmarker. Ohne Marker
# verhält sich die Attrappe wie bisher. Ihre Argumente landen in
# ``$VIBE_FAKE_NPM_LOG``.
FAKE_NPM = """#!/usr/bin/env bash
install_fake_opencode() {
  if [ -n "${VIBE_FAKE_OPENCODE_TEMPLATE:-}" ] && [ -f "$VIBE_FAKE_OPENCODE_TEMPLATE" ] \\
      && [ -n "${VIBE_FAKE_OPENCODE_BIN:-}" ]; then
    cp "$VIBE_FAKE_OPENCODE_TEMPLATE" "$VIBE_FAKE_OPENCODE_BIN"
    chmod 755 "$VIBE_FAKE_OPENCODE_BIN"
  fi
  : > "$VIBE_FAKE_OPENCODE_READY"
}
if [ -n "${VIBE_FAKE_NPM_LOG:-}" ]; then
  printf '%s\\n' "$*" >> "$VIBE_FAKE_NPM_LOG"
fi
# Nur echte Installationsläufe erzeugen das Programm. Eine lesende Abfrage
# (z. B. "npm config get prefix" für den Prefix-Check) darf den
# Bereitschaftsmarker nicht auslösen, sonst kippt Zustand A der Oberfläche
# schon vor dem Install-Klick nach D.
if [ "$1" != "install" ]; then
  printf '\\n'
  exit 0
fi
if [ -n "${VIBE_FAKE_NPM_DELAY:-}" ] && [ -f "$VIBE_FAKE_NPM_DELAY" ]; then
  sleep "$(cat "$VIBE_FAKE_NPM_DELAY")"
fi
if [ -n "${VIBE_FAKE_NPM_FAIL:-}" ] && [ -f "$VIBE_FAKE_NPM_FAIL" ]; then
  for arg in "$@"; do
    if [ "$arg" = "--prefix" ]; then
      install_fake_opencode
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
install_fake_opencode
printf 'added 1 package\\n'
exit 0
"""

OC_FREE_MODEL = "opencode/free-test"
OC_FOREIGN_MODEL = "openai/foreign-test"
OC_KEYLESS_FREE_MODEL = "opencode/deepseek-v4.1-flash-free"
OC_PAID_MODEL = "opencode/glm-5.3"


def free_port():
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def step_state(payload, step_id):
    """Zustand eines Schritts aus der ``state()``-Antwort (stabil, nicht Text)."""
    for step in payload.get("steps") or []:
        if step.get("id") == step_id:
            return step.get("state")
    return None


class _FakeOpenCodeHandler(BaseHTTPRequestHandler):
    """opencode-Attrappe: antwortet leer, startet keine Modelle."""

    def log_message(self, *args):
        return

    def _send_json(self, status, payload):
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        self._send_json(200, {"data": []})


class SetupUIBase(unittest.TestCase):
    """Gemeinsamer, isolierter vibe-web-Prozess für die Assistenten-Cases."""

    # Selektoren, die mehrere Assistenten-Cases teilen (Tresor- und
    # OpenCode-Schritt). Gemeinsam im Basisklassen-Körper, damit jede
    # Unterklasse sie über ``self`` erreicht.
    INSTALL = (
        "[data-nv-opencode-install]",
        "[role='tabpanel'] button:has-text('installieren')",
        "[role='tabpanel'] button:has-text('Install')",
    )
    CONSENT_YES = (
        "[data-nv-opencode-consent-yes]",
        "button:has-text('Zustimmen und installieren')",
        "button:has-text('Agree and install')",
    )
    SECRET_INPUT = (
        "[data-nv-opencode-secret]",
        "[role='tabpanel'] input[type='password']",
    )
    SAVE_KEY = (
        "[data-nv-opencode-save-key]",
        "[role='tabpanel'] button:has-text('Schlüssel speichern')",
        "[role='tabpanel'] button:has-text('Save key')",
    )
    LOCAL_INSTALL = (
        "[data-nv-opencode-install-local]",
        "[data-nv-opencode-install-prefix]",
        "button:has-text('lokal')",
        "button:has-text('Lokal')",
        "button:has-text('local')",
        "button:has-text('Local')",
        "button:has-text('.local')",
    )

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        cls.root = Path(cls.tmp.name)
        cls.data_dir = cls.root / "_data"
        cls.data_dir.mkdir()
        cls.state_dir = cls.root / "_state"
        cls.state_dir.mkdir()
        cls.log_dir = cls.root / "_logs"
        cls.log_dir.mkdir()
        cls.tmux_dir = cls.root / "tmux"
        cls.tmux_dir.mkdir()
        (cls.root / "tmp").mkdir()
        (cls.root / "home" / ".config" / "opencode" / "agents").mkdir(parents=True)
        toolchain = cls.root / "_install"
        template = toolchain / "templates" / "generic"
        (template / ".vibe").mkdir(parents=True)
        (template / ".vibe" / "project.env").write_text("TYPE=generic\n", encoding="utf-8")
        (template / "AGENTS.md").write_text("# AGENTS\n", encoding="utf-8")
        (toolchain / "templates" / "common").mkdir(parents=True, exist_ok=True)

        cls.bin_dir = cls.root / "_bin"
        cls.bin_dir.mkdir()
        cls.fake_binary = cls.bin_dir / "opencode"
        cls.fake_binary.write_text(FAKE_OPENCODE, encoding="utf-8")
        cls.fake_binary.chmod(0o755)
        cls.npm_binary = cls.bin_dir / "npm"
        cls.npm_binary.write_text(FAKE_NPM, encoding="utf-8")
        cls.npm_binary.chmod(0o755)
        cls.ready_marker = cls.root / "opencode.ready"
        cls.version_file = cls.root / "opencode.version"
        cls.auth_marker = cls.root / "opencode.auth"
        cls.auth_extra_marker = cls.root / "opencode.auth.extra"
        cls.import_fail_marker = cls.root / "opencode.import.fail"
        cls.store_file = cls.root / "opencode.store.tsv"
        cls.run_log = cls.root / "opencode.run.log"
        cls.run_rejected_marker = cls.root / "opencode.run.rejected"
        cls.run_network_marker = cls.root / "opencode.run.network"
        cls.run_subscription_marker = cls.root / "opencode.run.subscription"
        cls.run_delay_marker = cls.root / "opencode.run.delay"
        cls.auth_delay_marker = cls.root / "opencode.auth.delay"
        cls.auth_import_delay_marker = cls.root / "opencode.auth.import.delay"
        cls.models_delay_marker = cls.root / "opencode.models.delay"
        cls.models_fail_marker = cls.root / "opencode.models.fail"
        cls.models_extra_marker = cls.root / "opencode.models.extra"
        cls.models_free_marker = cls.root / "opencode.models.free"
        cls.npm_fail_marker = cls.root / "npm.fail"
        cls.npm_delay_marker = cls.root / "npm.delay"
        cls.npm_log = cls.root / "npm.argv.log"

        cls.port = free_port()
        cls.oc_port = free_port()
        cls._fake_http = ThreadingHTTPServer(
            ("127.0.0.1", cls.oc_port), _FakeOpenCodeHandler)
        cls._fake_http.daemon_threads = True
        cls._fake_thread = threading.Thread(target=cls._fake_http.serve_forever)
        cls._fake_thread.daemon = True
        cls._fake_thread.start()

        env = os.environ.copy()
        for key in list(env):
            if key.startswith("VIBE") or key.startswith("SANDBOX") or key in (
                    "TMUX", "TMUX_PANE"):
                env.pop(key, None)
        env.update({
            "VIBE": str(cls.root),
            "VIBE_DATA": str(cls.data_dir),
            "VIBE_NO_CONTAINER": "1",
            "VIBE_UI_PORT": str(cls.port),
            "VIBE_OPENCODE_PORT": str(cls.oc_port),
            "VIBE_INSTALL": str(toolchain),
            "VIBE_STATE": str(cls.state_dir),
            "VIBE_RUNTIME": str(cls.log_dir),
            "HOME": str(cls.root / "home"),
            "TMPDIR": str(cls.root / "tmp"),
            "TMUX_TMPDIR": str(cls.tmux_dir),
            "VIBE_CONFIG_FILE": str(
                cls.root / "home" / ".config" / "vibe" / "config.json"),
            "VIBE_FAKE_OPENCODE_READY": str(cls.ready_marker),
            "VIBE_FAKE_OPENCODE_VERSION_FILE": str(cls.version_file),
            "VIBE_FAKE_AUTH_READY": str(cls.auth_marker),
            "VIBE_FAKE_AUTH_EXTRA": str(cls.auth_extra_marker),
            "VIBE_FAKE_AUTH_IMPORT_FAIL": str(cls.import_fail_marker),
            "VIBE_FAKE_AUTH_DELAY": str(cls.auth_delay_marker),
            "VIBE_FAKE_AUTH_IMPORT_DELAY": str(cls.auth_import_delay_marker),
            "VIBE_FAKE_MODELS_DELAY": str(cls.models_delay_marker),
            "VIBE_FAKE_MODELS_FAIL": str(cls.models_fail_marker),
            "VIBE_FAKE_MODELS_EXTRA": str(cls.models_extra_marker),
            "VIBE_FAKE_MODELS_FREE": str(cls.models_free_marker),
            "VIBE_FAKE_RUN_LOG": str(cls.run_log),
            "VIBE_FAKE_RUN_REJECTED": str(cls.run_rejected_marker),
            "VIBE_FAKE_RUN_NETWORK": str(cls.run_network_marker),
            "VIBE_FAKE_RUN_SUBSCRIPTION": str(cls.run_subscription_marker),
            "VIBE_FAKE_RUN_DELAY": str(cls.run_delay_marker),
            "VIBE_FAKE_NPM_FAIL": str(cls.npm_fail_marker),
            "VIBE_FAKE_NPM_DELAY": str(cls.npm_delay_marker),
            "VIBE_FAKE_NPM_LOG": str(cls.npm_log),
            "VIBE_FAKE_OPENCODE_TEMPLATE": str(cls.root / "opencode.template"),
            "VIBE_FAKE_OPENCODE_BIN": str(cls.fake_binary),
            "VIBE_KEYS_VAULT_KEY": base64.b64encode(b"a" * 32).decode("ascii"),
            "PATH": str(cls.bin_dir) + os.pathsep + env.get("PATH", ""),
            "PYTHONDONTWRITEBYTECODE": "1",
        })
        cls.env = env
        cls.adjust_env(env)
        cls.server_log = open(cls.root / "web-server.log", "w", encoding="utf-8")
        cls.proc = subprocess.Popen(
            [sys.executable, str(WEB)], env=env,
            stdout=cls.server_log, stderr=subprocess.STDOUT, text=True)
        token_file = cls.log_dir / "web.token"
        deadline = time.time() + 30
        while time.time() < deadline:
            if token_file.exists():
                try:
                    with socket.create_connection(
                            ("127.0.0.1", cls.port), timeout=0.5):
                        break
                except OSError:
                    pass
            if cls.proc.poll() is not None:
                raise AssertionError(
                    "vibe-web wurde vorzeitig beendet: "
                    + (cls.root / "web-server.log").read_text(
                        encoding="utf-8", errors="replace"))
            time.sleep(0.05)
        else:
            raise AssertionError("vibe-web ist nicht erreichbar")
        cls.token = token_file.read_text(encoding="utf-8").strip()
        cls.base = f"http://127.0.0.1:{cls.port}"
        cls.playwright = sync_playwright().start()
        cls.browser = cls.playwright.chromium.launch(headless=True)

    @classmethod
    def adjust_env(cls, env):
        """Unterklassen passen die Serverumgebung vor dem Start an."""

    @classmethod
    def tearDownClass(cls):
        try:
            cls.browser.close()
            cls.playwright.stop()
        finally:
            try:
                cls._fake_http.shutdown()
                cls._fake_http.server_close()
                cls._fake_thread.join(timeout=5)
            except Exception:
                pass
            if cls.proc.poll() is None:
                cls.proc.terminate()
                try:
                    cls.proc.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    cls.proc.kill()
                    cls.proc.wait()
            cls.server_log.close()
            cls.tmp.cleanup()

    def setUp(self):
        # Jeder Fall beginnt ohne gespeicherten Fortschritt und ohne Projekt.
        (self.data_dir / "setup.json").unlink(missing_ok=True)
        self.ready_marker.unlink(missing_ok=True)
        self.version_file.unlink(missing_ok=True)
        self.auth_marker.unlink(missing_ok=True)
        self.import_fail_marker.unlink(missing_ok=True)
        self.store_file.unlink(missing_ok=True)
        self.auth_delay_marker.unlink(missing_ok=True)
        self.auth_import_delay_marker.unlink(missing_ok=True)
        self.models_delay_marker.unlink(missing_ok=True)
        self.models_fail_marker.unlink(missing_ok=True)
        self.models_extra_marker.unlink(missing_ok=True)
        self.models_free_marker.unlink(missing_ok=True)
        self.npm_fail_marker.unlink(missing_ok=True)
        self.npm_delay_marker.unlink(missing_ok=True)
        self.npm_log.unlink(missing_ok=True)
        self.run_log.unlink(missing_ok=True)
        self.run_rejected_marker.unlink(missing_ok=True)
        self.run_network_marker.unlink(missing_ok=True)
        self.run_delay_marker.unlink(missing_ok=True)
        (self.state_dir / "keys.json").unlink(missing_ok=True)
        (self.state_dir / "key_check.json").unlink(missing_ok=True)
        (self.state_dir / "provider_check.json").unlink(missing_ok=True)
        (self.state_dir / "model_check.json").unlink(missing_ok=True)
        (self.state_dir / "models-cache.json").unlink(missing_ok=True)
        self.auth_extra_marker.unlink(missing_ok=True)
        self.run_subscription_marker.unlink(missing_ok=True)
        (self.state_dir / "vault.key").unlink(missing_ok=True)
        (self.state_dir / "teams.json").unlink(missing_ok=True)
        (self.state_dir / "models-cache.json").unlink(missing_ok=True)
        self.project_dir = self.root / "setupproj"
        if self.project_dir.exists():
            shutil.rmtree(self.project_dir)
        # Die Projektliste des Servers ist kurz zwischengespeichert (2 s).
        # Ohne dieses Warten könnte der Abschlussschritt ein eben gelöschtes
        # Projekt noch sehen und die Arbeitspaket-Option aktivieren.
        self.wait_project_removed(self.project_dir.name)
        self.post_language("en")
        self.page_errors = []
        self.context = self.browser.new_context(
            viewport={"width": 1400, "height": 900})
        self.page = self.context.new_page()
        self.page.on("pageerror",
                     lambda error: self.page_errors.append(str(error)))

    def find(self, *selectors, timeout=10):
        """Erstes sichtbares Element aus einer Liste von Kandidaten.

        Die Oberfläche rendert asynchron nach; deshalb wird auf Sichtbarkeit
        gewartet statt den ersten Treffer sofort als Fehler zu melden.
        """
        deadline = time.time() + timeout
        while time.time() < deadline:
            for selector in selectors:
                locator = self.page.locator(selector)
                for index in range(min(locator.count(), 3)):
                    node = locator.nth(index)
                    if node.is_visible():
                        return node
            self.page.wait_for_timeout(100)
        self.fail("Keines dieser Elemente ist sichtbar: " + ", ".join(selectors))

    def opencode_state(self):
        status, body = self.request(
            "GET", "/api/setup/opencode", token=self.token)
        self.assertEqual(200, status, body)
        return json.loads(body)

    def panel_text(self):
        return self.page.locator(
            "[role='tabpanel'][data-nv-setup-panel]").inner_text()

    def installed_status_state(self):
        item = self.page.locator("[data-nv-opencode-status-item='installed']")
        if not item.count():
            return None
        return item.first.get_attribute("data-state")

    def click_consent_if_shown(self, timeout=3):
        """Bestätigt eine etwaige Zustimmungsabfrage der lokalen Variante.

        Die lokale Schaltfläche darf entweder direkt installieren oder
        dieselbe Zustimmungsabfrage wie die globale Installation zeigen;
        beide Führungen sind zulässig und werden hier gleich behandelt.
        """
        deadline = time.time() + timeout
        while time.time() < deadline:
            for selector in self.CONSENT_YES:
                locator = self.page.locator(selector)
                for index in range(min(locator.count(), 3)):
                    node = locator.nth(index)
                    if node.is_visible():
                        node.click()
                        return True
            self.page.wait_for_timeout(100)
        return False

    def tearDown(self):
        self.page.close()
        self.context.close()

    # ---------- Helfer ----------

    def request(self, method, path, body=None, token=None):
        if body is not None and not isinstance(body, (bytes, bytearray)):
            body = json.dumps(body, ensure_ascii=False).encode("utf-8")
        headers = {"Host": f"127.0.0.1:{self.port}"}
        if token is not None:
            headers["X-Token"] = token
        if body is not None:
            headers["Content-Type"] = "application/json"
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        try:
            conn.request(method, path, body=body, headers=headers)
            response = conn.getresponse()
            return response.status, response.read().decode("utf-8", "replace")
        finally:
            conn.close()

    def post_language(self, lang):
        self.request("POST", "/api/language", {"language": lang}, self.token)

    def create_project_on_disk(self, name="setupproj", with_verify=False):
        """Legt ein minimales Projekt im temporären VIBE an (GH-292).

        Seit GH-292 setzt der Run-Knopf zusätzlich zur OpenCode-Bereitschaft
        ein vorhandenes Projekt voraus. Seit GH-341 ist ``project`` kein
        eigener Schritt mehr; der Helfer wartet auf die Projektliste des
        Servers.
        """
        target = self.root / name
        if target.exists():
            shutil.rmtree(target)
        (target / ".vibe").mkdir(parents=True)
        (target / ".vibe" / "project.env").write_text(
            "TYPE=generic\n", encoding="utf-8")
        (target / "FEEDBACK.md").write_text("# FEEDBACK\n", encoding="utf-8")
        if with_verify:
            with (target / ".vibe" / "project.env").open(
                    "a", encoding="utf-8") as handle:
                handle.write('VERIFY_PACKAGE="true"\nVERIFY_FULL="true"\n'
                             'VERIFY_TESTS="tests"\n')
        self.wait_project(name)
        return target

    def project_names(self):
        """Namen aller vom Server erkannten Projekte (frische Antwort)."""
        status, body = self.request("GET", "/api/projects", token=self.token)
        if status != 200:
            return []
        try:
            rows = json.loads(body or "[]")
        except ValueError:
            return []
        return [str(row.get("name") or "") for row in rows
                if isinstance(row, dict)]

    def wait_project(self, name, timeout=15):
        deadline = time.time() + timeout
        while time.time() < deadline:
            if name in self.project_names():
                return
            time.sleep(0.2)
        self.fail("Das neue Projekt wurde nicht erkannt: " + name)

    def wait_project_removed(self, name, timeout=10):
        """Wartet, bis der Server das entfernte Projekt nicht mehr meldet.

        ``/api/projects`` hält die Projektliste bis zu zwei Sekunden im Cache;
        direkt nach dem Löschen kann sie ein Projekt noch führen. Erst wenn
        die Antwort den Namen nicht mehr enthält, darf der Fall starten.
        """
        deadline = time.time() + timeout
        while time.time() < deadline:
            if name not in self.project_names():
                return
            time.sleep(0.1)
        self.fail("Das entfernte Projekt wird weiterhin erkannt: " + name)

    def get_setup(self):
        status, body = self.request("GET", "/api/setup", token=self.token)
        self.assertEqual(200, status, "GET /api/setup lieferte HTTP " + str(status))
        return json.loads(body or "{}")

    def post_setup(self, action, step=None):
        payload = {"action": action}
        if step is not None:
            payload["step"] = step
        return self.request("POST", "/api/setup", payload, self.token)

    def wait_until(self, predicate, timeout=20,
                   message="Bedingung nicht erfüllt"):
        deadline = time.time() + timeout
        while time.time() < deadline:
            if predicate():
                return
            self.page.wait_for_timeout(100)
        self.fail(message)

    def wait_server(self, predicate, timeout=15,
                    message="Serverzustand nicht erreicht"):
        deadline = time.time() + timeout
        while time.time() < deadline:
            try:
                if predicate(self.get_setup()):
                    return
            except (AssertionError, ValueError, KeyError, OSError):
                pass
            time.sleep(0.2)
        self.fail(message)

    def boot(self):
        self.page.goto(self.base + "/#t=" + self.token)
        # Bei einem frischen Profil leitet die Shell sofort nach #/setup um;
        # die Anmeldung ist in beiden Fällen abgeschlossen, sobald eine der
        # beiden Ansichten sichtbar ist.
        self.wait_until(
            lambda: self.page.locator(
                "main#nv-main[data-nv-view='home'],"
                " main#nv-main[data-nv-view='setup']").count() > 0,
            timeout=25, message="Die Shell wurde nicht authentifiziert")

    def open_setup(self):
        self.boot()
        self.page.goto(self.base + "/#/setup")
        self.page.locator("main#nv-main[data-nv-view='setup']").wait_for(
            state="visible", timeout=25000)
        self.page.locator("[data-nv-setup]").wait_for(
            state="visible", timeout=20000)

    def tabs(self):
        return self.page.locator(
            "[role='tablist'][data-nv-setup-steps] [role='tab'][data-nv-step]")

    def select_step(self, step_id):
        tab = self.page.locator(f"[role='tab'][data-nv-step='{step_id}']")
        tab.wait_for(state="visible", timeout=20000)
        if tab.get_attribute("aria-selected") != "true":
            tab.click()
        self.wait_until(
            lambda: tab.get_attribute("aria-selected") == "true",
            timeout=10, message="Schritt " + step_id + " wurde nicht ausgewählt")

    def state_text(self, step_id):
        """Sichtbare Zustandsindikatoren eines Schritts (Tab + Panel)."""
        parts = []
        tab = self.page.locator(f"[role='tab'][data-nv-step='{step_id}']")
        if tab.count():
            parts.append(tab.get_attribute("data-state") or "")
            parts.append(tab.get_attribute("aria-label") or "")
        panel = self.page.locator("[role='tabpanel'][data-nv-setup-panel]")
        if panel.count():
            parts.append(panel.inner_text() or "")
        return " ".join(parts).lower()

    def visible_setup_text(self):
        selectors = (
            "[data-nv-setup] h1", "[data-nv-setup] h2",
            "[role='tab'][data-nv-step]", "[data-nv-setup-progress]",
            "[role='tabpanel'][data-nv-setup-panel]",
        )
        parts = []
        for selector in selectors:
            for node in self.page.locator(selector).all():
                if node.is_visible():
                    parts.append((node.inner_text() or "").strip())
        return "\n".join(parts)

    def focus_info(self, locator):
        return locator.evaluate("""node => {
          const style = getComputedStyle(node);
          return {
            active: document.activeElement === node,
            focusVisible: !!node.matches(':focus-visible'),
            outline: style.outlineStyle !== 'none'
              && parseFloat(style.outlineWidth || '0') > 0,
            shadow: !!style.boxShadow && style.boxShadow !== 'none'
          };
        }""")

    def assert_no_page_errors(self):
        self.assertEqual([], self.page_errors,
                         "Die Oberfläche erzeugte JavaScript-Fehler")

    def assert_no_setup_run_controls(self):
        """Der Assistent bietet keinen Run-Start mehr an (GH-340).

        Der Lauf startet nur noch in der Projektansicht; der frühere
        Run-Bereich samt Hinweis und Fehlerzeile darf im Assistenten nicht
        mehr auftauchen.
        """
        for selector in (
                "[data-nv-setup-run]",
                "[data-nv-setup-run-hint]",
                "[data-nv-setup-run-error]",
                "[data-nv-setup-run-explanation]",
        ):
            self.assertEqual(
                0, self.page.locator(selector).count(),
                "Der entfernte Run-Bereich erscheint weiterhin: " + selector)

    # ---------- Fälle ----------

    def test_00_fresh_install_redirects_to_setup_only_once(self):
        """Vorbedingung: kein Fortschritt, kein Projekt, frisches Browserprofil.

        Aktion: Startseite mit Token öffnen; danach die Basis-URL erneut laden.
        Erwartung: der erste Besuch landet auf ``#/setup`` und setzt ``seen``;
        der zweite Besuch bleibt auf der Startseite (kein erneutes Redirect).
        """
        self.wait_server(
            lambda data: data.get("first_run") is True,
            timeout=12,
            message="Der Server meldet keinen frischen Erststart")
        self.page.goto(self.base + "/#t=" + self.token)
        self.wait_until(
            lambda: "#/setup" in self.page.url,
            timeout=25,
            message="Die frische Installation leitete nicht nach #/setup um")
        self.page.locator("main#nv-main[data-nv-view='setup']").wait_for(
            state="visible", timeout=25000)
        self.assertTrue(self.get_setup().get("seen"),
                        "Der Erststart wurde nicht als gesehen markiert")

        self.page.goto(self.base + "/")
        self.page.locator("main#nv-main[data-nv-view='home']").wait_for(
            state="visible", timeout=25000)
        self.assertNotIn(
            "#/setup", self.page.url,
            "Die Startseite leitete nach dem Neuladen erneut nach #/setup um")
        self.assert_no_page_errors()

    def test_six_tabs_keyboard_navigation_and_visible_focus(self):
        """Vorbedingung: Assistent geöffnet.

        Aktion: Tablist prüfen und mit Home/ArrowRight/ArrowLeft/End navigieren.
        Erwartung: sechs Tabs in Vertragsreihenfolge mit dem Vibe-Agenten an
        Position 3 und ``finish`` am Ende, ein ausgewählter Tab mit roving
        tabindex, Pfeiltasten/Home/End übernehmen Fokus und Auswahl, der Fokus
        ist sichtbar.
        """
        self.open_setup()
        tablist = self.page.locator(
            "[role='tablist'][data-nv-setup-steps]")
        self.assertEqual(1, tablist.count(), "Die Tabliste fehlt")
        tabs = self.tabs()
        self.assertEqual(6, tabs.count(), "Es gibt nicht sechs Schritt-Tabs")
        self.assertEqual(
            list(STEP_IDS),
            tabs.evaluate_all(
                "nodes => nodes.map(node => node.getAttribute('data-nv-step'))"),
            "Die Reihenfolge der Schritte entspricht nicht dem Vertrag")
        self.assertEqual(
            "vibe_agent", tabs.nth(2).get_attribute("data-nv-step"),
            "Der Vibe-Agent steht nicht an Position 3")
        selected = [index for index in range(6)
                    if tabs.nth(index).get_attribute("aria-selected") == "true"]
        self.assertEqual(1, len(selected),
                         "Es ist nicht genau ein Tab ausgewählt")
        for index in range(6):
            self.assertEqual(
                "0" if index == selected[0] else "-1",
                tabs.nth(index).get_attribute("tabindex"),
                "Der roving tabindex ist falsch")
        panel = self.page.locator("[role='tabpanel'][data-nv-setup-panel]")
        self.assertEqual(1, panel.count(), "Das Tabpanel fehlt")
        self.assertTrue(panel.get_attribute("aria-labelledby"),
                        "Das Tabpanel ist nicht mit einem Tab verknüpft")

        tabs.first.focus()
        self.page.keyboard.press("Home")
        self.wait_until(
            lambda: tabs.nth(0).get_attribute("aria-selected") == "true",
            message="Home wählte nicht den ersten Schritt")
        info = self.focus_info(tabs.nth(0))
        self.assertTrue(info["active"], "Der erste Tab hat keinen Fokus")
        self.assertTrue(
            info["focusVisible"] or info["outline"] or info["shadow"],
            "Der Fokus auf dem ersten Tab ist nicht sichtbar: " + repr(info))

        self.page.keyboard.press("ArrowRight")
        self.wait_until(
            lambda: tabs.nth(1).get_attribute("aria-selected") == "true",
            message="ArrowRight wählte nicht den nächsten Schritt")
        info = self.focus_info(tabs.nth(1))
        self.assertTrue(info["active"], "ArrowRight setzte den Fokus nicht")
        self.assertTrue(
            info["focusVisible"] or info["outline"] or info["shadow"],
            "Der Fokus nach ArrowRight ist nicht sichtbar: " + repr(info))

        self.page.keyboard.press("ArrowLeft")
        self.wait_until(
            lambda: tabs.nth(0).get_attribute("aria-selected") == "true",
            message="ArrowLeft wählte nicht den vorherigen Schritt")
        self.assertTrue(self.focus_info(tabs.nth(0))["active"],
                        "ArrowLeft setzte den Fokus nicht zurück")

        self.page.keyboard.press("End")
        self.wait_until(
            lambda: tabs.nth(5).get_attribute("aria-selected") == "true",
            message="End wählte nicht den letzten Schritt")
        self.assertTrue(self.focus_info(tabs.nth(5))["active"],
                        "End setzte den Fokus nicht auf den letzten Tab")
        self.assertEqual("finish", tabs.nth(5).get_attribute("data-nv-step"))
        self.assertIn("Finish", tabs.nth(5).inner_text() or "",
                      "Der Abschlussschritt ist nicht englisch beschriftet")
        self.assertIn("Vibe agent", tabs.nth(2).inner_text() or "",
                      "Der Vibe-Agent ist nicht englisch beschriftet")

        self.page.keyboard.press("Home")
        self.wait_until(
            lambda: tabs.nth(0).get_attribute("aria-selected") == "true",
            message="Home wählte nicht wieder den ersten Schritt")
        self.assert_no_page_errors()

    def test_no_horizontal_page_scroll_at_390px_in_de_and_en(self):
        """Vorbedingung: authentifizierte Session, Viewport 390 x 844 px.

        Aktion: Sprache DE/EN setzen und den Assistenten mit Token/Session
        öffnen.
        Erwartung: in beiden Sprachen gibt es kein horizontales Seiten-Scrollen;
        die Schrittleiste darf höchstens intern scrollen.
        """
        for lang in ("de", "en"):
            with self.subTest(language=lang):
                self.post_language(lang)
                self.page.set_viewport_size({"width": 390, "height": 844})
                self.open_setup()
                self.page.wait_for_timeout(250)
                metrics = self.page.evaluate("""() => ({
                  docScroll: document.documentElement.scrollWidth,
                  docClient: document.documentElement.clientWidth,
                  bodyScroll: document.body.scrollWidth,
                  inner: window.innerWidth
                })""")
                self.assertEqual(390, metrics["inner"],
                                 "Der Viewport ist nicht 390 px breit")
                self.assertLessEqual(
                    metrics["docScroll"], metrics["docClient"] + 1,
                    "Die Seite scrollt horizontal in " + lang + ": " + repr(metrics))
                self.assertLessEqual(
                    metrics["bodyScroll"], metrics["inner"] + 1,
                    "Der Seiteninhalt ragt über den Viewport in " + lang
                    + ": " + repr(metrics))
        self.assert_no_page_errors()

    def test_skipped_step_is_visible_and_survives_reload(self):
        """Vorbedingung: Assistent, Schritt 4 ist offen.

        Aktion: ``workspace`` über die API überspringen (der Assistent bietet
        seit GH-340 keinen ``Überspringen``-Knopf mehr) und neu laden.
        Erwartung: der Schritt zeigt sichtbar ``skipped`` und bleibt auch nach
        dem Neuladen im Serverzustand und in der Oberfläche übersprungen.
        """
        status, body = self.post_setup("skip", "workspace")
        self.assertEqual(200, status, body)
        self.assertEqual(
            "skipped", step_state(json.loads(body or "{}"), "workspace"),
            "Der Server speicherte den Sprung nicht")
        self.open_setup()
        self.select_step("workspace")
        self.wait_until(
            lambda: "skipped" in self.state_text("workspace")
            or "übersprungen" in self.state_text("workspace"),
            timeout=15, message="Der übersprungene Schritt zeigt keinen Status")
        self.assertEqual(
            "skipped", step_state(self.get_setup(), "workspace"),
            "Der Server verlor den Sprung")

        self.page.reload()
        self.page.locator("main#nv-main[data-nv-view='setup']").wait_for(
            state="visible", timeout=25000)
        self.select_step("workspace")
        self.wait_until(
            lambda: "skipped" in self.state_text("workspace")
            or "übersprungen" in self.state_text("workspace"),
            timeout=15, message="Der Sprung ging nach dem Reload verloren")
        self.assertEqual(
            "skipped", step_state(self.get_setup(), "workspace"),
            "Der Server verlor den Sprung nach dem Reload")
        self.assert_no_page_errors()

    def test_new_project_enables_the_workpackage_option_on_finish(self):
        """Vorbedingung: kein Projekt, Abschlussschritt offen.

        Aktion: Projekt im temporären VIBE anlegen und den Assistenten neu
        öffnen. Erwartung: die Arbeitspaket-Option auf ``finish`` ist vorher
        gesperrt und danach bedienbar; sie ersetzt den früheren Projekt-Schritt.
        """
        self.open_setup()
        self.select_step("finish")
        option = self.page.locator("[data-nv-finish-package]")
        option.wait_for(state="visible", timeout=20000)
        self.wait_until(
            lambda: not option.is_enabled(), timeout=15,
            message="Die Arbeitspaket-Option war ohne Projekt bereits aktiv")

        (self.project_dir / ".vibe").mkdir(parents=True)
        (self.project_dir / ".vibe" / "project.env").write_text(
            "TYPE=generic\n", encoding="utf-8")
        (self.project_dir / "FEEDBACK.md").write_text("# FEEDBACK\n", encoding="utf-8")
        self.wait_project(self.project_dir.name)

        self.page.reload()
        self.page.locator("main#nv-main[data-nv-view='setup']").wait_for(
            state="visible", timeout=25000)
        self.select_step("finish")
        self.wait_until(
            lambda: option.is_enabled(), timeout=20,
            message="Die Arbeitspaket-Option blieb trotz Projekt gesperrt")
        self.assert_no_page_errors()

    def test_opencode_version_is_detected_without_access(self):
        """Vorbedingung: Placeholder für ``opencode`` ohne echte Installation.

        Aktion: Assistent öffnen, dann Attrappen-Marker setzen und neu öffnen.
        Erwartung (GH-492): ohne opencode bleibt Schritt 2 offen; mit Version
        im PATH, aber ohne verbundenen Zugang bleibt Schritt 2 offen mit dem
        Code ``opencode_access_missing`` — nicht ``done``. Die erkannte
        Version wird trotzdem im API-Zustand gemeldet, in ``setup.json``
        gespeichert und im Schritt angezeigt; der OpenCode-Zustand bleibt D
        und der Assistent bietet keinen Run-Start an (GH-340).
        """
        self.open_setup()
        self.select_step("opencode")
        self.assert_no_setup_run_controls()
        self.assertNotEqual(
            "done", step_state(self.get_setup(), "opencode"),
            "Schritt 2 war ohne opencode bereits erledigt")

        def opencode_step(payload):
            for step in payload.get("steps") or []:
                if step.get("id") == "opencode":
                    return step
            return {}

        self.ready_marker.write_text("ready", encoding="utf-8")
        self.page.reload()
        self.page.locator("main#nv-main[data-nv-view='setup']").wait_for(
            state="visible", timeout=25000)
        self.wait_server(
            lambda data: opencode_step(data).get("state") == "open"
            and opencode_step(data).get("code") == "opencode_access_missing"
            and (opencode_step(data).get("params") or {}).get("version")
            == FAKE_VERSION,
            timeout=15,
            message="Schritt 2 wurde nach der Installation ohne Zugang "
                    "nicht als offen (opencode_access_missing) erkannt")
        self.assert_no_setup_run_controls()
        status, opencode_body = self.request(
            "GET", "/api/setup/opencode", token=self.token)
        self.assertEqual(200, status, opencode_body)
        self.assertEqual("D", json.loads(opencode_body)["state"],
                         "Ohne Zugang und Modell muss Zustand D vorliegen")
        status, data = self.request("GET", "/api/setup", token=self.token)
        self.assertEqual(200, status)
        data = json.loads(data or "{}")
        entry = opencode_step(data)
        self.assertEqual("open", entry.get("state"),
                         "Schritt 2 darf ohne verbundenen Zugang nicht "
                         "erledigt sein: " + repr(entry))
        self.assertEqual("opencode_access_missing", entry.get("code"), entry)
        self.assertEqual(FAKE_VERSION,
                         (entry.get("params") or {}).get("version"), entry)
        self.assertEqual(FAKE_VERSION, data.get("opencode_version"),
                         "Die erkannte Version fehlt im API-Zustand")
        # Fortschrittszähler und Navigation dürfen den offenen Schritt
        # nicht als erledigt zählen.
        done_steps = [
            step for step in data.get("steps") or []
            if step.get("state") == "done"
        ]
        self.assertEqual(len(done_steps), data.get("done"),
                         "Der Zähler zählt nicht die erledigten Schritte")
        self.assertNotIn("opencode", [step.get("id") for step in done_steps])
        saved = json.loads((self.data_dir / "setup.json").read_text(
            encoding="utf-8"))
        self.assertEqual(FAKE_VERSION, saved.get("opencode_version"),
                         "Die Version wurde nicht in setup.json gespeichert")
        self.select_step("opencode")
        tab = self.page.locator("[role='tab'][data-nv-step='opencode']")
        self.assertEqual(
            "open", tab.get_attribute("data-state"),
            "Die Navigation markiert Schritt 2 ohne Zugang als erledigt")
        self.assertIn(
            FAKE_VERSION,
            self.page.locator("[role='tabpanel'][data-nv-setup-panel]").inner_text(),
            "Die Version wird im Schritt 2 nicht angezeigt")
        self.assert_no_page_errors()

    def test_language_switch_changes_visible_texts_and_keeps_progress(self):
        """Vorbedingung: Assistent mit übersprungenem Schritt 4, Sprache EN.

        Aktion: Sprache im laufenden Ablauf auf DE umstellen.
        Erwartung: alle sichtbaren Assistenten-Texte wechseln sofort, ohne
        Fortschritt zu verlieren; der Abschlussschritt heißt ``Fertig``.
        """
        status, body = self.post_setup("skip", "workspace")
        self.assertEqual(200, status, body)
        self.open_setup()
        self.select_step("workspace")
        self.wait_until(
            lambda: "skipped" in self.state_text("workspace")
            or "übersprungen" in self.state_text("workspace"),
            timeout=15, message="Der Sprung wurde nicht sichtbar")
        en_text = self.visible_setup_text()
        self.assertIn("System check", en_text,
                      "Englische Schrittnamen fehlen: " + repr(en_text))
        self.assertIn("Finish", en_text,
                      "Der Abschlussschritt fehlt: " + repr(en_text))

        self.page.evaluate("() => window.VIBE_I18N && VIBE_I18N.set('de')")
        self.wait_until(
            lambda: "Systemcheck" in self.visible_setup_text(),
            timeout=15, message="Der Sprachwechsel aktualisierte die Texte nicht")
        de_text = self.visible_setup_text()
        self.assertIn("Fertig", de_text,
                      "Deutsche Schrittnamen fehlen: " + repr(de_text))
        self.assertNotEqual(en_text, de_text,
                            "Der Sprachwechsel änderte keine sichtbaren Texte")
        self.assertTrue(
            "skipped" in self.state_text("workspace")
            or "übersprungen" in self.state_text("workspace"),
            "Der Sprachwechsel verlor den gespeicherten Fortschritt")
        self.assert_no_page_errors()


class OpencodeStepUITest(SetupUIBase):
    """ON-2: Der OpenCode-Schritt im Browser, A -> D -> E -> F.

    Die Attrappen-Binaries aus ``SetupUIBase`` bleiben erhalten; der Test
    löst keine echten Modell- oder Netzaufrufe aus. Der Zustand wird über
    die stabile API (``state``/``state_code``) geprüft, die Oberfläche über
    sichtbare Texte und ``data-state``-Attribute.
    """

    CONSENT = (
        "[data-nv-opencode-consent]",
        "[role='dialog']",
        "[role='tabpanel']:has-text('Zustimmen')",
    )
    TEST_REQUEST = (
        "[data-nv-opencode-test-request]",
        "[role='tabpanel'] button:has-text('Testanfrage')",
        "[role='tabpanel'] button:has-text('Test request')",
    )

    def setUp(self):
        super().setUp()
        # Ein normales Profil hat globale Rollen-Agenten. Ohne diese Dateien
        # gäbe es für die Modellwahl kein Ziel, obwohl die Oberfläche F meldet.
        agents = self.root / "home" / ".config" / "opencode" / "agents"
        agents.mkdir(parents=True, exist_ok=True)
        for name, description in (("coder", "Coder"), ("reviewer", "Reviewer")):
            (agents / (name + ".md")).write_text(
                "---\ndescription: %s\nmode: primary\nmodel: -\n---\nTest-Agent %s.\n"
                % (description, name),
                encoding="utf-8",
            )

    def status_items(self):
        return self.page.locator(
            "[data-nv-opencode-status] [data-state],"
            " [data-nv-opencode-status-item][data-state]")

    def panel_shows(self, text):
        """Wahr, wenn der sichtbare OpenCode-Panel den Text enthält."""
        panel = self.page.locator("[role='tabpanel'][data-nv-setup-panel]")
        return (panel.count() > 0 and panel.first.is_visible()
                and text in (panel.first.inner_text() or ""))

    def set_fake_delay(self, models=None, auth=None):
        """Verzögert ``opencode models``/``auth list`` der Attrappe.

        Die Marker enthalten die Wartezeit in Sekunden; ohne Marker antwortet
        die Attrappe sofort. Nur die Rückmeldungs-Fälle legen sie an, damit
        keine anderen Fälle langsamer laufen.
        """
        for marker, value in ((self.models_delay_marker, models),
                              (self.auth_delay_marker, auth)):
            if value is None:
                marker.unlink(missing_ok=True)
            else:
                marker.write_text(str(value), encoding="utf-8")

    def start_panel_sampler(self, success_text):
        """Zeichnet alle 20 ms den Panel-Zustand für die Zeitachse auf.

        Der Sampler läuft im Browser und hält auch kurze Zwischenzustände
        fest: busy-Zeile, Ladezeile, Erfolgsmeldung, „Keine Modelle gefunden.“
        und den Zustandsbuchstaben im Wrapper. Zu den beiden Rückmeldezeilen
        wird zusätzlich die Lage im Viewport festgehalten, damit sichtbar
        gezählte, aber außerhalb des Bildschirms liegende Zeilen auffallen.
        """
        self.page.evaluate("""(successText) => {
          const box = () => document.querySelector(
            "[role='tabpanel'][data-nv-setup-panel]");
          if (window.__nvSampler) clearInterval(window.__nvSampler);
          window.__nvSamples = [];
          const start = performance.now();
          const visible = (node) => !!node && node.getClientRects().length > 0;
          const bounds = (node) => {
            if (!visible(node)) return null;
            const rect = node.getBoundingClientRect();
            return {top: Math.round(rect.top), bottom: Math.round(rect.bottom),
              left: Math.round(rect.left), right: Math.round(rect.right),
              height: Math.round(rect.height)};
          };
          window.__nvSampler = setInterval(() => {
            const panel = box();
            const wrapper = panel && panel.querySelector("[data-nv-opencode]");
            if (!panel || !wrapper) return;
            const text = panel.innerText || "";
            const save = panel.querySelector("[data-nv-opencode-save-key]");
            const buttons = panel.querySelectorAll(
              "[data-nv-opencode-select-model]");
            let modelDisabled = false;
            buttons.forEach((node) => {
              if (node.disabled) modelDisabled = true;
            });
            window.__nvSamples.push({
              t: Math.round(performance.now() - start),
              busy: visible(panel.querySelector("[data-nv-opencode-busy]")),
              loading: visible(
                panel.querySelector("[data-nv-opencode-models-loading]")),
              busyRect: bounds(panel.querySelector("[data-nv-opencode-busy]")),
              loadingRect: bounds(
                panel.querySelector("[data-nv-opencode-models-loading]")),
              viewport: {width: window.innerWidth, height: window.innerHeight},
              savePresent: !!save,
              saveDisabled: !!save && save.disabled,
              modelPresent: buttons.length > 0,
              modelDisabled: modelDisabled,
              noModels: text.indexOf("Keine Modelle gefunden.") !== -1,
              feedback: text.indexOf(successText) !== -1,
              state: wrapper.getAttribute("data-nv-opencode-state") || ""
            });
          }, 20);
        }""", success_text)

    def panel_samples(self):
        return self.page.evaluate("() => window.__nvSamples || []")

    def wait_for_sample(self, predicate, timeout=20,
                        message="Der erwartete Zwischenzustand trat nicht auf"):
        """Wartet auf einen aufgezeichneten Panel-Zustand."""
        deadline = time.time() + timeout
        while time.time() < deadline:
            for sample in self.panel_samples():
                if predicate(sample):
                    return sample
            self.page.wait_for_timeout(100)
        samples = self.panel_samples()
        raise AssertionError(
            message + " (aufgezeichnet: " + str(len(samples)) + " Proben; letzte: "
            + json.dumps(samples[-1] if samples else None, ensure_ascii=False) + ")")

    def assert_sample_in_viewport(self, sample, key, label):
        """Die gemessene Zeile liegt vollständig im sichtbaren Viewport.

        ``getClientRects().length > 0`` gilt auch für Zeilen weit unterhalb des
        Bildschirms; deshalb zählt hier die Lage der Box gegen die gemessene
        Viewport-Höhe und -Breite.
        """
        rect = sample.get(key)
        self.assertIsNotNone(rect, label + " wurde nicht sichtbar gezeichnet")
        viewport = sample.get("viewport") or {}
        height = viewport.get("height") or 0
        width = viewport.get("width") or 0
        self.assertGreater(rect.get("height") or 0, 0,
                           label + " hat keine Höhe: " + json.dumps(sample))
        self.assertGreaterEqual(
            rect["top"], 0,
            label + " beginnt oberhalb des Viewports: " + json.dumps(sample))
        self.assertLessEqual(
            rect["bottom"], height + 1,
            label + " endet unterhalb des Viewports: " + json.dumps(sample))
        self.assertGreaterEqual(
            rect["left"], 0,
            label + " beginnt links außerhalb des Viewports: " + json.dumps(sample))
        self.assertLessEqual(
            rect["right"], width + 1,
            label + " endet rechts außerhalb des Viewports: " + json.dumps(sample))

    def test_opencode_step_walks_a_to_d_to_f_and_keeps_the_model_list_optional(self):
        """Vorbedingung: leerer OpenCode-Schritt, DE, 1400 x 900 px.

        Aktion: Installationszustimmung, Schlüssel speichern, dann die
        eingeklappte optionale Modellliste öffnen und ein freies Modell wählen.
        Erwartung: A -> D -> F bereits ohne Modellwahl (``model.selected``
        leer, Modellliste im Payload), die Liste ist standardmäßig
        eingeklappt, fremde Anbieter sind darin ausgegraut und die Testanfrage
        startet ohne Zustimmung nicht. Fehlerfall: der frühere Blocker E
        ("Wähle ein Modell") oder eine Pflichtauswahl vor F.
        """
        # GH-292: Der frühere Run-Knopf verlangte zusätzlich ein Projekt. Seit
        # GH-340 startet der Assistent keinen Lauf mehr; das Projekt bleibt
        # dennoch nötig, damit F wie in der Praxis erreichbar ist.
        self.create_project_on_disk()
        self.post_language("de")
        self.open_setup()
        self.select_step("opencode")

        before = self.opencode_state()
        self.assertEqual("A", before["state"])
        self.assertEqual(3, self.status_items().count(),
                         "Die Statusleiste zeigt nicht drei Punkte")
        for item in self.status_items().all():
            self.assertIn(item.get_attribute("data-state"), ("ok", "warn", "bad"))

        self.find(*self.INSTALL).click()
        consent = self.find(*self.CONSENT)
        self.assertTrue(consent.is_visible())
        self.find(*self.CONSENT_YES).click()
        # Der npm-Attrappenlauf erzeugt den Marker; der Test tut es
        # deterministisch nach der Zustimmung, ohne ein Paket zu installieren.
        self.ready_marker.write_text("ready", encoding="utf-8")
        self.wait_until(
            lambda: self.opencode_state().get("state") == "D",
            message="Nach der Installation wurde Zustand D nicht erreicht")
        self.assertIn("OpenCode", self.page.locator(
            "[role='tabpanel'][data-nv-setup-panel]").inner_text())
        self.assert_no_setup_run_controls()  # D: kein Zugang

        secret = "sk-" + "OP2E" + "Test" + "Key9876"
        self.find(*self.SECRET_INPUT).fill(secret)
        self.find(*self.SAVE_KEY).click()
        self.wait_until(
            lambda: self.opencode_state().get("state") == "F",
            message="Nach dem Speichern des Schlüssels wurde F nicht erreicht")
        ready = self.opencode_state()
        self.assertEqual("", ready["model"]["selected"],
                         "F verlangt weiterhin eine Modellwahl")
        self.assertIn(OC_FREE_MODEL, [row["id"] for row in ready["models"]],
                      "Die Modellliste fehlt im F-Payload")
        panel_text = self.page.locator(
            "[role='tabpanel'][data-nv-setup-panel]").inner_text()
        self.assertNotIn(secret, panel_text)
        self.assertNotIn(secret, json.dumps(self.opencode_state(), ensure_ascii=False))
        self.assertNotIn("Wähle ein Modell", panel_text,
                         "Der frühere Modell-Blocker ist noch sichtbar")
        self.assert_no_setup_run_controls()  # F: bereit ohne Modellwahl

        # Die Modellliste ist optional und standardmäßig eingeklappt; erst
        # der Schalter macht die Zeilen sichtbar.
        section = self.page.locator("[data-nv-opencode-models-section]")
        self.assertEqual(1, section.count(), "Die Modellliste fehlt")
        self.assertFalse(section.is_visible(),
                         "Die optionale Modellliste ist nicht eingeklappt")
        toggle = self.find("[data-nv-opencode-models-toggle]",
                           "button:has-text('Modelle')",
                           "button:has-text('Models')")
        toggle.click()
        row = self.find(
            "[data-nv-opencode-model-row]:has-text('%s')" % OC_FREE_MODEL,
            "tr:has-text('%s')" % OC_FREE_MODEL,
        )
        self.assertTrue(row.is_visible(), "Die Modellliste öffnete sich nicht")
        foreign = self.find(
            "[data-nv-opencode-model-row]:has-text('%s')" % OC_FOREIGN_MODEL,
            "tr:has-text('%s')" % OC_FOREIGN_MODEL,
        )
        foreign_state = " ".join(filter(None, [
            foreign.get_attribute("aria-disabled") or "",
            foreign.get_attribute("class") or "",
        ])).lower()
        self.assertTrue(
            "disabled" in foreign_state
            or foreign.get_attribute("data-state") in ("warn", "disabled"),
            "Das Modell eines fremden Anbieters ist nicht ausgegraut: "
            + repr(foreign_state))

        # Die Oberfläche übernimmt die F-Antwort asynchron; eine sofortige
        # Klickfolge würde noch im vorherigen POST-Busy-Zustand landen.
        self.page.wait_for_timeout(750)
        self.find(
            "[data-nv-opencode-select-model='%s']" % OC_FREE_MODEL,
            "tr:has-text('%s') button" % OC_FREE_MODEL,
        ).click()
        self.page.wait_for_timeout(500)
        self.wait_until(
            lambda: self.opencode_state().get("state") == "F",
            message="Nach der optionalen Modellwahl wurde F nicht beibehalten")
        self.assert_no_setup_run_controls()

        self.find(*self.TEST_REQUEST).click()
        dialog_text = self.find(*self.CONSENT).inner_text()
        self.assertIn("opencode", dialog_text.lower())
        self.assertTrue(
            "kosten" in dialog_text.lower() or "cost" in dialog_text.lower(),
            "Der Kostenhinweis fehlt im Zustimmungsdialog: " + repr(dialog_text))
        self.assertFalse(
            self.run_log.exists(),
            "Die Testanfrage startete ohne bestätigte Zustimmung")
        self.assert_no_page_errors()

    def _assert_no_test_consent_dialog(self):
        dialog = self.page.locator("[data-nv-opencode-consent='test']")
        self.assertTrue(
            dialog.count() == 0 or not dialog.first.is_visible(),
            "Der Zustimmungsdialog zur Testanfrage ist offen, obwohl kein "
            "nutzbarer Modellaufruf möglich ist")

    def _feedback_text(self, fragment):
        node = self.page.locator(
            ".nv-opencode-feedback:has-text('%s')" % fragment)
        return node.count() > 0 and node.first.is_visible()

    def test_test_request_consent_stays_closed_without_a_selected_model(self):
        """GH-419: Kein gewähltes Modell → kein Zustimmungsdialog (DE).

        Vorbedingung: OpenCode bereit und verbunden (Marker), aber kein
        Modell gewählt (Zustand F ohne Modellwahl). Aktion: „Testanfrage
        senden“. Erwartung: Der Dialog öffnet sich nicht, der Grund
        „Kein Modell gewählt.“ erscheint in der Rückmeldung, und es läuft
        kein Modellaufruf. Fehlerfall: Dialog ohne nutzbares Modell.
        """
        self.ready_marker.write_text("ready", encoding="utf-8")
        self.auth_marker.write_text("ready", encoding="utf-8")
        self.post_language("de")
        self.open_setup()
        self.select_step("opencode")
        self.wait_until(
            lambda: self.opencode_state().get("state") == "F"
            and self.opencode_state().get("model", {}).get("selected") == "",
            message="Zustand F ohne Modellwahl wurde nicht erreicht")

        self.find(*self.TEST_REQUEST).click()

        self.wait_until(
            lambda: self._feedback_text("Kein Modell gewählt."),
            message="Der Grund für die blockierte Testanfrage fehlt")
        self._assert_no_test_consent_dialog()
        self.assertFalse(self.run_log.exists(),
                         "Die Testanfrage lief ohne gewähltes Modell")
        self.assert_no_page_errors()

    def test_test_request_consent_stays_closed_when_provider_not_connected(self):
        """GH-419: Modell eines fremden Anbieters → kein Dialog (DE).

        Vorbedingung: ``opencode`` ist verbunden (Zustand F), aber das
        gewählte Modell gehört zu ``openai``. Aktion: „Testanfrage
        senden“. Erwartung: kein Dialog, die Rückmeldung nennt
        „Anbieter ist nicht verbunden.“, kein Modellaufruf.
        """
        self.ready_marker.write_text("ready", encoding="utf-8")
        self.auth_marker.write_text("ready", encoding="utf-8")
        coder = (self.root / "home" / ".config" / "opencode" / "agents"
                 / "coder.md")
        coder.write_text(
            coder.read_text(encoding="utf-8").replace(
                "model: -", "model: " + OC_FOREIGN_MODEL),
            encoding="utf-8")
        self.post_language("de")
        self.open_setup()
        self.select_step("opencode")
        self.wait_until(
            lambda: self.opencode_state().get("state") == "F"
            and self.opencode_state().get("model", {}).get("selected")
            == OC_FOREIGN_MODEL,
            message="F mit fremdem Wahlmodell wurde nicht erreicht")

        self.find(*self.TEST_REQUEST).click()

        self.wait_until(
            lambda: self._feedback_text("Anbieter ist nicht verbunden."),
            message="Der Grund für die blockierte Testanfrage fehlt")
        self._assert_no_test_consent_dialog()
        self.assertFalse(self.run_log.exists(),
                         "Die Testanfrage lief ohne verbundenen Anbieter")
        self.assert_no_page_errors()

    def test_failed_add_and_select_sync_shows_warning_in_de(self):
        """GH-419: Fehlgeschlagener Store-Sync wird sichtbar gewarnt (DE).

        Vorbedingung: Der Attrappen-Import scheitert (Marker). Aktion:
        Schlüssel speichern, danach einen zweiten Schlüssel über die API
        anlegen (Import wieder ok) und im Tresor den ersten Eintrag bei
        erneutem Importfehler auswählen. Erwartung: Beide Male steht die
        Warnung mit „fehlgeschlagen“ im Panel, das Geheimnis nie.
        Fehlerfall: Stilles „gespeichert“, obwohl OpenCode den Schlüssel
        nicht kennt.
        """
        self.ready_marker.write_text("ready", encoding="utf-8")
        self.import_fail_marker.write_text("fail", encoding="utf-8")
        self.post_language("de")
        self.open_setup()
        self.select_step("opencode")
        self.wait_until(
            lambda: self.opencode_state().get("state") == "D",
            message="Zustand D wurde nicht erreicht")
        secret = "sk-" + "SYNC" + "Fail" + "Key4321"
        self.find(*self.SECRET_INPUT).fill(secret)
        self.find(*self.SAVE_KEY).click()
        warning = self.page.locator("[data-nv-opencode-sync-warning]")
        self.wait_until(
            lambda: warning.is_visible() and "fehlgeschlagen" in (
                warning.first.inner_text() or ""),
            message="Die Sync-Warnung nach add_key fehlt")
        self.assertNotIn(secret, self.panel_text())

        # Zweiter Eintrag über die API (Import jetzt erfolgreich).
        self.import_fail_marker.unlink(missing_ok=True)
        status, body = self.request(
            "POST", "/api/setup/opencode",
            {"action": "add_key", "provider": "opencode",
             "secret": "sk-" + "SECO" + "ndKe" + "y98765"},
            self.token)
        self.assertEqual(200, status, body)
        answer = json.loads(body)
        self.assertEqual({"ok": True}, {"ok": answer.get("sync", {}).get("ok")},
                         "Der zweite add_key-Sync meldet keinen Erfolg: " + body)
        self.wait_until(
            lambda: (self.opencode_state().get("vault", {}).get("selected") or {})
            .get("name") == "opencode-2",
            message="Der zweite Eintrag wurde nicht ausgewählt")

        # Jetzt den ersten Eintrag bei erneutem Importfehler auswählen.
        self.import_fail_marker.write_text("fail", encoding="utf-8")
        select_first = self.page.locator(
            "[data-nv-opencode-select-key='opencode']")
        self.wait_until(
            lambda: select_first.is_visible() and select_first.is_enabled(),
            message="Die Auswahl des ersten Eintrags ist nicht erreichbar")
        select_first.click()
        self.wait_until(
            lambda: warning.is_visible() and "fehlgeschlagen" in (
                warning.first.inner_text() or ""),
            message="Die Sync-Warnung nach select_key fehlt")
        self.assert_no_page_errors()

    def test_failed_add_sync_shows_warning_in_en(self):
        """GH-419: Fehlgeschlagener Store-Sync wird sichtbar gewarnt (EN)."""
        self.ready_marker.write_text("ready", encoding="utf-8")
        self.import_fail_marker.write_text("fail", encoding="utf-8")
        self.post_language("en")
        self.open_setup()
        self.select_step("opencode")
        self.wait_until(
            lambda: self.opencode_state().get("state") == "D",
            message="State D was not reached")
        secret = "sk-" + "SYNC" + "Fail" + "Key4321"
        self.find(*self.SECRET_INPUT).fill(secret)
        self.find(*self.SAVE_KEY).click()
        warning = self.page.locator("[data-nv-opencode-sync-warning]")
        self.wait_until(
            lambda: warning.is_visible() and "failed" in (
                warning.first.inner_text() or ""),
            message="The sync warning after add_key is missing")
        self.assertNotIn(secret, self.panel_text())
        self.assert_no_page_errors()

    def assert_no_tested_version_ui(self, text):
        """Keine Versionsabweichungs-Anzeige und keine gepinnte Aktion.

        Geprüft wird das sichtbare Panel (kein „ungeprüfte Version“ /
        „untested version“, keine „getestete Version installieren“-
        Beschriftung) und das Fehlen des Legacy-Elements der früheren
        Aktion. Fehlerfall: die entfallene Anzeige/Aktion ist zurück.
        """
        self.assertNotIn("ungeprüfte Version", text)
        self.assertNotIn("untested version", text.lower())
        self.assertNotIn("Getestete Version installieren", text)
        self.assertNotIn("Install tested version", text)
        self.assertEqual(
            0, self.page.locator(
                "[data-nv-opencode-install-tested]").count(),
            "Die Aktion „getestete Version installieren“ darf es "
            "nicht geben")

    def assert_no_tested_version_fields(self):
        """Der API-Payload trägt keine Felder einer geprüften Version."""
        state = self.opencode_state()
        for field in ("tested_version", "version_tested", "local_install"):
            self.assertNotIn(
                field, state["opencode"],
                "Feld %s darf es im Payload nicht geben: %s"
                % (field, json.dumps(state["opencode"], ensure_ascii=False)))
        return state

    def test_any_version_is_installed_ok_without_a_version_hint(self):
        """Vorbedingung: Attrappe meldet 2.6.0 (beliebige Version), DE,
        verbunden.

        Erwartung: Der OpenCode-Schritt zeigt die Version 2.6.0, der
        Installiert-Punkt ist grün (``ok``) wie bei jeder anderen Version,
        es gibt keinen Hinweis auf eine ungeprüfte/abweichende Version
        und keine Aktion „getestete Version installieren“; API-Zustand F
        und der nächste Schritt bleibt anwählbar. Fehlerfall: 2.6.0 wird
        gelb (``warn``) als ungeprüft markiert oder mit einer gepinnten
        Downgrade-Aktion beworben.
        """
        self.version_file.write_text(ARBITRARY_VERSION + "\n", encoding="utf-8")
        self.ready_marker.write_text("ready", encoding="utf-8")
        self.auth_marker.write_text("ready", encoding="utf-8")
        self.post_language("de")
        self.open_setup()
        self.select_step("opencode")
        self.wait_until(
            lambda: self.opencode_state().get("opencode", {}).get("version")
            == ARBITRARY_VERSION,
            timeout=25, message="Die Version 2.6.0 wurde nicht erkannt")
        self.wait_until(
            lambda: self.installed_status_state() == "ok", timeout=15,
            message="Der Installiert-Punkt ist bei Version 2.6.0 "
                    "nicht grün (ok)")

        text = self.panel_text()
        self.assertIn(ARBITRARY_VERSION, text)
        self.assert_no_tested_version_ui(text)
        self.assertEqual("ok", self.installed_status_state())
        state = self.assert_no_tested_version_fields()
        self.assertEqual("F", state["state"],
                         json.dumps(state, ensure_ascii=False))
        self.assertEqual(ARBITRARY_VERSION, state["opencode"]["version"])
        # Kein Blockieren: der nächste Schritt bleibt anwählbar.
        self.select_step("vibe_agent")
        self.assert_no_page_errors()

    def test_unknown_version_shows_no_version_hint(self):
        """Vorbedingung: Attrappe antwortet ohne lesbare Version, DE.

        Erwartung: Das Panel meldet „Version unbekannt“, es erscheint
        keinerlei Versionsabweichungs-Hinweis und keine gepinnte Aktion,
        der Payload trägt keine Tested-Felder und der Zustand bleibt
        unverändert B. Fehlerfall: aus der unbekannten Version wird ein
        abweichender Versionshinweis abgeleitet.
        """
        self.version_file.write_text("unbekannt\n", encoding="utf-8")
        self.ready_marker.write_text("ready", encoding="utf-8")
        self.post_language("de")
        self.open_setup()
        self.select_step("opencode")
        self.wait_until(
            lambda: self.opencode_state().get("state") == "B"
            and self.opencode_state().get("opencode", {}).get("version") == "",
            timeout=25, message="Die unbekannte Version wurde nicht als B erkannt")
        self.wait_until(
            lambda: self.panel_shows("Version unbekannt"), timeout=20,
            message="„Version unbekannt“ fehlt im Panel")

        text = self.panel_text()
        self.assert_no_tested_version_ui(text)
        state = self.assert_no_tested_version_fields()
        self.assertEqual("B", state["state"],
                         json.dumps(state, ensure_ascii=False))
        self.assert_no_page_errors()

    def test_any_version_is_installed_ok_without_a_version_hint_in_en(self):
        """Vorbedingung: Attrappe meldet 2.6.0 (beliebige Version), EN,
        verbunden.

        Erwartung: wie auf Deutsch — Installiert-Punkt ``ok``, keine
        „untested version“-Anzeige und keine „Install tested version“-
        Aktion (EN wie DE), API-Zustand F ohne Tested-Felder. Fehlerfall:
        die englische Oberfläche markiert 2.6.0 als ungeprüft.
        """
        self.version_file.write_text(ARBITRARY_VERSION + "\n", encoding="utf-8")
        self.ready_marker.write_text("ready", encoding="utf-8")
        self.auth_marker.write_text("ready", encoding="utf-8")
        self.post_language("en")
        self.open_setup()
        self.select_step("opencode")
        self.wait_until(
            lambda: self.opencode_state().get("opencode", {}).get("version")
            == ARBITRARY_VERSION,
            timeout=25, message="Die Version 2.6.0 wurde nicht erkannt")
        self.wait_until(
            lambda: self.installed_status_state() == "ok", timeout=15,
            message="Der Installiert-Punkt ist bei Version 2.6.0 "
                    "nicht grün (ok)")

        text = self.panel_text()
        self.assertIn(ARBITRARY_VERSION, text)
        self.assert_no_tested_version_ui(text)
        self.assertEqual("ok", self.installed_status_state())
        state = self.assert_no_tested_version_fields()
        self.assertEqual("F", state["state"],
                         json.dumps(state, ensure_ascii=False))
        self.assert_no_page_errors()

    def test_any_version_without_provider_is_ok_and_hint_free(self):
        """Vorbedingung: Attrappe meldet 2.6.0, DE, frisch installiert
        aber noch kein Anbieter verbunden (Zustand D, kein Auth-Marker)
        — der Weg direkt nach der Installation.

        Erwartung: auch vor dem Verbinden eines Anbieters ist der
        Installiert-Punkt ``ok``, es gibt keinen Versionshinweis und
        keine gepinnte Aktion, der Payload trägt keine Tested-Felder
        und der Zustand bleibt D (keine Blockade). Fehlerfall: Erklärung
        oder Downgrade-Aktion erscheinen schon im Zustand D.
        """
        self.version_file.write_text(ARBITRARY_VERSION + "\n", encoding="utf-8")
        self.ready_marker.write_text("ready", encoding="utf-8")
        self.auth_marker.unlink(missing_ok=True)
        self.post_language("de")
        self.open_setup()
        self.select_step("opencode")
        self.wait_until(
            lambda: self.opencode_state().get("opencode", {}).get("version")
            == ARBITRARY_VERSION,
            timeout=25, message="Die Version 2.6.0 wurde nicht erkannt")
        self.assertEqual(
            "D", self.opencode_state()["state"],
            "Ohne Anbieter muss der Zustand D sein: "
            + json.dumps(self.opencode_state(), ensure_ascii=False))
        self.wait_until(
            lambda: self.installed_status_state() == "ok", timeout=15,
            message="Der Installiert-Punkt ist bei Version 2.6.0 "
                    "ohne Anbieter nicht grün (ok)")

        text = self.panel_text()
        self.assertIn(ARBITRARY_VERSION, text)
        self.assert_no_tested_version_ui(text)
        self.assertEqual("ok", self.installed_status_state())
        state = self.assert_no_tested_version_fields()
        self.assertEqual("D", state["state"],
                         json.dumps(state, ensure_ascii=False))
        self.assert_no_page_errors()

    def test_saving_a_key_reacts_immediately_and_loads_models_with_feedback(self):
        """Vorbedingung: Zustand D (OpenCode bereit, kein Zugang), DE.

        Aktion: ``opencode auth list`` und ``opencode models`` antworten
        verzögert (0,5 s / 2,5 s), dann Schlüssel speichern. Erwartung: der
        Speichern-Knopf ist während des POST gesperrt und die Zeile
        ``data-nv-opencode-busy`` sichtbar; danach erscheint
        ``data-nv-opencode-models-loading``, „Keine Modelle gefunden.“
        erscheint währenddessen nicht und die Erfolgsmeldung steht schon vor
        dem Ende des Nachladens; erst der frische Zustand F mit Modellzeilen
        ersetzt die Ladezeile. Fehlerfall: der Klick wirkt sekundenlang
        wirkungslos, es fehlt die Rückmeldung oder eine leere Modellliste
        blinkt auf.
        """
        self.ready_marker.write_text("ready", encoding="utf-8")
        self.post_language("de")
        self.open_setup()
        self.select_step("opencode")
        self.wait_until(
            lambda: self.opencode_state().get("state") == "D", timeout=25,
            message="Der Schlüsselbereich (Zustand D) erschien nicht")
        self.set_fake_delay(models="2.5", auth="0.5")
        self.start_panel_sampler("Schlüssel gespeichert.")

        secret = "sk-" + "GH336" + "Save" + "Key1234"
        self.find(*self.SECRET_INPUT).fill(secret)
        clicked_at = time.time()
        self.find(*self.SAVE_KEY).click()

        busy = self.wait_for_sample(
            lambda sample: sample["busy"] and sample["saveDisabled"],
            timeout=15,
            message="Kein sichtbarer busy-Zustand mit gesperrtem Speichern")
        self.assertTrue(busy["savePresent"],
                        "Der Speichern-Knopf verschwand während des POST")
        loading = self.wait_for_sample(
            lambda sample: sample["loading"], timeout=15,
            message="Keine sichtbare Ladezeile data-nv-opencode-models-loading")
        self.assertLessEqual(
            time.time() - clicked_at, 2.5,
            "Die Ladezeile erschien erst nach mehr als 2,5 s")
        self.assertNotEqual("F", loading["state"],
                            "Die Ladezeile erscheint erst mit dem fertigen Zustand")
        self.wait_for_sample(
            lambda sample: sample["feedback"] and sample["loading"], timeout=20,
            message="Die Erfolgsmeldung erscheint erst nach dem Nachladen")
        self.assertIn("Schlüssel gespeichert.",
                      self.page.locator(
                          "[role='tabpanel'][data-nv-setup-panel]").inner_text())

        self.set_fake_delay()
        self.wait_until(
            lambda: self.opencode_state().get("state") == "F", timeout=30,
            message="Nach dem Speichern wurde Zustand F nicht erreicht")
        self.wait_until(
            lambda: self.page.locator(
                "[data-nv-opencode-models-loading]").count() == 0, timeout=30,
            message="Die Ladezeile verschwand nicht nach dem Nachladen")
        self.wait_until(
            lambda: self.page.locator(
                "[data-nv-opencode-model-row='%s']" % OC_FREE_MODEL).count() > 0,
            timeout=30,
            message="Die Modellzeilen fehlen nach dem Nachladen")

        self.assertEqual(
            0, self.page.locator("[data-nv-opencode-busy]").count(),
            "Die busy-Zeile bleibt nach der Aktion stehen")
        samples = self.panel_samples()
        offenders = [sample for sample in samples
                     if sample["loading"] and sample["noModels"]]
        self.assertEqual(
            [], offenders,
            "Während des Nachladens erscheint „Keine Modelle gefunden.“: "
            + json.dumps(offenders[:3], ensure_ascii=False))
        panel_text = self.page.locator(
            "[role='tabpanel'][data-nv-setup-panel]").inner_text()
        self.assertNotIn(secret, panel_text)
        self.assertNotIn(secret, json.dumps(self.opencode_state(), ensure_ascii=False))
        self.assert_no_page_errors()

    def test_busy_feedback_starts_before_the_saved_answer(self):
        """Vorbedingung: Zustand D, ``opencode auth list`` wartet 0,5 s, DE.

        Aktion: Schlüssel speichern, während der Sampler die Zeitachse
        aufzeichnet. Erwartung: die busy-Zeile erscheint in einer Probe ohne
        Erfolgsmeldung; erst eine spätere Probe trägt „Schlüssel gespeichert.“.
        Fehlerfall: der Klick wirkt bis zur Antwort wirkungslos, die
        Rückmeldung erscheint also nicht vor der Antwort.
        """
        self.ready_marker.write_text("ready", encoding="utf-8")
        self.post_language("de")
        self.open_setup()
        self.select_step("opencode")
        self.wait_until(
            lambda: self.opencode_state().get("state") == "D", timeout=25,
            message="Der Schlüsselbereich (Zustand D) erschien nicht")
        self.set_fake_delay(auth="0.5")
        self.start_panel_sampler("Schlüssel gespeichert.")

        secret = "sk-" + "GH336" + "Order" + "Key1234"
        self.find(*self.SECRET_INPUT).fill(secret)
        self.find(*self.SAVE_KEY).click()

        busy = self.wait_for_sample(
            lambda sample: sample["busy"], timeout=15,
            message="Keine sichtbare busy-Zeile während des POST")
        self.assertFalse(
            busy["feedback"],
            "Die Erfolgsmeldung stand schon in der ersten busy-Probe: "
            + json.dumps(busy, ensure_ascii=False))
        self.wait_for_sample(
            lambda sample: sample["feedback"], timeout=20,
            message="Die Erfolgsmeldung erschien nicht")

        samples = self.panel_samples()
        first_busy = min(sample["t"] for sample in samples if sample["busy"])
        first_feedback = min(sample["t"] for sample in samples
                             if sample["feedback"])
        self.assertLess(
            first_busy, first_feedback,
            "Die busy-Zeile erscheint erst mit der Erfolgsmeldung (busy %s ms, "
            "Meldung %s ms)" % (first_busy, first_feedback))

        self.set_fake_delay()
        self.wait_until(
            lambda: self.opencode_state().get("state") == "F", timeout=30,
            message="Nach dem Speichern wurde Zustand F nicht erreicht")
        self.assert_no_page_errors()

    def test_busy_and_loading_lines_are_visible_at_390px(self):
        """Vorbedingung: Zustand F, 390 x 844 px, DE, verzögerte Antworten.

        Aktion: einen zweiten Schlüssel speichern (POST 2 s, Modellliste 2,5 s)
        und die Lage der Rückmeldezeilen im Sampler messen. Erwartung: die
        busy-Zeile und die Ladezeile liegen während ihrer Anzeige vollständig
        im sichtbaren Viewport, ohne dass zusätzlich gescrollt wird.
        Fehlerfall: die Zeilen werden unterhalb des langen Zustandskörpers
        angehängt und sind nur durch Scrollen erreichbar.
        """
        self.ready_marker.write_text("ready", encoding="utf-8")
        self.auth_marker.write_text("ready", encoding="utf-8")
        self.page.set_viewport_size({"width": 390, "height": 844})
        self.post_language("de")
        self.open_setup()
        self.select_step("opencode")
        self.wait_until(
            lambda: self.opencode_state().get("state") == "F", timeout=25,
            message="Der OpenCode-Schritt wurde nicht bereit")
        self.set_fake_delay(auth="2.0", models="2.5")
        self.start_panel_sampler("Schlüssel gespeichert.")

        secret = "sk-" + "GH336" + "View" + "Key1234"
        self.find(*self.SECRET_INPUT).fill(secret)
        self.find(*self.SAVE_KEY).click()

        busy = self.wait_for_sample(
            lambda sample: sample["busy"], timeout=15,
            message="Keine sichtbare busy-Zeile während des POST")
        self.assert_sample_in_viewport(busy, "busyRect",
                                       "Die busy-Zeile bei 390 px")

        loading = self.wait_for_sample(
            lambda sample: sample["loading"], timeout=20,
            message="Keine sichtbare Ladezeile während des Nachladens")
        self.assert_sample_in_viewport(loading, "loadingRect",
                                       "Die Ladezeile bei 390 px")

        self.set_fake_delay()
        self.wait_until(
            lambda: self.page.locator(
                "[data-nv-opencode-models-loading]").count() == 0, timeout=30,
            message="Die Ladezeile verschwand nicht nach dem Nachladen")
        self.assert_no_page_errors()

    def test_save_and_model_choice_are_disabled_while_the_model_list_reloads(self):
        """Vorbedingung: Zustand F mit Modellliste, DE, verzögerte Modellliste.

        Aktion: einen zweiten Schlüssel speichern und während des Nachladens
        ein zusätzliches Modell in der Attrappe freischalten. Erwartung:
        solange ``data-nv-opencode-models-loading`` sichtbar ist, sind der
        Speichern-Knopf und alle Modellwahl-Knöpfe gesperrt (kein zweiter
        Schreibvorgang); nach dem Nachladen verschwindet die Ladezeile und die
        Tabelle zeigt die frische Liste samt neuem Modell. Fehlerfall: ein
        zweiter Schreibvorgang startet während des Nachladens oder die
        Oberfläche behält die alte Modellliste.
        """
        self.ready_marker.write_text("ready", encoding="utf-8")
        self.auth_marker.write_text("ready", encoding="utf-8")
        self.post_language("de")
        self.open_setup()
        self.select_step("opencode")
        self.wait_until(
            lambda: self.opencode_state().get("state") == "F", timeout=25,
            message="Der OpenCode-Schritt wurde nicht bereit")
        toggle = self.find("[data-nv-opencode-models-toggle]")
        if toggle.get_attribute("aria-expanded") != "true":
            toggle.click()
        self.assertTrue(
            self.find("[data-nv-opencode-select-model='%s']"
                      % OC_FREE_MODEL).is_visible(),
            "Das nutzbare Modell ist nicht wählbar")
        self.set_fake_delay(auth="0.3", models="2.5")
        self.start_panel_sampler("Schlüssel gespeichert.")

        secret = "sk-" + "GH336" + "Concurrency" + "Key1234"
        self.find(*self.SECRET_INPUT).fill(secret)
        self.find(*self.SAVE_KEY).click()
        # Das neue Modell erscheint erst im Zustand nach dem Nachladen; die
        # vorherige Antwort kennt es noch nicht.
        self.models_extra_marker.write_text("extra", encoding="utf-8")

        loading = self.wait_for_sample(
            lambda sample: sample["loading"] and sample["savePresent"]
            and sample["modelPresent"],
            timeout=20,
            message="Kein Ladezustand mit Speichern- und Modellwahl-Knopf")
        self.assertTrue(
            loading["saveDisabled"],
            "Der Speichern-Knopf bleibt während des Nachladens aktiv: "
            + json.dumps(loading, ensure_ascii=False))
        self.assertTrue(
            loading["modelDisabled"],
            "Die Modellwahl bleibt während des Nachladens aktiv: "
            + json.dumps(loading, ensure_ascii=False))

        samples = self.panel_samples()
        self.assertEqual(
            [],
            [sample for sample in samples
             if sample["loading"] and sample["savePresent"]
             and not sample["saveDisabled"]],
            "Während des Nachladens kann ein zweiter Schlüssel gespeichert werden")
        self.assertEqual(
            [],
            [sample for sample in samples
             if sample["loading"] and sample["modelPresent"]
             and not sample["modelDisabled"]],
            "Während des Nachladens kann eine zweite Modellwahl starten")

        self.set_fake_delay()
        self.wait_until(
            lambda: self.page.locator(
                "[data-nv-opencode-models-loading]").count() == 0, timeout=30,
            message="Die Ladezeile verschwand nicht nach dem Nachladen")
        fresh_row = "[data-nv-opencode-model-row='opencode/extra-test']"
        self.wait_until(
            lambda: self.page.locator(fresh_row).count() > 0, timeout=30,
            message="Die Oberfläche zeigt nach dem Nachladen nicht die frische "
                    "Modellliste (neues Modell fehlt)")
        rows = self.page.eval_on_selector_all(
            "[data-nv-opencode-model-row]",
            "nodes => nodes.map((node) => "
            "node.getAttribute('data-nv-opencode-model-row'))")
        fresh = self.opencode_state()
        self.assertEqual(
            {row["id"] for row in fresh["models"]}, set(rows),
            "Die Oberfläche zeigt nicht die Modellliste des frischen GET-Zustands")
        self.assertEqual(
            "F", self.page.locator(
                "[role='tabpanel'][data-nv-setup-panel] [data-nv-opencode]"
            ).get_attribute("data-nv-opencode-state"),
            "Der Zustand nach dem Nachladen ist nicht F")
        self.assert_no_page_errors()

    def test_no_models_message_is_suppressed_while_the_model_list_reloads(self):
        """Vorbedingung: Zustand F mit verbundenem Anbieter, aber scheiternder
        Modellliste; die Modellliste ist aufgeklappt und zeigt die Meldung.

        Aktion: einen zweiten Schlüssel speichern, während die Modellliste
        verzögert antwortet; das Scheitern wird während der Wartezeit behoben.
        Erwartung: solange die Ladezeile sichtbar ist, erscheint „Keine Modelle
        gefunden.“ in keiner Probe; nach dem Nachladen stehen die Modellzeilen
        der nun erfolgreichen Liste da. Fehlerfall: die leere Liste blitzt
        während des Nachladens als „Keine Modelle gefunden.“ auf oder die
        Oberfläche bleibt bei der leeren Liste.
        """
        self.ready_marker.write_text("ready", encoding="utf-8")
        self.auth_marker.write_text("ready", encoding="utf-8")
        self.models_fail_marker.write_text("fail", encoding="utf-8")
        self.post_language("de")
        self.open_setup()
        self.select_step("opencode")
        self.wait_until(
            lambda: self.opencode_state().get("state") == "F", timeout=25,
            message="Der OpenCode-Schritt wurde nicht bereit")
        toggle = self.find("[data-nv-opencode-models-toggle]")
        if toggle.get_attribute("aria-expanded") != "true":
            toggle.click()
        panel = self.page.locator("[role='tabpanel'][data-nv-setup-panel]")
        self.wait_until(
            lambda: "Keine Modelle gefunden." in panel.inner_text(), timeout=10,
            message="Die Meldung der leeren Modellliste ist nicht erreichbar")

        self.set_fake_delay(models="2.5")
        self.start_panel_sampler("Schlüssel gespeichert.")
        # Erst die Ausgangslage aufzeichnen: die Meldung ist sichtbar, weil
        # nicht nachgeladen wird.
        self.page.wait_for_timeout(150)

        secret = "sk-" + "GH336" + "Empty" + "Key1234"
        self.find(*self.SECRET_INPUT).fill(secret)
        self.find(*self.SAVE_KEY).click()

        self.wait_for_sample(
            lambda sample: sample["loading"], timeout=20,
            message="Keine sichtbare Ladezeile während des Nachladens")
        # Der Nachladebefehl wartet noch; ab jetzt liefert die Attrappe Modelle.
        self.models_fail_marker.unlink(missing_ok=True)
        self.set_fake_delay()
        self.wait_until(
            lambda: self.page.locator(
                "[data-nv-opencode-models-loading]").count() == 0, timeout=30,
            message="Die Ladezeile verschwand nicht nach dem Nachladen")
        self.wait_until(
            lambda: self.page.locator(
                "[data-nv-opencode-model-row='%s']" % OC_FREE_MODEL).count() > 0,
            timeout=30,
            message="Die Modellzeilen fehlen nach dem erfolgreichen Nachladen")

        samples = self.panel_samples()
        self.assertTrue(
            any(sample["noModels"] and not sample["loading"]
                for sample in samples),
            "Die Meldung war vor dem Nachladen nicht sichtbar; die Unterdrückung "
            "wäre nicht belegt (aufgezeichnet: " + str(len(samples)) + ")")
        self.assertTrue(
            any(sample["loading"] for sample in samples),
            "Keine Lade-Probe aufgezeichnet")
        offenders = [sample for sample in samples
                     if sample["loading"] and sample["noModels"]]
        self.assertEqual(
            [], offenders,
            "Während des Nachladens erscheint „Keine Modelle gefunden.“: "
            + json.dumps(offenders[:3], ensure_ascii=False))
        self.assertNotIn("Keine Modelle gefunden.", panel.inner_text())
        self.assert_no_page_errors()

    def test_selecting_a_model_shows_busy_and_saved_feedback_before_the_refresh(self):
        """Vorbedingung: Zustand F mit nutzbarem Modell, DE.

        Aktion: ``opencode models`` antwortet verzögert (2,5 s), dann ein Modell
        wählen. Erwartung: die Modellwahl ist während des POST gesperrt und die
        Zeile ``data-nv-opencode-busy`` sichtbar; die Erfolgsmeldung mit der
        Zahl der aktualisierten Agenten („Modell gespeichert: …“ mit
        Singular/Plural) steht bereits, während die Ladezeile der Modellliste
        noch läuft; danach zeigt
        der frische Zustand F das gewählte Modell. Fehlerfall: der Klick wirkt
        wirkungslos oder die Meldung kommt erst nach dem Neuladen.
        """
        self.ready_marker.write_text("ready", encoding="utf-8")
        self.auth_marker.write_text("ready", encoding="utf-8")
        self.post_language("de")
        self.open_setup()
        self.select_step("opencode")
        self.wait_until(
            lambda: self.opencode_state().get("state") == "F", timeout=25,
            message="Der OpenCode-Schritt wurde nicht bereit")
        toggle = self.find("[data-nv-opencode-models-toggle]")
        if toggle.get_attribute("aria-expanded") != "true":
            toggle.click()
        selection = "[data-nv-opencode-select-model='%s']" % OC_FREE_MODEL
        self.assertTrue(self.find(selection).is_visible(),
                        "Das nutzbare Modell ist nicht wählbar")

        self.set_fake_delay(models="2.5", auth="0.5")
        self.start_panel_sampler("Modell gespeichert:")
        self.page.locator(selection).click()

        self.wait_for_sample(
            lambda sample: sample["busy"] and sample["modelDisabled"],
            timeout=15,
            message="Kein sichtbarer busy-Zustand mit gesperrter Modellwahl")
        self.wait_for_sample(
            lambda sample: sample["feedback"] and sample["loading"], timeout=25,
            message="Die Erfolgsmeldung „Modell gespeichert: …“ erscheint erst "
            "nach dem Nachladen")

        self.set_fake_delay()
        self.wait_until(
            lambda: self.opencode_state().get("model", {}).get("selected")
            == OC_FREE_MODEL, timeout=30,
            message="Der frische Zustand kennt die Modellwahl nicht")
        self.wait_until(
            lambda: self.page.locator(
                "[data-nv-opencode-models-loading]").count() == 0, timeout=30,
            message="Die Ladezeile verschwand nicht nach dem Nachladen")
        self.assertEqual(
            0, self.page.locator("[data-nv-opencode-busy]").count(),
            "Die busy-Zeile bleibt nach der Aktion stehen")
        samples = self.panel_samples()
        self.assertEqual(
            [], [sample for sample in samples
                 if sample["loading"] and sample["noModels"]],
            "Während des Nachladens erscheint „Keine Modelle gefunden.“")
        self.assertRegex(
            self.page.locator(
                "[role='tabpanel'][data-nv-setup-panel]").inner_text(),
            r"Modell gespeichert: (1 Agent|[0-9]+ Agenten) aktualisiert\.",
        )
        self.assert_no_page_errors()

    def test_model_save_shows_new_model_and_server_state_wins_after_refresh(self):
        """Vorbedingung: Zustand F ohne gewähltes Modell, DE.

        Aktion: Ein Modell wählen; der ``select_model``-POST antwortet
        schlank mit ``{ok: true, refresh: true}`` (``page.route``), das
        nachfolgende GET ``/api/setup/opencode`` wird um 4 s verzögert
        und liefert danach einen abweichenden Serverstand.
        Erwartung: Sofort nach dem POST steht „Modell gespeichert.“, ein
        sichtbarer Aktualisierungshinweis läuft („Modelle werden
        geladen …“ bzw. ``[data-nv-setup-updating]``) und der Status
        „Modell“ nennt bereits das neu gewählte Modell statt
        „Kein Modell gewählt“; nach dem GET gilt der Serverstand.
        Fehlerfall: Der Status zeigt bis zum GET das alte Modell.
        """
        self.ready_marker.write_text("ready", encoding="utf-8")
        self.auth_marker.write_text("ready", encoding="utf-8")
        self.post_language("de")
        self.open_setup()
        self.select_step("opencode")
        self.wait_until(
            lambda: self.opencode_state().get("state") == "F", timeout=25,
            message="Der OpenCode-Schritt wurde nicht bereit")
        toggle = self.find("[data-nv-opencode-models-toggle]")
        if toggle.get_attribute("aria-expanded") != "true":
            toggle.click()
        selection = "[data-nv-opencode-select-model='%s']" % OC_FREE_MODEL
        self.assertTrue(self.find(selection).is_visible(),
                        "Das nutzbare Modell ist nicht wählbar")

        def model_status_text():
            item = self.page.locator(
                "[data-nv-opencode-status-item='model']")
            return (item.first.inner_text() or "") if item.count() else ""

        self.assertIn("Kein Modell gewählt", model_status_text(),
                      "Vorbedingung: kein Modell ist gewählt: "
                      + repr(model_status_text()))

        fresh = json.loads(json.dumps(self.opencode_state()))
        fresh["model"]["selected"] = "opencode/extra-test"
        posts = []
        gets = []

        def route_opencode(route):
            request = route.request
            if "/api/setup/opencode" not in request.url:
                route.continue_()
                return
            if request.method == "POST":
                try:
                    payload = json.loads(request.post_data or "{}")
                except ValueError:
                    payload = {}
                if payload.get("action") == "select_model":
                    posts.append(payload)
                    route.fulfill(
                        status=200, content_type="application/json",
                        body=json.dumps({"ok": True, "refresh": True}))
                    return
                route.continue_()
                return
            if request.method == "GET":
                gets.append(request.url)
                if len(gets) == 1:
                    time.sleep(4)
                route.fulfill(
                    status=200, content_type="application/json",
                    body=json.dumps(fresh, ensure_ascii=False))
                return
            route.continue_()

        self.page.route("**/api/setup/opencode", route_opencode)
        self.page.evaluate("""() => {
          window.__nvModelSamples = [];
          const vis = n => !!n && n.getClientRects().length > 0;
          const upd = () => document.querySelector(
            '[data-nv-setup-updating]');
          window.__nvModelTimer = setInterval(() => {
            const panel = document.querySelector(
              "[role='tabpanel'][data-nv-setup-panel]");
            if (!panel) return;
            const text = panel.innerText || '';
            const item = panel.querySelector(
              "[data-nv-opencode-status-item='model']");
            const loading = panel.querySelector(
              '[data-nv-opencode-models-loading]');
            window.__nvModelSamples.push({
              feedback: text.indexOf('Modell gespeichert.') !== -1,
              updatingVisible: vis(upd()) || vis(loading),
              updatingText: ((upd() && vis(upd())) ? (upd().innerText || '') : '')
                + ((loading && vis(loading)) ? (loading.innerText || '') : ''),
              modelStatus: item ? (item.innerText || '') : ''
            });
          }, 20);
        }""")

        def samples():
            return self.page.evaluate("() => window.__nvModelSamples || []")

        def updating_now():
            return self.page.evaluate("""() => {
              const vis = n => !!n && n.getClientRects().length > 0;
              return vis(document.querySelector('[data-nv-setup-updating]'))
                || vis(document.querySelector(
                  '[data-nv-opencode-models-loading]'));
            }""")

        self.page.locator(selection).click()
        self.wait_until(
            lambda: any(
                sample["feedback"] and sample["updatingVisible"]
                and OC_FREE_MODEL in sample["modelStatus"]
                for sample in samples()),
            timeout=25,
            message="Nach dem Speichern nennt der Modell-Status das neue "
                    "Modell nicht, während aktualisiert wird; Proben: "
                    + json.dumps(samples()[-5:] if samples() else [],
                                 ensure_ascii=False))
        self.assertEqual(
            [{"action": "select_model", "model": OC_FREE_MODEL}], posts,
            "Der schlanke select_model-POST fehlt: " + repr(posts))
        self.assertTrue(gets, "Das GET nach dem Speichern fehlt")

        self.wait_until(
            lambda: "opencode/extra-test" in model_status_text()
            and not updating_now(),
            timeout=25,
            message="Nach dem GET gilt der Serverstand nicht: "
                    + repr(model_status_text()))
        panel_text = self.page.locator(
            "[role='tabpanel'][data-nv-setup-panel]").inner_text() or ""
        self.assertIn("Modell gespeichert.", panel_text,
                      "Die Erfolgsmeldung fehlt im Panel: " + repr(panel_text))
        self.assert_no_page_errors()

    def test_model_choice_lists_deviating_agents_and_updates_all_on_one_click(self):
        """Vorbedingung: Zustand F, ein rollenloser globaler Agent
        ``lonely`` trägt ein altes Modell, DE.

        Aktion: Ein nutzbares Modell wählen, dann die angebotene
        Sammelaktion für alle abweichenden Agenten auslösen.
        Erwartung: Nach der Wahl nennt der Hinweis
        (``[data-nv-opencode-deviating]``) den abweichenden Agenten
        statt nur „Modell gespeichert.“ zu behaupten; die Schaltfläche
        (``[data-nv-opencode-apply-all-models]``) stellt auch ``lonely``
        auf das gewählte Modell um und der Hinweis verschwindet. Die
        Erfolgsmeldung danach nennt exakt „1 Agent aktualisiert.“,
        weil nur ``lonely`` abwich und sich änderte, statt pauschal zu
        behaupten, alle Agenten verwendeten jetzt das Modell. Eine
        anschließende erneute Wahl desselben Modells ändert nichts mehr
        und zeigt daher den Frontend-Fallback ohne Zähler:
        „Modell gespeichert.“ (``updated.length === 0`` in
        ``selectOpenCodeModel``, bin/web/nova-setup.js).
        Fehlerfall: Der zentrale Rollen- oder ein weiterer globaler
        Agent läuft still mit dem alten Modell weiter und die Meldung
        „Alle Agenten verwenden jetzt …“ verdeckt das, oder unveränderte
        Agenten werden als aktualisiert mitgezählt.
        """
        agents = self.root / "home" / ".config" / "opencode" / "agents"
        agents.mkdir(parents=True, exist_ok=True)
        lonely = agents / "lonely.md"
        lonely.write_text(
            "---\ndescription: Lonely\nmode: subagent\n"
            "model: opencode/old-test\n---\nTest-Agent lonely.\n",
            encoding="utf-8",
        )
        self.addCleanup(lambda: lonely.unlink(missing_ok=True))
        self.ready_marker.write_text("ready", encoding="utf-8")
        self.auth_marker.write_text("ready", encoding="utf-8")
        self.post_language("de")
        self.open_setup()
        self.select_step("opencode")
        self.wait_until(
            lambda: self.opencode_state().get("state") == "F", timeout=25,
            message="Der OpenCode-Schritt wurde nicht bereit")
        toggle = self.find("[data-nv-opencode-models-toggle]")
        if toggle.get_attribute("aria-expanded") != "true":
            toggle.click()
        selection = "[data-nv-opencode-select-model='%s']" % OC_FREE_MODEL
        self.assertTrue(self.find(selection).is_visible(),
                        "Das nutzbare Modell ist nicht wählbar")
        self.page.locator(selection).click()

        deviating = self.page.locator("[data-nv-opencode-deviating]")
        self.wait_until(
            lambda: deviating.count() > 0 and deviating.first.is_visible()
            and "lonely" in (deviating.first.inner_text() or ""),
            timeout=25,
            message="Kein Hinweis auf den abweichenden Agenten lonely")
        apply_all = self.page.locator("[data-nv-opencode-apply-all-models]")
        self.wait_until(
            lambda: apply_all.count() > 0 and apply_all.first.is_visible(),
            timeout=15, message="Keine Sammelaktion für alle Agenten")
        apply_all.first.click()

        self.wait_until(
            lambda: ("model: " + OC_FREE_MODEL) in lonely.read_text(
                encoding="utf-8"),
            timeout=25,
            message="Der abweichende Agent wurde nicht umgestellt")
        self.wait_until(
            lambda: deviating.count() == 0
            or not deviating.first.is_visible(),
            timeout=25,
            message="Der Abweichlerhinweis blieb nach der Sammelaktion stehen")
        feedback_text = self.page.locator(
            "[role='tabpanel'][data-nv-setup-panel]").inner_text()
        self.assertIn(
            "Modell gespeichert: 1 Agent aktualisiert.", feedback_text,
            "Nach „Alle umstellen“ muss die Erfolgsmeldung exakt den einen "
            "geänderten Agenten nennen: " + repr(feedback_text),
        )
        self.assertNotIn(
            "Alle Agenten verwenden jetzt", feedback_text,
            "Die Apply-all-Meldung behauptet weiter pauschal, alle "
            "Agenten verwendeten jetzt das Modell: " + repr(feedback_text),
        )

        # Erneute Wahl desselben Modells: Alle Agenten tragen es bereits,
        # also ist updated leer und das Frontend zeigt den Fallback ohne
        # Zähler („Modell gespeichert.“), nicht „0 Agenten aktualisiert“.
        self.wait_until(
            lambda: self.page.locator(
                "[data-nv-opencode-models-loading]").count() == 0,
            timeout=30,
            message="Die Ladezeile verschwand nach der Sammelaktion nicht")
        toggle = self.page.locator("[data-nv-opencode-models-toggle]")
        if toggle.count() > 0 and toggle.first.get_attribute("aria-expanded") != "true":
            toggle.first.click()
        self.wait_until(
            lambda: self.find(selection).is_visible(), timeout=25,
            message="Das gewählte Modell ist für die erneute Wahl nicht sichtbar")
        self.page.locator(selection).click()
        feedback = self.page.locator(
            ".nv-opencode-feedback .nv-opencode-result")
        self.wait_until(
            lambda: feedback.count() > 0
            and (feedback.first.inner_text() or "").strip()
            == "Modell gespeichert.",
            timeout=25,
            message="Die erneute Wahl desselben Modells zeigt nicht den "
            "Fallback ohne Zähler")
        reselected_text = (feedback.first.inner_text() or "").strip()
        self.assertEqual("Modell gespeichert.", reselected_text)
        self.assertNotIn("aktualisiert", reselected_text)
        self.assertIn(
            "model: " + OC_FREE_MODEL,
            lonely.read_text(encoding="utf-8"))
        self.assert_no_page_errors()

    def test_model_choice_guidance_is_shown_in_de_and_en_at_390px(self):
        """Vorbedingung: OpenCode bereit mit nutzbaren Modellen, 390 x 844 px.

        Aktion: OpenCode-Schritt mit aufgeklappter Modellliste, dann den
        Vibe-Agent-Schritt öffnen. Erwartung: die Erklärung zur Modellwahl
        (``data-nv-opencode-model-help``) nennt die Rollenagenten coder und
        reviewer und weist ausdrücklich auf die Pflicht der Modellwahl für den
        nächsten Schritt (Vibe-Agent) hin, die Erklärung im Vibe-Agent-Schritt
        (``data-nv-vibe-agent-model-help``) nennt Modell und Anlegen; beide sind
        nicht leer, in DE und EN unterschiedlich und erzeugen kein
        horizontales Scrollen. Fehlerfall: fehlende, leere, unübersetzte oder
        die Pflicht nicht benennende Hinweise bzw. Inhalt ragt aus dem
        Viewport.
        """
        self.ready_marker.write_text("ready", encoding="utf-8")
        self.auth_marker.write_text("ready", encoding="utf-8")
        self.page.set_viewport_size({"width": 390, "height": 844})
        texts = {}
        for language in ("de", "en"):
            with self.subTest(language=language):
                self.post_language(language)
                self.open_setup()
                self.select_step("opencode")
                self.wait_until(
                    lambda: self.opencode_state().get("state") == "F", timeout=25,
                    message="Der OpenCode-Schritt wurde nicht bereit")
                toggle = self.find("[data-nv-opencode-models-toggle]")
                if toggle.get_attribute("aria-expanded") != "true":
                    toggle.click()

                model_help = self.page.locator("[data-nv-opencode-model-help]")
                self.wait_until(
                    lambda: model_help.count() > 0, timeout=20,
                    message="Die Erklärung zur Modellwahl fehlt")
                model_text = model_help.first.inner_text().strip()
                self.assertGreater(
                    len(model_text), 40,
                    "Die Erklärung zur Modellwahl ist zu knapp: " + repr(model_text))
                lowered = model_text.lower()
                for role in ("coder", "reviewer"):
                    self.assertIn(
                        role, lowered,
                        "Die Erklärung zur Modellwahl nennt " + role + " nicht: "
                        + repr(model_text))
                # GH-336: Die Pflicht zur Modellwahl für den nächsten Schritt
                # muss ausdrücklich dastehen, nicht nur die Rolle des Modells.
                if language == "de":
                    self.assertIn(
                        "vibe-agent", lowered,
                        "Die Erklärung zur Modellwahl nennt den nächsten Schritt "
                        "(Vibe-Agent) nicht: " + repr(model_text))
                    self.assertTrue(
                        any(token in lowered for token in
                            ("pflicht", "muss", "nächsten schritt")),
                        "Die Erklärung zur Modellwahl benennt die Pflicht nicht "
                        "ausdrücklich: " + repr(model_text))
                else:
                    self.assertIn(
                        "vibe agent", lowered,
                        "The model guidance does not name the next step "
                        "(vibe agent): " + repr(model_text))
                    self.assertTrue(
                        any(token in lowered for token in
                            ("must", "mandatory", "required", "next step")),
                        "The model guidance does not state the requirement "
                        "explicitly: " + repr(model_text))
                texts[language] = model_text

                self.select_step("vibe_agent")
                self.page.locator("[data-nv-vibe-agent]").wait_for(
                    state="visible", timeout=25000)
                agent_help = self.page.locator(
                    "[data-nv-vibe-agent-model-help]")
                self.wait_until(
                    lambda: agent_help.count() > 0, timeout=20,
                    message="Die Erklärung im Vibe-Agent-Schritt fehlt")
                agent_text = agent_help.first.inner_text().strip()
                self.assertGreater(
                    len(agent_text), 40,
                    "Die Erklärung im Vibe-Agent-Schritt ist zu knapp: "
                    + repr(agent_text))
                lowered_agent = agent_text.lower()
                keyword, step = (
                    ("modell", "anlegen") if language == "de"
                    else ("model", "create"))
                self.assertIn(
                    keyword, lowered_agent,
                    "Die Agent-Erklärung nennt das Modell nicht: " + repr(agent_text))
                self.assertIn(
                    step, lowered_agent,
                    "Die Agent-Erklärung nennt den nächsten Schritt nicht: "
                    + repr(agent_text))
                texts[language + ":agent"] = agent_text

                metrics = self.page.evaluate("""() => ({
                  docScroll: document.documentElement.scrollWidth,
                  docClient: document.documentElement.clientWidth,
                  bodyScroll: document.body.scrollWidth,
                  inner: window.innerWidth
                })""")
                self.assertEqual(390, metrics["inner"])
                self.assertLessEqual(
                    metrics["docScroll"], metrics["docClient"] + 1,
                    "Die Erklärungen erzeugen horizontales Scrollen in " + language)
                self.assertLessEqual(
                    metrics["bodyScroll"], metrics["inner"] + 1,
                    "Die Erklärungen ragen in " + language + " über den Viewport")
        self.assertEqual(
            ["de", "de:agent", "en", "en:agent"], sorted(texts),
            "Beide Sprachen müssen beide Erklärungen liefern")
        self.assertNotEqual(texts["de"], texts["en"],
                            "Die Erklärung zur Modellwahl ist nicht übersetzt")
        self.assertNotEqual(texts["de:agent"], texts["en:agent"],
                            "Die Agent-Erklärung ist nicht übersetzt")
        self.assert_no_page_errors()

    def test_decision_help_explains_minimum_beginner_path_costs_and_ollama(self):
        """Vorbedingung: OpenCode installiert, kein Anbieter verbunden (D).

        Aktion: OpenCode-Schritt in DE und EN öffnen und den Abschnitt
        „Entscheidungshilfe“ lesen. Erwartung: der sichtbare Abschnitt nennt
        das Minimum (ein verbundener Anbieter per OAuth oder API-Schlüssel
        im Tresor, Modellwahl optional), sagt ohne keylos verfügbares
        Free-Modell eindeutig, dass ein Provider-Konto/API-Key (oder OAuth)
        nötig ist – ohne pauschal zu behaupten, ein als kostenlos
        markiertes Modell brauche keine Zahlungsdaten, solange es keinen
        Auswahlweg gibt –, die Kostenlage (Vibe selbst keine
        Anbieterkosten; Anbieter nach eigenen Preisen; Tabelle mit Preis/
        Datenbedingungen aus lokalem Katalog ohne Gewähr) sowie Ollama als
        kostenlose lokale Alternative mit Installations-/Start- und
        OpenCode-Einrichtungshinweis samt Doku-Link – ohne zu behaupten,
        Ollama allein schließe den Schritt ab. Fehlerfall: die Hilfe fehlt
        ganz oder eine der vier Fragen bleibt unbeantwortet.
        """
        self.ready_marker.write_text("ready", encoding="utf-8")

        def decision_section(headings):
            return self.page.evaluate("""(candidates) => {
              const panel = document.querySelector(
                "[role='tabpanel'][data-nv-setup-panel]");
              if (!panel) return null;
              const wanted = candidates.map((value) =>
                String(value).toLowerCase());
              const matches = (node) => {
                const text = (node.textContent || '').trim().toLowerCase();
                return wanted.some((candidate) =>
                  text === candidate || text.startsWith(candidate));
              };
              const nodes = Array.from(panel.querySelectorAll(
                'h1,h2,h3,h4,h5'));
              let heading = nodes.find(matches);
              if (!heading) {
                const any = Array.from(panel.querySelectorAll('*'));
                heading = any.find(matches);
              }
              if (!heading) return null;
              let container = heading.closest(
                '[data-nv-opencode-decision-aid],[data-nv-decision-aid],'
                + '[data-nv-opencode-decision-help],[class*="decision-aid"],'
                + '[class*="decision-help"],[class*="decisionaid"]');
              if (!container) {
                let node = heading.parentElement;
                while (node && node !== panel) {
                  if (node.querySelectorAll('p,li').length >= 3) {
                    container = node;
                    break;
                  }
                  node = node.parentElement;
                }
              }
              if (!container || container === panel) container = panel;
              return {
                text: container.innerText || '',
                links: Array.from(container.querySelectorAll('a'))
                  .map((node) => node.href || ''),
              };
            }""", headings)

        expectations = {
            "de": {
                "headings": ["Entscheidungshilfe"],
                "no_copy": ["ohne schlüsselkopieren",
                            "ohne schlüssel zu kopieren",
                            "keinen schlüssel kopieren",
                            "kein schlüsselkopieren"],
                "account": ["provider-konto", "anbieter-konto",
                            "ein konto", "konto beim anbieter",
                            "provider-konto/api-key", "konto und api"],
                "blanket_claim": "braucht keine zahlungsdaten",
                "no_provider_costs": ["keine anbieterkosten",
                                       "keine kosten beim anbieter",
                                       "keine kosten bei deinem anbieter",
                                       "verursacht keine kosten",
                                       "fallen keine kosten beim anbieter an"],
                "own_prices": [r"anbieter.*eigenen preisen",
                               r"anbieter.*eigene",
                               r"nach den preisen des anbieters",
                               r"preisen des anbieters"],
                "local_catalog": ["lokalen katalog", "lokalem katalog",
                                  "lokaler katalog"],
                "no_guarantee": ["ohne gewähr", "ohne garantie"],
                "ollama_setup": [r"opencode-einrichtung", r"einrichtung in opencode",
                                 r"opencode.*einricht", r"in opencode einrichten"],
                "still_needs": ["trotzdem einen verbundenen anbieter",
                                "weiterhin einen verbundenen anbieter",
                                "dieser schritt braucht trotzdem",
                                "benötigt trotzdem einen verbundenen anbieter",
                                "brauchst du trotzdem einen verbundenen anbieter"],
                "promises": [r"ollama allein (genügt|reicht|schließt|erfüllt)",
                             r"allein mit ollama (genügt|reicht|fertig)"],
            },
            "en": {
                "headings": ["Decision aid", "Decision help",
                             "Choosing a provider", "Decision assistance"],
                "no_copy": ["without copying a key",
                            "without having to copy a key",
                            "without key copying", "no key copying"],
                "account": ["provider account", "an account with",
                            "provider-account", "account and an api",
                            "account or api key", "account/api"],
                "blanket_claim": "needs no payment details",
                "no_provider_costs": ["no provider costs",
                                       "no provider charges",
                                       "cause no provider costs",
                                       "does not cause costs",
                                       "no costs with your provider"],
                "own_prices": [r"providers?.*own prices", r"provider.*pricing",
                               r"charged by the provider", r"provider.*their own rates"],
                "local_catalog": ["local catalog", "local catalogue"],
                "no_guarantee": ["without guarantee", "no guarantee"],
                "ollama_setup": [r"set up in opencode", r"setup in opencode",
                                 r"configured in opencode", r"opencode setup"],
                "still_needs": ["still needs a connected provider",
                                "still requires a connected provider",
                                "still need a connected provider",
                                "this step still needs"],
                "promises": [r"ollama alone (is enough|completes|finishes|satisfies)",
                             r"ollama by itself (is enough|completes|finishes)"],
            },
        }

        for language in ("de", "en"):
            with self.subTest(language=language):
                expected = expectations[language]
                self.post_language(language)
                self.open_setup()
                self.select_step("opencode")
                self.wait_until(
                    lambda: decision_section(expected["headings"]) is not None,
                    timeout=15,
                    message="Im OpenCode-Schritt fehlt in " + language
                            + " der sichtbare Abschnitt Entscheidungshilfe")
                section = decision_section(expected["headings"])
                text = section["text"] or ""
                lowered = text.lower()
                self.assertGreater(
                    len(text.strip()), 200,
                    "Die Entscheidungshilfe ist zu knapp in " + language
                    + ": " + repr(text[:300]))

                def assert_any(phrases, label, regex=False):
                    if regex:
                        found = any(re.search(pattern, lowered)
                                    for pattern in phrases)
                    else:
                        found = any(phrase in lowered for phrase in phrases)
                    self.assertTrue(
                        found,
                        "Die Entscheidungshilfe (" + language + ") nennt "
                        + label + " nicht. Erwartete Formulierung (eine von): "
                        + repr(phrases) + "; Abschnitt: " + repr(text[:600]))

                # (a) Minimum: verbundener Anbieter, OAuth oder Tresor-
                # schlüssel genügt, Modellwahl optional. Die Kernphrase
                # „mindestens“ gilt nur für die deutsche Fassung; die
                # englische nennt das Minimum als „at least one connected
                # provider“.
                if language == "de":
                    self.assertIn("mindestens", lowered,
                                  "Das Minimum wird nicht als solches benannt")
                else:
                    self.assertIn("at least one connected provider", lowered,
                                  "The minimum is not named as such in English")
                self.assertTrue(
                    "verbundener anbieter" in lowered
                    or "verbundenen anbieter" in lowered
                    or "connected provider" in lowered,
                    "Der verbundene Anbieter als Minimum fehlt: " + repr(text[:600]))
                self.assertIn("oauth", lowered,
                              "OAuth als Zugangsweg fehlt in " + language)
                self.assertTrue(
                    ("api-schlüssel" in lowered or "api key" in lowered)
                    and ("tresor" in lowered or "vault" in lowered),
                    "API-Schlüssel im Tresor fehlt in " + language
                    + ": " + repr(text[:600]))
                self.assertIn(
                    "optional", lowered,
                    "Die Modellwahl wird nicht als optional benannt")
                self.assertTrue(
                    "modellwahl" in lowered or "model choice" in lowered
                    or "choosing a model" in lowered or "modellauswahl" in lowered
                    or "model selection" in lowered,
                    "Die optionale Modellwahl fehlt in " + language)

                # (b) Einsteigerweg und klare Ansage: OAuth ohne
                # Schlüsselkopieren; ohne keylos verfügbares Free-Modell
                # sagt die Hilfe eindeutig, dass ein Provider-Konto (oder
                # OAuth/API-Key) nötig ist, und sie behauptet nicht mehr
                # pauschal, ein kostenlos markiertes Modell brauche keine
                # Zahlungsdaten, solange kein Auswahlweg existiert.
                assert_any(expected["no_copy"],
                           "den Einsteigerweg ohne Schlüsselkopieren")
                assert_any(expected["account"],
                           "dass ein Provider-Konto nötig ist")
                self.assertNotIn(
                    expected["blanket_claim"], lowered,
                    "Die Entscheidungshilfe (" + language + ") behauptet "
                    "pauschal, ein kostenloses Modell brauche keine "
                    "Zahlungsdaten, obwohl kein keyloses Free-Modell "
                    "wählbar ist: " + repr(text[:600]))

                # (c) Kosten: die Anbieter rechnen ab, die Tabelle zeigt
                # Preis und Datenbedingungen ohne Gewähr.
                assert_any(expected["no_provider_costs"],
                           "dass Vibe keine Anbieterkosten verursacht")
                assert_any(expected["own_prices"],
                           "die Preise der Anbieter", regex=True)
                self.assertTrue(
                    "tabelle" in lowered or "table" in lowered,
                    "Die Modelltabelle wird nicht erwähnt")
                self.assertTrue(
                    "preis" in lowered or "price" in lowered,
                    "Der Preis in der Tabelle wird nicht erwähnt")
                self.assertTrue(
                    "datenbedingungen" in lowered or "data terms" in lowered,
                    "Die Datenbedingungen werden nicht erwähnt")
                assert_any(expected["local_catalog"],
                           "den lokalen Katalog der Tabelle")
                assert_any(expected["no_guarantee"],
                           "dass die Tabellenangaben ohne Gewähr sind")

                # (d) Ollama: kostenlos und lokal, aber kein Ersatz für
                # den verbundenen Anbieter und mit Doku-Link.
                self.assertIn("ollama", lowered,
                              "Ollama wird nicht als lokale Alternative genannt")
                self.assertTrue(
                    "kostenlos" in lowered or "free" in lowered,
                    "Ollama wird nicht als kostenlos benannt")
                self.assertTrue(
                    "lokal" in lowered or "local" in lowered,
                    "Ollama wird nicht als lokal benannt")
                self.assertIn(
                    "install", lowered,
                    "Die nötige Installation von Ollama wird nicht genannt")
                self.assertTrue(
                    any(word in lowered for word in
                        ("start", "launch", "gestartet", "ausgeführt", "running")),
                    "Der nötige Start von Ollama wird nicht genannt: "
                    + repr(text[:600]))
                assert_any(expected["ollama_setup"],
                           "die OpenCode-Einrichtung für Ollama", regex=True)
                assert_any(expected["still_needs"],
                           "dass der Schritt trotzdem einen verbundenen "
                           "Anbieter braucht")
                for pattern in expected["promises"]:
                    self.assertIsNone(
                        re.search(pattern, lowered),
                        "Die Entscheidungshilfe verspricht, Ollama allein "
                        "schließe den Schritt ab (" + language + "): "
                        + repr(text[:600]))
                self.assertTrue(
                    any("ollama.com" in (href or "").lower()
                        for href in section["links"]),
                    "Der Doku-Link zu Ollama fehlt in der Entscheidungshilfe: "
                    + repr(section["links"]))
        self.assert_no_page_errors()

    def _write_keyless_models_cache(self):
        """Modellstand mit keyless freiem OpenCode-Modell (Katalog frei),
        einem bezahlten OpenCode-Modell und einem fremden Modell."""
        def detail(anbieter, preis):
            return {
                "anbieter": anbieter,
                "preis": preis,
                "fakten": {"daten": {"wert": "unbekannt", "quelle": "",
                                     "datum": "", "art": "altbestand"}},
                "id_status": "aktiv",
                "hinweis": "",
            }

        payload = {
            "models": [OC_KEYLESS_FREE_MODEL, OC_PAID_MODEL, OC_FOREIGN_MODEL],
            "providers": ["opencode", "openai"],
            "stand": "",
            "info": {
                OC_KEYLESS_FREE_MODEL: detail(
                    "opencode", {"status": "kostenlos", "text": "kostenlos"}),
                OC_PAID_MODEL: detail(
                    "opencode",
                    {"status": "bezahlt", "text": "1,00 / 2,00 EUR je 1M Token"}),
                OC_FOREIGN_MODEL: detail(
                    "openai", {"status": "unbekannt", "text": "unbekannt"}),
            },
            "info_unvollstaendig": [],
        }
        (self.state_dir / "models-cache.json").write_text(
            json.dumps(payload, ensure_ascii=False), encoding="utf-8")

    def _decision_aid_text(self):
        panel = self.page.locator(
            "[role='tabpanel'][data-nv-setup-panel]")
        if not panel.count():
            return ""
        aid = panel.locator("[data-nv-opencode-decision-aid]")
        if aid.count():
            return aid.first.inner_text() or ""
        return panel.first.inner_text() or ""

    def _visible_free_model_button(self):
        """Sichtbarer Button im Panel, der das keyless Free-Modell wählbar
        macht (Modell-ID oder Free-Formulierung im Text) – ohne dass die
        optionale Modelltabelle geöffnet wurde."""
        return self.page.evaluate("""(modelId) => {
          const panel = document.querySelector(
            "[role='tabpanel'][data-nv-setup-panel]");
          if (!panel) return null;
          const visible = (node) => !!node && node.getClientRects().length > 0;
          const buttons = Array.from(panel.querySelectorAll('button'));
          const hit = buttons.find((node) => {
            if (!visible(node) || node.disabled) return false;
            const text = (node.textContent || '').trim().toLowerCase();
            return text.includes(modelId.toLowerCase())
              || (text.includes('free') && (text.includes('modell verwendet')
                || text.includes('modell verwenden') || text.includes('model')
                || text.includes('verwenden') || text.includes('use')));
          });
          return hit ? (hit.textContent || '').trim() : null;
        }""", OC_KEYLESS_FREE_MODEL)

    def _click_visible_free_model_button(self):
        clicked = self.page.evaluate("""(modelId) => {
          const panel = document.querySelector(
            "[role='tabpanel'][data-nv-setup-panel]");
          if (!panel) return false;
          const visible = (node) => !!node && node.getClientRects().length > 0;
          const buttons = Array.from(panel.querySelectorAll('button'));
          const hit = buttons.find((node) => {
            if (!visible(node) || node.disabled) return false;
            const text = (node.textContent || '').trim().toLowerCase();
            return text.includes(modelId.toLowerCase())
              || (text.includes('free') && (text.includes('modell verwendet')
                || text.includes('modell verwenden') || text.includes('model')
                || text.includes('verwenden') || text.includes('use')));
          });
          if (!hit) return false;
          hit.scrollIntoView();
          hit.click();
          return true;
        }""", OC_KEYLESS_FREE_MODEL)
        self.assertTrue(clicked, "Kein sichtbarer Free-Modell-Button zum Klicken")

    def test_keyless_free_model_is_offered_without_auth_in_de_and_en(self):
        """Vorbedingung: OpenCode installiert (Marker), Live-Liste mit
        keyless freiem Modell (Katalog frei), aber keine Anmeldung und
        kein Tresor-Key.

        Erwartung je Sprache: Die API meldet Zustand F mit keyless Zugang
        und nutzbarer Free-Zeile; der Schritt bietet einen sichtbaren
        „Free-Modell verwenden“-Weg, ohne die eingeklappte Modelltabelle
        zu öffnen; der Zugangsstatus zeigt nicht „Nicht verbunden“; die
        Entscheidungshilfe nennt den keylosen Weg. Ein Klick auf den Weg
        wählt das Free-Modell. Fehlerfall: „Not connected“ trotz
        nutzbarem Free-Modell oder der Weg versteckt sich in der Tabelle.
        """
        self.ready_marker.write_text("ready", encoding="utf-8")
        self.models_free_marker.write_text("free", encoding="utf-8")
        self._write_keyless_models_cache()

        scenarios = (
            ("de", "Nicht verbunden",
             ["keylos", "ohne api-key", "ohne api schlüssel",
              "ohne schlüssel", "kein api-key", "keinen schlüssel"]),
            ("en", "Not connected",
             ["keyless", "without an api key", "without a key",
              "no api key", "without api key"]),
        )
        for language, not_connected, keyless_words in scenarios:
            with self.subTest(language=language):
                self.post_language(language)
                self.open_setup()
                self.select_step("opencode")

                def keyless_ready():
                    view = self.opencode_state()
                    rows = {row.get("id"): row for row in view.get("models") or []}
                    free = rows.get(OC_KEYLESS_FREE_MODEL) or {}
                    return (
                        view.get("state") == "F"
                        and (view.get("access") or {}).get("connected") is True
                        and (view.get("access") or {}).get("keyless") is True
                        and free.get("usable") is True
                        and free.get("keyless") is True
                        and free.get("provider_connected") is False
                    )

                self.wait_until(
                    keyless_ready, timeout=20,
                    message="Keyless-Zustand F wurde in " + language
                            + " nicht erreicht: "
                            + repr(self.opencode_state().get("state")))

                aid = self._decision_aid_text().lower()
                self.assertTrue(
                    any(word in aid for word in keyless_words),
                    "Die Entscheidungshilfe (" + language + ") nennt den "
                    "keylosen Weg nicht: " + repr(aid[:600]))

                access_item = self.page.locator(
                    "[data-nv-opencode-status-item='access']")
                self.assertGreater(access_item.count(), 0,
                                   "Der Zugangsstatus fehlt in " + language)
                self.assertNotIn(
                    not_connected,
                    access_item.first.inner_text() or "",
                    "Der Zugangsstatus zeigt „" + not_connected + "“, obwohl "
                    "ein keyless Free-Modell nutzbar ist")

                self.wait_until(
                    lambda: self._visible_free_model_button() is not None,
                    timeout=15,
                    message="Kein sichtbarer Free-Modell-Weg im "
                            "OpenCode-Schritt (" + language + ")")
                self._click_visible_free_model_button()

                self.wait_until(
                    lambda: (self.opencode_state().get("model") or {}).get(
                        "selected") == OC_KEYLESS_FREE_MODEL,
                    timeout=20,
                    message="Das keyless Free-Modell wurde nicht gewählt")
        self.assert_no_page_errors()

    def test_decision_help_in_state_a_says_check_after_install_or_account(self):
        """Vorbedingung: OpenCode nicht installiert (Zustand A), keine
        Anmeldung.

        Erwartung je Sprache: Die Entscheidungshilfe sagt klar, dass nach
        der Installation geprüft wird, ob ein keyless Free-Modell
        verfügbar ist, und dass sonst ein Provider-Konto/API-Key (oder
        OAuth) nötig ist. Fehlerfall: Zustand A verspricht einen
        keylosen Weg, den es mangels Installation noch nicht geben kann,
        oder verschweigt die Kontonotwendigkeit.
        """
        scenarios = (
            ("de",
             ["nach der installation", "nach der install", "wird geprüft",
              "geprüft wird", "überprüft", "prüfen wir"],
             ["provider-konto", "anbieter-konto", "ein konto",
              "api-key", "api-schlüssel", "oauth"],
             ["nötig", "brauchst", "erforderlich", "benötigst"]),
            ("en",
             ["after installation", "after install", "will check",
              "we check", "checked", "check after"],
             ["provider account", "an account", "api key", "oauth", "account"],
             ["needed", "required", "you need", "requires"]),
        )
        for language, check_words, account_words, need_words in scenarios:
            with self.subTest(language=language):
                self.post_language(language)
                self.open_setup()
                self.select_step("opencode")
                self.wait_until(
                    lambda: len(self._decision_aid_text().strip()) > 100,
                    timeout=15,
                    message="Die Entscheidungshilfe fehlt in Zustand A ("
                            + language + ")")
                lowered = self._decision_aid_text().lower()
                self.assertTrue(
                    any(word in lowered for word in check_words),
                    "Zustand A (" + language + ") sagt nicht, dass nach "
                    "der Installation geprüft wird: " + repr(lowered[:600]))
                self.assertTrue(
                    any(word in lowered for word in account_words)
                    and any(word in lowered for word in need_words),
                    "Zustand A (" + language + ") sagt nicht eindeutig, "
                    "dass sonst ein Konto/API-Key nötig ist: "
                    + repr(lowered[:600]))
        self.assert_no_page_errors()

    def test_opencode_step_texts_and_layout_in_de_and_en_at_390px(self):
        """Vorbedingung: Viewport 390 x 844 px, DE und EN.

        Aktion: OpenCode-Schritt öffnen. Erwartung: Titel und
        OpenCode-Hinweis sichtbar, drei Statuspunkte mit gültigem
        ``data-state`` und kein horizontales Scrollen. Fehlerfall: Text
        läuft aus dem Viewport oder die Statusleiste fehlt.
        """
        self.page.set_viewport_size({"width": 390, "height": 844})
        for lang in ("de", "en"):
            with self.subTest(language=lang):
                self.post_language(lang)
                self.open_setup()
                self.select_step("opencode")
                panel = self.page.locator(
                    "[role='tabpanel'][data-nv-setup-panel]")
                text = panel.inner_text()
                self.assertIn("OpenCode", text)
                if lang == "de":
                    self.assertIn("OpenCode einrichten", text)
                    self.assertIn("Aktuell unterstützt Vibe nur OpenCode.", text)
                self.assertEqual(3, self.status_items().count(),
                                 "Die Statusleiste zeigt nicht drei Punkte")
                metrics = self.page.evaluate("""() => ({
                  docScroll: document.documentElement.scrollWidth,
                  docClient: document.documentElement.clientWidth,
                  bodyScroll: document.body.scrollWidth,
                  inner: window.innerWidth
                })""")
                self.assertEqual(390, metrics["inner"])
                self.assertLessEqual(
                    metrics["docScroll"], metrics["docClient"] + 1,
                    "Der OpenCode-Schritt scrollt horizontal in " + lang)
                self.assertLessEqual(
                    metrics["bodyScroll"], metrics["inner"] + 1,
                    "Der OpenCode-Schritt ragt über den Viewport in " + lang)
        self.assert_no_page_errors()


    def test_default_setup_tab_loads_opencode_state_without_run_controls(self):
        """Vorbedingung: OpenCode installiert, aber kein Zugang und kein Modell.

        Aktion: Assistent über das blanke ``#/setup`` öffnen, ohne den
        OpenCode-Tab zu wählen; danach Zugang und Modell per API herstellen.
        Erwartung: der OpenCode-Zustand wird trotzdem geladen (erst D, dann F)
        und der Assistent bietet an keiner Stelle einen Run-Start an.
        Fehlerfall: der Zustand wird nur auf dem OpenCode-Tab geladen oder der
        seit GH-340 entfernte Run-Bereich erscheint weiterhin.
        """
        self.ready_marker.write_text("ready", encoding="utf-8")
        responses = []
        self.page.on("response", lambda response: responses.append(response)
                     if "api/setup/opencode" in response.url else None)

        self.open_setup()
        selected = self.page.locator(
            "[role='tab'][data-nv-step][aria-selected='true']")
        self.assertGreater(selected.count(), 0, "Es ist kein Schritt ausgewählt")
        self.assertEqual(
            "systemcheck", selected.first.get_attribute("data-nv-step"),
            "Der Standard-Einstieg zeigt nicht den ersten Schritt",
        )
        self.wait_until(
            lambda: len(responses) >= 1,
            timeout=15,
            message="Der OpenCode-Zustand wurde beim Standard-Einstieg nicht geladen",
        )
        self.assertEqual("D", json.loads(responses[-1].text())["state"])
        self.page.wait_for_timeout(500)
        self.assert_no_setup_run_controls()

        # Gegenprobe: Anmeldung und Modell per API herstellen, ohne
        # Testanfrage oder echten Modellaufruf.
        self.auth_marker.write_text("ready", encoding="utf-8")
        status, body = self.request(
            "POST", "/api/setup/opencode",
            {"action": "select_model", "model": OC_FREE_MODEL}, self.token,
        )
        self.assertEqual(200, status, body)
        answer = json.loads(body)
        self.assertNotIn("state", answer)
        self.assertIs(True, answer.get("refresh"))
        self.assertEqual("F", self.opencode_state()["state"])

        self.create_project_on_disk()
        responses.clear()
        self.open_setup()
        self.wait_until(
            lambda: len(responses) >= 1,
            timeout=15,
            message="Der OpenCode-Zustand wurde nach der Modellwahl nicht geladen",
        )
        self.assertEqual("F", json.loads(responses[-1].text())["state"])
        self.page.wait_for_timeout(500)
        # Auch bei F mit Projekt bleibt der Assistent ohne Run-Start.
        self.assert_no_setup_run_controls()
        self.assert_no_page_errors()


class VaultBootstrapUITest(SetupUIBase):
    """GH-314: Ohne Tresorschlüssel darf der OpenCode-Schritt nicht enden.

    Der Server läuft hier ohne ``VIBE_KEYS_VAULT_KEY``; ein Attrappen-
    ``secret-tool`` im PATH schlägt fehl, damit der lokale Erststart-Schlüssel
    deterministisch entsteht und nie ein echter OS-Schlüsselbund berührt wird.
    """

    CREATE_VAULT_KEY = (
        "[data-nv-opencode-create-vault-key]",
        "[role='tabpanel'] button:has-text('Tresorschlüssel anlegen')",
        "[role='tabpanel'] button:has-text('Create vault key')",
    )
    VAULT_GATE = "[data-nv-opencode-vault-gate]"

    @classmethod
    def adjust_env(cls, env):
        env.pop("VIBE_KEYS_VAULT_KEY", None)
        fake = cls.bin_dir / "secret-tool"
        fake.write_text("#!/usr/bin/env bash\nexit 1\n", encoding="utf-8")
        fake.chmod(0o755)

    def test_missing_vault_key_can_be_created_and_then_saves_the_secret(self):
        """Vorbedingung: kein Tresorschlüssel, OpenCode installiert (D).

        Aktion: „Tresorschlüssel anlegen“, Schlüssel eintragen und speichern.
        Erwartung: Speichern ist zunächst deaktiviert, nach dem Anlegen aktiv,
        der Schlüssel landet verschlüsselt im Tresor und der Schritt ist ohne
        Modellwahl bereit (F). Fehlerfall: der Erststart endet wieder in einer
        deaktivierten Schaltfläche oder im früheren Modell-Blocker E.
        """
        self.create_project_on_disk()
        self.post_language("de")
        self.open_setup()
        self.select_step("opencode")

        self.find(*self.INSTALL).click()
        self.find(*self.CONSENT_YES).click()
        self.ready_marker.write_text("ready", encoding="utf-8")
        self.wait_until(
            lambda: self.opencode_state().get("state") == "D",
            message="Nach der Installation wurde Zustand D nicht erreicht")

        self.assertTrue(self.find(*self.SAVE_KEY).is_disabled(),
                        "Ohne Tresorschlüssel muss Speichern deaktiviert sein")
        self.find(*self.CREATE_VAULT_KEY).click()
        self.wait_until(
            lambda: (self.state_dir / "vault.key").exists(),
            message="Der Erststart-Schlüssel wurde nicht angelegt")
        self.wait_until(
            lambda: not self.find(*self.SAVE_KEY).is_disabled(),
            message="Speichern blieb nach dem Anlegen des Tresorschlüssels deaktiviert")

        secret = "sk-" + "OP2E" + "Vault" + "Test9876"
        self.find(*self.SECRET_INPUT).fill(secret)
        self.find(*self.SAVE_KEY).click()
        self.wait_until(
            lambda: self.opencode_state().get("state") == "F",
            message="Nach dem Speichern des Schlüssels wurde F nicht erreicht")
        self.assertNotIn(secret, (self.state_dir / "keys.json").read_text(
            encoding="utf-8"))
        self.assert_no_page_errors()

    def selected_step(self):
        tab = self.page.locator(
            "[role='tab'][data-nv-step='opencode']")
        return tab.get_attribute("aria-selected")

    def test_create_vault_key_confirms_in_panel_without_leaving_the_step(self):
        """Vorbedingung: kein Tresorschlüssel, OpenCode installiert (D).

        Aktion: Tresorschlüssel anlegen. Erwartung: eine bleibende
        Bestätigung im Panel (nicht nur ein flüchtiger Toast), der
        Tresor-Hinweis ist gleichzeitig verschwunden und der ausgewählte
        Schritt bleibt unverändert der OpenCode-Schritt -- kein
        ungefragter Wechsel, auch nicht beim nächsten Poll. Fehlerfall:
        nur ein Toast, der Hinweis flackert zurück oder der Assistent
        springt in einen anderen Schritt / eine andere Karte.
        """
        self.ready_marker.write_text("ready", encoding="utf-8")
        self.post_language("de")
        self.open_setup()
        self.select_step("opencode")
        self.wait_until(
            lambda: self.opencode_state().get("state") == "D", timeout=25,
            message="Zustand D wurde nicht erreicht")
        self.assertTrue(self.find(*self.SAVE_KEY).is_disabled(),
                        "Ohne Tresorschlüssel muss Speichern gesperrt sein")

        confirmation = ("Tresorschlüssel angelegt.",
                        "Tresorschlüssel ist bereits verfügbar.")

        def confirmed():
            text = self.panel_text()
            return any(word in text for word in confirmation)

        self.find(*self.CREATE_VAULT_KEY).click()
        self.wait_until(confirmed, timeout=20,
                        message="Die Bestätigung für den Tresorschlüssel "
                                "fehlt im Panel")
        self.wait_until(
            lambda: self.page.locator(self.VAULT_GATE).count() == 0,
            timeout=15,
            message="Der Tresor-Hinweis blieb nach der Bestätigung stehen")
        text = self.panel_text()
        self.assertNotIn("Tresorschlüssel fehlt", text,
                         "Der Hinweis auf den fehlenden Tresorschlüssel "
                         "steht nach der Anlage noch im Panel")
        self.assertEqual("true", self.selected_step(),
                         "Der Assistent verliess ungefragt den "
                         "OpenCode-Schritt")
        self.assertIn("#/setup/opencode", self.page.url)
        self.assertFalse(self.find(*self.SAVE_KEY).is_disabled(),
                         "Speichern blieb nach der Bestätigung gesperrt")

        # The confirmation is panel state, not a transient toast: it must
        # survive the next guide poll (5 s) unchanged.
        self.page.wait_for_timeout(6500)
        self.assertTrue(confirmed(),
                        "Die Bestätigung verschwand nach dem nächsten Poll "
                        "wieder aus dem Panel")
        self.assertEqual(0, self.page.locator(self.VAULT_GATE).count(),
                         "Der Tresor-Hinweis erschien nach dem Poll erneut")
        self.assertEqual("true", self.selected_step())
        self.assert_no_page_errors()

    def test_backend_error_message_is_shown_when_entries_would_be_orphaned(self):
        """Vorbedingung: Tresor mit Eintrag, aber kein Schlüssel im Erststart.

        Aktion: „Tresorschlüssel anlegen“. Erwartung: die Erklärung des
        Backends mit dem Variablennamen erscheint als Fehlertext statt des
        generischen Hinweises. Fehlerfall: ein neuer Schlüssel wird angelegt
        und macht den bestehenden Eintrag unlesbar.
        """
        (self.state_dir / "keys.json").write_text(
            json.dumps({"version": 1,
                        "entries": [{"name": "opencode", "provider": "opencode"}],
                        "selected": None}),
            encoding="utf-8")
        self.post_language("de")
        self.open_setup()
        self.select_step("opencode")

        self.find(*self.INSTALL).click()
        self.find(*self.CONSENT_YES).click()
        self.ready_marker.write_text("ready", encoding="utf-8")
        self.wait_until(
            lambda: self.opencode_state().get("state") == "D",
            message="Nach der Installation wurde Zustand D nicht erreicht")

        self.find(*self.CREATE_VAULT_KEY).click()
        alert = "[data-nv-opencode-message-error]"
        self.wait_until(
            lambda: self.page.locator(alert).count() > 0
            and "VIBE_KEYS_VAULT_KEY" in self.page.locator(alert).first.inner_text(),
            message="Die Backend-Erklärung zum fehlenden Schlüssel fehlt")
        self.assert_no_page_errors()

    def test_missing_vault_key_blocks_the_setup_with_a_prominent_gate(self):
        """Vorbedingung: kein Tresorschlüssel, OpenCode installiert (D).

        Aktion: OpenCode-Schritt öffnen, dann den Tresorschlüssel über den
        vorhandenen Knopf anlegen. Erwartung: der fehlende Tresorschlüssel
        steht als ``role="alert"`` am Anfang des Panels vor Einleitung,
        Status und Anbieterauswahl, Speichern ist gesperrt; nach dem Anlegen
        verschwindet der Hinweis und Speichern ist möglich. Fehlerfall: der
        notwendige Schritt ist nur als unauffälliger Hinweis irgendwo im
        Panel versteckt und blockiert den Fortschritt nicht sichtbar.
        """
        self.ready_marker.write_text("ready", encoding="utf-8")
        self.post_language("de")
        self.open_setup()
        self.select_step("opencode")
        self.wait_until(
            lambda: self.opencode_state().get("state") == "D", timeout=25,
            message="Zustand D wurde nicht erreicht")

        self.wait_until(
            lambda: self.page.locator(self.VAULT_GATE).count() > 0,
            timeout=15,
            message="Ohne Tresorschlüssel fehlt der hervorgehobene Hinweis")
        gate = self.page.locator(self.VAULT_GATE).first
        self.assertTrue(gate.is_visible(),
                        "Der Tresor-Hinweis ist nicht sichtbar")
        self.assertEqual(
            "alert", gate.get_attribute("role"),
            "Der Tresor-Hinweis ist nicht als Warnung ausgezeichnet")
        self.assertGreater(
            len((gate.inner_text() or "").strip()), 20,
            "Der Tresor-Hinweis ist leer oder unverständlich knapp")

        placement = self.page.evaluate("""() => {
          const gate = document.querySelector('[data-nv-opencode-vault-gate]');
          if (!gate) return null;
          const selectors = ['[data-nv-opencode-intro]',
            '[data-nv-opencode-status]',
            '[data-nv-opencode-provider-catalog]',
            '[data-nv-opencode-setup]'];
          const result = {};
          selectors.forEach((selector) => {
            const node = document.querySelector(selector);
            result[selector] = node ? !!(gate.compareDocumentPosition(node)
              & Node.DOCUMENT_POSITION_FOLLOWING) : null;
          });
          return result;
        }""")
        self.assertIsNotNone(placement,
                             "Der Tresor-Hinweis ist nicht im DOM auffindbar")
        for selector in ("[data-nv-opencode-intro]",
                         "[data-nv-opencode-status]",
                         "[data-nv-opencode-provider-catalog]"):
            self.assertIsNotNone(
                placement.get(selector),
                "Das erwartete Panel-Element fehlt: " + selector)
            self.assertTrue(
                placement[selector],
                "Der Tresor-Hinweis steht nicht vor " + selector)
        if placement.get("[data-nv-opencode-setup]") is not None:
            self.assertTrue(
                placement["[data-nv-opencode-setup]"],
                "Der Tresor-Hinweis steht nicht vor der Anbieter-Einrichtung")

        self.assertTrue(
            self.find(*self.SAVE_KEY).is_disabled(),
            "Speichern ist ohne Tresorschlüssel möglich")

        self.find(*self.CREATE_VAULT_KEY).click()
        self.wait_until(
            lambda: (self.state_dir / "vault.key").exists(),
            message="Der Erststart-Schlüssel wurde nicht angelegt")
        self.wait_until(
            lambda: self.page.locator(self.VAULT_GATE).count() == 0,
            timeout=20,
            message="Der Tresor-Hinweis bleibt nach dem Anlegen stehen")
        self.wait_until(
            lambda: not self.find(*self.SAVE_KEY).is_disabled(),
            timeout=20,
            message="Speichern blieb nach dem Anlegen gesperrt")
        self.assert_no_page_errors()


class ProviderCatalogUITest(SetupUIBase):
    """Anbieter-Explorer, Poll-Stabilität und anbieterbezogene Einrichtung.

    Der Server erhält vor dem Start einen models.dev-Cache im temporären
    HOME. Damit sind mehrere Anbieter im Katalog, ohne OpenCode- oder
    Netzaufruf. Die geerbten ON-1-Fälle sind hier nicht Gegenstand.
    """

    test_00_fresh_install_redirects_to_setup_only_once = None
    test_new_project_enables_the_workpackage_option_on_finish = None
    test_language_switch_changes_visible_texts_and_keeps_progress = None
    test_no_horizontal_page_scroll_at_390px_in_de_and_en = None
    test_opencode_version_is_detected_without_access = None
    test_six_tabs_keyboard_navigation_and_visible_focus = None
    test_skipped_step_is_visible_and_survives_reload = None

    CATALOG = {
        "opencode": {"name": "OpenCode"},
        "anthropic": {"name": "Anthropic"},
        "openai": {"name": "OpenAI"},
        "opencode-go": {"name": "OpenCode Go"},
        "evil-provider": {"name": "Evil Provider", "doc": "javascript:alert(1)"},
    }

    @classmethod
    def adjust_env(cls, env):
        cache = cls.root / "home" / ".cache" / "opencode"
        cache.mkdir(parents=True, exist_ok=True)
        (cache / "models.json").write_text(
            json.dumps(cls.CATALOG, ensure_ascii=False), encoding="utf-8")

    def panel(self):
        return self.page.locator("[role='tabpanel'][data-nv-setup-panel]")

    # ---------- Helfer: Anbieterwahl und Poll-Stabilität ----------

    def provider_option(self, provider_id):
        return self.panel().locator(
            "[data-nv-opencode-provider-option='%s']" % provider_id)

    def choose_provider(self, provider_id):
        """Wählt einen Anbieter im Explorer und wartet auf sichtbare Auswahl."""
        option = self.provider_option(provider_id)
        option.wait_for(state="visible", timeout=20000)
        if option.get_attribute("data-selected") != "true":
            option.click()
        self.wait_until(
            lambda: self.provider_option(provider_id).get_attribute(
                "data-selected") == "true",
            timeout=10,
            message="Der Anbieter " + provider_id + " wurde nicht ausgewählt")

    def setup_section(self):
        return self.panel().locator("[data-nv-opencode-setup]")

    def wait_for_setup_provider(self, name):
        """Der Einrichtungsbereich nennt den gewählten Anbieter."""
        self.wait_until(
            lambda: self.setup_section().count() > 0
            and name.lower() in (
                self.setup_section().first.inner_text() or "").lower(),
            timeout=15,
            message="Der Anbieterbereich nennt " + name + " nicht")

    def setup_doc_href(self):
        link = self.setup_section().locator("[data-nv-opencode-setup-doc]")
        self.assertGreater(link.count(), 0,
                           "Der Doku-Link der Anbieter-Einrichtung fehlt")
        href = (link.first.get_attribute("href") or "").strip()
        if not href:
            anchor = link.first.locator("a[href]")
            if anchor.count():
                href = (anchor.first.get_attribute("href") or "").strip()
        return href

    def mark_panel(self):
        """Hält den aktuellen Panel-Knoten als Referenz für den Poll fest."""
        marked = self.page.evaluate("""() => {
          const node = document.querySelector('[data-nv-opencode]');
          if (!node) return false;
          window.__nvSetupPanel = node;
          node.__nvSetupMarker = 'keep';
          return true;
        }""")
        self.assertTrue(marked, "Das OpenCode-Panel fehlt für die Poll-Markierung")

    def panel_marker_kept(self):
        """Derselbe DOM-Knoten (kein Neuaufbau durch den Poll)."""
        return self.page.evaluate("""() => {
          const node = document.querySelector('[data-nv-opencode]');
          return !!node && node === window.__nvSetupPanel
            && node.__nvSetupMarker === 'keep';
        }""")

    def watch_setup_requests(self):
        """Zeichnet Zustands- und Anleitungsanfragen ab jetzt auf."""
        seen = []
        self.page.on(
            "request",
            lambda request: seen.append(request.url)
            if ("/api/guides" in request.url
                or "/api/setup/opencode" in request.url) else None)
        return seen

    def wait_for_guide_poll(self, seen, minimum_seconds=6.2):
        """Wartet mindestens einen Poll-Intervall auf eine Anleitungsabfrage.

        Der Anleitungs-Poll läuft nur, solange die Karte gemountet ist. Der
        Mindestzeitraum stellt sicher, dass die Wartezeit ein Poll-Intervall
        überschreitet statt nur eine kurz zuvor gestartete Anfrage zu sehen.
        """
        started = time.time()
        self.wait_until(
            lambda: any("/api/guides" in url for url in seen),
            timeout=20,
            message="Der Anleitungs-Poll lief nach der Anbieterwahl nicht")
        remaining = minimum_seconds - (time.time() - started)
        if remaining > 0:
            self.page.wait_for_timeout(int(remaining * 1000) + 100)
        # Die Antwort des Polls wird asynchron verarbeitet.
        self.page.wait_for_timeout(300)

    def assert_poll_kept_typed_input(self, search, secret):
        self.assertTrue(
            self.panel_marker_kept(),
            "Der Anleitungs-Poll baute das OpenCode-Panel neu auf")
        self.assertEqual(
            search,
            self.panel().locator(
                "[data-nv-opencode-provider-search]").first.input_value(),
            "Der Anleitungs-Poll leerte das Suchfeld")
        self.assertEqual(
            secret,
            self.panel().locator(
                "[data-nv-opencode-secret]").first.input_value(),
            "Der Anleitungs-Poll leerte das Schlüsselfeld")

    def test_provider_catalog_search_selection_and_save_in_de_and_en(self):
        """Vorbedingung: OpenCode installiert und angemeldet, DE und EN.

        Aktion: Explorer öffnen, suchen, einen Katalog-Anbieter wählen und
        einen Schlüssel speichern. Erwartung: Suchfeld und Optionen mit Name,
        ID, Verbunden-Badge und Doku-Link; die Suche filtert; Speichern ruft
        ``add_key`` mit der gewählten ID; alle Explorer-Texte sind in beiden
        Sprachen übersetzt. Fehlerfall: nur der manuelle Anbieter oder eine
        fest verdrahtete ID im POST.
        """
        self.ready_marker.write_text("ready", encoding="utf-8")
        self.auth_marker.write_text("ready", encoding="utf-8")
        secret = "sk-" + "CAT" + "Explorer" + "Key42"

        for language, badge in (("de", "Verbunden"), ("en", "Connected")):
            with self.subTest(language=language):
                (self.state_dir / "keys.json").unlink(missing_ok=True)
                (self.state_dir / "key_check.json").unlink(missing_ok=True)
                (self.state_dir / "vault.key").unlink(missing_ok=True)
                self.post_language(language)
                self.open_setup()
                self.select_step("opencode")
                panel = self.panel()

                explorer = panel.locator("[data-nv-opencode-provider-catalog]")
                explorer.wait_for(state="visible", timeout=20000)
                panel_text = panel.inner_text() or ""
                self.assertNotIn(
                    "OpenCode Zen", panel_text,
                    "Der veraltete Name erscheint im OpenCode-Schritt",
                )
                search = explorer.locator("[data-nv-opencode-provider-search]")
                search.wait_for(state="visible", timeout=20000)

                options = explorer.locator("[data-nv-opencode-provider-option]")
                self.wait_until(
                    lambda: options.count() >= 4,
                    timeout=20, message="Der Explorer zeigt zu wenig Anbieter",
                )
                ids = set(options.evaluate_all(
                    "nodes => nodes.map(n => "
                    "n.getAttribute('data-nv-opencode-provider-option'))"
                ))
                self.assertTrue(
                    {"opencode", "anthropic", "openai", "opencode-go"} <= ids,
                    "Katalog-Anbieter fehlen im Explorer: " + repr(sorted(ids)),
                )
                selected = explorer.locator(
                    "[data-nv-opencode-provider-option='anthropic']")
                self.assertTrue(selected.is_visible(), "Anthropic ist nicht sichtbar")
                option_text = selected.inner_text() or ""
                self.assertIn("Anthropic", option_text,
                              "Der Katalogname fehlt in der Option")
                self.assertIn("anthropic", option_text.lower(),
                              "Die ID fehlt in der Option")
                doc = selected.locator("[data-nv-opencode-provider-doc]")
                self.assertGreater(doc.count(), 0, "Der Doku-Link fehlt")
                self.assertTrue(
                    (doc.first.get_attribute("href") or "").startswith("https://"),
                    "Der Doku-Link verweist nicht auf eine Dokumentation",
                )
                evil = explorer.locator(
                    "[data-nv-opencode-provider-option='evil-provider']")
                self.assertTrue(evil.is_visible(),
                                "Der Anbieter mit unsicherem doc fehlt im Explorer")
                self.assertIn("Evil Provider", evil.inner_text() or "")
                self.assertEqual(
                    0, evil.locator("[data-nv-opencode-provider-doc]").count(),
                    "Ein javascript:-Link wurde als Doku-Link gerendert",
                )
                connected = explorer.locator(
                    "[data-nv-opencode-provider-option='opencode']")
                self.assertIn(
                    badge, connected.inner_text() or "",
                    "Die Verbunden-Badge fehlt in " + language,
                )

                search.fill("anthropic")
                self.wait_until(
                    lambda: not explorer.locator(
                        "[data-nv-opencode-provider-option='opencode-go']"
                    ).is_visible(),
                    timeout=10, message="Die Suche filtert die Optionen nicht",
                )
                self.assertTrue(selected.is_visible(),
                                "Die Suche versteckt den Treffer")
                search.fill("")

                posts = []

                def capture(request):
                    if (request.method == "POST"
                            and request.url.endswith("/api/setup/opencode")):
                        try:
                            posts.append(json.loads(request.post_data or "{}"))
                        except ValueError:
                            pass

                self.page.on("request", capture)
                selected.click()
                self.panel().locator("[data-nv-opencode-secret]").fill(secret)
                self.panel().locator("[data-nv-opencode-save-key]").click()
                self.wait_until(
                    lambda: any(
                        post.get("action") == "add_key"
                        and post.get("provider") == "anthropic"
                        for post in posts
                    ),
                    timeout=20,
                    message="add_key wurde nicht mit der gewählten ID gerufen",
                )
                self.wait_until(
                    lambda: ((self.opencode_state().get("vault") or {})
                             .get("selected") or {}).get("name") == "anthropic",
                    timeout=20, message="Der Katalog-Anbieter wurde nicht gespeichert",
                )
                self.assertNotIn(secret, self.panel().inner_text() or "")
                self.assertNotIn(
                    secret, json.dumps(self.opencode_state(), ensure_ascii=False)
                )
                self.assert_no_page_errors()

    def test_provider_choice_search_and_secret_survive_the_guide_poll_before_setup(self):
        """Vorbedingung: Zustand D, Anbieterkatalog, Karte ``provider`` sichtbar.

        Aktion: im Explorer ``openai`` wählen, Suchtext und einen Schlüssel
        eintragen und länger als ein Poll-Intervall warten. Erwartung: der
        Anleitungs-Poll baut das Panel nicht neu auf, Suchtext und Schlüssel
        bleiben stehen, die Explorer-Auswahl bleibt markiert und der
        Anbieterbereich nennt weiterhin OpenAI. Fehlerfall: der periodische
        Poll ersetzt das ganze Panel, leert die Eingaben und lässt die
        Oberfläche flackern. Gegenprobe: ein echter Zustandswechsel (Zugang
        vorhanden) erreicht das Panel weiterhin.
        """
        self.ready_marker.write_text("ready", encoding="utf-8")
        self.post_language("en")
        self.open_setup()
        self.select_step("opencode")
        self.wait_until(
            lambda: self.opencode_state().get("state") == "D", timeout=25,
            message="Zustand D wurde nicht erreicht")
        self.page.locator("[data-nv-guide='provider']").wait_for(
            state="visible", timeout=20000)

        self.choose_provider("openai")
        search = "open"
        secret = "sk-" + "GH335" + "Poll" + "Key1234"
        self.panel().locator("[data-nv-opencode-provider-search]").fill(search)
        self.panel().locator("[data-nv-opencode-secret]").first.fill(secret)
        self.mark_panel()

        seen = self.watch_setup_requests()
        self.wait_for_guide_poll(seen)

        self.assert_poll_kept_typed_input(search, secret)
        self.assertEqual(
            "true",
            self.provider_option("openai").get_attribute("data-selected"),
            "Der Poll verlor die markierte Anbieterwahl")
        self.wait_for_setup_provider("OpenAI")
        self.assert_no_page_errors()

        # Gegenprobe: Ein echter Zustandswechsel wird weiterhin übernommen.
        self.auth_marker.write_text("ready", encoding="utf-8")
        self.panel().locator("[data-nv-opencode-refresh]").click()
        self.wait_until(
            lambda: self.panel().locator("[data-nv-opencode]").first.get_attribute(
                "data-nv-opencode-state") == "F",
            timeout=25,
            message="Der Zustandswechsel nach dem Poll erreichte das Panel nicht")
        self.wait_for_setup_provider("OpenAI")

    def test_provider_choice_search_and_secret_survive_the_guide_poll_when_ready(self):
        """Vorbedingung: Zustand F (OpenCode bereit), Karte ``provider`` sichtbar.

        Aktion: im Explorer ``openai`` wählen, Suchtext und einen weiteren
        Schlüssel eintragen und länger als ein Poll-Intervall warten.
        Erwartung: der Poll ersetzt das Panel nicht, die Eingaben und die
        markierte Auswahl bleiben erhalten und der Anbieterbereich nennt
        weiterhin OpenAI. Fehlerfall: der Poll flackert auch im fertigen
        Schritt und leert die Felder.
        """
        self.ready_marker.write_text("ready", encoding="utf-8")
        self.auth_marker.write_text("ready", encoding="utf-8")
        self.post_language("en")
        self.open_setup()
        self.select_step("opencode")
        self.wait_until(
            lambda: self.opencode_state().get("state") == "F", timeout=25,
            message="Zustand F wurde nicht erreicht")
        self.page.locator("[data-nv-guide='provider']").wait_for(
            state="visible", timeout=20000)

        self.choose_provider("openai")
        search = "open"
        secret = "sk-" + "GH335" + "Ready" + "Key1234"
        self.panel().locator("[data-nv-opencode-provider-search]").fill(search)
        self.panel().locator("[data-nv-opencode-secret]").first.fill(secret)
        self.mark_panel()

        seen = self.watch_setup_requests()
        self.wait_for_guide_poll(seen)

        self.assert_poll_kept_typed_input(search, secret)
        self.assertEqual(
            "true",
            self.provider_option("openai").get_attribute("data-selected"),
            "Der Poll verlor die markierte Anbieterwahl im Zustand F")
        self.wait_for_setup_provider("OpenAI")
        self.assert_no_page_errors()

    def test_each_selected_provider_gets_a_guided_setup_and_keys_accumulate(self):
        """Vorbedingung: Zustand D, Anbieterkatalog mit OpenAI und Anthropic.

        Aktion: ``openai`` wählen und dessen geführte Einrichtung prüfen und
        speichern, danach ``anthropic`` wählen und ebenfalls speichern.
        Erwartung: der Bereich ``data-nv-opencode-setup`` nennt den Anbieter,
        verlinkt eine HTTPS-Dokumentation und zeigt nummerierte Schritte samt
        Schlüsselfeld und Speichern; ``add_key`` erhält die gewählte ID; nach
        dem zweiten Anbieter stehen beide Einträge im Tresor und als
        vorhandene Schlüssel in der Oberfläche, auch nach dem Neuladen.
        Fehlerfall: die Einrichtung ist nicht anbieterbezogen, speichert eine
        feste ID oder der zweite Anbieter ersetzt den ersten. Der zuletzt
        gespeicherte Anbieter Anthropic hat kein Modell in der Attrappen-
        Modellliste; seine automatische Prüfung endet daher ``unchecked``
        und der Schritt nach dem Neuladen in D (nicht F) – die beiden
        Tresoreinträge bleiben davon unberührt.
        """
        self.ready_marker.write_text("ready", encoding="utf-8")
        self.post_language("en")
        self.open_setup()
        self.select_step("opencode")
        self.wait_until(
            lambda: self.opencode_state().get("state") == "D", timeout=25,
            message="Zustand D wurde nicht erreicht")

        self.choose_provider("openai")
        self.wait_for_setup_provider("OpenAI")
        section = self.setup_section()
        doc_openai = self.setup_doc_href()
        self.assertTrue(
            doc_openai.startswith("https://"),
            "Die Anbieter-Einrichtung verlinkt keine HTTPS-Dokumentation: "
            + repr(doc_openai))
        steps = section.locator("ol li")
        self.assertGreaterEqual(
            steps.count(), 2,
            "Die Anbieter-Einrichtung zeigt keine nummerierten Schritte")
        self.assertTrue(
            (steps.first.inner_text() or "").strip(),
            "Der erste Einrichtungsschritt ist leer")
        self.assertGreater(
            section.locator("[data-nv-opencode-secret]").count(), 0,
            "Der Anbieter-Einrichtung fehlt das Schlüsselfeld")
        self.assertGreater(
            section.locator("[data-nv-opencode-save-key]").count(), 0,
            "Der Anbieter-Einrichtung fehlt der Speichern-Knopf")
        self.assertEqual(
            "Save key",
            (section.locator(
                "[data-nv-opencode-save-key]").first.inner_text()
             or "").strip(),
            "Der Schlüssel-Knopf heißt nicht eindeutig „Save key“: "
            + repr(section.locator(
                "[data-nv-opencode-save-key]").first.inner_text() or ""))

        posts = []

        def capture(request):
            if (request.method == "POST"
                    and request.url.endswith("/api/setup/opencode")):
                try:
                    posts.append(json.loads(request.post_data or "{}"))
                except ValueError:
                    pass

        self.page.on("request", capture)
        first_secret = "sk-" + "GH335" + "OpenAI" + "Key1234"
        section.locator("[data-nv-opencode-secret]").first.fill(first_secret)
        first_save = section.locator("[data-nv-opencode-save-key]").first
        self.wait_until(
            lambda: not first_save.is_disabled(), timeout=20,
            message="Speichern blieb für OpenAI gesperrt")
        first_save.click()
        self.wait_until(
            lambda: ((self.opencode_state().get("vault") or {})
                     .get("selected") or {}).get("name") == "openai",
            timeout=25,
            message="Der OpenAI-Schlüssel wurde nicht gespeichert")
        self.assertTrue(
            any(post.get("action") == "add_key"
                and post.get("provider") == "openai" for post in posts),
            "add_key wurde nicht mit der OpenAI-ID gerufen: " + repr(posts))
        self.assertNotIn(
            first_secret,
            json.dumps(self.opencode_state(), ensure_ascii=False))

        self.choose_provider("anthropic")
        self.wait_for_setup_provider("Anthropic")
        doc_anthropic = self.setup_doc_href()
        self.assertTrue(
            doc_anthropic.startswith("https://"),
            "Anthropic verlinkt keine HTTPS-Dokumentation: "
            + repr(doc_anthropic))
        self.assertNotEqual(
            doc_openai, doc_anthropic,
            "Die Einrichtung verlinkt für beide Anbieter dieselbe Dokumentation")

        second_secret = "sk-" + "GH335" + "Anthropic" + "Key1234"
        section = self.setup_section()
        section.locator("[data-nv-opencode-secret]").first.fill(second_secret)
        second_save = section.locator("[data-nv-opencode-save-key]").first
        self.wait_until(
            lambda: not second_save.is_disabled(), timeout=20,
            message="Speichern blieb für Anthropic gesperrt")
        second_save.click()
        self.wait_until(
            lambda: ((self.opencode_state().get("vault") or {})
                     .get("selected") or {}).get("name") == "anthropic",
            timeout=25,
            message="Der Anthropic-Schlüssel wurde nicht gespeichert")

        entries = {
            str(entry.get("name") or "")
            for entry in ((self.opencode_state().get("vault") or {})
                          .get("entries") or [])
            if isinstance(entry, dict)
        }
        self.assertTrue(
            {"openai", "anthropic"} <= entries,
            "Der Tresor verlor den ersten Anbieter: " + repr(sorted(entries)))
        for name in ("openai", "anthropic"):
            row = self.panel().locator(
                "[data-nv-opencode-vault-entry='%s']" % name)
            # GH-419: Der Store-Sync verlangsamt die Schreibantwort; die
            # Oberfläche lädt den Tresor danach asynchron neu. Auf die
            # gerenderte Zeile warten statt den Stand von gestern zu
            # prüfen (wie weiter unten nach dem Neuladen).
            self.wait_until(
                lambda row=row: row.count() > 0, timeout=15,
                message="Der vorhandene Schlüssel " + name
                + " fehlt in der Oberfläche")

        self.open_setup()
        self.select_step("opencode")
        # Anthropic hat kein Attrappen-Modell: Prüfung ``unchecked``, der
        # Tresor-Provider gilt nicht als verbunden, also Zustand D statt F.
        self.wait_until(
            lambda: self.opencode_state().get("state") == "D"
            and ((self.opencode_state().get("access") or {}).get("check") or {})
            .get("result") == "unchecked",
            timeout=25,
            message="Nach dem Neuladen wurde D mit unchecked nicht erreicht")
        self.wait_until(
            lambda: "not checked" in (
                self.panel().inner_text() or "").lower(),
            timeout=15,
            message="Der unchecked-Anbieter zeigt keinen Not-checked-Status")
        for name in ("openai", "anthropic"):
            row = self.panel().locator(
                "[data-nv-opencode-vault-entry='%s']" % name)
            self.wait_until(
                lambda row=row: row.count() > 0, timeout=15,
                message="Der Schlüssel " + name + " verschwand nach dem Neuladen")
        self.assert_no_page_errors()

    def test_custom_provider_card_remains_available_in_de_and_en(self):
        """Vorbedingung: OpenCode installiert, DE und EN.

        Aktion: OpenCode-Schritt öffnen. Erwartung: die Karte „Eigener Anbieter
        (API-Schlüssel)“ bleibt als manuelle Eingabe sichtbar und ist in beiden
        Sprachen übersetzt. Fehlerfall: die Karte wurde durch den Explorer
        ersetzt.
        """
        self.ready_marker.write_text("ready", encoding="utf-8")
        for language, title in (
            ("de", "Eigener Anbieter (API-Schlüssel)"),
            ("en", "Own provider (API key)"),
        ):
            with self.subTest(language=language):
                self.post_language(language)
                self.open_setup()
                self.select_step("opencode")
                custom = self.panel().locator("[data-nv-opencode-provider-custom]")
                custom.wait_for(state="visible", timeout=20000)
                self.assertIn(title, custom.inner_text() or "",
                              "Die manuelle Eingabe fehlt in " + language)
        self.assert_no_page_errors()


class KeyCheckAfterSaveUITest(SetupUIBase):
    """Automatische Schlüsselprüfung nach dem Speichern (GH-373).

    Der Standard-Anbieter ``opencode`` hat mit ``opencode/free-test`` ein
    Modell in der Attrappenliste; die ``run``-Marker der Attrappe steuern,
    ob diese Prüfung gültig, abgelehnt oder nicht prüfbar endet. Geprüft
    werden die sichtbare Oberfläche, der API-Zustand (``state`` und
    ``access.check``) und der Zustand der Anleitungs-Karte ``provider``.
    """

    test_00_fresh_install_redirects_to_setup_only_once = None
    test_new_project_enables_the_workpackage_option_on_finish = None
    test_language_switch_changes_visible_texts_and_keeps_progress = None
    test_no_horizontal_page_scroll_at_390px_in_de_and_en = None
    test_opencode_version_is_detected_without_access = None
    test_six_tabs_keyboard_navigation_and_visible_focus = None
    test_skipped_step_is_visible_and_survives_reload = None

    def reset_key_state(self):
        (self.state_dir / "keys.json").unlink(missing_ok=True)
        (self.state_dir / "key_check.json").unlink(missing_ok=True)
        # GH-419: Auch der Attrappen-Store gehoert zum Ruecksetzstand,
        # sonst meldet die Anmeldeliste den Eintrag der letzten Runde.
        self.store_file.unlink(missing_ok=True)
        self.import_fail_marker.unlink(missing_ok=True)
        self.run_log.unlink(missing_ok=True)
        self.run_rejected_marker.unlink(missing_ok=True)
        self.run_network_marker.unlink(missing_ok=True)
        self.run_delay_marker.unlink(missing_ok=True)
        self.auth_marker.unlink(missing_ok=True)
        self.auth_import_delay_marker.unlink(missing_ok=True)

    def panel(self):
        return self.page.locator("[role='tabpanel'][data-nv-setup-panel]")

    def set_run_delay(self, seconds=3):
        """Verzögert den ``run``-Aufruf der Attrappe um ``seconds``.

        Nur die Fälle zur laufenden Schlüsselprüfung legen den Marker an;
        ``reset_key_state`` und ``setUp`` entfernen ihn für alle anderen.
        """
        self.run_delay_marker.write_text(str(seconds), encoding="utf-8")

    def set_auth_import_delay(self, seconds=4):
        """Verzögert den ersten echten ``auth import`` der Attrappe.

        ``add_key`` schreibt vor dem Sync den ``pending``-Stand; der
        einmalige Import-Delay hält den Schreibvorgang danach offen,
        während GET/Polls den ``pending``-Stand schon lesen können. Der
        Marker wird von der Attrappe verbraucht, sodass die spätere
        ``check_key``-Synchronisation nicht erneut wartet.
        """
        self.auth_import_delay_marker.write_text(
            str(seconds), encoding="utf-8")

    @staticmethod
    def key_check_texts(language):
        """Vertragstexte der laufenden und abgeschlossenen Prüfung."""
        if language == "de":
            return {
                "running": ("Prüfung läuft", "bis zu einer Minute"),
                "checking_status": "Wird geprüft",
                "forbidden": (
                    "Noch kein Modellanbieter verbunden.",
                    "No model provider is connected yet.",
                    "No model provider connected yet.",
                    "Kein Modell gewählt",
                    "No model selected",
                ),
                "connected": "Verbunden",
                "reachable": "Erreichbar",
                "ready": "OpenCode ist bereit.",
                "rejected_alert": "abgelehnt",
                "retry": "Erneut prüfen",
                "not_checked": "nicht geprüft",
                "timeout_alert": "zeitüberschreitung",
            }
        return {
            "running": ("The check is running", "up to a minute"),
            "checking_status": "Checking",
            "forbidden": (
                "Noch kein Modellanbieter verbunden.",
                "No model provider is connected yet.",
                "No model provider connected yet.",
                "Kein Modell gewählt",
                "No model selected",
            ),
            "connected": "Connected",
            "reachable": "Reachable",
            "ready": "OpenCode is ready.",
            "rejected_alert": "rejected",
            "retry": "Check again",
            "not_checked": "not checked",
            "timeout_alert": "timeout",
        }

    def run_log_lines(self):
        if not self.run_log.exists():
            return []
        text = self.run_log.read_text(encoding="utf-8", errors="replace")
        return [line for line in text.splitlines() if line.strip()]

    def assert_running_key_check_state(self, language):
        """Laufende Prüfung: eigener Prüfzustand ohne Gegenmeldungen.

        Während der verzögerten Prüfung darf der Schritt weder die
        Banner-Warnung „kein Anbieter verbunden“ noch den Modellstatus
        „kein Modell gewählt“ zeigen; die allgemeine Busy-/Ladezeile
        wird durch den Prüfzustand ersetzt.
        """
        texts = self.key_check_texts(language)
        pending = self.panel().locator(
            "[data-nv-opencode-key-check='pending']")
        self.wait_until(
            lambda: pending.count() > 0 and pending.first.is_visible(),
            timeout=15,
            message="Der Prüfzustand (pending) ist während der "
                    "verzögerten Prüfung nicht sichtbar")
        pending_text = pending.first.inner_text() or ""
        for phrase in texts["running"]:
            self.assertIn(
                phrase, pending_text,
                "Der laufende Prüfzustand nennt %r nicht (%s): %r"
                % (phrase, language, pending_text))
        panel_text = self.panel().inner_text() or ""
        for phrase in texts["forbidden"]:
            self.assertNotIn(
                phrase, panel_text,
                "Während der Prüfung steht die Gegenmeldung %r (%s) "
                "weiter im Panel: %r" % (phrase, language, panel_text))
        self.assertEqual(
            0,
            self.panel().locator(
                "[data-nv-opencode-banner='D']").count(),
            "Während der Prüfung steht das D-Banner im Panel")
        self.assertEqual(
            0,
            self.panel().locator(
                "[data-nv-opencode-status-item='model']").count(),
            "Während der Prüfung steht ein Modellstatus in der Statusleiste")
        access = self.panel().locator(
            "[data-nv-opencode-status-item='access']")
        self.assertEqual(1, access.count(),
                         "Der Zugangsstatus fehlt während der Prüfung")
        self.assertIn(
            texts["checking_status"], access.first.inner_text() or "",
            "Der Zugang zeigt während der Prüfung kein %r (%s): %r"
            % (texts["checking_status"], language,
               access.first.inner_text() or ""))
        self.assertEqual(
            0, self.panel().locator("[data-nv-opencode-busy]").count(),
            "Während der Prüfung steht die allgemeine Busy-Zeile im Panel")
        self.assertEqual(
            0,
            self.panel().locator(
                "[data-nv-opencode-models-loading]").count(),
            "Während der Prüfung steht die Modelle-Ladezeile im Panel")

    def assert_running_key_check_state_or_drain(self, language,
                                                  terminal_result):
        """Wie ``assert_running_key_check_state``, aber ohne Spillover.

        Scheitert die Zwischenzustands-Prüfung, läuft die verzögerte
        Attrappen-Prüfung serverseitig noch; sie würde sonst in den
        nächsten Sprach-Durchlauf schreiben. Deshalb erst auf das
        terminale Prüfergebnis warten und dann den Fehler weiterreichen.
        """
        try:
            self.assert_running_key_check_state(language)
        except AssertionError as error:
            try:
                self.wait_until(
                    lambda: self.check_record().get("result")
                    == terminal_result,
                    timeout=30,
                    message="Die verzögerte Prüfung (%s) erreichte kein "
                            "terminales Ergebnis" % terminal_result)
            except AssertionError:
                pass
            raise error

    def assert_no_pending_busy_or_loading(self, context):
        self.assertEqual(
            0,
            self.panel().locator(
                "[data-nv-opencode-key-check='pending']").count(),
            "Der Prüfzustand (pending) steht weiter im Panel: " + context)
        self.assertEqual(
            0, self.panel().locator("[data-nv-opencode-busy]").count(),
            "Die Busy-Zeile steht weiter im Panel: " + context)
        self.assertEqual(
            0,
            self.panel().locator(
                "[data-nv-opencode-models-loading]").count(),
            "Die Modelle-Ladezeile steht weiter im Panel: " + context)

    def assert_connected_ready_texts(self, language):
        texts = self.key_check_texts(language)
        panel_text = self.panel().inner_text() or ""
        for phrase in (texts["connected"], texts["reachable"],
                       texts["ready"]):
            self.assertIn(
                phrase, panel_text,
                "Nach der gültigen Prüfung fehlt %r (%s): %r"
                % (phrase, language, panel_text))

    def capture_opencode_posts(self):
        posts = []

        def capture(request):
            if (request.method == "POST"
                    and request.url.endswith("/api/setup/opencode")):
                try:
                    posts.append(json.loads(request.post_data or "{}"))
                except ValueError:
                    pass

        self.page.on("request", capture)
        return posts

    @staticmethod
    def posts_with(posts, action):
        return [post for post in posts if post.get("action") == action]

    def check_record(self):
        check = (self.opencode_state().get("access") or {}).get("check")
        return check if isinstance(check, dict) else {}

    def guide_provider_state(self):
        card = self.panel().locator('section[data-nv-guide="provider"]')
        if not card.count():
            return None
        return card.first.get_attribute("data-nv-guide-state")

    def visible_alert_texts(self):
        texts = []
        for node in self.panel().locator("[role='alert']").all():
            if node.is_visible():
                text = (node.inner_text() or "").strip()
                if text:
                    texts.append(text)
        return texts

    def save_default_key(self, secret):
        """Speichert einen Schlüssel für den Standard-Anbieter und wartet
        auf den automatischen ``check_key``-POST mit Zustimmung."""
        self.ready_marker.write_text("ready", encoding="utf-8")
        posts = self.capture_opencode_posts()
        self.open_setup()
        self.select_step("opencode")
        self.wait_until(
            lambda: self.opencode_state().get("state") == "D", timeout=25,
            message="Der Schlüsselbereich (Zustand D) erschien nicht")
        self.find(*self.SECRET_INPUT).fill(secret)
        self.find(*self.SAVE_KEY).click()
        self.wait_until(
            lambda: any(post.get("consent") is True
                        for post in self.posts_with(posts, "check_key")),
            timeout=20,
            message="Nach dem Speichern wurde kein automatischer "
                    "check_key-POST mit consent: true gesendet")
        return posts

    def save_key_with_delayed_add_key(self, language, secret,
                                      rejected=False):
        """Speichert einen Schlüssel, dessen ``add_key`` verzögert läuft.

        Die Attrappe wartet im ersten ``auth import`` (also im Sync nach
        dem serverseitigen ``pending``-Schreiben). Gewartet wird, bis der
        Server den ``pending``-Stand meldet; danach stößt ein
        ``visibilitychange`` einen Poll an, der den Stand rendert, während
        ``add_key`` noch läuft. Zurückkommen die mitgeschnittenen POSTs.
        """
        self.reset_key_state()
        if rejected:
            self.run_rejected_marker.write_text("rejected", encoding="utf-8")
        self.set_auth_import_delay(4)
        self.post_language(language)
        self.ready_marker.write_text("ready", encoding="utf-8")
        posts = self.capture_opencode_posts()
        self.open_setup()
        self.select_step("opencode")
        self.wait_until(
            lambda: self.opencode_state().get("state") == "D", timeout=25,
            message="Der Schlüsselbereich (Zustand D) erschien nicht")
        self.find(*self.SECRET_INPUT).fill(secret)
        self.find(*self.SAVE_KEY).click()
        self.wait_until(
            lambda: self.check_record().get("result") == "pending",
            timeout=15,
            message="add_key schrieb keinen pending-Prüfdatensatz, "
                    "während der Sync verzögert läuft")
        self.assertEqual(
            "visible",
            self.page.evaluate("() => document.visibilityState"),
            "Der Poll-Trigger visibilitychange braucht einen sichtbaren Tab")
        # Derselbe Ladevorgang wie beim Rückkehr-Poll: frischer Zustand,
        # Rendern bei Änderung, Auto-Check nur aus dem pending-Stand.
        self.page.evaluate(
            "() => document.dispatchEvent(new Event('visibilitychange'))")
        return posts

    def assert_quiet_while_add_key_runs(self, language, posts):
        """Prüft den Zwischenzustand, bis der erste ``check_key`` startet.

        Solange ``add_key`` noch läuft und der Poll den ``pending``-Stand
        gerendert hat, muss der ruhige Prüfzustand sichtbar bleiben: keine
        Warnung (role=alert), kein D-Banner und keine Gegenmeldung
        „kein Anbieter verbunden“ — und noch kein ``check_key``-POST, weil
        Speichern und Prüfung serialisiert laufen. Der erste
        ``check_key``-POST beendet die Beobachtung; danach muss genau
        dieser eine Lauf mit ``consent: true`` stehen.
        """
        texts = self.key_check_texts(language)
        pending = self.panel().locator(
            "[data-nv-opencode-key-check='pending']")
        seen_pending = False
        deadline = time.time() + 25
        while time.time() < deadline:
            checks = self.posts_with(posts, "check_key")
            if checks:
                break
            if pending.count() > 0 and pending.first.is_visible():
                if not seen_pending:
                    seen_pending = True
                    pending_text = pending.first.inner_text() or ""
                    for phrase in texts["running"]:
                        self.assertIn(
                            phrase, pending_text,
                            "Der ruhige Zustand während add_key nennt %r "
                            "nicht (%s): %r"
                            % (phrase, language, pending_text))
                panel_text = self.panel().inner_text() or ""
                self.assertEqual(
                    [], self.visible_alert_texts(),
                    "Während add_key steht eine Fehlermeldung im Panel "
                    "(%s): %r" % (language, panel_text))
                self.assertEqual(
                    0,
                    self.panel().locator(
                        "[data-nv-opencode-banner='D']").count(),
                    "Während add_key steht das D-Banner im Panel (%s): %r"
                    % (language, panel_text))
                for phrase in texts["forbidden"]:
                    self.assertNotIn(
                        phrase, panel_text,
                        "Während add_key steht die Gegenmeldung %r (%s) "
                        "weiter im Panel: %r" % (phrase, language, panel_text))
            elif seen_pending:
                self.fail(
                    "Der ruhige Prüfzustand verschwand, während add_key "
                    "noch lief (%s); Panel: %r"
                    % (language, self.panel().inner_text() or ""))
            self.page.wait_for_timeout(150)
        self.assertTrue(
            seen_pending,
            "Während add_key wurde nie der ruhige Prüfzustand gerendert; "
            "Panel: %r" % (self.panel().inner_text() or ""))
        checks = self.posts_with(posts, "check_key")
        self.assertEqual(
            1, len(checks),
            "Nach add_key startete nicht genau ein check_key (%s): %r"
            % (language, posts))
        self.assertIs(
            True, checks[0].get("consent"),
            "check_key ohne consent: true: " + repr(checks[0]))

    def assert_secret_nowhere(self, secret):
        self.assertNotIn(secret, self.panel().inner_text() or "")
        self.assertNotIn(secret, self.page.content())
        self.assertNotIn(
            secret, json.dumps(self.opencode_state(), ensure_ascii=False))

    def assert_check_posted_after_save(self, posts):
        actions = [post.get("action") for post in posts]
        self.assertIn("add_key", actions,
                      "add_key fehlt in den POSTs: " + repr(posts))
        self.assertIn("check_key", actions,
                      "check_key fehlt in den POSTs: " + repr(posts))
        self.assertLess(
            actions.index("add_key"), actions.index("check_key"),
            "check_key lief vor dem erfolgreichen add_key: " + repr(posts))
        for post in self.posts_with(posts, "check_key"):
            self.assertIs(
                True, post.get("consent"),
                "check_key ohne consent: true: " + repr(post))

    def test_valid_key_is_checked_after_save_and_shows_connected_in_de_and_en(self):
        """Vorbedingung: Zustand D, Standard-Anbieter mit Attrappen-Modell.

        Aktion: Schlüssel speichern; die Attrappe beendet ``run`` mit OK.
        Erwartung: automatisch ``check_key`` (consent) nach ``add_key``,
        danach Zustand F, Badge „Verbunden“/„Connected“, Karte ``provider``
        erledigt und das Secret nirgends sichtbar.
        """
        for language, badge in (("de", "Verbunden"), ("en", "Connected")):
            with self.subTest(language=language):
                self.reset_key_state()
                self.post_language(language)
                secret = "sk-" + "KeyCheck" + language + "Valid1234"
                posts = self.save_default_key(secret)

                self.wait_until(
                    lambda: self.opencode_state().get("state") == "F"
                    and self.check_record().get("result") == "ok",
                    timeout=30,
                    message="Nach der gültigen Prüfung wurde F/ok nicht erreicht")
                self.wait_until(
                    lambda: badge in (self.panel().inner_text() or ""),
                    timeout=20,
                    message="Die Verbunden-Badge fehlt in " + language)
                self.wait_until(
                    lambda: self.guide_provider_state() == "done",
                    timeout=20,
                    message="Die Karte provider ist nach gültiger Prüfung "
                            "nicht erledigt")
                self.assert_check_posted_after_save(posts)
                self.assertTrue(
                    self.run_log.exists(),
                    "Die gültige Prüfung rief die Attrappe nicht über run auf")
                self.assertIn(
                    "--model",
                    self.run_log.read_text(encoding="utf-8", errors="replace"),
                    "Die Prüfung lief ohne --model: "
                    + repr(self.run_log.read_text(
                        encoding="utf-8", errors="replace")))
                self.assert_secret_nowhere(secret)
                self.assert_no_page_errors()

    def test_delayed_key_check_shows_running_state_then_connected_in_de_and_en(self):
        """Vorbedingung: Zustand D; die Attrappe schläft 3 s in ``run``.

        Aktion: Schlüssel speichern und den Prüfzustand während der
        Verzögerung beobachten. Erwartung: eigener Prüfzustand („Prüfung
        läuft … bis zu einer Minute“ / „The check is running … up to a
        minute“) ohne D-Banner, Modellstatus, Busy- oder Ladezeile;
        danach ohne Neuladen Zustand F mit Verbunden/Erreichbar/Bereit
        (Connected/Reachable/Ready), genau ein ``check_key``-POST und
        genau ein ``run``-Aufruf der Attrappe.
        """
        for language in ("de", "en"):
            with self.subTest(language=language):
                self.reset_key_state()
                self.set_run_delay(3)
                self.post_language(language)
                secret = "sk-" + "KeyCheck" + language + "DelayedValid1234"
                posts = self.save_default_key(secret)
                self.assert_running_key_check_state_or_drain(language, "ok")

                self.wait_until(
                    lambda: self.opencode_state().get("state") == "F"
                    and self.check_record().get("result") == "ok",
                    timeout=30,
                    message="Nach der verzögerten gültigen Prüfung wurde "
                            "F/ok nicht erreicht")
                texts = self.key_check_texts(language)
                self.wait_until(
                    lambda: all(
                        phrase in (self.panel().inner_text() or "")
                        for phrase in (texts["connected"],
                                       texts["reachable"],
                                       texts["ready"])),
                    timeout=20,
                    message="Verbunden/Erreichbar/Bereit fehlt nach der "
                            "Prüfung in " + language)
                self.assert_connected_ready_texts(language)
                self.assert_no_pending_busy_or_loading(
                    "nach erfolgreicher verzögerter Prüfung")
                self.assertEqual(
                    1, len(self.posts_with(posts, "check_key")),
                    "Die verzögerte Prüfung lief nicht genau einmal: "
                    + repr(posts))
                self.assert_check_posted_after_save(posts)
                self.assertEqual(
                    1, len(self.run_log_lines()),
                    "Die Prüfung rief run nicht genau einmal auf: "
                    + repr(self.run_log_lines()))
                self.assertIn("--model", self.run_log_lines()[0])
                self.wait_until(
                    lambda: self.guide_provider_state() == "done",
                    timeout=20,
                    message="Die Karte provider ist nach der verzögerten "
                            "Prüfung nicht erledigt")
                self.assert_secret_nowhere(secret)
                self.assert_no_page_errors()

    def test_delayed_rejected_key_check_shows_running_state_then_alert_in_de_and_en(self):
        """Vorbedingung: Zustand D; ``run`` schläft 3 s und lehnt dann ab.

        Aktion: Schlüssel speichern und den Prüfzustand beobachten.
        Erwartung: derselbe widerspruchsfreie Prüfzustand wie bei der
        gültigen Prüfung; danach eine sichtbare Warnung (role=alert)
        zur Ablehnung, kein Prüf-/Busy-/Ladezustand, kein Bereit-Text
        und keine Connected-Badge, Zustand D, Karte nicht erledigt.
        """
        for language in ("de", "en"):
            with self.subTest(language=language):
                self.reset_key_state()
                self.run_rejected_marker.write_text(
                    "rejected", encoding="utf-8")
                self.set_run_delay(3)
                self.post_language(language)
                secret = "sk-" + "KeyCheck" + language + "DelayedRej1234"
                posts = self.save_default_key(secret)
                self.assert_running_key_check_state_or_drain(
                    language, "rejected")

                self.wait_until(
                    lambda: self.opencode_state().get("state") == "D"
                    and self.check_record().get("result") == "rejected",
                    timeout=30,
                    message="Nach der verzögerten Ablehnung wurde "
                            "D/rejected nicht erreicht")
                texts = self.key_check_texts(language)
                self.wait_until(
                    lambda: any(
                        texts["rejected_alert"] in alert.lower()
                        for alert in self.visible_alert_texts()),
                    timeout=20,
                    message="Die Ablehnung zeigt keine sichtbare Warnung "
                            "in " + language + ": "
                            + repr(self.visible_alert_texts()))
                self.assert_no_pending_busy_or_loading(
                    "nach der Ablehnung")
                panel_text = self.panel().inner_text() or ""
                self.assertNotIn(
                    texts["ready"], panel_text,
                    "Abgelehnter Schlüssel gilt als bereit")
                self.assertEqual(
                    0,
                    self.panel().locator(
                        "[data-nv-opencode-setup-badge='connected']").count(),
                    "Abgelehnter Schlüssel trägt die Connected-Badge")
                self.wait_until(
                    lambda: self.guide_provider_state() not in (None, "done"),
                    timeout=15,
                    message="Die Karte provider fehlt oder ist erledigt")
                self.assertEqual(
                    1, len(self.posts_with(posts, "check_key")),
                    "Die abgelehnte Prüfung lief nicht genau einmal: "
                    + repr(posts))
                self.assert_check_posted_after_save(posts)
                self.assertEqual(
                    1, len(self.run_log_lines()),
                    "Die Ablehnung rief run nicht genau einmal auf: "
                    + repr(self.run_log_lines()))
                self.assert_secret_nowhere(secret)
                self.assert_no_page_errors()

    def test_rejected_key_warns_and_stays_unconnected_in_de_and_en(self):
        """Vorbedingung: Zustand D; die Attrappe lehnt ``run`` mit 401 ab.

        Aktion: Schlüssel speichern. Erwartung: Warnung mit role=alert,
        kein „Verbunden“/„Connected“, kein Bereit-Text, Zustand D, Karte
        nicht erledigt.
        """
        for language, badge, ready_text in (
                ("de", "Verbunden", "OpenCode ist bereit."),
                ("en", "Connected", "OpenCode is ready.")):
            with self.subTest(language=language):
                self.reset_key_state()
                self.run_rejected_marker.write_text("rejected", encoding="utf-8")
                self.post_language(language)
                secret = "sk-" + "KeyCheck" + language + "Rejected1234"
                posts = self.save_default_key(secret)

                self.wait_until(
                    lambda: self.opencode_state().get("state") == "D"
                    and self.check_record().get("result") == "rejected",
                    timeout=30,
                    message="Nach der Ablehnung wurde D/rejected nicht erreicht")
                self.wait_until(
                    lambda: bool(self.visible_alert_texts()),
                    timeout=20,
                    message="Die Ablehnung zeigt keine sichtbare Warnung")
                panel_text = self.panel().inner_text() or ""
                # GH-419: Die Enge gilt der Connected-Badge selbst (siehe
                # unten); das OAuth-Badge derselben Sektion enthaelt im EN
                # das Wort "Connected" und ist kein Verbunden-Urteil.
                self.assertNotIn(ready_text, panel_text,
                                 "Abgelehnter Schlüssel gilt als bereit")
                self.assertEqual(
                    0,
                    self.panel().locator(
                        "[data-nv-opencode-setup-badge='connected']").count(),
                    "Abgelehnter Schlüssel trägt die Connected-Badge")
                self.wait_until(
                    lambda: self.guide_provider_state() not in (None, "done"),
                    timeout=15,
                    message="Die Karte provider fehlt oder ist erledigt")
                self.assert_check_posted_after_save(posts)
                self.assert_secret_nowhere(secret)
                self.assert_no_page_errors()

    def test_unchecked_key_shows_not_checked_and_no_connected_in_de_and_en(self):
        """Vorbedingung: Zustand D; die Attrappe meldet einen Netzfehler.

        Aktion: Schlüssel speichern (verzögerte Prüfung). Erwartung:
        während der Prüfung der eigene Prüfzustand, danach eine sichtbare
        Warnung mit „Nicht geprüft“/„Not checked“ und dem Zeitgrund
        (Exit 124 → ``timeout``), kein „Verbunden“/„Connected“, Zustand D
        und die Karte bleibt offen. Kein dauerhafter Prüf-/Busy-Zustand.
        """
        for language, badge, phrase in (
                ("de", "Verbunden", "nicht geprüft"),
                ("en", "Connected", "not checked")):
            with self.subTest(language=language):
                self.reset_key_state()
                self.run_network_marker.write_text("offline", encoding="utf-8")
                self.set_run_delay(3)
                self.post_language(language)
                secret = "sk-" + "KeyCheck" + language + "Offline1234"
                posts = self.save_default_key(secret)
                self.assert_running_key_check_state_or_drain(
                    language, "unchecked")

                self.wait_until(
                    lambda: self.opencode_state().get("state") == "D"
                    and self.check_record().get("result") == "unchecked",
                    timeout=30,
                    message="Im Offline-Fall wurde D/unchecked nicht erreicht")
                self.assertEqual(
                    "timeout", self.check_record().get("reason"),
                    "Exit 124 wurde nicht als timeout klassifiziert: "
                    + repr(self.check_record()))
                texts = self.key_check_texts(language)
                self.wait_until(
                    lambda: any(
                        phrase in alert.lower()
                        and texts["timeout_alert"] in alert.lower()
                        for alert in self.visible_alert_texts()),
                    timeout=20,
                    message="Die unchecked-Warnung (role=alert) mit %r und "
                            "dem Zeitgrund fehlt in %s: %r"
                            % (phrase, language, self.visible_alert_texts()))
                self.assert_no_pending_busy_or_loading(
                    "unchecked/timeout bleibt als Prüfung stehen")
                self.wait_until(
                    lambda: phrase in (self.panel().inner_text() or "").lower(),
                    timeout=20,
                    message="Der Status '" + phrase + "' fehlt in " + language)
                # Wie im Ablehnungsfall: massgeblich ist die Connected-
                # Badge der Setup-Sektion, nicht das Wort im OAuth-Badge.
                self.assertEqual(
                    0,
                    self.panel().locator(
                        "[data-nv-opencode-setup-badge='connected']").count(),
                    "Nicht geprüfter Schlüssel trägt die Connected-Badge")
                self.wait_until(
                    lambda: self.guide_provider_state() not in (None, "done"),
                    timeout=15,
                    message="Die Karte provider fehlt oder ist erledigt")
                self.assert_check_posted_after_save(posts)
                self.assert_secret_nowhere(secret)
                self.assert_no_page_errors()

    def test_pending_check_on_render_runs_exactly_once(self):
        """Vorbedingung: Schlüssel per API gespeichert, Prüfung ``pending``.

        Aktion: Assistent öffnen (Rendern sieht ``pending``) und eine
        Poll-Periode warten. Erwartung: genau ein automatischer
        ``check_key``-POST mit consent, danach F mit Badge, kein zweiter
        Lauf und kein Secret in der Oberfläche.
        """
        self.reset_key_state()
        self.ready_marker.write_text("ready", encoding="utf-8")
        self.post_language("de")
        secret = "sk-" + "KeyCheck" + "Pending1234"
        status, body = self.request(
            "POST", "/api/setup/opencode",
            {"action": "add_key", "provider": "opencode", "secret": secret},
            self.token)
        self.assertEqual(200, status, body)
        self.wait_until(
            lambda: self.check_record().get("result") == "pending",
            timeout=15,
            message="add_key legte keinen pending-Prüfdatensatz an")

        posts = self.capture_opencode_posts()
        self.open_setup()
        self.select_step("opencode")
        self.wait_until(
            lambda: any(post.get("consent") is True
                        for post in self.posts_with(posts, "check_key")),
            timeout=20,
            message="Beim Rendern mit pending lief kein check_key")
        self.wait_until(
            lambda: self.opencode_state().get("state") == "F"
            and self.check_record().get("result") == "ok",
            timeout=30,
            message="Nach der Pending-Prüfung wurde F/ok nicht erreicht")
        self.wait_until(
            lambda: "Verbunden" in (self.panel().inner_text() or ""),
            timeout=20, message="Die Verbunden-Badge fehlt nach pending")

        # Länger als ein Poll-Intervall warten: kein Endlosschleifen-Polling.
        self.page.wait_for_timeout(6500)
        checks = self.posts_with(posts, "check_key")
        self.assertEqual(
            1, len(checks),
            "Die Pending-Prüfung lief nicht genau einmal: " + repr(checks))
        self.assertIs(True, checks[0].get("consent"))
        self.assert_secret_nowhere(secret)
        self.assert_no_page_errors()

    def test_check_post_failure_shows_alert_with_retry_and_recovers(self):
        """Vorbedingung: Schlüssel per API gespeichert, Prüfung ``pending``.

        Aktion: den ersten ``check_key``-POST im Browser abbrechen
        (``page.route``; ``add_key`` und GET laufen unverändert weiter),
        dann den angebotenen Retry-Knopf klicken. Erwartung: sichtbare
        Fehlermeldung (role=alert) mit Retry-Knopf, kein Prüf-/Busy-/
        Ladezustand und kein Connected/Ready; der Klick sendet erneut
        ``check_key`` mit ``consent: true`` und die Oberfläche erreicht
        danach ohne Neuladen F mit Verbunden/Erreichbar/Bereit.
        """
        self.reset_key_state()
        self.ready_marker.write_text("ready", encoding="utf-8")
        self.post_language("de")
        secret = "sk-" + "KeyCheck" + "PostFail1234"
        status, body = self.request(
            "POST", "/api/setup/opencode",
            {"action": "add_key", "provider": "opencode", "secret": secret},
            self.token)
        self.assertEqual(200, status, body)
        self.wait_until(
            lambda: self.check_record().get("result") == "pending",
            timeout=15,
            message="add_key legte keinen pending-Prüfdatensatz an")

        posts = self.capture_opencode_posts()
        intercepted = {"check_bodies": [], "first_failed": False}

        def route_opencode(route):
            request = route.request
            if (request.method == "POST"
                    and "/api/setup/opencode" in request.url):
                try:
                    payload = json.loads(request.post_data or "{}")
                except ValueError:
                    payload = {}
                if payload.get("action") == "check_key":
                    intercepted["check_bodies"].append(payload)
                    if not intercepted["first_failed"]:
                        intercepted["first_failed"] = True
                        route.abort()
                        return
            route.continue_()

        self.page.route("**/api/setup/opencode", route_opencode)
        self.open_setup()
        self.select_step("opencode")

        retry = self.panel().locator(
            "[data-nv-opencode-key-check-retry]")
        self.wait_until(
            lambda: retry.count() > 0 and retry.first.is_visible(),
            timeout=20,
            message="Nach dem fehlgeschlagenen check_key-POST fehlt der "
                    "Retry-Knopf [data-nv-opencode-key-check-retry]")
        self.assertTrue(
            self.visible_alert_texts(),
            "Der fehlgeschlagene check_key-POST zeigt keine sichtbare "
            "Fehlermeldung (role=alert): " + repr(self.visible_alert_texts()))
        self.assert_no_pending_busy_or_loading(
            "der fehlgeschlagene check_key-POST bleibt als Prüfung stehen")
        panel_text = self.panel().inner_text() or ""
        self.assertNotIn(
            "OpenCode ist bereit.", panel_text,
            "Fehlgeschlagener POST gilt als bereit")
        self.assertEqual(
            0,
            self.panel().locator(
                "[data-nv-opencode-setup-badge='connected']").count(),
            "Fehlgeschlagener POST trägt die Connected-Badge")
        self.assertEqual(
            1, len(intercepted["check_bodies"]),
            "Vor dem Retry lief nicht genau ein check_key-POST: "
            + repr(intercepted["check_bodies"]))
        self.assertIs(
            True, intercepted["check_bodies"][0].get("consent"),
            "Erster check_key ohne consent: true: "
            + repr(intercepted["check_bodies"]))

        retry.first.click()
        self.wait_until(
            lambda: self.opencode_state().get("state") == "F"
            and self.check_record().get("result") == "ok",
            timeout=30,
            message="Nach dem Retry wurde F/ok nicht erreicht")
        texts = self.key_check_texts("de")
        self.wait_until(
            lambda: all(
                phrase in (self.panel().inner_text() or "")
                for phrase in (texts["connected"], texts["reachable"],
                               texts["ready"])),
            timeout=20,
            message="Verbunden/Erreichbar/Bereit fehlt nach dem Retry")
        self.assert_connected_ready_texts("de")
        self.assert_no_pending_busy_or_loading("nach dem Retry")
        self.assertEqual(
            0, retry.count(),
            "Der Retry-Knopf steht nach erfolgreichem Retry weiter im Panel")
        # Die über die Route durchgelassene Wiederholung muss auch im
        # normalen Request-Mitschnitt erscheinen (der abgebrochene erste
        # Versuch wird dort nicht zuverlässig als POST gezählt; massgeblich
        # sind die beiden Route-Körper unten).
        self.assertTrue(
            any(post.get("consent") is True
                for post in self.posts_with(posts, "check_key")),
            "Der Retry sendete keinen durchgelassenen check_key-POST "
            "mit consent: " + repr(posts))
        self.assertEqual(
            2, len(intercepted["check_bodies"]),
            "Die Route sah keinen zweiten check_key-POST: "
            + repr(intercepted["check_bodies"]))
        for payload in intercepted["check_bodies"]:
            self.assertIs(
                True, payload.get("consent"),
                "Retry-check_key ohne consent: true: " + repr(payload))
        self.assertEqual(
            1, len(self.run_log_lines()),
            "Nur der durchgelassene Retry darf run aufrufen: "
            + repr(self.run_log_lines()))
        self.assert_secret_nowhere(secret)
        self.assert_no_page_errors()

    def test_delayed_add_key_with_pending_poll_stays_quiet_then_connected(self):
        """Vorbedingung: Zustand D; ``add_key`` wartet im Sync nach dem
        serverseitigen ``pending``-Schreiben.

        Aktion: Schlüssel speichern und während des laufenden ``add_key``
        einen Poll mit dem ``pending``-Stand rendern lassen. Erwartung:
        der ruhige Prüfzustand bleibt sichtbar — keine rote Fehlermeldung,
        kein D-Banner und kein „Noch kein Modellanbieter verbunden“ /
        „No model provider is connected yet“ — und kein ``check_key``
        läuft parallel zum Speichern. Nach dem Abschluss von ``add_key``
        startet genau ein ``check_key`` mit ``consent: true``; der
        gültige Schlüssel endet in Verbunden/Erreichbar/Bereit
        (Connected/Reachable/Ready) in beiden Sprachen.
        """
        for language in ("de", "en"):
            with self.subTest(language=language):
                secret = "sk-" + "KeyCheck" + language + "SlowAdd1234"
                posts = self.save_key_with_delayed_add_key(language, secret)
                self.assert_quiet_while_add_key_runs(language, posts)

                self.wait_until(
                    lambda: self.opencode_state().get("state") == "F"
                    and self.check_record().get("result") == "ok",
                    timeout=30,
                    message="Nach dem verzögerten add_key wurde F/ok "
                            "nicht erreicht")
                texts = self.key_check_texts(language)
                self.wait_until(
                    lambda: all(
                        phrase in (self.panel().inner_text() or "")
                        for phrase in (texts["connected"],
                                       texts["reachable"],
                                       texts["ready"])),
                    timeout=20,
                    message="Verbunden/Erreichbar/Bereit fehlt nach der "
                            "Prüfung in " + language)
                self.assert_connected_ready_texts(language)
                self.assert_no_pending_busy_or_loading(
                    "nach der Prüfung mit verzögertem add_key")
                self.assertEqual(
                    1, len(self.posts_with(posts, "add_key")),
                    "add_key lief nicht genau einmal: " + repr(posts))
                self.assertEqual(
                    1, len(self.posts_with(posts, "check_key")),
                    "check_key lief nicht genau einmal: " + repr(posts))
                self.assert_check_posted_after_save(posts)
                self.assertEqual(
                    1, len(self.run_log_lines()),
                    "Die Prüfung rief run nicht genau einmal auf: "
                    + repr(self.run_log_lines()))
                self.wait_until(
                    lambda: self.guide_provider_state() == "done",
                    timeout=20,
                    message="Die Karte provider ist nach der Prüfung "
                            "nicht erledigt")
                self.assert_secret_nowhere(secret)
                self.assert_no_page_errors()

    def test_delayed_add_key_with_pending_poll_then_rejected_with_retry(self):
        """Vorbedingung: wie oben, aber die Attrappe lehnt ``run`` ab.

        Aktion: Schlüssel mit verzögertem ``add_key`` und zwischen-
        zeitlichem ``pending``-Poll speichern. Erwartung: derselbe ruhige
        Zwischenzustand ohne Fehlermeldung, D-Banner oder Gegenmeldung
        und ohne paralleles ``check_key``; danach genau ein ``check_key``
        mit ``consent: true`` und ein echter Prüffehler (Ablehnung,
        role=alert) mit Retry-Knopf („Erneut prüfen“ / „Check again“).
        Erneut prüfen nach Wegfall der Ablehnungs-Attrappe führt ohne
        Neuladen zu F mit Verbunden/Erreichbar/Bereit.
        """
        for language in ("de", "en"):
            with self.subTest(language=language):
                secret = "sk-" + "KeyCheck" + language + "SlowAddRej1234"
                posts = self.save_key_with_delayed_add_key(
                    language, secret, rejected=True)
                self.assert_quiet_while_add_key_runs(language, posts)

                self.wait_until(
                    lambda: self.opencode_state().get("state") == "D"
                    and self.check_record().get("result") == "rejected",
                    timeout=30,
                    message="Nach dem verzögerten add_key wurde "
                            "D/rejected nicht erreicht")
                texts = self.key_check_texts(language)
                self.wait_until(
                    lambda: any(
                        texts["rejected_alert"] in alert.lower()
                        for alert in self.visible_alert_texts()),
                    timeout=20,
                    message="Die Ablehnung zeigt keine sichtbare Warnung "
                            "in " + language + ": "
                            + repr(self.visible_alert_texts()))
                self.assert_no_pending_busy_or_loading(
                    "nach der Ablehnung mit verzögertem add_key")
                panel_text = self.panel().inner_text() or ""
                self.assertNotIn(
                    texts["ready"], panel_text,
                    "Abgelehnter Schlüssel gilt als bereit")
                self.assertEqual(
                    0,
                    self.panel().locator(
                        "[data-nv-opencode-setup-badge='connected']").count(),
                    "Abgelehnter Schlüssel trägt die Connected-Badge")
                self.assertEqual(
                    1, len(self.posts_with(posts, "check_key")),
                    "Die abgelehnte Prüfung lief nicht genau einmal: "
                    + repr(posts))
                self.assertEqual(
                    1, len(self.run_log_lines()),
                    "Die Ablehnung rief run nicht genau einmal auf: "
                    + repr(self.run_log_lines()))

                retry = self.panel().locator(
                    "[data-nv-opencode-key-check-retry]")
                self.wait_until(
                    lambda: retry.count() > 0 and retry.first.is_visible(),
                    timeout=15,
                    message="Die Ablehnung bietet keinen Retry-Knopf "
                            "[data-nv-opencode-key-check-retry]")
                self.assertIn(
                    texts["retry"], retry.first.inner_text() or "",
                    "Der Retry-Knopf heißt nicht %r (%s): %r"
                    % (texts["retry"], language,
                       retry.first.inner_text() or ""))

                self.run_rejected_marker.unlink(missing_ok=True)
                retry.first.click()
                self.wait_until(
                    lambda: self.opencode_state().get("state") == "F"
                    and self.check_record().get("result") == "ok",
                    timeout=30,
                    message="Nach dem Retry wurde F/ok nicht erreicht")
                self.wait_until(
                    lambda: all(
                        phrase in (self.panel().inner_text() or "")
                        for phrase in (texts["connected"],
                                       texts["reachable"],
                                       texts["ready"])),
                    timeout=20,
                    message="Verbunden/Erreichbar/Bereit fehlt nach dem "
                            "Retry in " + language)
                self.assert_connected_ready_texts(language)
                self.assert_no_pending_busy_or_loading("nach dem Retry")
                self.assertEqual(
                    1, len(self.posts_with(posts, "add_key")),
                    "add_key lief nicht genau einmal: " + repr(posts))
                self.assertEqual(
                    2, len(self.posts_with(posts, "check_key")),
                    "Ablehnung plus Retry müssen je einen check_key "
                    "senden: " + repr(posts))
                self.assert_check_posted_after_save(posts)
                self.assertEqual(
                    2, len(self.run_log_lines()),
                    "Ablehnung und Retry müssen je einmal run rufen: "
                    + repr(self.run_log_lines()))
                self.assert_secret_nowhere(secret)
                self.assert_no_page_errors()


class ProviderModelCheckUITest(SetupUIBase):
    """Getrennte Zustände: gespeichert, erreichbar, Modell funktioniert.

    Vertrag für die Oberfläche (Selektoren und Texte sind Teil der
    Erwartung):

    * Anbieter-Prüf-Badge ``[data-nv-opencode-provider-check='<id>']``
      mit ``data-result`` ``ok|failed|unchecked`` und Text
      „Erreichbar“/„Reachable“, „Nicht erreichbar“/„Not reachable“ bzw.
      „Nicht geprüft“/„Not checked“. Das bestehende „Verbunden“-Badge
      (Schlüssel gespeichert/Anmeldung) bleibt daneben sichtbar.
    * Zugang-Punkt der Statusleiste (``access``) ist ``warn``, solange
      kein Anbieter als erreichbar geprüft ist, und ``ok`` bei
      Erreichbarkeit.
    * Hinweis ``[data-nv-opencode-provider-unchecked-hint]`` mit dem
      Text aus ``NV_OPENCODE_HINT_MESSAGES.provider_unchecked``, wenn
      die API ``provider_unchecked`` in ``hints`` meldet.
    * Modell-Prüfstatus ``[data-nv-opencode-model-check-status='<id>']``
      mit ``data-result`` und Text „Modell geprüft“/„Model checked“
      (ok), dem Grundtext (failed, z. B. „Mitgliedschaft abgelaufen“)
      oder „Nicht geprüft“/„Not checked“. „Nutzbar“ bleibt die
      Berechtigung und steht weiterhin daneben.
    * Prüf-Knopf je nutzbarer Modellzeile
      ``[data-nv-opencode-model-check='<id>']`` („Modell prüfen“/
      „Check model“); er öffnet die Zustimmungsabfrage der
      Testanfrage, deren Bestätigung ``test_request`` mit
      ``consent: true`` und ``model: <id>`` sendet.

    Die Attrappe liefert ``opencode/free-test`` als Modell des
    Anbieters ``opencode``; Check-Datensätze werden als
    ``provider_check.json``/``model_check.json`` in den Zustandsordner
    geschrieben oder über den ``run``-Marker der Attrappe erzeugt.
    """

    test_00_fresh_install_redirects_to_setup_only_once = None
    test_new_project_enables_the_workpackage_option_on_finish = None
    test_language_switch_changes_visible_texts_and_keeps_progress = None
    test_no_horizontal_page_scroll_at_390px_in_de_and_en = None
    test_opencode_version_is_detected_without_access = None
    test_six_tabs_keyboard_navigation_and_visible_focus = None
    test_skipped_step_is_visible_and_survives_reload = None

    HINT_DE = (
        "Mindestens ein verbundener Anbieter wurde noch nicht geprüft. "
        "Ob ein Modell wirklich antwortet, ist noch nicht sicher."
    )
    HINT_EN = (
        "At least one connected provider has not been checked yet. "
        "Whether a model really responds is not yet certain."
    )
    SUBSCRIPTION_ENDED = "Your OpenCode Go subscription has ended."

    def reset_check_state(self):
        for filename in ("provider_check.json", "model_check.json",
                         "key_check.json", "keys.json", "models-cache.json"):
            (self.state_dir / filename).unlink(missing_ok=True)
        agents_dir = self.root / "home" / ".config" / "opencode" / "agents"
        for name in ("coder.md", "reviewer.md"):
            (agents_dir / name).unlink(missing_ok=True)
        self.run_log.unlink(missing_ok=True)
        self.run_rejected_marker.unlink(missing_ok=True)
        self.run_network_marker.unlink(missing_ok=True)
        self.run_subscription_marker.unlink(missing_ok=True)
        self.auth_marker.unlink(missing_ok=True)
        self.auth_extra_marker.unlink(missing_ok=True)

    def panel(self):
        return self.page.locator("[role='tabpanel'][data-nv-setup-panel]")

    def capture_opencode_posts(self):
        posts = []

        def capture(request):
            if (request.method == "POST"
                    and request.url.endswith("/api/setup/opencode")):
                try:
                    posts.append(json.loads(request.post_data or "{}"))
                except ValueError:
                    pass

        self.page.on("request", capture)
        return posts

    @staticmethod
    def posts_with(posts, action):
        return [post for post in posts if post.get("action") == action]

    def write_provider_check(self, record):
        payload = {"schema": 1, "providers": {"opencode": record}}
        target = self.state_dir / "provider_check.json"
        target.write_text(json.dumps(payload), encoding="utf-8")
        target.chmod(0o600)

    def write_model_checks(self, records):
        payload = {"schema": 1, "models": records}
        target = self.state_dir / "model_check.json"
        target.write_text(json.dumps(payload), encoding="utf-8")
        target.chmod(0o600)

    @staticmethod
    def provider_record(result, reason="", error=""):
        return {
            "schema": 1, "provider": "opencode", "result": result,
            "reason": reason, "error": error, "model": OC_FREE_MODEL,
            "checked_at": "2026-12-18T10:00:00+00:00",
        }

    @staticmethod
    def model_record(result, reason="", error=""):
        return {
            "schema": 1, "model": OC_FREE_MODEL, "result": result,
            "reason": reason, "error": error,
            "checked_at": "2026-12-18T10:00:00+00:00",
        }

    def open_connected(self, language):
        """Verbunden über die Attrappe (OAuth), Zustand F, keine Checks."""
        self.ready_marker.write_text("ready", encoding="utf-8")
        self.auth_marker.write_text("ready", encoding="utf-8")
        self.post_language(language)
        self.open_setup()
        self.select_step("opencode")
        self.wait_until(
            lambda: self.opencode_state().get("state") == "F"
            and OC_FREE_MODEL in [
                row.get("id") for row in self.opencode_state().get("models") or []
            ],
            timeout=25,
            message="Der verbundene Zustand F mit Modellliste erschien nicht")

    def provider_badge(self):
        return self.panel().locator(
            "[data-nv-opencode-provider-check='opencode']")

    def access_status_state(self):
        item = self.panel().locator(
            "[data-nv-opencode-status-item='access']")
        if not item.count():
            return None
        return item.first.get_attribute("data-state")

    def expand_models(self):
        section = self.page.locator("[data-nv-opencode-models-section]")
        if not section.count() or not section.first.is_visible():
            toggle = self.find(
                "[data-nv-opencode-models-toggle]",
                "button:has-text('Modelle')",
                "button:has-text('Models')")
            toggle.click()
        self.find("[data-nv-opencode-model-row='%s']" % OC_FREE_MODEL)

    def model_status(self, model_id):
        return self.panel().locator(
            "[data-nv-opencode-model-check-status='%s']" % model_id)

    def api_model_row(self, model_id):
        rows = {row.get("id"): row
                for row in self.opencode_state().get("models") or []}
        return rows.get(model_id) or {}

    def wait_badge(self, text, result):
        badge = self.provider_badge()
        self.wait_until(
            lambda: badge.count() > 0
            and (badge.first.inner_text() or "").strip() == text
            and badge.first.get_attribute("data-result") == result,
            timeout=20,
            message="Das Anbieter-Prüf-Badge %r (%s) fehlt" % (text, result))

    def write_two_provider_models_cache(self):
        """Modell-Cache: FREE mit bekanntem Preis, FOREIGN mit unbekanntem."""
        def detail(anbieter, preis):
            return {
                "anbieter": anbieter,
                "preis": preis,
                "fakten": {"daten": {"wert": "unbekannt", "quelle": "",
                                     "datum": "", "art": "altbestand"}},
                "id_status": "aktiv",
                "hinweis": "",
            }

        payload = {
            "models": [OC_FREE_MODEL, OC_FOREIGN_MODEL],
            "providers": ["opencode", "openai"],
            "stand": "",
            "info": {
                OC_FREE_MODEL: detail(
                    "opencode", {"status": "kostenlos", "text": "kostenlos"}),
                OC_FOREIGN_MODEL: detail(
                    "openai", {"status": "unbekannt", "text": "unbekannt"}),
            },
            "info_unvollstaendig": [],
        }
        (self.state_dir / "models-cache.json").write_text(
            json.dumps(payload, ensure_ascii=False), encoding="utf-8")

    def select_free_model_via_agents(self):
        """Gewähltes Modell FREE über die globalen Rollen-Agenten setzen."""
        agents = self.root / "home" / ".config" / "opencode" / "agents"
        agents.mkdir(parents=True, exist_ok=True)
        for name, description in (("coder", "Coder"), ("reviewer", "Reviewer")):
            (agents / (name + ".md")).write_text(
                "---\ndescription: %s\nmode: primary\nmodel: %s\n---\nTest-Agent %s.\n"
                % (description, OC_FREE_MODEL, name),
                encoding="utf-8",
            )

    def open_two_providers(self, language, selected):
        """Zwei verbundene Anbieter; FREE bekannter Preis, FOREIGN unbekannt."""
        self.write_two_provider_models_cache()
        if selected:
            self.select_free_model_via_agents()
        self.ready_marker.write_text("ready", encoding="utf-8")
        self.auth_marker.write_text("ready", encoding="utf-8")
        self.auth_extra_marker.write_text("ready", encoding="utf-8")
        self.post_language(language)
        self.open_setup()
        self.select_step("opencode")
        expected_selected = OC_FREE_MODEL if selected else ""

        def ready():
            state = self.opencode_state()
            if state.get("state") != "F":
                return False
            if (state.get("model") or {}).get("selected") != expected_selected:
                return False
            rows = {row.get("id"): row for row in state.get("models") or []}
            free = rows.get(OC_FREE_MODEL) or {}
            foreign = rows.get(OC_FOREIGN_MODEL) or {}
            return (
                free.get("price_unknown") is False
                and foreign.get("price_unknown") is True
                and foreign.get("usable") is True
            )

        self.wait_until(
            ready, timeout=25,
            message="Zwei-Anbieter-Vorbereitung (Auswahl/Preise) nicht erreicht")

    def open_consent_for_foreign_model(self):
        """Prüf-Knopf des Fremdmodells klicken; Dialogtext zurückgeben."""
        self.expand_models()
        button = self.panel().locator(
            "[data-nv-opencode-model-check='%s']" % OC_FOREIGN_MODEL)
        self.wait_until(
            lambda: button.count() > 0 and button.first.is_visible(),
            timeout=20, message="Der Prüf-Knopf des Fremdmodells fehlt")
        button.first.click()
        consent = self.find(
            "[data-nv-opencode-consent='test']",
            "[data-nv-opencode-consent]",
            "[role='tabpanel']:has-text('Zustimmen')",
        )
        self.assertTrue(consent.is_visible())
        return consent.inner_text() or ""

    def test_connected_but_unchecked_shows_not_checked_in_de_and_en(self):
        """Verbunden ohne Check: Badge/Hint/Status sagen „nicht geprüft“.

        Vorbedingung: Anbieter über die Attrappe angemeldet, keine
        Check-Dateien. Erwartung je Sprache: Prüf-Badge „Nicht
        geprüft“/„Not checked“ (``unchecked``), Zugang-Punkt ``warn``,
        Ungeprüft-Hinweis sichtbar, Modellzeile mit „Nutzbar“ plus
        Prüfstatus „Nicht geprüft“ und Prüf-Knopf; die API meldet
        ``reachable: false`` mit Hint ``provider_unchecked``.
        """
        for language, not_checked, usable, hint in (
                ("de", "Nicht geprüft", "Nutzbar", self.HINT_DE),
                ("en", "Not checked", "Usable", self.HINT_EN)):
            with self.subTest(language=language):
                self.reset_check_state()
                self.open_connected(language)

                self.wait_badge(not_checked, "unchecked")
                self.assertEqual("warn", self.access_status_state())
                hint_node = self.panel().locator(
                    "[data-nv-opencode-provider-unchecked-hint]")
                self.wait_until(
                    lambda: hint_node.count() > 0
                    and hint in (hint_node.first.inner_text() or ""),
                    timeout=20,
                    message="Der provider_unchecked-Hinweis fehlt")

                state = self.opencode_state()
                self.assertFalse(state["access"]["reachable"])
                self.assertIn("provider_unchecked", state["hints"])
                self.assertFalse(
                    self.api_model_row(OC_FREE_MODEL).get("verified"))

                self.expand_models()
                row = self.panel().locator(
                    "[data-nv-opencode-model-row='%s']" % OC_FREE_MODEL)
                self.assertIn(usable, row.first.inner_text() or "")
                status = self.model_status(OC_FREE_MODEL)
                self.assertEqual(1, status.count())
                self.assertEqual(
                    not_checked, (status.first.inner_text() or "").strip())
                self.assertEqual(
                    "unchecked", status.first.get_attribute("data-result"))
                button = self.panel().locator(
                    "[data-nv-opencode-model-check='%s']" % OC_FREE_MODEL)
                self.assertEqual(1, button.count())
                self.assertTrue(button.first.is_visible())
                self.assert_no_page_errors()

    def test_reachable_provider_and_verified_model_show_checked_in_de_and_en(self):
        """Anbieter ``ok`` + Modell ``ok``: erreichbar und geprüft.

        Erwartung je Sprache: Prüf-Badge „Erreichbar“/„Reachable``
        (``ok``), Zugang-Punkt ``ok``, kein Ungeprüft-Hinweis, die
        geprüfte Modellzeile zeigt „Nutzbar“ plus „Modell geprüft“/
        „Model checked“, das fremde Modell bleibt „Nicht geprüft“.
        """
        for language, reachable, checked, not_checked, usable in (
                ("de", "Erreichbar", "Modell geprüft", "Nicht geprüft",
                 "Nutzbar"),
                ("en", "Reachable", "Model checked", "Not checked",
                 "Usable")):
            with self.subTest(language=language):
                self.reset_check_state()
                self.write_provider_check(self.provider_record("ok"))
                self.write_model_checks({
                    OC_FREE_MODEL: self.model_record("ok"),
                })
                self.open_connected(language)

                self.wait_badge(reachable, "ok")
                self.assertEqual("ok", self.access_status_state())
                self.assertEqual(
                    0,
                    self.panel().locator(
                        "[data-nv-opencode-provider-unchecked-hint]").count())
                state = self.opencode_state()
                self.assertTrue(state["access"]["reachable"])
                self.assertTrue(
                    self.api_model_row(OC_FREE_MODEL).get("verified"))

                self.expand_models()
                row = self.panel().locator(
                    "[data-nv-opencode-model-row='%s']" % OC_FREE_MODEL)
                self.assertIn(usable, row.first.inner_text() or "")
                status = self.model_status(OC_FREE_MODEL)
                self.assertEqual(
                    checked, (status.first.inner_text() or "").strip())
                self.assertEqual(
                    "ok", status.first.get_attribute("data-result"))
                foreign = self.model_status(OC_FOREIGN_MODEL)
                self.assertEqual(
                    not_checked, (foreign.first.inner_text() or "").strip())
                self.assertEqual(
                    "unchecked", foreign.first.get_attribute("data-result"))
                self.assert_no_page_errors()

    def test_subscription_expired_shows_membership_expired_beside_usable(self):
        """Abgelaufene Mitgliedschaft: „Nutzbar“ ja, Prüfung fehlgeschlagen.

        Vorbedingung: Anbieter- und Modell-Check ``failed`` mit Grund
        ``subscription_expired``. Erwartung je Sprache: Anbieter-Badge
        „Nicht erreichbar“/„Not reachable“ (``failed``), Zugang-Punkt
        ``warn``, Modellzeile weiter mit „Nutzbar“/„Usable“, daneben
        Prüfstatus „Mitgliedschaft abgelaufen“/„Membership expired“;
        die API meldet ``verified: false`` bei ``usable: true``.
        """
        for language, not_reachable, expired, usable in (
                ("de", "Nicht erreichbar", "Mitgliedschaft abgelaufen",
                 "Nutzbar"),
                ("en", "Not reachable", "Membership expired", "Usable")):
            with self.subTest(language=language):
                self.reset_check_state()
                self.write_provider_check(self.provider_record(
                    "failed", reason="subscription_expired",
                    error=self.SUBSCRIPTION_ENDED))
                self.write_model_checks({
                    OC_FREE_MODEL: self.model_record(
                        "failed", reason="subscription_expired",
                        error=self.SUBSCRIPTION_ENDED),
                })
                self.open_connected(language)

                self.wait_badge(not_reachable, "failed")
                self.assertEqual("warn", self.access_status_state())
                row_api = self.api_model_row(OC_FREE_MODEL)
                self.assertTrue(row_api.get("usable"))
                self.assertFalse(row_api.get("verified"))
                self.assertEqual(
                    "subscription_expired",
                    (row_api.get("check") or {}).get("reason"))

                self.expand_models()
                row = self.panel().locator(
                    "[data-nv-opencode-model-row='%s']" % OC_FREE_MODEL)
                self.assertIn(usable, row.first.inner_text() or "")
                status = self.model_status(OC_FREE_MODEL)
                self.assertIn(
                    expired, (status.first.inner_text() or "").strip())
                self.assertEqual(
                    "failed", status.first.get_attribute("data-result"))
                self.assert_no_page_errors()

    def _run_model_check_via_button(self, language="de"):
        """Prüf-Knopf der freien Modellzeile bis zur Zustimmungsbestätigung."""
        posts = self.capture_opencode_posts()
        self.open_connected(language)
        self.expand_models()
        button = self.panel().locator(
            "[data-nv-opencode-model-check='%s']" % OC_FREE_MODEL)
        self.wait_until(
            lambda: button.count() > 0 and button.first.is_visible(),
            timeout=20, message="Der Modell-Prüf-Knopf fehlt in der Zeile")
        button.first.click()
        consent = self.find(
            "[data-nv-opencode-consent='test']",
            "[data-nv-opencode-consent]",
            "[role='tabpanel']:has-text('Zustimmen')",
        )
        self.assertTrue(consent.is_visible())
        self.assertEqual([], self.posts_with(posts, "test_request"))
        self.assertFalse(
            self.run_log.exists(),
            "Die Modellprüfung lief ohne bestätigte Zustimmung")
        self.find(
            "[data-nv-opencode-consent-yes='test']",
            "[data-nv-opencode-consent-yes]",
        ).click()
        self.wait_until(
            lambda: any(
                post.get("consent") is True
                and post.get("model") == OC_FREE_MODEL
                for post in self.posts_with(posts, "test_request")),
            timeout=20,
            message="Kein test_request-POST mit consent und model: "
                    + repr(self.posts_with(posts, "test_request")))
        return posts

    def test_model_check_button_posts_test_request_for_that_model(self):
        """Prüf-Knopf: erst Zustimmung, dann ``test_request`` für dieses Modell.

        Vorbedingung: verbunden ohne Checks, Attrappe antwortet OK.
        Erwartung: Ohne Zustimmung kein POST und kein Lauf; nach der
        Bestätigung ein POST mit ``consent: true`` und
        ``model: opencode/free-test``, die Attrappe läuft mit diesem
        Modell, die API meldet das Modell als verifiziert und die
        Zeile zeigt „Modell geprüft“.
        """
        self.reset_check_state()
        self._run_model_check_via_button("de")

        self.wait_until(
            lambda: self.api_model_row(OC_FREE_MODEL).get("verified") is True,
            timeout=20, message="Das Modell wurde nicht verifiziert")
        log = self.run_log.read_text(encoding="utf-8", errors="replace")
        self.assertIn("--model", log)
        self.assertIn(OC_FREE_MODEL, log)
        self.wait_until(
            lambda: self.model_status(OC_FREE_MODEL).count() > 0
            and "Modell geprüft" in (
                self.model_status(OC_FREE_MODEL).first.text_content() or ""),
            timeout=20, message="Die Zeile zeigt kein „Modell geprüft“")
        self.assert_no_page_errors()

    def test_model_check_button_with_expired_membership_shows_the_reason(self):
        """Prüf-Knopf bei abgelaufener Mitgliedschaft zeigt den Grund.

        Vorbedingung: Die Attrappe meldet „Your OpenCode Go
        subscription has ended.“. Erwartung: Nach der Zustimmung meldet
        die API Modell- und Anbieter-Check als ``failed``/
        ``subscription_expired``; die Modellzeile zeigt
        „Mitgliedschaft abgelaufen“, das Anbieter-Badge
        „Nicht erreichbar“ – und „Nutzbar“ bleibt als Berechtigung
        daneben stehen.
        """
        self.reset_check_state()
        self.run_subscription_marker.write_text(
            "expired", encoding="utf-8")
        self._run_model_check_via_button("de")

        self.wait_until(
            lambda: (self.api_model_row(OC_FREE_MODEL).get("check") or {})
            .get("reason") == "subscription_expired",
            timeout=20,
            message="Der Modell-Check meldet nicht subscription_expired")
        self.wait_until(
            lambda: self.model_status(OC_FREE_MODEL).count() > 0
            and "Mitgliedschaft abgelaufen" in (
                self.model_status(OC_FREE_MODEL).first.text_content() or ""),
            timeout=20,
            message="Die Zeile zeigt kein „Mitgliedschaft abgelaufen“")
        badge = self.provider_badge()
        self.wait_until(
            lambda: badge.count() > 0
            and (badge.first.text_content() or "").strip()
            == "Nicht erreichbar"
            and badge.first.get_attribute("data-result") == "failed",
            timeout=20,
            message="Das Anbieter-Badge zeigt nicht den Fehlschlag")
        row = self.panel().locator(
            "[data-nv-opencode-model-row='%s']" % OC_FREE_MODEL)
        # Die Zeile kann nach dem Nachladen eingeklappt sein; der Text
        # steht unabhängig von der Sichtbarkeit in der Zeile.
        self.assertIn("Nutzbar", row.first.text_content() or "")
        self.assert_no_page_errors()


    def test_consent_dialog_names_checked_provider_and_price_warning(self):
        """J01: Dialog nennt Provider und Preis des ZU PRÜFENDEN Modells.

        Vorbedingung: opencode und openai verbunden, FREE (bekannter
        Preis) gewählt, das openai-Modell (unbekannter Preis) wird über
        seinen Zeilen-Knopf geprüft. Erwartung je Sprache: Der Dialog
        nennt OpenAI (nicht das gewählte OpenCode) und zeigt die
        Price-Unknown-Warnung. Ob der Dialog zusätzlich das Modell
        selbst nennt, wird bewusst nicht geprüft – nur Provider und
        Preiswarnung sind der J01-Vertrag.
        """
        for language, price_warning, wrong_provider in (
                ("de", "Der Preis ist unbekannt. Die Anfrage kann "
                       "kostenpflichtig sein.", "geht an OpenCode"),
                ("en", "The price is unknown. The request may be billable.",
                 "goes to OpenCode")):
            with self.subTest(language=language):
                self.reset_check_state()
                self.open_two_providers(language, selected=True)

                dialog = self.open_consent_for_foreign_model()

                self.assertIn("OpenAI", dialog, repr(dialog))
                self.assertIn(price_warning, dialog, repr(dialog))
                self.assertNotIn(wrong_provider, dialog, repr(dialog))
                self.assert_no_page_errors()

    def test_consent_dialog_without_selected_model_names_row_provider(self):
        """J01: Ohne gewähltes Modell nennt der Dialog den Zeilen-Provider.

        Vorbedingung wie oben, aber kein Modell gewählt. Erwartung je
        Sprache: Der Dialog nennt OpenAI statt „unbekannt“/„unknown“
        und zeigt die Price-Unknown-Warnung des Fremdmodells.
        """
        for language, price_warning, unknown_provider in (
                ("de", "Der Preis ist unbekannt. Die Anfrage kann "
                       "kostenpflichtig sein.", "geht an unbekannt"),
                ("en", "The price is unknown. The request may be billable.",
                 "goes to unknown")):
            with self.subTest(language=language):
                self.reset_check_state()
                self.open_two_providers(language, selected=False)

                dialog = self.open_consent_for_foreign_model()

                self.assertIn("OpenAI", dialog, repr(dialog))
                self.assertIn(price_warning, dialog, repr(dialog))
                self.assertNotIn(unknown_provider, dialog, repr(dialog))
                self.assert_no_page_errors()


    def token_color(self, varname):
        """Berechnete Farbe eines CSS-Tokens über ein Probe-Element."""
        return self.page.evaluate(
            "() => { const probe = document.createElement('span');"
            " probe.style.color = 'var(%s)';"
            " document.body.appendChild(probe);"
            " const color = getComputedStyle(probe).color;"
            " probe.remove(); return color; }" % varname)

    def computed_color(self, locator):
        return locator.first.evaluate(
            "node => getComputedStyle(node).color")

    def test_check_badges_are_not_rendered_in_ok_green(self):
        """Review-Blocker: Negative Prüfzustände dürfen nicht grün sein.

        Vertrag (Farben analog zu den Key-Check-Regeln in ``nova.css``):
        Anbieter-Prüf-Badge und Modell-Prüfstatus verwenden je nach
        ``data-result`` dieselbe Token-Farbe – ``ok`` in
        ``--nv-ok-text`` (grün), ``failed`` in ``--nv-error-text`` (rot),
        ``unchecked`` in ``--nv-muted`` (gedämpft). Geprüft wird die
        berechnete ``color`` der gerenderten Elemente gegen Probe-Werte
        derselben Tokens in derselben Seite; fehlende Styling-Regeln
        (Badge erbt das grüne Basis-Badge, Modellstatus gar kein
        Styling) machen den Fall rot. Texte und ``data-result`` bleiben
        die bestehenden Verträge aus den übrigen GH-420-Fällen.
        """
        scenarios = (
            ("unchecked", "Nicht geprüft", "--nv-muted", "--nv-muted"),
            ("failed", "Nicht erreichbar", "--nv-error-text",
             "--nv-error-text"),
            ("ok", "Erreichbar", "--nv-ok-text", "--nv-ok-text"),
        )
        for result, badge_text, badge_token, model_token in scenarios:
            with self.subTest(result=result):
                self.reset_check_state()
                if result == "failed":
                    self.write_provider_check(self.provider_record(
                        "failed", reason="subscription_expired",
                        error=self.SUBSCRIPTION_ENDED))
                    self.write_model_checks({
                        OC_FREE_MODEL: self.model_record(
                            "failed", reason="subscription_expired",
                            error=self.SUBSCRIPTION_ENDED),
                    })
                elif result == "ok":
                    self.write_provider_check(self.provider_record("ok"))
                    self.write_model_checks({
                        OC_FREE_MODEL: self.model_record("ok"),
                    })
                self.open_connected("de")

                self.wait_badge(badge_text, result)
                badge_color = self.computed_color(self.provider_badge())
                self.assertEqual(
                    self.token_color(badge_token), badge_color,
                    "Anbieter-Badge (%s) hat nicht die Farbe von %s"
                    % (result, badge_token))
                self.assertNotEqual(
                    self.token_color("--nv-ok-text"), badge_color
                    if result != "ok" else None,
                    "Anbieter-Badge (%s) wird in Ok-Grün gerendert" % result)

                self.expand_models()
                status = self.model_status(OC_FREE_MODEL)
                self.wait_until(
                    lambda: status.count() > 0
                    and status.first.get_attribute("data-result") == result,
                    timeout=20,
                    message="Der Modell-Prüfstatus (%s) fehlt" % result)
                model_color = self.computed_color(status)
                self.assertEqual(
                    self.token_color(model_token), model_color,
                    "Modell-Prüfstatus (%s) hat nicht die Farbe von %s"
                    % (result, model_token))
                if result == "failed":
                    self.assertNotEqual(
                        self.token_color("--nv-ok-text"), model_color,
                        "Modell-Prüfstatus (failed) wird nicht als Fehler "
                        "unterscheidbar gerendert")
                self.assert_no_page_errors()


class FailedInstallUITest(SetupUIBase):
    """Gescheiterte globale Installation und nutzerlokale Variante.

    Diese Klasse fährt einen eigenen Server mit auf die Attrappe und
    ``/usr/bin:/bin`` beschränktem PATH. Nur so ist „opencode fehlt“
    ehrlich: ein echtes opencode aus ``~/.local/bin`` darf weder die
    Probe noch den Installationspfad ersetzen. Die geerbten Fälle der
    Basis werden wie bei ``ProviderCatalogUITest`` abgeschaltet.
    """

    test_00_fresh_install_redirects_to_setup_only_once = None
    test_six_tabs_keyboard_navigation_and_visible_focus = None
    test_no_horizontal_page_scroll_at_390px_in_de_and_en = None
    test_skipped_step_is_visible_and_survives_reload = None
    test_new_project_enables_the_workpackage_option_on_finish = None
    test_opencode_version_is_detected_without_access = None
    test_language_switch_changes_visible_texts_and_keeps_progress = None

    @classmethod
    def adjust_env(cls, env):
        env["PATH"] = str(cls.bin_dir) + os.pathsep + "/usr/bin:/bin"

    def test_failed_global_install_shows_cause_and_original_then_local_install_turns_installed_green(self):
        """Vorbedingung: globale Installation scheitert mit EACCES, DE.

        Aktion: „Jetzt installieren“ bestätigen (npm-Attrappe: Exit 13,
        EACCES auf /usr/local), dann die nutzerlokale Variante
        (``--prefix ~/.local``) wählen und eine etwaige Zustimmung
        bestätigen. Erwartung: nach dem Fehlschlag steht weder
        „Installation abgeschlossen.“ im Panel noch ist der
        Installiert-Punkt grün (``data-state="ok"``); die verständliche
        Ursache (Schreibrechte auf /usr/local) ist sichtbar und die
        „Originalmeldung“ ist gefüllt (EACCES, /usr/local). Nach der
        lokalen Variante ist der Installiert-Punkt grün, die API meldet
        Zustand D und die npm-Attrappe wurde mit ``--prefix`` auf ein
        ``.local``-Verzeichnis aufgerufen. Fehlerfall: Erfolgstext trotz
        Exit != 0, leere Originalmeldung oder keine lokale Variante.
        """
        # Anders als in der Basis darf hier kein opencode im PATH stehen,
        # sonst meldet die Installationsschicht „already“ und führt npm
        # nie aus. Die npm-Attrappe stellt das Programm bei der lokalen
        # Variante aus dieser Vorlage wieder her.
        template = self.root / "opencode.template"
        template.write_text(FAKE_OPENCODE, encoding="utf-8")
        self.fake_binary.unlink(missing_ok=True)

        def restore_fake_binary():
            self.fake_binary.write_text(FAKE_OPENCODE, encoding="utf-8")
            self.fake_binary.chmod(0o755)

        self.addCleanup(restore_fake_binary)
        self.npm_fail_marker.write_text("fail\n", encoding="utf-8")
        self.post_language("de")
        self.open_setup()
        self.select_step("opencode")
        self.assertEqual("A", self.opencode_state()["state"])

        self.find(*self.INSTALL).click()
        self.find(*self.CONSENT_YES).click()
        self.wait_until(
            lambda: self.page.locator(
                "[data-nv-opencode-original]").count() > 0,
            timeout=15,
            message="Nach der gescheiterten Installation fehlt die Originalmeldung")

        text = self.panel_text()
        self.assertNotIn("Installation abgeschlossen.", text)
        self.assertNotIn("Installation completed.", text)
        self.assertEqual("bad", self.installed_status_state(),
                         "Der Installiert-Punkt ist nach dem Fehlschlag grün")
        self.assertRegex(
            text, r"(?i)schreibrecht|schreibzugriff|write permission|cannot write")
        self.assertIn("/usr/local", text)

        original = self.page.locator("[data-nv-opencode-original]").first
        original_text = original.evaluate("node => node.textContent || ''")
        self.assertIn("Originalmeldung", original_text)
        self.assertIn("EACCES", original_text)
        self.assertIn("/usr/local", original_text)
        self.assertGreater(
            len(original_text.replace("Originalmeldung", "").strip()), 10,
            "Die Originalmeldung ist leer: " + repr(original_text))

        self.find(*self.LOCAL_INSTALL).click()
        self.click_consent_if_shown()
        self.wait_until(
            lambda: self.installed_status_state() == "ok",
            timeout=20,
            message="Der Installiert-Punkt wurde nach der lokalen Installation "
                    "nicht grün (data-state='ok')")
        after = self.opencode_state()
        self.assertEqual("D", after["state"],
                         json.dumps(after, ensure_ascii=False))
        self.assertTrue(after["opencode"]["installed"])

        def prefix_was_used():
            if not self.npm_log.exists():
                return False
            logged = self.npm_log.read_text(encoding="utf-8", errors="replace")
            return "--prefix" in logged and ".local" in logged

        self.wait_until(
            prefix_was_used, timeout=10,
            message="Die lokale Variante rief npm nicht mit --prefix auf ein "
                    ".local-Verzeichnis auf")
        self.assert_no_page_errors()


class InstallDurationHintUITest(SetupUIBase):
    """Dauerhinweis während der npm-Installation (PATH hermetisch).

    Eigene Serverklasse wie ``FailedInstallUITest``: Der PATH enthält nur die Attrappen und
    ``/usr/bin:/bin``, damit ein echtes opencode aus dem Host-PATH
    (z. B. ``~/.local/bin``) weder die Probe noch die
    Already-Prüfung der Installation ersetzt, wenn die Attrappen-
    Binary für den verzögerten npm-Lauf entfernt wird. Die geerbten
    Fälle der Basis werden wie bei ``FailedInstallUITest``
    abgeschaltet.
    """

    test_00_fresh_install_redirects_to_setup_only_once = None
    test_six_tabs_keyboard_navigation_and_visible_focus = None
    test_no_horizontal_page_scroll_at_390px_in_de_and_en = None
    test_skipped_step_is_visible_and_survives_reload = None
    test_new_project_enables_the_workpackage_option_on_finish = None
    test_opencode_version_is_detected_without_access = None
    test_language_switch_changes_visible_texts_and_keeps_progress = None

    @classmethod
    def adjust_env(cls, env):
        env["PATH"] = str(cls.bin_dir) + os.pathsep + "/usr/bin:/bin"

    def test_installation_shows_npm_duration_hint_while_npm_runs(self):
        """Vorbedingung: OpenCode fehlt (Zustand A), npm-Attrappe wartet 3 s.

        Aktion: je Sprache (DE/EN) und je Weg (global „Jetzt installieren“
        und nutzerlokal „Agree and install locally“) installieren und
        bestätigen. Erwartung: vor der Installation steht kein
        Dauerhinweis im Panel; während der POST läuft (Busy-Zeile
        sichtbar) sagt eine Statusmeldung, dass npm läuft und die
        Installation 1–3 Minuten dauern kann (DE/EN); danach ist die
        Busy-Zeile weg und der Zustand ist D. Fehlerfall: nur „Wird
        ausgeführt …“ ohne npm-/Dauerhinweis, sodass die Wartezeit wie
        ein Hänger wirkt, oder der Hinweis steht dauerhaft im Panel.
        """
        # Anders als in der Basis darf hier kein opencode im PATH stehen,
        # sonst meldet die Installationsschicht „already“ und führt npm
        # nie aus — die Verzögerung der Attrappe würde nie greifen und
        # der Bereitschaftsmarker nie entstehen (vgl. FailedInstallUITest).
        # Die npm-Attrappe stellt das Programm aus dieser Vorlage bei
        # jedem Lauf wieder her; das Cleanup stellt sie für die
        # nachfolgenden Fälle der Klasse wieder bereit.
        template = self.root / "opencode.template"
        template_existed = template.exists()
        if not template_existed:
            template.write_text(FAKE_OPENCODE, encoding="utf-8")

        def restore_fake_binary():
            self.fake_binary.write_text(FAKE_OPENCODE, encoding="utf-8")
            self.fake_binary.chmod(0o755)
            if not template_existed:
                template.unlink(missing_ok=True)

        self.addCleanup(restore_fake_binary)
        durations = {"de": INSTALL_DURATION_DE_RE, "en": INSTALL_DURATION_EN_RE}
        install_buttons = {"global": self.INSTALL, "local": self.LOCAL_INSTALL}
        cases = tuple(
            (language, scope, durations[language])
            for language in ("de", "en")
            for scope in ("global", "local")
        )
        for language, scope, pattern in cases:
            with self.subTest(language=language, scope=scope):
                self.ready_marker.unlink(missing_ok=True)
                self.version_file.unlink(missing_ok=True)
                self.npm_log.unlink(missing_ok=True)
                self.fake_binary.unlink(missing_ok=True)
                self.npm_delay_marker.write_text("3\n", encoding="utf-8")
                self.post_language(language)
                self.open_setup()
                self.select_step("opencode")
                self.wait_until(
                    lambda: self.opencode_state().get("state") == "A",
                    timeout=25, message="Der leere OpenCode-Schritt (A) "
                                        "erschien nicht")
                self.assertNotRegex(
                    self.panel_text(), pattern,
                    "Der Dauerhinweis steht vor der Installation im Panel")

                self.find(*install_buttons[scope]).click()
                self.find(*self.CONSENT_YES).click()

                def hint_while_busy():
                    panel = self.page.locator(
                        "[role='tabpanel'][data-nv-setup-panel]")
                    if panel.count() == 0 or not panel.first.is_visible():
                        return False
                    if self.page.locator(
                            "[data-nv-opencode-busy]").count() == 0:
                        return False
                    return re.search(
                        pattern, panel.first.inner_text() or "") is not None

                self.wait_until(
                    hint_while_busy, timeout=20,
                    message="Während npm läuft fehlt der Hinweis auf die "
                            "Dauer von 1–3 Minuten (%s, %s)"
                            % (language, scope))
                self.npm_delay_marker.unlink(missing_ok=True)
                self.wait_until(
                    lambda: self.opencode_state().get("state") == "D",
                    timeout=30,
                    message="Nach der Installation wurde Zustand D nicht "
                            "erreicht (%s, %s)" % (language, scope))
                self.wait_until(
                    lambda: self.page.locator(
                        "[data-nv-opencode-busy]").count() == 0,
                    timeout=20,
                    message="Die Busy-Zeile blieb nach der Installation "
                            "stehen (%s, %s)" % (language, scope))
                self.assert_no_page_errors()


class FinishMissingListUITest(SetupUIBase):
    """Abschlussschritt: offene Pflichtschritte mit direktem Weg dorthin."""

    test_00_fresh_install_redirects_to_setup_only_once = None
    test_new_project_enables_the_workpackage_option_on_finish = None
    test_language_switch_changes_visible_texts_and_keeps_progress = None
    test_no_horizontal_page_scroll_at_390px_in_de_and_en = None
    test_opencode_version_is_detected_without_access = None
    test_six_tabs_keyboard_navigation_and_visible_focus = None
    test_skipped_step_is_visible_and_survives_reload = None

    STEP_NAMES = {
        "de": {
            "systemcheck": "Systemcheck",
            "opencode": "OpenCode",
            "vibe_agent": "Vibe-Agent",
            "security": "Sicherheit",
            "workspace": "Entwicklungsordner",
        },
        "en": {
            "systemcheck": "System check",
            "opencode": "OpenCode",
            "vibe_agent": "Vibe agent",
            "security": "Security",
            "workspace": "Development folder",
        },
    }
    HEADINGS = {
        "de": ["Was noch fehlt"],
        "en": ["What is still missing", "What's missing", "Still missing",
               "What is missing"],
    }

    def setUp(self):
        super().setUp()
        # Explizite Vorbedingung: OpenCode ist installiert und ein Anbieter
        # ist verbunden, sodass der Schritt ("done") nicht in die
        # Fehlstellenliste gehört (GH-492). Lesende Fake-npm-Aufrufe
        # erzeugen die Marker nicht mehr (nur "install"), daher hier
        # selbst anlegen statt sie implizit entstehen zu lassen. Der Fall
        # ohne verbundenen Zugang entfernt den Auth-Marker wieder.
        self.ready_marker.write_text("ready", encoding="utf-8")
        self.auth_marker.write_text("ready", encoding="utf-8")

    def finish_panel(self):
        return self.page.locator("[role='tabpanel'][data-nv-setup-panel]")

    def incomplete_required_steps(self, payload):
        return [
            step for step in (payload.get("steps") or [])
            if step.get("id") != "finish"
            and step.get("state") not in ("done", "skipped")
        ]

    def open_finish(self, language):
        self.post_language(language)
        self.open_setup()
        self.select_step("finish")
        self.page.locator("[data-nv-finish]").wait_for(
            state="visible", timeout=20000)

    def test_finish_lists_open_required_steps_with_jump_controls(self):
        """Vorbedingung: frische Einrichtung, mehrere Pflichtschritte offen.

        Aktion: Abschlussschritt öffnen, jede fehlende Zeile lesen und ihr
        Bedienelement auslösen. Erwartung: eine Liste „Was noch fehlt“ mit
        je offener Zeile (Schrittname, aktuelle Servermeldung aus
        ``GET /api/setup`` und ein Element im Panel, das genau diesen Tab
        auswählt); danach über die API alle Pflichtschritte überspringen –
        der fertige Zustand zeigt dann keine Fehlstellen mehr und bleibt
        „erledigt“. Fehlerfall: die Liste fehlt, Zeilen mischen
        Schrittname/Meldung oder der Sprung öffnet einen anderen Schritt.
        """
        self.open_finish("de")
        payload = self.get_setup()
        missing = self.incomplete_required_steps(payload)
        self.assertGreaterEqual(
            len(missing), 2,
            "Die frische Einrichtung muss offene Pflichtschritte haben: "
            + repr(payload.get("steps")))
        self.assertNotIn("finish", [step["id"] for step in missing])

        panel_text = self.finish_panel().inner_text() or ""
        self.wait_until(
            lambda: any(heading in (self.finish_panel().inner_text() or "")
                        for heading in self.HEADINGS["de"]),
            timeout=15,
            message="Der Abschlussschritt zeigt keine Liste „Was noch fehlt“: "
                    + repr(panel_text[:600]))

        def row_message(step):
            # Die Oberfläche übersetzt Schrittmeldungen über ihre Codes.
            # Für den Systemcheck ist die übersetzte Fassung („Fehlende
            # Prüfungen: …“) kürzer als die Servermeldung; beide sind die
            # aktuelle Meldung des Schritts, also genügt hier der Kern.
            if str(step.get("code") or "").startswith("systemcheck"):
                return "Fehlende Prüfungen"
            return str(step.get("message") or "")

        def row_control(step, click=False):
            """Element im Finish-Panel, dessen Zeile Name und Meldung trägt."""
            return self.page.evaluate("""(args) => {
              const panel = document.querySelector(
                "[role='tabpanel'][data-nv-setup-panel]");
              if (!panel) return null;
              const rows = Array.from(panel.querySelectorAll('li,tr'));
              let scope = rows.find((row) =>
                (row.innerText || '').includes(args.name)
                && (!args.message || (row.innerText || '').includes(args.message)));
              if (!scope) {
                const clickables = Array.from(panel.querySelectorAll(
                  'button,a,[role="button"]'));
                const hit = clickables.find((node) => {
                  let current = node;
                  for (let depth = 0; current && depth < 6; depth += 1) {
                    const text = current.innerText || '';
                    if (text.includes(args.name)
                        && (!args.message || text.includes(args.message))) {
                      return true;
                    }
                    current = current.parentElement;
                  }
                  return false;
                });
                if (!hit) return null;
                scope = hit;
              }
              const control = scope.matches('button,a,[role="button"]')
                ? scope
                : scope.querySelector('button,a,[role="button"]');
              if (!control) return null;
              const info = {
                text: (control.innerText || control.textContent || '').trim(),
                tag: (control.tagName || '').toLowerCase(),
                href: control.getAttribute('href') || '',
                step: control.getAttribute('data-nv-step') || '',
              };
              if (args.click) control.click();
              return info;
            }""", {
                "name": self.STEP_NAMES["de"][step["id"]],
                "message": row_message(step),
                "click": bool(click),
            })

        # Jede offene Zeile trägt Schrittname und die aktuelle Meldung.
        panel_text = self.finish_panel().inner_text() or ""
        for step in missing:
            name = self.STEP_NAMES["de"][step["id"]]
            self.assertIn(name, panel_text,
                          "Die Fehlstellenliste nennt den Schritt " + name
                          + " nicht")
            message = str(step.get("message") or "")
            if message:
                self.assertTrue(
                    message in panel_text
                    or row_message(step) in panel_text,
                    "Die Fehlstellenliste zeigt die aktuelle Meldung des "
                    "Schritts " + name + " nicht: " + repr(message))
            self.assertIsNotNone(
                row_control(step),
                "Die Zeile zu " + name + " hat kein Bedienelement, das "
                "diesen Schritt öffnet")

        # Das Bedienelement jeder Zeile öffnet genau diesen Tab. Es wird
        # über seine Zeile gefunden und dort angeklickt (auch wenn alle
        # Zeilen denselben Knopftext tragen).
        for step in missing:
            step_id = step["id"]
            info = row_control(step, click=True)
            self.assertIsNotNone(info, "Kein Sprung-Element für " + step_id)
            self.wait_until(
                lambda sid=step_id: self.page.locator(
                    "[role='tab'][data-nv-step='%s'][aria-selected='true']"
                    % sid).count() > 0,
                timeout=15,
                message="Das Element zum Schritt " + step_id
                        + " öffnete nicht genau diesen Tab")
            # Zurück zum Abschluss und nächsten offenen Schritt prüfen.
            self.select_step("finish")
            self.page.locator("[data-nv-finish]").wait_for(
                state="visible", timeout=20000)

        # Fertiger Zustand unverändert: keine Fehlstellenliste mehr, der
        # Abschluss meldet sich als erledigt.
        for step in payload.get("steps") or []:
            if step.get("id") == "finish":
                continue
            status, body = self.post_setup("skip", step["id"])
            self.assertEqual(200, status, body)
        self.wait_server(
            lambda current: step_state(current, "finish") == "done",
            timeout=25, message="Der Abschluss wurde nicht erledigt")
        self.open_finish("de")
        finished_text = self.finish_panel().inner_text() or ""
        self.assertNotIn("Was noch fehlt", finished_text,
                         "Die Fehlstellenliste bleibt im fertigen Zustand")
        self.assertIn("erledigt", finished_text.lower(),
                      "Der fertige Abschluss meldet sich nicht erledigt: "
                      + repr(finished_text[:400]))
        self.assert_no_page_errors()

    def test_finish_missing_separates_step_label_and_message_in_de_and_en(self):
        """Vorbedingung: frische Einrichtung, Vibe-Agent offen.

        Aktion: Abschlussschritt in Deutsch und Englisch öffnen und die
        sichtbare Zeile des Vibe-Agent-Schritts lesen.

        Erwartung: Schrittname und Beschreibung sind mit einem sichtbaren
        Trennzeichen (Doppelpunkt und Leerzeichen) getrennt, also
        ``Vibe-Agent: Noch kein Vibe-Agent eingerichtet.`` bzw.
        ``Vibe agent: No vibe agent is set up yet.``. Die frühere
        Verkettung ohne Trennzeichen (``Vibe-AgentNoch ...`` /
        ``Vibe agentNo ...``) darf nicht vorkommen.
        """
        cases = (
            ("de", "Vibe-Agent", "Noch kein Vibe-Agent eingerichtet."),
            ("en", "Vibe agent", "No vibe agent is set up yet."),
        )
        for language, label, message in cases:
            with self.subTest(language=language):
                self.post_language(language)
                if self.page.url != "about:blank":
                    self.page.reload()
                self.open_setup()
                self.select_step("finish")
                row = self.page.locator(
                    "[data-nv-finish-missing-step='vibe_agent']")
                row.wait_for(state="visible", timeout=20000)
                self.wait_until(
                    lambda: message in (row.inner_text() or ""),
                    timeout=15,
                    message="Die Fehlstellenzeile zeigt die Meldung in "
                    + language + " nicht: " + repr(row.inner_text() or ""))
                text = row.inner_text() or ""
                self.assertIn(
                    label + ": " + message, text,
                    "Schrittname und Beschreibung sind in " + language
                    + " nicht mit Doppelpunkt und Leerzeichen getrennt: "
                    + repr(text))
                self.assertNotIn(
                    label + message, text,
                    "Schrittname und Beschreibung sind in " + language
                    + " ohne Trennzeichen verkettet: " + repr(text))
                self.assert_no_page_errors()

    def test_finish_lists_opencode_without_access_until_provider_connected(self):
        """GH-492: Installiert, aber kein Zugang verbunden.

        Vorbedingung: OpenCode-Attrappe bereit, kein Auth-Marker (Zustand D),
        kein Vibe-Agent angelegt.
        Aktion: Abschlussschritt in DE und EN öffnen; danach den Auth-Marker
        setzen (verbundener Anbieter) und erneut öffnen.
        Erwartung: Solange kein Zugang verbunden ist, steht ``opencode``
        offen mit Code ``opencode_access_missing``; die Fehlstellenliste
        ``[data-nv-finish-missing]`` nennt sowohl ``opencode`` mit der
        Meldung zum fehlenden Provider-Zugang (DE wie EN sichtbar) als auch
        ``vibe_agent``. Navigation und Fortschrittszähler zählen OpenCode
        nicht als erledigt. Mit verbundenem Anbieter ist der Schritt
        ``done`` und fehlt nicht mehr in der Liste, der Vibe-Agent bleibt
        darin. Fehlerfall: OpenCode grün/erledigt ohne Zugang (der Befund)
        oder die Zeile wird nur in einer Sprache gezeigt.
        """
        self.auth_marker.unlink(missing_ok=True)
        self.store_file.unlink(missing_ok=True)

        def opencode_step(payload):
            for step in payload.get("steps") or []:
                if step.get("id") == "opencode":
                    return step
            return {}

        cases = (
            ("de", "Noch kein Vibe-Agent eingerichtet.",
             r"(?i)anbieter|zugang|provider",
             r"(?i)nicht verbunden|kein[^.]*?(verbunden|anbieter|zugang|provider)"
             r"|noch nicht|fehlt|nicht eingerichtet"),
            ("en", "No vibe agent is set up yet.",
             r"(?i)provider|access",
             r"(?i)not connected|no [^.]*connected|missing|not yet"
             r"|no (provider|access)"),
        )
        for language, vibe_message, provider_re, missing_re in cases:
            with self.subTest(language=language):
                self.open_finish(language)
                self.wait_server(
                    lambda data: opencode_step(data).get("state") == "open"
                    and opencode_step(data).get("code")
                    == "opencode_access_missing"
                    and step_state(data, "vibe_agent") == "open"
                    and step_state(data, "finish") == "open",
                    timeout=20,
                    message="OpenCode steht ohne Zugang nicht offen "
                            "mit opencode_access_missing")
                payload = self.get_setup()
                self.assertEqual(
                    FAKE_VERSION, payload.get("opencode_version"), payload)

                missing_list = self.page.locator("[data-nv-finish-missing]")
                missing_list.wait_for(state="visible", timeout=20000)
                row = self.page.locator(
                    "[data-nv-finish-missing-step='opencode']")
                row.wait_for(state="visible", timeout=20000)
                self.wait_until(
                    lambda: bool(re.search(
                        provider_re, row.inner_text() or "")),
                    timeout=15,
                    message="Die OpenCode-Zeile nennt in " + language
                            + " keinen Provider/Zugang: "
                            + repr(row.inner_text() or ""))
                row_text = row.inner_text() or ""
                label = self.STEP_NAMES[language]["opencode"]
                self.assertIn(
                    label + ": ", row_text,
                    "Die OpenCode-Zeile ist in " + language
                    + " nicht mit Doppelpunkt getrennt: " + repr(row_text))
                self.assertRegex(
                    row_text, missing_re,
                    "Die OpenCode-Zeile nennt in " + language
                    + " keinen fehlenden Zugang: " + repr(row_text))

                vibe_row = self.page.locator(
                    "[data-nv-finish-missing-step='vibe_agent']")
                vibe_row.wait_for(state="visible", timeout=20000)
                vibe_text = vibe_row.inner_text() or ""
                self.assertIn(
                    self.STEP_NAMES[language]["vibe_agent"] + ": "
                    + vibe_message,
                    vibe_text,
                    "Die Vibe-Agent-Zeile fehlt oder ist falsch: "
                    + repr(vibe_text))

                tab = self.page.locator(
                    "[role='tab'][data-nv-step='opencode']")
                self.assertEqual(
                    "open", tab.get_attribute("data-state"),
                    "Die Navigation zeigt OpenCode ohne Zugang als erledigt")
                done_count = payload.get("done")
                progress = self.page.locator("[data-nv-setup-progress]")
                # Ziel-Anzeige des Zählers: „n von 6" bzw. „n of 6" –
                # beide Zahlen müssen unmittelbar beieinander stehen.
                self.wait_until(
                    lambda: re.search(
                        r"\b%s\b (?:von|of) 6\b" % re.escape(
                            str(done_count)),
                        progress.inner_text() or "") is not None,
                    timeout=15,
                    message="Der Fortschrittszähler zeigt nicht den "
                            "Serverstand (%r): %r"
                            % (done_count, progress.inner_text() or ""))
                self.assert_no_page_errors()

        # Verbundener Anbieter: OpenCode wird erledigt und verlässt die
        # Fehlstellenliste; der Vibe-Agent bleibt als fehlend stehen.
        self.auth_marker.write_text("ready", encoding="utf-8")
        self.wait_server(
            lambda data: step_state(data, "opencode") == "done"
            and opencode_step(data).get("code") == "opencode_ready",
            timeout=20,
            message="OpenCode wurde mit verbundenem Anbieter nicht "
                    "als erledigt erkannt")
        self.open_finish("en")
        opencode_row = self.page.locator(
            "[data-nv-finish-missing-step='opencode']")
        self.wait_until(
            lambda: opencode_row.count() == 0
            or not opencode_row.first.is_visible(),
            timeout=15,
            message="OpenCode bleibt mit verbundenem Anbieter in der "
                    "Fehlstellenliste")
        vibe_row = self.page.locator(
            "[data-nv-finish-missing-step='vibe_agent']")
        vibe_row.wait_for(state="visible", timeout=20000)
        tab = self.page.locator("[role='tab'][data-nv-step='opencode']")
        self.assertEqual(
            "done", tab.get_attribute("data-state"),
            "Die Navigation zeigt OpenCode mit Zugang nicht als erledigt")
        self.assert_no_page_errors()


class SetupProgressUITest(SetupUIBase):
    """Fortschrittszeile vor dem ersten State und während eines Syncs.

    Die Antworten auf ``POST /api/setup`` (``action: "sync"``) werden
    über ``page.route`` um wenige Sekunden verzögert; ein Sampler im
    Browser hält die Fortschrittszeile alle 20 ms fest, damit auch kurze
    Zwischenzustände (Ladezustand, „0 von 6“, Aktualisierungshinweis)
    nach dem Abschluss geprüft werden können.
    """

    test_00_fresh_install_redirects_to_setup_only_once = None
    test_new_project_enables_the_workpackage_option_on_finish = None
    test_language_switch_changes_visible_texts_and_keeps_progress = None
    test_no_horizontal_page_scroll_at_390px_in_de_and_en = None
    test_opencode_version_is_detected_without_access = None
    test_six_tabs_keyboard_navigation_and_visible_focus = None
    test_skipped_step_is_visible_and_survives_reload = None

    @staticmethod
    def _sync_payload(done):
        steps = []
        for index, step_id in enumerate(STEP_IDS):
            finished = index < done
            steps.append({
                "id": step_id,
                "state": "done" if finished else "open",
                "code": "synthetic_%s" % step_id if finished else "",
                "params": {}, "message": "", "hint": "", "updated": None,
            })
        return {"ok": True, "done": done, "total": len(STEP_IDS),
                "steps": steps}

    def _install_delayed_sync(self, payloads, delay=3.5):
        """Verzögert jeden ``sync``-POST; liefert der Reihe nach ``payloads``."""
        calls = []

        def handler(route, request):
            url = (request.url or "").split("?", 1)[0]
            if (request.method == "POST" and url.endswith("/api/setup")):
                try:
                    body = json.loads(request.post_data or "{}")
                except ValueError:
                    body = {}
                calls.append(body)
                if body.get("action") == "sync":
                    sync_index = len(
                        [call for call in calls
                         if call.get("action") == "sync"]) - 1
                    payload = payloads[min(sync_index, len(payloads) - 1)]
                    time.sleep(delay)
                    route.fulfill(
                        status=200, content_type="application/json",
                        body=json.dumps(payload, ensure_ascii=False))
                    return
            route.continue_()

        self.page.route("**/api/setup*", handler)
        return calls

    def _install_progress_sampler(self, extra_js=""):
        self.page.add_init_script("""(() => {
          window.__nvProgressSamples = [];
          const start = performance.now();
          const vis = n => !!n && n.getClientRects().length > 0;
          window.__nvProgressTimer = setInterval(() => {
            const p = document.querySelector('[data-nv-setup-progress]');
            const u = document.querySelector('[data-nv-setup-updating]');
            const tab = document.querySelector(
              "[role='tab'][data-nv-step='opencode']");
            window.__nvProgressSamples.push({
              t: Math.round(performance.now() - start),
              progress: p ? (p.innerText || p.textContent || '') : null,
              updatingVisible: vis(u),
              updatingText: u ? (u.innerText || u.textContent || '') : null,
              opencodeTabState: tab ? tab.getAttribute('data-state') : null
            });
          }, 20);
        })()""" + extra_js)

    def _progress_samples(self):
        return self.page.evaluate("() => window.__nvProgressSamples || []")

    def _direct_load(self, step):
        self.page.goto("about:blank")
        self.page.goto(self.base + "/#/setup/" + step)

    def _assert_loading_before_first_state(self, samples, loading_texts,
                                           wrong_texts):
        bad = [sample for sample in samples
               if sample.get("progress")
               and any(text in sample["progress"] for text in wrong_texts)]
        self.assertEqual(
            [], bad,
            "Vor dem ersten State stand ein falscher Fortschritt "
            "(%r) in der Zeile: %s" % (wrong_texts, bad[:3]))
        loading = [sample for sample in samples
                   if sample.get("progress")
                   and any(text in sample["progress"]
                           for text in loading_texts)]
        self.assertTrue(
            loading,
            "Vor dem ersten State fehlte der Ladezustand (%r); "
            "letzte Proben: %s" % (loading_texts, samples[-5:]))

    def _run_direct_subpage_load(self, language, step, done):
        self.post_language(language)
        self.boot()
        payload = self._sync_payload(done)
        self._install_delayed_sync([payload], delay=3.5)
        self._install_progress_sampler()
        self._direct_load(step)
        if language == "de":
            expected = "%d von 6 Schritten erledigt" % done
            loading_texts = ("Lade Einrichtung",)
            wrong_texts = ("0 von 6",)
        else:
            expected = "%d of 6 steps done" % done
            loading_texts = ("Loading setup",)
            wrong_texts = ("0 of 6",)
        progress = self.page.locator("[data-nv-setup-progress]")
        self.wait_until(
            lambda: expected in (progress.inner_text() or ""),
            timeout=25,
            message="Die Fortschrittszeile zeigt nach dem Sync nicht %r: %r"
                    % (expected, progress.inner_text() or ""))
        self._assert_loading_before_first_state(
            self._progress_samples(), loading_texts, wrong_texts)
        self.assert_no_page_errors()

    def test_direct_security_page_shows_loading_until_first_state(self):
        """Vorbedingung: DE, verzögerter erster Sync (3,5 s).

        Aktion: ``#/setup/security`` direkt laden.
        Erwartung: Vor dem ersten State mit ``steps`` zeigt die
        Fortschrittszeile den Ladezustand („Lade Einrichtung …“),
        nie „0 von 6“; danach den Serverstand (2 von 6).
        """
        self._run_direct_subpage_load("de", "security", 2)

    def test_direct_finish_page_shows_loading_until_first_state(self):
        """Vorbedingung: EN, verzögerter erster Sync (3,5 s).

        Aktion: ``#/setup/finish`` direkt laden.
        Erwartung: Vor dem ersten State mit ``steps`` zeigt die
        Fortschrittszeile „Loading setup …“, nie „0 of 6“; ein bereits
        als erledigt angezeigter OpenCode-Tab widerspricht dem nicht,
        solange die Zeile lädt; danach den Serverstand (3 von 6).
        """
        self._run_direct_subpage_load("en", "finish", 3)

    def test_running_sync_shows_updating_hint_and_followup_is_not_dropped(self):
        """Vorbedingung: DE, jeder Sync um 3,5 s verzögert; während des
        ersten Syncs wird die Ansicht zweimal „sichtbar“ gemeldet
        (Timer im Init-Skript).

        Aktion: ``#/setup/security`` direkt laden.
        Erwartung: Während des ersten Syncs kein „0 von 6“, sondern der
        Ladezustand; während des (genau einen) Folge-Syncs bleibt der
        Fortschritt stehen (1 von 6) und ein sichtbarer Hinweis
        ``[data-nv-setup-updating]`` („wird aktualisiert …“) läuft;
        danach ist er ausgeblendet, der frische State (4 von 6) ist
        gerendert und es liefen genau zwei Sync-POSTs.
        Fehlerfall: Der Folge-Sync wird verworfen oder der Fortschritt
        fällt auf 0 zurück.
        """
        self.post_language("de")
        self.boot()
        calls = self._install_delayed_sync(
            [self._sync_payload(1), self._sync_payload(4)], delay=3.5)
        self._install_progress_sampler(
            extra_js=""";(() => {
              const fire = () => document.dispatchEvent(
                new Event('visibilitychange'));
              setTimeout(fire, 1200);
              setTimeout(fire, 2200);
            })()""")
        self._direct_load("security")
        progress = self.page.locator("[data-nv-setup-progress]")
        self.wait_until(
            lambda: "4 von 6 Schritten erledigt" in (progress.inner_text() or ""),
            timeout=30,
            message="Der frische State des Folge-Syncs wurde nicht "
                    "gerendert")
        samples = self._progress_samples()
        self._assert_loading_before_first_state(
            samples, ("Lade Einrichtung",), ("0 von 6",))
        kept = [sample for sample in samples
                if sample.get("progress")
                and "1 von 6" in sample["progress"]
                and sample.get("updatingVisible")
                and "aktualisiert" in (sample.get("updatingText") or "")]
        self.assertTrue(
            kept,
            "Während des Folge-Syncs fehlte der Aktualisierungshinweis "
            "bei stehen gebliebenem Fortschritt (1 von 6); Proben: %s"
            % ([s for s in samples if s.get('progress')][-8:],))
        self.assertTrue(
            samples and not samples[-1].get("updatingVisible"),
            "Der Aktualisierungshinweis blieb nach dem Sync sichtbar")
        syncs = [call for call in calls if call.get("action") == "sync"]
        self.assertEqual(
            2, len(syncs),
            "Es liefen nicht genau zwei Syncs (erster + ein Folge-Sync): "
            + repr(syncs))
        self.assert_no_page_errors()


if __name__ == "__main__":
    unittest.main()
