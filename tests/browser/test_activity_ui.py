"""Aktivität: Abschnitte, Läufe, Sitzungen, Fragen, Glocke und Auswertungen.

Aufruf: python3 -m unittest tests.browser.test_activity_ui -v
"""


# ===========================================================================
# Browserabnahme, Meilenstein B: Aktivität (Läufe, Fragen, Glocke)
# ===========================================================================

import http.client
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
PROJECT = "proj"
TMUX_SESSION = "vibe-" + PROJECT
QUESTION_ID = "qaaaaaaaaaaaa"
QUESTION_TEXT = "AP22-FRAGE-4711: Soll die Schaltfläche blau werden?"
QUESTION_OPTIONS = ["Ja, blau", "Nein, grau"]
FREE_QUESTION_ID = "qbbbbbbbbbbbb"
FREE_QUESTION_TEXT = "AP22-FREITEXT-4711: Wie soll die Begrüßung lauten?"
BLOCKED_ID = "AP22-BLOCK"
BLOCKED_TITLE = "Blockiertes Paket"


def free_port():
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


class AP22ActivityBrowserTest(unittest.TestCase):
    """Dashboard, Browser, Fragen-, Sessions- und Laufregister-Fixtures."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        cls.root = Path(cls.tmp.name)
        cls.project = cls.root / PROJECT
        (cls.project / ".vibe").mkdir(parents=True)
        (cls.project / ".vibe" / "project.env").write_text(
            "TYPE=generic\n", encoding="utf-8")
        (cls.project / "TICKETS.md").write_text(
            "# TICKETS — AP22 Test\n\n- [ ] AP22 Aktivität\n"
            "  Beschreibung: Test\n\n- [ ] AP22-BLOCK Blockiertes Paket\n"
            "  Beschreibung: Wartet auf Freigabe.\n"
            "  BLOCKIERT: externe Freigabe fehlt\n", encoding="utf-8")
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
        cls.questions = cls.log_dir / "questions"
        cls.questions.mkdir(parents=True)

        # Pflicht aus der Beauftragung: Die offene Frage existiert bereits
        # vor dem Start des Servers.
        cls.write_question_file(
            QUESTION_ID, QUESTION_TEXT, QUESTION_OPTIONS, free_text=True)

        cls.port = free_port()
        cls.oc_port = free_port()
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

        # Review-Fix AP22: Der fehlgeschlagene Lauf entsteht mit dem echten
        # Registerformat **vor** dem Serverstart. Die Vorlage wird je Test
        # erneut in runs.json gelegt, damit die Fälle isoliert bleiben.
        failed = subprocess.run([
            sys.executable, str(RUNS_PY), "start",
            "--runtime", str(cls.log_dir),
            "--project", str(cls.project.resolve()),
            "--name", PROJECT, "--key", PROJECT, "--agent", "vibe-agent",
            "--session", "vibe-failed-review", "--state", "failed",
        ], env=env, capture_output=True, text=True, timeout=30)
        if failed.returncode != 0:
            raise AssertionError(
                "Vorbedingung fehlgeschlagener Lauf fehlgeschlagen: "
                + failed.stdout + failed.stderr)
        runs_path = cls.log_dir / "runs.json"
        cls.failed_runs_text = runs_path.read_text(encoding="utf-8")
        cls.failed_run_id = json.loads(
            cls.failed_runs_text)["runs"][-1]["id"]
        runs_path.unlink()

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
    def write_question_file(cls, qid, text, options, free_text=True):
        path = cls.questions / f"{qid}.json"
        path.write_text(json.dumps({
            "id": qid,
            "project": PROJECT,
            "agent": "tester",
            "text": text,
            "options": options,
            "free_text": free_text,
            "created": "2026-11-20T10:00:00Z",
        }, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
        return path

    @classmethod
    def tearDownClass(cls):
        try:
            cls.browser.close()
            cls.playwright.stop()
        finally:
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
        for path in self.questions.iterdir():
            path.unlink()
        self.write_question_file(
            QUESTION_ID, QUESTION_TEXT, QUESTION_OPTIONS)
        (self.log_dir / "runs.json").unlink(missing_ok=True)
        (self.log_dir / "sessions.json").unlink(missing_ok=True)
        self.write_sessions(limit=5)
        (self.log_dir / "autonomous.json").unlink(missing_ok=True)
        self.post_language("en")
        self.page_errors = []
        self.context = self.browser.new_context(
            viewport={"width": 1400, "height": 1000})
        self.page = self.context.new_page()
        self.page.on("pageerror",
                     lambda error: self.page_errors.append(str(error)))

    def tearDown(self):
        self.page.close()
        self.context.close()
        self.kill_tmux()

    # ---------- Seeds und Helfer ----------

    def post_language(self, lang):
        body = json.dumps({"language": lang}).encode("utf-8")
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        try:
            conn.request("POST", "/api/language", body=body, headers={
                "Host": f"127.0.0.1:{self.port}", "X-Token": self.token,
                "Content-Type": "application/json"})
            response = conn.getresponse()
            return response.status, response.read().decode("utf-8", "replace")
        finally:
            conn.close()

    def write_sessions(self, limit=5):
        now = int(time.time())
        entries = [
            {
                "session": "ses_ap22_a",
                "first_seen": now - 60,
                "last_seen": now,
                "project": str(self.project.resolve()),
                "name": PROJECT,
                "run_id": "",
                "agent": "vibe-agent",
                "harness": "opencode",
            },
            {
                "session": "ses_ap22_b",
                "first_seen": now - 120,
                "last_seen": now - 30,
                "project": str(self.project.resolve()),
                "name": PROJECT,
                "run_id": "",
                "agent": "vibe-agent",
                "harness": "opencode",
            },
        ]
        (self.log_dir / "sessions.json").write_text(
            json.dumps({"limit": limit, "sessions": entries},
                       ensure_ascii=False, indent=1) + "\n",
            encoding="utf-8")

    def start_run(self):
        result = subprocess.run([
            sys.executable, str(RUNS_PY), "start",
            "--runtime", str(self.log_dir),
            "--project", str(self.project.resolve()),
            "--name", PROJECT, "--key", PROJECT, "--agent", "vibe-agent",
            "--session", TMUX_SESSION, "--state", "running",
        ], env=self.env, capture_output=True, text=True, timeout=30)
        self.assertEqual(result.returncode, 0,
                         "Vorbedingung Laufregister fehlgeschlagen: "
                         + result.stdout + result.stderr)
        result = subprocess.run(
            ["tmux", "-L", TMUX_SESSION, "new-session", "-d",
             "-s", TMUX_SESSION, "sleep", "300"],
            env=self.env, capture_output=True, text=True, timeout=15)
        self.assertEqual(result.returncode, 0,
                         "tmux-Sitzung konnte nicht angelegt werden: "
                         + result.stdout + result.stderr)
        subprocess.run(
            ["tmux", "-L", TMUX_SESSION, "set-environment",
             "-t", TMUX_SESSION, "VIBE_MANAGED", "run"],
            env=self.env, capture_output=True, text=True, timeout=15,
            check=False)

    def wait_until(self, predicate, timeout=25,
                   message="Bedingung nicht erfüllt"):
        deadline = time.time() + timeout
        while time.time() < deadline:
            if predicate():
                return
            self.page.wait_for_timeout(100)
        self.fail(message)

    def api_json(self, path):
        return self.page.evaluate(
            """async (path) => {
              const response = await fetch(path, {headers: {'Accept': 'application/json'}});
              return await response.json();
            }""", path)

    def boot(self):
        self.page.goto(self.base + "/#t=" + self.token)
        self.page.locator("main#nv-main[data-nv-view='home']").wait_for(
            state="visible", timeout=25000)

    def open_activity(self):
        self.boot()
        self.page.goto(self.base + "/#/activity")
        self.page.locator("main#nv-main[data-nv-view='activity']").wait_for(
            state="visible", timeout=25000)

    def answer_file(self, qid=QUESTION_ID):
        return self.questions / f"{qid}.answer.json"

    def runs_snapshot(self):
        return self.page.evaluate(
            """() => {
              const box = document.querySelector('[data-nv-runs]');
              if (!box) return null;
              return {
                text: box.innerText || '',
                links: Array.from(box.querySelectorAll('a'))
                  .map(link => link.getAttribute('href') || ''),
                controls: Array.from(box.querySelectorAll(
                  'button, [data-nv-action]')).map(node =>
                  (node.getAttribute('data-nv-action') || '')
                  + ' ' + (node.getAttribute('aria-label') || '')
                  + ' ' + (node.textContent || '')),
              };
            }""")

    def assert_clean_page(self):
        self.assertEqual(
            [], self.page_errors, "Die Aktivitätsansicht erzeugte JavaScript-Fehler")


class ActivitySectionsTest(AP22ActivityBrowserTest):
    def _follows(self, first, second,
                 root="main#nv-main[data-nv-view='activity']"):
        """Prüft, ob ``first`` vor ``second`` in DOM-Reihenfolge steht."""
        return self.page.evaluate("""([first, second, rootSel]) => {
            const root = document.querySelector(rootSel);
            const a = root && root.querySelector(first);
            const b = root && root.querySelector(second);
            return !!a && !!b && !!(a.compareDocumentPosition(b) & 4);
        }""", [first, second, root])

    def test_activity_sections_render(self):
        """Vorbedingung: eine offene Frage in der gemeinsamen Quelle.

        Erwartung: ``[data-nv-activity-tiles]`` → ``[data-nv-questions]`` →
        ``[data-nv-runs]`` sind sichtbar, in dieser Reihenfolge;
        ``p[data-nv-activity-sessions-hint]`` mit Link zu den Projekten,
        ``select[data-nv-questions-project]`` und ``[data-nv-questions-hint]``.
        """
        self.open_activity()
        activity = self.page.locator("main#nv-main[data-nv-view='activity']")
        activity.wait_for(state="visible", timeout=25000)
        self.page.locator(
            "[data-nv-activity-tiles] [data-nv-tile]").first.wait_for(
            state="visible", timeout=20000)
        for selector in ("[data-nv-questions]", "[data-nv-runs]"):
            locator = self.page.locator(selector)
            self.assertEqual(1, locator.count(), f"Bereich {selector} fehlt")
            locator.first.wait_for(state="visible", timeout=20000)
        # F34: Reihenfolge Kacheln → Rückfragen → Läufe.
        self.assertTrue(
            self._follows("[data-nv-activity-tiles]", "[data-nv-questions]"),
            "Die Kacheln stehen nicht vor den Rückfragen")
        self.assertTrue(
            self._follows("[data-nv-questions]", "[data-nv-runs]"),
            "Die Rückfragen stehen nicht vor den Läufen")
        # F34: Sessions-Sektion und Session-Limit wurden entfernt.
        for selector in ("[data-nv-sessions]", "[data-nv-sessions-limit]",
                         "[data-nv-limit-hint]",
                         "select[data-nv-sessions-project]"):
            self.assertEqual(
                0, activity.locator(selector).count(),
                f"F34-Absence: {selector} existiert in der Aktivität")
        # Der Projekthinweis bleibt, mit Link zu den Projekten.
        hint = activity.locator("p[data-nv-activity-sessions-hint]").first
        hint.wait_for(state="visible", timeout=20000)
        self.assertEqual(1, hint.locator("a").count(),
                         "Der Sitzungshinweis nennt die Projekte nicht")
        # F34: Rückfragen zeigen den Projektfilter und den Hint.
        questions = activity.locator("[data-nv-questions]")
        self.assertEqual(
            1, questions.locator("select[data-nv-questions-project]").count(),
            "Die Projektauswahl der Rückfragen fehlt")
        self.assertEqual(
            1, activity.locator("[data-nv-questions-hint]").count(),
            "Der Rückfragen-Hint [data-nv-questions-hint] fehlt")
        self.assert_clean_page()


class RunsTest(AP22ActivityBrowserTest):
    def test_runs_lists_a_live_run_with_link(self):
        """Vorbedingung: laufender Lauf im Register.

        Erwartung: ``[data-nv-runs]`` nennt ``proj`` und bietet einen
        Link/Knopf zur Ausgabe des Projekts.
        """
        self.start_run()
        self.open_activity()
        runs = self.page.locator("[data-nv-runs]")
        runs.wait_for(state="visible", timeout=20000)
        self.wait_until(
            lambda: PROJECT in runs.inner_text(),
            timeout=20,
            message="Der laufende Lauf erscheint nicht in der Läufe-Liste")
        snapshot = self.runs_snapshot()
        targets = [
            href for href in snapshot["links"]
            if PROJECT in href or "output" in href
        ]
        controls = [
            text for text in snapshot["controls"]
            if re.search(r"output|ausgabe|open|öffnen|lauf", text, re.I)
        ]
        self.assertTrue(
            targets or controls,
            "Die Läufe-Zeile bietet keinen Link/Knopf zur Ausgabe: "
            + repr(snapshot))
        self.assert_clean_page()

    def test_runs_empty_state_without_registry(self):
        """Vorbedingung: kein Lauf im Register.

        Erwartung: ein sichtbarer, nichtleerer Leerzustand ohne Projektlink.
        """
        self.open_activity()
        runs = self.page.locator("[data-nv-runs]")
        runs.wait_for(state="visible", timeout=20000)
        self.assertTrue((runs.inner_text() or "").strip(),
                        "Die Läufe-Liste zeigt ohne Register keinen Leerzustand")
        snapshot = self.runs_snapshot()
        self.assertEqual(
            [], [href for href in snapshot["links"] if PROJECT in href],
            "Ohne Lauf erscheint dennoch ein Projektlink: " + repr(snapshot))
        self.assert_clean_page()


class SessionsTest(AP22ActivityBrowserTest):
    def test_session_limit_moved_to_project_settings(self):
        """(a) F34-Absence: kein Sessions-Bereich in der Aktivität;
        (b) F34-Vertragsprüfung: Limit speichern + Reload in den
        Projekteinstellungen.

        Aktion: ``nav[data-nv-navs]`` → Home, Projektkarte
        ``a[data-nv-action='open-project']`` → Tab ``settings``,
        ``input[data-nv-session-limit]`` mit ``7`` speichern.
        Erwartung: ``/api/sessions?name=proj`` liefert ``limit=7``; nach
        Reload steht ``7`` im Eingabefeld.
        """
        # (a) Aktivität: Sessions/Limit/Projektfilter sind entfallen.
        self.open_activity()
        activity = self.page.locator("main#nv-main[data-nv-view='activity']")
        activity.wait_for(state="visible", timeout=25000)
        for selector in ("[data-nv-sessions]", "[data-nv-sessions-limit]",
                         "[data-nv-limit-hint]",
                         "select[data-nv-sessions-project]"):
            self.assertEqual(
                0, activity.locator(selector).count(),
                f"F34-Absence: {selector} existiert in der Aktivität")
        self.assert_clean_page()

        # (b) Echte Prüfung: Limit in den Projekteinstellungen.
        self.page.locator(
            "nav[data-nv-navs] button[data-nv-nav='home']").first.click()
        self.page.locator("main#nv-main[data-nv-view='home']").wait_for(
            state="visible", timeout=25000)
        self.page.locator(
            f"article[data-nv-project='{PROJECT}']"
            " a[data-nv-action='open-project']").first.wait_for(
            state="visible", timeout=20000)
        self.page.locator(
            f"article[data-nv-project='{PROJECT}']"
            " a[data-nv-action='open-project']").first.click()
        self.page.locator("main#nv-main[data-nv-view='project']").wait_for(
            state="visible", timeout=25000)
        settings_tab = self.page.locator("button[data-nv-ptab='settings']")
        settings_tab.wait_for(state="visible", timeout=20000)
        settings_tab.first.click()
        section = self.page.locator("[data-nv-psection='session-limit']").first
        section.wait_for(state="visible", timeout=20000)
        limit_input = section.locator("input[data-nv-session-limit]").first
        limit_input.wait_for(state="visible", timeout=20000)
        limit_input.fill("7")
        section.locator("[data-nv-action='session-limit-save']").first.click()
        self.wait_until(
            lambda: self.api_json(
                f"/api/sessions?name={PROJECT}").get("limit") == 7,
            timeout=20,
            message="Das Session-Limit wurde nicht gespeichert")
        self.assert_clean_page()

        # Reload: Wert wieder angezeigt.
        self.page.reload()
        self.page.locator("main#nv-main[data-nv-view='project']").wait_for(
            state="visible", timeout=25000)
        section = self.page.locator("[data-nv-psection='session-limit']").first
        section.wait_for(state="visible", timeout=20000)
        limit_input = section.locator("input[data-nv-session-limit]").first
        limit_input.wait_for(state="visible", timeout=20000)
        self.wait_until(
            lambda: (limit_input.input_value() or "").strip() == "7",
            timeout=20,
            message="Das Session-Limit ging beim Reload verloren: "
                    + repr(limit_input.input_value()))
        self.assertEqual(
            7, self.api_json(f"/api/sessions?name={PROJECT}").get("limit"),
            "Das Session-Limit ist serverseitig nicht mehr 7")
        self.assert_clean_page()


class QuestionsTest(AP22ActivityBrowserTest):
    def test_question_option_answer(self):
        """Vorbedingung: offene Frage mit zwei Optionen.

        Aktion: ``[data-nv-answer="1"]`` klicken.
        Erwartung: Antwortdatei mit ``option=0`` und ``option_text``; die
        Frage verschwindet oder ist als beantwortet markiert.
        """
        self.open_activity()
        first = self.page.locator("[data-nv-answer='1']")
        first.wait_for(state="visible", timeout=20000)
        self.assertEqual(
            1, self.page.locator("[data-nv-answer='2']").count(),
            "Die zweite Auswahlmöglichkeit fehlt")
        first.click()
        self.wait_until(
            lambda: self.answer_file().is_file(),
            timeout=20,
            message="Die gewählte Antwort wurde nicht gespeichert")
        answer = json.loads(self.answer_file().read_text(encoding="utf-8"))
        self.assertEqual(0, answer.get("option"), answer)
        self.assertEqual("Ja, blau", answer.get("option_text"), answer)

        def answered():
            if self.page.locator("[data-nv-answer]").count() == 0:
                return True
            return re.search(
                r"beantwortet|answered",
                self.page.locator("[data-nv-questions]").inner_text(),
                re.I) is not None

        self.wait_until(
            answered, timeout=20,
            message="Die beantwortete Frage bleibt unmarkiert stehen")
        self.assert_clean_page()

    def test_question_free_text_answer(self):
        """Vorbedingung: offene Frage ohne Optionen.

        Aktion: ``input[data-nv-answer-field]`` füllen,
        ``button[data-nv-answer-send]`` klicken.
        Erwartung: Antwortdatei mit ``text``; die Frage verschwindet
        (``article[data-nv-question-id]`` == 0).
        """
        for path in self.questions.iterdir():
            path.unlink()
        self.write_question_file(
            FREE_QUESTION_ID, FREE_QUESTION_TEXT, [], free_text=True)
        self.open_activity()
        card = self.page.locator(
            f"[data-nv-questions] article[data-nv-question-id='{FREE_QUESTION_ID}']").first
        card.wait_for(state="visible", timeout=20000)
        field = card.locator("input[data-nv-answer-field]").first
        field.wait_for(state="visible", timeout=20000)
        field.fill("Herzlich willkommen")
        card.locator("button[data-nv-answer-send]").first.click()
        path = self.answer_file(FREE_QUESTION_ID)
        self.wait_until(
            lambda: path.is_file(),
            timeout=20,
            message="Die Freitext-Antwort wurde nicht gespeichert")
        answer = json.loads(path.read_text(encoding="utf-8"))
        self.assertIsNone(answer.get("option"), answer)
        self.assertEqual("Herzlich willkommen", answer.get("text"), answer)
        self.wait_until(
            lambda: self.page.locator(
                f"[data-nv-questions]"
                f" article[data-nv-question-id='{FREE_QUESTION_ID}']").count() == 0,
            timeout=20,
            message="Die beantwortete Frage ist in der Aktivität noch sichtbar")
        self.assert_clean_page()

    def test_second_answer_is_rejected_with_message(self):
        """Vorbedingung: Die Frage ist bereits durch einen anderen Client
        beantwortet, wird aber noch angezeigt.

        Aktion: Eine Auswahl anklicken.
        Erwartung: Der Fehler liegt INLINE in ``[data-nv-question-error]``
        (F34: kein Toast); die Antwortdatei und die Karte bleiben unverändert.
        """
        self.open_activity()
        self.page.locator("[data-nv-answer='1']").wait_for(
            state="visible", timeout=20000)
        original = {
            "option": 0,
            "option_text": "Ja, blau",
            "text": "",
            "at": "2026-11-20T10:01:00Z",
            "by": "web",
        }
        self.answer_file().write_text(
            json.dumps(original, ensure_ascii=False, indent=1) + "\n",
            encoding="utf-8")
        # F34: Klick, während die beantwortete Karte noch angezeigt wird.
        self.page.locator("[data-nv-answer='2']").click()
        error = self.page.locator("[data-nv-question-error]").first
        self.wait_until(
            lambda: error.count() == 1 and error.first.is_visible()
            and (error.first.inner_text() or "").strip(),
            timeout=20,
            message="Der Inline-Fehler [data-nv-question-error] fehlt oder "
                    "ist leer")
        error_text = (error.first.inner_text() or "").strip()
        self.assertNotIn(
            error_text,
            self.page.locator("#nv-toasts").inner_text() or "",
            "Der Inline-Fehler [data-nv-question-error] soll kein Toast sein")
        self.assertEqual(
            original,
            json.loads(self.answer_file().read_text(encoding="utf-8")),
            "Die zweite Antwort hat die erste überschrieben")
        self.assertEqual(
            1, self.page.locator(
                f"article[data-nv-question-id='{QUESTION_ID}']").count(),
            "Die beantwortete Karte sollte bei Fehler angezeigt bleiben")
        self.assert_clean_page()


class BellTest(AP22ActivityBrowserTest):
    def run_row_info(self):
        """Gibt ``(text, href)`` einer bellen Live-Zeile zurück, die einen
        ``a[href*=output]``-Link und das Projekt im Zeilentext hat."""
        return self.page.evaluate("""([project]) => {
            const row = Array.from(document.querySelectorAll(
                'div.nv-bell-row.nv-bell-live')).find(node => {
                const link = node.querySelector('a[href*="output"]');
                return link && (node.textContent || '').includes(project);
            });
            if (!row) return null;
            const link = row.querySelector('a[href*="output"]');
            return {text: row.textContent || '',
                    href: link ? (link.getAttribute('href') || '') : ''};
        }""", [PROJECT])

    def test_bell_counts_links_and_updates_after_answer(self):
        """Vorbedingung: eine offene Frage, ein laufender Lauf und ein
        blockiertes Paket.

        Erwartung: Zähler sichtbar (≥ 1); eine Live-Zeile nennt die
        Fragetext und das Projekt (F34: Frage ist kein Link mehr, sondern
        ``button[data-nv-live-question-open]``); die Lauf-Zeile bietet
        ``a.nv-bell-link`` mit nichtleerem Ziel auf ``output``; nach der
        Antwort verlässt die Frage die Live-Zeilen. Das Antwort-Toast
        („Antwort gespeichert.“) bleibt flüchtig: es entsteht kein
        gespeicherter Glocken-Eintrag, der Zähler zählt nur noch die
        verbleibenden Live-Zeilen (laufender Lauf und blockiertes Paket).
        """
        self.start_run()
        self.open_activity()
        self.page.locator("[data-nv-answer='1']").wait_for(
            state="visible", timeout=20000)
        self.page.goto(self.base + "/#/")
        self.page.locator("main#nv-main[data-nv-view='home']").wait_for(
            state="visible", timeout=25000)

        badge = self.page.locator("span[data-nv-bell-count]").first
        self.wait_until(
            lambda: badge.is_visible()
            and re.search(r"\d+", badge.inner_text() or "") is not None,
            timeout=20,
            message="Der Glocken-Zähler bleibt trotz offener Frage verborgen")
        initial = int(re.search(r"\d+", badge.inner_text()).group(0))
        self.assertGreaterEqual(initial, 1,
                                "Der Glocken-Zähler ist kleiner als 1")

        self.page.locator("button[data-nv-bell]").click()
        panel = self.page.locator("[data-nv-bell-panel]")
        panel.wait_for(state="visible", timeout=20000)

        # Die offene Frage: Zeile nennt Fragetext und Projekt, hat keinen Link
        # (F34: Antwort via [data-nv-live-question-open] in der Live-Zeile).
        question_row = panel.locator(
            "div.nv-bell-row.nv-bell-live").filter(has_text=QUESTION_TEXT).first
        self.assertEqual(1, question_row.count(),
                         "Die offene Frage ist im Ausklapp nicht vorhanden")
        self.assertIn(QUESTION_TEXT, question_row.inner_text(),
                      "Die Frage-Zeile nennt die offene Frage nicht")
        self.assertIn(PROJECT, question_row.inner_text(),
                      "Die Frage-Zeile nennt das Projekt nicht")
        self.assertEqual(
            1, question_row.locator("[data-nv-live-question-open]").count(),
            "Der Live-Eintrag der Frage bietet den Antworten-Knopf")
        self.assertEqual(
            0, question_row.locator("a.nv-bell-link").count(),
            "Die Frage ist im Ausklapp (F34) nicht verlinkt, sondern ein "
            "Antworten-Knopf")

        # Der laufende Lauf: Zeile nennt das Projekt, Link hat nichtleeres
        # Ziel auf die Ausgabe.
        info = self.run_row_info()
        self.assertIsNotNone(
            info, "Der laufende Lauf ist im Ausklapp nicht verlinkt")
        self.assertIn(PROJECT, info["text"],
                      "Die Lauf-Zeile nennt das Projekt nicht")
        self.assertIn("output", info["href"],
                      "Der Link des Laufes zeigt nicht auf den Ausgab-Tab")
        self.assertTrue(info["href"].strip(),
                        "Der Lauf-Link hat kein Ziel")

        self.page.goto(self.base + "/#/activity")
        self.page.locator("main#nv-main[data-nv-view='activity']").wait_for(
            state="visible", timeout=25000)
        self.page.locator("[data-nv-answer='1']").wait_for(
            state="visible", timeout=20000)
        self.page.locator("[data-nv-answer='1']").click()
        self.wait_until(
            lambda: self.answer_file().is_file(),
            timeout=20,
            message="Die Frage wurde nicht beantwortet")
        self.page.goto(self.base + "/#/")
        self.page.locator("main#nv-main[data-nv-view='home']").wait_for(
            state="visible", timeout=25000)

        def question_row_gone():
            return panel.locator(
                "div.nv-bell-row.nv-bell-live").filter(
                    has_text=QUESTION_TEXT).count() == 0

        self.wait_until(
            question_row_gone, timeout=25,
            message="Der Live-Eintrag der beantworteten Frage ist nicht "
                    "verschwunden")
        # Das Antwort-Toast ist eine Routine-Bestätigung und bleibt
        # flüchtig: kein gespeicherter Eintrag, kein Zähler-Anteil. Der
        # Zähler entspricht danach nur den verbleibenden Live-Zeilen.
        stored = self.page.evaluate(
            "() => JSON.parse(localStorage.getItem('nv-notifications') || '[]')")
        self.assertEqual(
            [], stored,
            "Das Antwort-Toast 'Antwort gespeichert.' darf nicht in der "
            "Glocke gespeichert werden: " + repr(stored))
        badge = self.page.locator("span[data-nv-bell-count]")
        self.assertEqual(
            1, badge.count(), "Der Glocken-Zähler fehlt nach der Antwort")
        badge = badge.first
        self.wait_until(
            lambda: badge.is_visible(), timeout=20,
            message="Der Glocken-Zähler bleibt nach der Antwort verborgen")

        def counter_value():
            match = re.search(r"\d+", badge.inner_text() or "")
            return int(match.group(0)) if match else None

        def expected_count():
            return self.page.evaluate("""() => {
              const unread = (window.NV && typeof NV.notifications === 'function'
                ? NV.notifications() : []).filter(e => !e.read).length;
              const live = document.querySelectorAll(
                '[data-nv-bell-panel] [data-nv-live-item]').length;
              return unread + live;
            }""")

        self.wait_until(
            lambda: counter_value() == expected_count(),
            timeout=20,
            message="Der Glocken-Zähler zählt nach der Antwort nicht "
                    "gespeicherte ungelesene Einträge plus sichtbare "
                    "Live-Zeilen (gesehen: " + repr(badge.inner_text())
                    + ")")
        self.assertGreaterEqual(
            expected_count(), 1,
            "Nach der Antwort fehlen die verbleibenden Live-Zeilen")
        self.assert_clean_page()


class ReviewActivityParityTest(AP22ActivityBrowserTest):
    """Review-Fix AP22: Glocke, Kacheln und Stop decken den Vertrag ab.

    Verbindliche DOM-Hooks dieser Runde (der Vertrag nennt die Inhalte, aber
    keine Zeilen-/Kachelnamen; die Fix-Runde setzt genau diese Namen um)::

        [data-nv-bell-count]                        Zähler (Bestand)
        [data-nv-bell-panel]                        Ausklapp (Bestand)
        a[href*="/work"] im Panel                   blockiertes Paket
        a[href*="/output"] im Panel                 fehlgeschlagener Lauf
        [data-nv-tile="running|questions|blocked"]  Zusammenfassungs-Kacheln
        [data-nv-run="<projekt>"]                   Laufzeile
        [data-nv-action="stop-run"]                 Stop in der Laufzeile
        [data-nv-confirm] oder window.confirm()     optionale Stop-Bestätigung

    Die Glocke zählt drei Quellen: offene Fragen, blockierte Pakete
    (``BLOCKIERT:`` in TICKETS.md) und fehlgeschlagene Läufe
    (``runs.json``, Zustand ``failed``). Blockierte Pakete verlinken auf den
    Arbeits-Tab, fehlgeschlagene Läufe auf die Ausgabe. Der Test nimmt eine
    vorhandene Stop-Bestätigung an, erzwingt aber keine bestimmte Bauform;
    verbindlich ist der Stop-Hook in der Zeile.
    """

    def setUp(self):
        super().setUp()
        (self.log_dir / "runs.json").write_text(
            self.failed_runs_text, encoding="utf-8")
        self.page.on("dialog", lambda dialog: dialog.accept())

    def latest_run_state(self):
        data = json.loads(
            (self.log_dir / "runs.json").read_text(encoding="utf-8"))
        for record in reversed(data.get("runs") or []):
            if record.get("name") == PROJECT:
                return str(record.get("state") or "")
        return None

    def bell_count(self):
        badge = self.page.locator("span[data-nv-bell-count]")
        if badge.count() == 0 or not badge.first.is_visible():
            return 0
        match = re.search(r"\d+", badge.first.inner_text() or "")
        return int(match.group(0)) if match else 0

    def wait_bell_count(self, expected, timeout=25):
        """Wartet auf den Glocken-Zähler und nennt den echten Istwert."""
        deadline = time.time() + timeout
        while time.time() < deadline:
            if self.bell_count() == expected:
                return
            self.page.wait_for_timeout(100)
        self.fail("Die Glocke zählt nicht die erwarteten Quellen (erwartet "
                  + str(expected) + ", gesehen " + str(self.bell_count())
                  + ")")

    def confirm_stop_if_shown(self):
        """Nimmt eine optionale Stop-Bestätigung an (Dialog oder Inline)."""
        for root in (self.page.locator("[data-nv-confirm]"),
                     self.page.locator("[role='dialog']")):
            if not root.count():
                continue
            confirm = root.locator("button").filter(
                has_text=re.compile(r"stopp|stop|ja|yes|bestätig|bestaetig",
                                    re.I)).first
            if confirm.count() and confirm.is_visible():
                confirm.click()
                return

    def activity_tile_value(self, name):
        tile = self.page.locator(f"[data-nv-tile='{name}']").first
        self.wait_until(
            lambda: tile.count() == 1 and tile.is_visible(),
            timeout=20,
            message=f"Die Zusammenfassungs-Kachel {name!r} fehlt")
        text = tile.inner_text() or ""
        match = re.search(r"\d+", text)
        self.assertIsNotNone(
            match, f"Kachel {name!r} zeigt keine Zahl: {text!r}")
        return int(match.group(0))

    def test_bell_counts_questions_blocked_and_failed_with_links(self):
        """Vorbedingung: eine offene Frage, ein ``BLOCKIERT:``-Paket und ein
        fehlgeschlagener Lauf im Register.

        Erwartung: Der Glocken-Zähler ist 3; der Ausklapp nennt alle drei
        Quellen (F34: Live-Zeilen ``div.nv-bell-row.nv-bell-live``). Das
        blockierte Paket: Zeile nennt ``Blocked: <id>`` und bietet
        ``a.nv-bell-link`` → ``/work``; der fehlgeschlagene Lauf: Zeile
        nennt das Projekt und ``a.nv-bell-link`` → ``/output``; die Frage:
        Zeile nennt die Frage und bietet ``button[data-nv-live-question-open]``
        (kein ``a.nv-bell-link``). Nach der Antwort verlässt die Frage die
        Live-Zeilen; das Antwort-Toast bleibt flüchtig und legt keinen
        gespeicherten Glocken-Eintrag an.
        """
        self.boot()
        self.wait_bell_count(3)
        self.page.locator("button[data-nv-bell]").click()
        panel = self.page.locator("[data-nv-bell-panel]")
        panel.wait_for(state="visible", timeout=20000)
        text = panel.inner_text()
        for needle in (QUESTION_TEXT, BLOCKED_ID, self.failed_run_id):
            with self.subTest(needle=needle):
                self.assertIn(needle, text,
                              f"Der Glocken-Ausklapp nennt {needle!r} nicht")

        blocked_row = panel.locator("div.nv-bell-row.nv-bell-live").filter(
            has_text=BLOCKED_ID).first
        self.assertEqual(
            1, blocked_row.count(),
            "Das blockierte Paket ist im Ausklapp nicht vorhanden")
        blocked_link = blocked_row.locator("a.nv-bell-link").first
        self.assertEqual(
            1, blocked_link.count(),
            "Das blockierte Paket hat im Ausklapp keinen Live-Link")
        self.assertIn(
            "/work", blocked_link.get_attribute("href") or "",
            "Der Link des blockierten Pakets zeigt nicht auf den Arbeits-Tab")

        failed_row = panel.locator("div.nv-bell-row.nv-bell-live").filter(
            has_text=self.failed_run_id).first
        self.assertEqual(
            1, failed_row.count(),
            "Der fehlgeschlagene Lauf ist im Ausklapp nicht vorhanden")
        self.assertIn(
            PROJECT, failed_row.inner_text(),
            "Die Lauf-Zeile nennt das Projekt nicht")
        failed_link = failed_row.locator("a.nv-bell-link").first
        self.assertEqual(
            1, failed_link.count(),
            "Der fehlgeschlagene Lauf hat im Ausklapp keinen Live-Link")
        self.assertIn(
            "output", failed_link.get_attribute("href") or "",
            "Der Link des fehlgeschlagenen Laufes zeigt nicht auf die Ausgabe")

        question_row = panel.locator("div.nv-bell-row.nv-bell-live").filter(
            has_text=QUESTION_TEXT).first
        self.assertEqual(
            1, question_row.count(),
            "Die offene Frage ist im Ausklapp nicht vorhanden")
        self.assertEqual(
            1, question_row.locator("[data-nv-live-question-open]").count(),
            "Der Live-Eintrag der Frage bietet den Antworten-Knopf")
        self.assertEqual(
            0, question_row.locator("a.nv-bell-link").count(),
            "Die Frage ist im Ausklapp (F34) nicht verlinkt, sondern ein "
            "Antworten-Knopf")

        self.page.goto(self.base + "/#/activity")
        self.page.locator("main#nv-main[data-nv-view='activity']").wait_for(
            state="visible", timeout=25000)
        self.page.locator("[data-nv-answer='1']").wait_for(
            state="visible", timeout=20000)
        self.page.locator("[data-nv-answer='1']").click()
        self.wait_until(lambda: self.answer_file().is_file(), timeout=20,
                        message="Die Frage wurde nicht beantwortet")
        self.page.goto(self.base + "/#/")
        self.page.locator("main#nv-main[data-nv-view='home']").wait_for(
            state="visible", timeout=25000)
        # Die beantwortete Frage verlässt die Live-Einträge; das Antwort-
        # Toast ist flüchtig und ersetzt sie nicht als gespeicherter Eintrag.
        def question_row_gone():
            return self.page.locator(
                "div.nv-bell-row.nv-bell-live").filter(
                    has_text=QUESTION_TEXT).count() == 0

        self.wait_until(
            question_row_gone, timeout=25,
            message="Der Live-Eintrag der beantworteten Frage ist nicht "
                    "verschwunden")
        self.assert_clean_page()

    def test_activity_summary_tiles_show_running_questions_and_blocked(self):
        """Vorbedingung: dieselbe Fixture wie der Glocken-Fall (kein laufender
        Lauf, eine Frage, ein blockiertes Paket).

        Erwartung: Die Kacheln ``running=0``, ``questions=1``, ``blocked=1``
        sind sichtbar und zeigen die Zahlen.
        """
        self.open_activity()
        expected = {"running": 0, "questions": 1, "blocked": 1}
        for name, value in expected.items():
            with self.subTest(tile=name):
                self.assertEqual(
                    value, self.activity_tile_value(name),
                    f"Kachel {name!r} zeigt nicht die erwartete Anzahl")
        self.assert_clean_page()

    def test_run_row_offers_stop_and_stops_the_run(self):
        """Vorbedingung: ein laufender Attrappen-Lauf mit markierter
        tmux-Sitzung im Register.

        Aktion: ``[data-nv-action="stop-run"]`` in der Zeile
        ``[data-nv-run="proj"]`` klicken.
        Erwartung: Der Registereintrag endet im Zustand ``stopped`` und
        ``/api/run-state`` meldet nicht mehr ``running``.
        """
        self.start_run()
        self.open_activity()
        row = self.page.locator(f"[data-nv-run='{PROJECT}']")
        self.wait_until(
            lambda: row.count() == 1 and row.first.is_visible(),
            timeout=20,
            message="Die Laufzeile [data-nv-run] fehlt")
        stop = row.locator("[data-nv-action='stop-run']")
        self.assertEqual(1, stop.count(),
                         "Die Laufzeile bietet keinen Stop-Knopf")
        stop.first.click()
        self.page.wait_for_timeout(300)
        self.confirm_stop_if_shown()
        self.wait_until(
            lambda: self.latest_run_state() == "stopped", timeout=25,
            message="Der Lauf wurde nicht auf 'stopped' gesetzt: "
                    + repr(self.latest_run_state()))
        self.assertFalse(
            self.api_json(f"/api/run-state?name={PROJECT}").get("running"),
            "Die Lauf-Pille meldet nach dem Stop weiterhin einen Lauf")
        self.assert_clean_page()


# ===========================================================================
# Browserabnahme: Aktivität (Kacheln, Rückfragen, Läufe) und Auswertungen
# ===========================================================================

import http.client
import json
import os
import socket
import sqlite3
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

if not _BROWSERS:
    _DEFAULT = Path.home() / ".cache" / "ms-playwright"
    if _DEFAULT.is_dir():
        os.environ["PLAYWRIGHT_BROWSERS_PATH"] = str(_DEFAULT)

from playwright.sync_api import sync_playwright  # noqa: E402

if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))
from vibe import vibe_questions  # noqa: E402  (Import nach sys.path-Anpassung)

QUESTION_TEXT_f34 = "F34-Rückfrage 4711: Soll die Schaltfläche blau werden?"
FREE_TEXT_QUESTION = "F34-FREITEXT 4711: Wie soll die Begrüßung lauten?"

DDL_V2 = """
CREATE TABLE `session_v2` (
  `id` text PRIMARY KEY,
  `project_id` text NOT NULL,
  `workspace_id` text,
  `parent_id` text,
  `fork_session_id` text,
  `fork_boundary` text,
  `slug` text NOT NULL,
  `directory` text NOT NULL,
  `path` text,
  `title` text,
  `version` text NOT NULL,
  `share_url` text,
  `summary_additions` integer,
  `summary_deletions` integer,
  `summary_files` integer,
  `summary_diffs` text,
  `metadata` text,
  `cost` real DEFAULT 0 NOT NULL,
  `tokens_input` integer DEFAULT 0 NOT NULL,
  `tokens_output` integer DEFAULT 0 NOT NULL,
  `tokens_reasoning` integer DEFAULT 0 NOT NULL,
  `tokens_cache_read` integer DEFAULT 0 NOT NULL,
  `tokens_cache_write` integer DEFAULT 0 NOT NULL,
  `revert` text,
  `permission` text,
  `agent` text,
  `model` text,
  `time_created` integer NOT NULL,
  `time_updated` integer NOT NULL,
  `time_compacting` integer,
  `time_archived` integer,
  `time_suspended` integer,
  `resume_attempts` integer DEFAULT 0 NOT NULL,
  `time_idle` integer,
  `time_viewed` integer,
  `idle_outcome` text
);
CREATE TABLE "session_message" (
  `id` text PRIMARY KEY,
  `session_id` text NOT NULL,
  `type` text NOT NULL,
  `seq` integer NOT NULL,
  `time_created` integer NOT NULL,
  `time_updated` integer NOT NULL,
  `data` text NOT NULL
);
"""


class F34ActivityEvalsBrowserTest(unittest.TestCase):
    """Dashboard, Browser, opencode-DB, Laufregister-, Rückfragen-Fixture."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        cls.root = Path(cls.tmp.name)
        cls.project = cls.root / PROJECT
        (cls.project / ".vibe").mkdir(parents=True)
        (cls.project / ".vibe" / "project.env").write_text(
            "TYPE=generic\n", encoding="utf-8")
        (cls.project / "TICKETS.md").write_text(
            "# TICKETS — F34 Test\n\n- [ ] F34-TEST WP zum Test\n"
            "  Beschreibung: WP, das durch die Browser-Tests verwendet wird.\n",
            encoding="utf-8")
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
        cls.questions = cls.log_dir / "questions"
        cls.questions.mkdir(parents=True)

        # opencode-Datenbank mit bekanntem Verbrauch: 1 Mio. In
        # (400k + 600k Cache), 0,5 Mio. Out (300k + 200k Reasoning).
        cls.db = cls.root / "opencode.db"
        con = sqlite3.connect(str(cls.db))
        con.executescript(DDL_V2)
        now = int(time.time())
        con.execute(
            "insert into session_v2 (id, project_id, slug, directory, title,"
            " version, agent, model, time_created, time_updated)"
            " values (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            ("ses_f34_a", "proj", "slug-a", str(cls.project),
             "F34-TEST WP zum Test", "2.1.4", "coding-agent",
             json.dumps({"id": "model-a", "providerID": "opencode"}),
             now, now))
        con.execute(
            "insert into session_message (id, session_id, type, seq,"
            " time_created, time_updated, data) values (?, ?, ?, ?, ?, ?, ?)",
            ("msg_f34_a", "ses_f34_a", "assistant", 1, now, now,
             json.dumps({
                 "agent": "coding-agent",
                 "model": {"id": "model-a", "providerID": "opencode"},
                 "tokens": {
                     "input": 400000,
                     "output": 300000,
                     "reasoning": 200000,
                     "cache": {"read": 600000, "write": 0},
                 },
             })))
        con.commit()
        con.close()

        cls.port = free_port()
        cls.oc_port = free_port()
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
            "VIBE_OPENCODE_DB": str(cls.db),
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

        status, body = cls.post_json("/api/language", {"language": "de"})
        if status != 200:
            raise AssertionError(
                "Sprache konnte nicht auf de gesetzt werden: " + body)

        cls.playwright = sync_playwright().start()
        cls.browser = cls.playwright.chromium.launch(headless=True)

    @classmethod
    def tearDownClass(cls):
        try:
            cls.browser.close()
            cls.playwright.stop()
        finally:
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
        for path in self.questions.iterdir():
            path.unlink()
        self.question_id = vibe_questions.create(
            self.log_dir, project=PROJECT, agent="tester",
            text=QUESTION_TEXT_f34, options=list(QUESTION_OPTIONS), free_text=True)
        self.page_errors = []
        self.context = self.browser.new_context(
            viewport={"width": 1400, "height": 1000})
        self.page = self.context.new_page()
        self.page.on("pageerror",
                     lambda error: self.page_errors.append(str(error)))

    def tearDown(self):
        self.page.close()
        self.context.close()
        self.kill_tmux()

    # ---------- Helpers ----------

    def answer_file(self, qid=None):
        return self.questions / ((qid or self.question_id) + ".answer.json")

    def wait_until(self, predicate, timeout=25,
                   message="Bedingung nicht erfüllt"):
        deadline = time.time() + timeout
        while time.time() < deadline:
            if predicate():
                return
            self.page.wait_for_timeout(100)
        self.fail(message)

    def api_json(self, path):
        # Absolute URL: Der Page-Load steht zum Zeitpunkt des ersten
        # Aufrufs noch nicht zur Verfügung (about:blank); die Cookies des
        # Browsers authentifizieren die Anfragen danach.
        return self.page.evaluate(
            """async (url) => {
              const response = await fetch(url, {headers: {'Accept': 'application/json'}});
              return await response.json();
            }""", self.base + path)

    def assert_clean_page(self):
        self.assertEqual(
            [], self.page_errors,
            "Die Auswertungsseite erzeugte JavaScript-Fehler")

    def boot(self):
        self.page.goto(self.base + "/#t=" + self.token)
        self.page.locator("main#nv-main[data-nv-view='home']").wait_for(
            state="visible", timeout=25000)

    def open_activity(self):
        self.boot()
        self.page.goto(self.base + "/#/activity")
        self.page.locator("main#nv-main[data-nv-view='activity']").wait_for(
            state="visible", timeout=25000)

    def open_evaluations(self, tab=None):
        self.boot()
        hash_ = "/#/evaluations" if tab is None else "/#/evaluations/" + tab
        self.page.goto(self.base + hash_)
        self.page.locator("main#nv-main[data-nv-view='evaluations']").wait_for(
            state="visible", timeout=25000)

    def expand_cost_months(self):
        """Klappt alle Monatsgruppen der Kosten-Detailansicht auf.

        Seit GH-275 liegen die Paketzeilen unter aufklappbaren Monatsgruppen
        (``button[data-nv-cost-month-expand]``). Das Detail wird asynchron
        nachgeladen; der Helfer wartet deshalb begrenzt auf die erste Gruppe,
        bevor er die Gruppen öffnet.
        """
        self.wait_until(
            lambda: self.page.locator(
                "button[data-nv-cost-month-expand]").count() >= 1,
            timeout=25,
            message="Keine Monatsgruppe in der Kosten-Detailansicht: "
                    "button[data-nv-cost-month-expand] erschien nicht")
        for _ in range(12):
            toggle = self.page.locator(
                "button[data-nv-cost-month-expand][aria-expanded='false']").first
            if toggle.count() == 0:
                return
            toggle.click()
            self.page.wait_for_timeout(100)
        self.fail("Monatsgruppen ließen sich nicht vollständig aufklappen")

    @classmethod
    def post_json(cls, path, body):
        conn = http.client.HTTPConnection("127.0.0.1", cls.port, timeout=10)
        try:
            conn.request("POST", path,
                         body=json.dumps(body).encode("utf-8"), headers={
                             "Host": f"127.0.0.1:{cls.port}",
                             "X-Token": cls.token,
                             "Content-Type": "application/json"})
            response = conn.getresponse()
            return response.status, response.read().decode("utf-8", "replace")
        finally:
            conn.close()

    # ---------- Fixtures ----------

    def start_run(self):
        result = subprocess.run([
            sys.executable, str(RUNS_PY), "start",
            "--runtime", str(self.log_dir),
            "--project", str(self.project.resolve()),
            "--name", PROJECT, "--key", PROJECT, "--agent", "vibe-agent",
            "--session", TMUX_SESSION, "--state", "running",
        ], env=self.env, capture_output=True, text=True, timeout=30)
        self.assertEqual(result.returncode, 0,
                         "Vorbedingung Laufregister fehlgeschlagen: "
                         + result.stdout + result.stderr)
        result = subprocess.run(
            ["tmux", "-L", TMUX_SESSION, "new-session", "-d",
             "-s", TMUX_SESSION, "sleep", "300"],
            env=self.env, capture_output=True, text=True, timeout=15)
        self.assertEqual(result.returncode, 0,
                         "tmux-Sitzung konnte nicht angelegt werden: "
                         + result.stdout + result.stderr)
        subprocess.run(
            ["tmux", "-L", TMUX_SESSION, "set-environment",
             "-t", TMUX_SESSION, "VIBE_MANAGED", "run"],
            env=self.env, capture_output=True, text=True, timeout=15,
            check=False)

    def start_finished_run(self):
        result = subprocess.run([
            sys.executable, str(RUNS_PY), "start",
            "--runtime", str(self.log_dir),
            "--project", str(self.project.resolve()),
            "--name", PROJECT, "--key", PROJECT, "--agent", "vibe-agent",
            "--session", "vibe-f34-finished", "--state", "finished",
        ], env=self.env, capture_output=True, text=True, timeout=30)
        self.assertEqual(
            result.returncode, 0,
            "Vorbedingung abgeschlossener Lauf (state=finished) fehlgeschlagen: "
            + result.stdout + result.stderr)
        data = json.loads(
            (self.log_dir / "runs.json").read_text(encoding="utf-8"))
        return data["runs"][-1]["id"]

    @staticmethod
    def digits(text):
        return (text or "").replace(".", "").replace(",", "")


class ActivityTest(F34ActivityEvalsBrowserTest):
    def test_activity_render_order_without_sessions_hooks(self):
        """Name: Aktivität — Bereichsreihenfolge ohne Sitzungs-Hooks.
        Vorbedingung: eine offene Rückfrage, kein Lauf im Register.
        Aktion: Aktivitätsansicht laden.
        Erwartung: ``[data-nv-activity-tiles]``, ``[data-nv-questions]`` und
        ``[data-nv-runs]`` sind vorhanden; DOM-Reihenfolge ist
        Kacheln → Rückfragen → Läufe; die Hooks ``[data-nv-sessions]``,
        ``[data-nv-sessions-limit]`` und ``[data-nv-limit-hint]`` existieren
        nicht."""
        self.open_activity()
        for selector in ("[data-nv-activity-tiles]", "[data-nv-questions]",
                         "[data-nv-runs]"):
            locator = self.page.locator(selector)
            self.assertEqual(1, locator.count(), f"Bereich {selector} fehlt")
            locator.first.wait_for(state="visible", timeout=20000)
        self.wait_until(
            lambda: self.page.locator("[data-nv-tile='questions']").count() == 1,
            timeout=25, message="Die Summary-Kachel 'questions' erscheint nicht")
        order = self.page.evaluate(
            """() => {
              const a = document.querySelector('[data-nv-activity-tiles]');
              const b = document.querySelector('[data-nv-questions]');
              const c = document.querySelector('[data-nv-runs]');
              return !!a && !!b && !!c
                && (a.compareDocumentPosition(b) & Node.DOCUMENT_POSITION_FOLLOWING) !== 0
                && (b.compareDocumentPosition(c) & Node.DOCUMENT_POSITION_FOLLOWING) !== 0;
            }""")
        self.assertTrue(order, "DOM-Reihenfolge ist nicht Kacheln → Rückfragen → Läufe")
        for selector in ("[data-nv-sessions]", "[data-nv-sessions-limit]",
                         "[data-nv-limit-hint]"):
            self.assertEqual(
                0, self.page.locator(selector).count(),
                f"{selector} existiert, ist aber entfernt")
        self.assert_clean_page()

    def test_activity_sessions_hint_links_to_projects(self):
        """Name: Aktivität — Hinweis für Sitzungen.
        Vorbedingung: eine offene Rückfrage.
        Aktion: Aktivitätsansicht laden.
        Erwartung: ``p[data-nv-activity-sessions-hint]`` ist sichtbar und
        verweist auf die Projekte (Linkziel ``#/``)."""
        self.open_activity()
        hint = self.page.locator("[data-nv-activity-sessions-hint]").first
        hint.wait_for(state="visible", timeout=20000)
        self.assertIn("Projekt", hint.inner_text())
        link = hint.locator("a").first
        self.assertEqual(1, link.count(), "Hinweis verweist auf kein Ziel")
        self.assertTrue((link.get_attribute("href") or "").startswith("#/"))
        self.assert_clean_page()

    def test_activity_running_run_row_offers_open_and_stop(self):
        """Name: Aktivität — Laufzeile mit Aktion „Öffnen" und Stop.
        Vorbedingung: laufender Lauf im Register (v2 + tmux, Pattern AP22).
        Aktion: Aktivitätsansicht öffnen.
        Erwartung: Die Laufzeile ``div[data-nv-run='proj']`` nennt das Projekt,
        zeigt einen Zustands-Pille (läuft), bietet
        ``[data-nv-action='open-output']`` und ``[data-nv-action='stop-run']``
        (Stopp bleibt verfügbar)."""
        self.start_run()
        self.open_activity()
        row = self.page.locator(f"[data-nv-run='{PROJECT}']")
        self.wait_until(lambda: row.count() == 1 and row.first.is_visible(),
                        timeout=25,
                        message="Die laufende Laufzeile erscheint nicht")
        self.assertIn(PROJECT, row.first.inner_text())
        self.assertGreaterEqual(row.first.locator(".nv-pill").count(), 1,
                                "Die Laufzeile zeigt keinen Zustands-Pille")
        self.assertIn("läuft", row.first.locator(".nv-pill").first.inner_text())
        open_link = row.first.locator("[data-nv-action='open-output']")
        self.assertEqual(1, open_link.count(), "Die Zeile bietet keinen Open-Knopf")
        self.assertTrue(open_link.is_visible())
        self.assertIn("Öffnen", open_link.inner_text())
        self.assertIn("output", open_link.get_attribute("href") or "")
        self.assertEqual(1, row.first.locator("[data-nv-action='stop-run']").count(),
                         "Stopp bleibt in der Laufzeile verfügbar")
        self.assert_clean_page()

    def test_activity_question_option_answer_creates_answer(self):
        """Name: Aktivität — Rückfrage mit Auswahl beantworten.
        Vorbedingung: eine offene Rückfrage mit zwei Auswahlmöglichkeiten
        (gemeinsame Rückfrage-Karte ``NV.questionCard``).
        Aktion: ``[data-nv-answer='1']`` klicken.
        Erwartung: ``article[data-nv-question][data-nv-question-id]`` zeigt die
        Karte (Projekt, Fragetext); ``<id>.answer.json`` entsteht mit
        ``option=0`` und ``option_text``; die Karte verschwindet lokal."""
        self.open_activity()
        self.wait_until(
            lambda: self.page.locator("article[data-nv-question][data-nv-question-id]").count() == 1,
            timeout=25, message="Die Rückfrage-Karte erscheint nicht")
        card = self.page.locator("article[data-nv-question][data-nv-question-id]").first
        self.assertIn(QUESTION_TEXT_f34, card.inner_text())
        self.assertEqual(1, self.page.locator("[data-nv-answer='2']").count(),
                         "Die zweite Auswahlmöglichkeit fehlt")
        self.page.locator("[data-nv-answer='1']").first.click()
        self.wait_until(lambda: self.answer_file().is_file(), timeout=20,
                        message="Die gewählte Antwort wurde nicht gespeichert")
        answer = json.loads(self.answer_file().read_text(encoding="utf-8"))
        self.assertEqual(0, answer.get("option"), answer)
        self.assertEqual("Ja, blau", answer.get("option_text"), answer)
        self.wait_until(
            lambda: self.page.locator("article[data-nv-question]").count() == 0,
            timeout=20, message="Die beantwortete Karte bleibt sichtbar")
        self.assert_clean_page()

    def test_activity_question_free_text_answer_creates_answer(self):
        """Name: Aktivität — Rückfrage mit Freitext beantworten.
        Vorbedingung: offene Rückfrage ohne Auswahlmöglichkeiten (freitext).
        Aktion: ``[data-nv-answer-field]`` füllen, ``[data-nv-answer-send]``
        klicken.
        Erwartung: ``<id>.answer.json`` entsteht mit ``text``; die Karte
        verschwindet lokal."""
        for path in self.questions.iterdir():
            path.unlink()
        self.question_id = vibe_questions.create(
            self.log_dir, project=PROJECT, agent="tester",
            text=FREE_TEXT_QUESTION, options=[], free_text=True)
        self.open_activity()
        field = self.page.locator("[data-nv-answer-field]").first
        field.wait_for(state="visible", timeout=20000)
        field.fill("Herzlich willkommen")
        self.page.locator("[data-nv-answer-send]").first.click()
        self.wait_until(lambda: self.answer_file().is_file(), timeout=20,
                        message="Die Freitext-Antwort wurde nicht gespeichert")
        answer = json.loads(self.answer_file().read_text(encoding="utf-8"))
        self.assertIsNone(answer.get("option"), answer)
        self.assertEqual("Herzlich willkommen", answer.get("text"), answer)
        self.wait_until(
            lambda: self.page.locator("article[data-nv-question]").count() == 0,
            timeout=20, message="Die beantwortete Karte bleibt sichtbar")
        self.assert_clean_page()


class CostsTest(F34ActivityEvalsBrowserTest):
    def test_costs_summary_statistics_and_currency_eur(self):
        """Name: Kostenübersicht — Zusammenfassung und Währung EUR.
        Vorbedingung: Datenbank mit 1 Sitzung (``opencode/model-a``: Eingabe
        1 Mio., davon 600k Cache, Ausgabe 500k); Sprache ``de``; Währung
        ``EUR`` (erzwungen, als Belt-and-Braces gegen Leckage).
        Aktion: ``POST /api/ui_settings {currency: EUR}``; Auswertungen
        → ``costs`` öffnen.
        Erwartung: ``div[data-nv-cost-summary]`` mit den Stats ``total-cost``,
        ``total-input``, ``total-cached``, ``total-output``,
        ``total-sessions``, ``current-month`` und ``projects`` sichtbar; die
        Stats haben sichtbare Werte; ``[data-nv-cost-currency-hint]``
        verborgen; ``[data-nv-costs-empty]`` während der DB vorliegt
        verborgen."""
        self.post_json("/api/ui_settings", {"currency": "EUR", "usd_rate": 1.0})
        self.open_evaluations("costs")
        summary = self.page.locator("[data-nv-cost-summary]").first
        summary.wait_for(state="visible", timeout=20000)
        for key in ("total-cost", "total-input", "total-cached", "total-output",
                    "total-sessions", "current-month", "projects"):
            with self.subTest(stat=key):
                stat = self.page.locator(f"[data-nv-cost-stat='{key}']").first
                self.assertEqual(1, stat.count(), f"Stat {key} fehlt")
                stat.wait_for(state="visible", timeout=20000)
                self.assertTrue(stat.inner_text().strip(),
                                f"Stat {key} ist leer")
        self.assertIn("€", self.page.locator(
            "[data-nv-cost-stat='total-cost'] strong").first.inner_text())
        self.assertEqual("1000000", self.digits(self.page.locator(
            "[data-nv-cost-stat='total-input'] strong").first.inner_text()))
        self.assertEqual("600000", self.digits(self.page.locator(
            "[data-nv-cost-stat='total-cached'] strong").first.inner_text()))
        self.assertEqual("500000", self.digits(self.page.locator(
            "[data-nv-cost-stat='total-output'] strong").first.inner_text()))
        self.assertEqual("1", self.digits(self.page.locator(
            "[data-nv-cost-stat='total-sessions'] strong").first.inner_text()))
        self.assertEqual("1", self.digits(self.page.locator(
            "[data-nv-cost-stat='projects'] strong").first.inner_text()))
        current_month = self.page.locator(
            "[data-nv-cost-stat='current-month']").first
        self.assertIn("Eingabe", current_month.inner_text())
        self.assertIn("Ausgabe", current_month.inner_text())
        self.assertTrue(self.page.locator(
            "[data-nv-cost-currency-hint]").first.is_hidden())
        self.assertTrue(self.page.locator(
            "[data-nv-costs-empty]").first.is_hidden())
        self.assert_clean_page()

    def test_costs_project_table_expand_shows_detail(self):
        """Name: Kostenübersicht — Projekttabelle und Aufklapp-Detail.
        Vorbedingung: Projekttabelle ``table[data-nv-cost-projects]`` mit Zeile
        ``tr[data-nv-cost-project='proj']``; DB liegt vor.
        Aktion: ``button[data-nv-cost-expand]`` klicken.
        Erwartung: ``tr[data-nv-cost-detail]`` wird sichtbar; enthält
        ``div[data-nv-cost-months]`` und ``table[data-nv-cost-packages]``."""
        self.open_evaluations("costs")
        table = self.page.locator("[data-nv-cost-projects]").first
        table.wait_for(state="visible", timeout=20000)
        self.assertEqual(
            1, self.page.locator("[data-nv-cost-projects] tr[data-nv-cost-project='proj']").count(),
            "Die Projektzeile [data-nv-cost-project='proj'] fehlt")
        expand = self.page.locator("[data-nv-cost-projects] [data-nv-cost-expand]").first
        expand.wait_for(state="visible", timeout=20000)
        self.assertEqual("false", expand.get_attribute("aria-expanded"))
        expand.click()
        detail = self.page.locator("[data-nv-cost-detail]").first
        detail.wait_for(state="visible", timeout=20000)
        self.assertEqual("true", self.page.locator(
            "[data-nv-cost-projects] [data-nv-cost-expand]").first.get_attribute("aria-expanded"))
        self.wait_until(lambda: self.page.locator("div[data-nv-cost-months]").count() == 1,
                        timeout=25, message="Das Detail lädt nicht: div[data-nv-cost-months] fehlt")
        self.assertEqual(1, self.page.locator("table[data-nv-cost-packages]").count())
        self.assert_clean_page()

    def test_costs_missing_price_editor_save_updates(self):
        """Name: Kostenübersicht — Fehlender Preis, Preis-Editor, Speichern.
        Vorbedingung: ein Paket mit unbekanntem Preis (``opencode/model-a``),
        detail auf ``proj`` aufgeklappt.
        Aktion: ``button[data-nv-cost-price-link]`` klicken; im
        ``section[data-nv-price-editor]`` Felder ausfüllen;
        ``button[data-nv-action='cost-prices-save']`` klicken.
        Erwartung: ``span[data-nv-cost-missing]`` „Preis fehlt" und
        ``button[data-nv-cost-price-link]`` werden angezeigt; nach dem
        Speichern ist ``[data-nv-cost-missing]`` weg, ein Toast meldet
        „Preise gespeichert", und ``costs.json`` enthält den neuen Preis."""
        self.open_evaluations("costs")
        table = self.page.locator("[data-nv-cost-projects]").first
        table.wait_for(state="visible", timeout=20000)
        self.page.locator("[data-nv-cost-projects] [data-nv-cost-expand]").first.click()
        self.expand_cost_months()
        self.wait_until(lambda: self.page.locator("[data-nv-cost-missing]").count() == 1,
                        timeout=25,
                        message="Der fehlende Preis meldet sich nicht in der Detail-Tabelle")
        self.page.locator("[data-nv-cost-missing]").first.is_visible()
        self.assertEqual(1, self.page.locator("[data-nv-cost-price-link]").count())
        self.page.locator("[data-nv-cost-price-link]").first.click()
        editor = self.page.locator("[data-nv-price-editor]").first
        editor.wait_for(state="visible", timeout=20000)
        project_select = editor.locator("[data-nv-price-project]").first
        self.assertEqual(1, project_select.count())
        self.assertEqual(PROJECT, project_select.input_value())
        # Das Modell erscheint im Editor, sobald der Detailaufruf ankam.
        self.wait_until(
            lambda: editor.locator("input[data-nv-price-field='input']").count() == 1,
            timeout=25, message="Keine Eingabezeilen im Preis-Editor")
        editor.locator("input[data-nv-price-field='input']").first.fill("1.5")
        editor.locator("input[data-nv-price-field='cached_input']").first.fill("0.25")
        editor.locator("input[data-nv-price-field='output']").first.fill("2.0")
        self.page.locator("[data-nv-action='cost-prices-save']").first.click()
        toast = self.page.locator("[data-nv-toast-auto]").first
        toast.wait_for(state="visible", timeout=20000)
        self.assertIn("Preise", toast.inner_text())
        self.wait_until(lambda: self.page.locator("[data-nv-cost-missing]").count() == 0,
                        timeout=25,
                        message="Der Preisfehler verschwindet nicht nach dem Speichern")
        costs_file = self.root / "_toolchain" / "costs.json"
        self.assertTrue(costs_file.exists(),
                        "costs.json liegt nach dem Speichern nicht vor")
        stored = json.loads(costs_file.read_text(encoding="utf-8"))
        price = stored["projects"][PROJECT]["models"]["opencode/model-a"]
        self.assertEqual(
            {"input": 1.5, "cached_input": 0.25, "output": 2.0}, price,
            "costs.json enthält die falschen Preise: " + repr(price))
        self.assert_clean_page()

    def test_costs_currency_usd_shows_dollar_and_hint(self):
        """Name: Kostenübersicht — Währung USD.
        Vorbedingung: DB liegt vor; Sprache ``de``; ``POST /api/ui_settings``
        mit ``currency=USD, usd_rate=2.0`` ist möglich.
        Aktion: ``POST /api/ui_settings {currency: USD, usd_rate: 2.0}``;
        Auswertungen → ``costs`` öffnen.
        Erwartung: ``[data-nv-cost-stat='total-cost']`` beginnt mit ``$``;
        ``small[data-nv-cost-currency-hint]`` ist sichtbar und nennt die
        Umrechnung (USD); Danach wird auf EUR zurückgesetzt."""
        status, body = self.post_json(
            "/api/ui_settings", {"currency": "USD", "usd_rate": 2.0})
        self.assertEqual(200, status, "Umschaltung auf USD fehlgeschlagen: " + body)
        self.open_evaluations("costs")
        self.wait_until(
            lambda: self.api_json("/api/ui_settings").get("currency") == "USD",
            timeout=20, message="Währung umgestellt, GET zeigt kein USD")
        total = self.page.locator("[data-nv-cost-stat='total-cost'] strong").first
        total.wait_for(state="visible", timeout=20000)
        self.assertTrue(
            total.inner_text().strip().startswith("$"),
            "Gesamtkosten beginnen nicht mit $: " + (total.inner_text() or ""))
        hint = self.page.locator("[data-nv-cost-currency-hint]").first
        hint.wait_for(state="visible", timeout=20000)
        self.assertIn("USD", hint.inner_text())
        status, body = self.post_json(
            "/api/ui_settings", {"currency": "EUR", "usd_rate": 1.0})
        self.assertEqual(200, status, "Zurücksetzen auf EUR fehlgeschlagen: " + body)
        self.assert_clean_page()

    def test_costs_empty_state_without_database(self):
        """Name: Kostenübersicht — Leerzustand ohne Datenbank.
        Vorbedingung: Fixture-Datenbank liegt vor; Auswertungen → ``costs``.
        Aktion: Datenbank für den Laufzeitordner verschieben; Seite öffnen.
        Erwartung: ``p[data-nv-costs-empty]`` sichtbar, Text enthält „Kosten
        nicht verfügbar" und die Ursache aus ``message``; Link zu den
        Einstellungen (Modellpreise); ``[data-nv-cost-summary]`` weiter
        sichtbar mit 0en."""
        hidden = self.db.with_name(self.db.name + ".hidden")
        self.db.rename(hidden)
        try:
            self.open_evaluations("costs")
            empty = self.page.locator("[data-nv-costs-empty]").first
            empty.wait_for(state="visible", timeout=20000)
            text = empty.inner_text() or ""
            self.assertIn("Kosten nicht verfügbar", text)
            self.assertIn("noch kein Agentenlauf", text)
            link = empty.locator("a").first
            self.assertEqual(1, link.count())
            self.assertTrue((link.get_attribute("href") or "").startswith("#/settings"))
            self.page.locator("[data-nv-cost-summary]").first.wait_for(
                state="visible", timeout=20000)
            self.assert_clean_page()
        finally:
            hidden.rename(self.db)


    def test_costs_show_persisted_package_aggregation_without_live_sessions(self):
        """GH-99: Kostenübersicht aus persistierten Paketkosten.

        Vorbedingung: ``/api/costs`` liefert persistierte Paketkosten, bei
        denen zwei Sitzungen desselben Pakets bereits zu einem Paketwert
        zusammengeführt wurden; ``total.sessions`` ist 0 (keine live
        Sitzungen mehr). Simuliert per API-Route, ohne Modellaufrufe.

        Erwartung: Die Zusammenfassung zeigt den gespeicherten Kostenwert,
        obwohl keine Sitzungen mehr existieren; die aufklappbare Paketzeile
        nennt das Paket und den aggregierten Wert aus beiden Sitzungen.
        """
        tokens = {"input": 800000, "cached": 400000, "output": 200000}
        package = {
            "id": "F34-TEST", "title": "WP zum Test", "month": "2026-11",
            "sessions": 2, "tokens": tokens, "cost": 0.042,
            "models": [{"price_source": "system"}],
        }
        detail = {
            "available": True, "project": PROJECT,
            "packages": [package],
            "total": {"tokens": tokens, "cost": 0.042, "sessions": 2},
            "monthly": [{"month": "2026-11", "sessions": 2,
                         "tokens": tokens, "cost": 0.042}],
            "user_prices": {}, "global_prices": {},
        }
        overview = {
            "available": True, "currency": "EUR",
            "projects": [{"name": PROJECT, "packages": 1, "sessions": 0,
                          "tokens": tokens, "cost": 0.042, "monthly": []}],
            "total": {"tokens": tokens, "cost": 0.042, "sessions": 0},
            "monthly": [], "global_prices": {},
        }

        def handle_costs(route):
            body = detail if "name=" in route.request.url else overview
            route.fulfill(status=200, content_type="application/json",
                          body=json.dumps(body, ensure_ascii=False))

        self.page.route("**/api/costs*", handle_costs)
        self.post_json("/api/ui_settings", {"currency": "EUR", "usd_rate": 1.0})
        self.open_evaluations("costs")

        # Keine live Sitzungen, aber der persistierte Kostenwert ist sichtbar.
        sessions_stat = self.page.locator(
            "[data-nv-cost-stat='total-sessions'] strong").first
        sessions_stat.wait_for(state="visible", timeout=20000)
        self.assertEqual("0", self.digits(sessions_stat.inner_text()))
        cost_stat = self.page.locator(
            "[data-nv-cost-stat='total-cost'] strong").first
        self.assertIn("0,0420", cost_stat.inner_text())

        # Detail: das Paket trägt die aus zwei Sitzungen zusammengefassten
        # Werte, obwohl keine einzelne Sitzung mehr vorliegt.
        self.page.locator(
            "[data-nv-cost-projects] [data-nv-cost-expand]").first.click()
        self.wait_until(
            lambda: self.page.locator(
                "table[data-nv-cost-packages] tr").count() >= 2,
            timeout=25, message="Die Pakettabelle lädt nicht")
        row = self.page.locator(
            "table[data-nv-cost-packages] tr", has_text="F34-TEST").first
        self.assertEqual(1, row.count(),
                         "Die aggregierte Paketzeile F34-TEST fehlt")
        cells = [cell.inner_text().strip() for cell in row.locator("td").all()]
        self.assertIn("F34-TEST", cells, cells)
        self.assertIn("2", cells, "Die aggregierte Sitzungszahl fehlt: " + repr(cells))
        self.assertTrue(
            any("0,0420" in cell for cell in cells),
            "Der persistierte Paketkostenwert fehlt: " + repr(cells))
        self.assert_clean_page()


class CostsOverviewUiTest(F34ActivityEvalsBrowserTest):
    """GH-114: kompakte Projektliste, Monatssummary, alle Modelle, Währungsfelder.

    Eigene Klasse mit derselben Fixture wie ``CostsTest``, damit vorhandene
    Kosten-Tests nicht erneut ausgeführt und nicht durch Preisspeicherungen
    dieser Fälle beeinflusst werden. Die API-Stubs ersetzen ausschließlich
    ``/api/costs`` und ``/api/project-agents`` — keine Modellaufrufe.
    """

    LONG_PROJECT = (
        "projekt-mit-sehr-langem-namen-fuer-die-kompakte-kostenuebersicht"
        "-und-responsive-layouts-2026-11")

    # ---------- Helfer ----------

    def route_costs(self, overview, detail):
        """GET /api/costs je nach ``name``-Parameter stubben (wie GH-99)."""
        def handle(route):
            body = detail if "name=" in route.request.url else overview
            route.fulfill(status=200, content_type="application/json",
                          body=json.dumps(body, ensure_ascii=False))
        self.page.route("**/api/costs*", handle)

    @staticmethod
    def cost_tokens():
        return {"input": 15505947, "cached": 15212032, "output": 76311}

    @staticmethod
    def parse_price(value):
        """Wert eines Preisfeldes unabhängig von Symbol/Trennzeichen lesen."""
        text = (value or "").strip()
        for symbol in ("€", "$", "EUR", "USD"):
            text = text.replace(symbol, "")
        text = text.replace("\u00a0", " ").strip()
        if not text:
            raise AssertionError("Preisfeld ist leer: " + repr(value))
        if "," in text and "." in text:
            decimal = "," if text.rfind(",") > text.rfind(".") else "."
            thousands = "." if decimal == "," else ","
            text = text.replace(thousands, "").replace(decimal, ".")
        elif "," in text:
            text = text.replace(",", ".")
        return float(text)

    def month_summary(self, month="2026-11"):
        return self.page.locator(f'div[data-nv-cost-month="{month}"]').first

    def assert_summary_fields(self, month, labels, numbers, cost_number):
        summary = self.month_summary(month)
        summary.wait_for(state="visible", timeout=20000)
        self.assertIn(month, summary.inner_text(), "Monatslabel fehlt")
        self.assertEqual(
            1, self.page.locator(f'div[data-nv-cost-month="{month}"]').count(),
            "Monatszeile ist nicht eindeutig")
        for field, label, number in zip(
                ("sessions", "input", "cached", "output", "cost"),
                labels, numbers):
            with self.subTest(field=field):
                cell = summary.locator(
                    f'[data-nv-cost-month-field="{field}"]').first
                self.assertEqual(1, summary.locator(
                    f'[data-nv-cost-month-field="{field}"]').count(),
                    f"Feld {field} fehlt oder ist mehrfach vorhanden")
                text = cell.inner_text() or ""
                self.assertIn(label.lower(), text.lower(),
                              f"Feld {field} ist nicht beschriftet: {text!r}")
                self.assertIn(number, text,
                              f"Feld {field} ist falsch formatiert: {text!r}")
        cost_text = summary.locator(
            '[data-nv-cost-month-field="cost"]').first.inner_text() or ""
        self.assertTrue(
            ("€" in cost_text or "EUR" in cost_text
             or "$" in cost_text or "USD" in cost_text),
            "Kosten zeigen kein Währungssymbol/-code: " + repr(cost_text))
        self.assertIn(cost_number, cost_text,
                      "Kosten haben nicht vier Nachkommastellen: " + repr(cost_text))

    def cost_month_groups(self):
        """Liest die Monatsgruppen der Kosten-Detailansicht in DOM-Reihenfolge.

        Eine Gruppe beginnt mit ``div[data-nv-cost-month]``; ein weiterer
        ``button[data-nv-cost-month-expand]`` ohne neue Monatszeile beginnt
        die abschließende Ohne-Monat-Gruppe. Je Gruppe werden Text und
        Feldzahl der Monatszeile, Toggle-Zustand und Text des Zeilencontainers
        erfasst; ``rows_visible`` misst die tatsächliche Sichtbarkeit.
        """
        return self.page.evaluate("""() => {
          const root = document.querySelector('[data-nv-cost-months]');
          if (!root) return null;
          const nodes = [...root.querySelectorAll(
            '[data-nv-cost-month], [data-nv-cost-month-expand],'
            + ' [data-nv-cost-month-rows]')];
          const visible = node => {
            const rect = node.getBoundingClientRect();
            return !node.hidden && rect.width > 0 && rect.height > 0
              && getComputedStyle(node).display !== 'none';
          };
          const groups = [];
          let group = null;
          nodes.forEach(node => {
            if (node.hasAttribute('data-nv-cost-month')) {
              group = {month: node.getAttribute('data-nv-cost-month'),
                fields: node.querySelectorAll(
                  '[data-nv-cost-month-field]').length,
                text: node.innerText, toggle: null, rows: null};
              groups.push(group);
              return;
            }
            if (node.hasAttribute('data-nv-cost-month-expand')) {
              if (!group || group.toggle) {
                group = {month: null, fields: 0, text: '',
                  toggle: null, rows: null};
                groups.push(group);
              }
              group.toggle = {
                expanded: node.getAttribute('aria-expanded'),
                label: ((node.innerText || '') + ' '
                  + (node.getAttribute('aria-label') || '')).trim()};
              return;
            }
            if (!group || group.rows) {
              group = {month: null, fields: 0, text: '',
                toggle: null, rows: null};
              groups.push(group);
            }
            group.rows = {visible: visible(node),
              text: node.textContent || ''};
          });
          return groups;
        }""")

    def month_fixture(self):
        """Persistierte Monatswerte für die Detailansicht von ``proj``.

        Zwei Monate (2026-11 und 2026-10) mit je einem Paket, damit die
        Monatsgruppierung der Kostenzeilen eindeutig prüfbar ist.
        """
        tokens = self.cost_tokens()
        previous = {"input": 2000, "cached": 1000, "output": 500}
        detail = {
            "available": True, "project": PROJECT,
            "packages": [
                {"id": "F34-TEST", "title": "WP zum Test", "month": "2026-11",
                 "sessions": 1234, "tokens": tokens, "cost": 0.042,
                 "models": [{"price_source": "system"}]},
                {"id": "F34-ALT", "title": "WP im Vormonat", "month": "2026-10",
                 "sessions": 7, "tokens": previous, "cost": 0.011,
                 "models": [{"price_source": "system"}]},
            ],
            "total": {"tokens": tokens, "cost": 0.053, "sessions": 1241},
            "monthly": [
                {"month": "2026-11", "sessions": 1234, "tokens": tokens,
                 "cost": 0.042},
                {"month": "2026-10", "sessions": 7, "tokens": previous,
                 "cost": 0.011},
            ],
            "user_prices": {}, "global_prices": {},
        }
        overview = {
            "available": True, "currency": "EUR",
            "projects": [{"name": PROJECT, "packages": 1, "sessions": 1234,
                          "tokens": tokens, "cost": 0.042, "monthly": []}],
            "total": {"tokens": tokens, "cost": 0.042, "sessions": 1234},
            "monthly": [], "global_prices": {},
        }
        return overview, detail

    # ---------- 1: kompakte Projektliste ----------

    def test_project_rows_stay_single_line_with_long_name_at_1400_and_900px(self):
        """GH-114/1: ein Projekt = eine Zeile, langer Name gekürzt mit Tooltip.

        Vorbedingung: ``/api/costs`` liefert zwei Projekte, eines mit sehr
        langem Namen; Viewport 1400 px, danach 900 px.

        Erwartung: ``tr[data-nv-cost-project]`` existiert genau einmal pro
        Projekt; das Namenselement ``[data-nv-cost-name]`` trägt den vollen
        Namen als ``title`` und ist per CSS auf eine Zeile mit Ellipsis
        begrenzt; keine Zeile/Zelle ist höher als 44 px; alle sieben Spalten
        bleiben erhalten ( horizontales Scrollen im Wrapper ist erlaubt).
        """
        tokens = self.cost_tokens()
        overview = {
            "available": True, "currency": "EUR",
            "projects": [
                {"name": self.LONG_PROJECT, "packages": 3, "sessions": 12,
                 "tokens": tokens, "cost": 0.042, "monthly": []},
                {"name": PROJECT, "packages": 1, "sessions": 2,
                 "tokens": tokens, "cost": 0.042, "monthly": []},
            ],
            "total": {"tokens": tokens, "cost": 0.084, "sessions": 14},
            "monthly": [], "global_prices": {},
        }
        detail = {"available": True, "project": PROJECT, "packages": [],
                  "total": {"tokens": tokens, "cost": 0.0, "sessions": 0},
                  "monthly": [], "user_prices": {}, "global_prices": {}}
        self.route_costs(overview, detail)
        self.open_evaluations("costs")
        table = self.page.locator("table[data-nv-cost-projects]").first
        table.wait_for(state="visible", timeout=20000)
        rows = table.locator("tr[data-nv-cost-project]")
        self.assertEqual(2, rows.count(), "Nicht genau eine Zeile pro Projekt")
        row = table.locator(
            f'tr[data-nv-cost-project="{self.LONG_PROJECT}"]')
        self.assertEqual(1, row.count(), "Zeile des langen Projekts fehlt")
        self.assertEqual(7, table.locator("th").count(),
                         "Nicht alle Spalten sind vorhanden")

        for width in (1400, 900):
            with self.subTest(viewport=width):
                self.page.set_viewport_size({"width": width, "height": 1000})
                self.page.wait_for_timeout(150)
                name = row.locator("[data-nv-cost-name]").first
                self.assertEqual(1, row.locator("[data-nv-cost-name]").count(),
                                 "Namens-Hook [data-nv-cost-name] fehlt")
                self.assertEqual(
                    self.LONG_PROJECT, name.get_attribute("title"),
                    "Tooltip zeigt nicht den vollen Projektnamen")
                style = name.evaluate("""e => {
                  const s = getComputedStyle(e);
                  return {white: s.whiteSpace, ellipsis: s.textOverflow,
                          overflow: s.overflow};
                }""")
                self.assertEqual("nowrap", style["white"],
                                 "Projektname darf nicht umbrechen: " + repr(style))
                self.assertEqual("ellipsis", style["ellipsis"],
                                 "Projektname wird nicht abgekürzt: " + repr(style))
                self.assertIn(style["overflow"], ("hidden", "clip"),
                              "Ellipsis ohne Overflow-Check: " + repr(style))
                height = row.evaluate("e => e.getBoundingClientRect().height")
                self.assertLessEqual(height, 44,
                                     f"Projektzeile ist {height}px hoch (> 44px)")
                for cell in row.locator("td").all():
                    cell_height = cell.evaluate(
                        "e => e.getBoundingClientRect().height")
                    self.assertLessEqual(
                        cell_height, 44,
                        f"Zelle bricht um: {cell_height}px hoch")
                cells = [cell.inner_text().strip()
                         for cell in row.locator("td").all()]
                self.assertEqual(7, len(cells), cells)
                self.assertIn("12", cells, "Sitzungen der Zeile verändert: " + repr(cells))
                self.assertIn("0,0420 €", cells,
                              "Kosten der Zeile verändert: " + repr(cells))
                wrap = self.page.locator(".nv-table-wrap").first
                self.assertIn(wrap.evaluate("e => getComputedStyle(e).overflowX"),
                              ("auto", "scroll"),
                              "Tabelle hat keinen horizontalen Scrollbereich")
                self.assert_clean_page()

    # ---------- 2: Monatszusammenfassung ----------

    def test_monthly_summary_de_is_labeled_locale_formatted_and_compact(self):
        """GH-114/2: strukturierte deutsche Monatssummary ohne Überlauf.

        Vorbedingung: ``/api/costs`` mit Monat 2026-11 (1.234 Sitzungen,
        15.505.947 Eingabe, 15.212.032 Cache, 76.311 Ausgabe, 0,042 EUR);
        Sprache ``de`` (Fixture-Standard); Viewport danach 900 px.

        Erwartung: ``div[data-nv-cost-month="2026-11"]`` bleibt erhalten,
        enthält Monatslabel und fünf einzeln beschriftete Felder
        ``[data-nv-cost-month-field]``; de-DE-Tausendertrennung und vier
        Nachkommastellen mit EUR-Symbol; bei 900 px kein horizontaler
        Überlauf des Summary-Elements.
        """
        overview, detail = self.month_fixture()
        self.route_costs(overview, detail)
        self.post_json("/api/ui_settings", {"currency": "EUR", "usd_rate": 1.0})
        self.open_evaluations("costs")
        self.page.locator("[data-nv-cost-projects] [data-nv-cost-expand]").first.click()
        self.assert_summary_fields(
            "2026-11",
            ("Sitzungen", "Eingabe", "davon Cache", "Ausgabe", "Kosten"),
            ("1.234", "15.505.947", "15.212.032", "76.311", "0,0420"),
            "0,0420")
        self.assertEqual(
            5, self.month_summary().locator("[data-nv-cost-month-field]").count(),
            "Monatszeile hat nicht genau fünf beschriftete Werte")
        self.page.set_viewport_size({"width": 900, "height": 1000})
        self.page.wait_for_timeout(150)
        metrics = self.month_summary().evaluate(
            "e => ({scrollWidth: e.scrollWidth, clientWidth: e.clientWidth})")
        self.assertLessEqual(
            metrics["scrollWidth"], metrics["clientWidth"] + 2,
            "Monatssummary läuft bei 900px über: " + repr(metrics))
        self.assert_clean_page()

    def test_monthly_summary_en_us_uses_english_locale_number_format(self):
        """GH-114/2: Monatssummary folgt der aktiven Sprache (en-US).

        Vorbedingung: ``POST /api/language {language: en}``, ``/api/costs``
        wie im deutschen Fall; danach Sprachwechsel zurück auf ``de``.

        Erwartung: dieselbe Summary nutzt englische Beschriftungen und
        en-US-Tausendertrennung (15,505,947 / 0.0420) statt deutscher Punkte.
        """
        overview, detail = self.month_fixture()
        status, body = self.post_json("/api/language", {"language": "en"})
        self.assertEqual(200, status, "Sprache en konnte nicht gesetzt werden: " + body)
        try:
            self.route_costs(overview, detail)
            self.open_evaluations("costs")
            self.page.locator(
                "[data-nv-cost-projects] [data-nv-cost-expand]").first.click()
            self.assert_summary_fields(
                "2026-11",
                ("Sessions", "Input", "cached", "Output", "Cost"),
                ("1,234", "15,505,947", "15,212,032", "76,311", "0.0420"),
                "0.0420")
            self.assert_clean_page()
        finally:
            self.post_json("/api/language", {"language": "de"})

    def test_cost_months_group_package_rows_and_collapse(self):
        """GH-275: Kosten werden je Monat gruppiert und sind einklappbar.

        Vorbedingung: ``/api/costs`` liefert zwei Monate (2026-11, 2026-10)
        mit je einem Paket (F34-TEST, F34-ALT); deutsche Sprache.
        Aktion: Projekt aufklappen, Monatszeilen prüfen, Gruppe 2026-11 ein-
        und wieder ausklappen.
        Erwartung: ``div[data-nv-cost-month]`` bleibt unverändert und
        eindeutig (genau fünf ``[data-nv-cost-month-field]``); die
        Projektzeile meldet ``aria-expanded`` korrekt; je Monat gibt es
        ``button[data-nv-cost-month-expand]`` mit ``aria-expanded="false"``
        und einen verborgenen ``div[data-nv-cost-month-rows]``; Gruppe
        2026-11 enthält F34-TEST, Gruppe 2026-10 F34-ALT; nach dem Klick
        sind die Zeilen sichtbar, nach dem zweiten Klick wieder verborgen.
        """
        overview, detail = self.month_fixture()
        self.route_costs(overview, detail)
        self.open_evaluations("costs")
        expand = self.page.locator(
            "[data-nv-cost-projects] [data-nv-cost-expand]").first
        expand.wait_for(state="visible", timeout=20000)
        self.assertEqual(
            "false", expand.get_attribute("aria-expanded"),
            "Die Projektzeile ist nicht standardmäßig eingeklappt")
        expand.click()
        self.wait_until(
            lambda: expand.get_attribute("aria-expanded") == "true",
            timeout=20,
            message="Die Projektzeile meldet nach dem Aufklappen kein "
                    "aria-expanded=true")
        self.wait_until(
            lambda: self.page.locator("div[data-nv-cost-months]").count() == 1,
            timeout=25, message="Das Detail lädt nicht")
        # Die Monatszeilen bleiben inhaltlich unverändert.
        self.assert_summary_fields(
            "2026-11",
            ("Sitzungen", "Eingabe", "davon Cache", "Ausgabe", "Kosten"),
            ("1.234", "15.505.947", "15.212.032", "76.311", "0,0420"),
            "0,0420")
        self.assert_summary_fields(
            "2026-10",
            ("Sitzungen", "Eingabe", "davon Cache", "Ausgabe", "Kosten"),
            ("7", "2.000", "1.000", "500", "0,0110"),
            "0,0110")
        groups = self.cost_month_groups()
        self.assertEqual(
            ["2026-11", "2026-10"],
            [group["month"] for group in groups if group["month"]],
            "Die Monatsgruppen sind nicht absteigend sortiert")
        month_text = self.month_summary("2026-11").inner_text()
        for month, package, other in (("2026-11", "F34-TEST", "F34-ALT"),
                                      ("2026-10", "F34-ALT", "F34-TEST")):
            with self.subTest(month=month):
                group = next(g for g in groups if g["month"] == month)
                self.assertEqual(5, group["fields"],
                                 "Die Monatszeile hat nicht genau fünf Felder")
                self.assertIsNotNone(group["toggle"],
                                     f"Monats-Toggle für {month} fehlt")
                self.assertEqual("false", group["toggle"]["expanded"],
                                 f"Monatsgruppe {month} ist nicht eingeklappt")
                self.assertIsNotNone(group["rows"],
                                     f"Zeilencontainer für {month} fehlt")
                self.assertFalse(
                    group["rows"]["visible"],
                    f"Paketzeilen von {month} sind standardmäßig sichtbar")
                self.assertIn(package, group["rows"]["text"],
                              f"Paket {package} liegt nicht unter {month}")
                self.assertNotIn(other, group["rows"]["text"],
                                 f"Paket {other} liegt unter dem falschen Monat")
        # Ein- und wieder ausklappen.
        toggles = self.page.locator("button[data-nv-cost-month-expand]")
        self.assertGreaterEqual(
            toggles.count(), 2,
            "Es gibt keine Monats-Toggles in der Detailansicht")
        toggle = toggles.first
        rows = self.page.locator("div[data-nv-cost-month-rows]").first
        toggle.click()
        self.wait_until(lambda: rows.is_visible(), timeout=15,
                        message="Die Monatsgruppe klappt nicht auf")
        self.assertEqual("true", toggle.get_attribute("aria-expanded"),
                         "aria-expanded bleibt beim Aufklappen false")
        self.assertIn(
            "2026-11", toggle.inner_text() or "",
            "Der Monats-Toggle verliert nach dem Aufklappen sein Monatslabel: "
            + repr(toggle.inner_text()))
        self.assertIn("F34-TEST", rows.text_content() or "",
                      "Die aufgeklappte Gruppe zeigt ihre Paketzeile nicht")
        self.assertEqual(
            month_text, self.month_summary("2026-11").inner_text(),
            "Das Aufklappen verändert die Monatszeile")
        self.assertEqual(
            1, self.page.locator('div[data-nv-cost-month="2026-11"]').count(),
            "Die Monatszeile ist nicht mehr eindeutig")
        toggle.click()
        self.wait_until(lambda: not rows.is_visible(), timeout=15,
                        message="Die Monatsgruppe klappt nicht wieder zu")
        self.assertEqual("false", toggle.get_attribute("aria-expanded"),
                         "aria-expanded bleibt beim Zuklappen true")
        self.assertIn(
            "2026-11", toggle.inner_text() or "",
            "Der Monats-Toggle verliert nach dem Zuklappen sein Monatslabel: "
            + repr(toggle.inner_text()))

    def test_cost_group_without_month_is_final_and_collapsible(self):
        """GH-275: Pakete ohne Monat liegen in einer abschließenden Gruppe.

        Vorbedingung: ``/api/costs`` liefert die zwei Monate aus
        ``month_fixture`` plus das Paket F34-OHNE ohne Monat.
        Aktion: Projekt aufklappen, letzte Gruppe prüfen und aufklappen.
        Erwartung: Nach den Monatsgruppen folgt eine Gruppe mit der
        Beschriftung „Ohne Monat“, ``aria-expanded="false"`` und verborgenen
        Zeilen; nach dem Klick sind die Zeilen sichtbar und enthalten
        F34-OHNE. F34-OHNE erscheint in keiner Monatsgruppe.
        """
        overview, detail = self.month_fixture()
        detail["packages"].append({
            "id": "F34-OHNE", "title": "WP ohne Monat", "month": "",
            "sessions": 2, "tokens": {"input": 10, "cached": 5, "output": 2},
            "cost": 0.001, "models": [{"price_source": "system"}]})
        self.route_costs(overview, detail)
        self.open_evaluations("costs")
        self.page.locator(
            "[data-nv-cost-projects] [data-nv-cost-expand]").first.click()
        self.wait_until(
            lambda: self.page.locator("div[data-nv-cost-months]").count() == 1,
            timeout=25, message="Das Detail lädt nicht")
        groups = self.cost_month_groups()
        last = groups[-1]
        self.assertFalse(
            last["month"],
            "Die letzte Gruppe ist keine Ohne-Monat-Gruppe: " + repr(last))
        self.assertIsNotNone(last["toggle"], "Der Ohne-Monat-Toggle fehlt")
        self.assertEqual("false", last["toggle"]["expanded"],
                         "Die Ohne-Monat-Gruppe ist nicht eingeklappt")
        self.assertFalse(last["rows"]["visible"],
                         "Die Ohne-Monat-Zeilen sind standardmäßig sichtbar")
        self.assertIn("F34-OHNE", last["rows"]["text"],
                      "Das monatslose Paket fehlt in der Ohne-Monat-Gruppe")
        self.assertRegex(
            self.page.locator("div[data-nv-cost-months]").inner_text(),
            r"(?i)ohne monat",
            "Die abschließende Gruppe ist nicht „Ohne Monat“ beschriftet")
        for group in groups[:-1]:
            self.assertNotIn(
                "F34-OHNE", (group["rows"] or {}).get("text", ""),
                "Das monatslose Paket liegt in einer Monatsgruppe")
        toggles = self.page.locator("button[data-nv-cost-month-expand]")
        rows = self.page.locator("div[data-nv-cost-month-rows]")
        toggles.last.click()
        self.wait_until(lambda: rows.last.is_visible(), timeout=15,
                        message="Die Ohne-Monat-Gruppe klappt nicht auf")
        self.assertIn("F34-OHNE", rows.last.text_content() or "",
                      "Die aufgeklappte Ohne-Monat-Gruppe zeigt das Paket nicht")
        self.assertRegex(
            toggles.last.inner_text() or "", r"(?i)ohne monat",
            "Der Ohne-Monat-Toggle verliert nach dem Aufklappen seine "
            "Beschriftung: " + repr(toggles.last.inner_text()))
        toggles.last.click()
        self.wait_until(lambda: not rows.last.is_visible(), timeout=15,
                        message="Die Ohne-Monat-Gruppe klappt nicht wieder zu")
        self.assertRegex(
            toggles.last.inner_text() or "", r"(?i)ohne monat",
            "Der Ohne-Monat-Toggle verliert nach dem Zuklappen seine "
            "Beschriftung: " + repr(toggles.last.inner_text()))

    # ---------- 3: alle Modelle inkl. Subagenten ----------

    def test_price_editor_lists_each_used_model_once_with_subagent_roles(self):
        """GH-114/3: Hauptagent, Subagenten und Duplikatverarbeitung.

        Vorbedingung: ``/api/costs``-Detail nennt ``model-main`` (coding-agent)
        und ``model-shared`` (coding-agent + general); ``/api/project-agents``
        nennt zusätzlich ``model-explore`` für den Subagenten ``explore``.
        ``model-shared`` erscheint in Usage und Agentkonfiguration.

        Erwartung: der Editor listet genau drei Modelle, jedes als eine
        ``[data-nv-price-row]`` mit drei editierbaren Preisfeldern; Rollen
        ``coding-agent``, ``general`` und ``explore`` sind als Badges
        ``[data-nv-price-agent]`` sichtbar; der bestehende Preis von
        ``model-main`` (1.5) ist vorbelegt.
        """
        tokens = self.cost_tokens()
        overview = {
            "available": True, "currency": "EUR",
            "projects": [{"name": PROJECT, "packages": 1, "sessions": 2,
                          "tokens": tokens, "cost": 0.0, "monthly": []}],
            "total": {"tokens": tokens, "cost": 0.0, "sessions": 2},
            "monthly": [], "global_prices": {},
        }
        detail = {
            "available": True, "project": PROJECT,
            "packages": [{
                "id": "F34-TEST", "title": "WP zum Test", "month": "2026-11",
                "sessions": 2, "tokens": tokens, "cost": 0.0,
                "models": [
                    {"agent": "coding-agent", "model": "opencode/model-main",
                     "price_source": "user"},
                    {"agent": "explore", "model": "opencode/model-shared",
                     "price_source": "unbekannt"},
                ],
            }],
            "total": {"tokens": tokens, "cost": 0.0, "sessions": 2},
            "monthly": [],
            "models": [
                {"model": "opencode/model-main", "agents": ["coding-agent"],
                 "tokens": tokens, "cost": 0.0, "price_source": "user"},
                {"model": "opencode/model-shared",
                 "agents": ["coding-agent", "general"],
                 "tokens": tokens, "cost": 0.0, "price_source": "unbekannt"},
            ],
            "user_prices": {"opencode/model-main": {
                "input": 1.5, "cached_input": 0.25, "output": 2.0}},
            "global_prices": {},
        }
        agents = {
            "project": PROJECT, "agents": [
                {"name": "coding-agent",
                 "effective_model": "opencode/model-main", "opencode": False},
                {"name": "general",
                 "effective_model": "opencode/model-shared", "opencode": True},
                {"name": "explore",
                 "effective_model": "opencode/model-explore", "opencode": True},
            ], "error": None,
        }
        self.route_costs(overview, detail)
        self.page.route("**/api/project-agents*", lambda route: route.fulfill(
            status=200, content_type="application/json",
            body=json.dumps(agents, ensure_ascii=False)))
        self.open_evaluations("costs")
        self.page.locator("[data-nv-cost-projects] [data-nv-cost-expand]").first.click()
        self.expand_cost_months()
        self.wait_until(
            lambda: self.page.locator("[data-nv-cost-missing]").count() == 1,
            timeout=25, message="Der fehlende Preis erscheint nicht")
        self.page.locator("[data-nv-cost-price-link]").first.click()
        editor = self.page.locator("section[data-nv-price-editor]").first
        editor.wait_for(state="visible", timeout=20000)
        self.wait_until(
            lambda: editor.locator("[data-nv-price-row]").count() == 3,
            timeout=25,
            message="Der Editor zeigt nicht genau die drei verwendeten Modelle")

        expected = {
            "opencode/model-main": {"coding-agent"},
            "opencode/model-shared": {"coding-agent", "general"},
            "opencode/model-explore": {"explore"},
        }
        seen = set()
        for row in editor.locator("[data-nv-price-row]").all():
            model = row.get_attribute("data-nv-price-row")
            with self.subTest(model=model):
                self.assertIn(model, expected, "Unerwartetes Modell im Editor: " + str(model))
                self.assertNotIn(model, seen, "Modell ist doppelt im Editor: " + str(model))
                seen.add(model)
                self.assertEqual(
                    1, editor.locator(f'[data-nv-price-row="{model}"]').count(),
                    "Modell ist mehrfach im Editor")
                fields = row.locator("input[data-nv-price-field]")
                self.assertEqual(3, fields.count(), "Preisfelder fehlen")
                for field in ("input", "cached_input", "output"):
                    self.assertEqual(
                        1, row.locator(
                            f'input[data-nv-price-model="{model}"]'
                            f'[data-nv-price-field="{field}"]').count(),
                        "Feld " + field + " fehlt oder ist doppelt")
                roles = {
                    badge.inner_text().strip()
                    for badge in row.locator("[data-nv-price-agent]").all()
                }
                self.assertEqual(
                    expected[model], roles,
                    "Agentenrollen fehlen für " + str(model) + ": " + repr(roles))
        self.assertEqual(set(expected), seen, "Nicht alle Modelle sind im Editor")
        main_input = editor.locator(
            'input[data-nv-price-model="opencode/model-main"]'
            '[data-nv-price-field="input"]').first
        self.assertEqual(
            1.5, self.parse_price(main_input.input_value()),
            "Bestehender Preis ist nicht editierbar vorbelegt: "
            + repr(main_input.input_value()))
        self.assert_clean_page()

    # ---------- 4: Währungsfelder und Validierung ----------

    def test_cost_entry_accepts_locale_currency_values_and_rejects_invalid(self):
        """GH-114/4: Währungseingabe, Validierung und Übernahme in der Ansicht.

        Vorbedingung: zustandsbehafteter ``/api/costs``-Stub mit persistiertem
        Paket (400k Eingabe, 600k Cache, 500k Ausgabe) ohne bekannten Preis;
        Preis-Editor für ``proj`` offen; EUR/de. Der Stub zeichnet POSTs auf
        und rechnet den Paketwert aus den gespeicherten Preisen, damit der
        Fachvertrag unabhängig von der DB-Fixture geprüft wird.

        Aktion: ungültige Werte (negativ, Text, leer) speichern; danach
        locale-formatierte Werte ``1,50 €`` / ``0,25 €`` / ``2,00 €`` speichern.

        Erwartung: ungültige Werte zeigen ``[data-nv-eval-error]`` und lösen
        keinen POST aus; formatierte Werte werden als 1.5/0.25/2.0 gespeichert,
        der „Preis fehlt"-Hinweis verschwindet und die Paketzeile zeigt den
        formatierten Kostenwert (1,7500 €).
        """
        self.post_json("/api/ui_settings", {"currency": "EUR", "usd_rate": 1.0})
        model = "opencode/model-a"
        tokens = {"input": 400000, "cached": 600000, "output": 500000}
        state = {"prices": {}, "posts": []}

        def cost_of(price):
            price = price or {}
            return (tokens["input"] / 1000000 * float(price.get("input", 0))
                    + tokens["cached"] / 1000000 * float(price.get("cached_input", 0))
                    + tokens["output"] / 1000000 * float(price.get("output", 0)))

        def handle(route):
            if route.request.method == "POST":
                payload = json.loads(route.request.post_data or "{}")
                state["posts"].append(payload)
                state["prices"].update(payload.get("prices") or {})
                route.fulfill(status=200, content_type="application/json",
                              body=json.dumps({"ok": True, "message": "Preise gespeichert"}))
                return
            price = state["prices"].get(model) or {}
            cost = cost_of(price)
            source = "user" if price else "unbekannt"
            package = {
                "id": "F34-TEST", "title": "WP zum Test", "month": "2026-11",
                "sessions": 1, "tokens": tokens, "cost": cost,
                "models": [{"agent": "coding-agent", "model": model,
                            "price_source": source}],
            }
            if "name=" in route.request.url:
                body = {
                    "available": True, "project": PROJECT, "packages": [package],
                    "models": [{"model": model, "agents": ["coding-agent"],
                                "tokens": tokens, "cost": cost,
                                "price_source": source}],
                    "total": {"tokens": tokens, "cost": cost, "sessions": 1},
                    "monthly": [{"month": "2026-11", "sessions": 1,
                                 "tokens": tokens, "cost": cost}],
                    "user_prices": dict(state["prices"]), "global_prices": {},
                }
            else:
                body = {
                    "available": True, "currency": "EUR",
                    "projects": [{"name": PROJECT, "packages": 1, "sessions": 1,
                                  "tokens": tokens, "cost": cost, "monthly": []}],
                    "total": {"tokens": tokens, "cost": cost, "sessions": 1},
                    "monthly": [], "global_prices": {},
                }
            route.fulfill(status=200, content_type="application/json",
                          body=json.dumps(body, ensure_ascii=False))

        self.page.route("**/api/costs*", handle)
        self.open_evaluations("costs")
        self.page.locator("[data-nv-cost-projects] [data-nv-cost-expand]").first.click()
        self.expand_cost_months()
        self.wait_until(
            lambda: self.page.locator("[data-nv-cost-price-link]").count() == 1,
            timeout=25, message="Preis-Link fehlt")
        self.page.locator("[data-nv-cost-price-link]").first.click()
        editor = self.page.locator("section[data-nv-price-editor]").first
        editor.wait_for(state="visible", timeout=20000)
        self.wait_until(
            lambda: editor.locator("input[data-nv-price-field]").count() >= 3,
            timeout=25, message="Keine Preisfelder im Editor")
        field = lambda name: editor.locator(
            f'input[data-nv-price-model="{model}"][data-nv-price-field="{name}"]').first

        for raw in ("-1", "abc", ""):
            with self.subTest(invalid=raw):
                field("input").fill(raw)
                self.page.locator("[data-nv-action='cost-prices-save']").first.click()
                error = editor.locator("[data-nv-eval-error]").first
                error.wait_for(state="visible", timeout=10000)
                self.assertTrue(error.inner_text().strip(),
                                "Ungültiger Wert zeigt keine Fehlermeldung")
                self.assertEqual([], state["posts"],
                                 "Ungültiger Wert wurde trotzdem gespeichert: "
                                 + repr(state["posts"]))

        field("input").fill("1,50 €")
        field("cached_input").fill("0,25 €")
        field("output").fill("2,00 €")
        self.page.locator("[data-nv-action='cost-prices-save']").first.click()
        toast = self.page.locator("[data-nv-toast-auto]").first
        toast.wait_for(state="visible", timeout=20000)
        self.assertIn("Preise", toast.inner_text())
        self.wait_until(lambda: len(state["posts"]) == 1, timeout=25,
                        message="Gültige Preise wurden nicht gespeichert")
        self.assertEqual(
            {"input": 1.5, "cached_input": 0.25, "output": 2.0},
            state["posts"][0]["prices"][model],
            "Formatierte Preise falsch interpretiert: " + repr(state["posts"][0]))
        self.wait_until(
            lambda: self.page.locator("[data-nv-cost-missing]").count() == 0,
            timeout=25, message="Preisfehler verschwindet nach dem Speichern nicht")
        row = self.page.locator(
            "table[data-nv-cost-packages] tr", has_text="F34-TEST").first
        self.wait_until(
            lambda: "1,7500" in (row.inner_text() or ""),
            timeout=25,
            message="Gespeicherter Preis erscheint nicht in der Detailübersicht: "
            + (row.inner_text() or ""))
        self.assert_clean_page()

    def test_saving_unmodified_usd_price_keeps_stored_eur_value(self):
        """GH-114/4: Speichern ohne Änderung darf EUR-Preis nicht verschieben.

        Vorbedingung: ``POST /api/ui_settings {currency: USD, usd_rate: 1.19}``;
        zustandsbehafteter ``/api/costs``-Stub mit ``user_prices`` =
        ``{input: 0.1234, cached_input: 0, output: 0}``; Editor für ``proj``
        offen, Preisfelder unverändert.

        Aktion: ``cost-prices-save`` klicken, danach unverändert erneut klicken.

        Erwartung: genau zwei POSTs mit ``prices[model]['input'] == 0.1234``
        (places=6), kein sichtbarer ``[data-nv-eval-error]``, keine
        JavaScript-Fehler. Die Anzeige im USD-Kurs darf beim Speichern nicht
        in den gespeicherten EUR-Wert zurückgerechnet werden.
        """
        model = "opencode/model-a"
        initial = {"input": 0.1234, "cached_input": 0.0, "output": 0.0}
        tokens = {"input": 400000, "cached": 600000, "output": 500000}
        state = {"prices": {model: dict(initial)}, "posts": []}

        def handle(route):
            if route.request.method == "POST":
                payload = json.loads(route.request.post_data or "{}")
                state["posts"].append(payload)
                state["prices"].update(payload.get("prices") or {})
                route.fulfill(status=200, content_type="application/json",
                              body=json.dumps({"ok": True, "message": "Preise gespeichert"}))
                return
            price = state["prices"].get(model) or {}
            package = {
                "id": "F34-TEST", "title": "WP zum Test", "month": "2026-11",
                "sessions": 1, "tokens": tokens, "cost": 0.0,
                # „unbekannt" öffnet den projektbezogenen Preis-Editor; der
                # vorhandene user_price bleibt davon unabhängig vorbelegt.
                "models": [{"agent": "coding-agent", "model": model,
                            "price_source": "unbekannt"}],
            }
            if "name=" in route.request.url:
                body = {
                    "available": True, "project": PROJECT, "packages": [package],
                    "models": [{"model": model, "agents": ["coding-agent"],
                                "tokens": tokens, "cost": 0.0,
                                "price_source": "unbekannt"}],
                    "total": {"tokens": tokens, "cost": 0.0, "sessions": 1},
                    "monthly": [], "user_prices": dict(state["prices"]),
                    "global_prices": {},
                }
            else:
                body = {
                    "available": True, "currency": "USD",
                    "projects": [{"name": PROJECT, "packages": 1, "sessions": 1,
                                  "tokens": tokens, "cost": 0.0, "monthly": []}],
                    "total": {"tokens": tokens, "cost": 0.0, "sessions": 1},
                    "monthly": [], "global_prices": {},
                }
            route.fulfill(status=200, content_type="application/json",
                          body=json.dumps(body, ensure_ascii=False))

        status, body = self.post_json(
            "/api/ui_settings", {"currency": "USD", "usd_rate": 1.19})
        self.assertEqual(200, status, "USD-Kurs konnte nicht gesetzt werden: " + body)
        try:
            self.page.route("**/api/costs*", handle)
            self.open_evaluations("costs")
            self.page.locator(
                "[data-nv-cost-projects] [data-nv-cost-expand]").first.click()
            self.expand_cost_months()
            self.wait_until(
                lambda: self.page.locator("[data-nv-cost-price-link]").count() == 1,
                timeout=25, message="Preis-Link fehlt")
            self.page.locator("[data-nv-cost-price-link]").first.click()
            editor = self.page.locator("section[data-nv-price-editor]").first
            editor.wait_for(state="visible", timeout=20000)
            self.wait_until(
                lambda: editor.locator(
                    f'input[data-nv-price-model="{model}"]'
                    '[data-nv-price-field="input"]').count() == 1,
                timeout=25, message="Preisfeld fehlt im Editor")

            for expected_posts in (1, 2):
                self.page.locator(
                    "[data-nv-action='cost-prices-save']").first.click()
                self.wait_until(
                    lambda: len(state["posts"]) == expected_posts,
                    timeout=25,
                    message="Speichern ohne Änderung wurde nicht ausgeführt")
                self.assertAlmostEqual(
                    0.1234, state["posts"][-1]["prices"][model]["input"],
                    places=6,
                    msg="EUR-Preis driftet nach ungeändertem Speichern: "
                    + repr(state["posts"][-1]["prices"][model]))
            self.assertTrue(
                editor.locator("[data-nv-eval-error]").first.is_hidden(),
                "Speichern zeigt unerwartet einen Fehler")
            self.assert_clean_page()
        finally:
            self.post_json("/api/ui_settings", {"currency": "EUR", "usd_rate": 1.0})

    def assert_price_inputs_saved_as(self, cases, language="de"):
        """Preisfelder füllen und die gespeicherten EUR-Werte prüfen.

        ``cases`` ist eine Folge von ``(Eingabetext, erwarteter EUR-Wert)``.
        Der zustandsbehaftete Stub speichert jeden POST und liefert die
        aktualisierten Preise anschließend wieder an den Editor zurück.
        """
        model = "opencode/model-a"
        tokens = {"input": 400000, "cached": 600000, "output": 500000}
        state = {"prices": {model: {"input": 0.0, "cached_input": 0.0,
                                    "output": 0.0}}, "posts": []}

        def handle(route):
            if route.request.method == "POST":
                payload = json.loads(route.request.post_data or "{}")
                state["posts"].append(payload)
                state["prices"].update(payload.get("prices") or {})
                route.fulfill(status=200, content_type="application/json",
                              body=json.dumps({"ok": True, "message": "Preise gespeichert"}))
                return
            price = state["prices"].get(model) or {}
            package = {
                "id": "F34-TEST", "title": "WP zum Test", "month": "2026-11",
                "sessions": 1, "tokens": tokens, "cost": 0.0,
                "models": [{"agent": "coding-agent", "model": model,
                            "price_source": "unbekannt"}],
            }
            if "name=" in route.request.url:
                body = {
                    "available": True, "project": PROJECT, "packages": [package],
                    "models": [{"model": model, "agents": ["coding-agent"],
                                "tokens": tokens, "cost": 0.0,
                                "price_source": "unbekannt"}],
                    "total": {"tokens": tokens, "cost": 0.0, "sessions": 1},
                    "monthly": [], "user_prices": dict(state["prices"]),
                    "global_prices": {},
                }
            else:
                body = {
                    "available": True, "currency": "EUR",
                    "projects": [{"name": PROJECT, "packages": 1, "sessions": 1,
                                  "tokens": tokens, "cost": 0.0, "monthly": []}],
                    "total": {"tokens": tokens, "cost": 0.0, "sessions": 1},
                    "monthly": [], "global_prices": {},
                }
            route.fulfill(status=200, content_type="application/json",
                          body=json.dumps(body, ensure_ascii=False))

        self.post_json("/api/ui_settings", {"currency": "EUR", "usd_rate": 1.0})
        if language != "de":
            status, response = self.post_json("/api/language", {"language": language})
            self.assertEqual(200, status,
                             "Sprache " + language + " nicht gesetzt: " + response)
        try:
            self.page.route("**/api/costs*", handle)
            self.open_evaluations("costs")
            self.page.locator(
                "[data-nv-cost-projects] [data-nv-cost-expand]").first.click()
            self.expand_cost_months()
            self.wait_until(
                lambda: self.page.locator("[data-nv-cost-price-link]").count() == 1,
                timeout=25, message="Preis-Link fehlt")
            self.page.locator("[data-nv-cost-price-link]").first.click()
            editor = self.page.locator("section[data-nv-price-editor]").first
            editor.wait_for(state="visible", timeout=20000)
            field = editor.locator(
                f'input[data-nv-price-model="{model}"][data-nv-price-field="input"]').first
            self.wait_until(lambda: field.count() == 1, timeout=25,
                            message="Preisfeld fehlt im Editor")
            for number, (raw, expected) in enumerate(cases, 1):
                with self.subTest(raw=raw, expected=expected):
                    field.fill(raw)
                    self.page.locator(
                        "[data-nv-action='cost-prices-save']").first.click()
                    self.wait_until(
                        lambda: len(state["posts"]) == number,
                        timeout=25, message="Preis wurde nicht gespeichert: " + raw)
                    # Der Editor wird nach dem Speichern asynchron neu gezeichnet.
                    # Erst wenn der Wert aus dem Stub wieder im Feld steht, darf
                    # der nächste Fall gefüllt werden — sonst speichert der
                    # Klick den alten Wert erneut.
                    self.wait_until(
                        lambda: field.input_value() != raw,
                        timeout=25,
                        message="Editor hat den gespeicherten Preis nicht übernommen: "
                        + raw)
                    self.assertAlmostEqual(
                        expected, state["posts"][-1]["prices"][model]["input"],
                        places=6,
                        msg="Falsch geparst: " + repr(raw) + " -> "
                        + repr(state["posts"][-1]["prices"][model]))
            self.assertTrue(
                editor.locator("[data-nv-eval-error]").first.is_hidden(),
                "Speichern zeigt unerwartet einen Fehler")
            self.assert_clean_page()
        finally:
            if language != "de":
                self.post_json("/api/language", {"language": "de"})
            self.post_json("/api/ui_settings", {"currency": "EUR", "usd_rate": 1.0})

    def test_german_thousands_separator_price_is_saved_as_full_value(self):
        """GH-114/4: de-DE ``1.234 €`` ist 1234, ``1.5`` bleibt 1.5.

        Vorbedingung: EUR/1.0, Sprache ``de``, Preis-Editor für ``proj`` offen.
        Erwartung: der Punkt in ``1.234 €`` wird als Tausendertrennzeichen
        gelesen (POST 1234); eine einzelne Nachkommastelle wie in ``1.5``
        bleibt eine Dezimalstelle (POST 1.5). Kein Fehler, keine JS-Fehler.
        """
        self.assert_price_inputs_saved_as([("1.234 €", 1234), ("1.5", 1.5)])

    def test_english_thousands_separator_price_is_saved_as_full_value(self):
        """GH-114/4: en-US ``1,234 €`` ist 1234.

        Vorbedingung: EUR/1.0, ``POST /api/language {language: en}``,
        Preis-Editor für ``proj`` offen; Sprache wird am Ende auf ``de``
        zurückgesetzt.

        Erwartung: das Komma in ``1,234 €`` wird als Tausendertrennzeichen
        gelesen (POST 1234). Kein Fehler, keine JS-Fehler.
        """
        self.assert_price_inputs_saved_as([("1,234 €", 1234)], language="en")


class RunsTableTest(F34ActivityEvalsBrowserTest):
    def test_runs_table_cleanup_removes_finished_run(self):
        """Name: Läufe — Register, Filter, Cleanup.
        Vorbedingung: abgeschlossener Lauf im Register (``state=finished``).
        Aktion: Auswertungen → ``runs`` öffnen; ``[data-nv-action="runs-cleanup"]``
        klicken.
        Erwartung: Lauftabelle ``table[data-nv-run-table]`` mit Lauf, Projekt,
        Zustand (``tr[data-nv-run-state='finished']``), Sitzung, Start, Dauer,
        Bereinigbarkeit (``[data-nv-run-pruneable]``); Filter
        ``[data-nv-run-search]``, ``select[data-nv-run-state]``;
        ``[data-nv-action='runs-prune']`` und ``[data-nv-action='runs-cleanup']``
        existieren; keine rohen JSON-Objekte. Nach dem Klick zeigt
        ``[data-nv-runs-result]`` „1 entfernt" und die Zeile ist weg;
        „Keine Läufe im Register." ist sichtbar."""
        run_id = self.start_finished_run()
        self.open_evaluations("runs")
        table = self.page.locator("[data-nv-run-table]").first
        table.wait_for(state="visible", timeout=20000)
        row = self.page.locator(f"[data-nv-run='{run_id}']")
        self.wait_until(
            lambda: row.count() == 1 and row.first.is_visible(),
            timeout=25, message="Der beendete Lauf erscheint nicht im Register")
        self.assertEqual(1, row.locator("[data-nv-run-state='finished']").count(),
                         "Die Laufzeile zeigt kein finished-Badge")
        self.assertEqual(1, row.locator("[data-nv-run-pruneable]").count(),
                         "Die Laufzeile ist nicht als bereinigbar markiert")
        self.assertEqual(1, self.page.locator("[data-nv-run-search]").count())
        self.assertEqual(1, self.page.locator("select[data-nv-run-state]").count())
        self.assertEqual(1, self.page.locator("[data-nv-action='runs-prune']").count())
        self.assertEqual(1, self.page.locator("[data-nv-action='runs-cleanup']").count())
        text = table.inner_text() or ""
        self.assertNotIn("{", text)
        self.assertNotIn("}", text)
        self.assertNotIn('"', text)
        self.page.locator("[data-nv-action='runs-cleanup']").first.click()
        result = self.page.locator("[data-nv-runs-result]").first
        result.wait_for(state="visible", timeout=20000)
        self.assertIn("entfernt", result.inner_text())
        self.wait_until(lambda: row.count() == 0, timeout=25,
                        message="Der beendete Lauf bleibt nach Cleanup sichtbar")
        self.assertIn("Keine Läufe im Register", table.inner_text())
        self.assert_clean_page()


class EnvironmentTest(F34ActivityEvalsBrowserTest):
    def env_text(self):
        parts = []
        for selector in ("[data-nv-env-doctor]", "[data-nv-paths]",
                         "[data-nv-harness-status]"):
            locator = self.page.locator(selector).first
            if locator.count():
                parts.append(locator.inner_text() or "")
        return "\n".join(parts)

    def test_environment_doctor_rows_and_paths(self):
        """Name: Umgebung — Prüfungen und Pfade.
        Vorbedingung: Auswertungen → ``environment``.
        Erwartung: ``div[data-nv-env-doctor]`` mit mindestens einer
        ``[data-nv-doctor-row]``, die ``data-nv-ok`` (``true``/``false``)
        trägt; ``div[data-nv-paths]`` sichtbar mit Inhalt (Schlüssel
        ``runtime``); ``[data-nv-emulator]`` existiert nicht; kein Text
        „opencode-Server" oder „Emulator" im Environment-Bereich."""
        self.open_evaluations("environment")
        doctor = self.page.locator("[data-nv-env-doctor]").first
        doctor.wait_for(state="visible", timeout=20000)
        rows = self.page.locator("[data-nv-env-doctor] [data-nv-doctor-row]")
        self.assertGreaterEqual(rows.count(), 1, "Keine Prüfungs-Zeilen gefunden")
        for index in range(rows.count()):
            ok = rows.nth(index).get_attribute("data-nv-ok")
            self.assertIsNotNone(ok, "Prüfungs-Zeile fehlt data-nv-ok")
            self.assertIn(ok, ("true", "false"), f"Prüfungs-Zeile {index}: ungültiges data-nv-ok")
        paths = self.page.locator("[data-nv-paths]").first
        paths.wait_for(state="visible", timeout=20000)
        self.assertIn("runtime", paths.inner_text())
        text = self.env_text()
        self.assertNotIn("{", text)
        self.assertNotIn("}", text)
        self.assertNotIn("Emulator", text)
        self.assertNotIn("opencode-Server", text)
        self.assertEqual(0, self.page.locator("[data-nv-emulator]").count())
        self.assert_clean_page()

    def test_environment_harness_status_display_only(self):
        """Name: Umgebung — Harness-Status nur Anzeige.
        Vorbedingung: Auswertungen → ``environment``.
        Erwartung: ``div[data-nv-harness-status]`` ist sichtbar mit Text
        („Auswahl" bis Anzeige des Harness); keine ``[data-nv-action]``-Hooks
        innerhalb."""
        self.open_evaluations("environment")
        harness = self.page.locator("[data-nv-harness-status]").first
        harness.wait_for(state="visible", timeout=20000)
        text = harness.inner_text() or ""
        self.assertIn("Auswahl", text)
        self.assertEqual(0, harness.locator("[data-nv-action]").count())
        self.assert_clean_page()

    def test_environment_not_installed_pi_is_explained_as_optional_alternative(self):
        """Nicht installiertes Pi steht nicht als nackter Status da.

        Vorbedingung: ``/api/harness`` meldet OpenCode als Auswahl und
        installiert, Pi als nicht installiert und ``alternative``.
        Aktion: Umgebung in DE und EN öffnen.
        Erwartung: Die Pi-Zeile nennt neben „Nicht installiert“ /
        „Not installed“ die Erklärung „optionale Alternative zu OpenCode“
        bzw. „optional alternative to OpenCode“; Auswahl und der
        installierte OpenCode-Status bleiben sichtbar.
        Fehlerfall: Pi erscheint nur mit dem nackten Status ohne Kontext.
        """
        payload = {
            "selected": "opencode",
            "supported": ["opencode", "pi"],
            "harnesses": [
                {"harness": "opencode", "name": "opencode",
                 "installed": True, "selected": True},
                {"harness": "pi", "name": "Pi", "installed": False,
                 "alternative": True, "selected": False},
            ],
        }

        def handler(route, _request):
            route.fulfill(status=200, content_type="application/json",
                          body=json.dumps(payload, ensure_ascii=False))

        self.page.route("**/api/harness*", handler)
        cases = (
            ("de", "Auswahl", "Nicht installiert",
             "optionale Alternative zu OpenCode", "Installiert"),
            ("en", "Selection", "Not installed",
             "optional alternative to OpenCode", "Installed"),
        )

        def open_environment(lang):
            self.post_json("/api/language", {"language": lang})
            # Der bereits geladene Kontext behält seine Sprache im
            # localStorage; ohne Setzen bliebe der zweite Durchlauf deutsch.
            if self.page.url not in ("", "about:blank"):
                self.page.evaluate(
                    "lang => (window.VIBE_I18N || window.I18N).set(lang)", lang)
            self.open_evaluations("environment")

        try:
            for lang, selection, not_installed, explanation, installed in cases:
                with self.subTest(lang=lang):
                    open_environment(lang)
                    harness = self.page.locator(
                        "[data-nv-harness-status]").first
                    harness.wait_for(state="visible", timeout=20000)
                    self.wait_until(
                        lambda: explanation.lower()
                        in (harness.inner_text() or "").lower(),
                        timeout=25,
                        message="Die Pi-Erklärung fehlt (%s): %s"
                                % (lang, harness.inner_text()))
                    text = harness.inner_text() or ""
                    self.assertIn(selection, text)
                    self.assertIn("Pi", text)
                    self.assertIn(not_installed, text)
                    self.assertIn(installed, text)
            self.assert_clean_page()
        finally:
            self.post_json("/api/language", {"language": "de"})

    def test_environment_not_installed_opencode_shows_bare_status(self):
        """Nicht installiertes OpenCode steht als nackter Status da.

        Vorbedingung: ``/api/harness`` meldet OpenCode als nicht installiert
        mit ``alternative: False`` (keine Alternative zu sich selbst) und Pi
        als nicht installiert mit ``alternative: True`` — der Payload-Vertrag
        mit beiden Einträgen.
        Aktion: Umgebung in DE und EN öffnen.
        Erwartung: Die OpenCode-Zeile zeigt nur „Nicht installiert“ /
        „Not installed“ ohne die „optionale Alternative zu OpenCode“-
        Erklärung; die Pi-Zeile daneben behält diese Erklärung. Die
        Entscheidung fällt je Zeile anhand ihres ``alternative``-Werts.
        Fehlerfall: Auch OpenCode wird als optionale Alternative zu sich
        selbst erklärt, oder Pi verliert seine Erklärung.
        """
        payload = {
            "selected": "opencode",
            "supported": ["opencode", "pi"],
            "harnesses": [
                {"harness": "opencode", "name": "opencode",
                 "installed": False, "alternative": False,
                 "selected": True},
                {"harness": "pi", "name": "Pi", "installed": False,
                 "alternative": True, "selected": False},
            ],
        }

        def handler(route, _request):
            route.fulfill(status=200, content_type="application/json",
                          body=json.dumps(payload, ensure_ascii=False))

        self.page.route("**/api/harness*", handler)
        cases = (
            ("de", "Auswahl", "Nicht installiert",
             "optionale Alternative zu OpenCode",
             "Nicht installiert · optionale Alternative zu OpenCode"),
            ("en", "Selection", "Not installed",
             "optional alternative to OpenCode",
             "Not installed · optional alternative to OpenCode"),
        )

        def open_environment(lang):
            self.post_json("/api/language", {"language": lang})
            # Der bereits geladene Kontext behält seine Sprache im
            # localStorage; ohne Setzen bliebe der zweite Durchlauf deutsch.
            if self.page.url not in ("", "about:blank"):
                self.page.evaluate(
                    "lang => (window.VIBE_I18N || window.I18N).set(lang)", lang)
            self.open_evaluations("environment")

        def harness_statuses():
            # Je Zeile der Harness-Kennung ihren Status-Text zuordnen, damit
            # der nackte OpenCode-Status von der Pi-Erklärung getrennt
            # geprüft wird (die Gesamtansicht enthält beide Varianten).
            return self.page.evaluate("""() => {
              const box = document.querySelector('[data-nv-harness-status]');
              if (!box) return {};
              const statuses = {};
              box.querySelectorAll('.nv-row').forEach(row => {
                const spans = row.querySelectorAll('span');
                const id = spans.length
                  ? (spans[0].textContent || '').trim() : '';
                const status = spans.length > 1
                  ? (spans[1].textContent || '').trim() : '';
                if (id) statuses[id] = status;
              });
              return statuses;
            }""")

        try:
            for lang, selection, bare, explanation, pi_status in cases:
                with self.subTest(lang=lang):
                    open_environment(lang)
                    harness = self.page.locator(
                        "[data-nv-harness-status]").first
                    harness.wait_for(state="visible", timeout=20000)
                    self.wait_until(
                        lambda: {"opencode", "pi"} <= set(harness_statuses()),
                        timeout=25,
                        message="Die Harness-Zeilen fehlen (%s): %s"
                                % (lang, harness_statuses()))
                    statuses = harness_statuses()
                    self.assertEqual(
                        bare, statuses["opencode"],
                        "OpenCode muss den nackten Status zeigen (%s): %s"
                        % (lang, statuses))
                    self.assertNotIn(
                        explanation, statuses["opencode"],
                        "OpenCode darf nicht als optionale Alternative zu "
                        "sich selbst erklärt werden (%s): %s"
                        % (lang, statuses))
                    self.assertEqual(
                        pi_status, statuses["pi"],
                        "Pi behält die Erklärung als optionale Alternative "
                        "(%s): %s" % (lang, statuses))
                    self.assertIn(selection, harness.inner_text() or "")
            self.assert_clean_page()
        finally:
            self.post_json("/api/language", {"language": "de"})

    def test_environment_optional_failed_check_is_not_shown_as_fail(self):
        """Ein optionaler fehlgeschlagener Check ist kein FEHL/FAIL.

        Vorbedingung: ``/api/doctor`` meldet ``disk_home`` als
        fehlgeschlagenes ``group=optional`` sowie ``git`` als
        fehlgeschlagenes ``group=required`` und ein ok-Pflichtfeld.
        Aktion: Umgebung in DE und EN öffnen.
        Erwartung: Die Disk-Zeile enthält „optional“, aber nicht
        FEHL/FAIL; die Pflicht-Fehlzeile bleibt FEHL/FAIL; die ok-Zeile
        bleibt OK.
        Fehlerfall: optionale Checks erscheinen wie Pflichtfehler.
        """
        entries = [
            {"key": "disk_home", "group": "optional", "label": "disk_home",
             "params": {}, "ok": False,
             "hint": "Less than 5 GB free.", "remediation": ""},
            {"key": "git", "group": "required", "label": "git",
             "params": {}, "ok": False,
             "hint": "Required for working.", "remediation": ""},
            {"key": "python3", "group": "required", "label": "python3",
             "params": {}, "ok": True, "hint": "", "remediation": ""},
        ]
        payload = {"entries": entries, "fresh": True,
                   "restart_required": False}

        def handler(route, _request):
            route.fulfill(status=200, content_type="application/json",
                          body=json.dumps(payload, ensure_ascii=False))

        self.page.route("**/api/doctor*", handler)
        cases = (("de", "FEHL"), ("en", "FAIL"))

        def open_environment(lang):
            self.post_json("/api/language", {"language": lang})
            # Der bereits geladene Kontext behält seine Sprache im
            # localStorage; ohne Setzen bliebe der zweite Durchlauf deutsch.
            if self.page.url not in ("", "about:blank"):
                self.page.evaluate(
                    "lang => (window.VIBE_I18N || window.I18N).set(lang)", lang)
            self.open_evaluations("environment")

        try:
            for lang, fail_label in cases:
                with self.subTest(lang=lang):
                    open_environment(lang)
                    doctor = self.page.locator("[data-nv-env-doctor]").first
                    doctor.wait_for(state="visible", timeout=20000)

                    def row_text(label):
                        row = doctor.locator(
                            "[data-nv-doctor-row]:has-text('%s')" % label).first
                        self.wait_until(
                            lambda: row.count() == 1
                            and bool((row.inner_text() or "").strip()),
                            timeout=25,
                            message="Die Doctor-Zeile %s fehlt" % label)
                        return row.inner_text() or ""

                    disk = row_text("disk_home")
                    self.wait_until(
                        lambda: "optional" in disk.lower(),
                        timeout=25,
                        message="Die optionale Disk-Zeile ist nicht als "
                                "optional gekennzeichnet (%s): %s"
                                % (lang, disk))
                    disk = row_text("disk_home")
                    self.assertNotIn(
                        fail_label, disk,
                        "Der optionale Disk-Check erscheint als %s (%s): %s"
                        % (fail_label, lang, disk))
                    git = row_text("git")
                    self.assertIn(
                        fail_label, git,
                        "Der Pflicht-Check erscheint nicht als %s (%s): %s"
                        % (fail_label, lang, git))
                    self.assertIn("OK", row_text("python3"))
            self.assert_clean_page()
        finally:
            self.post_json("/api/language", {"language": "de"})

    def test_environment_optional_doctor_failure_shows_hint_not_failure(self):
        """Name: Umgebung — optionaler Doctor-Fehlschlag ist ein Hinweis.
        Vorbedingung: ``/api/doctor`` per Attrappe mit einer fehlenden
        Pflichtzeile (``ReqGitCheck``), einer fehlenden optionalen Zeile
        (``OptDiskHomeCheck``) und einer erfüllten Zeile.
        Aktion: Auswertungen → ``environment`` öffnen.
        Erwartung: Die optionale Zeile zeigt die ``HINW``-Pille und kein
        ``FEHL``; die Pflichtzeile zeigt weiter ``FEHL`` und kein ``HINW``.
        Beide Zeilen behalten ein gültiges ``data-nv-ok`` (``true``/``false``),
        so dass bestehende Selektoren weiter funktionieren.
        """
        def entry(key, label, ok, group, hint=""):
            return {"key": key, "group": group, "label": label,
                    "params": {}, "ok": ok, "hint": hint, "remediation": ""}

        entries = [
            entry("git", "ReqGitCheck", False, "required", "Git fehlt"),
            entry("disk_home", "OptDiskHomeCheck", False, "optional",
                  "Less than 5 GB free"),
            entry("python3", "OkPythonCheck", True, "required"),
        ]

        def handler(route, _request):
            route.fulfill(
                status=200, content_type="application/json",
                body=json.dumps(
                    {"entries": entries, "fresh": True,
                     "restart_required": False}, ensure_ascii=False))

        self.page.route("**/api/doctor*", handler)
        self.open_evaluations("environment")

        optional = self.page.locator(
            "[data-nv-env-doctor] [data-nv-doctor-row]"
            ":has-text('OptDiskHomeCheck')")
        required = self.page.locator(
            "[data-nv-env-doctor] [data-nv-doctor-row]"
            ":has-text('ReqGitCheck')")
        self.wait_until(
            lambda: optional.count() == 1 and required.count() == 1,
            timeout=20,
            message="Die gemockten Doctor-Zeilen wurden nicht angezeigt")

        optional_text = optional.first.inner_text() or ""
        self.assertIn(
            "HINW", optional_text,
            "Die optionale Zeile zeigt keine Hinweis-Pille: "
            + repr(optional_text))
        self.assertNotIn(
            "FEHL", optional_text,
            "Die optionale Zeile wird als Fehler gerendert: "
            + repr(optional_text))
        required_text = required.first.inner_text() or ""
        self.assertIn(
            "FEHL", required_text,
            "Die fehlende Pflichtzeile zeigt keine Fehler-Pille: "
            + repr(required_text))
        self.assertNotIn(
            "HINW", required_text,
            "Die Pflichtzeile wird nur als Hinweis gerendert: "
            + repr(required_text))
        for label, row in (("optional", optional), ("required", required)):
            self.assertIn(
                row.first.get_attribute("data-nv-ok"), ("true", "false"),
                "Die %s-Zeile verlor ihr data-nv-ok-Attribut" % label)
        self.assert_clean_page()


class EvalTabsTest(F34ActivityEvalsBrowserTest):
    def test_eval_tabs_switch_without_full_reload(self):
        """Name: Auswertungen — Tabwechsel ohne Voll-Neurender.
        Vorbedingung: Auswertungen → ``costs`` mit aufgeklapptem Projekt
        (``[data-nv-cost-expand] aria-expanded == 'true'``).
        Aktion: ``button[data-nv-etab='runs']`` klicken, zurück auf ``costs``.
        Erwartung: ``[data-nv-eval-tabs]``/``button[data-nv-etab]``; URL zeigt
        ``#/evaluations/runs``; ``[data-nv-eval-panel='runs']`` sichtbar,
        ``[data-nv-eval-panel='costs']`` verborgen; beim Wechsel zurück ist das
        gleiche Dokument (Marker ``window.__h2``) und die Expansions-Stufe
        bleibt (``aria-expanded == 'true'``)."""
        self.open_evaluations("costs")
        self.page.evaluate(
            "() => { window.__h2 = document.querySelector('h2.nv-page-title'); }")
        expand = self.page.locator(
            "[data-nv-cost-projects] [data-nv-cost-expand]").first
        expand.wait_for(state="visible", timeout=20000)
        expand.click()
        self.page.locator("[data-nv-cost-detail]").first.wait_for(
            state="visible", timeout=20000)
        self.assertEqual(
            "true", self.page.locator(
                "[data-nv-cost-projects] [data-nv-cost-expand]").first.get_attribute("aria-expanded"))
        # Wechsel auf runs
        self.assertEqual(1, self.page.locator("[data-nv-etab='runs']").count())
        self.assertEqual(1, self.page.locator("[data-nv-etab='costs']").count())
        self.assertEqual(1, self.page.locator("[data-nv-etab='environment']").count())
        self.page.locator("[data-nv-etab='runs']").first.click()
        self.page.locator("[data-nv-eval-panel='runs']").first.wait_for(
            state="visible", timeout=20000)
        self.assertIn("evaluations/runs", self.page.url)
        self.assertTrue(self.page.locator("[data-nv-eval-panel='costs']").first.is_hidden())
        # Wechsel zurück auf costs — kein Reload
        self.page.locator("[data-nv-etab='costs']").first.click()
        self.page.locator("[data-nv-eval-panel='costs']").first.wait_for(
            state="visible", timeout=20000)
        self.assertTrue(self.page.evaluate(
            "() => window.__h2 === document.querySelector('h2.nv-page-title')"),
            "Tabwechsel hat einen Full-Neuladen ausgelöst")
        self.assertEqual(
            "true", self.page.locator("[data-nv-cost-expand]").first.get_attribute("aria-expanded"))


if __name__ == "__main__":
    unittest.main()
