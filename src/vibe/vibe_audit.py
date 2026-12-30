#!/usr/bin/env python3
"""JSONL-Auditprotokoll des unabhängigen Vibe Assistant (GH-307).

Jeder Tool-Aufruf, jede Verweigerung und jeder Sandbox-Start des
Assistants wird als eine Zeile in ``<runtime>/assistant-audit.jsonl``
festgehalten. Das Protokoll ist bewusst append-only, wird bei Überschreiten
von :data:`MAX_BYTES` nach ``.1`` rotiert und enthält niemals Klartext-
Zugangsdaten: :func:`redact` maskiert Werte von Schlüsseln, die nach einem
Geheimnis aussehen, und kürzt lange Zeichenketten.

Schreibfehler dürfen den Assistant nicht abbrechen. :func:`record` liefert
den Eintrag in jedem Fall zurück; bei einem Fehler steht ``written`` auf
``False``.
"""

import json
import os
import re
from datetime import datetime, timezone

from vibe import vibe_paths

AUDIT_FILE = "assistant-audit.jsonl"
MAX_BYTES = 8 * 1024 * 1024
MAX_TEXT = 500
MAX_DEPTH = 20
SESSION_KEYS = ("OPENCODE_SESSION_ID", "VIBE_SESSION_ID")
SECRET_MARKERS = ("authorization", "token", "password", "secret", "api_key", "apikey")
PROXY_KEYS = ("http_proxy", "https_proxy", "all_proxy", "no_proxy")
URL_CREDENTIALS = re.compile(r"(?i)\b([a-z][a-z0-9+.-]*://)([^/\s@]+)@")

try:  # POSIX-Sperre; ohne fcntl wird ohne Sperre geschrieben.
    import fcntl
except ImportError:  # pragma: no cover - nur Nicht-POSIX-Plattformen
    fcntl = None


def _short(value):
    """Zeichenkette für das Protokoll; lange Werte werden gekürzt."""
    text = value if isinstance(value, str) else str(value)
    return text if len(text) <= MAX_TEXT else text[:MAX_TEXT]


def _scrub_url_credentials(text):
    """Ersetzt Zugangsdaten in URLs (``schema://user:pass@host``) durch ``***``."""
    return URL_CREDENTIALS.sub(r"\1***@", text)


def _short_redacted(value):
    """Kurze, URL-bereinigte Zeichenkette für das Protokoll."""
    text = _scrub_url_credentials(value if isinstance(value, str) else str(value))
    return _short(text)


def _is_secret(name):
    """True, wenn der Schlüsselname auf ein Geheimnis oder Proxywert hindeutet."""
    lowered = name.lower()
    return lowered in PROXY_KEYS or any(marker in lowered for marker in SECRET_MARKERS)


def session_id(environ=None):
    """Sitzungskennung des Assistants; nie leer.

    Bevorzugt wird ``OPENCODE_SESSION_ID``, danach ``VIBE_SESSION_ID``.
    Ohne brauchbaren Wert lautet die Kennung ``assistant``.
    """
    source = os.environ if environ is None else environ
    for key in SESSION_KEYS:
        value = str(source.get(key) or "").strip()
        if value:
            return value
    return "assistant"


def redact(value, depth=0):
    """Liefert JSON-sichere Daten mit maskierten Geheimniswerten.

    Werte von Schlüsseln, deren Name ``authorization``, ``token``,
    ``password``, ``secret``, ``api_key`` oder ``apikey`` enthält, sowie von
    Proxyvariablen (``HTTP_PROXY``, ``HTTPS_PROXY``, ``ALL_PROXY``,
    ``NO_PROXY`` samt Kleinschreibung) werden durch ``"***"`` ersetzt.
    Zugangsdaten in URLs freier Zeichenketten werden unkenntlich gemacht,
    Zeichenketten auf :data:`MAX_TEXT` gekürzt. Auch ungewöhnliche Eingaben
    liefern ein darstellbares Ergebnis.
    """
    try:
        if depth > MAX_DEPTH:
            return "***"
        if isinstance(value, dict):
            clean = {}
            for key, item in value.items():
                name = _short(key)
                if _is_secret(name):
                    clean[name] = "***"
                else:
                    clean[name] = redact(item, depth + 1)
            return clean
        if isinstance(value, (list, tuple, set, frozenset)):
            return [redact(item, depth + 1) for item in value]
        if value is None or isinstance(value, (bool, int, float)):
            return value
        return _short_redacted(value)
    except Exception:  # noqa: BLE001 - Redaktion darf nie den Aufrufer stören
        try:
            return _short_redacted(value)
        except Exception:  # noqa: BLE001
            return "<nicht darstellbar>"


def _runtime_dir(runtime):
    base = vibe_paths.current().runtime if runtime is None else runtime
    return os.path.abspath(os.path.expanduser(str(base)))


def _append(path, line):
    """Hängt eine Zeile mit Dateimodus 0600 an; Rotation erfolgt unter der Sperre."""
    payload = line.encode("utf-8")
    for _attempt in range(3):
        descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
        rotate = False
        try:
            if fcntl is not None:
                fcntl.flock(descriptor, fcntl.LOCK_EX)
            rotate = os.fstat(descriptor).st_size > MAX_BYTES
            if not rotate:
                os.write(descriptor, payload)
        finally:
            os.close(descriptor)
        if rotate:
            try:
                os.replace(path, path + ".1")
            except OSError:
                pass
            continue
        try:
            os.chmod(path, 0o600)
        except OSError:
            pass
        return
    # Nach mehreren Rotationsrunden notfalls ohne Rotation anhängen.
    descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
    try:
        os.write(descriptor, payload)
    finally:
        os.close(descriptor)
    try:
        os.chmod(path, 0o600)
    except OSError:
        pass


def record(
    event,
    tool="",
    args=None,
    result_size=None,
    decision="allow",
    reason="",
    session="",
    runtime=None,
):
    """Schreibt einen Audit-Eintrag und liefert ihn zurück.

    Fehler beim Schreiben werden nicht weitergereicht; der Eintrag trägt
    dann ``"written": False``.
    """
    entry = {
        "ts": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
        "session": _short(session) if str(session or "").strip() else session_id(),
        "event": _short(event),
        "tool": _short(tool),
        "args": redact(args if args is not None else {}),
        "result_size": result_size,
        "decision": _short(decision),
        "reason": redact(reason),
    }
    try:
        base = _runtime_dir(runtime)
        os.makedirs(base, exist_ok=True)
        path = os.path.join(base, AUDIT_FILE)
        _append(path, json.dumps(entry, ensure_ascii=False) + "\n")
    except (OSError, TypeError, ValueError):
        entry["written"] = False
        return entry
    entry["written"] = True
    return entry


def entries(runtime=None, limit=100):
    """Letzte Einträge, älteste zuerst; defekte Zeilen werden übersprungen."""
    path = os.path.join(_runtime_dir(runtime), AUDIT_FILE)
    try:
        with open(path, encoding="utf-8", errors="replace") as handle:
            lines = handle.readlines()
    except OSError:
        return []
    found = []
    for line in lines:
        text = line.strip()
        if not text:
            continue
        try:
            item = json.loads(text)
        except ValueError:
            continue
        if isinstance(item, dict):
            found.append(item)
    try:
        count = int(limit)
    except (TypeError, ValueError):
        count = 100
    if count <= 0:
        return []
    return found[-count:]
