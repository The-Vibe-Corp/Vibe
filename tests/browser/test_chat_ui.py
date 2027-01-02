"""Chat-Oberfläche: Nova als schwebender Support-Chat.

Aufruf: PLAYWRIGHT_BROWSERS_PATH=$HOME/.cache/ms-playwright \
        python3 -m unittest tests.browser.test_chat_ui -v

Der Chat ist nur sichtbar, wenn ein globaler Agent die reservierte Rolle
``vibe`` trägt (GH-278). Die Abnahme startet das echte Dashboard mit
isoliertem HOME/VIBE, hängt eine ``opencode``-Attrappe in den PATH und prüft
die DOM-Zusagen des Vertrags (``data-nv-chat-*``): Öffnen, Minimieren,
Antwort mit Markdown/Hervorhebung/ internem Link, Sitzungsliste, Fragekarte
und Lokalisierung.
"""

import shutil
import socket
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
WEB = REPO / "bin" / "vibe-web.py"
CHAT_JS = REPO / "bin" / "web" / "nova-chat.js"

REASONING_SENTINEL = "INTERNER-DENK-SENTINEL-278"
TOOL_SECRET = "GEHEIMES-WERKZEUG-ARGUMENT-GH-473"

# Antwort der opencode-Attrappe: Markdown mit fenced bash-Code (Zahlen,
# Pfad und Zeichenkette liefern Hervorhebungs-Token), internen Links für die
# Dashboard-Navigation und einem externen Link (kein Navigations-Button).
REPLY_TEXT = (
    "Hier ist **Nova**, dein Vibe-Support.\n\n"
    "```bash\n"
    'echo "hallo" > /tmp/notiz.txt && vibe verify --jobs 4\n'
    "```\n\n"
    # Jeder Link steht in einem eigenen Absatz: chatInline() erzeugt je Absatz
    # eine eigene Closure. Mehrere Links in einem Absatz loesen derzeit alle
    # denselben (zuletzt geparsten) href aus - siehe Hinweis an den Coder.
    "Mehr unter [Einstellungen](#/settings).\n\n"
    "[Projekt](#/project/demo/work).\n\n"
    "[Agent](#/agents/vibe-agent).\n\n"
    "Extern: [Vibe](https://vibe.example.org)."
)

FAKE_OPENCODE_TEMPLATE = '''#!/usr/bin/env python3
"""opencode-Attrappe der Chat-Abnahme: liefert JSON-Ereignisse, kein Netz."""
import json
import os
import sys
import time

REPLY = __REPLY__
TOOL_SECRET = __TOOL_SECRET__


def record(argv):
    target = os.environ.get("FAKE_OPENCODE_CALLS", "")
    if target:
        with open(target, "a", encoding="utf-8") as handle:
            handle.write(json.dumps(argv, ensure_ascii=False) + "\\n")


def emit(event):
    sys.stdout.write(json.dumps(event, ensure_ascii=False) + "\\n")
    sys.stdout.flush()


def main(argv):
    record(argv)
    if argv[:1] == ["--version"]:
        print("opencode v2.1.4")
        return 0
    if argv[:1] == ["models"]:
        print("opencode/vibe-modell")
        return 0
    if argv[:1] != ["run"]:
        return 2
    tool_name = os.environ.get("FAKE_OPENCODE_TOOL", "")
    if tool_name:
        emit({"type": "tool_use",
              "part": {"tool": tool_name,
                       "state": {"status": "completed",
                                 "input": {"command": TOOL_SECRET,
                                           "description": TOOL_SECRET,
                                           "filePath": "/" + TOOL_SECRET}},
                       "result": TOOL_SECRET},
              "sessionID": "ses_chat_fake"})
    hold = os.environ.get("FAKE_OPENCODE_HOLD", "")
    if hold:
        deadline = time.time() + 25
        while os.path.exists(hold) and time.time() < deadline:
            time.sleep(0.05)
    session = "ses_chat_fake"
    emit({"type": "reasoning",
          "part": {"text": "__SENTINEL__"},
          "sessionID": session})
    emit({"type": "text", "part": {"text": REPLY}, "sessionID": session})
    flag = os.environ.get("FAKE_OPENCODE_ERROR_FLAG", "")
    if flag and os.path.exists(flag):
        return 3
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
'''

FAKE_OPENCODE = (
    FAKE_OPENCODE_TEMPLATE.replace("__REPLY__", repr(REPLY_TEXT))
    .replace("__SENTINEL__", REASONING_SENTINEL)
    .replace("__TOOL_SECRET__", repr(TOOL_SECRET))
)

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


import http.client  # noqa: E402
import json  # noqa: E402
import os  # noqa: E402
import re  # noqa: E402
import signal  # noqa: E402
import subprocess  # noqa: E402
import sys  # noqa: E402
import tempfile  # noqa: E402
import time  # noqa: E402
import unittest  # noqa: E402
import urllib.parse  # noqa: E402

_BROWSERS = os.environ.get("PLAYWRIGHT_BROWSERS_PATH")
if not _BROWSERS:
    _DEFAULT = Path.home() / ".cache" / "ms-playwright"
    if _DEFAULT.is_dir():
        os.environ["PLAYWRIGHT_BROWSERS_PATH"] = str(_DEFAULT)

from playwright.sync_api import Error as PlaywrightError  # noqa: E402
from playwright.sync_api import sync_playwright  # noqa: E402

CHAT_WAIT = 15
REPLY_WAIT = 25


class ChatUiTest(unittest.TestCase):
    """Dashboard, Browser, opencode-Attrappe, isoliertes VIBE-Root."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        cls.root = Path(cls.tmp.name)
        cls.home = cls.root / "home"
        cls.agents_dir = cls.home / ".config" / "opencode" / "agents"
        cls.agents_dir.mkdir(parents=True)
        cls.state = cls.root / "_state"
        cls.state.mkdir()
        cls.log_dir = cls.root / "_logs"
        cls.log_dir.mkdir()
        cls.fakebin = cls.root / "fakebin"
        cls.fakebin.mkdir()
        cls.calls = cls.fakebin / "opencode.calls.jsonl"
        fake = cls.fakebin / "opencode"
        fake.write_text(FAKE_OPENCODE, encoding="utf-8")
        fake.chmod(0o755)
        (cls.root / "tmp").mkdir()
        (cls.root / "tmux").mkdir()

        cls.port = free_port()
        env = os.environ.copy()
        for key in list(env):
            if key.startswith("VIBE") or key.startswith("SANDBOX") or key in (
                    "TMUX", "TMUX_PANE"):
                env.pop(key, None)
        env.update({
            "VIBE": str(cls.root),
            "VIBE_NO_CONTAINER": "1",
            "VIBE_ASSISTANT_SANDBOX": "off",
            "VIBE_UI_PORT": str(cls.port),
            "VIBE_STATE": str(cls.state),
            "VIBE_RUNTIME": str(cls.log_dir),
            "HOME": str(cls.home),
            "TMPDIR": str(cls.root / "tmp"),
            "TMUX_TMPDIR": str(cls.root / "tmux"),
            "VIBE_CONFIG_FILE": str(
                cls.home / ".config" / "vibe" / "config.json"),
            "PATH": str(cls.fakebin) + os.pathsep + env.get("PATH", ""),
            "FAKE_OPENCODE_CALLS": str(cls.calls),
            "FAKE_OPENCODE_ERROR_FLAG": str(cls.fakebin / "error.flag"),
            "FAKE_OPENCODE_HOLD": str(cls.fakebin / "hold.flag"),
            "FAKE_OPENCODE_TOOL": "bash",
            "PYTHONDONTWRITEBYTECODE": "1",
        })
        cls.env = env
        cls.server_log = open(cls.root / "web-server.log", "w", encoding="utf-8")
        cls.proc = subprocess.Popen(
            [sys.executable, str(WEB)], env=env,
            stdout=cls.server_log, stderr=subprocess.STDOUT, text=True,
            start_new_session=True)
        cls.pgid = os.getpgid(cls.proc.pid)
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
            if cls.proc.poll() is None:
                cls.proc.terminate()
                try:
                    cls.proc.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    cls.proc.kill()
                    cls.proc.wait()
            try:
                os.killpg(cls.pgid, signal.SIGKILL)
            except (ProcessLookupError, PermissionError):
                pass
            cls.server_log.close()
            cls.tmp.cleanup()

    # ---------- Umgebung je Test ----------

    def setUp(self):
        self._reset_fixture()
        self.page_errors = []
        self.context = self.browser.new_context(
            viewport={"width": 1400, "height": 900})
        self.page = self.context.new_page()
        self.page.on("pageerror",
                     lambda error: self.page_errors.append(str(error)))

    def tearDown(self):
        self.page.close()
        self.context.close()

    def _reset_fixture(self):
        """Agenten-, Profil- und Laufzeit-Fixture neu schreiben."""
        for item in self.agents_dir.glob("*.md"):
            item.unlink()
        (self.agents_dir / "vibe-agent.md").write_text(
            VIBE_AGENT, encoding="utf-8")
        self.write_profiles({"vibe-agent": "vibe"})
        for folder in (self.log_dir / "chat", self.log_dir / "questions"):
            if folder.exists():
                for item in folder.iterdir():
                    if item.is_dir():
                        shutil.rmtree(item, ignore_errors=True)
                    elif item.is_file():
                        item.unlink()
        if self.calls.exists():
            self.calls.unlink()
        if (self.fakebin / "error.flag").exists():
            (self.fakebin / "error.flag").unlink()
        (self.fakebin / "hold.flag").unlink(missing_ok=True)

    # ---------- Helfer ----------

    def write_profiles(self, rollen):
        (self.state / "profiles.json").write_text(
            json.dumps({"rollen": rollen}, ensure_ascii=False), encoding="utf-8")

    def write_session(self, sid, title, mtime, messages=None):
        """Sitzungsdatei im vertraglichen Laufzeitformat anlegen."""
        folder = self.log_dir / "chat"
        folder.mkdir(parents=True, exist_ok=True)
        record = {
            "id": sid,
            "title": title,
            "created": "2026-12-10T09:00:00Z",
            "updated": "2026-12-10T09:05:00Z",
            "opencode_session": "",
            "messages": messages or [],
        }
        path = folder / (sid + ".json")
        path.write_text(
            json.dumps(record, ensure_ascii=False, indent=1) + "\n",
            encoding="utf-8")
        os.utime(path, (mtime, mtime))

    def write_job(self, sid, **overrides):
        """Laufenden Auftrag einer anderen Dashboard-Instanz persistieren.

        Besitzer und Agent verweisen auf den lebenden Testprozess, damit die
        Server-Instanz den Auftrag nicht als verwaist abgleicht.
        """
        folder = self.log_dir / "chat" / "jobs"
        folder.mkdir(parents=True, exist_ok=True)
        record = {
            "id": "cj_wieder",
            "chat": sid,
            "state": "running",
            "session": "",
            "message": "",
            "code": "",
            "params": {},
            "timeout": 300,
            "timeout_source": "default",
            "started": time.time() - 5,
            "ended": 0,
            "generation": 1,
            "owner_pid": os.getpid(),
            "owner_instance": "other-dashboard-instance",
            "agent_pid": os.getpid(),
            "agent_pgid": 0,
            "progress": {"tool": "bash", "at": time.time() - 2},
            "stop_reason": "",
        }
        record.update(overrides)
        path = folder / (sid + ".json")
        path.write_text(
            json.dumps(record, ensure_ascii=False, indent=1) + "\n",
            encoding="utf-8")
        return path

    def write_timeout_job(self, sid):
        """Persistierten Auftrag mit Timeout-Endzustand schreiben."""
        return self.write_job(
            sid,
            state="error",
            code="job.timeout",
            params={"seconds": 300},
            message="Zeitüberschreitung: Der Agent hat nicht innerhalb von "
                    "300 Sekunden geantwortet.",
            ended=time.time(),
            progress=None,
        )

    def track_chat_requests(self, sid):
        """Zeichnet Sitzungsabfragen an ``/api/chat?session=<sid>`` auf."""
        urls = []
        needle = "/api/chat?session=" + sid

        def record(request):
            if needle in request.url:
                urls.append(request.url)

        self.page.on("request", record)
        return urls

    def track_chat_session_requests(self):
        """Zeichnet GETs an ``/api/chat?session=<sid>`` je Sitzung auf."""
        seen = {}

        def record(request):
            if "/api/chat?session=" not in request.url:
                return
            query = urllib.parse.urlparse(request.url).query
            sid = urllib.parse.parse_qs(query).get("session", [""])[0]
            if sid:
                seen.setdefault(sid, []).append(request.url)

        self.page.on("request", record)
        return seen

    def track_chat_poll_responses(self):
        """Zeichnet jede GET-Sitzungsabfrage samt geliefertem logischem Status auf.

        Der Handler reicht die echte Antwort durch und liest nur ``job.state``
        und ``job.status`` mit, damit Poll-Verläufe deterministisch prüfbar sind.
        """
        entries = []
        pattern = re.compile(r"/api/chat(?:\?|$)")

        def record(route):
            request = route.request
            if request.method != "GET" or "session=" not in request.url:
                route.continue_()
                return
            response = route.fetch()
            body = response.text()
            try:
                data = json.loads(body)
            except ValueError:
                data = {}
            job = (data.get("job") if isinstance(data, dict) else None) or {}
            entries.append({
                "url": request.url,
                "state": job.get("state"),
                "status": job.get("status") or job.get("state"),
                "body": body,
            })
            route.fulfill(
                status=response.status,
                content_type="application/json",
                body=body,
            )

        self.page.route(pattern, record)
        return entries

    def wait_for_chat_status(self, text, state, timeout=REPLY_WAIT,
                             message=""):
        """Wartet auf sichtbaren Statustext und passenden ``data-state``."""
        status = self.page.locator("[data-nv-chat-status]")
        self.wait_for_visible_text(
            status, text, timeout=timeout,
            message=message or "Chat-Status fehlt: " + repr(text))
        self.wait_for_attribute(
            status, "data-state", state, timeout=timeout,
            message="Chat-Status hat nicht den erwarteten data-state "
                    + repr(state))
        return status

    def assert_chat_controls(self, cancel_visible, cancel_label=None,
                             send_enabled=True, timeout=CHAT_WAIT):
        """Prüft Sichtbarkeit/Beschriftung des Abbruchknopfs und den Sende-Knopf."""
        cancel = self.page.locator("button[data-nv-chat-cancel]")
        send = self.page.locator("button[data-nv-chat-send]")
        if cancel_visible:
            self.wait_until(
                lambda: cancel.count() > 0 and cancel.first.is_visible(),
                timeout=timeout,
                message="Der Abbruchknopf ist nicht sichtbar")
            if cancel_label is not None:
                self.assertEqual(
                    cancel_label, (cancel.first.inner_text() or "").strip(),
                    "Falsche Beschriftung des Abbruchknopfs")
            self.assertTrue(
                cancel.first.is_enabled(),
                "Der sichtbare Abbruchknopf ist deaktiviert")
        else:
            self.wait_until(
                lambda: cancel.count() == 0 or not cancel.first.is_visible(),
                timeout=timeout,
                message="Der Abbruchknopf ist sichtbar, obwohl er verborgen "
                        "sein muss")
        if send_enabled:
            self.wait_until(
                send.is_enabled, timeout=timeout,
                message="Der Sende-Knopf ist nicht aktiviert")
        else:
            self.wait_until(
                lambda: not send.is_enabled(), timeout=timeout,
                message="Der Sende-Knopf ist nicht deaktiviert")

    def assert_no_background_or_refresh_ui(self):
        """Die entfernten Hintergrund-/Aktualisierungselemente existieren nicht."""
        self.assertEqual(
            0, self.page.locator("[data-nv-chat-background]").count(),
            "Das entfernte Hintergrund-Element ist noch im DOM")
        self.assertEqual(
            0, self.page.locator("[data-nv-chat-refresh]").count(),
            "Der entfernte Aktualisierungshinweis ist noch im DOM")
        panel = self.page.locator("[data-nv-chat-panel]")
        text = (panel.inner_text() or "") if panel.count() else ""
        folded = text.casefold()
        self.assertNotIn(
            "hintergrund", folded,
            "Die Chat-Oberfläche nennt noch einen Hintergrundauftrag: "
            + repr(text))
        self.assertNotIn(
            "background", folded,
            "Die Chat-Oberfläche nennt noch einen Hintergrundauftrag: "
            + repr(text))

    def select_chat_session(self, sid):
        select = self.session_select()
        self.wait_until(
            lambda: sid in (
                select.locator("option").evaluate_all(
                    "nodes => nodes.map(node => node.value)") or []
            ),
            timeout=REPLY_WAIT,
            message="Die wiederhergestellte Sitzung fehlt in der Auswahl: "
                    + sid)
        select.select_option(sid)

    def write_question(self, qid, text, options, free_text=True, origin=None):
        folder = self.log_dir / "questions"
        folder.mkdir(parents=True, exist_ok=True)
        record = {
            "id": qid,
            "project": "proj",
            "agent": "vibe-agent",
            "text": text,
            "options": options,
            "free_text": free_text,
            "created": "2026-12-10T09:00:00Z",
        }
        if origin is not None:
            record["origin"] = origin
        (folder / (qid + ".json")).write_text(
            json.dumps(record, ensure_ascii=False, indent=1) + "\n",
            encoding="utf-8")

    def answer_file(self, qid):
        return self.log_dir / "questions" / (qid + ".answer.json")

    def chat_sessions(self):
        folder = self.log_dir / "chat"
        return sorted(folder.glob("c*.json")) if folder.exists() else []

    def chat_root(self):
        return self.page.locator("div.nv-chat[data-nv-chat]")

    def chat_state(self):
        root = self.chat_root()
        if root.count() == 0:
            return None
        return root.get_attribute("data-nv-chat-state")

    def session_select(self):
        return self.page.locator("select[data-nv-chat-sessions]")

    def messages(self):
        return self.page.locator(
            "article.nv-chat-msg[data-nv-chat-message]")

    def messages_text(self):
        area = self.page.locator("[data-nv-chat-messages]")
        return area.inner_text() if area.count() else ""

    def wait_until(self, predicate, timeout=CHAT_WAIT,
                   message="Bedingung nicht erfüllt"):
        deadline = time.time() + timeout
        while time.time() < deadline:
            try:
                if predicate():
                    return
            except PlaywrightError:
                pass
            self.page.wait_for_timeout(100)
        self.fail(message)

    def boot(self):
        self.page.goto(self.base + "/#t=" + self.token)
        self.page.locator("main#nv-main[data-nv-view='home']").wait_for(
            state="visible", timeout=25000)

    def wait_for_text(self, locator, expected, timeout=CHAT_WAIT, message=""):
        """Wartet auf ``expected`` im Text; der Fehler nennt den letzten Stand."""
        deadline = time.time() + timeout
        last = ""
        while time.time() < deadline:
            try:
                if locator.count():
                    last = locator.first.inner_text() or ""
                    if expected in last:
                        return last
            except PlaywrightError:
                pass
            self.page.wait_for_timeout(100)
        self.fail(
            (message or "Text nicht erschienen")
            + ": erwartet " + repr(expected) + ", zuletzt " + repr(last))

    def wait_for_visible_text(self, locator, expected, timeout=CHAT_WAIT,
                              message=""):
        """Wartet auf sichtbaren Text; Teilstring ohne Groß-/Kleinschreibung."""
        deadline = time.time() + timeout
        last = ""
        visible = False
        while time.time() < deadline:
            try:
                if locator.count():
                    node = locator.first
                    if node.is_visible():
                        visible = True
                        last = node.inner_text() or ""
                        if expected.lower() in last.lower():
                            return last
            except PlaywrightError:
                pass
            self.page.wait_for_timeout(100)
        self.fail(
            (message or "Sichtbarer Text nicht erschienen")
            + ": erwartet " + repr(expected) + ", zuletzt " + repr(last)
            + ("" if visible else " (nicht sichtbar)"))

    def open_chat(self):
        """Startseite öffnen und den Chat sicher im Zustand ``open`` halten."""
        self.boot()
        self.ensure_chat_open()

    def ensure_chat_open(self):
        """Chat nach einem bereits geladenen Dokument öffnen (oder offen lassen)."""
        self.chat_root().wait_for(state="attached", timeout=CHAT_WAIT * 1000)
        if self.chat_state() != "open":
            launcher = self.page.locator("button[data-nv-chat-launcher]")
            launcher.wait_for(state="visible", timeout=CHAT_WAIT * 1000)
            launcher.click()
        self.wait_until(
            lambda: self.chat_state() == "open",
            timeout=CHAT_WAIT,
            message="Der Chat öffnet sich nicht (data-nv-chat-state != open)")

    def wait_for_attribute(self, locator, attribute, expected, timeout=CHAT_WAIT,
                           message=""):
        """Wartet, bis ``locator`` an ``attribute`` den Wert ``expected`` trägt."""
        deadline = time.time() + timeout
        last = None
        while time.time() < deadline:
            try:
                if locator.count():
                    last = locator.first.get_attribute(attribute)
                    if last == expected:
                        return
            except PlaywrightError:
                pass
            self.page.wait_for_timeout(100)
        self.fail(
            (message or "Attribut nicht erreicht")
            + ": " + attribute + " erwartet " + repr(expected)
            + ", zuletzt " + repr(last))

    def panel_box(self):
        """Bounding Box des Chat-Panels (für die Vollbild-Prüfung)."""
        panel = self.page.locator("section[data-nv-chat-panel]")
        panel.wait_for(state="visible", timeout=CHAT_WAIT * 1000)
        return panel.bounding_box()

    def send(self, text):
        field = self.page.locator("textarea[data-nv-chat-input]")
        field.wait_for(state="visible", timeout=CHAT_WAIT * 1000)
        field.fill(text)
        self.page.locator("button[data-nv-chat-send]").click()

    def mark_setup_seen(self):
        """Markiert die Ersteinrichtung als gesehen (verhindert den
        automatischen Wechsel auf ``#/setup`` nach einem Reload)."""
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        try:
            conn.request(
                "POST", "/api/setup",
                body=json.dumps({"action": "seen"}).encode("utf-8"),
                headers={
                    "Host": f"127.0.0.1:{self.port}",
                    "X-Token": self.token,
                    "Content-Type": "application/json",
                })
            conn.getresponse().read()
        finally:
            conn.close()

    def post_language(self, lang):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        try:
            conn.request(
                "POST", "/api/language",
                body=json.dumps({"language": lang}).encode("utf-8"),
                headers={
                    "Host": f"127.0.0.1:{self.port}",
                    "X-Token": self.token,
                    "Content-Type": "application/json",
                })
            conn.getresponse().read()
        finally:
            conn.close()

    def chat_texts(self):
        """Sichtbare, lokalisierte Chat-Texte für den Sprachvergleich."""
        title = self.page.locator("[data-nv-chat-title]")
        launcher = self.page.locator("button[data-nv-chat-launcher]")
        field = self.page.locator("textarea[data-nv-chat-input]")
        return {
            "title": title.inner_text().strip() if title.count() else "",
            "launcher": (launcher.get_attribute("aria-label") or "").strip()
                        if launcher.count() else "",
            "placeholder": (field.get_attribute("placeholder") or "").strip()
                           if field.count() else "",
        }

    def central_agent_current_text(self):
        node = self.page.locator("[data-nv-central-agent-current]")
        return (node.first.inner_text() or "").strip() if node.count() else ""

    def set_central_agent_via_card(self, name):
        """Wählt einen globalen Agenten im Auswahl-Control der Zentral-Karte aus.

        Spiegel des Musters aus ``CentralVibeAgentTest`` in
        ``test_agents_ui.py``: natives ``select`` direkt wählen, sonst das
        Widget öffnen und die Option anklicken.
        """
        select = self.page.locator("[data-nv-central-agent-select]").first
        select.wait_for(state="attached", timeout=20000)
        if select.evaluate("(node) => node.tagName.toLowerCase()") == "select":
            select.select_option(name)
            return
        select.click()
        option = self.page.get_by_role("option", name=name, exact=True)
        if option.count():
            option.first.click()
            return
        self.page.locator(
            "[data-nv-value='" + name + "'], [data-nv-option='" + name + "']"
        ).first.click()

    def assert_no_page_errors(self):
        self.assertEqual(
            [], self.page_errors, "Die Oberfläche erzeugte JavaScript-Fehler")

    # ---------- Fälle ----------

    def test_chat_is_hidden_without_a_vibe_agent(self):
        """Vorbedingung: profiles.json enthält keine Rolle ``vibe``.

        Aktion: Oberfläche starten.

        Erwartung: Die Chat-Wurzel ``div.nv-chat[data-nv-chat]`` existiert,
        ist aber ``hidden`` und im Zustand ``closed``; der Launcher ist nicht
        sichtbar und es wird keine Chat-Sitzung angelegt. Ohne den universellen
        Vibe-Agenten steht der Chat nicht zur Verfügung (Ticket).
        """
        self.write_profiles({})

        self.boot()

        root = self.chat_root()
        root.wait_for(state="attached", timeout=CHAT_WAIT * 1000)
        self.assertEqual("closed", root.get_attribute("data-nv-chat-state") or "closed")
        self.assertIsNotNone(
            root.get_attribute("hidden"),
            "Ohne Vibe-Agenten muss die Chat-Wurzel verborgen sein")
        self.assertFalse(
            self.page.locator("button[data-nv-chat-launcher]").is_visible(),
            "Ohne Vibe-Agenten darf der Launcher nicht sichtbar sein")
        self.assertEqual([], self.chat_sessions(), "Ohne Agent darf keine Sitzung entstehen")
        self.assert_no_page_errors()

    def test_launcher_appears_when_central_agent_is_assigned_without_reload(self):
        """Vorbedingung: profiles.json enthält keine Rolle ``vibe``; der
        globale Agent ``vibe-agent`` existiert als Datei.

        Aktion: Startseite öffnen (Launcher verborgen), Fenster-Marker setzen,
        ohne Neuladen nach ``#/agents`` navigieren und dort über die Karte für
        den zentralen Vibe-Agenten ``vibe-agent`` wählen und mit
        ``[data-nv-central-agent-save]`` speichern.

        Erwartung: Die Karte zeigt ``vibe-agent`` als aktuellen zentralen
        Agenten und ``profiles.json`` trägt die Rolle ``vibe``; der
        Fenster-Marker überlebt (kein Reload) und der echte Launcher
        ``button[data-nv-chat-launcher]`` wird ohne Reload sichtbar. Bisher
        blieb er bis zu einem vollständigen Neuladen der Seite verborgen,
        weil die Verfügbarkeit nur beim Laden des Chat-Moduls geprüft wurde.
        """
        self.write_profiles({})
        self.boot()

        root = self.chat_root()
        root.wait_for(state="attached", timeout=CHAT_WAIT * 1000)
        launcher = self.page.locator("button[data-nv-chat-launcher]")
        self.assertFalse(
            launcher.is_visible(),
            "Ohne Vibe-Agenten darf der Launcher nicht sichtbar sein")

        marker = self.page.evaluate(
            "() => { window.__nvChatNoReloadMarker = 'marker-' + Date.now();"
            " return window.__nvChatNoReloadMarker; }")

        self.page.goto(self.base + "/#/agents")
        self.page.locator("main#nv-main[data-nv-view='agents']").wait_for(
            state="visible", timeout=25000)
        card = self.page.locator("[data-nv-central-agent]").first
        card.wait_for(state="visible", timeout=20000)

        self.set_central_agent_via_card("vibe-agent")
        self.page.locator("[data-nv-central-agent-save]").first.click()

        self.wait_until(
            lambda: "vibe-agent" in self.central_agent_current_text(),
            message="Die Karte zeigt den gespeicherten zentralen Agenten nicht: "
            + self.central_agent_current_text())
        roles = json.loads(
            (self.state / "profiles.json").read_text(encoding="utf-8")
        ).get("rollen", {})
        self.assertEqual("vibe", roles.get("vibe-agent"))
        self.assertEqual(
            marker, self.page.evaluate("() => window.__nvChatNoReloadMarker"),
            "Die Seite wurde beim Zuweisen neu geladen")

        self.wait_until(
            launcher.is_visible,
            timeout=30,
            message="Der Launcher erscheint nicht, nachdem der zentrale "
            "Vibe-Agent ohne Neuladen zugewiesen wurde")
        self.assert_no_page_errors()

    def test_launcher_appears_when_vibe_role_is_added_externally_without_reload(self):
        """Vorbedingung: profiles.json enthält keine Rolle ``vibe``.

        Aktion: Startseite öffnen (Launcher verborgen), Fenster-Marker setzen
        und die Rolle ``vibe`` für ``vibe-agent`` direkt in ``profiles.json``
        schreiben (keine UI-Aktion in diesem Fenster, z. B. Änderung in einem
        anderen Tab oder extern).

        Erwartung: Der Fenster-Marker überlebt (kein Reload) und der echte
        Launcher ``button[data-nv-chat-launcher]`` wird ohne Reload sichtbar,
        sobald die periodische Prüfung die neue Verfügbarkeit sieht.
        """
        self.write_profiles({})
        self.boot()

        root = self.chat_root()
        root.wait_for(state="attached", timeout=CHAT_WAIT * 1000)
        launcher = self.page.locator("button[data-nv-chat-launcher]")
        self.assertFalse(
            launcher.is_visible(),
            "Ohne Vibe-Agenten darf der Launcher nicht sichtbar sein")

        marker = self.page.evaluate(
            "() => { window.__nvChatNoReloadMarker = 'marker-' + Date.now();"
            " return window.__nvChatNoReloadMarker; }")

        self.write_profiles({"vibe-agent": "vibe"})

        self.wait_until(
            launcher.is_visible,
            timeout=30,
            message="Der Launcher erscheint nicht, nachdem die Rolle ``vibe`` "
            "extern gesetzt wurde")
        self.assertEqual(
            marker, self.page.evaluate("() => window.__nvChatNoReloadMarker"),
            "Die Seite wurde beim externen Setzen neu geladen")
        self.assert_no_page_errors()

    def test_launcher_is_visible_with_a_vibe_agent_and_open_starts_a_session(self):
        """Vorbedingung: globaler Agent ``vibe-agent`` mit Rolle ``vibe``.

        Aktion: Startseite öffnen und den Launcher klicken.

        Erwartung: Der Launcher ``button[data-nv-chat-launcher]`` ist sichtbar,
        der Zustand wechselt zu ``open``, das Panel erscheint, und genau eine
        neue Chat-Sitzung liegt in ``<runtime>/chat`` samt Sitzungsauswahl.
        """
        self.boot()

        launcher = self.page.locator("button[data-nv-chat-launcher]")
        launcher.wait_for(state="visible", timeout=CHAT_WAIT * 1000)
        self.assertEqual("closed", self.chat_state() or "closed")

        launcher.click()

        self.wait_until(lambda: self.chat_state() == "open")
        self.assertTrue(
            self.page.locator("section[data-nv-chat-panel]").is_visible(),
            "Das Chat-Panel ist nicht sichtbar")
        self.wait_until(
            lambda: len(self.chat_sessions()) == 1,
            message="Das Öffnen startet keine neue Chat-Sitzung")
        select = self.session_select()
        self.wait_until(
            lambda: select.locator("option").count() == 1,
            message="Die Sitzungsauswahl zeigt die neue Sitzung nicht")
        self.assert_no_page_errors()

    def test_minimize_and_maximize_keep_the_messages(self):
        """Vorbedingung: Chat offen mit einer gesendeten Nachricht.

        Aktion: Minimieren ``button[data-nv-chat-minimize]``, dann über den
        Launcher wieder öffnen.

        Erwartung: Der Zustand geht ``open`` → ``min`` → ``open``; die Zahl der
        Nachrichten und der Bestand der Chat-Sitzungen bleiben unverändert
        (keine neue Sitzung, kein Verlust).
        """
        self.open_chat()
        self.send("Bitte hilf mir")
        self.wait_until(
            lambda: self.messages().count() >= 2,
            timeout=REPLY_WAIT,
            message="Die Antwort erscheint nicht")
        before_messages = self.messages().count()
        before_sessions = [path.name for path in self.chat_sessions()]

        self.page.locator("button[data-nv-chat-minimize]").click()
        self.wait_until(lambda: self.chat_state() == "min")

        launcher = self.page.locator("button[data-nv-chat-launcher]")
        launcher.wait_for(state="visible", timeout=CHAT_WAIT * 1000)
        launcher.click()
        self.wait_until(lambda: self.chat_state() == "open")

        self.assertEqual(before_messages, self.messages().count())
        self.assertEqual(before_sessions, [path.name for path in self.chat_sessions()])
        self.assert_no_page_errors()

    def test_send_shows_reply_with_highlighting_link_and_without_reasoning(self):
        """Vorbedingung: Chat offen, opencode-Attrappe liefert Reasoning- und
        Text-Ereignis.

        Aktion: Nachricht senden, Antwort abwarten, Code und Link prüfen, den
        internen Link ``#/settings`` klicken.

        Erwartung: Die Assistenten-Antwort ist lesbarer Markdown mit
        ``pre.nv-chat-code > code`` und mindestens einem ``hl-*``-Span; der
        Link ``a[data-nv-chat-link]`` navigiert zur Einstellungsansicht; der
        Reasoning-Sentinel erscheint nirgends. Der opencode-Aufruf nutzt den
        vertraglichen Befehl (``--format json``, ``--agent``), ohne
        ``--session`` beim ersten Auftrag.
        """
        self.open_chat()

        self.send("Wie prüfe ich das?")

        self.wait_until(
            lambda: "Wie prüfe ich das?" in self.messages_text(),
            message="Die gesendete Nachricht erscheint nicht")
        self.wait_until(
            lambda: "Hier ist" in self.messages_text(),
            timeout=REPLY_WAIT,
            message="Die Antwort der Attrappe erscheint nicht")
        assistant = self.page.locator(
            "article.nv-chat-msg[data-nv-chat-message][data-role='assistant']")
        self.assertGreaterEqual(assistant.count(), 1)

        code = self.page.locator("pre.nv-chat-code > code")
        code.first.wait_for(state="visible", timeout=CHAT_WAIT * 1000)
        spans = code.first.locator("span")
        self.assertGreater(spans.count(), 0, "Der Codeblock ist nicht hervorgehoben")
        classes = spans.evaluate_all("nodes => nodes.map(node => node.className)")
        self.assertTrue(
            any(name.startswith("hl-")
                for value in classes for name in value.split()),
            "Kein Hervorhebungs-Token (hl-*) im Codeblock: " + repr(classes))

        link = self.page.locator("a[data-nv-chat-link][href='#/settings']")
        link.first.wait_for(state="visible", timeout=CHAT_WAIT * 1000)
        link.first.click()
        self.page.locator(
            "main#nv-main[data-nv-view='settings']").wait_for(
                state="visible", timeout=25000)
        self.assertIn("#/settings", self.page.evaluate("() => location.hash"))
        self.assertTrue(
            self.chat_root().is_visible(),
            "Der Chat verschwindet beim Ansichtswechsel")

        self.assertNotIn(
            REASONING_SENTINEL, self.messages_text(),
            "Reasoning wurde in der Oberfläche angezeigt")

        calls = [
            json.loads(line)
            for line in self.calls.read_text(encoding="utf-8").splitlines()
            if line.strip()
        ]
        runs = [argv for argv in calls if argv[:1] == ["run"]]
        self.assertEqual(1, len(runs), "Es wurde nicht genau ein Agentenlauf gestartet")
        argv = runs[0]
        self.assertIn("--format", argv)
        self.assertEqual("json", argv[argv.index("--format") + 1])
        self.assertIn("--agent", argv)
        self.assertEqual("vibe-agent", argv[argv.index("--agent") + 1])
        self.assertNotIn("--session", argv)
        self.assert_no_page_errors()

    def test_sent_message_survives_reload_while_the_reply_is_running(self):
        """Vorbedingung: Chat offen, die opencode-Attrappe wartet über den
        Hold-Marker, also läuft der Auftrag noch ohne Antwort.

        Aktion: Nachricht senden, warten bis der Lauf begonnen hat, die Seite
        neu laden, Chat öffnen, die gesendete Nachricht prüfen und danach den
        Hold-Marker entfernen.

        Erwartung: Die gesendete Nachricht steht nach dem Reload weiterhin im
        Chatverlauf; nach Freigabe erscheint die Antwort der Attrappe im
        selben Verlauf. Fehlerfall: der Reload zeigt einen leeren Chat oder
        die Antwort bleibt aus.
        """
        hold = self.fakebin / "hold.flag"
        hold.write_text("hold", encoding="utf-8")
        self.addCleanup(lambda: hold.unlink(missing_ok=True))
        text = "Bleibt während der laufenden Antwort sichtbar"

        self.open_chat()
        self.send(text)
        self.wait_until(
            lambda: text in self.messages_text(),
            message="Die gesendete Nachricht erscheint vor dem Reload nicht")

        def run_started():
            if not self.calls.exists():
                return False
            for line in self.calls.read_text(encoding="utf-8").splitlines():
                if not line.strip():
                    continue
                if json.loads(line)[:1] == ["run"]:
                    return True
            return False

        self.wait_until(
            run_started, message="Der Agentenlauf hat nicht begonnen")
        self.page.reload()
        self.page.locator("main#nv-main[data-nv-view='home']").wait_for(
            state="visible", timeout=25000)
        self.ensure_chat_open()
        try:
            self.wait_until(
                lambda: text in self.messages_text(),
                message="Die gesendete Nachricht ist nach dem Reload nicht "
                        "mehr im Chatverlauf: "
                        + repr(self.messages_text()))
        finally:
            hold.unlink(missing_ok=True)
        self.wait_until(
            lambda: "Hier ist" in self.messages_text(),
            timeout=REPLY_WAIT,
            message="Die Antwort erscheint nach dem Reload nicht")
        self.assertIn(text, self.messages_text(),
                      "Die gesendete Nachricht verschwand nach dem Abschluss")
        assistant = self.page.locator(
            "article.nv-chat-msg[data-nv-chat-message][data-role='assistant']")
        self.assertGreaterEqual(assistant.count(), 1)
        self.assert_no_page_errors()

    def test_running_job_shows_localized_tool_progress_and_elapsed_time(self):
        """Vorbedingung: Chat verfügbar; die opencode-Attrappe liefert ein
        Werkzeug-Ereignis (mit sensiblen Argumenten) und wartet dann über den
        Hold-Marker.

        Aktion: In Deutsch senden, Status prüfen, die verstrichene Zeit
        abwarten, auf Englisch neu laden und den Status erneut prüfen; danach
        über den Abbruchknopf beenden.

        Erwartung: Solange der Auftrag ``running`` ist, zeigt
        ``[data-nv-chat-status]`` in Deutsch ``letztes Werkzeug: bash`` samt
        ``seit N s`` und in Englisch ``last tool: bash`` samt ``N s elapsed``,
        ohne Argumente oder sensible Felder. Der Abbruchknopf heißt lokalisiert
        ``Cancel`` und beendet den hängenden Lauf mit ``Cancelled.``; danach
        verschwindet der Knopf und Senden ist wieder möglich.
        """
        hold = self.fakebin / "hold.flag"
        hold.write_text("hold", encoding="utf-8")
        self.addCleanup(lambda: hold.unlink(missing_ok=True))
        self.post_language("de")
        self.open_chat()

        self.send("Bitte lange prüfen")
        status = self.page.locator("[data-nv-chat-status]")
        text = self.wait_for_text(
            status, "letztes Werkzeug: bash", timeout=REPLY_WAIT)
        self.assertIn("Der Assistent antwortet …", text)
        self.assertRegex(text, r"seit \d+ s")
        self.assertNotIn(TOOL_SECRET, text)
        self.wait_until(
            lambda: re.search(r"seit [1-9]\d* s",
                              status.inner_text() or "") is not None,
            timeout=REPLY_WAIT,
            message="Die verstrichene Zeit wird nicht fortgeschrieben: "
                    + repr(status.inner_text() if status.count() else ""))

        self.post_language("en")
        self.page.reload()
        self.page.locator("main#nv-main[data-nv-view='home']").wait_for(
            state="visible", timeout=25000)
        self.ensure_chat_open()
        status = self.page.locator("[data-nv-chat-status]")
        text = self.wait_for_text(
            status, "last tool: bash", timeout=REPLY_WAIT)
        self.assertIn("The assistant is replying …", text)
        self.assertRegex(text, r"\d+ s elapsed")
        self.assertNotIn("letztes Werkzeug", text)
        self.assertNotIn(TOOL_SECRET, text)

        cancel = self.page.locator("button[data-nv-chat-cancel]")
        cancel.wait_for(state="visible", timeout=CHAT_WAIT * 1000)
        self.assertEqual("Cancel", (cancel.inner_text() or "").strip())
        cancel.click()
        text = self.wait_for_text(status, "Cancelled.", timeout=REPLY_WAIT)
        self.assertNotIn("Abgebrochen.", text)
        self.wait_until(
            lambda: cancel.count() == 0 or not cancel.first.is_visible(),
            timeout=REPLY_WAIT,
            message="Der Abbruchknopf bleibt nach dem Abbruch sichtbar")
        send_button = self.page.locator("button[data-nv-chat-send]")
        self.wait_until(
            send_button.is_enabled,
            timeout=REPLY_WAIT,
            message="Senden bleibt nach dem Abbruch deaktiviert")
        self.assert_no_page_errors()

    def test_cancel_button_aborts_a_hanging_job_and_restores_the_composer(self):
        """Vorbedingung: Chat verfügbar; die opencode-Attrappe wartet über den
        Hold-Marker, der Auftrag hängt also.

        Aktion: Vor dem Senden den Abbruchknopf prüfen, Nachricht senden,
        sichtbaren Knopf ``Abbrechen`` klicken und Status, Knopf, Senden sowie
        die persistierte Auftragsdatei prüfen.

        Erwartung: ``button[data-nv-chat-cancel]`` ist nur während ``running``
        sichtbar und deutsch beschriftet; nach dem Klick endet der hängende
        Lauf mit ``Abgebrochen.`` (persistiert ``cancelled``/``job.cancelled``),
        der Knopf verschwindet und Senden ist wieder möglich.
        """
        hold = self.fakebin / "hold.flag"
        hold.write_text("hold", encoding="utf-8")
        self.addCleanup(lambda: hold.unlink(missing_ok=True))
        self.post_language("de")
        self.open_chat()

        cancel = self.page.locator("button[data-nv-chat-cancel]")
        self.wait_until(
            lambda: cancel.count() == 0 or not cancel.first.is_visible(),
            message="Der Abbruchknopf ist sichtbar, obwohl kein Auftrag läuft")
        send_button = self.page.locator("button[data-nv-chat-send]")

        self.send("Bitte hängen bleiben")
        status = self.page.locator("[data-nv-chat-status]")
        self.wait_for_text(status, "Der Assistent antwortet …", timeout=REPLY_WAIT)
        self.wait_until(
            lambda: cancel.count() > 0 and cancel.first.is_visible(),
            timeout=REPLY_WAIT,
            message="Der Abbruchknopf erscheint nicht während des Laufs")
        self.assertEqual("Abbrechen", (cancel.first.inner_text() or "").strip())
        self.wait_until(
            lambda: not send_button.is_enabled(),
            message="Senden bleibt während des Laufs aktiv")

        cancel.first.click()
        text = self.wait_for_text(status, "Abgebrochen.", timeout=REPLY_WAIT)
        self.assertNotIn("Cancelled.", text)
        self.wait_until(
            lambda: cancel.count() == 0 or not cancel.first.is_visible(),
            timeout=REPLY_WAIT,
            message="Der Abbruchknopf bleibt nach dem Abbruch sichtbar")
        self.wait_until(
            send_button.is_enabled,
            timeout=REPLY_WAIT,
            message="Senden bleibt nach dem Abbruch deaktiviert")

        jobs_dir = self.log_dir / "chat" / "jobs"

        def cancelled_persisted():
            if not jobs_dir.is_dir():
                return False
            for path in jobs_dir.glob("c*.json"):
                try:
                    data = json.loads(path.read_text(encoding="utf-8"))
                except (OSError, ValueError):
                    continue
                if (
                    data.get("state") == "cancelled"
                    and data.get("code") == "job.cancelled"
                ):
                    return True
            return False

        self.wait_until(
            cancelled_persisted,
            message="Der Abbruch wurde nicht als job.cancelled persistiert")
        self.assert_no_page_errors()

    def test_recovered_running_job_hides_cancel_button_and_shows_localized_hint(self):
        """Vorbedingung: Persistierter laufender Auftrag einer anderen
        Dashboard-Instanz (kein lokaler Eintrag, ``can_cancel=false``).

        Aktion: Sitzung im Chat auswählen; danach Sprache Englisch, neu laden
        und erneut prüfen.

        Erwartung: Kein Abbruchknopf sichtbar; der Status nennt lokalisiert den
        Hinweis ``Abbruch nur im startenden Dashboard möglich`` bzw.
        ``cancellation only possible in the starting dashboard`` zusammen mit
        Werkzeug und verstrichener Zeit.
        """
        sid = "c000000000473"
        self.write_session(
            sid, "Wiederhergestellt", time.time(),
            [{"id": "m1", "role": "user", "text": "Läuft noch", "at": ""}])
        self.write_job(sid)
        self.post_language("de")
        self.open_chat()
        self.select_chat_session(sid)

        status = self.page.locator("[data-nv-chat-status]")
        text = self.wait_for_text(
            status, "Abbruch nur im startenden Dashboard möglich",
            timeout=REPLY_WAIT)
        self.assertIn("Der Assistent antwortet …", text)
        self.assertIn("letztes Werkzeug: bash", text)
        cancel = self.page.locator("button[data-nv-chat-cancel]")
        self.wait_until(
            lambda: cancel.count() == 0 or not cancel.first.is_visible(),
            timeout=REPLY_WAIT,
            message="Abbruchknopf ist trotz can_cancel=false sichtbar")

        self.post_language("en")
        self.page.reload()
        self.page.locator("main#nv-main[data-nv-view='home']").wait_for(
            state="visible", timeout=25000)
        self.ensure_chat_open()
        status = self.page.locator("[data-nv-chat-status]")
        text = self.wait_for_text(
            status,
            "cancellation only possible in the starting dashboard",
            timeout=REPLY_WAIT)
        self.assertNotIn("Abbruch nur im startenden Dashboard möglich", text)
        self.assertIn("last tool: bash", text)
        self.wait_until(
            lambda: cancel.count() == 0 or not cancel.first.is_visible(),
            timeout=REPLY_WAIT,
            message="Abbruchknopf ist nach Reload trotz can_cancel=false sichtbar")
        self.assert_no_page_errors()

    def test_rejected_cancel_of_recovered_job_shows_localized_error(self):
        """Vorbedingung: Persistierter laufender Auftrag einer anderen
        Dashboard-Instanz.

        Aktion: Abbruch über ``NV.chat.cancel()`` auslösen (die API lehnt mit
        ``chat.job_not_cancellable`` ab); danach Englisch neu laden und
        wiederholen.

        Erwartung: Die lokalisierte Fehlermeldung erscheint sichtbar mit
        ``data-state=error`` statt still ignoriert oder vom nächsten
        Poll-Zyklus überschrieben zu werden; der Auftrag bleibt laufend.
        """
        sid = "c000000000474"
        self.write_session(
            sid, "Wiederhergestellt", time.time(),
            [{"id": "m1", "role": "user", "text": "Läuft noch", "at": ""}])
        self.write_job(sid)
        self.post_language("de")
        self.open_chat()
        self.select_chat_session(sid)
        status = self.page.locator("[data-nv-chat-status]")
        self.wait_for_text(
            status, "letztes Werkzeug: bash", timeout=REPLY_WAIT)

        self.page.evaluate(
            "() => Promise.resolve(NV.chat.cancel()).catch(() => false)")
        text = self.wait_for_text(
            status,
            "Dieser laufende Auftrag kann nicht von diesem Dashboard "
            "abgebrochen werden.",
            timeout=REPLY_WAIT)
        self.wait_for_attribute(status, "data-state", "error")
        # Der laufende Poll (Sekundentakt) darf die Fehlermeldung nicht
        # sofort wieder durch den Fortschrittstext ersetzen.
        self.page.wait_for_timeout(1500)
        self.assertIn(
            "Dieser laufende Auftrag kann nicht von diesem Dashboard "
            "abgebrochen werden.",
            status.inner_text() or "",
            "Die Abbruch-Fehlermeldung wurde überschrieben")

        self.post_language("en")
        self.page.reload()
        self.page.locator("main#nv-main[data-nv-view='home']").wait_for(
            state="visible", timeout=25000)
        self.ensure_chat_open()
        status = self.page.locator("[data-nv-chat-status]")
        self.wait_for_text(
            status, "last tool: bash", timeout=REPLY_WAIT)
        self.page.evaluate(
            "() => Promise.resolve(NV.chat.cancel()).catch(() => false)")
        self.wait_for_attribute(status, "data-state", "error")
        deadline = time.time() + REPLY_WAIT
        last = ""
        while time.time() < deadline:
            last = status.inner_text() or ""
            if "Dieser laufende Auftrag" not in last and "dashboard" in last.lower():
                break
            self.page.wait_for_timeout(100)
        else:
            self.fail(
                "Englische Abbruch-Fehlermeldung fehlt oder blieb deutsch: "
                + repr(last))
        self.assert_no_page_errors()

    # ---------- Zustandsmodell und Aktualisierung (ADR chat-job-lifecycle) ----------

    def test_running_state_shows_localized_status_and_cancel_button(self):
        """Zustand ``running``: lokalisierter Text, ``data-state=running``,
        sichtbarer Abbrechen-Knopf und deaktivierter Sende-Knopf."""
        hold = self.fakebin / "hold.flag"
        hold.write_text("hold", encoding="utf-8")
        self.addCleanup(lambda: hold.unlink(missing_ok=True))
        self.post_language("de")
        self.open_chat()

        self.send("Bitte lange prüfen")
        self.wait_for_chat_status("Der Assistent antwortet …", "running")
        self.assert_chat_controls(
            cancel_visible=True, cancel_label="Abbrechen", send_enabled=False)

        self.page.locator("button[data-nv-chat-cancel]").first.click()
        self.wait_for_chat_status("Abgebrochen.", "cancelled")
        self.assert_chat_controls(cancel_visible=False, send_enabled=True)
        self.assert_no_page_errors()

    def test_stopping_state_shows_localized_status_and_hides_cancel(self):
        """Zustand ``stopping`` (persistiert ``running`` mit ``stop_reason``):
        eigener Text, ``data-state=stopping``, kein Abbruch, Senden gesperrt."""
        sid = "c000000000480"
        self.write_session(
            sid, "Stopp läuft", time.time(),
            [{"id": "m1", "role": "user", "text": "Läuft noch", "at": ""}])
        self.write_job(sid, stop_reason="cancel")
        self.post_language("de")
        self.mark_setup_seen()
        self.open_chat()
        self.select_chat_session(sid)

        self.wait_for_chat_status("Der Auftrag wird beendet …", "stopping")
        self.assert_chat_controls(cancel_visible=False, send_enabled=False)
        self.assert_no_background_or_refresh_ui()

        self.post_language("en")
        self.page.reload()
        self.page.locator("main#nv-main[data-nv-view='home']").wait_for(
            state="visible", timeout=25000)
        self.ensure_chat_open()
        self.wait_for_chat_status("Stopping the job …", "stopping")
        self.assert_chat_controls(cancel_visible=False, send_enabled=False)
        self.assert_no_background_or_refresh_ui()
        self.assert_no_page_errors()

    def test_stop_failed_state_offers_retry_cancel_and_updates_status(self):
        """Zustand ``stop_failed`` mit lokal abbrechbarem Auftrag: eigener Text,
        ``data-state=stop_failed``, sichtbarer Knopf ``Erneut abbrechen`` /
        ``Cancel again``; ein Klick sendet ``action=cancel`` und aktualisiert
        den Status auf ``cancelled``."""
        sid = "c000000000481"
        self.write_session(
            sid, "Stopp fehlgeschlagen", time.time(),
            [{"id": "m1", "role": "user", "text": "Läuft noch", "at": ""}])
        self.post_language("de")
        self.mark_setup_seen()
        self.open_chat()

        synthetic = {
            "id": "cj_retry",
            "state": "running",
            "status": "stop_failed",
            "session": "",
            "message": "Der Agentenprozess konnte nicht bestätigt beendet "
                       "werden (cancel).",
            "code": "job.stop_failed",
            "params": {"reason": "cancel"},
            "timeout": 300,
            "timeout_source": "default",
            "started": time.time() - 5,
            "progress": None,
            "can_cancel": True,
        }
        cancelled = {
            "id": "cj_retry",
            "state": "cancelled",
            "status": "cancelled",
            "session": "",
            "message": "Abgebrochen.",
            "code": "job.cancelled",
            "params": {},
            "timeout": 300,
            "timeout_source": "default",
            "started": time.time() - 5,
            "progress": None,
            "can_cancel": False,
        }
        state = {"cancelled": False, "cancel_posts": [], "session": None}
        pattern = re.compile(r"/api/chat(?:\?|$)")

        def route_chat(route):
            request = route.request
            if request.method == "POST":
                body = request.post_data_json or {}
                if body.get("action") == "cancel":
                    state["cancel_posts"].append(body)
                    state["cancelled"] = True
                    payload = {"ok": True, "job": cancelled}
                    if state["session"] is not None:
                        payload["session"] = state["session"]
                    route.fulfill(
                        status=200, content_type="application/json",
                        body=json.dumps(payload, ensure_ascii=False))
                    return
            response = route.fetch()
            raw = response.text()
            try:
                data = json.loads(raw)
            except ValueError:
                data = None
            if isinstance(data, dict):
                if isinstance(data.get("session"), dict):
                    state["session"] = data["session"]
                if data.get("ok") is not False:
                    data["job"] = cancelled if state["cancelled"] else synthetic
                    raw = json.dumps(data, ensure_ascii=False)
            route.fulfill(
                status=response.status,
                content_type="application/json",
                body=raw,
            )

        self.page.route(pattern, route_chat)
        self.select_chat_session(sid)

        self.wait_for_chat_status(
            "Der Agentenprozess konnte nicht bestätigt beendet werden.",
            "stop_failed")
        self.assert_chat_controls(
            cancel_visible=True, cancel_label="Erneut abbrechen",
            send_enabled=False)

        self.post_language("en")
        self.page.reload()
        self.page.locator("main#nv-main[data-nv-view='home']").wait_for(
            state="visible", timeout=25000)
        self.ensure_chat_open()
        self.wait_for_chat_status(
            "The agent process could not be confirmed as stopped.",
            "stop_failed")
        self.assert_chat_controls(
            cancel_visible=True, cancel_label="Cancel again",
            send_enabled=False)

        self.page.locator("button[data-nv-chat-cancel]").first.click()
        self.wait_until(
            lambda: len(state["cancel_posts"]) >= 1, timeout=CHAT_WAIT,
            message="Der erneute Abbruch löst keine cancel-Aktion aus")
        self.assertEqual("cancel", state["cancel_posts"][0].get("action"))
        self.assertEqual(sid, state["cancel_posts"][0].get("session"))
        self.wait_for_chat_status("Cancelled.", "cancelled")
        self.assert_chat_controls(cancel_visible=False, send_enabled=True)
        self.assert_no_page_errors()

    def test_stop_failed_recovered_job_shows_status_without_cancel(self):
        """Zustand ``stop_failed`` ohne lokalen Besitz (``can_cancel=false``):
        eigener lokalisierter Text, kein Abbruch, Senden gesperrt."""
        sid = "c000000000482"
        self.write_session(
            sid, "Stopp fehlgeschlagen", time.time(),
            [{"id": "m1", "role": "user", "text": "Läuft noch", "at": ""}])
        self.write_job(
            sid,
            code="job.stop_failed",
            params={"reason": "cancel"},
            message="Der Agentenprozess konnte nicht bestätigt beendet "
                    "werden (cancel).",
            stop_reason="cancel",
            progress=None,
        )
        self.post_language("de")
        self.mark_setup_seen()
        self.open_chat()
        self.select_chat_session(sid)

        status = self.wait_for_chat_status(
            "Der Agentenprozess konnte nicht bestätigt beendet werden.",
            "stop_failed")
        self.assertNotIn("Der Assistent antwortet", status.inner_text() or "")
        self.assert_chat_controls(cancel_visible=False, send_enabled=False)

        self.post_language("en")
        self.page.reload()
        self.page.locator("main#nv-main[data-nv-view='home']").wait_for(
            state="visible", timeout=25000)
        self.ensure_chat_open()
        status = self.wait_for_chat_status(
            "The agent process could not be confirmed as stopped.",
            "stop_failed")
        self.assertNotIn("The assistant is replying",
                         status.inner_text() or "")
        self.assert_chat_controls(cancel_visible=False, send_enabled=False)
        self.assert_no_background_or_refresh_ui()
        self.assert_no_page_errors()

    def test_done_state_shows_localized_completed_status_and_enables_send(self):
        """Zustand ``done``: ``Abgeschlossen.``/``Completed.``,
        ``data-state=done``, kein Abbruch, Senden aktiviert."""
        sid = "c000000000483"
        self.write_session(
            sid, "Fertig", time.time(),
            [{"id": "m1", "role": "user", "text": "Frage", "at": ""},
             {"id": "m2", "role": "assistant", "text": "Antwort", "at": ""}])
        self.write_job(
            sid, state="done", code="", message="", ended=time.time(),
            progress=None, stop_reason="")
        self.post_language("de")
        self.mark_setup_seen()
        self.open_chat()
        self.select_chat_session(sid)

        self.wait_for_chat_status("Abgeschlossen.", "done")
        self.assert_chat_controls(cancel_visible=False, send_enabled=True)
        self.assert_no_background_or_refresh_ui()

        self.post_language("en")
        self.page.reload()
        self.page.locator("main#nv-main[data-nv-view='home']").wait_for(
            state="visible", timeout=25000)
        self.ensure_chat_open()
        self.wait_for_chat_status("Completed.", "done")
        self.assert_chat_controls(cancel_visible=False, send_enabled=True)
        self.assert_no_page_errors()

    def test_error_state_shows_localized_error_and_enables_send(self):
        """Zustand ``error``: lokalisierter Fehlertext nach Code,
        ``data-state=error``, kein Abbruch, Senden aktiviert."""
        sid = "c000000000484"
        timeout_de = ("Zeitüberschreitung: Der Agent hat nicht innerhalb von "
                      "300 Sekunden geantwortet.")
        timeout_en = "Timeout: The agent did not respond within 300 seconds."
        self.write_session(
            sid, "Fehler", time.time(),
            [{"id": "m1", "role": "user", "text": "Läuft noch", "at": ""}])
        self.write_timeout_job(sid)
        self.post_language("de")
        self.mark_setup_seen()
        self.open_chat()
        self.select_chat_session(sid)

        self.wait_for_chat_status(timeout_de, "error")
        self.assert_chat_controls(cancel_visible=False, send_enabled=True)
        self.assert_no_background_or_refresh_ui()

        self.post_language("en")
        self.page.reload()
        self.page.locator("main#nv-main[data-nv-view='home']").wait_for(
            state="visible", timeout=25000)
        self.ensure_chat_open()
        self.wait_for_chat_status(timeout_en, "error")
        self.assert_chat_controls(cancel_visible=False, send_enabled=True)
        self.assert_no_background_or_refresh_ui()
        self.assert_no_page_errors()

    def test_cancelled_state_shows_localized_status_and_enables_send(self):
        """Zustand ``cancelled``: ``Abgebrochen.``/``Cancelled.``,
        ``data-state=cancelled``, kein Abbruch, Senden aktiviert."""
        sid = "c000000000485"
        self.write_session(
            sid, "Abgebrochen", time.time(),
            [{"id": "m1", "role": "user", "text": "Frage", "at": ""}])
        self.write_job(
            sid, state="cancelled", code="job.cancelled",
            message="Abgebrochen.", ended=time.time(), progress=None,
            stop_reason="")
        self.post_language("de")
        self.mark_setup_seen()
        self.open_chat()
        self.select_chat_session(sid)

        self.wait_for_chat_status("Abgebrochen.", "cancelled")
        self.assert_chat_controls(cancel_visible=False, send_enabled=True)
        self.assert_no_background_or_refresh_ui()

        self.post_language("en")
        self.page.reload()
        self.page.locator("main#nv-main[data-nv-view='home']").wait_for(
            state="visible", timeout=25000)
        self.ensure_chat_open()
        self.wait_for_chat_status("Cancelled.", "cancelled")
        self.assert_chat_controls(cancel_visible=False, send_enabled=True)
        self.assert_no_page_errors()

    def test_empty_or_unknown_persisted_state_shows_localized_error_fallback(self):
        """Persistierter Auftrag mit leerem oder unbekanntem ``state`` und
        leerem Code/Text: ``[data-nv-chat-status][data-state=error]`` zeigt
        den lokalisierten Fallback ``Fehler``/``Error``, kein Abbruch, Senden
        aktiviert; der leere Nachrichtenplatzhalter erscheint nicht."""
        now = time.time()
        cases = (
            ("c000000000503", "", "Leer", "Frage leer"),
            ("c000000000504", "weird", "Unbekannt", "Frage unbekannt"),
        )
        for index, (sid, state, title, user_text) in enumerate(cases):
            self.write_session(
                sid, title, now - 20 + index,
                [{"id": "m1", "role": "user", "text": user_text, "at": ""}])
            self.write_job(
                sid, state=state, code="", params={}, message="",
                progress=None, stop_reason="")
        self.post_language("de")
        self.mark_setup_seen()
        self.open_chat()
        for sid, state, _title, user_text in cases:
            with self.subTest(state=state, language="de"):
                self.select_chat_session(sid)
                self.wait_until(
                    lambda: user_text in self.messages_text(),
                    timeout=REPLY_WAIT,
                    message="Die Sitzung wurde nicht geladen: " + user_text)
                self.wait_for_chat_status("Fehler", "error")
                self.assertNotIn(
                    "Noch keine Nachrichten.",
                    self.page.locator("[data-nv-chat-status]").inner_text() or "",
                    "Der leere Nachrichtenplatzhalter statt des Fehlers")
                self.assert_chat_controls(cancel_visible=False, send_enabled=True)
                self.assert_no_background_or_refresh_ui()
        self.post_language("en")
        self.page.reload()
        self.page.locator("main#nv-main[data-nv-view='home']").wait_for(
            state="visible", timeout=25000)
        self.ensure_chat_open()
        for sid, state, _title, user_text in cases:
            with self.subTest(state=state, language="en"):
                self.select_chat_session(sid)
                self.wait_until(
                    lambda: user_text in self.messages_text(),
                    timeout=REPLY_WAIT,
                    message="Die Sitzung wurde nicht geladen: " + user_text)
                self.wait_for_chat_status("Error", "error")
                self.assert_chat_controls(cancel_visible=False, send_enabled=True)
        self.assert_no_page_errors()

    def test_frontend_fallback_treats_unknown_or_empty_state_as_error(self):
        """Ältere Chat-Antworten ohne ``status``: Bei vorhandenem Auftrag mit
        leerem oder unbekanntem ``state`` leitet die Oberfläche ``error`` samt
        Fallback ``Fehler`` ab statt den Rohwert oder keinen Status zu zeigen."""
        now = time.time()
        cases = (
            ("c000000000505", "", "Leer", "Frage leer"),
            ("c000000000506", "weird", "Unbekannt", "Frage unbekannt"),
        )
        for index, (sid, state, title, user_text) in enumerate(cases):
            self.write_session(
                sid, title, now - 20 + index,
                [{"id": "m1", "role": "user", "text": user_text, "at": ""}])
            self.write_job(
                sid, state=state, code="", params={}, message="",
                progress=None, stop_reason="")
        self.post_language("de")
        self.mark_setup_seen()
        self.open_chat()
        pattern = re.compile(r"/api/chat(?:\?|$)")

        def route_chat(route):
            if route.request.method != "GET":
                route.continue_()
                return
            response = route.fetch()
            raw = response.text()
            try:
                data = json.loads(raw)
            except ValueError:
                data = None
            if isinstance(data, dict) and isinstance(data.get("job"), dict):
                job = dict(data["job"])
                job.pop("status", None)
                data["job"] = job
                raw = json.dumps(data, ensure_ascii=False)
            route.fulfill(
                status=response.status,
                content_type="application/json",
                body=raw,
            )

        self.page.route(pattern, route_chat)
        for sid, state, _title, user_text in cases:
            with self.subTest(state=state):
                self.select_chat_session(sid)
                self.wait_until(
                    lambda: user_text in self.messages_text(),
                    timeout=REPLY_WAIT,
                    message="Die Sitzung wurde nicht geladen: " + user_text)
                self.page.reload()
                self.page.locator("main#nv-main[data-nv-view='home']").wait_for(
                    state="visible", timeout=25000)
                self.ensure_chat_open()
                self.wait_until(
                    lambda: user_text in self.messages_text(),
                    timeout=REPLY_WAIT,
                    message="Die Sitzung wurde nach dem Reload nicht geladen: "
                            + user_text)
                self.wait_for_chat_status("Fehler", "error")
                self.assert_chat_controls(cancel_visible=False, send_enabled=True)
        self.assert_no_page_errors()

    def test_running_poll_continues_until_completion_then_stops_after_one_refresh(self):
        """Polling: während ``running`` jede Sekunde; nach dem Übergang zu
        ``done`` genau ein Abschluss-Refresh, danach keine automatischen
        Sitzungsabfragen mehr."""
        hold = self.fakebin / "hold.flag"
        hold.write_text("hold", encoding="utf-8")
        self.addCleanup(lambda: hold.unlink(missing_ok=True))
        self.post_language("de")
        self.mark_setup_seen()
        self.open_chat()
        entries = self.track_chat_poll_responses()

        self.send("Lange Aufgabe")
        self.wait_for_chat_status("Der Assistent antwortet …", "running")
        self.wait_until(
            lambda: sum(1 for entry in entries
                        if entry["status"] == "running") >= 2,
            timeout=CHAT_WAIT,
            message="Während running wird nicht jede Sekunde die Sitzung "
                    "abgefragt: " + repr([e["status"] for e in entries]))

        hold.unlink(missing_ok=True)
        self.wait_until(
            lambda: "Hier ist" in self.messages_text(),
            timeout=REPLY_WAIT,
            message="Die Antwort erscheint nach dem Ende nicht")
        self.wait_until(
            lambda: any(entry["status"] == "done" for entry in entries),
            timeout=REPLY_WAIT,
            message="Kein Abschluss-Poll beobachtet: "
                    + repr([e["status"] for e in entries]))
        first_terminal = next(
            index for index, entry in enumerate(entries)
            if entry["status"] == "done")
        self.wait_until(
            lambda: len(entries) >= first_terminal + 2,
            timeout=CHAT_WAIT,
            message="Nach dem Abschluss fehlt der eine Abschluss-Refresh: "
                    + repr([e["status"] for e in entries]))
        settled = len(entries)
        self.page.wait_for_timeout(3200)
        self.assertEqual(
            settled, len(entries),
            "Nach dem Abschluss laufen weitere automatische Sitzungs-Polls: "
            + repr([e["status"] for e in entries[settled:]]))
        self.assertEqual(
            first_terminal + 2, len(entries),
            "Es muss genau ein Abschluss-Refresh nach dem ersten terminalen "
            "Poll geben: " + repr([e["status"] for e in entries]))
        self.wait_for_chat_status("Abgeschlossen.", "done")
        self.assert_chat_controls(cancel_visible=False, send_enabled=True)
        self.assert_no_background_or_refresh_ui()
        self.assert_no_page_errors()

    def test_stopping_job_keeps_polling_until_terminal_then_stops_after_one_refresh(self):
        """Polling: solange logisch ``stopping``, wird jede Sekunde abgefragt;
        nach dem Übergang zu ``cancelled`` genau ein Abschluss-Refresh, dann
        keine automatischen Sitzungsabfragen mehr."""
        sid = "c000000000487"
        self.write_session(
            sid, "Stopp läuft", time.time(),
            [{"id": "m1", "role": "user", "text": "Läuft noch", "at": ""}])
        self.write_job(sid, stop_reason="cancel")
        self.post_language("de")
        self.mark_setup_seen()
        self.open_chat()
        entries = self.track_chat_poll_responses()
        self.select_chat_session(sid)

        self.wait_for_chat_status("Der Auftrag wird beendet …", "stopping")
        self.wait_until(
            lambda: sum(1 for entry in entries
                        if entry["status"] == "stopping") >= 2,
            timeout=CHAT_WAIT,
            message="Während stopping wird nicht jede Sekunde die Sitzung "
                    "abgefragt: " + repr([e["status"] for e in entries]))

        self.write_job(
            sid, state="cancelled", code="job.cancelled",
            message="Abgebrochen.", ended=time.time(), progress=None,
            stop_reason="")
        self.wait_for_chat_status("Abgebrochen.", "cancelled")
        self.wait_until(
            lambda: any(entry["status"] == "cancelled" for entry in entries),
            timeout=REPLY_WAIT,
            message="Kein Abschluss-Poll beobachtet: "
                    + repr([e["status"] for e in entries]))
        first_terminal = next(
            index for index, entry in enumerate(entries)
            if entry["status"] in ("done", "error", "cancelled"))
        self.wait_until(
            lambda: len(entries) >= first_terminal + 2,
            timeout=CHAT_WAIT,
            message="Nach dem Abschluss fehlt der eine Abschluss-Refresh: "
                    + repr([e["status"] for e in entries]))
        settled = len(entries)
        self.page.wait_for_timeout(3200)
        self.assertEqual(
            settled, len(entries),
            "Nach dem Abschluss laufen weitere automatische Sitzungs-Polls: "
            + repr([e["status"] for e in entries[settled:]]))
        self.assertEqual(
            first_terminal + 2, len(entries),
            "Es muss genau ein Abschluss-Refresh nach dem ersten terminalen "
            "Poll geben: " + repr([e["status"] for e in entries]))
        self.assertEqual("cancelled", entries[first_terminal]["status"])
        self.assertEqual("cancelled", entries[first_terminal + 1]["status"])
        self.assert_chat_controls(cancel_visible=False, send_enabled=True)
        self.assert_no_background_or_refresh_ui()
        self.assert_no_page_errors()

    def test_terminal_and_stop_failed_sessions_are_not_polled_periodically(self):
        """Sitzungen mit bereits terminalem oder ``stop_failed``-Auftrag lösen
        beim Öffnen/Auswählen nur den Ladevorgang aus, keine periodischen
        Sitzungs-Polls."""
        timeout_de = ("Zeitüberschreitung: Der Agent hat nicht innerhalb von "
                      "300 Sekunden geantwortet.")
        sessions = (
            ("c000000000491", "error", timeout_de, "error",
             dict(state="error", code="job.timeout",
                  params={"seconds": 300}, message=timeout_de,
                  ended=time.time(), progress=None, stop_reason="")),
            ("c000000000492", "cancelled", "Abgebrochen.", "cancelled",
             dict(state="cancelled", code="job.cancelled",
                  message="Abgebrochen.", ended=time.time(), progress=None,
                  stop_reason="")),
            ("c000000000493", "stop_failed",
             "Der Agentenprozess konnte nicht bestätigt beendet werden.",
             "stop_failed",
             dict(code="job.stop_failed", params={"reason": "cancel"},
                  message="Der Agentenprozess konnte nicht bestätigt beendet "
                          "werden (cancel).",
                  stop_reason="cancel", progress=None)),
            ("c000000000490", "done", "Abgeschlossen.", "done",
             dict(state="done", code="", message="", ended=time.time(),
                  progress=None, stop_reason="")),
        )
        self.post_language("de")
        self.mark_setup_seen()
        now = time.time()
        for index, (sid, label, _text, _state, overrides) in enumerate(sessions):
            self.write_session(
                sid, "Endzustand " + label, now - 20 + index,
                [{"id": "m1", "role": "user", "text": "Frage", "at": ""}])
            self.write_job(sid, **overrides)
        self.open_chat()
        seen = self.track_chat_session_requests()
        for sid, label, text, state, _overrides in sessions:
            with self.subTest(state=label):
                self.select_chat_session(sid)
                self.wait_for_chat_status(text, state)
                self.page.wait_for_timeout(300)
                baseline = len(seen.get(sid, []))
                self.page.wait_for_timeout(2200)
                self.assertEqual(
                    baseline, len(seen.get(sid, [])),
                    "Ein " + label + "-Auftrag wird weiter periodisch "
                    "abgefragt: " + repr(seen.get(sid, [])[baseline:]))
        self.assert_no_background_or_refresh_ui()
        self.assert_no_page_errors()

    def test_saved_open_terminal_and_stop_failed_sessions_load_once_on_boot(self):
        """Vorbedingung: Chat offen; Sitzung und offener Chat-Zustand liegen
        im sessionStorage; der persistierte Auftrag ist bereits terminal oder
        ``stop_failed``.

        Aktion: Seite neu laden, ``/api/chat?session=<sid>``-GETs zählen und
        einige Sekunden warten.

        Erwartung: Genau ein initialer Boot-GET; kein zusätzlicher
        automatischer Sitzungs-GET durch das Wiederherstellen des offenen
        Chat-Zustands."""
        timeout_de = ("Zeitüberschreitung: Der Agent hat nicht innerhalb von "
                      "300 Sekunden geantwortet.")
        cases = (
            ("c000000000501", "error", timeout_de,
             dict(state="error", code="job.timeout",
                  params={"seconds": 300}, message=timeout_de,
                  ended=time.time(), progress=None, stop_reason="")),
            ("c000000000502", "stop_failed",
             "Der Agentenprozess konnte nicht bestätigt beendet werden.",
             dict(code="job.stop_failed", params={"reason": "cancel"},
                  message="Der Agentenprozess konnte nicht bestätigt beendet "
                          "werden (cancel).",
                  stop_reason="cancel", progress=None)),
        )
        self.post_language("de")
        self.mark_setup_seen()
        now = time.time()
        for index, (sid, label, _text, overrides) in enumerate(cases):
            self.write_session(
                sid, "Endzustand " + label, now - 20 + index,
                [{"id": "m1", "role": "user", "text": "Frage", "at": ""}])
            self.write_job(sid, **overrides)
        self.open_chat()
        for sid, label, text, _overrides in cases:
            with self.subTest(state=label):
                self.select_chat_session(sid)
                self.wait_for_chat_status(text, label)
                urls = self.track_chat_requests(sid)
                self.page.reload()
                self.page.locator("main#nv-main[data-nv-view='home']").wait_for(
                    state="visible", timeout=25000)
                self.ensure_chat_open()
                self.wait_for_chat_status(text, label)
                self.page.wait_for_timeout(3000)
                self.assertEqual(
                    1, len(urls),
                    "Ein gespeicherter offener " + label + "-Chat löst beim "
                    "Boot mehr als einen Sitzungs-GET aus: " + repr(urls))
        self.assert_no_background_or_refresh_ui()
        self.assert_no_page_errors()

    def test_timeout_transition_shows_localized_error_without_background_status(self):
        """Übergang ``running`` -> ``error``/``job.timeout``: Die lokalisierte
        Fehlermeldung bleibt sichtbar; weder Hintergrund-Element noch
        Hintergrundtext erscheinen."""
        sid = "c000000000496"
        timeout_de = ("Zeitüberschreitung: Der Agent hat nicht innerhalb von "
                      "300 Sekunden geantwortet.")
        timeout_en = "Timeout: The agent did not respond within 300 seconds."
        self.write_session(
            sid, "Zeitüberschreitung", time.time(),
            [{"id": "m1", "role": "user", "text": "Läuft noch", "at": ""}])
        self.write_job(sid, stop_reason="")
        self.post_language("de")
        self.mark_setup_seen()
        self.open_chat()
        self.select_chat_session(sid)
        self.wait_for_chat_status("Der Assistent antwortet …", "running")

        self.write_timeout_job(sid)
        self.wait_for_chat_status(timeout_de, "error")
        self.assert_no_background_or_refresh_ui()

        self.page.wait_for_timeout(2500)
        self.wait_for_chat_status(timeout_de, "error")
        status = self.page.locator("[data-nv-chat-status]")
        self.assertNotIn(
            "letztes Werkzeug", status.inner_text() or "",
            "Der Fortschrittstext verdeckt die Timeout-Meldung")
        self.assert_no_background_or_refresh_ui()

        self.page.reload()
        self.page.locator("main#nv-main[data-nv-view='home']").wait_for(
            state="visible", timeout=25000)
        self.ensure_chat_open()
        self.wait_for_chat_status(timeout_de, "error", timeout=REPLY_WAIT)
        self.assert_no_background_or_refresh_ui()

        self.write_job(sid, stop_reason="")
        self.post_language("en")
        self.page.reload()
        self.page.locator("main#nv-main[data-nv-view='home']").wait_for(
            state="visible", timeout=25000)
        self.ensure_chat_open()
        self.wait_for_chat_status("The assistant is replying", "running")
        self.write_timeout_job(sid)
        self.wait_for_chat_status(timeout_en, "error")
        self.assertNotIn("Zeitüberschreitung", status.inner_text() or "")
        self.assert_no_background_or_refresh_ui()
        self.assert_no_page_errors()

    def test_unchanged_running_poll_keeps_scroll_and_message_nodes(self):
        """Unveränderte laufende Polls ersetzen die Nachrichten nicht und
        setzen die Scroll-Position nicht zurück."""
        sid = "c000000000497"
        messages = []
        for index in range(1, 29):
            role = "user" if index % 2 else "assistant"
            text = ("Ältere Nachricht %d mit etwas Inhalt, damit der "
                    "Nachrichtenbereich sicher überläuft." % index)
            messages.append({
                "id": "m%d" % index, "role": role, "text": text, "at": ""})
        self.write_session(sid, "Langer Verlauf", time.time(), messages)
        self.write_job(
            sid, progress=None, stop_reason="", code="", params={},
            message="")
        self.post_language("de")
        self.mark_setup_seen()
        urls = self.track_chat_requests(sid)
        self.open_chat()
        self.select_chat_session(sid)
        self.wait_for_chat_status("Der Assistent antwortet …", "running")
        self.wait_until(
            lambda: self.messages().count() == len(messages),
            timeout=REPLY_WAIT,
            message="Der lange Sitzungsverlauf wird nicht vollständig gerendert")

        initial = self.page.evaluate(
            """() => {
              const area = document.querySelector('[data-nv-chat-messages]');
              const max = area.scrollHeight - area.clientHeight;
              const target = Math.floor(max / 2);
              area.scrollTop = target;
              const first = area.querySelector('[data-nv-chat-message]');
              if (first) {
                first.setAttribute('data-test-scroll-marker', 'keep');
              }
              return {
                top: area.scrollTop,
                max: max,
                target: target,
                marker: !!first
              };
            }""")
        self.assertGreater(
            initial["max"], 50,
            "Testvorbedingung: Der Nachrichtenbereich ist nicht scrollbar: "
            + repr(initial))
        self.assertTrue(
            initial["marker"],
            "Testvorbedingung: Kein Nachrichten-Knoten zum Markieren vorhanden")
        self.assertGreater(initial["top"], 0, "Die Scroll-Position blieb oben")
        self.assertLess(
            initial["top"], initial["max"] - 20,
            "Die Scroll-Position ist nicht deutlich über dem Ende: "
            + repr(initial))

        polls_before = len(urls)
        self.wait_until(
            lambda: len(urls) >= polls_before + 2,
            timeout=CHAT_WAIT,
            message="Es wurden keine zwei unveränderten laufenden Polls "
                    "beobachtet")

        after = self.page.evaluate(
            """() => {
              const area = document.querySelector('[data-nv-chat-messages]');
              return {
                top: area.scrollTop,
                max: area.scrollHeight - area.clientHeight,
                marker: !!area.querySelector(
                  '[data-nv-chat-message][data-test-scroll-marker="keep"]')
              };
            }""")
        self.assertLessEqual(
            abs(after["top"] - initial["top"]), 5,
            "Der unveränderte laufende Poll setzte die Scroll-Position zurück: "
            + repr({"vorher": initial, "nachher": after}))
        self.assertTrue(
            after["marker"],
            "Der unveränderte laufende Poll ersetzte die Nachrichten-Knoten: "
            + repr(after))
        self.wait_for_chat_status("Der Assistent antwortet …", "running")
        self.assert_no_page_errors()

    def test_late_reply_after_timeout_is_not_loaded_and_refresh_hint_is_absent(self):
        """Ein terminaler Auftrag wird nicht automatisch nachgeladen: eine
        später persistierte Antwort erscheint nicht, der Refresh-Hinweis fehlt."""
        sid = "c000000000494"
        timeout_de = ("Zeitüberschreitung: Der Agent hat nicht innerhalb von "
                      "300 Sekunden geantwortet.")
        title = "Keine späte Antwort"
        base_messages = [
            {"id": "m1", "role": "user", "text": "Läuft noch", "at": ""}]
        self.write_session(sid, title, time.time(), base_messages)
        self.write_timeout_job(sid)
        self.post_language("de")
        self.mark_setup_seen()
        urls = self.track_chat_requests(sid)
        self.open_chat()
        self.select_chat_session(sid)
        self.wait_for_chat_status(timeout_de, "error")
        self.assert_no_background_or_refresh_ui()

        late = "Späte Antwort nach Zeitüberschreitung"
        self.write_session(sid, title, time.time(), base_messages + [
            {"id": "m2", "role": "assistant", "text": late, "at": ""}])
        self.page.wait_for_timeout(300)
        baseline = len(urls)
        self.page.wait_for_timeout(2500)
        self.assertEqual(
            baseline, len(urls),
            "Der terminale Auftrag wird weiter abgefragt: "
            + repr(urls[baseline:]))
        self.assertNotIn(
            late, self.messages_text(),
            "Eine späte persistierte Antwort wird trotz terminalem Auftrag "
            "automatisch geladen")
        self.assert_no_background_or_refresh_ui()
        self.wait_for_chat_status(timeout_de, "error")
        self.assert_no_page_errors()

    def test_focus_and_visibilitychange_do_not_refresh_terminal_job(self):
        """Fenster-``focus`` und sichtbares ``visibilitychange`` lösen für
        einen terminalen Auftrag keine Sitzungsabfrage aus und laden keine
        späte Antwort."""
        sid = "c000000000495"
        timeout_de = ("Zeitüberschreitung: Der Agent hat nicht innerhalb von "
                      "300 Sekunden geantwortet.")
        title = "Gebundener Endzustand"
        base_messages = [
            {"id": "m1", "role": "user", "text": "Läuft noch", "at": ""}]
        self.write_session(sid, title, time.time(), base_messages)
        self.write_timeout_job(sid)
        self.post_language("de")
        self.mark_setup_seen()
        urls = self.track_chat_requests(sid)
        self.open_chat()
        self.select_chat_session(sid)
        self.wait_for_chat_status(timeout_de, "error")
        self.page.wait_for_timeout(300)
        baseline = len(urls)

        first = "Späte Antwort nach Fokus"
        self.write_session(sid, title, time.time(), base_messages + [
            {"id": "m2", "role": "assistant", "text": first, "at": ""}])
        self.page.evaluate("() => window.dispatchEvent(new Event('focus'))")
        self.page.wait_for_timeout(1000)
        self.assertEqual(
            baseline, len(urls),
            "focus löst für einen terminalen Auftrag eine Sitzungsabfrage "
            "aus: " + repr(urls[baseline:]))
        self.assertNotIn(
            first, self.messages_text(),
            "Die nach focus persistierte Antwort wird automatisch geladen")
        self.assert_no_background_or_refresh_ui()

        self.assertEqual(
            "visible", self.page.evaluate("() => document.visibilityState"))
        self.page.evaluate(
            "() => document.dispatchEvent(new Event('visibilitychange'))")
        self.page.wait_for_timeout(1000)
        self.assertEqual(
            baseline, len(urls),
            "visibilitychange (sichtbar) löst für einen terminalen Auftrag "
            "eine Sitzungsabfrage aus: " + repr(urls[baseline:]))
        self.assertNotIn(first, self.messages_text())
        self.wait_for_chat_status(timeout_de, "error")
        self.assert_no_background_or_refresh_ui()
        self.assert_no_page_errors()

    def test_stale_inflight_poll_cannot_override_cancel_result(self):
        """Ein vor dem Abbruch gestarteter Sitzungs-Poll mit laufendem Stand
        darf das Abbruchergebnis nicht überschreiben; danach wird nicht
        weiter gepollt."""
        hold = self.fakebin / "hold.flag"
        hold.write_text("hold", encoding="utf-8")
        self.addCleanup(lambda: hold.unlink(missing_ok=True))
        self.post_language("de")
        self.mark_setup_seen()
        self.open_chat()
        sid = self.session_select().input_value()
        self.assertRegex(sid, r"^c[0-9a-f]{12}$",
                         "Der Chat hat keine neue Sitzung angelegt")

        self.send("Bitte hängen bleiben")
        self.wait_for_chat_status("Der Assistent antwortet …", "running")

        touched = []
        deferred = {}
        allow_defer = [True]
        pattern = re.compile(
            r"/api/chat\?session=" + re.escape(sid) + r"(?:$|&)")

        def route_chat(route):
            if route.request.method != "GET":
                route.continue_()
                return
            touched.append(route.request.url)
            if not allow_defer[0] or deferred.get("route") is not None:
                route.continue_()
                return
            allow_defer[0] = False
            response = route.fetch()
            deferred["status"] = response.status
            deferred["body"] = response.text()
            deferred["route"] = route

        self.page.route(pattern, route_chat)
        try:
            self.wait_until(
                lambda: deferred.get("route") is not None,
                timeout=CHAT_WAIT,
                message="Kein laufender Sitzungs-Poll wurde abgefangen")
            snapshot = json.loads(deferred["body"])
            job = snapshot.get("job") or {}
            self.assertEqual("running", job.get("state"), job)
            self.assertEqual("running", job.get("status"), job)

            self.page.locator("button[data-nv-chat-cancel]").first.click()
            self.wait_for_chat_status("Abgebrochen.", "cancelled")
            self.assert_chat_controls(cancel_visible=False, send_enabled=True)

            deferred["route"].fulfill(
                status=deferred["status"], content_type="application/json",
                body=deferred["body"])
            deferred["fulfilled"] = True
            self.page.wait_for_timeout(500)

            self.wait_for_chat_status("Abgebrochen.", "cancelled")
            self.assertNotIn(
                "Der Assistent antwortet",
                self.page.locator("[data-nv-chat-status]").inner_text() or "",
                "Die verspätete Antwort zeigte wieder den laufenden Status")
            self.assert_chat_controls(cancel_visible=False, send_enabled=True)

            settled = len(touched)
            self.page.wait_for_timeout(2300)
            self.assertEqual(
                settled, len(touched),
                "Nach dem Abbruch laufen weitere automatische Sitzungs-Polls: "
                + repr(touched[settled:]))
            self.assert_no_page_errors()
        finally:
            pending = deferred.get("route")
            if pending is not None and not deferred.get("fulfilled"):
                try:
                    pending.abort()
                except PlaywrightError:
                    pass
            hold.unlink(missing_ok=True)

    def test_chat_module_references_no_background_or_refresh_hint(self):
        """Statische Zusage: das Support-Chat-Modul enthält weder die entfernten
        Hintergrund-/Aktualisierungselemente noch deren Texte."""
        source = CHAT_JS.read_text(encoding="utf-8")
        forbidden = (
            "data-nv-chat-background",
            "data-nv-chat-refresh",
            "Auftrag im Hintergrund",
            "Job in the background",
            "im Hintergrund",
            "in the background",
            "Neue Antwort eingegangen",
            "New reply received",
        )
        for token in forbidden:
            with self.subTest(token=token):
                self.assertNotIn(
                    token.casefold(), source.casefold(),
                    "nova-chat.js referenziert noch den entfernten "
                    "Hintergrund-/Aktualisierungspfad: " + token)
        self.assert_no_page_errors()

    def test_session_list_keeps_only_the_last_five_sessions(self):
        """Vorbedingung: sechs ältere Sitzungsdateien mit gestaffelter Zeit.

        Aktion: Chat öffnen (legt die neueste Sitzung an).

        Erwartung: ``select[data-nv-chat-sessions]`` bietet genau fünf Optionen;
        die zwei ältesten Titel fehlen, der neueste alte Titel ist vorhanden.
        Die letzten fünf Sitzungen bleiben gespeichert, ältere werden
        aufgeräumt (Ticket).
        """
        now = time.time()
        for index in range(1, 7):
            self.write_session(
                "c%012x" % index,
                "Alt-" + str(index),
                now - 1000 + index,
                [{"id": "m1", "role": "user", "text": "x", "at": ""}],
            )

        self.open_chat()

        select = self.session_select()
        self.wait_until(
            lambda: select.locator("option").count() == 5,
            message="Die Sitzungsauswahl zeigt nicht genau fünf Sitzungen")
        titles = " | ".join(select.locator("option").all_inner_texts())
        self.assertNotIn("Alt-1", titles)
        self.assertNotIn("Alt-2", titles)
        self.assertIn("Alt-6", titles)
        self.assert_no_page_errors()

    def test_question_card_shows_options_and_free_text_and_answers_via_api(self):
        """Vorbedingung: zwei offene Rückfragen im Laufzeitordner (eine mit
        Auswahl, eine nur mit Freitext).

        Aktion: Chat öffnen, Option ``data-option-index=1`` klicken, danach die
        Freitext-Antwort eingeben und senden.

        Erwartung: ``div[data-nv-chat-question]`` zeigt je eine
        ``button[data-nv-chat-option]`` pro Auswahl sowie
        ``input[data-nv-chat-answer]`` und ``button[data-nv-chat-answer-send]``;
        beide Antworten landen über ``POST /api/questions`` als
        ``<id>.answer.json`` (Option 1 = „Blau“, Freitext wörtlich).
        """
        first = "qab12cd34ef56"
        second = "q0f1e2d3c4b5a"
        self.write_question(first, "Welche Farbe?", ["Rot", "Blau"])

        self.open_chat()

        card = self.page.locator(
            f"div[data-nv-chat-question][data-question-id='{first}']")
        card.wait_for(state="visible", timeout=CHAT_WAIT * 1000)
        options = card.locator("button[data-nv-chat-option]")
        self.assertEqual(2, options.count())
        self.assertEqual(
            ["0", "1"],
            options.evaluate_all(
                "nodes => nodes.map(node => node.getAttribute('data-option-index'))"))
        self.assertTrue(
            card.locator("input[data-nv-chat-answer]").is_visible(),
            "Das Freitextfeld der Frage fehlt")
        self.assertTrue(
            card.locator("button[data-nv-chat-answer-send]").is_visible(),
            "Der Senden-Knopf der Freitext-Antwort fehlt")

        options.nth(1).click()
        self.wait_until(
            self.answer_file(first).exists,
            message="Die Options-Antwort wurde nicht über die API gespeichert")
        answer = json.loads(self.answer_file(first).read_text(encoding="utf-8"))
        self.assertEqual(1, answer["option"])
        self.assertEqual("Blau", answer["option_text"])

        self.write_question(second, "Wie lautet der Name?", [], free_text=True)
        second_card = self.page.locator(
            f"div[data-nv-chat-question][data-question-id='{second}']")
        second_card.wait_for(state="visible", timeout=REPLY_WAIT * 1000)
        second_card.locator("input[data-nv-chat-answer]").fill("Willkommen")
        second_card.locator("button[data-nv-chat-answer-send]").click()
        self.wait_until(
            self.answer_file(second).exists,
            message="Die Freitext-Antwort wurde nicht über die API gespeichert")
        self.assertEqual(
            "Willkommen",
            json.loads(self.answer_file(second).read_text(encoding="utf-8"))["text"])
        self.assert_no_page_errors()

    def test_run_question_card_marks_run_agent_and_links_to_output(self):
        """Vorbedingung: eine Rückfrage mit ``origin="run"`` und eine
        gewöhnliche Frage.

        Aktion: Chat öffnen, Karte vor der Antwort prüfen, den
        Laufprotokoll-Link anklicken.

        Erwartung: Die Lauf-Frage trägt ``data-nv-question-origin="run"``,
        zeigt vor dem Absenden Abzeichen „Agent im Lauf“ und Hinweis
        „Deine Antwort geht an den wartenden Lauf-Agenten, nicht an den Chat.
        Fortschritt und Ergebnis erscheinen im Laufprotokoll.“ sowie den Link
        ``Laufprotokoll öffnen`` auf ``#/project/proj/output``. Die gewöhnliche
        Frage trägt keine dieser Lauf-Markierungen. Der Link wechselt zur
        Projektansicht, beantwortet die Frage nicht und entfernt die Karte
        nicht.
        """
        run_id = "q477477477477"
        plain_id = "q478478478478"
        self.write_question(
            run_id, "Wie soll der Agent fortfahren?", ["Weiter"], origin="run")
        self.write_question(plain_id, "Welche Farbe?", ["Rot", "Blau"])
        self.post_language("de")

        self.open_chat()

        card = self.page.locator(
            f"div[data-nv-chat-question][data-question-id='{run_id}']")
        card.wait_for(state="visible", timeout=CHAT_WAIT * 1000)
        self.assertEqual(
            "run", card.get_attribute("data-nv-question-origin"),
            "Die Lauf-Fragekarte trägt nicht data-nv-question-origin=run")
        badge = card.locator("[data-nv-question-origin-badge]")
        badge.wait_for(state="visible", timeout=CHAT_WAIT * 1000)
        self.assertIn(
            "Agent im Lauf", (badge.first.inner_text() or "").strip(),
            "Das Lauf-Abzeichen fehlt oder ist falsch beschriftet")
        note = card.locator("[data-nv-question-target-note]")
        note.wait_for(state="visible", timeout=CHAT_WAIT * 1000)
        self.assertIn(
            "Deine Antwort geht an den wartenden Lauf-Agenten, nicht an den "
            "Chat. Fortschritt und Ergebnis erscheinen im Laufprotokoll.",
            (note.first.inner_text() or "").strip(),
            "Der Hinweis auf den wartenden Lauf-Agenten fehlt")
        link = card.locator(
            "a[data-nv-question-output-link]"
            "[href='#/project/proj/output']")
        link.wait_for(state="visible", timeout=CHAT_WAIT * 1000)
        self.assertIn(
            "Laufprotokoll öffnen", (link.first.inner_text() or "").strip(),
            "Der Link zum Laufprotokoll ist falsch beschriftet")

        plain = self.page.locator(
            f"div[data-nv-chat-question][data-question-id='{plain_id}']")
        plain.wait_for(state="visible", timeout=CHAT_WAIT * 1000)
        self.assertIsNone(
            plain.get_attribute("data-nv-question-origin"),
            "Eine gewöhnliche Frage ist als Lauf-Frage markiert")
        self.assertEqual(
            0, plain.locator("[data-nv-question-origin-badge]").count(),
            "Eine gewöhnliche Frage zeigt ein Lauf-Abzeichen")
        self.assertEqual(
            0, plain.locator("[data-nv-question-target-note]").count(),
            "Eine gewöhnliche Frage zeigt einen Lauf-Hinweis")
        self.assertEqual(
            0, plain.locator("[data-nv-question-output-link]").count(),
            "Eine gewöhnliche Frage zeigt einen Laufprotokoll-Link")

        link.first.click()
        self.page.locator("main#nv-main[data-nv-view='project']").wait_for(
            state="visible", timeout=25000)
        self.assertEqual(
            "#/project/proj/output",
            self.page.evaluate("() => location.hash"))
        self.assertFalse(
            self.answer_file(run_id).exists(),
            "Der Laufprotokoll-Link hat die Frage beantwortet")
        self.assertGreaterEqual(
            card.count(), 1,
            "Der Laufprotokoll-Link hat die Fragenkarte entfernt")
        self.assert_no_page_errors()

    def test_run_question_answer_shows_status_notice_without_chat_message(self):
        """Vorbedingung: eine offene Rückfrage mit ``origin="run"``.

        Aktion: Im Chat per Freitext antworten, dann einen Fragen-Poll
        abwarten.

        Erwartung: Die Karte verschwindet; im Fragenbereich erscheint
        dauerhaft ``div[data-nv-chat-question-status]`` mit dem Hinweis, dass
        die Antwort an den Agenten im Lauf ging, samt Link auf das
        Laufprotokoll. Die Antwort geht nur an ``POST /api/questions``: kein
        ``POST /api/chat``, keine neue Chat-Nachricht und kein vorgetäuschter
        Assistenten-Beitrag in ``[data-nv-chat-messages]``.
        """
        qid = "q479479479479"
        self.write_question(
            qid, "Wo sollen die Änderungen landen?", [], origin="run")
        self.post_language("de")

        self.open_chat()

        card = self.page.locator(
            f"div[data-nv-chat-question][data-question-id='{qid}']")
        card.wait_for(state="visible", timeout=CHAT_WAIT * 1000)
        messages_before = self.messages().all_inner_texts()

        requests = []

        def record_request(request):
            requests.append(
                (request.method, request.url, request.post_data or ""))

        self.page.on("request", record_request)

        card.locator("input[data-nv-chat-answer]").fill("Bitte im Projektordner")
        card.locator("button[data-nv-chat-answer-send]").click()
        self.wait_until(
            self.answer_file(qid).exists,
            message="Die Freitext-Antwort wurde nicht über die API gespeichert")
        self.wait_until(
            lambda: card.count() == 0,
            message="Die beantwortete Lauf-Fragekarte bleibt im Chat")
        self.assertEqual(
            "Bitte im Projektordner",
            json.loads(self.answer_file(qid).read_text(encoding="utf-8"))["text"])

        status = self.page.locator(
            "[data-nv-chat-questions] "
            f"div[data-nv-chat-question-status][data-question-id='{qid}']")
        status.wait_for(state="visible", timeout=CHAT_WAIT * 1000)
        self.assertIn(
            "Antwort an den Agenten im Lauf gesendet. Fortschritt und "
            "Ergebnis im Laufprotokoll.",
            (status.first.inner_text() or "").strip(),
            "Der Abschlusshinweis im Fragenbereich fehlt oder ist falsch")
        link = status.locator(
            "a[data-nv-question-output-link]"
            "[href='#/project/proj/output']")
        link.wait_for(state="visible", timeout=CHAT_WAIT * 1000)
        self.assertIn(
            "Laufprotokoll öffnen", (link.first.inner_text() or "").strip(),
            "Der Laufprotokoll-Link im Abschlusshinweis ist falsch beschriftet")
        self.assertEqual(
            0,
            self.page.locator(
                "[data-nv-chat-messages] [data-nv-chat-question-status]"
            ).count(),
            "Der Abschlusshinweis wurde als Chat-Nachricht eingefügt")

        self.assertTrue(
            any(method == "POST" and url.endswith("/api/questions")
                for method, url, _data in requests),
            "Die Antwort wurde nicht an POST /api/questions gesendet")
        chat_posts = [
            (method, url, data)
            for method, url, data in requests
            if method == "POST" and "/api/chat" in url
        ]
        self.assertEqual(
            [], chat_posts,
            "Die Fragekarten-Antwort löste eine Chat-Anfrage aus: "
            + repr(chat_posts))

        self.page.wait_for_timeout(1500)
        self.assertTrue(
            status.first.is_visible(),
            "Der Abschlusshinweis verschwindet beim nächsten Fragen-Poll")
        self.assertEqual(
            messages_before, self.messages().all_inner_texts(),
            "Die Fragekarten-Antwort erzeugte eine Chat-Nachricht")
        self.assert_no_page_errors()

    def test_chat_texts_switch_between_german_and_english(self):
        """Vorbedingung: Chat verfügbar, Sprache Englisch gespeichert.

        Aktion: Chat öffnen, Texte lesen; Sprache auf Deutsch stellen und neu
        laden; erneut lesen.

        Erwartung: Alle erfassten Texte sind gefüllt und mindestens einer
        unterscheidet sich zwischen Englisch und Deutsch (vollständige
        Lokalisierung, Ticket).
        """
        self.post_language("en")
        self.open_chat()
        english = self.chat_texts()

        self.post_language("de")
        # Nach dem ersten Laden ist der Token-Hash verbraucht; ein erneutes
        # goto mit anderem Fragment wäre nur eine Same-Document-Navigation
        # ohne Neuladen. Deshalb ausdrücklich neu laden und den Chat erneut
        # öffnen, bevor die deutschen Texte gelesen werden.
        self.page.reload()
        self.page.locator("main#nv-main[data-nv-view='home']").wait_for(
            state="visible", timeout=25000)
        self.ensure_chat_open()
        german = self.chat_texts()

        for key, value in english.items():
            with self.subTest(language="en", text=key):
                self.assertTrue(value, f"Englischer Text fehlt: {key}")
        for key, value in german.items():
            with self.subTest(language="de", text=key):
                self.assertTrue(value, f"Deutscher Text fehlt: {key}")
        self.assertNotEqual(
            english, german,
            "Die Chat-Texte unterscheiden sich nicht zwischen Englisch und "
            "Deutsch: " + repr((english, german)))
        self.assert_no_page_errors()

    def test_english_error_statuses_are_localized(self):
        """Vorbedingung: Sprache Englisch; Chat verfügbar.

        Aktion: Zuerst eine Nachricht über ``MAX_TEXT`` (8000 Zeichen) senden
        (POST-Ablehnung), dann mit gesetzter Fehlermarkierung erneut senden,
        sodass die opencode-Attrappe mit Code 3 endet.

        Erwartung: ``[data-nv-chat-status]`` zeigt englische Texte
        („Message is too long.“, „The agent exited with an error (exit 3).“)
        und nicht die deutschen Quelltexte. Damit ist die Lokalisierung auch
        auf Fehlerpfaden belegt, nicht nur beim normalen Rendern (Review,
        Medium).
        """
        self.post_language("en")
        self.open_chat()
        status = self.page.locator("[data-nv-chat-status]")

        self.send("x" * 8001)
        text = self.wait_for_text(status, "Message is too long.")
        self.assertNotIn("Nachricht ist zu lang.", text)

        flag = self.fakebin / "error.flag"
        flag.write_text("1", encoding="utf-8")
        self.addCleanup(lambda: flag.unlink(missing_ok=True))
        self.send("Bitte prüfen")
        text = self.wait_for_text(
            status, "The agent exited with an error (exit 3).", timeout=REPLY_WAIT)
        self.assertNotIn("Der Agent endete mit Fehler", text)
        self.assert_no_page_errors()

    def test_localized_exit_status_survives_reload(self):
        """Vorbedingung: Sprache Englisch; Chat verfügbar; die
        opencode-Attrappe endet mit gesetzter Fehlermarkierung mit Exit 3.

        Aktion: Nachricht senden, lokalisierten Fehlerstatus abwarten, die
        Fehlermarkierung entfernen, die Seite neu laden, denselben Chat öffnen
        und den Status erneut lesen.

        Erwartung: Vor und nach dem Reload zeigt
        ``[data-nv-chat-status]`` denselben englischen Text „The agent exited
        with an error (exit 3).“ samt Exit-Code, nicht die deutsche
        Quellmeldung. Der Endzustand geht beim Reload also nicht verloren.
        """
        self.post_language("en")
        self.mark_setup_seen()
        flag = self.fakebin / "error.flag"
        flag.unlink(missing_ok=True)
        self.addCleanup(lambda: flag.unlink(missing_ok=True))
        self.open_chat()
        status = self.page.locator("[data-nv-chat-status]")
        text = "Bitte mit Exit 3 scheitern"

        flag.write_text("1", encoding="utf-8")
        self.send(text)
        before = self.wait_for_text(
            status, "The agent exited with an error (exit 3).",
            timeout=REPLY_WAIT)
        self.assertNotIn("Der Agent endete mit Fehler", before)

        flag.unlink(missing_ok=True)
        self.page.reload()
        self.page.locator("main#nv-main[data-nv-view='home']").wait_for(
            state="visible", timeout=25000)
        self.ensure_chat_open()
        self.wait_until(
            lambda: text in self.messages_text(),
            message="Die Chat-Sitzung wurde nach dem Reload nicht geladen: "
                    + repr(self.messages_text()))
        status = self.page.locator("[data-nv-chat-status]")
        after = self.wait_for_text(
            status, "The agent exited with an error (exit 3).",
            timeout=REPLY_WAIT,
            message="Der lokalisierte Fehlerstatus fehlt nach dem Reload")
        self.assertNotIn("Der Agent endete mit Fehler", after)
        self.assert_no_page_errors()

    # ---------- GH-282: Layout-Umschalter ----------

    def test_chat_root_exposes_default_layout_attributes(self):
        """Vorbedingung: Chat verfügbar und offen.

        Aktion: Layout-Attribute der Chat-Wurzel lesen.

        Erwartung: ``div.nv-chat[data-nv-chat]`` trägt
        ``data-nv-chat-side="right"`` und ``data-nv-chat-size="window"`` als
        Standardwerte. Ohne diese Attribute gibt es keinen Umschaltzustand.
        """
        self.open_chat()

        root = self.chat_root()
        self.wait_for_attribute(
            root, "data-nv-chat-side", "right",
            message="Die Chat-Wurzel hat keine Standard-Seite")
        self.wait_for_attribute(
            root, "data-nv-chat-size", "window",
            message="Die Chat-Wurzel hat keine Standard-Größe")
        self.assert_no_page_errors()

    def test_position_button_toggles_chat_side(self):
        """Vorbedingung: Chat offen in der Standard-Seite ``right``.

        Aktion: ``button[data-nv-chat-position]`` zweimal klicken.

        Erwartung: ``data-nv-chat-side`` wechselt ``right`` → ``left`` und beim
        erneuten Klick zurück auf ``right``.
        """
        self.open_chat()

        root = self.chat_root()
        self.wait_for_attribute(root, "data-nv-chat-side", "right")
        position = self.page.locator("button[data-nv-chat-position]")
        position.wait_for(state="visible", timeout=CHAT_WAIT * 1000)

        position.click()
        self.wait_for_attribute(
            root, "data-nv-chat-side", "left",
            message="Der Positions-Umschalter stellt die Seite nicht links ein")
        position.click()
        self.wait_for_attribute(
            root, "data-nv-chat-side", "right",
            message="Der Positions-Umschalter schaltet nicht zurück nach rechts")
        self.assert_no_page_errors()

    def test_size_toggle_switches_between_window_and_full_viewport(self):
        """Vorbedingung: Chat offen in der Standard-Größe ``window``.

        Aktion: ``button[data-nv-chat-size-toggle]`` klicken, Panel-Bounding-Box
        lesen und erneut klicken.

        Erwartung: ``data-nv-chat-size`` wechselt ``window`` → ``full``; im
        Vollbild füllt ``section[data-nv-chat-panel]`` den Viewport (1400x900)
        bis auf wenige Pixel. Nach dem zweiten Klick gilt ``window`` und das
        Panel ist wieder deutlich kleiner als im Vollbild.
        """
        self.open_chat()

        root = self.chat_root()
        self.wait_for_attribute(root, "data-nv-chat-size", "window")
        toggle = self.page.locator("button[data-nv-chat-size-toggle]")
        toggle.wait_for(state="visible", timeout=CHAT_WAIT * 1000)

        toggle.click()
        self.wait_for_attribute(
            root, "data-nv-chat-size", "full",
            message="Der Größen-Umschalter stellt nicht auf Vollbild um")
        full = self.panel_box()
        self.assertLessEqual(
            abs(full["width"] - 1400), 20,
            "Das Panel füllt im Vollbild nicht die Viewport-Breite: " + repr(full))
        self.assertLessEqual(
            abs(full["height"] - 900), 20,
            "Das Panel füllt im Vollbild nicht die Viewport-Höhe: " + repr(full))

        toggle.click()
        self.wait_for_attribute(
            root, "data-nv-chat-size", "window",
            message="Der Größen-Umschalter stellt nicht auf Fenster zurück")
        window = self.panel_box()
        self.assertLess(
            window["width"], full["width"] - 100,
            "Im Fenstermodus ist das Panel nicht schmaler: " + repr(window))
        self.assertLess(
            window["height"], full["height"] - 100,
            "Im Fenstermodus ist das Panel nicht niedriger: " + repr(window))
        self.assert_no_page_errors()

    def test_layout_preferences_survive_reload_and_chat_can_reopen(self):
        """Vorbedingung: Chat offen; der Chat-Zustand liegt in sessionStorage.

        Aktion: Seite nach ``left``/``full`` neu laden und den Chat erneut
        öffnen.

        Erwartung: Die Layout-Präferenzen bleiben über ``page.reload()``
        erhalten (localStorage, nicht sessionStorage): die Wurzel trägt weiter
        ``data-nv-chat-side="left"`` und ``data-nv-chat-size="full"``. Der Chat
        lässt sich danach wieder in den Zustand ``open`` bringen.
        """
        self.open_chat()

        root = self.chat_root()
        position = self.page.locator("button[data-nv-chat-position]")
        position.wait_for(state="visible", timeout=CHAT_WAIT * 1000)
        position.click()
        self.wait_for_attribute(root, "data-nv-chat-side", "left")
        toggle = self.page.locator("button[data-nv-chat-size-toggle]")
        toggle.wait_for(state="visible", timeout=CHAT_WAIT * 1000)
        toggle.click()
        self.wait_for_attribute(root, "data-nv-chat-size", "full")

        self.page.reload()
        self.page.locator("main#nv-main[data-nv-view='home']").wait_for(
            state="visible", timeout=25000)
        root.wait_for(state="attached", timeout=CHAT_WAIT * 1000)
        self.wait_for_attribute(
            root, "data-nv-chat-side", "left",
            message="Die Seiten-Präferenz übersteht das Neuladen nicht")
        self.wait_for_attribute(
            root, "data-nv-chat-size", "full",
            message="Die Größen-Präferenz übersteht das Neuladen nicht")

        self.ensure_chat_open()
        self.assertEqual("open", self.chat_state())
        self.wait_for_attribute(root, "data-nv-chat-side", "left")
        self.wait_for_attribute(root, "data-nv-chat-size", "full")
        self.assert_no_page_errors()

    def test_escape_in_full_mode_restores_window_size(self):
        """Vorbedingung: Chat offen und per Umschalter im Vollbild.

        Aktion: Die Escape-Taste drücken.

        Erwartung: ``data-nv-chat-size`` geht ``full`` → ``window`` zurück;
        Escape beendet also den Vollbildmodus ohne den Chat zu schließen.
        """
        self.open_chat()

        root = self.chat_root()
        toggle = self.page.locator("button[data-nv-chat-size-toggle]")
        toggle.wait_for(state="visible", timeout=CHAT_WAIT * 1000)
        toggle.click()
        self.wait_for_attribute(root, "data-nv-chat-size", "full")

        self.page.keyboard.press("Escape")

        self.wait_for_attribute(
            root, "data-nv-chat-size", "window",
            message="Escape stellt den Vollbildmodus nicht auf Fenster zurück")
        self.assertIn(
            self.chat_state(), ("open", "min"),
            "Escape hat den Chat geschlossen")
        self.assert_no_page_errors()

    # ---------- GH-282: Navigations-Buttons in Antworten ----------

    def test_internal_reply_links_are_rendered_as_nav_buttons(self):
        """Vorbedingung: Chat offen; Attrappe antwortet mit internen und einem
        externen Markdown-Link.

        Aktion: Nachricht senden und die Links der Assistenten-Antwort prüfen.

        Erwartung: Jeder interne Link ist zusätzlich zu ``data-nv-chat-link``
        ein ``a[data-nv-chat-nav]`` mit der Klasse ``nv-chat-nav``. Der externe
        ``https://``-Link bleibt ein normaler Link ohne ``data-nv-chat-nav``
        und ohne diese Klasse.
        """
        self.open_chat()

        self.send("Wie prüfe ich das?")
        self.wait_until(
            lambda: "Hier ist" in self.messages_text(),
            timeout=REPLY_WAIT, message="Die Antwort der Attrappe erscheint nicht")
        assistant = self.page.locator(
            "article.nv-chat-msg[data-nv-chat-message][data-role='assistant']")
        self.assertGreaterEqual(assistant.count(), 1)
        self.wait_until(
            lambda: assistant.locator("a[href='#/agents/vibe-agent']").count() >= 1,
            message="Die Antwort mit allen Links ist nicht vollständig gerendert")

        for href in ("#/settings", "#/project/demo/work", "#/agents/vibe-agent"):
            with self.subTest(href=href):
                link = assistant.locator(
                    f"a[data-nv-chat-link][data-nv-chat-nav][href='{href}']")
                self.assertEqual(
                    1, link.count(),
                    "Interner Link fehlt als a[data-nv-chat-nav]: " + href)
                self.assertIn(
                    "nv-chat-nav", (link.first.get_attribute("class") or "").split(),
                    "Interner Link ist nicht als Button gestylt: " + href)

        external = assistant.locator("a[href='https://vibe.example.org']")
        self.assertEqual(1, external.count(), "Der externe Link fehlt")
        self.assertIsNone(
            external.first.get_attribute("data-nv-chat-nav"),
            "Externe Links dürfen keine Navigations-Buttons sein")
        self.assertNotIn(
            "nv-chat-nav", (external.first.get_attribute("class") or "").split(),
            "Externe Links dürfen nicht als Navigations-Buttons gestylt sein")
        self.assert_no_page_errors()

    def test_reply_nav_links_navigate_to_project_and_agents_views(self):
        """Vorbedingung: Chat offen; Antwort enthält Projekt- und Agenten-Link.

        Aktion: Die Navigations-Links ``#/project/demo/work`` und
        ``#/agents/vibe-agent`` in der Antwort anklicken.

        Erwartung: Der Projekt-Link öffnet ``main#nv-main[data-nv-view='project']``
        mit dem Hash ``#/project/demo/work``, der Agenten-Link
        ``main#nv-main[data-nv-view='agents']`` mit ``#/agents/vibe-agent``.
        Der Chat bleibt dabei als Overlay sichtbar.
        """
        self.open_chat()

        self.send("Wie prüfe ich das?")
        self.wait_until(
            lambda: "Hier ist" in self.messages_text(),
            timeout=REPLY_WAIT, message="Die Antwort der Attrappe erscheint nicht")
        assistant = self.page.locator(
            "article.nv-chat-msg[data-nv-chat-message][data-role='assistant']")
        self.assertGreaterEqual(assistant.count(), 1)

        project = assistant.locator(
            "a[data-nv-chat-nav][href='#/project/demo/work']")
        project.wait_for(state="visible", timeout=CHAT_WAIT * 1000)
        project.first.click()
        self.page.locator("main#nv-main[data-nv-view='project']").wait_for(
            state="visible", timeout=25000)
        self.assertIn("#/project/demo/work", self.page.evaluate("() => location.hash"))
        self.assertTrue(
            self.chat_root().is_visible(),
            "Der Chat verschwindet nach der Projekt-Navigation")

        agent = assistant.locator(
            "a[data-nv-chat-nav][href='#/agents/vibe-agent']")
        agent.wait_for(state="visible", timeout=CHAT_WAIT * 1000)
        agent.first.click()
        self.page.locator("main#nv-main[data-nv-view='agents']").wait_for(
            state="visible", timeout=25000)
        self.assertIn("#/agents/vibe-agent", self.page.evaluate("() => location.hash"))
        self.assertTrue(
            self.chat_root().is_visible(),
            "Der Chat verschwindet nach der Agenten-Navigation")
        self.assert_no_page_errors()

    def test_question_text_link_navigates_to_agents_without_answering(self):
        """Vorbedingung: offene Rückfrage im Chat mit internem
        Markdown-Link im Fragetext.

        Aktion: Chat öffnen und den Link ``#/agents`` in der Fragenkarte
        anklicken.

        Erwartung: die Karte trägt einen sichtbaren Anker mit dem
        Linktext; der Klick öffnet ``main#nv-main[data-nv-view='agents']``,
        beantwortet die Frage nicht (keine Antwortdatei) und die
        Fragenkarte bleibt vorhanden.
        """
        qid = "q372372372372"
        self.write_question(
            qid,
            "TESTER fehlt: Der unabhängige Test-Agent ist nicht "
            "konfiguriert. Siehe [Agents & Teams](#/agents) und danach "
            "erneut prüfen.",
            ["Erneut prüfen"],
        )

        self.open_chat()

        card = self.page.locator(
            f"div[data-nv-chat-question][data-question-id='{qid}']")
        card.wait_for(state="visible", timeout=CHAT_WAIT * 1000)
        link = card.locator("a[href='#/agents']")
        link.wait_for(state="visible", timeout=CHAT_WAIT * 1000)
        self.assertEqual(1, link.count(), "Der Agenten-Link in der Karte fehlt")
        self.assertEqual(
            "Agents & Teams", (link.first.inner_text() or "").strip())
        self.assertIsNotNone(
            link.first.get_attribute("data-nv-question-link"),
            "Der Link trägt kein data-nv-question-link")

        link.first.click()
        self.page.locator("main#nv-main[data-nv-view='agents']").wait_for(
            state="visible", timeout=25000)
        self.assertIn("#/agents", self.page.evaluate("() => location.hash"))
        self.assertFalse(
            self.answer_file(qid).exists(),
            "Der Link-Klick hat die Frage beantwortet")
        self.assertGreaterEqual(
            card.count(), 1,
            "Der Link-Klick hat die Fragenkarte entfernt")
        self.assertTrue(
            self.chat_root().is_visible(),
            "Der Chat verschwindet nach der Agenten-Navigation")
        self.assert_no_page_errors()


if __name__ == "__main__":
    unittest.main()
