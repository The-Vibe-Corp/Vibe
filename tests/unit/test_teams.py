"""Teams: globaler Teamspeicher, Modellauflösung und Läufer-/Service-Verträge.

Aufruf: python3 -m unittest tests.unit.test_teams -v

Die Fälle leiten sich aus dem GH-226-Vertrag ab (``gh226-contract.md``):

* ``vibe_teams`` hält Teams unter ``<Zustand>/teams.json``; das Team
  ``default`` existiert immer und darf weder gelöscht noch umbenannt werden.
* Modelle werden ausschließlich über Teams aufgelöst:
  Ticket-Team > Projekt-Team > ``default`` > Agentendatei.
* Die festen opencode-Agenten ``general``/``explore`` existieren nur in Teams
  und nur beim Harness ``opencode``.
* ``vibe_agents`` speichert Projekt-Team und den Schalter je Arbeitspaket in
  ``.vibe/agents.json`` (abwärtskompatibel zu Version 3).
* ``vibe_tickets.normalize`` trägt das optionale ``team``-Feld.
* ``vibe_runner.merge_project_config`` setzt die Team-Modelle durch, auch
  gegen eine vorhandene Inline-Konfiguration.
"""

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
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

sys.path.insert(0, str(Path(__file__).resolve().parent))
import runner_support as support  # noqa: E402

from vibe import (  # noqa: E402
    vibe_agents,
    vibe_models,
    vibe_projects,
    vibe_runner,
    vibe_services,
    vibe_storage,
    vibe_teams,
    vibe_tickets,
)


class _ServiceSurface:
    """Modulähnliche Sicht für die Servicefunktionen (ersetzt ``vibe_core``).

    ``vibe_services.teams_info`` und ``project_team_info`` behalten ihren
    ersten Parameter; er muss weiterhin ``agents_all``, ``models_list``,
    ``models_info``, ``models_info_map`` und ``vibe_agent_status`` anbieten.
    Die Attribute werden dynamisch aufgelöst, damit Patches auf
    ``vibe_models`` bzw. ``vibe_agents`` greifen.
    """

    _MODULES = (vibe_agents, vibe_models)

    def __getattr__(self, name):
        for module in self._MODULES:
            try:
                return getattr(module, name)
            except AttributeError:
                continue
        raise AttributeError(name)


SERVICE_SURFACE = _ServiceSurface()

ISOLATED_ENV = (
    "VIBE",
    "VIBE_NO_CONTAINER",
    "HOME",
    "VIBE_STORAGE_LOCK_DIR",
    "VIBE_PROFILE",
    "VIBE_INSTALL",
    "VIBE_RUNTIME",
    "VIBE_STATE",
    "VIBE_DATA",
    "VIBE_AGENTS_DIR",
    "VIBE_CONFIG_FILE",
    "VIBE_CONFIG_DIR",
    "VIBE_UI_PORT",
    "VIBE_OPENCODE_PORT",
    "VIBE_UI_BIND",
    "VIBE_CONTAINER",
    "VIBE_HARNESS",
    "OPENCODE_CONFIG_CONTENT",
    "AGENT",
    "MAX_PACKAGES",
    "VERIFY_QUICK",
    "VERIFY_FULL",
    "SANDBOX",
    "SANDBOX_TOOLS",
)


def _team(name, agents=(), general=None, explore=None):
    """Baut ein Team im Vertragsformat; ``agents`` sind ``(name, model)``."""
    return {
        "name": name,
        "agents": [{"name": agent, "model": model} for agent, model in agents],
        "opencode": {
            "general": dict(general or {"enabled": False, "model": ""}),
            "explore": dict(explore or {"enabled": False, "model": ""}),
        },
    }


def _effective_model(config, agent):
    """Wirksames Modell wie opencode: ``agents`` vor ``agent``."""
    if not isinstance(config, dict):
        return None
    for key in ("agents", "agent"):
        agents = config.get(key)
        if isinstance(agents, dict):
            entry = agents.get(agent)
            if isinstance(entry, dict) and isinstance(entry.get("model"), str):
                return entry["model"]
    return None


def _agent_fields(config, agent):
    fields = {}
    if not isinstance(config, dict):
        return fields
    for key in ("agent", "agents"):
        agents = config.get(key)
        if isinstance(agents, dict):
            entry = agents.get(agent)
            if isinstance(entry, dict):
                fields.update(entry)
    return fields


class TeamsFixture(unittest.TestCase):
    """Temporäre VIBE/HOME/Zustandsumgebung mit einem Projekt."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(cleanup_temporary, self._tmp)
        self.root = Path(self._tmp.name)
        self.home = self.root / "home"
        self.agents = self.home / ".config" / "opencode" / "agents"
        self.agents.mkdir(parents=True)
        self.state = self.root / "_state"
        self.state.mkdir()
        self.runtime = self.root / "_logs"
        self.runtime.mkdir()
        self.install = self.root / "_toolchain"
        self.install.mkdir()
        self.project = self.make_project("proj")

        env = os.environ.copy()
        for key in ISOLATED_ENV:
            env.pop(key, None)
        env.update(
            {
                "VIBE": str(self.root),
                "VIBE_NO_CONTAINER": "1",
                "HOME": str(self.home),
                "VIBE_STATE": str(self.state),
                "VIBE_INSTALL": str(self.install),
                "VIBE_RUNTIME": str(self.runtime),
                "VIBE_AGENTS_DIR": str(self.agents),
                "VIBE_CONFIG_FILE": str(self.home / ".config" / "vibe" / "config.json"),
                "VIBE_STORAGE_LOCK_DIR": str(self.root / "locks"),
            }
        )
        patcher = mock.patch.dict(os.environ, env, clear=True)
        patcher.start()
        self.addCleanup(patcher.stop)
        vibe_projects._pm.clear()
        self.addCleanup(vibe_projects._pm.clear)

        self.team_names = ["coder", "reviewer", "vibe-agent"]
        self.vibe_model = "opencode/vibe-modell"

    # ---------- Aufbau ----------

    def make_project(self, name):
        project = self.root / name
        (project / ".vibe").mkdir(parents=True)
        (project / ".vibe" / "project.env").write_text(
            "TYPE=generic\nAGENT=tester\n", encoding="utf-8"
        )
        return project

    def write_agent(self, name, model="", description=""):
        folder = self.agents
        folder.mkdir(parents=True, exist_ok=True)
        lines = [
            "---",
            "description: " + (description or name),
            "mode: subagent",
        ]
        if model:
            lines.append("model: " + model)
        lines += ["permission:", "  read: allow", "  edit: deny", "---", "", "Prompt."]
        path = folder / (name + ".md")
        path.write_text("\n".join(lines) + "\n", encoding="utf-8")
        return path

    def write_vibe_agent(self, name="vibe-agent", model=None):
        path = self.write_agent(name, model or self.vibe_model, "Vibe-Agent")
        data = vibe_agents.profiles_load()
        roles = dict(data.get("rollen") or {})
        roles[name] = "vibe"
        data["rollen"] = roles
        vibe_agents.profiles_save(data)
        return path

    def store_team(self, team):
        """Schreibt ein Team über die öffentliche Funktion ``save_team``."""
        return vibe_teams.save_team(
            str(self.state), team, self.team_names, vibe_model=self.vibe_model
        )

    def store_teams(self, *teams):
        for team in teams:
            self.store_team(team)

    def teams_path(self):
        return Path(vibe_teams.path(str(self.state)))

    def load_teams(self):
        return vibe_teams.load(str(self.state))

    def write_project_agents(self, **extra):
        data = {"version": 3, "aktiv": [], "modelle": {}}
        data.update(extra)
        path = self.project / ".vibe" / "agents.json"
        path.write_text(
            json.dumps(data, ensure_ascii=False) + "\n", encoding="utf-8"
        )
        return path

    def project_agents_path(self, project="proj"):
        return self.root / project / ".vibe" / "agents.json"

    def write_tickets(self, tickets):
        path = self.root / "proj" / ".vibe" / "tickets.json"
        path.write_text(
            json.dumps({"version": 1, "tickets": tickets}, ensure_ascii=False) + "\n",
            encoding="utf-8",
        )
        return path


# ===========================================================================
# Globaler Teamspeicher
# ===========================================================================


class TeamStoreTest(TeamsFixture):
    def test_path_points_to_teams_json_in_the_state_directory(self):
        self.assertEqual(
            self.teams_path(), self.state / "teams.json"
        )

    def test_missing_file_is_an_empty_document_and_is_not_created(self):
        document = self.load_teams()

        self.assertEqual(document, {"version": 1, "teams": []})
        self.assertFalse(self.teams_path().exists())
        self.assertFalse(vibe_teams.configured(str(self.state)))

    def test_default_team_is_synthesized_from_the_vibe_agent(self):
        self.write_vibe_agent()

        teams = vibe_teams.list_teams(
            str(self.state), self.team_names, vibe_agent_name="vibe-agent"
        )

        self.assertEqual([team["name"] for team in teams], ["default"])
        self.assertEqual(
            teams[0]["agents"], [{"name": "vibe-agent", "model": ""}]
        )
        self.assertFalse(
            self.teams_path().exists(),
            "Das synthetisierte default-Team darf nicht geschrieben werden",
        )

    def test_default_team_without_a_vibe_agent_has_no_agents(self):
        teams = vibe_teams.list_teams(str(self.state), self.team_names)

        self.assertEqual([team["name"] for team in teams], ["default"])
        self.assertEqual(teams[0]["agents"], [])

    def test_stored_teams_are_sorted_with_default_first(self):
        self.write_vibe_agent()
        self.store_teams(
            _team("zeta", [("coder", "")]),
            _team("alpha", [("coder", "")]),
        )

        teams = vibe_teams.list_teams(
            str(self.state), self.team_names, vibe_agent_name="vibe-agent"
        )

        self.assertEqual([team["name"] for team in teams], ["default", "alpha", "zeta"])
        self.assertTrue(vibe_teams.configured(str(self.state)))

    def test_default_team_can_be_edited(self):
        self.write_vibe_agent()
        self.store_teams(_team("default", [("coder", "team/coder")]))

        teams = vibe_teams.list_teams(
            str(self.state), self.team_names, vibe_agent_name="vibe-agent"
        )

        default = teams[0]
        self.assertEqual(default["name"], "default")
        self.assertEqual(default["agents"], [{"name": "coder", "model": "team/coder"}])

    def test_default_team_cannot_be_deleted(self):
        self.write_vibe_agent()
        self.store_teams(_team("default", [("coder", "")]))

        with self.assertRaises(ValueError) as caught:
            vibe_teams.delete_team(str(self.state), "default")

        self.assertTrue(
            "standardteam" in str(caught.exception).lower()
            or "default" in str(caught.exception).lower(),
            "Die Meldung kennzeichnet nicht das Standardteam: "
            + str(caught.exception),
        )
        self.assertEqual(
            [team["name"] for team in vibe_teams.list_teams(str(self.state), self.team_names)],
            ["default"],
        )

    def test_create_and_delete_an_additional_team(self):
        self.write_vibe_agent()
        self.store_teams(_team("default", [("coder", "")]))

        created = vibe_teams.create_team(
            str(self.state),
            "neues-team",
            self.team_names,
            vibe_agent_name="vibe-agent",
        )
        self.assertEqual(created["name"], "neues-team")
        self.assertEqual(
            created["agents"],
            [{"name": "vibe-agent", "model": ""}],
            "Ein neues Team startet mit dem Vibe-Agenten",
        )
        names = [
            team["name"]
            for team in vibe_teams.list_teams(str(self.state), self.team_names)
        ]
        self.assertEqual(names, ["default", "neues-team"])

        vibe_teams.delete_team(str(self.state), "neues-team")

        names = [
            team["name"]
            for team in vibe_teams.list_teams(str(self.state), self.team_names)
        ]
        self.assertEqual(names, ["default"])

    def test_create_without_a_vibe_agent_raises_and_writes_nothing(self):
        with self.assertRaises(ValueError):
            vibe_teams.create_team(
                str(self.state), "neues-team", self.team_names
            )

        self.assertFalse(self.teams_path().exists())
        self.assertEqual(
            [team["name"] for team in vibe_teams.list_teams(str(self.state), self.team_names)],
            ["default"],
            "Ohne Vibe-Agent entsteht kein gespeichertes Team",
        )

    def test_create_rejects_default_and_duplicate_names(self):
        self.write_vibe_agent()
        self.store_teams(_team("default", [("coder", "")]), _team("doppelt", [("coder", "")]))

        with self.assertRaises(ValueError):
            vibe_teams.create_team(str(self.state), "default", self.team_names)
        with self.assertRaises(ValueError):
            vibe_teams.create_team(str(self.state), "doppelt", self.team_names)

    def test_save_writes_a_versioned_document_and_load_returns_it(self):
        self.write_vibe_agent()

        written = vibe_teams.save(
            str(self.state), [_team("default", [("coder", "team/coder")])]
        )

        self.assertEqual(written["version"], 1)
        document = json.loads(self.teams_path().read_text(encoding="utf-8"))
        self.assertEqual(document["version"], 1)
        self.assertEqual(document["teams"][0]["name"], "default")
        self.assertEqual(
            vibe_teams.load(str(self.state))["teams"][0]["agents"],
            [{"name": "coder", "model": "team/coder"}],
        )

    def test_save_rejects_duplicate_team_names(self):
        self.write_vibe_agent()

        with self.assertRaises(ValueError):
            vibe_teams.save(
                str(self.state),
                [
                    _team("doppelt", [("coder", "")]),
                    _team("doppelt", [("reviewer", "")]),
                ],
            )

        self.assertFalse(self.teams_path().exists())

    def test_save_team_requires_at_least_one_agent(self):
        self.write_vibe_agent()
        before = self.teams_path().read_bytes() if self.teams_path().exists() else None

        with self.assertRaises(ValueError):
            self.store_team(_team("leer", []))

        after = self.teams_path().read_bytes() if self.teams_path().exists() else None
        self.assertEqual(before, after)

    def test_save_team_rejects_unknown_agent_names_without_writing(self):
        self.write_vibe_agent()
        self.store_teams(_team("default", [("coder", "")]))
        before = self.teams_path().read_bytes()

        with self.assertRaises(ValueError) as caught:
            self.store_team(_team("default", [("geist", "")]))

        self.assertIn("geist", str(caught.exception))
        self.assertEqual(before, self.teams_path().read_bytes())

    def test_invalid_names_and_models_are_rejected_without_writing(self):
        self.write_vibe_agent()
        self.store_teams(_team("default", [("coder", "")]))
        before = self.teams_path().read_bytes()

        invalid_teams = (
            _team("ungueltig!", [("coder", "")]),
            _team("default", [("coder", "kein modell mit leerzeichen")]),
        )
        for team in invalid_teams:
            with self.subTest(team=team):
                with self.assertRaises(ValueError):
                    self.store_team(team)
                self.assertEqual(before, self.teams_path().read_bytes())

    def test_enabled_opencode_agent_without_model_defaults_to_the_vibe_model(self):
        self.write_vibe_agent()
        saved = self.store_team(
            _team(
                "default",
                [("coder", "")],
                general={"enabled": True, "model": ""},
            )
        )

        self.assertEqual(
            saved["opencode"]["general"]["model"],
            self.vibe_model,
            "Ein aktivierter opencode-Agent erbt das Vibe-Agentenmodell",
        )

    def test_enabled_opencode_agent_without_any_model_is_rejected(self):
        self.write_vibe_agent()
        self.store_teams(_team("default", [("coder", "")]))
        before = self.teams_path().read_bytes()

        with self.assertRaises(ValueError):
            vibe_teams.save_team(
                str(self.state),
                _team(
                    "default",
                    [("coder", "")],
                    explore={"enabled": True, "model": ""},
                ),
                self.team_names,
            )
        self.assertEqual(before, self.teams_path().read_bytes())

    def test_concurrent_write_conflict_is_reported_and_keeps_the_file(self):
        self.write_vibe_agent()
        self.store_teams(_team("default", [("coder", "")]))
        before = self.teams_path().read_bytes()

        with mock.patch.object(
            vibe_storage,
            "write_text",
            side_effect=vibe_storage.ConcurrentChangeError("fremde Änderung"),
        ):
            with self.assertRaises(vibe_storage.ConcurrentChangeError):
                self.store_team(_team("default", [("coder", "team/coder")]))

        self.assertEqual(before, self.teams_path().read_bytes())

    def test_normalize_team_fills_the_disabled_opencode_entries(self):
        normalized = vibe_teams.normalize_team(
            _team("default", [("coder", "")])
        )

        self.assertEqual(normalized["name"], "default")
        self.assertEqual(normalized["agents"], [{"name": "coder", "model": ""}])
        self.assertEqual(
            normalized["opencode"],
            {
                "general": {"enabled": False, "model": ""},
                "explore": {"enabled": False, "model": ""},
            },
        )

    def test_normalize_team_rejects_bad_names_models_and_duplicates(self):
        invalid = (
            _team("ungueltig!", [("coder", "")]),
            _team("default", [("coder", "kein modell mit leerzeichen")]),
            _team("default", [("coder", ""), ("coder", "team/doppelt")]),
            _team("default", [("coder", "")], general={"enabled": "ja", "model": ""}),
        )
        for team in invalid:
            with self.subTest(team=team):
                with self.assertRaises(ValueError):
                    vibe_teams.normalize_team(team)


# ===========================================================================
# opencode-Agenten general/explore und team_view
# ===========================================================================


class TeamViewTest(TeamsFixture):
    def inventory(self):
        return [
            {
                "name": "coder",
                "model": "opencode/coder-default",
                "description": "Coder",
                "scope": "global",
                "is_vibe": False,
            }
        ]

    def test_opencode_agent_entries_appear_when_the_harness_is_opencode(self):
        self.write_vibe_agent()
        self.store_team(
            _team(
                "default",
                [("coder", "team/coder")],
                general={"enabled": True, "model": "team/general"},
            )
        )

        view = vibe_teams.team_view(
            str(self.state),
            self.inventory(),
            ["opencode/coder-default", "team/coder", "team/general"],
            {},
            {"name": "vibe-agent", "model": self.vibe_model},
            "opencode",
        )

        self.assertTrue(view["opencode_supported"])
        entry = view["teams"][0]["opencode"]
        self.assertEqual(entry["general"]["model"], "team/general")
        self.assertTrue(entry["general"]["enabled"])
        self.assertFalse(entry["explore"]["enabled"])
        self.assertEqual(entry["explore"]["model"], "")

    def test_opencode_agents_are_ignored_when_the_harness_is_not_opencode(self):
        self.write_vibe_agent()
        self.store_team(
            _team(
                "default",
                [("coder", "")],
                general={"enabled": True, "model": "team/general"},
            )
        )

        view = vibe_teams.team_view(
            str(self.state),
            self.inventory(),
            [],
            {},
            {"name": "vibe-agent", "model": self.vibe_model},
            "pi",
        )

        self.assertFalse(view["opencode_supported"])
        opencode = view["teams"][0].get("opencode") or {}
        general = opencode.get("general") or {"enabled": False}
        self.assertFalse(general.get("enabled"))

    def test_team_view_marks_overrides_effective_models_and_missing_agents(self):
        self.write_vibe_agent()
        self.store_team(_team("default", [("coder", "team/coder")]))

        view = vibe_teams.team_view(
            str(self.state),
            self.inventory(),
            ["opencode/coder-default", "team/coder"],
            {},
            {"name": "vibe-agent", "model": self.vibe_model},
            "opencode",
        )

        row = view["teams"][0]["agents"][0]
        self.assertEqual(row["name"], "coder")
        self.assertEqual(row["model"], "team/coder")
        self.assertEqual(row["default_model"], "opencode/coder-default")
        self.assertEqual(row["effective_model"], "team/coder")
        self.assertTrue(row["overridden"])
        self.assertFalse(row["missing"])
        self.assertEqual(view["teams"][0]["overridden_count"], 1)

        empty_view = vibe_teams.team_view(
            str(self.state),
            [],
            [],
            {},
            {"name": "vibe-agent", "model": self.vibe_model},
            "opencode",
        )
        missing = empty_view["teams"][0]["agents"][0]
        self.assertTrue(missing["missing"])

    def test_team_view_without_a_file_synthesizes_the_default_team(self):
        self.write_vibe_agent()

        view = vibe_teams.team_view(
            str(self.state),
            self.inventory(),
            [],
            {},
            {"name": "vibe-agent", "model": self.vibe_model},
            "opencode",
        )

        self.assertTrue(view["ok"])
        self.assertFalse(view["stored"])
        self.assertEqual(view["default_team"], "default")
        self.assertEqual(view["teams"][0]["name"], "default")
        self.assertTrue(view["teams"][0]["is_default"])
        self.assertEqual(view["vibe_agent"]["name"], "vibe-agent")


# ===========================================================================
# Auflösung von Team und Modell
# ===========================================================================


class ModelResolutionTest(TeamsFixture):
    def test_resolve_models_uses_team_override_then_agent_default(self):
        team = vibe_teams.normalize_team(
            _team("default", [("coder", "team/coder"), ("reviewer", "")])
        )

        resolved = vibe_teams.resolve_models(
            team,
            {"coder": "agent/coder", "reviewer": "agent/reviewer"},
            self.vibe_model,
            "opencode",
        )

        self.assertEqual(
            resolved["agents"],
            {"coder": "team/coder", "reviewer": "agent/reviewer"},
        )

    def test_enabled_opencode_agent_uses_the_vibe_model_when_no_model_is_set(self):
        team = vibe_teams.normalize_team(
            _team(
                "default",
                [("coder", "")],
                general={"enabled": True, "model": ""},
                explore={"enabled": False, "model": "team/explore"},
            )
        )

        resolved = vibe_teams.resolve_models(
            team, {"coder": "agent/coder"}, self.vibe_model, "opencode"
        )

        self.assertEqual(
            resolved["opencode"],
            {
                "general": {"enabled": True, "model": self.vibe_model},
                "explore": {"enabled": False, "model": ""},
            },
        )

    def test_opencode_entries_are_disabled_for_another_harness(self):
        team = vibe_teams.normalize_team(
            _team(
                "default",
                [("coder", "")],
                general={"enabled": True, "model": "team/general"},
            )
        )

        resolved = vibe_teams.resolve_models(
            team, {"coder": "agent/coder"}, self.vibe_model, "pi"
        )

        for agent in ("general", "explore"):
            self.assertEqual(
                resolved["opencode"][agent], {"enabled": False, "model": ""}
            )

    def test_ticket_team_wins_only_when_per_workpackage_is_enabled(self):
        self.write_vibe_agent()
        self.store_teams(
            _team("default", [("coder", "")]),
            _team("ticket-team", [("coder", "")]),
            _team("project-team", [("coder", "")]),
        )

        self.assertEqual(
            vibe_teams.resolve_team_name(
                str(self.state), "project-team", "ticket-team", True
            ),
            "ticket-team",
        )
        self.assertEqual(
            vibe_teams.resolve_team_name(
                str(self.state), "project-team", "ticket-team", False
            ),
            "project-team",
        )

    def test_unknown_teams_fall_through_to_the_next_level(self):
        self.write_vibe_agent()
        self.store_teams(_team("default", [("coder", "")]))

        self.assertEqual(
            vibe_teams.resolve_team_name(str(self.state), "unbekannt", "", False),
            "default",
        )
        self.assertEqual(
            vibe_teams.resolve_team_name(
                str(self.state), "unbekannt", "auch-unbekannt", True
            ),
            "default",
        )
        self.assertEqual(
            vibe_teams.resolve_team_name(
                str(self.state), "unbekannt", "default", True
            ),
            "default",
        )


# ===========================================================================
# Projekt-Team in .vibe/agents.json
# ===========================================================================


class ProjectTeamSettingsTest(TeamsFixture):
    def test_missing_file_has_default_settings(self):
        self.assertEqual(
            vibe_agents.project_team_settings("proj"),
            {"team": "default", "per_workpackage": False},
        )

    def test_project_team_and_switch_are_persisted(self):
        settings = vibe_agents.project_team_set(
            "proj", team="fokus", per_workpackage=True
        )

        self.assertEqual(settings, {"team": "fokus", "per_workpackage": True})
        stored = json.loads(
            self.project_agents_path().read_text(encoding="utf-8")
        )
        self.assertEqual(stored["version"], 3)
        self.assertEqual(stored["team"], "fokus")
        self.assertIs(stored["team_per_workpackage"], True)
        self.assertEqual(
            vibe_agents.project_team_settings("proj"),
            {"team": "fokus", "per_workpackage": True},
        )

    def test_partial_update_keeps_the_other_setting(self):
        vibe_agents.project_team_set("proj", team="fokus", per_workpackage=False)

        vibe_agents.project_team_set("proj", per_workpackage=True)

        self.assertEqual(
            vibe_agents.project_team_settings("proj"),
            {"team": "fokus", "per_workpackage": True},
        )

    def test_version_three_file_without_team_keys_is_backward_compatible(self):
        path = self.project_agents_path()
        path.write_text(
            json.dumps(
                {
                    "version": 3,
                    "aktiv": ["reviewer"],
                    "modelle": {"reviewer": "legacy/reviewer"},
                    "opencode": {
                        "general": {"aktiv": True, "modell": ""},
                        "explore": {"aktiv": True, "modell": ""},
                    },
                }
            ),
            encoding="utf-8",
        )

        self.assertEqual(
            vibe_agents.project_team_settings("proj"),
            {"team": "default", "per_workpackage": False},
        )

        vibe_agents.project_team_set("proj", team="fokus", per_workpackage=True)

        stored = json.loads(path.read_text(encoding="utf-8"))
        self.assertEqual(stored["aktiv"], ["reviewer"])
        self.assertEqual(stored["modelle"], {"reviewer": "legacy/reviewer"})
        self.assertEqual(stored["team"], "fokus")

    def test_invalid_team_name_is_rejected_without_writing(self):
        path = self.project_agents_path()

        with self.assertRaises(ValueError):
            vibe_agents.project_team_set("proj", team="team/mit/slash")

        self.assertFalse(path.exists())

    def test_non_boolean_switch_is_rejected_without_writing(self):
        path = self.project_agents_path()

        with self.assertRaises(ValueError):
            vibe_agents.project_team_set("proj", per_workpackage="ja")

        self.assertFalse(path.exists())


# ===========================================================================
# Optionales Ticket-Team
# ===========================================================================


class TicketTeamTest(unittest.TestCase):
    def base(self):
        return {"id": "AP1", "title": "Paket", "type": "task", "state": "open"}

    def test_team_defaults_to_empty_and_is_preserved(self):
        self.assertEqual(vibe_tickets.normalize(self.base())["team"], "")

        record = self.base()
        record["team"] = "Mein Team 1.0"
        self.assertEqual(
            vibe_tickets.normalize(record)["team"], "Mein Team 1.0"
        )

    def test_invalid_team_is_rejected(self):
        for value in (5, "team/mit/slash", "-beginnt-mit-strich", "a" * 65):
            with self.subTest(value=value):
                record = self.base()
                record["team"] = value
                with self.assertRaises(ValueError):
                    vibe_tickets.normalize(record)

    def test_done_invariant_is_unchanged_by_the_team_field(self):
        record = self.base()
        record.update({"state": "done", "team": "default"})
        with self.assertRaises(ValueError):
            vibe_tickets.normalize(record)

        record.update({"test": "belegt", "commit": "abcdef1"})
        self.assertEqual(
            vibe_tickets.normalize(record, confirm_done=True)["team"],
            "default"
        )


# ===========================================================================
# Startagent und Teamzugehörigkeit
# ===========================================================================


class RunAgentSelectionTest(TeamsFixture):
    def setUp(self):
        super().setUp()
        self.write_vibe_agent()
        self.write_agent("coder", "agent/coder")
        self.write_agent("reviewer", "agent/reviewer")
        self.store_teams(
            _team(
                "default",
                [("coder", "team/coder"), ("reviewer", "")],
            ),
            _team("fokus", [("coder", "team/fokus")]),
        )

    def test_team_override_is_returned(self):
        self.assertEqual(
            vibe_agents.run_agent_selection("proj", "coder"), "team/coder"
        )

    def test_agent_file_default_is_returned_without_a_team_override(self):
        self.assertEqual(
            vibe_agents.run_agent_selection("proj", "reviewer"),
            "agent/reviewer",
        )

    def test_project_team_selection_is_honored(self):
        vibe_agents.project_team_set("proj", team="fokus")

        self.assertEqual(
            vibe_agents.run_agent_selection("proj", "coder"), "team/fokus"
        )

    def test_agent_outside_the_selected_team_is_rejected(self):
        vibe_agents.project_team_set("proj", team="fokus")

        with self.assertRaises(ValueError) as caught:
            vibe_agents.run_agent_selection("proj", "reviewer")

        message = str(caught.exception).lower()
        self.assertIn("reviewer", message)
        self.assertTrue(
            "nicht" in message or "team" in message,
            "Die Meldung nennt die Teamzugehörigkeit nicht: " + message,
        )


# ===========================================================================
# Läufer: Team-Modelle setzen sich durch
# ===========================================================================


class RunnerTeamsTest(TeamsFixture):
    def setUp(self):
        super().setUp()
        self.platform = self.root / "platform_instructions.md"
        self.platform.write_text("## Vibe platform instructions\n", encoding="utf-8")
        self.flag = self.root / "project-models.flag"

    def merge(self, ticket_team="", extra_env=None):
        env = dict(extra_env or {})
        with mock.patch.dict(os.environ, env, clear=False):
            result = vibe_runner.merge_project_config(
                str(self.project_agents_path()),
                str(self.platform),
                str(self.flag),
                teams_dir=str(self.state),
                ticket_team=ticket_team,
            )
        self.assertEqual(
            result.error, "", "merge_project_config meldet einen Fehler")
        self.assertIsNotNone(result.merged)
        return json.loads(result.merged)

    def test_team_models_win_over_existing_inline_configuration(self):
        self.write_vibe_agent()
        self.store_team(
            _team(
                "default",
                [("coder", "team/coder"), ("reviewer", "team/reviewer")],
                general={"enabled": True, "model": "team/general"},
                explore={"enabled": False, "model": ""},
            )
        )
        self.write_project_agents(team="default", team_per_workpackage=False)
        existing = {
            "agent": {
                "coder": {"model": "falsch/coder"},
                "reviewer": {"model": "falsch/reviewer"},
                "unbeteiligt": {"model": "bleibt/erhalten"},
            }
        }

        config = self.merge(
            extra_env={"OPENCODE_CONFIG_CONTENT": json.dumps(existing)}
        )

        self.assertEqual(_effective_model(config, "coder"), "team/coder")
        self.assertEqual(_effective_model(config, "reviewer"), "team/reviewer")
        self.assertEqual(_effective_model(config, "unbeteiligt"), "bleibt/erhalten")
        self.assertEqual(_effective_model(config, "general"), "team/general")
        self.assertTrue(_agent_fields(config, "explore").get("disabled"))
        self.assertTrue(
            self.flag.exists(),
            "Die wirksame Teamkonfiguration wurde nicht vermerkt",
        )
        self.assertTrue(self.platform.exists())

    def test_ticket_team_is_used_only_with_per_workpackage(self):
        self.write_vibe_agent()
        self.store_teams(
            _team("default", [("coder", "team/default")]),
            _team("ticket-team", [("coder", "team/ticket")]),
            _team("project-team", [("coder", "team/project")]),
        )
        self.write_project_agents(team="default", team_per_workpackage=True)
        self.assertEqual(
            _effective_model(self.merge(ticket_team="ticket-team"), "coder"),
            "team/ticket",
        )

        self.write_project_agents(team="default", team_per_workpackage=False)
        self.assertEqual(
            _effective_model(self.merge(ticket_team="ticket-team"), "coder"),
            "team/default",
        )

        self.write_project_agents(team="project-team", team_per_workpackage=False)
        self.assertEqual(
            _effective_model(self.merge(), "coder"), "team/project"
        )

    def test_project_team_is_used_without_a_ticket_team(self):
        self.write_vibe_agent()
        self.store_teams(
            _team("default", [("coder", "team/default")]),
            _team("project-team", [("coder", "team/project")]),
        )
        self.write_project_agents(team="project-team")

        config = self.merge()

        self.assertEqual(_effective_model(config, "coder"), "team/project")

    def test_non_member_agents_are_disabled_in_team_mode(self):
        """GH-226: Das Team ist die vollständige Agentenmenge.

        ``coder`` ist Mitglied und erhält sein Teammodell; ``helper`` ist
        global vorhanden, aber kein Mitglied und wird deaktiviert.
        ``general``/``explore`` bleiben ausschließlich durch ihre eigenen
        Team-Einträge gesteuert.
        """
        self.write_vibe_agent()
        self.write_agent("coder", "agent/coder")
        self.write_agent("helper", "agent/helper")
        self.store_team(
            _team(
                "default",
                [("coder", "team/coder")],
                general={"enabled": True, "model": "team/general"},
                explore={"enabled": False, "model": ""},
            )
        )
        self.write_project_agents(team="default", team_per_workpackage=False)

        config = self.merge()

        self.assertEqual(_effective_model(config, "coder"), "team/coder")
        self.assertTrue(
            _agent_fields(config, "helper").get("disabled"),
            "Ein globaler Agent außerhalb des Teams wurde nicht deaktiviert",
        )
        self.assertTrue(
            _agent_fields(config, "vibe-agent").get("disabled"),
            "Der nicht gewählte Vibe-Agent wurde nicht deaktiviert",
        )
        self.assertEqual(_effective_model(config, "general"), "team/general")
        self.assertIsNot(
            _agent_fields(config, "general").get("disabled"), True,
            "general wurde als Teamfremder statt über seinen Eintrag behandelt",
        )
        self.assertTrue(_agent_fields(config, "explore").get("disabled"),
                        "explore bleibt trotz deaktiviertem Eintrag aktiv")

    def test_legacy_models_apply_when_no_teams_file_exists(self):
        self.write_vibe_agent()
        self.write_project_agents(
            modelle={"coder": "legacy/coder"},
            opencode={
                "general": {"aktiv": True, "modell": "legacy/general"},
                "explore": {"aktiv": False, "modell": ""},
            },
        )

        self.assertFalse(vibe_teams.configured(str(self.state)))
        config = self.merge()

        self.assertEqual(_effective_model(config, "coder"), "legacy/coder")
        self.assertEqual(_effective_model(config, "general"), "legacy/general")
        self.assertTrue(_agent_fields(config, "explore").get("disabled"))

    def test_teams_are_ignored_when_no_teams_directory_is_given(self):
        self.write_vibe_agent()
        self.store_team(_team("default", [("coder", "team/coder")]))
        self.write_project_agents(modelle={"coder": "legacy/coder"})

        with mock.patch.dict(os.environ, {}, clear=False):
            result = vibe_runner.merge_project_config(
                str(self.project_agents_path()),
                str(self.platform),
                str(self.flag),
            )

        self.assertEqual(result.error, "")
        self.assertEqual(
            _effective_model(json.loads(result.merged), "coder"), "legacy/coder")


# ===========================================================================
# Läufer: kein Modell-Leck zwischen Arbeitspaketen
# ===========================================================================


class PackageTeamIsolationTest(TeamsFixture):
    """Jedes Paket startet wieder von der Lauf-Baseline."""

    def setUp(self):
        super().setUp()
        self.write_vibe_agent()
        self.write_agent("coder", "agent/coder")
        self.write_agent("helper", "agent/helper")
        self.store_teams(
            _team("default", [("coder", "team/default")]),
            _team("ticket-team", [("coder", "team/ticket")]),
        )
        self.write_project_agents(team="default", team_per_workpackage=True)
        self.write_tickets(
            [
                {"id": "AP-1", "title": "Mit Team", "type": "task",
                 "state": "open", "team": "ticket-team"},
                {"id": "AP-2", "title": "Ohne Team", "type": "task",
                 "state": "open"},
            ]
        )
        self.platform = self.root / "platform_instructions.md"
        self.platform.write_text("## Vibe platform instructions\n", encoding="utf-8")
        self.flag = self.root / "project-models.flag"
        self.baseline_config = json.dumps(
            {"agent": {"coder": {"model": "baseline/model"}}}
        )
        for name in ("log_only", "tee"):
            patcher = mock.patch.object(vibe_runner, name, lambda *a, **k: None)
            patcher.start()
            self.addCleanup(patcher.stop)

    def runner_config(self, **overrides):
        values = dict(
            project=str(self.project),
            state_dir=str(self.state),
            harness="opencode",
            agent="coder",
            base_model="baseline/model",
            base_model_args=("--model", "baseline/model"),
            base_opencode_config_content=self.baseline_config,
            platform_instructions_path=str(self.platform),
            project_models_flag=str(self.flag),
        )
        values.update(overrides)
        return support.runner_config(vibe_runner, **values)

    def runner_state(self, **overrides):
        return support.runner_state(vibe_runner, **overrides)

    def test_ticket_team_without_override_drops_the_project_team_model(self):
        """Ein Ticket-Team ohne Override baut auf der Host-Baseline neu auf.

        Das Projekt-Team setzt für ``coder`` das Modell
        ``team/project-model``; das Ticket-Team enthält denselben Agenten ohne
        Override, und die Agentendatei hat kein Modell. Dann darf weder die
        Inline-Konfiguration noch ``MODEL``/``MODEL_ARGS`` das Projektmodell
        weiterführen.
        """
        self.write_agent("coder")
        self.store_teams(
            _team("default", [("coder", "team/project-model")]),
            _team("ticket-team", [("coder", "")]),
        )
        host_config = json.dumps(
            {"agent": {"coder": {"description": "host-baseline"}}}
        )
        project_config = json.dumps(
            {"agent": {"coder": {"model": "team/project-model",
                                  "description": "host-baseline"}}}
        )
        config = self.runner_config(
            host_opencode_config_content=host_config,
            base_opencode_config_content=project_config,
            base_model="team/project-model",
            base_model_args=("--model", "team/project-model"),
        )
        state = self.runner_state(
            package_id="AP-1",
            model="team/project-model",
            model_args=["--model", "team/project-model"],
        )

        with mock.patch.dict(
            os.environ, {"OPENCODE_CONFIG_CONTENT": project_config}
        ):
            self.assertEqual(
                0, vibe_runner._apply_package_team(config, state))

            self.assertEqual("", state.model)
            self.assertEqual([], state.model_args)
            merged = json.loads(os.environ["OPENCODE_CONFIG_CONTENT"])
            self.assertNotIn(
                "team/project-model",
                json.dumps(merged),
                "Das Projekt-Team-Modell blieb im Ticket-Team ohne Override "
                "in der Inline-Konfiguration hängen",
            )

    def test_ticket_team_does_not_leak_into_the_next_package(self):
        config = self.runner_config()
        first = self.runner_state(
            package_id="AP-1",
            model="leak/previous",
            model_args=["--model", "leak/previous"],
        )
        second = self.runner_state(package_id="AP-2")

        with mock.patch.dict(
            os.environ, {"OPENCODE_CONFIG_CONTENT": self.baseline_config}
        ):
            self.assertEqual(
                0, vibe_runner._apply_package_team(config, first))
            self.assertEqual("team/ticket", first.model)
            self.assertEqual(
                ["--model", "team/ticket"], first.model_args
            )
            self.assertIn(
                "team/ticket", os.environ["OPENCODE_CONFIG_CONTENT"]
            )

            self.assertEqual(
                0, vibe_runner._apply_package_team(config, second))
            self.assertEqual("baseline/model", second.model)
            self.assertEqual(
                ["--model", "baseline/model"], second.model_args
            )
            self.assertEqual(
                self.baseline_config,
                os.environ["OPENCODE_CONFIG_CONTENT"],
                "Das Ticket-Team des vorigen Pakets blieb in der "
                "opencode-Konfiguration hängen",
            )
            self.assertNotIn(
                "team/ticket", os.environ["OPENCODE_CONFIG_CONTENT"]
            )


# ===========================================================================
# Service-Sichten für die Web-API
# ===========================================================================


class ServicesTeamsTest(TeamsFixture):
    def setUp(self):
        super().setUp()
        self.write_vibe_agent()
        self.write_agent("coder", "opencode/coder-default")
        self._models = [
            mock.patch.object(vibe_models, "models_list", return_value=[]),
            mock.patch.object(vibe_models, "models_info", return_value={}),
            mock.patch.object(vibe_models, "models_info_map", return_value={}),
        ]
        for patcher in self._models:
            patcher.start()
            self.addCleanup(patcher.stop)

    def test_teams_info_synthesizes_default_team_without_a_file(self):
        view = vibe_services.teams_info(SERVICE_SURFACE)

        self.assertTrue(view["ok"])
        self.assertFalse(view["stored"])
        self.assertEqual(view["default_team"], "default")
        self.assertEqual(view["harness"], "opencode")
        self.assertTrue(view["opencode_supported"])
        self.assertEqual(
            [team["name"] for team in view["teams"]], ["default"]
        )
        default_agents = view["teams"][0]["agents"]
        self.assertEqual([agent["name"] for agent in default_agents], ["vibe-agent"])
        self.assertEqual(default_agents[0]["model"], "")
        self.assertEqual(default_agents[0]["default_model"], self.vibe_model)
        self.assertEqual(default_agents[0]["effective_model"], self.vibe_model)
        self.assertFalse(default_agents[0]["overridden"])
        self.assertFalse(default_agents[0]["missing"])
        self.assertEqual(view["vibe_agent"]["name"], "vibe-agent")
        self.assertIn("coder", [agent["name"] for agent in view["agents"]])

    def test_teams_info_reports_stored_teams(self):
        self.store_team(_team("default", [("coder", "team/coder")]))

        view = vibe_services.teams_info(SERVICE_SURFACE)

        self.assertTrue(view["stored"])
        row = view["teams"][0]["agents"][0]
        self.assertEqual(row["name"], "coder")
        self.assertEqual(row["model"], "team/coder")
        self.assertEqual(row["effective_model"], "team/coder")

    def test_project_team_info_exposes_settings_teams_and_all_ticket_types(self):
        self.store_team(_team("default", [("coder", "")]))
        self.write_project_agents(team="default", team_per_workpackage=True)
        self.write_tickets(
            [
                {"id": "AP1", "title": "Aufgabe", "type": "task",
                 "state": "open", "team": "default"},
                {"id": "B2", "title": "Fehler", "type": "bug",
                 "state": "open", "team": ""},
                {"id": "AP3", "title": "Feature", "type": "feature", "state": "open"},
                {"id": "F4", "title": "Feedback", "type": "feedback",
                 "state": "open", "team": "default"},
            ]
        )

        view = vibe_services.project_team_info(SERVICE_SURFACE, "proj")

        self.assertTrue(view["ok"])
        self.assertEqual(view["project"], "proj")
        self.assertEqual(view["team"], "default")
        self.assertIs(view["per_workpackage"], True)
        self.assertEqual(
            [(entry["name"], entry["is_default"]) for entry in view["teams"]],
            [("default", True)],
        )
        self.assertEqual(view["team_detail"]["name"], "default")
        self.assertEqual(view["harness"], "opencode")
        self.assertEqual(
            sorted(ticket["id"] for ticket in view["tickets"]),
            ["AP1", "AP3", "B2", "F4"],
        )
        by_id = {ticket["id"]: ticket for ticket in view["tickets"]}
        self.assertEqual(by_id["AP1"]["team"], "default")
        self.assertEqual(by_id["B2"]["team"], "")
        self.assertEqual(by_id["AP3"]["type"], "feature")
        self.assertEqual(by_id["F4"]["team"], "default")


if __name__ == "__main__":
    unittest.main()
