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

# GH-341: vier Pflichtschritte plus der optionale Abschlussschritt.
STEP_IDS = ("systemcheck", "opencode", "security", "workspace", "finish")
FAKE_VERSION = "9.8.7"

# Die Attrappe ist ab Startup im PATH, liefert aber nur dann eine Version,
# wenn der Marker existiert. So kann derselbe Server both Zustände
# ("opencode fehlt" / "opencode bereit") hermetisch abdecken.
FAKE_OPENCODE = """#!/usr/bin/env bash
if [ -z "${VIBE_FAKE_OPENCODE_READY:-}" ] || [ ! -f "$VIBE_FAKE_OPENCODE_READY" ]; then
  exit 127
fi
if [ "$1" = "--version" ]; then
  printf 'opencode v9.8.7\\n'
  exit 0
fi
if [ "$1" = "auth" ]; then
  if [ -n "${VIBE_FAKE_AUTH_READY:-}" ] && [ -f "$VIBE_FAKE_AUTH_READY" ]; then
    printf '[{"provider":"opencode"}]\\n'
  else
    printf '[]\\n'
  fi
  exit 0
fi
if [ "$1" = "models" ]; then
  printf 'opencode/free-test\\nopenai/foreign-test\\n'
  exit 0
fi
if [ "$1" = "run" ]; then
  if [ -n "${VIBE_FAKE_RUN_LOG:-}" ]; then
    printf 'OK\\n' > "$VIBE_FAKE_RUN_LOG"
  fi
  printf 'OK\\n'
  exit 0
fi
exit 2
"""

# ON-2: Der npm-Attrappenlauf erzeugt den Bereitschaftsmarker. Er wird von der
# Oberfläche nur nach Zustimmung aufgerufen und startet kein echtes Paket.
FAKE_NPM = """#!/usr/bin/env bash
: > "$VIBE_FAKE_OPENCODE_READY"
printf 'added 1 package\\n'
exit 0
"""

OC_FREE_MODEL = "opencode/free-test"
OC_FOREIGN_MODEL = "openai/foreign-test"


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
        "[role='tabpanel'] button:has-text('Speichern')",
        "[role='tabpanel'] button:has-text('Save')",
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
        cls.auth_marker = cls.root / "opencode.auth"
        cls.run_log = cls.root / "opencode.run.log"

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
            "VIBE_FAKE_AUTH_READY": str(cls.auth_marker),
            "VIBE_FAKE_RUN_LOG": str(cls.run_log),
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
        self.auth_marker.unlink(missing_ok=True)
        self.run_log.unlink(missing_ok=True)
        (self.state_dir / "keys.json").unlink(missing_ok=True)
        (self.state_dir / "vault.key").unlink(missing_ok=True)
        (self.state_dir / "teams.json").unlink(missing_ok=True)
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
                handle.write('VERIFY_PACKAGE="true"\nVERIFY_FULL="true"\n')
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
            "[data-nv-setup-run]", "[data-nv-setup-skip]",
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

    def test_five_tabs_keyboard_navigation_and_visible_focus(self):
        """Vorbedingung: Assistent geöffnet.

        Aktion: Tablist prüfen und mit Home/ArrowRight/ArrowLeft/End navigieren.
        Erwartung: fünf Tabs in Vertragsreihenfolge mit ``finish`` am Ende, ein
        ausgewählter Tab mit roving tabindex, Pfeiltasten/Home/End übernehmen
        Fokus und Auswahl, der Fokus ist sichtbar.
        """
        self.open_setup()
        tablist = self.page.locator(
            "[role='tablist'][data-nv-setup-steps]")
        self.assertEqual(1, tablist.count(), "Die Tabliste fehlt")
        tabs = self.tabs()
        self.assertEqual(5, tabs.count(), "Es gibt nicht fünf Schritt-Tabs")
        self.assertEqual(
            list(STEP_IDS),
            tabs.evaluate_all(
                "nodes => nodes.map(node => node.getAttribute('data-nv-step'))"),
            "Die Reihenfolge der Schritte entspricht nicht dem Vertrag")
        selected = [index for index in range(5)
                    if tabs.nth(index).get_attribute("aria-selected") == "true"]
        self.assertEqual(1, len(selected),
                         "Es ist nicht genau ein Tab ausgewählt")
        for index in range(5):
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
            lambda: tabs.nth(4).get_attribute("aria-selected") == "true",
            message="End wählte nicht den letzten Schritt")
        self.assertTrue(self.focus_info(tabs.nth(4))["active"],
                        "End setzte den Fokus nicht auf den letzten Tab")
        self.assertEqual("finish", tabs.nth(4).get_attribute("data-nv-step"))
        self.assertIn("Finish", tabs.nth(4).inner_text() or "",
                      "Der Abschlussschritt ist nicht englisch beschriftet")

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

        Aktion: ``Überspringen`` für ``workspace`` klicken und neu laden.
        Erwartung: der Schritt zeigt sichtbar ``skipped`` und bleibt auch nach
        dem Neuladen im Serverzustand und in der Oberfläche übersprungen.
        """
        self.open_setup()
        self.select_step("workspace")
        self.page.locator("[data-nv-setup-skip]").click()
        self.wait_until(
            lambda: "skipped" in self.state_text("workspace")
            or "übersprungen" in self.state_text("workspace"),
            timeout=15, message="Der übersprungene Schritt zeigt keinen Status")
        self.assertEqual(
            "skipped", step_state(self.get_setup(), "workspace"),
            "Der Server speicherte den Sprung nicht")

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

    def test_opencode_version_is_detected_and_run_stays_disabled_without_access(self):
        """Vorbedingung: Placeholder für ``opencode`` ohne echte Installation.

        Aktion: Assistent öffnen, dann Attrappen-Marker setzen und neu öffnen.
        Erwartung: ohne opencode ist ``Run starten`` deaktiviert und verweist
        auf Schritt 2; mit Version im PATH ist Schritt 2 ``done`` und die
        Version gespeichert/angezeigt. Ohne Zugang und Modell bleibt der
        OpenCode-Zustand D und ``Run starten`` weiter deaktiviert. Die
        Aktivierung bei F gehört zum ON-2-Durchlauf.
        """
        self.open_setup()
        self.select_step("opencode")
        run = self.page.locator("[data-nv-setup-run]")
        self.assertEqual(1, run.count(), "Der Run-Knopf fehlt")
        self.assertTrue(run.is_disabled(),
                        "Run starten ist ohne opencode bereits aktiviert")
        hint = self.page.locator("[data-nv-setup-run-hint]")
        self.assertEqual(1, hint.count(), "Der Hinweis zu Schritt 2 fehlt")
        self.assertTrue(hint.is_visible(),
                        "Der Hinweis zu Schritt 2 ist nicht sichtbar")
        hint_text = " ".join((
            hint.inner_text() or "",
            hint.get_attribute("href") or "",
            hint.get_attribute("data-nv-step") or "",
        )).lower()
        self.assertTrue(
            "opencode" in hint_text or "2" in hint_text,
            "Der Hinweis verweist nicht auf Schritt 2: " + repr(hint_text))
        self.assertNotEqual(
            "done", step_state(self.get_setup(), "opencode"),
            "Schritt 2 war ohne opencode bereits erledigt")

        self.ready_marker.write_text("ready", encoding="utf-8")
        self.page.reload()
        self.page.locator("main#nv-main[data-nv-view='setup']").wait_for(
            state="visible", timeout=25000)
        self.wait_server(
            lambda data: step_state(data, "opencode") == "done",
            timeout=15, message="Schritt 2 wurde nicht als erledigt erkannt")
        self.wait_until(
            lambda: run.is_disabled() and hint.is_visible(),
            timeout=15,
            message="Ohne Zugang/Modell darf Run starten nicht aktiv sein")
        status, opencode_body = self.request(
            "GET", "/api/setup/opencode", token=self.token)
        self.assertEqual(200, status, opencode_body)
        self.assertEqual("D", json.loads(opencode_body)["state"],
                         "Ohne Zugang und Modell muss Zustand D vorliegen")
        status, data = self.request("GET", "/api/setup", token=self.token)
        self.assertEqual(200, status)
        data = json.loads(data or "{}")
        self.assertEqual("done", step_state(data, "opencode"),
                         "Schritt 2 wurde nicht als erledigt erkannt")
        self.assertEqual(FAKE_VERSION, data.get("opencode_version"),
                         "Die erkannte Version fehlt im API-Zustand")
        saved = json.loads((self.data_dir / "setup.json").read_text(
            encoding="utf-8"))
        self.assertEqual(FAKE_VERSION, saved.get("opencode_version"),
                         "Die Version wurde nicht in setup.json gespeichert")
        self.select_step("opencode")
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
        self.open_setup()
        self.select_step("workspace")
        self.page.locator("[data-nv-setup-skip]").click()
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

    def assert_run_state(self, enabled):
        """Run-Knopf und Hinweis müssen zum OpenCode-Zustand passen."""
        run = self.page.locator("[data-nv-setup-run]")
        hint = self.page.locator("[data-nv-setup-run-hint]")
        self.assertEqual(1, run.count(), "Der Run-Knopf fehlt")
        self.assertEqual(1, hint.count(), "Der Hinweis zu Schritt 2 fehlt")
        self.wait_until(
            lambda: run.is_disabled() != enabled,
            timeout=15,
            message="Run starten ist im falschen Zustand"
            + (" nicht aktiviert" if enabled else " nicht deaktiviert"),
        )
        if enabled:
            self.assertFalse(hint.is_visible(),
                             "Der Hinweis zu Schritt 2 bleibt bei F sichtbar")
        else:
            self.assertTrue(hint.is_visible(),
                            "Der Hinweis zu Schritt 2 fehlt ohne Zugang/Modell")

    def test_opencode_step_walks_a_to_d_to_e_to_f_with_consent(self):
        """Vorbedingung: leerer OpenCode-Schritt, DE, 1400 x 900 px.

        Aktion: Installationszustimmung, Schlüssel speichern, freies Modell
        wählen, Testanfrage öffnen. Erwartung: A -> D -> E -> F, ein
        Zustimmungsdialog, fremde Anbieter modelle ausgegraut und kein
        Modellaufruf ohne Zustimmung. Fehlerfall: ein Zwischenzustand wird
        übersprungen oder die Testanfrage startet sofort.
        """
        # GH-292: Der Run setzt zusätzlich ein Projekt voraus. Es bleibt bei
        # A/D/E deaktiviert (OpenCode nicht bereit) und wird erst bei F mit
        # vorhandenem Projekt aktiv.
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
        self.assert_run_state(False)  # D: kein Zugang

        secret = "sk-" + "OP2E" + "Test" + "Key9876"
        self.find(*self.SECRET_INPUT).fill(secret)
        self.find(*self.SAVE_KEY).click()
        self.wait_until(
            lambda: self.opencode_state().get("state") == "E",
            message="Nach dem Speichern des Schlüssels wurde E nicht erreicht")
        panel_text = self.page.locator(
            "[role='tabpanel'][data-nv-setup-panel]").inner_text()
        self.assertNotIn(secret, panel_text)
        self.assertNotIn(secret, json.dumps(self.opencode_state(), ensure_ascii=False))
        self.assert_run_state(False)  # E: Zugang da, aber kein Modell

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
        self.find(
            "[data-nv-opencode-model-row]:has-text('%s')" % OC_FREE_MODEL,
            "tr:has-text('%s')" % OC_FREE_MODEL,
        )

        # Die Oberfläche übernimmt die E-Antwort asynchron; eine sofortige
        # Klickfolge würde noch im vorherigen POST-Busy-Zustand landen.
        self.page.wait_for_timeout(750)
        self.find(
            "[data-nv-opencode-select-model='%s']" % OC_FREE_MODEL,
            "tr:has-text('%s') button" % OC_FREE_MODEL,
        ).click()
        self.page.wait_for_timeout(500)
        self.wait_until(
            lambda: self.opencode_state().get("state") == "F",
            message="Nach der Modellwahl wurde F nicht erreicht")
        self.assert_run_state(True)  # F: bereit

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


    def test_run_button_on_default_setup_tab_requires_opencode_access(self):
        """Vorbedingung: OpenCode installiert, aber kein Zugang und kein Modell.

        Aktion: Assistent über das blanke ``#/setup`` öffnen, ohne den
        OpenCode-Tab zu wählen. Erwartung: der OpenCode-Zustand wird trotzdem
        geladen (Zustand D), ``Run starten`` bleibt deaktiviert und der
        Hinweis auf Schritt 2 bleibt sichtbar. Gegenprobe: nach Zugang und
        Modellwahl (Zustand F) ist der Knopf auch auf dem Standard-Tab aktiv
        und der Hinweis verborgen. Fehlerfall: der Knopf ist ohne Zugang
        aktiv oder die fail-closed-Prüfung greift nur auf dem OpenCode-Tab.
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
        self.page.wait_for_timeout(500)  # UpdateRun nach dem Laden abwarten

        run = self.page.locator("[data-nv-setup-run]")
        hint = self.page.locator("[data-nv-setup-run-hint]")
        self.assertTrue(run.is_disabled(),
                        "Ohne Zugang/Modell darf Run starten nicht aktiv sein")
        self.assertTrue(hint.is_visible(),
                        "Der Hinweis auf Schritt 2 fehlt ohne Zugang")

        # Gegenprobe: Anmeldung und Modell per API herstellen, ohne
        # Testanfrage oder echten Modellaufruf.
        self.auth_marker.write_text("ready", encoding="utf-8")
        status, body = self.request(
            "POST", "/api/setup/opencode",
            {"action": "select_model", "model": OC_FREE_MODEL}, self.token,
        )
        self.assertEqual(200, status, body)
        self.assertEqual("F", json.loads(body)["state"]["state"])

        # GH-292: Der Run braucht zusätzlich ein Projekt. Das Projekt wird
        # vor dem erneuten Öffnen angelegt, damit die Neuberechnung der
        # Projektliste nicht mit dem 2-Sekunden-Cache des Servers raced.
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

        # Bei F und vorhandenem Projekt muss der Run aktiv sein; der
        # OpenCode-Hinweis verschwindet.
        self.wait_until(
            lambda: not run.is_disabled(),
            timeout=15,
            message="Mit Zustand F und Projekt blieb Run starten deaktiviert")
        self.assertFalse(hint.is_visible(),
                         "Der Hinweis auf Schritt 2 muss bei F verschwinden")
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
        der Schlüssel landet verschlüsselt im Tresor (Zustand E). Fehlerfall:
        der Erststart endet wieder in einer deaktivierten Schaltfläche.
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
            lambda: self.opencode_state().get("state") == "E",
            message="Nach dem Speichern des Schlüssels wurde E nicht erreicht")
        self.assertNotIn(secret, (self.state_dir / "keys.json").read_text(
            encoding="utf-8"))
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


class ProviderCatalogUITest(SetupUIBase):
    """Anbieter-Explorer im OpenCode-Schritt in DE und EN.

    Der Server erhält vor dem Start einen models.dev-Cache im temporären
    HOME. Damit sind mehrere Anbieter im Katalog, ohne OpenCode- oder
    Netzaufruf. Die geerbten ON-1-Fälle sind hier nicht Gegenstand.
    """

    test_00_fresh_install_redirects_to_setup_only_once = None
    test_new_project_enables_the_workpackage_option_on_finish = None
    test_language_switch_changes_visible_texts_and_keeps_progress = None
    test_no_horizontal_page_scroll_at_390px_in_de_and_en = None
    test_opencode_version_is_detected_and_run_stays_disabled_without_access = None
    test_five_tabs_keyboard_navigation_and_visible_focus = None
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


if __name__ == "__main__":
    unittest.main()
