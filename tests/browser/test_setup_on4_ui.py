"""ON-4-Onboarding im Browser: Entwicklungsordner, Abschlussschritt mit
Projekt-/Arbeitspaketformular und vier optionalen Tutorials sowie Run-Start.

Seit GH-341 gibt es keinen eigenen Projekt- oder Paket-Schritt mehr: beide
Formulare und der Projektleitfaden liegen im Abschlussschritt ``finish``.

Der Test nutzt dieselbe isolierte vibe-web-Instanz wie ``test_setup_ui``
(temporaeres VIBE/HOME, Attrappen-opencode, eigener Port). Es gibt keine
echten Modell-, Run- oder Netzwerkaufrufe: ``POST /api/run`` wird fuer den
Erfolgsfall ueber ``page.route`` beantwortet. Die Datei-Pruefsummen des
Entwicklungsordners werden vor und nach add/scan/remove verglichen.

Aufruf: python3 -m unittest tests.browser.test_setup_on4_ui -v
"""

import hashlib
import json
import os
import re
import shutil
import time
import unittest

from tests.browser import test_setup_ui as setup_ui


class _GH292SetupBase(setup_ui.SetupUIBase):
    """Isolierte Instanz wie ``SetupUIBase``, aber ohne die geerbten ON-1/ON-2-
    Faelle: dieses Modul enthaelt ausschliesslich die neuen ON-4-Pruefungen."""

    test_00_fresh_install_redirects_to_setup_only_once = None
    test_new_project_enables_the_workpackage_option_on_finish = None
    test_language_switch_changes_visible_texts_and_keeps_progress = None
    test_no_horizontal_page_scroll_at_390px_in_de_and_en = None
    test_opencode_version_is_detected_without_access = None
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
        self.wait_until_no_projects()

    def sample_dir(self):
        return self.root / "sample-dev"

    def project_names(self):
        status, body = self.request("GET", "/api/projects", token=self.token)
        if status != 200:
            return []
        try:
            rows = json.loads(body or "[]")
        except ValueError:
            return []
        return [str(row.get("name") or "") for row in rows
                if isinstance(row, dict)]

    def wait_until_no_projects(self, timeout=15):
        deadline = time.time() + timeout
        while time.time() < deadline:
            if not self.project_names():
                return
            time.sleep(0.2)
        self.fail("Projekte blieben im Entwicklungsordner zurück: "
                  + repr(self.project_names()))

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
        answer = json.loads(body)
        self.assertNotIn("state", answer)
        self.assertIs(True, answer.get("refresh"))
        self.assertEqual("F", self.opencode_state()["state"])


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


# Die vier Installationspfade des Setups, die der Entwicklungsordner-Schritt
# benennen muss, mit ihrer Beschriftung je UI-Sprache.
SETUP_PATH_ROWS = (
    ("workspace", "Arbeitsbereich", "Workspace"),
    ("install", "Installationsort", "Install location"),
    ("runtime", "Logverzeichnis", "Log directory"),
    ("data", "Datenablage", "Data location"),
)


def path_spellings(value):
    """Schreibweisen desselben Pfads (Symlinks wie /var und /private/var)."""
    return frozenset((value, os.path.abspath(value), os.path.realpath(value)))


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

    def configured_setup_paths(self):
        """Die vier Pfade, die diese isolierte Instanz im Setup konfiguriert.

        ``SetupUIBase`` startet vibe-web mit eigenem ``VIBE``, ``VIBE_INSTALL``,
        ``VIBE_RUNTIME`` und ``VIBE_DATA``; genau diese Werte muss der
        Entwicklungsordner-Schritt anzeigen.
        """
        return {
            "workspace": self.env["VIBE"],
            "install": self.env["VIBE_INSTALL"],
            "runtime": self.env["VIBE_RUNTIME"],
            "data": self.env["VIBE_DATA"],
        }

    def assert_paths_api_reports_the_instance_setup(self):
        """Vorbedingung der Anzeige: GET /api/paths nennt die Setup-Werte.

        Der Schritt zeigt die effektiven Pfade dieser Route; weichen sie von
        der Instanz ab, waere die Anzeige aus einer falschen Quelle gespeist.
        """
        status, body = self.request("GET", "/api/paths", token=self.token)
        self.assertEqual(200, status,
                         "GET /api/paths lieferte HTTP " + str(status)
                         + ": " + str(body))
        paths = json.loads(body or "{}").get("paths") or {}
        for role, expected in self.configured_setup_paths().items():
            with self.subTest(path=role):
                actual = str(paths.get(role) or "")
                self.assertTrue(
                    actual,
                    "GET /api/paths nennt " + role + " nicht: " + repr(paths))
                self.assertEqual(
                    os.path.realpath(expected), os.path.realpath(actual),
                    "GET /api/paths meldet fuer " + role
                    + " nicht den Wert der Instanz: " + repr(actual))

    def setup_path_container(self, panel, language, timeout=20):
        """Container der vier Installationspfade aus dem Setup.

        Fehlt er, zeigt der Schritt die Werte des Setups nicht; dann ist der
        Fall mit sprechender Meldung rot statt mit einem Timeout.
        """
        container = panel.locator("[data-nv-workspace-setup]")
        self.wait_until(
            lambda: container.count() == 1 and container.is_visible(),
            timeout=timeout,
            message="Der Schritt Entwicklungsordner zeigt die Installationspfade "
                    "des Setups nicht ([data-nv-workspace-setup] fehlt oder ist "
                    "unsichtbar) in " + language)
        return container

    def assert_setup_paths_are_shown(self, container, language):
        """Jede Zeile traegt ihren Pfad, der Container die Beschriftung."""
        expected = self.configured_setup_paths()
        text = container.inner_text() or ""
        for role, german, english in SETUP_PATH_ROWS:
            with self.subTest(language=language, path=role):
                label = german if language == "de" else english
                self.assertIn(
                    label, text,
                    "Die Beschriftung " + repr(label) + " fehlt in " + language
                    + ": " + repr(text))
                row = container.locator(
                    "[data-nv-workspace-setup-path='%s']" % role)
                self.assertEqual(
                    1, row.count(),
                    "Die Zeile data-nv-workspace-setup-path=" + repr(role)
                    + " fehlt in " + language)
                self.assertTrue(
                    row.is_visible(),
                    "Die Zeile " + repr(role) + " ist in " + language
                    + " nicht sichtbar")
                shown = row.inner_text() or ""
                variants = path_spellings(expected[role])
                self.assertTrue(
                    any(value in shown for value in variants),
                    "Die Zeile " + repr(role) + " zeigt nicht den Pfad "
                    + repr(expected[role]) + " in " + language + ": "
                    + repr(shown))

    def test_workspace_explanation_and_setup_paths_are_visible_in_de_and_en(self):
        """Vorbedingung: 390 x 844 px, DE und EN, isolierte Instanz mit eigenem
        VIBE, VIBE_INSTALL, VIBE_RUNTIME und VIBE_DATA.

        Aktion: Schritt Entwicklungsordner oeffnen. Erwartung: die
        Alltagserklaerung bleibt und nennt jetzt auch die Ordnerregel (der
        Ordner enthaelt die Projektordner als Unterordner; ist der Ordner
        selbst ein Repository, zaehlt er als Projekt), und der Schritt
        nennt die vier tatsaechlich konfigurierten Pfade (Arbeitsbereich,
        Installationsort, Logverzeichnis, Datenablage) mit ihrer
        Beschriftung in der UI-Sprache; die Seite scrollt nicht horizontal.
        Fehlerfall: der Schritt zeigt statt der Setup-Werte nur ein
        allgemeines Beispiel wie /home/user/Entwicklung, oder die
        Erklaerung sagt die Regel nicht.
        """
        self.page.set_viewport_size({"width": 390, "height": 844})
        self.assert_paths_api_reports_the_instance_setup()
        cases = (
            ("de", "Vibe sucht dort nach Git-Projekten",
             (("enthält", "enthaelt", "beinhaltet"),
              ("projektordner", "unterordner"),
              ("selbst",),
              ("repository", "git-repository", "git-projekt", "repo"),
              ("als projekt", "zählt", "zaehlt", "gilt als", "erkannt",
               "wird gefunden"))),
            ("en", "Vibe looks there for Git projects",
             (("contains", "containing"),
              ("project folder", "subfolder"),
              ("itself",),
              ("repository", "git project", "repo"),
              ("counts as", "is a project", "recognised", "recognized",
               "is counted", "is found"))),
        )
        for language, explanation, fragments in cases:
            with self.subTest(language=language):
                panel = self.open_step("workspace", language=language)
                note = panel.locator("[data-nv-workspace-explanation]")
                note.wait_for(state="visible", timeout=20000)
                shown = note.inner_text() or ""
                self.assertIn(explanation, shown,
                              "Die Erklaerung fehlt in " + language)
                lowered = shown.lower()
                for group in fragments:
                    self.assertTrue(
                        any(word in lowered for word in group),
                        "Die Erklaerung nennt die Ordnerregel nicht in "
                        + language + " (erwartet eines von "
                        + repr(group) + "): " + repr(shown))
                container = self.setup_path_container(panel, language)
                self.assert_setup_paths_are_shown(container, language)
                assert_no_horizontal_scroll(self, language)
        self.assert_no_page_errors()

    def test_workspace_step_keeps_roots_and_controls_when_paths_request_fails(self):
        """Vorbedingung: 390 x 844 px, DE, GET /api/paths antwortet mit 500.

        Aktion: Schritt Entwicklungsordner oeffnen. Erwartung: die Root-Liste
        zeigt den Standardordner, Eingabefeld sowie Hinzufuegen, Durchsuchen
        und Neu einlesen sind sichtbar und bedienbar; die Seite scrollt nicht
        horizontal und erzeugt keine JavaScript-Fehler. Fehlerfall: ein
        gescheiterter Pfadabruf blockiert den Schritt oder seine Bedienelemente.
        """
        self.page.set_viewport_size({"width": 390, "height": 844})
        self.page.route(
            "**/api/paths",
            lambda route: route.fulfill(
                status=500, content_type="application/json",
                body='{"ok": false, "message": "Pfade nicht verfuegbar"}'))
        panel = self.open_step("workspace", language="de")
        default = panel.locator(
            "[data-nv-workspace-root='%s']" % str(self.root))
        default.wait_for(state="visible", timeout=20000)
        for selector in ("[data-nv-workspace-input]",
                         "[data-nv-workspace-add]",
                         "[data-nv-workspace-scan]",
                         "[data-nv-workspace-browse]"):
            node = panel.locator(selector)
            self.assertEqual(
                1, node.count(),
                "Ohne Pfadabruf fehlt das Bedienelement " + selector)
            self.assertTrue(
                node.is_visible(),
                "Ohne Pfadabruf ist das Bedienelement " + selector
                + " nicht sichtbar")
            self.assertTrue(
                node.is_enabled(),
                "Ohne Pfadabruf ist das Bedienelement " + selector
                + " gesperrt")
        assert_no_horizontal_scroll(self, "de")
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
        deutliche Fehlermeldung mit dem abgelehnten Pfad, der Ordnerregel
        (enthaelt die Projektordner als Unterordner; Systemordner und das
        Benutzerverzeichnis selbst sind zu breit) und einem Beispiel fuer
        einen gueltigen Pfad — auf Deutsch in der deutschen UI und auf
        Englisch in der englischen UI; es wird kein Root eingetragen.
        Fehlerfall: der Pfad wird stillschweigend akzeptiert, die Regel
        und das Beispiel fehlen, oder die deutsche UI zeigt den englischen
        Text (PO-Befund: „The path … is too broad“ in deutscher UI).
        """
        home = str(self.root / "home")
        cases = (
            ("de",
             (("enthält", "enthaelt", "beinhaltet"),
              ("projektordner", "unterordner"),
              ("systemordner",),
              ("benutzerverzeichnis", "home-verzeichnis", "homeverzeichnis"),
              ("z. b.", "z.b.", "beispiel", "~/", "/home/user", "/users/",
               "c:\\users")),
             ("too broad", "system folder")),
            ("en",
             (("contains", "containing"),
              ("project folder", "subfolder"),
              ("system folder",),
              ("home directory", "home folder"),
              ("for example", "example", "e.g.", "~/", "/home/user",
               "/users/", "c:\\users")),
             ("zu allgemein", "systemordner")),
        )
        for language, fragments, foreign in cases:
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
                shown = error.inner_text() or ""
                lowered = shown.lower()
                for group in fragments:
                    self.assertTrue(
                        any(word in lowered for word in group),
                        "Die Fehlermeldung nennt die Regel/Beispiel nicht "
                        "in " + language + " (erwartet eines von "
                        + repr(group) + "): " + repr(shown))
                for marker in foreign:
                    self.assertNotIn(
                        marker, lowered,
                        "Die Fehlermeldung zeigt fremdsprachigen Text in "
                        + language + ": " + repr(shown))
                rows = panel.locator("[data-nv-workspace-root='%s']" % home)
                self.assertEqual(0, rows.count(),
                                 "Der zu breite Pfad wurde eingetragen")
        self.assert_no_page_errors()


class WorkspaceFolderManagementUITest(_GH292SetupBase):
    """GH-316: Standardordner entfernbar, Dateisystem-Browser, Ordner anlegen.

    Der stabile Vertrag sind die ``data-nv-workspace-*``-Attribute; Texte
    werden nur über sprachabhängige Kernbegriffe geprüft. Alle Root-Änderungen
    werden am Ende jedes Falls über die API zurückgenommen, damit der
    gemeinsame Testserver für den nächsten Fall wieder den alten Workspace
    (``self.root``) als Standard hat.
    """

    def sample_folder(self):
        sample = self.sample_dir()
        if sample.exists():
            shutil.rmtree(sample)
        sample.mkdir(parents=True)
        (sample / "README.md").write_text("# sample\n", encoding="utf-8")
        (sample / "sentinel.txt").write_text("unveraendert\n", encoding="utf-8")
        return sample

    def default_row(self, panel):
        return panel.locator("[data-nv-workspace-root='%s']" % str(self.root))

    def wait_ready(self, panel):
        """Erst wenn die Root-Liste gerendert ist, ist die Panel-Aktion stabil."""
        default = self.default_row(panel)
        default.wait_for(state="visible", timeout=20000)
        return default

    def add_root_via_ui(self, panel, path):
        self.wait_ready(panel)
        panel.locator("[data-nv-workspace-input]").fill(str(path))
        panel.locator("[data-nv-workspace-add]").click()
        row = panel.locator("[data-nv-workspace-root='%s']" % str(path))
        self.wait_until(
            lambda: row.count() >= 1, timeout=20,
            message="Der Ordner wurde nicht als Root eingetragen: " + str(path))
        return row

    def open_browser(self, panel, start):
        self.wait_ready(panel)
        panel.locator("[data-nv-workspace-input]").fill(str(start))
        browse = self.page.locator("[data-nv-workspace-browse]")
        self.wait_until(
            lambda: browse.count() > 0 and browse.is_visible(), timeout=15,
            message="Der Durchsuchen-Knopf [data-nv-workspace-browse] fehlt")
        browse.click()
        browser = self.page.locator("[data-nv-workspace-browser]")
        self.wait_until(
            lambda: browser.count() > 0 and browser.is_visible(), timeout=20,
            message="Der Dateisystem-Browser [data-nv-workspace-browser] fehlt")
        return browser

    def browser_path(self, browser):
        node = browser.locator("[data-nv-workspace-browser-path]")
        self.wait_until(lambda: node.count() > 0, timeout=15,
                        message="Der aktuelle Browser-Pfad fehlt")
        return (node.evaluate(
            "n => n.value != null ? n.value : n.textContent") or "").strip()

    def restore_workspace(self, *paths):
        """Serverzustand zurücksetzen: alter Workspace wieder Standard.

        Reihenfolge ist entscheidend: Nach einer bestätigten Promotion ist der
        Beispielordner der ``fixed``-Root und ``self.root`` kein Root mehr.
        Deshalb ZUERST ``self.root`` per ``add`` sicherstellen (idempotent),
        DANACH die übergebenen Pfade entfernen — das removt den neuen Standard
        und promoted ``self.root`` zurück. Umgekehrt würde ``remove_root`` am
        neuen Standard mit ``workspace_not_removable`` scheitern. Abschließend
        wird per GET ``/api/roots`` verifiziert, dass ``self.root`` wieder
        ``fixed`` ist.
        """
        self.request("POST", "/api/roots",
                     {"action": "add", "path": str(self.root)}, self.token)
        for path in paths:
            self.remove_root(str(path))
        deadline = time.time() + 15
        while time.time() < deadline:
            status, body = self.request("GET", "/api/roots", token=self.token)
            if status == 200:
                rows = json.loads(body or "[]")
                if any(row.get("fixed") and row.get("path") == str(self.root)
                       for row in rows):
                    return
            time.sleep(0.2)
        self.fail("Der alte Workspace wurde nach dem Test nicht wieder Standard")

    def test_default_folder_can_be_removed_and_other_becomes_default(self):
        """Vorbedingung: Beispielordner mit Dateien, DE, ein Root.

        Aktion: Beispielordner hinzufügen, den Standardordner entfernen und
        die Warnung abbrechen bzw. bestätigen. Erwartung: ohne zweiten Root
        gibt es im Standard keine Entfernen-Schaltfläche; mit ihm erscheint
        sie, die Warnung nennt Konfigurationsänderung, verbleibende Dateien
        und den neuen Standard; nach Abbrechen bleibt alles unverändert, nach
        Bestätigen trägt der Beispielordner ``[data-nv-workspace-fixed]`` und
        keine Datei wurde verändert. Fehlerfall: der Standard ist nicht
        entfernbar oder eine Datei im Entwicklungsordner wird gelöscht.
        """
        sample = self.sample_folder()
        before = checksums(sample)
        self.assertTrue(before, "Vorbedingung: keine Dateien im Beispielordner")
        panel = self.open_step("workspace", language="de")
        try:
            default = self.default_row(panel)
            self.wait_until(lambda: default.count() == 1, timeout=20,
                            message="Die Standardzeile fehlt")
            default.wait_for(state="visible", timeout=20000)
            self.assertEqual(1, default.locator("[data-nv-workspace-fixed]").count(),
                             "Die Standardzeile trägt nicht data-nv-workspace-fixed")
            self.assertEqual(0, default.locator("[data-nv-workspace-remove]").count(),
                             "Ohne zweiten Root darf es keinen Entfernen-Knopf geben")

            sample_row = self.add_root_via_ui(panel, sample)
            sample_row.wait_for(state="visible", timeout=20000)
            self.assertEqual(0, sample_row.locator("[data-nv-workspace-fixed]").count(),
                             "Der Beispielordner wurde vorzeitig zum Standard")
            remove = default.locator("[data-nv-workspace-remove]")
            self.wait_until(lambda: remove.count() == 1 and remove.is_visible(),
                            timeout=20,
                            message="Am Standardordner fehlt der Entfernen-Knopf "
                                    "trotz eines zweiten Roots")

            remove.click()
            aside = self.page.locator("aside[data-nv-context]")
            self.wait_until(lambda: aside.count() == 1 and aside.is_visible(),
                            timeout=15,
                            message="Das Entfernen des Standards fragt nicht nach")
            text = aside.inner_text() or ""
            self.assertIn(str(self.root), text,
                          "Die Warnung nennt nicht den zu entfernenden Ordner")
            self.assertIn(str(sample), text,
                          "Die Warnung nennt nicht den neuen Standardordner")
            self.assertIn("Konfiguration", text,
                          "Die Warnung nennt nicht die Konfigurationsänderung")
            self.assertTrue(
                "Dateien" in text and (
                    "bleib" in text.lower() or "erhalt" in text.lower()
                    or "nicht" in text.lower()),
                "Die Warnung sagt nicht, dass Dateien erhalten bleiben: "
                + repr(text))

            aside.locator("button", has_text="Abbrechen").click()
            self.wait_until(lambda: not aside.is_visible(), timeout=15,
                            message="Abbrechen schloss die Warnung nicht")
            self.assertEqual(1, default.count(),
                             "Abbrechen entfernte den Standardordner")
            self.assertEqual(1, sample_row.count(),
                             "Abbrechen entfernte den Beispielordner")
            self.assertEqual(1, default.locator("[data-nv-workspace-fixed]").count(),
                             "Abbrechen änderte den Standard")

            remove.click()
            aside.wait_for(state="visible", timeout=15000)
            aside.locator("button.nv-primary").click()
            self.wait_until(lambda: default.count() == 0, timeout=20,
                            message="Der Standardordner blieb in der Liste")
            self.wait_until(
                lambda: sample_row.count() == 1
                and sample_row.locator("[data-nv-workspace-fixed]").count() == 1,
                timeout=20,
                message="Der Beispielordner wurde nicht automatisch Standard")
            self.assertEqual(before, checksums(sample),
                             "Entfernen hat Dateien geändert oder gelöscht")
        finally:
            self.restore_workspace(sample)
        self.assert_no_page_errors()

    def test_workspace_browser_navigates_and_selects_folder(self):
        """Vorbedingung: DE, Unterordner unter dem Workspace, ein Root.

        Aktion: Browser öffnen, in den Unterordner navigieren, mit "nach oben"
        zurückkehren und "Diesen Ordner wählen" klicken. Erwartung: Einträge
        tragen ``data-nv-path`` mit dem vollen Pfad, der aktuelle Pfad folgt
        der Navigation und das Eingabefeld übernimmt ihn. Fehlerfall: der
        Browser zeigt keine Einträge oder die Auswahl füllt das Feld nicht.
        """
        child = self.root / "on4browserchild"
        if child.exists():
            shutil.rmtree(child)
        child.mkdir(parents=True)
        (child / "datei.txt").write_text("kind\n", encoding="utf-8")
        panel = self.open_step("workspace", language="de")
        try:
            browser = self.open_browser(panel, self.root)
            self.assertIn(str(self.root), self.browser_path(browser),
                          "Der Browser startet nicht im eingegebenen Ordner")
            entry = browser.locator(
                "[data-nv-workspace-browser-entry]"
                "[data-nv-path='%s']" % str(child))
            self.wait_until(lambda: entry.count() >= 1, timeout=20,
                            message="Der Unterordner fehlt im Dateisystem-Browser")
            entry.first.click()
            self.wait_until(
                lambda: str(child) in self.browser_path(browser), timeout=15,
                message="Die Navigation in den Unterordner änderte den Pfad nicht")
            browser.locator("[data-nv-workspace-browser-up]").click()
            self.wait_until(
                lambda: str(self.root) in self.browser_path(browser), timeout=15,
                message="\"Nach oben\" kehrte nicht zum Workspace zurück")
            current = self.browser_path(browser)
            self.page.locator("[data-nv-workspace-browser-select]").click()
            self.wait_until(
                lambda: panel.locator(
                    "[data-nv-workspace-input]").input_value() == current,
                timeout=15,
                message="\"Diesen Ordner wählen\" füllte das Eingabefeld nicht")
        finally:
            shutil.rmtree(child, ignore_errors=True)
        self.assert_no_page_errors()

    def test_workspace_browser_creates_new_folder(self):
        """Vorbedingung: DE, Browser im Workspace geöffnet.

        Aktion: Namen eingeben und "Ordner anlegen" klicken. Erwartung: der
        Ordner existiert auf der Platte und der Browser navigiert in ihn
        hinein (``[data-nv-workspace-browser-path]`` zeigt den Zielpfad). Erst
        nach "nach oben" steht der neue Ordner als Eintrag mit vollem Pfad in
        der Elternliste — er kann nicht gleichzeitig Kind und Eintrag der
        aktuellen Liste sein. Fehlerfall: kein Ordner auf der Platte, kein
        Pfadwechsel oder kein Eintrag in der Elternliste.
        """
        name = "on4browsermkdir"
        target = self.root / name
        if target.exists():
            shutil.rmtree(target)
        panel = self.open_step("workspace", language="de")
        try:
            browser = self.open_browser(panel, self.root)
            browser.locator("[data-nv-workspace-browser-name]").fill(name)
            browser.locator("[data-nv-workspace-browser-mkdir]").click()
            self.wait_until(lambda: target.is_dir(), timeout=20,
                            message="Der neue Ordner wurde nicht auf der Platte angelegt")
            self.wait_until(
                lambda: self.browser_path(browser) == str(target), timeout=20,
                message="Der Browser navigierte nicht in den neuen Ordner: "
                + repr(self.browser_path(browser)))
            browser.locator("[data-nv-workspace-browser-up]").click()
            self.wait_until(
                lambda: str(self.root) in self.browser_path(browser), timeout=15,
                message="\"Nach oben\" kehrte nicht in den Workspace zurück")
            entry = browser.locator(
                "[data-nv-workspace-browser-entry]"
                "[data-nv-path='%s']" % str(target))
            self.wait_until(lambda: entry.count() >= 1, timeout=20,
                            message="Der neue Ordner fehlt in der Elternliste")
        finally:
            shutil.rmtree(target, ignore_errors=True)
        self.assert_no_page_errors()

    def test_missing_folder_path_can_be_created_and_added(self):
        """Vorbedingung: DE, noch nicht existierender Zielordner.

        Aktion: Pfad eingeben und "Hinzufügen" klicken, danach "Ordner
        anlegen und hinzufügen" klicken. Erwartung: zuerst ein Fehler mit dem
        Pfad und der sichtbare ``[data-nv-workspace-create]``-Knopf; danach
        existiert der Ordner und steht als Root in der Liste. Fehlerfall: der
        Pfad wird stillschweigend akzeptiert oder der Ordner entsteht nicht.
        """
        target = self.root / "on4createandadd"
        if target.exists():
            shutil.rmtree(target)
        panel = self.open_step("workspace", language="de")
        try:
            self.wait_ready(panel)
            panel.locator("[data-nv-workspace-input]").fill(str(target))
            panel.locator("[data-nv-workspace-add]").click()
            error = panel.locator("[data-nv-workspace-error]")
            self.wait_until(
                lambda: error.is_visible()
                and str(target) in (error.inner_text() or ""),
                timeout=20,
                message="Der fehlende Pfad wurde nicht als Fehler gemeldet")
            create = panel.locator("[data-nv-workspace-create]")
            self.wait_until(
                lambda: create.is_visible(), timeout=15,
                message="Der Knopf \"Ordner anlegen und hinzufügen\" fehlt")
            create.click()
            self.wait_until(lambda: target.is_dir(), timeout=20,
                            message="Der Ordner wurde nicht angelegt")
            row = panel.locator("[data-nv-workspace-root='%s']" % str(target))
            self.wait_until(lambda: row.count() >= 1, timeout=20,
                            message="Der neue Ordner wurde nicht als Root eingetragen")
        finally:
            self.remove_root(str(target))
            shutil.rmtree(target, ignore_errors=True)
        self.assert_no_page_errors()

    def test_workspace_new_controls_and_warning_are_translated_in_de_and_en(self):
        """Vorbedingung: Beispielordner, DE und EN.

        Aktion: Entwicklungsordner öffnen, Browser-Knopf und Warnung beim
        Entfernen des Standards prüfen. Erwartung: "Durchsuchen"/"Browse" und
        die Warnung mit Konfigurations- und Dateihinweis sind in beiden
        Sprachen sichtbar; in DE gibt es keine englischen Bruchstücke oder
        leeren Texte. Fehlerfall: DE zeigt englischen Fallback oder eine leere
        Warnung.
        """
        sample = self.sample_folder()
        cases = (
            ("de", "durchsuch", ("konfiguration", "dateien"),
             ("files", "configuration", "cancel", "default folder")),
            ("en", "browse", ("config", "file"), ()),
        )
        try:
            for language, browse_word, warn_words, fallbacks in cases:
                with self.subTest(language=language):
                    panel = self.open_step("workspace", language=language)
                    browse = self.page.locator("[data-nv-workspace-browse]")
                    self.wait_until(
                        lambda: browse.count() > 0 and browse.is_visible(),
                        timeout=15,
                        message="Der Durchsuchen-Knopf fehlt in " + language)
                    self.assertIn(
                        browse_word, (browse.inner_text() or "").lower(),
                        "Der Durchsuchen-Knopf ist nicht in " + language + " übersetzt")
                    self.add_root_via_ui(panel, sample)
                    default = self.default_row(panel)
                    self.wait_until(
                        lambda: default.locator(
                            "[data-nv-workspace-remove]").count() == 1,
                        timeout=20,
                        message="Kein Entfernen-Knopf am Standard in " + language)
                    default.locator("[data-nv-workspace-remove]").click()
                    aside = self.page.locator("aside[data-nv-context]")
                    aside.wait_for(state="visible", timeout=15000)
                    text = aside.inner_text() or ""
                    self.assertTrue(text.strip(),
                                    "Die Warnung ist in " + language + " leer")
                    self.assertIn(
                        str(sample), text,
                        "Die Warnung nennt den neuen Standard nicht in " + language)
                    for word in warn_words:
                        self.assertIn(
                            word, text.lower(),
                            "Die Warnung nennt " + word + " nicht in " + language)
                    for fallback in fallbacks:
                        self.assertNotIn(
                            fallback, text.lower(),
                            "DE zeigt englischen Fallback: " + fallback)
                    aside.locator(
                        "button",
                        has_text=("Abbrechen" if language == "de" else "Cancel")).click()
        finally:
            self.restore_workspace(sample)
        self.assert_no_page_errors()

    def test_workspace_browser_invalid_explicit_path_keeps_path_and_shows_error(self):
        """Vorbedingung: DE, nicht existierender Pfad im Eingabefeld, ein Root.

        Aktion: ``[data-nv-workspace-browse]`` klicken und danach schließen.
        Erwartung: ``[data-nv-workspace-browser-error]`` ist sichtbar und
        nennt den angeforderten Pfad; ``[data-nv-workspace-browser-path]``
        bleibt genau auf diesem Pfad (kein stiller Sprung in den ersten Root).
        Nach dem Schließen ist der Browser verschwunden. Es werden keine
        Roots geändert. Fehlerfall: der Browser fällt still auf einen Root
        zurück oder verschweigt den Pfad.
        """
        missing = str(self.root / "gibts-nicht-browser")
        panel = self.open_step("workspace", language="de")
        self.wait_ready(panel)
        panel.locator("[data-nv-workspace-input]").fill(missing)
        browser = None
        try:
            browse = self.page.locator("[data-nv-workspace-browse]")
            self.wait_until(
                lambda: browse.count() > 0 and browse.is_visible(), timeout=15,
                message="Der Durchsuchen-Knopf fehlt")
            browse.click()
            browser = self.page.locator("[data-nv-workspace-browser]")
            self.wait_until(
                lambda: browser.count() > 0 and browser.is_visible(), timeout=20,
                message="Der Dateisystem-Browser fehlt")
            error = browser.locator("[data-nv-workspace-browser-error]")
            self.wait_until(
                lambda: error.is_visible()
                and missing in (error.inner_text() or ""),
                timeout=20,
                message="Der Browser-Fehler nennt den angeforderten Pfad nicht: "
                + repr(error.inner_text() if error.count() else ""))
            self.assertEqual(
                missing, self.browser_path(browser),
                "Der Browser sprang still auf einen anderen Pfad")
        finally:
            if browser is not None and browser.count() and browser.is_visible():
                browser.locator("[data-nv-workspace-browser-close]").click()
        self.assert_no_page_errors()

    def test_workspace_browser_layout_at_390px_in_de_and_en(self):
        """Vorbedingung: 390 x 844 px, DE und EN, ein Root.

        Aktion: Entwicklungsordner öffnen und den Dateisystem-Browser öffnen.
        Erwartung: der Browser ist sichtbar und die Seite scrollt in beiden
        Sprachen nicht horizontal; keine Seitenfehler. Fehlerfall: der
        Browser ragt über den Viewport hinaus oder erzeugt einen Fehler.
        """
        self.page.set_viewport_size({"width": 390, "height": 844})
        for language in ("de", "en"):
            with self.subTest(language=language):
                panel = self.open_step("workspace", language=language)
                browser = self.open_browser(panel, self.root)
                self.assertTrue(browser.is_visible(),
                                "Der Browser ist in " + language + " nicht sichtbar")
                assert_no_horizontal_scroll(self, language)
        self.assert_no_page_errors()


# ---------------------------------------------------------------------------
# Schritt 5: Erstes Projekt
# ---------------------------------------------------------------------------

class FinishProjectOptionUITest(_GH292SetupBase):
    """Projektformular und optionaler Projektleitfaden auf ``finish`` (GH-341).

    Die früheren eigenen Schritte ``project``/``package`` sind entfallen; ihre
    Formulare und der Leitfaden bleiben im Abschlussschritt erreichbar.
    """

    # Die acht Schritte des Projektleitfadens (F9); die ersten sechs sind
    # Pflichtraeume, ``entscheidungen`` und ``offene_fragen`` sind optional.
    GUIDE_STEP_IDS = (
        "ziel", "nutzer", "umfang", "nicht_umfang",
        "umgebung", "qualitaet", "entscheidungen", "offene_fragen",
    )

    def project_form(self, panel):
        form = panel.locator("[data-nv-first-project]")
        form.wait_for(state="visible", timeout=20000)
        return form

    def test_project_invalid_name_shows_inline_error_without_request(self):
        """Vorbedingung: Abschlussschritt mit Projektformular, DE und EN.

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
                panel = self.open_step("finish", language=language)
                form = self.project_form(panel)
                field = form.locator("[data-nv-project-name]")
                field.fill("Ungueltiger Name!")
                field.press("Tab")
                error = form.locator("[data-nv-project-name-error]")
                self.wait_until(
                    lambda: error.is_visible()
                    and word in (error.inner_text() or "").lower(),
                    timeout=15,
                    message="Die Namensregel fehlt in " + language
                    + ": " + repr(error.inner_text() if error.count() else ""))
                self.assertEqual("true", field.get_attribute("aria-invalid"))
                form.locator("[data-nv-project-create]").click()
                self.page.wait_for_timeout(300)
                self.assertEqual([], posts,
                                 "Bei ungueltigem Namen wurde /api/new gerufen")
        self.assert_no_page_errors()

    def create_project_via_ui(self, name, language="en"):
        """Namens- und Typfelder im Abschlussschritt fuellen und anlegen."""
        panel = self.open_step("finish", language=language)
        form = self.project_form(panel)
        field = form.locator("[data-nv-project-name]")
        field.fill(name)
        # Die Projekttypen kommen asynchron aus /api/meta; das Formular ist
        # bereits sichtbar, bevor die <option>-Liste gefuellt ist.
        types = form.locator("[data-nv-project-type] option")
        self.wait_until(lambda: types.count() > 0, timeout=20,
                        message="Es sind keine Projekttypen vorhanden")
        form.locator("[data-nv-project-type]").select_option("generic")
        description = form.locator("[data-nv-project-type-description]")
        self.wait_until(
            lambda: bool((description.inner_text() or "").strip()),
            timeout=10, message="Die Typbeschreibung fehlt in " + language)
        form.locator("[data-nv-project-create]").click()
        return panel

    def folder_select(self, form):
        """Die Ordnerauswahl im Erstprojekt-Formular abwarten und liefern."""
        select = form.locator("[data-nv-project-folder]")
        self.wait_until(
            lambda: select.count() > 0 and select.locator("option").count() > 0,
            timeout=20,
            message="Die Ordnerauswahl [data-nv-project-folder] fehlt "
            "im Finish-Formular")
        return select

    def assert_workspace_warning_hidden(self, form):
        """Die Workspace-Warnung ist da, ``hidden`` und nicht sichtbar."""
        warning = form.locator("[data-nv-workspace-warning]")
        self.wait_until(
            lambda: warning.count() == 1
            and warning.first.evaluate("node => !!node.hidden"),
            timeout=15,
            message="Die Workspace-Warnung [data-nv-workspace-warning] fehlt "
            "oder ist bei gewaehltem Entwicklungsordner nicht hidden",
        )
        self.assertFalse(
            warning.first.is_visible(),
            "Die Workspace-Warnung ist sichtbar, obwohl ein "
            "Entwicklungsordner gewaehlt ist")

    def assert_workspace_warning_visible(self, form):
        """Die Workspace-Warnung ist nicht ``hidden``, sichtbar und hat Text."""
        warning = form.locator("[data-nv-workspace-warning]")
        self.wait_until(
            lambda: warning.count() == 1
            and not warning.first.evaluate("node => !!node.hidden")
            and warning.first.is_visible()
            and bool((warning.first.inner_text() or "").strip()),
            timeout=15,
            message="Die Workspace-Warnung [data-nv-workspace-warning] fehlt, "
            "ist hidden oder leer, obwohl der Vibe-Workspace gewaehlt ist",
        )

    def add_sample_root(self):
        """Den Beispielordner ueber die API als Entwicklungsordner eintragen."""
        sample = self.sample_dir()
        sample.mkdir(parents=True, exist_ok=True)
        status, body = self.request(
            "POST", "/api/roots", {"action": "add", "path": str(sample)},
            self.token)
        self.assertEqual(200, status, body)
        return sample

    def create_project_in_form(self, name):
        """Im offenen Erstprojekt-Formular Namen/Typ fuellen und anlegen."""
        form = self.project_form(self.panel())
        form.locator("[data-nv-project-name]").fill(name)
        types = form.locator("[data-nv-project-type] option")
        self.wait_until(lambda: types.count() > 0, timeout=20,
                        message="Es sind keine Projekttypen vorhanden")
        form.locator("[data-nv-project-type]").select_option("generic")
        form.locator("[data-nv-project-create]").click()
        return form

    def cleanup_folder_project(self, name, sample=None):
        """Testprojekt(e) und den Beispiel-Root zuruecknehmen."""
        shutil.rmtree(self.root / name, ignore_errors=True)
        if sample is not None:
            shutil.rmtree(sample / name, ignore_errors=True)
            self.remove_root(str(sample))

    def test_project_form_preselects_the_dev_folder_and_creates_there_untouched(self):
        """Vorbedingung: Vibe-Workspace (``self.root``) und Beispielordner
        (``sample-dir``) sind die Roots, EN.

        Aktion: Abschlussschritt oeffnen, die Vorauswahl lesen, die
        Warnung bei Auswahl des Vibe-Workspace pruefen und das Projekt
        anlegen, ohne die Auswahl danach anzufassen.
        Erwartung: die Auswahl enthaelt beide Roots und hat den
        Beispielordner vorausgewaehlt (nicht den Vibe-Workspace, obwohl
        dieser der ``fixed``-Standard ist); die Workspace-Warnung ist bei
        dieser Vorauswahl ``hidden`` und erscheint erst bei Auswahl des
        Vibe-Workspace; das unberuehrte Projekt entsteht im
        Beispielordner und nicht im Vibe-Workspace. Fehlerfall: die
        Vorauswahl ist der Standard-/Vibe-Workspace, die Warnung fehlt
        oder folgt der Auswahl nicht.
        """
        sample = self.add_sample_root()
        name = "on4folderdefault"
        try:
            panel = self.open_step("finish", language="en")
            form = self.project_form(panel)
            select = self.folder_select(form)
            values = select.locator("option").evaluate_all(
                "nodes => nodes.map(n => n.value)")
            self.assertIn(str(self.root), values, repr(values))
            self.assertIn(str(sample), values, repr(values))
            self.wait_until(
                lambda: select.input_value() == str(sample),
                timeout=15,
                message="Die Vorauswahl ist nicht der Entwicklungsordner: "
                + repr(select.input_value() if select.count() else "fehlt"))
            self.assert_workspace_warning_hidden(form)

            select.select_option(str(self.root))
            self.assertEqual(str(self.root), select.input_value())
            self.assert_workspace_warning_visible(form)

            select.select_option(str(sample))
            self.assertEqual(str(sample), select.input_value())
            self.assert_workspace_warning_hidden(form)

            self.create_project_in_form(name)
            self.wait_until(
                lambda: (sample / name / ".vibe" / "project.env").is_file(),
                timeout=20,
                message="Das unberuehrte Projekt fehlt im Entwicklungsordner")
            self.assertFalse(
                (self.root / name).exists(),
                "Das Projekt landete im Vibe-Workspace statt im "
                "vorausgewaehlten Entwicklungsordner")
        finally:
            self.cleanup_folder_project(name, sample)
        self.assert_no_page_errors()

    def test_project_form_preselects_workspace_and_warns_if_no_dev_folder(self):
        """Vorbedingung: nur der Vibe-Workspace ist ein Root (die Fixture
        entfernt den Beispielordner vor jedem Fall), EN.

        Aktion: Abschlussschritt oeffnen und die Ordnerauswahl lesen.
        Erwartung: der Vibe-Workspace ist vorausgewaehlt und die
        Workspace-Warnung ist sofort sichtbar und nicht ``hidden``.
        Fehlerfall: ohne Entwicklungsordner bleibt die Vorauswahl leer
        oder die Warnung vor dem Workspace fehlt.
        """
        panel = self.open_step("finish", language="en")
        form = self.project_form(panel)
        select = self.folder_select(form)
        values = select.locator("option").evaluate_all(
            "nodes => nodes.map(n => n.value)")
        self.assertIn(str(self.root), values, repr(values))
        self.assertNotIn(str(self.sample_dir()), values, repr(values))
        self.wait_until(
            lambda: select.input_value() == str(self.root),
            timeout=15,
            message="Ohne Entwicklungsordner ist nicht der Vibe-Workspace "
            "vorausgewaehlt: "
            + repr(select.input_value() if select.count() else "fehlt"))
        self.assert_workspace_warning_visible(form)
        self.assert_no_page_errors()

    def test_project_form_sends_the_selected_folder_and_creates_the_project_there(self):
        """Vorbedingung: Standardordner und Beispielordner sind die Roots, EN.

        Aktion: im Abschlussschritt den Beispielordner waehlen und das
        Projekt anlegen.
        Erwartung: POST /api/new traegt ``folder`` mit dem Beispielordner;
        das Projekt entsteht dort und nicht im Standardordner.
        Fehlerfall: die Auswahl wird nicht gesendet oder geht verloren.
        """
        sample = self.add_sample_root()
        name = "on4folderchosen"
        posts = []

        def on_new(request):
            if request.method == "POST" and request.url.endswith("/api/new"):
                try:
                    posts.append(json.loads(request.post_data or "{}"))
                except ValueError:
                    posts.append({})

        self.page.on("request", on_new)
        try:
            panel = self.open_step("finish", language="en")
            form = self.project_form(panel)
            select = self.folder_select(form)
            select.select_option(str(sample))
            self.assertEqual(str(sample), select.input_value())

            self.create_project_in_form(name)
            self.wait_until(
                lambda: (sample / name / ".vibe" / "project.env").is_file(),
                timeout=20,
                message="Das Projekt fehlt im gewaehlten Entwicklungsordner")
            self.assertFalse(
                (self.root / name).exists(),
                "Das Projekt landete im Standardordner statt im gewaehlten")
            self.wait_until(lambda: bool(posts), timeout=10,
                            message="Kein POST /api/new wurde gesendet")
            self.assertEqual(name, posts[-1].get("name"), repr(posts))
            self.assertEqual(str(sample), posts[-1].get("folder"), repr(posts))
        finally:
            self.cleanup_folder_project(name, sample)
        self.assert_no_page_errors()

    def test_project_form_without_loadable_roots_omits_folder_choice_and_uses_default(self):
        """Vorbedingung: GET /api/roots ist nicht ladbar (Route abgebrochen), EN.

        Aktion: Abschlussschritt oeffnen und ein Projekt anlegen.
        Erwartung: das Formular zeigt keine Ordnerauswahl, und das Projekt
        entsteht trotzdem im effektiven Standardordner (Server-Default).
        Fehlerfall: das Formular haengt an der Root-Liste oder die Anlage
        scheitert ohne Auswahl.
        """
        name = "on4folderfallback"

        def abort_roots(route):
            route.abort()

        self.page.route("**/api/roots*", abort_roots)
        try:
            panel = self.open_step("finish", language="en")
            form = self.project_form(panel)
            types = form.locator("[data-nv-project-type] option")
            self.wait_until(lambda: types.count() > 0, timeout=20,
                            message="Es sind keine Projekttypen vorhanden")
            self.page.wait_for_timeout(500)
            self.assertEqual(
                0, form.locator("[data-nv-project-folder]").count(),
                "Ohne ladbare Root-Liste darf keine Ordnerauswahl erscheinen")

            self.create_project_in_form(name)
            self.wait_until(
                lambda: (self.root / name / ".vibe" / "project.env").is_file(),
                timeout=20,
                message="Das Projekt fehlt im Standardordner")
        finally:
            try:
                self.page.unroute("**/api/roots*", abort_roots)
            except Exception:  # noqa: BLE001 - Aufraeumen darf nicht maskieren
                pass
            self.cleanup_folder_project(name)
        self.assert_no_page_errors()

    def guide_form(self, panel):
        """Den optionalen Projektleitfaden nach der Erzeugung erwarten."""
        guide = panel.locator(
            "[data-nv-first-project] [data-nv-project-guide]")
        guide.wait_for(state="visible", timeout=15000)
        return guide

    def guide_fields(self, guide):
        return guide.locator("[data-nv-project-guide-field]")

    def record_guide_posts(self, posts):
        """POST /api/guide mit action/answers als Diktaten aufzeichnen."""
        def on_request(request):
            if (request.method == "POST"
                    and request.url.endswith("/api/guide")):
                try:
                    posts.append(json.loads(request.post_data or "{}"))
                except ValueError:
                    posts.append({})
        self.page.on("request", on_request)

    def assert_guide_visible_with_eight_fields(self, panel):
        """Der Projektleitfaden ist sichtbar und trägt acht Felder."""
        guide = panel.locator(
            "[data-nv-first-project] [data-nv-project-guide]")
        self.wait_until(
            lambda: guide.count() == 1 and guide.first.is_visible()
            and self.guide_fields(guide).count() == len(self.GUIDE_STEP_IDS),
            timeout=20,
            message="Der Projektleitfaden ist nicht mit acht Feldern "
            "sichtbar")
        ids = self.guide_fields(guide).evaluate_all(
            "nodes => nodes.map(n => n.getAttribute("
            "'data-nv-project-guide-field'))")
        self.assertEqual(
            set(self.GUIDE_STEP_IDS), set(ids),
            "Die Leitfaden-Felder entsprechen nicht dem Vertrag: "
            + repr(ids))
        return guide

    def assert_no_guide_visible(self, panel):
        """Kein Projektleitfaden steht (mehr) im Abschlussschritt."""
        guide = panel.locator(
            "[data-nv-first-project] [data-nv-project-guide]")
        self.wait_until(
            lambda: guide.count() == 0 or not guide.first.is_visible(),
            timeout=15,
            message="Der Projektleitfaden wurde wieder gezeigt")
        return guide

    def tracked_project_guide(self):
        return self.get_setup().get("project_guide")

    def wait_tracked_project_guide(self, name, state):
        """Wartet, bis der Server den Leitfaden so vermerkt führt."""
        self.wait_until(
            lambda: (self.tracked_project_guide() or {}).get("name") == name
            and (self.tracked_project_guide() or {}).get("state") == state,
            timeout=15,
            message="Der Server vermerkt den Leitfaden fuer %s nicht als "
            "%s: %r" % (name, state, self.tracked_project_guide()))
        return self.tracked_project_guide()

    def reload_and_open_finish(self):
        """Seite echt neu laden und zum Abschlussschritt zurückkehren."""
        self.page.reload()
        self.page.locator(
            "main#nv-main[data-nv-view='setup']").wait_for(
            state="visible", timeout=25000)
        self.select_step("finish")
        return self.panel()

    def record_guide_traffic(self, guide_gets, setup_posts, guide_posts):
        """GET /api/guide und POST /api/setup bzw. /api/guide aufzeichnen."""
        def on_request(request):
            path = request.url.split("?", 1)[0]
            if request.method == "GET" and path.endswith("/api/guide"):
                guide_gets.append(request.url)
            elif request.method == "POST" and path.endswith("/api/setup"):
                try:
                    setup_posts.append(
                        json.loads(request.post_data or "{}"))
                except ValueError:
                    setup_posts.append({})
            elif request.method == "POST" and path.endswith("/api/guide"):
                try:
                    guide_posts.append(
                        json.loads(request.post_data or "{}"))
                except ValueError:
                    guide_posts.append({})
        self.page.on("request", on_request)

    def assert_finish_step_selected(self):
        """Nach Leitfaden-Aktionen bleibt der Abschlussschritt ausgewaehlt."""
        self.wait_until(
            lambda: "#/setup/package" not in self.page.url,
            timeout=20,
            message="Der alte Paket-Schritt wurde erneut geoeffnet "
            + "(URL: " + self.page.url + ")")
        tab = self.page.locator("[role='tab'][data-nv-step='finish']")
        self.wait_until(
            lambda: tab.get_attribute("aria-selected") == "true",
            timeout=10, message="Der Abschlussschritt ist nicht ausgewaehlt")
        self.assertIn("#/setup", self.page.url,
                      "Die Ansicht verliess den Assistenten")

    def test_project_form_is_cleared_after_creation_and_guide_completion(self):
        """Vorbedingung: Abschlussschritt ohne Projekt, EN.

        Aktion: Projekt anlegen, Leitfaden ueberspringen. Erwartung: das
        Projektformular haelt den angelegten Namen nicht als ausfuellbaren
        Duplikat-Wert -- es ist leer (oder gesperrt/entfernt mit dem neuen
        Projekt in der Paketauswahl) und ein erneuter Klick legt kein
        zweites Projekt an. Fehlerfall: Name und aktive Anlage bleiben
        stehen und erlauben eine versehentliche Doppelanlage.
        """
        name = "on4projclear"
        posts = []
        self.page.on("request", lambda request: posts.append(request)
                     if request.method == "POST"
                     and request.url.endswith("/api/new") else None)

        panel = self.create_project_via_ui(name, language="en")
        guide = self.guide_form(panel)
        # While the guide replaces the form, the name field is not offered.
        name_field = self.page.locator("[data-nv-project-name]")
        self.assertTrue(
            name_field.count() == 0 or not name_field.first.is_visible(),
            "Das Projektformular blieb waehrend des Leitfadens sichtbar")
        guide.locator("[data-nv-project-guide-skip]").click()
        self.assert_finish_step_selected()

        self.assertTrue((self.root / name / ".vibe" / "project.env").exists(),
                        "Das Projekt wurde nicht angelegt")
        self.assertEqual(1, self.project_names().count(name),
                         "Das Projekt ist nicht genau einmal vorhanden: "
                         + repr(self.project_names()))

        field = panel.locator("[data-nv-project-name]")
        create = panel.locator("[data-nv-project-create]")
        if field.count() > 0 and field.first.is_visible():
            self.assertEqual(
                "", field.first.input_value(),
                "Das Namensfeld behielt den angelegten Projektnamen: "
                + repr(field.first.input_value()))
            if create.count() > 0 and not create.first.is_disabled():
                before = len(posts)
                create.first.evaluate("node => node.click()")
                self.page.wait_for_timeout(600)
                self.assertEqual(
                    before, len(posts),
                    "Ein Klick auf das geleerte Formular legte erneut ein "
                    "Projekt an")
        else:
            # Form locked/gone is equally acceptable; the created project
            # must then be the package form's selection.
            package = panel.locator("[data-nv-first-package]")
            package.wait_for(state="visible", timeout=20000)
            project = package.locator("[data-nv-package-project]")
            self.assertEqual(name, project.input_value())
        self.assertEqual(1, self.project_names().count(name))
        self.assert_no_page_errors()

    def test_project_creation_stays_in_setup_and_shows_guide_fields(self):
        """Vorbedingung: Abschlussschritt, DE und EN, 390 x 844 px.

        Aktion: gueltigen Namen und Typ waehlen und anlegen. Erwartung: die
        Ansicht bleibt im Assistenten (``#/setup``, kein ``#/project/...``),
        der optionale Projektleitfaden zeigt genau ein Textfeld je Schritt,
        Speichern/Ueberspringen/Status sind vorhanden, die Sektion ist in
        beiden Sprachen übersetzt und die Seite scrollt nicht horizontal.
        Nach jeder Sprache wird der Leitfaden übersprungen, damit die
        nächste Sprache wieder mit dem leeren Projektformular startet; ein
        offener Leitfaden würde sonst serverseitig vermerkt und nach der
        Rückkehr in den Schritt wiederhergestellt. Fehlerfall: die UI
        springt in die Projektansicht oder der Leitfaden fehlt.
        """
        self.page.set_viewport_size({"width": 390, "height": 844})
        guide_texts = {}
        for language, name in (
                ("de", "on4guideviewde"), ("en", "on4guideviewen")):
            with self.subTest(language=language):
                panel = self.create_project_via_ui(name, language=language)
                self.page.wait_for_timeout(500)
                self.assertIn("#/setup", self.page.url,
                              "Die Ansicht verliess den Assistenten")
                self.assertNotIn("#/project/", self.page.url,
                                 "Die Ansicht navigierte in die Projektansicht")
                guide = self.guide_form(panel)

                fields = self.guide_fields(guide)
                self.assertEqual(
                    len(self.GUIDE_STEP_IDS), fields.count(),
                    "Es gibt nicht acht Leitfaden-Felder: "
                    + repr(fields.count()))
                ids = fields.evaluate_all(
                    "nodes => nodes.map(n => n.getAttribute("
                    "'data-nv-project-guide-field'))")
                self.assertEqual(
                    set(self.GUIDE_STEP_IDS), set(ids),
                    "Die Leitfaden-Schritte entsprechen nicht dem Vertrag: "
                    + repr(ids))
                tags = fields.evaluate_all(
                    "nodes => nodes.map(n => n.tagName.toLowerCase())")
                self.assertTrue(
                    all(tag == "textarea" for tag in tags),
                    "Nicht alle Leitfaden-Felder sind Textareas: " + repr(tags))
                # Die beiden optionalen Schritte bleiben als optional
                # gekennzeichnet, der erste Pflichtschritt nicht.
                label_entries = guide.evaluate(
                    """guide => Array.from(guide.querySelectorAll(
                          '[data-nv-project-guide-field]')).map(field => {
                        const label = guide.querySelector(
                          'label[for="' + field.id + '"]');
                        return {
                          id: field.getAttribute(
                            'data-nv-project-guide-field'),
                          label: label
                            ? (label.innerText || label.textContent || '')
                            : ''
                        };
                      })""")
                label_by_id = {
                    entry["id"]: entry["label"] for entry in label_entries}
                self.assertEqual(
                    set(self.GUIDE_STEP_IDS), set(label_by_id),
                    "Die Leitfaden-Beschriftungen fehlen für Schritte: "
                    + repr(sorted(label_by_id)))
                for step_id in ("entscheidungen", "offene_fragen"):
                    with self.subTest(step=step_id, language=language):
                        self.assertIn(
                            "(optional)", label_by_id[step_id].lower(),
                            "Der optionale Schritt %s ist im "
                            "Setup-Leitfaden nicht als optional "
                            "gekennzeichnet (%s): %r"
                            % (step_id, language, label_by_id[step_id]))
                self.assertNotIn(
                    "(optional)", label_by_id["ziel"].lower(),
                    "Der Pflichtschritt ziel ist im Setup-Leitfaden "
                    "fälschlich als optional gekennzeichnet (%s): %r"
                    % (language, label_by_id["ziel"]))
                self.assertIn(
                    "optional",
                    (guide.inner_text() or "").lower(),
                    "Der Setup-Leitfaden erklärt die Optionalität nicht "
                    "in " + language)

                guide.locator("[data-nv-project-guide-save]").wait_for(
                    state="visible", timeout=20000)
                guide.locator("[data-nv-project-guide-skip]").wait_for(
                    state="visible", timeout=20000)
                self.assertEqual(
                    1, guide.locator("[data-nv-project-guide-status]").count(),
                    "Die Statuszeile des Leitfadens fehlt")

                self.assertTrue(
                    (self.root / name / ".vibe" / "project.env").exists(),
                    "Das Projekt wurde nicht angelegt")
                text = (guide.inner_text() or "").strip()
                self.assertTrue(text, "Der Leitfaden ist in " + language + " leer")
                guide_texts[language] = text
                assert_no_horizontal_scroll(self, language)
                # Den offenen Leitfaden ueberspringen, bevor die naechste
                # Sprache ein Projekt anlegt: Er wird serverseitig als
                # offen vermerkt und wuerde nach der Rueckkehr in den
                # Abschlussschritt statt des leeren Formulars wieder
                # erscheinen.
                guide.locator("[data-nv-project-guide-skip]").click()
                self.wait_tracked_project_guide(name, "skipped")
                self.assert_no_guide_visible(panel)
        if "de" in guide_texts and "en" in guide_texts:
            self.assertNotEqual(
                guide_texts["de"], guide_texts["en"],
                "Der Projektleitfaden ist nicht zweisprachig (DE/EN identisch)")
        self.assert_no_page_errors()

    def test_project_guide_save_writes_spec_and_stays_on_finish(self):
        """Vorbedingung: Abschlussschritt, EN, noch kein SPEC.md.

        Aktion: Projekt anlegen, alle acht Leitfaden-Felder fuellen und
        speichern. Erwartung: POST /api/guide mit ``action='save'`` und den
        eingegebenen Antworten; SPEC.md existiert und enthaelt jeden
        eingegebenen Text; danach bleibt ``finish`` ausgewaehlt, statt zum
        alten Paket-Schritt zu wechseln. Fehlerfall: der Speichervorgang
        schreibt nichts oder oeffnet einen separaten Schritt.
        """
        name = "on4guidesave"
        guide_posts = []
        self.record_guide_posts(guide_posts)

        panel = self.create_project_via_ui(name, language="en")
        guide = self.guide_form(panel)
        fields = self.guide_fields(guide)
        self.assertEqual(
            len(self.GUIDE_STEP_IDS), fields.count(),
            "Es gibt nicht acht Leitfaden-Felder: " + repr(fields.count()))

        answers = {}
        for step_id in self.GUIDE_STEP_IDS:
            value = "GH317-%s-%s" % (step_id, name)
            answers[step_id] = value
            guide.locator(
                "[data-nv-project-guide-field='%s']" % step_id).fill(value)

        guide.locator("[data-nv-project-guide-save]").click()
        self.assert_finish_step_selected()

        spec = self.root / name / "SPEC.md"
        self.wait_until(lambda: spec.exists(), timeout=15,
                        message="SPEC.md wurde nicht angelegt")
        spec_text = spec.read_text(encoding="utf-8")
        for step_id, value in answers.items():
            self.assertIn(
                value, spec_text,
                "Die Antwort zu " + step_id + " fehlt in SPEC.md")

        self.assertTrue(guide_posts, "POST /api/guide wurde nicht gesendet")
        self.assertEqual(
            "save", guide_posts[0].get("action"),
            "Die Guide-Aktion ist nicht 'save': " + repr(guide_posts[0]))
        saved_answers = guide_posts[0].get("answers") or {}
        for step_id, value in answers.items():
            self.assertEqual(
                value, saved_answers.get(step_id),
                "Die Antwort " + step_id + " fehlt im POST: "
                + repr(saved_answers))
        self.assert_no_page_errors()

    def test_project_guide_skip_writes_nothing_and_stays_on_finish(self):
        """Vorbedingung: Abschlussschritt, DE, noch kein SPEC.md.

        Aktion: Projekt anlegen und den Leitfaden ueberspringen. Erwartung:
        kein POST /api/guide mit ``action='save'``, kein SPEC.md und danach
        bleibt ``finish`` ausgewaehlt. Fehlerfall: der Sprung schreibt doch
        ein SPEC.md oder oeffnet einen separaten Schritt.
        """
        name = "on4guideskip"
        guide_posts = []
        self.record_guide_posts(guide_posts)

        panel = self.create_project_via_ui(name, language="de")
        guide = self.guide_form(panel)
        guide.locator("[data-nv-project-guide-skip]").click()
        self.assert_finish_step_selected()

        self.assertEqual(
            [], guide_posts,
            "Beim Ueberspringen wurde /api/guide gerufen: " + repr(guide_posts))
        self.assertFalse(
            (self.root / name / "SPEC.md").exists(),
            "Beim Ueberspringen wurde doch SPEC.md angelegt")
        self.assert_no_page_errors()

    def test_open_project_guide_survives_reload_until_skipped(self):
        """Vorbedingung: Abschlussschritt ohne Projekt, DE.

        Aktion: Projekt anlegen (Leitfaden erscheint), Seite neu laden,
        Leitfaden dort überspringen und erneut neu laden. Erwartung: nach
        dem ersten Neuladen steht der Leitfaden mit acht Feldern wieder im
        Abschlussschritt und wird für dasselbe Projekt geladen; das
        Überspringen meldet ``skipped`` an den Server, ruft kein
        ``/api/guide`` und schreibt kein SPEC.md. Nach dem zweiten
        Neuladen kommt der Leitfaden nicht zurück. Fehlerfall: das
        Neuladen ersetzt den offenen Leitfaden wieder durch das leere
        Erstprojekt-Formular.
        """
        name = "on4guidepersist"
        guide_gets, setup_posts, guide_posts = [], [], []
        self.record_guide_traffic(guide_gets, setup_posts, guide_posts)

        panel = self.create_project_via_ui(name, language="de")
        self.assert_guide_visible_with_eight_fields(panel)
        self.wait_tracked_project_guide(name, "open")

        del guide_gets[:]
        del setup_posts[:]
        del guide_posts[:]
        panel = self.reload_and_open_finish()
        self.assert_finish_step_selected()
        guide = self.assert_guide_visible_with_eight_fields(panel)
        self.wait_until(
            lambda: any(("name=%s" % name) in url for url in guide_gets),
            timeout=15,
            message="Nach dem Neuladen wurde der Leitfaden nicht für %s "
            "geladen: %r" % (name, guide_gets))
        self.assertEqual(
            "open",
            (self.tracked_project_guide() or {}).get("state"))

        del setup_posts[:]
        del guide_posts[:]
        guide.locator("[data-nv-project-guide-skip]").click()
        self.wait_tracked_project_guide(name, "skipped")
        self.assert_no_guide_visible(panel)
        self.assertTrue(
            any(post.get("action") == "project_guide"
                and post.get("name") == name
                and post.get("state") == "skipped"
                for post in setup_posts),
            "Das Ueberspringen meldete den Leitfaden nicht als "
            "uebersprungen: " + repr(setup_posts))
        self.assertEqual(
            [], guide_posts,
            "Beim Ueberspringen wurde /api/guide gerufen: "
            + repr(guide_posts))
        self.assertFalse(
            (self.root / name / "SPEC.md").exists(),
            "Beim Ueberspringen wurde doch SPEC.md angelegt")

        panel = self.reload_and_open_finish()
        self.assert_no_guide_visible(panel)
        self.wait_until(
            lambda: panel.locator("[data-nv-project-name]").count() > 0
            and panel.locator("[data-nv-project-name]").first.is_visible(),
            timeout=15,
            message="Nach dem Ueberspringen kehrte das Projektformular "
            "nicht sauber zurueck")
        self.assertEqual(
            "skipped",
            (self.tracked_project_guide() or {}).get("state"),
            "Der uebersprungene Leitfaden wurde nach dem Neuladen wieder "
            "als offen geführt")
        self.assert_no_page_errors()

    def test_saved_project_guide_is_not_restored_after_reload(self):
        """Vorbedingung: Abschlussschritt ohne Projekt, EN.

        Aktion: Projekt anlegen, Seite neu laden, den wieder erschienenen
        Leitfaden füllen und speichern, dann erneut neu laden. Erwartung:
        der Leitfaden kommt nach dem Neuladen mit acht Feldern zurück,
        das Speichern schreibt SPEC.md in das angelegte Projekt und dreht
        den Serververmerk auf ``saved``; nach dem zweiten Neuladen ist
        kein Leitfaden mehr zu sehen. Fehlerfall: ein gespeicherter
        Leitfaden wird nach dem Neuladen erneut geöffnet.
        """
        name = "on4guidesavereload"

        panel = self.create_project_via_ui(name, language="en")
        self.assert_guide_visible_with_eight_fields(panel)
        self.wait_tracked_project_guide(name, "open")

        panel = self.reload_and_open_finish()
        guide = self.assert_guide_visible_with_eight_fields(panel)

        answers = {}
        for step_id in self.GUIDE_STEP_IDS:
            value = "GH455-%s-%s" % (step_id, name)
            answers[step_id] = value
            guide.locator(
                "[data-nv-project-guide-field='%s']" % step_id).fill(value)
        guide.locator("[data-nv-project-guide-save]").click()

        spec = self.root / name / "SPEC.md"
        self.wait_until(
            lambda: spec.exists()
            and (self.tracked_project_guide() or {}).get("state") == "saved"
            and (self.tracked_project_guide() or {}).get("name") == name,
            timeout=20,
            message="Das Speichern schloss den Leitfaden nicht ab: %r"
            % (self.tracked_project_guide(),))
        spec_text = spec.read_text(encoding="utf-8")
        for step_id, value in answers.items():
            self.assertIn(value, spec_text,
                          "Die Antwort zu " + step_id + " fehlt in SPEC.md")

        panel = self.reload_and_open_finish()
        self.assert_no_guide_visible(panel)
        self.assertEqual(
            "saved",
            (self.tracked_project_guide() or {}).get("state"),
            "Der gespeicherte Leitfaden wurde nach dem Neuladen wieder "
            "als offen geführt")
        self.assertTrue(spec.exists(), "SPEC.md ging beim Neuladen verloren")
        self.assert_no_page_errors()

    def test_project_guide_keeps_new_project_selected_for_package_form(self):
        """Vorbedingung: ein bereits vorhandenes Projekt, dessen Name vor dem
        neuen liegt, daher ``ensureSelectedProject()`` beim Leeren der
        Auswahl genau dieses Projekt zurueckgibt.

        Aktion: Neues Projekt im Abschlussschritt anlegen und den Leitfaden
        ueberspringen. Erwartung: das Arbeitspaketformular im selben Schritt
        hat das gerade angelegte Projekt als Wert. Fehlerfall: waehrend
        ``syncOnce`` ersetzt ``ensureSelectedProject()`` die Auswahl durch das
        aeltere Projekt und das Paketformular zeigt dieses statt des neuen.
        """
        old = "on4aaa-vorhanden"
        name = "on4zz-guide-neu"
        self.create_project_on_disk(old, with_verify=False)
        self.assertEqual(
            [old], self.project_names(),
            "Vorbedingung: das aeltere Projekt ist nicht das einzige: "
            + repr(self.project_names()))

        panel = self.create_project_via_ui(name, language="en")
        guide = self.guide_form(panel)
        guide.locator("[data-nv-project-guide-skip]").click()
        self.assert_finish_step_selected()

        package_form = self.panel().locator("[data-nv-first-package]")
        package_form.wait_for(state="visible", timeout=20000)
        project = package_form.locator("[data-nv-package-project]")
        project.wait_for(state="visible", timeout=20000)
        self.assertEqual(
            name, project.input_value(),
            "Das Paketformular zeigt nicht das neu angelegte Projekt: "
            + repr(project.input_value()))
        self.assert_no_page_errors()


# ---------------------------------------------------------------------------
# Schritt 6: Erstes Arbeitspaket
# ---------------------------------------------------------------------------

class PackageStepUITest(_GH292SetupBase):
    """Arbeitspaketformular auf ``finish``: Vorlage, Text und offenes Ticket."""

    def package_ticket_rows(self, name):
        doc = json.loads(
            (self.root / name / ".vibe" / "tickets.json").read_text(
                encoding="utf-8"))
        return doc["tickets"]

    def test_package_form_is_cleared_or_locked_after_success_no_duplicate(self):
        """Vorbedingung: ein Projekt, Abschlussschritt mit Paketformular, EN.

        Aktion: Titel/Ziel/Kriterien fuellen und Arbeitspaket anlegen,
        danach erneut ausloesen. Erwartung: genau ein offenes Ticket mit
        der vergebenen ID als Ergebnis; die Felder stehen nicht mehr
        ausfuellbar mit den alten Werten da und der Anlegen-Knopf ist
        gesperrt oder entfernt, sodass kein zweites Ticket entsteht.
        Fehlerfall: gefuelltes Formular mit aktivem Knopf erlaubt eine
        versehentliche Doppelanlage per zweitem Klick.
        """
        name = "on4packlock"
        self.create_project_on_disk(name, with_verify=False)
        panel = self.open_step("finish", language="en")
        package = panel.locator("[data-nv-first-package]")
        package.wait_for(state="visible", timeout=20000)

        title = "Paket ohne Doppelanlage"
        goal = "Ein Nutzer legt das erste Paket genau einmal an."
        criteria = "Kein zweites Ticket nach erneutem Ausloesen."
        package.locator("[data-nv-package-title]").fill(title)
        package.locator("[data-nv-package-goal]").fill(goal)
        package.locator("[data-nv-package-criteria]").fill(criteria)
        package.locator("[data-nv-package-save]").click()

        result = package.locator("[data-nv-package-result]")
        self.wait_until(
            lambda: result.count() > 0 and result.is_visible(),
            timeout=20, message="Das Arbeitspaket wurde nicht angelegt")
        tickets = self.package_ticket_rows(name)
        self.assertEqual(1, len(tickets),
                         "Es wurde nicht genau ein Ticket angelegt: "
                         + repr(tickets))
        self.assertEqual("open", tickets[0]["state"])
        self.assertEqual(title, tickets[0]["title"])
        self.assertIn(tickets[0]["id"], result.inner_text() or "")

        save = package.locator("[data-nv-package-save]")
        fields = [
            package.locator("[data-nv-package-title]"),
            package.locator("[data-nv-package-goal]"),
            package.locator("[data-nv-package-criteria]"),
        ]
        save_gone = save.count() == 0 or not save.first.is_visible()
        if not save_gone:
            self.assertTrue(
                save.first.is_disabled(),
                "Der Anlegen-Knopf blieb nach dem Erfolg aktiv und "
                "erlaubt eine Doppelanlage")
        for field in fields:
            if field.count() and field.first.is_visible():
                self.assertTrue(
                    field.first.is_disabled()
                    or not field.first.input_value().strip(),
                    "Ein Paketfeld blieb nach dem Erfolg ausfuellbar "
                    "gefuellt: " + repr(field.first.input_value()))

        # Functional guard: triggering the (locked/gone) save again must
        # not create a second ticket with the same values.
        if save.count() > 0:
            save.first.evaluate("node => node.click()")
        self.page.wait_for_timeout(700)
        tickets_after = self.package_ticket_rows(name)
        self.assertEqual(1, len(tickets_after),
                         "Der zweite Ausloeser legte ein Duplikat an: "
                         + repr(tickets_after))
        self.assertEqual(tickets[0]["id"], tickets_after[0]["id"])
        self.assert_no_page_errors()

    def test_package_template_edit_save_creates_one_open_ticket_with_id(self):
        """Vorbedingung: ein Projekt, Abschlussschritt mit Paketformular, EN.

        Aktion: Projekt waehlen, Vorlage einsetzen, Titel/Ziel/Kriterien
        frei umschreiben und speichern. Erwartung: genau ein Ticket mit
        ``state="open"``, dem eingegebenen Titel und einer Beschreibung mit
        Ziel und jedem Kriterium; die vergebene ID wird angezeigt.
        """
        name = "on4package"
        self.create_project_on_disk(name, with_verify=False)
        panel = self.open_step("finish", language="en")
        package = panel.locator("[data-nv-first-package]")
        package.wait_for(state="visible", timeout=20000)
        project = package.locator("[data-nv-package-project]")
        project.wait_for(state="visible", timeout=20000)
        self.assertEqual(name, project.input_value())

        package.locator("[data-nv-package-template]").click()
        title_field = package.locator("[data-nv-package-title]")
        self.wait_until(
            lambda: bool(title_field.input_value()),
            timeout=10, message="Die Vorlage fuellte den Titel nicht")
        self.assertIn("First", title_field.input_value(),
                      "Die Vorlage ist nicht in der UI-Sprache")

        title = "Erstes Paket ohne Terminal"
        goal = "Ein neuer Nutzer startet einen Run ohne Konfigurationsdatei."
        criteria = "Keine horizontale Scrollleiste bei 390 px.\nDie Meldung nennt die Einstellung."
        title_field.fill(title)
        package.locator("[data-nv-package-goal]").fill(goal)
        package.locator("[data-nv-package-criteria]").fill(criteria)
        package.locator("[data-nv-package-save]").click()

        result = package.locator("[data-nv-package-result]")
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
        self.assertIn(
            goal + "\n\n## Akzeptanzkriterien\n\n", description,
            "Die Beschreibung nennt nicht kanonisch Ziel und Überschrift: "
            + repr(description))
        self.assertIn("## Akzeptanzkriterien", description,
                      "Die gespeicherte Beschreibung hat keine "
                      "Akzeptanzkriterien-Überschrift: " + repr(description))
        for line in criteria.splitlines():
            if line.strip():
                self.assertIn(line.strip(), description)
                self.assertIn("- [ ] " + line.strip(), description,
                              "Die gespeicherte Beschreibung hat keine "
                              "Checkbox-Zeile für " + repr(line.strip())
                              + ": " + repr(description))
        self.assertRegex(
            result.inner_text() or "",
            re.compile(r"\b%s\b" % re.escape(ticket["id"])),
            "Die vergebene Ticket-ID wird nicht angezeigt")
        self.assert_no_page_errors()


# ---------------------------------------------------------------------------
# GH-340: kein Run-Start, kein Skip/Reset; Demo nur im Abschlussschritt
# ---------------------------------------------------------------------------

class OnboardingControlsUITest(_GH292SetupBase):
    """Der Assistent bietet nur noch die Schritte und den Demo-Einstieg.

    Seit GH-340 fehlen die früheren Fußzeilen-Knöpfe ``Run starten``,
    ``Überspringen`` und ``Zurücksetzen`` ohne Ersatz; der Demo-Knopf steht
    mit Erklärung ausschließlich im Abschlussschritt ``finish``.
    """

    REMOVED_CONTROLS = (
        "[data-nv-setup-run]",
        "[data-nv-setup-run-hint]",
        "[data-nv-setup-run-error]",
        "[data-nv-setup-run-explanation]",
        "[data-nv-setup-skip]",
        "[data-nv-setup-reset]",
    )
    REMOVED_LABELS = {
        "de": ("Run starten", "Überspringen", "Zurücksetzen"),
        "en": ("Start run", "Skip", "Reset"),
    }
    DEMO_LABELS = {"de": "Demo ansehen", "en": "View demo"}

    def visible_button_labels(self):
        """Beschriftungen aller sichtbaren Knöpfe im Assistenten."""
        return self.page.evaluate("""() => Array.from(
          document.querySelectorAll('[data-nv-setup] button'))
          .filter(node => node.offsetWidth || node.offsetHeight
                          || node.getClientRects().length)
          .map(node => (node.innerText || '').trim())""")

    def demo_explanation(self, panel):
        """Sichtbare Erklärungsabsätze zum Demo-Knopf ohne dessen Beschriftung.

        Der Vertrag verlangt einen Erklärungstext neben dem Knopf; er steht
        als Absatz im Abschlussschritt.
        """
        return panel.evaluate("""root => {
          const button = root.querySelector('[data-nv-demo-open]');
          if (!button) return '';
          const label = (button.innerText || '').trim();
          return Array.from(root.querySelectorAll('p, li'))
            .filter(node => !node.contains(button))
            .filter(node => node.offsetWidth || node.offsetHeight
                            || node.getClientRects().length)
            .map(node => (node.innerText || '').trim())
            .filter(text => text && text !== label && /demo/i.test(text))
            .join('\\n');
        }""")

    def test_setup_has_no_skip_reset_or_run_controls_in_de_and_en(self):
        """Vorbedingung: Assistent in DE und EN, 390 px.

        Aktion: alle sechs Schritte öffnen. Erwartung: weder die Selektoren
        noch die Beschriftungen der entfernten Knöpfe ``Run starten``,
        ``Überspringen`` und ``Zurücksetzen`` erscheinen irgendwo im
        Assistenten; es gibt kein horizontales Scrollen. Fehlerfall: ein
        Knopf bleibt stehen oder die Ansicht bricht auf schmalen Displays.
        """
        self.page.set_viewport_size({"width": 390, "height": 844})
        for language in ("de", "en"):
            for step in setup_ui.STEP_IDS:
                with self.subTest(language=language, step=step):
                    self.open_step(step, language=language)
                    for selector in self.REMOVED_CONTROLS:
                        self.assertEqual(
                            0, self.page.locator(selector).count(),
                            "Der entfernte Knopf erscheint weiterhin: " + selector)
                    labels = self.visible_button_labels()
                    for removed in self.REMOVED_LABELS[language]:
                        self.assertNotIn(
                            removed, labels,
                            "Der entfernte Knopf " + repr(removed)
                            + " ist noch sichtbar: " + repr(labels))
                    assert_no_horizontal_scroll(self, language + " " + step)
        self.assert_no_page_errors()

    def test_finish_step_shows_the_demo_button_with_a_bilingual_explanation(self):
        """Vorbedingung: Assistent ohne Projekt, DE und EN.

        Aktion: den Abschlussschritt öffnen und die Demo-Präsentation lesen.
        Erwartung: genau ein bedienbarer ``Demo ansehen``/``View demo``-Knopf
        steht im Abschlussschritt, daneben ein sichtbarer Erklärungsabsatz, der
        die Demo nennt und je Sprache anders lautet; auf den übrigen Schritten
        fehlt der Knopf. Fehlerfall: der Knopf bleibt im globalen Fußbereich
        oder die Erklärung fehlt bzw. ist nicht übersetzt.
        """
        explanations = {}
        for language in ("de", "en"):
            with self.subTest(language=language):
                panel = self.open_step("finish", language=language)
                button = panel.locator("[data-nv-demo-open]")
                self.assertEqual(
                    1, button.count(),
                    "Der Abschlussschritt bietet keinen Demo-Knopf an")
                self.assertTrue(button.first.is_visible(),
                                "Der Demo-Knopf ist nicht sichtbar")
                self.assertTrue(
                    button.first.is_enabled(),
                    "Der Demo-Knopf ist ohne OpenCode/Projekt gesperrt")
                self.assertEqual(
                    self.DEMO_LABELS[language],
                    (button.first.inner_text() or "").strip(),
                    "Der Demo-Knopf ist nicht " + language.upper()
                    + " beschriftet")

                explanation = self.demo_explanation(panel)
                self.assertGreaterEqual(
                    len(explanation), 30,
                    "Die Demo-Erklärung fehlt oder ist zu knapp: "
                    + repr(explanation))
                self.assertIn("demo", explanation.lower(),
                              "Die Erklärung nennt die Demo nicht: "
                              + repr(explanation))
                explanations[language] = explanation

                for step in ("systemcheck", "opencode", "security", "workspace"):
                    self.open_step(step, language=language)
                    self.assertEqual(
                        0, self.page.locator("[data-nv-demo-open]").count(),
                        "Der Demo-Knopf steht außerhalb des Abschlussschritts: "
                        + step)

        self.assertEqual(
            {"de", "en"}, set(explanations),
            "Die Demo-Erklärung fehlt in einer Sprache: "
            + repr(sorted(explanations)))
        self.assertNotEqual(
            explanations["de"], explanations["en"],
            "Die Demo-Erklärung ist nicht übersetzt")
        self.assert_no_page_errors()


# ---------------------------------------------------------------------------
# Run-Start nur noch in der Projektansicht
# ---------------------------------------------------------------------------

class RunStartLocationUITest(_GH292SetupBase):
    """GH-340: Der Assistent startet keinen Lauf mehr, die Projektansicht schon."""

    def test_finish_step_has_no_run_control_and_project_view_keeps_it(self):
        """Vorbedingung: OpenCode bereit, Projekt mit Verifikation, ``finish``.

        Aktion: Abschlussschritt und Projektübersicht öffnen.
        Erwartung: der Assistent bietet keinen Run-Start mehr; die
        Projektansicht behält ihren ``[data-nv-run-start]``. Fehlerfall: der
        entfernte Knopf bleibt im Assistenten oder verschwindet überall.
        """
        name = "on4runstart"
        self.prepare_opencode_ready()
        self.create_project_on_disk(name, with_verify=True)
        self.open_step("finish", language="de")
        self.assert_no_setup_run_controls()

        self.page.goto(self.base + "/#/project/%s/overview" % name)
        self.page.locator("main#nv-main[data-nv-view='project']").wait_for(
            state="visible", timeout=25000)
        self.page.locator("[data-nv-run-start]").wait_for(
            state="visible", timeout=20000)
        self.assert_no_page_errors()


# ---------------------------------------------------------------------------
# Abschlussschritt: vier optionale Tutorials
# ---------------------------------------------------------------------------

WRITE_ENDPOINTS = (
    "/api/new", "/api/run", "/api/ticket", "/api/guide", "/api/agent",
    "/api/teams", "/api/chat", "/api/setup/opencode", "/api/roots",
    "/api/demo",
)


class FinishTutorialUITest(_GH292SetupBase):
    """Die vier Optionen auf ``finish`` starten eigene gefuehrte Tutorials."""

    TOPICS = {
        "project": {
            "route": "#/home",
            "view": "home",
            "min_stations": 3,
            "targets": ("[data-nv-new-project]",),
        },
        "package": {
            "route": "#/project/{name}/work",
            "view": "project",
            "min_stations": 3,
            "targets": ("[data-nv-work-view]",
                        "[data-nv-action='new-package']"),
        },
        "agents": {
            "route": "#/agents",
            "view": "agents",
            "min_stations": 2,
            "targets": ("[data-nv-agent-list]",
                        "[data-nv-action='agent-new']"),
        },
        "team": {
            "route": "#/teams",
            "view": "agents",
            "min_stations": 2,
            "targets": ("[data-nv-teams-view]",
                        "[data-nv-action='team-new']"),
        },
    }

    LABELS = {
        "de": {
            "project": "Erstes Projekt",
            "package": "Erstes Arbeitspaket",
            "agents": "Erste Agenten",
            "team": "Erstes Team",
        },
        "en": {
            "project": "First project",
            "package": ("First workpackage", "First work package"),
            "agents": "First agents",
            "team": "First team",
        },
    }

    def finish_panel(self, language="en"):
        return self.open_step("finish", language=language)

    def finish_option(self, topic):
        option = self.page.locator("[data-nv-finish-%s]" % topic)
        option.wait_for(state="visible", timeout=20000)
        return option

    def tutorial_progress(self, overlay):
        """Aktuelle Station und Gesamtzahl aus dem Fortschrittstext."""
        text = overlay.locator("[data-nv-tutorial-progress]").inner_text()
        numbers = [int(value) for value in re.findall(r"\d+", text or "")]
        self.assertGreaterEqual(len(numbers), 2,
                                "Der Fortschritt nennt keine Stationen: "
                                + repr(text))
        return numbers[0], numbers[-1]

    def tutorial_topic(self):
        node = self.page.locator("[data-nv-tutorial-topic]")
        self.assertEqual(1, node.count(),
                         "Der Tutorial-Knoten traegt keine Themenmarke")
        return " ".join(filter(None, (
            node.get_attribute("data-topic"),
            node.get_attribute("data-nv-tutorial-topic"),
            node.inner_text(),
        ))).strip()

    def test_legacy_project_and_package_hashes_do_not_crash(self):
        """Vorbedingung: alte Links ``#/setup/project`` und ``#/setup/package``.

        Aktion: beide Hashes direkt oeffnen. Erwartung: der Assistent rendert
        mit den sechs Schritten des aktuellen Vertrags (``vibe_agent`` an
        Position 3) ohne JavaScript-Fehler; die frueheren Schritte muessen
        nicht mehr existieren.
        """
        self.boot()
        for legacy in ("#/setup/project", "#/setup/package"):
            with self.subTest(hash=legacy):
                self.page.goto(self.base + "/" + legacy)
                self.page.locator(
                    "main#nv-main[data-nv-view='setup']").wait_for(
                    state="visible", timeout=25000)
                self.page.locator("[data-nv-setup]").wait_for(
                    state="visible", timeout=20000)
                tabs = self.page.locator(
                    "[role='tablist'][data-nv-setup-steps] "
                    "[role='tab'][data-nv-step]")
                self.assertEqual(
                    len(setup_ui.STEP_IDS), tabs.count(),
                    "Der alte Hash rendert nicht die sechs Schritte")
                self.assertEqual(
                    list(setup_ui.STEP_IDS),
                    tabs.evaluate_all(
                        "nodes => nodes.map(node => "
                        "node.getAttribute('data-nv-step'))"),
                    "Der alte Hash rendert nicht die Vertragsreihenfolge")
                self.assertEqual(
                    "vibe_agent", tabs.nth(2).get_attribute("data-nv-step"),
                    "Der Vibe-Agent steht nicht an Position 3")
        self.assert_no_page_errors()

    def test_finish_options_are_labeled_and_workpackage_requires_a_project(self):
        """Vorbedingung: Abschlussschritt, DE und EN, kein Projekt.

        Aktion: die vier Optionen lesen; danach ein Projekt anlegen und den
        Schritt erneut oeffnen. Erwartung: feste DE/EN-Beschriftungen, die
        Arbeitspaket-Option ist ohne Projekt gesperrt und nennt den Grund in
        title/aria-label, mit Projekt ist sie bedienbar.
        """
        for language in ("de", "en"):
            with self.subTest(language=language):
                panel = self.finish_panel(language=language)
                for topic in ("project", "package", "agents", "team"):
                    option = self.finish_option(topic)
                    text = (option.inner_text() or "").strip()
                    expected = self.LABELS[language][topic]
                    if isinstance(expected, tuple):
                        self.assertIn(text, expected,
                                      "Falsche Beschriftung fuer " + topic)
                    else:
                        self.assertEqual(expected, text,
                                         "Falsche Beschriftung fuer " + topic)
                package = panel.locator("[data-nv-finish-package]")
                self.assertTrue(
                    not package.is_enabled()
                    or package.get_attribute("aria-disabled") == "true",
                    "Die Arbeitspaket-Option war ohne Projekt bedienbar")
                explanation = " ".join(filter(None, (
                    package.get_attribute("title"),
                    package.get_attribute("aria-label"),
                ))).lower()
                self.assertTrue(explanation,
                                "Der Sperrhinweis fehlt in title/aria-label")
                self.assertTrue(
                    "projekt" in explanation or "project" in explanation,
                    "Der Sperrhinweis nennt kein Projekt: " + repr(explanation))

        name = "on4finishgate"
        self.create_project_on_disk(name, with_verify=False)
        panel = self.finish_panel(language="en")
        package = panel.locator("[data-nv-finish-package]")
        self.wait_until(
            lambda: package.is_enabled(), timeout=20,
            message="Die Arbeitspaket-Option blieb trotz Projekt gesperrt")
        self.assert_no_page_errors()

    def test_each_finish_option_starts_its_own_tutorial_and_closes_cleanly(self):
        """Vorbedingung: ein Projekt, Abschlussschritt, EN.

        Aktion: jede der vier Optionen anklicken, die Stationen durchlaufen und
        das Overlay schliessen. Erwartung: eigene Route, Themenmarke, mindestens
        zwei (Projekt/Paket drei) Stationen mit fortschreitender Anzeige, das
        jeweilige Ziel ist sichtbar; Schliessen sendet keinen POST und startet
        keinen Lauf.
        """
        name = "on4tutorial"
        self.create_project_on_disk(name, with_verify=False)
        self.finish_panel(language="en")
        self.assertEqual(
            "function",
            self.page.evaluate(
                "() => window.NV && window.NV.tutorial"
                " && typeof window.NV.tutorial.start"),
            "NV.tutorial.start(topic) wird nicht bereitgestellt")
        posts = []
        self.page.on("request", lambda request: posts.append(request.url)
                     if request.method == "POST" else None)

        for topic, spec in self.TOPICS.items():
            with self.subTest(topic=topic):
                expected_route = spec["route"].format(name=name)
                self.finish_panel(language="en")
                option = self.finish_option(topic)
                self.wait_until(
                    lambda: option.is_enabled(), timeout=20,
                    message="Die Option " + topic + " ist nicht bedienbar")
                option.click()

                self.wait_until(
                    lambda: expected_route in self.page.url, timeout=20,
                    message="Die Route " + expected_route + " wurde nicht "
                    + "geoeffnet (URL: " + self.page.url + ")")
                self.page.locator(
                    "main#nv-main[data-nv-view='%s']" % spec["view"]).wait_for(
                    state="visible", timeout=25000)
                overlay = self.find("[data-nv-tutorial]")
                marker = self.tutorial_topic().lower()
                words = {
                    "project": ("projekt", "project"),
                    "package": ("paket", "package", "workpackage",
                                "arbeitspaket"),
                    "agents": ("agent",),
                    "team": ("team",),
                }[topic]
                self.assertTrue(
                    any(word in marker for word in words),
                    "Die Themenmarke passt nicht zu " + topic + ": "
                    + repr(marker))

                current, total = self.tutorial_progress(overlay)
                self.assertEqual(1, current,
                                 "Das Tutorial beginnt nicht bei Station 1")
                self.assertGreaterEqual(
                    total, spec["min_stations"],
                    topic + " hat zu wenige Stationen: " + str(total))
                for target in spec["targets"]:
                    self.find(target, timeout=20)

                for station in range(2, total + 1):
                    overlay.locator("[data-nv-tutorial-next]").click()
                    self.wait_until(
                        lambda station=station: self.tutorial_progress(
                            overlay)[0] == station,
                        timeout=10,
                        message="Station " + str(station) + " wurde nicht "
                        + "erreicht")
                self.assertTrue(
                    overlay.locator("[data-nv-tutorial-next]").is_disabled(),
                    "Das Tutorial endet nicht auf der letzten Station")

                before_close = len(posts)
                overlay.locator("[data-nv-tutorial-close]").click()
                self.wait_until(
                    lambda: self.page.locator("[data-nv-tutorial]").count() == 0
                    or not self.page.locator("[data-nv-tutorial]").is_visible(),
                    timeout=10, message="Das Tutorial schloss nicht")
                self.page.wait_for_timeout(250)
                self.assertEqual(
                    before_close, len(posts),
                    "Das Schliessen des Tutorials sendete einen POST: "
                    + repr(posts[before_close:]))
                self.assertFalse(
                    self.run_log.exists(),
                    "Ein Tutorial startete einen Lauf")

        writes = [url for url in posts
                  if any(url.split("?")[0].endswith(endpoint)
                         for endpoint in WRITE_ENDPOINTS)]
        self.assertEqual([], writes,
                         "Ein Tutorial schrieb Daten oder rief ein Modell: "
                         + repr(writes))
        self.assert_no_page_errors()

    def test_finish_and_open_tutorial_have_no_horizontal_overflow_at_390px(self):
        """Vorbedingung: ein Projekt, 390 x 844 px, DE und EN.

        Aktion: Abschlussschritt oeffnen und das Projekt-Tutorial starten.
        Erwartung: weder der Abschlussschritt noch das offene Overlay erzeugen
        horizontales Seiten-Scrollen.
        """
        self.create_project_on_disk("on4tutorialbreak", with_verify=False)
        self.page.set_viewport_size({"width": 390, "height": 844})
        for language in ("de", "en"):
            with self.subTest(language=language):
                self.finish_panel(language=language)
                self.page.wait_for_timeout(250)
                assert_no_horizontal_scroll(self, language)
                option = self.finish_option("project")
                self.wait_until(lambda: option.is_enabled(), timeout=20,
                                message="Die Projekt-Option ist gesperrt")
                option.click()
                self.find("[data-nv-tutorial]")
                self.page.wait_for_timeout(250)
                assert_no_horizontal_scroll(self, language + " Tutorial")
                self.page.locator("[data-nv-tutorial-close]").click()
                self.wait_until(
                    lambda: self.page.locator("[data-nv-tutorial]").count() == 0
                    or not self.page.locator("[data-nv-tutorial]").is_visible(),
                    timeout=10, message="Das Tutorial schloss nicht")
        self.assert_no_page_errors()


# ---------------------------------------------------------------------------
# Layout und Sprachwechsel
# ---------------------------------------------------------------------------

class LayoutStepUITest(_GH292SetupBase):
    """390 x 844 px in beiden Sprachen und Sprachwechsel mitten im Ablauf."""

    def test_no_horizontal_scroll_at_390px_for_all_on4_panels(self):
        """Vorbedingung: 390 x 844 px, DE und EN, ein Projekt vorhanden.

        Aktion: Entwicklungsordner und Abschlussschritt oeffnen. Erwartung:
        kein horizontales Seiten-Scrollen in beiden Sprachen.
        """
        self.create_project_on_disk("on4layout")
        self.page.set_viewport_size({"width": 390, "height": 844})
        for language in ("de", "en"):
            for step in ("workspace", "finish"):
                with self.subTest(language=language, step=step):
                    self.open_step(step, language=language)
                    assert_no_horizontal_scroll(self, language)
        self.assert_no_page_errors()

    def test_language_switch_midflow_keeps_entered_values(self):
        """Vorbedingung: Paketformular auf ``finish`` mit Eingaben, DE, 390 px.

        Aktion: Sprache mitten im Ablauf auf EN umstellen. Erwartung: alle
        sichtbaren Texte wechseln und die bereits eingegebenen Werte bleiben
        im Formular erhalten.
        """
        self.create_project_on_disk("on4lang")
        self.page.set_viewport_size({"width": 390, "height": 844})
        panel = self.open_step("finish", language="de")
        package = panel.locator("[data-nv-first-package]")
        package.wait_for(state="visible", timeout=20000)
        title = "Zwischengespeicherter Titel"
        goal = "Dieses Ziel bleibt beim Sprachwechsel erhalten."
        package.locator("[data-nv-package-title]").fill(title)
        package.locator("[data-nv-package-goal]").fill(goal)

        self.page.evaluate("() => window.VIBE_I18N && VIBE_I18N.set('en')")
        tab = self.page.locator("[role='tab'][data-nv-step='finish']")
        self.wait_until(
            lambda: "Finish" in (tab.inner_text() or ""),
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
