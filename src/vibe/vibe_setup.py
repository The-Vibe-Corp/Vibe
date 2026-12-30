#!/usr/bin/env python3
"""Erststart-Assistent: Schrittzustände und Fortschritt (ON-1).

Der Assistent führt in fünf Pflichtschritten von der frischen Installation bis
zur Einrichtung und schließt mit dem Abschlussschritt ``finish`` ab, der die
optionalen nächsten Schritte bündelt. Dieses Modul berechnet den tatsächlichen
Zustand jedes Schritts aus der Umgebung und speichert den Fortschritt
serverseitig in ``<paths.data>/setup.json``.

Gespeichert werden ausschließlich Schritt-Zustände (``done``/``skipped``),
Zeitstempel, das Seen-Flag, die erkannte OpenCode-Version, seit GH-297 die
Zustände der Übergangskarten (``waiting``/``skipped``) und seit GH-455 der
Vermerk des Projektleitfadens (``open``/``saved``/``skipped``). Es werden keine
Zugangsdaten, Tokens oder Schlüssel geschrieben. Die Datei trägt eine eigene
SHA-256-Prüfsumme; eine fremde Änderung wird als Konflikt erkannt und nicht
still überschrieben. Das Modul macht keine Netz- und keine Modellaufrufe.
"""

import datetime
import hashlib
import json
import os

from vibe import (
    vibe_guides,
    vibe_harness,
    vibe_paths,
    vibe_projects,
    vibe_runs,
    vibe_storage,
    vibe_tickets,
)

# GH-339: Der Vibe-Agent ist ein eigener Pflichtschritt zwischen OpenCode und
# der Sicherheit. GH-341: ``finish`` ist der Abschlussschritt; Projekt und
# Arbeitspaket sind keine eigenen Schritte mehr, bleiben aber als interne
# Probes erhalten.
STEP_IDS = ("systemcheck", "opencode", "vibe_agent", "security", "workspace", "finish")
STEP_STATES = ("open", "done", "skipped", "error", "waiting")
REQUIRED_STEP_IDS = STEP_IDS[:-1]
FINISH_READY_MESSAGE = "Die Pflichtschritte sind erledigt. Die nächsten Schritte sind optional."

ACTIONS = ("skip", "reset", "sync", "seen")
# GH-297: Übergangskarten teilen sich den gespeicherten Fortschritt.
CARD_IDS = vibe_guides.GUIDES
CARD_ACTIONS = ("wait", "skip", "resume", "reset")
CARD_STATES = ("waiting", "skipped")
PROJECT_GUIDE_STATES = ("open", "saved", "skipped")
PROGRESS_FILE = "setup.json"
SCHEMA = 2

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
    """Pfad der Fortschrittsdatei im Datenbereich; der Ordner wird angelegt."""
    resolved = paths or vibe_paths.current()
    target = os.path.join(resolved.data, PROGRESS_FILE)
    try:
        os.makedirs(os.path.dirname(target), exist_ok=True)
    except OSError:
        pass
    return target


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
        "sandbox_consent": None,
        "cards": {},
        "project_guide": None,
    }


def _valid_cards(value):
    """Übernimmt nur bekannte Karten in einem speicherbaren Zustand."""
    cards = {}
    if not isinstance(value, dict):
        return cards
    for guide_id in CARD_IDS:
        entry = value.get(guide_id)
        if not isinstance(entry, dict):
            continue
        state = entry.get("state")
        if state not in CARD_STATES:
            continue
        updated = entry.get("updated")
        cards[guide_id] = {
            "state": state,
            "updated": updated if isinstance(updated, str) else None,
        }
    return cards


def _valid_project_guide(value):
    """Übernimmt nur einen gültigen Vermerk des Projektleitfadens."""
    if not isinstance(value, dict):
        return None
    name = value.get("name")
    state = value.get("state")
    if not isinstance(name, str) or not name.strip():
        return None
    if state not in PROJECT_GUIDE_STATES:
        return None
    updated = value.get("updated")
    return {
        "name": name,
        "state": state,
        "updated": updated if isinstance(updated, str) else None,
    }


def _valid_consent(value):
    """Übernimmt nur eine Zustimmung mit nicht leerem ISO-Zeitstempel."""
    if not isinstance(value, dict):
        return None
    at = value.get("at")
    if not isinstance(at, str) or not at.strip():
        return None
    return {"at": at}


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
        "sandbox_consent": _valid_consent(body.get("sandbox_consent")),
        "cards": _valid_cards(body.get("cards")),
        "project_guide": _valid_project_guide(body.get("project_guide")),
    }


def _payload(steps, version, seen, updated, consent=None, cards=None,
             project_guide=None):
    """Baut den zu speichernden Payload samt eigener Prüfsumme."""
    body = {
        "schema": SCHEMA,
        "steps": steps,
        "opencode_version": version if isinstance(version, str) else None,
        "seen": bool(seen),
        "updated": updated,
        "sandbox_consent": _valid_consent(consent),
        "cards": _valid_cards(cards),
        "project_guide": _valid_project_guide(project_guide),
    }
    return {**body, "checksum": _checksum(body)}


def _write_progress(paths, steps, version, seen, consent=None, cards=None,
                    project_guide=None):
    """Schreibt den Fortschritt atomar mit Prüfsumme und Rechten 0600."""
    target = progress_path(paths)
    payload = _payload(
        steps, version, seen, _now(), consent, cards, project_guide
    )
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
    from vibe import vibe_cli  # noqa: PLC0415 - Doctor zieht die CLI, kein Zyklus beim Import

    # GH-369: Im Dashboard-Prozess zwischengespeicherter Importstatus und PATH
    # würden Nachinstallationen verschweigen. ``doctor_fresh`` prüft deshalb in
    # einer frischen Login-Shell; ohne dieses Ergebnis bleibt der Zustand
    # sichtbar ungeprüft, statt einen Neustart zu verschweigen.
    result = vibe_cli.doctor_fresh()
    entries = result.get("entries") or []
    fresh = bool(result.get("fresh"))
    missing = [
        entry for entry in entries if entry.get("group") == "required" and not entry.get("ok")
    ]
    if missing:
        keys = [str(entry.get("key") or "") for entry in missing]
        tools = ", ".join(keys)
        if fresh:
            return {
                "state": "error",
                "code": "systemcheck_missing",
                "params": {"count": len(keys), "keys": keys, "tools": tools},
                "message": f"Fehlende Prüfungen: {tools}.",
                "hint": "Behebe die markierten Punkte und prüfe erneut.",
            }
        return {
            "state": "error",
            "code": "systemcheck_restart",
            "params": {"count": len(keys), "keys": keys, "tools": tools},
            "message": f"Fehlende Prüfungen: {tools}; die Neuprüfung im Dashboard war nicht möglich.",
            "hint": "Starte das Dashboard neu (vibe ui stop und vibe ui start) und prüfe erneut.",
        }
    return {
        "state": "done",
        "code": "systemcheck_ok",
        "params": {},
        "message": "Alle benötigten Prüfungen sind erfüllt.",
        "hint": "",
    }


def _opencode_access_connected(paths):
    """Ob OpenCode einen nutzbaren Zugang meldet (GH-492)."""
    from vibe import vibe_setup_opencode  # noqa: PLC0415 - Zyklus vermeiden

    try:
        connected = vibe_setup_opencode.access_connected(paths)
    except Exception:  # pylint: disable=broad-exception-caught
        return False
    return connected is True


def _opencode_probe(paths):
    result = vibe_harness.probe("opencode", state_dir=paths.state)
    status = result.get("status")
    message = str(result.get("message") or "")
    if status == "ready":
        version = str(result.get("version") or "")
        if not _opencode_access_connected(paths):
            return {
                "state": "open",
                "code": "opencode_access_missing",
                "params": {"version": version} if version else {},
                "message": "OpenCode ist installiert, aber noch kein Modellanbieter verbunden.",
                "hint": "Verbinde im OpenCode-Schritt einen Anbieter oder wähle ein nutzbares Free-Modell.",
            }
        return {
            "state": "done",
            "code": "opencode_ready",
            "params": {"version": version} if version else {},
            "message": message,
            "hint": "",
        }
    if status == "unknown":
        if not _opencode_access_connected(paths):
            return {
                "state": "open",
                "code": "opencode_access_missing",
                "params": {},
                "message": "OpenCode ist installiert, aber noch kein Modellanbieter verbunden.",
                "hint": "Verbinde im OpenCode-Schritt einen Anbieter oder wähle ein nutzbares Free-Modell.",
            }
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


def _vibe_agent_probe(paths):
    """GH-339: Read-only Status von Rolle und Modell des Vibe-Agenten."""
    from vibe import vibe_setup_vibe_agent  # noqa: PLC0415 - Zyklus vermeiden

    status = vibe_setup_vibe_agent.status(paths)
    if status["configured"]:
        return {
            "state": "done",
            "code": "vibe_agent_ready",
            "params": {"name": status["name"], "model": status["model"]},
            "message": "Der Vibe-Agent ist eingerichtet.",
            "hint": "",
        }
    if status["name"]:
        return {
            "state": "open",
            "code": "vibe_agent_model_missing",
            "params": {"name": status["name"]},
            "message": "Dem Vibe-Agenten fehlt noch ein Modell.",
            "hint": "Wähle im Vibe-Agent-Schritt ein Modell.",
        }
    return {
        "state": "open",
        "code": "vibe_agent_missing",
        "params": {},
        "message": "Noch kein Vibe-Agent eingerichtet.",
        "hint": "Lege im Vibe-Agent-Schritt den zentralen Agenten an.",
    }


def _security_probe(paths):
    from vibe import vibe_permissions, vibe_sandbox  # noqa: PLC0415 - Zyklus vermeiden

    platform = vibe_sandbox.platform_state()
    consent = load_progress(paths).get("sandbox_consent")
    given = bool(consent)
    params = {"state": platform["state"], "available": platform["available"]}
    if not platform["available"]:
        if given:
            return {
                "state": "done",
                "code": "security_unavailable_acknowledged",
                "params": params,
                "message": "Sandbox nicht verfügbar: Agenten laufen ohne Schreibgrenze; die Zustimmung ist gespeichert.",
                "hint": "",
            }
        return {
            "state": "waiting",
            "code": "security_no_sandbox",
            "params": params,
            "message": "Auf diesem System ist keine Sandbox verfügbar.",
            "hint": "Die Sandbox braucht das Paket bubblewrap und Adminrechte (sudo). Lass bubblewrap von einer Administratorin, einem Administrator oder eurer IT installieren oder bestätige den Betrieb ohne Sandbox.",
        }
    names = vibe_projects.projects()
    enabled = []
    for name in names:
        try:
            if vibe_permissions.sandbox_status(name).get("enabled"):
                enabled.append(name)
        except (OSError, ValueError):
            continue
    if enabled:
        return {
            "state": "done",
            "code": "security_ok",
            "params": {**params, "projects": enabled},
            "message": "Die Sandbox ist für mindestens ein Projekt eingeschaltet.",
            "hint": "",
        }
    if given:
        return {
            "state": "done",
            "code": "security_acknowledged",
            "params": params,
            "message": "Agenten laufen ohne Sandbox; die Zustimmung ist gespeichert.",
            "hint": "",
        }
    if not names:
        return {
            "state": "waiting",
            "code": "security_no_project",
            "params": params,
            "message": "Noch kein Projekt vorhanden.",
            "hint": "Lege ein Projekt an und schalte die Sandbox ein.",
        }
    return {
        "state": "waiting",
        "code": "security_off",
        "params": params,
        "message": "Die Sandbox ist ausgeschaltet.",
        "hint": "Schalte die Sandbox ein oder bestätige den Betrieb ohne Sandbox.",
    }


def _workspace_probe(_paths):
    # Nach einer Promotion steht der Standard in ``workspace`` und es gibt
    # keinen Zusatz-Root mehr; ein gesetzter Override zählt deshalb ebenfalls.
    if vibe_projects.conf_extra(_paths) or vibe_projects.workspace_override(_paths):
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
    count = 0
    for project in vibe_projects.project_map().values():
        try:
            tickets = vibe_tickets.load(project)
        except (ValueError, OSError, vibe_storage.StorageError):
            continue
        count += sum(1 for record in tickets if record.get("state") != "draft")
    if count:
        return {
            "state": "done",
            "code": "package_ok",
            "params": {"count": count},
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


def _finish_probe(_paths):
    # GH-341: ``finish`` wird aus den Pflichtschritten abgeleitet; der
    # Probe selbst bleibt offen, damit eine gespeicherte Auswahl respektiert
    # und der Abschluss nur nach oben korrigiert wird.
    return {
        "state": "open",
        "code": "finish_open",
        "params": {},
        "message": "Die Pflichtschritte sind noch nicht abgeschlossen.",
        "hint": "",
    }


_DEFAULT_PROBES = {
    "systemcheck": _systemcheck_probe,
    "opencode": _opencode_probe,
    "vibe_agent": _vibe_agent_probe,
    "security": _security_probe,
    "workspace": _workspace_probe,
    "finish": _finish_probe,
    "project": _project_probe,
    "package": _package_probe,
}


def _probe_ids(probes):
    """Schritte plus internes Projekt-Probe; ein Paket-Probe nur auf Anfrage."""
    ids = list(STEP_IDS) + ["project"]
    if probes and isinstance(probes, dict) and "package" in probes:
        ids.append("package")
    return ids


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
    for step_id in _probe_ids(probes):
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
    """Erkannte OpenCode-Version, auch solange der Zugang noch fehlt."""
    entry = detection["opencode"]
    version = entry["params"].get("version")
    return version if isinstance(version, str) and version else None


def _stored_detection(progress):
    """Detection aus dem gespeicherten Fortschritt, ohne Probes zu starten."""
    detection = {}
    for step_id in _probe_ids(None):
        stored = progress["steps"].get(step_id)
        state = stored["state"] if stored else "open"
        detection[step_id] = {
            "state": state,
            "code": step_id + "_" + state,
            "params": {},
            "message": "",
            "hint": "",
        }
    return detection


def _render_state(progress, detection):
    """Setzt gespeicherten Fortschritt und aktuelle Erkennung zusammen."""
    if detection is None:
        detection = _stored_detection(progress)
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
    # GH-341: ``finish`` wird aus den vier Pflichtschritten abgeleitet. Nur ein
    # offener Abschluss wird angehoben; ein gespeicherter Sprung oder ein
    # injizierter Nicht-Offen-Zustand bleibt erhalten.
    finish = steps[-1]
    if finish["id"] == "finish" and finish["state"] == "open":
        required = [entry for entry in steps if entry["id"] in REQUIRED_STEP_IDS]
        if required and all(entry["state"] in ("done", "skipped") for entry in required):
            finish["state"] = "done"
            finish["code"] = "finish_ready"
            finish["params"] = {}
            finish["message"] = FINISH_READY_MESSAGE
            finish["hint"] = ""
            done += 1
    return {
        "ok": True,
        "saved": exists,
        "seen": bool(progress.get("seen")),
        "first_run": not exists and detection["project"]["state"] != "done",
        "conflict": bool(progress.get("conflict")),
        "done": done,
        "total": len(STEP_IDS),
        "opencode_version": version,
        "sandbox_consent": progress.get("sandbox_consent"),
        "cards": dict(progress.get("cards") or {}),
        "project_guide": progress.get("project_guide"),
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

    detection = None
    steps = {key: dict(value) for key, value in progress["steps"].items()}
    version = progress.get("opencode_version")
    seen = bool(progress.get("seen"))
    consent = progress.get("sandbox_consent")
    cards = dict(progress.get("cards") or {})
    project_guide = progress.get("project_guide")
    now = _now()

    if action == "skip":
        # ``seen`` und ``reset`` brauchen keine Detection; nur ``skip`` und
        # ``sync`` werten sie aus (inklusive frischem Systemcheck-Lauf).
        detection = _collect_detection(resolved, probes)
    elif action == "reset":
        if step is None:
            steps = {}
            seen = False
            version = None
            consent = None
            project_guide = None
        else:
            steps.pop(step, None)
            if step == "opencode":
                version = None
    elif action == "sync":
        detection = _collect_detection(resolved, probes)

    # Ein paralleler Schreibvorgang (z. B. „später fortsetzen“, während
    # ein Sync noch Probes ausführt) darf durch den älteren Stand nicht
    # überschrieben werden. Vor dem Schreiben wird deshalb der aktuelle
    # Stand übernommen; die Änderungen dieses Actions gelten danach
    # weiterhin.
    latest = load_progress(resolved)
    if action != "reset" and latest["conflict"]:
        raise SetupError(
            "progress_conflict",
            "Der Einrichtungsfortschritt wurde außerhalb von Vibe verändert. "
            "Setze die Einrichtung zurück, um fortzufahren.",
        )
    cards = dict(latest.get("cards") or {})
    if action != "reset":
        steps = {key: dict(value) for key, value in latest["steps"].items()}
        version = latest.get("opencode_version")
        seen = bool(latest.get("seen"))
        consent = latest.get("sandbox_consent")
        project_guide = latest.get("project_guide")

    # Die Änderungen dieses Actions gelten auch nach der Übernahme des
    # aktuellen Stands (Schritte, Version, seen, consent).
    if action == "skip":
        _append_or_update(
            steps,
            step,
            "done" if detection[step]["state"] == "done" else "skipped",
            now,
        )
    elif action == "sync":
        for step_id in STEP_IDS:
            if detection[step_id]["state"] == "done":
                _append_or_update(steps, step_id, "done", now)
        detected = _detected_version(detection)
        if detected:
            version = detected
    elif action == "seen":
        seen = True

    _write_progress(
        resolved, steps, version, seen, consent, cards, project_guide
    )
    updated = load_progress(resolved)
    return _render_state(updated, detection)


def set_sandbox_consent(given, paths=None):
    """Speichert oder widerruft die Sandbox-Zustimmung atomar mit Zeitstempel."""
    resolved = paths or vibe_paths.current()
    progress = load_progress(resolved)
    if progress["conflict"]:
        raise SetupError(
            "progress_conflict",
            "Der Einrichtungsfortschritt wurde außerhalb von Vibe verändert. "
            "Setze die Einrichtung zurück, um fortzufahren.",
        )
    consent = {"at": _now()} if given else None
    _write_progress(
        resolved,
        progress["steps"],
        progress.get("opencode_version"),
        bool(progress.get("seen")),
        consent,
        progress.get("cards"),
        progress.get("project_guide"),
    )
    return {"ok": True, "sandbox_consent": consent}


def set_sandbox_all(enabled, paths=None):
    """Schaltet die Sandbox für alle vorbereiteten Projekte und merkt den Standard (GH-337).

    Nur ein echter Boolean ist erlaubt. Ohne verfügbare Sandbox ist das
    Einschalten gesperrt, Ausschalten bleibt möglich. Demo-Projekte und
    Projekte ohne ``.vibe/project.env`` werden übersprungen, Fehler einzelner
    Projekte brechen den Lauf nicht ab. Der gespeicherte Standard
    ``sandbox_default`` steuert, ob neue Projekte später mit ``SANDBOX=off``
    vorbereitet werden.
    """
    if not isinstance(enabled, bool):
        raise SetupError(
            "invalid_request",
            "Der Sandbox-Schalter braucht den Wert true oder false.",
        )
    from vibe import (  # noqa: PLC0415 - Zyklus vermeiden
        vibe_demo,
        vibe_permissions,
        vibe_sandbox,
        vibe_settings,
    )

    resolved = paths or vibe_paths.current()
    if enabled and not vibe_sandbox.platform_state().get("available"):
        raise SetupError(
            "sandbox_unavailable",
            "Auf diesem System ist keine Sandbox verfügbar.",
        )

    applied, skipped, failed = [], [], []
    for name in vibe_projects.projects():
        try:
            path = vibe_projects.ppath(name)
        except (OSError, SystemExit):
            skipped.append(name)
            continue
        if vibe_demo.is_demo_path(path):
            skipped.append(name)
            continue
        if not os.path.isfile(os.path.join(path, ".vibe", "project.env")):
            skipped.append(name)
            continue
        try:
            vibe_permissions.sandbox_set(name, enabled)
        except (OSError, ValueError):
            failed.append(name)
        else:
            applied.append(name)

    vibe_settings.update(resolved.state, {"sandbox_default": enabled})
    if enabled:
        message = f"Sandbox für {len(applied)} Projekt(e) eingeschaltet."
    else:
        message = f"Sandbox für {len(applied)} Projekt(e) ausgeschaltet."
    if failed:
        message += f" {len(failed)} Projekt(e) konnten nicht geändert werden."
    return {
        "applied": applied,
        "skipped": skipped,
        "failed": failed,
        "message": message,
    }


def set_project_guide(name, state_value, paths=None):
    """Vermerkt den zuletzt angelegten Projektleitfaden (GH-455).

    Nur bekannte Zustände und ein nicht leerer Projektname sind erlaubt. Ein
    fremd veränderter Fortschritt wird nicht überschrieben.
    """
    if not isinstance(name, str) or not name.strip():
        raise SetupError(
            "invalid_request", "Der Projektname für den Leitfaden fehlt."
        )
    if state_value not in PROJECT_GUIDE_STATES:
        raise SetupError(
            "invalid_request",
            f"Unbekannter Leitfadenzustand: {state_value}",
        )
    resolved = paths or vibe_paths.current()
    progress = load_progress(resolved)
    if progress["conflict"]:
        raise SetupError(
            "progress_conflict",
            "Der Einrichtungsfortschritt wurde außerhalb von Vibe verändert. "
            "Setze die Einrichtung zurück, um fortzufahren.",
        )
    guide = {"name": name, "state": state_value, "updated": _now()}
    _write_progress(
        resolved,
        progress["steps"],
        progress.get("opencode_version"),
        bool(progress.get("seen")),
        progress.get("sandbox_consent"),
        progress.get("cards"),
        guide,
    )
    return guide


def set_card(guide_id, action, paths=None):
    """Speichert den Zustand einer Übergangskarte atomar (GH-297).

    ``wait``/``skip`` legen ``waiting``/``skipped`` ab, ``resume`` entfernt
    genau diese Karte und ``reset`` entfernt eine Karte oder alle. Eine fremd
    veränderte Fortschrittsdatei wird nicht überschrieben.
    """
    if action not in CARD_ACTIONS:
        raise SetupError("unknown_action", f"Unbekannte Kartenaktion: {action}")
    if guide_id is not None and guide_id not in CARD_IDS:
        raise SetupError("unknown_guide", f"Unbekannte Übergangskarte: {guide_id}")
    if guide_id is None and action != "reset":
        raise SetupError("unknown_guide", "Für diese Aktion fehlt die Übergangskarte")

    resolved = paths or vibe_paths.current()
    progress = load_progress(resolved)
    if progress["conflict"]:
        raise SetupError(
            "progress_conflict",
            "Der Einrichtungsfortschritt wurde außerhalb von Vibe verändert. "
            "Setze die Einrichtung zurück, um fortzufahren.",
        )

    cards = dict(progress.get("cards") or {})
    if action == "wait":
        cards[guide_id] = {"state": "waiting", "updated": _now()}
    elif action == "skip":
        cards[guide_id] = {"state": "skipped", "updated": _now()}
    elif action == "resume":
        cards.pop(guide_id, None)
    elif guide_id is None:
        cards = {}
    else:
        cards.pop(guide_id, None)

    _write_progress(
        resolved,
        progress["steps"],
        progress.get("opencode_version"),
        bool(progress.get("seen")),
        progress.get("sandbox_consent"),
        cards,
        progress.get("project_guide"),
    )
    return {"ok": True, "cards": cards}
