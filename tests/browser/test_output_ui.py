"""Ausgabe-Oberfläche: Panel, Fokus, Steuerung, Fortsetzen, Syntaxhervorhebung und Subagenten.

Aufruf: python3 -m unittest tests.browser.test_output_ui -v
"""


# ===========================================================================
# Browserabnahme: Syntaxhervorhebung in der Agentenausgabe
# ===========================================================================

import json
import os
import re
import socket
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from urllib.parse import parse_qs, urlparse

_BROWSERS = os.environ.get("PLAYWRIGHT_BROWSERS_PATH")
if not _BROWSERS:
    _DEFAULT = Path.home() / ".cache" / "ms-playwright"
    if _DEFAULT.is_dir():
        os.environ["PLAYWRIGHT_BROWSERS_PATH"] = str(_DEFAULT)

from playwright.sync_api import sync_playwright  # noqa: E402

REPO = Path(__file__).resolve().parents[2]
SRC = REPO / "src"
PKG = SRC / "vibe"
WEB = REPO / "bin" / "vibe-web.py"
RUNS_PY = PKG / "vibe_runs.py"

AGENT = "vibe-agent"


def free_port():
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


# ===========================================================================
# Browserabnahme, Meilenstein B: Live-Ausgabe mit Attrappe
# ===========================================================================

import json
import os
import re
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

if not _BROWSERS:
    _DEFAULT = Path.home() / ".cache" / "ms-playwright"
    if _DEFAULT.is_dir():
        os.environ["PLAYWRIGHT_BROWSERS_PATH"] = str(_DEFAULT)

from playwright.sync_api import sync_playwright  # noqa: E402

PROJECT = "proj"
MAIN_SESSION_ap22 = "ses_ap22_main"
CHILD_A_ap22 = "ses_ap22_a"
CHILD_B = "ses_ap22_b"
MAIN_MARKER_ap22 = "HAUPT-AP22-4711: Hauptagent schreibt sein Protokoll."
RAW_MARKUP = "<b>not markup</b>"
OUTPUT_A = "AUSGABE-A-AP22-4711: Subagent A arbeitet."
OUTPUT_B = "AUSGABE-B-AP22-4711: Subagent B arbeitet."
STEER_TEXT_ap22 = "Bitte die vollständige Ausgabe zeigen"
TMUX_SESSION = "vibe-" + PROJECT


class AP22FakeOpenCodeHandler(BaseHTTPRequestHandler):
    """opencode-Attrappe: liefert keine Agentennachrichten."""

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
        if "/message" in self.path:
            self._send_json(200, {"data": []})
            return
        self._send_json(200, {"ok": True})


class AP22OutputBrowserTest(unittest.TestCase):
    """Dashboard, Browser, Laufregister, Zustandsdatei und tmux-Nachbildung."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        cls.root = Path(cls.tmp.name)
        cls.project = cls.root / PROJECT
        (cls.project / ".vibe").mkdir(parents=True)
        (cls.project / ".vibe" / "project.env").write_text(
            "TYPE=generic\n", encoding="utf-8")
        (cls.project / "TICKETS.md").write_text(
            "# TICKETS — AP22 Test\n\n- [ ] AP22 Ausgabe\n"
            "  Beschreibung: Test\n", encoding="utf-8")
        (cls.project / "FEEDBACK.md").write_text("# FEEDBACK\n", encoding="utf-8")
        (cls.root / "home" / ".config" / "opencode" / "agents").mkdir(
            parents=True)
        (cls.root / "tmp").mkdir(parents=True, exist_ok=True)
        cls.state_dir = cls.root / "_state"
        cls.state_dir.mkdir(parents=True)
        cls.tmux_dir = cls.root / "tmux"
        cls.tmux_dir.mkdir(parents=True)
        cls.log_dir = cls.root / "_logs"
        cls.log_dir.mkdir(parents=True)

        cls.port = free_port()
        cls.oc_port = free_port()
        cls._fake_http = ThreadingHTTPServer(
            ("127.0.0.1", cls.oc_port), AP22FakeOpenCodeHandler)
        cls._fake_http.daemon_threads = True
        cls._fake_thread = threading.Thread(target=cls._fake_http.serve_forever)
        cls._fake_thread.daemon = True
        cls._fake_thread.start()

        env = os.environ.copy()
        env["PYTHONPATH"] = str(SRC)
        for key in list(env):
            if key.startswith("VIBE") or key.startswith("SANDBOX") or key in (
                    "TMUX", "TMUX_PANE"):
                env.pop(key, None)
        env.update({
            "VIBE": str(cls.root),
            "VIBE_NO_CONTAINER": "1",
            "VIBE_UI_PORT": str(cls.port),
            "VIBE_OPENCODE_PORT": str(cls.oc_port),
            "VIBE_STATE": str(cls.state_dir),
            "VIBE_RUNTIME": str(cls.log_dir),
            "HOME": str(cls.root / "home"),
            "TMPDIR": str(cls.root / "tmp"),
            "TMUX_TMPDIR": str(cls.tmux_dir),
            "VIBE_CONFIG_FILE": str(
                cls.root / "home" / ".config" / "vibe" / "config.json"),
            "PYTHONDONTWRITEBYTECODE": "1",
        })
        cls.env = env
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
            cls.kill_tmux()
            if cls.proc.poll() is None:
                cls.proc.terminate()
                try:
                    cls.proc.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    cls.proc.kill()
                    cls.proc.wait()
            cls.server_log.close()
            cls.tmp.cleanup()

    @classmethod
    def kill_tmux(cls):
        subprocess.run(
            ["tmux", "-L", TMUX_SESSION, "kill-server"],
            env=cls.env, capture_output=True, text=True, timeout=10,
            check=False)

    # ---------- Umgebung je Test ----------

    def setUp(self):
        self.kill_tmux()
        (self.log_dir / "runs.json").unlink(missing_ok=True)
        (self.log_dir / f"{PROJECT}.log").unlink(missing_ok=True)
        (self.log_dir / f"{PROJECT}.log.state.json").unlink(missing_ok=True)
        (self.state_dir / "harness.json").unlink(missing_ok=True)
        self.post_language("en")
        self.page_errors = []
        self.dialogs = []
        self.context = self.browser.new_context(
            viewport={"width": 1400, "height": 1000})
        self.page = self.context.new_page()
        self.page.on("pageerror",
                     lambda error: self.page_errors.append(str(error)))
        self.page.on("dialog", self._on_dialog)

    def _on_dialog(self, dialog):
        self.dialogs.append(dialog.type + ": " + dialog.message)
        dialog.accept()

    def tearDown(self):
        self.page.close()
        self.context.close()
        self.kill_tmux()

    # ---------- Seeds und Helfer ----------

    def post_language(self, lang):
        body = json.dumps({"language": lang}).encode("utf-8")
        conn = socket.create_connection(("127.0.0.1", self.port), timeout=10)
        try:
            request = (
                "POST /api/language HTTP/1.1\r\n"
                f"Host: 127.0.0.1:{self.port}\r\n"
                f"X-Token: {self.token}\r\n"
                "Content-Type: application/json\r\n"
                f"Content-Length: {len(body)}\r\n\r\n"
            ).encode("utf-8") + body
            conn.sendall(request)
            conn.recv(4096)
        finally:
            conn.close()

    def api_json(self, path):
        return self.page.evaluate(
            """async (path) => {
              const response = await fetch(path, {headers: {'Accept': 'application/json'}});
              return await response.json();
            }""", path)

    def start_run(self, state="running"):
        result = subprocess.run([
            sys.executable, str(RUNS_PY), "start",
            "--runtime", str(self.log_dir),
            "--project", str(self.project.resolve()),
            "--name", PROJECT, "--key", PROJECT, "--agent", AGENT,
            "--session", TMUX_SESSION, "--state", state,
        ], env=self.env, capture_output=True, text=True, timeout=30)
        self.assertEqual(result.returncode, 0,
                         "Vorbedingung Laufregister fehlgeschlagen: "
                         + result.stdout + result.stderr)
        if state == "running":
            self.start_tmux()

    def start_tmux(self):
        result = subprocess.run(
            ["tmux", "-L", TMUX_SESSION, "new-session", "-d",
             "-s", TMUX_SESSION, "sleep", "300"],
            env=self.env, capture_output=True, text=True, timeout=15,
        )
        self.assertEqual(result.returncode, 0,
                         "tmux-Sitzung konnte nicht angelegt werden: "
                         + result.stdout + result.stderr)
        result = subprocess.run(
            ["tmux", "-L", TMUX_SESSION, "set-environment",
             "-t", TMUX_SESSION, "VIBE_MANAGED", "run"],
            env=self.env, capture_output=True, text=True, timeout=15,
        )
        self.assertEqual(result.returncode, 0,
                         "tmux-Markierung konnte nicht gesetzt werden: "
                         + result.stdout + result.stderr)

    def write_log(self, *markers):
        (self.log_dir / f"{PROJECT}.log").write_text(
            "=== Agentenlauf proj ===\n" + "\n".join(markers) + "\n",
            encoding="utf-8")

    def sub(self, session, agent, description, output, status="running"):
        return {
            "session": session,
            "agent": agent,
            "description": description,
            "prompt": "Auftrag für " + agent,
            "status": status,
            "started": int(time.time()) + 5,
            "ended": int(time.time()) + 180 if status != "running" else 0,
            "output": output,
        }

    def write_state(self, subs):
        (self.log_dir / f"{PROJECT}.log.state.json").write_text(
            json.dumps({"session": MAIN_SESSION_ap22, "subagents": subs},
                       ensure_ascii=False),
            encoding="utf-8")

    def seed_live(self):
        self.start_run("running")
        self.write_log(MAIN_MARKER_ap22, RAW_MARKUP)
        self.write_state([
            self.sub(CHILD_A_ap22, "testerA", "Auftrag A", OUTPUT_A),
            self.sub(CHILD_B, "testerB", "Auftrag B", OUTPUT_B),
        ])

    def wait_until(self, predicate, timeout=25,
                   message="Bedingung nicht erfüllt"):
        deadline = time.time() + timeout
        while time.time() < deadline:
            if predicate():
                return
            self.page.wait_for_timeout(100)
        self.fail(message)

    def boot(self):
        self.page.goto(self.base + "/#t=" + self.token)
        self.page.locator("main#nv-main[data-nv-view='home']").wait_for(
            state="visible", timeout=25000)

    def open_output(self):
        self.boot()
        self.page.goto(self.base + "/#/project/" + PROJECT + "/output")
        self.page.locator("main#nv-main[data-nv-view='project']").wait_for(
            state="visible", timeout=25000)
        panel = self.page.locator("section[data-nv-ppanel='output']")
        panel.wait_for(state="visible", timeout=20000)
        return panel

    def run_state(self):
        pill = self.page.locator("[data-nv-out-main-state]").first
        pill.wait_for(state="visible", timeout=20000)
        state = (pill.get_attribute("data-state") or "").strip().lower()
        text = (pill.inner_text() or "").strip().lower()
        mapping = {"läuft": "running", "gestoppt": "stopped",
                   "running": "running", "stopped": "stopped"}
        return state or mapping.get(text, text)

    def confirm_if_visible(self):
        confirm = self.page.locator(
            "[role='dialog'] button, [data-nv-confirm] button").filter(
                has_text=re.compile(r"stopp|stop|ja|yes", re.I)).first
        if confirm.count() and confirm.is_visible():
            confirm.click()

    def sub_card(self, session):
        return self.page.locator(f"[data-nv-out-sub='{session}']").first

    def focus_marker(self, session):
        return self.page.evaluate(
            """(session) => {
              const card = document.querySelector(
                "[data-nv-out-sub='" + session + "']");
              if (!card) return null;
              const classes = (typeof card.className === 'string'
                ? card.className : '').split(/\\s+/)
                .filter(name => /focus/i.test(name));
              const attrs = Array.from(card.attributes).filter(attribute =>
                /focus/i.test(attribute.name)
                && !['false', '0', ''].includes(attribute.value));
              const expanded = Array.from(card.querySelectorAll('button'))
                .some(button => button.getAttribute('aria-expanded') === 'true'
                  && /fokus|focus/i.test(
                    (button.getAttribute('aria-label') || '')
                    + ' ' + (button.textContent || '')));
              return {classes, attrs: attrs.map(a => a.name), expanded,
                      focused: classes.length > 0 || attrs.length > 0 || expanded};
            }""", session)

    def click_focus(self, session):
        return self.page.evaluate(
            """(session) => {
              const card = document.querySelector(
                "[data-nv-out-sub='" + session + "']");
              if (!card) return false;
              const buttons = Array.from(card.querySelectorAll('button'));
              const target = buttons.find(button => /fokus|focus|zoom|vergröß|enlarge/i
                .test((button.getAttribute('aria-label') || '')
                  + ' ' + (button.textContent || '')));
              if (!target) return false;
              target.click();
              return true;
            }""", session)

    def assert_clean_page(self):
        self.assertEqual(
            [], self.page_errors, "Die Ausgabeansicht erzeugte JavaScript-Fehler")


class OutputPanelTest(AP22OutputBrowserTest):
    def test_main_and_two_subagent_cards_show_log_text(self):
        """Vorbedingung: laufender Lauf, zwei laufende Subagenten und ein
        Hauptlog mit Markern inklusive ``<b>not markup</b>``.

        Erwartung: Zwei sichtbare Subagenten-Karten, der Hauptbereich ist
        eine Log-Region und zeigt die Zeilen als Text (kein ``<b>``-Element),
        beide Subagenten-Karten existieren mit ihrer Ausgabe.
        """
        self.seed_live()
        self.open_output()

        cards = self.page.locator("div[data-nv-out-subs] [data-nv-out-sub]")
        self.wait_until(
            lambda: cards.count() == 2, timeout=20,
            message="Es sind nicht zwei Subagenten-Karten vorhanden: "
                    + str(cards.count()))
        for index in range(cards.count()):
            self.assertTrue(cards.nth(index).is_visible(),
                            f"Subagenten-Karte {index} ist nicht sichtbar")

        main = self.page.locator("[data-nv-out-main][role='log']")
        main.wait_for(state="visible", timeout=20000)
        self.wait_until(
            lambda: MAIN_MARKER_ap22 in main.evaluate("node => node.textContent"),
            timeout=25,
            message="Der Hauptbereich zeigt das Protokoll nicht")
        content = main.evaluate("node => node.textContent")
        self.assertIn(
            RAW_MARKUP, content,
            "Markup-artiger Protokolltext erscheint nicht als Text")
        self.assertEqual(
            0, main.locator("b").count(),
            "Protokollinhalt wurde als HTML-Markup gerendert")

        for session, marker in ((CHILD_A_ap22, OUTPUT_A), (CHILD_B, OUTPUT_B)):
            with self.subTest(session=session):
                card = self.sub_card(session)
                card.wait_for(state="visible", timeout=20000)
                self.wait_until(
                    lambda card=card, marker=marker: marker in card.inner_text(),
                    timeout=20,
                    message=f"Subagentenkarte {session} zeigt ihre Ausgabe nicht")
        self.assert_clean_page()


class FocusMarkerTest(AP22OutputBrowserTest):
    def test_focus_control_marks_exactly_one_subagent(self):
        """Vorbedingung: zwei laufende Subagenten.

        Aktion: Fokus-Knopf in Karte A klicken.
        Erwartung: Genau eine Karte trägt ein Fokus-Merkmal, und zwar A.
        """
        self.seed_live()
        self.open_output()
        self.sub_card(CHILD_A_ap22).wait_for(state="visible", timeout=20000)
        self.sub_card(CHILD_B).wait_for(state="visible", timeout=20000)

        self.assertTrue(
            self.click_focus(CHILD_A_ap22),
            "In der Subagentenkarte fehlt ein Fokus-Knopf")
        self.wait_until(
            lambda: (self.focus_marker(CHILD_A_ap22) or {}).get("focused") is True,
            timeout=20,
            message="Der Fokus-Knopf setzte kein Fokus-Merkmal an Karte A")
        self.assertFalse(
            (self.focus_marker(CHILD_B) or {}).get("focused"),
            "Karte B trägt gleichzeitig ein Fokus-Merkmal")
        self.assert_clean_page()


class SteerTest(AP22OutputBrowserTest):
    def test_steer_sends_the_instruction_and_reports_the_result(self):
        """Vorbedingung: laufender Lauf.

        Aktion: Anweisung eingeben, ``[data-nv-action="steer"]`` klicken.
        Erwartung: POST ``/api/steer`` mit Projekt und Text; die
        Antwortmeldung erscheint sichtbar.
        """
        self.seed_live()
        self.open_output()
        records = []

        def handler(route):
            records.append(route.request.post_data or "")
            route.fulfill(
                status=200, content_type="application/json",
                body=json.dumps({"ok": True, "message": "ANWEISUNG-OK-4711"}))

        self.page.route("**/api/steer", handler)
        steer = self.page.locator("[data-nv-steer]")
        steer.wait_for(state="visible", timeout=20000)
        steer.fill(STEER_TEXT_ap22)
        with self.page.expect_request("**/api/steer", timeout=20000):
            self.page.locator("[data-nv-action='steer']").first.click()
        self.assertEqual(1, len(records), "Es wurde kein /api/steer-POST gesendet")
        payload = json.loads(records[0] or "{}")
        self.assertEqual(PROJECT, payload.get("name"), payload)
        self.assertEqual(STEER_TEXT_ap22, payload.get("text"), payload)
        self.wait_until(
            lambda: "ANWEISUNG-OK-4711" in self.page.locator("#nv-toasts").inner_text(),
            timeout=20,
            message="Die Antwort auf die Anweisung erscheint nicht als Meldung")
        self.assert_clean_page()


class ContinueAvailabilityTest(AP22OutputBrowserTest):
    def test_continue_is_available_when_run_is_stopped_and_confirms_first(self):
        """Vorbedingung: beendeter Lauf mit erfasster Hauptsitzung.

        Erwartung: ``[data-nv-action="continue"]`` ist sichtbar; der Klick
        öffnet zuerst den Bestätigungsdialog mit Zielpaket und Session und
        sendet noch nichts. Erst die Bestätigung sendet ``/api/continue``
        (ohne Anweisungsschlüssel bei leerem Feld) und zeigt die
        API-Meldung, ohne die Seite zu brechen.
        """
        self.start_run("stopped")
        self.write_log(MAIN_MARKER_ap22)
        self.write_state([])
        self.open_output()
        button = self.page.locator("[data-nv-action='continue']")
        button.wait_for(state="visible", timeout=20000)
        self.assertFalse(
            self.page.locator("[data-nv-action='stop']").first.is_visible(),
            "Der Stop-Knopf bleibt bei beendetem Lauf sichtbar")

        records = []

        def continue_handler(route):
            records.append(json.loads(route.request.post_data or "{}"))
            route.fulfill(
                status=200, content_type="application/json",
                body=json.dumps({"ok": False,
                                 "message": "WEITER-AP22-GRENZE"}))

        self.page.route(
            "**/api/continue-preview*",
            lambda route: route.fulfill(
                status=200, content_type="application/json",
                body=json.dumps({
                    "ok": True, "mode": "resume",
                    "session": MAIN_SESSION_ap22,
                    "package": {"id": "AP22", "title": "Ausgabe"},
                    "session_package": {"id": "AP22", "title": "Ausgabe"},
                    "message": ""}, ensure_ascii=False)))
        self.page.route("**/api/continue", continue_handler)
        button.first.click()
        dialog = self.page.locator("[data-nv-resume-dialog]").first
        dialog.wait_for(state="visible", timeout=20000)
        target = dialog.locator("[data-nv-resume-target]").first
        self.assertIn("AP22", target.inner_text())
        self.assertIn("Ausgabe", target.inner_text())
        self.assertIn(
            MAIN_SESSION_ap22,
            dialog.locator("[data-nv-resume-mode]").first.inner_text())
        self.assertEqual(
            [], records,
            "Der Klick hat vor der Bestätigung einen Start gesendet")
        dialog.locator(
            "button[data-nv-action='resume-confirm']").first.click()
        self.wait_until(
            lambda: len(records) == 1,
            timeout=20,
            message="Die Bestätigung sendet kein /api/continue")
        self.assertEqual(PROJECT, records[0].get("name"), records)
        self.assertNotIn("instruction", records[0], records)
        self.wait_until(
            lambda: "WEITER-AP22-GRENZE" in self.page.locator("#nv-toasts").inner_text(),
            timeout=20,
            message="Die API-Meldung zum Fortsetzen erscheint nicht")
        self.assert_clean_page()

    def test_main_continue_previews_without_session_parameter(self):
        """Vorbedingung: beendeter Lauf mit erfasster Hauptsitzung
        ``MAIN_SESSION_ap22``.

        Erwartung: Haupt-Fortsetzen fragt die Vorschau für Beschriftung
        und Dialog *ohne* ``session``-Parameter ab — nur so gilt dieselbe
        Auswahl wie beim Bestätigungs-POST an ``/api/continue`` (erfasste
        Session aus dem Projektzustand). Die Attrappe lehnt jede Vorschau
        *mit* ``session`` ab (fehlender Registereintrag) und gibt ohne
        ``session`` resume auf AP22 zurück: Der Dialog zeigt Ziel und
        Modus, Bestätigen ist aktiviert, und die Bestätigung sendet
        ``/api/continue`` mit Name und getrimmter Anweisung.
        """
        self.post_language("de")
        self.start_run("stopped")
        self.write_log(MAIN_MARKER_ap22)
        self.write_state([])

        preview_urls = []

        def preview_handler(route):
            url = route.request.url
            preview_urls.append(url)
            query = parse_qs(urlparse(url).query)
            if "session" in query:
                payload = {
                    "ok": False, "mode": "none", "session": "",
                    "package": None, "session_package": None,
                    "message": "Session '%s' ist nicht im Register."
                               % query["session"][0]}
            else:
                payload = {
                    "ok": True, "mode": "resume",
                    "session": MAIN_SESSION_ap22,
                    "package": {"id": "AP22", "title": "Ausgabe"},
                    "session_package": {"id": "AP22", "title": "Ausgabe"},
                    "message": ""}
            route.fulfill(
                status=200, content_type="application/json",
                body=json.dumps(payload, ensure_ascii=False))

        records = []

        def continue_handler(route):
            records.append(json.loads(route.request.post_data or "{}"))
            route.fulfill(
                status=200, content_type="application/json",
                body=json.dumps({"ok": False,
                                 "message": "WEITER-OHNE-SESSION-4711"}))

        # Vor dem Öffnen registrieren, damit auch die Vorschau für die
        # Beschriftung dieses Verhalten sieht.
        self.page.route("**/api/continue-preview*", preview_handler)
        self.page.route("**/api/continue", continue_handler)
        self.open_output()
        button = self.page.locator("[data-nv-action='continue']")
        button.wait_for(state="visible", timeout=20000)
        self.wait_until(
            lambda: bool(preview_urls), timeout=20,
            message="Die Beschriftung hat keine Vorschau abgefragt")
        for url in preview_urls:
            self.assertNotIn(
                "session", parse_qs(urlparse(url).query),
                "Die Vorschau für die Beschriftung enthält session= und "
                f"prüft damit eine andere Auswahl als /api/continue: {url}")

        button.first.click()
        dialog = self.page.locator("[data-nv-resume-dialog]").first
        dialog.wait_for(state="visible", timeout=20000)
        target = dialog.locator("[data-nv-resume-target]").first
        self.assertIn("AP22", target.inner_text())
        self.assertIn("Ausgabe", target.inner_text())
        self.assertIn(
            MAIN_SESSION_ap22,
            dialog.locator("[data-nv-resume-mode]").first.inner_text())
        self.assertEqual(
            [], records,
            "Der Klick hat vor der Bestätigung einen Start gesendet")
        confirm = dialog.locator(
            "button[data-nv-action='resume-confirm']").first
        self.assertFalse(
            confirm.is_disabled(),
            "Bestätigen ist deaktiviert, obwohl /api/continue die "
            "erfasste Session ohne Registereintrag fortsetzen würde")
        dialog.locator("[data-nv-resume-instruction]").first.fill(
            "  Bitte zuerst die Anschlussliste prüfen  ")
        confirm.click()
        self.wait_until(
            lambda: len(records) == 1,
            timeout=20,
            message="Die Bestätigung sendet kein /api/continue")
        self.assertEqual(PROJECT, records[0].get("name"), records)
        self.assertNotIn("session", records[0], records)
        self.assertEqual(
            "Bitte zuerst die Anschlussliste prüfen",
            records[0].get("instruction"), records)
        for url in preview_urls:
            self.assertNotIn(
                "session", parse_qs(urlparse(url).query),
                f"Auch die Dialog-Vorschau enthält session=: {url}")
        self.wait_until(
            lambda: "WEITER-OHNE-SESSION-4711"
            in self.page.locator("#nv-toasts").inner_text(),
            timeout=20,
            message="Die API-Meldung zum Fortsetzen erscheint nicht")
        self.assert_clean_page()

    def test_continue_is_hidden_while_the_run_is_active(self):
        """Vorbedingung: laufender Lauf mit erfasster Hauptsitzung.

        Erwartung: ``[data-nv-action="stop"]`` ist sichtbar,
        ``[data-nv-action="continue"]`` nicht.
        """
        self.seed_live()
        self.open_output()
        stop = self.page.locator("[data-nv-action='stop']").first
        stop.wait_for(state="visible", timeout=20000)
        self.wait_until(
            lambda: not self.page.locator(
                "[data-nv-action='continue']").first.is_visible(),
            message="Während eines aktiven Laufs wird Fortsetzen angeboten")
        self.assert_clean_page()


class StopTest(AP22OutputBrowserTest):
    def test_stop_is_visible_and_run_state_becomes_stopped(self):
        """Vorbedingung: laufender Lauf mit echter tmux-Sitzung.

        Aktion: ``[data-nv-action="stop"]`` klicken, neu laden.
        Erwartung: ``/api/run-state`` meldet keinen laufenden Lauf mehr und
        die Lauf-Pille zeigt ``stopped``; danach ist Fortsetzen statt Stoppen
        sichtbar.
        """
        self.seed_live()
        self.open_output()
        stop = self.page.locator("[data-nv-action='stop']")
        stop.wait_for(state="visible", timeout=20000)
        self.assertFalse(
            self.page.locator("[data-nv-action='continue']").first.is_visible(),
            "Während eines aktiven Laufs wird Fortsetzen angeboten")
        stop.first.click()
        self.confirm_if_visible()
        self.wait_until(
            lambda: self.api_json(
                f"/api/run-state?name={PROJECT}").get("running") is False,
            timeout=30,
            message="Der Lauf wurde durch Stop nicht beendet")

        self.page.reload()
        self.page.locator("main#nv-main[data-nv-view='project']").wait_for(
            state="visible", timeout=25000)
        self.assertEqual(
            "stopped", self.run_state(),
            "Die Lauf-Pille meldet nach dem Stop nicht stopped")
        self.assertFalse(
            self.page.locator("[data-nv-action='stop']").is_visible(),
            "Der Stop-Knopf bleibt bei gestopptem Lauf sichtbar")
        self.page.locator("[data-nv-action='continue']").first.wait_for(
            state="visible", timeout=20000)
        self.assert_clean_page()


class LegacyLogTest(AP22OutputBrowserTest):
    def test_output_without_live_run_shows_log_tail(self):
        """Vorbedingung: kein Lauf im Register, aber ein Protokoll.

        Erwartung: Die Ausgabe zeigt die letzten Protokollzeilen und erzeugt
        keine JavaScript-Fehler.
        """
        marker = "NACHLESE-AP22-4711: letzte Zeile ohne Lauf."
        self.write_log(MAIN_MARKER_ap22, marker)
        self.open_output()
        panel = self.page.locator("section[data-nv-ppanel='output']")
        self.wait_until(
            lambda: marker in panel.inner_text(),
            timeout=25,
            message="Die Ausgabe ohne laufenden Lauf zeigt die Protokollzeilen nicht")
        self.assert_clean_page()


# ===========================================================================
# Browserabnahme, Ausgabe (2p, korrigiert)
# ===========================================================================

import json
import os
import re
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

if not _BROWSERS:
    _DEFAULT = Path.home() / ".cache" / "ms-playwright"
    if _DEFAULT.is_dir():
        os.environ["PLAYWRIGHT_BROWSERS_PATH"] = str(_DEFAULT)

from playwright.sync_api import sync_playwright  # noqa: E402


MAIN_SESSION_f33 = "ses_f33_main"
CHILD_SESSION = "ses_f33_child"
MAIN_MARKER_f33 = "HAUPT-F33-4711: Hauptagent schreibt sein Protokoll."
SUB_MARKER = "SUB-F33-4711: Der Subagent schreibt seine Ausgabe."
LONG_TOKEN = "X" * 400
STEER_TEXT_f33 = "Bitte die vollständige Ausgabe zeigen"
SUB_STEER_TEXT = "Bitte nur die Tests ausführen"

FAKE_OPENCODE = """#!/usr/bin/env bash
case "$1" in
  --version)
    printf 'opencode 2.1.4\\n'
    exit 0
    ;;
  models)
    printf 'opencode/tester-modell\\n'
    exit 0
    ;;
esac
exit 2
"""


class F33FakeOpenCodeHandler(BaseHTTPRequestHandler):
    """opencode-Attrappe: keine Agentennachrichten."""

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


class F33OutputBrowserTest(unittest.TestCase):
    """Dashboard, Browser, Laufregister und Zustandsdatei für die Ausgabe."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        cls.root = Path(cls.tmp.name)
        cls.project = cls.root / PROJECT
        (cls.project / ".vibe").mkdir(parents=True)
        (cls.project / ".vibe" / "project.env").write_text(
            "TYPE=generic\nAGENT=tester\n", encoding="utf-8")
        (cls.project / "TICKETS.md").write_text(
            "# TICKETS\n\n- [ ] F1 Ausgabe\n  Beschreibung: Test\n",
            encoding="utf-8")
        (cls.project / "FEEDBACK.md").write_text("# FEEDBACK\n", encoding="utf-8")
        (cls.root / "home" / ".config" / "opencode" / "agents").mkdir(
            parents=True, exist_ok=True)
        (cls.root / "tmp").mkdir(parents=True, exist_ok=True)
        cls.state_dir = cls.root / "_state"
        cls.state_dir.mkdir(parents=True)
        cls.tmux_dir = cls.root / "tmux"
        cls.tmux_dir.mkdir(parents=True)
        cls.log_dir = cls.root / "_logs"
        cls.log_dir.mkdir(parents=True)
        fake_bin = cls.root / "fakebin"
        fake_bin.mkdir()
        fake = fake_bin / "opencode"
        fake.write_text(FAKE_OPENCODE, encoding="utf-8")
        fake.chmod(0o755)

        cls.port = free_port()
        cls.oc_port = free_port()
        cls._fake_http = ThreadingHTTPServer(
            ("127.0.0.1", cls.oc_port), F33FakeOpenCodeHandler)
        cls._fake_http.daemon_threads = True
        cls._fake_thread = threading.Thread(target=cls._fake_http.serve_forever)
        cls._fake_thread.daemon = True
        cls._fake_thread.start()

        env = os.environ.copy()
        env["PYTHONPATH"] = str(SRC)
        for key in list(env):
            if key.startswith("VIBE") or key.startswith("SANDBOX") or key in (
                    "TMUX", "TMUX_PANE"):
                env.pop(key, None)
        env.update({
            "VIBE": str(cls.root),
            "VIBE_NO_CONTAINER": "1",
            "VIBE_UI_PORT": str(cls.port),
            "VIBE_OPENCODE_PORT": str(cls.oc_port),
            "VIBE_STATE": str(cls.state_dir),
            "VIBE_RUNTIME": str(cls.log_dir),
            "HOME": str(cls.root / "home"),
            "TMPDIR": str(cls.root / "tmp"),
            "TMUX_TMPDIR": str(cls.tmux_dir),
            "VIBE_CONFIG_FILE": str(
                cls.root / "home" / ".config" / "vibe" / "config.json"),
            "PATH": str(fake_bin) + os.pathsep + env.get("PATH", ""),
            "PYTHONDONTWRITEBYTECODE": "1",
        })
        cls.env = env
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

    # ---------- Umgebung je Test ----------

    def setUp(self):
        (self.log_dir / "runs.json").unlink(missing_ok=True)
        (self.log_dir / f"{PROJECT}.log").unlink(missing_ok=True)
        (self.log_dir / f"{PROJECT}.log.state.json").unlink(missing_ok=True)
        (self.state_dir / "harness.json").unlink(missing_ok=True)
        self.post_language("en")
        self.page_errors = []
        self.post_requests = []
        self.context = self.browser.new_context(
            viewport={"width": 1400, "height": 1000})
        self.page = self.context.new_page()
        self.page.on("pageerror",
                     lambda error: self.page_errors.append(str(error)))
        self.page.on(
            "request",
            lambda request: self.post_requests.append(request)
            if request.method == "POST" else None)

    def tearDown(self):
        self.page.close()
        self.context.close()

    # ---------- Seeds und Helfer ----------

    def post_language(self, lang):
        body = json.dumps({"language": lang}).encode("utf-8")
        conn = socket.create_connection(("127.0.0.1", self.port), timeout=10)
        try:
            request = (
                "POST /api/language HTTP/1.1\r\n"
                f"Host: 127.0.0.1:{self.port}\r\n"
                f"X-Token: {self.token}\r\n"
                "Content-Type: application/json\r\n"
                f"Content-Length: {len(body)}\r\n\r\n"
            ).encode("utf-8") + body
            conn.sendall(request)
            conn.recv(4096)
        finally:
            conn.close()

    def register_run(self, state="running"):
        result = subprocess.run([
            sys.executable, str(RUNS_PY), "start",
            "--runtime", str(self.log_dir),
            "--project", str(self.project.resolve()),
            "--name", PROJECT, "--key", PROJECT, "--agent", AGENT,
            "--state", state,
        ], env=self.env, capture_output=True, text=True, timeout=30)
        self.assertEqual(result.returncode, 0,
                         "Vorbedingung Laufregister fehlgeschlagen: "
                         + result.stdout + result.stderr)

    def write_log(self, *markers):
        lines = ["=== Agentenlauf proj ==="] + list(markers)
        # Genug Zeilen, damit der Steuerblock am Seitenende ohne Scrollen
        # nicht mehr erreichbar wäre. Bewusst unter dem SSE-Tail von 80
        # Zeilen, damit die Marker im gerenderten Protokoll ankommen.
        lines += ["Protokollzeile %03d mit etwas Text." % index
                  for index in range(60)]
        (self.log_dir / f"{PROJECT}.log").write_text(
            "\n".join(lines) + "\n", encoding="utf-8")

    def write_state(self):
        entry = {
            "session": CHILD_SESSION,
            "agent": "tester",
            "description": "tester arbeitet",
            "prompt": "Auftrag für tester",
            "status": "running",
            "started": int(time.time()) + 5,
            "ended": 0,
            "output": SUB_MARKER + " " + LONG_TOKEN,
        }
        (self.log_dir / f"{PROJECT}.log.state.json").write_text(
            json.dumps({"session": MAIN_SESSION_f33, "subagents": [entry]},
                       ensure_ascii=False),
            encoding="utf-8")

    def seed_live(self):
        self.register_run("running")
        self.write_log(MAIN_MARKER_f33 + " " + LONG_TOKEN)
        self.write_state()

    def wait_until(self, predicate, timeout=25,
                   message="Bedingung nicht erfüllt"):
        deadline = time.time() + timeout
        while time.time() < deadline:
            if predicate():
                return
            self.page.wait_for_timeout(100)
        self.fail(message)

    def boot(self):
        self.page.goto(self.base + "/#t=" + self.token)
        self.page.locator("main#nv-main[data-nv-view='home']").wait_for(
            state="visible", timeout=25000)

    def open_output(self):
        self.boot()
        self.page.goto(self.base + "/#/project/" + PROJECT + "/output")
        self.page.locator("main#nv-main[data-nv-view='project']").wait_for(
            state="visible", timeout=25000)
        panel = self.page.locator("section[data-nv-ppanel='output']")
        panel.wait_for(state="visible", timeout=20000)
        self.page.locator("section[data-nv-out-main-wrap]").wait_for(
            state="visible", timeout=20000)
        return panel

    def posts_to(self, path):
        payloads = []
        for request in self.post_requests:
            if request.url.split("?")[0].endswith(path):
                try:
                    payloads.append(json.loads(request.post_data or "{}"))
                except ValueError:
                    payloads.append({})
        return payloads

    def enlarged_state(self):
        return self.page.evaluate(
            """() => {
              const nodes = Array.from(
                document.querySelectorAll('.nv-out-enlarged'));
              const main = document.querySelector('[data-nv-out-main]');
              return {
                count: nodes.length,
                holdsMain: nodes.some(node =>
                  node === main || (main && node.contains(main))),
                fixed: nodes.length
                  ? getComputedStyle(nodes[0]).position : '',
                rect: nodes.length
                  ? nodes[0].getBoundingClientRect().toJSON() : null,
                bodyOverflow: getComputedStyle(document.body).overflow,
                htmlOverflow: getComputedStyle(document.documentElement).overflow,
              };
            }""")

    def assert_clean_page(self):
        self.assertEqual(
            [], self.page_errors, "Die Ausgabeansicht erzeugte JavaScript-Fehler")


class FocusTest(F33OutputBrowserTest):
    def test_main_output_focus_enlarges_and_escape_restores(self):
        """Vorbedingung: laufender Lauf mit Hauptausgabe.

        Aktion: ``button[data-nv-action="out-focus"]`` klicken, danach Escape.
        Erwartung: ``aria-expanded`` false → true; genau ein Element trägt
        ``.nv-out-enlarged``, enthält die Hauptausgabe, ist ``fixed`` und
        mindestens Viewport − 32 px groß; Escape entfernt den Zustand und
        setzt ``aria-expanded`` zurück.
        """
        self.seed_live()
        self.open_output()
        button = self.page.locator("button[data-nv-action='out-focus']")
        button.wait_for(state="visible", timeout=20000)
        self.assertEqual("false", button.get_attribute("aria-expanded"),
                         "Der Fokus-Knopf meldet nicht aria-expanded=false")
        button.click()
        self.wait_until(
            lambda: self.enlarged_state()["count"] == 1, timeout=20,
            message="Der Fokus-Knopf vergrößert die Hauptausgabe nicht "
                    "(.nv-out-enlarged fehlt)")
        state = self.enlarged_state()
        self.assertTrue(state["holdsMain"],
                        "Die vergrößerte Fläche enthält nicht die Hauptausgabe")
        self.assertEqual("fixed", state["fixed"],
                         "Die vergrößerte Ausgabe ist nicht fixiert")
        self.assertGreaterEqual(state["rect"]["width"], 1400 - 32,
                                "Die vergrößerte Ausgabe füllt die Breite nicht")
        self.assertGreaterEqual(state["rect"]["height"], 1000 - 32,
                                "Die vergrößerte Ausgabe füllt die Höhe nicht")
        self.assertIn(state["bodyOverflow"], ("hidden", "clip"),
                      "Der Body scrollt im vergrößerten Zustand weiter mit")
        self.assertEqual("true", button.get_attribute("aria-expanded"),
                         "Der Fokus-Knopf meldet den Zustand nicht")
        self.page.keyboard.press("Escape")
        self.wait_until(
            lambda: self.enlarged_state()["count"] == 0, timeout=15,
            message="Escape beendet die Vergrößerung nicht")
        self.assertEqual("false", button.get_attribute("aria-expanded"),
                         "Escape setzt aria-expanded nicht zurück")
        self.assert_clean_page()

    def test_second_click_leaves_the_focus_state(self):
        """Vorbedingung: Hauptausgabe sichtbar.

        Aktion: Fokus-Knopf zweimal klicken.
        Erwartung: Der erste Klick vergrößert, der zweite Klick stellt den
        Normalzustand wieder her (kein ``.nv-out-enlarged``).
        """
        self.seed_live()
        self.open_output()
        button = self.page.locator("button[data-nv-action='out-focus']")
        button.wait_for(state="visible", timeout=20000)
        button.click()
        self.wait_until(
            lambda: self.enlarged_state()["count"] == 1, timeout=20,
            message="Der erste Klick vergrößert die Ausgabe nicht")
        button.click()
        self.wait_until(
            lambda: self.enlarged_state()["count"] == 0, timeout=15,
            message="Der erneute Klick beendet die Vergrößerung nicht")
        self.assert_clean_page()


class ControlsPlacementTest(F33OutputBrowserTest):
    def test_steer_block_sits_directly_under_the_status_line(self):
        """Vorbedingung: laufender Lauf, langes Hauptprotokoll.

        Erwartung: Statuszeile → Steuerblock → Protokoll in dieser
        Reihenfolge; ``input[data-nv-steer]`` sowie die Aktionen
        ``steer``/``stop`` sind sichtbar, ``continue`` ist beim aktiven Lauf
        verborgen. Der Block liegt beim Öffnen ohne Scrollen im Viewport
        (``position: sticky``).
        """
        self.seed_live()
        self.open_output()
        controls = self.page.locator(".nv-out-controls, [data-nv-steer]")
        controls.first.wait_for(state="visible", timeout=20000)
        order = self.page.evaluate(
            """() => {
              const statusLine = document.querySelector('[data-nv-out-summary]');
              const main = document.querySelector('[data-nv-out-main]');
              const steer = document.querySelector('[data-nv-steer]');
              const block = document.querySelector('.nv-out-controls');
              if (!statusLine || !main || !steer || !block) return null;
              return {
                followsStatusLine: (statusLine.compareDocumentPosition(block)
                  & Node.DOCUMENT_POSITION_FOLLOWING) !== 0,
                beforeLog: (block.compareDocumentPosition(main)
                  & Node.DOCUMENT_POSITION_FOLLOWING) !== 0,
                rect: block.getBoundingClientRect().toJSON(),
                position: getComputedStyle(block).position,
              };
            }""")
        self.assertIsNotNone(
            order, "Der Steuerblock (Steer/Fortsetzen/Stoppen) wurde nicht "
                   "gefunden")
        self.assertTrue(order["followsStatusLine"],
                        "Der Steuerblock steht nicht unter der Statuszeile")
        self.assertTrue(order["beforeLog"],
                        "Der Steuerblock steht unter dem Protokoll statt "
                        "darüber")
        self.assertEqual("sticky", order["position"],
                         "Der Steuerblock ist nicht sticky")
        self.assertGreaterEqual(order["rect"]["y"], 0,
                                "Der Steuerblock liegt oberhalb des Viewports")
        self.assertLess(
            order["rect"]["y"] + order["rect"]["height"], 1000,
            "Der Steuerblock ist beim Öffnen nicht ohne Scrollen erreichbar")
        for selector in ("input[data-nv-steer]",
                         "[data-nv-action='steer']",
                         "[data-nv-action='stop']"):
            with self.subTest(control=selector):
                node = self.page.locator(selector)
                self.assertEqual(1, node.count(), f"{selector} fehlt")
                self.assertTrue(node.first.is_visible(),
                                f"{selector} ist nicht sichtbar")
        self.wait_until(
            lambda: not self.page.locator(
                "[data-nv-action='continue']").first.is_visible(),
            message="Während eines aktiven Laufs wird Fortsetzen angeboten")
        self.assert_clean_page()


class SubagentSteerTest(F33OutputBrowserTest):
    def test_running_card_sends_session_with_the_instruction(self):
        """Vorbedingung: laufender Subagent ``ses_f33_child``.

        Aktion: ``input[data-nv-sub-steer]`` füllen,
        ``button[data-nv-sub-steer-send]`` klicken.
        Erwartung: POST ``/api/steer`` mit ``name``, ``text`` und
        ``session="ses_f33_child"``; die Karte ist die laufende Karte.
        """
        self.seed_live()
        self.open_output()
        card = self.page.locator(
            f"[data-nv-out-sub='{CHILD_SESSION}']")
        card.wait_for(state="visible", timeout=20000)
        field = card.locator("input[data-nv-sub-steer]")
        field.wait_for(state="visible", timeout=20000)
        send = card.locator("button[data-nv-sub-steer-send]")
        self.assertEqual(1, send.count(),
                         "Der Senden-Knopf der Subagenten-Anweisung fehlt")
        self.assertTrue(send.is_visible(),
                        "Der Senden-Knopf ist nicht sichtbar")
        field.fill(SUB_STEER_TEXT)
        records = []

        def handler(route):
            records.append(route.request.post_data or "")
            route.fulfill(
                status=200, content_type="application/json",
                body=json.dumps({"ok": True, "message": "SUB-STEER-OK-4711"}))

        self.page.route("**/api/steer", handler)
        send.click()
        self.wait_until(
            lambda: len(records) >= 1, timeout=20,
            message="Die Subagenten-Anweisung sendet kein /api/steer")
        payload = json.loads(records[0] or "{}")
        self.assertEqual(PROJECT, payload.get("name"), payload)
        self.assertEqual(SUB_STEER_TEXT, payload.get("text"), payload)
        self.assertEqual(CHILD_SESSION, payload.get("session"), payload)
        self.assert_clean_page()


class LogOverflowTest(F33OutputBrowserTest):
    def test_logs_wrap_without_horizontal_overflow(self):
        """Vorbedingung: Haupt- und Subagenten-Protokoll mit langem Token.

        Erwartung: ``.nv-log`` bricht Zeilen um (``white-space: pre-wrap``);
        weder Haupt- noch Subagenten-Protokoll laufen horizontal über
        (``scrollWidth <= clientWidth``).
        """
        self.seed_live()
        self.open_output()
        main = self.page.locator("[data-nv-out-main]")
        main.wait_for(state="visible", timeout=20000)
        self.wait_until(
            lambda: LONG_TOKEN[:40] in (main.inner_text() or ""),
            timeout=25, message="Das Hauptprotokoll zeigt den langen Text nicht")
        sub = self.page.locator(
            f"[data-nv-out-sub='{CHILD_SESSION}'] .nv-log")
        sub.wait_for(state="visible", timeout=20000)
        for name, node in (("Hauptprotokoll", main), ("Subagentenprotokoll", sub)):
            with self.subTest(log=name):
                metrics = node.evaluate(
                    """node => ({
                      whiteSpace: getComputedStyle(node).whiteSpace,
                      clientWidth: node.clientWidth,
                      scrollWidth: node.scrollWidth,
                    })""")
                self.assertIn(
                    metrics["whiteSpace"], ("pre-wrap", "break-spaces"),
                    f"{name} bricht Zeilen nicht um: {metrics}")
                self.assertLessEqual(
                    metrics["scrollWidth"], metrics["clientWidth"] + 1,
                    f"{name} läuft horizontal über: {metrics}")
        self.assert_clean_page()


# ===========================================================================
# Browserabnahme, Ausgabe
# ===========================================================================

import json
import os
import re
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

if not _BROWSERS:
    _DEFAULT = Path.home() / ".cache" / "ms-playwright"
    if _DEFAULT.is_dir():
        os.environ["PLAYWRIGHT_BROWSERS_PATH"] = str(_DEFAULT)

from playwright.sync_api import sync_playwright  # noqa: E402


MAIN_AGENT = "tester-main"
MAIN_SESSION_f34 = "ses_f34_main"
SUB_A = "ses_f34_a"
SUB_B = "ses_f34_b"
SUB_C = "ses_f34_c"
SUB_D = "ses_f34_d"
SUB_E = "ses_f34_e"
SUB_F = "ses_f34_f"
PKG_ID = "F34-Ticket-4711"
SES_RESUME = "ses_f34_resume"
MAIN_MARKER_f34 = "HAUPT-F34: Hauptagent schreibt sein Protokoll."

# GH-100 layout probes: read geometry and computed styles so tests describe
# behavior instead of a particular DOM structure.
RESPONSIVE_LAYOUT_JS = """() => {
  const panel = document.querySelector("section[data-nv-ppanel='output']");
  if (!panel) return null;
  const box = node => {
    if (!node) return null;
    const r = node.getBoundingClientRect();
    return {x: r.x, y: r.y, width: r.width, height: r.height,
            right: r.right, bottom: r.bottom};
  };
  const gridAncestor = node => {
    let current = node ? node.parentElement : null;
    while (current && current !== panel) {
      if (getComputedStyle(current).display === 'grid') return current;
      current = current.parentElement;
    }
    return null;
  };
  const summary = panel.querySelector('[data-nv-out-summary]');
  const rows = summary
    ? Array.from(summary.querySelectorAll('[data-nv-out-summary-row]')) : [];
  const main = panel.querySelector('section[data-nv-out-main-wrap]');
  const subs = Array.from(panel.querySelectorAll('[data-nv-out-sub]'));
  const subGrids = subs.map(node => gridAncestor(node));
  const shared = subGrids.length > 0 && subGrids.every(node =>
    !!node && node === subGrids[0]);
  const pre = node => node ? node.querySelector('pre') : null;
  return {
    panel: box(panel),
    summary: summary ? {
      box: box(summary),
      display: getComputedStyle(summary).display,
      template: getComputedStyle(summary).gridTemplateColumns,
      columns: getComputedStyle(summary).gridTemplateColumns.trim()
        .split(/\\s+/).filter(Boolean).length,
      overflowX: getComputedStyle(summary).overflowX,
      scrollWidth: summary.scrollWidth,
      clientWidth: summary.clientWidth,
      rows: rows.map(box),
    } : null,
    main: box(main),
    subs: subs.map(node => ({
      box: box(node),
      grid: gridAncestor(node) ? box(gridAncestor(node)) : null,
      scrollWidth: node.scrollWidth,
      clientWidth: node.clientWidth,
      logWhiteSpace: pre(node) ? getComputedStyle(pre(node)).whiteSpace : '',
      logScrollWidth: pre(node) ? pre(node).scrollWidth : 0,
      logClientWidth: pre(node) ? pre(node).clientWidth : 0,
    })),
    grid: {
      shared: shared,
      box: shared ? box(subGrids[0]) : null,
    },
    docScrollWidth: document.documentElement.scrollWidth,
    docClientWidth: document.documentElement.clientWidth,
  };
}"""

WINDOW_HEIGHT_JS = """(selector) => {
  const node = document.querySelector(selector);
  if (!node) return null;
  const style = getComputedStyle(node);
  return {
    height: node.getBoundingClientRect().height,
    overflowY: style.overflowY,
    whiteSpace: style.whiteSpace,
    scrollHeight: node.scrollHeight,
    clientHeight: node.clientHeight,
    scrollWidth: node.scrollWidth,
    clientWidth: node.clientWidth,
  };
}"""


class F34FakeOpenCodeHandler(BaseHTTPRequestHandler):
    """opencode-Attrappe: keine Nachrichten, aber echte Subagenten-Sessions.

    GH-305: Die Ausgabeansicht liest ``/api/session?parentID=…`` und
    ``/api/session/active``. Die Attrappe leitet beide aus der Zustandsdatei
    ab, damit die gemäßeten laufenden Kinder wieder als ``running``
    projiziert werden. Nachrichten bleiben bewusst leer (ursprüngliche
    Absicht der Attrappe).
    """

    state_path = ""

    def log_message(self, *args):
        return

    def _send_json(self, status, payload):
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _seeded_subs(self):
        try:
            state = json.loads(Path(self.state_path).read_text(encoding="utf-8"))
        except (OSError, ValueError, TypeError):
            return "", []
        main = state.get("session") if isinstance(state, dict) else ""
        subs = [
            item for item in ((state or {}).get("subagents") or [])
            if isinstance(item, dict) and item.get("session")
            and item.get("status") == "running"
        ]
        return main, subs

    def do_GET(self):
        if "/api/session/active" in self.path:
            _, subs = self._seeded_subs()
            self._send_json(200, {"data": {
                item["session"]: {"type": "running"} for item in subs
            }})
            return
        if "/api/session" in self.path:
            main, subs = self._seeded_subs()
            items = [
                {
                    "id": item["session"],
                    "parentID": main,
                    "agent": {"name": item.get("agent") or ""},
                    "title": item.get("description") or "",
                    "time": {"created": 1700000000000, "updated": 1700000000000},
                }
                for item in subs
            ]
            query = parse_qs(urlparse(self.path).query)
            parent = query.get("parentID", [None])[0]
            if parent:
                items = [item for item in items if item["parentID"] == parent]
            try:
                limit = int(query.get("limit", ["100"])[0])
            except (TypeError, ValueError):
                limit = 100
            limit = max(1, limit)
            try:
                offset = int(query.get("cursor", [""])[0])
            except (TypeError, ValueError):
                offset = 0
            offset = max(0, offset)
            page = items[offset:offset + limit]
            following = offset + limit
            next_cursor = str(following) if following < len(items) else None
            self._send_json(200, {
                "data": page,
                "cursor": {"next": next_cursor},
            })
            return
        self._send_json(200, {"data": []})


class F34OutputBrowserTest(unittest.TestCase):
    """Dashboard, Browser, Laufregister und Zustandsdatei für die Ausgabe."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        cls.root = Path(cls.tmp.name)
        cls.project = cls.root / PROJECT
        (cls.project / ".vibe").mkdir(parents=True)
        (cls.project / ".vibe" / "project.env").write_text(
            "TYPE=generic\n", encoding="utf-8")
        (cls.project / "TICKETS.md").write_text(
            "# TICKETS\n\n- [ ] F1 Ausgabe\n  Beschreibung: Test\n",
            encoding="utf-8")
        (cls.project / "FEEDBACK.md").write_text("# FEEDBACK\n", encoding="utf-8")
        (cls.root / "home" / ".config" / "opencode" / "agents").mkdir(
            parents=True, exist_ok=True)
        (cls.root / "tmp").mkdir(parents=True, exist_ok=True)
        cls.state_dir = cls.root / "_state"
        cls.state_dir.mkdir(parents=True)
        cls.log_dir = cls.root / "_logs"
        cls.log_dir.mkdir(parents=True)
        # GH-305: Ohne Kennwort fragt die Web-API den Server gar nicht; das
        # Kennwort macht die Session-Liste der Attrappe wirksam.
        password = cls.log_dir / "opencode.password"
        password.write_text("browser-test-4711", encoding="utf-8")
        password.chmod(0o600)
        # GH-305: Die Attrappe liest die gemäßten Subagenten aus genau dieser
        # Zustandsdatei (siehe F34FakeOpenCodeHandler._seeded_subs).
        F34FakeOpenCodeHandler.state_path = str(
            cls.log_dir / f"{PROJECT}.log.state.json")
        fake_bin = cls.root / "fakebin"
        fake_bin.mkdir()
        fake = fake_bin / "opencode"
        fake.write_text(FAKE_OPENCODE, encoding="utf-8")
        fake.chmod(0o755)

        cls.port = free_port()
        cls.oc_port = free_port()
        cls._fake_http = ThreadingHTTPServer(
            ("127.0.0.1", cls.oc_port), F34FakeOpenCodeHandler)
        cls._fake_http.daemon_threads = True
        cls._fake_thread = threading.Thread(target=cls._fake_http.serve_forever)
        cls._fake_thread.daemon = True
        cls._fake_thread.start()

        env = os.environ.copy()
        env["PYTHONPATH"] = str(SRC)
        for key in list(env):
            if key.startswith("VIBE") or key.startswith("SANDBOX") or key in (
                    "TMUX", "TMUX_PANE"):
                env.pop(key, None)
        env.update({
            "VIBE": str(cls.root),
            "VIBE_NO_CONTAINER": "1",
            "VIBE_UI_PORT": str(cls.port),
            "VIBE_OPENCODE_PORT": str(cls.oc_port),
            "VIBE_STATE": str(cls.state_dir),
            "VIBE_RUNTIME": str(cls.log_dir),
            "HOME": str(cls.root / "home"),
            "TMPDIR": str(cls.root / "tmp"),
            "VIBE_CONFIG_FILE": str(
                cls.root / "home" / ".config" / "vibe" / "config.json"),
            "PATH": str(fake_bin) + os.pathsep + env.get("PATH", ""),
            "PYTHONDONTWRITEBYTECODE": "1",
        })
        cls.env = env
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

    # ---------- Umgebung je Test ----------

    def setUp(self):
        for name in ("runs.json", f"{PROJECT}.log",
                     f"{PROJECT}.log.state.json", "sessions.json"):
            (self.log_dir / name).unlink(missing_ok=True)
        (self.state_dir / "harness.json").unlink(missing_ok=True)
        self.post_language("de")
        self.page_errors = []
        self.context = self.browser.new_context(
            viewport={"width": 1400, "height": 1000})
        self.page = self.context.new_page()
        self.page.on("pageerror",
                     lambda error: self.page_errors.append(str(error)))

    def tearDown(self):
        self.page.close()
        self.context.close()

    # ---------- Seeds und Helfer ----------

    def post_language(self, lang):
        body = json.dumps({"language": lang}).encode("utf-8")
        conn = socket.create_connection(("127.0.0.1", self.port), timeout=10)
        try:
            request = (
                "POST /api/language HTTP/1.1\r\n"
                f"Host: 127.0.0.1:{self.port}\r\n"
                f"X-Token: {self.token}\r\n"
                "Content-Type: application/json\r\n"
                f"Content-Length: {len(body)}\r\n\r\n"
            ).encode("utf-8") + body
            conn.sendall(request)
            conn.recv(4096)
        finally:
            conn.close()

    def register_run(self, state="running", model=None):
        argv = [
            sys.executable, str(RUNS_PY), "start",
            "--runtime", str(self.log_dir),
            "--project", str(self.project.resolve()),
            "--name", PROJECT, "--key", PROJECT, "--agent", MAIN_AGENT,
            "--state", state,
        ]
        if model:
            argv.extend(["--model", model])
        result = subprocess.run(
            argv, env=self.env, capture_output=True, text=True, timeout=30)
        self.assertEqual(result.returncode, 0,
                         "Vorbedingung Laufregister fehlgeschlagen: "
                         + result.stdout + result.stderr)

    def write_log(self, *markers):
        lines = ["=== Agentenlauf proj ==="] + list(markers)
        lines += ["Protokollzeile %03d mit etwas Text." % index
                  for index in range(60)]
        (self.log_dir / f"{PROJECT}.log").write_text(
            "\n".join(lines) + "\n", encoding="utf-8")

    def seed_subs(self, subs):
        """subs: Liste von (session, agent, description, output)."""
        entries = []
        for session, agent, description, output in subs:
            entries.append({
                "session": session,
                "agent": agent,
                "description": description,
                "prompt": "Auftrag für " + agent,
                "status": "running",
                "started": int(time.time()) + 5,
                "ended": 0,
                "output": output,
            })
        (self.log_dir / f"{PROJECT}.log.state.json").write_text(
            json.dumps({"session": MAIN_SESSION_f34, "subagents": entries},
                       ensure_ascii=False),
            encoding="utf-8")

    def seed_subs_ab(self):
        self.seed_subs([
            (SUB_A, "testerA", "Auftrag A",
             "AUSGABE-A-F34: Subagent testerA arbeitet."),
            (SUB_B, "testerB", "Auftrag B",
             "AUSGABE-B-F34: Subagent testerB arbeitet."),
        ])

    def seed_live(self):
        self.register_run("running")
        self.write_log(MAIN_MARKER_f34)
        self.seed_subs_ab()

    def wait_until(self, predicate, timeout=25,
                   message="Bedingung nicht erfüllt"):
        deadline = time.time() + timeout
        while time.time() < deadline:
            if predicate():
                return
            self.page.wait_for_timeout(100)
        self.fail(message)

    def boot(self):
        self.page.goto(self.base + "/#t=" + self.token)
        self.page.locator("main#nv-main[data-nv-view='home']").wait_for(
            state="visible", timeout=25000)

    def open_output(self):
        self.boot()
        self.page.goto(self.base + "/#/project/" + PROJECT + "/output")
        self.page.locator("main#nv-main[data-nv-view='project']").wait_for(
            state="visible", timeout=25000)
        panel = self.page.locator("section[data-nv-ppanel='output']")
        panel.wait_for(state="visible", timeout=20000)
        self.page.locator("section[data-nv-out-main-wrap]").wait_for(
            state="visible", timeout=20000)
        return panel

    def card(self, session):
        return self.page.locator(f"[data-nv-out-sub='{session}']").first

    def set_viewport(self, width, height):
        """Ersetzt Kontext und Seite durch ein Kontext-Setup mit anderem
        Viewport (Playwright 1.65 hat ``BrowserContext.set_viewport_size``
        nicht)."""
        self.page.close()
        self.context.close()
        self.page_errors = []
        self.context = self.browser.new_context(
            viewport={"width": width, "height": height})
        self.page = self.context.new_page()
        self.page.on("pageerror",
                     lambda error: self.page_errors.append(str(error)))

    def summary_row(self, target):
        return self.page.locator(
            f"[data-nv-out-summary-row][data-nv-summary-target='{target}']").first

    def responsive_layout(self):
        return self.page.evaluate(RESPONSIVE_LAYOUT_JS)

    def window_height(self, selector):
        return self.page.evaluate(WINDOW_HEIGHT_JS, selector)

    def assert_fixed_window(self, selector, label):
        """Jedes Ausgabefenster: feste Höhe, eigener Vertikal-Scroll, Umbruch."""
        metrics = self.window_height(selector)
        self.assertIsNotNone(metrics, f"{label} wurde nicht gefunden")
        self.assertGreater(metrics["height"], 80,
                           f"{label} hat keine nutzbare Fensterhöhe: {metrics!r}")
        self.assertIn(metrics["overflowY"], ("auto", "scroll"),
                      f"{label} scrollt nicht vertikal: {metrics!r}")
        self.assertIn(metrics["whiteSpace"], ("pre-wrap", "break-spaces"),
                      f"{label} bricht Zeilen nicht um: {metrics!r}")
        self.assertLessEqual(metrics["scrollWidth"], metrics["clientWidth"] + 2,
                             f"{label} läuft horizontal über: {metrics!r}")
        return metrics

    def visible_in_viewport(self, node):
        box = node.bounding_box()
        if box is None:
            return False
        height = self.page.evaluate("() => window.innerHeight")
        return box["y"] >= -1 and box["y"] + box["height"] <= height + 1

    def assert_clean_page(self):
        self.assertEqual(
            [], self.page_errors, "Die Ausgabeansicht erzeugte JavaScript-Fehler")


class SummaryTest(F34OutputBrowserTest):
    def test_summary_rows_show_main_and_subagent_meta(self):
        """Vorbedingung: laufender Lauf mit Hauptlog, Subagenten A/B.

        Aktion: ``div[data-nv-out-summary]`` zeit die Hauptzeile und die
        Zeile je Subagenten.
        Erwartung: Hauptzeile: Name ``tester-main``, Rolle/Agent
        ``Hauptagent``, Zustand ``läuft``, Modell-Element (Title ``Modell``),
        Sitzung ``ses_f34_main``; Subagentenzeile A: Name ``testerA``, Rolle
        ``Auftrag A``, Zustand ``läuft``, Sitzung ``ses_f34_a`` (Title =
        voller Session-Name).
        """
        self.seed_live()
        self.open_output()
        summary = self.page.locator("div[data-nv-out-summary]").first
        summary.wait_for(state="visible", timeout=20000)
        self.wait_until(
            lambda: summary.locator("[data-nv-out-summary-row]").count() >= 3,
            timeout=20,
            message="Die Kopfzusammenfassung hat die Zeilen nicht geladen")

        main_row = self.summary_row("main")
        main_row.wait_for(state="visible", timeout=20000)
        self.wait_until(
            lambda: main_row.locator("b.nv-out-sum-name").count() == 1
            and main_row.locator("b.nv-out-sum-name").first.inner_text()
            == MAIN_AGENT,
            timeout=20,
            message="Hauptzeile meldet anderen Agenten: "
                    + repr(main_row.inner_text() or ""))
        self.assertEqual(
            MAIN_AGENT, main_row.locator("b.nv-out-sum-name").first.inner_text())
        self.assertEqual("Hauptagent",
                         main_row.locator("span.nv-out-sum-role").first
                         .inner_text())
        state = main_row.locator("span[data-state]").first
        self.wait_until(
            lambda: state.get_attribute("data-state") == "running"
            and state.inner_text() == "läuft",
            timeout=20, message="Hauptzeile meldet nicht Zustand läuft")
        model = main_row.locator("span[title='Modell']")
        self.assertEqual(1, model.count(), "Hauptzeile fehlt das Modell-Element")
        self.assertTrue(model.first.is_visible())
        session = main_row.locator("code.nv-out-sum-session").first
        self.assertEqual(MAIN_SESSION_f34, session.inner_text())
        self.assertEqual(MAIN_SESSION_f34, session.get_attribute("title"))

        sub_row = self.summary_row(SUB_A)
        sub_row.wait_for(state="visible", timeout=20000)
        self.wait_until(
            lambda: sub_row.locator("b.nv-out-sum-name").first.inner_text()
            == "testerA",
            timeout=20, message="Subagentenzeile meldet anderen Agenten")
        self.assertEqual("Auftrag A",
                         sub_row.locator("span.nv-out-sum-role").first
                         .inner_text())
        sub_state = sub_row.locator("span[data-state]").first
        self.assertEqual("running", sub_state.get_attribute("data-state"))
        self.assertEqual("läuft", sub_state.inner_text())
        sub_model = sub_row.locator("span[title='Modell']")
        self.assertEqual(1, sub_model.count())
        self.assertTrue(sub_model.first.is_visible())
        sub_session = sub_row.locator("code.nv-out-sum-session").first
        self.assertEqual(SUB_A, sub_session.inner_text())
        self.assertEqual(SUB_A, sub_session.get_attribute("title"))
        self.assert_clean_page()

    def test_summary_main_row_shows_the_registered_model_not_a_dash(self):
        """Vorbedingung: laufender Lauf, im Register mit Modell
        ``opencode/big-pickle`` geführt, Hauptlog und Subagenten A/B.

        Aktion: Ausgabeansicht öffnen und Hauptzeile der Kopfzusammenfassung
        lesen. Erwartung: Das Modell-Element (Title ``Modell``) zeigt den
        registrierten Modellnamen statt des Platzhalters „–“. Fehlerfall:
        die Anzeige meldet „Model: –“, obwohl der Lauf ein Modell hat
        (Backend liefert das Feld, die Oberfläche zeigt es nicht).
        """
        self.register_run("running", model="opencode/big-pickle")
        self.write_log(MAIN_MARKER_f34)
        self.seed_subs_ab()
        self.open_output()
        main_row = self.summary_row("main")
        main_row.wait_for(state="visible", timeout=20000)
        model = main_row.locator("span[title='Modell']")
        self.assertEqual(1, model.count(), "Hauptzeile fehlt das Modell-Element")
        self.wait_until(
            lambda: model.first.inner_text() == "opencode/big-pickle",
            timeout=20,
            message="Hauptzeile zeigt nicht das registrierte Modell: "
                    + repr(main_row.inner_text() or ""))
        self.assertEqual("opencode/big-pickle", model.first.inner_text())
        self.assertNotEqual("–", model.first.inner_text())
        self.assert_clean_page()

    def test_summary_click_focuses_and_scrolls_to_card(self):
        """Vorbedingung: laufender Lauf, Subagenten A/B (2 Zeilen in Summen).

        Aktion: Klick auf die Zeile für ``ses_f34_a``.
        Erwartung: Karte A trägt Fokus (``data-focus="true"``), Karte B
        ``data-focus="false"``; Karte A ist im Viewport (fokussiert/
        gescrollt).
        """
        self.seed_live()
        self.open_output()
        card_a = self.card(SUB_A)
        card_a.wait_for(state="visible", timeout=20000)
        summary = self.page.locator("div[data-nv-out-summary]").first
        summary.wait_for(state="visible", timeout=20000)
        self.summary_row(SUB_A).click()
        self.wait_until(
            lambda: card_a.get_attribute("data-focus") == "true",
            timeout=20,
            message="Die Zusammenfassungszeile setzt keinen Fokus an Karte A")
        card_b = self.card(SUB_B)
        card_b.wait_for(state="visible", timeout=20000)
        self.assertEqual("false", card_b.get_attribute("data-focus"),
                         "Karte B trägt gleichzeitig den Fokus")
        self.wait_until(
            lambda: self.visible_in_viewport(card_a),
            timeout=20,
            message="Die fokussierte Karte ist nach dem Klick nicht im "
                    "Viewport sichtbar")
        self.assert_clean_page()


class SummaryOverflowTest(F34OutputBrowserTest):
    def test_summary_is_a_responsive_grid_without_horizontal_overflow(self):
        """Vorbedingung: 6 laufende Subagenten (a..f) und Hauptagent.

        Aktion: Die kompakte Uebersicht wird bei 1400, 900, 600 und 400 px
        ausgemessen.

        Erwartung: ``[data-nv-out-summary]`` ist ein responsives Raster: mehrere
        Spalten auf breiten Ansichten, eine Spalte unter der Lesbarkeitsgrenze,
        monotone Spaltenreduktion beim Schmalerwerden, Zeilen und Dokument
        bleiben ohne horizontalen Ueberlauf. Die Summary-Zeilen fokussieren
        weiterhin ihre Karten (separat in ``SummaryTest`` geprueft).
        """
        subs = [
            (session, f"tester{name.upper()}", f"Auftrag {name}",
             f"AUSGABE-{name}-F34: Subagent arbeitet.")
            for name, session in (
                ("a", SUB_A), ("b", SUB_B), ("c", SUB_C),
                ("d", SUB_D), ("e", SUB_E), ("f", SUB_F))
        ]
        self.seed_subs(subs)
        self.register_run("running")
        self.write_log(MAIN_MARKER_f34)
        self.open_output()
        columns = []
        for width in (1400, 900, 600, 400):
            with self.subTest(viewport=width):
                self.set_viewport(width, 1000)
                self.open_output()
                summary = self.page.locator("div[data-nv-out-summary]").first
                summary.wait_for(state="visible", timeout=20000)
                self.wait_until(
                    lambda: summary.locator(
                        "[data-nv-out-summary-row]").count() >= 7
                    and all(self.card(session).count() == 1
                            for session in (SUB_A, SUB_B, SUB_C,
                                            SUB_D, SUB_E, SUB_F)),
                    timeout=20,
                    message="Uebersicht oder Karten bei "
                            f"{width} px unvollstaendig")
                layout = self.responsive_layout()
                data = layout["summary"]
                self.assertIsNotNone(data, "Die Uebersicht fehlt im DOM")
                columns.append(data["columns"])
                self.assertEqual(
                    "grid", data["display"],
                    f"Die Uebersicht ist kein responsives Raster bei "
                    f"{width} px: display={data['display']!r}, "
                    f"template={data['template']!r}")
                self.assertGreaterEqual(
                    data["columns"], 1,
                    f"Die Uebersicht hat keine Spalte bei {width} px: {data!r}")
                self.assertLessEqual(
                    data["scrollWidth"], data["clientWidth"] + 2,
                    f"Die Uebersicht scrollt horizontal bei {width} px: "
                    + repr(data))
                self.assertLessEqual(
                    layout["docScrollWidth"], layout["docClientWidth"] + 2,
                    f"Die Seite scrollt horizontal bei {width} px: "
                    + repr(layout))
                self.assertEqual(7, len(data["rows"]),
                                 f"Zeilen fehlen bei {width} px")
                for row in data["rows"]:
                    self.assertGreater(row["width"], 0)
                    self.assertLessEqual(
                        row["right"], layout["panel"]["right"] + 2,
                        f"Eine Zeile ragt bei {width} px ueber das Panel "
                        "hinaus: " + repr(row))
        self.assertGreater(
            columns[0], 1,
            f"Die Uebersicht nutzt auf breiten Ansichten nur eine Spalte: "
            f"{columns}")
        for wider, narrower in zip(columns, columns[1:]):
            self.assertLessEqual(
                narrower, wider,
                f"Die Spaltenzahl steigt beim Schmalerwerden: {columns}")
        self.assertEqual(
            1, columns[-1],
            f"Unter der Mindestbreite bleibt die Uebersicht mehrspaltig: "
            f"{columns}")
        self.assert_clean_page()

class MainCardTest(F34OutputBrowserTest):
    def test_main_card_structure(self):
        """Vorbedingung: laufender Lauf mit Hauptlog.

        Erwartung: ``section[data-nv-out-main-wrap]`` hat Titel ``Hauptagent``,
        Zustand ``läuft``, Sitzung ``ses_f34_main``; Fokus-Knopf
        ``button[data-nv-action="out-focus"]`` mit Icon (``.nv-out-icon``)
        UND sichtbarem Text (``Fokus``), ``aria-expanded="false"``; Log
        ``pre[data-nv-out-main]`` mit fester, an das Bildschirmlayout
        angepasster Höhe und internem vertikalen Scroll;
        ``button[data-nv-log-expand][data-nv-log-target=
        "main"]`` sichtbar, ``aria-expanded="false"``, Text ``Alles anzeigen``.
        """
        self.seed_live()
        self.open_output()
        main_wrap = self.page.locator("section[data-nv-out-main-wrap]").first
        main_wrap.wait_for(state="visible", timeout=20000)
        head = main_wrap.locator("div.nv-out-main-head").first
        head.wait_for(state="visible", timeout=20000)
        self.wait_until(
            lambda: head.locator("b").count() == 1
            and head.locator("b").first.inner_text() == "Hauptagent",
            timeout=20, message="Head-Titel meldet: "
                                + repr(head.inner_text() or ""))
        state = main_wrap.locator("[data-nv-out-main-state]").first
        state.wait_for(state="visible", timeout=20000)
        self.wait_until(
            lambda: state.get_attribute("data-state") == "running"
            and state.inner_text() == "läuft",
            timeout=20, message="Hauptzustand meldet nicht läuft")
        session = main_wrap.locator("code[data-nv-out-session]").first
        self.assertEqual(MAIN_SESSION_f34, session.inner_text())
        self.assertEqual(MAIN_SESSION_f34, session.get_attribute("title"))

        focus = main_wrap.locator("button[data-nv-action='out-focus']").first
        focus.wait_for(state="visible", timeout=20000)
        self.assertEqual("false", focus.get_attribute("aria-expanded"),
                         "Der Fokus-Knopf meldet nicht aria-expanded=false")
        self.assertEqual(1, focus.locator(".nv-out-icon").count(),
                         "Der Fokus-Knopf hat kein Icon")
        self.assertTrue(focus.locator(".nv-out-icon").first.is_visible())
        self.assertIn("Fokus", focus.inner_text(),
                      "Der Fokus-Knopf hat keinen sichtbaren Text")

        log = main_wrap.locator("pre[data-nv-out-main]").first
        log.wait_for(state="visible", timeout=20000)
        self.assert_fixed_window("pre[data-nv-out-main]", "Hauptprotokoll")

        expand = main_wrap.locator(
            "button[data-nv-log-expand][data-nv-log-target='main']").first
        expand.wait_for(state="visible", timeout=20000)
        self.assertEqual("false", expand.get_attribute("aria-expanded"))
        self.assertIn("Alles anzeigen", expand.inner_text())
        self.assert_clean_page()

    def test_main_focus_and_expand_toggle(self):
        """Vorbedingung: laufender Lauf mit Hauptlog.

        Aktion: ``button[data-nv-action="out-focus"]`` klicken, erneut; dann
        ``button[data-nv-log-expand][data-nv-log-target="main"]`` klicken,
        erneut.
        Erwartung: Fokus-Knopf wechselt ``aria-expanded`` false → true →
        false, zwischen „Fokus" und „Fokus aufheben"; Expand-Knopf wechselt
        ``aria-expanded`` false → true → false, zwischen „Alles anzeigen"
        und „Weniger anzeigen".
        """
        self.seed_live()
        self.open_output()
        main_wrap = self.page.locator("section[data-nv-out-main-wrap]").first
        main_wrap.wait_for(state="visible", timeout=20000)
        focus = main_wrap.locator("button[data-nv-action='out-focus']").first
        focus.wait_for(state="visible", timeout=20000)
        focus.click()
        self.wait_until(
            lambda: focus.get_attribute("aria-expanded") == "true",
            timeout=20,
            message="Der Fokus-Knopf meldet nicht aria-expanded=true")
        self.assertIn("Fokus aufheben", focus.inner_text())
        focus.click()
        self.wait_until(
            lambda: focus.get_attribute("aria-expanded") == "false",
            timeout=20,
            message="Der Fokus-Knopf meldet nicht zurück auf aria-expanded=false")
        self.assertIn("Fokus", focus.inner_text())

        expand = main_wrap.locator(
            "button[data-nv-log-expand][data-nv-log-target='main']").first
        expand.wait_for(state="visible", timeout=20000)
        self.assertEqual("false", expand.get_attribute("aria-expanded"))
        expand.click()
        self.wait_until(
            lambda: expand.get_attribute("aria-expanded") == "true",
            timeout=20,
            message="Der Expand-Knopf meldet nicht aria-expanded=true")
        self.assertIn("Weniger anzeigen", expand.inner_text())
        expand.click()
        self.wait_until(
            lambda: expand.get_attribute("aria-expanded") == "false",
            timeout=20,
            message="Der Expand-Knopf meldet nicht auf aria-expanded=false zurück")
        self.assertIn("Alles anzeigen", expand.inner_text())
        self.assert_clean_page()


class SubGridTest(F34OutputBrowserTest):
    def test_main_card_owns_full_width_row_above_subagent_grid(self):
        """Vorbedingung: Viewport 1200 px, zwei laufende Subagenten A/B.

        Erwartung: Das Main-Agentenfenster steht oben in einer eigenen Zeile
        und spannt die verfuegbare Breite; darunter liegen ausschliesslich die
        Subagentenfenster in einem gemeinsamen Raster. Kein Sub teilt die Zeile
        des Mainfensters, keine Karte ragt ueber das Panel hinaus.
        """
        self.seed_live()
        self.set_viewport(1200, 1000)
        self.open_output()
        self.wait_until(
            lambda: self.card(SUB_A).count() == 1
            and self.card(SUB_B).count() == 1,
            timeout=20, message="Die Subagenten-Karten fehlen im Raster")
        layout = self.responsive_layout()
        main = layout["main"]
        panel = layout["panel"]
        self.assertIsNotNone(main, "Die Hauptkarte fehlt")
        self.assertIsNotNone(panel, "Das Ausgabepanel fehlt")
        self.assertGreaterEqual(
            main["width"], panel["width"] * 0.85,
            "Das Main-Agentenfenster nutzt nicht die verfuegbare Breite: "
            + repr(layout))
        self.assertTrue(
            layout["grid"]["shared"],
            "Die Subagentenfenster teilen kein gemeinsames Raster: "
            + repr(layout["grid"]))
        self.assertIsNotNone(
            layout["grid"]["box"], "Das Subagentenraster wurde nicht gefunden")
        self.assertGreaterEqual(
            layout["grid"]["box"]["width"], panel["width"] * 0.85,
            "Das Subagentenraster nutzt nicht die verfuegbare Breite: "
            + repr(layout["grid"]))
        self.assertGreater(
            len({round(sub["box"]["x"]) for sub in layout["subs"]}), 1,
            "Die Subagenten stehen bei 1200 px nicht im Raster: "
            + repr(layout["subs"]))
        for index, sub in enumerate(layout["subs"]):
            self.assertGreaterEqual(
                sub["box"]["y"], main["bottom"] - 2,
                f"Subagentenfenster {index + 1} teilt die Zeile des "
                "Main-Agentenfensters: " + repr(layout))
            self.assertLessEqual(
                sub["box"]["right"], panel["right"] + 2,
                f"Subagentenfenster {index + 1} ragt ueber den Panelrand "
                "hinaus: " + repr(sub))
        self.assertLessEqual(
            layout["docScrollWidth"], layout["docClientWidth"] + 2,
            "Die Seite laeuft horizontal ueber: " + repr(layout))
        self.assert_clean_page()

    def test_subagent_grid_reduces_columns_and_wraps_below_minimum(self):
        """Vorbedingung: sechs laufende Subagenten, Hauptagent.

        Aktion: Das Raster wird bei 1400, 900 und 400 px ausgemessen.

        Erwartung: Die Subagentenfenster liegen stets unter dem Mainfenster in
        einem Raster ohne horizontalen Ueberlauf. Die Spaltenzahl sinkt beim
        Schmalerwerden; unter der Lesbarkeitsgrenze bleibt eine Spalte und der
        Inhalt bricht innerhalb der Fenster um.
        """
        names = ["a", "b", "c", "d", "e", "f"]
        sessions = [SUB_A, SUB_B, SUB_C, SUB_D, SUB_E, SUB_F]
        subs = [
            (session, f"tester{name.upper()}", f"Auftrag {name}",
             f"AUSGABE-{name}-F34: Subagent arbeitet.")
            for name, session in zip(names, sessions)
        ]
        self.seed_subs(subs)
        self.register_run("running")
        self.write_log(MAIN_MARKER_f34)
        self.open_output()
        columns = []
        for width in (1400, 900, 400):
            with self.subTest(viewport=width):
                self.set_viewport(width, 1000)
                self.open_output()
                self.wait_until(
                    lambda: all(self.card(session).count() == 1
                                for session in sessions),
                    timeout=20,
                    message=f"Nicht alle Subagenten bei {width} px vorhanden")
                layout = self.responsive_layout()
                self.assertTrue(layout["grid"]["shared"],
                                f"Kein gemeinsames Subraster bei {width} px")
                self.assertIsNotNone(layout["main"])
                for sub in layout["subs"]:
                    self.assertGreaterEqual(
                        sub["box"]["y"], layout["main"]["bottom"] - 2,
                        f"Ein Sub teilt bei {width} px die Mainzeile")
                    self.assertLessEqual(
                        sub["box"]["right"], layout["panel"]["right"] + 2,
                        f"Ein Sub ragt bei {width} px ueber das Panel hinaus")
                    self.assertLessEqual(
                        sub["scrollWidth"], sub["clientWidth"] + 2,
                        f"Eine Subkarte scrollt bei {width} px horizontal")
                    self.assertIn(
                        sub["logWhiteSpace"], ("pre-wrap", "break-spaces"),
                        f"Der Sublog bricht bei {width} px nicht um")
                    self.assertLessEqual(
                        sub["logScrollWidth"], sub["logClientWidth"] + 2,
                        f"Der Sublog laeuft bei {width} px horizontal ueber")
                self.assertLessEqual(
                    layout["docScrollWidth"], layout["docClientWidth"] + 2,
                    f"Die Seite scrollt bei {width} px horizontal")
                columns.append(len({round(sub["box"]["x"])
                                    for sub in layout["subs"]}))
        self.assertGreater(
            columns[0], columns[-1],
            f"Die Spaltenzahl bleibt beim Schmalerwerden gleich: {columns}")
        self.assertEqual(1, columns[-1],
                         f"Unter der Mindestbreite gibt es keine "
                         f"Einzelspalte: {columns}")
        self.assert_clean_page()

    def test_card_structure_and_padding(self):
        """Vorbedingung: laufende Subagenten A/B.

        Erwartung pro Karte: Name (``b.nv-out-sub-name`` = Agent), Rolle/
        Agent/Beschreibung (``span.nv-out-sub-role``), Zustand
        (``data-state="running"``, Text ``läuft``), Sitzung (``code.nv-out-
        sub-session``), Fokus-Knopf (``button[data-nv-sub-focus]``
        sichtbar), Log (``pre`` in der Karte: feste, an das Bildschirmlayout
        angepasste Höhe mit internem vertikalen Scroll), eigener
        Aufklappen-Knopf (``button[data-nv-log-
        expand][data-nv-log-target=...]``), einheitliche Innenabstände
        (alle vier Seiten gleich, > 0).
        """
        self.seed_live()
        self.open_output()
        for session, agent, description in (
                (SUB_A, "testerA", "Auftrag A"),
                (SUB_B, "testerB", "Auftrag B")):
            with self.subTest(card=session):
                card = self.card(session)
                card.wait_for(state="visible", timeout=20000)
                self.assertEqual(
                    agent, card.locator("b.nv-out-sub-name").first.inner_text())
                self.assertEqual(
                    description,
                    card.locator("span.nv-out-sub-role").first.inner_text())
                status = card.locator("span[data-nv-sub-state]").first
                self.assertEqual("running", status.get_attribute("data-state"))
                self.assertEqual("läuft", status.inner_text())
                session_code = card.locator("code.nv-out-sub-session").first
                self.assertEqual(session, session_code.inner_text())
                self.assertEqual(session, session_code.get_attribute("title"))
                self.assertEqual(
                    1, card.locator("button[data-nv-sub-focus]").count())
                focus = card.locator("button[data-nv-sub-focus]").first
                self.assertTrue(focus.is_visible())
                self.assert_fixed_window(
                    f"[data-nv-out-sub='{session}'] pre",
                    f"Subagentenprotokoll {session}")
                self.assertEqual(
                    1,
                    card.locator("button[data-nv-log-expand]"
                                 f"[data-nv-log-target='{session}']").count())
                padding = card.evaluate(
                    """node => [getComputedStyle(node).paddingTop,
                                getComputedStyle(node).paddingRight,
                                getComputedStyle(node).paddingBottom,
                                getComputedStyle(node).paddingLeft]""")
                values = [float(item.rstrip("px") or 0) for item in padding]
                self.assertTrue(
                    all(value > 0 for value in values),
                    f"Karte {session} hat leere Innenabstände: {padding}")
                self.assertEqual(
                    len(set(values)), 1,
                    f"Karte {session}: Innenabstände ungleich: {padding}")
        self.assert_clean_page()


class SubCardTest(F34OutputBrowserTest):
    def test_sub_card_expand_toggles(self):
        """Vorbedingung: laufender Subagent A.

        Aktion: ``button[data-nv-log-expand][data-nv-log-target="ses_f34_a"]``
        klicken, erneut.
        Erwartung: Aufklappen-Knopf wechselt ``aria-expanded`` false → true →
        false und zwischen „Alles anzeigen" und „Weniger anzeigen".
        """
        self.seed_live()
        self.open_output()
        card = self.card(SUB_A)
        card.wait_for(state="visible", timeout=20000)
        expand = card.locator(
            f"button[data-nv-log-expand][data-nv-log-target='{SUB_A}']").first
        expand.wait_for(state="visible", timeout=20000)
        self.assertEqual("false", expand.get_attribute("aria-expanded"))
        self.assertIn("Alles anzeigen", expand.inner_text())
        expand.click()
        self.wait_until(
            lambda: expand.get_attribute("aria-expanded") == "true",
            timeout=20,
            message="Der Aufklappen-Knopf meldet nicht aria-expanded=true")
        self.assertIn("Weniger anzeigen", expand.inner_text())
        expand.click()
        self.wait_until(
            lambda: expand.get_attribute("aria-expanded") == "false",
            timeout=20,
            message="Der Aufklappen-Knopf meldet nicht zurück auf "
                    "aria-expanded=false")
        self.assertIn("Alles anzeigen", expand.inner_text())
        self.assert_clean_page()


class ControlsTest(F34OutputBrowserTest):
    def test_control_block_placement_and_visibility_while_running(self):
        """Vorbedingung: laufender Lauf mit Hauptsession ``ses_f34_main``.

        Erwartung: Steuerblock oben: ``input[data-nv-steer]``,
        ``button[data-nv-action="steer"]`` („Anweisung senden") und
        ``button[data-nv-action="stop"]`` („Stoppen") sind sichtbar;
        ``button[data-nv-action="continue"]`` ist beim aktiven Lauf nicht
        sichtbar. DOM-Reihenfolge Statuszeile → Steuerblock → Protokoll.
        """
        self.seed_live()
        self.open_output()
        order = self.page.evaluate(
            """() => {
              const statusLine = document.querySelector(
                '[data-nv-out-summary]');
              const controls = document.querySelector('.nv-out-controls');
              const main = document.querySelector('[data-nv-out-main]');
              if (!statusLine || !controls || !main) return null;
              return {
                afterStatusLine: (statusLine.compareDocumentPosition(controls)
                  & Node.DOCUMENT_POSITION_FOLLOWING) !== 0,
                beforeLog: (controls.compareDocumentPosition(main)
                  & Node.DOCUMENT_POSITION_FOLLOWING) !== 0,
              };
            }""")
        self.assertIsNotNone(order, "Der Steuerblock wurde nicht gefunden")
        self.assertTrue(order["afterStatusLine"],
                        "Der Steuerblock steht nicht unter der Statuszeile")
        self.assertTrue(order["beforeLog"],
                        "Der Steuerblock steht unter dem Protokoll")
        for selector in ("input[data-nv-steer]",
                         "button[data-nv-action='steer']",
                         "button[data-nv-action='stop']"):
            with self.subTest(control=selector):
                node = self.page.locator(selector).first
                self.assertEqual(1, node.count(), f"{selector} fehlt")
                node.wait_for(state="visible", timeout=20000)
                self.assertTrue(node.is_visible(), f"{selector} nicht sichtbar")
        self.assertEqual(
            "Anweisung senden",
            self.page.locator("button[data-nv-action='steer']").first
            .inner_text())
        self.wait_until(
            lambda: not self.page.locator(
                "button[data-nv-action='continue']").first.is_visible(),
            message="Während eines aktiven Laufs wird Fortsetzen angeboten")
        self.assert_clean_page()

    def test_continue_context_when_run_is_stopped(self):
        """Vorbedingung: beendeter Lauf mit Hauptsession ``ses_f34_main``.

        Erwartung: ``button[data-nv-action="continue"]`` ist sichtbar und
        enabled, trägt die zum tatsächlichen Verhalten passende
        Beschriftung (kein nacktes „Fortsetzen“ für einen neuen Lauf),
        nennt die Sitzung im ``title`` und hat einen erklärenden
        ``small[data-nv-continue-hint]``. Der Stop-Knopf ist nicht sichtbar.
        """
        self.register_run("stopped")
        self.write_log(MAIN_MARKER_f34)
        self.seed_subs_ab()
        self.open_output()
        continue_button = self.page.locator(
            "button[data-nv-action='continue']").first
        continue_button.wait_for(state="visible", timeout=20000)
        self.assertIn(
            (continue_button.inner_text() or "").strip(),
            ("Fortsetzen", "Sitzung fortsetzen", "Nächstes Paket starten"),
            "Die Beschriftung passt nicht zum angebotenen Verhalten")
        # Nach einem Sprachwechsel-Rerender trägt der Knopf vorübergehend
        # den No-session-Zustand, bis pollAgents die Hauptsession liefert.
        self.wait_until(
            lambda: continue_button.is_enabled(),
            timeout=20,
            message="Fortsetzen ist bei beendetem Lauf deaktiviert")
        self.assertTrue(continue_button.is_enabled(),
                        "Fortsetzen ist bei beendetem Lauf deaktiviert")
        self.wait_until(
            lambda: MAIN_SESSION_f34 in (
                continue_button.get_attribute("title") or ""),
            timeout=20,
            message="Der title nennt die Sitzung nach dem Laden nicht")
        title = continue_button.get_attribute("title") or ""
        self.assertIn(MAIN_SESSION_f34, title,
                      f"Der title nennt die Sitzung nicht: {title!r}")
        hint = self.page.locator("small[data-nv-continue-hint]").first
        hint.wait_for(state="visible", timeout=20000)
        self.assertTrue(
            (hint.inner_text() or "").strip(),
            "Der erklärende Hinweis unter dem Fortsetzen-Knopf fehlt")
        self.wait_until(
            lambda: not self.page.locator(
                "button[data-nv-action='stop']").first.is_visible(),
            message="Der Stop-Knopf bleibt bei beendetem Lauf sichtbar")
        self.assert_clean_page()

    def seed_open_f1_ticket(self):
        """Offenes Paket F1 im Ticketspeicher (``.vibe/tickets.json``).

        Die Fortsetzen-Vorschau liest Pakete aus dem Ticketspeicher
        (GH-48); das ``TICKETS.md`` der Klasse ist ein Legacy-Ledger,
        das das Backend nicht mehr liest. Ohne diesen Eintrag meldet
        die Vorschau Modus ``none`` („Kein offenes Arbeitspaket
        bereit …“) statt ``resume`` auf F1.
        """
        record = {
            "id": "F1", "title": "Ausgabe", "type": "task",
            "state": "open", "description": "Test", "github": None,
            "pr_url": "", "commit": "", "test": "", "blocked_reason": "",
            "waiting_note": "", "priority": "", "dependencies": [],
            "sessions": [],
        }
        (self.project / ".vibe" / "tickets.json").write_text(
            json.dumps({"version": 1, "tickets": [record]},
                       ensure_ascii=False, indent=1) + "\n",
            encoding="utf-8")

    def test_continue_context_when_run_failed(self):
        """Vorbedingung: fehlgeschlagener Lauf mit Hauptsession
        ``ses_f34_main``.

        Erwartung: wie beim gestoppten Lauf ist
        ``button[data-nv-action="continue"]`` sichtbar und enabled, nennt
        die Sitzung im ``title``, trägt nach der Vorschau die
        Beschriftung „Sitzung fortsetzen“ und der erklärende
        ``small[data-nv-continue-hint]`` sagt nach der Vorschau (Modus
        ``resume`` auf das offene Paket F1), dass die bestehende Sitzung
        mit Bestätigungsdialog fortgesetzt wird. Der Stop-Knopf ist nicht
        sichtbar.
        """
        self.register_run("failed")
        self.write_log(MAIN_MARKER_f34)
        self.seed_subs_ab()
        self.seed_open_f1_ticket()
        self.open_output()
        continue_button = self.page.locator(
            "button[data-nv-action='continue']").first
        continue_button.wait_for(state="visible", timeout=20000)
        # Die Beschriftung folgt erst mit der Vorschau (GH-450); vor
        # ihrem Eintreffen trägt der Knopf vorübergehend „Fortsetzen“.
        # Nach einem Sprachwechsel-Rerender trägt der Knopf vorübergehend
        # den No-session-Zustand, bis pollAgents die Hauptsession liefert.
        self.wait_until(
            lambda: continue_button.is_enabled(),
            timeout=20,
            message="Fortsetzen ist nach einem fehlgeschlagenen Lauf "
                    "deaktiviert")
        self.assertTrue(continue_button.is_enabled(),
                        "Fortsetzen ist nach einem fehlgeschlagenen Lauf "
                        "deaktiviert")
        self.wait_until(
            lambda: MAIN_SESSION_f34 in (
                continue_button.get_attribute("title") or ""),
            timeout=20,
            message="Der title nennt die Sitzung nach dem Laden nicht")
        title = continue_button.get_attribute("title") or ""
        self.assertIn(MAIN_SESSION_f34, title,
                      f"Der title nennt die Sitzung nicht: {title!r}")
        hint = self.page.locator("small[data-nv-continue-hint]").first
        hint.wait_for(state="visible", timeout=20000)
        self.wait_until(
            lambda: hint.inner_text() ==
            "Setzt die bestehende Sitzung – mit Bestätigungsdialog und "
            "optionaler Anweisung – fort.",
            timeout=20,
            message="Der Fortsetzen-Hinweis zeigt nach der Vorschau nicht "
                    "die Erklärung für die fortgesetzte Sitzung")
        self.assertEqual(
            "Setzt die bestehende Sitzung – mit Bestätigungsdialog und "
            "optionaler Anweisung – fort.",
            hint.inner_text())
        self.assertEqual(
            "Sitzung fortsetzen", continue_button.inner_text())
        self.wait_until(
            lambda: not self.page.locator(
                "button[data-nv-action='stop']").first.is_visible(),
            message="Der Stop-Knopf bleibt nach einem fehlgeschlagenen "
                    "Lauf sichtbar")
        self.assert_clean_page()

    def test_continue_context_in_english_names_a_new_run(self):
        """Vorbedingung: beendeter Lauf mit Hauptsession, englische Sprache.

        Erwartung: ``small[data-nv-continue-hint]`` erklärt auf Englisch,
        dass nach der Vorschau (Modus ``resume`` auf das offene Paket F1)
        die bestehende Sitzung mit Bestätigungsdialog fortgesetzt wird;
        der ``title`` nennt weiterhin die Sitzung.
        """
        self.post_language("en")
        self.register_run("stopped")
        self.write_log(MAIN_MARKER_f34)
        self.seed_subs_ab()
        self.seed_open_f1_ticket()
        self.open_output()
        continue_button = self.page.locator(
            "button[data-nv-action='continue']").first
        continue_button.wait_for(state="visible", timeout=20000)
        # Nach dem Sprachwechsel-Rerender (GH-412) trägt der Knopf
        # vorübergehend den No-session-Titel, bis pollAgents die
        # Hauptsession aus /api/subagents liefert; auf den Endzustand warten.
        self.wait_until(
            lambda: MAIN_SESSION_f34 in (
                continue_button.get_attribute("title") or ""),
            timeout=20,
            message="Der title nennt die Sitzung nach dem Laden nicht")
        title = continue_button.get_attribute("title") or ""
        self.assertIn(MAIN_SESSION_f34, title,
                      f"Der title nennt die Sitzung nicht: {title!r}")
        hint = self.page.locator("small[data-nv-continue-hint]").first
        hint.wait_for(state="visible", timeout=20000)
        self.wait_until(
            lambda: hint.inner_text() ==
            "Resumes the existing session – with a confirmation dialog "
            "and optional instruction.",
            timeout=20,
            message="Der Fortsetzen-Hinweis zeigt nach der Vorschau im "
                    "englischen Modus nicht die Erklärung für die "
                    "fortgesetzte Sitzung")
        self.assertEqual(
            "Resumes the existing session – with a confirmation dialog "
            "and optional instruction.",
            hint.inner_text(),
            "Der Fortsetzen-Hinweis zeigt im englischen Modus nicht die "
            "Erklärung für die fortgesetzte Sitzung")
        self.assert_clean_page()

    def test_continue_disabled_without_session(self):
        """Vorbedingung: beendeter Lauf, Zustandsdatei ``{"session": ""}``.

        Erwartung: ``button[data-nv-action="continue"]`` ist trotz fehlender
        Sitzung sichtbar, aber disabled; der ``title`` meldet „Keine Sitzung –
        Fortsetzen nicht möglich."; ``small[data-nv-continue-hint]`` erklärt
        die fehlende Sitzung.
        """
        (self.log_dir / f"{PROJECT}.log.state.json").write_text(
            json.dumps({"session": "", "subagents": []}, ensure_ascii=False),
            encoding="utf-8")
        self.register_run("stopped")
        self.write_log(MAIN_MARKER_f34)
        self.open_output()
        continue_button = self.page.locator(
            "button[data-nv-action='continue']").first
        continue_button.wait_for(state="visible", timeout=20000)
        self.wait_until(
            lambda: continue_button.is_disabled(),
            timeout=20,
            message="Der Fortsetzen-Knopf ist ohne Sitzung nicht disabled")
        self.assertIn(
            "Keine Sitzung – Fortsetzen nicht möglich.",
            continue_button.get_attribute("title") or "")
        hint = self.page.locator("small[data-nv-continue-hint]").first
        hint.wait_for(state="visible", timeout=20000)
        self.assertIn(
            "Ohne Sitzung kann der Lauf nicht fortgesetzt werden.",
            hint.inner_text())
        self.assert_clean_page()


class RunStateControlTest(F34OutputBrowserTest):
    """GH-139: Sichtbarkeit und Größe von Fortsetzen/Stoppen nach Laufzustand."""

    ACTIVE_STATES = ("starting", "running")
    INACTIVE_STATES = ("finished", "stopped", "paused", "failed", "ended",
                       "blocked")

    def seed_state(self, state):
        """Genau einen Registereintrag mit dem gewünschten Zustand anlegen."""
        (self.log_dir / "runs.json").unlink(missing_ok=True)
        if state is not None:
            self.register_run(state)
        self.write_log(MAIN_MARKER_f34)
        self.seed_subs_ab()

    def assert_control_visibility(self, continue_visible, stop_visible):
        continue_button = self.page.locator(
            "button[data-nv-action='continue']").first
        stop_button = self.page.locator(
            "button[data-nv-action='stop']").first
        for node, expected, label in (
                (continue_button, continue_visible, "Fortsetzen"),
                (stop_button, stop_visible, "Stoppen")):
            with self.subTest(control=label, expected=expected):
                if expected:
                    node.wait_for(state="visible", timeout=20000)
                else:
                    self.wait_until(
                        lambda node=node: node.count() == 0
                        or not node.is_visible(),
                        timeout=20,
                        message=f"{label} ist entgegen dem Laufzustand sichtbar")

    def test_stop_visible_while_active_and_continue_visible_when_interrupted(self):
        """GH-139 AK1/AK2: genau eine der beiden Aktionen je Laufzustand.

        Vorbedingung: nacheinander jeder Registry-Zustand (aktiv:
        ``starting``/``running``; beendet oder unterbrochen: ``finished``,
        ``stopped``, ``paused``, ``failed``, ``ended``, ``blocked``) sowie
        ein Laufregister ohne Eintrag.
        Erwartung: Bei aktiven Zuständen nur Stoppen sichtbar, bei allen
        übrigen Zuständen nur Fortsetzen.
        """
        cases = [(state, False, True) for state in self.ACTIVE_STATES]
        cases += [(state, True, False) for state in self.INACTIVE_STATES]
        cases += [(None, True, False)]
        for state, continue_visible, stop_visible in cases:
            with self.subTest(state=state):
                self.seed_state(state)
                self.open_output()
                self.assert_control_visibility(continue_visible, stop_visible)
                self.assert_clean_page()

    def button_geometry(self, action):
        """Gemessene Größe des Knopfes und seiner Steuerzeilen-Container."""
        return self.page.evaluate(
            """(action) => {
              const panel = document.querySelector(
                "section[data-nv-ppanel='output']") || document;
              const node = panel.querySelector(
                'button[data-nv-action="' + action + '"]');
              const actions = panel.querySelector('.nv-out-actions');
              const controls = panel.querySelector('.nv-out-controls');
              if (!node || !actions || !controls) return null;
              const box = (element) => {
                const rect = element.getBoundingClientRect();
                return {width: rect.width, height: rect.height};
              };
              return {button: box(node), actions: box(actions),
                      controls: box(controls)};
            }""", action)

    def test_continue_and_stop_are_compact_and_have_the_same_size(self):
        """GH-139 AK3: beide Aktionen gleich groß und nicht breitenfüllend.

        Vorbedingung: derselbe Output-View einmal mit aktivem, einmal mit
        beendetem Lauf (die Knöpfe schließen sich gegenseitig aus).
        Erwartung: ``button[data-nv-action="stop"]`` und
        ``button[data-nv-action="continue"]`` haben dieselbe gerenderte
        Breite und Höhe; keiner spannt die Steuerzeile aus.
        """
        self.seed_state("running")
        self.open_output()
        stop = self.page.locator("button[data-nv-action='stop']").first
        stop.wait_for(state="visible", timeout=20000)
        running = self.button_geometry("stop")

        self.seed_state("stopped")
        self.page.reload()
        self.page.locator("section[data-nv-out-main-wrap]").wait_for(
            state="visible", timeout=25000)
        continue_button = self.page.locator(
            "button[data-nv-action='continue']").first
        continue_button.wait_for(state="visible", timeout=20000)
        stopped = self.button_geometry("continue")

        for label, geometry in (("Stoppen (laufend)", running),
                                ("Fortsetzen (gestoppt)", stopped)):
            with self.subTest(control=label):
                self.assertIsNotNone(geometry, f"{label} wurde nicht gefunden")
                self.assertGreater(geometry["button"]["width"], 0,
                                   f"{label} hat keine Breite")
                self.assertGreater(geometry["button"]["height"], 0,
                                   f"{label} hat keine Höhe")
                self.assertLess(
                    geometry["button"]["width"],
                    geometry["controls"]["width"] - 20,
                    f"{label} spannt die Steuerzeile aus: {geometry!r}")
                self.assertLessEqual(
                    geometry["button"]["width"],
                    geometry["actions"]["width"] + 1,
                    f"{label} ragt aus dem Aktionsbereich heraus: {geometry!r}")
        self.assertAlmostEqual(
            running["button"]["width"], stopped["button"]["width"], delta=1,
            msg=f"Unterschiedliche Knopfbreiten: {running!r} / {stopped!r}")
        self.assertAlmostEqual(
            running["button"]["height"], stopped["button"]["height"], delta=1,
            msg=f"Unterschiedliche Knophöhen: {running!r} / {stopped!r}")
        self.assert_clean_page()


class ResumeTest(F34OutputBrowserTest):
    """Fortsetzen in der Ausgabe: Kontextzeile und Bestätigungsdialog.

    Beide Einstiege der Ausgabe (``continue`` für die erfasste Sitzung und
    ``session-resume`` je beendeter Sitzung) starten nur nach Bestätigung
    im Dialog mit Zielpaket, Modus und optionaler Anschluss-Anweisung.
    """

    def _seed_resume_tickets(self):
        record = {
            "id": PKG_ID, "title": "F34-Weiterpaket", "type": "task",
            "state": "open", "description": "", "github": None,
            "pr_url": "", "commit": "", "test": "", "blocked_reason": "",
            "waiting_note": "", "priority": "", "dependencies": [],
            "sessions": [SES_RESUME],
        }
        (self.project / ".vibe" / "tickets.json").write_text(
            json.dumps({"version": 1, "tickets": [record]},
                       ensure_ascii=False, indent=1) + "\n",
            encoding="utf-8")

    def _seed_resume_session(self):
        now = int(time.time())
        entry = {
            "session": SES_RESUME,
            "first_seen": now - 120,
            "last_seen": now - 60,
            "project": str(self.project.resolve()),
            "name": PROJECT,
            "run_id": "",
            "agent": MAIN_AGENT,
            "harness": "opencode",
            "package_id": PKG_ID,
        }
        (self.log_dir / "sessions.json").write_text(
            json.dumps({"limit": 5, "sessions": [entry]},
                       ensure_ascii=False, indent=1) + "\n",
            encoding="utf-8")

    def _stub_preview(self):
        self.page.route(
            "**/api/continue-preview*",
            lambda route: route.fulfill(
                status=200, content_type="application/json",
                body=json.dumps({
                    "ok": True, "mode": "resume",
                    "session": SES_RESUME,
                    "package": {"id": PKG_ID, "title": "F34-Weiterpaket"},
                    "session_package": {
                        "id": PKG_ID, "title": "F34-Weiterpaket"},
                    "message": ""}, ensure_ascii=False)))

    def _stub_post(self, pattern, records):
        def handler(route):
            records.append(json.loads(route.request.post_data or "{}"))
            route.fulfill(
                status=200, content_type="application/json",
                body=json.dumps({"ok": True, "message": "START-OK-4711"}))

        self.page.route(pattern, handler)

    def _dialog(self):
        dialog = self.page.locator("[data-nv-resume-dialog]").first
        dialog.wait_for(state="visible", timeout=20000)
        return dialog

    def _dialog_closed(self):
        dialog = self.page.locator("[data-nv-resume-dialog]")
        return dialog.count() == 0 or not dialog.first.is_visible()

    def test_resume_button_with_context(self):
        """Vorbedingung: beendeter Lauf (``--state stopped``);
        ``sessions.json`` mit Eintrag Paket ``F34-Ticket-4711``, Sitzung
        ``ses_f34_resume``; das Zielpaket ist offen und trägt die Session.

        Erwartung: ``section[data-nv-out-resume]`` sichtbar;
        ``button[data-nv-action="session-resume"]`` sichtbar im
        ``div.nv-out-resume-row`` mit der Beschriftung „Sitzung
        fortsetzen“: der Zeilenkontext meldet Paket und Sitzung (``<b>``),
        eine Erklärung liegt im ``<small>``; der ``title`` des Knopfes
        meldet Paket und Sitzung.
        """
        self.register_run(state="stopped")
        self._seed_resume_tickets()
        self._seed_resume_session()
        self.open_output()
        resume = self.page.locator("section[data-nv-out-resume]").first
        resume.wait_for(state="visible", timeout=20000)
        self.assertEqual(
            1, resume.locator("button[data-nv-action='session-resume']").count())
        button = resume.locator(
            "button[data-nv-action='session-resume']").first
        button.wait_for(state="visible", timeout=20000)
        self.assertTrue(button.is_visible())
        self.assertEqual(
            "Sitzung fortsetzen", (button.inner_text() or "").strip())
        row = resume.locator("div.nv-out-resume-row").first
        row.wait_for(state="visible", timeout=20000)
        row_text = row.inner_text()
        self.assertIn(PKG_ID, row_text)
        self.assertIn(SES_RESUME, row_text)
        context_b = row.locator("b").first.inner_text()
        self.assertIn(PKG_ID, context_b,
                      f"Kontext {context_b!r} meldet kein Paket")
        self.assertIn(SES_RESUME, context_b,
                      f"Kontext {context_b!r} meldet keine Sitzung")
        self.assertEqual(1, row.locator("small").count())
        self.assertTrue(
            (row.locator("small").first.inner_text() or "").strip(),
            "Die Erklärung in der Resume-Zeile fehlt")
        title = button.get_attribute("title") or ""
        self.assertIn(PKG_ID, title, f"Title {title!r} meldet kein Paket")
        self.assertIn(SES_RESUME, title,
                      f"Title {title!r} meldet keine Sitzung")
        self.assert_clean_page()

    def test_resume_rows_disabled_when_resume_not_supported_by_harness(self):
        """``resume_supported`` ist falsch (gewählter Harness kann nicht
        fortsetzen): Auch Zeilen, die noch resume melden, und eine Zeile
        mit Modus ``unavailable`` rendern eine deaktivierte Schaltfläche
        „Fortsetzen“, deren Tooltip erklärt, dass Fortsetzen mit dem
        gewählten Harness nicht möglich ist — kein aktiv beworbener
        Start."""
        self.register_run(state="stopped")

        def row(session, mode, target):
            return {
                "session": session, "project": str(self.project.resolve()),
                "name": PROJECT, "run_id": "", "agent": MAIN_AGENT,
                "harness": "opencode", "package_id": PKG_ID,
                "first_seen": int(time.time()) - 120,
                "last_seen": int(time.time()) - 60,
                "state": "stopped", "state_label": "gestoppt",
                "resume_mode": mode, "target_package": target,
            }

        target = {"id": PKG_ID, "title": "F34-Weiterpaket"}
        payload = {
            "ok": True, "running": False, "resume_supported": False,
            "limit": 5,
            "sessions": [
                row(SES_RESUME, "resume", target),
                row("ses_f34_resume_b", "unavailable", None),
            ],
        }

        def handler(route):
            if route.request.method != "GET":
                route.continue_()
                return
            route.fulfill(
                status=200, content_type="application/json",
                body=json.dumps(payload, ensure_ascii=False))

        self.page.route("**/api/sessions*", handler)
        self.open_output()
        resume = self.page.locator("section[data-nv-out-resume]").first
        resume.wait_for(state="visible", timeout=20000)
        buttons = resume.locator("button[data-nv-action='session-resume']")
        self.wait_until(
            lambda: buttons.count() == 2, timeout=20,
            message="Die gestubbten Sitzungszeilen erscheinen nicht: "
                    + str(buttons.count()))
        for session in (SES_RESUME, "ses_f34_resume_b"):
            with self.subTest(session=session):
                button = resume.locator(
                    f"button[data-nv-action='session-resume']"
                    f"[data-nv-session='{session}']").first
                title = button.get_attribute("title") or ""
                self.assertTrue(
                    button.is_disabled(),
                    f"Session {session}: Fortsetzen ist aktiviert, obwohl "
                    f"resume_supported falsch ist (Beschriftung "
                    f"{(button.inner_text() or '').strip()!r}, "
                    f"Tooltip {title!r})")
                self.assertEqual(
                    "Fortsetzen", (button.inner_text() or "").strip(),
                    f"Session {session}: deaktivierte Schaltfläche muss "
                    "„Fortsetzen“ heißen")
                self.assertRegex(
                    title,
                    re.compile(
                        r"nicht möglich|kein fortsetzen|nicht fortsetzbar"
                        r"|harness|print-modus", re.I),
                    f"Session {session}: Tooltip erklärt die "
                    f"Harness-Grenze nicht: {title!r}")
        self.assert_clean_page()

    def test_session_resume_cancel_opens_dialog_without_post(self):
        """Klick auf ``session-resume`` öffnet den Dialog mit Zielpaket und
        Session; Abbruch sendet keinen Start-POST."""
        self.register_run(state="stopped")
        self._seed_resume_tickets()
        self._seed_resume_session()
        self._stub_preview()
        records = []
        self._stub_post("**/api/sessions", records)
        self.open_output()
        button = self.page.locator(
            "section[data-nv-out-resume] "
            "button[data-nv-action='session-resume']").first
        button.wait_for(state="visible", timeout=20000)
        button.click()
        dialog = self._dialog()
        target = dialog.locator("[data-nv-resume-target]").first
        self.assertIn(PKG_ID, target.inner_text())
        self.assertIn("F34-Weiterpaket", target.inner_text())
        self.assertIn(
            SES_RESUME,
            dialog.locator("[data-nv-resume-mode]").first.inner_text())
        self.assertEqual([], records)
        dialog.locator("[data-nv-resume-instruction]").first.fill(
            "Bitte nicht senden")
        dialog.locator("button[data-nv-action='resume-cancel']").first.click()
        self.wait_until(
            lambda: self._dialog_closed(),
            timeout=20,
            message="Der Dialog bleibt nach Abbruch sichtbar")
        self.assertEqual([], records, "Abbruch hat einen Start gesendet")
        self.assert_clean_page()

    def test_session_resume_confirm_sends_trimmed_instruction(self):
        """Bestätigung sendet ``/api/sessions`` mit Name, Aktion, voller
        Session und getrimmter Anweisung."""
        self.register_run(state="stopped")
        self._seed_resume_tickets()
        self._seed_resume_session()
        self._stub_preview()
        records = []
        self._stub_post("**/api/sessions", records)
        self.open_output()
        button = self.page.locator(
            "section[data-nv-out-resume] "
            "button[data-nv-action='session-resume']").first
        button.wait_for(state="visible", timeout=20000)
        button.click()
        dialog = self._dialog()
        self.assertEqual([], records)
        dialog.locator("[data-nv-resume-instruction]").first.fill(
            "  Bitte zuerst die Ausgabe prüfen  ")
        dialog.locator(
            "button[data-nv-action='resume-confirm']").first.click()
        self.wait_until(
            lambda: len(records) == 1,
            timeout=20,
            message="Die Bestätigung sendet keinen Start: " + repr(records))
        self.assertEqual(PROJECT, records[0].get("name"), records)
        self.assertEqual("continue", records[0].get("action"), records)
        self.assertEqual(SES_RESUME, records[0].get("session"), records)
        self.assertEqual(
            "Bitte zuerst die Ausgabe prüfen",
            records[0].get("instruction"), records)
        self.assert_clean_page()

    def test_continue_cancel_opens_dialog_without_post(self):
        """Auch der ``continue``-Knopf der Ausgabe fragt zuerst: Dialog mit
        Ziel und erfasster Session, Abbruch ohne ``/api/continue``."""
        self.register_run(state="stopped")
        self.write_log(MAIN_MARKER_f34)
        self.seed_subs_ab()
        self._seed_resume_tickets()
        self._stub_preview()
        records = []
        self._stub_post("**/api/continue", records)
        self.open_output()
        button = self.page.locator(
            "button[data-nv-action='continue']").first
        button.wait_for(state="visible", timeout=20000)
        button.click()
        dialog = self._dialog()
        target = dialog.locator("[data-nv-resume-target]").first
        self.assertIn(PKG_ID, target.inner_text())
        self.assertIn("F34-Weiterpaket", target.inner_text())
        self.assertEqual([], records)
        dialog.locator(
            "button[data-nv-action='resume-cancel']").first.click()
        self.wait_until(
            lambda: self._dialog_closed(),
            timeout=20,
            message="Der Dialog bleibt nach Abbruch sichtbar")
        self.assertEqual([], records, "Abbruch hat einen Start gesendet")
        self.assert_clean_page()

    def test_continue_confirm_sends_trimmed_instruction(self):
        """Bestätigung des ``continue``-Dialogs sendet ``/api/continue``
        mit Name und getrimmter Anweisung."""
        self.register_run(state="stopped")
        self.write_log(MAIN_MARKER_f34)
        self.seed_subs_ab()
        self._seed_resume_tickets()
        self._stub_preview()
        records = []
        self._stub_post("**/api/continue", records)
        self.open_output()
        button = self.page.locator(
            "button[data-nv-action='continue']").first
        button.wait_for(state="visible", timeout=20000)
        button.click()
        dialog = self._dialog()
        self.assertEqual([], records)
        dialog.locator("[data-nv-resume-instruction]").first.fill(
            "  Danach bitte nur die Ausgabe prüfen  ")
        dialog.locator(
            "button[data-nv-action='resume-confirm']").first.click()
        self.wait_until(
            lambda: len(records) == 1,
            timeout=20,
            message="Die Bestätigung sendet kein /api/continue: "
                    + repr(records))
        self.assertEqual(PROJECT, records[0].get("name"), records)
        self.assertEqual(
            "Danach bitte nur die Ausgabe prüfen",
            records[0].get("instruction"), records)
        self.assert_clean_page()


class PageOverflowTest(F34OutputBrowserTest):
    def test_no_horizontal_overflow_at_1280(self):
        """Vorbedingung: Viewport 1280 px × 1000, laufender Lauf, Subagenten
        A/B.

        Erwartung: ``documentElement.scrollWidth <=
        documentElement.clientWidth + 1`` — die Seite läuft nicht
        horizontal über (wahrend beabsichtigte Überläufe in
        ``overflow-x: auto``-Containern der Zusammenfassung abgefangen werden).
        """
        self.set_viewport(1280, 1000)
        self.seed_live()
        self.open_output()
        main = self.page.locator("[data-nv-out-main]").first
        main.wait_for(state="visible", timeout=20000)
        summary = self.page.locator("div[data-nv-out-summary]").first
        summary.wait_for(state="visible", timeout=20000)
        self.wait_until(
            lambda: summary.locator("[data-nv-out-summary-row]").count() >= 3,
            timeout=20, message="Nicht alle Zusammenfassungszeilen geladen")
        metrics = self.page.evaluate(
            """() => ({
              docScrollWidth: document.documentElement.scrollWidth,
              docClientWidth: document.documentElement.clientWidth,
            })""")
        self.assertLessEqual(
            metrics["docScrollWidth"], metrics["docClientWidth"] + 1,
            f"Die Seite läuft horizontal über: {metrics}")
        self.assert_clean_page()



class OutputCardBehaviorTest(F34OutputBrowserTest):
    """Nova-Ausgabe: Nachführverhalten, Kartenraster, Kartenstil und Statuszeile."""

    MAIN_STAY = "NACHFUEHREN-OBEN-PROTOKOLL"
    MAIN_LATER = "NACHFUEHREN-SPAETER-PROTOKOLL"
    MAIN_FOLLOW = "NACHFUEHREN-NACH-BOTTOM-PROTOKOLL"
    SUB_STAY = "NACHFUEHREN-OBEN-SUBAGENT"
    SUB_LATER = "NACHFUEHREN-SPAETER-SUBAGENT"
    SUB_FOLLOW = "NACHFUEHREN-NACH-BOTTOM-SUBAGENT"

    LOG_METRICS_JS = """node => ({
      scrollTop: node.scrollTop,
      scrollHeight: node.scrollHeight,
      clientHeight: node.clientHeight,
      text: node.textContent || '',
    })"""

    CARD_LAYOUT_JS = """() => {
      const panel = document.querySelector("section[data-nv-ppanel='output']");
      const main = document.querySelector("section[data-nv-out-main-wrap]");
      const subs = Array.from(document.querySelectorAll("[data-nv-out-sub]"));
      const box = node => {
        const rect = node.getBoundingClientRect();
        return {
          x: rect.x, y: rect.y, width: rect.width, height: rect.height,
          right: rect.right, bottom: rect.bottom,
        };
      };
      const container = document.querySelector("[data-nv-out-subs]");
      const gridAncestor = node => {
        let current = node ? node.parentElement : null;
        while (current && current !== panel) {
          if (getComputedStyle(current).display === 'grid') return current;
          current = current.parentElement;
        }
        return null;
      };
      const mainGrid = gridAncestor(main);
      const subGrids = subs.map(gridAncestor);
      const grid = {
        shared: !!mainGrid && subGrids.length > 0
          && subGrids.every(node => node === mainGrid),
        columns: mainGrid ? getComputedStyle(mainGrid).gridTemplateColumns
          .trim().split(/\\s+/).filter(Boolean).length : 0,
      };
      return {
        panel: panel ? box(panel) : null,
        main: main ? box(main) : null,
        subs: subs.map(box),
        container: container ? {
          box: box(container),
          scrollWidth: container.scrollWidth,
          clientWidth: container.clientWidth,
        } : null,
        grid: grid,
        docScrollWidth: document.documentElement.scrollWidth,
        docClientWidth: document.documentElement.clientWidth,
      };
    }"""

    CARD_STYLE_JS = """() => {
      const inline = node => node ? node.getAttribute('style') || '' : null;
      const cards = Array.from(document.querySelectorAll("[data-nv-out-sub]"));
      const probe = document.createElement('div');
      probe.style.display = 'flex';
      document.body.append(probe);
      const tokenGaps = ['--nv-space-1', '--nv-space-2', '--nv-space-3',
        '--nv-space-4', '--nv-space-5', '--nv-space-6'].map(name => {
          probe.style.gap = 'var(' + name + ')';
          return getComputedStyle(probe).gap;
        });
      probe.remove();
      const styleOf = node => {
        const style = getComputedStyle(node);
        return {
          display: style.display,
          flexWrap: style.flexWrap,
          alignItems: style.alignItems,
          gap: style.gap,
          padding: style.paddingTop,
          radius: style.borderTopLeftRadius,
          background: style.backgroundColor,
          border: style.borderTopColor,
          overflowY: style.overflowY,
          whiteSpace: style.whiteSpace,
        };
      };
      const first = cards[0];
      const firstHead = first ? first.querySelector('.nv-out-sub-head') : null;
      const firstLog = first ? first.querySelector('pre') : null;
      return {
        mainInline: inline(document.querySelector(
          'section[data-nv-out-main-wrap]')),
        mainHeadInline: inline(document.querySelector('.nv-out-main-head')),
        mainLogInline: inline(document.querySelector('pre[data-nv-out-main]')),
        subsInline: inline(document.querySelector('[data-nv-out-subs]')),
        cards: cards.map(card => ({
          card: inline(card),
          head: inline(card.querySelector('.nv-out-sub-head')),
          log: inline(card.querySelector('pre')),
        })),
        tokenGaps: tokenGaps,
        mainStyle: styleOf(document.querySelector(
          'section[data-nv-out-main-wrap]')),
        mainHeadStyle: styleOf(document.querySelector('.nv-out-main-head')),
        mainLogStyle: styleOf(document.querySelector('pre[data-nv-out-main]')),
        cardStyle: first ? styleOf(first) : null,
        cardHeadStyle: firstHead ? styleOf(firstHead) : null,
        cardLogStyle: firstLog ? styleOf(firstLog) : null,
      };
    }"""

    STATUS_LABEL_JS = """() => {
      const panel = document.querySelector("section[data-nv-ppanel='output']");
      if (!panel) return ['Ausgabe-Panel fehlt'];
      const ownText = node => Array.from(node.childNodes)
        .filter(child => child.nodeType === Node.TEXT_NODE)
        .map(child => (child.textContent || '').trim()).join(' ').trim();
      return Array.from(panel.querySelectorAll('*')).map(ownText).filter(text =>
        /^Hauptagent:\\s*\\S/.test(text)
        || /^\\d+\\s*Subagenten$/.test(text)
        || /^Keine laufenden Subagenten\\.$/.test(text));
    }"""

    def append_main_line(self, marker):
        with (self.log_dir / f"{PROJECT}.log").open(
                "a", encoding="utf-8") as handle:
            handle.write(marker + "\n")

    def long_output(self, marker):
        return "\n".join([marker] + [
            f"Zeile {index:03d} des Subagenten mit fortlaufendem Text."
            for index in range(60)])

    def log_metrics(self, selector):
        return self.page.eval_on_selector(selector, self.LOG_METRICS_JS)

    def set_log_scroll(self, selector, offset):
        self.page.eval_on_selector(
            selector, "node => { node.scrollTop = %d; }" % offset)

    def log_at_bottom(self, metrics):
        return metrics["scrollHeight"] - metrics["scrollTop"] \
            - metrics["clientHeight"] <= 2

    def wait_for_log_marker(self, selector, marker, timeout=25):
        self.wait_until(
            lambda: marker in self.log_metrics(selector)["text"],
            timeout=timeout,
            message=f"Die neue Protokollzeile {marker!r} kam nicht an")

    def test_main_log_holds_reader_position_until_bottom_is_reached(self):
        """Vorbedingung: laufender Lauf mit überlangem Hauptprotokoll.

        Aktion: Das Protokoll wird auf eine Position oberhalb des Fußes
        gescrollt; dann kommt eine neue Zeile per Livestream hinzu. Danach
        wird ans Ende gescrollt und erneut eine Zeile angehängt.

        Erwartung: Die erste Zeile erscheint, die Scrollposition bleibt
        unverändert; nach dem Rückkehr zum Fuß folgt das Protokoll der
        zweiten Zeile automatisch nach unten.
        """
        self.seed_live()
        self.open_output()
        selector = "pre[data-nv-out-main]"
        log = self.page.locator(selector).first
        log.wait_for(state="visible", timeout=20000)
        self.wait_until(
            lambda: self.log_metrics(selector)["scrollHeight"]
            > self.log_metrics(selector)["clientHeight"] + 200,
            timeout=20, message="Das Hauptprotokoll ist nicht scrollbar")

        self.set_log_scroll(selector, 120)
        before = self.log_metrics(selector)
        self.assertGreaterEqual(
            before["scrollTop"], 100,
            "Die Testscrollposition im Hauptprotokoll konnte nicht gesetzt "
            "werden: " + repr(before))

        self.append_main_line(self.MAIN_STAY)
        self.wait_for_log_marker(selector, self.MAIN_STAY)
        held = self.log_metrics(selector)
        self.assertGreater(
            held["scrollHeight"], before["scrollHeight"],
            "Das Hauptprotokoll ist nicht gewachsen")
        self.assertLessEqual(
            abs(held["scrollTop"] - before["scrollTop"]), 6,
            "Das Hauptprotokoll hat die Leseposition verlassen: von "
            f"{before['scrollTop']} auf {held['scrollTop']} px")

        self.set_log_scroll(selector, self.log_metrics(selector)["scrollHeight"])
        bottom = self.log_metrics(selector)
        self.assertTrue(self.log_at_bottom(bottom),
                        "Das Hauptprotokoll steht nicht am Fuß: " + repr(bottom))
        self.append_main_line(self.MAIN_FOLLOW)
        self.wait_for_log_marker(selector, self.MAIN_FOLLOW)
        after = self.log_metrics(selector)
        self.assertTrue(
            self.log_at_bottom(after),
            "Das Hauptprotokoll folgt am Fuß nicht nach: " + repr(after))
        self.assert_clean_page()

    def test_subagent_log_holds_reader_position_until_bottom_is_reached(self):
        """Vorbedingung: laufender Subagent A mit überlanger Ausgabe.

        Aktion: Die Karte wird oberhalb des Fußes gescrollt; die
        Zustandsdatei liefert eine längere Ausgabe. Danach wird ans Ende
        gescrollt und erneut eine längere Ausgabe geladen.

        Erwartung: Die neue Ausgabe erscheint, die Scrollposition bleibt
        unverändert; vom Fuß aus folgt die Karte der nächsten Ausgabe.
        """
        first = self.long_output(self.SUB_STAY)
        self.seed_subs([
            (SUB_A, "testerA", "Auftrag A", first),
            (SUB_B, "testerB", "Auftrag B", "AUSGABE-B-F34: Subagent B."),
        ])
        self.register_run("running")
        self.write_log(MAIN_MARKER_f34)
        self.open_output()
        selector = "[data-nv-out-sub='%s'] pre" % SUB_A
        log = self.page.locator(selector).first
        log.wait_for(state="visible", timeout=20000)
        self.wait_until(
            lambda: self.log_metrics(selector)["scrollHeight"]
            > self.log_metrics(selector)["clientHeight"] + 200,
            timeout=20, message="Das Subagentenprotokoll ist nicht scrollbar")

        self.set_log_scroll(selector, 120)
        before = self.log_metrics(selector)
        self.assertGreaterEqual(
            before["scrollTop"], 100,
            "Die Testscrollposition im Subagentenprotokoll konnte nicht "
            "gesetzt werden: " + repr(before))

        longer = self.long_output(self.SUB_STAY) + "\n" + self.SUB_LATER
        self.seed_subs([
            (SUB_A, "testerA", "Auftrag A", longer),
            (SUB_B, "testerB", "Auftrag B", "AUSGABE-B-F34: Subagent B."),
        ])
        self.wait_for_log_marker(selector, self.SUB_LATER, timeout=30)
        held = self.log_metrics(selector)
        self.assertGreater(
            held["scrollHeight"], before["scrollHeight"],
            "Die Subagentenausgabe ist nicht gewachsen")
        self.assertLessEqual(
            abs(held["scrollTop"] - before["scrollTop"]), 6,
            "Das Subagentenprotokoll hat die Leseposition verlassen: von "
            f"{before['scrollTop']} auf {held['scrollTop']} px")

        self.set_log_scroll(selector, self.log_metrics(selector)["scrollHeight"])
        bottom = self.log_metrics(selector)
        self.assertTrue(self.log_at_bottom(bottom),
                        "Das Subagentenprotokoll steht nicht am Fuß: "
                        + repr(bottom))
        longest = longer + "\n" + self.SUB_FOLLOW
        self.seed_subs([
            (SUB_A, "testerA", "Auftrag A", longest),
            (SUB_B, "testerB", "Auftrag B", "AUSGABE-B-F34: Subagent B."),
        ])
        self.wait_for_log_marker(selector, self.SUB_FOLLOW, timeout=30)
        after = self.log_metrics(selector)
        self.assertTrue(
            self.log_at_bottom(after),
            "Das Subagentenprotokoll folgt am Fuß nicht nach: " + repr(after))
        self.assert_clean_page()

    def test_agent_cards_use_viewport_width_without_horizontal_overflow(self):
        """Vorbedingung: laufender Lauf mit zwei Subagenten.

        Aktion: Bei 1400, 900 und 400 px werden Mainfenster, Subfenster,
        Raster, Panel und Dokument ausgemessen.

        Erwartung: Das Mainfenster steht in einer eigenen Zeile ueber der
        gesamten verfuegbaren Breite; alle Subfenster liegen darunter in einem
        gemeinsamen Raster. Bei jeder Breite bleibt alles innerhalb des
        Panels; das Dokument und das Raster erzeugen keine horizontale
        Scrollleiste, und auch bei 400 px behalten die Fenster Breite.
        """
        self.seed_live()
        self.open_output()
        for width in (1400, 900, 400):
            with self.subTest(viewport=width):
                self.set_viewport(width, 900)
                self.open_output()
                self.wait_until(
                    lambda: self.card(SUB_A).count() == 1
                    and self.card(SUB_B).count() == 1,
                    timeout=20,
                    message="Die Subagenten-Karten fehlen bei "
                            f"{width} px")
                layout = self.responsive_layout()
                self.assertIsNotNone(layout["main"],
                                     f"Mainfenster fehlt bei {width} px")
                self.assertEqual(2, len(layout["subs"]),
                                 f"Subfenster fehlen bei {width} px")
                self.assertTrue(
                    layout["grid"]["shared"],
                    f"Die Subfenster teilen bei {width} px kein Raster")
                self.assertGreaterEqual(
                    layout["main"]["width"], layout["panel"]["width"] * 0.85,
                    f"Das Mainfenster nutzt bei {width} px nicht die "
                    "verfuegbare Breite: " + repr(layout["main"]))
                for sub in layout["subs"]:
                    self.assertGreater(sub["box"]["width"], 0)
                    self.assertGreaterEqual(
                        sub["box"]["y"], layout["main"]["bottom"] - 2,
                        f"Ein Subfenster teilt bei {width} px die Mainzeile")
                    self.assertLessEqual(
                        sub["box"]["right"], layout["panel"]["right"] + 2,
                        f"Ein Subfenster ragt bei {width} px ueber das "
                        "Panel hinaus")
                self.assertLessEqual(
                    layout["docScrollWidth"], layout["docClientWidth"] + 2,
                    f"Die Seite laeuft bei {width} px horizontal ueber")
        self.assert_clean_page()

    def test_main_output_window_has_fixed_height_when_output_grows(self):
        """Vorbedingung: laufender Lauf mit kurzem Hauptprotokoll.

        Aktion: Weitere 60 Zeilen werden per Livestream angehaengt; die
        Fensterhoehe wird vorher und nachher gemessen.

        Erwartung: Das Hauptausgabefenster behaelteine feste Hoehe, waehrend
        sein Inhalt waechst (scrollHeight steigt); es scrollt vertikal im
        Fenster statt Hoehe oder Seite wachsen zu lassen.
        """
        short = "KURZ-FESTE-HOEHE-HAUPT-4711"
        marker = "WACHS-FESTE-HOEHE-HAUPT-4711"
        self.register_run("running")
        self.write_log(*([short] + [
            f"Zeile {index:02d} mit kurzem Hauptprotokoll."
            for index in range(1, 8)]))
        self.seed_subs([])
        self.open_output()
        selector = "pre[data-nv-out-main]"
        self.page.locator(selector).first.wait_for(
            state="visible", timeout=20000)
        self.wait_for_log_marker(selector, short)
        self.page.wait_for_timeout(300)
        before = self.window_height(selector)
        self.assertIsNotNone(before)
        self.assertGreater(before["height"], 80)

        with (self.log_dir / f"{PROJECT}.log").open(
                "a", encoding="utf-8") as handle:
            handle.write(marker + "\n")
            for index in range(60):
                handle.write(
                    f"Zeile {index:02d} des nachgeladenen Hauptprotokolls "
                    "mit fortlaufendem Text.\n")
        self.wait_for_log_marker(selector, marker)
        self.page.wait_for_timeout(300)
        after = self.window_height(selector)
        self.assertGreater(
            after["scrollHeight"], before["scrollHeight"] + 100,
            "Das Hauptprotokoll ist nicht gewachsen: " + repr(after))
        self.assertLessEqual(
            abs(after["height"] - before["height"]), 2,
            "Das Hauptausgabefenster ist mit der Ausgabe gewachsen: "
            f"{before['height']} -> {after['height']} px")
        self.assertIn(after["overflowY"], ("auto", "scroll"),
                      "Das Hauptausgabefenster scrollt nicht intern")
        self.assert_clean_page()

    def test_subagent_output_window_has_fixed_height_when_output_grows(self):
        """Vorbedingung: laufender Subagent A mit kurzer Ausgabe.

        Aktion: Die Zustandsdatei liefert eine deutlich laengere Ausgabe;
        die Fensterhoehe wird vorher und nachher gemessen.

        Erwartung: Das Subagentenfenster behaelteine feste Hoehe, waehrend der
        Inhalt waechst; lange Ausgaben bleiben intern vertikal scrollbar.
        """
        short = "KURZ-FESTE-HOEHE-SUB-4711"
        marker = "WACHS-FESTE-HOEHE-SUB-4711"
        first = "\n".join([short] + [
            f"Zeile {index:02d} mit kurzer Subausgabe."
            for index in range(1, 8)])
        self.seed_subs([
            (SUB_A, "testerA", "Auftrag A", first),
            (SUB_B, "testerB", "Auftrag B", "AUSGABE-B-F34: Subagent B."),
        ])
        self.register_run("running")
        self.write_log(MAIN_MARKER_f34)
        self.open_output()
        selector = "[data-nv-out-sub='%s'] pre" % SUB_A
        self.page.locator(selector).first.wait_for(
            state="visible", timeout=20000)
        self.wait_for_log_marker(selector, short)
        self.page.wait_for_timeout(300)
        before = self.window_height(selector)
        self.assertIsNotNone(before)

        longer = first + "\n" + self.long_output(marker)
        self.seed_subs([
            (SUB_A, "testerA", "Auftrag A", longer),
            (SUB_B, "testerB", "Auftrag B", "AUSGABE-B-F34: Subagent B."),
        ])
        self.wait_for_log_marker(selector, marker, timeout=30)
        self.page.wait_for_timeout(300)
        after = self.window_height(selector)
        self.assertGreater(
            after["scrollHeight"], before["scrollHeight"] + 100,
            "Die Subagentenausgabe ist nicht gewachsen: " + repr(after))
        self.assertLessEqual(
            abs(after["height"] - before["height"]), 2,
            "Das Subagentenfenster ist mit der Ausgabe gewachsen: "
            f"{before['height']} -> {after['height']} px")
        self.assertIn(after["overflowY"], ("auto", "scroll"),
                      "Das Subagentenfenster scrollt nicht intern")
        self.assert_clean_page()

    def test_long_output_scrolls_inside_each_output_window(self):
        """Vorbedingung: laufender Lauf mit langem Haupt- und Subprotokoll.

        Erwartung: Main- und Subagentenfenster haben eine nutzbare feste
        Hoehe, ueberlaufenden Inhalt, einen eigenen Vertikal-Scroll und keinen
        horizontalen Ueberlauf. Die Fensterhoehe bleibt im Viewport.
        """
        self.seed_subs([
            (SUB_A, "testerA", "Auftrag A", self.long_output("SUB-FEST-A")),
            (SUB_B, "testerB", "Auftrag B", self.long_output("SUB-FEST-B")),
        ])
        self.register_run("running")
        self.write_log(MAIN_MARKER_f34)
        self.open_output()
        self.wait_for_log_marker("pre[data-nv-out-main]", MAIN_MARKER_f34)
        for label, selector in (
                ("Hauptausgabefenster", "pre[data-nv-out-main]"),
                ("Subagentenfenster A", "[data-nv-out-sub='%s'] pre" % SUB_A),
                ("Subagentenfenster B", "[data-nv-out-sub='%s'] pre" % SUB_B)):
            with self.subTest(window=label):
                self.assert_fixed_window(selector, label)
                metrics = self.window_height(selector)
                self.assertGreater(
                    metrics["scrollHeight"], metrics["clientHeight"] + 4,
                    f"{label} hat keinen ueberlaufenden Inhalt: "
                    + repr(metrics))
        self.assert_clean_page()

    def test_preview_cards_take_their_styling_from_css_classes(self):
        """Vorbedingung: laufender Lauf mit zwei Subagenten-Karten.

        Aktion: Inline-Styles und berechnete Styles von Hauptkarte,
        Unterkarten, Köpfen, Logs und Kartencontainer auslesen.

        Erwartung: Karten, Köpfe und Container tragen keine Inline-Styles;
        Logs haben höchstens das dynamische ``max-height`` inline, während
        Überlauf und Zeilenumbruch aus CSS kommen. Abstände und Rahmen
        entsprechen den Design-Tokens und denen der Hauptkarte.
        """
        self.seed_live()
        self.open_output()
        self.wait_until(
            lambda: self.card(SUB_A).count() == 1
            and self.card(SUB_B).count() == 1,
            timeout=20, message="Die Subagenten-Karten fehlen")
        styles = self.page.evaluate(self.CARD_STYLE_JS)
        self.assertEqual(2, len(styles["cards"]))
        for label in ("mainInline", "mainHeadInline", "subsInline"):
            self.assertEqual(
                "", styles[label],
                f"{label} enthält Inline-Styles: {styles[label]!r}")
        for index, card in enumerate(styles["cards"]):
            with self.subTest(card=index):
                self.assertEqual("", card["card"],
                                 "Die Karte hat Inline-Styles: " + repr(card))
                self.assertEqual("", card["head"],
                                 "Der Kartenkopf hat Inline-Styles: "
                                 + repr(card))
                declarations = [
                    item.strip() for item in card["log"].split(";")
                    if item.strip()]
                properties = {item.split(":", 1)[0].strip().lower()
                              for item in declarations}
                self.assertLessEqual(
                    properties, {"height", "max-height"},
                    "Das Subagentenlog hat statische Inline-Styles: "
                    + repr(card["log"]))
        declarations = [
            item.strip() for item in styles["mainLogInline"].split(";")
            if item.strip()]
        properties = {item.split(":", 1)[0].strip().lower()
                      for item in declarations}
        self.assertLessEqual(
            properties, {"height", "max-height"},
            "Das Hauptprotokoll hat statische Inline-Styles: "
            + repr(styles["mainLogInline"]))

        self.assertEqual("flex", styles["mainHeadStyle"]["display"])
        self.assertEqual("wrap", styles["mainHeadStyle"]["flexWrap"])
        self.assertEqual("center", styles["mainHeadStyle"]["alignItems"])
        self.assertEqual("flex", styles["cardHeadStyle"]["display"])
        self.assertEqual("wrap", styles["cardHeadStyle"]["flexWrap"])
        self.assertEqual("center", styles["cardHeadStyle"]["alignItems"])
        for label in ("mainHeadStyle", "cardHeadStyle"):
            self.assertIn(styles[label]["gap"], styles["tokenGaps"],
                          f"{label} nutzt keinen Abstands-Token: "
                          + repr(styles[label]))
        self.assertIn(styles["cardStyle"]["padding"], styles["tokenGaps"],
                      "Die Karte nutzt keinen Abstands-Token: "
                      + repr(styles["cardStyle"]))
        for key in ("radius", "background", "border"):
            self.assertEqual(
                styles["mainStyle"][key], styles["cardStyle"][key],
                f"Die Subagentenkarte weicht bei {key} von .nv-card ab: "
                + repr(styles))
        for label in ("mainLogStyle", "cardLogStyle"):
            self.assertIn(styles[label]["overflowY"], ("auto", "scroll"),
                          f"{label} scrollt nicht: " + repr(styles[label]))
            self.assertEqual("pre-wrap", styles[label]["whiteSpace"],
                             f"{label} bricht Zeilen nicht um: "
                             + repr(styles[label]))
        self.assert_clean_page()

    def test_status_line_is_gone_and_run_state_stays_on_cards(self):
        """Vorbedingung: laufender Lauf mit zwei laufenden Subagenten.

        Aktion: Beschriftungen der alten Zeile unter den Karten suchen;
        Laufzustand in Hauptkarte und Zusammenfassung lesen.

        Erwartung: Keine Zeile „läuftHauptagent: … Subagenten“ mehr; zwei
        sichtbare Subagenten-Karten; ``läuft`` in der Hauptkarte und in der
        Zusammenfassungszeile des Hauptagenten.
        """
        self.seed_live()
        self.open_output()
        self.wait_until(
            lambda: self.card(SUB_A).count() == 1
            and self.card(SUB_B).count() == 1,
            timeout=20, message="Die Subagenten-Karten fehlen")
        leftovers = self.page.evaluate(self.STATUS_LABEL_JS)
        self.assertEqual(
            [], leftovers,
            "Die Statuszeile unter den Karten ist noch vorhanden: "
            + repr(leftovers))
        for session in (SUB_A, SUB_B):
            self.assertTrue(self.card(session).is_visible(),
                            f"Subagenten-Karte {session} ist nicht sichtbar")

        main_state = self.page.locator("[data-nv-out-main-state]").first
        main_state.wait_for(state="visible", timeout=20000)
        self.wait_until(
            lambda: main_state.get_attribute("data-state") == "running"
            and main_state.inner_text() == "läuft",
            timeout=20, message="Die Hauptkarte meldet nicht läuft: "
                                + repr(main_state.inner_text()))
        summary_state = self.page.locator(
            "[data-nv-out-summary-row][data-nv-summary-target='main'] "
            ".nv-pill").first
        summary_state.wait_for(state="visible", timeout=20000)
        self.assertEqual(
            "running", summary_state.get_attribute("data-state"),
            "Die Zusammenfassung zeigt den Laufzustand nicht")
        self.assert_clean_page()


class SubagentCardStabilityTest(F34OutputBrowserTest):
    """GH-305: Karten bleiben bei Statuswechsel und einzelnen Fehl-Polls.

    Die UI darf eine Karte nicht nach einem einzigen Poll ohne terminale
    Bestätigung löschen. Fokus und aufgeklappter Zustand überleben den
    Statuswechsel; erst ein inaktiver Lauf entfernt alle Karten sofort.
    """

    def route_subagents(self, payload):
        """Liefert steuerbare ``/api/subagents``-Antworten an die UI."""
        box = {"payload": payload, "calls": []}

        def handler(route):
            box["calls"].append(route.request.url)
            route.fulfill(
                status=200, content_type="application/json",
                body=json.dumps(box["payload"], ensure_ascii=False))

        # Der echte Pfad trägt ``?name=…``; ein Glob ohne Query greift nicht.
        self.page.route(re.compile(r"/api/subagents(\?|$)"), handler)
        return box

    def entry(self, status, session=SUB_A, output="AUSGABE-A-F34: Subagent arbeitet."):
        return {
            "session": session,
            "agent": "testerA",
            "description": "Auftrag A",
            "prompt": "Auftrag",
            "status": status,
            "started": int(time.time()),
            "ended": 0 if status == "running" else int(time.time()),
            "output": output,
        }

    def response(self, statuses, running=True):
        """Antwort mit Statuswerten (Session → Status), ``running`` steuerbar."""
        return {
            "ok": True,
            "running": running,
            "session": MAIN_SESSION_f34,
            "agent": "test-agent",
            "subagents": [
                self.entry(status, session=session)
                for session, status in statuses.items()
            ],
        }

    def wait_next_poll(self, box):
        """Wartet deterministisch auf die nächste echte Anfrage der UI.

        Kein festes ``sleep`` am 2-s-Pollintervall: gezählt wird die
        tatsächlich bei der Attrappe eingegangene Anfrage. Die anschließenden
        Zustandsprüfungen warten jeweils auf die Verarbeitung im Browser.
        """
        before = len(box["calls"])
        deadline = time.time() + 12
        while time.time() < deadline and len(box["calls"]) <= before:
            self.page.wait_for_timeout(50)
        self.assertTrue(
            len(box["calls"]) > before,
            "Die Oberfläche hat innerhalb von 12 s nicht erneut gepollt")

    def set_payload(self, box, payload):
        """Setzt die nächste Poll-Antwort und wartet ihren tatsächlichen Abruf ab."""
        box["payload"] = payload
        self.wait_next_poll(box)

    def pill(self, session):
        return self.card(session).locator("[data-nv-sub-state]").first

    def expect_status(self, session, data_state, label):
        """Wartet auf Status und Label; meldet den letzten echten Stand."""
        deadline = time.time() + 20
        last = "<keine Karte>"
        while time.time() < deadline:
            pill = self.pill(session)
            if pill.count() == 1:
                last = "%s / %s" % (
                    pill.get_attribute("data-state"), pill.inner_text().strip())
                if (pill.get_attribute("data-state") == data_state
                        and pill.inner_text().strip() == label):
                    return
            self.page.wait_for_timeout(100)
        self.fail("Karte %s zeigt nicht %s/%s, zuletzt: %s" % (
            session, data_state, label, last))

    def set_focus(self, session):
        return self.page.evaluate(
            """(session) => {
              const card = document.querySelector(
                "[data-nv-out-sub='" + session + "']");
              if (!card) return false;
              const button = card.querySelector('[data-nv-sub-focus]');
              if (!button) return false;
              button.click();
              return true;
            }""", session)

    def expand(self, session):
        return self.page.evaluate(
            """(session) => {
              const card = document.querySelector(
                "[data-nv-out-sub='" + session + "']");
              if (!card) return false;
              const button = card.querySelector('[data-nv-log-expand]');
              if (!button) return false;
              button.click();
              return true;
            }""", session)

    def focused(self, session):
        return self.page.evaluate(
            """(session) => {
              const card = document.querySelector(
                "[data-nv-out-sub='" + session + "']");
              return !!card && card.getAttribute('data-focus') === 'true';
            }""", session)

    def expanded(self, session):
        return self.page.evaluate(
            """(session) => {
              const card = document.querySelector(
                "[data-nv-out-sub='" + session + "']");
              if (!card) return false;
              const button = card.querySelector('[data-nv-log-expand]');
              return !!button && button.getAttribute('aria-expanded') === 'true';
            }""", session)

    def test_card_survives_status_changes_and_is_removed_at_run_end(self):
        """GH-305 AK4: Statuswechsel ohne Löschen, Ende entfernt sofort.

        Vorbedingung: laufender Lauf; ``/api/subagents`` liefert Poll 1
        ``running``. Fokus und Expand werden in der Karte gesetzt.
        Aktion: Poll 2 liefert den Eintrag nicht mehr (Lauf weiter aktiv),
        Poll 3 meldet ``completed``, Poll 4 meldet ``running: false``.
        Erwartung: Poll 2 zeigt ``unklar``, Poll 3 ``abgeschlossen``; Karte,
        Fokus und Expand bleiben über beide Wechsel erhalten; erst Poll 4
        entfernt die Karte.
        Fehlerfall (Ausgangsstand): Schon Poll 2 löscht Karte, Fokus und
        Expand; ein Status ``unknown`` wird als ``gestoppt`` gezeigt.
        """
        self.seed_live()
        box = self.route_subagents(self.response({SUB_A: "running"}))
        self.open_output()

        card = self.card(SUB_A)
        card.wait_for(state="visible", timeout=20000)
        self.assertGreater(
            len(box["calls"]), 0,
            "Die /api/subagents-Attrappe wurde nicht angerufen")
        self.expect_status(SUB_A, "running", "läuft")
        self.assertTrue(self.set_focus(SUB_A), "Fokus-Knopf fehlt")
        self.assertTrue(self.expand(SUB_A), "Expand-Knopf fehlt")
        self.wait_until(
            lambda: self.focused(SUB_A) and self.expanded(SUB_A),
            timeout=20, message="Fokus/Expand wurden nicht gesetzt")

        # Poll 2: Eintrag verschwindet, der Lauf ist aber weiter aktiv.
        self.set_payload(box, self.response({}))
        self.expect_status(SUB_A, "unknown", "unklar")
        self.assertTrue(card.count() == 1 and card.is_visible(),
                        "Die Karte wurde nach einem einzelnen Poll gelöscht")
        self.assertTrue(self.focused(SUB_A), "Fokus ging beim Statuswechsel verloren")
        self.assertTrue(self.expanded(SUB_A), "Expand ging beim Statuswechsel verloren")

        # Poll 3: positiver Abschluss bleibt als Verlaufskarte sichtbar.
        self.set_payload(box, self.response({SUB_A: "completed"}))
        self.expect_status(SUB_A, "completed", "abgeschlossen")
        self.assertTrue(card.is_visible(), "Die abgeschlossene Karte fehlt")
        self.assertTrue(self.focused(SUB_A), "Fokus ging beim Abschluss verloren")
        self.assertTrue(self.expanded(SUB_A), "Expand ging beim Abschluss verloren")

        # Poll 4: terminales Laufende entfernt alle Karten sofort.
        self.set_payload(box, self.response({}, running=False))
        self.wait_until(
            lambda: card.count() == 0,
            timeout=20, message="Die Karte bleibt nach Laufende sichtbar")
        self.assert_clean_page()

    def test_single_absent_poll_does_not_remove_card(self):
        """GH-305 AK4: Karenz von drei abwesenden Polls.

        Vorbedingung: laufender Lauf; ``/api/subagents`` liefert zunächst
        einen laufenden Eintrag.
        Aktion: Der Eintrag fehlt in zwei aufeinanderfolgenden Polls, der
        Lauf bleibt aktiv.
        Erwartung: Die Karte bleibt nach dem ersten und zweiten fehlenden
        Poll sichtbar (Status ``unknown``).
        Fehlerfall (Ausgangsstand): Bereits der erste abweichende Poll
        entfernt die Karte.
        """
        self.seed_live()
        box = self.route_subagents(self.response({SUB_A: "running"}))
        self.open_output()

        card = self.card(SUB_A)
        card.wait_for(state="visible", timeout=20000)
        self.expect_status(SUB_A, "running", "läuft")

        self.set_payload(box, self.response({}))
        self.expect_status(SUB_A, "unknown", "unklar")
        self.assertTrue(card.count() == 1,
                        "Ein einzelner abwesender Poll löschte die Karte")

        # Eine weitere, tatsächlich angefragte Pollrunde ohne Eintrag.
        self.wait_next_poll(box)
        self.assertTrue(
            card.count() == 1 and card.is_visible(),
            "Die Karte wurde vor Ablauf der Karenz entfernt")
        self.assert_clean_page()

    def test_card_is_removed_on_third_absent_poll(self):
        """GH-305: Drei abwesende Polls entfernen die Karte — nicht früher.

        Vorbedingung: laufender Lauf mit einem laufenden Eintrag.
        Aktion: Drei aufeinanderfolgende Polls liefern den Eintrag nicht
        mehr; der Lauf bleibt aktiv.
        Erwartung: Nach Poll 1 und 2 bleibt die Karte als ``unknown``
        sichtbar; nach Poll 3 ist sie entfernt.
        Fehlerfall: Die Karenz gilt nicht (sofortige Löschung) oder die
        Karte bleibt dauerhaft stehen.
        """
        self.seed_live()
        box = self.route_subagents(self.response({SUB_A: "running"}))
        self.open_output()

        card = self.card(SUB_A)
        card.wait_for(state="visible", timeout=20000)
        self.expect_status(SUB_A, "running", "läuft")

        self.set_payload(box, self.response({}))
        self.expect_status(SUB_A, "unknown", "unklar")
        self.assertEqual(1, card.count(), "Karte fehlt schon nach Poll 1")

        # Zweiter abwesender Poll: weiterhin sichtbar.
        self.wait_next_poll(box)
        self.assertEqual(1, card.count(), "Karte wurde schon nach Poll 2 entfernt")

        # Dritter abwesender Poll: jetzt darf die Karte verschwinden.
        self.wait_next_poll(box)
        self.wait_until(
            lambda: card.count() == 0, timeout=10,
            message="Die Karte wurde auch nach drei abwesenden Polls nicht entfernt")
        self.assert_clean_page()

    def test_absent_completed_entry_is_removed_immediately(self):
        """GH-305: Fehlt ein bereits abgeschlossener Eintrag, sofort entfernen.

        Vorbedingung: laufender Lauf; Poll 1 meldet den Eintrag als
        ``completed`` (Karte mit „abgeschlossen“ bleibt als Verlauf sichtbar).
        Aktion: Poll 2 liefert den Eintrag nicht mehr, der Lauf bleibt aktiv.
        Erwartung: Die Karte wird beim ersten abwesenden Poll entfernt — die
        Karenz von drei Polls gilt nur für nicht-terminale letzte Stände.
        Fehlerfall: Die Karte bleibt trotz terminalem Stand stehen.
        """
        self.seed_live()
        box = self.route_subagents(self.response({SUB_A: "running"}))
        self.open_output()

        card = self.card(SUB_A)
        card.wait_for(state="visible", timeout=20000)
        self.expect_status(SUB_A, "running", "läuft")

        self.set_payload(box, self.response({SUB_A: "completed"}))
        self.expect_status(SUB_A, "completed", "abgeschlossen")
        self.assertEqual(1, card.count(), "Die abgeschlossene Karte fehlt")

        self.set_payload(box, self.response({}))
        self.wait_until(
            lambda: card.count() == 0, timeout=10,
            message="Ein abgeschlossener Eintrag wurde nicht sofort entfernt")
        self.assert_clean_page()


class SubagentPaginationTest(F34OutputBrowserTest):
    """GH-305: Die Browseransicht folgt ``cursor.next`` über Seiten hinweg."""

    def test_child_on_second_session_page_is_visible(self):
        """Vorbedingung: 101 laufende Kinder; die Attrappe liefert 100 pro Seite.

        Aktion: Ausgabeansicht öffnen.
        Erwartung: Das Kind ``ses_page_100`` auf Seite 2 wird gefunden und
        seine Karte ist sichtbar; die Seite bleibt fehlerfrei.
        Fehlerfall: Ohne Pagination fehlt die Karte des zweiten Blatts.
        """
        subs = [
            ("ses_page_%03d" % index, "tester", "Auftrag %03d" % index,
             "AUSGABE-SEITE-%03d" % index)
            for index in range(101)
        ]
        self.seed_subs(subs)
        self.register_run("running")
        self.write_log(MAIN_MARKER_f34)
        self.open_output()

        card = self.card("ses_page_100")
        card.wait_for(state="visible", timeout=25000)
        self.assertIn("AUSGABE-SEITE-100", card.inner_text())
        self.assert_clean_page()


if __name__ == "__main__":
    unittest.main()
