"""Gemeinsame Test-Doubles und Fixture-Basen für die Chat-Tests.

Kein Testmodul (der Name beginnt nicht mit ``test_``). Die Datei enthält die
Ersatzprozesse und -ströme, die Hilfsskripte für Subreaper-/Stream-Proben sowie
die Fixture-Basen ``ChatJobFixture`` und ``ChatApiFixture``, die
``tests/unit/test_chat.py`` erweitert. So bleiben die Verhaltenstests kompakt
und die Test-Doubles an einer Stelle definiert.
"""

import contextlib
import json
import os
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
from pathlib import Path
from unittest import mock

REPO = Path(__file__).resolve().parents[2]
SRC = REPO / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from tests.unit.fixture_support import (  # noqa: E402
    cleanup_temporary,
    modes_supported,
)

from vibe import vibe_agents, vibe_chat, vibe_storage  # noqa: E402

REASONING_SENTINEL = "GEHEIMES-DENKEN-GH-278"

ATOMIC_PID_WRITE = (
    "def _write_pid(target, value):\n"
    "    temp = str(target) + '.tmp'\n"
    "    with open(temp, 'w', encoding='utf-8') as handle:\n"
    "        handle.write(str(value))\n"
    "        handle.flush()\n"
    "    os.replace(temp, target)\n"
)

# opencode-Attrappe für den API-Versionsfall: blockiert bei gesetztem
# Hold-Marker, bis der Test die Datei entfernt, und antwortet danach.
FAKE_CHAT_OPENCODE = '''#!/usr/bin/env python3
import json
import os
import sys
import time

if sys.argv[1:2] == ["--version"]:
    print("opencode 0.0-test")
    raise SystemExit(0)
if sys.argv[1:2] == ["models"]:
    print("opencode/vibe-modell")
    raise SystemExit(0)
if sys.argv[1:2] != ["run"]:
    raise SystemExit(2)
hold = os.environ.get("VIBE_TEST_CHAT_HOLD", "")
if hold:
    deadline = time.time() + 25
    while os.path.exists(hold) and time.time() < deadline:
        time.sleep(0.05)
exit_marker = os.environ.get("VIBE_TEST_CHAT_EXIT", "")
if exit_marker and os.path.exists(exit_marker):
    try:
        code = int(open(exit_marker, encoding="utf-8").read().strip())
    except (OSError, ValueError):
        code = 1
    raise SystemExit(code if code else 1)
print(json.dumps({"type": "text", "part": {"text": "Antwort nach Freigabe"},
                  "sessionID": "ses_chat_persist"}), flush=True)
raise SystemExit(0)
'''

# Dashboard-Startpfad in einem eigenen Prozess: Ersetzt den HTTP-Server durch
# eine Sonde, die prüft, ob der gestartete Dashboard-Prozess als Subreaper ein
# verwaistes Enkelkind adoptiert. So wird die echte Startlogik (``__main__``)
# beobachtet, ohne den Testprozess dauerhaft zum Subreaper zu machen.
DASHBOARD_SUBREAPER_PROBE = r'''
import ctypes
import http.server
import os
import pathlib
import runpy
import signal
import subprocess
import sys
import time

SRC = os.environ["PROBE_SRC"]
WEB = os.environ["PROBE_WEB"]
sys.path.insert(0, SRC)

PROBE_SKIP = 77
try:
    libc = ctypes.CDLL(None, use_errno=True)
    flag = ctypes.c_int(0)
    # 37 = PR_GET_CHILD_SUBREAPER; ältere Kerne liefern -1/EINVAL.
    if libc.prctl(37, ctypes.byref(flag), 0, 0, 0) != 0:
        print("SUBREAPER_UNSUPPORTED", flush=True)
        raise SystemExit(PROBE_SKIP)
except OSError:
    print("SUBREAPER_UNSUPPORTED", flush=True)
    raise SystemExit(PROBE_SKIP)

from vibe import vibe_models
vibe_models.models_start_refresh_scheduler = lambda *args, **kwargs: None


def probe_child_adoption():
    """Startet Zwischenprozess -> Enkel und prüft die Reparenting-Adoption."""
    middle_code = (
        "import subprocess, sys\n"
        "child = subprocess.Popen(\n"
        "    [sys.executable, '-c',\n"
        "     'import os, time; print(os.getpid(), flush=True); time.sleep(60)'],\n"
        "    stdout=subprocess.PIPE, text=True)\n"
        "print(child.stdout.readline().strip(), flush=True)\n"
    )
    middle = subprocess.Popen(
        [sys.executable, "-c", middle_code],
        stdout=subprocess.PIPE,
        text=True,
    )
    middle_pid = middle.pid
    grandchild = 0
    try:
        line = middle.stdout.readline().strip()
        if not line:
            print("PROBE_ERROR=Zwischenprozess meldete keine Enkel-PID", flush=True)
            return False
        grandchild = int(line)
    finally:
        try:
            middle.wait(timeout=10)
        except subprocess.SubprocessError:
            middle.kill()
            middle.wait(timeout=5)
    try:
        observed_ppid = -1
        deadline = time.time() + 5
        while time.time() < deadline:
            try:
                stat_text = pathlib.Path(
                    "/proc/" + str(grandchild) + "/stat"
                ).read_text(encoding="utf-8")
            except OSError:
                break
            end = stat_text.rfind(")")
            fields = stat_text[end + 2:].split()
            if len(fields) > 1:
                observed_ppid = int(fields[1])
                if observed_ppid == os.getpid():
                    return True
                if observed_ppid > 0 and observed_ppid != middle_pid:
                    break
            time.sleep(0.01)
        print(
            "PROBE_ERROR=Enkel "
            + str(grandchild)
            + " wurde nicht vom Dashboard-Prozess adoptiert (PPid "
            + str(observed_ppid)
            + " statt "
            + str(os.getpid())
            + ")",
            flush=True,
        )
        return False
    finally:
        if grandchild > 0:
            try:
                os.kill(grandchild, signal.SIGKILL)
            except OSError:
                pass
            try:
                os.waitpid(grandchild, 0)
            except OSError:
                pass


class ProbeServer:
    def __init__(self, address, handler):
        self.address = address

    def serve_forever(self):
        adopted = probe_child_adoption()
        print("PROBE_RESULT=" + ("1" if adopted else "0"), flush=True)
        raise SystemExit(0 if adopted else 3)

    def server_close(self):
        pass


http.server.ThreadingHTTPServer = ProbeServer

try:
    runpy.run_path(WEB, run_name="__main__")
except SystemExit as error:
    code = error.code
    raise SystemExit(code if isinstance(code, int) else 0)
'''


class FakeStream:
    """stdout des Ersatzprozesses; ``block`` wartet bis zum Abbruch."""

    def __init__(self, lines, gate=None):
        self.lines = list(lines)
        self.gate = gate

    def __iter__(self):
        return self

    def __next__(self):
        if self.lines:
            return self.lines.pop(0)
        if self.gate is not None:
            self.gate.wait(10)
        raise StopIteration


class FakeProcess:
    """Minimaler Popen-Ersatz ohne echten Prozess und ohne Signalwirkung.

    Ohne ``pid`` signalisiert ``_signal_leader`` per ``terminate``/``kill``
    direkt, und ``_stop_confirmed`` bestätigt über ``wait(timeout=...)``; so
    kann der Test Abbruch und Zeitüberschreitung prüfen, ohne die eigene
    Prozessgruppe zu treffen. Nach ``terminate``/``kill`` gilt der Prozess als
    bestätigt beendet (``poll`` liefert den Code, ``wait(timeout=...)`` kehrt
    zurück).
    """

    def __init__(self, lines=(), code=0, block=False):
        self.returncode = code
        self.gate = threading.Event() if block else None
        self.wait_gate = threading.Event()
        self.terminated = threading.Event()
        self.exited = threading.Event()
        if not block:
            self.exited.set()
        self.stdout = FakeStream(lines, self.gate)

    def poll(self):
        return self.returncode if self.exited.is_set() else None

    def wait(self, timeout=None):
        if timeout is not None:
            if not self.exited.wait(timeout):
                raise subprocess.TimeoutExpired("fake", timeout)
            return self.returncode
        if self.gate is not None:
            self.wait_gate.wait(10)
        return self.returncode

    def terminate(self):
        self.terminated.set()
        self.exited.set()
        if self.gate is not None:
            self.gate.set()

    def kill(self):
        self.terminate()


class ControlledLeader:
    """Ersatz-Führer, dessen Ende der Test steuert.

    ``terminate`` und ``kill`` verzeichnen die Signale der Reihe nach; je nach
    Schalter beendet das Signal den Führer sofort oder er bleibt am Leben, bis
    der Test ``finish`` aufruft. ``wait(timeout=...)`` bestätigt nur ein
    tatsächlich gemeldetes Ende und läuft sonst in ``TimeoutExpired``.
    """

    def __init__(self, pid=0, exit_code=0, exit_on_terminate=True, exit_on_kill=True):
        self.pid = pid
        self.exit_code = exit_code
        self.returncode = None
        self.exit_on_terminate = exit_on_terminate
        self.exit_on_kill = exit_on_kill
        self.gate = None
        self.wait_gate = threading.Event()
        self.terminated = threading.Event()
        self.killed = threading.Event()
        self.exited = threading.Event()
        self.signals = []
        self.stdout = FakeStream(())

    def poll(self):
        return self.exit_code if self.exited.is_set() else None

    def wait(self, timeout=None):
        if timeout is None:
            self.wait_gate.wait(10)
            return self.exit_code if self.exited.is_set() else None
        if self.exited.wait(timeout):
            return self.exit_code
        raise subprocess.TimeoutExpired("leader", timeout)

    def terminate(self):
        self.signals.append("terminate")
        self.terminated.set()
        if self.exit_on_terminate:
            self.finish()

    def kill(self):
        self.signals.append("kill")
        self.killed.set()
        if self.exit_on_kill:
            self.finish()

    def finish(self, code=None):
        if code is not None:
            self.exit_code = code
        self.returncode = self.exit_code
        self.exited.set()
        self.wait_gate.set()


class UnconfirmableProcess:
    """Ersatzprozess, dessen Beendigung sich nicht bestätigen lässt.

    ``terminate`` und ``kill`` werden verzeichnet, ``poll`` bleibt aber
    ``None`` und ``wait`` läuft in ein Zeitlimit. So bleibt nur die blockierende
    ``running``-Sicht, statt einen Wiederholungsstart freizugeben.
    """

    returncode = None

    def __init__(self):
        self.terminated = threading.Event()
        self.killed = threading.Event()
        self.stdout = FakeStream(())

    def poll(self):
        return None

    def wait(self, timeout=None):
        raise subprocess.TimeoutExpired("fake", timeout if timeout is not None else 0)

    def terminate(self):
        self.terminated.set()

    def kill(self):
        self.killed.set()


class BlockingUnconfirmableProcess(UnconfirmableProcess):
    """Unbestätigbarer Prozess, dessen Ausgabe den Monitor blockiert.

    So läuft der Monitor nicht sofort in ``TimeoutExpired``, während der
    Watchdog das Zeitlimit prüft; die Sicht bleibt bis zur Zustandsprüfung
    stabil.
    """

    def __init__(self):
        super().__init__()
        self.gate = threading.Event()
        self.stdout = FakeStream((), self.gate)


class BrokenStream:
    """Lesestrom, dessen erster Zugriff mit einem Betriebsfehler scheitert."""

    def __iter__(self):
        return self

    def __next__(self):
        raise OSError("kaputt")


class BrokenProcess(FakeProcess):
    """Ersatzprozess, dessen Ausgabe nicht gelesen werden kann."""

    def __init__(self):
        super().__init__()
        self.stdout = BrokenStream()


class FakePopen:
    """Aufrufbarer Ersatz für ``subprocess.Popen``, der die Argumente festhält."""

    def __init__(self, proc):
        self.proc = proc
        self.calls = []

    def __call__(self, argv, **kwargs):
        self.calls.append({"argv": list(argv), "kwargs": dict(kwargs)})
        return self.proc


class DescriptorStream:
    """Ausgabestrom mit echtem Deskriptor für den nicht blockierenden Pfad."""

    def __init__(self):
        self.fd = os.open(os.devnull, os.O_RDONLY)

    def fileno(self):
        return self.fd

    def close(self):
        if self.fd is not None:
            fd, self.fd = self.fd, None
            try:
                os.close(fd)
            except OSError:
                pass


def text_event_line_of_length(length, sentinel="X"):
    """Gültige JSON-Textzeile exakt ``length`` Bytes (ASCII) mit Sentinel."""
    prefix = '{"type":"text","part":{"text":"' + str(sentinel)
    suffix = '"}}'
    fill = int(length) - len(prefix) - len(suffix)
    if fill < 0:
        raise ValueError("Ziellänge zu kurz für eine Textzeile")
    return prefix + "A" * fill + suffix


class InfiniteLineStream:
    """Nicht-Deskriptor-Stdout mit endloser, gedrosselter Zeilenfolge."""

    def __init__(self, first="{}", delay=0.001):
        self.first = first
        self.delay = delay
        self.calls = 0
        self.stop = threading.Event()
        self.stopped = threading.Event()

    def __iter__(self):
        return self

    def __next__(self):
        if self.stop.is_set():
            self.stopped.set()
            raise StopIteration
        self.calls += 1
        if self.calls == 1 and self.first is not None:
            return self.first
        self.stop.wait(self.delay)
        if self.stop.is_set():
            self.stopped.set()
            raise StopIteration
        return "{}"

class ChatJobFixture(unittest.TestCase):
    """Auftragslebenszyklus mit einem Ersatz für ``subprocess.Popen``."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.runtime = Path(self.tmp.name) / "_logs"
        self.modes = modes_supported(self.tmp.name)
        self.session = vibe_chat.new_session(self.runtime, title="Probe")
        self.sid = self.session["id"]
        vibe_chat.JOBS.clear()
        self.procs = []
        self.addCleanup(cleanup_temporary, self.tmp)
        self.addCleanup(self._release_procs)
        self.addCleanup(vibe_chat.JOBS.clear)
        self.runtime_lock = vibe_storage.runtime_lock_path(str(self.runtime))
        self.runtime_lock_held = False
        self.hold_runtime_lock()
        self.addCleanup(self._release_runtime_lock)
        # GH-307: these tests cover chat mechanics, not the assistant sandbox.
        # Keep the harness argv observable; sandbox wrapping is covered in
        # tests.unit.test_assistant_integration.
        sandbox_env = mock.patch.dict(
            os.environ, {"VIBE_ASSISTANT_SANDBOX": "off"}
        )
        sandbox_env.start()
        os.environ.pop("VIBE_CHAT_TIMEOUT", None)
        self.addCleanup(sandbox_env.stop)
        self.agent_name = mock.patch.object(
            vibe_agents, "vibe_agent_name", return_value="vibe-agent"
        )
        self.agent_name.start()
        self.addCleanup(self.agent_name.stop)
        self.agent_status = mock.patch.object(
            vibe_agents,
            "vibe_agent_status",
            return_value={
                "name": "vibe-agent",
                "model": "opencode/vibe-modell",
                "configured": True,
                "missing_model": False,
            },
        )
        self.agent_status.start()
        self.addCleanup(self.agent_status.stop)
        # Läuft nach test-eigenen Cleanups (echte Prozesse beendet) und vor
        # ``tmp.cleanup``: Daemon-Monitor-/Watcher-Threads dürfen nach dem
        # Aufräumen keine Auftragsdateien mehr schreiben.
        self.addCleanup(self._quiesce_jobs)

    def hold_runtime_lock(self):
        """Hält den Runtime-Lock dieses Prozesses (lebendes Dashboard)."""
        self.assertTrue(
            vibe_storage.acquire_held_lock(self.runtime_lock),
            "Der Runtime-Lock konnte nicht gehalten werden",
        )
        self.runtime_lock_held = True
        self.assertTrue(
            vibe_storage.held_lock_active(self.runtime_lock),
            "Der gehaltene Runtime-Lock ist nicht aktiv",
        )

    def release_runtime_lock(self):
        """Gibt den Runtime-Lock frei (abwesender/beendeter Dashboard-Owner)."""
        if self.runtime_lock_held:
            vibe_storage.release_held_lock(self.runtime_lock)
            self.runtime_lock_held = False
        self.assertFalse(
            vibe_storage.held_lock_active(self.runtime_lock),
            "Der Runtime-Lock ist nach der Freigabe noch aktiv",
        )

    def _release_runtime_lock(self):
        if self.runtime_lock_held:
            vibe_storage.release_held_lock(self.runtime_lock)
            self.runtime_lock_held = False

    def start_foreign_lock_holder(self):
        """Startet einen fremden Prozess, der den Runtime-Lock hält."""
        script = (
            "import sys\n"
            "from vibe import vibe_storage\n"
            "if not vibe_storage.acquire_held_lock(sys.argv[1]):\n"
            "    print('LOCK_FAILED', flush=True)\n"
            "    raise SystemExit(2)\n"
            "print('LOCKED', flush=True)\n"
            "sys.stdin.readline()\n"
        )
        env = os.environ.copy()
        env["PYTHONPATH"] = str(SRC) + os.pathsep + env.get("PYTHONPATH", "")
        proc = subprocess.Popen(
            [sys.executable, "-c", script, self.runtime_lock],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            env=env,
        )

        def cleanup():
            if proc.poll() is None:
                proc.terminate()
                try:
                    proc.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait(timeout=5)
            for stream in (proc.stdin, proc.stdout):
                if stream is not None:
                    try:
                        stream.close()
                    except OSError:
                        pass

        self.addCleanup(cleanup)
        line = proc.stdout.readline().strip()
        if line != "LOCKED":
            rest = proc.stdout.read()
            self.fail(
                "Lock-Halter konnte den Runtime-Lock nicht erwerben: "
                + repr(line + rest)
            )
        return proc

    def _quiesce_jobs(self):
        """Setzt alle lokalen Aufträge unter ``JOBS_LOCK`` außer Kraft.

        Nicht-terminale Testaufträge lassen Lebenszyklus-Threads laufen;
        ohne diesen Schritt könnten sie während ``tmp.cleanup`` noch
        Auftragsdateien persistieren (transient ``Directory not empty``).
        """
        with vibe_chat.JOBS_LOCK:
            for job in vibe_chat.JOBS.values():
                if not isinstance(job, dict):
                    continue
                job["state"] = "cancelled"
                job["stop_reason"] = ""

    def _release_procs(self):
        for proc in self.procs:
            proc.gate.set() if proc.gate else None
            proc.wait_gate.set()

    def start(self, lines=(), code=0, block=False, prompt="Wie geht das?"):
        proc = FakeProcess(lines, code, block)
        self.procs.append(proc)
        spawn = FakePopen(proc)
        job = vibe_chat.start_job(self.runtime, self.sid, prompt, popen=spawn)
        return job, proc, spawn

    def job_file(self, sid=None):
        sid = self.sid if sid is None else sid
        return Path(vibe_chat.chat_dir(self.runtime)) / "jobs" / (sid + ".json")

    def wait_state(self, state, timeout=5):
        deadline = time.time() + timeout
        while time.time() < deadline:
            view = vibe_chat.job_view(self.runtime, self.sid)
            if view is not None and view["state"] == state:
                return view
            time.sleep(0.01)
        self.fail(
            "Zustand "
            + state
            + " nicht erreicht: "
            + repr(vibe_chat.job_view(self.runtime, self.sid))
        )

    def wait_job(self, state, code, timeout=5):
        deadline = time.time() + timeout
        while time.time() < deadline:
            view = vibe_chat.job_view(self.runtime, self.sid)
            if (
                view is not None
                and view["state"] == state
                and view.get("code") == code
            ):
                return view
            time.sleep(0.01)
        self.fail(
            "Zustand "
            + state
            + "/"
            + code
            + " nicht erreicht: "
            + repr(vibe_chat.job_view(self.runtime, self.sid))
        )

    def wait_persisted(self, state, code, timeout=5):
        """Wartet, bis der Endzustand in der Auftragsdatei angekommen ist."""
        deadline = time.time() + timeout
        data = None
        while time.time() < deadline:
            try:
                data = json.loads(self.job_file().read_text(encoding="utf-8"))
            except (OSError, ValueError):
                data = None
            if (
                isinstance(data, dict)
                and data.get("state") == state
                and data.get("code") == code
            ):
                return data
            time.sleep(0.01)
        self.fail(
            "Auftragsdatei zeigt nicht "
            + state
            + "/"
            + code
            + ": "
            + repr(data)
        )

    def wait_job_condition(self, predicate, timeout=5):
        """Wartet auf eine Bedingung über der öffentlichen Auftragssicht."""
        deadline = time.time() + timeout
        view = None
        while time.time() < deadline:
            view = vibe_chat.job_view(self.runtime, self.sid)
            if view is not None and predicate(view):
                return view
            time.sleep(0.01)
        self.fail("Auftragsbedingung nicht erreicht: " + repr(view))

    def wait_local_job_condition(self, predicate, timeout=5):
        """Wartet auf eine Bedingung über einem gesperrten lokalen Auftrag."""
        deadline = time.time() + timeout
        snapshot = None
        while time.time() < deadline:
            with vibe_chat.JOBS_LOCK:
                job = vibe_chat.JOBS.get(str(self.sid))
                if isinstance(job, dict):
                    snapshot = dict(job)
                    snapshot["params"] = dict(job.get("params") or {})
            if snapshot is not None and predicate(snapshot):
                return snapshot
            time.sleep(0.01)
        self.fail("Lokale Auftragsbedingung nicht erreicht: " + repr(snapshot))

    def assert_no_process_local_flags(self, snapshot):
        """Der Auftrag führt keinen prozesslokalen Status mehr neben ``state``."""
        for flag in (
            "stop_active",
            "stop_token",
            "stop_persist_failed",
            "cancel_pending",
            "cancelled",
        ):
            self.assertNotIn(
                flag,
                snapshot,
                "Prozesslokales Statusfeld ist noch im Auftrag: "
                + flag
                + " in "
                + repr(snapshot),
            )

    def wait_job_file_condition(self, predicate, timeout=5):
        """Wartet auf eine Bedingung über der persistierten Auftragsdatei."""
        deadline = time.time() + timeout
        data = None
        while time.time() < deadline:
            try:
                data = json.loads(self.job_file().read_text(encoding="utf-8"))
            except (OSError, ValueError):
                data = None
            if isinstance(data, dict) and predicate(data):
                return data
            time.sleep(0.01)
        self.fail("Auftragsdatei-Bedingung nicht erreicht: " + repr(data))

    def wait_progress(self, expected, timeout=5):
        """Wartet, bis die öffentliche Sicht einen Tool-Fortschritt zeigt.

        ``expected`` ist ein Werkzeugname oder eine Prüffunktion über das
        ``progress``-Objekt.
        """
        deadline = time.time() + timeout
        view = None
        while time.time() < deadline:
            view = vibe_chat.job_view(self.runtime, self.sid)
            progress = view.get("progress") if isinstance(view, dict) else None
            if isinstance(progress, dict):
                tool = progress.get("tool")
                if callable(expected):
                    matched = expected(progress)
                else:
                    matched = tool == expected
                if matched:
                    return view
            time.sleep(0.01)
        self.fail(
            "Fortschritt "
            + repr(expected)
            + " nicht erreicht: "
            + repr(view)
        )

    def wait_persisted_progress(self, expected, timeout=5):
        """Wartet, bis derselbe Fortschritt in der Auftragsdatei steht."""
        deadline = time.time() + timeout
        data = None
        while time.time() < deadline:
            try:
                data = json.loads(self.job_file().read_text(encoding="utf-8"))
            except (OSError, ValueError):
                data = None
            if isinstance(data, dict):
                progress = data.get("progress")
                if isinstance(progress, dict):
                    tool = progress.get("tool")
                    if callable(expected):
                        matched = expected(progress)
                    else:
                        matched = tool == expected
                    if matched:
                        return data
            time.sleep(0.01)
        self.fail(
            "Persistierter Fortschritt "
            + repr(expected)
            + " nicht erreicht: "
            + repr(data)
        )

    def reset_job_files(self):
        """Leert den lokalen Auftragsspeicher und die Auftragsdatei."""
        vibe_chat.JOBS.clear()
        self.job_file().unlink(missing_ok=True)

    def write_job_file(
        self,
        job_id="cj_neu",
        state="error",
        code="job.exit",
        params=None,
        message="Der Agent endete mit Fehler (Exit 7).",
        session="",
        timeout=300,
        started=200.0,
        ended=205.0,
        generation=0,
        owner_pid=None,
        owner_instance=None,
        agent_pid=None,
        agent_pgid=None,
        timeout_source="default",
        progress=None,
        stop_reason=None,
    ):
        """Schreibt einen persistierten Auftrag im Altformat ohne ``schema_version``.

        ``generation`` wird mitgeschrieben; Besitzer- und Agentenfelder nur,
        wenn gesetzt, so dass Aufrufer ohne Besitzerangabe einen Altbestand
        ohne Besitzer erzeugen. ``_read_job`` migriert den Altbestand auf
        Schema-Version 2.
        """
        path = self.job_file()
        path.parent.mkdir(parents=True, exist_ok=True)
        record = {
            "id": job_id,
            "chat": self.sid,
            "state": state,
            "session": session,
            "message": message,
            "code": code,
            "params": dict(params or {}),
            "timeout": timeout,
            "timeout_source": timeout_source,
            "started": started,
            "ended": ended,
            "generation": generation,
            "progress": progress,
        }
        if owner_pid is not None:
            record["owner_pid"] = owner_pid
        if owner_instance is not None:
            record["owner_instance"] = str(owner_instance)
        if agent_pid is not None:
            record["agent_pid"] = int(agent_pid)
        if agent_pgid is not None:
            record["agent_pgid"] = int(agent_pgid)
        if stop_reason is not None:
            record["stop_reason"] = str(stop_reason)
        path.write_text(
            json.dumps(record, ensure_ascii=False, indent=1) + "\n",
            encoding="utf-8",
        )
        return record

    def local_job(
        self,
        job_id="cj_lokal",
        state="done",
        started=100.0,
        ended=105.0,
        generation=0,
        owner_pid=None,
    ):
        """Legt einen nur prozesslokalen Auftrag in ``JOBS`` ab."""
        job = {
            "id": job_id,
            "chat": self.sid,
            "runtime": str(self.runtime),
            "state": state,
            "session": "",
            "message": "",
            "code": "",
            "params": {},
            "stop_reason": "",
            "timeout": 300,
            "timeout_source": "default",
            "started": started,
            "progress": None,
            "ended": ended,
            "generation": generation,
            "owner_pid": owner_pid,
            "proc": None,
        }
        with vibe_chat.JOBS_LOCK:
            vibe_chat.JOBS[self.sid] = job
        return job

    def spawn_sleeping_child(self):
        """Startet einen echten, schlafenden Kindprozess und räumt ihn auf."""
        child = subprocess.Popen(
            [sys.executable, "-c", "import time; time.sleep(60)"],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )

        def cleanup():
            if child.poll() is None:
                child.terminate()
                try:
                    child.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    child.kill()
                    child.wait(timeout=5)

        self.addCleanup(cleanup)
        return child

    def track_real_process(self, proc):
        """Räumt einen echten Kindprozess auf, auch wenn er schon geerntet ist."""
        def cleanup():
            try:
                if proc.poll() is None:
                    proc.kill()
                    proc.wait(timeout=5)
            except (OSError, subprocess.SubprocessError):
                pass
            finally:
                stream = getattr(proc, "stdout", None)
                if stream is not None:
                    try:
                        stream.close()
                    except (OSError, ValueError):
                        pass

        self.addCleanup(cleanup)
        return proc

    def real_script_spawn(self, script):
        """Startet ein echtes Python-Skript als Agentenersatz.

        Der Rückgabewert ist ``(spawn, calls, spawned)``. ``spawn`` meldet sich
        erst zurück, nachdem das Skript seine Signalbehandlung eingerichtet und
        die Bereitschaftsdatei geschrieben hat; so läuft das Signal nicht mit
        dem Interpreterstart um die Wette.
        """
        ready = Path(self.tmp.name) / ("ready-" + str(time.time_ns()))
        calls = []
        spawned = []

        def spawn(argv, **kwargs):
            calls.append(list(argv))
            proc = subprocess.Popen(
                [sys.executable, "-c", script, str(ready)], **kwargs
            )
            spawned.append(proc)
            self.track_real_process(proc)
            deadline = time.time() + 10
            while not ready.exists():
                if proc.poll() is not None:
                    raise AssertionError(
                        "Der Ersatzprozess endete vor der Bereitschaft: "
                        + str(proc.returncode)
                    )
                if time.time() > deadline:
                    proc.kill()
                    raise AssertionError("Der Ersatzprozess wurde nicht bereit")
                time.sleep(0.01)
            return proc

        return spawn, calls, spawned

    def spawn_session_with_grandchild(self):
        """Startet einen echten Sitzungsführer mit SIGTERM-trotzendem Enkel.

        Der Rückgabewert ist ``(spawn, calls, spawned, ready, child_pid_file)``.
        Der Führer ist Prozessgruppenführer (``start_new_session=True``),
        schreibt seinen Enkel in dieselbe Gruppe und meldet sich erst bereit,
        wenn das Enkelkind SIGTERM ignoriert und bereit ist. Ein späteres
        SIGTERM beendet den Führer, während das Enkelkind in der Gruppe
        weiterlebt. Die Aufräumfunktion tötet die gesamte Gruppe.
        """
        ready = Path(self.tmp.name) / ("group-ready-" + str(time.time_ns()))
        child_pid_file = Path(str(ready) + ".child")
        child_code = (
            "import pathlib, signal, sys, time; "
            "signal.signal(signal.SIGTERM, signal.SIG_IGN); "
            "pathlib.Path(sys.argv[1]).write_text('r'); "
            "time.sleep(60)"
        )
        script = (
            "import os, pathlib, subprocess, sys, time\n"
            + ATOMIC_PID_WRITE
            + "ready = pathlib.Path(sys.argv[1])\n"
            "child_pid = pathlib.Path(str(ready) + '.child')\n"
            "child_ready = pathlib.Path(str(ready) + '.childready')\n"
            "child_code = " + repr(child_code) + "\n"
            "child = subprocess.Popen(\n"
            "    [sys.executable, '-c', child_code, str(child_ready)],\n"
            "    stdout=subprocess.DEVNULL,\n"
            "    stderr=subprocess.DEVNULL,\n"
            ")\n"
            "_write_pid(child_pid, child.pid)\n"
            "deadline = time.time() + 10\n"
            "while not child_ready.exists():\n"
            "    if time.time() > deadline:\n"
            "        raise SystemExit(1)\n"
            "    time.sleep(0.01)\n"
            "ready.write_text('ready')\n"
            "while True:\n"
            "    time.sleep(1)\n"
        )
        calls = []
        spawned = []

        def spawn(argv, **kwargs):
            calls.append(list(argv))
            proc = subprocess.Popen(
                [sys.executable, "-c", script, str(ready)], **kwargs
            )
            spawned.append(proc)
            pgid = proc.pid

            def cleanup():
                try:
                    os.killpg(pgid, signal.SIGKILL)
                except OSError:
                    pass
                try:
                    if proc.poll() is None:
                        proc.kill()
                    proc.wait(timeout=5)
                except (OSError, subprocess.SubprocessError):
                    pass
                stream = getattr(proc, "stdout", None)
                if stream is not None:
                    try:
                        stream.close()
                    except (OSError, ValueError):
                        pass

            self.addCleanup(cleanup)
            deadline = time.time() + 10
            while not ready.exists():
                if proc.poll() is not None:
                    raise AssertionError(
                        "Der Gruppenführer endete vor der Bereitschaft: "
                        + str(proc.returncode)
                    )
                if time.time() > deadline:
                    raise AssertionError("Der Gruppenführer wurde nicht bereit")
                time.sleep(0.01)
            return proc

        return spawn, calls, spawned, ready, child_pid_file

    def pid_alive(self, pid):
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            return False
        except PermissionError:
            return True
        except OSError:
            return True
        return True

    def group_alive(self, pgid):
        try:
            os.killpg(pgid, 0)
        except ProcessLookupError:
            return False
        except PermissionError:
            return True
        except OSError:
            return True
        return True

    def fail_job_file_writes(self):
        """Lässt Schreibvorgänge auf die Auftragsdatei scheitern."""
        real_write_text = vibe_chat.vibe_storage.write_text
        target = self.job_file()

        def fail_write(path, text, *args, **kwargs):
            if Path(path) == target:
                raise OSError("Auftragsdatei nicht schreibbar")
            return real_write_text(path, text, *args, **kwargs)

        return mock.patch.object(
            vibe_chat.vibe_storage, "write_text", side_effect=fail_write
        )

    @contextlib.contextmanager
    def continuous_output_stream(self, proc):
        """Simuliert einen dauerhaft lesbaren Ausgabedeskriptor.

        ``select`` meldet den Deskriptor immer bereit, ``os.read`` liefert
        gedrosselt endlose Daten ohne Zeilenumbruch. Beim Verlassen wird der
        Auftrag beendet, die anstehenden Ereignisse werden gesetzt und der
        Lebenszyklus-Thread wird mit begrenzter Wartezeit eingesammelt, damit
        kein Thread aus dem Test heraus weiterläuft.
        """
        stopped = threading.Event()
        stream = DescriptorStream()
        previous = proc.stdout
        proc.stdout = stream

        def fake_select(readers, _writers, _errors, _timeout):
            if stopped.is_set():
                return ([], [], [])
            return (list(readers), [], [])

        def fake_read(_fd, _size):
            if stopped.wait(0.005):
                return b""
            return b"x"

        try:
            with mock.patch.object(
                vibe_chat.select, "select", side_effect=fake_select
            ), mock.patch.object(
                vibe_chat.os, "read", side_effect=fake_read
            ):
                yield stream
        finally:
            with vibe_chat.JOBS_LOCK:
                job = vibe_chat.JOBS.get(str(self.sid))
                events = []
                thread = None
                if isinstance(job, dict):
                    if job.get("state") not in ("done", "error", "cancelled"):
                        job["state"] = "cancelled"
                        job["stop_reason"] = ""
                    events = [
                        value
                        for value in job.values()
                        if isinstance(value, threading.Event)
                    ]
                    thread = job.get("lifecycle")
            stopped.set()
            for event in events:
                event.set()
            if thread is not None:
                thread.join(2)
            proc.stdout = previous
            stream.close()

    def read_descriptor_job_stream(self, payload):
        """Liest einen ``_JobStream``-Deskriptorstrom bis EOF/Fehler."""
        stream = DescriptorStream()
        proc = FakeProcess()
        proc.stdout = stream
        consumed = {"pos": 0}

        def fake_select(readers, _writers, _errors, _timeout):
            return (list(readers), [], [])

        def fake_read(_fd, size):
            pos = consumed["pos"]
            if pos >= len(payload):
                return b""
            end = min(len(payload), pos + max(1, size))
            consumed["pos"] = end
            return payload[pos:end]

        collected = []
        try:
            with mock.patch.object(
                vibe_chat.select, "select", side_effect=fake_select
            ), mock.patch.object(
                vibe_chat.os, "read", side_effect=fake_read
            ):
                job_stream = vibe_chat._JobStream(proc)
                deadline = time.monotonic() + 2
                while time.monotonic() < deadline:
                    collected.extend(job_stream.read_lines())
                    if job_stream.eof or job_stream.error is not None:
                        break
            return job_stream, collected
        finally:
            stream.close()

    def read_queue_job_stream(self, line):
        """Liest einen nicht-deskriptorbasierten ``_JobStream`` bis EOF/Fehler."""
        proc = FakeProcess(lines=[line])
        job_stream = vibe_chat._JobStream(proc)
        collected = []
        try:
            deadline = time.monotonic() + 2
            while time.monotonic() < deadline:
                collected.extend(job_stream.read_lines())
                if job_stream.eof or job_stream.error is not None:
                    break
                time.sleep(0.005)
        finally:
            close = getattr(job_stream, "close", None)
            if callable(close):
                try:
                    close()
                except Exception:  # noqa: BLE001 - Test-Cleanup
                    pass
            pump = getattr(job_stream, "pump", None)
            if pump is not None:
                pump.join(2)
        return job_stream, collected

    def hint_of(self, spawn, user_text):
        """Fähigkeitshinweis aus dem letzten argv-Element herauslösen.

        Der Hinweis steht vor dem unveränderten Nutzertext; beides wird in
        demselben Prompt an den Harness übergeben.
        """
        prompt = spawn.calls[0]["argv"][-1]
        self.assertTrue(
            prompt.rstrip().endswith(user_text),
            "Der Nutzertext steht nicht unverändert am Ende des Prompts: " + repr(prompt),
        )
        hint = prompt[: prompt.rfind(user_text)]
        self.assertTrue(hint.strip(), "Es wurde kein Fähigkeitshinweis übergeben")
        return hint


def free_port():
    """Freier TCP-Port für den Testserver."""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def chat_env(root, home, port):
    """Umgebung für einen isolierten Dashboard-Testserver (kein echter Dienst)."""
    env = os.environ.copy()
    for key in (
        "VIBE", "VIBE_NO_CONTAINER", "VIBE_PROFILE", "VIBE_INSTALL",
        "VIBE_RUNTIME", "VIBE_STATE", "VIBE_AGENTS_DIR", "VIBE_CONFIG_FILE",
        "VIBE_CONFIG_DIR", "VIBE_UI_PORT", "VIBE_OPENCODE_PORT", "VIBE_UI_BIND",
        "VIBE_CONTAINER", "VIBE_CHAT_TIMEOUT", "XDG_CONFIG_HOME",
    ):
        env.pop(key, None)
    env.update({
        "VIBE": str(root),
        "VIBE_NO_CONTAINER": "1",
        "VIBE_UI_PORT": str(port),
        "HOME": str(home),
        "VIBE_STATE": str(Path(root) / "_state"),
        "VIBE_RUNTIME": str(Path(root) / "_logs"),
        "VIBE_AGENTS_DIR": str(Path(home) / ".config" / "opencode" / "agents"),
        "VIBE_CONFIG_FILE": str(Path(home) / ".config" / "vibe" / "config.json"),
    })
    return env


class ChatApiFixture(unittest.TestCase):
    """``POST /api/chat``: Ablehnungen tragen stabile ``code``/``params``.

    Die Oberfläche lokalisiert die Meldung anhand des Codes; der deutsche
    Meldungstext bleibt nur Rückfall. Geprüft wird die Envelope des echten
    Dashboards (isolierter Laufzeitordner, ohne Agentenlauf).
    """

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.root = Path(cls.tmp.name)
        cls.home = cls.root / "home"
        cls.home.mkdir()
        cls.state = cls.root / "_state"
        cls.state.mkdir()
        cls.log_dir = cls.root / "_logs"
        cls.log_dir.mkdir()
        (cls.home / ".config" / "opencode" / "agents").mkdir(parents=True)
        cls.fakebin = cls.root / "fakebin"
        cls.fakebin.mkdir()
        cls.hold = cls.root / "opencode.hold"
        cls.exit_marker = cls.root / "opencode.exit"
        fake = cls.fakebin / "opencode"
        fake.write_text(FAKE_CHAT_OPENCODE, encoding="utf-8")
        fake.chmod(0o755)
        cls.port = free_port()
        cls.env = chat_env(cls.root, cls.home, cls.port)
        cls.env["PATH"] = str(cls.fakebin) + os.pathsep + cls.env.get("PATH", "")
        cls.env["VIBE_TEST_CHAT_HOLD"] = str(cls.hold)
        cls.env["VIBE_TEST_CHAT_EXIT"] = str(cls.exit_marker)
        cls.env["VIBE_ASSISTANT_SANDBOX"] = "off"
        cls.proc = cls.start_web(cls.port)
        cls.token = (cls.log_dir / "web.token").read_text(encoding="utf-8").strip()
        cls.base = f"http://127.0.0.1:{cls.port}"

    @classmethod
    def start_web(cls, port):
        env = dict(cls.env)
        env["VIBE_UI_PORT"] = str(port)
        proc = subprocess.Popen(
            [sys.executable, str(REPO / "bin" / "vibe-web.py")],
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
        )
        token_file = cls.log_dir / "web.token"
        deadline = time.time() + 20
        while time.time() < deadline:
            if token_file.exists():
                try:
                    with socket.create_connection(("127.0.0.1", port), timeout=0.5):
                        break
                except OSError:
                    pass
            if proc.poll() is not None:
                output = proc.stdout.read() if proc.stdout else ""
                raise AssertionError("vibe-web wurde vorzeitig beendet: " + output)
            time.sleep(0.05)
        else:
            if proc.poll() is None:
                proc.terminate()
                try:
                    proc.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait()
            raise AssertionError("vibe-web ist nicht erreichbar")
        return proc

    @staticmethod
    def stop_web(proc):
        if proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait()
        if proc.stdout:
            proc.stdout.close()

    @classmethod
    def tearDownClass(cls):
        cls.stop_web(cls.proc)
        cleanup_temporary(cls.tmp)

    def restart_web(self):
        """Beendet das Dashboard und startet einen frischen Prozess auf
        demselben Laufzeitordner."""
        cls = type(self)
        cls.stop_web(cls.proc)
        cls.port = free_port()
        cls.proc = cls.start_web(cls.port)
        cls.token = (cls.log_dir / "web.token").read_text(encoding="utf-8").strip()
        cls.base = f"http://127.0.0.1:{cls.port}"

    def setUp(self):
        folder = self.log_dir / "chat"
        shutil.rmtree(folder, ignore_errors=True)
        self.hold.unlink(missing_ok=True)
        self.exit_marker.unlink(missing_ok=True)
        self.roles({})

    def roles(self, rollen):
        (self.state / "profiles.json").write_text(
            json.dumps({"rollen": rollen}, ensure_ascii=False), encoding="utf-8")

    def write_recovered_running_job(self, sid):
        """Persistierter laufender Auftrag einer anderen Dashboard-Instanz.

        Der Agent verweist auf den lebenden Testprozess, damit der Auftrag
        nicht als Waise abgeglichen wird; der eigene Runtime-Lock des
        Dashboards allein schützt einen nicht-lokalen Auftrag nicht.
        """
        job_path = self.log_dir / "chat" / "jobs" / (sid + ".json")
        job_path.parent.mkdir(parents=True, exist_ok=True)
        record = {
            "id": "cj_wieder",
            "chat": sid,
            "state": "running",
            "session": "",
            "message": "",
            "code": "",
            "params": {},
            "timeout": 300,
            "timeout_source": "default",
            "started": time.time() - 5,
            "ended": 0,
            "generation": 1,
            "owner_pid": os.getpid(),
            "owner_instance": "other-dashboard-instance",
            "agent_pid": os.getpid(),
            "agent_pgid": 0,
            "progress": {"tool": "bash", "at": time.time() - 2},
        }
        job_path.write_text(
            json.dumps(record, ensure_ascii=False, indent=1) + "\n",
            encoding="utf-8",
        )
        return job_path

    def post(self, body):
        request = urllib.request.Request(
            self.base + "/api/chat",
            data=json.dumps(body).encode("utf-8"),
            headers={"X-Token": self.token, "Content-Type": "application/json"},
            method="POST",
        )
        try:
            with urllib.request.urlopen(request, timeout=10) as response:
                return response.status, json.loads(response.read().decode("utf-8"))
        except urllib.error.HTTPError as error:
            return error.code, json.loads(error.read().decode("utf-8"))

    def get_chat(self, sid):
        request = urllib.request.Request(
            self.base + "/api/chat?session=" + sid,
            headers={"X-Token": self.token},
        )
        with urllib.request.urlopen(request, timeout=10) as response:
            return response.status, json.loads(response.read().decode("utf-8"))

    def wait_terminal_job(self, sid, code, timeout=15):
        deadline = time.time() + timeout
        chat = None
        while time.time() < deadline:
            _status, chat = self.get_chat(sid)
            job = (chat or {}).get("job") or {}
            if job.get("state") == "error" and job.get("code") == code:
                return chat
            time.sleep(0.1)
        self.fail("Endzustand " + code + " nicht erreicht: " + repr(chat))
