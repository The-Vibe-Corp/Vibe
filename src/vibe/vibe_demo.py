#!/usr/bin/env python3
"""Demo-Projekt ohne Modellzugang (GH-295, ON-7).

Interessenten können Vibe ohne KI-Zugang und ohne Kosten ausprobieren. Das
Demo-Projekt liegt vollständig im Laufzeitbereich (``<runtime>/demo-vibe``) und
wird aus den Sprachpaketen unter ``data/demo`` angelegt. Es ist nur lesbar; alle
schreibenden Aktionen werden abgelehnt. Anlegen und Entfernen berühren keine
fremden Projekte, Entwicklungsordner oder gemeinsamen Laufzeitdateien.

Das Modul importiert beim Laden ausschließlich ``vibe_paths``, ``vibe_storage``
und ``vibe_ui_config``. ``vibe_projects`` und ``vibe_tickets`` werden erst in
den Funktionen geladen, damit der Importgraph azyklisch bleibt.
"""

import importlib
import json
import os
import re
import shutil
from datetime import datetime, timezone

from vibe import vibe_paths, vibe_storage, vibe_ui_config

DEMO_NAME = "demo-vibe"
AGENT_MESSAGE = "In der Demo startet kein echter Lauf."
READ_ONLY_MESSAGE = "Das Demo-Projekt ist schreibgeschützt."
DEMO_FILE = ".vibe/demo.json"
RUN_FILE = ".vibe/demo-run.json"
RUN_LOG = ".vibe/demo-run.log"
TICKETS_FILE = ".vibe/tickets.json"
PROJECT_ENV = ".vibe/project.env"
RESULTS_DIR = ".vibe/results"
LANGUAGES = ("de", "en")
DEFAULT_LANGUAGE = "en"
_ID_RE = re.compile(r"^[A-Za-z][A-Za-z0-9_-]*$")


class DemoReadOnlyError(ValueError):
    """Eine Schreibaktion auf das Demo-Projekt wurde abgelehnt."""


def _module(name):
    """Lädt ein Schwestermodul erst zur Laufzeit (azyklischer Importgraph)."""
    return importlib.import_module("vibe." + name)


def demo_path():
    """Pfad des Demo-Projekts im Laufzeitbereich."""
    return vibe_paths.current().demo_project


def _marker_path(path=None):
    return os.path.join(path or demo_path(), DEMO_FILE)


def _read_marker(path=None):
    """Liest die Demo-Markierung; fehlt oder ist sie ungültig, kommt ``None``."""
    try:
        with open(_marker_path(path), encoding="utf-8") as handle:
            data = json.load(handle)
    except (OSError, ValueError):
        return None
    if not isinstance(data, dict) or data.get("demo") is not True:
        return None
    return data


def _real(path):
    return os.path.realpath(os.path.abspath(os.fspath(path)))


def is_demo_project(name):
    """Wahr, wenn ``name`` das vorhandene Demo-Projekt bezeichnet."""
    return name == DEMO_NAME and _read_marker() is not None


def is_demo_path(path):
    """Wahr, wenn ``path`` das vorhandene Demo-Projekt ist (realer Pfad)."""
    try:
        candidate = _real(path)
    except (TypeError, ValueError):
        return False
    return candidate == _real(demo_path()) and _read_marker() is not None


def _demo_payload(language=None):
    return {
        "exists": _read_marker() is not None,
        "name": DEMO_NAME,
        "path": demo_path(),
        "language": language or "",
    }


def status():
    """Zustand des Demo-Projekts für Oberfläche und API."""
    marker = _read_marker()
    language = str(marker.get("language") or "") if marker else ""
    return _demo_payload(language)


def _language_from_ui():
    """Sprache der Oberfläche aus ``<state>/ui.json``; Standard ist Englisch."""
    try:
        data = vibe_ui_config.load(vibe_paths.current().state)
    except (OSError, vibe_ui_config.ConfigError):
        return DEFAULT_LANGUAGE
    value = data.get("language") if isinstance(data, dict) else None
    try:
        return vibe_ui_config.validate_language(value)
    except vibe_ui_config.ConfigError:
        return DEFAULT_LANGUAGE


def _data_package(language):
    path = os.path.join(vibe_paths.current().demo_data, language + ".json")
    with open(path, encoding="utf-8") as handle:
        package = json.load(handle)
    if not isinstance(package, dict) or not isinstance(package.get("tickets"), list):
        raise ValueError("Demo-Datenpaket ist unvollständig: " + path)
    return package


def _write(path, text):
    vibe_storage.write_text(path, text)


def _conflict():
    """Wahr, wenn außerhalb des Laufzeitbereichs ein echtes Projekt so heißt."""
    try:
        mapped = _module("vibe_projects").project_map().get(DEMO_NAME)
    except (OSError, ValueError):
        mapped = None
    if mapped and _real(mapped) != _real(demo_path()):
        return True
    return os.path.lexists(os.path.join(vibe_paths.current().workspace, DEMO_NAME))


def _seed(language):
    """Schreibt alle Demo-Dateien; nur innerhalb von ``<runtime>/demo-vibe``."""
    package = _data_package(language)
    base = demo_path()
    tickets = []
    for row in package["tickets"]:
        tickets.append(_module("vibe_tickets").normalize(dict(row), confirm_done=True))
    store = json.dumps({"version": 1, "tickets": tickets}, ensure_ascii=False, indent=1) + "\n"
    marker = {
        "demo": True,
        "version": 1,
        "language": language,
        "created": datetime.now(timezone.utc).isoformat(),
    }
    run_source = package["run"]
    run = dict(run_source)
    run["name"] = DEMO_NAME
    run["log"] = RUN_LOG
    log_lines = [str(line) for line in run_source.get("log") or []]
    results = package.get("results") or {}
    try:
        os.makedirs(os.path.join(base, RESULTS_DIR), exist_ok=True)
        _write(os.path.join(base, DEMO_FILE), json.dumps(marker, indent=1) + "\n")
        _write(os.path.join(base, PROJECT_ENV), "TYPE=generic\n")
        _write(os.path.join(base, TICKETS_FILE), store)
        _write(os.path.join(base, RUN_FILE), json.dumps(run, ensure_ascii=False, indent=1) + "\n")
        _write(os.path.join(base, RUN_LOG), "\n".join(log_lines) + "\n")
        for tid, text in results.items():
            if not _ID_RE.match(str(tid)):
                raise ValueError("Ungültige Demo-Ergebnis-ID: " + repr(tid))
            _write(
                os.path.join(base, RESULTS_DIR, str(tid) + ".md"),
                str(text).strip() + "\n",
            )
    except Exception:
        shutil.rmtree(base, ignore_errors=True)
        raise


def create(language=None):
    """Legt das Demo-Projekt an oder meldet ein vorhandenes unverändert."""
    marker = _read_marker()
    if marker is not None:
        result = {
            "ok": True,
            "code": "exists",
            "demo": _demo_payload(str(marker.get("language") or "")),
        }
        return result
    selected = language if language is not None else _language_from_ui()
    try:
        vibe_ui_config.validate_language(selected)
    except vibe_ui_config.ConfigError:
        return {
            "ok": False,
            "code": "invalid_language",
            "message": "Unbekannte Demo-Sprache: " + repr(selected),
            "demo": _demo_payload(),
        }
    if _conflict():
        return {
            "ok": False,
            "code": "demo_conflict",
            "message": "Ein echtes Projekt 'demo-vibe' existiert bereits; die Demo bleibt aus.",
            "demo": _demo_payload(),
        }
    if os.path.lexists(demo_path()):
        return {
            "ok": False,
            "code": "demo_unsafe",
            "message": "Am Demo-Pfad liegt bereits etwas, das keine Demo ist: " + demo_path(),
            "demo": _demo_payload(),
        }
    try:
        _seed(selected)
    except (OSError, ValueError) as error:
        return {
            "ok": False,
            "code": "demo_create_failed",
            "message": "Demo konnte nicht angelegt werden: " + str(error),
            "demo": _demo_payload(),
        }
    return {"ok": True, "code": "created", "demo": _demo_payload(selected)}


def remove():
    """Entfernt ausschließlich das Demo-Projekt; fremde Pfade bleiben unberührt."""
    base = demo_path()
    if not os.path.lexists(base):
        return {"ok": True, "code": "absent", "demo": _demo_payload()}
    if os.path.islink(base) or not os.path.isdir(base) or _read_marker(base) is None:
        return {
            "ok": False,
            "code": "demo_unsafe",
            "message": "Der Demo-Pfad ist kein echtes Demo-Projekt; nichts wurde gelöscht.",
            "demo": _demo_payload(),
        }
    try:
        shutil.rmtree(base)
    except OSError as error:
        return {
            "ok": False,
            "code": "demo_remove_failed",
            "message": "Demo konnte nicht entfernt werden: " + str(error),
            "demo": _demo_payload(),
        }
    return {"ok": True, "code": "removed", "demo": _demo_payload()}


def run_record():
    """Gespeicherter Demo-Lauf aus ``.vibe/demo-run.json`` (sonst leer)."""
    try:
        with open(os.path.join(demo_path(), RUN_FILE), encoding="utf-8") as handle:
            data = json.load(handle)
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def run_log_path():
    """Absoluter Pfad des Demo-Laufprotokolls innerhalb des Demo-Projekts."""
    record = run_record()
    relative = record.get("log")
    if not isinstance(relative, str) or not relative.strip():
        relative = RUN_LOG
    return relative if os.path.isabs(relative) else os.path.join(demo_path(), relative)
