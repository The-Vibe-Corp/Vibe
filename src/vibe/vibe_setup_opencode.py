#!/usr/bin/env python3
"""OpenCode-Schritt des Erststart-Assistenten (GH-290 / ON-2).

Dieses Modul berechnet den Zustandsautomaten A–F (plus X für eine ungültige
Harness-Auswahl) für den OpenCode-Schritt und führt die zugehörigen
Schreibaktionen aus. Es macht keinen Modellaufruf, außer wenn ``test_request``
oder ``check_key`` ausdrücklich mit Zustimmung angefordert werden.

Sicherheit:

* Zugangsdaten werden nie zurückgegeben, protokolliert oder in Meldungen
  eingesetzt. ``add_key`` nimmt das Secret nur aus dem POST-Body entgegen.
* Installations- und Prüfbefehle laufen als Argumentliste ohne Shell.
* Alle Ausgaben werden begrenzt, damit Antworten klein bleiben.

Abhängigkeiten sind injizierbar, damit Tests ohne Netz, Modelle oder echte
Nutzerkonfiguration laufen. ``deps`` darf folgende Schlüssel überschreiben:

``probe(name, state_dir)``, ``models_state()``, ``auth_list()``,
``vault_key()``, ``vault_entries()``, ``vault_selected()``, ``which(name)``,
``harness_selection()``, ``selected_model()``, ``install(name)``,
``install_local(name)``, ``run_command(argv, timeout)``,
``apply_model(model, names)``,
``add_entry(name, provider, secret)``, ``select_entry(name)``,
``key_sync(state_dir, harness)`` und ``provider_catalog()``.

Der Anbieterkatalog kommt aus :mod:`vibe_providers`: Er liest den lokalen
OpenCode-models.dev-Cache und füllt fehlende Angaben aus einem eingebetteten
Fallback. Ohne Cache bleibt der Fallback aktiv; es gibt dabei keinen Netz-,
Prozess- oder Schreibzugriff.
"""

import datetime
import json
import os
import re
import shutil
import threading
import time
from pathlib import Path

from vibe import (
    vibe_agents,
    vibe_harness,
    vibe_keys,
    vibe_models,
    vibe_opencode,
    vibe_paths,
    vibe_providers,
    vibe_storage,
    vibe_teams,
)

STEP_ID = "opencode"
HARNESS_ID = "opencode"
SUPPORTED_HARNESSES = ("opencode",)
SHORT_LIMIT = 400
OUTPUT_LIMIT = 4000
AUTH_TIMEOUT = 10
TEST_TIMEOUT = 60
ANSI_RE = re.compile(r"\x1b\[[0-9;]*[A-Za-z]")
KEY_CHECK_FILE = "key_check.json"
KEY_CHECK_SCHEMA = 1
KEY_CHECK_RESULTS = ("pending", "ok", "rejected", "unchecked")
PROVIDER_CHECK_FILE = "provider_check.json"
MODEL_CHECK_FILE = "model_check.json"
CHECK_SCHEMA = 1
CHECK_RESULTS = ("ok", "failed", "unchecked")
MODEL_RE = re.compile(r"^model:[ \t]*(\S+)", re.M)
AUTH_COMMAND = ("auth", "list", "--standalone", "--format", "json")
TEST_PROMPT = "Reply with OK."
SECRET_FIELD_RE = re.compile(r'(?i)("(?:key|secret|token|api[_-]?key|apikey)"\s*:\s*")[^"]*(")')
SECRET_PREFIX_RE = re.compile(r"\bsk-[A-Za-z0-9._-]{8,}\b")
SECRET_LONG_RE = re.compile(r"\b[A-Za-z0-9+/=_-]{32,}\b")
REDACTED = "[entfernt]"
INSTALL_PERMISSION_RE = re.compile(
    r"(?i)eacces|permission denied|cannot write|schreibrecht|schreibzugriff"
)
INSTALL_PATH_RE = re.compile(r"(?i)npm error\s+path\s+(\S+)")
INSTALL_ANY_PATH_RE = re.compile(r"(/usr/local\S*)")

PROBE_STATUSES = ("ready", "missing", "timeout", "error", "unknown", "assumed")

# GH-492: Kurzer Cache der leichten Zugangsprüfung je Zustandsordner. Interne
# Aktionen verwerfen ihn sofort; externe Änderungen (Anmeldung, Schlüssel)
# werden spätestens nach dieser TTL sichtbar.
ACCESS_CACHE_TTL = 2.0
_ACCESS_CACHE = {}
_ACCESS_CACHE_LOCK = threading.Lock()

# Dokumentierte Standardagenten, die die Modellwahl anlegt, wenn noch keine
# coder-/reviewer-/tester-Datei existiert. Beschreibung und Prompt bleiben
# knapp; die Nutzer können sie anschließend in der Agentenverwaltung anpassen.
DEFAULT_AGENTS = {
    "coder": (
        "Setzt Aufgaben um und meldet knapp, was geändert wurde.",
        "Du setzt die übertragene Aufgabe um, prüfst das Ergebnis und meldest "
        "knapp, welche Dateien du geändert hast.",
    ),
    "reviewer": (
        "Prüft Änderungen unabhängig und belegt Befunde.",
        "Du prüfst die Änderungen unabhängig, belegst jeden Befund mit Datei "
        "und Stelle und änderst selbst keinen Code.",
    ),
    "tester": (
        "Schreibt und führt Tests aus und meldet das Ergebnis knapp.",
        "Du schreibst und führst Tests aus, prüfst die Änderungen gegen die "
        "Anforderungen und meldest das Ergebnis knapp.",
    ),
}

STATE_CODES = {
    "A": "opencode_missing",
    "B": "opencode_unreadable",
    "C": "opencode_assumed",
    "D": "access_missing",
    "E": "model_missing",
    "F": "ready",
    "X": "harness_error",
}

STATE_MESSAGES = {
    "A": "OpenCode ist nicht installiert.",
    "B": "OpenCode antwortet nicht. Vibe arbeitet deshalb nicht damit.",
    "C": "OpenCode meldet eine nur angenommene Version. Vibe nutzt sie mit "
    "Hinweis; Weiter bleibt erlaubt.",
    "D": "Noch kein Modellanbieter verbunden.",
    "E": "Wähle ein Modell.",
    "F": "OpenCode ist bereit.",
    "X": "Die Harness-Auswahl ist ungültig.",
}


class SetupOpenCodeError(Exception):
    """Fachlicher Fehler der OpenCode-Einrichtung mit stabilem Code."""

    def __init__(self, status, code, message, output=""):
        super().__init__(message)
        self.status = status
        self.code = code
        self.message = message
        self.output = output


# ---------- Hilfsfunktionen ----------
def _redact_secrets(text):
    """Entfernt typische Geheimnismuster aus Ausgaben und Fehlermeldungen."""
    value = SECRET_FIELD_RE.sub(r"\1" + REDACTED + r"\2", str(text or ""))
    value = SECRET_PREFIX_RE.sub(REDACTED, value)
    return SECRET_LONG_RE.sub(REDACTED, value)


def _short(text, limit=SHORT_LIMIT):
    """Begrenzt eine bereinigte Ausgabe auf ``limit`` Zeichen."""
    value = _redact_secrets(text).strip()
    return value if len(value) <= limit else value[: limit - 1] + "…"


def _call(dependency, *args, **kwargs):
    """Ruft eine injizierte Abhängigkeit auf oder liefert ihren festen Wert."""
    if callable(dependency):
        return dependency(*args, **kwargs)
    return dependency


def _text(value):
    """Sichere Zeichenkette ohne ``None``."""
    return value if isinstance(value, str) else ""


def _provider_of(model_id):
    """Anbieterkennung aus einer Modell-ID ``anbieter/modell``."""
    value = _text(model_id)
    if "/" not in value:
        return ""
    return value.split("/", 1)[0].strip()


def _model_name(model_id, detail):
    """Anzeigename eines Modells, sonst der letzte ID-Abschnitt."""
    name = _text(detail.get("name")) if isinstance(detail, dict) else ""
    if name:
        return name
    value = _text(model_id)
    return value.split("/", 1)[-1] if "/" in value else value


def _role_agent_names():
    """Konventionelle Agenten und ihre Rollenzuordnungen.

    Die Dateinamen ``coder``, ``tester`` und ``reviewer`` sind die
    dokumentierten Standardziele; zusätzlich werden global zugeordnete
    Agenten derselben Rollen geschrieben, wenn sie existieren.
    """
    names = ["coder", "tester", "reviewer"]
    try:
        roles = vibe_agents.profiles_load().get("rollen") or {}
    except Exception:  # pylint: disable=broad-exception-caught
        return names
    for role in ("coder", "tester", "reviewer"):
        for agent, value in roles.items():
            if value == role and agent not in names:
                names.append(agent)
    return names


def _model_agent_names(all_agents=False):
    """Agenten, die eine Modellwahl ohne ``all`` umstellen soll.

    Standardagenten (coder, tester, reviewer), der zentrale Vibe-Agent und
    global zugeordnete coder-/tester-/reviewer-Agenten. Mit ``all_agents`` kommen
    alle globalen Agenten hinzu, damit auch rollenlose Dateien mitgezogen
    werden.
    """
    names = ["coder", "tester", "reviewer"]
    for name in _role_agent_names():
        if name not in names:
            names.append(name)
    try:
        vibe_name = vibe_agents.vibe_agent_name()
    except Exception:  # pylint: disable=broad-exception-caught
        vibe_name = ""
    if vibe_name and vibe_name not in names:
        names.append(vibe_name)
    if all_agents:
        try:
            rows = vibe_agents.agents_all()
        except Exception:  # pylint: disable=broad-exception-caught
            rows = []
        for row in rows:
            if not isinstance(row, dict) or row.get("scope") != "global":
                continue
            name = _text(row.get("name"))
            if name and name not in names:
                names.append(name)
    return names


def _deviating_agent_names(model):
    """Globale Agenten mit gesetztem, aber abweichendem Modell."""
    try:
        rows = vibe_agents.agents_all()
    except Exception:  # pylint: disable=broad-exception-caught
        return []
    deviating = []
    for row in rows:
        if not isinstance(row, dict) or row.get("scope") != "global":
            continue
        value = _text(row.get("model")).strip()
        if not value or value == "-" or value == model:
            continue
        name = _text(row.get("name"))
        if name and name not in deviating:
            deviating.append(name)
    return deviating


def _selected_model_default(paths):
    """Erstes gesetztes Modell aus coder, reviewer, Vibe-Agent, Standardteam."""
    try:
        rows = [row for row in vibe_agents.agents_all() if row.get("scope") == "global"]
    except Exception:  # pylint: disable=broad-exception-caught
        rows = []

    def first_role(role):
        # Rollenzuordnung aus profiles.json, sonst der dokumentierte
        # Standarddateiname coder/reviewer.
        for row in rows:
            if row.get("role") == role or row.get("name") == role:
                model = _text(row.get("model"))
                if model and model != "-":
                    return model
        return ""

    for role in ("coder", "reviewer"):
        model = first_role(role)
        if model:
            return {"selected": model, "provider": _provider_of(model), "source": role}

    vibe_model = ""
    for row in rows:
        if row.get("is_vibe"):
            value = _text(row.get("model"))
            vibe_model = value if value != "-" else ""
            if vibe_model:
                return {
                    "selected": vibe_model,
                    "provider": _provider_of(vibe_model),
                    "source": "vibe",
                }
            break

    if vibe_teams.configured(paths.state):
        try:
            teams = vibe_teams.load(paths.state)["teams"]
        except (OSError, ValueError):
            teams = []
        for team in teams:
            if team.get("name") != vibe_teams.DEFAULT_TEAM:
                continue
            defaults = {
                row.get("name"): _text(row.get("model"))
                for row in rows
                if _text(row.get("model")) and row.get("model") != "-"
            }
            resolved = vibe_teams.resolve_models(team, defaults, vibe_model, HARNESS_ID)
            for entry in team.get("agents") or []:
                model = resolved["agents"].get(entry.get("name"), "")
                if model:
                    return {
                        "selected": model,
                        "provider": _provider_of(model),
                        "source": "team",
                    }
            for agent in vibe_teams.OPENCODE_AGENTS:
                model = (resolved["opencode"].get(agent) or {}).get("model", "")
                if model:
                    return {
                        "selected": model,
                        "provider": _provider_of(model),
                        "source": "team",
                    }
    return {"selected": "", "provider": "", "source": "none"}


def _create_default_agent(agent, model):
    """Legt den Standardagenten ``agent`` aus DEFAULT_AGENTS an."""
    description, prompt = DEFAULT_AGENTS[agent]
    # Der Coder ist der arbeitende Hauptagent; er und der Tester dürfen
    # schreiben und die Shell nutzen. Der Reviewer bleibt rein lesend.
    mode = "primary" if agent == "coder" else "subagent"
    perm = "voll" if agent in ("coder", "tester") else "lesen"
    text = vibe_agents.agent_template(
        description, mode=mode, model=model, perm=perm, prompt=prompt
    )
    vibe_agents.agent_write("global", agent, text, create=True)


def _default_agent_exists(name):
    """Wahr, wenn die globale Agentendatei für ``name`` existiert."""
    try:
        vibe_agents.agent_snapshot("global", name)
    except ValueError:
        return False
    return True


def _apply_model_default(paths):
    """Schreibt ein Modell in Rollen-Agenten und das Standardteam."""

    def agent_file_model(name):
        try:
            snapshot = vibe_agents.agent_snapshot("global", name)
        except ValueError:
            return ""
        match = MODEL_RE.search(snapshot.text)
        return match.group(1) if match else ""

    def apply(model, names):
        if isinstance(names, str):
            names = [names]
        updated = []
        for agent in names or []:
            try:
                snapshot = vibe_agents.agent_snapshot("global", agent)
            except ValueError:
                if agent in DEFAULT_AGENTS:
                    _create_default_agent(agent, model)
                    updated.append(agent)
                continue
            text = snapshot.text
            match = MODEL_RE.search(text)
            if match:
                new_text = text[: match.start(1)] + model + text[match.end(1) :]
            else:
                new_text = text.replace("\n---", "\nmodel: " + model + "\n---", 1)
            if new_text != text:
                vibe_agents.agent_write("global", agent, new_text, expected=snapshot.digest)
                if agent not in updated:
                    updated.append(agent)

        if names and vibe_teams.configured(paths.state):
            try:
                document = vibe_teams.load(paths.state)
            except (OSError, ValueError):
                document = None
            if document is not None:
                changed = False
                wanted = set(names)
                for team in document["teams"]:
                    if team.get("name") != vibe_teams.DEFAULT_TEAM:
                        continue
                    for entry in team.get("agents") or []:
                        name = entry.get("name")
                        if name not in wanted or entry.get("model") == model:
                            continue
                        before = entry.get("model") or agent_file_model(name)
                        entry["model"] = model
                        changed = True
                        if before != model and name not in updated:
                            updated.append(name)
                if changed:
                    vibe_teams.save(paths.state, document["teams"])
        return updated

    return apply


def ensure_standard_setup(paths, model=""):
    """Sichert Standardagenten, -rollen und das Standardteam der Einrichtung.

    Legt fehlende Standardagenten coder/reviewer/tester bei gesetztem Modell
    an, ordnet ihnen fehlende Rollen zu und ergänzt das Standardteam, ohne
    bestehende Agenten, Rollen, Einträge oder Modellüberschreibungen zu
    verändern. Fehler brechen die Einrichtung nicht ab; zurückgegeben werden
    die Namen der neu angelegten Agenten.
    """
    created = []
    standard = ("coder", "tester", "reviewer")
    model = _text(model).strip()

    for name in standard:
        try:
            exists = _default_agent_exists(name)
        except Exception:  # pylint: disable=broad-exception-caught
            continue
        if exists or not model:
            continue
        try:
            _create_default_agent(name, model)
        except Exception:  # pylint: disable=broad-exception-caught
            continue
        created.append(name)

    try:
        roles = vibe_agents.profiles_load().get("rollen") or {}
    except Exception:  # pylint: disable=broad-exception-caught
        roles = {}
    for name in standard:
        try:
            if not _default_agent_exists(name) or roles.get(name):
                continue
            vibe_agents.agent_role_set(name, name)
        except Exception:  # pylint: disable=broad-exception-caught
            continue

    try:
        document = vibe_teams.load(paths.state)
        teams = list(document.get("teams") or [])
        team = next(
            (item for item in teams if item.get("name") == vibe_teams.DEFAULT_TEAM),
            None,
        )
        changed = False
        if team is None:
            team = vibe_teams.normalize_team(
                {"name": vibe_teams.DEFAULT_TEAM, "agents": []}
            )
            teams.insert(0, team)
            changed = True
        present = {entry.get("name") for entry in team.get("agents") or []}
        try:
            vibe_name = vibe_agents.vibe_agent_name()
        except Exception:  # pylint: disable=broad-exception-caught
            vibe_name = ""
        if vibe_name and vibe_name not in present:
            team["agents"].insert(0, {"name": vibe_name, "model": ""})
            present.add(vibe_name)
            changed = True
        for name in standard:
            if name in present or not _default_agent_exists(name):
                continue
            team["agents"].append({"name": name, "model": ""})
            present.add(name)
            changed = True
        if changed:
            vibe_teams.save(paths.state, teams)
    except Exception:  # pylint: disable=broad-exception-caught
        pass

    return created


def _harness_selection_default(paths):
    """Liest die aktive Harness-Auswahl; die Schicht meldet Fehler selbst."""
    return {
        "selected": vibe_harness.read_selection(paths.state),
        "supported": list(SUPPORTED_HARNESSES),
        "error": "",
    }


def _providers_from_entry(item):
    """Liest eine Anbieterkennung aus einem Eintrag der Auth-Ausgabe."""
    if isinstance(item, str):
        value = item.strip()
        return value if value and not any(part.isspace() for part in value) else ""
    if isinstance(item, dict):
        for key in ("id", "provider", "providerID", "provider_id", "name"):
            value = item.get(key)
            if isinstance(value, str) and value.strip():
                return value.strip()
    return ""


def _parse_auth_output_details(output):
    """Liest Anbieter und belegte OAuth-Anbieter aus JSON oder Klartextausgabe.

    Die Methode einer Verbindung wird nur in der JSON-Form ausgewertet:
    ``method == "oauth"`` kennzeichnet eine echte Anmeldung, ``key`` einen
    hinterlegten Schlüssel. Im Klartext-Fallback bleibt die Methode unbekannt
    und wird nie als OAuth gemeldet.
    """
    text = ANSI_RE.sub("", str(output or ""))
    stripped = text.strip()
    providers = []
    oauth_providers = []

    def add(value, oauth=False):
        if value and value not in providers:
            providers.append(value)
        if oauth and value and value not in oauth_providers:
            oauth_providers.append(value)

    if stripped.startswith("["):
        try:
            data = json.loads(stripped)
        except ValueError:
            data = None
        if isinstance(data, list):
            for item in data:
                oauth = False
                if isinstance(item, dict):
                    connections = item.get("connections")
                    if isinstance(connections, list):
                        oauth = any(
                            isinstance(connection, dict) and connection.get("method") == "oauth"
                            for connection in connections
                        )
                add(_providers_from_entry(item), oauth)
            return providers, oauth_providers

    for line in text.splitlines():
        token = line.strip().split()[0] if line.strip() else ""
        token = token.strip(",;:")
        if not token:
            continue
        if token.startswith(("{", "[", "]", "}")):
            continue
        if token.lower() in ("no", "none", "not", "keine"):
            continue
        add(token)
    return providers, oauth_providers


def _parse_auth_output(output):
    """Liest Anbieter konservativ aus JSON oder zeilenweiser Klartextausgabe."""
    return _parse_auth_output_details(output)[0]


def _auth_list_default(deps):
    """Führt ``opencode auth list`` ohne Modellaufruf aus und liest Anbieter."""
    code, output = _call(deps["run_command"], [HARNESS_ID] + list(AUTH_COMMAND), AUTH_TIMEOUT)
    result = {
        "providers": [],
        "oauth_providers": [],
        "error": "",
        "output": _short(output, OUTPUT_LIMIT),
    }
    if code == 127:
        result["error"] = "OpenCode wurde nicht gefunden (PATH prüfen oder installieren)."
    elif code == 124:
        result["error"] = (
            "Zeitüberschreitung: 'opencode auth list' antwortet nicht innerhalb von "
            + str(AUTH_TIMEOUT)
            + " s."
        )
    elif code != 0:
        result["error"] = (
            "'opencode auth list' endete mit Exit " + str(code) + ": " + _short(output)
        )
    else:
        providers, oauth_providers = _parse_auth_output_details(output)
        result["providers"] = providers
        result["oauth_providers"] = oauth_providers
    return result


def _resolve_deps(paths, overrides=None):
    """Ergänzt injizierte Abhängigkeiten um produktive Standardwerte."""
    deps = dict(overrides or {})
    deps.setdefault("run_command", vibe_opencode.run_command)
    deps.setdefault("which", shutil.which)
    deps.setdefault("models_state", vibe_models.models_state)
    # GH-419: Nach erfolgreichem Key-Sync wird der Modell-Cache aufgefrischt;
    # sonst bleibt auf frischen Installationen der alte Cache ohne Anbieter.
    deps.setdefault("models_refresh", vibe_models.models_refresh)
    deps.setdefault("vault_key", lambda: vibe_keys.vault_key(state_dir=paths.state))
    deps.setdefault("ensure_vault_key", lambda: vibe_keys.ensure_vault_key(paths.state))
    deps.setdefault("probe", vibe_harness.probe)
    deps.setdefault("npm_prefix", lambda: vibe_harness.user_npm_prefix())

    def _install_default(name):
        return vibe_harness.install(
            name, npm_prefix=_call(deps["npm_prefix"])
        )

    deps.setdefault("install", _install_default)
    deps.setdefault("install_local", vibe_harness.install_local)
    deps.setdefault("harness_selection", lambda: _harness_selection_default(paths))
    deps.setdefault("auth_list", lambda: _auth_list_default(deps))
    deps.setdefault("vault_entries", lambda: vibe_keys.list_entries(paths.state))
    deps.setdefault("vault_selected", lambda: vibe_keys.selected_entry(paths.state))
    deps.setdefault("selected_model", lambda: _selected_model_default(paths))
    deps.setdefault("provider_catalog", lambda: vibe_providers.catalog())
    deps.setdefault(
        "add_entry",
        lambda name, provider, secret: vibe_keys.add_entry(paths.state, name, provider, secret),
    )
    deps.setdefault("select_entry", lambda name: vibe_keys.select_entry(paths.state, name))
    deps.setdefault("apply_model", _apply_model_default(paths))
    # GH-373/GH-419: Der gewählte Tresoreintrag wird in den OpenCode-Store
    # synchronisiert; die Registrierung bleibt bestehen.
    deps.setdefault("key_sync", lambda state_dir, harness: vibe_keys.sync(state_dir, harness))
    return deps


def _now_iso():
    """Zeitstempel der Schlüsselprüfung; ohne Geheimnis oder Umgebungsdaten."""
    return datetime.datetime.now(datetime.timezone.utc).isoformat()


def _key_check_record(name, provider, result, reason=""):
    """Baut den öffentlichen Prüfdatensatz ohne Schlüssel oder Chiffrat."""
    return {
        "schema": KEY_CHECK_SCHEMA,
        "name": _text(name),
        "provider": _text(provider),
        "result": _text(result),
        "reason": _text(reason),
        "checked_at": _now_iso(),
    }


def _read_key_check(paths):
    """Liest den letzten Prüfstand; fehlende oder defekte Dateien gelten leer."""
    target = Path(paths.state) / KEY_CHECK_FILE
    try:
        data = json.loads(target.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(data, dict) or data.get("schema") != KEY_CHECK_SCHEMA:
        return None
    result = _text(data.get("result"))
    name = _text(data.get("name"))
    provider = _text(data.get("provider"))
    if result not in KEY_CHECK_RESULTS or not name or not provider:
        return None
    return {
        "schema": KEY_CHECK_SCHEMA,
        "name": name,
        "provider": provider,
        "result": result,
        "reason": _text(data.get("reason")),
        "checked_at": _text(data.get("checked_at")),
    }


def _write_key_check(paths, record):
    """Speichert den Prüfstand atomar mit Rechten 0600 im Zustandsordner."""
    vibe_keys._write_private_json(Path(paths.state) / KEY_CHECK_FILE, record)


def _write_key_check_pending(paths, name, provider):
    """Speichert das ``pending``-Prüfergebnis für den Schlüssel."""
    _write_key_check(paths, _key_check_record(name, provider, "pending"))


def _write_key_check_pending_for_selected(paths, resolved_deps, name="", provider=""):
    """Schreibt das ``pending``-Prüfergebnis für einen Tresoreintrag.

    Ohne ``name`` und ``provider`` gilt der aktuell gewählte Tresoreintrag.
    """
    if not (name and provider):
        selected = None
        try:
            raw = _call(resolved_deps["vault_selected"])
            if isinstance(raw, dict):
                selected = raw
        except Exception:  # pylint: disable=broad-exception-caught
            selected = None
        if selected is None:
            try:
                selected = vibe_keys.selected_entry(paths.state)
            except Exception:  # pylint: disable=broad-exception-caught
                selected = None
        if isinstance(selected, dict):
            name = _text(selected.get("name"))
            provider = _text(selected.get("provider"))
    if name and provider:
        _write_key_check_pending(paths, _text(name), _text(provider))


def _provider_check_record(provider, model, result, reason="", error=""):
    """Baut den öffentlichen Anbieter-Prüfdatensatz ohne Geheimnis."""
    return {
        "schema": CHECK_SCHEMA,
        "provider": _text(provider),
        "result": _text(result),
        "reason": _text(reason),
        "error": _text(error),
        "model": _text(model),
        "checked_at": _now_iso(),
    }


def _model_check_record(model, result, reason="", error=""):
    """Baut den öffentlichen Modell-Prüfdatensatz ohne Geheimnis."""
    return {
        "schema": CHECK_SCHEMA,
        "model": _text(model),
        "result": _text(result),
        "reason": _text(reason),
        "error": _text(error),
        "checked_at": _now_iso(),
    }


def _read_check_map(paths, filename, field):
    """Liest eine Prüfdatei tolerant; fehlende oder defekte Dateien gelten leer."""
    target = Path(paths.state) / filename
    try:
        data = json.loads(target.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    if not isinstance(data, dict) or data.get("schema") != CHECK_SCHEMA:
        return {}
    entries = data.get(field)
    if not isinstance(entries, dict):
        return {}
    checks = {}
    for key, item in entries.items():
        if not isinstance(item, dict) or not isinstance(key, str) or not key:
            continue
        result = _text(item.get("result"))
        if result not in CHECK_RESULTS:
            continue
        record = {
            "schema": CHECK_SCHEMA,
            "result": result,
            "reason": _text(item.get("reason")),
            "error": _text(item.get("error")),
            "checked_at": _text(item.get("checked_at")),
        }
        if field == "providers":
            record["provider"] = _text(item.get("provider")) or key
            record["model"] = _text(item.get("model"))
        else:
            record["model"] = _text(item.get("model")) or key
        checks[key] = record
    return checks


def _write_check_map(paths, filename, field, identifier, record):
    """Speichert einen Prüfdatensatz atomar mit Rechten 0600."""
    checks = _read_check_map(paths, filename, field)
    checks[_text(identifier)] = record
    payload = {"schema": CHECK_SCHEMA, field: checks}
    vibe_keys._write_private_json(Path(paths.state) / filename, payload)


def _read_provider_checks(paths):
    """Liest die gespeicherten Anbieter-Prüfungen."""
    return _read_check_map(paths, PROVIDER_CHECK_FILE, "providers")


def _read_model_checks(paths):
    """Liest die gespeicherten Modell-Prüfungen."""
    return _read_check_map(paths, MODEL_CHECK_FILE, "models")


def _write_provider_check(paths, record):
    """Schreibt den Anbieter-Prüfdatensatz."""
    _write_check_map(
        paths, PROVIDER_CHECK_FILE, "providers", record.get("provider"), record
    )


def _write_model_check(paths, record):
    """Schreibt den Modell-Prüfdatensatz."""
    _write_check_map(paths, MODEL_CHECK_FILE, "models", record.get("model"), record)


def _public_check(record):
    """Öffentliche Prüfansicht ohne Schemafeld."""
    if not isinstance(record, dict):
        return None
    result = _text(record.get("result"))
    if result not in CHECK_RESULTS:
        return None
    return {
        "result": result,
        "reason": _text(record.get("reason")),
        "error": _text(record.get("error")),
        "checked_at": _text(record.get("checked_at")),
    }


# ---------- GET-Zustand ----------
def _harness_view(deps):
    """Harness-Auswahl; ein Fehler wird gemeldet, nie still ersetzt."""
    try:
        data = _call(deps["harness_selection"])
    except Exception as error:  # pylint: disable=broad-exception-caught
        return {
            "selected": "",
            "supported": list(SUPPORTED_HARNESSES),
            "error": _short(error),
        }
    if not isinstance(data, dict):
        return {
            "selected": "",
            "supported": list(SUPPORTED_HARNESSES),
            "error": "Die Harness-Auswahl ist unlesbar.",
        }
    selected = _text(data.get("selected"))
    error = _text(data.get("error"))
    if not error and selected != HARNESS_ID:
        error = (
            "Der Assistent unterstützt nur OpenCode. Aktiver Harness: "
            + (selected or "unbekannt")
            + "."
        )
    return {
        "selected": selected,
        "supported": list(SUPPORTED_HARNESSES),
        "error": _short(error),
    }


def _probe_view(deps, paths):
    """Normalisiert das OpenCode-Probe-Ergebnis für die API."""
    try:
        raw = _call(deps["probe"], HARNESS_ID, paths.state)
    except Exception as error:  # pylint: disable=broad-exception-caught
        raw = {
            "status": "error",
            "message": "OpenCode konnte nicht geprüft werden: " + str(error),
        }
    if not isinstance(raw, dict):
        raw = {"status": "error", "message": "OpenCode lieferte keine Prüfantwort."}
    status = _text(raw.get("status"))
    if status not in PROBE_STATUSES:
        status = "error"
    installed = bool(raw.get("installed"))
    if status in ("ready", "assumed", "unknown"):
        installed = True
    version = _text(raw.get("version"))
    assumed = status == "assumed" or bool(raw.get("assumed"))
    message = _text(raw.get("message"))
    if status == "missing":
        message = "OpenCode ist nicht installiert."
    elif status == "assumed":
        message = STATE_MESSAGES["C"]
    elif status == "ready":
        message = message or (
            "OpenCode " + version + " ist vorhanden."
            if version
            else "OpenCode ist vorhanden, die Version ist aber nicht lesbar."
        )
    elif not message:
        message = "OpenCode antwortet nicht."
    return {
        "installed": installed,
        "version": version,
        "status": status,
        "message": _short(message, OUTPUT_LIMIT),
        "assumed": assumed,
        "_raw_message": _short(raw.get("message"), OUTPUT_LIMIT),
    }


def _vault_view(deps):
    """Tresorstatus ohne Schlüssel oder Chiffrat."""
    try:
        key = _call(deps["vault_key"])
    except Exception as error:  # pylint: disable=broad-exception-caught
        key = None
        key_error = str(error)
    else:
        key_error = ""

    entries = []
    error = key_error
    try:
        for entry in _call(deps["vault_entries"]) or []:
            if not isinstance(entry, dict):
                continue
            entries.append(
                {
                    "name": _text(entry.get("name")),
                    "provider": _text(entry.get("provider")),
                    "masked": _text(entry.get("masked")),
                }
            )
    except Exception as caught:  # pylint: disable=broad-exception-caught
        error = error or str(caught)

    selected = None
    try:
        raw = _call(deps["vault_selected"])
        if isinstance(raw, dict):
            selected = {
                "name": _text(raw.get("name")),
                "provider": _text(raw.get("provider")),
            }
    except Exception as caught:  # pylint: disable=broad-exception-caught
        error = error or str(caught)

    return {
        "available": bool(key),
        "entries": entries,
        "selected": selected,
        "error": _short(error),
    }


def _catalog_view(raw):
    """Normalisiert den Anbieterkatalog; ein Fehler bleibt für ``state`` folgenlos."""
    entries = []
    seen = set()
    source = "embedded"
    if isinstance(raw, dict):
        if raw.get("source") == "opencode":
            source = "opencode"
        for item in raw.get("providers") or []:
            if not isinstance(item, dict):
                continue
            provider_id = _text(item.get("id")).strip()
            if not provider_id or provider_id in seen:
                continue
            seen.add(provider_id)
            entries.append(
                {
                    "id": provider_id,
                    "name": _text(item.get("name")).strip() or provider_id,
                    "doc": _text(item.get("doc")).strip(),
                }
            )
    return {"providers": entries, "source": source}


_CATALOG_FALLBACK_ORDER = {
    entry["id"]: index for index, entry in enumerate(vibe_providers.EMBEDDED_CATALOG)
}
_CATALOG_PRIORITY = {HARNESS_ID: 0, "opencode-go": 1}


def _catalog_sort_key(row):
    """Verbundene zuerst, dann Harness/Gefährte, Fallback-Reihenfolge, Alphabet."""
    provider_id = row["id"]
    priority = _CATALOG_PRIORITY.get(provider_id)
    if priority is None:
        priority = 2 if provider_id in _CATALOG_FALLBACK_ORDER else 3
    return (
        0 if row.get("connected") else 1,
        priority,
        _CATALOG_FALLBACK_ORDER.get(provider_id, len(_CATALOG_FALLBACK_ORDER)),
        provider_id,
    )


def _catalog_rows(catalog, extra_ids, connected):
    """Katalogeinträge inklusive verbundener Extra-Anbieter, dedupliziert."""
    rows = []
    seen = set()

    def add(provider_id, name, doc):
        if provider_id and provider_id not in seen:
            seen.add(provider_id)
            rows.append(
                {
                    "id": provider_id,
                    "name": name or provider_id,
                    "doc": doc or "",
                    "connected": provider_id in connected,
                }
            )

    for entry in catalog.get("providers") or []:
        add(entry["id"], entry.get("name"), entry.get("doc"))
    for provider in extra_ids:
        add(provider, "", "")
    rows.sort(key=_catalog_sort_key)
    return rows


def _auth_providers(auth):
    """Anbieter aus der Anmeldeliste ohne leere oder fremde Einträge."""
    return [value for value in (auth.get("providers") or []) if isinstance(value, str) and value]


def _oauth_providers(auth):
    """OAuth-belegte Anbieter aus der JSON-Anmeldeliste; fehlend heißt leer."""
    values = auth.get("oauth_providers") or []
    if not isinstance(values, (list, tuple)):
        return []
    return [value for value in values if isinstance(value, str) and value]


def _vault_provider(vault):
    """Anbieter des ausgewählten Tresoreintrags, sonst eine leere Zeichenkette."""
    selected = vault.get("selected")
    return _text(selected.get("provider")) if isinstance(selected, dict) else ""


def _connected_providers(auth, vault):
    """Verbundene Anbieter ausschließlich aus der OpenCode-Anmeldeliste."""
    return set(_auth_providers(auth))


def _matching_key_check(selected, key_check):
    """Passender Prüfdatensatz zum gewählten Tresoreintrag oder ``None``."""
    if not isinstance(selected, dict) or not isinstance(key_check, dict):
        return None
    if (
        _text(key_check.get("name")) != _text(selected.get("name"))
        or _text(key_check.get("provider")) != _text(selected.get("provider"))
    ):
        return None
    return dict(key_check)


def _gated_connected_providers(auth, vault, key_check=None):
    """Verbundene Anbieter mit dem GH-373-Gate für Quelle ``vault``.

    Gilt nur für den aktuell gewählten Tresoreintrag bei verfügbarem Tresor;
    ein passender, nicht bestandener Datensatz trennt den Tresor-Anbieter vom
    Zugang. Liefert ``(connected, matching_check)``.
    """
    connected = _connected_providers(auth, vault)
    selected = vault.get("selected")
    matching_check = None
    if selected and vault.get("available"):
        matching_check = _matching_key_check(selected, key_check)
        if matching_check is not None and matching_check.get("result") != "ok":
            # Der gewählte Tresoreintrag gilt erst nach bestandener Prüfung
            # als verbunden; Modellzeilen und Testanfragen folgen dieser Menge.
            connected.discard(_vault_provider(vault))
    return connected, matching_check


def _keyless_free_models(models_state, blocked_provider=""):
    """Nutzbare keylose Free-Modelle des OpenCode-Harness.

    Erlaubt sind ausschließlich Modelle mit Anbieter ``opencode``, bekanntem
    Katalogdetail mit Preis ``kostenlos`` und aktivem Status in der
    Live-Modellliste. Ein blockierter Anbieter (GH-373-Gate) sperrt seine
    Modelle auch hier. Liefert eine sortierte Liste von Modell-IDs.
    """
    info = models_state.get("info")
    if not isinstance(info, dict):
        return []
    live = [str(model) for model in (models_state.get("models") or [])]
    blocked = blocked_provider == HARNESS_ID
    if blocked:
        return []
    keyless = []
    for model_id in live:
        if _provider_of(model_id) != HARNESS_ID:
            continue
        detail = info.get(model_id)
        if not isinstance(detail, dict):
            continue
        if not vibe_models.is_free(detail):
            continue
        if (_text(detail.get("id_status")) or _text(detail.get("status"))) == "entfernt":
            continue
        keyless.append(model_id)
    return sorted(keyless)


def _blocked_keyless_provider(vault, matching_check):
    """Vom GH-373-Gate gesperrter Anbieter für keylose Modelle."""
    if (
        isinstance(matching_check, dict)
        and matching_check.get("result") != "ok"
    ):
        return _vault_provider(vault)
    return ""


def _access_view(auth, vault, models_state, catalog, key_check=None,
                 provider_checks=None, allow_keyless=True):
    """Anbieter, Katalog und Zugangsquelle ohne Geheimnisse."""
    provider_checks = provider_checks if isinstance(provider_checks, dict) else {}
    auth_providers = _auth_providers(auth)
    oauth_providers = _oauth_providers(auth)
    selected = vault.get("selected")
    vault_provider = _vault_provider(vault)
    model_providers = []
    for model_id in models_state.get("models") or []:
        provider = _provider_of(model_id)
        if provider and provider not in model_providers:
            model_providers.append(provider)

    ids = []

    def add(provider):
        if provider and provider not in ids:
            ids.append(provider)

    add(HARNESS_ID)
    for provider in auth_providers:
        add(provider)
    add(vault_provider)
    for provider in model_providers:
        add(provider)

    if selected and vault.get("available"):
        source = "vault"
    elif auth_providers:
        source = "opencode"
    else:
        source = "none"

    # GH-373: Der Prüfstand gilt nur für den aktuell gewählten Tresoreintrag
    # bei Quelle ``vault``. Ohne passenden Datensatz bleibt das bisherige
    # Verhalten unverändert; ein nicht bestandener Datensatz trennt den
    # Tresor-Anbieter vom Zugang (Zustand D).
    connected, matching_check = _gated_connected_providers(auth, vault, key_check)
    if source != "vault":
        matching_check = None
    # GH-490: Keylose Free-Modelle des Harness verbinden den Zugang ohne
    # Anmeldung/Tresor; das GH-373-Gate sperrt sie für den betroffenen Anbieter.
    keyless_models = (
        _keyless_free_models(
            models_state, _blocked_keyless_provider(vault, matching_check)
        )
        if allow_keyless else []
    )
    if source == "none" and keyless_models:
        source = "keyless"

    catalog_rows = _catalog_rows(catalog, ids, connected)
    labels = {row["id"]: row["name"] for row in catalog_rows}

    def provider_check(provider):
        explicit = provider_checks.get(provider)
        if isinstance(explicit, dict):
            view = _public_check(explicit)
            if view is not None:
                return view
        # Der Schlüsselprüfstand desselben Tresoreintrags gilt für dessen Anbieter.
        if matching_check and _text(matching_check.get("provider")) == provider:
            mapped = {
                "ok": ("ok", ""),
                "rejected": (
                    "failed",
                    _text(matching_check.get("reason")) or "auth_error",
                ),
                "unchecked": ("unchecked", _text(matching_check.get("reason"))),
            }.get(_text(matching_check.get("result")))
            if mapped:
                return _public_check(
                    {
                        "result": mapped[0],
                        "reason": mapped[1],
                        "error": "",
                        "checked_at": _text(matching_check.get("checked_at")),
                    }
                )
        return None

    rows = []
    for provider in ids:
        if provider == HARNESS_ID:
            # Der Harness trägt einen festen Anzeigenamen, auch ohne Katalogeintrag.
            label = labels.get(provider) or "OpenCode"
        else:
            label = labels.get(provider) or provider
        check = provider_check(provider)
        rows.append(
            {
                "id": provider,
                "label": label,
                "connected": provider in connected,
                "oauth": provider in oauth_providers,
                "check": check,
                "reachable": bool(check and check.get("result") == "ok"),
            }
        )

    provider_row_reachable = any(row["reachable"] for row in rows)
    return {
        "connected": bool(connected) or bool(keyless_models),
        # Ein keyloses Free-Modell macht den Zugang erreichbar, wenn kein
        # verbundener Anbieter mit eigenem Prüfurteil existiert; ein
        # fehlgeschlagener Anbieter-Check bleibt so sichtbar nicht erreichbar.
        "reachable": provider_row_reachable
        or (bool(keyless_models) and not connected),
        "keyless": bool(keyless_models),
        "keyless_models": keyless_models,
        "providers": rows,
        "catalog": catalog_rows,
        "catalog_source": catalog.get("source", "embedded"),
        "source": source,
        "selected_key": dict(selected) if isinstance(selected, dict) else None,
        "auth_error": _short(auth.get("error")),
        "check": matching_check,
    }


def _models_view(models_state, connected, provider_checks=None, model_checks=None,
                 keyless=None):
    """Modellzeilen mit Verfügbarkeit, Nutzbarkeit, Preis und Datenbedingungen."""
    provider_checks = provider_checks if isinstance(provider_checks, dict) else {}
    model_checks = model_checks if isinstance(model_checks, dict) else {}
    keyless_set = set(keyless or [])
    info = models_state.get("info") if isinstance(models_state.get("info"), dict) else {}
    live = [str(model) for model in (models_state.get("models") or [])]
    live_set = set(live)
    rows = []
    for model_id in live:
        detail = info.get(model_id) if isinstance(info.get(model_id), dict) else {}
        provider = _provider_of(model_id)
        price = detail.get("preis") if isinstance(detail.get("preis"), dict) else {}
        price_unknown = (
            not price
            or _text(price.get("status")) in ("", "unbekannt")
            or _text(price.get("text")) in ("", "unbekannt")
        )
        price_label = (
            _text(price.get("text")) or vibe_models.price_text(price) if price else "unbekannt"
        )
        data_terms = vibe_models.model_value(detail, "fakten", "daten") if detail else "unbekannt"
        id_status = _text(detail.get("id_status")) or _text(detail.get("status"))
        provider_connected = provider in connected
        keyless_flag = (
            model_id in keyless_set and id_status != "entfernt"
        )
        available = model_id in live_set or not live
        usable = (
            (provider_connected or keyless_flag)
            and id_status != "entfernt"
            and available
        )
        reason = ""
        if id_status == "entfernt":
            reason = "model_removed"
        elif not available:
            reason = "model_unavailable"
        elif not usable:
            reason = "provider_not_connected"
        provider_check = _public_check(provider_checks.get(provider))
        check = _public_check(model_checks.get(model_id))
        rows.append(
            {
                "id": model_id,
                "provider": provider,
                "name": _model_name(model_id, detail),
                "provider_connected": provider_connected,
                "available": available,
                "usable": usable,
                "keyless": bool(keyless_flag),
                "free": vibe_models.is_free(detail) if detail else False,
                "price": price_label,
                "price_unknown": price_unknown,
                "data_terms": data_terms or "unbekannt",
                "reason": reason,
                "provider_check": provider_check,
                "check": check,
                "provider_reachable": bool(
                    provider_check and provider_check.get("result") == "ok"
                ),
                "verified": bool(check and check.get("result") == "ok"),
            }
        )
    return rows


def _install_view(deps, probe):
    """Installationsstatus und -befehl als Argumentliste."""
    try:
        npm = bool(_call(deps["which"], "npm"))
    except Exception:  # pylint: disable=broad-exception-caught
        npm = False
    npm_prefix = None
    if not probe.get("installed") and "npm_prefix" in deps:
        try:
            npm_prefix = _call(deps["npm_prefix"])
        except Exception:  # pylint: disable=broad-exception-caught
            npm_prefix = None
    try:
        plan = vibe_harness.setup_plan(
            HARNESS_ID,
            which=lambda binary: _call(deps["which"], binary),
            npm_prefix=npm_prefix,
        )
        command = [str(part) for part in (plan.get("install_command") or [])]
    except Exception:  # pylint: disable=broad-exception-caught
        info = vibe_harness.definition(HARNESS_ID)
        command = []
        if not probe.get("installed"):
            command = ["npm", "install", "-g", info["npm_package"]]
            if npm_prefix:
                command += ["--prefix", str(npm_prefix)]
    message = ""
    if not npm:
        message = "npm ist nicht verfügbar. Installiere OpenCode als Systempaket (siehe Handbuch)."
    return {"npm": npm, "command": command, "message": message}


def _read_auth(resolved_deps):
    """Liest die Anmeldeliste; ein Fehler bleibt eine leere Liste."""
    try:
        auth = _call(resolved_deps["auth_list"])
    except Exception as error:  # pylint: disable=broad-exception-caught
        auth = {"providers": [], "oauth_providers": [], "error": str(error), "output": ""}
    if not isinstance(auth, dict):
        auth = {
            "providers": [],
            "oauth_providers": [],
            "error": "Auth-Ausgabe unlesbar.",
            "output": "",
        }
    return auth


def _read_models_state(resolved_deps):
    """Liest den lokalen Modellkatalog; ein Fehler bleibt eine leere Liste."""
    try:
        models_state = _call(resolved_deps["models_state"])
    except Exception as error:  # pylint: disable=broad-exception-caught
        models_state = {"models": [], "providers": [], "stand": "", "error": str(error)}
    if not isinstance(models_state, dict):
        models_state = {"models": [], "providers": [], "stand": "", "error": ""}
    return models_state


def _cached_models_state(paths):
    """Liest den Modellstand ausschließlich aus dem persistierten Cache."""
    empty = {
        "models": [],
        "providers": [],
        "stand": "",
        "error": "",
        "info": {},
        "info_unvollstaendig": [],
    }
    try:
        snapshot = vibe_storage.read_snapshot(paths.models_cache_file)
    except Exception:  # pylint: disable=broad-exception-caught
        return empty
    if not snapshot.exists:
        return empty
    try:
        data = json.loads(snapshot.text)
    except (TypeError, ValueError):
        return empty
    if not isinstance(data, dict) or not isinstance(data.get("models"), list):
        return empty
    info = data.get("info")
    if not isinstance(info, dict):
        info = {}
    incomplete = data.get("info_unvollstaendig")
    if not isinstance(incomplete, list):
        incomplete = []
    providers = data.get("providers")
    if not isinstance(providers, list):
        providers = []
    return {
        "models": [str(model) for model in data["models"]],
        "providers": [str(provider) for provider in providers],
        "stand": str(data.get("stand") or ""),
        "error": "",
        "info": info,
        "info_unvollstaendig": [str(model) for model in incomplete],
    }


def model_warning(model, paths=None, deps=None):
    """Leichter Warnhinweis für ein bekannt nicht nutzbares Modell.

    Nutzt ausschließlich den persistierten Modellsnapshot (oder eine
    injizierte ``models_state``) und die Anmeldeliste; Probe, Tresor,
    Anbieterkatalog, Schlüsselprüfung, Modellauswahl und Live-Modelllisting
    werden nicht berührt. Strikt fail-open: Lesefehler, unbekannte oder leere
    Modelle ergeben ``""``.
    """
    value = model.strip() if isinstance(model, str) else ""
    if not value:
        return ""
    try:
        resolved = paths or vibe_paths.current()
        overrides = dict(deps or {})
        resolved_deps = {
            "run_command": overrides.get("run_command", vibe_opencode.run_command),
        }
        if overrides.get("auth_list") is None:
            resolved_deps["auth_list"] = lambda: _auth_list_default(resolved_deps)
        else:
            resolved_deps["auth_list"] = overrides["auth_list"]
        if "models_state" in overrides:
            models_state = _read_models_state({"models_state": overrides["models_state"]})
        else:
            models_state = _cached_models_state(resolved)
        auth = _read_auth(resolved_deps)
        connected = set(_auth_providers(auth))
        keyless = _keyless_free_models(models_state)
        rows = _models_view(models_state, connected, keyless=keyless)
    except Exception:  # pylint: disable=broad-exception-caught
        return ""
    for row in rows:
        if not isinstance(row, dict) or row.get("id") != value:
            continue
        if row.get("usable"):
            return ""
        reason = _text(row.get("reason")).strip() or "nicht nutzbar"
        return "Warnung: Modell " + value + " ist nicht nutzbar (" + reason + ")."
    return ""


def _read_catalog(resolved_deps):
    """Liest den Anbieterkatalog; ein defekter Katalog bricht nie ab."""
    try:
        return _catalog_view(_call(resolved_deps["provider_catalog"]))
    except Exception:  # pylint: disable=broad-exception-caught
        return {"providers": [], "source": "embedded"}


def state(paths=None, deps=None):
    """Berechnet den OpenCode-Zustand read-only (keine Schreibvorgänge)."""
    resolved = paths or vibe_paths.current()
    resolved_deps = _resolve_deps(resolved, deps)
    harness = _harness_view(resolved_deps)
    probe = _probe_view(resolved_deps, resolved)
    auth = _read_auth(resolved_deps)
    vault = _vault_view(resolved_deps)
    models_state = _read_models_state(resolved_deps)
    catalog = _read_catalog(resolved_deps)
    key_check = _read_key_check(resolved)
    provider_checks = _read_provider_checks(resolved)
    model_checks = _read_model_checks(resolved)

    # GH-490: Keylose Modelle zählen nur, wenn die CLI nutzbar ist; ein
    # Cache-Treffer in Zustand A/B/X öffnet keinen Zugang ohne Installation.
    cli_usable = (
        not harness["error"]
        and probe["status"] in ("ready", "assumed")
        and bool(probe["version"])
    )
    access = _access_view(
        auth, vault, models_state, catalog, key_check, provider_checks,
        allow_keyless=cli_usable,
    )
    connected = {row["id"] for row in access["providers"] if row.get("connected")}
    models = _models_view(
        models_state, connected, provider_checks, model_checks,
        keyless=access["keyless_models"],
    )

    try:
        selected = _call(resolved_deps["selected_model"])
    except Exception:  # pylint: disable=broad-exception-caught
        selected = {"selected": "", "provider": "", "source": "none"}
    if not isinstance(selected, dict):
        selected = {"selected": "", "provider": "", "source": "none"}
    selected_model = _text(selected.get("selected"))
    model_view = {
        "selected": selected_model,
        "provider": _text(selected.get("provider")) or _provider_of(selected_model),
        "source": _text(selected.get("source")) or ("none" if not selected_model else ""),
    }

    install = _install_view(resolved_deps, probe)

    if harness["error"]:
        letter = "X"
    elif probe["status"] == "missing":
        letter = "A"
    elif probe["status"] in ("timeout", "error", "unknown"):
        letter = "B"
    elif probe["status"] in ("ready", "assumed") and not probe["version"]:
        letter = "B"
    elif not access["connected"]:
        letter = "D"
    elif probe["assumed"]:
        letter = "C"
    else:
        # GH-339: Ein verbundener Anbieter genügt. Die Modellwahl ist optional
        # und blockiert den Schritt nicht mehr (früher Zustand E).
        letter = "F"

    hints = ["only_opencode"]
    if access["source"] == "opencode":
        hints.append("oauth_sandbox")
    if not vault["available"]:
        hints.append("vault_key_missing")
    if letter == "A" and not install["npm"]:
        hints.append("install_without_npm")
    if probe["assumed"]:
        hints.append("version_assumed")
    if any(
        row.get("connected") and row.get("check") is None
        for row in access["providers"]
    ):
        hints.append("provider_unchecked")

    opencode = {
        "installed": probe["installed"],
        "version": probe["version"],
        "status": probe["status"],
        "message": probe["message"],
        "assumed": probe["assumed"],
    }
    if letter == "X":
        message = harness["error"]
    elif letter in ("A", "B", "C"):
        message = opencode["message"]
    else:
        message = STATE_MESSAGES[letter]

    # Grund für eine leere Modellliste an die Oberfläche weiterreichen. Die
    # bestehenden Felder bleiben unverändert.
    models_error = _short(models_state.get("error"), OUTPUT_LIMIT)
    models_warning = _short(
        models_state.get("warning") or models_state.get("hinweis"), OUTPUT_LIMIT
    )

    return {
        "ok": True,
        "state": letter,
        "state_code": STATE_CODES[letter],
        "harness": harness,
        "opencode": opencode,
        "access": access,
        "model": model_view,
        "models": models,
        "models_error": models_error,
        "models_warning": models_warning,
        "vault": vault,
        "install": install,
        "hints": hints,
        "original": {
            "opencode": _short(probe["_raw_message"]),
            "auth": _short(auth.get("output")),
            "npm": "",
        },
        "message": message,
    }


def forget_access_cache():
    """Verwirft den zwischengespeicherten Zugangsstatus (GH-492)."""
    with _ACCESS_CACHE_LOCK:
        _ACCESS_CACHE.clear()


def _compute_access_connected(resolved, resolved_deps):
    """Leichte Zugangsprüfung ohne vollen Zustand; Fehler ergeben ``False``."""
    harness = _harness_view(resolved_deps)
    if harness["error"]:
        return False
    auth = _read_auth(resolved_deps)
    vault = _vault_view(resolved_deps)
    key_check = _read_key_check(resolved)
    connected, matching_check = _gated_connected_providers(auth, vault, key_check)
    if not (vault.get("selected") and vault.get("available")):
        matching_check = None
    if connected:
        return True
    # GH-490: Keylose Free-Modelle zählen nur bei nutzbarer CLI; ein
    # Cache-Treffer in Zustand A/B/X öffnet keinen Zugang ohne Installation.
    probe = _probe_view(resolved_deps, resolved)
    cli_usable = (
        not harness["error"]
        and probe["status"] in ("ready", "assumed")
        and bool(probe["version"])
    )
    if not cli_usable:
        return False
    models_state = _read_models_state(resolved_deps)
    keyless = _keyless_free_models(
        models_state, _blocked_keyless_provider(vault, matching_check)
    )
    return bool(keyless)


def access_connected(paths=None, deps=None):
    """Prüft leichtgewichtig, ob OpenCode einen nutzbaren Zugang hat (GH-492).

    Ein verbundener Anbieter (nach dem GH-373-Gate) genügt ohne Lesen des
    Modellstands; sonst zählt ein keyless Free-Modell nur bei nutzbarer CLI.
    Produktionsaufrufe ohne ``deps`` werden je Zustandsordner für
    ``ACCESS_CACHE_TTL`` Sekunden zwischengespeichert; injizierte
    Abhängigkeiten umgehen den Cache. Fehler ergeben ``False`` und werden
    nicht gespeichert.
    """
    resolved = paths or vibe_paths.current()
    cache_key = str(resolved.state)
    use_cache = deps is None
    if use_cache:
        now = time.monotonic()
        with _ACCESS_CACHE_LOCK:
            cached = _ACCESS_CACHE.get(cache_key)
            if cached is not None and cached[0] > now:
                return cached[1]
    try:
        resolved_deps = _resolve_deps(resolved, deps)
        result = bool(_compute_access_connected(resolved, resolved_deps))
    except Exception:  # pylint: disable=broad-exception-caught
        return False
    if use_cache:
        with _ACCESS_CACHE_LOCK:
            _ACCESS_CACHE[cache_key] = (time.monotonic() + ACCESS_CACHE_TTL, result)
    return result


# ---------- POST-Aktionen ----------
def _success(name, paths, resolved_deps, message, extra=None):
    """Baut die Erfolgsantwort mit frischem GET-Zustand."""
    payload = {
        "ok": True,
        "action": name,
        "state": state(paths, resolved_deps),
        "message": message,
    }
    if extra:
        payload.update(extra)
    return payload


def _write_success(name, message, extra=None):
    """GH-336: schlanke Schreibantwort ohne vollständigen GET-Zustand.

    ``refresh: true`` fordert die Oberfläche auf, den Zustand selbst neu zu
    laden. Der frühere volle Zustand verursachte bei jedem Klick mehrere
    Sekunden Wartezeit (Probe, ``auth list``, Modellliste).
    """
    payload = {
        "ok": True,
        "action": name,
        "message": message,
        "refresh": True,
    }
    if extra:
        payload.update(extra)
    return payload


def _require_consent(body):
    """Zustimmung ist nur bei ausdrücklichem JSON-Bool ``true`` erteilt."""
    if body.get("consent") is not True:
        raise SetupOpenCodeError(
            400,
            "consent_required",
            "Diese Aktion braucht deine ausdrückliche Zustimmung.",
        )


def _install_failure_message(code, output):
    """Übersetzt eine gescheiterte Installation in eine verständliche Ursache.

    Der Exit-Code entscheidet über den Status. Bei Schreibrechtsfehlern
    (EACCES) nennt die npm-Ausgabe (``npm error path …`` oder ein
    ``/usr/local…`` Pfad) das nicht beschreibbare Zielverzeichnis.
    """
    text = _text(output)
    if INSTALL_PERMISSION_RE.search(text):
        match = INSTALL_PATH_RE.search(text) or INSTALL_ANY_PATH_RE.search(text)
        path = match.group(1).rstrip(".,'\"") if match else ""
        cause = "Keine Schreibrechte"
        if path:
            cause += " auf " + path
        return "Installation fehlgeschlagen (Exit " + str(code) + "): " + cause + "."
    return "Installation fehlgeschlagen (Exit " + str(code) + ")."


def _require_npm(resolved_deps):
    """Prüft, dass npm installiert ist; ohne npm läuft kein Installationsbefehl."""
    try:
        npm = bool(_call(resolved_deps["which"], "npm"))
    except Exception:  # pylint: disable=broad-exception-caught
        npm = False
    if not npm:
        raise SetupOpenCodeError(
            400,
            "npm_missing",
            "npm ist nicht installiert. Installiere OpenCode als Systempaket.",
        )


def _prepend_user_bin(prefix):
    """Stellt ``<prefix>/bin`` idempotent an den Anfang des Server-PATH."""
    try:
        entry = os.path.join(str(prefix), "bin")
        current = os.environ.get("PATH") or ""
        parts = [part for part in current.split(os.pathsep) if part]
        if parts[:1] == [entry]:
            return
        os.environ["PATH"] = os.pathsep.join([entry] + [part for part in parts if part != entry])
    except (TypeError, OSError):
        return


def _require_install_access(body, resolved_deps):
    """Zustimmung und npm-Check für beide Installationsvarianten."""
    _require_consent(body)
    _require_npm(resolved_deps)


def _run_install(name, paths, resolved_deps, installer):
    """Führt eine Installation aus; nur Exit 0 gilt als Erfolg."""
    result = _call(installer, HARNESS_ID)
    if not isinstance(result, dict):
        result = {}
    code = result.get("code")
    output = _short(result.get("output"), OUTPUT_LIMIT)
    if code == 0 and not result.get("already") and "npm_prefix" in resolved_deps:
        try:
            npm_prefix = _call(resolved_deps["npm_prefix"])
        except Exception:  # pylint: disable=broad-exception-caught
            npm_prefix = None
        if npm_prefix:
            _prepend_user_bin(npm_prefix)
    if code == 0:
        message = (
            "OpenCode ist bereits installiert."
            if result.get("already")
            else "OpenCode wurde installiert."
        )
    else:
        # Der Exit-Code geht vor ``already``: eine gescheiterte Installation
        # ist nie ein Erfolg. Ohne Installer-Ausgabe dient die Meldung
        # (mit Exit-Code) als Originaltext.
        message = _install_failure_message(code, output)
        raise SetupOpenCodeError(500, "install_failed", message, output or message)
    return _success(name, paths, resolved_deps, message, {"output": output})


def _action_install(paths, resolved_deps, body):
    _require_install_access(body, resolved_deps)
    return _run_install(
        "install", paths, resolved_deps, resolved_deps["install"]
    )


def _action_install_local(paths, resolved_deps, body):
    """Nutzerlokale Installation ohne Systemrechte (``--prefix ~/.local``)."""
    _require_install_access(body, resolved_deps)
    return _run_install(
        "install_local",
        paths,
        resolved_deps,
        resolved_deps["install_local"],
    )


def _action_add_key(paths, resolved_deps, body):
    provider = _text(body.get("provider")).strip()
    # GH-336: Die schnellen Quellen sind Harness, Katalog, Anmeldeliste und
    # Tresorauswahl; für sie wird die Modellliste nie gelesen. Nur ein sonst
    # unbekannter Anbieter löst den früheren Ausweichweg aus: genau eine
    # Modelllistenabfrage, ohne den vollständigen GET-Zustand zu bauen.
    auth = _read_auth(resolved_deps)
    vault = _vault_view(resolved_deps)
    catalog = _read_catalog(resolved_deps)
    known = {HARNESS_ID}
    known |= {_text(row.get("id")) for row in catalog.get("providers") or []}
    known |= set(_auth_providers(auth))
    vault_provider = _vault_provider(vault)
    if vault_provider:
        known.add(vault_provider)
    if provider and provider not in known:
        models_state = _read_models_state(resolved_deps)
        known |= {_provider_of(model_id) for model_id in models_state.get("models") or []}
    if not provider or provider not in known:
        raise SetupOpenCodeError(
            400,
            "invalid_provider",
            "Unbekannter Anbieter: " + (provider or "(leer)"),
        )
    secret = body.get("secret")
    if not isinstance(secret, str) or not secret:
        raise SetupOpenCodeError(400, "invalid_secret", "Der Schlüssel darf nicht leer sein.")
    if not vault.get("available"):
        raise SetupOpenCodeError(
            400,
            "vault_key_missing",
            "Kein Tresorschlüssel verfügbar. Richte zuerst den Schlüsseltresor ein.",
        )

    existing = {entry.get("name") for entry in vault.get("entries") or [] if entry.get("name")}
    name = provider
    counter = 2
    while name in existing:
        name = provider + "-" + str(counter)
        counter += 1
    try:
        _call(resolved_deps["add_entry"], name, provider, secret)
        _call(resolved_deps["select_entry"], name)
    except SetupOpenCodeError:
        raise
    except Exception as error:  # pylint: disable=broad-exception-caught
        raise SetupOpenCodeError(
            400, "key_error", "Der Schlüssel konnte nicht gespeichert werden."
        ) from error
    # GH-373: Ein neu gespeicherter Schlüssel ist bis zur nächsten Prüfung
    # ausdrücklich ``pending`` und gilt nicht schon als verbunden. Der
    # Pending-Stand steht vor dem Sync, damit der Schlüssel während des
    # anschließenden Syncs/Refresh nie vorschnell als verbunden gilt.
    _write_key_check_pending_for_selected(paths, resolved_deps, name, provider)
    sync = _run_key_sync(resolved_deps, paths)
    if sync.get("ok"):
        _run_models_refresh(resolved_deps)
    return _write_success(
        "add_key",
        "Schlüssel gespeichert und ausgewählt.",
        {"name": name, "provider": provider, "sync": sync},
    )


def _action_create_vault_key(paths, resolved_deps, _body):
    """GH-314: Legt den fehlenden Tresorschlüssel für den Erststart an."""
    try:
        source = _call(resolved_deps["ensure_vault_key"])
    except SetupOpenCodeError:
        raise
    except Exception as error:  # pylint: disable=broad-exception-caught
        raise SetupOpenCodeError(
            400,
            "vault_key_error",
            "Der Tresorschlüssel konnte nicht angelegt werden: " + _short(error),
        ) from error
    message = (
        "Tresorschlüssel ist bereits verfügbar."
        if source == "existing"
        else "Tresorschlüssel angelegt."
    )
    return _success("create_vault_key", paths, resolved_deps, message, {"source": _text(source)})


def _action_select_key(paths, resolved_deps, body):
    name = _text(body.get("name")).strip()
    if not name:
        raise SetupOpenCodeError(400, "unknown_key", "Diesen Schlüssel gibt es nicht.")
    try:
        _call(resolved_deps["select_entry"], name)
    except Exception as error:  # pylint: disable=broad-exception-caught
        raise SetupOpenCodeError(400, "unknown_key", "Diesen Schlüssel gibt es nicht.") from error
    # GH-373: Auch die erneute Auswahl desselben Eintrags verwirft das alte
    # Prüfergebnis und startet mit ``pending``; der Stand steht vor dem Sync,
    # damit der neu gewählte Schlüssel nie vorschnell als verbunden gilt.
    _write_key_check_pending_for_selected(paths, resolved_deps)
    sync = _run_key_sync(resolved_deps, paths)
    if sync.get("ok"):
        _run_models_refresh(resolved_deps)
    return _write_success("select_key", "Schlüssel ausgewählt.", {"sync": sync})


def _action_select_model(paths, resolved_deps, body):
    model = _text(body.get("model")).strip()
    if not model:
        raise SetupOpenCodeError(400, "invalid_model", "Es wurde kein Modell gewählt.")
    # GH-336: Nur Anmeldung, Tresor und genau eine Modellliste prüfen die
    # Nutzbarkeit; Probe, Installation, Harness-Auswahl und Modellauswahl
    # gehören allein zur GET-Anzeige und werden hier nicht mehr aufgerufen.
    auth = _read_auth(resolved_deps)
    vault = _vault_view(resolved_deps)
    models_state = _read_models_state(resolved_deps)
    key_check = _read_key_check(paths)
    connected, matching_check = _gated_connected_providers(
        auth, vault, key_check
    )
    keyless = _keyless_free_models(
        models_state, _blocked_keyless_provider(vault, matching_check)
    )
    rows = {
        row["id"]: row
        for row in _models_view(models_state, connected, keyless=keyless)
    }
    row = rows.get(model)
    if row is None:
        raise SetupOpenCodeError(400, "invalid_model", "Unbekanntes Modell: " + _short(model, 80))
    if not row.get("usable"):
        raise SetupOpenCodeError(
            400,
            "model_not_usable",
            "Modell '"
            + _short(model, 80)
            + "' ist nicht nutzbar ("
            + (row.get("reason") or "unbekannt")
            + ").",
        )
    names = _model_agent_names(all_agents=body.get("all") is True)
    try:
        updated = _call(resolved_deps["apply_model"], model, names)
    except (OSError, ValueError) as error:
        raise SetupOpenCodeError(
            500, "write_failed", "Modell konnte nicht gespeichert werden: " + str(error)
        ) from error
    if not isinstance(updated, list):
        updated = []
    updated_names = [str(name) for name in updated]
    for name in ensure_standard_setup(paths, model=model):
        if name not in updated_names:
            updated_names.append(name)
    return _write_success(
        "select_model",
        "Modell gespeichert.",
        {
            "updated": updated_names,
            "deviating_agents": _deviating_agent_names(model),
        },
    )


def _action_test_auth(paths, resolved_deps, _body):
    try:
        auth = _call(resolved_deps["auth_list"])
    except Exception as error:  # pylint: disable=broad-exception-caught
        auth = {"providers": [], "error": str(error), "output": ""}
    if not isinstance(auth, dict):
        auth = {"providers": [], "error": "Auth-Ausgabe unlesbar.", "output": ""}
    providers = [
        value for value in (auth.get("providers") or []) if isinstance(value, str) and value
    ]
    message = "Anmeldung gefunden." if providers else "Keine Anmeldung gefunden."
    return _success(
        "test_auth",
        paths,
        resolved_deps,
        message,
        {
            "authenticated": bool(providers),
            "providers": providers,
            "output": _short(auth.get("output"), OUTPUT_LIMIT),
        },
    )


def _classify_test(code, output):
    """Klassifiziert eine Testanfrage ohne Geheimnisse oder Modellaufruf."""
    if code == 0:
        return "ok"
    if code == 124:
        return "timeout"
    text = str(output or "").lower()
    if "subscription has ended" in text:
        return "subscription_expired"
    if (
        "auth" in text
        or "unauthorized" in text
        or "forbidden" in text
        or "api key" in text
        or "apikey" in text
        or "401" in text
        or "403" in text
    ):
        return "auth_error"
    if "model" in text and (
        "not found" in text or "unknown" in text or "invalid" in text or "not available" in text
    ):
        return "model_error"
    if (
        "network" in text
        or "connection" in text
        or "econn" in text
        or "dns" in text
        or "offline" in text
        or "timed out" in text
    ):
        return "network_error"
    return "unknown_error"


TEST_MESSAGES = {
    "ok": "Die Testanfrage war erfolgreich.",
    "auth_error": "Die Anmeldung wurde abgelehnt.",
    "subscription_expired": "Die Mitgliedschaft ist abgelaufen.",
    "model_error": "Das Modell ist nicht verfügbar.",
    "timeout": "Die Testanfrage hat das Zeitlimit überschritten.",
    "network_error": "Netzwerkfehler bei der Testanfrage.",
    "unknown_error": "Die Testanfrage ist fehlgeschlagen.",
}


def _run_argv(model):
    """Baut den argv für den ``opencode run``-Probe (Modell und Testprompt)."""
    return [HARNESS_ID, "run", "--standalone", "--auto", "--model", model, TEST_PROMPT]


def _run_opencode_probe(deps, model, timeout=TEST_TIMEOUT):
    """Führt den ``opencode run``-Probe für das Modell aus.

    Baut den argv über ``_run_argv``; ein ausgeführter Runner-Fehler wird
    als ``(1, str(error))`` gemeldet.
    """
    argv = _run_argv(model)
    try:
        return _call(deps["run_command"], argv, timeout)
    except Exception as error:  # pylint: disable=broad-exception-caught
        return 1, str(error)


def _action_test_request(paths, resolved_deps, body):
    _require_consent(body)
    auth = _read_auth(resolved_deps)
    vault = _vault_view(resolved_deps)
    key_check = _read_key_check(paths)
    connected, matching_check = _gated_connected_providers(auth, vault, key_check)
    blocked_provider = _blocked_keyless_provider(vault, matching_check)
    model = _text(body.get("model")).strip()
    explicit_model = bool(model)
    if explicit_model:
        models_state = _read_models_state(resolved_deps)
        keyless = _keyless_free_models(models_state, blocked_provider)
        rows = {
            row["id"]: row
            for row in _models_view(models_state, connected, keyless=keyless)
        }
        if model not in rows:
            raise SetupOpenCodeError(
                400, "model_unknown", "Unbekanntes Modell: " + _short(model, 80)
            )
    else:
        current = state(paths, resolved_deps)
        model = current["model"]["selected"]
        keyless = []
    if not model:
        raise SetupOpenCodeError(400, "model_missing", "Es ist kein Modell ausgewählt.")
    if not explicit_model:
        models_state = _read_models_state(resolved_deps)
        keyless = _keyless_free_models(models_state, blocked_provider)
    if _provider_of(model) not in connected and model not in keyless:
        raise SetupOpenCodeError(
            400,
            "not_connected",
            "Der Anbieter des gewählten Modells ist nicht verbunden.",
        )

    code, output = _run_opencode_probe(resolved_deps, model, TEST_TIMEOUT)
    result = _classify_test(code, output)
    error_text = "" if result == "ok" else _short(output)
    if result == "ok":
        model_record = _model_check_record(model, "ok")
    else:
        model_record = _model_check_record(model, "failed", result, error_text)
    _write_model_check(paths, model_record)
    if result == "ok":
        _write_provider_check(
            paths,
            _provider_check_record(
                _provider_of(model) or HARNESS_ID, model, "ok"
            ),
        )
    elif result in ("auth_error", "subscription_expired"):
        _write_provider_check(
            paths,
            _provider_check_record(
                _provider_of(model) or HARNESS_ID,
                model,
                "failed",
                result,
                error_text,
            ),
        )
    return _success(
        "test_request",
        paths,
        resolved_deps,
        TEST_MESSAGES[result],
        {"result": result, "output": _short(output, OUTPUT_LIMIT)},
    )


def _check_key_model(resolved_deps, vault, provider):
    """Wählt das erste nutzbare Modell des Schlüssel-Anbieters.

    Bevorzugt wird das aktuell gewählte Modell, sofern es zum Anbieter des
    Tresoreintrags gehört und nutzbar ist; sonst gilt die Listenreihenfolge
    der nutzbaren Modelle desselben Anbieters.
    """
    auth = _read_auth(resolved_deps)
    models_state = _read_models_state(resolved_deps)
    connected = _connected_providers(auth, vault)
    # Ein Prüfmodell für den Tresorschlüssel muss über den Anbieter selbst
    # nutzbar sein; keylose Free-Modelle dürfen den Prüfstand nicht ersetzen.
    rows = _models_view(models_state, connected)
    try:
        selected = _call(resolved_deps["selected_model"])
    except Exception:  # pylint: disable=broad-exception-caught
        selected = None
    selected_id = (
        _text(selected.get("selected")) if isinstance(selected, dict) else ""
    )
    for row in rows:
        if (
            row.get("usable")
            and row.get("provider") == provider
            and row.get("id") == selected_id
        ):
            return row["id"]
    for row in rows:
        if row.get("usable") and row.get("provider") == provider:
            return row["id"]
    return ""


def _normalize_sync_result(sync_result):
    """Normalisiert das Ergebnis von ``key_sync`` (Tupel oder bool)."""
    if isinstance(sync_result, tuple):
        ok = bool(sync_result[0]) if sync_result else False
        detail = _text(sync_result[1]) if len(sync_result) > 1 else ""
        return ok, detail
    return bool(sync_result), ""


def _run_key_sync(resolved_deps, paths):
    """Führt den Schlüssel-Sync aus; ein Fehler beendet die Aktion nicht."""
    try:
        result = _call(resolved_deps["key_sync"], paths.state, HARNESS_ID)
    except Exception as error:  # pylint: disable=broad-exception-caught
        result = (False, str(error))
    ok, detail = _normalize_sync_result(result)
    return {"ok": ok, "message": _short(detail)}


def _run_models_refresh(resolved_deps):
    """Frischt die Modellliste nach erfolgreichem Key-Sync auf.

    Ein Fehler des Refresh beendet die Aktion nicht; der bisherige Cache
    bleibt dann bestehen.
    """
    try:
        _call(resolved_deps["models_refresh"])
    except Exception:  # pylint: disable=broad-exception-caught
        pass


def _action_check_key(paths, resolved_deps, body):
    """Leichtgewichtige Schlüsselprüfung für die automatische Kontrolle.

    Ablauf mit ausdrücklicher Zustimmung: ausgewählten Tresoreintrag
    auflösen, Sync vor dem kurzen Lauf, Lauf ``opencode run`` mit Timeout 60.
    Die Registrierung bleibt bestehen; jeder Ausgang wird als ``ok``,
    ``rejected`` oder ``unchecked`` ohne Geheimnis gespeichert.
    """
    _require_consent(body)
    vault = _vault_view(resolved_deps)
    selected = vault.get("selected")
    if not isinstance(selected, dict):
        selected = {}
    name = _text(selected.get("name"))
    provider = _text(selected.get("provider"))
    if not name or not provider:
        raise SetupOpenCodeError(
            400, "no_selected_key", "Es ist kein Tresorschlüssel ausgewählt."
        )

    try:
        sync_result = _call(resolved_deps["key_sync"], paths.state, HARNESS_ID)
    except Exception as error:  # pylint: disable=broad-exception-caught
        sync_result = (False, str(error))
    sync_ok, sync_detail = _normalize_sync_result(sync_result)
    if not sync_ok:
        reason = "sync_error"
        detail = _short(sync_detail, 160)
        if detail:
            reason += ": " + detail
        record = _key_check_record(name, provider, "unchecked", reason)
        _write_key_check(paths, record)
        return _write_success(
            "check_key",
            "Der Schlüssel konnte nicht synchronisiert werden und wurde nicht geprüft.",
            {"check": record},
        )

    _run_models_refresh(resolved_deps)
    model = _check_key_model(resolved_deps, vault, provider)
    if not model:
        record = _key_check_record(name, provider, "unchecked", "no_model")
        _write_key_check(paths, record)
        return _write_success(
            "check_key",
            "Kein passendes Modell für die Prüfung; der Schlüssel wurde nicht geprüft.",
            {"check": record},
        )

    run_result = _run_opencode_probe(resolved_deps, model, TEST_TIMEOUT)
    if isinstance(run_result, tuple) and len(run_result) >= 2:
        code, output = run_result[0], run_result[1]
    else:
        code, output = 1, str(run_result)
    classification = _classify_test(code, output)

    if classification == "ok":
        result_value = "ok"
        reason = ""
        message = "Der Schlüssel wurde geprüft und ist gültig."
    elif classification == "auth_error":
        result_value = "rejected"
        reason = "auth_error"
        message = "Der Schlüssel wurde abgelehnt."
    else:
        result_value = "unchecked"
        reason = classification
        message = "Der Schlüssel konnte nicht geprüft werden."
    record = _key_check_record(name, provider, result_value, reason)
    _write_key_check(paths, record)
    return _write_success("check_key", message, {"check": record})


_ACTIONS = {
    "install": _action_install,
    "install_local": _action_install_local,
    "add_key": _action_add_key,
    "create_vault_key": _action_create_vault_key,
    "select_key": _action_select_key,
    "select_model": _action_select_model,
    "test_auth": _action_test_auth,
    "test_request": _action_test_request,
    "check_key": _action_check_key,
}


def action(name, body, paths=None, deps=None):
    """Führt eine POST-Aktion aus und liefert die Erfolgsantwort.

    Fehler werden als :class:`SetupOpenCodeError` mit HTTP-Status und stabilem
    Code geworfen; die Web-Schicht übersetzt sie in ``_error``.
    """
    resolved = paths or vibe_paths.current()
    resolved_deps = _resolve_deps(resolved, deps)
    body = body if isinstance(body, dict) else {}
    handler = _ACTIONS.get(name)
    if handler is None:
        raise SetupOpenCodeError(400, "unknown_action", "Unbekannte Aktion: " + _short(name, 80))
    try:
        return handler(resolved, resolved_deps, body)
    finally:
        # GH-492: Jede Schreibaktion (Schlüssel, Prüfung, Installation,
        # Modellwahl) wirkt sofort auf die leichte Zugangsprüfung.
        forget_access_cache()
