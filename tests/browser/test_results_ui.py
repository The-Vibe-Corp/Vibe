"""Ergebnis-Karte im Ticketdetail (GH-293, ON-5): Klartext-Ergebnis je Paket.

Aufruf: python3 -m unittest tests.browser.test_results_ui -v

Der Test nutzt einen echten vibe-web-Server mit isolierter HOME/VIBE/State und
dem Projekt ``proj``. Es werden keine Agentenläufe gestartet: der Entwurf wird
als Datei vorbereitet, und der Knopf ``result-draft`` wird nie geklickt.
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
PROJECT = "proj"

STAMP = "2026-01-01T00:00:00+00:00"

# Die Akzeptanzkriterien kommen aus dem gleichnamigen Abschnitt der
# Ticketbeschreibung. Zwei [x] und ein [ ] erzwingen die proven- und die
# unverified-Darstellung eines erledigten Pakets (GH-493).
DESCRIPTION_CRITERIA = (
    "Ziel: Klartext-Ergebnis ohne Loglesen.\n\n"
    "### Akzeptanzkriterien\n"
    "- [x] Status erscheint in Klartext\n"
    "- [x] Pull Request ist verlinkt\n"
    "- [ ] Kosten nennen eine Einheit\n"
)

LONG_FILES = [
    "src/vibe/alpha.py",
    "src/vibe/beta.py",
    "src/vibe/gamma.py",
    "tests/test_alpha.py",
    "docs/handbuch.md",
    "README.md",
]


def ticket(tid, title, type="task", state="open", **extra):
    record = {
        "id": tid, "title": title, "type": type, "state": state,
        "description": "", "github": None, "pr_url": "", "commit": "",
        "test": "", "blocked_reason": "", "waiting_note": "",
        "priority": "", "dependencies": [],
        "created": STAMP, "updated": STAMP,
    }
    record.update(extra)
    return record


# Zusätzliche done-Tickets trennen die Nachweis-Aussage vom Rohzustand:
# fehlender test, offene Kriterien und vollständig belegte Kriterien.
DESCRIPTION_ALL_CHECKED = (
    "### Akzeptanzkriterien\n"
    "- [x] Erstes Kriterium\n"
    "- [x] Zweites Kriterium\n"
)
DESCRIPTION_PARTIAL = (
    "### Akzeptanzkriterien\n"
    "- [x] Erstes Kriterium\n"
    "- [ ] Zweites Kriterium\n"
    "- Kriterium ohne Markierung\n"
)

# GH-449: Bestehende Checkliste ohne Überschrift. Nur die Checkbox-Zeilen
# sind Kriterien; der einfache Bullet und die leere Checkbox entfallen.
DESCRIPTION_LEGACY = (
    "Ziel: Bestehende Checkliste ohne Überschrift.\n\n"
    "- [x] Erstes Legacy-Kriterium\n"
    "- [ ] Zweites Legacy-Kriterium\n"
    "* [X] Drittes Legacy-Kriterium\n"
    "- Ein einfacher Bullet ohne Checkbox\n"
    "- [ ]   \n"
)

# Vier Zustände, drei Nachweis-Varianten plus ein Ticket ohne belegbare Daten.
TICKETS = [
    ticket("AP-PROG", "Laufendes Paket", state="in-progress",
           description="Noch in Arbeit."),
    ticket("AP-WAIT", "Paket wartet auf Freigabe", state="waiting-merge",
           commit="abc1234", commits=3, files=list(LONG_FILES),
           pr_url="https://github.com/example/repo/pull/42",
           description="Der Pull Request ist offen."),
    ticket("AP-DONE", "Fertiges Paket", state="done",
           commit="def5678", commits=2,
           files=["src/vibe/done.py", "tests/test_done.py"],
           test="bash scripts/verify.sh quick",
           description=DESCRIPTION_CRITERIA),
    ticket("AP-BLOCK", "Blockiertes Paket", state="blocked",
           blocked_reason="externe Freigabe fehlt",
           description="Wartet auf Freigabe."),
    ticket("AP-EMPTY", "Paket ohne Nachweis", state="future-state",
           description=""),
    # (a) done, aber ohne Nachweis-Befehl.
    ticket("AP-NOEV", "Fertig ohne Test", state="done",
           commit="aaa1111", files=["src/vibe/noev.py"],
           description=DESCRIPTION_ALL_CHECKED),
    # (b) done mit test, aber offenen Kriterien ([ ] und einfacher Bullet).
    ticket("AP-PART", "Fertig mit offenem Kriterium", state="done",
           commit="bbb2222", files=["src/vibe/part.py"],
           test="bash scripts/verify.sh quick",
           description=DESCRIPTION_PARTIAL),
    # Positive Kontrolle: done mit test und allen Kriterien [x].
    ticket("AP-FULL", "Fertig mit vollständigem Nachweis", state="done",
           commit="ccc3333", files=["src/vibe/full.py"],
           test="bash scripts/verify.sh full",
           description=DESCRIPTION_ALL_CHECKED),
    # GH-449: bereit/offen ohne jeden Laufbeleg (keine sessions/commit/test/
    # pr_url, kein Registry-Eintrag in der isolierten Runtime).
    ticket("AP-READY", "Bereites Paket ohne Lauf", state="open",
           description=(
               "Ziel: Bereites Paket.\n\n"
               "## Akzeptanzkriterien\n\n"
               "- [ ] Bereites Kriterium ohne Lauf\n")),
    # GH-449: Checkboxliste ohne Überschrift, mit Nachweis-Befehl.
    ticket("AP-LEGACY", "Legacy-Checkliste ohne Überschrift",
           state="in-progress",
           commit="111aaaa1", files=["src/vibe/legacy.py"],
           test="bash scripts/verify.sh quick",
           description=DESCRIPTION_LEGACY),
    # GH-449: Commit-Hash und Dateiliste vorhanden, aber keine Commit-Zahl.
    ticket("AP-COMMITFILES", "Commit mit Dateien ohne Commitzahl",
           state="in-progress",
           commit="abc1234",
           files=["src/vibe/one.py", "src/vibe/two.py"],
           test="bash scripts/verify.sh quick",
           description=DESCRIPTION_ALL_CHECKED),
    # GH-449: Nachweis vorhanden, aber keine PR-URL; im Konfigurationsfall
    # schaltet der Test GitHub in der Projektdatei ein.
    ticket("AP-GHUNK", "Ohne PR-URL bei GitHub", state="in-progress",
           commit="999bbbb9", commits=1, files=["src/vibe/ghunk.py"],
           test="bash scripts/verify.sh quick",
           description=DESCRIPTION_ALL_CHECKED),
]


def free_port():
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


@unittest.skipIf(sync_playwright is None, "Playwright ist nicht installiert.")
class ResultsCardBrowserTest(unittest.TestCase):
    """Karte „Ergebnis" im Kontext-Panel eines Ticketdetails."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        cls.root = Path(cls.tmp.name)
        cls.project = cls.root / PROJECT
        (cls.project / ".vibe").mkdir(parents=True)
        (cls.project / ".vibe" / "project.env").write_text(
            "TYPE=generic\n", encoding="utf-8")
        (cls.root / "home" / ".config" / "opencode" / "agents").mkdir(
            parents=True)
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
        self.results = self.project / ".vibe" / "results"
        if self.results.exists():
            shutil.rmtree(self.results)
        self.results.mkdir(parents=True)
        self.write_store(TICKETS)
        self.post_language("de")
        self.page_errors = []
        self.dialogs = []
        self.context = self.browser.new_context(
            viewport={"width": 1500, "height": 1100})
        self.page = self.context.new_page()
        self.page.on("pageerror",
                     lambda error: self.page_errors.append(str(error)))
        self.page.on("dialog", self._on_dialog)
        self._nav = 0

    def tearDown(self):
        self.page.close()
        self.context.close()

    def _on_dialog(self, dialog):
        self.dialogs.append(dialog.type + ": " + dialog.message)
        dialog.accept()

    def write_store(self, rows):
        (self.project / ".vibe" / "tickets.json").write_text(
            json.dumps({"version": 1, "tickets": rows},
                       ensure_ascii=False, indent=1) + "\n",
            encoding="utf-8")

    def records(self):
        doc = json.loads((self.project / ".vibe" / "tickets.json").read_text(
            encoding="utf-8"))
        return {row["id"]: row for row in doc["tickets"]}

    def write_project_env(self, text):
        (self.project / ".vibe" / "project.env").write_text(
            text, encoding="utf-8")

    def read_project_env(self):
        return (self.project / ".vibe" / "project.env").read_text(
            encoding="utf-8")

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

    def set_language(self, lang):
        """Server Sprache setzen und das Dokument neu laden (Meta-Sprache)."""
        status, body = self.post_language(lang)
        self.assertEqual(200, status, "Sprache " + lang + ": " + body)
        self._nav += 1
        self.page.goto(f"{self.base}/?v={self._nav}#t={self.token}")
        self.page.locator("main#nv-main[data-nv-view='home']").wait_for(
            state="visible", timeout=25000)
        self.assertEqual(
            lang, self.page.evaluate("() => document.documentElement.lang"))

    def open_work(self):
        self.page.goto(self.base + "/#/project/" + PROJECT + "/work")
        self.page.locator("main#nv-main[data-nv-view='project']").wait_for(
            state="visible", timeout=25000)
        self.page.locator("section[data-nv-ppanel='work']").wait_for(
            state="visible", timeout=20000)

    def open_detail(self, tid, done=False):
        """Kontext-Panel über die Schaltfläche „Details" einer Karte öffnen."""
        if done:
            toggle = self.page.locator("[data-nv-work-hide-done]")
            if toggle.count():
                toggle.first.click()
        card = self.page.locator(f"article[data-nv-ticket='{tid}']").first
        card.wait_for(state="visible", timeout=20000)
        details = card.locator("button[data-nv-action='ticket-details']").first
        self.assertEqual(1, details.count(),
                         "Die Karte " + tid + " hat keinen Details-Knopf")
        details.click()
        detail = self.page.locator(f"[data-nv-ticket-detail='{tid}']").first
        detail.wait_for(state="visible", timeout=20000)
        return detail

    def result_card(self, detail):
        card = detail.locator("[data-nv-result-card]")
        self.assertEqual(
            1, card.count(), "Im Ticketdetail fehlt die Karte 'Ergebnis'")
        card.first.wait_for(state="visible", timeout=20000)
        return card.first

    def block(self, card, name):
        node = card.locator(f'[data-nv-result-block="{name}"]')
        self.assertEqual(1, node.count(),
                         "Der Ergebnis-Block " + name + " fehlt")
        node.first.wait_for(state="visible", timeout=20000)
        return node.first

    def route_costs(self, packages):
        """GET /api/costs mit einer Paketzeile je Ticket-ID stubben."""
        tokens = {"input": 1000, "cached": 0, "output": 100}
        total_cost = sum(float(row.get("cost") or 0) for row in packages)
        detail = {
            "available": True, "project": PROJECT,
            "packages": packages,
            "total": {"tokens": tokens, "cost": total_cost, "sessions": 1},
            "monthly": [], "user_prices": {}, "global_prices": {},
        }
        overview = {
            "available": True, "currency": "EUR",
            "projects": [{
                "name": PROJECT, "packages": len(packages), "sessions": 1,
                "tokens": tokens, "cost": total_cost, "monthly": [],
            }],
            "total": {"tokens": tokens, "cost": total_cost, "sessions": 1},
            "monthly": [], "global_prices": {},
        }

        def handle(route):
            body = detail if "name=" in route.request.url else overview
            route.fulfill(status=200, content_type="application/json",
                          body=json.dumps(body, ensure_ascii=False))

        self.page.route("**/api/costs*", handle)

    def cost_packages(self):
        tokens = {"input": 1000, "cached": 0, "output": 100}
        return [
            {"id": "AP-DONE", "title": "Fertiges Paket", "month": "2026-01",
             "sessions": 1, "tokens": tokens, "cost": 0.042,
             "models": [{"price_source": "system"}]},
            {"id": "AP-WAIT", "title": "Paket wartet auf Freigabe",
             "month": "2026-01", "sessions": 1, "tokens": tokens,
             "cost": 0.0123, "models": [{"price_source": "unbekannt"}]},
        ]

    def wait_until(self, predicate, timeout=20, message="Bedingung nicht erfüllt"):
        deadline = time.time() + timeout
        while time.time() < deadline:
            if predicate():
                return
            self.page.wait_for_timeout(100)
        self.fail(message)

    def assert_clean_page(self):
        self.assertEqual([], self.page_errors,
                         "Die Ergebnisansicht erzeugte JavaScript-Fehler")


class ResultCardContractTest(ResultsCardBrowserTest):
    """Stabile DOM-Hooks und Klartext-Status in allen relevanten Zuständen."""

    def test_card_exposes_four_stable_blocks_summary_draft_and_actions(self):
        """Vor: in-progress-Ticket. Aktion: Detail über „Details" öffnen.

        Erwartung: die Karte `[data-nv-result-card]` enthält genau die vier
        Blöcke status/changes/criteria/cost sowie Zusammenfassung, Entwurf
        und die drei Aktionen draft/apply/discard mit stabilen Hooks.
        """
        self.set_language("de")
        self.open_work()
        detail = self.open_detail("AP-PROG")
        card = self.result_card(detail)

        names = card.locator("[data-nv-result-block]").evaluate_all(
            "els => els.map(e => e.getAttribute('data-nv-result-block'))")
        self.assertEqual(
            {"status", "changes", "criteria", "cost"}, set(names),
            "Die vier festen Ergebnis-Blöcke sind unvollständig: " + repr(names))
        self.assertEqual(4, len(names),
                         "Es gibt mehr oder weniger als vier Ergebnis-Blöcke")
        for name in ("status", "changes", "criteria", "cost"):
            self.block(card, name)
        for hook in ("summary", "draft"):
            self.assertEqual(1, card.locator(
                f"[data-nv-result-{hook}]").count(),
                "Der Hook data-nv-result-" + hook + " fehlt")
        for action in ("result-draft", "result-apply", "result-discard"):
            self.assertEqual(1, card.locator(
                f"[data-nv-action='{action}']").count(),
                "Die Aktion " + action + " fehlt in der Ergebniskarte")
        self.assert_clean_page()

    def test_status_is_plain_text_with_adoption_hint(self):
        """Vor: waiting-merge-Ticket mit PR. Erwartung: kein Rohwert
        ``waiting-merge`` im Statusblock, sondern Klartext und der Hinweis,
        dass ein fertiger Agent noch nicht die Übernahme bedeutet.
        """
        self.set_language("de")
        self.route_costs(self.cost_packages())
        self.open_work()
        detail = self.open_detail("AP-WAIT")
        card = self.result_card(detail)
        status = self.block(card, "status").inner_text()

        self.assertNotRegex(
            status, r"(?i)\bwaiting[- ]merge\b|\bawaiting[- ]merge\b",
            "Der Statusblock zeigt den Rohzustand: " + repr(status))
        self.assertRegex(
            status, r"(?i)freigabe|merge|pull request",
            "Der Statusblock nennt keinen Klartextzustand: " + repr(status))
        self.assertIn(
            "Ein fertiger Agent bedeutet noch nicht, dass die Änderung "
            "übernommen ist.", card.inner_text(),
            "Der Hinweis zur Übernahme fehlt in der Ergebniskarte")
        self.assert_clean_page()

    def test_changes_show_counts_truncated_file_list_and_safe_pr_link(self):
        """Vor: waiting-merge mit sechs Dateien, drei Commits und PR-URL.

        Erwartung: der Block nennt die Commit- und Dateizahl, eine gekürzte
        Dateiliste (nicht alle Dateien) und einen PR-Link in einem neuen Tab
        mit ``rel="noopener noreferrer"``.
        """
        self.set_language("de")
        self.route_costs(self.cost_packages())
        self.open_work()
        detail = self.open_detail("AP-WAIT")
        card = self.result_card(detail)
        changes = self.block(card, "changes")
        text = changes.inner_text()

        self.assertRegex(
            text, r"\b3\b", "Die Commit-Zahl 3 fehlt im Änderungsblock")
        self.assertRegex(
            text, r"\b6\b", "Die Dateizahl 6 fehlt im Änderungsblock")
        shown = [name for name in LONG_FILES if name in text]
        self.assertTrue(shown, "Keine Datei aus der Liste wird angezeigt")
        self.assertLess(
            len(shown), len(LONG_FILES),
            "Die Dateiliste ist nicht gekürzt: " + repr(shown))

        links = changes.locator("a[href*='pull/42']")
        self.assertEqual(1, links.count(), "Der Pull-Request-Link fehlt")
        link = links.first
        self.assertEqual("_blank", link.get_attribute("target"))
        rel = (link.get_attribute("rel") or "").lower().split()
        self.assertIn("noopener", rel)
        self.assertIn("noreferrer", rel)
        self.assert_clean_page()

    def test_criteria_show_proven_and_unverified_labels_with_evidence(self):
        """Vor: erledigtes Ticket mit ``[x]``- und ``[ ]``-Kriterien und
        einem Testbefehl.

        Erwartung in DE und EN: Die Kriterien stammen aus dem Abschnitt
        „Akzeptanzkriterien" der Beschreibung. ``[x]`` erscheint als ✓ mit
        Label „Nachgewiesen"/„Proven"; ``[ ]`` trägt das neutrale Label
        „Nicht einzeln geprüft"/„Not individually checked" - nie ✗ und nie
        die pauschale Meldung „nicht vollständig belegt"/„not fully
        evidenced". Die Ergebnisaussage lautet „Nachweis vorhanden –
        Kriterien nicht einzeln geprüft" bzw. „Evidence available –
        criteria not individually checked", der Nachweis-Befehl steht im
        Block und der Quellenhinweis nennt die Ticket-Checkboxen als
        Quelle ohne Einzelprüfung je Kriterium.
        """
        cases = (
            ("de", "Nachgewiesen", "Nicht einzeln geprüft",
             "Nachweis vorhanden – Kriterien nicht einzeln geprüft",
             "nicht vollständig belegt",
             "Automatische Auswertung der Ticket-Checkboxen; "
             "keine Einzelprüfung je Kriterium."),
            ("en", "Proven", "Not individually checked",
             "Evidence available – criteria not individually checked",
             "not fully evidenced",
             "Automatic evaluation of the ticket checkboxes; "
             "no individual check per criterion."),
        )
        for lang, proven, unverified, outcome, forbidden, hint in cases:
            with self.subTest(language=lang):
                self.set_language(lang)
                self.route_costs(self.cost_packages())
                self.open_work()
                detail = self.open_detail("AP-DONE", done=True)
                card = self.result_card(detail)
                criteria = self.block(card, "criteria")
                text = criteria.inner_text()

                for label in ("Status erscheint in Klartext",
                              "Pull Request ist verlinkt",
                              "Kosten nennen eine Einheit"):
                    self.assertIn(label, text,
                                  "Das Kriterium " + repr(label)
                                  + " fehlt in " + lang)
                self.assertIn("✓", text,
                              "Ein Haken für proven-Kriterien fehlt in "
                              + lang + ": " + repr(text))
                self.assertIn(proven, text,
                              "Das Label für proven-Kriterien fehlt in "
                              + lang + ": " + repr(text))
                self.assertIn(unverified, text,
                              "Das Label für unverified-Kriterien fehlt in "
                              + lang + ": " + repr(text))
                self.assertNotRegex(
                    text, r"[✗✘✕☒]",
                    "Nicht abgehakte Kriterien eines erledigten Pakets "
                    "erscheinen als Fehler in " + lang + ": " + repr(text))
                self.assertIn("bash scripts/verify.sh quick", text,
                              "Der Nachweis-Befehl fehlt im Kriterienblock")
                self.assertIn(outcome, text,
                              "Die Ergebnisaussage für ein erledigtes "
                              "Paket mit unverified-Kriterium fehlt in "
                              + lang + ": " + repr(text))
                self.assertNotIn(forbidden, text,
                                 "Die pauschale Fehlermeldung erscheint "
                                 "für ein erledigtes Paket in " + lang
                                 + ": " + repr(text))
                self.assertIn(hint, text,
                              "Der Quellenhinweis zu den Ticket-Checkboxen "
                              "fehlt in " + lang + ": " + repr(text))
                self.page.keyboard.press("Escape")
                detail.wait_for(state="hidden", timeout=10000)
        self.assert_clean_page()

    def test_legacy_checklist_without_heading_shows_proven_and_open_labels(self):
        """Vor: nicht erledigtes Ticket mit ``- [x]``/``- [ ]``-Liste ohne
        Überschrift und mit Testbefehl.

        Erwartung in DE und EN: ``[x]`` erscheint als ✓ mit Label
        „Nachgewiesen"/„Proven", ``[ ]`` als open mit neutralem Label
        „Offen"/„Open" - nie ✗. Die Ergebnisaussage lautet „offen"/„open";
        keine rohe ``- [ ]``-Zeile, kein einfacher Bullet, kein
        „unbekannt" und kein „nicht vollständig belegt" im Kriterienblock;
        der Quellenhinweis nennt die Ticket-Checkboxen als Quelle.
        """
        cases = (
            ("de", "Nachgewiesen", "Offen", "offen",
             "Automatische Auswertung der Ticket-Checkboxen; "
             "keine Einzelprüfung je Kriterium."),
            ("en", "Proven", "Open", "open",
             "Automatic evaluation of the ticket checkboxes; "
             "no individual check per criterion."),
        )
        for lang, proven, open_label, outcome, hint in cases:
            with self.subTest(language=lang):
                self.set_language(lang)
                self.route_costs(self.cost_packages())
                self.open_work()
                detail = self.open_detail("AP-LEGACY")
                card = self.result_card(detail)
                text = self.block(card, "criteria").inner_text()

                for label in ("Erstes Legacy-Kriterium",
                              "Zweites Legacy-Kriterium",
                              "Drittes Legacy-Kriterium"):
                    self.assertIn(label, text,
                                  "Das Legacy-Kriterium " + repr(label)
                                  + " fehlt in " + lang)
                self.assertIn("✓", text,
                              "Ein Haken für proven-Kriterien fehlt in "
                              + lang + ": " + repr(text))
                self.assertIn(proven, text,
                              "Das Label für proven-Kriterien fehlt in "
                              + lang + ": " + repr(text))
                self.assertIn(open_label, text,
                              "Das Label für open-Kriterien fehlt in "
                              + lang + ": " + repr(text))
                self.assertNotRegex(
                    text, r"[✗✘✕☒]",
                    "Offene Kriterien erscheinen als Fehler in " + lang
                    + ": " + repr(text))
                self.assertNotRegex(
                    text, r"-\s*\[[ xX]\]|\[[ xX]\]",
                    "Eine rohe Checkbox-Zeile wird angezeigt in " + lang
                    + ": " + repr(text))
                self.assertNotIn("Einfacher Bullet ohne Checkbox", text,
                                 "Ein einfacher Bullet wird als Kriterium "
                                 "gezeigt")
                self.assertIn("bash scripts/verify.sh quick", text,
                              "Der Nachweis-Befehl fehlt im Kriterienblock")
                self.assertIn(outcome, text,
                              "Die offene Ergebnisaussage fehlt in " + lang
                              + ": " + repr(text))
                self.assertIn(hint, text,
                              "Der Quellenhinweis zu den Ticket-Checkboxen "
                              "fehlt in " + lang + ": " + repr(text))
                self.assertNotIn("nicht vollständig belegt", text)
                self.assertNotIn("not fully evidenced", text)
                self.assertNotRegex(
                    text, r"(?i)\bunbekannt\b",
                    "Der Kriterienblock zeigt unbekannt trotz Kriterien in "
                    + lang + ": " + repr(text))
                self.page.keyboard.press("Escape")
                detail.wait_for(state="hidden", timeout=10000)
        self.assert_clean_page()

    def test_changes_block_omits_unknown_commit_count_when_files_known(self):
        """Vor: Ticket mit Commit-Hash und Dateiliste, aber ohne Commit-Zahl.

        Erwartung DE/EN: die Dateizahl und der Commit-Hash erscheinen; kein
        widersprüchliches „unbekannt"/„unknown" für die Änderungen.
        """
        cases = (
            ("de", r"\b2\s+Dateien\b", r"(?i)\bunbekannt\b"),
            ("en", r"\b2\s+files\b", r"(?i)\bunknown\b"),
        )
        for lang, files_expected, unknown_forbidden in cases:
            with self.subTest(language=lang):
                self.set_language(lang)
                self.route_costs(self.cost_packages())
                self.open_work()
                detail = self.open_detail("AP-COMMITFILES")
                card = self.result_card(detail)
                text = self.block(card, "changes").inner_text()

                self.assertRegex(
                    text, files_expected,
                    "Die Dateizahl fehlt in " + lang + ": " + repr(text))
                self.assertIn("abc1234", text,
                              "Der Commit-Hash fehlt in " + lang
                              + ": " + repr(text))
                self.assertNotRegex(
                    text, unknown_forbidden,
                    "Der Änderungsblock zeigt widersprüchlich unbekannt in "
                    + lang + ": " + repr(text))
                self.page.keyboard.press("Escape")
                detail.wait_for(state="hidden", timeout=10000)
        self.assert_clean_page()

    def test_pull_request_is_not_configured_without_github_in_de_and_en(self):
        """Vor: Ticket ohne PR-URL, Projekt ohne GitHub-Konfiguration/Remote.

        Erwartung DE: „Pull Request: nicht konfiguriert (lokaler Merge)";
        EN: „Pull request: not configured (local merge)"; kein PR-Link.
        """
        cases = (
            ("de", "Pull Request: nicht konfiguriert (lokaler Merge)"),
            ("en", "Pull request: not configured (local merge)"),
        )
        for lang, expected in cases:
            with self.subTest(language=lang):
                self.set_language(lang)
                self.route_costs(self.cost_packages())
                self.open_work()
                detail = self.open_detail("AP-READY")
                card = self.result_card(detail)
                changes = self.block(card, "changes")
                text = changes.inner_text()

                self.assertIn(
                    expected, text,
                    "Die lokale PR-Aussage fehlt in " + lang + ": " + repr(text))
                self.assertEqual(
                    0, changes.locator("a[href*='pull/']").count(),
                    "Ohne PR-URL wird ein Pull-Request-Link gezeigt")
                self.page.keyboard.press("Escape")
                detail.wait_for(state="hidden", timeout=10000)
        self.assert_clean_page()

    def test_pull_request_is_unknown_when_github_configured_without_pr_url(self):
        """Vor: Ticket ohne PR-URL, Projekt mit aktiver GitHub-Konfiguration.

        Erwartung DE: „Pull Request: unbekannt"; EN: „Pull request: unknown".
        Die Projektdatei wird nach dem Fall wiederhergestellt.
        """
        original = self.read_project_env()
        cases = (
            ("de", "Pull Request: unbekannt"),
            ("en", "Pull request: unknown"),
        )
        try:
            self.write_project_env(
                'TYPE=generic\nGITHUB_ENABLED="1"\n'
                'GITHUB_REPO="owner/name"\n')
            for lang, expected in cases:
                with self.subTest(language=lang):
                    self.set_language(lang)
                    self.route_costs(self.cost_packages())
                    self.open_work()
                    detail = self.open_detail("AP-GHUNK")
                    card = self.result_card(detail)
                    changes = self.block(card, "changes")
                    text = changes.inner_text()

                    self.assertIn(
                        expected, text,
                        "Die unbekannte PR-Aussage fehlt in " + lang
                        + " trotz GitHub-Konfiguration: " + repr(text))
                    self.assertEqual(
                        0, changes.locator("a[href*='pull/']").count(),
                        "Ohne PR-URL wird ein Pull-Request-Link gezeigt")
                    self.page.keyboard.press("Escape")
                    detail.wait_for(state="hidden", timeout=10000)
        finally:
            self.write_project_env(original)
        self.assert_clean_page()

    def test_cost_block_uses_costs_api_with_currency_and_unknown_price(self):
        """Vor: ``/api/costs`` liefert Paketzeilen für zwei Ticket-IDs.

        Erwartung: Der Kostenblock zeigt für das erledigte Paket den Wert
        mit Währungseinheit, für das wartende Paket den Hinweis auf einen
        unbekannten Preis.
        """
        self.set_language("de")
        self.route_costs(self.cost_packages())
        self.open_work()
        detail = self.open_detail("AP-DONE", done=True)
        card = self.result_card(detail)
        text = self.block(card, "cost").inner_text()
        self.assertRegex(text, r"0[.,]0420", "Der Kostenwert fehlt")
        self.assertIn("€", text, "Die Währungseinheit fehlt")

        self.page.keyboard.press("Escape")
        detail.wait_for(state="hidden", timeout=10000)
        detail = self.open_detail("AP-WAIT")
        card = self.result_card(detail)
        text = self.block(card, "cost").inner_text()
        self.assertRegex(
            text, r"(?i)preis.{0,40}(unbekannt|nicht bekannt|nicht belegt)"
                  r"|(unbekannt|nicht bekannt).{0,40}preis"
                  r"|unknown.{0,30}price|price.{0,30}unknown",
            "Der Hinweis auf den unbekannten Preis fehlt: " + repr(text))
        self.assert_clean_page()

    def test_missing_data_shows_unknown_in_all_four_blocks(self):
        """Vor: Ticket ohne Zustand, Nachweis und Kostenzeile.

        Erwartung in DE und EN: jeder der vier Blöcke zeigt „unbekannt"
        statt leer zu bleiben.
        """
        for lang, word in (("de", "unbekannt"), ("en", "unknown")):
            with self.subTest(language=lang):
                self.set_language(lang)
                self.route_costs(self.cost_packages())
                self.open_work()
                detail = self.open_detail("AP-EMPTY")
                card = self.result_card(detail)
                for name in ("status", "changes", "criteria", "cost"):
                    text = self.block(card, name).inner_text().strip()
                    self.assertRegex(
                        text, r"(?i)\b" + word + r"\b",
                        "Der Block " + name + " zeigt bei fehlenden Daten "
                        "nicht '" + word + "': " + repr(text))
                self.page.keyboard.press("Escape")
                detail.wait_for(state="hidden", timeout=10000)
        self.assert_clean_page()


class EvidenceOutcomeTest(ResultsCardBrowserTest):
    """Die Nachweis-Aussage folgt dem Beleg, nicht nur dem Rohzustand.

    ``state=done`` allein darf keinen Erfolg behaupten: Fehlt ``test``,
    zeigt der Kriterienblock „nicht belegt". Ist ``test`` vorhanden und ein
    Kriterium nicht ``[x]``, nennt die Aussage den Nachweis und hält zugleich
    fest, dass die Kriterien nicht einzeln geprüft wurden (GH-493) - ohne
    ✗ und ohne die pauschale Meldung „nicht vollständig belegt".
    """

    def criteria_text(self, tid, lang="de"):
        self.set_language(lang)
        self.route_costs(self.cost_packages())
        self.open_work()
        detail = self.open_detail(tid, done=True)
        card = self.result_card(detail)
        return self.block(card, "criteria").inner_text()

    def test_done_without_test_is_not_claimed_as_evidenced(self):
        """Fall (a): done mit allen [x], aber leerem ``test``.

        Erwartung DE: „nicht belegt" und nie „Nachweis vorhanden".
        Erwartung EN: keine englische Erfolgsaussage.
        """
        text = self.criteria_text("AP-NOEV")
        self.assertIn("Nachweis:", text,
                      "Die Nachweis-Zeile fehlt im Kriterienblock")
        self.assertIn("nicht belegt", text,
                      "Fehlender test wird nicht als 'nicht belegt' gemeldet: "
                      + repr(text))
        self.assertNotIn("Nachweis vorhanden", text,
                         "Fehlender test wird fälschlich als Nachweis "
                         "behauptet: " + repr(text))
        self.assertNotIn("nicht vollständig belegt", text)
        self.assertNotRegex(text, r"[✗✘✕☒]")
        text_en = self.criteria_text("AP-NOEV", lang="en")
        self.assertIn("Evidence:", text_en)
        self.assertIn("not evidenced", text_en,
                      "Fehlender test wird in EN nicht als 'not evidenced' "
                      "gemeldet: " + repr(text_en))
        self.assertNotIn("Evidence available", text_en,
                         "Fehlender test wird in EN als Nachweis behauptet: "
                         + repr(text_en))
        self.assertNotIn("not fully evidenced", text_en)
        self.assertNotRegex(text_en, r"[✗✘✕☒]")
        self.assert_clean_page()

    def test_done_with_unchecked_criterion_is_evidenced_not_individually_checked(self):
        """Fall (b): done mit ``test``, aber [ ] und einfachem Bullet.

        Beide nicht abgehakten Formen sind bei erledigtem Paket
        ``unverified``. Erwartung DE: „Nachweis vorhanden – Kriterien nicht
        einzeln geprüft" mit den Labels „Nachgewiesen" und „Nicht einzeln
        geprüft", dem Quellenhinweis und nie „nicht vollständig belegt" oder
        ✗. Erwartung EN: „Evidence available – criteria not individually
        checked" mit „Proven"/„Not individually checked" und dem englischen
        Quellenhinweis; „Evidence available" steht dabei als Teil der
        Ergebnisaussage im Block.
        """
        text = self.criteria_text("AP-PART")
        self.assertIn("Nachweis:", text,
                      "Die Nachweis-Zeile fehlt im Kriterienblock")
        self.assertIn(
            "Nachweis vorhanden – Kriterien nicht einzeln geprüft", text,
            "Die Ergebnisaussage für ein erledigtes Paket mit unverified-"
            "Kriterium fehlt: " + repr(text))
        self.assertIn("Nachgewiesen", text,
                      "Das proven-Label fehlt: " + repr(text))
        self.assertIn("Nicht einzeln geprüft", text,
                      "Das unverified-Label fehlt: " + repr(text))
        self.assertIn(
            "Automatische Auswertung der Ticket-Checkboxen; "
            "keine Einzelprüfung je Kriterium.", text,
            "Der Quellenhinweis fehlt: " + repr(text))
        self.assertNotIn("nicht vollständig belegt", text,
                         "Bei erledigtem Paket erscheint die pauschale "
                         "Fehlermeldung: " + repr(text))
        self.assertNotRegex(
            text, r"[✗✘✕☒]",
            "Unverified-Kriterien erscheinen als Fehler: " + repr(text))
        text_en = self.criteria_text("AP-PART", lang="en")
        self.assertIn("Evidence:", text_en)
        self.assertIn(
            "Evidence available – criteria not individually checked", text_en,
            "Die englische Ergebnisaussage fehlt: " + repr(text_en))
        self.assertIn("Proven", text_en,
                      "Das proven-Label fehlt in EN: " + repr(text_en))
        self.assertIn("Not individually checked", text_en,
                      "Das unverified-Label fehlt in EN: " + repr(text_en))
        self.assertIn(
            "Automatic evaluation of the ticket checkboxes; "
            "no individual check per criterion.", text_en,
            "Der englische Quellenhinweis fehlt: " + repr(text_en))
        self.assertNotIn("not fully evidenced", text_en,
                         "Bei erledigtem Paket erscheint die pauschale "
                         "Fehlermeldung in EN: " + repr(text_en))
        self.assertNotRegex(
            text_en, r"[✗✘✕☒]",
            "Unverified-Kriterien erscheinen in EN als Fehler: "
            + repr(text_en))
        self.assert_clean_page()

    def test_done_with_test_and_all_criteria_checked_is_evidenced(self):
        """Positive Kontrolle: done, ``test`` gesetzt, alle Kriterien [x].

        Erwartung DE/EN: „Nachweis vorhanden" / „Evidence available" und
        keiner der beiden unvollständigen Aussagen.
        """
        text = self.criteria_text("AP-FULL")
        self.assertIn("Nachweis:", text)
        self.assertIn("Nachweis vorhanden", text,
                      "Vollständiger Nachweis wird nicht bescheinigt: "
                      + repr(text))
        self.assertIn("Nachgewiesen", text,
                      "Das proven-Label fehlt: " + repr(text))
        self.assertIn(
            "Automatische Auswertung der Ticket-Checkboxen; "
            "keine Einzelprüfung je Kriterium.", text,
            "Der Quellenhinweis fehlt: " + repr(text))
        self.assertNotIn("nicht belegt", text)
        self.assertNotIn("nicht vollständig belegt", text)
        self.assertNotIn("Kriterien nicht einzeln geprüft", text,
                         "Bei ausschließlich nachgewiesenen Kriterien "
                         "erscheint der unverified-Zusatz: " + repr(text))
        self.assertNotRegex(text, r"[✗✘✕☒]")
        text_en = self.criteria_text("AP-FULL", lang="en")
        self.assertIn("Evidence:", text_en)
        self.assertIn("Evidence available", text_en,
                      "Vollständiger Nachweis wird in EN nicht bescheinigt: "
                      + repr(text_en))
        self.assertNotIn("criteria not individually checked", text_en,
                         "Bei ausschließlich nachgewiesenen Kriterien "
                         "erscheint der unverified-Zusatz in EN: "
                         + repr(text_en))
        self.assertIn("Proven", text_en,
                      "Das proven-Label fehlt in EN: " + repr(text_en))
        self.assertIn(
            "Automatic evaluation of the ticket checkboxes; "
            "no individual check per criterion.", text_en,
            "Der englische Quellenhinweis fehlt: " + repr(text_en))
        self.assert_clean_page()


class ResultStateAndDraftTest(ResultsCardBrowserTest):
    """Blockierter Status, Sprachwechsel, Entwurf und schmales Layout."""

    def test_ready_ticket_without_run_shows_no_finished_agent_hint(self):
        """Vor: offenes/bereites Ticket ohne vorherigen Lauf (AP-READY).

        Erwartung in DE und EN: die Karte zeigt den Bereit-Status, aber
        weder den deutschen noch den englischen Hinweis, ein fertiger Agent
        bedeute noch keine Übernahme. AP-WAIT mit Nachweis zeigt den Hinweis
        weiterhin (bestehender Fall in ``test_status_is_plain_text...``).
        """
        german_hint = ("Ein fertiger Agent bedeutet noch nicht, dass die "
                       "Änderung übernommen ist.")
        english_hint = ("A finished agent does not yet mean that the change "
                        "has been applied.")
        cases = (
            ("de", r"(?i)bereit"),
            ("en", r"(?i)ready"),
        )
        for lang, ready_expected in cases:
            with self.subTest(language=lang):
                self.set_language(lang)
                self.open_work()
                detail = self.open_detail("AP-READY")
                card = self.result_card(detail)
                text = card.inner_text()

                self.assertRegex(
                    self.block(card, "status").inner_text(), ready_expected,
                    "Der Bereit-Status fehlt in " + lang)
                self.assertNotIn(
                    german_hint, text,
                    "Der Agenten-Hinweis erscheint auf einem nie gestarteten "
                    "Ticket in " + lang + ": " + repr(text))
                self.assertNotIn(
                    english_hint, text,
                    "Der englische Agenten-Hinweis erscheint auf einem nie "
                    "gestarteten Ticket in " + lang + ": " + repr(text))
                self.page.keyboard.press("Escape")
                detail.wait_for(state="hidden", timeout=10000)
        self.assert_clean_page()

    def test_blocked_ticket_is_never_presented_as_done_in_de_and_en(self):
        """Vor: blockiertes Ticket. Erwartung in DE und EN: die Karte ist
        sichtbar, der Status nennt den blockierten Zustand und enthält
        keinen erledigt-/done-Begriff; die Ergebnisaussage im
        Kriterienblock lautet „blockiert – nicht erledigt" bzw.
        „blocked – not completed".
        """
        cases = (("de", r"blockiert", r"(?i)erledigt|abgeschlossen|done|completed",
                  "blockiert – nicht erledigt"),
                 ("en", r"blocked", r"(?i)erledigt|abgeschlossen|done|completed",
                  "blocked – not completed"))
        for lang, expected, forbidden, outcome in cases:
            with self.subTest(language=lang):
                self.set_language(lang)
                self.open_work()
                detail = self.open_detail("AP-BLOCK")
                card = self.result_card(detail)
                self.assertTrue(card.is_visible(),
                                "Die Ergebniskarte ist in " + lang
                                + " nicht sichtbar")
                status = self.block(card, "status").inner_text()
                self.assertRegex(status, expected,
                                 "Der blockierte Status fehlt in " + lang)
                self.assertNotRegex(
                    status, forbidden,
                    "Ein blockiertes Ticket wird als erledigt dargestellt: "
                    + repr(status))
                criteria = self.block(card, "criteria").inner_text()
                self.assertIn(
                    outcome, criteria,
                    "Die blockierte Ergebnisaussage fehlt in " + lang
                    + ": " + repr(criteria))
                self.assertNotRegex(criteria, r"[✗✘✕☒]")
                self.page.keyboard.press("Escape")
                detail.wait_for(state="hidden", timeout=10000)
        self.assert_clean_page()

    def test_card_is_visible_in_both_languages(self):
        """Vor: in-progress-Ticket. Erwartung: die Karte und ihre vier
        Blöcke sind in DE und EN sichtbar; die Seitensprache folgt der Wahl.
        """
        for lang in ("de", "en"):
            with self.subTest(language=lang):
                self.set_language(lang)
                self.open_work()
                detail = self.open_detail("AP-PROG")
                card = self.result_card(detail)
                self.assertEqual(
                    lang, self.page.evaluate(
                        "() => document.documentElement.lang"))
                for name in ("status", "changes", "criteria", "cost"):
                    self.assertTrue(
                        self.block(card, name).is_visible(),
                        "Der Block " + name + " ist in " + lang
                        + " nicht sichtbar")
                self.page.keyboard.press("Escape")
                detail.wait_for(state="hidden", timeout=10000)
        self.assert_clean_page()

    def test_draft_apply_and_discard_use_result_files(self):
        """Vor: ``.vibe/results/AP-DONE.draft.md`` vorbereitet.

        Aktion: Detail öffnen, Entwurf prüfen und „Übernehmen" klicken;
        danach einen zweiten Entwurf anlegen und „Verwerfen" klicken.
        Erwartung: der erste Entwurf wird sichtbar, nach Übernehmen steht
        er in ``<ID>.md`` und in der Zusammenfassung; der zweite Entwurf
        verschwindet nach Verwerfen wieder. Es wird kein Agent gestartet.
        """
        self.set_language("de")
        first = "Zusammenfassung aus dem geprüften Entwurf.\n"
        draft = self.results / "AP-DONE.draft.md"
        final = self.results / "AP-DONE.md"
        draft.write_text(first, encoding="utf-8")

        self.open_work()
        detail = self.open_detail("AP-DONE", done=True)
        card = self.result_card(detail)
        # Der Entwurf-Knopf startet einen Agenten — seine Anwesenheit wird
        # geprüft, aber bewusst nicht geklickt.
        self.assertEqual(1, card.locator(
            "[data-nv-action='result-draft']").count())
        preview = card.locator("[data-nv-result-draft]").first
        preview.wait_for(state="visible", timeout=20000)
        self.assertIn("geprüften Entwurf", preview.inner_text())

        card.locator("[data-nv-action='result-apply']").first.click()
        self.wait_until(
            lambda: final.exists()
            and "geprüften Entwurf" in final.read_text(encoding="utf-8"),
            message="Der Entwurf wurde nicht nach <ID>.md übernommen")
        summary = card.locator("[data-nv-result-summary]").first
        self.wait_until(
            lambda: "geprüften Entwurf" in summary.inner_text(),
            message="Die übernommene Zusammenfassung fehlt in der Karte")

        # Zweiter Entwurf: sichtbar, aber „Verwerfen" lässt die Karte beim
        # übernommenen Text und entfernt die Entwurfsdatei wieder.
        second = "Zweiter Entwurf, der verworfen wird.\n"
        draft.write_text(second, encoding="utf-8")
        self.page.reload()
        # Die SPA muss nach dem Reload erst die Arbeitsansicht aufbauen;
        # sonst bleibt der Done-Toggle ungesehen und die Karte verborgen.
        self.open_work()
        detail = self.open_detail("AP-DONE", done=True)
        card = self.result_card(detail)
        preview = card.locator("[data-nv-result-draft]").first
        self.wait_until(
            lambda: "Zweiter Entwurf" in preview.inner_text(),
            message="Der zweite Entwurf wird nicht angezeigt")
        discard = card.locator("[data-nv-action='result-discard']").first
        self.assertEqual(1, card.locator(
            "[data-nv-action='result-discard']").count())
        discard.click()
        self.wait_until(
            lambda: not draft.exists(),
            message="Die Entwurfsdatei wurde nicht verworfen")
        self.assertNotIn(
            "Zweiter Entwurf",
            card.locator("[data-nv-result-summary]").first.inner_text(),
            "Der verworfene Entwurf steht nun in der Zusammenfassung")
        self.assertTrue(final.exists(),
                        "Verwerfen hat die übernommene Zusammenfassung entfernt")
        self.assert_clean_page()

    def test_card_does_not_overflow_at_390_by_844(self):
        """Vor: Viewport 390 × 844 px, langer PR-Link und DE/EN-Texte.

        Erwartung: Die Ergebniskarte bleibt innerhalb des Viewports und
        erzeugt kein horizontales Überlaufen des Dokuments.
        """
        for lang in ("de", "en"):
            with self.subTest(language=lang):
                self.set_language(lang)
                self.page.set_viewport_size({"width": 390, "height": 844})
                self.route_costs(self.cost_packages())
                self.open_work()
                detail = self.open_detail("AP-WAIT")
                card = self.result_card(detail)
                metrics = self.page.evaluate("""() => {
                  const node = document.querySelector('[data-nv-result-card]');
                  if (!node) return null;
                  const box = node.getBoundingClientRect();
                  return {
                    right: box.right,
                    inner: window.innerWidth,
                    scroll: document.documentElement.scrollWidth,
                    client: document.documentElement.clientWidth
                  };
                }""")
                self.assertIsNotNone(metrics,
                                     "Die Ergebniskarte ist nicht im DOM")
                self.assertLessEqual(
                    metrics["right"], metrics["inner"] + 1,
                    "Die Karte ragt über den Viewport hinaus: "
                    + repr(metrics))
                self.assertLessEqual(
                    metrics["scroll"], metrics["client"] + 1,
                    "Die Seite läuft horizontal über: " + repr(metrics))
                self.page.keyboard.press("Escape")
                detail.wait_for(state="hidden", timeout=10000)
        self.assert_clean_page()


class WebResultAcceptanceTest(ResultsCardBrowserTest):
    """Abnahme-Hinweis für Web-Projekte in der Ergebniskarte.

    Der Hinweis steht *innerhalb* der Karte ``[data-nv-result-card]`` am
    eigenen Hook ``[data-nv-result-acceptance]`` (kein fünfter
    ``data-nv-result-block``) und erscheint nur bei erfolgreichem Stand:
    Ticket ``done`` oder ``waiting-merge`` bzw. fertiger letzter Lauf.
    Die Klasse teilt den Fixture-Server und dessen einzigen Projektordner
    mit den übrigen Ergebniskarten-Tests; ``setUp``/``tearDown`` stellen
    daher project.env, package.json und server.js immer auf den
    generischen Ausgangszustand zurück.
    """

    WEB_SERVER_JS = (
        '"use strict";\n'
        'const requestedPort = process.env.PORT '
        '? Number(process.env.PORT) : 8080;\n'
        'const port = Number.isInteger(requestedPort) '
        '&& requestedPort >= 0 && requestedPort <= 65535 '
        '? requestedPort : 8080;\n'
    )

    def setUp(self):
        super().setUp()
        self.reset_generic_project()

    def tearDown(self):
        try:
            self.reset_generic_project()
        finally:
            super().tearDown()

    def reset_generic_project(self):
        env_path = self.project / ".vibe" / "project.env"
        env_path.parent.mkdir(parents=True, exist_ok=True)
        env_path.write_text("TYPE=generic\n", encoding="utf-8")
        for name in ("package.json", "server.js"):
            (self.project / name).unlink(missing_ok=True)

    def make_web_project(self):
        (self.project / ".vibe" / "project.env").write_text(
            "TYPE=web\n", encoding="utf-8")
        (self.project / "package.json").write_text(
            json.dumps({
                "name": PROJECT, "private": True,
                "scripts": {"start": "node server.js",
                            "test": "node --test"},
            }, indent=1) + "\n",
            encoding="utf-8")
        (self.project / "server.js").write_text(
            self.WEB_SERVER_JS, encoding="utf-8")

    def open_result_card(self, tid, done=False):
        """Detail mit geladener Ergebniskarte öffnen (DE, Kosten gestubbt)."""
        self.set_language("de")
        self.route_costs(self.cost_packages())
        self.open_work()
        detail = self.open_detail(tid, done=done)
        card = self.result_card(detail)
        # Die Karte rendert die Blöcke erst mit den Ergebnisdaten; die
        # Aktualisiert-Zeile im Statusblock belegt, dass sie geladen sind.
        self.wait_until(
            lambda: "Aktualisiert:" in card.inner_text(),
            message="Die Ergebnisdaten der Karte wurden nicht geladen")
        return card

    def assert_four_blocks(self, card):
        """Der Abnahme-Hinweis darf keinen fünften Ergebnis-Block bilden."""
        names = card.locator("[data-nv-result-block]").evaluate_all(
            "els => els.map(e => e.getAttribute('data-nv-result-block'))")
        self.assertEqual(
            {"status", "changes", "criteria", "cost"}, set(names),
            "Die vier festen Ergebnis-Blöcke sind verändert: " + repr(names))
        self.assertEqual(4, len(names),
                         "Es gibt mehr oder weniger als vier Ergebnis-Blöcke")

    def assert_acceptance_hidden(self, card):
        """Kein sichtbarer Abnahme-Hinweis (Hook fehlt oder ist verborgen)."""
        nodes = card.locator("[data-nv-result-acceptance]")
        if nodes.count():
            self.assertFalse(
                nodes.first.is_visible(),
                "Der Abnahme-Hinweis ist sichtbar, obwohl er verborgen "
                "sein muss: " + nodes.first.inner_text())
        starts = card.locator("[data-nv-result-start]")
        if starts.count():
            self.assertFalse(
                starts.first.is_visible(),
                "Der Startbefehl der Abnahme ist sichtbar, obwohl er "
                "verborgen sein muss")

    def acceptance(self, card):
        nodes = card.locator("[data-nv-result-acceptance]")
        self.assertEqual(
            1, nodes.count(),
            "In der Ergebniskarte fehlt der Abnahme-Hinweis "
            "[data-nv-result-acceptance]")
        nodes.first.wait_for(state="visible", timeout=20000)
        return nodes.first

    def stub_clipboard(self):
        """ ``navigator.clipboard.writeText`` aufzeichnen statt zu kopieren."""
        self.page.evaluate("""() => {
          window.__nvCopied = [];
          const stub = {
            writeText: async (text) => { window.__nvCopied.push(String(text)); },
            readText: async () => { throw new Error('lesen ist verboten'); }
          };
          Object.defineProperty(navigator, 'clipboard',
                                {configurable: true, value: stub});
        }""")

    def test_done_web_ticket_shows_copyable_acceptance_hint(self):
        """Vor: Web-Projekt mit package.json/server.js, erledigtes Ticket.

        Erwartung: Die Karte zeigt den Abnahme-Hinweis mit Überschrift
        „Abnahme“, kopierbarem ``npm start`` (Hook + Kopierknopf),
        ``npm test`` und der URL mit Port 8080; der Kopierknopf kopiert
        den Startbefehl und meldet „Befehl kopiert.“ per Toast. Die vier
        Ergebnis-Blöcke bleiben unverändert vier.
        """
        self.make_web_project()
        card = self.open_result_card("AP-DONE", done=True)

        hint = self.acceptance(card)
        text = hint.inner_text()
        self.assertIn("Abnahme", text,
                      "Die Überschrift 'Abnahme' fehlt: " + repr(text))

        start = card.locator("[data-nv-result-start]")
        self.assertEqual(1, start.count(),
                         "Der Hook [data-nv-result-start] fehlt")
        start.first.wait_for(state="visible", timeout=20000)
        self.assertIn("npm start", start.first.inner_text())

        test_node = card.locator("[data-nv-result-test]")
        self.assertEqual(1, test_node.count(),
                         "Der Hook [data-nv-result-test] fehlt")
        self.assertIn("npm test", test_node.first.inner_text())

        url = card.locator("[data-nv-result-url]")
        self.assertEqual(1, url.count(),
                         "Der Hook [data-nv-result-url] fehlt")
        url_text = url.first.inner_text()
        self.assertIn("8080", url_text)
        self.assertIn("http://127.0.0.1:8080", url_text)
        self.assert_four_blocks(card)

        copy_button = card.locator('[data-nv-result-copy="start"]')
        self.assertEqual(1, copy_button.count(),
                         "Der Kopierknopf [data-nv-result-copy='start'] fehlt")
        copy_button.first.wait_for(state="visible", timeout=20000)
        self.stub_clipboard()
        copy_button.first.click()
        self.wait_until(
            lambda: self.page.evaluate("() => window.__nvCopied || []")
            == ["npm start"],
            message="Der Kopierknopf hat nicht 'npm start' kopiert")
        toast_node = self.page.locator(
            ".nv-toast", has_text="Befehl kopiert.").first
        toast_node.wait_for(state="visible", timeout=20000)
        self.assertIn("Befehl kopiert.", toast_node.inner_text())
        self.assert_clean_page()

    def test_waiting_merge_web_ticket_shows_acceptance_hint(self):
        """Vor: Web-Projekt, Ticket wartet auf die Freigabe.
        Erwartung: Der Abnahme-Hinweis ist sichtbar (warte-Stand zählt als
        Erfolg für die fachliche Prüfung), mit Start, Test und URL."""
        self.make_web_project()
        card = self.open_result_card("AP-WAIT")

        hint = self.acceptance(card)
        self.assertIn("Abnahme", hint.inner_text())
        self.assertIn("npm start",
                      card.locator("[data-nv-result-start]").first
                      .inner_text())
        self.assertIn("npm test",
                      card.locator("[data-nv-result-test]").first
                      .inner_text())
        self.assertIn("http://127.0.0.1:8080",
                      card.locator("[data-nv-result-url]").first
                      .inner_text())
        self.assert_four_blocks(card)
        self.assert_clean_page()

    def test_done_generic_ticket_does_not_show_acceptance_hint(self):
        """Vor: generisches Projekt (kein TYPE=web, keine Web-Dateien),
        erledigtes Ticket. Erwartung: kein sichtbarer Abnahme-Hinweis und
        weiterhin genau die vier Ergebnis-Blöcke."""
        card = self.open_result_card("AP-DONE", done=True)

        self.assert_acceptance_hidden(card)
        self.assert_four_blocks(card)
        self.assert_clean_page()

    def test_in_progress_web_ticket_does_not_show_acceptance_hint(self):
        """Vor: Web-Projekt, Ticket noch in Arbeit (kein Erfolg).
        Erwartung: kein sichtbarer Abnahme-Hinweis — der Startbefehl wird
        erst nach erfolgreichem Stand gezeigt."""
        self.make_web_project()
        card = self.open_result_card("AP-PROG")

        self.assert_acceptance_hidden(card)
        self.assert_four_blocks(card)
        self.assert_clean_page()


if __name__ == "__main__":
    unittest.main()
