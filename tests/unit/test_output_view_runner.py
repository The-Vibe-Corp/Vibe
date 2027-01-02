"""Ausgabeansicht (Läufer): Stream-Erfassung, Relay, Hintergrund-Subagenten und Dashboard.

Aufruf: python3 -m unittest tests.unit.test_output_view_runner -v
"""


import json
import os
import subprocess
import sys
import tempfile
import unittest
from io import StringIO
from pathlib import Path
from threading import Thread
from tests.unit.fixture_support import cleanup_temporary

REPO = Path(__file__).resolve().parents[2]
RUNNER = REPO / "bin" / "vibe-run.sh"

sys.path.insert(0, str(Path(__file__).resolve().parent))
import runner_support as support

MAIN_SESSION = "ses_main"
CHILD_SESSION = "ses_child"
FAKE_COMPLETED_TEXT = "PONG"


def fake_output(subagents=False):
    """Ereignisse im opencode-JSON-Format, wie sie der Läufer filtert."""
    lines = [
        '{"type":"text","sessionID":"%s","part":{"type":"text","text":"Hallo"}}'
        % MAIN_SESSION
    ]
    if subagents:
        lines.append(
            '{"type":"tool_use","sessionID":"%s","part":{"tool":"subagent",'
            '"state":{"status":"completed","input":{"agent":"general",'
            '"description":"Testzusammenfassung","prompt":"Sammle Infos"},'
            '"output":"%s"},"metadata":{"metadata":{"sessionID":"%s"}}}}'
            % (MAIN_SESSION, FAKE_COMPLETED_TEXT, CHILD_SESSION)
        )
        lines.append(
            '{"type":"tool_use","sessionID":"%s","part":{"tool":"subagent",'
            '"state":{"status":"running","input":{"agent":"general",'
            '"description":"Sammlung laeuft","prompt":"War auch läuft"},'
            '"output":""}}}' % MAIN_SESSION
        )
    return "\n".join(lines) + "\n"


class RunnerFixture(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.home = self.root / "home"
        self.agents = self.home / ".config" / "opencode" / "agents"
        support.write_agents(self.agents, "test-agent", "code-reviewer")
        self.project = self.root / "proj"
        support.write_project(
            self.project,
            "TYPE=generic\n"
            "AGENT=tester\n"
            "TESTER=test-agent\n"
            "REVIEWER=code-reviewer\n"
            'VERIFY_PACKAGE="true"\n'
            'VERIFY_FULL="true"\n'
            'VERIFY_TESTS="tests"\n'
            "MAX_RETRIES=0\n",
            feedback=[support.ticket_record("F19", "Testpaket",
                                            type="feedback",
                                            description="Test")],
        )
        self.tool_bin = support.install_runner(self.root / "_toolchain")
        self.fakebin = support.install_fake_tools(self.root)
        support.init_repo(self.project)
        support.commit_all(self.project)
        self.calls = self.root / "opencode.calls"
        self.counter = self.root / "counter"
        self.addCleanup(cleanup_temporary, self.tmp)

    def env(self, subagents=False):
        env = os.environ.copy()
        env["PYTHONPATH"] = str(SRC)
        for key in list(env):
            if (
                key.startswith("VIBE")
                or key.startswith("SANDBOX")
                or key.startswith("FAKE_")
                or key
                in (
                    "AGENT",
                    "TESTER",
                    "REVIEWER",
                    "MAX_RETRIES",
                    "VERIFY_QUICK",
                    "VERIFY_FULL",
                    "VERIFY_PACKAGE",
                    "VERIFY_TESTS",
                    "TMUX",
                    "TMUX_PANE",
                )
            ):
                env.pop(key, None)
        env.update(
            {
                "VIBE": str(self.root),
                "VIBE_INSTALL": str(self.root / "_toolchain"),
                "VIBE_RUNTIME": str(self.root / "_logs"),
                "VIBE_AGENTS_DIR": str(self.agents),
                "HOME": str(self.home),
                "VIBE_NO_CONTAINER": "1",
                "PYTHONDONTWRITEBYTECODE": "1",
                "PATH": str(self.fakebin) + os.pathsep + env.get("PATH", ""),
                "FAKE_ARGS_PATH": str(self.root / "_logs" / "opencode.args"),
                "FAKE_OUTPUT": fake_output(subagents),
                "FAKE_CALLS": str(self.calls),
                "FAKE_COUNTER": str(self.counter),
            }
        )
        return env

    def command(self):
        return ["bash", str(self.tool_bin / "vibe-run.sh"), str(self.project)]

    def run_runner(self, subagents=False):
        result = subprocess.run(
            self.command(),
            env=self.env(subagents=subagents),
            cwd=str(self.project),
            capture_output=True,
            text=True,
            timeout=90,
        )
        log = self.log_text()
        self.assertEqual(
            result.returncode, 0, "Läufer bricht ab:\n" + result.stdout + result.stderr
        )
        self.assertIn(
            "FERTIG",
            log,
            "Läufer hat die Abnahme nicht gemeldet:\n" + log + "\n" + result.stderr,
        )
        return result

    def log_text(self):
        path = self.root / "_logs" / "proj.log"
        return path.read_text(encoding="utf-8") if path.exists() else ""

    def read_state(self):
        path = self.root / "_logs" / "proj.log.state.json"
        if not path.exists():
            return None
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except ValueError:
            self.fail("Zustandsdatei ist kein gültiges JSON: " + path.read_text(encoding="utf-8"))

    def opencode_args(self):
        path = self.root / "_logs" / "opencode.args"
        self.assertTrue(path.exists(), "opencode wurde nicht aufgerufen")
        return [word for word in path.read_text(encoding="utf-8").split("\0") if word]


class RunnerLogTest(RunnerFixture):
    """Menschenlesbares Protokoll statt Roh-JSON (Grundlage der Ausgabeansicht)."""

    def test_runner_logs_only_human_readable_lines(self):
        self.run_runner()

        log = self.log_text()
        self.assertIn("Hallo", log, "Ereignistext fehlt im Laufprotokoll")
        bad = [line for line in log.splitlines() if line.startswith("{")]
        self.assertEqual(
            bad, [], "Roh-JSON-Zeilen dürfen nicht ins menschliche Protokoll:\n" + log
        )

    def test_runner_calls_opencode_with_format_json(self):
        self.run_runner()

        args = self.opencode_args()
        self.assertEqual(
            "run", args[0], "Fake wurde nicht als 'opencode run' aufgerufen: " + repr(args)
        )
        for token in ("--format", "json"):
            self.assertIn(token, args, f"Argument {token} fehlt: {args}")

    def test_runner_without_subagents_writes_no_fake_entries(self):
        """Fehlende Erfassung: keine Attrappen, keine falsche Hauptsession."""
        self.run_runner()

        state = self.read_state()
        if state is not None:
            self.assertEqual(
                state.get("session"),
                MAIN_SESSION,
                f"Hauptsession falsch oder nicht erfasst: {state}",
            )
            self.assertEqual(
                [], state.get("subagents") or [], f"Subagenten erfunden: {state}"
            )

    def test_runner_still_runs_packages_and_verification(self):
        self.run_runner()
        self.assertIn(
            "Arbeitspaket F19",
            self.log_text(),
            "Der Paketlauf selbst wurde durch die Protokollierung beschädigt",
        )


class RunnerSubagentStateTest(RunnerFixture):
    """Erfasste Subagenten in der Zustandsdatei (Grundlage der Subagentenansicht)."""

    def test_state_file_records_completed_and_running_subagents(self):
        """GH-305 AK3: Laufende Überbleibsel werden beim Laufende abgeräumt.

        Vorbedingung: Läufer mit einem abgeschlossenen und einem laufenden
        Subagenten. Früher blieb der laufende Eintrag bis zum nächsten
        Versuch aktiv; GH-305 superseded das — beim Laufende wandern alle
        aktiven Einträge als terminal in ``history[]``.
        Erwartung: Die aktive Liste ist leer; beide Einträge liegen mit
        Agent, Beschreibung, Prompt und Ausgabe in ``history[]``; der
        ehemals laufende Eintrag hat einen Abschlussstatus und ``ended``.
        Fehlerfall: Ein ``running``-Eintrag überlebt das Laufende oder die
        Ausgabe geht verloren.
        """
        self.run_runner(subagents=True)

        state = self.read_state()
        self.assertIsNotNone(state, "Zustandsdatei fehlt nach Subagenten-Ereignissen")
        self.assertEqual(
            state.get("session"), MAIN_SESSION, f"Hauptsession falsch erfasst: {state}"
        )
        entries = state.get("subagents")
        self.assertIsInstance(entries, list, f"subagents keine Liste: {state}")
        self.assertEqual(
            [], entries,
            "GH-305: Nach Laufende darf kein Subagent mehr aktiv sein: "
            + json.dumps(state, ensure_ascii=False))

        retired = next(
            (item for item in (state.get("history") or [])
             if item.get("description") == "Sammlung laeuft"), None)
        self.assertIsNotNone(
            retired,
            "GH-305: Der ehemals laufende Subagent fehlt im Verlauf: "
            + json.dumps(state, ensure_ascii=False))
        self.assertEqual(
            "completed", retired.get("status"),
            f"Der abgeräumte Eintrag ist nicht terminal: {retired}")
        self.assertEqual("general", retired.get("agent"), f"Agent fehlt: {retired}")
        self.assertIsInstance(
            retired.get("ended"), int,
            f"Ended muss als Abschlusszeit gesetzt sein: {retired}")
        self.assertGreater(retired.get("ended"), 0, retired)

        completed = next(
            (item for item in (state.get("history") or [])
             if item.get("session") == CHILD_SESSION), None)
        self.assertIsNotNone(
            completed,
            "Der abgeschlossene Subagent fehlt in history[]: "
            + json.dumps(state, ensure_ascii=False))
        self.assertEqual("general", completed.get("agent"), f"Agent fehlt: {completed}")
        self.assertEqual(
            "Testzusammenfassung",
            completed.get("description"),
            f"Beschreibung fehlt: {completed}",
        )
        self.assertEqual(
            "completed", completed.get("status"), f"Status falsch erfasst: {completed}"
        )
        self.assertIn(
            FAKE_COMPLETED_TEXT,
            str(completed.get("output") or ""),
            f"Ausgabe fehlt: {completed}",
        )
        self.assertIsInstance(
            completed.get("prompt"), str, f"Prompt fehlt (auch leer erlaubt): {completed}"
        )
        self.assertIsInstance(
            completed.get("started"), int, f"Started muss numerisch sein: {completed}"
        )
        self.assertIsInstance(
            completed.get("ended"), int, f"Ended muss numerisch sein: {completed}"
        )
        self.assertIn(
            FAKE_COMPLETED_TEXT, self.log_text(),
            "Die historische Ausgabe fehlt im Laufprotokoll")


# ===========================================================================
# Unit-Abnahme (Teil 2): Erfassung der Hauptsession im Protokollfilter
# ===========================================================================

import importlib.machinery
import importlib.util
import json
import os
import re
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

BIN = REPO / "bin"
SRC = REPO / "src"
PKG = SRC / "vibe"
RUNS = PKG / "vibe_runs.py"
# GH-150: Die Filterzuweisungen liegen im Python-Läufer.
RUNNER_ap19 = PKG / "vibe_runner.py"

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(SRC))
import runner_support as support  # noqa: E402

MODULE = None


def load_module():
    """Lädt bin/vibe_runs.py als Testunterlage (ohne Installation)."""
    global MODULE
    if MODULE is None:
        loader = importlib.machinery.SourceFileLoader(
            "vibe_runs_ap19_capture_under_test", str(RUNS))
        spec = importlib.util.spec_from_loader(loader.name, loader)
        module = importlib.util.module_from_spec(spec)
        loader.exec_module(module)
        MODULE = module
    return MODULE


def capture_text_event(session, text="Antwort"):
    """Ereignis, wie es opencode --format json je Nachricht ausgibt."""
    return {
        "type": "text",
        "sessionID": session,
        "part": {"type": "text", "text": text},
    }


def json_line(event):
    return json.dumps(event, ensure_ascii=False) + "\n"


# ===========================================================================
# Live-Protokoll: Ausgabe des Hauptagenten erreicht die Ausgabeansicht,
# während der Agent noch läuft (Voraussetzung für /api/stream im Dashboard).
# ===========================================================================

RUNNER_MODULE = None


def load_runner_module():
    """Lädt bin/vibe_runner.py als Testunterlage (ohne Installation)."""
    global RUNNER_MODULE
    if RUNNER_MODULE is None:
        name = "vibe_runner_live_output_under_test"
        loader = importlib.machinery.SourceFileLoader(name, str(RUNNER_ap19))
        spec = importlib.util.spec_from_loader(loader.name, loader)
        module = importlib.util.module_from_spec(spec)
        sys.modules[name] = module
        loader.exec_module(module)
        RUNNER_MODULE = module
    return RUNNER_MODULE


class BlockingPipeAgent:
    """Agenten-Attrappe, deren Ausgabe über eine noch offene Pipe kommt.

    ``wait()`` blockiert nicht: Die Pipe liefert erst am Ende ein EOF, genau
    wie bei einem laufenden Agentenprozess.
    """

    def __init__(self, stdout):
        self.stdout = stdout
        self.waited = False

    def wait(self):
        self.waited = True
        return 0


class AgentOutputStreamingTest(unittest.TestCase):
    """Das Laufprotokoll wächst, solange der Hauptagent arbeitet.

    Die Ausgabeansicht liest ``bin/vibe.log``; wird die Datei erst beim
    Prozessende gefüllt, zeigt sie während des Laufs nur Subagenten (die live
    vom opencode-Server kommen).
    """

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(cleanup_temporary, self.tmp)
        self.root = Path(self.tmp.name)
        self.log_path = self.root / "vibe.log"
        self.module = load_runner_module()
        self.config = support.runner_config(
            self.module, log=str(self.log_path))
        # Einfacher Pfad: keine Filter-Pipeline, die Pipe wird direkt gelesen.
        self.summary = support.runner_summary(
            self.module, stream_filter=["cat"])
        # _stream_agent_output spiegelt jede Zeile zusätzlich nach stdout.
        self.stdout = StringIO()
        self.addCleanup(setattr, sys, "stdout", sys.stdout)
        sys.stdout = self.stdout

    def _log_bytes(self):
        try:
            return self.log_path.read_bytes()
        except FileNotFoundError:
            return b""

    def _wait_for_marker(self, marker, timeout):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if marker.encode("utf-8") in self._log_bytes():
                return True
            time.sleep(0.02)
        return False

    def test_output_is_in_the_log_before_the_agent_exits(self):
        """Eine Zeile des laufenden Agenten steht sofort im Protokoll.

        Vorbedingung: der echte ``_stream_agent_output`` mit ``LOG`` auf eine
        temporäre Datei und einer OS-Pipe als Agentenausgabe (noch offen).
        Aktion: eine eindeutige Zeile schreiben, danach höchstens 2 s warten.
        Erwartung: Die Zeile steht im Protokoll, bevor die Pipe geschlossen
        wird, und wird weiterhin nach stdout gespiegelt.
        Fehlerfall: Das Protokoll bleibt während des Laufs leer und füllt sich
        erst beim Prozessende; die Ausgabeansicht zeigt dann nur Subagenten.
        """
        read_fd, write_fd = os.pipe()
        reader = os.fdopen(read_fd, "rb")
        agent = BlockingPipeAgent(reader)
        marker = "Hauptagent-Zeile-%d-%d" % (os.getpid(), time.time_ns())
        result = {}

        def stream_output():
            try:
                with open(self.log_path, "ab") as log_handle:
                    result["code"] = self.module._stream_agent_output(
                        self.config, self.summary, agent, str(self.root),
                        log_handle)
            except BaseException as exc:  # noqa: BLE001 - im Thread sichtbar machen
                result["error"] = exc

        thread = Thread(
            target=stream_output, name="stream-agent-output", daemon=True)
        thread.start()
        try:
            os.write(write_fd, (marker + "\n").encode("utf-8"))
            appeared = self._wait_for_marker(marker, timeout=2.0)
            self.assertTrue(
                appeared,
                "Die Ausgabe des Hauptagenten muss schon während des Laufs im "
                "Protokoll stehen (Datei %s), nicht erst beim Prozessende; "
                "sonst bleibt die Ausgabeansicht leer. Bisher im Protokoll: %r "
                "(Stream-Ergebnis: %r)"
                % (self.log_path, self._log_bytes(), result),
            )
        finally:
            os.close(write_fd)
            thread.join(5.0)

        self.assertFalse(
            thread.is_alive(), "Der Ausgabestream hängt nach dem Prozessende")
        self.assertNotIn("error", result, "Der Ausgabestream brach ab: %r" % result)
        self.assertEqual(0, result.get("code"), "Exit-Code des Streams: %r" % result)
        self.assertTrue(agent.waited, "Der Agentenprozess wurde nicht abgewartet")
        self.assertIn(marker, self._log_bytes().decode("utf-8", "replace"),
                      "Die Zeile fehlt am Ende im Protokoll")
        self.assertIn(
            marker, self.stdout.getvalue(),
            "Die Ausgabe wird nicht mehr nach stdout gespiegelt",
        )


PROJECT_ENV = (
    "TYPE=generic\n"
    "AGENT=test-agent\n"
    "TESTER=test-agent\n"
    "REVIEWER=code-reviewer\n"
    'VERIFY_PACKAGE="true"\n'
    'VERIFY_FULL="true"\n'
    'VERIFY_TESTS="tests"\n'
    "MAX_RETRIES=1\n"
)


class StreamCaptureFixture(unittest.TestCase):
    """Temporärer Laufzeitordner, echtes Projekt, Aufruf über den Filter-CLI."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.runtime = self.root / "_logs"
        self.runtime.mkdir(parents=True)
        self.project = self.root / "proj"
        self.project.mkdir(parents=True)
        self.state_path = self.runtime / "proj.log.state.json"
        self.sessions_path = self.runtime / "sessions.json"
        self.addCleanup(cleanup_temporary, self.tmp)
        self.module = load_module()

    # ---------- Helfer ----------

    def stream_args(self, sessions=True, run_id="", attempt=True,
                    state=None):
        args = [
            sys.executable, str(RUNS), "stream",
            "--state", str(state or self.state_path),
        ]
        if attempt:
            args.append("--attempt")
        if sessions:
            args += [
                "--sessions", str(self.sessions_path),
                "--session-project", str(self.project),
                "--session-name", "proj",
                "--session-agent", "vibe-agent",
                "--session-harness", "opencode",
            ]
            if run_id:
                args += ["--session-run", run_id]
        return args

    def run_stream(self, events, sessions=True, run_id="", attempt=True):
        """Leitet die Ereignisse einmal durch den Filter; liefert stdout."""
        payload = "".join(json_line(event) for event in events)
        completed = subprocess.run(
            self.stream_args(sessions=sessions, run_id=run_id,
                             attempt=attempt),
            input=payload,
            env=dict(os.environ, PYTHONPATH=str(SRC)),
            capture_output=True,
            text=True,
            timeout=60,
        )
        self.assertEqual(
            0, completed.returncode,
            "Der Protokollfilter brach ab: " + completed.stdout + completed.stderr,
        )
        return completed.stdout

    def write_state(self, session, subagents=None):
        self.state_path.write_text(
            json.dumps({"session": session, "subagents": subagents or []},
                       ensure_ascii=False),
            encoding="utf-8",
        )

    def entries(self):
        if not self.sessions_path.exists():
            return []
        data = json.loads(self.sessions_path.read_text(encoding="utf-8"))
        return data.get("sessions") or []

    def sessions_of_entries(self):
        return [entry.get("session") for entry in self.entries()]


class StreamCaptureTest(StreamCaptureFixture):
    """AK2/AK5: Erfassung der Hauptsession durch den Protokollfilter."""

    def test_main_session_is_captured_with_all_given_values(self):
        """Vorbedingung: leeres Register, Projekt und Filteraufruf mit allen
        Zusatzangaben.
        Aktion: ein Ereignis der Hauptsession durch den Filter leiten.
        Erwartung: genau ein Registereintrag mit Kennung, realem Projektpfad,
        Projektname, Agent und Harness; ``run_id`` bleibt leer.
        Fehlerfall: kein Eintrag oder falsche Zuordnung.
        """
        self.run_stream([capture_text_event("ses_attempt1", "Antwort 1")])

        entries = self.entries()
        self.assertEqual(1, len(entries),
                         "Die Hauptsession wurde nicht erfasst: " + repr(entries))
        entry = entries[0]
        self.assertEqual("ses_attempt1", entry.get("session"), entry)
        self.assertEqual(
            os.path.realpath(str(self.project)),
            os.path.realpath(str(entry.get("project"))),
            "Der Eintrag hält nicht den realen Projektpfad: " + repr(entry),
        )
        self.assertEqual("proj", entry.get("name"), entry)
        self.assertEqual("vibe-agent", entry.get("agent"), entry)
        self.assertEqual("opencode", entry.get("harness"), entry)
        self.assertEqual("", entry.get("run_id"), entry)

    def test_session_run_value_is_stored_in_the_entry(self):
        """Vorbedingung: Filteraufruf mit ``--session-run lauf-4711``.
        Aktion: ein Hauptsession-Ereignis leiten.
        Erwartung: ``run_id`` des Eintrags ist exakt ``lauf-4711``.
        Fehlerfall: Lauf-ID fehlt oder wird verfälscht (Zustandsableitung
        wäre dann „unbekannt“).
        """
        self.run_stream([capture_text_event("ses_attempt1")], run_id="lauf-4711")

        entries = self.entries()
        self.assertEqual(1, len(entries), entries)
        self.assertEqual("lauf-4711", entries[0].get("run_id"), entries[0])

    def test_without_sessions_option_nothing_is_written(self):
        """AK6: Vorbedingung: Filteraufruf ohne ``--sessions``.
        Aktion: Hauptsession-Ereignis leiten.
        Erwartung: keine ``sessions.json``; die Ausgabe bleibt die bisherige
        ``[Session]``-Zeile (Rückwärtskompatibilität).
        Fehlerfall: Registerdatei entsteht oder Ausgabe weicht ab.
        """
        stdout = self.run_stream(
            [capture_text_event("ses_attempt1", "Antwort 1")], sessions=False
        )

        self.assertFalse(
            self.sessions_path.exists(),
            "Ohne --sessions wurde ein Sessionregister geschrieben: "
            + str(self.sessions_path),
        )
        self.assertIn("[Session] ses_attempt1", stdout,
                      "Bestehende Ausgabe verändert: " + stdout)
        self.assertIn("Antwort 1", stdout, stdout)

    def test_child_session_events_never_create_entries(self):
        """Vorbedingung: Hauptsession ``ses_main`` bereits im Zustand.
        Aktion: Ereignisse der Hauptsession und einer Kind-Session leiten
        (``--attempt``: die Kind-Session ist ein Subagent).
        Erwartung: nur ``ses_main`` steht im Register; die Kind-Session nie.
        Fehlerfall: Subagenten-Sessions erscheinen als fortsetzbare Sessions.
        """
        self.write_state("ses_main")

        self.run_stream([
            capture_text_event("ses_main", "Haupt"),
            capture_text_event("ses_kind", "Kind"),
        ])

        self.assertEqual(["ses_main"], self.sessions_of_entries(),
                         "Kind-Session wurde als Hauptsession erfasst")

    def test_pi_session_header_never_creates_an_entry(self):
        """Vorbedingung: leerer Zustand, Pi-Ereignisstrom.
        Aktion: Pi-Session-Header und eine Nachricht leiten.
        Erwartung: kein Registereintrag (Pi läuft mit ``--no-session``; die
        Kennung ist ephemeral).
        Fehlerfall: Pi-Kennung wird erfasst und wäre fälschlich fortsetzbar.
        """
        self.run_stream([
            {"type": "session", "id": "pi_ses_4711"},
            {
                "type": "message_end",
                "message": {
                    "role": "assistant",
                    "content": [{"type": "text", "text": "Pi-Antwort"}],
                },
            },
        ])

        self.assertEqual([], self.entries(),
                         "Pi-Session-Header erzeugte einen Eintrag: "
                         + repr(self.entries()))

    def test_text_only_session_is_captured_when_promoted_at_stream_end(self):
        """Vorbedingung: Zustand hält ``ses_alt``; Strom ohne ``--attempt``
        mit ausschließlich Text einer fremden Session (F25-Zweitversuch).
        Aktion: Strom leiten.
        Erwartung: die am Stromende übernommene Hauptsession ``ses_neu``
        steht im Register; ``ses_alt`` nicht (in diesem Strom nie gesehen).
        Fehlerfall: die Übernahme am Stromende wird nicht erfasst und die
        Session bleibt unauffindbar.
        """
        self.write_state("ses_alt")

        self.run_stream(
            [capture_text_event("ses_neu", "Zweiter Versuch")], attempt=False
        )

        state = json.loads(self.state_path.read_text(encoding="utf-8"))
        self.assertEqual("ses_neu", state.get("session"),
                         "Vorbedingung nicht erfüllt: " + repr(state))
        self.assertEqual(["ses_neu"], self.sessions_of_entries(),
                         "Text-only-Übernahme am Stromende wurde nicht erfasst")

    def test_hard_aborted_stream_keeps_the_entry(self):
        """AK5: Vorbedingung: laufender Filterprozess mit ``--session-run``.
        Aktion: ein Hauptsession-Ereignis einspeisen, auf den Registereintrag
        warten und den Prozess hart beenden (SIGKILL, wie ein Absturz).
        Erwartung: der Eintrag existiert weiterhin, trägt die Lauf-ID und ist
        über ``session_overview`` mit Zustand des Laufs auffindbar.
        Fehlerfall: der Eintrag entsteht erst am Stromende und geht beim
        Abbruch verloren.
        """
        self.module.RunRegistry(str(self.runtime)).start(
            project=str(self.project), name="proj", key="proj",
            agent="vibe-agent", session="vibe-proj", run_id="lauf-4711",
            state="running",
        )
        process = subprocess.Popen(
            self.stream_args(run_id="lauf-4711"),
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            env=dict(os.environ, PYTHONPATH=str(SRC)),
            text=True,
        )
        try:
            process.stdin.write(json_line(capture_text_event("ses_attempt1", "Anfang")))
            process.stdin.flush()

            deadline = time.time() + 20
            while time.time() < deadline and not self.entries():
                time.sleep(0.05)
            self.assertEqual(
                ["ses_attempt1"], self.sessions_of_entries(),
                "Der Eintrag entstand nicht vor dem Abbruch des Stroms",
            )
        finally:
            process.kill()
            process.wait(timeout=20)
            for stream in (process.stdin, process.stdout, process.stderr):
                try:
                    stream.close()
                except OSError:
                    pass

        entries = self.entries()
        self.assertEqual(
            1, len(entries),
            "Nach dem Hartabbruch fehlt der Eintrag: " + repr(entries),
        )
        self.assertEqual("lauf-4711", entries[0].get("run_id"), entries[0])

        overview = self.module.session_overview(
            str(self.runtime), project=str(self.project))
        self.assertEqual(
            ["ses_attempt1"], [item["session"] for item in overview],
            "Die abgebrochene Session ist nicht auffindbar: " + repr(overview),
        )
        self.assertEqual("running", overview[0].get("state"), overview[0])
        self.assertEqual("läuft", overview[0].get("state_label"), overview[0])


class RunnerWiringTest(unittest.TestCase):
    """AK5: ``_build_stream_filter(config, summary, ...)`` liefert die
    Erfassungsargumente als Verhalten, nicht als Quelltextmuster."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(cleanup_temporary, self.tmp)
        self.root = Path(self.tmp.name)
        self.runs_py = self.root / "vibe_runs.py"
        self.runs_py.write_text("", encoding="utf-8")
        self.module = load_runner_module()
        self.config = self.build_config()
        self.summary = support.runner_summary(self.module)

    def build_config(self, **overrides):
        values = dict(
            project="/projekt",
            runtime="/laufzeit",
            name="proj",
            agent="test-agent",
            harness="opencode",
            run_id="lauf-4711",
            log="/laufzeit/proj.log",
            runs_py=str(self.runs_py),
        )
        values.update(overrides)
        return support.runner_config(self.module, **values)

    def pairs(self, argv):
        return dict(zip(argv, argv[1:]))

    def test_preflight_filter_captures_without_run_id(self):
        """Vorbedingung: ``with_run=False`` ohne Arbeitskopie.
        Aktion: Filter bauen.
        Erwartung: ``--sessions`` samt ``sessions.json`` sowie Projekt,
        Name, Agent und Harness; keine Lauf-ID.
        Fehlerfall: Preflight-Sessions tragen eine falsche/fehlende Zuordnung
        oder werden gar nicht erfasst.
        """
        argv = self.module._build_stream_filter(self.config, self.summary)

        pairs = self.pairs(argv)
        self.assertEqual(
            os.path.join("/laufzeit", "sessions.json"),
            pairs.get("--sessions"),
            "--sessions nutzt nicht RUNTIME/sessions.json: " + repr(argv),
        )
        self.assertEqual("/projekt", pairs.get("--session-project"), argv)
        self.assertEqual("proj", pairs.get("--session-name"), argv)
        self.assertEqual("test-agent", pairs.get("--session-agent"), argv)
        self.assertEqual("opencode", pairs.get("--session-harness"), argv)
        self.assertNotIn("--session-run", argv)

    def test_package_filter_contains_the_run_id_when_asked(self):
        """Vorbedingung: ``with_run=True``.
        Aktion: Filter bauen.
        Erwartung: ``--session-run`` samt Lauf-ID.
        Fehlerfall: Paketsessions bleiben ohne Lauf-ID (Zustand „unbekannt“).
        """
        argv = self.module._build_stream_filter(
            self.config, self.summary, with_run=True)

        self.assertEqual("lauf-4711", self.pairs(argv).get("--session-run"), argv)

    def test_worktree_filter_binds_the_package_context(self):
        """Vorbedingung: ``with_worktree=True`` und ein Paketzustand.
        Aktion: Filter bauen.
        Erwartung: Arbeitskopie, Paket und Branch stehen im Filteraufruf.
        Fehlerfall: Paketsessions landen ohne Arbeitskopie im Register.
        """
        state = support.runner_state(
            self.module,
            package_id="F1",
            worktree="/arbeitskopie",
            branch="feature/test/f1",
        )

        argv = self.module._build_stream_filter(
            self.config, self.summary, with_run=True, with_worktree=True,
            state=state)

        pairs = self.pairs(argv)
        self.assertEqual("/arbeitskopie", pairs.get("--session-worktree"), argv)
        self.assertEqual("F1", pairs.get("--session-package"), argv)
        self.assertEqual("feature/test/f1", pairs.get("--session-branch"), argv)

    def test_missing_run_registry_keeps_the_plain_cat_filter(self):
        """Ohne ``vibe_runs.py`` bleibt der Filter ``cat``."""
        config = self.build_config(runs_py=str(self.root / "fehlt.py"))

        self.assertEqual(
            ["cat"], self.module._build_stream_filter(config, self.summary))


class RunnerCaptureFixture(unittest.TestCase):
    """Läufer, opencode-Attrappe und isoliertes Projekt mit einem Paket."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.home = self.root / "home"
        self.agents = self.home / ".config" / "opencode" / "agents"
        support.write_agents(self.agents, "test-agent", "code-reviewer")
        self.install = self.root / "_toolchain"
        self.tool_bin = support.install_runner(self.install)
        # Echte Harness-Schicht, damit der Läufer den Produktionspfad benutzt.
        for name in ("vibe_harness.py", "vibe_opencode.py", "vibe_storage.py"):
            (self.tool_bin / name).write_text(
                (PKG / name).read_text(encoding="utf-8"), encoding="utf-8"
            )
        (self.tool_bin / "vibe").write_text(support.FAKE_VIBE, encoding="utf-8")
        (self.tool_bin / "vibe").chmod(0o755)
        self.runtime = self.root / "_logs"
        self.project = self.root / "proj"
        support.init_repo(self.project)
        support.write_project(
            self.project, PROJECT_ENV,
            feedback=[support.ticket_record(
                "AP19", "Sessionerfassung", description="Test")],
        )
        support.commit_all(self.project, "Ausgangsstand")
        self.calls = self.root / "calls.log"
        self.counter = self.root / "counter"
        self.args = self.root / "opencode.args"
        self.fakebin = support.install_fake_tools(self.root)
        self.addCleanup(cleanup_temporary, self.tmp)
        self.module = load_module()

    def env(self, **extra):
        env = os.environ.copy()
        env["PYTHONPATH"] = str(SRC)
        for key in list(env):
            if (
                key.startswith("VIBE")
                or key.startswith("SANDBOX")
                or key.startswith("FAKE_")
                or key in (
                    "AGENT", "TESTER", "REVIEWER", "MAX_RETRIES",
                    "VERIFY_QUICK", "VERIFY_FULL", "VERIFY_PACKAGE",
                    "VERIFY_TESTS",
                )
            ):
                env.pop(key, None)
        env.update({
            "VIBE": str(self.root),
            "VIBE_INSTALL": str(self.install),
            "VIBE_RUNTIME": str(self.runtime),
            "VIBE_AGENTS_DIR": str(self.agents),
            "VIBE_LOGNAME": "proj",
            "VIBE_RETRY_DELAY": "0",
            "HOME": str(self.home),
            "VIBE_NO_CONTAINER": "1",
            "PYTHONDONTWRITEBYTECODE": "1",
            "PATH": str(self.fakebin) + os.pathsep + env.get("PATH", ""),
            "FAKE_CALLS": str(self.calls),
            "FAKE_COUNTER": str(self.counter),
            "FAKE_ARGS_PATH": str(self.args),
        })
        env.update(extra)
        return env

    def run_runner(self, **extra):
        return subprocess.run(
            ["bash", str(self.tool_bin / "vibe-run.sh"), str(self.project)],
            cwd=str(self.project),
            env=self.env(**extra),
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            timeout=180,
        )

    def log_text(self):
        path = self.runtime / "proj.log"
        return path.read_text(encoding="utf-8") if path.exists() else ""

    def session_entries(self):
        path = self.runtime / "sessions.json"
        if not path.exists():
            return []
        data = json.loads(path.read_text(encoding="utf-8"))
        return data.get("sessions") or []

    def runs(self):
        path = self.runtime / "runs.json"
        if not path.exists():
            return []
        return json.loads(path.read_text(encoding="utf-8")).get("runs") or []


class RunnerCaptureTest(RunnerCaptureFixture):
    """AK5: der echte Läuferlauf erfasst seine Hauptsession mit Lauf-ID."""

    def test_runner_captures_the_package_session_with_its_run_id(self):
        """Vorbedingung: Projekt mit einem offenen Paket, opencode-Attrappe
        liefert die Session ``ses_attempt1``.
        Aktion: den Läufer vollständig ausführen.
        Erwartung: ``sessions.json`` enthält diese Session mit Projektpfad,
        Projektname, Agent, Harness opencode und der Lauf-ID des Laufs; die
        Session ist danach mit Zustand „abgeschlossen“ auffindbar.
        Fehlerfall: keine Erfassung oder Eintrag ohne Lauf-ID (dann wäre der
        Zustand „unbekannt“ und die Session nicht gezielt fortsetzbar).
        """
        result = self.run_runner(FAKE_MODE_SEQUENCE="complete")

        self.assertEqual(
            0, result.returncode,
            "Läufer bricht ab:\n" + result.stdout + result.stderr,
        )
        log = self.log_text()
        self.assertIn("FERTIG", log, "Lauf ohne Abnahme:\n" + log)

        runs = self.runs()
        self.assertEqual(1, len(runs), "Laufregister unerwartet: " + repr(runs))
        run_id = runs[0].get("id")

        entries = [entry for entry in self.session_entries()
                   if entry.get("session") == "ses_attempt1"]
        self.assertEqual(
            1, len(entries),
            "Die Paketsession wurde nicht erfasst: "
            + repr(self.session_entries()),
        )
        entry = entries[0]
        self.assertEqual(run_id, entry.get("run_id"),
                         "Der Eintrag trägt nicht die Lauf-ID: " + repr(entry))
        self.assertEqual("proj", entry.get("name"), entry)
        self.assertEqual("test-agent", entry.get("agent"), entry)
        self.assertEqual("opencode", entry.get("harness"), entry)
        self.assertEqual(
            os.path.realpath(str(self.project)),
            os.path.realpath(str(entry.get("project"))),
            "Der Eintrag hält nicht den realen Projektpfad: " + repr(entry),
        )

        overview = self.module.session_overview(
            str(self.runtime), project=str(self.project))
        found = [item for item in overview
                 if item.get("session") == "ses_attempt1"]
        self.assertEqual(
            1, len(found),
            "Die Session ist nicht auffindbar: " + repr(overview),
        )
        self.assertEqual("finished", found[0].get("state"), found[0])
        self.assertEqual("abgeschlossen", found[0].get("state_label"), found[0])


# ===========================================================================
# Unit-Abnahme (Teil 2): Live-Erfassung von Subagenten im Stream-Filter
# ===========================================================================

import io
import json
import sys
import tempfile
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(SRC))

from vibe import vibe_runs  # noqa: E402

MAIN_SESSION_b11 = "ses_main_b11"
CHILD_A = "ses_kind_a"
CHILD_B = "ses_kind_b"
RUNNING_C = "ses_kind_laufend"


def relay_text_event(session, text):
    return {"type": "text", "sessionID": session,
            "part": {"type": "text", "text": text}}


def reasoning_event(session, text):
    return {"type": "reasoning", "sessionID": session,
            "part": {"type": "text", "text": text}}


def tool_event(session, tool, command):
    return {"type": "tool_use", "sessionID": session,
            "part": {"tool": tool,
                     "state": {"status": "running",
                               "input": {"command": command}}}}


def completed_task_event(session, child, output):
    return {
        "type": "tool_use",
        "sessionID": session,
        "part": {
            "tool": "task",
            "state": {
                "status": "completed",
                "input": {"agent": "general", "description": "Kind " + child},
                "metadata": {"metadata": {"sessionID": child}},
                "output": output,
            },
        },
    }


class StreamRelayFixture(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(cleanup_temporary, self.tmp)
        self.state_path = Path(self.tmp.name) / "proj.log.state.json"

    def feed(self, events, raw_lines=()):
        payload = "\n".join([json.dumps(event, ensure_ascii=False)
                             for event in events] + list(raw_lines)) + "\n"
        emitted = []
        vibe_runs.stream_events(
            io.StringIO(payload), emitted.append, str(self.state_path))
        return emitted

    def state(self):
        return vibe_runs.load_subagent_state(str(self.state_path))

    def entry(self, session):
        return next((item for item in self.state()["subagents"]
                     if item.get("session") == session), None)

    def establish_main(self):
        self.feed([relay_text_event(MAIN_SESSION_b11, "Hauptagent arbeitet")])


class LiveChildCaptureTest(StreamRelayFixture):
    """AK7: fremde sessionID -> laufender Subagent mit Teilausgabe."""

    def test_child_session_events_create_a_running_subagent_with_output(self):
        """AK7: Kind-Ereignisse erzeugen einen laufenden Subagenten.

        Vorbedingung: leerer Zustand, Hauptsession-Ereignis zuerst.
        Aktion: Text, Denken und Werkzeug des Kindes ses_kind_a.
        Erwartung: Hauptsession bleibt ses_main_b11; ein Eintrag ses_kind_a,
        Status running, ended 0; Ausgabe enthält Text, "[Denken] " und
        "[Werkzeug] bash" samt "ls -la".
        Fehlerfall: Kein Eintrag, überschriebene Hauptsession oder fehlende
        Teilausgabe.
        """
        self.establish_main()

        self.feed([
            relay_text_event(CHILD_A, "Teilausgabe A"),
            reasoning_event(CHILD_A, "Kind denkt nach"),
            tool_event(CHILD_A, "bash", "ls -la"),
        ])

        state = self.state()
        self.assertEqual(
            MAIN_SESSION_b11, state["session"],
            "Die Hauptsession wurde durch Kind-Ereignisse überschrieben: "
            + json.dumps(state, ensure_ascii=False))
        entry = self.entry(CHILD_A)
        self.assertIsNotNone(
            entry, "Für die Kind-Session wurde kein laufender Subagent "
                   "angelegt: " + json.dumps(state, ensure_ascii=False))
        self.assertEqual("running", entry.get("status"), entry)
        self.assertEqual(0, entry.get("ended"), entry)
        self.assertIsInstance(entry.get("started"), int, entry)
        output = str(entry.get("output") or "")
        for expected in ("Teilausgabe A", "[Denken] Kind denkt nach",
                         "[Werkzeug] bash", "ls -la"):
            self.assertIn(expected, output,
                          f"Teilausgabe {expected!r} fehlt in {output!r}")

    def test_two_child_sessions_are_tracked_in_parallel(self):
        """AK7: zwei parallele Kinder werden getrennt erfasst.

        Vorbedingung: Hauptsession erfasst.
        Aktion: verschachtelte Text-/Werkzeugereignisse von ses_kind_a und
        ses_kind_b.
        Erwartung: zwei laufende Einträge; A-Ausgabe nur in A, B-Ausgabe nur
        in B; kein Eintrag für die Hauptsession.
        Fehlerfall: Eintrag fehlt, Ausgaben vermischt oder Hauptsession als
        Subagent erfunden.
        """
        self.establish_main()

        self.feed([
            relay_text_event(CHILD_A, "A-ERSTE-4711"),
            relay_text_event(CHILD_B, "B-ERSTE-4711"),
            reasoning_event(CHILD_A, "A-DENKEN-4711"),
            tool_event(CHILD_B, "bash", "b-command-4711"),
            relay_text_event(CHILD_A, "A-ZWEITE-4711"),
        ])

        entries = {item.get("session"): item
                   for item in self.state()["subagents"]}
        self.assertEqual(
            {CHILD_A, CHILD_B}, set(entries),
            "Nicht genau die beiden laufenden Kinder wurden erfasst: "
            + json.dumps(list(entries), ensure_ascii=False))
        output_a = str(entries[CHILD_A].get("output") or "")
        output_b = str(entries[CHILD_B].get("output") or "")
        self.assertIn("A-ERSTE-4711", output_a, output_a)
        self.assertIn("A-ZWEITE-4711", output_a, output_a)
        self.assertIn("[Denken] A-DENKEN-4711", output_a, output_a)
        self.assertNotIn("B-ERSTE-4711", output_a,
                         "Ausgabe von B landete bei A: " + output_a)
        self.assertIn("B-ERSTE-4711", output_b, output_b)
        self.assertIn("b-command-4711", output_b, output_b)
        self.assertNotIn("A-ERSTE-4711", output_b,
                         "Ausgabe von A landete bei B: " + output_b)
        self.assertEqual("running", entries[CHILD_A].get("status"), entries)
        self.assertEqual("running", entries[CHILD_B].get("status"), entries)

    def test_task_completion_ends_the_matching_child_only(self):
        """AK7: task/completed beendet genau das zugehörige Kind.

        Vorbedingung: ses_kind_a und ses_kind_b laufen aus dem Ereignisstrom.
        Aktion: task/completed-Ereignis der Hauptsession mit Kind A.
        Erwartung: A verlässt die aktive Liste und liegt mit ended ungleich 0
        sowie seiner Ausgabe in ``history[]``; B bleibt aktiv mit running und
        ended 0; Hauptsession unverändert.
        Fehlerfall: Abschluss ignoriert, falsches Kind entfernt, Ausgabe
        verloren oder beide beendet.
        """
        self.establish_main()
        self.feed([relay_text_event(CHILD_A, "A-läuft"),
                   relay_text_event(CHILD_B, "B-läuft")])

        self.feed([completed_task_event(MAIN_SESSION_b11, CHILD_A, "FERTIG-A")])

        self.assertIsNone(
            self.entry(CHILD_A),
            "Kind A blieb nach Abschluss in der aktiven Liste: "
            + json.dumps(self.state(), ensure_ascii=False))
        finished_a = next(
            (item for item in (self.state().get("history") or [])
             if item.get("session") == CHILD_A), None)
        self.assertIsNotNone(
            finished_a, "Der abgeschlossene Eintrag fehlt in history[]")
        self.assertEqual("completed", finished_a.get("status"), finished_a)
        self.assertNotEqual(0, finished_a.get("ended"), finished_a)
        self.assertIn("FERTIG-A", str(finished_a.get("output") or ""), finished_a)

        entry_b = self.entry(CHILD_B)
        self.assertIsNotNone(entry_b, "Kind B fehlt")
        self.assertEqual("running", entry_b.get("status"),
                         f"Kind B wurde fälschlich beendet: {entry_b}")
        self.assertEqual(0, entry_b.get("ended"), entry_b)
        self.assertIn("B-läuft", str(entry_b.get("output") or ""), entry_b)
        self.assertEqual(MAIN_SESSION_b11, self.state()["session"])


class NoInventionTest(StreamRelayFixture):
    """AK7: ohne Kind-Ereignisse entstehen keine Subagenten."""

    def test_events_without_child_sessions_invent_no_subagents(self):
        """AK7: nur Hauptsession-Ereignisse erzeugen keine Subagenten.

        Vorbedingung: leerer Zustand.
        Aktion: Text, Denken und gewöhnliches Werkzeug der Hauptsession.
        Erwartung: Kein Subagenteneintrag; Hauptsession bleibt erfasst.
        Fehlerfall: Erfundene Subagenten.
        """
        self.feed([
            relay_text_event(MAIN_SESSION_b11, "Haupttext"),
            reasoning_event(MAIN_SESSION_b11, "Hauptdenken"),
            tool_event(MAIN_SESSION_b11, "bash", "git status"),
        ])

        state = self.state()
        self.assertEqual(MAIN_SESSION_b11, state["session"], state)
        self.assertEqual([], state["subagents"],
                         "Der Filter hat Subagenten erfunden: "
                         + json.dumps(state, ensure_ascii=False))


class RobustnessTest(StreamRelayFixture):
    """AK7: defekte Zeilen schaden der Erfassung nicht."""

    def test_broken_lines_do_not_break_capture(self):
        """AK7: defekte JSON-Zeile, danach Kind-Ereignis.

        Vorbedingung: Hauptsession erfasst.
        Aktion: Zeile "{kaputt" und anschließend ein Kind-Text.
        Erwartung: Kein Absturz; Kind wird laufend erfasst; die defekte Zeile
        bleibt im Klartext sichtbar; Zustandsdatei ist gültiges JSON.
        Fehlerfall: Ausnahme, verlorene Erfassung oder beschädigter Zustand.
        """
        self.establish_main()

        emitted = self.feed(
            [relay_text_event(CHILD_A, "TROTZ-FEHLER-4711")], raw_lines=["{kaputt"])

        self.assertTrue(any("kaputt" in line for line in emitted),
                        "Die defekte Zeile verschwand aus dem Klartext: "
                        + repr(emitted))
        entry = self.entry(CHILD_A)
        self.assertIsNotNone(entry, "Kind nach defekter Zeile nicht erfasst")
        self.assertIn("TROTZ-FEHLER-4711", str(entry.get("output") or ""))
        json.loads(self.state_path.read_text(encoding="utf-8"))


class BoundedStateTest(StreamRelayFixture):
    """AK6/7: Zustandsdatei wächst nicht unbegrenzt."""

    def test_state_file_stays_bounded_with_many_finished_subagents(self):
        """AK6/7: viele abgeschlossene Kinder bleiben begrenzt.

        Vorbedingung: Hauptsession erfasst.
        Aktion: 60 Kinder mit je 3 000 Zeichen Ausgabe abschließen, danach
        ein laufendes Kind.
        Erwartung: Die aktive Liste enthält nur das laufende Kind, ``history[]``
        bleibt begrenzt und bewahrt abgeschlossene Kinder, die Datei bleibt
        unter 256 KiB.
        Fehlerfall: unbegrenztes Wachstum oder Verlust des laufenden
        Eintrags bzw. der Historie.
        """
        self.establish_main()
        payload = "K" * 3000
        for index in range(60):
            child = f"ses_kind_{index:02d}"
            self.feed([
                relay_text_event(child, payload),
                completed_task_event(MAIN_SESSION_b11, child, payload),
            ])
        self.feed([relay_text_event(RUNNING_C, "LAUFEND-4711")])

        state = self.state()
        entries = state["subagents"]
        self.assertEqual(
            [RUNNING_C], [item.get("session") for item in entries],
            "Abgeschlossene Kinder gehören nicht mehr in die aktive Liste: "
            + json.dumps([item.get("session") for item in entries]))
        self.assertLessEqual(
            len(entries), 50,
            f"Die aktive Liste hält {len(entries)} Einträge und wächst "
            f"unbegrenzt: {sorted(item.get('session') for item in entries)[:5]} …")
        history = state.get("history") or []
        self.assertTrue(history, "Abgeschlossene Kinder fehlen in history[]")
        self.assertLessEqual(
            len(history), 60,
            "Die Historie wächst unbegrenzt: %d Einträge" % len(history))
        size = self.state_path.stat().st_size
        self.assertLess(
            size, 256 * 1024,
            f"Die Zustandsdatei ist mit {size} Bytes unbegrenzt gewachsen")
        running = self.entry(RUNNING_C)
        self.assertIsNotNone(
            running, "Der laufende Subagent wurde beim Begrenzen entfernt")
        self.assertEqual("running", running.get("status"), running)


class AttemptContextTest(StreamRelayFixture):
    """Review Minor 2: Erfassung mit gesetztem ``attempt``-Kontext.

    Der Produktionspfad (``vibe-run.sh``) ruft den Filter immer mit
    ``--attempt`` auf. Diese Fälle prüfen die Pinning- und Kind-Erfassung
    des Versuchsmodus direkt statt nur über die F25-Suite:

    * Das erste Ereignis des Stroms pinnt die Hauptsession des Versuchs.
    * Abweichende Sessions werden als laufende Kinder erfasst.
    * Innerhalb eines Stroms bleibt die Hauptsession bestehen (erstes
      Ereignis gewinnt); ein zweiter Versuch (neuer ``stream_events``-Aufruf)
      ersetzt die Hauptsession („zuletzt gewinnt“), ohne ein Kind zu
      erzeugen.
    """

    VERSUCH_1 = "ses_versuch_eins"
    VERSUCH_2 = "ses_versuch_zwei"

    def feed_attempt(self, events):
        payload = "\n".join(
            json.dumps(event, ensure_ascii=False) for event in events) + "\n"
        emitted = []
        vibe_runs.stream_events(
            io.StringIO(payload), emitted.append, str(self.state_path),
            attempt=True)
        return emitted

    def test_attempt_pins_the_first_session_and_takes_others_as_children(self):
        """Mit attempt: erstes Ereignis pinnt, alte Kinder weichen dem Versuch.

        Vorbedingung: leerer Zustand.
        Aktion: Strom 1 (``attempt=True``) mit erstem Ereignis
        ses_versuch_eins, danach Kind ses_kind_a; Strom 2 (neuer Aufruf,
        ``attempt=True``) mit ses_versuch_zwei.
        Erwartung: Nach Strom 1 ist ses_versuch_eins die Hauptsession und
        ses_kind_a ein laufender Eintrag mit Ausgabe; nach Strom 2 ist
        ses_versuch_zwei die Hauptsession, ohne dass dafür ein Kind-Eintrag
        entsteht. Das Kind des vorherigen Tickets gehört nicht mehr zur
        aktiven Liste (die Zustandsdatei wird nicht als Ticket-übergreifende
        Aktivliste benutzt); seine Ausgabe bleibt im Protokoll erhalten.
        Fehlerfall: Das Kind wird als Hauptsession übernommen, das Kind
        fehlt nach Strom 1, der zweite Versuch wird als Kind erfasst, oder
        das alte Kind bleibt als aktiver Eintrag im Zustand.
        """
        emitted_1 = self.feed_attempt([
            relay_text_event(self.VERSUCH_1, "Versuch eins"),
            relay_text_event(CHILD_A, "Kind arbeitet"),
        ])

        state = self.state()
        self.assertEqual(
            self.VERSUCH_1, state["session"],
            "Das erste Ereignis pinnte nicht die Hauptsession des Versuchs: "
            + json.dumps(state, ensure_ascii=False))
        entry = self.entry(CHILD_A)
        self.assertIsNotNone(
            entry, "Die abweichende Session wurde nicht als Kind erfasst: "
            + json.dumps(state, ensure_ascii=False))
        self.assertEqual("running", entry.get("status"), entry)
        self.assertIn("Kind arbeitet", str(entry.get("output") or ""), entry)

        emitted_2 = self.feed_attempt(
            [relay_text_event(self.VERSUCH_2, "Versuch zwei")])

        state = self.state()
        self.assertEqual(
            self.VERSUCH_2, state["session"],
            "Der zweite Versuch hat die Hauptsession nicht ersetzt: "
            + json.dumps(state, ensure_ascii=False))
        sessions = [item.get("session") for item in state["subagents"]]
        self.assertNotIn(
            self.VERSUCH_2, sessions,
            "Die neue Hauptsession wurde fälschlich als Kind erfasst: "
            + json.dumps(sessions, ensure_ascii=False))
        self.assertNotIn(
            CHILD_A, sessions,
            "Das Kind des vorherigen Tickets wurde beim Versuchswechsel "
            "nicht aus der aktiven Liste entfernt: "
            + json.dumps(sessions, ensure_ascii=False))
        self.assertIn(
            "Kind arbeitet", "\n".join(emitted_1 + emitted_2),
            "Die historische Ausgabe des früheren Kindes ging verloren")


class OutputBudgetTest(StreamRelayFixture):
    """Review Medium 3: Ausgabebudget je Subagent-Eintrag.

    Vereinbarte Semantik: Der gespeicherte ``output`` eines Eintrags bleibt
    auf einen Tail von höchstens 64 KiB begrenzt (Anfang verworfen, Ende
    erhalten). Die Begrenzung betrifft abgelaufene Inhalte; laufende
    Einträge behalten den jeweils letzten Stand. Die Gesamtdatei bleibt
    dadurch begrenzt. ``/api/subagents`` liefert ``output`` höchstens als
    Tail von 4 KiB (eigener Fall in ``test_b11_output_view_api.py``);
    ``/api/subagent-output`` bleibt das vollwertige Live-Pfadangebot.
    """

    TAIL_BUDGET = 64 * 1024

    def test_huge_child_output_is_kept_only_as_a_tail(self):
        """Große Kind-Ausgabe wird nur als 64-KiB-Tail gespeichert.

        Vorbedingung: Hauptsession erfasst; ein Kind läuft.
        Aktion: mehrere Kind-Ereignisse mit zusammen deutlich über 64 KiB
        Ausgabe; das erste enthält ANFANG-4711, das letzte ENDE-4711;
        danach Abschluss mit leerer Ergebnis-Ausgabe.
        Erwartung: Die Ausgabe des abgeschlossenen Eintrags bleibt in
        ``history[]`` und im Protokoll auf 64 KiB begrenzt, der Anfang ist
        verworfen, das Ende erhalten; die Zustandsdatei bleibt unter
        256 KiB; der Eintrag ist nicht mehr aktiv.
        Fehlerfall: Unbegrenztes Wachstum des ``output``-Felds, Verlust des
        Endes oder ein aktiv gebliebener abgeschlossener Eintrag.
        """
        self.establish_main()

        # Ein Strom wie der Produktionspfad: Hauptsession- und Kind-Ereignisse
        # durchmischt. (Ein Strom mit ausschließlich Text einer einzigen
        # fremden Session wäre laut F25-Kompatibilität ein neuer Versuch und
        # würde die Hauptsession ersetzen.)
        events = [relay_text_event(CHILD_A, "ANFANG-4711 " + "a" * 8000)]
        for index in range(24):
            events.append(relay_text_event(MAIN_SESSION_b11, "Haupt weiter %d" % index))
            events.append(
                relay_text_event(CHILD_A, "BLOCK-%02d-4711 %s" % (index, "b" * 10000)))
        events.append(relay_text_event(MAIN_SESSION_b11, "Haupt fertig"))
        events.append(relay_text_event(CHILD_A, "ENDE-4711"))
        events.append(completed_task_event(MAIN_SESSION_b11, CHILD_A, ""))
        emitted = self.feed(events)

        self.assertIsNone(
            self.entry(CHILD_A),
            "Das abgeschlossene Kind blieb in der aktiven Liste")
        finished = next(
            (item for item in (self.state().get("history") or [])
             if item.get("session") == CHILD_A), None)
        self.assertIsNotNone(
            finished, "Der abgeschlossene Eintrag fehlt in history[]")
        self.assertEqual("completed", finished.get("status"), finished)
        output = str(finished.get("output") or "")
        size = len(output.encode("utf-8"))
        self.assertLessEqual(
            size, self.TAIL_BUDGET,
            "Die gespeicherte Ausgabe ist mit %d Bytes unbegrenzt gewachsen"
            % size)
        self.assertNotIn(
            "ANFANG-4711", output,
            "Der Anfang wurde nicht verworfen (Tail-Semantik)")
        self.assertIn(
            "ENDE-4711", output,
            "Das Ende der Ausgabe ging verloren:\n" + output[-200:])
        self.assertIn(
            "ENDE-4711", "\n".join(emitted),
            "Das Ende fehlt im Protokoll als zweite Historiestelle")
        state_size = self.state_path.stat().st_size
        self.assertLess(
            state_size, 256 * 1024,
            "Die Zustandsdatei ist mit %d Bytes unbegrenzt gewachsen"
            % state_size)


# ===========================================================================
# Unit-Abnahme: Hintergrund-Subagenten bleiben sichtbar
# ===========================================================================

import base64
import http.client
import io
import json
import os
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

sys.path.insert(0, str(SRC))

from vibe import vibe_runs  # noqa: E402

MAIN_SESSION_b12 = "ses_main_b12"
AGENT = "code-reviewer"
DESCRIPTION = "Reviewer-Verfügbarkeit prüfen"
PROMPT = "Prüfe die Reviewer-Verfügbarkeit."
BACKGROUND_OUTPUT = (
    "The subagent is working in the background "
    "(sessionID: ses_kind_a). You will receive a <subagent> message "
    "when it goes idle."
)
TAIL_BUDGET = 64 * 1024
SERVER_CREDENTIAL = "geheim-B12-4711"


# ---------------------------------------------------------------------------
# Teil 1: Ereignisübersetzung (vibe_runs.translate_event / stream_events)
# ---------------------------------------------------------------------------

def background_text_event(session, text):
    return {"type": "text", "sessionID": session,
            "part": {"type": "text", "text": text}}


def subagent_task_event(session, child, metadata, status="completed",
                        agent=AGENT, description=DESCRIPTION, output=""):
    """Ein task/subagent-Werkzeugereignis der Hauptsession.

    ``metadata`` ist der Wert von ``part.state.metadata``; ``status`` der Wert
    von ``part.state.status``. opencode ≥ 2.3 liefert die flache Form
    ``{"sessionID": <kind>, "status": "running"}`` mit ``status="completed"``
    am Zustand; ältere Stände verschachteln ``metadata.metadata`` ohne
    Statusfeld.
    """
    return {
        "type": "tool_use",
        "sessionID": session,
        "part": {
            "tool": "task",
            "state": {
                "status": status,
                "input": {
                    "agent": agent,
                    "description": description,
                    "prompt": PROMPT,
                },
                "metadata": metadata,
                "output": output,
            },
        },
    }


class TranslateFixture(unittest.TestCase):
    """Direkter Aufruf der Übersetzung mit einem Zustand im Speicher."""

    def setUp(self):
        self.state = {"session": "", "subagents": []}

    def feed(self, events):
        """Wendet Ereignisse nacheinander an und sammelt die Zeilen."""
        lines = []
        for event in events:
            event_lines, _changed = vibe_runs.translate_event(event, self.state)
            lines.extend(event_lines)
        return lines

    def entry(self, session):
        return next((item for item in self.state["subagents"]
                     if item.get("session") == session), None)

    def establish_main(self):
        self.feed([background_text_event(MAIN_SESSION_b12, "Hauptagent arbeitet")])


class BackgroundSubagentTest(TranslateFixture):
    """AK1: Metadaten-Status macht den Hintergrund-Subagenten sichtbar."""

    def test_flat_running_metadata_keeps_background_subagent_running(self):
        """AK1/AK5: Hintergrund-Subagent läuft, Zeile zeigt running.

        Vorbedingung: Hauptsession erfasst; opencode ≥ 2.3-Form.
        Aktion: tool_use der Hauptsession, Werkzeug ``task``,
        ``state.status="completed"``, ``state.metadata={"sessionID":
        ses_kind_a, "status": "running"}``, Tool-Output als Text.
        Erwartung: Genau ein Eintrag mit session=ses_kind_a, status
        "running", ended 0, gestartet gesetzt, Agent/Beschreibung/Prompt aus
        state.input; Ausgabe enthält den Tool-Output; Hauptsession
        unverändert; Zeile "[Subagent] code-reviewer: … — running", keine
        Subagentenzeile mit "— completed".
        Fehlerfall: Eintrag erscheint als "completed" (Aktueller Fehler) oder
        die Hauptsession wird verändert.
        """
        self.establish_main()

        lines = self.feed([subagent_task_event(
            MAIN_SESSION_b12, CHILD_A,
            {"sessionID": CHILD_A, "status": "running"},
            status="completed", output=BACKGROUND_OUTPUT)])

        state = self.state
        self.assertEqual(MAIN_SESSION_b12, state["session"], state)
        self.assertEqual(
            1, len(state["subagents"]),
            "Es muss genau einen Subagenteneintrag geben: "
            + json.dumps(state, ensure_ascii=False))
        entry = self.entry(CHILD_A)
        self.assertIsNotNone(entry, "Kein Eintrag für die Kind-Session: "
                             + json.dumps(state, ensure_ascii=False))
        self.assertEqual(
            "running", entry.get("status"),
            "Der Hintergrund-Subagent gilt fälschlich als abgeschlossen: "
            + json.dumps(entry, ensure_ascii=False))
        self.assertEqual(0, entry.get("ended"),
                         "Ein laufender Eintrag darf kein ended haben: "
                         + json.dumps(entry, ensure_ascii=False))
        self.assertIsInstance(entry.get("started"), int, entry)
        self.assertEqual(AGENT, entry.get("agent"), entry)
        self.assertEqual(DESCRIPTION, entry.get("description"), entry)
        self.assertEqual(PROMPT, entry.get("prompt"), entry)
        self.assertIn("The subagent is working in the background",
                      str(entry.get("output") or ""), entry)
        self.assertIn(
            f"[Subagent] {AGENT}: {DESCRIPTION} — running", lines, lines)
        completed_lines = [line for line in lines
                           if line.startswith("[Subagent]")
                           and line.rstrip().endswith("— completed")]
        self.assertEqual([], completed_lines,
                         "Die Subagentenzeile meldet einen Abschluss: "
                         + repr(completed_lines))

    def test_stream_filter_publishes_running_subagent_line(self):
        """AK1/AK5: Der Stream-Filter gibt die laufende Zeile aus.

        Vorbedingung: leerer Zustand; Aufruf über ``stream_events`` wie in der
        Produktion.
        Aktion: Hauptsession-Text, danach das opencode-2.3-task-Ereignis mit
        Metadaten-Status "running".
        Erwartung: Der Ausgabestrom enthält genau eine Subagentenzeile und sie
        endet auf "— running"; die Zustandsdatei hält einen laufenden Eintrag.
        Fehlerfall: Die Zeile meldet "— completed" (Aktueller Fehler) oder der
        Eintrag wird als abgeschlossen gespeichert.
        """
        with tempfile.TemporaryDirectory() as tmp:
            state_path = Path(tmp) / "proj.log.state.json"
            payload = "\n".join(json.dumps(event, ensure_ascii=False)
                                for event in [
                                    background_text_event(MAIN_SESSION_b12, "Hauptagent"),
                                    subagent_task_event(
                                        MAIN_SESSION_b12, CHILD_A,
                                        {"sessionID": CHILD_A,
                                         "status": "running"},
                                        status="completed",
                                        output=BACKGROUND_OUTPUT),
                                ]) + "\n"
            emitted = []
            vibe_runs.stream_events(
                io.StringIO(payload), emitted.append, str(state_path))

            # Strukturkorrektur (Coding-Agent-Rückmeldung): Die Zustandsdatei
            # wird noch innerhalb des TemporaryDirectory gelesen und geprüft;
            # nach dem Verlassen wäre sie bereits gelöscht. Die fachlichen
            # Assertionen bleiben unverändert.
            self.assertIn(
                f"[Subagent] {AGENT}: {DESCRIPTION} — running", emitted,
                emitted)
            subagent_lines = [line for line in emitted
                              if line.startswith("[Subagent]")]
            self.assertEqual(
                1, len(subagent_lines),
                "Es soll genau eine Subagentenzeile geben: " + repr(emitted))
            state = vibe_runs.load_subagent_state(str(state_path))
            entry = next(
                (item for item in state["subagents"]
                 if item.get("session") == CHILD_A), None)
            self.assertIsNotNone(entry, "Kein Eintrag in der Zustandsdatei: "
                                 + json.dumps(state, ensure_ascii=False))
            self.assertEqual("running", entry.get("status"), entry)
            self.assertEqual(0, entry.get("ended"), entry)

    def test_background_subagent_output_is_tail_capped(self):
        """AK1: Auch die Hintergrund-Ausgabe bleibt ein 64-KiB-Tail.

        Vorbedingung: Hauptsession erfasst.
        Aktion: task-Ereignis mit rund 70 KiB Ausgabe (ANFANG-4711 am Anfang,
        ENDE-4711 am Ende) und Metadaten-Status "running".
        Erwartung: gespeicherte Ausgabe höchstens 64 KiB, Anfang verworfen,
        Ende erhalten; Status bleibt "running".
        Fehlerfall: Unbegrenztes Wachstum oder Verlust des Endes.
        """
        self.establish_main()
        huge = ("ANFANG-4711\n" + "m" * 70_000 + "\nENDE-4711")

        self.feed([subagent_task_event(
            MAIN_SESSION_b12, CHILD_A, {"sessionID": CHILD_A, "status": "running"},
            status="completed", output=huge)])

        entry = self.entry(CHILD_A)
        self.assertIsNotNone(entry, "Kein Eintrag für die Kind-Session")
        output = str(entry.get("output") or "")
        self.assertLessEqual(
            len(output.encode("utf-8")), TAIL_BUDGET,
            "Die gespeicherte Ausgabe ist mit %d Bytes unbegrenzt" % len(output))
        self.assertNotIn("ANFANG-4711", output,
                         "Der Anfang wurde nicht verworfen (Tail-Semantik)")
        self.assertIn("ENDE-4711", output,
                      "Das Ende der Ausgabe ging verloren:\n" + output[-200:])
        self.assertEqual("running", entry.get("status"), entry)


class SyncLegacyBehaviorTest(TranslateFixture):
    """AK2: Synchrones und Alt-Verhalten ändert sich nicht."""

    def test_alt_metadata_without_status_stays_completed(self):
        """AK2: Alt-Form ohne Statusfeld bleibt completed und wird archiviert.

        Vorbedingung: Hauptsession erfasst; opencode ≤ 2.2.6-Form.
        Aktion: task-Ereignis, ``state.status="completed"``, Metadaten
        ``{"metadata": {"sessionID": ses_kind_a}}`` ohne Statusfeld.
        Erwartung: Kein aktiver Eintrag; ``history[]`` enthält den Eintrag
        mit status "completed", ended > 0 und Ausgabe; Zeile meldet
        "— completed".
        Fehlerfall: Der Eintrag wird laufend gehalten, bleibt aktiv oder
        die Ausgabe geht verloren.
        """
        self.establish_main()

        lines = self.feed([subagent_task_event(
            MAIN_SESSION_b12, CHILD_A, {"metadata": {"sessionID": CHILD_A}},
            status="completed", output="FERTIG-A")])

        self.assertIsNone(
            self.entry(CHILD_A),
            "Der abgeschlossene Eintrag blieb aktiv: "
            + json.dumps(self.state, ensure_ascii=False))
        entry = next(
            (item for item in (self.state.get("history") or [])
             if item.get("session") == CHILD_A), None)
        self.assertIsNotNone(entry, "Kein Eintrag in history[] für die Kind-Session")
        self.assertEqual("completed", entry.get("status"), entry)
        self.assertNotEqual(0, entry.get("ended"),
                            "Ein abgeschlossener Eintrag braucht ended: "
                            + json.dumps(entry, ensure_ascii=False))
        self.assertIn("FERTIG-A", str(entry.get("output") or ""), entry)
        self.assertIn(
            f"[Subagent] {AGENT}: {DESCRIPTION} — completed", lines, lines)

    def test_flat_metadata_with_explicit_status_follows_it(self):
        """AK2: Flache Metadaten mit bekanntem Status gelten weiter.

        Vorbedingung: Hauptsession erfasst.
        Aktion: task-Ereignis mit flachen Metadaten
        ``{"sessionID": ses_kind_a, "status": "completed"}`` und
        ``state.status="completed"``.
        Erwartung: Kein aktiver Eintrag; ``history[]`` trägt status
        "completed" mit ended > 0 und der Ausgabe.
        Fehlerfall: Die Metadaten werden ignoriert, der Eintrag bleibt
        fälschlich aktiv oder die Ausgabe geht verloren.
        """
        self.establish_main()

        self.feed([subagent_task_event(
            MAIN_SESSION_b12, CHILD_A,
            {"sessionID": CHILD_A, "status": "completed"},
            status="completed", output="FERTIG-A")])

        self.assertIsNone(
            self.entry(CHILD_A),
            "Der abgeschlossene Eintrag blieb aktiv: "
            + json.dumps(self.state, ensure_ascii=False))
        entry = next(
            (item for item in (self.state.get("history") or [])
             if item.get("session") == CHILD_A), None)
        self.assertIsNotNone(entry, "Kein Eintrag in history[] für die Kind-Session")
        self.assertEqual("completed", entry.get("status"), entry)
        self.assertNotEqual(0, entry.get("ended"), entry)
        self.assertIn("FERTIG-A", str(entry.get("output") or ""), entry)

    def test_metadata_without_known_status_falls_back_to_tool_state(self):
        """AK2/Fehlerfall: Unbekannter oder fehlender Status → state.status.

        Vorbedingung: Hauptsession erfasst.
        Aktion: Erst flache Metadaten ohne Statusfeld, dann mit unbekanntem
        Statuswert "wartet-auf-freigabe"; beide mit
        ``state.status="completed"``.
        Erwartung: Beide Einträge sind nicht mehr aktiv und liegen in
        ``history[]`` mit status "completed", ended > 0 und ihrer Ausgabe.
        Fehlerfall: Ein unbekannter Statuswert hält den Eintrag künstlich
        aktiv oder ein Eintrag verliert seine Ausgabe.
        """
        self.establish_main()

        self.feed([subagent_task_event(
            MAIN_SESSION_b12, CHILD_A, {"sessionID": CHILD_A},
            status="completed", output="FERTIG-A")])
        self.assertIsNone(self.entry(CHILD_A))
        entry = next(
            (item for item in (self.state.get("history") or [])
             if item.get("session") == CHILD_A), None)
        self.assertIsNotNone(entry, "Kein Eintrag in history[] für ses_kind_a")
        self.assertEqual("completed", entry.get("status"), entry)
        self.assertNotEqual(0, entry.get("ended"), entry)
        self.assertIn("FERTIG-A", str(entry.get("output") or ""), entry)

        self.feed([subagent_task_event(
            MAIN_SESSION_b12, CHILD_B,
            {"sessionID": CHILD_B, "status": "wartet-auf-freigabe"},
            status="completed", output="FERTIG-B")])
        self.assertIsNone(self.entry(CHILD_B))
        entry_b = next(
            (item for item in (self.state.get("history") or [])
             if item.get("session") == CHILD_B), None)
        self.assertIsNotNone(entry_b, "Kein Eintrag in history[] für ses_kind_b")
        self.assertEqual("completed", entry_b.get("status"), entry_b)
        self.assertNotEqual(0, entry_b.get("ended"), entry_b)
        self.assertIn("FERTIG-B", str(entry_b.get("output") or ""), entry_b)
        self.assertEqual(
            "completed", next(
                (item for item in (self.state.get("history") or [])
                 if item.get("session") == CHILD_A), {}).get("status"),
            "Der erste Eintrag wurde verändert")


class RevivalTest(TranslateFixture):
    """AK3: Kind-Ereignisse nach Abschluss beleben den Eintrag wieder."""

    def test_finished_entry_is_revived_by_later_child_events(self):
        """AK3: Abschluss + nachfolgende Kind-Ereignisse → wieder running.

        Vorbedingung: Hauptsession erfasst; ses_kind_a über das Alt-Form-
        task-Ereignis abgeschlossen, ses_kind_b (anderes Kind) ebenfalls
        abgeschlossen. Beide liegen danach in ``history[]``, nicht mehr in
        der aktiven Liste.
        Aktion: Danach text-, reasoning- und tool_use-Ereignisse von
        ses_kind_a.
        Erwartung: ses_kind_a ist wieder aktiv mit status "running" und ended
        0; die Ausgabe enthält den alten Abschluss-Text und die neuen
        Teilausgaben; ses_kind_b bleibt in history[] und wird nicht aktiv.
        Fehlerfall: Der Eintrag bleibt abgeschlossen, die Ausgabe geht
        verloren oder ses_kind_b wird mitbelebt.
        """
        self.establish_main()
        self.feed([
            subagent_task_event(
                MAIN_SESSION_b12, CHILD_A, {"metadata": {"sessionID": CHILD_A}},
                status="completed", output="ABSCHLUSS-A-4711"),
            subagent_task_event(
                MAIN_SESSION_b12, CHILD_B, {"metadata": {"sessionID": CHILD_B}},
                status="completed", output="ABSCHLUSS-B-4711"),
        ])
        self.assertIsNone(
            self.entry(CHILD_A),
            "Kind A blieb nach Abschluss aktiv: "
            + json.dumps(self.state, ensure_ascii=False))
        self.assertIsNone(
            self.entry(CHILD_B),
            "Kind B blieb nach Abschluss aktiv: "
            + json.dumps(self.state, ensure_ascii=False))
        history = {item.get("session"): item
                   for item in (self.state.get("history") or [])}
        self.assertEqual(
            "completed", history.get(CHILD_A, {}).get("status"), history)
        self.assertEqual(
            "completed", history.get(CHILD_B, {}).get("status"), history)
        self.assertIn("ABSCHLUSS-A-4711", str(history.get(CHILD_A, {}).get("output") or ""))

        self.feed([
            background_text_event(CHILD_A, "NACHLESE-4711"),
            reasoning_event(CHILD_A, "Kind denkt erneut nach"),
            {"type": "tool_use", "sessionID": CHILD_A,
             "part": {"tool": "bash",
                      "state": {"status": "running",
                                "input": {"command": "git status"}}}},
        ])

        entry_a = self.entry(CHILD_A)
        self.assertIsNotNone(
            entry_a,
            "Der archivierte Eintrag wurde durch Kind-Ereignisse nicht "
            "wiederhergestellt: " + json.dumps(self.state, ensure_ascii=False))
        self.assertEqual(
            "running", entry_a.get("status"),
            "Der Eintrag wurde durch Kind-Ereignisse nicht wiederbelebt: "
            + json.dumps(entry_a, ensure_ascii=False))
        self.assertEqual(0, entry_a.get("ended"),
                         "Der wiederbelebte Eintrag darf kein ended haben: "
                         + json.dumps(entry_a, ensure_ascii=False))
        output = str(entry_a.get("output") or "")
        for expected in ("ABSCHLUSS-A-4711", "NACHLESE-4711",
                         "[Denken] Kind denkt erneut nach",
                         "[Werkzeug] bash", "git status"):
            self.assertIn(expected, output,
                          f"Ausgabeteil {expected!r} fehlt:\n{output[-300:]}")
        self.assertIsNone(
            self.entry(CHILD_B),
            "Das unbelebte Kind wurde fälschlich reaktiviert: "
            + json.dumps(self.state, ensure_ascii=False))
        history_b = next(
            (item for item in (self.state.get("history") or [])
             if item.get("session") == CHILD_B), {})
        self.assertEqual("completed", history_b.get("status"), history_b)
        self.assertNotEqual(0, history_b.get("ended"), history_b)
        self.assertIn("ABSCHLUSS-B-4711", str(history_b.get("output") or ""))


# ---------------------------------------------------------------------------
# Teil 2: Dashboard-Herabstufung (/api/subagents, AK4)
# ---------------------------------------------------------------------------

WEB = BIN / "vibe-web.py"
RUNS_PY = REPO / "src" / "vibe" / "vibe_runs.py"


def free_port():
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


class _FakeOpenCodeHandler(BaseHTTPRequestHandler):
    """Lokaler opencode-Testserver ohne Modellaufrufe.

    ``GET /api/session?limit=100`` liefert die Session-Liste aus
    ``sessions_path``; ``GET /api/session/active`` die Aktivkarte aus
    ``active_path``. Mit ``fail`` wird jede Anfrage mit 500 beantwortet
    („Server unbrauchbar“). Jede Anfrage wird protokolliert.
    """

    context = None

    def log_message(self, *args):
        return

    def _record(self):
        with open(self.context["record_path"], "a", encoding="utf-8") as handle:
            handle.write(json.dumps({
                "method": self.command,
                "path": self.path,
                "auth_ok": self._auth_ok(),
            }, ensure_ascii=False) + "\n")

    def _auth_ok(self):
        try:
            password = Path(self.context["credential_path"]).read_text(
                encoding="utf-8").strip()
        except OSError:
            return False
        encoded = base64.b64encode(("opencode:" + password).encode()).decode()
        return self.headers.get("Authorization", "") == "Basic " + encoded

    def _read_json(self, key, fallback):
        try:
            return json.loads(Path(self.context[key]).read_text(
                encoding="utf-8"))
        except (OSError, ValueError, KeyError):
            return fallback

    def _send_json(self, status, payload):
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        self._record()
        if not self._auth_ok():
            self._send_json(401, {"ok": False})
            return
        if self.context.get("fail"):
            self._send_json(500, {"ok": False})
            return
        if "/api/session/active" in self.path:
            payload = self._read_json("active_path", {"data": {}})
        elif "/api/session" in self.path:
            payload = self._read_json("sessions_path", {"data": []})
        else:
            payload = {"ok": True}
        self._send_json(200, payload)

    def do_POST(self):
        length = int(self.headers.get("Content-Length") or 0)
        if length:
            self.rfile.read(length)
        self._record()
        if self._auth_ok():
            self._send_json(200, {"ok": True})
        else:
            self._send_json(401, {"ok": False})


def make_fake_handler(context):
    def build():
        handler = type("BoundHandler", (BaseHTTPRequestHandler,), {})
        for attribute, value in _FakeOpenCodeHandler.__dict__.items():
            if not attribute.startswith("__"):
                setattr(handler, attribute, value)
        handler.context = context
        return handler
    return build()


FAKE_TMUX = r'''#!/usr/bin/env python3
"""Zeichnet tmux-Aufrufe auf; verhält sich wie ein frischer Server."""
import json
import os
import sys

args = sys.argv[1:]
if args[:1] == ["-L"] and len(args) > 1:
    args = args[2:]
path = os.environ.get("FAKE_TMUX_LOG")
if path:
    with open(path, "a", encoding="utf-8") as handle:
        handle.write(json.dumps({"args": args}, ensure_ascii=False) + "\n")
if args[:1] == ["has-session"]:
    sys.exit(1)
if args[:1] == ["show-environment"]:
    sys.stdout.write("unknown variable: VIBE_MANAGED\n")
    sys.exit(1)
sys.exit(0)
'''


class DashboardFixture(unittest.TestCase):
    """Dashboard, isoliertes Projekt, tmux- und opencode-Attrappe."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.root = Path(cls.tmp.name)
        cls.project = cls.root / "proj"
        cls.project.mkdir()
        (cls.project / ".vibe").mkdir()
        (cls.project / ".vibe" / "project.env").write_text(
            "TYPE=generic\nAGENT=test-agent\nTESTER=test-agent\n"
            "REVIEWER=code-reviewer\n"
            'VERIFY_PACKAGE="true"\n'
            'VERIFY_FULL="true"\n',
            encoding="utf-8")
        (cls.project / "FEEDBACK.md").write_text(
            "# FEEDBACK\n\n- [ ] B12 Hintergrund-Subagenten\n"
            "  Beschreibung: Test\n",
            encoding="utf-8")
        agent_path = cls.project / ".opencode" / "agents" / "test-agent.md"
        agent_path.parent.mkdir(parents=True)
        agent_path.write_text(
            "---\ndescription: Testagent\nmode: primary\n---\n"
            "Du bist der Coding-Agent der Arbeitspakete.\n", encoding="utf-8")
        subprocess.run(["git", "init", "-q", "-b", "main", str(cls.project)],
                       check=True, capture_output=True)
        subprocess.run(["git", "-C", str(cls.project), "config", "user.name",
                        "Test"], check=True, capture_output=True)
        subprocess.run(["git", "-C", str(cls.project), "config", "user.email",
                        "test@example.invalid"], check=True, capture_output=True)
        subprocess.run(["git", "-C", str(cls.project), "add", "-A"],
                       check=True, capture_output=True)
        subprocess.run(["git", "-C", str(cls.project), "commit", "-q", "-m",
                        "Ausgangsstand"], check=True, capture_output=True)
        cls.home = cls.root / "home"
        cls.agents = cls.home / ".config" / "opencode" / "agents"
        cls.agents.mkdir(parents=True)
        for name in ("test-agent", "code-reviewer"):
            (cls.agents / (name + ".md")).write_text(
                "---\ndescription: Testagent\nmode: primary\n---\n"
                "Du bist der Coding-Agent der Arbeitspakete.\n",
                encoding="utf-8")
        cls.fakebin = cls.root / "fakebin"
        cls.fakebin.mkdir()
        tmux = cls.fakebin / "tmux"
        tmux.write_text(FAKE_TMUX, encoding="utf-8")
        tmux.chmod(0o755)
        cls.tmux_log = cls.root / "tmux.log"
        cls.state_dir = cls.root / "_state"
        cls.state_dir.mkdir()
        cls.log_dir = cls.root / "_logs"
        cls.log_dir.mkdir()
        cls.port = free_port()
        cls.oc_port = free_port()
        cls.context = {
            "credential_path": str(cls.log_dir / "opencode.password"),
            "record_path": str(cls.root / "fake-opencode.requests.jsonl"),
            "sessions_path": str(cls.root / "sessions.json"),
            "active_path": str(cls.root / "active.json"),
            "fail": False,
        }
        cls._fake_http = ThreadingHTTPServer(
            ("127.0.0.1", cls.oc_port), make_fake_handler(cls.context))
        cls._fake_http.daemon_threads = True
        cls._fake_thread = threading.Thread(target=cls._fake_http.serve_forever)
        cls._fake_thread.daemon = True
        cls._fake_thread.start()
        cls.server_log = open(cls.root / "web-server.log", "w", encoding="utf-8")
        cls.env = cls.build_env()
        cls.proc = subprocess.Popen(
            [sys.executable, str(WEB)], env=cls.env,
            stdout=cls.server_log, stderr=subprocess.STDOUT, text=True)
        token_file = cls.log_dir / "web.token"
        deadline = time.time() + 30
        while time.time() < deadline:
            if token_file.exists():
                try:
                    with socket.create_connection(
                            ("127.0.0.1", cls.port), timeout=0.5):
                        break
                except OSError:
                    pass
            if cls.proc.poll() is not None:
                raise AssertionError(
                    "vibe-web wurde vorzeitig beendet: "
                    + (cls.root / "web-server.log").read_text(
                        encoding="utf-8", errors="replace"))
            time.sleep(0.05)
        else:
            raise AssertionError("vibe-web ist nicht erreichbar")
        cls.token = token_file.read_text(encoding="utf-8").strip()

    @classmethod
    def build_env(cls):
        env = os.environ.copy()
        env["PYTHONPATH"] = str(SRC)
        for key in list(env):
            if key.startswith("VIBE") or key.startswith("FAKE_") or key in (
                    "TMUX", "TMUX_PANE"):
                env.pop(key, None)
        (cls.root / "tmp").mkdir(exist_ok=True)
        env.update({
            "VIBE": str(cls.root),
            "VIBE_NO_CONTAINER": "1",
            "VIBE_UI_PORT": str(cls.port),
            "VIBE_OPENCODE_PORT": str(cls.oc_port),
            "VIBE_INSTALL": str(cls.root / "_toolchain"),
            "VIBE_RUNTIME": str(cls.log_dir),
            "VIBE_STATE": str(cls.state_dir),
            "VIBE_AGENTS_DIR": str(cls.agents),
            "VIBE_CONFIG_FILE": str(cls.home / ".config" / "vibe" / "config.json"),
            "VIBE_STORAGE_LOCK_DIR": str(cls.home / "locks"),
            "HOME": str(cls.home),
            "XDG_CONFIG_HOME": str(cls.home / ".config"),
            "TMPDIR": str(cls.root / "tmp"),
            "PATH": str(cls.fakebin) + os.pathsep + env.get("PATH", ""),
            "FAKE_TMUX_LOG": str(cls.tmux_log),
            "PYTHONDONTWRITEBYTECODE": "1",
        })
        return env

    @classmethod
    def tearDownClass(cls):
        if cls.proc.poll() is None:
            cls.proc.terminate()
            try:
                cls.proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                cls.proc.kill()
                cls.proc.wait()
        cls.server_log.close()
        try:
            cls._fake_http.shutdown()
            cls._fake_http.server_close()
            cls._fake_thread.join(timeout=5)
        except Exception:
            pass
        cleanup_temporary(cls.tmp)

    # ---------- Helfer ----------

    def setUp(self):
        for path in (self.log_dir / "proj.log.state.json",
                     self.log_dir / "runs.json",
                     self.state_dir / "harness.json",
                     self.tmux_log,
                     self.log_dir / "opencode.password",
                     Path(self.context["record_path"]),
                     Path(self.context["sessions_path"]),
                     Path(self.context["active_path"])):
            if path.exists():
                path.unlink()
        self.context["fail"] = False

    def tearDown(self):
        self.context["fail"] = False

    def register_run(self, state="running", log="", session=""):
        command = [
            sys.executable, str(RUNS_PY), "start",
            "--runtime", str(self.log_dir),
            "--project", str(self.project.resolve()),
            "--name", "proj", "--key", "proj", "--agent", "test-agent",
            "--state", state,
        ]
        # GH-305: Der Laufdatensatz trägt den Logpfad, damit das Laufende
        # die zugehörige Subagenten-Zustandsdatei aufräumen kann. Ohne Angabe
        # bleibt das Verhalten aller bisherigen Tests unverändert.
        if log:
            command += ["--log", str(log)]
        if session:
            command += ["--session", str(session)]
        result = subprocess.run(
            command, env=self.env, capture_output=True, text=True, timeout=30)
        self.assertEqual(result.returncode, 0,
                         "Vorbedingung Laufregister fehlgeschlagen: "
                         + result.stdout + result.stderr)

    def password_private(self, value=SERVER_CREDENTIAL):
        path = self.log_dir / "opencode.password"
        path.write_text(value, encoding="utf-8")
        path.chmod(0o600)
        return path

    def write_state(self, entry):
        """Legt Zustandsdatei mit Hauptsession und einem Eintrag an."""
        now = int(time.time())
        entry = dict(entry)
        entry.setdefault("session", CHILD_A)
        entry.setdefault("agent", AGENT)
        entry.setdefault("description", DESCRIPTION)
        entry.setdefault("prompt", PROMPT)
        entry.setdefault("status", "running")
        entry.setdefault("started", now + 2)
        entry.setdefault("ended", 0)
        entry.setdefault("output", "B12-LIVE-AUSGABE")
        path = self.log_dir / "proj.log.state.json"
        path.write_text(json.dumps(
            {"session": MAIN_SESSION_b12, "subagents": [entry]},
            ensure_ascii=False), encoding="utf-8")
        return path

    def write_server_view(self, child_known=True, child_active=False):
        """Bestimmt, was die opencode-Attrappe über die Kind-Session meldet."""
        sessions = []
        if child_known:
            sessions.append({
                "id": CHILD_A,
                "parentID": MAIN_SESSION_b12,
                "agent": AGENT,
                "title": DESCRIPTION,
                "time": {"created": 1700000000000, "updated": 1700000005000},
            })
        Path(self.context["sessions_path"]).write_text(
            json.dumps({"data": sessions}, ensure_ascii=False),
            encoding="utf-8")
        active = {CHILD_A: {"type": "running"}} if child_active else {}
        Path(self.context["active_path"]).write_text(
            json.dumps({"data": active}, ensure_ascii=False),
            encoding="utf-8")

    def request(self, method, path, body=None):
        encoded = (json.dumps(body, ensure_ascii=False).encode("utf-8")
                   if body is not None else None)
        headers = {
            "Host": f"127.0.0.1:{self.port}",
            "X-Token": self.token,
            "Origin": f"http://127.0.0.1:{self.port}",
            "Sec-Fetch-Site": "same-origin",
        }
        if encoded is not None:
            headers["Content-Type"] = "application/json"
        connection = http.client.HTTPConnection(
            "127.0.0.1", self.port, timeout=20)
        try:
            connection.request(method, path, body=encoded, headers=headers)
            response = connection.getresponse()
            text = response.read().decode("utf-8", "replace")
            try:
                payload = json.loads(text)
            except ValueError:
                payload = None
            return response.status, payload, text
        finally:
            connection.close()

    def get_subagents(self):
        return self.request("GET", "/api/subagents?name=proj")

    def list_entries(self):
        status, data, raw = self.get_subagents()
        self.assertEqual(200, status, raw)
        self.assertTrue(
            bool(data) and data.get("ok") is True,
            "Die Subagentenliste sollte geliefert werden: " + raw)
        return [entry for entry in (data or {}).get("subagents") or []]

    def requests(self):
        path = Path(self.context["record_path"])
        if not path.exists():
            return []
        return [json.loads(line) for line in
                path.read_text(encoding="utf-8").splitlines() if line.strip()]


class DashboardDowngradeTest(DashboardFixture):
    """GH-305: Projektion bei leerer Active-Map und ohne Server.

    Früher (B12/GH-104) galt eine bekannte, aber nicht aktive Kind-Session
    als beendet und wurde aus der Liste entfernt. GH-305 superseded das:
    Abwesenheit in ``/api/session/active`` ist kein Abschlussbeleg. Der
    Eintrag bleibt sichtbar (``waiting``/``unknown``) oder wird nur bei
    positivem Beleg (outcome/idle) als ``completed`` projiziert.
    """

    def test_dashboard_keeps_known_inactive_child_with_waiting_status(self):
        """GH-305 (supersedes AK4a): Leere Active-Map löscht den Eintrag nicht.

        Vorbedingung: laufender Registereintrag; Zustandsdatei mit
        Hauptsession und laufendem Eintrag ses_kind_a; opencode-Attrappe
        meldet ses_kind_a in /api/session (parentID = Hauptsession) und NICHT
        in /api/session/active; ``write_server_view`` setzt bewusst kein
        ``idle``/``outcome``, also liegt kein Abschlussbeleg vor.
        Aktion: GET /api/subagents.
        Erwartung: Der Eintrag bleibt in der Liste mit Status ``waiting``
        oder ``unknown`` — nicht ``[]`` und nicht ``completed``. Sein
        Verlauf bleibt in der Zustandsdatei erhalten.
        Fehlerfall (Ausgangsstand B12/GH-104): Der Eintrag wird wegen der
        leeren Active-Map aus der Liste entfernt.
        """
        self.password_private()
        self.register_run("running")
        self.write_state({})
        self.write_server_view(child_known=True, child_active=False)

        entries = self.list_entries()

        matching = [entry for entry in entries
                    if entry.get("session") == CHILD_A]
        self.assertEqual(
            1, len(matching),
            "GH-305: Der bekannte, nicht aktive Subagent darf nicht aus der "
            "Liste gelöscht werden: " + json.dumps(entries, ensure_ascii=False))
        self.assertIn(
            matching[0].get("status"), ("waiting", "unknown"),
            "GH-305: Ohne Abschlussbeleg ist der Status unklar, nicht beendet: "
            + json.dumps(matching, ensure_ascii=False))
        raw_state = (self.log_dir / "proj.log.state.json").read_text(
            encoding="utf-8")
        self.assertIn(
            CHILD_A, raw_state,
            "Der Verlauf des Subagenten wurde aus der Zustandsdatei entfernt")
        self.assertIn(
            "B12-LIVE-AUSGABE", raw_state,
            "Die historische Ausgabe ging beim Entfernen verloren")

    def test_dashboard_keeps_running_entry_when_child_is_active(self):
        """AK4b: Aktive Kind-Session bleibt running.

        Vorbedingung: wie AK4a, aber die Attrappe meldet ses_kind_a in
        /api/session/active mit type "running".
        Aktion: GET /api/subagents.
        Erwartung: Der Eintrag erscheint mit status "running".
        Fehlerfall: Fälschliche Herabstufung trotz Aktivität.
        """
        self.password_private()
        self.register_run("running")
        self.write_state({})
        self.write_server_view(child_known=True, child_active=True)

        entries = self.list_entries()

        matching = [entry for entry in entries
                    if entry.get("session") == CHILD_A]
        self.assertEqual(1, len(matching), json.dumps(entries, ensure_ascii=False))
        self.assertEqual(
            "running", matching[0].get("status"),
            "Der aktive Subagent wurde fälschlich beendet: "
            + json.dumps(matching[0], ensure_ascii=False))

    def test_dashboard_keeps_running_entry_without_password(self):
        """GH-305 (supersedes AK4c): Ohne Kennwort Status ``unknown``.

        Vorbedingung: laufender Registereintrag und Zustandsdatei wie AK4a;
        keine Kennwortdatei; Attrappe meldet die Kind-Session als bekannt und
        inaktiv. Ohne Kennwort liefert ``opencode_request`` gar keine Daten.
        Aktion: GET /api/subagents.
        Erwartung: Der Eintrag bleibt mit Status ``unknown`` sichtbar; es gab
        keinen HTTP-Aufruf an die opencode-Attrappe.
        Fehlerfall: Erfundener Abschluss, dauerhaftes ``running`` oder
        Serverabfrage ohne Kennwort.
        """
        self.register_run("running")
        self.write_state({})
        self.write_server_view(child_known=True, child_active=False)

        entries = self.list_entries()

        matching = [entry for entry in entries
                    if entry.get("session") == CHILD_A]
        self.assertEqual(1, len(matching), json.dumps(entries, ensure_ascii=False))
        self.assertEqual(
            "unknown", matching[0].get("status"),
            "GH-305: Ohne Serverdaten ist der Status unklar, nicht running "
            "oder beendet: " + json.dumps(matching[0], ensure_ascii=False))
        self.assertEqual(
            [], self.requests(),
            "Ohne Kennwort wurde trotzdem der Server gefragt: "
            + json.dumps(self.requests(), ensure_ascii=False))

    def test_dashboard_keeps_running_entry_when_server_fails(self):
        """GH-305 (supersedes AK4c): Serverfehler ⇒ ``unknown``, kein Abschluss.

        Vorbedingung: wie AK4a, aber die Attrappe beantwortet jede Anfrage
        mit 500 (Server unbrauchbar).
        Aktion: GET /api/subagents.
        Erwartung: Der Eintrag bleibt mit Status ``unknown`` sichtbar.
        Fehlerfall: Ein Fehler wird still als Abschluss interpretiert.
        """
        self.password_private()
        self.register_run("running")
        self.write_state({})
        self.write_server_view(child_known=True, child_active=False)
        self.context["fail"] = True

        entries = self.list_entries()

        matching = [entry for entry in entries
                    if entry.get("session") == CHILD_A]
        self.assertEqual(1, len(matching), json.dumps(entries, ensure_ascii=False))
        self.assertEqual(
            "unknown", matching[0].get("status"),
            "GH-305: Ein Serverfehler darf weder running noch completed sein: "
            + json.dumps(matching[0], ensure_ascii=False))


class RunEndSubagentRetirementTest(DashboardFixture):
    """GH-305: Beim Laufende verlassen aktive Subagenten die aktive Liste.

    Abschlüsse von Hintergrund-Subagenten erreichen den Laufstrom nicht.
    Ohne Aufräumen beim Laufende bleiben veraltete ``running``-Einträge
    dauerhaft sichtbar. Der Laufabschluss muss sie daher in den Verlauf
    überführen — ``completed`` beim normalen Ende, ``cancelled`` beim Stopp.
    """

    def run_id(self):
        data = json.loads((self.log_dir / "runs.json").read_text(encoding="utf-8"))
        runs = data.get("runs") or []
        self.assertTrue(runs, "Kein Laufregistereintrag vorhanden")
        return runs[-1]["id"]

    def entry(self, session):
        return {
            "session": session,
            "agent": AGENT,
            "description": DESCRIPTION,
            "prompt": PROMPT,
            "status": "running",
            "started": int(time.time()),
            "ended": 0,
            "output": "B12-LIVE-AUSGABE-" + session,
        }

    def seed_running_subagents(self):
        self.register_run(
            "running", log=str(self.log_dir / "proj.log"),
            session=MAIN_SESSION_b12)
        path = self.log_dir / "proj.log.state.json"
        path.write_text(json.dumps({
            "session": MAIN_SESSION_b12,
            "subagents": [self.entry(CHILD_A), self.entry(CHILD_B)],
            "history": [],
        }, ensure_ascii=False), encoding="utf-8")
        return path

    def finish(self, state_value, only_live=False):
        command = [
            sys.executable, str(RUNS_PY), "finish",
            "--runtime", str(self.log_dir), "--id", self.run_id(),
            "--state", state_value,
        ]
        if only_live:
            command.append("--only-live")
        result = subprocess.run(
            command, env=self.env, capture_output=True, text=True, timeout=30)
        self.assertEqual(
            0, result.returncode,
            "Laufabschluss fehlgeschlagen: " + result.stdout + result.stderr)

    def history_of(self, path):
        state = json.loads(Path(path).read_text(encoding="utf-8"))
        self.assertEqual(
            [], state.get("subagents"),
            "GH-305: Nach Laufende darf keine aktive Subagentenliste stehen: "
            + json.dumps(state, ensure_ascii=False))
        history = state.get("history") or []
        return {item.get("session"): item for item in history}

    def test_finish_retires_active_subagents_as_completed(self):
        """GH-305 AK3: Normales Laufende räumt aktive Einträge ab.

        Vorbedingung: aktiver Lauf mit Logpfad; Zustandsdatei mit zwei
        laufenden Subagenten und leerer Verlaufsliste.
        Aktion: ``vibe_runs.py finish --state finished``.
        Erwartung: ``subagents`` ist leer; beide Einträge liegen in
        ``history`` mit Status ``completed``, gesetztem ``ended`` und ihrer
        Ausgabe.
        Fehlerfall (Ausgangsstand): Die Einträge bleiben dauerhaft ``running``.
        """
        path = self.seed_running_subagents()

        self.finish("finished")

        history = self.history_of(path)
        for session in (CHILD_A, CHILD_B):
            with self.subTest(session=session):
                self.assertIn(session, history, "Eintrag fehlt im Verlauf")
                record = history[session]
                self.assertEqual("completed", record.get("status"), record)
                self.assertNotEqual(0, record.get("ended"), record)
                self.assertIn(
                    "B12-LIVE-AUSGABE-" + session, str(record.get("output") or ""),
                    record)

    def test_stop_retires_active_subagents_as_cancelled(self):
        """GH-305: Der Stopp-Pfad beendet aktive Einträge als ``cancelled``.

        Vorbedingung: aktiver Lauf; Zustandsdatei mit zwei laufenden
        Subagenten. ``vibe stop`` ruft ``finish`` mit ``state="stopped"``
        und ``only_live=True`` auf.
        Aktion: ``vibe_runs.py finish --state stopped --only-live``.
        Erwartung: ``subagents`` ist leer; beide Einträge liegen in
        ``history`` mit Status ``cancelled`` und gesetztem ``ended``.
        Fehlerfall: Einträge bleiben ``running`` oder werden ``completed``.
        """
        path = self.seed_running_subagents()

        self.finish("stopped", only_live=True)

        history = self.history_of(path)
        for session in (CHILD_A, CHILD_B):
            with self.subTest(session=session):
                self.assertIn(session, history, "Eintrag fehlt im Verlauf")
                record = history[session]
                self.assertEqual("cancelled", record.get("status"), record)
                self.assertNotEqual(0, record.get("ended"), record)


if __name__ == "__main__":
    unittest.main()
