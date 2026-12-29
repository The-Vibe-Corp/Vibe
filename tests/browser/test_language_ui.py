"""Initial UI language from the browser locale and clean English surfaces.

Each case starts an isolated dashboard process with an empty state directory
(fresh installation, no saved ui.json language) or a deliberately stored
language. The browser context sets the locale (Accept-Language and
navigator.language). No model calls or production paths are used.

Run: python3 -m unittest tests.browser.test_language_ui -v
"""

import contextlib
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

_BROWSERS = os.environ.get("PLAYWRIGHT_BROWSERS_PATH")
if not _BROWSERS:
    _DEFAULT = Path.home() / ".cache" / "ms-playwright"
    if _DEFAULT.is_dir():
        os.environ["PLAYWRIGHT_BROWSERS_PATH"] = str(_DEFAULT)

try:
    from playwright.sync_api import sync_playwright  # noqa: E402
except ImportError:  # pragma: no cover - environment without Playwright
    sync_playwright = None

REPO = Path(__file__).resolve().parents[2]
WEB = REPO / "bin" / "vibe-web.py"
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))


def free_port():
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


@unittest.skipIf(sync_playwright is None, "Playwright ist nicht installiert.")
class FreshLanguageBrowserTest(unittest.TestCase):
    """Fresh install starts in the browser language; saved choice wins."""

    @classmethod
    def setUpClass(cls):
        cls.playwright = sync_playwright().start()
        try:
            cls.browser = cls.playwright.chromium.launch(headless=True)
        except Exception as error:  # noqa: BLE001 - Chromium may be missing
            cls.playwright.stop()
            raise unittest.SkipTest(
                "Chromium ist für Playwright nicht verfügbar: " + str(error))

    @classmethod
    def tearDownClass(cls):
        cls.browser.close()
        cls.playwright.stop()

    @contextlib.contextmanager
    def fresh_server(self, ui_language=None, no_commit_project=None):
        tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        root = Path(tmp.name)
        workspace = root / "workspace"
        workspace.mkdir()
        state = root / "_state"
        state.mkdir()
        logs = root / "_logs"
        logs.mkdir()
        data = root / "_data"
        data.mkdir()
        home = root / "home"
        (home / ".config" / "opencode" / "agents").mkdir(parents=True)
        (root / "tmp").mkdir()
        tmux_dir = root / "tmux"
        tmux_dir.mkdir()
        toolchain = root / "_toolchain"
        template = toolchain / "templates" / "generic" / ".vibe"
        template.mkdir(parents=True)
        (template / "project.env").write_text("TYPE=generic\n", encoding="utf-8")
        (root / "models-dev.json").write_text("{}", encoding="utf-8")
        if no_commit_project:
            project = workspace / no_commit_project
            (project / ".vibe").mkdir(parents=True)
            (project / ".vibe" / "project.env").write_text(
                "TYPE=generic\n", encoding="utf-8")
            env = dict(os.environ)
            env.update({
                "GIT_AUTHOR_NAME": "Test",
                "GIT_AUTHOR_EMAIL": "test@example.invalid",
                "GIT_COMMITTER_NAME": "Test",
                "GIT_COMMITTER_EMAIL": "test@example.invalid",
            })
            subprocess.run(
                ["git", "init", "-q"], cwd=project, env=env,
                check=True, capture_output=True, text=True, timeout=30)
        if ui_language is not None:
            (state / "ui.json").write_text(
                json.dumps({"language": ui_language}), encoding="utf-8")

        port = free_port()
        env = os.environ.copy()
        for key in list(env):
            if key.startswith("VIBE") or key.startswith("SANDBOX") or key in (
                    "TMUX", "TMUX_PANE"):
                env.pop(key, None)
        env.update({
            "VIBE": str(workspace),
            "VIBE_DATA": str(data),
            "VIBE_NO_CONTAINER": "1",
            "VIBE_UI_PORT": str(port),
            "VIBE_OPENCODE_PORT": str(free_port()),
            "VIBE_STATE": str(state),
            "VIBE_INSTALL": str(toolchain),
            "VIBE_RUNTIME": str(logs),
            "VIBE_MODELS_DEV_URL": (root / "models-dev.json").as_uri(),
            "HOME": str(home),
            "TMPDIR": str(root / "tmp"),
            "TMUX_TMPDIR": str(tmux_dir),
            "VIBE_CONFIG_FILE": str(home / ".config" / "vibe" / "config.json"),
            "PYTHONDONTWRITEBYTECODE": "1",
        })
        log_path = root / "server.log"
        log_file = open(log_path, "w", encoding="utf-8")
        proc = subprocess.Popen(
            [sys.executable, str(WEB)], env=env,
            stdout=log_file, stderr=subprocess.STDOUT, text=True)
        try:
            token_file = logs / "web.token"
            deadline = time.time() + 30
            while time.time() < deadline:
                if proc.poll() is not None:
                    log_file.flush()
                    raise AssertionError(
                        "vibe-web wurde vorzeitig beendet: "
                        + log_path.read_text(encoding="utf-8", errors="replace"))
                if token_file.exists():
                    try:
                        with socket.create_connection(
                                ("127.0.0.1", port), timeout=0.5):
                            break
                    except OSError:
                        pass
                time.sleep(0.05)
            else:
                raise AssertionError("vibe-web ist nicht erreichbar")
            token = token_file.read_text(encoding="utf-8").strip()
            # Skip the first-start wizard overlay for the shell assertions.
            self._api(port, token, "POST", "/api/setup", {"action": "seen"})
            yield {
                "port": port, "token": token, "root": root,
                "base": "http://127.0.0.1:%d" % port,
            }
        finally:
            if proc.poll() is None:
                proc.terminate()
                try:
                    proc.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait()
            log_file.close()
            tmp.cleanup()

    def _api(self, port, token, method, path, body=None):
        payload = None
        headers = {"Host": "127.0.0.1:%d" % port}
        if token:
            headers["X-Token"] = token
        if body is not None:
            payload = json.dumps(body, ensure_ascii=False).encode("utf-8")
            headers["Content-Type"] = "application/json"
        conn = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
        try:
            conn.request(method, path, body=payload, headers=headers)
            response = conn.getresponse()
            data = response.read().decode("utf-8", "replace")
            return response.status, data
        finally:
            conn.close()

    @contextlib.contextmanager
    def browser_page(self, locale):
        context = self.browser.new_context(
            locale=locale, viewport={"width": 1400, "height": 900})
        page = context.new_page()
        errors = []
        page.on("pageerror", lambda error: errors.append(str(error)))
        try:
            yield page, errors
        finally:
            page.close()
            context.close()

    def _open_shell(self, page, server):
        page.goto(server["base"] + "/#t=" + server["token"])
        page.locator("main#nv-main[data-nv-view='home']").wait_for(
            state="visible", timeout=25000)
        page.wait_for_function(
            """() => {
              const nav = document.querySelector("[data-nv-nav='settings']");
              return !!(nav && (nav.textContent || '').trim());
            }""",
            timeout=25000)

    def _assert_started_in(self, page, server, expected, nav_label):
        self.assertEqual(
            expected, page.evaluate("() => document.documentElement.lang"))
        self.assertEqual(
            expected,
            page.locator("meta[name='vibe-language']").get_attribute("content"))
        nav_text = (page.locator("[data-nv-nav='settings']").first.text_content()
                    or "").strip()
        self.assertEqual(nav_label, nav_text)
        status, body = self._api(
            server["port"], server["token"], "GET", "/api/language")
        self.assertEqual(200, status, body)
        self.assertEqual(expected, json.loads(body)["language"])

    def test_fresh_install_uses_german_for_german_browser_locale(self):
        """Browser locale de-DE starts a fresh install directly in German."""
        with self.fresh_server() as server, \
                self.browser_page("de-DE") as (page, errors):
            self._open_shell(page, server)
            self._assert_started_in(page, server, "de", "Globale Einstellungen")
            self.assertEqual([], errors)

    def test_fresh_install_uses_english_for_english_browser_locale(self):
        """Browser locale en-US starts a fresh install in English."""
        with self.fresh_server() as server, \
                self.browser_page("en-US") as (page, errors):
            self._open_shell(page, server)
            self._assert_started_in(page, server, "en", "Global settings")
            self.assertEqual([], errors)

    def test_stored_language_wins_over_browser_locale(self):
        """A saved ui.json language beats the browser locale in both directions."""
        for stored, locale, nav_label in (
            ("en", "de-DE", "Global settings"),
            ("de", "en-US", "Globale Einstellungen"),
        ):
            with self.subTest(stored=stored, locale=locale):
                with self.fresh_server(ui_language=stored) as server, \
                        self.browser_page(locale) as (page, errors):
                    self._open_shell(page, server)
                    self._assert_started_in(page, server, stored, nav_label)
                    self.assertEqual([], errors)

    def test_english_project_card_shows_no_german_no_commit_status(self):
        """A repository without commits renders its status in English only."""
        from tests.unit.test_ui_language_consistency import foreign_hits

        with self.fresh_server(
                ui_language="en", no_commit_project="leerprojekt") as server, \
                self.browser_page("en-US") as (page, errors):
            self._open_shell(page, server)
            page.locator("[data-nv-action='open-project']").first.click()
            page.locator("main#nv-main[data-nv-view='project']").wait_for(
                state="visible", timeout=25000)
            card = page.locator("section[data-nv-state-card]").first
            card.wait_for(state="visible", timeout=20000)

            def card_ready():
                text = card.inner_text() or ""
                return "Last commit" in text

            deadline = time.time() + 20
            while time.time() < deadline:
                if card_ready():
                    break
                time.sleep(0.1)
            else:
                self.fail("Die Zustandskarte zeigt keinen englischen Commit-Abschnitt")
            card_text = card.inner_text() or ""
            self.assertNotIn("noch kein", card_text.lower())
            self.assertRegex(
                card_text.lower(), r"no commit|commit yet|commit available")
            self.assertEqual(
                [], foreign_hits("en", card_text),
                "Projektkarte mischt deutsche Fragmente in die englische UI: "
                + repr(card_text))
            self.assertEqual([], errors)


if __name__ == "__main__":
    unittest.main()
