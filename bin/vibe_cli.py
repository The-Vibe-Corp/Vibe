"""Argumentparsing, Befehls-Dispatch und CLI-Hilfen.

Die Funktionen lesen den gemeinsamen Laufzeitzustand aus ``vibe_core``.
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

import vibe_autonomous
import vibe_core
import vibe_github
import vibe_harness
import vibe_keys
import vibe_models
import vibe_opencode
import vibe_packages
import vibe_paths
import vibe_questions
import vibe_remote
import vibe_runs
import vibe_storage
import vibe_tickets
from vibe_core import (
    ASK_AUTONOMOUS_HINT,
    ASK_DEFAULT_TIMEOUT,
    GATES_USAGE,
    MANAGED_VAR,
    UI_PASSWORD_USAGE,
    VERIFY_MODES,
    VerifyConfigError,
    _editor,
    _euro,
    _gates_show,
    _init_git,
    _model_detail,
    _model_sources,
    _model_value,
    _num,
    _pm,
    _real,
    _test_agent_created,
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
    checkout_from_github,
    col,
    copy_tree,
    costs_overview,
    costs_project,
    dashboard_health,
    default_agent,
    ensure_gitignore,
    ensure_opencode_password,
    get_paths,
    git_info,
    git_run,
    github_branches,
    github_issues_state,
    github_issues_sync,
    github_link,
    github_pr,
    github_status,
    github_unlink,
    in_container,
    models_info,
    models_list,
    pending_changes,
    penv,
    port_in_use,
    ppath,
    profile_apply,
    profiles_load,
    project_agent_inventory,
    project_agent_rows,
    project_agents_load,
    project_map,
    projects,
    ptype,
    repair_project_agent,
    require_agent,
    roots,
    run,
    run_agent_selection,
    server_health,
    server_session,
    set_env_values,
    types,
    ui_session,
    vibe_agent_status,
    write_dirs,
)
from vibe_permissions import (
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
from vibe_projects import add_feedback, is_init, open_items, root_add, root_remove
from vibe_tmux import (
    child_exports,
    logpath,
    package_close,
    pause_after_active,
    pause_after_cancel,
    pause_after_request,
    run_key,
    run_registry,
    run_state,
    sess,
    session_marker,
    session_owned,
    tmux_argv,
    tmux_has,
    tmux_has_session,
    tmux_session_exists,
    tmux_session_state,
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
        n = [k for k, v in pm.items() if os.path.dirname(v) == r]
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
    import vibe_sandbox

    candidates = vibe_sandbox.state_dir_candidates()
    removed = sandbox_prune(dry_run=dry_run)
    kept = max(0, len(candidates) - len(removed))
    usage = sum(vibe_sandbox.state_usage(root) for root in vibe_sandbox.state_roots())
    print(col("b", "Sandbox-Zustände:"))
    print(
        f"  {len(removed)} {'würden entfernt' if dry_run else 'entfernt'}, "
        + f"{kept} behalten"
    )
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


def cmd_github(
    name=None,
    action="status",
    value=None,
    label=None,
    title=None,
    base=None,
    branch=None,
    confirm=False,
    out=None,
    state=None,
):
    """CLI-Zugang zu den GitHub-Funktionen (optional, pro Projekt)."""
    if name is None:
        print(vibe_core.__doc__)
        sys.exit(2)
    out = out or sys.stdout

    def line(*parts):
        print(*parts, file=out)

    try:
        if action in (None, "", "status"):
            st = github_status(name)
            state = "verknüpft mit " + st["repo"] if st["repo"] else "nicht verknüpft"
            line(col("b", "GitHub für " + name + ": ") + state)
            line(
                "Aktiv:",
                "ja" if st["enabled"] else "nein",
                " Label:",
                st["label"],
                " API:",
                st["api"],
            )
            line(
                "Branch:",
                st["branch"],
                "Ahead/Behind: %d/%d" % (st["ahead"], st["behind"]),
                "(ungesendete Commits)" if st["unpushed"] else "",
            )
            for remote in st["remotes"]:
                line("Remote " + remote["name"] + ": " + remote["url"])
            auth = st.get("auth") or {}
            line(
                "Zugangstoken:",
                (auth.get("source") or "-")
                + (" (hinterlegt)" if auth.get("set") else "(kein Token)"),
            )
            line(
                "Auto-Merge:",
                (
                    "ja (Läufer mergt freigegebene Merge-Requests selbst)"
                    if st["auto_merge"]
                    else "nein (PR-only: Eigentümer mergt und schließt mit 'vibe package close')"
                ),
            )
            line(
                "Issues-Sync:",
                (
                    "aktiv (Label: "
                    + st.get("issues_in_progress_label", "in-progress")
                    + ", Ready: "
                    + st.get("issues_ready_label", "ready")
                    + ")"
                    if st.get("issues_enabled")
                    else "aus (GITHUB_ISSUES_ENABLED=1)"
                ),
            )
            line("Branchübersicht: vibe github " + name + " branches")
        elif action == "link":
            if not value:
                raise ValueError(
                    "URL fehlt: vibe github <projekt> link https://github.com/owner/name.git"
                )
            github_link(name, value)
            line("Verknüpft: " + vibe_github.mask_url(value))
        elif action == "unlink":
            github_unlink(name)
            line("Verknüpfung gelöst (Remote origin entfernt)")
        elif action == "branches":
            rows = github_branches(name)
            if not rows:
                line("Keine lokalen Branches.")
            for row in rows:
                mark = "*" if row["current"] else " "
                line(
                    f"{mark} {row['name']:24} Ahead/Behind: {row['ahead']}/{row['behind']}  {row['last'][:60]}"
                )
        elif action == "fetch":
            ok, message = vibe_github.fetch(ppath(name))
            line(message)
            sys.exit(0 if ok else 1)
        elif action == "pull":
            ok, message = vibe_github.pull(ppath(name))
            line(message)
            sys.exit(0 if ok else 1)
        elif action == "push":
            ok, message = vibe_github.push(ppath(name), branch=value or "")
            line(message)
            sys.exit(0 if ok else 1)
        elif action == "checkout":  # AP9: bewusster Branch-Wechsel
            if not value:
                raise ValueError("Branch fehlt: vibe github <projekt> checkout <branch>")
            ok, message = vibe_github.checkout_branch(ppath(name), value)
            line(message)
            sys.exit(0 if ok else 1)
        elif action == "test":  # AP9: Verbindungsprüfung für den Nutzer
            view = vibe_github.connection(ppath(name))
            line("Verbindung: " + ("OK" if view["ok"] else "FEHLER"))
            line(str(view["message"] or ""))
            sys.exit(0 if view["ok"] else 1)
        elif action == "token":  # B7/AP9: Token je Projekt (nicht als Argument)
            if value in ("clear", "--clear"):
                vibe_github.delete_project_token(ppath(name))
                line("GitHub-Token für dieses Projekt entfernt")
            elif value in (None, ""):
                if sys.stdin.isatty():
                    import getpass

                    token = getpass.getpass(
                        "GitHub-Token für dieses Projekt (Eingabe bleibt unsichtbar): "
                    )
                else:
                    # Nicht-interaktive Nutzung (Skripte/Tests): Eine Zeile
                    # aus der Standardeingabe; der Inhalt wird nie echoen.
                    token = sys.stdin.readline().rstrip("\r\n")
                vibe_github.save_project_token(ppath(name), token)
                line("GitHub-Token für dieses Projekt gespeichert (verschlüsselt)")
            else:
                raise ValueError(
                    "Token nie als Argument angeben. Befehle: "
                    '"vibe github <projekt> token" (Eingabe, unsichtbar) '
                    'oder "vibe github <projekt> token clear"'
                )
        elif action == "issues-sync":
            ok, message = github_issues_sync(name)
            line(message)
            sys.exit(0 if ok else 1)
        elif action == "issues-state":
            if value is None or state is None:
                raise ValueError(
                    "ID und Zustand fehlen: vibe github <projekt> "
                    "issues-state <id> draft|ready|in-progress|open"
                )
            ok, message = github_issues_state(name, value, state)
            line(message)
            sys.exit(0 if ok else 1)
        elif action == "pr":
            result = github_pr(name, title=title, base=base, branch=branch, confirm=confirm)
            line(result["message"])
        else:
            raise ValueError(
                'Aktion unbekannt: "%s" (status|link|unlink|branches|'
                "fetch|pull|push|checkout|test|"
                "issues-sync|issues-state|token|pr)" % action
            )
    except ValueError as e:
        sys.exit(str(e))
    except Exception as e:  # GitHubError u. a.: verständlich, ohne Token
        sys.exit(str(e))


def _parse_github_cli(rest):
    """CLI-Optionen (--confirm, --label/--title/--base/--branch Wert, Position)."""
    options = {"label": None, "title": None, "base": None, "branch": None, "confirm_on": False}
    positional = []
    index = 0
    while index < len(rest):
        token = rest[index]
        if token == "--confirm":
            options["confirm_on"] = True
        elif token in ("--label", "--title", "--base", "--branch"):
            if index + 1 >= len(rest):
                raise ValueError("Option " + token + " erwartet einen Wert")
            options[
                {"--label": "label", "--title": "title", "--base": "base", "--branch": "branch"}[
                    token
                ]
            ] = rest[index + 1]
            index += 1
        else:
            positional.append(token)
        index += 1
    if len(positional) < 1:
        raise ValueError("Projekt fehlt: vibe github <projekt> [aktion]")
    return (
        positional[0],
        (positional[1] if len(positional) > 1 else "status"),
        (positional[2] if len(positional) > 2 else None),
        (positional[3] if len(positional) > 3 else None),
        options,
    )


def github_cli(rest):
    """CLI-Dispatch: vibe github <projekt> [aktion|optionen]."""
    try:
        name, action, value, state, options = _parse_github_cli(rest)
    except ValueError as e:
        sys.exit(str(e))
    cmd_github(
        name,
        action,
        value,
        label=options["label"],
        title=options["title"],
        base=options["base"],
        branch=options["branch"],
        confirm=options["confirm_on"],
        state=state,
    )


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
        br, dirty, last = git_info(n)
        run = col("g", "läuft") if tmux_has(n) else "-"
        flag = "" if is_init(n) else col("y", " [nicht vorbereitet]")
        print(
            f"{n[:21]:22}{ptype(n):9}{br[:13]:14}{len(open_items(n)):<6}{dirty:<5}{run:7}{last}{flag}"
        )


def cmd_status(name):
    br, dirty, last = git_info(name)
    print(col("b", f"{name}  ({ptype(name)})"), f" Branch {br}, {dirty} geänderte Dateien")
    print("Pfad:", ppath(name))
    print("Letzter Commit:", last)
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


def cmd_run(
    name,
    agent=None,
    out=None,
    keep_changes=False,
    continue_session=None,
    resume_package=None,
    resume_worktree=None,
    resume_branch=None,
):
    get_paths()
    out = out or sys.stdout
    p = ppath(name)
    # AP14: Fortsetzung in derselben Modell-Session. Die Kennung reist als
    # Umgebungsvariable zum Läufer und wird vor der Übergabe rigoros
    # geprüft, damit sie nie als zusätzliches Kommando ausgewertet wird.
    if continue_session is not None and not re.fullmatch(r"[A-Za-z0-9_-]+", continue_session):
        sys.exit("Ungültige Session-Kennung für die Fortsetzung: " + continue_session)
    # AP4 (T-W1): Resume-Hinweise auf den Worktree-Anhang. Die Paket-Kennung
    # unterliegt derselben harten Zeichenklasse wie die Session-Kennung; die
    # übrigen Werte werden als reine Umgebungsvariablen durchgereicht.
    if resume_package is not None and not re.fullmatch(r"[A-Za-z0-9_-]+", resume_package):
        sys.exit("Ungültige Paket-Kennung für die Fortsetzung: " + resume_package)
    if agent is not None:
        require_agent(agent)
    if tmux_has(name):
        print("Läuft bereits. vibe attach", name, file=out)
        return
    if not is_init(name):
        sys.exit("Projekt ist nicht für vibe vorbereitet: vibe init " + name)
    # F27: Ein ausdrücklich angeforderter Neustart darf vorhandene Änderungen
    # behalten. Sie werden nur genannt, nie gestaged, committet, gestasht oder
    # wiederhergestellt; der Preflight lässt ausschließlich diesen Befund zu.
    pending = pending_changes(p) if keep_changes else ""
    if pending:
        print(
            col(
                "y",
                "Lauf startet trotz nicht committeter Änderungen; sie bleiben unverändert:\n"
                + pending,
            ),
            file=out,
        )
    # GH-76: AGENTS.md gehört dem Projekt und wird bei einem Lauf weder
    # angelegt noch verändert. Die verbindlichen Läuferregeln liefert der
    # Läufer aus einer versteckten Plattformdatei.
    sandbox = sandbox_status(name)
    if sandbox["enabled"]:
        checked = sandbox_check(name)
        if not checked["ok"]:
            sys.exit(checked["message"])
    if pause_after_active(name):
        print(
            col(
                "y",
                "Pause angefordert: der Lauf startet kein Arbeitspaket. Aufheben: vibe pause "
                + name
                + " off",
                out,
            ),
            file=out,
        )
    os.makedirs(vibe_core.LOGS, exist_ok=True)
    env = penv(name)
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
        sys.exit(
            "Kein Vibe-Agent definiert. In der Agentenverwaltung muss ein Agent die Rolle 'vibe' erhalten."
        )
    agent = require_agent(agent)
    # B3: Zusatzanweisungen (F19) brauchen die Kennwortdatei <runtime>/opencode.password.
    # Nur "vibe server start" legte sie bisher an; jeder andere Einstieg (Dashboard,
    # autonome Läufe) endete beim Senden mit "Kennwortdatei fehlt". Der Laufstart
    # richtet die Anmeldung deshalb automatisch ein: neue Zufallskennung nur, wenn
    # die Datei fehlt, bestehender Inhalt bleibt unverändert. Ein Anlagefehler
    # bricht den Laufstart mit der Meldung von ensure_opencode_password ab.
    ensure_opencode_password()
    try:
        model = run_agent_selection(name, agent)
    except ValueError as error:
        sys.exit(str(error))
    key = run_key(name)
    run_id = vibe_runs.new_run_id(key)
    session = sess(name)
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
    keep_export = " export VIBE_KEEP_CHANGES=1;" if keep_changes else ""
    # AP14: Fortsetzung in derselben Session nur als geprüfte Umgebungs-
    # variable übergeben; sie wird im Läufer nie als Kommando ausgewertet.
    continue_export = (
        " export VIBE_CONTINUE_SESSION=" + continue_session + ";" if continue_session else ""
    )
    # AP4 (T-W1): Worktree-Anhang als Resume-Hinweise übergeben. Die Werte
    # stammen aus dem Session-Register und werden im Läufer erneut geprüft;
    # Pfad/Branch werden zusätzlich shell-sicher quotiert, damit Leer- oder
    # Sonderzeichen den Export-Befehl nicht zerreißen. Paket-/Session-Kennung
    # unterliegen bereits der harten Zeichenklasse weiter oben.
    resume_export = ""
    if resume_worktree:
        resume_export += " export VIBE_RESUME_WORKTREE=" + shlex.quote(resume_worktree) + ";"
    if resume_package:
        resume_export += " export VIBE_RESUME_PACKAGE=" + resume_package + ";"
    if resume_branch:
        resume_export += " export VIBE_RESUME_BRANCH=" + shlex.quote(resume_branch) + ";"
    inner = (
        "source ~/.bashrc; "
        + child_exports()
        + keep_export
        + continue_export
        + resume_export
        + ' export VIBE_PREFLIGHT_ASSIST=1 VIBE_LOGNAME="$1" VIBE_RUN_ID="$2" VIBE_SESSION="$3" VIBE_MODEL="$7"; bash "$4" "$5" "$6" "$7"'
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
            "-c",
            p,
            "bash",
            "-lc",
            inner,
            name,
            key,
            run_id,
            session,
            os.path.join(vibe_core.BIN, "vibe-run.sh"),
            p,
            agent,
            model,
            own_socket=True,
        )
    )
    if rc != 0:
        registry.finish(run_id, exit_code=None, state="failed")
        print(col("r", output, stream=out), file=out)
        return
    print(col("g", f"Gestartet: Lauf {run_id}, tmux-Sitzung {session}, Agent {agent}"), file=out)
    print("Zuschauen: vibe attach", name, "| Log: vibe logs", name, file=out)


def cmd_run_cli(args):
    """``vibe run <projekt> [agent] [--keep-changes]`` ohne Positionsverwechslung.

    Die Option darf vor oder nach dem Agenten stehen. Unbekannte Optionen
    werden abgelehnt, statt als Agentenname zu gelten.
    """
    keep_changes = False
    positional = []
    for arg in args:
        if arg == "--keep-changes":
            if keep_changes:
                sys.exit("--keep-changes darf nur einmal angegeben werden.")
            keep_changes = True
        elif arg.startswith("-"):
            sys.exit("Unbekannte Option für vibe run: " + arg)
        else:
            positional.append(arg)
    if not positional:
        sys.exit("Projektname fehlt: vibe run <projekt> [agent] [--keep-changes]")
    if len(positional) > 2:
        sys.exit("Aufruf: vibe run <projekt> [agent] [--keep-changes]")
    cmd_run(
        positional[0],
        positional[1] if len(positional) > 1 else None,
        keep_changes=keep_changes,
    )


def cmd_attach(name):
    if not tmux_has(name):
        sys.exit("Keine laufende Sitzung für " + name)
    session = sess(name)
    subprocess.run(tmux_argv(session, "attach", "-t", session, own_socket=True))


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
    if record is None and not tmux_has_session(name):
        print("Kein laufender Lauf für", name, file=out)
        return
    # Nur eine von vibe markierte Sitzung ist ein verwalteter Lauf. Ein
    # Registereintrag allein genügt nicht, weil eine fremde Sitzung denselben
    # Namen tragen kann; "unbekannt" toleriert nur Attrappen ohne Auskunft.
    marker = session_marker(session, own_socket=True)
    if record is not None:
        if marker not in ("run", "unbekannt"):
            sys.exit(f"tmux-Sitzung {session} gehört nicht zu vibe; nichts beendet.")
    elif marker != "run":
        sys.exit(f"tmux-Sitzung {session} gehört nicht zu vibe; nichts beendet.")
    rc, output = run(tmux_argv(session, "kill-session", "-t", session, own_socket=True))
    if rc != 0:
        if record is not None and not tmux_has_session(name):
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
            state = record.get("state") or "?"
            session = str(record.get("session") or "")
            line = f"{record.get('id', '?')}  {state}"
            if state in vibe_runs.LIVE_STATES:
                if not session:
                    line += "  Sitzung nicht prüfbar"
                else:
                    live = tmux_session_state(session, own_socket=True)
                    if live is True:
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
        live = tmux_session_state(session, own_socket=True)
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


def cmd_sessions(args):
    """AP19: Sessions auflisten, Standardlimit pflegen, eine Session fortsetzen.

    Jede Ablehnung bricht mit einer verständlichen Meldung ab, bevor ein Lauf
    gestartet wird. Die eigentliche Fortsetzung läuft über die unveränderte
    AP14-Mechanik ``cmd_run(..., continue_session=...)``.
    """
    get_paths()
    args = list(args or [])
    if args and args[0] == "list":
        action, rest = "list", list(args[1:])
    elif args and not str(args[0]).startswith("-"):
        action, rest = args[0], list(args[1:])
    else:
        action, rest = "list", list(args)
    usage = (
        "vibe sessions [list] [--limit N] [--project NAME] [suchtext]\n"
        "       vibe sessions limit [N]\n"
        "       vibe sessions resume <projekt> (--session ID | --last | --aborted)\n"
        "       vibe sessions attach <projekt> <paket> <session>\n"
        "       vibe sessions for-package <projekt> <paket>\n"
        "       vibe sessions finish-package <projekt> <paket>\n"
        "       vibe sessions migrate <projekt>"
    )
    if action not in (
        "list",
        "limit",
        "resume",
        "attach",
        "for-package",
        "finish-package",
        "migrate",
    ):
        sys.exit(usage)

    if action in ("attach", "for-package", "finish-package"):
        expected = 3 if action == "attach" else 2
        if len(rest) != expected:
            sys.exit(usage)
        name, pid = rest[0], rest[1]
        project = ppath(name)
        try:
            if action == "attach":
                # Die CLI setzt die aktive Session des Pakets: eine frühere
                # Zuordnung wird erst nach vollständiger Prüfung durch die neue
                # ersetzt. Der Stream-Filter nutzt dagegen attach_session direkt
                # und sammelt mehrere.
                sessions = vibe_tickets.replace_sessions(project, pid, rest[2])
                print("Session " + rest[2] + " ist Paket " + pid + " zugeordnet.")
                for session in sessions:
                    print(session)
            elif action == "for-package":
                sessions = vibe_tickets.sessions_of(
                    vibe_tickets.find(vibe_tickets.load(project), pid) or {}
                )
                if not sessions:
                    print("Keine Sessions für Paket " + pid + ".")
                for session in sessions:
                    print(session)
            else:
                sessions = vibe_runs.finish_package(project, pid, vibe_core.LOGS)
                print(
                    "Paket "
                    + pid
                    + " abgeschlossen; "
                    + str(len(sessions))
                    + " Session(s) bereinigt."
                )
        except ValueError as error:
            sys.exit(str(error))
        return

    if action == "migrate":
        if len(rest) != 1:
            sys.exit(usage)
        name = rest[0]
        project = ppath(name)
        project_real = os.path.realpath(project)
        adopted, skipped = [], []
        for entry in vibe_runs.SessionRegistry(vibe_core.LOGS).all():
            session = str(entry.get("session") or "")
            pid = str(entry.get("package_id") or "")
            owner = os.path.realpath(str(entry.get("project") or ""))
            if owner != project_real or not pid:
                skipped.append(session)
                continue
            record = vibe_tickets.find(vibe_tickets.load(project), pid)
            if record is None:
                skipped.append(session)
                continue
            try:
                vibe_tickets.attach_session(project, pid, session)
            except (OSError, ValueError):
                skipped.append(session)
                continue
            adopted.append(session)
        for session in adopted:
            print("Übernommen: " + session)
        for session in skipped:
            print("Nicht übernommen (mehrdeutig oder fremd): " + session)
        print(f"Migration: {len(adopted)} übernommen, " f"{len(skipped)} nicht übernommen.")
        return

    if action == "limit":
        if len(rest) > 1:
            sys.exit("vibe sessions limit [N]")
        registry = vibe_runs.SessionRegistry(vibe_core.LOGS)
        if not rest:
            print(f"Standardlimit für Sessions: {registry.limit()}")
            return
        try:
            value = int(rest[0])
        except ValueError:
            sys.exit(
                f"Ungültiges Session-Limit: {rest[0]!r} "
                f"(erlaubt: 1..{vibe_runs.SESSION_LIMIT_MAX})"
            )
        try:
            registry.set_limit(value)
        except ValueError as error:
            sys.exit(str(error))
        print(f"Standardlimit für Sessions: {registry.limit()}")
        return

    if action == "resume":
        if not rest:
            sys.exit(usage)
        name = rest[0]
        project = ppath(name)
        options = rest[1:]
        if "--session" in options:
            position = options.index("--session")
            if position + 1 >= len(options):
                sys.exit("--session braucht eine Session-Kennung")
            session_id = options[position + 1]
            entry = vibe_runs.SessionRegistry(vibe_core.LOGS).get(session_id)
            if not entry or os.path.realpath(str(entry.get("project") or "")) != os.path.realpath(
                project
            ):
                sys.exit(f"Session '{session_id}' ist für Projekt '{name}' nicht im Register.")
        elif "--last" in options or "--aborted" in options:
            candidates = vibe_runs.session_overview(
                vibe_core.LOGS, project=project, limit=vibe_runs.SESSION_LIMIT_MAX
            )
            if "--aborted" in options:
                candidates = [item for item in candidates if item.get("state") == "aborted"]
                label = "abgebrochene"
            else:
                label = "jüngste"
            if not candidates:
                sys.exit(f"Keine {label} Session für Projekt '{name}' im Register.")
            session_id = candidates[0]["session"]
            entry = candidates[0]
        else:
            sys.exit("--session, --last oder --aborted angeben")

        # Reihenfolge: aktiver Lauf (Register oder Sitzung) vor der Frage, ob
        # der Harness überhaupt fortsetzen kann.
        active = tmux_has(name)
        if not active:
            real = os.path.realpath(project)
            active = any(
                str(record.get("state")) in vibe_runs.LIVE_STATES
                and os.path.realpath(os.path.abspath(str(record.get("project") or ""))) == real
                for record in run_registry().all()
            )
        if active:
            sys.exit(
                f"Für Projekt '{name}' läuft bereits ein Lauf; "
                "Fortsetzen ist erst nach Stoppen möglich."
            )
        try:
            selected = vibe_harness.read_selection(get_paths().state)
        except vibe_harness.HarnessError:
            selected = "opencode"
        if not vibe_harness.supports(selected, "continue"):
            sys.exit(
                "Fortsetzen ist bei Pi nicht möglich: Pi läuft im "
                "Print-Modus (--no-session) ohne fortsetzbare Session."
            )
        # AP4 (T-W1): Worktree-Anhang der Session als Resume-Hinweis an den
        # Läufer weiterreichen; continue_session bleibt die AP14-Mechanik.
        resume_package = str(entry.get("package_id") or "") if entry else ""
        resume_worktree = str(entry.get("worktree_path") or "") if entry else ""
        resume_branch = str(entry.get("branch") or "") if entry else ""
        cmd_run(
            name,
            continue_session=session_id,
            resume_package=resume_package or None,
            resume_worktree=resume_worktree or None,
            resume_branch=resume_branch or None,
        )
        return

    limit = None
    project = None
    search = []
    position = 0
    while position < len(rest):
        value = rest[position]
        if value in ("--limit", "--project"):
            position += 1
            if position >= len(rest):
                sys.exit(f"{value} braucht einen Wert")
            if value == "--project":
                # AP19/Review M1: --project ist ein Projektname aus der
                # Projektkarte, kein Pfad relativ zum aktuellen Verzeichnis.
                # ppath meldet einen unbekannten Namen klar und bricht ab.
                project = ppath(rest[position])
            else:
                try:
                    limit = int(rest[position])
                except ValueError:
                    sys.exit(f"Ungültiges Session-Limit: {rest[position]!r}")
        elif str(value).startswith("-"):
            sys.exit(f"Unbekannte Option für vibe sessions: {value}")
        else:
            search.append(str(value))
        position += 1
    try:
        entries = vibe_runs.session_overview(
            vibe_core.LOGS, project=project, limit=limit, text=" ".join(search) or None
        )
    except ValueError as error:
        sys.exit(str(error))
    if not entries:
        print("Keine Sessions im Register.")
        return
    for entry in entries:
        print(
            f"{entry['session']}  {entry['state_label']}  "
            f"{entry.get('agent') or '?'}  "
            f"{entry.get('name') or entry.get('project') or '?'}"
        )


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
    get_paths()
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
    script = os.path.join(vibe_core.VERIFY, "verify.sh")
    if ptype(name) == "android" and os.path.exists(script):
        return shlex.join(["bash", script, p, mode])
    return None


def verify_argv(name, mode="quick"):
    """Einzige Shellgrenze für projektkonfigurierte Prüfbefehle."""
    cmd = verify_command(name, mode)
    if not cmd:
        return None
    return ["bash", "-lc", "source ~/.bashrc; " + cmd]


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
    get_paths()
    print("Projekttypen (Ordner unter " + vibe_core.TPL + "):")
    for t in types():
        e = vibe_storage.read_env_file(os.path.join(vibe_core.TPL, t, ".vibe", "project.env"))
        print(f"  {t:10} quick: {e.get('VERIFY_QUICK','-')}")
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
    get_paths()
    out = out or sys.stdout
    p = ppath(name)
    typ = typ or ptype(name)
    if typ not in types():
        typ = "generic"
    created = copy_tree(os.path.join(vibe_core.TPL, "common"), p, name) + copy_tree(
        os.path.join(vibe_core.TPL, typ), p, name
    )
    gitignore = ensure_gitignore(p)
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


def cmd_new(name, typ, tpl=None, out=None):
    get_paths()
    out = out or sys.stdout
    if not re.fullmatch(r"[a-z0-9][a-z0-9_-]*", name):
        sys.exit("Name: nur a-z, 0-9, _ und -")
    if typ not in types():
        sys.exit(f"Unbekannter Typ '{typ}'. Vorhanden: {', '.join(types())}")
    p = os.path.join(vibe_core.VIBE, name)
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
    copy_tree(os.path.join(vibe_core.TPL, "common"), p, name)
    copy_tree(os.path.join(vibe_core.TPL, typ), p, name)
    ensure_gitignore(p)
    rc, output = _init_git(p)
    if rc != 0:
        print(col("y", "Git-Hinweis: " + output, stream=out), file=out)
    else:
        child = dict(os.environ)
        child.update(get_paths().child_env())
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
        print(vibe_core.__doc__, file=out)
        return
    project = argument if _git_work_tree(argument) else ppath(argument)
    child = dict(os.environ)
    child.update(get_paths().child_env())
    try:
        result = vibe_remote.configure_clone_tracking(project, base=base, environ=child)
    except (ValueError, OSError, vibe_storage.StorageError) as error:
        sys.exit(str(error))
    message = str(result.get("message") or "Klon-Verfolgung eingerichtet.")
    print(col("g", message, stream=out), file=out)


def cmd_agents():
    get_paths()
    rows = agents_all()
    if not rows:
        sys.exit("Keine Agenten gefunden. Globaler Ordner: " + vibe_core.AGENTS_DIR)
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
            "Projektagenten überschreiben gleichnamige globale Agenten (opencode 2.1.4). Rollen sind in profiles.json konfiguriert.",
        )
    )


def cmd_project_agents(name):
    """Zeigt Auswahl und Modellüberschreibungen eines Projekts."""
    get_paths()
    rows = project_agent_rows(name)
    if not rows:
        sys.exit("Keine Agenten gefunden. Globaler Ordner: " + vibe_core.AGENTS_DIR)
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
    get_paths()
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
            print("Gelöscht (Sicherung in " + vibe_core.BACKUPS + "):", name)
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


def cmd_models(model_id=None):
    get_paths()
    info = models_info()
    mp = {m["id"]: m for m in info.get("models", [])}
    if model_id:
        if model_id in mp:
            _model_detail(mp[model_id])
            return
        print("Unbekanntes Modell:", model_id, "(kein Katalogeintrag, keine Einschätzung)")
        return
    if not info.get("models"):
        print(
            "Kein Modellkatalog gefunden: "
            + vibe_core.MODELS_FILE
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
            f"{(mid + mark)[:33]:34}{price:46}{_model_value(m, 'einschaetzungen', 'tempo')[:12]:13}"
            f"{_model_value(m, 'fakten', 'daten')[:11]:12}{_model_value(m, 'einschaetzungen', 'coder')[:13]:14}"
            f"{_model_value(m, 'einschaetzungen', 'reviewer')}"
        )
    print(
        col(
            "d",
            f"\nStand {info.get('stand') or '?'}. Katalog {info.get('version') or '?'}. {info.get('hinweis', '')}",
        )
    )
    sources = _model_sources(info)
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
                f"Kosten je Arbeitspaket — {name} "
                f"({data['currency']}, Preise je 1 Mio. Tokens)",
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
        ["bash", "-lc", 'source ~/.bashrc; exec bash "$1"', "vibe-emu", script], timeout=300
    )
    if out:
        print(out)


def cmd_server(action="status", out=None):
    get_paths()
    out = out or sys.stdout
    session = server_session()
    if action == "start":
        if server_health():
            print("opencode-Server läuft:", vibe_core.OC_URL, file=out)
            return
        if port_in_use("127.0.0.1", get_paths().opencode_port):
            sys.exit(
                f"Port {get_paths().opencode_port} ist belegt, aber kein gesunder "
                "opencode-Server erkannt; nichts gestartet."
            )
        if tmux_session_exists(session):
            if not session_owned(session, "server"):
                sys.exit(f"tmux-Sitzung {session} gehört nicht zu vibe; nichts gestartet.")
            print("opencode-Server startet bereits (tmux attach -t " + session + ").", file=out)
            return
        # F26: Die Version wird einmal erkannt und dem Adapter übergeben, so
        # dass Startbefehl und Hinweis aus derselben Prüfung stammen.
        version_info = vibe_opencode.probe()
        try:
            command = vibe_opencode.server_command(get_paths().opencode_port, info=version_info)
        except vibe_opencode.CompatibilityError as error:
            sys.exit(str(error))
        if not version_info.checked:
            print("Hinweis: " + version_info.message, file=out)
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
                "OPENCODE_SERVER_PASSWORD_FILE=" + password_file,
                "bash",
                "-lc",
                'source ~/.bashrc; unset OPENCODE_PASSWORD; export OPENCODE_SERVER_PASSWORD="$(cat "$OPENCODE_SERVER_PASSWORD_FILE")"; exec '
                + shlex.join(command),
            ]
        )
        if rc != 0:
            sys.exit("opencode-Server nicht gestartet: " + output)
        time.sleep(4)
        print(
            (
                "Gestartet:"
                if server_health()
                else "Start angestoßen, Server antwortet noch nicht (tmux attach -t "
                + session
                + "):"
            ),
            vibe_core.OC_URL,
            file=out,
        )
    elif action == "stop":
        if not tmux_session_exists(session):
            print("opencode-Server läuft nicht (keine vibe-Sitzung).", file=out)
            return
        if not session_owned(session, "server"):
            sys.exit(f"tmux-Sitzung {session} gehört nicht zu vibe; nichts beendet.")
        run(["tmux", "kill-session", "-t", session])
        print("opencode-Server beendet.", file=out)
    else:
        h = server_health()
        print(
            "opencode-Server:",
            col("g", "läuft " + vibe_core.OC_URL + " " + h, stream=out) if h else "aus",
            file=out,
        )


def cmd_gates(rest=None):
    """Zeigt oder setzt die Läufer-Schranken (AP10).

    Ohne Argumente bzw. mit ``status`` werden die wirksamen Werte samt
    Herkunft gezeigt (Projekt aus dem aktuellen Ordner, falls registriert,
    oder mit ``--project <name>``, an beliebiger Position). ``<schranke>
    <wert>`` setzt global; ``--project <name> <schranke> <wert>`` schreibt den Projektwert, ein
    leerer Wert entfernt ihn. Unbekannte Schranken und ungültige Werte
    werden ohne Schreibvorgang mit Fehler abgewiesen.
    """
    if vibe_core.vibe_gates is None:
        sys.exit("vibe_gates.py fehlt in der Installation; " "bitte Setup --update ausführen.")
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
        _gates_show(project_name)
        return
    if len(args) != 2:
        sys.exit(GATES_USAGE)
    key, value = args
    if project_name is not None and value == "":
        # Leerer Wert entfernt den Projektwert (set_env_values löscht die
        # Zeile); der Schlüssel wird trotzdem gegen die bekannten Schranken
        # geprüft, damit Tippfehler nicht still durchlaufen.
        gate_env = vibe_core.vibe_gates.PROJECT_ENV_KEYS.get(key)
        if gate_env is None:
            sys.exit("Unbekannte Schranke: " + key)
        try:
            set_env_values(project_name, {gate_env: None}, quote=False)
        except (OSError, ValueError) as error:
            sys.exit("Projektschranke nicht entfernt: " + str(error))
        print(f"Projektschranke entfernt ({project_name}): {gate_env}")
        _gates_show(project_name)
        return
    try:
        parsed = vibe_core.vibe_gates.validate(key, value)
    except ValueError as error:
        sys.exit(str(error))
    if project_name is None:
        try:
            vibe_core.vibe_gates.save(get_paths().state, key, parsed)
        except OSError as error:
            sys.exit("Schranke nicht gespeichert: " + str(error))
        print(f"Gespeichert (global): {key}={parsed}")
    else:
        gate_env = vibe_core.vibe_gates.PROJECT_ENV_KEYS[key]
        try:
            set_env_values(project_name, {gate_env: str(parsed)}, quote=False)
        except (OSError, ValueError) as error:
            sys.exit("Projektschranke nicht gespeichert: " + str(error))
        print(f"Gespeichert (Projekt {project_name}): {gate_env}={parsed}")
    _gates_show(project_name)


def cmd_harness(action="status", name=None, out=None):
    """Zeigt, wechselt und erklärt den Harness; die Auswahl liegt im Zustandsordner."""
    out = out or sys.stdout
    try:
        if action in ("status", "list"):
            data = vibe_harness.status(get_paths().state)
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
            path = vibe_harness.write_selection(get_paths().state, name)
            print("Harness gespeichert:", name, "(" + path + ")", file=out)
            return
        if action == "setup":
            chosen = name or vibe_harness.read_selection(get_paths().state)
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
            entry = vibe_keys.add_entry(get_paths().state, name, provider, secret)
            print(f"Gespeichert: {entry['name']} ({entry['provider']}, {entry['id'][:8]})")
        elif action == "select":
            if not rest:
                sys.exit(usage)
            entry = vibe_keys.select_entry(get_paths().state, rest[0])
            print(f"Ausgewählt: {entry['name']} ({entry['provider']})")
        elif action == "list":
            entries = vibe_keys.list_entries(get_paths().state)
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
            ok, message = vibe_keys.remove_entry(get_paths().state, rest[0])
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
    if vibe_core.vibe_ui_config is None:
        sys.exit("vibe_ui_config.py fehlt in der Installation; " "bitte Setup --update ausführen.")
    if sub == "status":
        try:
            data = vibe_core.vibe_ui_config.load(get_paths().state)
        except (vibe_core.vibe_ui_config.ConfigError, vibe_paths.ConfigError) as error:
            sys.exit("Dashboard-Konfiguration: " + str(error))
        if data.get("password_hash"):
            print("Dashboard-Kennwort: gesetzt")
        else:
            print("Dashboard-Kennwort: nicht gesetzt (Anmeldung nur mit Instanz-Token)")
        return
    if sub == "clear":
        try:
            removed = vibe_core.vibe_ui_config.clear_password(get_paths().state)
        except (vibe_core.vibe_ui_config.ConfigError, vibe_paths.ConfigError) as error:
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
        vibe_core.vibe_ui_config.set_password(get_paths().state, password)
    except (vibe_core.vibe_ui_config.ConfigError, vibe_paths.ConfigError) as error:
        sys.exit("Dashboard-Kennwort nicht gesetzt: " + str(error))
    print(
        "Dashboard-Kennwort gesetzt; Anmeldung im Dashboard mit diesem "
        "Kennwort (Eintrag „Zugriffssicherheit“ zeigt den Zustand)."
    )


def _ui_arguments(arguments):
    """Zerlegt ``vibe ui``-Argumente in Aktion und Port-/Bind-Übergaben.

    ``start``/``stop``/``password`` werden nur an Position 0 als Aktion
    gelesen, damit sie nicht mit Werten verwechselt werden;
    ``--port``/``--bind`` sind anywhere erlaubt. Rückgabe (aktion,
    overrides-dict); bei ``password`` liegt die Unteraktion in
    ``password_sub`` und die ``--stdin``-Marke in ``password_stdin``.
    """
    args = list(arguments or [])
    action = None
    if args and args[0] in ("start", "stop", "password"):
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
            sys.exit("Aufruf: vibe ui [start|stop] [--port <n>] [--bind <ip>]")
        args = args[2:]
    return action or "start", overrides


def cmd_ui(arguments=None):
    """Startet oder beendet das Dashboard (AP13: Port/Bind je Aufruf) oder
    verwaltet das Anmeldekennwort (AP18: ``vibe ui password …``).

    Priorität: Defaults < ui.json (Zustandsordner) < Umgebung < CLI-Übergabe
    — „CLI überschreibt immer Konfiguration". CLI-Werte werden vorab
    validiert: Eine ungültige Übergabe beendet den Aufruf, bevor etwas
    gestartet oder geändert wird.
    """
    get_paths()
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
        if not tmux_session_exists(session):
            print("Dashboard läuft nicht.")
            return
        if not session_owned(session, "ui"):
            sys.exit(f"tmux-Sitzung {session} gehört nicht zu vibe; nichts beendet.")
        run(["tmux", "kill-session", "-t", session])
        print("Dashboard beendet.")
        return
    extra_config = {}
    if vibe_core.vibe_ui_config is not None:
        try:
            extra_config = vibe_core.vibe_ui_config.config_extra(get_paths().state)
        except (vibe_core.vibe_ui_config.ConfigError, vibe_paths.ConfigError) as error:
            sys.exit("Dashboard-Konfiguration: " + str(error))
    try:
        paths = (
            get_paths()
            if not (overrides or extra_config)
            else vibe_paths.resolve(overrides=overrides or None, extra_config=extra_config or None)
        )
    except vibe_paths.ConfigError as error:
        sys.exit("Pfadkonfiguration: " + str(error))
    try:
        vibe_paths.ensure(get_paths(), "runtime")
    except vibe_paths.ConfigError as error:
        sys.exit("Pfadkonfiguration: " + str(error))
    if dashboard_health(paths.ui_bind, paths.ui_port):
        print("Dashboard läuft bereits:", f"http://{paths.ui_bind}:{paths.ui_port}/")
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
    inner = "source ~/.bashrc; " + child_exports(paths) + ' exec python3 "$1"'
    rc, out = run(
        [
            "tmux",
            "new-session",
            "-d",
            "-s",
            session,
            "-e",
            MANAGED_VAR + "=ui",
            "bash",
            "-lc",
            inner,
            "vibe-ui",
            os.path.join(vibe_core.BIN, "vibe-web.py"),
        ]
    )
    if rc != 0:
        sys.exit("Dashboard nicht gestartet: " + out)
    time.sleep(2)
    tokf = os.path.join(vibe_core.LOGS, "web.token")
    tok = open(tokf).read().strip() if os.path.exists(tokf) else "?"
    print(
        col(
            "g",
            f"Dashboard ({get_paths().profile}): http://{paths.ui_bind}:{paths.ui_port}/#t={tok}",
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
        paths = get_paths() if not requested else vibe_paths.resolve(profile=requested[0])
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


def doctor_checks():
    get_paths()
    r = []

    def chk(label, ok, hint="", warn=False):
        # F26: Ein Hinweis bei bestandener Prüfung erscheint nur mit warn=True;
        # sonst bleibt ok+hint die gewohnte reine OK-Zeile (Installationshinweise).
        r.append((label, bool(ok), hint if (warn or not ok) else ""))

    chk("im Container", in_container(), "distrobox enter " + vibe_core.CONTAINER)
    chk(f"VIBE-Ordner beschreibbar ({vibe_core.VIBE})", os.access(vibe_core.VIBE, os.W_OK))
    for tool, hint in (
        ("git", ""),
        ("tmux", "sudo dnf install -y tmux"),
        ("java", "sudo dnf install -y java-25-openjdk-devel"),
        ("android", "Android CLI installieren"),
        ("adb", "android sdk install platform-tools"),
        ("python3", ""),
        ("curl", ""),
        ("flock", "util-linux"),
    ):
        chk(tool, shutil.which(tool) is not None, hint)
    try:
        selected = vibe_harness.read_selection(get_paths().state)
    except vibe_harness.HarnessError as error:
        selected = None
        chk("Harness-Auswahl", False, str(error))
    if selected:
        info = vibe_harness.definition(selected)
        chk(
            info["name"] + " installiert (" + info["binary"] + ")",
            shutil.which(info["binary"]) is not None,
            info["hint"],
        )
        if selected == "opencode":
            version = vibe_opencode.probe()
            if version.checked:
                chk("opencode-Version " + version.version, True, "")
            elif version.supported:
                # F26: Vermutlich kompatibel über das Fallback-Profil; kein
                # Fehler, aber sichtbarer Hinweis mit der ungeprüften Version.
                chk(
                    "opencode-Version " + version.version + " (nicht geprüft)",
                    True,
                    version.message,
                    warn=True,
                )
            else:
                chk("opencode-Version " + (version.version or "?"), False, version.message)
        else:
            chk(
                "node für " + info["name"] + " (22.19+)",
                shutil.which("node") is not None,
                "Node.js 22.19 oder neuer installieren: " + info["official"],
            )
            probe = vibe_harness.probe(selected)
            chk(
                info["name"] + "-Version " + (probe["version"] or "?"),
                probe["status"] == "ready",
                probe["message"],
            )
    chk("/dev/kvm", os.path.exists("/dev/kvm"), "KVM fehlt")
    chk(
        "ANDROID_HOME gesetzt",
        bool(os.environ.get("ANDROID_HOME")),
        "source ~/.bashrc im Container",
    )
    chk(
        "Abnahme-Dateien + Prüfsummen",
        os.path.exists(os.path.join(vibe_core.VERIFY, "verify.sh"))
        and run(
            ["sha256sum", "-c", os.path.expanduser("~/.config/schreibfuchs-verify.sha"), "--quiet"],
            cwd=vibe_core.VERIFY,
        )[0]
        == 0,
        "install.sh / install2.sh ausführen",
    )
    for a, role in sorted(profiles_load().get("rollen", {}).items()):
        chk(f"Agent {a} ({role})", os.path.exists(os.path.join(vibe_core.AGENTS_DIR, a + ".md")))
    catalog = models_info()
    chk("models.json (Modellkatalog)", bool(catalog.get("models")), "install-vibe.sh ausführen")
    chk(
        "Modellkatalog belegt",
        not catalog.get("findings"),
        "vibe models zeigt Quellen, Datum und Befunde",
    )
    if os.path.isdir(vibe_core.VIBE):
        st = shutil.disk_usage(vibe_core.VIBE)
        chk(
            f"freier Platz auf Datenpartition: {st.free // 2**30} GB",
            st.free > 10 * 2**30,
            "unter 10 GB",
        )
    h = shutil.disk_usage(os.path.expanduser("~"))
    chk(f"freier Platz im Home: {h.free // 2**30} GB", h.free > 5 * 2**30, "unter 5 GB")
    # AP6: Die Belegung von /dev/shm je Projekt sichtbar machen, damit ein
    # Leck auffällt, bevor die Partition vollläuft.
    try:
        import vibe_sandbox  # noqa: PLC0415

        limit = vibe_sandbox.SANDBOX_STATE_MAX_BYTES
    except ImportError:
        limit = 512 * 1024 * 1024
    for project_name in projects():
        try:
            usage = sandbox_status(project_name).get("state_bytes", 0)
        except Exception as error:  # noqa: BLE001 - Doctor bleibt lesbar
            chk("Sandbox-Zustand " + project_name, False, str(error))
            continue
        chk(
            "Sandbox-Zustand " + project_name + ": " + _human_size(usage),
            usage <= limit,
            ("über " + _human_size(limit) + "; vibe sandbox prune")
            if usage > limit
            else "",
            warn=usage > limit,
        )
    return r


def cmd_doctor():
    release = vibe_paths.release_info(get_paths())
    origin = {"installation": "Installation", "quelle": "Quelle"}.get(
        release["origin"], "unbekannt"
    )
    print(col("b", "Umgebung"))
    print(
        "  Release: Version "
        + release["version"]
        + (" · Commit " + release["commit"] if release["commit"] else "")
        + " · "
        + origin
    )
    for label, ok, hint in doctor_checks():
        if ok and hint:
            print(f"  {col('y','HINW')} {label} -> {hint}")
        else:
            print(
                f"  {col('g','OK  ') if ok else col('r','FEHL')} {label}"
                + (f"  -> {hint}" if not ok and hint else "")
            )


def cmd_mcp(action="list", name=None, scope="global", backup=None):
    import vibe_mcp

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
    runtime = runtime or get_paths().runtime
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
    get_paths()
    text_parts, options = [], []
    project, wait_id = None, None
    timeout, free_text = ASK_DEFAULT_TIMEOUT, True
    runtime = vibe_core.LOGS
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
    get_paths()
    qid, option, text, by = None, None, None, "cli"
    runtime = vibe_core.LOGS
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
    get_paths()
    action, project, given = "status", None, False
    runtime = vibe_core.LOGS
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
    get_paths()
    items = vibe_questions.open_questions(vibe_core.LOGS)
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
    get_paths()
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
                        if os.path.exists(os.path.join(vibe_core.AGENTS_DIR, n + ".md"))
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


def main():
    get_paths()
    if not in_container() and not os.environ.get("VIBE_NO_CONTAINER") and shutil.which("distrobox"):
        os.execvp(
            "distrobox",
            ["distrobox", "enter", vibe_core.CONTAINER, "--", "python3", os.path.realpath(__file__)]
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
            "doctor": lambda: cmd_doctor(),
        }
        table[c]()
    except (KeyError, IndexError):
        print(vibe_core.__doc__)
