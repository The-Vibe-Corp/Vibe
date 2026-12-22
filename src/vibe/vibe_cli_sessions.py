"""Sessions-CLI: Parser, Renderer und Handler (GH-184).

Das Modul kennt den Laufstart nur als übergebenen Aufruf (``start_run``) und
importiert deshalb weder ``vibe_cli`` noch den Einstiegspunkt.
"""

import os
import sys
from dataclasses import dataclass

from vibe import vibe_harness, vibe_paths, vibe_runs, vibe_tickets
from vibe.vibe_projects import ppath
from vibe.vibe_tmux import run_registry, tmux_has

SESSIONS_USAGE = (
    "vibe sessions [list] [--limit N] [--project NAME] [suchtext]\n"
    "       vibe sessions limit [N]\n"
    "       vibe sessions resume <projekt> (--session ID | --last | --aborted)\n"
    "       vibe sessions attach <projekt> <paket> <session>\n"
    "       vibe sessions for-package <projekt> <paket>\n"
    "       vibe sessions finish-package <projekt> <paket>\n"
    "       vibe sessions migrate <projekt>"
)

SESSIONS_ACTIONS = (
    "list",
    "limit",
    "resume",
    "attach",
    "for-package",
    "finish-package",
    "migrate",
)


@dataclass
class SessionsCommand:
    """Geparster Aufruf von ``vibe sessions``."""

    action: str
    rest: list


def parse_sessions_command(args):
    """Trennt Aktion und Rest und validiert die Aktion."""
    args = list(args or [])
    if args and args[0] == "list":
        action, rest = "list", list(args[1:])
    elif args and not str(args[0]).startswith("-"):
        action, rest = args[0], list(args[1:])
    else:
        action, rest = "list", list(args)
    if action not in SESSIONS_ACTIONS:
        raise ValueError(SESSIONS_USAGE)
    return SessionsCommand(action=action, rest=rest)


def parse_sessions_list(rest):
    """Liest ``--limit``/``--project`` und den freien Suchtext."""
    limit = None
    project = None
    search = []
    position = 0
    while position < len(rest):
        value = rest[position]
        if value in ("--limit", "--project"):
            position += 1
            if position >= len(rest):
                raise ValueError(f"{value} braucht einen Wert")
            if value == "--project":
                # AP19/Review M1: --project ist ein Projektname aus der
                # Projektkarte, kein Pfad relativ zum aktuellen Verzeichnis.
                # ppath meldet einen unbekannten Namen klar und bricht ab.
                project = ppath(rest[position])
            else:
                try:
                    limit = int(rest[position])
                except ValueError:
                    raise ValueError(f"Ungültiges Session-Limit: {rest[position]!r}")
        elif str(value).startswith("-"):
            raise ValueError(f"Unbekannte Option für vibe sessions: {value}")
        else:
            search.append(str(value))
        position += 1
    return limit, project, search


def render_session_rows(entries):
    """Zeilen der Sessionliste: Kennung, Zustandslabel, Agent, Projekt.

    Angezeigt wird das effektive Zustandslabel; fehlt es (ältere
    State-Dateien), dient das rohe ``state_label`` als Rückfall.
    """
    return [
        f"{entry['session']}  "
        f"{entry.get('effective_state_label') or entry['state_label']}  "
        f"{entry.get('agent') or '?'}  "
        f"{entry.get('name') or entry.get('project') or '?'}"
        for entry in entries
    ]


def render_limit(value):
    """Zeile des aktuellen Standardlimits."""
    return f"Standardlimit für Sessions: {value}"


def render_migrated(adopted, skipped):
    """Ergebnis der Übernahme von Altsessions in das Paketregister."""
    lines = ["Übernommen: " + session for session in adopted]
    lines.extend("Nicht übernommen (mehrdeutig oder fremd): " + session for session in skipped)
    lines.append(f"Migration: {len(adopted)} übernommen, {len(skipped)} nicht übernommen.")
    return lines


def render_attach(package_id, session, sessions):
    """Bestätigung und aktive Sessionliste nach ``attach``."""
    lines = ["Session " + session + " ist Paket " + package_id + " zugeordnet."]
    lines.extend(sessions)
    return lines


def render_package_sessions(package_id, sessions):
    """Sessionliste eines Pakets; leer wird ausdrücklich gemeldet."""
    if not sessions:
        return ["Keine Sessions für Paket " + package_id + "."]
    return list(sessions)


def render_finish_package(package_id, sessions):
    """Meldung nach dem Abschluss eines Pakets."""
    return [
        "Paket " + package_id + " abgeschlossen; " + str(len(sessions)) + " Session(s) bereinigt."
    ]


def _handle_sessions_packages(action, rest, out):
    expected = 3 if action == "attach" else 2
    if len(rest) != expected:
        raise ValueError(SESSIONS_USAGE)
    name, package_id = rest[0], rest[1]
    project = ppath(name)
    if action == "attach":
        # Die CLI setzt die aktive Session des Pakets: eine frühere
        # Zuordnung wird erst nach vollständiger Prüfung durch die neue
        # ersetzt. Der Stream-Filter nutzt dagegen attach_session direkt
        # und sammelt mehrere.
        sessions = vibe_tickets.replace_sessions(project, package_id, rest[2])
        lines = render_attach(package_id, rest[2], sessions)
    elif action == "for-package":
        sessions = vibe_tickets.sessions_of(
            vibe_tickets.find(vibe_tickets.load(project), package_id) or {}
        )
        lines = render_package_sessions(package_id, sessions)
    else:
        sessions = vibe_runs.finish_package(project, package_id, vibe_paths.current().runtime)
        lines = render_finish_package(package_id, sessions)
    for line in lines:
        print(line, file=out)


def _handle_sessions_migrate(rest, out):
    if len(rest) != 1:
        raise ValueError(SESSIONS_USAGE)
    project = ppath(rest[0])
    adopted, skipped = vibe_runs.migrate_project_sessions(project, vibe_paths.current().runtime)
    for line in render_migrated(adopted, skipped):
        print(line, file=out)


def _handle_sessions_limit(rest, out):
    if len(rest) > 1:
        raise ValueError("vibe sessions limit [N]")
    registry = vibe_runs.SessionRegistry(vibe_paths.current().runtime)
    if not rest:
        print(render_limit(registry.limit()), file=out)
        return
    try:
        value = int(rest[0])
    except ValueError:
        raise ValueError(
            f"Ungültiges Session-Limit: {rest[0]!r} (erlaubt: 1..{vibe_runs.SESSION_LIMIT_MAX})"
        )
    registry.set_limit(value)
    print(render_limit(registry.limit()), file=out)


def _resume_entry(name, project, options):
    """Ermittelt den Session-Eintrag für ``--session``/``--last``/``--aborted``."""
    if "--session" in options:
        position = options.index("--session")
        if position + 1 >= len(options):
            raise ValueError("--session braucht eine Session-Kennung")
        session_id = options[position + 1]
        entry = vibe_runs.SessionRegistry(vibe_paths.current().runtime).get(session_id)
        if not entry or os.path.realpath(str(entry.get("project") or "")) != os.path.realpath(
            project
        ):
            raise ValueError(f"Session '{session_id}' ist für Projekt '{name}' nicht im Register.")
        return session_id, entry
    if "--last" in options or "--aborted" in options:
        candidates = vibe_runs.session_overview(
            vibe_paths.current().runtime, project=project, limit=vibe_runs.SESSION_LIMIT_MAX
        )
        if "--aborted" in options:
            candidates = [item for item in candidates if item.get("state") == "aborted"]
            label = "abgebrochene"
        else:
            label = "jüngste"
        if not candidates:
            raise ValueError(f"Keine {label} Session für Projekt '{name}' im Register.")
        return candidates[0]["session"], candidates[0]
    raise ValueError("--session, --last oder --aborted angeben")


def _handle_sessions_resume(rest, out, start_run):
    if not rest:
        raise ValueError(SESSIONS_USAGE)
    name = rest[0]
    project = ppath(name)
    options = rest[1:]
    session_id, entry = _resume_entry(name, project, options)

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
        raise ValueError(
            f"Für Projekt '{name}' läuft bereits ein Lauf; "
            "Fortsetzen ist erst nach Stoppen möglich."
        )
    try:
        selected = vibe_harness.read_selection(vibe_paths.current().state)
    except vibe_harness.HarnessError:
        selected = "opencode"
    if not vibe_harness.supports(selected, "continue"):
        raise ValueError(
            "Fortsetzen ist bei Pi nicht möglich: Pi läuft im "
            "Print-Modus (--no-session) ohne fortsetzbare Session."
        )
    # AP4 (T-W1): Worktree-Anhang der Session als Resume-Hinweis an den
    # Läufer weiterreichen; continue_session bleibt die AP14-Mechanik.
    resume_package = str(entry.get("package_id") or "") if entry else ""
    resume_worktree = str(entry.get("worktree_path") or "") if entry else ""
    resume_branch = str(entry.get("branch") or "") if entry else ""
    start_run(
        name,
        continue_session=session_id,
        resume_package=resume_package or None,
        resume_worktree=resume_worktree or None,
        resume_branch=resume_branch or None,
    )


def _handle_sessions_list(rest, out):
    limit, project, search = parse_sessions_list(rest)
    entries = vibe_runs.session_overview(
        vibe_paths.current().runtime, project=project, limit=limit, text=" ".join(search) or None
    )
    if not entries:
        print("Keine Sessions im Register.", file=out)
        return
    for line in render_session_rows(entries):
        print(line, file=out)


def handle_sessions(command, out, start_run):
    """Führt eine Sessions-Aktion aus; Fehler gelten als ``ValueError``."""
    action = command.action
    rest = command.rest
    if action in ("attach", "for-package", "finish-package"):
        _handle_sessions_packages(action, rest, out)
        return
    if action == "migrate":
        _handle_sessions_migrate(rest, out)
        return
    if action == "limit":
        _handle_sessions_limit(rest, out)
        return
    if action == "resume":
        _handle_sessions_resume(rest, out, start_run)
        return
    _handle_sessions_list(rest, out)


def cmd_sessions(args, out=None, start_run=None):
    """AP19: Sessions auflisten, Standardlimit pflegen, eine Session fortsetzen.

    Jede Ablehnung bricht mit einer verständlichen Meldung ab, bevor ein Lauf
    gestartet wird. Die eigentliche Fortsetzung läuft über den übergebenen
    ``start_run`` (in der CLI ``cmd_run``).
    """
    vibe_paths.current()
    try:
        command = parse_sessions_command(args)
    except ValueError as error:
        sys.exit(str(error))
    out = out or sys.stdout
    try:
        handle_sessions(command, out, start_run)
    except ValueError as error:
        sys.exit(str(error))
