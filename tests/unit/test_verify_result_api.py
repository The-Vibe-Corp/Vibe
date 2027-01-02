"""Manuelles Prüfergebnis über die Dashboard-API (GH-448).

Die Tests starten das echte Dashboard (``bin/vibe-web.py``) mit einem
Fixture-Projekt auf einem freien Port und sprechen ``POST /api/verify`` und
``GET /api/verify`` über HTTP an. Ein Klick auf „Prüfen“ bzw. „Vollprüfung“
soll sein Ergebnis (Status, Exit-Code, Zeitstempel, Log) im Register
„Ausgabe“ sichtbar machen; die API ist die Quelle dafür:

- ``POST /api/verify`` bleibt kompatibel (``ok``, Meldung „Prüfung
  gestartet“) und enthält zusätzlich das ``verify``-Objekt.
- ``GET /api/verify?name=<projekt>`` liefert ``{"ok": true, "verify": {...}}``
  mit ``state`` (``idle``/``running``/``passed``/``failed``), ``mode``,
  ``source`` (``manual``/``auto``, im Zustand ``idle`` leer; alte
  Zustandsdateien ohne ``source`` gelten als ``manual``),
  ``exit_code`` (während ``running``/``idle`` null), ISO-8601-Zeitstempeln,
  ``command`` und ``log`` (inkl. Kommandozeile, max. 200000 Zeichen).
- Der Zustand wird neben dem Prüfprotokoll als ``<projekt>.verify.json``
  persistiert; der Exit-Code des Prüfprozesses wird exakt übernommen.
  Dieselbe Datei schreibt auch die automatische Abschlussprüfung des
  Läufers (mit ``source="auto"``); manuelle und automatische Prüfung
  teilen sich also eine Anzeigequelle.

Alle Laufzeitpfade (VIBE, HOME, Runtime, Port) liegen in einem temporären
Verzeichnis; es werden keine echten Modell-, Router- oder Netzaufrufe
ausgeführt. Die Fixture-Befehle sind triviale Shell-Kommandos (``echo``,
``sleep``, ``exit``), die das Dashboard direkt aus ``VERIFY_QUICK`` bzw.
``VERIFY_FULL`` in der ``project.env`` des Fixture-Projekts ausführt.

Aufruf: python3 -m unittest tests.unit.test_verify_result_api -v
"""
import http.client
import json
import os
import re
import socket
import subprocess
import sys
import tempfile
import time
import unittest
from datetime import datetime
from pathlib import Path
from tests.unit.fixture_support import cleanup_temporary

REPO = Path(__file__).resolve().parents[2]
WEB = REPO / "bin" / "vibe-web.py"

QUICK_SUCCESS_MARKER = "verify-result-quick-ok-marker"
FULL_FAIL_MARKER = "verify-result-full-fail-marker"
SLEEP_START_MARKER = "verify-result-sleep-start-marker"
SLEEP_END_MARKER = "verify-result-sleep-end-marker"
TRUNCATED_TAIL_MARKER = "verify-result-truncated-tail-marker"
LEGACY_MARKER = "verify-result-legacy-marker"
AUTO_MARKER = "verify-result-auto-marker"
FAILED_EXIT_CODE = 7

VERIFY_KEYS = (
    "state", "mode", "source", "exit_code", "started_at", "finished_at",
    "command", "log", "log_truncated",
)
ISO_UTC = re.compile(
    r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(\.\d+)?Z$")


def free_port():
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def parse_iso_utc(value):
    return datetime.fromisoformat(str(value).replace("Z", "+00:00"))


class VerifyResultApiTest(unittest.TestCase):
    """Startet vibe-web.py mit einem Fixture-Projekt und freiem Port."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.root = Path(cls.tmp.name)
        cls.project = cls.root / "proj"
        (cls.project / ".vibe").mkdir(parents=True)
        cls.runtime = cls.root / "_logs"
        cls.write_project_env(
            quick=f"echo {QUICK_SUCCESS_MARKER}",
            full=f"echo {FULL_FAIL_MARKER}; exit {FAILED_EXIT_CODE}",
        )
        (cls.root / "home" / ".config" / "opencode" / "agents").mkdir(
            parents=True)
        cls.port = free_port()
        cls.log_path = cls.root / "server.log"
        cls.log_file = open(cls.log_path, "w", encoding="utf-8")
        # Ambient VIBE_*-Werte dürfen das Dashboard nicht auf die produktive
        # Installation zeigen lassen; der Test besitzt alle Laufzeitpfade.
        env = {
            key: value
            for key, value in os.environ.items()
            if not key.startswith("VIBE_")
        }
        env.update(
            {
                "VIBE": str(cls.root),
                "VIBE_NO_CONTAINER": "1",
                "VIBE_UI_PORT": str(cls.port),
                "VIBE_RUNTIME": str(cls.runtime),
                "HOME": str(cls.root / "home"),
            }
        )
        cls.proc = subprocess.Popen(
            [sys.executable, str(WEB)],
            env=env,
            stdout=cls.log_file,
            stderr=subprocess.STDOUT,
            text=True,
        )
        token_file = cls.runtime / "web.token"
        deadline = time.time() + 20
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
                    "vibe-web wurde vorzeitig beendet: " + cls.server_log()
                )
            time.sleep(0.05)
        else:
            raise AssertionError("vibe-web ist nicht erreichbar")
        cls.token = token_file.read_text(encoding="utf-8").strip()

    @classmethod
    def server_log(cls):
        try:
            return cls.log_path.read_text(encoding="utf-8")
        except OSError:
            return ""

    @classmethod
    def tearDownClass(cls):
        if cls.proc.poll() is None:
            cls.proc.terminate()
            try:
                cls.proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                cls.proc.kill()
                cls.proc.wait()
        cls.log_file.close()
        cleanup_temporary(cls.tmp)

    @classmethod
    def write_project_env(cls, quick, full):
        (cls.project / ".vibe" / "project.env").write_text(
            "TYPE=generic\n"
            f'VERIFY_QUICK="{quick}"\n'
            f'VERIFY_FULL="{full}"\n',
            encoding="utf-8",
        )

    def setUp(self):
        # Jeder Fall startet ohne Altzustand: weder die persistierte
        # Verify-State-Datei noch das Prüfprotokoll dürfen den Ausgang
        # eines anderen Falls verdecken.
        for name in ("proj.verify.json", "proj.verify.log"):
            (self.runtime / name).unlink(missing_ok=True)
        self.write_project_env(
            quick=f"echo {QUICK_SUCCESS_MARKER}",
            full=f"echo {FULL_FAIL_MARKER}; exit {FAILED_EXIT_CODE}",
        )

    def tearDown(self):
        for name in ("proj.verify.json", "proj.verify.log"):
            (self.runtime / name).unlink(missing_ok=True)

    # ---------- HTTP-Helfer ----------

    def request(self, method, path, body=None):
        data = None
        headers = {"Host": f"127.0.0.1:{self.port}", "X-Token": self.token}
        if body is not None:
            data = json.dumps(body, ensure_ascii=False).encode("utf-8")
            headers["Content-Type"] = "application/json"
        connection = http.client.HTTPConnection(
            "127.0.0.1", self.port, timeout=20)
        try:
            connection.request(method, path, body=data, headers=headers)
            response = connection.getresponse()
            text = response.read().decode("utf-8", "replace")
            return response.status, text
        finally:
            connection.close()

    def post_verify(self, mode):
        status, body = self.request(
            "POST", "/api/verify", {"name": "proj", "mode": mode})
        self.assertEqual(status, 200, body)
        data = json.loads(body)
        self.assertTrue(data["ok"], body)
        self.assertIn("Prüfung gestartet", data["message"], body)
        return data

    def get_verify(self):
        status, body = self.request("GET", "/api/verify?name=proj")
        self.assertEqual(
            status, 200,
            f"GET /api/verify muss das Prüfergebnis liefern: {body}")
        data = json.loads(body)
        self.assertTrue(data["ok"], body)
        self.assertIn("verify", data, body)
        return data["verify"]

    def wait_for_state(self, expected, timeout=20):
        deadline = time.time() + timeout
        last = None
        while time.time() < deadline:
            last = self.get_verify()
            if last.get("state") == expected:
                return last
            time.sleep(0.05)
        self.fail(
            f"Erwarteter Verify-Zustand {expected!r} erschien nicht; "
            f"zuletzt: {last!r}")

    # ---------- Vertragsprüfungen ----------

    def assert_verify_shape(self, verify, mode=None):
        self.assertIsInstance(verify, dict, repr(verify))
        for key in VERIFY_KEYS:
            self.assertIn(key, verify, f"verify.{key} fehlt in {verify!r}")
        self.assertIn(
            verify["state"],
            ("idle", "running", "passed", "failed"), repr(verify))
        self.assertIn(
            verify["mode"], ("quick", "package", "full", ""), repr(verify))
        self.assertIn(
            verify.get("source"), ("", "manual", "auto"), repr(verify))
        if verify["state"] == "idle":
            self.assertEqual(
                "", verify.get("source"),
                f"Im Zustand idle muss source leer sein: {verify!r}")
        if mode is not None:
            self.assertEqual(mode, verify["mode"], repr(verify))
        exit_code = verify["exit_code"]
        self.assertTrue(
            exit_code is None or type(exit_code) is int,
            f"exit_code muss int oder null sein: {verify!r}")
        if verify["state"] in ("running", "idle"):
            self.assertIsNone(
                exit_code,
                f"Während {verify['state']} kein Exit-Code: {verify!r}")
        for key in ("started_at", "finished_at"):
            value = verify[key]
            self.assertTrue(
                value is None or ISO_UTC.match(str(value)),
                f"{key} muss ISO-8601-UTC oder null sein: {verify!r}")
        self.assertIsInstance(verify["command"], str, repr(verify))
        self.assertIsInstance(verify["log"], str, repr(verify))
        self.assertLessEqual(
            len(verify["log"]), 200000,
            "Das Verify-Log ist nicht auf 200000 Zeichen begrenzt")
        self.assertIsInstance(
            verify["log_truncated"], bool, repr(verify))

    def assert_terminal_timestamps(self, verify):
        self.assertIsNotNone(verify["started_at"], repr(verify))
        self.assertIsNotNone(verify["finished_at"], repr(verify))
        self.assertGreaterEqual(
            parse_iso_utc(verify["finished_at"]),
            parse_iso_utc(verify["started_at"]), repr(verify))

    def assert_state_persisted(self):
        state_path = self.runtime / "proj.verify.json"
        self.assertTrue(
            state_path.is_file(),
            "Der Verify-Zustand wurde nicht als proj.verify.json "
            "persistiert")
        persisted = json.loads(state_path.read_text(encoding="utf-8"))
        self.assertIsInstance(persisted, dict, repr(persisted))
        return persisted

    def write_state_file(self, record, log_text):
        """Schreibt Verify-Zustand und -Log direkt (Läufer-/Altstand)."""
        (self.runtime / "proj.verify.json").write_text(
            json.dumps(record, ensure_ascii=False) + "\n", encoding="utf-8")
        (self.runtime / "proj.verify.log").write_text(
            log_text, encoding="utf-8")

    # ---------- Fälle ----------

    def test_get_verify_reports_idle_before_any_run(self):
        """Vorbedingung: keine State-Datei, kein Prüfprotokoll.

        Aktion: ``GET /api/verify?name=proj``.
        Erwartung: HTTP 200, ``ok`` und ein ``idle``-Verify-Objekt ohne
        Modus, ohne Exit-Code und ohne Zeitstempel.
        Fehlerfall: Die neue Route fehlt oder meldet einen alten Lauf.
        """
        verify = self.get_verify()

        self.assert_verify_shape(verify)
        self.assertEqual("idle", verify["state"], repr(verify))
        self.assertEqual("", verify["mode"], repr(verify))
        self.assertEqual("", verify["source"], repr(verify))
        self.assertIsNone(verify["exit_code"], repr(verify))
        self.assertIsNone(verify["started_at"], repr(verify))
        self.assertIsNone(verify["finished_at"], repr(verify))

    def test_successful_quick_run_reports_passed_exit_code_timestamps_and_log(
            self):
        """Vorbedingung: ``VERIFY_QUICK="echo <marker>"`` (Exit 0).

        Aktion: ``POST /api/verify`` mit ``mode=quick``, danach
        ``GET /api/verify`` pollen.
        Erwartung: Die POST-Antwort enthält neben ``ok``/``message`` das
        ``verify``-Objekt (Modus ``quick``); der abgeschlossene Lauf meldet
        ``passed``, Exit-Code 0, Start- und Endzeitstempel, den Befehl und
        das Log inkl. Kommandozeile und Marker. Der Zustand liegt als
        ``proj.verify.json`` persistiert vor.
        Fehlerfall: Fehlschlagstatus, geglätteter Exit-Code oder fehlendes
        Log im Ergebnis.
        """
        data = self.post_verify("quick")
        self.assertIn("verify", data, repr(data))
        self.assert_verify_shape(data["verify"], mode="quick")
        self.assertEqual("manual", data["verify"]["source"], repr(data))
        self.assertIn(
            data["verify"]["state"], ("running", "passed"), repr(data))

        verify = self.wait_for_state("passed")
        self.assert_verify_shape(verify, mode="quick")
        self.assertEqual("manual", verify["source"], repr(verify))
        self.assertEqual(0, verify["exit_code"], repr(verify))
        self.assert_terminal_timestamps(verify)
        self.assertIn(QUICK_SUCCESS_MARKER, verify["command"], repr(verify))
        self.assertIn(QUICK_SUCCESS_MARKER, verify["log"], repr(verify))
        self.assertIn(
            "echo " + QUICK_SUCCESS_MARKER, verify["log"], repr(verify))
        self.assertFalse(verify["log_truncated"], repr(verify))
        persisted = self.assert_state_persisted()
        self.assertEqual("manual", persisted.get("source"), repr(persisted))
        self.assertIn(
            QUICK_SUCCESS_MARKER,
            (self.runtime / "proj.verify.log").read_text(
                encoding="utf-8", errors="replace"))

    def test_failed_full_run_reports_exact_nonzero_exit_code(self):
        """Vorbedingung: ``VERIFY_FULL`` endet mit reserviertem Exit 7.

        Aktion: ``POST /api/verify`` mit ``mode=full``, danach
        ``GET /api/verify`` pollen.
        Erwartung: Der abgeschlossene Lauf meldet ``failed``, exakt
        Exit-Code 7, Start- und Endzeitstempel, den Befehl und das Log inkl.
        Kommandozeile und Fehlschlag-Marker.
        Fehlerfall: Ein Fehlschlag wird als bestanden oder mit anderem
        Exit-Code gemeldet.
        """
        data = self.post_verify("full")
        self.assertIn("verify", data, repr(data))
        self.assert_verify_shape(data["verify"], mode="full")
        self.assertEqual("manual", data["verify"]["source"], repr(data))
        self.assertIn(
            data["verify"]["state"], ("running", "failed"), repr(data))

        verify = self.wait_for_state("failed")
        self.assert_verify_shape(verify, mode="full")
        self.assertEqual("manual", verify["source"], repr(verify))
        self.assertEqual(
            FAILED_EXIT_CODE, verify["exit_code"], repr(verify))
        self.assertNotEqual(0, verify["exit_code"], repr(verify))
        self.assert_terminal_timestamps(verify)
        self.assertIn(FULL_FAIL_MARKER, verify["command"], repr(verify))
        self.assertIn(FULL_FAIL_MARKER, verify["log"], repr(verify))
        self.assertIn(
            "echo " + FULL_FAIL_MARKER, verify["log"], repr(verify))
        persisted = self.assert_state_persisted()
        self.assertEqual("manual", persisted.get("source"), repr(persisted))

    def test_running_run_is_observable_with_null_exit_code(self):
        """Vorbedingung: ``VERIFY_QUICK`` schläft einige Sekunden.

        Aktion: ``POST /api/verify`` mit ``mode=quick``, sofort
        ``GET /api/verify`` pollen.
        Erwartung: Während des Laufs meldet die API ``running`` mit
        ``exit_code: null``, gesetztem Start- und leerem Endzeitstempel;
        danach schließt derselbe Lauf als ``passed`` mit beiden
        Schlaf-Markern im Log ab.
        Fehlerfall: Der laufende Zustand ist nicht beobachtbar oder trägt
        bereits einen Exit-Code.
        """
        self.write_project_env(
            quick=(
                f"echo {SLEEP_START_MARKER}; sleep 3; "
                f"echo {SLEEP_END_MARKER}"),
            full=f"echo {FULL_FAIL_MARKER}; exit {FAILED_EXIT_CODE}",
        )
        self.post_verify("quick")

        running = None
        deadline = time.time() + 10
        while time.time() < deadline:
            candidate = self.get_verify()
            self.assert_verify_shape(candidate, mode="quick")
            if candidate["state"] == "running":
                running = candidate
                break
            self.assertNotEqual(
                "passed", candidate["state"],
                "Der schlafende Lauf wurde nie als running beobachtet: "
                + repr(candidate))
            time.sleep(0.05)
        self.assertIsNotNone(
            running, "Während des Laufs war nie state='running' sichtbar")
        self.assertEqual("manual", running["source"], repr(running))
        self.assertIsNone(running["exit_code"], repr(running))
        self.assertIsNotNone(running["started_at"], repr(running))
        self.assertIsNone(running["finished_at"], repr(running))

        verify = self.wait_for_state("passed")
        self.assert_verify_shape(verify, mode="quick")
        self.assertEqual("manual", verify["source"], repr(verify))
        self.assertEqual(0, verify["exit_code"], repr(verify))
        self.assert_terminal_timestamps(verify)
        self.assertIn(SLEEP_START_MARKER, verify["log"], repr(verify))
        self.assertIn(SLEEP_END_MARKER, verify["log"], repr(verify))
        persisted = self.assert_state_persisted()
        self.assertEqual("manual", persisted.get("source"), repr(persisted))

    def test_legacy_state_file_without_source_is_reported_as_manual(self):
        """Vorbedingung: ``proj.verify.json`` eines alten Laufs ohne
        ``source``-Feld (Zustand ``passed``) samt Prüfprotokoll.

        Aktion: ``GET /api/verify?name=proj``.
        Erwartung: Der Altzustand wird als ``manual`` gemeldet; alle
        übrigen Felder (Zustand, Modus, Exit-Code, Zeitstempel, Befehl
        und Log) bleiben unverändert erhalten.
        Fehlerfall: Alte Zustandsdateien werden als ``auto``/leer
        gemeldet oder gar als ``idle`` verworfen.
        """
        record = {
            "run_id": "legacy-run",
            "state": "passed",
            "mode": "full",
            "command": f"echo {LEGACY_MARKER}",
            "started_at": "2026-12-29T10:00:00Z",
            "finished_at": "2026-12-29T10:00:02Z",
            "exit_code": 0,
        }
        self.assertNotIn("source", record)
        self.write_state_file(
            record, f"$ echo {LEGACY_MARKER}\n{LEGACY_MARKER}\n")

        verify = self.get_verify()

        self.assert_verify_shape(verify, mode="full")
        self.assertEqual("manual", verify["source"], repr(verify))
        self.assertEqual("passed", verify["state"], repr(verify))
        self.assertEqual(0, verify["exit_code"], repr(verify))
        self.assertEqual(
            "2026-12-29T10:00:00Z", verify["started_at"], repr(verify))
        self.assertEqual(
            "2026-12-29T10:00:02Z", verify["finished_at"], repr(verify))
        self.assertEqual(
            f"echo {LEGACY_MARKER}", verify["command"], repr(verify))
        self.assertIn(LEGACY_MARKER, verify["log"], repr(verify))

    def test_auto_state_written_by_the_runner_is_reported_unchanged(self):
        """Vorbedingung: ``proj.verify.json`` mit ``source="auto"`` und
        ``mode="full"``, wie sie die automatische Abschlussprüfung des
        Läufers am Laufende schreibt, samt Prüfprotokoll.

        Aktion: ``GET /api/verify?name=proj``.
        Erwartung: Die API meldet denselben Zustand mit ``source="auto"``
        und identischen Werten (Exit-Code 0, Zeitstempel, Befehl, Log) –
        die gemeinsame Anzeigequelle ohne manuellen Zusatzlauf.
        Fehlerfall: Der vom Läufer geschriebene Zustand wird als
        ``manual``/``idle`` gemeldet oder Felder gehen verloren.
        """
        record = {
            "state": "passed",
            "mode": "full",
            "source": "auto",
            "command": f"echo {AUTO_MARKER}",
            "started_at": "2026-12-29T11:00:00Z",
            "finished_at": "2026-12-29T11:00:03Z",
            "exit_code": 0,
        }
        self.write_state_file(
            record,
            f"=== Abschlussprüfung ===\n{AUTO_MARKER}\n# pass 7\n# fail 0\n")

        verify = self.get_verify()

        self.assert_verify_shape(verify, mode="full")
        self.assertEqual("auto", verify["source"], repr(verify))
        self.assertEqual("passed", verify["state"], repr(verify))
        self.assertEqual(0, verify["exit_code"], repr(verify))
        self.assertEqual(
            "2026-12-29T11:00:00Z", verify["started_at"], repr(verify))
        self.assertEqual(
            "2026-12-29T11:00:03Z", verify["finished_at"], repr(verify))
        self.assertEqual(
            f"echo {AUTO_MARKER}", verify["command"], repr(verify))
        self.assertIn(AUTO_MARKER, verify["log"], repr(verify))
        self.assertIn("# pass 7", verify["log"], repr(verify))

    def test_oversized_log_is_truncated_to_its_last_200000_characters(self):
        """Vorbedingung: ``VERIFY_QUICK`` erzeugt mehr als 200000 Zeichen.

        Aktion: ``POST /api/verify`` mit ``mode=quick``, danach
        ``GET /api/verify`` pollen.
        Erwartung: Der Lauf endet als ``passed``; das Log ist auf höchstens
        200000 Zeichen gekürzt, ``log_truncated`` ist gesetzt und das Ende
        des Laufs (Letztmarker) ist noch enthalten.
        Fehlerfall: Das volle, übergroße Prüfprotokoll wird bis in die
        Ausgabe-Register-Polls durchgereicht.
        """
        self.write_project_env(
            quick=(
                "for i in $(seq 1 25000); do echo 0123456789; done; "
                f"echo {TRUNCATED_TAIL_MARKER}"),
            full=f"echo {FULL_FAIL_MARKER}; exit {FAILED_EXIT_CODE}",
        )
        self.post_verify("quick")

        verify = self.wait_for_state("passed")
        self.assert_verify_shape(verify, mode="quick")
        self.assertEqual(0, verify["exit_code"], repr(verify))
        self.assertTrue(
            verify["log_truncated"],
            f"Das übergroße Log ist nicht als gekürzt markiert: "
            f"log_truncated={verify['log_truncated']!r}")
        self.assertLessEqual(
            len(verify["log"]), 200000,
            "Das gekürzte Log überschreitet die Grenze von 200000 Zeichen")
        self.assertTrue(
            verify["log"].endswith(TRUNCATED_TAIL_MARKER + "\n"),
            "Der letzte Abschnitt des übergroßen Logs fehlt nach der "
            f"Kürzung: {verify['log'][-200:]!r}")


if __name__ == "__main__":
    unittest.main()
