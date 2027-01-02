"""Einstellungen: Profile, Standardmodelle, Modelle, globale AGENTS.md und Neustart.

Aufruf: python3 -m unittest tests.unit.test_settings -v
"""


# ===========================================================================
# Unabhängige Unit-Abnahme (Backend-Teil): Settings-Backend-Verträge
# ===========================================================================

import base64
import datetime
import http.client
import importlib.machinery
import importlib.util
import json
import os
import re
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

from tests.unit import env_support
from tests.unit.package_support import load_cli_surface, pin_current_paths
from tests.unit.fixture_support import cleanup_temporary

REPO = Path(__file__).resolve().parents[2]
SRC = REPO / "src"
PKG = SRC / "vibe"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))
WEB = PKG / "vibe_web.py"
CLI = REPO / "bin" / "vibe"

USE_TOKEN = object()

# Instanzbeschreibende Variablen, die niemals in Testprozesse vererbt werden.
# Ergänzend zu tests/unit/env_support.py: Die globale AGENTS.md darf nicht aus
# der Läuferumgebung umgeleitet sein; ein evtl. gesetztes Restart-Flag sowie
# Sandbox-/Tmux-Umgebung dürfen den Testserver nicht beeinflussen.
ISOLATED_ENV = (
    "VIBE",
    "VIBE_NO_CONTAINER",
    "HOME",
    "VIBE_PROFILE",
    "VIBE_INSTALL",
    "VIBE_RUNTIME",
    "VIBE_STATE",
    "VIBE_AGENTS_DIR",
    "VIBE_CONFIG_FILE",
    "VIBE_CONFIG_DIR",
    "VIBE_UI_PORT",
    "VIBE_OPENCODE_PORT",
    "VIBE_UI_BIND",
    "VIBE_CONTAINER",
    "VIBE_HARNESS",
    "XDG_CONFIG_HOME",
    "VIBE_GLOBAL_AGENTS",
    "VIBE_WEB_KEEP_TOKEN",
    "VIBE_SANDBOX_ACTIVE",
    "TMUX",
    "TMUX_PANE",
)

STUB_MODELS = ["opencode/test-modell", "opencode/vibe-modell", "opencode/neu"]

# Vier Modelle: ein vollständiger Katalogeintrag, einer mit unbekanntem Preis,
# einer mit veraltetem Preis und einer ganz ohne Katalogeintrag.
ENRICHED_MODELS = STUB_MODELS + ["opencode/veraltet"]

# Lokaler Testkatalog unter <install>/models.json. Bewusst gemischte Datenlage,
# damit der Refresh echte Angaben, unbekannte/veraltete Werte und einen
# fehlenden Eintrag unterscheidbar melden muss.
SEED_CATALOG = {
    "schema": 2,
    "version": "2026-11-27.1",
    "stand": "2026-11-27",
    "waehrung": "USD",
    "einheit": "1 Mio. Tokens",
    "hinweis": "Testkatalog für die Modelldetail-Abnahme.",
    "quellen": [
        {"name": "opencode models", "datum": "2026-11-27",
         "zweck": "Modell-IDs"},
        {"name": "models.dev API", "datum": "2026-11-27",
         "zweck": "Fakten und Preise"},
    ],
    "modelle": [
        {
            "id": "opencode/vibe-modell",
            "name": "Vibe Modell",
            "anbieter": "OpenCode Zen",
            "id_status": "bestaetigt",
            "id_beleg": {"quelle": "opencode models", "datum": "2026-11-27"},
            "preis": {
                "status": "bekannt", "waehrung": "USD",
                "einheit": "1 Mio. Tokens", "stand": "2026-11-27",
                "quelle": "models.dev API",
                "tarife": {"eingabe": 0.15, "ausgabe": 0.5, "cache_lesen": 0.03},
            },
            "fakten": {
                "kontext": {"wert": "200.000 Token", "art": "fakt",
                            "quelle": "models.dev API",
                            "datum": "2026-11-27"},
            },
            "einschaetzungen": {
                "tempo": {"wert": "schnell", "art": "einschaetzung",
                          "quelle": "Altkatalog", "datum": "2026-11-27"},
            },
        },
        {
            "id": "opencode/test-modell",
            "name": "Test Modell",
            "anbieter": "OpenCode Zen",
            "id_status": "bestaetigt",
            "id_beleg": {"quelle": "opencode models", "datum": "2026-11-27"},
            "preis": {"status": "unbekannt", "grund": "kein belegter Preis"},
            "fakten": {},
            "einschaetzungen": {},
        },
        {
            "id": "opencode/veraltet",
            "name": "Veraltetes Modell",
            "anbieter": "OpenCode Zen",
            "id_status": "bestaetigt",
            "id_beleg": {"quelle": "opencode models", "datum": "2026-11-27"},
            "preis": {
                "status": "bekannt", "waehrung": "USD",
                "einheit": "1 Mio. Tokens", "stand": "2020-01-01",
                "quelle": "models.dev API",
                "tarife": {"eingabe": 0.15, "ausgabe": 0.5},
            },
            "fakten": {},
            "einschaetzungen": {},
        },
    ],
}

# Fake-opencode mit Aufrufzähler: Jede Ausführung (Probe und models) wird
# protokolliert, damit der Cache-Nutzen von GET /api/agents beweisbar ist.
FAKE_OPENCODE_COUNTING = """#!/usr/bin/env bash
printf 'x\\n' >> {counter}
case "$1" in
  --version)
    printf 'opencode 2.1.4\\n'
    exit 0
    ;;
  models)
    printf '{models}\\n'
    exit 0
    ;;
esac
exit 2
""".replace("{models}", "\n".join(STUB_MODELS))

# Zählender Fake-opencode mit einem zusätzlichen Harness-Modell ohne Katalogeintrag.
FAKE_OPENCODE_ENRICHED = FAKE_OPENCODE_COUNTING.replace(
    "\n".join(STUB_MODELS), "\n".join(ENRICHED_MODELS))

# Fake-opencode mit unterstützter Version, aber fehlgeschlagenem Modellaufruf.
FAKE_OPENCODE_BROKEN = """#!/usr/bin/env bash
case "$1" in
  --version)
    printf 'opencode 2.1.4\\n'
    exit 0
    ;;
  models)
    printf 'opencode: kein Anbieter verbunden\\n' >&2
    exit 1
    ;;
esac
exit 2
"""


def free_port():
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def wait_for_port(port, timeout=25.0):
    """Wartet, bis der Loopback-Port eine Verbindung annimmt."""
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            with socket.create_connection(("127.0.0.1", port), timeout=0.5):
                return True
        except OSError:
            time.sleep(0.1)
    return False


def agent_text(model=None):
    """Gültige Agentendatei mit optionaler Modellzeile."""
    lines = ["---", "description: Testrolle", "mode: subagent"]
    if model:
        lines.append("model: " + model)
    lines.extend(["---", "", "Testprompt."])
    return "\n".join(lines) + "\n"


def _find_values(obj, key):
    """Liefert alle Werte zu ``key`` anywhere in einer verschachtelten Ansicht."""
    found = []
    if isinstance(obj, dict):
        for name, value in obj.items():
            if name == key:
                found.append(value)
            found.extend(_find_values(value, key))
    elif isinstance(obj, list):
        for item in obj:
            found.extend(_find_values(item, key))
    return found


def load_vibe_cli(root, home, state, agents_dir, testcase=None):
    """Lädt bin/vibe als In-Prozess-Modul mit isoliertem VIBE/HOME.

    ``vibe_paths.current()`` löst die Pfade erst beim Aufruf auf; nach dem
    Verlassen des isolierten Umgebungsblocks würde es sonst die
    Läuferumgebung sehen. ``pin_current_paths`` hält die Aufrufe für die
    Testdauer auf den hier aufgelösten Pfaden.
    """
    with env_support.isolated_process_environment(
        VIBE=str(root),
        VIBE_NO_CONTAINER="1",
        HOME=str(home),
        VIBE_RUNTIME=str(root / "_logs"),
        VIBE_STATE=str(state),
        VIBE_AGENTS_DIR=str(agents_dir),
        VIBE_CONFIG_FILE=str(home / ".config" / "vibe" / "config.json"),
        VIBE_STORAGE_LOCK_DIR=str(root / "locks"),
        VIBE_GLOBAL_AGENTS=None,
        VIBE_WEB_KEEP_TOKEN=None,
    ):
        module = load_cli_surface(CLI, "vibe_gh57_under_test")
        if testcase is not None:
            pin_current_paths(testcase, module)
    return module


def load_web_module(runtime_dir):
    """Lädt bin/vibe-web.py als In-Prozess-Modul (Import bleibt nebenwirkungsfrei)."""
    root = Path(runtime_dir).parent
    home = root / "home"
    with env_support.isolated_process_environment(
        VIBE=str(root),
        VIBE_NO_CONTAINER="1",
        HOME=str(home),
        VIBE_RUNTIME=str(runtime_dir),
        VIBE_STATE=str(root / "_toolchain"),
        VIBE_AGENTS_DIR=str(home / ".config" / "opencode" / "agents"),
        VIBE_CONFIG_FILE=str(home / ".config" / "vibe" / "config.json"),
        VIBE_GLOBAL_AGENTS=None,
        VIBE_WEB_KEEP_TOKEN=None,
    ):
        loader = importlib.machinery.SourceFileLoader(
            "vibe_gh57_web_under_test", str(WEB))
        spec = importlib.util.spec_from_loader(loader.name, loader)
        module = importlib.util.module_from_spec(spec)
        loader.exec_module(module)
        # ``resolve`` statt ``current``: Eine bereits aktive Bindung aus einem
        # früheren CLI-Load würde sonst die Pfade dieses Blocks verdecken.
        module.test_paths = module.vibe_paths.resolve(environ=dict(os.environ))
    return module


# ---------------------------------------------------------------------------
# Dashboard-Fixture (Muster test_f34_backend.DashboardFixture + Fake-opencode)
# ---------------------------------------------------------------------------

class Gh57Dashboard(unittest.TestCase):
    """Startet das echte Dashboard als eigenen Prozess auf Loopback.

    Unterklassen wählen den Fake-opencode (``FAKE_SCRIPT``) und eine
    optionale ``ui.json`` (``UI_JSON``); jeder Test startet mit
    bereinigtem Zustand.
    """

    FAKE_SCRIPT = FAKE_OPENCODE_COUNTING
    UI_JSON = None

    @classmethod
    def setUpClass(cls):
        cls.start_server()

    @classmethod
    def start_server(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.root = Path(cls.tmp.name)
        cls.project = cls.root / "proj"
        (cls.project / ".vibe").mkdir(parents=True)
        (cls.project / ".vibe" / "project.env").write_text(
            "TYPE=generic\n", encoding="utf-8")
        (cls.project / "FEEDBACK.md").write_text("# FEEDBACK\n", encoding="utf-8")
        cls.home = cls.root / "home"
        cls.agents = cls.home / ".config" / "opencode" / "agents"
        cls.agents.mkdir(parents=True)
        cls.toolchain = cls.root / "_toolchain"
        cls.toolchain.mkdir()
        cls.log_dir = cls.root / "_logs"
        cls.log_dir.mkdir()
        cls.state = cls.toolchain
        cls.fake_bin = cls.root / "fakebin"
        cls.fake_bin.mkdir()
        cls.counter_file = cls.state / "models-stub-aufrufe.log"
        fake = cls.fake_bin / "opencode"
        fake.write_text(
            cls.FAKE_SCRIPT.replace("{counter}", str(cls.counter_file)),
            encoding="utf-8")
        fake.chmod(0o755)
        cls.port = free_port()
        if cls.UI_JSON is not None:
            (cls.state / "ui.json").write_text(
                json.dumps(cls.UI_JSON), encoding="utf-8")
        env = os.environ.copy()
        env["PYTHONPATH"] = str(SRC)
        for key in ISOLATED_ENV:
            env.pop(key, None)
        env.update({
            "VIBE": str(cls.root),
            "VIBE_NO_CONTAINER": "1",
            "VIBE_UI_PORT": str(cls.port),
            "HOME": str(cls.home),
            "VIBE_STATE": str(cls.state),
            "VIBE_INSTALL": str(cls.toolchain),
            "VIBE_RUNTIME": str(cls.log_dir),
            "VIBE_AGENTS_DIR": str(cls.agents),
            "VIBE_CONFIG_FILE": str(
                cls.home / ".config" / "vibe" / "config.json"),
            "PATH": str(cls.fake_bin) + os.pathsep + env.get("PATH", ""),
        })
        cls.log_path = cls.root / "server.log"
        cls.log_file = open(cls.log_path, "w", encoding="utf-8")
        cls.proc = subprocess.Popen(
            [sys.executable, str(WEB)],
            env=env,
            stdout=cls.log_file,
            stderr=subprocess.STDOUT,
            text=True,
        )
        token_file = cls.log_dir / "web.token"
        deadline = time.time() + 25
        while time.time() < deadline:
            if cls.proc.poll() is not None:
                raise AssertionError(
                    "vibe-web wurde vorzeitig beendet: " + cls.server_log())
            if token_file.exists():
                try:
                    with socket.create_connection(
                            ("127.0.0.1", cls.port), timeout=0.5):
                        break
                except OSError:
                    pass
            time.sleep(0.05)
        else:
            raise AssertionError(
                "vibe-web ist nicht erreichbar: " + cls.server_log())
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

    def setUp(self):
        """Jeder Fall startet mit bereinigtem Zustand (unabhängige Tests)."""
        (self.state / "models-cache.json").unlink(missing_ok=True)
        self.counter_file.unlink(missing_ok=True)
        for folder in ("profile-backups", "global-agents-backups"):
            backup_dir = self.state / folder
            if backup_dir.exists():
                for item in backup_dir.iterdir():
                    item.unlink()
                backup_dir.rmdir()
        (self.state / "profiles.json").unlink(missing_ok=True)
        (self.home / ".config" / "opencode" / "AGENTS.md").unlink(
            missing_ok=True)

    def request(self, method, path, body=None, token=USE_TOKEN, port=None):
        """HTTP-Anfrage; Standard mit Token und Loopback-Host."""
        if token is USE_TOKEN:
            token = self.token
        port = self.port if port is None else port
        if body is not None:
            body = json.dumps(body, ensure_ascii=False).encode("utf-8")
        headers = {"Host": f"127.0.0.1:{port}"}
        if token is not None:
            headers["X-Token"] = token
        if body is not None:
            headers["Content-Type"] = "application/json"
        connection = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
        try:
            connection.request(method, path, body=body, headers=headers)
            response = connection.getresponse()
            text = response.read().decode("utf-8", "replace")
            return response.status, text, dict(response.getheaders())
        finally:
            connection.close()

    def post(self, path, body, token=USE_TOKEN, port=None):
        """POST mit Token und Same-Origin-Kontext (Muster AP13/F34)."""
        status, text, _headers = self.request(
            "POST", path, body=body, token=token, port=port)
        return status, json.loads(text)

    def get_json(self, path, token=USE_TOKEN, port=None):
        status, text, _headers = self.request(
            "GET", path, token=token, port=port)
        self.assertEqual(
            200, status, "GET " + path + " lieferte HTTP " + str(status)
            + ": " + text)
        return json.loads(text)

    def write_profiles(self, data):
        (self.state / "profiles.json").write_text(
            json.dumps(data, ensure_ascii=False), encoding="utf-8")

    def backup_names(self, folder):
        directory = self.state / folder
        if not directory.is_dir():
            return []
        return sorted(item.name for item in directory.iterdir() if item.is_file())

    def stub_calls(self):
        if not self.counter_file.exists():
            return 0
        return len(self.counter_file.read_text(encoding="utf-8").splitlines())

    def assert_utc_iso(self, value):
        """ISO-8601-UTC-Zeitstempel (Datum/Zeit + eindeutige UTC-Zone)."""
        self.assertIsInstance(value, str)
        self.assertRegex(value, r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}")
        normalized = value[:-1] + "+00:00" if value.endswith("Z") else value
        parsed = datetime.datetime.fromisoformat(normalized)
        self.assertIsNotNone(parsed.utcoffset(),
                             "Zeitstempel ohne Zeitzonenbezug: " + value)
        self.assertEqual(datetime.timedelta(0), parsed.utcoffset(),
                         "Zeitstempel ist nicht UTC: " + value)


class ProfilesApiDashboard(Gh57Dashboard):
    """Dashboard mit funktionierendem Fake-opencode für Profil-/AGENTS-Fälle."""


class ModelsDashboard(Gh57Dashboard):
    """Dashboard mit zählendem Fake-opencode für die Models-Refresh-Verträge."""


class ModelsBrokenDashboard(Gh57Dashboard):
    """Dashboard, dessen Harness-Modellaufruf fehlschlägt."""

    FAKE_SCRIPT = FAKE_OPENCODE_BROKEN


class ModelsCatalogDashboard(ModelsDashboard):
    """Dashboard mit lokalem Katalog und gemischter Datenlage."""

    FAKE_SCRIPT = FAKE_OPENCODE_ENRICHED

    def setUp(self):
        super().setUp()
        # VIBE_INSTALL zeigt im Fixture auf <state>; dort liegt der Katalog.
        self.catalog_path = self.toolchain / "models.json"
        self.catalog_path.write_text(
            json.dumps(SEED_CATALOG, ensure_ascii=False), encoding="utf-8")

    def tearDown(self):
        (self.toolchain / "models.json").unlink(missing_ok=True)
        super().tearDown()


class RestartDashboard(Gh57Dashboard):
    """Eigene Instanz für den Neustartfall: ui.json plant abweichenden Port."""

    @classmethod
    def start_server(cls):
        # Der geplante Port liegt in ui.json vor Serverstart und muss sich vom
        # später gewählten Laufport unterscheiden; die Kollisionsprüfung
        # erfolgt daher nach dem Start (praktisch ausgeschlossen, bricht
        # andernfalls laut statt still).
        cls.planned_port = free_port()
        cls.UI_JSON = {"ui_port": cls.planned_port, "ui_bind": "127.0.0.1"}
        Gh57Dashboard.start_server.__func__(cls)
        if cls.planned_port == cls.port:
            raise AssertionError(
                "Portkollision zwischen Planung und Lauf — Testumgebung "
                "erneut versuchen")


# ---------------------------------------------------------------------------
# Profile: Standard-Nutz, Altbestand, aktiv-Reparatur (In-Prozess CLI)
# ---------------------------------------------------------------------------

class Gh57CliFixture(unittest.TestCase):
    """In-Prozess bin/vibe mit isoliertem Zustand (Muster test_agent_management)."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.home = self.root / "home"
        self.agents = self.home / ".config" / "opencode" / "agents"
        self.agents.mkdir(parents=True)
        self.state = self.root / "_toolchain"
        self.state.mkdir()
        self.cli = load_vibe_cli(self.root, self.home, self.state, self.agents, self)
        # Kein echter Modellaufruf: Profil- und Rollenleselogik ruft den
        # Harness nicht; falls eine künftige Implementierung doch, gilt
        # diese feste Liste statt eines Binary-Aufrufs.
        patcher = mock.patch.object(
            self.cli.vibe_agents, "models_list",
            return_value=["opencode/test-modell", "opencode/vibe-modell"])
        patcher.start()
        self.addCleanup(patcher.stop)
        self.addCleanup(cleanup_temporary, self.tmp)

    def write_agent(self, name, model=None):
        (self.agents / (name + ".md")).write_text(
            agent_text(model), encoding="utf-8")

    def write_profiles(self, data):
        (self.state / "profiles.json").write_text(
            json.dumps(data, ensure_ascii=False), encoding="utf-8")


STANDARD_PROFILES = ("default", "free", "mid", "high")


class ProfilesSeedTest(Gh57CliFixture):
    """profiles_load säht die vier geschützten Standardprofile."""

    def test_profiles_load_sows_the_four_standard_profiles_on_fresh_state(self):
        self.assertFalse((self.state / "profiles.json").exists())

        data = self.cli.profiles_load()

        self.assertEqual(set(STANDARD_PROFILES), set(data["profile"]),
                         "Frischer Zustand enthält genau die Standardprofile")
        for name in STANDARD_PROFILES:
            values = data["profile"][name]
            self.assertTrue(
                all(not value for value in values.values()),
                "Standardprofil " + name + " beginnt ohne Modellwerte")
        self.assertEqual("default", data["aktiv"])

    def test_profiles_load_keeps_legacy_profiles_and_a_valid_aktiv(self):
        self.write_profiles({
            "aktiv": "kostenlos",
            "rollen": {"tester": "coder"},
            "profile": {
                "kostenlos": {"coder": "opencode/alt-modell"},
                "guenstig": {},
            },
        })

        data = self.cli.profiles_load()

        self.assertEqual({"coder": "opencode/alt-modell"},
                         data["profile"]["kostenlos"])
        self.assertIn("guenstig", data["profile"])
        self.assertEqual({"tester": "coder"}, data["rollen"])
        self.assertEqual("kostenlos", data["aktiv"])
        for name in STANDARD_PROFILES:
            self.assertIn(name, data["profile"])

    def test_profiles_load_repairs_an_invalid_aktiv(self):
        self.write_profiles({
            "aktiv": "gibtsnicht",
            "rollen": {},
            "profile": {"kostenlos": {}},
        })

        data = self.cli.profiles_load()

        self.assertEqual("default", data["aktiv"])


class DefaultRoleModelsTest(Gh57CliFixture):
    """default_role_models(): Rolle → Modell des ersten globalen Agenten."""

    def test_default_role_models_takes_the_first_global_agent_per_role(self):
        self.write_profiles({"rollen": {
            "a-coder": "coder", "b-coder": "coder", "rev": "reviewer"}})
        self.write_agent("a-coder", "opencode/test-modell")
        self.write_agent("b-coder", "opencode/vibe-modell")
        self.write_agent("rev", "opencode/anderes-modell")

        result = self.cli.default_role_models()

        self.assertEqual({
            "coder": "opencode/test-modell",
            "reviewer": "opencode/anderes-modell",
        }, result)

    def test_default_role_models_is_empty_without_role_assignment(self):
        self.assertFalse((self.state / "profiles.json").exists())

        self.assertEqual({}, self.cli.default_role_models())

    def test_default_role_models_reports_empty_for_agents_without_model(self):
        self.write_profiles({"rollen": {"stiller": "coder"}})
        self.write_agent("stiller", None)

        result = self.cli.default_role_models()

        self.assertFalse(result.get("coder"),
                         "Rolle ohne Modell darf keinen Platzhalter liefern")


# ---------------------------------------------------------------------------
# Profile: API-Verträge (create/save/delete/backup/restore)
# ---------------------------------------------------------------------------

class ProfilesApiTest(ProfilesApiDashboard):
    """POST /api/profiles: create, save-Mischung, delete-Schutz, Backup/Restore."""

    def test_create_adds_an_empty_profile(self):
        status, body = self.post("/api/profiles", {
            "action": "create", "name": "Meine Wahl 2"})

        self.assertEqual(200, status, str(body))
        self.assertTrue(body["ok"], str(body))
        info = self.get_json("/api/agents")
        created = info["profiles"]["profile"]["Meine Wahl 2"]
        self.assertTrue(
            all(not value for value in created.values()),
            "Angelegtes Profil beginnt ohne Modellwerte")
        # Grenze 40 Zeichen ist noch gültig.
        status, body = self.post("/api/profiles", {
            "action": "create", "name": "a" * 40})
        self.assertEqual(200, status, str(body))
        self.assertTrue(body["ok"], str(body))

    def test_create_rejects_invalid_standard_and_duplicate_names(self):
        for name in ("", "a/b", "a" * 41, "ähm", "meins!"):
            with self.subTest(name=name):
                status, body = self.post("/api/profiles", {
                    "action": "create", "name": name})
                self.assertFalse(body["ok"], str(body))
                self.assertTrue(body.get("message"), str(body))
        for name in STANDARD_PROFILES:
            with self.subTest(name=name):
                status, body = self.post("/api/profiles", {
                    "action": "create", "name": name})
                self.assertFalse(body["ok"], str(body))
                self.assertTrue(body.get("message"), str(body))
        # Doppelt anlegen ist ebenfalls abgelehnt (erster Lauf legt an).
        _status, first = self.post("/api/profiles", {
            "action": "create", "name": "doppelt"})
        self.assertTrue(first["ok"], str(first))
        _status, body = self.post("/api/profiles", {
            "action": "create", "name": "doppelt"})
        self.assertFalse(body["ok"], str(body))
        info = self.get_json("/api/agents")
        self.assertEqual(
            set(STANDARD_PROFILES) | {"doppelt"},
            set(info["profiles"]["profile"]),
            "Abgelehnte Anlagen dürfen profiles.json nicht verändern")

    def test_save_merges_named_profiles_instead_of_replacing_them(self):
        self.write_profiles({
            "aktiv": "default",
            "rollen": {},
            "profile": {
                "keep": {"coder": "opencode/behalt-modell",
                         "reviewer": "opencode/behalt-review"},
            },
        })

        status, body = self.post("/api/profiles", {
            "action": "save",
            "data": {"rollen": {"tester": "coder"},
                     "profile": {"change": {"coder": "opencode/neu-coder"}}},
        })

        self.assertEqual(200, status, str(body))
        self.assertTrue(body["ok"], str(body))
        profiles = self.get_json("/api/agents")["profiles"]
        self.assertEqual(
            {"coder": "opencode/behalt-modell",
             "reviewer": "opencode/behalt-review"},
            profiles["profile"]["keep"],
            "Nicht übergebene Profile bleiben beim Speichern erhalten")
        self.assertEqual({"coder": "opencode/neu-coder"},
                         profiles["profile"]["change"])
        self.assertEqual({"tester": "coder"}, profiles["rollen"])

    def test_save_rejects_a_non_empty_default_profile_value(self):
        self.write_profiles({
            "aktiv": "default",
            "rollen": {},
            "profile": {"keep": {"coder": "opencode/behalt-modell"}},
        })
        before = (self.state / "profiles.json").read_text(encoding="utf-8")

        status, body = self.post("/api/profiles", {
            "action": "save",
            "data": {"rollen": {},
                     "profile": {"default": {"coder": "opencode/x"}}},
        })

        self.assertFalse(body["ok"], str(body))
        self.assertTrue(body.get("message"), str(body))
        self.assertEqual(
            before, (self.state / "profiles.json").read_text(encoding="utf-8"),
            "Abgelehntes Speichern verändert profiles.json nicht")

    def test_delete_rejects_standard_profiles(self):
        for name in ("default", "free"):
            with self.subTest(name=name):
                status, body = self.post("/api/profiles", {
                    "action": "delete", "name": name})
                self.assertFalse(body["ok"], str(body))
                self.assertIn(
                    "Standardprofil", body.get("message", ""),
                    "Ablehnung muss das Standardprofil benennen")
                info = self.get_json("/api/agents")
                self.assertIn(name, info["profiles"]["profile"])

    def test_delete_removes_a_custom_profile_backs_up_and_falls_back_to_default(
            self):
        self.write_profiles({
            "aktiv": "meins",
            "rollen": {},
            "profile": {"meins": {"coder": "opencode/test-modell"}},
        })

        status, body = self.post("/api/profiles", {
            "action": "delete", "name": "meins"})

        self.assertEqual(200, status, str(body))
        self.assertTrue(body["ok"], str(body))
        info = self.get_json("/api/agents")
        self.assertNotIn("meins", info["profiles"]["profile"])
        self.assertEqual(
            "default", info["profiles"]["aktiv"],
            "Löschen des aktiven Profils fällt auf 'default' zurück")
        self.assertTrue(self.backup_names("profile-backups"),
                        "Vor dem Löschen wurde profiles.json gesichert")

    def test_backup_writes_a_profile_backup_and_names_it(self):
        self.write_profiles({
            "aktiv": "default", "rollen": {}, "profile": {"alt": {}}})

        status, body = self.post("/api/profiles", {"action": "backup"})

        self.assertEqual(200, status, str(body))
        self.assertTrue(body["ok"], str(body))
        names = self.backup_names("profile-backups")
        self.assertEqual(1, len(names), "Genau eine Sicherung wurde abgelegt")
        self.assertIn(names[0], json.dumps(body, ensure_ascii=False),
                      "Antwort nennt den Sicherungsnamen")

    def test_restore_recovers_the_backed_up_state_after_confirmation(self):
        self.write_profiles({
            "aktiv": "alt", "rollen": {"tester": "coder"},
            "profile": {"alt": {"coder": "opencode/alt-modell"}}})
        _status, backup_body = self.post("/api/profiles", {"action": "backup"})
        self.assertTrue(backup_body["ok"], str(backup_body))
        backup_name = self.backup_names("profile-backups")[0]
        status, _saved = self.post("/api/profiles", {
            "action": "save",
            "data": {"rollen": {}, "profile": {"neu": {}}}})
        self.assertEqual(200, status)

        status, body = self.post("/api/profiles", {
            "action": "restore", "name": backup_name, "confirm": True})

        self.assertEqual(200, status, str(body))
        self.assertTrue(body["ok"], str(body))
        view = body.get("profiles")
        self.assertIsInstance(view, dict,
                              "Antwort enthält die neu geladene Ansicht")
        self.assertIn("alt", view["profile"])
        self.assertNotIn("neu", view["profile"])
        self.assertEqual("alt", view["aktiv"])
        self.assertEqual(
            2, len(self.backup_names("profile-backups")),
            "Vor der Wiederherstellung wurde ein Sicherheits-Snapshot gelegt")

    def test_restore_without_confirmation_is_rejected_like_agents_file(self):
        self.write_profiles({
            "aktiv": "default", "rollen": {}, "profile": {"alt": {}}})
        _status, backup_body = self.post("/api/profiles", {"action": "backup"})
        self.assertTrue(backup_body["ok"], str(backup_body))
        backup_name = self.backup_names("profile-backups")[0]
        _status, changed = self.post("/api/profiles", {
            "action": "save",
            "data": {"rollen": {}, "profile": {"neu": {}}}})
        self.assertTrue(changed["ok"], str(changed))

        status, body = self.post("/api/profiles", {
            "action": "restore", "name": backup_name})

        self.assertFalse(body["ok"], str(body))
        self.assertEqual(
            "rejected", body.get("error", {}).get("code"),
            "Fehlermuster wie agents_file (400 rejected)")
        message = body.get("message", "")
        self.assertTrue(
            "confirm" in message or "Bestätigung" in message,
            "Ablehnung verweist auf die Bestätigung: " + message)


# ---------------------------------------------------------------------------
# Profile: Fallback-Kette beim Anwenden (Profil → Rollenmodell → Vibe-Agent)
# ---------------------------------------------------------------------------

class ProfilesApplyFallbackTest(ProfilesApiDashboard):
    """POST /api/profiles {action:'use'} löst die Modellkette je Rolle auf.

    Vertrag (docs/features/GH-57.md, Abschnitt 2, ``use``): ``profile[rolle]``
    → ``default_models[rolle]`` (Modell des ersten globalen Agenten der Rolle)
    → Modell des Vibe-Agenten. Aufgelöste Werte werden wie explizite Werte auf
    Verfügbarkeit geprüft; leere Fallbacks werden mit Hinweis übersprungen,
    ohne etwas zu schreiben.

    Beobachtet wird ausschließlich das nach außen sichtbare Verhalten: die
    ``model:``-Zeile der Agentendateien und die Antwort der API (``ok``,
    ``message``). Die Modellliste stammt aus dem Fake-``opencode`` des
    Dashboards (``STUB_MODELS``), es findet kein echter Modellaufruf statt.

    Fall 1 prüft die Quelle der Kette bewusst über den zweiten Agenten
    derselben Rolle: Bliebe dieser unverändert, wäre der Fall von der heutigen
    Skip-Logik nicht zu unterscheiden (vacuous test); erst wenn er das Modell
    des ERSTEN Agenten erhält, ist „erster Agent als Quelle" beobachtbar.
    """

    PROFILE = "pruefung"

    def write_agent(self, name, model=None):
        (self.agents / (name + ".md")).write_text(
            agent_text(model), encoding="utf-8")

    def agent_file(self, name):
        return (self.agents / (name + ".md")).read_text(encoding="utf-8")

    def model_of(self, name):
        """Modell aus der ``model:``-Zeile der Agentendatei ('' ohne Zeile)."""
        match = re.search(r"^model:[ \t]*(\S+)[ \t]*$",
                          self.agent_file(name), flags=re.M)
        return match.group(1) if match else ""

    def use_profile(self):
        return self.post(
            "/api/profiles", {"action": "use", "profile": self.PROFILE})

    def test_apply_falls_back_to_the_first_global_agent_model_of_the_role(self):
        # Vorbedingung: kein Profilwert für 'coder'; zwei globale Agenten
        # tragen die Rolle und haben jeweils ein eigenes Modell.
        self.write_profiles({
            "aktiv": self.PROFILE,
            "rollen": {"a-coder": "coder", "b-coder": "coder"},
            "profile": {self.PROFILE: {}},
        })
        self.write_agent("a-coder", "opencode/test-modell")
        self.write_agent("b-coder", "opencode/neu")

        status, body = self.use_profile()

        # Erwartung: die Rolle wird mit dem Modell des ERSTEN Agenten belegt
        # (alphabetisch/Dateireihenfolge: a-coder); das Modell des zweiten
        # Agenten ist nicht die Quelle.
        self.assertEqual(200, status, str(body))
        self.assertTrue(body["ok"], str(body))
        self.assertIn("Angewendet", body.get("message", ""), str(body))
        self.assertEqual("opencode/test-modell", self.model_of("a-coder"))
        self.assertEqual(
            "opencode/test-modell", self.model_of("b-coder"),
            "Die Rolle erhält das Modell des ersten Agenten; das eigene "
            "Modell des zweiten Agenten dient nicht als Fallback")

    def test_apply_falls_back_to_the_vibe_agent_model_when_no_role_model_exists(
            self):
        # Vorbedingung: weder Profilwert noch Rollenmodell (der Agent der
        # Rolle hat kein Modell); der Vibe-Agent ist konfiguriert.
        self.write_profiles({
            "aktiv": self.PROFILE,
            "rollen": {"coder-x": "coder", "vibe-agent": "vibe"},
            "profile": {self.PROFILE: {}},
        })
        self.write_agent("coder-x", None)
        self.write_agent("vibe-agent", "opencode/vibe-modell")

        status, body = self.use_profile()

        self.assertEqual(200, status, str(body))
        self.assertTrue(body["ok"], str(body))
        self.assertIn("Angewendet", body.get("message", ""), str(body))
        self.assertEqual(
            "opencode/vibe-modell", self.model_of("coder-x"),
            "Ohne Profil- und Rollenmodell gilt das Modell des Vibe-Agenten")

    def test_apply_skips_an_agent_whose_fallback_model_is_empty(self):
        # Vorbedingung: Profilwert leer, Rollenmodell leer (Agent ohne Modell),
        # kein Vibe-Agent vorhanden.
        self.write_profiles({
            "aktiv": self.PROFILE,
            "rollen": {"coder-x": "coder"},
            "profile": {self.PROFILE: {}},
        })
        self.write_agent("coder-x", None)
        before = self.agent_file("coder-x")

        status, body = self.use_profile()

        # Erwartung: kein Fehler, Hinweis auf das Überspringen, nichts
        # geschrieben (keine Modellzeile).
        self.assertEqual(200, status, str(body))
        self.assertTrue(body["ok"],
                        "Überspringen ist kein Fehler: " + str(body))
        message = body.get("message", "")
        self.assertIn("übersprungen", message,
                      "Der Hinweis nennt das Überspringen: " + message)
        self.assertIn("coder-x", message,
                      "Der Hinweis nennt den betroffenen Agenten: " + message)
        self.assertEqual("", self.model_of("coder-x"),
                         "Ohne aufgelöstes Modell entsteht keine Modellzeile")
        self.assertEqual(before, self.agent_file("coder-x"))

    def test_apply_rejects_an_explicit_unavailable_model_like_today(self):
        # Vorbedingung: der Profilwert ist gesetzt, steht aber nicht in der
        # Modellliste des aktiven Harness.
        self.write_profiles({
            "aktiv": self.PROFILE,
            "rollen": {"coder-x": "coder"},
            "profile": {self.PROFILE: {"coder": "opencode/gibts-nicht"}},
        })
        self.write_agent("coder-x", "opencode/test-modell")
        before = self.agent_file("coder-x")

        status, body = self.use_profile()

        # Erwartung: Fehler wie heute (HTTP 400, ok:false), Meldung nennt
        # Modell und Anbieterhinweis, keine Datei verändert.
        self.assertEqual(400, status, str(body))
        self.assertFalse(body["ok"], str(body))
        message = body.get("message", "")
        self.assertIn("opencode/gibts-nicht", message,
                      "Die Meldung nennt das nicht verfügbare Modell: "
                      + message)
        self.assertIn("Anbieter", message,
                      "Die Meldung verweist auf den Anbieter: " + message)
        self.assertEqual(before, self.agent_file("coder-x"),
                         "Nicht verfügbare Modelle ändern keine Agentendatei")


# ---------------------------------------------------------------------------
# Globale AGENTS.md: Backup-/Restore-Verträge
# ---------------------------------------------------------------------------

class GlobalAgentsFileTest(ProfilesApiDashboard):
    """GET/POST /api/global_agents_file: backups, backup, restore."""

    def agents_md(self):
        return self.home / ".config" / "opencode" / "AGENTS.md"

    def test_view_lists_backups(self):
        view = self.get_json("/api/global_agents_file")

        self.assertIn("backups", view)
        self.assertEqual([], view["backups"])

    def test_backup_requires_an_existing_file_and_then_succeeds(self):
        self.assertFalse(self.agents_md().exists())
        _status, body = self.post("/api/global_agents_file", {
            "action": "backup"})
        self.assertFalse(body["ok"], str(body))
        self.assertTrue(body.get("message"), str(body))
        self.assertEqual([], self.backup_names("global-agents-backups"))

        status, created = self.post("/api/global_agents_file", {
            "action": "create"})
        self.assertEqual(200, status, str(created))
        self.assertTrue(created["ok"], str(created))
        status, body = self.post("/api/global_agents_file", {
            "action": "backup"})

        self.assertEqual(200, status, str(body))
        self.assertTrue(body["ok"], str(body))
        names = self.backup_names("global-agents-backups")
        self.assertEqual(1, len(names))
        view = self.get_json("/api/global_agents_file")
        self.assertEqual(names, view["backups"])

    def test_restore_recovers_content_with_a_safety_snapshot(self):
        self.agents_md().write_text("Inhalt A", encoding="utf-8")
        _status, backup_body = self.post("/api/global_agents_file", {
            "action": "backup"})
        self.assertTrue(backup_body["ok"], str(backup_body))
        backup_name = self.backup_names("global-agents-backups")[0]
        view = self.get_json("/api/global_agents_file")
        _status, saved = self.post("/api/global_agents_file", {
            "action": "save", "text": "Inhalt C", "digest": view["digest"]})
        self.assertTrue(saved["ok"], str(saved))

        status, body = self.post("/api/global_agents_file", {
            "action": "restore", "name": backup_name, "confirm": True})

        self.assertEqual(200, status, str(body))
        self.assertTrue(body["ok"], str(body))
        restored = body.get("view")
        self.assertIsInstance(restored, dict,
                              "Antwort enthält die frische Ansicht")
        self.assertEqual("Inhalt A", restored["text"])
        self.assertTrue(restored.get("digest"))
        self.assertIn("backups", restored)
        self.assertEqual("Inhalt A",
                         self.agents_md().read_text(encoding="utf-8"))
        self.assertEqual(
            2, len(self.backup_names("global-agents-backups")),
            "Sicherheits-Snapshot vor der Wiederherstellung")

    def test_restore_without_confirmation_is_rejected(self):
        self.agents_md().write_text("Inhalt A", encoding="utf-8")
        _status, backup_body = self.post("/api/global_agents_file", {
            "action": "backup"})
        self.assertTrue(backup_body["ok"], str(backup_body))
        backup_name = self.backup_names("global-agents-backups")[0]
        view = self.get_json("/api/global_agents_file")
        _status, saved = self.post("/api/global_agents_file", {
            "action": "save", "text": "Inhalt C", "digest": view["digest"]})
        self.assertTrue(saved["ok"], str(saved))

        status, body = self.post("/api/global_agents_file", {
            "action": "restore", "name": backup_name})

        self.assertFalse(body["ok"], str(body))
        self.assertEqual("rejected", body.get("error", {}).get("code"))
        message = body.get("message", "")
        self.assertTrue(
            "confirm" in message or "Bestätigung" in message,
            "Ablehnung verweist auf die Bestätigung: " + message)
        self.assertEqual("Inhalt C",
                         self.agents_md().read_text(encoding="utf-8"))


# ---------------------------------------------------------------------------
# Models-Refresh: Cache, Stand, Fehler
# ---------------------------------------------------------------------------

class ModelsRefreshTest(ModelsDashboard):
    """POST /api/agents {action:'refresh_models'} und Cache-Nutzung."""

    def test_get_runs_the_harness_live_until_a_cache_exists(self):
        info = self.get_json("/api/agents")

        self.assertEqual(STUB_MODELS, info["models"])
        self.assertEqual("", info["models_stand"])
        self.assertEqual("", info["models_error"])
        self.assertGreaterEqual(
            self.stub_calls(), 1,
            "Ohne Cache läuft GET /api/agents live gegen den Harness")

    def test_refresh_models_writes_the_cache_and_answers_fresh(self):
        status, body = self.post("/api/agents", {"action": "refresh_models"})

        self.assertEqual(200, status, str(body))
        self.assertTrue(body["ok"], str(body))
        cache = json.loads(
            (self.state / "models-cache.json").read_text(encoding="utf-8"))
        self.assert_utc_iso(cache["stand"])
        self.assertEqual(STUB_MODELS, cache["models"])
        stands = _find_values(body, "models_stand")
        self.assertTrue(
            stands, "Antwort enthält die frische agents_info mit models_stand")
        for value in stands:
            self.assertEqual(cache["stand"], value)
        self.assertGreaterEqual(
            self.stub_calls(), 1,
            "Der Refresh holt die Modelle live vom Harness")

    def test_get_reuses_the_cache_without_running_the_harness_again(self):
        _status, refreshed = self.post("/api/agents", {
            "action": "refresh_models"})
        self.assertTrue(refreshed["ok"], str(refreshed))
        cache = json.loads(
            (self.state / "models-cache.json").read_text(encoding="utf-8"))
        calls_after_refresh = self.stub_calls()

        for _round in range(2):
            info = self.get_json("/api/agents")
            self.assertEqual(cache["stand"], info["models_stand"])
            self.assertEqual(cache["models"], info["models"])
            self.assertEqual("", info["models_error"])

        self.assertEqual(
            calls_after_refresh, self.stub_calls(),
            "GET /api/agents nutzt den Cache und startet den Stub nicht erneut")

    def test_agents_info_reports_default_models_and_standard_profiles(self):
        (self.agents / "tester.md").write_text(
            agent_text("opencode/test-modell"), encoding="utf-8")
        self.write_profiles({"rollen": {"tester": "coder"}})

        info = self.get_json("/api/agents")

        self.assertEqual({"coder": "opencode/test-modell"},
                         info["default_models"])
        self.assertEqual(list(STANDARD_PROFILES), info["standard_profiles"])

    def test_configured_models_union_of_agents_roles_and_profile_assignments(self):
        """Konfiguriert sind Agentenmodelle, Rollendefaults und Profilwerte."""
        (self.agents / "tester.md").write_text(
            agent_text("opencode/test-modell"), encoding="utf-8")
        self.write_profiles({"rollen": {"tester": "coder"},
                             "profile": {
                                 "meins": {"coder": "opencode/vibe-modell"}}})

        info = self.get_json("/api/agents")

        configured = info["configured_models"]
        self.assertIn("opencode/test-modell", configured)
        self.assertIn("opencode/vibe-modell", configured)
        self.assertNotIn("opencode/neu", configured)

    def test_configured_models_follow_config_changes_and_the_refresh_reply(self):
        """Nach Konfigurationsänderungen gilt die neue Modellmenge sofort."""
        tester = self.agents / "tester.md"
        tester.write_text(agent_text("opencode/test-modell"), encoding="utf-8")
        self.write_profiles({"rollen": {"tester": "coder"},
                             "profile": {
                                 "meins": {"coder": "opencode/vibe-modell"}}})
        self.assertIn("opencode/test-modell",
                      self.get_json("/api/agents")["configured_models"])

        tester.write_text(agent_text("opencode/neu"), encoding="utf-8")
        self.write_profiles({"rollen": {"tester": "coder"},
                             "profile": {"meins": {"coder": "opencode/neu"}}})

        configured = self.get_json("/api/agents")["configured_models"]
        self.assertIn("opencode/neu", configured)
        self.assertNotIn("opencode/test-modell", configured)
        _status, refreshed = self.post("/api/agents", {
            "action": "refresh_models"})
        self.assertIn("opencode/neu", refreshed["configured_models"])
        self.assertNotIn("opencode/test-modell",
                         refreshed["configured_models"])


class ModelsCatalogTest(ModelsCatalogDashboard):
    """Lokaler Katalog, angereicherter Cache und eindeutige Fehlerhinweise."""

    def _read_cache(self):
        return json.loads(
            (self.state / "models-cache.json").read_text(encoding="utf-8"))

    def test_refresh_persists_enriched_info_and_answers_it_immediately(self):
        """Der Refresh speichert Katalogdetails und liefert sie sofort zurück."""
        status, body = self.post("/api/agents", {"action": "refresh_models"})

        self.assertEqual(200, status, str(body))
        self.assertTrue(body["ok"], str(body))
        cache = self._read_cache()
        self.assert_utc_iso(cache["stand"])
        self.assertEqual(ENRICHED_MODELS, cache["models"])
        self.assertIn("info", cache,
                      "Der Cache speichert die angereicherten Modelldetails")
        for model_id in ENRICHED_MODELS:
            self.assertIn(model_id, cache["info"])

        complete = cache["info"]["opencode/vibe-modell"]
        for key in ("anbieter", "preis", "status", "fakten",
                    "einschaetzungen", "hinweis"):
            with self.subTest(key=key):
                self.assertIn(key, complete)
        self.assertEqual("OpenCode Zen", complete["anbieter"])
        self.assertIn("0,15", complete["preis"]["text"])
        self.assertEqual("models.dev API", complete["preis"]["quelle"])
        self.assertTrue(complete["status"])
        self.assertIn("200.000 Token",
                      json.dumps(complete["fakten"], ensure_ascii=False))

        # Die POST-Antwort enthält dieselbe angereicherte Sicht ohne Wartezeit.
        self.assertEqual(
            "OpenCode Zen",
            body["model_details"]["opencode/vibe-modell"]["anbieter"])
        self.assertIn(
            "0,15",
            body["model_details"]["opencode/vibe-modell"]["preis"]["text"])

        calls_after_refresh = self.stub_calls()
        info = self.get_json("/api/agents")
        self.assertEqual(
            "OpenCode Zen",
            info["model_details"]["opencode/vibe-modell"]["anbieter"])
        self.assertEqual(
            calls_after_refresh, self.stub_calls(),
            "Die angereicherte Sicht kommt aus dem Cache, nicht live")

    def test_missing_catalogue_entry_names_a_reason_without_inventing_values(self):
        """Ein Modell ohne Katalogeintrag erhält einen klaren Grund."""
        self.post("/api/agents", {"action": "refresh_models"})

        missing = self._read_cache()["info"]["opencode/neu"]
        self.assertTrue(
            missing.get("hinweis"),
            "Ein fehlender Katalogeintrag wird nicht als 'Unknown' stehen gelassen")
        self.assertRegex(
            missing["hinweis"], r"Katalog|Eintrag|unbekannt|neu",
            "Der Hinweis nennt den Grund: " + str(missing["hinweis"]))
        self.assertIn(str(missing.get("anbieter", "")), ("", "unbekannt"))
        self.assertIn(str((missing.get("preis") or {}).get("text", "")),
                      ("", "unbekannt"))
        self.assertIn("opencode/neu", self._read_cache()["info_unvollstaendig"])

    def test_incomplete_and_outdated_data_is_visible_as_such(self):
        """Unbekannte und veraltete Angaben werden ausdrücklich gemeldet."""
        self.post("/api/agents", {"action": "refresh_models"})

        cache = self._read_cache()
        incomplete = cache["info"]["opencode/test-modell"]["hinweis"]
        outdated = cache["info"]["opencode/veraltet"]["hinweis"]
        self.assertTrue(incomplete, "Ein unbekannter Preis bleibt erklärungsbedürftig")
        self.assertRegex(incomplete, r"unbekannt|unvollständig|fehlt|Grund",
                         "Der Hinweis erklärt den unbekannten Preis: " + incomplete)
        self.assertTrue(outdated, "Ein veralteter Preis wird markiert")
        self.assertRegex(outdated, r"veraltet|alt|2020",
                         "Der Hinweis nennt das Veraltungsdatum: " + outdated)

        for model_id in ("opencode/test-modell", "opencode/neu",
                         "opencode/veraltet"):
            with self.subTest(model_id=model_id):
                self.assertIn(model_id, cache["info_unvollstaendig"])
        self.assertNotIn("opencode/vibe-modell", cache["info_unvollstaendig"])
        self.assertEqual(
            cache["info_unvollstaendig"],
            self.get_json("/api/agents")["info_unvollstaendig"],
            "Die Liste unvollständiger Modelle bleibt in GET sichtbar")

    def test_refresh_message_reports_success_and_incomplete_count(self):
        """Die Erfolgsmeldung nennt die Anzahl Modelle ohne vollständige Daten."""
        _status, body = self.post("/api/agents", {"action": "refresh_models"})

        self.assertTrue(body["ok"], str(body))
        message = str(body.get("message") or "")
        self.assertTrue(message, "Der Refresh gibt eine Rückmeldung")
        numbers = [int(value) for value in re.findall(r"\d+", message)]
        self.assertIn(3, numbers,
                      "Drei der vier Modelle haben keine vollständigen Daten: "
                      + message)

    def test_failed_refresh_keeps_persisted_enriched_info(self):
        """Ein fehlgeschlagener Refresh lässt den angereicherten Cache stehen."""
        self.post("/api/agents", {"action": "refresh_models"})
        cache_path = self.state / "models-cache.json"
        before = json.loads(cache_path.read_text(encoding="utf-8"))
        info_before = before.get("info")
        self.assertTrue(info_before,
                        "Vorbedingung: der Refresh speichert angereicherte Details")
        stub = self.fake_bin / "opencode"
        original = stub.read_text(encoding="utf-8")
        stub.write_text(FAKE_OPENCODE_BROKEN, encoding="utf-8")
        try:
            _status, body = self.post("/api/agents", {
                "action": "refresh_models"})
            self.assertFalse(body["ok"], str(body))
            self.assertTrue(body.get("message"), str(body))
            # vibe_web startet models_start_refresh_scheduler(); dessen
            # Daemon-Thread kann den Cache mit einem neuen "stand" schreiben.
            # Nur dieser flüchtige Zeitstempel wird ausgelassen, alle übrigen
            # Inhalte (models, info, info_unvollstaendig, providers, ...)
            # werden exakt verglichen.
            self.assertEqual(
                {key: value for key, value in before.items() if key != "stand"},
                {key: value for key, value in
                 json.loads(cache_path.read_text(encoding="utf-8")).items()
                 if key != "stand"},
                "Ein fehlgeschlagener Refresh überschreibt den Cache nicht")
            self.assertEqual(
                info_before, json.loads(
                    cache_path.read_text(encoding="utf-8")).get("info"),
                "Die angereicherten Details bleiben nach dem Fehlschlag erhalten")
            info = self.get_json("/api/agents")
            self.assertEqual(
                "OpenCode Zen",
                info["model_details"]["opencode/vibe-modell"]["anbieter"])
        finally:
            stub.write_text(original, encoding="utf-8")


class ModelsBrokenApiTest(ModelsBrokenDashboard):
    """Fehlerpfad: Live-Fehler sichtbar machen, Cache unangetastet lassen."""

    def test_live_models_error_is_reported_and_a_failed_refresh_keeps_the_cache(
            self):
        info = self.get_json("/api/agents")

        self.assertTrue(info["models_error"],
                        "Fehlgeschlagener Live-Lauf meldet models_error")
        self.assertEqual("", info["models_stand"])
        self.assertEqual([], info["models"])

        cache_path = self.state / "models-cache.json"
        seeded = '{"stand": "2020-01-01T00:00:00Z", "models": ["opencode/alt"]}'
        cache_path.write_text(seeded, encoding="utf-8")
        _status, body = self.post("/api/agents", {"action": "refresh_models"})

        self.assertFalse(body["ok"], str(body))
        self.assertTrue(body.get("message"), str(body))
        self.assertEqual(
            seeded, cache_path.read_text(encoding="utf-8"),
            "Fehlgeschlagener Refresh verändert den Cache nicht")


# ---------------------------------------------------------------------------
# GH-130: Refresh-Vertrag im Backend (Harness, models.dev, Cache, Trigger)
# ---------------------------------------------------------------------------

REFRESH_IDS = ["openai/gpt-x", "anthropic/claude-y", "opencode/neu"]
REFRESH_DEV_PROVIDERS = {
    "openai": {"models": {
        "gpt-x": {"name": "GPT X", "limit": {"context": 200000, "output": 8192},
                  "modalities": {"input": ["image"]},
                  "release_date": "2026-01-15",
                  "last_updated": "2026-02-01", "status": "stable",
                  "cost": {"input": 0.15, "output": 0.6}},
    }},
    "anthropic": {"models": {
        "claude-y": {"name": "Claude Y", "limit": {"context": 100000}},
    }},
}


def refresh_harness(models=None, providers=None, ok=True, error=""):
    return {"ok": ok, "harness": "opencode",
            "models": list(REFRESH_IDS if models is None else models),
            "providers": list(providers or []),
            "error": error, "warning": ""}


def refresh_dev(ok=True, providers=None, error=""):
    return {"ok": ok, "providers": (
        REFRESH_DEV_PROVIDERS if providers is None else providers),
            "error": error}


class ModelsRefreshBackendFixture(unittest.TestCase):
    """In-Prozess-CLI mit isoliertem Zustand und falschen externen Quellen."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.home = self.root / "home"
        self.agents = self.home / ".config" / "opencode" / "agents"
        self.agents.mkdir(parents=True)
        self.state = self.root / "_toolchain"
        self.state.mkdir()
        self.cli = load_vibe_cli(self.root, self.home, self.state, self.agents, self)
        self.cache = self.state / "models-cache.json"
        self.addCleanup(cleanup_temporary, self.tmp)
        harness_patcher = mock.patch.object(
            self.cli.vibe_harness, "list_models",
            return_value=refresh_harness())
        # create=True: vor der Implementierung zeigt der Test den falschen
        # Refresh-Vertrag, nicht einen bereits fehlgeschlagenen Patch-Aufbau.
        dev_patcher = mock.patch.object(
            self.cli.vibe_models, "load_models_dev",
            return_value=refresh_dev(), create=True)
        self.harness = harness_patcher.start()
        self.dev = dev_patcher.start()
        self.addCleanup(harness_patcher.stop)
        self.addCleanup(dev_patcher.stop)

    def write_cache(self, stand, models=None):
        data = {"stand": stand, "models": list(REFRESH_IDS if models is None else models),
                "info": {}, "info_unvollstaendig": []}
        self.cache.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")

    def ago(self, seconds):
        moment = datetime.datetime.now(datetime.timezone.utc) - datetime.timedelta(
            seconds=seconds)
        return moment.strftime("%Y-%m-%dT%H:%M:%SZ")


class ModelsRefreshContractTest(ModelsRefreshBackendFixture):
    """``models_refresh``: vollständige Daten, Cache, Fehler, Wiederholung."""

    def test_refresh_returns_contract_dict_and_persists_all_harness_models(self):
        self.harness.return_value = refresh_harness(providers=["werkzeug"])
        result = self.cli.models_refresh()

        for key in ("ok", "message", "errors", "models", "providers", "stand",
                    "persisted", "partial"):
            self.assertIn(key, result, "Antwort fehlt " + key)
        self.assertTrue(result["ok"], str(result))
        self.assertTrue(result["persisted"])
        self.assertFalse(result["partial"])
        self.assertEqual([], result["errors"])
        self.assertEqual(REFRESH_IDS, result["models"])
        self.assertIsInstance(result["message"], str)
        self.assertTrue(result["message"].strip())
        self.harness.assert_called_once()
        self.dev.assert_called_once()

        cache = json.loads(self.cache.read_text(encoding="utf-8"))
        self.assertIsInstance(cache["stand"], str)
        self.assertRegex(cache["stand"], r"^\d{4}-\d{2}-\d{2}T")
        self.assertEqual(REFRESH_IDS, cache["models"])
        self.assertEqual({"openai", "anthropic", "opencode", "werkzeug"},
                         set(cache["providers"]),
                         "Anbieter aus IDs und Harness-Antwort sind vollständig")
        for model_id in REFRESH_IDS:
            self.assertIn(model_id, cache["info"])

    def test_models_dev_details_win_and_gaps_get_an_explanation(self):
        self.cli.models_refresh()

        cache = json.loads(self.cache.read_text(encoding="utf-8"))
        detail = cache["info"]["openai/gpt-x"]
        self.assertEqual("GPT X", detail["name"])
        self.assertEqual("openai", detail["anbieter"])
        self.assertIn("200000", str(detail.get("kontext", "")).replace(".", ""))
        self.assertIn("8192", str(detail.get("max_output", "")).replace(".", ""))
        self.assertTrue(detail.get("bild"))
        self.assertEqual("2026-01-15", detail.get("veroeffentlicht"))
        self.assertEqual("models.dev", detail["preis"]["quelle"])
        self.assertEqual("models.dev", detail["quelldaten"]["name"])
        self.assertIn("models.dev",
                      json.dumps(detail["fakten"], ensure_ascii=False))
        # Ein Treffer ohne models.dev-Eintrag bleibt in der Liste, behält aber
        # einen klaren Hinweis statt erfundener Angaben.
        self.assertTrue(cache["info"]["opencode/neu"].get("hinweis"))

    def test_persisted_cache_survives_a_fresh_vibe_read_without_live_calls(self):
        refreshed = self.cli.models_refresh()
        cache = json.loads(self.cache.read_text(encoding="utf-8"))

        fresh = load_vibe_cli(self.root, self.home, self.state, self.agents, self)
        with mock.patch.object(fresh.vibe_harness, "list_models",
                               side_effect=AssertionError("kein Live-Lauf")):
            state = fresh.models_state()
        self.assertEqual(cache["models"], state["models"])
        self.assertEqual(cache["stand"], state["stand"])
        self.assertEqual(refreshed["stand"], state["stand"])
        self.assertEqual("GPT X", state["info"]["openai/gpt-x"]["name"])

    def test_second_refresh_removes_missing_models_and_adds_new_ones(self):
        first = self.cli.models_refresh()
        self.assertTrue(first["ok"], str(first))

        later_ids = ["openai/gpt-x", "opencode/neu2"]
        self.harness.return_value = refresh_harness(models=later_ids)
        second = self.cli.models_refresh()

        self.assertTrue(second["ok"], str(second))
        cache = json.loads(self.cache.read_text(encoding="utf-8"))
        self.assertEqual(later_ids, cache["models"])
        self.assertIn("opencode/neu2", cache["info"])
        for removed in ("anthropic/claude-y", "opencode/neu"):
            self.assertNotIn(removed, cache["models"])
            self.assertNotIn(removed, cache["info"])
        self.assertEqual({"openai", "opencode"}, set(cache["providers"]))

    def test_harness_failure_keeps_the_old_cache_and_retry_succeeds(self):
        first = self.cli.models_refresh()
        self.assertTrue(first["ok"], str(first))
        before = self.cache.read_text(encoding="utf-8")
        self.harness.reset_mock()
        self.harness.side_effect = self.cli.vibe_harness.HarnessError(
            "Harness nicht erreichbar")

        failed = self.cli.models_refresh()

        self.assertFalse(failed["ok"], str(failed))
        self.assertFalse(failed["persisted"])
        self.assertTrue(failed["errors"], "Fehler werden gesammelt")
        self.assertTrue(any("Harness nicht erreichbar" in error
                            for error in failed["errors"]), str(failed))
        self.assertIn("Harness nicht erreichbar", failed["message"])
        self.assertEqual(before, self.cache.read_text(encoding="utf-8"))

        self.harness.side_effect = None
        self.harness.return_value = refresh_harness(
            models=["openai/gpt-x", "opencode/neuere"])
        retried = self.cli.models_refresh()
        self.assertTrue(retried["ok"], str(retried))
        self.assertEqual([], retried["errors"])
        cache = json.loads(self.cache.read_text(encoding="utf-8"))
        self.assertEqual(["openai/gpt-x", "opencode/neuere"], cache["models"])

    def test_all_errors_are_aggregated_into_one_message(self):
        self.harness.side_effect = self.cli.vibe_harness.HarnessError(
            "Harness antwortet nicht")
        self.dev.return_value = refresh_dev(ok=False, error="models.dev: HTTP 500")

        result = self.cli.models_refresh()

        self.assertFalse(result["ok"])
        self.assertIsInstance(result["errors"], list)
        self.assertGreaterEqual(len(result["errors"]), 2, str(result))
        joined = " | ".join(result["errors"])
        self.assertIn("Harness antwortet nicht", joined)
        self.assertIn("models.dev: HTTP 500", joined)
        self.assertIsInstance(result["message"], str)
        self.assertIn("Harness antwortet nicht", result["message"])
        self.assertIn("models.dev: HTTP 500", result["message"])
        self.assertFalse(self.cache.exists(), "Totalfehler schreibt keinen Cache")

    def test_models_dev_failure_is_partial_success_and_retry_fills_details(self):
        self.dev.return_value = refresh_dev(ok=False, error="models.dev nicht erreichbar")

        partial = self.cli.models_refresh()

        self.assertTrue(partial["ok"], "Harness-Daten bleiben brauchbar: " + str(partial))
        self.assertTrue(partial["partial"])
        self.assertTrue(partial["persisted"])
        self.assertTrue(any("models.dev nicht erreichbar" in error
                            for error in partial["errors"]))
        self.assertIn("models.dev nicht erreichbar", partial["message"])
        cache = json.loads(self.cache.read_text(encoding="utf-8"))
        self.assertEqual(REFRESH_IDS, cache["models"],
                         "Teildaten werden nicht verworfen")
        self.assertNotEqual(
            "models.dev",
            cache["info"]["openai/gpt-x"].get("quelldaten", {}).get("name", ""),
            "Ohne models.dev darf kein models.dev-Quellvermerk entstehen")

        self.dev.return_value = refresh_dev()
        full = self.cli.models_refresh()
        self.assertTrue(full["ok"], str(full))
        self.assertFalse(full["partial"])
        self.assertEqual([], full["errors"])
        cache = json.loads(self.cache.read_text(encoding="utf-8"))
        self.assertEqual("models.dev",
                         cache["info"]["openai/gpt-x"]["quelldaten"]["name"])

    def test_models_dev_failure_preserves_previously_retrieved_details_for_live_models(self):
        """Teilfehler darf bereits gespeicherte Details live Modelle nicht löschen."""
        ids = ["acme/alpha", "acme/beta", "acme/gamma"]
        self.harness.return_value = refresh_harness(models=ids)
        self.dev.return_value = refresh_dev(providers={"acme": {"models": {
            "alpha": {"name": "Acme Alpha",
                      "limit": {"context": 250000, "output": 16000},
                      "modalities": {"input": ["image"]},
                      "release_date": "2026-03-01", "last_updated": "2026-03-10",
                      "status": "stable",
                      "cost": {"input": 0.2, "output": 0.8}},
            "beta": {"name": "Acme Beta", "limit": {"context": 120000},
                     "status": "stable", "cost": {"input": 0.3, "output": 0.9}},
            "gamma": {"name": "Acme Gamma", "limit": {"context": 64000},
                      "status": "stable", "cost": {"input": 0.1, "output": 0.4}},
        }}})

        first = self.cli.models_refresh()
        self.assertTrue(first["ok"], str(first))
        self.assertFalse(first["partial"], str(first))
        saved = json.loads(self.cache.read_text(encoding="utf-8"))["info"]
        for model_id in ("acme/alpha", "acme/beta"):
            self.assertEqual("models.dev", saved[model_id]["quelldaten"]["name"],
                             model_id + " muss zuvor echte models.dev-Details haben")
            self.assertTrue(saved[model_id]["kontext"])
            self.assertEqual("bekannt", saved[model_id]["preis"]["status"])

        # Zweiter Lauf: alpha und beta bleiben live, gamma ist verschwunden;
        # models.dev ist nicht erreichbar.
        self.harness.return_value = refresh_harness(
            models=["acme/alpha", "acme/beta"])
        self.dev.return_value = refresh_dev(
            ok=False, error="models.dev nicht erreichbar")

        second = self.cli.models_refresh()

        self.assertTrue(second["ok"], str(second))
        self.assertTrue(second["partial"], str(second))
        self.assertTrue(second["persisted"], str(second))
        self.assertTrue(any("models.dev nicht erreichbar" in error
                            for error in second["errors"]), str(second))
        self.assertIn("models.dev nicht erreichbar", second["message"])
        cache = json.loads(self.cache.read_text(encoding="utf-8"))
        self.assertEqual(["acme/alpha", "acme/beta"], cache["models"])
        for model_id in ("acme/alpha", "acme/beta"):
            self.assertIn(model_id, cache["info"])
            for field in ("kontext", "quelldaten", "preis", "status",
                          "veroeffentlicht", "max_output"):
                self.assertEqual(
                    saved[model_id].get(field), cache["info"][model_id].get(field),
                    model_id + ": " + field
                    + " darf bei einem Teilfehler nicht verloren gehen")
            self.assertEqual("models.dev",
                             cache["info"][model_id]["quelldaten"]["name"])
            self.assertTrue(cache["info"][model_id]["kontext"])
            self.assertEqual("bekannt", cache["info"][model_id]["preis"]["status"])
        self.assertNotIn("acme/gamma", cache["models"])
        self.assertNotIn("acme/gamma", cache["info"])

    def test_unexpected_source_exception_does_not_escape_the_refresh(self):
        for target in (self.harness, self.dev):
            with self.subTest(target=target):
                self.cache.unlink(missing_ok=True)
                self.harness.side_effect = None
                self.dev.side_effect = None
                self.harness.return_value = refresh_harness()
                self.dev.return_value = refresh_dev()
                target.side_effect = RuntimeError("unerwarteter Fehler")

                result = self.cli.models_refresh()

                self.assertIsInstance(result, dict)
                self.assertTrue(any("unerwarteter Fehler" in error
                                    for error in result["errors"]), str(result))


class ModelsRefreshKeySyncTest(ModelsRefreshBackendFixture):
    """Refresh synchronisiert die gewählte Tresor-Auswahl vor dem Harness-Lesen.

    Vertrag (GH-357): ``vibe_models._sync_selected_key(state_dir)`` importiert
    ``vibe_keys`` lokal, ruft ``vibe_keys.sync(state_dir, "opencode")`` und
    liefert ``(ok, message)`` (bei fehlendem Modul oder Exception aus dem Sync
    ``(False, reason)`` statt eines Fehlers). ``models_refresh()`` ruft den
    Helper vor ``vibe_harness.list_models``; ``(False, message)`` wird als
    ``Key-Sync: <message>`` in ``errors`` gesammelt (``partial``), das Laden
    und Cachen der Harness-Modelle läuft weiter. Kein Secret ist echt: die
    Auswahl liegt nur im Fixture-State, der Sync selbst wird gepatcht.
    """

    PROVIDER = "opencode-go"
    SECRET = b"gh357-test-secret-not-real"

    def _create_selection(self):
        """Legt echte (Fake-)Tresorauswahl im Fixture-State an."""
        vault_key = base64.b64encode(os.urandom(32)).decode("ascii")
        environ = {"VIBE_KEYS_VAULT_KEY": vault_key}
        key_path = self.state / self.cli.vibe_keys.FILE_KEY_NAME
        key_path.write_text(vault_key + "\n", encoding="utf-8")
        key_path.chmod(0o600)
        self.cli.vibe_keys.add_entry(
            self.state, self.PROVIDER, self.PROVIDER, self.SECRET,
            environ=environ)
        self.cli.vibe_keys.select_entry(self.state, self.PROVIDER, environ=environ)
        selected = self.cli.vibe_keys.selected_entry(self.state)
        self.assertIsNotNone(selected, "Vorbedingung: Eintrag ist ausgewählt")
        self.assertEqual(self.PROVIDER, selected["provider"])
        return environ

    def _patch_sync_helper(self, return_value=None, side_effect=None):
        # create=True: Vor der Implementierung muss der Test am Vertrag
        # scheitern (Helper nie aufgerufen), nicht am Patch-Aufbau.
        sync_mock = mock.Mock(return_value=return_value, side_effect=side_effect)
        patcher = mock.patch.object(
            self.cli.vibe_models, "_sync_selected_key", sync_mock, create=True)
        patcher.start()
        self.addCleanup(patcher.stop)
        return sync_mock

    def _sync_helper(self):
        helper = getattr(self.cli.vibe_models, "_sync_selected_key", None)
        self.assertTrue(
            callable(helper),
            "vibe_models._sync_selected_key(state_dir) muss existieren")
        return helper

    @staticmethod
    def _passed_values(call):
        args, kwargs = call
        return [str(value) for value in args] + [str(value) for value in kwargs.values()]

    def test_refresh_calls_sync_selected_key_before_listing_models(self):
        self._create_selection()
        events = []

        def record_sync(*_args, **_kwargs):
            events.append("sync_selected_key")
            return True, "Provider synchronisiert (Test)"

        def record_list(*_args, **_kwargs):
            events.append("list_models")
            return refresh_harness(
                models=list(REFRESH_IDS) + ["opencode-go/test-modell"])

        sync_mock = self._patch_sync_helper(side_effect=record_sync)
        self.harness.side_effect = record_list

        result = self.cli.models_refresh()

        self.assertTrue(result["ok"], str(result))
        self.assertTrue(result["persisted"], str(result))
        self.assertFalse(result["partial"], str(result))
        self.assertEqual([], result["errors"], str(result))
        sync_mock.assert_called_once()
        self.assertIn(
            str(self.state), self._passed_values(sync_mock.call_args),
            "Sync erhält den State-Ordner: " + repr(sync_mock.call_args))
        self.assertEqual(
            ["sync_selected_key", "list_models"], events,
            "Die gewählte Auswahl muss vor dem Harness-Lesen synchronisiert "
            "sein, sonst fehlt ihr Provider in der Modellliste")
        cache = json.loads(self.cache.read_text(encoding="utf-8"))
        self.assertIn("opencode-go/test-modell", cache["models"])

    def test_sync_failure_is_partial_error_but_harness_models_are_cached(self):
        marker = "testmarker-sync-fehler"
        sync_mock = self._patch_sync_helper(
            return_value=(False, "Vault-Schlüssel nicht verfügbar: " + marker))

        result = self.cli.models_refresh()

        sync_mock.assert_called_once()
        self.assertTrue(result["persisted"], str(result))
        self.assertTrue(result["ok"], str(result))
        self.assertTrue(result["partial"], str(result))
        self.assertTrue(
            any(error.startswith("Key-Sync:") and marker in error
                for error in result["errors"]),
            "Fehler enthält 'Key-Sync: <message>': " + str(result))
        self.assertIn(marker, str(result.get("message", "")), str(result))
        cache = json.loads(self.cache.read_text(encoding="utf-8"))
        self.assertEqual(
            REFRESH_IDS, cache["models"],
            "Trotz Sync-Fehler bleiben brauchbare Harness-Modelle im Cache")

    def test_no_selection_sync_result_is_a_silent_noop_for_the_refresh(self):
        sync_mock = self._patch_sync_helper(return_value=(
            True, "Keine Auswahl vorhanden; Harness-Config unverändert"))

        result = self.cli.models_refresh()

        sync_mock.assert_called_once()
        self.assertTrue(result["ok"], str(result))
        self.assertTrue(result["persisted"], str(result))
        self.assertFalse(result["partial"], str(result))
        self.assertEqual([], result["errors"], str(result))
        cache = json.loads(self.cache.read_text(encoding="utf-8"))
        self.assertEqual(REFRESH_IDS, cache["models"])

    def test_sync_selected_key_without_selection_returns_true_writes_nothing(self):
        helper = self._sync_helper()
        auth_path = self.home / ".local" / "share" / "opencode" / "auth.json"

        with mock.patch.dict(os.environ, {"HOME": str(self.home)}):
            ok, message = helper(str(self.state))

        self.assertTrue(ok, str(message))
        self.assertIn("Keine Auswahl", str(message))
        self.assertFalse(
            auth_path.exists(),
            "Ohne Auswahl darf der Helper keine Harness-Config schreiben")

    def test_sync_selected_key_syncs_via_vibe_keys_and_swallows_its_exception(self):
        helper = self._sync_helper()
        self._create_selection()
        sync_mock = mock.Mock(
            side_effect=RuntimeError("testmarker-sync-raised"))
        with mock.patch.object(self.cli.vibe_keys, "sync", sync_mock):
            ok, message = helper(str(self.state))

        self.assertFalse(ok)
        self.assertIn("testmarker-sync-raised", str(message),
                      "Die Sync-Exception wird als Grund zurückgegeben, "
                      "nicht verschluckt und nicht geworfen")
        sync_mock.assert_called_once()
        passed = self._passed_values(sync_mock.call_args)
        self.assertIn(str(self.state), passed,
                      "vibe_keys.sync erhält den State: "
                      + repr(sync_mock.call_args))
        self.assertIn("opencode", passed,
                      "vibe_keys.sync erhält den Harness 'opencode': "
                      + repr(sync_mock.call_args))

    def test_sync_selected_key_returns_false_when_sync_module_unavailable(self):
        helper = self._sync_helper()

        with mock.patch.dict(sys.modules, {"vibe.vibe_keys": None}):
            ok, message = helper(str(self.state))

        self.assertFalse(ok)
        self.assertTrue(str(message).strip(),
                        "Fehlendes Sync-Modul wird als Grund gemeldet")

    def test_unexpected_helper_exception_does_not_escape_the_refresh(self):
        marker = "testmarker-helper-raised"
        sync_mock = self._patch_sync_helper(
            side_effect=RuntimeError(marker))

        result = self.cli.models_refresh()

        sync_mock.assert_called_once()
        self.assertTrue(result["persisted"], str(result))
        self.assertTrue(result["ok"], str(result))
        self.assertTrue(result["partial"], str(result))
        self.assertTrue(
            any(error.startswith("Key-Sync:") and marker in error
                for error in result["errors"]),
            "Auch eine werfende Helper-Exception wird gesammelt: "
            + str(result))
        self.assertIn(marker, str(result.get("message", "")), str(result))


class ModelsRefreshScheduleTest(ModelsRefreshBackendFixture):
    """``models_refresh_if_due`` und der Tages-Scheduler."""

    def canned(self, **changes):
        data = {"ok": True, "message": "Modelle aktualisiert", "errors": [],
                "models": list(REFRESH_IDS), "providers": ["openai"],
                "stand": self.ago(0), "persisted": True, "partial": False,
                "skipped": False}
        data.update(changes)
        return data

    def test_refresh_if_due_runs_when_the_cache_is_missing(self):
        with mock.patch.object(self.cli.vibe_models, "models_refresh",
                               return_value=self.canned()) as refresh:
            result = self.cli.models_refresh_if_due()

        self.assertFalse(result["skipped"])
        self.assertEqual(1, refresh.call_count)

    def test_refresh_if_due_skips_a_fresh_cache_without_touching_external_sources(self):
        self.write_cache(self.ago(60))
        with mock.patch.object(self.cli.vibe_models, "models_refresh",
                               return_value=self.canned()) as refresh:
            with mock.patch.object(self.cli.vibe_harness, "list_models",
                                   side_effect=AssertionError("kein Harness-Lauf")):
                result = self.cli.models_refresh_if_due()

        self.assertTrue(result["skipped"], str(result))
        self.assertEqual(0, refresh.call_count)

    def test_refresh_if_due_runs_for_stale_forced_and_malformed_stand(self):
        cases = (
            ("veraltet", lambda: self.write_cache(self.ago(90000)), {}),
            ("erzwungen", lambda: self.write_cache(self.ago(1)), {"force": True}),
            ("unlesbarer Stand", lambda: self.write_cache("kein Datum"), {}),
            ("fehlender Stand", lambda: self.write_cache(""), {}),
        )
        for label, prepare, kwargs in cases:
            with self.subTest(label=label):
                self.cache.unlink(missing_ok=True)
                prepare()
                with mock.patch.object(self.cli.vibe_models, "models_refresh",
                                       return_value=self.canned()) as refresh:
                    result = self.cli.models_refresh_if_due(**kwargs)
                self.assertFalse(result["skipped"], label)
                self.assertEqual(1, refresh.call_count, label)

    def test_scheduler_starts_immediately_ticks_and_can_be_stopped(self):
        events = []
        forced = []

        def on_tick(value):
            events.append(value)

        def fake_refresh_if_due(force=False, **_kwargs):
            forced.append(force)
            return self.canned(skipped=not force)

        with mock.patch.object(self.cli.vibe_models, "models_refresh",
                               return_value=self.canned()) as immediate:
            with mock.patch.object(self.cli.vibe_models, "models_refresh_if_due",
                                   side_effect=fake_refresh_if_due) as due:
                stop = self.cli.models_start_refresh_scheduler(
                    interval_seconds=0.02, on_tick=on_tick)
                self.assertIsInstance(stop, threading.Event)
                deadline = time.time() + 5
                while time.time() < deadline and len(events) < 3:
                    time.sleep(0.02)
                self.assertGreaterEqual(len(events), 3,
                                        "Der Scheduler meldet mehrere Läufe")
                self.assertTrue(immediate.called or any(forced),
                                "Der erste Lauf ist erzwungen")
                self.assertGreaterEqual(due.call_count, 2)
                stop.set()
                time.sleep(0.1)
                stopped_at = len(events)
                time.sleep(0.15)
                self.assertLessEqual(len(events), stopped_at + 1,
                                     "Nach dem Stoppt gibt es keine weiteren Ticks")

    def test_web_startup_wires_the_daily_refresh_scheduler(self):
        source = WEB.read_text(encoding="utf-8")
        startup = source.split('if __name__ == "__main__":', 1)[-1]
        self.assertRegex(
            startup, r"models_start_refresh_scheduler\s*\(",
            "Der Web-Start registriert den täglichen Modell-Refresh")


# ---------------------------------------------------------------------------
# GH-130: HTTP-Antwort des Refresh-Buttons (Aggregation und Teildaten)
# ---------------------------------------------------------------------------

MODELS_DEV_API_SAMPLE = {
    "openai": {"models": {
        "gpt-x": {"name": "GPT X", "limit": {"context": 200000},
                  "modalities": {"input": ["image"]},
                  "cost": {"input": 0.15, "output": 0.6}},
    }},
    "anthropic": {"models": {
        "claude-y": {"name": "Claude Y", "limit": {"context": 100000}},
    }},
}

FAKE_OPENCODE_REFRESH = """#!/usr/bin/env bash
case "$1" in
  --version)
    printf 'opencode 2.1.4\\n'
    exit 0
    ;;
  models)
    printf 'openai/gpt-x\\nanthropic/claude-y\\nopencode/neu\\n'
    exit 0
    ;;
esac
exit 2
"""


class ModelsDevApiDashboard(ModelsDashboard):
    """Server mit lokalem models.dev-Attrappen-JSON (kein Netzwerk)."""

    FAKE_SCRIPT = FAKE_OPENCODE_REFRESH

    @classmethod
    def setUpClass(cls):
        cls.dev_tmp = tempfile.TemporaryDirectory()
        cls.dev_file = Path(cls.dev_tmp.name) / "models-dev.json"
        cls.dev_file.write_text(
            json.dumps(MODELS_DEV_API_SAMPLE, ensure_ascii=False),
            encoding="utf-8")
        cls.saved_dev_url = os.environ.get("VIBE_MODELS_DEV_URL")
        os.environ["VIBE_MODELS_DEV_URL"] = cls.dev_file.as_uri()
        try:
            super().setUpClass()
        except Exception:
            cls.restore_dev_url()
            cleanup_temporary(cls.dev_tmp)
            raise

    @classmethod
    def restore_dev_url(cls):
        if cls.saved_dev_url is None:
            os.environ.pop("VIBE_MODELS_DEV_URL", None)
        else:
            os.environ["VIBE_MODELS_DEV_URL"] = cls.saved_dev_url

    @classmethod
    def tearDownClass(cls):
        try:
            super().tearDownClass()
        finally:
            cls.restore_dev_url()
            cleanup_temporary(cls.dev_tmp)

    def setUp(self):
        super().setUp()
        # Jeder Fall startet mit einer gültigen models.dev-Antwort; ein Fall,
        # der bewusst eine defekte Antwort schreibt, darf den nächsten nicht
        # beeinflussen (unabhängige Tests trotz gemeinsamem Server).
        self.dev_file.write_text(
            json.dumps(MODELS_DEV_API_SAMPLE, ensure_ascii=False),
            encoding="utf-8")

    def write_dev_answer(self, data):
        self.dev_file.write_text(json.dumps(data, ensure_ascii=False),
                                 encoding="utf-8")


class ModelsRefreshApiTest(ModelsDevApiDashboard):
    """POST /api/agents {action:'refresh_models'} liefert die Aggregation."""

    def test_successful_reply_has_errors_list_message_and_fresh_data(self):
        status, body = self.post("/api/agents", {"action": "refresh_models"})

        self.assertEqual(200, status, str(body))
        self.assertTrue(body["ok"], str(body))
        self.assertIn("errors", body)
        self.assertIsInstance(body["errors"], list)
        self.assertIsInstance(body["message"], str)
        self.assertTrue(body["message"].strip())
        self.assertEqual(["openai/gpt-x", "anthropic/claude-y", "opencode/neu"],
                         body["models"])
        self.assertEqual("GPT X",
                         body["model_details"]["openai/gpt-x"]["name"])
        self.assertEqual("models.dev",
                         body["model_details"]["openai/gpt-x"]["quelldaten"]["name"])

    def test_models_dev_failure_still_persists_models_and_reports_one_error(self):
        self.write_dev_answer({"ungueltig": "kein models-Objekt"})
        status, body = self.post("/api/agents", {"action": "refresh_models"})

        self.assertEqual(200, status, str(body))
        self.assertTrue(body["ok"], "Harness-Daten bleiben erhalten: " + str(body))
        self.assertTrue(body["errors"], "models.dev-Fehler erscheinen in errors")
        self.assertIn("models.dev", " ".join(str(e) for e in body["errors"])
                      + body["message"])
        self.assertEqual(3, len(body["models"]))
        cache = json.loads(
            (self.state / "models-cache.json").read_text(encoding="utf-8"))
        self.assertEqual(3, len(cache["models"]))

    def test_failed_refresh_reports_errors_without_data_and_retry_succeeds(self):
        _status, first = self.post("/api/agents", {"action": "refresh_models"})
        self.assertTrue(first["ok"], str(first))
        cache_path = self.state / "models-cache.json"
        before = cache_path.read_text(encoding="utf-8")
        stub = self.fake_bin / "opencode"
        stub.write_text(FAKE_OPENCODE_BROKEN, encoding="utf-8")
        try:
            status, body = self.post("/api/agents", {
                "action": "refresh_models"})
            self.assertFalse(body["ok"], str(body))
            self.assertIsInstance(body["errors"], list)
            self.assertTrue(body["errors"])
            self.assertTrue(body["message"].strip())
            self.assertNotIn("models", body)
            self.assertNotIn("model_details", body)
            self.assertEqual(before, cache_path.read_text(encoding="utf-8"))
        finally:
            stub.write_text(
                FAKE_OPENCODE_REFRESH.replace("{counter}", str(self.counter_file)),
                encoding="utf-8")
            stub.chmod(0o755)

        status, retried = self.post("/api/agents", {"action": "refresh_models"})
        self.assertEqual(200, status, str(retried))
        self.assertTrue(retried["ok"], str(retried))
        self.assertEqual([], retried["errors"])
        self.assertIn("opencode/neu", retried["models"])


# ---------------------------------------------------------------------------
# Security-Restart: Antwortfelder, Token-Erhalt, geordneter Neustart
# ---------------------------------------------------------------------------

class SecurityRestartTest(RestartDashboard):
    """POST /api/security {action:'restart'} (eigene Serverinstanz)."""

    def test_restart_answers_with_planned_port_bind_and_token_and_restarts(
            self):
        security = self.get_json("/api/security")
        self.assertTrue(
            security["restart_required"],
            "Vorbedingung: ui.json plant abweichenden Port")

        status, body = self.post("/api/security", {"action": "restart"})

        self.assertEqual(200, status, str(body))
        self.assertTrue(body["ok"], str(body))
        self.assertTrue(body.get("message"), str(body))
        self.assertEqual(self.planned_port, body.get("port"),
                         "Antwort nennt den geplanten Port aus ui.json")
        self.assertEqual("127.0.0.1", body.get("bind"),
                         "Antwort nennt die geplante Bind-Adresse")
        self.assertEqual(self.token, body.get("token"),
                         "Antwort nennt das aktuelle Session-Token")

        self.assertTrue(
            wait_for_port(self.planned_port),
            "Nach der Antwort dient der geplante Port wieder (Neustart)")
        token_file = self.log_dir / "web.token"
        self.assertEqual(
            self.token, token_file.read_text(encoding="utf-8").strip(),
            "Das Session-Token bleibt über den Neustart erhalten")
        # Ab hier dient der neu gestartete Prozess am geplanten Port.
        self.port = self.planned_port
        restarted = self.get_json("/api/security")
        self.assertFalse(
            restarted["restart_required"],
            "Nach dem Neustart stimmen geplanter und laufender Port überein")


class PrepareRuntimeTokenTest(unittest.TestCase):
    """prepare_runtime + VIBE_WEB_KEEP_TOKEN (In-Prozess, ohne Server)."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.root = Path(cls.tmp.name)
        cls.runtime = cls.root / "_logs"
        cls.runtime.mkdir(parents=True, exist_ok=True)
        cls.web = load_web_module(cls.runtime)

    @classmethod
    def tearDownClass(cls):
        cleanup_temporary(cls.tmp)
        # Das geladene Modul registriert bin/vibe als sys.modules["vibe"];
        # der Eintrag ist nur für diesen Test gültig.
        sys.modules.pop("vibe", None)

    def token_path(self):
        return self.runtime / "web.token"

    def test_keeps_the_existing_token_when_the_flag_is_set(self):
        self.token_path().write_text("BESTAND-TOKEN", encoding="utf-8")

        with mock.patch.dict(os.environ, {"VIBE_WEB_KEEP_TOKEN": "1"}):
            token, _instance = self.web.prepare_runtime(self.web.test_paths)

        self.assertEqual("BESTAND-TOKEN", token)
        self.assertEqual(
            "BESTAND-TOKEN",
            self.token_path().read_text(encoding="utf-8"))

    def test_generates_a_new_token_without_the_flag(self):
        self.token_path().write_text("BESTAND-TOKEN", encoding="utf-8")

        token, _instance = self.web.prepare_runtime(self.web.test_paths)

        self.assertNotEqual("BESTAND-TOKEN", token)
        self.assertEqual(
            token, self.token_path().read_text(encoding="utf-8"))


class PrepareRuntimeOwnerTest(unittest.TestCase):
    """prepare_runtime bindet die Laufzeit an den lebenden Webprozess."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(cleanup_temporary, self.tmp)
        self.root = Path(self.tmp.name)
        self.runtime = self.root / "_logs"
        self.runtime.mkdir()
        self.home = self.root / "home"
        self.home.mkdir()
        toolchain = self.root / "_toolchain"
        toolchain.mkdir()
        self.web = load_web_module(self.runtime)
        self.processes = []
        self.log_handles = []
        self.addCleanup(self.stop_processes)

    def stop_processes(self):
        for process in self.processes:
            if process.poll() is None:
                process.terminate()
                try:
                    process.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait(timeout=5)
        for handle in self.log_handles:
            if not handle.closed:
                handle.close()

    def web_env(self, port):
        return env_support.isolated_environ(
            VIBE=str(self.root),
            VIBE_NO_CONTAINER="1",
            HOME=str(self.home),
            VIBE_RUNTIME=str(self.runtime),
            VIBE_STATE=str(self.root / "_toolchain"),
            VIBE_INSTALL=str(self.root / "_toolchain"),
            VIBE_AGENTS_DIR=str(self.home / ".config" / "opencode" / "agents"),
            VIBE_CONFIG_FILE=str(self.home / ".config" / "vibe" / "config.json"),
            VIBE_GLOBAL_AGENTS=None,
            VIBE_WEB_KEEP_TOKEN=None,
            VIBE_UI_PORT=str(port),
            VIBE_UI_BIND="127.0.0.1",
            PYTHONPATH=str(SRC),
        )

    def start_web(self, port):
        log_path = self.root / ("web-" + str(port) + ".log")
        handle = open(log_path, "w", encoding="utf-8")
        self.log_handles.append(handle)
        process = subprocess.Popen(
            [sys.executable, str(WEB)],
            env=self.web_env(port),
            stdout=handle,
            stderr=subprocess.STDOUT,
            text=True,
        )
        self.processes.append(process)
        return process, log_path

    def health_at(self, port):
        try:
            connection = http.client.HTTPConnection("127.0.0.1", port, timeout=2)
            connection.request("GET", "/api/health")
            response = connection.getresponse()
            body = response.read()
            connection.close()
        except OSError:
            return None
        if response.status != 200:
            return None
        try:
            return json.loads(body)
        except ValueError:
            return None

    def wait_for(self, predicate, timeout=20):
        deadline = time.time() + timeout
        while time.time() < deadline:
            if predicate():
                return True
            time.sleep(0.1)
        return False

    def log_text(self, path):
        try:
            return path.read_text(encoding="utf-8")
        except OSError:
            return ""

    def start_owner(self):
        port = free_port()
        process, log_path = self.start_web(port)
        self.assertTrue(
            self.wait_for(lambda: self.health_at(port)),
            "Test-Dashboard startete nicht:\n" + self.log_text(log_path),
        )
        return process, port, self.health_at(port)

    def start_runtime_lock_holder(self, runtime):
        """Startet einen Kindprozess, der den Runtime-Lock hält und wartet."""
        script = (
            "import sys\n"
            "from vibe import vibe_storage\n"
            "path = vibe_storage.runtime_lock_path(sys.argv[1])\n"
            "if not vibe_storage.acquire_held_lock(path):\n"
            "    print('LOCK_FAILED', flush=True)\n"
            "    raise SystemExit(2)\n"
            "print('LOCKED', flush=True)\n"
            "sys.stdin.readline()\n"
        )
        process = subprocess.Popen(
            [sys.executable, "-c", script, str(runtime)],
            env=self.web_env(free_port()),
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
        )
        self.processes.append(process)
        self.log_handles.extend(
            stream for stream in (process.stdin, process.stdout) if stream is not None
        )
        line = process.stdout.readline().strip()
        if line != "LOCKED":
            rest = process.stdout.read()
            self.fail(
                "Lock-Halter konnte den Runtime-Lock nicht erwerben: "
                + repr(line + rest)
            )
        return process

    def start_fcntl_free_owner(self):
        """Startet einen Owner-Prozess mit deaktiviertem ``fcntl``."""
        script = (
            "import os, sys\n"
            "from vibe import vibe_paths, vibe_storage, vibe_web\n"
            "vibe_storage.fcntl = None\n"
            "paths = vibe_paths.resolve(environ=dict(os.environ))\n"
            "token, instance = vibe_web.prepare_runtime(paths)\n"
            "print('READY ' + instance, flush=True)\n"
            "sys.stdin.readline()\n"
        )
        process = subprocess.Popen(
            [sys.executable, "-c", script],
            env=self.web_env(free_port()),
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
        )
        self.processes.append(process)
        self.log_handles.extend(
            stream for stream in (process.stdin, process.stdout) if stream is not None
        )
        line = process.stdout.readline().strip()
        if not line.startswith("READY "):
            rest = process.stdout.read()
            self.fail(
                "fcntl-loser Owner startete nicht: " + repr(line + rest)
            )
        return process, line.split(" ", 1)[1]

    def test_live_owner_blocks_binding_without_fcntl(self):
        """Vorbedingung: Ein Owner-Prozess mit ``fcntl=None`` hält die
        Laufzeitbindung und lebt; Token, Instanz und ``web.owner`` sind
        geschrieben.

        Aktion: ``prepare_runtime`` im Testprozess ebenfalls mit
        ``fcntl=None`` aufrufen; danach den Owner beenden und erneut
        ``prepare_runtime`` mit ``fcntl=None`` aufrufen.

        Erwartung: Ohne ``fcntl`` greift der bisherige Lebend-Besitzer-Schutz:
        ``SystemExit`` mit "Dashboard läuft bereits", Token, Instanz und
        ``web.owner`` bleiben unverändert. Nach dem Ende des Owners ist die
        Übernahme möglich.
        """
        owner, instance = self.start_fcntl_free_owner()
        token_path = self.runtime / "web.token"
        instance_path = self.runtime / "web.instance"
        owner_path = self.runtime / "web.owner"
        token_before = token_path.read_text(encoding="utf-8").strip()
        instance_before = instance_path.read_text(encoding="utf-8").strip()
        owner_before = owner_path.read_text(encoding="utf-8")
        self.assertEqual(instance, instance_before)
        self.assertTrue(token_before)

        with mock.patch.object(self.web.vibe_storage, "fcntl", None):
            with self.assertRaises((SystemExit, RuntimeError)) as caught:
                self.web.prepare_runtime(self.web.test_paths)

        error = caught.exception
        message = str(error) if str(error) else str(getattr(error, "code", ""))
        self.assertIn("Dashboard läuft bereits", message)
        self.assertEqual(
            token_before, token_path.read_text(encoding="utf-8").strip()
        )
        self.assertEqual(
            instance_before, instance_path.read_text(encoding="utf-8").strip()
        )
        self.assertEqual(
            owner_before, owner_path.read_text(encoding="utf-8")
        )

        owner.terminate()
        owner.wait(timeout=5)
        with mock.patch.object(self.web.vibe_storage, "fcntl", None):
            token, new_instance = self.web.prepare_runtime(self.web.test_paths)
        self.addCleanup(
            self.web.release_runtime_owner, self.web.test_paths, new_instance
        )
        self.assertTrue(token)
        self.assertNotEqual(token_before, token)
        self.assertNotEqual(instance_before, new_instance)

    def test_runtime_lock_conflict_blocks_binding_without_pid_heuristics(self):
        """Vorbedingung: Ein Kindprozess hält den Runtime-Lock; Token,
        Instanz und ``web.owner`` eines früheren Laufs liegen mit toter PID
        (0) in der Laufzeit.

        Aktion: ``prepare_runtime`` im Testprozess aufrufen, danach den
        Lock-Halter beenden und erneut ``prepare_runtime`` aufrufen.

        Erwartung: Der Konflikt wird deterministisch über den Lock erkannt:
        ``SystemExit`` mit "Dashboard läuft bereits", ohne Token, Instanz oder
        ``web.owner`` zu verändern. Nach dem Ende des Halters ist die Übernahme
        möglich.
        """
        lock_path = self.runtime / "runtime.lock"
        token_path = self.runtime / "web.token"
        instance_path = self.runtime / "web.instance"
        owner_path = self.runtime / "web.owner"
        token_path.write_text("TOKEN-BESTAND\n", encoding="utf-8")
        instance_path.write_text("INSTANCE-BESTAND\n", encoding="utf-8")
        owner_record = {
            "pid": 0,
            "instance": "INSTANCE-BESTAND",
            "bind": "127.0.0.1",
            "port": 8787,
        }
        owner_path.write_text(
            json.dumps(owner_record) + "\n", encoding="utf-8"
        )
        holder = self.start_runtime_lock_holder(self.runtime)
        self.assertTrue(
            lock_path.exists(), "Der Runtime-Lock wurde nicht angelegt"
        )

        with self.assertRaises(SystemExit) as caught:
            self.web.prepare_runtime(self.web.test_paths)

        self.assertIn("Dashboard läuft bereits", str(caught.exception))
        self.assertEqual(
            "TOKEN-BESTAND", token_path.read_text(encoding="utf-8").strip()
        )
        self.assertEqual(
            "INSTANCE-BESTAND", instance_path.read_text(encoding="utf-8").strip()
        )
        self.assertEqual(
            owner_record, json.loads(owner_path.read_text(encoding="utf-8"))
        )

        holder.terminate()
        holder.wait(timeout=5)

        token, instance = self.web.prepare_runtime(self.web.test_paths)
        self.addCleanup(
            self.web.release_runtime_owner, self.web.test_paths, instance
        )
        self.assertTrue(token)
        self.assertTrue(instance)
        self.assertNotEqual("TOKEN-BESTAND", token)
        self.assertNotEqual("INSTANCE-BESTAND", instance)

    def test_live_owner_blocks_binding_and_preserves_instance_and_token(self):
        owner, port, health = self.start_owner()
        instance_before = health.get("instance")
        self.assertTrue(instance_before)
        instance_path = self.runtime / "web.instance"
        token_path = self.runtime / "web.token"
        instance_file_before = instance_path.read_text(encoding="utf-8").strip()
        token_before = token_path.read_text(encoding="utf-8").strip()
        self.assertEqual(instance_file_before, instance_before)

        with self.assertRaises((SystemExit, RuntimeError)) as caught:
            self.web.prepare_runtime(self.web.test_paths)

        error = caught.exception
        message = str(error) if str(error) else str(getattr(error, "code", ""))
        self.assertIn(instance_before, message)
        self.assertIn(f"http://127.0.0.1:{port}/", message)
        self.assertIn("vibe ui stop", message)
        self.assertEqual(
            instance_path.read_text(encoding="utf-8").strip(),
            instance_before,
        )
        self.assertEqual(
            token_path.read_text(encoding="utf-8").strip(),
            token_before,
        )
        after = self.health_at(port)
        self.assertIsNotNone(after)
        self.assertEqual(after.get("instance"), instance_before)
        owner_path = self.runtime / "web.owner"
        self.assertTrue(owner_path.exists())
        owner_text = owner_path.read_text(encoding="utf-8")
        self.assertIn(str(owner.pid), owner_text)
        self.assertIn(instance_before, owner_text)

    def test_dead_owner_is_taken_over(self):
        owner, port, health = self.start_owner()
        old_instance = health.get("instance")
        owner.kill()
        owner.wait(timeout=5)
        self.assertTrue(self.wait_for(lambda: self.health_at(port) is None, 5))

        token, instance = self.web.prepare_runtime(self.web.test_paths)

        self.assertTrue(token)
        self.assertTrue(instance)
        self.assertNotEqual(instance, old_instance)
        self.assertEqual(
            (self.runtime / "web.instance").read_text(encoding="utf-8").strip(),
            instance,
        )
        self.assertEqual(
            (self.runtime / "web.token").read_text(encoding="utf-8").strip(),
            token,
        )
        owner_path = self.runtime / "web.owner"
        self.assertTrue(
            owner_path.exists(),
            "prepare_runtime muss die Laufzeitbindung in web.owner festhalten",
        )
        owner_text = owner_path.read_text(encoding="utf-8")
        self.assertIn(str(os.getpid()), owner_text)
        self.assertIn(instance, owner_text)

    def test_repeated_preparation_in_the_same_process_stays_allowed(self):
        first_token, first_instance = self.web.prepare_runtime(self.web.test_paths)
        self.assertTrue(first_token)
        self.assertTrue(first_instance)

        second_token, second_instance = self.web.prepare_runtime(self.web.test_paths)

        self.assertTrue(second_token)
        self.assertTrue(second_instance)
        self.assertEqual(
            (self.runtime / "web.instance").read_text(encoding="utf-8").strip(),
            second_instance,
        )
        self.assertEqual(
            (self.runtime / "web.token").read_text(encoding="utf-8").strip(),
            second_token,
        )
        owner_path = self.runtime / "web.owner"
        self.assertTrue(
            owner_path.exists(),
            "prepare_runtime muss die Laufzeitbindung in web.owner festhalten",
        )
        owner_text = owner_path.read_text(encoding="utf-8")
        self.assertIn(str(os.getpid()), owner_text)


class BackendDuplicationSanityTest(unittest.TestCase):
    """Sanity-Check: Duplikate im Backend sind entfernt (Vertrag Punkt 5)."""

    def test_restart_required_security_data_and_reload_ui_data_exist_once(self):
        source = WEB.read_text(encoding="utf-8")
        for name in ("restart_required", "security_data", "reload_ui_data"):
            count = len(
                re.findall(r"^def " + name + r"\(", source, flags=re.M))
            self.assertEqual(
                1, count,
                name + " ist mehrfach definiert "
                "(toter Code wurde nicht entfernt)")


if __name__ == "__main__":
    unittest.main()
