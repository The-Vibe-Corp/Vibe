"""Verifikationsbereich der Projekteinstellungen im Browser (GH-272).

Nutzt die isolierte Server-/Browser-Fixture der Projektansicht und prüft den
sichtbaren Weg vom Warnhinweis über Validierungsfehler bis zum gespeicherten
Paketbefehl.

Aufruf: python3 -m unittest tests.browser.test_verify_scripts_ui -v
"""
import unittest

from tests.browser.test_project_ui import AP22ProjectBrowserTest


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


if __name__ == "__main__":
    unittest.main()
