"""ON-4: API-Vertrag für Entwicklungsordner, erstes Projekt und Ticket-IDs.

Die Fälle laufen gegen ein echtes, isoliertes ``vibe-web`` auf einem freien
Port (``DashboardFixture``). Es werden ausschließlich temporäre Verzeichnisse
und Template-Vorlagen verwendet; persönliches VIBE/HOME bleibt unberührt.

Aufruf: python3 -m unittest tests.unit.test_onboarding_api -v
"""

import hashlib
import json
import re
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from tests.unit.test_web_routes import DashboardFixture


def checksums(directory):
    """SHA-256 aller Dateien unter ``directory``, relativ zum Ordner."""
    return {
        path.relative_to(directory).as_posix(): hashlib.sha256(path.read_bytes()).hexdigest()
        for path in sorted(Path(directory).rglob("*"))
        if path.is_file()
    }


class OnboardingApiFixture(DashboardFixture):
    """Isoliertes Dashboard mit Vorlagen und einem Projekt für Tickets."""

    @classmethod
    def setUpClass(cls):
        cls.start_server()
        templates = cls.toolchain / "templates"
        for typ in ("generic", "web"):
            folder = templates / typ
            (folder / ".vibe").mkdir(parents=True, exist_ok=True)
            (folder / ".vibe" / "project.env").write_text("TYPE=" + typ + "\n", encoding="utf-8")
            (folder / "AGENTS.md").write_text("# AGENTS\n", encoding="utf-8")
        (templates / "common").mkdir(parents=True, exist_ok=True)

        cls.dev_dir = cls.root / "entwicklung"
        cls.dev_dir.mkdir(parents=True, exist_ok=True)

        # Bestehendes Projekt für den Doppelname-Fall und die Ticket-Namen.
        cls.duplicate = cls.root / "dupe"
        (cls.duplicate / ".vibe").mkdir(parents=True, exist_ok=True)
        (cls.duplicate / ".vibe" / "project.env").write_text("TYPE=generic\n", encoding="utf-8")
        cls.ticket_project = cls.root / "ticketproj"
        (cls.ticket_project / ".vibe").mkdir(parents=True, exist_ok=True)
        (cls.ticket_project / ".vibe" / "project.env").write_text(
            "TYPE=generic\n", encoding="utf-8"
        )

    def setUp(self):
        """Setzt Roots, Ticketspeicher und den Projekt-Cache zurück."""
        super().setUp()
        (self.state / "vibe.json").unlink(missing_ok=True)
        (self.ticket_project / ".vibe" / "tickets.json").unlink(missing_ok=True)
        # Der ``scan``-Aufruf ist die öffentliche Aktion, die den
        # Projekt-Cache des Servers aktualisiert, bevor die API ihn liest.
        status, body, _ = self.post("/api/roots", {"action": "scan"})
        self.assertEqual(200, status, body)

    def get_json(self, path):
        status, body, _ = self.request("GET", path, token=self.token)
        self.assertEqual(200, status, body)
        return json.loads(body)

    def root_error(self, payload):
        """POST /api/roots mit Rückgabe von Status und vollständigem JSON."""
        status, body, _ = self.post("/api/roots", payload)
        return status, json.loads(body), body


class RootsInvalidPathTest(OnboardingApiFixture):
    """Stabile Fehlercodes und Begründungen bei unzulässigen Pfaden."""

    def assert_rejection(self, payload, code, reason_fragments):
        """Vorbedingung: leere Root-Konfiguration. Aktion: POST /api/roots.

        Erwartung: HTTP 400, ``ok:false``, ``error.code`` ist der stabile Code,
        ``error`` und ``message`` tragen dieselbe, begründende Meldung. Die
        Meldung nennt mindestens einen der erwarteten Grundbegriffe.
        """
        status, data, body = self.root_error(payload)
        self.assertEqual(400, status, body)
        self.assertFalse(data.get("ok"), body)
        self.assertEqual(code, data.get("error", {}).get("code"), body)
        message = str(data.get("message") or "")
        self.assertTrue(message.strip(), body)
        self.assertEqual(message, data["error"].get("message"), body)
        self.assertTrue(
            any(fragment.lower() in message.lower() for fragment in reason_fragments),
            "Meldung erklärt den Grund nicht: " + repr(message),
        )

    def test_add_without_path_is_rejected(self):
        """Vorbedingung: keine ``path``-Angabe. Aktion: ``action:"add"``.

        Erwartung: ``path_required``; die Meldung nennt den Pfad als fehlend.
        """
        self.assert_rejection({"action": "add"}, "path_required", ("pfad", "path"))

    def test_add_with_empty_path_is_rejected(self):
        """Vorbedingung: leerer ``path``. Aktion: ``action:"add"``.

        Erwartung: ``path_required``; die Meldung nennt den Pfad als fehlend.
        """
        self.assert_rejection({"action": "add", "path": "   "}, "path_required", ("pfad", "path"))

    def test_add_of_the_home_directory_is_rejected(self):
        """Vorbedingung: Pfad ist das temporäre HOME. Aktion: ``action:"add"``.

        Erwartung: ``path_too_broad``; die Meldung erklärt, dass der Pfad zu
        allgemein ist.
        """
        self.assert_rejection(
            {"action": "add", "path": str(self.home)},
            "path_too_broad",
            ("allgemein", "broad", "breit", "zu weit", "too wide"),
        )

    def test_add_of_root_directory_is_rejected(self):
        """Vorbedingung: Pfad ist ``/``. Aktion: ``action:"add"``.

        Erwartung: ``path_too_broad`` mit Begründung.
        """
        self.assert_rejection(
            {"action": "add", "path": "/"},
            "path_too_broad",
            ("allgemein", "broad", "breit", "zu weit", "too wide"),
        )

    def test_add_of_a_nonexistent_directory_is_rejected(self):
        """Vorbedingung: Pfad existiert nicht. Aktion: ``action:"add"``.

        Erwartung: ``path_not_found``; die Meldung enthält den angefragten
        Pfad, damit der Nutzer die Angabe korrigieren kann.
        """
        missing = str(self.root / "gibts-nicht")
        self.assert_rejection(
            {"action": "add", "path": missing},
            "path_not_found",
            (missing, "existiert", "not found"),
        )

    def test_removing_the_default_workspace_is_rejected(self):
        """Vorbedingung: Standardordner ist der temporäre Workspace.

        Aktion: ``action:"remove"`` mit dem Workspace-Pfad.
        Erwartung: ``workspace_not_removable``; die Meldung erklärt, dass der
        Standardordner nicht entfernt werden kann.
        """
        self.assert_rejection(
            {"action": "remove", "path": str(self.root)},
            "workspace_not_removable",
            ("standardordner", "workspace", "default", "entfernt", "remov"),
        )

    def test_adding_a_valid_development_folder_succeeds(self):
        """Vorbedingung: leere Root-Konfiguration, vorhandener Ordner.

        Aktion: ``action:"add"`` mit dem temporären Entwicklungsordner, danach
        GET ``/api/roots``.
        Erwartung: 200 ``ok:true``; der Ordner erscheint in der Root-Ansicht.
        """
        status, data, body = self.root_error({"action": "add", "path": str(self.dev_dir)})
        self.assertEqual(200, status, body)
        self.assertTrue(data.get("ok"), body)

        rows = self.get_json("/api/roots")
        self.assertIn(
            str(self.dev_dir),
            [row["path"] for row in rows],
            "Der hinzugefügte Entwicklungsordner fehlt in /api/roots: " + repr(rows),
        )

    def test_add_scan_remove_leaves_project_files_unchanged(self):
        """Vorbedingung: Entwicklungsordner mit mehreren Projektdateien.

        Aktion: ``add``, ``scan`` und ``remove`` über ``/api/roots``.
        Erwartung: SHA-256 und Dateinamen aller Dateien im Ordner sind
        anschließend unverändert; es wird nichts angelegt oder gelöscht.
        """
        project = self.dev_dir / "bestand"
        (project / ".vibe").mkdir(parents=True, exist_ok=True)
        (project / ".vibe" / "project.env").write_text("TYPE=generic\n", encoding="utf-8")
        (project / "wichtig.txt").write_text("unverändert\n", encoding="utf-8")
        (self.dev_dir / "notizen.md").write_text("# Notizen\n", encoding="utf-8")
        before = checksums(self.dev_dir)
        self.assertTrue(before, "Vorbedingung: keine Testdateien angelegt")

        for payload in (
            {"action": "add", "path": str(self.dev_dir)},
            {"action": "scan"},
            {"action": "remove", "path": str(self.dev_dir)},
        ):
            status, body, _ = self.post("/api/roots", payload)
            self.assertEqual(200, status, body)

        self.assertEqual(before, checksums(self.dev_dir))
        self.assertTrue((project / "wichtig.txt").is_file())
        self.assertEqual("unverändert\n", (project / "wichtig.txt").read_text(encoding="utf-8"))


class NewProjectErrorTest(OnboardingApiFixture):
    """POST /api/new meldet Fachfehler mit stabilen Codes."""

    def assert_rejection(self, payload, code):
        """Vorbedingung: Vorlagen ``generic``/``web`` sind installiert.

        Aktion: POST ``/api/new`` mit den gegebenen Feldern.
        Erwartung: HTTP 400, ``ok:false`` und ``error.code == code``; eine
        Meldung erklärt die Ablehnung.
        """
        status, body, _ = self.post("/api/new", payload)
        data = json.loads(body)
        self.assertEqual(400, status, body)
        self.assertFalse(data.get("ok"), body)
        self.assertEqual(code, data.get("error", {}).get("code"), body)
        self.assertTrue(str(data.get("message") or "").strip(), body)

    def test_types_endpoint_offers_at_least_one_type(self):
        """Vorbedingung: isolierte Vorlageninstallation. Aktion: GET /api/types.

        Erwartung: 200 mit mindestens einem Typ (``generic``), damit die
        Typprüfung von ``/api/new`` eine echte Grundlage hat.
        """
        types = self.get_json("/api/types")
        self.assertIsInstance(types, list, repr(types))
        self.assertIn("generic", types, repr(types))

    def test_duplicate_project_name_is_rejected(self):
        """Vorbedingung: Projekt ``dupe`` existiert. Aktion: POST /api/new
        mit ``name:"dupe"``.

        Erwartung: ``project_exists``; es wird kein zweites Projekt angelegt.
        """
        self.assert_rejection({"name": "dupe", "type": "generic"}, "project_exists")
        self.assertFalse((self.root / "dupe-2").exists())

    def test_name_with_uppercase_and_space_is_rejected(self):
        """Vorbedingung: keine gleichnamigen Projekte. Aktion: POST /api/new
        mit ``name:"Bad Name"``.

        Erwartung: ``name_invalid`` (nur a-z, 0-9, ``-``, ``_`` sind erlaubt).
        """
        self.assert_rejection({"name": "Bad Name", "type": "generic"}, "name_invalid")

    def test_name_starting_with_a_hyphen_is_rejected(self):
        """Vorbedingung: keine gleichnamigen Projekte. Aktion: POST /api/new
        mit ``name:"-x"``.

        Erwartung: ``name_invalid``; ein Name muss mit a-z oder 0-9 beginnen.
        """
        self.assert_rejection({"name": "-x", "type": "generic"}, "name_invalid")

    def test_missing_name_is_rejected(self):
        """Vorbedingung: kein ``name``-Feld. Aktion: POST /api/new.

        Erwartung: ``name_required``.
        """
        self.assert_rejection({"type": "generic"}, "name_required")

    def test_unknown_project_type_is_rejected(self):
        """Vorbedingung: Vorlagen installiert. Aktion: POST /api/new mit
        ``type:"unbekannt"``.

        Erwartung: ``type_unknown``; die Meldung nennt die bekannten Typen.
        """
        self.assert_rejection({"name": "neues-projekt", "type": "unbekannt"}, "type_unknown")


class ConcurrentTicketIdTest(OnboardingApiFixture):
    """Eindeutige, fortlaufende IDs bei gleichzeitiger Anlage."""

    def test_eight_parallel_adds_get_unique_contiguous_ids(self):
        """Vorbedingung: leerer Ticketspeicher von ``ticketproj``.

        Aktion: acht parallele POST ``/api/ticket`` mit ``action:"add"`` und
        ``type:"feature"`` über ``ThreadPoolExecutor``.
        Erwartung: alle Antworten 200 ``ok:true``; die vergebenen IDs sind
        eindeutig und genau ``AP1`` .. ``AP8``; der Speicher enthält acht
        Tickets mit diesen IDs.
        """

        def add(index):
            return self.post(
                "/api/ticket",
                {
                    "name": "ticketproj",
                    "action": "add",
                    "title": "Paket %d" % index,
                    "description": "Gleichzeitig angelegt",
                    "type": "feature",
                },
            )

        with ThreadPoolExecutor(max_workers=8) as pool:
            responses = list(pool.map(add, range(8)))

        for status, body, _headers in responses:
            self.assertEqual(200, status, body)
            data = json.loads(body)
            self.assertTrue(data.get("ok"), body)

        assigned = sorted(
            match.group(1)
            for _status, body, _headers in responses
            for match in [re.search(r"\b(AP\d+)\s+angelegt", body)]
            if match is not None
        )
        self.assertEqual(
            ["AP%d" % number for number in range(1, 9)],
            assigned,
            "Die parallelen Anlagen vergaben nicht AP1..AP8: " + repr(assigned),
        )

        store = self.ticket_project / ".vibe" / "tickets.json"
        tickets = json.loads(store.read_text(encoding="utf-8"))["tickets"]
        self.assertEqual(8, len(tickets))
        self.assertEqual(assigned, sorted(ticket["id"] for ticket in tickets))


if __name__ == "__main__":
    unittest.main()
