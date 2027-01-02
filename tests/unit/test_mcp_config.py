"""Tests für die verlustarme MCP-Konfigurationsbearbeitung (V-013).

Geprüft werden die fachlichen Akzeptanzkriterien aus TICKETS.md:

* JSONC-Kommentare und Trailing Commas bleiben erhalten.
* Unbekannte Einstellungen in der Datei und in bestehenden Servereinträgen
  werden nicht stillschweigend verworfen.
* Nicht unterstützte Felder werden nicht blind angeboten oder gespeichert.
* Mehrere Konfigurationsdateien folgen der tatsächlichen opencode-Priorität.
* Umbenennen erkennt Konflikte und fehlende Server.
* Maskierte Geheimnisse in Headern, Umgebungsvariablen und URL-Parametern
  werden beim Speichern unverändert wiederhergestellt.

Alle Dateien liegen in temporären Verzeichnissen. Es werden keine echten
MCP-Server, opencode-Dienste oder Modellaufrufe gestartet.
"""
import importlib.machinery
import importlib.util
import os
import stat
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from tests.unit.package_support import load_cli_surface
from tests.unit.fixture_support import cleanup_temporary

REPO = Path(__file__).resolve().parents[2]
BIN = REPO / "bin"
SRC = REPO / "src"
PKG = SRC / "vibe"
CLI = BIN / "vibe"
MCP = PKG / "vibe_mcp.py"


def load_module(path, name):
    loader = importlib.machinery.SourceFileLoader(name, str(path))
    spec = importlib.util.spec_from_loader(loader.name, loader)
    module = importlib.util.module_from_spec(spec)
    loader.exec_module(module)
    return module


def write_fake_opencode(directory, version="opencode v2.1.4"):
    """Schreibt eine ausführbare opencode-Attrappe für Versionsprüfungen."""
    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / "opencode"
    path.write_text(
        "#!/usr/bin/env bash\n"
        "if [ \"$1\" = \"--version\" ]; then\n"
        f"  printf '%b\\n' {version!r}\n"
        "  exit 0\n"
        "fi\n"
        "echo 'unerwarteter Aufruf' >&2\n"
        "exit 2\n",
        encoding="utf-8",
    )
    path.chmod(path.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
    return path


class McpConfigTestCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.home = self.root / "home"
        self.home.mkdir()
        self.vibe_root = self.root / "vibe"
        self.vibe_root.mkdir()
        self.project = self.vibe_root / "projekt"
        (self.project / ".vibe").mkdir(parents=True)
        (self.project / ".vibe" / "project.env").write_text(
            "TYPE=generic\nAGENT=tester\n", encoding="utf-8"
        )
        (self.project / "FEEDBACK.md").write_text("# FEEDBACK\n", encoding="utf-8")
        self.config_dir = self.home / ".config" / "opencode"
        self.config_dir.mkdir(parents=True)
        self.config = self.config_dir / "opencode.json"
        self.fakebin = self.root / "fakebin"
        write_fake_opencode(self.fakebin)
        self.env = mock.patch.dict(
            os.environ,
            {
                "HOME": str(self.home),
                "VIBE": str(self.vibe_root),
                "VIBE_NO_CONTAINER": "1",
                "PATH": str(self.fakebin) + os.pathsep + os.environ.get("PATH", ""),
            },
        )
        self.env.start()
        self.addCleanup(self.env.stop)
        self.addCleanup(cleanup_temporary, self.tmp)
        self.cli = load_cli_surface(CLI, "vibe_mcp_config_cli_under_test")
        self.mcp = load_module(MCP, "vibe_mcp_config_under_test")

    def write(self, text, path=None):
        path = Path(path) if path else self.config
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        return path

    def read(self, path=None):
        return (Path(path) if path else self.config).read_text(encoding="utf-8")


class JsoncPreservationTest(McpConfigTestCase):
    def test_comments_trailing_commas_and_unknown_settings_survive_saving(self):
        original = """{
  // global comment
  "theme": "dark",
  "mcp": {
    // server list comment
    "servers": {
      // alt comment
      "alt": {
        "type": "local",
        "command": ["echo", "alt"]
      },
    },
    "meta": {"keep": true},
  },
}
"""
        self.write(original)

        self.mcp.save("global", "neu", {"type": "local", "command": ["echo", "neu"]})

        written = self.read()
        self.assertIn("// global comment", written)
        self.assertIn("// server list comment", written)
        self.assertIn("// alt comment", written)
        self.assertIn('"theme": "dark"', written)
        self.assertIn('"meta": {"keep": true}', written)
        data = self.mcp.jsonc_loads(written)
        self.assertEqual(data["theme"], "dark")
        self.assertEqual(data["mcp"]["meta"], {"keep": True})
        self.assertEqual(data["mcp"]["servers"]["alt"]["command"], ["echo", "alt"])
        self.assertEqual(data["mcp"]["servers"]["neu"]["command"], ["echo", "neu"])

    def test_comments_inside_an_edited_entry_stay_on_unchanged_fields(self):
        self.write(
            '{\n  "mcp": {\n    "servers": {\n      "alt": {\n'
            '        // type comment\n'
            '        "type": "local",\n'
            '        "command": ["echo"]\n'
            '      }\n    }\n  }\n}\n'
        )

        self.mcp.save("global", "alt", {"type": "local", "command": ["echo", "neu"]})

        written = self.read()
        self.assertIn("// type comment", written)
        data = self.mcp.jsonc_loads(written)
        self.assertEqual(data["mcp"]["servers"]["alt"]["command"], ["echo", "neu"])

    def test_delete_keeps_comments_and_the_other_server(self):
        self.write(
            '{\n  // keep this\n  "mcp": {\n    "servers": {\n'
            '      "alt": {"type": "local", "command": ["echo"]},\n'
            '      "b": {"type": "local", "command": ["echo", "b"]}\n'
            '    }\n  }\n}\n'
        )

        self.mcp.delete("global", "alt")

        written = self.read()
        self.assertIn("// keep this", written)
        self.assertNotIn('"alt"', written)
        data = self.mcp.jsonc_loads(written)
        self.assertEqual(list(data["mcp"]["servers"]), ["b"])

    def test_classic_layout_keeps_unknown_non_server_settings(self):
        self.write(
            '{"mcp": {"alt": {"type": "local", "command": ["echo"]}, "note": "keep"}}\n'
        )

        self.mcp.save(
            "global", "alt", {"type": "local", "command": ["echo", "neu"]}
        )

        data = self.mcp.jsonc_loads(self.read())
        self.assertEqual(data["mcp"]["note"], "keep")
        self.assertEqual(data["mcp"]["alt"]["command"], ["echo", "neu"])

    def test_non_object_mcp_block_is_refused_and_kept_unchanged(self):
        original = '{"mcp": "kaputt"}\n'
        self.write(original)

        with self.assertRaises(ValueError) as raised:
            self.mcp.save("global", "neu", {"type": "local", "command": ["echo"]})

        self.assertIn("nicht feststellbar", str(raised.exception))
        self.assertEqual(self.read(), original)


class SchemaFieldsTest(McpConfigTestCase):
    def test_supported_fields_of_the_actual_schema_are_accepted(self):
        local = {
            "type": "local",
            "command": ["echo"],
            "cwd": "/tmp",
            "environment": {"A": "B"},
            "enabled": True,
            "timeout": 1000,
        }
        remote = {
            "type": "remote",
            "url": "https://example.test/mcp",
            "headers": {"Authorization": "Bearer x"},
            "oauth": False,
            "enabled": False,
            "timeout": 1000,
        }

        self.assertIs(self.mcp.validate(local), local)
        self.assertIs(self.mcp.validate(remote), remote)

    def test_unknown_fields_are_accepted_instead_of_being_rejected(self):
        cases = [
            {"type": "local", "command": ["echo"], "url": "https://example.test"},
            {"type": "remote", "url": "https://example.test", "command": ["echo"]},
            {"type": "local", "command": ["echo"], "oauth": False},
            {"type": "remote", "url": "https://example.test", "cwd": "/tmp"},
            {"type": "remote", "url": "https://example.test", "blind": True},
            {"type": "local", "command": ["echo"], "codemode": {"enabled": True}},
            {"type": "local", "command": ["echo"], "protocol": "stdio"},
            {"type": "local", "command": ["echo"], "pool": {"size": 2}},
        ]

        for entry in cases:
            with self.subTest(entry=entry):
                self.assertIs(self.mcp.validate(entry), entry)

    def test_unknown_field_of_an_existing_entry_is_preserved_and_new_ones_are_accepted(self):
        self.write(
            '{"mcp": {"servers": {"alt": {"type": "local", "command": ["echo"],'
            ' "x-custom": {"keep": true}}}}}\n'
        )

        self.mcp.save("global", "alt", {"type": "local", "command": ["echo", "neu"]})

        data = self.mcp.jsonc_loads(self.read())
        self.assertEqual(
            data["mcp"]["servers"]["alt"]["x-custom"], {"keep": True}
        )

        self.mcp.save(
            "global",
            "alt",
            {"type": "local", "command": ["echo"], "blind": True},
        )
        data = self.mcp.jsonc_loads(self.read())
        self.assertIs(data["mcp"]["servers"]["alt"]["blind"], True)

    def test_testing_an_existing_entry_keeps_its_unknown_fields_usable(self):
        self.write(
            '{"mcp": {"servers": {"alt": {"type": "local", "command": ["echo"],'
            ' "x-custom": {"keep": true}}}}}\n'
        )
        calls = []
        self.mcp.test_local = lambda entry, cwd: calls.append(entry) or {"ok": True}

        result = self.mcp.test("global", "alt")

        self.assertTrue(result["ok"])
        self.assertEqual(calls[0]["x-custom"], {"keep": True})

    def test_changed_unknown_field_is_saved(self):
        self.write(
            '{"mcp": {"servers": {"alt": {"type": "local", "command": ["echo"],'
            ' "x-custom": {"keep": true}}}}}\n'
        )

        self.mcp.save(
            "global",
            "alt",
            {"type": "local", "command": ["echo"], "x-custom": "geändert"},
        )

        data = self.mcp.jsonc_loads(self.read())
        self.assertEqual(data["mcp"]["servers"]["alt"]["x-custom"], "geändert")

    def test_invalid_oauth_shape_is_rejected(self):
        cases = [
            {"type": "remote", "url": "https://example.test", "oauth": True},
            {"type": "remote", "url": "https://example.test", "oauth": "nein"},
            {
                "type": "remote",
                "url": "https://example.test",
                "oauth": {"clientId": 123},
            },
            {
                "type": "remote",
                "url": "https://example.test",
                "oauth": {"callbackPort": 70000},
            },
        ]

        for entry in cases:
            with self.subTest(entry=entry):
                with self.assertRaises(ValueError):
                    self.mcp.validate(entry)


class EnabledStateNormalizationTest(McpConfigTestCase):
    """Der Aktiv-Zustand ist layout-neutral: beide Schlüssel werden konsistent geführt."""

    def test_entry_enabled_treats_either_raw_disabled_marker_as_off(self):
        cases = [
            ({}, True),
            ({"enabled": True}, True),
            ({"enabled": False}, False),
            ({"disabled": False}, True),
            ({"disabled": True}, False),
            ({"enabled": True, "disabled": False}, True),
            ({"enabled": False, "disabled": False}, False),
            ({"enabled": True, "disabled": True}, False),
        ]

        for entry, expected in cases:
            with self.subTest(entry=entry):
                self.assertIs(self.mcp.entry_enabled(entry), expected)

    def test_list_all_reports_disabled_from_either_key(self):
        self.write(
            '{"mcp": {"servers": {'
            '"off-disabled": {"type": "local", "command": ["echo"], "disabled": true},'
            '"off-enabled": {"type": "local", "command": ["echo"], "enabled": false},'
            '"on-default": {"type": "local", "command": ["echo"]},'
            '"on-disabled-false": {"type": "local", "command": ["echo"], "disabled": false},'
            '"on-enabled": {"type": "local", "command": ["echo"], "enabled": true}'
            "}}}\n"
        )

        rows = {row["name"]: row for row in self.mcp.list_all() if "name" in row}

        expected = {
            "off-disabled": False,
            "off-enabled": False,
            "on-default": True,
            "on-disabled-false": True,
            "on-enabled": True,
        }
        for name, enabled in expected.items():
            with self.subTest(name=name):
                self.assertIs(rows[name]["enabled"], enabled)
                self.assertIs(rows[name]["disabled"], not enabled)

    def test_get_entry_exposes_normalized_enabled_and_disabled_and_keeps_other_fields(self):
        self.write(
            '{"mcp": {"servers": {"srv": {'
            '"type": "local", "command": ["echo"], "disabled": true,'
            '"codemode": {"enabled": true}, "protocol": "stdio",'
            '"pool": {"size": 2},'
            '"timeout": {"startup": 1000, "execution": 5000},'
            '"x-custom": {"keep": true}'
            "}}}}\n"
        )

        entry = self.mcp.get_entry("global", "srv")["entry"]

        self.assertIs(entry["enabled"], False)
        self.assertIs(entry["disabled"], True)
        self.assertEqual(entry["command"], ["echo"])
        self.assertEqual(entry["codemode"], {"enabled": True})
        self.assertEqual(entry["protocol"], "stdio")
        self.assertEqual(entry["pool"], {"size": 2})
        self.assertEqual(entry["timeout"], {"startup": 1000, "execution": 5000})
        self.assertEqual(entry["x-custom"], {"keep": True})

        self.write(
            '{"mcp": {"servers": {"srv": {'
            '"type": "local", "command": ["echo"], "disabled": false'
            "}}}}\n"
        )
        entry = self.mcp.get_entry("global", "srv")["entry"]
        self.assertIs(entry["enabled"], True)
        self.assertIs(entry["disabled"], False)

        self.write(
            '{"mcp": {"servers": {"srv": {'
            '"type": "local", "command": ["echo"], "enabled": false'
            "}}}}\n"
        )
        entry = self.mcp.get_entry("global", "srv")["entry"]
        self.assertIs(entry["enabled"], False)
        self.assertIs(entry["disabled"], True)

    def test_save_writes_both_flags_for_servers_layout(self):
        self.write('{"mcp": {"servers": {}}}\n')

        self.mcp.save(
            "global", "off", {"type": "local", "command": ["echo"], "enabled": False}
        )
        off = self.mcp.load("global")[4]["off"]
        self.assertIs(off.get("enabled"), False)
        self.assertIs(off.get("disabled"), True)

        self.mcp.save(
            "global", "on", {"type": "local", "command": ["echo"], "enabled": True}
        )
        on = self.mcp.load("global")[4]["on"]
        self.assertIs(on.get("enabled"), True)
        self.assertIs(on.get("disabled"), False)

    def test_save_writes_both_flags_for_classic_layout(self):
        self.write(
            '{"mcp": {"alt": {"type": "local", "command": ["echo"], "disabled": true}}}\n'
        )

        self.mcp.save(
            "global",
            "alt",
            {"type": "local", "command": ["echo", "neu"], "enabled": True},
        )
        alt = self.mcp.load("global")[4]["alt"]
        self.assertIs(alt.get("enabled"), True)
        self.assertIs(alt.get("disabled"), False)

        self.mcp.save(
            "global",
            "alt",
            {"type": "local", "command": ["echo", "neu"], "enabled": False},
        )
        alt = self.mcp.load("global")[4]["alt"]
        self.assertIs(alt.get("enabled"), False)
        self.assertIs(alt.get("disabled"), True)

    def test_toggle_writes_both_flags_in_servers_layout(self):
        self.write(
            '{"mcp": {"servers": {"srv": {"type": "local", "command": ["echo"]}}}}\n'
        )

        self.assertIs(self.mcp.toggle("global", "srv", False), False)
        off = self.mcp.load("global")[4]["srv"]
        self.assertIs(off.get("enabled"), False)
        self.assertIs(off.get("disabled"), True)

        self.assertIs(self.mcp.toggle("global", "srv", True), True)
        on = self.mcp.load("global")[4]["srv"]
        self.assertIs(on.get("enabled"), True)
        self.assertIs(on.get("disabled"), False)

    def test_toggle_writes_both_flags_in_classic_layout(self):
        self.write(
            '{"mcp": {"srv": {"type": "local", "command": ["echo"], "disabled": true}}}\n'
        )

        self.assertIs(self.mcp.toggle("global", "srv", True), True)
        on = self.mcp.load("global")[4]["srv"]
        self.assertIs(on.get("enabled"), True)
        self.assertIs(on.get("disabled"), False)

        self.assertIs(self.mcp.toggle("global", "srv", False), False)
        off = self.mcp.load("global")[4]["srv"]
        self.assertIs(off.get("enabled"), False)
        self.assertIs(off.get("disabled"), True)

    def test_toggle_without_enabled_negates_the_stored_state_in_servers_layout(self):
        # Ohne ``enabled``-Angabe muss ``toggle`` den gespeicherten Zustand
        # negieren — in beide Richtungen und konsistent in ``enabled`` und
        # ``disabled`` in der echten Datei.
        self.write(
            '{"mcp": {"servers": {"srv": {'
            '"type": "local", "command": ["echo"], "enabled": true'
            "}}}}\n"
        )

        self.assertIs(self.mcp.toggle("global", "srv"), False)
        off = self.mcp.jsonc_loads(self.read())["mcp"]["servers"]["srv"]
        self.assertIs(off.get("enabled"), False)
        self.assertIs(off.get("disabled"), True)

        self.assertIs(self.mcp.toggle("global", "srv"), True)
        on = self.mcp.jsonc_loads(self.read())["mcp"]["servers"]["srv"]
        self.assertIs(on.get("enabled"), True)
        self.assertIs(on.get("disabled"), False)

    def test_toggle_without_enabled_negates_the_stored_state_in_classic_layout(self):
        self.write(
            '{"mcp": {"srv": {'
            '"type": "local", "command": ["echo"], "disabled": true'
            "}}}\n"
        )

        self.assertIs(self.mcp.toggle("global", "srv"), True)
        on = self.mcp.jsonc_loads(self.read())["mcp"]["srv"]
        self.assertIs(on.get("enabled"), True)
        self.assertIs(on.get("disabled"), False)

        self.assertIs(self.mcp.toggle("global", "srv"), False)
        off = self.mcp.jsonc_loads(self.read())["mcp"]["srv"]
        self.assertIs(off.get("enabled"), False)
        self.assertIs(off.get("disabled"), True)

    def test_save_preserves_existing_fields_not_supplied_by_the_client(self):
        self.write(
            '{"mcp": {"servers": {"keep": {'
            '"type": "local", "command": ["echo", "alt"], "cwd": "/tmp",'
            '"environment": {"A": "B"},'
            '"timeout": {"startup": 1000, "catalog": 2000, "execution": 3000},'
            '"codemode": {"enabled": true}, "protocol": "stdio",'
            '"pool": {"size": 2}, "disabled": true,'
            '"x-custom": {"keep": true}'
            "}}}}\n"
        )

        self.mcp.save(
            "global",
            "keep",
            {"type": "local", "command": ["echo", "neu"], "enabled": False},
        )

        keep = self.mcp.load("global")[4]["keep"]
        self.assertEqual(keep["command"], ["echo", "neu"])
        self.assertIs(keep.get("enabled"), False)
        self.assertIs(keep.get("disabled"), True)
        self.assertEqual(keep["cwd"], "/tmp")
        self.assertEqual(keep["environment"], {"A": "B"})
        self.assertEqual(
            keep["timeout"],
            {"startup": 1000, "catalog": 2000, "execution": 3000},
        )
        self.assertEqual(keep["codemode"], {"enabled": True})
        self.assertEqual(keep["protocol"], "stdio")
        self.assertEqual(keep["pool"], {"size": 2})
        self.assertEqual(keep["x-custom"], {"keep": True})

        # Ohne ``enabled``-Angabe bleibt der bestehende Zustand erhalten.
        self.mcp.save("global", "keep", {"type": "local", "command": ["echo", "z"]})
        keep = self.mcp.load("global")[4]["keep"]
        self.assertIs(keep.get("enabled"), False)
        self.assertIs(keep.get("disabled"), True)

    def test_validate_accepts_unknown_and_current_schema_fields(self):
        entries = [
            {"type": "local", "command": ["echo"], "url": "https://example.test"},
            {"type": "remote", "url": "https://example.test", "command": ["echo"]},
            {"type": "local", "command": ["echo"], "oauth": False},
            {"type": "remote", "url": "https://example.test", "cwd": "/tmp"},
            {"type": "remote", "url": "https://example.test", "blind": True},
            {"type": "local", "command": ["echo"], "disabled": True},
            {"type": "local", "command": ["echo"], "enabled": False},
            {"type": "local", "command": ["echo"], "codemode": {"enabled": True}},
            {"type": "local", "command": ["echo"], "protocol": "stdio"},
            {"type": "local", "command": ["echo"], "pool": {"size": 2}},
        ]

        for entry in entries:
            with self.subTest(entry=entry):
                self.assertIs(self.mcp.validate(entry), entry)

    def test_validate_rejects_wrong_structural_types(self):
        cases = [
            "kein Objekt",
            {"command": ["echo"]},
            {"type": "websocket", "url": "https://example.test"},
            {"type": "local"},
            {"type": "local", "command": []},
            {"type": "local", "command": "echo"},
            {"type": "local", "command": ["echo", 3]},
            {"type": "local", "command": ["echo", ""]},
            {"type": "local", "command": ["echo"], "cwd": 3},
            {"type": "local", "command": ["echo"], "environment": ["A", "B"]},
            {"type": "local", "command": ["echo"], "environment": {"A": 1}},
            {"type": "local", "command": ["echo"], "headers": {"A": 1}},
            {"type": "remote", "url": "example.test"},
            {"type": "remote", "url": "ftp://example.test/mcp"},
            {"type": "remote", "url": "https://example.test", "oauth": True},
            {"type": "remote", "url": "https://example.test", "oauth": "nein"},
            {"type": "local", "command": ["echo"], "enabled": "yes"},
            {"type": "local", "command": ["echo"], "disabled": "yes"},
            {"type": "local", "command": ["echo"], "timeout": 0},
            {"type": "local", "command": ["echo"], "timeout": -5},
            {"type": "local", "command": ["echo"], "timeout": True},
            {"type": "local", "command": ["echo"], "timeout": "100"},
            {"type": "local", "command": ["echo"], "timeout": 1.5},
            {"type": "local", "command": ["echo"], "timeout": {"startup": 0}},
            {"type": "local", "command": ["echo"], "timeout": {"execution": "fast"}},
            {"type": "local", "command": ["echo"], "timeout": {"startup": True}},
        ]

        for entry in cases:
            with self.subTest(entry=entry):
                with self.assertRaises(ValueError):
                    self.mcp.validate(entry)

    def test_timeout_for_handles_integer_and_object_timeouts(self):
        cases = [
            ({}, 90, 30.0),
            ({"timeout": 10000}, 90, 10.0),
            ({"timeout": 100}, 90, 5.0),
            ({"timeout": 900000}, 60, 60.0),
            ({"timeout": {"startup": 7000}}, 90, 7.0),
            ({"timeout": {"catalog": 8000}}, 90, 8.0),
            ({"timeout": {"execution": 9000}}, 90, 9.0),
            (
                {"timeout": {"startup": 7000, "catalog": 8000, "execution": 9000}},
                90,
                9.0,
            ),
            ({"timeout": {}}, 90, 30.0),
            ({"timeout": {"execution": 1000}}, 90, 5.0),
        ]

        for entry, maximum, expected in cases:
            with self.subTest(entry=entry, maximum=maximum):
                self.assertAlmostEqual(
                    self.mcp._timeout_for(entry, maximum), expected, places=3
                )

    def test_missing_or_empty_config_uses_servers_layout_without_opencode_probe(self):
        empty_path = self.root / "kein-opencode"
        empty_path.mkdir()
        with mock.patch.dict(os.environ, {"PATH": str(empty_path)}, clear=False):
            for index, content in enumerate((None, "")):
                if self.config.exists():
                    self.config.unlink()
                if content is not None:
                    self.write(content)
                name = "neu-%d" % index
                self.mcp.save(
                    "global", name, {"type": "local", "command": ["echo"]}
                )
                data = self.mcp.jsonc_loads(self.read())
                self.assertEqual(list(data["mcp"]["servers"]), [name])


class ConfigFileSelectionTest(McpConfigTestCase):
    def test_file_priority_matches_opencode_mcp_add(self):
        json_file = self.write('{"mcp": {"servers": {}}}\n', self.config)
        jsonc_file = self.write(
            '{"mcp": {"servers": {"jsonc": {"type": "local", "command": ["echo"]}}}}\n',
            self.config_dir / "opencode.jsonc",
        )
        self.assertEqual(self.mcp.cfg_path("global"), str(json_file))
        self.assertEqual(self.mcp.load("global")[0], str(json_file))

        json_file.unlink()
        self.assertEqual(self.mcp.cfg_path("global"), str(jsonc_file))

        jsonc_file.unlink()
        nested = self.write(
            '{"mcp": {"servers": {"nested": {"type": "local", "command": ["echo"]}}}}\n',
            self.config_dir / ".opencode" / "opencode.json",
        )
        self.assertEqual(self.mcp.cfg_path("global"), str(nested))
        self.assertEqual(list(self.mcp.load("global")[4]), ["nested"])

        nested.unlink()
        self.assertEqual(self.mcp.cfg_path("global"), str(self.config))

    def test_project_falls_back_to_the_dot_opencode_directory(self):
        nested = self.write(
            '{"mcp": {"servers": {"p": {"type": "local", "command": ["echo"]}}}}\n',
            self.project / ".opencode" / "opencode.json",
        )

        self.assertEqual(self.mcp.cfg_path("projekt"), str(nested))
        self.assertEqual(list(self.mcp.load("projekt")[4]), ["p"])

    def test_global_and_project_configurations_are_edited_separately(self):
        project_config = self.write(
            '{"mcp": {"servers": {"p": {"type": "local", "command": ["echo", "p"]}}}}\n',
            self.project / "opencode.json",
        )
        self.write(
            '{"mcp": {"servers": {"g": {"type": "local", "command": ["echo", "g"]}}}}\n'
        )

        self.mcp.save("global", "neu", {"type": "local", "command": ["echo", "neu"]})
        global_data = self.mcp.jsonc_loads(self.read())
        project_data = self.mcp.jsonc_loads(self.read(project_config))
        self.assertEqual(sorted(global_data["mcp"]["servers"]), ["g", "neu"])
        self.assertEqual(list(project_data["mcp"]["servers"]), ["p"])

        self.mcp.save(
            "projekt", "neu2", {"type": "local", "command": ["echo", "neu2"]}
        )
        global_data = self.mcp.jsonc_loads(self.read())
        project_data = self.mcp.jsonc_loads(self.read(project_config))
        self.assertEqual(sorted(global_data["mcp"]["servers"]), ["g", "neu"])
        self.assertEqual(sorted(project_data["mcp"]["servers"]), ["neu2", "p"])

        rows = self.mcp.list_all()
        by_scope = {(row["scope"], row["name"]): row for row in rows if "name" in row}
        self.assertEqual(by_scope[("global", "neu")]["path"], str(self.config))
        self.assertEqual(by_scope[("projekt", "neu2")]["path"], str(project_config))

    def test_backups_of_base_and_nested_files_use_distinct_labels(self):
        base = self.write('{"mcp": {"servers": {}}}\n', self.config)
        nested = self.write(
            '{"mcp": {"servers": {}}}\n',
            self.config_dir / ".opencode" / "opencode.json",
        )
        base_label = self.mcp.backup_label("global", str(base))
        nested_label = self.mcp.backup_label("global", str(nested))
        self.assertNotEqual(base_label, nested_label)

        base.unlink()
        self.mcp.save("global", "n", {"type": "local", "command": ["echo"]})

        rows = self.mcp.backups("global")
        self.assertEqual(len(rows), 1)
        self.assertIn(".opencode_opencode", rows[0])
        self.assertEqual(
            self.mcp.vibe_storage.list_backups(self.mcp.backup_dir(), label=base_label),
            [],
        )


class RenameTest(McpConfigTestCase):
    def setUp(self):
        super().setUp()
        self.write(
            '{"mcp": {"servers": {'
            '"a": {"type": "local", "command": ["echo", "a"]},'
            '"b": {"type": "local", "command": ["echo", "b"]}}}}\n'
        )

    def test_rename_to_an_existing_name_is_rejected_without_changes(self):
        before = self.read()

        with self.assertRaises(ValueError) as raised:
            self.mcp.save(
                "global",
                "b",
                {"type": "local", "command": ["echo", "a"]},
                old_name="a",
            )

        self.assertIn("existiert schon", str(raised.exception))
        self.assertEqual(self.read(), before)

    def test_rename_of_a_missing_server_is_rejected(self):
        before = self.read()

        with self.assertRaises(ValueError) as raised:
            self.mcp.save(
                "global",
                "neu",
                {"type": "local", "command": ["echo"]},
                old_name="fehlt",
            )

        self.assertIn("nicht gefunden", str(raised.exception))
        self.assertEqual(self.read(), before)

    def test_rename_moves_the_entry(self):
        self.mcp.save(
            "global", "neu", {"type": "local", "command": ["echo", "a"]}, old_name="a"
        )

        servers = self.mcp.load("global")[4]
        self.assertEqual(sorted(servers), ["b", "neu"])
        self.assertEqual(servers["neu"]["command"], ["echo", "a"])


class SecretMaskingTest(McpConfigTestCase):
    def test_masked_secrets_are_restored_when_other_parts_change(self):
        self.write(
            '{"mcp": {"servers": {"remote": {'
            '"type": "remote",'
            '"url": "https://example.test/mcp?token=abc123&mode=read",'
            '"headers": {"Authorization": "Bearer topsecret"},'
            '"environment": {"API_KEY": "envsecret"}}}}}\n'
        )

        masked = self.mcp.get_entry("global", "remote")["entry"]
        self.assertEqual(masked["url"], "https://example.test/mcp?token=***&mode=read")
        self.assertEqual(masked["headers"]["Authorization"], "***")
        self.assertEqual(masked["environment"]["API_KEY"], "***")

        self.mcp.save(
            "global",
            "remote",
            {
                "type": "remote",
                "url": "https://example.test/mcp?token=***&mode=write",
                "headers": {"Authorization": "***"},
                "environment": {"API_KEY": "***"},
            },
        )

        saved = self.mcp.load("global")[4]["remote"]
        self.assertEqual(
            saved["url"], "https://example.test/mcp?token=abc123&mode=write"
        )
        self.assertEqual(saved["headers"]["Authorization"], "Bearer topsecret")
        self.assertEqual(saved["environment"]["API_KEY"], "envsecret")

    def test_masked_secret_without_original_is_rejected(self):
        self.write(
            '{"mcp": {"servers": {"remote": {'
            '"type": "remote", "url": "https://example.test/mcp"}}}}\n'
        )

        before = self.read()
        with self.assertRaises(ValueError) as raised:
            self.mcp.save(
                "global",
                "remote",
                {
                    "type": "remote",
                    "url": "https://example.test/mcp?token=***",
                },
            )
        self.assertIn("nicht wiederhergestellt", str(raised.exception))
        self.assertEqual(self.read(), before)

        with self.assertRaises(ValueError) as raised:
            self.mcp.save(
                "global",
                "remote",
                {
                    "type": "remote",
                    "url": "https://example.test/mcp",
                    "headers": {"Authorization": "***"},
                },
            )
        self.assertIn("nicht wiederhergestellt", str(raised.exception))
        self.assertEqual(self.read(), before)

    def test_masked_oauth_client_secret_is_restored(self):
        self.write(
            '{"mcp": {"servers": {"remote": {'
            '"type": "remote", "url": "https://example.test/mcp",'
            '"oauth": {"clientId": "id", "clientSecret": "s3cret"}}}}}\n'
        )

        masked = self.mcp.get_entry("global", "remote")["entry"]
        self.assertEqual(masked["oauth"]["clientSecret"], "***")

        self.mcp.save(
            "global",
            "remote",
            {
                "type": "remote",
                "url": "https://example.test/mcp",
                "oauth": {"clientId": "id2", "clientSecret": "***"},
            },
        )

        saved = self.mcp.load("global")[4]["remote"]
        self.assertEqual(saved["oauth"]["clientId"], "id2")
        self.assertEqual(saved["oauth"]["clientSecret"], "s3cret")

    def test_duplicate_secret_url_parameters_are_not_silently_rewritten(self):
        self.write(
            '{"mcp": {"servers": {"remote": {'
            '"type": "remote",'
            '"url": "https://example.test/mcp?token=A&token=B"}}}}\n'
        )
        before = self.read()

        with self.assertRaises(ValueError) as raised:
            self.mcp.save(
                "global",
                "remote",
                {
                    "type": "remote",
                    "url": "https://example.test/mcp?token=***&token=***",
                },
            )
        self.assertIn("nicht wiederhergestellt", str(raised.exception))
        self.assertEqual(self.read(), before)

        with self.assertRaises(ValueError) as raised:
            self.mcp.save(
                "global",
                "remote",
                {"type": "remote", "url": "https://example.test/mcp?token=***"},
            )
        self.assertIn("nicht wiederhergestellt", str(raised.exception))
        self.assertEqual(self.read(), before)

    def test_environment_placeholders_are_not_masked(self):
        masked = self.mcp.mask_entry(
            {
                "type": "remote",
                "url": "https://example.test/mcp?token={env:TOKEN}&key=abc",
            }
        )

        self.assertEqual(
            masked["url"], "https://example.test/mcp?token={env:TOKEN}&key=***"
        )

    def test_literal_mask_outside_a_secret_parameter_is_kept(self):
        self.write(
            '{"mcp": {"servers": {"remote": {'
            '"type": "remote", "url": "https://example.test/***/mcp"}}}}\n'
        )

        self.mcp.save(
            "global",
            "remote",
            {"type": "remote", "url": "https://example.test/***/mcp"},
        )

        saved = self.mcp.load("global")[4]["remote"]
        self.assertEqual(saved["url"], "https://example.test/***/mcp")

    def test_parameter_names_are_matched_as_whole_words(self):
        masked = self.mcp.mask_entry(
            {
                "type": "remote",
                "url": "https://example.test/mcp?oauth=public&token=abc",
            }
        )

        self.assertEqual(
            masked["url"], "https://example.test/mcp?oauth=public&token=***"
        )


if __name__ == "__main__":
    unittest.main()
