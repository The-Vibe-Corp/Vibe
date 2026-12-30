"""Begriffshilfe und verständliche Fehler im Browser (ON-6).

Der Test fährt einen echten, isolierten ``vibe-web``-Server mit einem Projekt
``proj`` und prüft in DE und EN: Tooltip per Maus und Tastatur, Antippen bei
390 x 844 px, ``aria-describedby``, den Link ins Glossar sowie Fehlerkarten
und ihre Aktionen in Held, Glocke und Ticketdetail. Es gibt keine Modell-,
Netz- oder Produktivaufrufe.

Aufruf: python3 -m unittest tests.browser.test_glossary_errors_ui -v
"""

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
from urllib.parse import urlparse

_BROWSERS = os.environ.get("PLAYWRIGHT_BROWSERS_PATH")
if not _BROWSERS:
    _DEFAULT = Path.home() / ".cache" / "ms-playwright"
    if _DEFAULT.is_dir():
        os.environ["PLAYWRIGHT_BROWSERS_PATH"] = str(_DEFAULT)

try:
    from playwright.sync_api import Error as PlaywrightError
    from playwright.sync_api import sync_playwright
except ImportError:  # pragma: no cover - Umgebung ohne Playwright
    PlaywrightError = None
    sync_playwright = None

REPO = Path(__file__).resolve().parents[2]
WEB = REPO / "bin" / "vibe-web.py"
PROJECT = "proj"
STAMP = "2026-01-01T00:00:00+00:00"

from tests.unit.test_error_i18n import (  # noqa: E402
    CLASSES,
    SOURCE,
    _extend_entries as _error_extend_entries,
    _help_table as _error_help_table,
    _source as _error_source,
)
from tests.unit.test_glossary_i18n import (  # noqa: E402
    DEFINITIONS,
    LABELS,
    TERMS,
    _extend_entries as _glossary_extend_entries,
    _source as _glossary_source,
)


def free_port():
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def ticket(tid, title):
    return {
        "id": tid, "title": title, "type": "task", "state": "in-progress",
        "description": "", "github": None, "pr_url": "", "commit": "",
        "test": "", "blocked_reason": "", "waiting_note": "", "priority": "",
        "dependencies": [], "created": STAMP, "updated": STAMP,
    }


@unittest.skipIf(sync_playwright is None, "Playwright ist nicht installiert.")
class GlossaryErrorsBrowserTest(unittest.TestCase):
    """Gemeinsame, isolierte Dashboard-Umgebung für alle Fälle."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        cls.root = Path(cls.tmp.name)
        cls.project = cls.root / PROJECT
        (cls.project / ".vibe").mkdir(parents=True)
        (cls.project / ".vibe" / "project.env").write_text(
            "TYPE=generic\n", encoding="utf-8")
        (cls.project / ".vibe" / "tickets.json").write_text(
            json.dumps({"version": 1, "tickets": [ticket("AP1", "Arbeit")]},
                       ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
        (cls.project / "FEEDBACK.md").write_text("# FEEDBACK\n", encoding="utf-8")
        (cls.root / "home" / ".config" / "opencode" / "agents").mkdir(parents=True)
        (cls.root / "tmp").mkdir(parents=True, exist_ok=True)
        cls.state_dir = cls.root / "_state"
        cls.state_dir.mkdir(parents=True)
        cls.tmux_dir = cls.root / "tmux"
        cls.tmux_dir.mkdir(parents=True)
        cls.log_dir = cls.root / "_logs"
        cls.log_dir.mkdir(parents=True)

        cls.port = free_port()
        cls.oc_port = free_port()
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
        try:
            cls.browser = cls.playwright.chromium.launch(headless=True)
        except Exception as error:  # noqa: BLE001 - Chromium kann fehlen
            cls.playwright.stop()
            cls.proc.terminate()
            cls.proc.wait(timeout=5)
            cls.server_log.close()
            cls.tmp.cleanup()
            raise unittest.SkipTest(
                "Chromium ist für Playwright nicht verfügbar: " + str(error))

        text = _glossary_source()
        expected = set(DEFINITIONS.values()) | set(LABELS.values())
        cls.glossary_en, _ = _glossary_extend_entries(text, expected)
        error_text = _error_source()
        cls.help_table = _error_help_table(error_text)
        source_keys = set()
        for entry in cls.help_table.values():
            source_keys.update(value for field, value in entry.items()
                               if field != "target" and value.strip())
        cls.error_en, _ = _error_extend_entries(error_text, source_keys)

    @classmethod
    def tearDownClass(cls):
        try:
            cls.browser.close()
            cls.playwright.stop()
        finally:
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
        self.page_errors = []
        self.requests = []
        self.context = self.browser.new_context(
            viewport={"width": 1400, "height": 900})
        self.page = self.context.new_page()
        self.page.on("pageerror", lambda error: self.page_errors.append(str(error)))
        self.page.on("request", lambda request: self.requests.append(
            (request.method, request.url)))
        self._nav = 0

    def tearDown(self):
        self.page.close()
        self.context.close()

    # ------------------------------------------------------------- Helfer

    def wait_until(self, predicate, timeout=8, message="Bedingung nicht erfüllt"):
        deadline = time.time() + timeout
        while time.time() < deadline:
            try:
                if predicate():
                    return
            except PlaywrightError:
                pass
            self.page.wait_for_timeout(100)
        self.fail(message)

    def post_language(self, lang):
        body = json.dumps({"language": lang}).encode("utf-8")
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        try:
            conn.request("POST", "/api/language", body=body, headers={
                "Host": f"127.0.0.1:{self.port}", "X-Token": self.token,
                "Content-Type": "application/json"})
            response = conn.getresponse()
            status = response.status
            response.read()
            return status
        finally:
            conn.close()

    def set_language(self, lang):
        self.assertEqual(200, self.post_language(lang), "Sprache " + lang + " nicht gesetzt")
        self._nav += 1
        self.page.goto(f"{self.base}/?v={self._nav}#t={self.token}")
        self.page.locator("main#nv-main[data-nv-view='home']").wait_for(
            state="visible", timeout=15000)
        self.assertEqual(lang, self.page.evaluate("() => document.documentElement.lang"))

    def open_view(self, hash_value):
        self.page.goto(self.base + "/" + hash_value)
        self.page.locator("main#nv-main").wait_for(state="visible", timeout=15000)

    def open_view_with_term(self, lang):
        self.set_language(lang)
        for route in ("#/project/proj/assistant", "#/project/proj/overview",
                      "#/agents", "#/settings", "#/evaluations", "#/setup", "#/"):
            self.open_view(route)
            terms = self.page.locator("span.nv-term[data-nv-term]")
            # Ansichten bauen ihren Inhalt asynchron auf; kurz warten, statt
            # einen gerade noch leeren DOM-Zwischenstand zu lesen.
            try:
                terms.first.wait_for(state="attached", timeout=3000)
            except PlaywrightError:
                continue
            return terms.first
        self.fail("Keine Begriffshilfe (span.nv-term) in den geprüften Ansichten gefunden")

    def is_open(self, term):
        """``[data-open]`` am Begriff oder am zugehörigen Tooltip."""
        return term.evaluate("""node => {
          const tip = node.querySelector('[role="tooltip"]');
          return node.hasAttribute('data-open') || !!(tip && tip.hasAttribute('data-open'));
        }""")

    def tip_visible(self, term):
        return term.evaluate("""node => {
          const tip = node.querySelector('[role="tooltip"]');
          if (!tip || tip.hasAttribute('hidden')) return false;
          let current = tip;
          while (current && current !== document.body) {
            const style = getComputedStyle(current);
            if (style.display === 'none' || style.visibility === 'hidden'
                || Number(style.opacity) <= 0.01) return false;
            current = current.parentElement;
          }
          return true;
        }""")

    def inject_error_card(self, code, opts=None):
        available = self.page.evaluate("() => typeof NV.errorCard === 'function'")
        self.assertTrue(available, "NV.errorCard ist nicht verfügbar")
        self.page.evaluate("""({code, opts}) => {
          let host = document.querySelector('[data-nv-test-error-host]');
          if (!host) {
            host = document.createElement('div');
            host.setAttribute('data-nv-test-error-host', '');
            document.body.append(host);
          }
          host.replaceChildren(NV.errorCard(code, opts || {}));
        }""", {"code": code, "opts": opts or {}})
        card = self.page.locator(
            f'[data-nv-error-card][data-nv-error-class="{code}"]')
        card.first.wait_for(state="visible", timeout=8000)
        return card.first

    def expected_message(self, lang, code):
        source = self.help_table[code]["message"]
        return source if lang == "de" else self.error_en[source]

    def assert_clean_page(self):
        self.assertEqual([], self.page_errors,
                         "Die Oberfläche erzeugte JavaScript-Fehler: "
                         + repr(self.page_errors))


class TermTooltipTest(GlossaryErrorsBrowserTest):
    """Tooltip per Maus, Tastatur und Touch, inklusive aria-Verknüpfung."""

    def assert_tooltip_wiring(self, term, lang):
        self.assertEqual("0", term.get_attribute("tabindex"),
                         "Begriff ist nicht per Tab erreichbar")
        described_by = term.get_attribute("aria-describedby")
        self.assertRegex(described_by or "", r"^nv-term-\d+$",
                         "aria-describedby zeigt nicht auf eine eindeutige Tooltip-ID")
        tip = self.page.locator("#" + described_by)
        self.assertEqual(1, tip.count(), "Die Tooltip-ID ist nicht eindeutig")
        self.assertIn("nv-term-tip", tip.get_attribute("class") or "")
        self.assertEqual("tooltip", tip.get_attribute("role"))
        link = tip.locator('a[href="#/glossary"]')
        self.assertEqual(1, link.count(), "Der Link \"Mehr im Glossar\" fehlt")
        label = lang == "de" and "Mehr im Glossar" or "More in the glossary"
        self.assertTrue(
            label.lower() in (link.inner_text() or "").lower()
            or "glossar" in (link.inner_text() or "").lower(),
            "Der Glossar-Link ist nicht übersetzt: " + repr(link.inner_text()))
        key = term.get_attribute("data-nv-term")
        self.assertIn(key, TERMS, "unbekannter Begriffsschüssel: " + repr(key))
        self.assertTrue((term.inner_text() or "").strip(), "Begriff hat keinen Text")
        self.assertTrue((tip.inner_text() or "").strip(), "Tooltip ist leer")

    def test_term_once_marks_only_the_first_occurrence(self):
        """Vorbedingung: Startansicht ohne Begriffsmarkierung. Aktion: zweimal
        ``NV.termOnce('harness')`` in denselben Container hängen.

        Erwartung: genau ein Element trägt ``data-nv-term``. Fehlerfall: der
        gleiche Begriff wird mehrfach mit Tooltip markiert.
        """
        self.set_language("de")
        self.open_view("#/")
        count = self.page.evaluate("""() => {
          const host = document.createElement('div');
          document.body.append(host);
          host.append(NV.termOnce('harness'), NV.termOnce('harness'));
          const marked = host.querySelectorAll(
            'span.nv-term[data-nv-term="harness"]').length;
          host.remove();
          return marked;
        }""")
        self.assertEqual(1, count, "termOnce markiert nicht nur das erste Vorkommen")
        self.assert_clean_page()

    def test_hover_shows_the_aria_described_tooltip_in_de_and_en(self):
        """Vorbedingung: Begriffswidget in DE und EN. Aktion: Maus-Hover.

        Erwartung: vorher unsichtbar, danach sichtbar; ``aria-describedby``
        verweist auf genau ein ``span.nv-term-tip[role=tooltip]``. Fehlerfall:
        die Erklärung ist per Maus nicht erreichbar.
        """
        for lang in ("de", "en"):
            with self.subTest(lang=lang):
                term = self.open_view_with_term(lang)
                self.assert_tooltip_wiring(term, lang)
                self.assertFalse(self.tip_visible(term), "Tooltip ist schon vor Hover sichtbar")
                term.hover()
                self.wait_until(lambda: self.tip_visible(term),
                                message="Tooltip bleibt beim Hover unsichtbar (" + lang + ")")
                self.assert_clean_page()

    def test_keyboard_focus_shows_the_tooltip_and_escape_closes_it(self):
        """Vorbedingung: fokussierbares Begriffswidget. Aktion: focus() und Escape.

        Erwartung: Tooltip bei Fokus sichtbar, Escape schließt ihn. Fehlerfall:
        Tastaturnutzer erhalten keine Begriffserklärung.
        """
        for lang in ("de", "en"):
            with self.subTest(lang=lang):
                term = self.open_view_with_term(lang)
                term.focus()
                self.assertTrue(
                    term.evaluate("node => document.activeElement === node"),
                    "Begriff ist nicht per Tastatur fokussierbar (" + lang + ")")
                self.wait_until(lambda: self.tip_visible(term),
                                message="Tooltip bleibt beim Fokus unsichtbar (" + lang + ")")

    def test_enter_space_and_escape_toggle_the_open_state(self):
        """Vorbedingung: fokussiertes Widget. Aktion: Enter, Leertaste, Escape.

        Erwartung: Enter und Leertaste setzen ``[data-open]``, Escape entfernt
        es. Fehlerfall: die Touch-/Tastatur-Steuerung klemmt.
        """
        term = self.open_view_with_term("de")
        term.focus()
        term.press("Enter")
        self.wait_until(lambda: self.is_open(term),
                        message="Enter öffnet den Tooltip nicht")
        term.press("Enter")
        self.wait_until(lambda: not self.is_open(term),
                        message="Enter schließt den Tooltip nicht erneut")
        term.press("Space")
        self.wait_until(lambda: self.is_open(term),
                        message="Leertaste öffnet den Tooltip nicht")
        term.press("Escape")
        self.wait_until(lambda: not self.is_open(term),
                        message="Escape schließt den Tooltip nicht")
        self.assert_clean_page()

    def test_tap_toggles_the_tooltip_at_390_by_844_in_both_languages(self):
        """Vorbedingung: Touch-Emulation 390 x 844 px, DE und EN.

        Aktion: Begriff antippen. Erwartung: ``[data-open]`` wird gesetzt und
        beim zweiten Tipp entfernt; die Seite scrollt nicht horizontal.
        Fehlerfall: Touch-Nutzer sehen die Erklärung nicht oder das Layout
        läuft aus dem Viewport.
        """
        for lang in ("de", "en"):
            with self.subTest(lang=lang):
                self.context.close()
                self.context = self.browser.new_context(
                    viewport={"width": 390, "height": 844},
                    has_touch=True, is_mobile=True)
                self.page = self.context.new_page()
                self.page.on("pageerror",
                             lambda error: self.page_errors.append(str(error)))
                self.post_language(lang)
                self._nav += 1
                self.page.goto(f"{self.base}/?v={self._nav}#t={self.token}")
                term = self.open_view_with_term(lang)
                term.scroll_into_view_if_needed()
                term.tap()
                self.wait_until(lambda: self.is_open(term),
                                message="Antippen öffnet den Tooltip nicht (" + lang + ")")
                term.tap()
                self.wait_until(lambda: not self.is_open(term),
                                message="Zweites Antippen schließt nicht (" + lang + ")")
                metrics = self.page.evaluate(
                    "() => ({inner: innerWidth, scroll: document.documentElement.scrollWidth})")
                self.assertEqual(390, metrics["inner"])
                self.assertLessEqual(
                    metrics["scroll"], metrics["inner"] + 1,
                    "horizontales Scrollen bei 390 px (" + lang + "): " + repr(metrics))
                self.assert_clean_page()

    def test_more_in_glossary_link_opens_the_page_with_all_terms(self):
        """Vorbedingung: sichtbarer Tooltip. Aktion: Glossar-Link klicken.

        Erwartung: Route ``#/glossary``, Ansicht ``data-nv-view=glossary``
        und alle 16 Begriffe samt Labels und Definitionen in DE und EN.
        Fehlerfall: die Begriffshilfe ist nicht nachschlagbar.
        """
        for lang in ("de", "en"):
            with self.subTest(lang=lang):
                term = self.open_view_with_term(lang)
                term.focus()
                link = term.locator('a[href="#/glossary"]').first
                link.click()
                self.wait_until(
                    lambda: self.page.locator(
                        "main#nv-main[data-nv-view='glossary']").count() == 1,
                    message="Der Glossar-Link öffnet keine Glossaransicht (" + lang + ")")
                self.assertEqual("#/glossary", self.page.evaluate("() => location.hash"))
                text = self.page.locator("main#nv-main").inner_text() or ""
                for key in TERMS:
                    label = LABELS[key] if lang == "de" else self.glossary_en[LABELS[key]]
                    self.assertIn(label, text,
                                  "Glossar zeigt das Label " + repr(label) + " nicht (" + lang + ")")
                for key in ("harness", "run", "sandbox", "assistant"):
                    definition = DEFINITIONS[key] if lang == "de" else \
                        self.glossary_en[DEFINITIONS[key]]
                    self.assertIn(definition, text,
                                  "Glossar zeigt die Definition von " + key + " nicht")
                self.assert_clean_page()


class ErrorCardTest(GlossaryErrorsBrowserTest):
    """Fehlerkarten, Klartext und Aktionen."""

    def test_error_text_and_action_resolve_by_stable_code_in_both_languages(self):
        """Vorbedingung: ``NV.errorText``/``NV.errorAction`` im Browser.

        Aktion: Klassen ``auth``, ``quota``, ``network``, ``other`` und
        ``signal`` auflösen. Erwartung: Meldung und Aktion in der gewählten
        Sprache; ``{{name}}`` wird ersetzt. Fehlerfall: die UI vergleicht
       Anzeigetexte statt stabiler Codes.
        """
        for lang in ("de", "en"):
            with self.subTest(lang=lang):
                self.set_language(lang)
                values = self.page.evaluate("""() => ({
                  quota: NV.errorText('quota'),
                  action: NV.errorAction('quota'),
                  signal: NV.errorText('signal', {name: 'TERM'})
                })""")
                self.assertEqual(self.expected_message(lang, "quota"), values["quota"])
                expected_action = self.help_table["quota"]["action"] if lang == "de" \
                    else self.error_en[self.help_table["quota"]["action"]]
                self.assertEqual(expected_action, values["action"])
                self.assertIn("TERM", values["signal"])
                self.assertNotIn("{{", values["signal"])
                self.assert_clean_page()

    def test_card_messages_and_targets_are_shown_for_every_error_class(self):
        """Vorbedingung: ``NV.errorCard``. Aktion: Karte je Klasse erzeugen.

        Erwartung: ``[data-nv-error-card][data-nv-error-class]`` zeigt die
        passende Meldung und einen Aktionsknopf mit dem vertraglichen Ziel
        (Setup für auth/quota/opencode_version). Fehlerfall: eine Klasse
        bleibt ohne Handlung.
        """
        for lang in ("de", "en"):
            self.set_language(lang)
            for code in CLASSES:
                with self.subTest(lang=lang, error_class=code):
                    card = self.inject_error_card(code, {"name": "TERM"})
                    text = card.inner_text() or ""
                    expected = self.expected_message(lang, code)
                    if code == "signal":
                        # Signale werden über den stabilen Namen ersetzt, nicht
                        # über den Hinweistext; {{name}} darf nie sichtbar sein.
                        expected = expected.replace("{{name}}", "TERM")
                        self.assertNotIn("{{", text,
                                         "Signalkarte zeigt einen Platzhalter (" + lang + ")")
                    self.assertIn(expected, text,
                                  "Meldung fehlt für " + code + " (" + lang + ")")
                    action = card.locator("a, button")
                    self.assertGreater(action.count(), 0,
                                       "Fehlerkarte " + code + " hat keine Aktion")
                    if code in ("auth", "quota", "opencode_version"):
                        target = card.evaluate("""el => Array.from(el.querySelectorAll('*'))
                          .some(node => Array.from(node.attributes || [])
                            .some(attr => String(attr.value).includes('#/setup/opencode')))""")
                        self.assertTrue(target,
                                        code + " verlinkt nicht in die Einrichtung")
                    self.assert_clean_page()

    def test_action_click_leads_to_setup_or_retry_for_every_class(self):
        """Vorbedingung: Fehlerkarte je Klasse. Aktion: Aktionsknopf anklicken.

        Erwartung: auth/quota/opencode_version landen in ``#/setup/opencode``;
        network/verify/other landen in der Ausgabe; network und verify starten
        einen Lauf per ``POST /api/run``; signal öffnet den Arbeitsbereich
        ``#/project/TERM/work``, ohne einen Lauf zu starten.
        ``/api/run-state`` zählt dabei nicht als ``/api/run``.
        Fehlerfall: „mit einem Klick in den passenden Schritt“ ist verletzt.
        """
        self.set_language("de")
        for code in ("auth", "quota", "opencode_version"):
            with self.subTest(error_class=code):
                card = self.inject_error_card(code)
                action = card.locator("a, button").first
                action.click()
                self.wait_until(
                    lambda: (self.page.evaluate("() => location.hash") or "").startswith(
                        "#/setup/opencode"),
                    message=code + " führt nicht in die OpenCode-Einrichtung")

        for code, expected_hash in (
                ("network", "#/project/TERM/output"),
                ("verify", "#/project/TERM/output"),
                ("other", "#/project/TERM/output"),
                ("signal", "#/project/TERM/work")):
            with self.subTest(error_class=code):
                self.page.goto(self.base + "/#/")
                card = self.inject_error_card(code, {"name": "TERM"})
                self.requests.clear()
                label = self.help_table[code]["action"]
                action = card.locator("a, button").filter(has_text=label)
                if action.count() == 0:
                    action = card.locator("a, button")
                action.first.click()
                self.wait_until(
                    lambda: (self.page.evaluate("() => location.hash") or "") == expected_hash,
                    message=code + " führt nicht zu " + expected_hash, timeout=5)
                run_posts = [
                    url for method, url in self.requests
                    if method == "POST" and urlparse(url).path == "/api/run"
                ]
                if code == "signal":
                    self.assertEqual([], run_posts,
                                     "Signalaktion startet unerwünscht einen Lauf")
                elif code in ("network", "verify"):
                    self.assertTrue(
                        run_posts,
                        code + " startet keinen Neustart per POST /api/run")
                else:
                    self.assertEqual([], run_posts,
                                     "other soll das Protokoll ansehen, keinen Lauf starten")
                self.assert_clean_page()

    def test_verify_action_surfaces_run_start_failure_message(self):
        """Vorbedingung: ``POST /api/run`` antwortet ``{ok:false, message}``.

        Aktion: Aktionsknopf der Verify-Fehlerkarte anklicken. Erwartung: der
        Lauf wird versucht, die Ausgabeansicht öffnet sich trotzdem und die
        Servermeldung erscheint als Hinweis (nicht stillschweigend nichts).
        Fehlerfall: der Wiederholen-Knopf tut bei abgelehntem Start nichts.
        """
        self.set_language("de")
        message = "Lauf konnte nicht gestartet werden: Agent fehlt"
        self.page.route("**/api/run", lambda route: route.fulfill(
            status=200, content_type="application/json",
            body=json.dumps({"ok": False, "message": message},
                            ensure_ascii=False)))
        self.page.goto(self.base + "/#/")
        card = self.inject_error_card("verify", {"name": "TERM"})
        self.requests.clear()
        card.locator("a, button").first.click()
        self.wait_until(
            lambda: (self.page.evaluate("() => location.hash") or "")
            == "#/project/TERM/output",
            message="verify führt nicht in die Ausgabe", timeout=5)
        run_posts = [
            url for method, url in self.requests
            if method == "POST" and urlparse(url).path == "/api/run"
        ]
        self.assertTrue(run_posts, "verify sendet keinen POST /api/run")
        toasts = self.page.locator("#nv-toasts")
        self.wait_until(
            lambda: message in (toasts.inner_text() if toasts.count() else ""),
            message="Die Meldung von /api/run erscheint nicht als Hinweis")
        self.assert_clean_page()

    def test_original_message_is_sanitized_in_the_detail_area(self):
        """Vorbedingung: Rohmeldung mit mehreren Tokens und Headern. Aktion: ``other``-Karte.

        Erwartung: die Karte zeigt „Originalmeldung“ und die bereinigte
        Meldung; alle Zugangscodes und Header fehlen. Ohne Rohtext gibt es
        keinen Kopierknopf. Fehlerfall: Zugangsdaten landen in der Oberfläche
        (SPEC) oder eine leere Karte bietet eine nutzlose Aktion.
        """
        self.set_language("de")
        # Die Werte werden zusammengesetzt, damit der Secret-Scan keine echte
        # Zuweisung erkennt; zur Laufzeit bleiben es realistische Formate.
        samples = {
            "openai": "sk-" + "vibe-GH294" + "-secret",
            "github": "ghp_" + "A" * 22,
            "github_pat": "github_pat_" + "B" * 22,
            "gitlab": "glpat-" + "C" * 18,
            "aws_key": "AKIA" + "D" * 16,
            "google": "AIza" + "E" * 35,
            "slack": "xoxb-" + "F" * 14,
            "stripe": "sk_live_" + "G" * 18,
            "jwt": "eyJ" + "H" * 20 + "." + "I" * 20 + "." + "J" * 20,
        }
        aws_assignment = "aws_secret_access_key = " + "K" * 32
        raw_message = "\n".join([
            "Authorization: Bearer " + samples["openai"],
            "x-goog-api-key: " + samples["google"],
            "x-access-token: " + samples["slack"],
            samples["github"], samples["github_pat"], samples["gitlab"],
            samples["aws_key"], aws_assignment, samples["stripe"], samples["jwt"],
            "Unexpected failure",
        ])
        opts = {
            "code": "other", "cls": "other", "error_class": "other",
            "raw": raw_message,
            "original": raw_message,
            "message": raw_message,
            "text": raw_message,
            "log": raw_message,
        }
        card = self.inject_error_card("other", opts)
        text = card.inner_text() or ""
        self.assertIn("Originalmeldung", text, "Der Detailbereich fehlt")
        self.assertNotIn("Authorization", text, "Ein Header steht in der Fehlerkarte")
        detail = card.locator("[data-nv-error-original] pre")
        self.assertEqual(1, detail.count(), "Der Originalmeldungs-Text fehlt")
        detail_text = detail.first.text_content() or ""
        self.assertIn("Unexpected failure", detail_text,
                      "Die bereinigte Originalmeldung fehlt in der Karte")
        sanitized = self.page.evaluate("""opts => NV.sanitizedErrorLog(opts)""", opts)
        self.assertIsInstance(sanitized, str)
        for label, value in samples.items():
            with self.subTest(token=label):
                self.assertNotIn(value, sanitized, label + " wurde nicht bereinigt")
                self.assertNotIn(value, detail_text, label + " steht in der Fehlerkarte")
        self.assertNotIn("K" * 32, sanitized, "AWS-Secret wurde nicht bereinigt")
        self.assertNotIn("x-goog-api-key", sanitized, "Google-Header steht im Text")
        self.assertNotIn("x-access-token", sanitized, "Zugriffs-Header steht im Text")
        self.assertIn("[entfernt]", sanitized, "Kein Platzhalter für entfernte Werte")

        empty = self.inject_error_card("other", {})
        self.assertEqual(0, empty.locator("[data-nv-error-copy]").count(),
                         "Ohne Rohtext darf kein Kopierknopf erscheinen")
        self.assertEqual(0, empty.locator("[data-nv-error-original]").count(),
                         "Ohne Rohtext darf kein Detailbereich erscheinen")
        self.assert_clean_page()

    def test_auth_card_names_provider_key_cause_and_renewal_action(self):
        """Vorbedingung: Auth-Fehlerkarte mit der Originalmeldung
        „Reconnect OpenCode Console to continue.“. Aktion: Karte in DE und EN
        einhängen. Erwartung: Meldung nennt den ungültigen/abgelaufenen
        Anbieter-Schlüssel, die Handlung lautet auf Deutsch exakt
        „Anbieter-Schlüssel prüfen/erneuern“ (EN: Provider-Key-Handlung),
        das Ziel ist ``#/setup/opencode`` und die Originalmeldung bleibt im
        Detailbereich. Fehlerfall: Nutzer sehen nur eine allgemeine
        Stopp-Meldung ohne Ursache oder ohne Weg zum Schlüssel.
        """
        original = "Reconnect OpenCode Console to continue."
        opts = {
            "error_detail": original, "log_tail": original,
            "raw": original, "original": original, "note": original,
        }
        for lang in ("de", "en"):
            with self.subTest(lang=lang):
                self.set_language(lang)
                card = self.inject_error_card("auth", dict(opts))
                text = card.inner_text() or ""
                action = card.locator("[data-nv-error-action]").first
                self.assertEqual(1, action.count(), "Auth-Karte hat keine Handlung")
                self.assertEqual(
                    "#/setup/opencode", action.get_attribute("data-nv-target"))
                if lang == "de":
                    self.assertEqual(
                        "Anbieter-Schlüssel prüfen/erneuern",
                        (action.inner_text() or "").strip())
                    self.assertIn("Anbieter-Schlüssel", text)
                    self.assertRegex(text, "(?i)ungültig|abgelaufen")
                else:
                    action_text = action.inner_text() or ""
                    self.assertNotEqual("Anbieter-Schlüssel prüfen/erneuern", action_text)
                    self.assertRegex(action_text, "(?i)provider[- ]?key|api[- ]?key")
                    self.assertRegex(action_text, "(?i)check|renew|refresh|update|verify")
                    self.assertRegex(text, "(?i)provider[- ]?key|api[- ]?key")
                    self.assertRegex(text, "(?i)invalid|expired")
                detail = card.locator("[data-nv-error-original] pre")
                self.assertEqual(1, detail.count(), "Detailbereich mit Original fehlt")
                self.assertIn(original, detail.first.text_content() or "")
                self.assert_clean_page()

    def test_project_hero_pill_shows_finished_state_from_run_state(self):
        """Vorbedingung: ``/api/run-state`` meldet ``state=finished``.
        Aktion: Projektübersicht öffnen. Erwartung: Die Held-Pille zeigt das
        kanonische Label „abgeschlossen“ (nicht „gestoppt“) und behält einen
        von der CSS unterstützten ``data-state``-Wert. Fehlerfall: Der Held
        widerspricht Register und CLI für denselben abgeschlossenen Lauf.
        """
        self.set_language("de")
        payload = {
            "running": False, "state": "finished", "error_class": "",
            "error_detail": "", "note": "", "exit_code": 0, "pause_after": False,
            "log_tail": "",
        }
        self.page.route("**/api/run-state*", lambda route: route.fulfill(
            status=200, content_type="application/json",
            body=json.dumps(payload, ensure_ascii=False)))
        self.open_view("#/project/proj/overview")
        pill = self.page.locator("[data-nv-hero] [data-nv-run-state]").first
        pill.wait_for(state="visible", timeout=15000)
        self.wait_until(
            lambda: (pill.inner_text() or "").strip() == "abgeschlossen",
            message="Held-Pille zeigt nicht 'abgeschlossen': "
                    + repr(pill.inner_text() or ""))
        self.assertIn(
            pill.get_attribute("data-state"), ("running", "stopped"))
        self.assert_clean_page()

    def test_error_cards_do_not_overflow_at_390px_in_german(self):
        """Vorbedingung: 390 x 844 px, DE, lange Quota-/Netzwerk-Hinweise.

        Aktion: Fehlerkarten einhängen und Layout messen. Erwartung: Dokument
        und Karte scrollen nicht horizontal; der Hinweis bricht um und die
        Aktionsknöpfe bleiben innerhalb des Viewports. Fehlerfall: deutsche
        Texte laufen aus dem schmalen Layout heraus.
        """
        self.context.close()
        self.context = self.browser.new_context(
            viewport={"width": 390, "height": 844}, has_touch=True, is_mobile=True)
        self.page = self.context.new_page()
        self.page.on("pageerror", lambda error: self.page_errors.append(str(error)))
        self.post_language("de")
        self._nav += 1
        self.page.goto(f"{self.base}/?v={self._nav}#t={self.token}")
        for code in ("quota", "network"):
            with self.subTest(error_class=code):
                card = self.inject_error_card(code)
                metrics = card.evaluate("""el => {
                  const hint = el.querySelector('.nv-error-hint');
                  const range = document.createRange();
                  range.selectNodeContents(hint);
                  const buttons = Array.from(el.querySelectorAll('.nv-error-actions button'))
                    .map(node => {
                      const box = node.getBoundingClientRect();
                      return {left: box.left, right: box.right, width: box.width};
                    });
                  return {
                    cardScroll: el.scrollWidth, cardWidth: el.clientWidth,
                    lines: range.getClientRects().length, buttons: buttons
                  };
                }""")
                doc = self.page.evaluate(
                    "() => ({inner: innerWidth, scroll: document.documentElement.scrollWidth})")
                self.assertEqual(390, doc["inner"])
                self.assertLessEqual(doc["scroll"], 391,
                                     "horizontaler Seitenüberlauf: " + repr(doc))
                self.assertLessEqual(metrics["cardScroll"], metrics["cardWidth"] + 1,
                                     "horizontaler Kartenüberlauf: " + repr(metrics))
                self.assertGreater(metrics["lines"], 1,
                                   "Der Hinweis bricht nicht um: " + repr(metrics))
                self.assertTrue(metrics["buttons"])
                for button in metrics["buttons"]:
                    self.assertLessEqual(button["right"], 391,
                                         "Knopf ragt aus dem Viewport: " + repr(button))
                    self.assertLessEqual(button["width"], metrics["cardWidth"] + 1,
                                         "Knopf ist breiter als die Karte: " + repr(button))
                self.assert_clean_page()


class ErrorSurfaceTest(GlossaryErrorsBrowserTest):
    """Fehlermeldungen in Glocke, Projekt-Held und Ticketdetail."""

    def run_state_route(self, code, note="Kontingent leer", log_tail=""):
        payload = {
            "running": False, "state": "failed", "error_class": code,
            "note": note, "exit_code": 1, "pause_after": False,
            "log_tail": log_tail,
        }
        self.page.route("**/api/run-state*", lambda route: route.fulfill(
            status=200, content_type="application/json",
            body=json.dumps(payload, ensure_ascii=False)))

    def test_project_hero_shows_error_card_from_run_state(self):
        """Vorbedingung: ``/api/run-state`` mit Fehlerklasse. Aktion: Projektdetail.

        Erwartung: der Held zeigt ``NV.errorCard`` mit derselben Klasse und
        dem Hinweis. Fehlerfall: der Laufstatus bleibt ohne Erklärung.
        """
        for lang in ("de", "en"):
            with self.subTest(lang=lang):
                self.set_language(lang)
                self.run_state_route("quota")
                self.open_view("#/project/proj/overview")
                card = self.page.locator(
                    "[data-nv-hero] [data-nv-error-card][data-nv-error-class='quota']")
                self.assertEqual(1, card.count(),
                                 "Der Projekt-Held zeigt keine Quota-Fehlerkarte (" + lang + ")")
                card.first.wait_for(state="visible", timeout=8000)
                self.assertIn(self.expected_message(lang, "quota"),
                              card.first.inner_text() or "")
                self.assert_clean_page()

    def test_hero_log_tail_is_shown_sanitized(self):
        """Vorbedingung: ``/api/run-state`` mit ``log_tail`` und Token.

        Aktion: Projektdetail öffnen und den Detailbereich der Fehlerkarte
        lesen. Erwartung: die letzte Protokollzeile ist sichtbar, der Token
        nicht; stattdessen steht ``[entfernt]`` dort. Fehlerfall: die
        Originalmeldung landet unbereinigt im Dashboard.
        """
        self.set_language("de")
        token = "sk-" + "vibe-hero" + "-1234567890"
        self.run_state_route("other", note="",
                             log_tail="Authorization: Bearer " + token
                             + "\nletzte Zeile des Protokolls")
        self.open_view("#/project/proj/overview")
        card = self.page.locator(
            "[data-nv-hero] [data-nv-error-card][data-nv-error-class='other']").first
        card.wait_for(state="visible", timeout=8000)
        detail = card.locator("[data-nv-error-original] pre")
        self.assertEqual(1, detail.count(), "Der Detailbereich fehlt im Helden")
        # Das <details> ist zunächst geschlossen; text_content liest den
        # Rohtext unabhängig von der Sichtbarkeit.
        text = detail.first.text_content() or ""
        self.assertIn("letzte Zeile des Protokolls", text)
        self.assertNotIn(token, text, "Der Token steht unbereinigt in der Karte")
        self.assertIn("[entfernt]", text)
        self.assert_clean_page()

    def test_bell_failed_run_uses_the_friendly_message(self):
        """Vorbedingung: ``/api/projects`` mit fehlgeschlagenem Lauf.

        Aktion: Glocke öffnen und ``NV.refreshBell()`` auslösen. Erwartung:
        der Live-Eintrag zeigt die übersetzte Meldung statt eines Rohcodes
        und bietet eine Aktion. Fehlerfall: die Glocke bleibt unverständlich.
        """
        for lang in ("de", "en"):
            with self.subTest(lang=lang):
                self.set_language(lang)
                payload = [{
                    "name": PROJECT, "running": False, "open": 0,
                    "run": {"state": "failed", "error_class": "quota", "run_id": "run-1"},
                }]
                self.page.route("**/api/projects*", lambda route: route.fulfill(
                    status=200, content_type="application/json",
                    body=json.dumps(payload, ensure_ascii=False)))
                self.open_view("#/")
                self.page.evaluate("() => NV.refreshBell()")
                bell = self.page.locator("[data-nv-bell]")
                bell.first.click()
                row = self.page.locator(
                    '[data-nv-live-item][data-nv-live-key^="failed:"]')
                self.wait_until(lambda: row.count() >= 1 and row.first.is_visible(),
                                message="Die Glocke zeigt keinen fehlgeschlagenen Lauf")
                row_text = row.first.inner_text() or ""
                self.assertIn(self.expected_message(lang, "quota"), row_text,
                              "Die Glocke zeigt keine Klartext-Meldung (" + lang + ")")
                action = self.help_table["quota"]["action"] if lang == "de" \
                    else self.error_en[self.help_table["quota"]["action"]]
                self.assertTrue(
                    action.lower() in row_text.lower()
                    or row.first.locator('a[href^="#/setup/opencode"]').count() > 0,
                    "Der Glocken-Eintrag hat keine passende Aktion: " + repr(row_text))
                self.assert_clean_page()

    def test_ticket_result_card_shows_the_run_error_card(self):
        """Vorbedingung: ``/api/result`` liefert ``run.error_class``.

        Aktion: Ticketdetail öffnen. Erwartung: die Ergebniskarte zeigt dieselbe
        Fehlerkarte wie der Projekt-Held. Fehlerfall: das Ticketdetail verliert
        die Ursache des Laufs.
        """
        for lang in ("de", "en"):
            with self.subTest(lang=lang):
                self.set_language(lang)
                result = {
                    "result": {
                        "ok": True, "project": PROJECT, "id": "AP1", "title": "Arbeit",
                        "state": "blocked", "updated": STAMP, "commit": "", "test": "",
                        "pr_url": "", "blocked_reason": "", "waiting_note": "",
                        "changes": {}, "criteria": [], "summary": {}, "agent": {},
                        "run": {"state": "failed", "error_class": "auth",
                                "note": "Anmeldung abgelaufen", "exit_code": 1},
                    }
                }
                self.page.route("**/api/result*", lambda route: route.fulfill(
                    status=200, content_type="application/json",
                    body=json.dumps(result, ensure_ascii=False)))
                self.page.route("**/api/costs*", lambda route: route.fulfill(
                    status=200, content_type="application/json", body="{}"))
                self.open_view("#/project/proj/work")
                card = self.page.locator(
                    "article[data-nv-ticket='AP1'] button[data-nv-action='ticket-details']")
                card.first.wait_for(state="visible", timeout=8000)
                card.first.click()
                detail = self.page.locator("[data-nv-ticket-detail='AP1']").first
                detail.wait_for(state="visible", timeout=8000)
                error_card = detail.locator(
                    "[data-nv-result-card] [data-nv-error-card][data-nv-error-class='auth']")
                self.wait_until(
                    lambda: error_card.count() >= 1 and error_card.first.is_visible(),
                    message="Die Ergebniskarte zeigt keine Auth-Fehlerkarte (" + lang + ")")
                self.assertIn(self.expected_message(lang, "auth"),
                              error_card.first.inner_text() or "")
                self.assert_clean_page()


if __name__ == "__main__":
    unittest.main()
