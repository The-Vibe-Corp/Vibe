"""GH-339: Browserabnahme des Vibe-Agent-Schritts und der optionalen Modellliste.

Der Test nutzt dieselbe isolierte vibe-web-Instanz wie ``test_setup_ui``
(temporäres VIBE/HOME, Attrappen-opencode, eigener Port). Es gibt keine
echten Modell-, Run- oder Netzaufrufe; die Attrappen liefern Version,
Anmeldung und Modellliste lokal.

Aufruf: python3 -m unittest tests.browser.test_setup_vibe_agent_ui -v
"""

import json
import unittest

from tests.browser import test_setup_ui as setup_ui

FREE_MODEL = setup_ui.OC_FREE_MODEL
FOREIGN_MODEL = setup_ui.OC_FOREIGN_MODEL


class _VibeAgentSetupBase(setup_ui.SetupUIBase):
    """Isolierte Instanz ohne die geerbten ON-1/ON-2-Fälle."""

    test_00_fresh_install_redirects_to_setup_only_once = None
    test_new_project_enables_the_workpackage_option_on_finish = None
    test_language_switch_changes_visible_texts_and_keeps_progress = None
    test_no_horizontal_page_scroll_at_390px_in_de_and_en = None
    test_opencode_version_is_detected_without_access = None
    test_six_tabs_keyboard_navigation_and_visible_focus = None
    test_skipped_step_is_visible_and_survives_reload = None

    def setUp(self):
        super().setUp()
        for path in (self.root / "home" / ".config" / "opencode" /
                     "agents").glob("*.md"):
            path.unlink()
        for name in ("profiles.json", "setup.json", "agents.json"):
            (self.state_dir / name).unlink(missing_ok=True)

    def make_opencode_ready(self):
        self.ready_marker.write_text("ready", encoding="utf-8")
        self.auth_marker.write_text("ready", encoding="utf-8")

    def agent_path(self, name):
        return (self.root / "home" / ".config" / "opencode" / "agents" /
                (name + ".md"))

    def vibe_agent_view(self):
        status, body = self.request(
            "GET", "/api/setup/vibe_agent", token=self.token)
        self.assertEqual(200, status, body)
        return json.loads(body)

    def open_vibe_agent_step(self, language="de"):
        self.post_language(language)
        self.open_setup()
        self.select_step("vibe_agent")
        self.page.locator("[data-nv-vibe-agent]").wait_for(
            state="visible", timeout=20000)

    def vibe_agent_model(self, model=FREE_MODEL):
        return self.page.locator(
            "[data-nv-vibe-agent-model='%s']" % model)


class VibeAgentPanelUITest(_VibeAgentSetupBase):
    """Reihenfolge, Pflichtfelder und ausgeblendete technische Optionen."""

    def test_panel_orders_name_model_prompt_and_hides_technical_fields(self):
        """Vorbedingung: OpenCode mit Anbieter und nutzbarem Modell.

        Aktion: den Vibe-Agent-Tab öffnen und die Formularstruktur prüfen.
        Erwartung: Name vor Modellauswahl vor Prompt, ausschließlich nutzbare
        Modelle, Prompt zunächst gesperrt, keine Bedienelemente für Modus,
        Permissions oder Subagenten-Rechte. Fehlerfall: technische Felder
        erscheinen als Optionen oder die Reihenfolge ist vertauscht.
        """
        self.make_opencode_ready()
        self.open_vibe_agent_step("de")

        models = self.page.locator("[data-nv-vibe-agent-model]")
        self.assertEqual(1, models.count(),
                         "Es erscheint nicht genau das nutzbare Modell")
        self.assertEqual(FREE_MODEL, models.first.get_attribute(
            "data-nv-vibe-agent-model"))
        self.assertEqual(0, self.page.locator(
            "[data-nv-vibe-agent-model='%s']" % FOREIGN_MODEL).count(),
            "Ein nicht nutzbares Modell wird angeboten")

        order = self.page.evaluate("""() => {
          const name = document.querySelector('[data-nv-vibe-agent-name]');
          const models = document.querySelector('[data-nv-vibe-agent-models]');
          const prompt = document.querySelector('[data-nv-vibe-agent-prompt]');
          if (!name || !models || !prompt) return null;
          const following = (a, b) =>
            !!(a.compareDocumentPosition(b)
               & Node.DOCUMENT_POSITION_FOLLOWING);
          return {
            nameBeforeModels: following(name, models),
            modelsBeforePrompt: following(models, prompt),
            promptDisabled: prompt.disabled
          };
        }""")
        self.assertIsNotNone(order, "Name, Modellblock oder Prompt fehlen")
        self.assertTrue(order["nameBeforeModels"],
                        "Die Modellauswahl steht nicht nach dem Namen")
        self.assertTrue(order["modelsBeforePrompt"],
                        "Der Prompt steht nicht nach der Modellauswahl")
        self.assertTrue(order["promptDisabled"],
                        "Der Prompt ist vor der Modellwahl bereits aktiv")

        self.assertEqual(
            0,
            self.page.locator(
                "[data-nv-vibe-agent-mode],"
                " [data-nv-vibe-agent-permissions],"
                " [data-nv-vibe-agent-task],"
                " [data-nv-vibe-agent-subagents]").count(),
            "Technische Felder erscheinen als Bedienelemente")
        controls = self.page.locator(
            "[data-nv-vibe-agent] input:not([type='hidden']),"
            " [data-nv-vibe-agent] textarea,"
            " [data-nv-vibe-agent] select")
        self.assertEqual(2, controls.count(),
                         "Es gibt mehr als die zwei Pflichtfelder Name und Prompt")
        self.assert_no_page_errors()

    def test_prompt_is_enabled_prefilled_and_the_first_agent_is_created(self):
        """Vorbedingung: OpenCode bereit, noch kein Vibe-Agent.

        Aktion: Modell wählen, dann Name und Prompt ausfüllen und anlegen.
        Erwartung: der Prompt wird nach der Modellwahl aktiv und mit einem
        editierbaren Standardtext gefüllt; der POST legt den globalen Agenten
        mit dem eingegebenen Prompt an, der Schritt ist danach erledigt und
        die Oberfläche nennt den Agentennamen. Bei ``configured=true`` wird
        das Formular nicht mehr angezeigt, nur die Erledigt-Zusammenfassung
        — auch nach erneutem Öffnen des Schritts; ohne Agenten bleibt das
        Formular sichtbar (siehe Panel-Fall oben). Fehlerfall: der Prompt
        bleibt gesperrt, leer, der Schritt bleibt offen oder das Formular
        steht nach „Erledigt“ weiter da.
        """
        self.make_opencode_ready()
        self.open_vibe_agent_step("de")

        prompt = self.page.locator("[data-nv-vibe-agent-prompt]")
        self.assertTrue(prompt.is_disabled(),
                        "Der Prompt ist vor der Modellwahl aktiv")
        self.vibe_agent_model().click()
        self.wait_until(
            lambda: not prompt.is_disabled(),
            message="Der Prompt wurde nach der Modellwahl nicht aktiv")
        default_prompt = prompt.input_value()
        self.assertGreater(len(default_prompt.strip()), 20,
                           "Der vorbefüllte Prompt ist leer: " + repr(default_prompt))
        self.assertTrue(prompt.is_editable(),
                        "Der vorbefüllte Prompt ist nicht editierbar")

        name = "vibe-ui"
        custom_prompt = "Du bist der Vibe-Agent dieses Projekts."
        self.page.locator("[data-nv-vibe-agent-name]").fill(name)
        prompt.fill(custom_prompt)
        self.page.locator("[data-nv-vibe-agent-create]").click()

        self.wait_until(
            lambda: self.vibe_agent_view()["vibe_agent"]["configured"],
            message="Der Agent wurde über die Oberfläche nicht angelegt",
            timeout=20)
        status = self.vibe_agent_view()
        self.assertEqual(name, status["vibe_agent"]["name"])
        self.assertEqual(FREE_MODEL, status["vibe_agent"]["model"])

        path = self.agent_path(name)
        self.assertTrue(path.is_file(), "Die Agentendatei fehlt")
        text = path.read_text(encoding="utf-8")
        self.assertIn(custom_prompt, text,
                      "Der eingegebene Prompt wurde nicht gespeichert")
        self.assertRegex(text, r"(?m)^mode: primary$")

        self.wait_until(
            lambda: self.page.locator(
                "[data-nv-vibe-agent-status][data-state='done']").count() > 0,
            message="Die Oberfläche meldet den angelegten Agenten nicht")
        status_text = self.page.locator("[data-nv-vibe-agent-status]").inner_text()
        self.assertIn(name, status_text,
                      "Der Agentenname fehlt in der Statusanzeige")
        self.assertEqual("done", setup_ui.step_state(
            self.get_setup(), "vibe_agent"),
            "Der Vibe-Agent-Schritt bleibt nach dem Anlegen offen")

        def assert_no_formular():
            for selector in ("[data-nv-vibe-agent-name]",
                             "[data-nv-vibe-agent-prompt]",
                             "[data-nv-vibe-agent-create]",
                             "[data-nv-vibe-agent-model]",
                             "[data-nv-vibe-agent-model-help]"):
                control = self.page.locator(selector).first
                self.assertTrue(
                    control.count() == 0 or not control.is_visible(),
                    "Das Vibe-Agent-Formular steht nach Erledigt noch da: "
                    + selector)
            done_text = self.page.locator(
                "[data-nv-vibe-agent-status]").inner_text()
            self.assertIn(name, done_text,
                          "Die Erledigt-Zusammenfassung nennt den Agenten "
                          "nicht mehr")

        assert_no_formular()
        # Auch beim frischen Laden mit configured=true bleibt es bei der
        # Zusammenfassung ohne Formular.
        self.open_vibe_agent_step("de")
        self.wait_until(
            lambda: self.page.locator(
                "[data-nv-vibe-agent-status][data-state='done']").count() > 0,
            message="Der Schritt meldet den Agenten nach erneutem Öffnen "
                    "nicht als erledigt")
        assert_no_formular()

        self.assertFalse(self.run_log.exists(),
                         "Das Anlegen löste einen Modellaufruf aus")
        self.assert_no_page_errors()

    def visible_create_controls(self):
        """Create-form controls of the vibe-agent panel that are visible.

        A finished step shows only its result, so none of these may stay
        visible (disabled copies of the form count as visible here).
        """
        return self.page.evaluate("""() => Array.from(document.querySelectorAll(
          '[data-nv-vibe-agent] [data-nv-vibe-agent-name],'
          + ' [data-nv-vibe-agent] [data-nv-vibe-agent-prompt],'
          + ' [data-nv-vibe-agent] [data-nv-vibe-agent-model],'
          + ' [data-nv-vibe-agent] [data-nv-vibe-agent-create]'))
          .filter(node => !!(node.offsetWidth || node.offsetHeight
                             || node.getClientRects().length))
          .map(node => node.getAttribute('data-nv-vibe-agent-name') !== null
            ? 'name'
            : node.getAttribute('data-nv-vibe-agent-prompt') !== null
            ? 'prompt'
            : node.getAttribute('data-nv-vibe-agent-model') !== null
            ? 'model'
            : 'create')""")

    def test_created_vibe_agent_shows_only_the_result_without_the_form(self):
        """Vorbedingung: OpenCode bereit, noch kein Vibe-Agent.

        Aktion: Modell waehlen, Name/Prompt fuellen, anlegen, Schritt
        erneut oeffnen. Erwartung: der erledigte Schritt zeigt nur das
        Ergebnis (Status mit Agentenname); das Anlegeformular
        (Name, Modellwahl, Prompt, Anlegen-Knopf) ist weder sofort noch
        nach dem Wiedereroeffnen sichtbar. Fehlerfall: das deaktivierte
        Formular bleibt als erledigte Karte stehen.
        """
        self.make_opencode_ready()
        self.open_vibe_agent_step("de")
        self.vibe_agent_model().click()
        prompt = self.page.locator("[data-nv-vibe-agent-prompt]")
        self.wait_until(lambda: not prompt.is_disabled(),
                        message="Der Prompt wurde nicht aktiv")

        name = "vibe-ui-done"
        self.page.locator("[data-nv-vibe-agent-name]").fill(name)
        prompt.fill("Du bist der Vibe-Agent dieses Projekts.")
        self.page.locator("[data-nv-vibe-agent-create]").click()

        self.wait_until(
            lambda: self.page.locator(
                "[data-nv-vibe-agent-status][data-state='done']").count() > 0,
            message="Der erledigte Vibe-Agent-Schritt wurde nicht angezeigt",
            timeout=20)
        status_text = self.page.locator(
            "[data-nv-vibe-agent-status]").inner_text()
        self.assertIn(name, status_text,
                      "Der Agentenname fehlt im Ergebnis")
        self.assertEqual([], self.visible_create_controls(),
                         "Das Anlegeformular blieb nach dem Erfolg sichtbar")
        self.assertEqual("done", setup_ui.step_state(
            self.get_setup(), "vibe_agent"))

        # Reopening the finished step must not resurrect the form either.
        self.open_vibe_agent_step("de")
        self.wait_until(
            lambda: self.page.locator(
                "[data-nv-vibe-agent-status][data-state='done']").count() > 0,
            message="Der Vibe-Agent-Schritt war nach dem Wiedereroeffnen "
                    "nicht erledigt", timeout=20)
        self.assertEqual([], self.visible_create_controls(),
                         "Das Anlegeformular erschien beim Wiedereroeffnen "
                         "erneut")
        self.assert_no_page_errors()

    def test_no_usable_models_names_the_minimum_and_keeps_the_opencode_link(self):
        """Vorbedingung: kein verbundener Anbieter, daher keine Modelle.

        Aktion: Vibe-Agent-Schritt in DE und EN öffnen und dem Link zum
        OpenCode-Schritt folgen. Erwartung: die „Keine nutzbaren
        Modelle“-Meldung nennt das konkrete Minimum (mindestens ein
        verbundener Anbieter im OpenCode-Schritt) und behält den Link zum
        OpenCode-Schritt, der diesen Tab öffnet. Fehlerfall: die Meldung
        bleibt bei der allgemeinen Aufforderung stehen oder der Link wird
        durch die neue Formulierung verdrängt.
        """
        expectations = {
            "de": ("Keine nutzbaren Modelle",
                   "mindestens ein verbundener anbieter"),
            "en": ("No usable models",
                   "at least one connected provider"),
        }
        for language in ("de", "en"):
            with self.subTest(language=language):
                # Kein ready/auth-Marker: kein Anbieter ist verbunden.
                self.open_vibe_agent_step(language)
                no_models = self.page.locator(
                    "[data-nv-vibe-agent-no-models]")
                no_models.wait_for(state="visible", timeout=20000)
                text = no_models.inner_text() or ""
                heading, minimum = expectations[language]
                self.assertIn(heading, text,
                              "Die Keine-Modelle-Meldung fehlt in " + language)
                self.assertIn(
                    minimum, text.lower(),
                    "Die Meldung nennt das konkrete Minimum in " + language
                    + " nicht: " + repr(text))
                self.assertIn(
                    "opencode", text.lower(),
                    "Die Meldung nennt den OpenCode-Schritt in " + language
                    + " nicht: " + repr(text))

                models_block = self.page.locator(
                    "[data-nv-vibe-agent-models]")
                link = models_block.locator("a[href='#/setup/opencode']")
                if link.count() == 0:
                    link = models_block.locator("a").filter(
                        has_text="OpenCode")
                self.assertGreaterEqual(link.count(), 1,
                                        "Der Link zum OpenCode-Schritt fehlt")
                self.assertEqual(
                    "#/setup/opencode",
                    (link.first.get_attribute("href") or "").strip())
                link.first.click()
                self.wait_until(
                    lambda: self.page.locator(
                        "[role='tab'][data-nv-step='opencode']"
                        "[aria-selected='true']").count() > 0,
                    timeout=15,
                    message="Der Link öffnete den OpenCode-Tab nicht")
        self.assert_no_page_errors()

    def test_panel_texts_switch_between_german_and_english(self):
        """Vorbedingung: 390 x 844 px, DE und EN, nutzbares Modell.

        Aktion: den Vibe-Agent-Tab in beiden Sprachen öffnen. Erwartung:
        Tab, Namensfeld, Anlegen-Knopf und optionale Modellliste sind
        übersetzt und es gibt kein horizontales Scrollen. Fehlerfall: eine
        Sprache bleibt deutsch oder der Inhalt läuft aus dem Viewport.
        """
        self.make_opencode_ready()
        self.page.set_viewport_size({"width": 390, "height": 844})
        expected = {
            "de": ("Vibe-Agent", "Name des Vibe-Agenten", "Vibe-Agent anlegen"),
            "en": ("Vibe agent", "Vibe agent name", "Create vibe agent"),
        }
        for language in ("de", "en"):
            with self.subTest(language=language):
                self.open_vibe_agent_step(language)
                panel = self.page.locator("[data-nv-vibe-agent]").inner_text()
                for text in expected[language]:
                    self.assertIn(text, panel,
                                  "Text fehlt in " + language + ": " + text)
                metrics = self.page.evaluate("""() => ({
                  docScroll: document.documentElement.scrollWidth,
                  docClient: document.documentElement.clientWidth,
                  bodyScroll: document.body.scrollWidth,
                  inner: window.innerWidth
                })""")
                self.assertEqual(390, metrics["inner"])
                self.assertLessEqual(metrics["docScroll"],
                                     metrics["docClient"] + 1,
                                     "Horizontaler Seitenscroll in " + language)
                self.assertLessEqual(metrics["bodyScroll"], metrics["inner"] + 1,
                                     "Inhalt ragt in " + language + " über den Viewport")
        self.assert_no_page_errors()


class OptionalOpenCodeModelsUITest(_VibeAgentSetupBase):
    """GH-339: Die Modellliste im OpenCode-Schritt ist optional und eingeklappt."""

    def test_model_list_is_collapsed_after_the_provider_connects(self):
        """Vorbedingung: OpenCode bereit, Anbieter verbunden, kein Modell.

        Aktion: den OpenCode-Schritt öffnen und die Modellliste aufklappen.
        Erwartung: Zustand F ohne Modellwahl, die Liste ist standardmäßig
        eingeklappt, ein sichtbarer Schalter öffnet sie und die Modelle sind
        wählbar, aber nicht Pflicht. Fehlerfall: eine Auswahl blockiert F.
        """
        self.make_opencode_ready()
        self.post_language("de")
        self.open_setup()
        self.select_step("opencode")
        self.wait_until(
            lambda: self.opencode_state().get("state") == "F",
            message="Der OpenCode-Schritt ist ohne Modellwahl nicht bereit")
        state = self.opencode_state()
        self.assertEqual("", state["model"]["selected"])
        self.assertIn(FREE_MODEL, [row["id"] for row in state["models"]])

        section = self.page.locator("[data-nv-opencode-models-section]")
        self.assertEqual(1, section.count(), "Die Modellliste fehlt")
        self.assertFalse(section.is_visible(),
                         "Die Modellliste ist nicht standardmäßig eingeklappt")
        toggle = self.page.locator("[data-nv-opencode-models-toggle]")
        self.assertEqual(1, toggle.count(), "Der Aufklapp-Schalter fehlt")
        self.assertTrue(toggle.is_visible(), "Der Aufklapp-Schalter ist unsichtbar")
        self.assertIn("optional", toggle.inner_text().lower())
        toggle.click()
        row = self.find(
            "[data-nv-opencode-model-row]:has-text('%s')" % FREE_MODEL,
            "tr:has-text('%s')" % FREE_MODEL,
        )
        self.assertTrue(row.is_visible(), "Die Modellliste öffnete sich nicht")

        panel_text = self.page.locator(
            "[role='tabpanel'][data-nv-setup-panel]").inner_text()
        self.assertNotIn("Wähle ein Modell", panel_text,
                         "Der frühere Modell-Blocker ist noch sichtbar")
        self.assert_no_page_errors()


if __name__ == "__main__":
    unittest.main()
