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
import os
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
SESSION_ID_RE = re.compile(r"^c[0-9a-f]{12}$")
MAX_TITLE = 60

# Ein Auftrag je Chat-Sitzung. Beendete Aufträge bleiben für die Anzeige
# erhalten, bis ein neuer Auftrag sie ersetzt.
JOBS = {}
JOBS_LOCK = threading.Lock()
# Kurze Sperre nur für lesend-ändernde Schreibvorgänge an Sitzungsdateien.
STORE_LOCK = threading.Lock()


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
    """Löscht alle Sitzungen außer den neuesten ``SESSION_LIMIT``."""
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
def _public(job):
    """Öffentliche Auftragssicht mit stabilem ``code`` und ``params`` für die UI."""
    return {
        "id": job["id"],
        "state": job["state"],
        "session": job["session"],
        "message": job["message"],
        "code": job.get("code", ""),
        "params": dict(job.get("params") or {}),
    }


def _stop(proc):
    """Beendet den Agenten samt Prozessgruppe, ohne fremde Prozesse zu treffen."""
    pid = getattr(proc, "pid", None)
    if os.name == "posix" and pid:
        try:
            os.killpg(os.getpgid(pid), signal.SIGTERM)
            return
        except (OSError, ProcessLookupError):
            pass
    try:
        proc.terminate()
    except (OSError, ProcessLookupError):
        pass


def _finish(job, state, message, code="", params=None):
    """Setzt Endzustand samt maschinenlesbarem ``code`` und ``params``."""
    with JOBS_LOCK:
        if job["state"] != "running":
            return
        job["state"] = state
        job["message"] = message
        job["code"] = code
        job["params"] = dict(params or {})
        job["ended"] = time.time()


def _capture_session(job, oc_sid):
    with JOBS_LOCK:
        if job["session"] or not oc_sid:
            return
        job["session"] = oc_sid
    try:
        set_opencode_session(job["runtime"], job["chat"], oc_sid)
    except (OSError, ValueError):
        # Ein nicht speicherbarer Verlauf darf den laufenden Auftrag nicht
        # anhalten; die Kennung bleibt für die Dauer des Auftrags sichtbar.
        pass


def _persist(job, text):
    try:
        append_message(job["runtime"], job["chat"], "assistant", text)
    except (OSError, ValueError):
        pass


def _wait(proc):
    wait = getattr(proc, "wait", None)
    if callable(wait):
        try:
            return wait()
        except (OSError, ValueError):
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
    try:
        for line in _lines(proc):
            if job.get("cancelled"):
                break
            for kind, text in event_parts(line):
                if kind == "session":
                    _capture_session(job, text)
                elif kind == "tool":
                    _audit_tool(job, line, text)
                elif kind == "error":
                    _persist(job, text)
                    _audit(job, "error", decision="deny", reason=text)
                elif kind == "text":
                    _persist(job, text)
        code = _wait(proc)
    except (OSError, ValueError, AttributeError) as error:
        _finish(
            job,
            "error",
            "Der Agentenprozess ist fehlgeschlagen: " + str(error),
            code="job.failed",
            params={"detail": str(error)},
        )
        return
    if job.get("cancelled"):
        _finish(job, "cancelled", "Abgebrochen.", code="job.cancelled")
    elif code:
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
            if job["state"] != "running":
                return
        remaining = deadline - time.time()
        if remaining <= 0:
            break
        time.sleep(min(0.2, remaining))
    with JOBS_LOCK:
        if job["state"] != "running":
            return
    _stop(job["proc"])
    _finish(
        job,
        "error",
        "Zeitüberschreitung: Der Agent hat nicht innerhalb von "
        + f"{job['timeout']:g}"
        + " Sekunden geantwortet.",
        code="job.timeout",
        params={"seconds": f"{job['timeout']:g}"},
    )


def _spawn(argv, runtime, popen):
    spawn = popen or subprocess.Popen
    return spawn(
        argv,
        cwd=runtime,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        errors="replace",
        start_new_session=True,
    )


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
    with JOBS_LOCK:
        existing = JOBS.get(sid)
        if existing is not None and existing["state"] == "running":
            raise ValueError("Für diese Chat-Session läuft bereits ein Auftrag.")
    agent_status = agent_view()
    model = str(agent_status.get("model") or "")
    argv = _command(
        vibe_agents.vibe_agent_name(),
        model,
        record.get("opencode_session") or "",
        _capability_hint(runtime) + "\n\n" + str(prompt),
    )
    limit = max(0.05, float(JOB_TIMEOUT if timeout is None else timeout))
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
        "timeout": limit,
        "started": time.time(),
        "ended": 0,
        "proc": None,
    }
    try:
        argv = _assistant_argv(argv, os.fspath(runtime))
        job["proc"] = _spawn(argv, os.fspath(runtime), popen)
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
            JOBS[sid] = job
        return _public(job)
    with JOBS_LOCK:
        existing = JOBS.get(sid)
        if existing is not None and existing["state"] == "running":
            _stop(job["proc"])
            raise ValueError("Für diese Chat-Session läuft bereits ein Auftrag.")
        JOBS[sid] = job
    public = _public(job)
    threading.Thread(target=_monitor, args=(job,), daemon=True).start()
    threading.Thread(target=_watchdog, args=(job,), daemon=True).start()
    return public


def job_view(sid):
    """Öffentlicher Zustand des letzten Auftrags einer Sitzung oder ``None``."""
    with JOBS_LOCK:
        job = JOBS.get(str(sid))
        return _public(job) if job is not None else None


def cancel_job(sid):
    """Bricht den laufenden Auftrag einer Sitzung ab und liefert seine Sicht."""
    with JOBS_LOCK:
        job = JOBS.get(str(sid))
        if job is None:
            return None
        if job["state"] != "running":
            return _public(job)
        job["cancelled"] = True
        proc = job["proc"]
    _stop(proc)
    _finish(job, "cancelled", "Abgebrochen.", code="job.cancelled")
    with JOBS_LOCK:
        return _public(job)
