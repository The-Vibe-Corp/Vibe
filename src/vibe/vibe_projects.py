"""Projekt-Discovery, Roots, Pfade, Projekttypen und Ticketspeicher.

Dieses Modul ist die Quelle des veränderlichen Projekt-Caches (``_pm``) und
der Root-/Pfadlogik. Die Aufrufer importieren die Namen direkt von hier.
"""

import json
import os
import re
import sys
import time
from typing import Any

from vibe import vibe_demo, vibe_paths, vibe_storage, vibe_tickets

BAD_ROOTS = {
    "/",
    "/usr",
    "/etc",
    "/bin",
    "/sbin",
    "/lib",
    "/lib64",
    "/proc",
    "/sys",
    "/dev",
    "/boot",
    "/root",
    "/run",
    "/var",
    "/tmp",
    "/home",
    "/opt",
    "/mnt",
    "/media",
}

TYPE_MARKERS = (
    ("gradlew", "android"),
    ("pubspec.yaml", "flutter"),
    ("package.json", "web"),
    ("pyproject.toml", "python"),
    ("docker-compose.yml", "docker"),
    ("compose.yaml", "docker"),
)

WRITE_DIRS_DEFAULT = "/tmp/opencode"

NAME_RE = re.compile(r"^[a-z0-9][a-z0-9_-]*$")


class RootPathError(ValueError):
    """Ungültiger Entwicklungsordner mit stabilem Fehlercode."""

    def __init__(self, code, message):
        super().__init__(message)
        self.code = code
        self.message = message


_pm: dict[str, Any] = {}


def safe(name):
    return re.sub(r"[^A-Za-z0-9_-]", "_", name)


def _real(path):
    """Vergleichspfad für Verzeichnisse; Symlink-Aliase gelten als gleich."""
    return os.path.realpath(os.path.abspath(os.path.expanduser(path)))


def _root_too_broad(p):
    """Wahr für ``/``, Systemordner und das Benutzerverzeichnis."""
    real = _real(p)
    return real in {_real(x) for x in BAD_ROOTS} or real == _real(os.path.expanduser("~"))


def _too_broad_error(path):
    """Erklärt bei ``path_too_broad`` die Ordnerregel und nennt ein Beispiel."""
    return RootPathError(
        "path_too_broad",
        "Pfad zu allgemein, bitte einen Entwicklungsordner wählen: "
        + path
        + " (ein Entwicklungsordner enthält Ihre Projektordner als Unterordner; "
        "Systemordner und das Benutzerverzeichnis selbst sind zu breit). "
        "Beispiel: /home/user/Projekte",
    )


def _conf_document(paths=None):
    """Liest ``<state>/vibe.json``; eine fehlende oder defekte Datei gilt als leer."""
    paths = paths or vibe_paths.current()
    try:
        with open(paths.conf_file, encoding="utf-8") as f:
            document = json.load(f)
    except Exception:
        return {}
    return document if isinstance(document, dict) else {}


def conf_extra(paths=None):
    """Gespeicherte zusätzliche Entwicklungsordner aus ``vibe.json``."""
    return [str(x) for x in _conf_document(paths).get("roots", [])]


def workspace_override(paths=None):
    """Gespeicherter Standardordner, sofern gesetzt, vorhanden und nicht zu allgemein.

    ``vibe.json`` darf mit ``workspace`` einen vom VIBE-Pfad abweichenden
    Standard nennen; ein fehlender, ungültiger oder zu allgemeiner Eintrag
    (etwa ``/`` oder das Benutzerverzeichnis) zählt nicht.
    """
    value = _conf_document(paths).get("workspace")
    if not isinstance(value, str) or not value.strip():
        return None
    candidate = os.path.abspath(os.path.expanduser(value.strip()))
    if not os.path.isdir(candidate) or _root_too_broad(candidate):
        return None
    return candidate


def default_workspace(paths=None):
    """Effektiver Standardordner: gespeicherter Override, sonst der VIBE-Workspace."""
    paths = paths or vibe_paths.current()
    return workspace_override(paths) or paths.workspace


def roots():
    """Standardordner gefolgt von gültigen Zusatzordnern, ohne Doppelungen."""
    default = default_workspace()
    out = [default]
    seen = {_real(default)}
    for r in conf_extra():
        p = os.path.abspath(os.path.expanduser(r))
        real = _real(p)
        if real in seen or not os.path.isdir(p):
            continue
        seen.add(real)
        out.append(p)
    return out


def _project_rank(path, name):
    """Bevorzugt den echten Projektpfad gegenüber einem Symlink-Alias."""
    return (os.path.islink(path), os.path.basename(os.path.realpath(path)) != name)


def _is_project_dir(path):
    """Wahr, wenn ``path`` selbst ein Repository oder Vibe-Projekt ist."""
    try:
        return (
            os.path.exists(os.path.join(path, ".git"))
            or os.path.isdir(os.path.join(path, ".vibe"))
        )
    except OSError:
        return False


def _project_candidates(root):
    try:
        names = sorted(os.listdir(root))
    except OSError:
        return
    for n in names:
        if n.startswith(("_", ".")):
            continue
        p = os.path.join(root, n)
        try:
            if not os.path.isdir(p):
                continue
            if not _is_project_dir(p):
                continue
            real = os.path.realpath(p)
        except OSError:
            continue
        yield n, p, real


def _project_key(name, root, taken):
    """Macht gleiche Projektnamen aus mehreren Wurzeln eindeutig und stabil."""
    if name not in taken:
        return name
    base = os.path.basename(os.path.normpath(root)) or "root"
    key = f"{name}@{base}"
    counter = 2
    while key in taken:
        key = f"{name}@{base}-{counter}"
        counter += 1
    return key


def refresh():
    """Verwirft den Projekt-Cache (z. B. nach Anlegen/Entfernen der Demo)."""
    _pm.clear()


def project_map():
    if _pm.get("t", 0) > time.time() - 2:
        return _pm["m"]
    found = {}
    for root in roots():
        root_name = os.path.basename(os.path.normpath(root))
        if root_name and _is_project_dir(root):
            real = os.path.realpath(root)
            current = found.get(real)
            if current is None or _project_rank(root, root_name) < _project_rank(
                current[0], current[1]
            ):
                found[real] = (root, root_name, root)
        for name, path, real in _project_candidates(root):
            current = found.get(real)
            if current is None or _project_rank(path, name) < _project_rank(current[0], current[1]):
                found[real] = (path, name, root)
    m = {}
    for real in sorted(found, key=lambda item: (found[item][1], found[item][2], item)):
        path, name, root = found[real]
        m[_project_key(name, root, m)] = path
    # GH-295: Das Demo-Projekt ist auffindbar, solange es existiert, und wird
    # nie als Entwicklungsordner gespeichert. Ein echtes Projekt gleichen
    # Namens hat Vorrang.
    if vibe_demo.DEMO_NAME not in m and vibe_demo.is_demo_project(vibe_demo.DEMO_NAME):
        m[vibe_demo.DEMO_NAME] = vibe_demo.demo_path()
    _pm["t"], _pm["m"] = time.time(), m
    return m


def projects():
    return list(project_map())


def ppath(name):
    p = project_map().get(name)
    if not p:
        sys.exit(f"Projekt '{name}' nicht gefunden. Entwicklungsordner: {', '.join(roots())}")
    return p


def penv(name):
    return vibe_storage.read_env_file(os.path.join(ppath(name), ".vibe", "project.env"))


def ptype(name):
    p = ppath(name)
    t = penv(name).get("TYPE")
    if t:
        return t
    return type_from_markers(p)


def type_from_markers(project):
    """Erkennt den Projekttyp anhand von Datei-Markern im Projektordner."""
    for f, ty in TYPE_MARKERS:
        if os.path.exists(os.path.join(project, f)):
            return ty
    return "generic"


def project_for_cwd():
    """Name und Pfad des Projekts, in dem der Aufruf läuft (oder None, None).

    Ein Projekt gilt als gefunden, wenn der aktuelle Ordner der registrierte
    Projektpfad ist oder darin liegt. So zeigt `vibe gates status` im
    Projektordner automatisch dessen abweichende Werte.
    """
    cwd = os.path.realpath(os.getcwd())
    for name, path in project_map().items():
        real = os.path.realpath(path)
        if cwd == real or cwd.startswith(real + os.sep):
            return name, real
    return None, None


def set_env_values(name, values, quote=True):
    """Ersetzt oder ergänzt Schlüssel in .vibe/project.env und erhält alle anderen Zeilen.

    ``quote=False`` schreibt die Werte ohne Anführungszeichen (AP10-Schranken:
    reine Zahlen und ``ask``/``off`` brauchen keine Quotierung und der
    Abnahmetest verlangt die Zeilenform ``SCHLUESSEL=WERT``).
    """
    project = ppath(name)
    if vibe_demo.is_demo_path(project):
        raise vibe_demo.DemoReadOnlyError(vibe_demo.READ_ONLY_MESSAGE)
    _set_env_values_at(project, values, quote=quote)


def _set_env_values_at(project, values, quote=True):
    """Pfadbasierter Kern von ``set_env_values`` ohne Namenssuche und Demo-Prüfung."""
    fp = os.path.join(project, ".vibe", "project.env")
    snapshot = vibe_storage.read_snapshot(fp)
    if not snapshot.exists:
        raise ValueError("Nicht für vibe vorbereitet: " + fp)
    text = snapshot.text
    newline = "\r\n" if "\r\n" in text else "\n"
    lines = text.splitlines(True)
    for key, value in values.items():
        if not re.fullmatch(r"[A-Z_]+", key):
            raise ValueError("Ungültiger Einstellungsschlüssel: " + key)
        if value is None:
            # AP10: Ein leerer Projektwert entfernt die Zeile vollständig,
            # damit die Schranke wieder als „nicht gesetzt“ gilt.
            pattern = re.compile(r"^\s*" + re.escape(key) + r"\s*=")
            lines = [line for line in lines if not pattern.match(line)]
            continue
        text_value = str(value)
        if any(c in text_value for c in ("\x00", "\n", "\r")):
            raise ValueError("Einstellung enthält unerlaubte Steuerzeichen: " + key)
        if quote:
            line = f'{key}="{text_value}"' if text_value else f'{key}=""'
        else:
            line = f"{key}={text_value}"
        pattern = re.compile(r"^\s*" + re.escape(key) + r"\s*=")
        replaced = False
        target = None
        for i, current in enumerate(lines):
            if pattern.match(current):
                target = i
        if target is not None:
            current = lines[target]
            ending = (
                "\r\n" if current.endswith("\r\n") else ("\n" if current.endswith("\n") else "")
            )
            lines[target] = line + ending
            replaced = True
        if not replaced:
            if lines and not lines[-1].endswith(("\n", "\r")):
                lines[-1] += newline
            lines.append(line + newline)
    _write_text_atomic(fp, "".join(lines), expected=snapshot.digest)


def apply_sandbox_default(project):
    """Setzt den wirksamen Sandbox-Verzicht auf ein vorbereitetes Projekt an (GH-370).

    Reihenfolge der wirksamen Entscheidung: Ein gespeicherter Standard
    ``False`` schreibt ``SANDBOX=off``. Sonst gilt eine im Setup gespeicherte
    Sandbox-Zustimmung als Verzicht, wirkt aber nur, solange die Plattform
    keine Sandbox bietet (``platform_state()["available"]`` ist falsch); dann
    erhält das Projekt ebenfalls ``SANDBOX=off``. Ohne diese Zustimmung bleibt
    die Vorlage unverändert: Neue Projekte bringen ``SANDBOX=on`` bereits mit,
    und ein vom Nutzer ausgeschaltetes Projekt wird nicht wieder eingeschaltet.
    Geschrieben wird nur in eine vorhandene Projektdatei; eine fehlende Datei
    wird nie angelegt und Demo-Projekte bleiben unangetastet. Liefert wahr,
    wenn die Datei tatsächlich geändert wurde.
    """
    from vibe import vibe_sandbox, vibe_setup, vibe_settings  # noqa: PLC0415 - azyklischer Importgraph

    if not project or vibe_demo.is_demo_path(project):
        return False
    try:
        default = vibe_settings.load(vibe_paths.current().state).get("sandbox_default")
    except (OSError, ValueError):
        default = True
    disabled = default is False
    if not disabled:
        try:
            consent = vibe_setup.load_progress().get("sandbox_consent")
            disabled = bool(consent) and vibe_sandbox.platform_state().get("available") is False
        except (OSError, ValueError):
            disabled = False
    if not disabled:
        return False
    env_path = os.path.join(project, ".vibe", "project.env")
    if not os.path.isfile(env_path):
        return False
    try:
        current = vibe_storage.read_env_file(env_path)
    except (OSError, ValueError):
        return False
    if str(current.get("SANDBOX", "")).strip().lower() == "off":
        return False
    _set_env_values_at(project, {"SANDBOX": "off"}, quote=False)
    return True


def copy_tree(src, dst, name):
    created = []
    if not os.path.isdir(src):
        return created
    for root, _, files in os.walk(src):
        for f in files:
            s = os.path.join(root, f)
            rel = os.path.relpath(s, src)
            d = os.path.join(dst, rel)
            # lexists erhält auch kaputte Symlinks; ein normales exists würde
            # beim Schreiben dem Link nach außerhalb des Projekts folgen.
            if os.path.lexists(d):
                continue
            os.makedirs(os.path.dirname(d), exist_ok=True)
            with open(s, encoding="utf-8") as source:
                content = source.read().replace("{{NAME}}", name)
            with open(d, "w", encoding="utf-8") as target:
                target.write(content)
            if f.endswith(".sh"):
                os.chmod(d, 0o755)
            created.append(rel)
    return created


def _write_text_atomic(path, text, expected=None):
    """Schreibt über die gemeinsame Storage-Schicht (V-005), nie halb geschrieben."""
    return vibe_storage.write_text(path, text, expected=expected)


def ensure_gitignore(project):
    """Stellt sicher, dass ``.vibe/`` nicht versioniert wird (GH-48).

    Eine fehlende ``.gitignore`` wird mit der Zeile ``.vibe/`` angelegt; eine
    vorhandene Datei wird nie überschrieben, sondern nur ergänzt, wenn weder
    ``.vibe/`` noch ``/.vibe/`` noch ``.vibe`` als (gestrippte) Zeile vorhanden
    ist. Liefert ``"created"``, ``"appended"`` oder ``False``. Symlinks werden
    nicht verfolgt, damit nichts außerhalb des Projekts geschrieben wird.
    """
    path = os.path.join(project, ".gitignore")
    if os.path.islink(path):
        return False
    if not os.path.isfile(path):
        _write_text_atomic(path, ".vibe/\n", expected=vibe_storage.MISSING)
        return "created"
    try:
        with open(path, encoding="utf-8") as handle:
            text = handle.read()
    except UnicodeDecodeError:
        # Kein UTF-8: lieber unverändert lassen als ungültige Bytes ersetzen.
        return False
    stripped = {line.strip() for line in text.splitlines()}
    if stripped & {".vibe/", "/.vibe/", ".vibe"}:
        return False
    expected = vibe_storage.file_digest(path)
    updated = text if text.endswith("\n") else text + "\n"
    updated += ".vibe/\n"
    _write_text_atomic(path, updated, expected=expected)
    return "appended"


def _detect_project_type(project):
    """Erkennt den Projekttyp anhand von Markern (ohne project.env)."""
    return type_from_markers(project)


MANAGED_ENV_KEYS = (
    "TYPE",
    "REVIEWER",
    "TESTER",
    "SANDBOX",
    "SANDBOX_TOOLS",
    "VERIFY_QUICK",
    "VERIFY_PACKAGE",
    "VERIFY_FULL",
)


def types():
    paths = vibe_paths.current()
    return (
        sorted(
            t
            for t in os.listdir(paths.templates)
            if t != "common" and os.path.isdir(os.path.join(paths.templates, t))
        )
        if os.path.isdir(paths.templates)
        else []
    )


def write_dirs(name):
    """Erlaubte Schreibverzeichnisse des Projekts; ohne Datei gelten die Standards."""
    from vibe import vibe_sandbox

    return vibe_sandbox.project_write_dirs(ppath(name))


def _ticket_row(record, tickets=None):
    """Zeilenform eines Tickets für Oberflächen und Dienste."""
    state = record.get("state")
    raw_dependencies = record.get("dependencies")
    dependencies = (
        list(raw_dependencies) if isinstance(raw_dependencies, list) else []
    )
    blocked = False
    if tickets is not None and dependencies:
        by_id = {
            item.get("id"): item
            for item in tickets
            if isinstance(item, dict) and item.get("id")
        }
        blocked = any(
            dep in by_id and by_id[dep].get("state") != "done"
            for dep in dependencies
        )
    return {
        "id": record.get("id"),
        "title": record.get("title"),
        "description": record.get("description") or "",
        "state": vibe_tickets.display_state(record),
        "completed": state == "done",
        "status": state if state in ("draft", "in-progress") else "",
        "github": record.get("github"),
        # GH-293: Nachweis- und Zeitfelder für die Ergebnis-Karte.
        "commit": record.get("commit") or "",
        "test": record.get("test") or "",
        "pr_url": record.get("pr_url") or "",
        "blocked_reason": record.get("blocked_reason") or "",
        "waiting_note": record.get("waiting_note") or "",
        "created": record.get("created") or "",
        "updated": record.get("updated") or "",
        # GH-405: Abhängigkeiten und Blockiert-Status für die Oberfläche.
        "dependencies": dependencies,
        "blocked": blocked,
    }


def add_bug(name, title, description="", state="open"):
    """Legt eine Bugmeldung an (Typ bug, Auto-ID B<n>)."""
    return vibe_tickets.add(ppath(name), title, description, type="bug", state=state)["id"]


def add_feedback(name, title, description="", state="open"):
    """Legt einen Feedback-Punkt an (Typ feedback, Auto-ID F<n>)."""
    return vibe_tickets.add(ppath(name), title, description, type="feedback", state=state)["id"]


def add_ticket(name, tid, title, description="", type="task", state="open",
    dependencies=None):
    """Legt ein Arbeitspaket an; ohne ID wird eine Auto-ID (AP<n>) vergeben.

    ``state`` ist optional (Standard ``open``); gültig sind draft/open/
    in-progress. Erledigt-/Blockiert-Zustände bleiben dem Läufer vorbehalten.
    ``dependencies`` wird vor dem Schreiben validiert (GH-405).
    """
    actual_tid = (tid or "").strip()
    if dependencies is not None:
        vibe_tickets.validate_dependencies(ppath(name), actual_tid, dependencies)
    record = vibe_tickets.add(
        ppath(name), title, description, type=type, tid=actual_tid, state=state,
        dependencies=dependencies,
    )
    return record["id"]


def feedback_delete(name, fid):
    """Entfernt genau einen Feedback-Punkt; erledigte bleiben erhalten."""
    vibe_tickets.delete(ppath(name), fid)


def feedback_items(name):
    """Bug-/Feedback-Punkte mit ``kind`` (bug oder feedback)."""
    tickets = vibe_tickets.load(ppath(name))
    rows = []
    for record in tickets:
        if record.get("type") not in ("bug", "feedback"):
            continue
        row = _ticket_row(record, tickets)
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


def _root_input(path):
    """Normalisiert eine Root-Angabe; ein leerer Wert ist ``path_required``."""
    text = (path or "").strip() if isinstance(path, str) else ""
    if not text:
        raise RootPathError("path_required", "Pfad fehlt")
    return os.path.abspath(os.path.expanduser(text))


def root_add(path):
    vibe_paths.current()
    p = _root_input(path)
    real = _real(p)
    if _root_too_broad(p):
        raise _too_broad_error(p)
    if not os.path.isdir(p):
        raise RootPathError("path_not_found", "Ordner existiert nicht: " + p)
    default = default_workspace()
    if real == _real(default):
        _pm.clear()
        return default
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
    """Entfernt einen Root aus ``vibe.json``; auf der Platte wird nichts gelöscht.

    Der effektive Standardordner ist nicht entfernbar, solange kein weiterer
    gültiger Root ihn übernehmen kann. Mit einem weiteren Root wird dieser zum
    neuen Standard (``workspace`` in ``vibe.json``) und aus ``roots`` entfernt.
    """
    vibe_paths.current()
    p = _root_input(path)
    real = _real(p)
    before = vibe_storage.read_snapshot(vibe_paths.current().conf_file)
    expected = before.digest if before.exists else vibe_storage.MISSING
    extra = conf_extra()
    if real == _real(default_workspace()):
        remaining = [x for x in extra if _real(x) != real]
        candidates = [
            os.path.abspath(os.path.expanduser(x))
            for x in remaining
            if os.path.isdir(os.path.abspath(os.path.expanduser(x)))
        ]
        if not candidates:
            raise RootPathError(
                "workspace_not_removable", "Der Standardordner kann nicht entfernt werden."
            )
        promoted = candidates[0]
        following = [x for x in remaining if _real(x) != _real(promoted)]
        roots_save(following, workspace=promoted, expected=expected)
    else:
        remaining = [x for x in extra if _real(x) != real]
        if remaining != extra:
            roots_save(remaining, expected=expected)
    _pm.clear()


def roots_save(extra, expected=None, workspace=None):
    """Schreibt ``roots`` (und optional ``workspace``) in ``vibe.json``.

    Unbekannte Felder und ein vorhandener ``workspace``-Eintrag bleiben
    erhalten, damit nur die Root-Liste verändert wird.
    """
    paths = vibe_paths.current()
    os.makedirs(paths.state, exist_ok=True)
    document = _conf_document(paths)
    document["roots"] = extra
    if workspace is not None:
        document["workspace"] = workspace
    vibe_storage.write_text(paths.conf_file, json.dumps(document, indent=1), expected=expected)


# Dateibrowser: höchstens 500 Ordner je Antwort, damit die Oberfläche nicht
# mit einer endlosen Liste überläuft.
FS_ENTRY_LIMIT = 500


def list_dir(path):
    """Inhalt eines Ordners für den Dateibrowser: nur direkte Unterordner.

    Liefert ``path``, ``parent``, ``entries`` (alphabetisch sortiert, jeweils
    ``name``/``path``/``hidden``), ``truncated`` und ``home``. Dateien
    entfallen; nicht lesbare Unterverzeichnisse werden trotzdem gelistet.
    Nur der oberste Ordner kann ``path_unreadable`` liefern; Fehler tragen
    einen stabilen Code.
    """
    text = (path or "").strip() if isinstance(path, str) else ""
    if not text:
        raise RootPathError("path_required", "Pfad fehlt")
    p = os.path.abspath(os.path.expanduser(text))
    if not os.path.exists(p):
        raise RootPathError("path_not_found", "Ordner existiert nicht: " + p)
    if not os.path.isdir(p):
        raise RootPathError("path_not_directory", "Pfad ist kein Ordner: " + p)
    try:
        names = sorted(os.listdir(p))
    except OSError as error:
        raise RootPathError("path_unreadable", "Ordner ist nicht lesbar: " + p) from error
    entries = []
    truncated = False
    for name in names:
        full = os.path.join(p, name)
        if not os.path.isdir(full):
            continue
        if len(entries) >= FS_ENTRY_LIMIT:
            truncated = True
            break
        entries.append({"name": name, "path": full, "hidden": name.startswith(".")})
    return {
        "path": p,
        "parent": os.path.dirname(p),
        "entries": entries,
        "truncated": truncated,
        "home": os.path.abspath(os.path.expanduser("~")),
    }


def make_dir(path):
    """Legt einen Ordner samt Eltern an; ein vorhandener Ordner bleibt unverändert.

    Es wird nie etwas gelöscht. Fehler tragen einen stabilen Code
    (``path_required``, ``path_too_broad``, ``path_not_directory``,
    ``mkdir_failed``).
    """
    p = _root_input(path)
    if _root_too_broad(p):
        raise _too_broad_error(p)
    if os.path.exists(p):
        if not os.path.isdir(p):
            raise RootPathError("path_not_directory", "Pfad ist kein Ordner: " + p)
        return p
    try:
        os.makedirs(p, exist_ok=True)
    except OSError as error:
        raise RootPathError("mkdir_failed", "Ordner konnte nicht angelegt werden: " + p) from error
    return p


def ticket_delete(name, fid):
    """Entfernt genau ein Arbeitspaket; erledigte bleiben als Nachweis erhalten."""
    vibe_tickets.delete(ppath(name), fid)


def ticket_items(name):
    """Arbeitspakete (type task/feature) mit Titel, Beschreibung und Status."""
    tickets = vibe_tickets.load(ppath(name))
    return [
        _ticket_row(record, tickets)
        for record in tickets
        if record.get("type") in ("task", "feature")
    ]


def ticket_update(name, fid, title=None, description="", team=None,
    dependencies=None):
    """Ändert Titel/Beschreibung und optional Team/Abhängigkeiten eines Tickets.

    Ohne ``title`` bleibt der Text unverändert (GH-226: Teamauswahl je
    Arbeitspaket über dieselbe Funktion); ohne ``dependencies`` bleiben die
    Abhängigkeiten unverändert, ``[]`` leert sie (GH-405).
    """
    fields = {}
    if title is not None:
        fields["title"] = title
        fields["description"] = description
    if team is not None:
        fields["team"] = team
    if dependencies is not None:
        vibe_tickets.validate_dependencies(ppath(name), fid, dependencies)
        fields["dependencies"] = dependencies
    if fields:
        vibe_tickets.update(ppath(name), fid, **fields)
