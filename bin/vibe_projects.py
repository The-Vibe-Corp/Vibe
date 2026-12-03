"""Projekt-Discovery, Roots, Pfade und Ticketspeicher (GH-152).

Die Funktionen werden beim Laden von ``bin/vibe`` an dessen
Laufzeit-Namensraum gebunden; dieses Modul importiert ``vibe`` nicht.
"""


def conf_extra():
    get_paths()
    try:
        with open(CONF, encoding="utf-8") as f:
            return [str(x) for x in json.load(f).get("roots", [])]
    except Exception:
        return []


def _real(path):
    """Vergleichspfad für Verzeichnisse; Symlink-Aliase gelten als gleich."""
    return os.path.realpath(os.path.abspath(os.path.expanduser(path)))


def roots():
    get_paths()
    out = [VIBE]
    seen = {_real(VIBE)}
    for r in conf_extra():
        p = os.path.abspath(os.path.expanduser(r))
        real = _real(p)
        if real in seen or not os.path.isdir(p):
            continue
        seen.add(real)
        out.append(p)
    return out


def roots_save(extra, expected=None):
    get_paths()
    os.makedirs(get_paths().state, exist_ok=True)
    vibe_storage.write_text(CONF, json.dumps({"roots": extra}, indent=1), expected=expected)


def root_add(path):
    get_paths()
    text = (path or "").strip() if isinstance(path, str) else ""
    if not text:
        raise ValueError("Pfad fehlt")
    p = os.path.abspath(os.path.expanduser(text))
    real = _real(p)
    if real in {_real(x) for x in BAD_ROOTS} or real == _real(os.path.expanduser("~")):
        raise ValueError("Pfad zu allgemein, bitte einen Entwicklungsordner wählen: " + p)
    if not os.path.isdir(p):
        raise ValueError("Ordner existiert nicht: " + p)
    if real == _real(VIBE):
        _pm.clear()
        return VIBE
    extra = conf_extra()
    for existing in extra:
        existing_path = os.path.abspath(os.path.expanduser(existing))
        if _real(existing_path) == real:
            _pm.clear()
            return existing_path
    before = vibe_storage.read_snapshot(CONF)
    extra.append(p)
    roots_save(extra, expected=before.digest if before.exists else vibe_storage.MISSING)
    _pm.clear()
    return p


def root_remove(path):
    get_paths()
    text = (path or "").strip() if isinstance(path, str) else ""
    if not text:
        raise ValueError("Pfad fehlt")
    p = os.path.abspath(os.path.expanduser(text))
    real = _real(p)
    if real == _real(VIBE):
        raise ValueError("Der Standardordner kann nicht entfernt werden.")
    before = vibe_storage.read_snapshot(CONF)
    extra = conf_extra()
    remaining = [x for x in extra if _real(x) != real]
    if remaining != extra:
        roots_save(remaining, expected=before.digest if before.exists else vibe_storage.MISSING)
    _pm.clear()


def _project_rank(path, name):
    """Bevorzugt den echten Projektpfad gegenüber einem Symlink-Alias."""
    return (os.path.islink(path), os.path.basename(os.path.realpath(path)) != name)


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
            if not (
                os.path.exists(os.path.join(p, ".git")) or os.path.isdir(os.path.join(p, ".vibe"))
            ):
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


def project_map():
    if _pm.get("t", 0) > time.time() - 2:
        return _pm["m"]
    found = {}
    for root in roots():
        for name, path, real in _project_candidates(root):
            current = found.get(real)
            if current is None or _project_rank(path, name) < _project_rank(current[0], current[1]):
                found[real] = (path, name, root)
    m = {}
    for real in sorted(found, key=lambda item: (found[item][1], found[item][2], item)):
        path, name, root = found[real]
        m[_project_key(name, root, m)] = path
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


def is_init(name):
    return os.path.exists(os.path.join(ppath(name), ".vibe", "project.env"))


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


def ticket_items(name):
    """Arbeitspakete (type task/feature) mit Titel, Beschreibung und Status."""
    return [
        _ticket_row(record)
        for record in vibe_tickets.load(ppath(name))
        if record.get("type") in ("task", "feature")
    ]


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


def add_ticket(name, tid, title, description="", type="task", state="open"):
    """Legt ein Arbeitspaket an; ohne ID wird eine Auto-ID (AP<n>) vergeben.

    ``state`` ist optional (Standard ``open``); gültig sind draft/open/
    in-progress. Erledigt-/Blockiert-Zustände bleiben dem Läufer vorbehalten.
    """
    record = vibe_tickets.add(
        ppath(name), title, description, type=type, tid=(tid or "").strip(), state=state
    )
    return record["id"]


def add_feedback(name, title, description="", state="open"):
    """Legt einen Feedback-Punkt an (Typ feedback, Auto-ID F<n>)."""
    return vibe_tickets.add(ppath(name), title, description, type="feedback", state=state)["id"]


def add_bug(name, title, description="", state="open"):
    """Legt eine Bugmeldung an (Typ bug, Auto-ID B<n>)."""
    return vibe_tickets.add(ppath(name), title, description, type="bug", state=state)["id"]


def ticket_update(name, fid, title, description=""):
    """Ändert Titel und Beschreibung eines vorhandenen Arbeitspakets."""
    vibe_tickets.update(ppath(name), fid, title=title, description=description)


def ticket_delete(name, fid):
    """Entfernt genau ein Arbeitspaket; erledigte bleiben als Nachweis erhalten."""
    vibe_tickets.delete(ppath(name), fid)


def feedback_update(name, fid, title, description=""):
    """Ändert Titel und Beschreibung eines vorhandenen Feedback-Punkts."""
    vibe_tickets.update(ppath(name), fid, title=title, description=description)


def feedback_delete(name, fid):
    """Entfernt genau einen Feedback-Punkt; erledigte bleiben erhalten."""
    vibe_tickets.delete(ppath(name), fid)


def set_env_values(name, values, quote=True):
    """Ersetzt oder ergänzt Schlüssel in .vibe/project.env und erhält alle anderen Zeilen.

    ``quote=False`` schreibt die Werte ohne Anführungszeichen (AP10-Schranken:
    reine Zahlen und ``ask``/``off`` brauchen keine Quotierung und der
    Abnahmetest verlangt die Zeilenform ``SCHLUESSEL=WERT``).
    """
    fp = os.path.join(ppath(name), ".vibe", "project.env")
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
