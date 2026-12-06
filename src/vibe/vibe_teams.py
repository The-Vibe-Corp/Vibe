#!/usr/bin/env python3
"""Globale Agenten-Teams für vibe (GH-226).

Ein Team ist eine benannte Kombination vorhandener Agenten. Jedes Team kann das
Modell einzelner Mitglieder überschreiben und die opencode-Subagenten
``general``/``explore`` aktivieren. Die Teams liegen zentral unter
``<state>/teams.json`` und gelten für alle Projekte; das Projekt wählt nur ein
Team aus.

Dieses Modul importiert ausschließlich die Standardbibliothek und
``vibe_storage``, damit ``vibe_agents``, ``vibe_services`` und der Läufer es
ohne Zirkularität nutzen können. Geschrieben wird atomar über die
Speicherschicht mit erwarteter Prüfsumme.
"""

import json
import os
import re

from vibe import vibe_storage

FILENAME = "teams.json"
SCHEMA_VERSION = 1
DEFAULT_TEAM = "default"
OPENCODE_AGENTS = ("general", "explore")
TEAM_NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9 ._-]{0,63}$")
MODEL_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:/@+-]*$")

_AGENT_NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]*$")
_TEAM_KEYS = ("name", "agents", "opencode")
_AGENT_KEYS = ("name", "model")
_OPENCODE_KEYS = ("enabled", "model")


def path(state_dir):
    """Ablage der globalen Teamdefinitionen."""
    return os.path.join(os.fspath(state_dir), FILENAME)


def configured(state_dir):
    """Wahr, wenn ``teams.json`` existiert und lesbar ist (Inhalt ungeprüft)."""
    target = path(state_dir)
    if not os.path.isfile(target):
        return False
    try:
        with open(target, "rb") as handle:
            handle.read(1)
    except OSError:
        return False
    return True


def _empty_document():
    return {"version": SCHEMA_VERSION, "teams": []}


def _default_opencode():
    return {name: {"enabled": False, "model": ""} for name in OPENCODE_AGENTS}


def _clean_model(value, field):
    """Modellwert prüfen: leer oder gültige Modellkennung."""
    if value is None:
        return ""
    if not isinstance(value, str):
        raise ValueError("Das Modell " + field + " muss eine Zeichenkette sein.")
    value = value.strip()
    if value and not MODEL_RE.match(value):
        raise ValueError("Ungültiges Modell " + field + ": " + repr(value))
    return value


def _normalize_agent(entry, position):
    if not isinstance(entry, dict):
        raise ValueError("Team-Agent " + str(position) + " muss ein JSON-Objekt sein.")
    unknown = sorted(set(entry) - set(_AGENT_KEYS))
    if unknown:
        raise ValueError(
            "Unbekannte Felder beim Team-Agenten " + str(position) + ": " + ", ".join(unknown)
        )
    name = entry.get("name")
    if not isinstance(name, str) or not _AGENT_NAME_RE.match(name):
        raise ValueError("Ungültiger Agentenname im Team: " + repr(name))
    return {"name": name, "model": _clean_model(entry.get("model", ""), "von '" + name + "'")}


def normalize_team(team):
    """Prüft und bereinigt ein Team; ``ValueError`` bei ungültiger Struktur."""
    if not isinstance(team, dict):
        raise ValueError("Team muss ein JSON-Objekt sein.")
    unknown = sorted(set(team) - set(_TEAM_KEYS))
    if unknown:
        raise ValueError("Unbekannte Felder im Team: " + ", ".join(unknown))
    name = team.get("name")
    if not isinstance(name, str) or not TEAM_NAME_RE.match(name):
        raise ValueError("Ungültiger Teamname: " + repr(name))
    agents = team.get("agents", [])
    if not isinstance(agents, list):
        raise ValueError("'agents' des Teams muss eine Liste sein.")
    clean_agents = []
    seen = set()
    for position, entry in enumerate(agents):
        clean = _normalize_agent(entry, position)
        if clean["name"] in seen:
            raise ValueError(
                "Agent '" + clean["name"] + "' ist im Team '" + name + "' doppelt."
            )
        seen.add(clean["name"])
        clean_agents.append(clean)
    opencode = team.get("opencode", {})
    if opencode is None:
        opencode = {}
    if not isinstance(opencode, dict):
        raise ValueError("'opencode' des Teams muss ein Objekt sein.")
    opencode_unknown = sorted(set(opencode) - set(OPENCODE_AGENTS))
    if opencode_unknown:
        raise ValueError("Unbekannte opencode-Agenten im Team: " + ", ".join(opencode_unknown))
    clean_opencode = {}
    for agent in OPENCODE_AGENTS:
        entry = opencode.get(agent, {})
        if entry is None:
            entry = {}
        if not isinstance(entry, dict):
            raise ValueError("Der opencode-Eintrag '" + agent + "' muss ein Objekt sein.")
        entry_unknown = sorted(set(entry) - set(_OPENCODE_KEYS))
        if entry_unknown:
            raise ValueError(
                "Unbekannte Felder beim opencode-Agenten '"
                + agent
                + "': "
                + ", ".join(entry_unknown)
            )
        enabled = entry.get("enabled", False)
        if not isinstance(enabled, bool):
            raise ValueError("'enabled' des opencode-Agenten '" + agent + "' muss ein JSON-Bool sein.")
        clean_opencode[agent] = {
            "enabled": enabled,
            "model": _clean_model(entry.get("model", ""), "von '" + agent + "'"),
        }
    return {"name": name, "agents": clean_agents, "opencode": clean_opencode}


def _normalize_teams(teams):
    """Normalisiert eine Teamliste und lehnt doppelte Teamnamen ab."""
    clean = []
    seen = set()
    for team in teams:
        normalized = normalize_team(team)
        if normalized["name"] in seen:
            raise ValueError("Doppelter Teamname: " + normalized["name"])
        seen.add(normalized["name"])
        clean.append(normalized)
    return clean


def load(state_dir):
    """Liest und normalisiert die Teamdatei; eine fehlende Datei ist leer."""
    target = path(state_dir)
    snapshot = vibe_storage.read_snapshot(target)
    if not snapshot.exists:
        return _empty_document()
    try:
        document = json.loads(snapshot.text)
    except (TypeError, ValueError) as error:
        raise ValueError("Teamdatei unlesbar: " + target + ": " + str(error)) from None
    if not isinstance(document, dict):
        raise ValueError("Die Teamdatei muss ein JSON-Objekt sein.")
    version = document.get("version", SCHEMA_VERSION)
    if version != SCHEMA_VERSION:
        raise ValueError("Unbekannte Version der Teamdatei: " + repr(version))
    teams = document.get("teams")
    if not isinstance(teams, list):
        raise ValueError("'teams' in der Teamdatei muss eine Liste sein.")
    return {"version": SCHEMA_VERSION, "teams": _normalize_teams(teams)}


def _write(state_dir, teams):
    target = path(state_dir)
    snapshot = vibe_storage.read_snapshot(target)
    document = {"version": SCHEMA_VERSION, "teams": teams}
    text = json.dumps(document, ensure_ascii=False, indent=1) + "\n"
    vibe_storage.write_text(
        target, text, expected=snapshot.digest if snapshot.exists else vibe_storage.MISSING
    )
    return document


def save(state_dir, teams):
    """Validiert alle Teams und schreibt die Teamdatei atomar."""
    if not isinstance(teams, list):
        raise ValueError("'teams' muss eine Liste sein.")
    return _write(state_dir, _normalize_teams(teams))


def _synthesized_default(vibe_agent_name=""):
    agents = [{"name": vibe_agent_name, "model": ""}] if vibe_agent_name else []
    return normalize_team(
        {"name": DEFAULT_TEAM, "agents": agents, "opencode": _default_opencode()}
    )


def list_teams(state_dir, agent_names, vibe_agent_name=""):
    """Alle Teams, Standardteam zuerst; ein fehlendes Standardteam wird ergänzt.

    ``agent_names`` beschreibt die verfügbaren Agenten. Es wird nie in die Datei
    geschrieben; ein nur synthetisiertes Standardteam bleibt flüchtig.
    """
    document = load(state_dir)
    teams = list(document["teams"])
    if not any(team["name"] == DEFAULT_TEAM for team in teams):
        teams.insert(0, _synthesized_default(vibe_agent_name))
    teams.sort(key=lambda team: (0 if team["name"] == DEFAULT_TEAM else 1, team["name"]))
    return teams


def create_team(state_dir, name, agent_names, vibe_agent_name=""):
    """Legt ein neues Team an; Standardteam ist reserviert.

    Da ein Team immer mindestens einen Agenten enthalten muss, wird es mit dem
    Vibe-Agenten vorbelegt. Fehlt dieser, lässt sich kein Team anlegen.
    """
    if not isinstance(name, str) or not TEAM_NAME_RE.match(name):
        raise ValueError("Ungültiger Teamname: " + repr(name))
    if name == DEFAULT_TEAM:
        raise ValueError("Das Standardteam existiert bereits und wird nicht neu angelegt.")
    document = load(state_dir)
    if any(team["name"] == name for team in document["teams"]):
        raise ValueError("Team existiert bereits: " + name)
    if not vibe_agent_name or vibe_agent_name not in set(agent_names or []):
        raise ValueError("Ein Team muss mindestens einen Agenten enthalten.")
    team = normalize_team(
        {
            "name": name,
            "agents": [{"name": vibe_agent_name, "model": ""}],
            "opencode": _default_opencode(),
        }
    )
    document["teams"].append(team)
    save(state_dir, document["teams"])
    return team


def save_team(state_dir, team, agent_names, vibe_model=""):
    """Validiert und speichert ein Team; das Standardteam bleibt bearbeitbar."""
    clean = normalize_team(team)
    if not clean["agents"]:
        raise ValueError("Ein Team muss mindestens einen Agenten enthalten.")
    allowed = set(agent_names or [])
    for entry in clean["agents"]:
        if entry["name"] not in allowed:
            raise ValueError("Unbekannter Agent im Team: " + entry["name"])
    for agent, entry in clean["opencode"].items():
        if entry["enabled"] and not entry["model"]:
            if not vibe_model:
                raise ValueError(
                    "Für den opencode-Agenten '" + agent + "' fehlt ein Modell."
                )
            entry["model"] = vibe_model
    document = load(state_dir)
    teams = document["teams"]
    for index, existing in enumerate(teams):
        if existing["name"] == clean["name"]:
            teams[index] = clean
            break
    else:
        teams.append(clean)
    save(state_dir, teams)
    return clean


def delete_team(state_dir, name):
    """Entfernt ein Team; das Standardteam kann nie gelöscht werden."""
    if not isinstance(name, str) or not TEAM_NAME_RE.match(name):
        raise ValueError("Ungültiger Teamname: " + repr(name))
    if name == DEFAULT_TEAM:
        raise ValueError("Das Standardteam kann nicht gelöscht werden.")
    document = load(state_dir)
    remaining = [team for team in document["teams"] if team["name"] != name]
    if len(remaining) == len(document["teams"]):
        raise ValueError("Team nicht gefunden: " + name)
    save(state_dir, remaining)


def resolve_team_name(state_dir, project_team, ticket_team="", per_workpackage=False):
    """Wählt das wirksame Team: Ticket (optional) → Projekt → Standard."""
    known = {team["name"] for team in load(state_dir)["teams"]}
    known.add(DEFAULT_TEAM)
    if per_workpackage and isinstance(ticket_team, str) and ticket_team in known:
        return ticket_team
    if isinstance(project_team, str) and project_team in known:
        return project_team
    return DEFAULT_TEAM


def resolve_models(team, agent_defaults, vibe_model, harness):
    """Wirksame Modelle der Teammitglieder und der opencode-Subagenten."""
    defaults = agent_defaults or {}
    agents = {}
    for entry in team.get("agents", []):
        name = entry["name"]
        agents[name] = entry.get("model") or defaults.get(name, "") or ""
    opencode = {}
    for agent in OPENCODE_AGENTS:
        entry = (team.get("opencode") or {}).get(agent) or {}
        enabled = bool(entry.get("enabled")) and harness == "opencode"
        model = (entry.get("model") or vibe_model or "") if enabled else ""
        opencode[agent] = {"enabled": enabled, "model": model}
    return {"agents": agents, "opencode": opencode}


def _known_model(value):
    text = str(value or "").strip()
    return "" if text == "-" else text


def team_view(state_dir, agent_inventory, models, model_details, vibe_agent, harness):
    """API-Ansicht der Teams samt Agenten, Modellen und opencode-Einträgen."""
    inventory = [row for row in (agent_inventory or []) if isinstance(row, dict)]
    by_name = {row.get("name"): row for row in inventory if row.get("name")}
    vibe_agent = vibe_agent or {}
    vibe_name = str(vibe_agent.get("name") or "")
    vibe_model = str(vibe_agent.get("model") or "")
    defaults = {
        name: _known_model(row.get("model"))
        for name, row in by_name.items()
        if isinstance(name, str)
    }
    teams = list_teams(state_dir, list(by_name), vibe_name)
    view_teams = []
    for team in teams:
        resolved = resolve_models(team, defaults, vibe_model, harness)
        agent_rows = []
        for entry in team["agents"]:
            name = entry["name"]
            override = entry.get("model") or ""
            default = defaults.get(name, "")
            agent_rows.append(
                {
                    "name": name,
                    "model": override,
                    "default_model": default,
                    "effective_model": override or default,
                    "overridden": bool(override),
                    "missing": name not in by_name,
                }
            )
        opencode_rows = {}
        for agent in OPENCODE_AGENTS:
            entry = (team.get("opencode") or {}).get(agent) or {}
            opencode_rows[agent] = {
                "enabled": resolved["opencode"][agent]["enabled"],
                "model": entry.get("model") or "",
                "effective_model": resolved["opencode"][agent]["model"],
            }
        view_teams.append(
            {
                "name": team["name"],
                "is_default": team["name"] == DEFAULT_TEAM,
                "agents": agent_rows,
                "opencode": opencode_rows,
                "overridden_count": sum(1 for row in agent_rows if row["overridden"]),
            }
        )
    return {
        "ok": True,
        "version": SCHEMA_VERSION,
        "stored": configured(state_dir),
        "default_team": DEFAULT_TEAM,
        "harness": harness,
        "opencode_supported": harness == "opencode",
        "teams": view_teams,
        "agents": [dict(row) for row in inventory],
        "models": list(models or []),
        "model_details": dict(model_details or {}),
        "vibe_agent": {"name": vibe_name, "model": vibe_model},
    }
