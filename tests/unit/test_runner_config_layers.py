"""Konfiguration laden, zusammenführen und validieren (GH-239).

Aufruf: python3 -m unittest tests.unit.test_runner_config_layers -v

Der Vertrag zerlegt die früheren Großfunktionen ``merge_project_config``,
``_load_settings``, ``_setup_paths`` und ``_setup_environment`` in kleine,
einzeln prüfbare Teile:

* ``read_project_env`` liest die Projekt-Agentenauswahl (``.vibe/agents.json``),
* ``read_global_settings`` liest die Inline-Konfiguration
  (``OPENCODE_CONFIG_CONTENT``, JSONC),
* ``validate_config`` prüft den Projektlayer und liefert ein
  ``ProjectConfigLayer``,
* ``merge_layers`` führt Standard < global < Projekt als reine Funktion
  zusammen (kein Dateisystem, keine Umgebung),
* die vier Altfunktionen bleiben als Fassade erhalten und werden kurz.

Es werden keine Modelle, Server oder Installationen aufgerufen. Die
Teamauflösung selbst ist bereits durch ``tests/unit/test_teams.py``
(``RunnerTeamsTest``) abgedeckt und wird hier nicht dupliziert.
"""

import ast
import builtins
import copy
import dataclasses
import importlib.machinery
import importlib.util
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock
from tests.unit.fixture_support import cleanup_temporary

REPO = Path(__file__).resolve().parents[2]
SRC = REPO / "src"
RUNNER_SOURCE = SRC / "vibe" / "vibe_runner.py"

sys.path.insert(0, str(SRC))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import runner_support as support  # noqa: E402

RUNNER_MODULE = None


def load_runner_module():
    """Lädt ``src/vibe/vibe_runner.py`` als Testunterlage (ohne Installation)."""
    global RUNNER_MODULE
    if RUNNER_MODULE is None:
        loader = importlib.machinery.SourceFileLoader(
            "vibe_runner_config_layers_under_test", str(RUNNER_SOURCE))
        spec = importlib.util.spec_from_loader(loader.name, loader)
        module = importlib.util.module_from_spec(spec)
        sys.modules[loader.name] = module
        loader.exec_module(module)
        RUNNER_MODULE = module
    return RUNNER_MODULE


def _dig(mapping, path):
    value = mapping
    for key in path:
        value = value[key]
    return value


class _BlockedEnviron:
    """Umgebung, deren Zugriff sofort als Vertragsverletzung auffällt."""

    def __getattr__(self, name):
        raise AssertionError(
            "merge_layers darf os.environ.%s nicht verwenden" % name)

    def __getitem__(self, key):
        raise AssertionError(
            "merge_layers darf os.environ[%r] nicht lesen" % key)

    def __contains__(self, key):
        raise AssertionError(
            "merge_layers darf os.environ nicht durchsuchen")

    def get(self, key, default=None):
        raise AssertionError(
            "merge_layers darf os.environ.get(%r) nicht aufrufen" % key)


class ConfigLayerTestCase(unittest.TestCase):
    """Gemeinsame Unterlage: geladenes Läufermodul und Layer-Baufunktion."""

    @classmethod
    def setUpClass(cls):
        cls.module = load_runner_module()

    def layer(self, **overrides):
        values = {
            "models": {},
            "opencode_models": {},
            "opencode_disabled": (),
            "team_disabled": (),
        }
        values.update(overrides)
        return self.module.ProjectConfigLayer(**values)


# ===========================================================================
# Datenmodell
# ===========================================================================


class ProjectConfigLayerContractTest(ConfigLayerTestCase):
    """ProjectConfigLayer ist der ausgetauschte Vertrag zwischen Prüfen/Mergen."""

    def test_required_fields_have_the_documented_defaults(self):
        layer = self.layer()

        self.assertEqual({}, layer.models)
        self.assertEqual({}, layer.opencode_models)
        self.assertEqual((), layer.opencode_disabled)
        self.assertEqual((), layer.team_disabled)
        self.assertEqual("", layer.platform_path)
        self.assertEqual({}, layer.mcp_stubs)

    def test_layer_is_frozen(self):
        layer = self.layer()

        with self.assertRaises(dataclasses.FrozenInstanceError):
            layer.platform_path = "/woanders/AGENTS.md"

    def test_mutable_defaults_are_independent_per_instance(self):
        first = self.layer()
        second = self.layer()

        first.mcp_stubs["server-aus"] = {"type": "local"}

        self.assertEqual({}, second.mcp_stubs)

    def test_layer_carries_project_and_team_values(self):
        layer = self.layer(
            models={"coder": "team/coder"},
            opencode_models={"general": "team/general"},
            opencode_disabled=("explore",),
            team_disabled=("fremd",),
            platform_path="/plattform/AGENTS.md",
            mcp_stubs={"web-aus": {"type": "remote"}},
        )

        self.assertEqual({"coder": "team/coder"}, layer.models)
        self.assertEqual({"general": "team/general"}, layer.opencode_models)
        self.assertEqual(("explore",), layer.opencode_disabled)
        self.assertEqual(("fremd",), layer.team_disabled)
        self.assertEqual("/plattform/AGENTS.md", layer.platform_path)
        self.assertEqual({"web-aus": {"type": "remote"}}, layer.mcp_stubs)


# ===========================================================================
# Reine Zusammenführung: Standard < global < Projekt
# ===========================================================================


class MergeLayersOverlayTest(ConfigLayerTestCase):
    """Konfliktwerte belegen die Reihenfolge der Überlagerung."""

    PLATFORM = "/plattform/AGENTS.md"

    def setUp(self):
        self.defaults = {
            "agent": {
                "coder": {"model": "default/coder", "description": "aus Defaults"},
                "nur-default": {"model": "default/only"},
            },
            "agents": {
                "coder": {"model": "default/coder", "description": "aus Defaults"},
            },
            "instructions": ["/default/AGENTS.md"],
            "mcp": {
                "servers": {
                    "bleibt": {"type": "local", "command": ["echo"]},
                    "abgeschaltet": {"type": "remote", "url": "https://alt.test"},
                }
            },
        }
        self.global_layer = {
            "agent": {
                "coder": {"model": "global/coder", "description": "aus global"},
                "nur-global": {"model": "global/only"},
            },
            "instructions": ["/global/AGENTS.md"],
        }
        self.project = self.layer(
            models={"coder": "projekt/coder", "reviewer": "projekt/reviewer"},
            opencode_models={
                "general": "projekt/general",
                "explore": "projekt/explore",
            },
            team_disabled=("fremd",),
            platform_path=self.PLATFORM,
            mcp_stubs={"abgeschaltet": {"type": "local", "enabled": False}},
        )

    def merge(self):
        return self.module.merge_layers(
            self.defaults, self.global_layer, self.project)

    def test_overlay_conflicts_resolve_to_the_project_layer(self):
        merged = self.merge()
        cases = (
            ("agent.coder.model", ("agent", "coder", "model"), "projekt/coder"),
            ("agents.coder.model", ("agents", "coder", "model"), "projekt/coder"),
            ("agent.reviewer.model", ("agent", "reviewer", "model"), "projekt/reviewer"),
            ("agents.reviewer.model", ("agents", "reviewer", "model"), "projekt/reviewer"),
            ("agent.general.model", ("agent", "general", "model"), "projekt/general"),
            ("agents.general.model", ("agents", "general", "model"), "projekt/general"),
            ("agent.explore.model", ("agent", "explore", "model"), "projekt/explore"),
            ("agents.explore.model", ("agents", "explore", "model"), "projekt/explore"),
            ("agent.nur-global.model", ("agent", "nur-global", "model"), "global/only"),
            ("agents.fremd.disabled", ("agents", "fremd", "disabled"), True),
            (
                "instructions",
                ("instructions",),
                ["/global/AGENTS.md", self.PLATFORM],
            ),
            (
                "mcp.servers.bleibt",
                ("mcp", "servers", "bleibt"),
                {"type": "local", "command": ["echo"]},
            ),
            (
                "mcp.servers.abgeschaltet",
                ("mcp", "servers", "abgeschaltet"),
                {"type": "local", "enabled": False},
            ),
        )
        for name, path, expected in cases:
            with self.subTest(case=name):
                self.assertEqual(expected, _dig(merged, path))

    def test_global_layer_replaces_top_level_default_keys(self):
        merged = self.module.merge_layers(
            {"grenze": {"alt": 1}, "bleibt": {"wert": 1}},
            {"grenze": {"neu": 2}},
            self.layer(),
        )

        self.assertEqual({"neu": 2}, merged["grenze"])
        self.assertEqual({"wert": 1}, merged["bleibt"])

    def test_default_agent_entries_are_replaced_not_merged(self):
        merged = self.merge()

        self.assertNotIn(
            "nur-default", merged["agent"],
            "Ein Top-Level-Layer ersetzt die Standardabbildung vollständig")
        self.assertEqual("aus global", merged["agent"]["coder"]["description"])

    def test_inputs_are_not_mutated(self):
        defaults_before = copy.deepcopy(self.defaults)
        global_before = copy.deepcopy(self.global_layer)
        project_before = copy.deepcopy(self.project)

        merged = self.merge()

        self.assertEqual(defaults_before, self.defaults)
        self.assertEqual(global_before, self.global_layer)
        self.assertEqual(project_before, self.project)

        # Auch eine spätere Änderung am Ergebnis darf die Eingaben nicht treffen.
        merged["agent"]["coder"]["model"] = "nachher/kaputt"
        merged["mcp"]["servers"]["bleibt"]["type"] = "remote"
        merged["instructions"].append("/nachher/AGENTS.md")

        self.assertEqual(
            "default/coder", self.defaults["agent"]["coder"]["model"])
        self.assertEqual(
            "local", self.defaults["mcp"]["servers"]["bleibt"]["type"])
        self.assertEqual(["/default/AGENTS.md"], self.defaults["instructions"])


class MergeLayersStructureTest(ConfigLayerTestCase):
    """Strukturregeln und Fehlertexte der reinen Zusammenführung."""

    def test_models_create_agent_when_neither_map_exists(self):
        merged = self.module.merge_layers(
            {}, {}, self.layer(models={"coder": "projekt/coder"}))

        self.assertEqual("projekt/coder", merged["agent"]["coder"]["model"])
        self.assertNotIn("agents", merged)

    def test_models_do_not_create_agent_when_only_agents_exists(self):
        merged = self.module.merge_layers(
            {"agents": {"coder": {"model": "default/coder"}}},
            {},
            self.layer(models={"coder": "projekt/coder"}),
        )

        self.assertEqual("projekt/coder", merged["agents"]["coder"]["model"])
        self.assertNotIn("agent", merged)

    def test_opencode_models_create_both_agent_maps(self):
        merged = self.module.merge_layers(
            {}, {}, self.layer(opencode_models={"general": "projekt/general"}))

        self.assertEqual("projekt/general", merged["agent"]["general"]["model"])
        self.assertEqual("projekt/general", merged["agents"]["general"]["model"])

    def test_opencode_and_team_disabled_agents_are_marked_in_the_agents_map(self):
        merged = self.module.merge_layers(
            {},
            {},
            self.layer(
                opencode_disabled=("general",),
                team_disabled=("fremd",),
            ),
        )

        self.assertTrue(merged["agents"]["general"]["disabled"])
        self.assertTrue(merged["agents"]["fremd"]["disabled"])
        self.assertNotIn("general", merged.get("agent", {}))

    def test_instructions_default_to_the_platform_path(self):
        merged = self.module.merge_layers(
            {}, {}, self.layer(platform_path="/plattform/AGENTS.md"))

        self.assertEqual(["/plattform/AGENTS.md"], merged["instructions"])

    def test_existing_platform_instruction_is_not_duplicated(self):
        merged = self.module.merge_layers(
            {"instructions": ["/plattform/AGENTS.md", "/weitere/AGENTS.md"]},
            {},
            self.layer(platform_path="/plattform/AGENTS.md"),
        )

        self.assertEqual(
            ["/plattform/AGENTS.md", "/weitere/AGENTS.md"],
            merged["instructions"])

    def test_instructions_of_another_type_are_rejected(self):
        with self.assertRaises(ValueError) as caught:
            self.module.merge_layers(
                {"instructions": "keine Liste"},
                {},
                self.layer(platform_path="/plattform/AGENTS.md"),
            )

        self.assertIn("muss eine Liste sein", str(caught.exception))

    def test_mcp_servers_are_created_when_missing(self):
        stubs = {"web-aus": {"type": "remote", "disabled": True}}

        merged = self.module.merge_layers(
            {}, {}, self.layer(mcp_stubs=stubs))

        self.assertEqual(stubs, merged["mcp"]["servers"])

    def test_structurally_wrong_mcp_maps_are_rejected(self):
        cases = (
            ("mcp", {"mcp": "kein Objekt"}),
            ("mcp.servers", {"mcp": {"servers": ["keine Abbildung"]}}),
        )
        for name, global_layer in cases:
            with self.subTest(case=name):
                with self.assertRaises(ValueError) as caught:
                    self.module.merge_layers(
                        {}, global_layer, self.layer(mcp_stubs={"x": {}}))
                self.assertIn("muss ein Objekt sein", str(caught.exception))

    def test_unchanged_layer_returns_an_independent_defaults_copy(self):
        defaults = {
            "agent": {"coder": {"model": "default/coder"}},
            "instructions": ["/plattform/AGENTS.md"],
        }

        merged = self.module.merge_layers(
            defaults, {}, self.layer(platform_path="/plattform/AGENTS.md"))

        self.assertEqual(defaults, merged)
        self.assertIsNot(defaults, merged)
        self.assertIsNot(defaults["agent"], merged["agent"])
        merged["agent"]["coder"]["model"] = "nachher/kaputt"
        self.assertEqual("default/coder", defaults["agent"]["coder"]["model"])


class MergeLayersPurityTest(ConfigLayerTestCase):
    """``merge_layers`` ist eine reine Funktion ohne Außenweltzugriff."""

    def test_merge_runs_with_blocked_open_environment_and_paths(self):
        def forbidden(*args, **kwargs):
            raise AssertionError(
                "merge_layers darf Dateisystem oder Umgebung nicht nutzen")

        defaults = {"agent": {"coder": {"model": "default/coder"}}}
        project = self.layer(
            models={"coder": "projekt/coder"},
            platform_path="/plattform/AGENTS.md",
            mcp_stubs={"web-aus": {"type": "remote"}},
        )

        with mock.patch.object(builtins, "open", side_effect=forbidden), \
                mock.patch.object(os, "environ", _BlockedEnviron()), \
                mock.patch.object(os, "stat", side_effect=forbidden), \
                mock.patch.object(os, "getenv", side_effect=forbidden), \
                mock.patch.object(os.path, "exists", side_effect=forbidden), \
                mock.patch.object(os.path, "isfile", side_effect=forbidden), \
                mock.patch.object(os.path, "isdir", side_effect=forbidden), \
                mock.patch.object(os.path, "join", side_effect=forbidden):
            merged = self.module.merge_layers(defaults, {}, project)

        self.assertEqual("projekt/coder", merged["agent"]["coder"]["model"])
        self.assertEqual(["/plattform/AGENTS.md"], merged["instructions"])
        self.assertEqual(
            {"web-aus": {"type": "remote"}}, merged["mcp"]["servers"])


# ===========================================================================
# Globale Inline-Konfiguration lesen
# ===========================================================================


class ReadGlobalSettingsTest(ConfigLayerTestCase):
    """``read_global_settings`` liest nur das übergebene Mapping (JSONC)."""

    def test_empty_or_blank_content_is_an_empty_configuration(self):
        for environ in ({}, {"OPENCODE_CONFIG_CONTENT": ""},
                        {"OPENCODE_CONFIG_CONTENT": " \n\t"}):
            with self.subTest(environ=environ):
                self.assertEqual({}, self.module.read_global_settings(environ))

    def test_plain_json_object_is_read(self):
        settings = self.module.read_global_settings(
            {"OPENCODE_CONFIG_CONTENT": '{"agent": {"coder": {"model": "x"}}}'})

        self.assertEqual({"agent": {"coder": {"model": "x"}}}, settings)

    def test_jsonc_with_comments_and_trailing_commas_is_read(self):
        content = """{
          // Zeilenkommentar
          "agent": {"coder": {"model": "global/coder"}},
          /* Blockkommentar */
          "instruktionen": ["/global/AGENTS.md",],
        }"""

        settings = self.module.read_global_settings(
            {"OPENCODE_CONFIG_CONTENT": content})

        self.assertEqual(
            {
                "agent": {"coder": {"model": "global/coder"}},
                "instruktionen": ["/global/AGENTS.md"],
            },
            settings,
        )

    def test_defaults_to_the_process_environment(self):
        with mock.patch.dict(
                os.environ, {"OPENCODE_CONFIG_CONTENT": '{"aus": "umgebung"}'}):
            settings = self.module.read_global_settings()

        self.assertEqual({"aus": "umgebung"}, settings)

    def test_invalid_json_is_rejected(self):
        with self.assertRaises(ValueError) as caught:
            self.module.read_global_settings(
                {"OPENCODE_CONFIG_CONTENT": "{ kaputt"})

        self.assertIn(
            "keine mergefähige Inline-Konfiguration", str(caught.exception))

    def test_non_object_json_is_rejected(self):
        for content in ("[1, 2]", '"text"', "42"):
            with self.subTest(content=content):
                with self.assertRaises(ValueError) as caught:
                    self.module.read_global_settings(
                        {"OPENCODE_CONFIG_CONTENT": content})
                self.assertIn(
                    "muss ein JSON-Objekt sein", str(caught.exception))


# ===========================================================================
# Projekt-Agentenauswahl lesen
# ===========================================================================


class ReadProjectEnvTest(ConfigLayerTestCase):
    """``read_project_env`` liest ``.vibe/agents.json`` als Objekt."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(cleanup_temporary, self.tmp)
        self.root = Path(self.tmp.name)

    def write(self, content):
        path = self.root / "agents.json"
        path.write_text(content, encoding="utf-8")
        return str(path)

    def test_missing_file_returns_an_empty_selection(self):
        self.assertEqual(
            {}, self.module.read_project_env(str(self.root / "fehlt.json")))

    def test_valid_file_returns_the_object(self):
        path = self.write(
            json.dumps({"modelle": {"coder": "team/coder"}, "team": "default"}))

        self.assertEqual(
            {"modelle": {"coder": "team/coder"}, "team": "default"},
            self.module.read_project_env(path),
        )

    def test_invalid_json_is_rejected(self):
        path = self.write("{ kaputt")

        with self.assertRaises(ValueError) as caught:
            self.module.read_project_env(path)

        self.assertIn("kein gültiges JSON", str(caught.exception))

    def test_non_object_json_is_rejected(self):
        path = self.write("[1, 2]")

        with self.assertRaises(ValueError) as caught:
            self.module.read_project_env(path)

        self.assertIn("muss ein JSON-Objekt sein", str(caught.exception))

    def test_project_file_is_strict_json_without_comments(self):
        path = self.write('{\n  // Kommentar\n  "modelle": {}\n}')

        with self.assertRaises(ValueError) as caught:
            self.module.read_project_env(path)

        self.assertIn("kein gültiges JSON", str(caught.exception))


# ===========================================================================
# Projektlayer validieren (Legacy-Zweig ohne Teams)
# ===========================================================================


class ValidateConfigLegacyTest(ConfigLayerTestCase):
    """Ohne konfiguriertes Team prüft ``validate_config`` den Legacy-Layer."""

    def validate(self, project):
        return self.module.validate_config(project)

    def test_valid_models_and_opencode_entries_become_a_layer(self):
        layer = self.validate(
            {
                "modelle": {"coder": "team/coder"},
                "opencode": {
                    "general": {"aktiv": True, "modell": "team/general"},
                    "explore": {"aktiv": False, "modell": ""},
                },
            }
        )

        self.assertEqual({"coder": "team/coder"}, layer.models)
        self.assertEqual({"general": "team/general"}, layer.opencode_models)
        self.assertEqual(("explore",), layer.opencode_disabled)
        self.assertEqual((), layer.team_disabled)
        self.assertEqual("", layer.platform_path)
        self.assertEqual({}, layer.mcp_stubs)

    def test_empty_models_are_skipped(self):
        layer = self.validate({"modelle": {"coder": "   "}})

        self.assertEqual({}, layer.models)

    def test_missing_or_none_opencode_is_allowed(self):
        self.assertEqual({}, self.validate({}).opencode_models)
        self.assertEqual({}, self.validate({"opencode": None}).opencode_models)

    def test_enabled_opencode_agent_without_model_is_not_disabled(self):
        layer = self.validate({"opencode": {"general": {}}})

        self.assertEqual({}, layer.opencode_models)
        self.assertEqual((), layer.opencode_disabled)

    def test_modelle_must_be_an_object(self):
        with self.assertRaises(ValueError) as caught:
            self.validate({"modelle": ["coder"]})

        self.assertIn("'modelle'", str(caught.exception))
        self.assertIn("Objekt", str(caught.exception))

    def test_agent_name_must_be_a_non_empty_string(self):
        for models in ({"": "team/coder"}, {7: "team/coder"}):
            with self.subTest(models=models):
                with self.assertRaises(ValueError) as caught:
                    self.validate({"modelle": models})
                self.assertIn("Agentenname", str(caught.exception))

    def test_model_must_be_a_string(self):
        with self.assertRaises(ValueError) as caught:
            self.validate({"modelle": {"coder": 7}})

        self.assertIn("Zeichenkette", str(caught.exception))

    def test_model_must_not_contain_spaces(self):
        with self.assertRaises(ValueError) as caught:
            self.validate({"modelle": {"coder": "team/co der"}})

        self.assertIn("Leerzeichen", str(caught.exception))

    def test_opencode_must_be_an_object(self):
        with self.assertRaises(ValueError) as caught:
            self.validate({"opencode": ["general"]})

        self.assertIn("'opencode'", str(caught.exception))

    def test_opencode_entry_must_be_an_object(self):
        with self.assertRaises(ValueError) as caught:
            self.validate({"opencode": {"general": "aktiv"}})

        self.assertIn("muss ein Objekt sein", str(caught.exception))

    def test_aktiv_must_be_a_boolean(self):
        for value in ("ja", 1):
            with self.subTest(value=value):
                with self.assertRaises(ValueError) as caught:
                    self.validate({"opencode": {"general": {"aktiv": value}}})
                self.assertIn("'aktiv'", str(caught.exception))

    def test_modell_must_be_a_string(self):
        with self.assertRaises(ValueError) as caught:
            self.validate({"opencode": {"general": {"modell": 7}}})

        self.assertIn("Zeichenkette", str(caught.exception))

    def test_modell_must_not_contain_spaces(self):
        with self.assertRaises(ValueError) as caught:
            self.validate(
                {"opencode": {"general": {"aktiv": True, "modell": "team/general x"}}})

        self.assertIn("Leerzeichen", str(caught.exception))


# ===========================================================================
# Architektur: kleine Fassadenfunktionen und Delegation
# ===========================================================================


class RunnerFunctionSizeTest(ConfigLayerTestCase):
    """Die vier Altfunktionen bleiben kurze Fassaden (<= 60 Zeilen)."""

    TARGETS = (
        "merge_project_config",
        "_load_settings",
        "_setup_paths",
        "_setup_environment",
    )

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        tree = ast.parse(RUNNER_SOURCE.read_text(encoding="utf-8"))
        cls.functions = {
            node.name: node for node in tree.body
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
        }

    def test_target_api_functions_exist(self):
        for name in (
            "read_project_env",
            "read_global_settings",
            "validate_config",
            "merge_layers",
            "prepare_platform_config",
            "prepare_sandbox",
            "prepare_server",
        ):
            with self.subTest(function=name):
                self.assertTrue(
                    hasattr(self.module, name),
                    "%s fehlt im Läufermodul" % name)
                self.assertIn(
                    name, self.functions,
                    "%s ist keine Funktion auf Modulebene" % name)

    def test_reduced_functions_stay_at_most_60_lines(self):
        oversized = []
        for name in self.TARGETS:
            node = self.functions.get(name)
            with self.subTest(function=name):
                self.assertIsNotNone(node, "%s fehlt" % name)
            if node is None:
                continue
            length = node.end_lineno - node.lineno + 1
            if length > 60:
                oversized.append((name, length))
        self.assertEqual(
            [], oversized,
            "Funktionen über 60 Zeilen: %s" % oversized)


class SetupEnvironmentDelegationTest(ConfigLayerTestCase):
    """``_setup_environment`` delegiert an die drei prepare-Funktionen."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(cleanup_temporary, self.tmp)
        self.root = Path(self.tmp.name)
        self.bin_dir = self.root / "bin"
        self.bin_dir.mkdir()
        self.runtime = self.root / "runtime"
        self.runtime.mkdir()
        self.project = self.root / "projekt"
        self.project.mkdir()
        self.config = support.runner_config(
            self.module,
            project=str(self.project),
            bin_dir=str(self.bin_dir),
            runtime=str(self.runtime),
            state_dir=str(self.root / "state"),
            name="proj",
            log=str(self.runtime / "proj.log"),
            verify_log=str(self.runtime / "proj.verify.log"),
            runs_py="",
        )

    def test_the_three_prepare_steps_are_called_in_order(self):
        calls = []
        platform_result = mock.MagicMock(name="platform")
        sandbox_result = mock.MagicMock(name="sandbox")
        server_result = mock.MagicMock(name="server")

        def prepare_platform(config):
            calls.append("platform")
            return platform_result

        def prepare_sandbox(config):
            calls.append("sandbox")
            return sandbox_result

        def prepare_server(config, sandbox_setup):
            calls.append("server")
            self.assertIs(sandbox_result, sandbox_setup)
            return server_result

        with mock.patch.object(
                self.module, "prepare_platform_config",
                side_effect=prepare_platform) as platform_mock, \
                mock.patch.object(
                    self.module, "prepare_sandbox",
                    side_effect=prepare_sandbox) as sandbox_mock, \
                mock.patch.object(
                    self.module, "prepare_server",
                    side_effect=prepare_server) as server_mock:
            self.module._setup_environment(self.config)

        self.assertEqual(["platform", "sandbox", "server"], calls)
        platform_mock.assert_called_once_with(self.config)
        sandbox_mock.assert_called_once()
        server_mock.assert_called_once()


class SetupPathsTest(ConfigLayerTestCase):
    """``_setup_paths`` übernimmt install/runtime/opencode_port aus vibe_paths."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(cleanup_temporary, self.tmp)
        self.root = Path(self.tmp.name)
        self.project = self.root / "projekt"
        self.project.mkdir()
        self.vibe_root = self.root / "vibe"
        self.vibe_root.mkdir()
        self.install = self.root / "toolchain"
        self.install.mkdir()
        self.runtime = self.root / "runtime"
        self.runtime.mkdir()
        self.state = self.root / "state"
        self.state.mkdir()

    def paths(self):
        return self.module.vibe_paths.Paths(
            profile="prod",
            workspace=str(self.vibe_root),
            source=str(SRC),
            install=str(self.install),
            runtime=str(self.runtime),
            state=str(self.state),
            data=str(self.root / "data"),
            code_bin=str(SRC / ".." / "bin"),
            config_file=str(self.state / "config.json"),
            agents_dir=str(self.root / "agents"),
            ui_port=8787,
            opencode_port=4097,
            ui_bind="127.0.0.1",
            container="vibe",
        )

    def test_runtime_install_and_port_come_from_vibe_paths(self):
        paths = self.paths()
        env = {
            "VIBE": str(self.vibe_root),
            "VIBE_LOGNAME": "proj",
            "HOME": str(self.root / "home"),
        }

        with mock.patch.dict(os.environ, env, clear=True), \
                mock.patch.object(
                    self.module.vibe_paths, "current",
                    return_value=paths) as current, \
                mock.patch.object(
                    self.module.tmux, "run_session",
                    return_value="") as run_session:
            config = self.module._setup_paths([str(self.project)])

        self.assertIsNotNone(config)
        current.assert_called_once_with()
        run_session.assert_called_once()
        self.assertEqual(str(self.install), config.install)
        self.assertEqual(str(Path(self.runtime).resolve()), config.runtime)
        self.assertEqual("4097", config.opencode_port)
        self.assertEqual("proj", config.name)
        self.assertEqual(os.path.abspath(str(self.project)), config.project)
        self.assertEqual(
            os.path.join(str(self.install), "verify"), config.verify_dir)
        self.assertEqual(
            os.path.join(str(self.install), "src", "vibe"), config.bin_dir)
        self.assertEqual(
            os.path.join(str(self.install), "src", "vibe", "vibe_runs.py"),
            config.runs_py)
        self.assertEqual(
            os.path.join(str(self.install), "src", "vibe", "vibe_packages.py"),
            config.packages_py)


# ===========================================================================
# Lauf-Einstellungen laden
# ===========================================================================


class LoadSettingsTest(ConfigLayerTestCase):
    """``_load_settings`` liefert hervor bei gültigem Input ein RunConfig."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(cleanup_temporary, self.tmp)
        self.root = Path(self.tmp.name)
        self.project = self.root / "projekt"
        self.project.mkdir()
        self.bin_dir = self.root / "toolchain" / "src" / "vibe"
        self.bin_dir.mkdir(parents=True)
        self.runtime = self.root / "runtime"
        self.runtime.mkdir()
        self.packages_py = self.bin_dir / "vibe_packages.py"
        self.packages_py.write_text("", encoding="utf-8")
        self.config = support.runner_config(
            self.module,
            project=str(self.project),
            install=str(self.root / "toolchain"),
            runtime=str(self.runtime),
            bin_dir=str(self.bin_dir),
            packages_py=str(self.packages_py),
            name="proj",
            log=str(self.runtime / "proj.log"),
            verify_log=str(self.runtime / "proj.verify.log"),
            runs_py="",
        )

    def load(self, argv, environ=None):
        values = {
            "HOME": str(self.root / "home"),
            "PATH": os.environ.get("PATH", ""),
        }
        values.update(environ or {})
        with mock.patch.dict(os.environ, values, clear=True):
            return self.module._load_settings(argv, self.config)

    def test_valid_minimal_input_returns_a_run_config(self):
        config = self.load(["proj", "coder"])

        self.assertIsInstance(config, self.module.RunConfig)
        self.assertEqual("coder", config.agent)
        self.assertEqual("", config.base_model)
        self.assertEqual((), config.base_model_args)
        self.assertEqual("opencode", config.harness)
        self.assertEqual(str(self.root / "toolchain"), config.state_dir)
        self.assertEqual(80, config.max_packages)
        self.assertEqual(2, config.max_retries)
        self.assertEqual(3, config.tries_per_item)
        self.assertEqual("ask", config.gate_override)

    def test_model_argument_is_taken_over(self):
        config = self.load(["proj", "coder", "team/model"])

        self.assertIsInstance(config, self.module.RunConfig)
        self.assertEqual("team/model", config.base_model)
        self.assertEqual(("--model", "team/model"), config.base_model_args)

    def test_missing_agent_returns_none(self):
        self.assertIsNone(self.load(["proj", ""]))
        self.assertIsNone(self.load(["proj"]))

    def test_invalid_agent_name_returns_none(self):
        self.assertIsNone(self.load(["proj", "kein agent"]))

    def test_invalid_model_returns_none(self):
        self.assertIsNone(self.load(["proj", "coder", "kein modell"]))

    def test_invalid_max_packages_returns_none(self):
        self.assertIsNone(
            self.load(["proj", "coder"], {"VIBE_MAX_PACKAGES": "viele"}))


if __name__ == "__main__":
    unittest.main()
