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

import builtins
import json
import os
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

from vibe import vibe_agents, vibe_chat  # noqa: E402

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


def linux_pidfd_tree_available():
    """Wahr, wenn pidfd-Signalisieren und lesbares ``/proc`` nutzbar sind."""
    if os.name != "posix":
        return False
    if not Path("/proc").is_dir():
        return False
    if not callable(getattr(os, "pidfd_open", None)):
        return False
    if not callable(getattr(signal, "pidfd_send_signal", None)):
        return False
    handle = None
    try:
        with open("/proc/self/stat", encoding="utf-8") as stat_file:
            stat_file.read(1)
        os.listdir("/proc")
        handle = os.pidfd_open(os.getpid())
        signal.pidfd_send_signal(handle, 0)
    except OSError:
        return False
    finally:
        if handle is not None:
            try:
                os.close(handle)
            except OSError:
                pass
    return True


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

    Ohne ``pid`` fällt ``_stop`` auf ``terminate`` zurück; so kann der Test
    Abbruch und Zeitüberschreitung prüfen, ohne die eigene Prozessgruppe zu
    treffen. Nach ``terminate``/``kill`` gilt der Prozess als bestätigt
    beendet (``poll`` liefert den Code, ``wait(timeout=...)`` kehrt zurück).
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


class PidBlockingProcess:
    """Ersatzprozess mit fremder PID und blockierter Ausgabe.

    ``poll`` bleibt ``None``; der Prozess wird nur als Handle für den Stopp
    verwendet, während ein echter fremder Prozess dieselbe PID/PGID trägt.
    """

    returncode = None

    def __init__(self, pid):
        self.pid = pid
        self.gate = threading.Event()
        self.stdout = FakeStream((), self.gate)
        self.terminated = threading.Event()
        self.killed = threading.Event()

    def poll(self):
        return None

    def wait(self, timeout=None):
        raise subprocess.TimeoutExpired("fake", timeout if timeout is not None else 0)

    def terminate(self):
        self.terminated.set()

    def kill(self):
        self.killed.set()


class StopConfirmationProcess:
    """Ersatzprozess, dessen ``wait`` während eines Stopps zurückkehrt.

    ``poll`` bleibt bis zum expliziten ``exited``-Setzen ``None``; damit endet
    der Monitor während der aktiven Stopp-Phase, während die Bestätigung erst
    nach Ablauf der Gnadenzeit scheitert.
    """

    returncode = None

    def __init__(self):
        self.terminated = threading.Event()
        self.killed = threading.Event()
        self.wait_gate = threading.Event()
        self.exited = threading.Event()
        self.stdout = FakeStream(())

    def poll(self):
        return 0 if self.exited.is_set() else None

    def wait(self, timeout=None):
        self.wait_gate.wait(10)
        return 0

    def terminate(self):
        self.terminated.set()
        self.wait_gate.set()

    def kill(self):
        self.killed.set()
        self.wait_gate.set()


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


class WrappedTreeProcess:
    """Delegiert einen echten Prozess, liefert aber einen sofort kaputten Strom."""

    def __init__(self, proc):
        self._proc = proc
        self.pid = proc.pid
        self.stdout = BrokenStream()

    @property
    def returncode(self):
        return self._proc.returncode

    def poll(self):
        return self._proc.poll()

    def wait(self, timeout=None):
        if timeout is None:
            return self._proc.wait()
        return self._proc.wait(timeout=timeout)

    def terminate(self):
        return self._proc.terminate()

    def kill(self):
        return self._proc.kill()


class FakePopen:
    """Aufrufbarer Ersatz für ``subprocess.Popen``, der die Argumente festhält."""

    def __init__(self, proc):
        self.proc = proc
        self.calls = []

    def __call__(self, argv, **kwargs):
        self.calls.append({"argv": list(argv), "kwargs": dict(kwargs)})
        return self.proc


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

    def _quiesce_jobs(self):
        """Setzt alle lokalen Aufträge unter ``JOBS_LOCK`` außer Kraft.

        Nicht-terminale Testaufträge lassen Monitor-/Watcher-Threads laufen;
        ohne diesen Schritt könnten sie während ``tmp.cleanup`` noch
        Auftragsdateien persistieren (transient ``Directory not empty``).
        """
        with vibe_chat.JOBS_LOCK:
            for job in vibe_chat.JOBS.values():
                if not isinstance(job, dict):
                    continue
                job["state"] = "cancelled"
                job["cancelled"] = True
                job["cancel_pending"] = False
                job["stop_reason"] = ""
                job["stop_active"] = False
                job["stop_persist_failed"] = False
                job["stop_token"] = int(job.get("stop_token") or 0) + 1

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
        agent_tree=None,
    ):
        """Schreibt einen persistierten Auftrag im vertraglichen Format.

        ``generation`` wird mitgeschrieben; Besitzer- und Agentenfelder nur,
        wenn gesetzt, so dass Aufrufer ohne Besitzerangabe einen Altbestand
        ohne Besitzer erzeugen.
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
        if agent_tree is not None:
            record["agent_tree"] = agent_tree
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
            "cancelled": False,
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

    def spawn_new_session_tree(self, child_ignores=True, grandchild_ignores=True, late_text=""):
        """Startet einen echten Baum wie ihr Sandbox-Lauf: Der Führer ist
        Sitzungsführer (``start_new_session=True``), sein Kind startet mit
        ``start_new_session=True`` in einer eigenen Sitzung/Prozessgruppe und
        dessen Enkel erbt diese neue Gruppe.

        Ohne ``late_text`` beendet SIGTERM den Führer sofort; mit ``late_text``
        gibt sein SIGTERM-Handler eine JSON-Textzeile aus und beendet ihn mit
        Exit 0. Das Kind und das Enkelkind ignorieren SIGTERM gemäß den
        Schaltern. Die Aufräumfunktion tötet alle bekannten PIDs.
        """
        ready = Path(self.tmp.name) / ("tree-ready-" + str(time.time_ns()))
        meta = Path(str(ready) + ".meta")
        grandchild_code = (
            "import pathlib, signal, sys, time\n"
            "if bool(int(sys.argv[1])):\n"
            "    signal.signal(signal.SIGTERM, signal.SIG_IGN)\n"
            "pathlib.Path(sys.argv[2]).write_text('ready')\n"
            "time.sleep(60)\n"
        )
        child_script = (
            "import json, os, pathlib, signal, subprocess, sys, time\n"
            "if bool(int(sys.argv[1])):\n"
            "    signal.signal(signal.SIGTERM, signal.SIG_IGN)\n"
            "ready = pathlib.Path(sys.argv[3])\n"
            "meta = pathlib.Path(sys.argv[4])\n"
            "grandchild_code = " + repr(grandchild_code) + "\n"
            "grandchild_ready = pathlib.Path(str(ready) + '.grandchildready')\n"
            "grandchild = subprocess.Popen(\n"
            "    [sys.executable, '-c', grandchild_code, sys.argv[2], str(grandchild_ready)],\n"
            "    stdout=subprocess.DEVNULL,\n"
            "    stderr=subprocess.DEVNULL,\n"
            ")\n"
            "meta.write_text(json.dumps({'child': os.getpid(), "
            "'grandchild': grandchild.pid}))\n"
            "deadline = time.time() + 10\n"
            "while not grandchild_ready.exists():\n"
            "    if time.time() > deadline:\n"
            "        raise SystemExit(1)\n"
            "    time.sleep(0.01)\n"
            "ready.write_text('ready')\n"
            "while True:\n"
            "    time.sleep(1)\n"
        )
        leader_script = (
            "import json, pathlib, signal, subprocess, sys, time\n"
            "ready = pathlib.Path(sys.argv[1])\n"
            "meta = pathlib.Path(sys.argv[2])\n"
            "child_script = " + repr(child_script) + "\n"
            "child = subprocess.Popen(\n"
            "    [sys.executable, '-c', child_script, sys.argv[3], sys.argv[4], "
            "str(ready), str(meta)],\n"
            "    stdout=subprocess.DEVNULL,\n"
            "    stderr=subprocess.DEVNULL,\n"
            "    start_new_session=True,\n"
            ")\n"
            "deadline = time.time() + 10\n"
            "while not ready.exists():\n"
            "    if child.poll() is not None:\n"
            "        raise SystemExit(2)\n"
            "    if time.time() > deadline:\n"
            "        child.kill()\n"
            "        raise SystemExit(3)\n"
            "    time.sleep(0.01)\n"
            "late_text = sys.argv[5]\n"
            "if late_text:\n"
            "    def handler(signum, frame):\n"
            "        print(json.dumps({'type': 'text', 'part': {'text': late_text}, "
            "'sessionID': 'ses_late'}), flush=True)\n"
            "        raise SystemExit(0)\n"
            "    signal.signal(signal.SIGTERM, handler)\n"
            "while True:\n"
            "    time.sleep(1)\n"
        )
        calls = []
        spawned = []

        def spawn(argv, **kwargs):
            calls.append(list(argv))
            proc = subprocess.Popen(
                [
                    sys.executable,
                    "-c",
                    leader_script,
                    str(ready),
                    str(meta),
                    "1" if child_ignores else "0",
                    "1" if grandchild_ignores else "0",
                    late_text,
                ],
                **kwargs,
            )
            spawned.append(proc)

            def cleanup():
                try:
                    data = json.loads(meta.read_text(encoding="utf-8"))
                except (OSError, ValueError):
                    data = {}
                for pid in (data.get("grandchild"), data.get("child")):
                    if isinstance(pid, int) and pid > 0:
                        try:
                            os.kill(pid, signal.SIGKILL)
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
                        "Der Baumführer endete vor der Bereitschaft: "
                        + str(proc.returncode)
                    )
                if time.time() > deadline:
                    raise AssertionError("Der Baumführer wurde nicht bereit")
                time.sleep(0.01)
            return proc

        return spawn, calls, spawned, ready, meta

    def spawn_outsider(self):
        """Startet einen fremden Prozess in eigener Sitzung und räumt ihn auf."""
        proc = subprocess.Popen(
            [sys.executable, "-c", "import time; time.sleep(60)"],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
        )
        return self.track_real_process(proc)

    def proc_starttime(self, pid):
        """Startzeitfeld aus ``/proc/<pid>/stat`` (Linux/POSIX)."""
        stat_text = Path("/proc/" + str(pid) + "/stat").read_text(
            encoding="utf-8", errors="replace"
        )
        end = stat_text.rfind(")")
        fields = stat_text[end + 2 :].split()
        return int(fields[19])

    def spawn_leader_exits_with_new_session_child(
        self, leader_exits=True, hold_stdout=True, wait_for_exit_marker=False
    ):
        """Startet einen Führer mit einem Kind in neuer Sitzung/Prozessgruppe.

        ``leader_exits`` lässt den Führer nach der Bereitschaft mit Exit 0
        enden (mit ``wait_for_exit_marker`` erst nach Anlegen von
        ``<child_pid_file>.exit``); ohne Marker wartet ``spawn`` auf das
        Prozessende, bevor es zurückkehrt, so dass die Baum-Erfassung in
        ``start_job`` den Führer bereits tot vorfindet. ``hold_stdout`` lässt
        das Kind stdout erben (hält den Ausgabestrom offen), andernfalls wird
        es nach ``DEVNULL`` umgeleitet.
        """
        ready = Path(self.tmp.name) / ("exit-ready-" + str(time.time_ns()))
        child_pid_file = Path(str(ready) + ".child")
        child_ready = Path(str(ready) + ".childready")
        child_code = (
            "import pathlib, signal, sys, time\n"
            "signal.signal(signal.SIGTERM, signal.SIG_IGN)\n"
            "pathlib.Path(sys.argv[1]).write_text('ready')\n"
            "time.sleep(60)\n"
        )
        redirect = "" if hold_stdout else (
            "    stdout=subprocess.DEVNULL,\n"
            "    stderr=subprocess.DEVNULL,\n"
        )
        if not leader_exits:
            tail = "while True:\n    time.sleep(1)\n"
        elif wait_for_exit_marker:
            tail = (
                "exit_marker = pathlib.Path(str(child_pid) + '.exit')\n"
                "while not exit_marker.exists():\n"
                "    time.sleep(0.01)\n"
            )
        else:
            tail = ""
        leader_script = (
            "import os, pathlib, subprocess, sys, time\n"
            + ATOMIC_PID_WRITE
            + "ready = pathlib.Path(sys.argv[1])\n"
            "child_pid = pathlib.Path(str(ready) + '.child')\n"
            "child_ready = pathlib.Path(str(ready) + '.childready')\n"
            "child_code = " + repr(child_code) + "\n"
            "child = subprocess.Popen(\n"
            "    [sys.executable, '-c', child_code, str(child_ready)],\n"
            + redirect
            + "    start_new_session=True,\n"
            ")\n"
            "_write_pid(child_pid, child.pid)\n"
            "deadline = time.time() + 10\n"
            "while not child_ready.exists():\n"
            "    if time.time() > deadline:\n"
            "        raise SystemExit(1)\n"
            "    time.sleep(0.01)\n"
            "ready.write_text('ready')\n"
            + tail
        )
        calls = []
        spawned = []

        def spawn(argv, **kwargs):
            calls.append(list(argv))
            proc = subprocess.Popen(
                [sys.executable, "-c", leader_script, str(ready)], **kwargs
            )
            spawned.append(proc)

            def cleanup():
                try:
                    if child_pid_file.exists():
                        child = int(child_pid_file.read_text(encoding="utf-8"))
                        os.kill(child, signal.SIGKILL)
                except (OSError, ValueError):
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
                        "Der Führer endete vor der Bereitschaft: "
                        + str(proc.returncode)
                    )
                if time.time() > deadline:
                    raise AssertionError("Der Führer wurde nicht bereit")
                time.sleep(0.01)
            if leader_exits and not wait_for_exit_marker:
                try:
                    proc.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait(timeout=5)
                    raise AssertionError(
                        "Der Führer endete nicht vor der Baum-Erfassung"
                    )
                if proc.returncode != 0:
                    raise AssertionError(
                        "Der Führer endete vor der Baum-Erfassung mit Fehler: "
                        + str(proc.returncode)
                    )
            return proc

        return spawn, calls, spawned, child_pid_file

    def spawn_fork_on_sigterm_leader(self):
        """Führer, der auf SIGTERM erst ein Kind in neuer Sitzung forkt und endet.

        Das Kind erbt die Umgebung, ignoriert SIGTERM, schreibt seine PID in
        ``<child_pid_file>`` und lebt weiter. Der Führer wartet kurz, damit der
        Fork nach dem ersten Scan der Stopp-Schleife liegt, und beendet sich
        dann mit Exit 0.
        """
        ready = Path(self.tmp.name) / ("fork-term-" + str(time.time_ns()))
        child_pid_file = Path(str(ready) + ".child")
        child_code = (
            "import os, pathlib, signal, sys, time\n"
            + ATOMIC_PID_WRITE
            + "signal.signal(signal.SIGTERM, signal.SIG_IGN)\n"
            "_write_pid(sys.argv[1], os.getpid())\n"
            "time.sleep(60)\n"
        )
        leader_script = (
            "import os, pathlib, signal, subprocess, sys, time\n"
            "ready = pathlib.Path(sys.argv[1])\n"
            "child_pid = pathlib.Path(str(ready) + '.child')\n"
            "child_code = " + repr(child_code) + "\n"
            "def handler(signum, frame):\n"
            "    time.sleep(0.05)\n"
            "    subprocess.Popen(\n"
            "        [sys.executable, '-c', child_code, str(child_pid)],\n"
            "        stdout=subprocess.DEVNULL,\n"
            "        stderr=subprocess.DEVNULL,\n"
            "        start_new_session=True,\n"
            "    )\n"
            "    os._exit(0)\n"
            "signal.signal(signal.SIGTERM, handler)\n"
            "ready.write_text('ready')\n"
            "while True:\n"
            "    time.sleep(1)\n"
        )
        calls = []
        spawned = []

        def spawn(argv, **kwargs):
            calls.append(list(argv))
            proc = subprocess.Popen(
                [sys.executable, "-c", leader_script, str(ready)], **kwargs
            )
            spawned.append(proc)

            def cleanup():
                try:
                    if child_pid_file.exists():
                        pid = int(child_pid_file.read_text(encoding="utf-8"))
                        os.kill(pid, signal.SIGKILL)
                except (OSError, ValueError):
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
                        "Der Führer endete vor der Bereitschaft: "
                        + str(proc.returncode)
                    )
                if time.time() > deadline:
                    raise AssertionError("Der Führer wurde nicht bereit")
                time.sleep(0.01)
            return proc

        return spawn, calls, spawned, child_pid_file

    def spawn_delayed_fork_tree(
        self,
        leader_exits_after_fork=False,
        hold_stdout=False,
        bwrap_clear_env=False,
    ):
        """Führer, der erst nach einer Markerdatei ein Kind in neuer Sitzung forkt.

        Die Markerdatei liegt unter ``str(child_pid_file) + '.marker'``. Das
        Kind erbt die Umgebung, ignoriert SIGTERM, meldet Bereitschaft und
        schreibt seine PID in ``child_pid_file``. ``leader_exits_after_fork``
        beendet den Führer danach mit Exit 0; ``hold_stdout`` lässt das Kind
        stdout erben, sonst geht es nach ``DEVNULL``.
        """
        ready = Path(self.tmp.name) / ("delay-fork-" + str(time.time_ns()))
        child_pid_file = Path(str(ready) + ".child")
        marker = Path(str(child_pid_file) + ".marker")
        child_ready = Path(str(ready) + ".childready")
        child_code = (
            "import pathlib, signal, sys, time\n"
            "signal.signal(signal.SIGTERM, signal.SIG_IGN)\n"
            "pathlib.Path(sys.argv[1]).write_text('ready')\n"
            "time.sleep(60)\n"
        )
        redirect = "" if hold_stdout else (
            "        stdout=subprocess.DEVNULL,\n"
            "        stderr=subprocess.DEVNULL,\n"
        )
        tail = (
            "raise SystemExit(0)\n"
            if leader_exits_after_fork
            else "while True:\n    time.sleep(1)\n"
        )
        leader_script = (
            "import os, pathlib, subprocess, sys, time\n"
            + ATOMIC_PID_WRITE
            + "ready = pathlib.Path(sys.argv[1])\n"
            "child_pid = pathlib.Path(str(ready) + '.child')\n"
            "marker = pathlib.Path(str(child_pid) + '.marker')\n"
            "child_ready = pathlib.Path(str(ready) + '.childready')\n"
            "child_code = " + repr(child_code) + "\n"
            "ready.write_text('ready')\n"
            "while not marker.exists():\n"
            "    time.sleep(0.01)\n"
            "child = subprocess.Popen(\n"
            "    [sys.executable, '-c', child_code, str(child_ready)],\n"
            + redirect
            + "    start_new_session=True,\n"
            ")\n"
            "deadline = time.time() + 10\n"
            "while not child_ready.exists():\n"
            "    if time.time() > deadline:\n"
            "        raise SystemExit(1)\n"
            "    time.sleep(0.01)\n"
            "_write_pid(child_pid, child.pid)\n"
            + tail
        )
        calls = []
        spawned = []

        def spawn(argv, **kwargs):
            calls.append(list(argv))
            spawn_kwargs = dict(kwargs)
            if bwrap_clear_env:
                # Modelliert ``bwrap --clearenv``: nur ``--setenv``-Werte
                # sowie PATH erreichen den eigentlichen Befehl.
                spawn_kwargs.pop("env", None)
                cleared = {"PATH": os.environ.get("PATH", "")}
                args = list(argv)
                index = 0
                while index < len(args):
                    if args[index] == "--setenv" and index + 2 < len(args):
                        cleared[args[index + 1]] = args[index + 2]
                        index += 3
                    else:
                        index += 1
                spawn_kwargs["env"] = cleared
            proc = subprocess.Popen(
                [sys.executable, "-c", leader_script, str(ready)],
                **spawn_kwargs,
            )
            spawned.append(proc)

            def cleanup():
                try:
                    if child_pid_file.exists():
                        pid = int(child_pid_file.read_text(encoding="utf-8"))
                        os.kill(pid, signal.SIGKILL)
                except (OSError, ValueError):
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
                        "Der Führer endete vor der Bereitschaft: "
                        + str(proc.returncode)
                    )
                if time.time() > deadline:
                    raise AssertionError("Der Führer wurde nicht bereit")
                time.sleep(0.01)
            return proc

        return spawn, calls, spawned, child_pid_file, marker

    def spawn_marker_exit_leader(self):
        """Führer, der sofort bereit ist und nach ``exit_marker`` mit 0 endet."""
        ready = Path(self.tmp.name) / ("leader-exit-" + str(time.time_ns()))
        exit_marker = Path(str(ready) + ".exit")
        script = (
            "import pathlib, sys, time\n"
            "ready = pathlib.Path(sys.argv[1])\n"
            "exit_marker = pathlib.Path(str(ready) + '.exit')\n"
            "ready.write_text('ready')\n"
            "while not exit_marker.exists():\n"
            "    time.sleep(0.01)\n"
        )
        calls = []
        spawned = []

        def spawn(argv, **kwargs):
            calls.append(list(argv))
            proc = subprocess.Popen(
                [sys.executable, "-c", script, str(ready)], **kwargs
            )
            spawned.append(proc)

            def cleanup():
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
                        "Der Führer endete vor der Bereitschaft: "
                        + str(proc.returncode)
                    )
                if time.time() > deadline:
                    raise AssertionError("Der Führer wurde nicht bereit")
                time.sleep(0.01)
            return proc

        return spawn, calls, spawned, exit_marker

    def spawn_subreaper_chain(
        self, job_marker, spawn_on_marker=False, reap_children=True
    ):
        """Externer Elternprozess P mit Subreaper und Token-Kette C -> D -> E.

        P ist gleich-UID, trägt selbst keinen Job-Marker und bleibt als
        nicht erfasster Elternprozess in der ``/proc``-Tabelle sichtbar. Auf
        ``spawn_marker`` (oder sofort) startet P das Token-tragende Kind C;
        C forkt per ``c_marker`` D in neuer Sitzung und endet, D forkt per
        ``d_marker`` E in neuer Sitzung und endet. Als Subreaper hängt P die
        verwaisten D/E um. Rückgabe:
        ``(proc, p_ready, spawn_marker, c_pid_file, c_marker, d_pid_file, d_marker, e_pid_file)``.
        """
        ready = Path(self.tmp.name) / ("subreaper-" + str(time.time_ns()))
        p_ready = Path(str(ready) + ".ready")
        p_pid_file = Path(str(ready) + ".p")
        spawn_marker = Path(str(ready) + ".spawn")
        c_pid_file = Path(str(ready) + ".c")
        c_marker = Path(str(c_pid_file) + ".marker")
        d_pid_file = Path(str(c_pid_file) + ".d")
        d_marker = Path(str(d_pid_file) + ".marker")
        e_pid_file = Path(str(d_pid_file) + ".e")
        e_code = (
            "import signal, sys, time\n"
            "signal.signal(signal.SIGTERM, signal.SIG_IGN)\n"
            "time.sleep(60)\n"
        )
        d_script = (
            "import os, pathlib, signal, subprocess, sys, time\n"
            + ATOMIC_PID_WRITE
            + "d_marker = pathlib.Path(sys.argv[1])\n"
            "e_pid = pathlib.Path(sys.argv[2])\n"
            "e_code = " + repr(e_code) + "\n"
            "signal.signal(signal.SIGTERM, signal.SIG_IGN)\n"
            "while not d_marker.exists():\n"
            "    time.sleep(0.01)\n"
            "child = subprocess.Popen(\n"
            "    [sys.executable, '-c', e_code],\n"
            "    stdout=subprocess.DEVNULL,\n"
            "    stderr=subprocess.DEVNULL,\n"
            "    start_new_session=True,\n"
            ")\n"
            "_write_pid(e_pid, child.pid)\n"
        )
        c_script = (
            "import os, pathlib, signal, subprocess, sys, time\n"
            + ATOMIC_PID_WRITE
            + "c_marker = pathlib.Path(sys.argv[1])\n"
            "d_pid = pathlib.Path(sys.argv[2])\n"
            "d_marker = pathlib.Path(sys.argv[3])\n"
            "e_pid = pathlib.Path(sys.argv[4])\n"
            "d_script = " + repr(d_script) + "\n"
            "signal.signal(signal.SIGTERM, signal.SIG_IGN)\n"
            "while not c_marker.exists():\n"
            "    time.sleep(0.01)\n"
            "child = subprocess.Popen(\n"
            "    [sys.executable, '-c', d_script, str(d_marker), str(e_pid)],\n"
            "    stdout=subprocess.DEVNULL,\n"
            "    stderr=subprocess.DEVNULL,\n"
            "    start_new_session=True,\n"
            ")\n"
            "_write_pid(d_pid, child.pid)\n"
        )
        if reap_children:
            p_tail = (
                "while True:\n"
                "    try:\n"
                "        os.waitpid(-1, os.WNOHANG)\n"
                "    except ChildProcessError:\n"
                "        pass\n"
                "    time.sleep(0.01)\n"
            )
        else:
            p_tail = "while True:\n    time.sleep(1)\n"
        p_script = (
            "import ctypes, os, pathlib, signal, subprocess, sys, time\n"
            + ATOMIC_PID_WRITE
            + "libc = ctypes.CDLL(None, use_errno=True)\n"
            "libc.prctl(36, 1, 0, 0, 0)\n"
            "p_ready = pathlib.Path(sys.argv[1])\n"
            "spawn_marker = pathlib.Path(sys.argv[2])\n"
            "marker_value = sys.argv[3]\n"
            "p_pid = pathlib.Path(sys.argv[4])\n"
            "c_pid = pathlib.Path(sys.argv[5])\n"
            "c_marker = pathlib.Path(sys.argv[6])\n"
            "d_pid = pathlib.Path(sys.argv[7])\n"
            "d_marker = pathlib.Path(sys.argv[8])\n"
            "e_pid = pathlib.Path(sys.argv[9])\n"
            "c_script = " + repr(c_script) + "\n"
            "signal.signal(signal.SIGTERM, signal.SIG_IGN)\n"
            "_write_pid(p_pid, os.getpid())\n"
            "p_ready.write_text('ready')\n"
            "while not spawn_marker.exists():\n"
            "    time.sleep(0.01)\n"
            "child_env = dict(os.environ)\n"
            "child_env['VIBE_CHAT_JOB_TOKEN'] = marker_value\n"
            "child = subprocess.Popen(\n"
            "    [sys.executable, '-c', c_script, str(c_marker), str(d_pid), "
            "str(d_marker), str(e_pid)],\n"
            "    env=child_env,\n"
            "    stdout=subprocess.DEVNULL,\n"
            "    stderr=subprocess.DEVNULL,\n"
            "    start_new_session=True,\n"
            ")\n"
            "_write_pid(c_pid, child.pid)\n"
            + p_tail
        )
        env = {
            key: value
            for key, value in os.environ.items()
            if key != "VIBE_CHAT_JOB_TOKEN"
        }
        proc = subprocess.Popen(
            [
                sys.executable,
                "-c",
                p_script,
                str(p_ready),
                str(spawn_marker),
                str(job_marker),
                str(p_pid_file),
                str(c_pid_file),
                str(c_marker),
                str(d_pid_file),
                str(d_marker),
                str(e_pid_file),
            ],
            env=env,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )

        def cleanup():
            for pid_file in (e_pid_file, d_pid_file, c_pid_file, p_pid_file):
                try:
                    if pid_file.exists():
                        pid = int(pid_file.read_text(encoding="utf-8"))
                        os.kill(pid, signal.SIGKILL)
                except (OSError, ValueError):
                    pass
            try:
                if proc.poll() is None:
                    proc.kill()
                proc.wait(timeout=5)
            except (OSError, subprocess.SubprocessError):
                pass

        self.addCleanup(cleanup)
        deadline = time.time() + 10
        while not p_ready.exists():
            if proc.poll() is not None:
                raise AssertionError("Der Subreaper-Prozess endete vorzeitig")
            if time.time() > deadline:
                raise AssertionError("Der Subreaper-Prozess wurde nicht bereit")
            time.sleep(0.01)
        if not spawn_on_marker:
            spawn_marker.write_text("spawn", encoding="utf-8")
            deadline = time.time() + 5
            while time.time() < deadline and not c_pid_file.exists():
                time.sleep(0.01)
            if not c_pid_file.exists():
                raise AssertionError("P startete kein Kind C")
        return (
            proc,
            p_ready,
            spawn_marker,
            c_pid_file,
            c_marker,
            d_pid_file,
            d_marker,
            e_pid_file,
        )

    def spawn_forking_child_tree(self):
        """Führer mit Kind P in neuer Sitzung, das auf Marker ein Kind C forkt.

        Der Führer wartet auf ``<ready>.leader`` und endet dann mit Exit 0.
        P ignoriert SIGTERM, wartet auf ``<p_pid_file>.marker``, forkt C in
        einer weiteren neuen Sitzung, meldet dessen PID in
        ``<p_pid_file>.c`` und endet. Rückgabe:
        ``(spawn, calls, spawned, p_pid_file, p_marker, c_pid_file, leader_marker)``.
        """
        ready = Path(self.tmp.name) / ("fork-gap-" + str(time.time_ns()))
        p_pid_file = Path(str(ready) + ".p")
        p_ready = Path(str(ready) + ".pready")
        p_marker = Path(str(p_pid_file) + ".marker")
        c_pid_file = Path(str(p_pid_file) + ".c")
        leader_marker = Path(str(ready) + ".leader")
        child_code = (
            "import signal, sys, time\n"
            "signal.signal(signal.SIGTERM, signal.SIG_IGN)\n"
            "time.sleep(60)\n"
        )
        p_script = (
            "import os, pathlib, signal, subprocess, sys, time\n"
            + ATOMIC_PID_WRITE
            + "p_pid = pathlib.Path(sys.argv[1])\n"
            "p_ready = pathlib.Path(sys.argv[2])\n"
            "marker = pathlib.Path(sys.argv[3])\n"
            "c_pid = pathlib.Path(sys.argv[4])\n"
            "child_code = " + repr(child_code) + "\n"
            "signal.signal(signal.SIGTERM, signal.SIG_IGN)\n"
            "_write_pid(p_pid, os.getpid())\n"
            "p_ready.write_text('ready')\n"
            "while not marker.exists():\n"
            "    time.sleep(0.01)\n"
            "child = subprocess.Popen(\n"
            "    [sys.executable, '-c', child_code],\n"
            "    stdout=subprocess.DEVNULL,\n"
            "    stderr=subprocess.DEVNULL,\n"
            "    start_new_session=True,\n"
            ")\n"
            "_write_pid(c_pid, child.pid)\n"
        )
        leader_script = (
            "import pathlib, subprocess, sys, time\n"
            "ready = pathlib.Path(sys.argv[1])\n"
            "p_pid = pathlib.Path(str(ready) + '.p')\n"
            "p_ready = pathlib.Path(str(ready) + '.pready')\n"
            "p_marker = pathlib.Path(str(p_pid) + '.marker')\n"
            "c_pid = pathlib.Path(str(p_pid) + '.c')\n"
            "leader_marker = pathlib.Path(str(ready) + '.leader')\n"
            "p_script = " + repr(p_script) + "\n"
            "p = subprocess.Popen(\n"
            "    [sys.executable, '-c', p_script, str(p_pid), str(p_ready), "
            "str(p_marker), str(c_pid)],\n"
            "    stdout=subprocess.DEVNULL,\n"
            "    stderr=subprocess.DEVNULL,\n"
            "    start_new_session=True,\n"
            ")\n"
            "deadline = time.time() + 10\n"
            "while not p_ready.exists():\n"
            "    if p.poll() is not None:\n"
            "        raise SystemExit(2)\n"
            "    if time.time() > deadline:\n"
            "        raise SystemExit(3)\n"
            "    time.sleep(0.01)\n"
            "ready.write_text('ready')\n"
            "while not leader_marker.exists():\n"
            "    time.sleep(0.01)\n"
        )
        calls = []
        spawned = []

        def spawn(argv, **kwargs):
            calls.append(list(argv))
            proc = subprocess.Popen(
                [sys.executable, "-c", leader_script, str(ready)], **kwargs
            )
            spawned.append(proc)

            def cleanup():
                for pid_file in (c_pid_file, p_pid_file):
                    try:
                        if pid_file.exists():
                            pid = int(pid_file.read_text(encoding="utf-8"))
                            os.kill(pid, signal.SIGKILL)
                    except (OSError, ValueError):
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
                        "Der Führer endete vor der Bereitschaft: "
                        + str(proc.returncode)
                    )
                if time.time() > deadline:
                    raise AssertionError("Der Führer wurde nicht bereit")
                time.sleep(0.01)
            return proc

        return (
            spawn,
            calls,
            spawned,
            p_pid_file,
            p_marker,
            c_pid_file,
            leader_marker,
        )

    def fork_on_first_tree_gone(self, p_pid, p_marker, c_pid_file):
        """Hüllt ``_tree_gone``: beim ersten Aufruf forkt P ein Kind C."""
        real_tree_gone = vibe_chat._tree_gone
        lock = threading.Lock()
        state = {"triggered": False}

        def hook(proc, tracker):
            trigger = False
            with lock:
                if not state["triggered"]:
                    state["triggered"] = True
                    trigger = True
            if trigger:
                p_marker.write_text("fork", encoding="utf-8")
                deadline = time.time() + 5
                while time.time() < deadline and not c_pid_file.exists():
                    time.sleep(0.01)
                exit_deadline = time.time() + 2
                while time.time() < exit_deadline and self.pid_alive(p_pid):
                    time.sleep(0.01)
            return real_tree_gone(proc, tracker)

        return hook, state

    def spawn_delayed_chain_tree(
        self, leader_exits_after_marker=False, three_level=False
    ):
        """Führer -> C (per Marker) -> D (per Marker), alle in neuen Sitzungen.

        Der Führer schreibt sofort Bereitschaft und forkt C erst nach
        ``fork_marker``; C schreibt seine PID, wartet auf ``c_marker``, forkt
        dann D in neuer Sitzung, meldet dessen PID in ``d_pid_file`` und endet.
        Mit ``three_level`` wartet D auf ``d_marker``, forkt E in neuer Sitzung,
        meldet dessen PID in ``e_pid_file`` und endet. Rückgabe:
        ``(spawn, calls, spawned, fork_marker, exit_marker, c_pid_file, c_marker,
        d_pid_file, d_marker, e_pid_file)``.
        """
        ready = Path(self.tmp.name) / ("chain-" + str(time.time_ns()))
        fork_marker = Path(str(ready) + ".fork")
        exit_marker = Path(str(ready) + ".exit")
        c_pid_file = Path(str(ready) + ".c")
        c_ready = Path(str(ready) + ".cready")
        c_marker = Path(str(c_pid_file) + ".marker")
        d_pid_file = Path(str(c_pid_file) + ".d")
        d_marker = Path(str(d_pid_file) + ".marker")
        e_pid_file = Path(str(d_pid_file) + ".e")
        if three_level:
            d_code = (
                "import os, pathlib, signal, subprocess, sys, time\n"
                + ATOMIC_PID_WRITE
                + "d_marker = pathlib.Path(sys.argv[1])\n"
                "e_pid = pathlib.Path(sys.argv[2])\n"
                "e_code = 'import signal, sys, time; "
                "signal.signal(signal.SIGTERM, signal.SIG_IGN); time.sleep(60)'\n"
                "signal.signal(signal.SIGTERM, signal.SIG_IGN)\n"
                "while not d_marker.exists():\n"
                "    time.sleep(0.01)\n"
                "child = subprocess.Popen(\n"
                "    [sys.executable, '-c', e_code],\n"
                "    stdout=subprocess.DEVNULL,\n"
                "    stderr=subprocess.DEVNULL,\n"
                "    start_new_session=True,\n"
                ")\n"
                "_write_pid(e_pid, child.pid)\n"
            )
            d_args = ", sys.argv[4], sys.argv[5]"
        else:
            d_code = (
                "import signal, sys, time\n"
                "signal.signal(signal.SIGTERM, signal.SIG_IGN)\n"
                "time.sleep(60)\n"
            )
            d_args = ""
        c_script = (
            "import os, pathlib, signal, subprocess, sys, time\n"
            + ATOMIC_PID_WRITE
            + "c_ready = pathlib.Path(sys.argv[1])\n"
            "c_marker = pathlib.Path(sys.argv[2])\n"
            "d_pid = pathlib.Path(sys.argv[3])\n"
            "d_code = " + repr(d_code) + "\n"
            "signal.signal(signal.SIGTERM, signal.SIG_IGN)\n"
            "c_ready.write_text('ready')\n"
            "while not c_marker.exists():\n"
            "    time.sleep(0.01)\n"
            "child = subprocess.Popen(\n"
            "    [sys.executable, '-c', d_code" + d_args + "],\n"
            "    stdout=subprocess.DEVNULL,\n"
            "    stderr=subprocess.DEVNULL,\n"
            "    start_new_session=True,\n"
            ")\n"
            "_write_pid(d_pid, child.pid)\n"
        )
        if leader_exits_after_marker:
            tail = (
                "while not exit_marker.exists():\n"
                "    time.sleep(0.01)\n"
                "raise SystemExit(0)\n"
            )
        else:
            tail = "while True:\n    time.sleep(1)\n"
        leader_script = (
            "import os, pathlib, subprocess, sys, time\n"
            + ATOMIC_PID_WRITE
            + "ready = pathlib.Path(sys.argv[1])\n"
            "fork_marker = pathlib.Path(sys.argv[2])\n"
            "exit_marker = pathlib.Path(sys.argv[3])\n"
            "c_pid = pathlib.Path(sys.argv[4])\n"
            "c_ready = pathlib.Path(sys.argv[5])\n"
            "c_marker = pathlib.Path(sys.argv[6])\n"
            "d_pid = pathlib.Path(sys.argv[7])\n"
            "d_marker = pathlib.Path(str(d_pid) + '.marker')\n"
            "e_pid = pathlib.Path(str(d_pid) + '.e')\n"
            "c_script = " + repr(c_script) + "\n"
            "ready.write_text('ready')\n"
            "while not fork_marker.exists():\n"
            "    time.sleep(0.01)\n"
            "child = subprocess.Popen(\n"
            "    [sys.executable, '-c', c_script, str(c_ready), str(c_marker), "
            "str(d_pid), str(d_marker), str(e_pid)],\n"
            "    stdout=subprocess.DEVNULL,\n"
            "    stderr=subprocess.DEVNULL,\n"
            "    start_new_session=True,\n"
            ")\n"
            "_write_pid(c_pid, child.pid)\n"
            "deadline = time.time() + 10\n"
            "while not c_ready.exists():\n"
            "    if child.poll() is not None:\n"
            "        raise SystemExit(2)\n"
            "    if time.time() > deadline:\n"
            "        raise SystemExit(3)\n"
            "    time.sleep(0.01)\n"
            + tail
        )
        calls = []
        spawned = []

        def spawn(argv, **kwargs):
            calls.append(list(argv))
            proc = subprocess.Popen(
                [
                    sys.executable,
                    "-c",
                    leader_script,
                    str(ready),
                    str(fork_marker),
                    str(exit_marker),
                    str(c_pid_file),
                    str(c_ready),
                    str(c_marker),
                    str(d_pid_file),
                ],
                **kwargs,
            )
            spawned.append(proc)

            def cleanup():
                for pid_file in (e_pid_file, d_pid_file, c_pid_file):
                    try:
                        if pid_file.exists():
                            pid = int(pid_file.read_text(encoding="utf-8"))
                            os.kill(pid, signal.SIGKILL)
                    except (OSError, ValueError):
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
                        "Der Führer endete vor der Bereitschaft: "
                        + str(proc.returncode)
                    )
                if time.time() > deadline:
                    raise AssertionError("Der Führer wurde nicht bereit")
                time.sleep(0.01)
            return proc

        return (
            spawn,
            calls,
            spawned,
            fork_marker,
            exit_marker,
            c_pid_file,
            c_marker,
            d_pid_file,
            d_marker,
            e_pid_file,
        )

    def pause_environ_token_on_fork(self, c_pid, c_marker, d_pid_file):
        """Pausiert den ersten Token-Scan für C, lässt C D forken und enden."""
        real_probe = vibe_chat._proc_environ_token
        lock = threading.Lock()
        state = {"paused": False}

        def wrapped(pid, token):
            pause_here = False
            with lock:
                if not state["paused"] and pid == c_pid:
                    state["paused"] = True
                    pause_here = True
            if pause_here:
                c_marker.write_text("fork", encoding="utf-8")
                deadline = time.time() + 5
                while time.time() < deadline and not d_pid_file.exists():
                    time.sleep(0.01)
                exit_deadline = time.time() + 2
                while time.time() < exit_deadline and self.pid_alive(c_pid):
                    time.sleep(0.01)
            return real_probe(pid, token)

        return wrapped, state

    def pause_environ_token_on_chain(self, stages):
        """Pausiert Token-Scans gestaffelt an mehreren Ketten-PIDs.

        Jede Stage ist ``{"pid": int|None, "pid_file": Path|None, "marker":
        Path, "child_file": Path}``; ``pid_file`` wird erst beim Eintreffen
        gelesen, damit die nächste Stufe nach dem Fork dynamisch bekannt wird.
        """
        real_probe = vibe_chat._proc_environ_token
        lock = threading.Lock()
        state = {"paused": 0, "triggered": [False] * len(stages)}

        def wrapped(pid, token):
            trigger = None
            with lock:
                for index, stage in enumerate(stages):
                    if state["triggered"][index]:
                        continue
                    target = stage.get("pid")
                    if target is None and stage.get("pid_file") is not None:
                        try:
                            target = int(
                                Path(stage["pid_file"]).read_text(
                                    encoding="utf-8"
                                )
                            )
                        except (OSError, ValueError):
                            continue
                    if target == pid:
                        state["triggered"][index] = True
                        state["paused"] += 1
                        trigger = stage
                        break
            if trigger is not None:
                trigger["marker"].write_text("fork", encoding="utf-8")
                deadline = time.time() + 5
                while (
                    time.time() < deadline
                    and not trigger["child_file"].exists()
                ):
                    time.sleep(0.01)
                exit_deadline = time.time() + 2
                while (
                    time.time() < exit_deadline
                    and self.pid_alive(pid)
                ):
                    time.sleep(0.01)
            return real_probe(pid, token)

        return wrapped, state

    def pause_proc_stat_on_enumeration(
        self, c_pid_file, c_marker, d_pid_file, d_marker, e_pid_file
    ):
        """Pausiert den ersten ``_proc_stat``-Aufruf für C und danach für D.

        C forkt D und endet, bevor der erste Stat für C zurückkehrt; D forkt E
        und endet, bevor der erste Stat für D zurückkehrt. Beide PIDs standen
        bereits in der ``listdir``-Namensliste, fehlen aber in der Tabelle.
        """
        real_stat = vibe_chat._proc_stat
        lock = threading.Lock()
        state = {"paused": 0, "c": False, "d": False}

        def target_of(pid_file):
            try:
                return int(Path(pid_file).read_text(encoding="utf-8"))
            except (OSError, ValueError):
                return None

        def wrapped(pid):
            trigger = None
            with lock:
                if not state["c"]:
                    target = target_of(c_pid_file)
                    if target is not None and pid == target:
                        state["c"] = True
                        state["paused"] += 1
                        trigger = (pid, c_marker, d_pid_file)
                if trigger is None and state["c"] and not state["d"]:
                    target = target_of(d_pid_file)
                    if target is not None and pid == target:
                        state["d"] = True
                        state["paused"] += 1
                        trigger = (pid, d_marker, e_pid_file)
            if trigger is not None:
                target_pid, marker, child_file = trigger
                marker.write_text("fork", encoding="utf-8")
                deadline = time.time() + 5
                while time.time() < deadline and not child_file.exists():
                    time.sleep(0.01)
                exit_deadline = time.time() + 2
                while (
                    time.time() < exit_deadline
                    and not self.pid_dead_or_zombie(target_pid)
                ):
                    time.sleep(0.01)
            return real_stat(pid)

        return wrapped, state

    def proc_unavailable_patches(self):
        """Patcht die Produktions-Prozessabfragen so, als wäre ``/proc`` weg.

        ``isdir('/proc')`` liefert ``False``, ``listdir('/proc')`` und jeder
        Lesezugriff auf ``/proc/...`` scheitern mit ``PermissionError``; andere
        Pfade werden unverändert durchgereicht.
        """
        real_isdir = os.path.isdir
        real_listdir = os.listdir
        real_open = builtins.open

        def fake_isdir(path):
            try:
                text = os.fspath(path)
            except TypeError:
                text = ""
            if text == "/proc":
                return False
            return real_isdir(path)

        def fake_listdir(path="."):
            try:
                text = os.fspath(path)
            except TypeError:
                text = ""
            if text == "/proc":
                raise PermissionError(13, "proc nicht lesbar", text)
            return real_listdir(path)

        def fake_open(file, *args, **kwargs):
            try:
                text = os.fspath(file)
            except TypeError:
                text = ""
            if isinstance(text, str) and (
                text == "/proc" or text.startswith("/proc/")
            ):
                raise PermissionError(13, "proc nicht lesbar", text)
            return real_open(file, *args, **kwargs)

        return (
            mock.patch.object(os.path, "isdir", new=fake_isdir),
            mock.patch.object(os, "listdir", new=fake_listdir),
            mock.patch.object(builtins, "open", new=fake_open),
        )

    def pid_dead_or_zombie(self, pid):
        """Wahr, wenn die PID verschwunden oder Zombie (also nicht mehr aktiv) ist."""
        if not self.pid_alive(pid):
            return True
        try:
            stat_text = Path("/proc/" + str(pid) + "/stat").read_text(
                encoding="utf-8", errors="replace"
            )
        except OSError:
            return True
        end = stat_text.rfind(")")
        return end >= 0 and stat_text[end + 2 : end + 3] == "Z"

    def wait_pid_dead_or_zombie(self, pid, message, timeout=5):
        """Wartet, bis eine PID beendet oder Zombie ist, und schlägt sonst fehl."""
        deadline = time.time() + timeout
        while time.time() < deadline:
            if self.pid_dead_or_zombie(pid):
                return
            time.sleep(0.01)
        self.fail(message)

    def wait_pid_dead(self, pid, message, timeout=2):
        """Wartet kurz auf das bestätigte Ende einer PID und schlägt sonst fehl."""
        deadline = time.time() + timeout
        while time.time() < deadline:
            if not self.pid_alive(pid):
                return
            time.sleep(0.01)
        self.fail(message)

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
        """Vorbedingung: Die Auftragsdatei meldet einen laufenden Auftrag
        derselben Besitzerinstanz, ohne lokalen ``JOBS``-Eintrag; danach einen
        terminalen Fehlerauftrag.

        Aktion: ``job_view`` abfragen.

        Erwartung: Der persistierte laufende Auftrag bleibt ``running``, ist
        aber nicht abbrechbar (``can_cancel=false``); ein terminaler Auftrag
        ist ebenfalls nicht abbrechbar.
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
            agent_pid=0,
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

        self.assertTrue(proc.terminated.is_set(), "Der Prozess wurde nicht beendet")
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
                lambda snapshot: snapshot["state"] != "running"
                or snapshot.get("code") == "job.stop_failed"
            )

        self.assertTrue(proc.terminated.is_set(), "Der Prozess wurde nicht beendet")
        self.assertTrue(
            proc.killed.is_set(), "Die fehlgeschlagene Beendigung wurde nicht eskaliert"
        )
        self.assertEqual("running", view["state"], view)
        self.assertNotEqual("job.timeout", view.get("code"), view)
        self.assertEqual("job.stop_failed", view.get("code"), view)
        self.assertTrue(view["message"], "Der fehlgeschlagene Stopp hat keine Meldung")
        self.assertEqual("timeout", view.get("params", {}).get("reason"), view)

        data = self.wait_job_file_condition(
            lambda snapshot: snapshot.get("state") != "running"
            or snapshot.get("code") == "job.stop_failed"
        )
        self.assertEqual("running", data.get("state"), data)
        self.assertNotEqual("job.timeout", data.get("code"), data)
        self.assertEqual("job.stop_failed", data.get("code"), data)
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

    @unittest.skipUnless(
        linux_pidfd_tree_available(),
        "Linux pidfd und lesbares /proc für Prozessbaum-Stopp nötig",
    )
    def test_cancel_stops_new_session_descendant_tree_and_spares_outsider(self):
        """Vorbedingung: Ein realer Baum wie im Sandbox-Lauf: Führer in eigener
        Sitzung, Kind und Enkelkind in einer neuen Sitzung/Prozessgruppe, beide
        SIGTERM-trotzend; dazu ein fremder Prozess in eigener Sitzung.

        Aktion: Auftrag starten und ``cancel_job`` aufrufen.

        Erwartung: Der Auftrag meldet ``cancelled``/``job.cancelled``, Kind und
        Enkelkind sind tot, der fremde Prozess lebt weiter.
        """
        spawn, calls, spawned, _ready, meta = self.spawn_new_session_tree(
            child_ignores=True, grandchild_ignores=True
        )
        outsider = self.spawn_outsider()
        with mock.patch.object(vibe_chat, "STOP_GRACE", 0.2):
            job = vibe_chat.start_job(
                self.runtime, self.sid, "Hallo", popen=spawn
            )
            self.assertEqual("running", job["state"], job)
            self.assertEqual(1, len(calls))
            data = json.loads(meta.read_text(encoding="utf-8"))
            child, grandchild = data["child"], data["grandchild"]
            self.assertTrue(self.pid_alive(child), "Das Kind lebte vor dem Abbruch nicht")
            self.assertTrue(
                self.pid_alive(grandchild), "Das Enkelkind lebte vor dem Abbruch nicht"
            )
            view = vibe_chat.cancel_job(self.sid)

        self.assertEqual("cancelled", view["state"], view)
        self.assertEqual("job.cancelled", view["code"], view)
        self.assertIsNotNone(spawned[0].poll(), "Der Führer läuft noch")
        self.wait_pid_dead(child, "Das Kind in der neuen Sitzung lebte nach dem Abbruch noch")
        self.wait_pid_dead(
            grandchild, "Das Enkelkind in der neuen Sitzung lebte nach dem Abbruch noch"
        )
        self.assertIsNone(
            outsider.poll(), "Der fremde Prozess wurde mitbeendet"
        )

    @unittest.skipUnless(
        linux_pidfd_tree_available(),
        "Linux pidfd und lesbares /proc für Prozessbaum-Stopp nötig",
    )
    def test_timeout_stops_new_session_descendant_tree_and_spares_outsider(self):
        """Vorbedingung: Ein realer Baum wie im Sandbox-Lauf: Führer in eigener
        Sitzung, Kind und Enkelkind in einer neuen Sitzung/Prozessgruppe, beide
        SIGTERM-trotzend; dazu ein fremder Prozess in eigener Sitzung.

        Aktion: Auftrag mit kurzem Zeitlimit starten und abwarten.

        Erwartung: Zustand ``error``/``job.timeout`` mit Parametern; Kind und
        Enkelkind sind tot, der fremde Prozess lebt weiter.
        """
        spawn, calls, spawned, _ready, meta = self.spawn_new_session_tree(
            child_ignores=True, grandchild_ignores=True
        )
        outsider = self.spawn_outsider()
        with mock.patch.object(vibe_chat, "STOP_GRACE", 0.2):
            job = vibe_chat.start_job(
                self.runtime, self.sid, "Hallo", popen=spawn, timeout=0.4
            )
            self.assertEqual("running", job["state"], job)
            self.assertEqual(1, len(calls))
            data = json.loads(meta.read_text(encoding="utf-8"))
            child, grandchild = data["child"], data["grandchild"]
            self.assertTrue(self.pid_alive(child), "Das Kind lebte vor dem Timeout nicht")
            self.assertTrue(
                self.pid_alive(grandchild), "Das Enkelkind lebte vor dem Timeout nicht"
            )
            view = self.wait_job("error", "job.timeout", timeout=5)

        self.assertAlmostEqual(
            0.4, float(view["params"].get("seconds")), places=3
        )
        self.assertIsNotNone(spawned[0].poll(), "Der Führer läuft noch")
        self.wait_pid_dead(child, "Das Kind in der neuen Sitzung lebte nach dem Timeout noch")
        self.wait_pid_dead(
            grandchild, "Das Enkelkind in der neuen Sitzung lebte nach dem Timeout noch"
        )
        self.assertIsNone(
            outsider.poll(), "Der fremde Prozess wurde mitbeendet"
        )

    @unittest.skipUnless(
        linux_pidfd_tree_available(),
        "Linux pidfd und lesbares /proc für Prozessbaum-Stopp nötig",
    )
    def test_timeout_confirms_tree_stop_and_ignores_late_text(self):
        """Vorbedingung: Ein realer Baum: Der Führer gibt auf SIGTERM eine
        späte JSON-Textzeile aus und endet mit Exit 0, sein Kind und Enkelkind
        in einer neuen Sitzung trotzen SIGTERM.

        Aktion: Auftrag mit kurzem Zeitlimit und langer Stopp-Gnadenzeit
        starten und abwarten.

        Erwartung: Der Auftrag endet erst nach bestätigtem Baumstopp als
        ``error``/``job.timeout`` (nicht ``done``/``job.exit``); der späte Text
        landet nicht im Sitzungsverlauf; Kind und Enkelkind sind tot.
        """
        late_text = "VERSPAETET-GH-474"
        spawn, calls, spawned, _ready, meta = self.spawn_new_session_tree(
            child_ignores=True, grandchild_ignores=True, late_text=late_text
        )
        with mock.patch.object(vibe_chat, "STOP_GRACE", 0.4):
            job = vibe_chat.start_job(
                self.runtime, self.sid, "Hallo", popen=spawn, timeout=0.4
            )
            self.assertEqual("running", job["state"], job)
            self.assertEqual(1, len(calls))
            data = json.loads(meta.read_text(encoding="utf-8"))
            child, grandchild = data["child"], data["grandchild"]
            view = self.wait_job("error", "job.timeout", timeout=5)

        self.assertEqual("error", view["state"], view)
        self.assertEqual("job.timeout", view["code"], view)
        persisted = self.wait_persisted("error", "job.timeout")
        self.assertAlmostEqual(
            0.4, float(persisted["params"].get("seconds")), places=3
        )
        time.sleep(0.1)
        record = vibe_chat.load_session(self.runtime, self.sid)
        stored = json.dumps(record, ensure_ascii=False)
        self.assertNotIn(
            late_text,
            stored,
            "Später Text nach dem Timeout wurde in den Sitzungsverlauf übernommen",
        )
        self.assertIsNotNone(spawned[0].poll(), "Der Führer läuft noch")
        self.wait_pid_dead(child, "Das Kind in der neuen Sitzung lebte nach dem Timeout noch")
        self.wait_pid_dead(
            grandchild, "Das Enkelkind in der neuen Sitzung lebte nach dem Timeout noch"
        )

    @unittest.skipUnless(
        linux_pidfd_tree_available(),
        "Linux pidfd und lesbares /proc für Prozessbaum-Stopp nötig",
    )
    def test_timeout_ignores_late_text_from_sigterm_ignoring_process(self):
        """Vorbedingung: Ein realer Prozess ignoriert SIGTERM im Handler und
        gibt dabei eine JSON-Textzeile aus (er bleibt am Leben); das Zeitlimit
        ist kurz und die Stopp-Gnadenzeit lang genug für die Zeile.

        Aktion: Auftrag starten, das Timeout-Ende abwarten und danach
        Sitzungsverlauf und Prozesszustand prüfen.

        Erwartung: Der Auftrag endet als ``error``/``job.timeout``, der späte
        Text steht nicht im Sitzungsverlauf und der Prozess ist tot.
        """
        late_text = "SPAET-SIGTERM-GH-474"
        script = (
            "import json, pathlib, signal, sys, time\n"
            "ready = pathlib.Path(sys.argv[1])\n"
            "late = " + repr(late_text) + "\n"
            "def handler(signum, frame):\n"
            "    print(json.dumps({'type': 'text', 'part': {'text': late}, "
            "'sessionID': 'ses_late'}), flush=True)\n"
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
        self.assertIsNotNone(
            spawned[0].poll(),
            "Der SIGTERM-trotzende Prozess lief nach dem Timeout weiter",
        )

    @unittest.skipUnless(
        linux_pidfd_tree_available(),
        "Linux pidfd und lesbares /proc für Prozessbaum-Stopp nötig",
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

    @unittest.skipUnless(os.name == "posix", "Prozessgruppen gibt es nur unter POSIX")
    def test_leader_exit_before_stop_capture_with_live_child_fails_closed(self):
        """Vorbedingung: Der Führer beendet sich vor dem Stopp, während sein
        Kind in einer neuen Sitzung weiterlebt und den Ausgabestrom offen hält.

        Aktion: ``job_view`` und Ersatzstart prüfen, dann ``cancel_job``
        aufrufen und erneut prüfen.

        Erwartung: Der Auftrag wird weder ``done``/``error`` noch
        ``cancelled``; er bleibt ``running`` und blockiert Ersatzstarts ohne
        Spawn. Auch der Abbruch bleibt blockierend (nicht ``job.cancelled``).
        """
        spawn, calls, spawned, child_pid_file = (
            self.spawn_leader_exits_with_new_session_child()
        )
        job = vibe_chat.start_job(
            self.runtime, self.sid, "Hallo", popen=spawn
        )
        self.assertEqual("running", job["state"], job)
        self.assertEqual(1, len(calls))
        leader = spawned[0]
        leader.wait(timeout=5)
        self.assertEqual(0, leader.returncode)
        child = int(child_pid_file.read_text(encoding="utf-8"))
        self.assertTrue(self.pid_alive(child), "Das Kind lebte nicht mehr")

        before = vibe_chat.job_view(self.runtime, self.sid)
        self.assertIsNotNone(before)
        self.assertEqual("running", before["state"], before)
        retry_before = FakePopen(FakeProcess())
        with self.assertRaises(ValueError):
            vibe_chat.start_job(
                self.runtime, self.sid, "Hallo", popen=retry_before
            )
        self.assertEqual(
            [], retry_before.calls, "Trotz lebendem Kind wurde gestartet"
        )

        with mock.patch.object(vibe_chat, "STOP_GRACE", 0.1):
            view = vibe_chat.cancel_job(self.sid)
        self.assertEqual("running", view["state"], view)
        self.assertNotEqual("job.cancelled", view.get("code"), view)
        self.assertTrue(view["message"], view)

        retry_after = FakePopen(FakeProcess())
        with self.assertRaises(ValueError):
            vibe_chat.start_job(
                self.runtime, self.sid, "Hallo", popen=retry_after
            )
        self.assertEqual(
            [], retry_after.calls, "Trotz lebendem Kind wurde nach Abbruch gestartet"
        )

    @unittest.skipUnless(os.name == "posix", "Prozessgruppen gibt es nur unter POSIX")
    def test_cancel_without_proc_fails_closed_and_blocks_replacement(self):
        """Vorbedingung: Ein realer Prozess läuft; ``/proc`` ist während des
        Abbruchs nicht lesbar/verfügbar, so dass die vollständige
        Baumzugehörigkeit nicht festgestellt werden kann.

        Aktion: ``cancel_job`` und einen Ersatzstart ausführen.

        Erwartung: Der Auftrag bleibt blockierend ``running`` mit sichtbarem
        ``job.stop_failed`` (Grund ``cancel``) und wird nicht ``cancelled``;
        der Ersatzstart wird ohne Spawn abgewiesen; der reale Prozess wird im
        ``finally`` aufgeräumt.
        """
        script = (
            "import pathlib, sys, time\n"
            "pathlib.Path(sys.argv[1]).write_text('ready')\n"
            "while True:\n"
            "    time.sleep(1)\n"
        )
        spawn, calls, spawned = self.real_script_spawn(script)
        proc = None
        try:
            job = vibe_chat.start_job(
                self.runtime, self.sid, "Hallo", popen=spawn
            )
            self.assertEqual("running", job["state"], job)
            self.assertEqual(1, len(calls))
            proc = spawned[0]
            patches = self.proc_unavailable_patches()
            with (
                patches[0],
                patches[1],
                patches[2],
                mock.patch.object(vibe_chat, "STOP_GRACE", 0.1),
            ):
                view = vibe_chat.cancel_job(self.sid)
            self.assertEqual("running", view["state"], view)
            self.assertNotEqual("job.cancelled", view.get("code"), view)
            self.assertEqual("job.stop_failed", view.get("code"), view)
            self.assertTrue(view["message"], view)
            self.assertEqual("cancel", view.get("params", {}).get("reason"), view)
            retry_spawn = FakePopen(FakeProcess())
            with self.assertRaises(ValueError):
                vibe_chat.start_job(
                    self.runtime, self.sid, "Hallo", popen=retry_spawn
                )
            self.assertEqual(
                [], retry_spawn.calls, "Trotz unbestätigtem Stopp wurde gestartet"
            )
        finally:
            if proc is not None and proc.poll() is None:
                proc.kill()
                proc.wait(timeout=5)

    @unittest.skipUnless(os.name == "posix", "Prozessgruppen gibt es nur unter POSIX")
    def test_timeout_without_proc_fails_closed_and_blocks_replacement(self):
        """Vorbedingung: Ein realer Prozess läuft mit kurzem Zeitlimit;
        ``/proc`` ist während des Timeout-Stopps nicht lesbar/verfügbar.

        Aktion: Das Zeitlimit abwarten und einen Ersatzstart ausführen.

        Erwartung: Der Auftrag bleibt blockierend ``running`` mit
        ``job.stop_failed`` (Grund ``timeout``) statt ``error``/``job.timeout``;
        der Ersatzstart wird ohne Spawn abgewiesen; der reale Prozess wird im
        ``finally`` aufgeräumt.
        """
        script = (
            "import pathlib, sys, time\n"
            "pathlib.Path(sys.argv[1]).write_text('ready')\n"
            "while True:\n"
            "    time.sleep(1)\n"
        )
        spawn, calls, spawned = self.real_script_spawn(script)
        proc = None
        try:
            patches = self.proc_unavailable_patches()
            with (
                patches[0],
                patches[1],
                patches[2],
                mock.patch.object(vibe_chat, "STOP_GRACE", 0.1),
            ):
                job = vibe_chat.start_job(
                    self.runtime, self.sid, "Hallo", popen=spawn, timeout=0.25
                )
                self.assertEqual("running", job["state"], job)
                self.assertEqual(1, len(calls))
                proc = spawned[0]
                view = self.wait_job_condition(
                    lambda snapshot: snapshot["state"] != "running"
                    or snapshot.get("code") == "job.stop_failed",
                    timeout=5,
                )
            self.assertEqual("running", view["state"], view)
            self.assertNotEqual("job.timeout", view.get("code"), view)
            self.assertEqual("job.stop_failed", view.get("code"), view)
            self.assertTrue(view["message"], view)
            self.assertEqual(
                "timeout", view.get("params", {}).get("reason"), view
            )
            retry_spawn = FakePopen(FakeProcess())
            with self.assertRaises(ValueError):
                vibe_chat.start_job(
                    self.runtime, self.sid, "Hallo", popen=retry_spawn
                )
            self.assertEqual(
                [], retry_spawn.calls, "Trotz unbestätigtem Timeout-Stopp wurde gestartet"
            )
        finally:
            if proc is not None and proc.poll() is None:
                proc.kill()
                proc.wait(timeout=5)

    @unittest.skipUnless(
        linux_pidfd_tree_available(),
        "Linux pidfd und lesbares /proc für Prozessbaum-Stopp nötig",
    )
    def test_tree_stop_does_not_use_numeric_killpg_for_captured_pids(self):
        """Vorbedingung: Ein realer Baum mit Kind und Enkelkind in einer neuen
        Sitzung/Prozessgruppe wird abgebrochen.

        Aktion: ``os.killpg`` verzeichnet jeden Signalaufruf mit Signal ungleich
        0 (Nullprüfungen bleiben erlaubt) und reicht ihn durch.

        Erwartung: Der Baumstopp signalisiert keine erfasste Gruppe numerisch
        per ``killpg``; der Abbruch gelingt dennoch über atomare PID-Identität,
        Kind und Enkelkind sind tot.
        """
        spawn, calls, spawned, _ready, meta = self.spawn_new_session_tree(
            child_ignores=True, grandchild_ignores=True
        )
        killpg_calls = []
        real_killpg = os.killpg

        def record_killpg(pgid, sig):
            if sig != 0:
                killpg_calls.append((pgid, sig))
            return real_killpg(pgid, sig)

        with (
            mock.patch.object(vibe_chat, "STOP_GRACE", 0.2),
            mock.patch.object(os, "killpg", side_effect=record_killpg),
        ):
            job = vibe_chat.start_job(
                self.runtime, self.sid, "Hallo", popen=spawn
            )
            self.assertEqual("running", job["state"], job)
            self.assertEqual(1, len(calls))
            data = json.loads(meta.read_text(encoding="utf-8"))
            child, grandchild = data["child"], data["grandchild"]
            view = vibe_chat.cancel_job(self.sid)

        self.assertEqual(
            [],
            killpg_calls,
            "Der Baumstopp nutzte numerisches killpg: " + repr(killpg_calls),
        )
        self.assertEqual("cancelled", view["state"], view)
        self.wait_pid_dead(child, "Das Kind lebte nach dem Abbruch noch")
        self.wait_pid_dead(grandchild, "Das Enkelkind lebte nach dem Abbruch noch")

    @unittest.skipUnless(
        os.name == "posix" and Path("/proc").is_dir(),
        "PID-Startzeitprüfung braucht POSIX mit /proc",
    )
    def test_stale_captured_pid_starttime_does_not_signal_foreign_outsider(self):
        """Vorbedingung: Ein fremder Prozess läuft in eigener Sitzung. Ein
        Ersatz-Handle trägt dessen PID/PGID; die erste Startzeitabfrage für
        diese PID liefert eine veraltete Startzeit, die aktuelle weicht ab.

        Aktion: Auftrag mit dem Handle starten und abbrechen.

        Erwartung: Der fremde Prozess wird nicht signalisiert und bleibt am
        Leben; der Auftrag wird nicht ``cancelled``, sondern bleibt blockierend
        ``running`` (Identitätsunsicherheit wird fail-closed behandelt).
        """
        outsider = self.spawn_outsider()
        proc = PidBlockingProcess(outsider.pid)
        self.addCleanup(proc.gate.set)
        with mock.patch.object(vibe_chat, "STOP_GRACE", 0.1):
            job = vibe_chat.start_job(
                self.runtime, self.sid, "Hallo", popen=FakePopen(proc)
            )
            self.assertEqual("running", job["state"], job)
            real_stat = vibe_chat._proc_stat
            seen = {"first": True}

            def stale_stat(pid):
                info = real_stat(pid)
                if pid == outsider.pid and seen["first"] and info is not None:
                    seen["first"] = False
                    info = dict(info)
                    info["starttime"] = int(info["starttime"]) + 1000000
                return info

            with mock.patch.object(
                vibe_chat, "_proc_stat", side_effect=stale_stat
            ):
                view = vibe_chat.cancel_job(self.sid)

        self.assertIsNone(
            outsider.poll(),
            "Der fremde Prozess mit nicht passender Startzeit wurde beendet",
        )
        self.assertTrue(
            self.pid_alive(outsider.pid),
            "Der fremde Prozess mit nicht passender Startzeit wurde getötet",
        )
        self.assertEqual("running", view["state"], view)
        self.assertNotEqual("job.cancelled", view.get("code"), view)

    def test_timeout_finalizes_after_monitor_exit_during_active_stop(self):
        """Vorbedingung: Ein Prozess lässt ``wait`` während des aktiven
        Timeout-Stopps zurückkehren, meldet aber ``poll() is None`` über die
        Gnadenzeit hinaus; danach meldet er sein Ende.

        Aktion: Timeout abwarten, das blockierende ``job.stop_failed`` prüfen
        und dann das späte Prozessende melden.

        Erwartung: Zuerst bleibt der Auftrag ``running``/``job.stop_failed``
        (Grund ``timeout``); nach dem späteren Ende wird er gemäß dem
        gespeicherten Stoppgrund als ``error``/``job.timeout`` abgeschlossen.
        """
        proc = StopConfirmationProcess()
        with mock.patch.object(vibe_chat, "STOP_GRACE", 0.05):
            job = vibe_chat.start_job(
                self.runtime, self.sid, "Hallo",
                popen=FakePopen(proc), timeout=0.15,
            )
            self.assertEqual("running", job["state"], job)
            failed = self.wait_job_condition(
                lambda snapshot: snapshot["state"] != "running"
                or snapshot.get("code") == "job.stop_failed",
                timeout=5,
            )
            self.assertEqual("running", failed["state"], failed)
            self.assertEqual("job.stop_failed", failed.get("code"), failed)
            self.assertTrue(failed["message"], failed)
            self.assertEqual(
                "timeout", failed.get("params", {}).get("reason"), failed
            )
            self.assertIsNone(proc.poll())
            proc.exited.set()
            final = self.wait_job_condition(
                lambda snapshot: snapshot["state"] != "running", timeout=2
            )
        self.assertEqual("error", final["state"], final)
        self.assertEqual("job.timeout", final["code"], final)
        self.assertAlmostEqual(
            0.15, float(final["params"].get("seconds")), places=3
        )

    def test_cancel_finalizes_after_monitor_exit_during_active_stop(self):
        """Vorbedingung: Wie beim Timeout lässt ``wait`` während des aktiven
        Abbruchs zurückkehren, während ``poll()`` über die Gnadenzeit ``None``
        bleibt; danach meldet der Prozess sein Ende.

        Aktion: ``cancel_job`` aufrufen, blockierend ``job.stop_failed``
        prüfen und dann das späte Prozessende melden.

        Erwartung: Nach dem späteren Ende wird der Auftrag gemäß dem
        gespeicherten Grund als ``cancelled``/``job.cancelled`` abgeschlossen.
        """
        proc = StopConfirmationProcess()
        with mock.patch.object(vibe_chat, "STOP_GRACE", 0.05):
            job = vibe_chat.start_job(
                self.runtime, self.sid, "Hallo", popen=FakePopen(proc)
            )
            self.assertEqual("running", job["state"], job)
            view = vibe_chat.cancel_job(self.sid)
            self.assertEqual("running", view["state"], view)
            self.assertEqual("job.stop_failed", view.get("code"), view)
            self.assertEqual(
                "cancel", view.get("params", {}).get("reason"), view
            )
            proc.exited.set()
            final = self.wait_job_condition(
                lambda snapshot: snapshot["state"] != "running", timeout=2
            )
        self.assertEqual("cancelled", final["state"], final)
        self.assertEqual("job.cancelled", final["code"], final)

    def test_cancel_takes_over_unconfirmed_timeout_stop(self):
        """Vorbedingung: Ein Timeout-Stopp scheiterte unbestätigt, der Auftrag
        blockiert ``running``/``job.stop_failed`` mit Grund ``timeout`` und es
        läuft kein Stopp mehr; danach meldet der Prozess sein Ende.

        Aktion: ``cancel_job`` aufrufen.

        Erwartung: Der Abbruch übernimmt den inaktiven Stopp und schließt nach
        Bestätigung als ``cancelled``/``job.cancelled`` ab.
        """
        proc = StopConfirmationProcess()
        with mock.patch.object(vibe_chat, "STOP_GRACE", 0.05):
            job = vibe_chat.start_job(
                self.runtime, self.sid, "Hallo",
                popen=FakePopen(proc), timeout=0.15,
            )
            self.assertEqual("running", job["state"], job)
            failed = self.wait_job_condition(
                lambda snapshot: snapshot["state"] != "running"
                or snapshot.get("code") == "job.stop_failed",
                timeout=5,
            )
            self.assertEqual("running", failed["state"], failed)
            self.assertEqual(
                "timeout", failed.get("params", {}).get("reason"), failed
            )
            proc.exited.set()
            view = vibe_chat.cancel_job(self.sid)
        self.assertEqual("cancelled", view["state"], view)
        self.assertEqual("job.cancelled", view["code"], view)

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

    def assert_root_exit_window_blocks(self, mode):
        """Simuliert: Führer wird live gelesen und endet vor dem Baum-Scan.

        Das Kind in neuer Sitzung erbt stdout und bleibt am Leben. Je nach
        ``mode`` (``cancel``/``timeout``) muss der Stopp fail-closed blockieren.
        """
        spawn, calls, spawned, child_pid_file = (
            self.spawn_leader_exits_with_new_session_child(
                leader_exits=False, hold_stdout=True
            )
        )
        real_stat = vibe_chat._proc_stat
        triggered = {"done": False}

        def root_exits_on_capture(pid):
            if spawned and pid == spawned[0].pid and not triggered["done"]:
                info = real_stat(pid)
                if info is not None:
                    triggered["done"] = True
                    spawned[0].kill()
                    try:
                        spawned[0].wait(timeout=5)
                    except (OSError, subprocess.SubprocessError):
                        pass
                    return info
            return real_stat(pid)

        child = None
        try:
            with (
                mock.patch.object(
                    vibe_chat, "_proc_stat", side_effect=root_exits_on_capture
                ),
                mock.patch.object(vibe_chat, "STOP_GRACE", 0.1),
            ):
                if mode == "cancel":
                    job = vibe_chat.start_job(
                        self.runtime, self.sid, "Hallo", popen=spawn
                    )
                    self.assertEqual("running", job["state"], job)
                    self.assertEqual(1, len(calls))
                    child = int(child_pid_file.read_text(encoding="utf-8"))
                    self.assertTrue(
                        self.pid_alive(child),
                        "Das Kind in neuer Sitzung lebte vor dem Abbruch nicht",
                    )
                    view = vibe_chat.cancel_job(self.sid)
                else:
                    job = vibe_chat.start_job(
                        self.runtime, self.sid, "Hallo",
                        popen=spawn, timeout=1.5,
                    )
                    self.assertEqual("running", job["state"], job)
                    self.assertEqual(1, len(calls))
                    child = int(child_pid_file.read_text(encoding="utf-8"))
                    self.assertTrue(
                        self.pid_alive(child),
                        "Das Kind in neuer Sitzung lebte vor dem Timeout nicht",
                    )
                    view = self.wait_job_condition(
                        lambda snapshot: snapshot["state"] != "running"
                        or snapshot.get("code") == "job.stop_failed",
                        timeout=10,
                    )

            self.assertTrue(
                triggered["done"],
                "Der Führer wurde nicht während der Startzeit-Erfassung beendet",
            )
            self.assertEqual("running", view["state"], view)
            self.assertNotEqual("job.cancelled", view.get("code"), view)
            self.assertEqual("job.stop_failed", view.get("code"), view)
            self.assertTrue(view["message"], view)
            self.assertEqual(mode, view.get("params", {}).get("reason"), view)
            self.assertTrue(
                self.pid_alive(child),
                "Das Kind in neuer Sitzung wurde trotz unvollständiger Baumkenntnis beendet",
            )
            retry_spawn = FakePopen(FakeProcess())
            with self.assertRaises(ValueError):
                vibe_chat.start_job(
                    self.runtime, self.sid, "Hallo", popen=retry_spawn
                )
            self.assertEqual(
                [], retry_spawn.calls,
                "Trotz unvollständiger Baumkenntnis wurde ein Ersatz gestartet",
            )
        finally:
            if child is not None:
                try:
                    os.kill(child, signal.SIGKILL)
                except OSError:
                    pass

    @unittest.skipUnless(
        linux_pidfd_tree_available(),
        "Linux pidfd und lesbares /proc für Prozessbaum-Fenster nötig",
    )
    def test_root_exit_during_tree_capture_blocks_cancel_while_child_survives(self):
        """Vorbedingung: Der Führer wird live beobachtet und beendet sich,
        bevor der Baum-Scan seine Nachfahren in neuer Sitzung erfasst; das
        Kind lebt weiter.

        Aktion: ``cancel_job`` aufrufen.

        Erwartung: Kein terminaler Zustand; der Auftrag bleibt blockierend
        ``running``/``job.stop_failed`` (Grund ``cancel``), das Kind lebt und
        ein Ersatzstart wird ohne Spawn abgewiesen.
        """
        self.assert_root_exit_window_blocks("cancel")

    @unittest.skipUnless(
        linux_pidfd_tree_available(),
        "Linux pidfd und lesbares /proc für Prozessbaum-Fenster nötig",
    )
    def test_root_exit_during_tree_capture_blocks_timeout_while_child_survives(self):
        """Vorbedingung: Wie beim Abbruch beendet sich der Führer im
        Erfassungsfenster vor dem Baum-Scan, während sein Kind in neuer Sitzung
        weiterlebt.

        Aktion: Das Zeitlimit abwarten.

        Erwartung: Der Auftrag endet nicht terminal (kein ``job.timeout``),
        sondern bleibt blockierend ``running``/``job.stop_failed`` (Grund
        ``timeout``); das Kind lebt und ein Ersatzstart wird abgewiesen.
        """
        self.assert_root_exit_window_blocks("timeout")

    @unittest.skipUnless(
        linux_pidfd_tree_available(),
        "Linux pidfd und lesbares /proc für unlesbaren Nachfahren nötig",
    )
    def test_unreadable_descendant_during_proc_scan_keeps_stop_blocking(self):
        """Vorbedingung: Ein realer Baum mit Kind und Enkelkind in neuer
        Sitzung läuft; während des Abbruchs ist nur die ``stat``-Datei des
        Kindes nicht lesbar (PermissionError), der Rest von ``/proc`` schon.

        Aktion: ``cancel_job`` aufrufen und die Sicht sowie die persistierte
        Baumkenntnis prüfen.

        Erwartung: Die Baumkenntnis wird unzuverlässig, der Auftrag bleibt
        blockierend ``running``/``job.stop_failed`` (nicht ``cancelled``), die
        realen Prozesse leben weiter und ein Ersatzstart wird ohne Spawn
        abgewiesen.
        """
        spawn, calls, spawned, _ready, meta = self.spawn_new_session_tree(
            child_ignores=True, grandchild_ignores=True
        )
        child = grandchild = None
        try:
            job = vibe_chat.start_job(
                self.runtime, self.sid, "Hallo", popen=spawn
            )
            self.assertEqual("running", job["state"], job)
            self.assertEqual(1, len(calls))
            data = json.loads(meta.read_text(encoding="utf-8"))
            child, grandchild = data["child"], data["grandchild"]
            self.assertTrue(self.pid_alive(child), "Das Kind lebte nicht")
            self.assertTrue(self.pid_alive(grandchild), "Das Enkelkind lebte nicht")
            real_open = builtins.open
            target = "/proc/" + str(child) + "/stat"

            def hide_child_stat(file, *args, **kwargs):
                try:
                    text = os.fspath(file)
                except TypeError:
                    text = ""
                if text == target:
                    raise PermissionError(13, "stat nicht lesbar", text)
                return real_open(file, *args, **kwargs)

            with (
                mock.patch.object(builtins, "open", new=hide_child_stat),
                mock.patch.object(vibe_chat, "STOP_GRACE", 0.1),
            ):
                view = vibe_chat.cancel_job(self.sid)

            self.assertEqual("running", view["state"], view)
            self.assertNotEqual("job.cancelled", view.get("code"), view)
            self.assertEqual("job.stop_failed", view.get("code"), view)
            self.assertTrue(view["message"], view)
            self.assertEqual("cancel", view.get("params", {}).get("reason"), view)
            persisted = json.loads(self.job_file().read_text(encoding="utf-8"))
            tree = persisted.get("agent_tree")
            self.assertIsInstance(tree, dict, persisted)
            self.assertIs(False, tree.get("reliable"), persisted)
            self.assertTrue(self.pid_alive(child), "Das Kind wurde beendet")
            self.assertTrue(self.pid_alive(grandchild), "Das Enkelkind wurde beendet")
            retry_spawn = FakePopen(FakeProcess())
            with self.assertRaises(ValueError):
                vibe_chat.start_job(
                    self.runtime, self.sid, "Hallo", popen=retry_spawn
                )
            self.assertEqual(
                [], retry_spawn.calls,
                "Trotz unlesbarem Nachfahren wurde ein Ersatz gestartet",
            )
        finally:
            for pid in (grandchild, child):
                if pid is not None:
                    try:
                        os.kill(pid, signal.SIGKILL)
                    except OSError:
                        pass

    @unittest.skipUnless(
        os.name == "posix" and Path("/proc").is_dir(),
        "Zombie-/proc-Prüfung braucht POSIX mit /proc",
    )
    def test_zombie_environ_read_does_not_mark_tree_unreliable(self):
        """Vorbedingung: Ein echtes Kindprozess ist beendet, aber nicht
        geerntet (Zombie); Linux kann dann ``/proc/<pid>/environ`` mit
        ``PermissionError`` verweigern. Ein Snapshot enthält den Zombie noch
        mit lebendigem Zustand und einem Job-Token.

        Aktion: ``_proc_environ_token`` für den Zombie aufrufen und
        ``_scan_tree`` mit dem Token und dem Snapshot laufen lassen.

        Erwartung: Der Zombie liefert keinen ``"error"``-Zustand, und der
        Tracker bleibt ``reliable=True``; ein verschwundener/Zombie-Prozess
        darf die Baumkenntnis nicht fälschlich verwerfen. Der Zombie wird im
        ``finally`` geerntet.
        """
        child = subprocess.Popen(
            [sys.executable, "-c", "pass"],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        try:
            deadline = time.time() + 5
            state = ""
            while time.time() < deadline:
                try:
                    stat_text = Path(
                        "/proc/" + str(child.pid) + "/stat"
                    ).read_text(encoding="utf-8", errors="replace")
                except OSError:
                    state = ""
                else:
                    end = stat_text.rfind(")")
                    state = stat_text[end + 2 : end + 3] if end >= 0 else ""
                if state == "Z":
                    break
                time.sleep(0.01)
            self.assertEqual(
                "Z", state, "Der Kindprozess war nicht als Zombie sichtbar"
            )
            probe_marker = "gh474-zombie-marker"
            result = vibe_chat._proc_environ_token(child.pid, probe_marker)
            self.assertNotEqual(
                "error",
                result,
                "Zombie-Environ-Lesefehler wurde fälschlich als error gewertet",
            )
            self.assertIn(result, ("none", "skip"), result)

            info = vibe_chat._proc_stat(child.pid)
            self.assertIsNotNone(info)
            snapshot = {
                child.pid: {
                    "state": "R",
                    "ppid": 1,
                    "pgrp": child.pid,
                    "starttime": info["starttime"],
                }
            }
            tracker = {
                "reliable": True,
                "pids": {},
                "groups": set(),
                "root_pid": 0,
                "root_group": 0,
                "token": probe_marker,
            }
            with mock.patch.object(
                vibe_chat, "_proc_table", return_value=snapshot
            ):
                vibe_chat._scan_tree(tracker)
            self.assertIs(
                True,
                tracker.get("reliable"),
                "Zombie im Snapshot markierte den Baumtracker als unzuverlässig: "
                + repr(tracker),
            )
        finally:
            child.wait(timeout=5)

    @unittest.skipUnless(
        linux_pidfd_tree_available(),
        "Linux pidfd und lesbares /proc für Prozessbaum-Identität nötig",
    )
    def test_start_job_persists_reliable_agent_tree_and_orphan_uses_it(self):
        """Vorbedingung: Ein realer Baum mit Kind und Enkelkind in neuer
        Sitzung wird über ``start_job`` gestartet; die Auftragsdatei wird
        geprüft. Danach geht der Besitzer verloren, während Führer und
        Führergruppe beendet werden, das Kind in neuer Sitzung aber lebt.

        Aktion: ``job_view`` und Ersatzstart prüfen, dann das Kind beenden und
        erneut prüfen.

        Erwartung: Schon beim Start enthält die Auftragsdatei eine
        zuverlässige ``agent_tree`` mit den Baum-PIDs. Solange das Kind lebt,
        bleibt der verwaiste Auftrag ``running`` und blockiert Ersatzstarts;
        erst nach seinem Ende wird er als ``error``/``job.failed`` abgeglichen
        und ein neuer Start gelingt.
        """
        spawn, calls, spawned, _ready, meta = self.spawn_new_session_tree(
            child_ignores=True, grandchild_ignores=True
        )
        job = vibe_chat.start_job(
            self.runtime, self.sid, "Hallo", popen=spawn
        )
        self.assertEqual("running", job["state"], job)
        self.assertEqual(1, len(calls))
        persisted = self.wait_persisted("running", "")
        tree = persisted.get("agent_tree")
        self.assertIsInstance(tree, dict, persisted)
        self.assertIs(True, tree.get("reliable"), persisted)
        self.assertEqual(spawned[0].pid, tree.get("root_pid"), persisted)
        self.assertEqual(spawned[0].pid, tree.get("root_group"), persisted)
        entries = tree.get("pids")
        self.assertIsInstance(entries, list, persisted)
        listed = {
            entry[0]
            for entry in entries
            if isinstance(entry, (list, tuple)) and len(entry) == 2
        }
        meta_data = json.loads(meta.read_text(encoding="utf-8"))
        child, grandchild = meta_data["child"], meta_data["grandchild"]
        self.assertIn(child, listed, persisted)
        self.assertIn(grandchild, listed, persisted)

        old_generation = persisted.get("generation")
        leader = spawned[0]
        leader.kill()
        leader.wait(timeout=5)
        job_file = self.job_file()
        record = json.loads(job_file.read_text(encoding="utf-8"))
        record["owner_pid"] = os.getpid()
        record["owner_instance"] = "old-instance"
        record["agent_pid"] = leader.pid
        record["agent_pgid"] = leader.pid
        job_file.write_text(
            json.dumps(record, ensure_ascii=False, indent=1) + "\n",
            encoding="utf-8",
        )
        with vibe_chat.JOBS_LOCK:
            old_job = vibe_chat.JOBS.get(self.sid)
            if isinstance(old_job, dict):
                # Alten lokalen Monitor neutralisieren; die Datei bleibt
                # der laufende Altstand für den simulierten Neustart.
                old_job["state"] = "cancelled"
        vibe_chat.JOBS.clear()

        view = vibe_chat.job_view(self.runtime, self.sid)
        self.assertIsNotNone(view)
        self.assertEqual("running", view["state"], view)
        retry_spawn = FakePopen(FakeProcess())
        with self.assertRaises(ValueError):
            vibe_chat.start_job(
                self.runtime, self.sid, "Hallo", popen=retry_spawn
            )
        self.assertEqual(
            [], retry_spawn.calls,
            "Trotz lebendem Baum-Nachfahren aus Startzeit-Erfassung wurde gestartet",
        )

        for pid in (grandchild, child):
            try:
                os.kill(pid, signal.SIGKILL)
            except OSError:
                pass
        self.wait_pid_dead(child, "Das Kind lebte nach dem SIGKILL noch")
        self.wait_pid_dead(grandchild, "Das Enkelkind lebte nach dem SIGKILL noch")

        reconciled = vibe_chat.job_view(self.runtime, self.sid)
        self.assertIsNotNone(reconciled)
        self.assertEqual("error", reconciled["state"], reconciled)
        self.assertEqual("job.failed", reconciled["code"], reconciled)
        self.assertTrue(reconciled["message"])
        self.assertTrue(reconciled["params"])

        new_spawn = FakePopen(FakeProcess())
        new_job = vibe_chat.start_job(
            self.runtime, self.sid, "Hallo", popen=new_spawn
        )
        self.assertEqual(
            1, len(new_spawn.calls), "Der neue Auftrag startete nicht einmal"
        )
        self.assertNotEqual(job["id"], new_job["id"])
        self.wait_state("done")
        new_data = self.wait_persisted("done", "")
        self.assertGreater(new_data["generation"], old_generation, new_data)

    @unittest.skipUnless(
        linux_pidfd_tree_available(),
        "Linux pidfd und lesbares /proc für Prozessbaum-Identität nötig",
    )
    def test_natural_leader_exit_with_live_descendant_stays_running_and_finalizes_done(self):
        """Vorbedingung: Der Führer beendet sich natürlich mit Exit 0; sein
        Kind in neuer Sitzung lebt weiter und schreibt nach ``DEVNULL``, so
        dass der Monitor den Prozess sofort bestätigen kann.

        Aktion: Nach dem Führerende Sicht und Ersatzstart prüfen, dann das Kind
        beenden.

        Erwartung: Solange das Kind lebt, wird der Auftrag nicht
        ``done``/``job.exit``/``cancelled``, sondern bleibt ``running`` und
        blockiert Ersatzstarts ohne Spawn. Nach dem Ende des Kindes wird er
        gemäß dem Führer-Exit 0 als ``done`` abgeschlossen.
        """
        spawn, calls, spawned, child_pid_file = (
            self.spawn_leader_exits_with_new_session_child(
                leader_exits=True, hold_stdout=False,
                wait_for_exit_marker=True,
            )
        )
        job = vibe_chat.start_job(
            self.runtime, self.sid, "Hallo", popen=spawn
        )
        self.assertEqual("running", job["state"], job)
        self.assertEqual(1, len(calls))
        child = int(child_pid_file.read_text(encoding="utf-8"))
        self.assertTrue(self.pid_alive(child), "Das Kind lebte nicht")
        Path(str(child_pid_file) + ".exit").write_text("exit", encoding="utf-8")
        leader = spawned[0]
        leader.wait(timeout=5)
        self.assertEqual(0, leader.returncode)

        time.sleep(0.2)
        before = vibe_chat.job_view(self.runtime, self.sid)
        self.assertIsNotNone(before)
        self.assertEqual("running", before["state"], before)
        self.assertNotIn(
            before.get("code"), ("job.exit", "job.cancelled", "job.timeout"), before
        )
        retry_spawn = FakePopen(FakeProcess())
        with self.assertRaises(ValueError):
            vibe_chat.start_job(
                self.runtime, self.sid, "Hallo", popen=retry_spawn
            )
        self.assertEqual(
            [], retry_spawn.calls,
            "Trotz lebendem Nachfahren nach natürlichem Führerende wurde gestartet",
        )

        try:
            os.kill(child, signal.SIGKILL)
        except OSError:
            pass
        self.wait_pid_dead(child, "Das Kind lebte nach dem SIGKILL noch")
        final = self.wait_job_condition(
            lambda snapshot: snapshot["state"] != "running", timeout=5
        )
        self.assertEqual("done", final["state"], final)
        self.assertEqual("", final.get("code"), final)

    @unittest.skipUnless(
        linux_pidfd_tree_available(),
        "Linux pidfd und lesbares /proc für Prozessbaum-Stopp nötig",
    )
    def test_cancel_after_natural_leader_exit_stops_known_tree(self):
        """Vorbedingung: Der Führer ist natürlich mit Exit 0 beendet, sein
        Kind in neuer Sitzung lebt noch und schreibt nach ``DEVNULL``.

        Aktion: ``cancel_job`` in diesem Zustand aufrufen.

        Erwartung: Der Abbruch stoppt das bekannte Kind und schließt den
        Auftrag als ``cancelled``/``job.cancelled`` (nicht als ``done``).
        """
        spawn, calls, spawned, child_pid_file = (
            self.spawn_leader_exits_with_new_session_child(
                leader_exits=True, hold_stdout=False,
                wait_for_exit_marker=True,
            )
        )
        job = vibe_chat.start_job(
            self.runtime, self.sid, "Hallo", popen=spawn
        )
        self.assertEqual("running", job["state"], job)
        self.assertEqual(1, len(calls))
        child = int(child_pid_file.read_text(encoding="utf-8"))
        Path(str(child_pid_file) + ".exit").write_text("exit", encoding="utf-8")
        leader = spawned[0]
        leader.wait(timeout=5)
        self.assertEqual(0, leader.returncode)
        self.assertTrue(self.pid_alive(child), "Das Kind lebte nicht")
        time.sleep(0.1)

        with mock.patch.object(vibe_chat, "STOP_GRACE", 0.1):
            view = vibe_chat.cancel_job(self.sid)
        self.assertEqual("cancelled", view["state"], view)
        self.assertEqual("job.cancelled", view.get("code"), view)
        self.wait_pid_dead(
            child, "Das Kind in neuer Sitzung lebte nach dem Abbruch noch"
        )

    def test_new_format_record_with_explicit_null_agent_tree_stays_blocking(self):
        """Vorbedingung: Ein neues Auftragsformat (``stop_reason``-Feld
        vorhanden) hat explizit ``agent_tree: null`` und tote Besitzer- sowie
        Agentenfelder.

        Aktion: ``job_view`` und Ersatzstart prüfen.

        Erwartung: Ohne belastbare Baumkenntnis darf nicht auf Führer/Gruppe
        allein abgeglichen werden; der Auftrag bleibt ``running`` und
        blockiert Ersatzstarts ohne Spawn. (Fehlendes Feld bleibt Altbestand.)
        """
        vibe_chat.JOBS.clear()
        self.job_file().unlink(missing_ok=True)
        closed = subprocess.Popen([sys.executable, "-c", "pass"])
        closed.wait(timeout=10)
        self.write_job_file(
            job_id="cj_nullbaum",
            state="running",
            code="",
            params={},
            message="",
            started=time.time(),
            ended=0,
            generation=6,
            owner_pid=closed.pid,
            agent_pid=closed.pid,
            agent_pgid=closed.pid,
            stop_reason="",
        )
        record = json.loads(self.job_file().read_text(encoding="utf-8"))
        record["agent_tree"] = None
        self.job_file().write_text(
            json.dumps(record, ensure_ascii=False, indent=1) + "\n",
            encoding="utf-8",
        )

        view = vibe_chat.job_view(self.runtime, self.sid)
        self.assertIsNotNone(view)
        self.assertEqual("running", view["state"], view)
        self.assertEqual("cj_nullbaum", view["id"], view)
        spawn = FakePopen(FakeProcess())
        with self.assertRaises(ValueError):
            vibe_chat.start_job(
                self.runtime, self.sid, "Hallo", popen=spawn
            )
        self.assertEqual(
            [], spawn.calls,
            "Trotz fehlender Baumkenntnis im neuen Format wurde gestartet",
        )

    @unittest.skipUnless(
        os.name == "posix" and Path("/proc").is_dir(),
        "pidfd-Fail-closed-Test braucht POSIX mit /proc",
    )
    def test_cancel_without_pidfd_fails_closed_and_does_not_signal_processes(self):
        """Vorbedingung: Ein realer Prozess und ein fremder Prozess laufen;
        pidfd-Signalisieren ist nicht verfügbar.

        Aktion: ``cancel_job`` aufrufen und einen Ersatzstart versuchen.

        Erwartung: Kein Signal an reale/fremde Prozesse; der Auftrag bleibt
        blockierend ``running``/``job.stop_failed`` (Grund ``cancel``), beide
        Prozesse leben, der Ersatzstart wird ohne Spawn abgewiesen; der reale
        Prozess wird im ``finally`` aufgeräumt.
        """
        script = (
            "import pathlib, sys, time\n"
            "pathlib.Path(sys.argv[1]).write_text('ready')\n"
            "while True:\n"
            "    time.sleep(1)\n"
        )
        spawn, calls, spawned = self.real_script_spawn(script)
        outsider = self.spawn_outsider()
        proc = None
        try:
            job = vibe_chat.start_job(
                self.runtime, self.sid, "Hallo", popen=spawn
            )
            self.assertEqual("running", job["state"], job)
            self.assertEqual(1, len(calls))
            proc = spawned[0]
            with (
                mock.patch.object(vibe_chat, "_pidfd_available", return_value=False),
                mock.patch.object(vibe_chat, "STOP_GRACE", 0.1),
            ):
                view = vibe_chat.cancel_job(self.sid)
            self.assertEqual("running", view["state"], view)
            self.assertEqual("job.stop_failed", view.get("code"), view)
            self.assertEqual("cancel", view.get("params", {}).get("reason"), view)
            self.assertIsNone(proc.poll(), "Der reale Prozess wurde signalisiert")
            self.assertIsNone(outsider.poll(), "Der fremde Prozess wurde signalisiert")
            retry_spawn = FakePopen(FakeProcess())
            with self.assertRaises(ValueError):
                vibe_chat.start_job(
                    self.runtime, self.sid, "Hallo", popen=retry_spawn
                )
            self.assertEqual(
                [], retry_spawn.calls,
                "Trotz unbestätigtem Stopp ohne pidfd wurde gestartet",
            )
        finally:
            if proc is not None and proc.poll() is None:
                proc.kill()
                proc.wait(timeout=5)

    @unittest.skipUnless(
        os.name == "posix" and Path("/proc").is_dir(),
        "pidfd-Fail-closed-Test braucht POSIX mit /proc",
    )
    def test_timeout_without_pidfd_fails_closed_and_does_not_signal_processes(self):
        """Vorbedingung: Ein realer Prozess und ein fremder Prozess laufen mit
        kurzem Zeitlimit; pidfd-Signalisieren ist nicht verfügbar.

        Aktion: Das Zeitlimit abwarten und einen Ersatzstart versuchen.

        Erwartung: Kein Signal an reale/fremde Prozesse; der Auftrag bleibt
        blockierend ``running``/``job.stop_failed`` (Grund ``timeout``) statt
        ``job.timeout``, beide Prozesse leben, der Ersatzstart wird abgewiesen;
        der reale Prozess wird im ``finally`` aufgeräumt.
        """
        script = (
            "import pathlib, sys, time\n"
            "pathlib.Path(sys.argv[1]).write_text('ready')\n"
            "while True:\n"
            "    time.sleep(1)\n"
        )
        spawn, calls, spawned = self.real_script_spawn(script)
        outsider = self.spawn_outsider()
        proc = None
        try:
            with (
                mock.patch.object(vibe_chat, "_pidfd_available", return_value=False),
                mock.patch.object(vibe_chat, "STOP_GRACE", 0.1),
            ):
                job = vibe_chat.start_job(
                    self.runtime, self.sid, "Hallo",
                    popen=spawn, timeout=0.25,
                )
                self.assertEqual("running", job["state"], job)
                self.assertEqual(1, len(calls))
                proc = spawned[0]
                view = self.wait_job_condition(
                    lambda snapshot: snapshot["state"] != "running"
                    or snapshot.get("code") == "job.stop_failed",
                    timeout=5,
                )
            self.assertEqual("running", view["state"], view)
            self.assertEqual("job.stop_failed", view.get("code"), view)
            self.assertEqual("timeout", view.get("params", {}).get("reason"), view)
            self.assertIsNone(proc.poll(), "Der reale Prozess wurde signalisiert")
            self.assertIsNone(outsider.poll(), "Der fremde Prozess wurde signalisiert")
            retry_spawn = FakePopen(FakeProcess())
            with self.assertRaises(ValueError):
                vibe_chat.start_job(
                    self.runtime, self.sid, "Hallo", popen=retry_spawn
                )
            self.assertEqual(
                [], retry_spawn.calls,
                "Trotz unbestätigtem Timeout-Stopp ohne pidfd wurde gestartet",
            )
        finally:
            if proc is not None and proc.poll() is None:
                proc.kill()
                proc.wait(timeout=5)

    @unittest.skipUnless(
        linux_pidfd_tree_available(),
        "Linux pidfd und lesbares /proc für verzögerte Nachfahren nötig",
    )
    def test_cancel_stops_delayed_fork_on_sigterm_descendant_and_spares_outsider(self):
        """Vorbedingung: Der Führer forkt auf SIGTERM erst nach dem ersten Scan
        ein SIGTERM-trotzendes Kind in neuer Sitzung und endet dann; ein
        fremder Prozess läuft in eigener Sitzung.

        Aktion: ``cancel_job`` aufrufen und auf die PID-Meldung des Kindes
        warten.

        Erwartung: Das verzögerte Kind ist tot und der Auftrag endet terminal
        ``cancelled``/``job.cancelled``; der fremde Prozess lebt weiter.
        """
        spawn, calls, spawned, child_pid_file = (
            self.spawn_fork_on_sigterm_leader()
        )
        outsider = self.spawn_outsider()
        child = None
        try:
            with (
                mock.patch.object(vibe_chat, "STOP_GRACE", 0.5),
                mock.patch.object(vibe_chat, "STOP_POLL", 0.2),
            ):
                job = vibe_chat.start_job(
                    self.runtime, self.sid, "Hallo", popen=spawn
                )
                self.assertEqual("running", job["state"], job)
                self.assertEqual(1, len(calls))
                view = vibe_chat.cancel_job(self.sid)
            deadline = time.time() + 3
            while time.time() < deadline and not child_pid_file.exists():
                time.sleep(0.01)
            self.assertTrue(
                child_pid_file.exists(),
                "Der SIGTERM-Handler forkte kein Kind mit PID-Meldung",
            )
            child = int(child_pid_file.read_text(encoding="utf-8"))
            self.assertEqual("cancelled", view["state"], view)
            self.assertEqual("job.cancelled", view["code"], view)
            self.wait_pid_dead(
                child, "Das verzögerte Kind lebte nach dem Abbruch noch"
            )
            self.assertIsNone(
                outsider.poll(), "Der fremde Prozess wurde mitbeendet"
            )
        finally:
            if child is not None:
                try:
                    os.kill(child, signal.SIGKILL)
                except OSError:
                    pass

    @unittest.skipUnless(
        linux_pidfd_tree_available(),
        "Linux pidfd und lesbares /proc für verzögerte Nachfahren nötig",
    )
    def test_timeout_stops_delayed_fork_on_sigterm_descendant_and_spares_outsider(self):
        """Vorbedingung: Wie beim Abbruch forkt der Führer auf das Timeout-
        SIGTERM erst nach dem ersten Scan ein SIGTERM-trotzendes Kind in neuer
        Sitzung und endet dann; ein fremder Prozess läuft in eigener Sitzung.

        Aktion: Das Zeitlimit abwarten und auf die PID-Meldung des Kindes
        warten.

        Erwartung: Das verzögerte Kind ist tot und der Auftrag endet terminal
        ``error``/``job.timeout``; der fremde Prozess lebt weiter.
        """
        spawn, calls, spawned, child_pid_file = (
            self.spawn_fork_on_sigterm_leader()
        )
        outsider = self.spawn_outsider()
        child = None
        try:
            with (
                mock.patch.object(vibe_chat, "STOP_GRACE", 0.5),
                mock.patch.object(vibe_chat, "STOP_POLL", 0.2),
            ):
                job = vibe_chat.start_job(
                    self.runtime, self.sid, "Hallo",
                    popen=spawn, timeout=1.5,
                )
                self.assertEqual("running", job["state"], job)
                self.assertEqual(1, len(calls))
                view = self.wait_job("error", "job.timeout", timeout=10)
            deadline = time.time() + 3
            while time.time() < deadline and not child_pid_file.exists():
                time.sleep(0.01)
            self.assertTrue(
                child_pid_file.exists(),
                "Der SIGTERM-Handler forkte kein Kind mit PID-Meldung",
            )
            child = int(child_pid_file.read_text(encoding="utf-8"))
            self.assertEqual("error", view["state"], view)
            self.assertEqual("job.timeout", view["code"], view)
            self.wait_pid_dead(
                child, "Das verzögerte Kind lebte nach dem Timeout noch"
            )
            self.assertIsNone(
                outsider.poll(), "Der fremde Prozess wurde mitbeendet"
            )
        finally:
            if child is not None:
                try:
                    os.kill(child, signal.SIGKILL)
                except OSError:
                    pass

    @unittest.skipUnless(
        linux_pidfd_tree_available(),
        "Linux pidfd und lesbares /proc für verzögerte Nachfahren nötig",
    )
    def test_post_persistence_delayed_fork_blocks_orphan_reconciliation(self):
        """Vorbedingung: Ein Auftrag ist mit Baum-Identität persistiert; der
        Führer forkt danach (per Marker) ein Kind in neuer Sitzung, das seine
        PID meldet. Danach wird der Führer beendet und der persistierte
        Altbesitzer simuliert.

        Aktion: ``job_view`` und Ersatzstart prüfen, dann das Kind beenden und
        erneut prüfen.

        Erwartung: Solange das verzögerte Kind lebt, bleibt der verwaiste
        Auftrag ``running`` und blockiert Ersatzstarts ohne Spawn; nach seinem
        Ende wird er als ``error``/``job.failed`` abgeglichen und ein neuer
        Start gelingt.
        """
        spawn, calls, spawned, child_pid_file, marker = (
            self.spawn_delayed_fork_tree(
                leader_exits_after_fork=False, hold_stdout=True
            )
        )
        child = None
        try:
            job = vibe_chat.start_job(
                self.runtime, self.sid, "Hallo", popen=spawn
            )
            self.assertEqual("running", job["state"], job)
            self.assertEqual(1, len(calls))
            persisted = self.wait_persisted("running", "")
            tree = persisted.get("agent_tree")
            self.assertIsInstance(tree, dict, persisted)
            self.assertIs(True, tree.get("reliable"), persisted)
            self.assertFalse(
                child_pid_file.exists(),
                "Das Kind existierte schon vor dem Marker-Fork",
            )
            marker.write_text("go", encoding="utf-8")
            deadline = time.time() + 5
            while time.time() < deadline and not child_pid_file.exists():
                time.sleep(0.01)
            self.assertTrue(
                child_pid_file.exists(),
                "Der Marker-Fork meldete kein Kind mit PID",
            )
            child = int(child_pid_file.read_text(encoding="utf-8"))
            leader = spawned[0]
            self.assertTrue(self.pid_alive(child), "Das verzögerte Kind lebte nicht")
            self.assertIsNone(leader.poll(), "Der Führer endete vorzeitig")
            old_generation = persisted.get("generation")

            leader.kill()
            leader.wait(timeout=5)
            job_file = self.job_file()
            record = json.loads(job_file.read_text(encoding="utf-8"))
            record["owner_pid"] = os.getpid()
            record["owner_instance"] = "old-instance"
            record["agent_pid"] = leader.pid
            record["agent_pgid"] = leader.pid
            job_file.write_text(
                json.dumps(record, ensure_ascii=False, indent=1) + "\n",
                encoding="utf-8",
            )
            with vibe_chat.JOBS_LOCK:
                old_job = vibe_chat.JOBS.get(self.sid)
                if isinstance(old_job, dict):
                    # Alten lokalen Monitor neutralisieren; die Datei bleibt
                    # der laufende Altstand für den simulierten Neustart.
                    old_job["state"] = "cancelled"
            vibe_chat.JOBS.clear()

            view = vibe_chat.job_view(self.runtime, self.sid)
            self.assertIsNotNone(view)
            self.assertEqual("running", view["state"], view)
            retry_spawn = FakePopen(FakeProcess())
            with self.assertRaises(ValueError):
                vibe_chat.start_job(
                    self.runtime, self.sid, "Hallo", popen=retry_spawn
                )
            self.assertEqual(
                [], retry_spawn.calls,
                "Trotz lebendem verzögertem Kind wurde gestartet",
            )

            try:
                os.kill(child, signal.SIGKILL)
            except OSError:
                pass
            self.wait_pid_dead(child, "Das Kind lebte nach dem SIGKILL noch")
            reconciled = vibe_chat.job_view(self.runtime, self.sid)
            self.assertIsNotNone(reconciled)
            self.assertEqual("error", reconciled["state"], reconciled)
            self.assertEqual("job.failed", reconciled["code"], reconciled)
            new_spawn = FakePopen(FakeProcess())
            new_job = vibe_chat.start_job(
                self.runtime, self.sid, "Hallo", popen=new_spawn
            )
            self.assertEqual(
                1, len(new_spawn.calls), "Der neue Auftrag startete nicht einmal"
            )
            self.assertNotEqual(job["id"], new_job["id"])
            self.wait_state("done")
            new_data = self.wait_persisted("done", "")
            self.assertGreater(
                new_data["generation"], old_generation, new_data
            )
        finally:
            if child is not None:
                try:
                    os.kill(child, signal.SIGKILL)
                except OSError:
                    pass

    @unittest.skipUnless(
        linux_pidfd_tree_available(),
        "Linux pidfd und lesbares /proc für verzögerte Nachfahren nötig",
    )
    def test_natural_leader_exit_after_delayed_fork_waits_for_child(self):
        """Vorbedingung: Der Führer forkt nach dem Persistieren per Marker ein
        Kind in neuer Sitzung (stdout nach ``DEVNULL``) und beendet sich dann
        natürlich mit Exit 0.

        Aktion: Nach dem Führerende Sicht und Ersatzstart prüfen, dann das Kind
        beenden.

        Erwartung: Solange das Kind lebt, bleibt der Auftrag ``running`` und
        blockiert Ersatzstarts ohne Spawn (nicht ``done``/``job.exit`` bzw.
        ``cancelled``); nach dem Ende des Kindes wird er als ``done``
        abgeschlossen.
        """
        spawn, calls, spawned, child_pid_file, marker = (
            self.spawn_delayed_fork_tree(
                leader_exits_after_fork=True, hold_stdout=False
            )
        )
        child = None
        try:
            job = vibe_chat.start_job(
                self.runtime, self.sid, "Hallo", popen=spawn
            )
            self.assertEqual("running", job["state"], job)
            self.assertEqual(1, len(calls))
            self.wait_persisted("running", "")
            marker.write_text("go", encoding="utf-8")
            deadline = time.time() + 5
            while time.time() < deadline and not child_pid_file.exists():
                time.sleep(0.01)
            self.assertTrue(
                child_pid_file.exists(),
                "Der Marker-Fork meldete kein Kind mit PID",
            )
            child = int(child_pid_file.read_text(encoding="utf-8"))
            leader = spawned[0]
            leader.wait(timeout=5)
            self.assertEqual(0, leader.returncode)
            self.assertTrue(self.pid_alive(child), "Das verzögerte Kind lebte nicht")

            time.sleep(0.2)
            before = vibe_chat.job_view(self.runtime, self.sid)
            self.assertIsNotNone(before)
            self.assertEqual("running", before["state"], before)
            self.assertNotIn(
                before.get("code"),
                ("job.exit", "job.cancelled", "job.timeout"),
                before,
            )
            retry_spawn = FakePopen(FakeProcess())
            with self.assertRaises(ValueError):
                vibe_chat.start_job(
                    self.runtime, self.sid, "Hallo", popen=retry_spawn
                )
            self.assertEqual(
                [], retry_spawn.calls,
                "Trotz lebendem verzögertem Kind wurde gestartet",
            )

            try:
                os.kill(child, signal.SIGKILL)
            except OSError:
                pass
            self.wait_pid_dead(child, "Das Kind lebte nach dem SIGKILL noch")
            final = self.wait_job_condition(
                lambda snapshot: snapshot["state"] != "running", timeout=5
            )
            self.assertEqual("done", final["state"], final)
            self.assertEqual("", final.get("code"), final)
        finally:
            if child is not None:
                try:
                    os.kill(child, signal.SIGKILL)
                except OSError:
                    pass

    @unittest.skipUnless(
        linux_pidfd_tree_available(),
        "Linux pidfd und lesbares /proc für realen Prozessbaum nötig",
    )
    def test_monitor_stream_error_with_real_tree_stays_running_and_blocks_replacement(self):
        """Vorbedingung: Ein realer Baum mit Kind und Enkelkind in neuer
        Sitzung läuft; der Monitor liest einen Ausgabestrom, der sofort
        ``OSError`` wirft, während Führer und Nachfahren leben.

        Aktion: Auftrag starten, kurz warten, Sicht und Ersatzstart prüfen.

        Erwartung: Der Auftrag wird nicht ``error``/``job.failed``; er bleibt
        ``running`` und blockiert Ersatzstarts ohne Spawn, solange der Baum
        lebt. Die Aufräumfunktion beendet den realen Baum.
        """
        spawn, calls, spawned, _ready, meta = self.spawn_new_session_tree(
            child_ignores=True, grandchild_ignores=True
        )
        wrapped_holder = {}

        def popen(argv, **kwargs):
            real_proc = spawn(argv, **kwargs)
            wrapped = WrappedTreeProcess(real_proc)
            wrapped_holder["wrapped"] = wrapped
            return wrapped

        child = grandchild = None
        try:
            job = vibe_chat.start_job(
                self.runtime, self.sid, "Hallo", popen=popen
            )
            self.assertEqual("running", job["state"], job)
            self.assertEqual(1, len(calls))
            data = json.loads(meta.read_text(encoding="utf-8"))
            child, grandchild = data["child"], data["grandchild"]
            self.assertTrue(self.pid_alive(child), "Das Kind lebte nicht")
            self.assertTrue(self.pid_alive(grandchild), "Das Enkelkind lebte nicht")
            time.sleep(0.2)
            view = vibe_chat.job_view(self.runtime, self.sid)
            self.assertIsNotNone(view)
            self.assertEqual("running", view["state"], view)
            self.assertNotEqual("job.failed", view.get("code"), view)
            self.assertTrue(self.pid_alive(child), "Das Kind wurde beendet")
            self.assertTrue(self.pid_alive(grandchild), "Das Enkelkind wurde beendet")
            retry_spawn = FakePopen(FakeProcess())
            with self.assertRaises(ValueError):
                vibe_chat.start_job(
                    self.runtime, self.sid, "Hallo", popen=retry_spawn
                )
            self.assertEqual(
                [], retry_spawn.calls,
                "Trotz lebendem Baum nach Stream-Fehler wurde gestartet",
            )
        finally:
            for pid in (grandchild, child):
                if pid is not None:
                    try:
                        os.kill(pid, signal.SIGKILL)
                    except OSError:
                        pass

    @unittest.skipUnless(
        linux_pidfd_tree_available(),
        "Linux pidfd und lesbares /proc für verzögerte Nachfahren nötig",
    )
    def test_failed_stop_persistence_before_signal_aborts_and_keeps_tree_blocking(self):
        """Vorbedingung: Ein Auftrag ist mit Baum-Identität persistiert; der
        Führer forkt per Marker ein Kind in neuer Sitzung, das erst beim
        Stopp-Refresh entdeckt wird. Währen ``cancel_job`` scheitern die
        Schreibvorgänge der Auftragsdatei.

        Aktion: ``cancel_job`` aufrufen, Sicht/Prozesse prüfen, dann den Führer
        beenden und einen frischen Prozess mit altem Besitzer auf dem älteren
        persistierten Stand simulieren.

        Erwartung: Kein Signal an Führer/Kind, sichtbares blockierendes
        ``running``/``job.stop_failed``, Ersatzstart ohne Spawn abgewiesen. Der
        frische Prozess erkennt das lebende verzögerte Kind über die geerbte
        Baum-Identität und bleibt ``running``/blockierend; im ``finally`` wird
        der Baum beendet.
        """
        spawn, calls, spawned, child_pid_file, marker = (
            self.spawn_delayed_fork_tree(
                leader_exits_after_fork=False, hold_stdout=True
            )
        )
        child = None
        try:
            job = vibe_chat.start_job(
                self.runtime, self.sid, "Hallo", popen=spawn
            )
            self.assertEqual("running", job["state"], job)
            self.assertEqual(1, len(calls))
            persisted = self.wait_persisted("running", "")
            tree = persisted.get("agent_tree")
            self.assertIsInstance(tree, dict, persisted)
            self.assertIs(True, tree.get("reliable"), persisted)
            marker.write_text("go", encoding="utf-8")
            deadline = time.time() + 5
            while time.time() < deadline and not child_pid_file.exists():
                time.sleep(0.01)
            self.assertTrue(
                child_pid_file.exists(),
                "Der Marker-Fork meldete kein Kind mit PID",
            )
            child = int(child_pid_file.read_text(encoding="utf-8"))
            leader = spawned[0]
            self.assertTrue(self.pid_alive(child), "Das verzögerte Kind lebte nicht")
            self.assertIsNone(leader.poll(), "Der Führer endete vorzeitig")

            with (
                self.fail_job_file_writes(),
                mock.patch.object(vibe_chat, "STOP_GRACE", 0.1),
            ):
                view = vibe_chat.cancel_job(self.sid)
            self.assertIsNone(
                leader.poll(),
                "Der Führer wurde trotz Persistenzfehler vor dem Signal beendet",
            )
            self.assertTrue(
                self.pid_alive(child),
                "Das verzögerte Kind wurde trotz Persistenzfehler signalisiert",
            )
            self.assertEqual("running", view["state"], view)
            self.assertNotEqual("job.cancelled", view.get("code"), view)
            self.assertEqual("job.stop_failed", view.get("code"), view)
            self.assertTrue(view["message"], view)
            after = vibe_chat.job_view(self.runtime, self.sid)
            self.assertIsNotNone(after)
            self.assertEqual("running", after["state"], after)
            self.assertEqual("job.stop_failed", after.get("code"), after)
            retry_spawn = FakePopen(FakeProcess())
            with self.assertRaises(ValueError):
                vibe_chat.start_job(
                    self.runtime, self.sid, "Hallo", popen=retry_spawn
                )
            self.assertEqual(
                [], retry_spawn.calls,
                "Trotz gescheiterter Stopp-Persistenz wurde gestartet",
            )

            leader.kill()
            leader.wait(timeout=5)
            job_file = self.job_file()
            record = json.loads(job_file.read_text(encoding="utf-8"))
            record["owner_pid"] = os.getpid()
            record["owner_instance"] = "old-instance"
            record["agent_pid"] = leader.pid
            record["agent_pgid"] = leader.pid
            job_file.write_text(
                json.dumps(record, ensure_ascii=False, indent=1) + "\n",
                encoding="utf-8",
            )
            with vibe_chat.JOBS_LOCK:
                old_job = vibe_chat.JOBS.get(self.sid)
                if isinstance(old_job, dict):
                    old_job["state"] = "cancelled"
            vibe_chat.JOBS.clear()
            orphan_view = vibe_chat.job_view(self.runtime, self.sid)
            self.assertIsNotNone(orphan_view)
            self.assertEqual("running", orphan_view["state"], orphan_view)
            retry_orphan = FakePopen(FakeProcess())
            with self.assertRaises(ValueError):
                vibe_chat.start_job(
                    self.runtime, self.sid, "Hallo", popen=retry_orphan
                )
            self.assertEqual(
                [], retry_orphan.calls,
                "Trotz lebendem verzögertem Kind im Altstand wurde gestartet",
            )
        finally:
            if child is not None:
                try:
                    os.kill(child, signal.SIGKILL)
                except OSError:
                    pass

    @unittest.skipUnless(
        linux_pidfd_tree_available(),
        "Linux pidfd und lesbares /proc für verzögertes Fork-Fenster nötig",
    )
    def test_sandbox_clearenv_propagates_job_token_to_delayed_child(self):
        """Vorbedingung: Die Assistant-Sandbox ist aktiv; ein Fake-bwrap leert
        die Umgebung und wendet nur ``--setenv`` an. Der Führer forkt nach der
        ersten Persistierung per Marker ein Kind in neuer Sitzung.

        Aktion: Auftrag starten, das bwrap-argv auf den Job-Token prüfen, das
        Kind forken lassen und abbrechen.

        Erwartung: ``VIBE_CHAT_JOB_TOKEN`` steht in den ``--setenv``-Werten des
        generierten bwrap-Aufrufs, das Kind erbt ihn und wird beim Abbruch
        gefunden und beendet; der Auftrag endet ``cancelled``/``job.cancelled``.
        """
        fake_bwrap = Path(self.tmp.name) / "fake-bwrap"
        fake_bwrap.write_text(
            "#!/usr/bin/env python3\n"
            "import os, sys\n"
            "args = sys.argv[1:]\n"
            "setenv = {}\n"
            "clearenv = False\n"
            "command = []\n"
            "index = 0\n"
            "while index < len(args):\n"
            "    item = args[index]\n"
            "    if item == '--':\n"
            "        command = args[index + 1:]\n"
            "        break\n"
            "    if item == '--setenv':\n"
            "        setenv[args[index + 1]] = args[index + 2]\n"
            "        index += 3\n"
            "    elif item == '--clearenv':\n"
            "        clearenv = True\n"
            "        index += 1\n"
            "    elif item in ('--tmpfs', '--proc', '--dev', '--dir', '--chdir'):\n"
            "        index += 2\n"
            "    elif item in ('--symlink', '--ro-bind', '--bind'):\n"
            "        index += 3\n"
            "    else:\n"
            "        index += 1\n"
            "if not command:\n"
            "    sys.exit(2)\n"
            "if clearenv:\n"
            "    os.environ.clear()\n"
            "os.environ.update(setenv)\n"
            "os.execvpe(command[0], command, os.environ)\n",
            encoding="utf-8",
        )
        fake_bwrap.chmod(0o755)
        spawn, calls, spawned, child_pid_file, marker = (
            self.spawn_delayed_fork_tree(
                leader_exits_after_fork=False,
                hold_stdout=True,
                bwrap_clear_env=True,
            )
        )
        child = None
        try:
            with (
                mock.patch.dict(
                    os.environ,
                    {
                        "VIBE_ASSISTANT_SANDBOX": "on",
                        "VIBE_BWRAP": str(fake_bwrap),
                        "HOME": str(self.tmp.name),
                    },
                ),
                mock.patch.object(vibe_chat, "STOP_GRACE", 0.1),
            ):
                job = vibe_chat.start_job(
                    self.runtime, self.sid, "Hallo", popen=spawn
                )
                self.assertEqual("running", job["state"], job)
                self.assertEqual(1, len(calls))
                argv = calls[0]
                setenv = {}
                index = 0
                while index < len(argv):
                    if argv[index] == "--setenv" and index + 2 < len(argv):
                        setenv[argv[index + 1]] = argv[index + 2]
                        index += 3
                    else:
                        index += 1
                self.assertIn(
                    "VIBE_CHAT_JOB_TOKEN",
                    setenv,
                    "bwrap-argv enthält kein VIBE_CHAT_JOB_TOKEN: " + repr(argv),
                )
                self.assertTrue(
                    setenv["VIBE_CHAT_JOB_TOKEN"],
                    "VIBE_CHAT_JOB_TOKEN in bwrap --setenv ist leer",
                )
                marker.write_text("go", encoding="utf-8")
                deadline = time.time() + 5
                while time.time() < deadline and not child_pid_file.exists():
                    time.sleep(0.01)
                self.assertTrue(
                    child_pid_file.exists(),
                    "Der Marker-Fork meldete kein Kind mit PID",
                )
                child = int(child_pid_file.read_text(encoding="utf-8"))
                self.assertTrue(
                    self.pid_alive(child), "Das verzögerte Kind lebte nicht"
                )
                view = vibe_chat.cancel_job(self.sid)
            self.assertEqual("cancelled", view["state"], view)
            self.assertEqual("job.cancelled", view.get("code"), view)
            self.wait_pid_dead(
                child,
                "Das Kind ohne geerbten Job-Token lebte nach dem Abbruch noch",
            )
        finally:
            if child is not None:
                try:
                    os.kill(child, signal.SIGKILL)
                except OSError:
                    pass

    @unittest.skipUnless(
        linux_pidfd_tree_available(),
        "Linux pidfd und lesbares /proc für Fork im Bestätigungsfenster nötig",
    )
    def test_natural_leader_exit_fork_during_final_confirmation_waits_for_child(self):
        """Vorbedingung: Der Führer endet natürlich; sein erfasstes Kind P in
        neuer Sitzung lebt. Im ersten ``_tree_gone``-Aufruf forkt P ein neues
        Kind C in neuer Sitzung und endet.

        Aktion: Natürliches Führerende abwarten, Sicht und Ersatzstart prüfen,
        dann C beenden.

        Erwartung: Solange C lebt, wird der Auftrag nicht ``done``/
        ``job.exit``/``cancelled``; er bleibt ``running`` und blockiert
        Ersatzstarts ohne Spawn. Nach C's Ende finalisiert er als ``done``.
        """
        (
            spawn,
            calls,
            spawned,
            p_pid_file,
            p_marker,
            c_pid_file,
            leader_marker,
        ) = self.spawn_forking_child_tree()
        p_pid = c_pid = None
        try:
            job = vibe_chat.start_job(
                self.runtime, self.sid, "Hallo", popen=spawn
            )
            self.assertEqual("running", job["state"], job)
            self.assertEqual(1, len(calls))
            p_pid = int(p_pid_file.read_text(encoding="utf-8"))
            self.assertTrue(self.pid_alive(p_pid), "Das erfasste Kind P lebte nicht")
            persisted = self.wait_persisted("running", "")
            tree = persisted.get("agent_tree")
            self.assertIsInstance(tree, dict, persisted)
            listed = {
                entry[0]
                for entry in tree.get("pids", [])
                if isinstance(entry, (list, tuple)) and len(entry) == 2
            }
            self.assertIn(p_pid, listed, persisted)

            hook, state = self.fork_on_first_tree_gone(
                p_pid, p_marker, c_pid_file
            )
            with mock.patch.object(
                vibe_chat, "_tree_gone", side_effect=hook
            ):
                leader_marker.write_text("exit", encoding="utf-8")
                deadline = time.time() + 5
                while time.time() < deadline and not c_pid_file.exists():
                    time.sleep(0.01)
                self.assertTrue(
                    c_pid_file.exists(),
                    "P forkte im Bestätigungsfenster kein Kind C",
                )
            self.assertTrue(state["triggered"], "Der _tree_gone-Hook lief nicht")
            leader = spawned[0]
            leader.wait(timeout=5)
            self.assertEqual(0, leader.returncode)
            c_pid = int(c_pid_file.read_text(encoding="utf-8"))
            self.assertTrue(self.pid_alive(c_pid), "Das Fork-Kind C lebte nicht")

            time.sleep(0.2)
            view = vibe_chat.job_view(self.runtime, self.sid)
            self.assertIsNotNone(view)
            self.assertEqual("running", view["state"], view)
            self.assertNotIn(
                view.get("code"),
                ("job.exit", "job.cancelled", "job.timeout"),
                view,
            )
            retry_spawn = FakePopen(FakeProcess())
            with self.assertRaises(ValueError):
                vibe_chat.start_job(
                    self.runtime, self.sid, "Hallo", popen=retry_spawn
                )
            self.assertEqual(
                [], retry_spawn.calls,
                "Trotz lebendem C nach Bestätigungsfenster wurde gestartet",
            )

            try:
                os.kill(c_pid, signal.SIGKILL)
            except OSError:
                pass
            self.wait_pid_dead(c_pid, "Das Fork-Kind C lebte nach SIGKILL noch")
            final = self.wait_job_condition(
                lambda snapshot: snapshot["state"] != "running", timeout=5
            )
            self.assertEqual("done", final["state"], final)
            self.assertEqual("", final.get("code"), final)
        finally:
            for pid in (c_pid, p_pid):
                if pid is not None:
                    try:
                        os.kill(pid, signal.SIGKILL)
                    except OSError:
                        pass

    def assert_fork_during_stop_confirmation(self, mode):
        """P forkt C im Bestätigungsfenster eines laufenden Stopps."""
        (
            spawn,
            calls,
            spawned,
            p_pid_file,
            p_marker,
            c_pid_file,
            leader_marker,
        ) = self.spawn_forking_child_tree()
        p_pid = c_pid = None
        try:
            with mock.patch.object(vibe_chat, "STOP_GRACE", 0.4):
                if mode == "cancel":
                    job = vibe_chat.start_job(
                        self.runtime, self.sid, "Hallo", popen=spawn
                    )
                    expected_state, expected_code = "cancelled", "job.cancelled"
                else:
                    job = vibe_chat.start_job(
                        self.runtime, self.sid, "Hallo",
                        popen=spawn, timeout=2.0,
                    )
                    expected_state, expected_code = "error", "job.timeout"
                self.assertEqual("running", job["state"], job)
                self.assertEqual(1, len(calls))
                p_pid = int(p_pid_file.read_text(encoding="utf-8"))
                hook, state = self.fork_on_first_tree_gone(
                    p_pid, p_marker, c_pid_file
                )
                with mock.patch.object(
                    vibe_chat, "_tree_gone", side_effect=hook
                ):
                    if mode == "cancel":
                        view = vibe_chat.cancel_job(self.sid)
                    else:
                        view = self.wait_job(
                            "error", "job.timeout", timeout=10
                        )
            self.assertTrue(
                state["triggered"],
                "Der _tree_gone-Hook lief nicht",
            )
            self.assertTrue(
                c_pid_file.exists(),
                "P forkte im Bestätigungsfenster kein Kind C",
            )
            c_pid = int(c_pid_file.read_text(encoding="utf-8"))
            self.assertEqual(expected_state, view["state"], view)
            self.assertEqual(expected_code, view.get("code"), view)
            self.wait_pid_dead(
                c_pid,
                "Das im Bestätigungsfenster geforkte Kind C lebte nach dem Stopp noch",
            )
        finally:
            for pid in (c_pid, p_pid):
                if pid is not None:
                    try:
                        os.kill(pid, signal.SIGKILL)
                    except OSError:
                        pass

    @unittest.skipUnless(
        linux_pidfd_tree_available(),
        "Linux pidfd und lesbares /proc für Fork im Bestätigungsfenster nötig",
    )
    def test_cancel_fork_during_confirmation_stops_delayed_child(self):
        """Vorbedingung: P in neuer Sitzung forkt während der Abbruch-
        Bestätigung ein Kind C in neuer Sitzung und endet.

        Aktion: ``cancel_job`` aufrufen.

        Erwartung: Der Auftrag endet ``cancelled``/``job.cancelled`` und das
        im Bestätigungsfenster geforkte Kind C ist tot.
        """
        self.assert_fork_during_stop_confirmation("cancel")

    @unittest.skipUnless(
        linux_pidfd_tree_available(),
        "Linux pidfd und lesbares /proc für Fork im Bestätigungsfenster nötig",
    )
    def test_timeout_fork_during_confirmation_stops_delayed_child(self):
        """Vorbedingung: P in neuer Sitzung forkt während der Timeout-
        Bestätigung ein Kind C in neuer Sitzung und endet.

        Aktion: Das Zeitlimit abwarten.

        Erwartung: Der Auftrag endet ``error``/``job.timeout`` und das im
        Bestätigungsfenster geforkte Kind C ist tot.
        """
        self.assert_fork_during_stop_confirmation("timeout")

    @unittest.skipUnless(
        linux_pidfd_tree_available(),
        "Linux pidfd und lesbares /proc für Token-Scan-Fenster nötig",
    )
    def test_confirmation_environ_token_scan_paused_fork_keeps_job_running_until_d_gone(self):
        """Vorbedingung: Der Führer endet natürlich; sein verzögert geforktes
        Token-tragendes Kind C lebt in neuer Sitzung. Der erste Token-Scan
        pausiert bei C, während C ein Kind D in neuer Sitzung forkt und endet.

        Aktion: Natürliches Führerende und Bestätigung abwarten, Sicht und
        Ersatzstart prüfen, dann D beenden.

        Erwartung: Solange D lebt, wird der Auftrag nicht ``done``/
        ``job.exit``/``cancelled``; er bleibt ``running`` und blockiert
        Ersatzstarts ohne Spawn. Nach D's Ende finalisiert er als ``done``.
        """
        (
            spawn,
            calls,
            spawned,
            fork_marker,
            exit_marker,
            c_pid_file,
            c_marker,
            d_pid_file,
            _d_marker,
            _e_pid_file,
        ) = self.spawn_delayed_chain_tree(leader_exits_after_marker=True)
        c_pid = d_pid = None
        try:
            job = vibe_chat.start_job(
                self.runtime, self.sid, "Hallo", popen=spawn
            )
            self.assertEqual("running", job["state"], job)
            self.assertEqual(1, len(calls))
            self.wait_persisted("running", "")
            fork_marker.write_text("fork", encoding="utf-8")
            deadline = time.time() + 5
            while time.time() < deadline and not c_pid_file.exists():
                time.sleep(0.01)
            self.assertTrue(
                c_pid_file.exists(), "Der Führer forkte kein Kind C"
            )
            c_pid = int(c_pid_file.read_text(encoding="utf-8"))
            self.assertTrue(self.pid_alive(c_pid), "Das Kind C lebte nicht")

            wrapped, state = self.pause_environ_token_on_fork(
                c_pid, c_marker, d_pid_file
            )
            with mock.patch.object(
                vibe_chat, "_proc_environ_token", side_effect=wrapped
            ):
                exit_marker.write_text("exit", encoding="utf-8")
                deadline = time.time() + 5
                while time.time() < deadline and not d_pid_file.exists():
                    time.sleep(0.01)
                self.assertTrue(
                    d_pid_file.exists(),
                    "C forkte D nicht im pausierten Token-Scan",
                )
            self.assertTrue(
                state["paused"], "Der Token-Scan für C wurde nicht pausiert"
            )
            d_pid = int(d_pid_file.read_text(encoding="utf-8"))
            self.assertTrue(self.pid_alive(d_pid), "Das Kind D lebte nicht")
            leader = spawned[0]
            leader.wait(timeout=5)
            self.assertEqual(0, leader.returncode)

            time.sleep(0.2)
            view = vibe_chat.job_view(self.runtime, self.sid)
            self.assertIsNotNone(view)
            self.assertEqual("running", view["state"], view)
            self.assertNotIn(
                view.get("code"),
                ("job.exit", "job.cancelled", "job.timeout"),
                view,
            )
            self.assertTrue(self.pid_alive(d_pid), "Das Kind D wurde beendet")
            retry_spawn = FakePopen(FakeProcess())
            with self.assertRaises(ValueError):
                vibe_chat.start_job(
                    self.runtime, self.sid, "Hallo", popen=retry_spawn
                )
            self.assertEqual(
                [], retry_spawn.calls,
                "Trotz lebendem D nach Token-Scan-Fenster wurde gestartet",
            )

            try:
                os.kill(d_pid, signal.SIGKILL)
            except OSError:
                pass
            self.wait_pid_dead(d_pid, "Das Kind D lebte nach SIGKILL noch")
            final = self.wait_job_condition(
                lambda snapshot: snapshot["state"] != "running", timeout=5
            )
            self.assertEqual("done", final["state"], final)
            self.assertEqual("", final.get("code"), final)
        finally:
            for pid in (d_pid, c_pid):
                if pid is not None:
                    try:
                        os.kill(pid, signal.SIGKILL)
                    except OSError:
                        pass

    @unittest.skipUnless(
        linux_pidfd_tree_available(),
        "Linux pidfd und lesbares /proc für Token-Scan-Fenster nötig",
    )
    def test_orphan_reconcile_token_scan_paused_fork_keeps_record_running(self):
        """Vorbedingung: Ein persistierter laufender Auftrag mit Token trägt
        einen alten Besitzer; der Führer wird beendet, während sein verzögert
        geforktes Kind C lebt. Im Token-Scan der Waisenprüfung forkt C ein
        Kind D in neuer Sitzung und endet.

        Aktion: ``job_view`` und Ersatzstart prüfen, dann D beenden.

        Erwartung: Solange D lebt, bleibt der Datensatz ``running`` und der
        Ersatzstart wird ohne Spawn abgewiesen; nach D's Ende wird als
        ``error``/``job.failed`` abgeglichen und ein neuer Start gelingt.
        """
        (
            spawn,
            calls,
            spawned,
            fork_marker,
            _exit_marker,
            c_pid_file,
            c_marker,
            d_pid_file,
            _d_marker,
            _e_pid_file,
        ) = self.spawn_delayed_chain_tree(leader_exits_after_marker=False)
        c_pid = d_pid = None
        try:
            job = vibe_chat.start_job(
                self.runtime, self.sid, "Hallo", popen=spawn
            )
            self.assertEqual("running", job["state"], job)
            self.assertEqual(1, len(calls))
            persisted = self.wait_persisted("running", "")
            old_generation = persisted.get("generation")
            fork_marker.write_text("fork", encoding="utf-8")
            deadline = time.time() + 5
            while time.time() < deadline and not c_pid_file.exists():
                time.sleep(0.01)
            self.assertTrue(
                c_pid_file.exists(), "Der Führer forkte kein Kind C"
            )
            c_pid = int(c_pid_file.read_text(encoding="utf-8"))
            self.assertTrue(self.pid_alive(c_pid), "Das Kind C lebte nicht")
            leader = spawned[0]
            self.assertIsNone(leader.poll(), "Der Führer endete vorzeitig")

            with vibe_chat.JOBS_LOCK:
                old_job = vibe_chat.JOBS.get(self.sid)
                if isinstance(old_job, dict):
                    old_job["state"] = "cancelled"
            vibe_chat.JOBS.clear()
            job_file = self.job_file()
            record = json.loads(job_file.read_text(encoding="utf-8"))
            record["owner_pid"] = os.getpid()
            record["owner_instance"] = "old-instance"
            record["agent_pid"] = leader.pid
            record["agent_pgid"] = leader.pid
            job_file.write_text(
                json.dumps(record, ensure_ascii=False, indent=1) + "\n",
                encoding="utf-8",
            )
            leader.kill()
            leader.wait(timeout=5)

            wrapped, state = self.pause_environ_token_on_fork(
                c_pid, c_marker, d_pid_file
            )
            with mock.patch.object(
                vibe_chat, "_proc_environ_token", side_effect=wrapped
            ):
                view = vibe_chat.job_view(self.runtime, self.sid)
            self.assertTrue(
                state["paused"], "Der Token-Scan für C wurde nicht pausiert"
            )
            self.assertTrue(
                d_pid_file.exists(),
                "C forkte D nicht im pausierten Token-Scan",
            )
            d_pid = int(d_pid_file.read_text(encoding="utf-8"))
            self.assertTrue(self.pid_alive(d_pid), "Das Kind D lebte nicht")
            self.assertIsNotNone(view)
            self.assertEqual("running", view["state"], view)
            retry_spawn = FakePopen(FakeProcess())
            with self.assertRaises(ValueError):
                vibe_chat.start_job(
                    self.runtime, self.sid, "Hallo", popen=retry_spawn
                )
            self.assertEqual(
                [], retry_spawn.calls,
                "Trotz lebendem D im Token-Scan-Fenster wurde gestartet",
            )

            try:
                os.kill(d_pid, signal.SIGKILL)
            except OSError:
                pass
            self.wait_pid_dead(d_pid, "Das Kind D lebte nach SIGKILL noch")
            reconciled = vibe_chat.job_view(self.runtime, self.sid)
            self.assertIsNotNone(reconciled)
            self.assertEqual("error", reconciled["state"], reconciled)
            self.assertEqual("job.failed", reconciled["code"], reconciled)
            new_spawn = FakePopen(FakeProcess())
            new_job = vibe_chat.start_job(
                self.runtime, self.sid, "Hallo", popen=new_spawn
            )
            self.assertEqual(
                1, len(new_spawn.calls), "Der neue Auftrag startete nicht einmal"
            )
            self.assertNotEqual(job["id"], new_job["id"])
            self.wait_state("done")
            new_data = self.wait_persisted("done", "")
            self.assertGreater(new_data["generation"], old_generation, new_data)
        finally:
            for pid in (d_pid, c_pid):
                if pid is not None:
                    try:
                        os.kill(pid, signal.SIGKILL)
                    except OSError:
                        pass

    @unittest.skipUnless(
        linux_pidfd_tree_available(),
        "Linux pidfd und lesbares /proc für zweiten Token-Scan nötig",
    )
    def test_confirmation_second_token_scan_paused_fork_keeps_job_running_until_e_gone(self):
        """Vorbedingung: Dreistufige Kette Führer -> C -> D -> E. Im ersten
        Token-Scan pausiert C und forkt D; im zweiten (finalen) Scan pausiert
        D und forkt E, bevor D's Umgebung gelesen wird; D endet.

        Aktion: Natürliches Führerende/Bestätigung abwarten, Sicht und
        Ersatzstart prüfen, dann E beenden.

        Erwartung: Solange E lebt, wird der Auftrag nicht ``done``/
        ``job.exit``/``cancelled``; er bleibt ``running`` und blockiert
        Ersatzstarts ohne Spawn. Nach E's Ende finalisiert er als ``done``.
        """
        (
            spawn,
            calls,
            spawned,
            fork_marker,
            exit_marker,
            c_pid_file,
            c_marker,
            d_pid_file,
            d_marker,
            e_pid_file,
        ) = self.spawn_delayed_chain_tree(
            leader_exits_after_marker=True, three_level=True
        )
        c_pid = d_pid = e_pid = None
        try:
            job = vibe_chat.start_job(
                self.runtime, self.sid, "Hallo", popen=spawn
            )
            self.assertEqual("running", job["state"], job)
            self.assertEqual(1, len(calls))
            self.wait_persisted("running", "")
            fork_marker.write_text("fork", encoding="utf-8")
            deadline = time.time() + 5
            while time.time() < deadline and not c_pid_file.exists():
                time.sleep(0.01)
            self.assertTrue(
                c_pid_file.exists(), "Der Führer forkte kein Kind C"
            )
            c_pid = int(c_pid_file.read_text(encoding="utf-8"))
            self.assertTrue(self.pid_alive(c_pid), "Das Kind C lebte nicht")

            stages = [
                {
                    "pid": c_pid,
                    "pid_file": None,
                    "marker": c_marker,
                    "child_file": d_pid_file,
                },
                {
                    "pid": None,
                    "pid_file": d_pid_file,
                    "marker": d_marker,
                    "child_file": e_pid_file,
                },
            ]
            wrapped, state = self.pause_environ_token_on_chain(stages)
            with mock.patch.object(
                vibe_chat, "_proc_environ_token", side_effect=wrapped
            ):
                exit_marker.write_text("exit", encoding="utf-8")
                deadline = time.time() + 5
                while time.time() < deadline and not e_pid_file.exists():
                    time.sleep(0.01)
                self.assertTrue(
                    e_pid_file.exists(),
                    "D forkte E nicht im zweiten Token-Scan",
                )
            self.assertEqual(
                2, state["paused"],
                "Beide Token-Scan-Stufen wurden nicht pausiert: " + repr(state),
            )
            if d_pid_file.exists():
                d_pid = int(d_pid_file.read_text(encoding="utf-8"))
            e_pid = int(e_pid_file.read_text(encoding="utf-8"))
            self.assertTrue(self.pid_alive(e_pid), "Das Kind E lebte nicht")
            leader = spawned[0]
            leader.wait(timeout=5)
            self.assertEqual(0, leader.returncode)

            time.sleep(0.2)
            view = vibe_chat.job_view(self.runtime, self.sid)
            self.assertIsNotNone(view)
            self.assertEqual("running", view["state"], view)
            self.assertNotIn(
                view.get("code"),
                ("job.exit", "job.cancelled", "job.timeout"),
                view,
            )
            self.assertTrue(self.pid_alive(e_pid), "Das Kind E wurde beendet")
            retry_spawn = FakePopen(FakeProcess())
            with self.assertRaises(ValueError):
                vibe_chat.start_job(
                    self.runtime, self.sid, "Hallo", popen=retry_spawn
                )
            self.assertEqual(
                [], retry_spawn.calls,
                "Trotz lebendem E nach zweitem Token-Scan wurde gestartet",
            )

            try:
                os.kill(e_pid, signal.SIGKILL)
            except OSError:
                pass
            self.wait_pid_dead(e_pid, "Das Kind E lebte nach SIGKILL noch")
            final = self.wait_job_condition(
                lambda snapshot: snapshot["state"] != "running", timeout=5
            )
            self.assertEqual("done", final["state"], final)
            self.assertEqual("", final.get("code"), final)
        finally:
            for pid in (e_pid, d_pid, c_pid):
                if pid is not None:
                    try:
                        os.kill(pid, signal.SIGKILL)
                    except OSError:
                        pass

    @unittest.skipUnless(
        linux_pidfd_tree_available(),
        "Linux pidfd und lesbares /proc für zweiten Token-Scan nötig",
    )
    def test_orphan_reconcile_second_token_scan_fork_keeps_record_running(self):
        """Vorbedingung: Persistierter laufender Auftrag mit Token und altem
        Besitzer; die dreistufige Kette Führer -> C -> D -> E läuft, der Führer
        wird beendet. Im ersten Token-Scan forkt C D, im zweiten (finalen) Scan
        forkt D E und endet, bevor D's Umgebung gelesen wird.

        Aktion: ``job_view`` und Ersatzstart prüfen, dann E beenden.

        Erwartung: Solange E lebt, bleibt der Datensatz ``running`` und der
        Ersatzstart wird ohne Spawn abgewiesen; nach E's Ende wird als
        ``error``/``job.failed`` abgeglichen und ein neuer Start gelingt.
        """
        (
            spawn,
            calls,
            spawned,
            fork_marker,
            _exit_marker,
            c_pid_file,
            c_marker,
            d_pid_file,
            d_marker,
            e_pid_file,
        ) = self.spawn_delayed_chain_tree(
            leader_exits_after_marker=False, three_level=True
        )
        c_pid = d_pid = e_pid = None
        try:
            job = vibe_chat.start_job(
                self.runtime, self.sid, "Hallo", popen=spawn
            )
            self.assertEqual("running", job["state"], job)
            self.assertEqual(1, len(calls))
            persisted = self.wait_persisted("running", "")
            old_generation = persisted.get("generation")
            fork_marker.write_text("fork", encoding="utf-8")
            deadline = time.time() + 5
            while time.time() < deadline and not c_pid_file.exists():
                time.sleep(0.01)
            self.assertTrue(
                c_pid_file.exists(), "Der Führer forkte kein Kind C"
            )
            c_pid = int(c_pid_file.read_text(encoding="utf-8"))
            self.assertTrue(self.pid_alive(c_pid), "Das Kind C lebte nicht")
            leader = spawned[0]
            self.assertIsNone(leader.poll(), "Der Führer endete vorzeitig")

            with vibe_chat.JOBS_LOCK:
                old_job = vibe_chat.JOBS.get(self.sid)
                if isinstance(old_job, dict):
                    old_job["state"] = "cancelled"
            vibe_chat.JOBS.clear()
            job_file = self.job_file()
            record = json.loads(job_file.read_text(encoding="utf-8"))
            record["owner_pid"] = os.getpid()
            record["owner_instance"] = "old-instance"
            record["agent_pid"] = leader.pid
            record["agent_pgid"] = leader.pid
            job_file.write_text(
                json.dumps(record, ensure_ascii=False, indent=1) + "\n",
                encoding="utf-8",
            )
            leader.kill()
            leader.wait(timeout=5)

            stages = [
                {
                    "pid": c_pid,
                    "pid_file": None,
                    "marker": c_marker,
                    "child_file": d_pid_file,
                },
                {
                    "pid": None,
                    "pid_file": d_pid_file,
                    "marker": d_marker,
                    "child_file": e_pid_file,
                },
            ]
            wrapped, state = self.pause_environ_token_on_chain(stages)
            with mock.patch.object(
                vibe_chat, "_proc_environ_token", side_effect=wrapped
            ):
                view = vibe_chat.job_view(self.runtime, self.sid)
            self.assertEqual(
                2, state["paused"],
                "Beide Token-Scan-Stufen wurden nicht pausiert: " + repr(state),
            )
            self.assertTrue(
                e_pid_file.exists(),
                "D forkte E nicht im zweiten Token-Scan",
            )
            if d_pid_file.exists():
                d_pid = int(d_pid_file.read_text(encoding="utf-8"))
            e_pid = int(e_pid_file.read_text(encoding="utf-8"))
            self.assertTrue(self.pid_alive(e_pid), "Das Kind E lebte nicht")
            self.assertIsNotNone(view)
            self.assertEqual("running", view["state"], view)
            retry_spawn = FakePopen(FakeProcess())
            with self.assertRaises(ValueError):
                vibe_chat.start_job(
                    self.runtime, self.sid, "Hallo", popen=retry_spawn
                )
            self.assertEqual(
                [], retry_spawn.calls,
                "Trotz lebendem E im zweiten Token-Scan wurde gestartet",
            )

            try:
                os.kill(e_pid, signal.SIGKILL)
            except OSError:
                pass
            self.wait_pid_dead(e_pid, "Das Kind E lebte nach SIGKILL noch")
            reconciled = vibe_chat.job_view(self.runtime, self.sid)
            self.assertIsNotNone(reconciled)
            self.assertEqual("error", reconciled["state"], reconciled)
            self.assertEqual("job.failed", reconciled["code"], reconciled)
            new_spawn = FakePopen(FakeProcess())
            new_job = vibe_chat.start_job(
                self.runtime, self.sid, "Hallo", popen=new_spawn
            )
            self.assertEqual(
                1, len(new_spawn.calls), "Der neue Auftrag startete nicht einmal"
            )
            self.assertNotEqual(job["id"], new_job["id"])
            self.wait_state("done")
            new_data = self.wait_persisted("done", "")
            self.assertGreater(new_data["generation"], old_generation, new_data)
        finally:
            for pid in (e_pid, d_pid, c_pid):
                if pid is not None:
                    try:
                        os.kill(pid, signal.SIGKILL)
                    except OSError:
                        pass

    @unittest.skipUnless(
        linux_pidfd_tree_available(),
        "Linux pidfd und lesbares /proc für Subreaper-Token-Scan nötig",
    )
    def test_confirmation_live_parent_vanish_fork_keeps_job_running_until_e_gone(self):
        """Vorbedingung: Token-tragende Kette C -> D -> E hängt an einem
        lebenden, nicht erfassten gleich-UID-Subreaper P in der ``/proc``-
        Tabelle. Im Token-Scan pausiert C und forkt D; im zweiten Scan
        pausiert D und forkt E.

        Aktion: Natürliches Führerende/Bestätigung abwarten, Sicht und
        Ersatzstart prüfen, dann E beenden.

        Erwartung: Solange E lebt, bleibt der Auftrag ``running`` (nicht
        ``done``/``job.exit``/``cancelled``) und blockiert Ersatzstarts ohne
        Spawn; nach E's Ende finalisiert er als ``done``.
        """
        spawn, calls, spawned, exit_marker = self.spawn_marker_exit_leader()
        (
            parent,
            _p_ready,
            _spawn_marker,
            c_pid_file,
            c_marker,
            d_pid_file,
            d_marker,
            e_pid_file,
        ) = (None,) * 8
        c_pid = d_pid = e_pid = None
        try:
            job = vibe_chat.start_job(
                self.runtime, self.sid, "Hallo", popen=spawn
            )
            self.assertEqual("running", job["state"], job)
            self.assertEqual(1, len(calls))
            persisted = self.wait_persisted("running", "")
            tree = persisted.get("agent_tree")
            self.assertIsInstance(tree, dict, persisted)
            job_marker = tree.get("token")
            self.assertTrue(job_marker, "Persistierte Baumkenntnis hat keinen Marker")

            (
                parent,
                _p_ready,
                _spawn_marker,
                c_pid_file,
                c_marker,
                d_pid_file,
                d_marker,
                e_pid_file,
            ) = self.spawn_subreaper_chain(job_marker, spawn_on_marker=False)
            self.assertIsNone(parent.poll(), "Der Elternprozess P lief nicht")
            deadline = time.time() + 5
            while time.time() < deadline and not c_pid_file.exists():
                time.sleep(0.01)
            self.assertTrue(c_pid_file.exists(), "P startete kein Kind C")
            c_pid = int(c_pid_file.read_text(encoding="utf-8"))
            self.assertTrue(self.pid_alive(c_pid), "Das Kind C lebte nicht")

            stages = [
                {
                    "pid": c_pid,
                    "pid_file": None,
                    "marker": c_marker,
                    "child_file": d_pid_file,
                },
                {
                    "pid": None,
                    "pid_file": d_pid_file,
                    "marker": d_marker,
                    "child_file": e_pid_file,
                },
            ]
            wrapped, state = self.pause_environ_token_on_chain(stages)
            with mock.patch.object(
                vibe_chat, "_proc_environ_token", side_effect=wrapped
            ):
                exit_marker.write_text("exit", encoding="utf-8")
                deadline = time.time() + 5
                while time.time() < deadline and not e_pid_file.exists():
                    time.sleep(0.01)
                self.assertTrue(
                    e_pid_file.exists(),
                    "D forkte E nicht im zweiten Token-Scan",
                )
            self.assertEqual(
                2, state["paused"],
                "Beide Token-Scan-Stufen wurden nicht pausiert: " + repr(state),
            )
            if d_pid_file.exists():
                d_pid = int(d_pid_file.read_text(encoding="utf-8"))
            e_pid = int(e_pid_file.read_text(encoding="utf-8"))
            self.assertTrue(self.pid_alive(e_pid), "Das Kind E lebte nicht")
            leader = spawned[0]
            leader.wait(timeout=5)
            self.assertEqual(0, leader.returncode)

            time.sleep(0.2)
            view = vibe_chat.job_view(self.runtime, self.sid)
            self.assertIsNotNone(view)
            self.assertEqual("running", view["state"], view)
            self.assertNotIn(
                view.get("code"),
                ("job.exit", "job.cancelled", "job.timeout"),
                view,
            )
            self.assertTrue(self.pid_alive(e_pid), "Das Kind E wurde beendet")
            retry_spawn = FakePopen(FakeProcess())
            with self.assertRaises(ValueError):
                vibe_chat.start_job(
                    self.runtime, self.sid, "Hallo", popen=retry_spawn
                )
            self.assertEqual(
                [], retry_spawn.calls,
                "Trotz lebendem E mit lebendem Elternprozess wurde gestartet",
            )

            try:
                os.kill(e_pid, signal.SIGKILL)
            except OSError:
                pass
            self.wait_pid_dead(e_pid, "Das Kind E lebte nach SIGKILL noch")
            final = self.wait_job_condition(
                lambda snapshot: snapshot["state"] != "running", timeout=5
            )
            self.assertEqual("done", final["state"], final)
            self.assertEqual("", final.get("code"), final)
        finally:
            for pid in (e_pid, d_pid, c_pid):
                if pid is not None:
                    try:
                        os.kill(pid, signal.SIGKILL)
                    except OSError:
                        pass

    @unittest.skipUnless(
        linux_pidfd_tree_available(),
        "Linux pidfd und lesbares /proc für Subreaper-Token-Scan nötig",
    )
    def test_orphan_live_parent_vanish_fork_keeps_record_running(self):
        """Vorbedingung: Persistierter laufender Auftrag mit altem Besitzer
        und Token; C -> D -> E hängt an lebendem, nicht erfasstem gleich-UID-
        Subreaper P. Im Token-Scan pausieren C (forkt D) und D (forkt E).

        Aktion: ``job_view`` und Ersatzstart prüfen, dann E beenden.

        Erwartung: Solange E lebt, bleibt der Datensatz ``running`` und der
        Ersatzstart wird ohne Spawn abgewiesen; nach E's Ende wird als
        ``error``/``job.failed`` abgeglichen und ein neuer Start gelingt.
        """
        spawn, calls, spawned, _exit_marker = self.spawn_marker_exit_leader()
        parent = None
        c_pid = d_pid = e_pid = None
        c_pid_file = c_marker = d_pid_file = d_marker = e_pid_file = None
        try:
            job = vibe_chat.start_job(
                self.runtime, self.sid, "Hallo", popen=spawn
            )
            self.assertEqual("running", job["state"], job)
            self.assertEqual(1, len(calls))
            persisted = self.wait_persisted("running", "")
            old_generation = persisted.get("generation")
            tree = persisted.get("agent_tree")
            self.assertIsInstance(tree, dict, persisted)
            job_marker = tree.get("token")
            self.assertTrue(job_marker, "Persistierte Baumkenntnis hat keinen Marker")

            (
                parent,
                _p_ready,
                _spawn_marker,
                c_pid_file,
                c_marker,
                d_pid_file,
                d_marker,
                e_pid_file,
            ) = self.spawn_subreaper_chain(job_marker, spawn_on_marker=False)
            self.assertIsNone(parent.poll(), "Der Elternprozess P lief nicht")
            deadline = time.time() + 5
            while time.time() < deadline and not c_pid_file.exists():
                time.sleep(0.01)
            self.assertTrue(c_pid_file.exists(), "P startete kein Kind C")
            c_pid = int(c_pid_file.read_text(encoding="utf-8"))
            self.assertTrue(self.pid_alive(c_pid), "Das Kind C lebte nicht")
            leader = spawned[0]

            with vibe_chat.JOBS_LOCK:
                old_job = vibe_chat.JOBS.get(self.sid)
                if isinstance(old_job, dict):
                    old_job["state"] = "cancelled"
            vibe_chat.JOBS.clear()
            job_file = self.job_file()
            record = json.loads(job_file.read_text(encoding="utf-8"))
            record["owner_pid"] = os.getpid()
            record["owner_instance"] = "old-instance"
            record["agent_pid"] = leader.pid
            record["agent_pgid"] = leader.pid
            job_file.write_text(
                json.dumps(record, ensure_ascii=False, indent=1) + "\n",
                encoding="utf-8",
            )
            leader.kill()
            leader.wait(timeout=5)

            stages = [
                {
                    "pid": c_pid,
                    "pid_file": None,
                    "marker": c_marker,
                    "child_file": d_pid_file,
                },
                {
                    "pid": None,
                    "pid_file": d_pid_file,
                    "marker": d_marker,
                    "child_file": e_pid_file,
                },
            ]
            wrapped, state = self.pause_environ_token_on_chain(stages)
            with mock.patch.object(
                vibe_chat, "_proc_environ_token", side_effect=wrapped
            ):
                view = vibe_chat.job_view(self.runtime, self.sid)
            self.assertEqual(
                2, state["paused"],
                "Beide Token-Scan-Stufen wurden nicht pausiert: " + repr(state),
            )
            self.assertTrue(
                e_pid_file.exists(),
                "D forkte E nicht im zweiten Token-Scan",
            )
            if d_pid_file.exists():
                d_pid = int(d_pid_file.read_text(encoding="utf-8"))
            e_pid = int(e_pid_file.read_text(encoding="utf-8"))
            self.assertTrue(self.pid_alive(e_pid), "Das Kind E lebte nicht")
            self.assertIsNotNone(view)
            self.assertEqual("running", view["state"], view)
            retry_spawn = FakePopen(FakeProcess())
            with self.assertRaises(ValueError):
                vibe_chat.start_job(
                    self.runtime, self.sid, "Hallo", popen=retry_spawn
                )
            self.assertEqual(
                [], retry_spawn.calls,
                "Trotz lebendem E mit lebendem Elternprozess wurde gestartet",
            )

            try:
                os.kill(e_pid, signal.SIGKILL)
            except OSError:
                pass
            self.wait_pid_dead(e_pid, "Das Kind E lebte nach SIGKILL noch")
            reconciled = vibe_chat.job_view(self.runtime, self.sid)
            self.assertIsNotNone(reconciled)
            self.assertEqual("error", reconciled["state"], reconciled)
            self.assertEqual("job.failed", reconciled["code"], reconciled)
            new_spawn = FakePopen(FakeProcess())
            new_job = vibe_chat.start_job(
                self.runtime, self.sid, "Hallo", popen=new_spawn
            )
            self.assertEqual(
                1, len(new_spawn.calls), "Der neue Auftrag startete nicht einmal"
            )
            self.assertNotEqual(job["id"], new_job["id"])
            self.wait_state("done")
            new_data = self.wait_persisted("done", "")
            self.assertGreater(new_data["generation"], old_generation, new_data)
        finally:
            for pid in (e_pid, d_pid, c_pid):
                if pid is not None:
                    try:
                        os.kill(pid, signal.SIGKILL)
                    except OSError:
                        pass

    def assert_stop_second_clean_pass_fork(self, mode):
        """Zweiter sauberer Bestätigungs-Scan: D forkt E und endet."""
        script = (
            "import pathlib, sys, time\n"
            "pathlib.Path(sys.argv[1]).write_text('ready')\n"
            "while True:\n"
            "    time.sleep(1)\n"
        )
        spawn, calls, spawned = self.real_script_spawn(script)
        parent = None
        c_pid = d_pid = e_pid = None
        c_pid_file = c_marker = d_pid_file = d_marker = e_pid_file = None
        try:
            if mode == "cancel":
                job = vibe_chat.start_job(
                    self.runtime, self.sid, "Hallo", popen=spawn
                )
                expected_state, expected_code = "cancelled", "job.cancelled"
            else:
                job = vibe_chat.start_job(
                    self.runtime, self.sid, "Hallo",
                    popen=spawn, timeout=2.5,
                )
                expected_state, expected_code = "error", "job.timeout"
            self.assertEqual("running", job["state"], job)
            self.assertEqual(1, len(calls))
            persisted = self.wait_persisted("running", "")
            tree = persisted.get("agent_tree")
            self.assertIsInstance(tree, dict, persisted)
            job_marker = tree.get("token")
            self.assertTrue(job_marker, "Persistierte Baumkenntnis hat keinen Marker")

            (
                parent,
                _p_ready,
                spawn_marker,
                c_pid_file,
                c_marker,
                d_pid_file,
                d_marker,
                e_pid_file,
            ) = self.spawn_subreaper_chain(job_marker, spawn_on_marker=True)
            self.assertIsNone(parent.poll(), "Der Elternprozess P lief nicht")

            real_tree_gone = vibe_chat._tree_gone
            real_table = vibe_chat._proc_table
            active = {"in_tree_gone": False}
            table_calls = {"count": 0}

            def tree_gone_hook(proc, tracker):
                active["in_tree_gone"] = True
                try:
                    return real_tree_gone(proc, tracker)
                finally:
                    active["in_tree_gone"] = False

            def table_hook():
                if active["in_tree_gone"]:
                    table_calls["count"] += 1
                    if table_calls["count"] == 2:
                        spawn_marker.write_text("spawn", encoding="utf-8")
                        deadline = time.time() + 5
                        while (
                            time.time() < deadline
                            and not c_pid_file.exists()
                        ):
                            time.sleep(0.01)
                        if c_pid_file.exists():
                            c_marker.write_text("fork", encoding="utf-8")
                            deadline = time.time() + 5
                            while (
                                time.time() < deadline
                                and not d_pid_file.exists()
                            ):
                                time.sleep(0.01)
                            if c_pid_file.exists():
                                c_value = int(
                                    c_pid_file.read_text(encoding="utf-8")
                                )
                                exit_deadline = time.time() + 2
                                while (
                                    time.time() < exit_deadline
                                    and self.pid_alive(c_value)
                                ):
                                    time.sleep(0.01)
                return real_table()

            stages = [
                {
                    "pid": None,
                    "pid_file": d_pid_file,
                    "marker": d_marker,
                    "child_file": e_pid_file,
                }
            ]
            wrapped, state = self.pause_environ_token_on_chain(stages)
            with (
                mock.patch.object(vibe_chat, "STOP_GRACE", 0.8),
                mock.patch.object(
                    vibe_chat, "_tree_gone", side_effect=tree_gone_hook
                ),
                mock.patch.object(
                    vibe_chat, "_proc_table", side_effect=table_hook
                ),
                mock.patch.object(
                    vibe_chat, "_proc_environ_token", side_effect=wrapped
                ),
            ):
                if mode == "cancel":
                    view = vibe_chat.cancel_job(self.sid)
                else:
                    view = self.wait_job("error", "job.timeout", timeout=15)
            self.assertGreaterEqual(
                table_calls["count"],
                2,
                "Der zweite Bestätigungs-Scan wurde nicht erreicht: "
                + repr(table_calls),
            )
            self.assertEqual(
                1, state["paused"],
                "Der Token-Scan für D wurde nicht pausiert: " + repr(state),
            )
            self.assertTrue(
                e_pid_file.exists(),
                "D forkte E nicht im zweiten sauberen Scan",
            )
            if d_pid_file.exists():
                d_pid = int(d_pid_file.read_text(encoding="utf-8"))
            e_pid = int(e_pid_file.read_text(encoding="utf-8"))
            self.assertEqual(expected_state, view["state"], view)
            self.assertEqual(expected_code, view.get("code"), view)
            self.assertIsNone(
                parent.poll(), "Der nicht erfasste Elternprozess P wurde beendet"
            )
            self.wait_pid_dead(
                e_pid,
                "Das im zweiten sauberen Scan geforkte Kind E lebte nach dem Stopp noch",
            )
        finally:
            for pid in (e_pid, d_pid, c_pid):
                if pid is not None:
                    try:
                        os.kill(pid, signal.SIGKILL)
                    except OSError:
                        pass

    @unittest.skipUnless(
        linux_pidfd_tree_available(),
        "Linux pidfd und lesbares /proc für zweiten sauberen Scan nötig",
    )
    def test_cancel_second_clean_pass_fork_stops_e(self):
        """Vorbedingung: Der erste Token-Scan der Abbruch-Bestätigung ist
        sauber; im zweiten sauberen Scan forkt D E in neuer Sitzung und endet.

        Aktion: ``cancel_job`` aufrufen.

        Erwartung: Der Auftrag endet ``cancelled``/``job.cancelled`` und E ist
        danach tot; der nicht erfasste Elternprozess P lebt weiter.
        """
        self.assert_stop_second_clean_pass_fork("cancel")

    @unittest.skipUnless(
        linux_pidfd_tree_available(),
        "Linux pidfd und lesbares /proc für zweiten sauberen Scan nötig",
    )
    def test_timeout_second_clean_pass_fork_stops_e(self):
        """Vorbedingung: Der erste Token-Scan der Timeout-Bestätigung ist
        sauber; im zweiten sauberen Scan forkt D E in neuer Sitzung und endet.

        Aktion: Das Zeitlimit abwarten.

        Erwartung: Der Auftrag endet ``error``/``job.timeout`` und E ist
        danach tot; der nicht erfasste Elternprozess P lebt weiter.
        """
        self.assert_stop_second_clean_pass_fork("timeout")

    @unittest.skipUnless(
        linux_pidfd_tree_available(),
        "Linux pidfd und lesbares /proc für Enumerations-Lücke nötig",
    )
    def test_confirmation_enumeration_vanish_fork_keeps_job_running_until_e_gone(self):
        """Vorbedingung: C steht in der ``/proc``-Namensliste; sein erster
        ``_proc_stat`` pausiert, während C D forkt und endet. In der zweiten
        Runde verschwindet D ebenso, während D E forkt und endet.

        Aktion: Natürliches Führerende/Bestätigung abwarten, Sicht und
        Ersatzstart prüfen, dann E beenden.

        Erwartung: Solange E lebt, bleibt der Auftrag ``running`` (nicht
        ``done``/``job.exit``/``cancelled``) und blockiert Ersatzstarts ohne
        Spawn; nach E's Ende finalisiert er als ``done``.
        """
        spawn, calls, spawned, exit_marker = self.spawn_marker_exit_leader()
        parent = None
        c_pid = d_pid = e_pid = None
        c_pid_file = c_marker = d_pid_file = d_marker = e_pid_file = None
        try:
            job = vibe_chat.start_job(
                self.runtime, self.sid, "Hallo", popen=spawn
            )
            self.assertEqual("running", job["state"], job)
            self.assertEqual(1, len(calls))
            persisted = self.wait_persisted("running", "")
            tree = persisted.get("agent_tree")
            self.assertIsInstance(tree, dict, persisted)
            job_marker = tree.get("token")
            self.assertTrue(job_marker, "Persistierte Baumkenntnis hat keinen Marker")

            (
                parent,
                _p_ready,
                _spawn_marker,
                c_pid_file,
                c_marker,
                d_pid_file,
                d_marker,
                e_pid_file,
            ) = self.spawn_subreaper_chain(job_marker, spawn_on_marker=False)
            self.assertIsNone(parent.poll(), "Der Elternprozess P lief nicht")
            deadline = time.time() + 5
            while time.time() < deadline and not c_pid_file.exists():
                time.sleep(0.01)
            self.assertTrue(c_pid_file.exists(), "P startete kein Kind C")
            c_pid = int(c_pid_file.read_text(encoding="utf-8"))
            self.assertTrue(self.pid_alive(c_pid), "Das Kind C lebte nicht")

            wrapped, state = self.pause_proc_stat_on_enumeration(
                c_pid_file, c_marker, d_pid_file, d_marker, e_pid_file
            )
            with mock.patch.object(
                vibe_chat, "_proc_stat", side_effect=wrapped
            ):
                exit_marker.write_text("exit", encoding="utf-8")
                deadline = time.time() + 5
                while time.time() < deadline and not e_pid_file.exists():
                    time.sleep(0.01)
                self.assertTrue(
                    e_pid_file.exists(),
                    "D forkte E nicht im zweiten Enumerations-Scan",
                )
            self.assertEqual(
                2, state["paused"],
                "Beide Enumerations-Stufen wurden nicht pausiert: " + repr(state),
            )
            if d_pid_file.exists():
                d_pid = int(d_pid_file.read_text(encoding="utf-8"))
            e_pid = int(e_pid_file.read_text(encoding="utf-8"))
            self.assertTrue(self.pid_alive(e_pid), "Das Kind E lebte nicht")
            leader = spawned[0]
            leader.wait(timeout=5)
            self.assertEqual(0, leader.returncode)

            time.sleep(0.2)
            view = vibe_chat.job_view(self.runtime, self.sid)
            self.assertIsNotNone(view)
            self.assertEqual("running", view["state"], view)
            self.assertNotIn(
                view.get("code"),
                ("job.exit", "job.cancelled", "job.timeout"),
                view,
            )
            self.assertTrue(self.pid_alive(e_pid), "Das Kind E wurde beendet")
            retry_spawn = FakePopen(FakeProcess())
            with self.assertRaises(ValueError):
                vibe_chat.start_job(
                    self.runtime, self.sid, "Hallo", popen=retry_spawn
                )
            self.assertEqual(
                [], retry_spawn.calls,
                "Trotz lebendem E nach Enumerations-Lücke wurde gestartet",
            )

            try:
                os.kill(e_pid, signal.SIGKILL)
            except OSError:
                pass
            self.wait_pid_dead(e_pid, "Das Kind E lebte nach SIGKILL noch")
            final = self.wait_job_condition(
                lambda snapshot: snapshot["state"] != "running", timeout=5
            )
            self.assertEqual("done", final["state"], final)
            self.assertEqual("", final.get("code"), final)
        finally:
            for pid in (e_pid, d_pid, c_pid):
                if pid is not None:
                    try:
                        os.kill(pid, signal.SIGKILL)
                    except OSError:
                        pass

    @unittest.skipUnless(
        linux_pidfd_tree_available(),
        "Linux pidfd und lesbares /proc für Enumerations-Lücke nötig",
    )
    def test_orphan_enumeration_vanish_fork_keeps_record_running(self):
        """Vorbedingung: Persistierter laufender Auftrag mit altem Besitzer
        und Token; C verschwindet im ersten Enumerations-Scan (forkt D), D im
        zweiten (forkt E), jeweils vor dem ersten ``_proc_stat``.

        Aktion: ``job_view`` und Ersatzstart prüfen, dann E beenden.

        Erwartung: Solange E lebt, bleibt der Datensatz ``running`` und der
        Ersatzstart wird ohne Spawn abgewiesen; nach E's Ende wird als
        ``error``/``job.failed`` abgeglichen und ein neuer Start gelingt.
        """
        spawn, calls, spawned, _exit_marker = self.spawn_marker_exit_leader()
        parent = None
        c_pid = d_pid = e_pid = None
        c_pid_file = c_marker = d_pid_file = d_marker = e_pid_file = None
        try:
            job = vibe_chat.start_job(
                self.runtime, self.sid, "Hallo", popen=spawn
            )
            self.assertEqual("running", job["state"], job)
            self.assertEqual(1, len(calls))
            persisted = self.wait_persisted("running", "")
            old_generation = persisted.get("generation")
            tree = persisted.get("agent_tree")
            self.assertIsInstance(tree, dict, persisted)
            job_marker = tree.get("token")
            self.assertTrue(job_marker, "Persistierte Baumkenntnis hat keinen Marker")

            (
                parent,
                _p_ready,
                _spawn_marker,
                c_pid_file,
                c_marker,
                d_pid_file,
                d_marker,
                e_pid_file,
            ) = self.spawn_subreaper_chain(job_marker, spawn_on_marker=False)
            self.assertIsNone(parent.poll(), "Der Elternprozess P lief nicht")
            deadline = time.time() + 5
            while time.time() < deadline and not c_pid_file.exists():
                time.sleep(0.01)
            self.assertTrue(c_pid_file.exists(), "P startete kein Kind C")
            c_pid = int(c_pid_file.read_text(encoding="utf-8"))
            self.assertTrue(self.pid_alive(c_pid), "Das Kind C lebte nicht")
            leader = spawned[0]

            with vibe_chat.JOBS_LOCK:
                old_job = vibe_chat.JOBS.get(self.sid)
                if isinstance(old_job, dict):
                    old_job["state"] = "cancelled"
            vibe_chat.JOBS.clear()
            job_file = self.job_file()
            record = json.loads(job_file.read_text(encoding="utf-8"))
            record["owner_pid"] = os.getpid()
            record["owner_instance"] = "old-instance"
            record["agent_pid"] = leader.pid
            record["agent_pgid"] = leader.pid
            job_file.write_text(
                json.dumps(record, ensure_ascii=False, indent=1) + "\n",
                encoding="utf-8",
            )
            leader.kill()
            leader.wait(timeout=5)

            wrapped, state = self.pause_proc_stat_on_enumeration(
                c_pid_file, c_marker, d_pid_file, d_marker, e_pid_file
            )
            with mock.patch.object(
                vibe_chat, "_proc_stat", side_effect=wrapped
            ):
                view = vibe_chat.job_view(self.runtime, self.sid)
            self.assertEqual(
                2, state["paused"],
                "Beide Enumerations-Stufen wurden nicht pausiert: " + repr(state),
            )
            self.assertTrue(
                e_pid_file.exists(),
                "D forkte E nicht im zweiten Enumerations-Scan",
            )
            if d_pid_file.exists():
                d_pid = int(d_pid_file.read_text(encoding="utf-8"))
            e_pid = int(e_pid_file.read_text(encoding="utf-8"))
            self.assertTrue(self.pid_alive(e_pid), "Das Kind E lebte nicht")
            self.assertIsNotNone(view)
            self.assertEqual("running", view["state"], view)
            retry_spawn = FakePopen(FakeProcess())
            with self.assertRaises(ValueError):
                vibe_chat.start_job(
                    self.runtime, self.sid, "Hallo", popen=retry_spawn
                )
            self.assertEqual(
                [], retry_spawn.calls,
                "Trotz lebendem E in der Enumerations-Lücke wurde gestartet",
            )

            try:
                os.kill(e_pid, signal.SIGKILL)
            except OSError:
                pass
            self.wait_pid_dead(e_pid, "Das Kind E lebte nach SIGKILL noch")
            reconciled = vibe_chat.job_view(self.runtime, self.sid)
            self.assertIsNotNone(reconciled)
            self.assertEqual("error", reconciled["state"], reconciled)
            self.assertEqual("job.failed", reconciled["code"], reconciled)
            new_spawn = FakePopen(FakeProcess())
            new_job = vibe_chat.start_job(
                self.runtime, self.sid, "Hallo", popen=new_spawn
            )
            self.assertEqual(
                1, len(new_spawn.calls), "Der neue Auftrag startete nicht einmal"
            )
            self.assertNotEqual(job["id"], new_job["id"])
            self.wait_state("done")
            new_data = self.wait_persisted("done", "")
            self.assertGreater(new_data["generation"], old_generation, new_data)
        finally:
            for pid in (e_pid, d_pid, c_pid):
                if pid is not None:
                    try:
                        os.kill(pid, signal.SIGKILL)
                    except OSError:
                        pass

    def assert_stop_enumeration_vanish(self, mode):
        """C/D verschwinden in der Bestätigung zwischen listdir und Stat."""
        script = (
            "import pathlib, sys, time\n"
            "pathlib.Path(sys.argv[1]).write_text('ready')\n"
            "while True:\n"
            "    time.sleep(1)\n"
        )
        spawn, calls, spawned = self.real_script_spawn(script)
        parent = None
        c_pid = d_pid = e_pid = None
        c_pid_file = c_marker = d_pid_file = d_marker = e_pid_file = None
        try:
            if mode == "cancel":
                job = vibe_chat.start_job(
                    self.runtime, self.sid, "Hallo", popen=spawn
                )
                expected_state, expected_code = "cancelled", "job.cancelled"
            else:
                job = vibe_chat.start_job(
                    self.runtime, self.sid, "Hallo",
                    popen=spawn, timeout=2.5,
                )
                expected_state, expected_code = "error", "job.timeout"
            self.assertEqual("running", job["state"], job)
            self.assertEqual(1, len(calls))
            persisted = self.wait_persisted("running", "")
            tree = persisted.get("agent_tree")
            self.assertIsInstance(tree, dict, persisted)
            job_marker = tree.get("token")
            self.assertTrue(job_marker, "Persistierte Baumkenntnis hat keinen Marker")

            (
                parent,
                _p_ready,
                spawn_marker,
                c_pid_file,
                c_marker,
                d_pid_file,
                d_marker,
                e_pid_file,
            ) = self.spawn_subreaper_chain(job_marker, spawn_on_marker=True)
            self.assertIsNone(parent.poll(), "Der Elternprozess P lief nicht")

            wrapped, state = self.pause_proc_stat_on_enumeration(
                c_pid_file, c_marker, d_pid_file, d_marker, e_pid_file
            )
            real_tree_gone = vibe_chat._tree_gone

            def tree_gone_hook(proc, tracker):
                if not spawn_marker.exists():
                    spawn_marker.write_text("spawn", encoding="utf-8")
                    deadline = time.time() + 5
                    while (
                        time.time() < deadline
                        and not c_pid_file.exists()
                    ):
                        time.sleep(0.01)
                return real_tree_gone(proc, tracker)

            with (
                mock.patch.object(vibe_chat, "STOP_GRACE", 0.8),
                mock.patch.object(
                    vibe_chat, "_tree_gone", side_effect=tree_gone_hook
                ),
                mock.patch.object(
                    vibe_chat, "_proc_stat", side_effect=wrapped
                ),
            ):
                if mode == "cancel":
                    view = vibe_chat.cancel_job(self.sid)
                else:
                    view = self.wait_job("error", "job.timeout", timeout=15)
            self.assertEqual(
                2, state["paused"],
                "Beide Enumerations-Stufen wurden nicht pausiert: " + repr(state),
            )
            self.assertTrue(
                e_pid_file.exists(),
                "D forkte E nicht im zweiten Enumerations-Scan",
            )
            if d_pid_file.exists():
                d_pid = int(d_pid_file.read_text(encoding="utf-8"))
            e_pid = int(e_pid_file.read_text(encoding="utf-8"))
            self.assertEqual(expected_state, view["state"], view)
            self.assertEqual(expected_code, view.get("code"), view)
            self.assertIsNone(
                parent.poll(), "Der nicht erfasste Elternprozess P wurde beendet"
            )
            self.wait_pid_dead(
                e_pid,
                "Das in der Enumerations-Lücke geforkte Kind E lebte nach dem Stopp noch",
            )
        finally:
            for pid in (e_pid, d_pid, c_pid):
                if pid is not None:
                    try:
                        os.kill(pid, signal.SIGKILL)
                    except OSError:
                        pass

    @unittest.skipUnless(
        linux_pidfd_tree_available(),
        "Linux pidfd und lesbares /proc für Enumerations-Lücke nötig",
    )
    def test_cancel_enumeration_vanish_fork_stops_e(self):
        """Vorbedingung: Während der Abbruch-Bestätigung verschwinden C und D
        zwischen ``listdir`` und erstem ``_proc_stat`` und forken D/E.

        Aktion: ``cancel_job`` aufrufen.

        Erwartung: Der Auftrag endet ``cancelled``/``job.cancelled`` und E ist
        danach tot; der nicht erfasste Elternprozess P lebt weiter.
        """
        self.assert_stop_enumeration_vanish("cancel")

    @unittest.skipUnless(
        linux_pidfd_tree_available(),
        "Linux pidfd und lesbares /proc für Enumerations-Lücke nötig",
    )
    def test_timeout_enumeration_vanish_fork_stops_e(self):
        """Vorbedingung: Während der Timeout-Bestätigung verschwinden C und D
        zwischen ``listdir`` und erstem ``_proc_stat`` und forken D/E.

        Aktion: Das Zeitlimit abwarten.

        Erwartung: Der Auftrag endet ``error``/``job.timeout`` und E ist
        danach tot; der nicht erfasste Elternprozess P lebt weiter.
        """
        self.assert_stop_enumeration_vanish("timeout")

    @unittest.skipUnless(
        linux_pidfd_tree_available(),
        "Linux pidfd und lesbares /proc für Zombie-Enumerations-Lücke nötig",
    )
    def test_confirmation_zombie_in_listdir_fork_keeps_job_running_until_e_gone(self):
        """Vorbedingung: C und D bleiben unter nicht wieder aufsammelndem
        Subreaper P als Zombies bestehen. Beim ersten Stat in der Listdir-
        Liste forkt C D und wird Zombie; in der zweiten Runde forkt D E und
        wird Zombie.

        Aktion: Natürliches Führerende/Bestätigung abwarten, Sicht und
        Ersatzstart prüfen, dann E beenden.

        Erwartung: Solange E lebt, bleibt der Auftrag ``running`` (nicht
        ``done``/``job.exit``/``cancelled``) und blockiert Ersatzstarts ohne
        Spawn; nach E's Ende finalisiert er als ``done``.
        """
        spawn, calls, spawned, exit_marker = self.spawn_marker_exit_leader()
        parent = None
        c_pid = d_pid = e_pid = None
        c_pid_file = c_marker = d_pid_file = d_marker = e_pid_file = None
        try:
            job = vibe_chat.start_job(
                self.runtime, self.sid, "Hallo", popen=spawn
            )
            self.assertEqual("running", job["state"], job)
            self.assertEqual(1, len(calls))
            persisted = self.wait_persisted("running", "")
            tree = persisted.get("agent_tree")
            self.assertIsInstance(tree, dict, persisted)
            job_marker = tree.get("token")
            self.assertTrue(job_marker, "Persistierte Baumkenntnis hat keinen Marker")

            (
                parent,
                _p_ready,
                _spawn_marker,
                c_pid_file,
                c_marker,
                d_pid_file,
                d_marker,
                e_pid_file,
            ) = self.spawn_subreaper_chain(
                job_marker, spawn_on_marker=False, reap_children=False
            )
            self.assertIsNone(parent.poll(), "Der Elternprozess P lief nicht")
            deadline = time.time() + 5
            while time.time() < deadline and not c_pid_file.exists():
                time.sleep(0.01)
            self.assertTrue(c_pid_file.exists(), "P startete kein Kind C")
            c_pid = int(c_pid_file.read_text(encoding="utf-8"))
            self.assertTrue(self.pid_alive(c_pid), "Das Kind C lebte nicht")

            wrapped, state = self.pause_proc_stat_on_enumeration(
                c_pid_file, c_marker, d_pid_file, d_marker, e_pid_file
            )
            with mock.patch.object(
                vibe_chat, "_proc_stat", side_effect=wrapped
            ):
                exit_marker.write_text("exit", encoding="utf-8")
                deadline = time.time() + 5
                while time.time() < deadline and not e_pid_file.exists():
                    time.sleep(0.01)
                self.assertTrue(
                    e_pid_file.exists(),
                    "D forkte E nicht im zweiten Zombie-Enumerations-Scan",
                )
            self.assertEqual(
                2, state["paused"],
                "Beide Enumerations-Stufen wurden nicht pausiert: " + repr(state),
            )
            if d_pid_file.exists():
                d_pid = int(d_pid_file.read_text(encoding="utf-8"))
            e_pid = int(e_pid_file.read_text(encoding="utf-8"))
            self.assertTrue(self.pid_alive(e_pid), "Das Kind E lebte nicht")
            self.assertFalse(
                self.pid_dead_or_zombie(e_pid), "Das Kind E war bereits beendet"
            )
            leader = spawned[0]
            leader.wait(timeout=5)
            self.assertEqual(0, leader.returncode)

            time.sleep(0.2)
            view = vibe_chat.job_view(self.runtime, self.sid)
            self.assertIsNotNone(view)
            self.assertEqual("running", view["state"], view)
            self.assertNotIn(
                view.get("code"),
                ("job.exit", "job.cancelled", "job.timeout"),
                view,
            )
            retry_spawn = FakePopen(FakeProcess())
            with self.assertRaises(ValueError):
                vibe_chat.start_job(
                    self.runtime, self.sid, "Hallo", popen=retry_spawn
                )
            self.assertEqual(
                [], retry_spawn.calls,
                "Trotz lebendem E nach Zombie-Enumerations-Lücke wurde gestartet",
            )

            try:
                os.kill(e_pid, signal.SIGKILL)
            except OSError:
                pass
            self.wait_pid_dead_or_zombie(
                e_pid, "Das Kind E lebte nach SIGKILL noch"
            )
            final = self.wait_job_condition(
                lambda snapshot: snapshot["state"] != "running", timeout=5
            )
            self.assertEqual("done", final["state"], final)
            self.assertEqual("", final.get("code"), final)
        finally:
            for pid in (e_pid, d_pid, c_pid):
                if pid is not None:
                    try:
                        os.kill(pid, signal.SIGKILL)
                    except OSError:
                        pass

    @unittest.skipUnless(
        linux_pidfd_tree_available(),
        "Linux pidfd und lesbares /proc für Zombie-Enumerations-Lücke nötig",
    )
    def test_orphan_zombie_in_listdir_fork_keeps_record_running(self):
        """Vorbedingung: Persistierter laufender Auftrag mit altem Besitzer
        und Token; C/D bleiben als Zombies unter P bestehen und forken in den
        Enumerations-Scans D/E, bevor ihr erster Stat als Zombie zurückkehrt.

        Aktion: ``job_view`` und Ersatzstart prüfen, dann E beenden.

        Erwartung: Solange E lebt, bleibt der Datensatz ``running`` und der
        Ersatzstart wird ohne Spawn abgewiesen; nach E's Ende wird als
        ``error``/``job.failed`` abgeglichen und ein neuer Start gelingt.
        """
        spawn, calls, spawned, _exit_marker = self.spawn_marker_exit_leader()
        parent = None
        c_pid = d_pid = e_pid = None
        c_pid_file = c_marker = d_pid_file = d_marker = e_pid_file = None
        try:
            job = vibe_chat.start_job(
                self.runtime, self.sid, "Hallo", popen=spawn
            )
            self.assertEqual("running", job["state"], job)
            self.assertEqual(1, len(calls))
            persisted = self.wait_persisted("running", "")
            old_generation = persisted.get("generation")
            tree = persisted.get("agent_tree")
            self.assertIsInstance(tree, dict, persisted)
            job_marker = tree.get("token")
            self.assertTrue(job_marker, "Persistierte Baumkenntnis hat keinen Marker")

            (
                parent,
                _p_ready,
                _spawn_marker,
                c_pid_file,
                c_marker,
                d_pid_file,
                d_marker,
                e_pid_file,
            ) = self.spawn_subreaper_chain(
                job_marker, spawn_on_marker=False, reap_children=False
            )
            self.assertIsNone(parent.poll(), "Der Elternprozess P lief nicht")
            deadline = time.time() + 5
            while time.time() < deadline and not c_pid_file.exists():
                time.sleep(0.01)
            self.assertTrue(c_pid_file.exists(), "P startete kein Kind C")
            c_pid = int(c_pid_file.read_text(encoding="utf-8"))
            self.assertTrue(self.pid_alive(c_pid), "Das Kind C lebte nicht")
            leader = spawned[0]

            with vibe_chat.JOBS_LOCK:
                old_job = vibe_chat.JOBS.get(self.sid)
                if isinstance(old_job, dict):
                    old_job["state"] = "cancelled"
            vibe_chat.JOBS.clear()
            job_file = self.job_file()
            record = json.loads(job_file.read_text(encoding="utf-8"))
            record["owner_pid"] = os.getpid()
            record["owner_instance"] = "old-instance"
            record["agent_pid"] = leader.pid
            record["agent_pgid"] = leader.pid
            job_file.write_text(
                json.dumps(record, ensure_ascii=False, indent=1) + "\n",
                encoding="utf-8",
            )
            leader.kill()
            leader.wait(timeout=5)

            wrapped, state = self.pause_proc_stat_on_enumeration(
                c_pid_file, c_marker, d_pid_file, d_marker, e_pid_file
            )
            with mock.patch.object(
                vibe_chat, "_proc_stat", side_effect=wrapped
            ):
                view = vibe_chat.job_view(self.runtime, self.sid)
            self.assertEqual(
                2, state["paused"],
                "Beide Enumerations-Stufen wurden nicht pausiert: " + repr(state),
            )
            self.assertTrue(
                e_pid_file.exists(),
                "D forkte E nicht im zweiten Zombie-Enumerations-Scan",
            )
            if d_pid_file.exists():
                d_pid = int(d_pid_file.read_text(encoding="utf-8"))
            e_pid = int(e_pid_file.read_text(encoding="utf-8"))
            self.assertTrue(self.pid_alive(e_pid), "Das Kind E lebte nicht")
            self.assertFalse(
                self.pid_dead_or_zombie(e_pid), "Das Kind E war bereits beendet"
            )
            self.assertIsNotNone(view)
            self.assertEqual("running", view["state"], view)
            retry_spawn = FakePopen(FakeProcess())
            with self.assertRaises(ValueError):
                vibe_chat.start_job(
                    self.runtime, self.sid, "Hallo", popen=retry_spawn
                )
            self.assertEqual(
                [], retry_spawn.calls,
                "Trotz lebendem E in der Zombie-Enumerations-Lücke wurde gestartet",
            )

            try:
                os.kill(e_pid, signal.SIGKILL)
            except OSError:
                pass
            self.wait_pid_dead_or_zombie(
                e_pid, "Das Kind E lebte nach SIGKILL noch"
            )
            reconciled = vibe_chat.job_view(self.runtime, self.sid)
            self.assertIsNotNone(reconciled)
            self.assertEqual("error", reconciled["state"], reconciled)
            self.assertEqual("job.failed", reconciled["code"], reconciled)
            new_spawn = FakePopen(FakeProcess())
            new_job = vibe_chat.start_job(
                self.runtime, self.sid, "Hallo", popen=new_spawn
            )
            self.assertEqual(
                1, len(new_spawn.calls), "Der neue Auftrag startete nicht einmal"
            )
            self.assertNotEqual(job["id"], new_job["id"])
            self.wait_state("done")
            new_data = self.wait_persisted("done", "")
            self.assertGreater(new_data["generation"], old_generation, new_data)
        finally:
            for pid in (e_pid, d_pid, c_pid):
                if pid is not None:
                    try:
                        os.kill(pid, signal.SIGKILL)
                    except OSError:
                        pass

    def assert_stop_zombie_enumeration_vanish(self, mode):
        """C/D werden in der Bestätigung als Zombies in der Liste gesehen."""
        script = (
            "import pathlib, sys, time\n"
            "pathlib.Path(sys.argv[1]).write_text('ready')\n"
            "while True:\n"
            "    time.sleep(1)\n"
        )
        spawn, calls, spawned = self.real_script_spawn(script)
        parent = None
        c_pid = d_pid = e_pid = None
        c_pid_file = c_marker = d_pid_file = d_marker = e_pid_file = None
        try:
            if mode == "cancel":
                job = vibe_chat.start_job(
                    self.runtime, self.sid, "Hallo", popen=spawn
                )
                expected_state, expected_code = "cancelled", "job.cancelled"
            else:
                job = vibe_chat.start_job(
                    self.runtime, self.sid, "Hallo",
                    popen=spawn, timeout=2.5,
                )
                expected_state, expected_code = "error", "job.timeout"
            self.assertEqual("running", job["state"], job)
            self.assertEqual(1, len(calls))
            persisted = self.wait_persisted("running", "")
            tree = persisted.get("agent_tree")
            self.assertIsInstance(tree, dict, persisted)
            job_marker = tree.get("token")
            self.assertTrue(job_marker, "Persistierte Baumkenntnis hat keinen Marker")

            (
                parent,
                _p_ready,
                spawn_marker,
                c_pid_file,
                c_marker,
                d_pid_file,
                d_marker,
                e_pid_file,
            ) = self.spawn_subreaper_chain(
                job_marker, spawn_on_marker=True, reap_children=False
            )
            self.assertIsNone(parent.poll(), "Der Elternprozess P lief nicht")

            wrapped, state = self.pause_proc_stat_on_enumeration(
                c_pid_file, c_marker, d_pid_file, d_marker, e_pid_file
            )
            real_tree_gone = vibe_chat._tree_gone

            def tree_gone_hook(proc, tracker):
                if not spawn_marker.exists():
                    spawn_marker.write_text("spawn", encoding="utf-8")
                    deadline = time.time() + 5
                    while (
                        time.time() < deadline
                        and not c_pid_file.exists()
                    ):
                        time.sleep(0.01)
                return real_tree_gone(proc, tracker)

            with (
                mock.patch.object(vibe_chat, "STOP_GRACE", 0.8),
                mock.patch.object(
                    vibe_chat, "_tree_gone", side_effect=tree_gone_hook
                ),
                mock.patch.object(
                    vibe_chat, "_proc_stat", side_effect=wrapped
                ),
            ):
                if mode == "cancel":
                    view = vibe_chat.cancel_job(self.sid)
                else:
                    view = self.wait_job("error", "job.timeout", timeout=15)
            self.assertEqual(
                2, state["paused"],
                "Beide Enumerations-Stufen wurden nicht pausiert: " + repr(state),
            )
            self.assertTrue(
                e_pid_file.exists(),
                "D forkte E nicht im zweiten Zombie-Enumerations-Scan",
            )
            if d_pid_file.exists():
                d_pid = int(d_pid_file.read_text(encoding="utf-8"))
            e_pid = int(e_pid_file.read_text(encoding="utf-8"))
            self.assertEqual(expected_state, view["state"], view)
            self.assertEqual(expected_code, view.get("code"), view)
            self.assertIsNone(
                parent.poll(), "Der nicht erfasste Elternprozess P wurde beendet"
            )
            self.wait_pid_dead_or_zombie(
                e_pid,
                "Das in der Zombie-Enumerations-Lücke geforkte Kind E lebte nach dem Stopp noch",
            )
        finally:
            for pid in (e_pid, d_pid, c_pid):
                if pid is not None:
                    try:
                        os.kill(pid, signal.SIGKILL)
                    except OSError:
                        pass

    @unittest.skipUnless(
        linux_pidfd_tree_available(),
        "Linux pidfd und lesbares /proc für Zombie-Enumerations-Lücke nötig",
    )
    def test_cancel_zombie_in_listdir_fork_stops_e(self):
        """Vorbedingung: Während der Abbruch-Bestätigung forken C und D zu
        Zombies und E, bevor ihr erster Stat als Zombie zurückkehrt.

        Aktion: ``cancel_job`` aufrufen.

        Erwartung: Der Auftrag endet ``cancelled``/``job.cancelled`` und E ist
        danach tot; P lebt weiter.
        """
        self.assert_stop_zombie_enumeration_vanish("cancel")

    @unittest.skipUnless(
        linux_pidfd_tree_available(),
        "Linux pidfd und lesbares /proc für Zombie-Enumerations-Lücke nötig",
    )
    def test_timeout_zombie_in_listdir_fork_stops_e(self):
        """Vorbedingung: Während der Timeout-Bestätigung forken C und D zu
        Zombies und E, bevor ihr erster Stat als Zombie zurückkehrt.

        Aktion: Das Zeitlimit abwarten.

        Erwartung: Der Auftrag endet ``error``/``job.timeout`` und E ist
        danach tot; P lebt weiter.
        """
        self.assert_stop_zombie_enumeration_vanish("timeout")

    @unittest.skipUnless(
        linux_pidfd_tree_available(),
        "Linux pidfd und lesbares /proc für Token im bwrap nötig",
    )
    def test_sandbox_clearenv_token_survives_leader_exit_reparenting(self):
        """Vorbedingung: Assistant-Sandbox aktiv mit Fake-bwrap, der die
        Umgebung leert und nur ``--setenv`` anwendet. Der Führer forkt nach der
        Persistierung per Marker ein Kind in neuer Sitzung und endet dann
        natürlich; das Kind wird dadurch umgehängt.

        Aktion: bwrap-argv und Sicht nach dem Führerende prüfen, dann das Kind
        beenden.

        Erwartung: ``VIBE_CHAT_JOB_TOKEN`` steht in ``--setenv``, das
        umgehängte Kind erbt ihn, bleibt nach dem Führerende blockierend
        ``running`` (kein ``done``/``job.exit``/``cancelled``) und ein
        Ersatzstart wird abgewiesen; nach dem Ende des Kindes ``done``.
        """
        fake_bwrap = Path(self.tmp.name) / "fake-bwrap-clearenv"
        fake_bwrap.write_text(
            "#!/usr/bin/env python3\n"
            "import os, sys\n"
            "args = sys.argv[1:]\n"
            "setenv = {}\n"
            "clearenv = False\n"
            "command = []\n"
            "index = 0\n"
            "while index < len(args):\n"
            "    item = args[index]\n"
            "    if item == '--':\n"
            "        command = args[index + 1:]\n"
            "        break\n"
            "    if item == '--setenv':\n"
            "        setenv[args[index + 1]] = args[index + 2]\n"
            "        index += 3\n"
            "    elif item == '--clearenv':\n"
            "        clearenv = True\n"
            "        index += 1\n"
            "    elif item in ('--tmpfs', '--proc', '--dev', '--dir', '--chdir'):\n"
            "        index += 2\n"
            "    elif item in ('--symlink', '--ro-bind', '--bind'):\n"
            "        index += 3\n"
            "    else:\n"
            "        index += 1\n"
            "if not command:\n"
            "    sys.exit(2)\n"
            "if clearenv:\n"
            "    os.environ.clear()\n"
            "os.environ.update(setenv)\n"
            "os.execvpe(command[0], command, os.environ)\n",
            encoding="utf-8",
        )
        fake_bwrap.chmod(0o755)
        spawn, calls, spawned, child_pid_file, marker = (
            self.spawn_delayed_fork_tree(
                leader_exits_after_fork=True,
                hold_stdout=False,
                bwrap_clear_env=True,
            )
        )
        child = None
        try:
            with mock.patch.dict(
                os.environ,
                {
                    "VIBE_ASSISTANT_SANDBOX": "on",
                    "VIBE_BWRAP": str(fake_bwrap),
                    "HOME": str(self.tmp.name),
                },
            ):
                job = vibe_chat.start_job(
                    self.runtime, self.sid, "Hallo", popen=spawn
                )
                self.assertEqual("running", job["state"], job)
                self.assertEqual(1, len(calls))
                argv = calls[0]
                setenv = {}
                index = 0
                while index < len(argv):
                    if argv[index] == "--setenv" and index + 2 < len(argv):
                        setenv[argv[index + 1]] = argv[index + 2]
                        index += 3
                    else:
                        index += 1
                self.assertIn(
                    "VIBE_CHAT_JOB_TOKEN",
                    setenv,
                    "bwrap-argv enthält kein VIBE_CHAT_JOB_TOKEN: " + repr(argv),
                )
                self.assertTrue(
                    setenv["VIBE_CHAT_JOB_TOKEN"],
                    "VIBE_CHAT_JOB_TOKEN in bwrap --setenv ist leer",
                )
                marker.write_text("go", encoding="utf-8")
                deadline = time.time() + 5
                while time.time() < deadline and not child_pid_file.exists():
                    time.sleep(0.01)
                self.assertTrue(
                    child_pid_file.exists(),
                    "Der Marker-Fork meldete kein Kind mit PID",
                )
                child = int(child_pid_file.read_text(encoding="utf-8"))
                leader = spawned[0]
                leader.wait(timeout=5)
                self.assertEqual(0, leader.returncode)
                self.assertTrue(self.pid_alive(child), "Das Kind lebte nicht")

                time.sleep(0.2)
                view = vibe_chat.job_view(self.runtime, self.sid)
                self.assertIsNotNone(view)
                self.assertEqual("running", view["state"], view)
                self.assertNotIn(
                    view.get("code"),
                    ("job.exit", "job.cancelled", "job.timeout"),
                    view,
                )
                retry_spawn = FakePopen(FakeProcess())
                with self.assertRaises(ValueError):
                    vibe_chat.start_job(
                        self.runtime, self.sid, "Hallo", popen=retry_spawn
                    )
                self.assertEqual(
                    [], retry_spawn.calls,
                    "Trotz lebendem umgehängtem Kind wurde gestartet",
                )

                try:
                    os.kill(child, signal.SIGKILL)
                except OSError:
                    pass
                self.wait_pid_dead(child, "Das Kind lebte nach SIGKILL noch")
                final = self.wait_job_condition(
                    lambda snapshot: snapshot["state"] != "running", timeout=5
                )
                self.assertEqual("done", final["state"], final)
                self.assertEqual("", final.get("code"), final)
        finally:
            if child is not None:
                try:
                    os.kill(child, signal.SIGKILL)
                except OSError:
                    pass

    @unittest.skipUnless(
        os.name == "posix" and Path("/proc").is_dir(),
        "Nicht-POSIX-Simulation mit realem Prozess braucht POSIX mit /proc",
    )
    def test_real_pid_on_non_posix_fails_closed_without_signalling(self):
        """Vorbedingung: Ein realer Prozess und ein fremder Prozess laufen;
        ``vibe_chat.os.name`` wird für Start und Abbruch auf einen
        Nicht-POSIX-Wert gesetzt.

        Aktion: Auftrag starten, ``cancel_job`` aufrufen und Ersatzstart
        versuchen.

        Erwartung: Weder Führer noch fremder Prozess werden signalisiert; der
        Auftrag bleibt blockierend ``running``/``job.stop_failed`` und der
        Ersatzstart wird ohne Spawn abgewiesen; der reale Prozess wird im
        ``finally`` aufgeräumt.
        """
        script = (
            "import pathlib, sys, time\n"
            "pathlib.Path(sys.argv[1]).write_text('ready')\n"
            "while True:\n"
            "    time.sleep(1)\n"
        )
        spawn, calls, spawned = self.real_script_spawn(script)
        outsider = self.spawn_outsider()
        proc = None
        try:
            with (
                mock.patch.object(vibe_chat.os, "name", "nt"),
                mock.patch.object(vibe_chat, "STOP_GRACE", 0.1),
            ):
                job = vibe_chat.start_job(
                    self.runtime, self.sid, "Hallo", popen=spawn
                )
                self.assertEqual("running", job["state"], job)
                self.assertEqual(1, len(calls))
                proc = spawned[0]
                view = vibe_chat.cancel_job(self.sid)
            self.assertIsNone(
                proc.poll(), "Der reale Führer wurde unter Nicht-POSIX signalisiert"
            )
            self.assertIsNone(
                outsider.poll(), "Der fremde Prozess wurde unter Nicht-POSIX signalisiert"
            )
            self.assertEqual("running", view["state"], view)
            self.assertEqual("job.stop_failed", view.get("code"), view)
            retry_spawn = FakePopen(FakeProcess())
            with self.assertRaises(ValueError):
                vibe_chat.start_job(
                    self.runtime, self.sid, "Hallo", popen=retry_spawn
                )
            self.assertEqual(
                [], retry_spawn.calls,
                "Trotz Nicht-POSIX-Führer mit realer PID wurde gestartet",
            )
        finally:
            if proc is not None and proc.poll() is None:
                proc.kill()
                proc.wait(timeout=5)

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
                ):
                    self.assertIn(field, data, "Feld fehlt in der Auftragsdatei: " + field)
                self.assertNotIn("proc", data, "Das Prozessobjekt wurde persistiert")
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
        """Vorbedingung: Ein blockierender Auftrag läuft.

        Aktion: Die Auftragsdatei lesen und mit geleerter Map ``job_view``
        abfragen.

        Erwartung: Schon der laufende Zustand steht samt Kennung, Chat-ID,
        Timeout und Startzeit in der Datei; ohne lokale Map ist derselbe
        Auftrag sichtbar.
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
        try:
            other = vibe_chat.job_view(self.runtime, self.sid)
        finally:
            vibe_chat.JOBS.update(saved)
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

    def test_start_job_rejects_a_persisted_running_job_without_local_entry(self):
        """Vorbedingung: Leere lokale ``JOBS``; die Auftragsdatei meldet einen
        laufenden Altbestand ohne Besitzerangabe (``owner_pid`` fehlt).

        Aktion: ``job_view`` abfragen und ``start_job`` mit einem Ersatz-Spawn
        aufrufen.

        Erwartung: Der Altbestand bleibt als ``running`` sichtbar; ``start_job``
        endet mit ``ValueError`` und kein Spawn. Ohne Besitzerinfo ist der
        Besitzer unbekannt und der Laufzustand bleibt sicher blockierend.
        """
        self.write_job_file(
            job_id="cj_fremd",
            state="running",
            code="",
            params={},
            message="",
            started=time.time(),
            ended=0,
        )
        view = vibe_chat.job_view(self.runtime, self.sid)
        self.assertIsNotNone(view)
        self.assertEqual("running", view["state"], view)
        spawn = FakePopen(FakeProcess())

        with self.assertRaises(ValueError):
            vibe_chat.start_job(
                self.runtime, self.sid, "Hallo", popen=spawn
            )

        self.assertEqual([], spawn.calls, "Trotz laufendem Fremdauftrag wurde gestartet")
        data = json.loads(self.job_file().read_text(encoding="utf-8"))
        self.assertEqual("running", data["state"], data)

    def test_orphaned_running_job_with_dead_owner_is_recovered(self):
        """Vorbedingung: Ein persistierter laufender Auftrag (Generation 3)
        gehört einem nachweislich beendeten Prozess; die lokale ``JOBS``-Map
        ist leer.

        Aktion: ``job_view`` abfragen, dann einen neuen Auftrag starten.

        Erwartung: Der verwaiste Laufzustand wird als terminaler Fehler mit
        lokalem Code ``job.failed`` samt nichtleerer Meldung und Parametern
        abgeglichen und persistiert. ``start_job`` startet genau einen Prozess
        mit höherer Generation als der alte Auftrag.
        """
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
        anderen Instanz oder einem nachweislich beendeten Besitzer; sein
        Agentenkind lebt aber noch (``agent_pid``). Die lokale Map ist leer.

        Aktion: ``job_view`` und ``start_job`` abfragen, dann das Kind beenden
        und erneut ``job_view`` sowie ``start_job`` abfragen.

        Erwartung: Solange das Kind lebt, bleibt der Auftrag ``running`` und
        blockiert einen Ersatzstart ohne Spawn. Nach dem Ende des Kindes wird
        er als ``error``/``job.failed`` abgeglichen; ein neuer Start gelingt
        mit höherer Generation.
        """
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
        Besitzerinstanz nennt einen Prozessgruppenführer (``agent_pid``) und
        dessen Gruppe (``agent_pgid``); der Führer ist beendet (Zombie), sein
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

    @unittest.skipUnless(
        os.name == "posix" and Path("/proc").is_dir(),
        "Prozessbaum-Identität braucht POSIX mit /proc",
    )
    def test_orphan_agent_tree_with_live_new_session_descendant_blocks_until_gone(self):
        """Vorbedingung: Ein persistierter laufender Auftrag hat einen toten
        Besitzer, toten Führer und tote Führergruppe; ein Nachfahre in einer
        neuen Sitzung lebt aber und steht mit PID+Startzeit in ``agent_tree``.

        Aktion: ``job_view`` und ``start_job`` prüfen, dann den Nachfahren
        beenden und erneut prüfen.

        Erwartung: Solange der Baum-Nachfahre lebt, bleibt der Auftrag
        ``running`` und der Ersatzstart wird ohne Spawn abgewiesen. Danach wird
        er als ``error``/``job.failed`` abgeglichen und ein neuer Start gelingt.
        """
        vibe_chat.JOBS.clear()
        self.job_file().unlink(missing_ok=True)
        spawn, _calls, spawned, _ready, meta = self.spawn_new_session_tree(
            child_ignores=True, grandchild_ignores=True
        )
        leader = spawn(
            ["dummy"],
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            errors="replace",
            start_new_session=True,
        )
        data = json.loads(meta.read_text(encoding="utf-8"))
        child, grandchild = data["child"], data["grandchild"]
        leader.kill()
        leader.wait(timeout=5)
        self.assertTrue(self.pid_alive(child), "Das Kind lebte nicht")
        self.assertTrue(self.pid_alive(grandchild), "Das Enkelkind lebte nicht")
        closed = subprocess.Popen([sys.executable, "-c", "pass"])
        closed.wait(timeout=10)
        old_generation = 9
        self.write_job_file(
            job_id="cj_baum",
            state="running",
            code="",
            params={},
            message="",
            started=time.time(),
            ended=0,
            generation=old_generation,
            owner_pid=closed.pid,
            agent_pid=leader.pid,
            agent_pgid=leader.pid,
            agent_tree={
                "reliable": True,
                "root_pid": leader.pid,
                "root_group": leader.pid,
                "pids": [
                    [child, self.proc_starttime(child)],
                    [grandchild, self.proc_starttime(grandchild)],
                ],
            },
        )

        view = vibe_chat.job_view(self.runtime, self.sid)
        self.assertIsNotNone(view)
        self.assertEqual("running", view["state"], view)
        self.assertEqual("cj_baum", view["id"], view)
        retry_spawn = FakePopen(FakeProcess())
        with self.assertRaises(ValueError):
            vibe_chat.start_job(
                self.runtime, self.sid, "Hallo", popen=retry_spawn
            )
        self.assertEqual(
            [], retry_spawn.calls, "Trotz lebendem Baum-Nachfahren wurde gestartet"
        )

        for pid in (grandchild, child):
            try:
                os.kill(pid, signal.SIGKILL)
            except OSError:
                pass
        self.wait_pid_dead(child, "Das Kind lebte nach dem SIGKILL noch")
        self.wait_pid_dead(grandchild, "Das Enkelkind lebte nach dem SIGKILL noch")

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
        self.assertNotEqual("cj_baum", job["id"])
        self.wait_state("done")
        new_data = self.wait_persisted("done", "")
        self.assertGreater(new_data["generation"], old_generation, new_data)

    def test_orphan_unreliable_agent_tree_stays_blocking(self):
        """Vorbedingung: Ein persistierter laufender Auftrag hat einen toten
        Besitzer und tote Agentenfelder, aber ``agent_tree.reliable`` ist
        ``false`` (keine vollständige Baumkenntnis).

        Aktion: ``job_view`` und ``start_job`` prüfen.

        Erwartung: Auch ohne bekannte lebende Baum-PIDs bleibt der Auftrag
        ``running`` und blockiert einen Ersatzstart ohne Spawn; es gibt keinen
        terminalen Abgleich.
        """
        vibe_chat.JOBS.clear()
        self.job_file().unlink(missing_ok=True)
        closed = subprocess.Popen([sys.executable, "-c", "pass"])
        closed.wait(timeout=10)
        self.write_job_file(
            job_id="cj_unsicher",
            state="running",
            code="",
            params={},
            message="",
            started=time.time(),
            ended=0,
            generation=5,
            owner_pid=closed.pid,
            agent_pid=closed.pid,
            agent_pgid=closed.pid,
            agent_tree={
                "reliable": False,
                "root_pid": closed.pid,
                "root_group": closed.pid,
                "pids": [],
            },
        )

        view = vibe_chat.job_view(self.runtime, self.sid)
        self.assertIsNotNone(view)
        self.assertEqual("running", view["state"], view)
        self.assertEqual("cj_unsicher", view["id"], view)
        spawn = FakePopen(FakeProcess())
        with self.assertRaises(ValueError):
            vibe_chat.start_job(
                self.runtime, self.sid, "Hallo", popen=spawn
            )
        self.assertEqual(
            [], spawn.calls, "Trotz unsicherer Baumkenntnis wurde gestartet"
        )
        data = json.loads(self.job_file().read_text(encoding="utf-8"))
        self.assertEqual("running", data.get("state"), data)
        self.assertEqual("cj_unsicher", data.get("id"), data)

    def test_exec_restart_with_same_pid_and_dead_agent_is_recovered(self):
        """Vorbedingung: Ein persistierter laufender Auftrag trägt dieselbe
        (noch lebende) PID wie der Testprozess, aber eine alte
        ``owner_instance``; sein Agent ist nicht mehr am Leben. Die lokale Map
        ist leer.

        Aktion: ``job_view`` abfragen und einen neuen Auftrag starten.

        Erwartung: Der Laufzustand wird als ``error``/``job.failed``
        abgeglichen und persistiert; ``start_job`` startet einen neuen Auftrag
        mit höherer Generation.
        """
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
        beendet ist, aber vom Test nicht geerntet wurde (Zombie).

        Aktion: Den Zombie-Zustand prüfen, ``job_view`` abfragen und einen
        neuen Auftrag starten.

        Erwartung: Der ungeerntete tote Kindprozess gilt als tot, wird
        geerntet und der Auftrag als ``error``/``job.failed`` abgeglichen; ein
        neuer Start gelingt mit höherer Generation.
        """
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

    def test_same_owner_instance_running_job_is_not_reconciled(self):
        """Vorbedingung: Ein persistierter laufender Auftrag stammt aus
        derselben Prozessinstanz (``owner_instance``) wie der aktuelle Prozess;
        ``agent_pid`` ist 0. Die lokale Map ist leer.

        Aktion: ``job_view`` und ``start_job`` abfragen.

        Erwartung: Der Auftrag bleibt ``running`` und blockiert einen
        Ersatzstart ohne Spawn.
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
        self.assertEqual("running", view["state"], view)
        spawn = FakePopen(FakeProcess())
        with self.assertRaises(ValueError):
            vibe_chat.start_job(
                self.runtime, self.sid, "Hallo", popen=spawn
            )
        self.assertEqual(
            [], spawn.calls, "Trotz laufendem Auftrag dieser Instanz wurde gestartet"
        )
        data = json.loads(self.job_file().read_text(encoding="utf-8"))
        self.assertEqual("running", data["state"], data)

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
        linux_pidfd_tree_available(),
        "Linux pidfd und lesbares /proc für Prozessbaum-Stopp nötig",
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
        linux_pidfd_tree_available(),
        "Linux pidfd und lesbares /proc für Prozessbaum-Stopp nötig",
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
        with self.fail_job_file_writes():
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

    @unittest.skipUnless(
        linux_pidfd_tree_available(),
        "Linux pidfd und lesbares /proc für Prozessbaum-Stopp nötig",
    )
    def test_initial_persist_failure_waits_for_surviving_grandchild_group(self):
        """Vorbedingung: Der erste Schreibvorgang der ``running``-Datei
        scheitert nach dem Spawn eines echten Gruppenführers, der ein
        SIGTERM-trotzendes Enkelkind in derselben Prozessgruppe gestartet hat.
        Der Führer beendet sich auf SIGTERM, das Enkelkind bleibt.

        Aktion: ``start_job`` aufrufen, danach das Enkelkind und die Gruppe
        prüfen, ``JOBS`` leeren und erneut starten.

        Erwartung: Der Startfehler kehrt erst zurück, nachdem die ganze
        Gruppe per SIGKILL beendet und bestätigt ist; das Enkelkind lebt nicht
        mehr, ``error``/``job.failed`` wird geliefert und der Wiederholungsstart
        gelingt und endet mit ``done``.
        """
        spawn, calls, spawned, _ready, child_pid_file = (
            self.spawn_session_with_grandchild()
        )
        with mock.patch.object(vibe_chat, "STOP_GRACE", 0.2), self.fail_job_file_writes():
            job = vibe_chat.start_job(self.runtime, self.sid, "Hallo", popen=spawn)

        self.assertEqual(1, len(calls), "Der Start erreichte den Spawn nicht")
        leader = spawned[0]
        self.assertIsNotNone(
            leader.poll(),
            "Der Führer lief nach dem Startfehler noch",
        )
        grandchild = int(child_pid_file.read_text(encoding="utf-8"))
        self.assertFalse(
            self.pid_alive(grandchild),
            "Das Enkelkind lebte nach dem Startfehler noch",
        )
        self.assertFalse(
            self.group_alive(leader.pid),
            "Die Prozessgruppe lebte nach dem Startfehler noch",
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
        with self.fail_job_file_writes():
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

    @unittest.skipUnless(
        linux_pidfd_tree_available(),
        "Linux pidfd und lesbares /proc für Prozessbaum-Stopp nötig",
    )
    def test_stop_kills_only_the_childs_process_group(self):
        """Vorbedingung: Ein Kindprozess und ein fremder Prozess laufen, jeder
        in einer eigenen Sitzung und damit eigenen Prozessgruppe.

        Aktion: ``_stop`` auf den Kindprozess anwenden.

        Erwartung: Das Kind endet, der fremde Prozess läuft weiter. Der Abbruch
        trifft also gezielt die Gruppe des Kindes (GH-278-Review, Minor 3).
        """
        outsider = subprocess.Popen(
            [sys.executable, "-c", "import time; time.sleep(30)"],
            start_new_session=True,
        )
        child = subprocess.Popen(
            [sys.executable, "-c", "import time; time.sleep(30)"],
            start_new_session=True,
        )
        try:
            vibe_chat._stop(child)
            child.wait(timeout=10)
            self.assertIsNotNone(child.returncode, "Der Kindprozess läuft noch")
            self.assertIsNone(
                outsider.poll(), "Der fremde Prozess wurde mitbeendet")
        finally:
            for proc in (child, outsider):
                if proc.poll() is None:
                    proc.kill()
                    proc.wait(timeout=10)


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

        Besitzer und Agent verweisen auf den lebenden Testprozess, damit
        ``_reconcile_orphan`` den Auftrag nicht zu ``error`` macht.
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
        Auftrag einer zweiten Dashboard-Instanz umgeschrieben.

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
