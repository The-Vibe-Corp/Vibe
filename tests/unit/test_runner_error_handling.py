"""Fehlerpfade des Paketläufers: eng gefasst, benannt und protokolliert.

RUN-106: Drei Stellen in ``src/vibe/vibe_runner.py`` fingen bisher pauschal
``Exception``. Erwartete Stream-/Prozessfehler und Fehler beim Sandbox-
Aufräumen werden jetzt benannt; das Aufräumen bleibt best effort, der Fehler
ist aber im Laufprotokoll sichtbar. Die Signal-Exitcodes, der Exitcode für
einen nicht startbaren Befehl, die Stream-Chunk-Größe und das Abfrageintervall
des privaten Servers sind benannte Modulkonstanten.

Aufruf: python3 -m unittest tests.unit.test_runner_error_handling -v

Alle Prozesse sind Attrappen; es werden keine Modelle, Server oder
Netzverbindungen aufgerufen.
"""

import ast
import importlib.machinery
import importlib.util
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock
from tests.unit.fixture_support import cleanup_temporary

REPO = Path(__file__).resolve().parents[2]
RUNNER_SOURCE = REPO / "src" / "vibe" / "vibe_runner.py"

sys.path.insert(0, str(Path(__file__).resolve().parent))
import runner_support as support  # noqa: E402


MODULE = None


def load_runner_module():
    """Lädt ``src/vibe/vibe_runner.py`` als Testunterlage (ohne Installation)."""
    global MODULE
    source_root = str(REPO / "src")
    if source_root not in sys.path:
        sys.path.insert(0, source_root)
    if MODULE is None:
        loader = importlib.machinery.SourceFileLoader(
            "vibe_runner_error_handling_under_test", str(RUNNER_SOURCE))
        spec = importlib.util.spec_from_loader(loader.name, loader)
        module = importlib.util.module_from_spec(spec)
        sys.modules[loader.name] = module
        loader.exec_module(module)
        MODULE = module
    return MODULE


def parse_runner_source():
    return ast.parse(RUNNER_SOURCE.read_text(encoding="utf-8"))


def module_functions(tree):
    return {
        node.name: node for node in tree.body
        if isinstance(node, ast.FunctionDef)
    }


def handler_type_names(handler):
    """Namen aus dem ``except``-Typ, inklusive ``subprocess.SubprocessError``."""
    names = set()
    for node in ast.walk(handler.type):
        if isinstance(node, ast.Name):
            names.add(node.id)
        elif isinstance(node, ast.Attribute):
            names.add(node.attr)
    return names


def function_handlers(function):
    return [
        node for node in ast.walk(function)
        if isinstance(node, ast.ExceptHandler)
    ]


def names_used(function):
    return {
        node.id for node in ast.walk(function)
        if isinstance(node, ast.Name)
    }


def numeric_literals(function):
    return {
        node.value for node in ast.walk(function)
        if isinstance(node, ast.Constant)
        and isinstance(node.value, (int, float))
        and not isinstance(node.value, bool)
    }


def calls_named(function, name):
    return [
        node for node in ast.walk(function)
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Name)
        and node.func.id == name
    ]


class SandboxStateCleanupTest(unittest.TestCase):
    """Fehler beim Aufräumen des Sandbox-Zustands beenden den Lauf nicht.

    RUN-106: ``remove_continued_sandbox_state`` meldet den Fehler per
    ``log_only`` statt ihn mit ``except Exception: pass`` zu verschlucken.
    """

    def setUp(self):
        self.module = load_runner_module()
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(cleanup_temporary, self.tmp)
        self.root = Path(self.tmp.name)
        self.project = self.root / "proj"
        self.project.mkdir()
        self.bin = self.root / "bin"
        self.bin.mkdir()
        self.log_path = self.root / "runner.log"

    def config(self, continue_session="ses_1"):
        return support.runner_config(
            self.module,
            project=str(self.project),
            bin_dir=str(self.bin),
            runtime=str(self.root / "runtime"),
            log=str(self.log_path),
            packages_py=str(REPO / "src" / "vibe" / "vibe_packages.py"),
            continue_session=continue_session,
        )

    def call_with_failure(self, error):
        calls = []

        def broken(argv, *args, **kwargs):
            calls.append(list(argv))
            raise error

        with mock.patch.object(
            self.module, "_capture_stdout_silent_stderr", broken
        ):
            result = self.module.remove_continued_sandbox_state(self.config())
        return result, calls

    def log_text(self):
        if not self.log_path.is_file():
            return ""
        return self.log_path.read_text(encoding="utf-8", errors="replace")

    def assert_failure_is_logged(self, error):
        result, calls = self.call_with_failure(error)

        self.assertIsNone(
            result, "remove_continued_sandbox_state darf nichts zurückgeben")
        self.assertEqual(
            1, len(calls), "Der Sandbox-Zustand wurde nicht aufgeräumt")
        self.assertIn(
            "--remove-state", calls[0],
            "Der Aufruf muss den Sandbox-Zustand entfernen: " + repr(calls[0]))
        text = self.log_text()
        self.assertIn(
            "Sandbox", text,
            "Der Aufräumfehler fehlt im Laufprotokoll: " + repr(text))
        self.assertIn(
            str(error), text,
            "Der Fehlertext fehlt im Laufprotokoll: " + repr(text))

    def test_cleanup_oserror_is_logged_and_the_run_continues(self):
        """OSError beim ``--remove-state`` wird geloggt, nicht durchgereicht.

        Vorbedingung: ``continue_session`` ist gesetzt und
        ``_capture_stdout_silent_stderr`` ist eine Attrappe.
        Aktion: Die Attrappe wirft ``OSError``.
        Erwartung: Keine Ausnahme nach außen; ``--remove-state`` wurde
        aufgerufen und config.log nennt den Fehler.
        Fehlerfall: ``except Exception: pass`` verschluckt den Fehler lautlos.
        """
        self.assert_failure_is_logged(
            OSError("remove-state nicht erreichbar"))

    def test_cleanup_subprocess_error_is_logged_and_the_run_continues(self):
        """``subprocess.SubprocessError`` wird ebenfalls geloggt und geschluckt.

        Vorbedingung: ``continue_session`` ist gesetzt und
        ``_capture_stdout_silent_stderr`` ist eine Attrappe.
        Aktion: Die Attrappe wirft ``subprocess.SubprocessError``.
        Erwartung: Keine Ausnahme nach außen; config.log nennt den Fehler.
        Fehlerfall: Der Prozessfehler bricht den Laufabschluss ab.
        """
        self.assert_failure_is_logged(
            subprocess.SubprocessError("Sandbox-Prozess abgebrochen"))

    def test_without_continued_session_the_state_is_not_removed(self):
        """Ohne ``continue_session`` läuft kein ``--remove-state``.

        Vorbedingung: ``continue_session`` ist leer.
        Aktion: ``remove_continued_sandbox_state`` wird aufgerufen.
        Erwartung: Kein Prozessaufruf und kein Logeintrag.
        Fehlerfall: Ein frischer Lauf räumt fremden Sandbox-Zustand ab.
        """
        calls = []

        def capture(argv, *args, **kwargs):
            calls.append(list(argv))
            return 0, ""

        with mock.patch.object(
            self.module, "_capture_stdout_silent_stderr", capture
        ):
            self.module.remove_continued_sandbox_state(
                self.config(continue_session=""))

        self.assertEqual([], calls)
        self.assertEqual("", self.log_text())


class RunnerErrorHandlingGuardTest(unittest.TestCase):
    """Statische Verträge der Fehlerbehandlung in ``vibe_runner.py``."""

    def setUp(self):
        self.tree = parse_runner_source()
        self.functions = module_functions(self.tree)

    def function(self, name):
        self.assertIn(
            name, self.functions, "%s fehlt in %s" % (name, RUNNER_SOURCE))
        return self.functions[name]

    def test_no_handler_catches_broad_exception(self):
        """Kein ``except Exception`` und kein nacktes ``except:`` mehr.

        Vorbedingung: ``src/vibe/vibe_runner.py``.
        Aktion: Alle ``except``-Handler werden per AST geprüft.
        Erwartung: Kein Handler fängt pauschal ``Exception`` (auch nicht als
        Tupel-Element) und es gibt kein nacktes ``except:``.
        Fehlerfall: Ein breiter Handler verschluckt unerwartete Fehler.
        """
        broad = []
        for handler in (
            node for node in ast.walk(self.tree)
            if isinstance(node, ast.ExceptHandler)
        ):
            if handler.type is None:
                broad.append("except:")
                continue
            if "Exception" in handler_type_names(handler):
                broad.append("except Exception (Zeile %s)"
                             % getattr(handler, "lineno", "?"))
        self.assertEqual([], broad, "Breite Ausnahmebehandlung gefunden")

    def test_wait_and_collect_names_expected_stream_errors_and_logs(self):
        """``_wait_and_collect`` nennt Streamfehler und protokolliert sie.

        Vorbedingung: ``_wait_and_collect`` aus ``src/vibe/vibe_runner.py``.
        Aktion: Handler-Typen und ``log_only``-Aufrufe werden per AST geprüft.
        Erwartung: ``OSError``, ``ValueError`` und
        ``subprocess.SubprocessError`` sind benannt; im Fehlerpfad wird
        ``log_only`` aufgerufen; kein Handler fängt ``Exception``.
        Fehlerfall: Erwartete Streamfehler werden pauschal und ohne
        Logeintrag behandelt.
        """
        function = self.function("_wait_and_collect")
        handlers = function_handlers(function)
        self.assertTrue(handlers, "_wait_and_collect hat keinen Fehlerpfad")
        names = set()
        for handler in handlers:
            self.assertNotIn(
                "Exception", handler_type_names(handler),
                "except Exception in _wait_and_collect")
            names |= handler_type_names(handler)
        for name in ("OSError", "ValueError", "SubprocessError"):
            self.assertIn(
                name, names,
                "%s fehlt im Stream-Fehlerpfad von _wait_and_collect" % name)
        self.assertTrue(
            any(calls_named(handler, "log_only") for handler in handlers),
            "Der Stream-Fehlerpfad protokolliert nicht per log_only")

    def test_mcp_stub_failure_handler_names_expected_errors_and_logs(self):
        """``_mcp_disabled_stubs`` fängt benannte Konfigurationsfehler.

        Vorbedingung: ``_mcp_disabled_stubs`` aus ``src/vibe/vibe_runner.py``.
        Aktion: Handler-Typen und ``log_only``-Aufrufe werden per AST geprüft.
        Erwartung: ``OSError``, ``ValueError`` sowie ``RecursionError`` oder
        ``TypeError`` sind benannt; ``log_only`` wird aufgerufen; kein
        ``except Exception``.
        Fehlerfall: Eine kaputte MCP-Konfiguration wird pauschal behandelt.
        """
        function = self.function("_mcp_disabled_stubs")
        handlers = function_handlers(function)
        self.assertTrue(handlers, "_mcp_disabled_stubs hat keinen Fehlerpfad")
        names = set()
        for handler in handlers:
            self.assertNotIn(
                "Exception", handler_type_names(handler),
                "except Exception in _mcp_disabled_stubs")
            names |= handler_type_names(handler)
        for name in ("OSError", "ValueError"):
            self.assertIn(
                name, names,
                "%s fehlt im Fehlerpfad von _mcp_disabled_stubs" % name)
        self.assertTrue(
            {"RecursionError", "TypeError"} & names,
            "RecursionError/TypeError fehlen im Fehlerpfad von "
            "_mcp_disabled_stubs")
        self.assertTrue(
            any(calls_named(handler, "log_only") for handler in handlers),
            "_mcp_disabled_stubs protokolliert den Fehler nicht per log_only")

    def test_sandbox_cleanup_handler_logs_instead_of_passing(self):
        """``remove_continued_sandbox_state`` loggt statt still zu passen.

        Vorbedingung: ``remove_continued_sandbox_state`` aus
        ``src/vibe/vibe_runner.py``.
        Aktion: Handler-Typen, ``pass`` und ``log_only`` werden per AST geprüft.
        Erwartung: ``OSError`` und ``subprocess.SubprocessError`` sind benannt,
        ``log_only`` wird im Handler aufgerufen, kein ``pass`` und kein
        ``except Exception``.
        Fehlerfall: Der Aufräumfehler bleibt unsichtbar.
        """
        function = self.function("remove_continued_sandbox_state")
        handlers = function_handlers(function)
        self.assertTrue(
            handlers, "remove_continued_sandbox_state hat keinen Fehlerpfad")
        names = set()
        for handler in handlers:
            self.assertNotIn(
                "Exception", handler_type_names(handler),
                "except Exception in remove_continued_sandbox_state")
            self.assertFalse(
                [node for node in ast.walk(handler) if isinstance(node, ast.Pass)],
                "Der Fehlerpfad verschluckt den Fehler mit 'pass'")
            names |= handler_type_names(handler)
        for name in ("OSError", "SubprocessError"):
            self.assertIn(
                name, names,
                "%s fehlt im Fehlerpfad von "
                "remove_continued_sandbox_state" % name)
        self.assertTrue(
            any(calls_named(handler, "log_only") for handler in handlers),
            "remove_continued_sandbox_state protokolliert nicht per log_only")


class NamedConstantGuardTest(unittest.TestCase):
    """Benannte Modulkonstanten ersetzen die bisherigen Literale."""

    EXPECTED = {
        "SIGNAL_EXIT_BASE": 128,
        "COMMAND_NOT_FOUND_EXIT": 127,
        "STREAM_CHUNK_SIZE": 65536,
        "SERVER_START_POLL_SECONDS": 0.2,
    }

    def setUp(self):
        self.module = load_runner_module()
        self.tree = parse_runner_source()
        self.functions = module_functions(self.tree)

    def function(self, name):
        self.assertIn(
            name, self.functions, "%s fehlt in %s" % (name, RUNNER_SOURCE))
        return self.functions[name]

    def test_constants_exist_with_the_expected_values(self):
        """Die vier Konstanten existieren mit ihren festgelegten Werten.

        Vorbedingung: ``src/vibe/vibe_runner.py``.
        Aktion: Die Modulattribute werden gelesen.
        Erwartung: ``SIGNAL_EXIT_BASE`` 128, ``COMMAND_NOT_FOUND_EXIT`` 127,
        ``STREAM_CHUNK_SIZE`` 65536, ``SERVER_START_POLL_SECONDS`` 0.2.
        Fehlerfall: Die Literale bleiben unbenannt.
        """
        for name, value in self.EXPECTED.items():
            self.assertTrue(
                hasattr(self.module, name),
                "Modulkonstante %s fehlt in %s" % (name, RUNNER_SOURCE))
            self.assertEqual(
                value, getattr(self.module, name),
                "Modulkonstante %s hat einen unerwarteten Wert" % name)

    def test_signal_and_stream_functions_use_the_named_constants(self):
        """Exit-/Chunk-Codes und die Serverschleife nutzen die Konstanten.

        Vorbedingung: ``src/vibe/vibe_runner.py``.
        Aktion: Die betroffenen Funktionen werden per AST auf Namen und
        Zahlenliterale geprüft.
        Erwartung: ``SIGNAL_EXIT_BASE`` steht in den Signal-Handlern,
        ``_shell_code`` und (direkt oder über ``_shell_code``) in
        ``_stream_agent_output``; ``STREAM_CHUNK_SIZE`` ersetzt 65536;
        ``COMMAND_NOT_FOUND_EXIT`` ersetzt 127; ``SERVER_START_POLL_SECONDS``
        ersetzt 0.2. Die Literale kommen in diesen Funktionen nicht mehr vor.
        Fehlerfall: Magic Numbers bleiben neben den Konstanten stehen.
        """
        signal_names = names_used(self.function("_install_signal_handlers"))
        self.assertIn(
            "SIGNAL_EXIT_BASE", signal_names,
            "Die Signal-Handler nutzen SIGNAL_EXIT_BASE nicht")
        signal_literals = numeric_literals(
            self.function("_install_signal_handlers"))
        for literal in (129, 130, 143):
            self.assertNotIn(
                literal, signal_literals,
                "Signal-Exitcode %s ist noch ein Literal" % literal)

        shell = self.function("_shell_code")
        self.assertIn("SIGNAL_EXIT_BASE", names_used(shell))
        self.assertNotIn(128, numeric_literals(shell))

        stream = self.function("_stream_agent_output")
        stream_names = names_used(stream)
        self.assertIn("STREAM_CHUNK_SIZE", stream_names)
        self.assertTrue(
            "SIGNAL_EXIT_BASE" in stream_names or "_shell_code" in stream_names,
            "_stream_agent_output nutzt SIGNAL_EXIT_BASE oder _shell_code nicht")
        stream_literals = numeric_literals(stream)
        self.assertNotIn(65536, stream_literals)
        self.assertNotIn(128, stream_literals)

        for name in ("_spawn", "run_agent_in"):
            function = self.function(name)
            self.assertIn(
                "COMMAND_NOT_FOUND_EXIT", names_used(function),
                "%s nutzt COMMAND_NOT_FOUND_EXIT nicht" % name)
            self.assertNotIn(
                127, numeric_literals(function),
                "%s enthält noch das Literal 127" % name)

        server = self.function("start_private_server")
        self.assertIn("SERVER_START_POLL_SECONDS", names_used(server))
        self.assertNotIn(
            0.2, numeric_literals(server),
            "start_private_server enthält noch das Literal 0.2")


if __name__ == "__main__":
    unittest.main()
