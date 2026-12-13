"""GH-291 (ON-3): Browserabnahme der Assistenten-Schritte
``Systemcheck`` und ``Sicherheit (Sandbox)``.

Der Test nutzt dieselbe isolierte vibe-web-Instanz wie ``test_setup_ui``
(temporaeres VIBE/HOME, Attrappen-opencode, eigener Port). Die neuen
Endpunkte werden ausschliesslich ueber ``page.route`` bedient: es gibt
keinen Netzwerkzugriff, keine echten Modelle und kein echtes
Sandbox-Schalten.

Die Attrappen definieren die API-Form, die die Oberfläche konsumieren muss.
Sie enthalten bewusst mehrere alias-Felder (``command``/``remediation``,
``bwrap``/``sandbox_available``), damit die Tests den Vertrag und nicht eine
bestimmte Feldwahl der Implementierung pruefen.

Aufruf: python3 -m unittest tests.browser.test_setup_security_ui -v
"""

import json
import re
import time
import unittest

from tests.browser import test_setup_ui as setup_ui


class _GH291SetupBase(setup_ui.SetupUIBase):
    """Isolierte Instanz wie ``SetupUIBase``, aber ohne die geerbten ON-1/ON-2-
    Fälle: dieses Modul enthält ausschließlich die neuen ON-3-Prüfungen."""

    test_00_fresh_install_redirects_to_setup_only_once = None
    test_new_project_enables_the_workpackage_option_on_finish = None
    test_language_switch_changes_visible_texts_and_keeps_progress = None
    test_no_horizontal_page_scroll_at_390px_in_de_and_en = None
    test_opencode_version_is_detected_and_run_stays_disabled_without_access = None
    test_five_tabs_keyboard_navigation_and_visible_focus = None
    test_skipped_step_is_visible_and_survives_reload = None

ACK_TIME = "2026-12-11T10:11:12Z"

HEADINGS = ("Pflicht", "Optional", "Required")


# ---------------------------------------------------------------------------
# Attrappen und dome naive Helfer
# ---------------------------------------------------------------------------

def doctor_row(key, label, ok, group, command="", hint=""):
    """Eine Doctor-Zeile mit stabilem Schluessel und stabiler Gruppe."""
    text = command or hint
    return {
        "key": key,
        "group": group,
        "label": label,
        "params": {},
        "ok": bool(ok),
        "hint": hint or text,
        "remediation": text,
        "command": text,
        "fix": text,
    }


def mock_doctor(page, payloads):
    """Fängt``/api/doctor`` ab; wiederholte Aufrufe liefern naechste Antwort."""
    calls = []
    sequence = list(payloads)

    def handler(route, request):
        calls.append({"method": request.method, "url": request.url})
        index = min(len(calls) - 1, len(sequence) - 1)
        route.fulfill(status=200, content_type="application/json",
                      body=json.dumps(sequence[index], ensure_ascii=False))

    page.route("**/api/doctor*", handler)
    return calls


def security_payload(platform="linux", bwrap=True, distro="fedora",
                     projects=None, selected="alpha", acknowledged=None,
                     wsl=False, package_command="sudo dnf install -y bubblewrap"):
    """Attrappen-Antwort fuer ``GET /api/setup/security``.

    Die verschachtelte Form (``platform``/``consent``/``projects[].sandbox``)
    entspricht dem API-Vertrag der Unit-Tests; flache Aliasfelder bleiben
    erhalten, damit die Oberfläche nicht auf eine bestimmte Lesart festgelegt
    wird.
    """
    state = {
        "linux": "linux_bwrap" if bwrap else "linux_no_bwrap",
        "windows": "windows_wsl" if wsl else "windows_no_wsl",
        "darwin": "macos",
        "macos": "macos",
    }.get(platform, "other")
    system = {
        "linux": "Linux", "windows": "Windows",
        "darwin": "Darwin", "macos": "Darwin",
    }.get(platform, platform)
    available = state == "linux_bwrap"

    shaped_projects = []
    for project in projects or []:
        sandbox = project.get("sandbox")
        if not isinstance(sandbox, dict):
            value = sandbox or project.get("state") or "off"
            sandbox = {"state": value, "enabled": value == "on"}
        shaped_projects.append({
            "name": project.get("name", ""),
            "path": project.get("path", ""),
            "sandbox": sandbox,
        })

    consent = {"given": acknowledged is not None, "at": acknowledged}
    return {
        "ok": True,
        "platform": {
            "system": system,
            "wsl": bool(wsl),
            "available": available,
            "bwrap": bool(bwrap),
            "state": state,
            "os": platform,
            "distro": distro,
            "command": package_command,
            "remediation": package_command,
        },
        "platform_state": state,
        "os": platform,
        "bwrap": bool(bwrap),
        "sandbox_available": available,
        "wsl": bool(wsl),
        "distro": distro,
        "consent": consent,
        "acknowledged_at": acknowledged,
        "projects": shaped_projects,
        "selected": selected,
        "package_command": package_command,
        "command": package_command,
        "remediation": package_command,
    }


def mock_security(page, initial):
    """Fängt GET/POST ``/api/setup/security`` ab und merkt sich Acknowledge."""
    posts = []
    current = dict(initial)

    def handler(route, request):
        if request.method == "POST":
            try:
                body = json.loads(request.post_data or "{}")
            except ValueError:
                body = {}
            posts.append(body)
            action = body.get("action")
            if action == "acknowledge":
                current["consent"] = {"given": True, "at": ACK_TIME}
                current["acknowledged_at"] = ACK_TIME
            elif action == "revoke":
                current["consent"] = {"given": False, "at": None}
                current["acknowledged_at"] = None
            route.fulfill(status=200, content_type="application/json",
                          body=json.dumps({
                              "ok": True,
                              "action": action,
                              "consent": current["consent"],
                              "acknowledged_at": current["acknowledged_at"],
                              "state": current,
                          }, ensure_ascii=False))
            return
        route.fulfill(status=200, content_type="application/json",
                      body=json.dumps(current, ensure_ascii=False))

    page.route("**/api/setup/security*", handler)
    return posts


def mock_sandbox(page):
    """Fängt ``POST /api/sandbox`` ab; es wird nichts wirklich geschaltet."""
    posts = []

    def handler(route, request):
        try:
            body = json.loads(request.post_data or "{}")
        except ValueError:
            body = {}
        posts.append(body)
        route.fulfill(status=200, content_type="application/json",
                      body=json.dumps({
                          "ok": True,
                          "message": "vom Test beantwortet",
                          "sandbox": {"state": "on" if body.get("action") == "on" else "off"},
                      }, ensure_ascii=False))

    page.route("**/api/sandbox*", handler)
    return posts


def find_visible(page, *selectors, timeout=10):
    """Erstes sichtbares Element aus einer Liste von Kandidaten."""
    deadline = time.time() + timeout
    while time.time() < deadline:
        for selector in selectors:
            locator = page.locator(selector)
            for index in range(min(locator.count(), 5)):
                node = locator.nth(index)
                try:
                    if node.is_visible():
                        return node
                except Exception:  # noqa: BLE001 - Locator kann veraltet sein
                    pass
        page.wait_for_timeout(100)
    raise AssertionError("Keines dieser Elemente ist sichtbar: " + ", ".join(selectors))


def code_headings(panel):
    """Ordnet jedem <code> die naechste vorangehende Gruppenueberschrift zu.

    Die NAhe wird DOM-strukturell (vorherige Geschwister, dann Eltern) bestimmt,
    ohne auf Klassennamen der Implementierung zu vertrauen.
    """
    return panel.evaluate("""root => {
      const heads = Array.from(
        root.querySelectorAll('h2,h3,h4,h5,h6,[role=heading],summary'));
      const headTexts = heads.map(h => (h.textContent || '').trim());
      function nearest(el) {
        let cur = el;
        while (cur && cur !== root) {
          let sib = cur.previousElementSibling;
          while (sib) {
            const txt = (sib.textContent || '').trim();
            if (headTexts.indexOf(txt) !== -1) return txt;
            const inner = sib.querySelector('h2,h3,h4,h5,h6,[role=heading],summary');
            if (inner) {
              const it = (inner.textContent || '').trim();
              if (headTexts.indexOf(it) !== -1) return it;
            }
            sib = sib.previousElementSibling;
          }
          cur = cur.parentElement;
        }
        return '';
      }
      const out = {};
      Array.from(root.querySelectorAll('code')).forEach(c => {
        const txt = (c.textContent || '').trim();
        if (txt) out[txt] = nearest(c);
      });
      return out;
    }""")


def find_code(page, text, timeout=10):
    """Wartet auf ein <code> mit Text und meldet bei Fehlen eine Assertion."""
    return find_visible(page, "code:has-text(%r)" % text, timeout=timeout)


def has_copy_button(code_locator):
    """Prueft einen Kopier-Knopf im Umfeld eines <code>-Elements."""
    return code_locator.evaluate("""node => {
      let cur = node;
      for (let level = 0; level < 5 && cur; level += 1) {
        const buttons = Array.from(cur.querySelectorAll('button'));
        if (buttons.some(b => {
          const text = (b.getAttribute('aria-label') || '') + ' '
            + (b.textContent || '') + ' ' + (b.getAttribute('title') || '')
            + ' ' + (b.getAttribute('data-nv-copy') || '');
          return /kopier|copy|clipboard/i.test(text);
        })) return true;
        cur = cur.parentElement;
      }
      return false;
    }""")


def assert_no_horizontal_scroll(case, language):
    metrics = case.page.evaluate("""() => ({
      docScroll: document.documentElement.scrollWidth,
      docClient: document.documentElement.clientWidth,
      bodyScroll: document.body.scrollWidth,
      inner: window.innerWidth
    })""")
    case.assertEqual(390, metrics["inner"], "Der Viewport ist nicht 390 px breit")
    case.assertLessEqual(
        metrics["docScroll"], metrics["docClient"] + 1,
        "Die Seite scrollt horizontal in " + language + ": " + repr(metrics))
    case.assertLessEqual(
        metrics["bodyScroll"], metrics["inner"] + 1,
        "Der Seiteninhalt ragt ueber den Viewport in " + language
        + ": " + repr(metrics))


def assert_summary(case, panel, language, count):
    """Zusammenfassung mit korrekter Einzahl/Mehrzahl in DE und EN."""
    text = panel.inner_text() or ""
    if language == "de":
        if count == 0:
            case.assertIn("Alles bereit", text,
                          "Die DE-Erfolgszusammenfassung fehlt: " + repr(text))
        elif count == 1:
            case.assertIn("1 Punkt braucht Aufmerksamkeit", text,
                          "Die DE-Einzahl fehlt: " + repr(text))
        else:
            case.assertIn(
                "%d Punkte brauchen Aufmerksamkeit" % count, text,
                "Die DE-Mehrzahl fehlt: " + repr(text))
    elif count == 0:
        case.assertRegex(text, re.compile(r"\b(all\s+ready|everything\s+ready)\b", re.I),
                         "Die EN-Erfolgszusammenfassung fehlt: " + repr(text))
    elif count == 1:
        case.assertRegex(
            text, re.compile(r"\b1\s+point\s+needs?\b.*\battention\b", re.I),
            "Die EN-Einzahl fehlt: " + repr(text))
    else:
        case.assertRegex(
            text, re.compile(r"\b%d\s+points\s+need\b.*\battention\b" % count, re.I),
            "Die EN-Mehrzahl fehlt: " + repr(text))


# ---------------------------------------------------------------------------
# Schritt 1: Systemcheck
# ---------------------------------------------------------------------------

class SystemcheckStepUITest(_GH291SetupBase):
    """ON-3: Doctor-Zeilen nach stabilen Schluesseln gruppieren undsummieren."""

    def panel(self):
        return self.page.locator("[role='tabpanel'][data-nv-setup-panel]")

    def open_systemcheck(self):
        self.open_setup()
        self.select_step("systemcheck")

    def _grouped_rows(self):
        # Bewusst irrefuehrende Labels: die Gruppe darf nicht am Label haengen.
        return [
            doctor_row("python", "Python", True, "required"),
            doctor_row("workspace_writable", "Optional klingendes Feld", True, "required"),
            doctor_row("git", "Etwas Optionales", False, "required",
                       "sudo dnf install -y git"),
            doctor_row("opencode_version", "Nur Diagnose", False, "required",
                       "npm i -g @opencode/cli@latest"),
            doctor_row("kvm", "KVM", True, "optional"),
            doctor_row("android", "Pflicht? Nein", False, "optional",
                       "source ~/.bashrc"),
        ]

    def test_systemcheck_groups_by_stable_key_in_de_and_en(self):
        """Vorbedingung: gemockte Doctor-Zeilen mit Gruppen und Schluesseln.

        Aktion: Systemcheck in DE und EN oeffnen. Erwartung: die festen
        Gruppenueberschriften und die Zusammenfassung erscheinen, und die
        Abhilfebefehle stehen unter der Gruppe ihres stabilen ``group``-Feldes
        — nicht unter der Gruppe, die der Label-Text vermuten liesse.
        """
        rows = self._grouped_rows()
        for language in ("de", "en"):
            with self.subTest(language=language):
                self.post_language(language)
                calls = mock_doctor(self.page, [rows])
                self.open_systemcheck()
                panel = self.panel()
                text = panel.inner_text() or ""
                self.wait_until(
                    lambda: "sudo dnf install -y git" in (panel.inner_text() or ""),
                    timeout=15, message="Die Doctor-Zeilen wurden nicht geladen")
                self.assertTrue(calls, "Die Oberfläche rief /api/doctor nicht auf")

                wanted = ("Pflicht", "Optional") if language == "de" else (
                    "Required", "Optional")
                for heading in wanted:
                    self.assertIn(heading, text,
                                  "Die Gruppenüberschrift fehlt: " + heading)
                assert_summary(self, panel, language, 3)

                mapping = code_headings(panel)
                self.assertEqual(
                    wanted[0], mapping.get("sudo dnf install -y git", ""),
                    "Der git-Befehl ist nicht unter der Pflicht-Gruppe: "
                    + repr(mapping))
                self.assertEqual(
                    wanted[0], mapping.get("npm i -g @opencode/cli@latest", ""),
                    "Die OpenCode-Zeile ist nicht unter der Pflicht-Gruppe: "
                    + repr(mapping))
                self.assertEqual(
                    wanted[1], mapping.get("source ~/.bashrc", ""),
                    "Der Android-Befehl ist nicht unter der Optional-Gruppe: "
                    + repr(mapping))
        self.assert_no_page_errors()

    def test_systemcheck_summary_singular_and_all_ready(self):
        """Vorbedingung: wechselnde Anzahl fehlgeschlagener Doctor-Zeilen.

        Aktion: eine bzw. keine fehlgeschlagene Zeile liefern. Erwartung:
        Einzahl und Mehrzahl sowie "Alles bereit" stimmen in DE und EN.
        """
        one = [doctor_row("git", "Git", False, "required", "sudo dnf install -y git"),
               doctor_row("kvm", "KVM", True, "optional")]
        none = [doctor_row("python", "Python", True, "required"),
                doctor_row("kvm", "KVM", True, "optional")]
        for language in ("de", "en"):
            for label, rows, count in (("one", one, 1), ("none", none, 0)):
                with self.subTest(language=language, case=label):
                    self.post_language(language)
                    mock_doctor(self.page, [rows])
                    self.open_systemcheck()
                    panel = self.panel()
                    self.wait_until(
                        lambda: (panel.inner_text() or "").strip(),
                        timeout=15, message="Das Systemcheck-Panel bleibt leer")
                    assert_summary(self, panel, language, count)
        self.assert_no_page_errors()

    def test_systemcheck_failed_rows_are_copyable_and_recheck_refetches(self):
        """Vorbedingung: eine fehlgeschlagene Zeile, danach alles bereit.

        Aktion: kopierbaren Befehl und "Erneut prüfen" suchen und klicken.
        Erwartung: der Befehl steht in einem <code> mit Kopier-Knopf; der
        Knopf holt /api/doctor erneut und die Zusammenfassung wechselt auf
        "Alles bereit".
        """
        self.post_language("de")
        bad = [doctor_row("git", "Git", False, "required", "sudo dnf install -y git")]
        good = [doctor_row("git", "Git", True, "required")]
        calls = mock_doctor(self.page, [bad, good])
        self.open_systemcheck()
        panel = self.panel()

        code = find_code(self.page, "sudo dnf install -y git", timeout=15)
        self.assertEqual(
            "CODE", code.evaluate("node => node.tagName"),
            "Der Abhilfebefehl ist kein <code>")
        self.assertTrue(has_copy_button(code),
                        "Die fehlgeschlagene Zeile hat keinen Kopier-Knopf")

        recheck = find_visible(
            self.page,
            "[data-nv-doctor-recheck]",
            "[data-nv-systemcheck-recheck]",
            "button:has-text('Erneut prüfen')",
            "button:has-text('Erneut pruefen')",
            "button:has-text('Check again')",
            "button:has-text('Re-check')",
        )
        recheck.click()
        self.wait_until(lambda: len(calls) >= 2, timeout=15,
                        message="Erneut prüfen holte /api/doctor nicht erneut")
        self.wait_until(
            lambda: "Alles bereit" in (panel.inner_text() or ""),
            timeout=15, message="Die Zusammenfassung wechselte nicht auf 'Alles bereit'")
        assert_summary(self, panel, "de", 0)
        self.assert_no_page_errors()

    def test_systemcheck_opencode_row_links_to_step_two_by_key(self):
        """Vorbedingung: eine Zeile mit Schluessel ``opencode_version``.

        Aktion: Systemcheck oeffnen. Erwartung: die Zeile verlinkt auf
        ``#/setup/opencode``, obwohl ihr Label das Wort OpenCode nicht
        enthaelt. Die Zuordnung muss also ueber den Schluessel erfolgen.
        """
        self.post_language("de")
        row = doctor_row("opencode_version", "Nur Diagnose", False, "required",
                         "npm i -g @opencode/cli@latest")
        mock_doctor(self.page, [[row]])
        self.open_systemcheck()
        panel = self.panel()
        self.wait_until(
            lambda: "Nur Diagnose" in (panel.inner_text() or ""),
            timeout=15, message="Die OpenCode-Zeile wurde nicht angezeigt")
        self.assertNotIn(
            "opencode", "Nur Diagnose".lower(),
            "Vorbedingung verletzt: das Label enthaelt 'opencode'")
        links = panel.locator("a[href='#/setup/opencode'],"
                              " a[data-nv-step='opencode']")
        self.assertGreater(
            links.count(), 0,
            "Die OpenCode-Zeile verlinkt nicht auf Schritt 2: "
            + repr(panel.inner_text()))
        self.assertTrue(any(link.is_visible() for link in links.all()),
                        "Der Link auf Schritt 2 ist nicht sichtbar")
        self.assert_no_page_errors()

    def test_systemcheck_layout_at_390px_in_de_and_en(self):
        """Vorbedingung: Viewport 390 x 844 px, lange Labels und Befehle.

        Aktion: Systemcheck in DE und EN oeffnen. Erwartung: Gruppen und
        Zusammenfassung sichtbar, kein horizontales Seiten-Scrollen.
        """
        rows = self._grouped_rows()
        rows.append(doctor_row(
            "workspace", "Sehr langer beschreibender Name fuer den Arbeitsordner",
            False, "required", "sudo dnf install -y sehr-langes-paket-name"))
        self.page.set_viewport_size({"width": 390, "height": 844})
        for language in ("de", "en"):
            with self.subTest(language=language):
                self.post_language(language)
                mock_doctor(self.page, [rows])
                self.open_systemcheck()
                panel = self.panel()
                self.wait_until(
                    lambda: "sudo dnf install -y git" in (panel.inner_text() or ""),
                    timeout=15, message="Die Doctor-Zeilen fehlen in " + language)
                text = panel.inner_text() or ""
                wanted = ("Pflicht", "Optional") if language == "de" else (
                    "Required", "Optional")
                for heading in wanted:
                    self.assertIn(heading, text, "Überschrift fehlt: " + heading)
                assert_no_horizontal_scroll(self, language)
        self.assert_no_page_errors()


# ---------------------------------------------------------------------------
# Schritt 3: Sicherheit (Sandbox)
# ---------------------------------------------------------------------------

class SecurityStepUITest(_GH291SetupBase):
    """ON-3: Plattformzustaende, Projekt-Schalter und Zustimmung im Browser."""

    EXPLANATION_DE = (
        "Die Sandbox sorgt dafür, dass der KI-Agent nur in deinem "
        "Projektordner schreiben kann. Lesen und Netzwerk bleiben erlaubt.")

    def panel(self):
        return self.page.locator("[role='tabpanel'][data-nv-setup-panel]")

    def open_security(self):
        self.open_setup()
        self.select_step("security")

    def choose_project(self, name):
        """Projektauswahl wechseln —select oder Combobox— ohne Implementierungswissen."""
        panel = self.panel()
        selects = panel.locator("select")
        for index in range(selects.count()):
            select = selects.nth(index)
            options = select.locator("option")
            labels = [(opt.inner_text() or "").strip() for opt in options.all()]
            values = [(opt.get_attribute("value") or "").strip()
                      for opt in options.all()]
            if name in labels or name in values:
                select.select_option(label=name if name in labels else name)
                return
        combo = find_visible(
            self.page,
            "[data-nv-security-project]",
            "[data-nv-project-select]",
            "[role='combobox']",
        )
        combo.click()
        option = find_visible(
            self.page,
            "[role='option']:has-text('%s')" % name,
            "button:has-text('%s')" % name,
            "li:has-text('%s')" % name,
        )
        option.click()

    def test_security_linux_bwrap_toggle_targets_only_selected_project(self):
        """Vorbedingung: Linux mit bwrap, zwei Projekte, Attrappen fuer /api/sandbox.

        Aktion: Projekt wechseln und jeweils "Einschalten" sowie "Prüfen"
        klicken. Erwartung: jeder POST enthaelt den Namen des gerade
        ausgewaehlten Projekts; ein Schalter wirkt nie auf das andere Projekt.
        """
        self.post_language("de")
        payload = security_payload(
            projects=[{"name": "alpha", "sandbox": "off", "state": "off"},
                      {"name": "beta", "sandbox": "off", "state": "off"}],
            selected="alpha")
        mock_security(self.page, payload)
        posts = mock_sandbox(self.page)
        self.open_security()
        panel = self.panel()
        self.wait_until(
            lambda: all(name in (panel.inner_text() or "")
                        for name in ("alpha", "beta")),
            timeout=15, message="Die Projektliste fehlt im Sicherheitsschritt")

        check = find_visible(
            self.page,
            "[data-nv-sandbox-check]",
            "button:has-text('Prüfen')",
            "button:has-text('Pruefen')",
            "button:has-text('Check')",
        )
        check.click()
        self.wait_until(
            lambda: any(p.get("action") == "check" for p in posts),
            timeout=15, message="Prüfen sendete keinen /api/sandbox-POST")
        self.assertEqual("alpha", posts[0].get("name"),
                         "Prüfen verwendete nicht das ausgewählte Projekt")

        turn_on = find_visible(
            self.page,
            "[data-nv-sandbox-toggle]",
            "button:has-text('Einschalten')",
            "button:has-text('Turn on')",
        )
        turn_on.click()
        self.wait_until(
            lambda: any(p.get("action") == "on" and p.get("name") == "alpha"
                        for p in posts),
            timeout=15, message="Einschalten traf nicht Projekt alpha")

        alpha_posts = len(posts)
        self.choose_project("beta")
        turn_on = find_visible(
            self.page,
            "[data-nv-sandbox-toggle]",
            "button:has-text('Einschalten')",
            "button:has-text('Turn on')",
        )
        turn_on.click()
        self.wait_until(
            lambda: any(p.get("action") == "on" and p.get("name") == "beta"
                        for p in posts),
            timeout=15, message="Einschalten traf nicht Projekt beta")
        self.assertEqual(
            alpha_posts,
            len([p for p in posts if p.get("name") == "alpha"]),
            "Der Schalter für beta veränderte auch Projekt alpha: "
            + repr(posts))
        self.assert_no_page_errors()

    def test_security_linux_without_bwrap_offers_copyable_package_command(self):
        """Vorbedingung: Linux ohne bubblewrap, Distribution fedora.

        Aktion: Sicherheitsschritt oeffnen. Erwartung: ein kopierbarer
        Paketbefehl und die erklärende Sandbox-Erklärung sind sichtbar;
        ein Sandbox-Zustand "aus" wird nicht fuer die Plattform gemeldet.
        """
        self.post_language("de")
        payload = security_payload(
            bwrap=False, distro="fedora", projects=[],
            package_command="sudo dnf install -y bubblewrap")
        mock_security(self.page, payload)
        mock_sandbox(self.page)
        self.open_security()
        panel = self.panel()
        self.wait_until(
            lambda: "sudo dnf install -y bubblewrap" in (panel.inner_text() or ""),
            timeout=15, message="Die Installationsanleitung fehlt")
        code = find_code(self.page, "sudo dnf install -y bubblewrap", timeout=10)
        self.assertEqual("CODE", code.evaluate("node => node.tagName"),
                         "Der Paketbefehl ist kein <code>")
        self.assertTrue(has_copy_button(code),
                        "Der Paketbefehl hat keinen Kopier-Knopf")
        self.assertIn(self.EXPLANATION_DE, panel.inner_text() or "",
                      "Die Sandbox-Erklärung fehlt")
        self.assert_no_page_errors()

    def test_security_unavailable_platforms_are_not_labeled_off(self):
        """Vorbedingung: Windows ohne WSL und macOS (je DE und EN).

        Aktion: Sicherheitsschritt oeffnen. Erwartung: "keine Sandbox
        verfügbar" plus Docker/Podman/WSL-Empfehlung; die Plattform wird
        nie als "aus"/"off" bezeichnet.
        """
        cases = [
            ("windows", "de", security_payload(platform="windows", wsl=False,
                                               bwrap=False, projects=[])),
            ("darwin", "de", security_payload(platform="darwin", bwrap=False,
                                              projects=[])),
            ("windows", "en", security_payload(platform="windows", wsl=False,
                                               bwrap=False, projects=[])),
            ("darwin", "en", security_payload(platform="macos", bwrap=False,
                                              projects=[])),
        ]
        for platform, language, payload in cases:
            with self.subTest(platform=platform, language=language):
                self.post_language(language)
                mock_security(self.page, payload)
                mock_sandbox(self.page)
                self.open_security()
                panel = self.panel()
                self.wait_until(
                    lambda: "Sandbox" in (panel.inner_text() or ""),
                    timeout=15, message="Der Hinweis fehlt auf " + platform)
                text = panel.inner_text() or ""
                if language == "de":
                    self.assertIn("Auf diesem System ist keine Sandbox verfügbar.", text,
                                  "Der DE-Hinweis 'nicht verfügbar' fehlt")
                else:
                    self.assertRegex(
                        text, re.compile(r"no\s+sandbox.*available", re.I),
                        "Der EN-Hinweis 'not available' fehlt: " + repr(text))
                for tool in ("Docker", "Podman", "WSL"):
                    self.assertIn(tool, text,
                                  "Die Empfehlung fehlt: " + tool)
                self.assertNotRegex(
                    text, re.compile(r"sandbox[^\n]{0,40}\b(aus|off)\b", re.I),
                    "Die Plattform wurde fälschlich als 'aus/off' gemeldet: "
                    + repr(text))
        self.assert_no_page_errors()

    def test_security_explanation_is_translated_in_de_and_en(self):
        """Vorbedingung: Linux mit bwrap, DE und EN.

        Aktion: Sicherheitsschritt oeffnen. Erwartung: die Alltagssprache-
        Erklaerung erscheint in beiden Sprachen vollständig.
        """
        for language in ("de", "en"):
            with self.subTest(language=language):
                self.post_language(language)
                payload = security_payload(
                    projects=[{"name": "alpha", "sandbox": "off", "state": "off"}])
                mock_security(self.page, payload)
                mock_sandbox(self.page)
                self.open_security()
                panel = self.panel()
                self.wait_until(
                    lambda: "Sandbox" in (panel.inner_text() or ""),
                    timeout=15, message="Die Erklärung fehlt in " + language)
                text = panel.inner_text() or ""
                if language == "de":
                    self.assertIn(self.EXPLANATION_DE, text,
                                  "Die DE-Erklärung fehlt: " + repr(text))
                else:
                    self.assertRegex(
                        text, re.compile(r"sandbox", re.I),
                        "Die EN-Erklärung fehlt: " + repr(text))
                    for phrase in ("project folder", "read", "network"):
                        self.assertIn(phrase, text.lower(),
                                      "Die EN-Erklärung ist unvollständig: " + repr(text))
        self.assert_no_page_errors()

    def test_security_consent_acknowledge_and_revoke_controls_header_warning(self):
        """Vorbedingung: keine aktive Sandbox, DE.

        Aktion: Zustimmungs-Haken setzen und wieder entfernen. Erwartung:
        Haken sendet ``acknowledge``, zeigt einen Zeitstempel und macht
        ``[data-nv-sandbox-warning]`` im Header sichtbar; Abhaken sendet
        ``revoke`` und verbirgt die Warnung. Ohne Sandbox bleibt der
        Fortgang moeglich (der Haken ist kein blockierender Dialog).
        """
        self.post_language("de")
        payload = security_payload(platform="windows", wsl=False, bwrap=False,
                                   projects=[], acknowledged=None)
        posts = mock_security(self.page, payload)
        mock_sandbox(self.page)
        self.open_security()
        panel = self.panel()
        self.wait_until(
            lambda: "Sandbox" in (panel.inner_text() or ""),
            timeout=15, message="Der Sicherheitsschritt blieb leer")
        warning = self.page.locator("[data-nv-sandbox-warning]")
        self.assertFalse(
            warning.count() and warning.first.is_visible(),
            "Die Header-Warnung ist ohne Zustimmung bereits sichtbar")

        consent = find_visible(
            self.page,
            "[data-nv-sandbox-consent]",
            "[data-nv-sandbox-acknowledge]",
            "[role='tabpanel'] input[type='checkbox']",
        )
        self.assertFalse(consent.is_checked(),
                         "Der Zustimmungs-Haken ist vorab gesetzt")
        consent.check()
        self.wait_until(
            lambda: any(p.get("action") == "acknowledge" for p in posts),
            timeout=15, message="Das Haken sendete keinen acknowledge-POST: "
            + repr(posts))
        self.wait_until(
            lambda: warning.count() > 0 and warning.first.is_visible(),
            timeout=15, message="Die Header-Warnung wurde nicht sichtbar")
        self.assertIn("2026", panel.inner_text() or "",
                      "Der Zeitstempel der Zustimmung fehlt im Panel")

        consent.uncheck()
        self.wait_until(
            lambda: any(p.get("action") == "revoke" for p in posts),
            timeout=15, message="Das Abhaken sendete keinen revoke-POST: "
            + repr(posts))
        self.wait_until(
            lambda: warning.count() == 0 or not warning.first.is_visible(),
            timeout=15, message="Die Header-Warnung blieb nach revoke sichtbar")
        self.assert_no_page_errors()

    def test_security_layout_at_390px_in_de_and_en(self):
        """Vorbedingung: Viewport 390 x 844 px, zwei Projekte, DE und EN.

        Aktion: Sicherheitsschritt oeffnen. Erwartung: Erklaerung und
        Projektauswahl sichtbar, kein horizontales Seiten-Scrollen.
        """
        self.page.set_viewport_size({"width": 390, "height": 844})
        for language in ("de", "en"):
            with self.subTest(language=language):
                self.post_language(language)
                payload = security_payload(
                    projects=[{"name": "alpha", "sandbox": "off", "state": "off"},
                              {"name": "beta", "sandbox": "on", "state": "on"}],
                    selected="alpha")
                mock_security(self.page, payload)
                mock_sandbox(self.page)
                self.open_security()
                panel = self.panel()
                self.wait_until(
                    lambda: all(name in (panel.inner_text() or "")
                                for name in ("alpha", "beta")),
                    timeout=15, message="Die Projekte fehlen in " + language)
                self.assertIn("Sandbox", panel.inner_text() or "",
                              "Die Erklärung fehlt in " + language)
                assert_no_horizontal_scroll(self, language)
        self.assert_no_page_errors()


if __name__ == "__main__":
    unittest.main()
