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
        self.assertIn("TODO", error.inner_text())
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
        self._assert_verify_goto_opened_quick_editor(expected_env="VERIFY_TESTS")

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

    def _assert_verify_goto_opened_quick_editor(
            self, expected_env="VERIFY_QUICK"):
        """Wartet auf Scroll zum Verifikationsbereich und Editor.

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
        self._assert_verify_goto_opened_quick_editor()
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

        self._assert_verify_goto_opened_quick_editor()
        self.assert_clean_page()


if __name__ == "__main__":
    unittest.main()
