"""Einmalige Datenmigration für GH-257 (Profile und Teams).

Aufruf: python3 -m unittest tests.unit.test_migrations -v

Die Tests arbeiten ausschließlich in temporären Zustandsordnern. Es wird kein
Server gestartet, kein Modell aufgerufen und keine produktive Konfiguration
berührt.

Vertrag von ``vibe_migrations.apply(state_dir)``: Die Funktion liefert ein
Dict mit dem booleschen Schlüssel ``applied`` — ``True`` beim ersten Lauf,
``False`` wenn der Marker die Migration bereits als erledigt ausweist. Weitere
Ergebnis-Schlüssel sind erlaubt, aber nicht Teil dieses Tests; der tatsächliche
Zustand der Dateien wird direkt geprüft. Der Marker liegt in
``<state>/migrations.json``.
"""

import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from tests.unit.fixture_support import cleanup_temporary

REPO = Path(__file__).resolve().parents[2]
SRC = REPO / "src"

sys.path.insert(0, str(SRC))

try:
    from vibe import vibe_migrations  # noqa: E402
except ImportError:  # Der rote Lauf vor der Implementierung ist aussagekräftig.
    vibe_migrations = None


def migrations_module():
    """Liefert das Modul oder bricht mit dem klaren Implementierungsgrund ab."""
    if vibe_migrations is None:
        raise AssertionError(
            "src/vibe/vibe_migrations.py fehlt oder ist nicht importierbar (GH-257)")
    return vibe_migrations


class MigrationTest(unittest.TestCase):
    """Datei-Verträge der einmaligen Migration in einem temporären Ordner."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.state = Path(self.tmp.name)
        self.migrations = migrations_module()
        self.addCleanup(cleanup_temporary, self.tmp)

    def target(self, name):
        return self.state / name

    def write_json(self, name, payload):
        target = self.target(name)
        target.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
        return target

    def read_json(self, name):
        return json.loads(self.target(name).read_text(encoding="utf-8"))

    def marker_exists(self):
        return self.target("migrations.json").exists()

    def test_fresh_state_is_safe_and_writes_only_the_marker(self):
        result = self.migrations.apply(self.state)

        self.assertIsInstance(result, dict)
        self.assertIs(result.get("applied"), True)
        self.assertFalse(self.target("profiles.json").exists(),
                         "Ohne profiles.json darf keine Datei entstehen")
        self.assertFalse(self.target("settings.json").exists(),
                         "Ohne settings.json darf keine Datei entstehen")
        self.assertTrue(self.marker_exists(), "Der Abschluss-Marker muss geschrieben werden")
        self.read_json("migrations.json")  # Der Marker muss gültiges JSON sein.

    def test_profiles_are_cleared_but_roles_survive(self):
        roles = {"orchestrator": "coder", "tester": "tester"}
        self.write_json("profiles.json", {
            "aktiv": "custom",
            "rollen": roles,
            "profile": {
                "default": {},
                "custom": {"model": "some/model", "temperature": 0.2},
            },
        })

        result = self.migrations.apply(self.state)

        self.assertIs(result.get("applied"), True)
        data = self.read_json("profiles.json")
        self.assertEqual({}, data["profile"], "Gespeicherte Profile müssen gelöscht sein")
        self.assertEqual("default", data["aktiv"])
        self.assertEqual(roles, data["rollen"],
                         "Die Agent→Rollen-Zuordnung muss erhalten bleiben")

    def test_profile_backups_directory_is_removed(self):
        backups = self.state / "profile-backups"
        backups.mkdir()
        (backups / "profiles-2026.json").write_text("{}", encoding="utf-8")

        result = self.migrations.apply(self.state)

        self.assertIs(result.get("applied"), True)
        self.assertFalse(backups.exists(), "Alte Profil-Sicherungen müssen entfernt werden")

    def test_legacy_feature_keys_are_removed_and_other_settings_preserved(self):
        favorites = [{"scope": "global", "name": "reviewer"}]
        self.write_json("settings.json", {
            "version": 3,
            "settings": {
                "theme": "dark",
                "accent": "violet",
                "favorite_projects": ["projekt-a"],
                "favorite_agents": favorites,
                "future_setting": {"nested": True},
                "features": {
                    "profiles": True,
                    "teams": True,
                    "github": True,
                    "mcp": False,
                },
            },
        })

        result = self.migrations.apply(self.state)

        self.assertIs(result.get("applied"), True)
        on_disk = self.read_json("settings.json")
        self.assertEqual(3, on_disk["version"], "Die Dateiversion muss erhalten bleiben")
        settings = on_disk["settings"]
        self.assertEqual("dark", settings["theme"])
        self.assertEqual("violet", settings["accent"])
        self.assertEqual(["projekt-a"], settings["favorite_projects"])
        self.assertEqual(favorites, settings["favorite_agents"])
        self.assertEqual({"nested": True}, settings["future_setting"])
        self.assertNotIn("profiles", settings["features"],
                         "Legacy-Feature 'profiles' muss entfernt sein")
        self.assertNotIn("teams", settings["features"],
                         "Legacy-Feature 'teams' muss entfernt sein")
        self.assertTrue(settings["features"]["github"])
        self.assertFalse(settings["features"]["mcp"])

    def test_invalid_profiles_json_never_raises(self):
        payloads = [
            "",
            "{das ist kein json",
            "[]",
            '"nur text"',
            '{"profile": "kein objekt"}',
        ]
        for payload in payloads:
            with self.subTest(payload=payload):
                with tempfile.TemporaryDirectory() as tmp:
                    state = Path(tmp)
                    (state / "profiles.json").write_text(payload, encoding="utf-8")

                    result = self.migrations.apply(state)

                    self.assertIs(result.get("applied"), True)
                    self.assertTrue((state / "migrations.json").exists())
                    profiles = state / "profiles.json"
                    if profiles.exists():
                        # Erlaubt ist Löschen oder sicheres Ersetzen. Ein
                        # ersetztes Dokument muss gültig und leer sein.
                        data = json.loads(profiles.read_text(encoding="utf-8"))
                        self.assertIsInstance(data, dict)
                        self.assertEqual({}, data.get("profile", {}))
                        self.assertEqual("default", data.get("aktiv", "default"))

    def test_unreadable_profiles_json_never_raises(self):
        target = self.write_json("profiles.json", {
            "aktiv": "custom",
            "rollen": {"orchestrator": "coder"},
            "profile": {"custom": {"model": "some/model"}},
        })
        os.chmod(target, 0o000)
        try:
            try:
                target.read_text(encoding="utf-8")
            except OSError:
                pass
            else:
                self.skipTest("Dateirechte wirken auf diesem Dateisystem nicht")

            result = self.migrations.apply(self.state)
        finally:
            try:
                os.chmod(target, 0o600)
            except OSError:
                pass

        self.assertIs(result.get("applied"), True)
        self.assertTrue(self.marker_exists())

    def test_second_apply_does_not_change_any_file(self):
        self.write_json("profiles.json", {
            "aktiv": "custom",
            "rollen": {"orchestrator": "coder"},
            "profile": {"custom": {"model": "some/model"}},
        })
        self.write_json("settings.json", {
            "version": 1,
            "settings": {
                "theme": "dark",
                "features": {"profiles": True, "teams": True},
            },
        })
        backups = self.state / "profile-backups"
        backups.mkdir()
        (backups / "old.json").write_text("{}", encoding="utf-8")

        first = self.migrations.apply(self.state)
        self.assertIs(first.get("applied"), True)
        before = {
            name: self.target(name).read_bytes()
            for name in ("profiles.json", "settings.json", "migrations.json")
        }

        second = self.migrations.apply(self.state)

        self.assertIs(second.get("applied"), False,
                      "Der Marker muss den zweiten Lauf als No-op ausweisen")
        for name, content in before.items():
            self.assertEqual(content, self.target(name).read_bytes(),
                             f"{name} darf beim zweiten Lauf nicht verändert werden")
        self.assertFalse(backups.exists())


if __name__ == "__main__":
    unittest.main()
