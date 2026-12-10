#!/usr/bin/env python3
"""Erststart-Assistent: Schrittzustände und Fortschritt (ON-1).

Der Assistent führt in sechs Schritten von der frischen Installation bis zum
ersten Arbeitspaket. Dieses Modul berechnet den tatsächlichen Zustand jedes
Schritts aus der Umgebung und speichert den Fortschritt serverseitig in
``<paths.data>/setup.json``.

Gespeichert werden ausschließlich Schritt-Zustände (``done``/``skipped``),
Zeitstempel, das Seen-Flag und die erkannte OpenCode-Version. Es werden keine
Zugangsdaten, Tokens oder Schlüssel geschrieben. Die Datei trägt eine eigene
SHA-256-Prüfsumme; eine fremde Änderung wird als Konflikt erkannt und nicht
still überschrieben. Das Modul macht keine Netz- und keine Modellaufrufe.
"""

import datetime
import hashlib
import json
import os
import shutil

from vibe import vibe_harness, vibe_paths, vibe_projects, vibe_runs, vibe_storage

STEP_IDS = ("systemcheck", "opencode", "security", "workspace", "project", "package")
STEP_STATES = ("open", "done", "skipped", "error", "waiting")

ACTIONS = ("skip", "reset", "sync", "seen")
PROGRESS_FILE = "setup.json"
SCHEMA = 1

# Erkannte, aber nicht gespeicherte Zustände werden beim nächsten Öffnen neu
# berechnet. Nur diese beiden Zustände gehören in die Fortschrittsdatei.
STORED_STATES = ("done", "skipped")

_FALLBACK_MESSAGES = {
    "open": "Dieser Schritt ist noch offen.",
    "done": "Dieser Schritt ist erledigt.",
    "skipped": "Dieser Schritt ist übersprungen.",
    "error": "Dieser Schritt konnte nicht geprüft werden.",
    "waiting": "Dieser Schritt wartet auf eine externe Aktion.",
}


class SetupError(Exception):
    """Fachlicher Fehler des Assistenten mit stabilem Fehlercode."""

    def __init__(self, code, message):
        super().__init__(message)
        self.code = code
        self.message = message


def progress_path(paths=None):
    """Pfad der Fortschrittsdatei im Datenbereich."""
    resolved = paths or vibe_paths.current()
    return os.path.join(resolved.data, PROGRESS_FILE)


def _now():
    """Aktueller Zeitstempel in ISO-8601 mit Zeitzone."""
    return datetime.datetime.now(datetime.timezone.utc).isoformat()


def _checksum(payload):
    """SHA-256 über die kanonische JSON-Form eines Payloads."""
    canonical = json.dumps(
        payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False
    ).encode("utf-8")
    return "sha256:" + hashlib.sha256(canonical).hexdigest()


def _empty_progress(exists=False, corrupt=False, conflict=False):
    """Leerer Fortschritt; beschädigte oder fremde Dateien bleiben markiert."""
    return {
        "exists": exists,
        "corrupt": corrupt,
        "conflict": conflict,
        "schema": SCHEMA,
        "steps": {},
        "opencode_version": None,
        "seen": False,
        "updated": None,
    }


def _valid_steps(value):
    """Übernimmt nur bekannte Schritte in einem speicherbaren Zustand."""
    steps = {}
    if not isinstance(value, dict):
        return steps
    for step_id in STEP_IDS:
        entry = value.get(step_id)
        if not isinstance(entry, dict):
            continue
        state = entry.get("state")
        if state not in STORED_STATES:
            continue
        updated = entry.get("updated")
        steps[step_id] = {
            "state": state,
            "updated": updated if isinstance(updated, str) else None,
        }
    return steps


def load_progress(paths=None):
    """Liest den Fortschritt; fehlende oder beschädigte Dateien sind leer.

    Eine gültige Datei trägt ``checksum`` über alle übrigen Felder. Fehlt die
    Prüfsumme oder passt sie nicht, wird die Datei als fremd verändert
    markiert (``conflict=True``) und ihre Schritte werden ignoriert.
    """
    target = progress_path(paths)
    # Der Datenordner ist die Ablage des Fortschritts. Fehlt er, wird er hier
    # angelegt, damit ein fehlender Fortschritt als leer gilt und ein späterer
    # Schreibvorgang nicht an einem fehlenden Ordner scheitert.
    try:
        os.makedirs(os.path.dirname(target), exist_ok=True)
    except OSError:
        pass
    try:
        with open(target, encoding="utf-8") as handle:
            text = handle.read()
    except FileNotFoundError:
        return _empty_progress()
    except OSError:
        return _empty_progress(exists=True, corrupt=True)
    try:
        data = json.loads(text)
    except (UnicodeDecodeError, json.JSONDecodeError):
        return _empty_progress(exists=True, corrupt=True)
    if not isinstance(data, dict):
        return _empty_progress(exists=True, corrupt=True)
    body = {key: value for key, value in data.items() if key != "checksum"}
    stored_checksum = data.get("checksum")
    if not isinstance(stored_checksum, str) or stored_checksum != _checksum(body):
        return _empty_progress(exists=True, conflict=True)
    version = body.get("opencode_version")
    return {
        "exists": True,
        "corrupt": False,
        "conflict": False,
        "schema": body.get("schema", SCHEMA),
        "steps": _valid_steps(body.get("steps")),
        "opencode_version": version if isinstance(version, str) else None,
        "seen": bool(body.get("seen")),
        "updated": body.get("updated") if isinstance(body.get("updated"), str) else None,
    }


def _payload(steps, version, seen, updated):
    """Baut den zu speichernden Payload samt eigener Prüfsumme."""
    body = {
        "schema": SCHEMA,
        "steps": steps,
        "opencode_version": version if isinstance(version, str) else None,
        "seen": bool(seen),
        "updated": updated,
    }
    return {**body, "checksum": _checksum(body)}


def _write_progress(paths, steps, version, seen):
    """Schreibt den Fortschritt atomar mit Prüfsumme und Rechten 0600."""
    target = progress_path(paths)
    payload = _payload(steps, version, seen, _now())
    text = json.dumps(payload, indent=1, ensure_ascii=False, sort_keys=True) + "\n"
    digest = vibe_storage.file_digest(target)
    expected = digest if digest is not None else vibe_storage.MISSING
    try:
        vibe_storage.write_text(target, text, expected=expected, mode=0o600)
    except vibe_storage.ConcurrentChangeError as error:
        raise SetupError(
            "progress_conflict",
            "Der Einrichtungsfortschritt wurde außerhalb von Vibe verändert: " + str(error),
        ) from error


# ---------- Standarderkennung je Schritt ----------
def _systemcheck_probe(_paths):
    required = ("python3", "git", "tmux", "curl")
    missing = [name for name in required if shutil.which(name) is None]
    if missing:
        tools = ", ".join(missing)
        return {
            "state": "error",
            "code": "systemcheck_missing",
            "params": {"tools": tools},
            "message": f"Fehlende Werkzeuge: {tools}.",
            "hint": "Installiere die fehlenden Werkzeuge und prüfe erneut.",
        }
    return {
        "state": "done",
        "code": "systemcheck_ok",
        "params": {},
        "message": "Alle benötigten Werkzeuge sind vorhanden.",
        "hint": "",
    }


def _opencode_probe(paths):
    result = vibe_harness.probe("opencode", state_dir=paths.state)
    status = result.get("status")
    message = str(result.get("message") or "")
    if status == "ready":
        version = str(result.get("version") or "")
        return {
            "state": "done",
            "code": "opencode_ready",
            "params": {"version": version} if version else {},
            "message": message,
            "hint": "",
        }
    if status == "unknown":
        return {
            "state": "done",
            "code": "opencode_unknown_version",
            "params": {},
            "message": message,
            "hint": "",
        }
    if status == "missing":
        return {
            "state": "waiting",
            "code": "opencode_missing",
            "params": {},
            "message": message,
            "hint": "Installiere OpenCode und prüfe diesen Schritt erneut.",
        }
    return {
        "state": "error",
        "code": "opencode_error",
        "params": {"message": message},
        "message": message,
        "hint": "OpenCode konnte nicht geprüft werden.",
    }


def _security_probe(_paths):
    if shutil.which("bwrap"):
        return {
            "state": "done",
            "code": "security_ok",
            "params": {},
            "message": "Die Sandbox (bubblewrap) ist verfügbar.",
            "hint": "",
        }
    return {
        "state": "waiting",
        "code": "security_missing",
        "params": {},
        "message": "Die Sandbox (bubblewrap) ist nicht installiert.",
        "hint": "Installiere bubblewrap, damit Agenten in der Sandbox laufen.",
    }


def _workspace_probe(_paths):
    if vibe_projects.conf_extra():
        return {
            "state": "done",
            "code": "workspace_ok",
            "params": {},
            "message": "Ein Entwicklungsordner ist eingebunden.",
            "hint": "",
        }
    return {
        "state": "open",
        "code": "workspace_missing",
        "params": {},
        "message": "Noch kein zusätzlicher Entwicklungsordner eingebunden.",
        "hint": "Binde den Ordner mit deinen Projekten ein.",
    }


def _project_probe(_paths):
    count = len(vibe_projects.projects())
    if count:
        return {
            "state": "done",
            "code": "project_ok",
            "params": {"count": count},
            "message": f"{count} Projekt(e) gefunden.",
            "hint": "",
        }
    return {
        "state": "open",
        "code": "project_missing",
        "params": {},
        "message": "Noch kein Projekt vorhanden.",
        "hint": "Lege ein Projekt an oder öffne ein vorhandenes.",
    }


def _package_probe(paths):
    if vibe_runs.RunRegistry(paths.runtime).all():
        return {
            "state": "done",
            "code": "package_ok",
            "params": {},
            "message": "Mindestens ein Arbeitspaket ist vorhanden.",
            "hint": "",
        }
    return {
        "state": "open",
        "code": "package_missing",
        "params": {},
        "message": "Noch kein Arbeitspaket gestartet.",
        "hint": "Starte das erste Arbeitspaket.",
    }


_DEFAULT_PROBES = {
    "systemcheck": _systemcheck_probe,
    "opencode": _opencode_probe,
    "security": _security_probe,
    "workspace": _workspace_probe,
    "project": _project_probe,
    "package": _package_probe,
}


def _normalize_detection(step_id, raw):
    """Formt ein Probe-Ergebnis in die feste Rückgabeform."""
    if not isinstance(raw, dict):
        raise ValueError("Probe lieferte kein Objekt")
    state = raw.get("state")
    if state not in STEP_STATES:
        raise ValueError("Probe lieferte unbekannten Zustand: " + repr(state))
    params = raw.get("params")
    params = dict(params) if isinstance(params, dict) else {}
    return {
        "state": state,
        "code": str(raw.get("code") or (step_id + "_" + state)),
        "params": params,
        "message": str(raw.get("message") or ""),
        "hint": str(raw.get("hint") or ""),
    }


def _collect_detection(paths, probes=None):
    """Führt je Schritt den Probe aus; Fehler werden zu einem Schrittfehler."""
    detection = {}
    for step_id in STEP_IDS:
        probe = (probes or {}).get(step_id) or _DEFAULT_PROBES[step_id]
        try:
            detection[step_id] = _normalize_detection(step_id, probe(paths))
        except Exception as error:  # pylint: disable=broad-exception-caught
            detection[step_id] = {
                "state": "error",
                "code": step_id + "_error",
                "params": {"message": str(error)},
                "message": "Prüfung fehlgeschlagen: " + str(error),
                "hint": "",
            }
    return detection


def _detected_version(detection):
    """Erkannte OpenCode-Version, sofern der Schritt erledigt ist."""
    entry = detection["opencode"]
    if entry["state"] != "done":
        return None
    version = entry["params"].get("version")
    return version if isinstance(version, str) and version else None


def _render_state(progress, detection):
    """Setzt gespeicherten Fortschritt und aktuelle Erkennung zusammen."""
    steps = []
    done = 0
    for step_id in STEP_IDS:
        detected = detection[step_id]
        stored = progress["steps"].get(step_id)
        if detected["state"] == "done":
            state = "done"
            code = detected["code"]
            params = dict(detected["params"])
            message = detected["message"]
            hint = detected["hint"]
        elif stored and stored["state"] == "skipped":
            state = "skipped"
            code = step_id + "_skipped"
            params = {}
            message = "Dieser Schritt ist übersprungen."
            hint = ""
        else:
            state = detected["state"]
            code = detected["code"]
            params = dict(detected["params"])
            message = detected["message"]
            hint = detected["hint"]
        if state == "done":
            done += 1
        steps.append(
            {
                "id": step_id,
                "state": state,
                "code": code,
                "params": params,
                "message": message or _FALLBACK_MESSAGES.get(state, ""),
                "hint": hint,
                "updated": stored["updated"] if stored else None,
            }
        )
    version = _detected_version(detection) or progress.get("opencode_version")
    exists = bool(progress.get("exists"))
    return {
        "ok": True,
        "saved": exists,
        "seen": bool(progress.get("seen")),
        "first_run": not exists and detection["project"]["state"] != "done",
        "conflict": bool(progress.get("conflict")),
        "done": done,
        "total": len(STEP_IDS),
        "opencode_version": version,
        "steps": steps,
    }


def state(paths=None, probes=None):
    """Berechnet den Zustand aller Schritte, ohne die Datei zu verändern."""
    resolved = paths or vibe_paths.current()
    progress = load_progress(resolved)
    detection = _collect_detection(resolved, probes)
    return _render_state(progress, detection)


def _append_or_update(steps, step_id, value, now):
    """Setzt einen gespeicherten Schritt; ein vorhandener Zeitstempel bleibt."""
    existing = steps.get(step_id)
    if existing and existing.get("state") == value:
        steps[step_id] = {
            "state": value,
            "updated": existing.get("updated") or now,
        }
    else:
        steps[step_id] = {"state": value, "updated": now}


def update(action, step=None, paths=None, probes=None):
    """Überspringt, setzt zurück, synchronisiert oder markiert als gesehen."""
    if action not in ACTIONS:
        raise SetupError("unknown_action", f"Unbekannte Aktion: {action}")
    if action == "skip" and step not in STEP_IDS:
        raise SetupError("unknown_step", f"Unbekannter Schritt: {step}")
    if step is not None and step not in STEP_IDS:
        raise SetupError("unknown_step", f"Unbekannter Schritt: {step}")

    resolved = paths or vibe_paths.current()
    progress = load_progress(resolved)
    if progress["conflict"] and action != "reset":
        raise SetupError(
            "progress_conflict",
            "Der Einrichtungsfortschritt wurde außerhalb von Vibe verändert. "
            "Setze die Einrichtung zurück, um fortzufahren.",
        )

    detection = _collect_detection(resolved, probes)
    steps = {key: dict(value) for key, value in progress["steps"].items()}
    version = progress.get("opencode_version")
    seen = bool(progress.get("seen"))
    now = _now()

    if action == "skip":
        _append_or_update(
            steps,
            step,
            "done" if detection[step]["state"] == "done" else "skipped",
            now,
        )
    elif action == "reset":
        if step is None:
            steps = {}
            seen = False
            version = None
        else:
            steps.pop(step, None)
            if step == "opencode":
                version = None
    elif action == "sync":
        for step_id in STEP_IDS:
            if detection[step_id]["state"] == "done":
                _append_or_update(steps, step_id, "done", now)
        detected = _detected_version(detection)
        if detected:
            version = detected
    else:  # seen
        seen = True

    _write_progress(resolved, steps, version, seen)
    updated = load_progress(resolved)
    return _render_state(updated, detection)
