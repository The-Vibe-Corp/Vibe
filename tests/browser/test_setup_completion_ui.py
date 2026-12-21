"""Browser acceptance for a completed setup run: from the provider/vault
steps through the vibe agent to the first project and work package.

The whole flow runs against one isolated ``vibe-web`` instance (temporary
VIBE/HOME, fake opencode/npm binaries, own ports; see
``tests.browser.test_setup_ui.SetupUIBase``). No real provider, model or
OS keyring is touched: ``secret-tool`` is stubbed to fail so the first-run
vault key is created deterministically inside the temporary state dir.

Run: python3 -m unittest tests.browser.test_setup_completion_ui -v
"""

import json
import unittest

from tests.browser import test_setup_ui as setup_ui


class SetupCompletionUITest(setup_ui.SetupUIBase):
    """One end-to-end pass to a created work package, without leftover
    waiting cards or duplicate creations on the way."""

    test_00_fresh_install_redirects_to_setup_only_once = None
    test_new_project_enables_the_workpackage_option_on_finish = None
    test_language_switch_changes_visible_texts_and_keeps_progress = None
    test_no_horizontal_page_scroll_at_390px_in_de_and_en = None
    test_opencode_version_is_detected_without_access = None
    test_six_tabs_keyboard_navigation_and_visible_focus = None
    test_skipped_step_is_visible_and_survives_reload = None

    CREATE_VAULT_KEY = (
        "[data-nv-opencode-create-vault-key]",
        "[role='tabpanel'] button:has-text('Tresorschlüssel anlegen')",
        "[role='tabpanel'] button:has-text('Create vault key')",
    )
    VAULT_GATE = "[data-nv-opencode-vault-gate]"
    BIG_GUIDE_PARTS = (
        "[data-nv-guide-step]",
        "[data-nv-guide-action]",
        "[data-nv-guide-check]",
        "[data-nv-guide-skip]",
    )

    @classmethod
    def adjust_env(cls, env):
        # No vault key from the environment and no OS keyring: creating
        # the first-run vault key must happen through the UI.
        env.pop("VIBE_KEYS_VAULT_KEY", None)
        fake = cls.bin_dir / "secret-tool"
        fake.write_text("#!/usr/bin/env bash\nexit 1\n", encoding="utf-8")
        fake.chmod(0o755)

    def setUp(self):
        super().setUp()
        for path in (self.root / "home" / ".config" / "opencode" /
                     "agents").glob("*.md"):
            path.unlink()
        for name in ("profiles.json", "setup.json", "agents.json"):
            (self.state_dir / name).unlink(missing_ok=True)
        self.ready_marker.write_text("ready", encoding="utf-8")
        # Deliberately no auth marker: without it (and without a vault
        # key) the fake harness reports state D, as in the vault tests.
        # Saving the provider key below connects the provider via the
        # vault, which is enough for a usable vibe-agent model.

    # ---------- helpers ----------

    def panel(self):
        return self.page.locator("[role='tabpanel'][data-nv-setup-panel]")

    def visible_big_guide_parts(self, include_waiting=False):
        panel = self.panel()
        selectors = self.BIG_GUIDE_PARTS
        if include_waiting:
            selectors = selectors + ("[data-nv-guide-waiting]",)
        visible = []
        for selector in selectors:
            locator = panel.locator(selector)
            for index in range(locator.count()):
                if locator.nth(index).is_visible():
                    visible.append(selector)
                    break
        return visible

    def assert_no_large_waiting_card(self, where):
        # Once a step is done, not even the small waiting banner may stay.
        self.assertEqual(
            [], self.visible_big_guide_parts(include_waiting=True),
            "Eine grosse Wartekarte blieb sichtbar (" + where + "): "
            + repr(self.visible_big_guide_parts(include_waiting=True)))
        text = self.panel().inner_text() or ""
        self.assertNotIn("Wartet auf eine Aktion außerhalb von Vibe.", text)
        self.assertNotIn("Waiting for an action outside Vibe.", text)

    def visible_vibe_agent_controls(self):
        return self.page.evaluate("""() => Array.from(document.querySelectorAll(
          '[data-nv-vibe-agent] [data-nv-vibe-agent-name],'
          + ' [data-nv-vibe-agent] [data-nv-vibe-agent-prompt],'
          + ' [data-nv-vibe-agent] [data-nv-vibe-agent-model],'
          + ' [data-nv-vibe-agent] [data-nv-vibe-agent-create]'))
          .filter(node => !!(node.offsetWidth || node.offsetHeight
                             || node.getClientRects().length)).length""")

    def vibe_agent_view(self):
        status, body = self.request(
            "GET", "/api/setup/vibe_agent", token=self.token)
        self.assertEqual(200, status, body)
        return json.loads(body)

    # ---------- the flow ----------

    def test_completed_setup_has_no_waiting_cards_or_duplicates(self):
        """Provider card parked and resumed by the step status, vault key
        confirmed in place, vibe agent and first package created exactly
        once: at the end no waiting card is left large or visible and
        re-triggering the finished forms creates nothing twice."""
        self.create_project_on_disk()
        self.post_language("de")
        self.open_setup()
        self.select_step("opencode")
        self.wait_until(
            lambda: self.opencode_state().get("state") == "D", timeout=25,
            message="OpenCode-Zustand D wurde nicht erreicht")
        self.wait_until(
            lambda: self.page.locator(self.VAULT_GATE).count() > 0
                    and self.page.locator(self.VAULT_GATE).first.is_visible(),
            timeout=15, message="Der Tresor-Hinweis fehlt")

        # Park the provider card, then create the vault key in place.
        card = self.page.locator('section[data-nv-guide="provider"]')
        card.wait_for(state="visible", timeout=20000)
        self.assertIn("[data-nv-guide-step]", self.visible_big_guide_parts(),
                      "Vorbedingung: die volle Anbieterkarte fehlt")
        card.locator("[data-nv-guide-skip]").click()
        self.wait_until(
            lambda: not self.visible_big_guide_parts(),
            timeout=15,
            message="Die Wartekarte blieb nach Continue later gross: "
                    + repr(self.visible_big_guide_parts()))

        self.find(*self.CREATE_VAULT_KEY).click()
        self.wait_until(
            lambda: "Tresorschlüssel angelegt." in self.panel_text()
                    or "Tresorschlüssel ist bereits verfügbar."
                    in self.panel_text(),
            timeout=20,
            message="Die Tresorschluessel-Bestaetigung fehlt im Panel")
        self.wait_until(
            lambda: self.page.locator(self.VAULT_GATE).count() == 0,
            timeout=15, message="Der Tresor-Hinweis blieb stehen")
        tab = self.page.locator("[role='tab'][data-nv-step='opencode']")
        self.assertEqual("true", tab.get_attribute("aria-selected"),
                         "Der Schritt wechselte ungefragt")

        # Save the provider key: the step turns green (done) and the
        # parked card must follow -- no waiting banner, no instructions.
        self.find(*self.SECRET_INPUT).fill("sk-CompletionTest9876")
        self.find(*self.SAVE_KEY).click()
        self.wait_until(
            lambda: self.opencode_state().get("state") == "F", timeout=25,
            message="Nach dem Schluesselspeichern wurde F nicht erreicht")
        self.wait_server(
            lambda payload: setup_ui.step_state(payload, "opencode")
            == "done",
            timeout=20,
            message="Der OpenCode-Schritt wurde nicht als erledigt gemeldet")
        self.assert_no_large_waiting_card("nach dem Schluesselspeichern")

        # Vibe agent: created once, afterwards only the result is shown.
        self.select_step("vibe_agent")
        self.page.locator("[data-nv-vibe-agent]").wait_for(
            state="visible", timeout=20000)
        model_button = self.page.locator(
            "[data-nv-vibe-agent-model='%s']" % setup_ui.OC_FREE_MODEL)
        model_button.wait_for(state="visible", timeout=20000)
        model_button.click()
        prompt = self.page.locator("[data-nv-vibe-agent-prompt]")
        self.wait_until(lambda: not prompt.is_disabled(),
                        message="Der Prompt wurde nicht aktiv")
        self.page.locator("[data-nv-vibe-agent-name]").fill("vibe-ui-accept")
        self.page.locator("[data-nv-vibe-agent-create]").click()
        self.wait_until(
            lambda: self.vibe_agent_view()["vibe_agent"]["configured"],
            timeout=20, message="Der Vibe-Agent wurde nicht angelegt")
        self.wait_until(
            lambda: self.page.locator(
                "[data-nv-vibe-agent-status][data-state='done']").count() > 0,
            timeout=20, message="Der Vibe-Agent-Schritt ist nicht erledigt")
        self.assertEqual(0, self.visible_vibe_agent_controls(),
                         "Das Vibe-Agent-Formular blieb nach Erfolg sichtbar")
        self.assert_no_large_waiting_card("nach dem Vibe-Agenten")

        # Finish: first project (guide skipped), then first work package.
        self.select_step("finish")
        panel = self.panel()
        project_form = panel.locator("[data-nv-first-project]")
        project_form.wait_for(state="visible", timeout=20000)
        project_name = "acceptproj"
        name_field = project_form.locator("[data-nv-project-name]")
        name_field.wait_for(state="visible", timeout=20000)
        name_field.fill(project_name)
        types = project_form.locator("[data-nv-project-type] option")
        self.wait_until(lambda: types.count() > 0, timeout=20,
                        message="Es sind keine Projekttypen vorhanden")
        project_form.locator("[data-nv-project-type]").select_option("generic")
        project_form.locator("[data-nv-project-create]").click()
        guide = panel.locator("[data-nv-project-guide]")
        guide.wait_for(state="visible", timeout=20000)
        guide.locator("[data-nv-project-guide-skip]").click()

        package = panel.locator("[data-nv-first-package]")
        package.wait_for(state="visible", timeout=20000)
        project_select = package.locator("[data-nv-package-project]")
        self.wait_until(
            lambda: project_select.input_value() == project_name,
            timeout=15,
            message="Das Paketformular zeigt nicht das neue Projekt: "
                    + repr(project_select.input_value()))
        # The project name must not survive as an editable duplicate value.
        leftover = panel.locator("[data-nv-project-name]")
        if leftover.count() and leftover.first.is_visible():
            self.assertNotEqual(project_name, leftover.first.input_value(),
                                "Das Projektformular behielt den Namen")

        title = "Erste Annahme ohne Doppelanlage"
        package.locator("[data-nv-package-title]").fill(title)
        package.locator("[data-nv-package-goal]").fill(
            "Ein neuer Nutzer kommt ohne Wartekarten bis zum Paket.")
        package.locator("[data-nv-package-criteria]").fill(
            "Genau ein Ticket entsteht.\nKeine Wartekarte bleibt sichtbar.")
        save = package.locator("[data-nv-package-save]")
        save.click()
        result = package.locator("[data-nv-package-result]")
        self.wait_until(
            lambda: result.count() > 0 and result.is_visible(),
            timeout=20, message="Das Arbeitspaket wurde nicht angelegt")

        tickets_path = self.root / project_name / ".vibe" / "tickets.json"
        tickets = json.loads(tickets_path.read_text(
            encoding="utf-8"))["tickets"]
        self.assertEqual(1, len(tickets), repr(tickets))
        self.assertEqual(title, tickets[0]["title"])
        self.assertEqual("open", tickets[0]["state"])

        # No duplicate creation: the finished package form is locked or
        # gone, and re-triggering it changes nothing.
        save_gone = save.count() == 0 or not save.first.is_visible()
        if not save_gone:
            self.assertTrue(save.first.is_disabled(),
                            "Der Paket-Knopf blieb aktiv: Doppelanlage")
        if save.count() > 0:
            save.first.evaluate("node => node.click()")
        self.page.wait_for_timeout(700)
        tickets_after = json.loads(tickets_path.read_text(
            encoding="utf-8"))["tickets"]
        self.assertEqual(1, len(tickets_after), repr(tickets_after))
        self.assertEqual(tickets[0]["id"], tickets_after[0]["id"])
        self.assertEqual(1, self.project_names().count(project_name))

        self.assert_no_large_waiting_card("am Ende des Durchlaufs")
        self.assertEqual("done", setup_ui.step_state(
            self.get_setup(), "vibe_agent"))
        self.assert_no_page_errors()


if __name__ == "__main__":
    unittest.main()
