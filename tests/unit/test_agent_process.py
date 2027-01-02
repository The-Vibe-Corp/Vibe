"""Lebenszyklus des Agentenprozesses (``AgentProcess``).

Aufruf: python3 -m unittest tests.unit.test_agent_process -v

GH-237: Prozess-Handle, Prozessgruppe und Signal-Reentry-Flag liegen in einer
Instanz; der Signal- und Fehlerpfad ruft ``stop()`` auf, und ``run_agent_in``
öffnet sein Log-Handle in einem ``with``-Block.
"""

import ast
import builtins
import importlib.machinery
import importlib.util
import io
import os
import signal
import subprocess
import sys
import tempfile
import time
import types
import unittest
from pathlib import Path
from unittest import mock
from tests.unit.fixture_support import cleanup_temporary

REPO = Path(__file__).resolve().parents[2]
RUNNER_SOURCE = REPO / "src" / "vibe" / "vibe_runner.py"
sys.path.insert(0, str(REPO / "src"))

RUNNER_MODULE = None


def load_runner_module():
    """Lädt ``src/vibe/vibe_runner.py`` als Testunterlage (ohne Installation)."""
    global RUNNER_MODULE
    if RUNNER_MODULE is None:
        loader = importlib.machinery.SourceFileLoader(
            "vibe_runner_agent_process_under_test", str(RUNNER_SOURCE))
        spec = importlib.util.spec_from_loader(loader.name, loader)
        module = importlib.util.module_from_spec(spec)
        sys.modules[loader.name] = module
        loader.exec_module(module)
        RUNNER_MODULE = module
    return RUNNER_MODULE


def pid_alive(pid):
    """True, solange der Prozess existiert und kein Zombie ist (Linux)."""
    try:
        stat = Path("/proc/%d/stat" % pid).read_text()
    except OSError:
        return False
    fields = stat.rsplit(") ", 1)[-1].split()
    return bool(fields) and fields[0] not in ("Z", "X", "x")


class AgentProcessTestBase(unittest.TestCase):
    def setUp(self):
        self.module = load_runner_module()
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(cleanup_temporary, self.tmp)
        self.root = Path(self.tmp.name)
        self.log_path = self.root / "agent.log"

    def kill_group(self, pgid):
        try:
            os.killpg(int(pgid), signal.SIGKILL)
        except (OSError, TypeError, ValueError):
            pass

    def reap(self, process):
        if process is None:
            return
        try:
            process.wait(timeout=10)
        except (subprocess.TimeoutExpired, OSError, ValueError):
            pass


class ActiveAgentSingletonTest(AgentProcessTestBase):
    """Der Modul-Singleton ist eine einsatzbereite ``AgentProcess``-Instanz."""

    def test_active_agent_is_an_idle_agent_process(self):
        """``_active_agent`` startet ohne Prozess und ohne End-Markierung.

        Vorbedingung: frisch geladenes Läufermodul.
        Aktion: Der Modul-Singleton wird geprüft.
        Erwartung: Er ist eine ``AgentProcess``-Instanz mit ``proc`` None,
        leeren Kennungen und ``ended`` False; Signal-Handler und Aufräumpfad
        greifen damit auf dieselbe Instanz zu.
        Fehlerfall: Es gibt keinen Instanzzustand oder er startet mit
        Restwerten eines vorigen Laufs.
        """
        agent = self.module._active_agent

        self.assertIsInstance(agent, self.module.AgentProcess)
        self.assertIsNone(agent.proc)
        self.assertEqual("", agent.pid)
        self.assertEqual("", agent.group)
        self.assertFalse(agent.ended)


class AgentProcessStartTest(AgentProcessTestBase):
    """``start`` startet den Agenten in eigener Sitzung und merkt ihn sich."""

    def test_start_spawns_the_process_in_its_own_session(self):
        """Ein echter Prozess läuft in eigener Prozessgruppe.

        Vorbedingung: ``AgentProcess`` ohne laufenden Prozess.
        Aktion: ``start`` mit einem echten ``sleep``-Prozess.
        Erwartung: ``proc``, ``pid`` und ``group`` sind gesetzt; die
        Prozessgruppen-Kennung ist die PID des Agenten (``start_new_session``).
        Fehlerfall: Der Agent teilt die Gruppe des Läufers; ein späterer Stopp
        würde dann den Läufer selbst treffen.
        """
        agent = self.module.AgentProcess()
        agent.start(
            [sys.executable, "-c", "import time; time.sleep(30)"],
            dict(os.environ),
            str(self.log_path),
            cwd=str(self.root),
        )
        self.addCleanup(self.reap, agent.proc)
        self.addCleanup(self.kill_group, agent.group)

        self.assertIsInstance(agent.proc, subprocess.Popen)
        self.assertEqual(agent.proc.pid, agent.pid)
        self.assertEqual(agent.pid, agent.group)
        self.assertEqual(agent.pid, os.getpgid(agent.pid))
        self.assertFalse(agent.ended)

    def test_start_passes_the_process_protocol_and_records_the_handle(self):
        """``start`` reicht argv/env/cwd weiter und setzt die Felder sofort.

        Vorbedingung: ``subprocess.Popen`` ist durch eine Attrappe ersetzt.
        Aktion: ``start(["agent", "--x"], env, log, cwd="/work")``.
        Erwartung: Popen erhält argv, cwd, env, DEVNULL/PIPE/STDOUT und
        ``start_new_session=True``; ``proc`` wird sofort gesetzt, ``pid`` und
        ``group`` folgen aus ``proc.pid``.
        Fehlerfall: Der Start verliert eine Protokoll-Option oder die Instanz
        kennt den laufenden Prozess nicht.
        """
        recorded = {}

        class FakeProcess:
            pid = 4711

        def fake_popen(argv, **kwargs):
            recorded["argv"] = list(argv)
            recorded["kwargs"] = kwargs
            return FakeProcess()

        environment = {"PATH": "/usr/bin"}
        agent = self.module.AgentProcess()
        with mock.patch.object(
                self.module.subprocess, "Popen", fake_popen):
            agent.start(["agent", "--x"], environment, str(self.log_path),
                        cwd="/work")

        self.assertEqual(["agent", "--x"], recorded["argv"])
        kwargs = recorded["kwargs"]
        self.assertEqual("/work", kwargs.get("cwd"))
        self.assertEqual(environment, kwargs.get("env"))
        self.assertEqual(subprocess.DEVNULL, kwargs.get("stdin"))
        self.assertEqual(subprocess.PIPE, kwargs.get("stdout"))
        self.assertEqual(subprocess.STDOUT, kwargs.get("stderr"))
        self.assertTrue(kwargs.get("start_new_session"))
        self.assertIsInstance(agent.proc, FakeProcess)
        self.assertEqual(4711, agent.pid)
        self.assertEqual(4711, agent.group)

    def test_start_propagates_popen_errors_without_process_state(self):
        """Ein Popen-Fehler propagiert und lässt die Instanz leer.

        Vorbedingung: ``subprocess.Popen`` wirft ``OSError``.
        Aktion: ``start``.
        Erwartung: ``OSError`` erreicht den Aufrufer; ``proc`` bleibt ``None``,
        ``pid``/``group`` bleiben leer (der Aufrufer meldet Exit 127).
        Fehlerfall: Die Instanz behält einen halben Zustand und ein späterer
        Stopp greift ins Leere oder in eine fremde Gruppe.
        """
        agent = self.module.AgentProcess()
        with mock.patch.object(
                self.module.subprocess, "Popen",
                side_effect=OSError("kein Programm")):
            with self.assertRaises(OSError):
                agent.start(["agent"], {}, str(self.log_path),
                            cwd=str(self.root))

        self.assertIsNone(agent.proc)
        self.assertEqual("", agent.pid)
        self.assertEqual("", agent.group)


class AgentProcessWaitTest(AgentProcessTestBase):
    """``wait`` gibt den Exitcode des Prozesses zurück."""

    def test_wait_returns_the_process_exit_code(self):
        class FakeProcess:
            def wait(self):
                return 15

        agent = self.module.AgentProcess()
        agent.proc = FakeProcess()
        agent.pid = 1234
        agent.group = 1234

        self.assertEqual(15, agent.wait())

    def test_wait_returns_a_negative_code_for_a_signal(self):
        class FakeProcess:
            def wait(self):
                return -9

        agent = self.module.AgentProcess()
        agent.proc = FakeProcess()

        self.assertEqual(-9, agent.wait())


class StreamAgentOutputExitCodeTest(AgentProcessTestBase):
    """``_stream_agent_output`` wartet über ``wait`` und rechnet Signale um."""

    def test_negative_exit_code_becomes_128_plus_signal(self):
        """Ein per Signal beendeter Agent liefert ``128 + Signal``.

        Vorbedingung: Agenten-Attrappe mit ``wait() == -9`` (SIGKILL) und
        offenem Log-Handle; kein Filter.
        Aktion: ``_stream_agent_output`` liest die Agentenausgabe.
        Erwartung: Rückgabe 137, Ausgabe steht im Log und wurde gespiegelt; das
        übergebene Log-Handle bleibt offen (Eigentum des Aufrufers).
        Fehlerfall: Der negative Code bleibt negativ, oder der Stream schließt
        ein fremdes Handle.
        """
        class StreamAgent:
            def __init__(self):
                self.stdout = io.BytesIO(b"hello")

            def wait(self):
                return -9

        config = types.SimpleNamespace(log=str(self.root / "config.log"))
        summary = self.module.RunSummary(stream_filter=["cat"])
        stream_log = self.root / "stream.log"
        collected = []

        with open(stream_log, "ab") as log_handle:
            with mock.patch.object(
                    self.module, "_write_stdout_bytes", collected.append):
                code = self.module._stream_agent_output(
                    config, summary, StreamAgent(), str(self.root), log_handle)
            self.assertFalse(
                log_handle.closed,
                "_stream_agent_output darf das Log-Handle nicht schließen")

        self.assertEqual(137, code)
        self.assertEqual([b"hello"], collected)
        self.assertEqual(
            b"hello", stream_log.read_bytes(),
            "_stream_agent_output muss in das übergebene Handle schreiben")


class AgentProcessStopTest(AgentProcessTestBase):
    """``stop`` beendet die Gruppe TERM → Wartezeit → KILL und räumt auf."""

    TERM_WAIT = 0.375

    def record_termination(self, child_pids=()):
        """Ersetzt Signalversand und Wartezeit durch einen Ereignisrekorder."""
        events = []

        def killpg(pgid, signum):
            events.append(("kill", pgid, signum))

        def sleep(seconds):
            events.append(("sleep", seconds))

        patches = [
            mock.patch.object(self.module.os, "killpg", killpg),
            mock.patch.object(self.module.time, "sleep", sleep),
            # Eindeutiger Wert: belegt, dass ``stop`` die Modulkonstante liest
            # und nicht hartcodiert eine Sekunde wartet.
            mock.patch.object(
                self.module, "AGENT_TERM_WAIT_SECONDS", self.TERM_WAIT),
            # Die eigene Gruppe ist nie das Ziel der Testkennungen.
            mock.patch.object(self.module.os, "getpgrp", lambda: 1),
            mock.patch.object(
                self.module, "_child_pids", lambda: list(child_pids)),
        ]
        for patch in patches:
            patch.start()
            self.addCleanup(patch.stop)
        return events

    def test_term_wait_seconds_is_one_second(self):
        """Die TERM→KILL-Wartezeit bleibt die dokumentierte Sekunde."""
        self.assertEqual(1.0, self.module.AGENT_TERM_WAIT_SECONDS)

    def test_stop_sends_sigterm_waits_and_escalates_to_sigkill(self):
        """Reihenfolge TERM → Konstante → KILL ist unverändert.

        Vorbedingung: ``AgentProcess`` mit gesetzter Gruppenkennung; Signal-
        und Schlaffunktionen sind Attrappen, die Wartezeitkonstante ist auf
        einen eindeutigen Wert gesetzt.
        Aktion: ``stop()``.
        Erwartung: SIGTERM an die Gruppe, genau die Wartezeit aus
        ``AGENT_TERM_WAIT_SECONDS``, dann SIGKILL; danach sind
        ``proc``/``pid``/``group`` zurückgesetzt, ``ended`` bleibt False.
        Fehlerfall: KILL kommt vor der Wartezeit, die Wartezeit ist hartcodiert
        oder der Prozesszustand bleibt stehen.
        """
        events = self.record_termination()
        agent = self.module.AgentProcess()
        agent.pid = 987654
        agent.group = 987654

        agent.stop()

        self.assertEqual(
            [
                ("kill", 987654, signal.SIGTERM),
                ("sleep", self.TERM_WAIT),
                ("kill", 987654, signal.SIGKILL),
            ],
            events,
        )
        self.assertIsNone(agent.proc)
        self.assertEqual("", agent.pid)
        self.assertEqual("", agent.group)
        self.assertFalse(
            agent.ended, "stop() darf den Signal-Reentry-Guard nicht setzen")

    def test_stop_is_idempotent(self):
        """Ein zweiter Stopp nach dem Aufräumen sendet keine Signale mehr.

        Vorbedingung: ``AgentProcess`` mit gesetzter Kennung, danach bereits
        gestoppt.
        Aktion: ``stop()`` zweimal.
        Erwartung: Nur der erste Aufruf sendet TERM/KILL; der zweite ist
        wirkungslos und fehlerfrei.
        Fehlerfall: Ein wiederholter Stopp trifft eine fremde Gruppe oder wirft.
        """
        events = self.record_termination()
        agent = self.module.AgentProcess()
        agent.pid = 987654
        agent.group = 987654

        agent.stop()
        first = list(events)
        agent.stop()

        self.assertEqual(first, events)
        self.assertEqual(3, len(events))
        self.assertEqual("", agent.pid)
        self.assertEqual("", agent.group)

    def test_stop_with_empty_state_is_harmless(self):
        """Ohne Prozess und ohne Kindprozesse kehrt ``stop`` still zurück.

        Vorbedingung: frische ``AgentProcess``; keine direkten Kindprozesse.
        Aktion: ``stop()``.
        Erwartung: Keine Signale, keine Ausnahme.
        Fehlerfall: Ein Stopp ohne Agent verletzt die eigene Gruppe.
        """
        events = self.record_termination()
        agent = self.module.AgentProcess()

        agent.stop()

        self.assertEqual([], events)
        self.assertIsNone(agent.proc)
        self.assertEqual("", agent.pid)
        self.assertEqual("", agent.group)
        self.assertFalse(agent.ended)

    def test_stop_falls_back_to_the_running_process_pid(self):
        """Ohne Kennung nutzt ``stop`` die PID des laufenden Popen-Handles.

        Vorbedingung: ``proc`` gesetzt, ``pid``/``group`` leer (Fenster
        zwischen Popen-Rückkehr und Kennungszuweisung).
        Aktion: ``stop()``.
        Erwartung: Die Gruppe aus ``proc.pid`` wird per TERM/KILL beendet; der
        Handle wird danach freigegeben.
        Fehlerfall: Der bereits gestartete Agent läuft als Waise weiter.
        """
        events = self.record_termination()

        class FakeProcess:
            pid = 876543

        agent = self.module.AgentProcess()
        agent.proc = FakeProcess()

        agent.stop()

        self.assertEqual(
            [
                ("kill", 876543, signal.SIGTERM),
                ("sleep", self.TERM_WAIT),
                ("kill", 876543, signal.SIGKILL),
            ],
            events,
        )
        self.assertIsNone(agent.proc)
        self.assertEqual("", agent.pid)
        self.assertEqual("", agent.group)

    def test_stop_falls_back_to_direct_children_when_state_is_empty(self):
        """Ganz ohne Handle beendet ``stop`` die Gruppen direkter Kinder.

        Vorbedingung: ``proc``/``pid``/``group`` leer; zwei direkte Kinder,
        eines davon nicht mehr auflösbar (``getpgid`` wirft ``OSError``).
        Aktion: ``stop()``.
        Erwartung: Die auflösbare Kindgruppe wird per TERM/KILL beendet; das
        verschwundene Kind wird übersprungen.
        Fehlerfall: Ein Signal-Trap im Rennfenster lässt gestartete Kinder
        zurück, oder ein verschwundenes Kind bricht den Stopp ab.
        """
        events = self.record_termination(child_pids=(111, 222))

        def getpgid(pid):
            if pid == 111:
                return 333
            raise OSError("Kind ist bereits weg")

        patch = mock.patch.object(self.module.os, "getpgid", getpgid)
        patch.start()
        self.addCleanup(patch.stop)

        agent = self.module.AgentProcess()
        agent.stop()

        self.assertEqual(
            [
                ("kill", 333, signal.SIGTERM),
                ("sleep", self.TERM_WAIT),
                ("kill", 333, signal.SIGKILL),
            ],
            events,
        )


class _FakeStdout:
    def __init__(self):
        self.buffer = io.BytesIO()

    def write(self, text):
        return self.buffer.write(text.encode("utf-8"))

    def flush(self):
        pass


class RunAgentInStartFailureTest(AgentProcessTestBase):
    """Ein Popen-Fehler liefert 127 und hinterlässt kein offenes Log-Handle."""

    def _config(self):
        bin_dir = self.root / "bin"
        bin_dir.mkdir()
        return self.module.RunConfig(
            project=str(self.root),
            runtime=str(self.root),
            bin_dir=str(bin_dir),
            name="proj",
            log=str(self.log_path),
            sandbox_state="off",
            private_server=0,
            harness="opencode",
            agent="test-agent",
        )

    def _track_log_handles(self):
        """Zeichnet alle Handles auf, die für ``config.log`` geöffnet werden."""
        opened = []
        real_open = builtins.open
        real_path_open = Path.open

        def remember(file, handle):
            try:
                target = os.fspath(file)
            except TypeError:
                return
            if str(target) == str(self.log_path):
                opened.append(handle)

        def tracking_open(file, mode="r", *args, **kwargs):
            handle = real_open(file, mode, *args, **kwargs)
            remember(file, handle)
            return handle

        def tracking_path_open(path, mode="r", *args, **kwargs):
            handle = real_path_open(path, mode, *args, **kwargs)
            remember(str(path), handle)
            return handle

        patches = [
            mock.patch.object(builtins, "open", tracking_open),
            mock.patch.object(Path, "open", tracking_path_open),
        ]
        for patch in patches:
            patch.start()
            self.addCleanup(patch.stop)
        return opened

    def test_popen_failure_returns_127_and_closes_the_log_handle(self):
        """Popen-Fehler: Meldung auf stdout und im Log, kein offenes Handle.

        Vorbedingung: gültige Agentenkonfiguration; ``subprocess.Popen`` wirft
        ``OSError``.
        Aktion: ``run_agent_in``.
        Erwartung: Rückgabe 127; die Fehlermeldung erscheint auf stdout und im
        Laufprotokoll; jedes für das Protokoll geöffnete Handle ist danach
        geschlossen (``with`` um Öffnen und Start).
        Fehlerfall: Das Log-Handle bleibt nach dem Startfehler offen.
        """
        opened = self._track_log_handles()
        stdout = _FakeStdout()
        state = self.module.PackageState(package_id="F1")
        summary = self.module.RunSummary(server_args=[])
        snapshots = []

        def failing_popen(*args, **kwargs):
            # Beim Startversuch muss das ``with``-Handle bereits offen sein;
            # das alte Verhalten öffnete das Protokoll erst im Stream.
            snapshots.append([handle.closed for handle in opened])
            raise OSError("Popen fehlgeschlagen")

        with mock.patch.object(
                self.module.subprocess, "Popen", failing_popen), \
                mock.patch.object(sys, "stdout", stdout):
            code = self.module.run_agent_in(
                self._config(), state, summary, str(self.root), "prompt")

        self.assertEqual(127, code)
        self.assertTrue(
            snapshots, "Popen wurde nicht aufgerufen")
        self.assertTrue(
            any(not closed for closed in snapshots[0]),
            "Beim Startversuch muss das Log-Handle bereits offen sein "
            "(with um Öffnen und Start)",
        )
        self.assertTrue(
            opened, "run_agent_in muss das Laufprotokoll öffnen")
        self.assertTrue(
            all(handle.closed for handle in opened),
            "Nach dem Startfehler darf kein Log-Handle offen bleiben",
        )
        self.assertIn(b"Popen fehlgeschlagen", self.log_path.read_bytes())
        self.assertIn(b"Popen fehlgeschlagen", stdout.buffer.getvalue())


class RunAgentInStructureTest(unittest.TestCase):
    """``run_agent_in`` orchestriert nur noch und bleibt kurz."""

    @classmethod
    def setUpClass(cls):
        cls.tree = ast.parse(RUNNER_SOURCE.read_text(encoding="utf-8"))
        cls.functions = {
            node.name: node for node in cls.tree.body
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
        }

    def test_run_agent_in_has_at_most_50_lines(self):
        node = self.functions.get("run_agent_in")
        self.assertIsNotNone(node, "run_agent_in fehlt")
        length = node.end_lineno - node.lineno + 1
        self.assertLessEqual(
            length, 50,
            "run_agent_in hat %s Zeilen (erlaubt: 50)" % length)

    def test_run_agent_in_delegates_to_named_helpers(self):
        for name in (
            "_build_agent_command",
            "_open_log",
            "_spawn",
            "_wait_and_collect",
        ):
            with self.subTest(helper=name):
                self.assertIn(
                    name, self.functions,
                    "%s fehlt als Funktion auf Modulebene" % name)


@unittest.skipUnless(
    sys.platform.startswith("linux"),
    "Prozessgruppen-Verhalten ist nur unter Linux spezifiziert",
)
class AgentProcessGroupTerminationTest(AgentProcessTestBase):
    """Der Stopp beendet die gesamte Agentengruppe, nicht nur ihren Leiter."""

    VICTIM = (
        "import os, signal, subprocess, sys, time\n"
        "from pathlib import Path\n"
        "signal.signal(signal.SIGTERM, signal.SIG_IGN)\n"
        "child = subprocess.Popen([sys.executable, '-c', "
        "'import signal, time; "
        "signal.signal(signal.SIGTERM, signal.SIG_IGN); time.sleep(60)'])\n"
        "Path(sys.argv[1]).write_text(str(os.getpid()))\n"
        "Path(sys.argv[2]).write_text(str(child.pid))\n"
        "time.sleep(60)\n"
    )

    def wait_for_pids(self, parent_file, child_file, timeout=10.0):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            try:
                return (
                    int(parent_file.read_text(encoding="utf-8")),
                    int(child_file.read_text(encoding="utf-8")),
                )
            except (OSError, ValueError):
                time.sleep(0.02)
        self.fail("Der Agent hat seine PIDs nicht geschrieben")

    def wait_dead(self, pid, timeout=10.0):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if not pid_alive(pid):
                return True
            time.sleep(0.02)
        return False

    def test_stop_ends_the_whole_agent_process_group(self):
        """SIGTERM an die Gruppe wird eskaliert; Leiter und Kind enden.

        Vorbedingung: über ``AgentProcess.start`` gestarteter ``sleep``, der
        ein Kind in derselben Sitzung hat und TERM ignoriert.
        Aktion: SIGTERM an die Gruppe (wirkungslos), danach ``stop()``.
        Erwartung: TERM allein lässt die Gruppe leben; ``stop()`` beendet über
        die KILL-Eskalation Leiter und Kind vollständig.
        Fehlerfall: Die Gruppe überlebt als Waise oder der Stopp trifft nur den
        Leiter.
        """
        parent_file = self.root / "parent.pid"
        child_file = self.root / "child.pid"
        agent = self.module.AgentProcess()
        agent.start(
            [sys.executable, "-c", self.VICTIM,
             str(parent_file), str(child_file)],
            dict(os.environ),
            str(self.log_path),
            cwd=str(self.root),
        )
        process = agent.proc
        group = agent.group
        # Aufräumen in umgekehrter Reihenfolge: erst Gruppe töten, dann ernten.
        self.addCleanup(self.reap, process)
        self.addCleanup(self.kill_group, group)

        parent, child = self.wait_for_pids(parent_file, child_file)
        self.assertEqual(parent, agent.pid)
        self.assertEqual(parent, group)
        self.assertEqual(parent, os.getpgid(parent))
        self.assertEqual(parent, os.getpgid(child))

        # TERM allein reicht bei diesem Agenten nicht (Signale ignoriert).
        os.killpg(group, signal.SIGTERM)
        time.sleep(0.2)
        self.assertTrue(
            pid_alive(parent),
            "Der signalignorierende Agent darf TERM allein überleben")

        agent.stop()

        self.assertTrue(
            self.wait_dead(parent), "Der Agentenleiter überlebt den Stopp")
        self.assertTrue(
            self.wait_dead(child), "Das Kind der Agentengruppe überlebt den Stopp")
        self.assertIsNone(agent.proc)
        self.assertEqual("", agent.pid)
        self.assertEqual("", agent.group)
