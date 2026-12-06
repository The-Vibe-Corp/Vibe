#!/usr/bin/env python3
"""vibe — zentrale Steuerung für alle Vibe-Coding-Projekte (nur Python-Standardbibliothek).

Aufruf:  vibe                 interaktives Menü
         vibe list            alle Projekte mit Status
         vibe status <p>      offene Arbeitspakete, Git, Lauf
         vibe run <p> [agent] Agentenlauf in tmux starten
         vibe attach <p>      an laufende Sitzung anhängen
         vibe logs <p>        Log verfolgen
         vibe stop <p> [lauf-id]  Lauf beenden (ohne ID: der letzte laufende Lauf)
         vibe runs [list|prune]  Läufe anzeigen; prune markiert verwaiste Einträge als beendet
         vibe sessions [list] [--limit N] [--project NAME] [suchtext]  erfasste Sessions auflisten
         vibe sessions limit [N]  Standardlimit der Sessionliste zeigen/setzen
         vibe sessions resume <p> (--session ID | --last | --aborted)  Session fortsetzen
         vibe pause <p> [on|off]  nach dem aktuellen Arbeitspaket anhalten
         vibe ask "Frage" [--option "A" ...] [--project <p>] [--timeout <s>] [--no-wait]
                              Rückfrage an den Nutzer (erscheint im Dashboard)
         vibe ask --wait <id> [--timeout <s>]  auf die Antwort einer Rückfrage warten
         vibe questions       offene Rückfragen anzeigen
         vibe answer <id> [--option <nummer>|--text "..."] [--by <quelle>]  Rückfrage beantworten
         vibe autonomous [on|off|status] [--project <p>] [--runtime <laufzeitordner>]  autonomer Modus (Agent entscheidet selbst)
         vibe verify <p> [quick|package|full]
         vibe feedback <p>    neues Feedback-Ticket im Ticketspeicher anlegen
         vibe new <name> <typ> [vorlage]   Typen: vibe types
         vibe clone <url> [name] [--branch <b>]  Projekt aus Git/GitHub auschecken und mit den lokalen Einstellungen einrichten
         vibe remote-clone <projekt|pfad> [--base <branch>]  lokalen Klon-Zustand (Upstream, origin/HEAD) für ein bestehendes Projekt einrichten
         vibe init <p> [typ]  vorhandenes Projekt für vibe vorbereiten (ergänzt fehlende Dateien)
         vibe roots [add <pfad>|rm <pfad>]  Entwicklungsordner verwalten und Projekte einlesen
         vibe agents          alle Agenten (global und projektspezifisch)
         vibe agent new|edit|show|rm|backups|restore <name> [global|<projekt>] [sicherung]
         vibe project-agents <projekt>   Agentenauswahl und Modellüberschreibungen des Projekts
         vibe rights <projekt> [list|add <pfad>|rm <pfad>|reset]  erlaubte Schreibverzeichnisse
         vibe priority <p> [list|set <Kennungen>|clear]  verbindliche Reihenfolge der Arbeitspakete (je Projekt, PACKAGE_ORDER in .vibe/project.env); erledigte Aufgaben werden der Priorisierung entnommen
         vibe sandbox <projekt> [status|on|off|tools "<liste>"|check]  Shell-Sandbox (bubblewrap)
         vibe sandbox prune [--dry-run]  verwaiste Sandbox-Zustände (/dev/shm) aufräumen
         vibe storage prune-locks [--dry-run] [--older-than SEKUNDEN]  alte Sperrdateien ohne gehaltene Sperre entfernen
         vibe models          Modellübersicht mit Einschätzung und Preis
         vibe model <agent> <modell> [global|<projekt>]
         vibe profile [list|use <name>]   Modellprofile (z. B. kostenlos / bezahlt) für Rollen
         vibe costs [<projekt>]  Kosten je Arbeitspaket und Projekt (Tokens, Euro)
         vibe mcp list|show|test|on|off|rm|backups|restore [name] [global|<projekt>] [sicherung]   MCP-Tools verwalten
         vibe emu start|stop  Emulator (Android)
         vibe paths [prod|dev] [--json]   Profil, Pfade und Ports anzeigen
         vibe ui [start|stop] [--port <n>] [--bind <ip>]   Dashboard starten/beenden; Standard Loopback, Netz-Bindung nur als IP-Literal (Allowlist/Kennwort in der Karte „Zugriffssicherheit")
         vibe ui password [set [--stdin]|clear|status]  Anmeldekennwort des Dashboards setzen (Eingabe unsichtbar, nie als Argument), entfernen oder anzeigen
         vibe server [start|stop|status]  gemeinsamer opencode-Server mit Weboberfläche
         vibe harness [status|list|use <name>|setup [name]]  Harness (opencode/Pi) wählen und einrichten
         vibe keys [add <name> [--provider P] [--secret S]|select <name>|list|remove <name>]  Secrets im lokalen Vault verwalten (ohne --secret: versteckte Eingabe)
         vibe gates [status] [<schranke> <wert>]  Schranken des Läufers zeigen oder setzen (global oder mit --project <p> je Projekt)
         vibe github <p> [status|token [clear]|link <url>|unlink|branches|fetch|pull|push [branch]|checkout <branch>|test|issues-sync|issues-state <id> <zustand>|pr]  GitHub-Verknüpfung (optional je Projekt); alle Aktionen bewusst, Merge-Request nur mit --confirm; Token wird je Projekt verschlüsselt gespeichert (AP9), test prüft die Verbindungen
         vibe types           verfügbare Projekttypen
         vibe platform-instructions --directory <ordner>  versteckte Plattform-Regeln für Agentenläufe schreiben
         vibe doctor          Umgebung prüfen
"""

import http.client
import json
import os
import secrets
import shutil
import socket
import subprocess
import sys
from types import ModuleType
from typing import Optional

from vibe import (
    vibe_github,
    vibe_harness,
    vibe_issues,
    vibe_models,
    vibe_paths,
    vibe_storage,
)
from vibe.vibe_agent_rules import (
    AGENT_FIELDS,
    FRONT_KEY_RE,
    FRONTMATTER_RE,
    PERM_LABELS,
    PERM_LABELS_PROJECT,
    PERMS,
    ROLE_NAMES,
    V1_PERMS,
    _apply_agent_fields,
    _edit_grants_write,
    _edit_rules,
    _front_sections,
    _front_value,
    _frontmatter_parts,
    _parse_agent_text,
    _permission_rules,
    _rewrite_edit_block,
    _rule_lines,
    _rules_lines,
    _same_block,
    _subagent_policy,
    _subagent_policy_to_v2,
    _subagent_rules,
    _unquote,
    _v1_edit_lines,
    _v2_rules,
    _validate_agent_field,
    agent_fields,
    agent_render_fields,
    agent_render_task,
    agent_task_policy,
    agent_validate,
    permission_block,
)
from vibe.vibe_agents import (
    _GLOBAL_AGENTS_TEMPLATE,
    AGENT_META_ENTRY_KEYS,
    AGENT_META_KEYS,
    DEFAULT_PROFILES,
    OPENCODE_AGENT_DESCRIPTIONS,
    OPENCODE_AGENTS,
    PROJECT_AGENT_MODEL_RE,
    PROJECT_AGENTS_KEYS,
    PROJECT_AGENTS_VERSION,
    STANDARD_PROFILES,
    _agent_meta_check,
    _agent_overlay,
    _default_opencode,
    _global_agent_map,
    _opencode_agent_set,
    _project_agents_check,
    _project_agents_default,
    _project_agents_read,
    _remap_project_agents,
    agent_backup,
    agent_backup_dir,
    agent_backups,
    agent_copy,
    agent_delete,
    agent_dir,
    agent_meta_load,
    agent_meta_save,
    agent_path,
    agent_prompt_scaffold,
    agent_read,
    agent_restore,
    agent_result,
    agent_result_set,
    agent_role_set,
    agent_snapshot,
    agent_template,
    agent_validate_hierarchy,
    agent_write,
    agents_all,
    agents_file_backup,
    agents_file_backup_dir,
    agents_file_backups,
    agents_file_create,
    agents_file_restore,
    agents_file_save,
    agents_file_view,
    default_agent,
    default_role_models,
    effective_agent,
    global_agents_backup_dir,
    global_agents_create,
    global_agents_path,
    global_agents_save,
    global_agents_view,
    profile_apply,
    profile_backup_dir,
    profiles_load,
    profiles_save,
    project_agent_inventory,
    project_agent_rows,
    project_agent_set,
    project_agents_load,
    project_agents_path,
    project_agents_save,
    project_team_set,
    project_team_settings,
    repair_project_agent,
    require_agent,
    run_agent_selection,
    vibe_agent_name,
    vibe_agent_status,
)
from vibe.vibe_costs import (
    COSTS_CURRENCY,
    COSTS_MAX_PRICE,
    COSTS_UNIT_TOKENS,
    PRICE_FIELDS,
    _add_month,
    _add_tokens,
    _cost_of,
    _costs_data,
    _euro,
    _global_user_prices,
    _int_tokens,
    _known_project,
    _month_bucket,
    _month_key,
    _month_rows,
    _month_view,
    _natural_key,
    _normalize_price,
    _normalize_prices,
    _num,
    _price_for,
    _project_prices_from,
    _project_stats,
    _session_month,
    _system_prices,
    _zero_tokens,
    costs_overview,
    costs_project,
    costs_set_global_prices,
    costs_set_prices,
    global_prices,
    package_catalog,
    package_for_title,
    package_ids,
    project_prices,
)
from vibe.vibe_git import (
    _GIT_SEMAPHORE,
    GIT_MAX_CONCURRENCY,
    TEST_AGENT_REL,
    _adopt_checked_out_project,
    _adopt_project_env,
    _checkout_name,
    _init_git,
    _test_agent_created,
    changed_file,
    checkout_from_github,
    git_info,
    git_run,
    pending_changes,
    run,
)
from vibe.vibe_github import (
    github_branches,
    github_env_path,
    github_link,
    github_pr,
    github_status,
    github_unlink,
)
from vibe.vibe_models import (
    _cache_age_seconds,
    _merge_model_details,
    _model_providers,
    _models_cache,
    _models_refresh_message,
    _seed_previous_details,
    models_info,
    models_info_map,
    models_list,
    models_refresh,
    models_refresh_if_due,
    models_start_refresh_scheduler,
    models_state,
)
from vibe.vibe_projects import (
    BAD_ROOTS,
    MANAGED_ENV_KEYS,
    NAME_RE,
    TYPE_MARKERS,
    WRITE_DIRS_DEFAULT,
    _detect_project_type,
    _pm,
    _project_candidates,
    _project_key,
    _project_rank,
    _real,
    _write_text_atomic,
    conf_extra,
    copy_tree,
    ensure_gitignore,
    penv,
    ppath,
    project_for_cwd,
    project_map,
    projects,
    ptype,
    roots,
    safe,
    set_env_values,
    type_from_markers,
    types,
    write_dirs,
)
from vibe.vibe_teams import (
    DEFAULT_TEAM,
    FILENAME,
    MODEL_RE,
    SCHEMA_VERSION,
    TEAM_NAME_RE,
    configured,
    create_team,
    delete_team,
    list_teams,
    load,
    normalize_team,
    path,
    resolve_models,
    resolve_team_name,
    save,
    save_team,
    team_view,
)

vibe_gates: Optional[ModuleType]
try:  # AP10: Ältere Installationen ohne vibe_gates.py dürfen weiterhin starten.
    from vibe import vibe_gates
except ImportError:  # pragma: no cover - unvollständige Installation
    vibe_gates = None

vibe_ui_config: Optional[ModuleType]
try:  # AP13: Ältere Installationen ohne vibe_ui_config.py dürfen weiterhin starten.
    from vibe import vibe_ui_config
except ImportError:  # pragma: no cover - unvollständige Installation
    vibe_ui_config = None

__all__ = [
    "BAD_ROOTS",
    "TYPE_MARKERS",
    "WRITE_DIRS_DEFAULT",
    "NAME_RE",
    "_pm",
    "safe",
    "_real",
    "conf_extra",
    "roots",
    "_project_rank",
    "_project_candidates",
    "_project_key",
    "project_map",
    "projects",
    "ppath",
    "penv",
    "ptype",
    "type_from_markers",
    "project_for_cwd",
    "set_env_values",
    "copy_tree",
    "_write_text_atomic",
    "ensure_gitignore",
    "_detect_project_type",
    "MANAGED_ENV_KEYS",
    "types",
    "write_dirs",
    "run",
    "GIT_MAX_CONCURRENCY",
    "_GIT_SEMAPHORE",
    "git_run",
    "git_info",
    "pending_changes",
    "changed_file",
    "_init_git",
    "TEST_AGENT_REL",
    "checkout_from_github",
    "_adopt_checked_out_project",
    "_adopt_project_env",
    "_checkout_name",
    "_test_agent_created",
    "github_env_path",
    "github_status",
    "github_branches",
    "github_link",
    "github_unlink",
    "github_pr",
    "FRONTMATTER_RE",
    "FRONT_KEY_RE",
    "AGENT_FIELDS",
    "PERMS",
    "V1_PERMS",
    "PERM_LABELS",
    "PERM_LABELS_PROJECT",
    "ROLE_NAMES",
    "_frontmatter_parts",
    "_front_sections",
    "_unquote",
    "_v2_rules",
    "_parse_agent_text",
    "_same_block",
    "agent_fields",
    "_validate_agent_field",
    "_front_value",
    "_apply_agent_fields",
    "agent_render_fields",
    "_subagent_policy_to_v2",
    "_subagent_policy",
    "agent_task_policy",
    "_subagent_rules",
    "agent_render_task",
    "agent_validate",
    "_edit_grants_write",
    "_edit_rules",
    "_permission_rules",
    "_rewrite_edit_block",
    "_rule_lines",
    "_rules_lines",
    "_v1_edit_lines",
    "permission_block",
    "AGENT_META_KEYS",
    "AGENT_META_ENTRY_KEYS",
    "_GLOBAL_AGENTS_TEMPLATE",
    "STANDARD_PROFILES",
    "DEFAULT_PROFILES",
    "require_agent",
    "agents_file_view",
    "agents_file_save",
    "agents_file_create",
    "agents_file_backup_dir",
    "agents_file_backups",
    "agents_file_backup",
    "agents_file_restore",
    "global_agents_path",
    "global_agents_backup_dir",
    "global_agents_view",
    "global_agents_save",
    "global_agents_create",
    "agent_dir",
    "_agent_meta_check",
    "agent_meta_load",
    "agent_meta_save",
    "agent_result",
    "agent_result_set",
    "agent_role_set",
    "vibe_agent_name",
    "vibe_agent_status",
    "_global_agent_map",
    "agent_validate_hierarchy",
    "agent_prompt_scaffold",
    "_agent_overlay",
    "agents_all",
    "PROJECT_AGENTS_VERSION",
    "PROJECT_AGENTS_KEYS",
    "PROJECT_AGENT_MODEL_RE",
    "OPENCODE_AGENTS",
    "OPENCODE_AGENT_DESCRIPTIONS",
    "project_agents_path",
    "_project_agents_check",
    "_default_opencode",
    "_project_agents_default",
    "_project_agents_read",
    "project_agents_load",
    "project_agents_save",
    "project_agent_inventory",
    "project_agent_rows",
    "project_agent_set",
    "project_team_settings",
    "project_team_set",
    "_opencode_agent_set",
    "run_agent_selection",
    "repair_project_agent",
    "effective_agent",
    "agent_path",
    "agent_read",
    "agent_backup_dir",
    "agent_backups",
    "agent_backup",
    "agent_restore",
    "agent_snapshot",
    "agent_write",
    "agent_delete",
    "agent_copy",
    "agent_template",
    "profiles_load",
    "profiles_save",
    "profile_backup_dir",
    "default_role_models",
    "profile_apply",
    "default_agent",
    "_remap_project_agents",
    "FILENAME",
    "SCHEMA_VERSION",
    "DEFAULT_TEAM",
    "TEAM_NAME_RE",
    "MODEL_RE",
    "path",
    "configured",
    "load",
    "save",
    "normalize_team",
    "list_teams",
    "create_team",
    "save_team",
    "delete_team",
    "resolve_team_name",
    "resolve_models",
    "team_view",
    "_models_cache",
    "models_list",
    "models_state",
    "_model_providers",
    "_seed_previous_details",
    "_merge_model_details",
    "_models_refresh_message",
    "models_refresh",
    "_cache_age_seconds",
    "models_refresh_if_due",
    "models_start_refresh_scheduler",
    "models_info",
    "models_info_map",
    "COSTS_CURRENCY",
    "COSTS_UNIT_TOKENS",
    "COSTS_MAX_PRICE",
    "PRICE_FIELDS",
    "_zero_tokens",
    "_add_tokens",
    "_month_key",
    "_month_bucket",
    "_add_month",
    "_month_rows",
    "_month_view",
    "_int_tokens",
    "package_catalog",
    "package_ids",
    "package_for_title",
    "_normalize_price",
    "_costs_data",
    "_project_prices_from",
    "project_prices",
    "_known_project",
    "_normalize_prices",
    "costs_set_prices",
    "costs_set_global_prices",
    "global_prices",
    "_global_user_prices",
    "_system_prices",
    "_price_for",
    "_cost_of",
    "_session_month",
    "_project_stats",
    "_natural_key",
    "costs_project",
    "costs_overview",
    "_num",
    "_euro",
]


MANAGED_VAR = "VIBE_MANAGED"

PLATFORM_INSTRUCTIONS = vibe_harness.PLATFORM_INSTRUCTIONS

C = {
    "g": "\033[32m",
    "r": "\033[31m",
    "y": "\033[33m",
    "b": "\033[1m",
    "d": "\033[2m",
    "0": "\033[0m",
}

read_env = vibe_storage.read_env_file

def in_container():
    return os.path.exists("/run/.containerenv") or bool(os.environ.get("CONTAINER_ID"))

def port_in_use(host, port):
    """Erkennt einen bereits lauschenden Dienst auf einem Loopback-Port."""
    try:
        with socket.create_connection((str(host), int(port)), timeout=0.5):
            return True
    except OSError:
        return False

def http_get_json(host, port, path, timeout=2):
    """Liest eine JSON-Antwort per HTTP; nur 2xx und ein Objekt zählen.

    ``host`` darf eine IPv6-Adresse mit oder ohne Klammern sein; der Client
    erwartet sie ohne Klammern. Fehler liefern ``None`` statt einer Ausnahme.
    """
    host = str(host)
    if host.startswith("[") and host.endswith("]"):
        host = host[1:-1]
    connection = http.client.HTTPConnection(host, port, timeout=timeout)
    try:
        connection.request("GET", path)
        response = connection.getresponse()
        body = response.read()
        if not 200 <= response.status < 300:
            return None
        data = json.loads(body.decode("utf-8"))
        return data if isinstance(data, dict) else None
    except (OSError, http.client.HTTPException, ValueError):
        return None
    finally:
        connection.close()

def dashboard_health(bind=None, port=None):
    """Health-Antwort des eigenen Dashboards; fremde Dienste zählen nicht.

    Der Health-Endpunkt ist absichtlich ohne Token lesbar. ``bind``/``port``
    erlauben die Abfrage gegen erneut aufgelöste Werte (AP13: ui.json). Zusätzlich
    zur App-Kennung muss die Instanzkennung der laufenden Laufzeit entsprechen;
    ein fremder Dienst auf dem Port wird dadurch nicht für vibe gehalten.
    """
    paths = vibe_paths.current()
    bind = paths.ui_bind if bind is None else bind
    port = paths.ui_port if port is None else port
    data = http_get_json(bind, port, "/api/health", timeout=2)
    if not isinstance(data, dict) or data.get("app") != "vibe":
        return None
    try:
        with open(paths.web_instance, encoding="utf-8") as handle:
            expected = handle.read().strip()
    except OSError:
        expected = ""
    if expected and data.get("instance") != expected:
        return None
    return data

def github_issues_sync(name):
    """Führt den Issues-Sync aus (Pull + Push + Close); Opt-in-Pflicht."""
    project = ppath(name)
    config = vibe_github.read_config(github_env_path(name))
    if not config["issues_enabled"]:
        raise ValueError(
            "Issues-Sync ist für dieses Projekt nicht aktiv " "(GITHUB_ISSUES_ENABLED=1)."
        )
    stats = vibe_issues.sync_issues(project, config)
    return True, vibe_issues.sync_message(stats)

def github_issues_state(name, ticket_id, state):
    """Setzt den Issues-Zustand (draft/ready/in-progress/open)."""
    project = ppath(name)
    config = vibe_github.read_config(github_env_path(name))
    if not config["issues_enabled"]:
        raise ValueError(
            "Issues-Sync ist für dieses Projekt nicht aktiv " "(GITHUB_ISSUES_ENABLED=1)."
        )
    number = vibe_issues.set_issue_state(project, config, ticket_id, state)
    return True, (
        "Zustand von "
        + str(ticket_id)
        + " (Issue #"
        + str(number)
        + ") auf "
        + str(state)
        + " gesetzt."
    )

class VerifyConfigError(ValueError):
    """Prüfkonfiguration ist unvollständig oder nur ein Platzhalter."""

VERIFY_MODES = ("quick", "package", "full")

def _editor(path):
    ed = os.environ.get("EDITOR") or shutil.which("nano") or shutil.which("vi") or "vi"
    subprocess.run([ed, path])

def _model_value(model, section, key):
    node = (model.get(section) or {}).get(key)
    return vibe_models.assertion_text(node)

def _model_sources(info):
    """Eindeutige Quellen mit Datum aus Katalogkopf und Angaben."""
    rows, seen = [], set()
    for item in info.get("quellen") or []:
        if not isinstance(item, dict):
            continue
        name, datum = str(item.get("name") or "").strip(), str(item.get("datum") or "").strip()
        if name and (name, datum) not in seen:
            seen.add((name, datum))
            rows.append((name, datum))
    if rows:
        return rows
    for model in info.get("models") or []:
        for section in ("fakten", "einschaetzungen"):
            for node in (model.get(section) or {}).values():
                if not isinstance(node, dict):
                    continue
                name, datum = (
                    str(node.get("quelle") or "").strip(),
                    str(node.get("datum") or "").strip(),
                )
                if name and (name, datum) not in seen:
                    seen.add((name, datum))
                    rows.append((name, datum))
    return rows

def _model_detail(model):
    print(col("b", model.get("name") or model.get("id")) + "  " + col("d", model.get("id", "")))
    print(
        "Anbieter:",
        model.get("anbieter") or "unbekannt",
        "| ID-Status:",
        model.get("id_status") or "unbekannt",
    )
    beleg = model.get("id_beleg") or {}
    if beleg:
        print(col("d", f"  ID-Beleg: {beleg.get('quelle', '?')} ({beleg.get('datum', '?')})"))
    price = model.get("preis") or {}
    line = "Preis: " + vibe_models.price_text(price)
    if price.get("status") != "unbekannt":
        line += f" | Quelle: {price.get('quelle', '?')} | Stand: {price.get('stand', '?')}"
    elif price.get("grund"):
        line += " | Grund: " + str(price.get("grund"))
    print(line)
    print("Fakten:")
    for key, node in (model.get("fakten") or {}).items():
        text = vibe_models.assertion_text(node)
        if vibe_models.is_unknown(node.get("wert") if isinstance(node, dict) else None):
            print(f"  {key}: {text}")
        else:
            print(
                f"  {key}: {text} [{node.get('art', '?')}] Quelle: {node.get('quelle', '?')}, Datum: {node.get('datum', '?')}"
            )
    print("Einschätzungen:")
    for key, node in (model.get("einschaetzungen") or {}).items():
        text = vibe_models.assertion_text(node)
        if vibe_models.is_unknown(node.get("wert") if isinstance(node, dict) else None):
            print(f"  {key}: {text}")
        else:
            print(
                f"  {key}: {text} [{node.get('art', '?')}] Quelle: {node.get('quelle', '?')}, Datum: {node.get('datum', '?')}"
            )
    for key, label in (("staerken", "Stärken"), ("schwaechen", "Schwächen")):
        rows = model.get(key) or []
        print(label + ":")
        if not rows:
            print("  keine Angaben")
        for node in rows:
            print(
                f"  - {vibe_models.assertion_text(node)} [{node.get('art', '?')}] Quelle: {node.get('quelle', '?')}, Datum: {node.get('datum', '?')}"
            )

def server_health():
    """Nur ein gesunder opencode-Server zählt; ein fremder 200er nicht.

    opencode antwortet auf ``/global/health`` mit einem JSON-Objekt, das
    ``healthy: true`` und eine Version enthält. Ein beliebiger Webserver auf
    demselben Port darf nicht als laufender opencode-Server gelten.
    """
    paths = vibe_paths.current()
    argv = ["curl", "-sf", "--max-time", "2"]
    try:
        with open(opencode_password_path(), encoding="utf-8") as handle:
            password = handle.read().strip()
    except OSError:
        password = ""
    if password:
        # Der lokale opencode-Server ist seit F19 mit Basic-Auth geschützt.
        # Ohne Anmeldung würde der Gesundheitscheck fälschlich "aus" melden.
        argv.extend(["-u", "opencode:" + password])
    # opencode v2 antwortet auf /api/info mit Version und Prozessdaten; der
    # frühere Endpunkt /global/health wird nur noch ohne Kennwort als
    # Rückfall für ältere Installationen geprüft.
    endpoints = [(paths.opencode_url + "/api/info", True)]
    if not password:
        endpoints.append((paths.opencode_url + "/global/health", False))
    for url, modern in endpoints:
        rc, out = run(argv + [url])
        if rc != 0:
            continue
        try:
            data = json.loads(out)
        except ValueError:
            continue
        if not isinstance(data, dict):
            continue
        version = data.get("version")
        if not isinstance(version, str) or not version.strip():
            continue
        if modern or data.get("healthy") is True:
            return out
    return None

def server_session():
    return profile_session("vibe-server")

def opencode_password_path():
    paths = vibe_paths.current()
    return os.path.join(paths.runtime, "opencode.password")

def ensure_opencode_password():
    """Legt das Kennwort des lokalen opencode-Servers an oder liest es.

    Das Kennwort bleibt in der Laufzeit; es wird nie als Argument übergeben.
    Der Serverprozess liest es beim Start über eine Datei-Referenz. Auf
    FUSE/NTFS sind Unix-Rechte nicht garantiert; die Datei wird trotzdem mit
    restriktiven Rechten angelegt, soweit das Dateisystem sie trägt.
    """
    paths = vibe_paths.current()
    path = opencode_password_path()
    try:
        with open(path, encoding="utf-8") as handle:
            existing = handle.read().strip()
    except OSError:
        existing = ""
    if existing:
        return path
    value = secrets.token_urlsafe(24)
    try:
        os.makedirs(paths.runtime, exist_ok=True)
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(value + "\n")
    except OSError as error:
        sys.exit("opencode-Kennwort konnte nicht angelegt werden: " + str(error))
    return path

GATES_USAGE = (
    "Aufruf: vibe gates [--project <projekt>] [status] "
    "[<schranke> <wert>]  Schranken: " + ", ".join(vibe_gates.DEFAULTS)
    if vibe_gates
    else "Aufruf: vibe gates — vibe_gates.py fehlt in der Installation"
)

def _gates_show(project_name=None):
    """Zeigt die wirksamen Schranken samt Herkunft (AP10)."""
    if vibe_gates is None:
        sys.exit("vibe_gates.py fehlt in der Installation; " "bitte Setup --update ausführen.")
    project_dir = None
    if project_name is not None:
        project_dir = ppath(project_name)
    else:
        project_name, project_dir = project_for_cwd()
    result = vibe_gates.effective(vibe_paths.current().state, project_dir)
    where = f" (Projekt: {project_name})" if project_name else ""
    print(col("b", "Wirksame Schranken des Läufers" + where + ":"))
    for key, entry in result["gates"].items():
        print(f"  {key:<14}{str(entry['value']):<6}{entry['origin']}")
    for message in result["problems"]:
        print(col("y", "Hinweis: " + message))

def ui_session():
    return profile_session("vibe-ui")

UI_PASSWORD_USAGE = "Aufruf: vibe ui password [set [--stdin]|clear|status]"

ASK_DEFAULT_TIMEOUT = 90.0

ASK_AUTONOMOUS_HINT = (
    "Der Nutzer ist nicht erreichbar. Entscheide selbst und "
    "dokumentiere die Entscheidung in deinem Abschlussbericht."
)

def col(c, s, stream=None):
    return f"{C[c]}{s}{C['0']}" if (stream or sys.stdout).isatty() else s

def profile_session(base):
    """Eigene tmux-Sitzung je Profil, damit Dev und Prod parallel laufen."""
    profile = vibe_paths.current().profile
    return base if profile == "prod" else base + "-" + profile
