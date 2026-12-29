"""Browserabnahme der Agents-&-Teams-Ansicht und der Teamauswahl je Arbeitspaket.

Die Tests starten das echte Nova-Dashboard mit isoliertem HOME/VIBE/Zustand,
einer opencode-Attrappe sowie vorbereiteten ``teams.json`` und
``tickets.json``. Sie prüfen den Reiter ``Teams`` in der Agents-Ansicht
(Karten, Detail-Sidebar, zweistufiger Editor, Anlegen/Bearbeiten/Löschen),
die bereinigten Projekteinstellungen und die Teamauswahl auf den
Arbeitskarten der Projekt-Work-Ansicht.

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

from playwright.sync_api import Error as PlaywrightError  # noqa: E402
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


def ticket_record(tid, title, type="task", state="open"):
    return {
        "id": tid, "title": title, "type": type, "state": state,
        "description": "", "github": None, "pr_url": "", "commit": "",
        "test": "", "blocked_reason": "", "waiting_note": "",
        "priority": "", "dependencies": [], "created": STAMP, "updated": STAMP,
    }


# Gemischte Zustände für die Arbeitskarten: Entwurf und Bereit tragen die
# Teamauswahl, In Progress und Erledigt nicht; Bugs/Feedback sind keine
# Arbeitspakete und tragen sie ebenfalls nicht.
TICKETS = [
    ticket_record("AP-1", "Offenes Paket", state="draft"),
    ticket_record("AP-3", "Bereites Paket", state="open"),
    ticket_record("AP-5", "Laufendes Paket", state="in-progress"),
    ticket_record("AP-4", "Fertiges Paket", state="done"),
    ticket_record("B-2", "Fehler", type="bug", state="open"),
    ticket_record("F-3", "Feedback", type="feedback", state="open"),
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
        # Die Agent→Rollen-Zuordnung bleibt auch nach der GH-257-Migration
        # erhalten und bestimmt den Vibe-Agenten samt Vibe-Modell.
        (self.state_dir / "profiles.json").write_text(
            json.dumps({
                "aktiv": "default",
                "rollen": {"vibe-agent": "vibe"},
                "profile": {"default": {}},
            }, ensure_ascii=False), encoding="utf-8")
        self.write_teams(default_teams())
        self.api_post("/api/language", {"language": "en"})
        self.page_errors = []
        self.ticket_posts = []
        self.context = self.browser.new_context(
            viewport={"width": 1500, "height": 1100})
        self.context.add_init_script(
            "try { localStorage.setItem('nv-features', JSON.stringify("
            "{teams: true})); } catch (error) {}")
        self.page = self.context.new_page()
        self.page.on("pageerror",
                     lambda error: self.page_errors.append(str(error)))
        self.page.on("dialog", lambda dialog: dialog.accept())
        self.page.on("request", self._capture_request)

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

    def read_tickets(self):
        return json.loads(
            (self.project / ".vibe" / "tickets.json").read_text(
                encoding="utf-8"))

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

    def open_agents(self):
        self.boot()
        self.page.goto(self.base + "/#/agents")
        self.page.locator("main#nv-main[data-nv-view='agents']").wait_for(
            state="visible", timeout=25000)
        self.page.locator("[data-nv-agents-tabs]").wait_for(
            state="visible", timeout=20000)
        return self.page.locator("[data-nv-agent-list]")

    def open_teams(self):
        self.open_agents()
        self.page.locator("[data-nv-agents-tab='teams']").click()
        view = self.page.locator("[data-nv-teams-view]")
        view.wait_for(state="visible", timeout=25000)
        return view

    def open_teams_route(self):
        self.boot()
        self.page.goto(self.base + "/#/teams")
        view = self.page.locator("[data-nv-teams-view]")
        view.wait_for(state="visible", timeout=25000)
        return view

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

    def open_project_work(self):
        self.boot()
        self.page.locator("[data-nv-action='open-project']").first.click()
        self.page.locator("main#nv-main[data-nv-view='project']").wait_for(
            state="visible", timeout=25000)
        self.page.locator("[data-nv-ptab='work']").click()
        panel = self.page.locator("section[data-nv-ppanel='work']")
        panel.wait_for(state="visible", timeout=20000)
        return panel

    def set_project_team(self, team=None, per_workpackage=None):
        payload = {"name": PROJECT}
        if team is not None:
            payload["team"] = team
        if per_workpackage is not None:
            payload["per_workpackage"] = per_workpackage
        status, body = self.api_post("/api/project-team", payload)
        self.assertEqual(200, status, body)
        data = json.loads(body)
        self.assertNotEqual(False, data.get("ok", True), body)
        return data

    def select_combobox(self, combo, value):
        combo.locator("input[data-nv-combobox-input]").click()
        combo.locator(
            "li[data-nv-combobox-option]",
            has_text=re.compile(r"^" + re.escape(value) + r"$")).first.click()

    def close_comboboxes(self, scope):
        """Schließt offene Combobox-Listen im Bereich ohne Tastatur-Escape.

        Escape würde über den gemeinsamen Sidebar-Handler auch die
        Bearbeitungsansicht schließen; der eigene Close-Hook blendet nur die
        Optionsliste aus.
        """
        scope.evaluate(
            """node => {
                 node.querySelectorAll('[data-nv-combobox]').forEach(
                   function (combo) {
                     if (typeof combo.__nvComboboxClose === 'function') {
                       combo.__nvComboboxClose();
                     }
                   });
               }""")

    INPUT_STYLE_PROPERTIES = (
        "border-top-color", "border-top-width", "border-radius",
        "background-color", "padding-top", "padding-right",
        "padding-bottom", "padding-left", "font-size", "font-family")

    def assert_shares_nova_input_style(self, locator, label, properties=None):
        """Vergleicht ein Eingabefeld mit dem gemeinsamen ``.nv-card``-Stil.

        Die Referenz ist ein frisch eingefügtes Textfeld in einem
        ``.nv-card`` derselben Seite und im selben Kontext wie das Prüfobjekt,
        damit geerbte Schriftgrößen vergleichbar bleiben. Die Breite ist
        bewusst nicht Teil des Vergleichs.

        ``properties`` erlaubt den gezielten Ausschluss einzelner Merkmale:
        Combobox-Eingaben tragen links ein absolut positioniertes Suchsymbol
        (``.nv-combobox-icon``) und halten deshalb bewusst einen größeren
        linken Innenabstand; alle übrigen Merkmale bleiben Vertrag.
        """
        properties = list(properties or self.INPUT_STYLE_PROPERTIES)
        locator.first.wait_for(state="visible", timeout=20000)
        styles = locator.first.evaluate(
            """(node, properties) => {
              const host = node.closest('aside') || document.body;
              const card = document.createElement('div');
              card.className = 'nv-card';
              card.style.cssText = 'position:fixed;left:-10000px;top:0;';
              const reference = document.createElement('input');
              reference.type = 'text';
              card.appendChild(reference);
              host.appendChild(card);
              const read = element => {
                const style = getComputedStyle(element);
                const values = {};
                properties.forEach(property => {
                  values[property] = style.getPropertyValue(property);
                });
                return values;
              };
              const result = {target: read(node), reference: read(reference)};
              card.remove();
              return result;
            }""", properties)
        for prop in properties:
            with self.subTest(input=label, property=prop):
                self.assertEqual(
                    styles["reference"][prop], styles["target"][prop],
                    f"{label} folgt nicht dem gemeinsamen Nova-Eingabestil "
                    f"({prop}): {styles['target'][prop]!r} statt "
                    f"{styles['reference'][prop]!r}")

    def ticket_team_combo(self, card):
        """Liefert die Team-Combobox einer Arbeitskarte.

        Der Vertragshook ``[data-nv-ticket-team]`` markiert die Auswahl. Die
        Combobox selbst trägt ``data-nv-field='ticket-team'``; sie darf direkt
        das markierte Element sein oder darin liegen.
        """
        marker = card.locator("[data-nv-ticket-team]").first
        marker.wait_for(state="visible", timeout=20000)
        nested = marker.locator(
            "div[data-nv-combobox][data-nv-field='ticket-team']")
        if nested.count():
            return nested.first
        if marker.get_attribute("data-nv-field") == "ticket-team":
            return marker
        self.fail("Die Teamauswahl trägt nicht field='ticket-team'")

    def confirm_context_if_shown(self):
        aside = self.page.locator("aside[data-nv-context]")
        try:
            aside.wait_for(state="visible", timeout=3000)
        except PlaywrightError:
            return
        button = aside.locator(
            "[data-nv-context-foot] button.nv-primary").first
        if button.count() and button.is_visible():
            button.click()

    def assert_default_delete_protected(self, card):
        delete = card.locator("[data-nv-action='team-delete']")
        if delete.count():
            self.assertTrue(
                delete.first.is_disabled(),
                "Das Standardteam kann gelöscht werden")

    def _capture_request(self, request):
        if request.method != "POST" or "/api/ticket" not in request.url:
            return
        raw = request.post_data
        try:
            payload = json.loads(raw) if raw else {}
        except ValueError:
            payload = {}
        self.ticket_posts.append(payload)

    def assert_clean_page(self):
        self.assertEqual(
            [], self.page_errors, "Die Oberfläche erzeugte JavaScript-Fehler")

    # ---------- A: Navigation und Agents-Ansicht ----------

    def test_agents_view_has_tab_bar_and_agents_tab_is_default(self):
        """#/agents zeigt standardmäßig die Agentenliste mit unverändertem Kopf.

        Erwartung: Reiterleiste ``[data-nv-agents-tabs]`` mit den Reitern
        ``agents`` und ``teams``; die Leiste trägt nicht die Klasse
        ``nv-toolbar``. Im Agenten-Reiter existiert genau eine
        ``div.nv-toolbar`` mit ``[data-nv-action='agent-new']``; Liste
        ``div[data-nv-agent-list]`` und Suche bleiben vorhanden. Die
        Teams-Ansicht ist zunächst nicht sichtbar.
        """
        agent_list = self.open_agents()
        tabs = self.page.locator("[data-nv-agents-tabs]")
        self.assertEqual(1, tabs.count(), "Die Reiterleiste fehlt")
        classes = (tabs.get_attribute("class") or "").split()
        self.assertNotIn(
            "nv-toolbar", classes,
            "Die Reiterleiste darf nicht die Klasse nv-toolbar tragen")
        self.assertEqual(
            1, tabs.locator("[data-nv-agents-tab='agents']").count(),
            "Der Agenten-Reiter fehlt")
        self.assertEqual(
            1, tabs.locator("[data-nv-agents-tab='teams']").count(),
            "Der Teams-Reiter fehlt")
        self.assertEqual(
            0, tabs.locator("[data-nv-agents-tab='models']").count(),
            "Der Modelle-Reiter erscheint ohne Feature models")

        agent_list.wait_for(state="visible", timeout=20000)
        self.assertEqual(
            1, self.page.locator("div.nv-toolbar").count(),
            "Der Agenten-Reiter hat nicht genau eine div.nv-toolbar")
        self.assertEqual(
            1,
            self.page.locator(
                "div.nv-toolbar [data-nv-action='agent-new']").count(),
            "Der „Neuer Agent“-Knopf fehlt in div.nv-toolbar")
        self.assertGreaterEqual(
            self.page.locator("input[data-nv-search-input]").count(), 1,
            "Die Agentensuche fehlt")
        teams_view = self.page.locator("[data-nv-teams-view]")
        self.assertFalse(
            teams_view.is_visible() if teams_view.count() else False,
            "Die Teams-Ansicht ist im Agenten-Reiter sichtbar")

        tabs.locator("[data-nv-agents-tab='teams']").click()
        self.page.locator("[data-nv-teams-view]").wait_for(
            state="visible", timeout=20000)
        tabs.locator("[data-nv-agents-tab='agents']").click()
        self.page.locator("[data-nv-agent-list]").wait_for(
            state="visible", timeout=20000)
        self.assert_clean_page()

    def test_models_tab_appears_only_with_the_models_feature(self):
        """Der Reiter Modelle erscheint erst mit aktivem Feature models.

        Erwartung: Mit aktivem Feature ``models`` zeigt die Reiterleiste die
        Reihenfolge agents, teams, models; ein Klick auf models öffnet
        ``#/models`` mit ``[data-nv-models-view]`` und markiert den Reiter als
        aktiv. Ohne das Feature bleibt es bei genau zwei Reitern (siehe
        Standardfall ``test_agents_view_has_tab_bar_and_agents_tab_is_default``).
        """
        status, body = self.api_post(
            "/api/settings", {"features": {"models": True}})
        self.assertEqual(200, status, body)
        context = self.browser.new_context(
            viewport={"width": 1500, "height": 1100})
        try:
            page = context.new_page()
            errors = []
            page.on("pageerror", lambda error: errors.append(str(error)))
            page.goto(self.base + "/#t=" + self.token)
            page.locator("main#nv-main[data-nv-view='home']").wait_for(
                state="visible", timeout=25000)
            page.goto(self.base + "/#/agents")
            page.locator("[data-nv-agents-tabs]").wait_for(
                state="visible", timeout=20000)
            ids = page.evaluate(
                """() => Array.from(document.querySelectorAll(
                     '[data-nv-agents-tabs] [data-nv-agents-tab]')).map(
                       tab => tab.getAttribute('data-nv-agents-tab'))""")
            self.assertEqual(
                ["agents", "teams", "models"], ids,
                "Die Reiter stehen nicht in der Reihenfolge agents, teams, "
                "models: " + repr(ids))
            page.locator("[data-nv-agents-tab='models']").click()
            page.locator("[data-nv-models-view]").wait_for(
                state="visible", timeout=25000)
            self.assertTrue(
                page.url.endswith("#/models"),
                "Der Modelle-Reiter navigiert nicht auf #/models: " + page.url)
            self.assertEqual(
                "true", page.get_attribute(
                    "[data-nv-agents-tab='models']", "aria-selected"),
                "Der Modelle-Reiter ist nach dem Klick nicht aktiv")
            self.assertEqual(
                [], errors, "Die Oberfläche erzeugte JavaScript-Fehler")
        finally:
            context.close()
            status, body = self.api_post(
                "/api/settings", {"features": {"models": False}})
            self.assertEqual(200, status, body)

    def test_teams_route_renders_teams_view(self):
        """Die Route #/teams zeigt direkt die Teams-Ansicht."""
        view = self.open_teams_route()
        view.locator("[data-nv-team-list]").wait_for(
            state="visible", timeout=20000)
        self.assert_clean_page()

    # ---------- B: Teams-Reiter ----------

    def test_team_cards_mark_default_and_protect_delete(self):
        """Teamkarten nennen die wichtigsten Fakten und schützen das Standardteam.

        Erwartung: ``[data-nv-team-list]`` enthält je Team ein
        ``article[data-nv-team]``; das Standardteam trägt
        ``data-nv-team-default="true"`` und einen Standard-Badge und ist nicht
        löschbar. Das Nicht-Standardteam bietet Öffnen, Bearbeiten und Löschen
        und zeigt Mitglieder sowie die Zahl der Modellüberschreibungen.
        """
        view = self.open_teams()
        team_list = view.locator("[data-nv-team-list]")
        team_list.wait_for(state="visible", timeout=20000)
        self.wait_until(
            lambda: team_list.locator("article[data-nv-team]").count() == 2,
            timeout=20, message="Die Teamliste wurde nicht gefüllt")

        default = team_list.locator("article[data-nv-team='default']")
        self.assertEqual(
            "true", default.get_attribute("data-nv-team-default"),
            "Das Standardteam ist nicht markiert")
        self.assertRegex(
            default.inner_text() or "", r"(?i)default|standard",
            "Das Standardteam ist nicht als Standard beschriftet")
        self.assertIn("tester", default.inner_text() or "",
                      "Die Standardkarte nennt den Agenten tester nicht")
        self.assert_default_delete_protected(default)

        fokus = team_list.locator("article[data-nv-team='fokus']")
        fokus.wait_for(state="visible", timeout=20000)
        for action in ("team-open", "team-edit", "team-delete"):
            self.assertEqual(
                1, fokus.locator(f"[data-nv-action='{action}']").count(),
                f"Der Nicht-Standardkarte fehlt die Aktion {action}")
        delete = fokus.locator("[data-nv-action='team-delete']")
        self.assertFalse(
            delete.first.is_disabled(),
            "Ein normales Team lässt sich nicht löschen")
        text = fokus.inner_text() or ""
        self.assertIn("helper", text,
                      "Die Karte nennt den Agenten helper nicht")
        self.assertRegex(
            text, r"(?i)überschrieben|overridden",
            "Die Karte nennt die Modellüberschreibung nicht: " + repr(text))
        self.assertRegex(
            text, r"\b1\b",
            "Die Karte nennt die Zahl der Überschreibungen nicht: "
            + repr(text))
        self.assert_clean_page()

    def test_team_details_open_in_context_sidebar(self):
        """team-open öffnet die Detailansicht im dynamischen Kontext-Panel."""
        view = self.open_teams()
        fokus = view.locator("article[data-nv-team='fokus']")
        fokus.wait_for(state="visible", timeout=20000)
        fokus.locator("[data-nv-action='team-open']").click()

        aside = self.page.locator("aside[data-nv-context]")
        aside.wait_for(state="visible", timeout=20000)
        detail = aside.locator("[data-nv-team-detail='fokus']")
        detail.wait_for(state="visible", timeout=20000)
        member = aside.locator("[data-nv-team-member='helper']")
        member.wait_for(state="visible", timeout=20000)
        member_text = member.inner_text() or ""
        self.assertIn(
            "opencode/helper-modell", member_text,
            "Die Mitgliedszeile nennt das effektive Modell nicht: "
            + repr(member_text))
        self.assertRegex(
            member_text, r"(?i)überschrieben|overridden",
            "Der Überschreibungsmarker fehlt in der Mitgliedszeile: "
            + repr(member_text))
        self.assert_clean_page()

    def test_team_create_two_step_requires_agent_and_adds_card(self):
        """Anlegen ist zweistufig, verlangt mindestens einen Agenten und speichert.

        Schritt 1: Name ``[data-nv-team-name]`` (editierbar), Agenten-Picker
        ``[data-nv-agent-picker]`` mit Suche und allen globalen Agenten,
        opencode-Zeilen. Ohne Auswahl meldet ``[data-nv-form-error]`` die
        Pflicht und der Editor bleibt in Schritt 1. Mit Auswahl führt
        ``[data-nv-team-next]`` zu Schritt 2; dort setzt die Modell-Combobox
        ``[data-nv-team-agent-model]`` eine Überschreibung (Marker
        ``[data-nv-team-override]``). Speichern legt das Team an und zeigt die
        neue Karte.
        """
        view = self.open_teams()
        view.locator("[data-nv-action='team-new']").click()
        aside = self.page.locator("aside[data-nv-editview]")
        aside.wait_for(state="visible", timeout=20000)
        editor = aside.locator("[data-nv-team-editor]")
        editor.wait_for(state="visible", timeout=20000)
        editor.locator("[data-nv-team-step='agents']").wait_for(
            state="visible", timeout=20000)

        name_input = editor.locator("[data-nv-team-name]")
        name_input.wait_for(state="visible", timeout=20000)
        self.assertFalse(name_input.is_disabled(),
                         "Das Namensfeld ist beim Anlegen gesperrt")
        self.assertIsNone(name_input.get_attribute("readonly"),
                          "Das Namensfeld ist beim Anlegen nur lesbar")

        picker = editor.locator("[data-nv-agent-picker]")
        picker.wait_for(state="visible", timeout=20000)
        self.assertEqual(
            1, picker.locator("[data-nv-agent-picker-search]").count(),
            "Dem Agenten-Picker fehlt die Suche")
        for agent in ("tester", "helper", "vibe-agent"):
            self.assertEqual(
                1, picker.locator(f"[data-nv-agent-option='{agent}']").count(),
                f"Der Agenten-Picker listet {agent!r} nicht")
        self.assertEqual(
            1,
            editor.locator(
                "[data-nv-team-opencode-toggle='general']").count(),
            "Die opencode-Zeile general fehlt im Agenten-Schritt")

        editor.locator("[data-nv-team-next]").click()
        error = editor.locator("[data-nv-form-error]")
        self.wait_until(
            lambda: error.is_visible(), timeout=10,
            message="Die Pflicht zur Agentenauswahl wird nicht gemeldet")
        self.assertRegex(
            error.inner_text() or "",
            r"(?i)at least one agent|mindestens einen Agenten",
            "Die Meldung nennt die Pflichtauswahl nicht")
        self.assertEqual(
            1, editor.locator("[data-nv-team-step='agents']").count(),
            "Der Editor wechselt trotz leerer Auswahl zu Schritt 2")

        name_input.fill("neu")
        picker.locator(
            "[data-nv-agent-option='tester'] input[type='checkbox']").check()
        editor.locator("[data-nv-team-next]").click()
        editor.locator("[data-nv-team-step='models']").wait_for(
            state="visible", timeout=20000)

        model = editor.locator("[data-nv-team-agent-model='tester']")
        model.wait_for(state="visible", timeout=20000)
        self.assertIsNotNone(
            model.get_attribute("data-nv-model-picker"),
            "GH-258: Die Team-Modellüberschreibung nutzt nicht den "
            "neuen Modell-Picker")
        self.assertEqual(
            0, model.locator("div[data-nv-quick-filters]").count(),
            "GH-258: Die Team-Modellüberschreibung enthält noch "
            "Quick-Filter-Boxen")
        self.assertEqual(
            0, model.locator("select[data-nv-quick-filter]").count(),
            "GH-258: Die Team-Modellüberschreibung enthält noch "
            "Quick-Filter-Selects")
        self.select_combobox(model, "opencode/tester-modell")
        marker = editor.locator("[data-nv-team-override='tester']")
        self.wait_until(
            lambda: marker.is_visible(), timeout=10,
            message="Der Überschreibungsmarker erscheint nicht")
        self.close_comboboxes(editor)
        editor.locator("[data-nv-team-save]").click()

        def saved():
            teams = self.read_teams()["teams"]
            return any(team.get("name") == "neu" for team in teams)

        self.wait_until(saved, timeout=20,
                        message="Das neue Team wurde nicht gespeichert")
        neu = next(team for team in self.read_teams()["teams"]
                   if team.get("name") == "neu")
        self.assertEqual(
            [{"name": "tester", "model": "opencode/tester-modell"}],
            neu.get("agents"),
            "Die Agentenauswahl samt Modell wurde nicht gespeichert")
        self.wait_until(
            lambda: view.locator(
                "[data-nv-team-list] article[data-nv-team='neu']").count() == 1,
            timeout=20, message="Die neue Teamkarte erscheint nicht")
        self.assert_clean_page()

    def test_team_edit_updates_state_and_name_is_readonly(self):
        """Bearbeiten übernimmt Änderungen und sperrt den Teamnamen.

        Vorbedingung: Team ``fokus`` mit ``helper`` und Modellüberschreibung.
        Erwartung: Auf dem Agenten-Schritt ist der Name nicht änderbar
        (Feld fehlt oder ist schreibgeschützt); die Auswahl ist vorbelegt. Nach
        Wechsel zu Schritt 2 ändert die Modell-Combobox das Modell, und
        Speichern schreibt es nach ``teams.json``.
        """
        view = self.open_teams()
        fokus = view.locator("article[data-nv-team='fokus']")
        fokus.wait_for(state="visible", timeout=20000)
        fokus.locator("[data-nv-action='team-edit']").click()

        aside = self.page.locator("aside[data-nv-editview]")
        aside.wait_for(state="visible", timeout=20000)
        editor = aside.locator("[data-nv-team-editor]")
        editor.locator("[data-nv-team-step='agents']").wait_for(
            state="visible", timeout=20000)

        name_input = editor.locator("[data-nv-team-name]")
        if name_input.count():
            first = name_input.first
            self.assertTrue(
                first.is_disabled()
                or first.get_attribute("readonly") is not None,
                "Der Teamname ist beim Bearbeiten änderbar")

        helper = editor.locator(
            "[data-nv-agent-option='helper'] input[type='checkbox']")
        self.assertTrue(helper.is_checked(),
                        "Die Agentenauswahl ist beim Bearbeiten nicht vorbelegt")
        editor.locator("[data-nv-team-next]").click()
        editor.locator("[data-nv-team-step='models']").wait_for(
            state="visible", timeout=20000)

        model = editor.locator("[data-nv-team-agent-model='helper']")
        model.wait_for(state="visible", timeout=20000)
        self.select_combobox(model, "opencode/vibe-modell")
        self.close_comboboxes(editor)
        team_save = editor.locator("[data-nv-team-save]")
        self.assertEqual(
            "Save team",
            (team_save.inner_text() or "").strip(),
            "Der Team-Knopf heißt nicht eindeutig „Save team“: "
            + repr(team_save.inner_text() or ""))
        team_save.click()

        def updated():
            teams = self.read_teams()["teams"]
            current = next(
                (team for team in teams if team.get("name") == "fokus"), {})
            return current.get("agents") == [
                {"name": "helper", "model": "opencode/vibe-modell"}]

        self.wait_until(updated, timeout=20,
                        message="Die Bearbeitung wurde nicht gespeichert")
        self.assert_clean_page()

    def test_team_delete_removes_card_and_keeps_default(self):
        """Löschen entfernt ein Nicht-Standardteam, das Standardteam bleibt."""
        view = self.open_teams()
        fokus = view.locator("article[data-nv-team='fokus']")
        fokus.wait_for(state="visible", timeout=20000)
        fokus.locator("[data-nv-action='team-delete']").click()
        self.confirm_context_if_shown()

        self.wait_until(
            lambda: view.locator(
                "[data-nv-team-list] article[data-nv-team='fokus']").count() == 0,
            timeout=20, message="Das gelöschte Team bleibt als Karte sichtbar")
        names = [team.get("name") for team in self.read_teams()["teams"]]
        self.assertNotIn("fokus", names,
                         "Das gelöschte Team steht noch in teams.json")
        self.assertIn("default", names,
                      "Das Standardteam wurde beim Löschen entfernt")
        self.assert_clean_page()

    def test_team_editor_shows_opencode_rows_for_opencode_harness(self):
        """Die opencode-Zeilen verhalten sich wie bisher.

        Vorbedingung: Team ``fokus`` mit aktivem general. Erwartung: general
        ist aktiviert und mit dem Vibe-Modell vorbelegt; explore ist
        deaktiviert und zeigt kein Modellfeld, bis es aktiviert wird; dann
        erbt es das Vibe-Modell.
        """
        view = self.open_teams()
        fokus = view.locator("article[data-nv-team='fokus']")
        fokus.wait_for(state="visible", timeout=20000)
        fokus.locator("[data-nv-action='team-edit']").click()

        editor = self.page.locator(
            "aside[data-nv-editview] [data-nv-team-editor]")
        editor.locator("[data-nv-team-step='agents']").wait_for(
            state="visible", timeout=20000)
        general = editor.locator("[data-nv-team-opencode-toggle='general']")
        self.assertTrue(general.is_checked(),
                        "Das aktive Team zeigt general nicht als aktiviert")
        general_model = editor.locator(
            "[data-nv-team-opencode-model-input='general']")
        general_model.wait_for(state="visible", timeout=15000)
        self.assertEqual(
            "opencode/vibe-modell",
            general_model.get_attribute("data-nv-value"),
            "Das Modell des opencode-Agenten ist nicht vorbelegt")

        explore = editor.locator("[data-nv-team-opencode-toggle='explore']")
        self.assertFalse(explore.is_checked(),
                         "explore ist unerwartet aktiviert")
        self.assertFalse(
            editor.locator(
                "[data-nv-team-opencode-model='explore']").is_visible(),
            "Das Modellfeld von explore ist ohne Aktivierung sichtbar")
        explore.check()
        self.wait_until(
            lambda: editor.locator(
                "[data-nv-team-opencode-model-input='explore']").count() == 1,
            timeout=10, message="Das Modellfeld von explore erscheint nicht")
        self.assertEqual(
            "opencode/vibe-modell",
            editor.locator(
                "[data-nv-team-opencode-model-input='explore']")
            .get_attribute("data-nv-value"),
            "Das aktivierte explore-Modell erbt nicht das Vibe-Modell")
        for role, locator in (("general", general_model),
                              ("explore", editor.locator(
                                  "[data-nv-team-opencode-model-input='explore']"))):
            self.assertIsNotNone(
                locator.get_attribute("data-nv-model-picker"),
                "GH-258: Die opencode-Modellauswahl %r nutzt nicht den "
                "neuen Modell-Picker" % role)
            self.assertEqual(
                0, locator.locator("div[data-nv-quick-filters]").count(),
                "GH-258: Die opencode-Modellauswahl %r enthält noch "
                "Quick-Filter-Boxen" % role)
            self.assertEqual(
                0, locator.locator("select[data-nv-quick-filter]").count(),
                "GH-258: Die opencode-Modellauswahl %r enthält noch "
                "Quick-Filter-Selects" % role)
        self.assert_clean_page()

    def test_editor_inputs_share_the_common_nova_input_style(self):
        """GH-275: Eingabefelder im Team-Editor folgen dem gemeinsamen Stil.

        Vorbedingung: Teams-Ansicht, Editor für Team ``fokus`` geöffnet
        (opencode general aktiv).
        Aktion: Name-, Agenten-Picker-, opencode-Modell- und
        Agenten-Modellfeld gegen ein ``.nv-card``-Referenzfeld derselben
        Seite messen (Rand, Radius, Hintergrund, Innenabstand, Schrift).
        Erwartung: alle genannten Werte stimmen überein; die Breite ist nicht
        Teil des Vertrags. Combobox-Eingaben tragen links ein Suchsymbol und
        halten deshalb bewusst einen größeren linken Innenabstand - für sie
        entfällt nur ``padding-left``, alle anderen Merkmale bleiben Vertrag.
        """
        view = self.open_teams()
        fokus = view.locator("article[data-nv-team='fokus']")
        fokus.wait_for(state="visible", timeout=20000)
        fokus.locator("[data-nv-action='team-edit']").click()
        aside = self.page.locator("aside[data-nv-editview]")
        editor = aside.locator("[data-nv-team-editor]")
        editor.locator("[data-nv-team-step='agents']").wait_for(
            state="visible", timeout=20000)
        combobox_properties = [
            prop for prop in self.INPUT_STYLE_PROPERTIES
            if prop != "padding-left"]

        self.assert_shares_nova_input_style(
            editor.locator("[data-nv-team-name]"), "[data-nv-team-name]")
        self.assert_shares_nova_input_style(
            editor.locator("[data-nv-agent-picker-search]"),
            "[data-nv-agent-picker-search]")
        general_model = editor.locator(
            "[data-nv-team-opencode-model-input='general']")
        general_model.wait_for(state="visible", timeout=15000)
        self.assert_shares_nova_input_style(
            general_model.locator("input[data-nv-combobox-input]"),
            "opencode-Modellfeld general", combobox_properties)

        editor.locator("[data-nv-team-next]").click()
        editor.locator("[data-nv-team-step='models']").wait_for(
            state="visible", timeout=20000)
        agent_model = editor.locator("[data-nv-team-agent-model='helper']")
        agent_model.wait_for(state="visible", timeout=20000)
        self.assert_shares_nova_input_style(
            agent_model.locator("input[data-nv-combobox-input]"),
            "Agenten-Modellfeld helper", combobox_properties)
        self.assert_clean_page()

    def test_opencode_rows_hidden_for_non_opencode_harness(self):
        """Bei einem anderen Harness fehlen die opencode-Zeilen im Editor."""
        view = self.open_teams()
        api_view = self.api_json("/api/teams")
        api_view["opencode_supported"] = False
        api_view["harness"] = "pi"

        def serve_variant(route, request):
            route.fulfill(status=200, content_type="application/json",
                          body=json.dumps(api_view, ensure_ascii=False))

        self.page.route("**/api/teams", serve_variant)
        self.page.reload()
        view = self.page.locator("[data-nv-teams-view]")
        view.wait_for(state="visible", timeout=25000)
        self.wait_until(
            lambda: view.locator(
                "article[data-nv-team='fokus']").count() == 1,
            timeout=20, message="Die Teamliste fehlt nach dem Reload")
        view.locator(
            "article[data-nv-team='fokus'] [data-nv-action='team-edit']").click()
        editor = self.page.locator(
            "aside[data-nv-editview] [data-nv-team-editor]")
        editor.locator("[data-nv-team-step='agents']").wait_for(
            state="visible", timeout=20000)
        self.assertEqual(
            0, editor.locator("[data-nv-team-opencode-row]").count(),
            "opencode-Agenten erscheinen bei einem anderen Harness")
        self.assert_clean_page()

    # ---------- D: Projekteinstellungen ----------

    def test_project_settings_team_combobox_toggle_and_no_ticket_rows(self):
        """Projektteam und Schalter bleiben, die Ticket-Zuordnung entfällt.

        Erwartung: Team-Combobox (``field='team'``), Schalter
        ``[data-nv-project-team-per-workpackage]`` und lesende
        Agentenübersicht. Nach Aktivieren des Schalters existieren keine
        Zeilen ``[data-nv-project-team-ticket]`` und keine Combobox
        ``field='ticket-team'`` in der Sektion. Teamwahl und Schalter werden
        gespeichert und überleben den Reload.
        """
        section = self.open_project_settings()
        combo = section.locator(
            "div[data-nv-combobox][data-nv-field='team']").first
        combo.wait_for(state="visible", timeout=20000)
        self.assertEqual(
            "default", combo.get_attribute("data-nv-value"),
            "Das Projekt startet nicht mit dem Standardteam")
        tester = section.locator("[data-nv-project-team-agent='tester']")
        tester.wait_for(state="visible", timeout=20000)
        self.assertIn(
            "opencode/tester-modell", tester.inner_text(),
            "Die lesende Modellübersicht zeigt das Agentenmodell nicht")
        toggle = section.locator("[data-nv-project-team-per-workpackage]")
        self.assertEqual(
            1, toggle.count(),
            "Der Schalter [data-nv-project-team-per-workpackage] fehlt")

        self.select_combobox(combo, "fokus")
        self.close_comboboxes(section)
        self.wait_api(
            f"/api/project-team?name={PROJECT}",
            lambda data: data.get("team") == "fokus",
            message="Die Projekt-Teamwahl wurde nicht gespeichert")
        helper = section.locator("[data-nv-project-team-agent='helper']")
        helper.wait_for(state="visible", timeout=20000)
        self.assertIn("opencode/helper-modell", helper.inner_text(),
                      "Das überschriebene Teammodell fehlt")

        toggle = section.locator("[data-nv-project-team-per-workpackage]")
        toggle.click()
        self.wait_api(
            f"/api/project-team?name={PROJECT}",
            lambda data: data.get("per_workpackage") is True,
            message="Der Schalter je Arbeitspaket wurde nicht gespeichert")
        self.assertEqual(
            0, self.page.locator("[data-nv-project-team-ticket]").count(),
            "Die Ticket-Zuordnungszeilen sind trotz aktivem Schalter vorhanden")
        self.assertEqual(
            0,
            section.locator(
                "div[data-nv-combobox][data-nv-field='ticket-team']").count(),
            "Die Ticket-Team-Combobox ist in den Einstellungen vorhanden")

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
        self.assertTrue(
            section.locator(
                "[data-nv-project-team-per-workpackage]").is_checked(),
            "Der Schalter je Arbeitspaket ging beim Reload verloren")
        self.assertEqual(
            0, self.page.locator("[data-nv-project-team-ticket]").count(),
            "Die Ticket-Zuordnungszeilen sind nach dem Reload vorhanden")
        self.assert_clean_page()

    # ---------- E: Teamauswahl auf den Arbeitskarten ----------

    def test_work_cards_have_no_team_dropdown_without_per_workpackage(self):
        """Ohne „Team pro Arbeitspaket“ tragen die Karten keine Teamauswahl."""
        panel = self.open_project_work()
        panel.locator("article[data-nv-ticket='AP-1']").wait_for(
            state="visible", timeout=20000)
        self.assertEqual(
            0, panel.locator("[data-nv-ticket-team]").count(),
            "Ohne aktivierten Schalter erscheint eine Teamauswahl auf den "
            "Arbeitskarten")
        self.assert_clean_page()

    def test_work_cards_show_team_dropdown_only_for_draft_and_ready(self):
        """Nur Entwurf- und Bereit-Karten tragen die Teamauswahl.

        Erwartung: ``article[data-nv-ticket='AP-1']`` (Entwurf) und
        ``article[data-nv-ticket='AP-3']`` (Bereit) enthalten
        ``[data-nv-ticket-team]`` mit ``data-nv-field='ticket-team'`` und dem
        Projekt-Standardteam als Wert; die Auswahl steht zwischen
        ``.nv-ticket-title`` und ``.nv-ticket-actions``. In Progress,
        Erledigt sowie Bug-/Feedback-Karten tragen keine Auswahl.
        """
        self.set_project_team(team="default", per_workpackage=True)
        panel = self.open_project_work()
        draft = panel.locator("article[data-nv-ticket='AP-1']")
        ready = panel.locator("article[data-nv-ticket='AP-3']")
        draft.wait_for(state="visible", timeout=20000)
        ready.wait_for(state="visible", timeout=20000)

        for card, label in ((draft, "Entwurf"), (ready, "Bereit")):
            self.assertEqual(
                1, card.locator("[data-nv-ticket-team]").count(),
                f"Die {label}-Karte hat keine Teamauswahl")
            combo = self.ticket_team_combo(card)
            self.assertEqual(
                "ticket-team", combo.get_attribute("data-nv-field"),
                f"Die {label}-Teamauswahl hat nicht field='ticket-team'")
            self.assertEqual(
                "default", combo.get_attribute("data-nv-value"),
                f"Die {label}-Teamauswahl zeigt nicht das Projektteam")
            in_order = card.evaluate(
                """node => {
                     const title = node.querySelector('.nv-ticket-title');
                     const team = node.querySelector('[data-nv-ticket-team]');
                     const actions = node.querySelector('.nv-ticket-actions');
                     if (!title || !team || !actions) return false;
                     const following = Node.DOCUMENT_POSITION_FOLLOWING;
                     return !!(title.compareDocumentPosition(team) & following)
                       && !!(team.compareDocumentPosition(actions) & following);
                   }""")
            self.assertTrue(
                in_order,
                f"Die {label}-Teamauswahl steht nicht zwischen Titel und "
                "Aktionen")

        for selector, label in (
                ("article[data-nv-ticket='AP-5']", "In Progress"),
                ("article[data-nv-ticket='AP-4']", "Erledigt"),
                ("article[data-nv-ticket='B-2']", "Bug"),
                ("article[data-nv-ticket='F-3']", "Feedback")):
            card = panel.locator(selector)
            self.assertEqual(
                1, card.count(), f"Die {label}-Karte fehlt im DOM")
            self.assertEqual(
                0, card.locator("[data-nv-ticket-team]").count(),
                f"Die {label}-Karte trägt unerwartet eine Teamauswahl")
        self.assert_clean_page()

    def test_work_card_team_selection_posts_and_persists_locally(self):
        """Die Auswahl einer anderen Mannschaft wird lokal gespeichert.

        Erwartung: Das Wählen von ``fokus`` an ``AP-1`` sendet
        ``POST /api/ticket`` mit ``action='team'``, ``name='proj'``,
        ``id='AP-1'`` und ``team='fokus'``, schreibt das Team in die lokale
        ``.vibe/tickets.json`` und zeigt den neuen Wert in der Auswahl.
        """
        self.set_project_team(team="default", per_workpackage=True)
        panel = self.open_project_work()
        card = panel.locator("article[data-nv-ticket='AP-1']")
        card.wait_for(state="visible", timeout=20000)
        combo = self.ticket_team_combo(card)
        self.assertEqual("default", combo.get_attribute("data-nv-value"),
                         "Die Auswahl startet nicht beim Projektteam")

        self.select_combobox(combo, "fokus")
        self.wait_api(
            f"/api/project-team?name={PROJECT}",
            lambda data: any(
                ticket.get("id") == "AP-1" and ticket.get("team") == "fokus"
                for ticket in data.get("tickets", [])),
            message="Das Team des Arbeitspakets wurde nicht gespeichert")

        stored = self.read_tickets()
        by_id = {ticket["id"]: ticket for ticket in stored["tickets"]}
        self.assertEqual(
            "fokus", by_id["AP-1"].get("team"),
            "Das Arbeitspaket-Team fehlt im lokalen Ticketspeicher")
        def shows_fokus():
            nested = card.locator(
                "[data-nv-ticket-team] "
                "div[data-nv-combobox][data-nv-field='ticket-team']")
            return bool(nested.count()) and nested.first.get_attribute(
                "data-nv-value") == "fokus"

        self.wait_until(
            shows_fokus, timeout=15,
            message="Die Auswahl zeigt den neuen Wert nicht")
        self.assertTrue(
            any(post.get("action") == "team"
                and post.get("name") == PROJECT
                and post.get("id") == "AP-1"
                and post.get("team") == "fokus"
                for post in self.ticket_posts),
            "Der POST /api/ticket {action:'team'} wurde nicht beobachtet: "
            + repr(self.ticket_posts))
        self.assert_clean_page()


if __name__ == "__main__":
    unittest.main()
