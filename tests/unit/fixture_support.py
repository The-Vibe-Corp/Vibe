"""Gemeinsame Testhilfen für temporäre Verzeichnisse und lastabhängige Fristen.

Kein Testmodul (der Name beginnt nicht mit ``test_``). Die Datei bündelt:

* ``cleanup_temporary`` — räumt ein ``TemporaryDirectory`` auf und
  wiederholt nur die vorübergehende ``ENOTEMPTY``-Race, die nachzüglerische
  Kindprozesse oder Server-Threads beim Löschen erzeugen. Andere
  Betriebsfehler und ein anhaltendes ``ENOTEMPTY`` werden unverändert
  weitergereicht.
* ``TEST_LOAD_TIMEOUT`` — das eine Lastbudget für Wartefristen, die im
  parallelen Volllauf großzügiger sein müssen. Der Wert kommt aus
  ``VIBE_TEST_TIMEOUT`` (positive endliche Sekunden) und fällt sonst auf
  ``DEFAULT_TEST_LOAD_TIMEOUT`` zurück.
* ``modes_supported`` — FUSE-/NTFS-tolerante Prüfung, ob Dateisystemrechte
  wirksam sind.
"""
import errno
import math
import os
import stat
import time
from pathlib import Path

DEFAULT_TEST_LOAD_TIMEOUT = 180.0
_TIMEOUT_ENV = "VIBE_TEST_TIMEOUT"
_CLEANUP_RETRY_DELAY = 0.05


def load_timeout(environ=None, default=DEFAULT_TEST_LOAD_TIMEOUT):
    """Parst ``VIBE_TEST_TIMEOUT``; ungültige Werte fallen auf ``default``."""
    source = os.environ if environ is None else environ
    raw = source.get(_TIMEOUT_ENV)
    if raw is None:
        return float(default)
    try:
        value = float(str(raw).strip())
    except (TypeError, ValueError):
        return float(default)
    if not math.isfinite(value) or value <= 0:
        return float(default)
    return value


# Eine Konstante für alle lastabhängigen Wartefristen; ``VIBE_TEST_TIMEOUT``
# überschreibt sie beim Import (z. B. ``VIBE_TEST_TIMEOUT=300``).
TEST_LOAD_TIMEOUT = load_timeout()


def cleanup_temporary(tmp, timeout=None):
    """Entfernt ``tmp`` und wiederholt nur vorübergehende ``ENOTEMPTY``-Fehler.

    Nachzügler im OpenCode-Cache oder ein gerade beendeter Server können nach
    dem Lauf kurz Dateien im temporären Verzeichnis anlegen; ein einmaliges
    ``cleanup()`` scheitert dann mit ``ENOTEMPTY``. Wiederholt wird
    ausschließlich dieser Fehler bis ``timeout`` Sekunden (Standard:
    ``TEST_LOAD_TIMEOUT``). Jeder andere Fehler und ein anhaltendes
    ``ENOTEMPTY`` nach Ablauf der Frist wird unverändert weitergereicht.
    """
    limit = TEST_LOAD_TIMEOUT if timeout is None else float(timeout)
    deadline = time.monotonic() + max(0.0, limit)
    while True:
        try:
            tmp.cleanup()
            return
        except OSError as error:
            if error.errno != errno.ENOTEMPTY or time.monotonic() >= deadline:
                raise
            time.sleep(_CLEANUP_RETRY_DELAY)


def modes_supported(folder):
    """Wahr, wenn das Dateisystem Dateirechte (0600) tatsächlich durchsetzt.

    FUSE-/NTFS-Läufe ignorieren Unix-Rechte; die Rechteprüfungen werden dort
    übersprungen, statt fälschlich zu scheitern.
    """
    probe = Path(folder) / ".mode-probe"
    try:
        probe.write_text("x", encoding="utf-8")
        probe.chmod(0o600)
        return stat.S_IMODE(probe.stat().st_mode) & 0o077 == 0
    except OSError:
        return False
    finally:
        try:
            probe.unlink()
        except OSError:
            pass
