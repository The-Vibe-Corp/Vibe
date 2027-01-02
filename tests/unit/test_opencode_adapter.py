"""Tests für den versionsunabhängigen opencode-Adapter.

Vibe bindet sich an keine opencode-Zielversion mehr: Es gibt keine geprüften
Profile, keine Versionsermittlung und keine "nicht geprüft"-Hinweise. Der
Adapter kapselt nur noch die stabilen CLI-Fakten, die Vibe tatsächlich nutzt:

* Modelllisting über ``opencode models --standalone``; Fehlercode,
  Zeitüberschreitung, fehlendes Programm und unerwartete Ausgabe werden als
  Fehler gemeldet, leere Ausgabe ist eine gültige leere Liste.
* Der Serverstartbefehl ist ein reiner, validierter Argumentbaukasten ohne
  Versionsprüfung.
* Agentenregeln (Verzeichnis, Pflichtfelder, Modi) sind feste Konstanten.
* Das MCP-Schema wird ausschließlich aus der vorhandenen Konfiguration
  erkannt. Eine leere oder fehlende Konfiguration verwendet ``mcp.servers``;
  gemischte oder unbekannte Strukturen werden nicht beschrieben.
* Die installierte opencode-Version darf für Diagnosen angezeigt werden, ist
  aber keine Voraussetzung für Modelle, Serverstart, MCP-Schreiben oder
  Agentenspeichern.

Alle externen Aufrufe laufen gegen Fixtures oder Attrappen in temporären
Verzeichnissen. Es werden keine echten Modellaufrufe, MCP-Server oder
opencode-Dienste gestartet. Das echte Dashboard wird als isolierter Prozess
auf freiem Port gestartet; geprüft werden die tatsächlichen HTTP-Antworten,
kein Browser.
"""
import http.client
import importlib.machinery
import importlib.util
import io
import json
import os
import signal
import socket
import stat
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from tests.unit.package_support import load_cli_surface
from tests.unit.fixture_support import cleanup_temporary

REPO = Path(__file__).resolve().parents[2]
BIN = REPO / "bin"
SRC = REPO / "src"
PKG = SRC / "vibe"
ADAPTER = PKG / "vibe_opencode.py"
CLI = BIN / "vibe"
MCP = PKG / "vibe_mcp.py"
WEB = BIN / "vibe-web.py"


def load_module(path, name):
    loader = importlib.machinery.SourceFileLoader(name, str(path))
    spec = importlib.util.spec_from_loader(loader.name, loader)
    module = importlib.util.module_from_spec(spec)
    loader.exec_module(module)
    return module


def fake_runner(models_output="", models_rc=0):
    """Attrappe für den Prozessstart: beantwortet nur ``models``.

    Jeder andere Aufruf, insbesondere ``--version``, gilt als Fehler. So
    belegt die Aufrufliste, dass das Modelllisting ohne Versionsprüfung läuft.
    """
    calls = []

    def runner(argv, timeout=15):
        calls.append(list(argv))
        if "models" in argv:
            return models_rc, models_output
        return 2, "unerwarteter Aufruf: " + " ".join(argv)

    runner.calls = calls
    return runner


def write_fake_opencode(directory, version="opencode v2.1.4", models="opencode/model-a\n"):
    """Schreibt eine ausführbare opencode-Attrappe in ein temporäres Verzeichnis."""
    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / "opencode"
    path.write_text(
        "#!/usr/bin/env bash\n"
        "if [ \"$1\" = \"--version\" ]; then\n"
        f"  printf '%b\\n' {version!r}\n"
        "  exit 0\n"
        "fi\n"
        "if [ \"$1\" = \"models\" ]; then\n"
        f"  printf '%b' {models!r}\n"
        "  exit 0\n"
        "fi\n"
        "echo 'unerwarteter Aufruf' >&2\n"
        "exit 2\n",
        encoding="utf-8",
    )
    path.chmod(path.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
    return path


def free_port():
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


class AdapterTestCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.adapter = load_module(ADAPTER, "vibe_opencode_under_test")

    def tearDown(self):
        cleanup_temporary(self.tmp)


class ModelListingTest(AdapterTestCase):
    def test_models_are_read_from_the_fixed_command(self):
        runner = fake_runner(models_output="opencode/model-a\nprovider/model-b\n")

        result = self.adapter.list_models(runner=runner)

        self.assertTrue(result["ok"], result)
        self.assertEqual(result["models"], ["opencode/model-a", "provider/model-b"])
        self.assertEqual(result["warning"], "")
        self.assertEqual(runner.calls, [["opencode", "models", "--standalone"]])

    def test_custom_binary_is_used(self):
        runner = fake_runner(models_output="opencode/model-a\n")

        result = self.adapter.list_models(binary="mein-opencode", runner=runner)

        self.assertTrue(result["ok"], result)
        self.assertEqual(runner.calls, [["mein-opencode", "models", "--standalone"]])

    def test_result_has_no_version_status(self):
        result = self.adapter.list_models(
            runner=fake_runner(models_output="opencode/model-a\n")
        )

        self.assertNotIn("version", result)
        self.assertEqual(result["warning"], "")

    def test_unexpected_output_is_an_error_not_an_empty_success(self):
        result = self.adapter.list_models(
            runner=fake_runner(models_output="Keine Modelle verfügbar\n")
        )

        self.assertFalse(result["ok"])
        self.assertEqual(result["models"], [])
        self.assertIn("nicht erkannt", result["error"])

    def test_empty_output_is_a_valid_empty_list(self):
        result = self.adapter.list_models(runner=fake_runner(models_output=""))

        self.assertTrue(result["ok"], result)
        self.assertEqual(result["models"], [])

    def test_error_exit_code_is_reported(self):
        result = self.adapter.list_models(
            runner=fake_runner(
                models_output="Error: Dienst belegt\n",
                models_rc=1,
            )
        )

        self.assertFalse(result["ok"])
        self.assertIn("Exit 1", result["error"])
        self.assertIn("Dienst belegt", result["error"])

    def test_missing_binary_is_reported_without_a_version_call(self):
        runner = fake_runner("Programm nicht gefunden: opencode", 127)

        result = self.adapter.list_models(runner=runner)

        self.assertFalse(result["ok"])
        self.assertIn("nicht gefunden", result["error"])
        self.assertEqual(runner.calls, [["opencode", "models", "--standalone"]])

    def test_timeout_is_reported(self):
        result = self.adapter.list_models(
            runner=fake_runner(
                models_output="Zeitüberschreitung nach 30 s: opencode",
                models_rc=124,
            )
        )

        self.assertFalse(result["ok"])
        self.assertIn("Zeit", result["error"])


class RunCommandGroupTest(AdapterTestCase):
    """``run_command`` mit ``isolate_group`` beendet bei Timeout die Gruppe."""

    def test_isolated_timeout_returns_124_without_waiting_for_the_child(self):
        started = time.monotonic()
        code, output = self.adapter.run_command(
            [sys.executable, "-c", "import time; time.sleep(30)"],
            timeout=0.2,
            stdin=subprocess.DEVNULL,
            isolate_group=True,
        )
        elapsed = time.monotonic() - started

        self.assertEqual(code, 124, output)
        self.assertIn("Zeitüberschreitung nach 0.2 s", output)
        self.assertLess(elapsed, 5, "Timeout muss weit vor den 30 s der Attrappe greifen")

    def test_isolated_timeout_kills_the_background_child_of_the_command(self):
        pid_file = self.root / "background.pid"
        script = 'sleep 30 & child=$!; printf "%s" "$child" > "$1"; wait "$child"'
        started = time.monotonic()
        code, output = self.adapter.run_command(
            ["/bin/bash", "-c", script, "bash", str(pid_file)],
            timeout=1,
            stdin=subprocess.DEVNULL,
            isolate_group=True,
        )
        elapsed = time.monotonic() - started

        self.assertEqual(code, 124, output)
        self.assertLess(elapsed, 10, "Gruppen-Timeout muss weit vor den 30 s greifen")
        self.assertTrue(
            pid_file.exists(), "Hintergrundkind hat seine PID nicht geschrieben"
        )
        child_pid = int(pid_file.read_text(encoding="utf-8"))

        def kill_child():
            try:
                os.kill(child_pid, signal.SIGKILL)
            except OSError:
                pass

        self.addCleanup(kill_child)

        def still_running():
            try:
                os.kill(child_pid, 0)
            except ProcessLookupError:
                return False
            except PermissionError:
                return True
            stat_file = Path("/proc/%d/stat" % child_pid)
            if stat_file.exists():
                state = stat_file.read_text(encoding="utf-8").rsplit(")", 1)[-1].split()
                return not (state and state[0] == "Z")
            return True

        deadline = time.monotonic() + 5
        while still_running():
            if time.monotonic() >= deadline:
                self.fail(
                    "Hintergrundkind %d läuft nach dem Gruppen-Timeout noch" % child_pid
                )
            time.sleep(0.05)

    def test_isolated_timeout_sends_sigkill_to_the_process_group(self):
        fake = mock.Mock()
        fake.pid = 424242
        fake.stdout = io.StringIO()
        fake.stderr = io.StringIO()
        fake.communicate.side_effect = subprocess.TimeoutExpired(
            cmd=["fiktiv-programm"], timeout=0.2
        )
        fake.wait.return_value = -signal.SIGKILL

        with mock.patch.object(
            self.adapter.subprocess, "Popen", return_value=fake
        ) as popen, mock.patch.object(self.adapter.os, "killpg") as killpg:
            code, output = self.adapter.run_command(
                ["fiktiv-programm"],
                timeout=0.2,
                stdin=subprocess.DEVNULL,
                isolate_group=True,
            )

        self.assertEqual(code, 124, output)
        self.assertIn("Zeitüberschreitung nach 0.2 s: fiktiv-programm", output)
        popen.assert_called_once_with(
            ["fiktiv-programm"],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            env=None,
            start_new_session=True,
        )
        fake.communicate.assert_called_once_with(timeout=0.2)
        killpg.assert_called_once_with(fake.pid, signal.SIGKILL)
        fake.wait.assert_called_once_with(timeout=1)
        fake.kill.assert_not_called()
        self.assertTrue(fake.stdout.closed)
        self.assertTrue(fake.stderr.closed)

    def test_isolated_command_gives_the_child_devnull_stdin(self):
        code, output = self.adapter.run_command(
            [
                sys.executable,
                "-c",
                "import sys; print('stdin:' + repr(sys.stdin.read()))",
            ],
            timeout=5,
            stdin=subprocess.DEVNULL,
            isolate_group=True,
        )

        self.assertEqual((code, output), (0, "stdin:''"))


class ServerCommandTest(AdapterTestCase):
    def test_server_command_uses_the_fixed_subcommand_and_argument_list(self):
        command = self.adapter.server_command(4096)

        self.assertEqual(
            command,
            ["opencode", "serve", "--hostname", "127.0.0.1", "--port", "4096"],
        )

    def test_custom_host_and_binary_are_used(self):
        command = self.adapter.server_command(
            4096, host="0.0.0.0", binary="mein-opencode"
        )

        self.assertEqual(
            command,
            ["mein-opencode", "serve", "--hostname", "0.0.0.0", "--port", "4096"],
        )

    def test_server_command_does_not_probe_or_require_a_version(self):
        with mock.patch.object(
            self.adapter,
            "run_command",
            side_effect=AssertionError("server_command darf keine Version prüfen"),
        ):
            command = self.adapter.server_command(4096)

        self.assertEqual(command[0:2], ["opencode", "serve"])

    def test_invalid_port_is_rejected(self):
        for port in (0, -1, 65536, "4096"):
            with self.subTest(port=port):
                with self.assertRaises(ValueError):
                    self.adapter.server_command(port)

    def test_invalid_host_is_rejected(self):
        for host in ("", "mit leerzeichen", None):
            with self.subTest(host=host):
                with self.assertRaises(ValueError):
                    self.adapter.server_command(4096, host=host)


class AgentRulesTest(AdapterTestCase):
    def test_project_agent_directory_is_fixed(self):
        self.assertEqual(
            self.adapter.agent_directory("/projekt"),
            os.path.join("/projekt", ".opencode", "agents"),
        )

    def test_valid_frontmatter_and_prompt_are_accepted_for_all_fixed_modes(self):
        for mode in ("primary", "subagent", "all"):
            with self.subTest(mode=mode):
                self.adapter.validate_agent(
                    {"description": "Prüft Änderungen", "mode": mode}, "Prompt.\n"
                )

    def test_missing_description_is_rejected(self):
        with self.assertRaises(ValueError) as raised:
            self.adapter.validate_agent({"mode": "all"}, "Prompt.\n")

        self.assertIn("description", str(raised.exception))

    def test_unknown_mode_is_rejected(self):
        with self.assertRaises(ValueError) as raised:
            self.adapter.validate_agent(
                {"description": "Prüft", "mode": "irgendwas"}, "Prompt.\n"
            )

        self.assertIn("mode", str(raised.exception))

    def test_empty_prompt_is_rejected(self):
        with self.assertRaises(ValueError) as raised:
            self.adapter.validate_agent({"description": "Prüft"}, "   \n")

        self.assertIn("Prompt", str(raised.exception))


class McpLayoutTest(AdapterTestCase):
    def test_servers_layout_is_detected_from_the_configuration(self):
        config = {"mcp": {"servers": {"alt": {"type": "local", "command": ["echo"]}}}}

        result = self.adapter.detect_mcp_layout(config)

        self.assertEqual(result["layout"], self.adapter.LAYOUT_SERVERS)
        self.assertEqual(list(result["servers"]), ["alt"])
        self.assertEqual(result["source"], "config")

    def test_classic_layout_is_detected_from_the_configuration(self):
        config = {"mcp": {"alt": {"type": "local", "command": ["echo"]}}}

        result = self.adapter.detect_mcp_layout(config)

        self.assertEqual(result["layout"], self.adapter.LAYOUT_CLASSIC)
        self.assertEqual(list(result["servers"]), ["alt"])
        self.assertEqual(result["source"], "config")

    def test_mixed_classic_block_is_not_treated_as_writable_classic(self):
        config = {
            "mcp": {
                "alt": {"type": "local", "command": ["echo"]},
                "unbekannt": {"etwas": "anderes"},
            }
        }

        result = self.adapter.detect_mcp_layout(config)

        self.assertEqual(result["layout"], self.adapter.LAYOUT_UNKNOWN)
        self.assertEqual(result["servers"], {})

    def test_unknown_mcp_shape_is_not_interpreted_as_servers(self):
        config = {"mcp": {"unbekannt": {"etwas": "anderes"}}}

        result = self.adapter.detect_mcp_layout(config)

        self.assertEqual(result["layout"], self.adapter.LAYOUT_UNKNOWN)
        self.assertEqual(result["servers"], {})

    def test_non_object_mcp_block_is_unknown(self):
        for value in ([], "x", 5, True):
            with self.subTest(value=value):
                result = self.adapter.detect_mcp_layout({"mcp": value})

                self.assertEqual(result["layout"], self.adapter.LAYOUT_UNKNOWN)
                self.assertEqual(result["servers"], {})

    def test_empty_config_defaults_to_servers_without_probing(self):
        with mock.patch.object(
            self.adapter,
            "run_command",
            side_effect=AssertionError("Layout-Erkennung darf keine Version prüfen"),
        ):
            result = self.adapter.detect_mcp_layout({})

        self.assertEqual(result["layout"], self.adapter.LAYOUT_SERVERS)
        self.assertEqual(result["servers"], {})
        self.assertEqual(result["source"], "default")

    def test_empty_mcp_block_defaults_to_servers(self):
        result = self.adapter.detect_mcp_layout({"mcp": {}})

        self.assertEqual(result["layout"], self.adapter.LAYOUT_SERVERS)
        self.assertEqual(result["servers"], {})
        self.assertEqual(result["source"], "default")

    def test_missing_mcp_key_defaults_to_servers(self):
        result = self.adapter.detect_mcp_layout({"other": "value"})

        self.assertEqual(result["layout"], self.adapter.LAYOUT_SERVERS)
        self.assertEqual(result["servers"], {})
        self.assertEqual(result["source"], "default")


class McpIntegrationTest(unittest.TestCase):
    """vibe_mcp nutzt die konfigurationsbasierte, versionsunabhängige Erkennung."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.home = self.root / "home"
        self.home.mkdir()
        self.config = self.home / ".config" / "opencode" / "opencode.json"
        self.config.parent.mkdir(parents=True)
        self.fakebin = self.root / "fakebin"
        self.fakebin.mkdir()
        # Für diese Fälle gibt es absichtlich kein opencode im PATH: Schreiben
        # und Lesen der MCP-Konfiguration dürfen keine Version voraussetzen.
        self.env = mock.patch.dict(
            os.environ,
            {
                "HOME": str(self.home),
                "VIBE": str(self.root / "vibe"),
                "VIBE_NO_CONTAINER": "1",
                "PATH": str(self.fakebin),
            },
        )
        self.env.start()
        self.addCleanup(self.env.stop)
        self.addCleanup(cleanup_temporary, self.tmp)
        self.cli = load_cli_surface(CLI, "vibe_opencode_mcp_under_test")
        self.mcp = load_module(MCP, "vibe_mcp_opencode_under_test")

    def test_classic_config_is_read_without_assuming_servers(self):
        self.config.write_text(
            '{"mcp": {"alt": {"type": "local", "command": ["echo"]}}}\n',
            encoding="utf-8",
        )

        path, _text, _data, layout, servers, _digest = self.mcp.load("global")

        self.assertEqual(layout, "classic")
        self.assertEqual(list(servers), ["alt"])
        self.assertEqual(str(self.config), path)

    def test_empty_config_save_works_without_any_opencode_installation(self):
        self.mcp.save("global", "neu", {"type": "local", "command": ["echo", "neu"]})

        written = self.config.read_text(encoding="utf-8")
        self.assertIn('"mcp"', written)
        self.assertIn('"servers"', written)
        self.assertEqual(list(self.mcp.load("global")[4]), ["neu"])

    def test_classic_config_stays_readable_and_writable(self):
        self.config.write_text(
            '{"mcp": {"alt": {"type": "local", "command": ["echo"]}}}\n',
            encoding="utf-8",
        )

        self.mcp.save("global", "neu", {"type": "local", "command": ["echo", "neu"]})

        _path, _text, _data, layout, servers, _digest = self.mcp.load("global")
        self.assertEqual(layout, "classic")
        self.assertEqual(sorted(servers), ["alt", "neu"])

    def test_mixed_classic_config_is_refused_and_kept_unchanged(self):
        original = (
            '{"mcp": {"alt": {"type": "local", "command": ["echo"]},'
            ' "unbekannt": {"etwas": "anderes"}}}\n'
        )
        self.config.write_text(original, encoding="utf-8")

        with self.assertRaises(ValueError):
            self.mcp.save("global", "neu", {"type": "local", "command": ["echo"]})

        self.assertEqual(self.config.read_text(encoding="utf-8"), original)


class VibeCliTestCase(unittest.TestCase):
    """Gemeinsame Umgebung: isoliertes VIBE/HOME, opencode-Attrappe im PATH."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.home = self.root / "home"
        self.home.mkdir()
        self.fakebin = self.root / "fakebin"
        self.env = mock.patch.dict(
            os.environ,
            {
                "HOME": str(self.home),
                "VIBE": str(self.root / "vibe"),
                "VIBE_NO_CONTAINER": "1",
                "PATH": str(self.fakebin) + os.pathsep + os.environ.get("PATH", ""),
            },
        )
        self.env.start()
        self.addCleanup(self.env.stop)
        self.addCleanup(cleanup_temporary, self.tmp)
        self.cli = load_cli_surface(CLI, "vibe_opencode_cli_under_test")


class VibeIntegrationTest(VibeCliTestCase):
    """bin/vibe nutzt den Adapter für Modelle und Serverstart ohne Versionsriegel."""

    def test_models_list_uses_the_adapter(self):
        write_fake_opencode(self.fakebin, models="opencode/model-a\nprovider/model-b\n")

        self.assertEqual(self.cli.models_list(), ["opencode/model-a", "provider/model-b"])

    def test_agent_validation_uses_the_adapter_rules(self):
        with self.assertRaises(ValueError) as raised:
            self.cli.agent_validate("---\nmode: all\n---\nPrompt\n")

        self.assertIn("description", str(raised.exception))

    def test_server_start_uses_the_fixed_command_without_a_version_probe(self):
        # Eine unbekannte Version darf den Start weder sperren noch einen
        # Hinweis erzeugen. run_command ist absichtlich gesperrt: der
        # Serverstart darf den Adapter nicht für eine Versionsprüfung nutzen.
        write_fake_opencode(self.fakebin, version="opencode v9.9.9")
        out = io.StringIO()
        calls = []

        def fake_run(argv, cwd=None, timeout=60, env=None):
            calls.append(list(argv))
            if "has-session" in argv:
                return 1, ""
            return 0, ""

        with mock.patch.object(
            self.cli.vibe_opencode,
            "run_command",
            side_effect=AssertionError("cmd_server darf keine Version prüfen"),
        ), mock.patch.object(self.cli.vibe_cli, "run", side_effect=fake_run), \
                mock.patch.object(self.cli.vibe_cli, "server_health", side_effect=[None, "ok"]), \
                mock.patch.object(self.cli.vibe_cli, "port_in_use", return_value=False), \
                mock.patch.object(self.cli.time, "sleep", return_value=None):
            self.cli.cmd_server("start", out=out)

        tmux = [call for call in calls if call and call[0] == "tmux"]
        new_sessions = [call for call in tmux if "new-session" in call]
        self.assertEqual(len(new_sessions), 1, calls)
        inner = new_sessions[0][-1]
        self.assertIn("opencode serve", inner)
        self.assertIn("--hostname 127.0.0.1", inner)
        self.assertIn("--port " + str(self.cli.vibe_paths.current().opencode_port), inner)
        self.assertNotIn("nicht geprüft", out.getvalue())
        self.assertNotIn("Hinweis", out.getvalue())

    def test_doctor_reports_installed_opencode_with_its_version(self):
        write_fake_opencode(self.fakebin, version="opencode v2.1.4")

        entries = self.cli.doctor_entries()
        version = next(e for e in entries if e["key"] == "opencode_version")

        # English by default; the version row stays diagnostic only.
        self.assertTrue(version["ok"], version)
        self.assertIn("opencode version", version["label"].lower(), version)
        self.assertIn("2.1.4", version["label"], version)

    def test_doctor_reports_installed_opencode_without_a_known_version_as_ok(self):
        write_fake_opencode(
            self.fakebin, version="opencode ohne erkennbare Versionsnummer"
        )

        entries = self.cli.doctor_entries()
        version = next(e for e in entries if e["key"] == "opencode_version")

        self.assertEqual("opencode installed", version["label"], version)
        self.assertTrue(version["ok"], version)
        self.assertNotIn("nicht geprüft", version["hint"])
        self.assertNotIn("nicht geprüft", version["label"])

    def test_doctor_reports_missing_opencode_as_failure(self):
        # Hermetisch: Die Prefix-Abfrage in der Harness-Remediation darf
        # keinen echten npm-Prozess starten (hier nicht installiert).
        with mock.patch.dict(os.environ, {"PATH": str(self.fakebin)}), \
                mock.patch.object(
                    self.cli.vibe_cli.vibe_harness, "user_npm_prefix",
                    return_value=None,
                ) as detected_prefix:
            entries = self.cli.doctor_entries()

        detected_prefix.assert_called_once()

        harness = next(e for e in entries if e["key"] == "harness")
        self.assertFalse(harness["ok"], harness)
        self.assertIn("installed", harness["label"].lower(), harness)
        # The missing-opencode message is English by default.
        self.assertIn("not found", harness["hint"].lower(), harness)
        self.assertNotIn("nicht gefunden", harness["hint"].lower(), harness)


class WebMcpSaveApiTest(unittest.TestCase):
    """Die Web-API speichert MCP-Server ohne jeden Versionshinweis.

    Das echte Dashboard (bin/vibe-web.py) läuft als eigener Prozess mit
    temporärem VIBE/HOME, freiem Port und einer opencode-Attrappe mit
    unbekannter Version. Die Konfiguration ist leer. Geprüft wird die
    tatsächliche HTTP-Antwort, kein Browser.
    """

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.root = Path(cls.tmp.name)
        cls.home = cls.root / "home"
        (cls.home / ".config" / "opencode" / "agents").mkdir(parents=True)
        cls.fakebin = cls.root / "fakebin"
        write_fake_opencode(cls.fakebin, version="opencode v9.9.9")
        cls.config = cls.home / ".config" / "opencode" / "opencode.json"
        cls.port = free_port()
        env = os.environ.copy()
        for key in list(env):
            if key.startswith("VIBE") or key == "XDG_CONFIG_HOME":
                env.pop(key, None)
        env.update(
            {
                "VIBE": str(cls.root),
                "VIBE_NO_CONTAINER": "1",
                "VIBE_UI_PORT": str(cls.port),
                "VIBE_INSTALL": str(cls.root / "_toolchain"),
                "VIBE_RUNTIME": str(cls.root / "_logs"),
                "VIBE_STATE": str(cls.root / "_state"),
                "HOME": str(cls.home),
                "XDG_CONFIG_HOME": str(cls.home / ".config"),
                "PATH": str(cls.fakebin) + os.pathsep + env.get("PATH", ""),
            }
        )
        cls.proc = subprocess.Popen(
            [sys.executable, str(WEB)],
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
        )
        token_file = cls.root / "_logs" / "web.token"
        deadline = time.time() + 20
        while time.time() < deadline:
            if token_file.exists():
                try:
                    with socket.create_connection(
                        ("127.0.0.1", cls.port), timeout=0.5
                    ):
                        break
                except OSError:
                    pass
            if cls.proc.poll() is not None:
                output = cls.proc.stdout.read() if cls.proc.stdout else ""
                raise AssertionError("vibe-web wurde vorzeitig beendet: " + output)
            time.sleep(0.05)
        else:
            raise AssertionError("vibe-web ist nicht erreichbar")
        cls.token = token_file.read_text(encoding="utf-8").strip()

    @classmethod
    def tearDownClass(cls):
        if cls.proc.poll() is None:
            cls.proc.terminate()
            try:
                cls.proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                cls.proc.kill()
                cls.proc.wait()
        if cls.proc.stdout:
            cls.proc.stdout.close()
        cleanup_temporary(cls.tmp)

    def save_request(self):
        payload = json.dumps(
            {
                "action": "save",
                "scope": "global",
                "name": "neu",
                "create": True,
                "entry": {"type": "local", "command": ["echo", "neu"]},
            },
            ensure_ascii=False,
        ).encode("utf-8")
        headers = {
            "Host": "127.0.0.1:%d" % self.port,
            "X-Token": self.token,
            "Content-Type": "application/json",
        }
        connection = http.client.HTTPConnection("127.0.0.1", self.port, timeout=15)
        try:
            connection.request("POST", "/api/mcp", body=payload, headers=headers)
            response = connection.getresponse()
            return response.status, response.read().decode("utf-8", "replace")
        finally:
            connection.close()

    def mcp_request(self, method, path, payload=None):
        body = None if payload is None else json.dumps(
            payload, ensure_ascii=False).encode("utf-8")
        headers = {
            "Host": "127.0.0.1:%d" % self.port,
            "X-Token": self.token,
        }
        if body is not None:
            headers["Content-Type"] = "application/json"
        connection = http.client.HTTPConnection("127.0.0.1", self.port, timeout=15)
        try:
            connection.request(method, path, body=body, headers=headers)
            response = connection.getresponse()
            return response.status, response.read().decode("utf-8", "replace")
        finally:
            connection.close()

    def mcp_post(self, payload):
        status, body = self.mcp_request("POST", "/api/mcp", payload)
        return status, json.loads(body), body

    def write_mcp_config(self, servers):
        self.config.parent.mkdir(parents=True, exist_ok=True)
        self.config.write_text(
            json.dumps({"mcp": {"servers": servers}}, ensure_ascii=False) + "\n",
            encoding="utf-8")

    def file_entry(self, name):
        data = json.loads(self.config.read_text(encoding="utf-8"))
        return data["mcp"]["servers"][name]

    def api_enabled(self, name):
        status, body = self.mcp_request("GET", "/api/mcp")
        self.assertEqual(status, 200, body)
        for server in json.loads(body).get("servers") or []:
            if server.get("name") == name:
                return server.get("enabled")
        self.fail("Server %r fehlt in GET /api/mcp: %s" % (name, body))

    def test_save_success_message_has_no_version_hint(self):
        status, body = self.save_request()

        self.assertEqual(status, 200, body)
        data = json.loads(body)
        self.assertTrue(data.get("ok"), data)
        message = data.get("message", "")
        self.assertNotIn("nicht geprüft", message)
        self.assertNotIn("ungeprüft", message)
        self.assertNotIn("Hinweis", message)
        written = self.config.read_text(encoding="utf-8")
        self.assertIn('"servers"', written)

    def test_toggle_without_enabled_reports_resulting_state_and_persists_both_ways(self):
        """Ohne ``enabled`` negiert der Web-Handler den gespeicherten Zustand.

        Erwartung: ``POST /api/mcp`` mit ``action:"toggle"`` antwortet 200 mit
        ``ok:true`` und dem resultierenden Zustand als ``enabled`` (bool,
        oberste Ebene der Envelope); die echte ``opencode.json`` und
        ``GET /api/mcp`` zeigen denselben Zustand — in beiden Richtungen.
        """
        self.write_mcp_config({
            "umschalter": {
                "type": "local", "command": ["echo"], "enabled": True,
            },
        })

        status, data, body = self.mcp_post(
            {"action": "toggle", "scope": "global", "name": "umschalter"})
        self.assertEqual(status, 200, body)
        self.assertIs(data.get("ok"), True, body)
        self.assertIn("enabled", data, body)
        self.assertIsInstance(data["enabled"], bool, body)
        self.assertIs(data["enabled"], False, body)
        entry = self.file_entry("umschalter")
        self.assertIs(entry.get("enabled"), False, entry)
        self.assertIs(entry.get("disabled"), True, entry)
        self.assertIs(self.api_enabled("umschalter"), False)

        status, data, body = self.mcp_post(
            {"action": "toggle", "scope": "global", "name": "umschalter"})
        self.assertEqual(status, 200, body)
        self.assertIs(data.get("ok"), True, body)
        self.assertIs(data.get("enabled"), True, body)
        entry = self.file_entry("umschalter")
        self.assertIs(entry.get("enabled"), True, entry)
        self.assertIs(entry.get("disabled"), False, entry)
        self.assertIs(self.api_enabled("umschalter"), True)

    def test_connection_test_against_persisted_disabled_server_starts_no_process(self):
        """Ein persistiert deaktivierter Server wird über die Web-API nicht getestet.

        Erwartung: ``POST /api/mcp`` mit ``action:"test"`` meldet die
        Deaktivierung (``ok:false`` mit Meldung) und startet den lokalen
        Befehl nicht — die Markerdatei, die der Befehl beim Start anlegen
        würde, bleibt aus.
        """
        marker = self.root / "mcp-test-marker.txt"
        marker.unlink(missing_ok=True)
        self.write_mcp_config({
            "deaktiviert": {
                "type": "local",
                "command": [
                    sys.executable, "-c",
                    "open(%r, 'w', encoding='utf-8').write('gestartet')" % str(marker),
                ],
                "enabled": False,
                "disabled": True,
            },
        })

        _status, data, body = self.mcp_post(
            {"action": "test", "scope": "global", "name": "deaktiviert"})

        self.assertIs(data.get("ok"), False, body)
        self.assertRegex(
            body, r"(?i)deaktiviert|disabled|inaktiv|nicht aktiv")
        self.assertFalse(
            marker.exists(),
            "Der Verbindungstest startete den deaktivierten Serverprozess")


if __name__ == "__main__":
    unittest.main()
