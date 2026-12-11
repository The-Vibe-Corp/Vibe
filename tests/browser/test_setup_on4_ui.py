"""GH-292 (ON-4): Browserabnahme von Entwicklungsordner, erstem Projekt,
erstem Arbeitspaket und Run-Start im Erststart-Assistenten.

Der Test nutzt dieselbe isolierte vibe-web-Instanz wie ``test_setup_ui``
(temporaeres VIBE/HOME, Attrappen-opencode, eigener Port). Es gibt keine
echten Modell-, Run- oder Netzwerkaufrufe: ``POST /api/run`` wird fuer den
Erfolgsfall ueber ``page.route`` beantwortet. Die Datei-Pruefsummen des
Entwicklungsordners werden vor und nach add/scan/remove verglichen.

Aufruf: python3 -m unittest tests.browser.test_setup_on4_ui -v
"""

import hashlib
import json
import re
import shutil
import unittest

from tests.browser import test_setup_ui as setup_ui


class _GH292SetupBase(setup_ui.SetupUIBase):
    """Isolierte Instanz wie ``SetupUIBase``, aber ohne die geerbten ON-1/ON-2-
    Faelle: dieses Modul enthaelt ausschliesslich die neuen ON-4-Pruefungen."""

    test_00_fresh_install_redirects_to_setup_only_once = None
    test_created_project_marks_step_five_done_on_reopen = None
    test_language_switch_changes_visible_texts_and_keeps_progress = None
    test_no_horizontal_page_scroll_at_390px_in_de_and_en = None
    test_opencode_version_is_detected_and_run_stays_disabled_without_access = None
    test_six_tabs_keyboard_navigation_and_visible_focus = None
    test_skipped_step_is_visible_and_survives_reload = None

    def setUp(self):
        super().setUp()
        # Ein vorheriger Fall darf weder einen Entwicklungsordner noch eines
        # seiner Projekte im gemeinsamen temporären VIBE hinterlassen.
        self.remove_root(str(self.sample_dir()))
        for path in self.root.iterdir():
            if path.is_dir() and path.name.startswith("on4"):
                shutil.rmtree(path)
        self.wait_server(
            lambda data: setup_ui.step_state(data, "project") != "done",
            timeout=15, message="Der Projekt-Cache wurde nicht geleert")

    def sample_dir(self):
        return self.root / "sample-dev"

    def panel(self):
        return self.page.locator("[role='tabpanel'][data-nv-setup-panel]")

    def open_step(self, step, language=None):
        if language:
            self.post_language(language)
        self.open_setup()
        self.select_step(step)
        return self.panel()

    def remove_root(self, path):
        return self.request(
            "POST", "/api/roots", {"action": "remove", "path": path},
            self.token)

    def prepare_opencode_ready(self):
        """Bringt die Attrappe in Zustand F (Zugang + freies Modell)."""
        self.ready_marker.write_text("ready", encoding="utf-8")
        self.auth_marker.write_text("ready", encoding="utf-8")
        status, body = self.request(
            "POST", "/api/setup/opencode",
            {"action": "select_model", "model": setup_ui.OC_FREE_MODEL},
            self.token)
        self.assertEqual(200, status, body)
        self.assertEqual("F", json.loads(body)["state"]["state"])


def checksums(folder):
    """SHA-256 aller Dateien unter ``folder``, relativ zum Ordner."""
    out = {}
    for path in sorted(folder.rglob("*")):
        if path.is_file():
            out[str(path.relative_to(folder))] = hashlib.sha256(
                path.read_bytes()).hexdigest()
    return out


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


# ---------------------------------------------------------------------------
# Schritt 4: Entwicklungsordner
# ---------------------------------------------------------------------------

class WorkspaceStepUITest(_GH292SetupBase):
    """Der Entwicklungsordner-Neu aufnahme veraendert keine Projektdateien."""

    def sample_folder(self):
        sample = self.sample_dir()
        if sample.exists():
            shutil.rmtree(sample)
        project = sample / "sampleproj"
        (project / ".git").mkdir(parents=True)
        (project / ".vibe").mkdir(parents=True)
        (project / ".vibe" / "project.env").write_text(
            "TYPE=generic\n", encoding="utf-8")
        (project / "README.md").write_text("# sample\n", encoding="utf-8")
        (sample / "sentinel.txt").write_text("unveraendert\n", encoding="utf-8")
        return sample

    def test_workspace_explanation_and_example_path_are_visible_in_de_and_en(self):
        """Vorbedingung: 390 x 844 px, DE und EN.

        Aktion: Schritt Entwicklungsordner oeffnen. Erwartung: die
        Alltagserklaerung und der Beispielpfad des Betriebssystems sind
        sichtbar. Fehlerfall: einer der beiden Texte fehlt oder läuft aus dem
        Viewport.
        """
        self.page.set_viewport_size({"width": 390, "height": 844})
        cases = (
            ("de", "Vibe sucht dort nach Git-Projekten", "Beispiel"),
            ("en", "Vibe looks there for Git projects", "Example"),
        )
        for language, explanation, prefix in cases:
            with self.subTest(language=language):
                panel = self.open_step("workspace", language=language)
                note = panel.locator("[data-nv-workspace-explanation]")
                note.wait_for(state="visible", timeout=20000)
                self.assertIn(explanation, note.inner_text() or "",
                              "Die Erklaerung fehlt in " + language)
                example = panel.locator("[data-nv-workspace-example]")
                example.wait_for(state="visible", timeout=20000)
                text = example.inner_text() or ""
                self.assertIn(prefix, text,
                              "Der Beispielpfad fehlt in " + language)
                self.assertIn("Entwicklung", text,
                              "Der OS-Beispielpfad fehlt: " + repr(text))
                assert_no_horizontal_scroll(self, language)
        self.assert_no_page_errors()

    def test_workspace_add_scan_remove_keeps_all_checksums(self):
        """Vorbedingung: Beispielordner mit Git-Projekt und Dateien.

        Aktion: Ordner per UI hinzufuegen, neu einlesen und entfernen.
        Erwartung: jede SHA-256-Pruefsumme ist unveraendert; der Ordner
        verschwindet aus der Liste. Fehlerfall: add/scan/remove schreibt oder
        loescht eine Datei im Entwicklungsordner.
        """
        sample = self.sample_folder()
        before = checksums(sample)
        self.assertTrue(before, "Vorbedingung: keine Dateien im Beispielordner")

        panel = self.open_step("workspace", language="en")
        panel.locator("[data-nv-workspace-input]").fill(str(sample))
        panel.locator("[data-nv-workspace-add]").click()
        row = panel.locator("[data-nv-workspace-root='%s']" % str(sample))
        self.wait_until(
            lambda: row.count() == 1,
            timeout=20, message="Der Ordner wurde nicht als Root eingetragen")

        scan = panel.locator("[data-nv-workspace-scan]")
        with self.page.expect_response(
                lambda response: response.request.method == "POST"
                and response.url.endswith("/api/roots"), timeout=20000):
            scan.click()
        self.wait_until(
            lambda: not scan.is_disabled(),
            timeout=20, message="Neu einlesen blieb haengen")

        row.locator("[data-nv-workspace-remove]").click()
        self.wait_until(
            lambda: row.count() == 0,
            timeout=20, message="Der Ordner blieb nach Entfernen in der Liste")
        self.assertEqual(before, checksums(sample),
                         "add/scan/remove hat Dateien veraendert oder geloescht")
        self.assert_no_page_errors()

    def test_workspace_too_broad_path_shows_error_naming_the_path(self):
        """Vorbedingung: temporaeres HOME als ueberbreiter Pfad, DE und EN.

        Aktion: HOME als Entwicklungsordner hinzufuegen. Erwartung: eine
        deutliche Fehlermeldung mit dem abgelehnten Pfad; es wird kein Root
        eingetragen. Fehlerfall: der Pfad wird stillschweigend akzeptiert.
        """
        home = str(self.root / "home")
        for language in ("de", "en"):
            with self.subTest(language=language):
                panel = self.open_step("workspace", language=language)
                panel.locator("[data-nv-workspace-input]").fill(home)
                panel.locator("[data-nv-workspace-add]").click()
                error = panel.locator("[data-nv-workspace-error]")
                self.wait_until(
                    lambda: error.is_visible()
                    and home in (error.inner_text() or ""),
                    timeout=20,
                    message="Der zu breite Pfad wurde nicht mit Pfad benannt: "
                    + repr(error.inner_text() if error.count() else ""))
                rows = panel.locator("[data-nv-workspace-root='%s']" % home)
                self.assertEqual(0, rows.count(),
                                 "Der zu breite Pfad wurde eingetragen")
        self.assert_no_page_errors()


# ---------------------------------------------------------------------------
# Schritt 5: Erstes Projekt
# ---------------------------------------------------------------------------

class ProjectStepUITest(_GH292SetupBase):
    """Namenspruefung, Projekterzeugung und Assistenten-Fortschritt."""

    def test_project_invalid_name_shows_inline_error_without_request(self):
        """Vorbedingung: Schritt Erstes Projekt, DE und EN.

        Aktion: ungueltigen Namen eingeben und "Projekt anlegen" klicken.
        Erwartung: Inline-Fehler mit Namensregel, aria-invalid, kein POST
        /api/new. Fehlerfall: die Oberfläche sendet dennoch einen Antrag.
        """
        posts = []
        self.page.on("request", lambda request: posts.append(request)
                     if request.method == "POST"
                     and request.url.endswith("/api/new") else None)
        for language, word in (("de", "erlaubt"), ("en", "allowed")):
            with self.subTest(language=language):
                panel = self.open_step("project", language=language)
                field = panel.locator("[data-nv-project-name]")
                field.fill("Ungueltiger Name!")
                field.press("Tab")
                error = panel.locator("[data-nv-project-name-error]")
                self.wait_until(
                    lambda: error.is_visible()
                    and word in (error.inner_text() or "").lower(),
                    timeout=15,
                    message="Die Namensregel fehlt in " + language
                    + ": " + repr(error.inner_text() if error.count() else ""))
                self.assertEqual("true", field.get_attribute("aria-invalid"))
                panel.locator("[data-nv-project-create]").click()
                self.page.wait_for_timeout(300)
                self.assertEqual([], posts,
                                 "Bei ungueltigem Namen wurde /api/new gerufen")
        self.assert_no_page_errors()

    def test_project_valid_name_and_type_creates_and_shows_progress(self):
        """Vorbedingung: Schritt Erstes Projekt, DE und EN.

        Aktion: gueltigen Namen und Typ waehlen und anlegen. Erwartung: das
        Projekt entsteht im temporaeren VIBE, die Ansicht landet auf
        ``#/project/<name>/assistant`` und der Fortschritt zeigt
        ``\\d+/6 (Pflichtschritte|required steps)``.
        """
        for language, name in (("de", "on4projekt"), ("en", "on4project")):
            with self.subTest(language=language):
                panel = self.open_step("project", language=language)
                field = panel.locator("[data-nv-project-name]")
                field.fill(name)
                types = panel.locator("[data-nv-project-type] option")
                self.assertGreater(types.count(), 0,
                                   "Es sind keine Projekttypen vorhanden")
                panel.locator("[data-nv-project-type]").select_option("generic")
                description = panel.locator(
                    "[data-nv-project-type-description]")
                self.assertTrue((description.inner_text() or "").strip(),
                                "Die Typbeschreibung fehlt in " + language)
                panel.locator("[data-nv-project-create]").click()
                self.wait_until(
                    lambda: "#/project/%s/assistant" % name in self.page.url,
                    timeout=20, message="Die Ansicht navigierte nicht zum Assistenten")
                main = self.page.locator(
                    "main#nv-main[data-nv-view='project']")
                main.wait_for(state="visible", timeout=25000)
                progress = main.locator("[data-nv-guide-progress]")
                progress.wait_for(state="visible", timeout=20000)
                self.assertRegex(
                    progress.inner_text() or "",
                    re.compile(r"\d+/6\s+(Pflichtschritte|required steps)",
                               re.I),
                    "Der F9-Fortschritt entspricht nicht dem ON-4-Vertrag: "
                    + repr(progress.inner_text()))
                self.assertTrue(
                    (self.root / name / ".vibe" / "project.env").exists(),
                    "Das Projekt wurde nicht angelegt")
        self.assert_no_page_errors()


# ---------------------------------------------------------------------------
# Schritt 6: Erstes Arbeitspaket
# ---------------------------------------------------------------------------

class PackageStepUITest(_GH292SetupBase):
    """Vorlage, freies Umschreiben und Ticket mit Status ``open``."""

    def test_package_template_edit_save_creates_one_open_ticket_with_id(self):
        """Vorbedingung: ein Projekt, Schritt Erstes Arbeitspaket, EN.

        Aktion: Projekt waehlen, Vorlage einsetzen, Titel/Ziel/Kriterien
        frei umschreiben und speichern. Erwartung: genau ein Ticket mit
        ``state="open"``, dem eingegebenen Titel und einer Beschreibung mit
        Ziel und jedem Kriterium; die vergebene ID wird angezeigt.
        """
        name = "on4package"
        self.create_project_on_disk(name, with_verify=False)
        panel = self.open_step("package", language="en")
        project = panel.locator("[data-nv-package-project]")
        project.wait_for(state="visible", timeout=20000)
        self.assertEqual(name, project.input_value())

        panel.locator("[data-nv-package-template]").click()
        title_field = panel.locator("[data-nv-package-title]")
        self.wait_until(
            lambda: bool(title_field.input_value()),
            timeout=10, message="Die Vorlage fuellte den Titel nicht")
        self.assertIn("First", title_field.input_value(),
                      "Die Vorlage ist nicht in der UI-Sprache")

        title = "Erstes Paket ohne Terminal"
        goal = "Ein neuer Nutzer startet einen Run ohne Konfigurationsdatei."
        criteria = "Keine horizontale Scrollleiste bei 390 px.\nDie Meldung nennt die Einstellung."
        title_field.fill(title)
        panel.locator("[data-nv-package-goal]").fill(goal)
        panel.locator("[data-nv-package-criteria]").fill(criteria)
        panel.locator("[data-nv-package-save]").click()

        result = panel.locator("[data-nv-package-result]")
        self.wait_until(
            lambda: result.count() > 0 and result.is_visible(),
            timeout=20, message="Das Arbeitspaket wurde nicht angelegt")

        doc = json.loads(
            (self.root / name / ".vibe" / "tickets.json").read_text(
                encoding="utf-8"))
        tickets = doc["tickets"]
        self.assertEqual(1, len(tickets),
                         "Es wurde nicht genau ein Ticket angelegt: "
                         + repr(tickets))
        ticket = tickets[0]
        self.assertEqual("open", ticket["state"])
        self.assertEqual(title, ticket["title"])
        description = ticket["description"]
        self.assertIn(goal, description)
        for line in criteria.splitlines():
            if line.strip():
                self.assertIn(line.strip(), description)
        self.assertRegex(
            result.inner_text() or "",
            re.compile(r"\b%s\b" % re.escape(ticket["id"])),
            "Die vergebene Ticket-ID wird nicht angezeigt")
        self.assert_no_page_errors()


# ---------------------------------------------------------------------------
# Run starten
# ---------------------------------------------------------------------------

class RunStepUITest(_GH292SetupBase):
    """Voraussetzung Verifikation und Start des Runs."""

    def test_run_without_verification_names_missing_setting_and_sends_nothing(self):
        """Vorbedingung: OpenCode bereit und Projekt ohne VERIFY_* in project.env.

        Aktion: "Run starten" klicken. Erwartung: die Meldung nennt
        ``.vibe/project.env`` sowie ``VERIFY_PACKAGE``/``VERIFY_FULL`` und es
        wird kein ``POST /api/run`` gesendet.
        """
        name = "on4runblocked"
        self.prepare_opencode_ready()
        self.create_project_on_disk(name, with_verify=False)
        requests = []
        self.page.on("request", lambda request: requests.append(request)
                     if request.method == "POST"
                     and request.url.endswith("/api/run") else None)

        self.open_setup()
        run = self.page.locator("[data-nv-setup-run]")
        self.wait_until(
            lambda: not run.is_disabled(),
            timeout=20, message="Der Run-Knopf blieb ohne Verifikation deaktiviert")
        run.click()
        error = self.page.locator("[data-nv-setup-run-error]")
        self.wait_until(
            lambda: error.is_visible() and bool((error.inner_text() or "").strip()),
            timeout=20, message="Die Fehlermeldung zur Verifikation fehlt")
        text = error.inner_text() or ""
        self.assertIn(".vibe/project.env", text)
        self.assertIn("VERIFY_PACKAGE", text)
        self.assertIn("VERIFY_FULL", text)
        self.assertEqual([], requests,
                         "Ohne Verifikation wurde dennoch /api/run gerufen")
        self.assert_no_page_errors()

    def test_run_with_verification_starts_and_shows_phase_explanation(self):
        """Vorbedingung: OpenCode bereit, VERIFY_PACKAGE gesetzt, Run-Attrappe.

        Aktion: "Run starten" klicken. Erwartung: ``POST /api/run`` mit dem
        Projektnamen,navigation zu ``#/project/<name>/output`` und die
        Phasenkarte ``[data-nv-out-phases]`` nennt Run, Verifikation und
        Integration.
        """
        name = "on4runstarted"
        self.prepare_opencode_ready()
        self.create_project_on_disk(name, with_verify=True)

        run_posts = []

        def handle_run(route, request):
            try:
                body = json.loads(request.post_data or "{}")
            except ValueError:
                body = {}
            run_posts.append(body)
            route.fulfill(
                status=200, content_type="application/json",
                body=json.dumps({"ok": True, "message": "gestartet"},
                                ensure_ascii=False))

        self.page.route("**/api/run", handle_run)
        self.open_setup()
        run = self.page.locator("[data-nv-setup-run]")
        self.wait_until(
            lambda: not run.is_disabled(),
            timeout=20, message="Der Run-Knopf blieb deaktiviert")
        run.click()
        self.wait_until(
            lambda: "#/project/%s/output" % name in self.page.url,
            timeout=20, message="Die Ausgabe wurde nicht geoeffnet")
        self.assertTrue(run_posts, "POST /api/run wurde nicht gesendet")
        self.assertEqual(name, run_posts[0].get("name"),
                         "Der Run nennt nicht das ausgewaehlte Projekt")

        phases = self.page.locator("[data-nv-out-phases]")
        phases.wait_for(state="visible", timeout=20000)
        text = phases.inner_text() or ""
        self.assertIn("Run", text)
        self.assertRegex(text, re.compile(r"Verifikation|Verification", re.I))
        self.assertIn("Integration", text)
        self.assert_no_page_errors()


# ---------------------------------------------------------------------------
# Layout und Sprachwechsel
# ---------------------------------------------------------------------------

class LayoutStepUITest(_GH292SetupBase):
    """390 x 844 px in beiden Sprachen und Sprachwechsel mitten im Ablauf."""

    def test_no_horizontal_scroll_at_390px_for_all_on4_panels(self):
        """Vorbedingung: 390 x 844 px, DE und EN, ein Projekt vorhanden.

        Aktion: Entwicklungsordner, Projekt und Paket oeffnen. Erwartung:
        kein horizontales Seiten-Scrollen in beiden Sprachen.
        """
        self.create_project_on_disk("on4layout")
        self.page.set_viewport_size({"width": 390, "height": 844})
        for language in ("de", "en"):
            for step in ("workspace", "project", "package"):
                with self.subTest(language=language, step=step):
                    self.open_step(step, language=language)
                    assert_no_horizontal_scroll(self, language)
        self.assert_no_page_errors()

    def test_language_switch_midflow_keeps_entered_values(self):
        """Vorbedingung: Paketformular mit Eingaben, DE, 390 x 844 px.

        Aktion: Sprache mitten im Ablauf auf EN umstellen. Erwartung: alle
        sichtbaren Texte wechseln und die bereits eingegebenen Werte bleiben
        im Formular erhalten.
        """
        self.create_project_on_disk("on4lang")
        self.page.set_viewport_size({"width": 390, "height": 844})
        panel = self.open_step("package", language="de")
        title = "Zwischengespeicherter Titel"
        goal = "Dieses Ziel bleibt beim Sprachwechsel erhalten."
        panel.locator("[data-nv-package-title]").fill(title)
        panel.locator("[data-nv-package-goal]").fill(goal)

        self.page.evaluate("() => window.VIBE_I18N && VIBE_I18N.set('en')")
        tab = self.page.locator("[role='tab'][data-nv-step='package']")
        self.wait_until(
            lambda: "First work package" in (tab.inner_text() or ""),
            timeout=15, message="Der Sprachwechsel aktualisierte die Texte nicht")

        new_title = self.page.locator("[data-nv-package-title]")
        new_goal = self.page.locator("[data-nv-package-goal]")
        self.wait_until(
            lambda: new_title.count() > 0,
            timeout=10, message="Das Paketformular fehlt nach dem Sprachwechsel")
        self.assertEqual(title, new_title.input_value(),
                         "Der eingegebene Titel ging beim Sprachwechsel verloren")
        self.assertEqual(goal, new_goal.input_value(),
                         "Das eingegebene Ziel ging beim Sprachwechsel verloren")
        self.assert_no_page_errors()


if __name__ == "__main__":
    unittest.main()
