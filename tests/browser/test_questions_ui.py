"""Fragen-Oberfläche: Inbox, Antworten und Glocke.

Aufruf: python3 -m unittest tests.browser.test_questions_ui -v
"""


import socket


def free_port():
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


# ===========================================================================
# Browserabnahme /: Zentrale Rückfragen (Banner, Postfach, Karte, Glocke, Poll)
# ===========================================================================

import http.client
import json
import os
import re
import secrets
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
WEB = REPO / "bin" / "vibe-web.py"

_BROWSERS = os.environ.get("PLAYWRIGHT_BROWSERS_PATH")
if not _BROWSERS:
    _DEFAULT = Path.home() / ".cache" / "ms-playwright"
    if _DEFAULT.is_dir():
        os.environ["PLAYWRIGHT_BROWSERS_PATH"] = str(_DEFAULT)

from playwright.sync_api import Error as PlaywrightError  # noqa: E402
from playwright.sync_api import sync_playwright  # noqa: E402


VIEWPORT_WIDE = 1400
VIEWPORT_H = 900
VIEWPORT_NARROW = 1280
VIEWPORT_H_NARROW = 800

PROJECTS = (
    ("alpha-projekt", "Alpha Testpaket"),
    ("beta-projekt", "Beta Testpaket"),
    ("gamma", "Gamma Testpaket"),
    ("delta", "Delta Testpaket"),
    ("epsilon", "Epsilon Testpaket"),
)

QUESTION_IDS = ("qab12cd34ef56", "q0f1e2d3c4b5a")
QUESTION_1 = {
    "id": "qab12cd34ef56",
    "project": "alpha-projekt",
    "agent": "general",
    "text": "Soll die neue Schaltfläche blau werden?",
    "options": ["Ja, blau", "Nein, grau"],
    "free_text": True,
    "created": "2026-11-22T09:00:00Z",
}
QUESTION_2 = {
    "id": "q0f1e2d3c4b5a",
    "project": "alpha-projekt",
    "agent": "general",
    "text": "Wie soll die Begrüßung lauten?",
    "options": [],
    "free_text": True,
    "created": "2026-11-22T10:00:00Z",
}
QUESTION_NEW_TEXT = "Soll der Hintergrund beim Wechsel grau bleiben?"


class _FakeOpenCodeHandler(BaseHTTPRequestHandler):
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


class F34QuestionsTest(unittest.TestCase):
    """Dashboard mit zwei vorbereiteten offenen Fragen, Browser, Attrappe."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        cls.root = Path(cls.tmp.name)
        for name, feeder in PROJECTS:
            folder = cls.root / name
            (folder / ".vibe").mkdir(parents=True)
            (folder / ".vibe" / "project.env").write_text(
                "TYPE=generic\n", encoding="utf-8")
            (folder / "FEEDBACK.md").write_text("# FEEDBACK\n", encoding="utf-8")
            (folder / "TICKETS.md").write_text(
                "# TICKETS — Test\n\n- [ ] " + feeder +
                "\n  Beschreibung: Offenes Paket\n", encoding="utf-8")
        toolchain = cls.root / "_install"
        for typ in ("generic", "web"):
            template = toolchain / "templates" / typ
            (template / ".vibe").mkdir(parents=True)
            (template / ".vibe" / "project.env").write_text(
                "TYPE=" + typ + "\n", encoding="utf-8")
            (template / "AGENTS.md").write_text("# AGENTS\n", encoding="utf-8")
        (toolchain / "templates" / "common").mkdir()
        (cls.root / "home" / ".config" / "opencode" / "agents").mkdir(
            parents=True, exist_ok=True)
        (cls.root / "tmp").mkdir(parents=True, exist_ok=True)
        cls.state_dir = cls.root / "_state"
        cls.state_dir.mkdir(parents=True)
        cls.tmux_dir = cls.root / "tmux"
        cls.tmux_dir.mkdir(parents=True)
        cls.log_dir = cls.root / "_logs"
        cls.log_dir.mkdir(parents=True)
        (cls.log_dir / "questions").mkdir(parents=True, exist_ok=True)
        for question in (QUESTION_1, QUESTION_2):
            (cls.log_dir / "questions" / (question["id"] + ".json")).write_text(
                json.dumps(question, ensure_ascii=False, indent=1) + "\n",
                encoding="utf-8")
        password = cls.log_dir / "opencode.password"
        password.write_text("geheim-F34-wp1", encoding="utf-8")
        password.chmod(0o600)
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
            "VIBE_INSTALL": str(toolchain),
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
        self.questions_dir = self.log_dir / "questions"
        self.questions_dir.mkdir(parents=True, exist_ok=True)
        for path in self.questions_dir.glob("*"):
            path.unlink()
        for question in (QUESTION_1, QUESTION_2):
            (self.questions_dir / (question["id"] + ".json")).write_text(
                json.dumps(question, ensure_ascii=False, indent=1) + "\n",
                encoding="utf-8")
        self.post_language("en")
        self.page_errors = []
        self.context = self.browser.new_context(
            viewport={"width": VIEWPORT_WIDE, "height": VIEWPORT_H})
        self.page = self.context.new_page()
        self.page.on("pageerror",
                     lambda error: self.page_errors.append(str(error)))

    def tearDown(self):
        self.page.close()
        self.context.close()

    # ---------- Helfer ----------

    def wait_until(self, predicate, timeout=20, message="Bedingung nicht erfüllt"):
        deadline = time.time() + timeout
        while time.time() < deadline:
            if predicate():
                return
            self.page.wait_for_timeout(100)
        self.fail(message)

    def post_language(self, lang):
        body = json.dumps({"language": lang}).encode("utf-8")
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        try:
            conn.request("POST", "/api/language", body=body, headers={
                "Host": f"127.0.0.1:{self.port}", "X-Token": self.token,
                "Content-Type": "application/json"})
            conn.getresponse().read()
        finally:
            conn.close()

    def boot(self):
        self.page.goto(self.base + "/#t=" + self.token)
        self.page.locator("main#nv-main[data-nv-view='home']").wait_for(
            state="visible", timeout=25000)

    def boot_after_reload(self):
        self.page.locator("main#nv-main[data-nv-view='home']").wait_for(
            state="visible", timeout=25000)

    def _bell_panel_is_open(self):
        panel = self.page.locator("[data-nv-bell-panel]")
        if panel.count() == 0:
            return False
        return panel.is_visible() and panel.get_attribute("hidden") is None

    def ensure_bell_open(self, deadline_seconds=20):
        """Glocke vor jedem Zugriff öffnen und offen halten.

        ``render()`` ruft ``closeBellPanel()``; ein später Render kann das
        Panel daher zwischen zwei Messungen wieder schließen (im Sammellauf
        beobachtet). Deshalb wird der Zustand vor jedem Zugriff geprüft und bei
        Bedarf erneut geklickt.
        """
        bell = self.page.locator("[data-nv-bell]")
        panel = self.page.locator("[data-nv-bell-panel]")
        deadline = time.time() + deadline_seconds
        while time.time() < deadline:
            if self._bell_panel_is_open():
                return panel
            try:
                bell.wait_for(state="visible", timeout=10000)
                bell.first.click()
                panel.wait_for(state="visible", timeout=3000)
            except PlaywrightError:
                continue
        self.fail("Die Glocke ließ sich nicht zuverlässig öffnen")

    def ensure_bell_entry_visible(self, entry, deadline_seconds=20):
        """Glocken-Eintrag sichtbar machen, auch wenn ein Render das Panel schließt."""
        deadline = time.time() + deadline_seconds
        while time.time() < deadline:
            self.ensure_bell_open()
            try:
                if entry.count() >= 1 and entry.first.is_visible():
                    return
            except PlaywrightError:
                pass
            self.page.wait_for_timeout(100)
        self.fail("Der Glocken-Eintrag wurde nicht sichtbar")

    def open_bell(self):
        return self.ensure_bell_open()

    def banner(self):
        return self.page.locator("div.nv-question-banner[data-nv-question-banner]")

    def header_questions_button(self):
        return self.page.locator("button[data-nv-questions-button]")

    def questions_count(self):
        return self.page.locator("span[data-nv-questions-count]")

    def question_cards(self):
        return self.page.locator(
            "article[data-nv-question][data-nv-question-id]")

    def inbox(self):
        return self.page.locator("section[data-nv-question-inbox]")

    def open_inbox_from_banner(self):
        banner = self.banner()
        banner.wait_for(state="visible", timeout=20000)
        self.page.locator("button[data-nv-question-banner-open]").first.click()
        inbox = self.inbox()
        inbox.wait_for(state="visible", timeout=20000)
        return banner, inbox

    def answer_files(self):
        folder = self.questions_dir
        return sorted(folder.glob("*.answer.json"))

    def assert_no_page_errors(self):
        self.assertEqual(
            [], self.page_errors, "Die Oberfläche erzeugte JavaScript-Fehler")

    INPUT_STYLE_PROPERTIES = (
        "border-top-color", "border-top-width", "border-radius",
        "background-color", "padding-top", "padding-right",
        "padding-bottom", "padding-left", "font-size", "font-family")

    def assert_shares_nova_input_style(self, locator, label):
        """Vergleicht ein Eingabefeld mit dem gemeinsamen ``.nv-card``-Stil.

        Die Referenz ist ein frisch eingefügtes Textfeld in einem
        ``.nv-card`` derselben Seite, damit die geerbte Schrift vergleichbar
        bleibt. Die Breite ist bewusst nicht Teil des Vergleichs.
        """
        locator.first.wait_for(state="visible", timeout=20000)
        styles = locator.first.evaluate(
            """(node, properties) => {
              const card = document.createElement('div');
              card.className = 'nv-card';
              card.style.cssText = 'position:fixed;left:-10000px;top:0;';
              const reference = document.createElement('input');
              reference.type = 'text';
              card.appendChild(reference);
              document.body.appendChild(card);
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
            }""", list(self.INPUT_STYLE_PROPERTIES))
        for prop in self.INPUT_STYLE_PROPERTIES:
            with self.subTest(input=label, property=prop):
                self.assertEqual(
                    styles["reference"][prop], styles["target"][prop],
                    f"{label} folgt nicht dem gemeinsamen Nova-Eingabestil "
                    f"({prop}): {styles['target'][prop]!r} statt "
                    f"{styles['reference'][prop]!r}")

    # ---------- Fälle ----------

    def test_question_banner_and_header_counter_show_two_open_questions(self):
        """Vorbedingung: zwei offene Fragen im Laufzeitordner.
        Aktion: Startseite lesen.
        Erwartung: Banner sichtbar mit Anzahl und Text der neuesten Frage, Knopf
        ``[data-nv-question-banner-open]``; Kopfzeilen-Knopf mit Zähler = 2 und
        Hervorhebung.
        """
        self.boot()
        banner = self.banner()
        banner.wait_for(state="visible", timeout=20000)
        self.assertEqual(1, banner.count(), "Das Banner fehlt")
        banner_text = (banner.inner_text() or "")
        self.assertIn(
            QUESTION_2["text"], banner_text,
            "Das Banner zeigt nicht den Text der neuesten Frage: "
            + repr(banner_text))
        self.assertTrue(
            self.page.locator("button[data-nv-question-banner-open]").first.is_visible(),
            "Der Banner-Knopf [data-nv-question-banner-open] fehlt")

        questions_button = self.header_questions_button()
        questions_button.wait_for(state="visible", timeout=10000)
        self.assertTrue(questions_button.first.is_visible(), "Der Kopfzahlen-Knopf fehlt")
        count = self.questions_count()
        count.wait_for(state="visible", timeout=10000)
        self.assertEqual(
            "2", (count.inner_text() or "").strip(),
            "Der Kopfzähler muss bei zwei offenen Fragen „2“ zeigen")
        self.assertIn(
            "is-active", questions_button.first.get_attribute("class") or "",
            "Der Kopfzahlen-Knopf ist nicht hervorgehoben (is-active)")
        self.assertIn(
            "2", questions_button.first.get_attribute("aria-label") or "",
            "Der Kopfzahlen-Knopf trägt nicht die Anzahl im aria-label")
        self.assert_no_page_errors()

    def test_new_question_created_during_runtime_is_picked_up_by_poll(self):
        """Vorbedingung: zwei offene Fragen. Aktion: Datei nach dem Boot anlegen.
        Erwartung: Banner/Zähler aktualisieren sich per Poll, Glocke erhält einen
        Eintrag (max. 8 s Warten).
        """
        self.boot()
        new_qid = "q" + secrets.token_hex(6)
        record = {
            "id": new_qid,
            "project": "alpha-projekt",
            "agent": "general",
            "text": QUESTION_NEW_TEXT,
            "options": ["Ja", "Nein"],
            "free_text": True,
            "created": "2026-11-22T11:00:00Z",
        }
        (self.questions_dir / (new_qid + ".json")).write_text(
            json.dumps(record, ensure_ascii=False, indent=1) + "\n",
            encoding="utf-8")

        live_key = self.page.locator(
            f'div[data-nv-live-item][data-nv-live-key="question:{new_qid}"]')
        self.wait_until(
            lambda: live_key.count() >= 1,
            timeout=8,
            message="Eine neue Frage während der Laufzeit löste keinen "
                    "Glocke-Eintrag aus")

        count_text = ""
        deadline = time.time() + 8
        while time.time() < deadline:
            count_text = self.questions_count().inner_text() or ""
            if "3" in count_text:
                break
            self.page.wait_for_timeout(250)
        self.assertIn(
            "3", count_text,
            "Der Kopfzähler hat sich nach der neuen Frage nicht auf 3 aktualisiert: "
            + repr(count_text))
        self.assert_no_page_errors()

    def test_question_inbox_opens_from_banner_and_shows_both_cards(self):
        """Vorbedingung: zwei offene Fragen.
        Aktion: Banner-Knopf klicken.
        Erwartung: Postfach ``section[data-nv-question-inbox]`` mit beiden Karten
        ``article[data-nv-question][data-nv-question-id]``.
        """
        self.boot()
        banner, inbox = self.open_inbox_from_banner()
        cards = self.question_cards()
        self.wait_until(
            lambda: cards.count() == 2,
            timeout=20,
            message="Das Postfach zeigt nicht beide offenen Fragen")
        for qid in QUESTION_IDS:
            card = self.page.locator(
                f"article[data-nv-question][data-nv-question-id='{qid}']")
            self.assertEqual(
                1, card.count(),
                f"Im Postfach fehlt die Karte {qid}")
            self.assertTrue(
                card.first.is_visible(),
                f"Die Karte {qid} ist im Postfach nicht sichtbar")
        self.assertTrue(banner.first.is_visible(), "Das Banner ist nicht sichtbar")
        self.assert_no_page_errors()

    def test_question_text_link_navigates_to_agents_without_answering(self):
        """Vorbedingung: offene Frage mit internem Markdown-Link im Text.
        Aktion: Postfach öffnen und den Link ``#/agents`` in der Karte
        anklicken.
        Erwartung: die Karte trägt einen sichtbaren Anker mit dem
        Linktext; der Klick öffnet die Agentenansicht, beantwortet die
        Frage nicht (keine Antwortdatei) und entfernt die Karte nicht.
        """
        qid = QUESTION_1["id"]
        record = dict(QUESTION_1)
        record["text"] = (
            "TESTER fehlt: Der unabhängige Test-Agent ist nicht "
            "konfiguriert. Siehe [Agents & Teams](#/agents) und danach "
            "erneut prüfen."
        )
        (self.questions_dir / (qid + ".json")).write_text(
            json.dumps(record, ensure_ascii=False, indent=1) + "\n",
            encoding="utf-8")

        self.boot()
        self.open_inbox_from_banner()
        card = self.page.locator(
            f"article[data-nv-question][data-nv-question-id='{qid}']")
        card.wait_for(state="visible", timeout=20000)
        link = card.locator("a[href='#/agents']")
        link.wait_for(state="visible", timeout=20000)
        self.assertEqual(1, link.count(), "Der Agenten-Link in der Karte fehlt")
        self.assertEqual(
            "Agents & Teams", (link.first.inner_text() or "").strip())
        self.assertIsNotNone(
            link.first.get_attribute("data-nv-question-link"),
            "Der Link trägt kein data-nv-question-link")

        link.first.click()
        self.page.locator(
            "main#nv-main[data-nv-view='agents']").wait_for(
            state="visible", timeout=25000)
        self.assertIn("#/agents", self.page.evaluate("() => location.hash"))
        self.assertFalse(
            (self.questions_dir / (qid + ".answer.json")).exists(),
            "Der Link-Klick hat die Frage beantwortet")
        self.assertGreaterEqual(
            card.count(), 1,
            "Der Link-Klick hat die Fragenkarte entfernt")
        self.assert_no_page_errors()


class F34QuestionInboxAnswerTest(F34QuestionsTest):
    def test_option_answer_writes_answer_file_removes_card_and_recounts(self):
        """Vorbedingung: Postfach offen, Frage 1 hat Optionen.
        Aktion: Option ``button[data-nv-answer="1"]`` anklicken.
        Erwartung: ``questions/<id>.answer.json`` mit passender Antwort; Karte
        lokal entfernt ohne Voll-Neurender; Zähler sinkt auf 1.
        """
        self.boot()
        banner, inbox = self.open_inbox_from_banner()
        card = self.page.locator(
            "article[data-nv-question][data-nv-question-id='qab12cd34ef56']")
        card.wait_for(state="visible", timeout=20000)
        option = card.locator("button[data-nv-answer='1']")
        option.wait_for(state="visible", timeout=10000)

        scroll_before = self.page.evaluate("() => window.scrollY")
        answer_path = self.questions_dir / "qab12cd34ef56.answer.json"
        option.first.click()

        self.wait_until(
            lambda: answer_path.exists(),
            timeout=15,
            message="Beantwortete Rückfrage schreibt keine questions/<id>.answer.json")
        answer = json.loads(answer_path.read_text(encoding="utf-8"))
        self.assertEqual(0, answer.get("option"), "Die Antwort nutzt nicht die erste Option")
        self.assertEqual("Ja, blau", answer.get("option_text"), "Die Antwort nutzt nicht den Text der ersten Option")
        self.assertEqual("web", answer.get("by"), "Die Antwortquelle ist nicht web")

        self.wait_until(
            lambda: self.page.locator(
                "article[data-nv-question][data-nv-question-id='qab12cd34ef56']").count() == 0,
            timeout=15,
            message="Die beantwortete Karte wird nicht lokal entfernt")
        self.assertEqual(
            "", self.page.evaluate("() => location.hash"),
            "Eine Antwort löst eine Navigation (Voll-Neurender) aus")
        self.assertEqual(
            scroll_before, self.page.evaluate("() => window.scrollY"),
            "Eine Antwort löst eine Scroll-Position-Änderung (Voll-Neurender) aus")

        count = self.questions_count()
        self.wait_until(
            lambda: (count.inner_text() or "").strip() == "1",
            timeout=15,
            message="Der Kopfzähler sinkt nach der Antwort nicht auf 1")
        self.assertTrue(banner.first.is_visible(), "Das Banner darf nach einer Antwort nicht verschwinden")
        self.assert_no_page_errors()

    def test_free_text_answer_writes_answer_and_clears_banner(self):
        """Vorbedingung: Postfach offen, zwei offene Fragen (Frage 2 nur Freitext).
        Aktion: Frage 2 per ``input[data-nv-answer-field]`` +
        ``button[data-nv-answer-send]`` beantworten, dann die verbleibende
        Frage 1 per Option.
        Erwartung: Antwort wird geschrieben, Karte lokal entfernt, Zähler geht
        auf 1; nach der letzten Antwort verschwinden Banner und Zähler (Knopf
        bleibt, Zähler hidden/0).
        """
        self.boot()
        banner, inbox = self.open_inbox_from_banner()
        card = self.page.locator(
            "article[data-nv-question][data-nv-question-id='q0f1e2d3c4b5a']")
        card.wait_for(state="visible", timeout=20000)
        field = card.locator("input[data-nv-answer-field]")
        field.wait_for(state="visible", timeout=10000)
        send = card.locator("button[data-nv-answer-send]")
        send.wait_for(state="visible", timeout=10000)

        field.fill("Herzlich willkommen")
        send.first.click()
        answer_path = self.questions_dir / "q0f1e2d3c4b5a.answer.json"
        self.wait_until(
            lambda: answer_path.exists(),
            timeout=15,
            message="Freitext-Antwort schreibt keine questions/<id>.answer.json")
        answer = json.loads(answer_path.read_text(encoding="utf-8"))
        self.assertIsNone(answer.get("option"), "Freitext-Antwort darf keine Option haben")
        self.assertEqual("Herzlich willkommen", answer.get("text"),
                         "Freitext-Antwort weicht vom eingegebenen Text ab")

        self.wait_until(
            lambda: self.page.locator(
                "article[data-nv-question][data-nv-question-id='q0f1e2d3c4b5a']").count() == 0,
            timeout=15,
            message="Freitext-Antwort entfernt die Karte nicht")
        # Es ist noch die erste Frage offen: erst nach ihrer Antwort dürfen
        # Banner und Zähler verschwinden.
        count = self.questions_count()
        self.wait_until(
            lambda: (count.inner_text() or "").strip() == "1",
            timeout=15,
            message="Der Kopfzähler sinkt nach der Freitext-Antwort nicht auf 1")
        remaining = self.page.locator(
            "article[data-nv-question][data-nv-question-id='qab12cd34ef56']")
        remaining.wait_for(state="visible", timeout=20000)
        remaining.locator("button[data-nv-answer='1']").first.click()
        second_answer = self.questions_dir / "qab12cd34ef56.answer.json"
        self.wait_until(
            lambda: second_answer.exists(),
            timeout=15,
            message="Die Antwort auf die letzte offene Frage wurde nicht geschrieben")
        self.wait_until(
            lambda: remaining.count() == 0,
            timeout=15,
            message="Die letzte beantwortete Karte bleibt im Postfach")
        self.wait_until(
            lambda: not self.banner().first.is_visible(),
            timeout=15,
            message="Das Banner bleibt nach der letzten Antwort sichtbar")
        self.wait_until(
            lambda: self.questions_count().get_attribute("hidden") is not None,
            timeout=15,
            message="Der Kopfzähler blendet nach der letzten Antwort nicht aus")
        self.assertTrue(
            self.page.locator("button[data-nv-questions-button]").first.is_visible(),
            "Der Kopfzahlen-Knopf muss nach Antworten bestehen bleiben")
        self.assert_no_page_errors()

    def test_free_text_answer_field_uses_the_shared_nova_input_style(self):
        """GH-275: Das Freitext-Antwortfeld folgt dem gemeinsamen Nova-Stil.

        Vorbedingung: Postfach offen, Frage 2 hat nur ein Freitextfeld.
        Aktion: ``input[data-nv-answer-field]`` gegen ein
        ``.nv-card``-Referenzfeld derselben Seite messen (Rand, Radius,
        Hintergrund, Innenabstand, Schrift).
        Erwartung: alle Werte stimmen überein; die Breite ist nicht Teil des
        Vertrags.
        """
        self.boot()
        self.open_inbox_from_banner()
        card = self.page.locator(
            "article[data-nv-question][data-nv-question-id='q0f1e2d3c4b5a']")
        card.wait_for(state="visible", timeout=20000)
        field = card.locator("input[data-nv-answer-field]")
        field.wait_for(state="visible", timeout=10000)
        self.assert_shares_nova_input_style(
            field, "input[data-nv-answer-field]")
        self.assert_no_page_errors()

    def test_run_origin_question_in_inbox_shows_target_note_and_output_link(self):
        """Vorbedingung: eine offene Frage mit ``origin="run"`` und eine
        gewöhnliche Frage im Postfach.

        Aktion: Postfach öffnen und die Lauf-Karte vor der Antwort prüfen.

        Erwartung: Die Lauf-Karte trägt
        ``data-nv-question-origin="run"``, zeigt Abzeichen „Agent im Lauf“,
        Hinweis „Deine Antwort geht an den wartenden Lauf-Agenten, nicht an
        den Chat. Fortschritt und Ergebnis erscheinen im Laufprotokoll.“ und
        ``a[data-nv-question-output-link]`` mit „Laufprotokoll öffnen“ auf
        ``#/project/alpha-projekt/output``. Die gewöhnliche Karte zeigt keine
        Lauf-Markierung; keine Antwortdatei entsteht.
        """
        qid = QUESTION_1["id"]
        record = dict(QUESTION_1, origin="run")
        (self.questions_dir / (qid + ".json")).write_text(
            json.dumps(record, ensure_ascii=False, indent=1) + "\n",
            encoding="utf-8")
        self.post_language("de")

        self.boot()
        self.open_inbox_from_banner()

        card = self.page.locator(
            f"article[data-nv-question][data-nv-question-id='{qid}']")
        card.wait_for(state="visible", timeout=20000)
        self.assertEqual("run", card.get_attribute("data-nv-question-origin"))
        badge = card.locator("[data-nv-question-origin-badge]")
        badge.wait_for(state="visible", timeout=20000)
        self.assertIn(
            "Agent im Lauf", (badge.first.inner_text() or "").strip(),
            "Das Lauf-Abzeichen im Postfach fehlt oder ist falsch beschriftet")
        note = card.locator("[data-nv-question-target-note]")
        note.wait_for(state="visible", timeout=20000)
        self.assertIn(
            "Deine Antwort geht an den wartenden Lauf-Agenten, nicht an den "
            "Chat. Fortschritt und Ergebnis erscheinen im Laufprotokoll.",
            (note.first.inner_text() or "").strip(),
            "Der Hinweis auf den wartenden Lauf-Agenten fehlt im Postfach")
        link = card.locator(
            "a[data-nv-question-output-link]"
            "[href='#/project/alpha-projekt/output']")
        link.wait_for(state="visible", timeout=20000)
        self.assertIn(
            "Laufprotokoll öffnen", (link.first.inner_text() or "").strip(),
            "Der Laufprotokoll-Link im Postfach ist falsch beschriftet")

        plain = self.page.locator(
            "article[data-nv-question]"
            f"[data-nv-question-id='{QUESTION_2['id']}']")
        plain.wait_for(state="visible", timeout=20000)
        self.assertIsNone(
            plain.get_attribute("data-nv-question-origin"),
            "Eine gewöhnliche Frage im Postfach ist als Lauf-Frage markiert")
        self.assertEqual(
            0, plain.locator("[data-nv-question-origin-badge]").count())
        self.assertEqual(
            0, plain.locator("[data-nv-question-target-note]").count())
        self.assertEqual(
            0, plain.locator("[data-nv-question-output-link]").count())
        self.assertFalse(
            (self.questions_dir / (qid + ".answer.json")).exists(),
            "Die Lauf-Markierung im Postfach hat die Frage bereits beantwortet")
        self.assert_no_page_errors()


class F34QuestionBellTest(F34QuestionsTest):
    def test_bell_live_item_links_to_postbox_and_dismissible(self):
        """Vorbedingung: zwei offene Fragen.
        Aktion: Glocken-Live-Eintrag öffnen und einzeln ausblenden.
        Erwartung: ``div[data-nv-live-item][data-nv-live-key="question:<id>"]``
        mit ``button[data-nv-live-question-open]``; Einzel-Schließen über
        ``button[data-nv-live-dismiss]`` entfernt nur die Glocken-Zeile; Banner
        und Kopfzähler bleiben.
        """
        self.boot()
        self.open_bell()
        live = self.page.locator(
            'div[data-nv-live-item][data-nv-live-key="question:qab12cd34ef56"]')
        live.wait_for(state="visible", timeout=20000)
        open_button = live.locator("button[data-nv-live-question-open]")
        open_button.wait_for(state="visible", timeout=10000)
        open_button.first.click()
        inbox = self.inbox()
        inbox.wait_for(state="visible", timeout=20000)

        # Das Öffnen des Postfachs schließt die Glocke und legt den Scrim über
        # die Kopfzeile. Erst das Kontext-Panel schließen, dann die Glocke
        # erneut öffnen, damit die einzelne Zeile wieder bedienbar ist.
        self.page.locator("[data-nv-context-close]").first.click()
        self.wait_until(
            lambda: self.page.locator("[data-nv-context-scrim]").evaluate(
                "node => node.hidden") is True,
            timeout=10,
            message="Das Kontext-Panel des Postfachs bleibt nach dem Schließen offen")
        self.open_bell()
        live.wait_for(state="visible", timeout=20000)
        dismiss = live.locator("button[data-nv-live-dismiss]")
        dismiss.wait_for(state="visible", timeout=10000)
        dismiss.first.click()
        self.wait_until(
            lambda: live.count() == 0,
            timeout=10,
            message="Einzelnes Ausblenden entfernt nicht nur die Glocken-Zeile")

        self.wait_until(
            lambda: self.banner().first.is_visible(),
            timeout=10,
            message="Das Banner darf durch das Glocken-Ausblenden nicht verschwinden")
        self.wait_until(
            lambda: (self.questions_count().inner_text() or "").strip() == "2",
            timeout=10,
            message="Der Kopfzähler darf durch das Glocken-Ausblenden nicht "
                    "zurückgehen")
        self.assert_no_page_errors()

    def test_stored_bell_entry_for_new_question_opens_postbox(self):
        """Vorbedingung: erster Fragen-Sync abgeschlossen (Kopfzähler/Banner
        zeigen die beiden Fixture-Fragen), danach erscheint eine neue
        Rückfrage (Runtime-Poll).
        Aktion: Glocken öffnen, gespeicherten Eintrag prüfen, „Öffnen“ klicken.
        Erwartung: gespeicherter Eintrag (kind question, „Neue Rückfrage: …“)
        ohne toten Link ``a[href='#/questions']``, sondern mit Knopf
        ``button.nv-bell-link[data-nv-notification-open]`` (sichtbarer Text
        „Öffnen“); Klick öffnet das Fragen-Postfach
        (``aside[data-nv-context] section[data-nv-question-inbox]``) und zeigt
        die Karte der offenen Frage.
        """
        self.boot()
        self.open_bell()
        # Vorbedingung: der erste Fragen-Sync (loadQuestions beim Boot) ist
        # abgeschlossen, bevor die neue Laufzeit-Frage angelegt wird — sonst
        # würde der erste Sync die Datei als „bereits gesehen“ behandeln und
        # bewusst keine Benachrichtigung erzeugen (kein Spam beim Start-Sync).
        questions_count = self.questions_count()
        questions_count.wait_for(state="visible", timeout=20000)
        self.wait_until(
            lambda: (questions_count.inner_text() or "").strip() == "2",
            timeout=20,
            message="Der erste Fragen-Sync hat die beiden Fixture-Fragen nicht "
                    "gedeutet (Kopfzähler != 2)")
        self.wait_until(
            lambda: self.banner().first.is_visible(),
            timeout=20,
            message="Das Banner zu den beiden offenen Fragen ist nach dem ersten "
                    "Sync nicht sichtbar")
        new_qid = "q" + secrets.token_hex(6)
        record = {
            "id": new_qid,
            "project": "alpha-projekt",
            "agent": "general",
            "text": QUESTION_NEW_TEXT,
            "options": ["Ja", "Nein"],
            "free_text": True,
            "created": "2026-11-22T11:00:00Z",
        }
        (self.questions_dir / (new_qid + ".json")).write_text(
            json.dumps(record, ensure_ascii=False, indent=1) + "\n",
            encoding="utf-8")
        new_entry = self.page.locator(
            "div[data-nv-notification][data-nv-notification-id]"
        ).filter(has_text=QUESTION_NEW_TEXT)
        self.wait_until(
            lambda: new_entry.count() >= 1,
            timeout=15,
            message="Nach Erscheinen der neuen Rückfrage liegt kein gespeicherter "
                    "Glocken-Eintrag mit der Frage vor")
        entry = new_entry.first
        # Ein später Render kann das Glocken-Panel schließen; vor Text- und
        # Sichtbarkeitsprüfungen daher erneut öffnen (Sammellauf-Rennen).
        self.ensure_bell_entry_visible(new_entry)
        text = entry.inner_text() or ""
        self.assertRegex(
            text, re.compile(r"(?i)neue rückfrage|new question"),
            "Der gespeicherte Glocken-Eintrag trägt nicht den „Neue Rückfrage“-Text: "
            + repr(text))
        self.assertIn(QUESTION_NEW_TEXT, text, "Der gespeicherte Glocken-Eintrag "
                         "zeigt nicht den Frage-Text: " + repr(text))
        kinds = self.page.evaluate(
            "() => (JSON.parse(localStorage.getItem('nv-notifications') || '[]')"
            ".map(entry => entry.kind))")
        self.assertIn("question", kinds, "Der gespeicherte Glocken-Eintrag hat "
                     "nicht kind=question: " + repr(kinds))
        self.assertEqual(
            0, entry.locator("a").count(),
            "Der gespeicherte Glocken-Eintrag nutzt noch den toten Link "
            "a[href='#/questions']: " + repr(kinds))
        open_button = entry.locator(
            "button.nv-bell-link[data-nv-notification-open]")
        self.assertEqual(1, open_button.count(),
                         "Der gespeicherte Glocken-Eintrag hat keinen Knopf "
                         "button.nv-bell-link[data-nv-notification-open]")
        self.ensure_bell_entry_visible(new_entry)
        self.assertTrue(open_button.first.is_visible(),
                        "Der ‚Öffnen‘-Knopf des gespeicherten Glocken-Eintrags "
                        "ist nicht sichtbar")
        self.assertRegex(
            open_button.first.inner_text() or "",
            re.compile(r"(?i)öffnen|open"),
            "Der ‚Öffnen‘-Knopf …: " + repr(open_button.first.inner_text()))
        self.ensure_bell_entry_visible(new_entry)
        open_button.first.click()
        inbox = self.page.locator(
            "aside[data-nv-context] section[data-nv-question-inbox]")
        inbox.wait_for(state="visible", timeout=20000)
        card = self.page.locator(
            f"article[data-nv-question][data-nv-question-id='{new_qid}']")
        card.wait_for(state="visible", timeout=20000)
        self.assertTrue(card.first.is_visible(),
                        "Die Karte der offenen Frage ist nach dem Glocken-Klick "
                        "nicht sichtbar")
        self.assert_no_page_errors()


class F34QuestionsStalePollRaceTest(F34QuestionsTest):
    """GH-425: verspätete Antworten des 5-s-Fragen-Polls.

    Eine alte GET-Antwort auf ``/api/questions`` darf lokal beantwortete
    Fragen nicht wieder in Kopfzähler, Banner, Glocke oder Postfach bringen.
    """

    def hold_question_gets(self):
        held = []

        def handler(route):
            try:
                if route.request.method == "GET":
                    # Ohne continue_/fulfill bleibt der Request geparkt, bis
                    # der Test den Antwortstand freigibt.
                    held.append(route)
                else:
                    route.continue_()
            except PlaywrightError:
                pass

        self.page.route("**/api/questions", handler)
        return held

    def release_held_question_gets(self, held):
        for route in held:
            try:
                route.abort()
            except PlaywrightError:
                pass
        try:
            self.page.unroute("**/api/questions")
        except PlaywrightError:
            pass

    def _wait_first_sync(self):
        count = self.questions_count()
        self.wait_until(
            lambda: (count.inner_text() or "").strip() == "2"
            and self.page.evaluate(
                "() => window.questionsState && "
                "window.questionsState.loading === false && "
                "window.questionsState.list.length === 2"),
            timeout=20,
            message="Der erste Fragen-Sync hat die zwei Fixture-Fragen nicht "
                    "geladen")
        self.banner().first.wait_for(state="visible", timeout=20000)

    def test_stale_question_poll_does_not_restore_answered_question_in_inbox(self):
        """Vorbedingung: zwei offene Fragen, ein später GET /api/questions wird
        geparkt, Frage 1 im Postfach beantwortet.
        Aktion: die geparkte alte Antwort mit beiden Fragen freigeben.
        Erwartung: Kopfzähler bleibt 1, NV.questions.list nur Frage 2, Banner
        zeigt Frage 2 mit Zähler 1, Glocke führt nur Frage 2, ein neu geöffnetes
        Postfach zeigt genau eine Karte (Frage 2).
        """
        self.boot()
        self._wait_first_sync()
        held = self.hold_question_gets()
        try:
            self.page.evaluate(
                "() => { window.NV.questions.refresh(); return true; }")
            self.wait_until(
                lambda: len(held) >= 1 and self.page.evaluate(
                    "() => window.questionsState.loading === true"),
                timeout=10,
                message="Der verzögerte GET /api/questions wurde nicht geparkt")

            self.open_inbox_from_banner()
            card = self.page.locator(
                "article[data-nv-question][data-nv-question-id='qab12cd34ef56']")
            card.wait_for(state="visible", timeout=20000)
            card.locator("button[data-nv-answer='1']").first.click()
            answer_path = self.questions_dir / "qab12cd34ef56.answer.json"
            self.wait_until(
                lambda: answer_path.exists(), timeout=15,
                message="Die Antwort auf Frage 1 wurde nicht geschrieben")
            self.wait_until(
                lambda: self.page.locator(
                    "article[data-nv-question][data-nv-question-id='qab12cd34ef56']"
                ).count() == 0
                and self.page.evaluate(
                    "() => window.questionsState.list.length === 1"),
                timeout=15,
                message="Die beantwortete Karte bzw. Liste wurde nicht lokal "
                        "entfernt")

            held[0].fulfill(
                status=200, content_type="application/json",
                body=json.dumps(
                    {"ok": True, "questions": [QUESTION_1, QUESTION_2]},
                    ensure_ascii=False))
            self.wait_until(
                lambda: self.page.evaluate(
                    "() => window.questionsState.loading === false"),
                timeout=10,
                message="Die geparkte GET-Antwort wurde nicht verarbeitet")
            self.page.wait_for_timeout(400)

            count_text = (self.questions_count().inner_text() or "").strip()
            self.assertEqual(
                "1", count_text,
                "Der Kopfzähler ist durch die verspätete Poll-Antwort auf die "
                "beantwortete Frage zurückgefallen")
            open_ids = self.page.evaluate(
                "() => window.NV.questions.list().map(q => String(q.id))")
            self.assertEqual(
                ["q0f1e2d3c4b5a"], open_ids,
                "Die verspätete Poll-Antwort hat die beantwortete Frage wieder "
                "in die offene Liste gebracht")
            banner = self.banner()
            self.assertTrue(banner.first.is_visible(), "Das Banner ist verschwunden")
            banner_count = banner.locator(
                ".nv-question-banner-count").first.inner_text() or ""
            self.assertTrue(
                banner_count.startswith("1 "),
                "Das Banner zeigt nach der verspäteten Antwort nicht 1 offene "
                "Frage: " + repr(banner_count))
            banner_text = banner.inner_text() or ""
            self.assertIn(QUESTION_2["text"], banner_text,
                          "Das Banner zeigt nicht die verbleibende Frage 2")
            self.assertNotIn(QUESTION_1["text"], banner_text,
                             "Das Banner zeigt wieder die beantwortete Frage 1")

            live_q1 = self.page.locator(
                'div[data-nv-live-item]'
                '[data-nv-live-key="question:qab12cd34ef56"]')
            live_q2 = self.page.locator(
                'div[data-nv-live-item]'
                '[data-nv-live-key="question:q0f1e2d3c4b5a"]')
            self.assertEqual(
                0, live_q1.count(),
                "Die Glocke zeigt die beantwortete Frage 1 nach der "
                "verspäteten Poll-Antwort wieder an")
            self.assertEqual(
                1, live_q2.count(),
                "Die Glocke zeigt die verbleibende Frage 2 nicht mehr an")

            self.page.evaluate(
                "() => { window.NV.questions.openInbox(); return true; }")
            cards = self.question_cards()
            self.wait_until(
                lambda: cards.count() == 1, timeout=10,
                message="Das neu geöffnete Postfach zeigt nicht genau eine "
                        "offene Frage")
            card_ids = cards.evaluate_all(
                "nodes => nodes.map(n => n.getAttribute('data-nv-question-id'))")
            self.assertEqual(
                ["q0f1e2d3c4b5a"], card_ids,
                "Das Postfach führt die beantwortete Frage 1 wieder")
            self.assert_no_page_errors()
        finally:
            self.release_held_question_gets(held)

    def test_stale_question_poll_does_not_restore_card_in_activity(self):
        """Vorbedingung: Aktivitätsansicht mit zwei offenen Fragen; ein später
        GET /api/questions wird geparkt, Frage 1 in der Aktivität beantwortet.
        Der Aktivitäts-Poll übernimmt anschließend den Ein-Fragen-Stand.
        Aktion: die geparkte alte Antwort mit beiden Fragen freigeben und über
        den 1-s-Aktivitätspoll laufen lassen.
        Erwartung: weiterhin genau eine Karte (Frage 2), Frage 1-Karte weg,
        NV.questions.count 1, Banner/Glocke nur Frage 2.
        """
        self.boot()
        self.page.goto(self.base + "/#/activity")
        self.page.locator(
            "main#nv-main[data-nv-view='activity']").wait_for(
                state="visible", timeout=25000)
        cards = self.question_cards()
        self.wait_until(
            lambda: cards.count() == 2 and self.page.evaluate(
                "() => window.questionsState && "
                "window.questionsState.loading === false && "
                "window.questionsState.list.length === 2"),
            timeout=20,
            message="Die Aktivität hat nicht beide offenen Fragen geladen")
        held = self.hold_question_gets()
        try:
            self.page.evaluate(
                "() => { window.NV.questions.refresh(); return true; }")
            self.wait_until(
                lambda: len(held) >= 1 and self.page.evaluate(
                    "() => window.questionsState.loading === true"),
                timeout=10,
                message="Der verzögerte GET /api/questions wurde nicht geparkt")

            card = self.page.locator(
                "article[data-nv-question][data-nv-question-id='qab12cd34ef56']")
            card.wait_for(state="visible", timeout=20000)
            card.locator("button[data-nv-answer='1']").first.click()
            answer_path = self.questions_dir / "qab12cd34ef56.answer.json"
            self.wait_until(
                lambda: answer_path.exists(), timeout=15,
                message="Die Antwort auf Frage 1 wurde in der Aktivität nicht "
                        "geschrieben")
            self.wait_until(
                lambda: self.question_cards().count() == 1
                and self.page.evaluate("() => window.NV.questions.count() === 1"),
                timeout=15,
                message="Die Aktivität hält nach der Antwort nicht genau eine "
                        "offene Frage")
            # Der Aktivitäts-Poll (1 s) muss den Ein-Fragen-Stand als
            # letzte Signatur übernehmen, bevor die alte Antwort eintrifft.
            self.page.wait_for_timeout(1300)

            held[0].fulfill(
                status=200, content_type="application/json",
                body=json.dumps(
                    {"ok": True, "questions": [QUESTION_1, QUESTION_2]},
                    ensure_ascii=False))
            self.wait_until(
                lambda: self.page.evaluate(
                    "() => window.questionsState.loading === false"),
                timeout=10,
                message="Die geparkte GET-Antwort wurde nicht verarbeitet")
            # Mehr als ein Aktivitäts-Poll: die 2-Fragen-Antwort wäre sonst
            # nur gepuffert und noch nicht als Karte sichtbar.
            self.page.wait_for_timeout(2000)

            self.assertEqual(
                1, self.question_cards().count(),
                "Die verspätete Poll-Antwort hat die Aktivitätsliste auf zwei "
                "Fragen zurückgebracht")
            self.assertEqual(
                0, self.page.locator(
                    "article[data-nv-question]"
                    "[data-nv-question-id='qab12cd34ef56']").count(),
                "Die beantwortete Frage 1 erscheint wieder als Karte in der "
                "Aktivität")
            self.assertEqual(
                1, self.page.evaluate("() => window.NV.questions.count()"),
                "NV.questions.count ist nach der verspäteten Antwort nicht 1")
            self.assertEqual(
                ["q0f1e2d3c4b5a"],
                self.page.evaluate(
                    "() => window.NV.questions.list().map(q => String(q.id))"),
                "Die verspätete Antwort hat Frage 1 wieder in die offene Liste "
                "gebracht")
            banner_count = self.banner().locator(
                ".nv-question-banner-count").first.inner_text() or ""
            self.assertTrue(
                banner_count.startswith("1 "),
                "Das Banner zeigt in der Aktivität nicht 1 offene Frage: "
                + repr(banner_count))
            self.assertEqual(
                0, self.page.locator(
                    'div[data-nv-live-item]'
                    '[data-nv-live-key="question:qab12cd34ef56"]').count(),
                "Die Glocke führt die beantwortete Frage 1 wieder")
            self.assertEqual(
                1, self.page.locator(
                    'div[data-nv-live-item]'
                    '[data-nv-live-key="question:q0f1e2d3c4b5a"]').count(),
                "Die Glocke führt die verbleibende Frage 2 nicht mehr")
            self.assert_no_page_errors()
        finally:
            self.release_held_question_gets(held)


class F34ActivityQuestionsTest(F34QuestionsTest):
    def test_activity_shows_question_card_and_answer_works(self):
        """Vorbedingung: zwei offene Fragen.
        Aktion: Ansicht ``#/activity`` öffnen, Karte prüfen, Antwort senden.
        Erwartung: Aktivität nutzt dieselbe Karte; Antwort funktioniert dort
        ebenfalls.
        """
        self.boot()
        self.page.goto(self.base + "/#/activity")
        self.page.locator(
            "main#nv-main[data-nv-view='activity']").wait_for(
            state="visible", timeout=25000)
        cards = self.question_cards()
        self.wait_until(
            lambda: cards.count() == 2,
            timeout=20,
            message="Die Aktivität zeigt nicht beide offenen Fragen")
        card = self.page.locator(
            "article[data-nv-question][data-nv-question-id='qab12cd34ef56']")
        card.wait_for(state="visible", timeout=20000)
        option = card.locator("button[data-nv-answer='1']")
        option.wait_for(state="visible", timeout=10000)
        option.first.click()
        answer_path = self.questions_dir / "qab12cd34ef56.answer.json"
        self.wait_until(
            lambda: answer_path.exists(),
            timeout=15,
            message="Antwort aus der Aktivität schreibt keine Antwortdatei")
        self.assert_no_page_errors()

    def test_activity_run_origin_question_shows_marker_note_and_output_link_in_english(self):
        """Vorbedingung: eine offene Frage mit ``origin="run"`` und
        UI-Sprache Englisch.

        Aktion: Ansicht ``#/activity`` öffnen.

        Erwartung: Die gemeinsame Karte zeigt ``data-nv-question-origin="run"``,
        das englische Abzeichen „Agent in the run“, den Hinweis ohne deutsche
        Reste und ``a[data-nv-question-output-link]`` „Open run log“ auf
        ``#/project/alpha-projekt/output``. Die gewöhnliche Karte zeigt keine
        Lauf-Markierung.
        """
        qid = QUESTION_1["id"]
        record = dict(QUESTION_1, origin="run")
        (self.questions_dir / (qid + ".json")).write_text(
            json.dumps(record, ensure_ascii=False, indent=1) + "\n",
            encoding="utf-8")
        self.post_language("en")

        self.boot()
        self.page.goto(self.base + "/#/activity")
        self.page.locator(
            "main#nv-main[data-nv-view='activity']").wait_for(
            state="visible", timeout=25000)

        card = self.page.locator(
            f"article[data-nv-question][data-nv-question-id='{qid}']")
        card.wait_for(state="visible", timeout=20000)
        self.assertEqual("run", card.get_attribute("data-nv-question-origin"))
        badge = card.locator("[data-nv-question-origin-badge]")
        badge.wait_for(state="visible", timeout=20000)
        self.assertIn(
            "Agent in the run", (badge.first.inner_text() or "").strip(),
            "Das englische Lauf-Abzeichen in der Aktivität fehlt oder ist "
            "falsch beschriftet")
        note = card.locator("[data-nv-question-target-note]")
        note.wait_for(state="visible", timeout=20000)
        note_text = (note.first.inner_text() or "").strip()
        self.assertTrue(note_text, "Der Lauf-Hinweis in der Aktivität fehlt")
        for fragment in ("Deine Antwort", "Laufprotokoll", "Fortschritt", "Ergebnis"):
            self.assertNotIn(
                fragment, note_text,
                "Der englische Lauf-Hinweis enthält deutschen Text: "
                + repr(note_text))
        link = card.locator(
            "a[data-nv-question-output-link]"
            "[href='#/project/alpha-projekt/output']")
        link.wait_for(state="visible", timeout=20000)
        self.assertIn(
            "Open run log", (link.first.inner_text() or "").strip(),
            "Der englische Laufprotokoll-Link in der Aktivität ist falsch "
            "beschriftet")

        plain = self.page.locator(
            "article[data-nv-question]"
            f"[data-nv-question-id='{QUESTION_2['id']}']")
        plain.wait_for(state="visible", timeout=20000)
        self.assertIsNone(
            plain.get_attribute("data-nv-question-origin"),
            "Eine gewöhnliche Frage in der Aktivität ist als Lauf-Frage markiert")
        self.assertEqual(
            0, plain.locator("[data-nv-question-origin-badge]").count())
        self.assertEqual(
            0, plain.locator("[data-nv-question-target-note]").count())
        self.assertEqual(
            0, plain.locator("[data-nv-question-output-link]").count())
        self.assert_no_page_errors()


if __name__ == "__main__":
    unittest.main()
