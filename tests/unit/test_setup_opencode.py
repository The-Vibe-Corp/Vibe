"""ON-2 OpenCode-Schritt: Zustandsautomat und Aktionen mit Attrappen.

Aufruf: python3 -m unittest tests.unit.test_setup_opencode -v

Alle Fälle laufen hermetisch. ``probe``, ``auth_list``, ``models_state``,
Tresor, Installations- und Modellschreibzugriff sind injizierte Attrappen;
es gibt keinen Prozess-, Netz- oder Modellaufruf. Der einzige echte
Dateizugriff ist der verschlüsselte Tresor im temporären Zustandsordner
(die Fälle, die ``add_key``/``select_key`` prüfen).

Die Attrappen akzeptieren bewusst ``*args/**kwargs``: der Layer darf seine
Abhängigkeiten mit zusätzlichen Kontextargumenten aufrufen, ohne dass die
Tests an eine bestimmte Aufrufsignatur gekoppelt werden.
"""

import base64
import json
import os
import re
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock
from tests.unit.fixture_support import cleanup_temporary

REPO = Path(__file__).resolve().parents[2]
SRC = REPO / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from tests.unit import env_support  # noqa: E402

from vibe import (  # noqa: E402
    vibe_agents,
    vibe_harness,
    vibe_keys,
    vibe_models,
    vibe_opencode,
    vibe_paths,
    vibe_setup_opencode,
    vibe_teams,
)

# Zusammengesetzt, damit diese Testdatei selbst kein Geheimnis trägt.
SECRET = "sk-" + "Q7mZ4tR9xL" + "2pV8nB6kZa" + "ertyuiop12"
VAULT_KEY = base64.b64encode(b"v" * 32).decode("ascii")

FREE_MODEL = "opencode/free-test"
PAID_MODEL = "opencode/paid-test"
FOREIGN_MODEL = "openai/foreign-test"
REMOVED_MODEL = "opencode/removed-test"
KEYLESS_FREE_MODEL = "opencode/deepseek-v4.1-flash-free"
FOREIGN_FREE_MODEL = "openai/foreign-free-test"

# Abhängigkeitsnamen für die Schlüsselprüfung. Der Vertrag legt die Namen
# nicht wörtlich fest; die Tests übergeben deshalb dieselbe Attrappe unter
# allen plausiblen Namen und patchen zusätzlich ``vibe_keys.sync`` /
# ``vibe_keys.sync_reset`` (die dokumentierten Defaults). So bleibt der
# Vertrag (Reihenfolge, Ergebnis, Persistenz) geprüft, ohne dass ein Test
# je den echten Sync gegen das echte HOME oder den echten opencode-Binary
# auslösen kann.
KEY_CHECK_DEPS = ("key_check", "read_key_check", "key_check_record", "get_key_check")
KEY_SYNC_DEPS = (
    "key_sync", "sync_key", "vault_sync", "sync_selected_key", "sync_vault_key",
)
KEY_CHECK_FILE = "key_check.json"


def _check_record(result, name="opencode", provider="opencode", reason="",
                  checked_at="2026-12-18T10:00:00+00:00"):
    """Ein Datensatz der Schlüsselprüfung im Datei-/Payloadformat."""
    return {
        "schema": 1,
        "name": name,
        "provider": provider,
        "result": result,
        "reason": reason,
        "checked_at": checked_at,
    }


def _write_check_file(paths, record):
    """Schreibt einen Prüfdatensatz in die Zustandsdatei (Rechte 0600)."""
    target = Path(paths.state) / KEY_CHECK_FILE
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(record, ensure_ascii=False) + "\n", encoding="utf-8")
    target.chmod(0o600)
    return target


def _read_check_file(paths):
    """Liest die gespeicherte Prüfdatei als Dict (oder ``None``)."""
    target = Path(paths.state) / KEY_CHECK_FILE
    if not target.exists():
        return None
    return json.loads(target.read_text(encoding="utf-8"))


PROVIDER_CHECK_FILE = "provider_check.json"
MODEL_CHECK_FILE = "model_check.json"
CHECK_AT = "2026-12-18T10:00:00+00:00"


def _provider_check_record(provider="opencode", result="ok", reason="",
                           error="", model="", checked_at=CHECK_AT):
    """Ein Anbieter-Prüfdatensatz im Datei-/Payloadformat."""
    return {
        "schema": 1,
        "provider": provider,
        "result": result,
        "reason": reason,
        "error": error,
        "model": model,
        "checked_at": checked_at,
    }


def _model_check_record(model=FREE_MODEL, result="ok", reason="",
                        error="", checked_at=CHECK_AT):
    """Ein Modell-Prüfdatensatz im Datei-/Payloadformat."""
    return {
        "schema": 1,
        "model": model,
        "result": result,
        "reason": reason,
        "error": error,
        "checked_at": checked_at,
    }


def _write_checks_file(paths, filename, key, records):
    """Schreibt eine Prüfsammlung (``{"schema": 1, key: {...}}``, 0600)."""
    target = Path(paths.state) / filename
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(
        json.dumps({"schema": 1, key: records}, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    target.chmod(0o600)
    return target


def _write_provider_checks(paths, records):
    return _write_checks_file(paths, PROVIDER_CHECK_FILE, "providers", records)


def _write_model_checks(paths, records):
    return _write_checks_file(paths, MODEL_CHECK_FILE, "models", records)


def _read_checks_file(paths, filename):
    """Liest eine Prüfsammlungs-Datei als Dict (oder ``None``)."""
    target = Path(paths.state) / filename
    if not target.exists():
        return None
    return json.loads(target.read_text(encoding="utf-8"))


class AuthResult(dict):
    """Attrappen-Ergebnis der Anmeldeliste im Layer-Format."""

    def __init__(self, providers, output="", error=""):
        super().__init__(providers=list(providers), output=output, error=error)
        self.providers = list(providers)
        self.output = output
        self.error = error


class SelectedModel(dict):
    """Attrappen-Ergebnis der Modellauswahl im Layer-Format."""

    def __init__(self, model, source):
        provider = model.split("/", 1)[0] if "/" in model else ""
        super().__init__(selected=model, model=model, provider=provider, source=source)


class Recorder:
    """Sammelt Aufrufe einer injizierten Abhängigkeit."""

    def __init__(self, result=None):
        self.calls = []
        self.result = result

    def __call__(self, *args, **kwargs):
        self.calls.append((args, kwargs))
        if callable(self.result):
            return self.result(*args, **kwargs)
        return self.result

    def strings(self):
        """Alle Zeichenketten aus allen Aufrufen (für Agenten/Modell-IDs)."""
        values = []
        for args, kwargs in self.calls:
            for value in list(args) + list(kwargs.values()):
                if isinstance(value, str):
                    values.append(value)
                elif isinstance(value, (list, tuple)):
                    values.extend(item for item in value if isinstance(item, str))
        return values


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
        "VIBE_KEYS_VAULT_KEY": VAULT_KEY,
        "VIBE_CONFIG_FILE": str(home / ".config" / "vibe" / "config.json"),
    }
    return vibe_paths.resolve(environ=environ)


def _probe(status="ready", version="2.1.4", installed=None, message="", assumed=False):
    """Deterministische Harness-Probe im Vertragsrückgabemuster."""
    if installed is None:
        installed = status not in ("missing",)
    payload = {
        "harness": "opencode",
        "name": "OpenCode",
        "binary": "opencode",
        "installed": installed,
        "status": status,
        "version": version if status not in ("missing",) else "",
        "message": message,
    }
    if assumed:
        payload["assumed"] = True
    return payload


def _detail(anbieter="opencode", preis="unbekannt", daten="unbekannt", status="aktiv"):
    """Modell Detail im ``models_state.info``-Format."""
    preise = {
        "frei": {"status": "kostenlos", "text": "kostenlos"},
        "bezahlt": {"status": "bezahlt", "text": "1,00 / 2,00 EUR je 1M Token"},
        "unbekannt": {"status": "unbekannt", "text": "unbekannt"},
    }
    return {
        "anbieter": anbieter,
        "preis": preise[preis],
        "fakten": {"daten": {"wert": daten, "quelle": "", "datum": "", "art": "altbestand"}},
        "id_status": status,
        "hinweis": "",
    }


def _models_state(ids=None, info=None, error=""):
    """Deterministischer Modellkatalog; ``ids`` ist die Live-Liste."""
    ids = list(ids or [])
    info = dict(info or {})
    providers = sorted({value.split("/", 1)[0] for value in ids if "/" in value})
    return {
        "models": ids,
        "providers": providers,
        "stand": "",
        "error": error,
        "info": info,
        "info_unvollstaendig": [],
    }


def _deps(**overrides):
    """Standard-Attrappen; ``None`` bedeutet 'Abhängigkeit nicht überschreiben'."""
    deps = {
        "probe": lambda *a, **k: _probe(),
        "harness_selection": lambda *a, **k: {"selected": "opencode", "error": ""},
        "auth_list": lambda *a, **k: AuthResult([]),
        "models_state": lambda *a, **k: _models_state(),
        # Hermetischer Modell-Refresh nach erfolgreichem Key-Sync (GH-419,
        # Runde 5): Die Attrappe schreibt nichts und meldet Erfolg; Fälle,
        # die den Refresh selbst prüfen, überschreiben diesen Eintrag. Ohne
        # ihn würde der produktive Default ``vibe_models.models_refresh``
        # gegen die echte Umgebung laufen.
        "models_refresh": lambda *a, **k: {"ok": True},
        "vault_key": lambda *a, **k: b"v" * 32,
        "vault_entries": lambda *a, **k: [],
        "vault_selected": lambda *a, **k: None,
        # opencode ist noch nicht installiert, sonst wäre der Installations-
        # befehl leer. Die Probe kommt aus der injizierten Attrappe.
        "which": lambda name, *a, **k: (
            "/usr/bin/" + str(name) if str(name) == "npm" else None
        ),
        "selected_model": lambda *a, **k: None,
        # Hermetische Defaults für die Schlüsselprüfung: kein Datensatz und
        # ein Sync, der nichts schreibt. Tests, die einen Datensatz bzw.
        # eine Sync-Attrappe brauchen, überschreiben diese Einträge.
        **{name: (lambda *a, **k: None) for name in KEY_CHECK_DEPS},
        **{name: (lambda *a, **k: (True, "ok")) for name in KEY_SYNC_DEPS},
        # Deterministisch kein nutzerlokales Prefix: Bestandstests dürfen
        # keinen echten npm-Aufruf über die Standard-Abhängigkeit auslösen.
        "npm_prefix": lambda *a, **k: None,
        "install": lambda *a, **k: {
            "harness": "opencode", "code": 0, "output": "added 1 package",
            "already": False, "probe": _probe(),
        },
        "run_command": lambda argv, timeout=None, **k: (0, "OK"),
        "apply_model": lambda *a, **k: [],
    }
    for key, value in overrides.items():
        if value is None:
            deps.pop(key, None)
        else:
            deps[key] = value
    return deps


def _error_code(error):
    code = getattr(error, "code", None)
    if code is None and error.args:
        code = error.args[0]
    return code


class OpencodeFixture(unittest.TestCase):
    """Gemeinsamer, isolierter Zustandsordner und echter Tresor-Schlüssel."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        (self.root / "home").mkdir()
        self.paths = _paths(self.root)
        # HOME zeigt auf das temporäre Profil: Selbst ein versehentlich
        # erreichter echter Key-Sync schriebe auth.json nur hierher und
        # nie in das echte Nutzerprofil.
        patcher = mock.patch.dict(
            os.environ,
            {"VIBE_KEYS_VAULT_KEY": VAULT_KEY, "HOME": str(self.root / "home")},
        )
        patcher.start()
        self.addCleanup(patcher.stop)
        self.addCleanup(cleanup_temporary, self.tmp)

    def model_deps(self, selected=None):
        """Attrappen für verbundenen Anbieter und drei Modelltöne."""
        info = {
            FREE_MODEL: _detail(preis="frei"),
            PAID_MODEL: _detail(preis="bezahlt"),
            FOREIGN_MODEL: _detail(anbieter="openai", preis="bezahlt"),
        }
        return {
            "auth_list": lambda *a, **k: AuthResult(["opencode"]),
            "models_state": lambda *a, **k: _models_state(
                [FREE_MODEL, PAID_MODEL, FOREIGN_MODEL], info
            ),
            "selected_model": lambda *a, **k: selected,
        }

    def state(self, **overrides):
        return vibe_setup_opencode.state(paths=self.paths, deps=_deps(**overrides))

    def action(self, name, body, **overrides):
        return vibe_setup_opencode.action(
            name, body, paths=self.paths, deps=_deps(**overrides)
        )

    def error_code(self, name, body, **overrides):
        with self.assertRaises(Exception) as caught:
            self.action(name, body, **overrides)
        return _error_code(caught.exception)

    def select_real_entry(self, name="opencode", provider="opencode"):
        """Macht einen Eintrag im echten, isolierten Tresor zur Auswahl.

        Tests der Schlüsselprüfung richten die Auswahl doppelt ein (echter
        Tresor und ``vault_selected``-Attrappe), damit die Prüfung den
        Eintrag findet, egal über welchen Pfad die Implementierung ihn
        auflöst. Das Secret wird nie synchronisiert (Sync ist verrammelt).
        """
        selected = vibe_keys.selected_entry(self.paths.state)
        if selected and selected.get("name") == name:
            return selected
        names = {entry.get("name") for entry in vibe_keys.list_entries(self.paths.state)}
        if name not in names:
            vibe_keys.add_entry(self.paths.state, name, provider, SECRET)
        vibe_keys.select_entry(self.paths.state, name)
        return vibe_keys.selected_entry(self.paths.state)

    def key_check_overrides(self, run, sync=None, reset=None, entry=None):
        """Tresor-/Sync-Attrappen für ``check_key`` mit geteilter Auswahl.

        ``sync``/``reset`` werden unter allen plausiblen Abhängigkeitsnamen
        und zusätzlich als ``vibe_keys.sync``/``sync_reset`` eingebracht
        (siehe ``KEY_SYNC_DEPS``); der Aufrufer patcht die Modulattribute.
        """
        selected = entry or {
            "name": "opencode", "provider": "opencode", "masked": "sk-***",
        }
        overrides = {
            "run_command": run,
            "vault_entries": lambda *a, **k: [dict(selected)],
            "vault_selected": lambda *a, **k: dict(selected),
        }
        if sync is not None:
            for dep_name in KEY_SYNC_DEPS:
                overrides[dep_name] = sync
        return overrides


class ProbeStateTest(OpencodeFixture):
    """Zustandsautomat A/B/C/D/E/F/X aus der Probe und dem Zugang."""

    def test_missing_opencode_reports_state_a_with_install_command(self):
        """Vorbedingung: Probe meldet 'missing', npm ist im PATH.

        Aktion: Zustand berechnen. Erwartung: Zustand A, Code
        ``opencode_missing``, Installationsbefehl als Argumentliste und der
        Hinweis ``only_opencode``. Fehlerfall: Deploy ohne Installation oder
        ein Befehl mit Shell.
        """
        result = self.state(probe=lambda *a, **k: _probe(status="missing", installed=False))

        self.assertEqual("A", result["state"])
        self.assertEqual("opencode_missing", result["state_code"])
        self.assertFalse(result["opencode"]["installed"])
        self.assertTrue(result["install"]["npm"])
        self.assertEqual(
            ["npm", "install", "-g", "@opencode/cli"],
            list(result["install"]["command"]),
        )
        self.assertIn("only_opencode", result["hints"])
        self.assertNotIn("install_without_npm", result["hints"])

    def test_install_view_does_not_query_npm_prefix_when_installed(self):
        """Vorbedingung: OpenCode ist bereits installiert (Probe meldet ready).

        Erwartung: Die Sicht (und damit jeder State-Poll) fragt den
        npm-Prefix gar nicht erst ab – ohne Installationsbefehl ist der
        Wert ungenutzt und die Abfrage wäre ein echter Prozess pro Poll.
        Fehlerfall: Die Attrappe wird trotzdem aufgerufen.
        """
        calls = []

        def recording_prefix(*args, **kwargs):
            calls.append((args, kwargs))
            return str(self.root / "home" / ".local")

        result = self.state(
            probe=lambda *a, **k: _probe(), npm_prefix=recording_prefix
        )

        self.assertTrue(result["opencode"]["installed"])
        self.assertEqual([], calls)

    def test_install_view_shows_the_user_prefix_when_one_is_detected(self):
        """Vorbedingung: OpenCode fehlt, die Prefix-Abhängigkeit liefert einen Pfad.

        Erwartung: Der gezeigte Befehl trägt ``--prefix <Pfad>`` als
        Argumentliste. Fehlerfall: Der Assistent zeigt den globalen Befehl,
        der ohne Schreibrechte scheitert.
        """
        prefix = str(self.root / "home" / ".local")
        result = self.state(
            probe=lambda *a, **k: _probe(status="missing", installed=False),
            npm_prefix=lambda *a, **k: prefix,
        )

        self.assertEqual(
            ["npm", "install", "-g", "@opencode/cli", "--prefix", prefix],
            list(result["install"]["command"]),
        )

    def test_install_view_stays_unprefixed_without_a_user_prefix(self):
        """Vorbedingung: OpenCode fehlt, die Prefix-Abhängigkeit liefert nichts.

        Erwartung: Der bisherige globale Befehl bleibt unverändert.
        """
        result = self.state(
            probe=lambda *a, **k: _probe(status="missing", installed=False),
            npm_prefix=lambda *a, **k: None,
        )

        self.assertEqual(
            ["npm", "install", "-g", "@opencode/cli"],
            list(result["install"]["command"]),
        )

    def test_install_view_without_a_prefix_dependency_is_unchanged(self):
        """Vorbedingung: Direkt gebaute Abhängigkeiten ohne ``npm_prefix``.

        Erwartung: Die Sicht bleibt beim bisherigen Befehl; der fehlende
        Schlüssel wird nicht vorausgesetzt.
        """
        deps = _deps()
        deps.pop("npm_prefix", None)
        self.assertNotIn("npm_prefix", deps)

        view = vibe_setup_opencode._install_view(
            deps, _probe(status="missing", installed=False)
        )

        self.assertEqual(
            ["npm", "install", "-g", "@opencode/cli"], list(view["command"])
        )

    def test_missing_npm_adds_the_install_without_npm_hint(self):
        """Vorbedingung: OpenCode fehlt und npm fehlt ebenfalls."""
        result = self.state(
            probe=lambda *a, **k: _probe(status="missing", installed=False),
            which=lambda name, *a, **k: None,
        )

        self.assertEqual("A", result["state"])
        self.assertIn("install_without_npm", result["hints"])

    def test_timeout_error_and_unknown_versions_fail_closed_in_state_b(self):
        """Vorbedingung: Programm vorhanden, Version aber nicht lesbar.

        Aktion: Zustand für timeout/error/unknown berechnen. Erwartung:
        durchgängig Zustand B mit Code ``opencode_unreadable``; die
        Meldung der Versionsabfrage bleibt sichtbar. Fehlerfall: Weiter trotz
        unlesbarer Version.
        """
        for status in ("timeout", "error", "unknown"):
            with self.subTest(status=status):
                result = self.state(
                    probe=lambda *a, **k: _probe(
                        status=status, version="", message=" keine Version "
                    ),
                )

                self.assertEqual("B", result["state"])
                self.assertEqual("opencode_unreadable", result["state_code"])
                self.assertTrue(result["message"])
                self.assertNotEqual("F", result["state"])

    def test_assumed_version_with_ready_access_and_model_is_state_c(self):
        """Vorbedingung: Probe 'assumed', Anmeldung und Modell vorhanden."""
        result = self.state(
            probe=lambda *a, **k: _probe(status="assumed", assumed=True),
            auth_list=lambda *a, **k: AuthResult(["opencode"]),
            selected_model=lambda *a, **k: SelectedModel(FREE_MODEL, "coder"),
            models_state=lambda *a, **k: _models_state(
                [FREE_MODEL], {FREE_MODEL: _detail(preis="frei")}
            ),
        )

        self.assertEqual("C", result["state"])
        self.assertTrue(result["opencode"]["assumed"])
        self.assertIn("version_assumed", result["hints"])
        # Keine Versionsabweichungs-Meldung: Die Meldung darf weder eine
        # getestete Version noch ein nächstpassendes Profil behaupten.
        self.assertTrue(result["message"])
        self.assertNotIn("getestete", result["message"])
        self.assertNotIn("Profil", result["message"])

    def test_assumed_version_without_access_stays_in_state_d(self):
        """Vorbedingung: Probe 'assumed', aber keine Anmeldung und kein Modell."""
        result = self.state(probe=lambda *a, **k: _probe(status="assumed", assumed=True))

        self.assertEqual("D", result["state"])
        self.assertEqual("access_missing", result["state_code"])
        self.assertTrue(result["opencode"]["assumed"])

    def test_ready_with_access_and_model_reports_state_f(self):
        """Vorbedingung: lesbare Version, Anbieter verbunden, Modell gewählt."""
        result = self.state(
            auth_list=lambda *a, **k: AuthResult(["opencode"]),
            selected_model=lambda *a, **k: SelectedModel(FREE_MODEL, "coder"),
            models_state=lambda *a, **k: _models_state(
                [FREE_MODEL], {FREE_MODEL: _detail(preis="frei")}
            ),
        )

        self.assertEqual("F", result["state"])
        self.assertEqual("ready", result["state_code"])
        self.assertEqual(FREE_MODEL, result["model"]["selected"])
        self.assertEqual("coder", result["model"]["source"])

    def test_any_installed_version_is_accepted_without_tested_version_fields(self):
        """Vorbedingung: lesbare Version (2.6.0, 2.1.4 oder 9.9.9), verbunden.

        Erwartung: jede installierte Version gilt als ok — Zustand
        F/"ready" wie bisher, die Version wird gemeldet, aber der Payload
        trägt keine Felder einer geprüften/gepinnten Version
        (``tested_version``/``version_tested``/``local_install`` fehlen
        vollständig) und kein Hinweis meldet eine abweichende Version.
        Fehlerfall: eine Version wird als ungeprüft markiert, der Schritt
        gesperrt oder eine getestete Version besonders ausgezeichnet.
        """
        for version in ("2.6.0", "2.1.4", "9.9.9"):
            with self.subTest(version=version):
                result = self.state(
                    probe=lambda *a, **k: _probe(version=version),
                    **self.model_deps(SelectedModel(FREE_MODEL, "coder")),
                )

                self.assertEqual(version, result["opencode"]["version"])
                for field in ("tested_version", "version_tested",
                              "local_install"):
                    self.assertNotIn(field, result["opencode"],
                                     "Feld %s darf es nicht geben" % field)
                self.assertNotIn(
                    "tested_version",
                    json.dumps(result, ensure_ascii=False))
                self.assertEqual("F", result["state"])
                self.assertEqual("ready", result["state_code"])

    def test_unknown_version_keeps_state_b_without_tested_version_fields(self):
        """Vorbedingung: Programm antwortet, Version aber leer/unlesbar.

        Erwartung: Zustand B wie bisher (``opencode_unreadable``) und
        keinerlei Felder einer geprüften Version im Payload — aus der
        leeren Version darf weder „geprüft“ noch „ungeprüft“ abgeleitet
        werden. Fehlerfall: der Payload trägt ``tested_version`` o. ä.
        """
        result = self.state(
            probe=lambda *a, **k: _probe(status="ready", version=""),
        )

        self.assertEqual("", result["opencode"]["version"])
        for field in ("tested_version", "version_tested", "local_install"):
            self.assertNotIn(field, result["opencode"],
                             "Feld %s darf es nicht geben" % field)
        self.assertEqual("B", result["state"])
        self.assertEqual("opencode_unreadable", result["state_code"])

    def test_ready_without_a_selected_model_reports_state_f(self):
        """GH-339: Ein verbundener Anbieter genügt; das Modell blockiert nicht.

        Vorbedingung: lesbare Version, Anbieter verbunden, kein Modell gewählt,
        aber eine nutzbare Modellliste. Erwartung: Zustand F/"ready",
        ``model.selected`` bleibt leer und die Liste bleibt im Payload
        verfügbar. Fehlerfall: der frühere Blocker ``E``/``model_missing``.
        """
        result = self.state(
            auth_list=lambda *a, **k: AuthResult(["opencode"]),
            models_state=lambda *a, **k: _models_state(
                [FREE_MODEL], {FREE_MODEL: _detail(preis="frei")}
            ),
        )

        self.assertEqual("F", result["state"])
        self.assertEqual("ready", result["state_code"])
        self.assertEqual("", result["model"]["selected"])
        self.assertEqual([FREE_MODEL], [row["id"] for row in result["models"]])
        self.assertNotEqual("model_missing", result["state_code"])

    def test_empty_auth_list_has_no_connected_provider(self):
        """Vorbedingung: ``opencode auth list`` liefert eine leere Liste."""
        result = self.state(auth_list=lambda *a, **k: AuthResult([]))

        self.assertEqual("D", result["state"])
        self.assertFalse(result["access"]["connected"])
        self.assertIsNone(result["access"]["selected_key"])
        known = {entry["id"]: entry for entry in result["access"]["providers"]}
        self.assertIn("opencode", known)
        self.assertFalse(known["opencode"]["connected"])
        # GH-420: Kein verbundener Anbieter → auch kein Ungeprüft-Hinweis
        # und kein erreichbarer Anbieter; der Hinweis gilt nur, wenn ein
        # verbundener Anbieter ohne Check-Datensatz bleibt.
        self.assertFalse(result["access"]["reachable"])
        self.assertNotIn("provider_unchecked", result["hints"])
        self.assertIsNone(known["opencode"]["check"])
        self.assertFalse(known["opencode"]["reachable"])

    def test_filled_auth_list_connects_the_provider_and_adds_oauth_hint(self):
        """Vorbedingung: Anmeldeliste enthält einen Anbieter."""
        result = self.state(auth_list=lambda *a, **k: AuthResult(["opencode"]))

        self.assertTrue(result["access"]["connected"])
        self.assertEqual("opencode", result["access"]["source"])
        self.assertIn("oauth_sandbox", result["hints"])
        # GH-420: Angemeldet/verbunden ist nicht geprüft. Ohne eine echte
        # Mini-Anfrage ist kein Anbieter erreichbar, und der Hinweis
        # ``provider_unchecked`` muss den Unterschied offenlegen.
        self.assertFalse(result["access"]["reachable"])
        self.assertIn("provider_unchecked", result["hints"])
        row = {entry["id"]: entry for entry in result["access"]["providers"]}[
            "opencode"
        ]
        self.assertTrue(row["connected"])
        self.assertFalse(row["reachable"])
        self.assertIsNone(row["check"])

    def test_selected_vault_entry_without_opencode_registration_is_not_connected(self):
        """GH-419: Ein Tresorschlüssel allein verbindet nicht mehr.

        Vorbedingung: keine OpenCode-Anmeldung (``auth list`` leer), aber ein
        gewählter Tresoreintrag. Erwartung: Zustand D und kein verbundener
        Anbieter – der frühere Vault-Kurzschluss ist ersetzt durch die
        Meldung von ``opencode auth list``. Der gewählte Eintrag bleibt in
        ``vault.selected`` sichtbar. Fehlerfall: „Verbunden“/F, obwohl
        OpenCode den Schlüssel nicht kennt (der gemeldete GH-419-Defekt).
        """
        entry = {"id": "key-1", "name": "opencode", "provider": "opencode",
                 "created": "2026-01-01", "masked": "sk-***"}
        result = self.state(
            auth_list=lambda *a, **k: AuthResult([]),
            vault_entries=lambda *a, **k: [entry],
            vault_selected=lambda *a, **k: dict(entry),
        )

        self.assertEqual("D", result["state"])
        self.assertFalse(result["access"]["connected"])
        known = {row["id"]: row for row in result["access"]["providers"]}
        self.assertFalse(known["opencode"]["connected"])
        self.assertEqual("opencode", result["vault"]["selected"]["name"])
        self.assertNotIn("oauth_sandbox", result["hints"])
        # GH-420: Ohne verbundenen Anbieter gibt es auch keinen
        # Erreichbarkeits-Nachweis – der Hinweis provider_unchecked
        # entfällt (abgedeckt in test_empty_auth_list_has_no_connected_provider).
        self.assertFalse(result["access"]["reachable"])

    def test_missing_vault_key_is_explained_instead_of_aborting(self):
        """Vorbedingung: kein OS-Keyring und keine Umgebungsvariable."""
        def no_key(*args, **kwargs):
            raise ValueError("VIBE_KEYS_VAULT_KEY nicht gesetzt")

        result = self.state(vault_key=no_key)

        self.assertIn("vault_key_missing", result["hints"])
        self.assertFalse(result["vault"]["available"])
        self.assertTrue(result["vault"]["error"])

    def test_selected_vault_entry_without_unlockable_key_is_not_access(self):
        """Vorbedingung: Tresoreintrag gewählt, aber kein Tresorschlüssel.

        Aktion: Zustand mit leerer Anmeldeliste berechnen. Erwartung: der
        Eintrag zählt nicht als verbundener Zugang; Zustand D mit Hinweis
        ``vault_key_missing``, kein E oder F. Fehlerfall: ein gesperrter
        Tresor wird als Zugang gewertet und Weiter erlaubt.
        """
        entry = {"id": "key-1", "name": "opencode", "provider": "opencode",
                 "created": "2026-01-01", "masked": "sk-***"}

        def no_key(*args, **kwargs):
            raise ValueError("VIBE_KEYS_VAULT_KEY nicht gesetzt")

        result = self.state(
            vault_key=no_key,
            vault_entries=lambda *a, **k: [entry],
            vault_selected=lambda *a, **k: dict(entry),
        )

        self.assertEqual("D", result["state"])
        self.assertFalse(result["access"]["connected"])
        self.assertEqual("none", result["access"]["source"])
        self.assertIn("vault_key_missing", result["hints"])
        self.assertEqual("opencode", result["vault"]["selected"]["name"])

    def test_invalid_harness_selection_is_surfaced_as_state_x(self):
        """Vorbedingung: Harness-Auswahl unlesbar.

        Aktion: Probe/Anmeldung/Modelle zählen mit. Erwartung: Zustand X,
        Code ``harness_error`` und die Meldung des Harness-Layers in
        ``harness.error``; es wird nicht still auf OpenCode zurückgefallen.
        """
        def broken(*args, **kwargs):
            raise vibe_harness.HarnessError("harness.json ist unlesbar")

        result = self.state(
            harness_selection=broken,
            probe=lambda *a, **k: _probe(),
            auth_list=lambda *a, **k: AuthResult(["opencode"]),
            models_state=lambda *a, **k: _models_state(),
        )

        self.assertEqual("X", result["state"])
        self.assertEqual("harness_error", result["state_code"])
        self.assertIn("harness.json", result["harness"]["error"])
        self.assertEqual(["opencode"], list(result["harness"]["supported"]))
        # Die Attrappen dürfen für die Anzeige laufen; sie dürfen den
        # Zustand X aber nicht überschreiben (kein stiller Rückfall).
        self.assertNotEqual("F", result["state"])


class ModelStateTest(OpencodeFixture):
    """Modelle: Verbindung, Preis, Datenbedingungen, Frei-Kennzeichnung."""

    def _connected_state(self, ids, info):
        return self.state(
            auth_list=lambda *a, **k: AuthResult(["opencode"]),
            models_state=lambda *a, **k: _models_state(ids, info),
            selected_model=lambda *a, **k: SelectedModel(FREE_MODEL, "coder"),
        )

    def test_only_models_of_connected_providers_are_usable(self):
        """Vorbedingung: 'opencode' verbunden, 'openai' nicht."""
        info = {FREE_MODEL: _detail(), FOREIGN_MODEL: _detail(anbieter="openai")}
        result = self._connected_state([FREE_MODEL, FOREIGN_MODEL], info)
        rows = {row["id"]: row for row in result["models"]}

        self.assertTrue(rows[FREE_MODEL]["usable"])
        self.assertTrue(rows[FREE_MODEL]["provider_connected"])
        self.assertFalse(rows[FOREIGN_MODEL]["usable"])
        self.assertFalse(rows[FOREIGN_MODEL]["provider_connected"])
        self.assertTrue(rows[FOREIGN_MODEL]["reason"])
        # GH-420 (Kern des Tickets): ``usable`` bleibt die Berechtigung
        # (Eligibility) und ändert sich nicht – aber ein verbundenes
        # Provider-Faktum allein macht das Modell nicht ``verified``.
        # Ohne je gelaufene Mini-Anfrage ist es ungeprüft, nicht nutzbar.
        self.assertFalse(rows[FREE_MODEL]["verified"])
        self.assertFalse(rows[FREE_MODEL]["provider_reachable"])
        self.assertIsNone(rows[FREE_MODEL]["check"])
        self.assertIsNone(rows[FREE_MODEL]["provider_check"])
        self.assertFalse(rows[FOREIGN_MODEL]["verified"])
        self.assertFalse(rows[FOREIGN_MODEL]["provider_reachable"])
        self.assertIsNone(rows[FOREIGN_MODEL]["check"])
        self.assertIsNone(rows[FOREIGN_MODEL]["provider_check"])

    def test_unknown_price_and_data_terms_stay_unbekannt(self):
        """Vorbedingung: Katalog nennt weder Preis noch Datenbedingungen."""
        result = self._connected_state([FREE_MODEL], {FREE_MODEL: _detail()})
        row = result["models"][0]

        self.assertEqual("unbekannt", row["price"])
        self.assertTrue(row["price_unknown"])
        self.assertEqual("unbekannt", row["data_terms"])

    def test_free_model_flag_follows_the_catalog_price(self):
        """Vorbedingung: Katalog meldet ``status: kostenlos``."""
        result = self._connected_state(
            [FREE_MODEL], {FREE_MODEL: _detail(preis="frei")}
        )

        self.assertTrue(result["models"][0]["free"])

    def test_paid_model_is_not_marked_free(self):
        """Vorbedingung: bezahltes Modell mit belegtem Preis."""
        result = self._connected_state(
            [PAID_MODEL], {PAID_MODEL: _detail(preis="bezahlt")}
        )
        row = result["models"][0]

        self.assertFalse(row["free"])
        self.assertNotEqual("unbekannt", row["price"])

    def test_removed_model_is_listed_but_not_usable(self):
        """Vorbedingung: Modell-ID ist ``id_status: entfernt``."""
        info = {REMOVED_MODEL: _detail(status="entfernt")}
        result = self._connected_state([REMOVED_MODEL], info)
        row = result["models"][0]

        self.assertEqual(REMOVED_MODEL, row["id"])
        self.assertFalse(row["usable"])
        self.assertTrue(row["reason"])


class KeylessFreeModelTest(OpencodeFixture):
    """Keylose Free-Modelle des OpenCode-Anbieters ohne Auth/Tresor.

    Vertrag: Ein Modell mit Anbieter ``opencode``, Katalogpreis
    ``kostenlos``, in der Live-Modellliste und nicht entfernt ist ohne
    ``auth.json``/Tresor-Key nutzbar (``usable``, leerer ``reason``,
    ``keyless``), sobald die CLI lesbar ist; ``provider_connected``
    bleibt ehrlich falsch. Bezahlte OpenCode-Modelle und Free-Modelle
    fremder Anbieter bleiben ohne Auth nicht nutzbar. Mit einem
    keyless nutzbaren Free-Modell ist der Zugang verbunden (``state``
    F, bei assumed-Probe C), sonst bleibt es bei D; Modellwahl und
    Testanfrage akzeptieren das keyless Modell wie ein verbundenes.
    """

    def _keyless_deps(self, ids_info, selected=None):
        ids = [model_id for model_id, _detail in ids_info]
        info = {model_id: _detail for model_id, _detail in ids_info}
        return {
            "auth_list": lambda *a, **k: AuthResult([]),
            "vault_entries": lambda *a, **k: [],
            "vault_selected": lambda *a, **k: None,
            "models_state": lambda *a, **k: _models_state(ids, info),
            "selected_model": lambda *a, **k: selected,
        }

    def _mixed_info(self):
        return [
            (KEYLESS_FREE_MODEL, _detail(preis="frei")),
            (PAID_MODEL, _detail(preis="bezahlt")),
            (FOREIGN_FREE_MODEL, _detail(anbieter="openai", preis="frei")),
        ]

    def test_keyless_opencode_free_model_is_usable_without_auth_or_vault(self):
        """Frisches Home: Probe bereit, Auth/Tresor leer, Live-Liste mit
        keyless freiem, bezahltem und fremdem Free-Modell.

        Erwartung: Nur das freie OpenCode-Modell ist nutzbar und als
        keyless markiert, mit leerem Grund und ehrlich falschem
        ``provider_connected``; das bezahlte und das fremde Free-Modell
        bleiben ``provider_not_connected`` und nicht keyless.
        Fehlerfall: Das freie Modell bleibt ohne Anbieter-Anmeldung
        blockiert oder fremde/paid Modelle werden keyless.
        """
        result = self.state(**self._keyless_deps(self._mixed_info()))
        rows = {row["id"]: row for row in result["models"]}

        free = rows[KEYLESS_FREE_MODEL]
        self.assertTrue(free["free"])
        self.assertTrue(free["usable"])
        self.assertEqual("", free["reason"])
        self.assertTrue(free.get("keyless"))
        self.assertFalse(free["provider_connected"])

        paid = rows[PAID_MODEL]
        self.assertFalse(paid["usable"])
        self.assertEqual("provider_not_connected", paid["reason"])
        self.assertFalse(paid.get("keyless"))

        foreign = rows[FOREIGN_FREE_MODEL]
        self.assertTrue(foreign["free"])
        self.assertFalse(foreign["usable"])
        self.assertEqual("provider_not_connected", foreign["reason"])
        self.assertFalse(foreign.get("keyless"))

    def test_access_is_connected_via_a_keyless_free_model(self):
        """Ohne Auth/Tresor, aber mit keyless Free-Modell in der Live-Liste
        zählt der Zugang als verbunden: Zustand F (bereit), obwohl kein
        Modell gewählt ist und ``provider_connected`` falsch bleibt."""
        result = self.state(**self._keyless_deps(self._mixed_info()))

        self.assertEqual("F", result["state"])
        self.assertEqual("ready", result["state_code"])
        self.assertTrue(result["access"]["connected"])
        self.assertTrue(result["access"].get("keyless"))
        self.assertEqual("", result["model"]["selected"])

    def test_assumed_probe_with_keyless_free_model_is_state_c(self):
        """Wie oben, aber die Probe ist nur ``assumed``: Zustand C statt F,
        Zugang trotzdem als keyless verbunden gemeldet."""
        deps = self._keyless_deps(self._mixed_info())
        deps["probe"] = lambda *a, **k: _probe(status="assumed", assumed=True)
        result = self.state(**deps)

        self.assertEqual("C", result["state"])
        self.assertTrue(result["access"]["connected"])
        self.assertTrue(result["access"].get("keyless"))

    def test_without_auth_and_without_keyless_free_model_state_stays_d(self):
        """Nur bezahlte/fremde Modelle und kein Auth/Tresor: Zustand D,
        kein verbundener und kein keyless Zugang."""
        info = [
            (PAID_MODEL, _detail(preis="bezahlt")),
            (FOREIGN_FREE_MODEL, _detail(anbieter="openai", preis="frei")),
        ]
        result = self.state(**self._keyless_deps(info))

        self.assertEqual("D", result["state"])
        self.assertEqual("access_missing", result["state_code"])
        self.assertFalse(result["access"]["connected"])
        self.assertFalse(result["access"].get("keyless"))

    def test_removed_keyless_free_model_is_not_usable(self):
        """Ein als entfernt markiertes Free-Modell wird trotz Katalogpreis
        ``kostenlos`` nicht keyless nutzbar."""
        info = [(KEYLESS_FREE_MODEL, _detail(preis="frei", status="entfernt"))]
        result = self.state(**self._keyless_deps(info))
        row = result["models"][0]

        self.assertFalse(row["usable"])
        self.assertEqual("model_removed", row["reason"])
        self.assertFalse(row.get("keyless"))
        self.assertEqual("D", result["state"])

    def test_select_model_accepts_the_keyless_free_model(self):
        """``select_model`` schreibt das keyless Free-Modell ohne Auth/Tresor
        wie ein verbundenes Modell; ein bezahltes bleibt ohne Auth abgelehnt."""
        write = Recorder(lambda model, names: list(names))
        result = self.action(
            "select_model", {"action": "select_model", "model": KEYLESS_FREE_MODEL},
            apply_model=write, **self._keyless_deps(self._mixed_info()),
        )

        self.assertTrue(result["ok"])
        self.assertTrue(all(
            KEYLESS_FREE_MODEL in str(call) for call in write.calls
        ), "Es wurde ein anderes Modell geschrieben: " + repr(write.calls))
        self.assertTrue(
            {"coder", "tester", "reviewer"} <= set(result.get("updated") or []),
            "Die Antwort meldet nicht alle Standardagenten: "
            + repr(result.get("updated")),
        )

        rejected_write = Recorder([])
        code = self.error_code(
            "select_model", {"action": "select_model", "model": PAID_MODEL},
            apply_model=rejected_write, **self._keyless_deps(self._mixed_info()),
        )
        self.assertEqual("model_not_usable", code)
        self.assertEqual([], rejected_write.calls)

    def test_test_request_runs_the_keyless_free_model_without_auth(self):
        """``test_request`` mit Zustimmung führt den injizierten Runner für
        das keyless Free-Modell aus – explizit über die Body-Angabe und über
        die gespeicherte Auswahl; ohne Zustimmung bleibt der Guard zu."""
        # Explizites Modell (Zeilen-Knopf der Oberfläche).
        run = Recorder((0, "OK"))
        result = self.action(
            "test_request",
            {"action": "test_request", "consent": True,
             "model": KEYLESS_FREE_MODEL},
            run_command=run, **self._keyless_deps(self._mixed_info()),
        )
        self.assertEqual("ok", result["result"])
        self.assertEqual(1, len(run.calls))
        argv = list(run.calls[0][0][0])
        self.assertIn(KEYLESS_FREE_MODEL, argv)

        # Gespeicherte Auswahl ohne Body-Modell.
        run = Recorder((0, "OK"))
        deps = self._keyless_deps(
            self._mixed_info(),
            selected=SelectedModel(KEYLESS_FREE_MODEL, "coder"),
        )
        result = self.action(
            "test_request", {"action": "test_request", "consent": True},
            run_command=run, **deps,
        )
        self.assertEqual("ok", result["result"])
        self.assertEqual(1, len(run.calls))

        # Ohne Zustimmung läuft kein Runner, auch nicht keyless.
        run = Recorder((0, "OK"))
        code = self.error_code(
            "test_request",
            {"action": "test_request", "model": KEYLESS_FREE_MODEL},
            run_command=run, **self._keyless_deps(self._mixed_info()),
        )
        self.assertEqual("consent_required", code)
        self.assertEqual([], run.calls)

        # Ein bezahltes Modell bleibt ohne Auth ``not_connected``.
        run = Recorder((0, "OK"))
        code = self.error_code(
            "test_request",
            {"action": "test_request", "consent": True, "model": PAID_MODEL},
            run_command=run, **self._keyless_deps(self._mixed_info()),
        )
        self.assertEqual("not_connected", code)
        self.assertEqual([], run.calls)

    def test_matching_non_ok_key_check_blocks_the_keyless_free_model_everywhere(self):
        """GH-373-Gate: passender Nicht-``ok``-Datensatz sperrt das keyless
        Free-Modell in Zustand, Modellwahl und Testanfrage gleichermaßen.

        Vorbedingung: leere Anmeldeliste, ein gewählter echter Tresoreintrag
        (zusätzlich als Tresor-Attrappen gespiegelt) und ein passender
        Prüfdatensatz (``name``/``provider`` = ``opencode``) mit ``result``
        in (``rejected``, ``pending``, ``unchecked``); die Live-Liste enthält
        das keyless freie OpenCode-Modell.
        Erwartung je Ergebnis: Zustand D, Zugang weder verbunden noch
        keyless, die Free-Zeile ist nicht nutzbar (``provider_not_connected``,
        nicht keyless); ``select_model`` wirft ``model_not_usable`` und
        schreibt nichts, ``test_request`` (mit Zustimmung, explizites Modell)
        wirft ``not_connected`` und ruft den Runner nicht auf.
        Fehlerfall: ``select_model`` akzeptiert das Modell über eine
        ungegatete keylose Liste, obwohl Zustand und Testanfrage es sperren.
        """
        self.select_real_entry()
        entry = {"id": "key-1", "name": "opencode", "provider": "opencode",
                 "masked": "sk-***"}

        for result_value in ("rejected", "pending", "unchecked"):
            with self.subTest(result=result_value):
                reason = "auth_error" if result_value == "rejected" else ""
                record = _check_record(result_value, reason=reason)
                _write_check_file(self.paths, record)
                deps = self._keyless_deps(self._mixed_info())
                deps.update({
                    "vault_entries": lambda *a, **k: [dict(entry)],
                    "vault_selected": lambda *a, **k: dict(entry),
                })
                for dep_name in KEY_CHECK_DEPS:
                    deps[dep_name] = lambda *a, _r=record, **k: dict(_r)

                result = self.state(**deps)
                self.assertEqual("D", result["state"], result_value)
                self.assertFalse(result["access"]["connected"], result_value)
                self.assertFalse(result["access"].get("keyless"), result_value)
                row = {item["id"]: item for item in result["models"]}[
                    KEYLESS_FREE_MODEL]
                self.assertFalse(row["usable"], result_value)
                self.assertEqual(
                    "provider_not_connected", row["reason"], result_value)
                self.assertFalse(row.get("keyless"), result_value)

                write = Recorder(lambda model, names: list(names))
                with self.assertRaises(
                        vibe_setup_opencode.SetupOpenCodeError) as caught:
                    self.action(
                        "select_model",
                        {"action": "select_model", "model": KEYLESS_FREE_MODEL},
                        apply_model=write, **deps,
                    )
                self.assertEqual(
                    "model_not_usable", _error_code(caught.exception),
                    result_value)
                self.assertEqual([], write.calls, result_value)

                run = Recorder((0, "OK"))
                with self.assertRaises(
                        vibe_setup_opencode.SetupOpenCodeError) as caught:
                    self.action(
                        "test_request",
                        {"action": "test_request", "consent": True,
                         "model": KEYLESS_FREE_MODEL},
                        run_command=run, **deps,
                    )
                self.assertEqual(
                    "not_connected", _error_code(caught.exception), result_value)
                self.assertEqual([], run.calls, result_value)

    def test_keyless_free_model_stays_usable_without_a_matching_non_ok_record(self):
        """Gegenprobe: ohne Datensatz oder mit ``ok``-Datensatz bleibt das
        keyless Free-Modell nutzbar.

        Vorbedingung wie im Gate-Fall (leere Anmeldeliste, gewählter
        Tresoreintrag), aber kein passender Prüfdatensatz bzw. ein passender
        ``ok``-Datensatz. Erwartung je Fall: Zustand F, Zugang keyless
        verbunden, Free-Zeile nutzbar und keyless; ``select_model`` schreibt
        das Modell und ``test_request`` (mit Zustimmung, explizites Modell)
        führt den injizierten Runner aus. Fehlerfall: Das Gate sperrte auch
        ohne Nicht-``ok``-Datensatz oder bei ``ok``.
        """
        self.select_real_entry()
        entry = {"id": "key-1", "name": "opencode", "provider": "opencode",
                 "masked": "sk-***"}
        scenarios = (
            ("no record", None),
            ("matching ok record", _check_record("ok")),
        )
        for label, record in scenarios:
            with self.subTest(label=label):
                target = Path(self.paths.state) / KEY_CHECK_FILE
                if record is None:
                    target.unlink(missing_ok=True)
                else:
                    _write_check_file(self.paths, record)
                deps = self._keyless_deps(self._mixed_info())
                deps.update({
                    "vault_entries": lambda *a, **k: [dict(entry)],
                    "vault_selected": lambda *a, **k: dict(entry),
                })
                for dep_name in KEY_CHECK_DEPS:
                    deps[dep_name] = (
                        lambda *a, _r=record, **k: dict(_r) if _r else None
                    )

                result = self.state(**deps)
                self.assertEqual("F", result["state"], label)
                self.assertTrue(result["access"]["connected"], label)
                self.assertTrue(result["access"].get("keyless"), label)
                row = {item["id"]: item for item in result["models"]}[
                    KEYLESS_FREE_MODEL]
                self.assertTrue(row["usable"], label)
                self.assertEqual("", row["reason"], label)
                self.assertTrue(row.get("keyless"), label)

                write = Recorder(lambda model, names: list(names))
                selected = self.action(
                    "select_model",
                    {"action": "select_model", "model": KEYLESS_FREE_MODEL},
                    apply_model=write, **deps,
                )
                self.assertTrue(selected["ok"], label)
                self.assertTrue(all(
                    KEYLESS_FREE_MODEL in str(call) for call in write.calls
                ), label + ": " + repr(write.calls))

                run = Recorder((0, "OK"))
                tested = self.action(
                    "test_request",
                    {"action": "test_request", "consent": True,
                     "model": KEYLESS_FREE_MODEL},
                    run_command=run, **deps,
                )
                self.assertEqual("ok", tested["result"], label)
                self.assertEqual(1, len(run.calls), label)
                argv = list(run.calls[0][0][0])
                self.assertIn(KEYLESS_FREE_MODEL, argv, label)

    def test_keyless_free_model_does_not_open_access_without_a_usable_cli(self):
        """Ein Cache-Treffer öffnet ohne nutzbare CLI keinen keylosen Zugang.

        Vorbedingung: Live-/Cache-Liste enthält das keyless freie
        OpenCode-Modell, Auth/Tresor sind leer, aber die CLI ist nicht
        nutzbar (Probe ``missing`` bzw. Harness-Auswahl unlesbar).
        Erwartung je Fall: Zustand A bzw. X, ``access.keyless`` falsch,
        ``access.keyless_models`` leer und ``access.connected`` falsch; die
        Free-Zeile ist weder ``usable`` noch ``keyless`` und meldet
        ``provider_not_connected``.
        Fehlerfall: Das keylose Modell macht den Zugang trotz fehlender
        Installation/lesbarer Harness-Auswahl verbunden.
        Die Gegenprobe (Probe ``ready`` → F/keyless) deckt bereits
        ``test_access_is_connected_via_a_keyless_free_model`` ab.
        """
        def broken(*args, **kwargs):
            raise vibe_harness.HarnessError("harness.json ist unlesbar")

        scenarios = (
            ("probe missing", "A",
             {"probe": lambda *a, **k: _probe(status="missing", installed=False)}),
            ("harness error", "X", {"harness_selection": broken}),
        )
        for label, expected_state, overrides in scenarios:
            with self.subTest(label=label):
                deps = self._keyless_deps(self._mixed_info())
                deps.update(overrides)

                result = self.state(**deps)

                self.assertEqual(expected_state, result["state"], label)
                self.assertFalse(result["access"]["connected"], label)
                self.assertFalse(result["access"].get("keyless"), label)
                self.assertEqual([], result["access"]["keyless_models"], label)
                row = {item["id"]: item for item in result["models"]}[
                    KEYLESS_FREE_MODEL]
                self.assertFalse(row["usable"], label)
                self.assertFalse(row.get("keyless"), label)
                self.assertEqual(
                    "provider_not_connected", row["reason"], label)

    def test_check_key_does_not_use_the_keyless_free_model_as_probe_model(self):
        """``check_key`` wird über ein keyless Free-Modell nicht ``ok``.

        Vorbedingung: leere Anmeldeliste, ein gewählter Tresoreintrag für
        ``opencode`` (echter Eintrag plus Attrappen), passender
        ``rejected``-Datensatz und das keyless freie OpenCode-Modell in der
        Live-Liste; Sync- und Runner-Attrappen sind verriegelt.
        Aktion: ``check_key`` mit Zustimmung. Erwartung: ``unchecked`` mit
        Grund ``no_model`` in Antwort und Datei, kein Runner-Aufruf und
        kein ``ok`` – das Prüfmodell muss über den Anbieter selbst nutzbar
        sein, nicht keyless.
        Fehlerfall: Die Prüfung läuft über das keylose Modell und schreibt
        bei Runner-Erfolg ``ok``, obwohl der Schlüssel ohne Anbieter gar
        nicht geprüft wurde.
        """
        self.select_real_entry()
        entry = {"id": "key-1", "name": "opencode", "provider": "opencode",
                 "masked": "sk-***"}
        record = _check_record("rejected", reason="auth_error")
        _write_check_file(self.paths, record)
        deps = self._keyless_deps(self._mixed_info())
        deps.update({
            "vault_entries": lambda *a, **k: [dict(entry)],
            "vault_selected": lambda *a, **k: dict(entry),
        })
        for dep_name in KEY_CHECK_DEPS:
            deps[dep_name] = lambda *a, _r=record, **k: dict(_r)
        sync = Recorder((True, "ok"))
        for dep_name in KEY_SYNC_DEPS:
            deps[dep_name] = sync
        run = Recorder((0, "OK"))

        result = self.action(
            "check_key", {"action": "check_key", "consent": True},
            run_command=run, **deps,
        )

        self.assertEqual(1, len(sync.calls))
        self.assertEqual([], run.calls)
        self.assertEqual("unchecked", result["check"]["result"])
        self.assertEqual("no_model", result["check"]["reason"])
        stored = _read_check_file(self.paths)
        self.assertIsNotNone(stored)
        self.assertEqual("unchecked", stored["result"])
        self.assertEqual("no_model", stored["reason"])

    def test_model_warning_stays_empty_for_the_keyless_free_model(self):
        """Die Laufstart-Warnung meldet das keyless Free-Modell nicht als
        nicht nutzbar; ein bezahltes Modell ohne Auth bleibt gewarnt."""
        info = {
            KEYLESS_FREE_MODEL: _detail(preis="frei", status="aktiv"),
            PAID_MODEL: _detail(preis="bezahlt", status="aktiv"),
        }
        models_state = _models_state([KEYLESS_FREE_MODEL, PAID_MODEL], info)
        target = Path(self.paths.models_cache_file)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(
            json.dumps(models_state, ensure_ascii=False), encoding="utf-8")
        deps = _deps(
            auth_list=lambda *a, **k: AuthResult([]),
            models_state=lambda *a, **k: dict(models_state),
        )

        self.assertEqual(
            "", vibe_setup_opencode.model_warning(
                KEYLESS_FREE_MODEL, paths=self.paths, deps=deps),
        )
        self.assertEqual(
            "Warnung: Modell " + PAID_MODEL
            + " ist nicht nutzbar (provider_not_connected).",
            vibe_setup_opencode.model_warning(
                PAID_MODEL, paths=self.paths, deps=deps),
        )


class AccessConnectedTest(OpencodeFixture):
    """Leichte Zugangsprüfung ``access_connected`` (GH-492-Follow-up).

    Vertrag: Ein verbundener Anbieter (nach dem bestehenden Gate) liefert
    ``True``, ohne den Modellstand zu lesen; ein vom Gate gesperrter
    Anbieter zählt nicht und sperrt auch seine keyless Free-Modelle. Ohne
    Anbieter zählt ein keyless nutzbares Free-Modell nur bei nutzbarer CLI
    (kein Harness-Fehler, Probe ``ready``/``assumed`` mit lesbarer
    Version); bezahlte und fremde Free-Modelle zählen nicht.
    Produktionsaufrufe ohne injizierte Abhängigkeiten werden kurz je
    Zustandsordner zwischengespeichert; injizierte Aufrufe umgehen den
    Cache.
    """

    def setUp(self):
        super().setUp()
        forget = getattr(
            vibe_setup_opencode, "forget_access_cache", lambda: None)
        forget()
        self.addCleanup(forget)

    def _access_connected(self, **overrides):
        return vibe_setup_opencode.access_connected(
            paths=self.paths, deps=_deps(**overrides))

    def test_connected_auth_provider_is_true_without_reading_models(self):
        """Vorbedingung: ``auth list`` meldet einen Anbieter.

        Erwartung: ``True`` über den Fast-Path, ohne ``models_state`` zu
        lesen. Fehlerfall: Der leichte Probe liest erst den vollen
        Modellstand (der teure Pfad, den GH-492 vermeiden will).
        """
        auth = Recorder(AuthResult(["opencode"]))
        models = Recorder(_models_state(
            [KEYLESS_FREE_MODEL], {KEYLESS_FREE_MODEL: _detail(preis="frei")}))

        result = self._access_connected(auth_list=auth, models_state=models)

        self.assertTrue(result)
        self.assertTrue(auth.calls)
        self.assertEqual([], models.calls)

    def test_rejected_key_check_blocks_auth_and_keyless_access(self):
        """Vorbedingung: ``auth list`` meldet ``opencode``, der gewählte
        Tresoreintrag trägt aber einen passenden ``rejected``-Datensatz;
        die Live-Liste enthält das keyless freie OpenCode-Modell.

        Erwartung: ``False`` – das GH-373-Gate trennt den Anbieter vom
        Zugang und sperrt zugleich seine keyless Free-Modelle, wie in
        ``_access_view``. Fehlerfall: Die leichte Prüfung zählt den
        gemeldeten Anbieter (oder fällt aufs keyless Modell zurück),
        obwohl der volle Zustand D meldet.
        """
        self.select_real_entry()
        entry = {"id": "key-1", "name": "opencode", "provider": "opencode",
                 "masked": "sk-***"}
        record = _check_record("rejected", reason="auth_error")
        _write_check_file(self.paths, record)
        models = Recorder(_models_state(
            [KEYLESS_FREE_MODEL], {KEYLESS_FREE_MODEL: _detail(preis="frei")}))
        overrides = {
            "auth_list": Recorder(AuthResult(["opencode"])),
            "models_state": models,
            "vault_entries": lambda *a, **k: [dict(entry)],
            "vault_selected": lambda *a, **k: dict(entry),
        }
        for dep_name in KEY_CHECK_DEPS:
            overrides[dep_name] = lambda *a, _r=record, **k: dict(_r)

        result = self._access_connected(**overrides)

        self.assertFalse(result)

    def test_no_auth_with_keyless_free_model_and_usable_cli_is_true(self):
        """Vorbedingung: keine Anmeldung, nutzbare CLI (Probe ``ready``
        oder ``assumed``, je mit lesbarer Version), Live-Liste mit keyless
        freiem OpenCode-Modell.

        Erwartung je Fall: ``True`` und der Modellstand wurde gelesen –
        nur er kann das keyless Modell belegen.
        """
        probes = (
            ("ready", lambda *a, **k: _probe(status="ready")),
            ("assumed", lambda *a, **k: _probe(status="assumed", assumed=True)),
        )
        for label, probe in probes:
            with self.subTest(label=label):
                models = Recorder(_models_state(
                    [KEYLESS_FREE_MODEL],
                    {KEYLESS_FREE_MODEL: _detail(preis="frei")}))

                result = self._access_connected(
                    auth_list=lambda *a, **k: AuthResult([]),
                    models_state=models, probe=probe)

                self.assertTrue(result, label)
                self.assertTrue(models.calls, label)

    def test_no_auth_without_a_keyless_free_model_is_false(self):
        """Vorbedingung: keine Anmeldung, nutzbare CLI, aber nur ein
        bezahltes OpenCode-Modell und ein fremdes Free-Modell.

        Erwartung: ``False`` – weder bezahlt noch fremd zählt keyless,
        wie in der bestehenden ``_access_view``-Semantik.
        """
        info = {
            PAID_MODEL: _detail(preis="bezahlt"),
            FOREIGN_FREE_MODEL: _detail(anbieter="openai", preis="frei"),
        }
        models = Recorder(_models_state([PAID_MODEL, FOREIGN_FREE_MODEL], info))

        result = self._access_connected(
            auth_list=lambda *a, **k: AuthResult([]), models_state=models)

        self.assertFalse(result)
        self.assertTrue(models.calls)

    def test_no_auth_with_keyless_free_model_but_unusable_cli_is_false(self):
        """Vorbedingung: keine Anmeldung, keyless Free-Modell in der
        Live-Liste, aber die CLI ist nicht nutzbar (Probe ``unknown``
        oder ``ready`` ohne Version, oder unlesbare Harness-Auswahl).

        Erwartung je Fall: ``False`` und kein Lesen des Modellstands –
        ein Cache-Treffer öffnet ohne nutzbare CLI keinen Zugang.
        Fehlerfall: Das keylose Modell verbindet trotz fehlender CLI.
        """
        def broken(*args, **kwargs):
            raise vibe_harness.HarnessError("harness.json ist unlesbar")

        scenarios = (
            ("probe unknown without version",
             {"probe": lambda *a, **k: _probe(status="unknown", version="")}),
            ("probe ready without version",
             {"probe": lambda *a, **k: _probe(status="ready", version="")}),
            ("harness selection error",
             {"harness_selection": broken}),
        )
        for label, overrides in scenarios:
            with self.subTest(label=label):
                models = Recorder(_models_state(
                    [KEYLESS_FREE_MODEL],
                    {KEYLESS_FREE_MODEL: _detail(preis="frei")}))
                result = self._access_connected(
                    auth_list=lambda *a, **k: AuthResult([]),
                    models_state=models, **overrides)

                self.assertFalse(result, label)
                self.assertEqual([], models.calls, label)

    def test_production_calls_are_cached_until_the_cache_is_forgotten(self):
        """Vorbedingung: Produktionsaufruf (``deps`` fehlt), dessen
        Abhängigkeiten über das gepatchte ``_resolve_deps`` auf
        hermetische Attrappen zeigen – kein echter opencode-Lauf.

        Erwartung: Zwei sofortige Aufrufe für denselben Zustandsordner
        lesen die Anmeldeliste nur einmal (Cache-Treffer); ein anderer
        Zustandsordner hat einen eigenen Eintrag und liest erneut; nach
        ``forget_access_cache()`` wird auch der erste Ordner erneut
        gelesen. Die Cache-TTL ist positiv (ihr genauer Wert ist kein
        Vertragsdetail).
        """
        auth = Recorder(AuthResult(["opencode"]))
        models = Recorder(_models_state())
        ephemeral = _deps(auth_list=auth, models_state=models)
        other_paths = _paths(self.root / "other")

        with mock.patch.object(
                vibe_setup_opencode, "_resolve_deps", return_value=ephemeral):
            first = vibe_setup_opencode.access_connected(paths=self.paths)
            second = vibe_setup_opencode.access_connected(paths=self.paths)
            self.assertEqual(1, len(auth.calls))

            other = vibe_setup_opencode.access_connected(paths=other_paths)
            self.assertEqual(2, len(auth.calls))

            vibe_setup_opencode.forget_access_cache()
            third = vibe_setup_opencode.access_connected(paths=self.paths)

        self.assertTrue(first)
        self.assertTrue(second)
        self.assertTrue(other)
        self.assertTrue(third)
        self.assertEqual([], models.calls)
        self.assertEqual(3, len(auth.calls))
        self.assertGreater(vibe_setup_opencode.ACCESS_CACHE_TTL, 0)

    def test_injected_deps_bypass_the_cache(self):
        """Vorbedingung: Aufrufe mit injizierten Abhängigkeiten.

        Erwartung: Jeder Aufruf liest die Anmeldeliste selbst; der
        Produktions-Cache gilt nur ohne injizierte Abhängigkeiten, damit
        hermetische Aufrufe deterministisch bleiben.
        """
        auth = Recorder(AuthResult(["opencode"]))
        deps = _deps(auth_list=auth, models_state=Recorder(_models_state()))

        first = vibe_setup_opencode.access_connected(
            paths=self.paths, deps=deps)
        second = vibe_setup_opencode.access_connected(
            paths=self.paths, deps=deps)

        self.assertTrue(first)
        self.assertTrue(second)
        self.assertEqual(2, len(auth.calls))


class ActionTest(OpencodeFixture):
    """Aktionen: Zustimmung, Validierung, Schlüssel und Modellwahl."""

    def test_install_requires_consent_and_does_not_run_without_it(self):
        """Vorbedingung: Aktion ``install`` ohne ``consent``."""
        install = Recorder({"harness": "opencode", "code": 0, "output": "",
                            "probe": _probe()})

        code = self.error_code("install", {"action": "install"}, install=install)

        self.assertEqual("consent_required", code)
        self.assertEqual([], install.calls)

    def test_install_with_consent_uses_a_plain_argument_list(self):
        """Vorbedingung: ``consent: true`` und ein Attrappen-Installer."""
        install = Recorder({"harness": "opencode", "code": 0,
                            "output": "added 1 package", "already": False,
                            "probe": _probe()})

        result = self.action(
            "install", {"action": "install", "consent": True}, install=install
        )

        self.assertTrue(result["ok"])
        self.assertEqual(1, len(install.calls))
        self.assertIn("opencode", install.calls[0][0] or install.calls[0][1].values())
        self.assertNotIn("shell", install.calls[0][1])
        self.assertEqual("added 1 package", result["output"])

    def test_install_with_nonzero_exit_fails_with_cause_and_original_output(self):
        """Vorbedingung: Installer beendet sich mit Exit 13 (EACCES auf /usr/local).

        Aktion: ``install`` mit Zustimmung. Erwartung: der Exit-Code
        bestimmt den Status, also kein Erfolg und keine Erfolgmeldung,
        sondern ein ``install_failed``-Fehler mit HTTP-Status >= 400. Die
        Meldung nennt die verständliche Ursache (Schreibrechte auf
        ``/usr/local``), enthält den Exit-Code und trägt die
        Originalausgabe des Installers nicht leer mit sich. Fehlerfall:
        „Installation abgeschlossen“ trotz Fehler oder eine leere
        Originalmeldung. Ein generischer Fehler (Exit 1, ENOTFOUND) wird
        ebenfalls als fehlgeschlagen gemeldet und behält seine Ausgabe.
        """
        output = (
            "npm error code EACCES\n"
            "npm error syscall mkdir\n"
            "npm error path /usr/local/lib/node_modules/@opencode/cli\n"
            "npm error errno -13\n"
            "npm error EACCES: permission denied, "
            "mkdir '/usr/local/lib/node_modules/@opencode/cli'"
        )
        install = Recorder({"harness": "opencode", "code": 13, "output": output,
                            "already": False,
                            "probe": _probe(status="missing", installed=False)})

        with self.assertRaises(vibe_setup_opencode.SetupOpenCodeError) as caught:
            self.action(
                "install", {"action": "install", "consent": True},
                install=install,
                probe=lambda *a, **k: _probe(status="missing", installed=False),
            )

        error = caught.exception
        self.assertEqual("install_failed", _error_code(error))
        self.assertGreaterEqual(error.status, 400)
        carried = str(error) + " " + json.dumps(
            vars(error), ensure_ascii=False, default=str)
        self.assertIn("EACCES", carried)
        self.assertIn("/usr/local/lib/node_modules", carried)
        self.assertIn("13", carried)
        self.assertRegex(
            error.message,
            r"(?i)schreibrecht|schreibzugriff|write permission|cannot write",
        )
        self.assertIn("/usr/local", error.message)
        self.assertNotIn("Installation abgeschlossen", error.message)
        self.assertNotIn("OpenCode wurde installiert", error.message)

        generic = Recorder({"harness": "opencode", "code": 1,
                            "output": "npm error ENOTFOUND registry.npmjs.org",
                            "already": False,
                            "probe": _probe(status="missing", installed=False)})
        with self.assertRaises(vibe_setup_opencode.SetupOpenCodeError) as caught:
            self.action(
                "install", {"action": "install", "consent": True},
                install=generic,
                probe=lambda *a, **k: _probe(status="missing", installed=False),
            )
        generic_error = caught.exception
        self.assertEqual("install_failed", _error_code(generic_error))
        generic_carried = str(generic_error) + " " + json.dumps(
            vars(generic_error), ensure_ascii=False, default=str)
        self.assertIn("ENOTFOUND", generic_carried)

    def test_install_failure_in_single_line_output_names_the_target_path(self):
        """Vorbedingung: Installer scheitert mit EACCES in einzeiliger Ausgabe.

        Die Ausgabe enthält keine Zeilenumbrüche (so, wie sie
        ``vibe_harness._short`` mit zusammengezogenen Leerzeichen
        liefert): ``npm error path`` steht nicht am Zeilenanfang, und das
        Ziel ist nicht ``/usr/local``, sodass auch kein Rückfallpfad
        greifen kann. Erwartung: die verständliche Ursache nennt genau
        dieses Zielverzeichnis und enthält den Exit-Code. Fehlerfall:
        nur „Keine Schreibrechte“ ohne Ziel — etwa, wenn die
        Pfadextraktion einen Zeilenanfang verlangen würde.
        """
        # Kein /usr/local (kein Rückfallpfad) und ein Token unter 32
        # Zeichen, damit die Geheimnis-Bereinigung den Pfad nicht kürzt.
        target = "/opt/other-prefix/dir"
        output = (
            "npm error code EACCES npm error syscall mkdir "
            "npm error path " + target + " npm error errno -13 "
            "npm error EACCES: permission denied, mkdir '" + target + "'"
        )
        self.assertNotIn("\n", output)
        install = Recorder({"harness": "opencode", "code": 13, "output": output,
                            "already": False,
                            "probe": _probe(status="missing", installed=False)})

        with self.assertRaises(vibe_setup_opencode.SetupOpenCodeError) as caught:
            self.action(
                "install", {"action": "install", "consent": True},
                install=install,
                probe=lambda *a, **k: _probe(status="missing", installed=False),
            )

        error = caught.exception
        self.assertEqual("install_failed", _error_code(error))
        self.assertGreaterEqual(error.status, 400)
        self.assertIn(target, error.message)
        self.assertIn("Exit 13", error.message)

    def test_install_with_already_but_nonzero_exit_is_a_failure(self):
        """Vorbedingung: Installer meldet ``already`` und Exit 13 zugleich.

        Aktion: ``install`` und ``install_local`` mit Zustimmung.
        Erwartung: der Exit-Code wird vor ``already`` geprüft; ein
        Ergebnis mit Exit != 0 ist ``install_failed`` und nie die
        Erfolgsmeldung „bereits installiert“, auch wenn ``already``
        gesetzt ist. Ein echtes „bereits installiert“ (Exit 0) bleibt
        dagegen erfolgreich. Fehlerfall: ``already`` schlägt den
        Fehlschlag und meldet Erfolg trotz Exit 13.
        """
        cases = (
            ("install", "install"),
            ("install_local", "install_local"),
        )
        for action_name, dep_name in cases:
            with self.subTest(action=action_name):
                installer = Recorder({
                    "harness": "opencode", "code": 13,
                    "output": "npm error EACCES: permission denied, "
                              "mkdir '/usr/local/lib/node_modules/@opencode/cli'",
                    "already": True, "probe": _probe(),
                })
                with self.assertRaises(
                        vibe_setup_opencode.SetupOpenCodeError) as caught:
                    self.action(
                        action_name,
                        {"action": action_name, "consent": True},
                        **{dep_name: installer},
                    )
                error = caught.exception
                self.assertEqual("install_failed", _error_code(error))
                self.assertGreaterEqual(error.status, 400)
                self.assertNotIn("bereits installiert", error.message)
                self.assertIn("13", error.message + " " + str(vars(error)))

        already = Recorder({"harness": "opencode", "code": 0, "output": "",
                            "already": True, "probe": _probe()})
        result = self.action(
            "install", {"action": "install", "consent": True}, install=already
        )
        self.assertTrue(result["ok"])
        self.assertEqual("OpenCode ist bereits installiert.", result["message"])

    def test_failed_install_with_empty_output_still_carries_a_message(self):
        """Vorbedingung: Installer scheitert mit Exit 13 und leerer Ausgabe.

        Aktion: ``install`` mit Zustimmung für leere und nur aus
        Leerzeichen bestehende Ausgabe. Erwartung: die Fehlantwort ist
        ``install_failed`` und trägt in ``output`` eine nicht leere
        Originalmeldung mit dem Exit-Code; die leere Installerausgabe
        darf die Originalmeldung nicht leer machen. Fehlerfall: eine
        leere „Original message“ trotz Fehlschlag.
        """
        for output in ("", "   \n\t  "):
            with self.subTest(output=repr(output)):
                install = Recorder({"harness": "opencode", "code": 13,
                                    "output": output, "already": False,
                                    "probe": _probe(status="missing",
                                                    installed=False)})
                with self.assertRaises(
                        vibe_setup_opencode.SetupOpenCodeError) as caught:
                    self.action(
                        "install", {"action": "install", "consent": True},
                        install=install,
                        probe=lambda *a, **k: _probe(status="missing",
                                                     installed=False),
                    )
                error = caught.exception
                self.assertEqual("install_failed", _error_code(error))
                self.assertTrue(
                    str(getattr(error, "output", "")).strip(),
                    "Die Originalmeldung ist leer: " + repr(vars(error)))
                self.assertIn("13", error.output)

    def test_install_local_conveys_the_user_prefix_and_succeeds(self):
        """Vorbedingung: globale Installation scheitert, lokale wird gewählt.

        Aktion: ``install_local`` mit Zustimmung bei gepatchtem ``HOME``.
        Erwartung: die lokale Variante ist als eigene Aktion erreichbar
        („install_local“), übermittelt exakt das expandierte
        Nutzerverzeichnis (``$HOME/.local``) an den Harness-Installer
        und antwortet bei Exit 0 als Erfolg wie ``install``.
        Fehlerfall: ein unexpandiertes ``~/.local``, ein beliebiges
        ``.local``-Verzeichnis oder gar kein Präfix.
        """
        result_body = {"harness": "opencode", "code": 0,
                       "output": "added 1 package", "already": False,
                       "probe": _probe()}
        harness_install = Recorder(result_body)
        expected_prefix = str(self.root / "home" / ".local")

        with mock.patch.dict(os.environ, {"HOME": str(self.root / "home")}), \
                mock.patch.object(vibe_harness, "install", harness_install):
            result = self.action(
                "install_local", {"action": "install_local", "consent": True}
            )

        self.assertTrue(result["ok"])
        self.assertEqual("install_local", result["action"])
        self.assertEqual(1, len(harness_install.calls),
                         "Der Harness-Installer wurde nicht genau einmal "
                         "gerufen: " + repr(harness_install.calls))
        args, kwargs = harness_install.calls[0]
        self.assertEqual("opencode", args[0] if args else kwargs.get("name"))
        self.assertNotIn("shell", kwargs)
        conveyed_prefix = kwargs.get("npm_prefix")
        if conveyed_prefix is None:
            local_values = [value for value in harness_install.strings()
                            if value.endswith(".local")]
            conveyed_prefix = local_values[0] if local_values else None
        self.assertEqual(expected_prefix, conveyed_prefix)
        if "state" in result:
            self.assertEqual("D", result["state"]["state"])
            self.assertTrue(result["state"]["opencode"]["installed"])
        else:
            self.assertTrue(result.get("refresh"))

    def test_install_local_without_consent_does_not_run_the_installer(self):
        """Vorbedingung: ``install_local`` ohne ``consent``."""
        install = Recorder({"harness": "opencode", "code": 0, "output": "",
                            "already": False, "probe": _probe()})
        install_local = Recorder({"harness": "opencode", "code": 0, "output": "",
                                  "already": False, "probe": _probe()})

        code = self.error_code(
            "install_local", {"action": "install_local"},
            install=install, install_local=install_local,
        )

        self.assertEqual("consent_required", code)
        self.assertEqual([], install.calls)
        self.assertEqual([], install_local.calls)

    def test_install_actions_pass_no_version_to_the_installer(self):
        """Vorbedingung: ``install``/``install_local`` mit Zustimmung und
        einer ``version`` im Body (gepinnte, beliebige und fehlerhafte
        Angaben); Installer sind Recorder-Attrappen.

        Erwartung: beide Aktionen antworten als Erfolg, rufen ihren
        Installer genau einmal und ohne jede Versionsangabe auf (kein
        ``version``-Keyword, der Body-Wert erreicht den Installer nicht,
        keine ``@opencode/cli@<Version>``-Spezifikation) — die Installation
        nimmt immer die neueste Version; ein ungültiger Body-Wert ist
        kein Fehler mehr. Fehlerfall: die Version wird weitergereicht,
        gepinnt oder als ``invalid_version`` abgelehnt.
        """
        cases = (
            ("install", "install"),
            ("install_local", "install_local"),
        )
        for version in ("2.6.0", "latest", "2.6.0; rm -rf /"):
            for action_name, dep_name in cases:
                with self.subTest(version=version, action=action_name):
                    installer = Recorder({
                        "harness": "opencode", "code": 0,
                        "output": "added 1 package", "already": False,
                        "probe": _probe(),
                    })

                    result = self.action(
                        action_name,
                        {"action": action_name, "consent": True,
                         "version": version},
                        **{dep_name: installer},
                    )

                    self.assertTrue(result["ok"], result)
                    self.assertEqual(action_name, result["action"])
                    self.assertEqual(
                        1, len(installer.calls),
                        "Der Installer wurde nicht genau einmal gerufen: "
                        + repr(installer.calls))
                    _args, kwargs = installer.calls[0]
                    self.assertNotIn(
                        "version", kwargs,
                        "Der Installer erhielt eine Version: "
                        + repr(installer.calls))
                    self.assertNotIn(
                        version, installer.strings(),
                        "Der Body-Wert erreichte den Installer: "
                        + repr(installer.calls))
                    self.assertFalse(
                        any(token.startswith("@opencode/cli@")
                            for token in installer.strings()),
                        "Gepinnte Spezifikation an den Installer: "
                        + repr(installer.calls))

    def test_install_without_consent_does_not_run_the_installer_even_with_a_version(self):
        """Vorbedingung: Installationsaktionen ohne Zustimmung
        (``consent`` fehlt) und ``version`` im Body.

        Erwartung: Fehler 400 mit Code ``consent_required`` und kein
        Installer läuft. Fehlerfall: die Installation startet ohne
        Zustimmung.
        """
        cases = (
            ("install", "install"),
            ("install_local", "install_local"),
        )
        for action_name, dep_name in cases:
            with self.subTest(action=action_name):
                installer = Recorder({
                    "harness": "opencode", "code": 0, "output": "",
                    "already": False, "probe": _probe(),
                })

                with self.assertRaises(
                        vibe_setup_opencode.SetupOpenCodeError) as caught:
                    self.action(
                        action_name,
                        {"action": action_name, "version": "2.6.0"},
                        **{dep_name: installer},
                    )

                error = caught.exception
                self.assertEqual(400, error.status, vars(error))
                self.assertEqual("consent_required", _error_code(error))
                self.assertEqual([], installer.calls,
                                 "Der Installer lief ohne Zustimmung")

    def test_install_with_user_prefix_prepends_local_bin_to_path(self):
        """Vorbedingung: frische nutzerlokale Installation mit Zustimmung.

        Erwartung: Danach steht ``<prefix>/bin`` als erster Eintrag im
        ``PATH`` der Dashboard-Server-Prozesses (``os.environ``), damit
        später gestartete Kinderprozesse ``opencode`` als nackten Befehls-
        namen finden. Fehlerfall: Doctor meldet OK, Agentenläufe scheitern
        mit Command-not-found, weil nur ``~/.local/bin`` das Binary kennt.
        """
        prefix = self.root / "home" / ".local"
        install = Recorder({"harness": "opencode", "code": 0,
                            "output": "added 1 package", "already": False,
                            "probe": _probe()})

        with mock.patch.dict(os.environ, {"PATH": "/usr/bin:/bin"}):
            result = self.action(
                "install", {"action": "install", "consent": True},
                install=install,
                npm_prefix=lambda *a, **k: str(prefix),
            )

            self.assertTrue(result["ok"])
            self.assertEqual(
                str(prefix / "bin"),
                os.environ["PATH"].split(os.pathsep)[0],
            )

    def test_install_with_user_prefix_twice_keeps_single_path_entry(self):
        """Vorbedingung: Zwei frische nutzerlokale Installationen, gleicher Prefix.

        Erwartung: ``<prefix>/bin`` steht genau einmal als erster
        PATH-Eintrag (idempotentes Voranstellen, kein Duplikat).
        """
        prefix = self.root / "home" / ".local"

        def fresh_install():
            return Recorder({"harness": "opencode", "code": 0,
                             "output": "added 1 package", "already": False,
                             "probe": _probe()})

        with mock.patch.dict(os.environ, {"PATH": "/usr/bin:/bin"}):
            for _round in (1, 2):
                result = self.action(
                    "install", {"action": "install", "consent": True},
                    install=fresh_install(),
                    npm_prefix=lambda *a, **k: str(prefix),
                )
                self.assertTrue(result["ok"])

            entries = os.environ["PATH"].split(os.pathsep)
            self.assertEqual(str(prefix / "bin"), entries[0])
            self.assertEqual(1, entries.count(str(prefix / "bin")))

    def test_install_without_fresh_user_local_install_leaves_path_unchanged(self):
        """Vorbedingung: bereits installiert, Installation fehlgeschlagen,
        kein Prefix erkannt oder keine ``npm_prefix``-Abhängigkeit.

        Erwartung: Der ``PATH`` des Server-Prozesses bleibt in allen Fällen
        unverändert; nur eine erfolgreiche frische Installation mit
        nutzerlokalem Prefix darf ``<prefix>/bin`` voranstellen.

        Seit B4 bestimmt der Exit-Code den Status: Eine fehlgeschlagene
        Installation (Exit != 0) ist nie ein Erfolg, sondern
        ``install_failed`` — das Sub-Szenario „installation fehlgeschlagen“
        erwartet daher den Fehler statt ``ok``. Die PATH-Guard-Absicht
        bleibt bestehen: Auch im Fehlschlag darf kein ``<prefix>/bin``
        vorangestellt werden, der PATH bleibt unverändert.
        """
        prefix = str(self.root / "home" / ".local")
        scenarios = (
            ("bereits installiert",
             {"harness": "opencode", "code": 0, "output": "", "already": True,
              "probe": _probe()},
             lambda *a, **k: prefix),
            ("installation fehlgeschlagen",
             {"harness": "opencode", "code": 1, "output": "boom",
              "already": False, "probe": _probe(status="missing", installed=False)},
             lambda *a, **k: prefix),
            ("kein nutzerlokaler Prefix erkannt",
             {"harness": "opencode", "code": 0, "output": "added 1 package",
              "already": False, "probe": _probe()},
             lambda *a, **k: None),
        )
        for label, installed, npm_prefix in scenarios:
            with self.subTest(label=label):
                install = Recorder(installed)
                with mock.patch.dict(os.environ, {"PATH": "/usr/bin:/bin"}):
                    if installed.get("code") == 0:
                        result = self.action(
                            "install", {"action": "install", "consent": True},
                            install=install, npm_prefix=npm_prefix,
                        )

                        self.assertTrue(result["ok"])
                    else:
                        # Exit != 0 ist seit B4 nie ein Erfolg: Die
                        # Aktion meldet ``install_failed`` statt ``ok``.
                        with self.assertRaises(
                                vibe_setup_opencode.SetupOpenCodeError) as caught:
                            self.action(
                                "install", {"action": "install", "consent": True},
                                install=install, npm_prefix=npm_prefix,
                            )
                        error = caught.exception
                        self.assertEqual("install_failed", _error_code(error))
                        self.assertGreaterEqual(error.status, 400)
                        self.assertNotIn("wurde installiert", error.message)

                    self.assertEqual("/usr/bin:/bin", os.environ["PATH"])

        with self.subTest(label="fehlende npm_prefix-Abhängigkeit"):
            install = Recorder({"harness": "opencode", "code": 0,
                                "output": "added 1 package", "already": False,
                                "probe": _probe()})
            deps = _deps(install=install, npm_prefix=None)
            self.assertNotIn("npm_prefix", deps)
            with mock.patch.dict(os.environ, {"PATH": "/usr/bin:/bin"}), \
                    mock.patch.object(
                        vibe_setup_opencode.vibe_harness, "user_npm_prefix",
                        return_value=None,
                    ):
                result = vibe_setup_opencode._action_install(
                    self.paths, deps, {"action": "install", "consent": True}
                )

                self.assertTrue(result["ok"])
                self.assertEqual("/usr/bin:/bin", os.environ["PATH"])

    def test_default_install_passes_the_detected_user_prefix(self):
        """Vorbedingung: keine injizierte Installation, Prefix wird erkannt.

        Erwartung: Die Standard-Abhängigkeiten lesen den Prefix über
        ``user_npm_prefix`` und übergeben ihn als ``npm_prefix=`` an die
        Standard-Installation. Fehlerfall: Der Assistent installiert global
        und scheitert ohne Schreibrechte.
        """
        prefix = str(self.root / "home" / ".local")
        installed = {
            "harness": "opencode", "code": 0, "output": "added 1 package",
            "already": False, "probe": _probe(),
        }

        # Die frische Installation trägt <prefix>/bin an den Server-PATH an;
        # patch.dict stellt den echten PATH danach wieder her, damit kein
        # Temp-Prefix in spätere Tests desselben Prozesses leckt.
        with mock.patch.object(
            vibe_setup_opencode.vibe_harness, "user_npm_prefix",
            return_value=prefix,
        ) as detected, mock.patch.object(
            vibe_setup_opencode.vibe_harness, "install", return_value=installed,
        ) as install, mock.patch.dict(os.environ, {"PATH": "/usr/bin:/bin"}):
            result = self.action(
                "install",
                {"action": "install", "consent": True},
                install=None,
                npm_prefix=None,
            )

        self.assertTrue(result["ok"])
        self.assertTrue(detected.call_args_list)
        self.assertEqual(install.call_count, 1)
        args, kwargs = install.call_args
        passed_prefix = kwargs.get("npm_prefix")
        if passed_prefix is None and len(args) > 1:
            passed_prefix = args[-1] if args[-1] == prefix else None
        self.assertEqual(passed_prefix, prefix)
        self.assertNotIn("shell", kwargs)

    def test_test_request_requires_consent_and_does_not_call_a_model(self):
        """Vorbedingung: Aktion ``test_request`` ohne Zustimmung."""
        run = Recorder((0, "OK"))

        code = self.error_code(
            "test_request",
            {"action": "test_request"},
            run_command=run,
            **self.model_deps(SelectedModel(FREE_MODEL, "coder")),
        )

        self.assertEqual("consent_required", code)
        self.assertEqual([], run.calls)

    def test_test_request_without_a_selected_model_is_rejected(self):
        """Vorbedingung: Zustimmung ja, aber kein Modell gewählt."""
        code = self.error_code(
            "test_request",
            {"action": "test_request", "consent": True},
            **self.model_deps(None),
        )

        self.assertEqual("model_missing", code)

    def test_test_request_uses_the_documented_command_and_timeout(self):
        """Vorbedingung: Zustimmung und ein freies Modell gewählt.

        Aktion: Testanfrage mit Attrappen-Runner. Erwartung: exakt der
        Dokumentierte Befehl als Argumentliste, Timeout 60 und die
        Klassifikation ``ok``. Fehlerfall: Shell, anderes Modell oder ein
        echter Modellaufruf.
        """
        run = Recorder((0, "OK\n"))

        result = self.action(
            "test_request", {"action": "test_request", "consent": True},
            run_command=run,
            **self.model_deps(SelectedModel(FREE_MODEL, "coder")),
        )

        self.assertEqual(1, len(run.calls))
        argv = list(run.calls[0][0][0])
        self.assertEqual(
            ["opencode", "run", "--standalone", "--auto", "--model", FREE_MODEL,
             "Reply with OK."],
            argv,
        )
        timeout = (
            run.calls[0][1].get("timeout")
            if run.calls[0][1]
            else (run.calls[0][0][1] if len(run.calls[0][0]) > 1 else None)
        )
        self.assertEqual(60, timeout)
        self.assertEqual("ok", result["result"])

    def test_test_request_without_connected_provider_is_not_connected(self):
        """GH-419: Gewähltes Modell ohne verbundenen Anbieter → 400.

        Vorbedingung je Fall: Zustimmung ja, Modell gewählt, aber der
        Anbieter des Modells steht nicht in ``opencode auth list``.
        Erwartung: stabiler Code ``not_connected`` mit HTTP 400 und kein
        Modellaufruf. Fehlerfall: der Zustimmungsdialog/die Anfrage läuft
        ohne nutzbares Modell (gemeldeter Defekt).
        """
        scenarios = (
            ("foreign model, only opencode logged in",
             self.model_deps(SelectedModel(FOREIGN_MODEL, "coder")), {}),
            ("paid model, vault key selected but opencode reports nothing",
             self.model_deps(SelectedModel(PAID_MODEL, "coder")), {
                 "auth_list": lambda *a, **k: AuthResult([]),
                 "vault_entries": lambda *a, **k: [{
                     "id": "key-1", "name": "opencode", "provider": "opencode",
                     "masked": "sk-***"}],
                 "vault_selected": lambda *a, **k: {
                     "name": "opencode", "provider": "opencode"},
             }),
        )
        for label, deps, extra in scenarios:
            with self.subTest(label=label):
                run = Recorder((0, "OK"))
                overrides = dict(deps)
                overrides.update(extra)
                with self.assertRaises(
                        vibe_setup_opencode.SetupOpenCodeError) as caught:
                    self.action(
                        "test_request",
                        {"action": "test_request", "consent": True},
                        run_command=run, **overrides,
                    )
                self.assertEqual(400, caught.exception.status)
                self.assertEqual("not_connected", _error_code(caught.exception))
                self.assertEqual([], run.calls)

    def test_test_request_guard_precedence_consent_then_model_then_connection(self):
        """Reihenfolge der Guards bleibt: Zustimmung, Modellwahl, Verbindung."""
        # Ohne Zustimmung schlägt alles andere fehl (auch fehlende Verbindung).
        run = Recorder((0, "OK"))
        vault_only = {
            "auth_list": lambda *a, **k: AuthResult([]),
            "vault_entries": lambda *a, **k: [{
                "id": "key-1", "name": "opencode", "provider": "opencode",
                "masked": "sk-***"}],
            "vault_selected": lambda *a, **k: {
                "name": "opencode", "provider": "opencode"},
        }
        code = self.error_code(
            "test_request", {"action": "test_request"},
            run_command=run,
            **{**self.model_deps(SelectedModel(FREE_MODEL, "coder")), **vault_only},
        )
        self.assertEqual("consent_required", code)
        self.assertEqual([], run.calls)

        # Mit Zustimmung, aber ohne Modellwahl: model_missing vor not_connected.
        code = self.error_code(
            "test_request", {"action": "test_request", "consent": True},
            run_command=Recorder((0, "OK")),
            **{**self.model_deps(None), **vault_only},
        )
        self.assertEqual("model_missing", code)

    def test_test_request_with_matching_failed_key_check_is_not_connected(self):
        """GH-419 Runde 5: Das GH-373-Gate gilt auch für ``test_request``.

        Vorbedingung: Zustimmung und Modellwahl ja, der Anbieter des
        Modells wird von ``opencode auth list`` gemeldet, aber der zum
        gewählten Tresoreintrag passende Prüfdatensatz ist nicht ``ok``
        (``rejected``/``pending``/``unchecked``). Erwartung exakt wie in
        ``_access_view`` (``src/vibe/vibe_setup_opencode.py``: ``source``
        ``vault`` plus Datensatz für denselben ``name`` und ``provider``
        mit ``result != "ok"`` verwirft den Tresor-Anbieter): HTTP 400 mit
        Code ``not_connected`` und kein (möglicherweise bezahlter)
        Modellaufruf, obwohl die Anmeldeliste den Anbieter meldet.
        Die Guard-Reihenfolge bleibt Zustimmung → Modellwahl → Verbindung.
        """
        self.select_real_entry()
        entry = {"id": "key-1", "name": "opencode", "provider": "opencode",
                 "masked": "sk-***"}

        def gated_overrides(selected, record):
            overrides = dict(self.model_deps(selected))
            overrides.update({
                "vault_entries": lambda *a, **k: [dict(entry)],
                "vault_selected": lambda *a, **k: dict(entry),
            })
            for dep_name in KEY_CHECK_DEPS:
                overrides[dep_name] = lambda *a, _r=record, **k: dict(_r)
            return overrides

        for result_value in ("rejected", "pending", "unchecked"):
            with self.subTest(result=result_value):
                reason = "auth_error" if result_value == "rejected" else ""
                record = _check_record(result_value, reason=reason)
                _write_check_file(self.paths, record)
                run = Recorder((0, "OK"))
                with self.assertRaises(
                        vibe_setup_opencode.SetupOpenCodeError) as caught:
                    self.action(
                        "test_request",
                        {"action": "test_request", "consent": True},
                        run_command=run,
                        **gated_overrides(
                            SelectedModel(FREE_MODEL, "coder"), record),
                    )
                self.assertEqual(400, caught.exception.status)
                self.assertEqual("not_connected", _error_code(caught.exception))
                self.assertEqual([], run.calls)

        # Guard-Reihenfolge mit verwarfenen Anbieter unverändert:
        # ohne Zustimmung zuerst consent_required, ohne Modellwahl zuerst
        # model_missing – erst dann entscheidet die Verbindung.
        record = _check_record("rejected", reason="auth_error")
        _write_check_file(self.paths, record)
        code = self.error_code(
            "test_request", {"action": "test_request"},
            run_command=Recorder((0, "OK")),
            **gated_overrides(SelectedModel(FREE_MODEL, "coder"), record),
        )
        self.assertEqual("consent_required", code)
        code = self.error_code(
            "test_request", {"action": "test_request", "consent": True},
            run_command=Recorder((0, "OK")),
            **gated_overrides(None, record),
        )
        self.assertEqual("model_missing", code)

    def test_test_request_ignores_ok_absent_or_non_matching_key_check(self):
        """Spiegelung des ``_access_view``-Gates ohne Verschärfung.

        Erwartung je Fall: Die Testanfrage läuft mit dem gewählten Modell –
        passender ``ok``-Datensatz, gar kein Datensatz, ``rejected`` für
        einen anderen Eintrag (abweichender Name oder Anbieter), und
        ``rejected`` für den Tresor-Anbieter, wenn das Modell zu einem
        anderen verbundenen Anbieter gehört (das Gate verwirft in
        ``_access_view`` nur den Tresor-Anbieter). Fehlerfall: Das Gate
        wäre strenger als die Zugriffssicht und blockierte eine Anfrage,
        die der Assistent als verbunden darstellt.
        """
        self.select_real_entry()
        entry = {"id": "key-1", "name": "opencode", "provider": "opencode",
                 "masked": "sk-***"}
        scenarios = (
            ("matching ok record",
             _check_record("ok"),
             SelectedModel(FREE_MODEL, "coder"), ["opencode"], FREE_MODEL),
            ("no record",
             None,
             SelectedModel(FREE_MODEL, "coder"), ["opencode"], FREE_MODEL),
            ("rejected record of another key name",
             _check_record("rejected", name="other", reason="auth_error"),
             SelectedModel(FREE_MODEL, "coder"), ["opencode"], FREE_MODEL),
            ("rejected record of another provider",
             _check_record("rejected", provider="anthropic",
                           reason="auth_error"),
             SelectedModel(FREE_MODEL, "coder"), ["opencode"], FREE_MODEL),
            ("rejected vault key, model of another connected provider",
             _check_record("rejected", reason="auth_error"),
             SelectedModel(FOREIGN_MODEL, "coder"),
             ["opencode", "openai"], FOREIGN_MODEL),
        )
        for label, record, selected, auth, expected_model in scenarios:
            with self.subTest(label=label):
                target = Path(self.paths.state) / KEY_CHECK_FILE
                if record is None:
                    target.unlink(missing_ok=True)
                else:
                    _write_check_file(self.paths, record)
                run = Recorder((0, "OK"))
                overrides = dict(self.model_deps(selected))
                overrides.update({
                    "auth_list": lambda *a, _auth=auth, **k: AuthResult(list(_auth)),
                    "vault_entries": lambda *a, **k: [dict(entry)],
                    "vault_selected": lambda *a, **k: dict(entry),
                })
                for dep_name in KEY_CHECK_DEPS:
                    overrides[dep_name] = (
                        lambda *a, _r=record, **k: dict(_r) if _r else None
                    )
                result = self.action(
                    "test_request",
                    {"action": "test_request", "consent": True},
                    run_command=run, **overrides,
                )
                self.assertEqual("ok", result["result"], label)
                self.assertEqual(1, len(run.calls), label)
                argv = list(run.calls[0][0][0])
                self.assertEqual(
                    expected_model, argv[argv.index("--model") + 1], label)

    def test_invalid_provider_is_rejected_without_echoing_the_secret(self):
        """Vorbedingung: Anbieter kommt in keiner Liste vor."""
        code = self.error_code(
            "add_key",
            {"action": "add_key", "provider": "unknown-provider-xyz", "secret": SECRET},
        )

        self.assertEqual("invalid_provider", code)

    def test_invalid_secret_is_rejected_without_echoing_it(self):
        """Vorbedingung: leerer Schlüssel bei bekanntem Anbieter."""
        code = self.error_code(
            "add_key",
            {"action": "add_key", "provider": "opencode", "secret": ""},
        )
        self.assertEqual("invalid_secret", code)

    def test_add_key_without_vault_key_reports_vault_key_missing(self):
        """Vorbedingung: kein Tresorschlüssel verfügbar."""
        def no_key(*args, **kwargs):
            raise ValueError("VIBE_KEYS_VAULT_KEY nicht gesetzt")

        code = self.error_code(
            "add_key",
            {"action": "add_key", "provider": "opencode", "secret": SECRET},
            vault_key=no_key,
        )

        self.assertEqual("vault_key_missing", code)

    def test_add_key_selects_the_new_entry_and_never_returns_the_secret(self):
        """Vorbedingung: gültiger Anbieter, Tresorschlüssel und Geheimnis.

        Aktion: ``add_key`` gegen den echten, isolierten Tresor; danach der
        GET-Zustand. Erwartung: der neue Eintrag ist ausgewählt, die Antwort
        ist schlank (``refresh``, kein ``state``) und enthält nur den Namen,
        niemals das Geheimnis. Fehlerfall: Schlüssel in Antwort/Status oder
        ein vollständiger GET-Zustand in der Schreibantwort.
        """
        result = self.action(
            "add_key",
            {"action": "add_key", "provider": "opencode", "secret": SECRET},
            vault_key=None, vault_entries=None, vault_selected=None,
        )

        self.assertTrue(result["ok"])
        selected = vibe_keys.selected_entry(self.paths.state)
        self.assertIsNotNone(selected)
        self.assertEqual("opencode", selected["name"])
        fresh = self.state(vault_key=None, vault_entries=None, vault_selected=None)
        self.assertEqual("opencode", fresh["vault"]["selected"]["name"])
        self.assertNotIn("state", result)
        self.assertNotIn(SECRET, json.dumps(result, ensure_ascii=False))

    def test_create_vault_key_bootstraps_a_local_key_and_unblocks_add_key(self):
        """Vorbedingung: kein Tresorschlüssel und kein OS-Schlüsselbund.

        Aktion: ``create_vault_key``, danach ``add_key``. Erwartung: Vibe legt
        einmalig einen lokalen Tresorschlüssel an; der Schlüssel lässt sich
        speichern und erscheint nie in der Antwort. Fehlerfall: weiterhin
        deaktivierter Erststart oder ein Geheimnis in der Antwort.
        """
        with mock.patch.dict(os.environ, {"VIBE_KEYS_VAULT_KEY": ""}), \
                mock.patch.object(vibe_keys.shutil, "which", return_value=None):
            result = self.action(
                "create_vault_key", {"action": "create_vault_key"}, vault_key=None
            )

            self.assertTrue(result["ok"])
            self.assertTrue((Path(self.paths.state) / vibe_keys.FILE_KEY_NAME).exists())
            self.assertTrue(
                self.state(vault_key=None)["vault"]["available"],
                "Der angelegte Tresorschlüssel erscheint nicht im GET-Zustand",
            )

            added = self.action(
                "add_key",
                {"action": "add_key", "provider": "opencode", "secret": SECRET},
                vault_key=None, vault_entries=None, vault_selected=None,
            )

        self.assertTrue(added["ok"])
        self.assertEqual("opencode", vibe_keys.selected_entry(self.paths.state)["name"])
        self.assertNotIn(SECRET, json.dumps(added, ensure_ascii=False))

    def test_create_vault_key_does_not_require_cryptography(self):
        """Vault key creation uses vibe_keys' own AES-GCM; cryptography is
        only needed for encrypting new GitHub tokens."""
        with mock.patch("vibe.vibe_github.AESGCM", None), \
                mock.patch.dict(os.environ, {"VIBE_KEYS_VAULT_KEY": ""}), \
                mock.patch.object(vibe_keys.shutil, "which", return_value=None):
            result = self.action(
                "create_vault_key", {"action": "create_vault_key"}, vault_key=None
            )

            self.assertTrue(result["ok"])
            self.assertTrue((Path(self.paths.state) / vibe_keys.FILE_KEY_NAME).exists())
            state = self.state(vault_key=None)
            self.assertTrue(state["vault"]["available"], state["vault"])

            added = self.action(
                "add_key",
                {"action": "add_key", "provider": "opencode", "secret": SECRET},
                vault_key=None, vault_entries=None, vault_selected=None,
            )

        self.assertTrue(added["ok"])
        self.assertEqual("opencode", vibe_keys.selected_entry(self.paths.state)["name"])
        self.assertNotIn(SECRET, json.dumps(added, ensure_ascii=False))

    def test_create_vault_key_reports_vault_key_error_when_entries_exist(self):
        """Vorhandene Einträge dürfen nicht durch einen neuen Schlüssel unlesbar werden.

        Aktion: ``create_vault_key`` ohne Umgebungs- und Keyring-Schlüssel bei
        vorhandenem Tresoreintrag. Erwartung: die Aktion meldet den Code
        ``vault_key_error`` statt einen Schlüssel anzulegen. Fehlerfall: ein
        stiller neuer Schlüssel oder ein unbearbeiteter Fehler.
        """
        env_key = base64.b64encode(b"k" * 32).decode("ascii")
        with mock.patch.dict(os.environ, {"VIBE_KEYS_VAULT_KEY": env_key}):
            vibe_keys.add_entry(self.paths.state, "opencode", "opencode", SECRET)

        with mock.patch.dict(os.environ, {"VIBE_KEYS_VAULT_KEY": ""}), \
                mock.patch.object(vibe_keys.shutil, "which", return_value=None):
            with self.assertRaises(Exception) as caught:
                self.action("create_vault_key", {"action": "create_vault_key"})

        error = caught.exception
        self.assertEqual("vault_key_error", _error_code(error))
        self.assertIn("VIBE_KEYS_VAULT_KEY", str(error))
        self.assertFalse((Path(self.paths.state) / vibe_keys.FILE_KEY_NAME).exists())

    def test_create_vault_key_reports_existing_for_a_valid_env_key(self):
        """Ein bereits konfigurierter Schlüssel bleibt erhalten und wird gemeldet.

        Die Oberfläche unterscheidet anhand ``source`` zwischen „angelegt“ und
        „bereits verfügbar“; dieser Vertrag kommt aus der Aktion.
        """
        result = self.action("create_vault_key", {"action": "create_vault_key"})

        self.assertTrue(result["ok"])
        self.assertEqual("existing", result["source"])
        self.assertEqual("Tresorschlüssel ist bereits verfügbar.", result["message"])
        self.assertFalse((Path(self.paths.state) / vibe_keys.FILE_KEY_NAME).exists())

    def test_select_key_rejects_an_unknown_name(self):
        """Vorbedingung: Tresor enthält einen Eintrag, angefragt wird ein anderer."""
        vibe_keys.add_entry(self.paths.state, "opencode", "opencode", SECRET)
        code = self.error_code(
            "select_key", {"action": "select_key", "name": "gibtsnicht"},
            vault_key=None, vault_entries=None, vault_selected=None,
        )

        self.assertEqual("unknown_key", code)

    def test_select_model_writes_coder_tester_and_reviewer(self):
        """Vorbedingung: Anbieter verbunden mit wählbarem freiem Modell.

        Aktion: ``select_model``. Erwartung: coder, tester und reviewer
        erhalten das Modell über ``apply_model``; kein anderes Modell wird
        geschrieben. Der zentrale Vibe-Agent wird über seine Rolle
        mitgeschrieben, sobald einer existiert (siehe die echten
        Dateifälle in ``DefaultApplyModelTest``).
        """
        write = Recorder(lambda model, names: list(names))

        result = self.action(
            "select_model", {"action": "select_model", "model": FREE_MODEL},
            apply_model=write, **self.model_deps(None),
        )

        self.assertTrue(result["ok"])
        applied = set(write.strings()) & {"coder", "tester", "reviewer", "vibe"}
        self.assertEqual({"coder", "tester", "reviewer"}, applied)
        self.assertTrue(
            {"coder", "tester", "reviewer"} <= set(result.get("updated") or []),
            "Die Antwort meldet nicht alle Standardagenten: "
            + repr(result.get("updated")),
        )
        self.assertTrue(all(
            FREE_MODEL in str(call) for call in write.calls
        ), "Es wurde ein anderes Modell geschrieben: " + repr(write.calls))
        self.assertTrue(result.get("updated"))

    def test_select_model_never_auto_upgrades_a_free_model_to_paid(self):
        """Vorbedingung: ein freies Modell ist gesetzt, ein bezahltes steht bereit.

        Aktion: Zustand berechnen und das freie Modell erneut wählen.
        Erwartung: ohne Benutzerwahl wird nichts geschrieben; die Wahl
        schreibt ausschließlich das gewählte freie Modell. Fehlerfall:
        automatischer Wechsel auf ein bezahltes Modell.
        """
        write = Recorder([])
        deps = self.model_deps(SelectedModel(FREE_MODEL, "coder"))

        self.state(apply_model=write, **deps)
        self.assertEqual([], write.calls, "Der Zustand darf nicht schreiben")

        self.action(
            "select_model", {"action": "select_model", "model": FREE_MODEL},
            apply_model=write, **deps,
        )
        for args, kwargs in write.calls:
            text = json.dumps({"args": args, "kwargs": kwargs}, ensure_ascii=False,
                              default=str)
            self.assertNotIn(PAID_MODEL, text)
            self.assertNotIn(FOREIGN_MODEL, text)

    def test_invalid_or_unusable_model_is_rejected_without_writes(self):
        """Vorbedingung: Modell nicht im Katalog oder nicht verbunden."""
        write = Recorder([])
        for model in ("unknown-provider-xyz/model", FOREIGN_MODEL, REMOVED_MODEL):
            with self.subTest(model=model):
                with self.assertRaises(Exception) as caught:
                    self.action(
                        "select_model", {"action": "select_model", "model": model},
                        apply_model=write, **self.model_deps(None),
                    )
                self.assertIn(
                    _error_code(caught.exception),
                    ("invalid_model", "model_not_usable"),
                )
        self.assertEqual([], write.calls)

    def test_auth_check_has_no_model_call_and_returns_the_provider(self):
        """Vorbedingung: Anmeldeliste mit einem Anbieter."""
        run = Recorder((0, "[]"))

        result = self.action(
            "test_auth", {"action": "test_auth"},
            auth_list=lambda *a, **k: AuthResult(["opencode"], output="[]"),
            run_command=run,
        )

        self.assertTrue(result["authenticated"])
        self.assertIn("opencode", list(result["providers"]))
        self.assertEqual([], run.calls)


class WriteActionContractTest(OpencodeFixture):
    """Schreibaktionen antworten ohne den vollständigen GET-Zustand.

    Vor GH-336 baute ``add_key``/``select_model`` den GET-Zustand zweimal: einmal
    für die Validierung und einmal für die Erfolgsantwort. Jeder Aufbau fragt
    die Harness-Probe, ``opencode auth list``, die Live-Modellliste und die
    Installationssicht ab; der Erststart wirkte nach einem Klick sekundenlang
    tot. Die Schreibaktionen liefern jetzt ``refresh: true`` und keinen
    ``state``; die Oberfläche holt den Zustand selbst nach.
    """

    # Diese Abhängigkeiten gehören nur zur Anzeige des GET-Zustands. Eine
    # Schreibaktion darf sie nicht anfassen.
    DISPLAY_ONLY = ("probe", "install", "harness_selection", "selected_model")

    def recorders(self):
        """Attrappen für die teuren Teile des GET-Zustands."""
        return {
            "probe": Recorder(_probe()),
            "install": Recorder({"harness": "opencode", "code": 0,
                                 "output": "", "probe": _probe()}),
            "harness_selection": Recorder({"selected": "opencode", "error": ""}),
            "selected_model": Recorder(None),
            "models_state": Recorder(
                _models_state([FREE_MODEL], {FREE_MODEL: _detail(preis="frei")})
            ),
        }

    def assert_untouched(self, record, names):
        for name in names:
            self.assertEqual(
                [], record[name].calls,
                name + " wurde von der Schreibaktion aufgerufen; die Antwort "
                "darf keinen GET-Zustand bauen",
            )

    def test_add_key_answers_with_a_refresh_flag_and_without_state(self):
        """Vorbedingung: gültiger Anbieter, Tresorschlüssel, aufgezeichnete
        Anzeigeabhängigkeiten.

        Aktion: ``add_key``. Erwartung: die Antwort meldet ``refresh: true``,
        enthält keinen ``state``, behält ``name``/``provider`` und ruft weder
        Probe, Installation, Harness-Auswahl, Modellauswahl noch ``models_state``
        auf. Fehlerfall: der volle GET-Zustand wird weiterhin zweimal gebaut.
        """
        record = self.recorders()

        result = self.action(
            "add_key",
            {"action": "add_key", "provider": "opencode", "secret": SECRET},
            vault_key=None, vault_entries=None, vault_selected=None, **record,
        )

        self.assertTrue(result["ok"])
        self.assertEqual("add_key", result["action"])
        self.assertEqual("opencode", result["name"])
        self.assertEqual("opencode", result["provider"])
        self.assertTrue(result["message"])
        self.assertIs(True, result.get("refresh"),
                      "Die Antwort muss den Nachladeauftrag tragen")
        self.assertNotIn("state", result)
        self.assert_untouched(record, self.DISPLAY_ONLY + ("models_state",))
        self.assertNotIn(SECRET, json.dumps(result, ensure_ascii=False))

    def test_select_key_answers_with_a_refresh_flag_and_without_state(self):
        """Vorbedingung: ein vorhandener Tresoreintrag.

        Aktion: ``select_key``. Erwartung: der Eintrag ist gewählt, die Antwort
        meldet ``refresh: true`` ohne ``state`` und ruft keine Anzeigeabhängigkeit
        auf. Fehlerfall: Schlüsselwahl kostet erneut einen vollen Zustandsaufbau.
        """
        vibe_keys.add_entry(self.paths.state, "opencode", "opencode", SECRET)
        record = self.recorders()

        result = self.action(
            "select_key", {"action": "select_key", "name": "opencode"},
            vault_key=None, vault_entries=None, vault_selected=None, **record,
        )

        self.assertEqual("select_key", result["action"])
        self.assertEqual(
            "opencode", vibe_keys.selected_entry(self.paths.state)["name"]
        )
        self.assertIs(True, result.get("refresh"),
                      "Die Antwort muss den Nachladeauftrag tragen")
        self.assertNotIn("state", result)
        self.assert_untouched(record, self.DISPLAY_ONLY + ("models_state",))

    def test_select_model_answers_with_a_refresh_flag_and_one_model_list(self):
        """Vorbedingung: Anbieter verbunden, ein nutzbares Modell.

        Aktion: ``select_model``. Erwartung: die Antwort meldet ``refresh: true``,
        enthält keinen ``state`` und behält ``updated``; die Modellliste wird
        höchstens einmal für die Nutzbarkeitsprüfung gelesen, Probe,
        Installation, Harness-Auswahl und Modellauswahl bleiben unberührt.
        Fehlerfall: die Schreibaktion baut den GET-Zustand erneut oder liest die
        Live-Modellliste mehrfach.
        """
        record = self.recorders()
        write = Recorder(lambda model, names: list(names))

        result = self.action(
            "select_model", {"action": "select_model", "model": FREE_MODEL},
            auth_list=lambda *a, **k: AuthResult(["opencode"]),
            apply_model=write, **record,
        )

        self.assertTrue(result["ok"])
        self.assertEqual("select_model", result["action"])
        self.assertTrue(
            {"coder", "tester", "reviewer"} <= set(result["updated"]),
            "Die Modellwahl meldet die Standardagenten nicht: "
            + repr(result["updated"]),
        )
        self.assertIn(
            "deviating_agents", result,
            "Die Modellwahl meldet nicht unter ``deviating_agents``, "
            "welche globalen Agenten noch abweichen: "
            + repr(sorted(result)),
        )
        self.assertIsInstance(result["deviating_agents"], list)
        self.assertIs(True, result.get("refresh"),
                      "Die Antwort muss den Nachladeauftrag tragen")
        self.assertNotIn("state", result)
        self.assert_untouched(record, self.DISPLAY_ONLY)
        self.assertLessEqual(
            len(record["models_state"].calls), 1,
            "select_model liest die Modellliste mehrfach",
        )
        self.assertEqual(1, len(write.calls),
                         "apply_model wurde nicht genau einmal gerufen")

    def test_add_key_keeps_the_unique_vault_name(self):
        """Vorbedingung: ein Tresoreintrag „opencode“ existiert bereits.

        Aktion: ``add_key`` für denselben Anbieter. Erwartung: der neue Eintrag
        heißt ``opencode-2`` und ist ausgewählt; die Validierung liest die
        vorhandenen Tresornamen weiterhin, statt einen doppelten Namen
        anzulegen. Fehlerfall: ``key_error`` wegen eines doppelten Namens oder
        ein überschriebener bestehender Schlüssel.
        """
        vibe_keys.add_entry(self.paths.state, "opencode", "opencode", SECRET)

        result = self.action(
            "add_key",
            {"action": "add_key", "provider": "opencode", "secret": SECRET},
            vault_key=None, vault_entries=None, vault_selected=None,
        )

        self.assertEqual("opencode-2", result["name"])
        self.assertEqual(
            ["opencode", "opencode-2"],
            [entry["name"] for entry in vibe_keys.list_entries(self.paths.state)],
        )
        self.assertEqual(
            "opencode-2", vibe_keys.selected_entry(self.paths.state)["name"]
        )

    def test_add_key_still_accepts_auth_list_and_vault_providers(self):
        """Vorbedingung: Anbieter steht nur in der Anmeldung bzw. im Tresor.

        Aktion: ``add_key`` ohne Katalogeintrag. Erwartung: die Validierung
        bleibt unverändert; Anbieter aus ``opencode auth list`` und der
        Tresorauswahl werden weiterhin angenommen und gespeichert, ohne die
        Live-Modellliste zu lesen (die ist nur der Ausweichweg für unbekannte
        Anbieter). Fehlerfall: die schlanke Antwort prüft nur noch den
        Harness-Namen oder liest für bekannte Anbieter die Modellliste.
        """
        def empty_catalog(*a, **k):
            return {"providers": [], "source": "embedded"}
        cases = (
            ("auth_list", "acme-provider",
             {"auth_list": lambda *a, **k: AuthResult(["acme-provider"])}),
            ("vault", "vault-provider",
             {"auth_list": lambda *a, **k: AuthResult([]),
              "vault_selected": lambda *a, **k: {
                  "name": "k1", "provider": "vault-provider"},
              "vault_entries": lambda *a, **k: []}),
        )
        for label, provider, overrides in cases:
            with self.subTest(source=label):
                record = self.recorders()
                deps = {
                    "provider_catalog": empty_catalog,
                    "vault_key": None,
                    "vault_entries": None,
                    "vault_selected": None,
                }
                deps.update(overrides)
                deps.update(record)

                result = self.action(
                    "add_key",
                    {"action": "add_key", "provider": provider,
                     "secret": SECRET},
                    **deps,
                )

                self.assertTrue(result["ok"])
                self.assertEqual(provider, result["name"])
                self.assertEqual(
                    provider, vibe_keys.selected_entry(self.paths.state)["name"]
                )
                self.assertNotIn(SECRET, json.dumps(result, ensure_ascii=False))
                self.assert_untouched(record, ("models_state",))

    def test_add_key_still_accepts_a_provider_only_from_the_live_model_list(self):
        """Vorbedingung: Anbieter steht ausschließlich in der Live-Modellliste.

        Aktion: ``add_key`` mit leerem Katalog, leerer Anmeldeliste und ohne
        Tresorauswahl gegen den isolierten Tresor. Erwartung: der Anbieter
        wird wie vor GH-336 angenommen und gespeichert; die Modellliste ist
        der letzte Ausweichweg der Validierung, ohne den GET-Zustand samt
        Probe erneut zu bauen. Fehlerfall: ``invalid_provider``, weil die
        schlanke Prüfung nur Katalog, Anmeldung und Tresor kennt.
        """
        provider = "model-only-provider"
        model = provider + "/live-test"
        models = Recorder(
            _models_state([model], {model: _detail(anbieter=provider, preis="frei")})
        )
        probe = Recorder(_probe())

        try:
            result = self.action(
                "add_key",
                {"action": "add_key", "provider": provider, "secret": SECRET},
                provider_catalog=lambda *a, **k: {"providers": [], "source": "embedded"},
                auth_list=lambda *a, **k: AuthResult([]),
                models_state=models,
                probe=probe,
                vault_key=None, vault_entries=None, vault_selected=None,
            )
        except Exception as error:  # pylint: disable=broad-exception-caught
            self.fail(
                "add_key lehnte einen nur in der Modellliste bekannten Anbieter "
                "ab: " + str(_error_code(error) or error)
            )

        self.assertTrue(result["ok"])
        self.assertEqual(provider, result["name"])
        self.assertEqual(provider, result["provider"])
        self.assertEqual(
            provider, vibe_keys.selected_entry(self.paths.state)["name"]
        )
        self.assertNotIn(SECRET, json.dumps(result, ensure_ascii=False))
        self.assertTrue(
            models.calls,
            "Die Validierung las die Modellliste im Ausweichfall nicht")
        self.assertEqual(
            [], probe.calls,
            "Die Ausweichprüfung baute den GET-Zustand samt Probe")


class KeyCheckActionTest(OpencodeFixture):
    """Leichte Schlüsselprüfung: Zustimmung, Sync-Reihenfolge, Klassifikation.

    Alle Läufe sind Attrappen: ``run_command`` wird nie echt ausgeführt,
    der Sync ist verrammelt (injizierte Attrappe und gepatchtes
    ``vibe_keys.sync``), und das HOME zeigt in den temporären Ordner.
    """

    def _recorders(self, events, run_result=(0, "OK"), run_error=None,
                   sync_result=(True, "ok")):
        """Sync-, Lauf- und Reset-Attrappen mit gemeinsamer Ereignisliste."""
        def sync(*args, **kwargs):
            events.append("sync")
            return sync_result

        def reset(*args, **kwargs):
            events.append("reset")
            return (True, "ok")

        def run(*args, **kwargs):
            events.append("run")
            if run_error is not None:
                raise run_error
            return run_result

        return Recorder(sync), Recorder(run), Recorder(reset)

    def run_check_key(self, run, sync, reset, **overrides):
        """``check_key`` mit verrammeltem Vault-Sync (kein echtes Schreiben)."""
        with mock.patch.object(vibe_keys, "sync", sync), \
                mock.patch.object(vibe_keys, "sync_reset", reset):
            return self.action(
                "check_key", {"action": "check_key", "consent": True}, **overrides
            )

    def test_check_key_requires_consent_and_touches_nothing(self):
        """Ohne ausdrückliches ``consent: true`` kein Sync und kein Lauf.

        Erwartung: stabiler Code ``consent_required`` für fehlende,
        falsche und nicht-boolsche Zustimmung; weder Sync noch Lauf noch
        Reset laufen, und es entsteht keine Prüfdatei.
        """
        self.select_real_entry()
        for body in (
            {"action": "check_key"},
            {"action": "check_key", "consent": False},
            {"action": "check_key", "consent": "true"},
        ):
            with self.subTest(body=body):
                events = []
                sync, run, reset = self._recorders(events)
                overrides = self.key_check_overrides(run, sync, reset)
                overrides.update(self.model_deps(SelectedModel(FREE_MODEL, "coder")))
                with mock.patch.object(vibe_keys, "sync", sync), \
                        mock.patch.object(vibe_keys, "sync_reset", reset):
                    code = self.error_code("check_key", body, **overrides)
                self.assertEqual("consent_required", code)
                self.assertEqual([], events)
                self.assertIsNone(_read_check_file(self.paths))

    def test_check_key_without_a_selected_key_is_rejected_stably(self):
        """Zustimmung ja, aber kein Tresoreintrag gewählt.

        Erwartung: HTTP 400 mit dem stabilen Code ``no_selected_key``;
        weder Sync noch Lauf werden versucht.
        """
        events = []
        sync, run, reset = self._recorders(events)
        overrides = self.key_check_overrides(run, sync, reset)
        overrides.update({
            "vault_selected": lambda *a, **k: None,
            "vault_entries": lambda *a, **k: [],
        })
        overrides.update(self.model_deps(SelectedModel(FREE_MODEL, "coder")))
        with mock.patch.object(vibe_keys, "sync", sync), \
                mock.patch.object(vibe_keys, "sync_reset", reset):
            with self.assertRaises(vibe_setup_opencode.SetupOpenCodeError) as caught:
                self.action(
                    "check_key", {"action": "check_key", "consent": True}, **overrides
                )
        self.assertEqual(400, caught.exception.status)
        self.assertEqual("no_selected_key", _error_code(caught.exception))
        self.assertEqual([], events)

    def test_check_key_ok_syncs_before_the_run_and_does_not_reset_after_it(self):
        """GH-419-Erfolgspfad: Sync vor dem Lauf, kein Reset danach.

        Vorbedingung: gewählter Tresoreintrag, gewähltes Modell desselben
        Anbieters, Attrappen-Läufer mit Exit 0. Erwartung: die Ereignisse
        laufen strikt als sync → run; der Sync-Reset wird nicht mehr
        aufgerufen (die OpenCode-Registrierung muss bestehen bleiben, damit
        der Anbieter danach als verbunden gilt), der Befehl ist die
        dokumentierte Argumentliste ohne Shell, die Antwort ist schlank
        (``refresh``, kein ``state``) und trägt den ``ok``-Datensatz; die
        Datei ``key_check.json`` (0600) enthält denselben Datensatz ohne
        Secret.
        """
        self.select_real_entry()
        events = []
        sync, run, reset = self._recorders(events, run_result=(0, "OK\n"))
        overrides = self.key_check_overrides(run, sync, reset)
        overrides.update(self.model_deps(SelectedModel(FREE_MODEL, "coder")))

        result = self.run_check_key(run, sync, reset, **overrides)

        self.assertEqual(["sync", "run"], events)
        self.assertEqual(1, len(sync.calls))
        self.assertEqual([], reset.calls)
        self.assertEqual(1, len(run.calls))
        argv = list(run.calls[0][0][0])
        self.assertEqual(
            ["opencode", "run", "--standalone", "--auto", "--model", FREE_MODEL,
             "Reply with OK."],
            argv,
        )
        self.assertNotIn("shell", run.calls[0][1])
        timeout = (
            run.calls[0][1].get("timeout")
            if run.calls[0][1]
            else (run.calls[0][0][1] if len(run.calls[0][0]) > 1 else None)
        )
        self.assertEqual(60, timeout)

        self.assertTrue(result["ok"])
        self.assertEqual("check_key", result["action"])
        self.assertIs(True, result.get("refresh"))
        self.assertNotIn("state", result)
        self.assertTrue(result["message"])
        check = result["check"]
        self.assertEqual(1, check["schema"])
        self.assertEqual("opencode", check["name"])
        self.assertEqual("opencode", check["provider"])
        self.assertEqual("ok", check["result"])
        self.assertIn(check["reason"], ("", "ok"))
        self.assertIsInstance(check["checked_at"], str)
        self.assertTrue(check["checked_at"])
        self.assertNotIn(SECRET, json.dumps(result, ensure_ascii=False))

        target = Path(self.paths.state) / KEY_CHECK_FILE
        self.assertTrue(target.exists())
        self.assertEqual(0o600, target.stat().st_mode & 0o777)
        stored = _read_check_file(self.paths)
        for field in ("schema", "name", "provider", "result", "reason", "checked_at"):
            self.assertEqual(check[field], stored[field], field)
        self.assertNotIn(SECRET, target.read_text(encoding="utf-8"))

    def test_check_key_classifies_rejected_and_unchecked_outcomes(self):
        """Auth-Fehler → ``rejected``; alles Übrige → ``unchecked``.

        Erwartung je Fall: Ergebnis und Grund wie in der Tabelle, Sync vor
        dem Lauf und kein Reset danach, Datensatz in Antwort und Datei identisch,
        kein Secret irgendwo.
        """
        self.select_real_entry()
        cases = (
            ("auth", 1, "401 Unauthorized: api key rejected",
             "rejected", "auth_error"),
            ("timeout", 124, "", "unchecked", "timeout"),
            ("network", 1, "network connection failed: offline (dns)",
             "unchecked", "network_error"),
            ("model", 1, "model not found", "unchecked", "model_error"),
            ("unknown", 1, "boom", "unchecked", "unknown_error"),
        )
        for label, code, output, expected, reason in cases:
            with self.subTest(label=label):
                Path(self.paths.state, KEY_CHECK_FILE).unlink(missing_ok=True)
                events = []
                sync, run, reset = self._recorders(
                    events, run_result=(code, output)
                )
                overrides = self.key_check_overrides(run, sync, reset)
                overrides.update(
                    self.model_deps(SelectedModel(FREE_MODEL, "coder"))
                )

                result = self.run_check_key(run, sync, reset, **overrides)

                self.assertEqual(["sync", "run"], events, label)
                self.assertEqual([], reset.calls, label)
                self.assertIs(True, result.get("refresh"))
                self.assertNotIn("state", result)
                check = result["check"]
                self.assertEqual(expected, check["result"], label)
                self.assertEqual(reason, check["reason"], label)
                self.assertEqual("opencode", check["name"], label)
                self.assertEqual("opencode", check["provider"], label)
                stored = _read_check_file(self.paths)
                self.assertIsNotNone(stored, label)
                self.assertEqual(expected, stored["result"], label)
                self.assertEqual(reason, stored["reason"], label)
                self.assertNotIn(SECRET, json.dumps(result, ensure_ascii=False))
                self.assertNotIn(
                    SECRET,
                    Path(self.paths.state, KEY_CHECK_FILE).read_text(
                        encoding="utf-8"
                    ),
                )

    def test_check_key_without_a_usable_model_is_unchecked_no_model(self):
        """Kein Modell des Schlüssel-Anbieters → ``unchecked``/``no_model``.

        Vorbedingung: nur ein fremdes Modell ist verfügbar und gewählt.
        Erwartung: GH-419 sync zuerst (der Sync läuft, bevor die
        Modellwahl schaut), dann kein Lauf und kein Reset; ein persistierter
        ``unchecked``-Datensatz mit Grund ``no_model`` statt eines
        HTTP-Fehlers.
        """
        self.select_real_entry(provider="opencode")
        events = []
        sync, run, reset = self._recorders(events)
        overrides = self.key_check_overrides(run, sync, reset)
        overrides.update({
            "auth_list": lambda *a, **k: AuthResult([]),
            "models_state": lambda *a, **k: _models_state(
                [FOREIGN_MODEL], {FOREIGN_MODEL: _detail(anbieter="openai")}
            ),
            "selected_model": lambda *a, **k: SelectedModel(FOREIGN_MODEL, "coder"),
        })

        result = self.run_check_key(run, sync, reset, **overrides)

        self.assertEqual(["sync"], events)
        self.assertEqual([], reset.calls)
        self.assertEqual([], run.calls)
        self.assertEqual("unchecked", result["check"]["result"])
        self.assertEqual("no_model", result["check"]["reason"])
        stored = _read_check_file(self.paths)
        self.assertEqual("unchecked", stored["result"])
        self.assertEqual("no_model", stored["reason"])

    def test_check_key_falls_back_to_the_first_usable_model_of_the_key_provider(self):
        """Fremdes/fehlendes Wahlmodell → erstes nutzbares Modell des Anbieters.

        Erwartung: Der Lauf nutzt das erste nutzbare Modell des
        Schlüssel-Anbieters aus der Modellliste (Listenreihenfolge), nie
        das fremde gewählte Modell und nie ein unbrauchbares.
        """
        self.select_real_entry()
        scenarios = (
            ("foreign selection",
             SelectedModel(FOREIGN_MODEL, "coder"),
             [FOREIGN_MODEL, FREE_MODEL], FREE_MODEL),
            ("no selection, first usable wins",
             None, [PAID_MODEL, FREE_MODEL], PAID_MODEL),
        )
        for label, selected, model_ids, expected_model in scenarios:
            with self.subTest(label=label):
                Path(self.paths.state, KEY_CHECK_FILE).unlink(missing_ok=True)
                events = []
                sync, run, reset = self._recorders(events)
                info = {
                    FREE_MODEL: _detail(preis="frei"),
                    PAID_MODEL: _detail(preis="bezahlt"),
                    FOREIGN_MODEL: _detail(anbieter="openai"),
                }
                overrides = self.key_check_overrides(run, sync, reset)
                def auth_after_sync(*a, _events=events, **k):
                    reported = ["opencode"] if "sync" in _events else []
                    return AuthResult(reported)

                overrides.update({
                    "auth_list": auth_after_sync,
                    "models_state": lambda *a, **k: _models_state(model_ids, info),
                    "selected_model": lambda *a, **k: selected,
                })

                result = self.run_check_key(run, sync, reset, **overrides)

                self.assertEqual(["sync", "run"], events, label)
                self.assertEqual([], reset.calls, label)
                self.assertEqual("ok", result["check"]["result"], label)
                self.assertEqual(1, len(run.calls), label)
                argv = list(run.calls[0][0][0])
                self.assertEqual(expected_model, argv[argv.index("--model") + 1], label)

    def test_check_key_sync_failure_is_unchecked_without_a_run(self):
        """Sync-Fehler (``(False, Grund)``) → ``unchecked``, kein HTTP-Fehler.

        Erwartung: Der Läufer wird nicht gestartet, das Ergebnis ist
        ``unchecked`` mit einem nicht leeren, auf den Sync weisenden Grund
        in Antwort und Datei.
        """
        self.select_real_entry()
        events = []
        sync, run, reset = self._recorders(
            events, sync_result=(False, "sync boom")
        )
        overrides = self.key_check_overrides(run, sync, reset)
        overrides.update(self.model_deps(SelectedModel(FREE_MODEL, "coder")))

        result = self.run_check_key(run, sync, reset, **overrides)

        self.assertNotIn("run", events)
        self.assertEqual(["sync"], events)
        self.assertEqual([], reset.calls)
        self.assertEqual([], run.calls)
        self.assertEqual("unchecked", result["check"]["result"])
        self.assertTrue(result["check"]["reason"])
        self.assertIn("sync", result["check"]["reason"].lower())
        stored = _read_check_file(self.paths)
        self.assertEqual("unchecked", stored["result"])
        self.assertEqual(result["check"]["reason"], stored["reason"])

    def test_check_key_does_not_reset_the_sync_even_when_the_run_raises(self):
        """Wirft der Läufer, zählt das als ``unknown_error`` – ohne Reset.

        GH-419: Die im Store registrierte OpenCode-Anmeldung muss nach der
        Prüfung bestehen bleiben, damit der Anbieter als verbunden gilt;
        ein Reset würde sie wieder entfernen. Erwartung: kein HTTP-Fehler,
        Ergebnis ``unchecked``/``unknown_error`` und die Ereignisse
        sync → run ohne Reset.
        """
        self.select_real_entry()
        events = []
        sync, run, reset = self._recorders(
            events, run_error=RuntimeError("boom")
        )
        overrides = self.key_check_overrides(run, sync, reset)
        overrides.update(self.model_deps(SelectedModel(FREE_MODEL, "coder")))

        result = self.run_check_key(run, sync, reset, **overrides)

        self.assertEqual(["sync", "run"], events)
        self.assertEqual([], reset.calls)
        self.assertEqual("unchecked", result["check"]["result"])
        self.assertEqual("unknown_error", result["check"]["reason"])

    def test_check_key_default_sync_wiring_uses_the_vault_sync(self):
        """Ohne injizierten Sync ruft der Default ``vibe_keys.sync``.

        Erwartung: Mit nur gepatchtem ``vibe_keys.sync`` (keine
        Sync-Abhängigkeit in den Deps) laufen sync → run über die
        Modul-Funktion; ein Reset wird nicht mehr aufgerufen.
        """
        self.select_real_entry()
        events = []
        sync, run, reset = self._recorders(events)
        overrides = self.key_check_overrides(run)
        for dep_name in KEY_SYNC_DEPS:
            overrides[dep_name] = None  # entfernt die Attrappe aus _deps
        overrides.update(self.model_deps(SelectedModel(FREE_MODEL, "coder")))

        result = self.run_check_key(run, sync, reset, **overrides)

        self.assertEqual(["sync", "run"], events)
        self.assertEqual(1, len(sync.calls))
        self.assertEqual([], reset.calls)
        self.assertEqual("ok", result["check"]["result"])


class KeyCheckGatingTest(OpencodeFixture):
    """``state()`` zählt einen Tresor-Anbieter nur nach bestandener Prüfung.

    Ein Datensatz gilt nur für den aktuell gewählten Tresoreintrag bei
    Quelle ``vault``. GH-419: Verbunden ist ein Anbieter nur, wenn
    ``opencode auth list`` ihn meldet; ``ok`` allein genügt nicht mehr.
    Ein passender ``pending``-/``rejected``-/``unchecked``-Datensatz trennt
    den Anbieter trotzdem (Zustand D), auch wenn die Anmeldeliste ihn
    meldet (GH-373 bleibt); ohne Datensatz zählt allein die Anmeldeliste.
    """

    ENTRY = {"id": "key-1", "name": "opencode", "provider": "opencode",
             "created": "2026-01-01", "masked": "sk-***"}

    def gated_state(self, record, selected=True, auth=(), real=False):
        """Zustand mit injiziertem und zugleich abgelegtem Prüfdatensatz."""
        if real and selected:
            self.select_real_entry()
        target = Path(self.paths.state) / KEY_CHECK_FILE
        if record is None:
            target.unlink(missing_ok=True)
        else:
            _write_check_file(self.paths, record)

        def reader(*args, _record=record, **kwargs):
            return dict(_record) if _record else None

        overrides = {"auth_list": lambda *a, **k: AuthResult(list(auth))}
        for dep_name in KEY_CHECK_DEPS:
            overrides[dep_name] = reader
        if selected:
            overrides.update({
                "vault_entries": lambda *a, **k: [dict(self.ENTRY)],
                "vault_selected": lambda *a, **k: dict(self.ENTRY),
            })
        else:
            overrides.update({
                "vault_entries": lambda *a, **k: [],
                "vault_selected": lambda *a, **k: None,
            })
        return self.state(**overrides)

    def provider_row(self, result, provider="opencode"):
        return {row["id"]: row for row in result["access"]["providers"]}[provider]

    def test_rejected_unchecked_and_pending_records_block_the_provider(self):
        """``rejected``/``unchecked``/``pending`` → Zustand D, nicht verbunden.

        Erwartung je Ergebnis: ``access.connected`` ist falsch, der
        Anbieter und sein Katalogeintrag sind als nicht verbunden
        markiert, und ``access.check`` trägt den Datensatz in der Antwort.
        """
        cases = (
            ("rejected", "auth_error"),
            ("unchecked", "network_error"),
            ("pending", ""),
        )
        for result_value, reason in cases:
            with self.subTest(result=result_value):
                record = _check_record(result_value, reason=reason)
                # GH-419: auth meldet den Anbieter – nur das GH-373-Gate
                # (passender Datensatz != ok) darf ihn trennen.
                result = self.gated_state(record, real=True, auth=["opencode"])

                self.assertEqual("D", result["state"], result_value)
                self.assertEqual("access_missing", result["state_code"])
                self.assertFalse(result["access"]["connected"], result_value)
                self.assertFalse(self.provider_row(result)["connected"], result_value)
                catalog = {row["id"]: row for row in result["access"]["catalog"]}
                self.assertFalse(catalog["opencode"]["connected"], result_value)
                check = result["access"]["check"]
                self.assertIsNotNone(check, result_value)
                for field in ("schema", "name", "provider", "result", "reason",
                              "checked_at"):
                    self.assertEqual(record[field], check[field], field)
                # GH-420: Die Schlüsselprüfung wird auf die Anbieterzeile
                # abgebildet (``rejected`` -> ``failed``, ``unchecked`` ->
                # ``unchecked``); ``pending`` ist noch kein Urteil (``None``).
                # ``connected`` bleibt durch GH-373 gesperrt, ``reachable``
                # ist in allen drei Fällen falsch.
                self.assertFalse(result["access"]["reachable"], result_value)
                mapped = {"rejected": "failed", "unchecked": "unchecked",
                          "pending": None}[result_value]
                row_check = self.provider_row(result)["check"]
                if mapped is None:
                    self.assertIsNone(row_check, result_value)
                else:
                    self.assertEqual(mapped, row_check["result"], result_value)
                    self.assertEqual(reason, row_check["reason"], result_value)
                self.assertFalse(
                    self.provider_row(result)["reachable"], result_value)

    def test_ok_record_connects_the_vault_provider(self):
        """``ok`` plus Anmeldemeldung → Zustand F und verbunden."""
        record = _check_record("ok")
        result = self.gated_state(record, real=True, auth=["opencode"])

        self.assertEqual("F", result["state"])
        self.assertTrue(result["access"]["connected"])
        self.assertTrue(self.provider_row(result)["connected"])
        self.assertEqual("ok", result["access"]["check"]["result"])
        # GH-420: Ein erfolgreiches ``ok`` der Schlüsselprüfung gilt zugleich
        # als erreichbarer Anbieter; der Ungeprüft-Hinweis entfällt.
        self.assertTrue(result["access"]["reachable"])
        self.assertTrue(self.provider_row(result)["reachable"])
        self.assertEqual(
            "ok", self.provider_row(result)["check"]["result"])
        self.assertNotIn("provider_unchecked", result["hints"])

    def test_without_a_record_the_reported_provider_stays_connected(self):
        """Kein Datensatz + Anbieter in der Anmeldeliste → F, ``check`` null."""
        result = self.gated_state(None, real=True, auth=["opencode"])

        self.assertEqual("F", result["state"])
        self.assertTrue(result["access"]["connected"])
        self.assertIsNone(result["access"]["check"])
        # GH-420: Verbunden ohne Datensatz ist nicht erreichbar; der Schritt
        # bleibt F (kein Blockieren), aber der Hinweis sagt „ungeprüft“.
        self.assertFalse(result["access"]["reachable"])
        self.assertIsNone(self.provider_row(result)["check"])
        self.assertFalse(self.provider_row(result)["reachable"])
        self.assertIn("provider_unchecked", result["hints"])

    def test_a_record_for_another_key_is_ignored(self):
        """Fremder Datensatz (anderer Name oder Anbieter) zählt nicht.

        Erwartung: wie ohne Datensatz – verbunden, Zustand F und
        ``access.check`` ist ``null`` statt des fremden Datensatzes.
        """
        cases = (
            ("other name", _check_record("rejected", name="other", reason="auth_error")),
            ("other provider",
             _check_record("rejected", provider="anthropic", reason="auth_error")),
        )
        for label, record in cases:
            with self.subTest(label=label):
                result = self.gated_state(record, real=True, auth=["opencode"])
                self.assertEqual("F", result["state"], label)
                self.assertTrue(result["access"]["connected"], label)
                self.assertIsNone(result["access"]["check"], label)

    def test_a_record_is_ignored_when_the_source_is_not_the_vault(self):
        """OAuth-Quelle (kein Tresoreintrag gewählt) → Datensatz ignoriert.

        Erwartung: Die Anmeldung verbindet wie bisher (F, Quelle
        ``opencode``) und ``access.check`` bleibt ``null``.
        """
        record = _check_record("rejected", reason="auth_error")
        result = self.gated_state(record, selected=False, auth=["opencode"])

        self.assertEqual("F", result["state"])
        self.assertEqual("opencode", result["access"]["source"])
        self.assertTrue(result["access"]["connected"])
        self.assertIsNone(result["access"]["check"])

    def test_check_payload_never_carries_a_secret(self):
        """Der Datensatz in der Antwort enthält keine Geheimnis-Felder."""
        record = _check_record("rejected", reason="auth_error")
        result = self.gated_state(record, real=True)

        self.assertNotIn(SECRET, json.dumps(result, ensure_ascii=False))
        check = result["access"]["check"]
        self.assertTrue(
            {"secret", "key", "token", "password"}.isdisjoint(check), check
        )


SUBSCRIPTION_ENDED = "Your OpenCode Go subscription has ended."


def _public_check_dict(result, reason="", error="", checked_at=CHECK_AT):
    """Öffentliche Prüfansicht: genau die vier Felder ohne Schema/Id."""
    return {
        "result": result,
        "reason": reason,
        "error": error,
        "checked_at": checked_at,
    }


class ProviderModelCheckStateTest(OpencodeFixture):
    """``state()`` liest ``provider_check.json``/``model_check.json``.

    Drei Zustände bleiben getrennt: ``connected`` (Schlüssel gespeichert
    oder Anmeldung besteht), ``reachable``/``provider_reachable`` (echter
    Anbieter-Check ``ok``) und ``verified`` (echter Modell-Check ``ok``).
    ``usable`` ist weiterhin nur die Berechtigung und ändert sich nie
    durch einen Check-Datensatz.
    """

    def _clear_checks(self):
        for filename in (PROVIDER_CHECK_FILE, MODEL_CHECK_FILE):
            Path(self.paths.state, filename).unlink(missing_ok=True)

    def _state(self):
        return self.state(
            **self.model_deps(SelectedModel(FREE_MODEL, "coder"))
        )

    @staticmethod
    def _rows(result):
        providers = {row["id"]: row for row in result["access"]["providers"]}
        models = {row["id"]: row for row in result["models"]}
        return providers, models

    def test_ok_checks_make_provider_reachable_and_only_that_model_verified(self):
        """Anbieter ``ok`` + Modell ``ok`` → erreichbar und verifiziert.

        Erwartung: Der Anbieter und das geprüfte Modell sind erreichbar
        bzw. verifiziert; ein zweites Modell desselben Anbieters ist
        erreichbar (Anbieter-Urteil), aber nicht verifiziert (kein
        eigener Modell-Check); der Ungeprüft-Hinweis entfällt; der
        fremde Anbieter bleibt ohne jedes Check-Urteil.
        """
        _write_provider_checks(self.paths, {
            "opencode": _provider_check_record(
                result="ok", model=FREE_MODEL),
        })
        _write_model_checks(self.paths, {
            FREE_MODEL: _model_check_record(result="ok"),
        })

        result = self._state()
        providers, models = self._rows(result)

        self.assertTrue(result["access"]["reachable"])
        self.assertNotIn("provider_unchecked", result["hints"])
        expected = _public_check_dict("ok")
        self.assertEqual(expected, providers["opencode"]["check"])
        self.assertTrue(providers["opencode"]["connected"])
        self.assertTrue(providers["opencode"]["reachable"])

        self.assertTrue(models[FREE_MODEL]["usable"])
        self.assertTrue(models[FREE_MODEL]["verified"])
        self.assertTrue(models[FREE_MODEL]["provider_reachable"])
        self.assertEqual(expected, models[FREE_MODEL]["check"])
        self.assertEqual(expected, models[FREE_MODEL]["provider_check"])

        self.assertTrue(models[PAID_MODEL]["usable"])
        self.assertFalse(models[PAID_MODEL]["verified"])
        self.assertTrue(models[PAID_MODEL]["provider_reachable"])
        self.assertIsNone(models[PAID_MODEL]["check"])
        self.assertEqual(expected, models[PAID_MODEL]["provider_check"])

        self.assertFalse(models[FOREIGN_MODEL]["verified"])
        self.assertFalse(models[FOREIGN_MODEL]["provider_reachable"])
        self.assertIsNone(models[FOREIGN_MODEL]["check"])
        self.assertIsNone(models[FOREIGN_MODEL]["provider_check"])

    def test_failed_subscription_checks_keep_usable_but_not_verified(self):
        """Mitgliedschaft abgelaufen: nutzbar (Berechtigung), nie verifiziert.

        Vorbedingung: verbundener Anbieter, Anbieter- und Modell-Check
        ``failed`` mit Grund ``subscription_expired``. Erwartung: weder
        Anbieter noch Modell gelten als erreichbar/verifiziert, ``usable``
        bleibt unverändert ``True``, Grund und Fehler stehen im Payload.
        Der Anbieter hat einen (fehlgeschlagenen) Datensatz, gilt also
        nicht als ``provider_unchecked``.
        """
        _write_provider_checks(self.paths, {
            "opencode": _provider_check_record(
                result="failed", reason="subscription_expired",
                error=SUBSCRIPTION_ENDED, model=FREE_MODEL),
        })
        _write_model_checks(self.paths, {
            FREE_MODEL: _model_check_record(
                result="failed", reason="subscription_expired",
                error=SUBSCRIPTION_ENDED),
        })

        result = self._state()
        providers, models = self._rows(result)

        failed = _public_check_dict(
            "failed", reason="subscription_expired", error=SUBSCRIPTION_ENDED)
        self.assertFalse(result["access"]["reachable"])
        self.assertNotIn("provider_unchecked", result["hints"])
        self.assertTrue(providers["opencode"]["connected"])
        self.assertFalse(providers["opencode"]["reachable"])
        self.assertEqual(failed, providers["opencode"]["check"])

        self.assertTrue(models[FREE_MODEL]["usable"])
        self.assertFalse(models[FREE_MODEL]["verified"])
        self.assertFalse(models[FREE_MODEL]["provider_reachable"])
        self.assertEqual(failed, models[FREE_MODEL]["check"])
        self.assertEqual(failed, models[FREE_MODEL]["provider_check"])
        # Das Anbieter-Urteil gilt für alle Modelle dieses Anbieters.
        self.assertFalse(models[PAID_MODEL]["verified"])
        self.assertIsNone(models[PAID_MODEL]["check"])
        self.assertEqual(failed, models[PAID_MODEL]["provider_check"])

    def test_unchecked_provider_record_is_not_reachable(self):
        """Anbieter-Check ``unchecked`` → vorhanden, aber nicht erreichbar."""
        _write_provider_checks(self.paths, {
            "opencode": _provider_check_record(result="unchecked"),
        })

        result = self._state()
        providers, models = self._rows(result)

        self.assertFalse(result["access"]["reachable"])
        self.assertEqual(
            _public_check_dict("unchecked"), providers["opencode"]["check"])
        self.assertFalse(providers["opencode"]["reachable"])
        self.assertFalse(models[FREE_MODEL]["provider_reachable"])
        self.assertEqual(
            _public_check_dict("unchecked"),
            models[FREE_MODEL]["provider_check"])
        self.assertFalse(models[FREE_MODEL]["verified"])

    def test_hint_stays_when_another_connected_provider_is_unchecked(self):
        """Zwei verbundene Anbieter, nur einer geprüft → Hinweis bleibt.

        Erwartung: ``provider_unchecked`` erscheint, solange mindestens
        ein verbundener Anbieter ohne Check-Datensatz ist – ein
        ``ok``-Datensatz eines anderen Anbieters löscht den Hinweis für
        den ungeprüften Anbieter nicht. ``access.reachable`` ist über
        den geprüften Anbieter trotzdem ``True``.
        """
        _write_provider_checks(self.paths, {
            "opencode": _provider_check_record(result="ok"),
        })

        deps = self.model_deps(SelectedModel(FREE_MODEL, "coder"))
        deps["auth_list"] = lambda *a, **k: AuthResult(["opencode", "openai"])
        result = self.state(**deps)
        providers, _models = self._rows(result)

        self.assertTrue(providers["opencode"]["reachable"])
        self.assertTrue(providers["openai"]["connected"])
        self.assertIsNone(providers["openai"]["check"])
        self.assertTrue(result["access"]["reachable"])
        self.assertIn("provider_unchecked", result["hints"])

    def test_defective_check_files_are_treated_as_unchecked(self):
        """Defekte/ungültige Datensätze brechen ``state()`` nie ab.

        Fälle: unbekannte Ergebnisse und Nicht-Datensätze in sonst
        gültigen Sammlungen, ungültiges JSON und falsches Schema.
        Erwartung je Fall: keine Check-Urteile, kein verifiziertes oder
        erreichbares Modell, und weil der verbundene Anbieter dann ohne
        verwertbaren Datensatz bleibt, der Hinweis ``provider_unchecked``.
        """
        scenarios = []

        def bogus_entries():
            _write_provider_checks(self.paths, {
                "opencode": {"result": "bogus", "reason": "ok"},
                "openai": "kaputt",
            })
            _write_model_checks(self.paths, {
                FREE_MODEL: {"result": "nope"},
                FOREIGN_MODEL: 42,
            })

        def invalid_json():
            for filename in (PROVIDER_CHECK_FILE, MODEL_CHECK_FILE):
                Path(self.paths.state, filename).write_text(
                    "{kaputt", encoding="utf-8")

        def wrong_schema():
            _write_checks_file(self.paths, PROVIDER_CHECK_FILE, "providers", {
                "opencode": _provider_check_record(result="ok"),
            })
            payload = json.loads(
                Path(self.paths.state, PROVIDER_CHECK_FILE).read_text(
                    encoding="utf-8"))
            payload["schema"] = 2
            Path(self.paths.state, PROVIDER_CHECK_FILE).write_text(
                json.dumps(payload), encoding="utf-8")
            _write_model_checks(self.paths, {
                FREE_MODEL: _model_check_record(result="ok"),
            })
            model_payload = json.loads(
                Path(self.paths.state, MODEL_CHECK_FILE).read_text(
                    encoding="utf-8"))
            model_payload["schema"] = 99
            Path(self.paths.state, MODEL_CHECK_FILE).write_text(
                json.dumps(model_payload), encoding="utf-8")

        scenarios = (
            ("bogus entries", bogus_entries),
            ("invalid json", invalid_json),
            ("wrong schema", wrong_schema),
        )
        for label, setup in scenarios:
            with self.subTest(label=label):
                self._clear_checks()
                setup()
                result = self._state()
                providers, models = self._rows(result)

                self.assertFalse(result["access"]["reachable"], label)
                self.assertIn("provider_unchecked", result["hints"], label)
                self.assertIsNone(providers["opencode"]["check"], label)
                self.assertFalse(
                    providers["opencode"]["reachable"], label)
                for model_id in (FREE_MODEL, PAID_MODEL, FOREIGN_MODEL):
                    self.assertFalse(models[model_id]["verified"], label)
                    self.assertIsNone(models[model_id]["check"], label)
                    self.assertIsNone(
                        models[model_id]["provider_check"], label)

    def test_public_check_tolerates_defective_records_and_strips_secrets(self):
        """``_public_check``: ungültig → ``None``, gültig → nur vier Felder.

        Erwartung: Nicht-Datensätze, fehlende/unbekannte Ergebnisse
        (auch ``pending``) und Nicht-Zeichenketten-Ergebnisse sind
        ``None``; ein gültiger Datensatz gibt exakt ``result``, ``reason``,
        ``error`` und ``checked_at`` zurück (Nicht-Zeichenketten werden
        leer), Schema-/Anbieter-/Modell- und Geheimnis-Felder fallen weg.
        """
        public = vibe_setup_opencode._public_check
        for record in (
            None,
            "kaputt",
            [],
            {},
            {"reason": "ok"},
            {"result": "pending"},
            {"result": "bogus"},
            {"result": 123},
            {"result": None},
        ):
            with self.subTest(record=repr(record)):
                self.assertIsNone(public(record))

        view = public({
            "schema": 1,
            "provider": "opencode",
            "model": FREE_MODEL,
            "result": "failed",
            "reason": "subscription_expired",
            "error": SUBSCRIPTION_ENDED,
            "checked_at": CHECK_AT,
            "secret": SECRET,
        })
        self.assertEqual(
            _public_check_dict(
                "failed", reason="subscription_expired",
                error=SUBSCRIPTION_ENDED),
            view,
        )
        self.assertNotIn(SECRET, json.dumps(view, ensure_ascii=False))
        self.assertEqual(
            {"result": "ok", "reason": "", "error": "", "checked_at": ""},
            public({"result": "ok", "reason": None, "error": 400,
                    "checked_at": 123}),
        )


class TestRequestCheckWriteTest(OpencodeFixture):
    """``test_request`` schreibt Modell- und Anbieter-Check-Datensätze.

    Die echte Mini-Anfrage läuft über die Attrappe ``run_command``.
    Erwartung je Ausgang: immer ein Modell-Datensatz für das getestete
    Modell; ein Anbieter-Datensatz nur bei Erfolg oder bei einem
    auth-artigen Fehler (``auth_error``/``subscription_expired``) – bei
    modellseitigen Fehlern bleibt ein vorhandener Anbieter-Datensatz
    unverändert, weil er kein Urteil über den Anbieter erlaubt.
    """

    def _clear_checks(self):
        for filename in (PROVIDER_CHECK_FILE, MODEL_CHECK_FILE):
            Path(self.paths.state, filename).unlink(missing_ok=True)

    def _files(self):
        return (
            _read_checks_file(self.paths, PROVIDER_CHECK_FILE),
            _read_checks_file(self.paths, MODEL_CHECK_FILE),
        )

    def _test_request(self, run_result, model=None, selected=FREE_MODEL):
        run = Recorder(run_result)
        body = {"action": "test_request", "consent": True}
        if model is not None:
            body["model"] = model
        chosen = SelectedModel(selected, "coder") if selected else None
        result = self.action(
            "test_request", body, run_command=run,
            **self.model_deps(chosen),
        )
        return result, run

    @staticmethod
    def _state_rows(result):
        state = result["state"]
        providers = {row["id"]: row for row in state["access"]["providers"]}
        models = {row["id"]: row for row in state["models"]}
        return providers, models

    def test_explicit_model_ok_writes_model_and_provider_checks(self):
        """``model``-Feld gewinnt gegen das gewählte Modell.

        Vorbedingung: FREE gewählt, PAID über ``model`` übergeben,
        Attrappe endet mit OK; fremde Datensätze sind vorhanden.
        Erwartung: Der Lauf nutzt PAID, beide Dateien (0600) enthalten
        ``ok``-Datensätze für PAID/opencode und behalten die fremden
        Einträge, der zurückgegebene Zustand zeigt PAID als verifiziert
        und den Anbieter als erreichbar, FREE bleibt ungeprüft.
        """
        _write_provider_checks(self.paths, {
            "openai": _provider_check_record(
                provider="openai", result="failed", reason="auth_error"),
        })
        _write_model_checks(self.paths, {
            FOREIGN_MODEL: _model_check_record(
                model=FOREIGN_MODEL, result="ok"),
        })

        result, run = self._test_request(
            (0, "OK\n"), model=PAID_MODEL, selected=FREE_MODEL)

        self.assertEqual("ok", result["result"])
        self.assertEqual(1, len(run.calls))
        argv = list(run.calls[0][0][0])
        self.assertEqual(PAID_MODEL, argv[argv.index("--model") + 1])
        providers_file, models_file = self._files()
        self.assertEqual(1, providers_file["schema"])
        self.assertEqual(1, models_file["schema"])
        provider_record = providers_file["providers"]["opencode"]
        self.assertEqual("opencode", provider_record["provider"])
        self.assertEqual("ok", provider_record["result"])
        self.assertEqual(PAID_MODEL, provider_record["model"])
        self.assertTrue(provider_record["checked_at"])
        model_record = models_file["models"][PAID_MODEL]
        self.assertEqual(PAID_MODEL, model_record["model"])
        self.assertEqual("ok", model_record["result"])
        self.assertEqual("", model_record["reason"])
        self.assertEqual("", model_record["error"])
        self.assertTrue(model_record["checked_at"])
        # Fremde Einträge bleiben erhalten (Zusammenführung je Datei).
        self.assertEqual(
            "failed", providers_file["providers"]["openai"]["result"])
        self.assertEqual(
            "ok", models_file["models"][FOREIGN_MODEL]["result"])
        for filename in (PROVIDER_CHECK_FILE, MODEL_CHECK_FILE):
            target = Path(self.paths.state, filename)
            self.assertEqual(0o600, target.stat().st_mode & 0o777, filename)
            self.assertNotIn(
                SECRET, target.read_text(encoding="utf-8"), filename)

        providers, models = self._state_rows(result)
        self.assertTrue(result["state"]["access"]["reachable"])
        self.assertTrue(providers["opencode"]["reachable"])
        self.assertTrue(models[PAID_MODEL]["verified"])
        self.assertTrue(models[PAID_MODEL]["usable"])
        self.assertFalse(models[FREE_MODEL]["verified"])

    def test_explicit_model_works_without_a_selected_model(self):
        """Ohne Wahlmodell: ``model`` allein genügt (Prüfknopf je Zeile)."""
        result, run = self._test_request(
            (0, "OK"), model=FREE_MODEL, selected=None)

        self.assertEqual("ok", result["result"])
        argv = list(run.calls[0][0][0])
        self.assertEqual(FREE_MODEL, argv[argv.index("--model") + 1])
        _, models_file = self._files()
        self.assertEqual("ok", models_file["models"][FREE_MODEL]["result"])

    def test_explicit_unknown_model_is_rejected_without_run_or_check_files(self):
        """Explizites ``model`` außerhalb der Modellliste → ``model_unknown``.

        Vorbedingung: Zustimmung erteilt, FREE gewählt, aber im Body ein
        Modell verlangt, das in der Modellliste nicht vorkommt.
        Erwartung: HTTP 400 mit dem stabilen Code ``model_unknown``,
        kein Lauf über die Attrappe und keine Check-Dateien – ein
        unbekanntes Modell darf kein Urteil für Modell oder Anbieter
        erzeugen.
        """
        run = Recorder((0, "OK"))
        with self.assertRaises(
                vibe_setup_opencode.SetupOpenCodeError) as caught:
            self.action(
                "test_request",
                {"action": "test_request", "consent": True,
                 "model": "gibberish/none"},
                run_command=run,
                **self.model_deps(SelectedModel(FREE_MODEL, "coder")),
            )

        self.assertEqual(400, caught.exception.status)
        self.assertEqual("model_unknown", _error_code(caught.exception))
        self.assertEqual([], run.calls)
        providers_file, models_file = self._files()
        self.assertIsNone(providers_file)
        self.assertIsNone(models_file)

    def test_auth_and_subscription_failures_write_failed_checks(self):
        """Auth-artige Fehler → Modell und Anbieter ``failed``.

        Erwartung je Fall: Antwort-Ergebnis ist die Klassifikation,
        Modell- und Anbieter-Datensatz sind ``failed`` mit demselben Grund (der
        gekürzte Fehlertext steht im Modell-Datensatz), ``usable``
        bleibt ``True`` und der Zustand zeigt weder erreichbar noch
        verifiziert.
        """
        cases = (
            ("auth", (1, "401 Unauthorized: api key rejected"), "auth_error"),
            ("subscription", (1, SUBSCRIPTION_ENDED), "subscription_expired"),
        )
        for label, run_result, reason in cases:
            with self.subTest(label=label):
                self._clear_checks()
                result, _run = self._test_request(run_result)

                self.assertEqual(reason, result["result"], label)
                providers_file, models_file = self._files()
                model_record = models_file["models"][FREE_MODEL]
                self.assertEqual("failed", model_record["result"], label)
                self.assertEqual(reason, model_record["reason"], label)
                self.assertTrue(model_record["error"], label)
                provider_record = providers_file["providers"]["opencode"]
                self.assertEqual("failed", provider_record["result"], label)
                self.assertEqual(reason, provider_record["reason"], label)
                self.assertEqual(
                    FREE_MODEL, provider_record["model"], label)

                providers, models = self._state_rows(result)
                self.assertFalse(
                    result["state"]["access"]["reachable"], label)
                self.assertFalse(models[FREE_MODEL]["verified"], label)
                self.assertTrue(models[FREE_MODEL]["usable"], label)
                self.assertEqual(
                    reason, models[FREE_MODEL]["check"]["reason"], label)
                self.assertEqual(
                    reason,
                    providers["opencode"]["check"]["reason"], label)

    def test_model_side_failures_leave_the_provider_check_unchanged(self):
        """Modellfehler sind kein Anbieter-Urteil: Datensatz bleibt.

        Fälle: ``model_error``, ``timeout``, ``network_error`` und
        ``unknown_error``. Erwartung je Fall: Das getestete Modell ist
        ``failed`` mit dem Grund, ein vorhandener Anbieter-``ok``- und
        ein fremder Modell-Datensatz sind unverändert erhalten.
        """
        seed_provider = _provider_check_record(result="ok", model=FREE_MODEL)
        seed_model = _model_check_record(model=PAID_MODEL, result="ok")
        cases = (
            ("model", (1, "model not found"), "model_error"),
            ("timeout", (124, ""), "timeout"),
            ("network", (1, "network connection failed: offline (dns)"),
             "network_error"),
            ("unknown", (1, "boom"), "unknown_error"),
        )
        for label, run_result, reason in cases:
            with self.subTest(label=label):
                self._clear_checks()
                _write_provider_checks(
                    self.paths, {"opencode": dict(seed_provider)})
                _write_model_checks(
                    self.paths, {PAID_MODEL: dict(seed_model)})

                result, _run = self._test_request(run_result)

                self.assertEqual(reason, result["result"], label)
                providers_file, models_file = self._files()
                self.assertEqual(
                    seed_provider,
                    providers_file["providers"]["opencode"], label)
                self.assertEqual(
                    seed_model, models_file["models"][PAID_MODEL], label)
                model_record = models_file["models"][FREE_MODEL]
                self.assertEqual("failed", model_record["result"], label)
                self.assertEqual(reason, model_record["reason"], label)

    def test_model_side_failure_without_provider_record_adds_no_verdict(self):
        """Ohne Anbieter-Datensatz entsteht durch einen Modellfehler keiner."""
        result, _run = self._test_request((1, "model not found"))

        self.assertEqual("model_error", result["result"])
        providers_file, models_file = self._files()
        providers = (providers_file or {}).get("providers") or {}
        self.assertNotIn("opencode", providers)
        self.assertEqual(
            "failed", models_file["models"][FREE_MODEL]["result"])

    def test_without_consent_no_run_and_no_check_files(self):
        """Ohne Zustimmung: kein Lauf und keine Check-Dateien."""
        run = Recorder((0, "OK"))
        code = self.error_code(
            "test_request",
            {"action": "test_request", "model": FREE_MODEL},
            run_command=run,
            **self.model_deps(SelectedModel(FREE_MODEL, "coder")),
        )

        self.assertEqual("consent_required", code)
        self.assertEqual([], run.calls)
        providers_file, models_file = self._files()
        self.assertIsNone(providers_file)
        self.assertIsNone(models_file)

    def test_stored_error_is_short_and_redacted(self):
        """Der Fehler im Datensatz ist gekürzt (≤400) und ohne Geheimnis."""
        output = SECRET + " " + ("x " * 400)
        result, _run = self._test_request((1, output))

        self.assertEqual("unknown_error", result["result"])
        _, models_file = self._files()
        stored = models_file["models"][FREE_MODEL]["error"]
        self.assertLessEqual(len(stored), 400)
        self.assertNotIn(SECRET, stored)
        self.assertNotIn(
            SECRET, json.dumps(result, ensure_ascii=False))

    def test_classify_test_recognises_subscription_expired(self):
        """„Your OpenCode Go subscription has ended.“ ist kein Unknown.

        Erwartung: Eigener Grund ``subscription_expired`` (Groß-/Kleinschreibung
        egal, Satzzeichen wie im echten Lauf), nicht ``unknown_error`` und
        nicht ``auth_error``.
        """
        classify = vibe_setup_opencode._classify_test
        self.assertEqual(
            "subscription_expired",
            classify(1, SUBSCRIPTION_ENDED),
        )
        self.assertEqual(
            "subscription_expired",
            classify(1, "your opencode go subscription has ended"),
        )

class ConnectedProvidersGH419Test(OpencodeFixture):
    """GH-419: Verbunden gilt nur, was ``opencode auth list`` meldet."""

    ENTRY = {"id": "key-1", "name": "opencode-go", "provider": "opencode-go",
             "created": "2026-01-01", "masked": "sk-***"}

    def _state(self, auth, record=None):
        if record is not None:
            _write_check_file(self.paths, record)
        return self.state(
            auth_list=lambda *a, **k: AuthResult(list(auth)),
            vault_entries=lambda *a, **k: [dict(self.ENTRY)],
            vault_selected=lambda *a, **k: dict(self.ENTRY),
        )

    def test_connected_providers_come_only_from_the_auth_list(self):
        """Direktvertrag: kein Vault-Kurzschluss in ``_connected_providers``."""
        vault = {"available": True, "selected": dict(self.ENTRY)}
        self.assertEqual(
            set(),
            vibe_setup_opencode._connected_providers(
                {"providers": []}, vault),
        )
        self.assertEqual(
            {"opencode-go"},
            vibe_setup_opencode._connected_providers(
                {"providers": ["opencode-go"]}, vault),
        )

    def test_ok_check_alone_does_not_connect_a_vault_key(self):
        """``ok``-Datensatz ohne Anmeldemeldung bleibt Zustand D."""
        result = self._state([], _check_record(
            "ok", name="opencode-go", provider="opencode-go"))

        self.assertEqual("D", result["state"])
        self.assertFalse(result["access"]["connected"])
        catalog = {row["id"]: row for row in result["access"]["catalog"]}
        self.assertFalse(catalog["opencode-go"]["connected"])

    def test_reported_provider_connects_and_its_models_become_usable(self):
        """Anmeldemeldung allein (kein Datensatz) → F, Modelle nutzbar."""
        model = "opencode-go/test-model"
        result = self.state(
            auth_list=lambda *a, **k: AuthResult(["opencode-go"]),
            vault_entries=lambda *a, **k: [dict(self.ENTRY)],
            vault_selected=lambda *a, **k: dict(self.ENTRY),
            models_state=lambda *a, **k: _models_state(
                [model], {model: _detail(anbieter="opencode-go")}),
        )

        self.assertEqual("F", result["state"])
        self.assertTrue(result["access"]["connected"])
        self.assertIsNone(result["access"]["check"])
        rows = {row["id"]: row for row in result["models"]}
        self.assertTrue(rows[model]["usable"])

    def test_matching_failed_check_discards_even_a_reported_provider(self):
        """GH-373 bleibt: passender ``rejected``-Datensatz trennt trotz Meldung."""
        result = self._state(["opencode-go"], _check_record(
            "rejected", name="opencode-go", provider="opencode-go",
            reason="auth_error"))

        self.assertEqual("D", result["state"])
        self.assertFalse(result["access"]["connected"])
        self.assertEqual("rejected", result["access"]["check"]["result"])


class OAuthProvidersTest(OpencodeFixture):
    """GH-419-Folge: OAuth-Abzeichen nur für echte OAuth-Anmeldungen.

    ``opencode auth list --format json`` meldet je Verbindung eine
    Methode: ``oauth`` für eine echte Anmeldung, ``key`` für einen
    hinterlegten Schlüssel (auch für Vibe-registrierte). Das Auth-Dict
    führt daraus ``oauth_providers``; die Zeilen der Zugriffssicht lesen
    ihr ``oauth``-Flag nur daraus. Unbekannte Methode (Klartext) gilt
    nie als OAuth.
    """

    MIXED_JSON = json.dumps([
        {"id": "opencode", "name": "OpenCode", "connections": [
            {"type": "credential", "id": "cred-oauth-1",
             "label": "sign-in", "method": "oauth"},
            {"type": "credential", "id": "cred-vibe-1",
             "label": "vibe", "method": "key"},
        ]},
        {"id": "opencode-go", "name": "OpenCode Go", "connections": [
            {"type": "credential", "id": "cred-vibe-2",
             "label": "vibe", "method": "key"},
        ]},
    ])

    @staticmethod
    def _auth_default(output, code=0):
        return vibe_setup_opencode._auth_list_default(
            {"run_command": lambda argv, timeout=None, **kw: (code, output)})

    def test_auth_list_json_derives_oauth_providers_by_connection_method(self):
        """Gemischte Methoden: nur der Anbieter mit OAuth-Verbindung zählt.

        Erwartung: ``providers`` bleibt in Bedeutung und Reihenfolge
        unverändert; ``oauth_providers`` enthält ausschließlich
        ``opencode`` (OAuth- *und* Key-Verbindung), nicht ``opencode-go``
        (nur Key).
        """
        result = self._auth_default(self.MIXED_JSON)

        self.assertEqual(["opencode", "opencode-go"], result["providers"])
        self.assertEqual(["opencode"], result.get("oauth_providers"))

    def test_auth_list_json_without_connections_yields_no_oauth_providers(self):
        """Alte/vereinfachte JSON-Form ohne Verbindungen: kein OAuth.

        Erwartung: Der Anbieter wird wie bisher gelesen, aber ohne
        belegte ``method: oauth``-Verbindung ist er nicht OAuth.
        """
        result = self._auth_default('[{"provider":"opencode"}]')

        self.assertEqual(["opencode"], result["providers"])
        self.assertEqual([], result.get("oauth_providers"))

    def test_plain_text_auth_output_yields_no_oauth_providers(self):
        """Klartext-Fallback: Anbieter wie bisher, OAuth unbekannt → leer.

        Erwartung: ``_parse_auth_output`` liefert die Anbieter in der
        bisherigen Reihenfolge und das Auth-Dict trägt eine leere
        ``oauth_providers``-Liste – eine unbekannte Methode wird nie als
        OAuth-Anmeldung gemeldet.
        """
        result = self._auth_default("opencode\nanthropic\n")

        self.assertEqual(["opencode", "anthropic"], result["providers"])
        self.assertEqual([], result.get("oauth_providers"))
        self.assertEqual(
            ["opencode", "anthropic"],
            vibe_setup_opencode._parse_auth_output("opencode\nanthropic\n"))

    def test_vibe_key_provider_is_connected_but_not_oauth(self):
        """Vibe-Key (Method ``key``): verbunden, aber kein OAuth-Abzeichen.

        Vorbedingung: Die Anmeldeliste meldet ``opencode-go`` nur mit
        Key-Verbindung. Erwartung: Zustand F und Zeile ``connected``,
        aber ``oauth`` falsch – der gemeldete Fehlgriff war das
        „Über OpenCode angemeldet“-Abzeichen für einen Tresorschlüssel.
        """
        result = self.state(
            auth_list=lambda *a, **k: {
                "providers": ["opencode-go"], "oauth_providers": [],
                "output": "", "error": ""},
            vault_entries=lambda *a, **k: [{
                "id": "key-1", "name": "opencode-go",
                "provider": "opencode-go", "masked": "sk-***"}],
            vault_selected=lambda *a, **k: {
                "name": "opencode-go", "provider": "opencode-go"},
        )

        self.assertEqual("F", result["state"])
        rows = {row["id"]: row for row in result["access"]["providers"]}
        self.assertTrue(rows["opencode-go"]["connected"])
        self.assertFalse(rows["opencode-go"]["oauth"])

    def test_oauth_providers_reach_access_view_rows(self):
        """Direktvertrag: Zeilen-``oauth`` folgt ``oauth_providers``."""
        view = vibe_setup_opencode._access_view(
            {"providers": ["opencode", "opencode-go"],
             "oauth_providers": ["opencode"], "error": ""},
            {"available": False, "selected": None, "entries": [], "error": ""},
            {"models": []},
            {"providers": [], "source": "embedded"},
        )

        rows = {row["id"]: row for row in view["providers"]}
        self.assertTrue(rows["opencode"]["connected"])
        self.assertTrue(rows["opencode"]["oauth"])
        self.assertTrue(rows["opencode-go"]["connected"])
        self.assertFalse(rows["opencode-go"]["oauth"])

    def test_missing_oauth_providers_key_is_not_oauth_and_does_not_crash(self):
        """Ältere Auth-Dicts ohne den Schlüssel: kein OAuth, kein Fehler."""
        view = vibe_setup_opencode._access_view(
            {"providers": ["opencode-go"], "error": ""},
            {"available": False, "selected": None, "entries": [], "error": ""},
            {"models": []},
            {"providers": [], "source": "embedded"},
        )

        rows = {row["id"]: row for row in view["providers"]}
        self.assertTrue(rows["opencode-go"]["connected"])
        self.assertFalse(rows["opencode-go"]["oauth"])


class KeySyncOnAddSelectTest(OpencodeFixture):
    """GH-419: ``add_key``/``select_key`` synchronisieren und melden ``sync``.

    Der Sync läuft nach dem Speichern/Auswählen im echten, isolierten
    Tresor. Ein Fehlschlag darf die Aktion nicht scheitern lassen, muss
    aber als ``sync: {ok: false, message: ...}`` in der Antwort stehen.
    Das Geheimnis erscheint nie in der Antwort.
    """

    def _sync_recorder(self, result):
        observed = []
        observed_checks = []

        def sync(*args, **kwargs):
            selected = vibe_keys.selected_entry(self.paths.state)
            observed.append(selected["name"] if selected else None)
            record = _read_check_file(self.paths)
            observed_checks.append(record.get("result") if record else None)
            return result

        recorder = Recorder(sync)
        recorder.observed_selected = observed
        recorder.observed_checks = observed_checks
        return recorder

    def _run_with_sync(self, name, body, sync):
        overrides = {
            "vault_key": None, "vault_entries": None, "vault_selected": None,
        }
        for dep_name in KEY_SYNC_DEPS:
            overrides[dep_name] = sync
        with mock.patch.object(vibe_keys, "sync", sync):
            return self.action(name, body, **overrides)

    def test_add_key_syncs_after_selecting_and_reports_sync_ok(self):
        sync = self._sync_recorder((True, "im opencode registriert"))

        result = self._run_with_sync(
            "add_key",
            {"action": "add_key", "provider": "opencode", "secret": SECRET},
            sync,
        )

        self.assertTrue(result["ok"])
        self.assertEqual(1, len(sync.calls))
        self.assertEqual(["opencode"], sync.observed_selected,
                         "Der Sync lief nicht nach der Auswahl des neuen Eintrags")
        self.assertEqual(
            {"ok": True, "message": "im opencode registriert"},
            result.get("sync"),
        )
        self.assertNotIn(SECRET, json.dumps(result, ensure_ascii=False))

    def test_add_key_sync_failure_does_not_fail_the_action(self):
        sync = self._sync_recorder((False, "Store nicht erreichbar"))

        result = self._run_with_sync(
            "add_key",
            {"action": "add_key", "provider": "opencode", "secret": SECRET},
            sync,
        )

        self.assertTrue(result["ok"])
        self.assertEqual("add_key", result["action"])
        self.assertEqual(
            {"ok": False, "message": "Store nicht erreichbar"},
            result.get("sync"),
        )
        # Der Schlüssel bleibt gespeichert und ausgewählt.
        self.assertEqual(
            "opencode", vibe_keys.selected_entry(self.paths.state)["name"])
        self.assertNotIn(SECRET, json.dumps(result, ensure_ascii=False))

    def test_select_key_syncs_after_selecting_and_reports_sync(self):
        vibe_keys.add_entry(self.paths.state, "opencode", "opencode", SECRET)
        cases = (
            ((True, "im opencode registriert"), True, "im opencode registriert"),
            ((False, "Store nicht erreichbar"), False, "Store nicht erreichbar"),
        )
        for sync_result, expected_ok, expected_message in cases:
            with self.subTest(sync_ok=expected_ok):
                sync = self._sync_recorder(sync_result)
                result = self._run_with_sync(
                    "select_key",
                    {"action": "select_key", "name": "opencode"},
                    sync,
                )
                self.assertTrue(result["ok"])
                self.assertEqual("select_key", result["action"])
                self.assertEqual(1, len(sync.calls))
                self.assertEqual(["opencode"], sync.observed_selected)
                self.assertEqual(
                    {"ok": expected_ok, "message": expected_message},
                    result.get("sync"),
                )
                self.assertNotIn(SECRET, json.dumps(result, ensure_ascii=False))

    def test_add_and_select_write_pending_before_the_sync(self):
        """GH-496: Der ``pending``-Stand steht schon, wenn der Sync läuft.

        Vorbedingung: ein alter terminaler Datensatz (``rejected`` bzw.
        ``ok``) in ``key_check.json``. Aktion: ``add_key`` bzw.
        ``select_key`` mit aufgezeichnetem Sync. Erwartung: Der Sync sieht
        bereits ``pending`` (ein Poll während des Syncs darf den Schlüssel
        nie als verbunden oder mit altem Urteil zeigen), und der
        geschriebene Datensatz bleibt ``pending`` für den neuen Eintrag.
        Fehlerfall: pending wird erst nach dem Sync geschrieben oder das
        alte Prüfergebnis überlebt die Auswahl.
        """
        sync = self._sync_recorder((True, "im opencode registriert"))
        _write_check_file(self.paths, _check_record("rejected"))
        result = self._run_with_sync(
            "add_key",
            {"action": "add_key", "provider": "opencode", "secret": SECRET},
            sync,
        )
        self.assertTrue(result["ok"])
        self.assertEqual(
            ["pending"], sync.observed_checks,
            "add_key synchronisierte, bevor pending geschrieben war")
        stored = _read_check_file(self.paths)
        self.assertEqual("pending", stored["result"])
        self.assertEqual("opencode", stored["name"])
        self.assertEqual("opencode", stored["provider"])

        sync = self._sync_recorder((True, "im opencode registriert"))
        _write_check_file(self.paths, _check_record("ok"))
        result = self._run_with_sync(
            "select_key",
            {"action": "select_key", "name": "opencode"},
            sync,
        )
        self.assertTrue(result["ok"])
        self.assertEqual(
            ["pending"], sync.observed_checks,
            "select_key synchronisierte, bevor pending geschrieben war")
        stored = _read_check_file(self.paths)
        self.assertEqual("pending", stored["result"])
        self.assertEqual("opencode", stored["name"])
        self.assertEqual("opencode", stored["provider"])


class ModelsRefreshAfterSyncTest(OpencodeFixture):
    """GH-419 Runde 5: Nach erfolgreichem Key-Sync die Modellliste auffrischen.

    ``vibe_models.models_state()`` liefert einen vorhandenen Cache
    (``models-cache.json``) unbedingt; auf einer frischen Installation
    wurde er geschrieben, bevor OpenCode den Schlüssel kannte, enthält
    also noch keinen Modell des neuen Anbieters. Ohne Refresh nach dem
    Sync liest ``check_key`` weiter den veralteten Cache und endet mit
    ``unchecked``/``no_model``. Erwartung: Bei ``sync.ok`` läuft die
    injizierte Abhängigkeit ``models_refresh`` (Default
    ``vibe_models.models_refresh`` neben ``models_state`` in
    ``_resolve_deps``) – in ``check_key`` vor der Modellauswahl, in
    ``add_key``/``select_key`` nach dem Sync. Ohne Sync-Erfolg kein
    Refresh; ein werfender Refresh beendet die Aktion nicht.
    """

    def _recorders(self, events, sync_result=(True, "ok"), refresh_error=None):
        """Sync-, Refresh- und Lauf-Attrappen mit gemeinsamer Ereignisliste."""
        def sync(*args, **kwargs):
            events.append("sync")
            return sync_result

        def refresh(*args, **kwargs):
            events.append("refresh")
            if refresh_error is not None:
                raise refresh_error
            return {"ok": True}

        def run(*args, **kwargs):
            events.append("run")
            return (0, "OK\n")

        return Recorder(sync), Recorder(refresh), Recorder(run)

    def _run_check_key(self, sync, refresh, **overrides):
        """``check_key`` mit verrammeltem Sync und gepatchtem Refresh-Default."""
        with mock.patch.object(vibe_keys, "sync", sync), \
                mock.patch.object(vibe_models, "models_refresh", refresh):
            return self.action(
                "check_key", {"action": "check_key", "consent": True}, **overrides
            )

    def _check_key_overrides(self, run, sync, refresh, models_state):
        """Tresor-/Sync-/Refresh-Attrappen für ``check_key``."""
        overrides = self.key_check_overrides(run, sync)
        overrides.update({
            "models_refresh": refresh,
            "models_state": models_state,
            "auth_list": lambda *a, **k: AuthResult(["opencode"]),
            "selected_model": lambda *a, **k: SelectedModel(FREE_MODEL, "coder"),
        })
        return overrides

    def test_check_key_refreshes_models_after_sync_before_picking_a_model(self):
        """Deadlock der frischen Installation: Cache ohne Anbieter → ``ok``.

        Vorbedingung: Die Modellliste enthält den Anbieter des
        Tresoreintrags erst nach dem Refresh (der Cache wurde vor der
        Registrierung geschrieben). Erwartung: Reihenfolge sync →
        refresh → run, der Lauf nutzt das Modell des Schlüssel-Anbieters
        und die Prüfung endet als ``ok`` statt ``unchecked``/``no_model``.
        Fehlerfall: Die Prüfung liest den veralteten Cache und verwirft
        den Anbieter weiter.
        """
        self.select_real_entry()
        events = []
        sync, refresh, run = self._recorders(events)

        def models_state_after_refresh(*args, **kwargs):
            if refresh.calls:
                return _models_state(
                    [FREE_MODEL], {FREE_MODEL: _detail(preis="frei")})
            return _models_state(
                [FOREIGN_MODEL], {FOREIGN_MODEL: _detail(anbieter="openai")})

        overrides = self._check_key_overrides(
            run, sync, refresh, models_state_after_refresh)
        result = self._run_check_key(sync, refresh, **overrides)

        self.assertEqual(["sync", "refresh", "run"], events)
        self.assertEqual(1, len(refresh.calls))
        self.assertEqual("ok", result["check"]["result"])
        self.assertEqual("", result["check"]["reason"])
        self.assertEqual(1, len(run.calls))
        argv = list(run.calls[0][0][0])
        self.assertEqual(FREE_MODEL, argv[argv.index("--model") + 1])
        stored = _read_check_file(self.paths)
        self.assertEqual("ok", stored["result"])
        self.assertNotIn(SECRET, json.dumps(result, ensure_ascii=False))

    def test_check_key_does_not_refresh_models_when_the_sync_fails(self):
        """Sync-Fehler → kein Refresh, kein Lauf, ``unchecked`` wie bisher."""
        self.select_real_entry()
        events = []
        sync, refresh, run = self._recorders(
            events, sync_result=(False, "sync boom"))
        overrides = self._check_key_overrides(
            run, sync, refresh,
            lambda *a, **k: _models_state(
                [FREE_MODEL], {FREE_MODEL: _detail(preis="frei")}),
        )

        result = self._run_check_key(sync, refresh, **overrides)

        self.assertEqual(["sync"], events)
        self.assertEqual([], refresh.calls)
        self.assertEqual([], run.calls)
        self.assertEqual("unchecked", result["check"]["result"])
        self.assertIn("sync", result["check"]["reason"].lower())

    def test_check_key_still_succeeds_when_models_refresh_raises(self):
        """Werfender Refresh → Aktion läuft weiter und prüft normal."""
        self.select_real_entry()
        events = []
        sync, refresh, run = self._recorders(
            events, refresh_error=RuntimeError("refresh boom"))
        overrides = self._check_key_overrides(
            run, sync, refresh,
            lambda *a, **k: _models_state(
                [FREE_MODEL], {FREE_MODEL: _detail(preis="frei")}),
        )

        result = self._run_check_key(sync, refresh, **overrides)

        self.assertEqual(["sync", "refresh", "run"], events)
        self.assertTrue(result["ok"])
        self.assertEqual("ok", result["check"]["result"])

    def test_check_key_default_models_refresh_wiring_uses_vibe_models(self):
        """Ohne injizierte ``models_refresh``-Abhängigkeit: Default-Seam.

        Erwartung: Mit nur gepatchtem ``vibe_models.models_refresh``
        (kein Eintrag in den Deps) läuft der Refresh zwischen Sync und
        Lauf; der produktive Default darf nie echt laufen.
        """
        self.select_real_entry()
        events = []
        sync, refresh, run = self._recorders(events)
        overrides = self._check_key_overrides(
            run, sync, refresh,
            lambda *a, **k: _models_state(
                [FREE_MODEL], {FREE_MODEL: _detail(preis="frei")}),
        )
        overrides["models_refresh"] = None  # entfernt die Attrappe aus _deps

        result = self._run_check_key(sync, refresh, **overrides)

        self.assertEqual(["sync", "refresh", "run"], events)
        self.assertEqual(1, len(refresh.calls))
        self.assertEqual("ok", result["check"]["result"])

    def _run_add_or_select(self, name, body, sync, refresh):
        """``add_key``/``select_key`` gegen den echten, isolierten Tresor."""
        overrides = {
            "vault_key": None, "vault_entries": None, "vault_selected": None,
            "models_refresh": refresh,
        }
        for dep_name in KEY_SYNC_DEPS:
            overrides[dep_name] = sync
        with mock.patch.object(vibe_keys, "sync", sync), \
                mock.patch.object(vibe_models, "models_refresh", refresh):
            return self.action(name, body, **overrides)

    def test_add_key_refreshes_models_after_a_successful_sync(self):
        """``add_key``: Refresh nach Sync, Antwort bleibt Schlank-Erfolg."""
        events = []
        sync, refresh, _run = self._recorders(events)

        result = self._run_add_or_select(
            "add_key",
            {"action": "add_key", "provider": "opencode", "secret": SECRET},
            sync, refresh,
        )

        self.assertTrue(result["ok"])
        self.assertEqual("add_key", result["action"])
        self.assertEqual(["sync", "refresh"], events)
        self.assertEqual(1, len(refresh.calls))
        self.assertEqual({"ok": True, "message": "ok"}, result.get("sync"))
        self.assertNotIn(SECRET, json.dumps(result, ensure_ascii=False))

    def test_select_key_refreshes_models_after_a_successful_sync(self):
        """``select_key``: Refresh nach Sync, Antwort bleibt Schlank-Erfolg."""
        vibe_keys.add_entry(self.paths.state, "opencode", "opencode", SECRET)
        events = []
        sync, refresh, _run = self._recorders(events)

        result = self._run_add_or_select(
            "select_key",
            {"action": "select_key", "name": "opencode"},
            sync, refresh,
        )

        self.assertTrue(result["ok"])
        self.assertEqual("select_key", result["action"])
        self.assertEqual(["sync", "refresh"], events)
        self.assertEqual(1, len(refresh.calls))
        self.assertEqual({"ok": True, "message": "ok"}, result.get("sync"))
        self.assertNotIn(SECRET, json.dumps(result, ensure_ascii=False))

    def test_add_and_select_key_do_not_refresh_models_when_the_sync_fails(self):
        """Sync-Fehler bei ``add_key``/``select_key`` → kein Refresh."""
        cases = (
            ("add_key",
             {"action": "add_key", "provider": "opencode", "secret": SECRET}),
            ("select_key",
             {"action": "select_key", "name": "opencode"}),
        )
        for name, body in cases:
            with self.subTest(action=name):
                events = []
                sync, refresh, _run = self._recorders(
                    events, sync_result=(False, "Store nicht erreichbar"))
                result = self._run_add_or_select(name, body, sync, refresh)
                self.assertTrue(result["ok"], name)
                self.assertEqual(name, result["action"])
                self.assertEqual(["sync"], events, name)
                self.assertEqual([], refresh.calls, name)
                self.assertEqual(
                    {"ok": False, "message": "Store nicht erreichbar"},
                    result.get("sync"), name)

    def test_add_and_select_key_still_succeed_when_models_refresh_raises(self):
        """Werfender Refresh → ``add_key``/``select_key`` bleiben Erfolg."""
        cases = (
            ("add_key",
             {"action": "add_key", "provider": "opencode", "secret": SECRET}),
            ("select_key",
             {"action": "select_key", "name": "opencode"}),
        )
        for name, body in cases:
            with self.subTest(action=name):
                events = []
                sync, refresh, _run = self._recorders(
                    events, refresh_error=RuntimeError("refresh boom"))
                result = self._run_add_or_select(name, body, sync, refresh)
                self.assertTrue(result["ok"], name)
                self.assertEqual(name, result["action"])
                self.assertEqual(["sync", "refresh"], events, name)
                self.assertEqual(1, len(refresh.calls), name)
                self.assertEqual(
                    {"ok": True, "message": "ok"}, result.get("sync"), name)
                self.assertNotIn(
                    SECRET, json.dumps(result, ensure_ascii=False))


class PendingInvalidationTest(OpencodeFixture):
    """``add_key``/``select_key`` setzen den Datensatz auf ``pending`` zurück."""

    def test_add_key_overwrites_an_ok_record_with_pending(self):
        """Vorbedingung: gespeicherte ``ok``-Prüfung für denselben Anbieter.

        Aktion: ``add_key`` gegen den echten isolierten Tresor. Erwartung:
        Die Datei trägt jetzt ``pending`` für den neuen Eintrag (ohne
        Secret), und der Zustand zeigt den Anbieter als nicht verbunden
        (D) mit ``access.check.result == pending``.
        """
        _write_check_file(self.paths, _check_record("ok"))

        result = self.action(
            "add_key",
            {"action": "add_key", "provider": "opencode", "secret": SECRET},
            vault_key=None, vault_entries=None, vault_selected=None,
        )

        self.assertTrue(result["ok"])
        stored = _read_check_file(self.paths)
        self.assertEqual("pending", stored["result"])
        self.assertEqual("opencode", stored["name"])
        self.assertEqual("opencode", stored["provider"])
        self.assertNotIn(SECRET, json.dumps(stored, ensure_ascii=False))

        fresh = self.state(
            vault_key=None, vault_entries=None, vault_selected=None,
            auth_list=lambda *a, **k: AuthResult([]),
        )
        self.assertEqual("D", fresh["state"])
        self.assertFalse(fresh["access"]["connected"])
        self.assertEqual("pending", fresh["access"]["check"]["result"])

    def test_select_key_overwrites_an_ok_record_with_pending(self):
        """Jede Auswahl invalidiert die frühere Prüfung – auch dieselbe.

        Aktion: ``select_key`` auf einen anderen Eintrag und danach erneut
        auf denselben Eintrag. Erwartung: In beiden Fällen steht in der
        Datei ``pending`` mit Name und Anbieter des nun gewählten
        Eintrags.
        """
        vibe_keys.add_entry(self.paths.state, "opencode", "opencode", SECRET)
        vibe_keys.add_entry(self.paths.state, "other-key", "anthropic", SECRET)
        vibe_keys.select_entry(self.paths.state, "opencode")
        real_vault = {
            "vault_key": None, "vault_entries": None, "vault_selected": None,
        }

        _write_check_file(self.paths, _check_record("ok"))
        self.action(
            "select_key", {"action": "select_key", "name": "other-key"}, **real_vault
        )
        stored = _read_check_file(self.paths)
        self.assertEqual("pending", stored["result"])
        self.assertEqual("other-key", stored["name"])
        self.assertEqual("anthropic", stored["provider"])

        _write_check_file(
            self.paths,
            _check_record("ok", name="other-key", provider="anthropic"),
        )
        self.action(
            "select_key", {"action": "select_key", "name": "other-key"}, **real_vault
        )
        stored = _read_check_file(self.paths)
        self.assertEqual("pending", stored["result"])
        self.assertEqual("other-key", stored["name"])
        self.assertEqual("anthropic", stored["provider"])


class ProviderCatalogTest(OpencodeFixture):
    """Anbieter-Katalog: Merge aus OpenCode-Cache und eingebettetem Fallback.

    Der models.dev-Cache wird unter beiden vom Vertrag genannten Pfaden im
    temporären Profil angelegt (``$HOME/.cache`` und ``$XDG_CACHE_HOME``). Es
    gibt keinen Netz- oder Modellaufruf: der Katalog ist eine JSON-Attrappe.
    """

    CACHE = {
        "opencode": {"name": "OpenCode Katalogname"},
        "anthropic": {"name": "Anthropic"},
        "openai": {"name": "OpenAI"},
        "opencode-go": {"name": "OpenCode Go"},
    }

    def cache_paths(self):
        return (
            self.root / "home" / ".cache" / "opencode" / "models.json",
            self.root / "xdg-cache" / "opencode" / "models.json",
        )

    def write_cache(self, providers=None):
        content = json.dumps(
            self.CACHE if providers is None else providers, ensure_ascii=False
        )
        for path in self.cache_paths():
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(content, encoding="utf-8")

    def clear_cache(self):
        for path in self.cache_paths():
            path.unlink(missing_ok=True)

    def catalog_environment(self):
        return {
            "HOME": str(self.root / "home"),
            "XDG_CACHE_HOME": str(self.root / "xdg-cache"),
        }

    def catalog_state(self, **overrides):
        """Zustand mit dem temporären HOME/XDG-Profil für den Katalog-Leser."""
        with mock.patch.dict(os.environ, self.catalog_environment()):
            return self.state(**overrides)

    def catalog_action(self, name, body, **overrides):
        with mock.patch.dict(os.environ, self.catalog_environment()):
            return self.action(name, body, **overrides)

    def test_catalog_merges_opencode_cache_and_keeps_display_names(self):
        """Vorbedingung: models.dev-Cache mit vier Anbietern im temporären Profil.

        Aktion: Zustand berechnen. Erwartung: ``access.catalog`` enthält den
        Harness und alle Cache-Anbieter mit ``id``, ``name``, ``doc`` und
        ``connected``; die Namen stammen aus dem Katalog und werden nicht
        übersetzt. Fehlerfall: ein harter Name „OpenCode Zen“ oder eine leere
        Katalogliste.
        """
        self.write_cache()

        result = self.catalog_state()
        catalog = result["access"]["catalog"]
        by_id = {row["id"]: row for row in catalog}

        self.assertEqual("opencode", result["access"]["catalog_source"])
        self.assertTrue(
            {"opencode", "anthropic", "openai", "opencode-go"} <= set(by_id),
            "Der Katalog enthält nicht alle Cache-Anbieter: " + repr(sorted(by_id)),
        )
        for row in catalog:
            self.assertTrue(
                {"id", "name", "doc", "connected"} <= set(row),
                "Katalogeintrag fehlt ein Vertragsfeld: " + repr(row),
            )
            self.assertTrue(row["name"], "Leerer Anzeigename: " + repr(row))
        self.assertEqual("Anthropic", by_id["anthropic"]["name"])
        self.assertEqual("OpenCode Katalogname", by_id["opencode"]["name"])
        self.assertNotIn("OpenCode Zen", json.dumps(catalog, ensure_ascii=False))

    def test_catalog_uses_embedded_fallback_without_a_cache(self):
        """Vorbedingung: kein models.dev-Cache im temporären Profil.

        Aktion: Zustand berechnen. Erwartung: ``catalog_source`` ist
        ``embedded``; der Katalog bietet den Harness und mehrere Anbieter,
        darunter ``opencode-go`` mit dem Namen „OpenCode Go“. Fehlerfall: nur
        ein Anbieter oder ein hartkodierter Name „OpenCode Zen“.
        """
        self.clear_cache()

        result = self.catalog_state()
        catalog = result["access"]["catalog"]
        by_id = {row["id"]: row for row in catalog}

        self.assertEqual("embedded", result["access"]["catalog_source"])
        self.assertIn("opencode", by_id)
        self.assertGreaterEqual(
            len(by_id), 3, "Der eingebettete Katalog bietet zu wenig Anbieter"
        )
        self.assertIn("opencode-go", by_id)
        self.assertEqual("OpenCode Go", by_id["opencode-go"]["name"])
        self.assertTrue(
            str(by_id["opencode-go"]["doc"]).startswith("https://"),
            "Der Doku-Link des Fallback-Anbieters fehlt",
        )
        self.assertNotIn("OpenCode Zen", json.dumps(catalog, ensure_ascii=False))

    def test_unreadable_cache_falls_back_without_an_error(self):
        """Vorbedingung: die Cache-Datei enthält ungültiges JSON.

        Aktion: Zustand berechnen. Erwartung: kein Fehler, Zustand D,
        ``catalog_source`` ``embedded`` und der Harness bleibt im Katalog.
        Fehlerfall: der Erststart bricht wegen einer beschädigten Datei ab.
        """
        for path in self.cache_paths():
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("{kein json", encoding="utf-8")

        result = self.catalog_state()

        self.assertEqual("D", result["state"])
        self.assertEqual("embedded", result["access"]["catalog_source"])
        self.assertIn("opencode", {
            row["id"] for row in result["access"]["catalog"]
        })

    def test_catalog_deduplicates_and_orders_connected_providers_first(self):
        """Vorbedingung: Cache mit vier Anbietern, zwei davon angemeldet.

        Aktion: Zustand berechnen. Erwartung: jede ID genau einmal, alle
        verbundenen Anbieter vor den nicht verbundenen, der Harness bleibt
        enthalten. Fehlerfall: doppelte IDs oder ein nicht verbundener
        Anbieter vor einem verbundenen.
        """
        self.write_cache()
        result = self.catalog_state(
            auth_list=lambda *a, **k: AuthResult(["openai", "anthropic"]),
        )
        catalog = result["access"]["catalog"]
        ids = [row["id"] for row in catalog]
        connected_indices = [
            index for index, row in enumerate(catalog) if row["connected"]
        ]

        self.assertEqual(
            len(ids), len(set(ids)), "Doppelte Katalog-IDs: " + repr(ids)
        )
        self.assertEqual(
            {"openai", "anthropic"},
            {row["id"] for row in catalog if row["connected"]},
        )
        self.assertTrue(connected_indices)
        self.assertLess(
            max(connected_indices),
            min(index for index in range(len(catalog)) if index not in connected_indices),
            "Ein nicht verbundener Anbieter steht vor einem verbundenen",
        )
        self.assertIn("opencode", ids)

    def test_add_key_accepts_a_provider_only_known_from_the_catalog(self):
        """Vorbedingung: ``anthropic`` steht nur im Cache, nicht in der Anmeldung.

        Aktion: ``add_key`` für ``anthropic`` gegen den isolierten Tresor.
        Erwartung: der Schlüssel wird gespeichert und ausgewählt, ohne die
        Live-Modellliste zu lesen; das Geheimnis erscheint nicht in der
        Antwort. Fehlerfall: ``invalid_provider``, weil die Prüfung weiter nur
        ``access.providers`` kennt, oder ein Modelllistenaufruf trotz
        Katalogtreffer.
        """
        self.write_cache({"anthropic": {"name": "Anthropic"}})
        before = self.catalog_state()
        self.assertNotIn(
            "anthropic", {row["id"] for row in before["access"]["providers"]}
        )
        self.assertIn(
            "anthropic", {row["id"] for row in before["access"]["catalog"]}
        )
        models = Recorder(
            _models_state([FREE_MODEL], {FREE_MODEL: _detail(preis="frei")})
        )

        result = self.catalog_action(
            "add_key",
            {"action": "add_key", "provider": "anthropic", "secret": SECRET},
            models_state=models,
            vault_key=None, vault_entries=None, vault_selected=None,
        )

        self.assertTrue(result["ok"])
        self.assertEqual(
            "anthropic", vibe_keys.selected_entry(self.paths.state)["name"]
        )
        self.assertNotIn(SECRET, json.dumps(result, ensure_ascii=False))
        self.assertEqual(
            [], models.calls,
            "Ein Katalog-Anbieter löst einen Modelllistenaufruf aus")

    def test_catalog_provider_secret_is_absent_from_the_get_state(self):
        """Vorbedingung: Schlüssel für einen Katalog-Anbieter gespeichert.

        Aktion: ``state()`` nach ``add_key``. Erwartung: das Geheimnis steht
        weder im GET-Teil der Antwort noch im Katalog. Fehlerfall: ein
        durchgereichtes Secret in ``access`` oder einer Meldung.
        """
        self.write_cache({"anthropic": {"name": "Anthropic"}})
        self.catalog_action(
            "add_key",
            {"action": "add_key", "provider": "anthropic", "secret": SECRET},
            vault_key=None, vault_entries=None, vault_selected=None,
        )

        state = self.catalog_state(
            vault_key=None, vault_entries=None, vault_selected=None
        )

        self.assertEqual("anthropic", state["vault"]["selected"]["name"])
        self.assertNotIn(SECRET, json.dumps(state, ensure_ascii=False, default=str))

    def test_catalog_drops_non_https_doc_from_the_cache(self):
        """Vorbedingung: Cache mit einem ``javascript:``-Link und einem https-Link.

        Aktion: Zustand berechnen. Erwartung: beide Anbieter erscheinen im
        Katalog; der unsichere Link wird auf ``""`` reduziert und taucht
        nirgends in der Antwort auf, der https-Link bleibt erhalten.
        Fehlerfall: eine ausführbare URL als Doku-Link im Katalog.
        """
        self.write_cache({
            "evil-provider": {"name": "Evil", "doc": "javascript:alert(1)"},
            "anthropic": {
                "name": "Anthropic",
                "doc": "https://docs.anthropic.com/en/docs/about-claude/models",
            },
        })

        result = self.catalog_state()
        by_id = {row["id"]: row for row in result["access"]["catalog"]}

        self.assertIn("evil-provider", by_id)
        self.assertEqual("", by_id["evil-provider"]["doc"])
        self.assertEqual(
            "https://docs.anthropic.com/en/docs/about-claude/models",
            by_id["anthropic"]["doc"],
        )
        self.assertNotIn(
            "javascript:", json.dumps(result, ensure_ascii=False, default=str)
        )

    def test_unknown_provider_is_rejected_even_with_a_populated_catalog(self):
        """Vorbedingung: gefüllter Katalog, aber unbekannte Provider-ID.

        Aktion: ``add_key`` mit ``unknown-provider-xyz``. Erwartung:
        ``invalid_provider`` und kein Tresoreintrag. Fehlerfall: die
        Katalogerweiterung lässt beliebige IDs zu.
        """
        self.write_cache()

        with self.assertRaises(Exception) as caught:
            self.catalog_action(
                "add_key",
                {"action": "add_key", "provider": "unknown-provider-xyz",
                 "secret": SECRET},
            )

        self.assertEqual("invalid_provider", _error_code(caught.exception))
        self.assertIsNone(vibe_keys.selected_entry(self.paths.state))


class SecretTest(OpencodeFixture):
    """Ein Platzhalter-Geheimnis darf in keiner Antwort auftauchen."""

    def test_secret_is_absent_from_every_action_result_and_message(self):
        """Vorbedingung: Platzhalter-Geheimnis im POST-Body von ``add_key``.

        Aktion: mehrere Aktionen nacheinander. Erwartung: das Geheimnis
        erscheint in keiner Antwort und keiner Meldung. Originalausgaben
        von Werkzeugen werden absichtlich nicht mit Geheimnissen gefüllt:
        der Vertrag verlangt ihre unveränderte Rückgabe.
        """
        auth_output = '[{"provider":"opencode"}]'
        run = Recorder((0, "OK"))
        actions = [
            ("add_key", {"action": "add_key", "provider": "opencode",
                         "secret": SECRET}),
            ("select_key", {"action": "select_key", "name": "opencode"}),
            ("check_key", {"action": "check_key", "consent": True}),
            ("test_auth", {"action": "test_auth"}),
            ("test_request", {"action": "test_request", "consent": True}),
        ]
        for name, body in actions:
            with self.subTest(action=name):
                deps = self.model_deps(SelectedModel(FREE_MODEL, "coder"))
                deps.update({
                    "auth_list": lambda *a, **k: AuthResult(["opencode"], output=auth_output),
                    "run_command": run,
                    # Echter isolierter Tresor statt Attrappe: Die Prüfung
                    # und das Pending-Schreiben lösen die Auswahl über den
                    # Tresor auf; die Attrappen-Auswahl (None) passte nur,
                    # solange keine Aktion sie brauchte.
                    "vault_key": None,
                    "vault_entries": None,
                    "vault_selected": None,
                    "install": Recorder({"harness": "opencode", "code": 0,
                                         "output": "added 1 package",
                                         "probe": _probe()}),
                })
                result = self.action(name, body, **deps)
                self.assertNotIn(
                    SECRET,
                    json.dumps(result, ensure_ascii=False, default=str),
                    "Geheimnis in der Antwort von " + name,
                )
                self.assertNotIn(SECRET, str(result.get("message", "")))


class DefaultApplyModelTest(OpencodeFixture):
    """Echte Standardwirkung von ``select_model`` ohne vorhandene Agenten."""

    @staticmethod
    def frontmatter_value(text, key):
        """Wert eines Frontmatter-Felds aus einer Agentendatei lesen."""
        frontmatter = text.split("---", 2)[1] if text.count("---") >= 2 else ""
        match = re.search(r"^\s*" + re.escape(key) + r"\s*:\s*(\S+)", frontmatter, re.M)
        return match.group(1) if match else ""

    def isolated_current(self):
        """``vibe_paths.current()`` auf denselben temporären Ordner lenken.

        ``_apply_model_default`` und ``_selected_model_default`` greifen über
        ``vibe_paths.current()`` auf Agentendateien zu. Ohne diese Umleitung
        würden die Standardagenten in die laufende Instanz geschrieben.
        """
        return env_support.isolated_process_environment(
            VIBE=str(self.root),
            VIBE_INSTALL=str(self.root / "_toolchain"),
            VIBE_RUNTIME=str(self.root / "_logs"),
            VIBE_STATE=str(self.root / "_toolchain"),
            VIBE_DATA=str(self.root / "_data"),
            VIBE_AGENTS_DIR=str(self.paths.agents_dir),
            VIBE_CONFIG_FILE=str(
                self.root / "home" / ".config" / "vibe" / "config.json"
            ),
            HOME=str(self.root / "home"),
        )

    def _model_deps(self):
        """Attrappen wie im Primärfall, ohne injizierte Modellschreibfunktion."""
        return {
            "probe": lambda *a, **k: _probe(),
            "auth_list": lambda *a, **k: AuthResult(["opencode"]),
            "models_state": lambda *a, **k: _models_state(
                [FREE_MODEL], {FREE_MODEL: _detail(preis="frei")}
            ),
            # Wie in _deps: kein echter npm-Aufruf über die Standard-
            # Abhängigkeit, wenn der rohe Dict die _deps-Defaults umgeht.
            "npm_prefix": lambda *a, **k: None,
        }

    def _run_select_model(self, extra=None):
        """Wählt das freie Modell mit der echten Standardwirkung aus."""
        body = {"action": "select_model", "model": FREE_MODEL}
        if extra:
            body.update(extra)
        with self.isolated_current():
            return vibe_setup_opencode.action(
                "select_model",
                body,
                paths=self.paths, deps=self._model_deps(),
            )

    # -- Helfer für vorhandene globale Agenten mit altem Modell ------------

    OLD_MODEL = "opencode/old-test"

    def _write_global_agent(self, name, model=None, prompt=None):
        """Legt eine globale Agentendatei mit dem alten Modell an."""
        agents = Path(self.paths.agents_dir)
        agents.mkdir(parents=True, exist_ok=True)
        path = agents / (name + ".md")
        path.write_text(
            vibe_agents.agent_template(
                "Agent " + name,
                mode="primary" if name == "coder" else "subagent",
                model=model or self.OLD_MODEL,
                perm="voll" if name in ("coder", "tester") else "lesen",
                prompt=prompt or ("Eigener Prompt für " + name + "."),
            ),
            encoding="utf-8",
        )
        return path

    def _set_roll(self, rollen):
        """Schreibt die Rollenzuordnung in die isolierte profiles.json."""
        target = Path(self.paths.profiles_file)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(
            json.dumps({"rollen": dict(rollen)}, ensure_ascii=False),
            encoding="utf-8",
        )

    def _global_agent_model(self, name):
        """Modellwert aus der Frontmatter einer globalen Agentendatei."""
        text = (Path(self.paths.agents_dir) / (name + ".md")).read_text(
            encoding="utf-8"
        )
        return self.frontmatter_value(text, "model")

    @staticmethod
    def _deviating_names(result):
        """Namen der noch abweichenden Agenten aus der Antwort lesen.

        Vertrag: der Schlüssel heißt exakt ``deviating_agents`` und die
        Einträge sind Agentennamen als Zeichenketten — genau so liest
        die Setup-Oberfläche sie. Alternativschlüssel oder Dict-Einträge
        würden die Anzeige leer machen und sind deshalb keine gültige
        Antwort.
        """
        if "deviating_agents" not in result:
            raise AssertionError(
                "Antwort ohne ``deviating_agents``: " + repr(sorted(result))
            )
        rows = result.get("deviating_agents")
        if not isinstance(rows, list) or not all(
            isinstance(row, str) for row in rows
        ):
            raise AssertionError(
                "``deviating_agents`` muss eine Liste von Namen sein: "
                + repr(rows)
            )
        return {row for row in rows if row}

    def _rollen(self):
        """Rollenzuordnung aus der isolierten profiles.json lesen."""
        target = Path(self.paths.profiles_file)
        if not target.exists():
            return {}
        return json.loads(target.read_text(encoding="utf-8")).get("rollen", {})

    def _default_team(self):
        """Das Standardteam aus der isolierten teams.json lesen."""
        target = Path(self.paths.state) / "teams.json"
        document = json.loads(target.read_text(encoding="utf-8"))
        for team in document.get("teams", []):
            if team.get("name") == vibe_teams.DEFAULT_TEAM:
                return team
        self.fail("Kein Standardteam in teams.json: " + repr(document))

    def test_select_model_creates_coder_tester_and_reviewer_with_roles_and_team(self):
        """Vorbedingung: leeres Profil, keine Standardagentendateien.

        Aktion: ``select_model`` mit der echten Standardfunktion (kein
        ``apply_model`` injiziert). Erwartung: coder, tester und reviewer
        werden mit dem gewählten Modell angelegt; coder und tester erhalten
        ``edit`` und ``shell`` mit ``allow``, der reviewer mit ``deny``;
        profiles.json trägt die drei Rollen und teams.json ein
        Standardteam mit den drei Agenten. Fehlerfall: stilles Überspringen
        der Dateien, fehlende Rollen oder vertauschte Rechte.
        """
        agents = Path(self.paths.agents_dir)
        self.assertFalse((agents / "coder.md").exists())
        self.assertFalse((agents / "tester.md").exists())
        self.assertFalse((agents / "reviewer.md").exists())
        deps = {
            "probe": lambda *a, **k: _probe(),
            "auth_list": lambda *a, **k: AuthResult(["opencode"]),
            "models_state": lambda *a, **k: _models_state(
                [FREE_MODEL], {FREE_MODEL: _detail(preis="frei")}
            ),
            # Wie in _deps: kein echter npm-Aufruf über die Standard-
            # Abhängigkeit, wenn der rohe Dict die _deps-Defaults umgeht.
            "npm_prefix": lambda *a, **k: None,
        }

        with self.isolated_current():
            result = vibe_setup_opencode.action(
                "select_model",
                {"action": "select_model", "model": FREE_MODEL},
                paths=self.paths, deps=deps,
            )
            coder = (agents / "coder.md").read_text(encoding="utf-8")
            tester = (agents / "tester.md").read_text(encoding="utf-8")
            reviewer = (agents / "reviewer.md").read_text(encoding="utf-8")
            after = vibe_setup_opencode.state(paths=self.paths, deps=deps)

        self.assertEqual({"coder", "reviewer", "tester"}, set(result["updated"]))
        self.assertEqual(
            set(), self._deviating_names(result),
            "Nach dem Anlegen aller Standardagenten darf keiner abweichen",
        )
        self.assertNotIn("state", result)
        self.assertEqual("F", after["state"])
        for name, text in (
            ("coder", coder), ("tester", tester), ("reviewer", reviewer)
        ):
            self.assertIn("model: " + FREE_MODEL, text, name + " trägt kein Modell")
        self.assertEqual(
            "primary", self.frontmatter_value(coder, "mode"),
            "Der Coder muss primary sein, damit er Aufgaben ausführen kann",
        )
        self.assertEqual(
            "subagent", self.frontmatter_value(tester, "mode"),
            "Der Tester bleibt ein schreibender Subagent",
        )
        self.assertEqual(
            "subagent", self.frontmatter_value(reviewer, "mode"),
            "Der Reviewer bleibt ein lesender Subagent",
        )
        for action in ("edit", "shell"):
            for name, text, effect in (
                ("coder", coder, "allow"),
                ("tester", tester, "allow"),
                ("reviewer", reviewer, "deny"),
            ):
                rule = re.search(
                    r"- action: " + action
                    + r"\s*\n\s*resource:\s*\"\*\"\s*\n\s*effect:\s*" + effect,
                    text,
                )
                self.assertIsNotNone(
                    rule, "%s muss %s mit %s erhalten" % (name, action, effect))

        rollen = self._rollen()
        self.assertEqual("coder", rollen.get("coder"))
        self.assertEqual("tester", rollen.get("tester"))
        self.assertEqual("reviewer", rollen.get("reviewer"))

        team_names = [entry.get("name") for entry in self._default_team()["agents"]]
        self.assertTrue(
            {"coder", "tester", "reviewer"} <= set(team_names),
            "Das Standardteam enthält nicht alle Rollenagenten: "
            + repr(team_names),
        )
        self.assertEqual(
            len(team_names), len(set(team_names)),
            "Das Standardteam enthält doppelte Einträge: " + repr(team_names),
        )

    def test_repeated_model_selection_keeps_custom_prompt_roles_and_team(self):
        """Vorbedingung: Standardagenten aus einer ersten Modellwahl sind
        vorhanden; der Tester trägt einen eigenen Prompt-Zusatz.

        Aktion: dieselbe Modellwahl erneut ausführen. Erwartung: der
        Prompt-Zusatz bleibt, die Rollen bleiben und das Standardteam
        behält seine Mitglieder ohne Duplikate; die zweite Antwort meldet
        exakt ``updated == []``, weil keine Agentendatei und kein
        Team-Modell mehr geändert wird. Fehlerfall: erneutes
        Anlegen überschreibt den eigenen Prompt oder verdoppelt Einträge,
        oder die Erfolgszählung meldet unveränderte Agenten als aktualisiert.
        """
        agents = Path(self.paths.agents_dir)
        self._run_select_model()
        tester_path = agents / "tester.md"
        tester_path.write_text(
            tester_path.read_text(encoding="utf-8")
            + "\nEigene Tester-Anweisung: zuerst die Tests lesen.\n",
            encoding="utf-8",
        )
        rollen_before = self._rollen()
        team_before = [entry.get("name") for entry in self._default_team()["agents"]]

        second = self._run_select_model()

        self.assertEqual(
            [], second["updated"],
            "Erneute Wahl desselben Modells darf keinen Agenten als "
            "aktualisiert melden: " + repr(second.get("updated")),
        )
        self.assertEqual(set(), self._deviating_names(second))

        self.assertIn(
            "Eigene Tester-Anweisung: zuerst die Tests lesen.",
            tester_path.read_text(encoding="utf-8"),
        )
        rollen_after = self._rollen()
        for name in ("coder", "tester", "reviewer"):
            self.assertEqual(rollen_before.get(name), rollen_after.get(name), name)
        team_after = [entry.get("name") for entry in self._default_team()["agents"]]
        self.assertEqual(team_before, team_after)
        self.assertEqual(len(team_after), len(set(team_after)))

    def test_model_selection_preserves_custom_agents_and_vibe_holder_but_updates_its_team_model(self):
        """Vorbedingung: eigene coder-/tester-/reviewer-Dateien ohne Rolle,
        ein Vibe-Agent mit der Rolle ``vibe`` und ein Standardteam nur mit
        ihm samt Modellüberschreibung; alle Dateien tragen bereits das
        gewählte Modell.

        Aktion: ``select_model`` mit der echten Standardwirkung.
        Erwartung: alle Agentendateien bleiben unverändert, die drei
        Standardagenten erhalten ihre Rollen, der Vibe-Inhaber und seine
        Rolle bleiben unangetastet und das Team wächst nur anhängend.
        Der Modelleintrag des Vibe-Inhabers im Standardteam wird wie bei
        den übrigen Standard-/Rollenagenten auf das gewählte Modell
        gesetzt, statt eine abweichende Überschreibung still weiterlaufen
        zu lassen. Fehlerfall: Überschreiben eigener Dateien, Entfernen
        von Team-Einträgen oder ein weiter abweichendes Teammodell.
        """
        agents = Path(self.paths.agents_dir)
        agents.mkdir(parents=True, exist_ok=True)
        specs = {
            "coder": ("primary", "voll", "Eigener Coder-Prompt."),
            "tester": ("subagent", "voll", "Eigener Tester-Prompt."),
            "reviewer": ("subagent", "lesen", "Eigener Reviewer-Prompt."),
            "vibe-one": ("primary", "voll", "Eigener Vibe-Prompt."),
        }
        paths = {}
        for name, (mode, perm, prompt) in specs.items():
            path = agents / (name + ".md")
            path.write_text(
                vibe_agents.agent_template(
                    "Eigener Agent " + name,
                    mode=mode, model=FREE_MODEL, perm=perm, prompt=prompt,
                ),
                encoding="utf-8",
            )
            paths[name] = path
        before = {name: path.read_bytes() for name, path in paths.items()}

        state_dir = Path(self.paths.state)
        state_dir.mkdir(parents=True, exist_ok=True)
        Path(self.paths.profiles_file).write_text(
            json.dumps({"rollen": {"vibe-one": "vibe"}}, ensure_ascii=False),
            encoding="utf-8",
        )
        vibe_teams.save(
            self.paths.state,
            [{
                "name": "default",
                "agents": [{"name": "vibe-one", "model": "opencode/custom-override"}],
                "opencode": {
                    "general": {"enabled": False, "model": ""},
                    "explore": {"enabled": False, "model": ""},
                },
            }],
        )

        result = self._run_select_model()

        for name, path in paths.items():
            self.assertEqual(
                before[name], path.read_bytes(),
                "Die eigene Agentendatei wurde verändert: " + name,
            )
        self.assertEqual(
            set(), self._deviating_names(result),
            "Kein Agent darf nach der Wahl noch abweichen",
        )
        rollen = self._rollen()
        self.assertEqual("coder", rollen.get("coder"))
        self.assertEqual("tester", rollen.get("tester"))
        self.assertEqual("reviewer", rollen.get("reviewer"))
        self.assertEqual("vibe", rollen.get("vibe-one"))
        self.assertEqual(
            ["vibe-one"],
            [name for name, role in rollen.items() if role == "vibe"],
        )

        team = self._default_team()
        team_names = [entry.get("name") for entry in team["agents"]]
        self.assertEqual("vibe-one", team_names[0])
        self.assertTrue(
            {"vibe-one", "coder", "tester", "reviewer"} <= set(team_names),
            "Das Standardteam ist nicht angewachsen: " + repr(team_names),
        )
        self.assertEqual(len(team_names), len(set(team_names)))
        overrides = {
            entry.get("name"): entry.get("model") for entry in team["agents"]
        }
        self.assertEqual(
            FREE_MODEL, overrides.get("vibe-one"),
            "Der Vibe-Inhaber muss im Standardteam das gewählte Modell "
            "erhalten statt der alten Überschreibung",
        )

    def test_select_model_updates_existing_tester_vibe_and_role_agents_and_reports_remaining_deviation(self):
        """Vorbedingung: coder, tester, reviewer, ein Vibe-Rollenagent und
        je ein Coder-/Reviewer-Rollenagent tragen ein altes Modell; ein
        rollenloser globaler Agent trägt ebenfalls das alte Modell, ein
        weiterer bereits das neue.

        Aktion: ``select_model`` mit der echten Standardwirkung.
        Erwartung: Standard-, Vibe- und Rollenagenten erhalten das neue
        Modell; der rollenlose Agent bleibt unverändert und wird als
        einziger noch abweichender globaler Agent gemeldet.
        Fehlerfall: tester oder der Vibe-Agent laufen still mit dem
        alten Modell weiter, oder ein rollenloser Agent wird ohne
        ausdrückliche Anforderung umgeschrieben.
        """
        for name in (
            "coder", "tester", "reviewer", "vibe-one", "my-coder",
            "my-reviewer", "lonely",
        ):
            self._write_global_agent(name)
        self._write_global_agent("ready-agent", model=FREE_MODEL)
        self._set_roll({
            "vibe-one": "vibe", "my-coder": "coder", "my-reviewer": "reviewer",
        })

        result = self._run_select_model()

        for name in (
            "coder", "tester", "reviewer", "vibe-one", "my-coder",
            "my-reviewer",
        ):
            self.assertEqual(
                FREE_MODEL, self._global_agent_model(name),
                name + " trägt nach der Wahl noch das alte Modell",
            )
        self.assertEqual(
            self.OLD_MODEL, self._global_agent_model("lonely"),
            "Ein rollenloser Agent darf nicht ohne Anforderung umgeschrieben werden",
        )
        self.assertEqual(FREE_MODEL, self._global_agent_model("ready-agent"))
        self.assertTrue(
            {"coder", "tester", "reviewer", "vibe-one", "my-coder",
             "my-reviewer"} <= set(result.get("updated") or []),
            "Die Antwort meldet nicht alle aktualisierten Agenten: "
            + repr(result.get("updated")),
        )
        self.assertEqual(
            {"lonely"}, self._deviating_names(result),
            "Nur der unveränderte rollenlose Agent darf abweichen",
        )

    def test_select_model_reports_no_deviation_when_every_global_agent_matches(self):
        """Vorbedingung: nur Standard- und Vibe-Rollenagenten mit altem
        Modell existieren.

        Aktion: ``select_model``. Erwartung: alle erhalten das neue
        Modell und die Antwort meldet keine abweichenden Agenten.
        Fehlerfall: ein leerer oder fehlender Abweichlerhinweis lässt
        einen weiter alten Agenten unsichtbar.
        """
        for name in ("coder", "tester", "reviewer", "vibe-one"):
            self._write_global_agent(name)
        self._set_roll({"vibe-one": "vibe"})

        result = self._run_select_model()

        for name in ("coder", "tester", "reviewer", "vibe-one"):
            self.assertEqual(FREE_MODEL, self._global_agent_model(name), name)
        self.assertEqual(set(), self._deviating_names(result))

    def test_select_model_with_all_flag_updates_the_deviating_global_agents(self):
        """Vorbedingung: Standardagenten und ein rollenloser globaler
        Agent tragen ein altes Modell; eine erste Wahl ohne ``all``
        meldet den rollenlosen Agenten als abweichend.

        Aktion: ``select_model`` mit ``all: true`` für dasselbe Modell.
        Erwartung: auch der abweichende Agent erhält das Modell und die
        Antwort meldet exakt nur ihn als aktualisiert (``["lonely"]``),
        nicht die bereits umgestellten coder/tester/reviewer; keine
        Abweichung mehr. Fehlerfall: die Ein-Klick-Aktualisierung aller
        Agenten fehlt, schreibt ein anderes Modell oder zählt unveränderte
        verwaltete Agenten als aktualisiert mit.
        """
        for name in ("coder", "tester", "reviewer", "lonely"):
            self._write_global_agent(name)
        self._set_roll({})

        first = self._run_select_model()
        self.assertEqual({"lonely"}, self._deviating_names(first))
        self.assertEqual(self.OLD_MODEL, self._global_agent_model("lonely"))

        result = self._run_select_model(extra={"all": True})

        self.assertEqual(FREE_MODEL, self._global_agent_model("lonely"))
        self.assertEqual(
            ["lonely"], result.get("updated"),
            "Apply-all mit einem Abweichler muss exakt nur diesen Agenten "
            "als aktualisiert melden: " + repr(result.get("updated")),
        )
        self.assertEqual(set(), self._deviating_names(result))

    def test_select_model_updates_a_role_assigned_custom_tester(self):
        """Vorbedingung: Standardagenten mit altem Modell und ein eigener
        Agent ``my-tester`` mit altem Modell, dem in ``profiles.json`` die
        Rolle ``tester`` zugeordnet ist.

        Aktion: ``select_model`` mit der echten Standardwirkung.
        Erwartung: auch ``my-tester`` erhält das gewählte Modell und wird
        in ``updated`` gemeldet; die Laufauflösung über die Rolle
        ``tester`` darf keinen Agenten mit altem Modell zurücklassen.
        Fehlerfall: nur die Dateinamen coder/tester/reviewer werden
        umgestellt und ein rollenzugewiesener Custom-Tester läuft still
        mit dem alten Modell weiter.
        """
        for name in ("coder", "tester", "reviewer", "my-tester"):
            self._write_global_agent(name)
        self._set_roll({"my-tester": "tester"})

        result = self._run_select_model()

        self.assertEqual(FREE_MODEL, self._global_agent_model("my-tester"))
        self.assertIn(
            "my-tester", result.get("updated") or [],
            "Die Antwort meldet den rollenzugewiesenen Tester nicht: "
            + repr(result.get("updated")),
        )


# ===========================================================================
# Leichte Modellwarnung ohne die volle Zustandsmaschine
# ===========================================================================
class ModelWarningTest(OpencodeFixture):
    """``model_warning`` liest nur den Modellsnapshot und die Anmeldung.

    Vertrag: kein ``state()`` (keine Probe, kein Tresor, kein Katalog,
    keine Schlüsselprüfung, kein Live-Modelllisting), fail-open mit
    ``""`` und unverändertem Meldungstext. Die injizierten ``deps``
    ersetzen die Anmeldeliste und den Modellstand, sodass kein echter
    Subprozess läuft; zusätzlich liegt derselbe Stand als Cachedatei
    unter den isolierten Pfaden, damit auch der Snapshot-Lesepfad ohne
    Live-Abfrage auskommt.
    """

    def _write_snapshot(self, models_state):
        target = Path(self.paths.models_cache_file)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(
            json.dumps(models_state, ensure_ascii=False), encoding="utf-8"
        )
        return target

    def _warning_deps(self, models_state, providers):
        spies = {
            "probe": Recorder(_probe()),
            "harness_selection": Recorder({"selected": "opencode", "error": ""}),
            "vault_key": Recorder(b"v" * 32),
            "vault_entries": Recorder([]),
            "vault_selected": Recorder(None),
            "provider_catalog": Recorder({"providers": [], "source": "embedded"}),
            "selected_model": Recorder(None),
        }
        deps = _deps(
            auth_list=lambda *a, **k: AuthResult(list(providers)),
            models_state=lambda *a, **k: {
                key: (list(value) if isinstance(value, list) else dict(value)
                      if isinstance(value, dict) else value)
                for key, value in models_state.items()
            },
            run_command=Recorder((0, '[{"provider":"opencode"}]')),
            **spies,
        )
        return deps, spies

    def _assert_heavy_sources_unused(self, spies, run_command_spy=None):
        for name, spy in spies.items():
            self.assertEqual([], spy.calls, name + " darf nicht aufgerufen werden")
        if run_command_spy is not None:
            for args, _kwargs in run_command_spy.calls:
                argv = [str(part) for part in (args[0] if args else [])]
                self.assertNotIn(
                    "models", argv,
                    "Kein Live-Modelllisting über run_command: " + repr(argv),
                )

    def test_model_warning_for_a_removed_model_without_using_state(self):
        """Vorbedingung: Snapshot markiert das Modell als entfernt, der
        Anbieter ist verbunden; ``state`` und alle schweren Quellen sind
        als Spione/ehrliche Fehler verdrahtet.

        Aktion: ``vibe_setup_opencode.model_warning`` mit ``paths`` und
        injizierten ``deps``. Erwartung: exakter Warnungstext mit dem
        Grund ``model_removed``; ``state`` wurde nie aufgerufen.
        Fehlerfall: die Warnung hängt an der vollen Zustandsmaschine
        (Probe-/Auth-/Listing-Kosten pro Laufversuch) oder fehlt.
        """
        info = {REMOVED_MODEL: _detail(status="entfernt")}
        models_state = _models_state([REMOVED_MODEL], info)
        self._write_snapshot(models_state)
        deps, spies = self._warning_deps(models_state, ["opencode"])

        with mock.patch.object(
            vibe_setup_opencode, "state",
            side_effect=AssertionError("state() darf nicht aufgerufen werden"),
        ) as state_spy:
            warning = vibe_setup_opencode.model_warning(
                REMOVED_MODEL, paths=self.paths, deps=deps
            )

        self.assertEqual(
            "Warnung: Modell " + REMOVED_MODEL
            + " ist nicht nutzbar (model_removed).",
            warning,
        )
        state_spy.assert_not_called()
        self._assert_heavy_sources_unused(spies, deps["run_command"])

    def test_model_warning_for_a_disconnected_provider(self):
        """Vorbedingung: Modell im Snapshot vorhanden und aktiv, aber die
        Anmeldeliste nennt seinen Anbieter nicht.

        Aktion: ``model_warning`` mit injizierten ``deps``.
        Erwartung: Warnung mit Grund ``provider_not_connected`` aus
        derselben Reason-Logik wie die Modellliste. Fehlerfall: ein
        Lauf startet mit einem Modell ohne verbundenen Anbieter, ohne
        dass die Warnung das nennt.
        """
        info = {FOREIGN_MODEL: _detail(anbieter="openai", status="aktiv")}
        models_state = _models_state([FOREIGN_MODEL], info)
        self._write_snapshot(models_state)
        deps, spies = self._warning_deps(models_state, [])

        with mock.patch.object(
            vibe_setup_opencode, "state",
            side_effect=AssertionError("state() darf nicht aufgerufen werden"),
        ) as state_spy:
            warning = vibe_setup_opencode.model_warning(
                FOREIGN_MODEL, paths=self.paths, deps=deps
            )

        self.assertEqual(
            "Warnung: Modell " + FOREIGN_MODEL
            + " ist nicht nutzbar (provider_not_connected).",
            warning,
        )
        state_spy.assert_not_called()
        self._assert_heavy_sources_unused(spies, deps["run_command"])

    def test_model_warning_stays_empty_for_usable_unknown_and_empty_models(self):
        """Vorbedingung: Snapshot mit einem nutzbaren Modell, Anbieter
        verbunden.

        Aktion: ``model_warning`` für das nutzbare Modell, ein unbekanntes
        Modell, ``""``, Leerraum und ``None``. Erwartung: immer ``""``
        (fail-open). Fehlerfall: eine Warnung ohne Befund oder ein
        Abbruch bei fehlendem Modell.
        """
        info = {FREE_MODEL: _detail(preis="frei", status="aktiv")}
        models_state = _models_state([FREE_MODEL], info)
        self._write_snapshot(models_state)
        deps, _spies = self._warning_deps(models_state, ["opencode"])

        for model in (FREE_MODEL, "opencode/gibt-es-nicht", "", "   ", None):
            with self.subTest(model=model):
                self.assertEqual(
                    "",
                    vibe_setup_opencode.model_warning(
                        model, paths=self.paths, deps=deps
                    ),
                )

    def test_model_warning_stays_empty_when_the_snapshot_cannot_be_read(self):
        """Vorbedingung: kein Cache-Snapshot unter den isolierten Pfaden
        und der injizierte Modellstand wirft einen Fehler.

        Aktion: ``model_warning`` mit injizierten ``deps``. Erwartung:
        ``""`` statt Ausnahme; ein Lesefehler darf den Laufstart nie
        abbrechen. Fehlerfall: die Warnprüfung wird selbst zum
        Startfehler.
        """
        self.assertFalse(Path(self.paths.models_cache_file).exists())

        def unreadable(*args, **kwargs):
            raise RuntimeError("Modellstand nicht lesbar")

        deps, _spies = self._warning_deps(_models_state(), ["opencode"])
        deps["models_state"] = unreadable

        self.assertEqual(
            "",
            vibe_setup_opencode.model_warning(
                FREE_MODEL, paths=self.paths, deps=deps
            ),
        )

    def test_model_warning_uses_the_persisted_snapshot_when_no_models_state_is_injected(self):
        """Vorbedingung: Der persistierte Modellsnapshot markiert das
        Modell als entfernt, der Anbieter ist verbunden; ``deps``
        enthält nur die Anmeldeliste, keinen ``models_state`` — genau
        so rufen CLI und Läufer die Warnung im Produktionspfad auf.

        Aktion: ``model_warning`` mit ``paths`` und diesen ``deps``.
        Erwartung: Die Warnung kommt aus der Cachedatei
        (``model_removed``) ohne ``state()``; ein danach verdorbener
        oder fehlender Snapshot bleibt fail-open mit ``""``.
        Fehlerfall: Nur der injizierte Pfad funktioniert und der echte
        Laufstart liest den Cache nie — die Warnung fehlt im Alltag.
        """
        info = {REMOVED_MODEL: _detail(status="entfernt")}
        cache = self._write_snapshot(_models_state([REMOVED_MODEL], info))
        deps = {"auth_list": lambda *a, **k: AuthResult(["opencode"])}

        with mock.patch.object(
            vibe_setup_opencode, "state",
            side_effect=AssertionError("state() darf nicht aufgerufen werden"),
        ) as state_spy:
            warning = vibe_setup_opencode.model_warning(
                REMOVED_MODEL, paths=self.paths, deps=deps
            )
            self.assertEqual(
                "Warnung: Modell " + REMOVED_MODEL
                + " ist nicht nutzbar (model_removed).",
                warning,
            )
            cache.write_text("{kaputter Snapshot", encoding="utf-8")
            self.assertEqual(
                "",
                vibe_setup_opencode.model_warning(
                    REMOVED_MODEL, paths=self.paths, deps=deps
                ),
            )
            cache.unlink()
            self.assertEqual(
                "",
                vibe_setup_opencode.model_warning(
                    REMOVED_MODEL, paths=self.paths, deps=deps
                ),
            )
        state_spy.assert_not_called()

    def test_model_warning_lives_in_setup_and_opencode_no_longer_imports_it(self):
        """Vorbedingung: beide Adaptermodule sind importiert.

        Aktion: Vorhandensein und Modulquelle prüfen. Erwartung: die
        Warnung liegt bei ``vibe_setup_opencode``; ``vibe_opencode``
        bietet sie nicht mehr an und importiert ``vibe_setup_opencode``
        auch nicht funktional (kein Importzyklus). Fehlerfall: der
        alte Helfer im versionunabhängigen Adapter ruft weiterhin die
        schwere Einrichtungs-State-Maschine auf.
        """
        self.assertTrue(
            callable(getattr(vibe_setup_opencode, "model_warning", None)),
            "vibe_setup_opencode.model_warning fehlt",
        )
        self.assertFalse(
            hasattr(vibe_opencode, "model_warning"),
            "vibe_opencode.model_warning muss entfallen",
        )
        source = Path(vibe_opencode.__file__).read_text(encoding="utf-8")
        self.assertNotIn("vibe_setup_opencode", source)
        self.assertNotIn("def model_warning", source)


if __name__ == "__main__":
    unittest.main()
