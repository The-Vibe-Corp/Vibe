#!/usr/bin/env python3
"""Fortschritts- und Zustandsverwaltung des Erststart-Assistenten.

Dieses Modul kapselt die persistente Ablage in ``<paths.data>/setup.json``:
Schritt-IDs, Übergangskarten- und Projektleitfadenzustände, das Lesen mit
SHA-256-Prüfsumme sowie das atomare Schreiben. Es importiert ausschließlich
niedrigere Module, damit sowohl ``vibe_setup`` als auch ``vibe_projects`` den
Fortschritt lesen können, ohne einen Importzyklus zu schließen.

Gespeichert werden ausschließlich Schritt-Zustände (``done``/``skipped``),
Zeitstempel, das Seen-Flag, die erkannte OpenCode-Version, die Zustände der
Übergangskarten (``waiting``/``skipped``) und der Vermerk des Projektleitfadens
(``open``/``saved``/``skipped``). Es werden keine Zugangsdaten, Tokens oder
Schlüssel geschrieben. Das Modul macht keine Netz- und keine Modellaufrufe.
"""

import datetime
import hashlib
import json
import os

from vibe import vibe_guides, vibe_paths, vibe_storage

# GH-339: Der Vibe-Agent ist ein eigener Pflichtschritt zwischen OpenCode und
# der Sicherheit. GH-341: ``finish`` ist der Abschlussschritt; Projekt und
# Arbeitspaket sind keine eigenen Schritte mehr, bleiben aber als interne
# Probes erhalten.
STEP_IDS = ("systemcheck", "opencode", "vibe_agent", "security", "workspace", "finish")

# GH-297: Übergangskarten teilen sich den gespeicherten Fortschritt.
CARD_IDS = vibe_guides.GUIDES
CARD_STATES = ("waiting", "skipped")
PROJECT_GUIDE_STATES = ("open", "saved", "skipped")
PROGRESS_FILE = "setup.json"
SCHEMA = 2

# Erkannte, aber nicht gespeicherte Zustände werden beim nächsten Öffnen neu
# berechnet. Nur diese beiden Zustände gehören in die Fortschrittsdatei.
STORED_STATES = ("done", "skipped")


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


def _payload(steps, version, seen, updated, consent=None, cards=None, project_guide=None):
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


def _write_progress(paths, steps, version, seen, consent=None, cards=None, project_guide=None):
    """Schreibt den Fortschritt atomar mit Prüfsumme und Rechten 0600."""
    target = progress_path(paths)
    payload = _payload(steps, version, seen, _now(), consent, cards, project_guide)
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
