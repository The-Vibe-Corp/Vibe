"""Setup-Assistent: Schrittzustände, Fortschritt und Web-API (ON-1).

Aufruf: python3 -m unittest tests.unit.test_setup -v

Die Unit-Fälle injizieren für jeden Schritt einen Probe; sie laufen ohne Netz,
ohne echten opencode und ohne Modellaufruf. Die API-Fälle starten ein eigenes
vibe-web auf einem freien Port mit isoliertem VIBE/HOME.
"""

import contextlib
import datetime
import http.client
import importlib.util
import json
import socket
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from tests.unit import env_support
from tests.unit.fixture_support import cleanup_temporary

REPO = Path(__file__).resolve().parents[2]
SRC = REPO / "src"
WEB = REPO / "bin" / "vibe-web.py"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from vibe import vibe_harness  # noqa: E402
from vibe import vibe_paths  # noqa: E402
from vibe import vibe_setup  # noqa: E402
from vibe import vibe_setup_opencode  # noqa: E402

# GH-339: Der Vibe-Agent ist ein eigener Pflichtschritt; ``finish`` fasst die
# Pflichtschritte als Abschluss zusammen.
REQUIRED_STEP_IDS = ("systemcheck", "opencode", "vibe_agent", "security", "workspace")
STEP_IDS = REQUIRED_STEP_IDS + ("finish",)
STEP_STATES = ("open", "done", "skipped", "error", "waiting")

NO_TOKEN = object()
USE_TOKEN = object()


def _load_secret_patterns():
    """Die Muster des Repo-Scanners für die Fortschrittsdatei wiederverwenden."""
    spec = importlib.util.spec_from_file_location(
        "vibe_check_no_secrets", REPO / "scripts" / "check-no-secrets.py"
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.PATTERNS


SECRET_PATTERNS = _load_secret_patterns()


def _free_port():
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def _paths(root):
    """Isolierte Paths ohne ``os.environ`` oder den current()-Cache zu berühren."""
    home = root / "home"
    environ = {
        "HOME": str(home),
        "VIBE": str(root),
        "VIBE_INSTALL": str(root / "_toolchain"),
        "VIBE_RUNTIME": str(root / "_logs"),
        "VIBE_STATE": str(root / "_toolchain"),
        "VIBE_DATA": str(root / "_data"),
        "VIBE_CONFIG_FILE": str(home / ".config" / "vibe" / "config.json"),
    }
    return vibe_paths.resolve(environ=environ)


def _probe(state, code="", params=None, message="", hint=""):
    """Baut einen deterministischen Probe mit dem Vertragsrückgabemuster."""
    payload = {
        "state": state,
        "code": code or "probe_" + state,
        "params": dict(params or {}),
        "message": message,
        "hint": hint,
    }

    def probe(_paths_for_probe):
        return dict(payload)

    return probe


def _probes(**overrides):
    # ``finish`` wird abgeleitet, nicht per Probe injiziert; der interne
    # Projekt-Probe bleibt für ``first_run`` injizierbar.
    probes = {step: _probe("open") for step in REQUIRED_STEP_IDS}
    probes.update(overrides)
    return probes


def _counting_probes(calls):
    """Probes wie ``_probes``, die jeden Aufruf mit der Schritt-ID notieren.

    Die injizierten Probes sind die etablierte Naht von ``vibe_setup``:
    Wer einen Probe aufruft, wertet die Detection aus (für den
    Systemcheck-Schritt also auch den frischen Subprozess-Lauf). Zählen
    beweist daher das Auswertungsverhalten, ohne eine interne
    Hilfsfunktion des Moduls nachzubauen.
    """
    probes = {}
    for step_id in REQUIRED_STEP_IDS + ("project",):
        base = _probe("open", code=step_id + "_open")

        def counting(_paths_for_probe, step_id=step_id, base=base):
            calls.append(step_id)
            return base(_paths_for_probe)

        probes[step_id] = counting
    return probes


def _step(result, step_id):
    for step in result["steps"]:
        if step["id"] == step_id:
            return step
    raise AssertionError("Schritt fehlt in der Antwort: " + step_id + " " + repr(result))


def _error_code(error):
    code = getattr(error, "code", None)
    if code is None and error.args:
        code = error.args[0]
    return code


def _is_iso_timestamp(value):
    if not isinstance(value, str) or not value:
        return False
    try:
        datetime.datetime.fromisoformat(value)
    except ValueError:
        return False
    return True


def _fake_secrets():
    """Zusammengesetzt, damit diese Testdatei selbst kein Geheimnis trägt."""
    return (
        "ghp_" + "ABCDEFGHIJ" + "KLMNOPQRST" + "UVWXYZabcd",
        "sk-" + "Q7mZ4tR9xL" + "2pV8nB6kZa" + "ertyuiop12",
        "password" + "=\"" + "geheimwert" + "1234567890" + "\"",
    )


class SetupFixture(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        (self.root / "home").mkdir()
        self.paths = _paths(self.root)

    def tearDown(self):
        cleanup_temporary(self.tmp)

    def progress_file(self):
        return Path(vibe_setup.progress_path(self.paths))


class StepStateTest(SetupFixture):
    """Zustandsberechnung je Schritt aus injizierten Probes."""

    def test_constants_match_the_six_step_contract(self):
        self.assertEqual(STEP_IDS, tuple(vibe_setup.STEP_IDS))
        self.assertEqual(STEP_STATES, tuple(vibe_setup.STEP_STATES))
        self.assertEqual(
            ("systemcheck", "opencode", "vibe_agent", "security", "workspace",
             "finish"),
            tuple(vibe_setup.STEP_IDS),
            "Der Vibe-Agent folgt direkt auf OpenCode und vor der Sicherheit")

    def test_each_required_step_reports_injected_state_code_and_params(self):
        for step_id in REQUIRED_STEP_IDS:
            for state in STEP_STATES:
                with self.subTest(step=step_id, state=state):
                    probes = _probes(
                        **{step_id: _probe(state, code="probe_" + state,
                                          params={"wert": state})}
                    )
                    result = vibe_setup.state(paths=self.paths, probes=probes)
                    entry = _step(result, step_id)
                    self.assertEqual(state, entry["state"])
                    self.assertEqual("probe_" + state, entry["code"])
                    self.assertEqual({"wert": state}, entry["params"])

    def test_probe_exception_becomes_step_error(self):
        for step_id in REQUIRED_STEP_IDS:
            with self.subTest(step=step_id):
                marker = "kaputt-" + step_id

                def broken(_paths_for_probe, marker=marker):
                    raise RuntimeError(marker)

                probes = _probes(**{step_id: broken})
                result = vibe_setup.state(paths=self.paths, probes=probes)
                entry = _step(result, step_id)
                self.assertEqual("error", entry["state"])
                self.assertEqual(step_id + "_error", entry["code"])
                self.assertIn(marker, json.dumps(entry["params"], ensure_ascii=False))

    def test_state_shape_order_and_counts(self):
        probes = _probes(**{step: _probe("done") for step in REQUIRED_STEP_IDS})
        result = vibe_setup.state(paths=self.paths, probes=probes)

        for key in ("ok", "saved", "seen", "first_run", "conflict", "done",
                    "total", "opencode_version", "steps"):
            self.assertIn(key, result)
        self.assertTrue(result["ok"])
        self.assertEqual(STEP_IDS, tuple(step["id"] for step in result["steps"]))
        self.assertEqual(6, result["total"])
        self.assertEqual(6, result["done"])
        self.assertEqual("done", _step(result, "finish")["state"])

    def test_state_does_not_write_a_progress_file(self):
        probes = _probes(**{step: _probe("done") for step in REQUIRED_STEP_IDS})

        vibe_setup.state(paths=self.paths, probes=probes)

        self.assertFalse(self.progress_file().exists())


class DetectionTest(SetupFixture):
    """Erkennung gewinnt über gespeichertem Zustand; Umgebung wird neu gelesen."""

    def test_stored_skip_stays_skipped_until_detection_is_done(self):
        open_probes = _probes()
        vibe_setup.update("skip", step="opencode", paths=self.paths, probes=open_probes)

        stored = vibe_setup.state(paths=self.paths, probes=open_probes)
        self.assertEqual("skipped", _step(stored, "opencode")["state"])

        done_probes = _probes(
            opencode=_probe("done", code="opencode_ready",
                            params={"version": "1.2.3"})
        )
        detected = vibe_setup.state(paths=self.paths, probes=done_probes)
        self.assertEqual("done", _step(detected, "opencode")["state"])
        self.assertEqual("opencode_ready", _step(detected, "opencode")["code"])
        self.assertEqual("1.2.3", detected["opencode_version"])

    def test_changed_environment_recomputes_a_stored_done_step(self):
        done_probes = _probes(
            opencode=_probe("done", params={"version": "2.0.0"})
        )
        vibe_setup.update("sync", paths=self.paths, probes=done_probes)

        waiting = _probes(opencode=_probe("waiting", code="opencode_missing"))
        result = vibe_setup.state(paths=self.paths, probes=waiting)

        self.assertEqual("waiting", _step(result, "opencode")["state"])
        self.assertEqual("opencode_missing", _step(result, "opencode")["code"])

    def test_skip_of_a_detected_done_step_stays_done(self):
        probes = _probes(
            workspace=_probe("done", code="workspace_ok")
        )

        vibe_setup.update("skip", step="workspace", paths=self.paths, probes=probes)
        result = vibe_setup.state(paths=self.paths, probes=probes)

        self.assertEqual("done", _step(result, "workspace")["state"])

    def test_seen_and_reset_do_not_evaluate_detection(self):
        """Vorbedingung: zählende Probes für alle Pflichtschritte und den
        internen Projekt-Probe (``_counting_probes``).
        Aktion: ``update`` mit ``seen`` bzw. ``reset``.
        Erwartung: Kein Probe läuft — insbesondere kein Systemcheck und
        damit kein frischer Subprozess-Lauf —, weil diese Aktionen die
        Detection nicht auswerten. Rückgabeform (Schrittliste) und
        Schreibverhalten (``seen``-Flag bzw. geleerte Schritte in der
        Fortschrittsdatei) bleiben unverändert.
        """
        for action, expected_seen in (("seen", True), ("reset", False)):
            with self.subTest(action=action):
                calls = []

                result = vibe_setup.update(
                    action, paths=self.paths, probes=_counting_probes(calls)
                )

                self.assertEqual([], calls, action)
                self.assertTrue(result["ok"], result)
                self.assertEqual(expected_seen, result["seen"], result)
                self.assertEqual(
                    STEP_IDS,
                    tuple(step["id"] for step in result["steps"]),
                    result,
                )
                stored = json.loads(
                    self.progress_file().read_text(encoding="utf-8")
                )
                self.assertEqual(expected_seen, stored["seen"], stored)
                if action == "reset":
                    self.assertEqual({}, stored["steps"], stored)

    def test_sync_and_skip_still_evaluate_detection(self):
        """Vorbedingung: zählende Probes wie oben.
        Aktion: ``sync`` und ein ``skip`` des Systemcheck-Schritts selbst.
        Erwartung: Die Detection läuft weiterhin — bei ``sync`` für alle
        Pflichtschritte, beim ``skip`` mindestens für den übersprungenen
        Systemcheck, dessen Ergebnis über done/skip entscheidet.
        """
        for action, step in (("sync", None), ("skip", "systemcheck")):
            with self.subTest(action=action, step=step):
                calls = []

                result = vibe_setup.update(
                    action,
                    step=step,
                    paths=self.paths,
                    probes=_counting_probes(calls),
                )

                self.assertTrue(result["ok"], result)
                self.assertIn("systemcheck", calls)
                if action == "sync":
                    self.assertEqual(
                        set(REQUIRED_STEP_IDS) | {"project"}, set(calls)
                    )


class OpencodeAccessProbeTest(SetupFixture):
    """GH-492: Der OpenCode-Schritt ist erst mit verbundenem Zugang erledigt.

    Die Installation (``vibe_harness.probe``) und der Zugang werden an der
    Modulnaht ersetzt, sodass kein echtes ``opencode`` und kein Netz nötig
    sind. Der Zugang läuft über die leichte Prüfung
    ``vibe_setup_opencode.access_connected``; der volle
    ``state``-Payload wird zusätzlich ersetzt, damit derselbe Fall auch
    gegen den bisherigen ``state``-Pfad desselben Ergebnisses geprüft
    werden kann (beide Nahten liefern dieselbe ``connected``-Aussage).
    """

    VERSION = "2.7.0"

    def _harness(self, status, version=""):
        return {
            "status": status,
            "version": version,
            "installed": status != "missing",
            "message": "",
        }

    def _access(self, letter, connected, providers=(), keyless=False):
        """Minimaler, vertragstreuer ``vibe_setup_opencode.state``-Payload."""
        return {
            "state": letter,
            "access": {
                "connected": connected,
                "keyless": keyless,
                "keyless_models": (
                    ["opencode/deepseek-v4.1-flash-free"] if keyless else []
                ),
                "providers": [
                    {"id": provider, "connected": True}
                    for provider in providers
                ],
            },
            "opencode": {
                "installed": letter != "A",
                "version": self.VERSION if letter == "F" else "",
                "status": {"A": "missing", "B": "unknown",
                           "F": "ready"}.get(letter, "unknown"),
            },
        }

    @contextlib.contextmanager
    def _patched_opencode_probe(self, harness_result, opencode_state):
        # ``_opencode_probe`` fragt den Zugang künftig über das leichte
        # ``access_connected`` ab; der volle ``state`` bleibt als Naht für
        # den bisherigen Pfad gepatcht. Beide liefern dieselbe Aussage:
        # verbunden genau dann, wenn der Payload ``access.connected`` sagt.
        connected = bool((opencode_state.get("access") or {}).get("connected"))
        with contextlib.ExitStack() as stack:
            stack.enter_context(mock.patch.object(
                vibe_harness, "probe", return_value=harness_result))
            stack.enter_context(mock.patch.object(
                vibe_setup_opencode, "state", return_value=opencode_state))
            stack.enter_context(mock.patch.object(
                vibe_setup_opencode, "access_connected",
                return_value=connected, create=True))
            # Falls der Probe den Zugang über eine direkte Funktionsreferenz
            # im ``vibe_setup``-Modul holt, muss auch diese Naht ersetzt sein.
            for attr in ("_opencode_state", "setup_opencode_state",
                         "_setup_opencode_state"):
                if hasattr(vibe_setup, attr):
                    stack.enter_context(mock.patch.object(
                        vibe_setup, attr, return_value=opencode_state))
            yield

    def _real_opencode_probes(self):
        """Injizierte Probes für alle Pflichtschritte außer ``opencode``.

        Fehlt ``opencode`` im Dict, nutzt ``state``/``update`` den echten
        ``_opencode_probe`` — genau der Pfad, der hier geprüft werden soll.
        """
        probes = _probes(
            systemcheck=_probe("done", code="systemcheck_ok"),
            vibe_agent=_probe("done", code="vibe_agent_ready"),
            security=_probe("done", code="security_ok"),
            workspace=_probe("done", code="workspace_ok"),
        )
        probes.pop("opencode", None)
        return probes

    def test_opencode_probe_requires_connected_access_for_done(self):
        cases = (
            (
                "ready_without_access",
                self._harness("ready", self.VERSION),
                self._access("D", False),
                "open",
                "opencode_access_missing",
                self.VERSION,
            ),
            (
                "ready_with_connected_provider",
                self._harness("ready", self.VERSION),
                self._access("F", True, providers=("opencode",)),
                "done",
                "opencode_ready",
                self.VERSION,
            ),
            (
                "ready_with_keyless_free_model",
                self._harness("ready", self.VERSION),
                self._access("F", True, keyless=True),
                "done",
                "opencode_ready",
                self.VERSION,
            ),
            (
                "unknown_version_without_access",
                self._harness("unknown"),
                self._access("D", False),
                "open",
                "opencode_access_missing",
                None,
            ),
            (
                # Real meldet ``vibe_setup_opencode.state`` bei unbekannter
                # Version B, auch wenn ein Anbieter verbunden ist; für den
                # Schritt zählt der verbundene Zugang (``access.connected``),
                # nicht allein der Buchstabe F.
                "unknown_version_with_connected_access",
                self._harness("unknown"),
                self._access("B", True, providers=("opencode",)),
                "done",
                "opencode_unknown_version",
                None,
            ),
            (
                "missing_opencode",
                self._harness("missing"),
                self._access("A", False),
                "waiting",
                "opencode_missing",
                None,
            ),
        )
        for label, harness, access, state, code, version in cases:
            with self.subTest(case=label):
                with self._patched_opencode_probe(harness, access):
                    probe = vibe_setup._opencode_probe(self.paths)

                self.assertEqual(state, probe["state"], probe)
                self.assertEqual(code, probe["code"], probe)
                if version is None:
                    self.assertFalse(probe["params"].get("version"), probe)
                else:
                    self.assertEqual(version, probe["params"].get("version"),
                                     probe)

    def test_installed_without_access_stays_open_but_version_is_kept(self):
        harness = self._harness("ready", self.VERSION)
        access = self._access("D", False)
        probes = self._real_opencode_probes()

        with self._patched_opencode_probe(harness, access):
            result = vibe_setup.state(paths=self.paths, probes=probes)
            entry = _step(result, "opencode")
            self.assertEqual("open", entry["state"], entry)
            self.assertEqual("opencode_access_missing", entry["code"], entry)
            self.assertEqual(self.VERSION, entry["params"].get("version"),
                             entry)
            self.assertEqual(self.VERSION, result["opencode_version"], result)
            # Die vier übrigen Pflichtschritte sind erledigt; ``opencode``
            # und ``finish`` bleiben offen und zählen nicht als erledigt.
            self.assertEqual(4, result["done"], result)
            finish = _step(result, "finish")
            self.assertEqual("open", finish["state"], finish)
            self.assertEqual("finish_open", finish["code"], finish)

            vibe_setup.update("sync", paths=self.paths, probes=probes)

        stored = json.loads(self.progress_file().read_text(encoding="utf-8"))
        self.assertEqual(self.VERSION, stored.get("opencode_version"), stored)
        # Nur ``done``/``skipped`` werden gespeichert; der offene
        # OpenCode-Schritt darf dort nicht als erledigt auftauchen.
        self.assertNotIn("opencode", stored.get("steps") or {}, stored)

        with self._patched_opencode_probe(harness, access):
            fresh = vibe_setup.state(paths=self.paths, probes=probes)
        self.assertEqual("open", _step(fresh, "opencode")["state"], fresh)
        self.assertEqual(self.VERSION, fresh["opencode_version"], fresh)

    def test_installed_with_connected_access_is_done_and_version_stored(self):
        harness = self._harness("ready", self.VERSION)
        access = self._access("F", True, providers=("opencode",))
        probes = self._real_opencode_probes()

        with self._patched_opencode_probe(harness, access):
            result = vibe_setup.state(paths=self.paths, probes=probes)
            entry = _step(result, "opencode")
            self.assertEqual("done", entry["state"], entry)
            self.assertEqual("opencode_ready", entry["code"], entry)
            self.assertEqual(self.VERSION, entry["params"].get("version"),
                             entry)
            self.assertEqual(self.VERSION, result["opencode_version"], result)
            self.assertEqual(6, result["done"], result)
            self.assertEqual("done", _step(result, "finish")["state"], result)

            vibe_setup.update("sync", paths=self.paths, probes=probes)

        stored = json.loads(self.progress_file().read_text(encoding="utf-8"))
        self.assertEqual(self.VERSION, stored.get("opencode_version"), stored)
        self.assertEqual(
            "done", stored["steps"]["opencode"]["state"], stored)


class FinishStepTest(SetupFixture):
    """GH-341: ``finish`` bündelt die Pflichtschritte als Abschluss."""

    FINISH_READY_MESSAGE = (
        "Die Pflichtschritte sind erledigt. "
        "Die nächsten Schritte sind optional."
    )

    def finish_state(self, **overrides):
        probes = {step: _probe("done") for step in REQUIRED_STEP_IDS}
        probes.update(overrides)
        result = vibe_setup.state(paths=self.paths, probes=probes)
        return _step(result, "finish"), result

    def test_finish_is_done_when_all_required_steps_are_done(self):
        finish, result = self.finish_state()

        self.assertEqual("done", finish["state"])
        self.assertEqual("finish_ready", finish["code"])
        self.assertEqual(self.FINISH_READY_MESSAGE, finish["message"])
        self.assertEqual("finish", result["steps"][-1]["id"])

    def test_finish_stays_open_while_a_required_step_is_open_waiting_or_error(self):
        for step_id in ("workspace", "vibe_agent"):
            for state in ("open", "waiting", "error"):
                with self.subTest(step=step_id, state=state):
                    finish, _result = self.finish_state(
                        **{step_id: _probe(state, code=step_id + "_" + state)})
                    self.assertEqual("open", finish["state"])
                    self.assertNotEqual("finish_ready", finish["code"])

    def test_finish_is_done_when_required_steps_are_done_or_skipped(self):
        open_probes = _probes()
        vibe_setup.update(
            "skip", step="systemcheck", paths=self.paths, probes=open_probes)
        vibe_setup.update(
            "skip", step="opencode", paths=self.paths, probes=open_probes)

        finish, result = self.finish_state(
            systemcheck=_probe("open"),
            opencode=_probe("open"),
            security=_probe("done", code="security_ok"))

        self.assertEqual("skipped", _step(result, "systemcheck")["state"])
        self.assertEqual("skipped", _step(result, "opencode")["state"])
        self.assertEqual("done", finish["state"])
        self.assertEqual("finish_ready", finish["code"])

    def test_stored_skip_on_finish_stays_skipped(self):
        vibe_setup.update(
            "skip", step="finish", paths=self.paths, probes=_probes())

        finish, _result = self.finish_state()

        self.assertEqual("skipped", finish["state"])

    def test_project_and_package_are_no_setup_steps_anymore(self):
        for step in ("project", "package"):
            with self.subTest(step=step):
                with self.assertRaises(vibe_setup.SetupError) as raised:
                    vibe_setup.update(
                        "skip", step=step, paths=self.paths, probes=_probes())
                self.assertEqual("unknown_step", _error_code(raised.exception))


class PersistenceTest(SetupFixture):
    """Fortschritt übersteht einen frischen state()-Aufruf (Server-Neustart)."""

    def test_load_progress_tolerates_a_missing_or_corrupt_file(self):
        missing = vibe_setup.load_progress(paths=self.paths)
        self.assertIsInstance(missing, dict)
        self.assertFalse(missing.get("steps"))

        self.progress_file().write_text("kein json", encoding="utf-8")
        corrupt = vibe_setup.load_progress(paths=self.paths)
        self.assertIsInstance(corrupt, dict)
        self.assertFalse(corrupt.get("steps"))

    def test_progress_round_trip_after_a_fresh_state_call(self):
        probes = _probes(
            security=_probe("done", code="security_ok"),
            opencode=_probe("done", code="opencode_ready",
                            params={"version": "1.2.3"}),
        )
        vibe_setup.update("sync", paths=self.paths, probes=probes)

        self.assertTrue(self.progress_file().exists())
        stored = json.loads(self.progress_file().read_text(encoding="utf-8"))
        self.assertEqual(2, stored["schema"])
        self.assertIsNone(stored["sandbox_consent"])
        self.assertEqual("1.2.3", stored["opencode_version"])
        self.assertTrue(stored["checksum"].startswith("sha256:"))
        self.assertTrue(_is_iso_timestamp(stored["updated"]))
        for step_id in ("security", "opencode"):
            self.assertIn(step_id, stored["steps"])
            self.assertEqual("done", stored["steps"][step_id]["state"])
            self.assertTrue(_is_iso_timestamp(stored["steps"][step_id]["updated"]))

        fresh = vibe_setup.state(paths=self.paths, probes=probes)
        self.assertEqual("1.2.3", fresh["opencode_version"])
        self.assertEqual("done", _step(fresh, "security")["state"])
        self.assertEqual("done", _step(fresh, "opencode")["state"])
        self.assertTrue(_is_iso_timestamp(_step(fresh, "security")["updated"]))

    def test_old_five_step_progress_still_loads_and_new_step_stays_open(self):
        """GH-339: Eine Datei aus dem Vertrag ohne ``vibe_agent`` bleibt gültig.

        Alte Einträge (samt entfernter ``project``/``package``-Schritte) werden
        übernommen, soweit sie aktuellen Schritten entsprechen; der neue
        Pflichtschritt startet offen und blockiert den Abschluss.
        """
        body = {
            "schema": vibe_setup.SCHEMA,
            "steps": {
                "workspace": {"state": "skipped",
                              "updated": "2026-01-01T00:00:00+00:00"},
                "project": {"state": "done",
                            "updated": "2026-01-01T00:00:00+00:00"},
                "package": {"state": "done",
                            "updated": "2026-01-01T00:00:00+00:00"},
            },
            "opencode_version": "1.2.3",
            "seen": True,
            "updated": "2026-01-01T00:00:00+00:00",
            "sandbox_consent": None,
            "cards": {},
        }
        self.progress_file().write_text(
            json.dumps({**body, "checksum": vibe_setup._checksum(body)}),
            encoding="utf-8",
        )

        loaded = vibe_setup.load_progress(paths=self.paths)
        self.assertFalse(loaded["conflict"])
        self.assertEqual("skipped", loaded["steps"]["workspace"]["state"])
        self.assertNotIn("project", loaded["steps"])
        self.assertNotIn("package", loaded["steps"])

        result = vibe_setup.state(paths=self.paths, probes=_probes())
        self.assertEqual("open", _step(result, "vibe_agent")["state"])
        self.assertEqual("skipped", _step(result, "workspace")["state"])
        self.assertEqual("open", _step(result, "finish")["state"])


class ConflictTest(SetupFixture):
    """Prüfsummenkonflikt nach fremder Änderung der Fortschrittsdatei."""

    def _tamper(self, probes):
        vibe_setup.update("sync", paths=self.paths, probes=probes)
        data = json.loads(self.progress_file().read_text(encoding="utf-8"))
        data["steps"]["workspace"] = {
            "state": "done",
            "updated": "2020-01-01T00:00:00+00:00",
        }
        self.progress_file().write_text(
            json.dumps(data, ensure_ascii=False), encoding="utf-8"
        )

    def test_foreign_change_is_reported_and_its_steps_are_ignored(self):
        probes = _probes()
        self._tamper(probes)

        result = vibe_setup.state(paths=self.paths, probes=probes)

        self.assertTrue(result["conflict"])
        self.assertEqual("open", _step(result, "workspace")["state"])

    def test_skip_sync_and_seen_are_refused_on_conflict(self):
        probes = _probes()
        self._tamper(probes)
        before = self.progress_file().read_bytes()

        for action, step in (("skip", "workspace"), ("sync", None),
                             ("seen", None)):
            with self.subTest(action=action):
                with self.assertRaises(vibe_setup.SetupError) as raised:
                    vibe_setup.update(
                        action, step=step, paths=self.paths, probes=probes
                    )
                self.assertEqual("progress_conflict", _error_code(raised.exception))

        self.assertEqual(before, self.progress_file().read_bytes())

    def test_reset_may_overwrite_a_conflicted_file(self):
        probes = _probes()
        self._tamper(probes)

        vibe_setup.update("reset", paths=self.paths, probes=probes)

        result = vibe_setup.state(paths=self.paths, probes=probes)
        self.assertFalse(result["conflict"])
        data = json.loads(self.progress_file().read_text(encoding="utf-8"))
        self.assertEqual(2, data["schema"])
        self.assertIsNone(data["sandbox_consent"])
        self.assertEqual({}, data["steps"])


class FirstRunTest(SetupFixture):
    """Auto-Redirect nur beim allerersten Start."""

    def test_first_run_needs_no_file_and_no_project(self):
        # ``project`` ist kein Schritt mehr, bleibt aber als interner Probe für
        # die Erststart-Erkennung injizierbar.
        open_probes = _probes(project=_probe("open"))
        self.assertTrue(
            vibe_setup.state(paths=self.paths, probes=open_probes)["first_run"]
        )

        project_done = _probes(
            project=_probe("done", code="project_ok", params={"count": 1})
        )
        self.assertFalse(
            vibe_setup.state(paths=self.paths, probes=project_done)["first_run"]
        )
        self.assertFalse(self.progress_file().exists(), "state() darf nicht schreiben")

    def test_first_run_is_false_after_seen(self):
        probes = _probes()
        result = vibe_setup.update("seen", paths=self.paths, probes=probes)

        self.assertTrue(result["seen"])
        self.assertFalse(result["first_run"])
        self.assertTrue(json.loads(self.progress_file().read_text())["seen"])
        fresh = vibe_setup.state(paths=self.paths, probes=probes)
        self.assertTrue(fresh["seen"])
        self.assertFalse(fresh["first_run"])

    def test_first_run_is_false_once_a_progress_file_exists(self):
        probes = _probes()
        vibe_setup.update("skip", step="systemcheck", paths=self.paths, probes=probes)

        self.assertFalse(
            vibe_setup.state(paths=self.paths, probes=probes)["first_run"]
        )

    def test_reset_without_step_writes_a_valid_file_and_stops_auto_redirect(self):
        probes = _probes()
        vibe_setup.update("skip", step="security", paths=self.paths, probes=probes)
        self.assertTrue(self.progress_file().exists())

        vibe_setup.update("reset", paths=self.paths, probes=probes)

        data = json.loads(self.progress_file().read_text(encoding="utf-8"))
        self.assertEqual(2, data["schema"])
        self.assertIsNone(data["sandbox_consent"])
        self.assertEqual({}, data["steps"])
        self.assertFalse(data["seen"])
        result = vibe_setup.state(paths=self.paths, probes=probes)
        self.assertFalse(result["conflict"])
        self.assertFalse(result["first_run"])


class NoSecretsTest(SetupFixture):
    """Die Fortschrittsdatei enthält keine Tokens, Schlüssel oder Passwörter."""

    def test_progress_file_contains_no_secret_patterns(self):
        secrets = _fake_secrets()
        detail = " ".join(secrets)
        probes = _probes(
            **{
                step: _probe(
                    "done",
                    code="opencode_ready" if step == "opencode" else "probe_ok",
                    params={"version": "1.2.3"} if step == "opencode"
                    else {"detail": detail},
                    message=detail,
                    hint=detail,
                )
                for step in STEP_IDS
            }
        )

        vibe_setup.update("sync", paths=self.paths, probes=probes)
        # ``workspace`` ist ein echter Schritt; ``project`` gibt es seit GH-341
        # nicht mehr. Übersprungen wird weiterhin ein regulärer Schritt.
        vibe_setup.update("skip", step="workspace", paths=self.paths, probes=probes)

        text = self.progress_file().read_text(encoding="utf-8")
        for label, pattern in SECRET_PATTERNS:
            with self.subTest(pattern=label):
                self.assertIsNone(
                    pattern.search(text),
                    "Fortschrittsdatei enthält " + label + ": " + text,
                )
        stored = json.loads(text)
        self.assertEqual(
            {
                "schema", "steps", "opencode_version", "seen", "updated",
                "checksum", "sandbox_consent", "cards", "project_guide",
            },
            set(stored),
        )
        for entry in stored["steps"].values():
            self.assertTrue(set(entry) <= {"state", "updated"}, entry)


class CardPersistenceTest(SetupFixture):
    """GH-297: Das zusätzliche Feld ``cards`` im Fortschritt.

    Alte Dateien ohne das Feld laden leer; andere Schreibwege bewahren die
    gespeicherten Karten; eine fremde Änderung an ``cards`` ist ein Konflikt.
    """

    def _old_style_payload(self):
        """Gültiger Fortschritt ohne ``cards`` wie vor GH-297."""
        body = {
            "schema": vibe_setup.SCHEMA,
            "steps": {},
            "opencode_version": None,
            "seen": False,
            "updated": "2026-01-01T00:00:00+00:00",
            "sandbox_consent": None,
        }
        return {**body, "checksum": vibe_setup._checksum(body)}

    def test_old_file_without_cards_loads_as_empty_dict(self):
        self.progress_file().write_text(
            json.dumps(self._old_style_payload(), ensure_ascii=False),
            encoding="utf-8",
        )

        loaded = vibe_setup.load_progress(paths=self.paths)

        self.assertEqual({}, loaded["cards"])
        self.assertFalse(loaded["conflict"])

    def test_cards_survive_sync_and_sandbox_consent_writes(self):
        vibe_setup.set_card("provider", "wait", paths=self.paths)
        before = json.loads(self.progress_file().read_text(encoding="utf-8"))["cards"]

        vibe_setup.update("sync", paths=self.paths, probes=_probes())
        after_sync = json.loads(self.progress_file().read_text(encoding="utf-8"))["cards"]
        self.assertEqual(before, after_sync)

        vibe_setup.set_sandbox_consent(True, paths=self.paths)
        after_consent = json.loads(self.progress_file().read_text(encoding="utf-8"))["cards"]
        self.assertEqual(before, after_consent)

    def test_foreign_card_change_invalidates_the_checksum(self):
        vibe_setup.set_card("provider", "wait", paths=self.paths)
        data = json.loads(self.progress_file().read_text(encoding="utf-8"))
        data["cards"]["provider"]["state"] = "skipped"
        self.progress_file().write_text(
            json.dumps(data, ensure_ascii=False), encoding="utf-8"
        )

        loaded = vibe_setup.load_progress(paths=self.paths)

        self.assertTrue(loaded["conflict"])
        self.assertEqual({}, loaded["cards"])


class ProjectGuideProgressTest(SetupFixture):
    """Der offene Projektleitfaden im Fortschritt (``project_guide``).

    Das Feld merkt sich das zuletzt angelegte Projekt samt Zustand
    (``open``/``saved``/``skipped``), damit ein Neuladen der Seite den noch
    nicht abgeschlossenen Leitfaden im Fertig-Schritt wieder zeigen kann.
    Alte Dateien ohne das Feld laden als ``None``; andere Schreibwege
    bewahren es, nur ein vollständiges Reset löscht es.
    """

    OPEN_GUIDE = {
        "name": "erstprojekt",
        "state": "open",
        "updated": "2026-01-01T00:00:00+00:00",
    }

    def _write_progress(self, project_guide_marker):
        """Gültige Fortschrittsdatei schreiben; Marker ``"omit"`` lässt das
        Feld wie in einer Datei aus der Zeit vor dem Feld ganz weg."""
        body = {
            "schema": vibe_setup.SCHEMA,
            "steps": {},
            "opencode_version": None,
            "seen": False,
            "updated": "2026-01-01T00:00:00+00:00",
            "sandbox_consent": None,
            "cards": {},
        }
        if project_guide_marker != "omit":
            body["project_guide"] = project_guide_marker
        self.progress_file().write_text(
            json.dumps({**body, "checksum": vibe_setup._checksum(body)},
                       ensure_ascii=False),
            encoding="utf-8",
        )

    def test_schema_stays_two_with_the_project_guide_field(self):
        self.assertEqual(2, vibe_setup.SCHEMA)
        self._write_progress(dict(self.OPEN_GUIDE))

        stored = json.loads(self.progress_file().read_text(encoding="utf-8"))

        self.assertEqual(2, stored["schema"])
        self.assertEqual(self.OPEN_GUIDE, stored["project_guide"])

    def test_old_file_without_project_guide_loads_as_none_without_conflict(self):
        self._write_progress("omit")

        loaded = vibe_setup.load_progress(paths=self.paths)
        self.assertFalse(loaded["conflict"])
        self.assertIsNone(loaded["project_guide"])

        result = vibe_setup.state(paths=self.paths, probes=_probes())
        self.assertIn("project_guide", result)
        self.assertIsNone(result["project_guide"])

    def test_project_guide_round_trips_through_progress_and_state(self):
        self._write_progress(dict(self.OPEN_GUIDE))

        loaded = vibe_setup.load_progress(paths=self.paths)

        self.assertFalse(loaded["conflict"])
        self.assertEqual(self.OPEN_GUIDE, loaded["project_guide"])

        result = vibe_setup.state(paths=self.paths, probes=_probes())
        self.assertEqual(self.OPEN_GUIDE, result["project_guide"])

    def test_saved_and_skipped_states_round_trip(self):
        for state_name in ("saved", "skipped"):
            with self.subTest(state=state_name):
                guide = {**self.OPEN_GUIDE, "state": state_name}
                self._write_progress(guide)

                loaded = vibe_setup.load_progress(paths=self.paths)

                self.assertEqual(guide, loaded["project_guide"])

    def test_invalid_stored_project_guide_loads_as_none_without_conflict(self):
        invalid_values = (
            "open",
            42,
            {"name": "erstprojekt", "state": "bogus",
             "updated": "2026-01-01T00:00:00+00:00"},
            {"state": "open", "updated": "2026-01-01T00:00:00+00:00"},
            {"name": "", "state": "open",
             "updated": "2026-01-01T00:00:00+00:00"},
            {"name": 42, "state": "open",
             "updated": "2026-01-01T00:00:00+00:00"},
        )
        for invalid in invalid_values:
            with self.subTest(project_guide=repr(invalid)):
                self._write_progress(invalid)

                loaded = vibe_setup.load_progress(paths=self.paths)

                self.assertFalse(loaded["conflict"])
                self.assertIsNone(loaded["project_guide"])

    def test_stored_project_guide_without_timestamp_keeps_name_and_state(self):
        self._write_progress(
            {"name": "erstprojekt", "state": "open", "updated": 42})

        loaded = vibe_setup.load_progress(paths=self.paths)

        self.assertEqual(
            {"name": "erstprojekt", "state": "open", "updated": None},
            loaded["project_guide"],
        )

    def test_existing_writes_preserve_the_project_guide(self):
        self._write_progress(dict(self.OPEN_GUIDE))
        probes = _probes()

        vibe_setup.update("sync", paths=self.paths, probes=probes)
        vibe_setup.update("seen", paths=self.paths, probes=probes)
        vibe_setup.update("skip", step="workspace",
                          paths=self.paths, probes=probes)
        vibe_setup.set_sandbox_consent(True, paths=self.paths)
        vibe_setup.set_card("provider", "wait", paths=self.paths)

        stored = json.loads(self.progress_file().read_text(encoding="utf-8"))
        self.assertEqual(self.OPEN_GUIDE, stored["project_guide"])
        self.assertEqual(
            self.OPEN_GUIDE,
            vibe_setup.load_progress(paths=self.paths)["project_guide"],
        )

    def test_reset_without_step_clears_but_step_reset_keeps_the_guide(self):
        self._write_progress(dict(self.OPEN_GUIDE))
        probes = _probes()

        vibe_setup.update("reset", step="workspace",
                          paths=self.paths, probes=probes)
        self.assertEqual(
            self.OPEN_GUIDE,
            vibe_setup.load_progress(paths=self.paths)["project_guide"],
            "Ein Schritt-Reset darf den offenen Leitfaden nicht verlieren",
        )

        result = vibe_setup.update("reset", paths=self.paths, probes=probes)

        self.assertIsNone(result["project_guide"])
        stored = json.loads(self.progress_file().read_text(encoding="utf-8"))
        self.assertIsNone(stored["project_guide"])
        self.assertIsNone(
            vibe_setup.load_progress(paths=self.paths)["project_guide"])

    def test_foreign_project_guide_change_is_a_checksum_conflict(self):
        self._write_progress(dict(self.OPEN_GUIDE))
        data = json.loads(self.progress_file().read_text(encoding="utf-8"))
        data["project_guide"]["state"] = "saved"
        self.progress_file().write_text(
            json.dumps(data, ensure_ascii=False), encoding="utf-8"
        )

        loaded = vibe_setup.load_progress(paths=self.paths)

        self.assertTrue(loaded["conflict"])
        self.assertIsNone(loaded["project_guide"])


class SetupApiTest(unittest.TestCase):
    """Echtes vibe-web auf eigenem Port, isoliertem VIBE und Token."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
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
            HOME=str(cls.home),
            PYTHONDONTWRITEBYTECODE="1",
        )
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
        # Grosszuegige Startfrist fuer Parallel-Last; die Schleife
        # bricht sofort ab, sobald der Server erreichbar ist.
        deadline = time.time() + 60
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
        (self.data / "setup.json").unlink(missing_ok=True)

    def request(self, method, path, body=None, token=USE_TOKEN):
        if token is USE_TOKEN:
            token = self.token
        data = (
            json.dumps(body, ensure_ascii=False).encode("utf-8")
            if body is not None else None
        )
        headers = {"Host": "127.0.0.1:" + str(self.port)}
        if token is not NO_TOKEN:
            headers["X-Token"] = token
        if data is not None:
            headers["Content-Type"] = "application/json"
            headers["Origin"] = "http://127.0.0.1:" + str(self.port)
            headers["Sec-Fetch-Site"] = "same-origin"
        # GET /api/setup laeuft teure Erkennungsprobes; unter
        # Parallel-Last deutlich mehr als 10 s Gesamtzeit einplanen.
        timeout = 60 if path.startswith("/api/setup") else 10
        connection = http.client.HTTPConnection("127.0.0.1", self.port, timeout=timeout)
        try:
            connection.request(method, path, body=data, headers=headers)
            response = connection.getresponse()
            return response.status, response.read().decode("utf-8", "replace")
        finally:
            connection.close()

    def test_get_setup_requires_token(self):
        status, body = self.request("GET", "/api/setup", token=NO_TOKEN)

        self.assertEqual(403, status, body)
        self.assertEqual("unauthorized", json.loads(body)["error"]["code"])

    def test_post_setup_requires_token(self):
        status, body = self.request(
            "POST", "/api/setup", {"action": "sync"}, token=NO_TOKEN
        )

        self.assertEqual(403, status, body)
        self.assertEqual("unauthorized", json.loads(body)["error"]["code"])

    def test_get_setup_returns_the_state_shape(self):
        status, body = self.request("GET", "/api/setup")

        self.assertEqual(200, status, body)
        data = json.loads(body)
        for key in ("ok", "steps", "total", "conflict", "first_run",
                    "project_guide"):
            self.assertIn(key, data)
        self.assertEqual(6, data["total"])
        self.assertEqual(6, len(data["steps"]))
        self.assertEqual(
            list(STEP_IDS),
            [step["id"] for step in data["steps"]],
            "GET /api/setup liefert nicht die sechs Schritte in Vertragsreihenfolge")

    def test_post_sync_succeeds_with_token(self):
        status, body = self.request("POST", "/api/setup", {"action": "sync"})

        self.assertEqual(200, status, body)
        data = json.loads(body)
        self.assertTrue(data["ok"], body)
        self.assertIn("message", data)
        self.assertEqual(6, len(data["steps"]))
        self.assertTrue((self.data / "setup.json").exists())

    def test_post_setup_rejects_unknown_step(self):
        status, body = self.request(
            "POST", "/api/setup", {"action": "skip", "step": "gibtsnicht"}
        )

        self.assertEqual(400, status, body)
        error = json.loads(body)["error"]
        self.assertEqual("unknown_step", error["code"])
        self.assertTrue(error["message"])

    def test_post_setup_rejects_unknown_action(self):
        status, body = self.request(
            "POST", "/api/setup", {"action": "gibtsnicht"}
        )

        self.assertEqual(400, status, body)
        error = json.loads(body)["error"]
        self.assertEqual("unknown_action", error["code"])
        self.assertTrue(error["message"])

    def test_post_setup_rejects_the_removed_project_and_package_steps(self):
        for step in ("project", "package"):
            with self.subTest(step=step):
                status, body = self.request(
                    "POST", "/api/setup", {"action": "skip", "step": step}
                )

                self.assertEqual(400, status, body)
                error = json.loads(body)["error"]
                self.assertEqual("unknown_step", error["code"])
                self.assertTrue(error["message"])

    def test_post_setup_can_skip_vibe_agent_for_scripts(self):
        """GH-339: Die API darf den Pflichtschritt weiterhin überspringen.

        Die Oberfläche zeigt keinen Skip-Knopf; Skripte und Tests können den
        Schritt aber wie jeden anderen über ``POST /api/setup`` überspringen.
        """
        status, body = self.request(
            "POST", "/api/setup", {"action": "skip", "step": "vibe_agent"}
        )
        self.assertEqual(200, status, body)
        self.assertTrue(json.loads(body)["ok"], body)

        status, body = self.request("GET", "/api/setup")
        self.assertEqual(200, status, body)
        steps = {step["id"]: step for step in json.loads(body)["steps"]}
        self.assertEqual("skipped", steps["vibe_agent"]["state"], steps["vibe_agent"])

    def test_post_setup_can_skip_finish_and_keeps_it_skipped(self):
        status, body = self.request(
            "POST", "/api/setup", {"action": "skip", "step": "finish"}
        )
        self.assertEqual(200, status, body)
        self.assertTrue(json.loads(body)["ok"], body)

        status, body = self.request("GET", "/api/setup")
        self.assertEqual(200, status, body)
        steps = {step["id"]: step for step in json.loads(body)["steps"]}
        self.assertEqual("skipped", steps["finish"]["state"], steps["finish"])

    def _tracked_guide(self, data):
        self.assertIn("project_guide", data, repr(data))
        return data["project_guide"]

    def _post_project_guide(self, name, state):
        return self.request(
            "POST", "/api/setup",
            {"action": "project_guide", "name": name, "state": state},
        )

    def test_get_setup_returns_no_project_guide_by_default(self):
        status, body = self.request("GET", "/api/setup")

        self.assertEqual(200, status, body)
        self.assertIsNone(self._tracked_guide(json.loads(body)))

    def test_post_project_guide_open_is_returned_by_get_setup(self):
        status, body = self._post_project_guide("erstprojekt", "open")

        self.assertEqual(200, status, body)
        data = json.loads(body)
        self.assertTrue(data["ok"], body)
        self.assertIsInstance(data.get("message"), str)
        self.assertTrue(data["message"].strip(), body)
        tracked = self._tracked_guide(data)
        self.assertEqual("erstprojekt", tracked["name"])
        self.assertEqual("open", tracked["state"])
        self.assertTrue(_is_iso_timestamp(tracked["updated"]), tracked)

        status, body = self.request("GET", "/api/setup")
        self.assertEqual(200, status, body)
        self.assertEqual(tracked, self._tracked_guide(json.loads(body)))

        stored = json.loads(
            (self.data / "setup.json").read_text(encoding="utf-8"))
        self.assertEqual(2, stored["schema"])
        self.assertEqual(tracked, stored["project_guide"])

    def test_post_project_guide_saved_skipped_and_retracked(self):
        for state_name in ("saved", "skipped"):
            with self.subTest(state=state_name):
                status, body = self._post_project_guide(
                    "erstprojekt", state_name)
                self.assertEqual(200, status, body)
                tracked = self._tracked_guide(json.loads(body))
                self.assertEqual("erstprojekt", tracked["name"])
                self.assertEqual(state_name, tracked["state"])
                self.assertTrue(_is_iso_timestamp(tracked["updated"]), tracked)

        status, body = self._post_project_guide("zweitprojekt", "open")
        self.assertEqual(200, status, body)
        tracked = self._tracked_guide(json.loads(body))
        self.assertEqual("zweitprojekt", tracked["name"])
        self.assertEqual("open", tracked["state"])

    def test_post_project_guide_rejects_invalid_name_or_state(self):
        invalid_bodies = (
            {"action": "project_guide", "state": "open"},
            {"action": "project_guide", "name": "", "state": "open"},
            {"action": "project_guide", "name": None, "state": "open"},
            {"action": "project_guide", "name": 42, "state": "open"},
            {"action": "project_guide", "name": "erstprojekt"},
            {"action": "project_guide", "name": "erstprojekt",
             "state": "bogus"},
            {"action": "project_guide", "name": "erstprojekt",
             "state": "done"},
        )
        for payload in invalid_bodies:
            with self.subTest(payload=repr(payload)):
                status, body = self.request("POST", "/api/setup", payload)

                self.assertEqual(400, status, body)
                error = json.loads(body)["error"]
                self.assertTrue(error["code"], body)
                self.assertTrue(error["message"], body)

        status, body = self.request("GET", "/api/setup")
        self.assertEqual(200, status, body)
        self.assertIsNone(self._tracked_guide(json.loads(body)),
                          "Ein abgelehnter Antrag darf keinen Leitfaden "
                          "vermerken")

        status, body = self._post_project_guide("erstprojekt", "open")
        self.assertEqual(200, status, body)
        tracked = self._tracked_guide(json.loads(body))

        status, body = self.request(
            "POST", "/api/setup",
            {"action": "project_guide", "name": "fremd", "state": "bogus"},
        )
        self.assertEqual(400, status, body)

        status, body = self.request("GET", "/api/setup")
        self.assertEqual(200, status, body)
        self.assertEqual(tracked, self._tracked_guide(json.loads(body)),
                         "Ein ungültiger Folgeantrag überschrieb den "
                         "offenen Leitfaden")

    def test_post_project_guide_on_conflicted_progress_returns_409(self):
        status, body = self._post_project_guide("erstprojekt", "open")
        self.assertEqual(200, status, body)

        path = self.data / "setup.json"
        data = json.loads(path.read_text(encoding="utf-8"))
        data["project_guide"]["state"] = "saved"
        path.write_text(json.dumps(data, ensure_ascii=False),
                        encoding="utf-8")
        before = path.read_bytes()

        status, body = self._post_project_guide("erstprojekt", "saved")

        self.assertEqual(409, status, body)
        error = json.loads(body)["error"]
        self.assertEqual("progress_conflict", error["code"], body)
        self.assertTrue(error["message"], body)
        self.assertEqual(before, path.read_bytes(),
                         "Ein Konfliktantrag überschrieb die fremde Datei")

    def test_project_guide_survives_seen_and_reset_clears_it_via_api(self):
        status, body = self._post_project_guide("erstprojekt", "open")
        self.assertEqual(200, status, body)
        tracked = self._tracked_guide(json.loads(body))

        status, body = self.request("POST", "/api/setup", {"action": "seen"})
        self.assertEqual(200, status, body)
        self.assertEqual(tracked, self._tracked_guide(json.loads(body)),
                         "Die seen-Aktion verlor den offenen Leitfaden")

        status, body = self.request("POST", "/api/setup", {"action": "reset"})
        self.assertEqual(200, status, body)
        self.assertIsNone(self._tracked_guide(json.loads(body)),
                          "Ein vollständiges Reset löscht den Leitfaden "
                          "nicht")

        status, body = self.request("GET", "/api/setup")
        self.assertEqual(200, status, body)
        self.assertIsNone(self._tracked_guide(json.loads(body)))

if __name__ == "__main__":
    unittest.main()
