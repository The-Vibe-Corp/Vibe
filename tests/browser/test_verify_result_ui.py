"""Manuelles Prüfergebnis im Register „Ausgabe“ (GH-448).

Nutzt die isolierte Server-/Browser-Fixture der Projektansicht
(``AP22ProjectBrowserTest``) und prüft den sichtbaren Weg: „Prüfen“ bzw.
„Vollprüfung“ im „Weitere Aktionen“-Dropdown startet die Prüfung und öffnet
das Register „Ausgabe“. Dort erscheint oberhalb des Agentenprotokolls eine
Ergebniskarte mit Status (laufend/bestanden/fehlgeschlagen), Exit-Code,
Zeitstempeln und Log; ein Fehlschlag ist zusätzlich als
``nv-verify-result-failed`` hervorgehoben.

Aufruf: python3 -m unittest tests.browser.test_verify_result_ui -v
"""
import json
import re
import time
import unittest

from tests.browser.test_project_ui import AP22ProjectBrowserTest, PROJECT

QUICK_PASS_MARKER = "verify-ui-quick-pass-marker"
QUICK_SLEEP_START_MARKER = "verify-ui-quick-sleep-start-marker"
QUICK_SLEEP_END_MARKER = "verify-ui-quick-sleep-end-marker"
FULL_FAIL_MARKER = "verify-ui-full-fail-marker"
FAILED_EXIT_CODE = 7

DATE_OR_TIME = re.compile(
    r"(\d{4}-\d{2}-\d{2}|\d{1,2}[./-]\d{1,2}[./-]\d{2,4})"
    r"|\d{1,2}:\d{2}(:\d{2})?")


class VerifyResultUiTest(AP22ProjectBrowserTest):
    """Prüfungsergebnis im Ausgabe-Register, Erfolg und Fehlschlag."""

    # Die Fixture-Klasse wird geteilt: Verify-State und Prüfprotokoll des
    # vorherigen Falls dürfen den nächsten nicht verdecken.
    def _cleanup_verify_files(self):
        for name in (f"{PROJECT}.verify.json", f"{PROJECT}.verify.log"):
            (self.log_dir / name).unlink(missing_ok=True)

    def setUp(self):
        super().setUp()
        self._cleanup_verify_files()
        self._write_verify_env(
            quick=f"echo {QUICK_PASS_MARKER}",
            full=f"echo {FULL_FAIL_MARKER}; exit {FAILED_EXIT_CODE}",
        )

    def tearDown(self):
        # Die von der Fixture geschriebene project.env wiederherstellen
        # und die Verify-Artefakte dieses Falls aufräumen.
        try:
            self.write_project_env()
        finally:
            self._cleanup_verify_files()
            super().tearDown()

    # ---------- Fixture und Aktionen ----------

    def _write_verify_env(self, quick, full):
        """Setzt definierte VERIFY_QUICK-/VERIFY_FULL-Befehle in der
        project.env und erhält alle übrigen Schlüssel der Fixture."""
        self.assertNotIn('"', quick + full)
        env_path = self.project / ".vibe" / "project.env"
        lines = env_path.read_text(encoding="utf-8").splitlines()
        replacements = {
            "VERIFY_QUICK": f'VERIFY_QUICK="{quick}"',
            "VERIFY_FULL": f'VERIFY_FULL="{full}"',
        }
        seen = set()
        rewritten = []
        for line in lines:
            key = line.split("=", 1)[0].strip() if "=" in line else ""
            if key in replacements:
                rewritten.append(replacements[key])
                seen.add(key)
            else:
                rewritten.append(line)
        for key, line in replacements.items():
            if key not in seen:
                rewritten.append(line)
        env_path.write_text("\n".join(rewritten) + "\n", encoding="utf-8")

    def _click_verify_action(self, mode):
        """Öffnet „Weitere Aktionen“ und klickt den sichtbaren Prüfknopf.

        ``quick`` ist der Knopf „Prüfen“ (``data-nv-action='verify'``),
        ``full`` der Knopf „Vollprüfung“ (``data-nv-verify='full'``).
        """
        more = self.page.locator("details[data-nv-more-actions]")
        self.assertEqual(
            1, more.count(), "Das Aktions-Dropdown fehlt im Header")
        if mode == "quick":
            button = more.locator("[data-nv-action='verify']")
        else:
            button = more.locator("[data-nv-verify='full']")
        self.assertEqual(1, button.count(), f"Der Prüfknopf {mode!r} fehlt")
        if not button.first.is_visible():
            more.locator("summary").first.click()
        button.first.wait_for(state="visible", timeout=20000)
        button.first.click()

    # ---------- Glocke: abgeschlossene Prüfläufe ----------

    def _write_verify_state(self, state, mode, exit_code, run_id):
        """Schreibt einen abgeschlossenen Verify-Zustand samt Protokoll."""
        record = {
            "run_id": run_id,
            "state": state,
            "mode": mode,
            "command": f"echo gh460-{state}",
            "started_at": "2026-12-29T10:00:00Z",
            "finished_at": "2026-12-29T10:00:02Z",
            "exit_code": exit_code,
        }
        (self.log_dir / f"{PROJECT}.verify.json").write_text(
            json.dumps(record, ensure_ascii=False) + "\n", encoding="utf-8")
        (self.log_dir / f"{PROJECT}.verify.log").write_text(
            f"$ echo gh460-{state}\n", encoding="utf-8")

    def _refresh_bell(self):
        self.page.evaluate(
            "async () => { if (window.NV && typeof NV.refreshBell === 'function')"
            " await NV.refreshBell(); }")

    def _open_bell(self):
        bell = self.page.locator("[data-nv-bell]")
        bell.wait_for(state="visible", timeout=15000)
        bell.click()
        panel = self.page.locator("[data-nv-bell-panel]")
        panel.wait_for(state="visible", timeout=15000)
        return panel

    def _bell_rows(self):
        return self.page.evaluate("""() => {
          const panel = document.querySelector('[data-nv-bell-panel]');
          if (!panel) return [];
          return Array.from(panel.querySelectorAll(
            '[data-nv-notification], [data-nv-live-item]')).map(node => ({
              type: node.hasAttribute('data-nv-notification')
                ? 'stored' : 'live',
              id: node.getAttribute('data-nv-notification-id') || '',
              key: node.getAttribute('data-nv-live-key') || '',
              text: node.innerText || node.textContent || '',
              hasDismiss: !!node.querySelector('[data-nv-live-dismiss]'),
            }));
        }""")

    VERIFY_TEXT = re.compile(
        r"(?i)(prüf|verif|check|bestanden|fehlgeschlagen|passed|failed)")

    def _verify_bell_rows(self, rows, state):
        """Findet Live-Glockenzeilen eines abgeschlossenen Prüflaufs.

        Die Zeile wird über Projektname und Prüf-/Statusbezug erkannt (Text
        oder Key), nicht über einen erfundenen DOM-Hook. Der Status muss zur
        erwarteten Prüfungsart passen.
        """
        if state == "failed":
            status = re.compile(r"(?i)(fail|fehl|error)")
        else:
            status = re.compile(r"(?i)(pass|bestanden|erfolg|ok)")
        found = []
        for row in rows:
            if row["type"] != "live" or PROJECT not in row["text"]:
                continue
            key = (row["key"] or "").lower()
            related = bool(self.VERIFY_TEXT.search(row["text"])) or any(
                token in key for token in ("verif", "prüf", "check", "verify"))
            if related and (status.search(row["text"]) or status.search(key)):
                found.append(row)
        return found

    # ---------- Beobachtungen an der Ergebniskarte ----------

    def _verify_card(self):
        return self.page.locator("section[data-nv-verify-result]").first

    def _assert_output_active(self):
        self.wait_until(
            lambda: "/output" in (self.page.evaluate(
                "() => location.hash") or ""),
            timeout=20,
            message="Der Klick auf die Prüfung öffnete nicht das "
                    "Ausgabe-Register (Hash)")
        panel = self.page.locator("section[data-nv-ppanel='output']")
        panel.wait_for(state="visible", timeout=20000)
        self.wait_until(
            lambda: self.page.locator(
                "[data-nv-ptab='output']").get_attribute(
                    "aria-selected") == "true",
            timeout=20,
            message="Der Ausgabe-Tab ist nicht als aktiv markiert")

    def _wait_for_verify_state(self, expected, timeout=30):
        """Pollt die Ergebniskarte bis zum erwarteten Zustand.

        Gibt zurück, ob unterwegs ein sichtbar laufender Zustand (Attribut
        ``running`` und Statustext „Läuft“/„Running“) zu sehen war."""
        deadline = time.time() + timeout
        seen_running = False
        last_state = None
        while time.time() < deadline:
            if self.page.locator(
                    "section[data-nv-verify-result]").count() == 1:
                last_state = self._verify_card().get_attribute("data-state")
                if last_state == "running":
                    status = self._verify_card().locator(
                        "[data-nv-verify-status]")
                    status_text = (
                        (status.inner_text() or "").strip()
                        if status.count() == 1 else "")
                    if re.search(r"(?i)läuft|running", status_text):
                        seen_running = True
                if last_state == expected:
                    return seen_running
            self.page.wait_for_timeout(100)
        self.fail(
            f"Die Ergebniskarte erreichte {expected!r} nicht "
            f"(zuletzt: {last_state!r})")

    def _computed_card_style(self):
        return self.page.evaluate("""() => {
          const card = document.querySelector(
            'section[data-nv-verify-result]');
          if (!card) return null;
          const style = getComputedStyle(card);
          return {
            borderColor: style.borderTopColor,
            borderWidth: style.borderTopWidth,
            borderStyle: style.borderTopStyle,
            backgroundColor: style.backgroundColor,
            boxShadow: style.boxShadow,
          };
        }""")

    def _assert_card_before_agent_log(self):
        order = self.page.evaluate("""() => {
          const card = document.querySelector(
            'section[data-nv-verify-result]');
          const cards = document.querySelector('[data-nv-out-cards]');
          const main = document.querySelector('[data-nv-out-main-wrap]');
          if (!card || !cards || !main) return null;
          const follows = node => (card.compareDocumentPosition(node)
            & Node.DOCUMENT_POSITION_FOLLOWING) !== 0;
          const cardRect = card.getBoundingClientRect();
          return {
            beforeCards: follows(cards),
            beforeMain: follows(main),
            cardBottom: cardRect.bottom,
            cardsTop: cards.getBoundingClientRect().top,
            mainTop: main.getBoundingClientRect().top,
          };
        }""")
        self.assertIsNotNone(
            order, "Ergebniskarte oder Agentenprotokoll fehlt im DOM")
        self.assertTrue(
            order["beforeCards"],
            "Die Ergebniskarte liegt nicht vor [data-nv-out-cards]")
        self.assertTrue(
            order["beforeMain"],
            "Die Ergebniskarte verdeckt das Agentenprotokoll "
            "([data-nv-out-main-wrap] steht darüber)")
        self.assertLessEqual(
            order["cardBottom"], order["cardsTop"] + 1,
            "Die Ergebniskarte überlappt die Agentenkarten geometrisch: "
            f"{order!r}")
        self.assertLessEqual(
            order["cardBottom"], order["mainTop"] + 1,
            "Die Ergebniskarte überlappt das Agentenprotokoll "
            f"geometrisch: {order!r}")

    def _assert_visible_timestamp(self, card, hook):
        node = card.locator(f"[data-nv-verify-{hook}]")
        self.assertEqual(1, node.count(), f"[{hook}] fehlt in der Karte")
        node.wait_for(state="visible", timeout=20000)
        text = (node.inner_text() or "").strip()
        self.assertNotIn(
            text, ("", "–", "-", "—"),
            f"Der Zeitstempel {hook!r} ist nur ein Platzhalter")
        self.assertTrue(
            DATE_OR_TIME.search(text),
            f"Der Zeitstempel {hook!r} zeigt kein Datum/keine Uhrzeit: "
            f"{text!r}")

    def _assert_terminal_card(self, expected_state, expected_mode,
                              expected_exit, marker):
        card = self._verify_card()
        card.wait_for(state="visible", timeout=20000)
        self.assertEqual(
            expected_state, card.get_attribute("data-state"),
            "Die Ergebniskarte trägt nicht den erwarteten Zustand")
        self.assertEqual(
            expected_mode, card.get_attribute("data-mode"),
            "Die Ergebniskarte trägt nicht den erwarteten Prüfmodus")
        self.assertEqual(
            str(expected_exit), card.get_attribute("data-exit-code"),
            "Die Ergebniskarte trägt nicht den erwarteten Exit-Code")
        classes = card.get_attribute("class") or ""
        if expected_state == "failed":
            self.assertIn(
                "nv-verify-result-failed", classes,
                "Die fehlgeschlagene Karte ist nicht als failed markiert")
        else:
            self.assertNotIn(
                "nv-verify-result-failed", classes,
                "Die bestandene Karte trägt die Fehlschlag-Klasse")

        status = card.locator("[data-nv-verify-status]")
        self.assertEqual(1, status.count(), "Der Status-Text fehlt")
        status_text = (status.inner_text() or "").strip()
        if expected_state == "passed":
            self.assertRegex(
                status_text, r"(?i)bestanden|passed",
                f"Der Statustext meldet kein Bestehen: {status_text!r}")
        else:
            self.assertRegex(
                status_text, r"(?i)fehlgeschlagen|failed",
                f"Der Statustext meldet keinen Fehlschlag: {status_text!r}")

        message = card.locator("[data-nv-verify-message]")
        self.assertEqual(1, message.count(), "Die Abschlussmeldung fehlt")
        message_text = (message.inner_text() or "").strip()
        if expected_state == "passed":
            self.assertRegex(
                message_text, r"(?i)bestanden|passed",
                f"Die Meldung meldet kein Bestehen: {message_text!r}")
        else:
            self.assertRegex(
                message_text, r"(?i)fehlgeschlagen|failed",
                f"Die Meldung meldet keinen Fehlschlag: {message_text!r}")
        self.assertRegex(
            message_text, rf"\b{expected_exit}\b",
            f"Die Meldung nennt den Exit-Code {expected_exit} nicht: "
            f"{message_text!r}")

        exit_node = card.locator("[data-nv-verify-exit]")
        self.assertEqual(1, exit_node.count(), "Der Exit-Code fehlt")
        self.assertTrue(exit_node.is_visible(), "Der Exit-Code ist verborgen")
        self.assertRegex(
            exit_node.inner_text() or "", rf"\b{expected_exit}\b",
            "Der sichtbare Exit-Code stimmt nicht")

        self._assert_visible_timestamp(card, "started")
        self._assert_visible_timestamp(card, "finished")

        log = card.locator("[data-nv-verify-log]")
        self.assertEqual(1, log.count(), "Das Prüf-Log fehlt")
        self.assertEqual(
            "pre", log.evaluate("node => node.tagName.toLowerCase()"),
            "Das Prüf-Log ist kein <pre>")
        log.wait_for(state="visible", timeout=20000)
        self.assertIn(
            marker, log.inner_text() or "",
            "Der Log-Marker fehlt in der Ergebniskarte")

        self._assert_card_before_agent_log()
        return card

    # ---------- Fälle ----------

    def test_pruefen_opens_output_and_shows_running_then_passed_result(self):
        """Vorbedingung: ``VERIFY_QUICK`` schläft kurz und endet mit 0.

        Aktion: „Prüfen“ im „Weitere Aktionen“-Dropdown klicken.
        Erwartung: Das Ausgabe-Register wird geöffnet und aktiv; die
        Ergebniskarte steht oberhalb des Agentenprotokolls, durchläuft
        live sichtbar ``running`` („Läuft“) und endet als ``passed`` mit
        Exit-Code 0, sichtbaren Zeitstempeln und beiden Log-Markern. Das
        mehrzeilige Log zeigt gekürzt nur die letzten Zeilen; über
        „Vollständige Ausgabe anzeigen“ erscheint auch der Anfang.
        Fehlerfall: Kein Registerwechsel, keine Karte oder kein
        Statusrücklauf ohne Neuladen.
        """
        self.post_language("de")
        self._write_verify_env(
            quick=(
                f"echo {QUICK_SLEEP_START_MARKER}; "
                "for i in $(seq 1 20); do echo verify-filler-$i; done; "
                f"sleep 4; echo {QUICK_SLEEP_END_MARKER}"),
            full=f"echo {FULL_FAIL_MARKER}; exit {FAILED_EXIT_CODE}",
        )
        self.open_project()

        self._click_verify_action("quick")
        self._assert_output_active()

        seen_running = self._wait_for_verify_state("passed")
        self.assertTrue(
            seen_running,
            "Der Übergang laufend -> bestanden wurde in der Ausgabe nie "
            "als sichtbarer Statustext „Läuft“ (data-state='running') "
            "dargestellt")

        card = self._assert_terminal_card(
            "passed", "quick", 0, QUICK_SLEEP_END_MARKER)
        log_locator = card.locator("[data-nv-verify-log]")
        collapsed_text = log_locator.inner_text() or ""
        self.assertNotIn(
            QUICK_SLEEP_START_MARKER, collapsed_text,
            "Das gekürzte Log zeigt entgegen der Ansicht den Anfang statt "
            "nur der letzten Zeilen")
        expand = card.locator("[data-nv-verify-expand]")
        self.assertEqual(1, expand.count(), "Der Ausklappknopf fehlt")
        self.assertEqual(
            "false", expand.get_attribute("aria-expanded"),
            "Das Log ist anfangs nicht gekürzt dargestellt")
        expand.click()
        self.wait_until(
            lambda: QUICK_SLEEP_START_MARKER in (
                log_locator.inner_text() or ""),
            timeout=20,
            message="Nach dem Ausklappen fehlt der Anfang des Prüflogs")
        self.assertEqual(
            "true", expand.get_attribute("aria-expanded"),
            "Der Ausklappknopf meldet nach dem Klick nicht den vollen Stand")
        stored = self.page.evaluate(
            "() => JSON.parse(localStorage.getItem('nv-notifications') || '[]')")
        started_toasts = [
            entry for entry in stored
            if "prüfung gestartet" in str(entry.get("text", "")).lower()
            or "verification started" in str(entry.get("text", "")).lower()
        ]
        self.assertEqual(
            [], started_toasts,
            "Das Routine-Toast 'Prüfung gestartet' wurde in der Glocke "
            "gespeichert: " + repr(stored))
        self.assert_clean_page()

    def test_vollpruefung_shows_failed_result_highlighted_in_output(self):
        """Vorbedingung: ``VERIFY_FULL`` endet mit reserviertem Exit 7.

        Aktion: Zuerst „Prüfen“ (Vergleichsstil des bestandenen Zustands),
        dann „Vollprüfung“ im „Weitere Aktionen“-Dropdown klicken.
        Erwartung: Das Ausgabe-Register ist aktiv; die Ergebniskarte
        meldet ``failed`` mit Exit-Code 7, klarer Fehlermeldung,
        sichtbaren Zeitstempeln und Fehlschlag-Log. Sie trägt die Klasse
        ``nv-verify-result-failed`` und ihr berechneter Rahmen/Hintergrund
        unterscheidet sich vom bestandenen Zustand.
        Fehlerfall: Der Fehlschlag erscheint als bestanden, ohne
        Hervorhebung oder nur im Agentenprotokoll verborgen.
        """
        self.post_language("de")
        self._write_verify_env(
            quick=f"echo {QUICK_PASS_MARKER}",
            full=f"echo {FULL_FAIL_MARKER}; exit {FAILED_EXIT_CODE}",
        )
        self.open_project()

        self._click_verify_action("quick")
        self._assert_output_active()
        self._wait_for_verify_state("passed")
        self._assert_terminal_card("passed", "quick", 0, QUICK_PASS_MARKER)
        passed_style = self._computed_card_style()
        self.assertIsNotNone(passed_style, "Die bestandene Karte fehlt")

        self._click_verify_action("full")
        self._assert_output_active()
        self._wait_for_verify_state("failed")
        self._assert_terminal_card(
            "failed", "full", FAILED_EXIT_CODE, FULL_FAIL_MARKER)

        failed_style = self._computed_card_style()
        self.assertIsNotNone(failed_style, "Die fehlgeschlagene Karte fehlt")
        style_keys = (
            "borderColor", "borderWidth", "borderStyle",
            "backgroundColor", "boxShadow")
        differs = any(
            passed_style.get(key) != failed_style.get(key)
            for key in style_keys)
        self.assertTrue(
            differs,
            "Die fehlgeschlagene Karte ist visuell nicht vom bestandenen "
            f"Zustand abgehoben: bestanden={passed_style!r} "
            f"fehlgeschlagen={failed_style!r}")
        self.assert_clean_page()

    def test_passed_verification_state_appears_as_live_bell_row(self):
        """Vorbedingung: abgeschlossener Prüflauf ``passed`` im
        Verify-Zustand des Projekts. Aktion: booten, Glocke aktualisieren und
        öffnen.

        Erwartung: Der bestandene Prüflauf erscheint als sichtbare
        Live-Glockenzeile mit Projektbezug, stabilem Live-Key und
        Schließen-Knopf; der Zähler entspricht ungelesenen gespeicherten
        Einträgen plus sichtbaren Live-Zeilen.
        Fehlerfall: Nur fehlgeschlagene Prüfungen oder gar keine
        Prüfungsergebnisse erscheinen in der Glocke.
        """
        self._write_verify_state("passed", "quick", 0, "verify-gh460-passed")
        self.boot()
        self._refresh_bell()
        panel = self._open_bell()
        self.wait_until(
            lambda: len(self._verify_bell_rows(
                self._bell_rows(), "passed")) >= 1,
            timeout=10,
            message="Der bestandene Prüflauf erschien nicht als Live-Zeile "
                    "in der Glocke: " + repr(self._bell_rows()))
        rows = self._bell_rows()
        verify_rows = self._verify_bell_rows(rows, "passed")
        self.assertEqual(
            1, len(verify_rows),
            "Der bestandene Prüflauf erscheint nicht genau einmal: "
            + repr(verify_rows))
        row = verify_rows[0]
        self.assertTrue(row["key"],
                        "Die Prüfungs-Live-Zeile hat keinen stabilen Key")
        self.assertTrue(row["hasDismiss"],
                        "Die Prüfungs-Live-Zeile bietet keinen "
                        "Schließen-Knopf")

        stored_unread = len([
            entry for entry in self.page.evaluate("() => NV.notifications()")
            if not entry.get("read")])
        live_count = len([item for item in rows if item["type"] == "live"])
        badge = self.page.locator("span[data-nv-bell-count]")
        self.assertEqual(1, badge.count(), "Der Glocken-Zähler fehlt")
        counter = (int(re.search(r"\d+", badge.inner_text()).group(0))
                   if badge.is_visible() else 0)
        self.assertEqual(
            stored_unread + live_count, counter,
            "Der Glocken-Zähler entspricht nicht ungelesenen gespeicherten "
            "Einträgen plus sichtbaren Live-Zeilen: "
            f"Zähler={counter}, gespeichert={stored_unread}, "
            f"live={live_count}")
        self.assert_clean_page()

    def test_failed_verification_state_is_prioritized_before_stored_info(self):
        """Vorbedingung: abgeschlossener Prüflauf ``failed`` im
        Verify-Zustand und ein gespeicherter gewöhnlicher Info-Eintrag.

        Aktion: booten, Glocke aktualisieren und öffnen.
        Erwartung: Die fehlgeschlagene Prüfung erscheint als Live-Zeile, die
        vor dem gewöhnlichen Info-Eintrag steht (wichtige Hinweise
        priorisiert), mit Key und Schließen-Knopf.
        Fehlerfall: Die fehlgeschlagene Prüfung fehlt oder steht hinter dem
        Info-Eintrag.
        """
        self._write_verify_state("failed", "full", FAILED_EXIT_CODE,
                                 "verify-gh460-failed")
        self.boot()
        entries = [{
            "id": "nv-gh460-info",
            "text": "GH-460 gewöhnlicher Hinweis",
            "kind": "info",
            "ts": 1764000000000,
            "read": False,
        }]
        self.page.evaluate(
            "(entries) => window.localStorage.setItem("
            "'nv-notifications', JSON.stringify(entries))", entries)
        self._refresh_bell()
        panel = self._open_bell()
        self.wait_until(
            lambda: len(self._verify_bell_rows(
                self._bell_rows(), "failed")) >= 1,
            timeout=10,
            message="Der fehlgeschlagene Prüflauf erschien nicht als "
                    "Live-Zeile in der Glocke: " + repr(self._bell_rows()))
        rows = self._bell_rows()
        verify_rows = self._verify_bell_rows(rows, "failed")
        self.assertEqual(
            1, len(verify_rows),
            "Der fehlgeschlagene Prüflauf erscheint nicht genau einmal: "
            + repr(verify_rows))
        verify_row = verify_rows[0]
        verify_index = rows.index(verify_row)
        info_indexes = [
            index for index, row in enumerate(rows)
            if row["type"] == "stored" and row["id"] == "nv-gh460-info"]
        self.assertEqual(
            1, len(info_indexes),
            "Der gespeicherte Info-Eintrag fehlt im Panel: " + repr(rows))
        self.assertLess(
            verify_index, info_indexes[0],
            "Die fehlgeschlagene Prüfung steht nicht vor dem gewöhnlichen "
            "Info-Eintrag: " + repr(rows))
        self.assertTrue(verify_row["key"],
                        "Die Prüfungs-Live-Zeile hat keinen stabilen Key")
        self.assertTrue(verify_row["hasDismiss"],
                        "Die Prüfungs-Live-Zeile bietet keinen "
                        "Schließen-Knopf")
        stored = self.page.evaluate(
            "() => JSON.parse(localStorage.getItem('nv-notifications') || '[]')")
        self.assertEqual(
            "info", stored[0].get("kind"),
            "Der gespeicherte kind-Wert blieb nicht erhalten: "
            + repr(stored))
        self.assert_clean_page()


if __name__ == "__main__":
    unittest.main()
