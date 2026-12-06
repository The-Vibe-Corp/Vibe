"""Projekt-Discovery, Roots, Pfade und Ticketspeicher.

Die Funktionen lesen den gemeinsamen Laufzeitzustand aus ``vibe_core``.
"""

import json
import os

from vibe import vibe_paths, vibe_storage, vibe_tickets
from vibe.vibe_core import BAD_ROOTS, _pm, _real, conf_extra, ppath


def _ticket_row(record):
    """Zeilenform eines Tickets für Oberflächen und Dienste."""
    state = record.get("state")
    return {
        "id": record.get("id"),
        "title": record.get("title"),
        "description": record.get("description") or "",
        "state": vibe_tickets.display_state(record),
        "completed": state == "done",
        "status": state if state in ("draft", "in-progress") else "",
        "github": record.get("github"),
    }


def add_bug(name, title, description="", state="open"):
    """Legt eine Bugmeldung an (Typ bug, Auto-ID B<n>)."""
    return vibe_tickets.add(ppath(name), title, description, type="bug", state=state)["id"]


def add_feedback(name, title, description="", state="open"):
    """Legt einen Feedback-Punkt an (Typ feedback, Auto-ID F<n>)."""
    return vibe_tickets.add(ppath(name), title, description, type="feedback", state=state)["id"]


def add_ticket(name, tid, title, description="", type="task", state="open"):
    """Legt ein Arbeitspaket an; ohne ID wird eine Auto-ID (AP<n>) vergeben.

    ``state`` ist optional (Standard ``open``); gültig sind draft/open/
    in-progress. Erledigt-/Blockiert-Zustände bleiben dem Läufer vorbehalten.
    """
    record = vibe_tickets.add(
        ppath(name), title, description, type=type, tid=(tid or "").strip(), state=state
    )
    return record["id"]


def feedback_delete(name, fid):
    """Entfernt genau einen Feedback-Punkt; erledigte bleiben erhalten."""
    vibe_tickets.delete(ppath(name), fid)


def feedback_items(name):
    """Bug-/Feedback-Punkte mit ``kind`` (bug oder feedback)."""
    rows = []
    for record in vibe_tickets.load(ppath(name)):
        if record.get("type") not in ("bug", "feedback"):
            continue
        row = _ticket_row(record)
        row["kind"] = "bug" if record.get("type") == "bug" else "feedback"
        rows.append(row)
    return rows


def feedback_update(name, fid, title, description=""):
    """Ändert Titel und Beschreibung eines vorhandenen Feedback-Punkts."""
    vibe_tickets.update(ppath(name), fid, title=title, description=description)


def is_init(name):
    return os.path.exists(os.path.join(ppath(name), ".vibe", "project.env"))


def open_items(name):
    """Alle nicht erledigten Tickets als ``(id, Titel[:60], Anzeigezustand)``.

    Die Reihenfolge entspricht dem Ticketspeicher; erledigte Tickets
    entfallen.
    """
    out = []
    for record in vibe_tickets.load(ppath(name)):
        if record.get("state") == "done":
            continue
        out.append(
            (record.get("id"), (record.get("title") or "")[:60], vibe_tickets.display_state(record))
        )
    return out


def root_add(path):
    vibe_paths.current()
    text = (path or "").strip() if isinstance(path, str) else ""
    if not text:
        raise ValueError("Pfad fehlt")
    p = os.path.abspath(os.path.expanduser(text))
    real = _real(p)
    if real in {_real(x) for x in BAD_ROOTS} or real == _real(os.path.expanduser("~")):
        raise ValueError("Pfad zu allgemein, bitte einen Entwicklungsordner wählen: " + p)
    if not os.path.isdir(p):
        raise ValueError("Ordner existiert nicht: " + p)
    if real == _real(vibe_paths.current().workspace):
        _pm.clear()
        return vibe_paths.current().workspace
    extra = conf_extra()
    for existing in extra:
        existing_path = os.path.abspath(os.path.expanduser(existing))
        if _real(existing_path) == real:
            _pm.clear()
            return existing_path
    before = vibe_storage.read_snapshot(vibe_paths.current().conf_file)
    extra.append(p)
    roots_save(extra, expected=before.digest if before.exists else vibe_storage.MISSING)
    _pm.clear()
    return p


def root_remove(path):
    vibe_paths.current()
    text = (path or "").strip() if isinstance(path, str) else ""
    if not text:
        raise ValueError("Pfad fehlt")
    p = os.path.abspath(os.path.expanduser(text))
    real = _real(p)
    if real == _real(vibe_paths.current().workspace):
        raise ValueError("Der Standardordner kann nicht entfernt werden.")
    before = vibe_storage.read_snapshot(vibe_paths.current().conf_file)
    extra = conf_extra()
    remaining = [x for x in extra if _real(x) != real]
    if remaining != extra:
        roots_save(remaining, expected=before.digest if before.exists else vibe_storage.MISSING)
    _pm.clear()


def roots_save(extra, expected=None):
    vibe_paths.current()
    os.makedirs(vibe_paths.current().state, exist_ok=True)
    vibe_storage.write_text(
        vibe_paths.current().conf_file, json.dumps({"roots": extra}, indent=1), expected=expected
    )


def ticket_delete(name, fid):
    """Entfernt genau ein Arbeitspaket; erledigte bleiben als Nachweis erhalten."""
    vibe_tickets.delete(ppath(name), fid)


def ticket_items(name):
    """Arbeitspakete (type task/feature) mit Titel, Beschreibung und Status."""
    return [
        _ticket_row(record)
        for record in vibe_tickets.load(ppath(name))
        if record.get("type") in ("task", "feature")
    ]


def ticket_update(name, fid, title, description=""):
    """Ändert Titel und Beschreibung eines vorhandenen Arbeitspakets."""
    vibe_tickets.update(ppath(name), fid, title=title, description=description)
