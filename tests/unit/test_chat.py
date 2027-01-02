"""Chat mit dem Vibe-Agenten: Sitzungsspeicher, Ereigniszerlegung und Aufträge.

Aufruf: python3 -m unittest tests.unit.test_chat -v

Der Chat ist die Support-Oberfläche für den globalen Agenten mit der
reservierten Rolle ``vibe`` (GH-278). Geprüft werden die Zusagen aus Ticket,
SPEC und Vertrag: nur die letzten fünf Sitzungen bleiben erhalten, der Titel
kommt aus der ersten Nutzernachricht, Reasoning wird nie gespeichert und ein
Auftrag endet immer in einem klaren Zustand (done/error/cancelled). Der Prompt
an den Harness trägt einen Fähigkeitshinweis vor dem unveränderten Nutzertext;
dieser Hinweis bleibt aus dem Sitzungsverlauf fern.
"""

import ast
import contextlib
import json
import os
import re
import shutil
import signal
import socket
import stat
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

from vibe import vibe_agents, vibe_chat, vibe_storage  # noqa: E402
from tests.unit import env_support  # noqa: E402

REASONING_SENTINEL = "GEHEIMES-DENKEN-GH-278"

# Wird in generierte Helferskripte eingebettet: PID-Dateien werden erst unter
# temporärem Namen vollständig geschrieben und dann atomar umbenannt, damit
# Tests nie eine sichtbare, aber noch leere PID-Datei lesen.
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


def modes_supported(folder):
    """FUSE-/NTFS-Toleranz: Rechte nur prüfen, wenn das Dateisystem sie trägt."""
    probe = Path(folder) / ".mode-probe"
    try:
        probe.write_text("x", encoding="utf-8")
        probe.chmod(0o600)
        return stat.S_IMODE(probe.stat().st_mode) & 0o077 == 0
    finally:
        try:
            probe.unlink()
        except OSError:
            pass


def bwrap_unshare_pid_available():
    """Wahr, wenn bwrap mit PID-Namespace und ``--die-with-parent`` läuft.

    Der Probeaufruf nutzt dieselben Namespace-Optionen wie der Job und
    scheitert auf Systemen, auf denen User-Namespaces gesperrt sind.
    """
    if os.name != "posix":
        return False
    bwrap = shutil.which("bwrap")
    if not bwrap:
        return False
    try:
        result = subprocess.run(
            [
                bwrap,
                "--unshare-pid",
                "--die-with-parent",
                "--ro-bind",
                "/",
                "/",
                "--dev",
                "/dev",
                "--proc",
                "/proc",
                "true",
            ],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=5,
        )
    except (OSError, subprocess.SubprocessError):
        return False
    return result.returncode == 0


def free_port():
    """Freier TCP-Port für den Testserver."""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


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


class ChatSessionStoreTest(unittest.TestCase):
    """Sitzungsspeicher unter ``<runtime>/chat`` (eine JSON-Datei je Chat)."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.runtime = Path(self.tmp.name) / "_logs"
        self.modes = modes_supported(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def folder(self):
        return Path(vibe_chat.chat_dir(self.runtime))

    def write_session(
        self,
        sid,
        title="",
        mtime=None,
        messages=None,
        created="2026-12-10T10:00:00Z",
    ):
        """Schreibt eine Sitzungsdatei im vertraglichen Laufzeitformat."""
        self.folder().mkdir(parents=True, exist_ok=True)
        record = {
            "id": sid,
            "title": title,
            "created": created,
            "updated": created,
            "opencode_session": "",
            "messages": messages or [],
        }
        path = self.folder() / (sid + ".json")
        path.write_text(
            json.dumps(record, ensure_ascii=False, indent=1) + "\n",
            encoding="utf-8",
        )
        if mtime is not None:
            os.utime(path, (mtime, mtime))
        return path

    def write_job(self, sid, state="error", code="job.exit"):
        """Schreibt eine Auftragsdatei im vertraglichen Format ``jobs/<sid>.json``."""
        folder = self.folder() / "jobs"
        folder.mkdir(parents=True, exist_ok=True)
        path = folder / (sid + ".json")
        path.write_text(
            json.dumps(
                {
                    "id": "cj_" + sid,
                    "chat": sid,
                    "state": state,
                    "session": "",
                    "message": "Fehler",
                    "code": code,
                    "params": {},
                    "timeout": 300,
                    "started": 1.0,
                    "ended": 2.0,
                },
                ensure_ascii=False,
                indent=1,
            )
            + "\n",
            encoding="utf-8",
        )
        return path

    def jobs_folder(self):
        return self.folder() / "jobs"

    def test_session_id_matches_the_contract_pattern(self):
        """Vorbedingung: keine.

        Aktion: Zwanzig Kennungen erzeugen.

        Erwartung: Alle sind eindeutig und folgen ``^c[0-9a-f]{12}$``; nur so
        kann aus einer Eingabe kein Pfad entstehen.
        """
        ids = {vibe_chat.session_id() for _ in range(20)}

        self.assertEqual(20, len(ids), "Die Kennungen sind nicht eindeutig")
        for sid in ids:
            with self.subTest(sid=sid):
                self.assertRegex(sid, r"^c[0-9a-f]{12}$")

    def test_new_session_writes_one_private_json_file(self):
        """Vorbedingung: leerer Laufzeitordner.

        Aktion: ``new_session`` aufrufen.

        Erwartung: Genau ``<runtime>/chat/<id>.json`` entsteht, mit den
        vertraglichen Feldern, leerer Nachrichtenliste und ohne
        opencode-Session. Auf Dateisystemen mit Rechten ist die Datei 0600.
        """
        record = vibe_chat.new_session(self.runtime)

        path = self.folder() / (record["id"] + ".json")
        self.assertTrue(path.is_file(), "Die Sitzungsdatei fehlt")
        self.assertEqual(1, len(list(self.folder().glob("*.json"))))
        stored = json.loads(path.read_text(encoding="utf-8"))
        self.assertEqual(record["id"], stored["id"])
        self.assertEqual("", stored["title"])
        self.assertEqual("", stored["opencode_session"])
        self.assertEqual([], stored["messages"])
        self.assertTrue(stored["created"].endswith("Z"))
        self.assertEqual(stored["created"], stored["updated"])
        if self.modes:
            self.assertEqual(
                0o600,
                stat.S_IMODE(path.stat().st_mode),
                "Die Sitzungsdatei ist nicht nur für den Eigentümer lesbar",
            )

    def test_list_sessions_is_newest_first_and_summarizes(self):
        """Vorbedingung: drei Sitzungen mit wachsender Änderungszeit.

        Aktion: ``list_sessions`` lesen.

        Erwartung: Neueste zuerst; jede Zusammenfassung trägt genau
        ``id, title, created, updated, message_count``.
        """
        ids = ["c000000000001", "c000000000002", "c000000000003"]
        for index, sid in enumerate(ids):
            self.write_session(
                sid,
                title="Sitzung " + str(index),
                mtime=1000 + index,
                messages=[{"id": "m1", "role": "user", "text": "x", "at": ""}],
            )

        result = vibe_chat.list_sessions(self.runtime)

        self.assertEqual([ids[2], ids[1], ids[0]], [entry["id"] for entry in result])
        self.assertEqual(
            {"id", "title", "created", "updated", "message_count"},
            set(result[0]),
        )
        self.assertEqual("Sitzung 2", result[0]["title"])
        self.assertEqual(1, result[0]["message_count"])

    def test_title_comes_from_the_first_user_message_and_is_capped(self):
        """Vorbedingung: neue Sitzung ohne Titel.

        Aktion: Eine lange erste Nutzernachricht anhängen, danach weitere
        Nachrichten.

        Erwartung: Der Titel ist die erste Nachricht mit zusammengefassten
        Leerzeichen, höchstens 60 Zeichen; spätere Nachrichten ändern ihn nicht.
        """
        record = vibe_chat.new_session(self.runtime)
        first = "  Erste   Nachricht " + "x" * 80
        expected = " ".join(first.split())[:60]

        vibe_chat.append_message(self.runtime, record["id"], "user", first)
        stored = vibe_chat.load_session(self.runtime, record["id"])
        self.assertEqual(expected, stored["title"])
        self.assertLessEqual(len(stored["title"]), 60)

        vibe_chat.append_message(self.runtime, record["id"], "user", "Zweite Nachricht")
        vibe_chat.append_message(self.runtime, record["id"], "assistant", "Antwort")
        stored = vibe_chat.load_session(self.runtime, record["id"])
        self.assertEqual(expected, stored["title"])

    def test_append_message_updates_the_timestamp_and_returns_the_message(self):
        """Vorbedingung: neue Sitzung.

        Aktion: Eine Nutzernachricht anhängen.

        Erwartung: Die Nachricht hat Kennung ``m…``, Rolle und den gesendeten
        Text unverändert; ``updated`` der Sitzung entspricht ihrem Zeitstempel.
        """
        record = vibe_chat.new_session(self.runtime)

        message = vibe_chat.append_message(
            self.runtime, record["id"], "user", "Hallo Chat"
        )

        self.assertRegex(message["id"], r"^m[0-9a-f]+$")
        self.assertEqual("user", message["role"])
        self.assertEqual("Hallo Chat", message["text"])
        stored = vibe_chat.load_session(self.runtime, record["id"])
        self.assertEqual(message["at"], stored["updated"])
        self.assertEqual([message], stored["messages"])

    def test_append_message_rejects_unknown_sessions_and_roles(self):
        """Vorbedingung: eine gültige Sitzung.

        Aktion: Anhängen an eine unbekannte Kennung, mit unbekannter Rolle und
        mit Nicht-Text.

        Erwartung: Jeweils ``ValueError``; die gültige Sitzung bleibt unverändert.
        """
        record = vibe_chat.new_session(self.runtime)
        cases = [
            ("c000000000000", "user", "Hallo"),
            (record["id"], "root", "Hallo"),
            (record["id"], "user", 5),
        ]
        for sid, role, text in cases:
            with self.subTest(sid=sid, role=role):
                with self.assertRaises(ValueError):
                    vibe_chat.append_message(self.runtime, sid, role, text)
        self.assertEqual([], vibe_chat.load_session(self.runtime, record["id"])["messages"])

    def test_prune_keeps_exactly_the_newest_five_and_deletes_files(self):
        """Vorbedingung: sieben Sitzungsdateien mit wachsender Änderungszeit.

        Aktion: ``prune`` ausführen.

        Erwartung: Die fünf neuesten Dateien bleiben, die zwei ältesten sind
        gelöscht und nicht mehr ladbar.
        """
        ids = ["c%012x" % index for index in range(1, 8)]
        for index, sid in enumerate(ids):
            self.write_session(sid, mtime=1000 + index)

        vibe_chat.prune(self.runtime)

        remaining = sorted(path.stem for path in self.folder().glob("*.json"))
        self.assertEqual(sorted(ids[2:]), remaining)
        self.assertIsNone(vibe_chat.load_session(self.runtime, ids[0]))
        self.assertIsNone(vibe_chat.load_session(self.runtime, ids[1]))
        self.assertIsNotNone(vibe_chat.load_session(self.runtime, ids[6]))

    def test_prune_removes_the_job_file_of_pruned_sessions(self):
        """Vorbedingung: sieben Sitzungen mit je einer Auftragsdatei.

        Aktion: ``prune`` ausführen.

        Erwartung: Die Auftragsdateien der beiden ältesten, gelöschten
        Sitzungen sind ebenfalls entfernt; die der neuesten fünf bleiben
        lesbar.
        """
        ids = ["c%012x" % index for index in range(1, 8)]
        for index, sid in enumerate(ids):
            self.write_session(sid, mtime=1000 + index)
            self.write_job(sid)

        vibe_chat.prune(self.runtime)

        for sid in ids[:2]:
            with self.subTest(sid=sid):
                self.assertFalse(
                    (self.jobs_folder() / (sid + ".json")).exists(),
                    "Die Auftragsdatei einer gelöschten Sitzung blieb liegen",
                )
                self.assertIsNone(vibe_chat.job_view(self.runtime, sid))
        for sid in ids[2:]:
            with self.subTest(sid=sid):
                self.assertTrue((self.jobs_folder() / (sid + ".json")).is_file())
                self.assertIsNotNone(vibe_chat.job_view(self.runtime, sid))

    def test_legacy_session_without_a_job_file_stays_readable(self):
        """Vorbedingung: eine alte Sitzungsdatei ohne Auftragsdatei.

        Aktion: Sitzung laden und ``job_view`` abfragen.

        Erwartung: Die Sitzung bleibt vollständig lesbar; ein Auftrag fehlt
        ohne Ausnahme (``None``).
        """
        sid = "c0000000000aa"
        self.write_session(sid, title="Alte Sitzung")

        record = vibe_chat.load_session(self.runtime, sid)
        self.assertEqual(sid, record["id"])
        self.assertEqual("Alte Sitzung", record["title"])
        self.assertIsNone(vibe_chat.job_view(self.runtime, sid))

    def test_new_session_prunes_older_sessions(self):
        """Vorbedingung: sechs ältere Sitzungen.

        Aktion: Eine neue Sitzung anlegen.

        Erwartung: Danach liegen genau fünf Dateien vor, die neue Sitzung ist
        dabei, die älteste ist gelöscht.
        """
        old = ["c%012x" % index for index in range(1, 7)]
        for index, sid in enumerate(old):
            self.write_session(sid, mtime=1000 + index)

        record = vibe_chat.new_session(self.runtime)

        files = sorted(path.stem for path in self.folder().glob("*.json"))
        self.assertEqual(5, len(files))
        self.assertIn(record["id"], files)
        self.assertNotIn(old[0], files)

    def test_set_opencode_session_is_persisted(self):
        """Vorbedingung: neue Sitzung ohne opencode-Session.

        Aktion: ``set_opencode_session`` aufrufen.

        Erwartung: Der Wert steht in der Datei; eine unbekannte Sitzung wird mit
        ``ValueError`` abgelehnt.
        """
        record = vibe_chat.new_session(self.runtime)

        vibe_chat.set_opencode_session(self.runtime, record["id"], "ses_abc")

        self.assertEqual(
            "ses_abc",
            vibe_chat.load_session(self.runtime, record["id"])["opencode_session"],
        )
        with self.assertRaises(ValueError):
            vibe_chat.set_opencode_session(self.runtime, "c000000000000", "ses_x")

    def test_load_session_accepts_only_valid_ids(self):
        """Vorbedingung: eine gültige Sitzung.

        Aktion: Sie und mehrere ungültige Kennungen laden.

        Erwartung: Die gültige liefert den Satz, alle ungültigen ``None`` statt
        eines Pfadzugriffs.
        """
        record = vibe_chat.new_session(self.runtime)

        self.assertIsNotNone(vibe_chat.load_session(self.runtime, record["id"]))
        for bad in ("", "c123", "../" + record["id"], record["id"] + "/x", None, 5):
            with self.subTest(bad=bad):
                self.assertIsNone(vibe_chat.load_session(self.runtime, bad))

    def test_public_session_returns_plain_data(self):
        """Vorbedingung: eine gespeicherte Sitzung.

        Aktion: ``public_session`` aufrufen.

        Erwartung: Die öffentliche Sicht enthält dieselben vertraglichen Werte
        (interne Felder sind derzeit nicht vorhanden, Gleichheit ist erlaubt).
        """
        record = vibe_chat.new_session(self.runtime)

        public = vibe_chat.public_session(record)

        self.assertEqual(record, public)
        self.assertEqual(record["id"], public["id"])
        self.assertIn("messages", public)


class ChatEventPartsTest(unittest.TestCase):
    """Zerlegung einer opencode-JSON-Zeile in ``(kind, text)``-Teile."""

    def parts(self, event):
        return vibe_chat.event_parts(json.dumps(event, ensure_ascii=False))

    def test_text_event_reports_text_and_session(self):
        """Vorbedingung: Text-Ereignis mit ``sessionID``.

        Aktion: ``event_parts`` aufrufen.

        Erwartung: Ein Textteil mit dem Inhalt und ein Sitzungsteil mit der
        Kennung.
        """
        parts = self.parts(
            {"type": "text", "part": {"text": "Hallo Welt"}, "sessionID": "ses_1"}
        )

        self.assertIn(("text", "Hallo Welt"), parts)
        self.assertIn(("session", "ses_1"), parts)

    def test_reasoning_event_is_returned_separately(self):
        """Vorbedingung: Reasoning-Ereignis.

        Aktion: ``event_parts`` aufrufen.

        Erwartung: Ein ``reasoning``-Teil; kein ``text``-Teil, damit der
        Auftrag das Denken verwerfen kann.
        """
        parts = self.parts(
            {"type": "reasoning", "part": {"text": "Ich denke nach"}, "sessionID": "ses_1"}
        )

        self.assertIn(("reasoning", "Ich denke nach"), parts)
        self.assertNotIn("text", [kind for kind, _text in parts])

    def test_tool_use_event_yields_a_tool_part(self):
        """Vorbedingung: Werkzeug-Ereignis im opencode-Format ``tool_use``.

        Aktion: ``event_parts`` aufrufen.

        Erwartung: Genau ein ``tool``-Teil, der den Werkzeugnamen nennt; der
        Text ist keine Modellausgabe und wird nicht als Nachricht gespeichert.
        """
        parts = self.parts(
            {
                "type": "tool_use",
                "part": {
                    "tool": "bash",
                    "state": {"status": "completed", "input": {"command": "ls -la"}},
                },
                "sessionID": "ses_1",
            }
        )

        tools = [text for kind, text in parts if kind == "tool"]
        self.assertEqual(1, len(tools), parts)
        self.assertIn("bash", tools[0])

    def test_error_event_carries_the_message(self):
        """Vorbedingung: Fehler-Ereignis mit verschachtelter Meldung.

        Aktion: ``event_parts`` aufrufen.

        Erwartung: Ein ``error``-Teil mit der Meldung aus ``error.data``.
        """
        parts = self.parts(
            {
                "type": "error",
                "error": {"name": "UnknownError", "data": {"message": "Modell nicht erreichbar"}},
                "sessionID": "ses_1",
            }
        )

        errors = [text for kind, text in parts if kind == "error"]
        self.assertEqual(["Modell nicht erreichbar"], errors)

    def test_a_line_without_content_still_reports_the_session(self):
        """Vorbedingung: Ereignis ohne Inhaltsteil, aber mit ``sessionID``.

        Aktion: ``event_parts`` aufrufen.

        Erwartung: Nur der Sitzungsteil; die Kennung geht nicht verloren.
        """
        parts = self.parts({"type": "step_start", "sessionID": "ses_9"})

        self.assertEqual([("session", "ses_9")], parts)

    def test_legacy_message_end_splits_text_and_thinking(self):
        """Vorbedingung: älteres ``message_end`` mit Text- und Thinking-Block.

        Aktion: ``event_parts`` aufrufen.

        Erwartung: Text als ``text``, Denken als ``reasoning`` (niemals als
        sichtbarer Text).
        """
        parts = self.parts(
            {
                "type": "message_end",
                "message": {
                    "content": [
                        {"type": "text", "text": "Antwort"},
                        {"type": "thinking", "text": "Gedanke"},
                    ]
                },
            }
        )

        self.assertIn(("text", "Antwort"), parts)
        self.assertIn(("reasoning", "Gedanke"), parts)

    def test_invalid_and_empty_lines_yield_nothing(self):
        """Vorbedingung: keine.

        Aktion: Leere, kaputte, fremde und inhaltslose Zeilen zerlegen.

        Erwartung: Jeweils eine leere Liste statt einer Ausnahme.
        """
        for line in ("", "   ", "kein json", "[]", '{"type":"text"}', None):
            with self.subTest(line=line):
                self.assertEqual([], vibe_chat.event_parts(line))


class ChatJobTest(unittest.TestCase):
    """Auftragslebenszyklus mit einem Ersatz für ``subprocess.Popen``."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.runtime = Path(self.tmp.name) / "_logs"
        self.modes = modes_supported(self.tmp.name)
        self.session = vibe_chat.new_session(self.runtime, title="Probe")
        self.sid = self.session["id"]
        vibe_chat.JOBS.clear()
        self.procs = []
        self.addCleanup(self.tmp.cleanup)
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
        child_ready = Path(str(ready) + ".childready")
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

    def test_text_is_persisted_reasoning_is_not_and_session_is_captured(self):
        """Vorbedingung: Ersatzprozess liefert Text-, Reasoning-, Werkzeug-
        und Legacy-Thinking-Ereignisse mit ``sessionID`` und endet mit 0.

        Aktion: Auftrag starten und abwarten.

        Erwartung: Zustand ``done``; gespeichert sind nur die Textteile als
        Assistenten-Nachrichten (kein Nutzertext, kein Reasoning), die
        opencode-Session ist übernommen. Der Aufruf nutzt den vertraglichen
        opencode-Befehl ohne ``--session``; der Prompt endet mit dem
        unveränderten Nutzertext (davor steht der Fähigkeitshinweis).
        """
        oc = "ses_chat_abc"
        lines = [
            json.dumps({"type": "text", "part": {"text": "Hallo"}, "sessionID": oc}) + "\n",
            json.dumps(
                {"type": "reasoning", "part": {"text": REASONING_SENTINEL}, "sessionID": oc}
            )
            + "\n",
            json.dumps(
                {
                    "type": "tool_use",
                    "part": {"tool": "bash", "state": {"status": "completed"}},
                    "sessionID": oc,
                }
            )
            + "\n",
            json.dumps({"type": "text", "part": {"text": "Welt"}, "sessionID": oc}) + "\n",
            json.dumps(
                {
                    "type": "message_end",
                    "message": {
                        "content": [{"type": "thinking", "text": REASONING_SENTINEL + "-legacy"}]
                    },
                }
            )
            + "\n",
        ]

        job, proc, spawn = self.start(lines=lines, prompt="Wie geht das?")

        view = self.wait_state("done")
        record = vibe_chat.load_session(self.runtime, self.sid)
        self.assertEqual(["Hallo", "Welt"], [m["text"] for m in record["messages"]])
        self.assertEqual(
            "assistant", record["messages"][0]["role"], "start_job darf die Nutzernachricht nicht selbst anhängen"
        )
        stored = json.dumps(record, ensure_ascii=False)
        self.assertNotIn(REASONING_SENTINEL, stored, "Reasoning wurde gespeichert")
        self.assertEqual(oc, record["opencode_session"])
        self.assertEqual(oc, view["session"])
        self.assertEqual("", view["code"], "Ein erfolgreicher Auftrag trägt keinen Fehlercode")
        self.assertEqual({}, view["params"])

        argv = spawn.calls[0]["argv"]
        self.assertEqual(
            [
                "opencode",
                "run",
                "--standalone",
                "--auto",
                "--thinking",
                "--format",
                "json",
                "--agent",
                "vibe-agent",
            ],
            argv[:9],
        )
        self.assertIn("--model", argv)
        self.assertEqual("opencode/vibe-modell", argv[argv.index("--model") + 1])
        self.assertNotIn("--session", argv)
        self.assertTrue(
            argv[-1].rstrip().endswith("Wie geht das?"),
            "Der unveränderte Nutzertext muss am Ende des Prompts stehen",
        )
        self.assertEqual(
            str(self.runtime), spawn.calls[0]["kwargs"]["cwd"],
            "Der Agentenprozess läuft nicht im Laufzeitordner",
        )

    def test_prompt_carries_a_capability_hint_before_the_user_text(self):
        """Vorbedingung: Ersatzprozess ohne Ausgabe, neue Sitzung.

        Aktion: Einen Auftrag mit einem markanten Nutzertext starten.

        Erwartung: Das letzte argv-Element enthält einen nichtleeren
        Fähigkeitshinweis und danach genau den unveränderten Nutzertext am
        Ende. Der Hinweis wird nicht als eigenes argv-Element übergeben.
        """
        user_text = "Wie erreiche ich die Agenten?"
        _job, _proc, spawn = self.start(prompt=user_text)
        self.wait_state("done")

        prompt = spawn.calls[0]["argv"][-1]
        self.assertTrue(prompt.rstrip().endswith(user_text), prompt)
        self.assertNotEqual(user_text, prompt, "Der Prompt enthält keinen Hinweis")
        hint = prompt[: prompt.rfind(user_text)]
        self.assertTrue(hint.strip(), "Der Fähigkeitshinweis ist leer")

    def test_prompt_hint_explains_interactive_questions(self):
        """Vorbedingung: Auftrag mit Ersatzprozess.

        Aktion: Den übergebenen Fähigkeitshinweis lesen.

        Erwartung: Er nennt ``vibe ask`` mit ``--option``, ``--wait`` und
        ``--runtime`` samt dem konkreten Laufzeitpfad des Auftrags, erklärt
        die Fragekarte mit Options-Buttons, den Exit-Code 3 für eine offene
        Frage und dass Rückfragen im autonomen Modus nicht möglich sind.
        """
        user_text = "Wie geht das?"
        _job, _proc, spawn = self.start(prompt=user_text)
        self.wait_state("done")
        hint = self.hint_of(spawn, user_text)

        for token in ("vibe ask", "--option", "--runtime", "--wait"):
            with self.subTest(token=token):
                self.assertIn(token, hint)
        with self.subTest("Laufzeitpfad"):
            self.assertIn(str(self.runtime), hint)
        with self.subTest("autonomer Modus"):
            self.assertRegex(hint.lower(), "autonom")
        with self.subTest("Exit-Code 3"):
            self.assertRegex(hint, r"(?i)(exit|code|status|ende).{0,20}\b3\b")
        with self.subTest("Frage als Karte"):
            self.assertRegex(hint, r"(?i)(karte|card)")

    def test_prompt_hint_lists_dashboard_routes_as_markdown_links(self):
        """Vorbedingung: Auftrag mit Ersatzprozess.

        Aktion: Den übergebenen Fähigkeitshinweis lesen.

        Erwartung: Er nennt die internen Dashboard-Routen als Markdown-Links
        der Schreibweise ``[Label](#/route)``, mindestens Start, Projekt,
        Agenten samt Detail, Teams, Modelle, Aktivität, Auswertungen und
        Einstellungen.
        """
        user_text = "Wo finde ich meine Agententeams?"
        _job, _proc, spawn = self.start(prompt=user_text)
        self.wait_state("done")
        hint = self.hint_of(spawn, user_text)

        routes = (
            "#/",
            "#/project/<name>",
            "#/agents",
            "#/agents/<name>",
            "#/teams",
            "#/models",
            "#/activity",
            "#/evaluations",
            "#/settings",
        )
        for route in routes:
            with self.subTest(route=route):
                self.assertIn(route, hint)
        with self.subTest("Markdown-Link-Schreibweise"):
            self.assertRegex(hint, r"\[[^\]]+\]\(#/[^)]+\)")

    def test_follow_up_job_reuses_the_stored_opencode_session(self):
        """Vorbedingung: Die Sitzung kennt bereits eine opencode-Session.

        Aktion: Einen weiteren Auftrag starten.

        Erwartung: Der Befehl enthält ``--session`` mit genau dieser Kennung.
        """
        vibe_chat.set_opencode_session(self.runtime, self.sid, "ses_vorher")

        _job, _proc, spawn = self.start(lines=[], code=0)

        self.wait_state("done")
        argv = spawn.calls[0]["argv"]
        self.assertIn("--session", argv)
        self.assertEqual("ses_vorher", argv[argv.index("--session") + 1])

    def test_follow_up_prompt_carries_the_hint_too(self):
        """Vorbedingung: Die Sitzung kennt bereits eine opencode-Session.

        Aktion: Einen Folgeauftrag mit gespeicherter Session starten.

        Erwartung: Der Hinweis wird erneut übergeben, zusammen mit dem
        unveränderten Folgetext am Ende des Prompts.
        """
        vibe_chat.set_opencode_session(self.runtime, self.sid, "ses_vorher")
        user_text = "Und wie geht es weiter?"
        _job, _proc, spawn = self.start(prompt=user_text)
        self.wait_state("done")

        argv = spawn.calls[0]["argv"]
        self.assertEqual("ses_vorher", argv[argv.index("--session") + 1])
        hint = self.hint_of(spawn, user_text)
        for token in ("vibe ask", "--wait", str(self.runtime), "#/settings"):
            with self.subTest(token=token):
                self.assertIn(token, hint)

    def test_hint_is_not_written_into_the_chat_session(self):
        """Vorbedingung: Der Aufrufer hat die Nutzernachricht gespeichert.

        Aktion: Auftrag mit Hinweis starten und die Sitzungsdatei lesen.

        Erwartung: Der an den Prozess gegebene Hinweis steht nicht in der
        Sitzungsdatei; dort liegt genau die unveränderte Nutzernachricht.
        """
        user_text = "Wie geht das?"
        vibe_chat.append_message(self.runtime, self.sid, "user", user_text)
        _job, _proc, spawn = self.start(prompt=user_text)
        self.wait_state("done")
        hint = self.hint_of(spawn, user_text)

        path = Path(vibe_chat.chat_dir(self.runtime)) / (self.sid + ".json")
        stored = path.read_text(encoding="utf-8")
        self.assertNotIn(hint, stored, "Der Fähigkeitshinweis wurde gespeichert")
        for token in ("vibe ask", "--option", "--wait", "#/settings"):
            with self.subTest(token=token):
                self.assertNotIn(token, stored)
        record = json.loads(stored)
        self.assertEqual([user_text], [m["text"] for m in record["messages"]])

    def test_a_second_job_for_the_same_session_is_rejected_while_running(self):
        """Vorbedingung: Ein Auftrag läuft noch (blockierender Ersatzprozess).

        Aktion: Einen zweiten Auftrag für dieselbe Sitzung starten.

        Erwartung: ``ValueError``; kein zweiter Prozess wird gestartet.
        """
        _job, _proc, spawn = self.start(block=True)

        with self.assertRaises(ValueError):
            vibe_chat.start_job(
                self.runtime, self.sid, "nochmal", popen=FakePopen(FakeProcess())
            )

        self.assertEqual(1, len(spawn.calls))
        vibe_chat.cancel_job(self.sid)

    def test_nonzero_exit_marks_the_job_as_error(self):
        """Vorbedingung: Der Ersatzprozess endet mit Code 2.

        Aktion: Auftrag starten und abwarten.

        Erwartung: Zustand ``error`` mit einer nichtleeren Meldung.
        """
        _job, _proc, _spawn = self.start(lines=[], code=2)

        view = self.wait_state("error")
        self.assertTrue(view["message"], "Der Fehlerzustand hat keine Meldung")
        self.assertEqual("job.exit", view["code"])
        self.assertIsInstance(view["params"], dict)
        self.assertIn("2", json.dumps(view["params"]),
                      "Der Exit-Code fehlt in den Parametern")

    def test_cancel_stops_a_running_job(self):
        """Vorbedingung: Ein Auftrag läuft (blockierender Ersatzprozess).

        Aktion: ``cancel_job`` aufrufen.

        Erwartung: Die Sicht meldet ``cancelled`` und der Prozess wurde
        beendet (``terminate``).
        """
        _job, proc, _spawn = self.start(block=True)
        self.assertEqual("running", vibe_chat.job_view(self.runtime, self.sid)["state"])

        view = vibe_chat.cancel_job(self.sid)

        self.assertEqual("cancelled", view["state"])
        self.assertEqual("job.cancelled", view["code"])
        self.assertIsInstance(view["params"], dict)
        self.assertTrue(proc.terminated.is_set(), "Der Prozess wurde nicht beendet")

    def test_can_cancel_is_true_only_for_a_locally_running_job(self):
        """Vorbedingung: Ein blockierender Auftrag läuft lokal.

        Aktion: Startantwort, ``job_view`` und nach dem Abbruch den terminalen
        Zustand auf ``can_cancel`` prüfen.

        Erwartung: Nur der lokal gehaltene laufende Auftrag ist abbrechbar
        (``true``); nach dem Abbruch ist ``can_cancel`` ``false``.
        """
        self.reset_job_files()
        job, _proc, _spawn = self.start(block=True)
        view = self.wait_state("running")

        self.assertIs(True, job.get("can_cancel"), job)
        self.assertIs(True, view.get("can_cancel"), view)
        vibe_chat.cancel_job(self.sid)
        cancelled = self.wait_state("cancelled")
        self.assertIs(False, cancelled.get("can_cancel"), cancelled)

    def test_persisted_running_or_terminal_job_without_local_entry_is_not_cancellable(self):
        """Vorbedingung: Die Runtime-Sperre dieses Prozesses wird gehalten;
        die Auftragsdatei meldet einen laufenden Auftrag mit lebendem Agenten,
        ohne lokalen ``JOBS``-Eintrag; danach einen terminalen Fehlerauftrag.

        Aktion: ``job_view`` abfragen.

        Erwartung: Der persistierte laufende Auftrag bleibt wegen des lebenden
        Agenten ``running``, ist aber nicht abbrechbar (``can_cancel=false``);
        ein terminaler Auftrag ist ebenfalls nicht abbrechbar.
        """
        self.reset_job_files()
        self.write_job_file(
            job_id="cj_wieder",
            state="running",
            code="",
            params={},
            message="",
            started=time.time(),
            ended=0,
            generation=4,
            owner_pid=os.getpid(),
            owner_instance=vibe_chat.OWNER_INSTANCE,
            agent_pid=os.getpid(),
        )
        view = vibe_chat.job_view(self.runtime, self.sid)

        self.assertIsNotNone(view)
        self.assertEqual("running", view["state"], view)
        self.assertIs(False, view.get("can_cancel"), view)

        self.write_job_file(
            job_id="cj_fertig",
            state="error",
            code="job.exit",
            params={"code": "2"},
            message="Der Agent endete mit Fehler (Exit 2).",
            started=time.time() - 5,
            ended=time.time() - 4,
            generation=5,
            owner_pid=os.getpid(),
            owner_instance=vibe_chat.OWNER_INSTANCE,
            agent_pid=0,
        )
        terminal = vibe_chat.job_view(self.runtime, self.sid)

        self.assertIsNotNone(terminal)
        self.assertEqual("error", terminal["state"], terminal)
        self.assertIs(False, terminal.get("can_cancel"), terminal)

    def test_cancel_with_unconfirmed_termination_stays_running_and_blocks_restart(self):
        """Vorbedingung: Ein lokaler Auftrag läuft mit einem Prozess, dessen
        Beendigung sich weder nach SIGTERM noch nach Eskalation bestätigen
        lässt.

        Aktion: ``cancel_job`` aufrufen, die Sicht und die Auftragsdatei lesen
        und sofort einen Ersatzstart versuchen.

        Erwartung: Der Auftrag bleibt ``running`` und blockiert; es wird kein
        ``job.cancelled`` persistiert, der fehlgeschlagene Stopp ist als
        ``job.stop_failed`` mit Begründung ``cancel`` und nichtleerer Meldung
        sichtbar, und der Ersatzstart wird ohne Spawn abgewiesen.
        """
        proc = UnconfirmableProcess()
        spawn = FakePopen(proc)
        job = vibe_chat.start_job(self.runtime, self.sid, "Hallo", popen=spawn)
        self.assertEqual("running", job["state"], job)

        with mock.patch.object(vibe_chat, "STOP_GRACE", 0.05):
            view = vibe_chat.cancel_job(self.sid)
        failed = self.wait_local_job_condition(
            lambda snapshot: snapshot.get("state") == "stop_failed"
            and snapshot.get("stop_reason") == "cancel",
            timeout=5,
        )

        self.assertTrue(proc.terminated.is_set(), "Der Prozess wurde nicht beendet")
        self.assert_no_process_local_flags(failed)
        self.assertEqual("stop_failed", failed["state"], failed)
        self.assertEqual("cancel", failed.get("stop_reason"), failed)
        self.assertIsNotNone(view)
        self.assertEqual("running", view["state"], view)
        self.assertNotEqual("job.cancelled", view.get("code"), view)
        self.assertEqual("job.stop_failed", view.get("code"), view)
        self.assertTrue(view["message"], "Der fehlgeschlagene Stopp hat keine Meldung")
        self.assertEqual("cancel", view.get("params", {}).get("reason"), view)
        self.assertTrue(
            proc.killed.is_set(), "Die fehlgeschlagene Beendigung wurde nicht eskaliert"
        )
        after = vibe_chat.job_view(self.runtime, self.sid)
        self.assertIsNotNone(after)
        self.assertEqual("running", after["state"], after)
        self.assertEqual("job.stop_failed", after.get("code"), after)
        self.assertTrue(after["message"], "Der fehlgeschlagene Stopp hat keine Meldung")
        self.assertEqual("cancel", after.get("params", {}).get("reason"), after)
        data = json.loads(self.job_file().read_text(encoding="utf-8"))
        self.assertEqual("running", data.get("state"), data)
        self.assertNotEqual("job.cancelled", data.get("code"), data)
        self.assertEqual("job.stop_failed", data.get("code"), data)
        self.assertEqual("cancel", data.get("stop_reason"), data)
        self.assertTrue(data.get("message"), data)
        self.assertEqual("cancel", data.get("params", {}).get("reason"), data)

        retry_spawn = FakePopen(FakeProcess())
        with self.assertRaises(ValueError):
            vibe_chat.start_job(
                self.runtime, self.sid, "Hallo", popen=retry_spawn
            )
        self.assertEqual(
            [],
            retry_spawn.calls,
            "Trotz unbestätigtem Abbruch wurde ein Ersatz gestartet",
        )

    def test_timeout_marks_the_job_as_error_and_stops_the_process(self):
        """Vorbedingung: ``JOB_TIMEOUT`` ist kurz, der Ersatzprozess blockiert.

        Aktion: Auftrag starten und das Zeitlimit abwarten.

        Erwartung: Zustand ``error`` und der Prozess wurde beendet; kein Auftrag
        bleibt hängen.
        """
        with mock.patch.object(vibe_chat, "JOB_TIMEOUT", 0.2):
            _job, proc, _spawn = self.start(block=True)

        view = self.wait_state("error")
        self.assertEqual("job.timeout", view["code"])
        self.assertIsInstance(view["params"], dict)
        self.assertIn("0.2", json.dumps(view["params"]),
                      "Die Zeitgrenze fehlt in den Parametern")
        self.assertTrue(proc.terminated.is_set(), "Der Prozess wurde nicht beendet")
        self.assertTrue(view["message"], "Der Zeitfehler hat keine Meldung")

    def test_timeout_with_unconfirmed_termination_stays_running_and_blocks_restart(self):
        """Vorbedingung: Ein lokaler Auftrag läuft mit einem Prozess, dessen
        Beendigung sich weder nach SIGTERM noch nach Eskalation bestätigen
        lässt; das Zeitlimit ist kurz.

        Aktion: Das Zeitlimit abwarten, die Sicht und die Auftragsdatei lesen
        und einen Ersatzstart versuchen.

        Erwartung: Der Auftrag bleibt ``running`` und blockiert; es wird kein
        terminales ``job.timeout`` gesetzt, der fehlgeschlagene Stopp ist als
        ``job.stop_failed`` mit Begründung ``timeout`` und nichtleerer Meldung
        sichtbar, und der Ersatzstart wird ohne Spawn abgewiesen.
        """
        proc = BlockingUnconfirmableProcess()
        self.addCleanup(proc.gate.set)
        spawn = FakePopen(proc)
        with mock.patch.object(vibe_chat, "STOP_GRACE", 0.05):
            job = vibe_chat.start_job(
                self.runtime, self.sid, "Hallo", popen=spawn, timeout=0.15
            )
            self.assertEqual("running", job["state"], job)
            view = self.wait_job_condition(
                lambda snapshot: snapshot["state"] == "running"
                and snapshot.get("code") == "job.stop_failed"
            )
            failed = self.wait_local_job_condition(
                lambda snapshot: snapshot.get("state") == "stop_failed"
                and snapshot.get("stop_reason") == "timeout",
                timeout=5,
            )

        self.assertTrue(proc.terminated.is_set(), "Der Prozess wurde nicht beendet")
        self.assertTrue(
            proc.killed.is_set(), "Die fehlgeschlagene Beendigung wurde nicht eskaliert"
        )
        self.assert_no_process_local_flags(failed)
        self.assertEqual("stop_failed", failed["state"], failed)
        self.assertEqual("timeout", failed.get("stop_reason"), failed)
        self.assertEqual("running", view["state"], view)
        self.assertNotEqual("job.timeout", view.get("code"), view)
        self.assertEqual("job.stop_failed", view.get("code"), view)
        self.assertTrue(view["message"], "Der fehlgeschlagene Stopp hat keine Meldung")
        self.assertEqual("timeout", view.get("params", {}).get("reason"), view)

        data = self.wait_job_file_condition(
            lambda snapshot: snapshot.get("state") == "running"
            and snapshot.get("code") == "job.stop_failed"
            and snapshot.get("stop_reason") == "timeout"
        )
        self.assertEqual("running", data.get("state"), data)
        self.assertNotEqual("job.timeout", data.get("code"), data)
        self.assertEqual("job.stop_failed", data.get("code"), data)
        self.assertEqual("timeout", data.get("stop_reason"), data)
        self.assertTrue(data.get("message"), data)
        self.assertEqual("timeout", data.get("params", {}).get("reason"), data)

        retry_spawn = FakePopen(FakeProcess())
        with self.assertRaises(ValueError):
            vibe_chat.start_job(
                self.runtime, self.sid, "Hallo", popen=retry_spawn
            )
        self.assertEqual(
            [],
            retry_spawn.calls,
            "Trotz unbestätigtem Timeout-Stopp wurde ein Ersatz gestartet",
        )

    def test_timeout_stop_failed_finalizes_as_timeout_after_delayed_leader_exit(self):
        """Vorbedingung: Ein Auftrag läuft mit kurzem Zeitlimit und einem
        Ersatz-Führer, der SIGTERM und SIGKILL überlebt, so dass beide
        Gnadenzeiten ablaufen.

        Aktion: Das blockierende ``job.stop_failed`` abwarten, dann das Ende
        des Führers melden.

        Erwartung: Zunächst bleibt der Auftrag intern ``stop_failed`` mit
        Grund ``timeout`` (öffentlich und persistiert ``running`` mit
        ``job.stop_failed``); nach dem Führerende schließt derselbe
        Lebenszyklus-Thread als ``error``/``job.timeout`` mit der Zeitgrenze in
        den Parametern ab, ohne erneut zu signalisieren.
        """
        proc = ControlledLeader(exit_on_terminate=False, exit_on_kill=False)
        self.procs.append(proc)
        with mock.patch.object(vibe_chat, "STOP_GRACE", 0.05):
            job = vibe_chat.start_job(
                self.runtime,
                self.sid,
                "Hallo",
                popen=FakePopen(proc),
                timeout=0.15,
            )
            self.assertEqual("running", job["state"], job)
            failed = self.wait_local_job_condition(
                lambda snapshot: snapshot.get("state") == "stop_failed"
                and snapshot.get("stop_reason") == "timeout"
                and snapshot.get("code") == "job.stop_failed"
                and snapshot["params"].get("reason") == "timeout",
                timeout=5,
            )
        self.assertEqual(["terminate", "kill"], proc.signals, proc.signals)
        self.assertIsNone(proc.poll(), "Der Führer galt vor seinem Ende als beendet")
        self.assert_no_process_local_flags(failed)
        self.assertEqual("stop_failed", failed["state"], failed)
        self.assertEqual("job.stop_failed", failed.get("code"), failed)
        self.assertEqual("timeout", failed["params"].get("reason"), failed)
        running_view = vibe_chat.job_view(self.runtime, self.sid)
        self.assertEqual("running", running_view["state"], running_view)
        self.assertEqual("job.stop_failed", running_view.get("code"), running_view)

        proc.finish(0)
        final = self.wait_job("error", "job.timeout", timeout=5)
        self.assertEqual("error", final["state"], final)
        self.assertEqual("job.timeout", final["code"], final)
        self.assertAlmostEqual(
            0.15, float(final["params"].get("seconds")), places=3
        )
        self.assertEqual(
            ["terminate", "kill"],
            proc.signals,
            "Der spätere Führerabschluss signalisierte erneut",
        )
        terminal = self.wait_local_job_condition(
            lambda snapshot: snapshot.get("state") == "error", timeout=5
        )
        self.assert_no_process_local_flags(terminal)
        self.assertEqual("", terminal.get("stop_reason"), terminal)
        data = self.wait_persisted("error", "job.timeout")
        self.assertEqual("", data.get("stop_reason"), data)

    def test_cancel_stop_failed_finalizes_as_cancelled_after_delayed_leader_exit(self):
        """Vorbedingung: Ein Auftrag läuft mit einem Ersatz-Führer, der SIGTERM
        und SIGKILL überlebt, so dass beide Gnadenzeiten ablaufen.

        Aktion: ``cancel_job`` aufrufen, das blockierende ``job.stop_failed``
        prüfen und dann das Führerende melden.

        Erwartung: Zuerst bleibt der Auftrag intern ``stop_failed`` mit Grund
        ``cancel`` (öffentlich und persistiert ``running`` mit
        ``job.stop_failed``); nach dem Führerende wird er als
        ``cancelled``/``job.cancelled`` abgeschlossen.
        """
        proc = ControlledLeader(exit_on_terminate=False, exit_on_kill=False)
        self.procs.append(proc)
        with mock.patch.object(vibe_chat, "STOP_GRACE", 0.05):
            job = vibe_chat.start_job(
                self.runtime, self.sid, "Hallo", popen=FakePopen(proc)
            )
            self.assertEqual("running", job["state"], job)
            view = vibe_chat.cancel_job(self.sid)
            finished = self.wait_local_job_condition(
                lambda snapshot: snapshot.get("state") == "stop_failed"
                and snapshot.get("stop_reason") == "cancel"
                and snapshot.get("code") == "job.stop_failed"
                and snapshot["params"].get("reason") == "cancel",
                timeout=5,
            )
        self.assertEqual(["terminate", "kill"], proc.signals, proc.signals)
        self.assertIsNone(proc.poll(), "Der Führer galt vor seinem Ende als beendet")
        self.assertEqual("running", view["state"], view)
        self.assertNotEqual("job.cancelled", view.get("code"), view)
        self.assertEqual("job.stop_failed", view.get("code"), view)
        self.assertEqual("cancel", view.get("params", {}).get("reason"), view)
        self.assert_no_process_local_flags(finished)
        self.assertEqual("stop_failed", finished.get("state"), finished)
        self.assertEqual("cancel", finished.get("stop_reason"), finished)
        self.assertEqual("job.stop_failed", finished.get("code"), finished)

        proc.finish(0)
        final = self.wait_job("cancelled", "job.cancelled", timeout=5)
        self.assertEqual("cancelled", final["state"], final)
        self.assertEqual("job.cancelled", final["code"], final)
        self.assertEqual(
            ["terminate", "kill"],
            proc.signals,
            "Der spätere Führerabschluss signalisierte erneut",
        )
        terminal = self.wait_local_job_condition(
            lambda snapshot: snapshot.get("state") == "cancelled", timeout=5
        )
        self.assert_no_process_local_flags(terminal)
        self.assertEqual("", terminal.get("stop_reason"), terminal)
        data = self.wait_persisted("cancelled", "job.cancelled")
        self.assertEqual("", data.get("stop_reason"), data)

    def test_cancel_takes_over_failed_timeout_stop_and_changes_reason_to_cancel(self):
        """Vorbedingung: Ein Timeout-Stopp scheiterte unbestätigt; der Auftrag
        blockiert intern ``stop_failed`` mit Grund ``timeout`` und der Führer
        lebt noch.

        Aktion: ``cancel_job`` in einem Hintergrund-Thread aufrufen, bis der
        übernommene Stopp sichtbar ``stopping`` mit Grund ``cancel`` ist, und
        danach das Führerende melden.

        Erwartung: Der Abbruch übernimmt den inaktiven fehlgeschlagenen Stopp,
        signalisiert erneut und ändert den Grund auf ``cancel`` (vor dem Signal
        persistiert); nach bestätigtem Ende endet der Auftrag als
        ``cancelled``/``job.cancelled``.
        """
        proc = ControlledLeader(exit_on_terminate=False, exit_on_kill=False)
        self.procs.append(proc)
        with mock.patch.object(vibe_chat, "STOP_GRACE", 0.05):
            job = vibe_chat.start_job(
                self.runtime,
                self.sid,
                "Hallo",
                popen=FakePopen(proc),
                timeout=0.15,
            )
            self.assertEqual("running", job["state"], job)
            failed = self.wait_local_job_condition(
                lambda snapshot: snapshot.get("state") == "stop_failed"
                and snapshot.get("stop_reason") == "timeout",
                timeout=5,
            )
        self.assert_no_process_local_flags(failed)
        self.assertEqual("stop_failed", failed["state"], failed)
        self.assertEqual(["terminate", "kill"], proc.signals, proc.signals)

        results = {}
        with mock.patch.object(vibe_chat, "STOP_GRACE", 2.0):
            worker = threading.Thread(
                target=lambda: results.setdefault("view", vibe_chat.cancel_job(self.sid)),
                daemon=True,
            )
            worker.start()
            stopping = self.wait_local_job_condition(
                lambda snapshot: snapshot.get("state") == "stopping"
                and snapshot.get("stop_reason") == "cancel",
                timeout=5,
            )
            self.assert_no_process_local_flags(stopping)
            self.assertEqual("stopping", stopping["state"], stopping)
            self.assertEqual("cancel", stopping["stop_reason"], stopping)
            deadline = time.monotonic() + 5
            while time.monotonic() < deadline and len(proc.signals) < 3:
                time.sleep(0.01)
            self.assertEqual(
                ["terminate", "kill", "terminate"], proc.signals, proc.signals
            )
            persisted = self.wait_job_file_condition(
                lambda snapshot: snapshot.get("state") == "running"
                and snapshot.get("stop_reason") == "cancel"
            )
            proc.finish(0)
            worker.join(5)
        self.assertFalse(worker.is_alive(), "cancel_job kehrte nicht zurück")
        view = results.get("view")
        self.assertIsNotNone(view)
        self.assertEqual("cancelled", view["state"], view)
        self.assertEqual("job.cancelled", view["code"], view)
        self.assertEqual("cancel", persisted.get("stop_reason"), persisted)
        final = vibe_chat.job_view(self.runtime, self.sid)
        self.assertIsNotNone(final)
        self.assertEqual("cancelled", final["state"], final)
        self.assertEqual("job.cancelled", final["code"], final)
        data = self.wait_persisted("cancelled", "job.cancelled")
        self.assertEqual("", data.get("stop_reason"), data)

    def test_cancel_takeover_ignores_old_stop_completion_notification(self):
        """Vorbedingung: Ein Timeout-Stopp scheitert unbestätigt und der
        Lebenszyklus-Thread wird nach dem Setzen von ``stop_failed``, aber vor
        seiner Abschlussbenachrichtigung angehalten. Ein neuer ``cancel_job``
        übernimmt den inaktiven Stopp, und der neue Stoppversuch wird
        angehalten, bevor sein Ergebnis feststeht.

        Aktion: Den alten Versuch freigeben, bis der neue Versuch läuft, und
        prüfen, ob ``cancel_job`` vorzeitig durch die alte Benachrichtigung
        geweckt wird; danach den neuen Stopp bestätigen.

        Erwartung: Die Benachrichtigung des alten Versuchs weckt den neuen
        Cancel-Lauf nicht; ``cancel_job`` kehrt erst mit dem Ergebnis des neuen
        Versuchs als ``cancelled``/``job.cancelled`` zurück.
        """
        proc = ControlledLeader(exit_on_terminate=False, exit_on_kill=False)
        self.procs.append(proc)
        old_marked = threading.Event()
        release_old = threading.Event()
        new_started = threading.Event()
        release_new = threading.Event()
        calls = {"count": 0}
        real_mark_failed = vibe_chat._mark_stop_failed

        def gated_mark_failed(job, reason, persist=True):
            result = real_mark_failed(job, reason, persist=persist)
            old_marked.set()
            release_old.wait(5)
            return result

        def gated_stop_confirmed(_proc, grace=None, pgid=0, job=None):
            calls["count"] += 1
            if calls["count"] == 1:
                return False
            new_started.set()
            release_new.wait(5)
            return True

        worker_holder = {"thread": None}

        def cleanup():
            release_old.set()
            release_new.set()
            worker = worker_holder.get("thread")
            if worker is not None:
                worker.join(2)

        self.addCleanup(cleanup)
        with mock.patch.object(
            vibe_chat, "_stop_confirmed", side_effect=gated_stop_confirmed
        ), mock.patch.object(
            vibe_chat, "_mark_stop_failed", side_effect=gated_mark_failed
        ):
            job = vibe_chat.start_job(
                self.runtime,
                self.sid,
                "Hallo",
                popen=FakePopen(proc),
                timeout=0.05,
            )
            self.assertEqual("running", job["state"], job)
            self.assertTrue(
                old_marked.wait(2),
                "Der alte Stoppversuch erreichte seinen stop_failed-Zustand nicht",
            )
            failed = self.wait_local_job_condition(
                lambda snapshot: snapshot.get("state") == "stop_failed"
                and snapshot.get("stop_reason") == "timeout",
                timeout=2,
            )
            self.assertEqual("timeout", failed.get("stop_reason"), failed)
            result = {}
            finished = threading.Event()

            def run_cancel():
                try:
                    result["view"] = vibe_chat.cancel_job(self.sid)
                except BaseException as error:  # noqa: BLE001 - im Test sichtbar
                    result["error"] = error
                finally:
                    finished.set()

            worker = threading.Thread(target=run_cancel, daemon=True)
            worker_holder["thread"] = worker
            worker.start()
            stopping = self.wait_local_job_condition(
                lambda snapshot: snapshot.get("state") == "stopping"
                and snapshot.get("stop_reason") == "cancel",
                timeout=2,
            )
            self.assertEqual("cancel", stopping.get("stop_reason"), stopping)
            release_old.set()
            self.assertTrue(
                new_started.wait(2),
                "Der neue Stoppversuch wurde nach der Übernahme nicht gestartet",
            )
            self.assertFalse(
                finished.wait(0.2),
                "cancel_job kehrte durch die alte Stopp-Benachrichtigung zurück, "
                "bevor das Ergebnis des neuen Versuchs sichtbar war",
            )
            release_new.set()
            self.assertTrue(
                finished.wait(2),
                "cancel_job kehrte nach bestätigtem neuem Stopp nicht zurück",
            )
            worker.join(2)
            self.assertFalse(worker.is_alive(), "cancel_job kehrte nicht zurück")
            self.assertNotIn("error", result, result)
            view = result.get("view")
            self.assertIsNotNone(view, result)
            self.assertEqual("cancelled", view["state"], view)
            self.assertEqual("job.cancelled", view["code"], view)

    def test_failed_cancel_retry_keeps_previous_stop_reason_after_persistence_failure(self):
        """Vorbedingung: Ein Timeout-Stopp scheiterte bereits signalisiert und
        der Auftrag blockiert mit ``stop_failed``/``stop_reason="timeout"``.
        Während eines erneuten Abbruchs scheitern die Schreibvorgänge der
        Auftragsdatei.

        Aktion: ``cancel_job`` aufrufen.

        Erwartung: Der fehlgeschlagene Retry setzt ``stop_reason`` auf den
        früheren Wert ``timeout`` zurück und bleibt blockierend
        ``stop_failed`` mit Grund ``timeout``; es wird nicht still auf leer
        oder auf ``cancel`` umgestellt. Ein späteres bestätigtes Führerende
        schließt gemäß dem früheren signalisierten Grund als
        ``error``/``job.timeout`` ab (T17).
        """
        proc = ControlledLeader(exit_on_terminate=False, exit_on_kill=False)
        self.procs.append(proc)
        with mock.patch.object(vibe_chat, "STOP_GRACE", 0.05):
            job = vibe_chat.start_job(
                self.runtime,
                self.sid,
                "Hallo",
                popen=FakePopen(proc),
                timeout=0.15,
            )
            self.assertEqual("running", job["state"], job)
            failed = self.wait_local_job_condition(
                lambda snapshot: snapshot.get("state") == "stop_failed"
                and snapshot.get("stop_reason") == "timeout",
                timeout=2,
            )
            self.assertEqual("timeout", failed.get("stop_reason"), failed)
            with self.fail_job_file_writes():
                view = vibe_chat.cancel_job(self.sid)
            retried = self.wait_local_job_condition(
                lambda snapshot: snapshot.get("state") == "stop_failed",
                timeout=2,
            )
        self.assertEqual("timeout", retried.get("stop_reason"), retried)
        self.assertEqual("job.stop_failed", retried.get("code"), retried)
        self.assertEqual("timeout", retried["params"].get("reason"), retried)
        self.assertEqual("running", view["state"], view)
        self.assertEqual("job.stop_failed", view.get("code"), view)
        self.assertEqual("timeout", view.get("params", {}).get("reason"), view)

        proc.finish(0)
        final = self.wait_job("error", "job.timeout", timeout=2)
        self.assertEqual("error", final["state"], final)
        self.assertEqual("job.timeout", final["code"], final)
        terminal = self.wait_local_job_condition(
            lambda snapshot: snapshot.get("state") == "error", timeout=2
        )
        self.assertEqual("", terminal.get("stop_reason"), terminal)
        data = self.wait_persisted("error", "job.timeout")
        self.assertEqual("", data.get("stop_reason"), data)

    def test_stop_persistence_failure_before_signal_does_not_signal_or_unblock(self):
        """Vorbedingung: Ein Auftrag läuft mit einem Ersatz-Führer; während
        des Abbruchs scheitern die Schreibvorgänge der Auftragsdatei.

        Aktion: ``cancel_job`` und einen Ersatzstart versuchen, dann die
        Schreibvorgänge wieder zulassen und den Führer aufräumen.

        Erwartung: Der Führer erhält weder SIGTERM noch SIGKILL; der Auftrag
        bleibt intern ``stop_failed`` und öffentlich/persistiert blockierend
        ``running``/``job.stop_failed`` mit Grund ``cancel`` im Code/Param und
        lehnt einen Ersatzstart ohne Spawn ab. Weil der Stopp vor jedem Signal
        an der Persistenz scheiterte, bleibt ``stop_reason`` lokal und
        persistiert leer (früherer Wert), sodass ein späteres Führerende nicht
        automatisch abschließt.
        """
        proc = ControlledLeader()
        self.procs.append(proc)
        job = vibe_chat.start_job(
            self.runtime, self.sid, "Hallo", popen=FakePopen(proc)
        )
        self.assertEqual("running", job["state"], job)

        with self.fail_job_file_writes():
            view = vibe_chat.cancel_job(self.sid)
            failed = self.wait_local_job_condition(
                lambda snapshot: snapshot.get("state") == "stop_failed",
                timeout=5,
            )
            self.assert_no_process_local_flags(failed)
            self.assertEqual("stop_failed", failed["state"], failed)
            self.assertEqual(
                "",
                failed.get("stop_reason"),
                "Persistenzfehlgeschlagener Stopp vor jedem Signal muss seinen "
                "früheren leeren stop_reason behalten: " + repr(failed),
            )
            self.assertEqual(
                [], proc.signals, "Trotz Persistenzfehler wurde der Führer signalisiert"
            )
            self.assertFalse(proc.terminated.is_set(), proc.signals)
            self.assertFalse(proc.killed.is_set(), proc.signals)
            self.assertEqual("running", view["state"], view)
            self.assertNotEqual("job.cancelled", view.get("code"), view)
            self.assertEqual("job.stop_failed", view.get("code"), view)
            self.assertEqual("cancel", view.get("params", {}).get("reason"), view)
            self.assertTrue(view["message"], "Der fehlgeschlagene Stopp hat keine Meldung")
            after = vibe_chat.job_view(self.runtime, self.sid)
            self.assertIsNotNone(after)
            self.assertEqual("running", after["state"], after)
            self.assertEqual("job.stop_failed", after.get("code"), after)
            self.assertEqual("cancel", after.get("params", {}).get("reason"), after)

            retry_spawn = FakePopen(FakeProcess())
            with self.assertRaises(ValueError):
                vibe_chat.start_job(
                    self.runtime, self.sid, "Hallo", popen=retry_spawn
                )
            self.assertEqual(
                [],
                retry_spawn.calls,
                "Trotz gescheiterter Stopp-Persistenz wurde ein Ersatz gestartet",
            )

        data = json.loads(self.job_file().read_text(encoding="utf-8"))
        self.assertEqual("running", data.get("state"), data)
        self.assertNotEqual("job.cancelled", data.get("code"), data)
        self.assertEqual(
            "",
            data.get("stop_reason"),
            "Persistierter stop_reason darf nach gescheiterter Stopp-Persistenz "
            "nicht gesetzt sein: " + repr(data),
        )
        proc.finish(0)
        time.sleep(0.05)
        remaining = vibe_chat.job_view(self.runtime, self.sid)
        self.assertEqual("running", remaining["state"], remaining)
        self.assertEqual("job.stop_failed", remaining.get("code"), remaining)
        with vibe_chat.JOBS_LOCK:
            local = dict(vibe_chat.JOBS[self.sid])
        self.assertEqual("stop_failed", local.get("state"), local)
        self.assertEqual("", local.get("stop_reason"), local)

    def test_persistence_failed_stop_stays_blocking_while_signaled_failed_stop_finalizes_after_leader_exit(self):
        """Vorbedingung/Vergleich: Zwei ``stop_failed``-Fälle, deren Führer
        später endet: (A) ein Stopp, der vor jedem Signal an der Persistenz
        scheiterte (``stop_reason`` bleibt leer), und (B) ein persistierter,
        signalisierter, aber unbestätigter Stopp (``stop_reason`` bleibt
        gesetzt).

        Aktion: Beide Führer nach dem blockierenden Zustand beenden.

        Erwartung: Nur der signalisierte Fall (B) darf beim späteren
        Führerende gemäß dem festgehaltenen Grund als
        ``cancelled``/``job.cancelled`` abschließen. Fall (A) bleibt
        blockierend ``stop_failed`` mit leerem ``stop_reason``.
        """
        proc_a = ControlledLeader(exit_on_terminate=False, exit_on_kill=False)
        self.procs.append(proc_a)
        with mock.patch.object(vibe_chat, "STOP_GRACE", 0.05):
            job_a = vibe_chat.start_job(
                self.runtime, self.sid, "Hallo", popen=FakePopen(proc_a)
            )
            self.assertEqual("running", job_a["state"], job_a)
            with self.fail_job_file_writes():
                view_a = vibe_chat.cancel_job(self.sid)
                self.assertEqual("job.stop_failed", view_a.get("code"), view_a)
                failed_a = self.wait_local_job_condition(
                    lambda snapshot: snapshot.get("state") == "stop_failed",
                    timeout=2,
                )
            self.assertEqual(
                "",
                failed_a.get("stop_reason"),
                "Stopp ohne Signal muss seinen früheren leeren stop_reason "
                "behalten: " + repr(failed_a),
            )
        proc_a.finish(0)
        deadline = time.monotonic() + 0.2
        while time.monotonic() < deadline:
            view_a = vibe_chat.job_view(self.runtime, self.sid)
            self.assertIsNotNone(view_a)
            self.assertEqual("running", view_a["state"], view_a)
            self.assertEqual("job.stop_failed", view_a.get("code"), view_a)
            time.sleep(0.01)
        with vibe_chat.JOBS_LOCK:
            local_a = dict(vibe_chat.JOBS[self.sid])
        self.assertEqual("stop_failed", local_a.get("state"), local_a)
        self.assertEqual("", local_a.get("stop_reason"), local_a)

        self.sid = vibe_chat.new_session(self.runtime, title="Signalisiert")["id"]
        proc_b = ControlledLeader(exit_on_terminate=False, exit_on_kill=False)
        self.procs.append(proc_b)
        with mock.patch.object(vibe_chat, "STOP_GRACE", 0.05):
            job_b = vibe_chat.start_job(
                self.runtime, self.sid, "Hallo", popen=FakePopen(proc_b)
            )
            self.assertEqual("running", job_b["state"], job_b)
            view_b = vibe_chat.cancel_job(self.sid)
            self.assertEqual("job.stop_failed", view_b.get("code"), view_b)
            failed_b = self.wait_local_job_condition(
                lambda snapshot: snapshot.get("state") == "stop_failed"
                and snapshot.get("stop_reason") == "cancel",
                timeout=2,
            )
            self.assertEqual("cancel", failed_b.get("stop_reason"), failed_b)
            self.assertEqual(["terminate", "kill"], proc_b.signals, proc_b.signals)
        proc_b.finish(0)
        final = self.wait_job("cancelled", "job.cancelled", timeout=2)
        self.assertEqual("cancelled", final["state"], final)
        self.assertEqual("job.cancelled", final["code"], final)
        data = self.wait_persisted("cancelled", "job.cancelled")
        self.assertEqual("", data.get("stop_reason"), data)

    @unittest.skipUnless(
        os.name == "posix",
        "Signalbehandlung und Eskalation brauchen POSIX",
    )
    def test_timeout_discards_late_text_session_and_progress_after_stop_request(self):
        """Vorbedingung: Ein realer Prozess ignoriert SIGTERM im Handler und
        gibt dabei späte JSON-Ereignisse für Text, Session und Werkzeug aus
        (er bleibt am Leben); das Zeitlimit ist kurz und die Stopp-Gnadenzeit
        lang genug für die Zeilen.

        Aktion: Auftrag starten, das Timeout-Ende abwarten und danach
        Sitzungsverlauf, Sicht und Auftragsdatei prüfen.

        Erwartung: Der Auftrag endet als ``error``/``job.timeout``; die späten
        Text-, Session- und Fortschrittsereignisse nach der Stopp-Anforderung
        werden verworfen und landen weder im Verlauf noch in Sicht/Datei; der
        Prozess ist tot.
        """
        late_text = "SPAET-SIGTERM-GH-474"
        late_session = "ses_late"
        late_tool = "spaetes-werkzeug"
        script = (
            "import json, pathlib, signal, sys, time\n"
            "ready = pathlib.Path(sys.argv[1])\n"
            "late = " + repr(late_text) + "\n"
            "def handler(signum, frame):\n"
            "    print(json.dumps({'type': 'session', 'sessionID': "
            + repr(late_session)
            + "}), flush=True)\n"
            "    print(json.dumps({'type': 'text', 'part': {'text': late}, "
            "'sessionID': " + repr(late_session) + "}), flush=True)\n"
            "    print(json.dumps({'type': 'tool_use', 'part': {'tool': "
            + repr(late_tool)
            + "}, 'sessionID': " + repr(late_session) + "}), flush=True)\n"
            "signal.signal(signal.SIGTERM, handler)\n"
            "ready.write_text('ready')\n"
            "while True:\n"
            "    time.sleep(1)\n"
        )
        spawn, calls, spawned = self.real_script_spawn(script)
        with mock.patch.object(vibe_chat, "STOP_GRACE", 0.4):
            job = vibe_chat.start_job(
                self.runtime, self.sid, "Hallo", popen=spawn, timeout=0.4
            )
            self.assertEqual("running", job["state"], job)
            self.assertEqual(1, len(calls))
            view = self.wait_job("error", "job.timeout", timeout=5)

        self.assertEqual("error", view["state"], view)
        self.assertEqual("job.timeout", view["code"], view)
        time.sleep(0.1)
        record = vibe_chat.load_session(self.runtime, self.sid)
        stored = json.dumps(record, ensure_ascii=False)
        self.assertNotIn(
            late_text,
            stored,
            "Später Text des SIGTERM-trotzenden Prozesses wurde gespeichert",
        )
        self.assertEqual(
            "",
            record.get("opencode_session"),
            "Späte Session-Kennung wurde in der Sitzung gespeichert",
        )
        after = vibe_chat.job_view(self.runtime, self.sid)
        self.assertEqual("", after.get("session"), after)
        self.assertIsNone(after.get("progress"), after)
        data = self.wait_persisted("error", "job.timeout")
        self.assertEqual("", data.get("session"), data)
        self.assertIsNone(data.get("progress"), data)
        file_text = self.job_file().read_text(encoding="utf-8")
        self.assertNotIn(late_tool, json.dumps(after, ensure_ascii=False))
        self.assertNotIn(late_tool, file_text)
        self.assertIsNotNone(
            spawned[0].poll(),
            "Der SIGTERM-trotzende Prozess lief nach dem Timeout weiter",
        )

    def test_running_job_has_single_logical_state_and_no_process_flags(self):
        """Vorbedingung: Ein Auftrag läuft mit einem Ersatz-Führer und endet
        natürlich mit Exit-Code 0.

        Aktion: Den lokalen Auftrag während des Laufs und nach dem natürlichen
        Ende unter ``JOBS_LOCK`` schnappschussen.

        Erwartung: ``state`` ist die einzige Zustandsvariable (``running``,
        danach ``done``) neben ``stop_reason``; die entfernten prozesslokalen
        Statusfelder existieren nicht, und ``stop_reason`` ist auf beiden
        Stufen leer.
        """
        proc = ControlledLeader()
        self.procs.append(proc)
        job = vibe_chat.start_job(
            self.runtime, self.sid, "Hallo", popen=FakePopen(proc)
        )
        self.assertEqual("running", job["state"], job)
        running = self.wait_local_job_condition(
            lambda snapshot: snapshot.get("state") == "running", timeout=5
        )
        self.assert_no_process_local_flags(running)
        self.assertEqual("running", running["state"], running)
        self.assertEqual("", running.get("stop_reason"), running)

        proc.finish(0)
        view = self.wait_job("done", "", timeout=5)
        self.assertEqual("done", view["state"], view)
        done = self.wait_local_job_condition(
            lambda snapshot: snapshot.get("state") == "done", timeout=5
        )
        self.assert_no_process_local_flags(done)
        self.assertEqual("done", done["state"], done)
        self.assertEqual("", done.get("stop_reason"), done)
        data = self.wait_persisted("done", "")
        self.assertEqual("", data.get("stop_reason"), data)

    def test_cancel_records_stopping_state_and_persists_reason_before_signal(self):
        """Vorbedingung: Ein Auftrag läuft mit einem Ersatz-Führer, dessen
        ``terminate`` den Zustand im Moment des Signals festhält.

        Aktion: ``cancel_job`` im Hintergrund starten und prüfen, was lokal
        und persistiert bereits vor dem Führersignal gilt; danach das
        Führerende melden.

        Erwartung: Im Signalzeitpunkt ist der lokale Zustand ``stopping`` mit
        ``stop_reason="cancel"`` und ohne prozesslokale Statusfelder; die Datei
        projiziert ``state="running"`` mit ``stop_reason="cancel"``. Die
        öffentliche Sicht bleibt während des Stopps ``running``; nach dem
        Führerende endet der Auftrag ``cancelled``/``job.cancelled`` mit
        geleertem ``stop_reason``.
        """
        proc = ControlledLeader(exit_on_terminate=False, exit_on_kill=False)
        self.procs.append(proc)
        observed = {}
        real_terminate = proc.terminate

        def inspect_then_terminate():
            with vibe_chat.JOBS_LOCK:
                local = vibe_chat.JOBS.get(str(self.sid))
                observed["local"] = dict(local) if isinstance(local, dict) else None
            try:
                observed["persisted"] = json.loads(
                    self.job_file().read_text(encoding="utf-8")
                )
            except (OSError, ValueError) as error:
                observed["error"] = error
            real_terminate()

        proc.terminate = inspect_then_terminate
        results = {}
        with mock.patch.object(vibe_chat, "STOP_GRACE", 2.0):
            job = vibe_chat.start_job(
                self.runtime, self.sid, "Hallo", popen=FakePopen(proc)
            )
            self.assertEqual("running", job["state"], job)
            worker = threading.Thread(
                target=lambda: results.setdefault("view", vibe_chat.cancel_job(self.sid)),
                daemon=True,
            )
            worker.start()
            self.assertTrue(
                proc.terminated.wait(5), "Der Führer erhielt kein SIGTERM"
            )
            stopping = self.wait_local_job_condition(
                lambda snapshot: snapshot.get("state") == "stopping"
                and snapshot.get("stop_reason") == "cancel",
                timeout=5,
            )
            self.assert_no_process_local_flags(stopping)
            self.assertEqual("stopping", stopping["state"], stopping)
            self.assertEqual("cancel", stopping["stop_reason"], stopping)
            public = vibe_chat.job_view(self.runtime, self.sid)
            self.assertIsNotNone(public)
            self.assertEqual("running", public["state"], public)
            self.assertNotEqual("cancelled", public.get("code"), public)
            self.assertNotIn("error", observed, observed)
            local_at_signal = observed.get("local")
            self.assertIsNotNone(local_at_signal, observed)
            self.assert_no_process_local_flags(local_at_signal)
            self.assertEqual("stopping", local_at_signal.get("state"), local_at_signal)
            self.assertEqual("cancel", local_at_signal.get("stop_reason"), local_at_signal)
            persisted_at_signal = observed.get("persisted")
            self.assertIsNotNone(persisted_at_signal, observed)
            self.assertEqual(
                "running", persisted_at_signal.get("state"), persisted_at_signal
            )
            self.assertEqual(
                "cancel", persisted_at_signal.get("stop_reason"), persisted_at_signal
            )
            proc.finish(0)
            worker.join(5)
        self.assertFalse(worker.is_alive(), "cancel_job kehrte nicht zurück")
        view = results.get("view")
        self.assertIsNotNone(view)
        self.assertEqual("cancelled", view["state"], view)
        self.assertEqual("job.cancelled", view["code"], view)
        terminal = self.wait_local_job_condition(
            lambda snapshot: snapshot.get("state") == "cancelled", timeout=5
        )
        self.assert_no_process_local_flags(terminal)
        self.assertEqual("", terminal.get("stop_reason"), terminal)
        data = self.wait_persisted("cancelled", "job.cancelled")
        self.assertEqual("", data.get("stop_reason"), data)

    def test_timeout_records_stopping_state_and_persists_reason_before_signal(self):
        """Vorbedingung: Ein Auftrag läuft mit kurzem Zeitlimit und einem
        Ersatz-Führer, dessen ``terminate`` den Zustand im Signalzeitpunkt
        festhält.

        Aktion: Das Zeitlimit abwarten und danach das Führerende melden.

        Erwartung: Im Signalzeitpunkt ist der lokale Zustand ``stopping`` mit
        ``stop_reason="timeout"`` und ohne prozesslokale Statusfelder; die Datei
        projiziert ``state="running"`` mit ``stop_reason="timeout"``. Die
        öffentliche Sicht bleibt während des Stopps ``running``; nach dem
        Führerende endet der Auftrag ``error``/``job.timeout`` mit geleertem
        ``stop_reason``.
        """
        proc = ControlledLeader(exit_on_terminate=False, exit_on_kill=False)
        self.procs.append(proc)
        observed = {}
        real_terminate = proc.terminate

        def inspect_then_terminate():
            with vibe_chat.JOBS_LOCK:
                local = vibe_chat.JOBS.get(str(self.sid))
                observed["local"] = dict(local) if isinstance(local, dict) else None
            try:
                observed["persisted"] = json.loads(
                    self.job_file().read_text(encoding="utf-8")
                )
            except (OSError, ValueError) as error:
                observed["error"] = error
            real_terminate()

        proc.terminate = inspect_then_terminate
        with mock.patch.object(vibe_chat, "STOP_GRACE", 2.0):
            job = vibe_chat.start_job(
                self.runtime,
                self.sid,
                "Hallo",
                popen=FakePopen(proc),
                timeout=0.1,
            )
            self.assertEqual("running", job["state"], job)
            self.assertTrue(
                proc.terminated.wait(5),
                "Das Zeitlimit sendete kein SIGTERM an den Führer",
            )
            stopping = self.wait_local_job_condition(
                lambda snapshot: snapshot.get("state") == "stopping"
                and snapshot.get("stop_reason") == "timeout",
                timeout=5,
            )
            self.assert_no_process_local_flags(stopping)
            self.assertEqual("stopping", stopping["state"], stopping)
            self.assertEqual("timeout", stopping["stop_reason"], stopping)
            public = vibe_chat.job_view(self.runtime, self.sid)
            self.assertIsNotNone(public)
            self.assertEqual("running", public["state"], public)
            self.assertNotEqual("job.timeout", public.get("code"), public)
            self.assertNotIn("error", observed, observed)
            local_at_signal = observed.get("local")
            self.assertIsNotNone(local_at_signal, observed)
            self.assert_no_process_local_flags(local_at_signal)
            self.assertEqual("stopping", local_at_signal.get("state"), local_at_signal)
            self.assertEqual(
                "timeout", local_at_signal.get("stop_reason"), local_at_signal
            )
            persisted_at_signal = observed.get("persisted")
            self.assertIsNotNone(persisted_at_signal, observed)
            self.assertEqual(
                "running", persisted_at_signal.get("state"), persisted_at_signal
            )
            self.assertEqual(
                "timeout", persisted_at_signal.get("stop_reason"), persisted_at_signal
            )
            proc.finish(0)
            final = self.wait_job("error", "job.timeout", timeout=5)
        self.assertEqual("error", final["state"], final)
        self.assertEqual("job.timeout", final["code"], final)
        terminal = self.wait_local_job_condition(
            lambda snapshot: snapshot.get("state") == "error", timeout=5
        )
        self.assert_no_process_local_flags(terminal)
        self.assertEqual("", terminal.get("stop_reason"), terminal)
        data = self.wait_persisted("error", "job.timeout")
        self.assertEqual("", data.get("stop_reason"), data)

    def test_cancel_during_active_timeout_stop_keeps_timeout_outcome(self):
        """Vorbedingung: Das Zeitlimit hat einen Timeout-Stopp gestartet; der
        Ersatz-Führer lebt noch und der Stopp läuft aktiv (``stopping`` mit
        Grund ``timeout``).

        Aktion: Während des aktiven Stopps ``cancel_job`` aufrufen und danach
        das Führerende melden.

        Erwartung: Der Abbruch ändert den laufenden Stopp nicht: Zustand und
        Grund bleiben ``stopping``/``timeout``, es wird kein zweites Signal
        gesendet, und der Auftrag endet als ``error``/``job.timeout`` statt
        ``cancelled``.
        """
        proc = ControlledLeader(exit_on_terminate=False, exit_on_kill=False)
        self.procs.append(proc)
        with mock.patch.object(vibe_chat, "STOP_GRACE", 2.0):
            job = vibe_chat.start_job(
                self.runtime,
                self.sid,
                "Hallo",
                popen=FakePopen(proc),
                timeout=0.1,
            )
            self.assertEqual("running", job["state"], job)
            self.assertTrue(
                proc.terminated.wait(5),
                "Das Zeitlimit sendete kein SIGTERM an den Führer",
            )
            stopping = self.wait_local_job_condition(
                lambda snapshot: snapshot.get("state") == "stopping"
                and snapshot.get("stop_reason") == "timeout",
                timeout=5,
            )
            self.assert_no_process_local_flags(stopping)
            self.assertEqual(["terminate"], proc.signals, proc.signals)
            view = vibe_chat.cancel_job(self.sid)
            self.assertIsNotNone(view)
            self.assertEqual("running", view["state"], view)
            self.assertNotEqual("cancelled", view.get("code"), view)
            still = self.wait_local_job_condition(
                lambda snapshot: snapshot.get("state") == "stopping", timeout=5
            )
            self.assert_no_process_local_flags(still)
            self.assertEqual("timeout", still.get("stop_reason"), still)
            self.assertEqual(
                ["terminate"],
                proc.signals,
                "Cancel während des aktiven Timeout-Stopps signalisierte erneut",
            )
            persisted = json.loads(self.job_file().read_text(encoding="utf-8"))
            self.assertEqual("running", persisted.get("state"), persisted)
            self.assertEqual("timeout", persisted.get("stop_reason"), persisted)
            proc.finish(0)
            final = self.wait_job("error", "job.timeout", timeout=5)
        self.assertEqual("error", final["state"], final)
        self.assertEqual("job.timeout", final["code"], final)
        data = self.wait_persisted("error", "job.timeout")
        self.assertEqual("", data.get("stop_reason"), data)

    def test_one_lifecycle_thread_per_job_without_failed_stop_watcher(self):
        """Vorbedingung: Der dauerhafte Spawn-Thread läuft bereits; ein
        Timeout-Stopp scheitert unbestätigt an einem lebenden Ersatz-Führer.

        Aktion: Die Thread-Erzeugung deterministisch mitschneiden und den
        Lebenszyklus-Handle des Auftrags bis zum blockierenden fehlgeschlagenen
        Stopp beobachten; danach das Führerende melden.

        Erwartung: Genau ein Lebenszyklus-Thread je Auftrag wird erzeugt und
        am Auftrag geführt; ein fehlgeschlagener Stopp spawnt keinen
        zusätzlichen Watcher-Thread und signalisiert nicht erneut. Nach dem
        späteren Führerende schließt derselbe Thread den Auftrag ab und
        beendet sich.
        """
        vibe_chat._spawn_worker()
        real_thread = threading.Thread
        created = []

        def recording_thread(*args, **kwargs):
            target = kwargs.get("target")
            if target is None and args:
                target = args[0]
            thread = real_thread(*args, **kwargs)
            created.append((thread, target))
            return thread

        proc = ControlledLeader(exit_on_terminate=False, exit_on_kill=False)
        self.procs.append(proc)
        with mock.patch.object(
            vibe_chat.threading, "Thread", side_effect=recording_thread
        ), mock.patch.object(vibe_chat, "STOP_GRACE", 0.05):
            job = vibe_chat.start_job(
                self.runtime,
                self.sid,
                "Hallo",
                popen=FakePopen(proc),
                timeout=0.15,
            )
            self.assertEqual("running", job["state"], job)
            failed = self.wait_local_job_condition(
                lambda snapshot: snapshot.get("state") == "stop_failed"
                and snapshot.get("stop_reason") == "timeout",
                timeout=5,
            )
        self.assert_no_process_local_flags(failed)
        self.assertEqual("stop_failed", failed["state"], failed)
        lifecycle_thread = failed.get("lifecycle")
        self.assertIsNotNone(
            lifecycle_thread,
            "Der Auftrag führt keinen Lebenszyklus-Thread-Handle: " + repr(failed),
        )
        lifecycle_entries = [
            thread
            for thread, target in created
            if target is vibe_chat._lifecycle
        ]
        self.assertEqual(
            1,
            len(lifecycle_entries),
            "Je Auftrag darf genau ein Lebenszyklus-Thread erzeugt werden: "
            + repr(created),
        )
        self.assertIs(
            lifecycle_entries[0],
            lifecycle_thread,
            "Der Auftrag verweist nicht auf seinen erzeugten Lebenszyklus-Thread",
        )
        self.assertTrue(
            lifecycle_thread.is_alive(),
            "Der fehlgeschlagene Stopp ließ den Lebenszyklus-Thread nicht weiterleben",
        )
        forbidden_targets = {"_watch_failed_stop", "_monitor", "_watchdog"}
        created_targets = {
            getattr(target, "__name__", "") for _thread, target in created
        }
        self.assertEqual(
            set(),
            created_targets & forbidden_targets,
            "Ein entfernter Watcher-/Monitor-Thread wurde erzeugt: "
            + repr(created_targets),
        )
        self.assertEqual(
            ["terminate", "kill"],
            proc.signals,
            "Ein fehlgeschlagener Stopp signalisierte erneut",
        )
        proc.finish(0)
        self.wait_job("error", "job.timeout", timeout=5)
        lifecycle_thread.join(5)
        self.assertFalse(
            lifecycle_thread.is_alive(),
            "Der Lebenszyklus-Thread lief nach dem Ende des Auftrags weiter",
        )

    @unittest.skipUnless(
        os.name == "posix" and Path(os.devnull).exists(),
        "Dauerhaft bereiter Deskriptorstrom braucht POSIX",
    )
    def test_timeout_executes_while_output_stream_is_continuously_ready(self):
        """Vorbedingung: Der Ersatzprozess blockiert und sein Ausgabestrom ist
        dauerhaft lesbar (der Lebenszyklus-Thread würde ohne Batch-Grenze
        endlos lesen). Das Zeitlimit ist kurz.

        Aktion: Auftrag starten und das Zeitlimit mit begrenzter Wartezeit
        abwarten.

        Erwartung: Der Lebenszyklus-Thread reicht die Zustandsprüfung zwischen
        Lesebatches durch: Das Zeitlimit greift, der Prozess wird beendet und
        der Auftrag endet ``error``/``job.timeout``.
        """
        proc = FakeProcess(block=True)
        self.procs.append(proc)
        with self.continuous_output_stream(proc):
            job = vibe_chat.start_job(
                self.runtime, self.sid, "Hallo", popen=FakePopen(proc), timeout=0.2
            )
            self.assertEqual("running", job["state"], job)
            view = self.wait_job("error", "job.timeout", timeout=2)
            self.assertEqual("error", view["state"], view)
            self.assertEqual("job.timeout", view["code"], view)
            self.assertTrue(
                proc.terminated.is_set(),
                "Das Zeitlimit beendete den Prozess bei dauerhaftem Strom nicht",
            )

    @unittest.skipUnless(
        os.name == "posix" and Path(os.devnull).exists(),
        "Dauerhaft bereiter Deskriptorstrom braucht POSIX",
    )
    def test_cancel_completes_while_output_stream_is_continuously_ready(self):
        """Vorbedingung: Der Ersatzprozess blockiert und sein Ausgabestrom ist
        dauerhaft lesbar. ``cancel_job`` läuft in einem Daemon-Thread mit
        begrenzter Wartezeit, damit der Test nie hängt.

        Aktion: ``cancel_job`` aufrufen und auf die Rückkehr warten.

        Erwartung: Der Lebenszyklus-Thread verlässt die Leseschleife zwischen
        Batches, führt den Stopp aus und ``cancel_job`` kehrt rechtzeitig mit
        ``cancelled``/``job.cancelled`` zurück.
        """
        proc = FakeProcess(block=True)
        self.procs.append(proc)
        with self.continuous_output_stream(proc):
            job = vibe_chat.start_job(
                self.runtime, self.sid, "Hallo", popen=FakePopen(proc)
            )
            self.assertEqual("running", job["state"], job)
            result = {}
            finished = threading.Event()

            def run_cancel():
                try:
                    result["view"] = vibe_chat.cancel_job(self.sid)
                except BaseException as error:  # noqa: BLE001 - im Test sichtbar
                    result["error"] = error
                finally:
                    finished.set()

            worker = threading.Thread(target=run_cancel, daemon=True)
            worker.start()
            self.addCleanup(worker.join, 2)
            self.assertTrue(
                finished.wait(2),
                "cancel_job kehrte bei dauerhaft bereitem Ausgabestrom nicht zurück",
            )
            worker.join(2)
            self.assertFalse(worker.is_alive(), "cancel_job kehrte nicht zurück")
            self.assertNotIn("error", result, result)
            view = result.get("view")
            self.assertIsNotNone(view, result)
            self.assertEqual("cancelled", view["state"], view)
            self.assertEqual("job.cancelled", view["code"], view)
            self.assertTrue(proc.terminated.is_set())

    @unittest.skipUnless(
        os.name == "posix" and Path(os.devnull).exists(),
        "Deskriptorpuffer-Test braucht POSIX",
    )
    def test_buffered_lines_after_batch_cap_are_delivered_without_new_data(self):
        """Vorbedingung: Mehr als ``STREAM_BATCH_ITEMS`` kleine gültige
        Textzeilen kommen in einem Lesechunk; danach ist der Deskriptor für
        einen längeren Zeitraum nicht bereit (keine neuen Daten, noch kein
        EOF).

        Aktion: Auftrag starten und warten, bis alle Zeilen verarbeitet sind,
        noch bevor EOF oder neue Daten erlaubt werden; danach EOF und
        natürliches Prozessende melden.

        Erwartung: Alle Zeilen werden in Reihenfolge genau einmal verarbeitet,
        auch die nach der Batch-Grenze bereits im Puffer liegenden; nichts
        bleibt bis zu neuen Daten oder EOF liegen und am EOF wird nichts zu
        einer ungültigen Sammelzeile verschmolzen.
        """
        count = vibe_chat.STREAM_BATCH_ITEMS + 50
        expected = [f"B{index:03d}" for index in range(count)]
        payload = "".join(
            json.dumps(
                {
                    "type": "text",
                    "part": {"text": text},
                    "sessionID": "ses_batch",
                }
            )
            + "\n"
            for text in expected
        ).encode("utf-8")
        stream = DescriptorStream()
        proc = ControlledLeader()
        self.procs.append(proc)
        previous = proc.stdout
        proc.stdout = stream
        chunk_sent = threading.Event()
        eof_allowed = threading.Event()

        def fake_select(readers, _writers, _errors, _timeout):
            if eof_allowed.is_set() or not chunk_sent.is_set():
                return (list(readers), [], [])
            return ([], [], [])

        def fake_read(_fd, _size):
            if not chunk_sent.is_set():
                chunk_sent.set()
                return payload
            if eof_allowed.is_set():
                return b""
            return b""

        def transcript_texts():
            record = vibe_chat.load_session(self.runtime, self.sid)
            if not record:
                return []
            return [message["text"] for message in record["messages"]]

        try:
            with mock.patch.object(
                vibe_chat.select, "select", side_effect=fake_select
            ), mock.patch.object(
                vibe_chat.os, "read", side_effect=fake_read
            ):
                job = vibe_chat.start_job(
                    self.runtime, self.sid, "Hallo", popen=FakePopen(proc)
                )
                self.assertEqual("running", job["state"], job)
                deadline = time.monotonic() + 2
                texts = []
                while time.monotonic() < deadline:
                    texts = transcript_texts()
                    if len(texts) >= len(expected):
                        break
                    time.sleep(0.01)
                self.assertEqual(
                    expected,
                    texts,
                    "Zeilen nach der Batch-Grenze blieben im Puffer zurück oder "
                    "wurden nicht in Reihenfolge verarbeitet",
                )
                view = vibe_chat.job_view(self.runtime, self.sid)
                self.assertEqual("ses_batch", view.get("session"), view)
                eof_allowed.set()
                proc.finish(0)
                done = self.wait_job("done", "", timeout=2)
                self.assertEqual("done", done["state"], done)
                self.assertEqual(
                    expected,
                    transcript_texts(),
                    "Am EOF wurden gepufferte Zeilen verschmolzen oder doppelt "
                    "verarbeitet",
                )
        finally:
            eof_allowed.set()
            with vibe_chat.JOBS_LOCK:
                local = vibe_chat.JOBS.get(str(self.sid))
                events = []
                thread = None
                if isinstance(local, dict):
                    if local.get("state") not in ("done", "error", "cancelled"):
                        local["state"] = "cancelled"
                        local["stop_reason"] = ""
                    events = [
                        value
                        for value in local.values()
                        if isinstance(value, threading.Event)
                    ]
                    thread = local.get("lifecycle")
            for event in events:
                event.set()
            if thread is not None:
                thread.join(2)
            proc.stdout = previous
            stream.close()

    @unittest.skipUnless(
        os.name == "posix" and Path(os.devnull).exists(),
        "Deskriptorgrenztest braucht POSIX",
    )
    def test_job_stream_descriptor_enforces_max_line_bytes_boundaries(self):
        """Vorbedingung: Ein Deskriptorstrom liefert je eine einzelne
        Textzeile knapp unter, genau an und knapp über
        ``STREAM_MAX_LINE_BYTES``.

        Aktion: ``_JobStream.read_lines`` bis EOF/Fehler leeren.

        Erwartung: Zeilen unterhalb und genau am Limit werden akzeptiert;
        eine Zeile über dem Limit setzt einen Stromfehler und wird nicht als
        Ereigniszeile geliefert.
        """
        limit = vibe_chat.STREAM_MAX_LINE_BYTES
        cases = (
            ("below", limit - 1, False),
            ("at", limit, False),
            ("above", limit + 1, True),
        )
        for label, length, expect_error in cases:
            with self.subTest(case=label):
                line = text_event_line_of_length(length)
                payload = (line + "\n").encode("utf-8")
                stream = DescriptorStream()
                try:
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

                    with mock.patch.object(
                        vibe_chat.select, "select", side_effect=fake_select
                    ), mock.patch.object(
                        vibe_chat.os, "read", side_effect=fake_read
                    ):
                        job_stream = vibe_chat._JobStream(proc)
                        collected = []
                        deadline = time.monotonic() + 2
                        while time.monotonic() < deadline:
                            collected.extend(job_stream.read_lines())
                            if job_stream.eof or job_stream.error is not None:
                                break
                        if expect_error:
                            self.assertIsNotNone(
                                job_stream.error,
                                "Zeile über STREAM_MAX_LINE_BYTES wurde akzeptiert",
                            )
                            self.assertEqual(
                                [],
                                [item for item in collected if len(item) > limit],
                                "Übergroße Zeile wurde weitergegeben: "
                                + repr([len(item) for item in collected]),
                            )
                        else:
                            self.assertIsNone(job_stream.error, job_stream.error)
                            self.assertIn(
                                line,
                                collected,
                                "Zeile innerhalb des Limits wurde verworfen",
                            )
                            self.assertEqual(
                                1,
                                len([item for item in collected if len(item) == length]),
                                "Zeile am Limit wurde nicht genau einmal geliefert",
                            )
                finally:
                    stream.close()

    def test_job_stream_queue_enforces_max_line_bytes_boundaries(self):
        """Vorbedingung: Ein nicht-deskriptorbasierter Zeileniterator (Queue-
        Pfad) liefert je eine einzelne Textzeile knapp unter, genau an und
        knapp über ``STREAM_MAX_LINE_BYTES``.

        Aktion: ``_JobStream.read_lines`` bis EOF/Fehler leeren.

        Erwartung: Auch auf dem Queue-Pfad werden Zeilen unterhalb und genau
        am Limit akzeptiert; eine Zeile über dem Limit setzt einen Stromfehler
        und wird nicht als Ereigniszeile geliefert.
        """
        limit = vibe_chat.STREAM_MAX_LINE_BYTES
        cases = (
            ("below", limit - 1, False),
            ("at", limit, False),
            ("above", limit + 1, True),
        )
        for label, length, expect_error in cases:
            with self.subTest(case=label):
                line = text_event_line_of_length(length)
                proc = FakeProcess(lines=[line])
                job_stream = vibe_chat._JobStream(proc)
                collected = []
                deadline = time.monotonic() + 2
                while time.monotonic() < deadline:
                    collected.extend(job_stream.read_lines())
                    if job_stream.eof or job_stream.error is not None:
                        break
                    time.sleep(0.005)
                if expect_error:
                    self.assertIsNotNone(
                        job_stream.error,
                        "Queue-Pfad akzeptierte eine Zeile über STREAM_MAX_LINE_BYTES",
                    )
                    self.assertEqual(
                        [],
                        [item for item in collected if len(item) > limit],
                        "Übergroße Zeile wurde auf dem Queue-Pfad weitergegeben: "
                        + repr([len(item) for item in collected]),
                    )
                else:
                    self.assertIsNone(job_stream.error, job_stream.error)
                    self.assertIn(
                        line,
                        collected,
                        "Queue-Zeile innerhalb des Limits wurde verworfen",
                    )
                    self.assertEqual(
                        1,
                        len([item for item in collected if len(item) == length]),
                        "Queue-Zeile am Limit wurde nicht genau einmal geliefert",
                    )

    def test_job_stream_crlf_line_limit_is_consistent_for_descriptor_and_queue(self):
        """Vorbedingung: Textzeilen mit CRLF-Terminator liegen knapp unter und
        genau an ``STREAM_MAX_LINE_BYTES`` (gemessen ohne das eine CRLF).

        Aktion: Denselben Zeileninhalt über den Deskriptor- und den Queue-Pfad
        lesen; zusätzlich eine CRLF-Zeile mit einem Byte über dem Limit.

        Erwartung: Zeilen unterhalb und genau am Limit werden auf beiden
        Pfaden akzeptiert und mit unverändertem Inhalt geliefert; eine CRLF-
        Zeile über dem Limit setzt auf beiden Pfaden einen Stromfehler und
        wird nicht ausgeliefert.
        """
        limit = vibe_chat.STREAM_MAX_LINE_BYTES
        for label, content_length, accept in (
            ("below", limit - 1, True),
            ("at", limit, True),
            ("above", limit + 1, False),
        ):
            with self.subTest(case=label):
                content = text_event_line_of_length(content_length)
                wire = content + "\r\n"
                descriptor_stream, descriptor_lines = self.read_descriptor_job_stream(
                    wire.encode("utf-8")
                )
                queue_stream, queue_lines = self.read_queue_job_stream(wire)
                if accept:
                    self.assertIsNone(descriptor_stream.error, descriptor_stream.error)
                    self.assertIsNone(queue_stream.error, queue_stream.error)
                    self.assertEqual(1, len(descriptor_lines), descriptor_lines)
                    self.assertEqual(1, len(queue_lines), queue_lines)
                    self.assertEqual(
                        content, descriptor_lines[0].rstrip("\r\n")
                    )
                    self.assertEqual(content, queue_lines[0].rstrip("\r\n"))
                else:
                    self.assertIsNotNone(
                        descriptor_stream.error,
                        "Deskriptor-Pfad akzeptierte eine CRLF-Zeile über dem Limit",
                    )
                    self.assertIsNotNone(
                        queue_stream.error,
                        "Queue-Pfad akzeptierte eine CRLF-Zeile über dem Limit",
                    )
                    self.assertEqual([], descriptor_lines, descriptor_lines)
                    self.assertEqual([], queue_lines, queue_lines)

    def test_job_stream_rejects_over_limit_line_with_multiple_trailing_carriage_returns(self):
        """Vorbedingung: Eine gültige JSON-Textzeile knapp unter dem Limit
        wird vor dem ``\\n`` mit vielen zusätzlichen ``\\r`` aufgefüllt, so
        dass sie insgesamt über ``STREAM_MAX_LINE_BYTES`` liegt.

        Aktion: Die Zeile über den Deskriptor- und den Queue-Pfad lesen.

        Erwartung: Nur das eigentliche Zeilenende (ein ``\\n`` und höchstens
        ein ``\\r``) wird abgezogen; die übrigen Bytes zählen. Beide Pfade
        melden einen Stromfehler und liefern die übergroße Zeile nicht aus.
        """
        limit = vibe_chat.STREAM_MAX_LINE_BYTES
        content = text_event_line_of_length(limit - 100)
        wire = content + "\r" * 200 + "\n"
        self.assertGreater(len(wire[:-1].encode("utf-8")), limit)
        self.assertGreater(len(wire[:-1][:-1].encode("utf-8")), limit)
        descriptor_stream, descriptor_lines = self.read_descriptor_job_stream(
            wire.encode("utf-8")
        )
        queue_stream, queue_lines = self.read_queue_job_stream(wire)
        self.assertIsNotNone(
            descriptor_stream.error,
            "Deskriptor-Pfad akzeptierte die mit CR aufgeblähte Zeile",
        )
        self.assertIsNotNone(
            queue_stream.error,
            "Queue-Pfad entfernte beliebig viele CRs und akzeptierte die "
            "übergroße Zeile",
        )
        self.assertEqual([], descriptor_lines, descriptor_lines)
        self.assertEqual([], queue_lines, queue_lines)

    def test_oversized_queue_event_fails_job_without_processing_line(self):
        """Vorbedingung: Der Queue-Pfad liefert eine gültige Textzeile, die
        eine Byte über ``STREAM_MAX_LINE_BYTES`` lang ist und einen Sentinel
        trägt; der Prozess endet mit Code 0.

        Aktion: Auftrag starten und das Ergebnis abwarten.

        Erwartung: Der Stromfehler beendet den Auftrag fail-closed als
        ``error``/``job.failed``; die übergroße Zeile erreicht die
        Ereignisverarbeitung nicht und der Sentinel landet nicht im
        Sitzungsverlauf.
        """
        sentinel = "RIESIGES-EREIGNIS"
        oversized = text_event_line_of_length(
            vibe_chat.STREAM_MAX_LINE_BYTES + 1, sentinel
        )
        proc = FakeProcess(lines=[oversized + "\n"], code=0)
        self.procs.append(proc)
        spawn = FakePopen(proc)
        vibe_chat.start_job(self.runtime, self.sid, "Hallo", popen=spawn)
        view = self.wait_job("error", "job.failed", timeout=2)
        self.assertEqual("error", view["state"], view)
        self.assertEqual("job.failed", view["code"], view)
        record = vibe_chat.load_session(self.runtime, self.sid)
        stored = json.dumps(record or {}, ensure_ascii=False)
        self.assertNotIn(
            sentinel,
            stored,
            "Übergroße Zeile wurde trotz Stromfehler verarbeitet",
        )

    def test_continuous_queue_production_stays_bounded_and_allows_timeout(self):
        """Vorbedingung: Ein nicht-deskriptorbasierter Ausgabestrom liefert
        endlos kleine Zeilen; das Zeitlimit ist kurz.

        Aktion: ``_JobStream`` und den Lebenszyklus-Thread beobachten, das
        Zeitlimit abwarten und danach den Pump-Thread prüfen.

        Erwartung: Die Pump-Warteschlange ist auf ``STREAM_QUEUE_MAX=100``
        begrenzt (``maxsize`` gesetzt, ``qsize`` nie darüber); das Zeitlimit
        greift trotz Endlosausgabe rechtzeitig, der Auftrag endet
        ``error``/``job.timeout`` und der Pump-Thread stoppt danach.
        """
        vibe_chat._spawn_worker()
        iterator_stream = InfiniteLineStream(delay=0.001)
        self.addCleanup(iterator_stream.stop.set)
        proc = FakeProcess(block=True)
        proc.stdout = iterator_stream
        self.procs.append(proc)
        holders = {"stream": None, "lifecycle": None, "pump": None}
        created_streams = []
        pump_ready = threading.Event()
        real_job_stream = vibe_chat._JobStream
        real_thread = threading.Thread

        def recording_job_stream(proc_arg):
            stream_obj = real_job_stream(proc_arg)
            created_streams.append(stream_obj)
            holders["stream"] = stream_obj
            return stream_obj

        def recording_thread(*args, **kwargs):
            target = kwargs.get("target")
            if target is None and args:
                target = args[0]
            thread = real_thread(*args, **kwargs)
            if getattr(target, "__name__", "") != "_lifecycle":
                holders["pump"] = thread
                pump_ready.set()
            return thread

        def cleanup():
            iterator_stream.stop.set()
            stream_obj = holders.get("stream")
            if stream_obj is not None:
                close = getattr(stream_obj, "close", None)
                if callable(close):
                    try:
                        close()
                    except Exception:  # noqa: BLE001 - Test-Cleanup
                        pass
            with vibe_chat.JOBS_LOCK:
                job = vibe_chat.JOBS.get(str(self.sid))
                events = []
                lifecycle = holders.get("lifecycle")
                if isinstance(job, dict):
                    if job.get("state") not in ("done", "error", "cancelled"):
                        job["state"] = "cancelled"
                        job["stop_reason"] = ""
                    events = [
                        value
                        for value in job.values()
                        if isinstance(value, threading.Event)
                    ]
                    if lifecycle is None:
                        lifecycle = job.get("lifecycle")
            for event in events:
                event.set()
            if lifecycle is not None:
                lifecycle.join(2)
            pump = holders.get("pump")
            if pump is not None:
                pump.join(2)

        self.addCleanup(cleanup)
        with mock.patch.object(
            vibe_chat, "_JobStream", side_effect=recording_job_stream
        ), mock.patch.object(
            vibe_chat.threading, "Thread", side_effect=recording_thread
        ):
            job = vibe_chat.start_job(
                self.runtime,
                self.sid,
                "Hallo",
                popen=FakePopen(proc),
                timeout=0.2,
            )
            self.assertEqual("running", job["state"], job)
            self.assertTrue(
                pump_ready.wait(2), "Der Queue-Pump-Thread wurde nicht gestartet"
            )
            with vibe_chat.JOBS_LOCK:
                holders["lifecycle"] = (
                    vibe_chat.JOBS.get(str(self.sid)) or {}
                ).get("lifecycle")
            self.assertEqual(
                100,
                getattr(vibe_chat, "STREAM_QUEUE_MAX", None),
                "Modulkonstante STREAM_QUEUE_MAX fehlt oder ist nicht 100",
            )
            stream_obj = holders["stream"]
            self.assertIsNotNone(stream_obj, "Der Auftrag legte keinen JobStream an")
            self.assertEqual(
                vibe_chat.STREAM_QUEUE_MAX,
                stream_obj.queue.maxsize,
                "Die Queue des Nicht-Deskriptor-Pfads ist nicht begrenzt",
            )
            self.assertLessEqual(
                stream_obj.queue.qsize(),
                vibe_chat.STREAM_QUEUE_MAX,
                "Die Queue überschreitet ihre Kapazität",
            )
        view = self.wait_job("error", "job.timeout", timeout=2)
        self.assertEqual("error", view["state"], view)
        self.assertEqual("job.timeout", view["code"], view)
        pump = holders.get("pump")
        self.assertIsNotNone(pump, "Der Pump-Thread wurde nicht beobachtet")
        deadline = time.monotonic() + 2
        while pump.is_alive() and time.monotonic() < deadline:
            time.sleep(0.01)
        self.assertFalse(
            pump.is_alive(),
            "Der Pump-Thread lief nach dem Timeout-Ende weiter",
        )
        self.assertLessEqual(
            holders["stream"].queue.qsize(),
            vibe_chat.STREAM_QUEUE_MAX,
        )

    def test_continuous_queue_production_stays_bounded_and_allows_cancel(self):
        """Vorbedingung: Ein nicht-deskriptorbasierter Ausgabestrom liefert
        endlos kleine Zeilen.

        Aktion: ``cancel_job`` in einem Daemon-Thread mit begrenzter Wartezeit
        aufrufen und danach den Pump-Thread prüfen.

        Erwartung: Die Queue bleibt auf ``STREAM_QUEUE_MAX=100`` begrenzt,
        ``cancel_job`` kehrt rechtzeitig mit ``cancelled``/``job.cancelled``
        zurück und der Pump-Thread stoppt danach.
        """
        vibe_chat._spawn_worker()
        iterator_stream = InfiniteLineStream(delay=0.001)
        self.addCleanup(iterator_stream.stop.set)
        proc = FakeProcess(block=True)
        proc.stdout = iterator_stream
        self.procs.append(proc)
        holders = {"stream": None, "lifecycle": None, "pump": None}
        pump_ready = threading.Event()
        real_job_stream = vibe_chat._JobStream
        real_thread = threading.Thread

        def recording_job_stream(proc_arg):
            stream_obj = real_job_stream(proc_arg)
            holders["stream"] = stream_obj
            return stream_obj

        def recording_thread(*args, **kwargs):
            target = kwargs.get("target")
            if target is None and args:
                target = args[0]
            thread = real_thread(*args, **kwargs)
            if getattr(target, "__name__", "") != "_lifecycle":
                holders["pump"] = thread
                pump_ready.set()
            return thread

        def cleanup():
            iterator_stream.stop.set()
            stream_obj = holders.get("stream")
            if stream_obj is not None:
                close = getattr(stream_obj, "close", None)
                if callable(close):
                    try:
                        close()
                    except Exception:  # noqa: BLE001 - Test-Cleanup
                        pass
            with vibe_chat.JOBS_LOCK:
                job = vibe_chat.JOBS.get(str(self.sid))
                events = []
                lifecycle = holders.get("lifecycle")
                if isinstance(job, dict):
                    if job.get("state") not in ("done", "error", "cancelled"):
                        job["state"] = "cancelled"
                        job["stop_reason"] = ""
                    events = [
                        value
                        for value in job.values()
                        if isinstance(value, threading.Event)
                    ]
                    if lifecycle is None:
                        lifecycle = job.get("lifecycle")
            for event in events:
                event.set()
            if lifecycle is not None:
                lifecycle.join(2)
            pump = holders.get("pump")
            if pump is not None:
                pump.join(2)

        self.addCleanup(cleanup)
        with mock.patch.object(
            vibe_chat, "_JobStream", side_effect=recording_job_stream
        ), mock.patch.object(
            vibe_chat.threading, "Thread", side_effect=recording_thread
        ):
            job = vibe_chat.start_job(
                self.runtime, self.sid, "Hallo", popen=FakePopen(proc)
            )
            self.assertEqual("running", job["state"], job)
            self.assertTrue(
                pump_ready.wait(2), "Der Queue-Pump-Thread wurde nicht gestartet"
            )
            with vibe_chat.JOBS_LOCK:
                holders["lifecycle"] = (
                    vibe_chat.JOBS.get(str(self.sid)) or {}
                ).get("lifecycle")
            self.assertEqual(
                100,
                getattr(vibe_chat, "STREAM_QUEUE_MAX", None),
                "Modulkonstante STREAM_QUEUE_MAX fehlt oder ist nicht 100",
            )
            stream_obj = holders["stream"]
            self.assertIsNotNone(stream_obj, "Der Auftrag legte keinen JobStream an")
            self.assertEqual(
                vibe_chat.STREAM_QUEUE_MAX,
                stream_obj.queue.maxsize,
                "Die Queue des Nicht-Deskriptor-Pfads ist nicht begrenzt",
            )
            self.assertLessEqual(
                stream_obj.queue.qsize(),
                vibe_chat.STREAM_QUEUE_MAX,
                "Die Queue überschreitet ihre Kapazität",
            )
        result = {}
        finished = threading.Event()

        def run_cancel():
            try:
                result["view"] = vibe_chat.cancel_job(self.sid)
            except BaseException as error:  # noqa: BLE001 - im Test sichtbar
                result["error"] = error
            finally:
                finished.set()

        worker = threading.Thread(target=run_cancel, daemon=True)
        worker.start()
        self.addCleanup(worker.join, 2)
        self.assertTrue(
            finished.wait(2),
            "cancel_job wurde durch die endlose Queue-Produktion blockiert",
        )
        worker.join(2)
        self.assertFalse(worker.is_alive(), "cancel_job kehrte nicht zurück")
        self.assertNotIn("error", result, result)
        view = result.get("view")
        self.assertIsNotNone(view, result)
        self.assertEqual("cancelled", view["state"], view)
        self.assertEqual("job.cancelled", view["code"], view)
        pump = holders.get("pump")
        self.assertIsNotNone(pump, "Der Pump-Thread wurde nicht beobachtet")
        deadline = time.monotonic() + 2
        while pump.is_alive() and time.monotonic() < deadline:
            time.sleep(0.01)
        self.assertFalse(
            pump.is_alive(),
            "Der Pump-Thread lief nach dem Abbruch weiter",
        )

    def test_oversized_queue_line_stops_pump_and_keeps_queue_bounded(self):
        """Vorbedingung: Ein nicht-deskriptorbasierter Strom liefert zuerst
        eine übergroße Zeile und danach endlos kleine Zeilen; der Prozess ist
        beendet.

        Aktion: Auftrag starten, der Queue-Pump- und der Lebenszyklus-Thread
        beobachten und bis zum Terminalzustand warten.

        Erwartung: Der Consumer meldet einen Stromfehler/EOF, die übergroße
        Zeile wird nicht ausgeliefert oder verarbeitet, der Auftrag endet
        ``error``/``job.failed``, die Queue bleibt auf
        ``STREAM_QUEUE_MAX`` begrenzt und der Pump-Thread beendet sich; der
        Generator-Zähler steigt danach nicht mehr.
        """
        vibe_chat._spawn_worker()
        sentinel = "RIESIGES-QUEUE-EREIGNIS"
        oversized = text_event_line_of_length(
            vibe_chat.STREAM_MAX_LINE_BYTES + 1, sentinel
        )
        iterator_stream = InfiniteLineStream(first=oversized, delay=0.001)
        self.addCleanup(iterator_stream.stop.set)
        proc = FakeProcess(code=0)
        proc.stdout = iterator_stream
        self.procs.append(proc)
        holders = {"stream": None, "lifecycle": None, "pump": None}
        pump_ready = threading.Event()
        real_job_stream = vibe_chat._JobStream
        real_thread = threading.Thread

        def recording_job_stream(proc_arg):
            stream_obj = real_job_stream(proc_arg)
            holders["stream"] = stream_obj
            return stream_obj

        def recording_thread(*args, **kwargs):
            target = kwargs.get("target")
            if target is None and args:
                target = args[0]
            thread = real_thread(*args, **kwargs)
            if getattr(target, "__name__", "") != "_lifecycle":
                holders["pump"] = thread
                pump_ready.set()
            return thread

        def cleanup():
            iterator_stream.stop.set()
            stream_obj = holders.get("stream")
            if stream_obj is not None:
                close = getattr(stream_obj, "close", None)
                if callable(close):
                    try:
                        close()
                    except Exception:  # noqa: BLE001 - Test-Cleanup
                        pass
            with vibe_chat.JOBS_LOCK:
                job = vibe_chat.JOBS.get(str(self.sid))
                events = []
                lifecycle = holders.get("lifecycle")
                if isinstance(job, dict):
                    if job.get("state") not in ("done", "error", "cancelled"):
                        job["state"] = "cancelled"
                        job["stop_reason"] = ""
                    events = [
                        value
                        for value in job.values()
                        if isinstance(value, threading.Event)
                    ]
                    if lifecycle is None:
                        lifecycle = job.get("lifecycle")
            for event in events:
                event.set()
            if lifecycle is not None:
                lifecycle.join(2)
            pump = holders.get("pump")
            if pump is not None:
                pump.join(2)

        self.addCleanup(cleanup)
        with mock.patch.object(
            vibe_chat, "_JobStream", side_effect=recording_job_stream
        ), mock.patch.object(
            vibe_chat.threading, "Thread", side_effect=recording_thread
        ):
            vibe_chat.start_job(
                self.runtime, self.sid, "Hallo", popen=FakePopen(proc)
            )
            self.assertTrue(
                pump_ready.wait(2), "Der Queue-Pump-Thread wurde nicht gestartet"
            )
            with vibe_chat.JOBS_LOCK:
                holders["lifecycle"] = (
                    vibe_chat.JOBS.get(str(self.sid)) or {}
                ).get("lifecycle")
        view = self.wait_job("error", "job.failed", timeout=2)
        self.assertEqual("error", view["state"], view)
        self.assertEqual("job.failed", view["code"], view)
        stream_obj = holders["stream"]
        self.assertIsNotNone(stream_obj)
        self.assertIsNotNone(
            stream_obj.error,
            "Der Consumer meldete keinen Stromfehler für die übergroße Zeile",
        )
        self.assertTrue(stream_obj.eof, "Der Consumer setzte kein EOF")
        record = vibe_chat.load_session(self.runtime, self.sid)
        stored = json.dumps(record or {}, ensure_ascii=False)
        self.assertNotIn(
            sentinel,
            stored,
            "Die übergroße Zeile wurde trotz Stromfehler verarbeitet",
        )
        pump = holders.get("pump")
        self.assertIsNotNone(pump, "Der Pump-Thread wurde nicht beobachtet")
        pump.join(2)
        self.assertFalse(
            pump.is_alive(),
            "Der Pump-Thread lief nach dem Consumer-Stromfehler weiter",
        )
        calls_after = iterator_stream.calls
        time.sleep(0.05)
        self.assertEqual(
            calls_after,
            iterator_stream.calls,
            "Der Generator wurde nach dem Consumer-Stromfehler weiter ausgelesen",
        )
        self.assertEqual(
            100,
            getattr(vibe_chat, "STREAM_QUEUE_MAX", None),
            "Modulkonstante STREAM_QUEUE_MAX fehlt oder ist nicht 100",
        )
        self.assertEqual(
            vibe_chat.STREAM_QUEUE_MAX,
            stream_obj.queue.maxsize,
            "Die Queue des Nicht-Deskriptor-Pfads ist nicht begrenzt",
        )
        self.assertLessEqual(
            stream_obj.queue.qsize(),
            vibe_chat.STREAM_QUEUE_MAX,
            "Die Queue wuchs über ihre Kapazität",
        )

    @unittest.skipUnless(
        os.name == "posix",
        "Signalbehandlung und Eskalation brauchen POSIX",
    )
    def test_timeout_blocks_replacement_while_old_process_lives(self):
        """Vorbedingung: Ein realer SIGTERM-trotzender Prozess läuft mit kurzem
        Zeitlimit; sein SIGTERM-Handler markiert den Beginn der Stopp-Phase.

        Aktion: Auf das SIGTERM-Marker warten und während der laufenden
        Stopp-Phase einen Ersatzauftrag für dieselbe Sitzung starten; danach
        das Zeitlimit-Ende abwarten.

        Erwartung: Solange der Altprozess lebt, bleibt der Auftrag ``running``
        und der Ersatzstart wird mit ``ValueError`` ohne Spawn abgewiesen; erst
        nach bestätigtem Stopp endet er als ``error``/``job.timeout``.
        """
        marker = Path(self.tmp.name) / ("timeout-term-" + str(time.time_ns()))
        script = (
            "import pathlib, signal, sys, time\n"
            "ready = pathlib.Path(sys.argv[1])\n"
            "marker = pathlib.Path(" + repr(str(marker)) + ")\n"
            "def handler(signum, frame):\n"
            "    marker.write_text('term')\n"
            "signal.signal(signal.SIGTERM, handler)\n"
            "ready.write_text('ready')\n"
            "while True:\n"
            "    time.sleep(1)\n"
        )
        spawn, calls, spawned = self.real_script_spawn(script)
        with mock.patch.object(vibe_chat, "STOP_GRACE", 0.5):
            job = vibe_chat.start_job(
                self.runtime, self.sid, "Hallo", popen=spawn, timeout=1.5
            )
            self.assertEqual("running", job["state"], job)
            self.assertEqual(1, len(calls))
            deadline = time.time() + 5
            while time.time() < deadline and not marker.exists():
                time.sleep(0.01)
            self.assertTrue(
                marker.exists(), "Das Zeitlimit hat kein SIGTERM ausgelöst"
            )
            proc = spawned[0]
            self.assertTrue(
                self.pid_alive(proc.pid), "Der Altprozess lebte nicht mehr"
            )
            retry_spawn = FakePopen(FakeProcess())
            with self.assertRaises(ValueError):
                vibe_chat.start_job(
                    self.runtime, self.sid, "Hallo", popen=retry_spawn
                )
            self.assertEqual(
                [], retry_spawn.calls, "Trotz lebendem Altprozess wurde gestartet"
            )
            running = vibe_chat.job_view(self.runtime, self.sid)
            self.assertIsNotNone(running)
            self.assertEqual("running", running["state"], running)
            done = self.wait_job("error", "job.timeout", timeout=10)
        self.assertIsNotNone(
            proc.poll(), "Der SIGTERM-trotzende Altprozess lief nach dem Timeout weiter"
        )
        self.assertEqual("job.timeout", done["code"], done)

    def test_cancel_waits_for_leader_exit_before_cancelled_state(self):
        """Vorbedingung: Ein Auftrag läuft mit einem Ersatz-Führer, der auf
        SIGTERM nicht sofort endet.

        Aktion: ``cancel_job`` in einem Hintergrund-Thread starten, während der
        Führer noch lebt Sicht und Prozesszustand prüfen und dann das Ende des
        Führers melden.

        Erwartung: Solange der Führer lebt, bleibt der Auftrag ``running`` und
        weder ``cancelled`` noch ``job.cancelled`` sichtbar; der Führer erhält
        SIGTERM, aber kein SIGKILL innerhalb der Gnadenzeit. Nach dem
        Führerende liefert ``cancel_job`` ``cancelled``/``job.cancelled``.
        """
        proc = ControlledLeader(exit_on_terminate=False)
        self.procs.append(proc)
        spawn = FakePopen(proc)
        job = vibe_chat.start_job(self.runtime, self.sid, "Hallo", popen=spawn)
        self.assertEqual("running", job["state"], job)
        results = {}
        with mock.patch.object(vibe_chat, "STOP_GRACE", 2.0):
            worker = threading.Thread(
                target=lambda: results.setdefault("view", vibe_chat.cancel_job(self.sid)),
                daemon=True,
            )
            worker.start()
            self.assertTrue(
                proc.terminated.wait(5),
                "Der Führer erhielt kein SIGTERM",
            )
            time.sleep(0.1)
            during = vibe_chat.job_view(self.runtime, self.sid)
            self.assertIsNotNone(during)
            self.assertEqual("running", during["state"], during)
            self.assertNotEqual("job.cancelled", during.get("code"), during)
            self.assertIsNone(proc.poll(), "Der Führer galt vor seinem Ende als beendet")
            self.assertFalse(
                proc.killed.is_set(),
                "Der Führer wurde ohne Gnadenzeit per SIGKILL beendet",
            )
            proc.finish(0)
            worker.join(5)
        self.assertFalse(worker.is_alive(), "cancel_job kehrte nicht zurück")
        self.assertEqual(["terminate"], proc.signals, proc.signals)
        view = results.get("view")
        self.assertIsNotNone(view)
        self.assertEqual("cancelled", view["state"], view)
        self.assertEqual("job.cancelled", view["code"], view)

    def test_timeout_waits_for_leader_exit_before_job_timeout(self):
        """Vorbedingung: Ein Auftrag läuft mit kurzem Zeitlimit und einem
        Ersatz-Führer, der auf SIGTERM nicht endet.

        Aktion: Das Zeitlimit abwarten, während der Führer noch lebt die Sicht
        prüfen und erst danach das Führerende melden.

        Erwartung: Solange der Führer lebt, bleibt der Auftrag ``running`` und
        zeigt kein ``job.timeout``; erst nach dem Führerende wird er
        ``error``/``job.timeout``.
        """
        proc = ControlledLeader(exit_on_terminate=False, exit_on_kill=False)
        self.procs.append(proc)
        with mock.patch.object(vibe_chat, "STOP_GRACE", 2.0):
            job = vibe_chat.start_job(
                self.runtime,
                self.sid,
                "Hallo",
                popen=FakePopen(proc),
                timeout=0.1,
            )
            self.assertEqual("running", job["state"], job)
            self.assertTrue(
                proc.terminated.wait(5),
                "Das Zeitlimit sendete kein SIGTERM an den Führer",
            )
            time.sleep(0.1)
            during = vibe_chat.job_view(self.runtime, self.sid)
            self.assertIsNotNone(during)
            self.assertEqual("running", during["state"], during)
            self.assertNotEqual("job.timeout", during.get("code"), during)
            self.assertIsNone(proc.poll(), "Der Führer galt vor seinem Ende als beendet")
            proc.finish(0)
            done = self.wait_job("error", "job.timeout", timeout=5)
        self.assertEqual("error", done["state"], done)
        self.assertEqual("job.timeout", done["code"], done)

    def test_stop_escalates_to_kill_after_grace_and_waits_for_leader_exit(self):
        """Vorbedingung: Ein Ersatz-Führer ignoriert SIGTERM und endet auch auf
        SIGKILL erst, wenn der Test sein Ende meldet.

        Aktion: ``cancel_job`` mit kleiner Gnadenzeit aufrufen; sobald SIGKILL
        verzeichnet ist, Sicht und Prozesszustand prüfen und dann das Führerende
        melden.

        Erwartung: Zuerst SIGTERM, nach Ablauf der Gnadenzeit SIGKILL; solange
        der Führer danach noch lebt, bleibt der Auftrag ``running`` ohne
        ``job.cancelled``; nach dem Führerende ist er ``cancelled`` mit
        ``job.cancelled``.
        """
        proc = ControlledLeader(exit_on_terminate=False, exit_on_kill=False)
        self.procs.append(proc)
        results = {}
        with mock.patch.object(vibe_chat, "STOP_GRACE", 0.5):
            job = vibe_chat.start_job(
                self.runtime, self.sid, "Hallo", popen=FakePopen(proc)
            )
            self.assertEqual("running", job["state"], job)
            worker = threading.Thread(
                target=lambda: results.setdefault("view", vibe_chat.cancel_job(self.sid)),
                daemon=True,
            )
            worker.start()
            self.assertTrue(
                proc.terminated.wait(5),
                "Der Führer erhielt kein SIGTERM",
            )
            self.assertTrue(
                proc.killed.wait(5),
                "Der Führer erhielt nach der Gnadenzeit kein SIGKILL",
            )
            self.assertEqual(["terminate", "kill"], proc.signals, proc.signals)
            during = vibe_chat.job_view(self.runtime, self.sid)
            self.assertIsNotNone(during)
            self.assertEqual("running", during["state"], during)
            self.assertNotEqual("job.cancelled", during.get("code"), during)
            self.assertIsNone(proc.poll(), "Der Führer galt vor seinem Ende als beendet")
            proc.finish(-9)
            worker.join(5)
        self.assertFalse(worker.is_alive(), "cancel_job kehrte nicht zurück")
        view = results.get("view")
        self.assertIsNotNone(view)
        self.assertEqual("cancelled", view["state"], view)
        self.assertEqual("job.cancelled", view["code"], view)

    def test_replacement_start_is_blocked_while_stopped_leader_lives(self):
        """Vorbedingung: Ein Auftrag läuft mit einem Ersatz-Führer, der auf
        SIGTERM nicht endet.

        Aktion: Den Abbruch im Hintergrund starten, während der Führer lebt
        einen Ersatzauftrag für dieselbe Sitzung versuchen, dann das Führerende
        melden und nach dem bestätigten Abbruch erneut starten.

        Erwartung: Der Ersatzstart wird während des laufenden Stopps mit
        ``ValueError`` ohne Spawn abgewiesen und der Auftrag bleibt ``running``.
        Nach dem bestätigten Ende gelingt der Ersatzstart.
        """
        proc = ControlledLeader(exit_on_terminate=False)
        self.procs.append(proc)
        job = vibe_chat.start_job(
            self.runtime, self.sid, "Hallo", popen=FakePopen(proc)
        )
        self.assertEqual("running", job["state"], job)
        results = {}
        with mock.patch.object(vibe_chat, "STOP_GRACE", 2.0):
            worker = threading.Thread(
                target=lambda: results.setdefault("view", vibe_chat.cancel_job(self.sid)),
                daemon=True,
            )
            worker.start()
            self.assertTrue(proc.terminated.wait(5))
            retry_spawn = FakePopen(FakeProcess())
            with self.assertRaises(ValueError):
                vibe_chat.start_job(
                    self.runtime, self.sid, "Hallo", popen=retry_spawn
                )
            self.assertEqual(
                [], retry_spawn.calls, "Trotz lebendem Altführer wurde gestartet"
            )
            during = vibe_chat.job_view(self.runtime, self.sid)
            self.assertIsNotNone(during)
            self.assertEqual("running", during["state"], during)
            self.assertNotEqual("job.cancelled", during.get("code"), during)
            proc.finish(0)
            worker.join(5)
            self.assertFalse(worker.is_alive(), "cancel_job kehrte nicht zurück")
            view = results.get("view")
            self.assertIsNotNone(view)
            self.assertEqual("cancelled", view["state"], view)
            self.assertEqual("job.cancelled", view["code"], view)

            new_spawn = FakePopen(FakeProcess())
            new_job = vibe_chat.start_job(
                self.runtime, self.sid, "Hallo", popen=new_spawn
            )
            self.assertEqual(
                1, len(new_spawn.calls), "Der Ersatzstart wurde nicht ausgeführt"
            )
            self.assertNotEqual(job["id"], new_job["id"])
            self.wait_state("done")

    def test_spawn_uses_new_session_without_job_token(self):
        """Vorbedingung: Ein Auftrag startet mit dem Ersatz-Spawn.

        Aktion: Die an ``Popen`` übergebenen Argumente und die Umgebung lesen.

        Erwartung: ``start_new_session=True`` wird übergeben, und weder
        Argumente noch Umgebung enthalten ``VIBE_CHAT_JOB_TOKEN``.
        """
        _job, _proc, spawn = self.start()
        self.wait_state("done")
        call = spawn.calls[0]
        kwargs = call["kwargs"]
        self.assertIs(True, kwargs.get("start_new_session"), kwargs)
        env = kwargs.get("env")
        if env is not None:
            self.assertIsInstance(env, dict, kwargs)
            self.assertNotIn("VIBE_CHAT_JOB_TOKEN", env)
        self.assertNotIn("VIBE_CHAT_JOB_TOKEN", json.dumps(call["argv"]))
        self.assertNotIn("VIBE_CHAT_JOB_TOKEN", json.dumps(kwargs))

    def test_persisted_job_writes_schema_version_2_and_exact_fields(self):
        """Vorbedingung: Ein Auftrag startet und endet mit dem Ersatz-Spawn.

        Aktion: Die persistierte Auftragsdatei lesen.

        Erwartung: Die Datei trägt genau die Felder des Schemas v2 samt
        ``schema_version=2``; die entfernten Felder ``agent_tree`` und
        ``job_token`` werden nicht geschrieben.
        """
        _job, _proc, _spawn = self.start()
        self.wait_state("done")
        data = self.wait_persisted("done", "")
        expected = {
            "schema_version",
            "id",
            "chat",
            "state",
            "session",
            "message",
            "code",
            "params",
            "timeout",
            "timeout_source",
            "started",
            "ended",
            "generation",
            "owner_pid",
            "owner_instance",
            "agent_pid",
            "agent_pgid",
            "progress",
            "stop_reason",
        }
        self.assertEqual(
            expected,
            set(data),
            "Persistierte Felder entsprechen nicht dem Schema v2: " + repr(data),
        )
        self.assertEqual(2, data.get("schema_version"), data)
        self.assertNotIn("agent_tree", data, data)
        self.assertNotIn("job_token", data, data)

    @unittest.skipUnless(
        bwrap_unshare_pid_available(),
        "bwrap mit --unshare-pid/--die-with-parent nicht verfügbar "
        "(Namespaces gesperrt oder bwrap fehlt)",
    )
    def test_cancel_ends_bwrap_pid_namespace_and_inner_child(self):
        """Vorbedingung: Ein echter bwrap-Führer startet mit
        ``--unshare-pid --die-with-parent --new-session`` einen inneren
        Prozess, der ein SIGTERM-trotzendes Kind startet; das Kind hält eine
        exklusive Dateisperre und schreibt seine PID.

        Aktion: Den Auftrag über ``start_job`` mit gepatchtem ``_command``
        starten, die Sperre des Kindes prüfen und ``cancel_job`` aufrufen.

        Erwartung: Der Führer ist beendet, das innere Kind ist fort (die
        Dateisperre ist freigegeben) und der Auftrag endet
        ``cancelled``/``job.cancelled``.
        """
        import fcntl

        bwrap = shutil.which("bwrap")
        workdir = Path(self.tmp.name)
        pid_file = workdir / "inner.pid"
        ready_file = workdir / "inner.ready"
        lock_file = workdir / "inner.lock"
        child_code = (
            "import fcntl, os, pathlib, signal, sys, time\n"
            "signal.signal(signal.SIGTERM, signal.SIG_IGN)\n"
            "handle = open(sys.argv[1], 'a+')\n"
            "fcntl.flock(handle.fileno(), fcntl.LOCK_EX)\n"
            "pathlib.Path(sys.argv[2]).write_text(str(os.getpid()))\n"
            "pathlib.Path(sys.argv[3]).write_text('ready')\n"
            "while True:\n"
            "    time.sleep(1)\n"
        )
        leader_script = (
            "import pathlib, subprocess, sys, time\n"
            "child_code = " + repr(child_code) + "\n"
            "child = subprocess.Popen(\n"
            "    [sys.executable, '-c', child_code, sys.argv[1], sys.argv[2], "
            "sys.argv[3]],\n"
            "    stdout=subprocess.DEVNULL,\n"
            "    stderr=subprocess.DEVNULL,\n"
            ")\n"
            "while True:\n"
            "    time.sleep(1)\n"
        )
        argv = [
            bwrap,
            "--unshare-pid",
            "--die-with-parent",
            "--new-session",
            "--ro-bind",
            "/",
            "/",
            "--dev",
            "/dev",
            "--proc",
            "/proc",
            "--bind",
            str(workdir),
            str(workdir),
            sys.executable,
            "-c",
            leader_script,
            str(lock_file),
            str(pid_file),
            str(ready_file),
        ]
        spawned = []

        def popen(spawn_argv, **kwargs):
            proc = subprocess.Popen(spawn_argv, **kwargs)
            spawned.append(proc)
            self.track_real_process(proc)
            return proc

        with (
            mock.patch.object(vibe_chat, "_command", return_value=argv),
            mock.patch.object(vibe_chat, "STOP_GRACE", 2.0),
        ):
            job = vibe_chat.start_job(
                self.runtime, self.sid, "Hallo", popen=popen
            )
            self.assertEqual("running", job["state"], job)
            deadline = time.time() + 10
            while time.time() < deadline and not ready_file.exists():
                time.sleep(0.01)
            self.assertTrue(
                ready_file.exists(),
                "Das Kind im PID-Namespace wurde nicht bereit",
            )
            inner_pid = int(pid_file.read_text(encoding="utf-8"))
            self.assertGreater(inner_pid, 0)

            probe = open(lock_file, "a+")
            self.addCleanup(probe.close)
            with self.assertRaises(
                BlockingIOError,
                msg="Die Dateisperre des inneren Kindes war vor dem Abbruch nicht gehalten",
            ):
                fcntl.flock(probe.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)

            view = vibe_chat.cancel_job(self.sid)
            self.assertEqual("cancelled", view["state"], view)
            self.assertEqual("job.cancelled", view["code"], view)
            self.assertEqual(1, len(spawned))
            self.assertIsNotNone(
                spawned[0].poll(), "Der bwrap-Führer lief nach dem Abbruch weiter"
            )
            deadline = time.time() + 5
            released = False
            while time.time() < deadline:
                try:
                    fcntl.flock(probe.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                except BlockingIOError:
                    time.sleep(0.01)
                else:
                    released = True
                    break
            self.assertTrue(
                released,
                "Das Kind im PID-Namespace hielt die Sperre nach dem Abbruch noch",
            )

    @unittest.skipUnless(
        os.name == "posix" and hasattr(os, "killpg") and Path("/proc").is_dir(),
        "Prozessgruppen und Zombie-Prüfung brauchen POSIX mit /proc",
    )
    def test_cancel_empties_the_unsandboxed_job_process_group(self):
        """Vorbedingung: Ein unsandboxed Job (``VIBE_ASSISTANT_SANDBOX=off``)
        startet über ``start_job`` mit echtem Popen in einer neuen Session; der
        Führer startet ein Kind in derselben Prozessgruppe, das SIGTERM
        ignoriert.

        Aktion: ``cancel_job`` für die Sitzung aufrufen.

        Erwartung: Der Auftrag endet ``cancelled``/``job.cancelled``, der Führer
        ist beendet und geerntet, und die Prozessgruppe des Führers existiert
        nicht mehr (``os.killpg(pgid, 0)`` schlägt fehl, es gibt weder lebende
        noch zombige Mitglieder). Das Aufräumen tötet die gesamte Gruppe auch
        im roten Fall.
        """
        spawn, _calls, spawned, _ready, child_pid_file = (
            self.spawn_session_with_grandchild()
        )
        job = vibe_chat.start_job(self.runtime, self.sid, "Hallo", popen=spawn)
        self.assertEqual("running", job["state"], job)
        leader = spawned[0]
        grandchild = int(child_pid_file.read_text(encoding="utf-8"))
        pgid = os.getpgid(leader.pid)
        self.assertEqual(
            leader.pid,
            pgid,
            "Der Führer ist nicht Gruppenführer seiner neuen Session",
        )
        self.assertEqual(
            pgid,
            os.getpgid(grandchild),
            "Das Enkelkind verließ die Prozessgruppe des Führers",
        )
        self.assertNotEqual(
            os.getpgid(0),
            pgid,
            "Die Job-Gruppe darf nicht die Gruppe des Testprozesses sein",
        )
        self.assertTrue(self.pid_alive(grandchild), "Das Enkelkind lebte nicht")

        def cleanup_group():
            try:
                os.killpg(pgid, signal.SIGKILL)
            except OSError:
                pass
            try:
                os.waitpid(grandchild, os.WNOHANG)
            except (ChildProcessError, OSError):
                pass

        self.addCleanup(cleanup_group)

        view = vibe_chat.cancel_job(self.sid)

        self.assertEqual("cancelled", view["state"], view)
        self.assertEqual("job.cancelled", view["code"], view)
        self.assertIsNotNone(
            leader.poll(),
            "Der Führer des unsandboxed Jobs lief nach dem Abbruch weiter",
        )
        self.assertFalse(
            self.group_alive(pgid),
            "Die Prozessgruppe des unsandboxed Jobs blieb nach dem Abbruch bestehen",
        )

    def test_late_session_capture_cannot_complete_after_cancel_returned(self):
        """Vorbedingung: Der Monitor hat ein Session-Ereignis gelesen und ist
        im Schreiben der opencode-Session pausiert; der Abbruch wird parallel
        ausgelöst.

        Aktion: Pausierten Schreibvorgang freigeben, sobald der Abbruch fertig
        ist oder kurz gewartet wurde, und die Ereignisreihenfolge prüfen.

        Erwartung: Der Session-Schreibvorgang ist abgeschlossen, bevor
        ``cancel_job`` zurückkehrt; es gibt keinen Schreibabschluss nach dem
        Abbruch-Rückkehrzeitpunkt.
        """
        session_line = json.dumps({"sessionID": "ses_spaet"}) + "\n"
        proc = FakeProcess(lines=[session_line], block=True)
        self.procs.append(proc)
        entered = threading.Event()
        release = threading.Event()
        written = threading.Event()
        events = []
        real_set = vibe_chat.set_opencode_session

        def cleanup_paused_write():
            release.set()
            written.wait(2)

        self.addCleanup(cleanup_paused_write)

        def paused_set(runtime, sid, oc_sid):
            events.append("session_write_start")
            entered.set()
            release.wait(10)
            real_set(runtime, sid, oc_sid)
            events.append("session_write_done")
            written.set()

        with mock.patch.object(
            vibe_chat, "set_opencode_session", side_effect=paused_set
        ):
            job = vibe_chat.start_job(
                self.runtime, self.sid, "Hallo", popen=FakePopen(proc)
            )
            self.assertEqual("running", job["state"], job)
            self.assertTrue(
                entered.wait(5), "Der Session-Schreibvorgang wurde nicht erreicht"
            )
            cancel_result = {}
            cancel_finished = threading.Event()

            def run_cancel():
                try:
                    cancel_result["view"] = vibe_chat.cancel_job(self.sid)
                except BaseException as error:  # noqa: BLE001 - im Test sichtbar
                    cancel_result["error"] = error
                finally:
                    events.append("cancel_return")
                    cancel_finished.set()

            worker = threading.Thread(target=run_cancel, daemon=True)
            worker.start()
            cancel_finished.wait(0.2)
            release.set()
            worker.join(5)
            self.assertTrue(
                written.wait(5), "Der Session-Schreibvorgang wurde nicht beendet"
            )
            self.assertFalse(worker.is_alive(), "cancel_job kehrte nicht zurück")

        self.assertNotIn("error", cancel_result, cancel_result)
        view = cancel_result.get("view")
        self.assertIsNotNone(view)
        self.assertEqual("cancelled", view["state"], view)
        self.assertIn("session_write_start", events, events)
        self.assertIn("session_write_done", events, events)
        self.assertIn("cancel_return", events, events)
        self.assertLess(
            events.index("session_write_done"),
            events.index("cancel_return"),
            "Der pausierte Session-Schreibvorgang schloss erst nach cancel_job: "
            + repr(events),
        )

    def test_non_posix_fake_process_without_pid_still_cancels(self):
        """Vorbedingung: Ein Ersatzprozess ohne PID blockiert; ``os.name`` ist
        auf einen Nicht-POSIX-Wert gesetzt.

        Aktion: ``cancel_job`` aufrufen.

        Erwartung: Handle-basierte Ersatzprozesse ohne echte PID bleiben
        abbrechbar und enden terminal ``cancelled``/``job.cancelled``.
        """
        proc = FakeProcess(block=True)
        self.procs.append(proc)
        with mock.patch.object(vibe_chat.os, "name", "nt"):
            job = vibe_chat.start_job(
                self.runtime, self.sid, "Hallo",
                popen=FakePopen(proc),
            )
            self.assertEqual("running", job["state"], job)
            view = vibe_chat.cancel_job(self.sid)
        self.assertTrue(proc.terminated.is_set(), "Der Ersatzprozess wurde nicht beendet")
        self.assertEqual("cancelled", view["state"], view)
        self.assertEqual("job.cancelled", view["code"], view)

    def test_start_job_exposes_default_timeout_started_and_progress(self):
        """Vorbedingung: kein ``VIBE_CHAT_TIMEOUT`` in der Umgebung.

        Aktion: Einen blockierenden Auftrag starten und Startantwort,
        ``job_view`` sowie die Auftragsdatei lesen.

        Erwartung: ``timeout`` ist der Default 300, ``timeout_source`` ist
        ``default``, ``started`` ist eine Startzeit und ``progress`` ist
        ``None``; dieselben Werte stehen in der öffentlichen Sicht und in der
        persistierten Datei.
        """
        self.reset_job_files()
        job, _proc, _spawn = self.start(block=True)
        view = self.wait_state("running")

        for label, snapshot in (("start", job), ("view", view)):
            with self.subTest(snapshot=label):
                self.assertAlmostEqual(300.0, float(snapshot["timeout"]))
                self.assertEqual("default", snapshot["timeout_source"])
                self.assertIsInstance(snapshot["started"], (int, float))
                self.assertGreater(snapshot["started"], 0)
                self.assertIsNone(snapshot["progress"])

        data = self.wait_persisted("running", "")
        self.assertAlmostEqual(300.0, float(data["timeout"]))
        self.assertEqual("default", data["timeout_source"])
        self.assertGreater(data["started"], 0)
        self.assertIsNone(data["progress"])
        vibe_chat.cancel_job(self.sid)
        self.wait_state("cancelled")

    def test_timeout_precedence_prefers_argument_over_env_over_default(self):
        """Vorbedingung: ``JOB_TIMEOUT`` ist der Default; die Umgebung und ein
        explizites Argument werden variiert.

        Aktion: Je Fall einen blockierenden Auftrag starten und Timeout samt
        Herkunft in Startantwort, Sicht und Datei prüfen.

        Erwartung: Explizites ``timeout=`` schlägt ein gültiges
        ``VIBE_CHAT_TIMEOUT``, das gültige Umgebungslimit schlägt den Default.
        Ein explizites Argument behält seine Untergrenze (``max(0.05, ...)``).
        """
        cases = (
            ("default", None, None, 300.0, "default"),
            ("env", "7.5", None, 7.5, "env"),
            ("env and argument", "7.5", 3, 3.0, "argument"),
            ("argument", None, 3, 3.0, "argument"),
        )
        for label, env_value, argument, expected, source in cases:
            with self.subTest(case=label):
                self.reset_job_files()
                with mock.patch.dict(os.environ, {}):
                    if env_value is None:
                        os.environ.pop("VIBE_CHAT_TIMEOUT", None)
                    else:
                        os.environ["VIBE_CHAT_TIMEOUT"] = env_value
                    proc = FakeProcess(block=True)
                    self.procs.append(proc)
                    spawn = FakePopen(proc)
                    kwargs = {} if argument is None else {"timeout": argument}
                    job = vibe_chat.start_job(
                        self.runtime, self.sid, "Hallo", popen=spawn, **kwargs
                    )
                view = self.wait_state("running")
                for where, snapshot in (("start", job), ("view", view)):
                    with self.subTest(case=label, where=where):
                        self.assertAlmostEqual(expected, float(snapshot["timeout"]))
                        self.assertEqual(source, snapshot["timeout_source"])
                data = self.wait_persisted("running", "")
                self.assertAlmostEqual(expected, float(data["timeout"]))
                self.assertEqual(source, data["timeout_source"])
                vibe_chat.cancel_job(self.sid)
                self.wait_state("cancelled")

    def test_explicit_timeout_keeps_its_minimum_normalization(self):
        """Vorbedingung: ``VIBE_CHAT_TIMEOUT`` ist gültig gesetzt.

        Aktion: Auftrag mit explizitem ``timeout=0`` starten.

        Erwartung: Das explizite Argument hat Vorrang und wird wie bisher auf
        mindestens 0,05 s normalisiert; die Herkunft ist ``argument``.
        """
        self.reset_job_files()
        proc = FakeProcess()
        self.procs.append(proc)
        with mock.patch.dict(os.environ, {"VIBE_CHAT_TIMEOUT": "7.5"}):
            job = vibe_chat.start_job(
                self.runtime, self.sid, "Hallo",
                popen=FakePopen(proc), timeout=0,
            )
        self.assertAlmostEqual(0.05, float(job["timeout"]))
        self.assertEqual("argument", job["timeout_source"])
        self.wait_state("done")

    def test_invalid_env_timeout_falls_back_to_the_safe_default(self):
        """Vorbedingung: ``JOB_TIMEOUT`` ist kurz gepatcht; ``VIBE_CHAT_TIMEOUT``
        trägt einen ungültigen, deaktivierenden Wert.

        Aktion: Je Wert einen blockierenden Auftrag starten und das
        Schutzlimit abwarten.

        Erwartung: Der Umgebungswert wird ignoriert; der Auftrag übernimmt den
        Default (``timeout_source=default``) und endet weiterhin schützend mit
        ``error``/``job.timeout``. Die Umgebung darf das Limit nicht abschalten.
        """
        invalid = ("", "   ", "0", "0.0", "-1", "-0.5", "abc", "nan", "inf",
                   "-inf", "infinity", "1e999")
        for value in invalid:
            with self.subTest(value=value):
                self.reset_job_files()
                with mock.patch.object(vibe_chat, "JOB_TIMEOUT", 0.2), \
                        mock.patch.dict(
                            os.environ, {"VIBE_CHAT_TIMEOUT": value}
                        ):
                    job, proc, _spawn = self.start(block=True)
                self.assertAlmostEqual(0.2, float(job["timeout"]))
                self.assertEqual("default", job["timeout_source"])
                view = self.wait_job("error", "job.timeout")
                self.assertAlmostEqual(0.2, float(view["timeout"]))
                self.assertEqual("default", view["timeout_source"])
                self.assertTrue(
                    proc.terminated.is_set(),
                    "Der Prozess wurde trotz Schutzlimit nicht beendet",
                )
                data = self.wait_persisted("error", "job.timeout")
                self.assertEqual("default", data["timeout_source"])
                self.reset_job_files()

    def test_configured_timeout_above_default_keeps_the_job_running(self):
        """Vorbedingung: ``JOB_TIMEOUT`` ist kurz gepatcht (0.2 s), aber ein
        längerer Wert kommt aus Umgebung bzw. explizitem Argument.

        Aktion: Auftrag starten, länger als der Default warten, Sicht prüfen
        und anschließend abbrechen.

        Erwartung: Der konfigurierte längere Wert gilt; der Auftrag läuft nach
        Ablauf des Defaults weiter und wird nicht fälschlich ``job.timeout``.
        """
        cases = (
            ("env", "5", None, "env"),
            ("argument", None, 5, "argument"),
        )
        for label, env_value, argument, source in cases:
            with self.subTest(case=label):
                self.reset_job_files()
                with mock.patch.object(vibe_chat, "JOB_TIMEOUT", 0.2), \
                        mock.patch.dict(os.environ, {}):
                    if env_value is None:
                        os.environ.pop("VIBE_CHAT_TIMEOUT", None)
                    else:
                        os.environ["VIBE_CHAT_TIMEOUT"] = env_value
                    proc = FakeProcess(block=True)
                    self.procs.append(proc)
                    spawn = FakePopen(proc)
                    kwargs = {} if argument is None else {"timeout": argument}
                    job = vibe_chat.start_job(
                        self.runtime, self.sid, "Hallo", popen=spawn, **kwargs
                    )
                self.assertEqual(source, job["timeout_source"])
                time.sleep(0.5)
                view = vibe_chat.job_view(self.runtime, self.sid)
                self.assertEqual("running", view["state"], view)
                self.assertNotEqual("job.timeout", view.get("code"), view)
                self.assertFalse(proc.terminated.is_set(), view)
                vibe_chat.cancel_job(self.sid)
                self.wait_state("cancelled")

    def test_env_timeout_is_enforced_by_the_watchdog(self):
        """Vorbedingung: ``VIBE_CHAT_TIMEOUT`` ist kurz, der Default lang.

        Aktion: Blockierenden Auftrag starten und das Umgebungslimit abwarten.

        Erwartung: Der Auftrag endet durch das konfigurierte Limit mit
        ``error``/``job.timeout``, Parametern ``seconds=0.2`` und
        ``timeout_source=env``; der Prozess wird beendet.
        """
        self.reset_job_files()
        with mock.patch.object(vibe_chat, "JOB_TIMEOUT", 50), \
                mock.patch.dict(os.environ, {"VIBE_CHAT_TIMEOUT": "0.2"}):
            job, proc, _spawn = self.start(block=True)
        self.assertAlmostEqual(0.2, float(job["timeout"]))
        self.assertEqual("env", job["timeout_source"])
        view = self.wait_job("error", "job.timeout")
        self.assertAlmostEqual(0.2, float(view["timeout"]))
        self.assertEqual("env", view["timeout_source"])
        self.assertIn("0.2", json.dumps(view["params"]))
        self.assertTrue(proc.terminated.is_set())
        data = self.wait_persisted("error", "job.timeout")
        self.assertEqual("env", data["timeout_source"])

    def test_tool_progress_exposes_only_normalized_tool_name_and_timestamp(self):
        """Vorbedingung: Ein laufender Auftrag liefert ein Werkzeug-Ereignis
        mit weißem Werkzeugnamen und sensiblen Argumenten/Ergebnissen.

        Aktion: Auftrag starten, Fortschritt in Sicht und Auftragsdatei
        abwarten.

        Erwartung: ``progress`` trägt genau ``tool`` (Whitespace normalisiert)
        und ``at`` (Epoch-Sekunden). Argumente, Beschreibung, Pfad und
        Ergebnis tauchen weder in der Sicht noch in der Datei auf.
        """
        secret_args = "GEHEIMES-KOMMANDO-GH473"
        secret_desc = "GEHEIME-BESCHREIBUNG-GH473"
        secret_path = "/geheimer/pfad/GH473"
        secret_result = "GEHEIMES-ERGEBNIS-GH473"
        tool_event = {
            "type": "tool_use",
            "part": {
                "tool": "  bash \n  --dry-run  ",
                "state": {
                    "status": "completed",
                    "input": {
                        "command": secret_args,
                        "description": secret_desc,
                        "filePath": secret_path,
                    },
                },
                "result": secret_result,
            },
        }
        self.reset_job_files()
        _job, _proc, _spawn = self.start(
            lines=[json.dumps(tool_event, ensure_ascii=False) + "\n"],
            block=True,
        )
        view = self.wait_progress("bash --dry-run")
        progress = view["progress"]
        self.assertEqual(
            {"tool", "at"}, set(progress),
            "Fortschritt enthält mehr als Werkzeugname und Zeitpunkt",
        )
        self.assertEqual("bash --dry-run", progress["tool"])
        self.assertIsInstance(progress["at"], (int, float))
        self.assertGreater(progress["at"], 0)
        self.assertLessEqual(abs(time.time() - progress["at"]), 5)
        self.assertEqual("default", view["timeout_source"])
        self.assertAlmostEqual(300.0, float(view["timeout"]))
        self.assertIn("started", view)
        view_text = json.dumps(view, ensure_ascii=False)
        for secret in (
            secret_args, secret_desc, secret_path, secret_result
        ):
            self.assertNotIn(secret, view_text)

        data = self.wait_persisted_progress("bash --dry-run")
        self.assertEqual("bash --dry-run", data["progress"]["tool"])
        self.assertIsInstance(data["progress"]["at"], (int, float))
        file_text = self.job_file().read_text(encoding="utf-8")
        for secret in (
            secret_args, secret_desc, secret_path, secret_result
        ):
            self.assertNotIn(secret, file_text)
        self.assertEqual("default", data["timeout_source"])
        self.assertIn("started", data)
        vibe_chat.cancel_job(self.sid)
        self.wait_state("cancelled")

    def test_tool_progress_ignores_non_string_tool_names_and_never_leaks_data(self):
        """Vorbedingung: Werkzeug-Ereignisse mit Objekt-, Array-, Zahlen- und
        Boolean-Werten in ``part.tool``/``part.name`` samt verschachtelten
        Sentinels.

        Aktion: Je Fall einen laufenden Auftrag starten und Fortschritt, Sicht
        sowie Auftragsdatei prüfen.

        Erwartung: Nicht-String-Werte werden nie in einen Namen umgewandelt;
        ein gültiger String im jeweils anderen Feld wird genutzt, sonst steht
        ``?``. Keine Sentinels aus den strukturierten Werten erscheinen im
        Fortschritt, der Sicht oder der Datei.
        """
        secret_dict = "GEHEIM-STRUKT-TOOL-GH473"
        secret_list = "GEHEIM-LISTE-TOOL-GH473"
        secret_bool = "GEHEIM-BOOL-TOOL-GH473"
        secret_number = "GEHEIM-ZAHL-TOOL-GH473"
        cases = (
            (
                "part.tool dict",
                {
                    "tool": {"input": {"command": secret_dict}},
                    "state": {"input": {"command": secret_dict}},
                },
                "?",
                (secret_dict,),
            ),
            (
                "part.name list",
                {"name": ["bash", secret_list]},
                "?",
                (secret_list,),
            ),
            (
                "part.tool number with string name",
                {"tool": 123, "name": "read"},
                "read",
                (),
            ),
            (
                "part.tool bool with dict name",
                {"tool": True, "name": {"nested": secret_bool}},
                "?",
                (secret_bool,),
            ),
            (
                "part.name number",
                {"name": 4.5},
                "?",
                (),
            ),
            (
                "non-string fallback to string name",
                {"tool": ["x"], "name": "  edit   file  "},
                "edit file",
                (),
            ),
        )
        for label, part, expected, secrets in cases:
            with self.subTest(case=label):
                self.reset_job_files()
                event = {"type": "tool_use", "part": part}
                _job, _proc, _spawn = self.start(
                    lines=[json.dumps(event, ensure_ascii=False) + "\n"],
                    block=True,
                )
                view = self.wait_progress(
                    lambda progress: bool(progress.get("tool"))
                )
                progress = view["progress"]
                for secret in secrets:
                    self.assertNotIn(
                        secret,
                        json.dumps(progress, ensure_ascii=False),
                        "Strukturierter Werkzeugwert wurde in den Fortschritt "
                        "übernommen: " + repr(progress),
                    )
                self.assertEqual(expected, progress["tool"], view)
                self.assertEqual(
                    {"tool", "at"}, set(progress),
                    "Fortschritt enthält mehr als Werkzeugname und Zeitpunkt",
                )
                view_text = json.dumps(view, ensure_ascii=False)
                for secret in secrets:
                    self.assertNotIn(secret, view_text)
                data = self.wait_persisted_progress(expected)
                file_text = self.job_file().read_text(encoding="utf-8")
                for secret in secrets:
                    self.assertNotIn(secret, file_text)
                    self.assertNotIn(secret, json.dumps(data, ensure_ascii=False))
                vibe_chat.cancel_job(self.sid)
                self.wait_state("cancelled")

    def test_tool_progress_uses_name_fallback_and_truncates_long_names(self):
        """Vorbedingung: Werkzeug-Ereignisse mit ``part.name``, ohne Namen und
        mit überlangem Namen.

        Aktion: Je Fall einen laufenden Auftrag starten und den Fortschritt
        prüfen.

        Erwartung: ``part.name`` wird ebenso normalisiert übernommen; fehlt
        jeder Name, steht ``?``; ein langer Name wird defensiv auf höchstens
        80 Zeichen gekürzt.
        """
        long_name = "x" * 120
        cases = (
            (
                "part.name",
                {"type": "tool_use", "part": {"name": "  web   search  "}},
                "web search",
            ),
            (
                "fallback",
                {"type": "tool_use", "part": {"state": {"status": "running"}}},
                "?",
            ),
            (
                "long",
                {"type": "tool_use", "part": {"tool": long_name}},
                lambda progress: (
                    isinstance(progress.get("tool"), str)
                    and 0 < len(progress["tool"]) <= 80
                    and progress["tool"].startswith("x" * 40)
                ),
            ),
        )
        for label, event, expected in cases:
            with self.subTest(case=label):
                self.reset_job_files()
                _job, _proc, _spawn = self.start(
                    lines=[json.dumps(event, ensure_ascii=False) + "\n"],
                    block=True,
                )
                view = self.wait_progress(expected)
                tool = view["progress"]["tool"]
                self.assertIsInstance(tool, str)
                self.assertLessEqual(len(tool), 80)
                self.assertNotIn("\n", tool)
                self.assertNotIn("  ", tool)
                vibe_chat.cancel_job(self.sid)
                self.wait_state("cancelled")

    def test_terminal_states_are_persisted_and_readable_after_clearing_the_map(self):
        """Vorbedingung: Ersatzprozesse für Timeout, Exit, Prozessfehler und
        Abbruch; der lokale Auftragsspeicher ist danach verworfen.

        Aktion: Je Endzustand einen Auftrag bis zum Abschluss fahren, die
        Auftragsdatei unter ``<runtime>/chat/jobs/<sid>.json`` lesen und
        anschließend ``JOBS`` leeren.

        Erwartung: Jede Auftragsdatei trägt Kennung, Chat-ID, Zustand,
        Sitzung, Meldung, Code, Parameter, Timeout und Zeitpunkte (ohne
        Prozessobjekt) und ist auf rechtefähigen Dateisystemen 0600. Nach dem
        Leeren der Map liefert ``job_view(runtime, sid)`` denselben
        Endzustand samt Code und Parametern.
        """
        cases = (
            ("timeout", "error", "job.timeout", {"seconds": "0.2"}),
            ("exit", "error", "job.exit", {"code": "2"}),
            ("failed", "error", "job.failed", {"detail": "kaputt"}),
            ("cancelled", "cancelled", "job.cancelled", {}),
        )
        for label, state, code, params in cases:
            with self.subTest(end="job." + label):
                vibe_chat.JOBS.clear()
                self.job_file().unlink(missing_ok=True)
                expected_session = ""
                if code == "job.timeout":
                    with mock.patch.object(vibe_chat, "JOB_TIMEOUT", 0.2):
                        _job, proc, _spawn = self.start(block=True)
                    view = self.wait_job(state, code)
                    self.assertTrue(
                        proc.terminated.is_set(), "Der Prozess wurde nicht beendet"
                    )
                elif code == "job.exit":
                    expected_session = "ses_ende"
                    lines = [
                        json.dumps(
                            {"type": "session", "sessionID": expected_session}
                        )
                        + "\n"
                    ]
                    _job, _proc, _spawn = self.start(lines=lines, code=2)
                    view = self.wait_job(state, code)
                elif code == "job.failed":
                    proc = BrokenProcess()
                    self.procs.append(proc)
                    vibe_chat.start_job(
                        self.runtime, self.sid, "Hallo", popen=FakePopen(proc)
                    )
                    view = self.wait_job(state, code)
                else:
                    _job, _proc, _spawn = self.start(block=True)
                    self.wait_state("running")
                    vibe_chat.cancel_job(self.sid)
                    view = self.wait_job(state, code)

                self.assertEqual(state, view["state"])
                self.assertEqual(code, view["code"])
                self.assertEqual(params, view["params"])
                self.assertTrue(view["message"], "Der Endzustand hat keine Meldung")
                self.assertEqual(expected_session, view["session"])

                data = self.wait_persisted(state, code)
                for field in (
                    "schema_version",
                    "id",
                    "chat",
                    "state",
                    "session",
                    "message",
                    "code",
                    "params",
                    "timeout",
                    "timeout_source",
                    "started",
                    "ended",
                    "generation",
                    "owner_pid",
                    "owner_instance",
                    "agent_pid",
                    "agent_pgid",
                    "progress",
                    "stop_reason",
                ):
                    self.assertIn(field, data, "Feld fehlt in der Auftragsdatei: " + field)
                self.assertEqual("", data.get("stop_reason"), data)
                self.assertNotIn("proc", data, "Das Prozessobjekt wurde persistiert")
                self.assertEqual(2, data.get("schema_version"), data)
                self.assertEqual("default", data["timeout_source"])
                self.assertIsNone(data["progress"])
                self.assertIsInstance(data["generation"], int, "Generation ist keine Ganzzahl")
                self.assertGreaterEqual(data["generation"], 1, "Generation muss positiv sein")
                self.assertEqual(
                    os.getpid(),
                    data["owner_pid"],
                    "Der Besitzerprozess wurde nicht persistiert",
                )
                self.assertEqual(
                    vibe_chat.OWNER_INSTANCE,
                    data["owner_instance"],
                    "Die Besitzerinstanz wurde nicht persistiert",
                )
                self.assertIsInstance(
                    data["agent_pid"], int, "agent_pid ist keine Ganzzahl"
                )
                self.assertGreaterEqual(data["agent_pid"], 0, "agent_pid ist negativ")
                self.assertIsInstance(
                    data["agent_pgid"], int, "agent_pgid ist keine Ganzzahl"
                )
                self.assertGreaterEqual(data["agent_pgid"], 0, "agent_pgid ist negativ")
                self.assertEqual(view["id"], data["id"])
                self.assertEqual(self.sid, data["chat"])
                self.assertEqual(state, data["state"])
                self.assertEqual(code, data["code"])
                self.assertEqual(params, data["params"])
                self.assertEqual(view["message"], data["message"])
                self.assertEqual(expected_session, data["session"])
                self.assertAlmostEqual(
                    0.2 if code == "job.timeout" else float(vibe_chat.JOB_TIMEOUT),
                    float(data["timeout"]),
                )
                self.assertTrue(data["started"], "Startzeit fehlt")
                self.assertTrue(data["ended"], "Endzeit fehlt")
                if isinstance(data["started"], (int, float)) and isinstance(
                    data["ended"], (int, float)
                ):
                    self.assertGreaterEqual(data["ended"], data["started"])
                if self.modes:
                    self.assertEqual(
                        0o600,
                        stat.S_IMODE(self.job_file().stat().st_mode),
                        "Die Auftragsdatei ist nicht nur für den Eigentümer lesbar",
                    )

                vibe_chat.JOBS.clear()
                persisted = vibe_chat.job_view(self.runtime, self.sid)
                self.assertIsNotNone(
                    persisted, "Der Endzustand ging beim Verwerfen der Map verloren"
                )
                for field in (
                    "id",
                    "state",
                    "session",
                    "message",
                    "code",
                    "params",
                    "timeout",
                    "timeout_source",
                    "started",
                    "progress",
                ):
                    self.assertEqual(
                        view[field],
                        persisted.get(field),
                        "Abweichendes Feld nach Map-Wechsel: " + field,
                    )

    def test_spawn_failure_is_persisted_as_a_failed_job(self):
        """Vorbedingung: Der Prozessstart scheitert mit einem Betriebsfehler.

        Aktion: Auftrag starten und danach den lokalen Auftragsspeicher leeren.

        Erwartung: Der Auftrag endet als ``error`` mit Code ``job.failed`` und
        der Fehlermeldung; derselbe Endzustand ist aus der Auftragsdatei ohne
        lokale Map lesbar.
        """
        spawn = mock.Mock(side_effect=OSError("kein Start"))

        job = vibe_chat.start_job(self.runtime, self.sid, "Hallo", popen=spawn)

        self.assertEqual("error", job["state"])
        self.assertEqual("job.failed", job["code"])
        self.assertEqual({"detail": "kein Start"}, job["params"])
        self.assertTrue(job["message"])
        data = self.wait_persisted("error", "job.failed")
        self.assertEqual(job["id"], data["id"])
        self.assertEqual(self.sid, data["chat"])
        self.assertEqual({"detail": "kein Start"}, data["params"])
        self.assertIsInstance(data.get("generation"), int, data)
        self.assertGreaterEqual(data["generation"], 1, data)
        self.assertEqual(os.getpid(), data.get("owner_pid"), data)
        self.assertEqual(
            vibe_chat.OWNER_INSTANCE, data.get("owner_instance"), data
        )
        self.assertIsInstance(data.get("agent_pid"), int, data)
        self.assertGreaterEqual(data["agent_pid"], 0, data)
        self.assertIsInstance(data.get("agent_pgid"), int, data)
        self.assertGreaterEqual(data["agent_pgid"], 0, data)

        vibe_chat.JOBS.clear()
        persisted = vibe_chat.job_view(self.runtime, self.sid)
        self.assertIsNotNone(persisted)
        self.assertEqual("error", persisted["state"])
        self.assertEqual("job.failed", persisted["code"])
        self.assertEqual({"detail": "kein Start"}, persisted["params"])
        self.assertEqual(job["message"], persisted["message"])

    def test_running_job_state_is_persisted_for_a_second_process(self):
        """Vorbedingung: Ein blockierender Auftrag läuft; für die Sicht eines
        zweiten Prozesses hält ein fremder Prozess den Runtime-Lock.

        Aktion: Die Auftragsdatei lesen, mit geleerter Map ``job_view``
        abfragen und dazwischen den eigenen Runtime-Lock freigeben.

        Erwartung: Schon der laufende Zustand steht samt Kennung, Chat-ID,
        Timeout und Startzeit in der Datei; der fremde Runtime-Lock schützt
        den nicht-lokalen laufenden Auftrag, sodass er ohne lokale Map sichtbar
        bleibt.
        """
        _job, _proc, _spawn = self.start(block=True)
        view = self.wait_state("running")

        data = self.wait_persisted("running", "")
        self.assertEqual(view["id"], data["id"])
        self.assertEqual(self.sid, data["chat"])
        self.assertEqual("running", data["state"])
        self.assertTrue(data["started"])
        self.assertAlmostEqual(float(vibe_chat.JOB_TIMEOUT), float(data["timeout"]))
        self.assertIsInstance(data.get("generation"), int, data)
        self.assertGreaterEqual(data["generation"], 1, data)
        self.assertEqual(os.getpid(), data.get("owner_pid"), data)
        self.assertEqual(
            vibe_chat.OWNER_INSTANCE, data.get("owner_instance"), data
        )
        self.assertIsInstance(data.get("agent_pid"), int, data)
        self.assertGreaterEqual(data["agent_pid"], 0, data)
        self.assertIsInstance(data.get("agent_pgid"), int, data)
        self.assertGreaterEqual(data["agent_pgid"], 0, data)

        saved = dict(vibe_chat.JOBS)
        vibe_chat.JOBS.clear()
        self.release_runtime_lock()
        holder = self.start_foreign_lock_holder()
        try:
            other = vibe_chat.job_view(self.runtime, self.sid)
        finally:
            vibe_chat.JOBS.update(saved)
            if holder.poll() is None:
                holder.terminate()
                holder.wait(timeout=5)
        self.assertIsNotNone(other, "Der laufende Auftrag ist ohne lokale Map unsichtbar")
        self.assertEqual(view["id"], other["id"])
        self.assertEqual("running", other["state"])
        vibe_chat.cancel_job(self.sid)
        self.wait_persisted("cancelled", "job.cancelled")

    def test_newer_persisted_job_wins_over_a_stale_local_entry(self):
        """Vorbedingung: Ein älterer lokaler Auftrag (Generation 1) steht in
        ``JOBS``; die Auftragsdatei enthält einen neueren Auftrag (Generation 2)
        mit anderer Kennung und Endzustand.

        Aktion: ``job_view(runtime, sid)`` abfragen; danach die Generationen
        umkehren (lokaler Auftrag Generation 3, Datei Generation 2).

        Erwartung: Bei neuerer Datei gewinnt der persistierte Auftrag samt
        Zustand, Code und Parametern. Ist der lokale Auftrag neuer, bleibt er
        maßgeblich. So verdeckt ein veralteter Prozessspeicher keinen
        neueren Auftrag einer anderen Dashboard-Instanz.
        """
        self.local_job(
            job_id="cj_lokal",
            state="done",
            started=100.0,
            ended=105.0,
            generation=1,
        )
        self.write_job_file(
            job_id="cj_neu",
            state="error",
            code="job.exit",
            params={"code": "7"},
            message="Der Agent endete mit Fehler (Exit 7).",
            session="ses_neu",
            started=200.0,
            ended=205.0,
            generation=2,
            owner_pid=os.getpid(),
        )

        view = vibe_chat.job_view(self.runtime, self.sid)

        self.assertIsNotNone(view)
        self.assertEqual("cj_neu", view["id"])
        self.assertEqual("error", view["state"])
        self.assertEqual("job.exit", view["code"])
        self.assertEqual({"code": "7"}, view["params"])
        self.assertEqual("ses_neu", view["session"])

        self.local_job(
            job_id="cj_lokal",
            state="done",
            started=100.0,
            ended=105.0,
            generation=3,
        )
        self.write_job_file(
            job_id="cj_alt",
            state="done",
            code="",
            params={},
            message="",
            started=50.0,
            ended=55.0,
            generation=2,
            owner_pid=os.getpid(),
        )
        local = vibe_chat.job_view(self.runtime, self.sid)

        self.assertEqual("cj_lokal", local["id"], local)
        self.assertEqual("done", local["state"], local)

    def test_generation_beats_equal_timestamps_and_nonzero_ended(self):
        """Vorbedingung: Ein älterer lokaler Auftrag (Generation 1) endete mit
        Zeitstempel und Endzeit; die Datei enthält einen neueren laufenden
        Auftrag (Generation 2) mit identischem Start und ``ended=0``.

        Aktion: ``job_view`` abfragen; danach die Generationen umkehren, sodass
        der lokale Auftrag neuer ist und die Datei trotz höherer Endzeit älter
        bleibt.

        Erwartung: Die höhere Generation gewinnt unabhängig von gleichen
        Wanduhrzeiten und davon, dass der laufende neuere Auftrag noch keine
        Endzeit hat. Umgekehrt verliert eine ältere Datei auch mit größerem
        ``ended`` gegen den neueren lokalen Auftrag.
        """
        self.local_job(
            job_id="cj_alt",
            state="done",
            started=200.0,
            ended=500.5,
            generation=1,
        )
        self.write_job_file(
            job_id="cj_neu",
            state="running",
            code="",
            params={},
            message="",
            started=200.0,
            ended=0,
            generation=2,
            owner_pid=os.getpid(),
            owner_instance=vibe_chat.OWNER_INSTANCE,
            agent_pid=os.getpid(),
        )

        view = vibe_chat.job_view(self.runtime, self.sid)

        self.assertIsNotNone(view)
        self.assertEqual("cj_neu", view["id"])
        self.assertEqual("running", view["state"])

        self.local_job(
            job_id="cj_lokal",
            state="done",
            started=200.0,
            ended=105.0,
            generation=3,
        )
        self.write_job_file(
            job_id="cj_alt",
            state="error",
            code="job.exit",
            params={"code": "7"},
            message="Fehler",
            started=200.0,
            ended=999.0,
            generation=2,
            owner_pid=os.getpid(),
        )

        local = vibe_chat.job_view(self.runtime, self.sid)

        self.assertEqual("cj_lokal", local["id"], local)
        self.assertEqual("done", local["state"], local)

    def test_same_generation_orders_versions_by_ended_not_across_jobs(self):
        """Vorbedingung: Zuerst tragen lokaler und persistierter Auftrag
        dieselbe Kennung und Generation; der lokale ist ``running`` mit
        ``ended=0``, der persistierte ist terminal mit späterer Endzeit.
        Danach haben lokaler und persistierter Auftrag dieselbe Generation,
        aber verschiedene Kennungen; die Datei hat die weit größere Endzeit.

        Aktion: ``job_view`` jeweils abfragen.

        Erwartung: Bei gleicher Kennung und Generation gewinnt die spätere
        Endzeit (terminaler Zustand). Bei verschiedenen Kennungen darf
        ``ended`` nicht entscheiden; der lokale Auftrag bleibt maßgeblich.
        """
        self.local_job(
            job_id="cj_gleich",
            state="running",
            started=200.0,
            ended=0,
            generation=4,
        )
        self.write_job_file(
            job_id="cj_gleich",
            state="error",
            code="job.exit",
            params={"code": "2"},
            message="Der Agent endete mit Fehler (Exit 2).",
            started=200.0,
            ended=205.0,
            generation=4,
            owner_pid=os.getpid(),
        )

        view = vibe_chat.job_view(self.runtime, self.sid)

        self.assertEqual("cj_gleich", view["id"], view)
        self.assertEqual("error", view["state"], view)
        self.assertEqual("job.exit", view["code"], view)

        self.local_job(
            job_id="cj_lokal",
            state="done",
            started=200.0,
            ended=10.0,
            generation=5,
        )
        self.write_job_file(
            job_id="cj_fremd",
            state="error",
            code="job.exit",
            params={"code": "2"},
            message="Fehler",
            started=200.0,
            ended=999.0,
            generation=5,
            owner_pid=os.getpid(),
        )

        local = vibe_chat.job_view(self.runtime, self.sid)

        self.assertEqual("cj_lokal", local["id"], local)
        self.assertEqual("done", local["state"], local)

    def test_records_without_generation_default_to_zero(self):
        """Vorbedingung: Die Auftragsdatei ist ein Altbestand ohne
        ``generation``-Feld, aber mit späteren Zeitstempeln; der lokale
        Auftrag hat Generation 1 und ältere Zeitstempel.

        Aktion: ``job_view`` abfragen.

        Erwartung: Die fehlende Generation zählt als 0; der lokale Auftrag mit
        Generation 1 gewinnt, statt aus Zeitstempeln eine Generation
        abzuleiten.
        """
        self.write_job_file(
            job_id="cj_alt",
            state="error",
            code="job.exit",
            params={"code": "7"},
            message="Fehler",
            started=999.0,
            ended=1999.0,
            generation=0,
            owner_pid=os.getpid(),
        )
        data = json.loads(self.job_file().read_text(encoding="utf-8"))
        data.pop("generation", None)
        self.job_file().write_text(
            json.dumps(data, ensure_ascii=False, indent=1) + "\n",
            encoding="utf-8",
        )
        self.local_job(
            job_id="cj_lokal",
            state="done",
            started=100.0,
            ended=105.0,
            generation=1,
        )

        view = vibe_chat.job_view(self.runtime, self.sid)

        self.assertIsNotNone(view)
        self.assertEqual("cj_lokal", view["id"], view)
        self.assertEqual("done", view["state"], view)

    def test_clock_regression_keeps_generation_monotonic(self):
        """Vorbedingung: Zwei Aufträge nacheinander; die gemockte Wanduhr
        liefert beim zweiten Start eine kleinere Zeit als beim ersten.

        Aktion: Ersten Auftrag abschließen, zweiten mit blockierendem Prozess
        starten, dann ``job_view`` abfragen und einen dritten Start versuchen.

        Erwartung: Die Generation des zweiten Auftrags ist größer; ``job_view``
        und der Startschutz sehen den zweiten (laufenden) Auftrag und nicht den
        ersten. Der dritte Start wird abgelehnt und spawnt nicht.
        """
        now = time.time()
        with mock.patch.object(vibe_chat.time, "time", return_value=now):
            first, _first_proc, _first_spawn = self.start()
        self.wait_state("done")
        first_data = self.wait_persisted("done", "")
        self.assertIsInstance(first_data.get("generation"), int, first_data)
        self.assertGreaterEqual(first_data["generation"], 1, first_data)

        with mock.patch.object(vibe_chat.time, "time", return_value=now - 50.0):
            second, _second_proc, _second_spawn = self.start(block=True)
        running = self.wait_persisted("running", "")

        self.assertNotEqual(first["id"], second["id"])
        self.assertEqual(second["id"], running["id"], running)
        self.assertGreater(
            running["generation"],
            first_data["generation"],
            "Die Generation muss trotz rückwärts laufender Uhr steigen",
        )
        self.assertLess(
            running["started"],
            first_data["started"],
            "Der Test benötigt eine tatsächlich rückwärts laufende Startzeit",
        )

        view = vibe_chat.job_view(self.runtime, self.sid)
        self.assertEqual(second["id"], view["id"], view)
        self.assertEqual("running", view["state"], view)

        third_proc = FakeProcess()
        self.procs.append(third_proc)
        third_spawn = FakePopen(third_proc)
        with self.assertRaises(ValueError):
            vibe_chat.start_job(
                self.runtime, self.sid, "Dritter", popen=third_spawn
            )
        self.assertEqual(
            [], third_spawn.calls, "Der Schutz sah nicht den zweiten Auftrag"
        )
        vibe_chat.cancel_job(self.sid)
        self.wait_persisted("cancelled", "job.cancelled")

    def test_delayed_old_writer_does_not_overwrite_a_newer_persisted_job(self):
        """Vorbedingung: Ein alter Auftrag (Generation n) läuft; seine
        Persistierung ist durch den blockierenden Prozess angehalten. Danach
        wird ein neuerer Auftrag (Generation n+1) in die Auftragsdatei
        geschrieben.

        Aktion: Den alten Auftrag abbrechen, sodass sein Schreiber jetzt den
        Endzustand persistieren will; anschließend Datei und ``job_view``
        lesen.

        Erwartung: Der ältere Schreiber wird abgelehnt; Datei und Sicht bleiben
        beim neueren Auftrag samt Zustand und Code.
        """
        _job, _proc, _spawn = self.start(block=True)
        self.wait_state("running")
        running = json.loads(self.job_file().read_text(encoding="utf-8"))
        old_generation = running["generation"]
        self.assertIsInstance(old_generation, int)
        newer_generation = old_generation + 1
        self.write_job_file(
            job_id="cj_neu",
            state="error",
            code="job.exit",
            params={"code": "9"},
            message="Der neue Auftrag endete mit Fehler (Exit 9).",
            session="ses_neu",
            started=running["started"],
            ended=running["started"] + 5.0,
            generation=newer_generation,
            owner_pid=os.getpid(),
        )

        vibe_chat.cancel_job(self.sid)

        data = json.loads(self.job_file().read_text(encoding="utf-8"))
        self.assertEqual("cj_neu", data["id"], data)
        self.assertEqual("error", data["state"], data)
        self.assertEqual("job.exit", data["code"], data)
        self.assertEqual(newer_generation, data["generation"], data)
        self.assertEqual("ses_neu", data["session"], data)

        view = vibe_chat.job_view(self.runtime, self.sid)
        self.assertEqual("cj_neu", view["id"], view)
        self.assertEqual("error", view["state"], view)
        self.assertEqual("job.exit", view["code"], view)

    def test_post_terminal_session_capture_does_not_persist_or_overwrite(self):
        """Vorbedingung: Ein lokaler und persistierter Auftrag derselben
        Generation ist bereits terminal und hat keine opencode-Session; danach
        liegt ein neuerer persistierter Auftrag (Generation +1) mit eigener
        Session vor.

        Aktion: Jeweils ``_capture_session`` mit einer späten Session-ID auf
        den terminalen alten Auftrag anwenden.

        Erwartung: Der terminale Auftrag wird nicht fortgeschrieben; Datei und
        Sicht behalten die leere Session. Der zweite späte Capture-Versuch
        überschreibt den neueren persistierten Auftrag nicht.
        """
        old = self.local_job(
            job_id="cj_alt",
            state="error",
            started=200.0,
            ended=205.0,
            generation=1,
            owner_pid=os.getpid(),
        )
        self.write_job_file(
            job_id="cj_alt",
            state="error",
            code="job.exit",
            params={"code": "7"},
            message="Fehler",
            session="",
            started=200.0,
            ended=205.0,
            generation=1,
            owner_pid=os.getpid(),
        )

        vibe_chat._capture_session(old, "ses_spaet")

        data = json.loads(self.job_file().read_text(encoding="utf-8"))
        self.assertEqual("", data["session"], data)
        self.assertEqual("error", data["state"], data)
        view = vibe_chat.job_view(self.runtime, self.sid)
        self.assertEqual("", view["session"], view)
        self.assertEqual("cj_alt", view["id"], view)

        fresh = self.local_job(
            job_id="cj_alt2",
            state="error",
            started=200.0,
            ended=205.0,
            generation=1,
            owner_pid=os.getpid(),
        )
        self.write_job_file(
            job_id="cj_neu",
            state="done",
            code="",
            params={},
            message="",
            session="ses_neu",
            started=300.0,
            ended=305.0,
            generation=2,
            owner_pid=os.getpid(),
        )

        vibe_chat._capture_session(fresh, "ses_noch_spaeter")

        data = json.loads(self.job_file().read_text(encoding="utf-8"))
        self.assertEqual("cj_neu", data["id"], data)
        self.assertEqual("done", data["state"], data)
        self.assertEqual("ses_neu", data["session"], data)
        self.assertEqual(2, data["generation"], data)
        view = vibe_chat.job_view(self.runtime, self.sid)
        self.assertEqual("cj_neu", view["id"], view)
        self.assertEqual("ses_neu", view["session"], view)

    def test_start_job_reconciles_a_persisted_running_job_without_local_entry(self):
        """Vorbedingung: Leere lokale ``JOBS``, der Runtime-Lock dieses
        Prozesses wird gehalten; die Auftragsdatei meldet einen laufenden
        Altbestand ohne nutzbare Besitzerangabe (``owner_pid=0``) und totem
        Agenten (``agent_pid=0``).

        Aktion: ``job_view`` abfragen und ``start_job`` mit einem Ersatz-Spawn
        aufrufen.

        Erwartung: Der eigene Runtime-Lock schützt einen nicht-lokalen
        Altbestand nicht: ``job_view`` gleicht ihn als ``error``/``job.failed``
        ab. ``start_job`` ist danach erlaubt, startet genau einen Prozess mit
        höherer Generation und endet ``done``.
        """
        self.write_job_file(
            job_id="cj_fremd",
            state="running",
            code="",
            params={},
            message="",
            started=time.time(),
            ended=0,
            generation=4,
            owner_pid=0,
            agent_pid=0,
        )
        view = vibe_chat.job_view(self.runtime, self.sid)
        self.assertIsNotNone(view)
        self.assertEqual("cj_fremd", view["id"], view)
        self.assertEqual("error", view["state"], view)
        self.assertEqual("job.failed", view["code"], view)
        data = json.loads(self.job_file().read_text(encoding="utf-8"))
        self.assertEqual("error", data["state"], data)
        self.assertEqual(4, data["generation"], data)

        spawn = FakePopen(FakeProcess())
        job = vibe_chat.start_job(
            self.runtime, self.sid, "Hallo", popen=spawn
        )

        self.assertEqual(1, len(spawn.calls), "Der neue Auftrag startete nicht einmal")
        self.assertNotEqual("cj_fremd", job["id"])
        self.wait_state("done")
        new_data = self.wait_persisted("done", "")
        self.assertGreater(
            new_data["generation"],
            4,
            "Die neue Generation muss über dem verwaisten Auftrag liegen",
        )

    def test_orphaned_running_job_with_dead_owner_is_recovered(self):
        """Vorbedingung: Ein persistierter laufender Auftrag (Generation 3)
        gehört einem nachweislich beendeten Prozess; der Runtime-Lock ist frei
        (kein lebendes Dashboard) und die lokale ``JOBS``-Map ist leer.

        Aktion: ``job_view`` abfragen, dann einen neuen Auftrag starten.

        Erwartung: Der verwaiste Laufzustand wird als terminaler Fehler mit
        lokalem Code ``job.failed`` samt nichtleerer Meldung und Parametern
        abgeglichen und persistiert. ``start_job`` startet genau einen Prozess
        mit höherer Generation als der alte Auftrag.
        """
        self.release_runtime_lock()
        closed = subprocess.Popen([sys.executable, "-c", "pass"])
        closed.wait(timeout=10)
        dead_pid = closed.pid
        if os.name == "posix":
            with self.assertRaises(ProcessLookupError):
                os.kill(dead_pid, 0)
        self.write_job_file(
            job_id="cj_tot",
            state="running",
            code="",
            params={},
            message="",
            started=time.time(),
            ended=0,
            generation=3,
            owner_pid=dead_pid,
        )
        vibe_chat.JOBS.clear()

        view = vibe_chat.job_view(self.runtime, self.sid)

        self.assertIsNotNone(view)
        self.assertEqual("cj_tot", view["id"], view)
        self.assertEqual("error", view["state"], view)
        self.assertEqual("job.failed", view["code"], view)
        self.assertTrue(view["message"], "Der wiederhergestellte Fehler hat keine Meldung")
        self.assertIsInstance(view["params"], dict, view)
        self.assertTrue(view["params"], "Der wiederhergestellte Fehler hat keine Parameter")

        data = json.loads(self.job_file().read_text(encoding="utf-8"))
        self.assertEqual("error", data["state"], data)
        self.assertEqual("job.failed", data["code"], data)
        self.assertTrue(data["message"], data)
        self.assertIsInstance(data["params"], dict, data)
        self.assertTrue(data["params"], data)
        self.assertEqual(3, data["generation"], data)

        spawn = FakePopen(FakeProcess())
        job = vibe_chat.start_job(
            self.runtime, self.sid, "Hallo", popen=spawn
        )

        self.assertEqual(1, len(spawn.calls), "Der neue Auftrag startete nicht einmal")
        self.assertNotEqual("cj_tot", job["id"])
        self.wait_state("done")
        new_data = self.wait_persisted("done", "")
        self.assertEqual(job["id"], new_data["id"])
        self.assertGreater(
            new_data["generation"],
            3,
            "Die neue Generation muss über dem verwaisten Auftrag liegen",
        )
        self.assertEqual(os.getpid(), new_data["owner_pid"])
        self.assertEqual(
            vibe_chat.OWNER_INSTANCE, new_data.get("owner_instance"), new_data
        )
        self.assertIsInstance(new_data.get("agent_pid"), int, new_data)
        self.assertGreaterEqual(new_data["agent_pid"], 0, new_data)
        self.assertIsInstance(new_data.get("agent_pgid"), int, new_data)
        self.assertGreaterEqual(new_data["agent_pgid"], 0, new_data)

    def test_surviving_orphan_agent_keeps_running_until_child_exits(self):
        """Vorbedingung: Ein persistierter laufender Auftrag stammt von einer
        anderen Instanz oder einem nachweislich beendeten Besitzer; der
        Runtime-Lock ist frei, sein Agentenkind lebt aber noch
        (``agent_pid``). Die lokale Map ist leer.

        Aktion: ``job_view`` und ``start_job`` abfragen, dann das Kind beenden
        und erneut ``job_view`` sowie ``start_job`` abfragen.

        Erwartung: Solange das Kind lebt, bleibt der Auftrag ``running`` und
        blockiert einen Ersatzstart ohne Spawn. Nach dem Ende des Kindes wird
        er als ``error``/``job.failed`` abgeglichen; ein neuer Start gelingt
        mit höherer Generation.
        """
        self.release_runtime_lock()
        closed = subprocess.Popen([sys.executable, "-c", "pass"])
        closed.wait(timeout=10)
        dead_pid = closed.pid
        variants = (
            ("toter_altbesitzer", {"owner_pid": dead_pid}),
            (
                "alte_besitzerinstanz",
                {"owner_pid": os.getpid(), "owner_instance": "old-instance"},
            ),
        )
        for label, owner in variants:
            with self.subTest(owner=label):
                vibe_chat.JOBS.clear()
                self.job_file().unlink(missing_ok=True)
                child = self.spawn_sleeping_child()
                old_generation = 4
                self.write_job_file(
                    job_id="cj_lebt",
                    state="running",
                    code="",
                    params={},
                    message="",
                    started=time.time(),
                    ended=0,
                    generation=old_generation,
                    agent_pid=child.pid,
                    **owner,
                )

                view = vibe_chat.job_view(self.runtime, self.sid)
                self.assertIsNotNone(view)
                self.assertEqual("cj_lebt", view["id"], view)
                self.assertEqual("running", view["state"], view)

                spawn = FakePopen(FakeProcess())
                with self.assertRaises(ValueError):
                    vibe_chat.start_job(
                        self.runtime, self.sid, "Hallo", popen=spawn
                    )
                self.assertEqual(
                    [], spawn.calls, "Trotz lebendigem Agentenkind wurde gestartet"
                )
                data = json.loads(self.job_file().read_text(encoding="utf-8"))
                self.assertEqual("running", data["state"], data)
                self.assertEqual(child.pid, data.get("agent_pid"), data)

                child.terminate()
                child.wait(timeout=10)

                reconciled = vibe_chat.job_view(self.runtime, self.sid)
                self.assertIsNotNone(reconciled)
                self.assertEqual("error", reconciled["state"], reconciled)
                self.assertEqual("job.failed", reconciled["code"], reconciled)
                self.assertTrue(reconciled["message"])
                self.assertTrue(reconciled["params"])

                new_spawn = FakePopen(FakeProcess())
                job = vibe_chat.start_job(
                    self.runtime, self.sid, "Hallo", popen=new_spawn
                )
                self.assertEqual(
                    1, len(new_spawn.calls), "Der neue Auftrag startete nicht einmal"
                )
                self.assertNotEqual("cj_lebt", job["id"])
                self.wait_state("done")
                new_data = self.wait_persisted("done", "")
                self.assertGreater(
                    new_data["generation"],
                    old_generation,
                    "Die neue Generation muss über dem verwaisten Auftrag liegen",
                )
                self.assertEqual(
                    vibe_chat.OWNER_INSTANCE,
                    new_data.get("owner_instance"),
                    new_data,
                )
                self.assertIsInstance(new_data.get("agent_pid"), int, new_data)
                self.assertIsInstance(new_data.get("agent_pgid"), int, new_data)
                self.assertGreaterEqual(new_data["agent_pgid"], 0, new_data)

    @unittest.skipUnless(
        os.name == "posix" and Path("/proc").is_dir(),
        "Prozessgruppen und Zombie-Prüfung brauchen POSIX mit /proc",
    )
    def test_orphan_group_survives_reaped_leader_until_grandchild_exits(self):
        """Vorbedingung: Ein persistierter laufender Auftrag einer alten
        Besitzerinstanz bei freiem Runtime-Lock nennt einen
        Prozessgruppenführer (``agent_pid``) und dessen Gruppe
        (``agent_pgid``); der Führer ist beendet (Zombie), sein
        SIGTERM-trotzendes Enkelkind lebt aber in derselben Gruppe weiter.

        Aktion: ``job_view`` und ``start_job`` abfragen, dann das Enkelkind
        beenden und die Gruppe verschwinden lassen, erneut ``job_view`` und
        ``start_job`` abfragen.

        Erwartung: Solange die Gruppe lebt, bleibt der Auftrag ``running`` und
        blockiert einen Ersatzstart ohne Spawn, auch nachdem der tote Führer
        geerntet wurde. Ist die Gruppe fort, wird er als
        ``error``/``job.failed`` abgeglichen; ein neuer Start gelingt mit
        höherer Generation.
        """
        self.release_runtime_lock()
        vibe_chat.JOBS.clear()
        self.job_file().unlink(missing_ok=True)
        spawn, _calls, spawned, _ready, child_pid_file = (
            self.spawn_session_with_grandchild()
        )
        leader = spawn(
            ["dummy"],
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            errors="replace",
            start_new_session=True,
        )
        self.assertEqual(1, len(spawned))
        grandchild = int(child_pid_file.read_text(encoding="utf-8"))
        old_generation = 8
        self.write_job_file(
            job_id="cj_gruppe",
            state="running",
            code="",
            params={},
            message="",
            started=time.time(),
            ended=0,
            generation=old_generation,
            owner_pid=os.getpid(),
            owner_instance="old-instance",
            agent_pid=leader.pid,
            agent_pgid=leader.pid,
        )

        def state_of(pid):
            try:
                stat_text = Path("/proc/" + str(pid) + "/stat").read_text(
                    encoding="utf-8"
                )
            except OSError:
                return ""
            end = stat_text.rfind(")")
            return stat_text[end + 2 : end + 3] if end >= 0 else ""

        leader.terminate()
        deadline = time.time() + 5
        while time.time() < deadline and state_of(leader.pid) != "Z":
            time.sleep(0.01)
        self.assertEqual("Z", state_of(leader.pid), "Der Führer war nicht beendet")
        self.assertTrue(self.pid_alive(grandchild), "Das Enkelkind lebte nicht")

        view = vibe_chat.job_view(self.runtime, self.sid)
        self.assertIsNotNone(view)
        self.assertEqual("cj_gruppe", view["id"], view)
        self.assertEqual("running", view["state"], view)
        self.assertIsNotNone(
            leader.poll(),
            "Der tote Führer wurde bei der Lebendprüfung nicht geerntet",
        )

        spawn2 = FakePopen(FakeProcess())
        with self.assertRaises(ValueError):
            vibe_chat.start_job(self.runtime, self.sid, "Hallo", popen=spawn2)
        self.assertEqual(
            [], spawn2.calls, "Trotz lebendiger Prozessgruppe wurde gestartet"
        )
        data = json.loads(self.job_file().read_text(encoding="utf-8"))
        self.assertEqual("running", data.get("state"), data)
        self.assertEqual(leader.pid, data.get("agent_pid"), data)
        self.assertEqual(leader.pid, data.get("agent_pgid"), data)

        os.kill(grandchild, signal.SIGKILL)
        deadline = time.time() + 5
        while time.time() < deadline and self.group_alive(leader.pid):
            time.sleep(0.01)
        self.assertFalse(
            self.group_alive(leader.pid), "Die Prozessgruppe des Enkelkinds blieb bestehen"
        )

        reconciled = vibe_chat.job_view(self.runtime, self.sid)
        self.assertIsNotNone(reconciled)
        self.assertEqual("error", reconciled["state"], reconciled)
        self.assertEqual("job.failed", reconciled["code"], reconciled)
        self.assertTrue(reconciled["message"])
        self.assertTrue(reconciled["params"])

        new_spawn = FakePopen(FakeProcess())
        job = vibe_chat.start_job(self.runtime, self.sid, "Hallo", popen=new_spawn)
        self.assertEqual(
            1, len(new_spawn.calls), "Der neue Auftrag startete nicht einmal"
        )
        self.assertNotEqual("cj_gruppe", job["id"])
        self.wait_state("done")
        new_data = self.wait_persisted("done", "")
        self.assertGreater(
            new_data["generation"],
            old_generation,
            "Die neue Generation muss über dem verwaisten Auftrag liegen",
        )
        self.assertIsInstance(new_data.get("agent_pgid"), int, new_data)

    def test_exec_restart_with_same_pid_and_dead_agent_is_recovered(self):
        """Vorbedingung: Ein persistierter laufender Auftrag trägt dieselbe
        (noch lebende) PID wie der Testprozess, aber eine alte
        ``owner_instance``; sein Agent ist nicht mehr am Leben. Der
        Runtime-Lock ist frei (kein lebendes Dashboard) und die lokale Map ist
        leer.

        Aktion: ``job_view`` abfragen und einen neuen Auftrag starten.

        Erwartung: Die Besitzerfelder entscheiden nicht; ohne gehaltenen
        Runtime-Lock wird der Laufzustand als ``error``/``job.failed``
        abgeglichen und persistiert; ``start_job`` startet einen neuen Auftrag
        mit höherer Generation.
        """
        self.release_runtime_lock()
        vibe_chat.JOBS.clear()
        self.job_file().unlink(missing_ok=True)
        old_generation = 5
        self.write_job_file(
            job_id="cj_exec",
            state="running",
            code="",
            params={},
            message="",
            started=time.time(),
            ended=0,
            generation=old_generation,
            owner_pid=os.getpid(),
            owner_instance="old-instance",
            agent_pid=0,
        )

        view = vibe_chat.job_view(self.runtime, self.sid)

        self.assertIsNotNone(view)
        self.assertEqual("cj_exec", view["id"], view)
        self.assertEqual("error", view["state"], view)
        self.assertEqual("job.failed", view["code"], view)
        self.assertTrue(view["message"])
        self.assertTrue(view["params"])
        data = json.loads(self.job_file().read_text(encoding="utf-8"))
        self.assertEqual("error", data["state"], data)
        self.assertEqual("job.failed", data["code"], data)

        spawn = FakePopen(FakeProcess())
        job = vibe_chat.start_job(self.runtime, self.sid, "Hallo", popen=spawn)
        self.assertEqual(1, len(spawn.calls), "Der neue Auftrag startete nicht einmal")
        self.assertNotEqual("cj_exec", job["id"])
        self.wait_state("done")
        new_data = self.wait_persisted("done", "")
        self.assertGreater(
            new_data["generation"],
            old_generation,
            "Die neue Generation muss über dem alten Auftrag liegen",
        )

    @unittest.skipUnless(
        os.name == "posix" and Path("/proc").is_dir(),
        "Zombie-Prüfung braucht POSIX mit /proc",
    )
    def test_exec_restart_reconciles_unreaped_exited_agent_child(self):
        """Vorbedingung: Ein persistierter laufender Auftrag trägt dieselbe
        (noch lebende) PID wie der Testprozess, aber eine alte
        ``owner_instance``; sein ``agent_pid`` ist ein echter Kindprozess, der
        beendet ist, aber vom Test nicht geerntet wurde (Zombie). Der
        Runtime-Lock ist frei.

        Aktion: Den Zombie-Zustand prüfen, ``job_view`` abfragen und einen
        neuen Auftrag starten.

        Erwartung: Der ungeerntete tote Kindprozess gilt als tot, wird
        geerntet und der Auftrag als ``error``/``job.failed`` abgeglichen; ein
        neuer Start gelingt mit höherer Generation.
        """
        self.release_runtime_lock()
        vibe_chat.JOBS.clear()
        self.job_file().unlink(missing_ok=True)
        child = subprocess.Popen(
            [sys.executable, "-c", "pass"],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        self.track_real_process(child)

        def state_of(pid):
            try:
                stat_text = Path("/proc/" + str(pid) + "/stat").read_text(
                    encoding="utf-8"
                )
            except OSError:
                return ""
            end = stat_text.rfind(")")
            return stat_text[end + 2 : end + 3] if end >= 0 else ""

        deadline = time.time() + 5
        while time.time() < deadline and state_of(child.pid) != "Z":
            time.sleep(0.01)
        self.assertEqual(
            "Z",
            state_of(child.pid),
            "Der Kindprozess war vor dem Aufruf nicht als Zombie sichtbar",
        )
        old_generation = 7
        self.write_job_file(
            job_id="cj_zombie",
            state="running",
            code="",
            params={},
            message="",
            started=time.time(),
            ended=0,
            generation=old_generation,
            owner_pid=os.getpid(),
            owner_instance="old-instance",
            agent_pid=child.pid,
        )

        view = vibe_chat.job_view(self.runtime, self.sid)

        self.assertIsNotNone(view)
        self.assertEqual("cj_zombie", view["id"], view)
        self.assertEqual("error", view["state"], view)
        self.assertEqual("job.failed", view["code"], view)
        self.assertTrue(view["message"])
        self.assertTrue(view["params"])
        data = json.loads(self.job_file().read_text(encoding="utf-8"))
        self.assertEqual("error", data["state"], data)
        self.assertEqual("job.failed", data["code"], data)

        spawn = FakePopen(FakeProcess())
        job = vibe_chat.start_job(self.runtime, self.sid, "Hallo", popen=spawn)
        self.assertEqual(1, len(spawn.calls), "Der neue Auftrag startete nicht einmal")
        self.assertNotEqual("cj_zombie", job["id"])
        self.wait_state("done")
        new_data = self.wait_persisted("done", "")
        self.assertGreater(
            new_data["generation"],
            old_generation,
            "Die neue Generation muss über dem Zombie-Auftrag liegen",
        )

    def test_self_held_runtime_lock_without_local_job_reconciles_dead_job(self):
        """Vorbedingung: Der Runtime-Lock dieses Prozesses wird gehalten, die
        lokale ``JOBS``-Map ist leer; ein persistierter laufender Auftrag einer
        früheren Dashboard-Instanz nennt eine tote Agent-PID (0) und alte
        Besitzerfelder.

        Aktion: ``job_view`` abfragen und einen neuen Auftrag starten.

        Erwartung: Der eigene, neu gehaltene Runtime-Lock schützt den fremden
        toten Auftrag nicht: er wird als ``error``/``job.failed`` abgeglichen;
        ein Ersatzstart ist erlaubt und erhält eine höhere Generation.
        """
        vibe_chat.JOBS.clear()
        self.job_file().unlink(missing_ok=True)
        self.write_job_file(
            job_id="cj_diese",
            state="running",
            code="",
            params={},
            message="",
            started=time.time(),
            ended=0,
            generation=6,
            owner_pid=os.getpid(),
            owner_instance=vibe_chat.OWNER_INSTANCE,
            agent_pid=0,
        )

        view = vibe_chat.job_view(self.runtime, self.sid)

        self.assertIsNotNone(view)
        self.assertEqual("cj_diese", view["id"], view)
        self.assertEqual("error", view["state"], view)
        self.assertEqual("job.failed", view["code"], view)
        data = json.loads(self.job_file().read_text(encoding="utf-8"))
        self.assertEqual("error", data["state"], data)
        self.assertEqual("job.failed", data["code"], data)
        self.assertEqual(6, data["generation"], data)

        spawn = FakePopen(FakeProcess())
        job = vibe_chat.start_job(
            self.runtime, self.sid, "Hallo", popen=spawn
        )
        self.assertEqual(1, len(spawn.calls), "Der neue Auftrag startete nicht einmal")
        self.assertNotEqual("cj_diese", job["id"])
        self.wait_state("done")
        new_data = self.wait_persisted("done", "")
        self.assertGreater(new_data["generation"], 6, new_data)

    def test_self_held_runtime_lock_reconciles_after_surviving_agent_dies(self):
        """Vorbedingung: Der Runtime-Lock dieses Prozesses wird gehalten, die
        lokale ``JOBS``-Map ist leer; ein persistierter laufender Auftrag einer
        früheren Instanz nennt einen noch lebenden Agenten (``agent_pid``).

        Aktion: ``job_view`` abfragen, den Agenten beenden und erneut
        ``job_view`` abfragen.

        Erwartung: Solange der Agent lebt, bleibt der Auftrag ``running``.
        Nach dem Ende des Agenten wird er trotz eigenen Runtime-Locks beim
        nächsten Lesen als ``error``/``job.failed`` abgeglichen.
        """
        vibe_chat.JOBS.clear()
        self.job_file().unlink(missing_ok=True)
        child = self.spawn_sleeping_child()
        self.write_job_file(
            job_id="cj_spaet_tot",
            state="running",
            code="",
            params={},
            message="",
            started=time.time(),
            ended=0,
            generation=5,
            owner_pid=0,
            agent_pid=child.pid,
        )

        alive = vibe_chat.job_view(self.runtime, self.sid)
        self.assertIsNotNone(alive)
        self.assertEqual("running", alive["state"], alive)

        child.terminate()
        child.wait(timeout=10)

        reconciled = vibe_chat.job_view(self.runtime, self.sid)
        self.assertIsNotNone(reconciled)
        self.assertEqual("cj_spaet_tot", reconciled["id"], reconciled)
        self.assertEqual("error", reconciled["state"], reconciled)
        self.assertEqual("job.failed", reconciled["code"], reconciled)
        data = json.loads(self.job_file().read_text(encoding="utf-8"))
        self.assertEqual("error", data["state"], data)
        self.assertEqual("job.failed", data["code"], data)

    def test_matching_local_running_job_is_never_reconciled(self):
        """Vorbedingung: Ein persistierter laufender Auftrag mit totem Agenten
        (``agent_pid=0``) hat dieselbe Kennung wie ein lokal laufender Eintrag
        in ``JOBS``.

        Aktion: ``job_view`` mit gehaltenem und freiem Runtime-Lock abfragen;
        danach den lokalen Eintrag entfernen und erneut abfragen.

        Erwartung: Solange der lokale Eintrag zur selben Kennung läuft, bleibt
        der Auftrag unabhängig vom Runtime-Lock ``running`` und die Datei
        unverändert. Ohne lokalen Eintrag wird der tote Auftrag als
        ``error``/``job.failed`` abgeglichen.
        """
        vibe_chat.JOBS.clear()
        self.job_file().unlink(missing_ok=True)
        self.local_job(
            job_id="cj_lokal_laeuft",
            state="running",
            ended=0,
            generation=7,
        )
        self.write_job_file(
            job_id="cj_lokal_laeuft",
            state="running",
            code="",
            params={},
            message="",
            started=time.time(),
            ended=0,
            generation=7,
            owner_pid=0,
            agent_pid=0,
        )

        held = vibe_chat.job_view(self.runtime, self.sid)
        self.assertIsNotNone(held)
        self.assertEqual("cj_lokal_laeuft", held["id"], held)
        self.assertEqual("running", held["state"], held)
        data = json.loads(self.job_file().read_text(encoding="utf-8"))
        self.assertEqual("running", data["state"], data)

        self.release_runtime_lock()
        unlocked = vibe_chat.job_view(self.runtime, self.sid)
        self.assertIsNotNone(unlocked)
        self.assertEqual("running", unlocked["state"], unlocked)
        data = json.loads(self.job_file().read_text(encoding="utf-8"))
        self.assertEqual("running", data["state"], data)

        vibe_chat.JOBS.clear()
        reconciled = vibe_chat.job_view(self.runtime, self.sid)
        self.assertIsNotNone(reconciled)
        self.assertEqual("error", reconciled["state"], reconciled)
        self.assertEqual("job.failed", reconciled["code"], reconciled)

    def test_missing_fcntl_fails_closed_for_orphan_reconciliation(self):
        """Vorbedingung: Freier eigener Runtime-Lock; ein persistierter
        laufender Auftrag hat einen toten Agenten (``agent_pid=0``), aber die
        Plattform hat kein ``fcntl`` (Lock-Prüfung nicht möglich).

        Aktion: Mit ``vibe_storage.fcntl = None`` ``job_view`` abfragen.

        Erwartung: Fail closed: Der Auftrag bleibt ``running`` und wird nicht
        automatisch abgeglichen.
        """
        self.release_runtime_lock()
        vibe_chat.JOBS.clear()
        self.job_file().unlink(missing_ok=True)
        self.write_job_file(
            job_id="cj_ohne_fcntl",
            state="running",
            code="",
            params={},
            message="",
            started=time.time(),
            ended=0,
            generation=3,
            owner_pid=0,
            agent_pid=0,
        )
        with mock.patch.object(vibe_storage, "fcntl", None):
            view = vibe_chat.job_view(self.runtime, self.sid)
            self.assertIsNotNone(view)
            self.assertEqual("running", view["state"], view)
            data = json.loads(self.job_file().read_text(encoding="utf-8"))
            self.assertEqual("running", data["state"], data)

    def test_lock_free_dead_leader_reconciles_and_preserves_stop_reason(self):
        """Vorbedingung: Freier Runtime-Lock, persistierter laufender Auftrag
        mit totem Leader (``agent_pid=0``); je Fall einmal ohne
        ``stop_reason`` (T9) und mit ``cancel``/``timeout`` (T15).

        Aktion: ``job_view`` abfragen und die persistierte Datei lesen.

        Erwartung: Jeder Fall wird terminal ``error``/``job.failed``; T15
        bewahrt den gelesenen ``stop_reason``.
        """
        self.release_runtime_lock()
        cases = (
            ("t9_ohne_stoppgrund", None, ""),
            ("t15_cancel", "cancel", "cancel"),
            ("t15_timeout", "timeout", "timeout"),
        )
        for label, written_stop_reason, expected_stop_reason in cases:
            with self.subTest(case=label):
                vibe_chat.JOBS.clear()
                self.job_file().unlink(missing_ok=True)
                code = "job.stop_failed" if written_stop_reason else ""
                params = (
                    {"reason": written_stop_reason} if written_stop_reason else {}
                )
                self.write_job_file(
                    job_id="cj_verwaist",
                    state="running",
                    code=code,
                    params=params,
                    message="",
                    started=time.time(),
                    ended=0,
                    generation=5,
                    owner_pid=0,
                    agent_pid=0,
                    stop_reason=written_stop_reason,
                )

                view = vibe_chat.job_view(self.runtime, self.sid)

                self.assertIsNotNone(view)
                self.assertEqual("error", view["state"], view)
                self.assertEqual("job.failed", view["code"], view)
                self.assertTrue(view["message"], view)
                self.assertEqual({"detail": "owner exited"}, view["params"], view)
                data = json.loads(self.job_file().read_text(encoding="utf-8"))
                self.assertEqual(2, data.get("schema_version"), data)
                self.assertNotIn("agent_tree", data)
                self.assertEqual("error", data["state"], data)
                self.assertEqual("job.failed", data["code"], data)
                self.assertEqual(
                    {"detail": "owner exited"}, data.get("params"), data
                )
                self.assertEqual(
                    expected_stop_reason, data.get("stop_reason"), data
                )
                self.assertGreater(data.get("ended", 0), 0, data)

    def test_lock_free_live_leader_keeps_running_job_unchanged(self):
        """Vorbedingung: Freier Runtime-Lock, persistierter laufender Auftrag
        mit lebendem Leader (``agent_pid``); Besitzerfelder nennen den
        aktuellen Prozess.

        Aktion: ``job_view`` abfragen.

        Erwartung: Der Auftrag bleibt ``running`` und die Datei unverändert.
        """
        self.release_runtime_lock()
        vibe_chat.JOBS.clear()
        self.job_file().unlink(missing_ok=True)
        child = self.spawn_sleeping_child()
        self.write_job_file(
            job_id="cj_lebt_noch",
            state="running",
            code="",
            params={},
            message="",
            started=time.time(),
            ended=0,
            generation=3,
            owner_pid=os.getpid(),
            owner_instance=vibe_chat.OWNER_INSTANCE,
            agent_pid=child.pid,
        )

        view = vibe_chat.job_view(self.runtime, self.sid)

        self.assertIsNotNone(view)
        self.assertEqual("cj_lebt_noch", view["id"], view)
        self.assertEqual("running", view["state"], view)
        data = json.loads(self.job_file().read_text(encoding="utf-8"))
        self.assertEqual("running", data["state"], data)
        self.assertEqual(child.pid, data.get("agent_pid"), data)

    def test_terminal_states_are_not_reconciled_without_runtime_lock(self):
        """Vorbedingung: Freier Runtime-Lock; persistierte Aufträge in den
        terminalen Zuständen ``done``, ``error`` und ``cancelled`` mit totem
        Leader (``agent_pid=0``).

        Aktion: ``job_view`` abfragen und die persistierte Datei lesen.

        Erwartung: Terminale Zustände bleiben unverändert, samt Code und
        Endzeit.
        """
        self.release_runtime_lock()
        cases = (
            ("done", ""),
            ("error", "job.exit"),
            ("cancelled", "job.cancelled"),
        )
        for state, code in cases:
            with self.subTest(state=state):
                vibe_chat.JOBS.clear()
                self.job_file().unlink(missing_ok=True)
                self.write_job_file(
                    job_id="cj_ende",
                    state=state,
                    code=code,
                    params={},
                    message="Ende",
                    started=50.0,
                    ended=100.0,
                    generation=2,
                    owner_pid=0,
                    agent_pid=0,
                )

                view = vibe_chat.job_view(self.runtime, self.sid)

                self.assertIsNotNone(view)
                self.assertEqual("cj_ende", view["id"], view)
                self.assertEqual(state, view["state"], view)
                self.assertEqual(code, view["code"], view)
                data = json.loads(self.job_file().read_text(encoding="utf-8"))
                self.assertEqual(state, data["state"], data)
                self.assertEqual(code, data["code"], data)
                self.assertEqual(100.0, data["ended"], data)

    def test_runtime_lock_of_other_process_prevents_orphan_reconciliation(self):
        """Vorbedingung: Ein fremder Prozess hält den Runtime-Lock; ein
        persistierter laufender Auftrag hat einen toten Leader
        (``agent_pid=0``) und einen freien Testprozess-Lock.

        Aktion: ``job_view`` abfragen, den Lock-Halter beenden und erneut
        ``job_view`` abfragen.

        Erwartung: Solange der fremde Prozess den Lock hält, bleibt der
        Auftrag ``running``; nach seinem Ende wird er als
        ``error``/``job.failed`` abgeglichen.
        """
        self.release_runtime_lock()
        holder = self.start_foreign_lock_holder()
        self.write_job_file(
            job_id="cj_fremde_sperre",
            state="running",
            code="",
            params={},
            message="",
            started=time.time(),
            ended=0,
            generation=2,
            owner_pid=0,
            agent_pid=0,
        )
        try:
            view = vibe_chat.job_view(self.runtime, self.sid)

            self.assertIsNotNone(view)
            self.assertEqual("running", view["state"], view)
            data = json.loads(self.job_file().read_text(encoding="utf-8"))
            self.assertEqual("running", data["state"], data)
        finally:
            if holder.poll() is None:
                holder.terminate()
                holder.wait(timeout=5)

        reconciled = vibe_chat.job_view(self.runtime, self.sid)

        self.assertIsNotNone(reconciled)
        self.assertEqual("error", reconciled["state"], reconciled)
        self.assertEqual("job.failed", reconciled["code"], reconciled)

    def test_initial_running_persist_failure_stops_process_and_allows_retry(self):
        """Vorbedingung: Der Schreibvorgang der ersten ``running``-Datei
        scheitert nach dem Spawn; danach ist der Schreibvorgang wieder möglich.

        Aktion: ``start_job`` mit einem blockierenden Ersatzprozess starten,
        den lokalen Zustand kurz abwarten, ``JOBS`` leeren und erneut starten.

        Erwartung: Der gespawnte Prozess wird beendet, es wird kein Monitor
        gestartet (der Fehlerzustand bleibt stabil), lokal entsteht ein
        lokalisierbarer ``error``/``job.failed``-Auftrag mit Meldung und
        Parametern und keine laufende Datei. Der erneute Start gelingt und
        spawnt.
        """
        real_write_text = vibe_chat.vibe_storage.write_text
        target = self.job_file()

        def fail_job_write(path, text, *args, **kwargs):
            if Path(path) == target:
                raise OSError("Auftragsdatei nicht schreibbar")
            return real_write_text(path, text, *args, **kwargs)

        proc = FakeProcess(block=True)
        self.procs.append(proc)
        spawn = FakePopen(proc)
        with mock.patch.object(
            vibe_chat.vibe_storage, "write_text", side_effect=fail_job_write
        ):
            job = vibe_chat.start_job(
                self.runtime, self.sid, "Hallo", popen=spawn
            )

            self.assertEqual(
                1, len(spawn.calls), "Der Start erreichte den Spawn nicht"
            )
            self.assertTrue(
                proc.terminated.is_set(),
                "Der gestartete Prozess wurde beim Persistenzfehler nicht beendet",
            )
            self.assertEqual("error", job["state"], job)
            self.assertEqual("job.failed", job["code"], job)
            self.assertTrue(job["message"], "Der Persistenzfehler hat keine Meldung")
            self.assertIsInstance(job["params"], dict, job)
            self.assertTrue(job["params"], "Der Persistenzfehler hat keine Parameter")

            local = vibe_chat.job_view(self.runtime, self.sid)
            self.assertIsNotNone(local)
            self.assertEqual("error", local["state"], local)
            self.assertEqual("job.failed", local["code"], local)
            self.assertTrue(local["message"], local)
            self.assertTrue(local["params"], local)

            if self.job_file().exists():
                data = json.loads(self.job_file().read_text(encoding="utf-8"))
                self.assertNotEqual("running", data.get("state"), data)

            time.sleep(0.2)
            after = vibe_chat.job_view(self.runtime, self.sid)
            self.assertEqual(
                "error",
                after["state"],
                "Ein Hintergrundthread hat den Fehlerzustand überschrieben: "
                + repr(after),
            )
            self.assertEqual("job.failed", after["code"], after)

        vibe_chat.JOBS.clear()
        retry_proc = FakeProcess()
        self.procs.append(retry_proc)
        retry_spawn = FakePopen(retry_proc)
        retry = vibe_chat.start_job(
            self.runtime, self.sid, "Hallo", popen=retry_spawn
        )
        self.assertEqual(
            1,
            len(retry_spawn.calls),
            "Der erneute Start wurde durch den fehlgeschlagenen Versuch blockiert",
        )
        self.assertNotEqual(job["id"], retry["id"])
        self.wait_state("done")
        persisted = self.wait_persisted("done", "")
        self.assertEqual(retry["id"], persisted["id"])

    @unittest.skipUnless(
        os.name == "posix",
        "Signalbehandlung und Eskalation brauchen POSIX",
    )
    def test_initial_persist_failure_waits_for_delayed_sigterm_exit(self):
        """Vorbedingung: Der erste Schreibvorgang der ``running``-Datei
        scheitert nach dem Spawn eines echten Kindprozesses, der SIGTERM
        annimmt, aber erst nach etwa 0,2 Sekunden beendet ist.

        Aktion: ``start_job`` aufrufen, den Rückkehrzeitpunkt und den
        Prozesszustand prüfen, danach ``JOBS`` leeren und erneut starten.

        Erwartung: Der Startfehler kehrt erst zurück, nachdem der Prozess Tod
        bestätigt ist; er liefert ``error``/``job.failed`` mit Meldung und
        Parametern. Der Wiederholungsstart gelingt und endet mit ``done``.
        """
        script = (
            "import pathlib, signal, sys, time\n"
            "def handler(signum, frame):\n"
            "    time.sleep(0.2)\n"
            "    raise SystemExit(0)\n"
            "signal.signal(signal.SIGTERM, handler)\n"
            "pathlib.Path(sys.argv[1]).write_text('ready')\n"
            "while True:\n"
            "    time.sleep(1)\n"
        )
        spawn, calls, spawned = self.real_script_spawn(script)
        with self.fail_job_file_writes():
            job = vibe_chat.start_job(
                self.runtime, self.sid, "Hallo", popen=spawn
            )

        self.assertEqual(1, len(calls), "Der Start erreichte den Spawn nicht")
        proc = spawned[0]
        self.assertIsNotNone(
            proc.poll(),
            "Der Startfehler kehrte zurück, bevor der Prozess bestätigt tot war",
        )
        self.assertEqual("error", job["state"], job)
        self.assertEqual("job.failed", job["code"], job)
        self.assertTrue(job["message"], "Der Persistenzfehler hat keine Meldung")
        self.assertTrue(job["params"], "Der Persistenzfehler hat keine Parameter")

        vibe_chat.JOBS.clear()
        retry_spawn = FakePopen(FakeProcess())
        retry = vibe_chat.start_job(
            self.runtime, self.sid, "Hallo", popen=retry_spawn
        )
        self.assertEqual(
            1,
            len(retry_spawn.calls),
            "Der erneute Start wurde durch den fehlgeschlagenen Versuch blockiert",
        )
        self.assertNotEqual(job["id"], retry["id"])
        self.wait_state("done")
        persisted = self.wait_persisted("done", "")
        self.assertEqual(retry["id"], persisted["id"])

    @unittest.skipUnless(
        os.name == "posix",
        "Signalbehandlung und Eskalation brauchen POSIX",
    )
    def test_initial_persist_failure_escalates_sigterm_ignoring_process(self):
        """Vorbedingung: Der erste Schreibvorgang der ``running``-Datei
        scheitert nach dem Spawn eines echten Kindprozesses, der SIGTERM
        ignoriert.

        Aktion: ``start_job`` aufrufen, danach ``JOBS`` leeren und erneut
        starten.

        Erwartung: Der Prozess wird eskaliert beendet (SIGKILL) und als tot
        bestätigt, bevor ``error``/``job.failed`` zurückkommt. Der
        Wiederholungsstart gelingt und endet mit ``done``.
        """
        script = (
            "import pathlib, signal, sys, time\n"
            "signal.signal(signal.SIGTERM, signal.SIG_IGN)\n"
            "pathlib.Path(sys.argv[1]).write_text('ready')\n"
            "while True:\n"
            "    time.sleep(1)\n"
        )
        spawn, calls, spawned = self.real_script_spawn(script)
        with self.fail_job_file_writes(), mock.patch.object(
            vibe_chat, "STOP_GRACE", 0.1
        ):
            job = vibe_chat.start_job(
                self.runtime, self.sid, "Hallo", popen=spawn
            )

        self.assertEqual(1, len(calls), "Der Start erreichte den Spawn nicht")
        proc = spawned[0]
        self.assertIsNotNone(
            proc.poll(),
            "Der SIGTERM-ignorierende Prozess lief nach dem Startfehler noch",
        )
        self.assertEqual("error", job["state"], job)
        self.assertEqual("job.failed", job["code"], job)
        self.assertTrue(job["message"], "Der Persistenzfehler hat keine Meldung")
        self.assertTrue(job["params"], "Der Persistenzfehler hat keine Parameter")

        vibe_chat.JOBS.clear()
        retry_spawn = FakePopen(FakeProcess())
        retry = vibe_chat.start_job(
            self.runtime, self.sid, "Hallo", popen=retry_spawn
        )
        self.assertEqual(
            1,
            len(retry_spawn.calls),
            "Der erneute Start wurde durch den fehlgeschlagenen Versuch blockiert",
        )
        self.assertNotEqual(job["id"], retry["id"])
        self.wait_state("done")
        persisted = self.wait_persisted("done", "")
        self.assertEqual(retry["id"], persisted["id"])

    def test_unconfirmed_stop_after_initial_persist_failure_stays_running(self):
        """Vorbedingung: Der erste Schreibvorgang der ``running``-Datei
        scheitert nach dem Spawn eines Prozesses, dessen Beendigung auch nach
        SIGTERM und Eskalation nicht bestätigt werden kann.

        Aktion: ``start_job`` aufrufen, die lokale Sicht prüfen und sofort
        einen zweiten Start versuchen.

        Erwartung: Kein wiederholbarer Endzustand: der Auftrag bleibt lokal
        ``running`` ohne ``job.failed``, die Sicht meldet ``running`` und der
        zweite Start wird mit ``ValueError`` ohne Spawn abgewiesen.
        """
        proc = UnconfirmableProcess()
        spawn = FakePopen(proc)
        with self.fail_job_file_writes(), mock.patch.object(
            vibe_chat, "STOP_GRACE", 0.05
        ):
            job = vibe_chat.start_job(
                self.runtime, self.sid, "Hallo", popen=spawn
            )
            self.assertEqual(1, len(spawn.calls), "Der Start erreichte den Spawn nicht")
            self.assertTrue(
                proc.terminated.is_set(),
                "Der Prozess wurde beim Persistenzfehler nicht beendet",
            )
            self.assertTrue(
                proc.killed.is_set(),
                "Die fehlgeschlagene Beendigung wurde nicht eskaliert",
            )
            self.assertEqual("running", job["state"], job)
            self.assertNotEqual("job.failed", job.get("code"), job)

            local = vibe_chat.job_view(self.runtime, self.sid)
            self.assertIsNotNone(local)
            self.assertEqual("running", local["state"], local)
            self.assertNotEqual("job.failed", local.get("code"), local)

            retry_spawn = FakePopen(FakeProcess())
            with self.assertRaises(ValueError):
                vibe_chat.start_job(
                    self.runtime, self.sid, "Hallo", popen=retry_spawn
                )
            self.assertEqual(
                [],
                retry_spawn.calls,
                "Trotz unbestätigtem Prozessende wurde ein Ersatz gestartet",
            )

    def test_cancel_without_lifecycle_thread_after_unpersisted_start_does_not_hang(self):
        """Vorbedingung: Der erste Schreibvorgang der ``running``-Datei
        scheitert nach dem Spawn eines unbestätigbaren Prozesses; der Auftrag
        bleibt lokal blockierend ``running`` ohne Lebenszyklus-Thread. Danach
        sind Schreibvorgänge wieder möglich.

        Aktion: ``cancel_job`` in einem Daemon-Thread mit begrenzter Wartezeit
        aufrufen, ohne den Test hängen zu lassen.

        Erwartung: ``cancel_job`` kehrt rechtzeitig zurück und meldet den
        fehlgeschlagenen Stopp (öffentlich ``running``, ``job.stop_failed``,
        Grund ``cancel``) statt auf ein nie gesetztes Stopp-Ende zu warten.
        """
        def release_job_events():
            with vibe_chat.JOBS_LOCK:
                job = vibe_chat.JOBS.get(str(self.sid))
                events = [
                    value
                    for value in (job or {}).values()
                    if isinstance(value, threading.Event)
                ]
            for event in events:
                event.set()

        self.addCleanup(release_job_events)
        proc = UnconfirmableProcess()
        spawn = FakePopen(proc)
        with self.fail_job_file_writes(), mock.patch.object(
            vibe_chat, "STOP_GRACE", 0.05
        ):
            job = vibe_chat.start_job(
                self.runtime, self.sid, "Hallo", popen=spawn
            )
            self.assertEqual(1, len(spawn.calls), "Der Start erreichte den Spawn nicht")
            self.assertTrue(
                proc.terminated.is_set(),
                "Der Prozess wurde beim Persistenzfehler nicht beendet",
            )
            self.assertTrue(
                proc.killed.is_set(),
                "Die fehlgeschlagene Beendigung wurde nicht eskaliert",
            )
            self.assertEqual("running", job["state"], job)
            self.assertNotEqual("job.failed", job.get("code"), job)
            local = vibe_chat.job_view(self.runtime, self.sid)
            self.assertIsNotNone(local)
            self.assertEqual("running", local["state"], local)
            self.assertNotEqual("job.failed", local.get("code"), local)

        result = {}
        finished = threading.Event()

        def run_cancel():
            try:
                result["view"] = vibe_chat.cancel_job(self.sid)
            except BaseException as error:  # noqa: BLE001 - im Test sichtbar
                result["error"] = error
            finally:
                finished.set()

        worker = threading.Thread(target=run_cancel, daemon=True)
        worker.start()
        self.assertTrue(
            finished.wait(2),
            "cancel_job wartete ohne Lebenszyklus-Thread auf ein nie gesetztes "
            "Stopp-Ende",
        )
        worker.join(2)
        self.assertFalse(worker.is_alive(), "cancel_job kehrte nicht zurück")
        self.assertNotIn("error", result, result)
        view = result.get("view")
        self.assertIsNotNone(view, result)
        self.assertEqual("running", view["state"], view)
        self.assertEqual("job.stop_failed", view.get("code"), view)
        self.assertEqual("cancel", view.get("params", {}).get("reason"), view)

    def test_lifecycle_thread_start_failure_fails_closed_without_hanging_cancel(self):
        """Vorbedingung: Der dauerhafte Spawn-Thread läuft; ``Thread.start``
        des Lebenszyklus-Threads wirft beim Start einen Betriebsfehler.

        Aktion: ``start_job`` mit einem bestätigbaren Ersatzprozess starten und
        danach ``cancel_job`` in einem Daemon-Thread mit begrenzter Wartezeit
        aufrufen.

        Erwartung: Der Start schließt fail-closed ab: Der Prozess wird beendet
        und der Auftrag endet terminal ``error``/``job.failed`` (oder wird
        vollständig verworfen), ohne einen aktiven Lebenszyklus-Handle
        vorzutäuschen. Ein anschließendes ``cancel_job`` kehrt rechtzeitig
        zurück und meldet keinen laufenden Auftrag.
        """
        vibe_chat._spawn_worker()

        class FailingThread:
            def __init__(self, target=None, args=(), kwargs=None, daemon=None, name=None):
                self.target = target
                self.args = args
                self.kwargs = kwargs or {}
                self.daemon = daemon
                self.name = name or ""

            def start(self):
                raise RuntimeError("Threadstart fehlgeschlagen")

            def is_alive(self):
                return False

            def join(self, timeout=None):
                return None

        proc = FakeProcess(block=True)
        self.procs.append(proc)
        spawn = FakePopen(proc)
        result = None
        raised = None
        with mock.patch.object(
            vibe_chat.threading, "Thread", FailingThread
        ), mock.patch.object(vibe_chat, "STOP_GRACE", 0.05):
            try:
                result = vibe_chat.start_job(
                    self.runtime, self.sid, "Hallo", popen=spawn
                )
            except Exception as error:  # noqa: BLE001 - Startfehler wird geprüft
                raised = error
        self.assertTrue(
            proc.terminated.is_set(),
            "Der Prozess lief nach fehlgeschlagenem Threadstart weiter ("
            + repr(raised)
            + ")",
        )
        with vibe_chat.JOBS_LOCK:
            local = dict(vibe_chat.JOBS.get(str(self.sid)) or {})
        if local:
            self.assertEqual("error", local.get("state"), local)
            self.assertEqual("job.failed", local.get("code"), local)
            handle = local.get("lifecycle")
            if handle is not None:
                self.assertFalse(
                    handle.is_alive(), "Lebenszyklus-Handle täuscht einen Lauf vor"
                )
        if result is not None:
            self.assertEqual("error", result.get("state"), result)
            self.assertEqual("job.failed", result.get("code"), result)

        cancel_result = {}
        finished = threading.Event()

        def run_cancel():
            try:
                cancel_result["view"] = vibe_chat.cancel_job(self.sid)
            except BaseException as error:  # noqa: BLE001 - im Test sichtbar
                cancel_result["error"] = error
            finally:
                finished.set()

        worker = threading.Thread(target=run_cancel, daemon=True)
        worker.start()
        self.addCleanup(worker.join, 2)
        self.assertTrue(
            finished.wait(2),
            "cancel_job hing nach fehlgeschlagenem Threadstart",
        )
        worker.join(2)
        self.assertFalse(worker.is_alive(), "cancel_job kehrte nicht zurück")
        self.assertNotIn("error", cancel_result, cancel_result)
        cancel_view = cancel_result.get("view")
        if cancel_view is not None:
            self.assertNotIn(
                cancel_view.get("state"),
                ("running", "stopping", "stop_failed"),
                cancel_view,
            )

    def test_unexpected_lifecycle_exception_fails_closed_without_hanging_cancel(self):
        """Vorbedingung: Ein bestätigbarer Ersatzprozess mit echtem
        Ausgabedeskriptor; das Lesen der Ausgabe wirft eine unerwartete
        Ausnahme (kein ``OSError``), die der Lebenszyklus-Thread behandeln
        muss.

        Aktion: Auftrag starten, die Ausnahme auslösen lassen und danach
        ``cancel_job`` in einem Daemon-Thread mit begrenzter Wartezeit
        aufrufen.

        Erwartung: Der Auftrag bleibt nicht ohne funktionierenden Lebenszyklus
        hängen. Da der Prozess bestätigt beendet werden kann, schließt der
        fail-closed-Pfad ihn terminal als ``error``/``job.failed`` ab; ein
        späteres ``cancel_job`` kehrt rechtzeitig mit diesem Endzustand zurück.
        """
        vibe_chat._spawn_worker()
        stream = DescriptorStream()
        self.addCleanup(stream.close)
        proc = FakeProcess(block=True)
        proc.stdout = stream
        self.procs.append(proc)
        spawn = FakePopen(proc)
        read_failed = threading.Event()
        thread_errors = []
        worker_holder = {"thread": None}

        def failing_read(_fd, _size):
            read_failed.set()
            raise RuntimeError("unerwarteter Lesefehler")

        def record_thread_error(args):
            thread_errors.append(args.exc_value)

        def cleanup():
            with vibe_chat.JOBS_LOCK:
                job = vibe_chat.JOBS.get(str(self.sid))
                events = []
                lifecycle = None
                if isinstance(job, dict):
                    if job.get("state") not in ("done", "error", "cancelled"):
                        job["state"] = "cancelled"
                        job["stop_reason"] = ""
                    events = [
                        value
                        for value in job.values()
                        if isinstance(value, threading.Event)
                    ]
                    lifecycle = job.get("lifecycle")
            for event in events:
                event.set()
            if lifecycle is not None:
                lifecycle.join(2)
            worker = worker_holder.get("thread")
            if worker is not None:
                worker.join(2)

        self.addCleanup(cleanup)
        with mock.patch.object(threading, "excepthook", record_thread_error), \
                mock.patch.object(
                    vibe_chat.select,
                    "select",
                    return_value=([stream.fd], [], []),
                ), \
                mock.patch.object(
                    vibe_chat.os, "read", side_effect=failing_read
                ), mock.patch.object(vibe_chat, "STOP_GRACE", 0.05):
            job = vibe_chat.start_job(
                self.runtime, self.sid, "Hallo", popen=spawn
            )
            self.assertEqual("running", job["state"], job)
            self.assertTrue(
                read_failed.wait(2),
                "Der Lebenszyklus-Thread begann das Lesen nicht",
            )
            result = {}
            finished = threading.Event()

            def run_cancel():
                try:
                    result["view"] = vibe_chat.cancel_job(self.sid)
                except BaseException as error:  # noqa: BLE001 - im Test sichtbar
                    result["error"] = error
                finally:
                    finished.set()

            worker = threading.Thread(target=run_cancel, daemon=True)
            worker_holder["thread"] = worker
            worker.start()
            self.assertTrue(
                finished.wait(2),
                "cancel_job hing nach unerwarteter Lebenszyklus-Ausnahme",
            )
            worker.join(2)
            self.assertFalse(worker.is_alive(), "cancel_job kehrte nicht zurück")
            self.assertNotIn("error", result, result)
            view = result.get("view")
            self.assertIsNotNone(view, result)
            self.assertEqual("error", view.get("state"), view)
            self.assertEqual("job.failed", view.get("code"), view)
            self.assertTrue(
                proc.terminated.is_set(),
                "Fail-closed nach Lebenszyklus-Ausnahme beendete den Prozess nicht",
            )

    def test_unconfirmed_fail_closed_retires_attempt_without_clobbering_cancel_takeover(self):
        """Vorbedingung: Der Lebenszyklus-Thread stirbt an einer unerwarteten
        Leseausnahme (unbestätigbarer Prozess, ``_stop_confirmed`` im
        fail-closed-Stopp wird angehalten und liefert ``False``). Während
        dieses Stoppversuchs übernimmt ein ``cancel_job`` den Auftrag.

        Aktion: Den fail-closed-Stopp freigeben und danach einen weiteren
        ``cancel_job``-Aufruf ausführen.

        Erwartung: Fail-closed behindert den Takeover nicht: Es überschreibt
        weder den neuen ``stop_reason="cancel"`` noch den Stoppzustand mit
        einem veralteten Grund; der Takeover endet konkret blockierend
        ``stop_failed`` mit Grund ``cancel`` (oder bereits terminal
        ``cancelled``, falls ``cancel_job`` den Lebenszyklus-Handle schon als
        beendet sieht und synchron stoppt), ohne ``stopping`` zu stranden und
        ohne toten Lebenszyklus-Handle. Ein anschließender ``cancel_job``
        funktioniert (synchroner Fallback) und endet ``cancelled``.
        """
        vibe_chat._spawn_worker()
        stream = DescriptorStream()
        self.addCleanup(stream.close)
        proc = FakeProcess(block=True)
        proc.stdout = stream
        self.procs.append(proc)
        spawn = FakePopen(proc)
        read_failed = threading.Event()
        fail_closed_stop_started = threading.Event()
        release_fail_closed_stop = threading.Event()
        stop_calls = {"count": 0}
        thread_errors = []
        worker_holder = {"thread": None}
        lifecycle_holder = {"thread": None}

        def failing_read(_fd, _size):
            read_failed.set()
            raise RuntimeError("unerwarteter Lesefehler")

        def gated_stop_confirmed(_proc, grace=None, pgid=0, job=None):
            stop_calls["count"] += 1
            if stop_calls["count"] == 1:
                fail_closed_stop_started.set()
                release_fail_closed_stop.wait(5)
                return False
            return True

        def record_thread_error(args):
            thread_errors.append(args.exc_value)

        def cleanup():
            release_fail_closed_stop.set()
            with vibe_chat.JOBS_LOCK:
                job = vibe_chat.JOBS.get(str(self.sid))
                events = []
                lifecycle = lifecycle_holder.get("thread")
                if isinstance(job, dict):
                    if job.get("state") not in ("done", "error", "cancelled"):
                        job["state"] = "cancelled"
                        job["stop_reason"] = ""
                    events = [
                        value
                        for value in job.values()
                        if isinstance(value, threading.Event)
                    ]
                    if lifecycle is None:
                        lifecycle = job.get("lifecycle")
            for event in events:
                event.set()
            worker = worker_holder.get("thread")
            if worker is not None:
                worker.join(2)
            if lifecycle is not None:
                lifecycle.join(2)

        self.addCleanup(cleanup)
        with mock.patch.object(
            threading, "excepthook", record_thread_error
        ), mock.patch.object(
            vibe_chat.select,
            "select",
            return_value=([stream.fd], [], []),
        ), mock.patch.object(
            vibe_chat.os, "read", side_effect=failing_read
        ), mock.patch.object(
            vibe_chat, "_stop_confirmed", side_effect=gated_stop_confirmed
        ), mock.patch.object(vibe_chat, "STOP_GRACE", 0.05):
            job = vibe_chat.start_job(
                self.runtime, self.sid, "Hallo", popen=spawn
            )
            self.assertEqual("running", job["state"], job)
            with vibe_chat.JOBS_LOCK:
                local = dict(vibe_chat.JOBS[str(self.sid)])
            lifecycle_holder["thread"] = local.get("lifecycle")
            self.assertIsNotNone(lifecycle_holder["thread"])
            self.assertTrue(
                read_failed.wait(2),
                "Der Lebenszyklus-Thread begann das Lesen nicht",
            )
            self.assertTrue(
                fail_closed_stop_started.wait(2),
                "Der fail-closed-Stopp wurde nicht unbestätigt versucht",
            )
            result = {}
            finished = threading.Event()

            def run_cancel():
                try:
                    result["view"] = vibe_chat.cancel_job(self.sid)
                except BaseException as error:  # noqa: BLE001 - im Test sichtbar
                    result["error"] = error
                finally:
                    finished.set()

            worker = threading.Thread(target=run_cancel, daemon=True)
            worker_holder["thread"] = worker
            worker.start()
            deadline = time.monotonic() + 2
            while time.monotonic() < deadline:
                with vibe_chat.JOBS_LOCK:
                    current = dict(vibe_chat.JOBS.get(str(self.sid)) or {})
                if (
                    current.get("state") == "stopping"
                    and current.get("stop_reason") == "cancel"
                ) or finished.is_set():
                    break
                time.sleep(0.01)
            release_fail_closed_stop.set()
            self.assertTrue(
                finished.wait(2),
                "cancel_job kehrte nach fail-closed-Retirement nicht zurück",
            )
            worker.join(2)
            self.assertFalse(worker.is_alive(), "cancel_job kehrte nicht zurück")
            self.assertNotIn("error", result, result)
            view = result.get("view")
            self.assertIsNotNone(view, result)
            with vibe_chat.JOBS_LOCK:
                after_cancel = dict(vibe_chat.JOBS.get(str(self.sid)) or {})
            if view.get("code") == "job.cancelled":
                self.assertEqual("cancelled", view["state"], view)
                self.assertEqual("cancelled", after_cancel.get("state"), after_cancel)
            else:
                self.assertEqual("running", view["state"], view)
                self.assertEqual("job.stop_failed", view.get("code"), view)
                self.assertEqual(
                    "cancel",
                    view.get("params", {}).get("reason"),
                    "Fail-closed überschrieb den Takeover-Grund: " + repr(view),
                )
                self.assertEqual("stop_failed", after_cancel.get("state"), after_cancel)
                self.assertEqual("cancel", after_cancel.get("stop_reason"), after_cancel)
            deadline = time.monotonic() + 2
            while time.monotonic() < deadline:
                with vibe_chat.JOBS_LOCK:
                    handle = (vibe_chat.JOBS.get(str(self.sid)) or {}).get(
                        "lifecycle"
                    )
                if handle is None:
                    break
                time.sleep(0.01)
            with vibe_chat.JOBS_LOCK:
                handle = (vibe_chat.JOBS.get(str(self.sid)) or {}).get("lifecycle")
            self.assertIsNone(
                handle, "Toter Lebenszyklus-Handle blieb am Auftrag installiert"
            )

            follow_result = {}
            follow_finished = threading.Event()

            def run_follow_cancel():
                try:
                    follow_result["view"] = vibe_chat.cancel_job(self.sid)
                except BaseException as error:  # noqa: BLE001 - im Test sichtbar
                    follow_result["error"] = error
                finally:
                    follow_finished.set()

            follow = threading.Thread(target=run_follow_cancel, daemon=True)
            worker_holder["thread"] = follow
            follow.start()
            self.assertTrue(
                follow_finished.wait(2),
                "Ein anschließender cancel_job hing nach fail-closed-Takeover",
            )
            follow.join(2)
            self.assertFalse(follow.is_alive(), "cancel_job kehrte nicht zurück")
            self.assertNotIn("error", follow_result, follow_result)
            follow_view = follow_result.get("view")
            self.assertIsNotNone(follow_view, follow_result)
            self.assertEqual("cancelled", follow_view["state"], follow_view)
            self.assertEqual("job.cancelled", follow_view["code"], follow_view)

    def test_fail_closed_during_active_stop_preserves_reason_specific_outcome(self):
        """Vorbedingung: Eine unerwartete Ausnahme trifft den Lebenszyklus,
        während bereits ein aktiver Stopp läuft (Zustand ``stopping`` mit
        Grund ``cancel`` bzw. ``timeout``); der fail-closed-Stopp wird über
        ein Gate bestätigt oder unbestätigt beendet.

        Aktion: Je Fall den aktiven Stopp starten, die Ausnahme im ersten
        Stoppversuch auslösen und den fail-closed-Zweitversuch mit dem Gate
        bestätigen bzw. ablehnen.

        Erwartung (ADR): Ein bestätigter fail-closed-Stopp aus
        ``stopping``/``cancel`` endet als T10 ``cancelled``/``job.cancelled``;
        aus ``stopping``/``timeout`` als T11 ``error``/``job.timeout`` mit
        ``params.seconds``. Ein unbestätigter fail-closed-Stopp endet als T12
        blockierend ``stop_failed`` mit demselben ``stop_reason`` und
        ``code=job.stop_failed``.
        """
        cases = (
            ("cancel", True),
            ("timeout", True),
            ("cancel", False),
            ("timeout", False),
        )
        for reason, confirmed in cases:
            with self.subTest(reason=reason, confirmed=confirmed):
                self.sid = vibe_chat.new_session(
                    self.runtime, title="FailClosed"
                )["id"]
                sid = self.sid
                proc = ControlledLeader(
                    exit_on_terminate=False, exit_on_kill=False
                )
                self.procs.append(proc)
                calls = {"count": 0}
                stop_raised = threading.Event()
                worker_holder = {"thread": None}

                def gated_confirmed(_proc, grace=None, pgid=0, job=None):
                    calls["count"] += 1
                    if calls["count"] == 1:
                        stop_raised.set()
                        raise RuntimeError("unerwarteter Stoppfehler")
                    return confirmed

                def cleanup_sub():
                    with vibe_chat.JOBS_LOCK:
                        job_local = vibe_chat.JOBS.get(str(sid))
                        events = []
                        if isinstance(job_local, dict):
                            events = [
                                value
                                for value in job_local.values()
                                if isinstance(value, threading.Event)
                            ]
                    for event in events:
                        event.set()
                    worker = worker_holder.get("thread")
                    if worker is not None:
                        worker.join(2)

                self.addCleanup(cleanup_sub)
                with mock.patch.object(
                    vibe_chat,
                    "_stop_confirmed",
                    side_effect=gated_confirmed,
                ), mock.patch.object(vibe_chat, "STOP_GRACE", 0.05):
                    if reason == "timeout":
                        job = vibe_chat.start_job(
                            self.runtime,
                            sid,
                            "Hallo",
                            popen=FakePopen(proc),
                            timeout=0.1,
                        )
                    else:
                        job = vibe_chat.start_job(
                            self.runtime, sid, "Hallo", popen=FakePopen(proc)
                        )
                    self.assertEqual("running", job["state"], job)
                    if reason == "cancel":
                        worker_result = {}
                        worker_done = threading.Event()

                        def run_cancel():
                            try:
                                worker_result["view"] = vibe_chat.cancel_job(sid)
                            except BaseException as error:  # noqa: BLE001
                                worker_result["error"] = error
                            finally:
                                worker_done.set()

                        worker = threading.Thread(target=run_cancel, daemon=True)
                        worker_holder["thread"] = worker
                        worker.start()
                        self.assertTrue(
                            stop_raised.wait(2),
                            "Der aktive Abbruch-Stopp wurde nicht angefasst",
                        )
                        self.assertTrue(
                            worker_done.wait(2),
                            "cancel_job kehrte während des aktiven Stopps nicht zurück",
                        )
                        worker.join(2)
                        self.assertFalse(worker.is_alive(), "cancel_job kehrte nicht zurück")
                        self.assertNotIn("error", worker_result, worker_result)
                    else:
                        self.assertTrue(
                            stop_raised.wait(2),
                            "Der aktive Timeout-Stopp wurde nicht angefasst",
                        )
                    if confirmed:
                        if reason == "cancel":
                            view = self.wait_job_condition(
                                lambda snapshot: snapshot["state"] == "cancelled"
                                and snapshot.get("code") == "job.cancelled",
                                timeout=2,
                            )
                            expected_state = "cancelled"
                            expected_code = "job.cancelled"
                        else:
                            view = self.wait_job_condition(
                                lambda snapshot: snapshot["state"] == "error"
                                and snapshot.get("code") == "job.timeout"
                                and "seconds" in snapshot.get("params", {}),
                                timeout=2,
                            )
                            expected_state = "error"
                            expected_code = "job.timeout"
                        self.assertEqual(expected_state, view["state"], view)
                        self.assertEqual(expected_code, view["code"], view)
                        terminal = self.wait_local_job_condition(
                            lambda snapshot: snapshot.get("state") == expected_state,
                            timeout=2,
                        )
                        self.assertEqual("", terminal.get("stop_reason"), terminal)
                        data = self.wait_persisted(expected_state, expected_code)
                        self.assertEqual("", data.get("stop_reason"), data)
                    else:
                        view = self.wait_job_condition(
                            lambda snapshot: snapshot["state"] == "running"
                            and snapshot.get("code") == "job.stop_failed"
                            and snapshot.get("params", {}).get("reason") == reason,
                            timeout=2,
                        )
                        self.assertEqual("running", view["state"], view)
                        self.assertEqual("job.stop_failed", view.get("code"), view)
                        self.assertEqual(
                            reason, view.get("params", {}).get("reason"), view
                        )
                        failed = self.wait_local_job_condition(
                            lambda snapshot: snapshot.get("state") == "stop_failed"
                            and snapshot.get("stop_reason") == reason,
                            timeout=2,
                        )
                        self.assertEqual("stop_failed", failed.get("state"), failed)
                        self.assertEqual(reason, failed.get("stop_reason"), failed)
                        data = self.wait_persisted("running", "job.stop_failed")
                        self.assertEqual(reason, data.get("stop_reason"), data)
                    self.assertEqual(
                        2,
                        calls["count"],
                        "Fail-closed bestätigte den Stopp nicht genau einmal",
                    )

    def test_concurrent_starts_for_one_session_spawn_only_once(self):
        """Vorbedingung: Leerer lokaler Speicher, kein persistierter Auftrag;
        der erste Ersatz-Spawn hält an, bis zwei Startversuche begonnen haben.

        Aktion: Zwei Startaufrufe für dieselbe Sitzung parallel ausführen und
        die Spawn-Aufrufe zählen.

        Erwartung: Genau ein Start gewinnt und liefert einen Auftrag, der
        andere endet mit ``ValueError``; der Prozess wird nur einmal gestartet.
        Der Start-Lock prüft den Laufzustand vor dem Spawn erneut.
        """
        first_entered = threading.Event()
        release = threading.Event()
        second_entered = threading.Event()
        proc = FakeProcess(block=True)
        self.procs.append(proc)
        calls = []

        def popen(argv, **kwargs):
            calls.append(list(argv))
            if len(calls) == 1:
                first_entered.set()
                release.wait(5)
                return proc
            second_entered.set()
            return FakeProcess()

        results = []
        errors = []

        def run():
            try:
                results.append(
                    vibe_chat.start_job(
                        self.runtime, self.sid, "Hallo", popen=popen
                    )
                )
            except ValueError as error:
                errors.append(error)

        first = threading.Thread(target=run, daemon=True)
        first.start()
        self.assertTrue(
            first_entered.wait(5), "Der erste Start erreichte den Spawn nicht"
        )
        second = threading.Thread(target=run, daemon=True)
        second.start()
        second_entered.wait(0.5)
        release.set()
        first.join(5)
        second.join(5)

        self.assertEqual(1, len(calls), "Es wurden mehrere Prozesse gestartet")
        self.assertEqual(1, len(results), "Nicht genau ein Start gelang: " + repr(results))
        self.assertEqual(1, len(errors), "Der zweite Start wurde nicht abgelehnt")
        vibe_chat.cancel_job(self.sid)

    def test_corrupt_or_partial_job_files_do_not_crash_the_job_view(self):
        """Vorbedingung: Zwei Sitzungen, eine mit kaputter, eine mit
        unvollständiger Auftragsdatei; eine weitere ohne Auftragsdatei.

        Aktion: ``job_view(runtime, sid)`` für alle abfragen.

        Erwartung: Kaputte oder fehlende Dateien liefern ``None`` ohne
        Ausnahme; die unvollständige Datei liefert eine Sicht mit den
        vorhandenen Werten und leeren Standardwerten für fehlende Felder.
        """
        jobs = Path(vibe_chat.chat_dir(self.runtime)) / "jobs"
        jobs.mkdir(parents=True, exist_ok=True)
        corrupt = vibe_chat.new_session(self.runtime, title="Kaputt")["id"]
        (jobs / (corrupt + ".json")).write_text("{kaputt", encoding="utf-8")
        partial = vibe_chat.new_session(self.runtime, title="Teilweise")["id"]
        (jobs / (partial + ".json")).write_text(
            json.dumps(
                {
                    "id": "cj_teil",
                    "chat": partial,
                    "state": "error",
                    "code": "job.exit",
                }
            ),
            encoding="utf-8",
        )
        without = vibe_chat.new_session(self.runtime, title="Ohne")["id"]

        self.assertIsNone(vibe_chat.job_view(self.runtime, corrupt))
        self.assertIsNone(vibe_chat.job_view(self.runtime, without))
        view = vibe_chat.job_view(self.runtime, partial)
        self.assertIsNotNone(view)
        self.assertEqual("cj_teil", view["id"])
        self.assertEqual("error", view["state"])
        self.assertEqual("job.exit", view["code"])
        self.assertEqual("", view["message"])
        self.assertEqual("", view["session"])
        self.assertEqual({}, view["params"])
        self.assertEqual("default", view.get("timeout_source"))
        self.assertIsNone(view.get("progress"))
        self.assertIsInstance(view.get("timeout"), (int, float))
        self.assertIsInstance(view.get("started"), (int, float))
        self.assertIs(False, view.get("can_cancel"))

    def test_start_without_a_vibe_agent_is_rejected(self):
        """Vorbedingung: Kein Agent trägt die Rolle ``vibe``.

        Aktion: Auftrag starten.

        Erwartung: ``ValueError``; es wird kein Prozess gestartet.
        """
        spawn = FakePopen(FakeProcess())
        with mock.patch.object(vibe_agents, "vibe_agent_name", return_value=""):
            with self.assertRaises(ValueError):
                vibe_chat.start_job(self.runtime, self.sid, "Hallo", popen=spawn)
        self.assertEqual([], spawn.calls)

    def test_start_for_an_unknown_session_is_rejected(self):
        """Vorbedingung: keine Sitzung zur Kennung.

        Aktion: Auftrag für ``c000000000000`` starten.

        Erwartung: ``ValueError``; kein Prozess wird gestartet.
        """
        spawn = FakePopen(FakeProcess())
        with self.assertRaises(ValueError):
            vibe_chat.start_job(self.runtime, "c000000000000", "Hallo", popen=spawn)
        self.assertEqual([], spawn.calls)


JOB_SCHEMA_FIELDS = {
    "schema_version",
    "id",
    "chat",
    "state",
    "session",
    "message",
    "code",
    "params",
    "timeout",
    "timeout_source",
    "started",
    "ended",
    "generation",
    "owner_pid",
    "owner_instance",
    "agent_pid",
    "agent_pgid",
    "progress",
    "stop_reason",
}


class ChatJobSchemaMigrationTest(unittest.TestCase):
    """Jobdatei: Schema-Version 2 und eine Migration für alle Altformate."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.runtime = Path(self.tmp.name) / "_logs"
        self.sid = vibe_chat.new_session(self.runtime, title="Schema")["id"]
        self.job_path = (
            Path(vibe_chat.chat_dir(self.runtime)) / "jobs" / (self.sid + ".json")
        )
        vibe_chat.JOBS.clear()
        self.addCleanup(vibe_chat.JOBS.clear)

    def write_raw_job(self, record):
        self.job_path.parent.mkdir(parents=True, exist_ok=True)
        self.job_path.write_text(
            json.dumps(record, ensure_ascii=False, indent=1) + "\n",
            encoding="utf-8",
        )
        return record

    def assert_schema_v2(self, loaded):
        self.assertIsNotNone(loaded)
        self.assertEqual(
            JOB_SCHEMA_FIELDS,
            set(loaded),
            "Geladener Auftrag entspricht nicht dem Schema v2: " + repr(loaded),
        )
        self.assertEqual(2, loaded.get("schema_version"), loaded)
        self.assertNotIn("agent_tree", loaded)

    def test_schema_version_constant_is_2(self):
        self.assertEqual(2, getattr(vibe_chat, "JOB_SCHEMA_VERSION", None))

    def test_loading_historical_job_formats_yields_schema_version_2(self):
        """Vorbedingung: Jobdateien in den historischen Formaten GH-472
        (minimal), GH-473 (Timeout/Fortschritt), GH-474 (``agent_tree`` als
        Objekt und explizit ``null``), GH-476/aktuell v1 (mit
        ``stop_reason``, ohne ``schema_version``), explizites ``schema_version``
        1 sowie eine unvollständige Datei.

        Aktion: Die Dateien über ``_read_job`` laden.

        Erwartung: Jede Datei liefert genau die Felder des Schemas v2 mit
        ``schema_version=2``, ohne ``agent_tree`` oder unbekannte Altfelder;
        fehlende Felder erhalten sichere Defaults, vorhandene Werte bleiben.
        """
        gh472 = {
            "id": "cj_472",
            "chat": self.sid,
            "state": "done",
            "session": "ses_472",
            "message": "",
            "code": "",
            "params": {},
            "timeout": 300.0,
            "started": 100.0,
            "ended": 105.0,
            "generation": 1,
            "owner_pid": 4321,
            "owner_instance": "inst_472",
            "agent_pid": 4322,
            "agent_pgid": 4322,
        }
        gh473 = {
            "id": "cj_473",
            "chat": self.sid,
            "state": "error",
            "session": "ses_473",
            "message": "Zeitüberschreitung",
            "code": "job.timeout",
            "params": {"seconds": "30"},
            "timeout": 30.0,
            "timeout_source": "argument",
            "started": 200.0,
            "ended": 230.0,
            "generation": 2,
            "owner_pid": 4321,
            "owner_instance": "inst_473",
            "agent_pid": 4322,
            "agent_pgid": 4322,
            "progress": {"tool": "read", "at": 205.0},
        }
        gh474_tree = {
            "id": "cj_474_baum",
            "chat": self.sid,
            "state": "running",
            "session": "ses_474",
            "message": "",
            "code": "job.stop_failed",
            "params": {"reason": "cancel"},
            "timeout": 300.0,
            "timeout_source": "default",
            "started": 300.0,
            "ended": 0,
            "generation": 3,
            "owner_pid": 5001,
            "owner_instance": "inst_474",
            "agent_pid": 5002,
            "agent_pgid": 5002,
            "progress": {"tool": "bash", "at": 301.0},
            "stop_reason": "cancel",
            "agent_tree": {"token": "geheim", "pids": [5002]},
        }
        gh474_null = {
            "id": "cj_474_null",
            "chat": self.sid,
            "state": "running",
            "session": "ses_474",
            "message": "",
            "code": "job.stop_failed",
            "params": {"reason": "timeout"},
            "timeout": 300.0,
            "timeout_source": "default",
            "started": 310.0,
            "ended": 0,
            "generation": 3,
            "owner_pid": 5001,
            "owner_instance": "inst_474",
            "agent_pid": 5002,
            "agent_pgid": 5002,
            "progress": None,
            "stop_reason": "timeout",
            "agent_tree": None,
        }
        gh476 = {
            "id": "cj_476",
            "chat": self.sid,
            "state": "error",
            "session": "ses_476",
            "message": "Zeitüberschreitung",
            "code": "job.timeout",
            "params": {"seconds": "300"},
            "timeout": 300.0,
            "timeout_source": "env",
            "started": 400.0,
            "ended": 700.0,
            "generation": 5,
            "owner_pid": 6001,
            "owner_instance": "inst_476",
            "agent_pid": 6002,
            "agent_pgid": 6002,
            "progress": {"tool": "read", "at": 450.0},
            "stop_reason": "",
        }
        explicit_v1 = dict(gh476, id="cj_476_v1", schema_version=1)
        partial = {
            "id": "cj_teil",
            "state": "error",
            "code": "job.exit",
            "agent_tree": None,
            "legacy_unknown": {"alt": True},
        }
        cases = (
            (
                "gh472_minimal",
                gh472,
                {
                    "id": "cj_472",
                    "state": "done",
                    "session": "ses_472",
                    "timeout_source": "default",
                    "progress": None,
                    "stop_reason": "",
                    "owner_pid": 4321,
                    "owner_instance": "inst_472",
                    "agent_pid": 4322,
                    "agent_pgid": 4322,
                },
            ),
            (
                "gh473_timeout_progress",
                gh473,
                {
                    "id": "cj_473",
                    "state": "error",
                    "code": "job.timeout",
                    "timeout_source": "argument",
                    "progress": {"tool": "read", "at": 205.0},
                    "stop_reason": "",
                },
            ),
            (
                "gh474_agent_tree_object",
                gh474_tree,
                {
                    "id": "cj_474_baum",
                    "state": "running",
                    "stop_reason": "cancel",
                    "progress": {"tool": "bash", "at": 301.0},
                },
            ),
            (
                "gh474_agent_tree_null",
                gh474_null,
                {
                    "id": "cj_474_null",
                    "state": "running",
                    "stop_reason": "timeout",
                    "progress": None,
                },
            ),
            (
                "gh476_v1_stop_reason",
                gh476,
                {
                    "id": "cj_476",
                    "state": "error",
                    "code": "job.timeout",
                    "timeout_source": "env",
                    "progress": {"tool": "read", "at": 450.0},
                    "stop_reason": "",
                },
            ),
            (
                "explicit_schema_version_1",
                explicit_v1,
                {
                    "id": "cj_476_v1",
                    "state": "error",
                    "stop_reason": "",
                },
            ),
            (
                "partial_file",
                partial,
                {
                    "id": "cj_teil",
                    "chat": self.sid,
                    "state": "error",
                    "code": "job.exit",
                    "session": "",
                    "message": "",
                    "params": {},
                    "timeout": 0.0,
                    "timeout_source": "default",
                    "started": 0.0,
                    "ended": 0,
                    "generation": 0,
                    "owner_pid": 0,
                    "owner_instance": "",
                    "agent_pid": 0,
                    "agent_pgid": 0,
                    "progress": None,
                    "stop_reason": "",
                },
            ),
        )
        for label, raw, expected in cases:
            with self.subTest(format=label):
                self.write_raw_job(raw)
                loaded = vibe_chat._read_job(self.runtime, self.sid)
                self.assert_schema_v2(loaded)
                for field, value in expected.items():
                    self.assertEqual(
                        value,
                        loaded.get(field),
                        label + " Feld " + field + ": " + repr(loaded),
                    )

    def test_unsupported_or_invalid_schema_version_is_unreadable(self):
        """Vorbedingung: Jobdateien mit künftiger, älterer oder ungültiger
        ``schema_version`` (999, 0, Zeichenkette).

        Aktion: ``_read_job`` und ``job_view`` abfragen.

        Erwartung: Keine Ausnahme; die Datei gilt als unlesbar (``None``) und
        wird nicht als aktueller Auftrag interpretiert.
        """
        for value in (999, 0, "zwei"):
            with self.subTest(schema_version=value):
                self.write_raw_job(
                    {
                        "schema_version": value,
                        "id": "cj_zukunft",
                        "chat": self.sid,
                        "state": "done",
                        "code": "",
                    }
                )
                self.assertIsNone(
                    vibe_chat._read_job(self.runtime, self.sid),
                    "schema_version " + repr(value) + " wurde gelesen",
                )
                self.assertIsNone(vibe_chat.job_view(self.runtime, self.sid))

    def test_future_schema_job_is_never_spawned_over_or_overwritten(self):
        """Vorbedingung: Jobdatei mit künftiger ``schema_version=999`` und
        Generation 7 samt Zusatzfeld; Session existiert, Agent ist verfügbar.

        Aktion: ``start_job`` mit Ersatz-Spawn aufrufen sowie über
        ``_persist_record`` und ``_persist_job`` einen Kandidaten mit höherer
        Generation schreiben wollen.

        Erwartung: ``start_job`` lehnt mit ``ValueError`` ohne Spawn ab; Datei
        und Generation 7 bleiben bytegleich, und beide Schreibpfade liefern
        ``False`` ohne zu überschreiben.
        """
        self.write_raw_job(
            {
                "schema_version": 999,
                "id": "cj_zukunft",
                "chat": self.sid,
                "state": "running",
                "session": "",
                "message": "",
                "code": "",
                "params": {},
                "timeout": 300,
                "timeout_source": "default",
                "started": 100.0,
                "ended": 0,
                "generation": 7,
                "owner_pid": 0,
                "owner_instance": "future",
                "agent_pid": 0,
                "agent_pgid": 0,
                "progress": None,
                "stop_reason": "",
                "future_field": {"keep": True},
            }
        )
        before = self.job_path.read_bytes()
        status = {
            "name": "vibe-agent",
            "model": "opencode/vibe-modell",
            "configured": True,
            "missing_model": False,
        }
        spawn = FakePopen(FakeProcess())
        with (
            mock.patch.object(
                vibe_agents, "vibe_agent_name", return_value="vibe-agent"
            ),
            mock.patch.object(
                vibe_agents, "vibe_agent_status", return_value=status
            ),
            mock.patch.dict(os.environ, {"VIBE_ASSISTANT_SANDBOX": "off"}),
        ):
            with self.assertRaises(ValueError):
                vibe_chat.start_job(
                    self.runtime, self.sid, "Hallo", popen=spawn
                )
        self.assertEqual([], spawn.calls, "Trotz Zukunftsschema wurde gespawnt")
        self.assertEqual(before, self.job_path.read_bytes())
        self.assertIsNone(vibe_chat._read_job(self.runtime, self.sid))
        self.assertIsNone(vibe_chat.job_view(self.runtime, self.sid))

        candidate = {
            "schema_version": 2,
            "id": "cj_neu",
            "chat": self.sid,
            "state": "done",
            "code": "",
            "params": {},
            "ended": 200.0,
            "generation": 8,
        }
        self.assertFalse(
            vibe_chat._persist_record(self.runtime, self.sid, candidate)
        )
        self.assertEqual(before, self.job_path.read_bytes())

        job = {
            "runtime": str(self.runtime),
            "chat": self.sid,
            "id": "cj_neu",
            "state": "done",
            "code": "",
            "params": {},
            "ended": 200.0,
            "generation": 8,
        }
        with vibe_chat.JOBS_LOCK:
            self.assertFalse(vibe_chat._persist_job(job))
        self.assertEqual(before, self.job_path.read_bytes())
        data = json.loads(self.job_path.read_text(encoding="utf-8"))
        self.assertEqual(7, data.get("generation"), data)
        self.assertEqual(999, data.get("schema_version"), data)

    def test_huge_integer_timestamps_fall_back_to_zero(self):
        """Vorbedingung: Jobdatei mit sehr großen JSON-Ganzzahlen
        (``10**400``) für ``started``, ``ended`` und ``progress.at``.

        Aktion: ``_read_job`` und ``job_view`` abfragen.

        Erwartung: Kein ``OverflowError``; die Zeitstempel fallen auf ``0``
        zurück, der Fortschritt behält den Werkzeugnamen mit ``at=0``.
        """
        huge = 10 ** 400
        self.write_raw_job(
            {
                "schema_version": 2,
                "id": "cj_riesig",
                "chat": self.sid,
                "state": "error",
                "code": "job.exit",
                "started": huge,
                "ended": huge,
                "timeout": huge,
                "progress": {"tool": "read", "at": huge},
            }
        )
        loaded = vibe_chat._read_job(self.runtime, self.sid)
        self.assert_schema_v2(loaded)
        self.assertEqual(0.0, loaded.get("timeout"), loaded)
        self.assertEqual(0.0, loaded.get("started"), loaded)
        self.assertEqual(0.0, loaded.get("ended"), loaded)
        self.assertEqual(
            {"tool": "read", "at": 0.0}, loaded.get("progress"), loaded
        )
        view = vibe_chat.job_view(self.runtime, self.sid)
        self.assertIsNotNone(view)
        self.assertEqual("cj_riesig", view.get("id"), view)
        self.assertEqual(0.0, view.get("started"), view)
        self.assertEqual(
            {"tool": "read", "at": 0.0}, view.get("progress"), view
        )

    def test_persisted_job_write_emits_schema_version_2_and_exact_fields(self):
        """Vorbedingung: Eine Auftragsschreibung über den Schreibpfad.

        Aktion: Den Auftrag persistieren und Datei sowie ``_read_job`` lesen.

        Erwartung: Die Datei trägt genau die Felder des Schemas v2 mit
        ``schema_version=2``; auch die Rücklesung liefert dieses Schema.
        """
        job = {
            "runtime": str(self.runtime),
            "chat": self.sid,
            "id": "cj_schema_neu",
            "state": "done",
            "session": "ses_schema",
            "message": "",
            "code": "",
            "params": {},
            "timeout": 300.0,
            "timeout_source": "default",
            "started": 100.0,
            "ended": 105.0,
            "generation": 1,
            "owner_pid": os.getpid(),
            "owner_instance": vibe_chat.OWNER_INSTANCE,
            "agent_pid": 1234,
            "agent_pgid": 1234,
            "progress": None,
            "stop_reason": "",
        }
        with vibe_chat.JOBS_LOCK:
            self.assertTrue(vibe_chat._persist_job(job))

        data = json.loads(self.job_path.read_text(encoding="utf-8"))
        self.assertEqual(JOB_SCHEMA_FIELDS, set(data), repr(data))
        self.assertEqual(2, data.get("schema_version"), data)
        self.assertNotIn("agent_tree", data)
        self.assert_schema_v2(vibe_chat._read_job(self.runtime, self.sid))


class ChatFallbackSubreaperTest(unittest.TestCase):
    """Subreaper-Aktivierung des Dashboard-Prozesses für den Fallback ohne Sandbox."""

    @unittest.skipUnless(
        os.name == "posix"
        and sys.platform.startswith("linux")
        and Path("/proc").is_dir(),
        "PR_SET_CHILD_SUBREAPER ist nur unter Linux mit /proc prüfbar",
    )
    def test_dashboard_startup_enables_child_subreaper(self):
        """Vorbedingung: Der Dashboard-Startpfad läuft in einem frischen
        Subprozess mit isolierter HOME-/VIBE-Umgebung und ersetzt den
        HTTP-Server durch eine Sonde.

        Aktion: Das Dashboard startet über seinen ``__main__``-Pfad; die Sonde
        prüft beim ``serve_forever``-Eintritt, ob verwaiste Enkelkinder vom
        Dashboard-Prozess adoptiert werden (``PR_SET_CHILD_SUBREAPER``).

        Erwartung: Der Dashboard-Prozess aktiviert den Subreaper best effort und
        adoptiert ein verwaistes Enkelkind (Reparenting auf die Dashboard-PID)
        und kann es ernten. Auf Kernen ohne ``PR_GET_CHILD_SUBREAPER`` wird der
        Fall sauber übersprungen. Der Testprozess selbst wird nicht zum
        Subreaper.
        """
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for name in ("home", "vibe", "runtime", "state", "install", "data"):
                (root / name).mkdir(parents=True, exist_ok=True)
            env = env_support.isolated_environ(
                HOME=str(root / "home"),
                VIBE=str(root / "vibe"),
                VIBE_NO_CONTAINER="1",
                VIBE_RUNTIME=str(root / "runtime"),
                VIBE_STATE=str(root / "state"),
                VIBE_INSTALL=str(root / "install"),
                VIBE_DATA=str(root / "data"),
                VIBE_CONFIG_FILE=str(
                    root / "home" / ".config" / "vibe" / "config.json"
                ),
                VIBE_AGENTS_DIR=str(
                    root / "home" / ".config" / "opencode" / "agents"
                ),
                VIBE_CHAT_TIMEOUT=None,
                VIBE_ASSISTANT_SANDBOX="off",
                VIBE_UI_BIND="127.0.0.1",
                PYTHONPATH=str(SRC),
                PROBE_SRC=str(SRC),
                PROBE_WEB=str(SRC / "vibe" / "vibe_web.py"),
            )
            result = subprocess.run(
                [sys.executable, "-c", DASHBOARD_SUBREAPER_PROBE],
                env=env,
                capture_output=True,
                text=True,
                timeout=30,
            )
        output = "stdout:\n" + result.stdout + "\nstderr:\n" + result.stderr
        if result.returncode == 77:
            self.skipTest(
                "PR_SET_CHILD_SUBREAPER wird von diesem Kern nicht unterstützt"
            )
        self.assertEqual(
            0,
            result.returncode,
            "Der Dashboard-Startpfad hat den Subreaper nicht wirksam aktiviert:\n"
            + output,
        )
        self.assertIn("PROBE_RESULT=1", result.stdout, output)


class ChatJobSourceContractTest(unittest.TestCase):
    """Quellvertrag: Auftragsbeendigung ohne ``/proc``-Tracker und Job-Token."""

    def test_no_proc_environ_tracker_or_job_token_in_sources(self):
        """Vorbedingung: Der aktuelle Quellstand unter ``src/vibe``.

        Aktion: Alle Python-Quellen auf ``/proc/<pid>/environ``-Zugriffe und
        Job-Token-Übergabe prüfen.

        Erwartung: Keine Quelle liest ``/proc/<pid>/environ`` oder verwendet
        ``VIBE_CHAT_JOB_TOKEN``; ``vibe_chat`` und ``vibe_assistant`` tragen
        kein ``job_token`` mehr.
        """
        offenders = []
        for path in sorted((SRC / "vibe").rglob("*.py")):
            text = path.read_text(encoding="utf-8")
            rel = str(path.relative_to(REPO))
            for number, line in enumerate(text.splitlines(), 1):
                if (
                    "/environ" in line
                    or '"environ"' in line
                    or "'environ'" in line
                    or "VIBE_CHAT_JOB_TOKEN" in line
                ):
                    offenders.append(rel + ":" + str(number) + ": " + line.strip())
        self.assertEqual(
            [],
            offenders,
            "Quellen lesen /proc/<pid>/environ oder tragen VIBE_CHAT_JOB_TOKEN: "
            + repr(offenders),
        )
        for name in ("vibe_chat.py", "vibe_assistant.py"):
            text = (SRC / "vibe" / name).read_text(encoding="utf-8")
            self.assertNotIn(
                "job_token",
                text,
                name + " enthält noch die entfernte Job-Token-Übergabe",
            )

    def test_job_status_stays_in_state_without_removed_flags_or_watcher(self):
        """Vorbedingung: Der aktuelle Quellstand von ``vibe_chat.py``.

        Aktion: Den Code ohne Kommentarzeilen auf die entfernten
        prozesslokalen Statusfelder und den Watcher-Thread prüfen.

        Erwartung: ``stop_active``, ``stop_token``, ``stop_persist_failed``,
        ``cancel_pending``, ein ``cancelled``-Statusfeld und
        ``_watch_failed_stop`` kommen nicht mehr vor.
        """
        text = (SRC / "vibe" / "vibe_chat.py").read_text(encoding="utf-8")
        code = "\n".join(
            line for line in text.splitlines() if not line.strip().startswith("#")
        )
        for name in (
            "stop_active",
            "stop_token",
            "stop_persist_failed",
            "cancel_pending",
        ):
            self.assertNotIn(
                name,
                code,
                "Entferntes prozesslokales Statusfeld kommt noch vor: " + name,
            )
        self.assertNotIn(
            "_watch_failed_stop",
            code,
            "Der entfernte Watcher-Thread für fehlgeschlagene Stopps existiert noch",
        )
        self.assertNotRegex(
            code,
            r"job\s*\[[\"']cancelled[\"']\s*\]|job\.get\(\s*[\"']cancelled[\"']",
            "Das entfernte lokale Feld cancelled wird noch am Auftrag verwendet",
        )
        self.assertNotIn('"cancelled":', code)
        self.assertNotIn("'cancelled':", code)

    def test_lock_order_is_documented_at_the_module_head(self):
        """Vorbedingung: Der aktuelle Quellstand von ``vibe_chat.py``.

        Aktion: Den Modulkopf vor der ersten Definition samt Modul-Docstring
        auf eine Kommentardokumentation der Sperrreihenfolge prüfen.

        Erwartung: Der Modulkopf dokumentiert die Reihenfolge ``JOBS_LOCK``
        vor ``STORE_LOCK`` vor den Sitzungs-/Dateisperren (Lock-Reihenfolge
        auch für den Spawn-/Start-Pfad, soweit relevant).
        """
        text = (SRC / "vibe" / "vibe_chat.py").read_text(encoding="utf-8")
        lines = text.splitlines()
        first_def = next(
            (
                index
                for index, line in enumerate(lines)
                if line.startswith("def ") or line.startswith("class ")
            ),
            len(lines),
        )
        blocks = []
        module_doc = ast.get_docstring(ast.parse(text)) or ""
        if module_doc:
            blocks.append(module_doc)
        current = []
        for line in lines[:first_def]:
            stripped = line.strip()
            if stripped.startswith("#"):
                current.append(stripped.lstrip("#").strip())
            elif current:
                blocks.append(" ".join(current))
                current = []
        if current:
            blocks.append(" ".join(current))
        documented = [
            block for block in blocks if "JOBS_LOCK" in block and "STORE_LOCK" in block
        ]
        self.assertTrue(
            documented,
            "Am Modulkopf fehlt ein Kommentar zur Sperrreihenfolge "
            "JOBS_LOCK/STORE_LOCK",
        )
        order_pattern = re.compile(
            r"(JOBS_LOCK[^.;\n]{0,80}?(?:vor|bevor|before|->|→|<)"
            r"[^.;\n]{0,80}?STORE_LOCK"
            r"|STORE_LOCK[^.;\n]{0,80}?(?:nach|after)"
            r"[^.;\n]{0,80}?JOBS_LOCK)",
            re.IGNORECASE,
        )
        ordered = [block for block in documented if order_pattern.search(block)]
        self.assertTrue(
            ordered,
            "Die Sperrreihenfolge JOBS_LOCK vor STORE_LOCK ist am Modulkopf "
            "nicht eindeutig dokumentiert: " + repr(documented),
        )
        session_locks = re.compile(
            r"(Sitzung|session|Datei|file|vibe_storage\.locked|write\.lock"
            r"|start\.lock|Schreibsperre|Sitzungssperre)",
            re.IGNORECASE,
        )
        self.assertTrue(
            any(session_locks.search(block) for block in ordered),
            "Der Kommentar am Modulkopf nennt die nachgeordneten "
            "Sitzungs-/Dateisperren nicht: " + repr(ordered),
        )


class ChatAvailabilityTest(unittest.TestCase):
    """Verfügbarkeit hängt allein an der reservierten Rolle ``vibe``."""

    def test_available_follows_the_reserved_vibe_role(self):
        """Vorbedingung: kein bzw. ein Agent mit Rolle ``vibe``.

        Aktion: ``available`` mit ersetzter Agentenauflösung aufrufen.

        Erwartung: ``False`` ohne Agenten, ``True`` mit Agenten.
        """
        with mock.patch.object(vibe_agents, "vibe_agent_name", return_value=""):
            self.assertFalse(vibe_chat.available())
        with mock.patch.object(
            vibe_agents, "vibe_agent_name", return_value="vibe-agent"
        ):
            self.assertTrue(vibe_chat.available())

    def test_agent_view_returns_the_agent_status(self):
        """Vorbedingung: Agentenstatus ist auflösbar.

        Aktion: ``agent_view`` aufrufen.

        Erwartung: Derselbe Status wie ``vibe_agent_status`` (Name, Modell,
        konfiguriert).
        """
        status = {
            "name": "vibe-agent",
            "model": "opencode/vibe-modell",
            "configured": True,
            "missing_model": False,
        }
        with mock.patch.object(vibe_agents, "vibe_agent_status", return_value=status):
            self.assertEqual(status, vibe_chat.agent_view())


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


class ChatApiEnvelopeTest(unittest.TestCase):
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
        cls.tmp.cleanup()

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

    def test_send_without_vibe_agent_is_rejected_with_a_code(self):
        """Vorbedingung: Kein globaler Agent trägt die Rolle ``vibe``.

        Aktion: ``POST /api/chat`` mit ``action: send``.

        Erwartung: 400 mit ``ok: false``, ``code`` ``chat.no_agent`` und einem
        ``params``-Objekt; die Oberfläche kann die Meldung ohne den deutschen
        Text lokalisieren.
        """
        status, body = self.post({"action": "send", "text": "Hallo"})

        self.assertEqual(400, status, body)
        self.assertFalse(body["ok"])
        self.assertEqual("chat.no_agent", body.get("code"), body)
        self.assertIsInstance(body.get("params"), dict)

    def test_send_and_session_errors_carry_stable_codes(self):
        """Vorbedingung: Ein globaler Agent trägt die Rolle ``vibe``, keine
        Chat-Sitzung existiert.

        Aktion: Leerer, zu langer und unbekannter Text, unbekannte Sitzung bei
        ``send``/``select``, ``cancel`` ohne Auftrag und eine unbekannte Aktion.

        Erwartung: Jeweils 400 mit dem vertraglichen Code und einem
        ``params``-Objekt; bei ``select`` enthält ``params`` die Sitzungs-ID.
        """
        self.roles({"vibe-agent": "vibe"})
        unknown = "c000000000000"
        cases = [
            ({"action": "send", "session": unknown, "text": "   "}, "chat.text_missing"),
            (
                {"action": "send", "session": unknown,
                 "text": "x" * (vibe_chat.MAX_TEXT + 1)},
                "chat.text_too_long",
            ),
            ({"action": "send", "session": unknown, "text": "Hallo"}, "chat.session_unknown"),
            ({"action": "select", "session": unknown}, "chat.session_unknown"),
            ({"action": "cancel", "session": unknown}, "chat.no_job"),
            ({"action": "quatsch"}, "chat.action_unknown"),
        ]
        for payload, code in cases:
            with self.subTest(code=code, payload=payload):
                status, body = self.post(payload)
                self.assertEqual(400, status, body)
                self.assertFalse(body["ok"])
                self.assertEqual(code, body.get("code"), body)
                self.assertIsInstance(body.get("params"), dict)
                if payload.get("action") == "select":
                    self.assertEqual(unknown, body["params"].get("id"))

    def test_get_chat_marks_a_recovered_running_job_not_cancellable(self):
        """Vorbedingung: globaler Agent mit Rolle ``vibe``, eine Sitzung mit
        persistiertem laufendem Auftrag einer anderen Dashboard-Instanz und
        lebendem Besitzer/Agent.

        Aktion: ``GET /api/chat?session=<id>`` abfragen.

        Erwartung: Der Auftrag bleibt ``running``, die öffentliche Sicht trägt
        ``can_cancel: false``; er wird also nicht still als abbrechbar und
        nicht fälschlich als Fehler gemeldet.
        """
        self.roles({"vibe-agent": "vibe"})
        status, body = self.post({"action": "new"})
        self.assertEqual(200, status, body)
        sid = body["session"]["id"]
        self.write_recovered_running_job(sid)

        status, chat = self.get_chat(sid)

        self.assertEqual(200, status, chat)
        job = chat.get("job") or {}
        self.assertEqual("running", job.get("state"), job)
        self.assertIs(False, job.get("can_cancel"), job)

    def test_cancel_rejects_a_recovered_running_job_with_a_stable_code(self):
        """Vorbedingung: globaler Agent, Sitzung mit persistiertem laufendem
        Auftrag einer anderen Dashboard-Instanz (lebender Besitzer/Agent).

        Aktion: ``POST /api/chat`` mit ``action: cancel``.

        Erwartung: 400 mit ``ok: false``, stabilem Code
        ``chat.job_not_cancellable`` und deutscher Fallback-Meldung; der
        Auftrag bleibt ``running`` und die Datei unverändert laufend.
        """
        self.roles({"vibe-agent": "vibe"})
        status, body = self.post({"action": "new"})
        self.assertEqual(200, status, body)
        sid = body["session"]["id"]
        job_path = self.write_recovered_running_job(sid)

        status, body = self.post({"action": "cancel", "session": sid})

        self.assertEqual(400, status, body)
        self.assertFalse(body.get("ok"), body)
        self.assertEqual("chat.job_not_cancellable", body.get("code"), body)
        self.assertIsInstance(body.get("params"), dict, body)
        self.assertEqual(
            "Dieser laufende Auftrag kann nicht von diesem Dashboard "
            "abgebrochen werden.",
            body.get("message"),
            body,
        )
        status, chat = self.get_chat(sid)
        self.assertEqual(200, status, chat)
        job = chat.get("job") or {}
        self.assertEqual("running", job.get("state"), job)
        self.assertIs(False, job.get("can_cancel"), job)
        data = json.loads(job_path.read_text(encoding="utf-8"))
        self.assertEqual("running", data.get("state"), data)

    def test_user_message_is_stored_immediately_while_the_job_is_running(self):
        """Vorbedingung: globaler Agent mit Rolle ``vibe``, eine neue Sitzung
        und ein blockierender opencode-Ersatz (Hold-Marker).

        Aktion: Nachricht senden, Antwort und eine Sitzungsabfrage lesen,
        solange der Auftrag läuft; danach den Hold-Marker entfernen.

        Erwartung: Die Nutzernachricht steht sofort in der Sendungsantwort
        und in ``GET /api/chat``, obwohl der Auftrag noch ``running`` ist;
        nach Freigabe endet er mit ``done`` und die Assistentenantwort wird
        an die bereits gespeicherte Nachricht angehängt.
        """
        self.roles({"vibe-agent": "vibe"})
        hold = self.hold
        self.addCleanup(lambda: hold.unlink(missing_ok=True))
        status, body = self.post({"action": "new"})
        self.assertEqual(200, status, body)
        sid = body["session"]["id"]
        hold.write_text("hold", encoding="utf-8")
        text = "Bleibt schon während der Antwort gespeichert"

        status, body = self.post(
            {"action": "send", "session": sid, "text": text})
        self.assertEqual(200, status, body)
        self.assertTrue(body.get("ok"), body)
        self.assertEqual("running", (body.get("job") or {}).get("state"), body)
        job = body.get("job") or {}
        for field in ("progress", "started", "timeout", "timeout_source"):
            self.assertIn(field, job, "Feld fehlt in der Auftragssicht: " + field)
        self.assertIsNone(job.get("progress"), job)
        self.assertIsInstance(job.get("started"), (int, float), job)
        self.assertGreater(job.get("started"), 0, job)
        self.assertGreater(float(job.get("timeout")), 0, job)
        self.assertIn(
            job.get("timeout_source"), ("default", "env", "argument"), job
        )
        self.assertEqual(
            [text],
            [m["text"] for m in body["session"]["messages"]
             if m.get("role") == "user"],
            "Die Sendungsantwort enthält die Nutzernachricht nicht: "
            + repr(body.get("session")),
        )

        status, chat = self.get_chat(sid)
        self.assertEqual(200, status, chat)
        self.assertEqual("running", (chat.get("job") or {}).get("state"), chat)
        for field in ("progress", "started", "timeout", "timeout_source"):
            self.assertIn(
                field, chat.get("job") or {},
                "Feld fehlt in der GET-Auftragssicht: " + field,
            )
        self.assertEqual(
            [text],
            [m["text"] for m in chat["session"]["messages"]
             if m.get("role") == "user"],
            "Die Nutzernachricht ist während des laufenden Auftrags nicht "
            "gespeichert: " + repr(chat.get("session")),
        )

        hold.unlink(missing_ok=True)
        deadline = time.time() + 15
        while time.time() < deadline:
            status, chat = self.get_chat(sid)
            if status == 200 and (chat.get("job") or {}).get("state") == "done":
                break
            time.sleep(0.1)
        else:
            self.fail("Der Auftrag endet nach Freigabe nicht: " + repr(chat))
        messages = chat["session"]["messages"]
        self.assertEqual(
            ["user", "assistant"],
            [m["role"] for m in messages[:2]],
            "Die Antwort wurde nicht an die Nutzernachricht angehängt: "
            + repr(messages),
        )
        self.assertEqual(text, messages[0]["text"])
        self.assertIn("Antwort nach Freigabe", messages[1]["text"])

    def test_send_guard_honors_a_newer_persisted_running_job(self):
        """Vorbedingung: Ein abgeschlossener Auftrag liegt im lokalen Speicher
        des Dashboards; die Auftragsdatei wird auf einen neueren laufenden
        Auftrag einer zweiten Dashboard-Instanz mit lebendem Agenten
        umgeschrieben.

        Aktion: Erneut ``POST /api/chat`` mit ``action: send`` für dieselbe
        Sitzung abfragen.

        Erwartung: 400 mit Code ``chat.job_running``; der Sendeschutz richtet
        sich nach dem neueren persistierten Laufzustand, nicht nach dem
        veralteten lokalen Endzustand.
        """
        self.roles({"vibe-agent": "vibe"})
        status, body = self.post({"action": "new"})
        self.assertEqual(200, status, body)
        sid = body["session"]["id"]
        status, body = self.post(
            {"action": "send", "session": sid, "text": "Erster Lauf"}
        )
        self.assertEqual(200, status, body)
        deadline = time.time() + 15
        while time.time() < deadline:
            status, chat = self.get_chat(sid)
            if status == 200 and (chat.get("job") or {}).get("state") == "done":
                break
            time.sleep(0.1)
        else:
            self.fail("Der erste Auftrag endet nicht: " + repr(chat))
        job_path = self.log_dir / "chat" / "jobs" / (sid + ".json")
        data = json.loads(job_path.read_text(encoding="utf-8"))
        self.assertIsInstance(data.get("generation"), int, data)
        self.assertEqual(type(self).proc.pid, data.get("owner_pid"), data)
        data.update(
            id="cj_neu",
            state="running",
            code="",
            params={},
            message="",
            ended=0,
            started=float(data.get("started") or 0) + 100,
            generation=data["generation"] + 1,
            agent_pid=os.getpid(),
            agent_pgid=0,
        )
        job_path.write_text(
            json.dumps(data, ensure_ascii=False, indent=1) + "\n",
            encoding="utf-8",
        )

        status, body = self.post(
            {"action": "send", "session": sid, "text": "Zweite Nachricht"}
        )

        self.assertEqual(400, status, body)
        self.assertFalse(body.get("ok"), body)
        self.assertEqual("chat.job_running", body.get("code"), body)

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

    def test_terminal_job_survives_a_dashboard_restart(self):
        """Vorbedingung: globaler Agent mit Rolle ``vibe``, ein Ersatzprozess,
        der mit Exit 3 scheitert.

        Aktion: Nachricht senden, bis zum Endzustand warten, das Dashboard
        beenden und einen neuen Serverprozess auf demselben Laufzeitordner
        starten; dann ``GET /api/chat?session=...`` abfragen.

        Erwartung: Der neue Prozess ohne lokalen Auftragsspeicher liefert
        denselben Endzustand ``error`` mit ``job.exit``, Parameter ``code: 3``
        und Meldung; die Sitzung bleibt mit der Nutzernachricht lesbar.
        """
        self.roles({"vibe-agent": "vibe"})
        status, body = self.post({"action": "new"})
        self.assertEqual(200, status, body)
        sid = body["session"]["id"]
        self.exit_marker.write_text("3\n", encoding="utf-8")
        text = "Bitte scheitern"

        status, body = self.post({"action": "send", "session": sid, "text": text})
        self.assertEqual(200, status, body)
        self.assertTrue(body.get("ok"), body)

        chat = self.wait_terminal_job(sid, "job.exit")
        before = chat["job"]
        self.assertEqual("error", before["state"])
        self.assertEqual({"code": "3"}, before["params"])
        self.assertTrue(before["message"])

        self.restart_web()

        status, chat = self.get_chat(sid)
        self.assertEqual(200, status, chat)
        after = chat.get("job") or {}
        for field in (
            "id",
            "state",
            "session",
            "message",
            "code",
            "params",
            "timeout",
            "timeout_source",
            "started",
            "progress",
        ):
            with self.subTest(field=field):
                self.assertEqual(before.get(field), after.get(field), chat)
        self.assertEqual("error", after.get("state"))
        self.assertEqual("job.exit", after.get("code"))
        self.assertEqual({"code": "3"}, after.get("params"))
        self.assertIn(
            text,
            [m["text"] for m in chat["session"]["messages"]],
            "Die Sitzung ist nach dem Neustart nicht lesbar",
        )

    def test_restarted_dashboard_own_lock_reconciles_dead_running_job(self):
        """Vorbedingung: Ein persistierter laufender Auftrag einer früheren
        Dashboard-Instanz hat einen nachweislich toten Agenten
        (``agent_pid``); ein frisch gestarteter Dashboard-Prozess hält seinen
        eigenen Runtime-Lock und hat keinen lokalen Auftrag.

        Aktion: Dashboard neu starten, ``GET /api/chat?session=...`` abfragen
        und danach einen neuen Auftrag senden.

        Erwartung: Der eigene Lock der Ersatzinstanz schützt den fremden toten
        Auftrag nicht: die Sicht meldet ``error``/``job.failed`` und
        persistiert das; ein neuer Start ist erlaubt und erhält eine höhere
        Generation.
        """
        self.roles({"vibe-agent": "vibe"})
        status, body = self.post({"action": "new"})
        self.assertEqual(200, status, body)
        sid = body["session"]["id"]

        self.restart_web()
        lock_path = self.log_dir / "runtime.lock"
        self.assertTrue(
            vibe_storage.held_lock_active(str(lock_path)),
            "Der neu gestartete Dashboard-Prozess hält den Runtime-Lock nicht",
        )

        closed = subprocess.Popen([sys.executable, "-c", "pass"])
        closed.wait(timeout=10)
        dead_pid = closed.pid
        if os.name == "posix":
            with self.assertRaises(ProcessLookupError):
                os.kill(dead_pid, 0)
        job_path = self.log_dir / "chat" / "jobs" / (sid + ".json")
        job_path.parent.mkdir(parents=True, exist_ok=True)
        old_generation = 4
        record = {
            "schema_version": 2,
            "id": "cj_verwaist",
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
            "generation": old_generation,
            "owner_pid": dead_pid,
            "owner_instance": "old-dashboard-instance",
            "agent_pid": dead_pid,
            "agent_pgid": 0,
            "progress": None,
            "stop_reason": "",
        }
        job_path.write_text(
            json.dumps(record, ensure_ascii=False, indent=1) + "\n",
            encoding="utf-8",
        )

        status, chat = self.get_chat(sid)

        self.assertEqual(200, status, chat)
        job = chat.get("job") or {}
        self.assertEqual("cj_verwaist", job.get("id"), job)
        self.assertEqual("error", job.get("state"), job)
        self.assertEqual("job.failed", job.get("code"), job)
        persisted = json.loads(job_path.read_text(encoding="utf-8"))
        self.assertEqual("error", persisted.get("state"), persisted)
        self.assertEqual("job.failed", persisted.get("code"), persisted)
        self.assertEqual(old_generation, persisted.get("generation"), persisted)

        status, body = self.post(
            {"action": "send", "session": sid, "text": "Neuer Lauf nach Neustart"}
        )
        self.assertEqual(200, status, body)
        self.assertTrue(body.get("ok"), body)

        deadline = time.time() + 15
        final = None
        chat = None
        while time.time() < deadline:
            status, chat = self.get_chat(sid)
            job = (chat or {}).get("job") or {}
            if status == 200 and job.get("state") == "done":
                final = job
                break
            time.sleep(0.05)
        self.assertIsNotNone(
            final, "Der neue Auftrag endete nicht: " + repr(chat)
        )
        self.assertNotEqual("cj_verwaist", final.get("id"), final)
        new_data = json.loads(job_path.read_text(encoding="utf-8"))
        self.assertEqual("done", new_data.get("state"), new_data)
        self.assertGreater(new_data.get("generation"), old_generation, new_data)

    def test_select_action_returns_the_last_job_view(self):
        """Vorbedingung: globaler Agent mit Rolle ``vibe``, ein Ersatzprozess,
        der mit Exit 4 scheitert.

        Aktion: Nachricht senden, bis zum Endzustand warten und
        ``POST /api/chat`` mit ``action: select`` abfragen.

        Erwartung: Die Antwort enthält unter ``job`` denselben Endzustand mit
        Code, Parametern und Meldung wie ``GET /api/chat?session=...``.
        """
        self.roles({"vibe-agent": "vibe"})
        status, body = self.post({"action": "new"})
        self.assertEqual(200, status, body)
        sid = body["session"]["id"]
        self.exit_marker.write_text("4\n", encoding="utf-8")

        status, body = self.post(
            {"action": "send", "session": sid, "text": "Bitte scheitern"}
        )
        self.assertEqual(200, status, body)
        chat = self.wait_terminal_job(sid, "job.exit")
        expected = chat["job"]

        status, body = self.post({"action": "select", "session": sid})
        self.assertEqual(200, status, body)
        self.assertTrue(body.get("ok"), body)
        job = body.get("job") or {}
        self.assertEqual("error", job.get("state"), body)
        self.assertEqual("job.exit", job.get("code"), body)
        self.assertEqual({"code": "4"}, job.get("params"), body)
        self.assertTrue(job.get("message"), body)
        for field in (
            "id",
            "state",
            "session",
            "message",
            "code",
            "params",
            "timeout",
            "timeout_source",
            "started",
            "progress",
        ):
            with self.subTest(field=field):
                self.assertEqual(expected.get(field), job.get(field), body)


if __name__ == "__main__":
    unittest.main()
