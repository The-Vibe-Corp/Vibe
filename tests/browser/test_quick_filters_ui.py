"""Browserabnahme der Schnellfilter für Modellliste und Modell-Comboboxen (GH-131).

Der Test startet das echte Nova-Dashboard auf einem eigenen Port, sperrt die
``/api/agents``-Antwort auf einen synthetischen Modellkatalog und prüft:

* Filterachsen und -werte entstehen dynamisch aus den Modelldaten,
* unbekannte/fehlende Werte erzeugen keine Optionen,
* Filter schließen Zeilen aus, verknüpfen sich per UND und mit dem
  Bestandsfilter „Nur konfigurierte Modelle“,
* Zurücksetzen löscht alle Schnellfilter,
* jede Modell-Combobox trägt die Filter innerhalb ihres Dropdowns,
* die Suche wirkt vor den Filtern (Schnittmenge),
* Listenfilter und Combobox-Filter teilen denselben Zustand,
* die Bedienung funktioniert auf schmalen Viewports.

Aufruf: python3 -m unittest tests.browser.test_quick_filters_ui -v
"""
import http.client
import json
import os
import signal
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

ALL_IDS = ["qf/alpha", "qf/beta", "qf/gamma", "qf/delta"]

FAKE_OPENCODE = """#!/usr/bin/env bash
case "$1" in
  --version)
    printf 'opencode 2.1.4\\n'
    exit 0
    ;;
  models)
    if [ -n "$GH131_FAKE_MODELS_FILE" ] && [ -f "$GH131_FAKE_MODELS_FILE" ]; then
      cat "$GH131_FAKE_MODELS_FILE"
    fi
    exit 0
    ;;
esac
exit 2
"""


def fact(value):
    return {"wert": value, "art": "fakt", "quelle": "models.dev API",
            "datum": "2026-11-29"}


# Zwei Anbieter, zwei Kontextgrößen, zwei Preisstatus, zwei Bild-Werte und
# zwei Verfügbarkeiten. Das vierte Modell hat bewusst keine verwertbaren Werte.
MODEL_DETAILS = {
    "qf/alpha": {
        "id": "qf/alpha", "name": "Alpha", "anbieter": "Alpha AI",
        "status": "bestaetigt",
        "preis": {"status": "kostenlos", "text": "kostenlos",
                  "quelle": "models.dev"},
        "fakten": {"kontext": fact("128.000 Token"),
                   "ausgabe": fact("8.192 Token"), "bild": fact("ja")},
        "einschaetzungen": {},
    },
    "qf/beta": {
        "id": "qf/beta", "name": "Beta", "anbieter": "Beta Labs",
        "status": "bestaetigt",
        "preis": {"status": "bekannt", "text": "0,15 USD",
                  "quelle": "models.dev"},
        "fakten": {"kontext": fact("200.000 Token"),
                   "ausgabe": fact("16.384 Token"), "bild": fact("nein")},
        "einschaetzungen": {},
    },
    "qf/gamma": {
        "id": "qf/gamma", "name": "Gamma", "anbieter": "Beta Labs",
        "status": "entfernt",
        "preis": {"status": "bekannt", "text": "0,15 USD",
                  "quelle": "models.dev"},
        "fakten": {"kontext": fact("128.000 Token"),
                   "ausgabe": fact("8.192 Token"), "bild": fact("nein")},
        "einschaetzungen": {},
    },
    "qf/delta": {
        "id": "qf/delta", "name": "Delta", "anbieter": "",
        "status": "unbekannt",
        "preis": {"status": "unbekannt", "text": "unbekannt", "quelle": ""},
        "fakten": {}, "einschaetzungen": {},
        "hinweis": "Kein Katalogeintrag; Anbieter und Fakten unbekannt.",
    },
}

AGENTS_PAYLOAD = {
    "ok": True,
    "agents": [],
    "global_agents": [],
    "projects": [],
    "roles": {"coder": "coder"},
    "vibe_agent": {"model": "qf/alpha"},
    "models": ALL_IDS,
    "model_details": MODEL_DETAILS,
    "configured_models": ["qf/alpha", "qf/beta"],
    "info_unvollstaendig": ["qf/delta"],
    "default_models": {"coder": "qf/alpha"},
    "standard_profiles": ["default", "free", "mid", "high"],
    "profiles": {"aktiv": "qf", "rollen": {"coder": "coder"},
                 "profile": {"qf": {"coder": ""}}},
    "models_stand": "2026-11-29T10:00:00Z",
    "models_error": "",
    "stand": "2026-11-29",
    "hinweis": "",
    "info": {},
    "perms": {},
    "perms_project": {},
    "katalog": {"schema": 2, "version": "2026-11-29.1",
                "quellen": [], "nicht_uebernommen": [], "findings": []},
}


def free_port():
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


class _FakeOpenCodeHandler(BaseHTTPRequestHandler):
    """Attrappe des Harness-Endpunkts; keine echten Modellabfragen."""

    def log_message(self, *args):
        return

    def do_GET(self):
        body = json.dumps({"data": []}).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


class QuickFiltersBrowserTest(unittest.TestCase):
    """Isoliertes Dashboard mit einer festen, synthetischen Modellliste."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        cls.root = Path(cls.tmp.name)
        project = cls.root / "proj"
        (project / ".vibe").mkdir(parents=True)
        (project / ".vibe" / "project.env").write_text(
            "TYPE=generic\n", encoding="utf-8")
        (project / "FEEDBACK.md").write_text("# FEEDBACK\n", encoding="utf-8")
        (project / "TICKETS.md").write_text("# TICKETS\n", encoding="utf-8")
        (cls.root / "home" / ".config" / "opencode" / "agents").mkdir(
            parents=True, exist_ok=True)
        (cls.root / "tmp").mkdir(parents=True, exist_ok=True)
        cls.state_dir = cls.root / "_state"
        cls.state_dir.mkdir()
        cls.log_dir = cls.root / "_logs"
        cls.log_dir.mkdir()
        cls.fake_bin = cls.root / "fakebin"
        cls.fake_bin.mkdir()
        stub = cls.fake_bin / "opencode"
        stub.write_text(FAKE_OPENCODE, encoding="utf-8")
        stub.chmod(0o755)
        cls.models_source = cls.fake_bin / "models.txt"
        cls.models_source.write_text(
            "\n".join(ALL_IDS) + "\n", encoding="utf-8")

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
                    "TMUX", "TMUX_PANE", "GH131_FAKE_MODELS_FILE"):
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
            "GH131_FAKE_MODELS_FILE": str(cls.models_source),
            "PATH": str(cls.fake_bin) + os.pathsep + env.get("PATH", ""),
            "PYTHONDONTWRITEBYTECODE": "1",
        })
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
        (self.state_dir / "models-cache.json").unlink(missing_ok=True)
        self.api_post("/api/language", {"language": "en"})
        self.api_post("/api/security", {"action": "password", "clear": True})
        self.page_errors = []
        self.context = self.browser.new_context(
            viewport={"width": 1400, "height": 900})
        self.page = self.context.new_page()
        self.page.on("pageerror",
                     lambda error: self.page_errors.append(str(error)))
        self.context.add_init_script(
            "try { localStorage.setItem('nv-features', JSON.stringify("
            "{models: true, profiles: true, mcp: true, gates: true, "
            "harness: true, agentsfile: true})); } catch (e) {}")
        self.page.route("**/api/agents", self._agents_response)
        self.boot()

    def tearDown(self):
        self.page.close()
        self.context.close()

    # ---------- Helfer ----------

    def _agents_response(self, route, request):
        route.fulfill(status=200, content_type="application/json",
                      body=json.dumps(AGENTS_PAYLOAD, ensure_ascii=False))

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

    def boot(self):
        self.page.goto(self.base + "/#t=" + self.token)
        self.page.locator("main#nv-main[data-nv-view='home']").wait_for(
            state="visible", timeout=25000)

    def open_settings(self):
        self.page.goto(self.base + "/#/settings")
        self.page.locator("main#nv-main[data-nv-view='settings']").wait_for(
            state="visible", timeout=20000)

    def wait_until(self, predicate, timeout=10, message="Bedingung nicht erfüllt"):
        deadline = time.time() + timeout
        while time.time() < deadline:
            if predicate():
                return
            self.page.wait_for_timeout(100)
        self.fail(message)

    def model_section(self):
        section = self.page.locator("section[data-nv-ssection='models']")
        section.wait_for(state="visible", timeout=20000)
        return section

    def open_models(self, timeout=10):
        self.open_settings()
        section = self.model_section()
        details = section.locator("details[data-nv-models]")
        details.wait_for(state="attached", timeout=20000)
        if not details.evaluate("node => node.open"):
            details.locator("summary").click()
        self.wait_until(
            lambda: section.locator("tr[data-nv-model]").count() == len(ALL_IDS),
            timeout=20, message="Die synthetischen Modellzeilen fehlen")
        bar = section.locator("div[data-nv-quick-filters]")
        self.wait_until(
            lambda: bar.count() == 1 and bar.first.is_visible(),
            timeout=timeout,
            message="Über der Modellliste fehlen die Schnellfilter "
                    "(div[data-nv-quick-filters])")
        return section, bar.first

    def visible_ids(self, section):
        return set(section.evaluate(
            """section => Array.from(section.querySelectorAll('tr[data-nv-model]'))
                 .filter(row => {
                   const rect = row.getBoundingClientRect();
                   const style = getComputedStyle(row);
                   return rect.width > 0 && rect.height > 0
                     && style.display !== 'none' && style.visibility !== 'hidden';
                 })
                 .map(row => row.getAttribute('data-nv-model'))"""))

    def options(self, host):
        return host.evaluate(
            """host => Array.from(host.querySelectorAll(
                 'select[data-nv-quick-filter] option'))
                 .map(option => ({value: option.value,
                                  text: (option.textContent || '').trim()}))""")

    def find_filter(self, host, wanted):
        """Sucht die Achse, deren Optionswert oder -text ``wanted`` trägt."""
        return host.evaluate(
            """(host, wanted) => {
                 for (const node of host.querySelectorAll(
                        'select[data-nv-quick-filter]')) {
                   for (const option of node.options) {
                     const text = (option.textContent || '').trim();
                     if (option.value === wanted || text === wanted) {
                       return {key: node.getAttribute('data-nv-quick-filter'),
                               value: option.value};
                     }
                   }
                 }
                 return null;
               }""", wanted)

    def set_filter(self, host, key, value):
        select = host.locator("select[data-nv-quick-filter='%s']" % key)
        select.wait_for(state="visible", timeout=10_000)
        select.select_option(value)

    def set_filter_value(self, host, wanted):
        found = self.find_filter(host, wanted)
        self.assertIsNotNone(
            found, "Keine Filteroption für %r gefunden: %r"
            % (wanted, self.options(host)))
        self.set_filter(host, found["key"], found["value"])
        return found["key"]

    def combo_ids(self, combo):
        return set(combo.evaluate(
            """combo => Array.from(combo.querySelectorAll(
                 'li[data-nv-combobox-option]'))
                 .map(node => (node.textContent || '').trim())
                 .filter(text => text.indexOf('qf/') === 0)"""))

    def open_combo(self, combo):
        combo.locator("input[data-nv-combobox-input]").click()
        combo.locator("li[data-nv-combobox-option]").first.wait_for(
            state="visible", timeout=10_000)

    def mount_sidebar_combo(self):
        """Hängt eine Modell-Combobox mit denselben Details in die Edit-View."""
        self.page.evaluate(
            """payload => {
                 var combo = NV.modelCombobox(payload.models, '', {
                   quickFilterDetails: payload.details
                 });
                 NV.editView.open({title: 'Modellfilter', content: combo});
               }""",
            {"models": ALL_IDS, "details": MODEL_DETAILS})
        aside = self.page.locator("aside[data-nv-editview]")
        aside.wait_for(state="visible", timeout=15000)
        combo = aside.locator("div[data-nv-combobox]").first
        combo.wait_for(state="visible", timeout=15000)
        return aside, combo

    def assert_no_page_errors(self):
        self.assertEqual([], self.page_errors,
                         "Die Oberfläche erzeugte JavaScript-Fehler")

    # ---------- Prüfungen ----------

    def test_dimensions_come_from_the_catalog_and_skip_unknown_values(self):
        """Achsen und Werte stammen aus den Daten; 'unbekannt' wird nicht angeboten."""
        section, bar = self.open_models()
        table = section.locator("table[data-nv-models-table]")
        order = bar.evaluate(
            """(bar, table) => !!(bar.compareDocumentPosition(table)
                 & Node.DOCUMENT_POSITION_FOLLOWING)""", table.element_handle())
        self.assertTrue(order, "Die Schnellfilter stehen nicht vor der Tabelle")
        keys = set()
        for value in ("Alpha AI", "Beta Labs", "128.000 Token",
                      "200.000 Token", "kostenlos", "bekannt", "ja", "nein"):
            found = self.find_filter(bar, value)
            self.assertIsNotNone(
                found, "Der Katalogwert %r erzeugt keine Filteroption: %r"
                % (value, self.options(bar)))
            keys.add(found["key"])
        self.assertGreaterEqual(
            len(keys), 4,
            "Die Attribute werden nicht auf getrennte Achsen verteilt: %r"
            % sorted(keys))
        meaningless = {"", "unbekannt", "unknown", "keine Angaben",
                       "keine Daten", "n/a", "-"}
        for option in self.options(bar):
            if option["value"] == "":
                continue  # die eine "Alle"-Option je Achse ist zulässig
            self.assertNotIn(
                option["value"].strip().lower(),
                {value.lower() for value in meaningless if value},
                "Ein unbekannter Wert wird als Filteroption angeboten: %r"
                % option)
            self.assertNotIn(
                option["text"].strip().lower(),
                {value.lower() for value in meaningless if value},
                "Ein unbekannter Wert wird als Filteroption angezeigt: %r"
                % option)
        self.assert_no_page_errors()

    def test_filters_combine_with_each_other_and_the_configured_checkbox(self):
        """Zwei Filter und der Bestandsfilter wirken als Schnittmenge."""
        section, bar = self.open_models()
        self.assertEqual(set(ALL_IDS), self.visible_ids(section))
        self.set_filter_value(bar, "Beta Labs")
        self.wait_until(
            lambda: self.visible_ids(section) == {"qf/beta", "qf/gamma"},
            message="Der Anbieterfilter schließt nicht die passenden Zeilen aus")
        self.set_filter_value(bar, "200.000 Token")
        self.wait_until(
            lambda: self.visible_ids(section) == {"qf/beta"},
            message="Zwei Filter werden nicht per UND verknüpft")

        box = section.locator("input[data-nv-models-filter='configured']")
        self.assertTrue(box.count() == 1,
                        "Der Bestandsfilter für konfigurierte Modelle fehlt")
        box.check()
        self.wait_until(
            lambda: self.visible_ids(section) == {"qf/beta"},
            message="Der Bestandsfilter verdrängt die Schnellfilter")
        self.set_filter_value(bar, "128.000 Token")
        self.wait_until(
            lambda: self.visible_ids(section) == set(),
            message="Ein nicht konfiguriertes Modell bleibt trotz Filter sichtbar")
        box.uncheck()
        self.wait_until(
            lambda: self.visible_ids(section) == {"qf/gamma"},
            message="Der Schnellfilter überlebt den Bestandsfilter nicht")
        self.assert_no_page_errors()

    def test_reset_clears_every_active_filter(self):
        """Der Reset-Knopf entfernt alle gesetzten Schnellfilter."""
        section, bar = self.open_models()
        self.set_filter_value(bar, "Beta Labs")
        self.set_filter_value(bar, "128.000 Token")
        self.wait_until(
            lambda: self.visible_ids(section) == {"qf/gamma"},
            message="Die Vorbedingung (gezielte Filterung) fehlt")
        reset = bar.locator("button[data-nv-quick-filter-reset]")
        self.assertTrue(reset.count() == 1,
                        "Der Reset-Knopf der Schnellfilter fehlt")
        reset.click()
        self.wait_until(
            lambda: set(ALL_IDS) == self.visible_ids(section),
            message="Nach dem Reset bleiben Zeilen ausgeblendet")
        values = bar.evaluate(
            """bar => Array.from(bar.querySelectorAll(
                 'select[data-nv-quick-filter]')).map(node => node.value)""")
        self.assertTrue(
            all(value == "" for value in values),
            "Nach dem Reset sind noch Filter gesetzt: %r" % values)
        self.assert_no_page_errors()

    def test_sidebar_combobox_carries_the_filters_inside_its_dropdown(self):
        """Die Edit-View-Combobox trägt dieselben Filter innerhalb des Dropdowns."""
        self.open_settings()
        aside, combo = self.mount_sidebar_combo()
        bar = combo.locator("div[data-nv-quick-filters]")
        self.assertTrue(bar.count() == 1,
                        "Die Combobox in der Seitenleiste hat keine Schnellfilter")
        inside = bar.evaluate(
            """(bar, list) => !!(bar.compareDocumentPosition(list)
                 & Node.DOCUMENT_POSITION_FOLLOWING)""",
            combo.locator("ul[data-nv-combobox-list]").element_handle())
        self.assertTrue(inside,
                        "Die Filter liegen nicht vor der Optionsliste der Combobox")
        for value in ("Alpha AI", "Beta Labs", "kostenlos", "128.000 Token"):
            self.assertIsNotNone(
                self.find_filter(bar, value),
                "Der Combobox-Filter bietet %r nicht an: %r"
                % (value, self.options(bar)))
        self.open_combo(combo)
        self.assertEqual(set(ALL_IDS), self.combo_ids(combo),
                         "Die Combobox zeigt nicht dieselben Modelle")
        self.assert_no_page_errors()

    def test_search_runs_before_quick_filters(self):
        """Erst die Suche, dann die Filter: nur die Schnittmenge bleibt sichtbar."""
        self.open_settings()
        aside, combo = self.mount_sidebar_combo()
        bar = combo.locator("div[data-nv-quick-filters]")
        self.assertTrue(bar.count() == 1,
                        "Die Combobox hat keine Schnellfilter im Dropdown")
        self.open_combo(combo)
        combo.locator("input[data-nv-combobox-input]").fill("qf/b")
        self.wait_until(
            lambda: self.combo_ids(combo) == {"qf/beta"},
            timeout=5,
            message="Die ID-Teilzeichenfolge 'qf/b' filtert die Modellliste "
                    "nicht auf qf/beta: %r" % self.combo_ids(combo))

        self.set_filter_value(bar, "Alpha AI")
        self.wait_until(
            lambda: self.combo_ids(combo) == set(),
            timeout=5,
            message="Ein Modell ohne Treffer in der Suche bleibt trotz Filter "
                    "sichtbar: %r" % self.combo_ids(combo))
        self.set_filter_value(bar, "Beta Labs")
        self.wait_until(
            lambda: self.combo_ids(combo) == {"qf/beta"},
            timeout=5,
            message="Das Modell, das Suche und Filter erfüllt, fehlt: %r"
            % self.combo_ids(combo))
        self.set_filter_value(bar, "200.000 Token")
        self.wait_until(
            lambda: self.combo_ids(combo) == {"qf/beta"},
            timeout=5,
            message="Ein zweiter Filter wird in der Combobox nicht verknüpft: %r"
            % self.combo_ids(combo))
        self.assert_no_page_errors()

    def test_list_and_combobox_share_one_filter_state(self):
        """Dieselbe Achse ist in Liste und Combobox synchron und resetbar."""
        section, bar = self.open_models()
        aside, combo = self.mount_sidebar_combo()
        combo_bar = combo.locator("div[data-nv-quick-filters]")
        self.assertTrue(combo_bar.count() == 1,
                        "Die Combobox hat keine Schnellfilter im Dropdown")

        key = self.set_filter_value(bar, "Beta Labs")
        self.wait_until(
            lambda: self.visible_ids(section) == {"qf/beta", "qf/gamma"},
            message="Der Listenfilter wirkt nicht")

        list_value = bar.locator(
            "select[data-nv-quick-filter='%s']" % key).input_value()

        def combo_synced():
            node = combo_bar.locator("select[data-nv-quick-filter='%s']" % key)
            return node.count() == 1 and node.input_value() == list_value

        self.wait_until(
            combo_synced, timeout=5,
            message="Der Combobox-Filter spiegelt den Listenfilter nicht")
        self.open_combo(combo)
        self.assertEqual(
            {"qf/beta", "qf/gamma"}, self.combo_ids(combo),
            "Die Combobox ignorent den gemeinsamen Filterzustand")

        self.set_filter_value(combo_bar, "Alpha AI")
        self.wait_until(
            lambda: self.visible_ids(section) == {"qf/alpha"},
            message="Ein Filterwechsel in der Combobox aktualisiert die Liste nicht")
        self.assertEqual(
            combo_bar.locator(
                "select[data-nv-quick-filter='%s']" % key).input_value(),
            bar.locator(
                "select[data-nv-quick-filter='%s']" % key).input_value(),
            "Die Liste spiegelt den Combobox-Filter nicht")

        combo_reset = combo_bar.locator("button[data-nv-quick-filter-reset]")
        self.assertTrue(combo_reset.count() == 1,
                        "Die Combobox bietet keinen gemeinsamen Reset")
        combo_reset.click()
        self.wait_until(
            lambda: set(ALL_IDS) == self.visible_ids(section),
            message="Der Reset in der Combobox löscht die Listenfilter nicht")
        self.assert_no_page_errors()

    def test_profile_combobox_in_settings_has_the_same_filters(self):
        """Auch die echte Rollen-Combobox der Profile trägt die Schnellfilter."""
        self.open_settings()
        select = self.page.locator("select[data-nv-profiles-select]")
        select.wait_for(state="visible", timeout=20000)
        select.select_option("qf")
        combo = self.page.locator("[data-nv-profile-role='coder']")
        combo.wait_for(state="visible", timeout=20000)
        bar = combo.locator("div[data-nv-quick-filters]")
        self.wait_until(
            lambda: bar.count() == 1, timeout=5,
            message="Die Rollen-Combobox der Profile hat keine Schnellfilter")
        for value in ("Alpha AI", "Beta Labs", "kostenlos"):
            self.assertIsNotNone(
                self.find_filter(bar, value),
                "Der Profil-Combobox fehlt der Wert %r: %r"
                % (value, self.options(bar)))
        self.open_combo(combo)
        self.assertEqual(set(ALL_IDS), self.combo_ids(combo),
                         "Die Profil-Combobox bietet nicht dieselben Modelle an")
        self.set_filter_value(bar, "Beta Labs")
        self.wait_until(
            lambda: self.combo_ids(combo) == {"qf/beta", "qf/gamma"},
            timeout=5,
            message="Der Filter in der Profil-Combobox wirkt nicht: %r"
            % self.combo_ids(combo))
        self.assert_no_page_errors()

    def test_quick_filters_stay_usable_on_a_narrow_viewport(self):
        """Auf 390px bleiben alle Filter bedienbar und ohne Horizontal-Scrollen."""
        self.page.set_viewport_size({"width": 390, "height": 844})
        section, bar = self.open_models()
        selects = bar.locator("select[data-nv-quick-filter]")
        self.assertGreaterEqual(selects.count(), 3,
                                "Die Filter sind auf dem Handy nicht alle sichtbar")
        overflow = self.page.evaluate(
            """() => document.documentElement.scrollWidth
                 - window.innerWidth""")
        self.assertLessEqual(
            overflow, 2,
            "Die Filterleiste erzwingt horizontales Scrollen: %s px" % overflow)
        inside = bar.evaluate(
            """bar => Array.from(bar.querySelectorAll(
                 'select[data-nv-quick-filter]')).every(node => {
                   const rect = node.getBoundingClientRect();
                   return rect.width > 0 && rect.right <= window.innerWidth + 2;
                 })""")
        self.assertTrue(inside, "Ein Filter ragt aus dem schmalen Viewport heraus")
        self.set_filter_value(bar, "Alpha AI")
        self.wait_until(
            lambda: self.visible_ids(section) == {"qf/alpha"},
            message="Ein Filter lässt sich auf dem Handy nicht bedienen")
        self.assert_no_page_errors()

    def test_filter_axes_ignore_details_without_an_available_model(self):
        """Nur verfügbare Modelle erzeugen Filterachsen und -werte."""
        details = dict(MODEL_DETAILS)
        details["qf/ghost"] = {
            "id": "qf/ghost", "name": "Ghost", "anbieter": "Ghost AI",
            "status": "bestaetigt",
            "preis": {"status": "bekannt", "text": "9,99 USD",
                      "quelle": "models.dev"},
            "fakten": {"kontext": fact("999.999 Token")},
            "einschaetzungen": {},
        }
        payload = dict(AGENTS_PAYLOAD)
        payload["model_details"] = details

        def serve_variant(route, request):
            route.fulfill(status=200, content_type="application/json",
                          body=json.dumps(payload, ensure_ascii=False))

        self.page.route("**/api/agents", serve_variant)
        served = self.page.evaluate(
            "async () => await (await fetch('/api/agents')).json()")
        self.assertIn(
            "qf/ghost", served.get("model_details") or {},
            "Die Variante mit dem nicht verfügbaren Modell wird nicht ausgeliefert")
        self.assertEqual(
            ALL_IDS, served.get("models") or [],
            "Vorbedingung: die verfügbare Modellliste enthält qf/ghost nicht")

        section, bar = self.open_models()
        self.assertEqual(set(ALL_IDS), self.visible_ids(section))

        def has_ghost_value(host):
            options = self.options(host)
            return any(
                option["value"].strip() == value
                or option["text"].strip() == value
                for option in options
                for value in ("Ghost AI", "999.999 Token"))

        self.assertFalse(
            has_ghost_value(bar),
            "Die Modellliste bietet Werte eines nicht verfügbaren Modells an: %r"
            % self.options(bar))
        for value in ("Alpha AI", "Beta Labs", "128.000 Token"):
            self.assertIsNotNone(
                self.find_filter(bar, value),
                "Ein Filterwert eines verfügbaren Modells fehlt: %r — %r"
                % (value, self.options(bar)))

        self.page.evaluate(
            """variant => {
                 var combo = NV.modelCombobox(variant.models, '', {
                   quickFilterDetails: variant.details
                 });
                 NV.editView.open({title: 'Modellfilter', content: combo});
               }""",
            {"models": ALL_IDS, "details": details})
        aside = self.page.locator("aside[data-nv-editview]")
        aside.wait_for(state="visible", timeout=15000)
        combo = aside.locator("div[data-nv-combobox]").first
        combo.wait_for(state="visible", timeout=15000)
        combo_bar = combo.locator("div[data-nv-quick-filters]")
        self.wait_until(
            lambda: combo_bar.count() == 1, timeout=5,
            message="Die Combobox in der Seitenleiste hat keine Schnellfilter")
        self.assertFalse(
            has_ghost_value(combo_bar),
            "Die Combobox bietet Werte eines nicht verfügbaren Modells an: %r"
            % self.options(combo_bar))
        for value in ("Alpha AI", "128.000 Token"):
            self.assertIsNotNone(
                self.find_filter(combo_bar, value),
                "Der Combobox fehlen Filterwerte verfügbarer Modelle: %r — %r"
                % (value, self.options(combo_bar)))
        self.assert_no_page_errors()

    def test_max_output_axis_reads_backend_shaped_values(self):
        """Die Ausgabeachse liest fakten.max_output und max_output ebenso wie ausgabe."""
        details = json.loads(json.dumps(MODEL_DETAILS))
        alpha = details["qf/alpha"]["fakten"]
        alpha.pop("ausgabe", None)
        alpha["max_output"] = fact("65.536 Token")
        beta = details["qf/beta"]["fakten"]
        beta.pop("ausgabe", None)
        beta["max_output"] = fact("262.144 Token")
        gamma_facts = details["qf/gamma"]["fakten"]
        gamma_facts.pop("ausgabe", None)
        details["qf/gamma"]["max_output"] = "131.072 Token"

        payload = dict(AGENTS_PAYLOAD)
        payload["model_details"] = details

        def serve_variant(route, request):
            route.fulfill(status=200, content_type="application/json",
                          body=json.dumps(payload, ensure_ascii=False))

        self.page.route("**/api/agents", serve_variant)
        served = self.page.evaluate(
            "async () => await (await fetch('/api/agents')).json()")
        served_details = served.get("model_details") or {}
        self.assertEqual(
            "65.536 Token",
            (served_details.get("qf/alpha", {}).get("fakten") or {})
            .get("max_output", {}).get("wert"),
            "Die Variante mit fakten.max_output wird nicht ausgeliefert")
        self.assertEqual(
            "131.072 Token", served_details.get("qf/gamma", {}).get("max_output"),
            "Die Variante mit top-level max_output wird nicht ausgeliefert")
        self.assertEqual(ALL_IDS, served.get("models") or [])

        section, bar = self.open_models()
        self.assertEqual(set(ALL_IDS), self.visible_ids(section))
        outputs = ("65.536 Token", "262.144 Token", "131.072 Token")
        keys = set()
        for value in outputs:
            found = self.find_filter(bar, value)
            self.assertIsNotNone(
                found,
                "Kein Filter für den Ausgabewert %r aus Backend-Daten: %r"
                % (value, self.options(bar)))
            keys.add(found["key"])
        self.assertEqual(
            1, len(keys),
            "Die Ausgabewerte liegen auf mehreren Achsen: %r" % sorted(keys))

        for value, expected in (("65.536 Token", {"qf/alpha"}),
                                ("262.144 Token", {"qf/beta"}),
                                ("131.072 Token", {"qf/gamma"})):
            found = self.find_filter(bar, value)
            self.set_filter(bar, found["key"], found["value"])
            self.wait_until(
                lambda: self.visible_ids(section) == expected,
                timeout=5,
                message="Der Ausgabefilter %r zeigt nicht %r, sondern %r"
                % (value, sorted(expected), sorted(self.visible_ids(section))))
            self.set_filter(bar, found["key"], "")

        self.page.evaluate(
            """variant => {
                 var combo = NV.modelCombobox(variant.models, '', {
                   quickFilterDetails: variant.details
                 });
                 NV.editView.open({title: 'Modellfilter', content: combo});
               }""",
            {"models": ALL_IDS, "details": details})
        aside = self.page.locator("aside[data-nv-editview]")
        aside.wait_for(state="visible", timeout=15000)
        combo = aside.locator("div[data-nv-combobox]").first
        combo.wait_for(state="visible", timeout=15000)
        combo_bar = combo.locator("div[data-nv-quick-filters]")
        self.wait_until(
            lambda: combo_bar.count() == 1, timeout=5,
            message="Die Combobox in der Seitenleiste hat keine Schnellfilter")
        for value in outputs:
            self.assertIsNotNone(
                self.find_filter(combo_bar, value),
                "Der Combobox fehlt der Ausgabewert %r aus Backend-Daten: %r"
                % (value, self.options(combo_bar)))
        self.assert_no_page_errors()


    def test_agent_picker_is_searchable_without_quick_filters(self):
        """GH-226: NV.agentPicker hat Suche, aber keine Schnellfilter.

        Erwartung: Ein Picker mit drei Agenten zeigt Checkboxen, filtert die
        Optionen über das Suchfeld und enthält weder
        ``div[data-nv-quick-filters]`` noch ``select[data-nv-quick-filter]``.
        """
        self.open_settings()
        self.page.evaluate(
            """() => {
                 var picker = NV.agentPicker(
                   ['alpha', 'beta', 'gamma'], ['beta'],
                   {field: 'agent-picker-probe'});
                 NV.editView.open({title: 'Agentenauswahl', content: picker});
               }""")
        aside = self.page.locator("aside[data-nv-editview]")
        aside.wait_for(state="visible", timeout=15000)
        picker = aside.locator("[data-nv-agent-picker]").first
        picker.wait_for(state="visible", timeout=15000)
        self.assertEqual(
            0, picker.locator("div[data-nv-quick-filters]").count(),
            "Der Agenten-Picker enthält Schnellfilter")
        self.assertEqual(
            0, picker.locator("select[data-nv-quick-filter]").count(),
            "Der Agenten-Picker enthält Schnellfilter-Selects")
        self.assertEqual(
            3, picker.locator("[data-nv-agent-option]").count(),
            "Der Agenten-Picker zeigt nicht alle Agenten")
        self.assertTrue(
            picker.locator(
                "[data-nv-agent-option='beta'] input[type='checkbox']").is_checked(),
            "Die vorausgewählte Checkbox fehlt")

        search = picker.locator("[data-nv-agent-picker-search]")
        search.fill("bet")
        self.assertEqual(
            1, picker.locator("[data-nv-agent-option]:visible").count(),
            "Die Suche filtert den Agenten-Picker nicht")
        self.assertTrue(
            picker.locator("[data-nv-agent-option='beta']").is_visible(),
            "Der Suchtreffer beta ist nicht sichtbar")
        search.fill("")
        self.assertEqual(
            3, picker.locator("[data-nv-agent-option]:visible").count(),
            "Das Leeren der Suche stellt die Agentenliste nicht wieder her")
        self.assert_no_page_errors()


if __name__ == "__main__":
    unittest.main()
