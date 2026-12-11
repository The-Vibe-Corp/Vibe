"""GH-296: reproduzierbare Screenshots des Erststart-Assistenten.

Der Test startet eine isolierte vibe-web-Instanz (eigener Port, temporäres
``VIBE``/``HOME``, opencode-Attrappe im PATH) und rendert die **echte** Route
``#/setup/opencode`` in Chromium. Es werden keine echten Modelle oder
MCP-Werkzeuge aufgerufen; die Attrappe liefert nur Versions-/Auth-Antworten.

Ergbnisse (echte Oberfläche, keine Mock-HTML-Seite):

* ``docs/features/GH-296-assistent.png`` -- EN, Viewport 1280 x 800
* ``docs/features/GH-296-assistent-de-mobil.png`` -- DE, Viewport 390 x 844

Aufruf: python3 -m unittest tests.browser.test_setup_screenshot -v

Ist Playwright oder Chromium nicht verfügbar, werden die Fälle sauber über
``unittest.SkipTest`` übersprungen.
"""

import base64
import http.client
import json
import os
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

_SKIP_REASON = None
try:
    from playwright.sync_api import sync_playwright  # noqa: E402
except ImportError as exc:  # pragma: no cover - nur ohne Playwright
    sync_playwright = None
    _SKIP_REASON = "Playwright nicht verfügbar: %s" % exc

REPO = Path(__file__).resolve().parents[2]
WEB = REPO / "bin" / "vibe-web.py"
DOCS = REPO / "docs" / "features"
PNG_EN = DOCS / "GH-296-assistent.png"
PNG_DE_MOBILE = DOCS / "GH-296-assistent-de-mobil.png"

PREREQ_EN = "Prerequisite: OpenCode is installed"
PREREQ_DE = "Voraussetzung: OpenCode ist installiert"

PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"
MIN_PNG_BYTES = 10 * 1024

# Hermetische opencode-Attrappe: nur Versions-/Auth-/Modell-Antworten, keine
# echten Prozesse, keine Modelle, kein Netz. Damit bleibt die Oberfläche echt,
# während der Harness deterministisch "installiert" meldet.
FAKE_OPENCODE = """#!/usr/bin/env bash
if [ "$1" = "--version" ]; then
  printf 'opencode v9.8.7\\n'
  exit 0
fi
if [ "$1" = "auth" ]; then
  printf '[]\\n'
  exit 0
fi
if [ "$1" = "models" ]; then
  printf 'opencode/free-test\\n'
  exit 0
fi
exit 2
"""


def free_port():
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


class _FakeOpenCodeHandler(BaseHTTPRequestHandler):
    """opencode-HTTP-Attrappe: antwortet leer, startet keine Modelle."""

    def log_message(self, *args):
        return

    def do_GET(self):
        body = json.dumps({"data": []}, ensure_ascii=False).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


class SetupScreenshotTest(unittest.TestCase):
    """Erzeugt die beiden Assistenten-Screenshots aus dem echten Browsertest."""

    @classmethod
    def setUpClass(cls):
        if _SKIP_REASON:
            raise unittest.SkipTest(_SKIP_REASON)
        cls.playwright = None
        cls.browser = None
        cls.proc = None
        cls.server_log = None
        cls._fake_http = None
        cls.tmp = None
        try:
            cls.playwright = sync_playwright().start()
            cls.browser = cls.playwright.chromium.launch(headless=True)
        except Exception as exc:
            if cls.playwright is not None:
                cls.playwright.stop()
            raise unittest.SkipTest("Chromium nicht verfügbar: %s" % exc)
        try:
            cls._start_server()
        except Exception:
            cls._stop_all()
            raise

    @classmethod
    def tearDownClass(cls):
        cls._stop_all()

    @classmethod
    def _stop_all(cls):
        try:
            if cls.browser is not None:
                cls.browser.close()
        finally:
            try:
                if cls.playwright is not None:
                    cls.playwright.stop()
            finally:
                try:
                    if cls._fake_http is not None:
                        cls._fake_http.shutdown()
                        cls._fake_http.server_close()
                except Exception:
                    pass
                if cls.proc is not None and cls.proc.poll() is None:
                    cls.proc.terminate()
                    try:
                        cls.proc.wait(timeout=5)
                    except subprocess.TimeoutExpired:
                        cls.proc.kill()
                        cls.proc.wait()
                if cls.server_log is not None:
                    cls.server_log.close()
                if cls.tmp is not None:
                    cls.tmp.cleanup()

    @classmethod
    def _start_server(cls):
        cls.tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        cls.root = Path(cls.tmp.name)
        cls.data_dir = cls.root / "_data"
        cls.data_dir.mkdir()
        cls.state_dir = cls.root / "_state"
        cls.state_dir.mkdir()
        cls.log_dir = cls.root / "_logs"
        cls.log_dir.mkdir()
        (cls.root / "home" / ".config" / "opencode" / "agents").mkdir(parents=True)
        toolchain = cls.root / "_install"
        template = toolchain / "templates" / "generic"
        (template / ".vibe").mkdir(parents=True)
        (template / ".vibe" / "project.env").write_text("TYPE=generic\n", encoding="utf-8")
        (template / "AGENTS.md").write_text("# AGENTS\n", encoding="utf-8")
        (toolchain / "templates" / "common").mkdir(parents=True, exist_ok=True)

        cls.bin_dir = cls.root / "_bin"
        cls.bin_dir.mkdir()
        fake_binary = cls.bin_dir / "opencode"
        fake_binary.write_text(FAKE_OPENCODE, encoding="utf-8")
        fake_binary.chmod(0o755)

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
            "VIBE_DATA": str(cls.data_dir),
            "VIBE_NO_CONTAINER": "1",
            "VIBE_UI_PORT": str(cls.port),
            "VIBE_OPENCODE_PORT": str(cls.oc_port),
            "VIBE_INSTALL": str(toolchain),
            "VIBE_STATE": str(cls.state_dir),
            "VIBE_RUNTIME": str(cls.log_dir),
            "HOME": str(cls.root / "home"),
            "TMPDIR": str(cls.root / "tmp"),
            "VIBE_CONFIG_FILE": str(
                cls.root / "home" / ".config" / "vibe" / "config.json"),
            "VIBE_KEYS_VAULT_KEY": base64.b64encode(b"a" * 32).decode("ascii"),
            "PATH": str(cls.bin_dir) + os.pathsep + env.get("PATH", ""),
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

    def setUp(self):
        DOCS.mkdir(parents=True, exist_ok=True)
        (self.data_dir / "setup.json").unlink(missing_ok=True)
        self._request("POST", "/api/language", {"language": "en"}, self.token)
        self.context = self.browser.new_context(
            viewport={"width": 1280, "height": 800})
        self.page = self.context.new_page()

    def tearDown(self):
        self.page.close()
        self.context.close()

    def _request(self, method, path, body=None, token=None):
        if body is not None and not isinstance(body, (bytes, bytearray)):
            body = json.dumps(body, ensure_ascii=False).encode("utf-8")
        headers = {"Host": f"127.0.0.1:{self.port}"}
        if token is not None:
            headers["X-Token"] = token
        if body is not None:
            headers["Content-Type"] = "application/json"
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        try:
            conn.request(method, path, body=body, headers=headers)
            response = conn.getresponse()
            return response.status, response.read().decode("utf-8", "replace")
        finally:
            conn.close()

    def _wait_until(self, predicate, timeout=25, message="Bedingung nicht erfüllt"):
        deadline = time.time() + timeout
        while time.time() < deadline:
            if predicate():
                return
            self.page.wait_for_timeout(100)
        self.fail(message)

    def open_opencode_step(self):
        """Echte Route #/setup/opencode mit authentifizierter Session öffnen."""
        self.page.goto(self.base + "/#t=" + self.token)
        self._wait_until(
            lambda: self.page.locator(
                "main#nv-main[data-nv-view='home'],"
                " main#nv-main[data-nv-view='setup']").count() > 0,
            message="Die Shell wurde nicht authentifiziert")
        self.page.goto(self.base + "/#/setup/opencode")
        self.page.locator("main#nv-main[data-nv-view='setup']").wait_for(
            state="visible", timeout=25000)
        self._wait_until(
            lambda: self.page.locator(
                "[role='tab'][data-nv-step='opencode'][aria-selected='true']"
            ).count() > 0,
            message="Der OpenCode-Schritt wurde nicht ausgewählt")

    def switch_language(self, lang):
        """Bestehender UI-Sprachmechanismus (VIBE_I18N.set)."""
        self.page.evaluate(
            "lang => window.VIBE_I18N && VIBE_I18N.set(lang)", lang)

    def prerequisite(self, text):
        return self.page.locator("[data-nv-opencode-prereqs] li", has_text=text)

    def wait_for_prerequisite(self, text):
        """Warten, bis die Zeile nach dem (asynchronen) Rendern stabil steht.

        Der Sprachwechsel über VIBE_I18N löst ein verzögertes NV.render() aus.
        Ein Screenshot direkt nach dem ersten Sichtbarwerden kann sonst die
        Zwischenphase mit leerem Panel einfangen. Deshalb nach dem Rendern
        erneut prüfen, unmittelbar bevor das Bild geschrieben wird.
        """
        line = self.prerequisite(text).first
        line.wait_for(state="visible", timeout=25000)
        self.page.wait_for_timeout(400)
        line.wait_for(state="visible", timeout=10000)
        self.assertIn(text, self.page.locator(
            "[role='tabpanel'][data-nv-setup-panel]").inner_text())
        return line

    def assert_png(self, path):
        self.assertTrue(path.is_file(), "Screenshot fehlt: " + str(path))
        data = path.read_bytes()
        self.assertEqual(PNG_SIGNATURE, data[:8],
                         "Keine PNG-Signatur: " + str(path))
        self.assertGreater(len(data), MIN_PNG_BYTES,
                           "Screenshot zu klein: " + str(path))

    def test_english_desktop_screenshot(self):
        """Vorbedingung: frische Instanz, Sprache EN, Viewport 1280 x 800.

        Aktion: echte Route #/setup/opencode öffnen und auf die sichtbare
        Voraussetzungszeile warten. Erwartung: ``GH-296-assistent.png``
        entsteht als echter PNG-Screenshot mit gültiger Signatur und >10 KB.
        """
        self.page.set_viewport_size({"width": 1280, "height": 800})
        self.open_opencode_step()
        self.wait_for_prerequisite(PREREQ_EN)
        self.page.screenshot(path=str(PNG_EN))
        self.assert_png(PNG_EN)

    def test_german_mobile_screenshot(self):
        """Vorbedingung: frische Instanz, Viewport 390 x 844, Sprachwechsel DE.

        Aktion: Route #/setup/opencode öffnen, Sprache über VIBE_I18N auf DE
        umstellen und auf die deutsche Voraussetzungszeile warten. Erwartung:
        ``GH-296-assistent-de-mobil.png`` entsteht als echter PNG-Screenshot
        mit gültiger Signatur und >10 KB.
        """
        self.page.set_viewport_size({"width": 390, "height": 844})
        self.open_opencode_step()
        self.switch_language("de")
        self._wait_until(
            lambda: self.page.locator(
                "[role='tab'][data-nv-step='opencode'][aria-selected='true']"
            ).count() > 0,
            message="Der OpenCode-Schritt ging beim Sprachwechsel verloren")
        self.wait_for_prerequisite(PREREQ_DE)
        self.page.screenshot(path=str(PNG_DE_MOBILE))
        self.assert_png(PNG_DE_MOBILE)


if __name__ == "__main__":
    unittest.main()
