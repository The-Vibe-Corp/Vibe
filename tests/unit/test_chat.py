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
import json
import os
import re
import signal
import stat
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

REPO = Path(__file__).resolve().parents[2]
SRC = REPO / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from tests.unit import env_support  # noqa: E402
from tests.unit.chat_support import (  # noqa: E402
    DASHBOARD_SUBREAPER_PROBE,
    REASONING_SENTINEL,
    BlockingUnconfirmableProcess,
    BrokenProcess,
    ChatApiFixture,
    ChatJobFixture,
    ControlledLeader,
    DescriptorStream,
    FakePopen,
    FakeProcess,
    InfiniteLineStream,
    UnconfirmableProcess,
    text_event_line_of_length,
)
from tests.unit.fixture_support import cleanup_temporary, modes_supported  # noqa: E402

from vibe import vibe_agents, vibe_chat, vibe_storage  # noqa: E402


class ChatSessionStoreTest(unittest.TestCase):
    """Sitzungsspeicher unter ``<runtime>/chat`` (eine JSON-Datei je Chat)."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.runtime = Path(self.tmp.name) / "_logs"
        self.modes = modes_supported(self.tmp.name)

    def tearDown(self):
        cleanup_temporary(self.tmp)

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
        """Alle sind eindeutig und folgen ``^c[0-9a-f]{12}$``; nur so kann aus einer Eingabe kein Pfad
        entstehen."""
        ids = {vibe_chat.session_id() for _ in range(20)}

        self.assertEqual(20, len(ids), "Die Kennungen sind nicht eindeutig")
        for sid in ids:
            with self.subTest(sid=sid):
                self.assertRegex(sid, r"^c[0-9a-f]{12}$")

    def test_new_session_writes_one_private_json_file(self):
        """Genau ``<runtime>/chat/<id>.json`` entsteht, mit den vertraglichen Feldern, leerer
        Nachrichtenliste und ohne opencode-Session. Auf Dateisystemen mit Rechten ist die Datei 0600."""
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
        """Neueste zuerst; jede Zusammenfassung trägt genau ``id, title, created, updated, message_count``."""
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
        """Der Titel ist die erste Nachricht mit zusammengefassten Leerzeichen, höchstens 60 Zeichen;
        spätere Nachrichten ändern ihn nicht."""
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
        """Die Nachricht hat Kennung ``m…``, Rolle und den gesendeten Text unverändert; ``updated`` der
        Sitzung entspricht ihrem Zeitstempel."""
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
        """Jeweils ``ValueError``; die gültige Sitzung bleibt unverändert."""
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
        """Die fünf neuesten Dateien bleiben, die zwei ältesten sind gelöscht und nicht mehr ladbar."""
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
        """Die Auftragsdateien der beiden ältesten, gelöschten Sitzungen sind ebenfalls entfernt; die der
        neuesten fünf bleiben lesbar."""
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
        """Die Sitzung bleibt vollständig lesbar; ein Auftrag fehlt ohne Ausnahme (``None``)."""
        sid = "c0000000000aa"
        self.write_session(sid, title="Alte Sitzung")

        record = vibe_chat.load_session(self.runtime, sid)
        self.assertEqual(sid, record["id"])
        self.assertEqual("Alte Sitzung", record["title"])
        self.assertIsNone(vibe_chat.job_view(self.runtime, sid))

    def test_new_session_prunes_older_sessions(self):
        """Danach liegen genau fünf Dateien vor, die neue Sitzung ist dabei, die älteste ist gelöscht."""
        old = ["c%012x" % index for index in range(1, 7)]
        for index, sid in enumerate(old):
            self.write_session(sid, mtime=1000 + index)

        record = vibe_chat.new_session(self.runtime)

        files = sorted(path.stem for path in self.folder().glob("*.json"))
        self.assertEqual(5, len(files))
        self.assertIn(record["id"], files)
        self.assertNotIn(old[0], files)

    def test_set_opencode_session_is_persisted(self):
        """Der Wert steht in der Datei; eine unbekannte Sitzung wird mit ``ValueError`` abgelehnt."""
        record = vibe_chat.new_session(self.runtime)

        vibe_chat.set_opencode_session(self.runtime, record["id"], "ses_abc")

        self.assertEqual(
            "ses_abc",
            vibe_chat.load_session(self.runtime, record["id"])["opencode_session"],
        )
        with self.assertRaises(ValueError):
            vibe_chat.set_opencode_session(self.runtime, "c000000000000", "ses_x")

    def test_load_session_accepts_only_valid_ids(self):
        """Die gültige liefert den Satz, alle ungültigen ``None`` statt eines Pfadzugriffs."""
        record = vibe_chat.new_session(self.runtime)

        self.assertIsNotNone(vibe_chat.load_session(self.runtime, record["id"]))
        for bad in ("", "c123", "../" + record["id"], record["id"] + "/x", None, 5):
            with self.subTest(bad=bad):
                self.assertIsNone(vibe_chat.load_session(self.runtime, bad))

    def test_public_session_returns_plain_data(self):
        """Die öffentliche Sicht enthält dieselben vertraglichen Werte (interne Felder sind derzeit nicht
        vorhanden, Gleichheit ist erlaubt)."""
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
        """Ein Textteil mit dem Inhalt und ein Sitzungsteil mit der Kennung."""
        parts = self.parts(
            {"type": "text", "part": {"text": "Hallo Welt"}, "sessionID": "ses_1"}
        )

        self.assertIn(("text", "Hallo Welt"), parts)
        self.assertIn(("session", "ses_1"), parts)

    def test_reasoning_event_is_returned_separately(self):
        """Ein ``reasoning``-Teil; kein ``text``-Teil, damit der Auftrag das Denken verwerfen kann."""
        parts = self.parts(
            {"type": "reasoning", "part": {"text": "Ich denke nach"}, "sessionID": "ses_1"}
        )

        self.assertIn(("reasoning", "Ich denke nach"), parts)
        self.assertNotIn("text", [kind for kind, _text in parts])

    def test_tool_use_event_yields_a_tool_part(self):
        """Genau ein ``tool``-Teil, der den Werkzeugnamen nennt; der Text ist keine Modellausgabe und wird
        nicht als Nachricht gespeichert."""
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
        """Ein ``error``-Teil mit der Meldung aus ``error.data``."""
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
        """Nur der Sitzungsteil; die Kennung geht nicht verloren."""
        parts = self.parts({"type": "step_start", "sessionID": "ses_9"})

        self.assertEqual([("session", "ses_9")], parts)

    def test_legacy_message_end_splits_text_and_thinking(self):
        """Text als ``text``, Denken als ``reasoning`` (niemals als sichtbarer Text)."""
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
        """Jeweils eine leere Liste statt einer Ausnahme."""
        for line in ("", "   ", "kein json", "[]", '{"type":"text"}', None):
            with self.subTest(line=line):
                self.assertEqual([], vibe_chat.event_parts(line))


class ChatJobTest(ChatJobFixture):
    """Auftragslebenszyklus mit einem Ersatz für ``subprocess.Popen``."""

    def test_text_is_persisted_reasoning_is_not_and_session_is_captured(self):
        """Zustand ``done``; nur Textteile werden gespeichert, Reasoning verworfen, die opencode-Session
        übernommen; der Prompt endet mit dem unveränderten Nutzertext ohne ``--session``."""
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
        """Das letzte argv-Element enthält einen nichtleeren Fähigkeitshinweis und danach genau den
        unveränderten Nutzertext am Ende. Der Hinweis wird nicht als eigenes argv-Element übergeben."""
        user_text = "Wie erreiche ich die Agenten?"
        _job, _proc, spawn = self.start(prompt=user_text)
        self.wait_state("done")

        prompt = spawn.calls[0]["argv"][-1]
        self.assertTrue(prompt.rstrip().endswith(user_text), prompt)
        self.assertNotEqual(user_text, prompt, "Der Prompt enthält keinen Hinweis")
        hint = prompt[: prompt.rfind(user_text)]
        self.assertTrue(hint.strip(), "Der Fähigkeitshinweis ist leer")

    def test_prompt_hint_explains_interactive_questions(self):
        """Hinweis nennt ``vibe ask`` mit ``--option``/``--wait``/``--runtime`` samt Laufzeitpfad,
        Fragekarte, Exit-Code 3 und autonomen Ausschluss."""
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
        """Hinweis listet die Dashboard-Routen als Markdown-Links ``[Label](#/route)`` (Start, Projekt,
        Agenten, Teams, Modelle, Aktivität, Auswertungen, Einstellungen)."""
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
        """Der Befehl enthält ``--session`` mit genau dieser Kennung."""
        vibe_chat.set_opencode_session(self.runtime, self.sid, "ses_vorher")

        _job, _proc, spawn = self.start(lines=[], code=0)

        self.wait_state("done")
        argv = spawn.calls[0]["argv"]
        self.assertIn("--session", argv)
        self.assertEqual("ses_vorher", argv[argv.index("--session") + 1])

    def test_follow_up_prompt_carries_the_hint_too(self):
        """Der Hinweis wird erneut übergeben, zusammen mit dem unveränderten Folgetext am Ende des Prompts."""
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
        """Der an den Prozess gegebene Hinweis steht nicht in der Sitzungsdatei; dort liegt genau die
        unveränderte Nutzernachricht."""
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
        """``ValueError``; kein zweiter Prozess wird gestartet."""
        _job, _proc, spawn = self.start(block=True)

        with self.assertRaises(ValueError):
            vibe_chat.start_job(
                self.runtime, self.sid, "nochmal", popen=FakePopen(FakeProcess())
            )

        self.assertEqual(1, len(spawn.calls))
        vibe_chat.cancel_job(self.sid)

    def test_nonzero_exit_marks_the_job_as_error(self):
        """Zustand ``error`` mit einer nichtleeren Meldung."""
        _job, _proc, _spawn = self.start(lines=[], code=2)

        view = self.wait_state("error")
        self.assertTrue(view["message"], "Der Fehlerzustand hat keine Meldung")
        self.assertEqual("job.exit", view["code"])
        self.assertIsInstance(view["params"], dict)
        self.assertIn("2", json.dumps(view["params"]),
                      "Der Exit-Code fehlt in den Parametern")

    def test_cancel_stops_a_running_job(self):
        """Die Sicht meldet ``cancelled`` und der Prozess wurde beendet (``terminate``)."""
        _job, proc, _spawn = self.start(block=True)
        self.assertEqual("running", vibe_chat.job_view(self.runtime, self.sid)["state"])

        view = vibe_chat.cancel_job(self.sid)

        self.assertEqual("cancelled", view["state"])
        self.assertEqual("job.cancelled", view["code"])
        self.assertIsInstance(view["params"], dict)
        self.assertTrue(proc.terminated.is_set(), "Der Prozess wurde nicht beendet")

    def test_can_cancel_is_true_only_for_a_locally_running_job(self):
        """Nur der lokal gehaltene laufende Auftrag ist abbrechbar (``true``); nach dem Abbruch ist
        ``can_cancel`` ``false``."""
        self.reset_job_files()
        job, _proc, _spawn = self.start(block=True)
        view = self.wait_state("running")

        self.assertIs(True, job.get("can_cancel"), job)
        self.assertIs(True, view.get("can_cancel"), view)
        vibe_chat.cancel_job(self.sid)
        cancelled = self.wait_state("cancelled")
        self.assertIs(False, cancelled.get("can_cancel"), cancelled)

    def test_persisted_running_or_terminal_job_without_local_entry_is_not_cancellable(self):
        """Der persistierte laufende Auftrag bleibt wegen des lebenden Agenten ``running``, ist aber nicht
        abbrechbar (``can_cancel=false``); ein terminaler Auftrag ist ebenfalls nicht abbrechbar."""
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
        """Auftrag bleibt blockierend ``running``/``job.stop_failed`` (Grund ``cancel``), persistiert kein
        ``job.cancelled``; Ersatzstart wird ohne Spawn abgewiesen."""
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
        """Zustand ``error`` und der Prozess wurde beendet; kein Auftrag bleibt hängen."""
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
        """Auftrag bleibt blockierend ``running``/``job.stop_failed`` (Grund ``timeout``), setzt kein
        ``job.timeout``; Ersatzstart wird ohne Spawn abgewiesen."""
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
        """Erst intern ``stop_failed``/``timeout`` (öffentlich ``running``); nach Führerende schließt
        derselbe Thread als ``error``/``job.timeout`` ohne neues Signal ab."""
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
        """Erst intern ``stop_failed``/``cancel`` (öffentlich ``running``); nach Führerende wird der
        Auftrag ``cancelled``/``job.cancelled``."""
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
        """Abbruch übernimmt den inaktiven ``stop_failed``-Timeout-Stopp, persistiert ``cancel`` vor dem
        Signal und endet nach Führerende ``cancelled``/``job.cancelled``."""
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
            # T13: Der erfolgreiche Retry trägt keinen alten stop_failed-Zustand
            # mehr; lokal und persistiert ist er eindeutig ``stopping``.
            self.assertEqual("running", persisted.get("state"), persisted)
            self.assertEqual("cancel", persisted.get("stop_reason"), persisted)
            self.assertEqual("", persisted.get("code"), persisted)
            self.assertEqual("", persisted.get("message"), persisted)
            self.assertEqual({}, persisted.get("params"), persisted)
            persisted_public = vibe_chat._public(
                vibe_chat._migrate_job_record(persisted, self.sid)
            )
            self.assertEqual("stopping", persisted_public.get("status"), persisted_public)
            self.assertEqual("running", persisted_public["state"], persisted_public)
            self.assertEqual("", stopping.get("code"), stopping)
            self.assertEqual("", stopping.get("message"), stopping)
            self.assertEqual({}, stopping.get("params"), stopping)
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
        """Die Benachrichtigung des alten Versuchs weckt den neuen Cancel-Lauf nicht; ``cancel_job`` kehrt
        erst mit dem Ergebnis des neuen Versuchs als ``cancelled``/``job.cancelled`` zurück."""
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
        """Fehlgeschlagener Cancel-Retry stellt ``stop_reason="timeout"`` wieder her; späteres Führerende
        schließt gemäß früherem Grund als ``error``/``job.timeout`` ab (T17)."""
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
        """Kein Signal; blockierend ``stop_failed`` mit leerem lokalem/persistiertem ``stop_reason``,
        Ersatzstart abgewiesen; späteres Führerende schließt nicht automatisch ab."""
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
        """Nur der signalisierte Fall B schließt nach Führerende als ``cancelled``/``job.cancelled`` ab;
        Fall A (Persistenzfehler vor Signal) bleibt mit leerem ``stop_reason`` blockierend."""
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
        """Auftrag endet ``error``/``job.timeout``; späte Text-, Session- und Fortschrittsereignisse werden
        verworfen und der Prozess ist beendet."""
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
        """``state`` (``running``→``done``) und ``stop_reason`` sind die einzigen Statusfelder;
        ``stop_reason`` bleibt auf beiden Stufen leer."""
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
        """Im Signalzeitpunkt lokal ``stopping``/``stop_reason="cancel"``, Datei projiziert ``running`` mit
        ``stop_reason``; danach ``cancelled``/``job.cancelled`` mit geleertem ``stop_reason``."""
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
        """Im Signalzeitpunkt lokal ``stopping``/``stop_reason="timeout"``, Datei projiziert ``running``
        mit ``stop_reason``; danach ``error``/``job.timeout`` mit geleertem ``stop_reason``."""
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
        """Abbruch ändert den aktiven Timeout-Stopp nicht (``stopping``/``timeout``), sendet kein zweites
        Signal und endet ``error``/``job.timeout``."""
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
        """Genau ein Lebenszyklus-Thread je Auftrag; ein fehlgeschlagener Stopp spawnt keinen Watcher und
        signalisiert nicht erneut; nach Führerende schließt derselbe Thread."""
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
        """Der Lebenszyklus-Thread reicht die Zustandsprüfung zwischen Lesebatches durch: Das Zeitlimit
        greift, der Prozess wird beendet und der Auftrag endet ``error``/``job.timeout``."""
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
        """Der Lebenszyklus-Thread verlässt die Leseschleife zwischen Batches, führt den Stopp aus und
        ``cancel_job`` kehrt rechtzeitig mit ``cancelled``/``job.cancelled`` zurück."""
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
        """Alle Zeilen in Reihenfolge genau einmal, auch gepufferte nach der Batch-Grenze; nichts wartet
        auf neue Daten/EOF und am EOF verschmilzt nichts."""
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
        """Zeilen unterhalb und genau am Limit werden akzeptiert; eine Zeile über dem Limit setzt einen
        Stromfehler und wird nicht als Ereigniszeile geliefert."""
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
        """Auch auf dem Queue-Pfad werden Zeilen unterhalb und genau am Limit akzeptiert; eine Zeile über
        dem Limit setzt einen Stromfehler und wird nicht als Ereigniszeile geliefert."""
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
        """CRLF-Zeilen unter und genau am Limit werden auf beiden Pfaden akzeptiert; eine Zeile über dem
        Limit setzt dort einen Stromfehler und wird nicht geliefert."""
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
        """Nur das eigentliche Zeilenende (ein ``\n`` und höchstens ein ``\r``) wird abgezogen; die übrigen
        Bytes zählen. Beide Pfade melden einen Stromfehler und liefern die übergroße Zeile nicht aus."""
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
        """Der Stromfehler beendet den Auftrag fail-closed als ``error``/``job.failed``; die übergroße
        Zeile erreicht die Ereignisverarbeitung nicht und der Sentinel landet nicht im Sitzungsverlauf."""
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
        """Queue bleibt auf ``STREAM_QUEUE_MAX=100`` begrenzt; das Zeitlimit greift trotz Endlosausgabe
        (``error``/``job.timeout``) und der Pump-Thread stoppt."""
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
        """Die Queue bleibt auf ``STREAM_QUEUE_MAX=100`` begrenzt, ``cancel_job`` kehrt rechtzeitig mit
        ``cancelled``/``job.cancelled`` zurück und der Pump-Thread stoppt danach."""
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
        """Consumer meldet Stromfehler/EOF, die übergroße Zeile wird nicht verarbeitet, der Auftrag endet
        ``error``/``job.failed``, Queue bleibt begrenzt und der Pump stoppt."""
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
        """Solange der Altprozess lebt, bleibt der Auftrag ``running`` und der Ersatzstart wird ohne Spawn
        mit ``ValueError`` abgewiesen; danach ``error``/``job.timeout``."""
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
        """Solange der Führer lebt, kein ``cancelled``/``job.cancelled`` und kein SIGKILL vor Ablauf der
        Gnade; nach Führerende ``cancelled``/``job.cancelled``."""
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
        """Solange der Führer lebt, bleibt der Auftrag ``running`` und zeigt kein ``job.timeout``; erst
        nach dem Führerende wird er ``error``/``job.timeout``."""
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
        """Erst SIGTERM, nach Gnadenzeit SIGKILL; solange der Führer lebt bleibt der Auftrag ``running``,
        danach ``cancelled``/``job.cancelled``."""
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
        """Der Ersatzstart wird während des laufenden Stopps mit ``ValueError`` ohne Spawn abgewiesen und
        der Auftrag bleibt ``running``. Nach dem bestätigten Ende gelingt der Ersatzstart."""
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

    def test_spawn_uses_new_session(self):
        """Der Auftragsspawn übergibt ``start_new_session=True``."""
        _job, _proc, spawn = self.start()
        self.wait_state("done")
        kwargs = spawn.calls[0]["kwargs"]
        self.assertIs(True, kwargs.get("start_new_session"), kwargs)
        env = kwargs.get("env")
        if env is not None:
            self.assertIsInstance(env, dict, kwargs)

    def test_persisted_job_writes_schema_version_2_and_exact_fields(self):
        """Die persistierte Auftragsdatei trägt genau die Felder des Schemas v2 samt ``schema_version=2``."""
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

    @env_support.requires_linux_namespaces
    def test_cancel_ends_bwrap_pid_namespace_and_inner_child(self):
        """Der Führer ist beendet, das innere Kind ist fort (die Dateisperre ist freigegeben) und der
        Auftrag endet ``cancelled``/``job.cancelled``."""
        import fcntl

        bwrap = env_support.system_bwrap()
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
        """Auftrag endet ``cancelled``/``job.cancelled``; Führer beendet/geerntet und seine Prozessgruppe
        existiert nicht mehr (weder lebend noch zombig)."""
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
        """Der Session-Schreibvorgang ist abgeschlossen, bevor ``cancel_job`` zurückkehrt; es gibt keinen
        Schreibabschluss nach dem Abbruch-Rückkehrzeitpunkt."""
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
        """Handle-basierte Ersatzprozesse ohne echte PID bleiben abbrechbar und enden terminal
        ``cancelled``/``job.cancelled``."""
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
        """Default ``timeout=300``/``timeout_source=default``, gesetzte ``started``-Zeit und
        ``progress=None`` in Startantwort, Sicht und Datei."""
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
        """Explizites ``timeout=`` schlägt ein gültiges ``VIBE_CHAT_TIMEOUT``, das gültige Umgebungslimit
        schlägt den Default. Ein explizites Argument behält seine Untergrenze (``max(0.05, ...)``)."""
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
        """Das explizite Argument hat Vorrang und wird wie bisher auf mindestens 0,05 s normalisiert; die
        Herkunft ist ``argument``."""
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
        """Ungültiges ``VIBE_CHAT_TIMEOUT`` wird ignoriert; Default gilt (``timeout_source=default``) und
        der Auftrag endet schützend ``error``/``job.timeout``."""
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
        """Der konfigurierte längere Wert gilt; der Auftrag läuft nach Ablauf des Defaults weiter und wird
        nicht fälschlich ``job.timeout``."""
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
        """Der Auftrag endet durch das konfigurierte Limit mit ``error``/``job.timeout``, Parametern
        ``seconds=0.2`` und ``timeout_source=env``; der Prozess wird beendet."""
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
        """``progress`` trägt genau ``tool`` (Whitespace normalisiert) und ``at`` (Epoch-Sekunden).
        Argumente, Beschreibung, Pfad und Ergebnis tauchen weder in der Sicht noch in der Datei auf."""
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
        """Nicht-String-Werkzeugnamen werden nie umgewandelt (gültiger String im anderen Feld oder ``?``);
        keine Sentinel-Daten in Fortschritt, Sicht oder Datei."""
        secret_dict = "GEHEIM-STRUKT-TOOL-GH473"
        secret_list = "GEHEIM-LISTE-TOOL-GH473"
        secret_bool = "GEHEIM-BOOL-TOOL-GH473"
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
        """``part.name`` wird ebenso normalisiert übernommen; fehlt jeder Name, steht ``?``; ein langer
        Name wird defensiv auf höchstens 80 Zeichen gekürzt."""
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
        """Jede Auftragsdatei hat die Vertragsfelder ohne Prozessobjekt (0600 auf rechtefähigen Systemen);
        nach Leeren von ``JOBS`` liefert ``job_view`` denselben Endzustand."""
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
        """Der Auftrag endet als ``error`` mit Code ``job.failed`` und der Fehlermeldung; derselbe
        Endzustand ist aus der Auftragsdatei ohne lokale Map lesbar."""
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
        """Schon der laufende Zustand steht in der Datei; ein fremder Runtime-Lock schützt den nicht-
        lokalen Auftrag, sodass er ohne lokale Map sichtbar bleibt."""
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
        """Die neuere Generation gewinnt samt Zustand/Code/Parametern; ein neuerer lokaler Eintrag bleibt
        maßgeblich und verdeckt keinen neueren persistierten Auftrag."""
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
        """Höhere Generation gewinnt unabhängig von gleichen Zeitstempeln und ``ended=0``; eine ältere
        Datei verliert auch mit größerem ``ended``."""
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
        """Bei gleicher Kennung und Generation gewinnt die spätere Endzeit (terminaler Zustand). Bei
        verschiedenen Kennungen darf ``ended`` nicht entscheiden; der lokale Auftrag bleibt maßgeblich."""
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
        """Die fehlende Generation zählt als 0; der lokale Auftrag mit Generation 1 gewinnt, statt aus
        Zeitstempeln eine Generation abzuleiten."""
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
        """Die Generation des zweiten Auftrags ist größer; Sicht und Startschutz sehen den zweiten Auftrag;
        ein dritter Start wird ohne Spawn abgelehnt."""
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
        """Der ältere Schreiber wird abgelehnt; Datei und Sicht bleiben beim neueren Auftrag samt Zustand
        und Code."""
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
        """Der terminale Auftrag wird nicht fortgeschrieben; Datei und Sicht behalten die leere Session.
        Der zweite späte Capture-Versuch überschreibt den neueren persistierten Auftrag nicht."""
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
        """Eigener Runtime-Lock schützt einen nicht-lokalen Altbestand nicht: ``job_view`` gleicht
        ``error``/``job.failed`` ab; ``start_job`` startet einen Prozess mit höherer Generation."""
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
        """Verwaister Laufzustand wird als ``error``/``job.failed`` abgeglichen und persistiert;
        ``job_view`` liefert den Fehler, ``start_job`` startet mit höherer Generation."""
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
        """Solange das Kind lebt, bleibt der Auftrag ``running`` und blockiert Ersatzstarts; nach seinem
        Ende ``error``/``job.failed`` und neuer Start mit höherer Generation."""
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
        """Solange die Gruppe lebt (auch nach geerntetem Führer), blockiert der Auftrag als ``running``;
        danach ``error``/``job.failed`` und neuer Start mit höherer Generation."""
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
        """Besitzerfelder entscheiden nicht: ohne Runtime-Lock wird der Laufzustand als
        ``error``/``job.failed`` abgeglichen und persistiert; neuer Start mit höherer Generation."""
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
        """Der ungeerntete tote Kindprozess gilt als tot, wird geerntet und der Auftrag als
        ``error``/``job.failed`` abgeglichen; ein neuer Start gelingt mit höherer Generation."""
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
        """Der eigene, neu gehaltene Runtime-Lock schützt den fremden toten Auftrag nicht: er wird als
        ``error``/``job.failed`` abgeglichen; ein Ersatzstart erhält eine höhere Generation."""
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
        """Solange der Agent lebt, bleibt der Auftrag ``running``. Nach dem Ende des Agenten wird er trotz
        eigenen Runtime-Locks beim nächsten Lesen als ``error``/``job.failed`` abgeglichen."""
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
        """Solange der lokale Eintrag zur selben Kennung läuft, bleibt der Auftrag unabhängig vom Lock
        ``running`` und die Datei unverändert; danach ``error``/``job.failed``."""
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
        """Fail closed: Der Auftrag bleibt ``running`` und wird nicht automatisch abgeglichen."""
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
        """Jeder Fall wird terminal ``error``/``job.failed``; T15 bewahrt den gelesenen ``stop_reason``."""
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
        """Der Auftrag bleibt ``running`` und die Datei unverändert."""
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
        """Terminale Zustände bleiben unverändert, samt Code und Endzeit."""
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
        """Solange der fremde Prozess den Lock hält, bleibt der Auftrag ``running``; nach seinem Ende wird
        er als ``error``/``job.failed`` abgeglichen."""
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
        """Prozess wird beendet, kein Monitor/Fehlerzustand bleibt stabil, lokal ``error``/``job.failed``
        mit Meldung/Parametern und keine laufende Datei; Wiederholungsstart gelingt."""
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
        """Startfehler kehrt erst nach bestätigtem Prozessende zurück (``error``/``job.failed``); der
        Wiederholungsstart endet mit ``done``."""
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
        """Der Prozess wird eskaliert beendet (SIGKILL) und als tot bestätigt, bevor
        ``error``/``job.failed`` zurückkommt. Der Wiederholungsstart gelingt und endet mit ``done``."""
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
        """Kein wiederholbarer Endzustand: der Auftrag bleibt lokal ``running`` ohne ``job.failed``, die
        Sicht meldet ``running`` und der zweite Start wird mit ``ValueError`` ohne Spawn abgewiesen."""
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
        """``cancel_job`` kehrt rechtzeitig zurück und meldet blockierend ``running``/``job.stop_failed``
        (Grund ``cancel``) statt auf ein nie gesetztes Ende zu warten."""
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
        """Fail-closed: Prozess beendet, Auftrag terminal ``error``/``job.failed`` (oder verworfen) ohne
        aktiven Handle; späteres ``cancel_job`` kehrt rechtzeitig ohne laufenden Auftrag zurück."""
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
        """Fail-closed beendet den bestätigbaren Prozess terminal ``error``/``job.failed``; ein späteres
        ``cancel_job`` kehrt rechtzeitig mit diesem Endzustand zurück."""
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
        """Fail-closed überschreibt keinen neuen Cancel-Takeover (``stop_reason="cancel"``) und lässt kein
        ``stopping`` hängen; er endet ``stop_failed``/``cancel`` oder terminal ``cancelled``."""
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
        """Confirmed fail-closed from ``stopping``: ``cancel``→T10 ``cancelled``, ``timeout``→T11
        ``error``/``job.timeout``; unconfirmed→T12 ``stop_failed`` mit erhaltenem ``stop_reason``."""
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
        """Genau ein Start gewinnt und liefert einen Auftrag, der andere endet mit ``ValueError``; der
        Prozess wird nur einmal gestartet. Der Start-Lock prüft den Laufzustand vor dem Spawn erneut."""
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
        """Kaputte oder fehlende Dateien liefern ``None`` ohne Ausnahme; die unvollständige Datei liefert
        eine Sicht mit den vorhandenen Werten und leeren Standardwerten für fehlende Felder."""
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
        """``ValueError``; es wird kein Prozess gestartet."""
        spawn = FakePopen(FakeProcess())
        with mock.patch.object(vibe_agents, "vibe_agent_name", return_value=""):
            with self.assertRaises(ValueError):
                vibe_chat.start_job(self.runtime, self.sid, "Hallo", popen=spawn)
        self.assertEqual([], spawn.calls)

    def test_start_for_an_unknown_session_is_rejected(self):
        """``ValueError``; kein Prozess wird gestartet."""
        spawn = FakePopen(FakeProcess())
        with self.assertRaises(ValueError):
            vibe_chat.start_job(self.runtime, "c000000000000", "Hallo", popen=spawn)
        self.assertEqual([], spawn.calls)


class ChatPublicJobStatusTest(ChatJobFixture):
    """Öffentliche Auftragssicht: abgeleiteter logischer ``status`` (sechs Zustände).

    ``state`` bleibt die kompatible Persistenzprojektion (``running`` für
    ``stopping``/``stop_failed``); ``status`` trägt den logischen Zustand der
    Übergangstabelle (ADR ``chat-job-lifecycle``).
    """

    SIX_STATUSES = frozenset({
        "running",
        "stopping",
        "stop_failed",
        "done",
        "error",
        "cancelled",
    })

    def persisted_view(self, **overrides):
        """Schreibt einen persistierten Auftrag und liest die öffentliche Sicht."""
        self.reset_job_files()
        fields = {
            "job_id": "cj_status",
            "state": "running",
            "code": "",
            "params": {},
            "message": "",
            "started": time.time() - 5,
            "ended": 0,
            "generation": 3,
            "owner_pid": os.getpid(),
            "owner_instance": "other-dashboard-instance",
            "agent_pid": os.getpid(),
        }
        fields.update(overrides)
        self.write_job_file(**fields)
        view = vibe_chat.job_view(self.runtime, self.sid)
        self.assertIsNotNone(view, "Die Auftragsdatei liefert keine Sicht")
        self.assertIn(view.get("status"), self.SIX_STATUSES, view)
        return view

    def test_persisted_running_job_exposes_running_status(self):
        """Persistiert ``running`` ohne Stoppgrund und ohne ``job.stop_failed``."""
        view = self.persisted_view()
        self.assertEqual("running", view.get("status"), view)
        self.assertEqual("running", view["state"], view)

    def test_persisted_stop_request_exposes_stopping_status(self):
        """Persistiert ``running`` mit ``stop_reason`` (cancel/timeout) ist logisch ``stopping``."""
        for reason in ("cancel", "timeout"):
            with self.subTest(stop_reason=reason):
                view = self.persisted_view(code="", stop_reason=reason)
                self.assertEqual("stopping", view.get("status"), view)
                self.assertEqual(
                    "running", view["state"],
                    "Die Kompatibilitätsprojektion muss running bleiben: " + repr(view),
                )

    def test_persisted_failed_stop_exposes_stop_failed_status(self):
        """Persistiert ``running`` mit ``code=job.stop_failed`` ist logisch ``stop_failed``.

        Das gilt auch, wenn ``stop_reason`` aus einem zuvor persistierten
        Stoppversuch erhalten bleibt.
        """
        cases = (
            ("fresh", "cancel", ""),
            ("cancel", "cancel", "cancel"),
            ("timeout", "timeout", "timeout"),
            ("failed_retry", "cancel", "timeout"),
        )
        for label, reason, stop_reason in cases:
            with self.subTest(case=label):
                view = self.persisted_view(
                    code="job.stop_failed",
                    params={"reason": reason},
                    stop_reason=stop_reason,
                    message="Der Agentenprozess konnte nicht bestätigt "
                            "beendet werden (" + reason + ").",
                )
                self.assertEqual("stop_failed", view.get("status"), view)
                self.assertEqual("running", view["state"], view)
                self.assertEqual("job.stop_failed", view["code"], view)

    def test_persisted_empty_missing_or_unknown_state_normalizes_to_error_status(self):
        """Leerer, fehlender oder unbekannter ``state`` bleibt roh im Kompatibilitätsfeld,
        wird öffentlich aber sicher als terminaler ``error``-Zustand abgebildet."""
        for label, state in (("empty", ""), ("unknown", "weird")):
            with self.subTest(state=label):
                view = self.persisted_view(state=state)
                self.assertEqual("error", view.get("status"), view)
                self.assertEqual(state, view["state"], view)
                self.assertIs(False, view.get("can_cancel"), view)

        self.reset_job_files()
        self.write_job_file(
            job_id="cj_status",
            state="running",
            code="",
            params={},
            message="",
            started=time.time() - 5,
            ended=0,
            generation=3,
            owner_pid=os.getpid(),
            owner_instance="other-dashboard-instance",
            agent_pid=os.getpid(),
        )
        raw = json.loads(self.job_file().read_text(encoding="utf-8"))
        raw.pop("state", None)
        self.job_file().write_text(
            json.dumps(raw, ensure_ascii=False, indent=1) + "\n",
            encoding="utf-8",
        )
        view = vibe_chat.job_view(self.runtime, self.sid)
        self.assertIsNotNone(view, "Die Auftragsdatei liefert keine Sicht")
        self.assertEqual("error", view.get("status"), view)
        self.assertEqual("", view["state"], view)
        self.assertIs(False, view.get("can_cancel"), view)

    def test_persisted_terminal_records_expose_terminal_status(self):
        """``done``/``error``/``cancelled`` werden direkt auf denselben Status abgebildet."""
        cases = (
            ("done", "done", "", {}),
            ("timeout", "error", "job.timeout", {"seconds": "300"}),
            ("exit", "error", "job.exit", {"code": "2"}),
            ("failed", "error", "job.failed", {"detail": "kaputt"}),
            ("cancelled", "cancelled", "job.cancelled", {}),
        )
        for label, state, code, params in cases:
            with self.subTest(case=label):
                view = self.persisted_view(
                    state=state, code=code, params=params, ended=time.time()
                )
                self.assertEqual(state, view.get("status"), view)
                self.assertEqual(state, view["state"], view)

    def test_persisted_error_with_preserved_stop_reason_keeps_error_status(self):
        """Ein terminaler Fehler mit erhaltenem ``stop_reason`` (T15) bleibt ``error``."""
        view = self.persisted_view(
            state="error",
            code="job.failed",
            params={"detail": "owner exited"},
            stop_reason="cancel",
            message="Der Besitzerprozess des Auftrags ist beendet.",
            ended=time.time(),
        )
        self.assertEqual("error", view.get("status"), view)
        self.assertEqual("error", view["state"], view)

    def test_local_raw_states_project_to_public_status(self):
        """Die sechs lokalen Klarzustände erscheinen als ``status``; ``state`` bleibt kompatibel."""
        cases = (
            ("running", "running", "running"),
            ("stopping", "stopping", "running"),
            ("stop_failed", "stop_failed", "running"),
            ("done", "done", "done"),
            ("error", "error", "error"),
            ("cancelled", "cancelled", "cancelled"),
        )
        for raw, status, compat in cases:
            with self.subTest(state=raw):
                view = vibe_chat._public({
                    "id": "cj_lokal",
                    "state": raw,
                    "stop_reason": "cancel" if raw == "stopping" else "",
                })
                self.assertIn(view.get("status"), self.SIX_STATUSES, view)
                self.assertEqual(status, view.get("status"), view)
                self.assertEqual(compat, view["state"], view)

    def test_started_job_view_exposes_running_status(self):
        """Ein gestarteter lokaler Auftrag liefert ``status=running``."""
        _job, _proc, _spawn = self.start(block=True)
        view = self.wait_state("running")
        self.assertEqual("running", view.get("status"), view)
        self.assertEqual("running", view["state"], view)

    def test_unconfirmed_local_stop_view_exposes_stop_failed_status(self):
        """Ein lokal blockierender Stopp liefert ``status=stop_failed`` bei ``state=running``."""
        proc = UnconfirmableProcess()
        spawn = FakePopen(proc)
        vibe_chat.start_job(self.runtime, self.sid, "Hallo", popen=spawn)

        with mock.patch.object(vibe_chat, "STOP_GRACE", 0.05):
            view = vibe_chat.cancel_job(self.sid)

        self.assertIsNotNone(view)
        self.assertEqual("stop_failed", view.get("status"), view)
        self.assertEqual("running", view["state"], view)
        self.wait_local_job_condition(
            lambda snapshot: snapshot.get("state") == "stop_failed"
            and snapshot.get("stop_reason") == "cancel",
            timeout=5,
        )
        public = vibe_chat.job_view(self.runtime, self.sid)
        self.assertIsNotNone(public)
        self.assertEqual("stop_failed", public.get("status"), public)
        self.assertEqual("running", public["state"], public)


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
        self.addCleanup(cleanup_temporary, self.tmp)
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

    def test_schema_version_constant_is_2(self):
        """Die Konstante ``JOB_SCHEMA_VERSION`` ist 2."""
        self.assertEqual(2, getattr(vibe_chat, "JOB_SCHEMA_VERSION", None))

    def test_loading_historical_job_formats_yields_schema_version_2(self):
        """Jede Datei liefert genau die Felder des Schemas v2 mit ``schema_version=2``, ohne ``agent_tree``
        oder unbekannte Altfelder; fehlende Felder erhalten sichere Defaults, vorhandene Werte bleiben."""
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
        """Keine Ausnahme; die Datei gilt als unlesbar (``None``) und wird nicht als aktueller Auftrag
        interpretiert."""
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
        """``start_job`` lehnt mit ``ValueError`` ohne Spawn ab; Datei und Generation 7 bleiben bytegleich,
        und beide Schreibpfade liefern ``False`` ohne zu überschreiben."""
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
        """Kein ``OverflowError``; die Zeitstempel fallen auf ``0`` zurück, der Fortschritt behält den
        Werkzeugnamen mit ``at=0``."""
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
        """Die Datei trägt genau die Felder des Schemas v2 mit ``schema_version=2``; auch die Rücklesung
        liefert dieses Schema."""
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
        """Dashboard aktiviert den Subreaper best effort und adoptiert/erntet ein verwaistes Enkelkind;
        Kerne ohne ``PR_GET_CHILD_SUBREAPER`` überspringen den Fall sauber."""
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
            env_support.skip_with_reason(
                self,
                "PR_SET_CHILD_SUBREAPER wird von diesem Kern nicht unterstützt",
            )
        self.assertEqual(
            0,
            result.returncode,
            "Der Dashboard-Startpfad hat den Subreaper nicht wirksam aktiviert:\n"
            + output,
        )
        self.assertIn("PROBE_RESULT=1", result.stdout, output)


class ChatJobSourceContractTest(unittest.TestCase):
    """Quellvertrag: dokumentierte Sperrreihenfolge am Modulkopf."""

    def test_lock_order_is_documented_at_the_module_head(self):
        """Der Modulkopf dokumentiert die Reihenfolge ``JOBS_LOCK`` vor ``STORE_LOCK`` vor den
        Sitzungs-/Dateisperren (Lock-Reihenfolge auch für den Spawn-/Start-Pfad, soweit relevant)."""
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
        """``False`` ohne Agenten, ``True`` mit Agenten."""
        with mock.patch.object(vibe_agents, "vibe_agent_name", return_value=""):
            self.assertFalse(vibe_chat.available())
        with mock.patch.object(
            vibe_agents, "vibe_agent_name", return_value="vibe-agent"
        ):
            self.assertTrue(vibe_chat.available())

    def test_agent_view_returns_the_agent_status(self):
        """Derselbe Status wie ``vibe_agent_status`` (Name, Modell, konfiguriert)."""
        status = {
            "name": "vibe-agent",
            "model": "opencode/vibe-modell",
            "configured": True,
            "missing_model": False,
        }
        with mock.patch.object(vibe_agents, "vibe_agent_status", return_value=status):
            self.assertEqual(status, vibe_chat.agent_view())


class ChatApiEnvelopeTest(ChatApiFixture):
    """``POST /api/chat``: Ablehnungen tragen stabile ``code``/``params``."""

    def test_send_without_vibe_agent_is_rejected_with_a_code(self):
        """400 mit ``ok: false``, ``code`` ``chat.no_agent`` und einem ``params``-Objekt; die Oberfläche
        kann die Meldung ohne den deutschen Text lokalisieren."""
        status, body = self.post({"action": "send", "text": "Hallo"})

        self.assertEqual(400, status, body)
        self.assertFalse(body["ok"])
        self.assertEqual("chat.no_agent", body.get("code"), body)
        self.assertIsInstance(body.get("params"), dict)

    def test_send_and_session_errors_carry_stable_codes(self):
        """Jeweils 400 mit dem vertraglichen Code und einem ``params``-Objekt; bei ``select`` enthält
        ``params`` die Sitzungs-ID."""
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
        """Der Auftrag bleibt ``running``, die öffentliche Sicht trägt ``can_cancel: false``; er wird also
        nicht still als abbrechbar und nicht fälschlich als Fehler gemeldet."""
        self.roles({"vibe-agent": "vibe"})
        status, body = self.post({"action": "new"})
        self.assertEqual(200, status, body)
        sid = body["session"]["id"]
        self.write_recovered_running_job(sid)

        status, chat = self.get_chat(sid)

        self.assertEqual(200, status, chat)
        job = chat.get("job") or {}
        self.assertEqual("running", job.get("state"), job)
        self.assertEqual("running", job.get("status"), job)
        self.assertIs(False, job.get("can_cancel"), job)

    def test_cancel_rejects_a_recovered_running_job_with_a_stable_code(self):
        """400 mit ``ok: false``, stabilem Code ``chat.job_not_cancellable`` und deutscher Fallback-
        Meldung; der Auftrag bleibt ``running`` und die Datei unverändert laufend."""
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
        """Nutzernachricht steht sofort in Sendeantwort und ``GET /api/chat``, während der Auftrag läuft;
        nach Freigabe ``done`` und Antwort wird angehängt."""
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
        """400 mit Code ``chat.job_running``; der Sendeschutz richtet sich nach dem neueren persistierten
        Laufzustand, nicht nach dem veralteten lokalen Endzustand."""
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

    def test_terminal_job_survives_a_dashboard_restart(self):
        """Der neue Prozess liefert denselben Endzustand ``error``/``job.exit`` mit ``code=3`` und Meldung;
        die Sitzung bleibt mit der Nutzernachricht lesbar."""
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
        """Eigener Lock der Ersatzinstanz schützt den fremden toten Auftrag nicht: Sicht meldet und
        persistiert ``error``/``job.failed``; neuer Start mit höherer Generation."""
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
        """Die Antwort enthält unter ``job`` denselben Endzustand mit Code, Parametern und Meldung wie
        ``GET /api/chat?session=...``."""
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
        self.assertEqual("error", job.get("status"), body)
        self.assertEqual("job.exit", job.get("code"), body)
        self.assertEqual({"code": "4"}, job.get("params"), body)
        self.assertTrue(job.get("message"), body)
        for field in (
            "id",
            "state",
            "status",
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
