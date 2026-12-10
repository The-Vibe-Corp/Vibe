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
        self.assertIn("TODO", error.inner_text())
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


if __name__ == "__main__":
    unittest.main()
