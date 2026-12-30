#!/usr/bin/env python3
"""vibe_services — gemeinsame Fachdienste für CLI und Dashboard (V-019).

Die Weboberfläche enthält keine eigene Fachlogik mehr. Sie liest Ansichten
über die Funktionen dieses Moduls und ruft schreibende Kommando-Funktionen der
CLI direkt auf. Damit gilt für beide Zugänge derselbe Code.

Der wichtige Unterschied zu einem globalen ``redirect_stdout``: Jeder Aufruf
erhält mit :func:`capture` einen eigenen Ausgabestrom. Parallele Anfragen im
``ThreadingHTTPServer`` können ihre Ausgabe deshalb nicht vermischen.

Die Ansichtsfunktionen bekommen das geladene CLI-Modul als erstes Argument.
So bleibt dieses Modul frei von einem zweiten, konkurrierenden Import des
CLI-Moduls und lässt sich mit einem Ersatzmodul testen.
"""

import base64
import io
import json
import os
import re
import secrets
import socket
import subprocess
import sys
import threading
import time

from vibe import (
    opencode_client,
    vibe_agents,
    vibe_autonomous,
    vibe_demo,
    vibe_git,
    vibe_github,
    vibe_guide,
    vibe_harness,
    vibe_models,
    vibe_packages,
    vibe_paths,
    vibe_results,
    vibe_runs,
    vibe_teams,
    vibe_tickets,
    vibe_verify_scripts,
)

ANSI = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]")

# AP6-B1/B3: Die Weboberfläche pollt die Projektliste alle 5 s. Git-Status wird
# pro Projekt kurz gecacht und mit einem kurzen Timeout gelesen, statt bei
# jedem Poll drei synchrone Git-Prozesse mit dem 60-s-CLI-Limit zu starten.
GIT_UI_TIMEOUT = 8
GIT_STATUS_TTL = 2.0

# Schlüssel ist der Projektname; der Wert ist (Ablaufzeit, git_info-Tuple).
_git_info_cache: dict = {}
# Je Projekt ein Lock für den Kaltaufbau; das globale Lock schützt die
# Nachschlagetabellen selbst.
_git_info_locks: dict = {}
_git_info_refreshing: set = set()
_git_info_global_lock = threading.Lock()


def strip_ansi(text):
    """Entfernt Farbsteuerzeichen aus protokollierter Ausgabe."""
    return ANSI.sub("", str(text))


def capture(fn, *args, **kwargs):
    """Ruft eine CLI-Funktion mit eigenem Ausgabestrom auf.

    ``fn`` muss einen Parameter ``out`` akzeptieren. Der Rückgabewert entspricht
    dem bisherigen Verhalten des Dashboards: ``(True, Ausgabe)`` bei Erfolg,
    ``(False, Meldung)`` bei ``SystemExit`` oder einer Ausnahme. Der globale
    ``sys.stdout`` wird dabei weder gelesen noch ersetzt und bleibt für andere
    Threads unverändert.
    """
    buffer = io.StringIO()
    try:
        fn(*args, out=buffer, **kwargs)
        return True, strip_ansi(buffer.getvalue()).strip()
    except SystemExit as error:
        code = error.code
        if code in (None, 0):
            return True, strip_ansi(buffer.getvalue()).strip()
        message = str(code)
        if not message or message == "None":
            message = strip_ansi(buffer.getvalue()).strip()
        return False, strip_ansi(message).strip()
    except Exception as error:  # noqa: BLE001; pylint: disable=broad-exception-caught
        # Wie bisher: Ausnahmen werden als Meldungstext zurückgegeben; der
        # aufrufende Thread endet also nicht abstürzend.
        return False, str(error)


def tail(path, n=120):
    """Letzte Zeilen einer Protokolldatei ohne Steuerzeichen."""
    if not os.path.exists(path):
        return []
    with open(path, "rb") as handle:
        data = handle.read()[-60000:]
    return strip_ansi(data.decode("utf-8", "replace")).splitlines()[-n:]


# ON-6 (GH-294): Die Fehlerkarte zeigt die Originalmeldung aus dem Laufprotokoll
# im Detailbereich. Begrenzt auf die letzten Zeilen und eine feste Zeichenzahl,
# damit die Antwort klein bleibt.
RUN_LOG_TAIL_LINES = 40
RUN_LOG_TAIL_LIMIT = 8000


def run_log_tail(path, lines=RUN_LOG_TAIL_LINES, limit=RUN_LOG_TAIL_LIMIT):
    """Letzte Protokollzeilen eines Laufs als Text für die Fehlerkarte.

    Die Datei ist Rohmeldung ohne Auswertung; die Oberfläche bereinigt die
    Anzeige. Eine unlesbare Datei ergibt einen leeren Text statt eines Fehlers.
    """
    try:
        text = "\n".join(tail(path, lines))
    except OSError:
        return ""
    return text[-limit:] if limit and len(text) > limit else text


def _git_info_lock(name):
    """Liefert das projektspezifische Lock für den Kaltaufbau."""
    with _git_info_global_lock:
        lock = _git_info_locks.get(name)
        if lock is None:
            lock = threading.Lock()
            _git_info_locks[name] = lock
        return lock


def _start_git_info_refresh(vibe, name):
    """Startet höchstens einen Hintergrund-Refresh je Projekt."""
    with _git_info_global_lock:
        if name in _git_info_refreshing:
            return
        _git_info_refreshing.add(name)
    thread = threading.Thread(
        target=_refresh_git_info,
        args=(vibe, name),
        name="vibe-git-info-" + str(name),
        daemon=True,
    )
    thread.start()


def _refresh_git_info(vibe, name):
    """Aktualisiert einen abgelaufenen Eintrag außerhalb des Handlers.

    Fehler werden bewusst geschluckt: Ein langsames oder defektes Projekt darf
    den Poll nicht abbrechen. Statt sofort erneut zu versuchen, wird der
    bisherige Wert mit verlängerter Frist weiter ausgeliefert.
    """
    try:
        info = vibe.git_info(name, timeout=GIT_UI_TIMEOUT)
    except Exception:  # noqa: BLE001; pylint: disable=broad-exception-caught
        with _git_info_global_lock:
            _git_info_refreshing.discard(name)
            cached = _git_info_cache.get(name)
            if cached is not None:
                # Mindestens 1 s Pause, damit ein dauerhaft fehlschlagender
                # Refresh nicht bei jedem Poll einen neuen Thread startet.
                backoff = max(GIT_STATUS_TTL, 1.0)
                _git_info_cache[name] = (time.monotonic() + backoff, cached[1])
        return
    with _git_info_global_lock:
        _git_info_cache[name] = (time.monotonic() + GIT_STATUS_TTL, info)
        _git_info_refreshing.discard(name)


def git_info_snapshot(vibe, name):
    """Gecachter Git-Status eines Projekts für die Weboberfläche.

    Der Cache ist nach Projektname geschlüsselt und ``GIT_STATUS_TTL`` Sekunden
    gültig. Ein abgelaufener Wert wird sofort zurückgegeben; genau ein
    Hintergrund-Thread aktualisiert ihn (stale-while-revalidate). Parallele
    Kaltaufrufe teilen sich über das Projekt-Lock eine Berechnung.
    """
    with _git_info_global_lock:
        cached = _git_info_cache.get(name)
    if cached is not None:
        expires, info = cached
        if time.monotonic() < expires:
            return info
        _start_git_info_refresh(vibe, name)
        return info
    with _git_info_lock(name):
        # Ein paralleler Aufrufer kann den Wert inzwischen aufgebaut haben.
        with _git_info_global_lock:
            cached = _git_info_cache.get(name)
        if cached is not None:
            expires, info = cached
            if time.monotonic() < expires:
                return info
            _start_git_info_refresh(vibe, name)
            return info
        info = vibe.git_info(name, timeout=GIT_UI_TIMEOUT)
        with _git_info_global_lock:
            _git_info_cache[name] = (time.monotonic() + GIT_STATUS_TTL, info)
        return info


def reset_git_info_cache():
    """Test-Hook: leert Cache, Locks und Refresh-Marker."""
    with _git_info_global_lock:
        _git_info_cache.clear()
        _git_info_locks.clear()
        _git_info_refreshing.clear()


def project_row(vibe, name):
    """Kurzansicht eines Projekts für Liste und Detailkopf."""
    branch, dirty, commit = git_info_snapshot(vibe, name)
    items = vibe.open_items(name)
    state = vibe.run_state(name)
    return {
        "name": name,
        "type": vibe.ptype(name),
        "branch": branch,
        "dirty": dirty,
        "last": vibe_git.format_commit(commit),
        "last_commit": commit,
        "open": len(items),
        "path": vibe.ppath(name),
        "running": state["running"],
        "run": state,
        "init": vibe.is_init(name),
        "log": os.path.exists(vibe.logpath(name)),
        "pause_after": vibe.pause_after_active(name),
    }


def project_detail(vibe, paths, name):
    """Vollständige Projektansicht für das Dashboard."""
    data = project_row(vibe, name)
    data["items"] = [{"id": i, "title": t, "state": s} for i, t, s in vibe.open_items(name)]
    data["feedback"] = vibe.feedback_items(name)
    data["tickets"] = vibe.ticket_items(name)
    data["tail"] = tail(vibe.logpath(name), 80)
    try:
        data["verify_cmd"] = bool(vibe.verify_command(name, "quick"))
    except ValueError:
        data["verify_cmd"] = False
    data["env"] = vibe.penv(name)
    # GH-272: Prüf-Makros und die Warnung der Abschlussschranke in einer
    # gemeinsamen Ansicht; ein defekter Zustand darf das Dashboard nicht
    # abbrechen, deshalb bleibt der Fehler als Text in der Ansicht.
    try:
        data["verify_scripts"] = vibe_verify_scripts.view(vibe.ppath(name))
    except Exception as error:  # noqa: BLE001; pylint: disable=broad-exception-caught
        data["verify_scripts"] = {
            "detected_type": "",
            "detected_marker": None,
            "detected_source": "unknown",
            "defaults": {"quick": "", "package": "", "full": "", "tests": ""},
            "scripts": {},
            "package_ok": False,
            "tests_ok": False,
            "warning": True,
            "error": str(error),
        }
    # GH-226: Die Teamauswahl gehört zur Projektansicht; sie wird defensiv
    # ergänzt, damit ein defekter Agentenzustand das Dashboard nicht abbricht.
    data["team"] = vibe_teams.DEFAULT_TEAM
    data["team_per_workpackage"] = False
    data["teams"] = [vibe_teams.DEFAULT_TEAM]
    try:
        settings = vibe_agents.project_team_settings(name)
        data["team"] = settings["team"]
        data["team_per_workpackage"] = settings["per_workpackage"]
    except Exception as error:  # noqa: BLE001; pylint: disable=broad-exception-caught
        data["team_error"] = str(error)
    try:
        data["teams"] = [
            team["name"] for team in vibe_teams.list_teams(vibe_paths.current().state, [], "")
        ]
    except Exception as error:  # noqa: BLE001; pylint: disable=broad-exception-caught
        data["teams_error"] = str(error)
    try:
        data["write_dirs"] = vibe.write_dirs(name)
        data["write_dirs_error"] = None
    except ValueError as error:
        data["write_dirs"] = []
        data["write_dirs_error"] = str(error)
    data["write_dirs_default"] = vibe.write_dirs_default(name)
    data["write_dirs_custom"] = vibe.write_dirs_custom(name)
    try:
        data["sandbox"] = vibe.sandbox_status(name)
    except Exception as error:  # noqa: BLE001; pylint: disable=broad-exception-caught
        # Bewusstes Abfangen: Die Dashboard-Ansicht zeigt den Fehler im Zustand
        # und bleibt sonst nutzbar, statt das Dashboard ganz abzubrechen.
        data["sandbox"] = {
            "enabled": False,
            "tools": [],
            "write_dirs": [],
            "tool_caches": [],
            "missing_tools": [],
            "bwrap": "",
            "state_dir": "",
            "error": str(error),
        }
    try:
        data["autonomous"] = vibe_autonomous.is_enabled(paths.runtime, name)
    except ValueError:
        data["autonomous"] = False
    try:
        # Die Projektansicht darf nie auf ein Git-Remote warten. Fernstatus
        # (ahead/behind) kommt hier ausschließlich aus lokalen Referenzen;
        # bewusste Netzaktionen laufen über die GitHub-Aktionen.
        # AP15: Das Credential (scrypt-Ableitung) wird je Anfrage genau
        # einmal gelöst und an beide Durchgänge weitergereicht; bewusst
        # kein Cache über Anfragen hinweg.
        project_path = vibe.ppath(name)
        credential = vibe_github.credential_for_git(project_path)
        data["github"] = vibe_github.status(project_path, remote=False, token=credential)
        data["github"]["branches"] = vibe_github.branches(
            project_path, remote=False, token=credential
        )
    except Exception as error:  # noqa: BLE001; pylint: disable=broad-exception-caught
        # Bewusste Entschärfung: Die Ansicht degradiert, das Dashboard bleibt
        # nutzbar; Git-Fehler tragen den Klartext im Feld "error".
        data["github"] = {
            "enabled": False,
            "repo": "",
            "label": vibe_github.DEFAULT_LABEL,
            "api": vibe_github.OFFICIAL_API,
            "remotes": [],
            "branch": "-",
            "ahead": 0,
            "behind": 0,
            "unpushed": False,
            "branches": [],
            "auth": vibe_github.token_status(),
            "error": str(error),
        }
    return data


def guide_info(vibe, name):
    """Zustand des Projektassistenten inklusive laufendem Agentenauftrag."""
    path = vibe.ppath(name)
    data = vibe_guide.state(path, name=name)
    status = vibe_guide.agent_status(path, name=name, log_dir=vibe_paths.current().runtime)
    data["agent"] = {
        "session": status["session"],
        "running": status["running"],
        "agent": status["agent"],
        "log": status["log"],
        "log_tail": status["log_tail"],
    }
    return data


def result_info(vibe, name, tid):
    """Klartext-Ergebnis eines Arbeitspakets für die Ergebnis-Karte (GH-293).

    Liefert den Rohzustand, den Nachweis, die Änderungszusammenfassung, die
    Akzeptanzkriterien, die übernommene Zusammenfassung samt Entwurf und den
    Zustand eines optionalen Ergebnis-Agenten. Eine unbekannte ID ist ein
    ``ValueError``, damit die Oberfläche sie als nicht gefunden meldet.
    """
    path = vibe.ppath(name)
    record = vibe_tickets.find(vibe_tickets.load(path), str(tid))
    if record is None:
        raise ValueError("Unbekanntes Arbeitspaket: " + str(tid))
    runtime = vibe_paths.current().runtime
    is_demo = vibe_demo.is_demo_project(name)
    run_record = vibe_runs.RunRegistry(runtime).latest(project=path) or {}
    demo_run = {} if run_record or not is_demo else vibe_demo.run_record()
    if is_demo:
        # GH-295: Die Demo startet keinen Ergebnis-Agenten; keine tmux-Abfrage.
        status = {"session": "", "running": False, "log": "", "log_tail": []}
    else:
        status = vibe_results.agent_status(path, name=name, log_dir=runtime)
    if demo_run:
        run_log_path = vibe_demo.run_log_path()
        run_view = {
            "state": demo_run.get("state") or "finished",
            "error_class": "",
            "error_detail": "",
            "note": demo_run.get("note") or "",
            "exit_code": demo_run.get("exit_code", 0),
            "log_tail": run_log_tail(run_log_path),
        }
    else:
        run_log_path = run_record.get("log") or vibe.logpath(name)
        run_state = run_record.get("state") or ""
        if run_state in vibe_runs.LIVE_STATES:
            # Gleicher Effektivzustand wie in /api/run-state, /api/runs und
            # /api/subagents: ohne Sitzungsname nicht prüfbar (Registerzustand
            # bleibt), ohne lebende Sitzung nachweislich ``ended``.
            session = str(run_record.get("session") or "")
            live = (
                vibe.tmux_session_state(
                    session,
                    own_socket=True,
                    tmux_tmpdir=run_record.get("tmux_tmpdir") or None,
                )
                if session
                else None
            )
            run_state = vibe_runs.effective_run_state(run_state, live)
        run_view = {
            "state": run_state,
            "error_class": run_record.get("error_class") or "",
            "error_detail": run_record.get("error_detail") or "",
            "note": run_record.get("note") or "",
            "exit_code": run_record.get("exit_code"),
            # Originalmeldung für den Detailbereich (roh, die UI bereinigt).
            "log_tail": run_log_tail(run_log_path),
        }
    state = record.get("state") or ""
    criteria = []
    for item in vibe_results.parse_criteria(record.get("description") or ""):
        entry = dict(item)
        if entry.get("checked") is True:
            entry["status"] = "proven"
        elif state == "done":
            # GH-493: Ein erledigtes Paket wertet nicht abgehakte Kriterien
            # als nicht einzeln geprüft, nicht als offen.
            entry["status"] = "unverified"
        else:
            entry["status"] = "open"
        criteria.append(entry)
    return {
        "ok": True,
        "project": name,
        "id": record.get("id"),
        "title": record.get("title") or "",
        "type": record.get("type") or "",
        "state": state,
        "updated": record.get("updated") or "",
        "commit": record.get("commit") or "",
        "test": record.get("test") or "",
        "pr_url": record.get("pr_url") or "",
        "blocked_reason": record.get("blocked_reason") or "",
        "waiting_note": record.get("waiting_note") or "",
        "changes": vibe_results.change_summary(path, record, runtime),
        "criteria": criteria,
        "acceptance": vibe_results.acceptance_hint(path, vibe.ptype(name)),
        "summary": vibe_results.read_summary(path, record.get("id")),
        "has_run": vibe_results.has_run(path, record, runtime),
        "github_configured": vibe_results.github_configured(path),
        # ON-6 (GH-294): Laufzustand für die Ergebnis-Karte. Ohne Register-
        # eintrag bleiben alle Felder leer bzw. ``None``; die Demo liefert
        # ihren fertigen Beispiel-Lauf aus dem Demo-Projekt (GH-295).
        "run": run_view,
        "agent": {
            "session": status["session"],
            "running": status["running"],
            "log": status["log"],
            "log_tail": status["log_tail"],
        },
    }


def priority_info(vibe, name):
    """Priorisierung eines Projekts für die Oberfläche (AP11).

    Liefert die konfigurierte Reihenfolge mit Status je Eintrag und die
    effektive Abarbeitungsreihenfolge. Fehler beim Lesen des Projekts
    bleiben eine Klartext-Meldung statt eines Abbruchs.
    """
    try:
        view = {"ok": True, "project": name, **vibe_packages.priority_view(vibe.ppath(name))}
        view["message"] = (
            "Priorisierung mit " + str(len(view["order"])) + " Einträgen konfiguriert"
            if view["order"]
            else "Keine Priorisierung konfiguriert — es gilt die Standardordnung."
        )
        return view
    except (OSError, ValueError) as error:
        return {"ok": False, "project": name, "order": [], "queue": [], "message": str(error)}


def roots_info(vibe):
    """Entwicklungsordner mit den darin gefundenen Projekten.

    ``fixed`` markiert genau den effektiven Standardordner (gespeicherter
    ``workspace`` oder VIBE-Workspace), nicht zwingend den VIBE-Pfad.
    ``vibe_workspace`` markiert den konfigurierten VIBE-Pfad selbst und
    ``preferred`` die Vorauswahl für neue Projekte: den letzten Root, der
    nicht der VIBE-Workspace ist, sonst den VIBE-Workspace (GH-453).
    """
    project_map = vibe.project_map()
    default = vibe.default_workspace()
    workspace_real = os.path.realpath(vibe_paths.current().workspace)
    root_list = vibe.roots()
    rows = []
    for root in root_list:
        root_real = os.path.realpath(root)
        rows.append(
            {
                "path": root,
                "fixed": root_real == os.path.realpath(default),
                "vibe_workspace": root_real == workspace_real,
                "preferred": False,
                "projects": [
                    key
                    for key, value in project_map.items()
                    if os.path.dirname(value) == root or os.path.realpath(value) == root_real
                ],
            }
        )
    candidates = [row for row in rows if not row["vibe_workspace"]]
    if candidates:
        candidates[-1]["preferred"] = True
    else:
        for row in rows:
            if row["vibe_workspace"]:
                row["preferred"] = True
                break
    return rows


def project_agents_info(vibe, name):
    """Agentenauswahl eines Projekts samt Modellen für die Oberfläche."""
    info = vibe.models_info()
    data = {
        "project": name,
        "agents": [],
        "error": None,
        "models": [],
        "info": {model["id"]: model for model in info.get("models", [])},
        "stand": info.get("stand", ""),
        "hinweis": info.get("hinweis", ""),
        "available_unconfigured": 0,
    }
    try:
        data["agents"] = vibe.project_agent_rows(name)
        data["available_unconfigured"] = sum(
            1 for row in data["agents"] if not row.get("configured")
        )
    except ValueError as error:
        data["error"] = str(error)
    try:
        data["models"] = vibe.models_list()
    except Exception as _error:  # noqa: BLE001; pylint: disable=broad-exception-caught
        # Bewusst ohne Fehlerpfad: Ein nicht lesbarer Modellkatalog ist ein
        # gültiger Zustand; die Oberfläche zeigt die leere Liste an.
        data["models"] = []
    return data


def _global_agent_rows(vibe):
    """Systemweite Dateiagenten für Teamansichten; Fehler ergeben eine leere Liste."""
    try:
        rows = vibe.agents_all()
    except Exception:  # noqa: BLE001; pylint: disable=broad-exception-caught
        return []
    return [row for row in rows if isinstance(row, dict) and row.get("scope") == "global"]


def teams_info(vibe):
    """Globale Teams samt Agenten, Modellen und opencode-Einträgen."""
    state = vibe_paths.current().state
    try:
        harness = vibe_harness.read_selection(state)
    except vibe_harness.HarnessError:
        harness = vibe_harness.DEFAULT_HARNESS
    inventory = _global_agent_rows(vibe)
    try:
        models = vibe.models_list()
    except Exception:  # noqa: BLE001; pylint: disable=broad-exception-caught
        models = []
    try:
        details = vibe.models_info_map()
    except Exception:  # noqa: BLE001; pylint: disable=broad-exception-caught
        details = {}
    if not details:
        try:
            details = {
                model["id"]: model
                for model in (vibe.models_info().get("models") or [])
                if isinstance(model, dict) and model.get("id")
            }
        except Exception:  # noqa: BLE001; pylint: disable=broad-exception-caught
            details = {}
    try:
        agent_status = vibe.vibe_agent_status()
    except Exception:  # noqa: BLE001; pylint: disable=broad-exception-caught
        agent_status = {}
    return vibe_teams.team_view(state, inventory, models, details, agent_status, harness)


def project_team_info(vibe, name):
    """Teamauswahl eines Projekts samt Teamdetails und allen Tickets.

    Die Projektansicht lädt diesen Aufruf in einem ``Promise.all``. Eine
    defekte ``.vibe/agents.json`` oder Teamdatei darf deshalb nicht die ganze
    Ansicht ausfallen lassen: Beide Reads werden einzeln abgefangen und durch
    eine minimale Standardansicht ersetzt; ``error`` nennt die Ursache.
    """
    errors = []
    try:
        settings = vibe_agents.project_team_settings(name)
    except Exception as error:  # noqa: BLE001; pylint: disable=broad-exception-caught
        settings = {"team": vibe_teams.DEFAULT_TEAM, "per_workpackage": False}
        errors.append("Teamauswahl: " + str(error))
    try:
        view = teams_info(vibe)
    except Exception as error:  # noqa: BLE001; pylint: disable=broad-exception-caught
        view = None
        errors.append("Teamansicht: " + str(error))
    if errors or view is None:
        # Eine defekte Datei macht die Auswahl unbrauchbar; die Ansicht bleibt
        # aber nutzbar und zeigt das sichere Standardteam ohne Ticketbezug.
        settings = {"team": vibe_teams.DEFAULT_TEAM, "per_workpackage": False}
        teams = [{"name": vibe_teams.DEFAULT_TEAM, "is_default": True}]
        detail = None
        harness = vibe_harness.DEFAULT_HARNESS
        tickets = []
    else:
        teams = [
            {"name": team["name"], "is_default": team["name"] == vibe_teams.DEFAULT_TEAM}
            for team in view["teams"]
        ]
        detail = next((team for team in view["teams"] if team["name"] == settings["team"]), None)
        harness = view["harness"]
        try:
            records = vibe_tickets.load(vibe.ppath(name))
        except (OSError, ValueError):
            records = []
        tickets = [
            {
                "id": str(record.get("id") or ""),
                "title": str(record.get("title") or ""),
                "type": str(record.get("type") or "task"),
                "state": str(record.get("state") or "open"),
                "team": str(record.get("team") or ""),
            }
            for record in records
            if isinstance(record, dict)
        ]
    answer = {
        "ok": True,
        "project": name,
        "team": settings["team"],
        "per_workpackage": settings["per_workpackage"],
        "teams": teams,
        "team_detail": detail,
        "harness": harness,
        "tickets": tickets,
    }
    if errors:
        answer["error"] = "; ".join(errors)
    return answer


def agents_info(vibe):
    """Globale und projektbezogene Agenten samt Katalog und Profilen."""
    catalog = vibe.models_info()
    projects = vibe.projects()
    write_dirs, write_dirs_errors = {}, {}
    for project in projects:
        try:
            write_dirs[project] = vibe.write_dirs(project)
        except ValueError as error:
            write_dirs[project] = []
            write_dirs_errors[project] = str(error)
    profiles = vibe.profiles_load()
    agents = vibe.agents_all()
    models = vibe.models_state()
    details = models.get("info") or {}
    incomplete = models.get("info_unvollstaendig") or []
    if not details:
        enriched = vibe_models.enrich(catalog.get("models") or [], models.get("models") or [])
        details = enriched["info"]
        incomplete = enriched["info_unvollstaendig"]
    # Katalogeinträge ohne aktuelles Live-Modell bleiben in der Detailansicht
    # sichtbar (etwa als entfernt markierte Modelle).
    catalogue_models = catalog.get("models") or []
    extra_ids = [
        model["id"] for model in catalogue_models if model.get("id") and model["id"] not in details
    ]
    if extra_ids:
        details = dict(details)
        details.update(vibe_models.enrich(catalogue_models, extra_ids)["info"])

    configured = []

    def add_configured(model):
        value = str(model or "").strip()
        if value and value != "-" and value not in configured:
            configured.append(value)

    for row in agents:
        add_configured(row.get("model"))
    for model in (vibe.default_role_models() or {}).values():
        add_configured(model)
    add_configured((vibe.vibe_agent_status() or {}).get("model"))
    assignments = profiles.get("profile")
    if isinstance(assignments, dict):
        for values in assignments.values():
            if isinstance(values, dict):
                for model in values.values():
                    add_configured(model)

    return {
        "agents": agents,
        "global_agents": [row for row in agents if row["scope"] == "global"],
        "vibe_agent": vibe.vibe_agent_status(),
        "roles": profiles.get("rollen", {}),
        "projects": projects,
        "models": models["models"],
        "models_stand": models["stand"],
        "models_error": models["error"],
        "model_details": details,
        "info_unvollstaendig": list(incomplete),
        "configured_models": configured,
        "default_models": vibe.default_role_models(),
        "standard_profiles": list(vibe.STANDARD_PROFILES),
        "stand": catalog.get("stand", ""),
        "hinweis": catalog.get("hinweis", ""),
        "katalog": {
            "schema": catalog.get("schema"),
            "version": catalog.get("version", ""),
            "legacy": catalog.get("legacy", False),
            "findings": catalog.get("findings", []),
            "quellen": catalog.get("quellen", []),
            "nicht_uebernommen": catalog.get("nicht_uebernommen", []),
        },
        "perms": vibe.PERM_LABELS,
        "perms_project": vibe.PERM_LABELS_PROJECT,
        "write_dirs": write_dirs,
        "write_dirs_errors": write_dirs_errors,
        "profiles": profiles,
    }


VERIFY_LOG_LIMIT = 200000
VERIFY_STATES = ("idle", "running", "passed", "failed")
VERIFY_SOURCES = ("manual", "auto")
_VERIFY_STATE_LOCK = threading.Lock()


def _verify_now_iso():
    """UTC-Zeitstempel im Format ``YYYY-MM-DDTHH:MM:SSZ``."""
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def _verify_state_path_from_log(log_path):
    """Leitet den Zustandspfad aus dem Pfad des Prüfprotokolls ab."""
    if log_path.endswith(".verify.log"):
        return log_path[: -len(".verify.log")] + ".verify.json"
    return os.path.splitext(log_path)[0] + ".verify.json"


def _verify_state_path(vibe, name):
    """Pfad der persistenten Verify-Zustandsdatei neben dem Prüfprotokoll."""
    return _verify_state_path_from_log(vibe.logpath(name, "verify"))


def _read_verify_state_file(path):
    """Liest die Zustandsdatei; fehlende oder defekte Dateien liefern None."""
    try:
        with open(path, "r", encoding="utf-8") as handle:
            data = json.load(handle)
    except (OSError, ValueError, TypeError):
        return None
    return data if isinstance(data, dict) else None


def _write_verify_state_file(path, data):
    """Schreibt die Zustandsdatei atomar über eine temporäre Nachbardatei."""
    tmp = f"{path}.tmp-{os.getpid()}-{threading.get_ident()}"
    try:
        with open(tmp, "w", encoding="utf-8") as handle:
            json.dump(data, handle, ensure_ascii=False)
            handle.flush()
        os.replace(tmp, path)
    finally:
        try:
            if os.path.exists(tmp):
                os.unlink(tmp)
        except OSError:
            pass


def write_verify_state(
    log_path,
    *,
    state,
    mode="",
    source="",
    command="",
    started_at=None,
    finished_at=None,
    exit_code=None,
    run_id="",
):
    """Schreibt den Verify-Zustand atomar neben das Prüfprotokoll.

    Manuelle und automatische Prüfung teilen sich diese Datei
    (``<base>.verify.json`` neben ``<base>.verify.log``). ``run_id`` ist
    optional und dient dem manuellen Prüfprozess zur Zuordnung seines
    Zustandswechsels.
    """
    data = {
        "state": str(state),
        "mode": str(mode),
        "source": str(source),
        "command": str(command),
        "started_at": started_at,
        "finished_at": finished_at,
        "exit_code": exit_code,
    }
    if run_id:
        data["run_id"] = str(run_id)
    path = _verify_state_path_from_log(str(log_path))
    with _VERIFY_STATE_LOCK:
        _write_verify_state_file(path, data)
    return data


def _default_verify_state():
    return {
        "state": "idle",
        "mode": "",
        "source": "",
        "exit_code": None,
        "started_at": None,
        "finished_at": None,
        "command": "",
        "log": "",
        "log_truncated": False,
    }


def _watch_verify(proc, state_path, run_id):
    """Wartet auf den Prüfprozess und hält den Zustand unter run_id aktuell."""
    try:
        code = proc.wait()
    except (OSError, ValueError):
        code = 1
    if not isinstance(code, int):
        code = 1
    with _VERIFY_STATE_LOCK:
        current = _read_verify_state_file(state_path)
        if not current or current.get("run_id") != run_id:
            return
        current["state"] = "passed" if code == 0 else "failed"
        current["exit_code"] = code
        current["finished_at"] = _verify_now_iso()
        try:
            _write_verify_state_file(state_path, current)
        except OSError:
            pass


def verify_bg(vibe, name, mode):
    """Startet eine Projektprüfung im Hintergrund und schreibt in ihr Protokoll."""
    try:
        argv = vibe.verify_argv(name, mode)
    except ValueError as error:
        return False, str(error)
    if not argv:
        return False, "Keine Prüfbefehle in .vibe/project.env"
    log_path = vibe.logpath(name, "verify")
    state_path = _verify_state_path_from_log(log_path)
    command = vibe.verify_command(name, mode)
    run_id = secrets.token_hex(8)
    started_at = _verify_now_iso()
    state = write_verify_state(
        log_path,
        state="running",
        mode=str(mode),
        source="manual",
        command=str(command),
        started_at=started_at,
        finished_at=None,
        exit_code=None,
        run_id=run_id,
    )
    # Bewusster Hintergrundstart (consider-using-with): Ein mit-Block um den
    # Startvorgang würde die Dashboard-Anfrage auf die Prüfungsdauer blockieren.
    try:
        with open(log_path, "w", encoding="utf-8") as log:
            log.write(f"$ {command}\n")
            log.flush()
            proc = subprocess.Popen(  # pylint: disable=consider-using-with
                argv, cwd=vibe.ppath(name), stdout=log, stderr=subprocess.STDOUT
            )
    except OSError as error:
        message = f"Prüfung konnte nicht gestartet werden: {error}"
        try:
            with open(log_path, "a", encoding="utf-8") as log:
                log.write(message + "\n")
        except OSError:
            pass
        with _VERIFY_STATE_LOCK:
            state.update(
                {
                    "state": "failed",
                    "finished_at": _verify_now_iso(),
                    "exit_code": 127,
                }
            )
            try:
                _write_verify_state_file(state_path, state)
            except OSError:
                pass
        return False, message
    threading.Thread(
        target=_watch_verify, args=(proc, state_path, run_id), daemon=True
    ).start()
    return True, "Prüfung gestartet"


def verify_state(vibe, name):
    """Liefert den aktuellen Prüfzustand samt Protokoll für die Dashboard-API."""
    result = _default_verify_state()
    try:
        state_path = _verify_state_path(vibe, name)
        with _VERIFY_STATE_LOCK:
            saved = _read_verify_state_file(state_path)
        if not isinstance(saved, dict):
            return result
        state = saved.get("state")
        if state not in VERIFY_STATES:
            return _default_verify_state()
        result["state"] = state
        result["mode"] = str(saved.get("mode") or "")
        if state == "idle":
            result["source"] = ""
        else:
            source = saved.get("source")
            result["source"] = source if source in VERIFY_SOURCES else "manual"
        result["command"] = str(saved.get("command") or "")
        started = saved.get("started_at")
        finished = saved.get("finished_at")
        result["started_at"] = str(started) if started else None
        result["finished_at"] = str(finished) if finished else None
        exit_code = saved.get("exit_code")
        if isinstance(exit_code, bool) or not isinstance(exit_code, int):
            exit_code = None
        if state in ("idle", "running"):
            exit_code = None
        result["exit_code"] = exit_code
        if state != "idle":
            log_text = ""
            try:
                with open(vibe.logpath(name, "verify"), "rb") as handle:
                    size = os.fstat(handle.fileno()).st_size
                    if size > VERIFY_LOG_LIMIT:
                        handle.seek(size - VERIFY_LOG_LIMIT)
                        result["log_truncated"] = True
                    raw = handle.read(VERIFY_LOG_LIMIT)
                log_text = raw.decode("utf-8", "replace")
            except OSError:
                log_text = ""
            if len(log_text) > VERIFY_LOG_LIMIT:
                log_text = log_text[-VERIFY_LOG_LIMIT:]
                result["log_truncated"] = True
            result["log"] = log_text
    except (OSError, ValueError, TypeError, AttributeError):
        return _default_verify_state()
    return result


def in_container():
    """Erkennt einen Container über /.containerenv oder CONTAINER_ID."""
    return os.path.exists("/run/.containerenv") or bool(os.environ.get("CONTAINER_ID"))


def port_in_use(host, port):
    """Erkennt einen bereits lauschenden Dienst auf einem Loopback-Port."""
    try:
        with socket.create_connection((str(host), int(port)), timeout=0.5):
            return True
    except OSError:
        return False


def http_get_json(host, port, path, timeout=2, headers=None):
    """Liest eine JSON-Antwort per HTTP; nur 2xx und ein Objekt zählen.

    ``host`` darf eine IPv6-Adresse mit oder ohne Klammern sein; der Client
    erwartet sie ohne Klammern. ``headers`` wird optional an den GET-Aufruf
    weitergereicht. Fehler liefern ``None`` statt einer Ausnahme.
    """
    host = str(host)
    if host.startswith("[") and host.endswith("]"):
        host = host[1:-1]
    if ":" in host:
        host = "[" + host + "]"
    url = f"http://{host}:{port}{path}"
    status, body = opencode_client.request("GET", url, timeout=timeout, headers=headers)
    if not 200 <= status < 300:
        return None
    try:
        data = json.loads(body.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def web_owner_path(paths=None):
    """Pfad der Laufzeitbindung an den lebenden Dashboard-Prozess."""
    paths = paths or vibe_paths.current()
    return os.path.join(paths.runtime, "web.owner")


def read_web_owner(paths=None):
    """Liest die gespeicherte Laufzeitbindung; fehlend oder defekt ergibt None."""
    try:
        with open(web_owner_path(paths), encoding="utf-8") as handle:
            data = json.load(handle)
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def _web_owner_pid(value):
    if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
        return None
    return value


def _pid_alive(pid):
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    except OSError:
        return False
    return True


def active_web_owner(paths=None, ignore_pid=None):
    """Liefert die Laufzeitbindung nur, wenn ihr Prozess noch lebt."""
    owner = read_web_owner(paths)
    if not owner:
        return None
    pid = _web_owner_pid(owner.get("pid"))
    if pid is None:
        return None
    if ignore_pid is not None and pid == ignore_pid:
        return None
    if not _pid_alive(pid):
        return None
    return owner


def release_web_owner(paths=None, pid=None, instance=None):
    """Entfernt die Laufzeitbindung nur, wenn sie noch dem Aufrufer gehört."""
    owner = read_web_owner(paths)
    if not owner:
        return False
    if pid is not None and owner.get("pid") != pid:
        return False
    if instance is not None and str(owner.get("instance") or "") != str(instance):
        return False
    try:
        os.unlink(web_owner_path(paths))
    except OSError:
        return False
    return True


def dashboard_health(bind=None, port=None, instance=None):
    """Health-Antwort des eigenen Dashboards; fremde Dienste zählen nicht.

    Der Health-Endpunkt ist absichtlich ohne Token lesbar. ``bind``/``port``
    erlauben die Abfrage gegen erneut aufgelöste Werte. Zusätzlich
    zur App-Kennung muss die Instanzkennung der laufenden Laufzeit entsprechen;
    ein fremder Dienst auf dem Port wird dadurch nicht für vibe gehalten.
    Eine ausdrücklich übergebene ``instance`` hat Vorrang vor ``web.instance``.
    """
    paths = vibe_paths.current()
    bind = paths.ui_bind if bind is None else bind
    port = paths.ui_port if port is None else port
    data = http_get_json(bind, port, "/api/health", timeout=2)
    if not isinstance(data, dict) or data.get("app") != "vibe":
        return None
    if instance is not None:
        if data.get("instance") != str(instance):
            return None
        return data
    try:
        with open(paths.web_instance, encoding="utf-8") as handle:
            expected = handle.read().strip()
    except OSError:
        expected = ""
    if expected and data.get("instance") != expected:
        return None
    return data


def server_health():
    """Nur ein gesunder opencode-Server zählt; ein fremder 200er nicht.

    Der Check nutzt den gemeinsamen HTTP-Client ``opencode_client``; das
    Kennwort wird ausschließlich als Basic-Auth-Header übertragen und erscheint
    nie in einer Prozess-Kommandozeile. ``/global/health`` bleibt ohne Kennwort
    ein Rückfall für ältere Installationen.
    """
    paths = vibe_paths.current()
    try:
        with open(opencode_password_path(), encoding="utf-8") as handle:
            password = handle.read().strip()
    except OSError:
        password = ""
    headers = None
    if password:
        # Der lokale opencode-Server ist mit Basic-Auth geschützt.
        # Ohne Anmeldung würde der Gesundheitscheck fälschlich "aus" melden.
        token = base64.b64encode(("opencode:" + password).encode("utf-8")).decode("ascii")
        headers = {"Authorization": "Basic " + token}
    # opencode v2 antwortet auf /api/info mit Version und Prozessdaten; der
    # frühere Endpunkt /global/health wird nur noch ohne Kennwort als
    # Rückfall für ältere Installationen geprüft.
    endpoints = [("/api/info", True)]
    if not password:
        endpoints.append(("/global/health", False))
    for path, modern in endpoints:
        data = http_get_json(
            "127.0.0.1",
            paths.opencode_port,
            path,
            timeout=2,
            headers=headers,
        )
        if not isinstance(data, dict):
            continue
        version = data.get("version")
        if not isinstance(version, str) or not version.strip():
            continue
        if modern or data.get("healthy") is True:
            return json.dumps(data)
    return None


def server_session():
    """Eigene tmux-Sitzung des gemeinsamen opencode-Servers."""
    return profile_session("vibe-server")


def opencode_password_path():
    """Pfad der Kennwortdatei des lokalen opencode-Servers."""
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


def ui_session():
    """Eigene tmux-Sitzung des Dashboards."""
    return profile_session("vibe-ui")


def profile_session(base):
    """Eigene tmux-Sitzung je Profil, damit Dev und Prod parallel laufen."""
    profile = vibe_paths.current().profile
    return base if profile == "prod" else base + "-" + profile
