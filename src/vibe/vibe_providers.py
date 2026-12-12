#!/usr/bin/env python3
"""Anbieterkatalog für den OpenCode-Schritt (GH-315).

Quelle ist der lokale OpenCode-models.dev-Cache
(``$XDG_CACHE_HOME/opencode/models.json``, danach
``$HOME/.cache/opencode/models.json``). Der Cache liefert nur die Felder
``id``, ``name`` und ``doc``; weitere Angaben und Geheimnisse werden nicht
gelesen. Als ``doc`` wird nur ein Ziel mit ``https://`` akzeptiert (auch bei
eingebetteten Einträgen), alles andere wird zu einem leeren Link. Dateien über
32 MiB gelten wie eine unlesbare Datei: kein vollständiges Einlesen, stiller
Fallback auf den eingebetteten Katalog.

Das Modul macht keine Netzwerk-, Prozess- oder Schreibzugriffe und hat keine
Nebenwirkungen beim Import. Gelesene Dateien werden in einem kleinen
In-Memory-Cache gehalten: Schlüssel ist der absolute Dateipfad zusammen mit
``mtime_ns`` und Größe aus ``os.stat``; der Wert enthält nur die projizierte
Anbietermenge (``id`` -> ``{name, doc}``), nicht das volle models.dev-Objekt.
Der Eintrag lebt bis zum nächsten Aufruf mit geändertem ``stat``; ändern sich
``mtime``/Größe oder verschwindet die Datei, wird neu gelesen. Es gibt kein
TTL und keine Persistenz. Der Cache ist prozesslokal; parallele Zugriffe sind
einfache Dict-Operationen, ein paralleler Miss liest höchstens doppelt, liefert
aber nie einen Wert zu einem veralteten ``stat``.
"""

import json
import os
import re

# Analog zu vibe_models.MODELS_DEV_MAX_BYTES: größere Cache-Dateien werden
# nicht eingelesen und wie eine unlesbare Datei behandelt.
MAX_CACHE_BYTES = 32 * 1024 * 1024

# Ein Doku-Link darf nur ein HTTPS-Ziel sein; der Cache ist nicht vertrauenswürdig.
SAFE_DOC_RE = re.compile(r"^https://", re.IGNORECASE)

# Geordneter Fallback-Katalog. Die Reihenfolge bestimmt die Anzeige nicht
# verbundener Anbieter; ``opencode`` und ``opencode-go`` stehen bewusst vorn.
# Namen und Doku-Links folgen dem models.dev-Katalog. ``ollama`` fehlt dort
# gelegentlich, deshalb bleibt hier ein allgemeiner Doku-Link als Fallback.
EMBEDDED_CATALOG = (
    {
        "id": "opencode",
        "name": "OpenCode",
        "doc": "https://opencode.ai/v2/docs/console/models/",
    },
    {
        "id": "opencode-go",
        "name": "OpenCode Go",
        "doc": "https://opencode.ai/v2/docs/console/go/",
    },
    {
        "id": "openai",
        "name": "OpenAI",
        "doc": "https://platform.openai.com/docs/models",
    },
    {
        "id": "anthropic",
        "name": "Anthropic",
        "doc": "https://docs.anthropic.com/en/docs/about-claude/models",
    },
    {
        "id": "google",
        "name": "Google",
        "doc": "https://ai.google.dev/gemini-api/docs/models",
    },
    {
        "id": "github-copilot",
        "name": "GitHub Copilot",
        "doc": "https://docs.github.com/en/copilot",
    },
    {
        "id": "openrouter",
        "name": "OpenRouter",
        "doc": "https://openrouter.ai/models",
    },
    {
        "id": "groq",
        "name": "Groq",
        "doc": "https://console.groq.com/docs/models",
    },
    {
        "id": "mistral",
        "name": "Mistral",
        "doc": "https://docs.mistral.ai/getting-started/models/",
    },
    {
        "id": "deepseek",
        "name": "DeepSeek",
        "doc": "https://api-docs.deepseek.com/quick_start/pricing",
    },
    {
        "id": "xai",
        "name": "xAI",
        "doc": "https://docs.x.ai/docs/models",
    },
    {
        "id": "amazon-bedrock",
        "name": "Amazon Bedrock",
        "doc": "https://docs.aws.amazon.com/bedrock/latest/userguide/models-supported.html",
    },
    {
        "id": "azure",
        "name": "Azure",
        "doc": "https://learn.microsoft.com/en-us/azure/ai-services/openai/concepts/models",
    },
    {
        "id": "ollama",
        "name": "Ollama",
        "doc": "https://docs.ollama.com",
    },
)

CACHE_SOURCE = "opencode"
EMBEDDED_SOURCE = "embedded"


def _text(value):
    """Sichere Zeichenkette ohne ``None``."""
    return value if isinstance(value, str) else ""


def _safe_doc(value):
    """Akzeptiert Doku-Links nur als HTTPS-Ziel, sonst leerer String."""
    text = _text(value).strip()
    return text if SAFE_DOC_RE.match(text) else ""


def _cache_paths(environ):
    """Mögliche Cache-Pfade in Vorrangreihenfolge (XDG vor HOME)."""
    paths = []
    xdg = _text(environ.get("XDG_CACHE_HOME")).strip()
    if xdg:
        paths.append(os.path.abspath(os.path.join(xdg, "opencode", "models.json")))
    home = _text(environ.get("HOME")).strip()
    if home:
        paths.append(os.path.abspath(os.path.join(home, ".cache", "opencode", "models.json")))
    return paths


# Prozesslokaler Cache: (absoluter Pfad, mtime_ns, Größe) -> {id: {name, doc}}.
# Nur die projizierten Felder werden gehalten, nie das volle models.dev-Objekt.
_PROJECTED_CACHE = {}


def _project(data):
    """Projiziert den models.dev-Rohdatenbestand auf ``id`` -> ``{name, doc}``."""
    result = {}
    for provider_id, raw in data.items():
        provider_id = _text(provider_id).strip()
        if not provider_id:
            continue
        raw = raw if isinstance(raw, dict) else {}
        result[provider_id] = {
            "name": _text(raw.get("name")),
            "doc": _safe_doc(raw.get("doc")),
        }
    return result


def _prune(path, keep_key=None):
    """Entfernt Cache-Einträge derselben Datei (best effort).

    ``keep_key`` lässt genau einen Eintrag (die aktuelle Lese) stehen;
    ohne Angabe werden alle Einträge des Pfades entfernt.
    """
    for key in [item for item in _PROJECTED_CACHE if item[0] == path and item != keep_key]:
        _PROJECTED_CACHE.pop(key, None)


def _load_projected(path):
    """Liest eine Cache-Datei (max. ``MAX_CACHE_BYTES``) und projiziert sie.

    Die ``MAX_CACHE_BYTES``-Grenze wird am tatsächlich gelesenen Inhalt
    durchgesetzt, nicht nur an der vor der Öffnung gemessenen Größe.
    Liefert ``None`` bei fehlender oder unlesbarer Datei oder ungültigem
    JSON.
    """
    try:
        with open(path, "rb") as handle:
            raw = handle.read(MAX_CACHE_BYTES + 1)
    except OSError:
        return None
    if len(raw) > MAX_CACHE_BYTES:
        return None
    try:
        data = json.loads(raw.decode("utf-8"))
    except ValueError:
        return None
    if not isinstance(data, dict):
        return None
    return _project(data)


def _read_projected(path):
    """Liest und projiziert eine Cache-Datei; ``None`` bei fehlender/ungültiger Datei.

    Der Schlüssel enthält ``mtime_ns`` und Größe, deshalb kann ein alter
    Eintrag nach einer Dateiänderung nie mehr getroffen werden. Bei parallelen
    Misses darf dieselbe Datei doppelt gelesen werden; das Ergebnis bleibt
    gleich. Es wird kein Lock benötigt, weil nur einzelne Dict-Operationen
    stattfinden.
    """
    try:
        info = os.stat(path)
    except OSError:
        _prune(path)
        return None
    if info.st_size > MAX_CACHE_BYTES:
        _prune(path)
        return None

    key = (path, info.st_mtime_ns, info.st_size)
    projected = _PROJECTED_CACHE.get(key)
    if projected is not None:
        return projected

    projected = _load_projected(path)
    if projected is None:
        # Die Datei ist unlesbar; alte Einträge dieses Pfades sind überholt.
        _prune(path)
        return None

    _PROJECTED_CACHE[key] = projected
    _prune(path, key)
    return projected


def _read_cache(environ):
    """Liest den ersten gültigen Cache oder meldet ``embedded``."""
    for path in _cache_paths(environ):
        projected = _read_projected(path)
        if projected is not None:
            return projected, CACHE_SOURCE
    return {}, EMBEDDED_SOURCE


def _entry_from_cache(provider_id, raw):
    """Übernimmt nur ``name`` und ein HTTPS-``doc`` aus einem Cache-Eintrag."""
    raw = raw if isinstance(raw, dict) else {}
    return {
        "id": provider_id,
        "name": _text(raw.get("name")),
        "doc": _safe_doc(raw.get("doc")),
    }


def catalog(extra_ids=(), environ=None):
    """Liefert den gemergten Anbieterkatalog.

    ``extra_ids`` ergänzt Anbieter, die weder im Cache noch im Fallback
    stehen (typischerweise bereits verbundene Anbieter). Cache-Name und
    Cache-Doku haben Vorrang; der eingebettete Doku-Link füllt ein fehlendes
    Cache-Feld. Rückgabe: ``{"providers": [...], "source": ...}`` mit
    ``source`` gleich ``"opencode"`` oder ``"embedded"``.
    """
    source_env = os.environ if environ is None else environ
    cached, source = _read_cache(source_env)

    rows = []
    seen = set()
    for item in EMBEDDED_CATALOG:
        provider_id = item["id"]
        cache_entry = _entry_from_cache(provider_id, cached.get(provider_id))
        rows.append(
            {
                "id": provider_id,
                "name": cache_entry["name"] or item["name"],
                "doc": cache_entry["doc"] or item["doc"],
            }
        )
        seen.add(provider_id)

    for provider_id, raw in cached.items():
        provider_id = _text(provider_id).strip()
        if not provider_id or provider_id in seen:
            continue
        cache_entry = _entry_from_cache(provider_id, raw)
        rows.append(
            {
                "id": provider_id,
                "name": cache_entry["name"] or provider_id,
                "doc": cache_entry["doc"],
            }
        )
        seen.add(provider_id)

    for provider_id in extra_ids or ():
        provider_id = _text(provider_id).strip()
        if not provider_id or provider_id in seen:
            continue
        cache_entry = _entry_from_cache(provider_id, cached.get(provider_id))
        rows.append(
            {
                "id": provider_id,
                "name": cache_entry["name"] or provider_id,
                "doc": cache_entry["doc"],
            }
        )
        seen.add(provider_id)

    return {"providers": rows, "source": source}
