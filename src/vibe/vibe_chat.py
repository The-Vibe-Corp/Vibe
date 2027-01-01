#!/usr/bin/env python3
"""Support-Chat mit dem globalen Vibe-Agenten (GH-278).

Der Chat ist nur verfügbar, wenn ein globaler Agent die reservierte Rolle
``vibe`` trägt. Jede Unterhaltung liegt als eigene JSON-Datei unter
``<runtime>/chat``; gespeichert werden die letzten fünf Sitzungen. Ein Auftrag
läuft als eigener ``opencode run --format json``-Prozess im Laufzeitordner und
wird von einem Hintergrund-Thread verfolgt.

Nur Text- und Fehlerteile des Agenten werden als Assistenten-Nachrichten
gespeichert. Denk-/Reasoning-Ereignisse bleiben ausdrücklich außen vor: Die
Oberfläche zeigt sie nie und sie gehören auch nicht in den Verlauf.
"""

import json
import math
import os
import queue
import re
import signal
import subprocess
import threading
import time
import uuid

from vibe import vibe_agents, vibe_storage

SESSION_LIMIT = 5
MAX_TEXT = 8000
JOB_TIMEOUT = 300
STOP_GRACE = 1.0
STOP_POLL = 0.02
STOP_WATCH_SETTLE = 0.15
STOP_WATCH_INTERVAL = 0.1
SESSION_ID_RE = re.compile(r"^c[0-9a-f]{12}$")
MAX_TITLE = 60

# Ein Auftrag je Chat-Sitzung. Beendete Aufträge bleiben für die Anzeige
# erhalten, bis ein neuer Auftrag sie ersetzt.
JOBS = {}
JOBS_LOCK = threading.Lock()
# Kurze Sperre nur für lesend-ändernde Schreibvorgänge an Sitzungsdateien.
STORE_LOCK = threading.Lock()
# Pro Prozessbild neu; nach einem execv-Start (gleiche PID, neue Imports)
# unterscheidet sich die Kennung vom zuvor persistierten Besitzer.
OWNER_INSTANCE = uuid.uuid4().hex


# ---------- Sitzungsspeicher ----------
def chat_dir(runtime):
    """Ordner aller Chat-Sitzungen im Laufzeitbereich."""
    return os.path.join(os.fspath(runtime), "chat")


def session_id():
    """Neue Chat-Sitzungskennung; das Muster begrenzt jeden Pfad aus Eingaben."""
    return "c" + uuid.uuid4().hex[:12]


def _valid_sid(sid):
    return isinstance(sid, str) and bool(SESSION_ID_RE.match(sid))


def _session_path(runtime, sid):
    if not _valid_sid(sid):
        raise ValueError("Ungültige Chat-Session-ID: " + str(sid)[:60])
    return os.path.join(chat_dir(runtime), sid + ".json")


def jobs_dir(runtime):
    """Ordner der persistierten Auftragszustände im Laufzeitbereich."""
    return os.path.join(chat_dir(runtime), "jobs")


def _job_path(runtime, sid):
    if not _valid_sid(sid):
        raise ValueError("Ungültige Chat-Session-ID: " + str(sid)[:60])
    return os.path.join(jobs_dir(runtime), sid + ".json")


def _job_start_lock_path(runtime, sid):
    """Eigener Sperrpfad für serielle Startversuche je Sitzung.

    Bewusst nicht die Auftragsdatei selbst: deren Schreibsperre wird in
    ``vibe_storage.write_text`` bereits gehalten und darf nicht verschachtelt
    werden.
    """
    if not _valid_sid(sid):
        raise ValueError("Ungültige Chat-Session-ID: " + str(sid)[:60])
    return os.path.join(jobs_dir(runtime), sid + ".start.lock")


def _job_write_lock_path(runtime, sid):
    """Eigener Sperrpfad für geordnete Auftragsschreibvorgänge je Sitzung."""
    if not _valid_sid(sid):
        raise ValueError("Ungültige Chat-Session-ID: " + str(sid)[:60])
    return os.path.join(jobs_dir(runtime), sid + ".write.lock")


def _stamp(now=None):
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(time.time() if now is None else now))


def _write_session(runtime, record, expected=None):
    payload = json.dumps(record, ensure_ascii=False, indent=1) + "\n"
    vibe_storage.write_text(
        _session_path(runtime, record["id"]), payload, expected=expected, mode=0o600
    )


def _normalize(message):
    """Prüft eine Nachricht und entfernt Rand-Leerzeichen (für Titel)."""
    if not isinstance(message, str):
        raise ValueError("Nachricht muss Text sein")
    if "\x00" in message:
        raise ValueError("Nachricht enthält ein Steuerzeichen")
    return message.strip()


def _message_text(message):
    """Prüft Nachrichtentext, ohne den gespeicherten Inhalt zu verändern."""
    if not isinstance(message, str):
        raise ValueError("Nachricht muss Text sein")
    if "\x00" in message:
        raise ValueError("Nachricht enthält ein Steuerzeichen")
    return message


def _read_session(path, sid):
    try:
        with open(path, encoding="utf-8") as handle:
            record = json.load(handle)
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        return None
    if not isinstance(record, dict) or record.get("id") != sid:
        return None
    messages = record.get("messages")
    if not isinstance(messages, list):
        return None
    record.setdefault("title", "")
    record.setdefault("created", "")
    record.setdefault("updated", "")
    record.setdefault("opencode_session", "")
    if not isinstance(record["opencode_session"], str):
        record["opencode_session"] = ""
    return record


def load_session(runtime, sid):
    """Vollständiger Sitzungssatz oder ``None`` für unbekannte/kaputte IDs."""
    if not _valid_sid(sid):
        return None
    return _read_session(_session_path(runtime, sid), sid)


def _entries(runtime):
    """Sitzungsdateien mit Änderungszeit, neueste zuerst."""
    folder = chat_dir(runtime)
    try:
        names = os.listdir(folder)
    except FileNotFoundError:
        return []
    entries = []
    for name in names:
        if not name.endswith(".json"):
            continue
        sid = name[: -len(".json")]
        if not SESSION_ID_RE.match(sid):
            continue
        path = os.path.join(folder, name)
        try:
            mtime = os.path.getmtime(path)
        except OSError:
            mtime = 0.0
        entries.append((mtime, sid, path))
    entries.sort(key=lambda entry: (entry[0], entry[1]), reverse=True)
    return entries


def prune(runtime):
    """Löscht alle Sitzungen außer den neuesten ``SESSION_LIMIT`` samt Auftrag."""
    removed = []
    for _mtime, sid, path in _entries(runtime)[SESSION_LIMIT:]:
        try:
            os.remove(path)
        except FileNotFoundError:
            continue
        except OSError:
            # Eine gesperrte oder bereits entfernte Datei darf die Übersicht
            # nicht verhindern; sie bleibt beim nächsten Aufruf erneut Kandidat.
            continue
        removed.append(sid)
        try:
            os.remove(_job_path(runtime, sid))
        except OSError:
            # Fehlt die Auftragsdatei bereits, ist das Ziel schon erreicht.
            pass
    return removed


def list_sessions(runtime):
    """Zusammenfassungen der letzten Sitzungen, neueste zuerst."""
    prune(runtime)
    result = []
    for _mtime, sid, path in _entries(runtime)[:SESSION_LIMIT]:
        record = _read_session(path, sid)
        if record is None:
            continue
        result.append(
            {
                "id": record["id"],
                "title": record.get("title", ""),
                "created": record.get("created", ""),
                "updated": record.get("updated", ""),
                "message_count": len(record["messages"]),
            }
        )
    return result


def new_session(runtime, title=""):
    """Legt eine leere Sitzung an und räumt ältere Sitzungen auf."""
    folder = chat_dir(runtime)
    os.makedirs(folder, exist_ok=True)
    title = _normalize("" if title is None else title)[:MAX_TITLE]
    now = _stamp()
    for _attempt in range(8):
        record = {
            "id": session_id(),
            "title": title,
            "created": now,
            "updated": now,
            "opencode_session": "",
            "messages": [],
        }
        try:
            _write_session(runtime, record, expected=vibe_storage.MISSING)
        except vibe_storage.ConcurrentChangeError:
            continue
        prune(runtime)
        return record
    raise RuntimeError("Keine freie Chat-Session-ID gefunden")


def append_message(runtime, sid, role, text):
    """Hängt eine Nachricht an eine Sitzung und aktualisiert Zeit und Titel."""
    if role not in ("user", "assistant", "system"):
        raise ValueError("Unbekannte Rolle: " + str(role))
    text = _message_text(text)
    message = {"id": "m" + uuid.uuid4().hex[:12], "role": role, "text": text, "at": _stamp()}
    with STORE_LOCK:
        record = load_session(runtime, sid)
        if record is None:
            raise ValueError("Chat-Session nicht gefunden: " + str(sid))
        record["messages"].append(message)
        record["updated"] = message["at"]
        if role == "user" and not record.get("title"):
            record["title"] = " ".join(text.split())[:MAX_TITLE]
        _write_session(runtime, record)
    return message


def set_opencode_session(runtime, sid, oc_sid):
    """Merkt sich die opencode-Session der Unterhaltung."""
    oc_sid = str(oc_sid or "")
    with STORE_LOCK:
        record = load_session(runtime, sid)
        if record is None:
            raise ValueError("Chat-Session nicht gefunden: " + str(sid))
        record["opencode_session"] = oc_sid
        record["updated"] = _stamp()
        _write_session(runtime, record)
    return oc_sid


def public_session(record):
    """Öffentliche Sicht einer Sitzung; interne Felder gibt es derzeit nicht."""
    if not isinstance(record, dict):
        return None
    return dict(record)


# ---------- Agent und Ereignisse ----------
def available():
    """Chat verfügbar, sobald ein globaler Agent die Rolle ``vibe`` trägt."""
    return bool(vibe_agents.vibe_agent_name())


def agent_view():
    """Zustand des Vibe-Agenten für die Oberfläche."""
    return vibe_agents.vibe_agent_status()


def _error_text(event):
    error = event.get("error")
    if isinstance(error, dict):
        data = error.get("data") if isinstance(error.get("data"), dict) else {}
        message = data.get("message") or error.get("message") or error.get("name") or ""
    elif isinstance(error, str):
        message = error
    else:
        message = ""
    return " ".join(str(message).split())


def _tool_text(part):
    tool = part.get("tool") or part.get("name") or "?"
    state = part.get("state") if isinstance(part.get("state"), dict) else {}
    status = str(state.get("status") or "unbekannt")
    inputs = state.get("input") if isinstance(state.get("input"), dict) else {}
    detail = inputs.get("description") or inputs.get("command") or inputs.get("filePath") or ""
    detail = " ".join(str(detail).split())
    return str(tool) + " — " + status + (": " + detail if detail else "")


def _legacy_parts(event):
    """Teile des älteren ``message_end``-Formats."""
    message = event.get("message") if isinstance(event.get("message"), dict) else {}
    content = message.get("content")
    if isinstance(content, str):
        blocks = [{"type": "text", "text": content}]
    elif isinstance(content, list):
        blocks = content
    else:
        blocks = []
    parts = []
    for block in blocks:
        if not isinstance(block, dict):
            continue
        text = block.get("text")
        if not isinstance(text, str) or not text.strip():
            continue
        kind = block.get("type")
        if kind == "thinking":
            parts.append(("reasoning", text))
        elif kind == "text":
            parts.append(("text", text))
    return parts


def _content_parts(kind, event, part):
    """Inhaltsteile eines einzelnen opencode-Ereignisses."""
    if kind in ("text", "reasoning"):
        text = part.get("text")
        if isinstance(text, str) and text:
            return [(kind, text)]
        return []
    if kind in ("tool", "tool_use"):
        return [("tool", _tool_text(part))]
    if kind == "error":
        message = _error_text(event)
        return [("error", message)] if message else []
    return []


def event_parts(line):
    """Zerlegt eine JSON-Zeile von ``opencode run --format json``.

    Rückgabe ist eine Liste ``(kind, text)`` mit ``kind`` aus ``text``,
    ``reasoning``, ``tool``, ``error`` und ``session``. Reasoning-Teile werden
    ausgeliefert, damit Aufrufer sie bewusst verwerfen können; der Auftrag
    speichert sie nie.
    """
    if not isinstance(line, str):
        return []
    raw = line.strip()
    if not raw:
        return []
    try:
        event = json.loads(raw)
    except json.JSONDecodeError:
        return []
    if not isinstance(event, dict):
        return []
    parts = []
    session = event.get("sessionID") or event.get("session")
    if isinstance(session, str) and session:
        parts.append(("session", session))
    if event.get("type") == "message_end":
        return parts + _legacy_parts(event)
    part = event.get("part") if isinstance(event.get("part"), dict) else {}
    return parts + _content_parts(event.get("type"), event, part)


# ---------- Aufträge ----------
def _generation_number(value):
    """Persistierte Generation als nichtnegative Ganzzahl; Ungültiges zählt als 0."""
    if isinstance(value, bool):
        return 0
    try:
        number = int(value)
    except (TypeError, ValueError):
        return 0
    return number if number > 0 else 0


def _owner_pid(value):
    """Besitzer-PID als Ganzzahl; fehlend/unbekannt bedeutet 0."""
    if isinstance(value, bool):
        return 0
    try:
        pid = int(value)
    except (TypeError, ValueError):
        return 0
    return pid if pid > 0 else 0


def _timestamp_value(value):
    """Zeitstempel als Zahl; fehlende oder ungültige Werte zählen als 0."""
    if isinstance(value, bool):
        return 0.0
    try:
        number = float(value)
    except (TypeError, ValueError):
        return 0.0
    if number != number or number in (float("inf"), float("-inf")):
        return 0.0
    return number


def _job_generation(job):
    if not isinstance(job, dict):
        return 0
    return _generation_number(job.get("generation"))


def _timeout_source_value(value):
    """Herkunft des Zeitlimits; unbekannte oder alte Werte zählen als Default."""
    text = str(value or "")
    return text if text in ("default", "env", "argument") else "default"


def _progress_value(value):
    """Persistierbarer Fortschritt: nur normalisierter Werkzeugname und Zeit."""
    if not isinstance(value, dict):
        return None
    tool = value.get("tool")
    if not isinstance(tool, str):
        return None
    tool = " ".join(tool.split())[:80]
    if not tool:
        return None
    return {"tool": tool, "at": _timestamp_value(value.get("at"))}


def _stop_reason_value(value):
    """Persistierter Stoppgrund; unbekannte oder alte Werte zählen als leer."""
    text = str(value or "")
    return text if text in ("cancel", "timeout") else ""


def _starttime_value(value):
    """Startzeit einer PID als Ganzzahl oder ``None`` bei fehlender Angabe."""
    if value is None or isinstance(value, bool):
        return None
    try:
        number = int(value)
    except (TypeError, ValueError):
        return None
    return number if number >= 0 else None


def _agent_tree_record(tracker):
    """Serialisierbare Baumkenntnis ohne Prozessobjekte oder Dateideskriptoren."""
    if not isinstance(tracker, dict):
        return None
    pids = []
    for pid, starttime in sorted(tracker.get("pids", {}).items()):
        pid = _owner_pid(pid)
        if pid <= 0:
            continue
        pids.append([pid, _starttime_value(starttime)])
    return {
        "reliable": bool(tracker.get("reliable")),
        "root_pid": _owner_pid(tracker.get("root_pid")),
        "root_group": _owner_pid(tracker.get("root_group")),
        "token": str(tracker.get("token") or ""),
        "pids": pids,
    }


def _agent_tree_loaded(value):
    """Geladene Baumkenntnis mit sicheren Standardwerten oder ``None``."""
    if not isinstance(value, dict):
        return None
    raw_pids = value.get("pids")
    if not isinstance(raw_pids, list):
        return None
    raw_token = value.get("token")
    token = raw_token if isinstance(raw_token, str) else ""
    reliable = bool(value.get("reliable"))
    pids = []
    for entry in raw_pids:
        if not isinstance(entry, (list, tuple)) or len(entry) != 2:
            reliable = False
            continue
        pid = _owner_pid(entry[0])
        if pid <= 0:
            reliable = False
            continue
        starttime = entry[1]
        if starttime is None:
            pids.append([pid, None])
            continue
        parsed = _starttime_value(starttime)
        if parsed is None:
            reliable = False
            continue
        pids.append([pid, parsed])
    return {
        "reliable": reliable,
        "root_pid": _owner_pid(value.get("root_pid")),
        "root_group": _owner_pid(value.get("root_group")),
        "token": token,
        "pids": pids,
    }


def _job_record(job):
    """Persistierbare Auftragsmetadaten ohne Prozess- oder Laufzeitobjekte."""
    params = job.get("params")
    return {
        "id": str(job.get("id") or ""),
        "chat": str(job.get("chat") or ""),
        "state": str(job.get("state") or ""),
        "session": str(job.get("session") or ""),
        "message": str(job.get("message") or ""),
        "code": str(job.get("code") or ""),
        "params": dict(params) if isinstance(params, dict) else {},
        "timeout": _timestamp_value(job.get("timeout")),
        "timeout_source": _timeout_source_value(job.get("timeout_source")),
        "started": _timestamp_value(job.get("started")),
        "ended": job.get("ended", 0),
        "generation": _job_generation(job),
        "owner_pid": _owner_pid(job.get("owner_pid")),
        "owner_instance": str(job.get("owner_instance") or ""),
        "agent_pid": _owner_pid(job.get("agent_pid")),
        "agent_pgid": _owner_pid(job.get("agent_pgid")),
        "progress": _progress_value(job.get("progress")),
        "stop_reason": _stop_reason_value(job.get("stop_reason")),
        "agent_tree": _agent_tree_record(job.get("stop_tracker")),
    }


def _should_replace(current, candidate):
    """Wahr, wenn ``candidate`` den persistierten Stand ``current`` ersetzen darf.

    Höhere Generation gewinnt. Bei gleicher Generation entscheidet nur bei
    derselben Auftragskennung die spätere Endzeit; verschiedene Aufträge mit
    gleicher Generation werden nicht über ``ended`` gegeneinander geordnet.
    """
    current_generation = _job_generation(current)
    candidate_generation = _job_generation(candidate)
    if candidate_generation != current_generation:
        return candidate_generation > current_generation
    if candidate.get("id") != current.get("id"):
        return False
    return _timestamp_value(candidate.get("ended")) >= _timestamp_value(current.get("ended"))


def _persist_record(runtime, sid, record):
    """Schreibt ``record`` geordnet; ältere Stände überschreiben nichts Neueres."""
    if not runtime or not _valid_sid(sid):
        return False
    try:
        with STORE_LOCK:
            with vibe_storage.locked(_job_write_lock_path(runtime, sid)):
                current = _read_job(runtime, sid)
                if current is not None and not _should_replace(current, record):
                    return False
                payload = json.dumps(record, ensure_ascii=False, indent=1) + "\n"
                vibe_storage.write_text(_job_path(runtime, sid), payload, mode=0o600)
                return True
    except OSError:
        # Ein nicht schreibbarer Laufzeitordner darf den Auftrag nicht
        # anhalten; der Speicherzustand bleibt maßgeblich.
        return False


def _persist_job(job):
    """Schreibt den aktuellen Auftragszustand geordnet unter ``STORE_LOCK``.

    Der Aufrufer hält bereits ``JOBS_LOCK``. Die Sperrreihenfolge ist damit
    stets ``JOBS_LOCK`` vor ``STORE_LOCK`` vor der Schreibsperre; keine Stelle
    nimmt ``JOBS_LOCK`` bei gehaltenem ``STORE_LOCK``. Ein älterer Schreiber
    wird gegen den aktuellen Dateistand abgelehnt.
    """
    runtime = job.get("runtime")
    sid = str(job.get("chat") or "")
    if not runtime or not _valid_sid(sid):
        return False
    return _persist_record(runtime, sid, _job_record(job))


def _read_job(runtime, sid):
    """Persistierter Auftrag oder ``None``; fehlende Felder erhalten Defaults."""
    if not _valid_sid(sid):
        return None
    try:
        with open(_job_path(runtime, sid), encoding="utf-8") as handle:
            record = json.load(handle)
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        return None
    if not isinstance(record, dict):
        return None
    params = record.get("params")
    return {
        "id": str(record.get("id") or ""),
        "chat": str(record.get("chat") or sid),
        "state": str(record.get("state") or ""),
        "session": str(record.get("session") or ""),
        "message": str(record.get("message") or ""),
        "code": str(record.get("code") or ""),
        "params": dict(params) if isinstance(params, dict) else {},
        "timeout": _timestamp_value(record.get("timeout")),
        "timeout_source": _timeout_source_value(record.get("timeout_source")),
        "started": _timestamp_value(record.get("started")),
        "ended": record.get("ended", 0),
        "generation": _generation_number(record.get("generation")),
        "owner_pid": _owner_pid(record.get("owner_pid")),
        "owner_instance": str(record.get("owner_instance") or ""),
        "agent_pid": _owner_pid(record.get("agent_pid")),
        "agent_pgid": _owner_pid(record.get("agent_pgid")),
        "progress": _progress_value(record.get("progress")),
        "stop_reason": _stop_reason_value(record.get("stop_reason")),
        "agent_tree": _agent_tree_loaded(record.get("agent_tree")),
        "_agent_tree_present": "agent_tree" in record,
    }


def _public(job, can_cancel=False):
    """Öffentliche Auftragssicht mit stabilem ``code`` und ``params`` für die UI.

    ``can_cancel`` ist nur für einen laufenden Auftrag mit lokalem Eintrag im
    aktuellen Prozess wahr; der Aufrufer bestimmt das anhand des gewählten
    Auftrags und der lokalen ``JOBS``-Zuordnung.
    """
    params = job.get("params")
    return {
        "id": job.get("id", ""),
        "state": job.get("state", ""),
        "session": job.get("session", "") or "",
        "message": job.get("message", "") or "",
        "code": job.get("code", "") or "",
        "params": dict(params) if isinstance(params, dict) else {},
        "timeout": _timestamp_value(job.get("timeout")),
        "timeout_source": _timeout_source_value(job.get("timeout_source")),
        "started": _timestamp_value(job.get("started")),
        "progress": _progress_value(job.get("progress")),
        "can_cancel": bool(can_cancel),
    }


def _pid_alive(pid):
    """PID-Lebendprüfung; unbekannte Fehler gelten vorsichtig als lebendig."""
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    except OSError:
        return True
    return True


def _is_zombie(pid):
    """Liest auf Linux den Prozesszustand ``Z`` aus ``/proc/<pid>/stat``."""
    try:
        with open("/proc/" + str(pid) + "/stat", encoding="utf-8", errors="replace") as handle:
            stat_text = handle.read()
    except OSError:
        return False
    end = stat_text.rfind(")")
    if end < 0 or end + 2 >= len(stat_text):
        return False
    return stat_text[end + 2 : end + 3] == "Z"


def _group_alive(pgid):
    """Wahr, wenn die POSIX-Prozessgruppe noch existiert."""
    pgid = _owner_pid(pgid)
    if os.name != "posix" or pgid <= 0:
        return False
    try:
        os.killpg(pgid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    except OSError:
        return True
    return True


def _agent_alive(pid, pgid=0):
    """Agent gilt als lebendig, solange Führer oder POSIX-Gruppe existiert.

    Ein bereits beendeter, aber noch nicht geernteter Kindprozess (Zombie)
    zählt nicht als lebendig; auf POSIX wird er, falls es unser Kind ist,
    direkt geerntet. Auch nach dem Ende des Führers bleibt der Agent lebendig,
    solange Mitglieder seiner Prozessgruppe existieren.
    """
    pid = _owner_pid(pid)
    if pid <= 0:
        return False
    if os.name == "posix":
        try:
            waited, _status = os.waitpid(pid, os.WNOHANG)
        except (ChildProcessError, OSError):
            waited = 0
        leader_dead = waited == pid or _is_zombie(pid)
        if not leader_dead and _pid_alive(pid):
            return True
        group = _owner_pid(pgid) or pid
        return _group_alive(group)
    return _pid_alive(pid)


def _reconcile_orphan(runtime, record):
    """Wandelt einen verwaisten laufenden Auftrag in terminal ``job.failed``.

    Eine laufende Instanz desselben Prozessbilds wird nie abgeglichen. Eine
    andere Besitzerinstanz (auch bei gleicher PID nach ``execv``) oder ein
    nachweislich toter Altbesitzer wird nur dann abgeglichen, wenn auch der
    Agent nicht mehr lebt; ein überlebendes Kind blockiert weiter.
    """
    if not isinstance(record, dict) or record.get("state") != "running":
        return record
    owner_instance = str(record.get("owner_instance") or "")
    if owner_instance == OWNER_INSTANCE:
        return record
    if not owner_instance:
        owner_pid = _owner_pid(record.get("owner_pid"))
        if owner_pid <= 0 or _pid_alive(owner_pid):
            return record
    agent_tree = record.get("agent_tree")
    tree_declared = bool(record.get("_agent_tree_present")) or agent_tree is not None
    if tree_declared or record.get("stop_reason"):
        # Neues Format oder laufender Stopp: ohne belastbare, vollständig
        # aufgelöste Baumkenntnis nie auf Führer/Gruppe allein abgleichen.
        if not isinstance(agent_tree, dict):
            return record
        if not agent_tree.get("reliable"):
            return record
        if _agent_tree_has_live_pid(agent_tree):
            return record
    if _agent_alive(record.get("agent_pid"), record.get("agent_pgid")):
        return record
    reconciled = dict(record)
    reconciled.pop("_agent_tree_present", None)
    reconciled["state"] = "error"
    reconciled["message"] = "Der Besitzerprozess des Auftrags ist beendet."
    reconciled["code"] = "job.failed"
    reconciled["params"] = {"detail": "owner exited"}
    reconciled["ended"] = time.time()
    sid = str(reconciled.get("chat") or "")
    if _persist_record(runtime, sid, reconciled):
        return reconciled
    current = _read_job(runtime, sid)
    return current if current is not None else reconciled


def _choose_job(local, persisted):
    """Wählt zwischen lokalem und persistiertem Auftrag nach Generation/Version."""
    if local is None:
        return persisted
    if persisted is None:
        return local
    local_generation = _job_generation(local)
    persisted_generation = _job_generation(persisted)
    if persisted_generation != local_generation:
        return persisted if persisted_generation > local_generation else local
    if persisted.get("id") != local.get("id"):
        return local
    if _timestamp_value(persisted.get("ended")) > _timestamp_value(local.get("ended")):
        return persisted
    return local


def _effective_job(runtime, sid):
    """Neuerer Auftrag aus lokalem Speicher oder Auftragsdatei, sonst ``None``.

    ``JOBS_LOCK`` wird nur für den lokalen Schnappschuss gehalten, nicht
    während des Dateizugriffs. Ein verwaister laufender Auftrag mit totem
    Besitzer wird beim Lesen als terminaler Fehler abgeglichen.
    """
    sid = str(sid)
    with JOBS_LOCK:
        local = dict(JOBS[sid]) if sid in JOBS else None
    persisted = _read_job(runtime, sid)
    if persisted is not None:
        persisted = _reconcile_orphan(runtime, persisted)
    chosen = _choose_job(local, persisted)
    if chosen is None:
        return None
    can_cancel = bool(local is not None and chosen is local and local.get("state") == "running")
    return _public(chosen, can_cancel=can_cancel)


def _next_generation(runtime, sid):
    """Nächste monotone Generation je Sitzung (max lokal/persistiert + 1)."""
    with JOBS_LOCK:
        local = JOBS.get(str(sid))
        local_generation = _job_generation(local) if local is not None else 0
    persisted = _read_job(runtime, sid)
    persisted_generation = _job_generation(persisted) if persisted is not None else 0
    return max(local_generation, persisted_generation) + 1


def _running_job(runtime, sid):
    """Wahr, wenn lokal oder wirksam persistiert ein Auftrag läuft."""
    with JOBS_LOCK:
        local = JOBS.get(str(sid))
        local_running = local is not None and local.get("state") == "running"
    if local_running:
        return True
    effective = _effective_job(runtime, sid)
    return effective is not None and effective.get("state") == "running"


def _proc_stat(pid):
    """Liest ``state``, ``ppid``, ``pgrp`` und Startzeit aus ``/proc/<pid>/stat``.

    Der Komm-Name kann Leerzeichen und Klammern enthalten; deshalb wird erst
    ab der letzten schließenden Klammer in Felder zerlegt. ``None`` bedeutet,
    dass der Prozess nicht (mehr) lesbar ist oder das Format unerwartet ist.
    """
    try:
        with open("/proc/" + str(pid) + "/stat", encoding="utf-8", errors="replace") as handle:
            stat_text = handle.read()
    except OSError:
        return None
    start = stat_text.find("(")
    end = stat_text.rfind(")")
    if start < 0 or end < start or end + 2 >= len(stat_text):
        return None
    rest = stat_text[end + 2 :].split()
    if len(rest) < 20:
        return None
    try:
        return {
            "state": rest[0],
            "ppid": int(rest[1]),
            "pgrp": int(rest[2]),
            "starttime": int(rest[19]),
        }
    except (TypeError, ValueError):
        return None


def _proc_read_error(pid):
    """Unterscheidet verschwundenen Prozess von einem ``/proc``-Lesefehler.

    ``FileNotFoundError`` bedeutet, dass der Prozess nicht mehr existiert.
    Jeder andere Fehler (z. B. ``PermissionError``) ist unbekannt und zählt
    fail-closed als potenziell lebendig.
    """
    try:
        with open("/proc/" + str(pid) + "/stat", encoding="utf-8", errors="replace") as handle:
            handle.read()
    except FileNotFoundError:
        return False
    except OSError:
        return True
    return True


def _pidfd_available():
    """Wahr, wenn POSIX-pidfd und atomares Signalisieren verfügbar sind."""
    return (
        os.name == "posix"
        and callable(getattr(os, "pidfd_open", None))
        and callable(getattr(signal, "pidfd_send_signal", None))
    )


def _proc_transition_state(pid):
    """Erkennt ein frisch geforktes Pre-exec-Kind zwischen Fork und Exec.

    Während dieser Übergangsphase liefert Linux für ``/environ`` häufig
    ``PermissionError``, obwohl der Prozess weder verschwunden noch dauerhaft
    unlesbar ist. Solche Prozesse haben typischerweise eine leere Kommandozeile
    oder ``FDSize: 0`` in ``/proc/<pid>/status``. Rückgabe: ``"transient"``,
    ``"gone"`` oder ``"live"``.
    """
    path = "/proc/" + str(pid)
    try:
        with open(path + "/cmdline", "rb") as handle:
            cmdline = handle.read()
    except FileNotFoundError:
        return "gone"
    except OSError:
        cmdline = None
    if cmdline == b"":
        return "transient"
    try:
        with open(path + "/status", encoding="utf-8", errors="replace") as handle:
            status_text = handle.read()
    except FileNotFoundError:
        return "gone"
    except OSError:
        status_text = ""
    for line in status_text.splitlines():
        if line.startswith("FDSize:"):
            try:
                if int(line.split(":", 1)[1].strip()) == 0:
                    return "transient"
            except (IndexError, ValueError):
                pass
            break
    return "live"


def _proc_error_result(pid):
    """Klassifiziert einen ``/proc``-Lesefehler nach der aktuellen Prozesslage.

    Ein inzwischen verschwundener Prozess, ein Zombie oder ein frisch
    geforktes Pre-exec-Kind (leere cmdline bzw. ``FDSize: 0``) ist kein Fehler
    der Baumkenntnis. Nur ein noch lebender Prozess mit echter Kommandozeile,
    der weiterhin unlesbar bleibt, gilt fail-closed als ``"error"``.
    """
    info = _proc_stat(pid)
    if info is None:
        if _proc_read_error(pid):
            return "error"
        return "none"
    if info["state"] == "Z":
        return "skip"
    transition = _proc_transition_state(pid)
    if transition == "gone":
        return "none"
    if transition == "transient":
        return "skip"
    return "error"


def _proc_environ_token(pid, token):
    """Prüft, ob ein Prozess derselben UID ``VIBE_CHAT_JOB_TOKEN`` trägt.

    Rückgabe: ``"match"``, ``"none"``, ``"skip"`` (andere UID oder Zombie),
    oder ``"error"`` bei unlesbarer/unparsebarer Umgebung. Die UID wird über
    ``os.stat('/proc/<pid>')`` geprüft, damit fremde Prozesse unberührt bleiben.
    """
    path = "/proc/" + str(pid)
    try:
        status = os.stat(path)
    except FileNotFoundError:
        return "none"
    except OSError:
        return _proc_error_result(pid)
    try:
        if status.st_uid != os.geteuid():
            return "skip"
    except (AttributeError, OSError):
        return _proc_error_result(pid)
    try:
        with open(path + "/environ", "rb") as handle:
            raw = handle.read()
    except FileNotFoundError:
        return "none"
    except OSError:
        return _proc_error_result(pid)
    if not isinstance(raw, (bytes, bytearray)):
        return _proc_error_result(pid)
    entries = bytes(raw).split(b"\x00")
    needle = ("VIBE_CHAT_JOB_TOKEN=" + str(token)).encode("utf-8")
    return "match" if needle in entries else "none"


def _post_token_liveness(pid, snapshot):
    """Nach einem Token-Env-Lesevorgang: lebt der Prozess noch unverändert?

    Rückgabe: ``"alive"``, ``"vanished"`` (verschwunden, Zombie geworden oder
    Startzeit geändert) oder ``"unknown"`` bei weiterhin unlesbarem ``/proc``.
    """
    after = _proc_stat(pid)
    if after is None:
        if _proc_read_error(pid):
            return "unknown"
        return "vanished"
    snap_start = snapshot.get("starttime") if isinstance(snapshot, dict) else None
    if snap_start is not None and after.get("starttime") != snap_start:
        return "vanished"
    if after.get("state") == "Z":
        if not isinstance(snapshot, dict) or snapshot.get("state") != "Z":
            return "vanished"
        return "alive"
    return "alive"


def _vanish_is_suspicious(snapshot, table, captured_pids):
    """Jeder verschwundene Token-Kandidat macht einen Scan-Durchlauf unrein.

    Ein während des Token-Scans verschwundener, zum Zombie gewordener oder
    durch PID-Wiederverwendung ersetzter Prozess derselben UID kann kurz
    zuvor Nachfahren in einer neuen Sitzung geforkt haben. Die Eltern-PID im
    Schnappschuss ist dafür kein verlässlicher Ausschluss (externe Subreaper
    können als lebende, nicht erfasste Eltern erscheinen). Deshalb blockiert
    jede solche Beobachtung den sauberen Abschluss dieses Durchlaufs; die
    Bestätigung wiederholt den Scan bounded statt fail-open abzuschließen.
    """
    return True


def _agent_tree_pids_live(tree):
    """Prüft, ob eine in ``agent_tree`` persistierte PID noch lebt."""
    entries = tree.get("pids")
    if not isinstance(entries, list):
        return True
    for entry in entries:
        if not isinstance(entry, (list, tuple)) or len(entry) != 2:
            return True
        pid = _owner_pid(entry[0])
        if pid <= 0:
            continue
        starttime = _starttime_value(entry[1]) if entry[1] is not None else None
        if os.name != "posix" or not os.path.isdir("/proc"):
            return True
        info = _proc_stat(pid)
        if info is None:
            if _proc_read_error(pid):
                return True
            continue
        if starttime is not None and info["starttime"] != starttime:
            continue
        if info["state"] != "Z":
            return True
    return False


def _agent_tree_has_live_pid(tree):
    """Wahr, wenn eine persistierte Baum-PID oder das Job-Token noch lebt.

    PID und Startzeit müssen übereinstimmen; eine wiederverwendete PID zählt
    nicht als alter Baummiglied. Zusätzlich werden Prozesse derselben UID mit
    dem geerbten Job-Token gesucht, damit verzögerte Nachfahren auch dann
    blockieren, wenn die persistierte PID-Liste sie noch nicht enthält. Bei
    vorhandenem Token verlangt die Abwesenheitsbestätigung zwei aufeinander-
    folgende saubere Scan-Durchläufe; Lesefehler, fehlendes ``/proc`` oder
    anhaltende Unentschiedenheit gelten fail-closed als lebendig/blockierend.
    """
    if not isinstance(tree, dict) or not isinstance(tree.get("pids"), list):
        return True
    token = str(tree.get("token") or "")
    if not token:
        return _agent_tree_pids_live(tree)
    if os.name != "posix" or not os.path.isdir("/proc"):
        return True
    captured_pids = set()
    for entry in tree.get("pids", []):
        if isinstance(entry, (list, tuple)) and len(entry) == 2:
            pid = _owner_pid(entry[0])
            if pid > 0:
                captured_pids.add(pid)
    known_zombies = set()
    clean_passes = 0
    # Unter Parallellast können fremde kurzlebige Prozesse wiederholt neue
    # Zombie-/Vanish-Übergänge erzeugen; bounded weiter scannen, nie fail-open.
    for _attempt in range(24):
        if _agent_tree_pids_live(tree):
            return True
        snapshot = _proc_table()
        if snapshot is None:
            return True
        if isinstance(snapshot, tuple) and len(snapshot) == 2:
            table, enumeration_churn = snapshot
        else:
            table, enumeration_churn = snapshot, False
        churn = bool(enumeration_churn)
        for pid, info in table.items():
            if info["state"] == "Z":
                zombie_key = (pid, info.get("starttime"))
                if zombie_key not in known_zombies:
                    known_zombies.add(zombie_key)
                    churn = True
                continue
            result = _proc_environ_token(pid, token)
            if result == "match" or result == "error":
                return True
            post = _post_token_liveness(pid, info)
            if post == "unknown":
                return True
            if post == "vanished" and _vanish_is_suspicious(info, table, captured_pids):
                churn = True
        if _agent_tree_pids_live(tree):
            return True
        if churn:
            clean_passes = 0
            continue
        clean_passes += 1
        if clean_passes >= 2:
            return False
    return True


def _proc_table():
    """Schnappschuss aller lesbaren Prozesse aus ``/proc``.

    Rückgabe ist ``None`` bei nicht nutzbarem ``/proc`` oder einem
    unlesbaren/unparsebaren Eintrag (fail closed) und sonst ``(table, churn)``.
    Die Process-ID ist der Schlüssel; der Wert enthält ``state``, ``ppid``,
    ``pgrp`` und ``starttime``. ``churn`` ist wahr, wenn eine in der
    ``listdir``-Momentaufnahme vorhandene numerische PID bis zum ``stat``-Lesen
    verschwunden ist: der Schnappschuss kann dann Nachfahren verpassen und darf
    nicht als sauberer Durchlauf zählen.
    """
    if not os.path.isdir("/proc"):
        return None
    try:
        names = os.listdir("/proc")
    except OSError:
        return None
    table = {}
    churn = False
    for name in names:
        if not name.isdigit():
            continue
        pid = int(name)
        info = _proc_stat(pid)
        if info is None:
            if _proc_read_error(pid):
                # Unlesbarer oder unparsebarer Eintrag: der Schnappschuss ist
                # unvollständig und darf nie als vollständige Baumkenntnis
                # gelten.
                return None
            # Zwischen listdir und stat verschwunden: Enumerations-Churn.
            churn = True
            continue
        table[pid] = info
    return table, churn


def _new_tree_tracker(proc, pgid=0, token=""):
    """Erfasst den Prozessbaum vor dem ersten Signal.

    Wegen ``bwrap --unshare-pid --die-with-parent --new-session`` kann der
    innere ``opencode``-Prozess in einer eigenen Sitzung und Prozessgruppe
    laufen. Ein Signal nur an die Gruppe des Führers erreicht ihn dann nicht.
    Deshalb werden Nachfahren über die PPID-Kette aus ``/proc`` gesammelt und
    zusätzlich Mitglieder erfasster Gruppen einzeln aufgenommen. Gruppen und
    PIDs außerhalb dieses Baums bleiben unberührt; die Startzeit schützt vor
    dem Signalisieren einer wiederverwendeten PID.

    ``reliable`` ist nur wahr, wenn ein echter Führer auf POSIX beobachtet
    wurde, ``/proc`` nutzbar und pidfd-Signalisieren verfügbar ist und der
    Führer beim Erfassen nicht bereits fehlte oder ein Zombie war. Fake-Handles
    ohne PID bleiben handle-basiert zuverlässig.
    """
    pid = _owner_pid(getattr(proc, "pid", 0) or 0)
    group = _owner_pid(pgid) or pid
    tracker = {
        "reliable": pid <= 0,
        "pids": {},
        "groups": set(),
        "root_pid": pid,
        "root_group": group,
        "token": str(token or ""),
        "known_zombies": set(),
    }
    if os.name != "posix" or pid <= 0:
        return tracker
    if not os.path.isdir("/proc") or not _pidfd_available():
        return tracker
    info = _proc_stat(pid)
    if info is None:
        return tracker
    tracker["pids"][pid] = info["starttime"]
    if info["state"] == "Z":
        return tracker
    tracker["reliable"] = True
    if group > 0:
        tracker["groups"].add(group)
    if info["pgrp"] > 0:
        tracker["groups"].add(info["pgrp"])
    # Erfassungsfenster: Der Führer kann während des Scans beendet werden
    # oder die /proc-Enumeration kann Prozesse verpassen. Solange Churn
    # besteht, wird bounded neu gescannt (16 Versuche für Lastspitzen);
    # bleibt er ungelöst, fail closed. Der Normalfall endet im ersten Versuch.
    settled = False
    for _attempt in range(16):
        _scan_tree(tracker)
        if not tracker.get("reliable"):
            break
        check = _proc_stat(pid)
        if check is None or check["state"] == "Z" or check["starttime"] != tracker["pids"].get(pid):
            tracker["reliable"] = False
            break
        if not tracker.get("scan_churn"):
            settled = True
            break
    if tracker.get("reliable") and not settled:
        tracker["reliable"] = False
    return tracker


def _pid_entry_matches(pid, starttime, table):
    """Wahr, wenn PID und Startzeit noch zum erfassten Baummiglied passen."""
    info = table.get(pid) if table is not None else None
    if info is None:
        return False
    return starttime is None or info["starttime"] == starttime


def _scan_tree(tracker):
    """Ergänzt den Tracker um inzwischen geforkte Nachfahren und Gruppenmitglieder.

    Läuft wiederholt während eines Stopps. Nur Nachfahren bereits erfasster
    PIDs und Mitglieder von Gruppen mit einem noch lebenden erfassten Mitglied
    kommen hinzu; fremde Prozesse werden nie aufgenommen. Ein
    Startzeit-Konflikt für eine erfasste PID bedeutet PID-Wiederverwendung und
    macht den Tracker dauerhaft unzuverlässig (fail closed).
    """
    if isinstance(tracker, dict):
        tracker["scan_churn"] = False
    if os.name != "posix":
        return
    pids = tracker.get("pids")
    if not isinstance(pids, dict):
        pids = {}
        tracker["pids"] = pids
    token = str(tracker.get("token") or "")
    if not pids and not token:
        return
    snapshot = _proc_table()
    if snapshot is None:
        tracker["reliable"] = False
        return
    if isinstance(snapshot, tuple) and len(snapshot) == 2:
        table, enumeration_churn = snapshot
    else:
        table, enumeration_churn = snapshot, False
    if enumeration_churn:
        tracker["scan_churn"] = True
    known_zombies = tracker.get("known_zombies")
    if not isinstance(known_zombies, set):
        known_zombies = set()
        tracker["known_zombies"] = known_zombies
    for pid, info in table.items():
        if info["state"] == "Z":
            zombie_key = (pid, info.get("starttime"))
            if zombie_key not in known_zombies:
                known_zombies.add(zombie_key)
                tracker["scan_churn"] = True
    for pid, starttime in list(pids.items()):
        info = table.get(pid)
        if info is not None and starttime is not None:
            if info["starttime"] != starttime:
                tracker["reliable"] = False
    children = {}
    for pid, info in table.items():
        children.setdefault(info["ppid"], []).append(pid)
    live = [
        pid for pid, starttime in list(pids.items()) if _pid_entry_matches(pid, starttime, table)
    ]
    stack = list(live)
    while stack:
        parent = stack.pop()
        for child in children.get(parent, ()):
            if child in pids:
                continue
            info = table.get(child)
            if info is None:
                continue
            pids[child] = info["starttime"]
            stack.append(child)
    root_group = tracker.get("root_group") or 0
    for pid in list(pids):
        info = table.get(pid)
        if info is None:
            continue
        starttime = pids.get(pid)
        if starttime is not None and info["starttime"] != starttime:
            tracker["reliable"] = False
            continue
        pgrp = info["pgrp"]
        if pgrp <= 0:
            continue
        owned_group = pgrp == root_group or (
            pgrp in pids and _pid_entry_matches(pgrp, pids.get(pgrp), table)
        )
        if owned_group:
            tracker["groups"].add(pgrp)
    if tracker.get("reliable"):
        try:
            own_group = os.getpgrp()
        except OSError:
            own_group = 0
        for group in list(tracker.get("groups", ())):
            if group <= 0 or group == own_group:
                continue
            has_live_member = False
            for pid in list(pids):
                info = table.get(pid)
                if info is None:
                    continue
                starttime = pids.get(pid)
                if starttime is not None and info["starttime"] != starttime:
                    continue
                if info["pgrp"] == group and info["state"] != "Z":
                    has_live_member = True
                    break
            if not has_live_member:
                continue
            for member, info in table.items():
                if info["pgrp"] != group:
                    continue
                if member in pids:
                    starttime = pids.get(member)
                    if starttime is not None and info["starttime"] != starttime:
                        tracker["reliable"] = False
                    continue
                pids[member] = info["starttime"]
    if token:
        for pid, info in table.items():
            if pid in pids:
                continue
            if info["state"] == "Z":
                continue
            result = _proc_environ_token(pid, token)
            if result == "error":
                tracker["reliable"] = False
                return
            post = _post_token_liveness(pid, info)
            if post == "unknown":
                tracker["reliable"] = False
                return
            if post == "vanished":
                if _vanish_is_suspicious(info, table, set(pids.keys())):
                    tracker["scan_churn"] = True
                continue
            if result == "match":
                pids[pid] = info["starttime"]


def _signal_tree(proc, tracker, sig):
    """Signalisiert erfasste PIDs atomar über pidfd, nie numerisch per PID.

    Für echte PIDs auf POSIX wird zuerst die Startzeit geprüft, dann ein
    pidfd geöffnet und direkt danach die aktuelle ``/proc``-Startzeit erneut
    geprüft; erst danach geht das Signal über den pidfd. Eine abweichende
    Startzeit (PID-Wiederverwendung) wird weder aktualisiert noch signalisiert,
    sondern macht den Tracker unzuverlässig (fail closed). Numerisches
    ``os.killpg`` oder prüf-dann-``os.kill`` kommt für echte PIDs nicht vor.
    """
    pid = _owner_pid(getattr(proc, "pid", 0) or 0)
    if pid <= 0:
        try:
            if sig == signal.SIGKILL:
                proc.kill()
            else:
                proc.terminate()
        except (AttributeError, OSError, ProcessLookupError):
            pass
        return
    # Echte PIDs werden nie über einen Handle-Fallback oder numerisch
    # signalisiert. Außerhalb von POSIX gibt es keinen sicheren pidfd-Weg;
    # der Stopp bleibt dann fail-closed ohne Signal.
    if os.name != "posix":
        return
    if not _pidfd_available() or not isinstance(tracker, dict):
        return
    if not tracker.get("reliable"):
        return
    own_pid = os.getpid()
    pids = tracker.get("pids")
    if not isinstance(pids, dict):
        return
    # Erst alle PIDs vollständig prüfen und pidfds öffnen; bei jedem
    # Lesefehler oder Identitätskonflikt wird der ganze Stopp fail-closed
    # abgebrochen, ohne irgendein Signal zu senden.
    handles = []
    try:
        for target, starttime in sorted(pids.items()):
            target = _owner_pid(target)
            if target <= 0 or target == own_pid:
                continue
            if starttime is None:
                tracker["reliable"] = False
                break
            info = _proc_stat(target)
            if info is None:
                if _proc_read_error(target):
                    tracker["reliable"] = False
                    break
                continue
            if info["starttime"] != starttime:
                tracker["reliable"] = False
                break
            if info["state"] == "Z":
                continue
            try:
                handle = os.pidfd_open(target)
            except ProcessLookupError:
                continue
            except OSError:
                tracker["reliable"] = False
                break
            check = _proc_stat(target)
            if check is None:
                try:
                    os.close(handle)
                except OSError:
                    pass
                if _proc_read_error(target):
                    tracker["reliable"] = False
                    break
                continue
            if check["starttime"] != starttime:
                try:
                    os.close(handle)
                except OSError:
                    pass
                tracker["reliable"] = False
                break
            if check["state"] == "Z":
                try:
                    os.close(handle)
                except OSError:
                    pass
                continue
            handles.append(handle)
        if not tracker.get("reliable"):
            return
        for handle in handles:
            try:
                signal.pidfd_send_signal(handle, sig)
            except OSError:
                pass
    finally:
        for handle in handles:
            try:
                os.close(handle)
            except OSError:
                pass


def _tracked_pids_gone(tracker):
    """Prüft, dass keine erfasste PID mit passender Startzeit noch lebt."""
    pids = tracker.get("pids")
    if not isinstance(pids, dict):
        return False
    for pid, starttime in list(pids.items()):
        pid = _owner_pid(pid)
        if pid <= 0:
            continue
        info = _proc_stat(pid)
        if info is None:
            if _proc_read_error(pid):
                return False
            continue
        if starttime is None:
            tracker["reliable"] = False
            return False
        if info["starttime"] != starttime:
            tracker["reliable"] = False
            return False
        if info["state"] != "Z":
            return False
    return True


def _tree_gone(proc, tracker):
    """Bestätigt Führerende und das Verschwinden des gesamten erfassten Baums.

    Die Bestätigung verlangt einen zuverlässigen Tracker, den Exit des Führers
    und dass keine erfasste PID mit passender Startzeit mehr lebt (Zombies
    zählen als beendet). Anschließend wird frisch gescannt (inklusive Token-
    und PPID-Erkennung), erneut geprüft und bei neu hinzugekommenen PIDs
    wiederholt, damit ein Fork im Bestätigungsfenster nicht übersehen wird.
    ``/proc``-Lesefehler und Identitätskonflikte gelten fail-closed als nicht
    bestätigt; numerische Gruppenprüfungen werden nicht verwendet.
    """
    if not isinstance(tracker, dict) or not tracker.get("reliable"):
        return False
    if not _process_exited(proc):
        return False
    root_pid = _owner_pid(getattr(proc, "pid", 0) or tracker.get("root_pid") or 0)
    if root_pid <= 0:
        return True
    if os.name != "posix" or not os.path.isdir("/proc"):
        return False
    if not isinstance(tracker.get("pids"), dict):
        return False
    clean_passes = 0
    # Unter Parallellast können fremde kurzlebige Prozesse wiederholt neue
    # Zombie-/Vanish-Übergänge erzeugen; bounded weiter scannen, nie fail-open.
    for _attempt in range(16):
        if not tracker.get("reliable"):
            return False
        if not _tracked_pids_gone(tracker):
            return False
        if not tracker.get("reliable"):
            return False
        before = set(tracker["pids"].keys())
        _scan_tree(tracker)
        if not tracker.get("reliable"):
            return False
        if not _tracked_pids_gone(tracker):
            return False
        if tracker.get("scan_churn"):
            clean_passes = 0
            continue
        if set(tracker["pids"].keys()) != before:
            clean_passes = 0
            continue
        clean_passes += 1
        if clean_passes >= 2:
            return True
    return False


def _stop(proc, pgid=0, tracker=None, scan=True):
    """Beendet Führer samt erfasstem Prozessbaum per SIGTERM/``terminate``.

    Ein direktes ``_stop`` erfasst den Baum vor dem Signal. ``--new-session``
    im Sandbox-Wrapper kann Nachfahren in eine eigene Sitzung/Prozessgruppe
    verschieben; sie werden über die PPID-Kette und erfasste Gruppen gefunden
    und atomar per pidfd einzeln signalisiert.
    """
    if tracker is None:
        tracker = _new_tree_tracker(proc, pgid)
    elif scan:
        _scan_tree(tracker)
    _signal_tree(proc, tracker, signal.SIGTERM)


def _kill(proc, pgid=0, tracker=None, scan=True):
    """Eskaliert auf SIGKILL für den gesamten erfassten Prozessbaum."""
    if tracker is None:
        tracker = _new_tree_tracker(proc, pgid)
    elif scan:
        _scan_tree(tracker)
    _signal_tree(proc, tracker, signal.SIGKILL)


def _process_exited(proc):
    """Bestätigt das Prozessende über ``poll()`` (reapt echte Kinder)."""
    poll = getattr(proc, "poll", None)
    if callable(poll):
        try:
            return poll() is not None
        except (OSError, ValueError):
            return False
    return getattr(proc, "returncode", None) is not None


def _wait_stopped(proc, pgid, timeout, tracker=None):
    """Wartet bis Führer und erfasster Baum fort sind; echte monotone Uhr.

    Solange der Baum noch lebt, werden neue Nachfahren nachgetragen. Die
    Bestätigung verlangt einen zuverlässigen Tracker sowie Führer- und
    PID-Ende; Zombies zählen dabei nicht als lebendig.
    """
    if tracker is None:
        tracker = _new_tree_tracker(proc, pgid)
    deadline = time.monotonic() + max(0.0, timeout)
    while True:
        if _tree_gone(proc, tracker):
            return True
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            return False
        time.sleep(min(STOP_POLL, remaining))


def _stop_confirmed(proc, pgid=0, grace=None, tracker=None, on_tracker=None, token=""):
    """Beendet ``proc`` samt Prozessbaum und bestätigt den Tod mit Eskalation.

    Zuerst SIGTERM an den gesamten erfassten Baum, danach begrenzte Gnadenzeit
    (``STOP_GRACE``). Bestätigt sich der Tod nicht, folgt SIGKILL auf dieselben
    erfassten PIDs und eine weitere begrenzte Bestätigungszeit. ``on_tracker``
    wird vor jedem Signal aufgerufen und muss die Persistenz bestätigen
    (``True``); bei ``False`` wird vor dem jeweiligen Signal fail-closed
    abgebrochen.
    """
    if proc is None:
        return True
    grace = STOP_GRACE if grace is None else grace
    if tracker is None:
        tracker = _new_tree_tracker(proc, pgid, token=token)
    _scan_tree(tracker)
    if on_tracker is not None and not on_tracker(tracker):
        return False
    _stop(proc, pgid, tracker=tracker, scan=False)
    if _wait_stopped(proc, pgid, grace, tracker=tracker):
        return True
    if tracker.get("reliable"):
        _scan_tree(tracker)
    if on_tracker is not None and not on_tracker(tracker):
        return False
    _kill(proc, pgid, tracker=tracker, scan=False)
    return _wait_stopped(proc, pgid, grace, tracker=tracker)


def _stop_requested(job):
    """Wahr, sobald Abbruch oder Timeout-Stopp atomar vorgemerkt wurde."""
    with JOBS_LOCK:
        return bool(job.get("cancelled") or job.get("cancel_pending") or job.get("stop_reason"))


def _finish(job, state, message, code="", params=None, allow_pending=False):
    """Setzt Endzustand samt maschinenlesbarem ``code`` und ``params``.

    Sobald ein Stopp vorgemerkt ist (Abbruch oder Timeout), darf der
    Monitor-Thread keinen Endzustand mehr setzen und keine späten Ereignisse
    persistieren. Nur die Stopp-Logik schließt nach bestätigtem Baumende mit
    ``allow_pending`` ab; so entstehen keine widersprüchlichen Zustände wie
    gleichzeitig ``done`` und ``job.timeout``.
    """
    with JOBS_LOCK:
        if job["state"] != "running":
            return False
        if not allow_pending:
            if job.get("cancel_pending") or job.get("stop_reason") or job.get("cancelled"):
                return False
        job["state"] = state
        job["message"] = message
        job["code"] = code
        job["params"] = dict(params or {})
        job["ended"] = time.time()
        job["cancel_pending"] = False
        job["stop_reason"] = ""
        job["stop_tracker"] = None
        job["stop_persist_failed"] = False
        job["stop_active"] = False
        _audit_job_end(job)
        _persist_job(job)
    return True


def _finish_stop(job, reason):
    """Schließt einen Auftrag nach bestätigtem Baumstopp gemäß Stoppgrund."""
    if reason == "timeout":
        _finish(
            job,
            "error",
            "Zeitüberschreitung: Der Agent hat nicht innerhalb von "
            + f"{job['timeout']:g}"
            + " Sekunden geantwortet.",
            code="job.timeout",
            params={"seconds": f"{job['timeout']:g}"},
            allow_pending=True,
        )
    else:
        _finish(
            job,
            "cancelled",
            "Abgebrochen.",
            code="job.cancelled",
            allow_pending=True,
        )


def _stop_failed_fields_locked(job, reason):
    """Setzt den sichtbaren, blockierenden ``job.stop_failed``-Zustand."""
    job["stop_active"] = False
    job["code"] = "job.stop_failed"
    job["message"] = "Der Prozessbaum konnte nicht bestätigt beendet werden (" + str(reason) + ")."
    job["params"] = {"reason": str(reason)}


def _mark_stop_failed(job, reason, persist=True):
    """Macht einen unbestätigten Stopp sichtbar, ohne den Auftrag zu beenden.

    Solange ein Prozess des Baums leben könnte, bleibt der Zustand ``running``
    und blockiert einen Ersatzstart. ``code``/``params`` benennen den Grund,
    damit Oberfläche und Persistenz denselben blockierenden Zustand zeigen.
    Der Stopp gilt ab dem Sichtbarwerden als inaktiv, damit ein sofortiger
    ``cancel_job`` den fehlgeschlagenen Stopp zuverlässig übernehmen kann.
    """
    with JOBS_LOCK:
        if job.get("state") != "running":
            return False
        _stop_failed_fields_locked(job, reason)
        if persist:
            return _persist_job(job)
        return False


def _persist_stop_locked(job):
    """Erfasst/aktualisiert den Baum und persistiert den Stopp unter ``JOBS_LOCK``.

    Wird vor jedem Signal aufgerufen, damit eine zweite Prozessinstanz den
    laufenden Stopp samt Baumkenntnis in der Auftragsdatei sieht. Der Aufrufer
    hält ``JOBS_LOCK``; Prozessobjekte oder Fds werden nie persistiert.
    Rückgabe ist ``(tracker, persisted)``.
    """
    tracker = job.get("stop_tracker")
    if not isinstance(tracker, dict):
        tracker = _new_tree_tracker(
            job.get("proc"),
            job.get("agent_pgid") or 0,
            token=job.get("job_token") or "",
        )
        job["stop_tracker"] = tracker
    else:
        _scan_tree(tracker)
    persisted = bool(_persist_job(job))
    return tracker, persisted


def _acquire_stop(job, reason, cancelled=False):
    """Vermerkt atomar einen Stoppgrund und übernimmt die Stopp-Ausführung.

    ``stop_reason`` und die serialisierte Baumkenntnis werden unter
    ``JOBS_LOCK`` gesetzt und persistiert, bevor irgendein Signal geht. Dadurch
    sieht der Monitor den Stopp garantiert vor möglicher später Ausgabe und
    kann weder ``done`` noch ``job.exit`` finalisieren. Ein inaktiver,
    fehlgeschlagener Stopp (auch Timeout) kann von einem Abbruch übernommen
    werden; läuft bereits ein Stopp, übernimmt kein zweiter Thread. Scheitert
    die Persistenz, wird vor jedem Signal abgebrochen und der blockierende
    Fehlerzustand nur lokal gesetzt; der Monitor versucht keinen Auto-Retry.
    """
    with JOBS_LOCK:
        if job.get("state") != "running":
            return None
        if cancelled:
            job["cancelled"] = True
            job["cancel_pending"] = True
        current = job.get("stop_reason") or ""
        if current:
            if job.get("stop_active"):
                return None
            if reason == "cancel":
                job["stop_reason"] = "cancel"
                current = "cancel"
            elif reason != current:
                return None
            effective = current
        else:
            job["stop_reason"] = reason
            effective = reason
        if reason == "cancel":
            job["stop_persist_failed"] = False
        job["stop_active"] = True
        job["stop_token"] = int(job.get("stop_token") or 0) + 1
        _tracker, persisted = _persist_stop_locked(job)
        if not persisted:
            job["stop_persist_failed"] = True
            _stop_failed_fields_locked(job, effective)
            return None
        return effective


def _run_owned_stop(job, reason):
    """Führt einen übernommenen Stopp aus und schließt oder markiert ihn."""
    with JOBS_LOCK:
        token = job.get("stop_token")
        proc = job.get("proc")
        pgid = job.get("agent_pgid") or 0
        tracker = job.get("stop_tracker")
        aborted = False
        if not isinstance(tracker, dict):
            tracker, persisted = _persist_stop_locked(job)
            aborted = not persisted
        elif tracker.get("reliable"):
            _scan_tree(tracker)
            aborted = not bool(_persist_job(job))
        if aborted:
            job["stop_persist_failed"] = True
            _stop_failed_fields_locked(job, reason)
            return False

    def sync_tracker(current):
        with JOBS_LOCK:
            if job.get("state") != "running" or job.get("stop_tracker") is not current:
                return False
            if _persist_job(job):
                return True
            job["stop_persist_failed"] = True
            _stop_failed_fields_locked(job, reason)
            return False

    try:
        if _stop_confirmed(proc, pgid, tracker=tracker, on_tracker=sync_tracker):
            _finish_stop(job, reason)
            return True
        with JOBS_LOCK:
            persist_failed = bool(job.get("stop_persist_failed"))
        _mark_stop_failed(job, reason, persist=not persist_failed)
        with JOBS_LOCK:
            reliable = bool((job.get("stop_tracker") or {}).get("reliable")) and not bool(
                job.get("stop_persist_failed")
            )
        if reliable:
            threading.Thread(target=_watch_failed_stop, args=(job, reason), daemon=True).start()
        return False
    finally:
        with JOBS_LOCK:
            if job.get("stop_token") == token:
                job["stop_active"] = False


def _watch_failed_stop(job, reason):
    """Beobachtet einen unbestätigten Stopp bis zum späteren bestätigten Ende.

    Nur ein zuverlässiger Tracker darf automatisch abschließen; unzuverlässige
    Baumkenntnis bleibt dauerhaft blockierend. Eine kurze Einschwingzeit lässt
    einen unmittelbar folgenden expliziten ``cancel_job`` den Stopp übernehmen,
    bevor ein Timeout automatisch finalisiert.
    """
    time.sleep(STOP_WATCH_SETTLE)
    while True:
        with JOBS_LOCK:
            if job.get("state") != "running":
                return
            current = job.get("stop_reason") or ""
            if not current or job.get("stop_active") or job.get("stop_persist_failed"):
                return
            tracker = job.get("stop_tracker")
            if not isinstance(tracker, dict) or not tracker.get("reliable"):
                return
            proc = job.get("proc")
        if _process_exited(proc) and _tree_gone(proc, tracker):
            owned = _acquire_stop(job, current)
            if owned is None:
                with JOBS_LOCK:
                    if job.get("state") != "running":
                        return
                time.sleep(STOP_WATCH_INTERVAL)
                continue
            try:
                if _process_exited(proc) and _tree_gone(proc, tracker):
                    _finish_stop(job, owned)
                    return
            finally:
                with JOBS_LOCK:
                    job["stop_active"] = False
        time.sleep(STOP_WATCH_INTERVAL)


def _capture_session(job, oc_sid):
    with JOBS_LOCK:
        if job.get("state") != "running":
            return
        if job.get("cancelled") or job.get("cancel_pending") or job.get("stop_reason"):
            return
        if job["session"] or not oc_sid:
            return
        job["session"] = oc_sid
        _persist_job(job)
        try:
            # Unter JOBS_LOCK serialisiert: ein Stopp kann nicht zurückkehren,
            # bevor dieser Sitzungsschreibvorgang abgeschlossen ist. Die
            # Sperrreihenfolge bleibt JOBS_LOCK -> STORE_LOCK.
            set_opencode_session(job["runtime"], job["chat"], oc_sid)
        except (OSError, ValueError):
            # Ein nicht speicherbarer Verlauf darf den laufenden Auftrag nicht
            # anhalten; die Kennung bleibt für die Dauer des Auftrags sichtbar.
            pass


def _persist(job, text):
    """Speichert Assistententext nur für einen laufenden, nicht gestoppten Auftrag.

    Die Prüfung und das Anhängen liegen unter ``JOBS_LOCK``; damit kann ein
    spät eintreffender Text nach einem Timeout oder Abbruch nicht mehr in den
    Sitzungsverlauf gelangen.
    """
    with JOBS_LOCK:
        if job.get("state") != "running":
            return
        if job.get("cancelled") or job.get("cancel_pending") or job.get("stop_reason"):
            return
        try:
            append_message(job["runtime"], job["chat"], "assistant", text)
        except (OSError, ValueError):
            pass


def _wait(proc):
    wait = getattr(proc, "wait", None)
    if callable(wait):
        try:
            return wait()
        except (OSError, ValueError, subprocess.SubprocessError):
            pass
    return getattr(proc, "returncode", 0)


def _lines(proc):
    """Zeilenstrom des Prozesses; ``communicate`` bleibt als Rückfalllinie."""
    stream = getattr(proc, "stdout", None)
    if stream is not None:
        return stream
    communicate = getattr(proc, "communicate", None)
    if not callable(communicate):
        raise OSError("keine Standardausgabe")
    output = communicate()
    if isinstance(output, tuple):
        output = output[0]
    if isinstance(output, bytes):
        output = output.decode("utf-8", "replace")
    return str(output or "").splitlines()


def _event_dict(line):
    """Rohes opencode-Ereignis einer Zeile oder ``{}`` für ungültige Zeilen."""
    try:
        event = json.loads(line.strip())
    except (json.JSONDecodeError, AttributeError):
        return {}
    return event if isinstance(event, dict) else {}


def _audit(job, event, tool="", args=None, result_size=None, decision="allow", reason=""):
    """Schreibt ein Audit-Ereignis, ohne den Auftrag je anzuhalten.

    Das Audit-Modul wird verzögert importiert: Fehlt es, bleibt der Chat
    lauffähig. Ein Schreibfehler (auch ein unerwarteter) darf den Auftrag
    nicht in den Fehlerzustand bringen.
    """
    try:
        from vibe import vibe_audit
    except ImportError:
        return
    session = str(job.get("session") or job.get("id") or "")
    try:
        vibe_audit.record(
            event=event,
            tool=tool,
            args=args,
            result_size=result_size,
            decision=decision,
            reason=reason,
            session=session,
            runtime=job.get("runtime"),
        )
    except Exception:  # noqa: BLE001 - Audit ist Beiwerk, nie Abbruchgrund
        pass


def _job_context(job, extra=None):
    """Kurzer, redaktionssicherer Kontext eines Chat-Auftrags für das Audit."""
    args = {
        "job_id": str(job.get("id") or ""),
        "chat_session": str(job.get("chat") or ""),
    }
    if isinstance(extra, dict):
        args.update(extra)
    return args


def _seconds_value(value):
    """Nichtnegative, endliche Sekundenzahl; Ungültiges zählt als 0."""
    if isinstance(value, bool):
        return 0.0
    try:
        number = float(value)
    except (TypeError, ValueError):
        return 0.0
    if not math.isfinite(number) or number < 0:
        return 0.0
    return number


def _job_duration(job):
    """Verstrichene Dauer eines Auftrags in Sekunden, nie negativ."""
    started = _timestamp_value(job.get("started"))
    ended = _timestamp_value(job.get("ended")) or time.time()
    return _seconds_value(ended - started) if started else 0.0


def _short_reason(text, fallback=""):
    """Kompakter, einzeiliger Grund für Audit-Einträge.

    Hier wird bewusst nicht auf eine kürzere Länge geschnitten: ``vibe_audit``
    scrubbt URL-Zugangsdaten vor dem Kürzen auf ``MAX_TEXT``; eine Vorkürzung
    könnte Zugangsdaten an der Schnittgrenze unkenntlich machen, sodass die
    anschließende Redaktion sie nicht mehr erkennt.
    """
    compact = " ".join(str(text or "").split())
    if not compact:
        compact = " ".join(str(fallback or "").split())
    return compact


def _audit_job_start(job):
    """Protokolliert den Start eines Chat-Auftrags ohne Prompt oder argv."""
    _audit(
        job,
        "job_start",
        tool="chat",
        args=_job_context(
            job,
            {
                "timeout": _seconds_value(job.get("timeout")),
                "timeout_source": _timeout_source_value(job.get("timeout_source")),
            },
        ),
    )


def _audit_job_end(job):
    """Protokolliert den einmaligen Endübergang eines Chat-Auftrags."""
    state = str(job.get("state") or "")
    code = str(job.get("code") or "")
    reason = _short_reason(job.get("message"), "" if state == "done" else code or state)
    _audit(
        job,
        "job_end",
        tool="chat",
        args=_job_context(
            job,
            {
                "state": state,
                "code": code,
                "duration_s": _job_duration(job),
            },
        ),
        reason=reason,
    )


def _tool_progress_name(part):
    """Nur der normalisierte Werkzeugname für die öffentliche Fortschrittssicht.

    Akzeptiert ausschließlich echte Strings aus ``part.tool``/``part.name``;
    strukturierte Werte (Objekte, Listen, Zahlen, Booleans) werden nie in
    einen Namen umgewandelt.
    """
    for key in ("tool", "name"):
        value = part.get(key)
        if not isinstance(value, str):
            continue
        name = " ".join(value.split())[:80]
        if name:
            return name
    return "?"


def _record_progress(job, line):
    """Setzt und persistiert den letzten Werkzeugnamen eines laufenden Auftrags.

    Argumente, Beschreibung, Pfad und Ergebnis werden bewusst nie übernommen.
    Ein Schreibfehler darf den Auftrag nicht anhalten.
    """
    event = _event_dict(line)
    part = event.get("part") if isinstance(event.get("part"), dict) else {}
    progress = {"tool": _tool_progress_name(part), "at": time.time()}
    try:
        with JOBS_LOCK:
            if (
                job.get("state") != "running"
                or job.get("cancelled")
                or job.get("cancel_pending")
                or job.get("stop_reason")
            ):
                return
            job["progress"] = progress
            _persist_job(job)
    except (OSError, ValueError, TypeError):
        pass


def _audit_tool(job, line, text):
    """Protokolliert einen Werkzeugaufruf samt (redigiertem) Rohteil."""
    event = _event_dict(line)
    part = event.get("part") if isinstance(event.get("part"), dict) else {}
    tool = part.get("tool") or part.get("name") or text.partition(" — ")[0] or "?"
    _audit(
        job,
        "tool",
        tool=str(tool),
        args=part if part else {"detail": text},
        result_size=len(text),
    )


def _monitor(job):
    proc = job["proc"]
    stream_error = None
    try:
        for line in _lines(proc):
            if _stop_requested(job):
                break
            for kind, text in event_parts(line):
                if _stop_requested(job):
                    break
                if kind == "session":
                    _capture_session(job, text)
                elif kind == "tool":
                    _record_progress(job, line)
                    _audit_tool(job, line, text)
                elif kind == "error":
                    _persist(job, text)
                    _audit(
                        job,
                        "error",
                        tool="chat",
                        args=_job_context(job),
                        decision="deny",
                        reason=text,
                    )
                elif kind == "text":
                    _persist(job, text)
        code = _wait(proc)
    except (OSError, ValueError, AttributeError, subprocess.SubprocessError) as error:
        # Ein Streamfehler beendet den Auftrag nicht sofort: erst wenn der
        # Prozessbaum nachweislich fort ist, wird er als job.failed gemeldet.
        stream_error = error
        code = _wait(proc)
    if code is None and stream_error is None:
        # Kein bestätigtes Prozessende (z. B. nicht bestätigbare Beendigung):
        # der Auftrag bleibt laufend, statt fälschlich ``done`` zu melden.
        return
    with JOBS_LOCK:
        if job.get("state") != "running":
            return
        reason = job.get("stop_reason") or ("cancel" if job.get("cancelled") else "")
        pending = bool(reason or job.get("cancel_pending"))
        active = bool(job.get("stop_active"))
        persist_failed = bool(job.get("stop_persist_failed"))
    if pending:
        # Ein Stopp ist vorgemerkt: niemals done/job.exit melden. Läuft die
        # Stopp-Ausführung noch, schließt sie ab; andernfalls darf ein später
        # bestätigbares Ende nach einem zuvor unbestätigten Stopp jetzt gemäß
        # dem vorgemerkten Grund abgeschlossen werden. Nach gescheiterter
        # Stopp-Persistenz gibt es keinen automatischen Signal-Retry.
        if active or persist_failed:
            return
        tracker = job.get("stop_tracker")
        if not isinstance(tracker, dict) or not tracker.get("reliable"):
            return
        owned = _acquire_stop(job, reason or "cancel")
        if owned:
            _run_owned_stop(job, owned)
        return
    tracker = job.get("stop_tracker")
    if not isinstance(tracker, dict):
        tracker = _new_tree_tracker(
            proc,
            job.get("agent_pgid") or 0,
            token=job.get("job_token") or "",
        )
        with JOBS_LOCK:
            if (
                job.get("state") == "running"
                and job.get("stop_tracker") is None
                and not job.get("stop_reason")
            ):
                job["stop_tracker"] = tracker
                _persist_job(job)
    # Natürliches Ende des Führers: erst abschließen, wenn der erfasste
    # Prozessbaum nachweislich fort ist. Ein überlebender Nachfahre (z. B. in
    # eigener Sitzung durch ``--new-session``) hält den Auftrag blockierend
    # ``running``; ein unzuverlässiger Tracker wird nie automatisch terminal.
    while True:
        with JOBS_LOCK:
            if job.get("state") != "running":
                return
            reason = job.get("stop_reason") or ("cancel" if job.get("cancelled") else "")
            pending = bool(reason or job.get("cancel_pending"))
            active = bool(job.get("stop_active"))
            persist_failed = bool(job.get("stop_persist_failed"))
        if pending:
            if active or persist_failed:
                return
            owned = _acquire_stop(job, reason or "cancel")
            if owned:
                _run_owned_stop(job, owned)
            return
        if _process_exited(proc) and _tree_gone(proc, tracker):
            break
        time.sleep(STOP_POLL)
    if stream_error is not None:
        _finish(
            job,
            "error",
            "Der Agentenprozess ist fehlgeschlagen: " + str(stream_error),
            code="job.failed",
            params={"detail": str(stream_error)},
        )
        return
    if code:
        _finish(
            job,
            "error",
            "Der Agent endete mit Fehler (Exit " + str(code) + ").",
            code="job.exit",
            params={"code": str(code)},
        )
    else:
        _finish(job, "done", "")


def _watchdog(job):
    deadline = job["started"] + job["timeout"]
    while True:
        with JOBS_LOCK:
            if job["state"] != "running" or job.get("stop_reason"):
                return
        remaining = deadline - time.time()
        if remaining <= 0:
            break
        time.sleep(min(0.2, remaining))
    reason = _acquire_stop(job, "timeout")
    if reason is None:
        return
    _run_owned_stop(job, reason)


# Spawn-Anfragen laufen über einen dauerhaften Hilfs-Thread: bubblewrap setzt
# bei ``--die-with-parent`` PR_SET_PDEATHSIG, das beim Ende des erzeugenden
# Threads feuert. Ein HTTP-Handler-Thread endet nach der Antwort; der Prozess
# soll aber bis zum Ende des Dashboards weiterlaufen (GH-566).
_SPAWN_QUEUE = queue.Queue()
_SPAWN_WORKER = None
_SPAWN_WORKER_LOCK = threading.Lock()


def _reset_spawn_state_after_fork():
    """Ersetzt Queue, Lock und Worker nach ``os.fork`` im Kind.

    Das Kind erbt weder den Worker-Thread noch einen nutzbaren Queue-/Lock-
    Zustand: Ein im Elternprozess gehaltener Lock würde sonst verklemmen, und
    bereits eingereihte Anfragen dürften nicht im Kind ausgeführt werden. Die
    frischen Objekte werden ohne den geerbten Lock erzeugt.
    """
    global _SPAWN_QUEUE, _SPAWN_WORKER, _SPAWN_WORKER_LOCK
    _SPAWN_QUEUE = queue.Queue()
    _SPAWN_WORKER = None
    _SPAWN_WORKER_LOCK = threading.Lock()


if hasattr(os, "register_at_fork"):
    os.register_at_fork(after_in_child=_reset_spawn_state_after_fork)


class _SpawnRequest:
    """Eine Popen-Anfrage samt Ergebnis oder Fehler für den Aufrufer."""

    __slots__ = ("spawn", "argv", "kwargs", "proc", "error", "done")

    def __init__(self, spawn, argv, kwargs):
        self.spawn = spawn
        self.argv = argv
        self.kwargs = kwargs
        self.proc = None
        self.error = None
        self.done = threading.Event()


def _spawn_worker_loop():
    while True:
        request = _SPAWN_QUEUE.get()
        try:
            request.proc = request.spawn(request.argv, **request.kwargs)
        except BaseException as error:  # noqa: BLE001 - unverändert an Aufrufer
            request.error = error
        finally:
            request.done.set()


def _spawn_worker():
    """Liefert den dauerhaften Spawn-Thread und startet ihn bei Bedarf."""
    global _SPAWN_WORKER
    with _SPAWN_WORKER_LOCK:
        if _SPAWN_WORKER is None or not _SPAWN_WORKER.is_alive():
            worker = threading.Thread(
                target=_spawn_worker_loop,
                name="vibe-chat-spawn",
                daemon=True,
            )
            worker.start()
            _SPAWN_WORKER = worker
        return _SPAWN_WORKER


def _spawn(argv, runtime, popen, env=None):
    """Startet den Agentenprozess mit unveränderter Umgebung plus Zusatzwerten.

    Der Spawn läuft im dauerhaften Spawn-Thread, damit ``--die-with-parent``
    (PR_SET_PDEATHSIG) erst beim Ende des Dashboard-Prozesses und nicht beim
    Ende des kurzlebigen Aufrufer-Threads feuert.
    """
    spawn = popen or subprocess.Popen
    child_env = dict(os.environ)
    if isinstance(env, dict):
        for key, value in env.items():
            child_env[str(key)] = str(value)
    request = _SpawnRequest(
        spawn,
        argv,
        {
            "cwd": runtime,
            "stdout": subprocess.PIPE,
            "stderr": subprocess.STDOUT,
            "text": True,
            "errors": "replace",
            "start_new_session": True,
            "env": child_env,
        },
    )
    _spawn_worker()
    _SPAWN_QUEUE.put(request)
    request.done.wait()
    if request.error is not None:
        raise request.error
    return request.proc


_CAPABILITY_HINT = (
    "Fähigkeiten im Vibe-Support-Chat:\n"
    '- Interaktive Rückfrage: `vibe ask "Frage" --option "A" --option "B" '
    "--runtime {runtime}`; die Frage erscheint im Chat als Karte mit "
    "Options-Buttons. Auf eine Antwort warten: `vibe ask --wait <id> "
    "--runtime {runtime}`; ohne Antwort im Zeitlimit endet der Befehl mit "
    "Exit-Code 3, die Frage bleibt offen. Im autonomen Modus sind Rückfragen "
    "nicht möglich; dann entscheidest du selbst.\n"
    "- UI-Navigation: interne Ziele als Markdown-Link `[Label](#/route)` "
    "schreiben, der Chat zeigt sie als Navigations-Buttons. Routen: `#/` "
    "(Start), `#/project/<name>` (Projekt; Tabs overview, work, output, "
    "assistant, settings), `#/agents` (Agenten), `#/agents/<name>` "
    "(Agent-Detail), `#/teams` (Teams), `#/models` (Modelle), `#/activity` "
    "(Aktivität), `#/evaluations` (Auswertungen), `#/settings` (Einstellungen)."
)


def _capability_hint(runtime):
    """Kurzer Hinweis auf Rückfragen und UI-Navigation vor dem Nutzertext."""
    return _CAPABILITY_HINT.format(runtime=os.fspath(runtime))


def _command(agent, model, oc_session, prompt):
    argv = [
        "opencode",
        "run",
        "--standalone",
        "--auto",
        "--thinking",
        "--format",
        "json",
        "--agent",
        agent,
    ]
    if model:
        argv.extend(["--model", model])
    if oc_session:
        argv.extend(["--session", oc_session])
    argv.append(prompt)
    return argv


def _assistant_argv(argv, runtime, job_token=""):
    """Wrappt den opencode-Aufruf in die Assistant-Sandbox, falls verfügbar.

    Ein fehlendes Assistant-Modul darf den Chat nicht brechen: dann bleibt der
    Aufruf unverändert. Ist die Sandbox ausdrücklich aktiviert und kann ihre
    Grenze nicht bauen, propagiert ``wrap`` ein ``ValueError``; der Aufrufer
    meldet das als Startfehler (fail closed). Ein Job-Token wird in die
    Sandbox-Umgebung weitergereicht, damit Nachfahren trotz ``--clearenv``
    identifizierbar bleiben.
    """
    try:
        from vibe import vibe_assistant
    except ImportError:
        return argv
    return vibe_assistant.wrap(argv, cwd=runtime, job_token=job_token)


def _env_timeout():
    """Gültiges ``VIBE_CHAT_TIMEOUT`` oder ``None``.

    Gültig ist nur eine positive, endliche Zahl (Float, Whitespace erlaubt);
    ungültige Werte dürfen das Schutzlimit nie abschalten.
    """
    raw = os.environ.get("VIBE_CHAT_TIMEOUT")
    if raw is None:
        return None
    try:
        value = float(str(raw).strip())
    except (TypeError, ValueError):
        return None
    if not math.isfinite(value) or value <= 0:
        return None
    return value


def _resolve_timeout(timeout):
    """Zeitlimit und Herkunft: Argument schlägt gültige Umgebung schlägt Default."""
    if timeout is not None:
        return max(0.05, float(timeout)), "argument"
    env_value = _env_timeout()
    if env_value is not None:
        return env_value, "env"
    return max(0.05, float(JOB_TIMEOUT)), "default"


def start_job(runtime, sid, prompt, popen=None, timeout=None):
    """Startet einen Agentenauftrag für eine Chat-Sitzung.

    Ohne Vibe-Agenten oder bei einem bereits laufenden Auftrag derselben
    Sitzung bricht der Aufruf mit ``ValueError`` ab. Ein Startfehler des
    Prozesses wird dagegen als Auftrag im Zustand ``error`` mit Code
    ``job.failed`` zurückgegeben, damit die UI ihn lokalisieren kann. Die
    Nutzernachricht schreibt der Aufrufer vorher; ``prompt`` wird nur an den
    Prozess gegeben, zusammen mit einem Fähigkeitshinweis für Rückfragen und
    UI-Navigation vor dem unveränderten Nutzertext.
    """
    if not available():
        raise ValueError("Kein Vibe-Agent konfiguriert.")
    record = load_session(runtime, sid)
    if record is None:
        raise ValueError("Chat-Session nicht gefunden: " + str(sid))
    with vibe_storage.locked(_job_start_lock_path(runtime, sid)):
        if _running_job(runtime, sid):
            raise ValueError("Für diese Chat-Session läuft bereits ein Auftrag.")
        generation = _next_generation(runtime, sid)
        agent_status = agent_view()
        model = str(agent_status.get("model") or "")
        argv = _command(
            vibe_agents.vibe_agent_name(),
            model,
            record.get("opencode_session") or "",
            _capability_hint(runtime) + "\n\n" + str(prompt),
        )
        limit, limit_source = _resolve_timeout(timeout)
        job = {
            "id": "cj_" + uuid.uuid4().hex[:12],
            "chat": sid,
            "runtime": os.fspath(runtime),
            "state": "running",
            "session": "",
            "message": "",
            "code": "",
            "params": {},
            "cancelled": False,
            "cancel_pending": False,
            "stop_reason": "",
            "stop_active": False,
            "stop_persist_failed": False,
            "stop_token": 0,
            "stop_tracker": None,
            "job_token": uuid.uuid4().hex,
            "timeout": limit,
            "timeout_source": limit_source,
            "started": time.time(),
            "ended": 0,
            "generation": generation,
            "progress": None,
            "owner_pid": os.getpid(),
            "owner_instance": OWNER_INSTANCE,
            "agent_pid": 0,
            "agent_pgid": 0,
            "proc": None,
        }
        _audit_job_start(job)
        try:
            original_argv = argv
            try:
                argv = _assistant_argv(argv, os.fspath(runtime), job["job_token"])
            except ValueError as error:
                _audit(
                    job,
                    "sandbox",
                    tool="chat",
                    args=_job_context(job),
                    decision="deny",
                    reason=_short_reason(error, "sandbox_start_failed"),
                )
                raise
            if argv != original_argv:
                _audit(
                    job,
                    "sandbox",
                    tool="chat",
                    args=_job_context(job),
                    decision="allow",
                )
            job["proc"] = _spawn(
                argv,
                os.fspath(runtime),
                popen,
                env={"VIBE_CHAT_JOB_TOKEN": job["job_token"]},
            )
            agent_pid = _owner_pid(getattr(job["proc"], "pid", 0) or 0)
            job["agent_pid"] = agent_pid
            if os.name == "posix" and agent_pid > 0:
                try:
                    job["agent_pgid"] = _owner_pid(os.getpgid(agent_pid)) or agent_pid
                except (OSError, ProcessLookupError):
                    job["agent_pgid"] = agent_pid
            else:
                job["agent_pgid"] = agent_pid
            job["stop_tracker"] = _new_tree_tracker(
                job["proc"],
                job.get("agent_pgid") or 0,
                token=job["job_token"],
            )
        except (OSError, ValueError) as error:
            job["state"] = "error"
            job["message"] = "Der Agent konnte nicht gestartet werden: " + str(error)
            job["code"] = "job.failed"
            job["params"] = {"detail": str(error)}
            job["ended"] = time.time()
            with JOBS_LOCK:
                existing = JOBS.get(sid)
                if existing is not None and existing["state"] == "running":
                    raise ValueError("Für diese Chat-Session läuft bereits ein Auftrag.") from error
                _audit_job_end(job)
                JOBS[sid] = job
                _persist_job(job)
            return _public(job, can_cancel=False)
        persisted = True
        with JOBS_LOCK:
            existing = JOBS.get(sid)
            if existing is not None and existing["state"] == "running":
                _stop(job["proc"], job.get("agent_pgid") or 0)
                raise ValueError("Für diese Chat-Session läuft bereits ein Auftrag.")
            JOBS[sid] = job
            persisted = _persist_job(job)
        if not persisted:
            # Fail closed: kein Prozess und keine Hintergrundthreads ohne
            # persistierten Laufzustand weiterlaufen lassen. Erst ein
            # bestätigtes Ende macht den Fehler wiederholbar; sonst bleibt
            # der Auftrag blockierend laufend.
            if _stop_confirmed(
                job["proc"],
                job.get("agent_pgid") or 0,
                tracker=job.get("stop_tracker"),
                token=job.get("job_token") or "",
            ):
                with JOBS_LOCK:
                    job["state"] = "error"
                    job["message"] = "Der Auftrag konnte nicht gespeichert werden."
                    job["code"] = "job.failed"
                    job["params"] = {"detail": "persist failed"}
                    job["ended"] = time.time()
                    _audit_job_end(job)
                    _persist_job(job)
            return _public(job, can_cancel=(job.get("state") == "running"))
    public = _public(job, can_cancel=(job.get("state") == "running"))
    threading.Thread(target=_monitor, args=(job,), daemon=True).start()
    threading.Thread(target=_watchdog, args=(job,), daemon=True).start()
    return public


def job_view(runtime, sid):
    """Öffentlicher Zustand des letzten Auftrags einer Sitzung oder ``None``.

    Maßgeblich ist die neuere Generation aus lokalem Speicher und persistierter
    Datei unter ``<runtime>/chat/jobs/<sid>.json``. So bleibt ein Endzustand
    nach einem Prozessneustart sichtbar und ein veralteter lokaler Eintrag
    verdeckt keinen neueren persistierten Auftrag.
    """
    return _effective_job(runtime, sid)


def cancel_job(sid):
    """Bricht den laufenden Auftrag nach bestätigtem Prozessbaumende ab.

    Der Stoppgrund wird atomar unter ``JOBS_LOCK`` vorgemerkt, bevor Signale
    an den erfassten Baum gehen. Bleibt das Ende von Führer, Nachfahren und
    Gruppen unbestätigt, bleibt der Auftrag blockierend ``running`` mit dem
    sichtbaren Code ``job.stop_failed`` und kann erneut abgebrochen werden; es
    wird kein ``job.cancelled`` gesetzt. Ein späteres bestätigtes Ende schließt
    den Auftrag gemäß dem vorgemerkten Grund ab.
    """
    with JOBS_LOCK:
        job = JOBS.get(str(sid))
        if job is None:
            return None
        if job["state"] != "running":
            return _public(job, can_cancel=False)
    reason = _acquire_stop(job, "cancel", cancelled=True)
    if reason is not None:
        _run_owned_stop(job, reason)
    with JOBS_LOCK:
        return _public(job, can_cancel=(job.get("state") == "running"))
