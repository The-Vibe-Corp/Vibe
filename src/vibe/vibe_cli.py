"""Argumentparsing, Befehls-Dispatch und CLI-Hilfen.

Die Funktionen beziehen ihren Zustand direkt aus den Domänen- und
Dienstmodulen unterhalb der CLI.
"""

import getpass
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import time

from vibe import (
    vibe_assistant,
    vibe_audit,
    vibe_autonomous,
    vibe_cli_sessions,
    vibe_distro,
    vibe_gates,
    vibe_github,  # noqa: F401 - Modulattribut für Tests und Reexport
    vibe_harness,
    vibe_keys,
    vibe_models,
    vibe_opencode,
    vibe_packages,
    vibe_paths,
    vibe_questions,
    vibe_remote,
    vibe_runs,
    vibe_setup_opencode,
    vibe_storage,
    vibe_ui_config,
)
from vibe.output import col
from vibe.vibe_agents import (
    agent_backup_dir,
    agent_backups,
    agent_delete,
    agent_path,
    agent_read,
    agent_restore,
    agent_snapshot,
    agent_template,
    agent_write,
    agents_all,
    default_agent,
    profile_apply,
    profiles_load,
    project_agent_inventory,
    project_agent_rows,
    project_agents_load,
    repair_project_agent,
    require_agent,
    run_agent_default_model,
    run_agent_selection,
    vibe_agent_status,
)
from vibe.vibe_cli_github import cmd_github, github_cli  # noqa: F401 - Dispatch-Namen
from vibe.vibe_cli_run import (
    parse_run_args,
    render_already_running,
    render_pause_requested,
    render_pending_changes,
    render_start_failed,
    render_started,
    render_watch,
    runner_inner,
    validate_instruction,
    validate_resume_ids,
)
from vibe.vibe_cli_usage import (
    ASK_AUTONOMOUS_HINT,
    ASK_DEFAULT_TIMEOUT,
    GATES_USAGE,
    UI_PASSWORD_USAGE,
    USAGE,
    _editor,
)
from vibe.vibe_costs import _euro, _num, costs_overview, costs_project
from vibe.vibe_git import (
    _init_git,
    _test_agent_created,
    checkout_from_github,
    format_commit,
    git_info,
    git_run,
    pending_changes,
    run,
)
from vibe.vibe_models import models_info, models_list
from vibe.vibe_packages import VERIFY_MODES, VerifyConfigError
from vibe.vibe_permissions import (
    sandbox_check,
    sandbox_prune,
    sandbox_set,
    sandbox_status,
    sandbox_tools,
    write_dirs_add,
    write_dirs_custom,
    write_dirs_default,
    write_dirs_remove,
    write_dirs_reset,
)
from vibe.vibe_projects import (
    _pm,
    _real,
    add_feedback,
    apply_sandbox_default,
    copy_tree,
    default_workspace,
    ensure_gitignore,
    is_init,
    open_items,
    penv,
    ppath,
    project_for_cwd,
    project_map,
    projects,
    ptype,
    root_add,
    root_remove,
    roots,
    set_env_values,
    types,
    write_dirs,
)
from vibe.vibe_services import (
    active_web_owner,
    dashboard_health,
    ensure_opencode_password,
    in_container,
    port_in_use,
    server_health,
    server_session,
    ui_session,
)
from vibe.vibe_tmux import (
    MANAGED_VAR,
    PROFILE_VAR,
    RUNTIME_VAR,
    WEB_INSTANCE_VAR,
    InstanceRegistryError,
    child_exports,
    effective_tmux_tmpdir,
    instance_registry,
    instance_socket,
    logpath,
    new_instance_id,
    package_close,
    pause_after_active,
    pause_after_cancel,
    pause_after_request,
    pid_alive,
    run_key,
    run_registry,
    run_state,
    sess,
    session_marker,
    session_owned,
    session_owned_identity,
    tmux_argv,
    tmux_env,
    tmux_has,
    tmux_has_session,
    tmux_namespace_initialized,
    tmux_session_exists,
    tmux_session_state,
    tmux_wait_session_state,
)


def cmd_roots(action=None, path=None):
    try:
        if action == "add" and path:
            p = root_add(path)
            print(col("g", "Eingelesen: " + p))
        elif action in ("rm", "remove") and path:
            root_remove(path)
            print("Entfernt:", path)
        elif action:
            sys.exit("vibe roots [add <pfad>|rm <pfad>]")
    except ValueError as e:
        sys.exit(str(e))
    print(col("b", "Entwicklungsordner:"))
    pm = project_map()
    for r in roots():
        r_real = os.path.realpath(r)
        n = [k for k, v in pm.items() if os.path.dirname(v) == r or os.path.realpath(v) == r_real]
        print(f"  {r}  ({len(n)} Projekte{': ' + ', '.join(n) if n else ''})")
    uninit = [k for k in pm if not is_init(k)]
    if uninit:
        print(
            col(
                "y", "Nicht für vibe vorbereitet: " + ", ".join(uninit) + "  -> vibe init <projekt>"
            )
        )


def cmd_rights(name, action=None, path=None):
    try:
        if action in ("add", "rm", "remove"):
            if not path:
                sys.exit("Pfad fehlt: vibe rights <projekt> " + action + " <pfad>")
            if action == "add":
                write_dirs_add(name, path)
            else:
                write_dirs_remove(name, path)
        elif action == "reset":
            write_dirs_reset(name)
        elif action not in (None, "list"):
            sys.exit("vibe rights <projekt> [list|add <pfad>|rm <pfad>|reset]")
        dirs = write_dirs(name)
    except ValueError as e:
        sys.exit(str(e))
    defaults = write_dirs_default(name)
    print(
        col("b", f"Schreibrechte für {name}:") + ("" if write_dirs_custom(name) else "  (Standard)")
    )
    for d in dirs:
        print(f"  {d}" + ("  (Standard)" if d in defaults else ""))
    print(
        col(
            "d",
            "Anpassen: vibe rights "
            + name
            + " add|rm <pfad>, zurücksetzen: vibe rights "
            + name
            + " reset",
        )
    )
    print(
        col(
            "d",
            "Die Liste begrenzt edit, nicht Shell-Befehle (bash): Agenten mit Shellzugriff können außerhalb der Liste schreiben.",
        )
    )


def cmd_priority(name, action=None, values=None):
    try:
        if action == "set":
            if not values or not values.strip():
                sys.exit("Kennungen fehlen: vibe priority " + name + " set <Kennungen>")
            order = vibe_packages.normalize_order(ppath(name), values)
            set_env_values(name, {vibe_packages.ORDER_KEY: " ".join(order)})
        elif action == "clear":
            set_env_values(name, {vibe_packages.ORDER_KEY: ""})
        elif action not in (None, "list"):
            sys.exit("vibe priority <projekt> [list|set <Kennungen>|clear]")
        view = vibe_packages.priority_view(ppath(name))
    except ValueError as e:
        sys.exit(str(e))
    print(
        col("b", f"Priorisierung für {name}:")
        + (
            ""
            if view["order"]
            else "  (keine; Standardordnung: TICKETS vor FEEDBACK, dann Priorität)"
        )
    )
    marks = {
        "erledigt": col("d", "  (erledigt — der Priorisierung entnommen)"),
        "gesperrt": col("y", "  (BLOCKIERT)"),
        "wartet auf Merge": col("y", "  (wartet auf Merge)"),
        "fehlt": col("y", "  (unbekannt)"),
    }
    for entry in view["order"]:
        print(f"  {entry['id']}" + marks.get(entry["status"], ""))
    print(col("b", "Effektive Abarbeitungsreihenfolge:"))
    for index, item in enumerate(view["queue"], 1):
        print(f"  {index}. {item['id']}" + (col("d", "  (priorisiert)") if item["ordered"] else ""))
    print(
        col(
            "d",
            "Ändern: vibe priority "
            + name
            + " set <Kennungen>, leeren: vibe priority "
            + name
            + " clear",
        )
    )
    print(
        col(
            "d",
            "Die Priorisierung ist verbindlich: der Läufer wählt den ersten geeigneten Eintrag vor der Standardordnung; erledigte Aufgaben werden der Priorisierung entnommen.",
        )
    )


def _human_size(value):
    """Menschlich lesbare Byte-Größe mit dezimaler Einheit (AP6)."""
    size = float(max(0, value))
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if size < 1024 or unit == "TB":
            if unit == "B":
                return f"{int(size)} {unit}"
            return f"{size:.1f} {unit}".replace(".", ",")
        size /= 1024
    return f"{int(size)} B"


def _cmd_sandbox_prune(dry_run):
    """Zeigt und entfernt verwaiste Sandbox-Zustände (AP6)."""
    from vibe import vibe_sandbox

    candidates = vibe_sandbox.state_dir_candidates()
    removed = sandbox_prune(dry_run=dry_run)
    kept = max(0, len(candidates) - len(removed))
    usage = sum(vibe_sandbox.state_usage(root) for root in vibe_sandbox.state_roots())
    print(col("b", "Sandbox-Zustände:"))
    print(f"  {len(removed)} {'würden entfernt' if dry_run else 'entfernt'}, " + f"{kept} behalten")
    for path in removed:
        print("  " + ("würde entfernen: " if dry_run else "entfernt: ") + str(path))
    if dry_run:
        print(col("y", "Vorschau: --dry-run hat nichts entfernt."))
    print("Belegung:", _human_size(usage), f"({usage} Bytes)")


def cmd_sandbox(name, action=None, value=None):
    if name == "prune":
        if action not in (None, "--dry-run") or value is not None:
            sys.exit("vibe sandbox prune [--dry-run]")
        _cmd_sandbox_prune(action == "--dry-run")
        return
    try:
        if action in ("on", "off"):
            st = sandbox_set(name, action == "on")
        elif action == "tools":
            if value is None:
                sys.exit('Liste fehlt: vibe sandbox <projekt> tools "git node npm"')
            st = sandbox_tools(name, value)
        elif action == "check":
            result = sandbox_check(name)
            print(result["message"])
            sys.exit(0 if result["ok"] else 1)
        elif action in (None, "status", "list"):
            st = sandbox_status(name)
        else:
            sys.exit(
                'vibe sandbox <projekt> [status|on|off|tools "<liste>"|check]'
                "; vibe sandbox prune [--dry-run]"
            )
    except ValueError as e:
        sys.exit(str(e))
    state = "an" if st["enabled"] else "aus"
    print(col("b", f"Sandbox für {name}: {state}"))
    print("bubblewrap:", st["bwrap"] or "fehlt")
    print("Build-Werkzeuge:", " ".join(st["tools"]) or "(keine)")
    if st["missing_tools"]:
        print(col("r", "Fehlende Werkzeuge: " + ", ".join(st["missing_tools"])))
    print("Schreibverzeichnisse:")
    for d in st["write_dirs"]:
        print("  " + d)
    print("opencode-Zustand:", st["state_dir"])
    if st["error"]:
        print(col("r", "Fehler: " + st["error"]))
    print(
        col(
            "d",
            "Anpassen: vibe sandbox "
            + name
            + ' on|off|tools "git node npm". Die Sandbox begrenzt Schreiben auf diese Verzeichnisse und Tool-Caches; /tmp ist privat und schreibgeschützt, Temporärdateien liegen im Zustandsordner. MCP und Netzwerk bleiben erlaubt, Lesezugriffe werden nicht eingeschränkt.',
        )
    )


ASSISTANT_USAGE = (
    "vibe assistant [status|check|print-command -- <befehl>|run -- <befehl>|"
    "permissions [--apply|--reset]|audit [--limit N]]"
)


def _assistant_fail(message):
    """Beendet den Assistant-Befehl mit Exit 2 (Aufruf- oder Laufzeitfehler)."""
    print(message, file=sys.stderr)
    sys.exit(2)


def _assistant_status_text(state):
    """Deutsche Statusausgabe der Assistant-Sandbox."""
    print(col("b", "Assistant-Sandbox: " + ("an" if state["enabled"] else "aus")))
    print("bubblewrap:", state["bwrap"] or "fehlt")
    print("Arbeitsverzeichnis:", state["scratch"])
    print("Laufzeit:", state["runtime"])
    print("Netzwerk:", "getrennt" if state["network"] == "isolated" else "geteilt")
    print("Einhängepunkte:", len(state["mounts"]))
    for mount in state["mounts"]:
        print("  " + mount["mode"] + " " + mount["target"])
    if state["error"]:
        print(col("r", "Fehler: " + state["error"]))
    print(
        col(
            "d",
            "Nur Vibe-bezogene Pfade sind erreichbar; $HOME, ~/.ssh, ~/.gnupg, "
            "~/.aws und fremde Verzeichnisse bleiben ausgesperrt. Steuern: "
            "VIBE_ASSISTANT_SANDBOX=auto|on|off.",
        )
    )


def cmd_assistant(args):
    """CLI-Zugang zur Assistant-Sandbox (GH-307)."""
    action = args[0] if args else "status"
    rest = list(args[1:])
    if action in ("status", "check"):
        as_json = False
        for argument in rest:
            if argument == "--json":
                as_json = True
            else:
                _assistant_fail(ASSISTANT_USAGE)
        try:
            if action == "status":
                state = vibe_assistant.status()
                if as_json:
                    print(json.dumps(state, ensure_ascii=False, indent=1))
                else:
                    _assistant_status_text(state)
                sys.exit(0)
            result = vibe_assistant.check()
        except ValueError as error:
            _assistant_fail(str(error))
        if as_json:
            print(json.dumps(result, ensure_ascii=False, indent=1))
        else:
            print(result["message"])
        sys.exit(0 if result["ok"] else 1)
    if action in ("run", "print-command"):
        if not rest or rest[0] != "--" or len(rest) < 2:
            _assistant_fail(ASSISTANT_USAGE)
        command = rest[1:]
        try:
            if action == "print-command":
                print(shlex.join(vibe_assistant.wrap(command)))
                sys.exit(0)
            code = vibe_assistant.run(command)
        except ValueError as error:
            _assistant_fail(str(error))
        sys.exit(code or 0)
    if action == "permissions":
        if rest not in (["--apply"], ["--reset"]):
            _assistant_fail(ASSISTANT_USAGE)
        # Die Umsetzung liegt in vibe_permissions (getrenntes Arbeitspaket);
        # der Import bleibt lokal, damit die CLI ohne sie importierbar ist.
        from vibe import vibe_permissions

        function_name = (
            "assistant_permissions_apply" if rest[0] == "--apply" else "assistant_permissions_reset"
        )
        function = getattr(vibe_permissions, function_name, None)
        if function is None:
            _assistant_fail(
                "Rechte-Anwendung nicht verfügbar: vibe_permissions." + function_name + " fehlt."
            )
        try:
            agent = function()
        except ValueError as error:
            _assistant_fail(str(error))
        verb = "angewendet" if rest[0] == "--apply" else "zurückgesetzt"
        print(col("b", "Assistant-Rechte " + verb + ": " + str(agent)))
        sys.exit(0)
    if action == "audit":
        limit = 100
        as_json = False
        index = 0
        while index < len(rest):
            argument = rest[index]
            if argument == "--limit":
                if index + 1 >= len(rest):
                    _assistant_fail(ASSISTANT_USAGE)
                try:
                    limit = int(rest[index + 1], 10)
                except ValueError:
                    _assistant_fail("Ungültiges Limit: " + rest[index + 1])
                if limit < 1:
                    _assistant_fail("Limit muss mindestens 1 sein.")
                index += 2
            elif argument == "--json":
                as_json = True
                index += 1
            else:
                _assistant_fail(ASSISTANT_USAGE)
        found = vibe_audit.entries(limit=limit)
        if as_json:
            print(json.dumps(found, ensure_ascii=False, indent=1))
        else:
            for entry in found:
                print(json.dumps(entry, ensure_ascii=False))
            if not found:
                print("Keine Audit-Einträge.")
        sys.exit(0)
    _assistant_fail(ASSISTANT_USAGE)


STORAGE_USAGE = "vibe storage prune-locks [--dry-run] [--older-than SEKUNDEN]"


def _cmd_storage_prune_locks(args):
    """Entfernt Storage-Sperrdateien ohne gehaltene Sperre (AP9-T6)."""
    dry_run = False
    older_than = 3600.0
    index = 0
    while index < len(args):
        arg = args[index]
        if arg == "--dry-run":
            dry_run = True
            index += 1
        elif arg == "--older-than":
            if index + 1 >= len(args):
                sys.exit(STORAGE_USAGE)
            try:
                older_than = float(args[index + 1])
            except ValueError:
                sys.exit(STORAGE_USAGE)
            index += 2
        else:
            sys.exit(STORAGE_USAGE)
    result = vibe_storage.prune_locks(max_age=older_than, dry_run=dry_run)
    print(col("b", "Sperrdateien:"), result["directory"])
    print(
        f"  {len(result['removed'])} {'würden entfernt' if dry_run else 'entfernt'}, "
        f"{len(result['kept'])} gehalten, {len(result['skipped'])} übersprungen"
    )
    for name in result["removed"]:
        print("  " + ("würde entfernen: " if dry_run else "entfernt: ") + name)
    if dry_run:
        print(col("y", "Vorschau: --dry-run hat nichts entfernt."))


def cmd_storage(args):
    """CLI-Zugang zum Aufräumen der Storage-Sperrdateien (AP9-T6)."""
    if not args or args[0] != "prune-locks":
        sys.exit(STORAGE_USAGE)
    _cmd_storage_prune_locks(args[1:])


def cmd_pause(name, action=None):
    ppath(name)
    released = False
    try:
        if action in (None, "status", "list"):
            pass
        elif action in ("on", "an", "request"):
            pause_after_request(name)
        elif action in ("off", "aus", "cancel"):
            released = pause_after_cancel(name)
        else:
            sys.exit("vibe pause <projekt> [on|off]")
    except ValueError as e:
        sys.exit(str(e))
    if pause_after_active(name):
        print(col("y", "Pause nach dem aktuellen Arbeitspaket: angefordert"))
        print(
            col(
                "d",
                "Der laufende Agent wird nicht unterbrochen. Danach wird kein neues Paket gestartet; die Anforderung gilt einmalig.",
            )
        )
    elif released:
        print("Pause nach dem aktuellen Arbeitspaket: aufgehoben")
    else:
        print("Pause nach dem aktuellen Arbeitspaket: nicht angefordert")
        print(col("d", "Anfordern: vibe pause " + name + " on"))


def cmd_list():
    ps = projects()
    if not ps:
        print(
            f"Keine Projekte. Entwicklungsordner: {', '.join(roots())}. Neu: vibe new <name> <typ> oder vibe roots add <pfad>"
        )
        return
    print(
        col(
            "b",
            f"{'Projekt':22}{'Typ':9}{'Branch':14}{'Offen':6}{'Änd.':5}{'Lauf':7}Letzter Commit",
        )
    )
    for n in ps:
        br, dirty, commit = git_info(n)
        last = format_commit(commit)
        run = col("g", "läuft") if tmux_has(n) else "-"
        flag = "" if is_init(n) else col("y", " [nicht vorbereitet]")
        print(
            f"{n[:21]:22}{ptype(n):9}{br[:13]:14}{len(open_items(n)):<6}{dirty:<5}{run:7}{last}{flag}"
        )


def cmd_status(name):
    br, dirty, commit = git_info(name)
    print(col("b", f"{name}  ({ptype(name)})"), f" Branch {br}, {dirty} geänderte Dateien")
    print("Pfad:", ppath(name))
    print("Letzter Commit:", format_commit(commit))
    state = run_state(name)
    if state["running"]:
        print("Lauf:", col("g", f"aktiv {state['run_id']} (vibe attach {name})"))
    elif state["run_id"]:
        print("Lauf:", f"beendet {state['run_id']} ({state['state']}, Exit {state['exit_code']})")
    else:
        print("Lauf: keiner")
    try:
        sb = sandbox_status(name)
        print(
            "Sandbox:",
            (col("g", "an") if sb["enabled"] else "aus")
            + (
                ""
                if not sb["enabled"]
                else (", bereit" if not sb["error"] and sb["bwrap"] else ", nicht startbar")
            ),
        )
        print(
            "Sandbox-Zustand:",
            _human_size(sb.get("state_bytes", 0)),
            f"({sb.get('state_bytes', 0)} Bytes)",
        )
    except Exception as e:
        print("Sandbox:", col("r", str(e)))
    if pause_after_active(name):
        print(
            col(
                "y",
                "Pause nach dem aktuellen Arbeitspaket angefordert (vibe pause "
                + name
                + " off hebt sie auf)",
            )
        )
    if not is_init(name):
        print(col("y", "Nicht für vibe vorbereitet: vibe init " + name))
    items = open_items(name)
    print(col("b", f"Offene Arbeitspakete: {len(items)}"))
    for pid, title, st in items[:25]:
        print(f"  {col('y' if st != 'BLOCKIERT' else 'r', st):14} {pid:8} {title}")
    lg = logpath(name)
    if os.path.exists(lg):
        print("Log:", lg, time.strftime("(%d.%m. %H:%M)", time.localtime(os.path.getmtime(lg))))


def _run_preflight(name, p, agent, keep_changes, out):
    """Prüft die Startvoraussetzungen; ``False`` heißt: Läuft bereits."""
    if agent is not None:
        require_agent(agent)
    if tmux_has(name):
        print(render_already_running(name), file=out)
        return False
    if not is_init(name):
        sys.exit("Projekt ist nicht für vibe vorbereitet: vibe init " + name)
    # F27: Ein ausdrücklich angeforderter Neustart darf vorhandene Änderungen
    # behalten. Sie werden nur genannt, nie gestaged, committet, gestasht oder
    # wiederhergestellt; der Preflight lässt ausschließlich diesen Befund zu.
    pending = pending_changes(p) if keep_changes else ""
    if pending:
        print(render_pending_changes(pending), file=out)
    # GH-76: AGENTS.md gehört dem Projekt und wird bei einem Lauf weder
    # angelegt noch verändert. Die verbindlichen Läuferregeln liefert der
    # Läufer aus einer versteckten Plattformdatei.
    sandbox = sandbox_status(name)
    if sandbox["enabled"]:
        checked = sandbox_check(name)
        if not checked["ok"]:
            sys.exit(checked["message"])
    if pause_after_active(name):
        print(render_pause_requested(name, out), file=out)
    os.makedirs(vibe_paths.current().runtime, exist_ok=True)
    return True


VIBE_AGENT_MISSING_MESSAGE = (
    "Kein Vibe-Agent definiert. In der Agentenverwaltung muss ein Agent die Rolle 'vibe' erhalten."
)
VIBE_AGENT_MISSING_PREFIX = "Kein Vibe-Agent definiert"


def is_vibe_agent_missing_message(message):
    """Erkennt die stabile Meldung zum fehlenden Vibe-Agenten (GH-408).

    Einzige Quelle: ``_resolve_run_agent`` baut die Meldung daraus, und
    ``vibe_web._post_run`` ordnet einen gescheiterten Lauf darüber dem
    stabilen Fehlercode ``vibe_agent_missing`` zu.
    """
    return str(message or "").strip().startswith(VIBE_AGENT_MISSING_PREFIX)


def _resolve_run_agent(name, agent, env, out):
    """Bestimmt den Agenten und korrigiert einen veralteten Projekteintrag."""
    # Der Vibe-Agent ist der Standardagent. Eine Coder-Rolle greift nur noch,
    # solange kein Vibe-Agent definiert ist; damit bleibt ein Altbestand ohne
    # Rollenzuweisung startbar, ohne den Standardagenten zu verdrängen.
    status = vibe_agent_status()
    # Ein definierter Vibe-Agent muss ein Modell haben. Diese Sperre gilt
    # ausnahmslos und damit auch dann, wenn in der Projektdatei noch ein
    # alter AGENT-Eintrag steht: Der Vibe-Agent ist der Standardagent.
    if status["name"] and not status["configured"]:
        sys.exit(
            "Der Vibe-Agent '"
            + status["name"]
            + "' hat kein Modell konfiguriert. Ohne Modell können keine Projekte ausgeführt werden."
        )
    # Die Ausnahme für Altbestände gilt nur, solange gar kein Vibe-Agent
    # definiert ist: dann bleibt ein ausdrücklich gewählter Agent oder die
    # Coder-Rolle startbar. Ein gespeicherter AGENT kann nach einer Umbenennung
    # veraltet sein; er wird deshalb gegen die systemweit vorhandenen und im
    # Projekt aktiven Agenten geprüft. Nur der gespeicherte Wert wird
    # automatisch ersetzt, nie ein ausdrücklich übergebenes Argument.
    stored_agent = (env.get("AGENT") or "").strip()
    if agent is None and status["name"] and stored_agent:
        config, _snapshot = project_agents_load(name)
        active = set(config["aktiv"])
        active.add(status["name"])
        inventory = project_agent_inventory(name)
        if stored_agent not in inventory or stored_agent not in active:
            replacement = status["name"]
            if replacement in inventory and replacement in active:
                print(
                    col(
                        "y",
                        f"Agent '{stored_agent}' ist nicht verfügbar oder im Projekt nicht aktiv; verwende '{replacement}' und korrigiere .vibe/project.env.",
                    ),
                    file=out,
                )
                try:
                    repair_project_agent(name, replacement)
                except (OSError, ValueError, vibe_storage.StorageError) as error:
                    print(
                        col(
                            "r",
                            "AGENT in .vibe/project.env konnte nicht korrigiert werden: "
                            + str(error),
                        ),
                        file=out,
                    )
                stored_agent = replacement
    agent = agent or stored_agent or status["name"]
    if not agent:
        agent = default_agent()
    if not agent:
        sys.exit(VIBE_AGENT_MISSING_MESSAGE)
    return require_agent(agent)


def cmd_run(
    name,
    agent=None,
    out=None,
    keep_changes=False,
    continue_session=None,
    resume_package=None,
    resume_worktree=None,
    resume_branch=None,
    instruction=None,
):
    paths = vibe_paths.current()
    out = out or sys.stdout
    p = ppath(name)
    # AP14: Fortsetzung in derselben Modell-Session. Die Kennung reist als
    # Umgebungsvariable zum Läufer und wird vor der Übergabe rigoros
    # geprüft, damit sie nie als zusätzliches Kommando ausgewertet wird.
    try:
        validate_resume_ids(continue_session, resume_package)
        instruction = validate_instruction(instruction)
    except ValueError as error:
        sys.exit(str(error))
    if not _run_preflight(name, p, agent, keep_changes, out):
        return
    env = penv(name)
    agent = _resolve_run_agent(name, agent, env, out)
    # B3: Zusatzanweisungen (F19) brauchen die Kennwortdatei <runtime>/opencode.password.
    # Nur "vibe server start" legte sie bisher an; jeder andere Einstieg (Dashboard,
    # autonome Läufe) endete beim Senden mit "Kennwortdatei fehlt". Der Laufstart
    # richtet die Anmeldung deshalb automatisch ein: neue Zufallskennung nur, wenn
    # die Datei fehlt, bestehender Inhalt bleibt unverändert. Ein Anlagefehler
    # bricht den Laufstart mit der Meldung von ensure_opencode_password ab.
    ensure_opencode_password()
    try:
        # SPEC-Reihenfolge: Team-/Projektauswahl vor dem Agentenstandardmodell.
        model = run_agent_selection(name, agent) or run_agent_default_model(agent)
    except ValueError as error:
        sys.exit(str(error))
    key = run_key(name)
    run_id = vibe_runs.new_run_id(key)
    session = sess(name)
    namespace = effective_tmux_tmpdir(paths.runtime, create=True)
    registry = run_registry()
    registry.start(
        project=_real(p),
        name=name,
        key=key,
        agent=agent,
        session=session,
        log=logpath(name),
        verify_log=logpath(name, "verify"),
        run_id=run_id,
        state="starting",
        model=model,
        tmux_tmpdir=namespace,
    )
    # Alte, zu große Protokolle werden vor dem Start rotiert; der neue Lauf
    # beginnt immer in einer frischen Datei.
    for path in (logpath(name), logpath(name, "verify")):
        try:
            vibe_runs.rotate_log(path)
        except OSError:
            pass
    # Pfad und Agent bleiben Argumente; das Skript selbst ist konstant.
    # Kein abschließendes "read": Der Agentenlauf endet mit dem Läufer, damit
    # vibe ihn nicht weiter als aktiv meldet. Die Ausgabe bleibt im Log.
    # Der Anzeigename bleibt ein eigenes Argument ($0, wird nie ausgewertet);
    # Laufschlüssel, ID, Sitzung, Skript, Pfad und Agent folgen als Argumente.
    # Die Modellüberschreibung des Projekts reist als weitere Position mit und
    # wird erst im Läufer an opencode übergeben; Agentendateien bleiben
    # unverändert, andere Projekte sehen die Überschreibung nicht.
    # F22: Nur der Produktpfad aktiviert die Rückfrage-Assistenz im Preflight.
    # F27: Die ausdrückliche Neustart-Absicht reist als Umgebungsvariable zum
    # Läufer; sie wird nie als Positionsargument ausgewertet.
    inner = runner_inner(
        keep_changes,
        continue_session,
        resume_package,
        resume_worktree,
        resume_branch,
        instruction=instruction or None,
    )
    rc, output = run(
        tmux_argv(
            session,
            "new-session",
            "-d",
            "-s",
            session,
            "-e",
            MANAGED_VAR + "=run",
            "-e",
            RUNTIME_VAR + "=" + paths.runtime,
            "-e",
            PROFILE_VAR + "=" + paths.profile,
            "-c",
            p,
            "bash",
            "-lc",
            inner,
            name,
            key,
            run_id,
            session,
            os.path.join(paths.code_bin, "vibe-run.sh"),
            p,
            agent,
            model,
            own_socket=True,
        ),
        env=tmux_env(tmux_tmpdir=namespace),
    )
    if rc != 0:
        registry.finish(run_id, exit_code=None, state="failed")
        print(render_start_failed(output, out), file=out)
        return
    print(
        render_started(run_id, session, agent, model, vibe_setup_opencode.model_warning(model)),
        file=out,
    )
    print(render_watch(name), file=out)


def cmd_run_cli(args):
    """``vibe run <projekt> [agent] [--keep-changes]`` ohne Positionsverwechslung.

    Die Option darf vor oder nach dem Agenten stehen. Unbekannte Optionen
    werden abgelehnt, statt als Agentenname zu gelten.
    """
    try:
        command = parse_run_args(args)
    except ValueError as error:
        sys.exit(str(error))
    cmd_run(
        command.name,
        command.agent,
        keep_changes=command.keep_changes,
    )


def cmd_attach(name):
    if not tmux_has(name):
        sys.exit("Keine laufende Sitzung für " + name)
    session = sess(name)
    namespace = None
    path = project_map().get(name)
    if path:
        record = run_registry().latest(project=_real(path))
        if record:
            namespace = str(record.get("tmux_tmpdir") or "").strip() or None
    subprocess.run(
        tmux_argv(session, "attach", "-t", session, own_socket=True),
        env=tmux_env(tmux_tmpdir=namespace),
    )


def cmd_logs(name):
    lg = logpath(name)
    if not os.path.exists(lg):
        sys.exit("Noch kein Log: " + lg)
    try:
        subprocess.run(["tail", "-n", "60", "-f", lg])
    except KeyboardInterrupt:
        pass


def cmd_stop(name, run_id=None, out=None):
    """Beendet genau einen Lauf des Projekts; fremde Läufe bleiben unberührt."""
    out = out or sys.stdout
    # Ein Stopp darf auch dann die Sitzung beenden, wenn das Projektverzeichnis
    # nicht (mehr) auffindbar ist; dann gibt es nur keinen Registereintrag.
    path = project_map().get(name)
    project = _real(path) if path else None
    registry = run_registry()
    record = None
    if run_id:
        record = registry.get(run_id)
        if not record:
            sys.exit(f"Lauf {run_id} ist nicht bekannt.")
        if project is None or _real(record.get("project") or "") != project:
            sys.exit(f"Lauf {run_id} gehört nicht zu Projekt {name}; nichts beendet.")
        # Ein bereits beendeter Lauf darf nicht die Sitzung eines neueren Laufs
        # desselben Projekts beenden.
        if record.get("state") not in vibe_runs.LIVE_STATES:
            print(
                "Lauf",
                run_id,
                "ist bereits beendet ("
                + str(record.get("state"))
                + ", Exit "
                + str(record.get("exit_code"))
                + ").",
                file=out,
            )
            return
    else:
        record = registry.latest(project=project) if project else None
        if record and record.get("state") not in vibe_runs.LIVE_STATES:
            record = None
    session = (record or {}).get("session") or sess(name)
    namespace = (record or {}).get("tmux_tmpdir") or None
    if namespace:
        namespace = os.path.abspath(str(namespace))

    def has_session():
        if namespace:
            return tmux_has_session(name, tmux_tmpdir=namespace)
        return tmux_has_session(name)

    if record is None and not has_session():
        print("Kein laufender Lauf für", name, file=out)
        return
    # Nur eine von vibe markierte Sitzung ist ein verwalteter Lauf. Ein
    # Registereintrag allein genügt nicht, weil eine fremde Sitzung denselben
    # Namen tragen kann; "unbekannt" toleriert nur Attrappen ohne Auskunft.
    if namespace:
        marker = session_marker(session, own_socket=True, tmux_tmpdir=namespace)
    else:
        marker = session_marker(session, own_socket=True)
    if record is not None:
        if marker not in ("run", "unbekannt"):
            sys.exit(f"tmux-Sitzung {session} gehört nicht zu vibe; nichts beendet.")
    elif marker != "run":
        sys.exit(f"tmux-Sitzung {session} gehört nicht zu vibe; nichts beendet.")
    rc, output = run(
        tmux_argv(session, "kill-session", "-t", session, own_socket=True),
        env=tmux_env(tmux_tmpdir=namespace),
    )
    if rc != 0:
        if record is not None and not has_session():
            # V-026: Hat der Läufer das Ende bereits festgehalten (z. B. mit
            # Signalnotiz), bleibt dieser Eintrag unverändert.
            registry.finish(record["id"], exit_code=None, state="ended", only_live=True)
            print("Lauf", record["id"], "war bereits beendet.", file=out)
            return
        sys.exit("Lauf nicht beendbar: " + output)
    if record is not None:
        # V-026: Der Signalhandler des Läufers kann zuerst schreiben. Ein
        # bereits beendeter Eintrag behält dann Zustand und Notiz; der Stopp
        # überschreibt ihn nicht.
        registry.finish(record["id"], exit_code=None, state="stopped", only_live=True)
        print("Beendet:", name, "Lauf", record["id"], file=out)
    else:
        print("Beendet:", name, file=out)


def cmd_runs(action="list"):
    """Zeigt das Laufregister; ``prune`` beendet verwaiste Einträge.

    Verwaist ist ein Eintrag in ``starting``/``running``, dessen tmux-Sitzung
    nicht mehr existiert. Aufgeräumt wird ausschließlich das Register, nie eine
    tmux-Sitzung; laufende Sitzungen und beendete Einträge bleiben unverändert.
    """
    action = (action or "list").lower()
    if action not in ("list", "prune"):
        sys.exit("vibe runs [list|prune]")
    registry = run_registry()
    records = registry.all()
    if action == "list":
        if not records:
            print("Keine Läufe im Register.")
            return
        for record in reversed(records):
            register_state = record.get("state") or "?"
            session = str(record.get("session") or "")
            live = None
            if register_state in vibe_runs.LIVE_STATES and session:
                live = tmux_session_state(
                    session,
                    own_socket=True,
                    tmux_tmpdir=record.get("tmux_tmpdir") or None,
                )
            state = vibe_runs.effective_run_state(register_state, live)
            line = f"{record.get('id', '?')}  {state}"
            if register_state in vibe_runs.LIVE_STATES:
                if not session:
                    line += "  Sitzung nicht prüfbar"
                elif live is True:
                    line += f"  Sitzung {session} läuft"
                elif live is False:
                    line += f"  Sitzung {session} verwaist"
                else:
                    line += f"  Sitzung {session} nicht prüfbar"
            print(line + "  " + str(record.get("project") or "?"))
        return
    ended = running = unknown = 0
    for record in records:
        if record.get("state") not in vibe_runs.LIVE_STATES:
            continue
        run_id = record.get("id") or "?"
        session = str(record.get("session") or "")
        if not session:
            print(f"Unverändert: {run_id} (keine Sitzungsangabe, nicht prüfbar)")
            unknown += 1
            continue
        live = tmux_session_state(
            session, own_socket=True, tmux_tmpdir=record.get("tmux_tmpdir") or None
        )
        if live is None:
            print(f"Unverändert: {run_id} (Sitzung {session} nicht prüfbar)")
            unknown += 1
            continue
        if live:
            print(f"Läuft weiter: {run_id} (Sitzung {session})")
            running += 1
            continue
        registry.finish(run_id, exit_code=None, state="ended")
        print(f"Verwaist beendet: {run_id} (Sitzung {session} fehlt)")
        ended += 1
    print(f"{ended} verwaiste Einträge beendet, {running} laufen weiter, {unknown} nicht prüfbar.")


def cmd_sessions(args, out=None, start_run=None):
    """AP19: Sessions auflisten, Standardlimit pflegen, eine Session fortsetzen."""
    return vibe_cli_sessions.cmd_sessions(args, out=out, start_run=start_run or cmd_run)


def cmd_package_close(args):
    """``vibe package close <projekt> <id>``: PR-only-Paket abschließen."""
    args = list(args or [])
    if not args or args[0] != "close":
        sys.exit("Aufruf: vibe package close <projekt> <id>")
    rest = args[1:]
    if len(rest) < 2:
        sys.exit("Aufruf: vibe package close <projekt> <id>")
    ok, message = package_close(rest[0], rest[1])
    print(message)
    sys.exit(0 if ok else 1)


def verify_command(name, mode="quick"):
    """Prüfbefehl des Projekts; ``None``, wenn keiner konfiguriert ist.

    Einzige Quelle ist ``.vibe/project.env`` des Projekts. Die Umgebung wird
    bewusst nicht gelesen: Ein exportierter ``VERIFY_FULL``-Wert eines anderen
    Projekts oder einer Prüfumgebung würde sonst still fremde Prüfungen
    ausführen. Nur für ``TYPE=android`` dient die Android-Abnahme aus
    ``_toolchain/verify`` als Rückfall; ein Nicht-Android-Projekt wird nie
    still mit Android-Abnahmedateien geprüft.
    """
    vibe_paths.current()
    if mode not in VERIFY_MODES:
        raise VerifyConfigError(
            f"Unbekannter Prüfmodus: {mode} (erlaubt: " + ", ".join(VERIFY_MODES) + ")"
        )
    p = ppath(name)
    env = penv(name)
    key = {"quick": "VERIFY_QUICK", "package": "VERIFY_PACKAGE", "full": "VERIFY_FULL"}[mode]
    cmd = (env.get(key) or "").strip()
    if "TODO" in cmd:
        raise VerifyConfigError(
            f"Platzhalter in {key} ({ppath(name)}/.vibe/project.env): "
            "ein TODO-Befehl ist keine Prüfung."
        )
    if cmd:
        return cmd
    script = os.path.join(vibe_paths.current().verify_dir, "verify.sh")
    if ptype(name) == "android" and os.path.exists(script):
        return shlex.join(["bash", script, p, mode])
    return None


def verify_argv(name, mode="quick"):
    """Einzige Shellgrenze für projektkonfigurierte Prüfbefehle."""
    cmd = verify_command(name, mode)
    if not cmd:
        return None
    return ["bash", "-lc", "if [ -f ~/.bashrc ]; then source ~/.bashrc; fi; " + cmd]


def cmd_verify(name, mode="quick"):
    if mode not in VERIFY_MODES:
        print(
            f"Unbekannter Prüfmodus: {mode} (erlaubt: " + ", ".join(VERIFY_MODES) + ")",
            file=sys.stderr,
        )
        sys.exit(2)
    try:
        argv = verify_argv(name, mode)
    except VerifyConfigError as error:
        print(str(error), file=sys.stderr)
        sys.exit(3)
    if not argv:
        print(
            f"Keine Prüfbefehle in {ppath(name)}/.vibe/project.env (VERIFY_QUICK / VERIFY_PACKAGE / VERIFY_FULL).",
            file=sys.stderr,
        )
        sys.exit(3)
    # Der Exitcode der Prüfung ist das Ergebnis; er wird nicht geglättet.
    sys.exit(subprocess.run(argv, cwd=ppath(name)).returncode)


def cmd_feedback(name):
    print("Neuer Punkt für", name, "(leere Titelzeile = Abbruch)")
    title = input("Titel: ").strip()
    if not title:
        return
    description = input("Beschreibung: ").strip()
    n = add_feedback(name, title, description)
    print(col("g", f"{n} eingetragen. Starten mit: vibe run {name}"))


def cmd_types():
    vibe_paths.current()
    print("Projekttypen (Ordner unter " + vibe_paths.current().templates + "):")
    for t in types():
        e = vibe_storage.read_env_file(
            os.path.join(vibe_paths.current().templates, t, ".vibe", "project.env")
        )
        print(f"  {t:10} quick: {e.get('VERIFY_QUICK', '-')}")
    print("Neuen Typ anlegen = Ordner templates/<typ>/ mit AGENTS.md und .vibe/project.env.")


def cmd_platform_instructions(args):
    """Schreibt den versteckten Plattformtext für Agentenläufe (GH-76).

    Der Text liegt außerhalb jedes Projekts und wird von opencode über die
    Inline-Konfiguration als zusätzliche ``instructions``-Quelle geladen. Ein
    vorhandenes Ziel wird byte-identisch neu geschrieben; ein Symlink wird
    abgelehnt, damit nie eine fremde Datei verändert wird. Die letzte
    stdout-Zeile ist der absolute Pfad der geschriebenen Datei.
    """
    directory = None
    index = 0
    while index < len(args):
        token = args[index]
        if token == "--directory":
            if index + 1 >= len(args):
                sys.exit("Aufruf: vibe platform-instructions --directory <ordner>")
            directory = args[index + 1]
            index += 2
            continue
        sys.exit("Aufruf: vibe platform-instructions --directory <ordner>")
    if not directory:
        sys.exit("Aufruf: vibe platform-instructions --directory <ordner>")
    try:
        path = vibe_harness.write_platform_instructions(directory)
    except (vibe_harness.HarnessError, OSError, vibe_storage.StorageError) as error:
        sys.exit(str(error))
    print(path)


def cmd_init(name, typ=None, out=None):
    vibe_paths.current()
    out = out or sys.stdout
    p = ppath(name)
    stored_type = ptype(name)
    available = types()
    if not typ:
        typ = stored_type
    elif typ not in available and typ != stored_type:
        sys.exit(f"Unbekannter Typ '{typ}'. Vorhanden: {', '.join(available)}")
    templates = vibe_paths.current().templates
    created = copy_tree(os.path.join(templates, "common"), p, name)
    if typ in available:
        created += copy_tree(os.path.join(templates, typ), p, name)
        env_path = os.path.join(p, ".vibe", "project.env")
        if os.path.isfile(env_path):
            if vibe_storage.read_env_file(env_path).get("TYPE") != typ:
                # Ein Typwechsel wird in der bestehenden project.env persistiert;
                # copy_tree überschreibt vorhandene Dateien bewusst nicht.
                set_env_values(name, {"TYPE": typ}, quote=False)
    gitignore = ensure_gitignore(p)
    apply_sandbox_default(p)
    print(
        col("g", f"{name}: als '{typ}' vorbereitet.", stream=out)
        + (" Neu angelegt: " + ", ".join(created) if created else " Nichts zu ergänzen."),
        file=out,
    )
    if gitignore:
        action = "angelegt" if gitignore == "created" else "ergänzt"
        print(
            f".gitignore {action}: .vibe/ wird nicht versioniert; vorhandene Inhalte blieben unverändert.",
            file=out,
        )
    if _test_agent_created(created):
        print(
            "Unabhängiger Test-Agent ergänzt; vorhandene Agentendateien und TESTER blieben unverändert.",
            file=out,
        )
    print(
        "Vorhandene Dateien wurden nicht verändert. Nicht committet: bitte prüfen und selbst committen.",
        file=out,
    )
    if typ not in ("android",):
        print(
            "Prüfbefehle in .vibe/project.env eintragen (VERIFY_QUICK / VERIFY_FULL), sonst bricht die Abschlussprüfung ab.",
            file=out,
        )


def _check_template(value):
    if any(char in value for char in ("\x00", "\n", "\r")):
        sys.exit("Vorlage enthält unerlaubte Steuerzeichen.")
    return value


def cmd_new(name, typ, tpl=None, out=None, folder=None):
    vibe_paths.current()
    out = out or sys.stdout
    if not re.fullmatch(r"[a-z0-9][a-z0-9_-]*", name):
        sys.exit("Name: nur a-z, 0-9, _ und -")
    if typ not in types():
        sys.exit(f"Unbekannter Typ '{typ}'. Vorhanden: {', '.join(types())}")
    # GH-378: optionaler Zielordner für Aufrufer wie das Finish-Formular;
    # ohne Angabe bleibt es beim effektiven Standardordner.
    base = default_workspace()
    if isinstance(folder, str) and folder.strip():
        base = os.path.abspath(os.path.expanduser(folder.strip()))
    p = os.path.join(base, name)
    if os.path.exists(p):
        sys.exit("Existiert schon: " + p)
    if typ == "android":
        if tpl is not None:
            _check_template(tpl)
        if not tpl:
            if not sys.stdin.isatty():
                sys.exit("Android braucht eine Vorlage (Parameter vorlage).")
            print(run(["android", "create", "--list"], timeout=60)[1], file=out)
            tpl = _check_template(
                input("Vorlage (aus der Liste, z. B. die Compose-Vorlage): ").strip()
            )
        rc, output = run(
            ["android", "create", f"--name={name.capitalize()}", f"--output={p}", tpl], timeout=300
        )
        print(output, file=out)
        if rc != 0 or not os.path.isdir(p):
            sys.exit("android create fehlgeschlagen")
    else:
        os.makedirs(p)
    copy_tree(os.path.join(vibe_paths.current().templates, "common"), p, name)
    copy_tree(os.path.join(vibe_paths.current().templates, typ), p, name)
    ensure_gitignore(p)
    apply_sandbox_default(p)
    rc, output = _init_git(p)
    if rc != 0:
        print(col("y", "Git-Hinweis: " + output, stream=out), file=out)
    else:
        child = dict(os.environ)
        child.update(vibe_paths.current().child_env())
        try:
            clone = vibe_remote.make_local_clone(p, environ=child)
        except (ValueError, OSError) as error:
            print(
                col(
                    "y",
                    "Lokaler Remote-Hinweis: "
                    + str(error)
                    + " Das Projekt bleibt nutzbar; der Lauf richtet den Remote später ein.",
                    stream=out,
                ),
                file=out,
            )
        else:
            message = str(clone.get("message") or "Lokaler Remote eingerichtet.")
            print(col("g", message, stream=out), file=out)
    _pm.clear()
    print(col("g", f"Projekt {name} ({typ}) angelegt: {p}", stream=out), file=out)
    print(
        "Als Nächstes: SPEC.md füllen und Tickets im Dashboard anlegen, dann vibe run",
        name,
        file=out,
    )


def _parse_clone_cli(rest):
    """CLI-Optionen für „vibe clone <url> [name] --branch <branch>“."""
    positional = []
    branch = None
    index = 0
    while index < len(rest):
        token = rest[index]
        if token == "--branch":
            if index + 1 >= len(rest):
                raise ValueError("Option --branch erwartet einen Branch-Namen")
            branch = rest[index + 1]
            index += 1
        else:
            positional.append(token)
        index += 1
    if len(positional) < 1:
        raise ValueError("Remote-Adresse fehlt: vibe clone <url> [name]")
    url = positional[0]
    name = positional[1] if len(positional) > 1 else None
    return url, name, branch


def cmd_clone(url, name=None, branch=None, out=None):
    """CLI für „vibe clone <url> [name] [--branch <branch>]“."""
    out = out or sys.stdout
    try:
        found, summary = checkout_from_github(url, name, branch=branch)
    except (ValueError, OSError, vibe_storage.StorageError) as error:
        sys.exit(str(error))
    print(col("g", "Projekt " + found + " ausgecheckt und eingerichtet."), file=out)
    print(summary, file=out)
    print("Änderungen am Arbeitsbaum liegen vor: bitte prüfen und selbst committen.", file=out)


def _parse_remote_clone_cli(rest):
    """CLI-Optionen für „vibe remote-clone <projekt|pfad> [--base <branch>]“."""
    positional = []
    base = None
    index = 0
    while index < len(rest):
        token = rest[index]
        if token == "--base":
            if index + 1 >= len(rest):
                raise ValueError("Option --base erwartet einen Branch-Namen")
            base = rest[index + 1]
            index += 1
        else:
            positional.append(token)
        index += 1
    if len(positional) > 1:
        raise ValueError("Aufruf: vibe remote-clone <projekt|pfad> [--base <branch>]")
    return (positional[0] if positional else None), base


def _git_work_tree(path):
    if not path or not os.path.isdir(path):
        return False
    rc, output = git_run(path, "rev-parse", "--is-inside-work-tree")
    return rc == 0 and output.strip().splitlines()[-1:] == ["true"]


def cmd_remote_clone(rest, out=None):
    """CLI für „vibe remote-clone <projekt|pfad> [--base <branch>]“."""
    out = out or sys.stdout
    arguments = [rest] if isinstance(rest, str) else list(rest or [])
    try:
        argument, base = _parse_remote_clone_cli(arguments)
    except ValueError as error:
        sys.exit(str(error))
    if not argument:
        print(USAGE, file=out)
        return
    project = argument if _git_work_tree(argument) else ppath(argument)
    child = dict(os.environ)
    child.update(vibe_paths.current().child_env())
    try:
        result = vibe_remote.configure_clone_tracking(project, base=base, environ=child)
    except (ValueError, OSError, vibe_storage.StorageError) as error:
        sys.exit(str(error))
    message = str(result.get("message") or "Klon-Verfolgung eingerichtet.")
    print(col("g", message, stream=out), file=out)


def cmd_agents():
    vibe_paths.current()
    rows = agents_all()
    if not rows:
        sys.exit("Keine Agenten gefunden. Globaler Ordner: " + vibe_paths.current().agents_dir)
    print(col("b", f"{'Agent':28}{'Geltung':16}{'Modus':10}{'Modell':40}Beschreibung"))
    for a in rows:
        tags = []
        if a["role"]:
            tags.append("Rolle " + a["role"])
        if a["conflict"]:
            tags.append("Konflikt")
        if not a["valid"]:
            tags.append("defekt")
        tag = " (" + ", ".join(tags) + ")" if tags else ""
        print(
            f"{(a['name'] + tag)[:27]:28}{('global' if a['scope'] == 'global' else 'Projekt ' + a['scope'])[:15]:16}{a['mode']:10}{a['model'][:39]:40}{a['description'][:50]}"
        )
        print(col("d", "  " + a["priority"]))
    print(
        col(
            "d",
            "Projektagenten überschreiben gleichnamige globale Agenten. Rollen sind in profiles.json konfiguriert.",
        )
    )


def cmd_project_agents(name):
    """Zeigt Auswahl und Modellüberschreibungen eines Projekts."""
    vibe_paths.current()
    rows = project_agent_rows(name)
    if not rows:
        sys.exit("Keine Agenten gefunden. Globaler Ordner: " + vibe_paths.current().agents_dir)
    print(col("b", f"{'Agent':28}{'Geltung':16}{'Auswahl':8}{'Modell':40}Überschreibung"))
    for row in rows:
        if row.get("opencode"):
            scope = "opencode"
        else:
            scope = "global" if row["scope"] == "global" else "Projekt " + row["scope"]
        print(
            f"{row['name'][:27]:28}{scope[:15]:16}{('ja' if row['selected'] else 'nein'):8}"
            f"{row['effective_model'][:39]:40}{row['override']}"
        )
    print(
        col(
            "d",
            "Auswahl und Modellüberschreibung gelten nur für dieses Projekt; "
            "ohne Überschreibung gilt das Modell aus der Agentendatei. "
            "general/explore sind opencode-eigene Subagenten (kein Dateiagent).",
        )
    )


def cmd_agent(action, name, scope="global", backup=None):
    vibe_paths.current()
    try:
        if scope != "global" and scope not in projects():
            sys.exit("Unbekannter Bereich '" + scope + "' (global oder Projektname).")
        if action == "show":
            print(agent_read(scope, name))
            return
        if action == "backups":
            rows = agent_backups(scope, name)
            folder = agent_backup_dir(scope)
            if not rows:
                print("Keine Sicherung für", name, "in", folder)
                return
            print(col("b", f"Sicherungen für {name} ({folder}):"))
            for row in reversed(rows):
                path = os.path.join(folder, row)
                print(f"  {row}  ({os.path.getsize(path)} Bytes)")
            print(
                col(
                    "d",
                    "Wiederherstellen: vibe agent restore " + name + " " + scope + " <sicherung>",
                )
            )
            return
        if action == "restore":
            result = agent_restore(scope, name, backup)
            print(
                col(
                    "g",
                    "Wiederhergestellt: " + agent_path(scope, name) + " aus " + result["backup"],
                )
            )
            if result["safety"]:
                print("Vorheriger Stand gesichert:", result["safety"])
            return
        if action == "rm":
            agent_delete(scope, name)
            print("Gelöscht (Sicherung in " + vibe_paths.current().agent_backups + "):", name)
            return
        if action in ("new", "edit"):
            if action == "new":
                base_text, expected = (
                    agent_template("Kurzbeschreibung eintragen", prompt=""),
                    vibe_storage.MISSING,
                )
            else:
                snapshot = agent_snapshot(scope, name)
                base_text, expected = snapshot.text, snapshot.digest
            tf = tempfile.NamedTemporaryFile("w", suffix=".md", delete=False, encoding="utf-8")
            tf.write(base_text)
            tf.close()
            _editor(tf.name)
            text = open(tf.name, encoding="utf-8").read()
            os.unlink(tf.name)
            warn = agent_write(scope, name, text, create=(action == "new"), expected=expected)
            print(col("g", "Gespeichert: " + agent_path(scope, name)))
            for x in warn:
                print(col("y", "Hinweis: " + x))
            return
        sys.exit(
            "vibe agent new|edit|show|rm|backups|restore <name> [global|<projekt>] [sicherung]"
        )
    except ValueError as e:
        sys.exit(str(e))


def print_model_detail(model, out=None):
    """Gibt die Detailzeilen eines Modells mit den bisherigen Farben aus."""
    out = out or sys.stdout
    lines = vibe_models.model_detail_lines(model)
    name = model.get("name") or model.get("id")
    model_id = model.get("id", "")
    print(col("b", name, stream=out) + "  " + col("d", model_id, stream=out), file=out)
    print(lines[1], file=out)
    index = 2
    if model.get("id_beleg"):
        print(col("d", lines[2], stream=out), file=out)
        index = 3
    for line in lines[index:]:
        print(line, file=out)


def cmd_models(model_id=None):
    vibe_paths.current()
    info = models_info()
    mp = {m["id"]: m for m in info.get("models", [])}
    if model_id:
        if model_id in mp:
            print_model_detail(mp[model_id])
            return
        print("Unbekanntes Modell:", model_id, "(kein Katalogeintrag, keine Einschätzung)")
        return
    if not info.get("models"):
        print(
            "Kein Modellkatalog gefunden: "
            + vibe_paths.current().models_file
            + " (install-vibe.sh ausführen)."
        )
        current = models_list()
        if current:
            print("Verfügbar laut aktivem Harness (ohne Katalog): " + ", ".join(current))
        return
    current = models_list()
    findings = list(info.get("findings") or [])
    if current:
        findings += vibe_models.compare(info, current)
    ids = [i for i in current if i in mp or i.startswith("opencode/")] or list(mp)
    for mid in mp:
        if mid not in ids:
            ids.append(mid)
    print(col("b", f"{'Modell':34}{'Preis':46}{'Tempo':13}{'Daten':12}{'Coder':14}Reviewer"))
    for mid in ids:
        m = mp.get(mid)
        if not m:
            print(
                f"{mid[:33]:34}{'unbekannt (kein Katalogeintrag)':46}{'unbekannt':13}{'unbekannt':12}{'unbekannt':14}unbekannt"
            )
            continue
        mark = (
            " (nicht mehr gelistet)"
            if current and mid not in current and m.get("id_status") != "entfernt"
            else ""
        )
        price = vibe_models.price_text(m.get("preis") or {})[:40]
        print(
            f"{(mid + mark)[:33]:34}{price:46}{vibe_models.model_value(m, 'einschaetzungen', 'tempo')[:12]:13}"
            f"{vibe_models.model_value(m, 'fakten', 'daten')[:11]:12}{vibe_models.model_value(m, 'einschaetzungen', 'coder')[:13]:14}"
            f"{vibe_models.model_value(m, 'einschaetzungen', 'reviewer')}"
        )
    print(
        col(
            "d",
            f"\nStand {info.get('stand') or '?'}. Katalog {info.get('version') or '?'}. {info.get('hinweis', '')}",
        )
    )
    sources = vibe_models.model_sources(info)
    if sources:
        print(
            col(
                "d",
                "Quellen: "
                + "; ".join(f"{name} ({datum or 'ohne Datum'})" for name, datum in sources),
            )
        )
    for finding in findings:
        print(col("y", "Hinweis: " + finding["text"]))
    print(col("d", "Details: vibe models <modell-id>"))


def cmd_model(agent, model, scope="global", out=None):
    out = out or sys.stdout
    try:
        snapshot = agent_snapshot(scope, agent)
        t = snapshot.text
        ml = models_list()
        if ml and model not in ml:
            sys.exit(
                f"Modell '{model}' ist beim aktiven Harness nicht verfügbar (Anbieter verbinden)."
            )
        m = re.search(r"^model:[ \t]*(\S+)", t, flags=re.M)
        t2 = t.replace(m.group(1), model) if m else t.replace("\n---", f"\nmodel: {model}\n---", 1)
        agent_write(scope, agent, t2, expected=snapshot.digest)
        print("Modell von", agent, "->", model, file=out)
    except ValueError as e:
        sys.exit(str(e))


def cmd_profile(action="list", name=None):
    d = profiles_load()
    try:
        if action == "use" and name:
            done, skipped = profile_apply(name)
            print(col("g", f"Profil '{name}' angewendet:"))
            for x in done:
                print("  ", x)
            for x in skipped:
                print(col("y", "   übersprungen: " + x))
            return
    except ValueError as e:
        sys.exit(str(e))
    print(col("b", "Profile") + f" (aktiv: {d['aktiv']})")
    for pn, pv in d["profile"].items():
        print(
            f"  {'*' if pn == d['aktiv'] else ' '} {pn:10} "
            + ", ".join(f"{r}={m or '—'}" for r, m in pv.items())
        )
    print("Rollen:", ", ".join(f"{a}={r}" for a, r in d["rollen"].items()))
    print("Anwenden: vibe profile use <name>")


def cmd_costs(name=None):
    """Kosten je Projekt oder je Arbeitspaket eines Projekts anzeigen."""
    if name:
        data = costs_project(name)
        print(
            col(
                "b",
                f"Kosten je Arbeitspaket — {name} ({data['currency']}, Preise je 1 Mio. Tokens)",
            )
        )
        if not data["available"]:
            print(col("y", data["message"]))
        print(
            f"{'Paket':14}{'Sitzungen':>10}{'Eingabe':>12}{'davon cached':>14}"
            f"{'Ausgabe':>12}{'Kosten':>14}"
        )
        for package in data["packages"]:
            tokens = package["tokens"]
            print(
                f"{(package['id'] or '—'):14}{package['sessions']:>10}"
                f"{_num(tokens['input']):>12}{_num(tokens['cached']):>14}"
                f"{_num(tokens['output']):>12}{_euro(package['cost']):>14}"
            )
        tokens = data["total"]["tokens"]
        print(
            f"{'Summe':14}{data['total']['sessions']:>10}"
            f"{_num(tokens['input']):>12}{_num(tokens['cached']):>14}"
            f"{_num(tokens['output']):>12}{_euro(data['total']['cost']):>14}"
        )
        unknown = [m["model"] for m in data["models"] if m["price_source"] == "unbekannt"]
        if unknown:
            print(
                col(
                    "y",
                    "Preis unbekannt (0 € angesetzt): "
                    + ", ".join(unknown)
                    + " — im Dashboard unter „Kosten“ eintragen.",
                )
            )
        return
    data = costs_overview()
    print(col("b", f"Kosten je Projekt ({data['currency']}, Preise je 1 Mio. Tokens)"))
    if not data["available"]:
        print(col("y", data["message"]))
    print(
        f"{'Projekt':22}{'Pakete':>8}{'Sitzungen':>10}{'Eingabe':>12}"
        f"{'davon cached':>14}{'Ausgabe':>12}{'Kosten':>14}"
    )
    for row in data["projects"]:
        tokens = row["tokens"]
        print(
            f"{row['name'][:21]:22}{row['packages']:>8}{row['sessions']:>10}"
            f"{_num(tokens['input']):>12}{_num(tokens['cached']):>14}"
            f"{_num(tokens['output']):>12}{_euro(row['cost']):>14}"
        )
    tokens = data["total"]["tokens"]
    print(
        f"{'Gesamt':22}{'':>8}{data['total']['sessions']:>10}"
        f"{_num(tokens['input']):>12}{_num(tokens['cached']):>14}"
        f"{_num(tokens['output']):>12}{_euro(data['total']['cost']):>14}"
    )


def cmd_emu(action):
    if action not in ("start", "stop"):
        sys.exit("Unbekannte Emulator-Aktion '" + str(action) + "' (start|stop)")
    p = next((project_map()[n] for n in projects() if ptype(n) == "android"), None)
    if not p:
        sys.exit("Kein Android-Projekt vorhanden")
    script = os.path.join(p, "scripts", "emulator-" + action + ".sh")
    rc, out = run(
        [
            "bash",
            "-lc",
            'if [ -f ~/.bashrc ]; then source ~/.bashrc; fi; exec bash "$1"',
            "vibe-emu",
            script,
        ],
        timeout=300,
    )
    if out:
        print(out)


def _path_identity(value):
    text = str(value or "").strip()
    if not text:
        return ""
    return os.path.realpath(os.path.abspath(text))


def _instance_matches(entry, runtime, profile, kind):
    if not isinstance(entry, dict):
        return False
    if str(entry.get("kind") or "") != kind:
        return False
    if str(entry.get("profile") or "prod") != str(profile):
        return False
    raw_runtime = str(entry.get("runtime") or "").strip()
    if raw_runtime and _path_identity(raw_runtime) != _path_identity(runtime):
        return False
    return True


def _entry_tmux_tmpdir(entry, runtime=None):
    raw = str(entry.get("tmux_tmpdir") or "").strip()
    if raw:
        return os.path.abspath(raw)
    return effective_tmux_tmpdir(runtime)


def _entry_tmux_server(entry):
    value = str(entry.get("tmux_server") or "").strip()
    return value or "default"


def _entry_probe_state(entry):
    session = str(entry.get("session") or "").strip()
    if not session:
        return None
    namespace = _entry_tmux_tmpdir(entry)
    server = _entry_tmux_server(entry)
    state = tmux_session_state(session, tmux_tmpdir=namespace, tmux_server=server, exact=True)
    if (
        state is None
        and namespace
        and os.path.isdir(namespace)
        and not tmux_namespace_initialized(namespace)
        and not pid_alive(entry.get("pid"))
    ):
        # Ein vorhandener, aber nie initialisierter Namensraum mit toter PID
        # ist ein veralteter Registereintrag, kein unerreichbarer Socket.
        return False
    return state


def _registry_entries(registry):
    try:
        return registry.all()
    except InstanceRegistryError as error:
        sys.exit(str(error))


def _registry_stale_ids(registry, runtime, profile, kind, duplicate_message):
    entries = _registry_entries(registry)
    stale_ids = []
    for entry in entries:
        if not _instance_matches(entry, runtime, profile, kind):
            continue
        entry_id = str(entry.get("id") or "").strip()
        session = str(entry.get("session") or "").strip()
        state = _entry_probe_state(entry)
        if state is True:
            if kind == "ui":
                detail = "Port " + str(entry.get("ui_port"))
                url = (
                    "http://"
                    + str(entry.get("ui_bind") or "127.0.0.1")
                    + ":"
                    + str(entry.get("ui_port"))
                    + "/"
                )
            else:
                detail = "Port " + str(entry.get("opencode_port"))
                url = "http://127.0.0.1:" + str(entry.get("opencode_port"))
            sys.exit(
                duplicate_message.format(
                    id=entry_id or "?",
                    session=session or "?",
                    detail=detail,
                    url=url,
                )
            )
        if state is None or (state is False and pid_alive(entry.get("pid"))):
            sys.exit(
                f"Instanz {entry_id or '?'} ({kind}) im Namensraum "
                f"{_entry_tmux_tmpdir(entry)} ist nicht prüfbar; Sitzung "
                f"{session or '(ohne Angabe)'} nicht erreichbar. Nichts gestartet."
            )
        if entry_id:
            stale_ids.append(entry_id)
    return stale_ids


def _register_instance(registry, stale_ids, entry):
    stale = {str(item) for item in stale_ids if item}
    entry_id = str(entry.get("id") or "")

    def mutate(instances):
        kept = [
            item
            for item in instances
            if str(item.get("id")) not in stale
            and (not entry_id or str(item.get("id")) != entry_id)
        ]
        kept.append(dict(entry))
        return kept

    try:
        registry.update(mutate)
    except (InstanceRegistryError, OSError, ValueError) as error:
        sys.exit("Instanz nicht registriert: " + str(error))


def _tmux_command(session, arguments, own_socket=False, tmux_server=None):
    if not own_socket and tmux_server and str(tmux_server) not in ("default", ""):
        return tmux_argv(session, "-L", str(tmux_server), *arguments)
    return tmux_argv(session, *arguments, own_socket=own_socket)


def _kill_managed_session(session, namespace, server="default", own_socket=False):
    target = session if own_socket else "=" + session
    rc, output = run(
        _tmux_command(
            session,
            ("kill-session", "-t", target),
            own_socket=own_socket,
            tmux_server=server,
        ),
        env=tmux_env(tmux_tmpdir=namespace),
    )
    if rc == 0:
        return True, ""
    return False, output or ("kill-session Exit " + str(rc))


def _stop_instances(kind, out=None):
    """Beendet alle verwalteten UI-/Server-Instanzen dieser Runtime/Profil.

    Grundlage sind die Registereintraege samt aufgezeichnetem Namensraum sowie
    die alte kanonische Sitzung im effektiven Namensraum. Nicht erreichbare
    oder nach dem Stopp weiterlebende Sitzungen werden ehrlich als Fehler
    gemeldet; ihre Registereintraege bleiben erhalten.
    """
    out = out or sys.stdout
    paths = vibe_paths.current()
    session_name = ui_session() if kind == "ui" else server_session()
    registry = instance_registry(paths.runtime)
    entries = _registry_entries(registry)
    matching = [
        entry for entry in entries if _instance_matches(entry, paths.runtime, paths.profile, kind)
    ]
    effective_ns = effective_tmux_tmpdir(paths.runtime)

    def key(namespace, server, session):
        return (_path_identity(namespace), str(server or "default"), str(session or ""))

    covered = {
        key(
            _entry_tmux_tmpdir(entry, paths.runtime),
            _entry_tmux_server(entry),
            entry.get("session"),
        )
        for entry in matching
    }
    legacy_key = key(effective_ns, "default", session_name)
    legacy_state = False
    if legacy_key not in covered:
        legacy_state = tmux_session_state(session_name, tmux_tmpdir=effective_ns, exact=True)
        if legacy_state is True and not session_owned_identity(
            session_name,
            kind,
            runtime=paths.runtime,
            profile=paths.profile,
            tmux_tmpdir=effective_ns,
        ):
            sys.exit(f"tmux-Sitzung {session_name} gehört nicht zu vibe; nichts beendet.")
        if legacy_state is None:
            # Ein frischer/fehlender Namensraum ohne Registereintrag ist kein
            # Fehler; nicht pruefbare Registereintraege melden sich unten.
            legacy_state = False

    processed = set()
    remove_ids = []
    failures = []
    killed = 0

    for entry in matching:
        entry_id = str(entry.get("id") or "?").strip() or "?"
        session = str(entry.get("session") or "").strip()
        namespace = _entry_tmux_tmpdir(entry, paths.runtime)
        server = _entry_tmux_server(entry)
        entry_key = key(namespace, server, session)
        if entry_key in processed:
            continue
        processed.add(entry_key)
        if not session:
            failures.append(
                f"Instanz {entry_id} ({kind}): Sitzung nicht prüfbar (keine Sitzungsangabe)"
            )
            continue
        state = _entry_probe_state(entry)
        if state is None:
            failures.append(
                f"Instanz {entry_id} ({kind}): Namensraum {namespace} ist nicht erreichbar; "
                f"Sitzung {session} nicht prüfbar"
            )
            continue
        if state is False:
            if pid_alive(entry.get("pid")):
                failures.append(
                    f"Instanz {entry_id} ({kind}): Sitzung {session} fehlt, Prozess "
                    f"{entry.get('pid')} lebt noch; nicht prüfbar"
                )
                continue
            if entry_id != "?":
                remove_ids.append(entry_id)
            continue
        if not session_owned_identity(
            session,
            kind,
            runtime=paths.runtime,
            profile=paths.profile,
            tmux_tmpdir=namespace,
            tmux_server=server,
        ):
            failures.append(
                f"tmux-Sitzung {session} gehört nicht zu vibe; nichts beendet ({entry_id})."
            )
            continue
        ok, message = _kill_managed_session(session, namespace, server=server)
        if not ok:
            failures.append(f"Instanz {entry_id} ({kind}): {message}")
            continue
        after = tmux_wait_session_state(
            session, tmux_tmpdir=namespace, tmux_server=server, exact=True
        )
        if after is True:
            failures.append(
                f"Instanz {entry_id} ({kind}): Sitzung {session} ist nach dem Beenden "
                "noch vorhanden (nicht beendet)"
            )
            continue
        if after is None:
            failures.append(
                f"Instanz {entry_id} ({kind}): Sitzung {session} nach dem Beenden nicht prüfbar"
            )
            continue
        killed += 1
        if entry_id != "?":
            remove_ids.append(entry_id)

    if legacy_state is True and legacy_key not in processed:
        processed.add(legacy_key)
        ok, message = _kill_managed_session(session_name, effective_ns)
        if not ok:
            failures.append("Legacy-Sitzung " + session_name + ": " + message)
        else:
            after = tmux_wait_session_state(session_name, tmux_tmpdir=effective_ns, exact=True)
            if after is True:
                failures.append(
                    f"Sitzung {session_name} ist nach dem Beenden noch vorhanden (nicht beendet)"
                )
            elif after is None:
                failures.append(f"Sitzung {session_name} nach dem Beenden nicht prüfbar")
            else:
                killed += 1

    if remove_ids:
        try:
            registry.remove_ids(remove_ids)
        except (InstanceRegistryError, OSError, ValueError) as error:
            failures.append("Instanzregister nicht aktualisierbar: " + str(error))

    if failures:
        for failure in failures:
            print(failure, file=out)
        sys.exit(1)
    if killed:
        print(
            "Dashboard beendet." if kind == "ui" else "opencode-Server beendet.",
            file=out,
        )
    else:
        print(
            "Dashboard läuft nicht."
            if kind == "ui"
            else "opencode-Server läuft nicht (keine vibe-Sitzung).",
            file=out,
        )


def cmd_server(action="status", out=None):
    paths = vibe_paths.current()
    out = out or sys.stdout
    session = server_session()
    if action == "start":
        namespace = effective_tmux_tmpdir(paths.runtime, create=True)
        registry = instance_registry(paths.runtime)
        stale_ids = _registry_stale_ids(
            registry,
            paths.runtime,
            paths.profile,
            "server",
            "opencode-Server läuft bereits (Instanz {id}, {detail}, Sitzung {session}); nichts gestartet.",
        )
        if server_health():
            print("opencode-Server läuft:", paths.opencode_url, file=out)
            return
        if port_in_use("127.0.0.1", paths.opencode_port):
            sys.exit(
                f"Port {paths.opencode_port} ist belegt, aber kein gesunder "
                "opencode-Server erkannt; nichts gestartet."
            )
        if tmux_session_exists(session):
            if not session_owned(session, "server"):
                sys.exit(f"tmux-Sitzung {session} gehört nicht zu vibe; nichts gestartet.")
            print("opencode-Server startet bereits (tmux attach -t " + session + ").", file=out)
            return
        # Keine Versionsprüfung: der installierte opencode wird verwendet.
        command = vibe_opencode.server_command(paths.opencode_port)
        # F19: Der Server erhält ein eigenes Kennwort für angemeldete
        # Zusatzanweisungen. Das Kennwort selbst steht nie in der Befehlszeile;
        # der Kindprozess liest es beim Start aus der Laufzeitdatei.
        password_file = ensure_opencode_password()
        # Port ist validiert (1..65535) und damit kein Shell-Freitext; der
        # Adapter liefert eine Argumentliste, die shlex.join sicher quotet.
        rc, output = run(
            [
                "tmux",
                "new-session",
                "-d",
                "-s",
                session,
                "-e",
                MANAGED_VAR + "=server",
                "-e",
                RUNTIME_VAR + "=" + paths.runtime,
                "-e",
                PROFILE_VAR + "=" + paths.profile,
                "-e",
                "OPENCODE_SERVER_PASSWORD_FILE=" + password_file,
                "bash",
                "-lc",
                'if [ -f ~/.bashrc ]; then source ~/.bashrc; fi; unset OPENCODE_PASSWORD; export OPENCODE_SERVER_PASSWORD="$(cat "$OPENCODE_SERVER_PASSWORD_FILE")"; exec '
                + shlex.join(command),
            ],
            env=tmux_env(tmux_tmpdir=namespace),
        )
        if rc != 0:
            sys.exit("opencode-Server nicht gestartet: " + output)
        instance_id = new_instance_id()
        _register_instance(
            registry,
            stale_ids,
            {
                "id": instance_id,
                "kind": "server",
                "profile": paths.profile,
                "session": session,
                "tmux_server": "default",
                "tmux_tmpdir": namespace,
                "socket": instance_socket(namespace, "default"),
                "pid": None,
                "opencode_port": paths.opencode_port,
                "started": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
                "runtime": paths.runtime,
                "install": paths.install,
                "workspace": paths.workspace,
            },
        )
        time.sleep(4)
        print(
            (
                "Gestartet:"
                if server_health()
                else "Start angestoßen, Server antwortet noch nicht (tmux attach -t "
                + session
                + "):"
            ),
            paths.opencode_url,
            file=out,
        )
    elif action == "stop":
        _stop_instances("server", out=out)
    else:
        h = server_health()
        print(
            "opencode-Server:",
            col("g", "läuft " + vibe_paths.current().opencode_url + " " + h, stream=out)
            if h
            else "aus",
            file=out,
        )


def print_gates_status(project_name=None, out=None):
    """Gibt die wirksamen Schranken samt Herkunft aus."""
    out = out or sys.stdout
    project_dir = None
    if project_name is not None:
        project_dir = ppath(project_name)
    else:
        project_name, project_dir = project_for_cwd()
    view = vibe_gates.gates_view(vibe_paths.current().state, project_dir, project_name)
    print(
        col("b", "Wirksame Schranken des Läufers" + view["where"] + ":", stream=out),
        file=out,
    )
    for key, entry in view["gates"].items():
        print(f"  {key:<14}{str(entry['value']):<6}{entry['origin']}", file=out)
    for message in view["problems"]:
        print(col("y", "Hinweis: " + message, stream=out), file=out)


def cmd_gates(rest=None):
    """Zeigt oder setzt die Läufer-Schranken (AP10).

    Ohne Argumente bzw. mit ``status`` werden die wirksamen Werte samt
    Herkunft gezeigt (Projekt aus dem aktuellen Ordner, falls registriert,
    oder mit ``--project <name>``, an beliebiger Position). ``<schranke>
    <wert>`` setzt global; ``--project <name> <schranke> <wert>`` schreibt den Projektwert, ein
    leerer Wert entfernt ihn. Unbekannte Schranken und ungültige Werte
    werden ohne Schreibvorgang mit Fehler abgewiesen.
    """
    args = list(rest or [])
    project_name = None
    # --project <name> wird in jeder Position erkannt, auch nach "status",
    # damit "vibe gates status --project proj" nicht still das falsche
    # Projekt zeigt.
    while "--project" in args:
        index = args.index("--project")
        if len(args) <= index + 1:
            sys.exit(GATES_USAGE)
        project_name = args[index + 1]
        args = args[:index] + args[index + 2 :]
    if not args or args[0] == "status":
        print_gates_status(project_name)
        return
    if len(args) != 2:
        sys.exit(GATES_USAGE)
    key, value = args
    if project_name is not None and value == "":
        # Leerer Wert entfernt den Projektwert (set_env_values löscht die
        # Zeile); der Schlüssel wird trotzdem gegen die bekannten Schranken
        # geprüft, damit Tippfehler nicht still durchlaufen.
        gate_env = vibe_gates.PROJECT_ENV_KEYS.get(key)
        if gate_env is None:
            sys.exit("Unbekannte Schranke: " + key)
        try:
            set_env_values(project_name, {gate_env: None}, quote=False)
        except (OSError, ValueError) as error:
            sys.exit("Projektschranke nicht entfernt: " + str(error))
        print(f"Projektschranke entfernt ({project_name}): {gate_env}")
        print_gates_status(project_name)
        return
    try:
        parsed = vibe_gates.validate(key, value)
    except ValueError as error:
        sys.exit(str(error))
    if project_name is None:
        try:
            vibe_gates.save(vibe_paths.current().state, key, parsed)
        except OSError as error:
            sys.exit("Schranke nicht gespeichert: " + str(error))
        print(f"Gespeichert (global): {key}={parsed}")
    else:
        gate_env = vibe_gates.PROJECT_ENV_KEYS[key]
        try:
            set_env_values(project_name, {gate_env: str(parsed)}, quote=False)
        except (OSError, ValueError) as error:
            sys.exit("Projektschranke nicht gespeichert: " + str(error))
        print(f"Gespeichert (Projekt {project_name}): {gate_env}={parsed}")
    print_gates_status(project_name)


def cmd_harness(action="status", name=None, out=None):
    """Zeigt, wechselt und erklärt den Harness; die Auswahl liegt im Zustandsordner."""
    out = out or sys.stdout
    try:
        if action in ("status", "list"):
            data = vibe_harness.status(vibe_paths.current().state)
            print("Harness:", data["selected"], file=out)
            for item in data["harnesses"]:
                marker = "*" if item["selected"] else " "
                version = " " + item["version"] if item["version"] else ""
                print(
                    f" {marker} {item['harness']:<9}{item['status']:<9}{version}  {item['message']}",
                    file=out,
                )
                if item["install_command"]:
                    print("     Einrichten: " + shlex.join(item["install_command"]), file=out)
                if not item["installed"]:
                    print("     Hinweis: " + item["hint"], file=out)
            return
        if action == "use":
            if not name:
                sys.exit("Aufruf: vibe harness use <opencode|pi>")
            path = vibe_harness.write_selection(vibe_paths.current().state, name)
            print("Harness gespeichert:", name, "(" + path + ")", file=out)
            return
        if action == "setup":
            chosen = name or vibe_harness.read_selection(vibe_paths.current().state)
            plan = vibe_harness.setup_plan(chosen)
            print("Harness:", plan["harness"], file=out)
            print("Installiert:", "ja" if plan["installed"] else "nein", file=out)
            print("Hinweis:", plan["hint"], file=out)
            print("Offiziell:", plan["official"], file=out)
            if plan["install_command"]:
                print("Einrichten:", " ".join(plan["install_command"]), file=out)
            return
        sys.exit("Aufruf: vibe harness [status|list|use <name>|setup [name]]")
    except vibe_harness.HarnessError as error:
        sys.exit(str(error))


def cmd_keys(args):
    """AP23: Secrets im lokalen Vault speichern, auswählen und auflisten."""
    usage = (
        "Aufruf: vibe keys add <name> [--provider P] [--secret S] | "
        "vibe keys select <name> | vibe keys list | vibe keys remove <name>"
    )
    if not args:
        sys.exit(usage)
    action, rest = args[0], args[1:]
    try:
        if action == "add":
            if not rest:
                sys.exit(usage)
            name = rest[0]
            provider, secret, index = "generic", None, 1
            while index < len(rest):
                if rest[index] == "--provider" and index + 1 < len(rest):
                    provider, index = rest[index + 1], index + 2
                elif rest[index] == "--secret" and index + 1 < len(rest):
                    secret, index = rest[index + 1], index + 2
                else:
                    sys.exit(usage)
            if secret is None:
                secret = getpass.getpass("Secret: ")
            entry = vibe_keys.add_entry(vibe_paths.current().state, name, provider, secret)
            print(f"Gespeichert: {entry['name']} ({entry['provider']}, {entry['id'][:8]})")
        elif action == "select":
            if not rest:
                sys.exit(usage)
            entry = vibe_keys.select_entry(vibe_paths.current().state, rest[0])
            print(f"Ausgewählt: {entry['name']} ({entry['provider']})")
        elif action == "list":
            entries = vibe_keys.list_entries(vibe_paths.current().state)
            print(
                "Keine Einträge vorhanden"
                if not entries
                else "Name                 Provider          Maske"
            )
            for entry in entries:
                print(f"{entry['name']:<20} {entry['provider']:<16} {entry['masked']}")
        elif action == "remove":
            if not rest:
                sys.exit(usage)
            ok, message = vibe_keys.remove_entry(vibe_paths.current().state, rest[0])
            print(message)
            if not ok:
                sys.exit(2)
        else:
            sys.exit(usage)
    except (ValueError, OSError) as error:
        sys.exit("Keys: " + str(error))


def _ui_password(sub, use_stdin=False):
    """Setzt, entfernt oder zeigt das Dashboard-Anmeldekennwort (AP18).

    Das Kennwort läuft nie über Kommandozeilenargumente (Prozessliste und
    Shell-History): interaktiv liest getpass ohne Echo und verlangt eine
    Wiederholung, für Skripte liest ``--stdin`` genau eine Zeile. Die
    Fachlogik (Mindestlänge 8, atomares Schreiben, nur der Hash landet in
    ui.json) bleibt in vibe_ui_config — CLI und Web nutzen dieselbe
    Prüfung. Ein laufendes Dashboard liest ui.json vor jeder Kennwort-
    Anmeldung neu, daher ist kein Neustart nötig.
    """
    if sub == "status":
        try:
            data = vibe_ui_config.load(vibe_paths.current().state)
        except (vibe_ui_config.ConfigError, vibe_paths.ConfigError) as error:
            sys.exit("Dashboard-Konfiguration: " + str(error))
        if data.get("password_hash"):
            print("Dashboard-Kennwort: gesetzt")
        else:
            print("Dashboard-Kennwort: nicht gesetzt (Anmeldung nur mit Instanz-Token)")
        return
    if sub == "clear":
        try:
            removed = vibe_ui_config.clear_password(vibe_paths.current().state)
        except (vibe_ui_config.ConfigError, vibe_paths.ConfigError) as error:
            sys.exit("Dashboard-Kennwort nicht entfernt: " + str(error))
        print(
            "Dashboard-Kennwort entfernt."
            if removed is not None
            else "Kein Dashboard-Kennwort gesetzt; nichts geändert."
        )
        return
    # sub == "set": Kennwort beschaffen, nie als Argument annehmen.
    if use_stdin:
        password = sys.stdin.readline().rstrip("\r\n")
        if not password:
            sys.exit("Kein Kennwort von der Standardeingabe gelesen; nichts geändert.")
    else:
        if not sys.stdin.isatty():
            sys.exit(
                "Kennwort-Eingabe erfordert ein Terminal; "
                "für Skripte: vibe ui password set --stdin."
            )
        import getpass

        password = getpass.getpass("Dashboard-Kennwort (Eingabe bleibt unsichtbar): ")
        if password != getpass.getpass("Dashboard-Kennwort (Wiederholung): "):
            sys.exit("Die Eingaben stimmen nicht überein; nichts geändert.")
    try:
        vibe_ui_config.set_password(vibe_paths.current().state, password)
    except (vibe_ui_config.ConfigError, vibe_paths.ConfigError) as error:
        sys.exit("Dashboard-Kennwort nicht gesetzt: " + str(error))
    print(
        "Dashboard-Kennwort gesetzt; Anmeldung im Dashboard mit diesem "
        "Kennwort (Eintrag „Zugriffssicherheit“ zeigt den Zustand)."
    )


def _ui_arguments(arguments):
    """Zerlegt ``vibe ui``-Argumente in Aktion und Port-/Bind-Übergaben.

    ``start``/``stop``/``status``/``password`` werden nur an Position 0 als
    Aktion gelesen, damit sie nicht mit Werten verwechselt werden;
    ``--port``/``--bind`` sind anywhere erlaubt. Rückgabe (aktion,
    overrides-dict); bei ``password`` liegt die Unteraktion in
    ``password_sub`` und die ``--stdin``-Marke in ``password_stdin``.
    """
    args = list(arguments or [])
    action = None
    if args and args[0] in ("start", "stop", "status", "password"):
        action = args.pop(0)
    if action == "password":
        sub = None
        use_stdin = False
        while args:
            value = args.pop(0)
            if value in ("set", "clear", "status") and sub is None:
                sub = value
            elif value == "--stdin":
                use_stdin = True
            else:
                sys.exit(UI_PASSWORD_USAGE)
        if use_stdin and sub != "set":
            # Review AP18 Runde 1 (Minor): --stdin gehört ausdrücklich zu
            # set; sonst würde ein Skript eine Statusausgabe erhalten und
            # sein Kennwort nie lesen.
            sys.exit(UI_PASSWORD_USAGE)
        return "password", {"password_sub": sub or "status", "password_stdin": use_stdin}
    overrides = {}
    while args:
        flag = args[0]
        if flag == "--port" and len(args) >= 2:
            overrides["ui_port"] = args[1]
        elif flag == "--bind" and len(args) >= 2:
            overrides["ui_bind"] = args[1]
        else:
            sys.exit("Aufruf: vibe ui [start|stop|status] [--port <n>] [--bind <ip>]")
        args = args[2:]
    return action or "start", overrides


def _ui_status(paths):
    """Zeigt aktive Dashboard-Instanzen dieser Laufzeit ohne Nebenwirkungen."""
    registry = instance_registry(paths.runtime)
    entries = [
        entry
        for entry in _registry_entries(registry)
        if _instance_matches(entry, paths.runtime, paths.profile, "ui")
    ]
    shown = 0
    for entry in entries:
        entry_id = str(entry.get("id") or "?").strip() or "?"
        bind = str(entry.get("ui_bind") or paths.ui_bind)
        port = entry.get("ui_port")
        if port in (None, ""):
            port = paths.ui_port
        health = dashboard_health(bind, port, instance=entry_id)
        state = _entry_probe_state(entry)
        if health is None and state is not True:
            continue
        label = "läuft" if health is not None else "antwortet nicht"
        print(f"Dashboard läuft: http://{bind}:{port}/ (Instanz {entry_id}, {label})")
        shown += 1
    if not shown:
        owner = active_web_owner(paths)
        if owner:
            owner_id = str(owner.get("instance") or "?").strip() or "?"
            bind = str(owner.get("bind") or paths.ui_bind)
            port = owner.get("port", paths.ui_port)
            health = dashboard_health(bind, port, instance=owner_id)
            label = "läuft" if health is not None else "antwortet nicht"
            print(f"Dashboard läuft: http://{bind}:{port}/ (Instanz {owner_id}, {label})")
            shown += 1
    if not shown:
        print("Dashboard läuft nicht.")


def cmd_ui(arguments=None):
    """Startet, beendet oder zeigt den Status des Dashboards (AP13:
    Port/Bind je Aufruf) oder verwaltet das Anmeldekennwort
    (AP18: ``vibe ui password …``).

    Priorität: Defaults < ui.json (Zustandsordner) < Umgebung < CLI-Übergabe
    — „CLI überschreibt immer Konfiguration". CLI-Werte werden vorab
    validiert: Eine ungültige Übergabe beendet den Aufruf, bevor etwas
    gestartet oder geändert wird.
    """
    vibe_paths.current()
    session = ui_session()
    # Rückwärtskompatibel: Ältere Aufrufer (Tests, Menü) übergeben die Aktion
    # als einzelnen String statt als Argumentliste.
    if isinstance(arguments, str):
        arguments = [arguments]
    action, overrides = _ui_arguments(arguments)
    if action == "password":
        _ui_password(overrides["password_sub"], overrides["password_stdin"])
        return
    try:
        for key in ("ui_port", "ui_bind"):
            if key in overrides:
                validator = (
                    vibe_paths.validate_port if key == "ui_port" else vibe_paths.validate_bind
                )
                overrides[key] = validator(overrides[key])
    except vibe_paths.ConfigError as error:
        sys.exit(str(error))
    if action == "stop":
        _stop_instances("ui")
        return
    extra_config = {}
    try:
        extra_config = vibe_ui_config.config_extra(vibe_paths.current().state)
    except (vibe_ui_config.ConfigError, vibe_paths.ConfigError) as error:
        sys.exit("Dashboard-Konfiguration: " + str(error))
    try:
        paths = (
            vibe_paths.current()
            if not (overrides or extra_config)
            else vibe_paths.resolve(overrides=overrides or None, extra_config=extra_config or None)
        )
    except vibe_paths.ConfigError as error:
        sys.exit("Pfadkonfiguration: " + str(error))
    if action == "status":
        _ui_status(paths)
        return
    try:
        vibe_paths.ensure(vibe_paths.current(), "runtime")
    except vibe_paths.ConfigError as error:
        sys.exit("Pfadkonfiguration: " + str(error))
    namespace = effective_tmux_tmpdir(paths.runtime, create=True)
    registry = instance_registry(paths.runtime)
    lock_path = os.path.join(paths.runtime, "ui-start.lock")
    with vibe_runs._registry_lock(  # pylint: disable=protected-access
        paths.runtime, lock_path
    ):
        stale_ids = _registry_stale_ids(
            registry,
            paths.runtime,
            paths.profile,
            "ui",
            "Dashboard läuft bereits (Instanz {id}, {detail}, {url}, Sitzung {session}); "
            "nichts gestartet. Beenden: vibe ui stop",
        )
        owner = active_web_owner(paths)
        if owner:
            owner_id = str(owner.get("instance") or "?").strip() or "?"
            owner_bind = str(owner.get("bind") or paths.ui_bind)
            owner_port = owner.get("port", paths.ui_port)
            sys.exit(
                f"Dashboard läuft bereits (Instanz {owner_id}, "
                f"http://{owner_bind}:{owner_port}/); keine zweite Instanz für "
                "dieselbe Laufzeit gestartet. Beenden: vibe ui stop"
            )
        health = dashboard_health(paths.ui_bind, paths.ui_port)
        if health:
            existing_id = str(health.get("instance") or "?").strip() or "?"
            print(
                "Dashboard läuft bereits:",
                f"http://{paths.ui_bind}:{paths.ui_port}/",
                f"(Instanz {existing_id}); Beenden: vibe ui stop",
            )
            return
        if port_in_use(paths.ui_bind, paths.ui_port):
            sys.exit(
                f"Port {paths.ui_port} ist belegt, aber kein eigenes Dashboard erkannt; nichts gestartet."
            )
        if tmux_session_exists(session):
            if not session_owned(session, "ui"):
                sys.exit(f"tmux-Sitzung {session} gehört nicht zu vibe; nichts gestartet.")
            print(
                "Dashboard-Sitzung läuft bereits, antwortet aber noch nicht:",
                f"http://{paths.ui_bind}:{paths.ui_port}/",
            )
            return
        # Aufgelöste Pfade und Ports ausdrücklich übergeben, damit der
        # Kindprozess dieselbe Konfiguration verwendet; shlex.quote schützt
        # Pfade mit Leerzeichen und Sonderzeichen.
        instance_id = new_instance_id()
        chat_timeout = os.environ.get("VIBE_CHAT_TIMEOUT", "")
        inner = (
            "if [ -f ~/.bashrc ]; then source ~/.bashrc; fi; "
            + child_exports(paths)
            + "export VIBE_CHAT_TIMEOUT="
            + shlex.quote(chat_timeout)
            + "; "
            + ' exec python3 "$1"'
        )
        rc, out = run(
            [
                "tmux",
                "new-session",
                "-d",
                "-s",
                session,
                "-e",
                MANAGED_VAR + "=ui",
                "-e",
                RUNTIME_VAR + "=" + paths.runtime,
                "-e",
                PROFILE_VAR + "=" + paths.profile,
                "-e",
                WEB_INSTANCE_VAR + "=" + instance_id,
                "bash",
                "-lc",
                inner,
                "vibe-ui",
                os.path.join(vibe_paths.current().code_bin, "vibe-web.py"),
            ],
            env=tmux_env(tmux_tmpdir=namespace),
        )
        if rc != 0:
            sys.exit("Dashboard nicht gestartet: " + out)
        _register_instance(
            registry,
            stale_ids,
            {
                "id": instance_id,
                "kind": "ui",
                "profile": paths.profile,
                "session": session,
                "tmux_server": "default",
                "tmux_tmpdir": namespace,
                "socket": instance_socket(namespace, "default"),
                "pid": None,
                "ui_port": paths.ui_port,
                "ui_bind": paths.ui_bind,
                "started": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
                "runtime": paths.runtime,
                "install": paths.install,
                "workspace": paths.workspace,
            },
        )
    time.sleep(2)
    tokf = os.path.join(vibe_paths.current().runtime, "web.token")
    tok = open(tokf).read().strip() if os.path.exists(tokf) else "?"
    print(
        col(
            "g",
            f"Dashboard ({vibe_paths.current().profile}): http://{paths.ui_bind}:{paths.ui_port}/#t={tok}",
        )
    )
    if paths.ui_bind == "127.0.0.1":
        print("(nur lokal erreichbar; Beenden: Knopf im Dashboard oder vibe ui stop)")
    else:
        # AP13: Netzexposition nicht verschweigen. Die gedruckte URL trägt
        # die Bind-Adresse (z. B. 0.0.0.0), die auf fremden Rechnern nicht
        # adressierbar ist; andere Rechner erreichen das Dashboard über die
        # IP-Adresse dieses Rechners. Die Gegenmaßnahmen (IP-Allowlist,
        # Kennwort) werden an ihrer Stelle in der Karte „Zugriffssicherheit"
        # des Dashboards gepflegt.
        print(
            "(Achtung: über das Netzwerk erreichbar. Vom anderen Rechner "
            "aus erreichst du das Dashboard über die IP-Adresse dieses "
            "Rechners. Allowlist und Kennwort stellst du im Dashboard in "
            "der Karte „Zugriffssicherheit“ ein; Beenden: vibe ui stop)"
        )


def cmd_paths(*arguments):
    """Zeigt Profil, Pfade und Ports; ändert nichts und startet nichts."""
    options = [str(value) for value in arguments if value]
    as_json = "--json" in options
    requested = [value for value in options if value != "--json"]
    if len(requested) > 1 or any(value not in vibe_paths.PROFILES for value in requested):
        sys.exit("Aufruf: vibe paths [prod|dev] [--json]")
    try:
        paths = vibe_paths.current() if not requested else vibe_paths.resolve(profile=requested[0])
    except vibe_paths.ConfigError as error:
        sys.exit("Pfadkonfiguration: " + str(error))
    if as_json:
        print(json.dumps(paths.as_dict(), indent=2, ensure_ascii=False))
        return

    def presence(target):
        return "vorhanden" if os.path.isdir(target) else "fehlt"

    print(col("b", "Profil, Pfade und Ports"))
    for label, value in (
        ("Profil", paths.profile),
        ("Quellen", paths.source),
        ("Arbeitsbereich", paths.workspace),
        ("Installation", paths.install),
        ("Laufzeit", paths.runtime),
        ("Zustand", paths.state),
        ("Daten", paths.data),
        ("Konfiguration", paths.config_file),
        ("Agenten", paths.agents_dir),
        ("Container", paths.container),
    ):
        suffix = "" if label in ("Profil", "Container") else "  (" + presence(value) + ")"
        print(f"  {label + ':':<16}{value}{suffix}")
    print(f"  {'Dashboard:':<16}http://{paths.ui_bind}:{paths.ui_port}/")
    print(f"  {'opencode:':<16}{paths.opencode_url}/")
    print(
        "(Priorität: Defaults < persönliche Datei < Umgebung < Übergabe; nur diese Anzeige, keine Änderung)"
    )


def _doctor_snake(value):
    """Bildet aus einem Namen einen stabilen snake_case-Schlüssel."""
    key = re.sub(r"[^a-z0-9]+", "_", str(value).lower()).strip("_")
    if not key:
        return "x"
    if not key[0].isalpha():
        key = "x_" + key
    return key


def doctor_entries(lang="en"):
    """Liefert die Doctor-Prüfungen als stabile, gruppierte Einträge.

    Jeder Eintrag trägt einen festen Schlüssel, die Gruppe ``required`` oder
    ``optional``, ein lokalisiertes Label, dynamische ``params``, ``ok``,
    einen Hinweis und eine kopierbare ``remediation``. Die Abhilfe ist bei
    jeder fehlgeschlagenen Prüfung nicht leer. ``lang`` wählt die Sprache:
    ``en`` ist der Standard der CLI, ``de`` die lokalisierte Oberfläche.
    """
    language = "de" if str(lang or "").strip().lower().startswith("de") else "en"

    def t(english, german):
        return english if language == "en" else german

    paths = vibe_paths.current()
    r = []
    taken = set()

    def add(key, group, label, params, ok, hint="", remediation="", warn=False):
        key = _doctor_snake(key)
        base = key
        counter = 2
        while key in taken:
            key = base + "_" + str(counter)
            counter += 1
        taken.add(key)
        entry = {
            "key": key,
            "group": group,
            "label": str(label),
            "params": dict(params or {}),
            "ok": bool(ok),
            "hint": str(hint) if (warn or not ok) else "",
            "remediation": str(remediation) if not ok else "",
        }
        r.append(entry)
        return entry

    def install(packages):
        return vibe_distro.install_command(packages)

    workspace = paths.workspace
    add(
        "workspace_writable",
        "required",
        t(
            f"VIBE folder writable ({workspace})",
            f"VIBE-Ordner beschreibbar ({workspace})",
        ),
        {"path": workspace},
        os.access(workspace, os.W_OK),
        t(
            "Folder is missing or not writable",
            "Ordner fehlt oder ist nicht beschreibbar",
        ),
        "mkdir -p " + shlex.quote(str(workspace)),
    )
    tool_hints = {
        "git": "",
        "tmux": "sudo dnf install -y tmux",
        "python3": "",
        "curl": "",
        "flock": "util-linux",
    }
    tool_packages = {
        "git": ["git"],
        "tmux": ["tmux"],
        "python3": ["python3"],
        "curl": ["curl"],
        "flock": ["util-linux"],
    }
    tool_groups = {
        "git": "required",
        "tmux": "required",
        "python3": "required",
        "curl": "required",
        "flock": "required",
    }
    for tool in ("git", "tmux", "python3", "curl", "flock"):
        tool_path = shutil.which(tool) or ""
        add(
            tool,
            tool_groups[tool],
            tool,
            {"tool": tool, "path": tool_path},
            bool(tool_path),
            tool_hints[tool],
            install(tool_packages[tool]),
        )
    # ``cryptography`` verschlüsselt nur neue GitHub-Token (AES-256-GCM).
    # Der Tresorschlüssel selbst nutzt vibe_keys' eigenes AES-GCM und bleibt
    # ohne das Python-Paket nutzbar. Fehlt es, ist es keine stille Lücke,
    # sondern eine sichtbare Pflichtzeile mit Abhilfe.
    add(
        "cryptography",
        "required",
        t(
            "Python package cryptography (GitHub token encryption)",
            "Python-Paket cryptography (GitHub-Token-Verschlüsselung)",
        ),
        {"package": "cryptography"},
        vibe_github.AESGCM is not None,
        t(
            "New GitHub tokens cannot be encrypted: the Python package "
            "'cryptography' is missing. The vault key continues to work "
            "independently; cryptography is only needed for new GitHub tokens.",
            "Neue GitHub-Token können nicht verschlüsselt werden: das "
            "Python-Paket 'cryptography' fehlt. Der Tresorschlüssel "
            "funktioniert unabhängig davon weiter; cryptography wird nur "
            "für neue GitHub-Token benötigt.",
        ),
        vibe_distro.pip_install_command("cryptography"),
    )
    # Der konfigurierte Dashboard-Port ist nur dann ein Problem, wenn ein
    # fremder Dienst ihn belegt. Läuft bereits dieses Dashboard, bleibt die
    # Zeile grün. Ist der Port frei, antwortet der Check ohne Netzwarten.
    port = getattr(paths, "ui_port", None)
    bind = getattr(paths, "ui_bind", "127.0.0.1")
    port_ok = True
    port_hint = ""
    port_fix = ""
    if port:
        try:
            if port_in_use(bind, port):
                if dashboard_health(bind=bind, port=port) is None:
                    port_ok = False
                    port_hint = t(
                        f"Port {port} is used by another service",
                        f"Port {port} ist von einem fremden Dienst belegt",
                    )
                    port_fix = "vibe ui start --port " + str(port)
        except (OSError, ValueError):
            pass
    add(
        "port",
        "required",
        t(f"Dashboard port {port}", f"Dashboard-Port {port}")
        if port
        else t("Dashboard port", "Dashboard-Port"),
        {"port": port, "bind": bind},
        port_ok,
        port_hint,
        port_fix,
    )
    selection_error = ""
    try:
        selected = vibe_harness.read_selection(paths.state)
    except vibe_harness.HarnessError as error:
        selected = None
        selection_error = str(error)
    add(
        "harness_selection",
        "required",
        t("Harness selection", "Harness-Auswahl"),
        {"harness": selected or ""},
        selected is not None,
        t(
            "Harness selection is invalid",
            "Harness-Auswahl ist ungültig",
        )
        if selection_error
        else "",
        "vibe harness use opencode",
    )
    info = None
    if selected:
        try:
            info = vibe_harness.definition(selected)
        except vibe_harness.HarnessError as error:
            selection_error = str(error)
    if info:
        resolved_binary = vibe_harness.binary_path(selected)
        node_ok = True
        probe = vibe_harness.probe(selected, binary=resolved_binary or None, lang=language)
        # Ein aufgelöstes Binary genügt nicht, wenn die Probe den Harness
        # ausdrücklich als fehlend meldet (etwa weil es nicht startbar ist).
        installed = bool(resolved_binary) and str(probe.get("status") or "") != "missing"
        hint = ""
        if not installed:
            hint = str(probe.get("message") or "") or t(
                f"{info['binary']} not found",
                f"{info['binary']} wurde nicht gefunden",
            )
        if selected == "pi" and shutil.which("node") is None:
            node_ok = False
            hint = t(
                "Install Node.js 22.19 or newer: " + info["official"],
                "Node.js 22.19 oder neuer installieren: " + info["official"],
            )
        package = info.get("npm_package")

        def npm_remediation(pkg):
            prefix = None
            try:
                prefix = vibe_harness.user_npm_prefix()
            except Exception:  # pylint: disable=broad-exception-caught
                prefix = None
            command = "npm install -g " + str(pkg)
            if prefix:
                command += " --prefix " + str(prefix)
            return command

        if package:
            remediation = "npm install -g " + str(package)
            if not installed:
                remediation = npm_remediation(package)
        else:
            remediation = install([info["binary"]])
        add(
            "harness",
            "required",
            t(
                info["name"] + " installed (" + info["binary"] + ")",
                info["name"] + " installiert (" + info["binary"] + ")",
            ),
            {
                "harness": selected,
                "binary": info["binary"],
                "path": resolved_binary,
                "node": node_ok,
            },
            installed and node_ok,
            hint,
            remediation,
        )
        # Die installierte Version dient nur der Diagnose; vibe verlangt
        # keine Zielversion. Eine unbekannte oder fehlende Version ist kein
        # Fehler und trägt nie eine eigene Installationsabhilfe.
        version = str(probe.get("version") or "")
        status = str(probe.get("status") or "")
        if selected == "opencode":
            if status == "ready":
                version_label = t(
                    "opencode version " + (version or "unknown"),
                    "opencode-Version " + (version or "unbekannt"),
                )
            elif probe.get("installed"):
                version_label = t(
                    "opencode installed",
                    "opencode installiert",
                )
            else:
                version_label = t(
                    "opencode version not available",
                    "opencode-Version nicht verfügbar",
                )
        else:
            if status == "ready":
                version_label = t(
                    info["name"] + " version " + (version or "unknown"),
                    info["name"] + "-Version " + (version or "unbekannt"),
                )
            elif probe.get("installed"):
                version_label = t(
                    info["name"] + " installed",
                    info["name"] + " installiert",
                )
            else:
                version_label = t(
                    info["name"] + " version not available",
                    info["name"] + "-Version nicht verfügbar",
                )
        add(
            "opencode_version",
            "required",
            version_label,
            {"harness": selected, "version": version, "status": status},
            True,
            "",
            "",
        )
    else:
        add(
            "harness",
            "required",
            t("Harness installed", "Harness installiert"),
            {"harness": selected or ""},
            False,
            t(
                "Harness selection is invalid",
                "Harness-Auswahl ist ungültig",
            )
            if selection_error
            else "",
            "vibe harness use opencode",
        )
        add(
            "opencode_version",
            "required",
            t(
                "opencode version not available",
                "opencode-Version nicht verfügbar",
            ),
            {"harness": selected or ""},
            True,
            "",
            "",
        )
    roles = {}
    try:
        profiles = profiles_load() or {}
        roles = profiles.get("rollen", {}) or {}
        if not isinstance(roles, dict):
            roles = {}
    except Exception:  # pylint: disable=broad-exception-caught - Doctor bleibt lesbar
        roles = {}
    vibe_names = sorted(str(name) for name, role in roles.items() if role == "vibe")
    vibe_name = ""
    for candidate in vibe_names:
        if os.path.exists(os.path.join(str(paths.agents_dir), candidate + ".md")):
            vibe_name = candidate
            break
    if not vibe_name and vibe_names:
        vibe_name = vibe_names[0]
    vibe_ok = bool(vibe_name) and os.path.exists(
        os.path.join(str(paths.agents_dir), vibe_name + ".md")
    )
    if not vibe_name:
        vibe_hint = t(
            "No agent with role vibe configured",
            "Kein Agent mit Rolle vibe eingerichtet",
        )
    elif not vibe_ok:
        vibe_hint = t(
            f"Agent file missing: {vibe_name}.md",
            f"Agentendatei fehlt: {vibe_name}.md",
        )
    else:
        vibe_hint = ""
    add(
        "vibe_agent",
        "required",
        t("Vibe agent configured", "Vibe-Agent eingerichtet"),
        {"agent": vibe_name, "role": "vibe"},
        vibe_ok,
        vibe_hint,
        "vibe agents",
    )
    catalog = models_info()
    add(
        "models_catalog",
        "required",
        t("models.json (model catalog)", "models.json (Modellkatalog)"),
        {"models": len(catalog.get("models") or {})},
        bool(catalog.get("models")),
        t("Run install-vibe.sh", "install-vibe.sh ausführen"),
        "bash install-vibe.sh",
    )
    add(
        "models_findings",
        "required",
        t("Model catalog findings", "Modellkatalog-Befunde"),
        {"findings": len(catalog.get("findings") or [])},
        not catalog.get("findings"),
        t(
            "vibe models shows sources, date and findings",
            "vibe models zeigt Quellen, Datum und Befunde",
        ),
        "vibe models",
    )
    workspace_target = workspace
    while workspace_target and not os.path.isdir(workspace_target):
        parent = os.path.dirname(workspace_target)
        if parent == workspace_target:
            break
        workspace_target = parent
    if workspace_target and os.path.isdir(workspace_target):
        st = shutil.disk_usage(workspace_target)
        gigabytes = st.free // 2**30
        add(
            "disk_workspace",
            "optional",
            t(
                f"Free space on data partition: {gigabytes} GB",
                f"Freier Platz auf Datenpartition: {gigabytes} GB",
            ),
            {"path": workspace_target, "bytes": st.free},
            st.free > 10 * 2**30,
            t("Less than 10 GB free", "Unter 10 GB frei"),
            "vibe sandbox prune",
        )
    else:
        add(
            "disk_workspace",
            "optional",
            t(
                "Free space on data partition",
                "Freier Platz auf Datenpartition",
            ),
            {"path": workspace},
            False,
            t("Workspace is missing", "Arbeitsbereich fehlt"),
            "mkdir -p " + shlex.quote(str(workspace)),
        )
    home = os.path.expanduser("~")
    try:
        h = shutil.disk_usage(home)
        home_ok = h.free > 5 * 2**30
        home_free = h.free
    except OSError:
        home_free = 0
        home_ok = False
    home_gigabytes = home_free // 2**30
    add(
        "disk_home",
        "optional",
        t(
            f"Free space in home folder: {home_gigabytes} GB",
            f"Freier Platz im Benutzerordner: {home_gigabytes} GB",
        ),
        {"path": home, "bytes": home_free},
        home_ok,
        t("Less than 5 GB free", "Unter 5 GB frei"),
        "du -sh ~/.cache",
    )
    return r


def doctor_checks():
    """Abwärtskompatible Sicht ``(label, ok, hint)`` über ``doctor_entries()``."""
    return [(entry["label"], entry["ok"], entry["hint"]) for entry in doctor_entries()]


# GH-369: Ein frischer Doctor-Lauf importiert die Pakete neu und liest das
# Login-Profil erneut. Das braucht mehr Zeit als der aufgewärmte Prozess, aber
# deutlich weniger als ein Modellaufruf: Der Lauf startet höchstens eine
# Harness-Versionsabfrage (Standardlimit 10 s) und prüft den Dashboard-Port
# nur lokal (Socket sowie Loopback-HTTP über ``dashboard_health``); eine
# externe Netzadresse fragt er nicht ab.
DOCTOR_FRESH_TIMEOUT = 20.0


def _doctor_entry_valid(entry):
    """Trägt ein Eintrag die Vertragsfelder eines Doctor-Eintrags?"""
    return (
        isinstance(entry, dict)
        and isinstance(entry.get("key"), str)
        and bool(entry.get("key"))
        and entry.get("group") in ("required", "optional")
        and isinstance(entry.get("ok"), bool)
    )


def _doctor_json(output):
    """Liest das JSON-Array aus der Ausgabe; ``None`` bei fremdem Inhalt.

    Die Login-Shell kann beim Start Hinweise auf der Fehlerausgabe ausgeben;
    ``vibe_opencode.run_command`` führt beide Ströme zusammen. Deshalb wird
    das Array ab dem ersten passenden ``[`` ausgewertet und Resttext davor
    oder danach ignoriert. Ein Array gilt nur als gültig, wenn es nicht leer
    ist und jeder Eintrag die Vertragsfelder ``key``, ``group`` (``required``
    oder ``optional``) und ``ok`` (bool) trägt.
    """
    text = str(output or "")
    decoder = json.JSONDecoder()
    start = text.find("[")
    while start >= 0:
        try:
            value, _end = decoder.raw_decode(text, start)
        except (TypeError, ValueError):
            start = text.find("[", start + 1)
            continue
        if isinstance(value, list) and value and all(_doctor_entry_valid(entry) for entry in value):
            return value
        start = text.find("[", start + 1)
    return None


def doctor_fresh(environ=None, runner=None, timeout=DOCTOR_FRESH_TIMEOUT, lang="en"):
    """Prüft die Umgebung in einer frischen Login-Shell.

    Ein langlebiger Dashboard-Prozess behält den Importstatus und den PATH
    seines Startmoments; Nachinstallationen (etwa ``cryptography`` oder
    ``~/.local/bin``) blieben ihm verborgen. Der Subprozess startet deshalb
    eine Login-Shell, liest ``~/.bashrc`` fehlertolerant neu ein und führt
    ``vibe doctor --json`` mit demselben Interpreter und derselben Umgebung
    aus. So entsteht dieselbe Sicht wie bei einem Doctor-Lauf im Terminal.
    ``lang`` wird an den Kindprozess weitergegeben, damit CLI (``en``) und
    lokalisierte Oberfläche (``de``) dieselbe Sprache sehen.

    Rückgabe: ``{"entries": [...], "fresh": True}``; bei Zeitüberschreitung,
    fehlender Shell oder unbrauchbarer Ausgabe
    ``{"entries": doctor_entries(lang=lang), "fresh": False}``. Es wird nie
    eine Ausnahme nach oben gereicht.
    """
    language = "de" if str(lang or "").strip().lower().startswith("de") else "en"
    env = dict(os.environ if environ is None else environ)
    source = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
    existing = env.get("PYTHONPATH")
    env["PYTHONPATH"] = source + (os.pathsep + existing if existing else "")
    inner = (
        "source ~/.bashrc >/dev/null 2>&1 || true; "
        "exec "
        + shlex.quote(sys.executable)
        + " -m vibe.vibe_cli doctor --json --lang "
        + shlex.quote(language)
    )
    argv = ["bash", "-lc", inner]
    try:
        if runner is not None:
            code, output = runner(argv, timeout, environ=env)
        else:
            code, output = vibe_opencode.run_command(
                argv,
                timeout,
                environ=env,
                stdin=subprocess.DEVNULL,
                isolate_group=True,
            )
        if code == 0:
            entries = _doctor_json(output)
            if entries is not None:
                return {"entries": entries, "fresh": True}
    except Exception:  # pylint: disable=broad-exception-caught - Fallback statt Fehler
        pass
    try:
        return {"entries": doctor_entries(lang=language), "fresh": False}
    except Exception:  # pylint: disable=broad-exception-caught - Antwort bleibt lesbar
        return {"entries": [], "fresh": False}


def cmd_doctor(*arguments):
    """Zeigt die Umgebungsprüfung als Text; ``--json`` liefert die Einträge."""
    options = [str(value) for value in arguments if value]
    as_json = False
    lang = "en"
    index = 0
    while index < len(options):
        value = options[index]
        if value == "--json":
            as_json = True
            index += 1
            continue
        if value == "--lang" and index + 1 < len(options):
            requested = options[index + 1]
            if requested not in ("en", "de"):
                sys.exit("Usage: vibe doctor [--json]")
            lang = requested
            index += 2
            continue
        sys.exit("Usage: vibe doctor [--json]")
    if as_json:
        print(json.dumps(doctor_entries(lang=lang), indent=2, ensure_ascii=False))
        return
    release = vibe_paths.release_info(vibe_paths.current())
    origin = {
        "installation": "Installation",
        "quelle": "Source",
    }.get(release["origin"], "unknown")
    print(col("b", "Environment"))
    print(
        "  Release: version "
        + release["version"]
        + (" · commit " + release["commit"] if release["commit"] else "")
        + " · "
        + origin
    )
    for entry in doctor_entries(lang=lang):
        label = entry["label"]
        ok = entry["ok"]
        hint = entry.get("hint", "")
        if ok and hint:
            print(f"  {col('y', 'HINT')} {label} -> {hint}")
        elif not ok and entry.get("group") == "optional":
            print(f"  {col('y', 'HINT')} {label}" + (f" -> {hint}" if hint else ""))
        else:
            print(
                f"  {col('g', 'OK  ') if ok else col('r', 'FAIL')} {label}"
                + (f"  -> {hint}" if not ok and hint else "")
            )


def cmd_mcp(action="list", name=None, scope="global", backup=None):
    from vibe import vibe_mcp

    vibe_mcp.cli(action, name, scope, backup)


def _ask_number(text, name):
    try:
        value = float(text)
    except (TypeError, ValueError):
        sys.exit(name + " ist keine Zahl: " + str(text))
    if value < 0:
        sys.exit(name + " darf nicht negativ sein.")
    return value


def _ask_value(args, index, option):
    if index >= len(args):
        sys.exit("Option " + option + " braucht einen Wert.")
    return args[index]


def _ask_answer_text(answer):
    return answer.get("option_text") or answer.get("text") or ""


def _ask_timeout(qid, timeout, seconds, runtime):
    print(
        "Rückfrage " + qid + " noch offen (keine Antwort innerhalb von " + f"{timeout:g}" + " s)."
    )
    print(
        "Fortsetzen mit: vibe ask --wait "
        + qid
        + " --runtime "
        + runtime
        + " --timeout "
        + f"{seconds:g}"
        + "   (oder im Dashboard beantworten)"
    )


def _ask_autonomous(qid, record=None, runtime=None):
    """Hinweis an den Agenten, wenn der autonome Modus die Antwort ersetzt."""
    runtime = runtime or vibe_paths.current().runtime
    print(
        "Autonomer Modus aktiv: Das Warten auf eine Antwort ist beendet; der Nutzer ist nicht erreichbar."
    )
    choice = (
        '--option <nummer> --text "..."' if record and record.get("options") else '--text "..."'
    )
    print(
        "Entscheide selbst und dokumentiere die Entscheidung mit: vibe answer --runtime "
        + runtime
        + " "
        + qid
        + " "
        + choice
        + " --by agent"
    )


def _project_for_cwd(runtime=None):
    """Projektname für das aktuelle Verzeichnis — auch aus einer Arbeitskopie."""
    name = vibe_questions.project_for_path(os.getcwd(), project_map())
    if name:
        return name
    if not runtime:
        return None
    # Agenten laufen in Worktrees außerhalb des Projektpfads: Die Registry
    # verknüpft den Arbeitskopie-Pfad mit dem echten Projektpfad.
    cwd = os.path.realpath(os.getcwd())
    projects = project_map()
    matches = []
    for entry in vibe_runs.WorktreeRegistry(runtime).all():
        path = str(entry.get("path") or "").strip()
        if not path:
            continue
        candidate = os.path.realpath(path)
        if cwd == candidate or cwd.startswith(candidate + os.sep):
            matches.append((len(candidate), str(entry.get("project") or "")))
    for _, project_root in sorted(matches, reverse=True):
        for mapped_name, mapped_path in projects.items():
            if _real(mapped_path) == _real(project_root):
                return mapped_name
    return None


def _ask_wait(qid, project, timeout, runtime):
    """Wartet auf eine Antwort; der autonome Modus beendet das Warten sofort."""
    if vibe_autonomous.is_enabled(runtime, project):
        return "stop", None
    return vibe_questions.wait_for(
        runtime,
        qid,
        timeout=timeout,
        stop=lambda: vibe_autonomous.is_enabled(runtime, project),
    )


def cmd_ask(args):
    """Stellt eine Rückfrage oder wartet auf die Antwort einer bestehenden."""
    vibe_paths.current()
    text_parts, options = [], []
    project, wait_id = None, None
    timeout, free_text = ASK_DEFAULT_TIMEOUT, True
    runtime = vibe_paths.current().runtime
    i = 0
    while i < len(args):
        arg = args[i]
        if arg == "--option":
            i += 1
            options.append(_ask_value(args, i, "--option"))
        elif arg == "--runtime":
            i += 1
            runtime = _ask_value(args, i, "--runtime")
        elif arg == "--project":
            i += 1
            project = _ask_value(args, i, "--project")
        elif arg == "--timeout":
            i += 1
            timeout = _ask_number(_ask_value(args, i, "--timeout"), "Zeitlimit")
        elif arg == "--wait":
            i += 1
            wait_id = _ask_value(args, i, "--wait")
        elif arg == "--no-wait":
            timeout = 0.0
        elif arg == "--no-free":
            free_text = False
        elif arg.startswith("-"):
            sys.exit("Unbekannte Option: " + arg)
        else:
            text_parts.append(arg)
        i += 1
    text = " ".join(text_parts).strip()
    try:
        if wait_id:
            record = vibe_questions.load(runtime, wait_id)
            if record["answer"] is not None:
                print("Antwort: " + _ask_answer_text(record["answer"]))
                return
            mode, answer = _ask_wait(wait_id, record.get("project") or "", timeout, runtime)
            if mode == "answer":
                print("Antwort: " + _ask_answer_text(answer))
                return
            if mode == "stop" or vibe_autonomous.is_enabled(runtime, record.get("project") or ""):
                _ask_autonomous(wait_id, record, runtime)
                return
            _ask_timeout(wait_id, timeout, ASK_DEFAULT_TIMEOUT, runtime)
            sys.exit(3)
        if not text:
            sys.exit('Frage fehlt: vibe ask "Frage" [--option "A"] ...')
        if not project:
            # GH-58: Ein leerer --project-Wert gilt wie „nicht angegeben“,
            # sonst umginge er die Projektauflösung und damit den Wächter.
            project = _project_for_cwd(runtime) or ""
        else:
            ppath(project)
        if vibe_autonomous.is_enabled(runtime, project):
            print(vibe_questions.autonomous_message(project))
            print(ASK_AUTONOMOUS_HINT)
            return
        qid = vibe_questions.create(
            runtime, project=project, text=text, options=options, free_text=free_text
        )
        print("Rückfrage " + qid + " gestellt: " + text)
        print(
            "Der Nutzer sieht sie im Dashboard; Antwort im Terminal: vibe answer --runtime "
            + runtime
            + " "
            + qid
            + " ..."
        )
        if timeout <= 0:
            return
        mode, answer = _ask_wait(qid, project, timeout, runtime)
        if mode == "answer":
            print("Antwort: " + _ask_answer_text(answer))
            return
        if mode == "stop" or vibe_autonomous.is_enabled(runtime, project):
            _ask_autonomous(qid, vibe_questions.load(runtime, qid), runtime)
            return
        _ask_timeout(qid, timeout, ASK_DEFAULT_TIMEOUT, runtime)
        sys.exit(3)
    except vibe_questions.AutonomousActiveError as error:
        # Wettlauf: Der Modus wurde zwischen Vorabprüfung und create aktiv.
        print(str(error))
        print(ASK_AUTONOMOUS_HINT)
        return
    except ValueError as error:
        sys.exit(str(error))


def cmd_answer(args):
    """Beantwortet eine Rückfrage aus dem Terminal."""
    vibe_paths.current()
    qid, option, text, by = None, None, None, "cli"
    runtime = vibe_paths.current().runtime
    i = 0
    while i < len(args):
        arg = args[i]
        if arg == "--option":
            i += 1
            raw = _ask_value(args, i, "--option")
            if not raw.isdigit():
                sys.exit("--option braucht eine Nummer ab 1.")
            option = int(raw) - 1
        elif arg == "--runtime":
            i += 1
            runtime = _ask_value(args, i, "--runtime")
        elif arg == "--text":
            i += 1
            text = _ask_value(args, i, "--text")
        elif arg == "--by":
            i += 1
            by = _ask_value(args, i, "--by")
        elif arg.startswith("-"):
            sys.exit("Unbekannte Option: " + arg)
        elif qid is None:
            qid = arg
        else:
            sys.exit("Nur eine Rückfrage-ID erlaubt.")
        i += 1
    if not qid:
        sys.exit('Rückfrage-ID fehlt: vibe answer <id> [--option <nummer>|--text "..."]')
    if option is None and text is None:
        sys.exit('Antwort fehlt: --option <nummer> oder --text "..."')
    try:
        answer = vibe_questions.answer(runtime, qid, option=option, text=text or "", by=by)
    except ValueError as error:
        sys.exit(str(error))
    print("Antwort gespeichert: " + _ask_answer_text(answer))


def cmd_autonomous(args):
    """Schaltet den autonomen Modus um oder zeigt seinen Zustand."""
    vibe_paths.current()
    action, project, given = "status", None, False
    runtime = vibe_paths.current().runtime
    i = 0
    while i < len(args):
        arg = args[i]
        if arg == "--project":
            i += 1
            project = _ask_value(args, i, "--project")
        elif arg == "--runtime":
            i += 1
            runtime = _ask_value(args, i, "--runtime")
        elif arg.startswith("-"):
            sys.exit("Unbekannte Option: " + arg)
        else:
            if given:
                sys.exit("Nur eine Aktion erlaubt (on, off, status).")
            action, given = arg, True
        i += 1
    if action not in ("on", "off", "status"):
        sys.exit("Unbekannte Aktion: " + action + " (erlaubt: on|off|status)")
    if project is None:
        project = _project_for_cwd(runtime) or ""
    elif project:
        ppath(project)
    try:
        if action == "status":
            state = vibe_autonomous.status(runtime, project)
            where = " für " + project if project else ""
            print("Autonomer Modus" + where + ": " + ("aktiv" if state["enabled"] else "aus"))
            if state["changed"]:
                print("Geändert: " + state["changed"])
            return
        state = vibe_autonomous.set_enabled(runtime, project, action == "on")
        where = " für " + project if project else ""
        print(
            "Autonomer Modus" + where + (" aktiviert." if state["enabled"] else " ausgeschaltet.")
        )
        if state["enabled"]:
            print(
                "Ohne Antwort entscheidet der Agent selbst und dokumentiert die Entscheidung mit vibe answer."
            )
    except ValueError as error:
        sys.exit(str(error))


def cmd_questions():
    """Zeigt alle offenen Rückfragen mit ihren Auswahlmöglichkeiten."""
    vibe_paths.current()
    items = vibe_questions.open_questions(vibe_paths.current().runtime)
    if not items:
        print("Keine offenen Rückfragen.")
        return
    for item in items:
        where = " [" + item["project"] + "]" if item["project"] else ""
        print(item["id"] + where + " " + item["text"])
        for number, label in enumerate(item["options"], 1):
            print("  " + str(number) + ") " + label)
        if not item["options"]:
            print("  (freie Antwort)")


def pick(title, options):
    print("\n" + col("b", title))
    for i, o in enumerate(options, 1):
        print(f"  {i}) {o}")
    print("  0) zurück")
    s = input("> ").strip()
    return int(s) - 1 if s.isdigit() and 1 <= int(s) <= len(options) else None


def project_menu(name):
    acts = [
        "Status / offene Arbeitspakete",
        "Agentenlauf starten",
        "An Lauf anhängen (tmux)",
        "Log verfolgen",
        "Lauf beenden",
        "Prüfung quick",
        "Prüfung package",
        "Prüfung full",
        "Feedback eintragen",
        "Git-Verlauf (10)",
        "opencode-Sitzungen",
        "Lauf mit anderem Agent",
        "Für vibe vorbereiten (init)",
        "Neuer Projekt-Agent",
        "MCP-Tools des Projekts",
        "Schreibrechte (Verzeichnisse)",
        "Pause nach aktuellem Arbeitspaket (an/aus)",
        "Sandbox (Shell und Build-Tools)",
    ]
    while True:
        i = pick(f"Projekt {name} ({ptype(name)})", acts)
        if i is None:
            return
        p = ppath(name)
        {
            0: lambda: cmd_status(name),
            1: lambda: cmd_run(name),
            2: lambda: cmd_attach(name),
            3: lambda: cmd_logs(name),
            4: lambda: cmd_stop(name),
            5: lambda: cmd_verify(name, "quick"),
            6: lambda: cmd_verify(name, "package"),
            7: lambda: cmd_verify(name, "full"),
            8: lambda: cmd_feedback(name),
            9: lambda: print(git_run(p, "log", "--oneline", "-10")[1]),
            10: lambda: print(run(["opencode", "session", "list"], cwd=p)[1]),
            11: lambda: cmd_run(name, input("Agent-Name: ").strip() or None),
            12: lambda: cmd_init(name),
            13: lambda: cmd_agent("new", input("Agent-Name: ").strip(), name),
            14: lambda: cmd_mcp("list", None, name),
            15: lambda: cmd_rights(name),
            16: lambda: cmd_pause(name, "off" if pause_after_active(name) else "on"),
            17: lambda: cmd_sandbox(name),
        }[i]()


def menu():
    vibe_paths.current()
    while True:
        ps = projects()
        print()
        cmd_list()
        i = pick(
            "Hauptmenü",
            [
                "Projekt öffnen",
                "Neues Projekt",
                "Entwicklungsordner verwalten",
                "Agenten anzeigen",
                "Agent anlegen/bearbeiten (global)",
                "Modelle (Einschätzung, Preis)",
                "Modell eines Agenten ändern",
                "Profil wechseln (kostenlos/bezahlt)",
                "MCP-Tools anzeigen",
                "Emulator starten",
                "Emulator stoppen",
                "Dashboard (Browser) starten",
                "opencode-Server (Weboberfläche) starten",
                "Projekttypen anzeigen",
                "Doctor (Umgebung prüfen)",
                "Harness anzeigen/wechseln (opencode/Pi)",
            ],
        )
        if i is None:
            return
        if i == 0:
            if not ps:
                print("Keine Projekte.")
                continue
            j = pick("Projekt wählen", ps)
            if j is not None:
                project_menu(ps[j])
        elif i == 1:
            n = input("Name (a-z, 0-9, -): ").strip()
            ts = types()
            k = pick("Typ", ts)
            if n and k is not None:
                cmd_new(n, ts[k])
        elif i == 2:
            cmd_roots()
            p = input("Pfad hinzufügen (leer = nichts): ").strip()
            if p:
                cmd_roots("add", p)
        elif i == 3:
            cmd_agents()
        elif i == 4:
            n = input("Agent-Name: ").strip()
            if n:
                cmd_agent(
                    (
                        "edit"
                        if os.path.exists(os.path.join(vibe_paths.current().agents_dir, n + ".md"))
                        else "new"
                    ),
                    n,
                    "global",
                )
        elif i == 5:
            cmd_models()
        elif i == 6:
            cmd_model(
                input("Agent: ").strip(),
                input("Modell (z. B. opencode/glm-5.3-flash-free): ").strip(),
            )
        elif i == 7:
            cmd_profile("list")
            n = input("Profil anwenden (leer = nichts): ").strip()
            (cmd_profile("use", n) if n else None)
        elif i == 8:
            cmd_mcp("list")
        elif i == 9:
            cmd_emu("start")
        elif i == 10:
            cmd_emu("stop")
        elif i == 11:
            cmd_ui(["start"])
        elif i == 12:
            cmd_server("start")
        elif i == 13:
            cmd_types()
        elif i == 14:
            cmd_doctor()
        elif i == 15:
            cmd_harness("status")
            n = input("Harness (opencode/pi, leer = nichts): ").strip()
            if n:
                cmd_harness("use", n)


def _main():
    paths = vibe_paths.current()
    if (
        paths.container
        and not in_container()
        and not os.environ.get("VIBE_NO_CONTAINER")
        and shutil.which("distrobox")
    ):
        os.execvp(
            "distrobox",
            [
                "distrobox",
                "enter",
                paths.container,
                "--",
                "python3",
                os.path.join(paths.code_bin, "vibe"),
            ]
            + sys.argv[1:],
        )
    a = sys.argv[1:]
    if not a:
        return menu()
    c, r = a[0], a[1:]
    try:
        table = {
            "list": lambda: cmd_list(),
            "status": lambda: cmd_status(r[0]),
            "run": lambda: cmd_run_cli(r),
            "attach": lambda: cmd_attach(r[0]),
            "logs": lambda: cmd_logs(r[0]),
            "stop": lambda: cmd_stop(r[0], r[1] if len(r) > 1 else None),
            "runs": lambda: cmd_runs(r[0] if r else "list"),
            "sessions": lambda: cmd_sessions(r),
            "pause": lambda: cmd_pause(r[0], r[1] if len(r) > 1 else None),
            "ask": lambda: cmd_ask(r),
            "questions": lambda: cmd_questions(),
            "answer": lambda: cmd_answer(r),
            "autonomous": lambda: cmd_autonomous(r),
            "verify": lambda: cmd_verify(r[0], r[1] if len(r) > 1 else "quick"),
            "feedback": lambda: cmd_feedback(r[0]),
            "new": lambda: cmd_new(
                r[0], r[1] if len(r) > 1 else "generic", r[2] if len(r) > 2 else None
            ),
            "clone": lambda: (lambda parsed: cmd_clone(parsed[0], parsed[1], branch=parsed[2]))(
                _parse_clone_cli(r)
            ),
            "remote-clone": lambda: cmd_remote_clone(r),
            "init": lambda: cmd_init(r[0], r[1] if len(r) > 1 else None),
            "roots": lambda: cmd_roots(r[0] if r else None, r[1] if len(r) > 1 else None),
            "scan": lambda: cmd_roots(),
            "agents": lambda: cmd_agents(),
            "agent": lambda: cmd_agent(
                r[0], r[1], r[2] if len(r) > 2 else "global", r[3] if len(r) > 3 else None
            ),
            "project-agents": lambda: cmd_project_agents(r[0]),
            "rights": lambda: cmd_rights(
                r[0], r[1] if len(r) > 1 else None, r[2] if len(r) > 2 else None
            ),
            "priority": lambda: cmd_priority(
                r[0], r[1] if len(r) > 1 else None, " ".join(r[2:]) if len(r) > 2 else None
            ),
            "sandbox": lambda: cmd_sandbox(
                r[0], r[1] if len(r) > 1 else None, r[2] if len(r) > 2 else None
            ),
            "assistant": lambda: cmd_assistant(r),
            "storage": lambda: cmd_storage(r),
            "models": lambda: cmd_models(r[0] if r else None),
            "model": lambda: cmd_model(r[0], r[1], r[2] if len(r) > 2 else "global"),
            "profile": lambda: cmd_profile(r[0] if r else "list", r[1] if len(r) > 1 else None),
            "costs": lambda: cmd_costs(r[0] if r else None),
            "mcp": lambda: cmd_mcp(
                r[0] if r else "list",
                r[1] if len(r) > 1 else None,
                r[2] if len(r) > 2 else "global",
                r[3] if len(r) > 3 else None,
            ),
            "emu": lambda: cmd_emu(r[0]),
            "paths": lambda: cmd_paths(*r),
            "ui": lambda: cmd_ui(r),
            "server": lambda: cmd_server(r[0] if r else "status"),
            "harness": lambda: cmd_harness(r[0] if r else "status", r[1] if len(r) > 1 else None),
            "keys": lambda: cmd_keys(r),
            "gates": lambda: cmd_gates(r),
            "github": lambda: github_cli(r),
            "package": lambda: cmd_package_close(r),
            "platform-instructions": lambda: cmd_platform_instructions(r),
            "types": lambda: cmd_types(),
            "doctor": lambda: cmd_doctor(*r),
        }
        table[c]()
    except (KeyError, IndexError):
        print(USAGE)


def main():
    """Einstiegspunkt; eine ungültige Pfadkonfiguration endet mit klarer Meldung."""
    try:
        _main()
    except vibe_paths.ConfigError as error:
        sys.exit("Pfadkonfiguration: " + str(error))


if __name__ == "__main__":
    main()
