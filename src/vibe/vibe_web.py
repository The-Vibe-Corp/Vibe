#!/usr/bin/env python3
"""vibe-web — lokales Dashboard (nur Standardbibliothek). Start über: vibe ui"""

import base64
import contextlib
import datetime
import html
import http.client
import ipaddress
import json
import os
import re
import secrets
import signal
import subprocess
import sys
import tempfile
import threading
import time
import types
from collections import namedtuple
from http.cookies import CookieError, SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, quote, urlparse

from vibe import (
    vibe_agent_rules,
    vibe_agents,
    vibe_autonomous,
    vibe_chat,
    vibe_cli,
    vibe_costs,
    vibe_demo,
    vibe_distro,
    vibe_gates,
    vibe_github,
    vibe_guide,
    vibe_guides,
    vibe_harness,
    vibe_issues,
    vibe_mcp,
    vibe_migrations,
    vibe_models,
    vibe_packages,
    vibe_paths,
    vibe_permissions,
    vibe_projects,
    vibe_questions,
    vibe_results,
    vibe_runs,
    vibe_sandbox,
    vibe_services,
    vibe_settings,
    vibe_setup,
    vibe_setup_opencode,
    vibe_setup_vibe_agent,
    vibe_storage,
    vibe_teams,
    vibe_tickets,
    vibe_tmux,
    vibe_ui_config,
    vibe_verify_ai,
    vibe_verify_scripts,
)
from vibe.vibe_cli_run import validate_instruction

# Statische Dateien liegen weiterhin im Nachbarordner ``bin/web``:
# im Quellbaum ``<repo>/bin/web``, installiert ``<install>/bin/web``.
HERE = os.path.join(
    os.path.dirname(os.path.dirname(os.path.dirname(os.path.realpath(__file__)))), "bin"
)


class _VibeSurface(types.ModuleType):  # pylint: disable=too-few-public-methods
    """Historischer ``vibe``-Namensraum: Domänen- und Oberflächenmodule, nur lesend."""

    def __getattr__(self, name):
        for module in (
            vibe_agent_rules,
            vibe_agents,
            vibe_costs,
            vibe_github,
            vibe_models,
            vibe_teams,
            vibe_projects,
            vibe_permissions,
            vibe_tmux,
            vibe_cli,
        ):
            try:
                return getattr(module, name)
            except AttributeError:
                continue
        raise AttributeError(name)


vibe = _VibeSurface("vibe")

MAX_BODY = 1024 * 1024
LOOPBACK_HOSTS = {"127.0.0.1", "localhost", "::1"}

# Erst prepare_runtime() beim echten Start setzt Token und Instanzkennung.
# Der Import dieses Moduls bleibt damit frei von Dateisystem-Nebenwirkungen.
TOKEN = None
INSTANCE = None
STARTED = time.time()
ANSI = vibe_services.ANSI
# Absichtlich ohne snake_case-Umbenennung: tests/unit/test_vibe_paths.py prüft
# SRV als Attribut des importierten Moduls; ein Umbenennen würde die
# beobachtbare Oberfläche und die Annahmetests brechen.
SRV = None  # pylint: disable=invalid-name
# AP13: ui.json wird erst im __main__ geladen (Import bleibt nebenwirkungsfrei);
# das leere Objekt ist der Zustand "nichts konfiguriert".
UI_DATA = {}
# AP13: In-Memory-Sessions. Sie sterben mit dem Dashboard-Prozess, werden
# nirgends geschrieben (kein zweites Geheimnis auf der Platte) und sind
# gegen gleichzeitige Anfragen mit einer Sperre geschützt.
SESSIONS: dict[str, float] = {}
SESSIONS_LOCK = threading.Lock()
SESSION_COOKIE = "vibe_session"
# Wird beim Beenden gesetzt. Aktive SSE-Streams prüfen das Ereignis und senden
# eine letzte Zeile, statt bis zum Verbindungsabbruch weiterzulaufen.
STOP = threading.Event()
# GH-57: Ein geplanter Dashboard-Neustart beendet den Server geordnet und
# ersetzt den Prozess per os.execv; das Token bleibt dabei erhalten.
RESTART = threading.Event()


def write_private(path, text):
    """Schreibt Laufzeitkennungen atomar und setzt, soweit möglich, Rechte 0600.

    Auf FUSE/NTFS wirken Unix-Rechte nicht zwingend; die Oberfläche und die
    Dokumentation behaupten das auch nicht.
    """
    vibe_storage.write_text(path, text, mode=0o600)


# GH-82: Über die Oberfläche frei wählbare Zustände. in-progress, done,
# blocked und waiting-merge bleiben dem Läufer bzw. GitHub-Sync vorbehalten
# und werden hier abgelehnt.
WEB_TICKET_STATES = ("draft", "open")


def web_ticket_state(value):
    """Normalisiert den optionalen Zustand von add/state-Aufrufen.

    Leerer Wert gilt als ``open``; fremde oder dem Läufer vorbehaltene Werte
    werden mit verständlicher Meldung als ``ValueError`` abgelehnt.
    """
    state = str(value or "").strip() or "open"
    if state not in WEB_TICKET_STATES:
        raise ValueError(
            "Zustand '" + state + "' ist nicht zulässig "
            "(erlaubt: " + ", ".join(WEB_TICKET_STATES) + ")."
        )
    return state


def ticket_set_state(name, tid, state):
    """Setzt draft/open an einem nicht erledigten Ticket.

    ``state`` ist bereits durch :func:`web_ticket_state` validiert. Unbekannte
    IDs und erledigte Tickets werden mit verständlicher Meldung abgelehnt
    (``ValueError``), damit die Oberfläche kein 500 erzeugt. Bei aktivem
    Issues-Sync und GitHub-Bezug wird der Zustand zusätzlich über die Labels
    des Issues gesetzt (GH-47); sonst bleibt die Änderung rein lokal.
    """
    project = vibe.ppath(name)
    record = vibe.vibe_tickets.find(vibe.vibe_tickets.load(project), tid)
    if record is None:
        raise ValueError("Ticket nicht gefunden im Ticketspeicher: " + tid)
    if record.get("state") == "done":
        raise ValueError("Erledigte Tickets sind nicht bearbeitbar: " + tid)
    config = vibe_github.read_config(vibe.github_env_path(name))
    if config["issues_enabled"] and record.get("github") is not None:
        vibe_issues.set_issue_state(project, config, tid, state)
        return
    vibe.vibe_tickets.update(project, tid, state=state)


def _runtime_conflict_error(paths, owner):
    """Baut die bestehende Ablehnung für eine zweite Dashboard-Instanz."""
    owner = owner if isinstance(owner, dict) else {}
    owner_instance = str(owner.get("instance") or "?").strip() or "?"
    owner_bind = str(owner.get("bind") or paths.ui_bind)
    owner_port = owner.get("port", paths.ui_port)
    return SystemExit(
        f"Dashboard läuft bereits (Instanz {owner_instance}, "
        f"http://{owner_bind}:{owner_port}/); keine zweite Instanz für "
        "dieselbe Laufzeit gestartet. Beenden: vibe ui stop"
    )


def prepare_runtime(paths=None):
    """Legt Laufzeitordner und Kennungen erst beim Start an.

    Der Import dieses Moduls bleibt damit ohne Nebenwirkungen: keine
    Verzeichnisse, keine Tokendateien, kein Serverprozess. Die Kennungen
    werden als Paar zurückgegeben. ``paths`` übergibt die im Start bereits
    aufgelösten Pfade; ohne Angabe gilt der gemeinsame Accessor. Der
    Runtime-Lock (``runtime.lock``, flock) verhindert deterministisch eine
    zweite Dashboard-Instanz für dieselbe Laufzeit, ohne Token, Instanz oder
    Besitzerbindung zu verändern. Ohne ``fcntl`` greift zusätzlich die
    Lebend-Besitzer-Prüfung. Derselbe Prozess darf ``prepare_runtime``
    wiederholt aufrufen.
    """
    paths = paths or vibe_paths.current()
    try:
        vibe_paths.ensure(paths, "runtime")
    except vibe_paths.ConfigError as error:
        raise SystemExit("Pfadkonfiguration: " + str(error)) from error
    lock_path = vibe_storage.runtime_lock_path(paths.runtime)
    already_held = vibe_storage._held_lock_owned(  # pylint: disable=protected-access
        lock_path
    )
    if not vibe_storage.acquire_held_lock(lock_path):
        raise _runtime_conflict_error(paths, vibe_services.read_web_owner(paths))
    try:
        with vibe_runs._registry_lock(  # pylint: disable=protected-access
            paths.runtime, os.path.join(paths.runtime, "web.lock")
        ):
            if getattr(vibe_storage, "fcntl", None) is None:
                owner = vibe_services.active_web_owner(paths, ignore_pid=os.getpid())
                if owner:
                    raise _runtime_conflict_error(paths, owner)
            token = ""
            if os.environ.get("VIBE_WEB_KEEP_TOKEN") == "1":
                # GH-57: Beim Neustart per os.execv bleibt die Sitzung gültig.
                try:
                    with open(paths.web_token, encoding="utf-8") as handle:
                        token = handle.read().strip()
                except OSError:
                    token = ""
            if not token:
                token = secrets.token_urlsafe(24)
                write_private(paths.web_token, token)
            # GH-478: Ein vom Start uebergebenes VIBE_WEB_INSTANCE gewinnt, damit
            # Register, web.instance und /api/health dieselbe Kennung tragen. Ohne
            # Vorgabe bleibt die bisherige Zufallskennung.
            instance = str(os.environ.get("VIBE_WEB_INSTANCE") or "").strip()
            if not instance:
                instance = secrets.token_hex(8)
            write_private(paths.web_instance, instance)
            write_private(
                vibe_services.web_owner_path(paths),
                json.dumps(
                    {
                        "pid": os.getpid(),
                        "instance": instance,
                        "bind": paths.ui_bind,
                        "port": paths.ui_port,
                    },
                    ensure_ascii=False,
                )
                + "\n",
            )
    except BaseException:
        if not already_held:
            vibe_storage.release_held_lock(lock_path)
        raise
    return token, instance


def release_runtime_owner(paths, instance):
    """Entfernt die Laufzeitbindung dieses Prozesses beim geordneten Ende."""
    try:
        with vibe_runs._registry_lock(  # pylint: disable=protected-access
            paths.runtime, os.path.join(paths.runtime, "web.lock")
        ):
            vibe_services.release_web_owner(paths, os.getpid(), instance)
    except OSError:
        pass
    try:
        vibe_storage.release_held_lock(vibe_storage.runtime_lock_path(paths.runtime))
    except OSError:
        pass


def redact(text):
    """Entfernt das Token aus jeder nach außen gegebenen Meldung."""
    text = str(text)
    return text.replace(TOKEN, "[entfernt]") if TOKEN else text


def split_host(value):
    """Liefert den Hostnamen ohne Port und ohne IPv6-Klammern."""
    text = (value or "").strip().lower()
    if text.startswith("["):
        end = text.find("]")
        return text[1:end] if end >= 0 else ""
    if text.count(":") == 1:
        return text.split(":", 1)[0]
    return text


def _is_ip_literal(text):
    """Nur echte IP-Adressliterale (IPv4/IPv6), keine DNS-Namen."""
    try:
        ipaddress.ip_address(text)
    except ValueError:
        return False
    return True


def host_allowed(value):
    """Prüft, ob der Host-Header zu dieser Instanz passt (AP13).

    Loopback-Namen und reine IP-Literale sind erlaubt — beim Netzwerkbetrieb
    sendet der Browser die Zieladresse als Host. DNS-Hostnamen bleiben
    abgelehnt (DNS-Rebinding-Schutz): Ein Angreifer darf seine Domain nicht
    auf dieses Dashboard zeigen lassen können.
    """
    host = split_host(value)
    if host in LOOPBACK_HOSTS:
        return True
    return _is_ip_literal(host)


def origin_allowed(value, port=None):
    """Origin muss auf diese Instanz zeigen (Port inklusive).

    Loopback-Namen und IP-Literale sind zulässig (AP13); der Port muss zum
    laufenden Dashboard passen, damit eine Instanz nicht für eine andere
    missbraucht werden kann. ``port`` übergibt der Handler aus dem laufenden
    Server; ohne Angabe gilt der aufgelöste Dashboard-Port.
    """
    if port is None:
        port = vibe_paths.current().ui_port
    if not value:
        return True
    try:
        parsed = urlparse(value)
        parsed_port = parsed.port
    except ValueError:
        return False
    if parsed.scheme != "http":
        return False
    hostname = (parsed.hostname or "").lower()
    if hostname not in LOOPBACK_HOSTS and not _is_ip_literal(hostname):
        return False
    effective_port = parsed_port if parsed_port is not None else 80
    return effective_port == port


PUBLIC_SUBAGENT_FIELDS = (
    "session",
    "agent",
    "description",
    "prompt",
    "status",
    "started",
    "ended",
    "output",
)
# B11: Die Listenantwort trägt bewusst keinen Prompt; er kann sehr groß sein
# und wird für die Ausgabeansicht nicht gebraucht.
LIST_SUBAGENT_FIELDS = (
    "session",
    "agent",
    "description",
    "status",
    "started",
    "ended",
    "output",
)
# B11: Die Liste wird alle zwei Sekunden abgerufen. ``output`` reist deshalb
# nur als kleiner Tail mit; die volle Ausgabe liefert /api/subagent-output.
MAX_LIST_OUTPUT_BYTES = 4 * 1024
STEER_MAX_CHARS = 4000


def public_subagent(entry):
    """Nur die vereinbarten Felder verlassen die API, nie beliebte Zusatzdaten."""
    return {key: entry.get(key) for key in PUBLIC_SUBAGENT_FIELDS if key in entry}


def listed_subagent(entry):
    """Kompakte Listenform für /api/subagents (ohne prompt, Output als Tail)."""
    listed = {key: entry.get(key) for key in LIST_SUBAGENT_FIELDS if key in entry}
    if "output" in listed:
        listed["output"] = vibe_runs.output_tail(listed["output"], MAX_LIST_OUTPUT_BYTES)
    return listed


def run_start_epoch(record):
    """Beginn eines Registereintrags als Unix-Zeit; unlesbar ergibt ``None``."""
    try:
        return datetime.datetime.strptime(
            str(record.get("started") or ""), "%Y-%m-%dT%H:%M:%S%z"
        ).timestamp()
    except (AttributeError, TypeError, ValueError):
        return None


def entry_started(entry):
    """Startzeit eines Subagenteneintrags als Zahl; Defektes zählt als 0."""
    try:
        return int(entry.get("started") or 0)
    except (TypeError, ValueError):
        return 0


def opencode_request(path, timeout=3, url=None, password=None):
    """Liest eine GET-Antwort des opencode-Servers mit Basic-Auth.

    B14: Ziel-URL und Kennwort sind Parameter; ohne Angabe bleibt der
    bisherige gemeinsame Server mit dem globalen Kennwort maßgeblich. Ohne
    Kennwort wird nicht angefragt. Fehler und nicht-JSON-Antworten liefern
    ``None``; die Oberfläche erfindet daraus keine Subagenten.
    """
    if password is None:
        password = opencode_password()
    if not password:
        return None
    target = urlparse(url or vibe_paths.current().opencode_url)
    host = target.hostname or "127.0.0.1"
    port = target.port or 80
    credential = base64.b64encode(("opencode:" + password).encode("utf-8")).decode("ascii")
    # CORE-104: derselbe HTTP-Lesehelfer wie der Gesundheitscheck.
    return vibe_services.http_get_json(
        host,
        port,
        path,
        timeout=timeout,
        headers={"Authorization": "Basic " + credential},
    )


def _seconds(value):
    """Wandelt opencode-Zeitstempel (Millisekunden) in Sekunden."""
    try:
        number = int(value)
    except (TypeError, ValueError):
        return 0
    return number // 1000 if number > 10**12 else number


def _agent_name(info):
    agent = info.get("agent") if isinstance(info, dict) else None
    if isinstance(agent, dict):
        return str(agent.get("name") or agent.get("id") or "")
    return str(agent or "")


def live_endpoint(name=None):
    """Ziel-URL und Kennwort für Live-Lesezugriffe des Dashboards (B14).

    Mit Projektkontext liefert ``steer_endpoint`` den privaten Laufserver
    aus ``<Laufprotokoll>.server.json`` (Loopback, Kennwort aus der dort
    genannten Datei) oder den gemeinsamen Server als Rückfall. Ohne
    Projektkontext bleibt der bisherige Pfad unverändert. Beide Werte werden
    pro Anfrage gelesen, damit geänderte Server- oder Kennwortdateien sofort
    wirken.
    """
    if name:
        return steer_endpoint(name)
    return vibe_paths.current().opencode_url, opencode_password()


SESSION_PAGE_LIMIT = 100
# GH-305: Nur eine hohe Notbremse gegen endlose Cursor-Ketten. Die
# Pagination endet regulär über ``cursor.next``, fehlenden Fortschritt oder
# einen bereits gesehenen Cursor; 1000 Seiten decken 100 000 Sessions ab.
SESSION_PAGE_CAP = 1000
SUBAGENT_COMPLETED_OUTCOMES = ("succeeded", "failed", "interrupted")


def _session_items(main_session, target_url, password):
    """Kind-Sessions über alle Seiten der Session-Liste (GH-305).

    Liefert ``None``, wenn die Liste nicht verfügbar ist — das unterscheidet
    einen Serverfehler von einer leeren Kindliste. ``cursor.next`` wird bis
    zum Ende oder bei fehlendem Fortschritt verfolgt; ``SESSION_PAGE_CAP``
    ist nur eine hohe Notbremse.
    """
    items = []
    cursor = None
    seen = set()
    for _ in range(SESSION_PAGE_CAP):
        path = "/api/session?parentID=" + quote(str(main_session), safe="")
        path += "&limit=" + str(SESSION_PAGE_LIMIT)
        if cursor is not None:
            path += "&cursor=" + quote(str(cursor), safe="")
        data = opencode_request(path, url=target_url, password=password)
        page_items = data.get("data") if isinstance(data, dict) else None
        if not isinstance(page_items, list):
            return None
        items.extend(page_items)
        cursor_info = data.get("cursor") if isinstance(data.get("cursor"), dict) else {}
        next_cursor = cursor_info.get("next") if isinstance(cursor_info, dict) else None
        if next_cursor is None or next_cursor == cursor or next_cursor in seen:
            break
        seen.add(next_cursor)
        cursor = next_cursor
    return items


def _live_subagent_status(info, session_id, active, active_available):
    """klassifiziert eine Kind-Session positiv statt aus Abwesenheit (GH-305).

    Reihenfolge: Abschluss-``outcome``, laufender Aktivstatus, Idle-Beleg,
    Busy-Beleg, sonst ``waiting`` (Active-Map lesbar) oder ``unknown``.
    Rückgabe ist ``(status, ended)``.
    """
    times = info.get("time") if isinstance(info.get("time"), dict) else {}
    if info.get("outcome") in SUBAGENT_COMPLETED_OUTCOMES:
        return "completed", _seconds(times.get("updated") or times.get("created"))
    if session_id in active:
        return "running", 0
    idle = times.get("idle")
    busy = times.get("busy")
    if idle is not None and busy is not None and _seconds(idle) >= _seconds(busy):
        return "completed", _seconds(idle)
    if busy is not None and (idle is None or _seconds(busy) > _seconds(idle)):
        return "running", 0
    return ("waiting" if active_available else "unknown"), 0


def live_subagents(main_session, name=None):
    """Fragt laufende und beendete Kind-Sessions beim opencode-Server ab.

    ``opencode run --format json`` meldet ein ``task``-Werkzeug erst bei
    Abschluss. Für die Anforderung „zu jedem Zeitpunkt sichtbar“ liest das
    Dashboard deshalb ergänzend die Session-Liste und den Aktivstatus. B14:
    Mit Projektkontext werden diese Abfragen am privaten Lauf-Endpunkt
    gestellt; sonst bleibt der gemeinsame Server maßgeblich. GH-305:
    ``None`` meldet eine nicht verfügbare Session-Liste (Serverfehler, kein
    Kennwort); eine leere Liste ist dagegen ein gültiges „keine Kinder“.
    """
    if not main_session:
        return []
    target_url, password = live_endpoint(name)
    items = _session_items(main_session, target_url, password)
    if items is None:
        return None
    active_data = opencode_request("/api/session/active", url=target_url, password=password)
    active_map = active_data.get("data") if isinstance(active_data, dict) else None
    active_available = isinstance(active_map, dict)
    active = (
        {
            session_id
            for session_id, value in (active_map or {}).items()
            if isinstance(value, dict) and value.get("type") == "running"
        }
        if active_available
        else set()
    )
    entries = []
    for info in items:
        if not isinstance(info, dict) or info.get("parentID") != main_session:
            continue
        session_id = info.get("id")
        if not isinstance(session_id, str) or not session_id:
            continue
        times = info.get("time") if isinstance(info.get("time"), dict) else {}
        status, ended = _live_subagent_status(info, session_id, active, active_available)
        entries.append(
            {
                "session": session_id,
                "agent": _agent_name(info),
                "description": str(info.get("title") or ""),
                "prompt": "",
                "status": status,
                "started": _seconds(times.get("created")),
                "ended": ended,
                "output": "",
            }
        )
    return entries


def _message_parts(message):
    """Teile und Sprecherinformation einer Nachricht in beiden Projektionen.

    opencode v2 liefert ``{"info":{"role":…},"parts":[…]}``; die ältere Form
    trägt ``type``/``content`` direkt am Nachrichtenobjekt. Unbekannte Formen
    liefern keine Teile, statt Inhalte zu erfinden.
    """
    info = message.get("info")
    if not isinstance(info, dict):
        info = {}
    parts = message.get("parts")
    if isinstance(parts, list):
        return info, parts
    content = message.get("content")
    if isinstance(content, list):
        return info, content
    return info, []


def _message_role(message, info):
    """Rolle der Nachricht (v2 unter info, Alt-Form direkt am Objekt)."""
    for source in (info, message):
        if isinstance(source, dict):
            for key in ("role", "type"):
                value = source.get(key)
                if isinstance(value, str) and value:
                    return value
    return ""


def live_subagent_output(session, name=None):
    """Liest die vollständige Agentenausgabe einer Kind-Session (AP14).

    Bis zu 200 Nachrichten werden angefragt. Echtes opencode begrenzt
    ``limit`` auf höchstens 200; ein größerer Wert endet mit HTTP 400
    ``InvalidRequestError`` („Expected a value less than or equal to 200“)
    und die Live-Ausgabe fiele auf den statischen Ersttext zurück (Befund
    am laufenden System, 2026-11-15: limit=500 → HTTP 400).
    B14: Mit Projektkontext kommt
    die Antwort vom privaten Lauf-Endpunkt aus der Serverdatei, sonst vom
    gemeinsamen Server. opencode v2 liefert Nachrichten standardmäßig
    neueste zuerst; ``order=asc`` erzwingt die chronologische Reihenfolge.
    Textteile erscheinen unverändert, Reasoning-Teile mit dem Präfix
    „[Denken] “ und Werkzeugteile je Teil als „[Werkzeug] <tool> — <status>:
    <detail>“ mit Detail aus ``state.input`` (description/command/filePath).
    Nutzer-Nachrichten werden übersprungen.
    """
    target_url, password = live_endpoint(name)
    data = opencode_request(
        "/api/session/" + quote(session, safe="") + "/message?limit=200&order=asc",
        url=target_url,
        password=password,
    )
    messages = data.get("data") if isinstance(data, dict) else None
    if not isinstance(messages, list):
        return ""
    lines = []
    for message in messages:
        if not isinstance(message, dict):
            continue
        info, parts = _message_parts(message)
        if _message_role(message, info) == "user":
            continue
        for part in parts:
            if not isinstance(part, dict):
                continue
            kind = part.get("type")
            if kind == "text":
                text = part.get("text")
                if isinstance(text, str) and text.strip():
                    lines.append(text)
            elif kind == "reasoning":
                text = part.get("text")
                if isinstance(text, str) and text.strip():
                    lines.extend("[Denken] " + line for line in text.splitlines() if line.strip())
            elif kind == "tool":
                tool = part.get("tool") or part.get("name") or ""
                state = part.get("state") if isinstance(part.get("state"), dict) else {}
                detail = ""
                input_data = state.get("input") if isinstance(state.get("input"), dict) else {}
                for key in ("description", "command", "filePath"):
                    value = input_data.get(key)
                    if isinstance(value, str) and value.strip():
                        detail = " ".join(value.split())
                        break
                line = "[Werkzeug] " + str(tool) + " — " + str(state.get("status") or "")
                if detail:
                    line += ": " + detail
                lines.append(line)
    return "\n".join(lines)


def subagents_of(name):
    """Hauptsession und Subagenten aus Zustandsdatei und Serverlage.

    GH-104: Die Zustandsdatei führt in ``subagents`` nur noch aktive Einträge;
    beendete Einträge liegen in ``history``. Defensiv werden terminale
    Statuswerte auch hier aus der aktiven Liste ausgefiltert. GH-305: Ohne
    erreichbaren Server bleibt ein bekannter Eintrag mit Status ``unknown``
    sichtbar; Abwesenheit in ``/api/session/active`` ist kein Abschlussbeleg.
    Nach Laufende liefert die Funktion keine Subagenten mehr. Es wird nie in
    die Zustandsdatei geschrieben.
    """
    path = vibe_runs.subagent_state_path(vibe.logpath(name))
    state = vibe_runs.load_subagent_state(path)
    session = state.get("session") or ""
    entries = [
        public_subagent(entry)
        for entry in state.get("subagents") or []
        if entry.get("status") not in vibe_runs.SUBAGENT_FINISHED
    ]
    if not run_is_active(name):
        return {"session": session, "subagents": []}
    if not session:
        return {"session": session, "subagents": entries}
    live = live_subagents(session, name)
    if live is None:
        for entry in entries:
            entry["status"] = "unknown"
            entry["ended"] = 0
        return {"session": session, "subagents": entries}
    live_by_session = {item["session"]: item for item in live}
    known_sessions = set()
    for entry in entries:
        entry_session = entry.get("session")
        known_sessions.add(entry_session)
        live_entry = live_by_session.get(entry_session)
        if live_entry is None:
            # Die Session-Liste kennt das Kind nicht: Status unklar, Eintrag
            # bleibt erhalten (kein erfundener Abschluss).
            entry["status"] = "unknown"
            entry["ended"] = 0
            continue
        if not entry.get("agent") and live_entry.get("agent"):
            entry["agent"] = live_entry["agent"]
        if not entry.get("description") and live_entry.get("description"):
            entry["description"] = live_entry["description"]
        entry["status"] = live_entry.get("status") or "unknown"
        if entry["status"] == "completed":
            if live_entry.get("ended"):
                entry["ended"] = live_entry["ended"]
        else:
            entry["ended"] = 0
    for live_entry in live:
        if live_entry.get("session") in known_sessions:
            continue
        if live_entry.get("status") == "running":
            entries.append(live_entry)
    return {"session": session, "subagents": entries}


def subagent_state(name):
    """Roher Subagenten-Zustand des Projekts (aktiv und Verlauf)."""
    return vibe_runs.load_subagent_state(vibe_runs.subagent_state_path(vibe.logpath(name)))


def subagent_records(name):
    """Alle erfassten Subagenten-Einträge: aktive, alte terminale, Verlauf."""
    state = subagent_state(name)
    records = []
    for item in (state.get("subagents") or []) + (state.get("history") or []):
        if isinstance(item, dict):
            records.append(item)
    return records


def find_subagent_record(name, session):
    """Findet einen Subagenten für Ausgabe/Steuerung, aktiv oder im Verlauf.

    GH-104: Beendete Einträge stehen nur noch in ``history``. Damit ihre
    Ausgabe über ``/api/subagent-output`` abrufbar bleibt und eine
    zielgenaue Anweisung weiterhin aufgelöst werden kann, fällt die Suche auf
    die erfassten Einträge zurück, wenn kein aktiver Eintrag passt.
    """
    if not session:
        return None
    active = subagents_of(name)
    entry = next(
        (item for item in active["subagents"] if item.get("session") == session),
        None,
    )
    if entry is not None:
        return entry
    for item in subagent_records(name):
        if item.get("session") == session:
            return public_subagent(item)
    return None


def run_is_active(name):
    """Ein Lauf ist aktiv, solange Register oder tmux-Sitzung ihn führen.

    Das Register ist die Autorität für den Lebenszyklus: ``cmd_run`` legt den
    Eintrag vor der tmux-Sitzung an. Deshalb gilt ein Registereintrag im
    Zustand ``starting``/``running`` auch dann als aktiv, wenn die Sitzung noch
    nicht sichtbar ist. Ein beendeter Läufer setzt den Eintrag auf ``finished``;
    ohne Registereintrag entscheidet wie bisher die tmux-Sitzung (F10).
    """
    if vibe.run_state(name).get("running"):
        return True
    record = vibe.run_registry().latest(
        # Interne Pfadauflösung des Schwestermoduls; eine öffentliche
        # Entsprechung gibt es dort nicht, nur ihre Verwendung.
        project=vibe._real(vibe.ppath(name))  # pylint: disable=protected-access
    )
    return bool(record and record.get("state") in vibe_runs.LIVE_STATES)


def opencode_password():
    """Liest das opencode-Serverkennwort; es wird nie zurückgegeben oder geloggt."""
    try:
        with open(
            os.path.join(vibe_paths.current().runtime, "opencode.password"), encoding="utf-8"
        ) as handle:
            return handle.read().strip()
    except OSError:
        return ""


def steer_server_url(value):
    """Prüft eine Server-URL aus der Serverdatei eines Laufs (B13).

    Akzeptiert werden ausschließlich Loopback-Ziele über HTTP mit gültigem
    Port. Alles andere liefert ``None``; der Aufrufer fällt dann auf den
    bisherigen gemeinsamen Server zurück.
    """
    try:
        target = urlparse(str(value or ""))
        port = target.port
    except ValueError:
        return None
    if target.scheme != "http":
        return None
    if (target.hostname or "").lower() not in LOOPBACK_HOSTS:
        return None
    if not port or not 1 <= port <= 65535:
        return None
    return target


def steer_endpoint(name):
    """Ziel-URL und Kennwort für eine Zusatzanweisung an den aktiven Lauf.

    B13: Ein Lauf ohne erreichbaren gemeinsamen Server schreibt seinen privaten
    Server nach ``<Laufprotokoll>.server.json``. Nur deren Loopback-URL wird
    angenommen; das Kennwort stammt aus der dort genannten Datei. Fehlt eine
    gültige Serverdatei, bleibt der bisherige Pfad unverändert.
    """
    path = str(vibe.logpath(name)) + ".server.json"
    try:
        with open(path, encoding="utf-8") as handle:
            data = json.load(handle)
    except (OSError, ValueError):
        data = None
    if isinstance(data, dict) and steer_server_url(data.get("url")) is not None:
        password = ""
        password_file = data.get("password_file")
        if isinstance(password_file, str) and password_file:
            try:
                with open(password_file, encoding="utf-8") as handle:
                    password = handle.read().strip()
            except OSError:
                password = ""
        return data.get("url"), password or opencode_password()
    return vibe_paths.current().opencode_url, opencode_password()


def deliver_steer(target_url, session, text, password):
    """Übergibt eine Zusatzanweisung per HTTP an den opencode-Server.

    Erfolg nur bei einer 2xx-Antwort mit gültiger Basic-Auth. Der Rückgabewert
    enthält nie das Kennwort.
    """
    target = urlparse(target_url)
    host = target.hostname or "127.0.0.1"
    port = target.port or 80
    if not session or any(
        char not in "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789_-"
        for char in session
    ):
        return False, "Die Session-ID des Agenten ist ungültig."
    credential = base64.b64encode(("opencode:" + password).encode("utf-8")).decode("ascii")
    # opencode v2 nimmt neue Eingaben über /api/session/<id>/prompt mit dem
    # Feld ``text`` an. /message ist die reine Leseroute.
    payload = json.dumps({"text": text}, ensure_ascii=False).encode("utf-8")
    connection = http.client.HTTPConnection(host, port, timeout=8)
    try:
        connection.request(
            "POST",
            "/api/session/" + quote(session, safe="") + "/prompt",
            body=payload,
            headers={
                "Content-Type": "application/json",
                "Authorization": "Basic " + credential,
            },
        )
        response = connection.getresponse()
        response.read()
        if 200 <= response.status < 300:
            return True, ""
        return (
            False,
            f"Der opencode-Server hat die Zusatzanweisung abgelehnt (HTTP {response.status}).",
        )
    except (OSError, http.client.HTTPException) as error:
        return False, "Der opencode-Server ist nicht erreichbar: " + str(error)
    finally:
        connection.close()


def steer_project(name, text, session=None):
    """Prüft und übermittelt eine Zusatzanweisung an den laufenden Agenten.

    AP14: Ohne ``session`` geht die Anweisung an die Hauptsession des aktiven
    Laufs (F19-Verhalten). Mit ``session`` wird genau diese Session beliefert,
    wenn sie die Hauptsession des Laufs oder die Session eines erfassten oder
    live bekannten Subagenten des aktiven Laufs ist; fremde Sessions werden
    ohne Zustellung mit verständlicher Meldung abgelehnt.
    """
    text = str(text or "").strip()
    if not text:
        return False, "Bitte eine Zusatzanweisung eingeben."
    if len(text) > STEER_MAX_CHARS:
        return False, f"Die Zusatzanweisung ist länger als {STEER_MAX_CHARS} Zeichen."
    # F20: Bei Pi gibt es keine fortsetzbare Session, an die die Anweisung
    # gehen könnte. Die Auswahl wird vor dem Session-Bezug geprüft; eine
    # unlesbare/unbekannte Auswahl verhält sich wie bisher (opencode).
    try:
        selected = vibe_harness.read_selection(vibe_paths.current().state)
    except vibe_harness.HarnessError:
        selected = "opencode"
    if not vibe_harness.supports(selected, "steer"):
        return False, (
            "Zusatzanweisungen sind bei Pi nicht möglich: Pi läuft im "
            "Print-Modus (--no-session) ohne fortsetzbare Session; die "
            "Anweisung kann nicht an den Agenten übermittelt werden."
        )
    if not run_is_active(name):
        return (
            False,
            "Kein aktiver Lauf: Eine Zusatzanweisung ist nur während der Ausführung möglich.",
        )
    state = subagents_of(name)
    target = state.get("session") or ""
    records = subagent_records(name)
    if session:
        # AP14: Zielgenaue Zustellung an Haupt- oder Subagentensession des
        # aktiven Laufs. Fremde Sessions werden nie beliefert. GH-104: Auch
        # ein beendeter Subagent bleibt als erfasste Session im Verlauf
        # adressierbar, damit zielgenaue Anweisungen nicht plötzlich brechen.
        session = str(session).strip()
        tracked_sessions = {
            entry.get("session") for entry in state.get("subagents") or [] if entry.get("session")
        }
        tracked_sessions.update(item.get("session") for item in records if item.get("session"))
        if session == target or session in tracked_sessions:
            target = session
        else:
            return False, (
                "Die angegebene Session gehört weder zur Hauptsession des "
                "Laufs noch zu einem erfassten Subagenten; die Anweisung "
                "wurde nicht gesendet."
            )
    if not target:
        return (
            False,
            "Die Session des laufenden Agenten ist nicht erfasst; die Anweisung wurde nicht gesendet.",
        )
    # B13: Ziel und Kennwort kommen zuerst aus der Serverdatei des aktiven
    # Laufs; ohne gültige Datei bleibt der bisherige gemeinsame Server.
    target_url, password = steer_endpoint(name)
    if not password:
        return (
            False,
            "Der opencode-Server ist nicht für Zusatzanweisungen angemeldet (Kennwortdatei fehlt).",
        )
    delivered, detail = deliver_steer(target_url, target, text, password)
    if not delivered:
        return False, detail
    marker = " ".join(text.split())
    # Protokollmarker und Rückmeldung nennen das Ziel (Reviewrunde 1).
    agent = next(
        (
            item.get("agent")
            for item in records
            if item.get("session") == target and item.get("agent")
        ),
        "",
    )
    label = f"{agent} ({target})" if agent else target
    try:
        with open(vibe.logpath(name), "a", encoding="utf-8") as handle:
            handle.write(
                "\n[Dashboard] Zusatzanweisung an " + label + " übermittelt: " + marker + "\n"
            )
    except OSError:
        # Die Zustellung ist erfolgt; ein nicht schreibbares Protokoll ändert
        # daran nichts und wird nicht als Fehlschlag vorgetäuscht.
        pass
    return True, f"Zusatzanweisung an {label} übermittelt."


def start_continue(name, instruction=None):
    """AP14: Startet den Lauf erneut und setzt die erfasste Session fort.

    Fortsetzen ist nur bei gestopptem Lauf und nur mit einer in der
    Zustandsdatei erfassten Hauptsession möglich; der Harness muss die
    Fähigkeit unterstützen (Pi im Print-Modus kann das nicht).
    """
    if run_is_active(name):
        return False, (
            "Fortsetzen ist nur bei gestopptem Lauf möglich; für dieses "
            "Projekt läuft bereits ein Lauf."
        )
    state = vibe_runs.load_subagent_state(vibe_runs.subagent_state_path(vibe.logpath(name)))
    session = str(state.get("session") or "").strip()
    if not session:
        return False, (
            "Keine erfasste Session zum Fortsetzen: Der letzte Lauf hat keine Session hinterlassen."
        )
    try:
        selected = vibe_harness.read_selection(vibe_paths.current().state)
    except vibe_harness.HarnessError:
        selected = "opencode"
    if not vibe_harness.supports(selected, "continue"):
        return False, (
            "Fortsetzen ist bei Pi nicht möglich: Pi läuft im Print-Modus "
            "(--no-session) ohne fortsetzbare Session; es wurde nichts "
            "gestartet."
        )
    # AP4 (T-W1): Hat die Session einen Worktree-/Paket-Anhang, wird der
    # Paket-Hinweis an den Läufer weitergereicht (Reattach über die Registry).
    entry = vibe_runs.SessionRegistry(vibe_paths.current().runtime).get(session)
    resume_package = ""
    if entry and str(entry.get("package_id") or "").strip():
        resume_package = str(entry["package_id"]).strip()
    return vibe_services.capture(
        vibe.cmd_run,
        name,
        continue_session=session,
        resume_package=resume_package or None,
        instruction=instruction or None,
    )


def session_resume_supported():
    """AP19: Fortsetzen ist eine Harness-Fähigkeit; Fehler gelten als "nein".

    Dieselbe Fähigkeitsprüfung wie in ``start_continue``. Eine unlesbare oder
    unbekannte Auswahl darf hier nicht still als opencode durchgehen: ohne
    verlässliche Angabe wird konservativ ``False`` gemeldet.
    """
    try:
        selected = vibe_harness.read_selection(vibe_paths.current().state)
    except vibe_harness.HarnessError:
        return False
    return bool(vibe_harness.supports(selected, "continue"))


def sessions_packages(project):
    """GH-99: Paketkontext aus den gespeicherten Session-Zuordnungen.

    Maßgeblich ist allein ``sessions`` am Paketdatensatz, nie der Anzeigename
    einer Session. Jedes Paket erscheint, auch wenn seine Liste leer ist; eine
    bereinigte Session taucht damit in keiner Ansicht mehr auf.
    """
    try:
        records = vibe.vibe_tickets.load(project)
    except (OSError, ValueError):
        records = []
    packages = []
    for record in records:
        pid = str(record.get("id") or "")
        if not pid:
            continue
        packages.append(
            {
                "id": pid,
                "title": str(record.get("title") or ""),
                "sessions": vibe.vibe_tickets.sessions_of(record),
            }
        )
    return packages


CONTINUE_ACTIVE_MESSAGE = (
    "Fortsetzen ist nur bei gestopptem Lauf möglich; für dieses Projekt läuft bereits ein Lauf."
)
CONTINUE_PI_MESSAGE = (
    "Fortsetzen ist bei Pi nicht möglich: Pi läuft im Print-Modus "
    "(--no-session) ohne fortsetzbare Session; es wurde nichts gestartet."
)
CONTINUE_NO_PACKAGE_MESSAGE = "Kein offenes Arbeitspaket bereit; es wurde nichts gestartet."


def _continue_ticket_records(project):
    """Liest den Ticketspeicher; ein fehlender/kaputter Speicher gilt als leer."""
    try:
        return vibe_tickets.load(project)
    except (OSError, ValueError):
        return []


def _continue_recorded_package(entry, records, session=""):
    """Gespeicherte Paketkennung einer Session aus Register oder Ticketspeicher."""
    pid = str((entry or {}).get("package_id") or "").strip()
    if pid:
        return pid
    if session:
        for record in records:
            if session in vibe_tickets.sessions_of(record):
                found = str(record.get("id") or "").strip()
                if found:
                    return found
    return ""


def _continue_package_view(project, package_id, records=None):
    """Anzeigeobjekt ``{"id","title"}`` einer gespeicherten Paketkennung."""
    pid = str(package_id or "").strip()
    if not pid:
        return None
    if records is None:
        records = _continue_ticket_records(project)
    record = vibe_tickets.find(records, pid)
    title = str(record.get("title") or "") if record else ""
    return {"id": pid, "title": title}


def _continue_target_package(project, prefer="", cache=None):
    """Nächstes bereites Paket ohne Schreibzugriff auf den Projektzustand.

    ``select_package`` schreibt normalerweise ``.vibe/tmp/next-package.json``;
    die Vorschau lenkt das in ein temporäres Verzeichnis um.
    """
    key = str(prefer or "")
    if cache is not None and key in cache:
        cached = cache[key]
        return dict(cached) if cached else None
    selected = None
    try:
        with tempfile.TemporaryDirectory(prefix="vibe-continue-preview-") as tmp:
            selected = vibe_packages.select_package(
                project,
                prefer=key,
                state_path=os.path.join(tmp, "next-package.json"),
            )
    except (OSError, ValueError):
        selected = None
    view = None
    if selected:
        view = {
            "id": str(selected.get("id") or ""),
            "title": str(selected.get("title") or ""),
        }
    if cache is not None:
        cache[key] = dict(view) if view else None
    return view


def _continue_selected_harness():
    """Aktuelle Harness-Auswahl; Lesefehler fallen wie in start_continue zurück."""
    try:
        return vibe_harness.read_selection(vibe_paths.current().state)
    except vibe_harness.HarnessError:
        return "opencode"


def _continue_plan(
    project, recorded_package, requested_session, selected_harness, cache=None, records=None
):
    """Ermittelt Modus, Zielpaket und effektive Session aus derselben Auswahl."""
    target = _continue_target_package(project, prefer=recorded_package, cache=cache)
    if target is None:
        return "none", None, ""
    if not recorded_package or target["id"] == recorded_package:
        return "resume", target, requested_session
    if records is None:
        records = _continue_ticket_records(project)
    stored = ""
    try:
        stored = str(vibe_tickets.resume_session(project, target["id"]) or "")
    except (OSError, ValueError):
        stored = ""
    if stored and selected_harness != "pi":
        return "resume", target, stored
    return "new", target, ""


def continue_preview(name, session=None):
    """Vorschau auf einen Fortsetzen-Start ohne jede Nebenwirkung.

    Prüft dieselben Ablehnungsgründe wie ``POST /api/sessions`` (continue)
    bzw. ``POST /api/continue``, ermittelt Zielpaket und Modus mit derselben
    Paketauswahl wie der Läufer und startet nichts.
    """
    result = {
        "ok": False,
        "mode": "none",
        "session": "",
        "package": None,
        "session_package": None,
        "message": "",
    }
    if vibe_demo.is_demo_project(name):
        result["message"] = vibe_demo.AGENT_MESSAGE
        return result
    project = vibe._real(vibe.ppath(name))  # pylint: disable=protected-access
    records = _continue_ticket_records(project)
    runtime = vibe_paths.current().runtime
    registry = vibe_runs.SessionRegistry(runtime)
    requested_in = str(session or "").strip()
    if requested_in:
        entry = registry.get(requested_in)
        if not entry or os.path.realpath(str(entry.get("project") or "")) != project:
            result["message"] = (
                f"Session '{requested_in}' ist für Projekt '{name}' nicht im Register."
            )
            return result
        recorded = _continue_recorded_package(entry, records, requested_in)
        result["session_package"] = _continue_package_view(project, recorded, records)
        if run_is_active(name):
            result["message"] = CONTINUE_ACTIVE_MESSAGE
            return result
        if not session_resume_supported():
            result["message"] = CONTINUE_PI_MESSAGE
            return result
        requested = requested_in
        selected = _continue_selected_harness()
    else:
        if run_is_active(name):
            result["message"] = CONTINUE_ACTIVE_MESSAGE
            return result
        state = vibe_runs.load_subagent_state(vibe_runs.subagent_state_path(vibe.logpath(name)))
        captured = str(state.get("session") or "").strip()
        if not captured:
            result["message"] = (
                "Keine erfasste Session zum Fortsetzen: Der letzte Lauf hat "
                "keine Session hinterlassen."
            )
            return result
        entry = registry.get(captured)
        if entry and os.path.realpath(str(entry.get("project") or "")) != project:
            entry = None
        recorded = _continue_recorded_package(entry, records, captured)
        result["session_package"] = _continue_package_view(project, recorded, records)
        selected = _continue_selected_harness()
        if not vibe_harness.supports(selected, "continue"):
            result["message"] = CONTINUE_PI_MESSAGE
            return result
        requested = captured
    mode, target, effective = _continue_plan(
        project, recorded, requested, selected, records=records
    )
    result["mode"] = mode
    result["package"] = target
    if mode == "none":
        result["message"] = CONTINUE_NO_PACKAGE_MESSAGE
        return result
    result["ok"] = True
    result["session"] = effective
    result["message"] = ""
    return result


def reload_ui_data():
    """Lädt ui.json nach einer security-Aktion neu; Erfolg als boolescher Wert.

    Eine dann defekte Datei ist praktisch ausgeschlossen (save schreibt
    atomar und validiert vorher); sie wird gemeldet statt still als leer
    behandelt zu werden — Allowlist/Kennwort würden sonst unbemerkt weichen.
    """
    try:
        data = vibe_ui_config.load(vibe_paths.current().state)
    except vibe_ui_config.ConfigError:
        return False
    UI_DATA.clear()
    UI_DATA.update(data)
    return True


def restart_required(port=None, bind=None):
    """Markiert geplante Port-/Bind-Änderungen, die erst nach Neustart wirken.

    ui.json kann jederzeit Port und Bind verschieben; der laufende Server
    hält die Werte seines Starts. weicht der geplante Zustand vom laufenden
    ab, zeigt die Oberfläche den Neustart-Hinweis. ``port``/``bind`` sind die
    Werte des laufenden Servers; ohne Angabe gilt der aufgelöste Zustand.
    """
    paths = vibe_paths.current()
    port = paths.ui_port if port is None else port
    bind = paths.ui_bind if bind is None else bind
    next_port = UI_DATA.get("ui_port") if UI_DATA.get("ui_port") is not None else port
    next_bind = UI_DATA.get("ui_bind") if UI_DATA.get("ui_bind") is not None else bind
    return next_port != port or next_bind != bind


def security_data(port=None, bind=None):
    """Zugriffssicherheit als Ansichtsobjekt, ohne Kennwort- oder Hash-Auskunft."""
    paths = vibe_paths.current()
    port = paths.ui_port if port is None else port
    bind = paths.ui_bind if bind is None else bind
    return {
        "port": port,
        "bind": bind,
        "allowlist": list(UI_DATA.get("allowlist") or []),
        "password_set": bool(UI_DATA.get("password_hash")),
        "restart_required": restart_required(port, bind),
    }


# Schlüssel sind die deutschen Optionstexte, Werte ihre englischen Labels.
_ANSWER_OPTION_EN = {
    "Erneut prüfen": "Check again",
    "Lauf abbrechen": "Abort run",
    "Agent behebt die Befunde": "Agent fixes the findings",
    "Paket überspringen und Lauf fortsetzen": "Skip package and continue run",
}


def resolve_request_language(accept_language=None):
    """Effektive UI-Sprache für einen frischen Zustand verhandeln (GH-459).

    Eine gespeicherte Sprache in ui.json (in UI_DATA geladen) gewinnt immer.
    Fehlt sie, wählt der ``Accept-Language``-Header eine unterstützte Sprache
    und dieser Initialwert wird in ui.json gespeichert, damit Seiten-Meta,
    ``/api/language`` und Backend-Diagnosen dieselbe Sprache verwenden.
    Ohne unterstützte Locale bleibt der englische Standard ohne Schreiben.
    """
    current = UI_DATA.get("language")
    if current in vibe_ui_config.LANGUAGES:
        return current
    negotiated = vibe_ui_config.negotiate_language(accept_language)
    if negotiated not in vibe_ui_config.LANGUAGES:
        return vibe_ui_config.DEFAULT_LANGUAGE
    try:
        vibe_ui_config.save(vibe_paths.current().state, {**UI_DATA, "language": negotiated})
    except (vibe_ui_config.ConfigError, vibe_paths.ConfigError, OSError):
        return vibe_ui_config.DEFAULT_LANGUAGE
    UI_DATA["language"] = negotiated
    return negotiated


def language_data():
    """Globale Sprache aus UI_DATA als Ansichtsobjekt (AP21 v2).

    \u00dcber ui.json gesetzt und beim Start bzw. nach jedem Speichern in UI_DATA
    geladen. Fehlt der Wert, gilt der englische Standard — genau wie beim
    Rendern von index.html.
    """
    current = UI_DATA.get("language")
    if current not in vibe_ui_config.LANGUAGES:
        current = vibe_ui_config.DEFAULT_LANGUAGE
    return {
        "language": current,
        "languages": list(vibe_ui_config.LANGUAGES),
        "default": vibe_ui_config.DEFAULT_LANGUAGE,
    }


class RequestError(Exception):
    """Fehlerbearbeitung bei ungültiger Anfrage: HTTP-Status und Fehlercode."""

    def __init__(self, status, code, message):
        super().__init__(message)
        self.status = status
        self.code = code
        self.message = message


def known(n):
    """Prüft, ob es das Projekt gibt, und gibt den Namen unverändert zurück."""
    if n not in vibe.projects():
        raise AssertionError("Unbekanntes Projekt: " + n)
    return n


def demo_refusal(message):
    """Envelope-Ablehnung einer schreibenden Aktion auf dem Demo-Projekt.

    Der stabile Code steht zusätzlich oben in der Antwort, damit die
    Oberfläche ihn ohne Textvergleich auswerten kann (GH-295).
    """
    return (
        False,
        message,
        {
            "code": "demo_read_only",
            "error": {"code": "demo_read_only", "message": message},
        },
    )


def known_scope(s):
    """Erlaubt nur 'global' oder ein bekanntes Projekt."""
    if s != "global":
        known(s)
    return s


def _result_criteria_text(criteria):
    """Akzeptanzkriterien als einzeiliger Faktentext für den Agentenprompt."""
    if not criteria:
        return "UNBEKANNT"
    parts = []
    for item in criteria:
        checked = item.get("checked")
        mark = "x" if checked is True else (" " if checked is False else "?")
        parts.append("- [" + mark + "] " + str(item.get("text") or ""))
    return "; ".join(parts)


def _result_changes_text(changes):
    """Änderungszusammenfassung als Faktentext; ohne Beleg ausdrücklich unbekannt."""
    if not isinstance(changes, dict) or changes.get("source") == "unknown":
        return "UNBEKANNT"
    parts = ["source=" + str(changes.get("source") or "unknown")]
    if changes.get("commits") is not None:
        parts.append("commits=" + str(changes["commits"]))
    if changes.get("total_files") is not None:
        parts.append("files=" + str(changes["total_files"]))
    files = changes.get("files") or []
    if files:
        parts.append("(" + ", ".join(str(item) for item in files) + ")")
    return " ".join(parts)


def _result_euro(value):
    """Kostenbetrag wie im Kosten-Reiter (F12): vier Nachkommastellen und Einheit."""
    try:
        number = float(value)
    except (TypeError, ValueError):
        return str(value or "unbekannt")
    return f"{number:,.4f}".replace(",", "X").replace(".", ",").replace("X", ".") + " €"


def _result_cost_line(name, tid):
    """Kostenzeile des Pakets aus F12; leere Zeile, wenn keine Daten vorliegen."""
    try:
        data = vibe.costs_project(name)
    except (OSError, ValueError, KeyError):
        return ""
    for package in data.get("packages") or []:
        if str(package.get("id") or "") != str(tid):
            continue
        return (
            "Paket "
            + str(tid)
            + ": "
            + _result_euro(package.get("cost"))
            + (" (" + str(data.get("currency") or "EUR") + ")")
        )
    return ""


def _result_fact_text(value):
    """Nutzbarer Faktentext; leere Werte und der Platzhalter entfallen."""
    if value is None:
        return ""
    text = str(value).strip()
    if not text or text == "UNBEKANNT":
        return ""
    return text


def _result_agent_facts(info, cost_line=""):
    """Fakten für den Entwurfs-Prompt aus der deterministischen Ergebnisansicht.

    Leere, nur aus Leerzeichen bestehende oder als ``UNBEKANNT`` markierte
    Werte werden nicht übergeben; der Prompt enthält so keine leeren
    Debug-/Platzhalterzeilen.
    """
    summary = info.get("summary")
    applied = summary.get("applied") if isinstance(summary, dict) else ""
    candidates = {
        "title": info.get("title"),
        "type": info.get("type"),
        "state": info.get("state"),
        "updated": info.get("updated"),
        "commit": info.get("commit"),
        "test": info.get("test"),
        "pull_request": info.get("pr_url"),
        "blocked_reason": info.get("blocked_reason"),
        "waiting_note": info.get("waiting_note"),
        "changes": _result_changes_text(info.get("changes")),
        "criteria": _result_criteria_text(info.get("criteria")),
        "summary": applied,
    }
    if cost_line:
        candidates["costs"] = cost_line
    facts = {}
    for key, value in candidates.items():
        text = _result_fact_text(value)
        if text:
            facts[key] = text
    return facts


def team_names():
    """Namen der globalen Teams für Prüfungen und Auswahlfelder."""
    try:
        agents = [
            row["name"]
            for row in vibe.agents_all()
            if isinstance(row, dict) and row.get("scope") == "global" and row.get("name")
        ]
        return [
            team["name"]
            for team in vibe.list_teams(vibe_paths.current().state, agents, vibe.vibe_agent_name())
        ]
    except Exception:  # noqa: BLE001; pylint: disable=broad-exception-caught
        return [vibe.DEFAULT_TEAM]


def team_result(ok, message):
    """Antwort der Team-Endpunkte: Status und aktuelle Teamansicht."""
    answer = {"ok": bool(ok), "message": str(message)}
    try:
        answer.update(vibe_services.teams_info(vibe))
    except Exception as error:  # noqa: BLE001; pylint: disable=broad-exception-caught
        if ok:
            return {"ok": False, "message": "Teamansicht nicht lesbar: " + str(error)}
        return answer
    answer["ok"] = bool(ok)
    answer["message"] = str(message)
    return answer


# ---------- AP22: Paritäts-Endpunkte über den bestehenden Diensten ----------
# Die neuen Endpunkte lesen und schreiben ausschließlich über vibe_gates, das
# Laufregister und die bestehende Projekt-/Emulatorlogik. Sie ändern kein
# bestehendes Verhalten; Fachfehler kommen als 200 {"ok": false, "message": …}
# zurück (wie /api/ticket), damit die neue UI sie einheitlich behandeln kann.


def _currency_view():
    """F34: Anzeigewährung und Umrechnung, ohne Zugriffsgeheimnisse."""
    try:
        cleaned = vibe_ui_config.validate(
            {
                "currency": UI_DATA.get("currency") or vibe_ui_config.DEFAULT_CURRENCY,
                "usd_rate": (
                    UI_DATA.get("usd_rate")
                    if UI_DATA.get("usd_rate") is not None
                    else vibe_ui_config.DEFAULT_USD_RATE
                ),
            }
        )
    except vibe_ui_config.ConfigError:
        cleaned = {}
    return {
        "ok": True,
        "currency": cleaned.get("currency", vibe_ui_config.DEFAULT_CURRENCY),
        "usd_rate": cleaned.get("usd_rate", vibe_ui_config.DEFAULT_USD_RATE),
    }


def _gate_value(key, raw):
    """Normierte Schranke: ``(wert, problem)``; None bei leerem Projektwert."""
    if raw is None or (isinstance(raw, str) and not raw.strip()):
        return None, ""
    try:
        return vibe_gates.validate(key, raw), ""
    except ValueError as error:
        return None, str(error)


def _gates_view(project=None):
    """AP22/F34: wirksame Schranken samt Default, Global und Override.

    ``gates`` bleibt rückwärtskompatibel (``value``/``origin``) und trägt F34
    zusätzlich ``default``, ``global`` und ``override`` je Schranke.
    """
    folder = vibe.ppath(project) if project else None
    result = vibe_gates.gates_view(vibe_paths.current().state, folder)
    global_data, _problem = vibe_gates.load(vibe_paths.current().state)
    env_data = (
        vibe_storage.read_env_file(os.path.join(folder, ".vibe", "project.env")) if folder else {}
    )
    gates, defaults, overrides, globals_ = {}, {}, {}, {}
    for key, default in vibe_gates.DEFAULTS.items():
        entry = dict(result["gates"][key])
        global_value, _ = _gate_value(key, global_data.get(key))
        override, _ = _gate_value(key, env_data.get(vibe_gates.PROJECT_ENV_KEYS[key]))
        entry.update({"default": default, "global": global_value, "override": override})
        gates[key] = entry
        defaults[key] = default
        globals_[key] = global_value
        overrides[key] = override
    answer = {
        "ok": True,
        "project": project,
        "gates": gates,
        "defaults": defaults,
        "overrides": overrides,
        "global": globals_,
        "lines": vibe_gates.describe(vibe_paths.current().state, folder),
    }
    if result["problems"]:
        answer["problems"] = result["problems"]
    return answer


def _gates_batch_set(project, values):
    """F34: alle Schranken einer Charge prüfen, dann erst schreiben.

    Ein leerer Wert entfernt im Projektkontext den Override; global ist er
    ungültig. Bei auch nur einem Fehler wird weder gates.json noch project.env
    verändert.
    """
    if not isinstance(values, dict) or not values:
        return {"ok": False, "message": "Keine Schrankenwerte übergeben"}
    parsed = {}
    for key, raw in values.items():
        if key not in vibe_gates.DEFAULTS:
            return {"ok": False, "message": "Unbekannte Schranke: " + str(key)}
        value, problem = _gate_value(key, raw)
        if problem:
            return {"ok": False, "message": problem}
        if value is None and not project:
            return {"ok": False, "message": f"Schranke '{key}' darf global nicht leer sein"}
        parsed[key] = value
    try:
        if project:
            known(project)
            env_values = {
                vibe_gates.PROJECT_ENV_KEYS[key]: (value if value is not None else None)
                for key, value in parsed.items()
            }
            vibe.set_env_values(project, env_values, quote=False)
        else:
            for key, value in parsed.items():
                vibe_gates.save(vibe_paths.current().state, key, value)
    except (AssertionError, ValueError, OSError) as error:
        return {"ok": False, "message": str(error)}
    return _gates_view(project)


def _gates_set(key, value, project=None):
    """AP22: Schranke setzen — global oder als Projekt-Override.

    Erst prüfen, dann schreiben: eine unbekannte Schranke oder ein ungültiger
    Wert lässt both die globale Datei als auch project.env unverändert. Ein
    leerer Wert mit Projekt entfernt die Zeile (Rückfall auf Voreinstellung).
    """
    raw = "" if value is None else str(value)
    if key not in vibe_gates.DEFAULTS:
        return {"ok": False, "message": "Unbekannte Schranke: " + str(key)}
    removing = bool(project) and not raw.strip()
    parsed = None
    if not removing:
        try:
            parsed = vibe_gates.validate(key, raw)
        except ValueError as error:
            return {"ok": False, "message": str(error)}
    try:
        if project:
            # known() nur bei angegebenem Projekt: ungültige Namen dürfen
            # keine project.env eines fremden oder erfundenen Projekts schreiben.
            known(project)
            env_key = vibe_gates.PROJECT_ENV_KEYS[key]
            vibe.set_env_values(project, {env_key: parsed if not removing else None}, quote=False)
        else:
            vibe_gates.save(vibe_paths.current().state, key, parsed)
    except (AssertionError, ValueError, OSError) as error:
        return {"ok": False, "message": str(error)}
    return _gates_view(project or None)


def _runs_view():
    """AP22: Registerzeilen, neueste zuerst, mit Effektivzustand je Eintrag.

    Das Register selbst wird nicht umgeschrieben; nur die Anzeige ersetzt
    einen verwaisten Live-Zustand durch ``ended`` wie ``run_state``.
    """
    records = []
    for record in reversed(vibe.run_registry().all()):
        item = dict(record)
        state = item.get("state")
        if state in vibe_runs.LIVE_STATES:
            session = str(item.get("session") or "")
            live = (
                vibe.tmux_session_state(
                    session,
                    own_socket=True,
                    tmux_tmpdir=item.get("tmux_tmpdir") or None,
                )
                if session
                else None
            )
            item["state"] = vibe_runs.effective_run_state(state, live)
        records.append(item)
    return {"ok": True, "records": records}


def _runs_cleanup():
    """F34: abgeschlossene Registereinträge entfernen, Live-Läufe behalten."""
    result = vibe.run_registry().cleanup_completed()
    removed, remaining = result["removed"], result["remaining"]
    return {
        "ok": True,
        **result,
        "message": f"{removed} abgeschlossene Läufe entfernt, {remaining} bleiben im Register",
    }


def _runs_prune():
    """AP22: Spiegel von cmd_runs('prune') — nur das Register aufräumen.

    Eine tmux-Sitzung wird niemals beendet. Nur verwaiste Live-Einträge
    (Sitzung nachweislich beendet) werden über registry.finish abgeschlossen;
    nicht prüfbare und laufende Sitzungen bleiben unverändert. Die Zeilen
    entsprechen wörtlich den CLI-Meldungen.
    """
    registry = vibe.run_registry()
    ended = running = unknown = 0
    lines = []
    for record in registry.all():
        if record.get("state") not in vibe_runs.LIVE_STATES:
            continue
        run_id = record.get("id") or "?"
        session = str(record.get("session") or "")
        if not session:
            lines.append(f"Unverändert: {run_id} (keine Sitzungsangabe, nicht prüfbar)")
            unknown += 1
            continue
        live = vibe.tmux_session_state(
            session, own_socket=True, tmux_tmpdir=record.get("tmux_tmpdir") or None
        )
        if live is None:
            lines.append(f"Unverändert: {run_id} (Sitzung {session} nicht prüfbar)")
            unknown += 1
            continue
        if live:
            lines.append(f"Läuft weiter: {run_id} (Sitzung {session})")
            running += 1
            continue
        registry.finish(run_id, exit_code=None, state="ended")
        lines.append(f"Verwaist beendet: {run_id} (Sitzung {session} fehlt)")
        ended += 1
    lines.append(
        f"{ended} verwaiste Einträge beendet, {running} laufen weiter, {unknown} nicht prüfbar."
    )
    return {"ok": True, "ended": ended, "running": running, "unknown": unknown, "lines": lines}


def _sessions_set(action, limit, project=None):
    """AP22/F34: Sitzungslimit setzen — global oder für ein Projekt.

    Erst prüfen, dann schreiben: ein ungültiger Wert lässt sessions.json
    unverändert. ``SessionRegistry.set_limit``/``set_project_limit``
    validieren selbst inklusiv (1..SESSION_LIMIT_MAX); die Vorprüfung liefert
    nur eine Meldung in der UI-Sprache (GH-412), statt einen ValueError in
    eine 400 zu übersetzen. Der 'continue'-Pfad bleibt bewusst unangetastet
    im Generic-Handler weiter unten.
    """
    language = vibe_packages.ui_language(None)
    if action != "limit":
        return {
            "ok": False,
            "message": (
                "Unknown action for /api/sessions: expected 'continue' or 'limit'."
                if language == "en"
                else "Unbekannte Aktion für /api/sessions: 'continue' oder 'limit' erwartet."
            ),
        }
    if (
        isinstance(limit, bool)
        or not isinstance(limit, int)
        or not 1 <= limit <= vibe_runs.SESSION_LIMIT_MAX
    ):
        return {
            "ok": False,
            "message": (
                f"Session limit must be between 1 and {vibe_runs.SESSION_LIMIT_MAX}: {limit!r}"
                if language == "en"
                else f"Session-Limit muss 1 bis {vibe_runs.SESSION_LIMIT_MAX} sein: {limit!r}"
            ),
        }
    try:
        registry = vibe_runs.SessionRegistry(vibe_paths.current().runtime)
        if project:
            value = registry.set_project_limit(vibe.ppath(project), limit)
        else:
            value = registry.set_limit(limit)
    except (ValueError, OSError) as error:
        return {"ok": False, "message": str(error)}
    if language == "en":
        message = (
            f"Session limit set for project '{project}' to {value}"
            if project
            else f"Session limit set globally to {value}"
        )
    else:
        scope = f"für Projekt '{project}'" if project else "global"
        message = f"Session-Limit {scope} auf {value} gesetzt"
    return {
        "ok": True,
        "limit": int(value),
        "project": project,
        "message": message,
    }


def _emu(action):
    """AP22: Emulator-Skript eines Android-Projekts im Hintergrund starten.

    Der Skriptpfad wird aus dem Projektpfad abgeleitet, nie aus dem Request;
    Popen bekommt eine Argumentliste, es wird keine Shell-Zeichenkette aus
    Benutzerdaten gebaut (dieselbe Disziplin wie vibe_services.verify_bg).
    """
    if action not in ("start", "stop"):
        return False, "Unbekannte Emulator-Aktion (start|stop)"
    project = next((n for n in vibe.projects() if vibe.ptype(n) == "android"), None)
    if not project:
        return False, "Kein Android-Projekt vorhanden"
    folder = vibe.ppath(project)
    script = os.path.join(folder, "scripts", "emulator-" + action + ".sh")
    if not os.path.isfile(script):
        return False, "Emulator-Skript fehlt: " + script
    log_path = os.path.join(vibe_paths.current().runtime, "emulator-" + project + ".log")
    try:
        # Bewusster Hintergrundstart: die Antwort wartet nicht auf das Skript.
        with open(log_path, "a", encoding="utf-8") as log:
            log.write("$ bash " + script + "\n")
            log.flush()
            subprocess.Popen(  # pylint: disable=consider-using-with
                ["bash", script], cwd=folder, stdout=log, stderr=subprocess.STDOUT
            )
    except OSError as error:
        return False, "Emulator konnte nicht gestartet werden: " + str(error)
    return True, ("Emulator gestartet" if action == "start" else "Emulator gestoppt")


def shutdown_server(delay=0.2):
    """Beendet den Annahme-Loop aus einem eigenen Thread.

    ``shutdown()`` darf nicht aus dem Thread aufgerufen werden, der
    ``serve_forever()`` ausführt. Der Hauptthread schließt danach den Server
    und wartet auf die Handler; aktive Streams sehen ``STOP``.
    """
    if delay:
        time.sleep(delay)
    if SRV is not None:
        with contextlib.suppress(Exception):
            SRV.shutdown()


def request_stop(_signum=None, _frame=None):
    """Signalhandler: keine Prozessabbrüche mitten in einer Antwort."""
    STOP.set()
    threading.Thread(target=shutdown_server, kwargs={"delay": 0}, daemon=True).start()


# ---------- WEB-001: Routentabellen und Dispatcher ----------
# Jeder Eintrag nennt den Handler als Methode an ``H``. ``public`` überspringt
# die Token-Prüfung, ``no_body`` liest keinen JSON-Body, ``envelope`` baut für
# generische POST-Aktionen die (ok, message, extra)-Antwort zentral im
# Dispatcher. Die Tabellen bleiben bewusst Modul-Literale mit festen Pfaden.
Route = namedtuple("Route", "handler public no_body envelope", defaults=(False, False, True))

GET_ROUTES = {
    "/": Route("_get_page", public=True),
    "/api/health": Route("_get_health", public=True),
    "/api/security": Route("_get_security"),
    "/api/language": Route("_get_language"),
    "/api/demo": Route("_get_demo"),
    "/api/ui_settings": Route("_get_ui_settings"),
    "/api/settings": Route("_get_settings"),
    "/api/projects": Route("_get_projects"),
    "/api/run-state": Route("_get_run_state"),
    "/api/sessions": Route("_get_sessions"),
    "/api/continue-preview": Route("_get_continue_preview"),
    "/api/subagents": Route("_get_subagents"),
    "/api/subagent-output": Route("_get_subagent_output"),
    "/api/project": Route("_get_project"),
    "/api/roots": Route("_get_roots"),
    "/api/fs": Route("_get_fs"),
    "/api/agents": Route("_get_agents"),
    "/api/project-agents": Route("_get_project_agents"),
    "/api/teams": Route("_get_teams"),
    "/api/project-team": Route("_get_project_team"),
    "/api/costs": Route("_get_costs"),
    "/api/agent": Route("_get_agent"),
    "/api/vibe_agent": Route("_get_vibe_agent"),
    "/api/mcp": Route("_get_mcp"),
    "/api/mcp_entry": Route("_get_mcp_entry"),
    "/api/types": Route("_get_types"),
    "/api/guide": Route("_get_guide"),
    "/api/result": Route("_get_result"),
    "/api/agents_file": Route("_get_agents_file"),
    "/api/global_agents_file": Route("_get_global_agents_file"),
    "/api/priority": Route("_get_priority"),
    "/api/doctor": Route("_get_doctor"),
    "/api/questions": Route("_get_questions"),
    "/api/chat": Route("_get_chat"),
    "/api/autonomous": Route("_get_autonomous"),
    "/api/harness": Route("_get_harness"),
    "/api/setup": Route("_get_setup"),
    "/api/setup/opencode": Route("_get_setup_opencode"),
    "/api/setup/vibe_agent": Route("_get_setup_vibe_agent"),
    "/api/setup/security": Route("_get_setup_security"),
    "/api/guides": Route("_get_guides"),
    "/api/gates": Route("_get_gates"),
    "/api/runs": Route("_get_runs"),
    "/api/verify": Route("_get_verify"),
    "/api/paths": Route("_get_paths"),
    "/api/server": Route("_get_server"),
    "/api/stream": Route("_get_stream"),
}

POST_ROUTES = {
    "/api/login": Route("_post_login", public=True, envelope=False),
    "/api/logout": Route("_post_logout", no_body=True, envelope=False),
    "/api/ui_settings": Route("_post_ui_settings", envelope=False),
    "/api/settings": Route("_post_settings", envelope=False),
    "/api/language": Route("_post_language", envelope=False),
    "/api/demo": Route("_post_demo", envelope=False),
    "/api/sessions": Route("_post_sessions"),
    "/api/teams": Route("_post_teams", envelope=False),
    "/api/project-team": Route("_post_project_team", envelope=False),
    "/api/ticket": Route("_post_ticket"),
    "/api/gates": Route("_post_gates", envelope=False),
    "/api/runs": Route("_post_runs", envelope=False),
    "/api/emu": Route("_post_emu", envelope=False),
    "/api/package": Route("_post_package", envelope=False),
    "/api/agents": Route("_post_agents"),
    "/api/security": Route("_post_security"),
    "/api/steer": Route("_post_steer"),
    "/api/continue": Route("_post_continue"),
    "/api/run": Route("_post_run"),
    "/api/stop": Route("_post_stop"),
    "/api/verify": Route("_post_verify"),
    "/api/verify-scripts": Route("_post_verify_scripts"),
    "/api/init": Route("_post_init"),
    "/api/feedback": Route("_post_feedback"),
    "/api/new": Route("_post_new"),
    "/api/clone": Route("_post_clone"),
    "/api/roots": Route("_post_roots"),
    "/api/fs": Route("_post_fs"),
    "/api/rights": Route("_post_rights"),
    "/api/sandbox": Route("_post_sandbox"),
    "/api/github": Route("_post_github"),
    "/api/pause": Route("_post_pause"),
    "/api/costs": Route("_post_costs"),
    "/api/questions": Route("_post_questions"),
    "/api/chat": Route("_post_chat"),
    "/api/autonomous": Route("_post_autonomous"),
    "/api/guide": Route("_post_guide"),
    "/api/result": Route("_post_result"),
    "/api/agents_file": Route("_post_agents_file"),
    "/api/global_agents_file": Route("_post_global_agents_file"),
    "/api/priority": Route("_post_priority"),
    "/api/project-agents": Route("_post_project_agents"),
    "/api/agent_template": Route("_post_agent_template"),
    "/api/agent": Route("_post_agent"),
    "/api/mcp": Route("_post_mcp"),
    "/api/profiles": Route("_post_profiles"),
    "/api/model": Route("_post_model"),
    "/api/server": Route("_post_server"),
    "/api/harness": Route("_post_harness"),
    "/api/setup": Route("_post_setup", envelope=False),
    "/api/setup/opencode": Route("_post_setup_opencode", envelope=False),
    "/api/setup/vibe_agent": Route("_post_setup_vibe_agent", envelope=False),
    "/api/setup/security": Route("_post_setup_security", envelope=False),
    "/api/guides": Route("_post_guides", envelope=False),
    "/api/shutdown": Route("_post_shutdown"),
}


class H(BaseHTTPRequestHandler):
    """Verarbeitet die Dashboard-Anfragen: Lesen mit Token, Schreiben mit Origin-Schutz."""

    # Der Superhandler legt close_connection erst in handle()/parse_request()
    # pro Anfrage neu fest; der Klassenwert ist nur die Ablage vor dem ersten
    # Aufruf und gibt das Attribut für die Prüfung als definiert an.
    close_connection = False

    def log_message(self, *a):
        pass

    def log_request(self, code="-", size="-"):
        """Zugriffslog ohne Query-String: Tokens gelangen nicht in Logs."""
        try:
            path = urlparse(getattr(self, "path", "")).path
            sys.stderr.write(f"[vibe] {self.command} {path} -> {code}\n")
            sys.stderr.flush()
        # Nur die realistischen Ursachen des Protokollierens: Fehler beim
        # Schreiben auf die Standardfehlerausgabe oder beim Verarbeiten
        # der Adressangabe; höheres Unerwartetes ist hier nicht nötig.
        except (OSError, ValueError):
            pass

    def _send(self, code, body, ctype="application/json", headers=None):
        b = (
            body
            if isinstance(body, bytes)
            else (
                json.dumps(body, ensure_ascii=False).encode()
                if ctype == "application/json"
                else body.encode()
            )
        )
        self.send_response(code)
        self.send_header("Content-Type", ctype + "; charset=utf-8")
        self.send_header("Content-Length", str(len(b)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        for key, value in headers or []:
            self.send_header(key, value)
        self.end_headers()
        self.wfile.write(b)

    def _error(self, code, slug, message, extra=None):
        """Strukturierte Fehlerantwort; Meldungen werden vom Token bereinigt.

        ``extra`` trägt ergänzende Felder wie die Originalausgabe eines
        gescheiterten Installationsbefehls; die Meldung selbst bleibt
        unverändert.
        """
        message = redact(message)
        payload = {"ok": False, "error": {"code": slug, "message": message}, "message": message}
        if extra:
            payload.update(extra)
        self._send(code, payload)

    def _security_view(self):
        """GET /api/security: Ansicht der Zugriffssicherheit (AP13)."""
        return self._send(
            200,
            {"ok": True, **security_data(self.server.server_port, self.server.server_address[0])},
        )

    def _client_allowed(self):
        """Allowlist-Prüfung anhand der Verbindungs-Client-IP (AP13).

        Die Logik liegt in vibe_ui_config.client_allowed; Loopback bleibt
        immer erlaubt (Aussperrschutz). Die Ablehnung erfolgt vor allen
        anderen Prüfungen, damit ein nicht zugelassener Client überhaupt
        keine Antwortinhalte sieht.
        """
        address = self.client_address[0] if self.client_address else ""
        return vibe_ui_config.client_allowed(UI_DATA, address)

    def _session(self):
        """Session-Kennung aus dem Cookie oder ""; defekte Cookies sind leer."""
        cookie = SimpleCookie()
        try:
            cookie.load(self.headers.get("Cookie") or "")
        except CookieError:
            return ""
        morsel = cookie.get(SESSION_COOKIE)
        return morsel.value if morsel else ""

    def _authorized(self, allow_query=False):
        # AP13: Erst die Session prüfen, dann X-Token; ?t= bleibt dem Stream
        # vorbehalten.
        session = self._session()
        if session:
            with SESSIONS_LOCK:
                if session in SESSIONS:
                    return True
        value = self.headers.get("X-Token") or ""
        if not value and allow_query:
            value = parse_qs(urlparse(self.path).query).get("t", [""])[0]
        if not value:
            return False
        # Als Bytes vergleichen: compare_digest wirft bei Nicht-ASCII-str einen
        # TypeError. Ein falsch kodiertes Token soll aber strukturiert als 403
        # abgelehnt werden statt die Verbindung unbehandelt abzubrechen.
        return secrets.compare_digest(value.encode("utf-8"), TOKEN.encode("utf-8"))

    def _guard(self, write):
        if not host_allowed(self.headers.get("Host")):
            self._error(403, "forbidden_host", "Host ist nicht Loopback")
            return False
        if write:
            origin = self.headers.get("Origin")
            if origin and not origin_allowed(origin, self.server.server_port):
                self._error(403, "forbidden_origin", "Origin gehört nicht zu dieser Instanz")
                return False
            site = self.headers.get("Sec-Fetch-Site")
            if site and site not in ("same-origin", "none"):
                self._error(403, "forbidden_origin", "Anfrage kommt von einer fremden Seite")
                return False
        return True

    def _read_json(self):
        ctype = (self.headers.get("Content-Type") or "").split(";")[0].strip().lower()
        if ctype != "application/json":
            self.close_connection = True
            raise RequestError(
                415, "unsupported_media_type", "Content-Type muss application/json sein"
            )
        raw = self.headers.get("Content-Length")
        if raw is None:
            self.close_connection = True
            raise RequestError(411, "length_required", "Content-Length fehlt")
        try:
            length = int(raw)
        except ValueError as error:
            self.close_connection = True
            raise RequestError(400, "invalid_length", "Content-Length ist keine Zahl") from error
        if length < 0:
            self.close_connection = True
            raise RequestError(400, "invalid_length", "Content-Length ist negativ")
        if length > MAX_BODY:
            # Nicht lesen: die Verbindung wird geschlossen, der Body verworfen.
            self.close_connection = True
            raise RequestError(413, "request_too_large", f"Anfrage ist größer als {MAX_BODY} Bytes")
        data = self.rfile.read(length) if length else b""
        if len(data) != length:
            self.close_connection = True
            raise RequestError(400, "incomplete_body", "Anfrage unvollständig")
        if not data.strip():
            return {}
        try:
            value = json.loads(data.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as error:
            raise RequestError(400, "invalid_json", "Ungültiges JSON") from error
        if not isinstance(value, dict):
            raise RequestError(400, "invalid_request", "JSON-Objekt erwartet")
        return value

    def _health(self):
        paths = vibe_paths.current()
        release = vibe_paths.release_info(paths)
        self._send(
            200,
            {
                "ok": True,
                "app": "vibe",
                "api": 1,
                "instance": INSTANCE,
                "bind": self.server.server_address[0],
                "port": self.server.server_port,
                "pid": os.getpid(),
                "started": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(STARTED)),
                # Releasebasis ohne Geheimnisse: Version, Commit und Herkunft der
                # Kennung. Fehlende Angaben bleiben ausdrücklich "unbekannt".
                "version": release["version"],
                "commit": release["commit"],
                "release_origin": release["origin"],
            },
        )

    # http.server findet GET- und POST-Zustellung über diese konventionellen
    # Namen der Basisklasse; ein snake_case-Stil bricht die Weiterleitung.
    def do_GET(self):  # pylint: disable=invalid-name
        """Verarbeitet GET-Anfragen des Dashboards (Status, Streams, Daten)."""
        u = urlparse(self.path)
        q = parse_qs(u.query)
        # AP13: Allowlist vor allen anderen Prüfungen.
        if not self._client_allowed():
            return self._error(403, "forbidden_ip", "Client-IP ist nicht zugelassen")
        if not self._guard(False):
            return None
        if u.path.startswith("/static/"):
            data, ctype = static_asset(u.path)
            if data is None:
                return self._error(404, "not_found", "nicht gefunden")
            return self._send(200, data, ctype)
        route = GET_ROUTES.get(u.path)
        # Erst nach der öffentlichen Ausnahme die Token-/Session-Prüfung.
        if route is None or not route.public:
            if not self._authorized(allow_query=u.path == "/api/stream"):
                return self._error(403, "unauthorized", "Token fehlt oder falsch")
        if route is None:
            return self._error(404, "not_found", "nicht gefunden")
        try:
            return getattr(self, route.handler)(q)
        except (AssertionError, ValueError) as e:
            return self._error(404, "not_found", str(e))
        except KeyError as e:
            return self._error(400, "invalid_request", "Parameter fehlt: " + str(e))
        # Letzte Abdeckung: Jede unerwartete Ausnahme wird als 500
        # strukturiert beantwortet, statt die Verbindung unkontrolliert abzubrechen.
        except Exception as e:  # pylint: disable=broad-exception-caught
            return self._error(500, "internal_error", f"{type(e).__name__}: {e}")

    # http.server findet POST-Zustellung über den klassenkonventionellen
    # Namen; ein snake_case-Stil bricht die Weiterleitung.
    def do_POST(self):  # pylint: disable=invalid-name
        """Verarbeitet die POST-Anfragen des Dashboards (steuernde Befehle)."""
        vibe_paths.current()
        u = urlparse(self.path)
        # AP13: Allowlist vor allen anderen Prüfungen.
        if not self._client_allowed():
            return self._error(403, "forbidden_ip", "Client-IP ist nicht zugelassen")
        if not self._guard(True):
            return None
        route = POST_ROUTES.get(u.path)
        # AP13: Die Anmeldung ist bewusst ohne Berechtigung erreichbar — sie
        # ist der einzige Weg, eine zu erhalten.
        if route is not None and route.public:
            return getattr(self, route.handler)()
        if not self._authorized():
            return self._error(403, "unauthorized", "Token fehlt oder falsch")
        # AP13: Logout vor dem Body-Parsing — der Aufruf kommt ohne Body.
        if route is not None and route.no_body:
            return getattr(self, route.handler)()
        try:
            body = self._read_json()
        except RequestError as e:
            return self._error(e.status, e.code, e.message)
        if route is None:
            return self._error(404, "not_found", "nicht gefunden")
        if not route.envelope:
            return getattr(self, route.handler)(body)
        try:
            result = getattr(self, route.handler)(body)
            if result is None:
                return None
            ok, msg, extra = result
            message = redact(msg)
            out = {"ok": ok, "message": message}
            if not ok:
                out["error"] = {"code": "rejected", "message": message}
            out.update(extra)
            self._send(200 if ok else 400, out)
        except AssertionError as e:
            self._error(400, "invalid_request", str(e))
        except ValueError as e:
            self._error(400, "invalid_request", str(e))
        # Letzte Abdeckung: Jede unerwartete Ausnahme wird als 500
        # strukturiert beantwortet, statt die Verbindung unkontrolliert abzubrechen.
        except Exception as e:  # pylint: disable=broad-exception-caught
            self._error(500, "internal_error", f"{type(e).__name__}: {e}")
        return None

    # ---------- Seiten, Health und statische Auslieferung ----------
    def _get_page(self, _q):
        resolve_request_language(self.headers.get("Accept-Language"))
        return self._send(200, page(), "text/html")

    def _get_health(self, _q):
        return self._health()

    # ---------- Zugriffssicherheit, Sprache und Einstellungen ----------
    def _get_security(self, _q):
        return self._security_view()

    def _get_language(self, _q):
        # AP21 v2/GH-459: globale Sprache (auth wie die uebrigen APIs);
        # bei frischem Zustand wird die Browser-Locale als Initialwert
        # verhandelt und gespeichert.
        resolve_request_language(self.headers.get("Accept-Language"))
        return self._send(200, {"ok": True, **language_data()})

    def _get_demo(self, _q):
        # GH-295: Zustand des nur lesbaren Demo-Projekts.
        return self._send(200, {"ok": True, "read_only": True, **vibe_demo.status()})

    def _get_ui_settings(self, _q):
        # F34: Anzeigewährung (auth wie die uebrigen APIs).
        return self._send(200, _currency_view())

    def _get_settings(self, _q):
        # GH-117: persistente Nutzereinstellungen (auth wie die
        # uebrigen APIs), Ansicht ohne Geheimnisse.
        return self._send(200, vibe_settings.view(vibe_paths.current().state))

    # ---------- Projekte, Teams und Pfade ----------
    def _get_projects(self, _q):
        return self._send(200, [vibe_services.project_row(vibe, n) for n in vibe.projects()])

    def _get_project(self, q):
        return self._send(
            200,
            vibe_services.project_detail(vibe, vibe_paths.current(), known(q["name"][0])),
        )

    def _get_roots(self, _q):
        return self._send(200, vibe_services.roots_info(vibe))

    def _get_fs(self, q):
        # GH-316: Dateibrowser für den Onboarding-Schritt "Entwicklungsordner".
        # Fehler sind 400 mit stabilem Code, damit die Oberfläche sie anzeigen kann.
        path = (q.get("path") or [""])[0]
        try:
            return self._send(200, vibe_projects.list_dir(path))
        except vibe_projects.RootPathError as error:
            return self._error(400, error.code, error.message)

    def _get_teams(self, _q):
        return self._send(200, vibe_services.teams_info(vibe))

    def _get_project_team(self, q):
        return self._send(200, vibe_services.project_team_info(vibe, known(q["name"][0])))

    def _get_paths(self, _q):
        # Schreibfreie Auflösung: as_dict() enthält nur Pfade, Ports
        # und die opencode-URL, keine Tokens oder Kennwörter.
        return self._send(200, {"ok": True, "paths": vibe_paths.current().as_dict()})

    def _get_server(self, _q):
        h = vibe.server_health()
        try:
            selected = vibe_harness.read_selection(vibe_paths.current().state)
        except vibe_harness.HarnessError:
            selected = "unbekannt"
        return self._send(
            200,
            {
                "up": bool(h),
                "url": vibe_paths.current().opencode_url,
                "info": h,
                "harness": selected,
                "server_supported": selected == "opencode",
            },
        )

    # ---------- Läufe, Sitzungen und Ausgabe ----------
    def _get_run_state(self, q):
        n = known(q["name"][0])
        state = vibe.run_state(n)
        record = vibe.run_registry().latest(
            # Wie in run_is_active: interne Pfadauflösung des Schwestermoduls.
            project=vibe._real(vibe.ppath(n))  # pylint: disable=protected-access
        )
        if record and record.get("state") in vibe_runs.LIVE_STATES:
            # Wie in /api/runs und /api/subagents: Ein fehlender Sitzungsname
            # ist nicht prüfbar und lässt den Registerzustand stehen.
            session = str(record.get("session") or "")
            live = (
                vibe.tmux_session_state(
                    session,
                    own_socket=True,
                    tmux_tmpdir=record.get("tmux_tmpdir") or None,
                )
                if session
                else None
            )
            state = dict(state)
            state["state"] = vibe_runs.effective_run_state(record.get("state"), live)
        # Das Anzeige-Flag folgt demselben Effektivzustand wie CLI und
        # Registeransicht: Nur ein wirksamer Live-Zustand gilt als laufend.
        # Außer beim verwaisten Lauf (Effektivzustand ``ended``) ist das
        # identisch zu ``run_is_active``; bei leerem Sitzungsnamen bleibt
        # der Registerzustand stehen (None-Regel) und damit ``running`` wahr.
        running = state.get("state") in vibe_runs.LIVE_STATES
        return self._send(
            200,
            {
                "running": running,
                "pause_after": vibe.pause_after_active(n),
                "state": state.get("state", ""),
                "exit_code": state.get("exit_code"),
                # ON-6 (GH-294): Dieselben stabilen Felder wie ``run_state``,
                # damit Glocke und Projekt-Held die Ursache anzeigen können.
                "error_class": state.get("error_class", ""),
                "error_detail": state.get("error_detail", ""),
                "note": state.get("note", ""),
                # Originalmeldung für den Detailbereich; die Oberfläche
                # bereinigt den Rohtext vor der Anzeige.
                "log_tail": vibe_services.run_log_tail(state.get("log") or ""),
            },
        )

    def _get_sessions(self, q):
        # AP19: Dieselben Limit- und Filterregeln wie in der CLI. Ein
        # zu großer Parameter wird gedeckt, ein ungültiger ignoriert.
        n = known(q.get("name", [""])[0])
        raw_limit = q.get("limit", [""])[0]
        limit = None
        if raw_limit:
            try:
                parsed = int(raw_limit)
            except ValueError:
                parsed = None
            if parsed is not None and parsed >= 1:
                limit = min(parsed, vibe_runs.SESSION_LIMIT_MAX)
        if limit is not None:
            effective = limit
        else:
            # F34: Ohne explizites Limit gilt das Projekt-Override;
            # sonst bleibt das globale Registerlimit wirksam.
            registry = vibe_runs.SessionRegistry(vibe_paths.current().runtime)
            override = registry.project_limit(vibe.ppath(n)) if n else None
            effective = override if override is not None else registry.limit()
        entries = vibe_runs.session_overview(
            vibe_paths.current().runtime,
            project=vibe.ppath(n),
            limit=limit,
            text=q.get("text", [""])[0] or None,
        )
        packages = sessions_packages(vibe.ppath(n))
        # Die flache Liste enthält auch Sitzungen ohne Paketzuordnung (unter
        # dem Session-Limit und den Filtern). Die Übersicht gruppiert sie
        # nach ``package_id`` und zeigt zuordnungsfreie separat; das
        # ``packages``-Feld bleibt unverändert auf gespeicherte Zuordnungen
        # beschränkt.
        project = vibe.ppath(n)
        records = _continue_ticket_records(project)
        cache = {}
        resume_supported = session_resume_supported()
        selected_harness = _continue_selected_harness() if resume_supported else ""
        for entry in entries:
            if not resume_supported:
                entry["target_package"] = None
                entry["resume_mode"] = "unavailable"
                continue
            recorded = _continue_recorded_package(entry, records, str(entry.get("session") or ""))
            target = _continue_target_package(project, prefer=recorded, cache=cache)
            entry["target_package"] = target
            mode, _target, _effective = _continue_plan(
                project,
                recorded,
                str(entry.get("session") or ""),
                selected_harness,
                cache=cache,
                records=records,
            )
            entry["resume_mode"] = mode
        return self._send(
            200,
            {
                "ok": True,
                "running": run_is_active(n),
                "resume_supported": resume_supported,
                "limit": int(effective),
                "sessions": entries,
                "packages": packages,
            },
        )

    def _get_continue_preview(self, q):
        name = q.get("name", [""])[0]
        if not vibe_demo.is_demo_project(name):
            known(name)
        session = q.get("session", [""])[0] or None
        return self._send(200, continue_preview(name, session))

    def _get_subagents(self, q):
        n = known(q["name"][0])
        state = subagents_of(n)
        record = vibe.run_registry().latest(
            # Wie in run_is_active: interne Pfadauflösung des
            # Schwestermoduls, ohne öffentliche Entsprechung.
            project=vibe._real(vibe.ppath(n))  # pylint: disable=protected-access
        )
        # Einheitlicher Effektivzustand aus Registereintrag und
        # Sitzungsprobe (None-Regel: Ohne Sitzungsnamen bleibt der
        # Registerzustand stehen; wie in /api/run-state und /api/runs).
        effective = ""
        if record:
            session = str(record.get("session") or "")
            session_live = (
                vibe.tmux_session_state(
                    session,
                    own_socket=True,
                    tmux_tmpdir=record.get("tmux_tmpdir") or None,
                )
                if session
                else None
            )
            effective = vibe_runs.effective_run_state(record.get("state"), session_live)
            live = effective in vibe_runs.LIVE_STATES
        else:
            # Ohne Registereintrag gilt wie in /api/run-state (F10-Fallback)
            # die lebende tmux-Sitzung; der Registerzustand ist dort ``idle``.
            live = bool(vibe.run_state(n).get("running"))
        # B11: Nur Einträge des aktuellen Laufs. Ohne aktiven
        # Registereintrag liefert die Liste bewusst nichts — sonst
        # würden Überbleibsel früherer Läufe wieder auftauchen.
        entries = []
        if live:
            started = run_start_epoch(record)
            # Fail-open: Ohne lesbare Laufzeit erscheinen alle
            # Einträge; ein Eintrag ohne bekannte Startzeit (0/None)
            # bleibt sichtbar, statt still am Vergleich zu scheitern.
            entries = [
                listed_subagent(item)
                for item in state["subagents"]
                if started is None or entry_started(item) == 0 or entry_started(item) >= started
            ]
            entries.sort(key=entry_started, reverse=True)
        answer = {"ok": True, "running": live, "subagents": entries}
        if record:
            answer["state"] = effective
            model = str(record.get("model") or "")
            if model:
                answer["model"] = model
        # F24: Der Name des aktuell arbeitenden Agenten kommt aus dem
        # Laufregister; ohne aktiven Lauf erscheint kein Name
        # (fehlendes Feld statt erfundener Angabe). Ein verwaister
        # Lauf (Effektivzustand ``ended``) gilt nicht als aktiv.
        if live and record:
            answer["agent"] = str(record.get("agent") or "")
        if state["session"]:
            answer["session"] = state["session"]
        return self._send(200, answer)

    def _get_subagent_output(self, q):
        n = known(q["name"][0])
        session = q.get("session", [""])[0]
        # GH-104: Beendete Einträge liegen im Verlauf. Die Suche findet
        # aktive und beendete Einträge, damit deren Ausgabe abrufbar
        # bleibt.
        entry = find_subagent_record(n, session)
        if entry is None:
            return self._send(
                200,
                {
                    "ok": False,
                    "message": "Kein erfasster Subagent mit dieser Session. "
                    "Die Ausgabe ist erst nach dem Start des Subagenten verfügbar.",
                },
            )
        # F30: Die Live-Ausgabe ist die Wahrheit, solange der Server
        # sie liefert; die erfasste Ausgabe der Zustandsdatei bleibt
        # Fallback (Sandbox ohne Server, fehlendes Kennwort, Störung,
        # noch keine Agentennachricht). Der Tail hält den Kartenkörper
        # im selben Budget wie gespeicherte Ausgaben.
        output = live_subagent_output(entry.get("session") or "", n)
        if not output.strip():
            output = str(entry.get("output") or "")
        output = vibe_runs.output_tail(output, vibe_runs.MAX_SUBAGENT_OUTPUT_BYTES)
        if not output.strip():
            status = entry.get("status") or "unbekannt"
            return self._send(
                200,
                {
                    "ok": False,
                    "status": status,
                    "message": f"Für diesen Subagenten liegt noch keine Ausgabe vor (Status: {status}).",
                },
            )
        return self._send(
            200,
            {
                "ok": True,
                "text": output,
                "status": entry.get("status") or "",
                "agent": entry.get("agent") or "",
                "description": entry.get("description") or "",
            },
        )

    def _get_runs(self, _q):
        return self._send(200, _runs_view())

    def _get_stream(self, q):
        return self.stream(known(q["name"][0]), q.get("kind", ["run"])[0])

    # ---------- Agenten, Profile und Projektassistent ----------
    def _get_agents(self, _q):
        return self._send(200, vibe_services.agents_info(vibe))

    def _get_project_agents(self, q):
        return self._send(200, vibe_services.project_agents_info(vibe, known(q["name"][0])))

    def _get_vibe_agent(self, _q):
        # GH-323: Der Status wird bei jedem Aufruf frisch gelesen; es gibt
        # bewusst keinen Server-Cache, damit Rollenwechsel sofort gelten.
        return self._send(200, vibe.vibe_agent_status())

    def _get_agent(self, q):
        scope = known_scope(q["scope"][0])
        snapshot = vibe.agent_snapshot(scope, q["name"][0])
        try:
            fields = vibe.agent_fields(scope, snapshot.text)
        except ValueError as error:
            # Eine defekte Datei bleibt im Rohtexteditor bearbeitbar.
            fields = {"invalid": str(error)}
        return self._send(
            200,
            {
                "text": snapshot.text,
                "digest": snapshot.digest,
                "fields": fields,
                "backups": list(reversed(vibe.agent_backups(scope, q["name"][0]))),
            },
        )

    def _get_agents_file(self, q):
        return self._send(200, vibe.agents_file_view(known(q["name"][0])))

    def _get_global_agents_file(self, _q):
        return self._send(200, vibe.global_agents_view())

    def _get_priority(self, q):
        return self._send(200, vibe_services.priority_info(vibe, known(q["name"][0])))

    def _get_guide(self, q):
        return self._send(200, vibe_services.guide_info(vibe, known(q["name"][0])))

    def _get_result(self, q):
        return self._send(
            200,
            vibe_services.result_info(vibe, known(q["name"][0]), q["id"][0]),
        )

    def _get_verify(self, q):
        name = known(q["name"][0])
        return self._send(
            200,
            {"ok": True, "verify": vibe_services.verify_state(vibe, name)},
        )

    # ---------- MCP-Werkzeuge ----------
    def _get_mcp(self, _q):
        return self._send(200, {"servers": vibe_mcp.list_all(), "projects": vibe.projects()})

    def _get_mcp_entry(self, q):
        scope = known_scope(q["scope"][0])
        return self._send(200, vibe_mcp.get_entry(scope, q["name"][0]))

    # ---------- System, Harness, Kosten und Diagnose ----------
    def _get_types(self, _q):
        return self._send(200, vibe.types())

    def _get_doctor(self, _q):
        # GH-291: stabile Schlüssel und Gruppen für die Assistenten-Schritte.
        # GH-369: Die Prüfung läuft in einer frischen Login-Shell, damit
        # Nachinstallationen ohne Dashboard-Neustart sichtbar werden.
        # GH-311: Die Oberfläche zeigt die Einträge in der aktiven UI-Sprache.
        result = vibe_cli.doctor_fresh(lang=language_data()["language"])
        entries = result.get("entries") or []
        fresh = bool(result.get("fresh"))
        # Wie im Systemcheck-Schritt: Ein Neustart-Hinweis nur, wenn die
        # frische Auswertung nicht möglich war und er tatsächlich etwas
        # verbessern kann (mindestens ein Pflichteintrag nicht ok).
        missing_required = any(
            isinstance(entry, dict) and entry.get("group") == "required" and not entry.get("ok")
            for entry in entries
        )
        return self._send(
            200,
            {
                "entries": entries,
                "fresh": fresh,
                "restart_required": not fresh and missing_required,
            },
        )

    def _get_questions(self, _q):
        return self._send(
            200, {"questions": vibe_questions.open_questions(vibe_paths.current().runtime)}
        )

    def _get_chat(self, q):
        runtime = vibe_paths.current().runtime
        sid = q.get("session", [""])[0]
        record = vibe_chat.load_session(runtime, sid) if sid else None
        return self._send(
            200,
            {
                "ok": True,
                "available": vibe_chat.available(),
                "vibe_agent": vibe_chat.agent_view(),
                "sessions": vibe_chat.list_sessions(runtime),
                "session": vibe_chat.public_session(record),
                "job": vibe_chat.job_view(runtime, sid) if sid else None,
            },
        )

    def _get_autonomous(self, q):
        n = q.get("name", [""])[0]
        if n:
            known(n)
        return self._send(200, vibe_autonomous.status(vibe_paths.current().runtime, n))

    def _get_harness(self, _q):
        data = vibe_harness.status(vibe_paths.current().state)
        data["supported"] = vibe_harness.harness_ids()
        return self._send(200, data)

    def _get_setup(self, _q):
        # ON-1: Der Assistent berechnet den Zustand beim Öffnen neu; GET ist
        # schreibfrei und speichert keinen Fortschritt.
        return self._send(200, vibe_setup.state())

    def _get_setup_opencode(self, _q):
        # GH-290: read-only Zustand A–F (plus X) des OpenCode-Schritts.
        return self._send(200, vibe_setup_opencode.state())

    def _get_setup_vibe_agent(self, _q):
        # GH-339: read-only Status plus ausschließlich nutzbare Modelle.
        return self._send(200, vibe_setup_vibe_agent.view())

    def _setup_security_view(self):
        """Gemeinsame Antwort für GET/POST ``/api/setup/security`` (GH-291/GH-337)."""
        platform = dict(vibe_sandbox.platform_state())
        platform["distro"] = vibe_distro.detect()
        platform["sudo"] = bool(vibe_distro.sudo_available())
        platform["command"] = ""
        if not platform["available"]:
            if platform["state"] == "linux_no_bwrap":
                platform["command"] = vibe_distro.install_command(["bubblewrap"])
                platform["remediation"] = platform["command"]
            else:
                platform["remediation"] = (
                    "Vibe nutzt bubblewrap als einzige Sandbox; Podman und Docker "
                    "werden nicht als Sandbox verwendet. Unter Windows kannst du "
                    "Vibe in WSL betreiben und dort bubblewrap installieren; auf "
                    "macOS gibt es derzeit keine Sandbox."
                )
        progress = vibe_setup.load_progress()
        consent = progress.get("sandbox_consent")
        projects = []
        for name in vibe_projects.projects():
            try:
                status = vibe_permissions.sandbox_status(name)
                sandbox = {
                    "enabled": bool(status.get("enabled")),
                    "bwrap": status.get("bwrap"),
                    "error": status.get("error"),
                    "tools": list(status.get("tools") or []),
                    "missing_tools": list(status.get("missing_tools") or []),
                }
            except (OSError, ValueError) as error:
                sandbox = {
                    "enabled": False,
                    "bwrap": None,
                    "error": str(error),
                    "tools": [],
                    "missing_tools": [],
                }
            try:
                path = vibe_projects.ppath(name)
            except (OSError, SystemExit):
                path = ""
            prepared = bool(path) and os.path.isfile(os.path.join(path, ".vibe", "project.env"))
            demo = bool(path) and vibe_demo.is_demo_path(path)
            projects.append(
                {
                    "name": name,
                    "path": path,
                    "sandbox": sandbox,
                    "prepared": prepared,
                    "demo": demo,
                }
            )
        eligible = [project for project in projects if project["prepared"] and not project["demo"]]
        total = len(eligible)
        on = sum(1 for project in eligible if project["sandbox"]["enabled"])
        available = bool(platform["available"])
        has_eligible = total > 0
        all_sandboxed = on == total
        sandbox_all = {
            "enabled": bool(available and has_eligible and all_sandboxed),
            "total": total,
            "on": on,
        }
        consent_required = not (available and (total == 0 or all_sandboxed))
        return {
            "ok": True,
            "platform": platform,
            "consent": {"given": bool(consent), "at": consent["at"] if consent else None},
            "projects": projects,
            "sandbox_all": sandbox_all,
            "consent_required": consent_required,
        }

    def _get_setup_security(self, _q):
        return self._send(200, self._setup_security_view())

    def _post_guides(self, body):
        # GH-297: Kartenzustand speichern; Fachfehler tragen stabile Codes.
        if not isinstance(body, dict):
            return self._error(400, "invalid_request", "Der Anfragekörper muss ein Objekt sein")
        guide_id = body.get("guide")
        if isinstance(guide_id, str) and not guide_id:
            guide_id = None
        action = body.get("action")
        try:
            result = vibe_setup.set_card(guide_id, action)
        except vibe_setup.SetupError as error:
            status = 409 if error.code == "progress_conflict" else 400
            return self._error(status, error.code, error.message)
        return self._send(
            200,
            {
                "ok": True,
                "progress": {"cards": result["cards"]},
                "message": "Kartenfortschritt gespeichert.",
            },
        )

    def _get_guides(self, q):
        # GH-297: Übergangskarten lesen; Sprache aus ui.json, optional per
        # ``?lang=`` überschrieben. Der Aufruf ist schreibfrei.
        lang = q.get("lang", [""])[0] or language_data()["language"]
        if lang not in vibe_guides.LANGS:
            return self._error(400, "unknown_lang", f"Unbekannte Sprache: {lang}")
        requested = q.get("guide", [""])[0]
        if requested and requested not in vibe_guides.GUIDES:
            return self._error(400, "unknown_guide", f"Unbekannte Übergangskarte: {requested}")
        ids = [requested] if requested else list(vibe_guides.GUIDES)

        paths = vibe_paths.current()
        platform = vibe_guides.detect_platform(paths)
        progress = vibe_setup.load_progress(paths)
        cards_progress = progress.get("cards") or {}

        opencode_letter = None
        key_check = None
        if "provider" in ids:
            try:
                opencode_state = vibe_setup_opencode.state(paths)
                opencode_letter = str(opencode_state.get("state") or "")
                check = (opencode_state.get("access") or {}).get("check")
                if isinstance(check, dict):
                    key_check = check.get("result")
            except Exception:  # pylint: disable=broad-exception-caught
                opencode_letter = None
                key_check = None
        doctor_entries = None
        if "packages" in ids:
            try:
                doctor_entries = vibe_cli.doctor_entries(lang=lang)
            except Exception:  # pylint: disable=broad-exception-caught
                doctor_entries = None

        try:
            guides = [
                vibe_guides.card(
                    guide_id,
                    lang,
                    paths,
                    platform=platform,
                    progress=cards_progress.get(guide_id),
                    opencode_letter=opencode_letter,
                    doctor_entries=doctor_entries,
                    key_check=key_check,
                )
                for guide_id in ids
            ]
        except vibe_guides.GuideError as error:
            return self._error(500, error.code, error.message)
        return self._send(
            200,
            {"ok": True, "lang": lang, "platform": platform, "guides": guides},
        )

    def _post_setup_security(self, body):
        action = body.get("action") if isinstance(body, dict) else None
        if action == "sandbox_all":
            try:
                result = vibe_setup.set_sandbox_all(body.get("enabled"))
            except vibe_setup.SetupError as error:
                status = 409 if error.code in ("progress_conflict", "sandbox_unavailable") else 400
                return self._error(status, error.code, error.message)
            return self._send(
                200,
                {
                    **self._setup_security_view(),
                    "applied": result["applied"],
                    "skipped": result["skipped"],
                    "failed": result["failed"],
                    "message": result["message"],
                },
            )
        if action not in ("acknowledge", "revoke"):
            return self._error(400, "unknown_action", f"Unbekannte Aktion: {action}")
        try:
            vibe_setup.set_sandbox_consent(action == "acknowledge")
        except vibe_setup.SetupError as error:
            status = 409 if error.code == "progress_conflict" else 400
            return self._error(status, error.code, error.message)
        message = (
            "Zustimmung für Agenten ohne Sandbox gespeichert."
            if action == "acknowledge"
            else "Zustimmung widerrufen."
        )
        return self._send(200, {**self._setup_security_view(), "message": message})

    def _get_gates(self, q):
        name = q.get("name", [""])[0]
        if name:
            known(name)
        return self._send(200, _gates_view(name or None))

    def _get_costs(self, q):
        n = q.get("name", [""])[0]
        return self._send(200, vibe.costs_project(known(n)) if n else vibe.costs_overview())

    # ---------- Anmeldung und Sitzung ----------
    def _post_login(self):
        # AP18: Kennwort-/Allowlist-Änderungen von außen (CLI `vibe ui
        # password`) wirken ohne Neustart; die Anmeldung liest ui.json
        # neu. Bleibt die Datei dabei defekt, bleibt der zuletzt
        # geladene Stand wirksam (reload_ui_data meldet, ersetzt aber
        # nichts still durch Defaults).
        reload_ui_data()
        try:
            body = self._read_json()
        except RequestError as e:
            return self._error(e.status, e.code, e.message)
        token_value = str(body.get("token") or "")
        password_value = str(body.get("password") or "")
        token_ok = bool(token_value) and secrets.compare_digest(
            token_value.encode("utf-8"), (TOKEN or "").encode("utf-8")
        )
        password_ok = bool(password_value) and vibe_ui_config.verify_password(
            UI_DATA, password_value
        )
        if not (token_ok or password_ok):
            return self._error(403, "unauthorized", "Anmeldung fehlgeschlagen")
        session = secrets.token_urlsafe(24)
        with SESSIONS_LOCK:
            SESSIONS[session] = time.time()
        # In-Memory-Session ohne Ablaufdatum: Sie endet mit dem
        # Dashboard-Prozess oder durch Logout; eine Session-Datei wäre
        # ein zweites Geheimnis auf der Platte.
        cookie = f"{SESSION_COOKIE}={session}; Path=/; HttpOnly; SameSite=Strict"
        return self._send(
            200, {"ok": True, "message": "Angemeldet"}, headers=[("Set-Cookie", cookie)]
        )

    def _post_logout(self):
        session = self._session()
        if session:
            with SESSIONS_LOCK:
                SESSIONS.pop(session, None)
        return self._send(
            200,
            {"ok": True, "message": "Abgemeldet"},
            headers=[
                (
                    "Set-Cookie",
                    f"{SESSION_COOKIE}=; Path=/; HttpOnly; SameSite=Strict; Max-Age=0",
                )
            ],
        )

    # ---------- Einstellungen und System ----------
    def _post_ui_settings(self, body):
        # F34: Währung und Kurs werden gemeinsam geprüft und atomar in
        # ui.json gespeichert; ein ungültiger Wert verändert nichts.
        try:
            update = vibe_ui_config.validate(
                {
                    **UI_DATA,
                    "currency": body.get("currency", vibe_ui_config.DEFAULT_CURRENCY),
                    "usd_rate": body.get("usd_rate", vibe_ui_config.DEFAULT_USD_RATE),
                }
            )
        except vibe_ui_config.ConfigError as error:
            return self._error(400, "invalid_currency", str(error))
        try:
            vibe_ui_config.save(vibe_paths.current().state, update)
        except (vibe_ui_config.ConfigError, OSError) as error:
            return self._error(400, "invalid_currency", str(error))
        if not reload_ui_data():
            return self._error(500, "internal_error", "ui.json ist nach dem Speichern nicht lesbar")
        return self._send(200, {**_currency_view(), "message": "Währungseinstellungen gespeichert"})

    def _post_settings(self, body):
        # GH-117: gültige Schlüssel werden einzeln übernommen, ungültige
        # nur gemeldet. Ein Fehler beim Schreiben ist ein Serverfehler,
        # kein ungültiger Clientwert.
        try:
            result = vibe_settings.update(vibe_paths.current().state, body)
        except OSError as error:
            return self._error(500, "internal_error", str(error))
        return self._send(200, result)

    def _post_language(self, body):
        # AP21 v2: globale Sprache in ui.json persistieren. Die Validierung
        # verhindert, dass eine ungueltige Wahl die Datei veraendert; danach
        # neu laden, damit auch der naechste Seitenaufruf das Meta-Feld mit
        # der neuen Sprache rendert.
        value = body.get("language")
        try:
            vibe_ui_config.validate_language(value)
        except vibe_ui_config.ConfigError:
            return self._error(400, "invalid_language", "Ungueltige Sprache")
        try:
            vibe_ui_config.save(vibe_paths.current().state, {**UI_DATA, "language": value})
        except vibe_ui_config.ConfigError as error:
            return self._error(400, "invalid_language", str(error))
        if not reload_ui_data():
            return self._error(500, "internal_error", "ui.json ist nach dem Speichern nicht lesbar")
        return self._send(200, {"ok": True, "language": value, "message": "Sprache gespeichert"})

    def _post_demo(self, body):
        """POST /api/demo: Demo anlegen oder entfernen (nur diese beiden)."""
        action = body.get("action")
        if action == "create":
            result = vibe_demo.create(language=body.get("language"))
        elif action == "remove":
            result = vibe_demo.remove()
        else:
            result = {
                "ok": False,
                "code": "unknown_action",
                "message": "Unbekannte Aktion für /api/demo: " + str(action),
            }
        if action in ("create", "remove"):
            vibe_projects.refresh()
        return self._send(200, {**result, "read_only": True})

    def _post_security(self, body):
        extra = {}
        # AP13: Zugriffssicherheit je Aktion ändern. Validierung
        # geschieht im Modul vor dem Schreiben; ungültige Eingaben
        # verändern ui.json nicht (→ 400 "rejected").
        act = body.get("action")
        if act == "restart":
            # GH-57: Antwort sofort senden, danach geordnet beenden.
            # Der Neustart läuft im __main__-Block (os.execv).
            next_port = (
                UI_DATA.get("ui_port")
                if UI_DATA.get("ui_port") is not None
                else self.server.server_port
            )
            next_bind = (
                UI_DATA.get("ui_bind")
                if UI_DATA.get("ui_bind") is not None
                else self.server.server_address[0]
            )
            self._send(
                200,
                {
                    "ok": True,
                    "message": "Dashboard wird neu gestartet",
                    "port": next_port,
                    "bind": next_bind,
                    "token": TOKEN,
                },
            )
            RESTART.set()
            STOP.set()
            threading.Thread(target=shutdown_server, kwargs={"delay": 1.0}, daemon=True).start()
            return None
        ok, msg = True, ""
        try:
            if act == "save":
                update = {}
                if body.get("port") is not None:
                    update["ui_port"] = body.get("port")
                if body.get("bind") is not None:
                    update["ui_bind"] = body.get("bind")
                if body.get("allowlist") is not None:
                    update["allowlist"] = body.get("allowlist")
                vibe_ui_config.save(vibe_paths.current().state, {**UI_DATA, **update})
                msg = "Zugriffssicherheit gespeichert"
            elif act == "password":
                if body.get("clear"):
                    vibe_ui_config.clear_password(vibe_paths.current().state)
                    msg = "Kennwort entfernt"
                else:
                    vibe_ui_config.set_password(vibe_paths.current().state, body.get("password"))
                    msg = "Kennwort gesetzt"
            else:
                ok, msg = False, "Unbekannte Aktion"
        except ValueError as e:
            ok, msg = False, str(e)
        if ok:
            # Nach jeder Aktion neu laden: Allowlist und Kennwort-
            # status müssen die laufende Prüfung sofort berücksichtigen.
            if not reload_ui_data():
                return self._error(
                    500, "internal_error", "ui.json ist nach dem Speichern nicht lesbar"
                )
            extra["security"] = security_data(
                self.server.server_port, self.server.server_address[0]
            )
        return ok, msg, extra

    def _post_server(self, body):
        ok, msg = vibe_services.capture(
            vibe.cmd_server, "start" if body.get("action") == "start" else "stop"
        )
        return ok, msg, {}

    def _post_harness(self, body):
        extra = {}
        try:
            if body.get("action") == "use":
                chosen = body.get("harness", "")
                state = vibe_harness.probe(chosen)
                if not state.get("installed"):
                    # B18: Nur wirklich installierte Harnesses dürfen
                    # gespeichert werden; die Persistierung des Bestands
                    # bleibt unverändert, nur neue Speicherungen sind
                    # abgelehnt.
                    ok, msg = (
                        False,
                        state.get("message", "") + " Auswahl nicht gespeichert.",
                    )
                else:
                    path = vibe_harness.write_selection(vibe_paths.current().state, chosen)
                    ok, msg = True, "Gespeichert: " + chosen + " (" + path + ")"
            elif body.get("action") == "install":
                result = vibe_harness.install(body.get("harness", ""))
                ok = result["code"] == 0
                if result["already"]:
                    msg = (
                        vibe_harness.definition(result["harness"])["name"]
                        + " ist bereits installiert."
                    )
                elif ok:
                    msg = "Installation abgeschlossen: " + result["harness"]
                else:
                    msg = "Installation fehlgeschlagen (Exit " + str(result["code"]) + ")"
                extra["install"] = {
                    "code": result["code"],
                    "output": result["output"],
                    "already": result["already"],
                }
                extra["probe"] = result["probe"]
            elif body.get("action") in (None, "", "setup"):
                chosen = body.get("harness") or vibe_harness.read_selection(
                    vibe_paths.current().state
                )
                plan = vibe_harness.setup_plan(chosen)
                ok, msg = True, plan["hint"]
                extra["plan"] = plan
            else:
                ok, msg = False, "Unbekannte Aktion"
        except vibe_harness.HarnessError as error:
            ok, msg = False, str(error)
        return ok, msg, extra

    def _post_setup(self, body):
        # ON-1: Fortschritt serverseitig ändern. Unbekannte Schritte und
        # Aktionen werden mit stabilem Code abgelehnt; ein Prüfsummenkonflikt
        # ist ein Konflikt (409) und überschreibt die fremde Datei nicht.
        action = body.get("action")
        step = body.get("step")
        if isinstance(step, str) and not step:
            step = None
        if action == "project_guide":
            # GH-455: Offenen Projektleitfaden fuer das Neuladen merken.
            try:
                vibe_setup.set_project_guide(body.get("name"), body.get("state"))
            except vibe_setup.SetupError as error:
                status = 409 if error.code == "progress_conflict" else 400
                return self._error(status, error.code, error.message)
            return self._send(
                200,
                {**vibe_setup.state(), "message": "Projektleitfaden vermerkt."},
            )
        if step is not None and step not in vibe_setup.STEP_IDS:
            return self._error(400, "unknown_step", f"Unbekannter Schritt: {step}")
        if action not in vibe_setup.ACTIONS:
            return self._error(400, "unknown_action", f"Unbekannte Aktion: {action}")
        try:
            result = vibe_setup.update(action, step=step)
        except vibe_setup.SetupError as error:
            status = 409 if error.code == "progress_conflict" else 400
            return self._error(status, error.code, error.message)
        messages = {
            "sync": "Einrichtung aktualisiert.",
            "skip": "Schritt übersprungen.",
            "reset": "Einrichtung zurückgesetzt." if step is None else "Schritt zurückgesetzt.",
            "seen": "Einrichtung als gesehen markiert.",
        }
        return self._send(200, {**result, "message": messages[action]})

    def _post_setup_opencode(self, body):
        # GH-290: Aktionen im OpenCode-Schritt; Fachfehler tragen einen
        # stabilen Code und werden über den Dispatcher beantwortet.
        action = body.get("action") if isinstance(body, dict) else None
        try:
            result = vibe_setup_opencode.action(action, body)
        except vibe_setup_opencode.SetupOpenCodeError as error:
            extra = {"output": error.output} if error.output else None
            return self._error(error.status, error.code, error.message, extra)
        except Exception:  # pylint: disable=broad-exception-caught
            # Keine Details: unerwartete Texte könnten Geheimnisse enthalten.
            return self._error(500, "internal_error", "Die Aktion ist unerwartet fehlgeschlagen.")
        return self._send(200, result)

    def _post_setup_vibe_agent(self, body):
        # GH-339: Der Dienst validiert vollständig, bevor er schreibt.
        try:
            result = vibe_setup_vibe_agent.create(body)
        except vibe_setup_vibe_agent.SetupVibeAgentError as error:
            return self._error(error.status, error.code, error.message)
        except Exception:  # pylint: disable=broad-exception-caught
            return self._error(
                500, "internal_error", "Der Vibe-Agent konnte nicht angelegt werden."
            )
        return self._send(200, result)

    def _post_shutdown(self, _body):
        # Zuerst Streams und Handler informieren, dann die Antwort
        # senden und den Annahme-Loop aus einem eigenen Thread stoppen.
        STOP.set()
        self._send(200, {"ok": True, "message": "Dashboard wird beendet"})
        threading.Thread(target=shutdown_server, daemon=True).start()

    def _post_model(self, body):
        ok, msg = vibe_services.capture(
            vibe.cmd_model,
            body.get("agent", ""),
            body.get("model", ""),
            body.get("scope", "global"),
        )
        return ok, msg, {}

    # ---------- Projekte und Teams ----------
    def _post_teams(self, body):
        state = vibe_paths.current().state
        language = vibe_packages.ui_language(None)
        action = body.get("action")
        try:
            agents = [
                row["name"]
                for row in vibe.agents_all()
                if row.get("scope") == "global" and row.get("name")
            ]
            if action == "create":
                created = vibe.create_team(
                    state,
                    str(body.get("name") or ""),
                    agents,
                    vibe.vibe_agent_name(),
                )
                ok, message = (
                    True,
                    (
                        f"Team '{created['name']}' created"
                        if language == "en"
                        else f"Team '{created['name']}' angelegt"
                    ),
                )
            elif action == "save":
                saved = vibe.save_team(
                    state,
                    body.get("team"),
                    agents,
                    vibe.vibe_agent_status().get("model", ""),
                )
                ok, message = (
                    True,
                    (
                        f"Team '{saved['name']}' saved"
                        if language == "en"
                        else f"Team '{saved['name']}' gespeichert"
                    ),
                )
            elif action == "delete":
                deleted = str(body.get("name") or "")
                vibe.delete_team(state, deleted)
                ok, message = (
                    True,
                    (
                        f"Team '{deleted}' deleted"
                        if language == "en"
                        else f"Team '{deleted}' gelöscht"
                    ),
                )
            else:
                ok, message = False, ("Unknown action" if language == "en" else "Unbekannte Aktion")
        except Exception as error:  # noqa: BLE001; pylint: disable=broad-exception-caught
            ok, message = False, str(error)
        return self._send(200, team_result(ok, message))

    def _post_project_team(self, body):
        if vibe_demo.is_demo_project(str(body.get("name") or "")):
            return self._send(
                200,
                {
                    "ok": False,
                    "code": "demo_read_only",
                    "message": vibe_demo.READ_ONLY_MESSAGE,
                },
            )
        try:
            name = known(str(body.get("name") or ""))
            team = body.get("team")
            if team is not None:
                team = str(team)
                if team not in team_names():
                    raise ValueError("Unbekanntes Team: " + team)
            per_workpackage = body.get("per_workpackage")
            if per_workpackage is not None and not isinstance(per_workpackage, bool):
                raise ValueError("'per_workpackage' muss wahr oder falsch sein.")
            vibe.project_team_set(name, team=team, per_workpackage=per_workpackage)
            result = vibe_services.project_team_info(vibe, name)
            result["message"] = "Teamauswahl gespeichert"
            return self._send(200, result)
        except Exception as error:  # noqa: BLE001; pylint: disable=broad-exception-caught
            return self._send(200, {"ok": False, "message": str(error)})

    def _post_new(self, body):
        name = body.get("name", "")
        if not isinstance(name, str) or not name:
            msg = "Name fehlt"
            return False, msg, {"error": {"code": "name_required", "message": msg}}
        if not re.fullmatch(r"[a-z0-9][a-z0-9_-]*", name):
            msg = "Name: nur a-z, 0-9, _ und -"
            return False, msg, {"error": {"code": "name_invalid", "message": msg}}
        if name == vibe_demo.DEMO_NAME and vibe_demo.is_demo_project(name):
            msg = "Das Demo-Projekt 'demo-vibe' existiert bereits."
            return (
                False,
                msg,
                {
                    "code": "demo_conflict",
                    "error": {"code": "demo_conflict", "message": msg},
                },
            )
        typ = body.get("type", "generic")
        if typ not in vibe.types():
            msg = f"Unbekannter Typ '{typ}'. Vorhanden: {', '.join(vibe.types())}"
            return False, msg, {"error": {"code": "type_unknown", "message": msg}}
        # GH-378: optionaler Zielordner; ohne brauchbare Angabe bleibt es beim
        # effektiven Standardordner, auch wenn zuletzt ein anderer Root
        # hinzugefügt wurde.
        folder = body.get("folder")
        base = vibe_projects.default_workspace()
        if isinstance(folder, str) and folder.strip():
            selected = os.path.abspath(os.path.expanduser(folder.strip()))
            if not os.path.exists(selected):
                msg = "Ordner existiert nicht: " + selected
                return (
                    False,
                    msg,
                    {
                        "error": {"code": "path_not_found", "message": msg},
                        "params": {"path": selected},
                    },
                )
            if not os.path.isdir(selected):
                msg = "Pfad ist kein Ordner: " + selected
                return (
                    False,
                    msg,
                    {
                        "error": {"code": "path_not_directory", "message": msg},
                        "params": {"path": selected},
                    },
                )
            real = os.path.realpath(selected)
            configured = {
                os.path.realpath(os.path.abspath(os.path.expanduser(root)))
                for root in vibe_projects.roots()
            }
            if real not in configured:
                msg = "Kein eingetragener Entwicklungsordner: " + selected
                return (
                    False,
                    msg,
                    {
                        "error": {"code": "folder_not_root", "message": msg},
                        "params": {"path": selected},
                    },
                )
            base = selected
        target = os.path.join(base, name)
        if os.path.exists(target):
            msg = "Existiert schon: " + target
            return False, msg, {"error": {"code": "project_exists", "message": msg}}
        ok, msg = vibe_services.capture(
            vibe.cmd_new, name, typ, body.get("tpl") or None, folder=base
        )
        return ok, msg, {}

    def _post_clone(self, body):
        extra = {}
        # AP8: Projekt aus Git/GitHub auschecken und mit den lokalen
        # vibe-Einstellungen einrichten; Fehler strukturiert melden. GH-480:
        # ein optionaler Token wird nur weitergereicht und nie in Antworten
        # oder Fehlermeldungen zurückgegeben.
        raw_token = body.get("token")
        token = str(raw_token) if raw_token is not None else None
        try:
            url = str(body.get("url") or "").strip()
            if not url:
                raise ValueError("Remote-Adresse fehlt")
            found, msg = vibe.checkout_from_github(
                url,
                str(body.get("name") or "").strip() or None,
                token=token or None,
            )
            ok, extra["project"] = True, found
        except (ValueError, OSError, vibe_storage.StorageError) as e:
            ok, msg = False, vibe_github.mask_token(str(e), token)
        return ok, msg, extra

    def _post_roots(self, body):
        act = body.get("action")
        path = body.get("path", "")
        extra = {}
        try:
            if act == "add":
                p = vibe.root_add(path)
            elif act == "remove":
                vibe.root_remove(path)
                p = path
            else:
                # Cache-Auflösung des Schwestermoduls; die Leere der
                # Projektliste gehört zum gewählten Verhalten, eine
                # öffentliche Entsprechung fehlt dort.
                vibe._pm.clear()  # pylint: disable=protected-access
                p = ""
            pm = vibe.project_map()
            p_abs = os.path.abspath(os.path.expanduser(p)) if p else ""
            p_real = os.path.realpath(p_abs) if p_abs else ""
            found = [
                k
                for k, v in pm.items()
                if p and (os.path.dirname(v) == p_abs or os.path.realpath(v) == p_real)
            ]
            ok, msg = (
                True,
                (
                    f"{len(found)} Projekt(e) in {p}: {', '.join(found) or '-'}"
                    if act == "add"
                    else "OK"
                ),
            )
        except vibe_projects.RootPathError as e:
            ok, msg = False, str(e)
            extra = {"error": {"code": e.code, "message": msg}, "params": {"path": path}}
        except ValueError as e:
            ok, msg = False, str(e)
            extra = {"error": {"code": "invalid_request", "message": msg}}
        return ok, msg, extra

    def _post_fs(self, body):
        # GH-316: Ordner anlegen für den Dateibrowser. Es wird nie gelöscht;
        # Fachfehler kommen wie bei /api/roots als stabiler Code zurück.
        act = body.get("action")
        path = body.get("path", "")
        if act != "mkdir":
            msg = "Unbekannte Aktion für /api/fs: nur 'mkdir' wird unterstützt."
            return False, msg, {"error": {"code": "invalid_request", "message": msg}}
        try:
            created = vibe_projects.make_dir(path)
        except vibe_projects.RootPathError as error:
            return (
                False,
                error.message,
                {
                    "error": {"code": error.code, "message": error.message},
                    "params": {"path": path},
                },
            )
        return True, "Ordner bereit: " + created, {"path": created}

    def _post_package(self, body):
        # AP4 (T-G1): PR-only-Paket abschließen. Fachfehler werden als
        # 200 {"ok": false, "message": …} geliefert (Vertrag der neuen UI).
        if vibe_demo.is_demo_project(str(body.get("name") or "")):
            return self._send(
                200,
                {
                    "ok": False,
                    "code": "demo_read_only",
                    "message": vibe_demo.READ_ONLY_MESSAGE,
                },
            )
        name = known(body.get("name", ""))
        if body.get("action") != "close":
            result = {
                "ok": False,
                "message": ("Unbekannte Aktion für /api/package: nur 'close' wird unterstützt."),
            }
        else:
            ok, msg = vibe.package_close(name, str(body.get("id") or ""))
            result = {"ok": ok, "message": msg}
        return self._send(200, result)

    # ---------- Tickets, Feedback und Priorisierung ----------
    def _post_ticket(self, body):
        # GH-226: Team-Endpunkte melden Fachfehler wie /api/gates als
        # 200 {"ok": false, "message": …}.
        if vibe_demo.is_demo_project(str(body.get("name") or "")):
            return demo_refusal(vibe_demo.READ_ONLY_MESSAGE)
        if body.get("action") == "team":
            try:
                name = known(str(body.get("name") or ""))
                if not vibe.project_team_settings(name)["per_workpackage"]:
                    raise ValueError(
                        "Teamauswahl je Arbeitspaket ist für dieses Projekt nicht aktiviert."
                    )
                team = str(body.get("team") or "")
                if team and team not in team_names():
                    raise ValueError("Unbekanntes Team: " + team)
                tid = str(body.get("id") or "").strip()
                if not tid:
                    raise ValueError("ID fehlt")
                vibe.ticket_update(name, tid, team=team)
                language = vibe_packages.ui_language(None)
                return self._send(
                    200,
                    {
                        "ok": True,
                        "message": (
                            f"{tid}: Team saved" if language == "en" else f"{tid}: Team gespeichert"
                        ),
                        "project_team": vibe_services.project_team_info(vibe, name),
                    },
                )
            except Exception as error:  # noqa: BLE001; pylint: disable=broad-exception-caught
                return self._send(200, {"ok": False, "message": str(error)})
        name = body.get("name", "")
        known(name)
        act = body.get("action") or "add"
        try:
            if act == "add":
                # B1: Der eine Tickettyp ``type`` bestimmt zugleich
                # das GitHub-Label (nur bug/feature/feedback; task
                # ohne Typ-Label) und den Speichertyp; ``category``/
                # ``kind`` haben keinen Einfluss mehr. Im verbundenen
                # Projekt wird zuerst das Issue angelegt (draft -> ohne
                # Ready-Label); ein Fehlschlag lässt keinen halben
                # lokalen Eintrag zurück. Ohne Opt-in bleibt die
                # lokale Auto-ID-Vergabe unverändert.
                state = web_ticket_state(body.get("state"))
                raw_type = body.get("type")
                ttype = str(raw_type or "feature").strip().lower()
                if ttype not in vibe.vibe_tickets.TYPES:
                    raise ValueError(
                        "Unbekannter Tickettyp: '" + ttype + "' "
                        "(erlaubt: " + ", ".join(vibe.vibe_tickets.TYPES) + ")."
                    )
                # GH-405: Abhängigkeiten vor jedem Schreibvorgang prüfen —
                # auch im verbundenen Modus, bevor ein Issue entsteht.
                has_dependencies = "dependencies" in body
                dependencies = body.get("dependencies") if has_dependencies else None
                if has_dependencies:
                    try:
                        vibe.vibe_tickets.validate_dependencies(
                            vibe.ppath(name),
                            (body.get("id") or "").strip(),
                            dependencies,
                        )
                    except ValueError as error:
                        message = redact(str(error))
                        self._send(
                            200,
                            {
                                "ok": False,
                                "message": message,
                                "error": {"code": "rejected", "message": message},
                            },
                        )
                        return None
                config = vibe_github.read_config(vibe.github_env_path(name))
                if config["issues_enabled"]:
                    draft = state == "draft"
                    tid = vibe_issues.add_ticket_connected(
                        vibe.ppath(name),
                        config,
                        body.get("title"),
                        body.get("description", ""),
                        ttype,
                        draft,
                    )
                    if has_dependencies:
                        vibe.vibe_tickets.update(vibe.ppath(name), tid, dependencies=dependencies)
                else:
                    tid = vibe.add_ticket(
                        name,
                        (body.get("id") or "").strip(),
                        body.get("title"),
                        body.get("description", ""),
                        type=ttype,
                        state=state,
                        dependencies=dependencies,
                    )
                ok, msg = True, f"{tid} angelegt"
            elif act == "state":
                tid = (body.get("id") or "").strip()
                assert tid, "ID fehlt"
                state = web_ticket_state(body.get("state"))
                # GH-56: Geschlossene Tickets sind gesperrt. Die
                # Oberfläche wertet ok=false als fachliche Ablehnung
                # mit Klartext; der Status bleibt 200, damit sie den
                # Hinweis ohne technischen Fehlerpfad anzeigt.
                record = vibe.vibe_tickets.find(vibe.vibe_tickets.load(vibe.ppath(name)), tid)
                if record is not None and record.get("state") == "done":
                    message = redact("Erledigte Tickets sind nicht bearbeitbar: " + tid)
                    self._send(
                        200,
                        {
                            "ok": False,
                            "message": message,
                            "error": {"code": "rejected", "message": message},
                        },
                    )
                    return None
                ticket_set_state(name, tid, state)
                ok, msg = True, f"{tid} auf {state} gesetzt"
            elif act == "close":
                # GH-82: Abschließen ist dem Läufer vorbehalten und
                # wird nach erfolgreichem Merge gesetzt. Der manuelle
                # Web-Pfad bleibt ohne Zustandsänderung.
                raise ValueError(
                    "Ticket schließen ist dem Läufer vorbehalten; "
                    "der Zustand 'done' wird nur nach erfolgreichem "
                    "Merge gesetzt."
                )
            elif act == "reopen":
                # GH-544: Erledigte Tickets wieder öffnen; bei aktivem
                # Issues-Sync werden die Remote-Labels mitgesetzt.
                tid = (body.get("id") or "").strip()
                if not tid:
                    raise ValueError("ID fehlt")
                config = vibe_github.read_config(vibe.github_env_path(name))
                vibe_issues.reopen_ticket(vibe.ppath(name), config, tid)
                ok, msg = True, f"{tid} wieder geöffnet"
            elif act == "update":
                tid = (body.get("id") or "").strip()
                assert tid, "ID fehlt"
                # GH-405: Nur ein vorhandener Schlüssel ersetzt die Liste;
                # ``[]`` leert sie, ein fehlender Schlüssel lässt sie stehen.
                dependencies = body.get("dependencies") if "dependencies" in body else None
                if "dependencies" in body:
                    try:
                        vibe.vibe_tickets.validate_dependencies(vibe.ppath(name), tid, dependencies)
                    except ValueError as error:
                        message = redact(str(error))
                        self._send(
                            200,
                            {
                                "ok": False,
                                "message": message,
                                "error": {"code": "rejected", "message": message},
                            },
                        )
                        return None
                vibe.ticket_update(
                    name,
                    tid,
                    body.get("title"),
                    body.get("description", ""),
                    dependencies=dependencies,
                )
                ok, msg = True, f"{tid} gespeichert"
            elif act == "delete":
                tid = (body.get("id") or "").strip()
                assert tid, "ID fehlt"
                config = vibe_github.read_config(vibe.github_env_path(name))
                if config["issues_enabled"]:
                    msg = vibe_issues.delete_ticket_connected(vibe.ppath(name), config, tid)
                else:
                    vibe.ticket_delete(name, tid)
                    msg = f"{tid} gelöscht"
                ok = True
            else:
                ok, msg = False, "Unbekannte Aktion"
        except ValueError as e:
            ok, msg = False, str(e)

        return ok, msg, {}

    def _post_feedback(self, body):
        name = body.get("name", "")
        known(name)
        act = body.get("action") or "add"
        try:
            if act == "add":
                t = (body.get("title") or "").strip()
                assert t, "Titel fehlt"
                state = web_ticket_state(body.get("state"))
                kind = body.get("kind") or "feedback"
                if kind == "bug":
                    fid = vibe.add_bug(name, t, body.get("description", ""), state=state)
                    ok, msg = True, f"{fid} eingetragen"
                else:
                    fid = vibe.add_feedback(name, t, body.get("description", ""), state=state)
                    ok, msg = True, f"{fid} eingetragen"
            elif act == "state":
                fid = (body.get("id") or "").strip()
                assert fid, "Feedback-ID fehlt"
                state = web_ticket_state(body.get("state"))
                ticket_set_state(name, fid, state)
                ok, msg = True, f"{fid} auf {state} gesetzt"
            elif act == "reopen":
                # GH-544: Erledigtes Feedback wieder öffnen.
                fid = (body.get("id") or "").strip()
                if not fid:
                    raise ValueError("Feedback-ID fehlt")
                config = vibe_github.read_config(vibe.github_env_path(name))
                vibe_issues.reopen_ticket(vibe.ppath(name), config, fid)
                ok, msg = True, f"{fid} wieder geöffnet"
            elif act == "update":
                fid = (body.get("id") or "").strip()
                assert fid, "Feedback-ID fehlt"
                vibe.feedback_update(name, fid, body.get("title"), body.get("description", ""))
                ok, msg = True, f"{fid} gespeichert"
            elif act == "delete":
                fid = (body.get("id") or "").strip()
                assert fid, "Feedback-ID fehlt"
                config = vibe_github.read_config(vibe.github_env_path(name))
                if config["issues_enabled"]:
                    msg = vibe_issues.delete_ticket_connected(vibe.ppath(name), config, fid)
                else:
                    vibe.feedback_delete(name, fid)
                    msg = f"{fid} gelöscht"
                ok = True
            else:
                ok, msg = False, "Unbekannte Aktion"
        except ValueError as e:
            ok, msg = False, str(e)
        return ok, msg, {}

    def _post_questions(self, body):
        extra = {}
        act = body.get("action") or "answer"
        try:
            if act == "answer":
                qid = body.get("id")
                option = body.get("option")
                if option is not None and (isinstance(option, bool) or not isinstance(option, int)):
                    raise ValueError("Auswahl muss eine Zahl sein")
                answer = vibe_questions.answer(
                    vibe_paths.current().runtime,
                    qid,
                    option=option,
                    text=body.get("text") or "",
                    by="web",
                )
                value = answer["option_text"] or answer["text"]
                lang = str(body.get("lang") or "").strip().lower()
                if not lang:
                    lang = vibe_packages.ui_language(None)
                if lang == "en":
                    ok, msg = (
                        True,
                        "Answer saved: " + _ANSWER_OPTION_EN.get(value, value),
                    )
                else:
                    ok, msg = (
                        True,
                        "Antwort gespeichert: " + value,
                    )
            else:
                ok, msg = False, "Unbekannte Aktion"
        except ValueError as e:
            ok, msg = False, str(e)
        extra["questions"] = vibe_questions.open_questions(vibe_paths.current().runtime)
        return ok, msg, extra

    def _post_chat(self, body):
        """Führt eine Chat-Aktion aus und liefert ``(ok, message, extra)``.

        Erfolgsmeldungen bleiben für die API-Kompatibilität deutsch; jede
        Ablehnung ergänzt ``extra["code"]`` und ``extra["params"]``, damit die
        Oberfläche sie unabhängig von der Meldung lokalisieren kann.
        """
        runtime = vibe_paths.current().runtime
        action = str(body.get("action") or "")
        sid = str(body.get("session") or "")
        extra = {}

        def fail(code, message, params=None):
            extra["code"] = code
            extra["params"] = dict(params or {})
            return False, message, extra

        try:
            if action == "new":
                record = vibe_chat.new_session(runtime)
                ok, msg = True, "Neue Chat-Session gestartet."
                extra["session"] = vibe_chat.public_session(record)
                extra["sessions"] = vibe_chat.list_sessions(runtime)
            elif action == "select":
                record = vibe_chat.load_session(runtime, sid)
                if record is None:
                    return fail(
                        "chat.session_unknown",
                        "Chat-Session nicht gefunden: " + sid,
                        {"id": sid},
                    )
                ok, msg = True, "Chat-Session geladen."
                extra["session"] = vibe_chat.public_session(record)
                extra["sessions"] = vibe_chat.list_sessions(runtime)
                extra["job"] = vibe_chat.job_view(runtime, sid)
            elif action == "send":
                text = body.get("text")
                if not vibe_chat.available():
                    return fail("chat.no_agent", "Kein Vibe-Agent konfiguriert.")
                if not isinstance(text, str) or not text.strip():
                    return fail("chat.text_missing", "Nachricht fehlt.")
                if len(text) > vibe_chat.MAX_TEXT:
                    return fail("chat.text_too_long", "Nachricht ist zu lang.")
                current = vibe_chat.job_view(runtime, sid)
                if current is not None and current["state"] == "running":
                    return fail(
                        "chat.job_running",
                        "Für diese Chat-Session läuft bereits ein Auftrag.",
                    )
                if vibe_chat.load_session(runtime, sid) is None:
                    return fail(
                        "chat.session_unknown",
                        "Chat-Session nicht gefunden: " + sid,
                        {"id": sid},
                    )
                vibe_chat.append_message(runtime, sid, "user", text.strip())
                job = vibe_chat.start_job(runtime, sid, text.strip())
                ok, msg = True, "Nachricht gesendet."
                extra["session"] = vibe_chat.public_session(vibe_chat.load_session(runtime, sid))
                extra["job"] = job
            elif action == "cancel":
                job = vibe_chat.cancel_job(sid)
                if job is not None:
                    ok, msg = True, "Auftrag abgebrochen."
                    extra["job"] = job
                else:
                    current = vibe_chat.job_view(runtime, sid)
                    if current is not None and current.get("state") == "running":
                        return fail(
                            "chat.job_not_cancellable",
                            "Dieser laufende Auftrag kann nicht von diesem "
                            "Dashboard abgebrochen werden.",
                        )
                    return fail("chat.no_job", "Kein Auftrag für diese Chat-Session.")
            else:
                return fail("chat.action_unknown", "Unbekannte Aktion")
        except ValueError as error:
            return False, str(error), extra
        return ok, msg, extra

    def _post_priority(self, body):
        name = body.get("name", "")
        if vibe_demo.is_demo_project(name):
            return demo_refusal(vibe_demo.READ_ONLY_MESSAGE)
        known(name)
        extra = {}
        # AP11: Priorisierung setzen oder leeren; die Antwort enthält
        # die aktualisierte Ansicht, damit die Karte sofort stimmt.
        act = body.get("action") or "set"
        try:
            if act == "set":
                order = vibe_packages.normalize_order(
                    vibe.ppath(name), str(body.get("order") or "")
                )
                vibe.set_env_values(name, {vibe_packages.ORDER_KEY: " ".join(order)})
                # F29: ok gehört zur Antwort, sonst UnboundLocalError.
                ok, msg = (
                    True,
                    (
                        "Priorisierung gespeichert"
                        if order
                        else "Leere Priorisierung gespeichert (Standardordnung)"
                    ),
                )
            elif act == "clear":
                vibe.set_env_values(name, {vibe_packages.ORDER_KEY: ""})
                ok, msg = True, "Priorisierung geleert (Standardordnung)"
            else:
                ok, msg = False, "Unbekannte Aktion"
            extra["priority"] = vibe_services.priority_info(vibe, name)
        except vibe_storage.ConcurrentChangeError as e:
            return self._error(409, "conflict", str(e))
        except ValueError as e:
            ok, msg = False, str(e)
        return ok, msg, extra

    def _post_rights(self, body):
        name = body.get("name", "")
        if vibe_demo.is_demo_project(name):
            return demo_refusal(vibe_demo.READ_ONLY_MESSAGE)
        known(name)
        extra = {}
        act = body.get("action")
        ok, msg, changed = True, "", None
        try:
            if act == "add":
                dirs = vibe.write_dirs_add(name, body.get("path", ""))
                msg = "Verzeichnis hinzugefügt"
            elif act in ("remove", "rm"):
                dirs = vibe.write_dirs_remove(name, body.get("path", ""))
                msg = "Verzeichnis entfernt"
            elif act == "reset":
                dirs = vibe.write_dirs_reset(name)
                msg = "Standardverzeichnisse wiederhergestellt"
            elif act == "apply":
                dirs = vibe.write_dirs(name)
                changed = vibe.apply_write_dirs_to_project(name)
                msg = (
                    (
                        "Schreibrechte auf "
                        + str(len(changed))
                        + " Projektagent(en) angewendet: "
                        + ", ".join(changed)
                    )
                    if changed
                    else "Nichts geändert – keine Projektagenten mit Schreibrecht vorhanden"
                )
            else:
                ok, msg, dirs = False, "Unbekannte Aktion", None
            if dirs is not None:
                extra["write_dirs"] = dirs
                extra["custom"] = vibe.write_dirs_custom(name)
            if changed is not None:
                extra["changed"] = changed
        except ValueError as e:
            ok, msg = False, str(e)
        return ok, msg, extra

    def _post_sandbox(self, body):
        name = body.get("name", "")
        if vibe_demo.is_demo_project(name):
            return demo_refusal(vibe_demo.READ_ONLY_MESSAGE)
        known(name)
        extra = {}
        act = body.get("action")
        ok, msg, status = True, "", None
        try:
            if act == "on":
                status = vibe.sandbox_set(name, True)
                msg = "Sandbox eingeschaltet"
            elif act == "off":
                status = vibe.sandbox_set(name, False)
                msg = "Sandbox ausgeschaltet"
            elif act == "tools":
                status = vibe.sandbox_tools(name, body.get("tools", ""))
                msg = "Build-Werkzeuge gespeichert"
            elif act == "check":
                checked = vibe.sandbox_check(name)
                ok, msg = checked["ok"], checked["message"]
                status = vibe.sandbox_status(name)
                extra["check"] = checked
            else:
                ok, msg = False, "Unbekannte Aktion"
            if status is not None:
                extra["sandbox"] = status
        except ValueError as e:
            ok, msg = False, str(e)
        return ok, msg, extra

    # ---------- Läufe, Sitzungen und Steuerung ----------
    def _post_sessions(self, body):
        if body.get("action") == "continue" and vibe_demo.is_demo_project(
            str(body.get("name") or "")
        ):
            return demo_refusal(vibe_demo.AGENT_MESSAGE)
        if body.get("action") != "continue":
            # AP22: CLI-Parität zu `vibe sessions limit N`. 'continue' läuft
            # unverändert im Generic-Handler; alles andere (limit samt
            # Validierung, unbekannte Aktion) antwortet als 200 {"ok": …}.
            session_name = str(body.get("name") or "").strip()
            if session_name:
                known(session_name)
            return self._send(
                200, _sessions_set(body.get("action"), body.get("limit"), session_name or None)
            )
        name = body.get("name", "")
        known(name)
        try:
            instruction = validate_instruction(body.get("instruction"))
        except ValueError as error:
            return False, str(error), {}
        # AP19: Genau die gewählte Session fortsetzen — nie eine
        # fremde oder während eines aktiven Laufs.
        session = str(body.get("session") or "")
        if body.get("action") != "continue":
            ok, msg = (
                False,
                ("Unbekannte Aktion für /api/sessions: nur 'continue' wird unterstützt."),
            )
        else:
            entry = vibe_runs.SessionRegistry(vibe_paths.current().runtime).get(session)
            project = vibe._real(vibe.ppath(name))  # pylint: disable=protected-access
            if not entry or os.path.realpath(str(entry.get("project") or "")) != project:
                ok, msg = (
                    False,
                    (f"Session '{session}' ist für Projekt '{name}' nicht im Register."),
                )
            elif run_is_active(name):
                ok, msg = (
                    False,
                    (
                        "Fortsetzen ist nur bei gestopptem Lauf möglich; "
                        "für dieses Projekt läuft bereits ein Lauf."
                    ),
                )
            elif not session_resume_supported():
                ok, msg = (
                    False,
                    (
                        "Fortsetzen ist bei Pi nicht möglich: Pi läuft im "
                        "Print-Modus (--no-session) ohne fortsetzbare "
                        "Session; es wurde nichts gestartet."
                    ),
                )
            else:
                # AP4 (T-W1): Worktree-Anhang der Session an den
                # Läufer weiterreichen (Reattach über die Registry);
                # leere/fehlende Felder werden zu None, der Läufer
                # löst Pfad/Branch ohnehin über die WorktreeRegistry
                # auf. Fehlt der Eintrag, greift obige Prüfung schon.
                resume_package = str(entry.get("package_id") or "").strip() or None
                resume_worktree = str(entry.get("worktree_path") or "").strip() or None
                resume_branch = str(entry.get("branch") or "").strip() or None
                ok, msg = vibe_services.capture(
                    vibe.cmd_run,
                    name,
                    continue_session=session,
                    resume_package=resume_package,
                    resume_worktree=resume_worktree,
                    resume_branch=resume_branch,
                    instruction=instruction or None,
                )

        return ok, msg, {}

    def _post_run(self, body):
        name = body.get("name", "")
        if vibe_demo.is_demo_project(name):
            return demo_refusal(vibe_demo.AGENT_MESSAGE)
        known(name)
        scripts = vibe_verify_scripts.read_scripts(vibe.ppath(name))
        placeholders = vibe_verify_scripts.placeholder_keys(scripts)
        if placeholders:
            key = vibe_verify_scripts.ENV_KEYS[placeholders[0]]
            msg = key + " (.vibe/project.env): " + vibe_verify_scripts.PLACEHOLDER_MESSAGE_DE
            return False, msg, {"error": {"code": "verify_placeholder", "message": msg}}
        try:
            configured = vibe.verify_command(name, "package") or vibe.verify_command(name, "full")
        except vibe_packages.VerifyConfigError:
            configured = None
        if not configured:
            msg = (
                "Keine Prüfbefehle in .vibe/project.env: VERIFY_PACKAGE oder "
                "VERIFY_FULL muss einen echten Prüfbefehl enthalten (TODO ersetzen)."
            )
            return False, msg, {"error": {"code": "verify_not_configured", "message": msg}}
        ok, msg = vibe_services.capture(
            vibe.cmd_run,
            name,
            body.get("agent") or None,
            keep_changes=bool(body.get("keep_changes")),
        )
        if not ok and vibe_sandbox.is_not_startable_message(msg):
            return False, msg, {"error": {"code": "sandbox_not_startable", "message": msg}}
        if not ok and vibe_cli.is_vibe_agent_missing_message(msg):
            # GH-412: Die CLI-Meldung bleibt deutsch; die Web-Grenze liefert
            # sie in der UI-Sprache und behält den stabilen Fehlercode.
            if vibe_packages.ui_language(None) == "en":
                msg = (
                    "No vibe agent defined. In the agent management an agent "
                    "must get the role 'vibe'."
                )
            return False, msg, {"error": {"code": "vibe_agent_missing", "message": msg}}
        return ok, msg, {}

    def _post_stop(self, body):
        name = body.get("name", "")
        if vibe_demo.is_demo_project(name):
            return demo_refusal(vibe_demo.READ_ONLY_MESSAGE)
        known(name)
        ok, msg = vibe_services.capture(vibe.cmd_stop, name, body.get("run_id") or None)
        return ok, msg, {}

    def _post_verify(self, body):
        name = body.get("name", "")
        if vibe_demo.is_demo_project(name):
            return demo_refusal(vibe_demo.AGENT_MESSAGE)
        known(name)
        mode = body.get("mode")
        extra = {}
        if mode not in vibe.VERIFY_MODES:
            ok, msg = (
                False,
                (
                    "Unbekannter Prüfmodus: "
                    + str(mode)
                    + " (erlaubt: "
                    + ", ".join(vibe.VERIFY_MODES)
                    + ")"
                ),
            )
        else:
            ok, msg = vibe_services.verify_bg(vibe, name, mode)
            if ok:
                extra["verify"] = vibe_services.verify_state(vibe, name)
        return ok, msg, extra

    def _post_verify_scripts(self, body):
        """Verwaltet die Prüf-Makros eines Projekts und die KI-Hilfe.

        ``save`` schreibt genau ein Makro, ``ai_start`` startet den Vibe-Agenten,
        ``ai_status`` fragt dessen Zustand ab und ``ai_cancel`` bricht ihn ab.
        Kein Zweig führt ein gespeichertes Makro aus.
        """
        name = body.get("name", "")
        if vibe_demo.is_demo_project(name):
            return demo_refusal(vibe_demo.READ_ONLY_MESSAGE)
        known(name)
        project = vibe.ppath(name)
        action = body.get("action")
        if action == "save":
            try:
                view = vibe_verify_scripts.save_script(
                    project, body.get("script"), body.get("value", "")
                )
            except ValueError as error:
                return False, str(error), {}
            return True, "Prüfbefehl gespeichert", {"verify_scripts": view}
        if action == "ai_start":
            try:
                job = vibe_verify_ai.start(project, body.get("script"), body.get("text", ""))
            except ValueError as error:
                return False, str(error), {}
            return (
                True,
                "KI-Hilfe gestartet",
                {
                    "job": job,
                    "ai": vibe_verify_ai.status(job),
                },
            )
        if action in ("ai_status", "ai_cancel"):
            job = str(body.get("job") or "")
            if not job:
                return False, "Auftragskennung fehlt", {}
            result = (
                vibe_verify_ai.cancel(job) if action == "ai_cancel" else vibe_verify_ai.status(job)
            )
            return True, "", {"ai": result}
        return False, "Unbekannte Aktion", {}

    def _post_init(self, body):
        name = body.get("name", "")
        if vibe_demo.is_demo_project(name):
            return demo_refusal(vibe_demo.READ_ONLY_MESSAGE)
        known(name)
        typ = body.get("type") or None
        if typ is not None:
            typ = str(typ)
            if typ not in vibe.types() and typ != vibe.ptype(name):
                msg = f"Unbekannter Typ '{typ}'. Vorhanden: {', '.join(vibe.types())}"
                return False, msg, {"error": {"code": "type_unknown", "message": msg}}
        ok, msg = vibe_services.capture(vibe.cmd_init, name, typ)
        return ok, msg, {}

    def _post_steer(self, body):
        name = body.get("name", "")
        if vibe_demo.is_demo_project(name):
            return demo_refusal(vibe_demo.AGENT_MESSAGE)
        known(name)
        # AP14: Mit session-Adresse den Subagenten ansteuern.
        ok, msg = steer_project(name, body.get("text", ""), body.get("session") or None)
        return ok, msg, {}

    def _post_continue(self, body):
        name = body.get("name", "")
        if vibe_demo.is_demo_project(name):
            return demo_refusal(vibe_demo.AGENT_MESSAGE)
        known(name)
        try:
            instruction = validate_instruction(body.get("instruction"))
        except ValueError as error:
            return False, str(error), {}
        # AP14: Letzten Lauf desselben Projekts fortsetzen.
        ok, msg = start_continue(name, instruction=instruction or None)
        return ok, msg, {}

    def _post_pause(self, body):
        name = body.get("name", "")
        if vibe_demo.is_demo_project(name):
            return demo_refusal(vibe_demo.READ_ONLY_MESSAGE)
        known(name)
        extra = {}
        act = body.get("action") or "on"
        ok, msg = True, ""
        try:
            if act in ("on", "an", "request"):
                vibe.pause_after_request(name)
                msg = "Pause nach dem aktuellen Arbeitspaket angefordert"
            elif act in ("off", "aus", "cancel"):
                released = vibe.pause_after_cancel(name)
                msg = "Pause-Anforderung aufgehoben" if released else "Keine Pause angefordert"
            else:
                ok, msg = False, "Unbekannte Aktion"
            extra["pause_after"] = vibe.pause_after_active(name)
        except ValueError as e:
            ok, msg = False, str(e)
        return ok, msg, extra

    def _post_gates(self, body):
        if vibe_demo.is_demo_project(str(body.get("project") or "")):
            return self._send(
                200,
                {
                    "ok": False,
                    "code": "demo_read_only",
                    "message": vibe_demo.READ_ONLY_MESSAGE,
                },
            )
        if "values" in body:
            result = _gates_batch_set(body.get("project") or None, body.get("values"))
        else:
            result = _gates_set(body.get("key"), body.get("value"), body.get("project") or None)

        return self._send(200, result)

    def _post_runs(self, body):
        action = body.get("action")
        if action == "prune":
            result = _runs_prune()
        elif action == "cleanup":
            result = _runs_cleanup()
        else:
            result = {"ok": False, "message": "Unbekannte Aktion"}

        return self._send(200, result)

    def _post_emu(self, body):
        started, msg = _emu(body.get("action"))
        result = {"ok": started, "message": msg}

        return self._send(200, result)

    # ---------- Agenten, Profile und Projektassistent ----------
    def _post_agents(self, body):
        extra = {}
        # GH-57/GH-130: Der Aktualisieren-Knopf holt die Modelle live
        # und schreibt den Cache; GET /api/agents nutzt ihn danach.
        if body.get("action") != "refresh_models":
            ok, msg = False, "Unbekannte Aktion"
        else:
            result = vibe.models_refresh()
            ok = bool(result.get("ok"))
            msg = str(result.get("message") or "")
            extra["errors"] = list(result.get("errors") or [])
            if ok:
                extra.update(vibe_services.agents_info(vibe))
        return ok, msg, extra

    def _post_project_agents(self, body):
        extra = {}
        raw = body.get("name", "")
        if vibe_demo.is_demo_project(raw):
            return demo_refusal(vibe_demo.READ_ONLY_MESSAGE)
        project = known(raw)
        try:
            vibe.project_agent_set(
                project,
                body.get("agent", ""),
                selected=body.get("selected"),
                model=body.get("model"),
            )
            ok, msg = True, "Agentenauswahl gespeichert"
        except vibe_storage.ConcurrentChangeError as e:
            return self._error(409, "conflict", str(e))
        except ValueError as e:
            ok, msg = False, str(e)
        extra["project_agents"] = vibe_services.project_agents_info(vibe, project)
        return ok, msg, extra

    def _post_agent_template(self, body):
        scope = known_scope(body.get("scope", "global"))
        dirs = vibe.write_dirs(scope) if scope != "global" else None
        ok, msg = (
            True,
            vibe.agent_template(
                body.get("description", ""),
                body.get("mode", "subagent"),
                body.get("model", ""),
                body.get("temperature", ""),
                body.get("steps", ""),
                body.get("perm", "lesen"),
                body.get("prompt", ""),
                write_dirs=dirs,
            ),
        )
        return ok, msg, {}

    def _post_agent(self, body):
        extra = {}
        act = body.get("action")
        scope = known_scope(body.get("scope", "global"))
        an = body.get("name", "")
        try:
            if act == "save":
                # Die strukturierten Eingaben sind auch ohne Klick auf
                # „In Rohtext übernehmen“ wirksam. Die Oberfläche sendet
                # nur geänderte Felder, damit freie Rohtextänderungen an
                # anderen Stellen erhalten bleiben.
                text = body.get("text", "")
                if body.get("values") is not None:
                    text = vibe.agent_render_fields(scope, text, body.get("values"))
                # AP03: Ergebnis, Hierarchie und Rolle werden vor dem
                # Schreiben geprüft. Ungültige Werte dürfen die
                # Agentendatei nicht verändern.
                result = body.get("result")
                task_allowed = body.get("task_allowed")
                task_all = body.get("task_all")
                role = body.get("role")
                if result is not None and not isinstance(result, str):
                    raise ValueError("Das Ergebnis muss eine Zeichenkette sein.")
                if role is not None:
                    if not isinstance(role, str):
                        raise ValueError("Die Rolle muss eine Zeichenkette sein.")
                    if scope != "global":
                        raise ValueError("Rollen gelten nur für systemweite Agenten.")
                    role = role.strip()
                    if role and role not in vibe.ROLE_NAMES:
                        raise ValueError("Unbekannte Rolle: " + role)
                    roles = vibe.profiles_load().get("rollen", {})
                    if (
                        roles.get(an) == "vibe"
                        and role != "vibe"
                        and not any(
                            value == "vibe" and agent != an for agent, value in roles.items()
                        )
                    ):
                        raise ValueError(
                            "Der letzte Vibe-Agent kann nicht entfernt werden. Zuerst einem anderen Agenten die Rolle 'vibe' zuweisen."
                        )
                if task_all is not None:
                    if not isinstance(task_all, bool):
                        raise ValueError("'task_all' muss wahr oder falsch sein.")
                    if scope != "global":
                        raise ValueError("Subagenten-Rechte gelten nur für systemweite Agenten.")
                    text = vibe.agent_render_task(scope, text, [], allow_all=task_all)
                elif task_allowed is not None:
                    if scope != "global":
                        raise ValueError("Subagenten-Rechte gelten nur für systemweite Agenten.")
                    # F32: Der Vibe-Agent wird über die Rolle erkannt — auch wenn die Rolle
                    # im selben Request gesetzt oder entfernt wird.
                    effective_vibe = vibe.vibe_agent_name()
                    if role is not None and str(role).strip() == "vibe":
                        effective_vibe = an
                    elif role is not None and not str(role).strip() and effective_vibe == an:
                        # Die Rollenvalidierung oben („Der letzte
                        # Vibe-Agent kann nicht entfernt werden…“)
                        # stellt sicher, dass hier ein anderer
                        # Vibe-Agent übrig bleibt; der gilt danach.
                        others = [
                            agent
                            for agent, value in vibe.profiles_load().get("rollen", {}).items()
                            if value == "vibe" and agent != an
                        ]
                        effective_vibe = others[0]
                    vibe.agent_validate_hierarchy(
                        an, task_allowed, own_text=text, vibe_agent=effective_vibe
                    )
                    text = vibe.agent_render_task(scope, text, task_allowed)
                # F32-Invariante: Der Vibe-Agent darf nach dem
                # Speichern keine Selbstfreigabe besitzen — egal, auf
                # welchem Weg sie in den Text kam (task_allowed,
                # Rohtext oder unveränderter bestehender Block).
                if scope == "global":
                    effective_role = (
                        role
                        if role is not None
                        else str(vibe.profiles_load().get("rollen", {}).get(an) or "")
                    )
                    if effective_role == "vibe":
                        policy = vibe.agent_task_policy(text)
                        if policy["mode"] == "custom" and an in policy["allowed"]:
                            raise ValueError(
                                "Der Vibe-Agent darf keine Subagenten seines eigenen Typs aufrufen."
                            )
                warn = vibe.agent_write(
                    scope,
                    an,
                    text,
                    create=bool(body.get("create")),
                    expected=body.get("expected"),
                )
                if result is not None:
                    vibe.agent_result_set(an, result)
                if role is not None:
                    vibe.agent_role_set(an, role)
                snapshot = vibe.agent_snapshot(scope, an)
                extra["text"] = snapshot.text
                extra["digest"] = snapshot.digest
                ok, msg = (
                    True,
                    "Gespeichert" + (" – Hinweis: " + " ".join(warn) if warn else ""),
                )
            elif act == "backup":
                vibe.agent_backup(scope, an)
                snapshot = vibe.agent_snapshot(scope, an)
                extra["backups"] = vibe.agent_backups(scope, an)
                extra["text"] = snapshot.text
                extra["digest"] = snapshot.digest
                ok, msg = True, "Sicherung angelegt"
            elif act == "delete":
                vibe.agent_delete(scope, an)
                ok, msg = True, "Gelöscht (Sicherung in agent-backups)"
            elif act == "role":
                if scope != "global":
                    raise ValueError("Rollen gelten nur für systemweite Agenten.")
                vibe.agent_role_set(an, body.get("role", ""))
                # GH-323: Die Oberfläche bekommt den frischen Status mit, damit
                # sie Warnung und Karte ohne Neustart aktualisieren kann.
                extra["vibe_agent"] = vibe.vibe_agent_status()
                ok, msg = True, "Rolle gespeichert"
            elif act == "copy":
                vibe.agent_copy(scope, an, known_scope(body.get("to", "global")))
                ok, msg = True, "Kopiert"
            elif act == "render":
                # Vorschau: strukturierte Eingaben in den Rohtext übernehmen,
                # ohne die Datei zu verändern.
                extra["text"] = vibe.agent_render_fields(
                    scope, body.get("text", ""), body.get("values")
                )
                ok, msg = (
                    True,
                    "Eingaben in den Rohtext übernommen – noch nicht gespeichert",
                )
            elif act == "scaffold":
                # AP03: Prompt-Gerüst für Aufgabe, Ergebnis und Grenzen.
                # Es wird nur zurückgegeben, nie geschrieben.
                ok, msg = (
                    True,
                    vibe.agent_prompt_scaffold(
                        body.get("aufgabe", ""),
                        body.get("ergebnis", ""),
                        body.get("grenzen", ""),
                    ),
                )
            elif act == "restore":
                vibe.agent_restore(scope, an, body.get("backup") or None)
                snapshot = vibe.agent_snapshot(scope, an)
                extra["text"] = snapshot.text
                extra["digest"] = snapshot.digest
                ok, msg = True, "Sicherung wiederhergestellt"
            else:
                ok, msg = False, "Unbekannte Aktion"
        except vibe_storage.ConcurrentChangeError as e:
            return self._error(409, "conflict", str(e))
        except ValueError as e:
            ok, msg = False, str(e)
        return ok, msg, extra

    def _post_profiles(self, body):
        extra = {}
        act = body.get("action")
        try:
            if act == "save":
                # GH-57: profile wird gemischt, rollen ersetzt. Das
                # Default-Profil spiegelt nur die Agent-Einstellungen.
                d = vibe.profiles_load()
                data = body.get("data") or {}
                new_profiles = data.get("profile")
                if isinstance(new_profiles, dict) and new_profiles.get("default"):
                    ok, msg = (
                        False,
                        (
                            "Das Default-Profil bildet die Agent-Einstellungen "
                            "ab und ist nicht direkt editierbar."
                        ),
                    )
                else:
                    if isinstance(new_profiles, dict):
                        d["profile"].update(new_profiles)
                    if isinstance(data.get("rollen"), dict):
                        d["rollen"] = data["rollen"]
                    vibe.profiles_save(d)
                    ok, msg = True, "Profile gespeichert"
            elif act == "use":
                done, skipped = vibe.profile_apply(body.get("profile", ""))
                ok, msg = (
                    True,
                    "Angewendet: "
                    + "; ".join(done)
                    + (" | übersprungen: " + "; ".join(skipped) if skipped else ""),
                )
            elif act == "create":
                name = str(body.get("name") or "")
                if not re.fullmatch(r"[A-Za-z0-9 _-]{1,40}", name):
                    ok, msg = (
                        False,
                        ("Profilname: 1–40 Zeichen aus Buchstaben, Ziffern, Leerzeichen, _ und -."),
                    )
                elif name in vibe.STANDARD_PROFILES:
                    ok, msg = (
                        False,
                        ("'" + name + "' ist ein Standardprofil und kann nicht angelegt werden."),
                    )
                else:
                    d = vibe.profiles_load()
                    if name in d["profile"]:
                        ok, msg = False, "Profil existiert bereits: " + name
                    else:
                        d["profile"][name] = {}
                        vibe.profiles_save(d)
                        ok, msg = True, "Profil angelegt: " + name
            elif act == "delete":
                name = str(body.get("name") or "")
                d = vibe.profiles_load()
                if name in vibe.STANDARD_PROFILES:
                    ok, msg = (
                        False,
                        ("'" + name + "' ist ein Standardprofil und kann nicht gelöscht werden."),
                    )
                elif name not in d["profile"]:
                    ok, msg = False, "Unbekanntes Profil: " + name
                else:
                    try:
                        vibe_storage.backup_file(
                            vibe_paths.current().profiles_file, vibe.profile_backup_dir()
                        )
                    except (vibe_storage.StorageError, OSError) as e:
                        ok, msg = False, str(e)
                    else:
                        del d["profile"][name]
                        if d.get("aktiv") == name:
                            d["aktiv"] = "default"
                        vibe.profiles_save(d)
                        ok, msg = True, "Profil gelöscht: " + name
            elif act == "backup":
                try:
                    saved = vibe_storage.backup_file(
                        vibe_paths.current().profiles_file, vibe.profile_backup_dir()
                    )
                    ok, msg = True, "Profile gesichert: " + os.path.basename(saved)
                    extra["backup"] = os.path.basename(saved)
                except (vibe_storage.StorageError, OSError) as e:
                    ok, msg = False, str(e)
            elif act == "restore":
                if not body.get("confirm"):
                    return self._error(
                        400,
                        "rejected",
                        "Restore ohne Bestätigung nicht möglich — senden "
                        'Sie {"action": "restore", "confirm": true}.',
                    )
                try:
                    vibe_storage.restore_backup(
                        vibe.profile_backup_dir(),
                        str(body.get("name") or ""),
                        vibe_paths.current().profiles_file,
                    )
                    ok, msg = True, "Profile wiederhergestellt"
                except (vibe_storage.StorageError, OSError) as e:
                    ok, msg = False, str(e)
                extra["profiles"] = vibe.profiles_load()
            else:
                ok, msg = False, "Unbekannte Aktion"
        except (ValueError, OSError) as e:
            ok, msg = False, str(e)
        return ok, msg, extra

    def _post_autonomous(self, body):
        name = body.get("name", "")
        if vibe_demo.is_demo_project(name):
            return demo_refusal(vibe_demo.READ_ONLY_MESSAGE)
        known(name)
        extra = {}
        act = body.get("action") or "status"
        state = None
        try:
            if act == "on":
                state = vibe_autonomous.set_enabled(vibe_paths.current().runtime, name, True)
                ok, msg = True, "Autonomer Modus für " + name + " aktiviert"
            elif act == "off":
                state = vibe_autonomous.set_enabled(vibe_paths.current().runtime, name, False)
                ok, msg = True, "Autonomer Modus für " + name + " ausgeschaltet"
            else:
                ok, msg = False, "Unbekannte Aktion"
        except ValueError as e:
            ok, msg = False, str(e)
        state = state or vibe_autonomous.status(vibe_paths.current().runtime, name)
        extra["autonomous"] = state
        extra.update(state)
        # GH-58: Ein Moduswechsel während eines Laufs erreicht den
        # Agenten; die Zustellung ist best effort und blockiert nicht.
        if ok and act in ("on", "off"):
            info = (
                "Autonomer Modus aktiviert: Rückfragen sind ab jetzt nicht möglich; entscheide offene fachliche Entscheidungen selbst."
                if act == "on"
                else "Autonomer Modus deaktiviert: Rückfragen sind ab jetzt wieder möglich."
            )
            delivered, detail = steer_project(name, info)
            if delivered:
                msg += " Der laufende Agent wurde informiert."
            elif os.path.exists(vibe.logpath(name)):
                # GH-58: Best effort — der Grund der gescheiterten
                # Zustellung wird im Laufprotokoll festgehalten;
                # das Umschalten bleibt erfolgreich.
                try:
                    with open(vibe.logpath(name), "a", encoding="utf-8") as handle:
                        handle.write(
                            "\n[Dashboard] Autonomer Modus geändert; der "
                            "Agent wurde nicht informiert: " + " ".join(str(detail).split()) + "\n"
                        )
                except OSError:
                    pass
        return ok, msg, extra

    def _post_guide(self, body):
        name = body.get("name", "")
        if vibe_demo.is_demo_project(name):
            message = (
                vibe_demo.AGENT_MESSAGE
                if body.get("action") == "agent"
                else vibe_demo.READ_ONLY_MESSAGE
            )
            return demo_refusal(message)
        known(name)
        extra = {}
        act = body.get("action") or "save"
        path = vibe.ppath(name)
        try:
            if act == "save":
                result = vibe_guide.apply(
                    path,
                    body.get("answers") or {},
                    replace=body.get("replace") or (),
                    name=name,
                    templates_dir=vibe_paths.current().templates,
                )
                ok, msg = True, result["message"]
                extra["guide"] = result
                # GH-455: Ein erfolgreicher Speicherlauf schliesst den offenen
                # Vermerk desselben Projekts best effort ab; der Leitfaden
                # bleibt auch bei einem Fehler hier erfolgreich gespeichert.
                try:
                    progress = vibe_setup.load_progress()
                    tracked = progress.get("project_guide")
                    if (
                        not progress.get("conflict")
                        and isinstance(tracked, dict)
                        and tracked.get("name") == name
                        and tracked.get("state") == "open"
                    ):
                        vibe_setup.set_project_guide(name, "saved")
                except Exception:  # pylint: disable=broad-exception-caught
                    pass
            elif act == "agent":
                started = vibe_guide.start_agent(
                    path,
                    body.get("step", ""),
                    name=name,
                    note=body.get("note", ""),
                    log_dir=vibe_paths.current().runtime,
                )
                ok, msg = (
                    True,
                    "Agentenauftrag gestartet. Der Entwurf erscheint nach dem Lauf unter .vibe/guide/.",
                )
                extra["agent"] = started
            elif act == "draft_apply":
                result = vibe_guide.draft_apply(
                    path,
                    body.get("step", ""),
                    name=name,
                    templates_dir=vibe_paths.current().templates,
                )
                ok, msg = True, "Entwurf übernommen. " + result["message"]
                extra["guide"] = result
            elif act == "draft_discard":
                vibe_guide.draft_discard(path, body.get("step", ""))
                ok, msg = True, "Entwurf verworfen."
            else:
                ok, msg = False, "Unbekannte Aktion"
        except ValueError as e:
            ok, msg = False, str(e)
        return ok, msg, extra

    def _post_result(self, body):
        """POST /api/result: Entwurf übernehmen, verwerfen oder Agent starten."""
        name = body.get("name", "")
        if vibe_demo.is_demo_project(name):
            message = (
                vibe_demo.AGENT_MESSAGE
                if body.get("action") == "agent"
                else vibe_demo.READ_ONLY_MESSAGE
            )
            return demo_refusal(message)
        known(name)
        tid = str(body.get("id") or "")
        path = vibe.ppath(name)
        act = body.get("action") or ""
        extra = {}
        if act == "agent":
            language = str(body.get("lang") or "de").strip().lower()
            if language not in ("de", "en"):
                raise ValueError("Zielsprache muss 'de' oder 'en' sein: " + repr(language))
            info = vibe_services.result_info(vibe, name, tid)
            facts = _result_agent_facts(info, _result_cost_line(name, tid))
            extra["agent"] = vibe_results.start_agent(
                path,
                tid,
                language,
                facts,
                log_dir=vibe_paths.current().runtime,
            )
            ok, msg, code = (
                True,
                "Agentenauftrag gestartet. Der Entwurf erscheint nach dem Lauf "
                "unter .vibe/results/.",
                "started",
            )
        elif act == "draft_apply":
            vibe_results.draft_apply(path, tid)
            ok, msg, code = True, "Entwurf übernommen.", "applied"
        elif act == "draft_discard":
            vibe_results.draft_discard(path, tid)
            ok, msg, code = True, "Entwurf verworfen.", "discarded"
        else:
            ok, msg, code = False, "Unbekannte Aktion", "unknown_action"
        extra["code"] = code
        extra["result"] = vibe_services.result_info(vibe, name, tid)
        return ok, msg, extra

    def _post_agents_file(self, body):
        name = body.get("name", "")
        if vibe_demo.is_demo_project(name):
            return demo_refusal(vibe_demo.READ_ONLY_MESSAGE)
        known(name)
        extra = {}
        act = body.get("action") or "save"
        if act == "save":
            try:
                vibe.agents_file_save(
                    name,
                    body.get("text"),
                    body.get("digest"),
                )
                ok, msg = True, "AGENTS.md gespeichert"
            except ValueError as e:
                ok, msg = False, str(e)
            extra["agents_file"] = vibe.agents_file_view(name)
        elif act == "backup":
            vibe.agents_file_backup(name)
            ok, msg = True, "AGENTS.md gesichert"
            extra["agents_file"] = vibe.agents_file_view(name)
        elif act == "restore":
            if not body.get("confirm"):
                return self._error(
                    400,
                    "rejected",
                    "Restore ohne Bestätigung nicht möglich — senden "
                    'Sie {"action": "restore", "backup": <Name>, '
                    '"confirm": true}.',
                )
            try:
                vibe.agents_file_restore(name, str(body.get("backup") or ""))
                ok, msg = True, "AGENTS.md wiederhergestellt"
            except (ValueError, vibe_storage.StorageError) as e:
                ok, msg = False, str(e)
            extra["agents_file"] = vibe.agents_file_view(name)
        elif act == "create":
            try:
                created = vibe.agents_file_create(name)
                ok, msg = (
                    True,
                    (
                        "AGENTS.md aus der Vorlage angelegt"
                        if created != "kept"
                        else "AGENTS.md war bereits vorhanden"
                    ),
                )
            except ValueError as e:
                ok, msg = False, str(e)
            extra["agents_file"] = vibe.agents_file_view(name)
        else:
            # Der Test-Agent erwartet für unbekannte Aktionen einen
            # Clientfehler; bekannte Fehler bleiben als ok:false.
            return self._error(400, "rejected", "Unbekannte Aktion")
        return ok, msg, extra

    def _post_global_agents_file(self, body):
        extra = {}
        act = body.get("action")
        if act == "save":
            try:
                result = vibe.global_agents_save(body.get("text"), body.get("digest"))
                ok, msg = True, result["message"]
                extra["digest"] = result["digest"]
            except ValueError as e:
                ok, msg = False, str(e)
        elif act == "create":
            try:
                created = vibe.global_agents_create()
                ok, msg = (
                    True,
                    ("Vorlage angelegt" if created != "kept" else "Vorlage war bereits vorhanden"),
                )
            except ValueError as e:
                ok, msg = False, str(e)
        elif act == "backup":
            # GH-57: Sicherung der globalen AGENTS.md; eine fehlende
            # Datei ist ein Fachfehler, kein stiller Erfolg.
            try:
                path = vibe.global_agents_path(None)
                saved = vibe_storage.backup_file(
                    path, vibe.global_agents_backup_dir(), label="AGENTS.md"
                )
                ok, msg = True, "AGENTS.md gesichert: " + os.path.basename(saved)
            except (vibe_storage.StorageError, OSError) as e:
                ok, msg = False, str(e)
            extra["view"] = vibe.global_agents_view()
        elif act == "restore":
            if not body.get("confirm"):
                return self._error(
                    400,
                    "rejected",
                    "Restore ohne Bestätigung nicht möglich — senden "
                    'Sie {"action": "restore", "confirm": true}.',
                )
            try:
                vibe_storage.restore_backup(
                    vibe.global_agents_backup_dir(),
                    str(body.get("name") or ""),
                    vibe.global_agents_path(None),
                    label="AGENTS.md",
                )
                ok, msg = True, "AGENTS.md wiederhergestellt"
            except (vibe_storage.StorageError, OSError) as e:
                ok, msg = False, str(e)
            extra["view"] = vibe.global_agents_view()
        else:
            return self._error(400, "rejected", "Unbekannte Aktion")
        return ok, msg, extra

    # ---------- MCP-Werkzeuge ----------
    def _post_mcp(self, body):
        name = body.get("name", "")
        extra = {}
        act = body.get("action")
        scope = known_scope(body.get("scope", "global"))
        entry = body.get("entry")
        try:
            if act == "save":
                p = vibe_mcp.save(
                    scope,
                    name,
                    entry,
                    body.get("old_name") or None,
                    bool(body.get("create")),
                    expected=body.get("expected"),
                )
                ok, msg = (
                    True,
                    (
                        "Gespeichert in "
                        + p
                        + " (Sicherung in config-backups). opencode liest die Konfiguration beim nächsten Start."
                    ),
                )
            elif act == "delete":
                vibe_mcp.delete(scope, name)
                ok, msg = True, "Gelöscht (Sicherung in config-backups)"
            elif act == "toggle":
                en = vibe_mcp.toggle(scope, name)
                extra["enabled"] = bool(en)
                ok, msg = True, "aktiviert" if en else "deaktiviert"
            elif act == "test":
                extra["result"] = vibe_mcp.test(scope, name or None, entry)
                ok, msg = True, "Test beendet"
            else:
                ok, msg = False, "Unbekannte Aktion"
        except vibe_storage.ConcurrentChangeError as e:
            return self._error(409, "conflict", str(e))
        except ValueError as e:
            ok, msg = False, str(e)
        return ok, msg, extra

    # ---------- GitHub ----------
    def _post_github(self, body):
        name = body.get("name", "")
        known(name)
        extra = {}
        act = body.get("action") or "status"
        ok, msg = True, ""
        try:
            if act == "settings":
                values = {}
                if "enabled" in body:
                    values["GITHUB_ENABLED"] = "1" if body.get("enabled") else ""
                if "repo" in body:
                    repo = str(body.get("repo") or "").strip()
                    if repo and not vibe_github.RE_REPO.match(repo):
                        raise ValueError("Repository in der Form owner/name angeben")
                    values["GITHUB_REPO"] = repo
                if "label" in body:
                    label = str(body.get("label") or "").strip()
                    if any(c in label for c in ("\n", "\r", "\x00")):
                        raise ValueError("Label darf keine Zeilenumbrüche enthalten")
                    values["GITHUB_LABEL"] = label
                if "api" in body:
                    api = str(body.get("api") or "").strip()
                    if api:
                        vibe_github.check_api(api)
                    values["GITHUB_API"] = api
                if "base" in body:
                    base = str(body.get("base") or "").strip()
                    if base:
                        # AP9: Basis-Branch für Merge-Requests; die
                        # Validierung teilt sich mit checkout/push.
                        base = vibe_github.branch_name(base)
                    values["GITHUB_BASE"] = base
                if "auto_merge" in body:
                    # AP4 (T-G0): Auto-Merge-Schalter als binärer Wert.
                    values["GITHUB_AUTO_MERGE"] = "1" if body.get("auto_merge") else ""
                if "issues_enabled" in body:
                    # AP3: Issues-Sync als binäres Opt-in (nur "1").
                    values["GITHUB_ISSUES_ENABLED"] = "1" if body.get("issues_enabled") else ""
                if "issues_in_progress" in body:
                    label_value = str(body.get("issues_in_progress") or "").strip()
                    if any(c in label_value for c in ("\n", "\r", "\x00")):
                        raise ValueError("In-Progress-Label darf keine Zeilenumbrüche enthalten")
                    values["GITHUB_ISSUES_IN_PROGRESS"] = label_value
                if "issues_ready" in body:
                    ready_value = str(body.get("issues_ready") or "").strip()
                    if any(c in ready_value for c in ("\n", "\r", "\x00")):
                        raise ValueError("Ready-Label darf keine Zeilenumbrüche enthalten")
                    values["GITHUB_ISSUES_READY"] = ready_value
                if "issues_assignee" in body:
                    assignee_value = str(body.get("issues_assignee") or "").strip()
                    if any(c in assignee_value for c in ("\n", "\r", "\x00", "/", "\\")):
                        raise ValueError(
                            "Assignee darf keine Steuerzeichen oder Schrägstriche enthalten"
                        )
                    values["GITHUB_ISSUES_ASSIGNEE"] = assignee_value
                if "package_branch_pattern" in body:
                    pattern = str(body.get("package_branch_pattern") or "").strip()
                    vibe_packages.validate_branch_pattern(pattern)
                    values["PACKAGE_BRANCH_PATTERN"] = pattern
                if "git_name" in body or "git_email" in body:
                    # Name und E-Mail sind eine gemeinsame Identität: beide
                    # werden zusammen geschrieben (Autor-/Committer-Name,
                    # Autor-/Committer-E-Mail).
                    if "git_name" not in body or "git_email" not in body:
                        raise ValueError("Git-Name und Git-E-Mail müssen gemeinsam gesetzt werden")
                    git_name = str(body.get("git_name") or "").strip()
                    if not git_name:
                        raise ValueError("Git-Name darf nicht leer sein")
                    if any(ord(c) < 32 or ord(c) == 127 for c in git_name):
                        raise ValueError("Git-Name darf keine Steuerzeichen enthalten")
                    git_email = str(body.get("git_email") or "").strip()
                    if not git_email:
                        raise ValueError("Git-E-Mail darf nicht leer sein")
                    if any(ord(c) < 32 or ord(c) == 127 for c in git_email):
                        raise ValueError("Git-E-Mail darf keine Steuerzeichen enthalten")
                    values["GIT_AUTHOR_NAME"] = git_name
                    values["GIT_COMMITTER_NAME"] = git_name
                    values["GIT_AUTHOR_EMAIL"] = git_email
                    values["GIT_COMMITTER_EMAIL"] = git_email
                if values:
                    vibe.set_env_values(name, values)
                msg = "GitHub-Einstellungen gespeichert"
                extra["github"] = vibe.github_status(name)
            elif act == "link":
                url = str(body.get("url") or "").strip()
                if not url:
                    raise ValueError("Remote-Adresse fehlt")
                extra["github"] = vibe.github_link(name, url)
                msg = "Verknüpfung gespeichert: " + vibe_github.mask_url(url)
            elif act == "unlink":
                extra["github"] = vibe.github_unlink(name)
                msg = "Verknüpfung gelöst"
            elif act == "token.save":
                # B7/AP9: Token in der Oberfläche hinterlegen — seit
                # AP9 je Projekt, verschlüsselt im Zustandsordner.
                vibe_github.save_project_token(vibe.ppath(name), body.get("token") or "")
                extra["github"] = vibe.github_status(name)
                extra["auth"] = (extra["github"] or {}).get("auth")
                msg = "GitHub-Token für dieses Projekt gespeichert (verschlüsselt)"
            elif act == "token.clear":
                vibe_github.delete_project_token(vibe.ppath(name))
                extra["github"] = vibe.github_status(name)
                extra["auth"] = (extra["github"] or {}).get("auth")
                msg = "GitHub-Token für dieses Projekt entfernt"
            elif act == "fetch":
                ok, msg = vibe_github.fetch(vibe.ppath(name))
                extra["github"] = vibe_github.status(name)
            elif act == "pull":
                ok, msg = vibe_github.pull(vibe.ppath(name))
                extra["github"] = vibe_github.status(name)
            elif act == "push":
                ok, msg = vibe_github.push(
                    vibe.ppath(name),
                    branch=str(body.get("branch") or ""),
                    target=str(body.get("target") or ""),
                )
                extra["github"] = vibe_github.status(name)
            elif act == "checkout":
                ok, msg = vibe_github.checkout_branch(vibe.ppath(name), body.get("branch") or "")
                extra["github"] = vibe_github.status(name)
            elif act == "connection":
                # AP9: Verbindungsprüfung für die Oberfläche; wirft
                # niemals, das Ergebnis wird direkt angezeigt.
                view = vibe_github.connection(vibe.ppath(name))
                ok = bool(view.get("ok"))
                msg = view.get("message") or ("Verbindung: " + ("OK" if ok else "FEHLER"))
                extra["connection"] = view
            elif act == "issues.sync":
                # AP3: Pull + Push + Close; ohne Opt-in klare Meldung und
                # kein Netz. Die Statistik steht unter extra["stats"].
                config = vibe_github.read_config(vibe.github_env_path(name))
                if not config["issues_enabled"]:
                    raise ValueError(
                        "Issues-Sync ist für dieses Projekt nicht aktiv (GITHUB_ISSUES_ENABLED=1)."
                    )
                stats = vibe_issues.sync_issues(vibe.ppath(name), config)
                extra["stats"] = stats
                msg = vibe_issues.sync_message(stats)
            elif act == "issues.state":
                config = vibe_github.read_config(vibe.github_env_path(name))
                if not config["issues_enabled"]:
                    raise ValueError(
                        "Issues-Sync ist für dieses Projekt nicht aktiv (GITHUB_ISSUES_ENABLED=1)."
                    )
                number = vibe_issues.set_issue_state(
                    vibe.ppath(name),
                    config,
                    str(body.get("id") or ""),
                    str(body.get("state") or ""),
                )
                msg = "Zustand von Issue #" + str(number) + " gespeichert"
            elif act == "pr":
                result = vibe.github_pr(
                    name,
                    title=body.get("title") or None,
                    base=body.get("base") or None,
                    confirm=bool(body.get("confirm")),
                )
                if not result.get("ok"):
                    ok = False
                msg = result.get("message") or ""
                extra["pull_request"] = result
            else:
                ok, msg = False, "Unbekannte Aktion"
                extra["github"] = vibe_github.status(name)
        except ValueError as e:
            ok, msg = False, str(e)
            extra["github"] = vibe_github.status(name)
        try:
            extra["github"] = extra.get("github") or vibe_github.status(name)
        # Die Statusansicht ist best effort: Alle praktischen Ursachen
        # dort sind Dateisystem- oder Text- und Adress-Lesefehler;
        # Git-Aufrufe fängt vibe_github selbst ab.
        except (OSError, ValueError):
            pass
        return ok, msg, extra

    def _post_costs(self, body):
        name = body.get("name", "")
        if body.get("action") != "prices_global":
            known(name)
        extra = {}
        act = body.get("action") or "prices"
        ok, msg = True, ""
        try:
            if act == "prices":
                vibe.costs_set_prices(name, body.get("prices") or {}, expected=body.get("expected"))
                msg = "Preise gespeichert"
                extra["costs"] = vibe.costs_project(name)
            elif act == "prices_global":
                vibe.costs_set_global_prices(body.get("prices"))
                msg = "Globale Preise gespeichert"
            else:
                ok, msg = False, "Unbekannte Aktion"
        except vibe_storage.ConcurrentChangeError as e:
            return self._error(409, "conflict", str(e))
        except ValueError as e:
            ok, msg = False, str(e)
        return ok, msg, extra

    def stream(self, name, kind):
        """Sendet den Protokollstand als SSE-Antwort, bis STOP gesetzt wird."""
        path = vibe.logpath(name, "verify" if kind == "verify" else "run")
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Cache-Control", "no-store")
        self.end_headers()

        def send(lines):
            self.wfile.write(("data: " + json.dumps(lines, ensure_ascii=False) + "\n\n").encode())
            self.wfile.flush()

        try:
            pos = os.path.getsize(path) if os.path.exists(path) else 0
            send(vibe_services.tail(path, 80) or ["(noch keine Ausgabe)"])
            while not STOP.is_set():
                if STOP.wait(1):
                    break
                if os.path.exists(path):
                    size = os.path.getsize(path)
                    if size < pos:
                        pos = 0
                    if size > pos:
                        with open(path, "rb") as f:
                            f.seek(pos)
                            chunk = f.read()
                            pos = size
                        send(ANSI.sub("", chunk.decode("utf-8", "replace")).splitlines())
                        continue
                self.wfile.write(b": ping\n\n")
                self.wfile.flush()
            if STOP.is_set():
                send(["Dashboard wird beendet."])
        except (BrokenPipeError, ConnectionResetError, OSError):
            pass
        finally:
            self.close_connection = True


STATIC_FILES = {
    "/static/i18n.js": ("web/i18n.js", "application/javascript"),
    # Design-System und Ansichtsdateien der Oberfläche. Die Freigabeliste
    # bleibt ausdrücklich — es gibt keinen Wildcard-Zugriff.
    "/static/nova.css": ("web/nova.css", "text/css"),
    "/static/nova-core.js": ("web/nova-core.js", "application/javascript"),
    "/static/nova-setup.js": ("web/nova-setup.js", "application/javascript"),
    "/static/nova-home.js": ("web/nova-home.js", "application/javascript"),
    "/static/nova-project.js": ("web/nova-project.js", "application/javascript"),
    "/static/nova-output.js": ("web/nova-output.js", "application/javascript"),
    "/static/nova-agents.js": ("web/nova-agents.js", "application/javascript"),
    "/static/nova-activity.js": ("web/nova-activity.js", "application/javascript"),
    "/static/nova-settings.js": ("web/nova-settings.js", "application/javascript"),
    # F34: Auswertungen (Kosten, Läufe, Umgebung); WP3 liefert den Inhalt.
    "/static/nova-evals.js": ("web/nova-evals.js", "application/javascript"),
    # WP6: die Dateien liegen noch nicht in bin/web/ (eigene Arbeitspakete).
    # Ein fehlendes Ziel führt in static_asset zu None und damit zum normalen 404.
    "/static/vibe.svg": ("web/vibe.svg", "image/svg+xml"),
    "/static/nova-widgets.js": ("web/nova-widgets.js", "application/javascript"),
    # GH-294: Begriffshilfe und verständliche Fehler (stabile Klassen).
    "/static/nova-glossary.js": ("web/nova-glossary.js", "application/javascript"),
    "/static/nova-errors.js": ("web/nova-errors.js", "application/javascript"),
    # GH-295: Demo-Knopf, Tour und schreibgeschützte Demo-Aktionen.
    "/static/nova-demo.js": ("web/nova-demo.js", "application/javascript"),
    # ES-Module der Sprachdateien und der aufgeteilten Nova-Dateien.
    # Weiterhin eine explizite Freigabeliste.
    "/static/i18n-core.js": ("web/i18n-core.js", "application/javascript"),
    "/static/i18n-en-1.js": ("web/i18n-en-1.js", "application/javascript"),
    "/static/i18n-en-2.js": ("web/i18n-en-2.js", "application/javascript"),
    "/static/i18n-de-1.js": ("web/i18n-de-1.js", "application/javascript"),
    "/static/i18n-de-2.js": ("web/i18n-de-2.js", "application/javascript"),
    "/static/nova-core-base.js": ("web/nova-core-base.js", "application/javascript"),
    "/static/nova-core-shell.js": ("web/nova-core-shell.js", "application/javascript"),
    "/static/nova-project-core.js": ("web/nova-project-core.js", "application/javascript"),
    "/static/nova-project-list.js": ("web/nova-project-list.js", "application/javascript"),
    "/static/nova-project-actions.js": ("web/nova-project-actions.js", "application/javascript"),
    "/static/nova-project-status.js": ("web/nova-project-status.js", "application/javascript"),
    "/static/nova-project-detail.js": ("web/nova-project-detail.js", "application/javascript"),
    "/static/nova-project-verify.js": ("web/nova-project-verify.js", "application/javascript"),
    "/static/nova-settings-base.js": ("web/nova-settings-base.js", "application/javascript"),
    "/static/nova-models.js": ("web/nova-models.js", "application/javascript"),
    "/static/nova-settings-mcp.js": ("web/nova-settings-mcp.js", "application/javascript"),
    "/static/nova-settings-teams.js": ("web/nova-settings-teams.js", "application/javascript"),
    "/static/nova-boot.js": ("web/nova-boot.js", "application/javascript"),
    "/static/nova-chat.js": ("web/nova-chat.js", "application/javascript"),
}


def _settings_meta():
    """GH-117: Einstellungen als attributsicheres JSON für das Meta-Feld.

    ``html.escape(..., quote=True)`` maskiert Anführungszeichen und
    Sonderzeichen, damit der Wert nicht aus dem ``content``-Attribut
    ausbrechen kann. Es werden nur die effektiven Einstellungen ohne
    Geheimnisse ausgegeben.
    """
    return html.escape(
        json.dumps(vibe_settings.view(vibe_paths.current().state), ensure_ascii=False),
        quote=True,
    )


def page():
    """Liefert die Oberfläche aus der eigenen HTML-Datei.

    Der opencode-Link kommt aus einem Meta-Feld; damit bleibt das getrennte
    JavaScript unverändert und ohne serverseitige Textersetzung. Der einmal
    gelesene Inhalt wird am Funktionsobjekt abgelegt, damit der Modulnamensbereich
    keine globale Änderung fürs Zwischenspeichern braucht.
    """
    if page.cache is None:
        with open(os.path.join(HERE, "web", "index.html"), encoding="utf-8") as handle:
            page.cache = handle.read()
    # AP21 v2: <html lang> und <meta name="vibe-language"> erhalten die global
    # gespeicherte Sprache. Der Wert stammt aus der Whitelist LANGUAGES und ist
    # damit fuer HTML-Attribute ungefaehrlich (kein Benutzer-Freitext).
    language = language_data()["language"]
    return (
        page.cache.replace("__OPENCODE_URL__", vibe_paths.current().opencode_url)
        .replace("__VIBE_LANG__", language)
        .replace("__VIBE_SETTINGS__", _settings_meta())
    )


page.cache = None  # type: ignore[attr-defined]  # Cache am Funktionsobjekt


def static_asset(path):
    """Liest ausschließlich die freigegebenen statischen Dateien."""
    entry = STATIC_FILES.get(path)
    if entry is None:
        return None, None
    name, ctype = entry
    try:
        with open(os.path.join(HERE, name), "rb") as handle:
            return handle.read(), ctype
    except OSError:
        return None, None


def _startup_config():
    """Lädt ui.json und löst die Startpfade für den Serverprozess auf.

    ui.json (Port/Bind) wird hier geladen, nicht beim Import — der Import
    bleibt damit frei von Dateisystem-Nebenwirkungen. Priorität: Defaults
    < ui.json < Umgebung < CLI-Übergabe (vibe_paths.resolve). Eine defekte
    ui.json beendet den Start mit einer klaren Meldung.
    """
    try:
        data = vibe_ui_config.load(vibe_paths.current().state)
        resolved = vibe_paths.resolve(
            extra_config=vibe_ui_config.config_extra(vibe_paths.current().state) or None
        )
    except (vibe_ui_config.ConfigError, vibe_paths.ConfigError) as error:
        raise SystemExit("Pfadkonfiguration: " + str(error)) from error
    return data, resolved


if __name__ == "__main__":
    # Kein erneuter Container-Eintritt: vibe ui startet dieses Skript bereits
    # mit den aufgelösten Pfaden im richtigen Kontext.
    os.environ["VIBE_NO_CONTAINER"] = "1"
    # AP13: ui.json (Port/Bind) wird hier geladen, nicht beim Import — der
    # Import bleibt damit frei von Dateisystem-Nebenwirkungen. Priorität:
    # Defaults < ui.json < Umgebung < CLI-Übergabe (vibe_paths.resolve).
    UI_DATA, RESOLVED = _startup_config()
    TOKEN, INSTANCE = prepare_runtime(RESOLVED)
    # GH-570: Ohne bwrap gibt es keinen PID-Namespace; der Dashboard-Prozess
    # wird best effort zum Linux-Subreaper, damit der Stop-Pfad verwaiste
    # Nachfahren von Chat-Jobs einsammeln kann. Fehler brechen den Start nicht ab.
    vibe_chat.enable_child_subreaper()
    # GH-257: einmalige Datenmigration (Profile/Teams) vor dem Ausliefern.
    vibe_migrations.apply(RESOLVED.state)
    # GH-130: Modell-Cache beim Start und danach täglich aktualisieren.
    vibe.models_start_refresh_scheduler()
    # Selber Testpin wie oben: SRV bleibt Modulattribut (tests/unit).
    SRV = ThreadingHTTPServer(  # pylint: disable=invalid-name
        (RESOLVED.ui_bind, RESOLVED.ui_port), H
    )
    # Keine daemon-Handler: server_close() wartet auf die Streams, die STOP
    # innerhalb einer Sekunde sehen. So endet der Prozess sauber statt mitten
    # in einer offenen Antwort abgeschnitten zu werden.
    SRV.daemon_threads = False
    for sig in (signal.SIGTERM, signal.SIGHUP, signal.SIGINT):
        signal.signal(sig, request_stop)
    print(
        "vibe-web läuft auf "
        f"http://{RESOLVED.ui_bind}:{RESOLVED.ui_port}/  (Token in {RESOLVED.web_token})",
        flush=True,
    )
    try:
        SRV.serve_forever()
    finally:
        STOP.set()
        with contextlib.suppress(Exception):
            SRV.server_close()
        with contextlib.suppress(Exception):
            release_runtime_owner(RESOLVED, INSTANCE)
    if RESTART.is_set():
        # GH-57: gleiche CLI/Umgebung, aber der geplante Port/Bind aus
        # ui.json muss Vorrang vor der ursprünglichen Umgebung erhalten.
        planned_port = (
            UI_DATA.get("ui_port") if UI_DATA.get("ui_port") is not None else RESOLVED.ui_port
        )
        planned_bind = (
            UI_DATA.get("ui_bind") if UI_DATA.get("ui_bind") is not None else RESOLVED.ui_bind
        )
        os.environ["VIBE_UI_PORT"] = str(planned_port)
        os.environ["VIBE_UI_BIND"] = str(planned_bind)
        os.environ["VIBE_WEB_KEEP_TOKEN"] = "1"
        os.execv(sys.executable, [sys.executable, "-m", "vibe.vibe_web", *sys.argv[1:]])
    print("vibe-web beendet.", flush=True)
