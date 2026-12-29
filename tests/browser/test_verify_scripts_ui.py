"""Verifikationsbereich der Projekteinstellungen im Browser (GH-272).

Nutzt die isolierte Server-/Browser-Fixture der Projektansicht und prüft den
sichtbaren Weg vom Warnhinweis über Validierungsfehler bis zum gespeicherten
Paketbefehl.

Aufruf: python3 -m unittest tests.browser.test_verify_scripts_ui -v
"""
import json
import unittest

from tests.browser.test_project_ui import AP22ProjectBrowserTest
from tests.browser.test_settings_ui import assert_shared_input_style


class VerifyScriptsUiTest(AP22ProjectBrowserTest):
    def test_verification_section_edits_and_clears_the_warning(self):
        """Vorbedingung: Projekt ohne VERIFY_PACKAGE/VERIFY_FULL und ohne
        VERIFY_TESTS (Fixture schreibt nur VERIFY_QUICK).

        Aktion: Einstellungen öffnen, Paketstufe bearbeiten und leere,
        TODO- sowie gültige Werte speichern; danach über den Warnhinweis
        direkt den VERIFY_TESTS-Editor öffnen und dort ebenfalls leere,
        TODO- und gültige Werte speichern.
        Erwartung: Warnung mit beiden Befunden sichtbar, leere/TODO-Werte
        werden inline mit stufenspezifischen Meldungen abgelehnt ohne die
        Datei zu ändern, die Warnung erlischt erst, wenn Paketprüfung UND
        VERIFY_TESTS gültig sind; beide Werte landen in project.env, die
        übrigen Schlüssel bleiben erhalten.
        """
        self.open_project()
        self.open_tab("settings")
        section = self.page.locator("[data-nv-psection='verification']")
        section.wait_for(state="visible", timeout=20000)
        self.assertEqual(1, section.count())
        self.assertEqual(
            ["quick", "package", "full", "tests"],
            self.page.evaluate(
                "() => [...document.querySelectorAll("
                "'[data-nv-verify-row]')].map("
                "node => node.getAttribute('data-nv-verify-row'))"),
            "Die Zeilenreihenfolge muss quick, package, full, tests sein")
        self.assertEqual(
            "valid",
            section.locator("[data-nv-verify-status='quick']").get_attribute("data-status"))
        tests_row = section.locator("[data-nv-verify-row='tests']")
        tests_row.wait_for(state="visible", timeout=20000)
        self.assertEqual(
            "missing",
            tests_row.locator(
                "[data-nv-verify-status='tests']").get_attribute("data-status"))
        self.assertIn("VERIFY_TESTS", tests_row.inner_text())
        alert = self.page.locator("[data-nv-verify-alert]")
        self.assertTrue(alert.is_visible(), "Die Warnung der Prüfkonfiguration fehlt")
        package_item = self.page.locator("[data-nv-verify-alert-item='package']")
        tests_item = self.page.locator("[data-nv-verify-alert-item='tests']")
        self.assertTrue(
            package_item.is_visible(), "Der Paket-Befund in der Warnung fehlt")
        self.assertIn("VERIFY_PACKAGE", package_item.inner_text())
        self.assertIn("VERIFY_FULL", package_item.inner_text())
        self.assertTrue(
            tests_item.is_visible(), "Der VERIFY_TESTS-Befund in der Warnung fehlt")
        self.assertIn("VERIFY_TESTS", tests_item.inner_text())

        section.locator(
            "[data-nv-action='verify-edit'][data-nv-verify-script='package']").click()
        editor = self.page.locator(
            "aside[data-nv-editview] [data-nv-verify-editor]")
        editor.wait_for(state="visible", timeout=10000)
        save = self.page.locator("[data-nv-action='verify-save']")
        error = self.page.locator("[data-nv-verify-error]")
        env_path = self.project / ".vibe" / "project.env"

        editor.fill("")
        save.click()
        error.wait_for(state="visible", timeout=10000)
        self.assertIn("empty", error.inner_text().lower())
        self.assertNotIn("VERIFY_PACKAGE", env_path.read_text(encoding="utf-8"))

        editor.fill("echo TODO")
        save.click()
        error_text = error.inner_text()
        # Die Browser-Fixture läuft auf Englisch: Die neue Meldung nennt
        # den Platzhalter auf Englisch und kein "TODO" mehr.
        self.assertIn("placeholder", error_text.lower())
        self.assertNotIn("TODO", error_text)
        self.assertNotIn("VERIFY_PACKAGE", env_path.read_text(encoding="utf-8"))

        editor.fill("python3 -m pytest -q")
        save.click()
        # Die Warnung bleibt: VERIFY_TESTS fehlt weiterhin als Pflichtangabe.
        self.wait_until(
            lambda: self._is_hidden(
                self.page.locator("[data-nv-verify-alert-item='package']")),
            timeout=20,
            message="Der Paket-Befund blieb nach dem gültigen Paketbefehl stehen")
        self.assertTrue(
            self.page.locator("[data-nv-verify-alert]").is_visible(),
            "Die Warnung erlosch, obwohl VERIFY_TESTS noch fehlt")
        self.assertTrue(
            self.page.locator(
                "[data-nv-verify-alert-item='tests']").is_visible(),
            "Der VERIFY_TESTS-Befund fehlt nach dem Paketbefehl")
        text = env_path.read_text(encoding="utf-8")
        self.assertIn("VERIFY_PACKAGE='python3 -m pytest -q'", text)
        self.assertIn('VERIFY_QUICK="true"', text)
        self.assertNotIn("VERIFY_TESTS", text)

        # Direkter Weg: Der Warnhinweis-Knopf scrollt zum Bereich und öffnet
        # den VERIFY_TESTS-Editor (per evaluate geklickt, damit kein
        # Playwright-Scrollen den Effekt verdeckt).
        goto_tests = self.page.locator(
            "[data-nv-verify-alert] [data-nv-action='verify-goto-tests']")
        goto_tests.wait_for(state="visible", timeout=20000)
        self.assertEqual(1, goto_tests.count(), "Der VERIFY_TESTS-Knopf fehlt")
        self.page.evaluate("() => window.scrollTo(0, 0)")
        self.assertEqual(
            0, self.page.evaluate("() => window.scrollY"),
            "Vorbedingung: die Seite steht vor dem Klick nicht am Anfang")
        self.assertEqual(
            0, self.page.locator(
                "aside[data-nv-editview] [data-nv-verify-editor]").count(),
            "Vorbedingung: der Prüfbefehl-Editor ist bereits geöffnet")
        goto_tests.evaluate("node => node.click()")
        self._assert_verify_goto_opened_editor(expected_env="VERIFY_TESTS")

        aside = self.page.locator("aside[data-nv-editview]").first
        self.assertTrue(
            self._is_hidden(aside.locator("[data-nv-action='verify-ai-start']")),
            "Der Tests-Editor zeigt die KI-Hilfe für Shell-Befehle")
        self.assertTrue(
            self._is_hidden(aside.locator("[data-nv-verify-ai-text]")),
            "Der Tests-Editor zeigt die KI-Aufgabenzeile")

        editor.fill("")
        save.click()
        error.wait_for(state="visible", timeout=10000)
        error_text = error.inner_text().lower()
        self.assertIn("test", error_text)
        self.assertTrue("empty" in error_text or "leer" in error_text, error_text)
        self.assertNotIn("VERIFY_TESTS", env_path.read_text(encoding="utf-8"))

        editor.fill("tests TODO")
        save.click()
        self.assertIn("TODO", error.inner_text())
        self.assertIn("test", error.inner_text().lower())
        self.assertNotIn("VERIFY_TESTS", env_path.read_text(encoding="utf-8"))

        editor.fill("tests/unit\ntests/browser")
        save.click()
        self.wait_until(
            lambda: self._is_hidden(
                self.page.locator("[data-nv-verify-alert]")),
            timeout=20,
            message="Die Warnung blieb stehen, obwohl Paket und Tests gültig sind")
        text = env_path.read_text(encoding="utf-8")
        self.assertIn("VERIFY_TESTS='tests/unit tests/browser'", text)
        self.assertIn("VERIFY_PACKAGE='python3 -m pytest -q'", text)
        self.assertIn('VERIFY_QUICK="true"', text)
        self.assert_clean_page()

    def test_save_verify_command_toast_stays_out_of_bell(self):
        """Vorbedingung: Projektansicht, Tab Einstellungen, Prüfbereich,
        leere Glocke. Aktion: Paketbefehl im Editor auf einen gültigen Wert
        setzen und über ``[data-nv-action='verify-save']`` speichern.

        Erwartung: Der Toast „Prüfbefehl gespeichert“/„Check command saved“
        erscheint, aber ``localStorage['nv-notifications']`` bleibt leer, das
        Glocken-Panel zeigt keinen gespeicherten Eintrag und der
        Ungelesen-Zähler steigt nicht.
        Fehlerfall: Das Routine-Toast landet als Glocken-Eintrag.
        """
        self.open_project()
        self.page.evaluate(
            "async () => { if (window.NV && typeof NV.refreshBell === 'function')"
            " await NV.refreshBell(); }")

        def bell_count():
            return self.page.evaluate("""() => {
              const badge = document.querySelector('span[data-nv-bell-count]');
              if (!badge || badge.hasAttribute('hidden')) return 0;
              const match = /\\d+/.exec(badge.textContent || '');
              return match ? parseInt(match[0], 10) : 0;
            }""")

        def toast_text():
            toasts = self.page.locator("#nv-toasts")
            return (toasts.inner_text() if toasts.count() else "") or ""

        before = bell_count()
        self.open_tab("settings")
        section = self.page.locator("[data-nv-psection='verification']")
        section.wait_for(state="visible", timeout=20000)
        section.locator(
            "[data-nv-action='verify-edit'][data-nv-verify-script='package']"
        ).click()
        editor = self.page.locator(
            "aside[data-nv-editview] [data-nv-verify-editor]")
        editor.wait_for(state="visible", timeout=10000)
        editor.fill("echo verify-save-bell-check")
        self.page.locator("[data-nv-action='verify-save']").click()
        self.wait_until(
            lambda: any(
                needle in toast_text().lower()
                for needle in ("prüfbefehl gespeichert", "check command saved")),
            timeout=20,
            message="Nach dem Speichern erscheint kein Bestätigungs-Toast: "
                    + repr(toast_text()))
        self.page.evaluate(
            "async () => { if (window.NV && typeof NV.refreshBell === 'function')"
            " await NV.refreshBell(); }")

        stored = self.page.evaluate(
            "() => JSON.parse(localStorage.getItem('nv-notifications') || '[]')")
        self.assertEqual(
            [], stored,
            "Das Routine-Toast 'Prüfbefehl gespeichert' wurde in der Glocke "
            "gespeichert: " + repr(stored))
        self.assertEqual(
            before, bell_count(),
            "Das Routine-Toast 'Prüfbefehl gespeichert' erhöhte den "
            "Glocken-Zähler")
        self.page.locator("[data-nv-bell]").click()
        panel = self.page.locator("[data-nv-bell-panel]")
        panel.wait_for(state="visible", timeout=15000)
        self.assertEqual(
            0, panel.locator("[data-nv-notification]").count(),
            "Das Routine-Toast 'Prüfbefehl gespeichert' erschien als "
            "gespeicherter Glocken-Eintrag")
        self.assert_clean_page()

    def test_existing_valid_verify_tests_is_shown_as_valid(self):
        """Vorbedingung: VERIFY_TESTS (und VERIFY_PACKAGE) bereits gültig in
        project.env. Erwartung: Zeile zeigt Wert und Status gültig, keine
        Warnung, keine Warnhinweis-Befunde."""
        self.post_language("de")
        self._append_project_env(
            'VERIFY_PACKAGE="true"',
            'VERIFY_TESTS="tests/unit tests/browser"',
        )
        self.open_project()
        self.open_tab("settings")
        section = self.page.locator("[data-nv-psection='verification']")
        section.wait_for(state="visible", timeout=20000)
        tests_row = section.locator("[data-nv-verify-row='tests']")
        tests_row.wait_for(state="visible", timeout=20000)
        self.assertEqual(
            "valid",
            tests_row.locator(
                "[data-nv-verify-status='tests']").get_attribute("data-status"))
        row_text = tests_row.inner_text()
        self.assertIn("Testverzeichnisse", row_text)
        self.assertIn("VERIFY_TESTS", row_text)
        self.assertIn("tests/unit tests/browser", row_text)
        self.assertTrue(
            self._is_hidden(self.page.locator("[data-nv-verify-alert]")),
            "Die Warnung steht trotz gültiger Paket- und Testangabe")
        self.assert_clean_page()

    def test_overview_card_requires_package_and_tests(self):
        """Der Überblick gilt erst als verfügbar, wenn Paketprüfung UND
        VERIFY_TESTS gültig sind; sonst Nicht konfiguriert mit Knopf."""
        self.post_language("de")

        def overview_state():
            self.open_project()
            self.open_tab("overview")
            card = self.page.locator("section[data-nv-state-card]")
            card.wait_for(state="visible", timeout=20000)
            button = self.page.locator(
                "[data-nv-ppanel='overview'] [data-nv-action='verify-goto']")
            return card.inner_text(), not self._is_hidden(button)

        # Weder Paket noch Tests konfiguriert.
        text, button_visible = overview_state()
        self.assertIn("Nicht konfiguriert", text)
        self.assertTrue(button_visible, "Der Überblick-Knopf fehlt")

        # Nur Paket gültig: weiterhin nicht konfiguriert.
        self._append_project_env('VERIFY_PACKAGE="true"')
        text, button_visible = overview_state()
        self.assertIn("Nicht konfiguriert", text)
        self.assertNotIn("Verfügbar", text)
        self.assertTrue(button_visible, "Der Überblick-Knopf fehlt")

        # Paket und Tests gültig: verfügbar, kein Knopf nötig.
        self._append_project_env('VERIFY_TESTS="tests"')
        text, button_visible = overview_state()
        self.assertIn("Verfügbar", text)
        self.assertNotIn("Nicht konfiguriert", text)
        self.assertFalse(
            button_visible, "Der Überblick-Knopf steht trotz gültiger Prüfung")
        self.assert_clean_page()

    def test_verify_editor_fields_use_shared_input_style(self):
        """GH-275: Textfeld und KI-Eingabe der Prüfbefehl-Bearbeitung folgen
        dem gemeinsamen Nova-Eingabestil.

        Vorbedingung: Projektansicht, Tab Einstellungen, Prüfbereich sichtbar.
        Aktion: „Bearbeiten“ öffnet die Edit-View; berechnete Stile von
        ``textarea[data-nv-verify-editor]`` und ``input[data-nv-verify-ai-text]``
        mit Referenzen aus ``.nv-card textarea`` bzw. ``.nv-card input``
        vergleichen.
        Erwartung: Rand, Radius, Hintergrund, Innenabstand und Schriftgröße
        sind identisch; die KI-Eingabe stimmt auch in der Schriftart überein,
        die Textarea behält ihre Monospace-Schrift als Code-Editor (Breite
        wird bewusst nicht geprüft).
        """
        self.open_project()
        self.open_tab("settings")
        section = self.page.locator("[data-nv-psection='verification']")
        section.wait_for(state="visible", timeout=20000)
        section.locator(
            "[data-nv-action='verify-edit']"
            "[data-nv-verify-script='package']").click()
        aside = self.page.locator("aside[data-nv-editview]")
        aside.wait_for(state="visible", timeout=20000)
        fields = (
            ("[data-nv-verify-editor]", "textarea"),
            ("[data-nv-verify-ai-text]", "input"),
        )
        for selector, tag in fields:
            with self.subTest(field=selector):
                aside.locator(selector).wait_for(
                    state="visible", timeout=20000)
                assert_shared_input_style(
                    self, self.page,
                    f"aside[data-nv-editview] {selector}",
                    "section[data-nv-psection='verification']",
                    reference_tag=tag)

    def test_verify_ai_chat_is_visible_and_clickable_over_the_edit_view(self):
        """GH-280: Der KI-Vorschlag öffnet den Chat über der offenen Edit-View.

        Vorbedingung: globaler Agent mit der Rolle ``vibe``, Projektansicht,
        Tab Einstellungen, Prüfbereich, Edit-View für den Paketbefehl offen.
        Aktion: ``KI-Vorschlag`` klicken; Chat-Panel-Mitte und Eingabefeld
        mit ``document.elementFromPoint`` auf Treffer prüfen.
        Erwartung: Der Chat wechselt in den Zustand ``open`` und liegt über
        der Edit-View — der Hit-Test landet im Chat statt im Scrim oder in der
        Edit-View. Die Edit-View bleibt dabei sichtbar.
        """
        profiles = self.state_dir / "profiles.json"
        previous = profiles.read_text(encoding="utf-8") if profiles.exists() else None

        def restore_profiles():
            if previous is None:
                profiles.unlink(missing_ok=True)
            else:
                profiles.write_text(previous, encoding="utf-8")

        self.addCleanup(restore_profiles)
        profiles.write_text(
            json.dumps({"rollen": {"vibe-agent": "vibe"}}, ensure_ascii=False),
            encoding="utf-8")

        self.open_project()
        self.open_tab("settings")
        section = self.page.locator("[data-nv-psection='verification']")
        section.wait_for(state="visible", timeout=20000)
        section.locator(
            "[data-nv-action='verify-edit'][data-nv-verify-script='package']").click()
        aside = self.page.locator("aside[data-nv-editview]").first
        aside.wait_for(state="visible", timeout=20000)

        chat = self.page.locator("div.nv-chat[data-nv-chat]")
        chat.wait_for(state="attached", timeout=20000)
        self.assertIsNone(
            chat.get_attribute("hidden"), "Der Chat ist ohne Vibe-Agenten verborgen")

        aside.locator("[data-nv-action='verify-ai-start']").click()

        self.wait_until(
            lambda: (chat.get_attribute("data-nv-chat-state") or "closed") == "open",
            timeout=20,
            message="KI-Vorschlag öffnet den Chat nicht (data-nv-chat-state)")
        panel = self.page.locator("section[data-nv-chat-panel]")
        self.assertTrue(panel.is_visible(), "Das Chat-Panel bleibt verborgen")
        self.assertTrue(aside.is_visible(), "Die Edit-View wurde unerwartet geschlossen")

        hits = self.page.evaluate("""() => {
          function hit(selector) {
            const node = document.querySelector(selector);
            if (!node) return {found: false};
            const box = node.getBoundingClientRect();
            const el = document.elementFromPoint(box.left + box.width / 2,
                                                 box.top + box.height / 2);
            return {
              found: true,
              inside: !!(el && (node === el || node.contains(el))),
              tag: el ? el.tagName + '.' + (el.className || '') : null
            };
          }
          return {
            panel: hit('section[data-nv-chat-panel]'),
            input: hit('textarea[data-nv-chat-input]'),
            zChat: getComputedStyle(document.querySelector('.nv-chat')).zIndex,
            zEdit: getComputedStyle(document.querySelector('.nv-editview')).zIndex
          };
        }""")
        self.assertTrue(hits["panel"]["found"], "Das Chat-Panel fehlt im DOM")
        self.assertTrue(
            hits["panel"]["inside"],
            "Die Chat-Panel-Mitte ist von der Edit-View verdeckt: " + repr(hits))
        self.assertTrue(
            hits["input"]["found"] and hits["input"]["inside"],
            "Das Chat-Eingabefeld ist nicht anklickbar: " + repr(hits))
        self.assert_clean_page()

    def test_verify_save_button_has_a_distinct_context_label(self):
        """Vorbedingung: Projektansicht, Tab Einstellungen, Prüfbereich.
        Aktion: je Sprache (EN, DE) den Paketbefehl-Editor öffnen und die
        Beschriftung seines Speicher-Knopfes lesen; zugleich den
        dahinterliegenden Session-Grenzen-Knopf lesen.

        Erwartung: Der Editor-Knopf heißt eindeutig „Prüfbefehl speichern“/
        „Save check command“ (nicht das generische „Speichern“/„Save“ wie
        der Session-Grenzen-Knopf daneben); der Session-Grenzen-Knopf heißt
        „Session-Grenze speichern“/„Save session limit“. So treffen
        Automatisierung und Nutzer den richtigen Knopf.
        """
        cases = (
            ("en", "Save check command", "Save session limit"),
            ("de", "Prüfbefehl speichern", "Session-Grenze speichern"),
        )
        for language, expected_save, expected_limit in cases:
            with self.subTest(language=language):
                self.post_language(language)
                # Hash-only navigation would not reload the already loaded
                # page in the second iteration; force the language switch.
                if self.page.url != "about:blank":
                    self.page.reload()
                self.open_project()
                self.open_tab("settings")
                section = self.page.locator(
                    "[data-nv-psection='verification']")
                section.wait_for(state="visible", timeout=20000)
                section.locator(
                    "[data-nv-action='verify-edit']"
                    "[data-nv-verify-script='package']").click()
                aside = self.page.locator("aside[data-nv-editview]")
                aside.wait_for(state="visible", timeout=20000)
                save = aside.locator("[data-nv-action='verify-save']")
                save.wait_for(state="visible", timeout=15000)
                self.assertEqual(
                    expected_save, (save.inner_text() or "").strip(),
                    f"Der Prüfbefehl-Speicherknopf heißt in {language} "
                    f"nicht {expected_save!r}: "
                    + repr(save.inner_text() or ""))
                limit_save = self.page.locator(
                    "[data-nv-action='session-limit-save']").first
                self.assertEqual(
                    expected_limit,
                    (limit_save.inner_text() or "").strip(),
                    "Der Session-Grenzen-Knopf hinter dem Editor heißt "
                    f"nicht {expected_limit!r}: "
                    + repr(limit_save.inner_text() or ""))
                aside.locator("[data-nv-editview-close]").click()
                self.wait_until(
                    lambda: not aside.first.is_visible(),
                    timeout=10,
                    message="Die Bearbeitungsansicht schließt nicht")
        self.assert_clean_page()

    def test_tests_editor_save_button_names_test_suites(self):
        """Vorbedingung: Projektansicht, Tab Einstellungen, Prüfbereich.

        Aktion: je Sprache (EN, DE) den Editor der Zeile VERIFY_TESTS über
        ``[data-nv-verify-script='tests']`` öffnen und die Beschriftung
        seines Speicher-Knopfes lesen.

        Erwartung: Der Knopf heißt „Testsuiten speichern“ (DE) bzw.
        „Save test suites“ (EN), nicht „Prüfbefehl speichern“/
        „Save check command“. Die übrigen Prüfbefehl-Editoren behalten ihr
        eigenes Label (geprüft im bestehenden Fall für den Paketbefehl).
        """
        cases = (
            ("en", "Save test suites"),
            ("de", "Testsuiten speichern"),
        )
        for language, expected_save in cases:
            with self.subTest(language=language):
                self.post_language(language)
                if self.page.url != "about:blank":
                    self.page.reload()
                self.open_project()
                self.open_tab("settings")
                section = self.page.locator(
                    "[data-nv-psection='verification']")
                section.wait_for(state="visible", timeout=20000)
                section.locator(
                    "[data-nv-action='verify-edit']"
                    "[data-nv-verify-script='tests']").click()
                aside = self.page.locator("aside[data-nv-editview]")
                aside.wait_for(state="visible", timeout=20000)
                save = aside.locator("[data-nv-action='verify-save']")
                save.wait_for(state="visible", timeout=15000)
                self.assertEqual(
                    expected_save, (save.inner_text() or "").strip(),
                    f"Der Test-Suiten-Speicherknopf heißt in {language} "
                    f"nicht {expected_save!r}: "
                    + repr(save.inner_text() or ""))
                aside.locator("[data-nv-editview-close]").click()
                self.wait_until(
                    lambda: not aside.first.is_visible(),
                    timeout=10,
                    message="Die Bearbeitungsansicht schließt nicht")
        self.assert_clean_page()

    def test_edit_view_makes_background_inert_until_closed(self):
        """Vorbedingung: Projektansicht, Tab Einstellungen, Prüfbereich.
        Aktion: Prüfbefehl-Editor öffnen, Hintergrundzustand lesen und den
        dahinterliegenden Session-Grenzen-Knopf fokussieren; Editor
        schließen und erneut prüfen.

        Erwartung: Bei offener Bearbeitungsansicht sind Hauptfläche,
        Kopfzeile und der Hintergrund-Knopf inert (``inert`` am Knoten oder
        einem Vorfahren) und der Knopf lässt sich nicht fokussieren; die
        Bearbeitungsansicht selbst ist nicht inert. Nach dem Schließen ist
        der Hintergrund wieder fokussierbar. Fehlerfall: die Seite hinter
        dem überlagerten Editor bleibt voll bedienbar.
        """
        self.open_project()
        self.open_tab("settings")
        section = self.page.locator("[data-nv-psection='verification']")
        section.wait_for(state="visible", timeout=20000)
        section.locator(
            "[data-nv-action='verify-edit']"
            "[data-nv-verify-script='package']").click()
        aside = self.page.locator("aside[data-nv-editview]")
        aside.wait_for(state="visible", timeout=20000)

        def inert_state():
            return self.page.evaluate("""() => {
              const inertOf = sel => {
                const node = document.querySelector(sel);
                return !!(node && (node.inert === true
                  || node.hasAttribute('inert')
                  || node.closest('[inert]')));
              };
              return {
                main: inertOf('main#nv-main'),
                header: inertOf('header.nv-top'),
                editview: inertOf('aside[data-nv-editview]'),
                behind: inertOf("[data-nv-action='session-limit-save']"),
              };
            }""")

        state = inert_state()
        self.assertTrue(
            state["main"],
            "Die Hauptfläche ist hinter der Bearbeitungsansicht nicht "
            "inert: " + repr(state))
        self.assertTrue(
            state["header"],
            "Die Kopfzeile ist hinter der Bearbeitungsansicht nicht "
            "inert: " + repr(state))
        self.assertTrue(
            state["behind"],
            "Der Knopf hinter der Bearbeitungsansicht ist nicht inert: "
            + repr(state))
        self.assertFalse(
            state["editview"],
            "Die Bearbeitungsansicht selbst ist inert: " + repr(state))
        focused = self.page.evaluate("""() => {
          const node = document.querySelector(
            "[data-nv-action='session-limit-save']");
          if (!node) return null;
          node.focus();
          return document.activeElement === node;
        }""")
        self.assertFalse(
            focused,
            "Der Hintergrund-Knopf lässt sich hinter der "
            "Bearbeitungsansicht fokussieren")

        aside.locator("[data-nv-editview-close]").click()
        self.wait_until(
            lambda: not aside.first.is_visible(),
            timeout=10,
            message="Die Bearbeitungsansicht schließt nicht")
        restored = inert_state()
        self.assertFalse(
            restored["main"],
            "Die Hauptfläche bleibt nach dem Schließen inert: "
            + repr(restored))
        self.assertFalse(
            restored["header"],
            "Die Kopfzeile bleibt nach dem Schließen inert: "
            + repr(restored))
        focused_after = self.page.evaluate("""() => {
          const node = document.querySelector(
            "[data-nv-action='session-limit-save']");
          if (!node) return null;
          node.focus();
          return document.activeElement === node;
        }""")
        self.assertTrue(
            focused_after,
            "Der Hintergrund-Knopf ist nach dem Schließen nicht wieder "
            "fokussierbar")
        self.assert_clean_page()

    def _verify_goto_state(self):
        """Beobachtbarer Zustand für die Scroll-/Editor-Prüfung."""
        editor = self.page.locator(
            "aside[data-nv-editview] [data-nv-verify-editor]")
        try:
            editor_visible = editor.is_visible()
        except Exception:  # noqa: BLE001 - fehlendes Panel bedeutet unsichtbar
            editor_visible = False
        geometry = self.page.evaluate("""() => {
          const section = document.querySelector(
            "[data-nv-psection='verification']");
          if (!section) {
            return {found: false, top: null, bottom: null,
                    scrollY: window.scrollY,
                    viewportHeight: window.innerHeight};
          }
          const rect = section.getBoundingClientRect();
          return {found: true, top: rect.top, bottom: rect.bottom,
                  scrollY: window.scrollY,
                  viewportHeight: window.innerHeight};
        }""")
        geometry["editorVisible"] = editor_visible
        return geometry

    def _append_project_env(self, *lines):
        """Ergänzt Zeilen um die Fixture-``project.env`` (vor dem Öffnen)."""
        env_path = self.project / ".vibe" / "project.env"
        text = env_path.read_text(encoding="utf-8")
        if text and not text.endswith("\n"):
            text += "\n"
        env_path.write_text(
            text + "".join(line + "\n" for line in lines), encoding="utf-8")

    def _is_hidden(self, locator):
        """True, wenn ein Locator fehlt oder nicht sichtbar ist."""
        try:
            return locator.count() == 0 or not locator.is_visible()
        except Exception:  # noqa: BLE001 - fehlendes Element gilt als verborgen
            return True

    def _assert_verify_goto_opened_editor(self, expected_env="VERIFY_QUICK"):
        """Wartet auf Scroll zum Verifikationsbereich und den Editor.

        Geprüft wird nur beobachtbares Verhalten: Der Bereich liegt oben im
        sichtbaren Viewport, die Seite wurde gescrollt und das Editor-Panel
        für ``expected_env`` ist geöffnet. Die Untergrenze von -50 px erlaubt
        den kleinen Overshoot unter der Sticky-Kopfleiste bzw. durch den
        Fokus auf den ersten Bearbeiten-Knopf (im Ist-Stand bei -12/-4 px
        beobachtet); die Obergrenze von 150 px bleibt die eigentliche
        „oben gescrollt“-Bedingung.
        """
        state = self._verify_goto_state()
        for _ in range(100):
            if (state["editorVisible"] and state["top"] is not None
                    and -50 <= state["top"] < 150 and state["scrollY"] > 0):
                break
            self.page.wait_for_timeout(100)
            state = self._verify_goto_state()
        self.assertTrue(
            state["editorVisible"],
            "verify-goto öffnet kein sichtbares Editor-Panel mit "
            "[data-nv-verify-editor] (Zustand: " + repr(state) + ")")
        self.assertTrue(
            state["found"],
            "Der Verifikationsbereich fehlt nach verify-goto: "
            + repr(state))
        self.assertGreaterEqual(
            state["top"], -50,
            "Der Verifikationsbereich liegt nicht oben im sichtbaren "
            "Viewport: " + repr(state))
        self.assertLess(
            state["top"], 150,
            "Der Verifikationsbereich wurde nicht an den Viewportanfang "
            "gescrollt: " + repr(state))
        self.assertGreater(
            state["scrollY"], 0,
            "verify-goto hat die Seite nicht gescrollt (scrollY = 0): "
            + repr(state))
        section = self.page.locator("[data-nv-psection='verification']")
        self.assertTrue(
            section.is_visible(),
            "Der Verifikationsbereich ist nach verify-goto nicht sichtbar")
        aside = self.page.locator("aside[data-nv-editview]")
        aside.wait_for(state="visible", timeout=10000)
        self.assertIn(
            expected_env, aside.inner_text(),
            "verify-goto öffnet nicht den Editor von " + expected_env)

    def test_verify_goto_from_overview_scrolls_to_verification_and_opens_quick_editor(
            self):
        """Knopf im Überblick führt zu den Prüfbefehlen und öffnet den Editor.

        Vorbedingung: Projekt ohne VERIFY_PACKAGE/VERIFY_FULL, Überblick-Tab,
        Seite am Anfang (scrollY = 0), kein Editor-Panel offen.
        Aktion: „Prüfbefehle einrichten“ im Überblick klicken. Der Klick
        erfolgt per ``evaluate``, damit Playwright den Knopf nicht erst
        selbst in die Sichtbarkeit scrollt und so den Effekt verdeckt.
        Erwartung: Einstellungen-Panel sichtbar, Verifikationsbereich oben
        im Viewport sichtbar und gescrollt, Editor-Panel für die
        Quick-Prüfung (VERIFY_QUICK) offen, keine JS-Fehler.
        """
        self.open_project()
        self.open_tab("overview")
        self.page.evaluate("() => window.scrollTo(0, 0)")
        self.assertEqual(
            0, self.page.evaluate("() => window.scrollY"),
            "Vorbedingung: die Seite steht vor dem Klick nicht am Anfang")
        self.assertEqual(
            0, self.page.locator(
                "aside[data-nv-editview] [data-nv-verify-editor]").count(),
            "Vorbedingung: der Prüfbefehl-Editor ist bereits geöffnet")
        button = self.page.locator(
            "[data-nv-ppanel='overview'] [data-nv-action='verify-goto']")
        button.wait_for(state="visible", timeout=20000)
        self.assertEqual(1, button.count(), "Der Überblick-Knopf fehlt")

        button.evaluate("node => node.click()")

        settings = self.page.locator("section[data-nv-ppanel='settings']")
        settings.wait_for(state="visible", timeout=20000)
        self.assertTrue(
            settings.is_visible(),
            "verify-goto wechselt nicht in das Einstellungen-Panel")
        self._assert_verify_goto_opened_editor()
        self.assert_clean_page()

    def test_verify_goto_in_settings_scrolls_to_verification_and_opens_quick_editor(
            self):
        """Warnbox-Knopf in den Einstellungen scrollt und öffnet den Editor.

        Vorbedingung: Projekt ohne VERIFY_PACKAGE/VERIFY_FULL,
        Einstellungen-Tab geöffnet, Warnhinweis mit „Zu den Prüfbefehlen“
        sichtbar, Seite am Anfang (scrollY = 0), kein Editor-Panel offen.
        Aktion: Warnbox-Knopf klicken (per ``evaluate``, siehe Überblick-
        Fall: kein vorgeschaltetes Playwright-Scrollen).
        Erwartung: Verifikationsbereich oben im Viewport sichtbar und
        gescrollt, Editor-Panel für die Quick-Prüfung (VERIFY_QUICK)
        sichtbar offen, keine JS-Fehler.
        """
        self.open_project()
        self.open_tab("settings")
        section = self.page.locator("[data-nv-psection='verification']")
        section.wait_for(state="visible", timeout=20000)
        button = self.page.locator(
            "[data-nv-verify-alert] [data-nv-action='verify-goto']")
        button.wait_for(state="visible", timeout=20000)
        self.assertEqual(1, button.count(), "Der Warnbox-Knopf fehlt")
        self.page.evaluate("() => window.scrollTo(0, 0)")
        self.assertEqual(
            0, self.page.evaluate("() => window.scrollY"),
            "Vorbedingung: die Seite steht vor dem Klick nicht am Anfang")
        self.assertEqual(
            0, self.page.locator(
                "aside[data-nv-editview] [data-nv-verify-editor]").count(),
            "Vorbedingung: der Prüfbefehl-Editor ist bereits geöffnet")

        button.evaluate("node => node.click()")

        self._assert_verify_goto_opened_editor()
        self.assert_clean_page()

    def test_placeholder_alert_names_the_field_and_shows_package_warning(
            self):
        """Platzhalter-Warnung mit „Zum Feld“-Knopf neben der Paketwarnung.

        Vorbedingung: Gültiges VERIFY_PACKAGE, VERIFY_FULL="echo TODO" und
        gültiges VERIFY_TESTS, deutsche UI-Sprache.
        Aktion: Einstellungen öffnen und den Knopf im Platzhalter-Hinweis
        klicken (per ``evaluate``, damit Playwright nicht selbst scrollt).
        Erwartung: Der Platzhalter-Hinweis zeigt den neuen Satz und
        „Zum Feld VERIFY_FULL“; die Warnbox ist sichtbar, weil der
        Full-Platzhalter die Paketprüfung nicht besteht, zeigt aber keinen
        VERIFY_TESTS-Befund (gültig gesetzt); der Knopf öffnet den Editor
        von VERIFY_FULL; die Pille der Vollprüfung bleibt
        „TODO-Platzhalter“; keine JS-Fehler.
        """
        self.post_language("de")
        env_path = self.project / ".vibe" / "project.env"
        env_path.write_text(
            "TYPE=generic\nAGENT=tester\n"
            'VERIFY_QUICK="true"\n'
            'VERIFY_PACKAGE="true"\n'
            'VERIFY_FULL="echo TODO"\n'
            'VERIFY_TESTS="tests"\n',
            encoding="utf-8")

        self.open_project()
        self.open_tab("settings")
        section = self.page.locator("[data-nv-psection='verification']")
        section.wait_for(state="visible", timeout=20000)

        pill = section.locator("[data-nv-verify-status='full']")
        self.assertEqual("todo", pill.get_attribute("data-status"))
        self.assertIn("TODO-Platzhalter", pill.inner_text())

        placeholder_alert = section.locator("[data-nv-verify-placeholder-alert]")
        placeholder_alert.wait_for(state="visible", timeout=20000)
        alert_text = placeholder_alert.inner_text()
        self.assertIn(
            "Dieser Befehl prüft nichts (Platzhalter). "
            "Bitte einen echten Test- oder Build-Befehl eintragen.",
            alert_text)
        self.assertIn("Zum Feld VERIFY_FULL", alert_text)
        self.assertNotIn("Paketprüfung fehlt", alert_text)

        # Die Warnbox bleibt sichtbar: Der Full-Platzhalter lässt die
        # Paketprüfung nicht bestehen. Der VERIFY_TESTS-Befund ist dagegen
        # verborgen, weil VERIFY_TESTS gültig gesetzt ist.
        missing_alert = self.page.locator("[data-nv-verify-alert]")
        self.assertTrue(
            missing_alert.is_visible(),
            "Die Warnbox fehlt trotz Full-Platzhalter")
        package_item = self.page.locator(
            "[data-nv-verify-alert-item='package']")
        self.assertTrue(
            package_item.is_visible(),
            "Der Paket-Befund fehlt trotz Full-Platzhalter")
        self.assertIn("VERIFY_PACKAGE", package_item.inner_text())
        self.assertIn("VERIFY_FULL", package_item.inner_text())
        self.assertTrue(
            self._is_hidden(self.page.locator(
                "[data-nv-verify-alert-item='tests']")),
            "Der VERIFY_TESTS-Befund steht trotz gültiger Testangabe")

        button = placeholder_alert.locator(
            "button", has_text="Zum Feld VERIFY_FULL")
        self.assertEqual(1, button.count(), "Der „Zum Feld“-Knopf fehlt")
        self.page.evaluate("() => window.scrollTo(0, 0)")
        button.evaluate("node => node.click()")

        self._assert_verify_goto_opened_editor("VERIFY_FULL")
        self.assert_clean_page()

    def test_generic_type_row_names_type_and_puts_goto_button_next_to_manual_hint(
            self):
        """Typzeile für generic nennt den Typ und bietet den Sprung an.

        Vorbedingung: Fixture-Projekt mit ``TYPE=generic`` ohne Markerdatei
        und ohne VERIFY_PACKAGE/VERIFY_FULL, UI-Sprache Englisch
        (``setUp`` setzt ``post_language("en")``), Einstellungen geöffnet.
        Aktion: Meldung und Knopf im selben ``[data-nv-verify-type]``-Container
        prüfen, Paket-Warnbox prüfen, dann den Knopf der Typzeile klicken.
        Erwartung: Die Zeile nennt ``generic``, die Formulierung ohne
        Vorlage mit manueller Eingabe (im Englischen: template/manual) und
        der alte Fehlertext steht nicht mehr in der Sektion. Genau ein
        ``verify-goto``-Knopf liegt unmittelbar hinter dem Text in
        derselben Zeile und öffnet wie die übrigen Sprungknöpfe den
        Quick-Editor. Die Paket-Warnbox samt eigenem ``verify-goto``-Knopf
        bleibt unverändert sichtbar.
        """
        self.open_project()
        self.open_tab("settings")
        section = self.page.locator("[data-nv-psection='verification']")
        section.wait_for(state="visible", timeout=20000)
        section_text = section.inner_text()
        type_row = section.locator("[data-nv-verify-type]")
        self.assertEqual(
            1, type_row.count(),
            "Container [data-nv-verify-type] fehlt in der "
            "Verifikationssektion; sichtbarer Text: " + section_text)

        type_text = type_row.inner_text()
        lowered = type_text.lower()
        self.assertIn(
            "generic", lowered,
            "Die Typzeile nennt den gewählten Typ nicht: " + type_text)
        self.assertIn(
            "template", lowered,
            "Die Typzeile spricht nicht von der fehlenden Prüf-Vorlage "
            "(EN: template): " + type_text)
        self.assertIn(
            "manual", lowered,
            "Die Typzeile verlangt keine manuelle Eingabe "
            "(EN: manual/manually): " + type_text)
        self.assertTrue(
            any(fragment in lowered
                for fragment in ("no ", "not ", "without")),
            "Die Typzeile sagt nicht, dass es keine Vorlage gibt: "
            + type_text)
        self.assertNotIn(
            "Unknown project type: no template available.", section_text,
            "Der alte Fehlertext steht noch in der Sektion: " + section_text)
        self.assertNotIn(
            "Unbekannter Projekttyp: keine Vorlage verfügbar.", section_text,
            "Der alte deutsche Fehlertext steht noch in der Sektion: "
            + section_text)

        goto_button = type_row.locator("[data-nv-action='verify-goto']")
        self.assertEqual(
            1, goto_button.count(),
            "Genau ein verify-goto-Knopf muss in der Typzeile liegen: "
            + type_text)
        self.assertTrue(
            goto_button.is_visible(),
            "Der verify-goto-Knopf der Typzeile ist nicht sichtbar")
        self.assertEqual(
            "Go to check commands", goto_button.inner_text().strip(),
            "Der Knopf der Typzeile trägt nicht das Sprunglabel")
        classes = (goto_button.get_attribute("class") or "").split()
        self.assertIn("nv-btn", classes, "Typzeilen-Knopf ohne nv-btn-Klasse")
        self.assertIn(
            "nv-compact", classes, "Typzeilen-Knopf ohne nv-compact-Klasse")
        adjacency = goto_button.evaluate("""node => {
          const sibling = node.previousSibling;
          const element = node.previousElementSibling;
          return {
            tag: node.tagName,
            previousText: sibling ? (sibling.textContent || '').trim() : '',
            previousElementText:
              element ? (element.textContent || '').trim() : ''
          };
        }""")
        self.assertEqual(
            "BUTTON", adjacency["tag"],
            "Der Sprung in der Typzeile ist kein Button: " + repr(adjacency))
        previous_text = (
            adjacency["previousText"] or adjacency["previousElementText"])
        self.assertIn(
            "generic", previous_text.lower(),
            "Der Knopf sitzt nicht unmittelbar hinter dem Typtext: "
            + repr(adjacency))
        self.assertIn(
            "template", previous_text.lower(),
            "Unmittelbar vor dem Knopf steht nicht der Meldungstext: "
            + repr(adjacency))

        alert = section.locator("[data-nv-verify-alert]")
        self.assertTrue(
            alert.is_visible(), "Die Paket-Warnbox fehlt oder ist verborgen")
        alert_text = alert.inner_text()
        self.assertIn(
            "Package check missing", alert_text,
            "Die Paket-Warnbox hat ihren Text verloren: " + alert_text)
        self.assertIn(
            "VERIFY_PACKAGE", alert_text,
            "Die Paket-Warnbox nennt VERIFY_PACKAGE nicht mehr: " + alert_text)
        alert_button = alert.locator("[data-nv-action='verify-goto']")
        self.assertEqual(
            1, alert_button.count(),
            "Der eigene verify-goto-Knopf der Warnbox fehlt")
        self.assertTrue(
            alert_button.is_visible(),
            "Der verify-goto-Knopf der Warnbox ist nicht sichtbar")
        self.assertEqual(
            "Go to check commands", alert_button.inner_text().strip(),
            "Der Warnbox-Knopf trägt nicht mehr das Sprunglabel")

        self.page.evaluate("() => window.scrollTo(0, 0)")
        self.assertEqual(
            0, self.page.evaluate("() => window.scrollY"),
            "Vorbedingung: die Seite steht vor dem Klick nicht am Anfang")
        self.assertEqual(
            0, self.page.locator(
                "aside[data-nv-editview] [data-nv-verify-editor]").count(),
            "Vorbedingung: der Prüfbefehl-Editor ist bereits geöffnet")
        goto_button.evaluate("node => node.click()")
        self._assert_verify_goto_opened_editor()
        self.assert_clean_page()

    def test_recognised_type_row_shows_type_without_goto_button(self):
        """Erkannter Projekttyp steht in der Zeile, aber ohne Sprungknopf.

        Vorbedingung: Wie im generic-Fall, jedoch ``TYPE=python`` in der
        ``project.env`` statt des Fixture-Platzhalters ``generic``; die
        Datei wird per Cleanup wieder auf den Fixture-Stand gebracht.
        Aktion: Einstellungen öffnen und die Typzeile prüfen.
        Erwartung: ``[data-nv-verify-type]`` nennt den erkannten Typ mit
        seiner Quelle (EN: Detected project type / from the settings) und
        enthält keinen ``verify-goto``-Knopf; der alte Fehlertext fehlt.
        """
        env_path = self.project / ".vibe" / "project.env"
        self.addCleanup(self.write_project_env)
        env_path.write_text(
            env_path.read_text(encoding="utf-8").replace(
                "TYPE=generic", "TYPE=python"),
            encoding="utf-8")
        self.assertIn(
            "TYPE=python", env_path.read_text(encoding="utf-8"),
            "Vorbedingung: der bekannte Typ wurde nicht eingetragen")

        self.open_project()
        self.open_tab("settings")
        section = self.page.locator("[data-nv-psection='verification']")
        section.wait_for(state="visible", timeout=20000)
        section_text = section.inner_text()
        type_row = section.locator("[data-nv-verify-type]")
        self.assertEqual(
            1, type_row.count(),
            "Container [data-nv-verify-type] fehlt in der "
            "Verifikationssektion; sichtbarer Text: " + section_text)

        type_text = type_row.inner_text()
        self.assertIn(
            "Detected project type", type_text,
            "Die Typzeile meldet den erkannten Typ nicht (EN): " + type_text)
        self.assertIn(
            "python", type_text.lower(),
            "Die Typzeile nennt den erkannten Typ nicht: " + type_text)
        self.assertIn(
            "from the settings", type_text.lower(),
            "Die Typzeile nennt die Quelle des Typs nicht: " + type_text)
        self.assertNotIn(
            "Unknown project type: no template available.", section_text,
            "Der alte Fehlertext steht noch in der Sektion: " + section_text)
        self.assertEqual(
            0, type_row.locator("[data-nv-action='verify-goto']").count(),
            "Bei einem erkannten Projekttyp darf die Typzeile keinen "
            "verify-goto-Knopf enthalten: " + type_text)
        self.assert_clean_page()


if __name__ == "__main__":
    unittest.main()
