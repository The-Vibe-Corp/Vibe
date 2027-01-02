"""Isolation von Testprozessen gegen die Umgebung des aufrufenden Läufers.

Warum diese Datei existiert: Die Tests laufen über den vibe-Paket-Läufer,
dessen Umgebung eine *laufende* Instanz beschreibt — ``VIBE_UI_BIND``,
``VIBE_UI_PORT``, ``VIBE_RUNTIME``, ``GITHUB_AUTO_MERGE`` und ein ``HOME``
mit persönlicher ``config.json``. Erbt ein Test diese Werte, bindet sein
Test-Dashboard an eine fremde Adresse (der Test fragt aber ``127.0.0.1``),
schreibt Laufzeitkennungen in produktive Pfade (EROFS im Runner) oder liest
eine persönliche Konfiguration, die ``runtime``/``state`` auf den
Produktivort legt. Ergebnis waren umgebungsabhängig rote Module.

Die Konvention ist bewusst dieselbe wie in ``test_agent_management.py``:
eine Liste der Instanzvariablen, die vor dem Start eigener Prozesse entfernt
und anschließend mit ausschließlich temporären Pfaden belegt werden. Kein
Test darf produktive ``VIBE``-/``HOME``-Konfiguration verwenden.
"""
import os
import shutil
import subprocess
import sys
from contextlib import contextmanager

# Variablen, die die laufende Instanz beschreiben und niemals an einen
# Testprozess vererbt werden dürfen. ``PATH``, Locale und vergleichbare
# Prozessumgebung bleiben erhalten.
INHERITED_INSTANCE_KEYS = (
    "VIBE",
    "VIBE_NO_CONTAINER",
    "VIBE_UI_BIND",
    "VIBE_UI_PORT",
    "VIBE_OPENCODE_PORT",
    "VIBE_RUNTIME",
    "VIBE_INSTALL",
    "VIBE_STATE",
    "VIBE_PROFILE",
    "VIBE_AGENTS_DIR",
    "VIBE_CONFIG_FILE",
    "VIBE_CONFIG_DIR",
    "VIBE_STORAGE_LOCK_DIR",
    "VIBE_CONTAINER",
    "VIBE_MODEL",
    "VIBE_MANAGED",
    "VIBE_RUN_ID",
    "VIBE_SESSION",
    "VIBE_LOGNAME",
    "VIBE_PREFLIGHT_ASSIST",
    "VIBE_KEEP_CHANGES",
    "VIBE_CHAT_TIMEOUT",
    "GITHUB_AUTO_MERGE",
    "HOME",
)

# Aktive Werte für ``VIBE_SANDBOX_ACTIVE``. ``bin/vibe_sandbox.py`` setzt die
# Variable künftig für alle in der Sandbox gestarteten Kinder.
_SANDBOX_ACTIVE_VALUES = ("1", "on", "true")


def isolated_environ(environ=None, **overrides):
    """Kopie der Prozessumgebung ohne Instanzvariablen, plus Übergaben.

    ``overrides`` werden als Zeichenketten gesetzt; ``None`` lässt den
    Schlüssel entfernt. So kann jeder Test ausschließlich temporäre Pfade
    verwenden.
    """
    source = os.environ if environ is None else environ
    env = dict(source)
    for key in INHERITED_INSTANCE_KEYS:
        env.pop(key, None)
    for key, value in overrides.items():
        if value is None:
            env.pop(key, None)
        else:
            env[key] = str(value)
    return env


@contextmanager
def isolated_process_environment(**overrides):
    """Setzt ``os.environ`` für einen Import-/Aufrufblock isoliert.

    Wird für Tests verwendet, die ``bin/vibe`` als Modul laden: Die Modul-
    globals (Pfade, Ports) entstehen beim Import und dürfen nicht aus der
    Läuferumgebung stammen. Nach dem Block wird die vorherige Umgebung
    vollständig wiederhergestellt.
    """
    saved = {key: os.environ.get(key) for key in INHERITED_INSTANCE_KEYS}
    for key in INHERITED_INSTANCE_KEYS:
        os.environ.pop(key, None)
    os.environ.update(
        {key: str(value) for key, value in overrides.items() if value is not None}
    )
    try:
        yield os.environ
    finally:
        for key, value in saved.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value


def sandbox_nested(environ=None):
    """True, wenn der Testprozess in der vibe-Sandbox verschachtelt läuft.

    ``VIBE_SANDBOX_ACTIVE`` wird von ``bin/vibe_sandbox.py`` über
    ``--setenv`` an alle gestarteten Kinder weitergegeben und damit auch an
    Testprozesse, die der Läufer in der Sandbox startet. Ein verschachteltes
    bubblewrap kann keinen weiteren Benutzernamensraum anlegen (Befund:
    „No permissions to create a new namespace“); echte bwrap-Läufe sind dort
    nicht prüfbar.

    Das ist eine Aussage über den Marker, nicht über die Verfügbarkeit von
    bwrap. Der kombinierte Guard ``requires_linux_namespaces`` prüft zusätzlich
    Plattform, echten System-``bwrap`` und einen echten Namespace-Probelauf
    und nennt den konkreten Skip-Grund.
    """
    source = os.environ if environ is None else environ
    value = str(source.get("VIBE_SANDBOX_ACTIVE", "")).strip().lower()
    return value in _SANDBOX_ACTIVE_VALUES


def system_bwrap():
    """Pfad zu einem echten System-``bwrap``, unabhängig vom Fixture-PATH.

    Fixtures hängen Attrappen-Verzeichnisse vor ``PATH`` oder setzen
    ``VIBE_BWRAP`` auf eine Attrappe. Für die Plattformprüfung zählt nur das
    echte Systemwerkzeug; deshalb denselben Suchpfad wie ``os.defpath`` plus
    die üblichen absoluten Orte prüfen.
    """
    for candidate in (
        shutil.which("bwrap", path=os.defpath),
        "/usr/bin/bwrap",
        "/bin/bwrap",
    ):
        if candidate and os.path.isfile(candidate) and os.access(candidate, os.X_OK):
            return candidate
    return None


# Cache nur erfolgreicher Proben: Schlüssel ist der aufgelöste bwrap-Pfad,
# Wert ``True``. Ein Erfolg gilt bis Prozessende (Namespace-Fähigkeit eines
# unveränderten Werkzeugs ändert sich nicht) oder bis ``cache_clear()``.
# Fehlschläge/Timeouts werden nicht gecacht und bei der nächsten Auswertung
# erneut geprobt, damit eine vorübergehende Sperre nicht alle späteren
# Guard-Läufe desselben Prozesses vergiftet.
_PROBE_SUCCESSES = {}


def _bwrap_pid_namespace_probe(bwrap):
    """Echter Probe-Lauf: bwrap mit PID-Namespace und ``--die-with-parent``.

    Cache-Schlüssel ist der ``bwrap``-Pfad. Erfolgreiche Proben werden
    dauerhaft für die Prozesslaufzeit gemerkt; ein Fehlschlag oder Timeout
    wird nicht gecacht und beim nächsten Aufruf erneut versucht. Der Cache
    wird über ``_bwrap_pid_namespace_probe.cache_clear()`` oder mit dem
    Prozessende ungültig.
    """
    if _PROBE_SUCCESSES.get(bwrap):
        return True
    try:
        result = subprocess.run(
            [
                bwrap,
                "--unshare-pid",
                "--die-with-parent",
                "--ro-bind",
                "/",
                "/",
                "--dev",
                "/dev",
                "--proc",
                "/proc",
                "true",
            ],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=5,
        )
    except (OSError, subprocess.SubprocessError):
        return False
    if result.returncode == 0:
        _PROBE_SUCCESSES[bwrap] = True
        return True
    return False


_bwrap_pid_namespace_probe.cache_clear = _PROBE_SUCCESSES.clear


def _platform_supports_linux_namespaces():
    return (
        os.name == "posix"
        and sys.platform.startswith("linux")
        and os.path.isdir("/proc")
    )


def linux_namespaces_unavailable_reason(environ=None):
    """Grund, warum echte Linux-Namespaces/bwrap hier nicht prüfbar sind.

    ``None`` heißt prüfbar. Die Prüfung kombiniert Plattform (POSIX/Linux mit
    ``/proc``), den Verschachtelungsmarker ``VIBE_SANDBOX_ACTIVE``, die
    Verfügbarkeit eines echten System-``bwrap`` und einen echten Probelauf mit
    denselben Namespace-Optionen wie der Chat-Job. Erfolgreiche Proben werden
    je bwrap-Pfad gecacht, Fehlschläge erneut versucht.
    """
    source = os.environ if environ is None else environ
    if not _platform_supports_linux_namespaces():
        return "Linux mit /proc ist für echte Namespaces erforderlich"
    if sandbox_nested(source):
        return (
            "Innerhalb der vibe-Sandbox (VIBE_SANDBOX_ACTIVE=1) kann bwrap "
            "keinen weiteren Benutzernamensraum anlegen; der echte "
            "Sandbox-Lauf ist dort nicht prüfbar (Skip betrifft nur die "
            "Verschachtelung)."
        )
    bwrap = system_bwrap()
    if not bwrap:
        return (
            "bubblewrap (bwrap) ist nicht verfügbar; die echte "
            "Sandbox-Grenze ist nicht prüfbar"
        )
    if not _bwrap_pid_namespace_probe(bwrap):
        return (
            "bwrap kann keinen PID-Namensraum mit --unshare-pid/"
            "--die-with-parent anlegen (Namespaces gesperrt)"
        )
    return None


def skip_with_reason(test_case, reason):
    """Überspringt einen Test und macht den Grund im normalen Protokoll sichtbar."""
    print("SKIP " + test_case.id() + ": " + reason, flush=True)
    test_case.skipTest(reason)


def _namespace_test_id(test):
    """Unittest-kompatible Kennung ``module.Class.method`` einer Funktion."""
    module = getattr(test, "__module__", "")
    qualname = getattr(test, "__qualname__", getattr(test, "__name__", ""))
    return module + "." + qualname if module else qualname


def requires_linux_namespaces(test):
    """Dekoriert Tests, die echte Linux-Namespaces (bwrap) brauchen.

    Die Verfügbarkeit wird beim Dekorieren (Modulimport) geprüft und wie bei
    ``unittest.skipIf`` über ``__unittest_skip__``/``__unittest_skip_why__``
    gesetzt. Dadurch überspringt unittest den Test vor ``setUp``; keine
    Fixture läuft an, wenn ``bwrap`` fehlt. Der Skip-Grund erscheint als
    deterministische Zeile ``SKIP <test id>: <reason>`` beim Dekorieren, also
    auch im nicht-verbose Protokoll, das ``scripts/run-tests-parallel.py``
    einsammelt. Ein Klassen-Dekorator setzt die Attribute auf der Klasse und
    nennt jede eigene Testmethode.
    """
    reason = linux_namespaces_unavailable_reason()
    if not reason:
        return test
    if isinstance(test, type):
        test.__unittest_skip__ = True
        test.__unittest_skip_why__ = reason
        for name, member in list(vars(test).items()):
            if (
                name.startswith("test")
                and callable(member)
                and not isinstance(member, type)
            ):
                print(
                    "SKIP " + _namespace_test_id(member) + ": " + reason,
                    flush=True,
                )
        return test
    test.__unittest_skip__ = True
    test.__unittest_skip_why__ = reason
    print("SKIP " + _namespace_test_id(test) + ": " + reason, flush=True)
    return test
