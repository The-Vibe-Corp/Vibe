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

import json
import os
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
        if self.gate is not None:
            self.gate.wait(10)
            raise StopIteration
        if not self.lines:
            raise StopIteration
        return self.lines.pop(0)


class FakeProcess:
    """Minimaler Popen-Ersatz ohne echten Prozess und ohne Signalwirkung.

    Ohne ``pid`` fällt ``_stop`` auf ``terminate`` zurück; so kann der Test
    Abbruch und Zeitüberschreitung prüfen, ohne die eigene Prozessgruppe zu
    treffen.
    """

    def __init__(self, lines=(), code=0, block=False):
        self.returncode = code
        self.gate = threading.Event() if block else None
        self.wait_gate = threading.Event()
        self.terminated = threading.Event()
        self.stdout = FakeStream(lines, self.gate)

    def wait(self):
        if self.gate is not None:
            self.wait_gate.wait(10)
        return self.returncode

    def terminate(self):
        self.terminated.set()
        if self.gate is not None:
            self.gate.set()

    def kill(self):
        self.terminate()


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

    def wait_state(self, state, timeout=5):
        deadline = time.time() + timeout
        while time.time() < deadline:
            view = vibe_chat.job_view(self.sid)
            if view is not None and view["state"] == state:
                return view
            time.sleep(0.01)
        self.fail(
            "Zustand "
            + state
            + " nicht erreicht: "
            + repr(vibe_chat.job_view(self.sid))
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
        self.assertEqual("running", vibe_chat.job_view(self.sid)["state"])

        view = vibe_chat.cancel_job(self.sid)

        self.assertEqual("cancelled", view["state"])
        self.assertEqual("job.cancelled", view["code"])
        self.assertIsInstance(view["params"], dict)
        self.assertTrue(proc.terminated.is_set(), "Der Prozess wurde nicht beendet")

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

    @unittest.skipUnless(os.name == "posix", "Prozessgruppen gibt es nur unter POSIX")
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
        "VIBE_CONTAINER", "XDG_CONFIG_HOME",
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
        fake = cls.fakebin / "opencode"
        fake.write_text(FAKE_CHAT_OPENCODE, encoding="utf-8")
        fake.chmod(0o755)
        cls.port = free_port()
        env = chat_env(cls.root, cls.home, cls.port)
        env["PATH"] = str(cls.fakebin) + os.pathsep + env.get("PATH", "")
        env["VIBE_TEST_CHAT_HOLD"] = str(cls.hold)
        env["VIBE_ASSISTANT_SANDBOX"] = "off"
        cls.proc = subprocess.Popen(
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
                    with socket.create_connection(("127.0.0.1", cls.port), timeout=0.5):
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
        cls.base = f"http://127.0.0.1:{cls.port}"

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
        cls.tmp.cleanup()

    def setUp(self):
        folder = self.log_dir / "chat"
        if folder.exists():
            for path in folder.iterdir():
                path.unlink()
        self.hold.unlink(missing_ok=True)
        self.roles({})

    def roles(self, rollen):
        (self.state / "profiles.json").write_text(
            json.dumps({"rollen": rollen}, ensure_ascii=False), encoding="utf-8")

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


if __name__ == "__main__":
    unittest.main()
