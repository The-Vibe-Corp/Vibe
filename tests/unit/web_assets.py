"""Helpers for reading the split web asset modules (GH-149).

The classic surface and the Nova views are assembled from several ES modules
that import one another. Tests that used to read a single file now read the
entry module plus the chunks it pulls in. The helpers keep the concatenation
order deterministic: the entry module first, then the remaining chunks sorted
by name, so snippets such as ``NV.views.project`` appear before the functions
they call.
"""
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
WEB = REPO / "bin" / "web"


def _read(path):
    return path.read_text(encoding="utf-8")


def _entry_first(entry_name, pattern):
    entry = WEB / entry_name
    chunks = sorted(
        (path for path in WEB.glob(pattern) if path != entry),
        key=lambda path: path.name,
    )
    return "\n".join(_read(path) for path in [entry] + chunks)


def app_js_text():
    """``app.js`` plus every ``app-*.js`` chunk, entry first."""
    return _entry_first("app.js", "app*.js")


def nova_project_text():
    """``nova-project.js`` plus every ``nova-project-*.js`` chunk."""
    return _entry_first("nova-project.js", "nova-project*.js")


def i18n_entry_text():
    return _read(WEB / "i18n.js")


def i18n_en_text():
    """English dictionary modules plus the entry's ``en`` extend blocks."""
    return "\n".join(
        [_read(WEB / "i18n.js")]
        + [_read(path) for path in sorted(WEB.glob("i18n-en-*.js"))]
    )


def i18n_de_text():
    """German dictionary modules plus the entry's ``de`` extend blocks."""
    return "\n".join(
        [_read(WEB / "i18n.js")]
        + [_read(path) for path in sorted(WEB.glob("i18n-de-*.js"))]
    )


def i18n_regions():
    """Return ``(en_region, de_region)`` covering dictionaries and entry."""
    return i18n_en_text(), i18n_de_text()
