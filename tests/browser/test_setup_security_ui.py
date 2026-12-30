"""GH-291 (ON-3) und GH-337: Browserabnahme der Assistenten-Schritte
``Systemcheck`` und ``Sicherheit (Sandbox)``.

Der Test nutzt dieselbe isolierte vibe-web-Instanz wie ``test_setup_ui``
(temporaeres VIBE/HOME, Attrappen-opencode, eigener Port). Die neuen
Endpunkte werden ausschliesslich ueber ``page.route`` bedient: es gibt
keinen Netzwerkzugriff, keine echten Modelle und kein echtes
Sandbox-Schalten.

Die Attrappen definieren die API-Form, die die Oberfläche konsumieren muss.
Sie enthalten bewusst mehrere alias-Felder (``command``/``remediation``,
``bwrap``/``sandbox_available``), damit die Tests den Vertrag und nicht eine
bestimmte Feldwahl der Implementierung pruefen. ``sandbox_all`` und
``consent_required`` werden wie im Vertrag aus den Attrappen-Projekten
abgeleitet, damit die Attrappe nicht mit sich selbst inkonsistent wird.

Aufruf: python3 -m unittest tests.browser.test_setup_security_ui -v
"""

import json
import re
import time
import unittest

from tests.browser import test_setup_ui as setup_ui


class _GH291SetupBase(setup_ui.SetupUIBase):
    """Isolierte Instanz wie ``SetupUIBase``, aber ohne die geerbten ON-1/ON-2-
    Fälle: dieses Modul enthält ausschließlich die Systemcheck- und
    Sicherheits-Prüfungen (ON-3 und GH-337)."""

    test_00_fresh_install_redirects_to_setup_only_once = None
    test_new_project_enables_the_workpackage_option_on_finish = None
    test_language_switch_changes_visible_texts_and_keeps_progress = None
    test_no_horizontal_page_scroll_at_390px_in_de_and_en = None
    test_opencode_version_is_detected_without_access = None
    test_six_tabs_keyboard_navigation_and_visible_focus = None
    test_skipped_step_is_visible_and_survives_reload = None

ACK_TIME = "2026-12-11T10:11:12Z"

HEADINGS = ("Pflicht", "Optional", "Required")

# GH-337: feste deutsche Quelltexte und die inhaltlichen Mindestaussagen der
# Hilfe. Die englischen Fassungen sind nicht wörtlich vorgegeben; geprüft wird
# deshalb über Begriffe, nicht über eine bestimmte Formulierung.
TOGGLE_DE = "Sandbox für alle Projekte einschalten"
CONSENT_REQUIRED_DE = "Zustimmung erforderlich, um fortzufahren."
HELP_SUMMARY_DE = "Mehr über die Sandbox"
HELP_INSIGHTS_DE = ("schreib", "lesen", "netzwerk", ".vibe", "isolation")
HELP_INSIGHTS_EN = ("writ", "read", "network", ".vibe", "isolation")

# GH-411: feste deutsche Quelltexte der Sicherheits-Erklärungen. Die
# englischen Fassungen sind nicht wörtlich vorgegeben; geprüft wird über
# Begriffe und darüber, dass kein deutscher Quelltext stehen bleibt.
SANDBOX_ONLY_DE = (
    "Bubblewrap ist die einzige Sandbox in Vibe; Podman und Docker "
    "werden nicht als Sandbox verwendet.")
NO_SUDO_DE = (
    "Dieses Konto hat keine Adminrechte (sudo). Der Befehl braucht "
    "Administratorrechte; bitte eine Administratorin oder einen "
    "Administrator ausführen lassen.")
SUDO_DE = "Der Befehl braucht Administratorrechte (sudo)."
NO_ADMIN_TITLE_DE = "Ohne Adminrechte ohne Sandbox weiterfahren"
NO_ADMIN_PARAGRAPHS_DE = (
    "Ohne Sandbox laufen Agenten ohne Schreibgrenze: Sie lesen und "
    "schreiben überall, wo dieses Konto Zugriff hat – nicht nur im "
    "Projektordner.",
    "Das gilt für diese Installation, solange bubblewrap fehlt, und "
    "nicht nur in einer Testumgebung. Eine weitere Sandbox-Option gibt "
    "es derzeit nicht.",
    "Mit dem Häkchen unten setzt du ohne Sandbox fort; das Warnsymbol "
    "⚠ in der Kopfzeile bleibt, bis eine Sandbox aktiv ist.",
)
UNAVAILABLE_ONLY_DE = (
    "Vibe nutzt bubblewrap als einzige Sandbox; Podman und Docker "
    "werden nicht als Sandbox verwendet.")
UNAVAILABLE_PLATFORM_DE = (
    "Unter Windows kannst du Vibe in WSL betreiben und dort bubblewrap "
    "installieren; auf macOS gibt es derzeit keine Sandbox.")
HEADER_WARNING_DE = "Keine Sandbox aktiv – Agenten ohne Schreibgrenze"
HEADER_WARNING_EN = "No sandbox active – agents without a write boundary"
# GH-494: bei nicht verfügbarer Plattform bleibt die Warnung dauerhaft
# sichtbar, auch ohne oder nach Widerruf der Zustimmung.
HEADER_WARNING_UNAVAILABLE_DE = "Sandbox nicht verfügbar – Agenten ohne Schreibgrenze"
HEADER_WARNING_UNAVAILABLE_EN = "Sandbox not available – agents without a write boundary"
HEADER_LABEL_UNAVAILABLE_DE = "Sandbox nicht verfügbar"
HEADER_LABEL_UNAVAILABLE_EN = "Sandbox not available"
HEADER_LABEL_DE = "Keine Sandbox"
HEADER_LABEL_EN = "No sandbox"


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


def setup_sync_payload(systemcheck_done):
    """Attrappen-Antwort für GET/POST ``/api/setup`` (``sync``).

    Sechs Schritte wie im Assistenten; nur der Systemcheck wechselt zwischen
    ``systemcheck_restart`` (nicht frisch prüfbar) und ``systemcheck_ok``.
    ``done``/``total`` treiben den Schrittzähler (``nvSetupProgress``).
    """
    steps = []
    for step_id in ("systemcheck", "opencode", "vibe_agent", "security",
                    "workspace", "finish"):
        if step_id == "systemcheck" and systemcheck_done:
            steps.append({
                "id": "systemcheck", "state": "done",
                "code": "systemcheck_ok", "params": {},
                "message": "Alle benötigten Prüfungen sind erfüllt.",
                "hint": "", "updated": None,
            })
        elif step_id == "systemcheck":
            steps.append({
                "id": "systemcheck", "state": "error",
                "code": "systemcheck_restart",
                "params": {"count": 1, "keys": ["cryptography"],
                           "tools": "cryptography"},
                "message": "Fehlende Prüfungen: cryptography; die Neuprüfung "
                           "im Dashboard war nicht möglich.",
                "hint": "Starte das Dashboard neu (vibe ui stop und "
                        "vibe ui start) und prüfe erneut.",
                "updated": None,
            })
        else:
            steps.append({
                "id": step_id, "state": "open", "code": "", "params": {},
                "message": "", "hint": "", "updated": None,
            })
    return {"ok": True, "done": 1 if systemcheck_done else 0, "total": 6,
            "steps": steps}


def mock_setup_sync(page, initial):
    """Fängt GET/POST ``/api/setup`` ab; Unterpfade (opencode/security/…)
    gehen unverändert an den echten Server.

    Rückgabe ``(holder, posts)``: ``holder["payload"]`` ersetzen, um den
    nächsten sync-Stand zu liefern; ``posts`` sammelt alle POST-Bodys.
    """
    holder = {"payload": json.loads(json.dumps(initial))}
    posts = []

    def handler(route, request):
        if not request.url.split("?", 1)[0].endswith("/api/setup"):
            route.continue_()
            return
        if request.method == "POST":
            try:
                posts.append(json.loads(request.post_data or "{}"))
            except ValueError:
                posts.append({})
        route.fulfill(status=200, content_type="application/json",
                      body=json.dumps(holder["payload"], ensure_ascii=False))

    page.route("**/api/setup*", handler)
    return holder, posts


def finish_setup_payload(security_step):
    """``/api/setup``-Attrappe für den Finish-Schritt (GH-494).

    Nur der Security-Schritt wird ersetzt; der Finish-Schritt ist erledigt,
    damit der Sandbox-Status nicht als offene Fehlstelle, sondern als
    dauerhafter Statusblock erscheinen muss.
    """
    payload = setup_sync_payload(True)
    for step in payload["steps"]:
        if step["id"] == "security":
            step.update(security_step)
        elif step["id"] == "finish":
            step.update({
                "state": "done", "code": "finish_ready", "params": {},
                "message": "Die Pflichtschritte sind erledigt.",
                "hint": "", "updated": None,
            })
    payload["done"] = len([
        step for step in payload["steps"] if step.get("state") == "done"])
    return payload


def security_payload(platform="linux", bwrap=True, distro="fedora",
                     projects=None, selected="alpha", acknowledged=None,
                     wsl=False, sudo=True,
                     package_command="sudo dnf install -y bubblewrap"):
    """Attrappen-Antwort fuer ``GET /api/setup/security``.

    Die verschachtelte Form (``platform``/``consent``/``projects[].sandbox``)
    entspricht dem API-Vertrag der Unit-Tests; flache Aliasfelder bleiben
    erhalten, damit die Oberfläche nicht auf eine bestimmte Lesart festgelegt
    wird. ``sandbox_all`` und ``consent_required`` werden wie im Vertrag aus
    den Projekten abgeleitet; ``command`` ist nur ohne bubblewrap gesetzt.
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
    command = package_command if state == "linux_no_bwrap" else ""

    shaped_projects = []
    for project in projects or []:
        sandbox = project.get("sandbox")
        if not isinstance(sandbox, dict):
            value = sandbox or project.get("state") or "off"
            sandbox = {"state": value, "enabled": value == "on"}
        shaped_projects.append({
            "name": project.get("name", ""),
            "path": project.get("path", ""),
            "sandbox": dict(sandbox),
            "prepared": bool(project.get("prepared", True)),
            "demo": bool(project.get("demo", False)),
        })

    consent = {"given": acknowledged is not None, "at": acknowledged}
    payload = {
        "ok": True,
        "platform": {
            "system": system,
            "wsl": bool(wsl),
            "available": available,
            "bwrap": bool(bwrap),
            "state": state,
            "os": platform,
            "distro": distro,
            "command": command,
            "sudo": bool(sudo),
            "remediation": command,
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
        "package_command": command,
        "command": command,
        "remediation": command,
    }
    update_sandbox_summary(payload)
    return payload


def sandbox_summary(payload):
    """``sandbox_all``/``consent_required`` wie im API-Vertrag ableiten."""
    eligible = [project for project in payload.get("projects") or []
                if project.get("prepared") and not project.get("demo")]
    total = len(eligible)
    on = len([project for project in eligible if project["sandbox"].get("enabled")])
    available = bool((payload.get("platform") or {}).get("available"))
    sandbox_all = {
        "enabled": available and total > 0 and on == total,
        "total": total,
        "on": on,
    }
    consent_required = not (available and (total == 0 or on == total))
    return sandbox_all, consent_required


def update_sandbox_summary(payload):
    """Aktualisiert die abgeleiteten Felder nach einer Änderung der Attrappe."""
    payload["sandbox_all"], payload["consent_required"] = sandbox_summary(payload)
    return payload


def mock_security(page, initial):
    """Fängt GET/POST ``/api/setup/security`` ab.

    ``acknowledge``/``revoke`` ändern nur die Zustimmung. ``sandbox_all``
    schaltet alle vorbereiteten Nicht-Demo-Projekte der Attrappe und antwortet
    mit der vollen Sicht plus ``applied``/``skipped``/``failed``/``message``.
    """
    posts = []
    current = json.loads(json.dumps(initial))

    def handler(route, request):
        if request.method == "POST":
            try:
                body = json.loads(request.post_data or "{}")
            except ValueError:
                body = {}
            posts.append(body)
            action = body.get("action")
            answer = {"ok": True, "action": action, "message": "vom Test beantwortet"}
            if action == "acknowledge":
                current["consent"] = {"given": True, "at": ACK_TIME}
                current["acknowledged_at"] = ACK_TIME
                answer.update(consent=current["consent"],
                              acknowledged_at=ACK_TIME, state=current)
            elif action == "revoke":
                current["consent"] = {"given": False, "at": None}
                current["acknowledged_at"] = None
                answer.update(consent=current["consent"],
                              acknowledged_at=None, state=current)
            elif action == "sandbox_all":
                enabled = body.get("enabled") is True
                applied, skipped = [], []
                for project in current["projects"]:
                    if project.get("prepared") and not project.get("demo"):
                        project["sandbox"] = {"state": "on" if enabled else "off",
                                              "enabled": enabled}
                        applied.append(project["name"])
                    else:
                        skipped.append(project["name"])
                update_sandbox_summary(current)
                answer.update(current)
                answer.update(applied=applied, skipped=skipped, failed=[])
            route.fulfill(status=200, content_type="application/json",
                          body=json.dumps(answer, ensure_ascii=False))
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


def assert_summary_ready_with_optional_hints(case, panel, language):
    """Alle Pflichtprüfungen grün, nur optionale fehlen: bereit, kein Alarm."""
    text = panel.inner_text() or ""
    if language == "de":
        case.assertIn(
            "Alles Wichtige ist bereit", text,
            "Die DE-Zusammenfassung für nur optionale Fehlschläge fehlt: "
            + repr(text))
        case.assertNotIn(
            "Punkt braucht Aufmerksamkeit", text,
            "Ein nur optionaler Fehlschlag meldet Aufmerksamkeit (DE): "
            + repr(text))
        case.assertNotIn(
            "Punkte brauchen Aufmerksamkeit", text,
            "Ein nur optionaler Fehlschlag meldet Aufmerksamkeit (DE): "
            + repr(text))
    else:
        case.assertRegex(
            text, re.compile(r"everything\s+important\s+is\s+ready", re.I),
            "Die EN-Zusammenfassung für nur optionale Fehlschläge fehlt: "
            + repr(text))
        case.assertNotRegex(
            text, re.compile(r"\bpoints?\s+needs?\b.*attention", re.I),
            "Ein nur optionaler Fehlschlag meldet Aufmerksamkeit (EN): "
            + repr(text))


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
            doctor_row("python3", "Python", True, "required"),
            doctor_row("workspace_writable", "Optional klingendes Feld", True, "required"),
            doctor_row("git", "Etwas Optionales", False, "required",
                       "sudo dnf install -y git"),
            doctor_row("opencode_version", "Nur Diagnose", False, "required",
                       "npm i -g @opencode/cli@latest"),
            doctor_row("disk_home", "Home disk", True, "optional"),
            doctor_row("disk_workspace", "Pflicht? Nein", False, "optional",
                       "vibe sandbox prune"),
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
                # Nur die zwei Pflichtfehlschläge zählen; der optionale
                # Disk-Fehlschlag ist ein Hinweis, kein Alarm.
                assert_summary(self, panel, language, 2)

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
                    wanted[1], mapping.get("vibe sandbox prune", ""),
                    "Der Disk-Befehl ist nicht unter der Optional-Gruppe: "
                    + repr(mapping))
        self.assert_no_page_errors()

    def test_systemcheck_summary_singular_and_all_ready(self):
        """Vorbedingung: wechselnde Anzahl fehlgeschlagener Doctor-Zeilen.

        Aktion: eine bzw. keine fehlgeschlagene Zeile liefern. Erwartung:
        Einzahl und Mehrzahl sowie "Alles bereit" stimmen in DE und EN.
        """
        one = [doctor_row("git", "Git", False, "required", "sudo dnf install -y git"),
               doctor_row("disk_home", "Home disk", True, "optional")]
        none = [doctor_row("python3", "Python", True, "required"),
                doctor_row("disk_home", "Home disk", True, "optional")]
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

    def test_systemcheck_only_optional_failure_is_ready_with_hint_row(self):
        """Vorbedingung: alle Pflichtzeilen ok, nur die optionale
        ``disk_home`` fehlt (DE und EN).

        Aktion: Systemcheck öffnen. Erwartung: Die Zusammenfassung lautet
        „Alles Wichtige ist bereit“ bzw. „Everything important is ready“,
        trägt ``data-nv-systemcheck-summary="ready"`` und meldet keine
        Aufmerksamkeit. Die optionale Zeile ist kein Alarm: kein „!“,
        ein sichtbarer Hinweis-/Optional-Hinweis, ``data-nv-ok`` bleibt
        ``true``/``false`` und die kopierbare Abhilfe bleibt sichtbar.
        """
        rows = [
            doctor_row("python3", "Python", True, "required"),
            doctor_row("disk_home", "Home disk", False, "optional",
                       "du -sh ~/.cache",
                       hint="Less than 5 GB free in the home folder"),
        ]
        for language in ("de", "en"):
            with self.subTest(language=language):
                self.post_language(language)
                mock_doctor(self.page, [rows])
                self.open_systemcheck()
                panel = self.panel()
                row = panel.locator(
                    "[data-nv-doctor-row][data-nv-doctor-key='disk_home']")
                self.wait_until(
                    lambda: row.count() == 1 and row.first.is_visible(),
                    timeout=15,
                    message="Die optionale Disk-Zeile wurde nicht angezeigt")
                assert_summary_ready_with_optional_hints(
                    self, panel, language)
                summary = panel.locator("[data-nv-systemcheck-summary]")
                self.assertEqual(1, summary.count(),
                                 "Die Systemcheck-Zusammenfassung fehlt")
                self.assertEqual(
                    "ready", summary.first.get_attribute(
                        "data-nv-systemcheck-summary"),
                    "Nur ein optionaler Fehlschlag setzt die Zusammenfassung "
                    "auf Alarm: " + repr(panel.inner_text()))
                self.assertIn(
                    row.first.get_attribute("data-nv-ok"),
                    ("true", "false"),
                    "Die optionale Zeile verlor ihr data-nv-ok-Attribut")
                text = row.first.inner_text() or ""
                self.assertNotIn(
                    "!", text,
                    "Die optionale Zeile wird als Alarm mit '!' gerendert: "
                    + repr(text))
                hint_word = "hinweis" if language == "de" else "hint"
                self.assertRegex(
                    text, re.compile(r"\b(%s|optional|i)\b" % hint_word, re.I),
                    "Der optionalen Zeile fehlt der Hinweis-/"
                    "Optional-Hinweis: " + repr(text))
                self.assertIn(
                    "du -sh ~/.cache", text,
                    "Die Abhilfe der optionalen Zeile fehlt: " + repr(text))
        self.assert_no_page_errors()

    def test_systemcheck_required_failure_still_needs_attention_and_marks_row(self):
        """Vorbedingung: Pflichtzeile ``git`` fehlt, dazu fehlt die
        optionale ``disk_home`` (DE und EN).

        Aktion: Systemcheck öffnen. Erwartung: Die Zusammenfassung steht
        auf Alarm (``attention``) und zählt nur die eine Pflichtzeile
        („1 Punkt braucht Aufmerksamkeit“ / „1 point needs attention“),
        nicht beide Fehlschläge. Die Pflichtzeile trägt weiterhin das
        „!“-Alarmzeichen, die optionale Zeile nicht; beide Zeilen behalten
        ein gültiges ``data-nv-ok``.
        """
        rows = [
            doctor_row("python3", "Python", True, "required"),
            doctor_row("git", "Git", False, "required",
                       "sudo dnf install -y git", hint="Git fehlt"),
            doctor_row("disk_home", "Home disk", False, "optional",
                       "du -sh ~/.cache",
                       hint="Less than 5 GB free in the home folder"),
        ]
        for language in ("de", "en"):
            with self.subTest(language=language):
                self.post_language(language)
                mock_doctor(self.page, [rows])
                self.open_systemcheck()
                panel = self.panel()
                git_row = panel.locator(
                    "[data-nv-doctor-row][data-nv-doctor-key='git']")
                disk_row = panel.locator(
                    "[data-nv-doctor-row][data-nv-doctor-key='disk_home']")
                self.wait_until(
                    lambda: git_row.count() == 1 and git_row.first.is_visible()
                    and disk_row.count() == 1 and disk_row.first.is_visible(),
                    timeout=15,
                    message="Die Git- oder Disk-Zeile wurde nicht angezeigt")
                assert_summary(self, panel, language, 1)
                summary = panel.locator("[data-nv-systemcheck-summary]")
                self.assertEqual(1, summary.count(),
                                 "Die Systemcheck-Zusammenfassung fehlt")
                self.assertEqual(
                    "attention", summary.first.get_attribute(
                        "data-nv-systemcheck-summary"),
                    "Eine fehlende Pflichtzeile muss die Zusammenfassung "
                    "auf Alarm setzen: " + repr(panel.inner_text()))
                for label, row in (("git", git_row), ("disk_home", disk_row)):
                    self.assertIn(
                        row.first.get_attribute("data-nv-ok"),
                        ("true", "false"),
                        "Die %s-Zeile verlor ihr data-nv-ok-Attribut" % label)
                self.assertIn(
                    "!", git_row.first.inner_text() or "",
                    "Die fehlende Pflichtzeile trägt kein Alarmzeichen: "
                    + repr(git_row.first.inner_text()))
                self.assertNotIn(
                    "!", disk_row.first.inner_text() or "",
                    "Die optionale Zeile wird als Alarm mit '!' gerendert: "
                    + repr(disk_row.first.inner_text()))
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

    def test_systemcheck_restart_banner_clears_on_fresh_recheck(self):
        """Vorbedingung: Doctor-Objekt ohne Frischergebnis
        (``fresh: false``, ``restart_required: true``) mit einer fehlenden
        Pflichtzeile und Sync-Stand 0 von 6 (DE und EN).

        Aktion: Systemcheck öffnen, Banner prüfen, Sync-Stand auf frisch
        (erfüllt, 1 von 6) stellen und "Erneut prüfen" klicken; die zweite
        Doctor-Antwort ist frisch (``fresh: true``).

        Erwartung: Das Banner ``[data-nv-systemcheck-restart]`` ist sichtbar
        und nennt in beiden Sprachen ``vibe ui stop`` und ``vibe ui start``;
        der Klick sendet POST ``/api/setup`` mit ``{"action": "sync"}``, das
        Banner verschwindet, die Doctor-Zusammenfassung wechselt auf
        "Alles bereit" und der Schrittzähler steigt auf 1 von 6.
        """
        stale = [doctor_row("cryptography", "Cryptography", False, "required",
                            "pip install --user cryptography")]
        fresh = [doctor_row("cryptography", "Cryptography", True, "required")]
        for language in ("de", "en"):
            with self.subTest(language=language):
                self.post_language(language)
                mock_doctor(self.page, [
                    {"entries": stale, "fresh": False,
                     "restart_required": True},
                    {"entries": fresh, "fresh": True,
                     "restart_required": False},
                ])
                holder, sync_posts = mock_setup_sync(
                    self.page, setup_sync_payload(False))
                self.open_systemcheck()
                panel = self.panel()

                banner = find_visible(
                    self.page, "[data-nv-systemcheck-restart]", timeout=15)
                banner_text = banner.inner_text() or ""
                self.assertIn("vibe ui stop", banner_text,
                              "Das Banner nennt 'vibe ui stop' nicht: "
                              + repr(banner_text))
                self.assertIn("vibe ui start", banner_text,
                              "Das Banner nennt 'vibe ui start' nicht: "
                              + repr(banner_text))
                if language == "de":
                    self.assertIn("Das Dashboard muss neu gestartet werden",
                                  banner_text,
                                  "Der DE-Bannertext fehlt: " + repr(banner_text))
                else:
                    self.assertRegex(
                        banner_text,
                        re.compile(r"dashboard must be restarted", re.I),
                        "Der EN-Bannertext fehlt: " + repr(banner_text))
                assert_summary(self, panel, language, 1)
                progress = self.page.locator("[data-nv-setup-progress]")
                before = ("0 von 6 Schritten erledigt" if language == "de"
                          else "0 of 6 steps done")
                self.assertIn(before, progress.inner_text() or "",
                              "Der Schrittzähler steht nicht auf 0 von 6")

                syncs_before = len([post for post in sync_posts
                                    if post.get("action") == "sync"])
                holder["payload"] = setup_sync_payload(True)
                recheck = find_visible(
                    self.page,
                    "[data-nv-doctor-recheck]",
                    "button:has-text('Erneut prüfen')",
                    "button:has-text('Check again')",
                    "button:has-text('Re-check')",
                )
                recheck.click()
                self.wait_until(
                    lambda: len([post for post in sync_posts
                                 if post.get("action") == "sync"])
                    > syncs_before,
                    timeout=15,
                    message="Erneut prüfen sendete keinen sync-POST "
                            "an /api/setup: " + repr(sync_posts))
                self.wait_until(
                    lambda: self.page.locator(
                        "[data-nv-systemcheck-restart]").count() == 0
                    or not self.page.locator(
                        "[data-nv-systemcheck-restart]").first.is_visible(),
                    timeout=15,
                    message="Das Neustart-Banner blieb nach der frischen "
                            "Neuprüfung sichtbar")
                after = ("1 von 6 Schritten erledigt" if language == "de"
                         else "1 of 6 steps done")
                self.wait_until(
                    lambda: after in (progress.inner_text() or ""),
                    timeout=15,
                    message="Der Schrittzähler stieg nicht auf 1 von 6: "
                            + repr(progress.inner_text()))
                assert_summary(self, panel, language, 0)
        self.assert_no_page_errors()

    def test_systemcheck_no_restart_banner_when_not_fresh_but_all_ready(self):
        """Vorbedingung: Doctor-Objekt ohne Frischergebnis
        (``fresh: false``), ``restart_required: false`` und alle
        Pflichtzeilen erfüllt.

        Aktion: Systemcheck öffnen. Erwartung: Die Zusammenfassung zeigt
        „Alles bereit“ und das Neustart-Banner
        ``[data-nv-systemcheck-restart]`` bleibt unsichtbar — ein fehlender
        Frischlauf allein verlangt keinen Dashboard-Neustart, wenn die
        internen Zeilen bereits alle Pflichtprüfungen erfüllen. Der
        Gegenfall (Banner bei fehlender Pflichtzeile) ist
        ``test_systemcheck_restart_banner_clears_on_fresh_recheck``.
        """
        self.post_language("de")
        rows = [
            doctor_row("cryptography", "Cryptography", True, "required"),
            doctor_row("git", "Git", True, "required"),
        ]
        mock_doctor(self.page, [
            {"entries": rows, "fresh": False, "restart_required": False},
        ])
        self.open_systemcheck()
        panel = self.panel()
        self.wait_until(
            lambda: "Alles bereit" in (panel.inner_text() or ""),
            timeout=15, message="Die Zusammenfassung wechselte nicht auf "
                                "'Alles bereit'")
        assert_summary(self, panel, "de", 0)
        banner = self.page.locator("[data-nv-systemcheck-restart]")
        self.assertTrue(
            banner.count() == 0 or not banner.first.is_visible(),
            "Das Neustart-Banner ist neben 'Alles bereit' sichtbar: "
            + repr(panel.inner_text()))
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

    def assert_header_warning(self, long_label, short_label):
        """Sichtbare Kopfzeilen-Warnung mit exaktem Lang- und Kurzlabel."""
        warning = self.page.locator("[data-nv-sandbox-warning]")
        self.wait_until(
            lambda: warning.count() > 0 and warning.first.is_visible(),
            timeout=15, message="Die Header-Warnung wurde nicht sichtbar")
        self.assertEqual(long_label, warning.first.get_attribute("aria-label"),
                         "Das aria-label der Header-Warnung stimmt nicht")
        self.assertEqual(long_label, warning.first.get_attribute("title"),
                         "Der title der Header-Warnung stimmt nicht")
        label = warning.first.locator("[data-nv-sandbox-label]")
        self.assertEqual(1, label.count(),
                         "Das sichtbare Kurzlabel fehlt an der Warnung")
        self.assertEqual(short_label, (label.first.inner_text() or "").strip(),
                         "Das sichtbare Kurzlabel der Warnung stimmt nicht")
        return warning

    def assert_without_bwrap_blocks(self, language, sudo):
        """GH-494-Blöcke bei Linux ohne bubblewrap (DE/EN, sudo ja/nein).

        Geprüft werden die Konzepte der Blöcke, nicht ein bestimmter
        Wortlaut: Voraussetzungen/Kontakt, praktische Grenzen/Folgen und
        kein user-lokaler/containerbasierter Fallback.
        """
        panel = self.panel()
        panel_text = panel.inner_text() or ""

        def block(selector, name):
            node = panel.locator(selector)
            self.assertEqual(1, node.count(), name + " fehlt")
            self.assertTrue(node.first.is_visible(),
                            name + " ist nicht sichtbar")
            return node.first.inner_text() or ""

        prerequisites = block("[data-nv-sandbox-prerequisites]",
                              "Der Voraussetzungen-Block")
        limits = block("[data-nv-sandbox-limits]", "Der Grenzen-Block")
        fallback = block("[data-nv-sandbox-fallback]",
                         "Die Fallback-Aussage")
        low = {
            "prerequisites": prerequisites.lower(),
            "limits": limits.lower(),
            "fallback": fallback.lower(),
            "panel": panel_text.lower(),
        }
        if language == "de":
            self.assertIn("bubblewrap", low["prerequisites"])
            self.assertIn("sudo", low["prerequisites"])
            self.assertRegex(low["prerequisites"], r"adminrechte|administrator")
            self.assertRegex(low["prerequisites"], r"install|befehl")
            self.assertRegex(low["prerequisites"],
                             r"administratorin|administrator|\bit\b")
            self.assertRegex(low["prerequisites"],
                             r"nicht[^.]{0,50}(aktivierbar|aktiviert werden kann|"
                             r"verfügbar)|kann[^.]*nicht[^.]*aktiv|"
                             r"ohne[^.]{0,60}nicht")
            self.assertRegex(low["limits"],
                             r"ohne sandbox|ohne schreibgrenze|keine schreibgrenze")
            self.assertIn("home", low["limits"])
            self.assertIn("andere", low["limits"])
            self.assertIn(".vibe", low["limits"])
            self.assertIn("schreibgrenze", low["limits"])
            self.assertRegex(low["limits"], r"schreibgrenze|schutz")
            self.assertRegex(low["limits"], r"entfall|wegfall|nicht mehr")
            self.assertRegex(low["limits"], r"läuf|paketprüfung|paketpruefung")
            self.assertIn("lesen", low["limits"])
            self.assertIn("netzwerk", low["limits"])
            self.assertRegex(low["limits"],
                             r"nicht[^.]{0,30}(eingeschränkt|beschränkt|begrenzt)"
                             r"|bleiben erlaubt|bleibt erlaubt")
            self.assertRegex(low["fallback"],
                             r"user-lokal|userlokal|benutzerlokal|user-local")
            self.assertRegex(low["fallback"], r"\bkein\w*\b|\bnicht\b")
            self.assertIn("container", low["fallback"])
            self.assertRegex(low["fallback"], r"fallback|ersatz|alternative")
            self.assertIn("podman", low["fallback"])
            self.assertIn("docker", low["fallback"])
            self.assertRegex(low["fallback"], r"nicht als sandbox|nicht.*als sandbox")
            for text in low.values():
                self.assertNotIn("write boundary", text)
                self.assertNotIn("user-local", text)
                self.assertNotIn("container-based", text)
            if sudo:
                self.assertIn(SUDO_DE, panel_text)
                self.assertNotIn(NO_SUDO_DE, panel_text)
            else:
                self.assertIn(NO_SUDO_DE, panel_text)
                self.assertNotIn(SUDO_DE, panel_text)
        else:
            self.assertIn("bubblewrap", low["prerequisites"])
            self.assertIn("sudo", low["prerequisites"])
            self.assertRegex(low["prerequisites"], r"admin|administrator")
            self.assertRegex(low["prerequisites"], r"install|command")
            self.assertRegex(low["prerequisites"], r"administrator|\bit\b")
            self.assertRegex(low["prerequisites"],
                             r"cannot|can ?not|not activat|no way|unavailable|"
                             r"without[^.]*not")
            self.assertRegex(low["limits"],
                             r"without[^.]*write boundary|no write boundary")
            self.assertIn("home", low["limits"])
            self.assertIn("other", low["limits"])
            self.assertIn(".vibe", low["limits"])
            self.assertRegex(low["limits"],
                             r"no longer|does not apply|gone|removed|dropped|not apply")
            self.assertRegex(low["limits"], r"\bruns?\b|package")
            self.assertRegex(low["limits"], r"read|reading")
            self.assertIn("network", low["limits"])
            self.assertRegex(low["limits"],
                             r"not restricted|unrestricted|not limited|allowed")
            self.assertRegex(low["fallback"], r"user-local|user local")
            self.assertRegex(low["fallback"], r"\bno\b|\bnot\b|unsupported")
            self.assertIn("container", low["fallback"])
            self.assertRegex(low["fallback"], r"fallback|alternative")
            self.assertIn("podman", low["fallback"])
            self.assertIn("docker", low["fallback"])
            self.assertRegex(low["fallback"], r"not[^.]*sandbox")
            for text in low.values():
                for marker in ("schreibgrenze", "adminrechte", "ohne sandbox",
                               "nicht verfügbar", "agenten laufen",
                               "user-lokal", "containerbasiert"):
                    self.assertNotIn(marker, text)
            self.assertNotIn(NO_SUDO_DE, panel_text)
            self.assertNotIn(SUDO_DE, panel_text)
        return prerequisites, limits, fallback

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
        """Vorbedingung: Linux ohne bubblewrap, Distribution fedora, sudo da.

        Aktion: Sicherheitsschritt oeffnen. Erwartung: ein kopierbarer
        Paketbefehl und die erklärende Sandbox-Erklärung sind sichtbar;
        ein Sandbox-Zustand "aus" wird nicht fuer die Plattform gemeldet.
        Die Ansicht erklärt zudem, dass bubblewrap die einzige Sandbox
        ist, nennt den Adminrechte-Hinweis für den Befehl und zeigt den
        Block zum Weiterfahren ohne Sandbox.
        """
        self.post_language("de")
        payload = security_payload(
            bwrap=False, distro="fedora", projects=[], sudo=True,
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
        text = panel.inner_text() or ""
        self.assertIn(self.EXPLANATION_DE, text,
                      "Die Sandbox-Erklärung fehlt")
        self.assertIn("Auf diesem System ist keine Sandbox verfügbar.", text,
                      "Das Banner 'keine Sandbox verfügbar' fehlt")
        self.assertIn(SANDBOX_ONLY_DE, text,
                      "Die Zeile zur einzigen Sandbox fehlt: " + repr(text))
        self.assertIn(SUDO_DE, text,
                      "Der Adminrechte-Hinweis zum Befehl fehlt: " + repr(text))
        self.assertNotIn(NO_SUDO_DE, text,
                         "Mit sudo darf der Keine-Adminrechte-Hinweis nicht "
                         "erscheinen: " + repr(text))
        block = panel.locator("[data-nv-sandbox-no-admin]")
        self.assertEqual(1, block.count(),
                         "Der Block zum Weiterfahren ohne Sandbox fehlt")
        self.assertTrue(block.first.is_visible(),
                        "Der Block zum Weiterfahren ohne Sandbox ist nicht "
                        "sichtbar")
        self.assert_no_page_errors()

    def test_security_linux_without_bwrap_without_sudo_asks_an_admin(self):
        """Vorbedingung: Linux ohne bubblewrap, Konto ohne sudo (DE und EN).

        Aktion: Sicherheitsschritt oeffnen. Erwartung: statt des
        Adminrechte-Hinweises für das eigene Konto steht da, dass der
        Befehl eine Administratorin oder einen Administrator braucht;
        der Block ``[data-nv-sandbox-no-admin]`` erklärt in drei
        Absätzen, was Betrieb ohne Sandbox bedeutet. In EN bleiben die
        deutschen Quelltexte unsichtbar.
        """
        for language in ("de", "en"):
            with self.subTest(language=language):
                self.post_language(language)
                payload = security_payload(
                    bwrap=False, distro="fedora", projects=[], sudo=False,
                    package_command="sudo dnf install -y bubblewrap")
                mock_security(self.page, payload)
                mock_sandbox(self.page)
                self.open_security()
                panel = self.panel()
                self.wait_until(
                    lambda: "sudo dnf install -y bubblewrap"
                    in (panel.inner_text() or ""),
                    timeout=15, message="Die Installationsanleitung fehlt")
                text = panel.inner_text() or ""
                block = panel.locator("[data-nv-sandbox-no-admin]")
                self.assertEqual(
                    1, block.count(),
                    "Der Block zum Weiterfahren ohne Sandbox fehlt")
                self.assertTrue(
                    block.first.is_visible(),
                    "Der Block zum Weiterfahren ohne Sandbox ist nicht "
                    "sichtbar")
                block_text = block.first.inner_text() or ""
                if language == "de":
                    self.assertIn(NO_SUDO_DE, text,
                                  "Der Hinweis für Konten ohne Adminrechte "
                                  "fehlt: " + repr(text))
                    self.assertNotIn(SUDO_DE, text,
                                     "Mit sudo=False darf der Hinweis für "
                                     "Konten mit sudo nicht erscheinen: "
                                     + repr(text))
                    self.assertIn(NO_ADMIN_TITLE_DE, block_text,
                                  "Der Titel des Ohne-Sandbox-Blocks fehlt: "
                                  + repr(block_text))
                    for paragraph in NO_ADMIN_PARAGRAPHS_DE:
                        self.assertIn(paragraph, block_text,
                                      "Ein Absatz des Ohne-Sandbox-Blocks "
                                      "fehlt: " + repr(block_text))
                else:
                    self.assertNotIn(NO_SUDO_DE, text,
                                     "Der DE-Hinweis blieb in EN stehen: "
                                     + repr(text))
                    self.assertNotIn(SANDBOX_ONLY_DE, text,
                                     "Die DE-Zeile zur einzigen Sandbox "
                                     "blieb in EN stehen: " + repr(text))
                    self.assertNotIn(NO_ADMIN_TITLE_DE, block_text,
                                     "Der DE-Titel blieb in EN stehen: "
                                     + repr(block_text))
                    for paragraph in NO_ADMIN_PARAGRAPHS_DE:
                        self.assertNotIn(paragraph, block_text,
                                         "Ein DE-Absatz blieb in EN stehen: "
                                         + repr(block_text))
                    self.assertIn("sandbox", block_text.lower(),
                                  "Der EN-Block erklärt die Sandbox nicht: "
                                  + repr(block_text))
                    self.assertIn("bubblewrap", block_text.lower(),
                                  "Der EN-Block nennt bubblewrap nicht: "
                                  + repr(block_text))
        self.assert_no_page_errors()

    def test_security_linux_without_bwrap_names_prerequisites_limits_and_no_fallback(self):
        """Vorbedingung: Linux ohne bubblewrap, DE/EN, mit und ohne sudo.

        Aktion: Sicherheitsschritt öffnen. Erwartung: zusätzlich zum
        bestehenden Ohne-Sandbox-Block erscheinen sichtbare Blöcke zu
        Voraussetzungen/Kontakt (bubblewrap + Adminrechte/sudo,
        kopierbarer Befehl, Admin/IT ohne eigene Rechte, ohne Adminrechte
        nicht aktivierbar), zu den praktischen Grenzen ohne Sandbox
        (keine Schreibgrenze, Schreiben überall inkl. Home/anderer Projekte/
        .vibe-Dateien, .vibe-Schutz und Schreibgrenze für Läufe/
        Paketprüfung entfallen, Lesen/Netzwerk auch mit Sandbox nicht
        eingeschränkt) und eine klare Aussage, dass es keinen user-lokalen
        oder containerbasierten Fallback gibt (Podman/Docker keine Sandbox).
        Fehlerfall: einer der Blöcke fehlt, die Sudo-Zeile ist falsch oder
        EN zeigt deutsche Quelltexte.
        """
        for language in ("de", "en"):
            for sudo in (True, False):
                with self.subTest(language=language, sudo=sudo):
                    self.post_language(language)
                    payload = security_payload(
                        bwrap=False, distro="fedora", projects=[], sudo=sudo,
                        package_command="sudo dnf install -y bubblewrap")
                    mock_security(self.page, payload)
                    mock_sandbox(self.page)
                    self.open_security()
                    panel = self.panel()
                    self.wait_until(
                        lambda: "sudo dnf install -y bubblewrap"
                        in (panel.inner_text() or ""),
                        timeout=15, message="Die Installationsanleitung fehlt")
                    code = find_code(
                        self.page, "sudo dnf install -y bubblewrap", timeout=10)
                    self.assertTrue(has_copy_button(code),
                                    "Der Paketbefehl hat keinen Kopier-Knopf")
                    self.assert_without_bwrap_blocks(language, sudo)
                    no_admin = panel.locator("[data-nv-sandbox-no-admin]")
                    self.assertEqual(1, no_admin.count(),
                                     "Der bestehende Ohne-Sandbox-Block fehlt")
                    self.assertTrue(no_admin.first.is_visible(),
                                    "Der bestehende Ohne-Sandbox-Block ist "
                                    "nicht sichtbar")
        self.assert_no_page_errors()

    def test_security_unavailable_platforms_are_not_labeled_off(self):
        """Vorbedingung: Windows ohne WSL und macOS (je DE und EN).

        Aktion: Sicherheitsschritt oeffnen. Erwartung: "keine Sandbox
        verfügbar" plus die zwei Zeilen, dass bubblewrap die einzige
        Sandbox ist und wie es unter Windows (WSL) bzw. auf macOS
        weitergeht; die alte Docker/Podman/WSL-Empfehlung steht nicht
        mehr da, und die Plattform wird nie als "aus"/"off" bezeichnet.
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
                    self.assertIn(UNAVAILABLE_ONLY_DE, text,
                                  "Die DE-Zeile zur einzigen Sandbox fehlt: "
                                  + repr(text))
                    self.assertIn(UNAVAILABLE_PLATFORM_DE, text,
                                  "Die DE-Zeile zu Windows/WSL und macOS "
                                  "fehlt: " + repr(text))
                else:
                    self.assertRegex(
                        text, re.compile(r"no\s+sandbox.*available", re.I),
                        "Der EN-Hinweis 'not available' fehlt: " + repr(text))
                    self.assertRegex(
                        text,
                        re.compile(r"bubblewrap[^.\n]*only[^.\n]*sandbox"
                                   r"|only[^.\n]*sandbox[^.\n]*bubblewrap",
                                   re.I),
                        "Die EN-Zeile zur einzigen Sandbox fehlt: "
                        + repr(text))
                    self.assertNotIn(UNAVAILABLE_ONLY_DE, text,
                                     "Die DE-Zeile zur einzigen Sandbox "
                                     "blieb in EN stehen: " + repr(text))
                    self.assertNotIn(UNAVAILABLE_PLATFORM_DE, text,
                                     "Die DE-Zeile zu Windows/macOS blieb "
                                     "in EN stehen: " + repr(text))
                self.assertNotIn("Nutze Docker, Podman oder WSL.", text,
                                 "Die alte Empfehlung steht noch da: "
                                 + repr(text))
                for tool in ("Docker", "Podman", "WSL"):
                    self.assertIn(tool, text,
                                  "Die Empfehlung fehlt: " + tool)
                self.assertEqual(
                    0, panel.locator("[data-nv-sandbox-no-admin]").count(),
                    "Der Ohne-Sandbox-Block gehört nur zu Linux ohne "
                    "bubblewrap: " + platform)
                # GH-494: Grenzen-/Fallback-Aussagen dürfen auch hier
                # sichtbar sein; wenn sie erscheinen, müssen sie sichtbar
                # und in der UI-Sprache sein. Der No-Admin-Block bleibt 0.
                for selector in ("[data-nv-sandbox-limits]",
                                 "[data-nv-sandbox-fallback]"):
                    node = panel.locator(selector)
                    if node.count():
                        self.assertEqual(
                            1, node.count(),
                            selector + " erscheint mehrfach: " + platform)
                        self.assertTrue(
                            node.first.is_visible(),
                            selector + " ist nicht sichtbar: " + platform)
                        node_text = node.first.inner_text() or ""
                        self.assertIn("sandbox", node_text.lower(),
                                      selector + " nennt die Sandbox nicht")
                        if language == "en":
                            self.assertNotIn(
                                "Schreibgrenze", node_text,
                                selector + " zeigt deutschen Text in EN")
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
        """Vorbedingung: Plattform ohne Sandbox (Windows), DE, keine Zustimmung.

        Aktion: Zustimmungs-Haken setzen und wieder entfernen. Erwartung:
        Die Header-Warnung ist bei nicht verfügbarer Plattform dauerhaft
        sichtbar – vor der Zustimmung, danach und nach dem Widerruf – mit
        dem Unavailable-Label (DE „Sandbox nicht verfügbar – Agenten ohne
        Schreibgrenze“ / Kurzlabel „Sandbox nicht verfügbar“); der Widerruf
        nimmt nur die Zustimmung zurück. Der Haken sendet ``acknowledge``
        bzw. ``revoke`` und zeigt einen Zeitstempel. Die Zustimmung ist
        Pflicht: ohne sie bleibt "Weiter" gesperrt und wird erst mit der
        Zustimmung frei, nach dem Widerruf wieder gesperrt.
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
        self.assert_header_warning(
            HEADER_WARNING_UNAVAILABLE_DE, HEADER_LABEL_UNAVAILABLE_DE)
        continue_button = self.page.locator("[data-nv-security-continue]")
        self.assertTrue(continue_button.is_disabled(),
                        "Ohne Zustimmung muss 'Weiter' gesperrt sein")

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
        self.assert_header_warning(
            HEADER_WARNING_UNAVAILABLE_DE, HEADER_LABEL_UNAVAILABLE_DE)
        self.assertIn("2026", panel.inner_text() or "",
                      "Der Zeitstempel der Zustimmung fehlt im Panel")
        self.wait_until(
            lambda: not continue_button.is_disabled(),
            timeout=15,
            message="Mit gespeicherter Zustimmung bleibt 'Weiter' gesperrt")

        consent.uncheck()
        self.wait_until(
            lambda: any(p.get("action") == "revoke" for p in posts),
            timeout=15, message="Das Abhaken sendete keinen revoke-POST: "
            + repr(posts))
        # Widerruf nimmt nur die Zustimmung zurück, nicht den Status:
        # die Warnung bleibt bei nicht verfügbarer Plattform sichtbar.
        self.assert_header_warning(
            HEADER_WARNING_UNAVAILABLE_DE, HEADER_LABEL_UNAVAILABLE_DE)
        self.wait_until(
            lambda: continue_button.is_disabled(),
            timeout=15, message="Nach dem Widerruf muss 'Weiter' wieder gesperrt sein")
        self.assert_no_page_errors()

    def test_sandbox_header_warning_label_names_the_missing_boundary(self):
        """Vorbedingung: verfügbare Plattform (Linux/bwrap), gespeicherte
        Zustimmung ohne aktive Sandbox.

        Aktion: Sicherheitsschritt in DE und EN öffnen. Erwartung: die
        Kopfzeilen-Warnung ist sichtbar, behält die bisherige Beschriftung
        und heißt
        "Keine Sandbox aktiv – Agenten ohne Schreibgrenze" bzw.
        "No sandbox active – agents without a write boundary" — nicht
        mehr nur "Sandbox-Warnung".
        """
        for language, expected, short in (
                ("de", HEADER_WARNING_DE, HEADER_LABEL_DE),
                ("en", HEADER_WARNING_EN, HEADER_LABEL_EN)):
            with self.subTest(language=language):
                self.post_language(language)
                payload = security_payload(
                    projects=[{"name": "alpha", "sandbox": "off"}],
                    acknowledged=ACK_TIME)
                mock_security(self.page, payload)
                mock_sandbox(self.page)
                self.open_security()
                self.assert_header_warning(expected, short)
        self.assert_no_page_errors()

    def test_sandbox_header_warning_unavailable_is_visible_without_consent(self):
        """Vorbedingung: Plattform nicht verfügbar (Windows bzw. Linux ohne
        bubblewrap), keine Zustimmung, DE und EN.

        Aktion: Sicherheitsschritt öffnen. Erwartung: die Warnung ist
        bereits ohne Zustimmung sichtbar, heißt exakt
        "Sandbox nicht verfügbar – Agenten ohne Schreibgrenze" bzw.
        "Sandbox not available – agents without a write boundary" und
        trägt das Kurzlabel "Sandbox nicht verfügbar"/"Sandbox not
        available"; "Weiter" bleibt ohne Zustimmung gesperrt.
        Fehlerfall: die Warnung erscheint erst nach der Zustimmung oder
        behält die allgemeine Keine-Sandbox-Beschriftung.
        """
        cases = (
            ("de", "windows", security_payload(
                platform="windows", wsl=False, bwrap=False, projects=[],
                acknowledged=None),
             HEADER_WARNING_UNAVAILABLE_DE, HEADER_LABEL_UNAVAILABLE_DE),
            ("en", "windows", security_payload(
                platform="windows", wsl=False, bwrap=False, projects=[],
                acknowledged=None),
             HEADER_WARNING_UNAVAILABLE_EN, HEADER_LABEL_UNAVAILABLE_EN),
            ("de", "linux_no_bwrap", security_payload(
                bwrap=False, distro="fedora", projects=[], acknowledged=None,
                sudo=False),
             HEADER_WARNING_UNAVAILABLE_DE, HEADER_LABEL_UNAVAILABLE_DE),
        )
        for language, label, payload, long_label, short_label in cases:
            with self.subTest(language=language, platform=label):
                self.post_language(language)
                mock_security(self.page, payload)
                mock_sandbox(self.page)
                self.open_security()
                panel = self.panel()
                self.wait_until(
                    lambda: "Sandbox" in (panel.inner_text() or ""),
                    timeout=15, message="Der Sicherheitsschritt blieb leer")
                self.assert_header_warning(long_label, short_label)
                continue_button = self.page.locator(
                    "[data-nv-security-continue]")
                self.assertTrue(
                    continue_button.is_disabled(),
                    "Ohne Zustimmung darf 'Weiter' nicht frei sein")
        self.assert_no_page_errors()

    def test_finish_shows_permanent_sandbox_unavailable_status(self):
        """Vorbedingung: Security-Schritt in ``/api/setup`` meldet
        ``params.available is False`` – einmal erledigt/bestätigt
        (``security_unavailable_acknowledged``), einmal wartend ohne
        Zustimmung (``security_no_sandbox``), DE und EN.

        Aktion: Finish-Schritt öffnen und den Statusblock lesen; danach
        seinen Sprung zum Sicherheitsschritt auslösen. Erwartung: ein
        sichtbarer Block ``[data-nv-finish-sandbox-unavailable]`` mit
        ausdrücklichem „Sandbox nicht verfügbar“ / „Sandbox not available“,
        der Folge „Agenten laufen ohne Schreibgrenze“ und einem Sprung,
        der genau den Sicherheitsschritt öffnet – unabhängig von der
        Zustimmung und auch im erledigten Zustand. EN zeigt keine
        deutschen Reste. Fehlerfall: der Status verschwindet mit done/
        Zustimmung oder steht nur in der Fehlstellenliste.
        """
        unavailable_ack = {
            "state": "done",
            "code": "security_unavailable_acknowledged",
            "params": {"state": "linux_no_bwrap", "available": False},
            "message": (
                "Sandbox nicht verfügbar: Agenten laufen ohne "
                "Schreibgrenze; die Zustimmung ist gespeichert."),
            "hint": "", "updated": ACK_TIME,
        }
        unavailable_waiting = {
            "state": "waiting",
            "code": "security_no_sandbox",
            "params": {"state": "linux_no_bwrap", "available": False},
            "message": "Auf diesem System ist keine Sandbox verfügbar.",
            "hint": (
                "Die Sandbox braucht das Paket bubblewrap und Adminrechte "
                "(sudo). Lass bubblewrap von einer Administratorin, einem "
                "Administrator oder eurer IT installieren oder bestätige "
                "den Betrieb ohne Sandbox."),
            "updated": None,
        }
        cases = (
            ("de_done_ack", "de", unavailable_ack),
            ("de_waiting", "de", unavailable_waiting),
            ("en_done_ack", "en", unavailable_ack),
        )
        for label, language, security_step in cases:
            with self.subTest(case=label):
                self.post_language(language)
                mock_setup_sync(self.page, finish_setup_payload(security_step))
                mock_security(self.page, security_payload(
                    bwrap=False, distro="fedora", projects=[], sudo=False))
                mock_sandbox(self.page)
                self.open_setup()
                self.select_step("finish")
                block = find_visible(
                    self.page, "[data-nv-finish-sandbox-unavailable]",
                    timeout=15)
                self.assertEqual(
                    1, self.page.locator(
                        "[data-nv-finish-sandbox-unavailable]").count(),
                    "Der Finish-Sandbox-Statusblock fehlt oder ist mehrfach")
                text = block.inner_text() or ""
                if language == "de":
                    self.assertIn(HEADER_LABEL_UNAVAILABLE_DE, text,
                                  "Der DE-Status ‚Sandbox nicht verfügbar‘ "
                                  "fehlt: " + repr(text))
                    self.assertRegex(
                        text.lower(),
                        r"agenten[^.\n]*ohne schreibgrenze|ohne schreibgrenze")
                else:
                    self.assertIn(HEADER_LABEL_UNAVAILABLE_EN, text,
                                  "Der EN-Status ‚Sandbox not available‘ "
                                  "fehlt: " + repr(text))
                    self.assertRegex(
                        text.lower(),
                        r"agents?[^.\n]*without[^.\n]*write boundary"
                        r"|without a write boundary")
                    self.assertNotIn(HEADER_LABEL_UNAVAILABLE_DE, text,
                                     "Der DE-Status blieb in EN stehen: "
                                     + repr(text))
                    self.assertNotIn("Schreibgrenze", text,
                                     "Deutscher Text blieb in EN stehen: "
                                     + repr(text))
                controls = block.locator("button,a,[role='button']")
                jump = None
                for index in range(controls.count()):
                    if controls.nth(index).is_visible():
                        jump = controls.nth(index)
                        break
                self.assertIsNotNone(
                    jump, "Der Statusblock hat keinen Sprung zum "
                          "Sicherheitsschritt: " + repr(text))
                jump.click()
                self.wait_until(
                    lambda: self.page.locator(
                        "[role='tab'][data-nv-step='security']"
                        "[aria-selected='true']").count() > 0,
                    timeout=15,
                    message="Der Sprung öffnete nicht den Sicherheitsschritt")
        self.assert_no_page_errors()

    def test_finish_without_unavailable_sandbox_shows_no_status_block(self):
        """Vorbedingung: Security-Schritt verfügbar/erledigt
        (``params.available is True``, ``security_ok``).

        Aktion: Finish-Schritt öffnen. Erwartung: der Finish-Panel ist
        gerendert, aber kein ``[data-nv-finish-sandbox-unavailable]``-Block
        erscheint. Fehlerfall: der Unavailable-Block steht auch bei
        verfügbarer Sandbox.
        """
        self.post_language("de")
        security_step = {
            "state": "done", "code": "security_ok",
            "params": {"state": "linux_bwrap", "available": True,
                       "projects": ["alpha"]},
            "message": "Die Sandbox ist für mindestens ein Projekt eingeschaltet.",
            "hint": "", "updated": ACK_TIME,
        }
        mock_setup_sync(self.page, finish_setup_payload(security_step))
        mock_security(self.page, security_payload(
            projects=[{"name": "alpha", "sandbox": "on"}]))
        mock_sandbox(self.page)
        self.open_setup()
        self.select_step("finish")
        finish = find_visible(self.page, "[data-nv-finish]", timeout=15)
        self.assertIn("Fertig", finish.inner_text() or "")
        self.assertEqual(
            0, self.page.locator(
                "[data-nv-finish-sandbox-unavailable]").count(),
            "Bei verfügbarer Sandbox darf kein Unavailable-Block erscheinen")
        self.assert_no_page_errors()

    def test_security_shows_availability_and_an_expandable_help(self):
        """Vorbedingung: Linux mit bubblewrap, DE und EN.

        Aktion: Sicherheitsschritt oeffnen und die Hilfe aufklappen. Erwartung:
        die Verfuegbarkeitszeile erscheint statt eines "nicht verfuegbar"-
        Banners; die Hilfe ist ein zugeklapptes <details> mit der Ueberschrift
        "Mehr über die Sandbox" und nennt Schreibgrenze, unbeschraenktes
        Lesen, Netzwerk, das schreibgeschuetzte .vibe und die Grenze der
        Isolation in beiden Sprachen.
        """
        for language in ("de", "en"):
            with self.subTest(language=language):
                self.post_language(language)
                mock_security(self.page, security_payload(
                    projects=[{"name": "alpha", "sandbox": "off"}]))
                mock_sandbox(self.page)
                self.open_security()
                panel = self.panel()

                find_visible(self.page, "[data-nv-sandbox-available]")
                self.assertEqual(
                    0, panel.locator("[data-nv-sandbox-unavailable]").count(),
                    "Die verfuegbare Sandbox zeigt kein 'nicht verfuegbar'-Banner")
                self.assertEqual(
                    0, panel.locator("[data-nv-sandbox-guide]").count(),
                    "Mit bubblewrap braucht es keine Installationsanleitung")
                self.assertEqual(
                    0, panel.locator("[data-nv-sandbox-no-admin]").count(),
                    "Mit bubblewrap braucht es keinen Ohne-Sandbox-Block")

                help_node = panel.locator("[data-nv-sandbox-help]")
                self.assertEqual(1, help_node.count(), "Die Hilfe fehlt")
                self.assertEqual(
                    "DETAILS", help_node.evaluate("node => node.tagName"),
                    "Die Hilfe muss aufklappbar sein")
                self.assertFalse(help_node.evaluate("node => node.open"),
                                 "Die Hilfe ist ohne Zutun bereits aufgeklappt")
                summary = panel.locator("[data-nv-sandbox-help] summary")
                self.assertEqual(1, summary.count(),
                                 "Die Hilfe braucht eine Zusammenfassung")
                summary_text = summary.inner_text() or ""
                if language == "de":
                    self.assertIn(HELP_SUMMARY_DE, summary_text)
                else:
                    self.assertRegex(summary_text.lower(), r"sandbox",
                                     "Die EN-Ueberschrift nennt die Sandbox nicht")
                    self.assertNotIn(HELP_SUMMARY_DE, summary_text,
                                     "Die Ueberschrift wurde nicht uebersetzt")

                summary.click()
                self.wait_until(
                    lambda: help_node.evaluate("node => node.open"),
                    timeout=10, message="Die Hilfe laesst sich nicht aufklappen")
                text = (help_node.inner_text() or "").lower()
                for phrase in (HELP_INSIGHTS_DE if language == "de"
                               else HELP_INSIGHTS_EN):
                    self.assertIn(phrase, text,
                                  "Der Hinweis fehlt in der Hilfe: " + phrase)
        self.assert_no_page_errors()

    def test_security_global_toggle_switches_all_projects(self):
        """Vorbedingung: Linux mit bwrap, zwei Projekte ohne Sandbox.

        Aktion: globalen Schalter setzen und wieder entfernen. Erwartung: der
        Schalter ist ein Kaestchen mit der Beschriftung "Sandbox für alle
        Projekte einschalten", sendet ``sandbox_all`` mit dem neuen Zustand und
        zeigt nach der Antwort alle Projekte eingeschaltet.
        """
        self.post_language("de")
        posts = mock_security(self.page, security_payload(
            projects=[{"name": "alpha", "sandbox": "off", "state": "off"},
                      {"name": "beta", "sandbox": "off", "state": "off"}]))
        mock_sandbox(self.page)
        self.open_security()
        panel = self.panel()
        self.wait_until(
            lambda: all(name in (panel.inner_text() or "")
                        for name in ("alpha", "beta")),
            timeout=15, message="Die Projektliste fehlt im Sicherheitsschritt")

        toggle = find_visible(self.page, "[data-nv-sandbox-all]")
        self.assertEqual("checkbox", toggle.get_attribute("type"),
                         "Der globale Schalter ist kein Kaestchen")
        self.assertIn(TOGGLE_DE, panel.inner_text() or "",
                      "Die Beschriftung des globalen Schalters fehlt")
        self.assertFalse(toggle.is_checked(),
                         "Der globale Schalter ist ohne Sandbox vorab gesetzt")
        self.assertFalse(toggle.is_disabled())

        toggle.check()
        self.wait_until(
            lambda: any(post.get("action") == "sandbox_all"
                        and post.get("enabled") is True for post in posts),
            timeout=15, message="Der globale Schalter sendete kein sandbox_all: "
            + repr(posts))
        self.wait_until(
            lambda: toggle.is_checked(),
            timeout=15, message="Der Schalter bleibt nach dem Einschalten ungesetzt")
        self.assertIn("eingeschaltet", panel.inner_text() or "",
                      "Die Projekte zeigen nach dem Einschalten keinen Schutz")

        toggle.uncheck()
        self.wait_until(
            lambda: any(post.get("action") == "sandbox_all"
                        and post.get("enabled") is False for post in posts),
            timeout=15, message="Das Ausschalten sendete kein sandbox_all: "
            + repr(posts))
        self.wait_until(
            lambda: not toggle.is_checked(),
            timeout=15, message="Der Schalter bleibt nach dem Ausschalten gesetzt")
        self.assert_no_page_errors()

    def test_security_global_toggle_is_disabled_without_platform_or_projects(self):
        """Vorbedingung: Windows ohne WSL sowie Linux ohne Projekte.

        Aktion: Sicherheitsschritt oeffnen. Erwartung: der globale Schalter ist
        vorhanden, aber deaktiviert, weil die Plattform keine Sandbox bietet
        oder es kein Projekt zu schalten gibt.
        """
        cases = (
            ("windows", security_payload(
                platform="windows", wsl=False, bwrap=False,
                projects=[{"name": "alpha", "sandbox": "off"}])),
            ("linux_ohne_projekte", security_payload(projects=[])),
        )
        for label, payload in cases:
            with self.subTest(case=label):
                self.post_language("de")
                mock_security(self.page, payload)
                mock_sandbox(self.page)
                self.open_security()
                panel = self.panel()
                self.wait_until(
                    lambda: "Sandbox" in (panel.inner_text() or ""),
                    timeout=15, message="Der Sicherheitsschritt blieb leer")
                toggle = find_visible(self.page, "[data-nv-sandbox-all]")
                self.assertTrue(
                    toggle.is_disabled(),
                    "Ohne Plattform oder Projekt darf der globale Schalter "
                    "nicht bedienbar sein: " + label)
        self.assert_no_page_errors()

    def test_security_consent_is_required_before_continuing(self):
        """Vorbedingung: keine Sandbox verfuegbar, keine Zustimmung, DE und EN.

        Aktion: Sicherheitsschritt oeffnen und die Zustimmung setzen. Erwartung:
        der Hinweis "Zustimmung erforderlich, um fortzufahren." (EN uebersetzt)
        und der Haken sind sichtbar, "Weiter" ist gesperrt, bis die Zustimmung
        gespeichert ist; danach ist der Knopf frei.
        """
        for language in ("de", "en"):
            with self.subTest(language=language):
                self.post_language(language)
                posts = mock_security(self.page, security_payload(
                    platform="windows", wsl=False, bwrap=False, projects=[],
                    acknowledged=None))
                mock_sandbox(self.page)
                self.open_security()
                panel = self.panel()
                self.wait_until(
                    lambda: "Sandbox" in (panel.inner_text() or ""),
                    timeout=15, message="Der Sicherheitsschritt blieb leer")
                hint = find_visible(self.page, "[data-nv-sandbox-consent-required]")
                consent = find_visible(self.page, "[data-nv-sandbox-consent]")
                continue_button = self.page.locator("[data-nv-security-continue]")

                self.assertFalse(consent.is_checked())
                self.assertTrue(continue_button.is_disabled(),
                                "Ohne Zustimmung darf 'Weiter' nicht frei sein")
                if language == "de":
                    self.assertIn(CONSENT_REQUIRED_DE, panel.inner_text() or "",
                                  "Der Pflicht-Hinweis fehlt")
                else:
                    hint_text = hint.inner_text() or ""
                    self.assertRegex(
                        hint_text.lower(),
                        r"(consent|agreement).*(required|needed)"
                        r"|(required|needed).*(consent|agreement|continue)",
                        "Der EN-Pflicht-Hinweis fehlt: " + repr(hint_text))
                    self.assertNotIn(CONSENT_REQUIRED_DE, hint_text,
                                     "Der Hinweis wurde nicht uebersetzt")

                consent.check()
                self.wait_until(
                    lambda: any(post.get("action") == "acknowledge"
                                for post in posts),
                    timeout=15, message="Die Zustimmung wurde nicht gespeichert")
                self.wait_until(
                    lambda: not continue_button.is_disabled(),
                    timeout=15,
                    message="Mit gespeicherter Zustimmung bleibt 'Weiter' gesperrt")
        self.assert_no_page_errors()

    def test_security_continue_is_free_when_all_projects_are_sandboxed(self):
        """Vorbedingung: Linux mit bwrap, das einzige Projekt ist geschuetzt.

        Aktion: Sicherheitsschritt oeffnen. Erwartung: keine Zustimmung
        erforderlich, also kein Haken und kein Pflicht-Hinweis; "Weiter" ist
        sofort frei und der globale Schalter zeigt den geschuetzten Zustand.
        """
        self.post_language("de")
        mock_security(self.page, security_payload(
            projects=[{"name": "alpha", "sandbox": "on"}]))
        mock_sandbox(self.page)
        self.open_security()
        panel = self.panel()
        self.wait_until(
            lambda: "alpha" in (panel.inner_text() or ""),
            timeout=15, message="Das Projekt fehlt im Sicherheitsschritt")

        self.assertEqual(
            0, panel.locator("[data-nv-sandbox-consent]").count(),
            "Sind alle Projekte geschuetzt, entfaellt die Zustimmung")
        self.assertEqual(
            0, panel.locator("[data-nv-sandbox-consent-required]").count())
        self.assertFalse(
            self.page.locator("[data-nv-security-continue]").is_disabled(),
            "'Weiter' muss ohne Pflicht-Zustimmung frei sein")
        toggle = find_visible(self.page, "[data-nv-sandbox-all]")
        self.assertTrue(toggle.is_checked(),
                        "Der globale Schalter zeigt den geschuetzten Zustand nicht")
        self.assert_no_page_errors()

    def test_security_install_guide_only_appears_on_linux_without_bwrap(self):
        """Vorbedingung: Linux ohne bwrap, Windows ohne WSL und macOS.

        Aktion: Sicherheitsschritt oeffnen. Erwartung: nur Linux ohne bwrap
        zeigt die Anleitung mit kopierbarem Befehl; Windows und macOS zeigen
        sie nicht und nennen auch keinen Installationsbefehl.
        """
        cases = (
            ("linux_no_bwrap", security_payload(
                bwrap=False, distro="fedora", projects=[],
                package_command="sudo dnf install -y bubblewrap")),
            ("windows", security_payload(
                platform="windows", wsl=False, bwrap=False, projects=[],
                distro="fedora")),
            ("macos", security_payload(
                platform="macos", bwrap=False, projects=[], distro="fedora")),
        )
        for label, payload in cases:
            with self.subTest(case=label):
                self.post_language("de")
                mock_security(self.page, payload)
                mock_sandbox(self.page)
                self.open_security()
                panel = self.panel()
                self.wait_until(
                    lambda: "Sandbox" in (panel.inner_text() or ""),
                    timeout=15, message="Der Sicherheitsschritt blieb leer")
                self.assertEqual(
                    0, panel.locator("[data-nv-sandbox-available]").count(),
                    "Ohne verfuegbare Sandbox darf keine Verfuegbarkeitszeile "
                    "erscheinen: " + label)
                guide = panel.locator("[data-nv-sandbox-guide]")
                if label == "linux_no_bwrap":
                    self.assertEqual(1, guide.count(),
                                     "Die Installationsanleitung fehlt")
                    self.assertEqual(
                        1, panel.locator("[data-nv-sandbox-no-admin]").count(),
                        "Nur Linux ohne bubblewrap zeigt den "
                        "Ohne-Sandbox-Block")
                    code = find_code(self.page, "sudo dnf install -y bubblewrap")
                    self.assertTrue(has_copy_button(code),
                                    "Der Befehl ist nicht kopierbar")
                else:
                    self.assertEqual(
                        0, panel.locator("[data-nv-sandbox-no-admin]").count(),
                        "Nur Linux ohne bubblewrap zeigt den "
                        "Ohne-Sandbox-Block: " + label)
                    self.assertEqual(
                        0, guide.count(),
                        "Nur Linux ohne bubblewrap zeigt eine Anleitung: " + label)
                    self.assertNotIn(
                        "sudo dnf install -y bubblewrap", panel.inner_text() or "",
                        "Ohne Linux/bubblewrap darf kein Paketbefehl erscheinen")
        self.assert_no_page_errors()

    def test_security_layout_at_390px_in_de_and_en(self):
        """Vorbedingung: Viewport 390 x 844 px, zwei Projekte, DE und EN.

        Aktion: Sicherheitsschritt oeffnen und die Hilfe aufklappen. Erwartung:
        Erklaerung, Projektauswahl, globaler Schalter, Hilfe und Zustimmung
        bleiben sichtbar und scrollen nicht horizontal.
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
                find_visible(self.page, "[data-nv-sandbox-all]")
                find_visible(self.page, "[data-nv-sandbox-consent]")
                help_node = panel.locator("[data-nv-sandbox-help]")
                self.assertEqual(1, help_node.count(),
                                 "Die Hilfe fehlt in " + language)
                if not help_node.evaluate("node => node.open"):
                    help_node.locator("summary").click()
                self.assert_no_page_errors()
                assert_no_horizontal_scroll(self, language)
        self.assert_no_page_errors()


if __name__ == "__main__":
    unittest.main()
