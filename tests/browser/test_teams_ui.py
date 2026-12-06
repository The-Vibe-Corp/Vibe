"""Browserabnahme der globalen Teams und der Projekt-Teamauswahl (GH-226).

Die Tests starten das echte Nova-Dashboard mit isoliertem HOME/VIBE/Zustand,
einer opencode-Attrappe und einem vorbereiteten ``teams.json``. Sie prüfen die
zwei Teams-Schritte in den Einstellungen sowie die team-basierte
Projektsektion (Auswahl, Schalter je Arbeitspaket, schreibgeschützte
Agenten-/Modellübersicht und Zeilen je Ticket).

Aufruf: python3 -m unittest tests.browser.test_teams_ui -v
"""

import http.client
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

_BROWSERS = os.environ.get("PLAYWRIGHT_BROWSERS_PATH")
if not _BROWSERS:
    _DEFAULT = Path.home() / ".cache" / "ms-playwright"
    if _DEFAULT.is_dir():
        os.environ["PLAYWRIGHT_BROWSERS_PATH"] = str(_DEFAULT)

from playwright.sync_api import sync_playwright  # noqa: E402

REPO = Path(__file__).resolve().parents[2]
WEB = REPO / "bin" / "vibe-web.py"

PROJECT = "proj"

VIBE_AGENT = """---
description: Vibe-Standardagent
mode: primary
model: opencode/vibe-modell
permission:
  read: allow
  edit: deny
---

Du unterstützt den Nutzer.
"""

TESTER_AGENT = """---
description: Testet die Anwendung
mode: subagent
model: opencode/tester-modell
permission:
  read: allow
  edit: deny
---

Teste die Anwendung.
"""

HELPER_AGENT = """---
description: Hilft beim Testen
mode: subagent
model: opencode/helper-modell
permission:
  read: allow
  edit: deny
---

Hilf beim Testen.
"""

FAKE_OPENCODE = """#!/usr/bin/env bash
case "$1" in
  --version)
    printf 'opencode 2.1.4\\n'
    exit 0
    ;;
  models)
    printf 'opencode/vibe-modell\\nopencode/tester-modell\\nopencode/helper-modell\\n'
    exit 0
    ;;
esac
exit 2
"""

STAMP = "2026-01-01T00:00:00+00:00"
TICKETS = [
    {"id": "AP-1", "title": "Offenes Paket", "type": "task",
     "state": "open", "description": "", "github": None, "pr_url": "",
     "commit": "", "test": "", "blocked_reason": "", "waiting_note": "",
     "priority": "", "dependencies": [], "created": STAMP, "updated": STAMP},
    {"id": "B-2", "title": "Fehler", "type": "bug",
     "state": "open", "description": "", "github": None, "pr_url": "",
     "commit": "", "test": "", "blocked_reason": "", "waiting_note": "",
     "priority": "", "dependencies": [], "created": STAMP, "updated": STAMP},
    {"id": "AP-3", "title": "Feature", "type": "feature",
     "state": "open", "description": "", "github": None, "pr_url": "",
     "commit": "", "test": "", "blocked_reason": "", "waiting_note": "",
     "priority": "", "dependencies": [], "created": STAMP, "updated": STAMP},
    {"id": "F-3", "title": "Feedback", "type": "feedback",
     "state": "open", "description": "", "github": None, "pr_url": "",
     "commit": "", "test": "", "blocked_reason": "", "waiting_note": "",
     "priority": "", "dependencies": [], "created": STAMP, "updated": STAMP},
]


def team_record(name, agents, general=None, explore=None):
    return {
        "name": name,
        "agents": [{"name": agent, "model": model} for agent, model in agents],
        "opencode": {
            "general": dict(general or {"enabled": False, "model": ""}),
            "explore": dict(explore or {"enabled": False, "model": ""}),
        },
    }


def default_teams():
    return [
        team_record("default", [("tester", "")]),
        team_record(
            "fokus",
            [("helper", "opencode/helper-modell")],
            general={"enabled": True, "model": "opencode/vibe-modell"},
        ),
    ]


def free_port():
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


class _FakeOpenCodeHandler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        return

    def do_GET(self):
        body = json.dumps({"data": []}).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


class TeamsBrowserTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        cls.root = Path(cls.tmp.name)
        cls.project = cls.root / PROJECT
        (cls.project / ".vibe").mkdir(parents=True)
        cls.home = cls.root / "home"
        cls.agents_dir = cls.home / ".config" / "opencode" / "agents"
        cls.agents_dir.mkdir(parents=True)
        (cls.agents_dir / "vibe-agent.md").write_text(VIBE_AGENT, encoding="utf-8")
        (cls.agents_dir / "tester.md").write_text(TESTER_AGENT, encoding="utf-8")
        (cls.agents_dir / "helper.md").write_text(HELPER_AGENT, encoding="utf-8")
        (cls.root / "tmp").mkdir(parents=True, exist_ok=True)
        cls.state_dir = cls.root / "_state"
        cls.state_dir.mkdir(parents=True)
        cls.log_dir = cls.root / "_logs"
        cls.log_dir.mkdir(parents=True)
        cls.fake_bin = cls.root / "fakebin"
        cls.fake_bin.mkdir()
        fake = cls.fake_bin / "opencode"
        fake.write_text(FAKE_OPENCODE, encoding="utf-8")
        fake.chmod(0o755)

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
            "VIBE_NO_CONTAINER": "1",
            "VIBE_UI_PORT": str(cls.port),
            "VIBE_OPENCODE_PORT": str(cls.oc_port),
            "VIBE_STATE": str(cls.state_dir),
            "VIBE_RUNTIME": str(cls.log_dir),
            "HOME": str(cls.home),
            "TMPDIR": str(cls.root / "tmp"),
            "VIBE_CONFIG_FILE": str(
                cls.home / ".config" / "vibe" / "config.json"),
            "PATH": str(cls.fake_bin) + os.pathsep + env.get("PATH", ""),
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
            except Exception:  # noqa: BLE001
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
        (self.project / ".vibe" / "project.env").write_text(
            "TYPE=generic\nAGENT=tester\n", encoding="utf-8")
        (self.project / ".vibe" / "tickets.json").write_text(
            json.dumps({"version": 1, "tickets": TICKETS},
                       ensure_ascii=False, indent=1) + "\n",
            encoding="utf-8")
        (self.project / ".vibe" / "agents.json").unlink(missing_ok=True)
        (self.state_dir / "profiles.json").write_text(
            json.dumps({
                "aktiv": "default",
                "rollen": {"vibe-agent": "vibe"},
                "profile": {"default": {}},
            }, ensure_ascii=False), encoding="utf-8")
        self.write_teams(default_teams())
        self.api_post("/api/language", {"language": "en"})
        self.page_errors = []
        self.context = self.browser.new_context(
            viewport={"width": 1500, "height": 1100})
        self.context.add_init_script(
            "try { localStorage.setItem('nv-features', JSON.stringify("
            "{teams: true})); } catch (error) {}")
        self.page = self.context.new_page()
        self.page.on("pageerror",
                     lambda error: self.page_errors.append(str(error)))

    def tearDown(self):
        self.page.close()
        self.context.close()

    # ---------- Helfer ----------

    def write_teams(self, teams):
        (self.state_dir / "teams.json").write_text(
            json.dumps({"version": 1, "teams": teams},
                       ensure_ascii=False, indent=1) + "\n",
            encoding="utf-8")

    def read_teams(self):
        return json.loads(
            (self.state_dir / "teams.json").read_text(encoding="utf-8"))

    def wait_until(self, predicate, timeout=20,
                   message="Bedingung nicht erfüllt"):
        deadline = time.time() + timeout
        while time.time() < deadline:
            if predicate():
                return
            self.page.wait_for_timeout(100)
        self.fail(message)

    def api_post(self, path, payload):
        body = json.dumps(payload).encode("utf-8")
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=15)
        try:
            conn.request("POST", path, body=body, headers={
                "Host": f"127.0.0.1:{self.port}",
                "X-Token": self.token,
                "Content-Type": "application/json",
                "Origin": f"http://127.0.0.1:{self.port}",
                "Sec-Fetch-Site": "same-origin"})
            response = conn.getresponse()
            return response.status, response.read().decode("utf-8", "replace")
        finally:
            conn.close()

    def api_json(self, path):
        return self.page.evaluate(
            """async (url) => {
              const response = await fetch(url, {headers: {'Accept': 'application/json'}});
              return await response.json();
            }""", self.base + path)

    def wait_api(self, path, predicate, timeout=20, message=None):
        deadline = time.time() + timeout
        last = None
        while time.time() < deadline:
            try:
                last = self.api_json(path)
            except Exception:  # noqa: BLE001 - Polling darf kurze Fehler sehen
                last = None
            if last is not None and predicate(last):
                return last
            self.page.wait_for_timeout(150)
        self.fail((message or "API-Bedingung nicht erfüllt") + " — zuletzt: "
                  + repr(last))

    def boot(self):
        self.page.goto(self.base + "/#t=" + self.token)
        self.page.locator("main#nv-main[data-nv-view='home']").wait_for(
            state="visible", timeout=25000)

    def open_settings(self):
        self.boot()
        self.page.goto(self.base + "/#/settings")
        self.page.locator("main#nv-main[data-nv-view='settings']").wait_for(
            state="visible", timeout=25000)
        section = self.page.locator("section[data-nv-ssection='teams']")
        section.wait_for(state="visible", timeout=25000)
        return section

    def open_project_settings(self):
        self.boot()
        self.page.locator("[data-nv-action='open-project']").first.click()
        self.page.locator("main#nv-main[data-nv-view='project']").wait_for(
            state="visible", timeout=25000)
        self.page.locator("[data-nv-ptab='settings']").click()
        panel = self.page.locator("section[data-nv-ppanel='settings']")
        panel.wait_for(state="visible", timeout=20000)
        section = panel.locator("[data-nv-psection='team']")
        section.wait_for(state="visible", timeout=20000)
        return section

    def select_team(self, combo, name):
        combo.locator("input[data-nv-combobox-input]").click()
        combo.locator(
            "li[data-nv-combobox-option]",
            has_text=re.compile(r"^" + re.escape(name) + r"$")).first.click()

    def assert_clean_page(self):
        self.assertEqual(
            [], self.page_errors, "Die Oberfläche erzeugte JavaScript-Fehler")

    # ---------- Einstellungen: Teams ----------

    def test_default_team_is_listed_and_marked_and_delete_is_disabled(self):
        section = self.open_settings()
        self.wait_until(
            lambda: section.locator("[data-nv-team]").count() == 2,
            timeout=20, message="Die Teamliste wurde nicht gefüllt")
        default = section.locator("[data-nv-team='default']")
        self.assertEqual(
            "true", default.get_attribute("data-nv-team-default"),
            "Das Standardteam ist nicht markiert")
        self.assertRegex(default.inner_text() or "", r"(?i)default|standard",
                         "Das Standardteam ist nicht als Standard beschriftet")
        delete = section.locator("[data-nv-action='team-delete']")
        self.assertTrue(delete.is_disabled(),
                        "Das Standardteam kann gelöscht werden")
        section.locator("[data-nv-team-select='fokus']").click()
        self.wait_until(
            lambda: not section.locator(
                "[data-nv-action='team-delete']").is_disabled(),
            timeout=10, message="Ein normales Team lässt sich nicht löschen")
        self.assert_clean_page()

    def test_two_step_editor_requires_agents_and_saves_model_override(self):
        section = self.open_settings()
        editor = section.locator("[data-nv-team-editor]")
        editor.locator("[data-nv-team-step='agents']").wait_for(
            state="visible", timeout=20000)
        picker = editor.locator("[data-nv-agent-picker]")
        picker.wait_for(state="visible", timeout=20000)
        self.assertEqual(
            0, picker.locator("div[data-nv-quick-filters]").count(),
            "Der Agenten-Picker enthält Schnellfilter")
        tester = picker.locator(
            "[data-nv-agent-option='tester'] input[type='checkbox']")
        self.assertTrue(tester.is_checked(),
                        "Das Standardteam enthält den Tester nicht")

        tester.uncheck()
        editor.locator("[data-nv-team-next]").click()
        error = section.locator("[data-nv-form-error]")
        self.wait_until(
            lambda: error.is_visible(), timeout=10,
            message="Die Pflicht zur Agentenauswahl wird nicht gemeldet")
        self.assertRegex(error.inner_text() or "",
                         r"(?i)at least one agent|mindestens einen Agenten",
                         "Die Meldung nennt die Pflichtauswahl nicht")
        self.assertEqual(
            1, editor.locator("[data-nv-team-step='agents']").count(),
            "Der Editor wechselt trotz leerer Auswahl zu Schritt 2")

        tester.check()
        editor.locator("[data-nv-team-next]").click()
        editor.locator("[data-nv-team-step='models']").wait_for(
            state="visible", timeout=15000)
        model = editor.locator("[data-nv-team-agent-model='tester']")
        model.wait_for(state="visible", timeout=15000)
        marker = editor.locator("[data-nv-team-override='tester']")
        self.assertFalse(marker.is_visible(),
                         "Der Überschreibungsmarker steht ohne Modell sichtbar")
        model.locator("input[data-nv-combobox-input]").click()
        model.locator(
            "li[data-nv-combobox-option]",
            has_text=re.compile(r"^opencode/tester-modell$")).first.click()
        self.wait_until(
            lambda: marker.is_visible(), timeout=10,
            message="Der Überschreibungsmarker erscheint nicht")
        self.page.keyboard.press("Escape")
        editor.locator("[data-nv-team-save]").click()

        def saved():
            teams = self.read_teams()["teams"]
            default = next(t for t in teams if t["name"] == "default")
            return default["agents"] == [
                {"name": "tester", "model": "opencode/tester-modell"}]

        self.wait_until(saved, timeout=15,
                        message="Die Modellüberschreibung wurde nicht gespeichert")
        self.assert_clean_page()

    def test_opencode_agents_are_shown_only_for_opencode_with_prefilled_model(self):
        section = self.open_settings()
        section.locator("[data-nv-team-select='fokus']").click()
        editor = section.locator("[data-nv-team-editor]")
        editor.locator("[data-nv-team-step='agents']").wait_for(
            state="visible", timeout=20000)
        general = editor.locator(
            "[data-nv-team-opencode-toggle='general']")
        self.assertTrue(general.is_checked(),
                        "Das aktive Team zeigt general nicht als aktiviert")
        general_model = editor.locator(
            "[data-nv-team-opencode-model-input='general']")
        general_model.wait_for(state="visible", timeout=15000)
        self.assertEqual(
            "opencode/vibe-modell",
            general_model.get_attribute("data-nv-value"),
            "Das Modell des opencode-Agenten ist nicht vorbelegt")
        explore = editor.locator(
            "[data-nv-team-opencode-toggle='explore']")
        self.assertFalse(explore.is_checked(),
                         "explore ist unerwartet aktiviert")
        self.assertFalse(
            editor.locator("[data-nv-team-opencode-model='explore']").is_visible(),
            "Das Modellfeld von explore ist ohne Aktivierung sichtbar")
        explore.check()
        self.wait_until(
            lambda: editor.locator(
                "[data-nv-team-opencode-model-input='explore']"
            ).count() == 1,
            timeout=10, message="Das Modellfeld von explore erscheint nicht")
        self.assertEqual(
            "opencode/vibe-modell",
            editor.locator("[data-nv-team-opencode-model-input='explore']")
            .get_attribute("data-nv-value"),
            "Das aktivierte explore-Modell erbt nicht das Vibe-Modell")
        self.assert_clean_page()

    def test_opencode_rows_are_hidden_when_the_harness_is_not_opencode(self):
        self.open_settings()
        view = self.api_json("/api/teams")
        view["opencode_supported"] = False
        view["harness"] = "pi"

        def serve_variant(route, request):
            route.fulfill(status=200, content_type="application/json",
                          body=json.dumps(view, ensure_ascii=False))

        self.page.route("**/api/teams", serve_variant)
        self.page.reload()
        main = self.page.locator("main#nv-main[data-nv-view='settings']")
        main.wait_for(state="visible", timeout=25000)
        section = self.page.locator("section[data-nv-ssection='teams']")
        section.wait_for(state="visible", timeout=25000)
        self.wait_until(
            lambda: section.locator("[data-nv-team-select]").count() == 2,
            timeout=20, message="Die Teamliste fehlt nach dem Reload")
        section.locator("[data-nv-team-select='fokus']").click()
        section.locator("[data-nv-team-editor]").wait_for(
            state="visible", timeout=15000)
        self.assertEqual(
            0, section.locator("[data-nv-team-opencode-row]").count(),
            "opencode-Agenten erscheinen bei einem anderen Harness")
        self.assert_clean_page()

    # ---------- Projektseite ----------

    def test_project_team_selection_and_summary_are_persisted(self):
        section = self.open_project_settings()
        combo = section.locator(
            "div[data-nv-combobox][data-nv-field='team']").first
        combo.wait_for(state="visible", timeout=20000)
        self.assertEqual(
            "default", combo.get_attribute("data-nv-value"),
            "Das Projekt startet nicht mit dem Standardteam")
        self.assertEqual(
            0, section.locator("[data-nv-team-agent]").count(),
            "Die entfernten Agent-Schalter sind noch vorhanden")
        self.assertIn(
            "opencode/tester-modell",
            section.locator("[data-nv-project-team-agent='tester']")
            .inner_text(),
            "Das Standardmodell des Agenten fehlt")

        self.select_team(combo, "fokus")
        self.wait_api(
            f"/api/project-team?name={PROJECT}",
            lambda data: data.get("team") == "fokus",
            message="Die Projekt-Teamwahl wurde nicht gespeichert")
        helper = self.page.locator("[data-nv-project-team-agent='helper']")
        helper.wait_for(state="visible", timeout=20000)
        self.assertIn("opencode/helper-modell", helper.inner_text(),
                      "Das überschriebene Teammodell fehlt")
        self.assertRegex(helper.inner_text() or "",
                         r"(?i)overridden|überschrieben",
                         "Der Überschreibungsmarker fehlt")
        general = self.page.locator(
            "[data-nv-project-team-opencode='general']")
        general.wait_for(state="visible", timeout=20000)
        self.assertIn("opencode/vibe-modell", general.inner_text(),
                      "Der opencode-Agent general fehlt in der Übersicht")

        self.page.reload()
        self.page.locator("main#nv-main[data-nv-view='project']").wait_for(
            state="visible", timeout=25000)
        self.page.locator("[data-nv-ptab='settings']").click()
        section = self.page.locator(
            "section[data-nv-ppanel='settings'] [data-nv-psection='team']")
        combo = section.locator(
            "div[data-nv-combobox][data-nv-field='team']").first
        combo.wait_for(state="visible", timeout=20000)
        self.assertEqual(
            "fokus", combo.get_attribute("data-nv-value"),
            "Die Projekt-Teamwahl ging beim Reload verloren")
        self.assert_clean_page()

    def test_per_workpackage_switch_shows_and_saves_ticket_rows(self):
        section = self.open_project_settings()
        toggle = section.locator("[data-nv-project-team-switch] input").first
        toggle.click()
        self.wait_api(
            f"/api/project-team?name={PROJECT}",
            lambda data: data.get("per_workpackage") is True,
            message="Der Schalter je Arbeitspaket wurde nicht gespeichert")
        for ticket_id in ("AP-1", "AP-3", "B-2", "F-3"):
            self.page.locator(
                f"[data-nv-project-team-ticket='{ticket_id}']").wait_for(
                    state="visible", timeout=20000)
        row = self.page.locator("[data-nv-project-team-ticket='AP-1']")
        combo = row.locator(
            "div[data-nv-combobox][data-nv-field='ticket-team']").first
        self.select_team(combo, "fokus")
        self.wait_api(
            f"/api/project-team?name={PROJECT}",
            lambda data: any(
                ticket.get("id") == "AP-1" and ticket.get("team") == "fokus"
                for ticket in data.get("tickets", [])),
            message="Das Team des Arbeitspakets wurde nicht gespeichert")
        stored = json.loads(
            (self.project / ".vibe" / "tickets.json").read_text(encoding="utf-8"))
        by_id = {ticket["id"]: ticket for ticket in stored["tickets"]}
        self.assertEqual("fokus", by_id["AP-1"].get("team"),
                         "Das Arbeitspaket-Team fehlt im Ticketspeicher")
        self.assert_clean_page()


if __name__ == "__main__":
    unittest.main()
