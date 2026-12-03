"""Hilfe für Tests der ausgelieferten Weboberfläche (V-019).

Seit V-019 besteht die Oberfläche aus getrennten statischen Dateien
(``bin/web/index.html``, ``styles.css``, ``app.js``). Seit AP22 liegt die
alte Oberfläche unter ``/classic`` (Datei ``bin/web/classic.html``); dieser
Helfer liefert deshalb die klassische Seite.

GH-149 teilt ``app.js`` und ``i18n.js`` in ES-Module. ``classic.html`` lädt
nur noch die Einstiegsdateien; die eigentlichen Skripte kommen über
relative ``import``-Anweisungen. Die Helfer folgen deshalb dem Modulgraphen
und fügen den Quelltext aller erreichbaren Module zusammen — genau das, was
der Browser ausführt.
"""
import posixpath
import re
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
WEB = REPO / "bin" / "web"
CLASSIC_HTML = WEB / "classic.html"
STYLE_PATH = "/static/styles.css"

SCRIPT_SRC = re.compile(r"""<script[^>]*\bsrc=["']([^"']+)["']""")
IMPORT_FROM = re.compile(
    r"""(?:^|\n)\s*(?:import|export)[^;'"]*?from\s*['"]([^'"]+)['"]""")
SIDE_EFFECT_IMPORT = re.compile(
    r"""(?:^|\n)\s*import\s*['"]([^'"]+)['"]""")


def _module_specs(source):
    return IMPORT_FROM.findall(source) + SIDE_EFFECT_IMPORT.findall(source)


def _resolve_static(path, spec):
    """Resolve an import specifier to a /static path (or None if external)."""
    if not (spec.startswith("./") or spec.startswith("../")):
        return None
    return posixpath.normpath(posixpath.join(posixpath.dirname(path), spec))


def _fetch_graph(request, start_path):
    """Fetch ``start_path`` and every module it imports via ``request``."""
    bodies = []
    seen = set()
    queue = [start_path]
    while queue:
        path = queue.pop(0)
        if path in seen:
            continue
        seen.add(path)
        status, body = request(path, token=False)
        if status != 200:
            raise AssertionError("%s nicht ausgeliefert: HTTP %s" % (path, status))
        bodies.append((path, body))
        for spec in _module_specs(body):
            resolved = _resolve_static(path, spec)
            if resolved is not None and resolved not in seen:
                queue.append(resolved)
    return bodies


def served_page(request):
    """Liefert HTML, Stylesheet und alle Skriptmodule der klassischen Seite.

    ``request`` ist die Anfragehilfe des jeweiligen Tests und liefert
    ``(status, text)``. Die Seite und jedes erreichbare Skriptmodul müssen
    mit 200 ausgeliefert werden; fehlt eine Datei, schlägt der Test an
    dieser Stelle fehl.

    Die App-Module werden vor den Übersetzungswörterbüchern zusammengefügt:
    die Wörterbuchschlüssel sind mit den UI-Quelltexten identisch und würden
    Textprüfungen der Oberfläche sonst verdecken.
    """
    status, html = request("/classic", token=False)
    if status != 200:
        raise AssertionError("Klassische Seite nicht ausgeliefert: HTTP %s" % status)
    parts = [html]
    graphs = []
    for src in SCRIPT_SRC.findall(html):
        entry_path = "/static/" + src.rsplit("/", 1)[-1]
        graphs.append((entry_path, _fetch_graph(request, entry_path)))
    for _, bodies in sorted(graphs, key=lambda item: "i18n" in item[0]):
        parts.extend(body for _, body in bodies)
    status, css = request(STYLE_PATH, token=False)
    if status != 200:
        raise AssertionError("%s nicht ausgeliefert: HTTP %s" % (STYLE_PATH, status))
    parts.append(css)
    return "\n".join(parts)


def classic_local_source():
    """Liest HTML, Stylesheet und alle Skriptmodule direkt aus ``bin/web``.

    Für Tests ohne laufenden Server; nutzt denselben Modulgraphen wie
    :func:`served_page`.
    """
    html = CLASSIC_HTML.read_text(encoding="utf-8")
    parts = [html]
    for path in classic_module_paths(html):
        parts.append((WEB / path.rsplit("/", 1)[-1]).read_text(encoding="utf-8"))
    parts.append((WEB / "styles.css").read_text(encoding="utf-8"))
    return "\n".join(parts)


def classic_module_paths(html=None):
    """Return the ordered ``/static/*.js`` paths reachable from the page."""
    if html is None:
        html = CLASSIC_HTML.read_text(encoding="utf-8")
    paths = []
    seen = set()
    queue = ["/static/" + src.rsplit("/", 1)[-1]
             for src in SCRIPT_SRC.findall(html)]
    while queue:
        path = queue.pop(0)
        if path in seen:
            continue
        seen.add(path)
        paths.append(path)
        body = (WEB / path.rsplit("/", 1)[-1]).read_text(encoding="utf-8")
        for spec in _module_specs(body):
            resolved = _resolve_static(path, spec)
            if resolved is not None and resolved not in seen:
                queue.append(resolved)
    return paths
