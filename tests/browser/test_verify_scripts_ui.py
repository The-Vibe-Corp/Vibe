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
        """Vorbedingung: Projekt ohne VERIFY_PACKAGE/VERIFY_FULL.

        Aktion: Einstellungen öffnen, Paketstufe bearbeiten und leere,
        TODO- sowie gültige Werte speichern.
        Erwartung: Warnung sichtbar, leere/TODO-Werte werden inline abgelehnt
        ohne die Datei zu ändern, ein gültiger Befehl landet in project.env
        und die Warnung verschwindet.
        """
        self.open_project()
        self.open_tab("settings")
        section = self.page.locator("[data-nv-psection='verification']")
        section.wait_for(state="visible", timeout=20000)
        self.assertEqual(1, section.count())
        self.assertEqual(
            "valid",
            section.locator("[data-nv-verify-status='quick']").get_attribute("data-status"))
        alert = self.page.locator("[data-nv-verify-alert]")
        self.assertTrue(alert.is_visible(), "Die Warnung der Paketprüfung fehlt")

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
        self.wait_until(
            lambda: not self.page.locator("[data-nv-verify-alert]").is_visible(),
            timeout=20,
            message="Die Warnung blieb nach dem gültigen Paketbefehl stehen")
        text = env_path.read_text(encoding="utf-8")
        self.assertIn("VERIFY_PACKAGE='python3 -m pytest -q'", text)
        self.assertIn('VERIFY_QUICK="true"', text)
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

    def test_placeholder_alert_names_the_field_and_suppresses_missing_package_alert(
            self):
        """Platzhalter-Warnung mit „Zum Feld“-Knopf statt Paketfehler.

        Vorbedingung: Gültiges VERIFY_PACKAGE, VERIFY_FULL="echo TODO",
        deutsche UI-Sprache.
        Aktion: Einstellungen öffnen und den Knopf im Platzhalter-Hinweis
        klicken (per ``evaluate``, damit Playwright nicht selbst scrollt).
        Erwartung: Der Platzhalter-Hinweis zeigt den neuen Satz und
        „Zum Feld VERIFY_FULL“; der „Paketprüfung fehlt“-Hinweis ist nicht
        sichtbar; der Knopf öffnet den Editor von VERIFY_FULL; die Pille
        der Vollprüfung bleibt „TODO-Platzhalter“; keine JS-Fehler.
        """
        self.post_language("de")
        env_path = self.project / ".vibe" / "project.env"
        env_path.write_text(
            "TYPE=generic\nAGENT=tester\n"
            'VERIFY_QUICK="true"\n'
            'VERIFY_PACKAGE="true"\n'
            'VERIFY_FULL="echo TODO"\n',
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

        missing_alert = self.page.locator("[data-nv-verify-alert]")
        self.assertFalse(
            missing_alert.is_visible(),
            "Bei gültigem Paket und Full-Platzhalter darf der Hinweis "
            "„Paketprüfung fehlt“ nicht sichtbar sein")

        button = placeholder_alert.locator(
            "button", has_text="Zum Feld VERIFY_FULL")
        self.assertEqual(1, button.count(), "Der „Zum Feld“-Knopf fehlt")
        self.page.evaluate("() => window.scrollTo(0, 0)")
        button.evaluate("node => node.click()")

        self._assert_verify_goto_opened_editor("VERIFY_FULL")
        self.assert_clean_page()


if __name__ == "__main__":
    unittest.main()
