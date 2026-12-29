"""ON-4: API-Vertrag für Entwicklungsordner, erstes Projekt und Ticket-IDs.

Die Fälle laufen gegen ein echtes, isoliertes ``vibe-web`` auf einem freien
Port (``DashboardFixture``). Es werden ausschließlich temporäre Verzeichnisse
und Template-Vorlagen verwendet; persönliches VIBE/HOME bleibt unberührt.

Aufruf: python3 -m unittest tests.unit.test_onboarding_api -v
"""

import hashlib
import json
import os
import re
import shutil
import unittest
import urllib.parse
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


def config_document(state):
    """<state>/vibe.json als Wörterbuch; eine fehlende Datei gilt als leer."""
    path = Path(state) / "vibe.json"
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}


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

    def test_too_broad_message_states_the_rule_and_a_valid_example(self):
        """Vorbedingung: Pfad ist das temporäre HOME (zu breit).
        Aktion: ``action:"add"``.

        Erwartung: ``path_too_broad`` unverändert als Code, aber die
        Meldung erklärt die Regel — ein Entwicklungsordner enthält die
        Projektordner als Unterordner, Systemordner und das
        Benutzerverzeichnis selbst sind zu breit — und nennt ein Beispiel
        für einen gültigen Pfad. Fehlerfall: nur „zu allgemein“ ohne Regel
        und Beispiel, wie vom PO gemeldet.
        """
        status, data, body = self.root_error(
            {"action": "add", "path": str(self.home)})
        self.assertEqual(400, status, body)
        self.assertEqual("path_too_broad", data.get("error", {}).get("code"), body)
        message = str(data.get("message") or "")
        lowered = message.lower()
        self.assertIn(str(self.home), message, body)
        self.assertTrue(
            any(word in lowered for word in ("enthält", "enthaelt", "beinhaltet")),
            "Die Meldung nennt die Regel nicht: " + repr(message))
        self.assertTrue(
            any(word in lowered for word in ("projektordner", "unterordner")),
            "Die Meldung nennt Projektordner/Unterordner nicht: " + repr(message))
        self.assertIn(
            "systemordner", lowered,
            "Die Meldung nennt Systemordner nicht: " + repr(message))
        self.assertTrue(
            any(word in lowered for word in (
                "benutzerverzeichnis", "home-verzeichnis", "homeverzeichnis")),
            "Die Meldung nennt das Benutzerverzeichnis nicht: " + repr(message))
        self.assertTrue(
            any(marker in lowered for marker in (
                "z. b.", "z.b.", "beispiel", "~/", "/home/user", "/users/",
                "c:\\users")),
            "Die Meldung nennt kein Beispiel für einen gültigen Pfad: "
            + repr(message))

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


class RootsDiscoveryApiTest(OnboardingApiFixture):
    """Ein Entwicklungsordner, der selbst ein Projekt ist, wird als
    Projekt geführt, gezählt und in der Erfolgsmeldung genannt."""

    def make_repo(self, folder, marker=".git"):
        """Folder als Repository anlegen (``.git``-Ordner oder ``.vibe``)."""
        folder.mkdir(parents=True)
        if marker == ".vibe":
            (folder / ".vibe").mkdir()
            (folder / ".vibe" / "project.env").write_text(
                "TYPE=generic\n", encoding="utf-8")
        else:
            (folder / ".git").mkdir()
        self.addCleanup(shutil.rmtree, folder, ignore_errors=True)
        return folder

    def root_row(self, path):
        rows = self.get_json("/api/roots")
        matches = [row for row in rows if row.get("path") == str(path)]
        self.assertEqual(1, len(matches), repr(rows))
        return matches[0]

    def project_names(self):
        rows = self.get_json("/api/projects")
        return [str(row.get("name") or "") for row in rows if isinstance(row, dict)]

    def test_adding_a_root_that_is_itself_a_repository_lists_it(self):
        """Vorbedingung: Ordner mit ``.git`` (geklonter Checkout).
        Aktion: ``action:"add"`` mit genau diesem Ordner.

        Erwartung: die Erfolgsmeldung nennt den Ordner als 1 gefundenes
        Projekt, ``GET /api/roots`` zählt ihn unter diesem Root und
        ``GET /api/projects`` führt ihn. Fehlerfall: „0 Projekt(e)“, obwohl
        der gewählte Ordner selbst ein Repository ist.
        """
        repo = self.make_repo(self.root / "eigenrepo-api")

        status, data, body = self.root_error({"action": "add", "path": str(repo)})
        self.assertEqual(200, status, body)
        self.assertTrue(data.get("ok"), body)
        message = str(data.get("message") or "")
        self.assertIn("1 Projekt(e) in " + str(repo) + ": ", message, body)
        self.assertIn("eigenrepo-api", message, body)

        self.assertEqual(["eigenrepo-api"], self.root_row(repo).get("projects"))
        self.assertEqual(1, self.project_names().count("eigenrepo-api"))

    def test_a_plain_parent_root_lists_only_its_child_projects(self):
        """Vorbedingung: Elternordner (kein Repository) mit zwei
        Kind-Projekten. Aktion: ``action:"add"`` mit dem Elternordner.

        Erwartung: Erfolgsmeldung und ``GET /api/roots`` nennen genau die
        beiden Kinder; der Elternordner selbst ist kein Projekt und wird
        nicht mitgezählt.
        """
        parent = self.root / "eltern-api"
        parent.mkdir(parents=True)
        self.addCleanup(shutil.rmtree, parent, ignore_errors=True)
        self.make_repo(parent / "kindalpha")
        self.make_repo(parent / "kindbeta", marker=".vibe")

        status, data, body = self.root_error({"action": "add", "path": str(parent)})
        self.assertEqual(200, status, body)
        self.assertTrue(data.get("ok"), body)
        message = str(data.get("message") or "")
        self.assertIn("2 Projekt(e) in " + str(parent) + ": ", message, body)
        self.assertEqual(
            ["kindalpha", "kindbeta"], sorted(self.root_row(parent).get("projects")))

    def test_parent_and_child_roots_do_not_double_count_the_child(self):
        """Vorbedingung: Kind-Repository unter einem Elternordner.
        Aktion: Eltern- und Kindordner beide als Roots hinzufügen.

        Erwartung: das Kind erscheint in der Projektliste genau einmal
        (Dedup nach Realpfad), auch wenn beide Roots es finden können.
        """
        parent = self.root / "dedup-eltern-api"
        parent.mkdir(parents=True)
        self.addCleanup(shutil.rmtree, parent, ignore_errors=True)
        child = self.make_repo(parent / "dedup-kind")

        for path in (parent, child):
            status, data, body = self.root_error(
                {"action": "add", "path": str(path)})
            self.assertEqual(200, status, body)

        self.assertEqual(1, self.project_names().count("dedup-kind"))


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


class InitProjectTypeTest(OnboardingApiFixture):
    """POST /api/init: Typvalidierung und Persistenz des Projekttyps.

    Die Fixture installiert nur die Vorlagen ``generic`` und ``web``.
    ``/api/init`` validiert wie ``/api/new``, erlaubt aber zusätzlich den
    aktuell gespeicherten Typ, damit Bestandsprojekte mit einem
    Typ ohne Vorlage (Legacy) vorbereitet werden können.
    """

    def stored_type(self):
        """TYPE aus ``proj/.vibe/project.env`` (mit oder ohne Anführungszeichen)."""
        text = (self.project / ".vibe" / "project.env").read_text(encoding="utf-8")
        match = re.search(r'^\s*TYPE="?([^"\n\r]+)"?\s*$', text, re.MULTILINE)
        self.assertIsNotNone(match, "Keine TYPE-Zeile in: " + repr(text))
        return match.group(1).strip()

    def write_project_env(self, typ, extra=""):
        (self.project / ".vibe" / "project.env").write_text(
            "TYPE=%s\n%s" % (typ, extra), encoding="utf-8"
        )

    def test_init_persists_a_known_type_change(self):
        """Vorbedingung: ``proj`` mit TYPE=generic und einem eigenen
        Schlüssel. Aktion: POST /api/init mit ``type:"web"``.
        Erwartung: 200 ``ok:true``; TYPE ist danach ``web`` und der
        übrige Schlüssel bleibt erhalten.
        """
        self.write_project_env("generic", 'VERIFY_QUICK="eigen"\n')
        status, body, _ = self.post("/api/init", {"name": "proj", "type": "web"})
        data = json.loads(body)
        self.assertEqual(200, status, body)
        self.assertTrue(data.get("ok"), body)
        self.assertEqual("web", self.stored_type(), body)
        env_text = (self.project / ".vibe" / "project.env").read_text(encoding="utf-8")
        self.assertIn('VERIFY_QUICK="eigen"', env_text, body)

    def test_init_rejects_a_type_without_template_that_differs_from_the_stored_type(self):
        """Vorbedingung: ``proj`` mit TYPE=generic; Vorlagen nur
        ``generic``/``web``. Aktion: POST /api/init mit ``type:"python"``
        (ein früher hartkodierter Settings-Typ ohne Vorlage).
        Erwartung: HTTP 400, ``type_unknown`` wie bei /api/new, die
        Meldung nennt den geforderten und die bekannten Typen; TYPE
        bleibt ``generic`` (keine stille Umwandlung).
        """
        self.write_project_env("generic")
        status, body, _ = self.post("/api/init", {"name": "proj", "type": "python"})
        data = json.loads(body)
        self.assertEqual(400, status, body)
        self.assertFalse(data.get("ok"), body)
        self.assertEqual("type_unknown", data.get("error", {}).get("code"), body)
        message = str(data.get("message") or "")
        self.assertIn("python", message, body)
        self.assertIn("generic", message, body)
        self.assertIn("web", message, body)
        self.assertEqual("generic", self.stored_type(), body)

    def test_init_allows_the_stored_type_even_without_a_template(self):
        """Vorbedingung: ``proj`` mit TYPE=legacytyp (keine Vorlage).
        Aktion: POST /api/init mit genau diesem Typ.
        Erwartung: 200 ``ok:true``; TYPE bleibt unverändert und es wird
        keine Vorlage eines anderen Typs kopiert.
        """
        self.write_project_env("legacytyp")
        (self.project / "AGENTS.md").unlink(missing_ok=True)
        status, body, _ = self.post("/api/init", {"name": "proj", "type": "legacytyp"})
        data = json.loads(body)
        self.assertEqual(200, status, body)
        self.assertTrue(data.get("ok"), body)
        self.assertEqual("legacytyp", self.stored_type(), body)
        self.assertFalse((self.project / "AGENTS.md").exists(), body)

    def test_init_without_a_type_keeps_the_stored_legacy_type(self):
        """Vorbedingung: ``proj`` mit TYPE=legacytyp (keine Vorlage).
        Aktion: POST /api/init ohne ``type``-Feld.
        Erwartung: 200 ``ok:true``; TYPE bleibt unverändert und es wird
        keine Vorlage eines anderen Typs kopiert.
        """
        self.write_project_env("legacytyp")
        (self.project / "AGENTS.md").unlink(missing_ok=True)
        status, body, _ = self.post("/api/init", {"name": "proj"})
        data = json.loads(body)
        self.assertEqual(200, status, body)
        self.assertTrue(data.get("ok"), body)
        self.assertEqual("legacytyp", self.stored_type(), body)
        self.assertFalse((self.project / "AGENTS.md").exists(), body)


class NewProjectFolderTest(OnboardingApiFixture):
    """POST /api/new legt das Projekt im gewählten Entwicklungsordner an.

    Ohne (brauchbare) ``folder``-Angabe gilt überall der effektive
    Standardordner (``fixed:true`` in GET /api/roots) — auch dann, wenn
    zuletzt ein anderer Entwicklungsordner hinzugefügt wurde.
    """

    def add_dev_root(self):
        """Den temporären Entwicklungsordner als zusätzlichen Root eintragen."""
        status, data, body = self.root_error({"action": "add", "path": str(self.dev_dir)})
        self.assertEqual(200, status, body)
        self.assertTrue(data.get("ok"), body)

    def assert_folder_rejection(self, payload, code, reason_fragments):
        """Vorbedingung: Vorlagen ``generic`` sind installiert.

        Aktion: POST ``/api/new`` mit den gegebenen Feldern.
        Erwartung: HTTP 400, ``ok:false`` und ``error.code == code``; die
        Meldung nennt mindestens einen der erwarteten Grundbegriffe.
        """
        status, body, _ = self.post("/api/new", payload)
        data = json.loads(body)
        self.assertEqual(400, status, body)
        self.assertFalse(data.get("ok"), body)
        self.assertEqual(code, data.get("error", {}).get("code"), body)
        message = str(data.get("message") or "")
        self.assertTrue(message.strip(), body)
        self.assertTrue(
            any(fragment.lower() in message.lower() for fragment in reason_fragments),
            "Meldung erklärt den Grund nicht: " + repr(message),
        )

    def create_project(self, payload):
        """POST /api/new ausführen; Rückgabe von Status, JSON und Rohtext."""
        status, body, _ = self.post("/api/new", payload)
        return status, json.loads(body), body

    def test_project_lands_in_the_selected_development_folder(self):
        """Vorbedingung: Standard ist der Workspace, ein zweiter
        Entwicklungsordner ist eingetragen.

        Aktion: POST ``/api/new`` mit ``folder`` gleich dem zweiten Ordner.
        Erwartung: 200 ``ok:true``; das Projekt entsteht im gewählten
        Ordner und nicht im Standardordner.
        """
        self.add_dev_root()
        name = "gewaehlter-ordner"
        self.assertFalse((self.dev_dir / name).exists())
        self.assertFalse((self.root / name).exists())

        status, data, body = self.create_project(
            {"name": name, "type": "generic", "folder": str(self.dev_dir)}
        )

        self.assertEqual(200, status, body)
        self.assertTrue(data.get("ok"), body)
        self.assertTrue(
            (self.dev_dir / name / ".vibe" / "project.env").is_file(),
            "Projekt fehlt im gewählten Entwicklungsordner: " + body,
        )
        self.assertFalse(
            (self.root / name).exists(), "Projekt landete im Standardordner"
        )

    def test_folder_with_tilde_is_expanded_against_the_roots(self):
        """Vorbedingung: ein Entwicklungsordner unter dem temporären HOME
        ist eingetragen.

        Aktion: POST ``/api/new`` mit ``folder:"~/<ordner>"``.
        Erwartung: 200 ``ok:true``; ``~`` wird zum HOME des Servers
        expandiert, das Projekt entsteht in diesem Ordner.
        """
        tilde_dir = self.home / "tilde-ordner"
        tilde_dir.mkdir(parents=True, exist_ok=True)
        status, data, body = self.root_error({"action": "add", "path": str(tilde_dir)})
        self.assertEqual(200, status, body)
        self.assertTrue(data.get("ok"), body)

        name = "tilde-projekt"
        status, data, body = self.create_project(
            {"name": name, "type": "generic", "folder": "~/tilde-ordner"}
        )

        self.assertEqual(200, status, body)
        self.assertTrue(data.get("ok"), body)
        self.assertTrue(
            (tilde_dir / name).is_dir(),
            "Projekt fehlt im mit ~ angegebenen Entwicklungsordner: " + body,
        )

    def test_without_a_usable_folder_the_project_lands_in_the_default_folder(self):
        """Vorbedingung: Standard ist der Workspace, ein zweiter
        Entwicklungsordner ist danach hinzugefügt worden.

        Aktion: POST ``/api/new`` je einmal ohne ``folder``, mit leerem,
        nur aus Leerzeichen bestehendem und mit nicht zeichenbasiertem
        ``folder``.
        Erwartung: je 200 ``ok:true``; das Projekt entsteht immer im
        effektiven Standardordner, nie im zuletzt hinzugefügten.
        """
        self.add_dev_root()
        variants = (
            ("ohne-folder", {}),
            ("leerer-ordner", {"folder": ""}),
            ("blank-ordner", {"folder": "   "}),
            ("zahlen-ordner", {"folder": 123}),
            ("listen-ordner", {"folder": [str(self.dev_dir)]}),
        )
        for label, extra in variants:
            with self.subTest(folder=label):
                name = "standard-" + label
                payload = {"name": name, "type": "generic"}
                payload.update(extra)
                status, data, body = self.create_project(payload)
                self.assertEqual(200, status, body)
                self.assertTrue(data.get("ok"), body)
                self.assertTrue(
                    (self.root / name).is_dir(),
                    "Projekt fehlt im Standardordner: " + body,
                )
                self.assertFalse(
                    (self.dev_dir / name).exists(),
                    "Projekt landete im zuletzt hinzugefügten Ordner",
                )

    def test_nonexistent_folder_is_rejected_and_creates_nothing(self):
        """Vorbedingung: der angegebene Ordner existiert nicht.

        Aktion: POST ``/api/new`` mit diesem ``folder``.
        Erwartung: ``path_not_found``; weder im Standardordner noch am
        angegebenen Ort (der nicht angelegt wird) entsteht ein Projekt.
        """
        missing = self.root / "gibts-nicht-ordner"
        self.assertFalse(missing.exists())
        self.assert_folder_rejection(
            {"name": "wunsch-ordner", "type": "generic", "folder": str(missing)},
            "path_not_found",
            (str(missing), "existiert", "not found"),
        )
        self.assertFalse(missing.exists(), "Der fehlende Ordner wurde angelegt")
        self.assertFalse((self.root / "wunsch-ordner").exists())

    def test_existing_folder_that_is_not_a_root_is_rejected_and_creates_nothing(self):
        """Vorbedingung: der angegebene Ordner existiert, ist aber kein
        eingetragener Entwicklungsordner.

        Aktion: POST ``/api/new`` mit diesem ``folder``.
        Erwartung: ``folder_not_root``; es entsteht weder im angegebenen
        Ordner noch im Standardordner ein Projekt.
        """
        not_root = self.root / "kein-entwicklung-ordner"
        not_root.mkdir(parents=True, exist_ok=True)
        self.assert_folder_rejection(
            {"name": "falscher-ordner", "type": "generic", "folder": str(not_root)},
            "folder_not_root",
            ("entwicklungsordner", "development folder", "root", "folder", "ordner"),
        )
        self.assertFalse((not_root / "falscher-ordner").exists())
        self.assertFalse((self.root / "falscher-ordner").exists())

    def test_folder_pointing_to_a_file_is_rejected_and_creates_nothing(self):
        """Vorbedingung: der angegebene ``folder`` existiert als Datei
        (kein Verzeichnis) mit bekanntem Inhalt.

        Aktion: POST ``/api/new`` mit diesem ``folder``.
        Erwartung: HTTP 400, ``ok:false``, ``error.code`` ist
        ``path_not_directory``; die Meldung ist nicht leer und nennt Pfad
        und Grund; ``params.path`` trägt den angegebenen Pfad. Die Datei
        bleibt unverändert; es wird weder ein Ordner noch ein Projekt
        angelegt.
        """
        file_path = self.root / "kein-ordner.txt"
        file_path.write_text("kein ordner\n", encoding="utf-8")

        status, data, body = self.create_project(
            {"name": "datei-ordner", "type": "generic", "folder": str(file_path)}
        )

        self.assertEqual(400, status, body)
        self.assertFalse(data.get("ok"), body)
        self.assertEqual(
            "path_not_directory", data.get("error", {}).get("code"), body
        )
        message = str(data.get("message") or "")
        self.assertTrue(message.strip(), body)
        self.assertTrue(
            str(file_path) in message or "kein ordner" in message.lower(),
            "Meldung nennt Pfad oder Grund nicht: " + repr(message),
        )
        self.assertEqual(str(file_path), data.get("params", {}).get("path"), body)
        self.assertTrue(file_path.is_file())
        self.assertEqual("kein ordner\n", file_path.read_text(encoding="utf-8"))
        self.assertFalse((self.root / "datei-ordner").exists())

    def test_duplicate_name_is_checked_in_the_selected_folder_only(self):
        """Vorbedingung: ein zweiter Entwicklungsordner ist eingetragen.

        Aktion: (a) POST ``/api/new`` mit einem Namen, der im gewählten
        Ordner schon existiert; (b) POST mit einem Namen, der nur im
        Standardordner existiert, aber ``folder`` auf den zweiten Ordner.
        Erwartung: (a) ``project_exists``; (b) 200 und das Projekt entsteht
        im gewählten Ordner — der Exists-Check gilt nur dort.
        """
        self.add_dev_root()
        (self.dev_dir / "belegt").mkdir(parents=True, exist_ok=True)
        self.assert_folder_rejection(
            {"name": "belegt", "type": "generic", "folder": str(self.dev_dir)},
            "project_exists",
            ("existiert", "exists", "schon"),
        )

        (self.root / "nur-standard").mkdir(parents=True, exist_ok=True)
        status, data, body = self.create_project(
            {"name": "nur-standard", "type": "generic", "folder": str(self.dev_dir)}
        )
        self.assertEqual(200, status, body)
        self.assertTrue(data.get("ok"), body)
        self.assertTrue(
            (self.dev_dir / "nur-standard").is_dir(),
            "Projekt fehlt im gewählten Entwicklungsordner: " + body,
        )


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


class DefaultWorkspacePromotionTest(OnboardingApiFixture):
    """Der Standardordner darf weichen, wenn ein anderer Root ihn übernimmt."""

    def promote(self):
        """Entwicklungsordner hinzufügen und den bisherigen Standard entfernen."""
        status, data, body = self.root_error({"action": "add", "path": str(self.dev_dir)})
        self.assertEqual(200, status, body)
        self.assertTrue(data.get("ok"), body)
        status, data, body = self.root_error({"action": "remove", "path": str(self.root)})
        self.assertEqual(200, status, body)
        self.assertTrue(data.get("ok"), body)

    def test_removing_default_with_another_root_promotes_it_and_keeps_files(self):
        """Vorbedingung: Standardordner ist der Workspace; ein zweiter
        Entwicklungsordner enthält eigene Dateien.

        Aktion: ``add`` des zweiten Ordners, ``remove`` des Workspace-Pfads,
        danach GET ``/api/roots``.

        Erwartung: 200 ``ok:true``; der zweite Ordner steht an erster Stelle
        mit ``fixed:true``, der alte Standard fehlt in der Antwort.
        ``vibe.json`` trägt ``workspace`` mit dem neuen Standard. Die SHA-256
        aller Dateien in beiden Ordnern bleiben unverändert — auf der Platte
        wird nichts gelöscht.
        """
        alt = self.root / "promotion-alt"
        alt.mkdir(exist_ok=True)
        (alt / "datei.txt").write_text("alter stand\n", encoding="utf-8")
        neu = self.dev_dir / "promotion-neu"
        neu.mkdir(parents=True, exist_ok=True)
        (neu / "datei.txt").write_text("neuer stand\n", encoding="utf-8")
        before = (checksums(alt), checksums(neu))

        self.promote()

        rows = self.get_json("/api/roots")
        self.assertTrue(rows, "GET /api/roots lieferte keine Zeilen: " + repr(rows))
        paths = [os.path.realpath(row["path"]) for row in rows]
        self.assertEqual(os.path.realpath(str(self.dev_dir)), paths[0], rows)
        self.assertTrue(rows[0]["fixed"], rows)
        self.assertNotIn(os.path.realpath(str(self.root)), paths, rows)
        config = config_document(self.state)
        self.assertEqual(
            os.path.realpath(str(self.dev_dir)),
            os.path.realpath(str(config.get("workspace"))),
            "vibe.json nennt nicht den neuen Standard: " + repr(config),
        )
        self.assertEqual(before, (checksums(alt), checksums(neu)))

    def test_removing_non_default_root_keeps_standard_and_workspace_key(self):
        """Vorbedingung: ``vibe.json`` setzt den Workspace als Standard und
        führt den Entwicklungsordner als zusätzlichen Root.

        Aktion: ``remove`` des zusätzlichen (nicht fixierten) Ordners, danach
        GET ``/api/roots``.

        Erwartung: 200 ``ok:true``; der Standard bleibt der einzige Root mit
        ``fixed:true``, und der vorhandene ``workspace``-Key bleibt in
        ``vibe.json`` erhalten. Die Dateien in beiden Ordnern sind unverändert.
        """
        (self.state / "vibe.json").write_text(
            json.dumps({"workspace": str(self.root), "roots": [str(self.dev_dir)]}),
            encoding="utf-8",
        )
        alt = self.root / "standard-inhalt"
        alt.mkdir(exist_ok=True)
        (alt / "datei.txt").write_text("standard\n", encoding="utf-8")
        neu = self.dev_dir / "zusatz-inhalt"
        neu.mkdir(parents=True, exist_ok=True)
        (neu / "datei.txt").write_text("zusatz\n", encoding="utf-8")
        before = (checksums(alt), checksums(neu))

        status, data, body = self.root_error({"action": "remove", "path": str(self.dev_dir)})
        self.assertEqual(200, status, body)
        self.assertTrue(data.get("ok"), body)

        rows = self.get_json("/api/roots")
        self.assertEqual(
            [os.path.realpath(str(self.root))],
            [os.path.realpath(row["path"]) for row in rows],
            rows,
        )
        self.assertTrue(rows[0]["fixed"], rows)
        config = config_document(self.state)
        self.assertEqual(
            os.path.realpath(str(self.root)),
            os.path.realpath(str(config.get("workspace"))),
            "Der gesetzte workspace-Key ging verloren: " + repr(config),
        )
        self.assertEqual(before, (checksums(alt), checksums(neu)))

    def rows_by_realpath(self, rows):
        """Roots-Zeilen als Wörterbuch vom realpath zu ``path``."""
        return {os.path.realpath(row["path"]): row for row in rows}

    def assert_exactly_this_preferred(self, rows, expected):
        """Genau eine Zeile ist ``preferred`` und es ist ``expected``."""
        preferred = [
            os.path.realpath(row["path"]) for row in rows if row.get("preferred")
        ]
        self.assertEqual([os.path.realpath(str(expected))], preferred, rows)

    def test_roots_rows_mark_only_the_effective_default_as_fixed(self):
        """Vorbedingung: Workspace als Standard, ein zusätzlicher Root.

        Aktion: ``add`` des Entwicklungsordners, danach GET ``/api/roots``.

        Erwartung: Die Antwort ist ein Array aus ``path``/``fixed``/
        ``projects``/``vibe_workspace``/``preferred``; ``fixed:true`` gilt
        genau für den effektiven Standard, der zusätzliche Root ist
        ``fixed:false`` und hat eine Projektliste. Die beiden neuen
        Kennzeichnungen sind Booleans.
        """
        status, data, body = self.root_error({"action": "add", "path": str(self.dev_dir)})
        self.assertEqual(200, status, body)
        self.assertTrue(data.get("ok"), body)

        rows = self.get_json("/api/roots")
        self.assertIsInstance(rows, list, rows)
        for row in rows:
            self.assertEqual(
                {"path", "fixed", "projects", "vibe_workspace", "preferred"},
                set(row),
                row,
            )
            self.assertIsInstance(row["fixed"], bool, row)
            self.assertIsInstance(row["vibe_workspace"], bool, row)
            self.assertIsInstance(row["preferred"], bool, row)
            self.assertIsInstance(row["projects"], list, row)
        fixed = [os.path.realpath(row["path"]) for row in rows if row["fixed"]]
        self.assertEqual([os.path.realpath(str(self.root))], fixed, rows)
        others = [row for row in rows if not row["fixed"]]
        self.assertEqual(
            [os.path.realpath(str(self.dev_dir))],
            [os.path.realpath(row["path"]) for row in others],
            rows,
        )

    def test_roots_prefer_the_last_added_dev_folder_over_the_vibe_workspace(self):
        """Vorbedingung: VIBE-Workspace ist der Standard, zwei zusätzliche
        Entwicklungsordner werden nacheinander eingetragen.

        Aktion: ``add`` beider Entwicklungsordner, danach GET ``/api/roots``.

        Erwartung: Genau eine Zeile ist ``preferred`` — der zuletzt
        eingetragene Entwicklungsordner (zuletzt in Roots-Reihenfolge),
        nicht der zuerst eingetragene und nicht der VIBE-Workspace.
        ``vibe_workspace:true`` gilt genau für den VIBE-Workspace, beide
        Entwicklungsordner sind ``vibe_workspace:false``.
        """
        other_dir = self.root / "entwicklung-zuletzt"
        other_dir.mkdir(parents=True, exist_ok=True)
        for dev_dir in (self.dev_dir, other_dir):
            status, data, body = self.root_error(
                {"action": "add", "path": str(dev_dir)})
            self.assertEqual(200, status, body)
            self.assertTrue(data.get("ok"), body)

        rows = self.get_json("/api/roots")
        by_path = self.rows_by_realpath(rows)
        workspace = by_path[os.path.realpath(str(self.root))]
        dev = by_path[os.path.realpath(str(self.dev_dir))]
        other = by_path[os.path.realpath(str(other_dir))]
        self.assertIs(True, workspace.get("vibe_workspace"), rows)
        self.assertIs(False, workspace.get("preferred"), rows)
        self.assertIs(False, dev.get("vibe_workspace"), rows)
        self.assertIs(False, dev.get("preferred"), rows)
        self.assertIs(False, other.get("vibe_workspace"), rows)
        self.assertIs(True, other.get("preferred"), rows)
        self.assert_exactly_this_preferred(rows, other_dir)

    def test_roots_prefer_and_mark_the_workspace_when_it_is_the_only_root(self):
        """Vorbedingung: nur der VIBE-Workspace ist eingetragen (leere
        Root-Konfiguration aus der Fixture).

        Aktion: GET ``/api/roots``.

        Erwartung: Die einzige Zeile ist der VIBE-Workspace mit
        ``vibe_workspace:true`` und zugleich ``preferred:true`` — ohne
        Entwicklungsordner bleibt der Workspace die Vorauswahl.
        """
        rows = self.get_json("/api/roots")
        self.assertEqual(
            [os.path.realpath(str(self.root))],
            [os.path.realpath(row["path"]) for row in rows],
            rows,
        )
        self.assertIs(True, rows[0].get("vibe_workspace"), rows)
        self.assertIs(True, rows[0].get("preferred"), rows)
        self.assert_exactly_this_preferred(rows, self.root)

    def test_stored_workspace_override_on_dev_folder_is_not_vibe_workspace(self):
        """Vorbedingung: ``vibe.json`` setzt den Entwicklungsordner per
        gespeicherter ``workspace``-Angabe zum (``fixed``-)Standard und
        führt den VIBE-Workspace nur als zusätzlichen Root.

        Aktion: GET ``/api/roots``.

        Erwartung: Der Entwicklungsordner ist ``fixed:true``, aber
        ``vibe_workspace:false`` — die VIBE-Workspace-Kennzeichnung folgt
        dem konfigurierten VIBE-Pfad, nicht dem gespeicherten Standard.
        Der VIBE-Workspace bleibt ``vibe_workspace:true`` (auch als
        nicht-fixierter Zusatz-Root), und der Entwicklungsordner ist die
        einzige ``preferred``-Zeile.
        """
        (self.state / "vibe.json").write_text(
            json.dumps(
                {"workspace": str(self.dev_dir), "roots": [str(self.root)]}
            ),
            encoding="utf-8",
        )

        rows = self.get_json("/api/roots")
        by_path = self.rows_by_realpath(rows)
        dev = by_path[os.path.realpath(str(self.dev_dir))]
        workspace = by_path[os.path.realpath(str(self.root))]
        self.assertIs(True, dev.get("fixed"), rows)
        self.assertIs(False, dev.get("vibe_workspace"), rows)
        self.assertIs(True, dev.get("preferred"), rows)
        self.assertIs(False, workspace.get("fixed"), rows)
        self.assertIs(True, workspace.get("vibe_workspace"), rows)
        self.assertIs(False, workspace.get("preferred"), rows)
        self.assert_exactly_this_preferred(rows, self.dev_dir)

    def test_new_project_after_promotion_lands_in_the_new_default(self):
        """Vorbedingung: ``vibe.json`` hat den Entwicklungsordner zum Standard
        gemacht; im alten Workspace gibt es noch kein Projekt dieses Namens.

        Aktion: POST ``/api/new`` mit ``name`` und ``type:"generic"``.

        Erwartung: 200 ``ok:true``; das Projekt entsteht im neuen Standardordner
        und nicht mehr im alten Workspace.
        """
        (self.state / "vibe.json").write_text(
            json.dumps({"workspace": str(self.dev_dir), "roots": []}), encoding="utf-8"
        )
        rows = self.get_json("/api/roots")
        self.assertTrue(rows, rows)
        self.assertEqual(
            os.path.realpath(str(self.dev_dir)), os.path.realpath(rows[0]["path"]), rows
        )

        name = "nach-promotion"
        old = self.root / name
        new = self.dev_dir / name
        self.assertFalse(old.exists())
        self.assertFalse(new.exists())

        status, body, _headers = self.post("/api/new", {"name": name, "type": "generic"})
        data = json.loads(body)
        self.assertEqual(200, status, body)
        self.assertTrue(data.get("ok"), body)
        self.assertTrue(new.is_dir(), "Projekt fehlt im neuen Standardordner: " + body)
        self.assertFalse(old.exists(), "Projekt wurde im alten Standardordner angelegt")

    def test_broad_workspace_in_config_falls_back_to_vibe_workspace(self):
        """Vorbedingung: ``vibe.json`` nennt einen unzulässig breiten
        ``workspace`` (``/`` oder das temporäre HOME) und keine Roots.

        Aktion: GET ``/api/roots`` und POST ``/api/new`` mit einem frischen
        Namen — für jeden der beiden breiten Werte einzeln.

        Erwartung: Der breite gespeicherte Wert wird ignoriert; effektiver
        Standard ist der VIBE-Workspace (erste Zeile mit ``fixed:true``), und
        ``/`` bzw. HOME taucht nicht als Root auf. Das Projekt entsteht unter
        ``self.root``, nicht unter dem breiten Pfad.
        """
        for index, broad in enumerate(("/", str(self.home))):
            with self.subTest(workspace=broad):
                (self.state / "vibe.json").write_text(
                    json.dumps({"workspace": broad, "roots": []}), encoding="utf-8"
                )
                name = "sicher-%d" % index
                broad_target = Path(broad) / name
                self.assertFalse(broad_target.exists())
                self.assertFalse((self.root / name).exists())

                rows = self.get_json("/api/roots")
                self.assertTrue(rows, rows)
                self.assertEqual(
                    os.path.realpath(str(self.root)),
                    os.path.realpath(rows[0]["path"]),
                    rows,
                )
                self.assertTrue(rows[0]["fixed"], rows)
                self.assertNotIn(
                    os.path.realpath(broad), [os.path.realpath(r["path"]) for r in rows], rows
                )

                status, body, _headers = self.post("/api/new", {"name": name, "type": "generic"})
                data = json.loads(body)
                self.assertEqual(200, status, body)
                self.assertTrue(data.get("ok"), body)
                self.assertTrue(
                    (self.root / name).is_dir(), "Projekt fehlt im VIBE-Workspace: " + body
                )
                self.assertFalse(
                    broad_target.exists(), "Projekt entstand unter dem breiten Pfad: " + body
                )


class FileSystemBrowserTest(OnboardingApiFixture):
    """GET /api/fs durchsucht Verzeichnisse, POST /api/fs legt Ordner an."""

    def fs_get(self, path):
        """GET mit URL-kodiertem ``path``; Rückgabe von Status, Text und JSON."""
        url = "/api/fs?path=" + urllib.parse.quote(str(path))
        status, body, _headers = self.request("GET", url, token=self.token)
        return status, body, json.loads(body) if body.strip() else {}

    def fs_post(self, payload):
        """POST mit Token; Rückgabe von Status, Text und JSON."""
        status, body, _headers = self.post("/api/fs", payload)
        return status, body, json.loads(body) if body.strip() else {}

    def assert_fs_error(self, status, data, body, code):
        """Vorbedingung: eine fehlerhafte Anfrage. Aktion: Auswertung der Antwort.

        Erwartung: HTTP 400 mit stabilem ``error.code``.
        """
        self.assertEqual(400, status, body)
        self.assertEqual(code, data.get("error", {}).get("code"), body)

    def test_browse_lists_only_sorted_directories_and_marks_hidden(self):
        """Vorbedingung: Ordner mit zwei sichtbaren Unterordnern, einem
        versteckten Ordner und einer Datei.

        Aktion: GET ``/api/fs?path=<ordner>``.

        Erwartung: 200 mit ``path``, ``parent``, ``home``, ``truncated`` und
        ``entries``. Nur Verzeichnisse erscheinen, alphabetisch sortiert; der
        Punktordner ist ``hidden:true``, die übrigen ``hidden:false``. Jeder
        Eintrag trägt ``name``, ``path`` und ``hidden``.
        """
        browse = self.root / "fs-browser"
        browse.mkdir(exist_ok=True)
        for name in ("bbb", "aaa", ".versteckt"):
            (browse / name).mkdir(exist_ok=True)
        (browse / "datei.txt").write_text("kein ordner\n", encoding="utf-8")

        status, body, data = self.fs_get(browse)
        self.assertEqual(200, status, body)
        for key in ("path", "parent", "entries", "truncated", "home"):
            self.assertIn(key, data, data)
        self.assertEqual(os.path.realpath(str(browse)), os.path.realpath(data["path"]), data)
        self.assertEqual(os.path.realpath(str(self.root)), os.path.realpath(data["parent"]), data)
        self.assertEqual(os.path.realpath(str(self.home)), os.path.realpath(data["home"]), data)
        self.assertFalse(data["truncated"], data)

        entries = data["entries"]
        self.assertIsInstance(entries, list, data)
        self.assertEqual([".versteckt", "aaa", "bbb"], [e["name"] for e in entries], data)
        self.assertEqual([True, False, False], [e["hidden"] for e in entries], entries)
        for entry in entries:
            self.assertEqual({"name", "path", "hidden"}, set(entry), entry)
            self.assertEqual(
                os.path.realpath(str(browse / entry["name"])),
                os.path.realpath(entry["path"]),
                entry,
            )

    def test_browse_truncates_after_500_directories(self):
        """Vorbedingung: Ordner mit mehr als 500 Unterordnern.

        Aktion: GET ``/api/fs?path=<ordner>``.

        Erwartung: 200 mit höchstens 500 Einträgen und ``truncated:true``,
        damit die Oberfläche nicht mit einer endlosen Liste überläuft.
        """
        browse = self.root / "fs-viele"
        browse.mkdir(exist_ok=True)
        for number in range(505):
            (browse / ("ordner-%03d" % number)).mkdir(exist_ok=True)

        status, body, data = self.fs_get(browse)
        self.assertEqual(200, status, body)
        self.assertLessEqual(len(data["entries"]), 500, data)
        self.assertGreater(len(data["entries"]), 0, data)
        self.assertTrue(data["truncated"], data)

    def test_browse_reports_stable_error_codes(self):
        """Vorbedingung: fehlender Ordner, eine Datei und ein nicht lesbarer
        Ordner.

        Aktion: GET ``/api/fs`` mit diesen drei Pfaden.

        Erwartung: je HTTP 400 mit ``path_not_found``, ``path_not_directory``
        bzw. ``path_unreadable``.
        """
        status, body, data = self.fs_get(self.root / "gibts-nicht-im-fs")
        self.assert_fs_error(status, data, body, "path_not_found")

        file_path = self.root / "fs-datei.txt"
        file_path.write_text("Datei\n", encoding="utf-8")
        status, body, data = self.fs_get(file_path)
        self.assert_fs_error(status, data, body, "path_not_directory")

        unreadable = self.root / "fs-unlesbar"
        unreadable.mkdir(exist_ok=True)
        unreadable.chmod(0o000)
        try:
            status, body, data = self.fs_get(unreadable)
        finally:
            unreadable.chmod(0o755)
        self.assert_fs_error(status, data, body, "path_unreadable")

    def test_mkdir_creates_missing_parents_and_is_idempotent(self):
        """Vorbedingung: Zielordner samt Eltern fehlt; ein Nachbarort ist
        vorhanden.

        Aktion: POST ``/api/fs`` mit ``action:"mkdir"`` zweimal für dasselbe
        Ziel.

        Erwartung: zweimal 200; der ganze Pfad entsteht, ein erneuter Aufruf
        meldet keinen Fehler, und vorhandene Dateien bleiben unverändert
        (es wird nie gelöscht).
        """
        base = self.root / "fs-neu"
        base.mkdir(exist_ok=True)
        sibling = base / "bleibt.txt"
        sibling.write_text("bleibt\n", encoding="utf-8")
        target = base / "stufe-1" / "stufe-2"
        self.assertFalse(target.exists())

        for _attempt in range(2):
            status, body, _data = self.fs_post({"action": "mkdir", "path": str(target)})
            self.assertEqual(200, status, body)
            self.assertTrue(target.is_dir(), "Zielordner fehlt: " + body)
        self.assertEqual("bleibt\n", sibling.read_text(encoding="utf-8"))

    def test_mkdir_reports_stable_error_codes_and_deletes_nothing(self):
        """Vorbedingung: fehlender Pfad, zu allgemeine Pfade, eine Datei und
        ein Kindpfad unter dieser Datei.

        Aktion: POST ``/api/fs`` mit ``action:"mkdir"`` für diese Fälle.

        Erwartung: HTTP 400 mit ``path_required``, ``path_too_broad`` (wie bei
        den Roots: BAD_ROOTS bzw. HOME), ``path_not_directory`` und
        ``mkdir_failed`` (OSError). Die Datei bleibt unverändert.
        """
        status, body, data = self.fs_post({"action": "mkdir"})
        self.assert_fs_error(status, data, body, "path_required")
        status, body, data = self.fs_post({"action": "mkdir", "path": "   "})
        self.assert_fs_error(status, data, body, "path_required")

        for path in ("/", str(self.home)):
            status, body, data = self.fs_post({"action": "mkdir", "path": path})
            self.assert_fs_error(status, data, body, "path_too_broad")
            # Gleiche Regel wie bei /api/roots: Der Code bleibt stabil, die
            # Meldung nennt Regel (enthält Projektordner/Unterordner,
            # Systemordner, Benutzerverzeichnis) und ein gültiges Beispiel.
            message = str(data.get("message") or data.get("error", {}).get("message") or "")
            lowered = message.lower()
            self.assertTrue(
                any(word in lowered for word in ("enthält", "enthaelt", "beinhaltet")),
                "mkdir-Meldung nennt die Regel nicht: " + repr(message))
            self.assertTrue(
                any(word in lowered for word in ("projektordner", "unterordner")),
                "mkdir-Meldung nennt Projektordner/Unterordner nicht: "
                + repr(message))
            self.assertIn(
                "systemordner", lowered,
                "mkdir-Meldung nennt Systemordner nicht: " + repr(message))
            self.assertTrue(
                any(word in lowered for word in (
                    "benutzerverzeichnis", "home-verzeichnis", "homeverzeichnis")),
                "mkdir-Meldung nennt das Benutzerverzeichnis nicht: "
                + repr(message))
            self.assertTrue(
                any(marker in lowered for marker in (
                    "z. b.", "z.b.", "beispiel", "~/", "/home/user", "/users/",
                    "c:\\users")),
                "mkdir-Meldung nennt kein Beispiel: " + repr(message))

        file_path = self.root / "fs-ist-datei.txt"
        file_path.write_text("Datei\n", encoding="utf-8")
        status, body, data = self.fs_post({"action": "mkdir", "path": str(file_path)})
        self.assert_fs_error(status, data, body, "path_not_directory")

        status, body, data = self.fs_post({"action": "mkdir", "path": str(file_path / "kind")})
        self.assert_fs_error(status, data, body, "mkdir_failed")
        self.assertEqual("Datei\n", file_path.read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
