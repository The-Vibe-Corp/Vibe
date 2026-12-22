"""GH-297: browser acceptance of the guided transition cards.

The tests run on :class:`tests.browser.test_setup_ui.SetupUIBase`: temporary
VIBE/HOME, dedicated ports, fake opencode/npm binaries and a real vibe-web
process driven by Playwright chromium.  Guide, opencode and doctor responses
are served by ``page.route`` so that return states and polling are fully
deterministic; no real provider, model, clipboard or privileged command is
used.

Run: python3 -m unittest tests.browser.test_guides_ui -v
"""

import json
import unittest
from urllib.parse import parse_qs, urlparse

from tests.browser import test_setup_ui as setup_ui


class _GuidesUIBase(setup_ui.SetupUIBase):
    """Isolated instance from ``SetupUIBase`` without the inherited ON-1 cases."""

    test_00_fresh_install_redirects_to_setup_only_once = None
    test_new_project_enables_the_workpackage_option_on_finish = None
    test_language_switch_changes_visible_texts_and_keeps_progress = None
    test_no_horizontal_page_scroll_at_390px_in_de_and_en = None
    test_opencode_version_is_detected_without_access = None
    test_six_tabs_keyboard_navigation_and_visible_focus = None
    test_skipped_step_is_visible_and_survives_reload = None

    def setUp(self):
        super().setUp()
        # The real harness must also report ON-2 state D; the mocked opencode
        # endpoint then owns the state transitions under test.
        self.ready_marker.write_text("ready", encoding="utf-8")

    def guide_dom_state(self, guide_id):
        """State attribute of the mounted guide section, or None if absent.

        A finished or collapsed card may legitimately be unmounted, so the
        settled-state checks must not wait for an element that is gone.
        """
        return self.page.evaluate(
            """(id) => {
              const node = document.querySelector(
                'section[data-nv-guide="' + id + '"]');
              return node ? node.getAttribute('data-nv-guide-state') : null;
            }""", guide_id)

    def setup_panel(self):
        return self.page.locator("[role='tabpanel'][data-nv-setup-panel]")

    def visible_in_panel(self, selectors):
        """Selectors from ``selectors`` with at least one visible node."""
        panel = self.setup_panel()
        visible = []
        for selector in selectors:
            locator = panel.locator(selector)
            for index in range(locator.count()):
                if locator.nth(index).is_visible():
                    visible.append(selector)
                    break
        return visible

    def visible_big_guide_parts(self):
        """The full-size instruction bulk of a guide card.

        The title (and, for a finished card, its result/success line) may
        stay visible; the ordered steps, external action, check and
        continue-later controls are what make the card "large".
        """
        return self.visible_in_panel((
            "[data-nv-guide-step]",
            "[data-nv-guide-action]",
            "[data-nv-guide-check]",
            "[data-nv-guide-skip]",
        ))

    def waiting_banner_visible(self):
        return bool(self.visible_in_panel(("[data-nv-guide-waiting]",)))

    def guide_settled_done(self, guide_id):
        """Card is gone or collapsed to its result: no waiting banner, no
        full instructions and no remaining-error line."""
        return (self.guide_dom_state(guide_id) in (None, "done")
                and not self.visible_big_guide_parts()
                and not self.waiting_banner_visible()
                and not self.visible_in_panel(
                    ("[data-nv-guide-remaining]",)))


STAND = "2026-12-11"
PROVIDER_URL = "https://opencode.ai/zen/"
DOCS_URL = "https://docs.opencode.ai/zen"
ALLOWED_HOSTS = (
    "opencode.ai", "docs.opencode.ai", "git-scm.com", "www.python.org", "nodejs.org",
)
# "Später fortsetzen" puts the step into ON-1 "wartet auf externe Aktion";
# both stored states/actions are part of the setup card contract.
WAIT_ACTIONS = ("wait", "skip")
WAIT_STATES = ("waiting", "skipped")
STAND_LABELS = {"de": "Stand", "en": "As of"}

CARD_TEXT = {
    "de": {
        "provider": {
            "title": "Konto und API-Schlüssel",
            "why": "Dein Konto gehört dir, daher legt dein Anbieter es auf seiner Website an.",
            "duration": "etwa 5 Minuten",
            "steps": [
                {"title": "Anbieterseite öffnen",
                 "text": "Öffne die Anbieterseite in einem neuen Tab."},
                {"title": "Anmelden oder registrieren",
                 "text": "Melde dich an oder lege ein Konto an."},
                {"title": "Abrechnung hinterlegen",
                 "text": "Hinterlege bei Bedarf Abrechnungsangaben."},
                {"title": "API-Schlüssel erzeugen",
                 "text": 'Klicke auf "Create API key" (Schlüssel erzeugen) '
                         'und kopiere den Schlüssel.'},
                {"title": "Zurück zu Vibe", "text": "Wechsle zurück zu diesem Tab."},
                {"title": "Schlüssel einfügen", "text": "Füge den Schlüssel in das Feld ein."},
            ],
            "action": {"kind": "link", "label": "Anbieterseite öffnen", "url": PROVIDER_URL},
            "success": "Du siehst den neu erzeugten API-Schlüssel.",
            "return": {"label": "Ich bin fertig, jetzt prüfen"},
            "troubleshooting": [
                {"title": "Schlüssel wird abgelehnt", "text": "Prüfe Tippfehler und Leerzeichen."},
                {"title": "Abrechnung nötig", "text": "Hinterlege die Abrechnungsangaben."},
            ],
            "skip": {"label": "Später fortsetzen",
                     "text": "Der Schritt wartet auf externe Aktion."},
            "disclaimer": "Die Anbieterseite kann sich ändern.",
            "english_only_hint": "Die Seite ist möglicherweise nur auf Englisch verfügbar.",
            "links": [{"label": "OpenCode-Dokumentation", "url": DOCS_URL}],
        },
        "packages": {
            "title": "Systempakete installieren",
            "why": "Vibe hebt Rechte nie selbst aus der Weboberfläche an.",
            "duration": "etwa 5 Minuten",
            "steps": [
                {"title": "Terminal öffnen", "text": "Öffne ein Terminal auf deinem Rechner."},
                {"title": "Befehl kopieren", "text": "Kopiere den Befehl aus dieser Karte."},
                {"title": "Befehl ausführen",
                 "text": "Führe ihn im Terminal aus und gib dein Passwort ein."},
                {"title": "Zurückkehren", "text": "Wechsle zurück zu Vibe und prüfe erneut."},
            ],
            "action": {"kind": "command", "label": "Befehl kopieren"},
            "success": "Vibe erkennt das installierte Paket.",
            "return": {"label": "Erneut prüfen"},
            "troubleshooting": [
                {"title": "Paket fehlt weiterhin", "text": "Prüfe die Ausgabe des Terminals."},
            ],
            "skip": {"label": "Später fortsetzen",
                     "text": "Der Schritt wartet auf externe Aktion."},
            "disclaimer": "Die Anbieterseite kann sich ändern.",
            "english_only_hint": "Die Seite ist möglicherweise nur auf Englisch verfügbar.",
            "links": [],
        },
    },
    "en": {
        "provider": {
            "title": "Account and API key",
            "why": "The account belongs to you, so your provider creates it on its website.",
            "duration": "about 5 minutes",
            "steps": [
                {"title": "Open the provider page", "text": "Open the provider page in a new tab."},
                {"title": "Sign in or register", "text": "Sign in or create an account."},
                {"title": "Add billing details", "text": "Add billing details if required."},
                {"title": "Create and copy the API key",
                 "text": 'Click "Create API key" (Schlüssel erzeugen) and copy the key.'},
                {"title": "Return to Vibe", "text": "Switch back to this tab."},
                {"title": "Paste the key", "text": "Paste the key into the field."},
            ],
            "action": {"kind": "link", "label": "Open provider page", "url": PROVIDER_URL},
            "success": "You see the newly created API key.",
            "return": {"label": "I'm done, check now"},
            "troubleshooting": [
                {"title": "Key is rejected", "text": "Check for typos and spaces."},
                {"title": "Billing required", "text": "Add your billing details."},
            ],
            "skip": {"label": "Continue later",
                     "text": "The step is waiting for an external action."},
            "disclaimer": "The provider page may change.",
            "english_only_hint": "The page may only be available in English.",
            "links": [{"label": "OpenCode documentation", "url": DOCS_URL}],
        },
        "packages": {
            "title": "Install system packages",
            "why": "Vibe never raises privileges from the web interface itself.",
            "duration": "about 5 minutes",
            "steps": [
                {"title": "Open a terminal", "text": "Open a terminal on your machine."},
                {"title": "Copy the command", "text": "Copy the command from this card."},
                {"title": "Run the command",
                 "text": "Run it in the terminal and enter your password."},
                {"title": "Return", "text": "Switch back to Vibe and check again."},
            ],
            "action": {"kind": "command", "label": "Copy command"},
            "success": "Vibe detects the installed package.",
            "return": {"label": "Check again"},
            "troubleshooting": [
                {"title": "Package is still missing", "text": "Check the terminal output."},
            ],
            "skip": {"label": "Continue later",
                     "text": "The step is waiting for an external action."},
            "disclaimer": "The provider page may change.",
            "english_only_hint": "The page may only be available in English.",
            "links": [],
        },
    },
}

PACKAGE_COMMAND = "sudo apt install -y nodejs npm"
# B5: die Karte trägt je Befehl eine ``note`` (z. B. der Ohne-sudo-Hinweis);
# das Frontend muss sie sichtbar machen. Sentinel statt Backend-Wortlaut,
# damit der Browserfall nur das Rendern, nicht die Formulierung prüft.
PACKAGE_NOTE = "Bitte ohne sudo nutzerlokal installieren."
PRIVILEGE_NOTE_DE = (
    "Dieser Befehl braucht Administratorrechte. Gib im Terminal dein Passwort ein, "
    "wenn danach gefragt wird."
)
PRIVILEGE_NOTE_EN = (
    "This command needs administrator rights. Enter your password in the terminal "
    "when asked."
)


def provider_return_state(letter):
    if letter in ("E", "F"):
        return {"state": "done", "code": "provider_connected", "params": {}}
    if letter in ("A", "B", "X"):
        return {"state": "blocked", "code": "provider_harness_" + letter, "params": {}}
    return {"state": "open", "code": "provider_key_missing", "params": {}}


def packages_return_state(missing):
    if missing:
        return {"state": "open", "code": "packages_missing", "params": {"keys": ["npm"]}}
    return {"state": "done", "code": "packages_ok", "params": {}}


def card_payload(guide_id, lang, progress_state=None, return_state=None):
    """Build a contract-shaped card view from the deterministic mock texts."""
    text = CARD_TEXT[lang][guide_id]
    card = {
        "id": guide_id,
        "lang": lang,
        "platform": "linux-debian",
        "title": text["title"],
        "why": text["why"],
        "duration": text["duration"],
        "steps": [dict(step) for step in text["steps"]],
        "action": dict(text["action"]),
        "success": text["success"],
        "return": dict(text["return"]),
        "troubleshooting": [dict(item) for item in text["troubleshooting"]],
        "skip": dict(text["skip"]),
        "stand": STAND,
        "disclaimer": text["disclaimer"],
        "english_only_hint": text["english_only_hint"],
        "links": [dict(link) for link in text["links"]],
        "platform_info": {"label": "Linux (Debian)", "terminal": "Terminal"},
        "progress": {"state": progress_state, "updated": None},
        "return_state": return_state,
    }
    if guide_id == "packages":
        card["action"]["commands"] = [{
            "key": "npm",
            "packages": "nodejs npm",
            "command": PACKAGE_COMMAND,
            "container": False,
            "label": text["action"]["label"],
            "note": PACKAGE_NOTE,
        }]
        card["action"]["privilege_note"] = (
            PRIVILEGE_NOTE_DE if lang == "de" else PRIVILEGE_NOTE_EN
        )
    return card


def set_visibility(page, state):
    """Simulate a tab becoming hidden/visible and dispatch visibilitychange."""
    page.evaluate("""(state) => {
      Object.defineProperty(document, 'visibilityState', {
        configurable: true, get: () => state});
      Object.defineProperty(document, 'hidden', {
        configurable: true, get: () => state !== 'visible'});
      document.dispatchEvent(new Event('visibilitychange'));
    }""", state)


def block_clipboard_read(page):
    """Make any navigator.clipboard.readText call fail loudly and count it.

    Installed as an init script so the guard survives the setup navigation.
    """
    page.context.add_init_script("""(() => {
      window.__nvClipboardReads = 0;
      var base = navigator.clipboard || {};
      var stub = Object.create(base);
      Object.defineProperty(stub, 'readText', {
        configurable: true,
        value: function () {
          window.__nvClipboardReads += 1;
          throw new Error('navigator.clipboard.readText is forbidden in this test');
        }
      });
      Object.defineProperty(navigator, 'clipboard', {configurable: true, value: stub});
    })();""")


class GuideMocks:
    """Deterministic GET/POST responses for the guide check flow."""

    def __init__(self, page, lang="en", opencode_state="D", doctor_missing=True,
                 reject_key=False, progress_file=None, key_check_result=None,
                 key_check_outcome="ok"):
        self.page = page
        self.lang = lang
        self.opencode_state = opencode_state
        self.doctor_missing = doctor_missing
        self.reject_key = reject_key
        self.progress_file = progress_file
        # ``key_check_result`` ist der per GET sichtbare Prüfstand
        # (``None`` = kein Datensatz); ``key_check_outcome`` ist das
        # Ergebnis, auf das ein ``check_key``-POST den Stand überführt.
        self.key_check_outcome = key_check_outcome or "ok"
        self.key_check = None
        if key_check_result is not None:
            self.key_check = {
                "result": key_check_result, "reason": "",
                "name": "opencode", "provider": "opencode",
                "checked_at": "2026-12-11T00:00:00Z",
            }
        self.progress = {}
        self.return_overrides = {}
        self.checks = []
        self.guide_posts = []
        self.opencode_posts = []
        self._sync_cards()
        page.on("request", self._track_request)
        page.route("**/api/guides*", self._guides)
        page.route("**/api/setup/opencode*", self._opencode)
        page.route("**/api/doctor*", self._doctor)

    def _stored_state(self, guide_id):
        """Read real setup progress when the test delegates writes to the API."""
        if self.progress_file is not None and self.progress_file.exists():
            try:
                data = json.loads(self.progress_file.read_text(encoding="utf-8"))
                entry = (data.get("cards") or {}).get(guide_id) or {}
                if entry.get("state"):
                    return entry["state"]
            except (OSError, ValueError):
                pass
        return self.progress.get(guide_id)

    def _provider_return_state(self):
        result = (self.key_check or {}).get("result")
        if result == "rejected":
            # Mirror the real server contract (``vibe_guides.return_state``):
            # a rejected key blocks the card, it does not merely stay open.
            return {"state": "blocked", "code": "provider_key_rejected",
                    "params": {}}
        if result == "unchecked":
            return {"state": "open", "code": "provider_key_unchecked",
                    "params": {}}
        if result == "pending":
            return {"state": "open", "code": "provider_key_missing",
                    "params": {}}
        return provider_return_state(self.opencode_state)

    def _sync_cards(self):
        self.cards = {
            "provider": card_payload(
                "provider", self.lang,
                self._stored_state("provider"),
                self._provider_return_state()),
            "packages": card_payload(
                "packages", self.lang,
                self._stored_state("packages"),
                packages_return_state(self.doctor_missing)),
        }
        for guide_id, result in self.return_overrides.items():
            if guide_id in self.cards:
                self.cards[guide_id]["return_state"] = dict(result)

    def mark_done(self, guide_id):
        """Simulate the external condition being fixed for one card only."""
        code = ("provider_connected" if guide_id == "provider" else "packages_ok")
        self.return_overrides[guide_id] = {
            "state": "done", "code": code, "params": {}}
        self._sync_cards()

    def _track_request(self, request):
        if request.method != "GET":
            return
        path = urlparse(request.url).path.rstrip("/")
        if path.endswith("/api/guides") or path.endswith("/api/setup/opencode") \
                or path.endswith("/api/doctor"):
            self.checks.append(path)

    def _opencode_payload(self):
        check_result = (self.key_check or {}).get("result")
        if self.opencode_state == "D" and check_result == "rejected":
            state_code = "provider_key_rejected"
        elif self.opencode_state == "D" and check_result == "unchecked":
            state_code = "provider_key_unchecked"
        elif self.opencode_state == "D":
            state_code = "opencode_key_missing"
        else:
            state_code = "opencode_connected"
        connected = (
            self.opencode_state in ("E", "F") or check_result == "ok")
        providers = ([{"id": "opencode", "label": "OpenCode",
                       "connected": True, "oauth": False}]
                     if connected else [])
        return {
            "ok": True,
            "state": self.opencode_state,
            "state_code": state_code,
            "harness": {"selected": "opencode", "error": ""},
            "opencode": {"version": setup_ui.FAKE_VERSION, "message": "",
                         "assumed": False},
            "access": {
                "providers": providers,
                "connected": providers,
                "selected_key": (
                    {"name": "opencode", "provider": "opencode"}
                    if self.key_check else None),
                "check": dict(self.key_check) if self.key_check else None,
            },
            "model": {"id": ""},
            "models": [],
            "vault": {"available": True, "entries": []},
            "install": {"npm": True},
            "message": "API-Schlüssel fehlt" if self.opencode_state == "D" else "Verbunden",
        }

    def _guides(self, route, request):
        if request.method == "POST":
            try:
                body = json.loads(request.post_data or "{}")
            except ValueError:
                body = {}
            self.guide_posts.append(body)
            if self.progress_file is not None:
                # Let the real API persist the card in setup.json; the mocked
                # GET below reads it back after navigation and reload.
                route.fallback()
                return
            guide_id = body.get("guide")
            action = body.get("action")
            if guide_id in ("provider", "packages"):
                if action in ("skip", "wait"):
                    # set_card maps the UI actions to stored card states.
                    self.progress[guide_id] = (
                        "skipped" if action == "skip" else "waiting")
                elif action in ("resume", "reset"):
                    self.progress.pop(guide_id, None)
                else:
                    route.fulfill(status=400, content_type="application/json",
                                  body=json.dumps({"ok": False, "error": {
                                      "code": "unknown_action",
                                      "message": "Unbekannte Aktion"}},
                                      ensure_ascii=False))
                    return
                self._sync_cards()
            route.fulfill(status=200, content_type="application/json",
                          body=json.dumps({"ok": True, "progress": self.progress},
                                          ensure_ascii=False))
            return

        query = parse_qs(urlparse(request.url).query)
        lang = (query.get("lang") or [self.lang])[0] or self.lang
        self._sync_cards()
        guides = list(self.cards.values())
        wanted = (query.get("guide") or [""])[0]
        if wanted:
            guides = [card for card in guides if card["id"] == wanted]
        route.fulfill(status=200, content_type="application/json",
                      body=json.dumps({"ok": True, "lang": lang,
                                       "platform": "linux-debian",
                                       "guides": guides}, ensure_ascii=False))

    def _opencode(self, route, request):
        if request.method == "POST":
            try:
                body = json.loads(request.post_data or "{}")
            except ValueError:
                body = {}
            self.opencode_posts.append(body)
            action = body.get("action")
            if action in ("add_key", "save_key"):
                if self.reject_key:
                    route.fulfill(status=400, content_type="application/json",
                                  body=json.dumps({
                                      "ok": False,
                                      "error": {"code": "unknown_key",
                                                "message": "Der Schlüssel wurde abgelehnt."},
                                      "state": self._opencode_payload(),
                                  }, ensure_ascii=False))
                    return
                provider = str(body.get("provider") or "opencode")
                self.key_check = {
                    "result": "pending", "reason": "", "name": provider,
                    "provider": provider,
                    "checked_at": "2026-12-11T00:00:00Z",
                }
                self.opencode_state = "D"
                self._sync_cards()
            elif action == "select_key":
                name = str(body.get("name") or "opencode")
                self.key_check = {
                    "result": "pending", "reason": "", "name": name,
                    "provider": name,
                    "checked_at": "2026-12-11T00:00:00Z",
                }
                self.opencode_state = "D"
                self._sync_cards()
            elif action == "check_key":
                outcome = self.key_check_outcome
                previous = self.key_check or {}
                provider = str(body.get("provider")
                               or previous.get("provider") or "opencode")
                self.key_check = {
                    "result": outcome,
                    "reason": "" if outcome == "ok" else outcome,
                    "name": str(previous.get("name") or provider),
                    "provider": provider,
                    "checked_at": "2026-12-11T00:00:00Z",
                }
                self.opencode_state = "F" if outcome == "ok" else "D"
                self._sync_cards()
                message = {
                    "ok": "Der Schlüssel wurde geprüft und ist gültig.",
                    "rejected": "Der Schlüssel wurde abgelehnt.",
                    "unchecked": "Der Schlüssel konnte nicht geprüft werden.",
                }.get(outcome, "")
                route.fulfill(status=200, content_type="application/json",
                              body=json.dumps({
                                  "ok": True, "action": "check_key",
                                  "message": message, "refresh": True,
                                  "check": dict(self.key_check),
                              }, ensure_ascii=False))
                return
        route.fulfill(status=200, content_type="application/json",
                      body=json.dumps(self._opencode_payload(), ensure_ascii=False))

    def _doctor(self, route, request):
        hint = "" if not self.doctor_missing else (
            "npm fehlt weiterhin. Installiere nodejs und npm."
            if self.lang == "de" else "npm is still missing. Install nodejs and npm."
        )
        rows = [{
            "key": "npm",
            "group": "required",
            "label": "npm",
            "params": {},
            "ok": not self.doctor_missing,
            "hint": hint,
            "remediation": PACKAGE_COMMAND,
            "command": PACKAGE_COMMAND,
        }]
        route.fulfill(status=200, content_type="application/json",
                      body=json.dumps(rows, ensure_ascii=False))

    def set_language(self, lang):
        self.lang = lang
        self._sync_cards()

    def check_count(self):
        return len(self.checks)

    def save_key_posts(self):
        return [body for body in self.opencode_posts
                if body.get("action") in ("add_key", "save_key")]

    def check_key_posts(self):
        return [body for body in self.opencode_posts
                if body.get("action") == "check_key"]


class GuideCardTests(_GuidesUIBase):
    """Visible contract of the cards and the return/persistence behaviour."""

    def mocks(self, **kwargs):
        return GuideMocks(self.page, lang=kwargs.pop("lang", "en"), **kwargs)

    def open_provider_card(self, mocks):
        self.open_setup()
        self.select_step("opencode")
        toggle = self.page.locator("[data-nv-opencode-no-key]")
        toggle.wait_for(state="visible", timeout=20000)
        if toggle.get_attribute("aria-expanded") != "true":
            toggle.click()
        card = self.page.locator('section[data-nv-guide="provider"]')
        card.wait_for(state="visible", timeout=20000)
        return card

    def open_packages_card(self, mocks):
        self.open_setup()
        self.select_step("systemcheck")
        card = self.page.locator('section[data-nv-guide="packages"]')
        card.wait_for(state="visible", timeout=20000)
        return card

    def guide_state(self, card):
        return card.get_attribute("data-nv-guide-state")

    def wait_guide_state(self, card, states, timeout=15):
        if isinstance(states, str):
            states = (states,)
        self.wait_until(lambda: self.guide_state(card) in states, timeout=timeout,
                        message="Die Karte hat keinen der Zustände "
                                + repr(states) + ": " + repr(self.guide_state(card)))

    def test_provider_card_renders_all_contract_sections_in_de_and_en(self):
        """The provider card in ON-2 D shows why, ordered steps, action, success,
        return, troubleshooting, skip, stand and disclaimer in both languages."""
        for lang in ("de", "en"):
            with self.subTest(language=lang):
                self.post_language(lang)
                mocks = self.mocks(lang=lang, opencode_state="D")
                card = self.open_provider_card(mocks)
                text = CARD_TEXT[lang]["provider"]
                self.assertIn(self.guide_state(card),
                              ("open", "waiting", "blocked"),
                              "Die Karte ist in Zustand D nicht offen")

                self.assertIn(text["why"],
                              card.locator("[data-nv-guide-why]").inner_text())
                self.assertIn(text["duration"],
                              card.locator("[data-nv-guide-duration]").inner_text())
                self.assertIn(text["title"],
                              card.locator("[data-nv-guide-title]").inner_text() or text["title"])

                steps = card.locator("[data-nv-guide-step]")
                self.assertEqual(len(text["steps"]), steps.count(),
                                 "Die Anzahl der Schritte weicht vom Datenpaket ab")
                for index, step in enumerate(text["steps"]):
                    body = steps.nth(index).inner_text()
                    self.assertIn(step["title"], body)
                    self.assertIn(step["text"], body)

                action = card.locator("[data-nv-guide-action]")
                self.assertEqual(1, action.count(), "Die Aktion fehlt")
                self.assertEqual("a", action.first.evaluate("node => node.tagName.toLowerCase()"),
                                 "Die Aktion ist kein Link")
                self.assertIn(text["action"]["label"], action.first.inner_text())
                self.assertEqual("_blank", action.first.get_attribute("target"))
                rel = (action.first.get_attribute("rel") or "").lower().split()
                self.assertIn("noopener", rel)
                self.assertIn("noreferrer", rel)
                self.assertEqual(
                    "opencode.ai", urlparse(action.first.get_attribute("href")).hostname,
                    "Der Link führt nicht zu einer erlaubten Domain")
                self.assertIn(urlparse(action.first.get_attribute("href")).hostname,
                              ALLOWED_HOSTS)

                self.assertIn(text["success"],
                              card.locator("[data-nv-guide-success]").inner_text())
                check = card.locator("[data-nv-guide-check]")
                self.assertEqual(1, check.count(), "Der Prüf-Knopf fehlt")
                self.assertIn(text["return"]["label"], check.inner_text())
                self.assertEqual("button", check.first.evaluate(
                    "node => node.tagName.toLowerCase()"), "Die Rückkehr ist kein Knopf")

                trouble = card.locator("[data-nv-guide-trouble]")
                self.assertEqual(1, trouble.count(), "Die Fehlerhilfe fehlt")
                self.assertEqual("details", trouble.first.evaluate(
                    "node => node.tagName.toLowerCase()"), "Die Fehlerhilfe ist kein details")
                if trouble.first.get_attribute("open") is None:
                    summary = trouble.first.locator("summary")
                    self.assertEqual(1, summary.count(), "Die Fehlerhilfe hat kein summary")
                    summary.click()
                trouble_text = trouble.first.inner_text()
                for item in text["troubleshooting"]:
                    self.assertIn(item["title"], trouble_text)
                    self.assertIn(item["text"], trouble_text)

                skip = card.locator("[data-nv-guide-skip]")
                self.assertEqual(1, skip.count(), "Der Überspringen-Knopf fehlt")
                self.assertIn(text["skip"]["label"], skip.inner_text())
                self.assertIn(text["skip"]["text"], card.inner_text())

                stand = card.locator("[data-nv-guide-stand]").inner_text()
                self.assertIn(STAND_LABELS[lang], stand)
                self.assertRegex(stand, r"\d", "Das Stand-Datum fehlt: " + stand)
                self.assertIn(text["disclaimer"],
                              card.locator("[data-nv-guide-disclaimer]").inner_text())
                self.assertIn(text["english_only_hint"], card.inner_text())
                self.assert_no_page_errors()

    def test_returning_to_visible_tab_checks_and_finishes_card(self):
        """A visibilitychange back to visible triggers a check and turns the
        provider card done when the provider state has moved to E."""
        mocks = self.mocks(opencode_state="D")
        card = self.open_provider_card(mocks)
        self.assertNotEqual("done", self.guide_state(card))

        set_visibility(self.page, "hidden")
        self.assertEqual(
            "hidden", self.page.evaluate("() => document.visibilityState"),
            "Der versteckte Tab wurde nicht simuliert")
        mocks.opencode_state = "E"  # externally completed key creation
        mocks._sync_cards()
        before = mocks.check_count()
        set_visibility(self.page, "visible")

        self.wait_until(lambda: mocks.check_count() > before, timeout=6,
                        message="Die Rückkehr in den Tab löste keine Prüfung aus")

        # The card is only mounted in ON-2 D. A successful return either
        # collapses it to its result (state ``done``, no full instructions
        # or waiting banner) or unmounts it while the panel moves to E.
        def returned():
            if self.page.locator(
                    "[data-nv-opencode][data-nv-opencode-state='E']").count() == 0:
                return False
            return self.guide_settled_done("provider")

        self.wait_until(returned, timeout=15,
                        message="Die Karte zeigte nach der Rückkehr keinen "
                                "abgeschlossenen Zustand")
        self.assert_no_page_errors()

    def test_return_clears_remaining_error_immediately_when_card_is_done(self):
        """A failed check leaves a remaining error line; when the card's return
        state turns done while the tab is hidden, returning to visible must
        clear that line on the refresh, not only at the next five second poll."""
        mocks = self.mocks(opencode_state="D")
        card = self.open_provider_card(mocks)
        before = mocks.check_count()
        card.locator("[data-nv-guide-check]").click()
        self.wait_until(lambda: mocks.check_count() > before, timeout=6,
                        message="Die erste Prüfung wurde nicht ausgeführt")
        remaining = card.locator("[data-nv-guide-remaining]")
        self.wait_until(
            lambda: remaining.count() > 0 and remaining.first.is_visible(),
            timeout=10, message="Nach der gescheiterten Prüfung fehlt die Fehlerzeile")
        error_text = remaining.first.inner_text().lower()
        self.assertTrue("schlüssel" in error_text or "key" in error_text,
                        "Die Fehlerzeile nennt nicht den fehlenden Schlüssel: "
                        + repr(error_text))

        # Fix the external condition while hidden; polling is paused there.
        set_visibility(self.page, "hidden")
        mocks.mark_done("provider")
        before_refresh = mocks.check_count()
        set_visibility(self.page, "visible")

        # A 3 s deadline is shorter than the 5 s poll interval: only the
        # visibilitychange refresh can clear the line in time.
        self.wait_until(lambda: mocks.check_count() > before_refresh, timeout=3,
                        message="Die Rückkehr löste keine sofortige Aktualisierung aus")
        # Settled done: the remaining-error line is gone and the finished
        # card shows only its result (collapsed or unmounted), never the
        # full instructions again.
        self.wait_until(
            lambda: self.guide_settled_done("provider"),
            timeout=3,
            message="Die Fehlerzeile blieb nach dem Abschluss sichtbar")
        self.assert_no_page_errors()

    def test_check_with_missing_key_keeps_card_open_and_focuses_input(self):
        """Checking while the key is still missing must not complete the card;
        the key field gets the focus instead."""
        mocks = self.mocks(opencode_state="D")
        card = self.open_provider_card(mocks)
        before = mocks.check_count()
        card.locator("[data-nv-guide-check]").click()
        self.wait_until(lambda: mocks.check_count() > before, timeout=6,
                        message="Der Prüf-Knopf löste keine Prüfung aus")
        secret = self.page.locator("[data-nv-opencode-secret]")
        self.wait_until(
            lambda: secret.count() > 0 and secret.first.evaluate(
                "node => document.activeElement === node"),
            timeout=8, message="Das Schlüsselfeld wurde nicht fokussiert")
        self.assertNotEqual("done", self.guide_state(card),
                            "Die Karte wurde ohne Aktion als erledigt markiert")
        self.assertEqual([], mocks.save_key_posts(),
                         "Die Prüfung speicherte einen Schlüssel ohne Eingabe")
        self.assert_no_page_errors()

    def stored_card_state(self, guide_id):
        path = self.data_dir / "setup.json"
        if not path.exists():
            return None
        data = json.loads(path.read_text(encoding="utf-8"))
        return ((data.get("cards") or {}).get(guide_id) or {}).get("state")

    def test_skip_persists_across_reload_and_resume_reopens_card(self):
        """Skipping writes real setup progress, survives a reload and is undone
        by resume. While waiting, the card is collapsed to its waiting
        status (or unmounted): the full instructions must not stay large,
        but a resume control stays reachable in the panel."""
        mocks = self.mocks(opencode_state="D",
                           progress_file=self.data_dir / "setup.json")
        card = self.open_provider_card(mocks)
        card.locator("[data-nv-guide-skip]").click()
        self.wait_until(
            lambda: self.stored_card_state("provider") in WAIT_STATES,
            timeout=12, message="Der Wartezustand wurde nicht gespeichert")
        self.wait_until(
            lambda: not self.visible_big_guide_parts(),
            timeout=12,
            message="Die grosse Wartekarte blieb nach dem Ueberspringen "
                    "sichtbar: " + repr(self.visible_big_guide_parts()))
        self.assertTrue(any(body.get("guide") == "provider"
                            and body.get("action") in WAIT_ACTIONS
                            for body in mocks.guide_posts),
                        "Das Überspringen wurde nicht gespeichert")

        self.page.reload()
        self.open_setup()
        self.select_step("opencode")
        resume = self.page.locator("[data-nv-guide-resume]")
        # Simultaneous check once the waiting status is actually mounted:
        # resume reachable while the full instructions stay collapsed.
        self.wait_until(
            lambda: self.stored_card_state("provider") in WAIT_STATES
                    and resume.count() > 0 and resume.first.is_visible()
                    and not self.visible_big_guide_parts(),
            timeout=15,
            message="Nach dem Neuladen war die Karte wieder gross, der "
                    "Wartezustand verloren oder kein Fortsetzen sichtbar: "
                    + repr(self.visible_big_guide_parts()))
        resume.first.click()
        self.wait_until(
            lambda: bool(self.visible_big_guide_parts()),
            timeout=12,
            message="Das Fortsetzen öffnete die vollständige Karte nicht "
                    "wieder: " + repr(self.visible_big_guide_parts()))
        self.assertTrue(any(body.get("guide") == "provider"
                            and body.get("action") == "resume"
                            for body in mocks.guide_posts),
                        "Das Fortsetzen wurde nicht gespeichert")
        self.assertIsNone(self.stored_card_state("provider"),
                          "Der Server entfernte den Kartenfortschritt nicht")

        self.page.reload()
        card = self.open_provider_card(mocks)
        self.assertNotIn(self.guide_state(card), WAIT_STATES,
                         "Der übersprungene Zustand blieb nach resume erhalten")
        self.assert_no_page_errors()

    def toast_text(self):
        toasts = self.page.locator("#nv-toasts")
        if toasts.count() == 0:
            return ""
        return toasts.first.inner_text() or ""

    def test_continue_later_shows_toast_confirmation_in_de_and_en(self):
        """Clicking Continue later confirms visibly in both languages.

        Precondition: provider card open in state D. Action: click
        „Später fortsetzen“/„Continue later“. Expectation: a toast
        confirmation (in addition to the existing collapse into the
        waiting state) appears and the card collapses as before. Failure:
        the click only changes the internal state with no visible
        confirmation, as in the reported observation.
        """
        phrases = {
            "de": ("später fortsetzen", "später fortgesetzt", "wartet",
                   "pausiert", "zurückgestellt", "auf später", "gespeichert"),
            "en": ("continue later", "waiting", "paused", "postponed",
                   "saved for later"),
        }
        for language in ("de", "en"):
            with self.subTest(language=language):
                self.post_language(language)
                mocks = self.mocks(lang=language, opencode_state="D")
                card = self.open_provider_card(mocks)
                card.locator("[data-nv-guide-skip]").click()
                self.wait_until(
                    lambda: any(phrase in self.toast_text().lower()
                                for phrase in phrases[language]),
                    timeout=12,
                    message="Kein Toast als Bestätigung für Continue later "
                            "in " + language + ": " + repr(self.toast_text()))
                self.wait_until(
                    lambda: not self.visible_big_guide_parts(),
                    timeout=12,
                    message="Die Karte klappte nach Continue later nicht ein")
                self.assert_no_page_errors()

    def test_continue_later_during_running_check_is_not_lost(self):
        """A Continue-later click during a running check must not vanish.

        Precondition: provider card open against the real (isolated)
        server; the fake ``opencode auth list`` is delayed by five
        seconds, so a manual check stays in flight. Action: start the
        check, then click „Später fortsetzen“ while it runs. Expectation:
        visible feedback (toast) or the click is processed afterwards –
        the card reaches the waiting state instead of the click being
        silently dropped by the busy guard. Failure: neither a toast nor
        the waiting state appears within the timeout.
        """
        self.post_language("de")
        card = self.open_provider_card(None)
        self.addCleanup(
            lambda: self.auth_delay_marker.unlink(missing_ok=True))
        self.auth_delay_marker.write_text("5", encoding="utf-8")
        card.locator("[data-nv-guide-check]").click()
        self.page.wait_for_timeout(400)
        skip = self.page.locator(
            'section[data-nv-guide="provider"] [data-nv-guide-skip]')
        self.assertGreaterEqual(skip.count(), 1,
                                "Der Später-fortsetzen-Knopf ist nicht da")
        skip.first.click()

        later_words = ("später", "wartet", "pausiert", "zurückgestellt",
                       "gespeichert")

        def feedback_or_processed():
            toast = self.toast_text().lower()
            if any(word in toast for word in later_words):
                return True
            try:
                return self.stored_card_state("provider") in WAIT_STATES
            except Exception:  # noqa: BLE001 - file may not exist yet
                return False

        self.wait_until(
            feedback_or_processed,
            timeout=25,
            message="Der Klick auf Später fortsetzen ging während der "
                    "laufenden Prüfung still verloren: toast="
                    + repr(self.toast_text())
                    + " stored=" + repr(self.stored_card_state("provider")))
        self.auth_delay_marker.unlink(missing_ok=True)
        self.assert_no_page_errors()

    def test_done_after_waiting_shows_no_waiting_banner_or_instructions(self):
        """A card parked with Continue later must follow the step status:
        once the external action is done (provider connected), neither the
        waiting banner nor the full instructions stay visible -- only the
        result of the finished step may remain."""
        mocks = self.mocks(opencode_state="D",
                           progress_file=self.data_dir / "setup.json")
        card = self.open_provider_card(mocks)
        card.locator("[data-nv-guide-skip]").click()
        self.wait_until(
            lambda: self.stored_card_state("provider") in WAIT_STATES,
            timeout=12,
            message="Die Karte wurde nicht in den Wartezustand versetzt")

        # The key was saved outside this tab; the return state turns done.
        mocks.opencode_state = "E"
        mocks._sync_cards()
        set_visibility(self.page, "hidden")
        set_visibility(self.page, "visible")
        self.wait_until(
            lambda: self.guide_settled_done("provider"),
            timeout=15,
            message="Nach erledigtem Schritt blieben Wartekarte oder "
                    "Anleitung sichtbar: state="
                    + repr(self.guide_dom_state("provider"))
                    + " big=" + repr(self.visible_big_guide_parts())
                    + " waiting=" + repr(self.waiting_banner_visible()))
        panel_text = self.setup_panel().inner_text() or ""
        self.assertNotIn("Waiting for an action outside Vibe.", panel_text)
        self.assertNotIn("Wartet auf eine Aktion außerhalb von Vibe.",
                         panel_text)
        self.assert_no_page_errors()

    def test_polling_pauses_while_hidden_and_resumes_when_visible(self):
        """While the tab is hidden no check request is sent; becoming visible
        starts the five second polling again."""
        mocks = self.mocks(opencode_state="D")
        card = self.open_provider_card(mocks)
        set_visibility(self.page, "hidden")
        self.page.wait_for_timeout(300)
        before = mocks.check_count()
        self.page.wait_for_timeout(6500)
        self.assertEqual(before, mocks.check_count(),
                         "Es wurde eine Prüfung an einen versteckten Tab gesendet")

        set_visibility(self.page, "visible")
        self.wait_until(lambda: mocks.check_count() > before, timeout=10,
                        message="Das Polling lief nach der Rückkehr nicht wieder an")
        self.assertNotEqual("done", self.guide_state(card),
                            "Ein erfolgloser Poll schloss die Karte")
        self.assert_no_page_errors()

    def test_rejected_key_shows_error_and_leaves_card_open(self):
        """A rejected key surfaces an error; the card stays open and no key is
        accepted, even when clipboard reads are forbidden."""
        mocks = self.mocks(opencode_state="D", reject_key=True)
        block_clipboard_read(self.page)
        card = self.open_provider_card(mocks)
        secret = self.page.locator("[data-nv-opencode-secret]")
        secret.wait_for(state="visible", timeout=15000)
        secret.fill("sk-invalid-test-key")
        save = self.page.locator("[data-nv-opencode-save-key]")
        save.first.click()

        panel = self.page.locator("[role='tabpanel'][data-nv-setup-panel]")
        needles = ("abgelehnt", "rejected", "unbekannt", "unknown", "ungültig",
                   "invalid", "fehlgeschlagen", "failed")
        self.wait_until(
            lambda: any(word in (panel.inner_text() or "").lower()
                        for word in needles),
            timeout=12, message="Die Ablehnung des Schlüssels wurde nicht angezeigt")
        self.assertTrue(card.is_visible(), "Die Karte wurde nach dem Fehler ausgeblendet")
        self.assertNotEqual("done", self.guide_state(card),
                            "Ein abgelehnter Schlüssel schloss die Karte")
        self.assertEqual("D", mocks.opencode_state,
                         "Der abgelehnte Schlüssel wurde doch übernommen")
        self.assertEqual(
            [], mocks.check_key_posts(),
            "Eine automatische Prüfung lief trotz fehlgeschlagenem Speichern")
        self.assertEqual(0, self.page.evaluate("() => window.__nvClipboardReads"),
                         "Die Oberfläche las die Zwischenablage")
        self.assert_no_page_errors()

    def test_pending_key_check_on_render_runs_once_and_finishes_card(self):
        """Rendering a ``pending`` key check triggers exactly one automatic
        ``check_key`` POST (with consent); an ``ok`` outcome shows the
        connected badge and finishes the provider card in DE and EN."""
        for lang, badge in (("de", "Verbunden"), ("en", "Connected")):
            with self.subTest(language=lang):
                self.post_language(lang)
                mocks = self.mocks(
                    lang=lang, opencode_state="D",
                    key_check_result="pending", key_check_outcome="ok")
                card = self.open_provider_card(mocks)
                self.wait_until(
                    lambda: len(mocks.check_key_posts()) >= 1, timeout=15,
                    message="pending löste beim Rendern kein check_key aus")
                self.assertIs(
                    True, mocks.check_key_posts()[0].get("consent"),
                    "check_key ohne consent: true: "
                    + repr(mocks.check_key_posts()))
                self.wait_guide_state(card, "done", timeout=20)
                panel = self.page.locator(
                    "[role='tabpanel'][data-nv-setup-panel]")
                self.wait_until(
                    lambda: badge in (panel.inner_text() or ""), timeout=15,
                    message="Die Verbunden-Badge fehlt nach ok in " + lang)
                if lang == "de":
                    # Longer than one poll interval: no looping re-check.
                    self.page.wait_for_timeout(6500)
                    self.assertEqual(
                        1, len(mocks.check_key_posts()),
                        "Die Pending-Prüfung lief nicht genau einmal: "
                        + repr(mocks.check_key_posts()))
                else:
                    self.assertEqual(1, len(mocks.check_key_posts()))
                self.assert_no_page_errors()

    def test_key_check_rejected_and_unchecked_render_without_connected(self):
        """A GET-rendered ``rejected`` check warns (role=alert) and an
        ``unchecked`` check shows Not checked; neither shows Connected nor
        finishes the provider card, and neither triggers a check POST."""
        scenarios = (
            ("de", "rejected", "Verbunden"),
            ("en", "unchecked", "Connected"),
        )
        for lang, result, badge in scenarios:
            with self.subTest(language=lang, result=result):
                self.post_language(lang)
                mocks = self.mocks(
                    lang=lang, opencode_state="D", key_check_result=result)
                card = self.open_provider_card(mocks)
                panel = self.page.locator(
                    "[role='tabpanel'][data-nv-setup-panel]")

                def visible_alerts():
                    texts = []
                    for node in panel.locator("[role='alert']").all():
                        if node.is_visible():
                            text = (node.inner_text() or "").strip()
                            if text:
                                texts.append(text)
                    return texts

                if result == "rejected":
                    self.wait_until(
                        lambda: bool(visible_alerts()), timeout=15,
                        message="rejected rendert keine Warnung (role=alert)")
                else:
                    self.wait_until(
                        lambda: "not checked" in (
                            panel.inner_text() or "").lower(),
                        timeout=15,
                        message="unchecked rendert keinen Not-checked-Status")
                self.assertNotIn(
                    badge, panel.inner_text() or "",
                    "Ein " + result + "-Schlüssel zeigt " + badge)
                self.assertNotEqual(
                    "done", self.guide_state(card),
                    "Ein " + result + "-Schlüssel schloss die Karte")
                self.assertEqual(
                    [], mocks.check_key_posts(),
                    "Ein " + result + "-Stand löste ein check_key aus")
                self.assert_no_page_errors()

    def test_packages_card_keeps_remaining_error_after_recheck(self):
        """Rechecking a still missing package shows the remaining error instead
        of marking the packages card done."""
        self.post_language("de")
        mocks = self.mocks(lang="de", opencode_state="D", doctor_missing=True)
        card = self.open_packages_card(mocks)
        check = card.locator("[data-nv-guide-check]")
        self.assertIn("Erneut prüfen", check.inner_text())
        before = mocks.check_count()
        check.click()
        self.wait_until(lambda: mocks.check_count() > before, timeout=6,
                        message="Erneut prüfen löste keine Prüfung aus")
        remaining = card.locator("[data-nv-guide-remaining]")
        self.wait_until(lambda: remaining.count() > 0 and remaining.first.is_visible(),
                        timeout=12,
                        message="Der verbleibende Fehler wurde nicht angezeigt")
        self.assertIn("npm", (remaining.first.inner_text() or "").lower())
        # B5: der Hinweistext je Befehl (``record.note``) wird in der Karte
        # sichtbar gemacht, nicht nur vom Backend geliefert.
        self.assertIn(PACKAGE_NOTE, card.inner_text(),
                      "Der Befehlshinweis fehlt in der Paketkarte")
        self.assertNotEqual("done", self.guide_state(card),
                            "Ein fehlendes Paket schloss die Karte")
        self.assert_no_page_errors()

    def test_tab_switch_without_action_keeps_card_open(self):
        """Switching panels and back never counts as completing the card."""
        mocks = self.mocks(opencode_state="D")
        card = self.open_provider_card(mocks)
        before = mocks.save_key_posts()
        set_visibility(self.page, "hidden")
        set_visibility(self.page, "visible")
        self.select_step("systemcheck")
        self.select_step("opencode")
        card = self.page.locator('section[data-nv-guide="provider"]')
        card.wait_for(state="visible", timeout=15000)
        self.assertNotEqual("done", self.guide_state(card),
                            "Ein reiner Tab-Wechsel schloss die Karte")
        self.assertEqual(before, mocks.save_key_posts(),
                         "Ein Tab-Wechsel speicherte einen Schlüssel")
        self.assert_no_page_errors()


class GuideLayoutAndKeyboardTests(_GuidesUIBase):
    """Responsive layout, keyboard operation and clipboard safety."""

    def open_card(self, lang):
        self.post_language(lang)
        mocks = GuideMocks(self.page, lang=lang, opencode_state="D")
        self.open_setup()
        self.select_step("opencode")
        toggle = self.page.locator("[data-nv-opencode-no-key]")
        toggle.wait_for(state="visible", timeout=20000)
        if toggle.get_attribute("aria-expanded") != "true":
            toggle.click()
        card = self.page.locator('section[data-nv-guide="provider"]')
        card.wait_for(state="visible", timeout=20000)
        return mocks, card

    def test_no_horizontal_overflow_and_wrapped_controls_at_390px(self):
        """At 390 x 844 DE and EN cards stay inside the viewport and their
        buttons wrap instead of overflowing."""
        self.page.set_viewport_size({"width": 390, "height": 844})
        for lang in ("de", "en"):
            with self.subTest(language=lang):
                mocks, card = self.open_card(lang)
                self.page.wait_for_timeout(250)
                metrics = self.page.evaluate("""() => {
                  var controls = Array.from(document.querySelectorAll(
                    'section[data-nv-guide="provider"] button,'
                    + ' section[data-nv-guide="provider"] a'));
                  return {
                    docScroll: document.documentElement.scrollWidth,
                    docClient: document.documentElement.clientWidth,
                    bodyScroll: document.body.scrollWidth,
                    inner: window.innerWidth,
                    controls: controls.map(function (node) {
                      var box = node.getBoundingClientRect();
                      return {left: box.left, right: box.right,
                              width: box.width, height: box.height};
                    })
                  };
                }""")
                self.assertEqual(390, metrics["inner"])
                self.assertLessEqual(metrics["docScroll"], metrics["docClient"] + 1,
                                     "Die Seite scrollt horizontal in " + lang)
                self.assertLessEqual(metrics["bodyScroll"], metrics["inner"] + 1,
                                     "Der Seiteninhalt ragt hinaus in " + lang)
                self.assertTrue(metrics["controls"], "Die Karte hat keine Bedienelemente")
                for control in metrics["controls"]:
                    self.assertGreater(control["width"], 0)
                    self.assertGreater(control["height"], 0)
                    self.assertGreaterEqual(control["left"], -1,
                                            "Ein Knopf ragt links hinaus in " + lang)
                    self.assertLessEqual(control["right"], metrics["inner"] + 1,
                                         "Ein Knopf ragt rechts hinaus in " + lang)
                self.assert_no_page_errors()

    def test_card_controls_are_reachable_by_tab_and_check_by_enter(self):
        """Tab reaches the card's action and check controls; Enter on the check
        button performs a check."""
        mocks, card = self.open_card("de")
        first = card.locator("a, button, summary, input, [tabindex]").first
        first.focus()

        def active_guide_attrs():
            return self.page.evaluate("""() => {
              var node = document.activeElement || {};
              var attrs = {};
              Array.prototype.forEach.call(node.attributes || [], function (attr) {
                if (attr.name.indexOf('data-nv-guide') === 0) {
                  attrs[attr.name] = attr.value;
                }
              });
              return {tag: (node.tagName || '').toLowerCase(), attrs: attrs};
            }""")

        focused = [active_guide_attrs()]  # the first focusable is part of the card
        for _ in range(18):
            self.page.keyboard.press("Tab")
            focused.append(active_guide_attrs())
        attributes = set()
        for info in focused:
            attributes.update(info["attrs"])
        self.assertIn("data-nv-guide-check", attributes,
                      "Der Prüf-Knopf ist per Tab nicht erreichbar")
        self.assertIn("data-nv-guide-action", attributes,
                      "Die Aktion ist per Tab nicht erreichbar")
        self.assertIn("data-nv-guide-skip", attributes,
                      "Der Überspringen-Knopf ist per Tab nicht erreichbar")

        check = card.locator("[data-nv-guide-check]")
        check.focus()
        before = mocks.check_count()
        self.page.keyboard.press("Enter")
        self.wait_until(lambda: mocks.check_count() > before, timeout=6,
                        message="Enter aktivierte den Prüf-Knopf nicht")
        self.assert_no_page_errors()

    def test_flow_never_reads_clipboard_or_saves_a_key_without_input(self):
        """With readText throwing, the card flow still works, never reads the
        clipboard and never saves a key without explicit input."""
        block_clipboard_read(self.page)
        mocks, card = self.open_card("de")
        before = mocks.check_count()
        card.locator("[data-nv-guide-check]").click()
        self.wait_until(lambda: mocks.check_count() > before, timeout=6,
                        message="Die Prüfung funktionierte ohne Zwischenablage nicht")
        secret = self.page.locator("[data-nv-opencode-secret]")
        self.assertEqual("", secret.input_value(),
                         "Das Schlüsselfeld wurde automatisch gefüllt")
        self.assertEqual([], mocks.save_key_posts(),
                         "Ohne Eingabe wurde ein Schlüssel gespeichert")

        mocks.opencode_state = "E"
        mocks._sync_cards()
        set_visibility(self.page, "hidden")
        set_visibility(self.page, "visible")
        self.wait_until(
            lambda: self.guide_settled_done("provider"),
            timeout=15, message="Die Rückkehr funktionierte ohne Zwischenablage nicht")
        self.assertEqual(0, self.page.evaluate("() => window.__nvClipboardReads"),
                         "navigator.clipboard.readText wurde aufgerufen")
        self.assert_no_page_errors()


if __name__ == "__main__":
    unittest.main()
