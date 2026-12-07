"""Browserabnahme der Modellliste in „Agenten & Teams“ (GH-264).

Die Modellliste war früher eine Sektion der Einstellungen. Seit GH-264 lebt
sie als eigener Reiter ``#/models`` in der Agents-Ansicht. Die fachlichen
Prüfungen der Sektion bleiben erhalten und zielen jetzt auf diese Ansicht:
Tabelle, Schnellfilter (UND mit dem Bestandsfilter), konfigurierte Modelle,
Refresh samt Rückmeldungen, Detailansicht mit Fakten/Einschätzungen und
Preisquelle, Leer- und Fehlerzustand sowie die Übersetzung des Stand-Datums.

Aufruf: python3 -m unittest tests.browser.test_models_ui -v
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
SRC = REPO / "src"
WEB = REPO / "bin" / "vibe-web.py"

PROJECT = "proj"

FAKE_MODELS = "opencode/test-modell\nopencode/vibe-modell\nopencode/neu\n"

TESTER_AGENT = """---
description: Tester mit Coder-Rolle
mode: subagent
model: opencode/test-modell
---

Tester-Prompt.
"""

# Standardprofile werden von profiles_load ergänzt (Vertrag §Backend 2);
# „meins" bleibt als nutzerdefiniertes Profil erhalten. Der Coder der
# Agent-Einstellungen (tester → opencode/test-modell) ist das Modell hinter
# „Default" für die Rolle coder.
PROFILES_SEED = {
    "aktiv": "default",
    "rollen": {"tester": "coder", "vibe-agent": "vibe"},
    "profile": {"meins": {"coder": "opencode/vibe-modell"}},
}

FAKE_OPENCODE = """#!/usr/bin/env bash
case "$1" in
  --version)
    printf 'opencode 2.1.4\\n'
    exit 0
    ;;
  models)
    if [ -n "$GH264_FAKE_MODELS_FILE" ] && [ -f "$GH264_FAKE_MODELS_FILE" ]; then
      cat "$GH264_FAKE_MODELS_FILE"
    fi
    exit 0
    ;;
esac
exit 2
"""

# Isolierter Lokalkatalog für die Modelldetail-Abnahme: ein vollständiger
# Eintrag, ein Eintrag mit unbekanntem Preis und ein Harness-Modell ohne
# Eintrag. Damit sind genau zwei von drei Modellen unvollständig.
BROWSER_MODEL_CATALOG = {
    "schema": 2,
    "version": "2026-11-27.1",
    "stand": "2026-11-27",
    "waehrung": "USD",
    "einheit": "1 Mio. Tokens",
    "hinweis": "Testkatalog für die Browserabnahme der Modellliste.",
    "quellen": [
        {"name": "opencode models", "datum": "2026-11-27",
         "zweck": "Modell-IDs"},
        {"name": "models.dev API", "datum": "2026-11-27",
         "zweck": "Fakten und Preise"},
    ],
    "modelle": [
        {
            "id": "opencode/vibe-modell",
            "name": "Vibe Modell",
            "anbieter": "OpenCode Zen",
            "id_status": "bestaetigt",
            "id_beleg": {"quelle": "opencode models", "datum": "2026-11-27"},
            "preis": {
                "status": "bekannt", "waehrung": "USD",
                "einheit": "1 Mio. Tokens", "stand": "2026-11-27",
                "quelle": "models.dev API",
                "tarife": {"eingabe": 0.15, "ausgabe": 0.5},
            },
            "fakten": {
                "kontext": {"wert": "200.000 Token", "art": "fakt",
                            "quelle": "models.dev API",
                            "datum": "2026-11-27"},
            },
            "einschaetzungen": {
                "tempo": {"wert": "schnell", "art": "einschaetzung",
                          "quelle": "Altkatalog", "datum": "2026-11-27"},
            },
        },
        {
            "id": "opencode/test-modell",
            "name": "Test Modell",
            "anbieter": "OpenCode Zen",
            "id_status": "bestaetigt",
            "id_beleg": {"quelle": "opencode models", "datum": "2026-11-27"},
            "preis": {"status": "unbekannt", "grund": "kein belegter Preis"},
            "fakten": {},
            "einschaetzungen": {},
        },
    ],
}


def free_port():
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


class _FakeOpenCodeHandler(BaseHTTPRequestHandler):
    """opencode-Server-Attrappe: antwortet leer, startet keine Modelle."""

    def log_message(self, *args):
        return

    def do_GET(self):
        body = json.dumps({"data": []}).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


class ModelsBrowserTest(unittest.TestCase):
    """Dashboard, Browser, opencode-Attrappe, isolierter Zustand."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        cls.root = Path(cls.tmp.name)
        project = cls.root / PROJECT
        (project / ".vibe").mkdir(parents=True)
        (project / ".vibe" / "project.env").write_text(
            "TYPE=generic\n", encoding="utf-8")
        (project / "FEEDBACK.md").write_text("# FEEDBACK\n", encoding="utf-8")
        (project / "TICKETS.md").write_text("# TICKETS\n", encoding="utf-8")
        (cls.root / "home" / ".config" / "opencode" / "agents").mkdir(
            parents=True, exist_ok=True)
        (cls.root / "tmp").mkdir(parents=True, exist_ok=True)
        cls.state_dir = cls.root / "_state"
        cls.state_dir.mkdir(parents=True)
        cls.tmux_dir = cls.root / "tmux"
        cls.tmux_dir.mkdir(parents=True)
        cls.log_dir = cls.root / "_logs"
        cls.log_dir.mkdir(parents=True)
        password = cls.log_dir / "opencode.password"
        password.write_text("gh264-ui-kennwort-42", encoding="utf-8")
        password.chmod(0o600)

        # opencode-STUB-Binary auf dem PATH (Modelle aus Datei, kein Netz).
        cls.fake_bin = cls.root / "fakebin"
        cls.fake_bin.mkdir()
        stub = cls.fake_bin / "opencode"
        stub.write_text(FAKE_OPENCODE, encoding="utf-8")
        stub.chmod(0o755)
        cls.models_source = cls.fake_bin / "models.txt"
        cls.models_source.write_text(FAKE_MODELS, encoding="utf-8")

        cls.port = free_port()
        cls.oc_port = free_port()
        cls._fake_http = ThreadingHTTPServer(
            ("127.0.0.1", cls.oc_port), _FakeOpenCodeHandler)
        cls._fake_http.daemon_threads = True
        cls._fake_thread = threading.Thread(
            target=cls._fake_http.serve_forever)
        cls._fake_thread.daemon = True
        cls._fake_thread.start()

        env = os.environ.copy()
        env["PYTHONPATH"] = str(SRC)
        for key in list(env):
            if key.startswith("VIBE") or key.startswith("SANDBOX") or key in (
                    "TMUX", "TMUX_PANE", "GH264_FAKE_MODELS_FILE"):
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
            "GH264_FAKE_MODELS_FILE": str(cls.models_source),
            "PATH": str(cls.fake_bin) + os.pathsep + env.get("PATH", ""),
            "PYTHONDONTWRITEBYTECODE": "1",
        })
        cls.env = env
        cls.server_log = open(cls.root / "web-server.log", "w",
                              encoding="utf-8")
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

    def setUp(self):
        # Unabhängiger Zustand je Fall: Fachdateien zurücksetzen. Die
        # gespeicherten Einstellungen werden ebenfalls gelöscht, damit der
        # Feature-Stand aus dem Init-Skript ({models: true, teams: true}) je
        # Fall deterministisch gilt und nicht aus einem früheren Test stammt.
        for name in ("gates.json", "limits.json", "models-cache.json",
                     "settings.json"):
            (self.state_dir / name).unlink(missing_ok=True)
        (self.state_dir / "profiles.json").write_text(
            json.dumps(PROFILES_SEED, ensure_ascii=False) + "\n",
            encoding="utf-8")
        self.models_source.write_text(FAKE_MODELS, encoding="utf-8")
        self.tester_agent = (
            self.root / "home" / ".config" / "opencode" / "agents"
            / "tester.md")
        self.tester_agent.write_text(TESTER_AGENT, encoding="utf-8")
        self.api_post("/api/language", {"language": "en"})
        self.api_post("/api/security", {"action": "password", "clear": True})
        self.page_errors = []
        self._post_requests = []
        self.context = self.browser.new_context(
            viewport={"width": 1400, "height": 900})
        self.page = self.context.new_page()
        self.page.on("pageerror",
                     lambda error: self.page_errors.append(str(error)))
        self.page.on(
            "request",
            lambda request: self._post_requests.append(request)
            if request.method == "POST" else None)
        self.context.add_init_script(
            "try { localStorage.setItem('nv-features', JSON.stringify("
            "{models: true, teams: true})); } catch (e) {}")

    def tearDown(self):
        self.page.close()
        self.context.close()

    # ---------- Helfer ----------

    def wait_until(self, predicate, timeout=20,
                   message="Bedingung nicht erfüllt"):
        deadline = time.time() + timeout
        while time.time() < deadline:
            if predicate():
                return
            self.page.wait_for_timeout(100)
        self.fail(message)

    def api_post(self, path, payload, token=None):
        body = json.dumps(payload).encode("utf-8")
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=15)
        try:
            conn.request("POST", path, body=body, headers={
                "Host": f"127.0.0.1:{self.port}",
                "X-Token": token or self.token,
                "Content-Type": "application/json",
                "Origin": f"http://127.0.0.1:{self.port}",
                "Sec-Fetch-Site": "same-origin"})
            resp = conn.getresponse()
            return resp.status, resp.read().decode("utf-8", "replace")
        finally:
            conn.close()

    def api_get(self, path):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=15)
        try:
            conn.request("GET", path, headers={
                "Host": f"127.0.0.1:{self.port}",
                "X-Token": self.token})
            resp = conn.getresponse()
            return resp.status, resp.read().decode("utf-8", "replace")
        finally:
            conn.close()

    def api_json(self, path):
        status, body = self.api_get(path)
        self.assertEqual(200, status, body)
        return json.loads(body)

    def boot(self):
        self.page.goto(self.base + "/#t=" + self.token)
        self.page.locator(
            "main#nv-main[data-nv-view='home']").wait_for(
                state="visible", timeout=25000)

    def models_view(self):
        view = self.page.locator("[data-nv-models-view]")
        view.wait_for(state="visible", timeout=20000)
        return view

    def open_models(self):
        """Öffnet die Modellliste über die eigene Route ``#/models``."""
        self.page.goto(self.base + "/#/models")
        self.page.locator(
            "main#nv-main[data-nv-view='agents']").wait_for(
                state="visible", timeout=25000)
        view = self.models_view()
        self.wait_until(
            lambda: view.locator("table[data-nv-models-table]").count() >= 1
            or view.locator("[data-nv-models-empty]").count() >= 1,
            timeout=30, message="Die Modellliste wird nicht gefüllt")
        return view

    def posts_to(self, path):
        payloads = []
        for request in self._post_requests:
            if request.url.split("?")[0].endswith(path):
                try:
                    payloads.append(json.loads(request.post_data or "{}"))
                except ValueError:
                    payloads.append({})
        return payloads

    def wait_for_post(self, path, predicate, timeout=20,
                      message="Post nicht empfangen"):
        self.wait_until(
            lambda: any(predicate(p) for p in self.posts_to(path)),
            timeout=timeout, message=message)

    def toast_text(self):
        toasts = self.page.locator("#nv-toasts")
        return (toasts.inner_text() if toasts.count() else "") or ""

    def assert_no_page_errors(self):
        self.assertEqual(
            [], self.page_errors, "Die Oberfläche erzeugte JavaScript-Fehler")


class ModelsRouteTest(ModelsBrowserTest):
    """Ort und Navigation: Reiter in Agenten & Teams statt Einstellungssektion."""

    def test_models_route_renders_the_view_and_marks_the_tab_active(self):
        """#/models zeigt die Modellansicht im Agenten-Reiter.

        Erwartung: Reiterleiste mit den Reitern agents, teams und models in
        dieser Reihenfolge; models trägt aria-selected=true. Die Ansicht
        ``[data-nv-models-view]`` liegt in ``[data-nv-agents-content]`` und
        enthält Werkzeugleiste (h2 + Refresh), Stand-Zeile, Schnellfilter,
        Bestandsfilter und Tabelle. Die Agentenliste wird nicht gerendert.
        """
        self.boot()
        view = self.open_models()
        tabs = self.page.locator("[data-nv-agents-tabs] [data-nv-agents-tab]")
        ids = tabs.evaluate_all(
            """tabs => tabs.map(tab => tab.getAttribute('data-nv-agents-tab'))""")
        self.assertEqual(
            ["agents", "teams", "models"], ids,
            "Die Reiter stehen nicht in der Reihenfolge agents, teams, models")
        self.assertEqual(
            "true",
            self.page.get_attribute(
                "[data-nv-agents-tab='models']", "aria-selected"),
            "Der Modelle-Reiter ist nicht als aktiv markiert")
        self.assertEqual(
            "false",
            self.page.get_attribute(
                "[data-nv-agents-tab='agents']", "aria-selected"),
            "Der Agenten-Reiter ist gleichzeitig als aktiv markiert")
        self.assertEqual(
            1, self.page.locator("[data-nv-agents-content] [data-nv-models-view]").count(),
            "Die Modellansicht liegt nicht im Agenten-Inhaltsbereich")
        toolbar = view.locator("div.nv-toolbar")
        toolbar.wait_for(state="visible", timeout=20000)
        self.assertTrue(
            (toolbar.locator("h2.nv-page-title").inner_text() or "").strip(),
            "Die Werkzeugleiste hat keinen Titel")
        self.assertRegex(
            toolbar.locator("h2.nv-page-title").inner_text() or "",
            re.compile(r"model", re.I), "Der Titel nennt nicht die Modelle")
        self.assertEqual(
            1, toolbar.locator("button[data-nv-action='models-refresh']").count(),
            "Der Aktualisieren-Knopf fehlt in der Werkzeugleiste")
        self.assertEqual(
            1, view.locator("[data-nv-models-stand]").count(),
            "Die Zeile mit dem Aktualisierungsstand fehlt")
        self.assertEqual(
            1, view.locator("div[data-nv-quick-filters]").count(),
            "Die Schnellfilterleiste fehlt")
        self.assertEqual(
            1, view.locator("input[data-nv-models-filter='configured']").count(),
            "Der Bestandsfilter für konfigurierte Modelle fehlt")
        self.assertEqual(
            1, view.locator("table[data-nv-models-table]").count(),
            "Die Modelltabelle fehlt")
        self.assertEqual(
            0, self.page.locator("[data-nv-agent-list]").count(),
            "Im Modelle-Reiter wird zusätzlich die Agentenliste gerendert")
        self.assert_no_page_errors()

    def test_models_tab_requires_the_feature_and_route_falls_back(self):
        """Ohne Feature models: genau zwei Reiter; #/models fällt zurück.

        Erwartung: In einem Kontext ohne Feature-Schalter ``models`` zeigt
        die Reiterleiste genau agents und teams. ``#/models`` rendert dann
        die Agentenliste statt der Modellansicht (kein
        ``[data-nv-models-view]``), und ``#/agents`` bleibt der Standard.
        """
        context = self.browser.new_context(
            viewport={"width": 1400, "height": 900})
        try:
            page = context.new_page()
            errors = []
            page.on("pageerror", lambda error: errors.append(str(error)))
            page.goto(self.base + "/#t=" + self.token)
            page.locator("main#nv-main[data-nv-view='home']").wait_for(
                state="visible", timeout=25000)
            page.goto(self.base + "/#/models")
            page.locator("main#nv-main[data-nv-view='agents']").wait_for(
                state="visible", timeout=25000)
            page.locator("[data-nv-agent-list]").wait_for(
                state="visible", timeout=25000)
            tabs = page.locator(
                "[data-nv-agents-tabs] [data-nv-agents-tab]")
            ids = tabs.evaluate_all(
                """tabs => tabs.map(
                     tab => tab.getAttribute('data-nv-agents-tab'))""")
            self.assertEqual(
                ["agents", "teams"], ids,
                "Ohne Feature models erscheint ein zusätzlicher Reiter: "
                + repr(ids))
            self.assertEqual(
                0, page.locator("[data-nv-models-view]").count(),
                "Ohne Feature models wird trotzdem die Modellansicht gerendert")
            self.assertEqual(
                "true",
                page.get_attribute(
                    "[data-nv-agents-tab='agents']", "aria-selected"),
                "Der Agenten-Reiter ist beim Rückfall nicht aktiv")
            page.goto(self.base + "/#/agents")
            page.locator("[data-nv-agent-list]").wait_for(
                state="visible", timeout=25000)
            self.assertEqual(
                1, page.locator("[data-nv-agents-tab='agents']").count(),
                "Der Agenten-Reiter ist auf #/agents nicht vorhanden")
            self.assertEqual([], errors,
                             "Die Oberfläche erzeugte JavaScript-Fehler")
        finally:
            context.close()

    def test_agents_route_stays_the_default_with_models_feature_on(self):
        """Mit aktivem Feature bleibt #/agents der Standard-Reiter.

        Erwartung: Der Modelle-Reiter ist vorhanden, aber nicht aktiv; die
        Agentenliste wird gerendert und keine Modellansicht.
        """
        self.boot()
        self.page.goto(self.base + "/#/agents")
        self.page.locator("[data-nv-agent-list]").wait_for(
            state="visible", timeout=25000)
        self.assertEqual(
            1, self.page.locator("[data-nv-agents-tab='models']").count(),
            "Der Modelle-Reiter fehlt trotz aktivem Feature")
        self.assertEqual(
            "true",
            self.page.get_attribute(
                "[data-nv-agents-tab='agents']", "aria-selected"),
            "Der Agenten-Reiter ist nicht der Standard")
        self.assertEqual(
            "false",
            self.page.get_attribute(
                "[data-nv-agents-tab='models']", "aria-selected"),
            "Der Modelle-Reiter ist ohne #/models aktiv")
        self.assertEqual(
            0, self.page.locator("[data-nv-models-view]").count(),
            "Auf #/agents wird zusätzlich die Modellansicht gerendert")
        self.assert_no_page_errors()

    def test_teams_tab_keeps_its_content(self):
        """Der Teams-Reiter bleibt unverändert erreichbar."""
        self.boot()
        self.page.goto(self.base + "/#/teams")
        self.page.locator("[data-nv-teams-view]").wait_for(
            state="visible", timeout=25000)
        self.assertEqual(
            "true",
            self.page.get_attribute(
                "[data-nv-agents-tab='teams']", "aria-selected"),
            "Der Teams-Reiter ist auf #/teams nicht aktiv")
        self.assert_no_page_errors()


class ModelsViewTest(ModelsBrowserTest):
    """Die Modellansicht selbst: Aufbau, Refresh, Tabelle, Leerzustand."""

    def test_view_layout_refresh_always_visible_and_no_catalogue_section(self):
        """Im eigenen Reiter ist die Liste immer sichtbar.

        Erwartung: kein ``details[data-nv-models]`` mit ``summary`` mehr;
        der Aktualisieren-Knopf steht sichtbar in der Werkzeugleiste, die
        Stand-Zeile existiert, die Tabelle ist direkt sichtbar. Die frühere
        Katalog-Beschreibung (``[data-nv-models-hint]``) und der entfernte
        „Model Catalogue“ (``details[data-nv-model-catalog]``,
        ``models-prices``) fehlen.
        """
        self.boot()
        view = self.open_models()
        self.assertEqual(
            0, view.locator("details[data-nv-models]").count(),
            "Die Modellliste steckt weiterhin in einem details-Bereich")
        self.assertEqual(
            0, view.locator("summary").count(),
            "Die Modellansicht hat weiterhin eine Zusammenfassung")
        refresh = view.locator("button[data-nv-action='models-refresh']")
        self.assertTrue(
            refresh.is_visible(), "Der Aktualisieren-Knopf ist nicht sichtbar")
        self.assertEqual(
            0, view.locator("[data-nv-models-hint]").count(),
            "Der Beschreibungstext zum Katalog ist nicht entfallen")
        self.assertNotRegex(
            view.inner_text() or "",
            re.compile(r"model catalogue|modellkatalog", re.I),
            "Die Ansicht nennt weiterhin den entfernten Modellkatalog")
        self.assertEqual(
            0, view.locator("details[data-nv-model-catalog]").count(),
            "Der entfernte Modellkatalog ist noch vorhanden")
        self.assertEqual(
            0, view.locator("button[data-nv-action='models-prices']").count(),
            "Die Aktion des entfernten Modellkatalogs ist noch vorhanden")
        table = view.locator("table[data-nv-models-table]")
        self.assertTrue(
            table.is_visible(),
            "Die Modelltabelle ist im eigenen Reiter nicht sichtbar")
        self.assert_no_page_errors()

    def test_refresh_redraws_the_stand_date(self):
        """Refresh schreibt den Cache und aktualisiert die Stand-Zeile."""
        self.boot()
        view = self.open_models()
        stand = view.locator("[data-nv-models-stand]")
        stand.wait_for(state="attached", timeout=20000)
        cache = self.state_dir / "models-cache.json"
        self.assertFalse(
            cache.exists(), "Vorbedingung: der Modell-Cache existiert bereits")
        view.locator("button[data-nv-action='models-refresh']").click()
        self.wait_for_post(
            "/api/agents", lambda p: p.get("action") == "refresh_models",
            message="Der Aktualisieren-Knopf sendet kein POST "
                    "{action:'refresh_models'}")
        self.wait_until(
            lambda: cache.exists(), timeout=30,
            message="Der Modell-Cache models-cache.json wurde nicht geschrieben")
        cache_data = json.loads(cache.read_text(encoding="utf-8"))
        self.assertTrue(
            cache_data.get("stand"), "Der Cache trägt kein „stand“-Datum")
        self.wait_until(
            lambda: any(ch.isdigit()
                        for ch in (stand.inner_text() or "")),
            timeout=20,
            message="[data-nv-models-stand] zeigt nach der Aktualisierung "
                    "kein Datum: " + repr(stand.inner_text()))
        self.assert_no_page_errors()

    def test_model_row_opens_editview_detail(self):
        """Modellzeile öffnet die Edit-View-Detailansicht, keine Detailzeile."""
        self.boot()
        view = self.open_models()
        view.locator("button[data-nv-action='models-refresh']").click()
        rows = view.locator("table[data-nv-models-table] tr[data-nv-model]")
        self.wait_until(
            lambda: rows.count() >= 1, timeout=30,
            message="Nach dem Refresh erscheinen keine Modellzeilen")
        rows.first.click()
        aside = self.page.locator("aside[data-nv-editview]")
        aside.wait_for(state="visible", timeout=20000)
        detail = aside.locator("[data-nv-model-detail]")
        detail.wait_for(state="visible", timeout=20000)
        self.assertTrue(
            (detail.inner_text() or "").strip(),
            "Die Modelldetail-Ansicht ist leer")
        self.assertEqual(
            0, view.locator("tr[data-nv-model-detail]").count(),
            "Die Modelldetails liegen weiterhin als eingebettete Zeile")
        self.page.keyboard.press("Escape")

    def test_model_detail_separates_facts_and_assessments(self):
        """Die Detailansicht trennt Fakten, Einschätzungen und Preisquelle.

        Vorbedingung: Testkatalog in ``<install>/models.json``, Feature
        ``models`` an; die Oberfläche läuft in der Harness-Sprache Englisch.
        Aktion: Modellzeile ``tr[data-nv-model='opencode/vibe-modell']`` in
        ``#/models`` anklicken. Erwartung: ``aside[data-nv-editview]`` zeigt
        ``[data-nv-model-detail]`` mit Provider/Price/Status, getrennten
        Blöcken „Facts“ (200.000 Token, Quelle ``models.dev API``) und
        „Assessments“ (``schnell``, Quelle ``Altkatalog``) sowie „Price
        source“; keine eingebettete Detailzeile. Kein JS-Fehler.
        """
        install = self.root / "_toolchain"
        install.mkdir(exist_ok=True)
        catalog = install / "models.json"
        catalog.write_text(
            json.dumps(BROWSER_MODEL_CATALOG, ensure_ascii=False),
            encoding="utf-8")
        try:
            self.boot()
            view = self.open_models()
            row = view.locator(
                "tr[data-nv-model='opencode/vibe-modell']")
            row.wait_for(state="visible", timeout=30000)
            row.click()

            aside = self.page.locator("aside[data-nv-editview]")
            aside.wait_for(state="visible", timeout=20000)
            detail = aside.locator("[data-nv-model-detail]")
            detail.wait_for(state="visible", timeout=20000)
            detail_text = detail.inner_text() or ""
            for label in ("Provider", "Price", "Status", "Facts",
                          "Assessments", "Price source"):
                with self.subTest(label=label):
                    self.assertIn(
                        label, detail_text,
                        "Die Modelldetail-Ansicht nennt %r nicht: %r"
                        % (label, detail_text))

            blocks = detail.evaluate(
                """node => {
                     const result = {};
                     Array.from(node.children).forEach(child => {
                       if (child.tagName !== 'DIV') return;
                       const label = child.querySelector(':scope > b');
                       if (label) result[label.textContent.trim()] = child.innerText;
                     });
                     return result;
                   }""")
            facts_text = blocks.get("Facts", "")
            assessments_text = blocks.get("Assessments", "")
            self.assertIn(
                "200.000 Token", facts_text,
                "Der Faktenblock nennt den Kontextwert nicht: %r" % facts_text)
            self.assertIn(
                "models.dev API", facts_text,
                "Der Faktenblock nennt die Faktenquelle nicht: %r" % facts_text)
            self.assertIn(
                "schnell", assessments_text,
                "Der Einschätzungsblock nennt die Einschätzung nicht: %r"
                % assessments_text)
            self.assertIn(
                "Altkatalog", assessments_text,
                "Der Einschätzungsblock nennt die Einschätzungsquelle nicht: %r"
                % assessments_text)
            self.assertNotIn(
                "Altkatalog", facts_text,
                "Fakten und Einschätzungen sind vermischt: %r" % facts_text)
            self.assertNotIn(
                "200.000 Token", assessments_text,
                "Fakten und Einschätzungen sind vermischt: %r" % assessments_text)
            self.assertRegex(
                detail_text, r"Price source:\s*models\.dev API",
                "Die Preisquelle fehlt in der Detailansicht: %r" % detail_text)
            self.assertEqual(
                0, view.locator("tr[data-nv-model-detail]").count(),
                "Die Modelldetails liegen weiterhin als eingebettete Zeile")
            self.page.keyboard.press("Escape")
            self.assert_no_page_errors()
        finally:
            catalog.unlink(missing_ok=True)

    def test_empty_state_without_model_data(self):
        """Ohne Modelldaten: leerer Zustand mit Hinweis auf Aktualisieren."""
        try:
            self.models_source.write_text("", encoding="utf-8")
            cache = self.state_dir / "models-cache.json"

            def no_models_reported():
                # Ein Cache aus einem vorherigen Fall darf die Vorbedingung
                # nicht verfälschen; ohne Cache liest der Server den Harness.
                cache.unlink(missing_ok=True)
                return not (self.api_json("/api/agents").get("models") or [])

            self.wait_until(
                no_models_reported, timeout=30,
                message="Der Harness meldet trotz fehlender Modelldaten "
                        "weiterhin Modelle")
            self.boot()
            view = self.open_models()
            empty = view.locator("[data-nv-models-empty]")
            empty.wait_for(state="visible", timeout=30000)
            self.assertTrue(
                (empty.inner_text() or "").strip(),
                "Der leere Zustand erklärt nichts")
            self.assertEqual(
                0, view.locator("[data-nv-models-error]").count(),
                "Ohne Backend-Fehler erscheint trotzdem ein Fehlerhinweis")
            self.assertTrue(
                view.locator(
                    "button[data-nv-action='models-refresh']").is_visible(),
                "Der Aktualisieren-Knopf fehlt im leeren Zustand")
        finally:
            self.models_source.write_text(FAKE_MODELS, encoding="utf-8")

    def test_empty_state_shows_the_models_error(self):
        """Ein Backend-Fehler erscheint im Leerzustand als Grund.

        Erwartung: Bei ``models=[]`` und gesetztem ``models_error`` zeigt
        ``[data-nv-models-empty]`` zusätzlich ``[data-nv-models-error]`` mit
        dem Fehlertext, damit der Nutzer nicht nur „keine Modelle“ sieht.
        """
        message = "Harness nicht erreichbar: Testfehler GH-264"
        payload = {
            "ok": True, "agents": [], "global_agents": [], "projects": [],
            "roles": {}, "models": [], "model_details": {},
            "configured_models": [], "info_unvollstaendig": [],
            "models_stand": "", "models_error": message,
            "default_models": {}, "standard_profiles": [], "profiles": {},
            "perms": {}, "perms_project": {}, "katalog": {}, "info": {},
        }

        def serve(route, request):
            route.fulfill(status=200, content_type="application/json",
                          body=json.dumps(payload, ensure_ascii=False))

        self.boot()
        self.page.route("**/api/agents", serve)
        view = self.open_models()
        empty = view.locator("[data-nv-models-empty]")
        empty.wait_for(state="visible", timeout=30000)
        error = view.locator("[data-nv-models-error]")
        error.wait_for(state="visible", timeout=20000)
        self.assertIn(message, error.inner_text() or "",
                      "Der Fehlergrund fehlt im Leerzustand")
        self.assert_no_page_errors()


class ModelsCatalogTest(ModelsBrowserTest):
    """Modelldetails aus einem isolierten Lokalkatalog (GH-124)."""

    def setUp(self):
        super().setUp()
        install = self.root / "_toolchain"
        install.mkdir(exist_ok=True)
        self.catalog_path = install / "models.json"
        self.catalog_path.write_text(
            json.dumps(BROWSER_MODEL_CATALOG, ensure_ascii=False),
            encoding="utf-8")

    def tearDown(self):
        self.catalog_path.unlink(missing_ok=True)
        super().tearDown()

    def open_models(self):
        """Öffnet die Modellansicht und wartet auf die Katalogzeilen."""
        view = super().open_models()
        self.wait_until(
            lambda: view.locator("tr[data-nv-model]").count() >= 3,
            timeout=30, message="Nach dem Öffnen fehlen Modellzeilen")
        return view

    def configured_ids(self, view):
        """IDs der als konfiguriert markierten Modellzeilen."""
        return view.evaluate(
            """view => Array.from(view.querySelectorAll('tr[data-nv-model]'))
                 .filter(row => row.hasAttribute('data-nv-configured')
                   || row.classList.contains('nv-configured'))
                 .map(row => row.getAttribute('data-nv-model'))""")

    def visible_ids(self, view):
        """IDs der tatsächlich sichtbaren Modellzeilen."""
        return view.evaluate(
            """view => Array.from(view.querySelectorAll('tr[data-nv-model]'))
                 .filter(row => {
                   const rect = row.getBoundingClientRect();
                   const style = getComputedStyle(row);
                   return rect.width > 0 && rect.height > 0
                     && style.display !== 'none' && style.visibility !== 'hidden';
                 })
                 .map(row => row.getAttribute('data-nv-model'))""")

    def row_style(self, view, model_id):
        """Sichtbare Stilmerkmale einer Modellzeile für den Hervorhebungscheck."""
        return view.locator("tr[data-nv-model='%s']" % model_id).evaluate(
            """node => {
                 const style = getComputedStyle(node);
                 const cell = node.querySelector('td');
                 const cellStyle = cell ? getComputedStyle(cell) : style;
                 return [style.backgroundColor, style.outlineColor,
                   style.outlineStyle, style.boxShadow, style.borderLeftColor,
                   cellStyle.backgroundColor, cellStyle.fontWeight,
                   cellStyle.color].join('|');
               }""")

    def set_configured_filter(self, view, enabled):
        """Schaltet den Filter für konfigurierte Modelle um."""
        box = view.locator("input[data-nv-models-filter='configured']")
        button = view.locator(
            "button[data-nv-action='models-filter-configured']")
        if box.count():
            if enabled:
                box.check()
            else:
                box.uncheck()
            return
        self.assertTrue(
            button.count(),
            "Es fehlt ein umschaltbarer Filter für konfigurierte Modelle")
        button.click()

    def test_configured_models_are_highlighted_and_filter_toggles(self):
        """Konfigurierte Modelle sind markiert; der Filter zeigt nur diese."""
        self.boot()
        view = self.open_models()

        self.assertIn(
            "OpenCode Zen",
            view.locator(
                "tr[data-nv-model='opencode/vibe-modell']").inner_text(),
            "Vorbedingung: der lokale Katalog liefert echte Modelldaten")
        configured = set(self.configured_ids(view))
        self.assertIn("opencode/test-modell", configured)
        self.assertIn("opencode/vibe-modell", configured)
        self.assertNotIn("opencode/neu", configured)
        self.assertNotEqual(
            self.row_style(view, "opencode/test-modell"),
            self.row_style(view, "opencode/neu"),
            "Konfigurierte Modellzeilen sind nicht visuell hervorgehoben")

        self.set_configured_filter(view, True)
        self.wait_until(
            lambda: set(self.visible_ids(view)) == configured,
            timeout=15,
            message="Der Filter zeigt nicht nur konfigurierte Modelle: %r"
                    % (self.visible_ids(view),))
        self.set_configured_filter(view, False)
        self.wait_until(
            lambda: len(self.visible_ids(view)) >= 3, timeout=15,
            message="Der Filter lässt sich nicht wieder ausschalten")
        self.assertIn("opencode/neu", self.visible_ids(view))
        self.assert_no_page_errors()

    def test_highlight_and_filter_follow_config_change_reload_and_refresh(self):
        """Nach Konfigurationswechsel, Reload und Refresh bleibt die Markierung korrekt."""
        self.boot()
        view = self.open_models()
        self.assertNotIn("opencode/neu", self.configured_ids(view))

        self.tester_agent.write_text(
            TESTER_AGENT.replace("opencode/test-modell", "opencode/neu"),
            encoding="utf-8")
        self.page.reload()
        view = self.open_models()
        self.wait_until(
            lambda: "opencode/neu" in self.configured_ids(view),
            timeout=30, message="Der Konfigurationswechsel erscheint nicht "
                                "nach dem Reload")
        self.assertNotIn("opencode/test-modell", self.configured_ids(view))
        configured = set(self.configured_ids(view))
        self.set_configured_filter(view, True)
        self.wait_until(
            lambda: set(self.visible_ids(view)) == configured,
            timeout=15, message="Der Filter ist nach dem Reload falsch")
        self.set_configured_filter(view, False)

        view.locator("button[data-nv-action='models-refresh']").click()
        self.wait_for_post(
            "/api/agents", lambda p: p.get("action") == "refresh_models",
            message="Der Refresh wurde nicht ausgelöst")
        self.wait_until(
            lambda: "opencode/neu" in self.configured_ids(view),
            timeout=30, message="Nach dem Refresh fehlt die Markierung")
        self.assertNotIn("opencode/test-modell", self.configured_ids(view))
        self.set_configured_filter(view, True)
        self.wait_until(
            lambda: set(self.visible_ids(view)) == configured,
            timeout=15, message="Der Filter ist nach dem Refresh falsch")
        self.assert_no_page_errors()

    def test_configured_filter_state_survives_page_reload(self):
        """Der Filter für konfigurierte Modelle bleibt nach einem Reload aktiv."""
        self.boot()
        view = self.open_models()
        configured = set(self.configured_ids(view))
        self.assertIn("opencode/test-modell", configured)
        self.assertNotIn("opencode/neu", configured)
        all_models = {"opencode/test-modell", "opencode/vibe-modell",
                      "opencode/neu"}
        self.assertEqual(
            all_models, set(self.visible_ids(view)),
            "Vorbedingung: anfangs sind alle Modelle sichtbar")

        box = view.locator("input[data-nv-models-filter='configured']")
        self.assertEqual(
            1, box.count(), "Der Filter für konfigurierte Modelle fehlt")
        self.set_configured_filter(view, True)
        self.wait_until(
            lambda: set(self.visible_ids(view)) == configured,
            timeout=15, message="Der Filter zeigt nicht nur konfigurierte Modelle")
        self.assertTrue(box.is_checked(),
                        "Vorbedingung: der Filter ist eingeschaltet")
        self.assertEqual(
            "on",
            self.page.evaluate(
                "() => localStorage.getItem('nv-models-configured-filter')"),
            "Der Bestandsfilter speichert nicht unter dem bisherigen "
            "localStorage-Schlüssel")

        self.page.reload()
        view = self.open_models()
        box = view.locator("input[data-nv-models-filter='configured']")
        self.assertTrue(
            box.is_checked(),
            "Der eingeschaltete Filter ist nach dem Reload nicht mehr aktiv")
        self.wait_until(
            lambda: set(self.visible_ids(view)) == configured,
            timeout=15,
            message="Nach dem Reload sind nicht nur konfigurierte Modelle sichtbar")

        self.set_configured_filter(view, False)
        self.wait_until(
            lambda: set(self.visible_ids(view)) == all_models,
            timeout=15, message="Nach dem Abschalten fehlen Modelle wieder")
        self.assert_no_page_errors()

    def test_refresh_feedback_names_incomplete_catalogue_data(self):
        """Die Refresh-Meldung nennt die Anzahl Modelle ohne vollständige Daten."""
        self.boot()
        view = self.open_models()
        view.locator("button[data-nv-action='models-refresh']").click()
        self.wait_for_post(
            "/api/agents", lambda p: p.get("action") == "refresh_models",
            message="Der Refresh wurde nicht ausgelöst")
        self.wait_until(
            lambda: bool(self.toast_text().strip()), timeout=20,
            message="Der Refresh gibt keine Rückmeldung")
        toast = self.toast_text()
        numbers = [int(value) for value in re.findall(r"\d+", toast)]
        self.assertIn(2, numbers,
                      "Zwei der drei Modelle haben unvollständige Daten: " + toast)
        self.assertRegex(
            toast, r"unvollständig|fehl|ohne|kein|unbekannt|Angaben|incomplete",
            "Die Meldung erklärt die unvollständigen Daten: " + toast)
        self.assert_no_page_errors()

    def test_missing_catalogue_entry_explains_its_reason(self):
        """Ein Modell ohne Katalogeintrag zeigt einen Grund statt leerer Werte."""
        self.boot()
        view = self.open_models()
        view.locator("tr[data-nv-model='opencode/neu']").click()
        aside = self.page.locator("aside[data-nv-editview]")
        aside.wait_for(state="visible", timeout=20000)
        detail = aside.locator("[data-nv-model-detail]")
        detail.wait_for(state="visible", timeout=20000)
        text = detail.inner_text() or ""
        self.assertRegex(
            text,
            r"catalogue|katalog|entry|eintrag|veraltet|stale|unvollständig|"
            r"incomplete|no details|keine daten|grund|reason",
            "Die Detailansicht erklärt den fehlenden Eintrag: %r" % text)
        self.page.keyboard.press("Escape")
        self.assert_no_page_errors()


class ModelsRefreshNovaTest(ModelsBrowserTest):
    """Nova-Modellliste: Neutralisierung, Aggregation und neue Detailfelder."""

    INITIAL_AGENTS = {
        "ok": True,
        "models": ["opencode/alt", "opencode/test-modell"],
        "model_details": {
            "opencode/alt": {"name": "Alt", "anbieter": "Alt Anbieter",
                             "preis": {"text": "unbekannt"}, "fakten": {},
                             "einschaetzungen": {}},
            "opencode/test-modell": {"name": "Test", "anbieter": "Alt Anbieter",
                                     "preis": {"text": "unbekannt"},
                                     "fakten": {},
                                     "einschaetzungen": {}},
        },
        "configured_models": ["opencode/test-modell"],
        "info_unvollstaendig": [],
        "models_stand": "2026-11-28T10:00:00Z",
        "models_error": "",
    }

    def intercept(self, refresh_answers):
        """Liefert feste API-Antworten; der Refresh-Antwortqueue folgen."""
        state = {"posts": [], "index": 0}

        def handle(route, request):
            if request.method == "POST":
                try:
                    payload = json.loads(request.post_data or "{}")
                except ValueError:
                    payload = {}
                state["posts"].append(payload)
                index = min(state["index"], len(refresh_answers) - 1)
                state["index"] += 1
                body = refresh_answers[index]
            else:
                body = self.INITIAL_AGENTS
            route.fulfill(status=200, content_type="application/json",
                          body=json.dumps(body, ensure_ascii=False))

        self.page.route("**/api/agents", handle)
        return state

    def open_refresh(self):
        self.boot()
        view = self.open_models()
        view.locator("button[data-nv-action='models-refresh']").click()
        return view

    def test_refresh_redraws_from_models_only_and_drops_removed_models(self):
        stale_detail = {"name": "Alt", "anbieter": "Alt Anbieter",
                        "preis": {"text": "unbekannt"}, "fakten": {},
                        "einschaetzungen": {}}
        answer = {
            "ok": True, "message": "Modelle aktualisiert", "errors": [],
            "models": ["opencode/test-modell", "opencode/neu"],
            "model_details": {
                "opencode/alt": stale_detail,
                "opencode/test-modell": stale_detail,
                "opencode/neu": {"name": "Neu", "anbieter": "Neu Anbieter",
                                 "preis": {"text": "unbekannt"},
                                 "fakten": {}, "einschaetzungen": {}},
            },
            "configured_models": ["opencode/test-modell"],
            "info_unvollstaendig": [], "models_stand": "2026-11-29T10:00:00Z",
        }
        state = self.intercept([answer])
        view = self.open_refresh()

        self.wait_until(
            lambda: view.locator(
                "tr[data-nv-model='opencode/neu']").count() == 1,
            timeout=20, message="Ein neues Harness-Modell fehlt nach dem Refresh")
        self.assertEqual(
            0, view.locator("tr[data-nv-model='opencode/alt']").count(),
            "Ein entferntes Modell bleibt als model_details-Schlüssel sichtbar")
        self.assertEqual(
            1, view.locator(
                "tr[data-nv-model='opencode/test-modell']").count())
        self.assertTrue(any(p.get("action") == "refresh_models"
                            for p in state["posts"]))
        self.assert_no_page_errors()

    def test_error_refresh_shows_one_toast_with_the_aggregated_errors(self):
        # Das Backend bettet alle Fehler bereits in die Zusammenfassung ein
        # (``_models_refresh_message``); die Antwort attrappe bildet das nach.
        answer = {
            "ok": False,
            "message": ("Modellaktualisierung fehlgeschlagen. Fehler: "
                        "Harness: kein Anbieter verbunden"
                        " | models.dev: Zeitüberschreitung"),
            "errors": ["Harness: kein Anbieter verbunden",
                       "models.dev: Zeitüberschreitung"],
        }
        self.intercept([answer])
        self.open_refresh()

        self.wait_until(
            lambda: self.page.locator("#nv-toasts .nv-toast").count() >= 1,
            timeout=20, message="Der Fehler-Refresh zeigt keine Meldung")
        self.page.wait_for_timeout(200)
        toasts = self.page.locator("#nv-toasts .nv-toast")
        self.assertEqual(
            1, toasts.count(), "Es erscheint mehr als eine Toast-Karte")
        text = toasts.first.inner_text() or ""
        self.assertIn("Harness: kein Anbieter verbunden", text)
        self.assertIn("models.dev: Zeitüberschreitung", text)
        self.assertEqual(
            1, text.count("Harness: kein Anbieter verbunden"),
            "Ein Fehler erscheint mehrfach in derselben Meldung: " + text)
        self.assertEqual(
            1, text.count("models.dev: Zeitüberschreitung"),
            "Ein Fehler erscheint mehrfach in derselben Meldung: " + text)
        self.assert_no_page_errors()

    def test_refresh_detail_shows_models_dev_values_with_source_and_date(self):
        answer = {
            "ok": True, "message": "Modelle aktualisiert", "errors": [],
            "models": ["openai/gpt-x"],
            "model_details": {
                "openai/gpt-x": {
                    "name": "GPT X", "anbieter": "openai", "status": "stable",
                    "preis": {"status": "bekannt", "text": "0,15 USD",
                              "quelle": "models.dev", "stand": "2026-10-01"},
                    "fakten": {"kontext": {"wert": "200.000 Token",
                                           "art": "fakt",
                                           "quelle": "models.dev",
                                           "datum": "2026-10-01"}},
                    "einschaetzungen": {},
                    "quelldaten": {"name": "models.dev",
                                   "datum": "2026-11-29"},
                },
            },
            "configured_models": [], "info_unvollstaendig": [],
            "models_stand": "2026-11-29T10:00:00Z",
        }
        self.intercept([answer])
        view = self.open_refresh()
        row = view.locator("tr[data-nv-model='openai/gpt-x']")
        self.wait_until(lambda: row.count() == 1, timeout=20,
                        message="Das neue Modell erscheint nicht in der Liste")
        row.click()
        aside = self.page.locator("aside[data-nv-editview]")
        aside.wait_for(state="visible", timeout=20000)
        detail = aside.locator("[data-nv-model-detail]")
        detail.wait_for(state="visible", timeout=20000)
        text = detail.inner_text() or ""
        self.assertIn("200.000 Token", text)
        self.assertIn("stable", text)
        self.assertIn("models.dev", text)
        self.assertIn("2026-11-29", text,
                      "Die Quelle mit Datum aus quelldaten fehlt: " + text)
        self.page.keyboard.press("Escape")
        self.assert_no_page_errors()


class ModelsI18nTest(ModelsBrowserTest):
    def test_stand_line_is_translated(self):
        """Die Stand-Zeile der Modellansicht ist englisch und deutsch."""
        self.boot()
        view = self.open_models()
        stand = view.locator("[data-nv-models-stand]")
        stand.wait_for(state="attached", timeout=20000)
        view.locator("button[data-nv-action='models-refresh']").click()
        self.wait_until(
            lambda: any(ch.isdigit() for ch in (stand.inner_text() or "")),
            timeout=30, message="Vorbedingung: kein Stand-Datum nach Refresh")
        text_en = (stand.inner_text() or "").strip()
        self.assertRegex(
            text_en, re.compile(r"updated|last", re.I),
            "Die Aktualisierungs-Zeile ist nicht englisch: " + repr(text_en))
        try:
            self.api_post("/api/language", {"language": "de"})
            self.page.reload()
            view = self.open_models()
            text_de = (
                view.locator("[data-nv-models-stand]").inner_text()
                or "").strip()
        finally:
            self.api_post("/api/language", {"language": "en"})
        self.assertRegex(
            text_de, re.compile(r"aktualisier|stand", re.I),
            "Die Aktualisierungs-Zeile ist nicht deutsch: " + repr(text_de))
        self.assertNotEqual(
            text_en, text_de,
            "Die Aktualisierungs-Zeile ist nicht übersetzt")
        self.assert_no_page_errors()


if __name__ == "__main__":
    unittest.main()
