"""Ticket-Abhängigkeiten in der Oberfläche: Anzeige, Anlegen und Bearbeiten.

Aufruf: python3 -m unittest tests.browser.test_ticket_dependencies_ui -v

Die Anzeige- und Formular-Hooks (``data-nv-dependency``,
``data-nv-dependency-status``, ``data-nv-dependencies-empty``,
``data-nv-blocked-badge``, ``data-nv-dependencies``) sind der verbindliche
Vertrag zwischen API-Zeilen (``dependencies``/``blocked``) und Oberfläche.
"""

import unittest

from tests.browser.test_work_ui import AP22WorkBrowserTest

STAMP = "2026-01-01T00:00:00+00:00"


def dep_ticket(tid, title, state="open", dependencies=(), **extra):
    record = {
        "id": tid, "title": title, "type": "task", "state": state,
        "description": "", "github": None, "pr_url": "", "commit": "",
        "test": "", "blocked_reason": "", "waiting_note": "",
        "priority": "", "dependencies": list(dependencies),
        "created": STAMP, "updated": STAMP,
    }
    record.update(extra)
    return record


class TicketDependenciesBrowserTest(AP22WorkBrowserTest):
    """Karte, Detail und Formular zeigen und pflegen Abhängigkeiten."""

    # -------------------------------------------------------------- Fixture
    def setUp(self):
        super().setUp()
        # Deutsche Oberflächentexte („erledigt“/„offen“, „Abhängigkeits-
        # blockiert“, „Keine Abhängigkeiten“) sind Teil des Vertrags.
        self.post_language("de")
        self.write_store([
            dep_ticket("AP-1", "Offene Basis"),
            dep_ticket("AP-2", "Erledigte Basis", state="done",
                       commit="abcdef1", test="test_ap2_done"),
            dep_ticket("AP-3", "Abhängiges Paket",
                       dependencies=["AP-1", "AP-2"]),
            dep_ticket("AP-4", "Freies Paket"),
            dep_ticket("AP-5", "Nur erledigt abhängig",
                       dependencies=["AP-2"]),
        ])

    # -------------------------------------------------------------- Helfer
    def assert_dependency(self, scope, dep_id, status, title, word):
        element = scope.locator(f"[data-nv-dependency='{dep_id}']")
        self.assertEqual(
            1, element.count(),
            f"Abhängigkeit {dep_id} wird nicht genau einmal gelistet")
        element.first.wait_for(state="visible", timeout=10000)
        self.assertEqual(
            status, element.first.get_attribute("data-nv-dependency-status"),
            f"Status der Abhängigkeit {dep_id} fehlt oder ist falsch")
        text = element.first.inner_text()
        self.assertIn(dep_id, text)
        self.assertIn(title, text)
        self.assertIn(word, text.lower())

    def assert_blocked_badge(self, scope):
        badge = scope.locator("[data-nv-blocked-badge]")
        self.assertEqual(
            1, badge.count(), "Das Abhängigkeitsblockiert-Abzeichen fehlt")
        badge.first.wait_for(state="visible", timeout=10000)
        self.assertIn("Abhängigkeitsblockiert", badge.first.inner_text())

    def assert_no_blocked_badge(self, scope):
        self.assertEqual(
            0, scope.locator("[data-nv-blocked-badge]").count(),
            "Ein nicht blockiertes Ticket zeigt das Blockiert-Abzeichen")

    def assert_dependencies_empty(self, scope):
        empty = scope.locator("[data-nv-dependencies-empty]")
        self.assertEqual(
            1, empty.count(), "Die Leer-Anzeige für Abhängigkeiten fehlt")
        empty.first.wait_for(state="visible", timeout=10000)
        self.assertRegex(empty.first.inner_text(), r"(?i)keine abhängigkeiten")

    def open_detail(self, ticket_id):
        self.card(ticket_id).wait_for(state="visible", timeout=20000)
        self.card(ticket_id).click()
        detail = self.page.locator(
            f"[data-nv-ticket-detail='{ticket_id}']").first
        detail.wait_for(state="visible", timeout=20000)
        return detail

    def close_detail(self, detail):
        self.page.keyboard.press("Escape")
        detail.wait_for(state="hidden", timeout=10000)

    def dependency_checkbox(self, form, dep_id):
        box = form.locator(
            f"input[data-nv-dependency][value='{dep_id}']")
        self.assertEqual(
            1, box.count(), f"Die Auswahl für Abhängigkeit {dep_id} fehlt")
        self.assertEqual("checkbox", box.first.get_attribute("type"))
        return box.first

    # -------------------------------------------------------------- Fälle
    def test_card_and_detail_show_dependencies_status_and_blocked_badge(
            self):
        """Vorbedingung: AP-3 hängt von der offenen AP-1 und der
        erledigten AP-2 ab; AP-5 nur von AP-2; AP-4 von nichts.
        Aktion: Arbeitsfläche öffnen, Karten prüfen, AP-3 und AP-4 im
        Detail öffnen.
        Erwartung: Karte und Detail listen jede Abhängigkeit mit ID,
        Titel und Statuswort (offen/erledigt) am Element mit
        ``data-nv-dependency``/``data-nv-dependency-status``; AP-3 trägt
        in Karte und Detail das Abzeichen „Abhängigkeitsblockiert“,
        AP-4 und AP-5 nicht; AP-4 zeigt die Leer-Anzeige statt einer
        Liste."""
        self.open_work()

        card = self.card("AP-3")
        card.wait_for(state="visible", timeout=20000)
        self.assert_dependency(card, "AP-1", "open", "Offene Basis", "offen")
        self.assert_dependency(
            card, "AP-2", "done", "Erledigte Basis", "erledigt")
        self.assert_blocked_badge(card)

        card5 = self.card("AP-5")
        self.assert_dependency(
            card5, "AP-2", "done", "Erledigte Basis", "erledigt")
        self.assert_no_blocked_badge(card5)

        card4 = self.card("AP-4")
        self.assertEqual(
            0, card4.locator("[data-nv-dependency]").count(),
            "Ein Ticket ohne Abhängigkeiten listet Abhängigkeiten auf")
        self.assert_dependencies_empty(card4)
        self.assert_no_blocked_badge(card4)

        detail = self.open_detail("AP-3")
        self.assert_dependency(
            detail, "AP-1", "open", "Offene Basis", "offen")
        self.assert_dependency(
            detail, "AP-2", "done", "Erledigte Basis", "erledigt")
        self.assert_blocked_badge(detail)
        self.close_detail(detail)

        detail4 = self.open_detail("AP-4")
        self.assertEqual(
            0, detail4.locator("[data-nv-dependency]").count(),
            "Das Detail eines freien Tickets listet Abhängigkeiten auf")
        self.assert_dependencies_empty(detail4)
        self.assert_no_blocked_badge(detail4)
        self.assert_clean_page()

    def test_create_form_chooses_dependencies_and_persists_them(self):
        """Vorbedingung: AP-1 offen, AP-2 erledigt im Speicher.
        Aktion: „Neues Arbeitspaket“-Formular öffnen, AP-1 ankreuzen,
        Titel setzen, speichern, Arbeitsfläche neu laden.
        Erwartung: Das Formular bietet die Checkbox-Liste
        ``[data-nv-dependencies]`` ohne Vorauswahl; nach dem Speichern
        trägt das neue Ticket die gewählte Abhängigkeit im Speicher und
        zeigt sie nach dem Neuladen in Karte und Detail (offen, mit
        Blockiert-Abzeichen)."""
        self.open_work()
        before_ids = set(self.records())
        form = self.open_form("new-package")
        container = form.locator("[data-nv-dependencies]")
        self.assertEqual(1, container.count(),
                         "Die Abhängigkeits-Auswahl fehlt im Formular")
        container.first.wait_for(state="visible", timeout=10000)
        box1 = self.dependency_checkbox(form, "AP-1")
        box2 = self.dependency_checkbox(form, "AP-2")
        self.assertFalse(box1.is_checked(),
                         "Die Anlage wählt Abhängigkeiten voraus")
        self.assertFalse(box2.is_checked(),
                         "Die Anlage wählt Abhängigkeiten voraus")
        box1.check()
        self.assertTrue(box1.is_checked())
        self.fill_form(form, "Neues abhängiges Paket")
        self.save_form(form)

        self.wait_until(
            lambda: "Neues abhängiges Paket" in self.ticket_text(),
            timeout=20,
            message="Das neue Ticket wurde nicht gespeichert")
        created = [tid for tid in self.records() if tid not in before_ids]
        self.assertEqual(1, len(created), created)
        new_id = created[0]
        self.assertEqual(
            ["AP-1"], self.records()[new_id].get("dependencies"))

        self.open_work()
        card = self.card(new_id)
        card.wait_for(state="visible", timeout=20000)
        self.assert_dependency(card, "AP-1", "open", "Offene Basis", "offen")
        self.assert_blocked_badge(card)

        detail = self.open_detail(new_id)
        self.assert_dependency(
            detail, "AP-1", "open", "Offene Basis", "offen")
        self.assert_clean_page()

    def test_create_without_selection_stores_no_dependencies(self):
        """Vorbedingung: bestehende Tickets im Speicher.
        Aktion: Neues Arbeitspaket ohne angekreuzte Abhängigkeit
        speichern.
        Erwartung: Das neue Ticket wird mit leerer Abhängigkeitsliste
        gespeichert und seine Karte zeigt die Leer-Anzeige ohne
        Blockiert-Abzeichen."""
        self.open_work()
        before_ids = set(self.records())
        form = self.open_form("new-package")
        container = form.locator("[data-nv-dependencies]")
        self.assertEqual(1, container.count(),
                         "Die Abhängigkeits-Auswahl fehlt im Formular")
        self.fill_form(form, "Freies neues Paket")
        self.save_form(form)

        self.wait_until(
            lambda: "Freies neues Paket" in self.ticket_text(),
            timeout=20,
            message="Das neue Ticket wurde nicht gespeichert")
        created = [tid for tid in self.records() if tid not in before_ids]
        self.assertEqual(1, len(created), created)
        self.assertEqual(
            [], self.records()[created[0]].get("dependencies"))

        self.open_work()
        card = self.card(created[0])
        card.wait_for(state="visible", timeout=20000)
        self.assert_dependencies_empty(card)
        self.assert_no_blocked_badge(card)
        self.assert_clean_page()

    def test_edit_form_prefills_and_changes_dependencies(self):
        """Vorbedingung: AP-3 hängt von AP-1 und AP-2 ab.
        Aktion: AP-3 im Detail bearbeiten; AP-2 abwählen und AP-4
        anwählen, speichern und neu laden; danach alle Abhängigkeiten
        abwählen und speichern.
        Erwartung: Das Bearbeiten-Formular ist mit den aktuellen
        Abhängigkeiten vorbefüllt; Hinzufügen und Entfernen bleiben
        nach Speichern und Neuladen erhalten; die leere Auswahl zeigt
        die Leer-Anzeige ohne Blockiert-Abzeichen."""
        self.open_work()
        detail = self.open_detail("AP-3")
        detail.locator(
            "button[data-nv-action='ticket-edit']").first.click()
        form = self.page.locator("[data-nv-ticket-form]").first
        form.wait_for(state="visible", timeout=20000)
        container = form.locator("[data-nv-dependencies]")
        self.assertEqual(1, container.count(),
                         "Die Abhängigkeits-Auswahl fehlt im Formular")
        self.assertTrue(self.dependency_checkbox(form, "AP-1").is_checked(),
                        "Die bestehende Abhängigkeit AP-1 ist nicht "
                        "vorausgewählt")
        self.assertTrue(self.dependency_checkbox(form, "AP-2").is_checked(),
                        "Die bestehende Abhängigkeit AP-2 ist nicht "
                        "vorausgewählt")
        self.assertFalse(
            self.dependency_checkbox(form, "AP-4").is_checked())

        self.dependency_checkbox(form, "AP-2").uncheck()
        self.dependency_checkbox(form, "AP-4").check()
        self.save_form(form)
        self.wait_until(
            lambda: sorted(
                self.records()["AP-3"].get("dependencies") or [])
            == ["AP-1", "AP-4"],
            timeout=20,
            message="Die geänderten Abhängigkeiten wurden nicht "
                    "gespeichert: " + repr(self.records().get("AP-3")))
        self.assertEqual(
            ["AP-1", "AP-4"],
            sorted(self.records()["AP-3"]["dependencies"]))

        self.open_work()
        card = self.card("AP-3")
        card.wait_for(state="visible", timeout=20000)
        self.assert_dependency(card, "AP-4", "open", "Freies Paket", "offen")
        self.assertEqual(
            0, card.locator("[data-nv-dependency='AP-2']").count(),
            "Die entfernte Abhängigkeit AP-2 steht noch auf der Karte")
        self.assert_blocked_badge(card)

        detail = self.open_detail("AP-3")
        detail.locator(
            "button[data-nv-action='ticket-edit']").first.click()
        form = self.page.locator("[data-nv-ticket-form]").first
        form.wait_for(state="visible", timeout=20000)
        self.dependency_checkbox(form, "AP-1").uncheck()
        self.dependency_checkbox(form, "AP-4").uncheck()
        self.save_form(form)
        self.wait_until(
            lambda: self.records()["AP-3"].get("dependencies") == [],
            timeout=20,
            message="Die geleerten Abhängigkeiten wurden nicht gespeichert")

        self.open_work()
        card = self.card("AP-3")
        card.wait_for(state="visible", timeout=20000)
        self.assert_dependencies_empty(card)
        self.assert_no_blocked_badge(card)
        self.assert_clean_page()

    def test_bug_and_feedback_forms_hide_dependency_editor(self):
        """Vorbedingung: offenes Arbeitspaket AP-1 als mögliche
        Abhängigkeit, ein offener Bug (BUG-1) und ein offener
        Feedback-Eintrag (FB-1) im Speicher.
        Aktion: Bug- und Feedback-Anlage über die Kopfaktionen öffnen
        und jeweils abbrechen; danach BUG-1 und FB-1 im Detail über
        „Bearbeiten" öffnen und abbrechen.
        Erwartung: Weder Anlage noch Bearbeiten zeigen die
        Abhängigkeits-Auswahl ``[data-nv-dependencies]``. Bug- und
        Feedback-Einträge werden über ``/api/feedback`` gespeichert,
        das keine Abhängigkeiten entgegennimmt; eine dort angebotene
        Auswahl könnte nur still verworfen werden. Abhängigkeiten
        bleiben allein Arbeitspaketen vorbehalten."""
        self.write_store([
            dep_ticket("AP-1", "Offene Basis"),
            dep_ticket("BUG-1", "Fehler im Formular", type="bug",
                       description="Beim Speichern stürzt die Ansicht ab."),
            dep_ticket("FB-1", "Wunsch für die Oberfläche",
                       type="feedback",
                       description="Bitte größere Schaltflächen."),
        ])
        self.open_work()

        for action, label in (("new-bug", "Bug-Anlage"),
                              ("new-feedback", "Feedback-Anlage")):
            with self.subTest(form=label):
                form = self.open_form(action)
                shown = form.locator("[data-nv-dependencies]").count()
                form.locator(
                    "[data-nv-action='ticket-cancel']").first.click()
                self.assert_form_closed()
                self.assertEqual(
                    0, shown,
                    "Die " + label + " zeigt einen Abhängigkeits-Editor")

        for ticket_id, label in (("BUG-1", "Bug-Bearbeitung"),
                                 ("FB-1", "Feedback-Bearbeitung")):
            with self.subTest(form=label):
                detail = self.open_detail(ticket_id)
                detail.locator(
                    "button[data-nv-action='ticket-edit']").first.click()
                form = self.page.locator("[data-nv-ticket-form]").first
                form.wait_for(state="visible", timeout=20000)
                shown = form.locator("[data-nv-dependencies]").count()
                form.locator(
                    "[data-nv-action='ticket-cancel']").first.click()
                self.assert_form_closed()
                self.assertEqual(
                    0, shown,
                    "Die " + label + " zeigt einen Abhängigkeits-Editor")
        self.assert_clean_page()

    def test_copying_done_ticket_prefills_and_keeps_dependencies(self):
        """Vorbedingung: AP-6 ist erledigt und hängt von der offenen
        AP-1 und der erledigten AP-2 ab; AP-4 ist ein freies Paket.
        Aktion: AP-6 einblenden, „ticket-copy" klicken, die
        Vorauswahl im Kopier-Formular prüfen, speichern und Speicher
        sowie Karte prüfen.
        Erwartung: Das Kopier-Formular wählt AP-1 und AP-2 voraus
        (AP-4 nicht); die gespeicherte Kopie trägt dieselben
        Abhängigkeits-IDs wie das Original, das unverändert bleibt."""
        self.write_store([
            dep_ticket("AP-1", "Offene Basis"),
            dep_ticket("AP-2", "Erledigte Basis", state="done",
                       commit="abcdef1", test="test_ap2_done"),
            dep_ticket("AP-4", "Freies Paket"),
            dep_ticket("AP-6", "Erledigtes abhängiges Paket",
                       state="done", dependencies=["AP-1", "AP-2"],
                       description="Wird als Vorlage kopiert.",
                       commit="bcdef12", test="test_ap6_done"),
        ])
        before_ids = set(self.records())
        self.open_work()
        toggle = self.page.locator("[data-nv-work-hide-done]")
        if toggle.count():
            toggle.first.click()
        card = self.card("AP-6")
        card.wait_for(state="visible", timeout=20000)
        copy = card.locator("button[data-nv-action='ticket-copy']")
        self.assertEqual(1, copy.count(),
                         "Die erledigte Karte bietet keine Kopie an")
        copy.first.click()

        form = self.page.locator("[data-nv-ticket-form]").first
        form.wait_for(state="visible", timeout=20000)
        self.assertTrue(
            self.dependency_checkbox(form, "AP-1").is_checked(),
            "Die Abhängigkeit AP-1 des Originals ist in der Kopie "
            "nicht vorausgewählt")
        self.assertTrue(
            self.dependency_checkbox(form, "AP-2").is_checked(),
            "Die Abhängigkeit AP-2 des Originals ist in der Kopie "
            "nicht vorausgewählt")
        self.assertFalse(self.dependency_checkbox(form, "AP-4").is_checked(),
                         "Die Kopie wählt ein freies Paket voraus")
        self.save_form(form)

        def copied():
            rows = [record for tid, record in self.records().items()
                    if tid not in before_ids]
            return rows[0] if len(rows) == 1 else None

        self.wait_until(
            lambda: copied() is not None
            and sorted(copied().get("dependencies") or [])
            == ["AP-1", "AP-2"],
            timeout=20,
            message="Die Kopie trägt die Abhängigkeiten des Originals "
                    "nicht: " + repr(copied()))
        self.assertEqual(
            ["AP-1", "AP-2"],
            sorted(copied().get("dependencies") or []))
        self.assertEqual("done", self.records()["AP-6"]["state"])
        self.assertEqual(
            ["AP-1", "AP-2"],
            sorted(self.records()["AP-6"].get("dependencies") or []),
            "Das Original wurde durch das Kopieren verändert")
        self.assert_clean_page()


if __name__ == "__main__":
    unittest.main()
