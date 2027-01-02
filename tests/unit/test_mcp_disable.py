"""Läufer-Grenze für deaktivierte MCP-Server (GH-224).

Geprüft wird die versionunabhängige Erkennung eines deaktivierten Servers in
einer opencode-Konfiguration sowie die Läufer-Entscheidung, dafür keinen
bereits laufenden gemeinsamen opencode-Server wiederzuverwenden.

Alle Konfigurationen liegen in temporären HOME-/VIBE-Verzeichnissen. Es werden
keine echten MCP-Server, opencode-Dienste, Netzverbindungen oder Modelle
aufgerufen.
"""
import importlib.machinery
import importlib.util
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock
from tests.unit.fixture_support import cleanup_temporary

REPO = Path(__file__).resolve().parents[2]
SRC = REPO / "src"
MCP = SRC / "vibe" / "vibe_mcp.py"
RUNNER = SRC / "vibe" / "vibe_runner.py"

sys.path.insert(0, str(Path(__file__).resolve().parent))
import runner_support as support  # noqa: E402

LOCAL = {"type": "local", "command": ["echo"]}
REMOTE = {"type": "remote", "url": "https://example.test/mcp"}


def load_module(path, name):
    loader = importlib.machinery.SourceFileLoader(name, str(path))
    spec = importlib.util.spec_from_loader(loader.name, loader)
    module = importlib.util.module_from_spec(spec)
    # Dataclasses lösen ``sys.modules[cls.__module__]`` auf; das Modul muss
    # deshalb vor dem Ausführen registriert sein.
    sys.modules[loader.name] = module
    loader.exec_module(module)
    return module


class DisabledConfigFixture(unittest.TestCase):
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
        self.emptybin = self.root / "emptybin"
        self.emptybin.mkdir()
        self.env = mock.patch.dict(
            os.environ,
            {
                "HOME": str(self.home),
                "VIBE": str(self.vibe_root),
                "VIBE_NO_CONTAINER": "1",
                "PATH": str(self.emptybin),
                "OPENCODE_CONFIG_CONTENT": "",
            },
        )
        self.env.start()
        self.addCleanup(self.env.stop)
        self.addCleanup(cleanup_temporary, self.tmp)
        if str(SRC) not in sys.path:
            sys.path.insert(0, str(SRC))
        self.mcp = load_module(MCP, "vibe_mcp_disable_under_test")

    def global_base(self):
        return self.home / ".config" / "opencode"

    def write_config(self, base, entries, layout="servers", filename="opencode.json"):
        path = Path(base) / filename
        path.parent.mkdir(parents=True, exist_ok=True)
        data = {"mcp": {"servers": entries}} if layout == "servers" else {"mcp": entries}
        path.write_text(json.dumps(data), encoding="utf-8")
        return path

    def write_raw_config(self, base, text, filename="opencode.json"):
        path = Path(base) / filename
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        return path


class DisabledInBaseTest(DisabledConfigFixture):
    def test_reports_both_disabled_markers_in_servers_layout(self):
        self.write_config(
            self.global_base(),
            {
                "z-off": dict(LOCAL, disabled=True),
                "a-off": dict(REMOTE, enabled=False),
                "b-both": dict(LOCAL, enabled=False, disabled=True),
                "on": dict(LOCAL),
                "explicit-on": dict(LOCAL, disabled=False),
            },
        )

        self.assertEqual(
            self.mcp.disabled_in_base(str(self.global_base())),
            ["a-off", "b-both", "z-off"],
        )

    def test_detects_disabled_servers_in_classic_layout(self):
        self.write_config(
            self.project,
            {
                "off-disabled": dict(LOCAL, disabled=True),
                "off-enabled": dict(REMOTE, enabled=False),
                "on": dict(LOCAL),
            },
            layout="classic",
        )

        self.assertEqual(
            self.mcp.disabled_in_base(str(self.project)),
            ["off-disabled", "off-enabled"],
        )

    def test_uses_the_first_existing_configuration_candidate(self):
        root = self.write_config(
            self.global_base(), {"root-off": dict(LOCAL, disabled=True)}
        )
        self.write_config(
            self.global_base(),
            {"nested-off": dict(LOCAL, disabled=True)},
            filename=".opencode/opencode.json",
        )

        self.assertEqual(
            self.mcp.disabled_in_base(str(self.global_base())), ["root-off"]
        )

        root.unlink()
        self.assertEqual(
            self.mcp.disabled_in_base(str(self.global_base())), ["nested-off"]
        )

    def test_invalid_or_unreadable_configuration_returns_empty(self):
        for text in (
            "{ kaputt",
            '{"mcp": "kaputt"}',
            '{"mcp": {"servers": "kein Objekt"}}',
        ):
            with self.subTest(config=text):
                path = self.write_raw_config(self.global_base(), text)
                self.assertEqual(self.mcp.disabled_in_base(str(self.global_base())), [])
                path.unlink()

    def test_missing_configuration_returns_empty(self):
        self.assertEqual(self.mcp.disabled_in_base(str(self.global_base())), [])
        self.assertEqual(self.mcp.disabled_in_base(str(self.project)), [])


class RunnerDisabledMcpPreferenceTest(DisabledConfigFixture):
    """Der Läufer sperrt deaktivierte Server mit Stubs und meidet den gemeinsamen Server."""

    def setUp(self):
        super().setUp()
        self.runner = load_module(RUNNER, "vibe_runner_disable_under_test")
        self.config = support.runner_config(
            self.runner,
            project=str(self.project),
            vibe_root=str(self.vibe_root),
            runtime=str(self.root / "runtime"),
            log=str(self.root / "runtime" / "projekt.log"),
        )

    def prefer_private_server(self):
        return self.runner._disabled_mcp_requires_private_server(self.config)

    def disabled_stubs(self):
        return self.runner._mcp_disabled_stubs(self.config)

    def test_preference_is_false_without_disabled_servers(self):
        self.write_config(self.global_base(), {"g-on": dict(LOCAL)})
        self.write_config(self.project, {"p-on": dict(REMOTE)})

        self.assertIs(self.prefer_private_server(), False)

    def test_preference_is_false_when_configurations_are_missing(self):
        self.assertIs(self.prefer_private_server(), False)

    def test_preference_is_true_with_a_disabled_global_server(self):
        self.write_config(self.global_base(), {"g-off": dict(LOCAL, disabled=True)})
        self.write_config(self.project, {"p-on": dict(LOCAL)})

        self.assertIs(self.prefer_private_server(), True)

    def test_preference_is_true_with_a_disabled_project_server(self):
        self.write_config(self.global_base(), {"g-on": dict(LOCAL)})
        self.write_config(
            self.project,
            {"p-off": dict(REMOTE, enabled=False)},
            layout="classic",
        )

        self.assertIs(self.prefer_private_server(), True)

    def test_preference_is_true_with_a_disabled_inline_entry(self):
        inline = {
            "mcp": {
                "servers": {"inline-off": dict(LOCAL, enabled=False, disabled=True)}
            }
        }
        with mock.patch.dict(
            os.environ, {"OPENCODE_CONFIG_CONTENT": json.dumps(inline)}
        ):
            self.assertIs(self.prefer_private_server(), True)

    def test_stubs_replace_a_disabled_local_server_without_copying_secrets(self):
        self.write_config(
            self.global_base(),
            {
                "bash-off": {
                    "type": "local",
                    "command": ["bash", "-lc", "echo s3cret"],
                    "environment": {"TOKEN": "s3cret"},
                    "enabled": False,
                    "disabled": True,
                }
            },
        )

        stubs = self.disabled_stubs()

        self.assertEqual(
            stubs,
            {
                "bash-off": {
                    "type": "local",
                    "command": ["/bin/false"],
                    "enabled": False,
                    "disabled": True,
                }
            },
        )
        self.assertNotIn("environment", stubs["bash-off"])
        self.assertNotIn("headers", stubs["bash-off"])

    def test_stubs_replace_a_disabled_remote_server_without_copying_secrets(self):
        self.write_config(
            self.project,
            {
                "web-off": {
                    "type": "remote",
                    "url": "https://user:s3cret@example.test/mcp?token=s3cret",
                    "headers": {"Authorization": "Bearer s3cret"},
                    "environment": {"TOKEN": "s3cret"},
                    "enabled": False,
                }
            },
            layout="classic",
        )

        stubs = self.disabled_stubs()

        self.assertEqual(
            stubs,
            {
                "web-off": {
                    "type": "remote",
                    "url": "http://127.0.0.1:1/",
                    "enabled": False,
                    "disabled": True,
                }
            },
        )
        self.assertNotIn("headers", stubs["web-off"])
        self.assertNotIn("environment", stubs["web-off"])

    def test_stubs_include_disabled_inline_entries(self):
        inline = {
            "mcp": {
                "servers": {
                    "inline-off": {
                        "type": "local",
                        "command": ["echo", "s3cret"],
                        "disabled": True,
                    }
                }
            }
        }
        with mock.patch.dict(
            os.environ, {"OPENCODE_CONFIG_CONTENT": json.dumps(inline)}
        ):
            stubs = self.disabled_stubs()

        self.assertEqual(
            stubs,
            {
                "inline-off": {
                    "type": "local",
                    "command": ["/bin/false"],
                    "enabled": False,
                    "disabled": True,
                }
            },
        )

    def test_active_inline_entry_does_not_reenable_a_disk_disabled_server(self):
        self.write_config(
            self.global_base(),
            {"g-off": dict(LOCAL, disabled=True, enabled=False)},
        )
        inline = {
            "mcp": {
                "servers": {"g-off": dict(LOCAL, enabled=True, disabled=False)}
            }
        }

        with mock.patch.dict(
            os.environ, {"OPENCODE_CONFIG_CONTENT": json.dumps(inline)}
        ):
            self.assertEqual(
                self.disabled_stubs(),
                {
                    "g-off": {
                        "type": "local",
                        "command": ["/bin/false"],
                        "enabled": False,
                        "disabled": True,
                    }
                },
            )
            self.assertIs(self.prefer_private_server(), True)

    def test_active_inline_entry_alone_needs_no_stub(self):
        self.write_config(self.global_base(), {"g-on": dict(LOCAL)})
        inline = {
            "mcp": {
                "servers": {"inline-on": dict(LOCAL, enabled=True, disabled=False)}
            }
        }

        with mock.patch.dict(
            os.environ, {"OPENCODE_CONFIG_CONTENT": json.dumps(inline)}
        ):
            self.assertEqual(self.disabled_stubs(), {})
            self.assertIs(self.prefer_private_server(), False)

    def test_only_disabled_servers_get_a_stub(self):
        self.write_config(
            self.global_base(), {"g-on": dict(LOCAL), "g-off": dict(LOCAL, enabled=False)}
        )
        self.write_config(
            self.project, {"p-on": dict(REMOTE), "p-off": dict(REMOTE, disabled=False)}
        )

        self.assertEqual(
            self.disabled_stubs(),
            {
                "g-off": {
                    "type": "local",
                    "command": ["/bin/false"],
                    "enabled": False,
                    "disabled": True,
                }
            },
        )

    def prepare_stub_failure(self, error):
        """Patcht die Stub-Ermittlung und legt das Laufprotokoll an."""
        Path(self.config.log).parent.mkdir(parents=True, exist_ok=True)
        Path(self.config.log).unlink(missing_ok=True)
        patcher = mock.patch.object(
            self.runner.vibe_opencode,
            "mcp_disabled_stubs",
            side_effect=error,
        )
        patcher.start()
        self.addCleanup(patcher.stop)

    def stub_failure_log(self):
        path = Path(self.config.log)
        return path.read_text(encoding="utf-8", errors="replace") if path.is_file() else ""

    def assert_stub_failure_returns_empty_and_logs(self, error):
        """Die Stub-Ermittlung bleibt best effort und hinterlässt eine Logzeile."""
        self.prepare_stub_failure(error)

        self.assertEqual(self.disabled_stubs(), {})

        text = self.stub_failure_log()
        self.assertIn(
            "MCP-Stubs", text,
            "Der Fehler der MCP-Stub-Ermittlung fehlt im Laufprotokoll: "
            + repr(text))
        self.assertIn(
            str(error), text,
            "Der Fehlertext fehlt im Laufprotokoll: " + repr(text))

    def test_stub_lookup_oserror_returns_empty_and_is_logged(self):
        """OSError bei der Stub-Ermittlung liefert ``{}`` und eine Logzeile.

        Vorbedingung: ``vibe_opencode.mcp_disabled_stubs`` wirft ``OSError``.
        Aktion: Der Läufer ermittelt die MCP-Stubs.
        Erwartung: Rückgabe ``{}``, keine Ausnahme, config.log nennt den Fehler.
        Fehlerfall: Eine unlesbare Konfiguration verhindert den Agentenlauf
        oder bleibt lautlos.
        """
        self.assert_stub_failure_returns_empty_and_logs(
            OSError("MCP-Konfiguration unlesbar"))

    def test_stub_lookup_value_error_returns_empty_and_is_logged(self):
        """ValueError bei der Stub-Ermittlung liefert ``{}`` und eine Logzeile.

        Vorbedingung: ``vibe_opencode.mcp_disabled_stubs`` wirft ``ValueError``.
        Aktion: Der Läufer ermittelt die MCP-Stubs.
        Erwartung: Rückgabe ``{}``, keine Ausnahme, config.log nennt den Fehler.
        Fehlerfall: Eine kaputte Konfiguration verhindert den Agentenlauf
        oder bleibt lautlos.
        """
        self.assert_stub_failure_returns_empty_and_logs(
            ValueError("MCP-Konfiguration ist kein Objekt"))


if __name__ == "__main__":
    unittest.main()
