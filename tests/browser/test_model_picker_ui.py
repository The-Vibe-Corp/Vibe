"""Browserabnahme des neu gestalteten Modell-Auswahl-Dialogs (GH-258).

Der Test startet das echte Nova-Dashboard auf einem eigenen Port, sperrt die
``/api/agents``-Antwort auf einen synthetischen Modellkatalog und mountet
``NV.modelCombobox(...)`` direkt in die Edit-View. Geprüft wird der neue
Dropdown-Vertrag:

* Container-Hooks ``data-nv-model-picker`` und ``[data-nv-model-panel]``,
* Volltextsuche (case-insensitive Teilstring auf der Modell-ID),
* Leeroption, Auswahl setzt ``data-nv-value`` und ruft ``onchange``,
* keine Quick-Filter-Boxen mehr im Modell-Dropdown,
* Anbieterfilter links neben der Liste, UND-verknüpft mit der Suche,
* „Zuletzt verwendet“ aus ``localStorage['nv-model-recent']``,
* lesbare lange Modell-IDs ohne horizontales Scrollen auf schmalem Viewport.

Aufruf: python3 -m unittest tests.browser.test_model_picker_ui -v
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

MODELS = [
    "alpha/alpha-mini",
    "alpha/alpha-large",
    "beta/beta-pro",
    "beta/beta-ultra",
    "solo/only-model",
]

LONG_MODELS = [
    "provider-with-a-long-name/very-long-model-identifier-for-layout-testing",
    "second-provider/an-even-longer-model-identifier-that-must-wrap-or-fit",
    "third-provider/short",
]

FAKE_OPENCODE = """#!/usr/bin/env bash
case "$1" in
  --version)
    printf 'opencode 2.1.4\\n'
    exit 0
    ;;
  models)
    if [ -n "$GH258_FAKE_MODELS_FILE" ] && [ -f "$GH258_FAKE_MODELS_FILE" ]; then
      cat "$GH258_FAKE_MODELS_FILE"
    fi
    exit 0
    ;;
esac
exit 2
"""

AGENTS_PAYLOAD = {
    "ok": True,
    "agents": [],
    "global_agents": [],
    "projects": [],
    "roles": {"coder": "coder"},
    "vibe_agent": {"model": "alpha/alpha-mini"},
    "models": MODELS,
    "model_details": {},
    "configured_models": [],
    "info_unvollstaendig": [],
    "default_models": {"coder": "alpha/alpha-mini"},
    "standard_profiles": ["default", "free", "mid", "high"],
    "profiles": {"aktiv": "", "rollen": {}, "profile": {}},
    "models_stand": "2026-12-07T10:00:00Z",
    "models_error": "",
    "stand": "2026-12-07",
    "hinweis": "",
    "info": {},
    "perms": {},
    "perms_project": {},
    "katalog": {"schema": 2, "version": "2026-12-07.1",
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


class ModelPickerBrowserTest(unittest.TestCase):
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
            "\n".join(MODELS) + "\n", encoding="utf-8")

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
                    "TMUX", "TMUX_PANE", "GH258_FAKE_MODELS_FILE"):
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
            "GH258_FAKE_MODELS_FILE": str(cls.models_source),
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

    def mount(self, models=None, current="", opts=None, recent=None,
              capture_changes=False, resolve_default=None):
        """Mountet ``NV.modelCombobox`` in die Edit-View der Einstellungen."""
        self.open_settings()
        self.page.evaluate(
            """recent => {
                 if (recent === null) {
                   localStorage.removeItem('nv-model-recent');
                 } else {
                   localStorage.setItem('nv-model-recent',
                                        JSON.stringify(recent));
                 }
               }""", recent)
        self.page.evaluate(
            """payload => {
                 window.__nvChanges = [];
                 var opts = payload.opts || {};
                 if (payload.capture) {
                   opts.onchange = function (value) {
                     window.__nvChanges.push(value);
                   };
                 }
                 if (payload.resolveDefault !== null) {
                   opts.resolveDefault = function () {
                     return payload.resolveDefault;
                   };
                 }
                 window.__nvProbe = NV.modelCombobox(
                   payload.models, payload.current, opts);
                 NV.editView.open({title: 'Modellauswahl',
                                   content: window.__nvProbe});
               }""",
            {"models": models if models is not None else MODELS,
             "current": current, "opts": opts or {},
             "capture": bool(capture_changes),
             "resolveDefault": resolve_default})
        aside = self.page.locator("aside[data-nv-editview]")
        aside.wait_for(state="visible", timeout=15000)
        combo = aside.locator("div[data-nv-combobox]").first
        combo.wait_for(state="visible", timeout=15000)
        return aside, combo

    def open_combo(self, combo):
        combo.locator("input[data-nv-combobox-input]").click()
        combo.locator("li[data-nv-combobox-option]").first.wait_for(
            state="visible", timeout=10_000)

    def option_texts(self, combo):
        return [text.strip() for text in
                combo.locator("li[data-nv-combobox-option]").all_inner_texts()]

    def select(self, combo, value):
        combo.locator("input[data-nv-combobox-input]").click()
        combo.locator(
            "li[data-nv-combobox-option]:not([data-nv-recent])",
            has_text=re.compile(r"^" + re.escape(value) + r"$")).first.click()

    def changes(self):
        return self.page.evaluate("() => window.__nvChanges || []")

    def stored_recent(self):
        return self.page.evaluate(
            "() => JSON.parse(localStorage.getItem('nv-model-recent'))")

    def assert_no_page_errors(self):
        self.assertEqual([], self.page_errors,
                         "Die Oberfläche erzeugte JavaScript-Fehler")

    # ---------- Prüfungen ----------

    def test_picker_uses_styled_dropdown_hooks_without_quick_filters(self):
        """Container/Panel-Hooks sind da; die alten Quick-Filter sind entfernt."""
        old_details = {"alpha/alpha-mini": {"fakten": {"kontext": "1 Token"}}}
        aside, combo = self.mount(
            current="alpha/alpha-mini",
            opts={"field": "model-probe",
                  "quickFilterDetails": old_details})
        self.assertIsNotNone(
            combo.get_attribute("data-nv-model-picker"),
            "Der Modell-Picker trägt kein data-nv-model-picker")
        self.assertEqual(
            "model-probe", combo.get_attribute("data-nv-field"),
            "data-nv-field wird nicht am Modell-Picker gesetzt")
        self.assertEqual(
            "alpha/alpha-mini", combo.get_attribute("data-nv-value"),
            "data-nv-value wird nicht am Modell-Picker gesetzt")
        self.assertEqual(
            1, combo.locator("input[data-nv-combobox-input]").count(),
            "Das Sucheingabefeld input[data-nv-combobox-input] fehlt")
        self.assertEqual(
            1, combo.locator("ul[data-nv-combobox-list]").count(),
            "Die Optionsliste ul[data-nv-combobox-list] fehlt")
        self.open_combo(combo)
        self.assertEqual(
            len(MODELS), combo.locator(
                "li[data-nv-combobox-option]:not([data-nv-recent])").count(),
            "Der Picker zeigt nicht alle angebotenen Modelle")
        self.assertEqual(
            1, combo.locator("[data-nv-model-panel]").count(),
            "Das Dropdown-Panel [data-nv-model-panel] fehlt")
        self.assertEqual(
            0, combo.locator("div[data-nv-quick-filters]").count(),
            "Der Modell-Picker enthält noch Quick-Filter-Boxen")
        self.assertEqual(
            0, combo.locator("select[data-nv-quick-filter]").count(),
            "Der Modell-Picker enthält noch Quick-Filter-Selects")
        self.assert_no_page_errors()

    def test_full_text_search_filters_case_insensitively(self):
        """Die Eingabe filtert die Dropdown-Liste als case-insensitive Teilstring."""
        aside, combo = self.mount()
        self.open_combo(combo)
        self.assertEqual(set(MODELS), set(self.option_texts(combo)),
                         "Der Picker zeigt nicht den vollen Modellkatalog")
        field = combo.locator("input[data-nv-combobox-input]")
        field.fill("BETA-P")
        self.wait_until(
            lambda: self.option_texts(combo) == ["beta/beta-pro"],
            timeout=5,
            message="Die Suche 'BETA-P' filtert nicht case-insensitive auf "
                    "beta/beta-pro: %r" % self.option_texts(combo))
        field.fill("alpha")
        self.wait_until(
            lambda: set(self.option_texts(combo)) == {
                "alpha/alpha-mini", "alpha/alpha-large"},
            timeout=5,
            message="Die Suche 'alpha' zeigt nicht beide Alpha-Modelle: %r"
                    % self.option_texts(combo))
        field.fill("")
        self.wait_until(
            lambda: set(self.option_texts(combo)) == set(MODELS),
            timeout=5,
            message="Das Leeren der Suche stellt die Liste nicht wieder her: %r"
                    % self.option_texts(combo))
        self.assert_no_page_errors()

    def test_blank_option_is_first_and_selectable(self):
        """Die Leeroption bleibt der erste Eintrag und setzt den Wert zurück."""
        aside, combo = self.mount(
            current="beta/beta-pro",
            opts={"blank": "— Standardmodell —"},
            capture_changes=True)
        self.open_combo(combo)
        first = combo.locator("li[data-nv-combobox-option]").first
        self.assertEqual("— Standardmodell —", (first.inner_text() or "").strip(),
                         "Die Leeroption steht nicht an erster Stelle")
        first.click()
        self.assertEqual(
            "", combo.get_attribute("data-nv-value"),
            "Die Leeroption setzt data-nv-value nicht auf den leeren Wert")
        self.assertEqual([""], self.changes(),
                         "Die Leeroption ruft onchange nicht mit '' auf")
        self.assert_no_page_errors()

    def test_resolve_default_hint_stays_available(self):
        """``resolveDefault`` bleibt Teil der öffentlichen API (Default-Hinweis)."""
        aside, combo = self.mount(
            current="",
            opts={"blank": "— Standardmodell —"},
            resolve_default="alpha/alpha-mini")
        hint = combo.locator("[data-nv-default-hint]")
        self.assertEqual(1, hint.count(),
                         "Der Default-Hinweis [data-nv-default-hint] fehlt")
        self.assertTrue(hint.first.is_visible(),
                        "Der Default-Hinweis ist bei leerem Wert nicht sichtbar")
        self.assertIn("alpha/alpha-mini", hint.first.inner_text(),
                      "Der Default-Hinweis nennt das aufgelöste Modell nicht")
        self.select(combo, "beta/beta-pro")
        self.assertFalse(hint.first.is_visible(),
                         "Der Default-Hinweis bleibt nach einer Auswahl sichtbar")
        self.open_combo(combo)
        combo.locator(
            "li[data-nv-combobox-option]:not([data-nv-recent])").first.click()
        self.wait_until(
            lambda: hint.first.is_visible(), timeout=5,
            message="Der Default-Hinweis erscheint nach der Leerauswahl nicht")
        self.assert_no_page_errors()

    def test_selecting_an_option_updates_value_and_calls_onchange(self):
        """Auswahl setzt data-nv-value und ruft onchange mit der Modell-ID."""
        aside, combo = self.mount(capture_changes=True)
        self.open_combo(combo)
        combo.locator(
            "li[data-nv-combobox-option]",
            has_text=re.compile(r"^beta/beta-pro$")).first.click()
        self.assertEqual(
            "beta/beta-pro", combo.get_attribute("data-nv-value"),
            "Die Auswahl setzt data-nv-value nicht")
        self.assertEqual(["beta/beta-pro"], self.changes(),
                         "Die Auswahl ruft onchange nicht mit der Modell-ID auf")
        self.assert_no_page_errors()

    def test_provider_filter_lives_left_of_the_list_and_combines_with_search(self):
        """Anbieterfilter stehen links, sind UND-verknüpft mit der Suche."""
        aside, combo = self.mount()
        self.open_combo(combo)
        providers = combo.locator("[data-nv-model-providers]")
        self.assertEqual(1, providers.count(),
                        "Die Anbieterleiste [data-nv-model-providers] fehlt")
        buttons = providers.locator("button[data-nv-provider]")
        self.assertEqual(
            {"", "alpha", "beta", "solo"},
            set(buttons.evaluate_all(
                "nodes => nodes.map(node => node.getAttribute('data-nv-provider'))")),
            "Die Anbieterknöpfe bilden die ID-Präfixe nicht ab")
        self.assertEqual(
            {"alpha", "beta", "solo"},
            set(providers.locator(
                "button[data-nv-model-provider][data-nv-provider]").evaluate_all(
                    "nodes => nodes.map("
                    "node => node.getAttribute('data-nv-provider'))")),
            "Die Anbieterknöpfe tragen nicht data-nv-model-provider")
        all_button = providers.locator(
            "button[data-nv-provider='']")
        self.assertEqual(
            "true", all_button.get_attribute("aria-pressed"),
            "Der 'Alle'-Knopf ist anfangs nicht aria-pressed=true")
        self.assertEqual(
            1, all_button.count(),
            "Der 'Alle'-Knopf mit data-nv-provider='' fehlt")

        provider_box = providers.bounding_box()
        list_box = combo.locator("ul[data-nv-combobox-list]").bounding_box()
        self.assertIsNotNone(provider_box)
        self.assertIsNotNone(list_box)
        self.assertLess(
            provider_box["x"], list_box["x"],
            "Der Anbieterfilter steht nicht links neben der Optionsliste")

        providers.locator(
            "button[data-nv-provider='alpha']").click()
        self.wait_until(
            lambda: set(self.option_texts(combo)) == {
                "alpha/alpha-mini", "alpha/alpha-large"},
            timeout=5,
            message="Der Anbieterfilter 'alpha' filtert nicht: %r"
                    % self.option_texts(combo))
        self.assertEqual(
            "true",
            providers.locator(
                "button[data-nv-provider='alpha']").get_attribute("aria-pressed"),
            "Der aktive Anbieterknopf ist nicht aria-pressed=true")

        field = combo.locator("input[data-nv-combobox-input]")
        field.fill("beta-pro")
        self.wait_until(
            lambda: self.option_texts(combo) == [],
            timeout=5,
            message="Anbieterfilter und Suche sind nicht UND-verknüpft: %r"
                    % self.option_texts(combo))

        all_button.click()
        self.wait_until(
            lambda: self.option_texts(combo) == ["beta/beta-pro"],
            timeout=5,
            message="Der 'Alle'-Knopf hebt den Anbieterfilter nicht auf: %r"
                    % self.option_texts(combo))
        self.assert_no_page_errors()

    def test_provider_filter_is_absent_for_a_single_provider(self):
        """Ohne mindestens zwei Anbieter bzw. ohne '/' gibt es keine Leiste."""
        aside, combo = self.mount(models=["alpha/eins", "alpha/zwei"])
        self.open_combo(combo)
        self.assertEqual(
            0, combo.locator("[data-nv-model-providers]").count(),
            "Bei nur einem Anbieter erscheint eine Anbieterleiste")
        aside, combo = self.mount(models=["ohne-schraegstrich-eins",
                                          "ohne-schraegstrich-zwei"])
        self.open_combo(combo)
        self.assertEqual(
            0, combo.locator("[data-nv-model-providers]").count(),
            "Ohne '/' in den IDs erscheint eine Anbieterleiste")
        self.assert_no_page_errors()

    def test_recent_section_renders_newest_first_without_current_or_unknown(self):
        """„Zuletzt verwendet“ folgt localStorage, ohne aktuellen/fehlenden Wert."""
        aside, combo = self.mount(
            current="beta/beta-pro",
            recent=["beta/beta-pro", "ghost/nicht-angeboten",
                    "solo/only-model", "beta/beta-ultra"])
        self.open_combo(combo)
        recent = combo.locator("[data-nv-model-recent]")
        self.assertEqual(1, recent.count(),
                        "Der Abschnitt [data-nv-model-recent] fehlt")
        self.assertTrue(recent.first.is_visible(),
                        "Der Abschnitt 'Zuletzt verwendet' ist nicht sichtbar")
        items = recent.locator(
            "li[data-nv-combobox-option][data-nv-recent]")
        self.assertEqual(
            ["solo/only-model", "beta/beta-ultra"],
            [text.strip() for text in items.all_inner_texts()],
            "Die zuletzt verwendeten Modelle sind nicht neueste-zuerst, "
            "enthalten den aktuellen Wert oder ein nicht angebotenes Modell")
        order = recent.first.evaluate(
            """(recent, list) => !!(recent.compareDocumentPosition(list)
                 & Node.DOCUMENT_POSITION_FOLLOWING)""",
            combo.locator("ul[data-nv-combobox-list]").element_handle())
        self.assertTrue(order,
                        "Die 'Zuletzt verwendet'-Sektion steht nicht vor der "
                        "Hauptliste")

        combo.locator("input[data-nv-combobox-input]").fill("solo")
        self.wait_until(
            lambda: not recent.first.is_visible(), timeout=5,
            message="Der 'Zuletzt verwendet'-Abschnitt bleibt bei Suche sichtbar")
        combo.locator("input[data-nv-combobox-input]").fill("")
        self.wait_until(
            lambda: recent.first.is_visible(), timeout=5,
            message="Der 'Zuletzt verwendet'-Abschnitt kommt nach dem Leeren "
                    "der Suche nicht zurück")
        self.assert_no_page_errors()

    def test_selecting_models_persists_recent_newest_first_deduped_max_three(self):
        """Auswahlen landen dedupliziert, neueste zuerst, auf drei begrenzt."""
        aside, combo = self.mount()
        self.select(combo, "beta/beta-pro")
        self.assertEqual(["beta/beta-pro"], self.stored_recent(),
                         "Die erste Auswahl wird nicht in nv-model-recent abgelegt")
        self.select(combo, "solo/only-model")
        self.assertEqual(
            ["solo/only-model", "beta/beta-pro"], self.stored_recent(),
            "Die zweite Auswahl steht nicht neueste-zuerst")
        self.select(combo, "beta/beta-ultra")
        self.assertEqual(
            ["beta/beta-ultra", "solo/only-model", "beta/beta-pro"],
            self.stored_recent(),
            "Die dritte Auswahl steht nicht neueste-zuerst")
        self.select(combo, "beta/beta-pro")
        stored = self.stored_recent()
        self.assertEqual(
            ["beta/beta-pro", "beta/beta-ultra", "solo/only-model"], stored,
            "Eine erneute Auswahl wird nicht dedupliziert und nach vorn "
            "gezogen: %r" % (stored,))
        self.assertEqual(3, len(stored),
                         "nv-model-recent speichert mehr als drei Modelle")
        self.assert_no_page_errors()

    def test_keyboard_selection_escape_and_outside_click_still_work(self):
        """Pfeiltasten/Enter wählen; Escape und Klick außerhalb schließen."""
        aside, combo = self.mount(capture_changes=True)
        field = combo.locator("input[data-nv-combobox-input]")
        field.click()
        self.wait_until(
            lambda: field.get_attribute("aria-expanded") == "true",
            timeout=5, message="Die Liste öffnet nicht per Klick")
        self.page.keyboard.press("ArrowDown")
        self.page.keyboard.press("Enter")
        selected = combo.get_attribute("data-nv-value")
        self.assertIn(selected, MODELS,
                      "Pfeiltaste + Enter wählt kein Modell: %r" % selected)
        self.assertEqual([selected], self.changes(),
                         "Die Tastaturauswahl ruft onchange nicht auf")
        self.wait_until(
            lambda: field.get_attribute("aria-expanded") == "false",
            timeout=5, message="Enter schließt die Liste nicht")

        field.click()
        self.wait_until(
            lambda: field.get_attribute("aria-expanded") == "true",
            timeout=5, message="Die Liste öffnet nach der Auswahl nicht erneut")
        aside.locator(".nv-editview-head h2").click()
        self.wait_until(
            lambda: field.get_attribute("aria-expanded") == "false",
            timeout=5, message="Ein Klick außerhalb schließt die Liste nicht")

        field.click()
        self.wait_until(
            lambda: field.get_attribute("aria-expanded") == "true",
            timeout=5, message="Die Liste öffnet nicht erneut")
        self.page.keyboard.press("Escape")

        def closed_by_escape():
            if not combo.is_visible():
                return True  # Escape schloss zugleich die Edit-View
            return field.get_attribute("aria-expanded") == "false"

        self.wait_until(
            closed_by_escape, timeout=5,
            message="Escape schließt die Liste nicht")
        self.assert_no_page_errors()

    def test_typing_after_escape_starts_a_fresh_search(self):
        """Nach Escape startet die nächste Texteingabe eine frische Suche.

        Regression GH-258: ``open()`` markiert beim erneuten Öffnen den
        Anzeigewert per ``input.select()``. Tippt man direkt nach Escape
        weiter, ersetzt das erste Zeichen diese Auswahl, sodass der
        ``input``-Handler einen Filter aus altem Anzeigewert und Zeichen
        bildet. Erwartet wird, dass das Feld exakt den neuen Suchtext enthält
        und die Liste nur den passenden Treffer zeigt.
        """
        aside, combo = self.mount(current="beta/beta-pro")
        field = combo.locator("input[data-nv-combobox-input]")
        field.click()
        field.fill("alpha")
        self.wait_until(
            lambda: self.option_texts(combo) == [
                "alpha/alpha-mini", "alpha/alpha-large"],
            timeout=5, message="Vorbedingung: Suche 'alpha' filtert nicht")
        self.page.keyboard.press("Escape")
        self.wait_until(
            lambda: field.get_attribute("aria-expanded") == "false",
            timeout=5, message="Escape schließt die Liste nicht")

        self.page.keyboard.type("solo")
        self.wait_until(
            lambda: field.input_value() == "solo",
            timeout=5,
            message="Nach Escape enthält das Suchfeld nicht den frisch "
                    "getippten Text 'solo', sondern %r"
                    % field.input_value())
        self.wait_until(
            lambda: self.option_texts(combo) == ["solo/only-model"],
            timeout=5,
            message="Nach Escape filtert die Liste nicht auf den frisch "
                    "getippten Suchtext 'solo': %r" % self.option_texts(combo))
        self.assert_no_page_errors()

    def test_typing_after_outside_click_starts_a_fresh_search(self):
        """Auch nach Klick außerhalb beginnt die nächste Suche bei null."""
        aside, combo = self.mount(current="beta/beta-pro")
        field = combo.locator("input[data-nv-combobox-input]")
        field.click()
        field.fill("alpha")
        aside.locator(".nv-editview-head h2").click()
        self.wait_until(
            lambda: field.get_attribute("aria-expanded") == "false",
            timeout=5, message="Der Klick außerhalb schließt die Liste nicht")

        field.click()
        self.page.keyboard.type("solo")
        self.wait_until(
            lambda: field.input_value() == "solo",
            timeout=5,
            message="Nach dem erneuten Fokus enthält das Suchfeld nicht den "
                    "frisch getippten Text 'solo', sondern %r"
                    % field.input_value())
        self.wait_until(
            lambda: self.option_texts(combo) == ["solo/only-model"],
            timeout=5,
            message="Nach dem erneuten Fokus filtert die Liste nicht auf "
                    "'solo': %r" % self.option_texts(combo))
        self.assert_no_page_errors()

    def test_provider_switch_activates_first_row_for_enter(self):
        """Nach Anbieterwechsel ist die erste sichtbare Zeile aktiv.

        Regression GH-258: War die Liste vor dem Wechsel leer (Suche ohne
        Treffer im alten Anbieter), blieb ``active`` bei -1. Nach dem Wechsel
        auf einen Anbieter mit Treffern muss die erste Modellzeile
        ``aria-selected="true"`` tragen, damit Enter sofort auswählt. Der
        Mount erfolgt ohne ``blank``.
        """
        aside, combo = self.mount()
        self.open_combo(combo)
        providers = combo.locator(
            "button[data-nv-provider]")
        providers.filter(
            has_text=re.compile(r"^alpha$")).first.click()
        field = combo.locator("input[data-nv-combobox-input]")
        field.fill("beta")
        self.wait_until(
            lambda: self.option_texts(combo) == [],
            timeout=5,
            message="Vorbedingung: Suche 'beta' im Anbieter alpha ist nicht leer")

        providers.filter(
            has_text=re.compile(r"^beta$")).first.click()
        self.wait_until(
            lambda: self.option_texts(combo) == [
                "beta/beta-pro", "beta/beta-ultra"],
            timeout=5,
            message="Der Anbieterwechsel auf beta zeigt nicht die beta-Modelle")
        active = combo.locator(
            "li[data-nv-combobox-option][aria-selected='true']")
        self.assertEqual(
            1, active.count(),
            "Nach dem Anbieterwechsel ist keine Modellzeile aktiv")
        self.assertEqual(
            "beta/beta-pro", (active.first.inner_text() or "").strip(),
            "Nach dem Anbieterwechsel ist nicht die erste sichtbare Zeile aktiv")

        field.click()
        self.page.keyboard.press("Enter")
        self.assertEqual(
            "beta/beta-pro", combo.get_attribute("data-nv-value"),
            "Enter wählt nach dem Anbieterwechsel nicht die erste aktive Zeile")
        self.assert_no_page_errors()

    def test_long_model_ids_are_fully_readable_on_a_narrow_viewport(self):
        """Lange IDs werden nicht abgeschnitten; kein horizontales Scrollen."""
        self.page.set_viewport_size({"width": 390, "height": 844})
        aside, combo = self.mount(models=LONG_MODELS)
        self.open_combo(combo)
        self.assertEqual(
            1, combo.locator("[data-nv-model-panel]").count(),
            "Das Dropdown-Panel [data-nv-model-panel] fehlt")
        self.assertIsNotNone(
            combo.get_attribute("data-nv-model-picker"),
            "Der Modell-Picker trägt kein data-nv-model-picker")
        input_box = combo.locator(
            "input[data-nv-combobox-input]").bounding_box()
        panel_box = combo.locator("[data-nv-model-panel]").bounding_box()
        self.assertIsNotNone(input_box)
        self.assertIsNotNone(panel_box)
        self.assertGreaterEqual(
            panel_box["width"], input_box["width"] - 2,
            "Das Dropdown-Panel ist schmaler als das Eingabefeld "
            f"(panel={panel_box['width']}, input={input_box['width']})")
        clipped = combo.evaluate(
            """combo => Array.from(combo.querySelectorAll(
                 'li[data-nv-combobox-option]')).filter(node => {
                   return node.scrollWidth > node.clientWidth + 1;
                 }).map(node => (node.textContent || '').trim())""")
        self.assertEqual(
            [], clipped,
            "Lange Modell-IDs werden im Dropdown abgeschnitten: %r" % clipped)
        overflow = self.page.evaluate(
            "() => document.documentElement.scrollWidth - window.innerWidth")
        self.assertLessEqual(
            overflow, 2,
            "Der Modell-Picker erzwingt horizontales Scrollen: %s px" % overflow)
        self.assert_no_page_errors()


if __name__ == "__main__":
    unittest.main()
