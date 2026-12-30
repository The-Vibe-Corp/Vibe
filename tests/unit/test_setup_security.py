"""Sicherheits-Schritt: Sandbox-Zustimmung, Schema-Migration und Web-API.

Alle Prüfungen laufen mit temporärem HOME/VIBE/VIBE_DATA und einem eigenen
vibe-web auf einem freien Port. Es gibt keine Netz-, Modell- oder
Paketmanager-Aufrufe und keine echte Sandbox-Ausführung.

GH-337 ergänzt den globalen Schalter für alle Projekte, die abgeleiteten
Felder ``sandbox_all``/``consent_required`` und den gespeicherten Standard
für neue Projekte; die Domänenfälle ersetzen Projektliste, Plattform und das
Schreiben der Projektdatei.

Aufruf: python3 -m unittest tests.unit.test_setup_security -v
"""

import hashlib
import http.client
import json
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from tests.unit import env_support
from tests.unit.test_setup import (
    NO_TOKEN,
    SECRET_PATTERNS,
    USE_TOKEN,
    _error_code,
    _free_port,
    _is_iso_timestamp,
    _paths,
    _probes,
    _step,
)

REPO = Path(__file__).resolve().parents[2]
SRC = REPO / "src"
WEB = REPO / "bin" / "vibe-web.py"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from vibe import (  # noqa: E402
    vibe_distro,
    vibe_paths,
    vibe_permissions,
    vibe_projects,
    vibe_sandbox,
    vibe_settings,
    vibe_setup,
    vibe_storage,
    vibe_web,
)


def _checksum(payload):
    """Unabhängig vom Modul dieselbe kanonische Prüfsumme berechnen."""
    canonical = json.dumps(
        payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False
    ).encode("utf-8")
    return "sha256:" + hashlib.sha256(canonical).hexdigest()


class ConsentFixture(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        (self.root / "home").mkdir()
        self.paths = _paths(self.root)

    def progress_file(self):
        return Path(vibe_setup.progress_path(self.paths))

    def stored(self):
        return json.loads(self.progress_file().read_text(encoding="utf-8"))

    def assert_valid_checksum(self, stored):
        body = {key: value for key, value in stored.items() if key != "checksum"}
        self.assertEqual(_checksum(body), stored["checksum"])

    def assert_no_secrets(self, text):
        for label, pattern in SECRET_PATTERNS:
            with self.subTest(pattern=label):
                self.assertIsNone(pattern.search(text), text)


class ConsentStorageTest(ConsentFixture):
    """Zustimmung wird mit Zeitstempel gespeichert und kann widerrufen werden."""

    def test_sync_writes_schema_two_without_consent(self):
        vibe_setup.update("sync", paths=self.paths, probes=_probes())

        stored = self.stored()
        self.assertEqual(2, stored["schema"])
        self.assertIsNone(stored["sandbox_consent"])
        self.assert_valid_checksum(stored)

    def test_acknowledge_stores_an_iso_timestamp(self):
        vibe_setup.set_sandbox_consent(True, paths=self.paths)

        stored = self.stored()
        self.assertEqual(2, stored["schema"])
        consent = stored["sandbox_consent"]
        self.assertIsInstance(consent, dict)
        self.assertIn("at", consent)
        self.assertTrue(_is_iso_timestamp(consent["at"]), consent)
        self.assert_valid_checksum(stored)

    def test_revoke_clears_the_timestamp_and_keeps_the_checksum_valid(self):
        vibe_setup.set_sandbox_consent(True, paths=self.paths)
        vibe_setup.set_sandbox_consent(False, paths=self.paths)

        stored = self.stored()
        self.assertIsNone(stored["sandbox_consent"])
        self.assert_valid_checksum(stored)

    def test_consent_survives_a_fresh_state_call(self):
        vibe_setup.set_sandbox_consent(True, paths=self.paths)
        before = self.stored()["sandbox_consent"]

        vibe_setup.state(paths=self.paths, probes=_probes())

        self.assertEqual(before, self.stored()["sandbox_consent"])

    def test_default_paths_argument_uses_the_current_paths(self):
        with mock.patch.object(vibe_paths, "current", return_value=self.paths):
            vibe_setup.set_sandbox_consent(True)

        stored = self.stored()
        self.assertTrue(_is_iso_timestamp(stored["sandbox_consent"]["at"]))
        self.assert_valid_checksum(stored)

    def test_progress_file_still_contains_no_secrets(self):
        vibe_setup.set_sandbox_consent(True, paths=self.paths)

        self.assert_no_secrets(self.progress_file().read_text(encoding="utf-8"))


class SchemaOneMigrationTest(ConsentFixture):
    """Eine Schema-1-Datei bleibt mit ihren Schritten lesbar."""

    def write_schema_one(self):
        body = {
            "schema": 1,
            "steps": {
                "security": {
                    "state": "skipped",
                    "updated": "2020-01-01T00:00:00+00:00",
                },
                "project": {
                    "state": "skipped",
                    "updated": "2020-01-01T00:00:00+00:00",
                },
            },
            "opencode_version": "1.2.3",
            "seen": True,
            "updated": "2020-01-01T00:00:00+00:00",
        }
        payload = {**body, "checksum": _checksum(body)}
        self.progress_file().write_text(
            json.dumps(payload, indent=1, ensure_ascii=False, sort_keys=True) + "\n",
            encoding="utf-8",
        )

    def test_schema_one_keeps_known_steps_and_drops_the_removed_project_step(self):
        self.write_schema_one()

        progress = vibe_setup.load_progress(paths=self.paths)

        self.assertFalse(progress["conflict"])
        # GH-341: ``project`` ist kein Schritt mehr; sein alter Zustand wird
        # beim Laden verworfen. Bekannte Schritte bleiben unverändert lesbar.
        # GH-339: Der Vibe-Agent steht als Pflichtschritt an Position 3.
        self.assertEqual({"security"}, set(progress["steps"]))
        self.assertFalse(progress.get("sandbox_consent"))
        result = vibe_setup.state(paths=self.paths, probes=_probes())
        self.assertEqual("skipped", _step(result, "security")["state"])
        self.assertEqual(
            ["systemcheck", "opencode", "vibe_agent", "security", "workspace",
             "finish"],
            [step["id"] for step in result["steps"]],
        )

    def test_sync_upgrades_schema_one_to_two_without_inventing_consent(self):
        self.write_schema_one()

        vibe_setup.update("sync", paths=self.paths, probes=_probes())

        stored = self.stored()
        self.assertEqual(2, stored["schema"])
        self.assertIsNone(stored["sandbox_consent"])
        self.assertIn("security", stored["steps"])
        self.assert_valid_checksum(stored)


def _call_names(calls):
    """Projektnamen der aufgezeichneten ``sandbox_set``-Aufrufe."""
    return [name for name, _enabled in calls]


class SandboxAllDomainTest(unittest.TestCase):
    """Alle Projekte auf einmal schalten und den Standard merken.

    Die Projektliste, der Plattformzustand und das Schreiben der
    Projektdatei sind ersetzt; geprüft werden Auswahl (vorbereitet, kein
    Demo-Projekt), Zählung, Fehlercodes und die gespeicherte Voreinstellung.
    """

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        (self.root / "home").mkdir()
        self.paths = _paths(self.root)
        Path(self.paths.state).mkdir(parents=True, exist_ok=True)
        self.projects = {
            "alpha": self.make_project("alpha"),
            "beta": self.make_project("beta"),
            "demo-vibe": self.make_demo_project(),
        }
        unprepared = self.root / "fresh"
        (unprepared / ".vibe").mkdir(parents=True)
        self.projects["fresh"] = unprepared

    def make_project(self, name):
        project = self.root / name
        (project / ".vibe").mkdir(parents=True)
        (project / ".vibe" / "project.env").write_text(
            'TYPE=generic\nSANDBOX="off"\n', encoding="utf-8")
        return project

    def make_demo_project(self):
        project = Path(self.paths.demo_project)
        (project / ".vibe").mkdir(parents=True)
        (project / ".vibe" / "project.env").write_text(
            'TYPE=generic\nSANDBOX="on"\n', encoding="utf-8")
        (project / ".vibe" / "demo.json").write_text(
            json.dumps({"demo": True}), encoding="utf-8")
        return project

    def env_bytes(self, name):
        return (self.projects[name] / ".vibe" / "project.env").read_bytes()

    def stored_default(self):
        return vibe_settings.view(self.paths.state)["settings"]["sandbox_default"]

    def install_patches(self, available=True):
        """Ersetzt Projektliste, Plattform und das Schreiben der Projektdatei."""
        calls = []

        def sandbox_set(name, enabled):
            calls.append((name, bool(enabled)))
            return {"enabled": bool(enabled)}

        def platform_state(*_args, **_kwargs):
            return {
                "system": "Linux",
                "wsl": False,
                "available": available,
                "bwrap": "/usr/bin/bwrap" if available else None,
                "state": "linux_bwrap" if available else "linux_no_bwrap",
            }

        for patcher in (
            mock.patch.object(vibe_paths, "current", return_value=self.paths),
            mock.patch.object(vibe_projects, "project_map",
                              return_value=dict(self.projects)),
            mock.patch.object(vibe_permissions, "sandbox_set", side_effect=sandbox_set),
            mock.patch.object(vibe_sandbox, "platform_state", side_effect=platform_state),
        ):
            patcher.start()
            self.addCleanup(patcher.stop)
        return calls

    def test_turning_all_on_switches_prepared_projects_and_skips_the_rest(self):
        calls = self.install_patches()

        result = vibe_setup.set_sandbox_all(True, paths=self.paths)

        self.assertEqual(["alpha", "beta"], sorted(_call_names(calls)))
        self.assertTrue(all(call[1] is True for call in calls), calls)
        self.assertEqual(["alpha", "beta"], sorted(result["applied"]))
        self.assertEqual([], list(result["failed"]))
        self.assertIn("demo-vibe", result["skipped"],
                      "Demo-Projekte werden übersprungen")
        self.assertIn("fresh", result["skipped"],
                      "Unvorbereitete Projekte werden übersprungen")
        self.assertTrue(result["message"])
        self.assertIs(True, self.stored_default())
        self.assertFalse((self.projects["fresh"] / ".vibe" / "project.env").exists(),
                         "Ein unvorbereitetes Projekt darf keine Projektdatei bekommen")

    def test_turning_all_off_switches_projects_off_and_stores_the_default(self):
        calls = self.install_patches()

        result = vibe_setup.set_sandbox_all(False, paths=self.paths)

        self.assertEqual(["alpha", "beta"], sorted(_call_names(calls)))
        self.assertTrue(all(call[1] is False for call in calls), calls)
        self.assertEqual(["alpha", "beta"], sorted(result["applied"]))
        self.assertIs(False, self.stored_default())

    def test_turning_all_on_is_refused_without_an_available_sandbox(self):
        calls = self.install_patches(available=False)
        before = self.env_bytes("alpha")

        with self.assertRaises(vibe_setup.SetupError) as caught:
            vibe_setup.set_sandbox_all(True, paths=self.paths)

        self.assertEqual("sandbox_unavailable", _error_code(caught.exception))
        self.assertEqual([], calls, "Ohne Sandbox darf kein Projekt angefasst werden")
        self.assertEqual(before, self.env_bytes("alpha"),
                         "Ohne Sandbox darf keine Projektdatei geschrieben werden")

    def test_turning_all_off_is_still_possible_without_an_available_sandbox(self):
        calls = self.install_patches(available=False)

        result = vibe_setup.set_sandbox_all(False, paths=self.paths)

        self.assertEqual(["alpha", "beta"], sorted(result["applied"]))
        self.assertEqual(["alpha", "beta"], sorted(_call_names(calls)))

    def test_a_missing_or_non_boolean_switch_is_rejected(self):
        calls = self.install_patches()

        for bad in (None, "on", 1, 0):
            with self.subTest(enabled=bad):
                with self.assertRaises(vibe_setup.SetupError) as caught:
                    vibe_setup.set_sandbox_all(bad, paths=self.paths)
                self.assertEqual("invalid_request", _error_code(caught.exception))

        self.assertEqual([], calls)
        self.assertFalse((Path(self.paths.state) / "settings.json").exists(),
                         "Eine ungültige Anfrage darf den Standard nicht speichern")


class ApplySandboxDefaultTest(unittest.TestCase):
    """Neue Projekte folgen dem gespeicherten Sandbox-Standard.

    Geprüft wird ausschließlich ein temporäres Projekt; der gespeicherte
    Standard liegt im temporären Zustandsordner.
    """

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        (self.root / "home").mkdir()
        self.paths = _paths(self.root)
        Path(self.paths.state).mkdir(parents=True, exist_ok=True)
        patcher = mock.patch.object(vibe_paths, "current", return_value=self.paths)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.project = self.root / "projekt"
        (self.project / ".vibe").mkdir(parents=True)
        self.env_file = self.project / ".vibe" / "project.env"

    def write_env(self, text='TYPE=generic\nSANDBOX="on"\n'):
        self.env_file.write_text(text, encoding="utf-8")

    def save_default(self, value):
        vibe_settings.update(self.paths.state, {"sandbox_default": value})

    def stored_values(self):
        return vibe_storage.read_env_file(str(self.env_file))

    def install_platform(self, available):
        """Simuliert die Plattformlage; der Host hat echtes bubblewrap."""

        def platform_state(*_args, **_kwargs):
            return {
                "system": "Linux",
                "wsl": False,
                "available": available,
                "bwrap": "/usr/bin/bwrap" if available else None,
                "state": "linux_bwrap" if available else "linux_no_bwrap",
            }

        patcher = mock.patch.object(
            vibe_sandbox, "platform_state", side_effect=platform_state)
        patcher.start()
        self.addCleanup(patcher.stop)

    def grant_setup_consent(self):
        vibe_setup.set_sandbox_consent(True, paths=self.paths)

    def test_the_default_sandbox_true_keeps_the_template_value(self):
        self.write_env()
        before = self.env_file.read_bytes()

        changed = vibe_projects.apply_sandbox_default(str(self.project))

        self.assertFalse(changed, "Ohne Abweichung darf nichts geschrieben werden")
        self.assertEqual(before, self.env_file.read_bytes())

    def test_the_default_sandbox_true_does_not_enable_a_disabled_project(self):
        self.write_env('TYPE=generic\nSANDBOX="off"\n')
        before = self.env_file.read_bytes()

        changed = vibe_projects.apply_sandbox_default(str(self.project))

        self.assertFalse(changed)
        self.assertEqual(before, self.env_file.read_bytes(),
                         "Der Standard 'an' darf ein Projekt nicht umschalten")

    def test_the_default_sandbox_false_writes_sandbox_off(self):
        self.write_env()
        self.save_default(False)

        changed = vibe_projects.apply_sandbox_default(str(self.project))

        self.assertTrue(changed, "Die Änderung muss gemeldet werden")
        values = self.stored_values()
        self.assertEqual("off", str(values.get("SANDBOX", "")).lower())
        self.assertEqual("generic", values.get("TYPE"),
                         "Andere Projekteinstellungen bleiben erhalten")

    def test_an_already_disabled_project_is_not_rewritten(self):
        self.write_env('TYPE=generic\nSANDBOX="off"\n')
        self.save_default(False)
        before = self.env_file.read_bytes()

        changed = vibe_projects.apply_sandbox_default(str(self.project))

        self.assertFalse(changed)
        self.assertEqual(before, self.env_file.read_bytes())

    def test_a_project_without_project_env_stays_unprepared(self):
        self.save_default(False)

        changed = vibe_projects.apply_sandbox_default(str(self.project))

        self.assertFalse(changed)
        self.assertFalse(self.env_file.exists(),
                         "Fehlende Projektdateien werden nicht angelegt")

    def test_setup_consent_without_available_sandbox_turns_a_new_project_off(self):
        """Gespeicherte Zustimmung plus nicht verfügbare Sandbox vererbt ``off``.

        Auch wenn der gespeicherte Sandbox-Standard ``true`` bleibt, muss ein
        neues Projekt auf einer Maschine ohne Sandbox startfähig sein.
        """
        self.write_env()
        self.save_default(True)
        self.grant_setup_consent()
        self.install_platform(available=False)

        changed = vibe_projects.apply_sandbox_default(str(self.project))

        self.assertTrue(changed, "Die Vererbung der Zustimmung muss schreiben")
        values = self.stored_values()
        self.assertEqual("off", str(values.get("SANDBOX", "")).lower())
        self.assertEqual("generic", values.get("TYPE"),
                         "Andere Projekteinstellungen bleiben erhalten")

    def test_setup_consent_keeps_template_sandbox_when_sandbox_is_available(self):
        self.write_env()
        before = self.env_file.read_bytes()
        self.save_default(True)
        self.grant_setup_consent()
        self.install_platform(available=True)

        changed = vibe_projects.apply_sandbox_default(str(self.project))

        self.assertFalse(changed)
        self.assertEqual(before, self.env_file.read_bytes(),
                         "Mit verfügbarer Sandbox bleibt der Vorlagenwert an")

    def test_without_setup_consent_an_unavailable_sandbox_keeps_template_value(self):
        self.write_env()
        before = self.env_file.read_bytes()
        self.save_default(True)
        self.install_platform(available=False)

        changed = vibe_projects.apply_sandbox_default(str(self.project))

        self.assertFalse(changed)
        self.assertEqual(before, self.env_file.read_bytes(),
                         "Ohne Zustimmung darf die Plattformlage allein "
                         "nichts umschalten")

    def test_setup_consent_without_available_sandbox_never_creates_project_env(self):
        self.save_default(True)
        self.grant_setup_consent()
        self.install_platform(available=False)

        changed = vibe_projects.apply_sandbox_default(str(self.project))

        self.assertFalse(changed)
        self.assertFalse(self.env_file.exists(),
                         "Fehlende Projektdateien werden auch im "
                         "Zustimmungszweig nicht angelegt")

    def test_setup_consent_without_available_sandbox_leaves_demo_untouched(self):
        demo = Path(self.paths.demo_project)
        (demo / ".vibe").mkdir(parents=True, exist_ok=True)
        (demo / ".vibe" / "demo.json").write_text(
            json.dumps({"demo": True}), encoding="utf-8")
        demo_env = demo / ".vibe" / "project.env"
        demo_env.write_text('TYPE=generic\nSANDBOX="on"\n', encoding="utf-8")
        before = demo_env.read_bytes()
        self.save_default(True)
        self.grant_setup_consent()
        self.install_platform(available=False)

        changed = vibe_projects.apply_sandbox_default(str(demo))

        self.assertFalse(changed)
        self.assertEqual(before, demo_env.read_bytes(),
                         "Demo-Projekte bleiben auch im Zustimmungszweig "
                         "unangetastet")


class SecurityProbeContractTest(unittest.TestCase):
    """GH-494: Der Security-Probe unterscheidet nicht-verfügbar von bestätigt.

    Plattformzustand und gespeicherte Zustimmung sind ersetzt; keine echte
    Sandbox-Ausführung. Geprüft wird der exakte Backend-Vertrag (Code,
    Meldung, Hinweis, Parameter), weil Finish und Kopfzeile darauf aufbauen.
    """

    def _probe(self, available, consent):
        paths = type("P", (), {"state": "/unused"})()
        with mock.patch.object(
                vibe_setup, "load_progress",
                return_value={"sandbox_consent": consent}), \
            mock.patch.object(
                vibe_sandbox, "platform_state",
                return_value={
                    "state": "linux_bwrap" if available else "linux_no_bwrap",
                    "available": available,
                }), \
            mock.patch.object(vibe_projects, "projects",
                              return_value=["proj"]), \
            mock.patch.object(vibe_permissions, "sandbox_status",
                              return_value={"enabled": False}):
            return vibe_setup._security_probe(paths)

    def test_unavailable_without_consent_names_prerequisites_and_contact_path(self):
        probe = self._probe(available=False, consent=None)

        self.assertEqual("waiting", probe["state"], probe)
        self.assertEqual("security_no_sandbox", probe["code"], probe)
        self.assertEqual(
            "Auf diesem System ist keine Sandbox verfügbar.",
            probe["message"])
        self.assertEqual(
            "Die Sandbox braucht das Paket bubblewrap und Adminrechte "
            "(sudo). Lass bubblewrap von einer Administratorin, einem "
            "Administrator oder eurer IT installieren oder bestätige den "
            "Betrieb ohne Sandbox.",
            probe["hint"])
        self.assertEqual("linux_no_bwrap", probe["params"]["state"], probe)
        self.assertIs(False, probe["params"]["available"], probe)

    def test_unavailable_with_consent_keeps_the_unavailable_status(self):
        probe = self._probe(
            available=False, consent="2026-01-01T00:00:00Z")

        self.assertEqual("done", probe["state"], probe)
        self.assertEqual("security_unavailable_acknowledged",
                         probe["code"], probe)
        self.assertEqual(
            "Sandbox nicht verfügbar: Agenten laufen ohne Schreibgrenze; "
            "die Zustimmung ist gespeichert.",
            probe["message"])
        self.assertEqual("", probe["hint"], probe)
        self.assertEqual("linux_no_bwrap", probe["params"]["state"], probe)
        self.assertIs(False, probe["params"]["available"], probe)

    def test_available_with_consent_keeps_the_acknowledged_wording(self):
        probe = self._probe(
            available=True, consent="2026-01-01T00:00:00Z")

        self.assertEqual("done", probe["state"], probe)
        self.assertEqual("security_acknowledged", probe["code"], probe)
        self.assertEqual(
            "Agenten laufen ohne Sandbox; die Zustimmung ist gespeichert.",
            probe["message"])
        self.assertEqual("", probe["hint"], probe)
        self.assertIs(True, probe["params"]["available"], probe)


class SecurityPlatformSudoTest(unittest.TestCase):
    """Die Sicherheits-Ansicht meldet die sudo-Verfügbarkeit der Distro-Erkennung.

    ``platform.sudo`` in GET/POST ``/api/setup/security`` ist der boolesche
    Wert von ``vibe_distro.sudo_available()``; die UI entscheidet daran, ob
    der bubblewrap-Installationsbefehl Administratorrechte braucht oder ob
    das Konto gar keine hat.
    """

    def _view(self, sudo_value):
        platform = {
            "system": "Linux",
            "wsl": False,
            "available": True,
            "bwrap": "/usr/bin/bwrap",
            "state": "linux_bwrap",
        }
        handler = object.__new__(vibe_web.H)
        with mock.patch.object(vibe_sandbox, "platform_state",
                               return_value=dict(platform)), \
            mock.patch.object(vibe_distro, "detect", return_value="fedora"), \
            mock.patch.object(vibe_distro, "sudo_available",
                              return_value=sudo_value), \
            mock.patch.object(vibe_setup, "load_progress",
                              return_value={"sandbox_consent": None}), \
            mock.patch.object(vibe_projects, "projects", return_value=[]):
            return handler._setup_security_view()

    def test_setup_security_view_reports_sudo_availability(self):
        for sudo_value in (True, False):
            with self.subTest(sudo=sudo_value):
                view = self._view(sudo_value)

                self.assertIs(sudo_value, view["platform"]["sudo"])


class SecurityApiServerCase(unittest.TestCase):
    """Echtes vibe-web auf eigenem Port, isoliertem VIBE und Token."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        cls.root = Path(cls.tmp.name)
        cls.home = cls.root / "home"
        (cls.home / ".config" / "opencode" / "agents").mkdir(parents=True)
        cls.toolchain = cls.root / "_toolchain"
        cls.toolchain.mkdir()
        cls.runtime = cls.root / "_logs"
        cls.runtime.mkdir()
        cls.data = cls.root / "_data"
        cls.data.mkdir()
        cls.port = _free_port()
        env = env_support.isolated_environ(
            VIBE=str(cls.root),
            VIBE_NO_CONTAINER="1",
            VIBE_UI_PORT=str(cls.port),
            VIBE_INSTALL=str(cls.toolchain),
            VIBE_STATE=str(cls.toolchain),
            VIBE_RUNTIME=str(cls.runtime),
            VIBE_DATA=str(cls.data),
            VIBE_AGENTS_DIR=str(cls.home / ".config" / "opencode" / "agents"),
            VIBE_CONFIG_FILE=str(cls.home / ".config" / "vibe" / "config.json"),
            VIBE_STORAGE_LOCK_DIR=str(cls.root / "locks"),
            VIBE_BWRAP=None,
            HOME=str(cls.home),
            PYTHONDONTWRITEBYTECODE="1",
        )
        cls.adjust_env(env)
        cls.log_path = cls.root / "server.log"
        cls.log_file = open(cls.log_path, "w", encoding="utf-8")
        cls.proc = subprocess.Popen(
            [sys.executable, str(WEB)],
            env=env,
            stdout=cls.log_file,
            stderr=subprocess.STDOUT,
            text=True,
        )
        token_file = cls.runtime / "web.token"
        deadline = time.time() + 30
        while time.time() < deadline:
            if token_file.exists():
                try:
                    with socket.create_connection(("127.0.0.1", cls.port), timeout=0.5):
                        break
                except OSError:
                    pass
            if cls.proc.poll() is not None:
                raise AssertionError("vibe-web vorzeitig beendet: " + cls.server_log())
            time.sleep(0.05)
        else:
            raise AssertionError("vibe-web nicht erreichbar: " + cls.server_log())
        cls.token = token_file.read_text(encoding="utf-8").strip()

    @classmethod
    def server_log(cls):
        try:
            return cls.log_path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            return ""

    @classmethod
    def adjust_env(cls, env):
        """Unterklassen steuern die Serverumgebung (z. B. ohne bubblewrap)."""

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
        cls.tmp.cleanup()

    def setUp(self):
        (self.data / "setup.json").unlink(missing_ok=True)

    def request(self, method, path, body=None, token=USE_TOKEN, headers=None):
        if token is USE_TOKEN:
            token = self.token
        final_headers = {"Host": "127.0.0.1:" + str(self.port)}
        if token is not NO_TOKEN:
            final_headers["X-Token"] = token
        data = None
        if body is not None:
            data = json.dumps(body, ensure_ascii=False).encode("utf-8")
            final_headers["Content-Type"] = "application/json"
            final_headers["Origin"] = "http://127.0.0.1:" + str(self.port)
            final_headers["Sec-Fetch-Site"] = "same-origin"
        if headers:
            final_headers.update(headers)
        connection = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        try:
            connection.request(method, path, body=data, headers=final_headers)
            response = connection.getresponse()
            return response.status, response.read().decode("utf-8", "replace")
        finally:
            connection.close()

    def security_view(self):
        """Aktuelle Antwort von ``GET /api/setup/security``."""
        status, body = self.request("GET", "/api/setup/security")
        self.assertEqual(200, status, body)
        return json.loads(body)

    def wait_for_project(self, name, timeout=15):
        """Wartet, bis der Server ein vorbereitetes Projekt meldet (2-s-Cache)."""
        deadline = time.time() + timeout
        while time.time() < deadline:
            for project in self.security_view()["projects"]:
                if project.get("name") == name and project.get("prepared"):
                    return project
            time.sleep(0.2)
        self.fail("Projekt nicht als vorbereitet erkannt: " + name)


class SecurityApiTest(SecurityApiServerCase):
    """Der Sicherheits-Endpunkt meldet und schaltet den Sandbox-Zustand."""

    def test_get_security_requires_token(self):
        status, body = self.request("GET", "/api/setup/security", token=NO_TOKEN)

        self.assertEqual(403, status, body)
        self.assertEqual("unauthorized", json.loads(body)["error"]["code"])

    def test_post_security_requires_token(self):
        status, body = self.request(
            "POST", "/api/setup/security", {"action": "acknowledge"}, token=NO_TOKEN
        )

        self.assertEqual(403, status, body)
        self.assertEqual("unauthorized", json.loads(body)["error"]["code"])

    def test_get_security_returns_the_contract_shape(self):
        status, body = self.request("GET", "/api/setup/security")

        self.assertEqual(200, status, body)
        data = json.loads(body)
        for key in ("ok", "platform", "consent", "projects", "sandbox_all",
                    "consent_required"):
            self.assertIn(key, data)
        self.assertIsInstance(data["platform"], dict)
        self.assertTrue({"state", "available", "distro", "command", "sudo"}
                        <= set(data["platform"]), data["platform"])
        self.assertIsInstance(data["platform"]["sudo"], bool)
        self.assertIsInstance(data["platform"]["distro"], str)
        self.assertIsInstance(data["platform"]["command"], str)
        if data["platform"]["state"] == "linux_no_bwrap":
            self.assertTrue(data["platform"]["command"],
                            "Linux ohne bubblewrap braucht einen kopierbaren Befehl")
        else:
            self.assertEqual("", data["platform"]["command"],
                             "Ohne Installationsbedarf bleibt der Befehl leer")
        self.assertTrue({"given", "at"} <= set(data["consent"]))
        self.assertIsInstance(data["projects"], list)
        for project in data["projects"]:
            self.assertTrue({"name", "path", "sandbox", "prepared", "demo"}
                            <= set(project), project)
            self.assertIsInstance(project["sandbox"], dict)
            self.assertIsInstance(project["prepared"], bool)
            self.assertIsInstance(project["demo"], bool)
        sandbox_all = data["sandbox_all"]
        self.assertTrue({"enabled", "total", "on"} <= set(sandbox_all), sandbox_all)
        self.assertIsInstance(sandbox_all["enabled"], bool)
        self.assertIsInstance(sandbox_all["total"], int)
        self.assertIsInstance(sandbox_all["on"], int)
        self.assertIsInstance(data["consent_required"], bool)

    def test_get_security_counts_prepared_non_demo_projects_consistently(self):
        data = self.security_view()

        eligible = [project for project in data["projects"]
                    if project["prepared"] and not project["demo"]]
        enabled = [project for project in eligible if project["sandbox"]["enabled"]]
        available = data["platform"]["available"]

        self.assertEqual(
            len(eligible), data["sandbox_all"]["total"],
            "total zählt nur vorbereitete Nicht-Demo-Projekte: " + repr(data["projects"]))
        self.assertEqual(len(enabled), data["sandbox_all"]["on"])
        self.assertEqual(
            available and bool(eligible) and len(enabled) == len(eligible),
            data["sandbox_all"]["enabled"],
            "enabled verlangt Plattform, Projekte und alle eingeschaltet")
        self.assertEqual(
            not (available and (not eligible or len(enabled) == len(eligible))),
            data["consent_required"],
            "Zustimmung ist nur entbehrlich, wenn alle Projekte geschützt sind")

    def test_acknowledge_then_revoke_round_trip(self):
        status, body = self.request("POST", "/api/setup/security", {"action": "acknowledge"})
        self.assertEqual(200, status, body)
        self.assertIsInstance(json.loads(body)["platform"]["sudo"], bool)

        status, body = self.request("GET", "/api/setup/security")
        self.assertEqual(200, status, body)
        consent = json.loads(body)["consent"]
        self.assertTrue(consent["given"], consent)
        self.assertTrue(_is_iso_timestamp(consent["at"]), consent)

        status, body = self.request("POST", "/api/setup/security", {"action": "revoke"})
        self.assertEqual(200, status, body)
        status, body = self.request("GET", "/api/setup/security")
        self.assertEqual(200, status, body)
        consent = json.loads(body)["consent"]
        self.assertFalse(consent["given"], consent)
        self.assertIsNone(consent["at"], consent)

    def test_post_security_rejects_an_unknown_action_with_a_stable_code(self):
        status, body = self.request("POST", "/api/setup/security", {"action": "gibtsnicht"})

        self.assertEqual(400, status, body)
        error = json.loads(body)["error"]
        self.assertEqual("unknown_action", error["code"])
        self.assertTrue(error["message"])

    def test_post_security_rejects_a_foreign_origin(self):
        status, body = self.request(
            "POST", "/api/setup/security", {"action": "acknowledge"},
            headers={"Origin": "https://example.invalid"},
        )

        self.assertEqual(403, status, body)
        self.assertEqual("forbidden_origin", json.loads(body)["error"]["code"])

    def test_post_security_rejects_a_foreign_host(self):
        status, body = self.request(
            "POST", "/api/setup/security", {"action": "acknowledge"},
            headers={"Host": "example.invalid"},
        )

        self.assertEqual(403, status, body)
        self.assertEqual("forbidden_host", json.loads(body)["error"]["code"])

    def test_acknowledge_writes_no_secrets_to_the_progress_file(self):
        status, body = self.request("POST", "/api/setup/security", {"action": "acknowledge"})
        self.assertEqual(200, status, body)

        target = self.data / "setup.json"
        self.assertTrue(target.exists())
        stored = json.loads(target.read_text(encoding="utf-8"))
        self.assertEqual(2, stored["schema"])
        self.assertTrue(_is_iso_timestamp(stored["sandbox_consent"]["at"]))
        for label, pattern in SECRET_PATTERNS:
            with self.subTest(pattern=label):
                self.assertIsNone(pattern.search(target.read_text(encoding="utf-8")))

    def test_post_sandbox_all_rejects_a_missing_or_non_boolean_enabled(self):
        for body in (
            {"action": "sandbox_all"},
            {"action": "sandbox_all", "enabled": "on"},
            {"action": "sandbox_all", "enabled": 1},
        ):
            with self.subTest(body=body):
                status, text = self.request("POST", "/api/setup/security", body)

                self.assertEqual(400, status, text)
                self.assertEqual("invalid_request", json.loads(text)["error"]["code"])

    def test_post_sandbox_all_switches_every_prepared_project(self):
        data = self.security_view()
        if not data["platform"]["available"]:
            self.skipTest(
                "Ohne bubblewrap ist das Einschalten gesperrt; der 409-Fall deckt "
                "diesen Zweig ab")
        project = self.root / "sandboxall-proj"
        (project / ".vibe").mkdir(parents=True)
        env_file = project / ".vibe" / "project.env"
        env_file.write_text('TYPE=generic\nSANDBOX="off"\n', encoding="utf-8")
        self.addCleanup(shutil.rmtree, project, True)
        self.addCleanup(lambda: (self.toolchain / "settings.json").unlink(missing_ok=True))
        self.wait_for_project("sandboxall-proj")

        status, text = self.request(
            "POST", "/api/setup/security", {"action": "sandbox_all", "enabled": True})

        self.assertEqual(200, status, text)
        answer = json.loads(text)
        for key in ("ok", "platform", "consent", "projects", "sandbox_all",
                    "consent_required", "applied", "skipped", "failed", "message"):
            self.assertIn(key, answer, "Die Antwort muss die volle Sicht enthalten")
        self.assertIn("sandboxall-proj", answer["applied"])
        self.assertEqual([], list(answer["failed"]))
        self.assertIsInstance(answer["skipped"], list)
        self.assertTrue(answer["message"])
        self.assertEqual("on", str(
            vibe_storage.read_env_file(str(env_file)).get("SANDBOX", "")).lower())
        self.assertEqual(answer["sandbox_all"]["total"], answer["sandbox_all"]["on"])
        self.assertTrue(answer["sandbox_all"]["enabled"])
        self.assertFalse(answer["consent_required"],
                         "Sind alle Projekte geschützt, entfällt die Zustimmung")
        self.assertIs(True, vibe_settings.view(str(self.toolchain))["settings"]
                      ["sandbox_default"])

        status, text = self.request(
            "POST", "/api/setup/security", {"action": "sandbox_all", "enabled": False})

        self.assertEqual(200, status, text)
        answer = json.loads(text)
        self.assertIn("sandboxall-proj", answer["applied"])
        self.assertEqual("off", str(
            vibe_storage.read_env_file(str(env_file)).get("SANDBOX", "")).lower())
        self.assertFalse(answer["sandbox_all"]["enabled"])
        self.assertIs(False, vibe_settings.view(str(self.toolchain))["settings"]
                      ["sandbox_default"])


class SecurityUnavailableApiTest(SecurityApiServerCase):
    """Ohne bubblewrap verweigert die API das globale Einschalten.

    Der Server startet mit leerem ``PATH``; ``shutil.which`` findet damit kein
    bubblewrap. Der Prozess selbst startet über ``sys.executable`` und braucht
    den Suchpfad nicht.
    """

    @classmethod
    def adjust_env(cls, env):
        empty = Path(env["VIBE"]) / "_empty-bin"
        empty.mkdir(exist_ok=True)
        env["PATH"] = str(empty)

    def test_get_security_reports_the_sandbox_as_unavailable(self):
        data = self.security_view()

        self.assertFalse(data["platform"]["available"])
        self.assertIsInstance(data["platform"]["sudo"], bool)
        self.assertIsInstance(data["platform"]["command"], str)
        self.assertTrue(data["consent_required"],
                        "Ohne Sandbox bleibt die Zustimmung Pflicht")

    def test_post_sandbox_all_on_is_refused_and_writes_no_project_file(self):
        project = self.root / "sandboxall-refused"
        (project / ".vibe").mkdir(parents=True)
        env_file = project / ".vibe" / "project.env"
        env_file.write_text('TYPE=generic\nSANDBOX="off"\n', encoding="utf-8")
        self.addCleanup(shutil.rmtree, project, True)
        before = env_file.read_bytes()
        self.wait_for_project("sandboxall-refused")

        status, text = self.request(
            "POST", "/api/setup/security", {"action": "sandbox_all", "enabled": True})

        self.assertEqual(409, status, text)
        self.assertEqual("sandbox_unavailable", json.loads(text)["error"]["code"])
        self.assertEqual(before, env_file.read_bytes(),
                         "Eine abgelehnte Anfrage darf keine Projektdatei schreiben")


if __name__ == "__main__":
    unittest.main()
