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
import select
import signal
import subprocess
import sys
import threading
import time
import uuid

from vibe import vibe_agents, vibe_storage

SESSION_LIMIT = 5
MAX_TEXT = 8000
JOB_TIMEOUT = 300
JOB_SCHEMA_VERSION = 2
STOP_GRACE = 1.0
STOP_POLL = 0.02
STREAM_QUEUE_MAX = 100
STREAM_READ_CHUNK = 65536
STREAM_READ_CHUNKS = 4
STREAM_READ_BYTES = 262144
STREAM_BATCH_ITEMS = 100
STREAM_MAX_LINE_BYTES = 4 * 1024 * 1024
# Linux prctl-Option: Prozess adoptiert verwaiste Nachfahren (ohne bwrap als
# PID-Namespace-Ersatz, best effort).
PR_SET_CHILD_SUBREAPER = 36
SESSION_ID_RE = re.compile(r"^c[0-9a-f]{12}$")
MAX_TITLE = 60

# Ein Auftrag je Chat-Sitzung. Beendete Aufträge bleiben für die Anzeige
# erhalten, bis ein neuer Auftrag sie ersetzt.
#
# Bindende Sperrreihenfolge: Start-Sperre je Sitzung (start_job) vor
# JOBS_LOCK vor STORE_LOCK vor den Sitzungs-/Dateisperren
# (vibe_storage.locked ...). Der Spawn-Lock (_SPAWN_WORKER_LOCK) wird nur
# unter der Start-Sperre genommen und nie mit JOBS_LOCK oder STORE_LOCK
# verschachtelt; keine Stelle nimmt eine frühere Sperre bei gehaltener
# späterer.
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
    except (TypeError, ValueError, OverflowError):
        return 0
    return number if number > 0 else 0


def _owner_pid(value):
    """Besitzer-PID als Ganzzahl; fehlend/unbekannt bedeutet 0."""
    if isinstance(value, bool):
        return 0
    try:
        pid = int(value)
    except (TypeError, ValueError, OverflowError):
        return 0
    return pid if pid > 0 else 0


def _timestamp_value(value):
    """Zeitstempel als Zahl; fehlende oder ungültige Werte zählen als 0."""
    if isinstance(value, bool):
        return 0.0
    try:
        number = float(value)
    except (TypeError, ValueError, OverflowError):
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


def _job_active_state(state):
    """Wahr für die nichtterminalen logischen Zustände eines Auftrags."""
    return str(state or "") in ("running", "stopping", "stop_failed")


def _project_job_state(state):
    """Projiziert interne Stopp-Zustände auf das persistierte ``running``."""
    text = str(state or "")
    return "running" if text in ("stopping", "stop_failed") else text


def _job_status(job):
    """Logischer Zustand der öffentlichen Sicht (sechs Zustände der ADR).

    Lokale Stopp-Zustände werden direkt abgebildet. Persistierte oder
    projizierte ``running``-Sätze werden aus ``code`` und ``stop_reason``
    abgeleitet; ``error`` mit erhaltenem ``stop_reason`` bleibt ``error``.
    Leere oder unbekannte Rohzustände normalisieren öffentlich auf ``error``.
    """
    raw = str(job.get("state") or "")
    if raw in ("stopping", "stop_failed"):
        return raw
    if raw == "running":
        if str(job.get("code") or "") == "job.stop_failed":
            return "stop_failed"
        if _stop_reason_value(job.get("stop_reason")):
            return "stopping"
        return "running"
    if raw in ("done", "error", "cancelled"):
        return raw
    return "error"


def _valid_job_schema(record):
    """Wahr, wenn die ``schema_version`` eines Jobdatensatzes unterstützt wird.

    Fehlendes ``schema_version`` zählt als Altformat Version 1; explizit sind
    nur die Ganzzahlen 1 und 2 gültig (kein Bool, kein String, kein ``None``).
    """
    if "schema_version" not in record:
        return True
    version = record.get("schema_version")
    if isinstance(version, bool) or not isinstance(version, int):
        return False
    return version in (1, JOB_SCHEMA_VERSION)


def _has_unsupported_job_schema(runtime, sid):
    """Wahr, wenn die Jobdatei lesbar, aber ihr Schema nicht unterstützt ist."""
    if not _valid_sid(sid):
        return False
    try:
        with open(_job_path(runtime, sid), encoding="utf-8") as handle:
            record = json.load(handle)
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        return False
    return isinstance(record, dict) and not _valid_job_schema(record)


def _migrate_job_record(record, sid):
    """Einzige Migration/Normalisierung für Jobdateien auf Schema-Version 2.

    Akzeptiert Altformate ohne ``schema_version`` (implizit Version 1) sowie
    explizites Version 1 oder 2 und ergänzt fehlende Felder mit sicheren
    Defaults. Künftige, ältere oder ungültige Versionsangaben liefern ``None``.
    Unbekannte Altfelder (z. B. ``agent_tree``) werden verworfen; die Ausgabe
    enthält immer genau die Felder des Schemas v2.
    """
    if not isinstance(record, dict):
        return None
    if not _valid_job_schema(record):
        return None
    params = record.get("params")
    return {
        "schema_version": JOB_SCHEMA_VERSION,
        "id": str(record.get("id") or ""),
        "chat": str(record.get("chat") or sid or ""),
        "state": str(record.get("state") or ""),
        "session": str(record.get("session") or ""),
        "message": str(record.get("message") or ""),
        "code": str(record.get("code") or ""),
        "params": dict(params) if isinstance(params, dict) else {},
        "timeout": _timestamp_value(record.get("timeout")),
        "timeout_source": _timeout_source_value(record.get("timeout_source")),
        "started": _timestamp_value(record.get("started")),
        "ended": _timestamp_value(record.get("ended")),
        "generation": _generation_number(record.get("generation")),
        "owner_pid": _owner_pid(record.get("owner_pid")),
        "owner_instance": str(record.get("owner_instance") or ""),
        "agent_pid": _owner_pid(record.get("agent_pid")),
        "agent_pgid": _owner_pid(record.get("agent_pgid")),
        "progress": _progress_value(record.get("progress")),
        "stop_reason": _stop_reason_value(record.get("stop_reason")),
    }


def _job_record(job):
    """Persistierbare Auftragsmetadaten ohne Prozess- oder Laufzeitobjekte.

    Interne Stopp-Zustände werden auf das Schemafeld ``state="running"``
    projiziert; ``stop_reason``/``code``/``params`` beschreiben den Stopp.
    """
    record = dict(job)
    record["state"] = _project_job_state(job.get("state"))
    return _migrate_job_record(record, str(job.get("chat") or ""))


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
    migrated = _migrate_job_record(record, sid)
    if migrated is None:
        return False
    try:
        with STORE_LOCK:
            with vibe_storage.locked(_job_write_lock_path(runtime, sid)):
                if _has_unsupported_job_schema(runtime, sid):
                    return False
                current = _read_job(runtime, sid)
                if current is not None and not _should_replace(current, migrated):
                    return False
                payload = json.dumps(migrated, ensure_ascii=False, indent=1) + "\n"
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
    record = _job_record(job)
    if record is None:
        return False
    return _persist_record(runtime, sid, record)


def _read_job(runtime, sid):
    """Persistierter Auftrag oder ``None``; Altformate werden auf v2 migriert."""
    if not _valid_sid(sid):
        return None
    try:
        with open(_job_path(runtime, sid), encoding="utf-8") as handle:
            record = json.load(handle)
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        return None
    return _migrate_job_record(record, sid)


def _public(job, can_cancel=False):
    """Öffentliche Auftragssicht mit stabilem ``code`` und ``params`` für die UI.

    ``status`` trägt den abgeleiteten logischen Zustand (``running``,
    ``stopping``, ``stop_failed``, ``done``, ``error``, ``cancelled``);
    ``state`` bleibt die kompatible Projektion auf das persistierte Schema.
    ``can_cancel`` ist nur für einen laufenden Auftrag mit lokalem Eintrag im
    aktuellen Prozess wahr; der Aufrufer bestimmt das anhand des gewählten
    Auftrags und der lokalen ``JOBS``-Zuordnung.
    """
    params = job.get("params")
    return {
        "id": job.get("id", ""),
        "state": _project_job_state(job.get("state")),
        "status": _job_status(job),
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


def enable_child_subreaper():
    """Aktiviert den Prozess best effort als Linux-Subreaper.

    Ohne ``bwrap`` gibt es keinen PID-Namespace. Als Subreaper adoptiert der
    Dashboard-Prozess verwaiste Nachfahren, damit der Stop-Pfad sie best effort
    einsammeln kann. Ältere Kerne, andere Plattformen und Fehler werden
    ignoriert; der Jobstart darf daran niemals scheitern. Die Funktion hat
    keinen Effekt beim Modulimport und wird nur vom Dashboard-Start aufgerufen.
    """
    if not sys.platform.startswith("linux"):
        return False
    try:
        import ctypes

        libc = ctypes.CDLL(None, use_errno=True)
        return libc.prctl(PR_SET_CHILD_SUBREAPER, 1, 0, 0, 0) == 0
    except Exception:  # noqa: BLE001 - Aktivierung ist strikt best effort
        return False


def _proc_stat_fields(pid):
    """Zustand, PPID, PGRP und Session aus ``/proc/<pid>/stat`` oder ``None``."""
    pid = _owner_pid(pid)
    if os.name != "posix" or pid <= 0:
        return None
    try:
        with open("/proc/" + str(pid) + "/stat", encoding="utf-8", errors="replace") as handle:
            stat_text = handle.read()
    except OSError:
        return None
    end = stat_text.rfind(")")
    if end < 0:
        return None
    fields = stat_text[end + 2 :].split()
    if len(fields) < 4:
        return None
    try:
        return fields[0], int(fields[1]), int(fields[2]), int(fields[3])
    except ValueError:
        return None


def _direct_child_pids():
    """Direkte Kinder dieses Prozesses über alle Threads (Linux ``/proc``)."""
    if os.name != "posix" or not os.path.isdir("/proc"):
        return []
    pid = os.getpid()
    result = set()
    read_any = False
    task_dir = "/proc/" + str(pid) + "/task"
    try:
        tids = os.listdir(task_dir)
    except OSError:
        tids = []
    for tid in tids:
        try:
            with open(
                os.path.join(task_dir, tid, "children"),
                encoding="utf-8",
                errors="replace",
            ) as handle:
                text = handle.read()
        except OSError:
            continue
        read_any = True
        for token in text.split():
            try:
                child = int(token)
            except ValueError:
                continue
            if child > 0:
                result.add(child)
    if not read_any:
        # Rückfall ohne ``children``-Dateien: direkte Kinder über PPID suchen.
        try:
            names = os.listdir("/proc")
        except OSError:
            return []
        for name in names:
            if not name.isdigit():
                continue
            fields = _proc_stat_fields(int(name))
            if fields is not None and fields[1] == pid:
                result.add(int(name))
    return sorted(result)


def _job_group(pgid, proc=None):
    """Gültige Job-Prozessgruppe; niemals die Gruppe des Aufrufers."""
    if os.name != "posix":
        return 0
    group = _owner_pid(pgid)
    if group <= 0 and proc is not None:
        pid = _owner_pid(getattr(proc, "pid", 0) or 0)
        if pid > 0:
            try:
                group = _owner_pid(os.getpgid(pid)) or pid
            except OSError:
                group = pid
    if group <= 0:
        return 0
    try:
        if group == os.getpgrp():
            return 0
    except OSError:
        return 0
    return group


def _signal_group(pgid, sig):
    """Signalisiert eine Job-Prozessgruppe (niemals die eigene Gruppe)."""
    if os.name != "posix":
        return
    group = _owner_pid(pgid)
    if group <= 0:
        return
    try:
        if group == os.getpgrp():
            return
        os.killpg(group, sig)
    except OSError:
        pass


def _protected_children(job):
    """PIDs und Gruppen, die die Waisenbereinigung nicht anfassen darf.

    Geschützt sind die beim Jobstart vorhandenen direkten Kinder (Baseline)
    sowie Führer und Gruppen anderer aktiver Chat-Jobs.
    """
    protected_pids = set()
    protected_groups = set()
    if isinstance(job, dict):
        baseline = job.get("child_baseline")
        if isinstance(baseline, (set, frozenset, list, tuple)):
            for value in baseline:
                pid = _owner_pid(value)
                if pid > 0:
                    protected_pids.add(pid)
    job_id = str(job.get("id") or "") if isinstance(job, dict) else ""
    job_chat = str(job.get("chat") or "") if isinstance(job, dict) else ""
    with JOBS_LOCK:
        others = list(JOBS.values())
    for other in others:
        if not isinstance(other, dict) or other is job:
            continue
        if (
            job_id
            and str(other.get("id") or "") == job_id
            and str(other.get("chat") or "") == job_chat
        ):
            continue
        if not _job_active_state(other.get("state")):
            continue
        agent_pid = _owner_pid(other.get("agent_pid"))
        agent_pgid = _owner_pid(other.get("agent_pgid"))
        if agent_pid > 0:
            protected_pids.add(agent_pid)
            protected_groups.add(agent_pid)
        if agent_pgid > 0:
            protected_groups.add(agent_pgid)
    return protected_pids, protected_groups


def _orphan_targets(job, group):
    """Adoptierte direkte Kinder des laufenden Jobs (best effort, Linux)."""
    group = _owner_pid(group)
    if os.name != "posix" or group <= 0 or not os.path.isdir("/proc"):
        return []
    protected_pids, protected_groups = _protected_children(job)
    own_pid = os.getpid()
    targets = []
    for pid in _direct_child_pids():
        if pid == own_pid or pid in protected_pids:
            continue
        fields = _proc_stat_fields(pid)
        if fields is None:
            continue
        state, _ppid, pgrp, session = fields
        if pgrp != group and session != group:
            continue
        if pgrp in protected_groups or session in protected_groups:
            continue
        targets.append((pid, state))
    return targets


def _reap_orphans(job, group):
    """Erntet adoptierte Zombies des Jobs, ohne fremde Kinder anzufassen."""
    for pid, state in _orphan_targets(job, group):
        if state != "Z":
            continue
        try:
            os.waitpid(pid, os.WNOHANG)
        except (ChildProcessError, OSError):
            pass


def _signal_orphans(job, group, sig):
    """Beendet adoptierte direkte Kinder des Jobs best effort (und erntet Zombies)."""
    for pid, state in _orphan_targets(job, group):
        if state == "Z":
            try:
                os.waitpid(pid, os.WNOHANG)
            except (ChildProcessError, OSError):
                pass
            continue
        try:
            os.kill(pid, sig)
        except OSError:
            pass


def _wait_group_gone(group, timeout, job=None):
    """Wartet bis die Job-Gruppe leer ist, und erntet dabei adoptierte Zombies."""
    group = _owner_pid(group)
    if group <= 0:
        return True
    deadline = time.monotonic() + max(0.0, timeout)
    while True:
        if job is not None:
            _reap_orphans(job, group)
        if not _group_alive(group):
            return True
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            return False
        time.sleep(min(STOP_POLL, remaining))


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


def _local_job_matches(record):
    """Wahr, wenn ``JOBS`` denselben Auftrag lokal führt.

    Neben einem laufenden Auftrag schützt auch ein bereits terminaler lokaler
    Eintrag mit derselben Kennung: Ein paralleler Leser darf einen noch nicht
    aktualisierten ``running``-Dateistand nicht als Waisen abgleichen und damit
    den gerade geschriebenen Endzustand überschreiben.
    """
    sid = str(record.get("chat") or "")
    job_id = str(record.get("id") or "")
    with JOBS_LOCK:
        local = JOBS.get(sid)
        return isinstance(local, dict) and str(local.get("id") or "") == job_id


def _reconcile_orphan(runtime, record):
    """Wandelt einen verwaisten laufenden Auftrag in terminal ``job.failed``.

    Ein persistierter laufender Auftrag bleibt unverändert, solange ein
    fremder Prozess den Runtime-Lock hält, derselbe Auftrag lokal in ``JOBS``
    läuft oder der Agentenführer bzw. seine Prozessgruppe noch lebt. Der
    eigene, neu gehaltene Runtime-Lock einer Ersatzinstanz schützt einen
    nicht-lokalen Altbestand nicht. Ohne fremden Lock, lokalen Lauf und
    lebenden Agenten wird der Auftrag terminal ``error``/``job.failed``;
    Besitzerfelder wie ``owner_pid`` oder ``owner_instance`` entscheiden
    dabei nicht.
    """
    if not isinstance(record, dict) or record.get("state") != "running":
        return record
    lock_path = vibe_storage.runtime_lock_path(runtime)
    if vibe_storage.held_lock_foreign(lock_path):
        return record
    if _local_job_matches(record):
        return record
    if _agent_alive(record.get("agent_pid"), record.get("agent_pgid")):
        return record
    reconciled = dict(record)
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
    can_cancel = bool(
        local is not None and chosen is local and _job_active_state(local.get("state"))
    )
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
    """Wahr, wenn lokal oder wirksam persistiert ein Auftrag läuft.

    Eine vorhandene Jobdatei mit nicht unterstütztem Schema blockiert
    fail-closed ebenfalls.
    """
    if _has_unsupported_job_schema(runtime, sid):
        return True
    with JOBS_LOCK:
        local = JOBS.get(str(sid))
        local_running = local is not None and _job_active_state(local.get("state"))
    if local_running:
        return True
    effective = _effective_job(runtime, sid)
    return effective is not None and effective.get("state") == "running"


def _exit_code(proc):
    """Exit-Code eines beendeten Prozesses oder ``None``, solange er lebt."""
    if proc is None:
        return None
    poll = getattr(proc, "poll", None)
    if callable(poll):
        try:
            return poll()
        except (OSError, ValueError):
            return None
    return getattr(proc, "returncode", None)


def _process_exited(proc):
    """Bestätigt das Prozessende über ``poll()`` (reapt echte Kinder)."""
    return _exit_code(proc) is not None


def _signal_leader(proc, sig):
    """Signalisiert den bwrap-Führer über sein Handle (SIGTERM/SIGKILL)."""
    if proc is None:
        return
    method = getattr(proc, "kill" if sig == signal.SIGKILL else "terminate", None)
    if callable(method):
        try:
            method()
        except OSError:
            pass
        return
    if os.name != "posix":
        return
    pid = _owner_pid(getattr(proc, "pid", 0) or 0)
    if pid <= 0:
        return
    try:
        os.kill(pid, sig)
    except OSError:
        pass


def _wait_leader(proc, timeout):
    """Bestätigt das Ende des Führers über ``wait`` (reapt das Kind)."""
    if proc is None:
        return True
    wait = getattr(proc, "wait", None)
    if callable(wait):
        try:
            wait(timeout=max(0.0, timeout))
            return True
        except subprocess.TimeoutExpired:
            return False
        except TypeError:
            pass
        except (OSError, ValueError, subprocess.SubprocessError):
            return False
    deadline = time.monotonic() + max(0.0, timeout)
    while True:
        if _process_exited(proc):
            return True
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            return False
        time.sleep(min(STOP_POLL, remaining))


def _stop_confirmed(proc, grace=None, pgid=0, job=None):
    """Beendet Führer und Job-Prozessgruppe per SIGTERM/SIGKILL und bestätigt beides.

    Bestätigt wird das Ende des Führers über sein Handle und, auf POSIX mit
    eigener Job-Gruppe, die leere Prozessgruppe (``killpg(pgid, 0)`` -> ESRCH).
    Adoptierte Waisenkinder werden best effort gesammelt, beendet und geerntet;
    Fehler dabei kippen einen bestätigten Stopp nicht in ``stop_failed``.
    """
    if proc is None:
        return True
    grace = STOP_GRACE if grace is None else grace
    group = _job_group(pgid, proc)
    _signal_leader(proc, signal.SIGTERM)
    _signal_group(group, signal.SIGTERM)
    deadline = time.monotonic() + max(0.0, grace)
    leader_done = _wait_leader(proc, max(0.0, deadline - time.monotonic()))
    if not leader_done and _process_exited(proc):
        leader_done = True
    if leader_done:
        if not group:
            return True
        _signal_orphans(job, group, signal.SIGTERM)
        if _wait_group_gone(group, max(0.0, deadline - time.monotonic()), job):
            _reap_orphans(job, group)
            return True
    if not leader_done and _process_exited(proc):
        leader_done = True
    if not leader_done:
        _signal_leader(proc, signal.SIGKILL)
    _signal_group(group, signal.SIGKILL)
    deadline = time.monotonic() + max(0.0, grace)
    if not leader_done:
        leader_done = _wait_leader(proc, max(0.0, deadline - time.monotonic()))
        if not leader_done and _process_exited(proc):
            leader_done = True
    if not leader_done:
        return False
    if not group:
        return True
    _signal_orphans(job, group, signal.SIGKILL)
    if not _wait_group_gone(group, max(0.0, deadline - time.monotonic()), job):
        return False
    _reap_orphans(job, group)
    return True


def _stop_complete(proc, pgid=0, job=None):
    """Wahr, wenn der Führer beendet und die Job-Gruppe leer ist."""
    if not _process_exited(proc):
        return False
    group = _job_group(pgid, proc)
    if not group:
        return True
    _reap_orphans(job, group)
    return not _group_alive(group)


def _finish_record_locked(job, state, message, code="", params=None):
    """Schreibt einen Endzustand unter gehaltenem ``JOBS_LOCK``."""
    job["state"] = state
    job["message"] = message
    job["code"] = code
    job["params"] = dict(params or {})
    job["ended"] = time.time()
    job["stop_reason"] = ""
    _audit_job_end(job)
    _persist_job(job)


def _finish(
    job,
    state,
    message,
    code="",
    params=None,
    allow_pending=False,
    expected_state=None,
    expected_reason=None,
    from_states=None,
):
    """Setzt Endzustand samt maschinenlesbarem ``code`` und ``params``.

    Natürliche Endzustände sind nur aus ``running`` erlaubt. Nach einem Stopp
    schließt nur die Stopp-Logik mit ``allow_pending`` aus ``stopping`` oder
    nach bestätigtem spätem Führerende aus ``stop_failed`` ab; der
    Fail-closed-Pfad für Lebenszyklusfehler nutzt ``from_states`` für alle
    aktiven Zustände. So entstehen keine widersprüchlichen Zustände wie
    gleichzeitig ``done`` und ``job.timeout``.
    """
    with JOBS_LOCK:
        current = str(job.get("state") or "")
        if from_states is not None:
            if current not in from_states:
                return False
        elif expected_state is not None:
            if current != expected_state:
                return False
        elif allow_pending:
            if current not in ("stopping", "stop_failed"):
                return False
        elif current != "running" or job.get("stop_reason"):
            return False
        if expected_reason is not None:
            if str(job.get("stop_reason") or "") != expected_reason:
                return False
        _finish_record_locked(job, state, message, code, params)
    return True


def _finish_stop(job, reason, delayed=False):
    """Schließt einen Auftrag nach bestätigtem Führerende gemäß Stoppgrund."""
    expected_state = "stop_failed" if delayed else "stopping"
    expected_reason = reason
    if reason == "timeout":
        return _finish(
            job,
            "error",
            "Zeitüberschreitung: Der Agent hat nicht innerhalb von "
            + f"{job['timeout']:g}"
            + " Sekunden geantwortet.",
            code="job.timeout",
            params={"seconds": f"{job['timeout']:g}"},
            allow_pending=True,
            expected_state=expected_state,
            expected_reason=expected_reason,
        )
    return _finish(
        job,
        "cancelled",
        "Abgebrochen.",
        code="job.cancelled",
        allow_pending=True,
        expected_state=expected_state,
        expected_reason=expected_reason,
    )


def _stop_failed_fields_locked(job, reason):
    """Setzt den sichtbaren, blockierenden ``job.stop_failed``-Zustand."""
    job["state"] = "stop_failed"
    job["code"] = "job.stop_failed"
    job["message"] = (
        "Der Agentenprozess konnte nicht bestätigt beendet werden (" + str(reason) + ")."
    )
    job["params"] = {"reason": str(reason)}


def _mark_stop_failed(job, reason, persist=True):
    """Macht einen unbestätigten Stopp sichtbar, ohne den Auftrag zu beenden.

    Solange der Führer leben könnte, bleibt der Auftrag blockierend aktiv
    (öffentlich/persistiert ``running`` mit ``job.stop_failed``). ``code`` und
    ``params`` benennen den Grund; ein späterer bestätigter Abbruch kann den
    inaktiven Zustand übernehmen.
    """
    with JOBS_LOCK:
        if job.get("state") != "stopping":
            return False
        _stop_failed_fields_locked(job, reason)
        if persist:
            return _persist_job(job)
        return False


def _acquire_stop(job, reason, report=False):
    """Vermerkt atomar einen Stoppgrund und startet die Stopp-Phase.

    ``stop_reason`` wird unter ``JOBS_LOCK`` gesetzt und persistiert, bevor
    irgendein Signal geht; veraltete ``job.stop_failed``-Felder (``code``,
    ``message``, ``params``) werden für den erfolgreichen ``stopping``-Eintrag
    geleert. Dadurch sieht der Lebenszyklus-Thread den Stopp
    garantiert vor möglicher später Ausgabe und kann weder ``done`` noch
    ``job.exit`` finalisieren. Ein inaktiver fehlgeschlagener Stopp kann nur
    von einem Abbruch übernommen werden; läuft bereits ein Stopp, übernimmt
    kein zweiter Aufruf. Scheitert die Persistenz, wird der frühere
    ``stop_reason`` wiederhergestellt (``""`` beim Erstwopp, der bisherige Grund
    beim Wiederholungsversuch) und der blockierende ``job.stop_failed``-Zustand
    wieder gesetzt, damit nur ein persistierter/signalisierter
    ``stop_failed``-Zustand später automatisch abschließen darf. Für jeden
    erfolgreichen Versuch entsteht ein neues ``stop_done``-Event; ein alter
    Versuch kann den neuen Wartenden nicht wecken. Mit ``report=True`` liefert
    der Aufruf ``(reason, stop_done, lifecycle_exists)`` mit dem atomar
    festgehaltenen Handle-Zustand zum Erwerbszeitpunkt.
    """
    with JOBS_LOCK:
        state = str(job.get("state") or "")
        previous_reason = str(job.get("stop_reason") or "")
        if state == "running":
            effective = reason
        elif state == "stop_failed":
            if reason != "cancel":
                return None
            effective = "cancel"
        else:
            return None
        job["state"] = "stopping"
        job["stop_reason"] = effective
        job["code"] = ""
        job["message"] = ""
        job["params"] = {}
        if not _persist_job(job):
            job["stop_reason"] = previous_reason
            _stop_failed_fields_locked(job, previous_reason or effective)
            return None
        done_event = threading.Event()
        job["stop_done"] = done_event
        lifecycle_exists = job.get("lifecycle") is not None
        stop_event = job.get("stop_event")
        if stop_event is not None:
            stop_event.set()
        if report:
            return effective, done_event, lifecycle_exists
        return effective


def _run_owned_stop(job, reason, done_event=None):
    """Führt einen aufgenommenen Stopp aus und schließt oder markiert ihn."""
    with JOBS_LOCK:
        proc = job.get("proc")
        pgid = job.get("agent_pgid")
    try:
        if _stop_confirmed(proc, pgid=pgid, job=job):
            return bool(_finish_stop(job, reason))
        _mark_stop_failed(job, reason)
        return False
    finally:
        if done_event is not None:
            done_event.set()


def _event_gate(job, handler, *args):
    """Zentrale Schranke für laufende Ereignisse.

    Sobald ein Stopp angefordert wurde oder der Auftrag terminal ist, werden
    späte Text-, Session-, Fortschritts- und Auditereignisse an genau dieser
    Stelle verworfen. Die Prüfung liegt unter ``JOBS_LOCK`` und ist damit mit
    der Stopp-Anforderung serialisiert.
    """
    with JOBS_LOCK:
        if job.get("state") != "running":
            return False
        handler(job, *args)
        return True


def _capture_session(job, oc_sid):
    """Erfasst die opencode-Session nur über die zentrale Ereignisschranke."""
    _event_gate(job, _capture_session_locked, oc_sid)


def _capture_session_locked(job, oc_sid):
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


def _append_assistant_locked(job, text):
    try:
        append_message(job["runtime"], job["chat"], "assistant", text)
    except (OSError, ValueError):
        pass


def _apply_parts_locked(job, parts, line):
    """Wendet die Teile einer gelesenen Ereigniszeile unter ``JOBS_LOCK`` an."""
    for kind, text in parts:
        if kind == "session":
            _capture_session_locked(job, text)
        elif kind == "tool":
            _record_progress_locked(job, line)
            _audit_tool(job, line, text)
        elif kind == "error":
            _append_assistant_locked(job, text)
            _audit(
                job,
                "error",
                tool="chat",
                args=_job_context(job),
                decision="deny",
                reason=text,
            )
        elif kind == "text":
            _append_assistant_locked(job, text)


def _handle_line(job, line):
    """Verarbeitet eine Zeile der Ereignisausgabe über die Ereignisschranke."""
    parts = event_parts(line)
    if parts:
        _event_gate(job, _apply_parts_locked, parts, line)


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


def _record_progress_locked(job, line):
    """Setzt und persistiert den letzten Werkzeugnamen unter ``JOBS_LOCK``.

    Argumente, Beschreibung, Pfad und Ergebnis werden bewusst nie übernommen.
    Ein Schreibfehler darf den Auftrag nicht anhalten.
    """
    event = _event_dict(line)
    part = event.get("part") if isinstance(event.get("part"), dict) else {}
    progress = {"tool": _tool_progress_name(part), "at": time.time()}
    try:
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


class _JobStream:
    """Nicht blockierender Zeilenstrom für den Lebenszyklus-Thread.

    Echte Popen-Röhren werden im Lebenszyklus-Thread über ihren Deskriptor mit
    ``select``/``os.read`` gelesen. Zeilen-Iteratoren ohne Deskriptor liefern
    ihre Zeilen über einen kleinen Daemon-Helfer und eine Warteschlange; der
    Lebenszyklus-Thread wartet dabei weiterhin mit ``Event.wait`` auf
    Prozessende, Zeitlimit und Stopp-Ereignis.
    """

    def __init__(self, proc):
        self.fd = None
        self.buffer = b""
        self.queue = None
        self.queue_stop = threading.Event()
        self.pump = None
        self._proc = proc
        self.error = None
        self.eof = False
        stream = getattr(proc, "stdout", None)
        if os.name == "posix" and stream is not None:
            fileno = getattr(stream, "fileno", None)
            if callable(fileno):
                try:
                    fd = fileno()
                except (OSError, ValueError):
                    fd = None
                if isinstance(fd, int) and not isinstance(fd, bool) and fd >= 0:
                    self.fd = fd
        if self.fd is None:
            self.queue = queue.Queue(maxsize=STREAM_QUEUE_MAX)

    def _start_pump(self):
        if self.fd is not None or self.pump is not None or self.queue_stop.is_set():
            return
        self.pump = threading.Thread(target=self._pump, args=(self._proc,), daemon=True)
        self.pump.start()

    def close(self):
        """Beendet den optionalen Pump-Thread des Nicht-Deskriptor-Pfads."""
        self.queue_stop.set()

    def _put_queued(self, item):
        while not self.queue_stop.is_set():
            try:
                self.queue.put(item, timeout=STOP_POLL)
                return True
            except queue.Full:
                continue
        return False

    def _pump(self, proc):
        try:
            source = iter(_lines(proc))
            while not self.queue_stop.is_set():
                try:
                    line = next(source)
                except StopIteration:
                    break
                if self.queue_stop.is_set():
                    break
                if not self._put_queued(("line", line)):
                    return
        except (OSError, ValueError, AttributeError, subprocess.SubprocessError) as error:
            self._put_queued(("error", error))
        finally:
            if not self.queue_stop.is_set():
                self._put_queued(("eof", None))

    @staticmethod
    def _payload_bytes(raw):
        """Bytes ohne höchstens ein abschließendes CR (LF ist bereits zerlegt)."""
        if raw.endswith(b"\r"):
            return raw[:-1]
        return raw

    def _buffer_payload_length(self):
        return len(self._payload_bytes(self.buffer))

    def _drain_buffer(self, lines):
        """Zerlegt bereits gepufferte vollständige Zeilen bis zur Stapelgrenze."""
        while b"\n" in self.buffer and len(lines) < STREAM_BATCH_ITEMS:
            raw, self.buffer = self.buffer.split(b"\n", 1)
            payload = self._payload_bytes(raw)
            if len(payload) > STREAM_MAX_LINE_BYTES:
                self.error = OSError("Ausgabezeile überschreitet das Größenlimit")
                self.eof = True
                self.buffer = b""
                return False
            lines.append(payload.decode("utf-8", "replace"))
        return self.error is None

    @staticmethod
    def _queued_line_within_limit(value):
        text = value if isinstance(value, str) else str(value)
        measured = text[:-1] if text.endswith("\n") else text
        if measured.endswith("\r"):
            measured = measured[:-1]
        return len(measured.encode("utf-8")) <= STREAM_MAX_LINE_BYTES

    def read_lines(self):
        """Liefert begrenzt neu verfügbare Zeilen; setzt ``error``/``eof``.

        Jeder Aufruf ist in Zeit/Aufwand begrenzt, damit der Lebenszyklus-Thread
        zwischen Stapeln wieder Zeitlimit und Stopp-Zustand prüfen kann. Bereits
        gepufferte vollständige Zeilen werden zuerst geliefert (auch ohne neue
        Deskriptordaten); am EOF werden alle vollständigen Zeilen einzeln
        zerlegt und nur der abschließende Rest als eine Zeile behandelt. Die
        Längenprüfung gegen ``STREAM_MAX_LINE_BYTES`` zählt auf beiden Pfaden
        höchstens ein abschließendes LF und danach ein CR als Zeilenende nicht
        mit; weitere CRs zählen. Eine zu lange Zeile wird als Stromfehler
        gemeldet und nicht ausgeliefert.
        """
        lines = []
        if self.fd is None:
            if self.eof:
                return lines
            self._start_pump()
            for _ in range(STREAM_BATCH_ITEMS):
                try:
                    kind, value = self.queue.get_nowait()
                except queue.Empty:
                    break
                if kind == "line":
                    if not self._queued_line_within_limit(value):
                        self.error = OSError("Ausgabezeile überschreitet das Größenlimit")
                        self.eof = True
                        self.close()
                        break
                    lines.append(value)
                elif kind == "error":
                    self.error = value
                    self.eof = True
                    break
                else:
                    self.eof = True
                    break
            return lines
        if not self._drain_buffer(lines):
            return lines
        if len(lines) >= STREAM_BATCH_ITEMS:
            return lines
        if self.eof:
            if self.buffer:
                payload = self._payload_bytes(self.buffer)
                if len(payload) > STREAM_MAX_LINE_BYTES:
                    self.error = OSError("Ausgabezeile überschreitet das Größenlimit")
                else:
                    lines.append(payload.decode("utf-8", "replace"))
                self.buffer = b""
            return lines
        if self._buffer_payload_length() > STREAM_MAX_LINE_BYTES:
            self.error = OSError("Ausgabezeile überschreitet das Größenlimit")
            self.eof = True
            self.buffer = b""
            return lines
        chunks = 0
        read_bytes = 0
        while (
            chunks < STREAM_READ_CHUNKS
            and read_bytes < STREAM_READ_BYTES
            and len(lines) < STREAM_BATCH_ITEMS
        ):
            try:
                ready, _w, _x = select.select([self.fd], [], [], 0)
            except (OSError, ValueError, TypeError):
                self.eof = True
                return lines
            if not ready:
                return lines
            size = min(STREAM_READ_CHUNK, STREAM_READ_BYTES - read_bytes)
            try:
                chunk = os.read(self.fd, max(1, size))
            except BlockingIOError:
                return lines
            except OSError as error:
                self.error = error
                self.eof = True
                return lines
            chunks += 1
            if not chunk:
                self.eof = True
                if not self._drain_buffer(lines):
                    return lines
                if len(lines) >= STREAM_BATCH_ITEMS:
                    return lines
                if self.buffer:
                    payload = self._payload_bytes(self.buffer)
                    if len(payload) > STREAM_MAX_LINE_BYTES:
                        self.error = OSError("Ausgabezeile überschreitet das Größenlimit")
                    else:
                        lines.append(payload.decode("utf-8", "replace"))
                    self.buffer = b""
                return lines
            read_bytes += len(chunk)
            self.buffer += chunk
            if not self._drain_buffer(lines):
                return lines
            if len(lines) >= STREAM_BATCH_ITEMS:
                return lines
            if self._buffer_payload_length() > STREAM_MAX_LINE_BYTES:
                self.error = OSError("Ausgabezeile überschreitet das Größenlimit")
                self.eof = True
                self.buffer = b""
                return lines
        return lines


def _fail_closed_lifecycle(job, error, phase):
    """Beendet einen Auftrag fail-closed nach einem Lebenszyklusfehler.

    Der alte Lebenszyklus-Handle bleibt während des eigenen Stoppversuchs
    sichtbar und wird erst bei der Retirement-Entscheidung atomar unter
    ``JOBS_LOCK`` freigegeben, bevor eine neue Acquisition ihn sehen kann.
    Übernahme-Zustand, Grund und Event werden per Compare-and-Set geprüft:
    ein neuerer Cancel-Takeover wird weder überschrieben noch ausgelassen;
    dessen Stopp wird nachgeholt, damit der wartende Abbruch ein konkretes
    Ergebnis erhält. Benachrichtigt wird nur das beim Eintritt festgehaltene
    alte Versuchs-Event. Bei Bestätigung entsteht ein terminales
    ``error``/``job.failed`` mit Detail; bleibt die Beendigung unbestätigt,
    bleibt der Auftrag blockierend ``stop_failed`` mit dem bisherigen
    ``stop_reason``.
    """
    detail = str(phase) + ": " + str(error)
    finished = False
    with JOBS_LOCK:
        entry_state = str(job.get("state") or "")
        entry_reason = str(job.get("stop_reason") or "")
        entry_event = job.get("stop_done")
        if entry_state in ("done", "error", "cancelled"):
            proc = None
            pgid = 0
        else:
            proc = job.get("proc")
            pgid = job.get("agent_pgid")
    if entry_state in ("done", "error", "cancelled"):
        if entry_event is not None:
            entry_event.set()
        return False
    try:
        confirmed = _stop_confirmed(proc, pgid=pgid, job=job)
        my_thread = threading.current_thread()
        with JOBS_LOCK:
            if job.get("lifecycle") is my_thread or job.get("lifecycle") is not None:
                job["lifecycle"] = None
            state = str(job.get("state") or "")
            reason = str(job.get("stop_reason") or "")
            event = job.get("stop_done")
            entry_still = (
                _job_active_state(state)
                and state == entry_state
                and reason == entry_reason
                and event is entry_event
            )
            takeover_stopping = state == "stopping" and event is not entry_event and bool(reason)
        if entry_still:
            if entry_state == "stopping":
                if confirmed:
                    finished = bool(_finish_stop(job, entry_reason or "cancel"))
                else:
                    _mark_stop_failed(job, entry_reason or "cancel")
            elif confirmed:
                finished = bool(
                    _finish(
                        job,
                        "error",
                        "Der Lebenszyklus des Auftrags ist fehlgeschlagen: " + detail,
                        code="job.failed",
                        params={"detail": detail},
                        from_states=(entry_state,),
                        expected_reason=entry_reason,
                    )
                )
            else:
                with JOBS_LOCK:
                    if (
                        _job_active_state(job.get("state"))
                        and str(job.get("state") or "") == entry_state
                        and str(job.get("stop_reason") or "") == entry_reason
                        and job.get("stop_done") is entry_event
                    ):
                        job["stop_reason"] = entry_reason
                        _stop_failed_fields_locked(job, entry_reason or phase)
                        _persist_job(job)
        elif takeover_stopping:
            finished = bool(_run_owned_stop(job, reason, event))
        return finished
    finally:
        if entry_event is not None:
            entry_event.set()


def _lifecycle(job):
    """Einziger Lebenszyklus-Thread eines Auftrags.

    Liest Ereignisse, überwacht Prozessende, Zeitlimit und Stopp-Ereignis und
    führt den aufgenommenen Stopp aus. Ein fehlgeschlagener Stopp bleibt
    ``stop_failed``; derselbe Thread beobachtet ohne neues Signal ein späteres
    Führerende und schließt gemäß dem festgehaltenen Grund ab. Unerwartete
    Ausnahmen schließen fail-closed ab und wecken wartende Abbruchaufrufe.
    """
    try:
        _lifecycle_loop(job)
    except BaseException as error:  # noqa: BLE001 - Fail-closed im Thread
        _fail_closed_lifecycle(job, error, "lifecycle failed")
    finally:
        with JOBS_LOCK:
            if job.get("lifecycle") is threading.current_thread():
                job["lifecycle"] = None


def _lifecycle_loop(job):
    proc = job.get("proc")
    pgid = job.get("agent_pgid")
    stream = _JobStream(proc)
    stop_event = job.get("stop_event")
    try:
        while True:
            for line in stream.read_lines():
                _handle_line(job, line)
            with JOBS_LOCK:
                state = str(job.get("state") or "")
                reason = str(job.get("stop_reason") or "")
                attempt_done = job.get("stop_done")
            if state in ("done", "error", "cancelled"):
                return
            if state == "stopping":
                _run_owned_stop(job, reason or "cancel", attempt_done)
                with JOBS_LOCK:
                    after = str(job.get("state") or "")
                if after in ("done", "error", "cancelled"):
                    return
                continue
            if state == "stop_failed":
                if reason and _stop_complete(proc, pgid, job):
                    if _finish_stop(job, reason, delayed=True):
                        return
            deadline = _timestamp_value(job.get("started")) + _timestamp_value(job.get("timeout"))
            if state == "running":
                if time.time() >= deadline:
                    _acquire_stop(job, "timeout")
                    continue
                if stream.eof and _process_exited(proc):
                    code = _exit_code(proc)
                    if stream.error is not None:
                        finished = _finish(
                            job,
                            "error",
                            "Der Agentenprozess ist fehlgeschlagen: " + str(stream.error),
                            code="job.failed",
                            params={"detail": str(stream.error)},
                        )
                    elif code:
                        finished = _finish(
                            job,
                            "error",
                            "Der Agent endete mit Fehler (Exit " + str(code) + ").",
                            code="job.exit",
                            params={"code": str(code)},
                        )
                    else:
                        finished = _finish(job, "done", "")
                    if finished:
                        return
                    continue
            wait_for = STOP_POLL
            if state == "running":
                wait_for = max(0.0, min(STOP_POLL, deadline - time.time()))
            if stop_event is not None:
                stop_event.wait(wait_for)
                stop_event.clear()
            else:
                time.sleep(wait_for)
    finally:
        stream.close()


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


def _spawn(argv, runtime, popen):
    """Startet den Agentenprozess mit der geerbten Umgebung.

    Der Spawn läuft im dauerhaften Spawn-Thread, damit ``--die-with-parent``
    (PR_SET_PDEATHSIG) erst beim Ende des Dashboard-Prozesses und nicht beim
    Ende des kurzlebigen Aufrufer-Threads feuert.
    """
    spawn = popen or subprocess.Popen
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


def _assistant_argv(argv, runtime):
    """Wrappt den opencode-Aufruf in die Assistant-Sandbox, falls verfügbar.

    Ein fehlendes Assistant-Modul darf den Chat nicht brechen: dann bleibt der
    Aufruf unverändert. Ist die Sandbox ausdrücklich aktiviert und kann ihre
    Grenze nicht bauen, propagiert ``wrap`` ein ``ValueError``; der Aufrufer
    meldet das als Startfehler (fail closed).
    """
    try:
        from vibe import vibe_assistant
    except ImportError:
        return argv
    return vibe_assistant.wrap(argv, cwd=runtime)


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
        if _has_unsupported_job_schema(runtime, sid):
            raise ValueError(
                "Die Auftragsdatei dieser Chat-Session hat ein nicht unterstütztes Schema."
            )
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
            "stop_reason": "",
            "stop_event": threading.Event(),
            "stop_done": threading.Event(),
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
            "child_baseline": set(),
            "proc": None,
            "lifecycle": None,
        }
        _audit_job_start(job)
        try:
            original_argv = argv
            try:
                argv = _assistant_argv(argv, os.fspath(runtime))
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
            job["child_baseline"] = set(_direct_child_pids())
            job["proc"] = _spawn(argv, os.fspath(runtime), popen)
            agent_pid = _owner_pid(getattr(job["proc"], "pid", 0) or 0)
            job["agent_pid"] = agent_pid
            if os.name == "posix" and agent_pid > 0:
                try:
                    job["agent_pgid"] = _owner_pid(os.getpgid(agent_pid)) or agent_pid
                except (OSError, ProcessLookupError):
                    job["agent_pgid"] = agent_pid
            else:
                job["agent_pgid"] = agent_pid
        except (OSError, ValueError) as error:
            job["state"] = "error"
            job["message"] = "Der Agent konnte nicht gestartet werden: " + str(error)
            job["code"] = "job.failed"
            job["params"] = {"detail": str(error)}
            job["ended"] = time.time()
            with JOBS_LOCK:
                existing = JOBS.get(sid)
                if existing is not None and _job_active_state(existing.get("state")):
                    raise ValueError("Für diese Chat-Session läuft bereits ein Auftrag.") from error
                _audit_job_end(job)
                JOBS[sid] = job
                _persist_job(job)
            return _public(job, can_cancel=False)
        duplicate = False
        persisted = True
        thread = None
        lifecycle_error = None
        with JOBS_LOCK:
            existing = JOBS.get(sid)
            if existing is not None and _job_active_state(existing.get("state")):
                duplicate = True
            else:
                JOBS[sid] = job
                persisted = _persist_job(job)
                if persisted:
                    try:
                        thread = threading.Thread(target=_lifecycle, args=(job,), daemon=True)
                    except Exception as error:  # noqa: BLE001 - Fail-closed
                        lifecycle_error = error
                        job["lifecycle"] = None
                    else:
                        job["lifecycle"] = thread
        if duplicate:
            _stop_confirmed(job["proc"], pgid=job.get("agent_pgid"), job=job)
            raise ValueError("Für diese Chat-Session läuft bereits ein Auftrag.")
        if not persisted:
            # Fail closed: kein Prozess und keine Hintergrundthreads ohne
            # persistierten Laufzustand weiterlaufen lassen. Erst ein
            # bestätigtes Ende macht den Fehler wiederholbar; sonst bleibt
            # der Auftrag blockierend laufend.
            if _stop_confirmed(job["proc"], pgid=job.get("agent_pgid"), job=job):
                with JOBS_LOCK:
                    job["state"] = "error"
                    job["message"] = "Der Auftrag konnte nicht gespeichert werden."
                    job["code"] = "job.failed"
                    job["params"] = {"detail": "persist failed"}
                    job["ended"] = time.time()
                    _audit_job_end(job)
                    _persist_job(job)
            return _public(job, can_cancel=_job_active_state(job.get("state")))
        if lifecycle_error is not None:
            _fail_closed_lifecycle(job, lifecycle_error, "lifecycle start failed")
            return _public(job, can_cancel=_job_active_state(job.get("state")))
        public = _public(job, can_cancel=_job_active_state(job.get("state")))
        if thread is not None:
            try:
                thread.start()
            except Exception as error:  # noqa: BLE001 - Fail-closed
                with JOBS_LOCK:
                    if job.get("lifecycle") is thread:
                        job["lifecycle"] = None
                _fail_closed_lifecycle(job, error, "lifecycle start failed")
                return _public(job, can_cancel=_job_active_state(job.get("state")))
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
    """Bricht den laufenden Auftrag nach bestätigtem Führerende ab.

    Der Stoppgrund wird atomar unter ``JOBS_LOCK`` vorgemerkt und persistiert,
    bevor der Lebenszyklus-Thread Signale sendet. Läuft bereits ein Stopp,
    bleibt dessen Ergebnis unverändert; nur ein inaktiver fehlgeschlagener
    Stopp kann von einem Abbruch übernommen werden. Bleibt das Führerende
    unbestätigt, bleibt der Auftrag blockierend ``running`` mit dem sichtbaren
    Code ``job.stop_failed`` und kann erneut abgebrochen werden.
    """
    with JOBS_LOCK:
        job = JOBS.get(str(sid))
        if job is None:
            return None
        state = str(job.get("state") or "")
        if state not in ("running", "stop_failed"):
            return _public(job, can_cancel=_job_active_state(state))
    acquired = _acquire_stop(job, "cancel", report=True)
    if acquired is not None:
        reason, stop_done, lifecycle_exists = acquired
        if not lifecycle_exists:
            # Ein ungespeicherter Startblock oder ein fail-closed beendeter
            # Auftrag kann lokal blockierend aktiv sein, ohne nutzbaren
            # Lebenszyklus-Thread; der Stopp läuft dann synchron.
            _run_owned_stop(job, reason, stop_done)
        elif stop_done is not None:
            stop_done.wait()
    with JOBS_LOCK:
        return _public(job, can_cancel=_job_active_state(job.get("state")))
