"""Verständliche Fehler (ON-6): stabile Fehlerklassen im Backend.

Die Prüfung deckt den Datenweg vom Läufer bis zur Oberfläche ab, ohne
Modelle, tmux oder echte Agentenläufe zu starten:

* ``vibe_runs`` kennt die sieben Klassen (inkl. ``verify``) und speichert
  ``error_class``;
* ``vibe_tmux.run_state`` und ``/api/run-state`` geben Klasse und Hinweis
  zurück;
* der Läufer zeichnet agenten- und signalbasierte Klassen auf und reicht sie
  an das abschließende ``register_finish`` weiter;
* ``vibe_services.result_info`` liefert das Laufobjekt für die Ergebnis-Karte.

Aufruf: python3 -m unittest tests.unit.test_error_keys_backend -v
"""

import ast
import dataclasses
import importlib.machinery
import importlib.util
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock
from tests.unit.fixture_support import cleanup_temporary

REPO = Path(__file__).resolve().parents[2]
SRC = REPO / "src"
PKG = SRC / "vibe"
RUNS = PKG / "vibe_runs.py"
RUNNER = PKG / "vibe_runner.py"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import runner_support as support  # noqa: E402
from vibe import vibe_runs  # noqa: E402
from vibe import vibe_services  # noqa: E402
from vibe import vibe_tmux  # noqa: E402
from tests.unit.test_results import ResultsFixture, ticket_record  # noqa: E402
from tests.unit.test_web_routes import DashboardFixture  # noqa: E402

CLASSES = {"auth", "quota", "network", "other", "signal", "opencode_version",
           "verify"}
# GH-421 (Review-Minor 1): Die Reihenfolge ist Vertrag — ``verify`` steht in
# Python- und JS-Klassenliste als letztes Element (JS-Seite pinnt
# test_error_i18n bereits reihenfolgenempfindlich).
CLASSES_ORDERED = ("auth", "quota", "network", "other", "signal",
                   "opencode_version", "verify")

_RUNNER_MODULE = None


def load_runner():
    """Lädt den Läufer als Testunterlage (wie in ``test_runner_error_handling``)."""
    global _RUNNER_MODULE
    if _RUNNER_MODULE is None:
        loader = importlib.machinery.SourceFileLoader(
            "vibe_runner_error_keys_under_test", str(RUNNER))
        spec = importlib.util.spec_from_loader(loader.name, loader)
        module = importlib.util.module_from_spec(spec)
        sys.modules[loader.name] = module
        loader.exec_module(module)
        _RUNNER_MODULE = module
    return _RUNNER_MODULE


class RunRegistryErrorClassTest(unittest.TestCase):
    """Das Laufregister speichert Fehlerklassen als stabile Werte."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(cleanup_temporary, self.tmp)
        self.runtime = Path(self.tmp.name) / "runtime"
        self.registry = vibe_runs.RunRegistry(str(self.runtime))

    def start(self, **extra):
        return self.registry.start(
            project="/work/proj", name="proj", key="proj", agent="coder",
            session="vibe-proj", **extra)

    def test_module_declares_exactly_the_seven_stable_error_classes(self):
        """Vorbedingung: ``vibe_runs.py``. Aktion: ``ERROR_CLASSES`` lesen.

        Erwartung: genau die sieben Klassen aus dem Vertrag (inkl. ``verify``
        für eine fehlgeschlagene Abschlussprüfung), und zwar in der
        vertraglichen Reihenfolge mit ``verify`` als letztem Element wie in
        der JS-Klassenliste. Fehlerfall:
        ui und läufer reden über verschiedene Klassenräume oder Reihenfolgen.
        """
        self.assertEqual(CLASSES, set(vibe_runs.ERROR_CLASSES))
        self.assertEqual(7, len(vibe_runs.ERROR_CLASSES))
        self.assertEqual(list(CLASSES_ORDERED), list(vibe_runs.ERROR_CLASSES))
        self.assertEqual("verify", vibe_runs.ERROR_CLASSES[-1])

    def test_verify_class_is_accepted_and_persisted_on_finish(self):
        """Vorbedingung: leeres Register. Aktion: ``clean_error_class`` und
        Abschluss mit ``error_class="verify"``.

        Erwartung: ``verify`` wird akzeptiert und wie jede andere Klasse im
        Datensatz gespeichert (inkl. Prüfgrund in ``error_detail``).
        Fehlerfall: der Läufer kann eine fehlgeschlagene Abschlussprüfung
        nicht als stabile Klasse registrieren und die Oberfläche zeigt nur
        „fehlgeschlagen“ ohne Ursache.
        """
        self.assertEqual("verify", vibe_runs.clean_error_class("verify"))
        record = self.start()
        done = self.registry.finish(
            record["id"], exit_code=3, state="failed",
            error_class="verify",
            error_detail="VERIFY_FULL ist nur ein Platzhalter (TODO)")
        self.assertEqual("verify", done["error_class"])
        self.assertEqual("verify", self.registry.get(record["id"])["error_class"])
        self.assertIn("VERIFY_FULL",
                      self.registry.get(record["id"]).get("error_detail") or "")

    def test_start_stores_the_error_class(self):
        """Vorbedingung: leeres Register. Aktion: Start mit ``error_class``.

        Erwartung: die Klasse steht im Datensatz und bleibt über ``get`` und
        ``latest`` sichtbar. Fehlerfall: die Oberfläche erhält keinen Code.
        """
        record = self.start(error_class="network")
        self.assertEqual("network", self.registry.get(record["id"])["error_class"])
        self.assertEqual("network", self.registry.latest()["error_class"])

    def test_finish_persists_error_class_and_note(self):
        """Vorbedingung: laufender Eintrag. Aktion: Abschluss mit Klasse und Hinweis.

        Erwartung: beide Felder stehen im gespeicherten Datensatz; ohne
        Hinweis wird ``note`` entfernt. Fehlerfall: die Klartext-Meldung
        verliert ihre Ursache beim Abschluss.
        """
        record = self.start()
        done = self.registry.finish(record["id"], exit_code=1, state="failed",
                                    error_class="quota", note="Kontingent leer")
        self.assertEqual("quota", done["error_class"])
        self.assertEqual("Kontingent leer", done["note"])
        stored = self.registry.get(record["id"])
        self.assertEqual("quota", stored["error_class"])
        self.assertEqual("Kontingent leer", stored["note"])

        second = self.start()
        self.registry.finish(second["id"], exit_code=0, state="finished")
        self.assertNotIn("note", self.registry.get(second["id"]))

    def test_cli_finish_accepts_error_class(self):
        """Vorbedingung: ``vibe_runs.py`` als Skript. Aktion: ``finish --error-class``.

        Erwartung: Exit 0 und die Klasse im Register. Fehlerfall: der Läufer
        kann seine Klassifikation nicht über die CLI übergeben.
        """
        record = self.start()
        result = subprocess.run(
            [sys.executable, str(RUNS), "finish", "--runtime", str(self.runtime),
             "--id", record["id"], "--state", "failed", "--error-class", "auth"],
            env=dict(os.environ, PYTHONPATH=str(SRC)),
            capture_output=True, text=True, timeout=30,
        )
        self.assertEqual(0, result.returncode, result.stdout + result.stderr)
        self.assertEqual("auth", self.registry.get(record["id"])["error_class"])


def _call_set_model(registry, run_id, model):
    """Ruft die Register-Methode zum Setzen des Modells (konventioneller Name)."""
    for name in ("set_model", "update_model", "setmodel"):
        method = getattr(registry, name, None)
        if callable(method):
            return method(run_id, model)
    raise AssertionError(
        "RunRegistry hat keine Methode zum nachträglichen Modellsetzen "
        "(erwartet z. B. set_model)")


class RunRegistryModelTest(unittest.TestCase):
    """Das Laufregister führt das Modell eines Laufs (Ausgabeanzeige)."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(cleanup_temporary, self.tmp)
        self.runtime = Path(self.tmp.name) / "runtime"
        self.registry = vibe_runs.RunRegistry(str(self.runtime))

    def start(self, **extra):
        return self.registry.start(
            project="/work/proj", name="proj", key="proj", agent="coder",
            session="vibe-proj", **extra)

    def test_start_stores_a_nonempty_model_and_omits_an_empty_one(self):
        """Vorbedingung: leeres Register. Aktion: Start mit und ohne Modell.

        Erwartung: Ein nicht leeres Modell steht im Datensatz; ohne Modell
        (oder leer) wird kein Feld erfunden, damit die Anzeige ehrlich
        „–“ zeigen kann. Fehlerfall: Die Ausgabe zeigt ein falsches Modell.
        """
        with_model = self.start(model="opencode/big-pickle")
        self.assertEqual(
            "opencode/big-pickle", self.registry.get(with_model["id"]).get("model"))
        without = self.start()
        self.assertNotIn("model", self.registry.get(without["id"]))
        empty = self.start(model="")
        self.assertNotIn("model", self.registry.get(empty["id"]))

    def test_set_model_changes_only_the_model_of_a_known_run(self):
        """Vorbedingung: laufender Eintrag. Aktion: Modell nachträglich setzen.

        Erwartung: Nur ``model`` ändert sich; ``started``, ``pid``, ``state``
        und ``agent`` bleiben unverändert. Fehlerfall: Das nachträgliche
        Setzen verschiebt Startzeit oder Zustand und verfälscht die Anzeige.
        """
        record = self.start(model="alt/modell")
        before = self.registry.get(record["id"])
        _call_set_model(self.registry, record["id"], "opencode/big-pickle")
        after = self.registry.get(record["id"])
        self.assertEqual("opencode/big-pickle", after.get("model"))
        for field in ("started", "pid", "state", "agent", "id", "session"):
            self.assertEqual(before.get(field), after.get(field), field)

    def test_set_model_on_an_unknown_run_is_harmless(self):
        """Vorbedingung: unbekannte Lauf-ID. Aktion: Modell setzen.

        Erwartung: kein Fehler/Abbruch und kein neuer Eintrag. Fehlerfall:
        ein verspäteter Läufer-Schritt stürzt mit unbekanntem Lauf ab.
        """
        self.start()
        before = self.registry.all()
        result = _call_set_model(self.registry, "gibt-es-nicht", "opencode/x")
        self.assertIn(result, (None, False), repr(result))
        self.assertEqual(before, self.registry.all())

    def test_cli_start_and_set_model_roundtrip(self):
        """Vorbedingung: ``vibe_runs.py`` als Skript. Aktion: ``start --model``
        und danach ``set-model``. Erwartung: beide CLI-Wege setzen das Modell;
        der Rest des Eintrags bleibt. Fehlerfall: Der Läufer kann das Modell
        über die CLI nicht übergeben.
        """
        env = dict(os.environ, PYTHONPATH=str(SRC))
        result = subprocess.run(
            [sys.executable, str(RUNS), "start", "--runtime", str(self.runtime),
             "--project", "/work/proj", "--name", "proj", "--key", "proj",
             "--agent", "coder", "--session", "vibe-proj",
             "--model", "opencode/big-pickle"],
            env=env, capture_output=True, text=True, timeout=30,
        )
        self.assertEqual(0, result.returncode, result.stdout + result.stderr)
        run_id = result.stdout.strip()
        self.assertEqual(
            "opencode/big-pickle", self.registry.get(run_id).get("model"))
        before = self.registry.get(run_id)

        result = subprocess.run(
            [sys.executable, str(RUNS), "set-model", "--runtime", str(self.runtime),
             "--id", run_id, "--model", "team/modell"],
            env=env, capture_output=True, text=True, timeout=30,
        )
        self.assertEqual(0, result.returncode, result.stdout + result.stderr)
        after = self.registry.get(run_id)
        self.assertEqual("team/modell", after.get("model"))
        for field in ("started", "pid", "state", "agent"):
            self.assertEqual(before.get(field), after.get(field), field)

    def test_cli_set_model_on_an_unknown_run_does_not_crash(self):
        """Vorbedingung: leeres Register. Aktion: ``set-model`` für fremde ID.

        Erwartung: kein Traceback und kein neuer Eintrag (Exit-Code darf
        „unbekannt“ melden, aber nicht abstürzen). Fehlerfall: ein
        verspäteter Registerschritt beendet die Anzeige mit einem Fehler.
        """
        env = dict(os.environ, PYTHONPATH=str(SRC))
        result = subprocess.run(
            [sys.executable, str(RUNS), "set-model", "--runtime", str(self.runtime),
             "--id", "gibt-es-nicht", "--model", "opencode/x"],
            env=env, capture_output=True, text=True, timeout=30,
        )
        self.assertNotIn("Traceback", result.stderr + result.stdout, result.stderr)
        self.assertEqual([], self.registry.all())


class EffectiveRunStateTest(unittest.TestCase):
    """``effective_run_state``: der gemeinsame Effektivzustand aller Ansichten."""

    def test_live_states_follow_the_session_probe(self):
        """Vorbedingung: Registerzustand ``starting``/``running``. Aktion:
        Helper mit Sitzungsprobe ``True``/``False``/``None`` aufrufen.
        Erwartung: lebend ⇒ ``running``, nachweislich keine Sitzung ⇒
        ``ended``, nicht prüfbar ⇒ Registerzustand bleibt. Fehlerfall:
        CLI, UI und Register zeigen für denselben Lauf verschiedene
        Zustände.
        """
        for state in ("starting", "running"):
            with self.subTest(state=state, live=True):
                self.assertEqual(
                    "running", vibe_runs.effective_run_state(state, True))
            with self.subTest(state=state, live=False):
                self.assertEqual(
                    "ended", vibe_runs.effective_run_state(state, False))
            with self.subTest(state=state, live=None):
                self.assertEqual(
                    state, vibe_runs.effective_run_state(state, None))

    def test_final_states_and_empty_state_are_unchanged_by_the_probe(self):
        """Vorbedingung: beendeter Registerzustand oder leerer Zustand.
        Aktion: Helper mit jeder Sitzungsprobe aufrufen. Erwartung: Alle
        übrigen Zustände bleiben unverändert; ein leerer Zustand gilt wie
        bisher als ``running`` und folgt damit der Live-Regel. Fehlerfall:
        Ein fertiger Lauf wird durch eine Sitzungsprobe als laufend oder
        beendet umgedeutet.
        """
        for state in ("finished", "stopped", "paused", "failed", "ended",
                      "blocked"):
            for live in (True, False, None):
                with self.subTest(state=state, live=live):
                    self.assertEqual(
                        state, vibe_runs.effective_run_state(state, live))
        self.assertEqual("running", vibe_runs.effective_run_state("", True))
        self.assertEqual("ended", vibe_runs.effective_run_state(None, False))
        self.assertEqual("running", vibe_runs.effective_run_state("", None))


class RunStateContractTest(unittest.TestCase):
    """``run_state`` reichert den Projektlaufstatus mit der Fehlerklasse an."""

    def test_run_state_exposes_state_error_class_detail_note_and_exit_code(self):
        """Vorbedingung: Registereintrag mit Klasse, Hinweis und Exit-Code.

        Aktion: ``vibe_tmux.run_state('proj')`` mit Attrappen für tmux und
        Pfade. Erwartung: ``state``, ``error_class``, ``error_detail``,
        ``note`` und ``exit_code`` sind Bestandteil der Antwort. Fehlerfall: die
        Projektansicht kann keine Fehlerkarte zeichnen.
        """
        record = {
            "id": "run-1", "state": "failed", "error_class": "quota",
            "error_detail": "TERM", "note": "Kontingent leer", "exit_code": 2,
            "agent": "coder",
            "session": "vibe-proj", "log": "/logs/proj.log",
            "verify_log": "/logs/proj.verify.log",
        }
        registry = mock.Mock()
        registry.latest.return_value = record
        with mock.patch.object(vibe_tmux, "ppath", return_value="/work/proj"), \
                mock.patch.object(vibe_tmux, "_real", side_effect=lambda value: value), \
                mock.patch.object(vibe_tmux, "run_registry", return_value=registry), \
                mock.patch.object(vibe_tmux, "tmux_has_session", return_value=False):
            status = vibe_tmux.run_state("proj")

        self.assertEqual("failed", status.get("state"))
        self.assertEqual("quota", status.get("error_class"))
        self.assertEqual("TERM", status.get("error_detail"))
        self.assertEqual("Kontingent leer", status.get("note"))
        self.assertEqual(2, status.get("exit_code"))
        self.assertFalse(status.get("running"))


class RunStateApiContractTest(DashboardFixture):
    """Die HTTP-Antwort enthält dieselben stabilen Felder."""

    @classmethod
    def setUpClass(cls):
        cls.start_server()

    def test_api_run_state_returns_error_class_detail_and_note(self):
        """Vorbedingung: echter Dashboard-Server mit registertem Fehlerlauf.

        Aktion: ``GET /api/run-state?name=proj``. Erwartung: ``error_class``,
        ``error_detail`` und ``note`` stehen neben ``running`` in der JSON-Antwort. Fehlerfall:
        Glocke und Projekt-Held sehen nur „fehlgeschlagen“ ohne Ursache.
        """
        registry = vibe_runs.RunRegistry(str(self.log_dir))
        record = registry.start(
            project=str(self.project), name="proj", key="proj", agent="coder",
            state="failed", error_class="network", error_detail="TERM")
        registry.finish(record["id"], exit_code=1, state="failed",
                        error_class="network", error_detail="TERM",
                        note="Verbindung weg")

        status, text, _headers = self.request(
            "GET", "/api/run-state?name=proj", token=self.token)
        self.assertEqual(200, status, text)
        body = json.loads(text)
        self.assertEqual("network", body.get("error_class"), text)
        self.assertEqual("TERM", body.get("error_detail"), text)
        self.assertEqual("Verbindung weg", body.get("note"), text)

    def test_api_run_state_returns_a_capped_log_tail(self):
        """Vorbedingung: Registereintrag mit langem Protokoll.

        Aktion: ``GET /api/run-state``. Erwartung: ``log_tail`` enthält die
        letzten Zeilen, nicht den Anfang, und ist auf die vertragliche
        Zeilen-/Byte-Grenze begrenzt. Fehlerfall: die Fehlerkarte zeigt keine
        Originalmeldung oder das gesamte Protokoll.
        """
        path = self.log_dir / "proj.log"
        path.write_text(
            "\n".join("zeile-%03d" % number for number in range(1, 61)) + "\n",
            encoding="utf-8")
        registry = vibe_runs.RunRegistry(str(self.log_dir))
        record = registry.start(
            project=str(self.project), name="proj", key="proj", agent="coder",
            state="failed", error_class="other", log=str(path))
        registry.finish(record["id"], exit_code=1, state="failed",
                        error_class="other")

        status, text, _headers = self.request(
            "GET", "/api/run-state?name=proj", token=self.token)
        self.assertEqual(200, status, text)
        tail = json.loads(text).get("log_tail", "")
        self.assertIn("zeile-060", tail, text)
        self.assertNotIn("zeile-001", tail, text)
        self.assertLessEqual(len(tail.splitlines()), 40, text)
        self.assertLessEqual(len(tail), 8000, text)

    def test_api_run_state_reports_ended_for_an_orphaned_run(self):
        """Vorbedingung: Registereintrag ``running`` mit Sitzungsnamen,
        aber nachweislich ohne lebende tmux-Sitzung. Aktion:
        ``GET /api/run-state`` und ``GET /api/runs`` für denselben Lauf.
        Erwartung (AC3): Beide Antworten nennen denselben
        Effektivzustand ``ended`` **und** ``running`` ist ``False`` — das
        Anzeige-Flag darf dem Zustand nicht widersprechen; das Register
        bleibt unverändert ``running``. Fehlerfall: Die Oberfläche
        (Held und Glocke lesen ``/api/run-state`` und hängen am
        ``running``-Flag) zeigt den verwaisten Lauf weiter als laufend,
        während Registeransicht und CLI ihn als beendet melden.
        """
        registry = vibe_runs.RunRegistry(str(self.log_dir))
        record = registry.start(
            project=str(self.project), name="proj", key="proj", agent="coder",
            session="vibe-374-runstate-weg", state="running")

        status, text, _headers = self.request(
            "GET", "/api/run-state?name=proj", token=self.token)
        self.assertEqual(200, status, text)
        body = json.loads(text)
        run_state = body.get("state")
        self.assertIs(body.get("running"), False, text)

        status, text, _headers = self.request(
            "GET", "/api/runs", token=self.token)
        self.assertEqual(200, status, text)
        records = {item.get("id"): item for item in json.loads(text)["records"]}

        self.assertEqual("ended", run_state, text)
        self.assertEqual(run_state, records[record["id"]].get("state"), text)
        self.assertEqual(
            "running", registry.get(record["id"]).get("state"),
            "die Anzeige darf das Register nicht umschreiben")


class SubagentsApiContractTest(DashboardFixture):
    """``/api/subagents`` führt Modell und Effektivzustand des Laufs mit."""

    @classmethod
    def setUpClass(cls):
        cls.start_server()

    def test_subagents_returns_model_and_finished_state(self):
        """Vorbedingung: abgeschlossener Lauf mit Modell im Register.
        Aktion: ``GET /api/subagents``. Erwartung: ``model`` ist gefüllt und
        ``state`` ist der Effektivzustand ``finished``. Fehlerfall: die
        Ausgabe zeigt „Model: –“ und einen anderen Zustand als der Lauf.
        """
        registry = vibe_runs.RunRegistry(str(self.log_dir))
        record = registry.start(
            project=str(self.project), name="proj", key="proj", agent="coder",
            model="opencode/big-pickle")
        registry.finish(record["id"], exit_code=0, state="finished")

        status, text, _headers = self.request(
            "GET", "/api/subagents?name=proj", token=self.token)
        self.assertEqual(200, status, text)
        body = json.loads(text)
        self.assertEqual("opencode/big-pickle", body.get("model"), text)
        self.assertEqual("finished", body.get("state"), text)

    def test_subagents_omits_empty_model_and_reports_ended_without_session(self):
        """Vorbedingung: laufender Registereintrag (``running``, Agent
        ``coder``) ohne Modell und mit Sitzungsnamen, aber nachweislich
        ohne lebende tmux-Sitzung. Aktion: ``GET /api/subagents``.
        Erwartung (AC3/F24): kein ``model``-Feld (nicht leer erfunden),
        Effektivzustand ``ended`` wie in ``/api/run-state``,
        ``running`` ist ``False``, kein ``agent``-Feld (ohne aktiven
        Lauf kein Name) und keine Subagenten-Einträge. Fehlerfall: Die
        Ausgabeansicht hängt am ``running``-Flag und zeigt den
        verwaisten Lauf weiter als laufend mit Agentenname, während
        CLI und Registeransicht ihn als beendet melden.
        """
        registry = vibe_runs.RunRegistry(str(self.log_dir))
        registry.start(
            project=str(self.project), name="proj", key="proj", agent="coder",
            session="vibe-374-ohne-sitzung", state="running")

        status, text, _headers = self.request(
            "GET", "/api/subagents?name=proj", token=self.token)
        self.assertEqual(200, status, text)
        body = json.loads(text)
        self.assertNotIn("model", body, text)
        self.assertEqual("ended", body.get("state"), text)
        self.assertIs(body.get("running"), False, text)
        self.assertNotIn("agent", body, text)
        self.assertEqual([], body.get("subagents"), text)


class RunnerErrorClassTest(unittest.TestCase):
    """Der Läufer klassifiziert Fehler und meldet sie beim Abschluss."""

    def setUp(self):
        self.module = load_runner()
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(cleanup_temporary, self.tmp)
        self.root = Path(self.tmp.name)
        self.log = self.root / "run.log"
        self.config = support.runner_config(
            self.module, project=str(self.root), runtime=str(self.root / "runtime"),
            bin_dir=str(self.root / "bin"), log=str(self.log),
            packages_py=str(PKG / "vibe_packages.py"),
            tries_per_item=1, retry_delay=0,
        )

    def test_classify_records_quota_auth_network_and_other_on_summary(self):
        """Vorbedingung: ``vibe_packages classify`` liefert einen stabilen Code.

        Aktion: ``_package_classify_retry`` für vier Klassen aufrufen.
        Erwartung: Klasse steht im ``RetryResult`` und im ``RunSummary``.
        Fehlerfall: der Abschluss kann die Ursache nicht persistieren.
        """
        for code in ("quota", "auth", "network", "other"):
            with self.subTest(error_class=code):
                summary = self.module.RunSummary()
                state = support.runner_state(self.module, package_id="AP-1")
                attempt = self.module.AttemptResult(
                    outcome="retry", agent_rc=1, attempts=1, log_start_line=0)
                with mock.patch.object(self.module, "_capture_stdout",
                                       return_value=(0, code)), \
                        mock.patch.object(self.module, "_block_package"), \
                        mock.patch.object(self.module, "tee"), \
                        mock.patch.object(self.module, "_write_raw"), \
                        mock.patch.object(self.module, "read_state_session",
                                          return_value=""), \
                        mock.patch.object(self.module.time, "sleep"):
                    result = self.module._package_classify_retry(
                        self.config, state, summary, attempt)
                self.assertEqual(code, result.error_class)
                self.assertEqual(code, summary.error_class,
                                 "RunSummary trägt die Fehlerklasse nicht")

    def test_retryable_failure_leaves_no_error_class_on_the_summary(self):
        """Vorbedingung: wiederholbarer Fehler vor dem Retry-Limit.

        Aktion: ``_package_classify_retry`` mit ``attempts < tries_per_item``.
        Erwartung: der ``RetryResult`` nennt die Klasse, der ``RunSummary``
        bleibt ohne Fehlerklasse. Fehlerfall: eine vorübergehende Wiederholung
        lässt den ganzen Lauf als fehlgeschlagen erscheinen.
        """
        config = dataclasses.replace(self.config, tries_per_item=3)
        summary = self.module.RunSummary()
        state = support.runner_state(self.module, package_id="AP-1")
        attempt = self.module.AttemptResult(
            outcome="retry", agent_rc=1, attempts=1, log_start_line=0)
        with mock.patch.object(self.module, "_capture_stdout",
                               return_value=(0, "network")), \
                mock.patch.object(self.module, "_block_package"), \
                mock.patch.object(self.module, "tee"), \
                mock.patch.object(self.module, "_write_raw"), \
                mock.patch.object(self.module, "read_state_session",
                                  return_value=""), \
                mock.patch.object(self.module.time, "sleep"):
            result = self.module._package_classify_retry(
                config, state, summary, attempt)

        self.assertEqual("retry", result.action)
        self.assertEqual("network", result.error_class)
        self.assertEqual("", summary.error_class,
                         "eine Wiederholung setzt bereits die Lauf-Fehlerklasse")

    def test_auth_reconnect_message_breaks_on_first_attempt_despite_six_tries(self):
        """Vorbedingung: echtes ``vibe_packages classify`` liest die
        Reconnect-Meldung aus dem Laufprotokoll; Konfiguration erlaubt
        sechs Versuche (``MAX_RETRIES=5``). Aktion: ``_package_classify_retry``
        beim ersten Versuch. Erwartung: sofortiger Abbruch mit Fehlerklasse
        ``auth``, ohne „Wiederhole“-Zeile. Fehlerfall: Der Lauf wiederholt
        den Auth-Fehler sechsmal statt genau einmal zu stoppen.
        """
        config = dataclasses.replace(
            self.config, tries_per_item=6, max_retries=5)
        self.log.write_text(
            "[Fehler] Reconnect OpenCode Console to continue.\n", encoding="utf-8")
        summary = self.module.RunSummary()
        state = support.runner_state(self.module, package_id="AP-1")
        attempt = self.module.AttemptResult(
            outcome="retry", agent_rc=1, attempts=1, log_start_line=0)
        messages = []
        env = dict(os.environ)
        env["PYTHONPATH"] = str(SRC) + os.pathsep + env.get("PYTHONPATH", "")
        with mock.patch.object(self.module, "_block_package") as block, \
                mock.patch.object(
                    self.module, "tee",
                    side_effect=lambda _cfg, msg, *a, **kw: messages.append(str(msg))), \
                mock.patch.object(self.module, "_write_raw"), \
                mock.patch.object(self.module, "read_state_session", return_value=""), \
                mock.patch.object(self.module.time, "sleep"), \
                mock.patch.dict(os.environ, env, clear=False):
            result = self.module._package_classify_retry(
                config, state, summary, attempt)
        self.assertEqual("break", result.action)
        self.assertEqual("auth", result.error_class)
        self.assertEqual("auth", summary.error_class)
        self.assertEqual(1, block.call_count)
        self.assertFalse(
            [message for message in messages if message.startswith("Wiederhole")],
            "trotz Auth-Abbruch wurde eine Wiederholung angekündigt: %r" % messages)

    def test_successful_attempt_clears_the_run_error_state(self):
        """Vorbedingung: Quelltext des Läufers. Aktion: Erfolgspfad prüfen.

        Erwartung: im ``outcome == 'finished'``-Zweig werden sowohl
        ``error_class`` als auch ``error_detail`` auf ``''`` gesetzt. Fehlerfall:
        ein Lauf zeigt nach einer erfolgreichen Wiederholung weiter eine
        Fehlerkarte.
        """
        tree = ast.parse(RUNNER.read_text(encoding="utf-8"))
        run_attempts = next(
            node for node in tree.body
            if isinstance(node, ast.FunctionDef)
            and node.name == "_package_run_attempts"
        )
        cleared = set()
        for node in ast.walk(run_attempts):
            if not isinstance(node, ast.If):
                continue
            test = node.test
            is_finished = (
                isinstance(test, ast.Compare)
                and isinstance(test.left, ast.Name)
                and test.left.id == "outcome"
                and any(isinstance(item, ast.Constant) and item.value == "finished"
                        for item in test.comparators)
            )
            if not is_finished:
                continue
            for child in ast.walk(node):
                if not isinstance(child, (ast.Assign, ast.AugAssign)):
                    continue
                targets = child.targets if isinstance(child, ast.Assign) else [child.target]
                for target in targets:
                    if isinstance(target, ast.Attribute) and isinstance(target.value, ast.Name) \
                            and target.value.id == "summary":
                        if target.attr in ("error_class", "error_detail"):
                            value = child.value
                            if isinstance(value, ast.Constant) and value.value == "":
                                cleared.add(target.attr)
        self.assertEqual({"error_class", "error_detail"}, cleared,
                         "ein erfolgreicher Versuch löscht den Fehlerzustand nicht")

    def test_external_end_records_signal_class_and_signal_name(self):
        """Vorbedingung: laufender Agent, Signal TERM. Aktion: ``external_end``.

        Erwartung: ``register_finish`` bekommt Klasse ``signal`` und den
        Signalnamen im Hinweis. Fehlerfall: ein extern beendeter Lauf endet
        spurlos.
        """
        self.module._active_agent.ended = False
        with mock.patch.object(self.module, "register_finish") as finish, \
                mock.patch.object(self.module, "_stop_agent_and_server"), \
                mock.patch.object(self.module, "_restore_signal_defaults"), \
                mock.patch.object(self.module.os, "_exit", side_effect=SystemExit), \
                mock.patch.object(self.module, "tee"):
            with self.assertRaises(SystemExit):
                self.module.external_end("TERM", 143, self.config)

        self.assertEqual(1, finish.call_count)
        args, kwargs = finish.call_args
        values = list(args) + list(kwargs.values())
        self.assertIn("signal", values, "register_finish erhält keine Signalklasse")
        note = " ".join(str(value) for value in values)
        self.assertIn("TERM", note, "der Signalname fehlt im Hinweis")

    def test_final_finish_calls_persist_the_error_class(self):
        """Vorbedingung: Quelltext des Läufers. Aktion: Abschlussaufrufe suchen.

        Erwartung: jeder ``register_finish`` nach dem Paketlauf übergibt die
        Fehlerklasse aus dem ``RunSummary``. Fehlerfall: die Klassifikation
        geht beim letzten Schreibzugriff verloren.
        """
        tree = ast.parse(RUNNER.read_text(encoding="utf-8"))
        run = next(
            node for node in ast.walk(tree)
            if isinstance(node, ast.FunctionDef)
            and any(isinstance(child, ast.Call)
                    and isinstance(child.func, ast.Name)
                    and child.func.id == "_run_package_loop"
                    for child in ast.walk(node))
        )
        source = RUNNER.read_text(encoding="utf-8")
        loop_line = min(
            node.lineno for node in ast.walk(run)
            if isinstance(node, ast.Call)
            and isinstance(node.func, ast.Name)
            and node.func.id == "_run_package_loop"
        )
        calls = [
            node for node in ast.walk(run)
            if isinstance(node, ast.Call)
            and isinstance(node.func, ast.Name)
            and node.func.id == "register_finish"
            and node.lineno > loop_line
        ]
        self.assertGreater(len(calls), 0, "keine register_finish-Aufrufe gefunden")
        missing = [
            ast.get_source_segment(source, call) for call in calls
            if "error_class" not in (ast.get_source_segment(source, call) or "")
        ]
        self.assertEqual([], missing,
                         "register_finish ohne Fehlerklasse:\n" + "\n".join(str(m) for m in missing))


class ResultInfoRunTest(ResultsFixture):
    """``result_info`` liefert den Laufzustand für die Ticket-Ergebniskarte."""

    def test_result_info_includes_the_run_object_from_the_registry(self):
        """Vorbedingung: Ticket und Registereintrag mit Fehlerklasse.

        Aktion: ``vibe_services.result_info`` aufrufen. Erwartung: ein
        ``run``-Objekt mit ``state``, ``error_class``, ``error_detail``,
        ``note``, ``exit_code`` und ``log_tail``. Fehlerfall: das Ticketdetail
        zeigt keine Fehlerkarte bzw. keine Originalmeldung.
        """
        self.write_tickets([ticket_record("AP1", "Arbeit")])
        log_path = self.logs / "proj.log"
        log_path.write_text("erste Zeile\nletzte Zeile\n", encoding="utf-8")
        registry = vibe_runs.RunRegistry(str(self.runtime))
        record = registry.start(
            project=str(self.project), name="proj", key="proj", agent="coder",
            state="failed", error_class="quota", error_detail="TERM",
            log=str(log_path))
        registry.finish(record["id"], exit_code=3, state="failed",
                        error_class="quota", error_detail="TERM",
                        note="Kontingent leer")

        data = vibe_services.result_info(self.cli, "proj", "AP1")
        run = data.get("run")
        self.assertIsInstance(run, dict, "result_info liefert kein run-Objekt")
        for key in ("state", "error_class", "error_detail", "note", "exit_code",
                    "log_tail"):
            self.assertIn(key, run, "run." + key + " fehlt")
        self.assertEqual("failed", run["state"])
        self.assertEqual("quota", run["error_class"])
        self.assertEqual("TERM", run["error_detail"])
        self.assertEqual("Kontingent leer", run["note"])
        self.assertEqual(3, run["exit_code"])
        self.assertIn("letzte Zeile", run["log_tail"])

    def _result_info_run(self, register_state, session, session_live):
        """``result_info`` für einen Registerlauf mit vorgegebener Sitzungsprobe."""
        self.write_tickets([ticket_record("AP1", "Arbeit")])
        registry = vibe_runs.RunRegistry(str(self.runtime))
        record = registry.start(
            project=str(self.project), name="proj", key="proj", agent="coder",
            session=session, state=register_state)
        with mock.patch.object(
                self.cli, "tmux_session_state", return_value=session_live):
            data = vibe_services.result_info(self.cli, "proj", "AP1")
        return data.get("run"), registry, record

    def test_result_info_reports_ended_for_an_orphaned_run(self):
        """Vorbedingung: Registereintrag ``running`` mit Sitzungsnamen, aber
        nachweislich keiner tmux-Sitzung (Probe ``False``). Aktion:
        ``vibe_services.result_info`` aufrufen. Erwartung: ``run.state`` ist
        der Effektivzustand ``ended`` wie in ``/api/run-state`` und
        ``vibe runs list``, das Register bleibt unverändert ``running``.
        Fehlerfall: Die Ergebniskarte zeigt einen verwaisten Lauf weiter als
        laufend, während die übrige Oberfläche ihn als beendet meldet.
        """
        run, registry, record = self._result_info_run(
            "running", "vibe-374-ohne-sitzung", False)
        self.assertIsInstance(run, dict, "result_info liefert kein run-Objekt")
        self.assertEqual("ended", run.get("state"))
        self.assertEqual(
            "running", registry.get(record["id"]).get("state"),
            "die Anzeige darf das Register nicht umschreiben")

    def test_result_info_reports_running_for_a_live_session(self):
        """Vorbedingung: Registereintrag ``starting`` mit Sitzungsnamen und
        lebender tmux-Sitzung (Probe ``True``). Aktion:
        ``vibe_services.result_info`` aufrufen. Erwartung: ``run.state`` ist
        ``running``, das Register bleibt unverändert ``starting``.
        Fehlerfall: Ein gerade gestarteter, lebender Lauf erscheint in der
        Ergebniskarte nicht als laufend.
        """
        run, registry, record = self._result_info_run(
            "starting", "vibe-374-lebt", True)
        self.assertIsInstance(run, dict, "result_info liefert kein run-Objekt")
        self.assertEqual("running", run.get("state"))
        self.assertEqual(
            "starting", registry.get(record["id"]).get("state"),
            "die Anzeige darf das Register nicht umschreiben")


if __name__ == "__main__":
    unittest.main()
