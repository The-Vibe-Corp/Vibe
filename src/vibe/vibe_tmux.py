"""tmux-Sitzungen, Läufe und Laufzeitpfade.

Die Funktionen beziehen ihren Zustand direkt aus ``vibe_projects``,
``vibe_git``, ``vibe_github`` und ``vibe_services``.
"""

import os
import shlex

from vibe import vibe_demo, vibe_github, vibe_packages, vibe_paths, vibe_runs
from vibe.vibe_git import run
from vibe.vibe_github import github_env_path
from vibe.vibe_projects import _real, _write_text_atomic, ppath, project_map, safe
from vibe.vibe_services import profile_session

MANAGED_VAR = "VIBE_MANAGED"


def _worktree_branch_held(project, branch):
    """True, wenn ``branch`` noch in einer Arbeitskopie ausgecheckt ist."""
    rc, out = vibe_github.git(project, "worktree", "list", "--porcelain")
    if rc != 0:
        return False
    for line in out.splitlines():
        if line.startswith("branch "):
            name = line[len("branch ") :].strip()
            if name.startswith("refs/heads/"):
                name = name[len("refs/heads/") :]
            if name == branch:
                return True
    return False


def child_exports(paths=None):
    """Exportiert die aufgelösten Pfade für tmux-Kindprozesse.

    ``paths`` erlaubt ein erneut aufgelöstes Paths-Objekt (AP13: Der
    Dashboard-Start berücksichtigt ui.json im Zustandsordner; die effektiv
    geltenden Werte werden dem Kind übergeben). Ohne Übergabe gelten die
    beim ersten Bedarf aufgelösten Pfade. Schlüssel sind feste Konstanten, Werte
    werden mit ``shlex.quote`` als ein Argument geschützt. Pfade mit
    Leerzeichen bleiben dadurch unverändert.
    """
    return " ".join(
        f"export {key}={shlex.quote(value)};"
        for key, value in (paths or vibe_paths.current()).child_env().items()
    )


def logpath(name, kind="run"):
    vibe_paths.current()
    if kind == "run" and vibe_demo.is_demo_project(name):
        return vibe_demo.run_log_path()
    return os.path.join(
        vibe_paths.current().runtime,
        run_key(name) + (".verify.log" if kind == "verify" else ".log"),
    )


def package_close(name, pid):
    """Zweite Abschlussphase eines PR-only-Pakets (AP4, T-G1).

    Findet den registrierten Worktree, prüft den gemergten Merge-Request
    (REST), holt den Integrationsbranch per fetch --prune + ff-only auf die
    Fernspitze, übernimmt den Nachweis aus dem Worktree, entfernt
    Worktree/Branch/Registry und vergisst die Sessions. Liefert
    ``(ok, message)`` und wirft niemals.
    """
    vibe_paths.current()
    pid = str(pid or "").strip()
    if not pid:
        return False, "Paket-Kennung fehlt."
    project = ppath(name)
    registry = vibe_runs.WorktreeRegistry(vibe_paths.current().runtime)
    entry = registry.get(project, pid)
    if not entry:
        return False, (
            "Kein registrierter Worktree für " + pid + "; Paket nicht im PR-only-Abschluss."
        )
    branch = str(entry.get("branch") or "").strip()
    path = str(entry.get("path") or "").strip()
    config = vibe_github.read_config(github_env_path(name))
    if not config["enabled"]:
        return False, (
            "GitHub ist für dieses Projekt nicht aktiv; "
            "Paket-Abschluss nur mit aktiver Verknüpfung."
        )
    if not config["repo"]:
        return False, "Kein Repository verknüpft (GITHUB_REPO fehlt)."
    if not any(remote["name"] == "origin" for remote in vibe_github.remotes(project)):
        return False, "Kein Remote origin: Paket-Abschluss verweigert."
    pr = vibe_github.merged_pull_request(project, branch)
    if not pr.get("found") or not pr.get("merged"):
        url = str(pr.get("url") or "")
        return False, (
            "Merge-Request für "
            + branch
            + " ist noch nicht gemergt"
            + ((" (" + url + ")") if url else "")
            + "; keine Änderungen vorgenommen."
        )
    performed, ok, message = vibe_github.pull_integration(project)
    if not ok:
        return False, "Integrationsbranch nicht aktualisierbar: " + message
    changed, sync_message = vibe_packages.sync_ticket(project, path, pid, require_commit=False)
    if not changed:
        return False, "Nachweis nicht übernehmbar: " + sync_message
    # GH-99: Erfolgreicher Abschluss spült zuerst die Kosten, dann werden die
    # Paket-Sessions bereinigt und vergessen. Scheitert das Spülen, bleibt
    # alles erhalten.
    try:
        vibe_runs.finish_package(project, pid, vibe_paths.current().runtime)
    except (OSError, ValueError) as error:
        return False, "Kosten/Sessions nicht abschließbar: " + str(error)
    # Cleanup: Arbeitskopie, Branch (ggf. -D nach Squash-Merge), Registry,
    # Sessions. Reihenfolge wie T-G4: erst Worktree, dann Branch-Prüfung.
    vibe_github.git(project, "worktree", "remove", "--force", path)
    if not _worktree_branch_held(project, branch):
        rc, _ = vibe_github.git(project, "branch", "-d", branch)
        if rc != 0:
            # Nach verifiziertem Squash-Merge erzeugt GitHub einen neuen Commit
            # ohne Abstammung; -d scheitert dann zu Recht und -D ist erlaubt.
            vibe_github.git(project, "branch", "-D", branch)
    registry.unregister(project, pid)
    vibe_runs.SessionRegistry(vibe_paths.current().runtime).forget_worktree(path)
    return True, (
        "Paket "
        + pid
        + " geschlossen (Branch "
        + branch
        + ", Merge-Request "
        + str(pr.get("url") or "")
        + "); "
        "der nächste Lauf wählt das nächste Paket."
    )


def pause_after_active(name):
    return os.path.exists(pause_after_path(name))


def pause_after_cancel(name):
    fp = pause_after_path(name)
    try:
        if not os.path.exists(fp):
            return False
        os.remove(fp)
        return True
    except OSError as error:
        raise ValueError("Pause-Anforderung nicht aufhebbar: " + str(error))


def pause_after_path(name):
    """Markierung im Laufzeitordner; sie gilt für genau einen Lauf."""
    vibe_paths.current()
    return os.path.join(vibe_paths.current().runtime, run_key(name) + ".pause-after")


def pause_after_request(name):
    """Fordert an, nach dem laufenden Arbeitspaket kein neues zu starten."""
    vibe_paths.current()
    os.makedirs(vibe_paths.current().runtime, exist_ok=True)
    try:
        _write_text_atomic(pause_after_path(name), "Pause nach dem aktuellen Arbeitspaket\n")
    except OSError as error:
        raise ValueError("Pause-Anforderung nicht speicherbar: " + str(error))


def run_key(name):
    """Eindeutiger Laufschlüssel je Projekt (Logs, tmux-Sitzung, Pause, Register).

    Zwei Projekte dürfen nach dem Normalisieren nicht denselben Schlüssel
    erhalten: Sobald ein Name Zeichen enthält, die ``safe`` ersetzt, oder ein
    anderer Projektname auf denselben normalisierten Namen zeigt, kommt ein
    Fingerabdruck des Projektpfads hinzu. Eindeutige, unveränderte Namen
    behalten ihren Namen, damit bestehende Logs und Sitzungen weiter passen.
    """
    base = safe(name)
    mapping = project_map()
    others = [other for other in mapping if other != name and safe(other) == base]
    # "ui" und "server" sind bereits die Sitzungen des Dashboards und des
    # opencode-Servers. Ein gleichnamiges Projekt darf sie nicht übernehmen.
    if base in ("ui", "server"):
        return f"{base}-{vibe_runs.digest(mapping.get(name) or name)}"
    if base == name and not others:
        return base
    return f"{base}-{vibe_runs.digest(mapping.get(name) or name)}"


def run_registry():
    """Register aller Läufe im Laufzeitordner (siehe src/vibe/vibe_runs.py)."""
    vibe_paths.current()
    return vibe_runs.RunRegistry(vibe_paths.current().runtime)


def run_socket(session):
    """Eigener tmux-Server je Agentenlauf (V-026).

    Der Socket-Name ist der Sitzungsname. Ein fremdes ``tmux kill-server`` auf
    dem Standard-Server beendet damit weder Dashboard noch laufende Läufe.
    Dashboard und opencode-Server bleiben auf dem Standard-Server.
    """
    return session


def run_state(name):
    """Zustand des jüngsten Laufs eines Projekts.

    ``running`` bedeutet: Das Register kennt einen laufenden Lauf **und** seine
    tmux-Sitzung existiert. Ein beendeter Prozess erscheint als ``ended`` und
    wird nicht mehr als laufend gemeldet.

    Zugeordnet wird ausschließlich über den Projektpfad, nicht über den
    Laufschlüssel: Ein Eintrag eines anderen Projekts darf nie als Lauf dieses
    Projekts erscheinen, auch wenn der Schlüssel gleich lautet.
    """
    project = _real(ppath(name))
    registry = run_registry()
    record = registry.latest(project=project)
    if not record and vibe_demo.is_demo_project(name):
        # GH-295: Die Demo hat keinen echten Lauf. Ein fertiger Beispiel-Lauf
        # aus dem Demo-Projekt ersetzt Register und tmux-Abfrage vollständig.
        demo_run = vibe_demo.run_record()
        if demo_run:
            log = vibe_demo.run_log_path()
            return {
                "run_id": demo_run.get("id"),
                "state": "finished",
                "running": False,
                "started": True,
                "agent": "",
                "session": demo_run.get("session") or "",
                "log": log,
                "verify_log": log,
                "exit_code": demo_run.get("exit_code", 0),
                "error_class": "",
                "error_detail": "",
                "note": demo_run.get("note", ""),
            }
    live = tmux_has_session(name)
    if record:
        state = record.get("state") or "running"
        if state in vibe_runs.LIVE_STATES and not live:
            state = "ended"
        elif state in vibe_runs.LIVE_STATES:
            state = "running"
    else:
        state = "running" if live else "idle"
    return {
        "run_id": (record or {}).get("id"),
        "state": state,
        "running": state == "running",
        "started": bool(record),
        "agent": (record or {}).get("agent", ""),
        "session": (record or {}).get("session") or sess(name),
        "log": (record or {}).get("log") or logpath(name),
        "verify_log": (record or {}).get("verify_log") or logpath(name, "verify"),
        "exit_code": (record or {}).get("exit_code"),
        # ON-6 (GH-294): Stabile Fehlerklasse, -detail und Klartext-Hinweis
        # für die Fehlerkarte; ohne Registereintrag bleiben alle leer.
        "error_class": (record or {}).get("error_class", ""),
        "error_detail": (record or {}).get("error_detail", ""),
        "note": (record or {}).get("note", ""),
    }


def sess(name):
    return profile_session("vibe-" + run_key(name))


def session_marker(session, own_socket=False):
    """Markierung einer tmux-Sitzung: run, ui, server oder fremd.

    ``VIBE_MANAGED`` wird beim Anlegen der Sitzung gesetzt. Fehlt die
    Variable, ist die Sitzung fremd; ein leerer Erfolg (z. B. eine Attrappe
    ohne Umgebungsauskunft) bleibt ``unbekannt`` und wird nie als Nachweis
    für eine fremde Sitzung verwendet.
    """
    rc, out = run(
        tmux_argv(session, "show-environment", "-t", session, MANAGED_VAR, own_socket=own_socket)
    )
    if rc == 0:
        line = out.strip().splitlines()[-1] if out.strip() else ""
        prefix = MANAGED_VAR + "="
        if line.startswith(prefix):
            return line[len(prefix) :].strip() or "unbekannt"
        return "unbekannt"
    if "unknown variable" in out.lower():
        return "unmanaged"
    return "unbekannt"


def session_owned(session, kind, own_socket=False):
    return session_marker(session, own_socket=own_socket) == kind


def tmux_argv(session, *arguments, own_socket=False):
    """tmux-Aufruf als Argumentliste; Laufsitzungen auf ihrem eigenen Server."""
    argv = ["tmux"]
    if own_socket and session:
        argv += ["-L", run_socket(session)]
    return argv + list(arguments)


def tmux_has_session(name):
    """Laufsitzung auf ihrem eigenen tmux-Server (V-026)."""
    session = sess(name)
    return run(tmux_argv(session, "has-session", "-t", session, own_socket=True))[0] == 0


def tmux_session_exists(session):
    """Prüft eine bereits aufgelöste Sitzung (nicht den Projektnamen)."""
    return tmux_session_state(session) is True


def tmux_session_state(session, own_socket=False):
    """Prüft eine bereits aufgelöste Sitzung: True, False oder None.

    ``True`` bedeutet vorhanden, ``False`` sicher nicht vorhanden (tmux
    antwortet regulär mit Exit 1). Fehlt tmux oder endet die Abfrage anders
    (nicht ausführbar, Zeitüberschreitung, unerwarteter Fehlercode), ist das
    Ergebnis ``None``: nicht prüfbar. Aufrufer dürfen ``None`` nie als
    "Sitzung fehlt" behandeln. ``own_socket`` prüft eine Laufsitzung auf
    ihrem eigenen tmux-Server.
    """
    if not session:
        return None
    code = run(tmux_argv(session, "has-session", "-t", session, own_socket=own_socket))[0]
    if code == 0:
        return True
    if code == 1:
        return False
    return None


tmux_has = tmux_has_session
