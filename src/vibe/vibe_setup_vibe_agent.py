#!/usr/bin/env python3
"""Vibe-Agent-Schritt des Erststart-Assistenten (GH-339).

Der Assistent legt nach dem OpenCode-Schritt den zentralen Vibe-Agenten an.
Dieses Modul liefert den read-only Status des Schritts (Rolle ``vibe`` und
Modell) und die ausschließlich nutzbaren Modelle aus dem OpenCode-Zustand.
``create`` schreibt den globalen Agenten mit den technischen Vorgaben
(``mode: primary``, volles Schreibrecht, vollständige Subagenten-Rechte) und
übernimmt die Rolle ``vibe``; der frühere Rolleninhaber behält seine Datei.

Beim Lesen gibt es keine Modell- und keine Netzaufrufe; der Zustand wird wie
im OpenCode-Schritt aus dem lokalen OpenCode-Zustand gelesen (auth- und
Modellliste über lokale Subprozesse). Das Lesen bleibt read-only und schreibt
nichts. Fehler tragen einen stabilen Code; alle Prüfungen laufen vor dem ersten
Schreibvorgang.
"""

import json
import os

from vibe import vibe_agent_rules, vibe_agents, vibe_paths, vibe_setup_opencode
from vibe.vibe_projects import NAME_RE

STEP_ID = "vibe_agent"

# Technische Felder stehen nicht in der Oberfläche; der Dienst setzt sie fest.
MODE = "primary"
PERMISSION_PRESET = "voll"
DESCRIPTION = (
    "Zentraler Vibe-Agent für alle Projekte. Er plant Aufgaben, koordiniert "
    "Subagenten und prüft Ergebnisse."
)
DEFAULT_PROMPT = (
    "Du bist der zentrale Vibe-Agent. Du planst Aufgaben, koordinierst "
    "Subagenten und prüfst Ergebnisse, bevor du sie meldest."
)


class SetupVibeAgentError(Exception):
    """Fachlicher Fehler des Vibe-Agent-Schritts mit stabilem Code."""

    def __init__(self, status, code, message):
        super().__init__(message)
        self.status = status
        self.code = code
        self.message = message


def _resolved(paths):
    return paths or vibe_paths.current()


def _profiles(paths):
    try:
        with open(paths.profiles_file, encoding="utf-8") as handle:
            data = json.load(handle)
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def _agent_path(paths, name):
    return os.path.join(paths.agents_dir, name + ".md")


def _agent_model(paths, name):
    """Modell aus der globalen Agentendatei; fehlende/defekte Dateien = ``""``."""
    try:
        with open(_agent_path(paths, name), encoding="utf-8", errors="replace") as handle:
            text = handle.read()
        parsed = vibe_agent_rules._parse_agent_text(text)  # noqa: SLF001
    except (OSError, ValueError):
        return ""
    return str(parsed.get("model") or "").strip()


def status(paths=None):
    """Read-only Status des zentralen Vibe-Agenten (Name, Modell, bereit)."""
    resolved = _resolved(paths)
    roles = _profiles(resolved).get("rollen")
    name = ""
    if isinstance(roles, dict):
        for agent, role in roles.items():
            if role == "vibe":
                name = str(agent)
                break
    if not name:
        return {"name": "", "model": "", "configured": False, "missing_model": True}
    model = _agent_model(resolved, name)
    configured = bool(model)
    return {
        "name": name,
        "model": model,
        "configured": configured,
        "missing_model": not configured,
    }


def models(paths=None):
    """Nutzbare Modelle aus dem OpenCode-Zustand (ohne fremde Anbieter)."""
    try:
        view = vibe_setup_opencode.state(paths=_resolved(paths))
    except Exception:  # pylint: disable=broad-exception-caught
        return []
    rows = view.get("models") if isinstance(view, dict) else []
    result = []
    for row in rows or []:
        if isinstance(row, dict) and row.get("usable"):
            result.append(row)
    return result


def view(paths=None):
    """GET-Antwort: frischer Status plus ausschließlich nutzbare Modelle."""
    resolved = _resolved(paths)
    return {"ok": True, "vibe_agent": status(resolved), "models": models(resolved)}


def _model_rows(paths):
    """Alle Modellzeilen des OpenCode-Zustands, nach Id."""
    try:
        opencode = vibe_setup_opencode.state(paths=_resolved(paths))
    except Exception:  # pylint: disable=broad-exception-caught
        return {}
    rows = opencode.get("models") if isinstance(opencode, dict) else []
    return {str(row.get("id") or ""): row for row in rows or [] if isinstance(row, dict)}


def create(body, paths=None):
    """Legt den globalen Vibe-Agenten an und übernimmt die Rolle ``vibe``."""
    resolved = _resolved(paths)
    body = body if isinstance(body, dict) else {}

    name = str(body.get("name") or "").strip()
    if not name or not NAME_RE.match(name):
        raise SetupVibeAgentError(
            400,
            "invalid_name",
            "Der Name darf nur a-z, 0-9, _ und - enthalten.",
        )

    model = str(body.get("model") or "").strip()
    if not model:
        raise SetupVibeAgentError(400, "model_missing", "Es ist kein Modell gewählt.")
    rows = _model_rows(resolved)
    row = rows.get(model)
    if row is not None and not row.get("usable"):
        raise SetupVibeAgentError(
            400,
            "model_not_usable",
            "Modell '" + model + "' ist nicht nutzbar (Anbieter nicht verbunden).",
        )
    if row is None:
        raise SetupVibeAgentError(400, "invalid_model", "Unbekanntes Modell: " + model)

    if os.path.exists(_agent_path(resolved, name)):
        raise SetupVibeAgentError(
            400,
            "name_exists",
            "Ein Agent mit diesem Namen existiert bereits: " + name,
        )

    prompt = body.get("prompt")
    prompt = prompt.strip() if isinstance(prompt, str) else ""
    if not prompt:
        prompt = DEFAULT_PROMPT

    # Reihenfolge und Rechte sind fest: primary, Schreiben/Shell erlaubt,
    # Subagenten vollständig freigegeben (``task: allow``).
    text = vibe_agents.agent_template(
        DESCRIPTION,
        mode=MODE,
        model=model,
        perm=PERMISSION_PRESET,
        prompt=prompt,
    )
    text = vibe_agent_rules.agent_render_task("global", text, [], allow_all=True)
    try:
        vibe_agents.agent_write("global", name, text, create=True)
        vibe_agents.agent_role_set(name, "vibe")
    except ValueError as error:
        raise SetupVibeAgentError(400, "write_failed", str(error)) from error

    # Der Vibe-Agent übernimmt seinen Platz im Standardteam; fehlende
    # Standardrollen und -agenten werden dabei ergänzt.
    vibe_setup_opencode.ensure_standard_setup(resolved, model=model)

    return {
        "ok": True,
        "action": "create",
        "name": name,
        "vibe_agent": status(resolved),
        "models": [row for row in rows.values() if row.get("usable")],
        "message": "Vibe-Agent angelegt.",
    }
