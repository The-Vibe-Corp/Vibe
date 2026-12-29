"""Demo-Projekt ohne Modellzugang (GH-295, ON-7) im Browser.

Aufruf: python3 -m unittest tests.browser.test_demo_ui -v

Der Test nutzt einen echten vibe-web-Server mit isolierter HOME/VIBE/Runtime,
einem leeren Arbeitsbereich und einem festen Port. Es werden keine Agentenläufe
und keine Modellaufrufe ausgelöst: die Demodaten stammen aus dem Datenpaket,
und alle Aktionen im Demo sind deaktiviert.
"""

import http.client
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

_BROWSERS = os.environ.get("PLAYWRIGHT_BROWSERS_PATH")
if not _BROWSERS:
    _DEFAULT = Path.home() / ".cache" / "ms-playwright"
    if _DEFAULT.is_dir():
        os.environ["PLAYWRIGHT_BROWSERS_PATH"] = str(_DEFAULT)

try:
    from playwright.sync_api import sync_playwright
except ImportError:  # pragma: no cover - Umgebung ohne Playwright
    sync_playwright = None

REPO = Path(__file__).resolve().parents[2]
WEB = REPO / "bin" / "vibe-web.py"
DEMO_NAME = "demo-vibe"
AGENT_MESSAGE = "In der Demo startet kein echter Lauf."
READ_ONLY_MESSAGE = "Das Demo-Projekt ist schreibgeschützt."
VIBE_AGENT = """---
description: Vibe-Support-Chat
mode: primary
model: opencode/vibe-modell
---

Du bist Nova, der Support-Chat von Vibe.
"""


def free_port():
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


@unittest.skipIf(sync_playwright is None, "Playwright ist nicht installiert.")
class DemoBrowserTest(unittest.TestCase):
    """Anlegen, Tour, schreibgeschützte Aktionen und Entfernen in DE und EN."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        cls.root = Path(cls.tmp.name)
        cls.workspace = cls.root / "workspace"
        cls.workspace.mkdir()
        cls.runtime = cls.root / "_logs"
        cls.runtime.mkdir()
        cls.state = cls.root / "_state"
        cls.state.mkdir()
        cls.data = cls.root / "_data"
        cls.data.mkdir()
        cls.home = cls.root / "home"
        (cls.home / ".config" / "opencode" / "agents").mkdir(parents=True)
        (cls.root / "tmp").mkdir()
        cls.tmux_dir = cls.root / "tmux"
        cls.tmux_dir.mkdir()
        toolchain = cls.root / "_toolchain"
        template = toolchain / "templates" / "generic" / ".vibe"
        template.mkdir(parents=True)
        (template / "project.env").write_text("TYPE=generic\n", encoding="utf-8")

        cls.port = free_port()
        cls.oc_port = free_port()
        env = os.environ.copy()
        for key in list(env):
            if key.startswith("VIBE") or key.startswith("SANDBOX") or key in (
                    "TMUX", "TMUX_PANE"):
                env.pop(key, None)
        env.update({
            "VIBE": str(cls.workspace),
            "VIBE_NO_CONTAINER": "1",
            "VIBE_UI_PORT": str(cls.port),
            "VIBE_OPENCODE_PORT": str(cls.oc_port),
            "VIBE_STATE": str(cls.state),
            "VIBE_RUNTIME": str(cls.runtime),
            "VIBE_DATA": str(cls.data),
            "VIBE_INSTALL": str(toolchain),
            "HOME": str(cls.home),
            "TMPDIR": str(cls.root / "tmp"),
            "TMUX_TMPDIR": str(cls.tmux_dir),
            "VIBE_CONFIG_FILE": str(cls.home / ".config" / "vibe" / "config.json"),
            "PYTHONDONTWRITEBYTECODE": "1",
        })
        cls.env = env
        cls.server_log = open(cls.root / "web-server.log", "w", encoding="utf-8")
        cls.proc = subprocess.Popen(
            [sys.executable, str(WEB)], env=env,
            stdout=cls.server_log, stderr=subprocess.STDOUT, text=True)
        token_file = cls.runtime / "web.token"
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

    # -------------------------------------------------------------- Helfer

    def setUp(self):
        # Jeder Fall beginnt mit einem leeren Arbeitsbereich und ohne Demo.
        shutil.rmtree(self.runtime / DEMO_NAME, ignore_errors=True)
        # Ein Vibe-Agent aus einem vorigen Fall darf die Chat-Verfügbarkeit
        # der übrigen Tour-Tests nicht verändern.
        for stale in (self.state / "profiles.json",
                      self.home / ".config" / "opencode" / "agents" /
                      "vibe-agent.md"):
            stale.unlink(missing_ok=True)
        self.page_errors = []
        self.dialogs = []
        self.responses = []
        self.context = self.browser.new_context(
            viewport={"width": 1500, "height": 1100})
        self.page = self.context.new_page()
        self.page.on("pageerror",
                     lambda error: self.page_errors.append(str(error)))
        self.page.on("dialog", self._on_dialog)
        self.page.on("response", lambda response: self.responses.append(
            (response.request.method, response.url, response.status)))
        self._nav = 0
        self.post("/api/setup", {"action": "seen"})

    def tearDown(self):
        self.page.close()
        self.context.close()

    def _on_dialog(self, dialog):
        self.dialogs.append(dialog.type + ": " + dialog.message)
        dialog.accept()

    @property
    def demo_dir(self):
        return self.runtime / DEMO_NAME

    def post(self, path, payload):
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        try:
            conn.request("POST", path, body=body, headers={
                "Host": f"127.0.0.1:{self.port}", "X-Token": self.token,
                "Content-Type": "application/json"})
            response = conn.getresponse()
            return response.status, response.read().decode("utf-8", "replace")
        finally:
            conn.close()

    def goto_home(self):
        self._nav += 1
        self.page.goto(f"{self.base}/?v={self._nav}#t={self.token}")
        self.page.locator("main#nv-main[data-nv-view='home']").wait_for(
            state="visible", timeout=25000)

    def set_language(self, language):
        status, body = self.post("/api/language", {"language": language})
        self.assertEqual(200, status, "Sprache " + language + ": " + body)
        self.goto_home()

    def open_home(self):
        """Leere Startseite mit Demo-Knopf."""
        self.goto_home()
        self.page.locator("[data-nv-action='demo-open']").wait_for(
            state="visible", timeout=25000)

    def open_setup_finish(self):
        """Abschlussschritt des Assistenten mit dem Demo-Knopf."""
        self.page.goto(self.base + "/#/setup/finish")
        self.page.locator("main#nv-main[data-nv-view='setup']").wait_for(
            state="visible", timeout=25000)
        button = self.page.locator("[data-nv-demo-open]")
        button.wait_for(state="visible", timeout=25000)
        return button

    def open_demo(self):
        button = self.page.locator("[data-nv-action='demo-open']")
        button.wait_for(state="visible", timeout=25000)
        button.click()
        self.page.locator("main#nv-main[data-nv-view='project']").wait_for(
            state="visible", timeout=25000)
        self.page.locator("[data-nv-demo-banner]").wait_for(
            state="visible", timeout=20000)
        self.assertIn(DEMO_NAME, self.page.url)

    def ticket_rows(self):
        store = self.demo_dir / ".vibe" / "tickets.json"
        doc = json.loads(store.read_text(encoding="utf-8"))
        return {row["id"]: row for row in doc["tickets"]}

    def done_id(self):
        return next(tid for tid, row in self.ticket_rows().items()
                    if row["state"] == "done")

    def start_tour(self):
        banner = self.page.locator("[data-nv-demo-banner]").first
        banner.locator("[data-nv-tour-start]").first.click()
        tour = self.page.locator("[data-nv-tour]").first
        tour.wait_for(state="visible", timeout=20000)
        return tour

    def wait_until(self, predicate, timeout=20, message="Bedingung nicht erfüllt"):
        deadline = time.time() + timeout
        while time.time() < deadline:
            if predicate():
                return
            self.page.wait_for_timeout(100)
        self.fail(message)

    def wait_for_chat_boot(self):
        """Wartet auf die Verfügbarkeitsantwort des Chats beim Seitenladen."""
        self.wait_until(
            lambda: any(method == "GET" and "/api/chat" in url
                        for method, url, _status in self.responses),
            timeout=15, message="Der Chat-Status wurde nicht geladen")

    def goto_tour_step(self, tour, target):
        node = None
        for step in range(1, target + 1):
            node = tour.locator(f"[data-nv-tour-step='{step}']").first
            node.wait_for(state="visible", timeout=20000)
            if step < target:
                nxt = tour.locator("[data-nv-tour-next]").first
                self.assertTrue(
                    nxt.is_enabled(),
                    "Die Tour endet bei Station " + str(step)
                    + "; Station " + str(target) + " fehlt")
                nxt.click()
        return node

    def chat_state(self):
        root = self.page.locator("div.nv-chat[data-nv-chat]").first
        if root.count() == 0:
            return None
        return root.get_attribute("data-nv-chat-state")

    def preview_disabled(self, preview):
        return bool(preview.evaluate(
            "node => node.disabled === true"
            " || node.getAttribute('aria-disabled') === 'true'"))

    def station_body(self, node):
        """Stationstext ohne Titel und ohne den Begriff samt Tooltip."""
        return node.evaluate("""el => Array.from(el.querySelectorAll(':scope > p'))
          .filter(child => !child.classList.contains('nv-tour-term'))
          .map(child => child.innerText || '').join('\\n')""")

    def term_label(self, term):
        """Sichtbares Label eines Begriffswidgets ohne Tooltip-Text."""
        return term.evaluate("""el => Array.from(el.childNodes)
          .filter(child => child.nodeType === Node.TEXT_NODE)
          .map(child => child.textContent).join('').trim()""")

    def write_vibe_agent(self):
        """Globalen Agenten mit der Rolle ``vibe`` für die Chat-Verfügbarkeit."""
        agent = self.home / ".config" / "opencode" / "agents" / "vibe-agent.md"
        profiles = self.state / "profiles.json"
        agent.write_text(VIBE_AGENT, encoding="utf-8")
        profiles.write_text(
            json.dumps({"rollen": {"vibe-agent": "vibe"}}, ensure_ascii=False),
            encoding="utf-8")

        def cleanup():
            agent.unlink(missing_ok=True)
            profiles.unlink(missing_ok=True)

        self.addCleanup(cleanup)

    def assert_station(self, step):
        """Jede Tourstation zeigt ihren Ort im echten Dashboard."""
        if step == 1:  # Projektliste / Startseite
            visible = (self.page.locator(
                "main#nv-main[data-nv-view='home']").count() > 0
                or self.page.locator("[data-nv-projects]").count() > 0
                or self.page.locator("article[data-nv-project]").count() > 0)
        elif step == 2:  # Ticketbrett
            visible = (self.page.locator(
                "section[data-nv-ppanel='work']").is_visible()
                or "/work" in self.page.url)
        elif step == 3:  # Lauf-Ausgabe
            visible = (self.page.locator(
                "section[data-nv-ppanel='output']").is_visible()
                or "/output" in self.page.url)
        elif step == 4:  # Ergebniskarte des fertigen Tickets
            card = self.page.locator("[data-nv-result-card]").first
            visible = card.count() > 0 and card.is_visible()
            if visible:
                summary = card.locator("[data-nv-result-summary]").first
                criteria = card.locator(
                    "[data-nv-result-block='criteria']").first
                self.assertTrue(summary.count() > 0)
                self.assertTrue(criteria.count() > 0)
                self.assertTrue(summary.inner_text().strip())
                self.assertTrue(criteria.inner_text().strip())
        elif step == 6:  # Vibe-Assistent: echte Einstiegsvorschau
            preview = self.page.locator(
                "[data-nv-tour-step='6'] [data-nv-tour-assistant]").first
            visible = preview.count() > 0 and preview.is_visible()
        else:  # Einstellungen
            visible = (self.page.locator(
                "section[data-nv-ppanel='settings']").is_visible()
                or "/settings" in self.page.url)
        self.assertTrue(visible, "Tourstation " + str(step) + " ist nicht sichtbar")

    def assert_clean_page(self):
        self.assertEqual([], self.page_errors,
                         "Die Demoansicht erzeugte JavaScript-Fehler")

    def end_tour_via_primary_button(self, tour, expected_label):
        """Von Station 6 über „Zurück“/„Weiter“ zurück und per Primärknopf beenden.

        Vor: Tour auf Station 6. Erwartung: „Zurück“ führt auf Station 5 und
        „Weiter“ zurück auf Station 6; dort ist derselbe Primärknopf
        (``[data-nv-tour-next]``) aktiv, trägt ``expected_label`` statt
        „Weiter“ und beendet die Tour beim Klick wie der ×-Knopf.
        """
        tour.locator("[data-nv-tour-prev]").first.click()
        tour.locator("[data-nv-tour-step='5']").first.wait_for(
            state="visible", timeout=20000)
        tour.locator("[data-nv-tour-next]").first.click()
        tour.locator("[data-nv-tour-step='6']").first.wait_for(
            state="visible", timeout=20000)
        self.assertRegex(
            tour.locator("[data-nv-tour-progress]").first.inner_text() or "",
            r"(?<!\d)6(?!\d)",
            "Zurück/Weiter führt nicht auf Station 6 zurück")

        primary = tour.locator("[data-nv-tour-next]").first
        self.assertTrue(
            primary.is_enabled(),
            "Der Primärknopf auf Station 6 ist deaktiviert")
        self.assertEqual(
            expected_label, (primary.inner_text() or "").strip(),
            "Der Primärknopf auf Station 6 trägt nicht die Abschlussbeschriftung")
        primary.click()
        self.wait_until(
            lambda: not self.page.locator("[data-nv-tour]").first.is_visible(),
            message="Der Knopf „" + expected_label + "“ beendet die Tour nicht")

    # -------------------------------------------------------------- Fälle

    def test_de_create_tour_disabled_actions_and_remove(self):
        """Vor: leere Startseite. Aktion: Demo anlegen, Tour, Aktionen, Entfernen.

        Erwartung: die deutsche Demo öffnet sich, die sechs Stationen zeigen die
        echten Orte mit Begriffshilfe, schreibende Aktionen sind deaktiviert und
        erklärt, und „Demo entfernen“ löscht ausschließlich das Demo-Projekt.
        """
        self.set_language("de")
        self.open_demo()

        marker = json.loads((self.demo_dir / ".vibe" / "demo.json").read_text(
            encoding="utf-8"))
        self.assertEqual("de", marker["language"])
        banner = self.page.locator("[data-nv-demo-banner]").first
        self.assertTrue(banner.is_visible())

        tour = self.start_tour()
        for step in (1, 2, 3, 4, 5, 6):
            node = tour.locator(f"[data-nv-tour-step='{step}']").first
            node.wait_for(state="visible", timeout=20000)
            self.assertGreaterEqual(
                node.locator("[data-nv-term]").count(), 1,
                "Station " + str(step) + " hat keine Begriffshilfe")
            self.assertRegex(
                tour.inner_text(), r"(?<!\d)" + str(step) + r"(?!\d)",
                "Der Fortschritt nennt Schritt " + str(step) + " nicht")
            self.assert_station(step)
            if step < 6:
                nxt = tour.locator("[data-nv-tour-next]").first
                self.assertTrue(
                    nxt.is_enabled(),
                    "Die Tour endet bei Station " + str(step)
                    + "; Station 6 fehlt")
                nxt.click()

        tour.locator("[data-nv-tour-prev]").first.click()
        self.assertTrue(
            tour.locator("[data-nv-tour-step='5']").first.is_visible(),
            "Zurück führt nicht auf die vorige Station")
        tour.locator("[data-nv-tour-close]").first.click()
        self.wait_until(lambda: not self.page.locator("[data-nv-tour]").first.is_visible(),
                        message="Die Tour lässt sich nicht schließen")

        self.page.goto(self.base + "/#/project/" + DEMO_NAME)
        for hook in ("[data-nv-run-start]", "[data-nv-action='verify']",
                     "[data-nv-verify='full']"):
            button = self.page.locator(hook).first
            button.wait_for(state="visible", timeout=20000)
            self.assertTrue(button.is_disabled(), hook + " ist nicht deaktiviert")
            explanation = button.get_attribute("title") or button.inner_text()
            self.assertTrue(
                AGENT_MESSAGE in explanation or READ_ONLY_MESSAGE in explanation,
                hook + " erklärt die Sperre nicht: " + repr(explanation))

        self.page.goto(self.base + "/#/project/" + DEMO_NAME + "/work")
        self.page.locator("section[data-nv-ppanel='work']").wait_for(
            state="visible", timeout=20000)
        resume = self.page.locator("[data-nv-action='ticket-resume']").first
        resume.wait_for(state="visible", timeout=20000)
        self.assertTrue(resume.is_disabled())
        self.assertTrue(
            AGENT_MESSAGE in (resume.get_attribute("title") or resume.inner_text()))

        done = self.done_id()
        toggle = self.page.locator("[data-nv-work-hide-done]")
        if toggle.count() and toggle.first.is_visible():
            toggle.first.click()
        card = self.page.locator(f"article[data-nv-ticket='{done}']").first
        card.locator("[data-nv-action='ticket-details']").first.click()
        draft = self.page.locator("[data-nv-action='result-draft']").first
        draft.wait_for(state="visible", timeout=20000)
        self.assertTrue(draft.is_disabled())
        self.assertTrue(
            AGENT_MESSAGE in (draft.get_attribute("title") or draft.inner_text()))

        self.page.goto(self.base + "/#/project/" + DEMO_NAME)
        banner = self.page.locator("[data-nv-demo-banner]").first
        banner.locator("[data-nv-action='demo-remove']").first.click()
        self.wait_until(lambda: not self.demo_dir.exists(),
                        message="Das Demo-Verzeichnis wurde nicht gelöscht")
        self.page.goto(self.base + "/#t=" + self.token)
        self.wait_until(
            lambda: self.page.locator(
                f"article[data-nv-project='{DEMO_NAME}']").count() == 0,
            message="Das Demo-Projekt erscheint noch in der Projektliste")
        self.assert_clean_page()

    def test_finish_demo_button_opens_demo_and_starts_the_tour(self):
        """Vor: Assistent, Abschlussschritt, keine Demo. Aktion: den Demo-Knopf
        im Abschlussschritt genau einmal klicken.

        Erwartung: die Demo entsteht, die geführte Tour ist ohne weiteren Klick
        sichtbar und steht auf Station 1; das Demo-Projekt bleibt
        schreibgeschützt und zeigt sein Banner. Fehlerfall: es öffnet sich nur
        das Projekt und ``Tour starten`` müsste erneut gedrückt werden.
        """
        self.set_language("de")
        button = self.open_setup_finish()
        button.click()

        tour = self.page.locator("[data-nv-tour]").first
        tour.wait_for(state="visible", timeout=25000)
        step1 = tour.locator("[data-nv-tour-step='1']").first
        step1.wait_for(state="visible", timeout=20000)
        self.assertRegex(
            tour.locator("[data-nv-tour-progress]").first.inner_text() or "",
            r"(?<!\d)1(?!\d)",
            "Die Tour startet nicht auf Station 1")

        self.assertTrue(self.demo_dir.is_dir(),
                        "Der Demo-Knopf legte kein Demo-Projekt an")
        marker = json.loads((self.demo_dir / ".vibe" / "demo.json").read_text(
            encoding="utf-8"))
        self.assertEqual("de", marker["language"],
                         "Die Demo übernimmt die Oberflächensprache nicht")
        self.assert_station(1)

        tour.locator("[data-nv-tour-close]").first.click()
        self.wait_until(
            lambda: not self.page.locator("[data-nv-tour]").first.is_visible(),
            message="Die automatisch gestartete Tour lässt sich nicht schließen")

        # Der Schreibschutz und das Banner der Demo bleiben unverändert.
        self.page.goto(self.base + "/#/project/" + DEMO_NAME)
        self.page.locator("[data-nv-demo-banner]").first.wait_for(
            state="visible", timeout=20000)
        run = self.page.locator("[data-nv-run-start]").first
        run.wait_for(state="visible", timeout=20000)
        self.assertTrue(run.is_disabled(),
                        "Der Run-Knopf im Demo-Projekt ist nicht gesperrt")
        self.assertTrue(
            AGENT_MESSAGE in (run.get_attribute("title") or run.inner_text()),
            "Der Run-Knopf erklärt die Demo-Sperre nicht")
        self.assert_clean_page()

    def test_tour_station_six_explains_the_vibe_assistant_without_a_vibe_agent(self):
        """Vor: Demo ohne globalen Vibe-Agenten. Aktion: Tour bis Station 6.

        Erwartung: Die sechste Station erklärt den Vibe-Assistenten mit dem
        eigenen Glossarbegriff ``assistant``, zeigt die Vorschau des echten
        Launchers, deaktiviert sie aber und erklärt, dass der Assistent erst
        mit einem globalen Vibe-Agenten erscheint. Es gibt kein nachgebautes
        Chatfenster. Der Primärknopf heißt auf Station 6 „Tour beenden“,
        ist aktiv und beendet die Tour.
        """
        self.set_language("de")
        self.wait_for_chat_boot()
        self.open_demo()
        tour = self.start_tour()
        node = self.goto_tour_step(tour, 6)

        self.assertIn(
            "Station 6 von 6",
            tour.locator("[data-nv-tour-progress]").first.inner_text(),
            "Der Fortschritt nennt nicht Station 6 von 6")
        term = node.locator("[data-nv-term='assistant']").first
        self.assertEqual(
            1, term.count(),
            "Station 6 nutzt nicht den eigenen Glossarbegriff assistant")
        self.assertEqual("Vibe-Assistent", self.term_label(term))

        body = self.station_body(node)
        self.assertIn("Assistent", body, "Station 6 erklärt den Assistenten nicht")
        self.assertIn("Chat", body, "Station 6 erklärt die Benutzung nicht")
        self.assertRegex(
            body, r"(?i)vibe.?agent",
            "Station 6 erklärt nicht, wann der Assistent erscheint")

        preview = node.locator("[data-nv-tour-assistant]").first
        preview.wait_for(state="visible", timeout=20000)
        self.assertIn(
            "nv-chat-launcher", (preview.get_attribute("class") or "").split(),
            "Die Vorschau nutzt nicht das Aussehen des echten Launchers")
        self.assertIn("Assistent", preview.inner_text())
        self.assertTrue(
            self.preview_disabled(preview),
            "Ohne Vibe-Agent muss die Vorschau deaktiviert sein")

        self.assertEqual(
            0, node.locator("[data-nv-chat-panel], [data-nv-chat]").count(),
            "Die Station baut ein Chatfenster nach")
        self.assertFalse(self.page.evaluate("() => NV.chat.available()"))
        before = self.chat_state()
        preview.evaluate("node => node.click()")
        self.page.wait_for_timeout(200)
        self.assertEqual(before, self.chat_state(),
                         "Die deaktivierte Vorschau öffnet den Chat")
        self.assertIsNotNone(
            self.page.locator("div.nv-chat[data-nv-chat]").first
            .get_attribute("hidden"))
        self.end_tour_via_primary_button(tour, "Tour beenden")
        self.assert_clean_page()

    def test_tour_station_six_is_localized_in_english(self):
        """Vor: englische UI. Aktion: Demo anlegen und Tour bis Station 6.

        Erwartung: Fortschritt „Stop 6 of 6“, ein englischer Begriff zum
        Assistenten, ein Stationstext zu Assistent, Chat und Vibe-Agent sowie
        die Vorschau mit dem Label „Assistant“. Der Primärknopf heißt auf
        Station 6 „End tour“, ist aktiv und beendet die Tour.
        """
        self.set_language("en")
        self.open_demo()
        tour = self.start_tour()
        node = self.goto_tour_step(tour, 6)

        self.assertIn(
            "Stop 6 of 6",
            tour.locator("[data-nv-tour-progress]").first.inner_text(),
            "Der Fortschritt nennt nicht Stop 6 of 6")
        term = node.locator("[data-nv-term='assistant']").first
        self.assertEqual(
            1, term.count(),
            "Station 6 nutzt nicht den eigenen Glossarbegriff assistant")
        self.assertIn("assistant", self.term_label(term).lower())
        body = self.station_body(node)
        self.assertIn("assistant", body.lower())
        self.assertIn("chat", body.lower())
        self.assertRegex(body, r"(?i)vibe.?agent")
        preview = node.locator("[data-nv-tour-assistant]").first
        preview.wait_for(state="visible", timeout=20000)
        self.assertIn("Assistant", preview.inner_text())
        self.end_tour_via_primary_button(tour, "End tour")
        self.assert_clean_page()

    def test_english_demo_banner_tour_and_controls_have_no_german_fragments(self):
        """Vor: englische UI, Demo angelegt. Aktion: Banner, alle sechs
        Tourstationen samt Titeln, Texten, Tooltips und Bedienelementen lesen.

        Erwartung: Banner, Tour und Sperr-Erklärungen erscheinen vollständig
        englisch: die englischen Titel und Bedienelemente sind sichtbar, und
        weder deutsche Quelltexte noch Umlaute oder typische deutsche
        Funktionswörter tauchen auf. Fehlerfall: eine Station, ein Titel, ein
        Tooltip oder ein Knopf bleibt deutsch.
        """
        from tests.unit.test_ui_language_consistency import foreign_hits

        self.set_language("en")
        self.open_demo()
        texts = []

        def collect(locator):
            text = locator.evaluate(
                """el => {
                  const out = [el.innerText || ''];
                  [el, ...el.querySelectorAll('*')].forEach(node => {
                    for (const name of ['title', 'aria-label']) {
                      const value = node.getAttribute(name);
                      if (value) out.push(value);
                    }
                  });
                  return out.join('\\n');
                }""")
            if text:
                texts.append(text)
            return text or ""

        banner_text = collect(
            self.page.locator("[data-nv-demo-banner]").first)
        self.assertIn("Start tour", banner_text)
        self.assertIn("Remove demo", banner_text)
        self.assertIn("Demo project", banner_text)
        self.assertIn("read-only", banner_text)
        self.assertIn("English", banner_text)

        locked = self.page.locator("[data-nv-demo-locked]").evaluate_all(
            """nodes => nodes.map(node => [
              node.textContent || '',
              node.getAttribute('title') || '',
              node.getAttribute('aria-label') || ''
            ].join(' ')).join('\\n')""")
        self.assertTrue(locked.strip(), "Keine Sperr-Erklärungen gefunden")
        texts.append(locked)
        self.assertTrue(
            "The demo project is read-only." in locked
            or "No real run starts in the demo." in locked,
            "Die Sperr-Erklärungen sind nicht englisch: " + repr(locked))

        tour = self.start_tour()
        self.assertIn("Close tour", collect(tour))
        station_titles = {
            1: "Project list",
            2: "Ticket board",
            3: "Run output",
            4: "Result card",
            5: "Settings",
            6: "Vibe assistant",
        }
        for step in range(1, 7):
            node = tour.locator(f"[data-nv-tour-step='{step}']").first
            node.wait_for(state="visible", timeout=20000)
            station_text = collect(node)
            self.assertIn(station_titles[step], station_text)
            self.assertRegex(
                collect(tour.locator("[data-nv-tour-progress]").first),
                r"Stop %d of 6" % step)
            for selector in (
                    "[data-nv-tour-prev]", "[data-nv-tour-next]",
                    "[data-nv-tour-close]", "[data-nv-tour-progress]"):
                control = tour.locator(selector).first
                if control.count():
                    collect(control)
            if step < 6:
                tour.locator("[data-nv-tour-next]").first.click()

        combined = "\n".join(texts)
        self.assertTrue(combined.strip())
        self.assertNotRegex(
            combined, r"[ÄÖÜäöüß]",
            "Umlaute in englischen Demo-Texten: " + repr(combined[:4000]))
        self.assertNotRegex(
            combined,
            r"(?i)\b(und|der|die|das|nicht|wird|kein|noch|für|mit|von|zum|zur|"
            r"ist|sind|wurde|werden|kann|muss|deutsch|englisch)\b",
            "Deutsche Wörter in englischen Demo-Texten: "
            + repr(combined[:4000]))
        german_fragments = (
            "Projektliste", "Ticketbrett", "Run-Ausgabe", "Ergebniskarte",
            "Demo-Projekt", "Demo-Tour", "Tour starten", "Tour schließen",
            "Tour beenden", "Demo entfernen", "schreibgeschützt", "Zurück",
            "Weiter", "Station ", "Vibe-Assistent", "Hier findest du",
            "Das Brett zeigt", "Hier steht das Protokoll",
            "Die Ergebniskarte", "In den Einstellungen",
            "Der Vibe-Assistent", "Der Assistent erscheint",
            "In der Demo startet kein echter Lauf.",
            "Das Demo-Projekt ist schreibgeschützt.", "nur lesbar",
            "wird geladen", "Einstellungen",
        )
        for fragment in german_fragments:
            self.assertNotIn(
                fragment, combined,
                "Deutsches Fragment %r in englischer Demo: %r"
                % (fragment, combined[:4000]))
        self.assertEqual(
            [], foreign_hits("en", combined),
            "Die englische Demo-Tour enthält deutsche Fragmente: "
            + repr(combined[:4000]))
        self.assert_clean_page()

    def test_second_primary_click_while_navigating_to_stop_six_does_not_close_the_tour(self):
        """Vor: Demo-Tour auf Station 5; Zielrouten von Station 5 und 6 sind
        beide ``#/settings`` und bereits aktiv.

        Aktion: „Weiter“ startet die Navigation zu Station 6. Während alle
        Stationsknoten noch verborgen sind, wird derselbe Primärknopf ein
        zweites Mal ausgelöst. Erst danach wird die blockierte
        Stationsbereitschaft wieder freigegeben.

        Erwartung: Der zweite Klick im In-flight-Fenster schließt die Tour
        nicht, bevor Station 6 enthüllt wurde. Sobald Station 6 sichtbar
        ist, trägt der Primärknopf „Tour beenden“, ist aktiv und beendet
        die Tour.

        Deterministische Synchronisierung: Für die Stationen 5 und 6 liest
        ``nvDemoStepReady()`` allein ``data-nv-view='settings'`` am
        Hauptbereich. Beide Stationen teilen dieselbe Route, der erste
        Klick löst also keine neue Navigation und kein erneutes Render aus.
        Setzt der Test dieses Attribut vorübergehend auf einen anderen
        Wert, bleibt die Abfrage alle 100 ms stabil „nicht bereit“ (bis
        zur 20-s-Grenze der Tournavigation), statt das Fenster nach dem
        ersten Poll (~60 ms) zufällig zu treffen oder zu verpassen. Die
        interne Funktion ist modul-lokal und nicht über ``window``
        ersetzbar; das vom Code gelesene DOM-Attribut ist daher der
        belastbare Synchronpunkt. Eine Zwischenassertion beweist, dass
        die Blockade vor dem zweiten Klick wirksam ist, erst dann wird
        der Originalwert wieder hergestellt. Der zweite Klick wird
        direkt auf dem Knopf-Element ausgelöst, damit derselbe
        Klick-Handler geprüft wird, ohne auf die Playwright-
        Aktionierbarkeit eines gegebenenfalls deaktivierten Knopfes zu
        warten.
        """
        self.set_language("de")
        self.open_demo()
        tour = self.start_tour()
        self.goto_tour_step(tour, 5)

        primary = tour.locator("[data-nv-tour-next]").first
        self.assertEqual(
            "Weiter", (primary.inner_text() or "").strip(),
            "Der Primärknopf auf Station 5 trägt nicht „Weiter“")

        original_view = self.page.evaluate("""() => {
          const main = document.getElementById('nv-main');
          const previous = main && main.getAttribute('data-nv-view');
          if (main) {
            main.setAttribute('data-nv-view', 'gh410-inflight-blocked');
          }
          return previous;
        }""")
        self.assertEqual(
            "settings", original_view,
            "Der Synchronpunkt für die Stationen 5/6 ist nicht die "
            "Einstellungsansicht; die Blockade wäre wirkungslos")

        primary.click()
        step5 = tour.locator("[data-nv-tour-step='5']").first
        step6 = tour.locator("[data-nv-tour-step='6']").first
        self.wait_until(
            lambda: (tour.is_visible() and not step5.is_visible()
                     and not step6.is_visible()),
            message="Die Navigation zu Station 6 wurde nicht gestartet: "
                    "Tour und/oder Stationen haben keinen In-flight-Zustand "
                    "gezeigt")
        # Mehrere Poll-Zyklen abwarten: Nur mit wirksamer Blockade bleibt
        # der Zustand stabil, sonst würde Station 6 jetzt enthüllt.
        self.page.wait_for_timeout(300)
        self.assertTrue(
            tour.is_visible(),
            "Die Tour ist während der Navigation zu Station 6 "
            "verschwunden; der Synchronpunkt hat nicht blockiert")
        self.assertFalse(
            step6.is_visible(),
            "Station 6 wurde trotz blockierter Bereitschaft enthüllt; "
            "der Synchronpunkt hat nicht blockiert")

        primary.evaluate("node => node.click()")
        self.page.wait_for_timeout(300)
        self.assertTrue(
            tour.is_visible(),
            "Die Tour wurde geschlossen, obwohl Station 6 noch nicht "
            "enthüllt war (vorzeitiger Abschluss im In-flight-Fenster)")

        restored_view = self.page.evaluate("""value => {
          const main = document.getElementById('nv-main');
          if (main) main.setAttribute('data-nv-view', value);
          return main && main.getAttribute('data-nv-view');
        }""", original_view)
        self.assertEqual(original_view, restored_view)

        step6.wait_for(state="visible", timeout=20000)
        self.assertIn(
            "Station 6 von 6",
            tour.locator("[data-nv-tour-progress]").first.inner_text(),
            "Nach der Freigabe wird Station 6 nicht enthüllt")
        self.assertTrue(
            primary.is_enabled(),
            "Der Primärknopf auf der enthüllten Station 6 ist deaktiviert")
        self.assertEqual(
            "Tour beenden", (primary.inner_text() or "").strip(),
            "Der Primärknopf auf der enthüllten Station 6 trägt nicht "
            "„Tour beenden“")
        primary.click()
        self.wait_until(
            lambda: not tour.is_visible(),
            message="Der Knopf „Tour beenden“ beendet die Tour nach der "
                    "enthüllten Station 6 nicht")
        self.assert_clean_page()

    def test_tour_station_preview_opens_the_real_assistant(self):
        """Vorbedingung: globaler Agent mit der Rolle ``vibe``.

        Aktion: Tour bis Station 6 und die Launcher-Vorschau anklicken.

        Erwartung: ``NV.chat.available()`` ist wahr, die Vorschau ist aktiv und
        öffnet den echten Chat (``data-nv-chat-state=open`` samt Panel und
        Titel „Vibe-Assistent“). Es wird keine Nachricht gesendet und damit
        kein Modell aufgerufen.
        """
        self.write_vibe_agent()
        self.set_language("de")
        self.wait_for_chat_boot()
        self.assertTrue(
            self.page.evaluate("() => NV.chat.available()"),
            "Der Chat ist trotz Vibe-Agent nicht verfügbar")
        self.open_demo()
        tour = self.start_tour()
        node = self.goto_tour_step(tour, 6)

        preview = node.locator("[data-nv-tour-assistant]").first
        preview.wait_for(state="visible", timeout=20000)
        self.assertFalse(
            self.preview_disabled(preview),
            "Mit Vibe-Agent bleibt die Vorschau deaktiviert")
        preview.click()
        self.wait_until(
            lambda: self.chat_state() == "open",
            message="Die Vorschau öffnet den echten Vibe-Assistenten nicht")
        self.assertTrue(
            self.page.locator("section[data-nv-chat-panel]").first.is_visible(),
            "Das Chat-Panel ist nicht sichtbar")
        self.assertIn(
            "Vibe-Assistent",
            self.page.locator("[data-nv-chat-title]").first.inner_text())
        self.page.wait_for_timeout(300)
        self.assertEqual(
            [], [(method, url) for method, url, _status in self.responses
                 if method == "POST" and "/api/chat" in url],
            "Die Vorschau startet eine Chat-Aktion (und damit einen Modellaufruf)")
        self.assertEqual(
            0, node.locator("[data-nv-chat-panel]").count(),
            "Die Station baut ein Chatfenster nach")
        self.assert_clean_page()

    def test_en_ticket_language_survives_a_switch_to_german(self):
        """Vor: englische UI. Aktion: Demo anlegen und auf Deutsch umstellen.

        Erwartung: Tour- und UI-Texte wechseln ins Deutsche, die gespeicherten
        englischen Tickettitel bleiben erhalten, und die Demo erklärt das.
        """
        self.set_language("en")
        button = self.open_setup_finish()
        self.assertEqual(
            1, button.count(), "Der Abschlussschritt bietet keinen Demo-Knopf an")
        self.assertEqual(
            "View demo", (button.inner_text() or "").strip(),
            "Der Demo-Knopf im Abschlussschritt ist nicht englisch beschriftet")

        self.open_home()
        self.open_demo()
        self.assertEqual("en", self.page.evaluate("() => document.documentElement.lang"))
        marker = json.loads((self.demo_dir / ".vibe" / "demo.json").read_text(
            encoding="utf-8"))
        self.assertEqual("en", marker["language"])
        english_titles = {tid: row["title"] for tid, row in self.ticket_rows().items()}
        english_log = (self.demo_dir / ".vibe" / "demo-run.log").read_text(
            encoding="utf-8")

        tour = self.start_tour()
        english_tour = tour.locator("[data-nv-tour-step='1']").first.inner_text()
        tour.locator("[data-nv-tour-close]").first.click()

        self.set_language("de")
        self.assertEqual("de", self.page.evaluate("() => document.documentElement.lang"))
        self.page.goto(self.base + "/#/project/" + DEMO_NAME)
        banner = self.page.locator("[data-nv-demo-banner]").first
        banner.wait_for(state="visible", timeout=20000)

        tour = self.start_tour()
        german_step = tour.locator("[data-nv-tour-step='1']").first
        german_tour = german_step.inner_text()
        self.assertNotEqual(english_tour, german_tour,
                            "Die Tourtexte blieben nach dem Sprachwechsel englisch")
        self.assertRegex(
            banner.inner_text() + " " + tour.inner_text(),
            r"(?i)englisch|english",
            "Die Demo erklärt nicht, dass die Tickets englisch bleiben")
        tour.locator("[data-nv-tour-close]").first.click()

        self.assertEqual(english_titles,
                         {tid: row["title"] for tid, row in self.ticket_rows().items()},
                         "Die gespeicherten Tickettitel wurden übersetzt")
        self.assertEqual(
            english_log,
            (self.demo_dir / ".vibe" / "demo-run.log").read_text(encoding="utf-8"),
            "Das gespeicherte Demo-Log wurde beim Sprachwechsel übersetzt")
        self.assert_clean_page()

    def test_tour_and_banner_do_not_overflow_at_390x844(self):
        """Vor: 390 × 844 px, Demo in DE und in EN. Aktion: Tour blättern.

        Erwartung: Banner, Tourkarte und ihre Knöpfe brechen in beiden
        Sprachen um, statt die Seite horizontal überlaufen zu lassen.
        """
        self.context.close()
        self.context = self.browser.new_context(
            viewport={"width": 390, "height": 844},
            is_mobile=True, has_touch=True)
        self.page = self.context.new_page()
        self.page.on("pageerror",
                     lambda error: self.page_errors.append(str(error)))
        self.page.on("dialog", self._on_dialog)

        def overflow():
            return self.page.evaluate("""() => {
              const bad = [];
              const sels = ['[data-nv-demo-banner]', '[data-nv-tour]',
                            '[data-nv-demo-banner] button', '[data-nv-tour] button'];
              for (const sel of sels) {
                document.querySelectorAll(sel).forEach((node) => {
                  const box = node.getBoundingClientRect();
                  if (box.width && (box.right > window.innerWidth + 1
                                    || box.left < -1)) {
                    bad.push(sel + ':' + Math.round(box.left)
                             + '..' + Math.round(box.right));
                  }
                  if (node.scrollWidth > node.clientWidth + 2) {
                    bad.push(sel + ':scroll');
                  }
                });
              }
              if (document.documentElement.scrollWidth > window.innerWidth + 2) {
                bad.push('document:scroll');
              }
              return bad;
            }""")

        # Neue Anlage je Sprache: die Demo-Texte stammen aus dem Datenpaket
        # der Anlegesprache und bleiben bei einem späteren Wechsel erhalten.
        for language in ("de", "en"):
            with self.subTest(language=language):
                self.set_language(language)
                self.post("/api/demo", {"action": "remove"})
                shutil.rmtree(self.demo_dir, ignore_errors=True)
                self.open_home()
                self.open_demo()
                self.assertEqual(
                    language,
                    self.page.evaluate("() => document.documentElement.lang"))
                marker = json.loads(
                    (self.demo_dir / ".vibe" / "demo.json").read_text(
                        encoding="utf-8"))
                self.assertEqual(language, marker["language"])

                tour = self.start_tour()
                for step in (1, 2, 3, 4, 5, 6):
                    node = tour.locator(f"[data-nv-tour-step='{step}']").first
                    node.wait_for(state="visible", timeout=20000)
                    self.assertEqual(
                        [], overflow(),
                        language + ": Horizonteller Überlauf auf Tourstation "
                        + str(step))
                    if step < 6:
                        nxt = tour.locator("[data-nv-tour-next]").first
                        self.assertTrue(
                            nxt.is_enabled(),
                            language + ": Die Tour endet bei Station "
                            + str(step) + "; Station 6 fehlt")
                        nxt.click()
                tour.locator("[data-nv-tour-close]").first.click()
        self.assert_clean_page()


if __name__ == "__main__":
    unittest.main()
