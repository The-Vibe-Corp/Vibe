#!/usr/bin/env python3
"""Startet einen Agentenlauf optional in einer bubblewrap-Sandbox (F7).

Aufruf:
    vibe_sandbox.py <projekt> -- <befehl> [argumente ...]
    vibe_sandbox.py <projekt> --check [--json]
    vibe_sandbox.py <projekt> --enabled        # Exit 0 = Sandbox an, 1 = aus
    vibe_sandbox.py <projekt> --print-command -- <befehl> ...
    vibe_sandbox.py <projekt> --remove-state    # Sandbox-Zustand entfernen
    vibe_sandbox.py <projekt>                      # Status anzeigen

Die Sandbox begrenzt Schreibzugriffe auf:
- die in ``.vibe/permissions.json`` erlaubten Verzeichnisse (F3),
- die im Projekt konfigurierten Build-Tool-Caches (``SANDBOX_TOOLS``),
- den Rückfrageordner ``questions`` des Laufzeitordners (F16, nur dieser
  Unterordner; Token, Protokolle und Laufregister bleiben unerreichbar) und
- die technisch notwendigen Caches für MCP-Laufzeiten,
- die instanzeigene Ablage des opencode-Zustands unter
  ``/dev/shm/vibe-opencode-<uid>``, die in der Sandbox als
  ``/tmp/opencode`` erscheint (Quelle != Ziel, weil die opencode-CLI diesen
  Pfad fest erwartet); den geteilten Host-Ordner ``/tmp/opencode`` legt oder
  beschreibt vibe nicht mehr und
- eine sandbox-lokale opencode-Datenbank mit Schema und nur den Zugangsdaten
  (AP1): Quelle ist die Host-DB aus ``$XDG_DATA_HOME/opencode/opencode.db``
  oder ``~/.local/share/opencode/opencode.db`` (jeweils vor dem Setzen des
  Sandbox-``XDG_DATA_HOME`` gesehen). Fehlt die Sandbox-DB, entsteht sie
  atomar als vollständige Kopie des Host-Schemas; danach werden die
  Zugangsdatentabellen ``credential``, ``account``, ``account_state`` und
  ``control_account`` samt dem Migrations-Ledger ``migration`` übernommen,
  damit opencode bereits angewandte Migrationen nicht erneut ausführt.
  Sitzungen, Nachrichten, Blobs und der kv-Katalog bleiben außen vor. Bei
  einer bereits vorhandenen Sandbox-DB bleiben Schema und Migrations-Ledger
  allein opencode überlassen; vibe zieht nur fehlende Host-Zugangszeilen per
  ``INSERT OR IGNORE`` in vorhandene Zugangsdatentabellen nach. Vorhandene
  Sandbox-Zugangsdaten und Sitzungen bleiben in beiden Fällen unverändert.
  Die Quelle wird nur lesend geöffnet; ein Fehler führt zu einer Warnung,
  nicht zum Abbruch, und die Legacy-``auth.json``-Bindung bleibt unverändert.
- der eigene, beschreibbare Pi-Agentenordner über ``PI_CODING_AGENT_DIR``
  (Bug B4: Pi liest und schreibt ``~/.pi/agent`` unabhängig von XDG_* —
  auch mit ``--no-session``, zum Beispiel die Sperrdatei
  ``trust.json.lock`` beim Lesen der Vertrauensliste).

Zusätzlich gilt:
- ``/tmp`` ist ein privater tmpfs und wird nach dem Binden der erlaubten
  Verzeichnisse schreibgeschützt. Temporärdateien gehören nach ``TMPDIR`` im
  Zustandsordner; ein explizit erlaubtes ``/tmp`` bleibt schreibbar.
- ``/dev/shm`` ist ohne ausdrückliche Freigabe ein frisches, isoliertes
  tmpfs (kein Zugriff auf das Host-Verzeichnis; Bug B5).
- Der Zustandsort ist begrenzt und weicht bei zu langen Pfaden auf die kurze
  tmpfs-Wurzel ``/dev/shm/vsb-<uid>`` aus, damit Werkzeug-Sockets die
  AF_UNIX-Pfadgrenze (108 Zeichen) nicht erreichen (Bug B5). Sandbox-Zustand
  und opencode-Ablage liegen instanzspezifisch unter ``/dev/shm``; der
  geteilte Host-Ordner ``/tmp/opencode`` wird weder angelegt noch beschrieben
  (Audit F1-1 bis F1-3).
- ``.vibe`` des Projekts bleibt auch im beschreibbaren Projektverzeichnis nur
  lesend, damit ein Agent seine Sandbox-Konfiguration nicht für spätere Läufe
  verändern kann.

Mit ``--project-read-only`` bleibt das Projektverzeichnis selbst schreibgeschützt
(Agenten- und Paketläufe). Das Projekt bleibt dabei das Positional für
Zustands- und opencode-Ablage; nur das Projekt selbst fällt aus den
Schreibzielen. Vom Git-Zustand werden gezielt ``objects``, ``refs``, ``logs``
und der Git-Ordner einer verknüpften Arbeitskopie beschreibbar gebunden, nicht
der ganze gemeinsame Git-Ordner. Damit bleiben ``config``, ``hooks`` und
``info`` schreibgeschützt, während Commits aus einer Arbeitskopie weiter
funktionieren.

Das Wurzeldateisystem wird nur lesend eingebunden. Netzwerk bleibt verfügbar,
damit Modell- und MCP-Verbindungen funktionieren. Lesezugriffe auf das
Dateisystem werden nicht eingeschränkt; deshalb ist die Sandbox eine
Schreibgrenze, keine vollständige Abschottung.

Ist ``SANDBOX`` im Projekt auf keinen aktiven Wert (``on``, ``1``, ``true``,
``yes``; Groß-/Kleinschreibung egal) gesetzt, wird der Befehl ohne bubblewrap
ausgeführt. Ist die Sandbox aktiv und bubblewrap fehlt, bricht der Start ab; es
gibt keinen stillen Fallback ohne Sandbox.
"""

import hashlib
import json
import os
import platform
import re
import shlex
import shutil
import sqlite3
import stat
import subprocess
import sys
import tempfile
import time
from contextlib import closing
from urllib.parse import quote


def _instance_tag():
    """Instanzsuffix je Nutzerkennung; trennt geteilte /dev/shm-Wurzeln."""
    try:
        return str(os.getuid())
    except AttributeError:
        return "0"


# Instanzspezifische Wurzeln unter /dev/shm: tmpfs (kurz, wie /tmp), auf dem
# Host 1777 sticky und damit ohne Eigentümerkollision beschreibbar, und
# innerhalb einer Agenten-Sandbox frisch und beschreibbar — /tmp selbst ist
# dort schreibgeschützt und /tmp/opencode kann einem fremden Nutzer gehören
# (Audit F1-1 bis F1-3). Der opencode-Zustand wird in einem eigenen
# Host-Ordner gehalten und erscheint in der Sandbox als /tmp/opencode, weil
# die opencode-CLI diesen Pfad erwartet.
SANDBOX_OPENCODE_DIR = "/tmp/opencode"
WRITE_DIRS_DEFAULT = SANDBOX_OPENCODE_DIR
OPENCODE_STATE_ROOT = "/dev/shm/vibe-opencode-" + _instance_tag()
SANDBOX_ROOT = "/dev/shm/vibe-sandbox-" + _instance_tag()
SHORT_STATE_ROOT = "/dev/shm/vsb-" + _instance_tag()
# Sicherheitsabstand zur AF_UNIX-Grenze von 108 Zeichen (Bug B5, siehe
# docs/features/B5.md): Zustandspfade bleiben <= 84 Zeichen, damit
# nachgeschaltete Werkzeugpfade die Grenze nicht erreichen — z. B.
# ``TMPDIR = state + "/tmp"`` (<= 88 Zeichen) und darunter der tmux-Socket
# ``TMPDIR/tmux-<uid>/default`` (<= 106 Zeichen).
STATE_PATH_LIMIT = 84
TOOL_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._+-]*$")
# Sandbox-Zustand (AP6): temporäre Dateien und Caches wachsen im Dauerbetrieb.
# Abgelaufene Einträge werden nach sieben Tagen entfernt; bleibt die Belegung
# darüber, werden die ältesten Einträge zuerst verworfen, bis die Obergrenze
# wieder eingehalten ist. data/, state/ und pi/ bleiben immer unberührt.
SANDBOX_STATE_MAX_AGE_DAYS = 7
SANDBOX_STATE_MAX_BYTES = 512 * 1024 * 1024
STATE_DIR_RE = re.compile(r"^(?:[A-Za-z0-9_-]+-)?[0-9a-f]{10}$")

# Caches, die für die jeweiligen Build-Werkzeuge beschreibbar sein müssen.
TOOL_CACHES = {
    "git": [],
    "make": [],
    "gcc": [],
    "python": ["~/.cache/pip", "~/.cache/uv"],
    "python3": ["~/.cache/pip", "~/.cache/uv"],
    "pip": ["~/.cache/pip"],
    "uv": ["~/.cache/uv"],
    "pipx": ["~/.cache/pipx", "~/.local/share/pipx"],
    "node": ["~/.npm", "~/.cache/node-gyp"],
    "npm": ["~/.npm", "~/.cache/node-gyp"],
    "npx": ["~/.npm", "~/.cache/node-gyp"],
    "yarn": ["~/.cache/yarn", "~/.config/yarn"],
    "pnpm": ["~/.local/share/pnpm", "~/.cache/pnpm"],
    "bun": ["~/.bun/install/cache"],
    "bunx": ["~/.bun/install/cache"],
    "deno": ["~/.cache/deno"],
    "gradle": ["~/.gradle"],
    "maven": ["~/.m2"],
    "mvn": ["~/.m2"],
    "android": ["~/.android", "~/.config/android"],
    "adb": ["~/.android", "~/.config/android"],
    "cargo": ["~/.cargo"],
    "rustc": ["~/.cargo"],
    "go": ["~/go/pkg/mod", "~/.cache/go-build"],
    "cmake": ["~/.cache/cmake"],
    "wine": ["~/.wine"],
    "wine64": ["~/.wine"],
    "java": ["~/.java"],
    "ghidra": ["~/.config/ghidra", "~/.ghidra"],
    "analyzeHeadless": ["~/.config/ghidra", "~/.ghidra", "~/.java"],
    "docker": ["~/.docker"],
    "podman": ["~/.local/share/containers"],
    "playwright": ["~/.cache/ms-playwright"],
    "pytest": ["~/.cache/pytest"],
}

# Lokale MCP-Server werden häufig über npx, uvx oder bunx gestartet. Ihre
# Caches bleiben deshalb unabhängig von SANDBOX_TOOLS beschreibbar.
MCP_CACHES = [
    "~/.npm",
    "~/.cache/uv",
    "~/.local/share/pnpm",
    "~/.bun/install/cache",
]

# Geräte, die bestimmte Werkzeuge benötigen. ``--dev-bind-try`` ist auch dann
# unschädlich, wenn das Gerät auf dem Host fehlt.
TOOL_DEVICES = {
    "android": ("/dev/kvm", "/dev/dri"),
    "adb": ("/dev/kvm", "/dev/dri"),
}

# Manche Werkzeuge legen ihren Cache über eine Umgebungsvariable ab. Der
# Android-Aufbau dieser Installation setzt z. B. GRADLE_USER_HOME außerhalb
# von ``~/.gradle``.
TOOL_ENV_CACHES = {
    "gradle": ("GRADLE_USER_HOME",),
    "android": ("GRADLE_USER_HOME",),
}

TOOL_DEFAULTS = {
    "generic": ["git", "python3"],
    "web": ["git", "node", "npm"],
    "android": ["git", "java", "android", "adb"],
    "docker": ["git", "docker"],
    "openwrt": ["git", "make", "gcc"],
    "rebuild": [
        "git",
        "python3",
        "wine",
        "java",
        "ghidra",
        "analyzeHeadless",
        "gdb",
        "strace",
        "ltrace",
        "strings",
        "objdump",
        "readelf",
        "appimagetool",
        "linuxdeploy",
        "patchelf",
        "podman",
    ],
}


def read_env_file(path):
    """Liest einfache ``KEY=WERT``-Zeilen; eine fehlende Datei bleibt leer."""
    values = {}
    try:
        with open(path, encoding="utf-8") as handle:
            for line in handle:
                match = re.match(r"\s*([A-Z_]+)=(.*)", line)
                if match:
                    values[match.group(1)] = match.group(2).strip().strip('"').strip("'")
    except OSError:
        return values
    return values


def normalize_tools(value):
    """Wandelt eine kommagetrennte oder durch Leerzeichen getrennte Liste um."""
    if isinstance(value, (list, tuple)):
        items = [str(item) for item in value]
    else:
        text = str(value or "")
        if any(char in text for char in ("\x00", "\n", "\r")):
            raise ValueError("Werkzeugliste enthält unerlaubte Steuerzeichen")
        items = re.split(r"[,\s]+", text.strip())
    tools = []
    for item in items:
        tool = item.strip()
        if not tool:
            continue
        if any(char in tool for char in ("\x00", "\n", "\r")):
            raise ValueError("Werkzeugname enthält unerlaubte Steuerzeichen")
        if not TOOL_RE.match(tool):
            raise ValueError(
                "Werkzeugname darf nur Buchstaben, Ziffern, '.', '_', '-' und '+' enthalten: "
                + tool
            )
        if tool not in tools:
            tools.append(tool)
    return tools


def normalize_dir(value):
    """Prüft ein Schreibverzeichnis: absolut, expandiert, ohne Wurzel ``/``."""
    if not isinstance(value, str):
        raise ValueError("Pfad muss Text sein")
    text = value.strip()
    if not text:
        raise ValueError("Pfad fehlt")
    if any(char in text for char in ("\x00", "\n", "\r")):
        raise ValueError("Pfad enthält unerlaubte Steuerzeichen")
    expanded = os.path.expanduser(text)
    if not os.path.isabs(expanded):
        raise ValueError("Pfad muss absolut sein: " + text)
    path = os.path.realpath(os.path.abspath(expanded))
    if path == os.sep:
        raise ValueError("Das Wurzelverzeichnis / ist nicht als Schreibverzeichnis erlaubt")
    return path


def project_write_dirs(project):
    """Liest dieselbe Liste wie ``vibe rights`` (F3)."""
    path = os.path.join(project, ".vibe", "permissions.json")
    if not os.path.exists(path):
        return [normalize_dir(WRITE_DIRS_DEFAULT), os.path.realpath(project)]
    try:
        with open(path, encoding="utf-8") as handle:
            data = json.load(handle)
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as error:
        raise ValueError("Schreibrechte nicht lesbar: " + str(error)) from error
    if not isinstance(data, dict) or not isinstance(data.get("write_dirs"), list):
        raise ValueError("Schreibrechte nicht lesbar: 'write_dirs' fehlt oder ist keine Liste")
    result = []
    for value in data["write_dirs"]:
        path_value = normalize_dir(value)
        if path_value not in result:
            result.append(path_value)
    return result


def state_dir(project):
    """Zustandsort des Projekts unterhalb der Sandbox-Wurzel.

    Werkzeuge im Lauf legen Sockets (tmux, IPC) unterhalb dieser Pfade an; die
    AF_UNIX-Grenze liegt bei 108 Zeichen. Ist der berechnete Pfad länger als
    die sichere Begrenzung (Bug B5: NTFS-Arbeitsbäume mit langen Pfaden, ein
    nach oben gesetztes ``VIBE_SANDBOX_ROOT``), weicht die Funktion auf die
    kurze, instanzeigene tmpfs-Wurzel ``SHORT_STATE_ROOT`` aus; der
    SHA-256-Präfix des Projektwegs bleibt als eindeutige Zuordnung erhalten.
    Die Begrenzung auf 84 Zeichen (``STATE_PATH_LIMIT``) hält Sicherheitsabstand
    zur AF_UNIX-Grenze von 108: auch Nachfolger wie ``TMPDIR`` und der darunter
    liegende tmux-Socket-Pfad überschreiten die Grenze nicht.
    """
    digest = hashlib.sha256(os.path.realpath(project).encode("utf-8")).hexdigest()[:10]
    name = re.sub(r"[^A-Za-z0-9_-]", "_", os.path.basename(os.path.realpath(project)))
    base = os.environ.get("VIBE_SANDBOX_ROOT") or SANDBOX_ROOT
    path = os.path.join(os.path.abspath(os.path.expanduser(base)), f"{name}-{digest}")
    if len(path) <= STATE_PATH_LIMIT:
        return path
    return os.path.join(SHORT_STATE_ROOT, digest)


def _normalize_roots(roots):
    """Vergleichbare, eindeutige Zustandswurzeln (absolute Pfade)."""
    result = []
    for root in roots:
        path = os.path.abspath(os.path.expanduser(str(root)))
        if path not in result:
            result.append(path)
    return result


def state_roots():
    """Aktive Sandbox-Zustandswurzeln.

    Ist ``VIBE_SANDBOX_ROOT`` gesetzt, ersetzt es die reguläre Wurzel
    vollständig (dieselbe Semantik wie ``state_dir``); die kurze Wurzel
    ``SHORT_STATE_ROOT`` bleibt für lange Pfade bestehen.
    """
    base = os.environ.get("VIBE_SANDBOX_ROOT") or SANDBOX_ROOT
    return _normalize_roots([base, SHORT_STATE_ROOT])


def state_dir_candidates(roots=None):
    """Direkte Zustandsordner in den Wurzeln; andere Einträge bleiben außen vor.

    Nur Verzeichnisse, deren Name der Zustandsform ``<name>-<10 hex>`` oder
    ``<10 hex>`` entspricht, gelten als Kandidaten. Dateien, Symlinks und
    fremde Verzeichnisse werden weder entfernt noch als Zustand gezählt.
    """
    selected = state_roots() if roots is None else _normalize_roots(roots)
    result = []
    for root in selected:
        try:
            entries = list(os.scandir(root))
        except OSError:
            continue
        for entry in entries:
            try:
                if not entry.is_dir(follow_symlinks=False):
                    continue
            except OSError:
                continue
            if not STATE_DIR_RE.match(entry.name):
                continue
            result.append(os.path.join(root, entry.name))
    return result


def remove_state(project):
    """Entfernt genau den Sandbox-Zustand eines Projekts rekursiv.

    Gelöscht wird ausschließlich ein Zustandsordner direkt unterhalb einer
    aktiven Zustandswurzel. Wurzeln selbst, fremde Verzeichnisse und Pfade
    außerhalb der Wurzeln bleiben unberührt. Fehlt der Zustand, liefert die
    Funktion ``False``; nach erfolgreichem Entfernen ``True``.
    """
    target = state_dir(project)
    target_real = os.path.realpath(target)
    allowed = any(os.path.dirname(target_real) == os.path.realpath(root) for root in state_roots())
    if not allowed:
        return False
    if os.path.islink(target) or not os.path.isdir(target):
        return False
    try:
        shutil.rmtree(target)
    except OSError:
        return False
    return True


def _worktree_paths(project):
    """Arbeitskopien laut ``git worktree list --porcelain`` (best effort)."""
    try:
        result = subprocess.run(
            [
                "git",
                "-C",
                os.path.realpath(project),
                "worktree",
                "list",
                "--porcelain",
            ],
            capture_output=True,
            text=True,
            check=False,
        )
    except OSError:
        return []
    if result.returncode != 0:
        return []
    paths = []
    for line in result.stdout.splitlines():
        if line.startswith("worktree "):
            paths.append(line[len("worktree ") :].strip())
    return paths


def _live_state_paths(project_paths):
    """Zustandsordner aller gelieferten Projekte und ihrer Arbeitskopien."""
    live = set()
    for project in project_paths:
        if not project:
            continue
        live.add(os.path.realpath(state_dir(str(project))))
        for worktree in _worktree_paths(str(project)):
            if worktree:
                live.add(os.path.realpath(state_dir(worktree)))
    return live


def orphan_state_dirs(project_paths, roots=None):
    """Zustandsordner ohne registriertes Projekt oder zugehörige Arbeitskopie."""
    live = _live_state_paths(project_paths)
    return [path for path in state_dir_candidates(roots) if os.path.realpath(path) not in live]


def prune(project_paths, roots=None):
    """Entfernt verwaiste Sandbox-Zustände und meldet die gelöschten Pfade.

    Zustände registrierter Projekte und ihrer Git-Arbeitskopien bleiben
    erhalten. Einträge, die nicht die Zustandsform tragen, werden nie
    angefasst; wiederholte Aufrufe sind damit idempotent.
    """
    removed = []
    for candidate in orphan_state_dirs(project_paths, roots=roots):
        if os.path.islink(candidate) or not os.path.isdir(candidate):
            continue
        try:
            shutil.rmtree(candidate)
        except OSError:
            continue
        removed.append(candidate)
    return removed


def state_usage(state_path):
    """Rekursive Byte-Summe der Dateien im Zustandsordner (ohne Symlinks)."""
    root = str(state_path)
    if not os.path.isdir(root) or os.path.islink(root):
        return 0
    total = 0
    for dirpath, _dirnames, filenames in os.walk(root, followlinks=False):
        for name in filenames:
            path = os.path.join(dirpath, name)
            try:
                if os.path.islink(path):
                    continue
                total += os.stat(path).st_size
            except OSError:
                continue
    return total


def _state_entries(base):
    """Dateien und Symlinks unter ``base``; Symlink-Verzeichnisse werden nicht betreten."""
    entries = []
    for dirpath, dirnames, filenames in os.walk(base, topdown=True, followlinks=False):
        for name in list(dirnames):
            path = os.path.join(dirpath, name)
            if os.path.islink(path):
                dirnames.remove(name)
                entries.append(path)
        for name in filenames:
            entries.append(os.path.join(dirpath, name))
    return entries


def trim_state(state_path):
    """Begrenzt ``tmp/`` und ``cache/`` nach Alter und Gesamtgröße.

    Zuerst werden abgelaufene Dateien und Symlinks entfernt, danach – falls die
    verbleibende Belegung die Obergrenze überschreitet – die ältesten Einträge.
    Liefert die freigegebenen Bytes. ``data/``, ``state/`` und ``pi/`` sowie
    fehlende Verzeichnisse bleiben unberührt.
    """
    root = str(state_path)
    if not os.path.isdir(root) or os.path.islink(root):
        return 0
    cutoff = time.time() - SANDBOX_STATE_MAX_AGE_DAYS * 86400
    freed = 0
    remaining = []
    for name in ("tmp", "cache"):
        base = os.path.join(root, name)
        if os.path.islink(base) or not os.path.isdir(base):
            continue
        for path in _state_entries(base):
            try:
                info = os.lstat(path)
            except OSError:
                continue
            if not stat.S_ISREG(info.st_mode) and not stat.S_ISLNK(info.st_mode):
                continue
            if info.st_mtime < cutoff:
                try:
                    os.unlink(path)
                except OSError:
                    remaining.append((info.st_mtime, info.st_size, path))
                    continue
                freed += info.st_size
            else:
                remaining.append((info.st_mtime, info.st_size, path))
    total = sum(size for _mtime, size, _path in remaining)
    if total > SANDBOX_STATE_MAX_BYTES:
        for _mtime, size, path in sorted(remaining):
            if total <= SANDBOX_STATE_MAX_BYTES:
                break
            try:
                os.unlink(path)
            except OSError:
                continue
            total -= size
            freed += size
    return freed


def git_common_dir(project):
    """Gemeinsamer Git-Ordner des Projekts (bei Arbeitskopien außerhalb).

    Der Paket-Läufer startet jeden Agenten in einer eigenen ``git worktree``-
    Arbeitskopie. Deren ``.git`` ist nur eine Verweisdatei; Commits schreiben
    in den gemeinsamen Git-Ordner des Integrationsprojekts. Ohne dessen
    Schreibfreigabe könnte der Agent in der Sandbox nicht committen.
    """
    try:
        result = subprocess.run(
            [
                "git",
                "-C",
                os.path.realpath(project),
                "rev-parse",
                "--path-format=absolute",
                "--git-common-dir",
            ],
            capture_output=True,
            text=True,
            check=False,
        )
    except OSError:
        return ""
    if result.returncode != 0:
        return ""
    path = result.stdout.strip()
    return os.path.realpath(path) if path else ""


def _registered_worktree_git_dir(common, target):
    """Git-Ordner einer Arbeitskopie aus der Registrierung des gemeinsamen Repos.

    Eine Arbeitskopie verweist über ``.git`` nur auf ihren Git-Ordner; diese
    Verweisdatei ist für den Agenten schreibbar. Deshalb wird der Git-Ordner
    nicht aus ``git rev-parse --git-dir`` im Arbeitsverzeichnis abgeleitet,
    sondern aus ``<common>/worktrees/<id>/gitdir`` gelesen. Diese Datei hält
    den Pfad zur ``.git``-Verweisdatei der Arbeitskopie und wird vom
    gemeinsamen Repo geführt. Zurückgegeben wird nur ein Git-Ordner direkt
    unter ``<common>/worktrees``, dessen Eintrag auf ``target`` verweist;
    sonst ``""`` (Hauptarbeitskopie oder einfacher Klon ohne eigenen Ordner).
    """
    base = os.path.join(common, "worktrees")
    if not os.path.isdir(base):
        return ""
    base_real = os.path.realpath(base)
    try:
        entries = list(os.scandir(base))
    except OSError:
        return ""
    for entry in entries:
        try:
            if not entry.is_dir(follow_symlinks=False):
                continue
        except OSError:
            continue
        pointer = os.path.join(entry.path, "gitdir")
        try:
            with open(pointer, encoding="utf-8") as handle:
                registered = handle.read().strip()
        except (OSError, UnicodeDecodeError):
            continue
        if not registered:
            continue
        if os.path.realpath(os.path.dirname(registered)) != target:
            continue
        candidate = os.path.realpath(entry.path)
        if candidate != base_real and not candidate.startswith(base_real + os.sep):
            continue
        return candidate
    return ""


def git_write_dirs(project, chdir=None):
    """Nur die für Commits nötigen Git-Zustandsordner (AP9-T2).

    Der gemeinsame Git-Ordner enthält auch ``config``, ``hooks`` und ``info``.
    Diese dürfen aus einer Sandbox nicht beschreibbar sein, weil ein Agent
    sonst Hooks oder die Git-Konfiguration für den Runner-Merge verändern
    könnte. Schreibbar bleiben nur ``objects``, ``refs`` und ``logs`` im
    gemeinsamen Ordner sowie der Git-Ordner einer verknüpften Arbeitskopie
    (dort liegt der Index). Fehlende Verzeichnisse werden angelegt, damit
    bubblewrap sie binden kann. Kein Git-Repository: leere Liste.

    Der Git-Ordner der Arbeitskopie stammt aus der Registrierung des
    gemeinsamen Repos (``<common>/worktrees/<id>/gitdir``), nicht aus der
    agentenbeschreibbaren ``.git``-Verweisdatei; ein umgeschriebener Verweis
    bindet damit keinen fremden Git-Ordner schreibbar.
    """
    common = git_common_dir(project)
    if not common:
        return []
    result = [
        os.path.join(common, "objects"),
        os.path.join(common, "refs"),
        os.path.join(common, "logs"),
    ]
    target = os.path.realpath(chdir or project)
    worktree_git_dir = _registered_worktree_git_dir(common, target)
    if worktree_git_dir and worktree_git_dir != common and worktree_git_dir not in result:
        result.append(worktree_git_dir)
    for directory in result:
        try:
            os.makedirs(directory, exist_ok=True)
        except OSError:
            pass
    return result


def _cache_dirs(tools):
    result = []
    for tool in tools:
        for value in TOOL_CACHES.get(tool, []):
            path = normalize_dir(value)
            if path not in result:
                result.append(path)
        for variable in TOOL_ENV_CACHES.get(tool, []):
            value = os.environ.get(variable)
            if value:
                path = normalize_dir(value)
                if path not in result:
                    result.append(path)
    for value in MCP_CACHES:
        path = normalize_dir(value)
        if path not in result:
            result.append(path)
    return result


def _map_opencode_write_dir(directories):
    """Ersetzt das geteilte Host-Ziel ``/tmp/opencode`` durch die eigene Ablage.

    Die opencode-CLI erwartet in der Sandbox ``/tmp/opencode``; vibe selbst
    schreibt dort nicht mehr, sondern hält den Zustand instanzspezifisch unter
    ``OPENCODE_STATE_ROOT`` (Audit F1-1 bis F1-3).
    """
    target = normalize_dir(SANDBOX_OPENCODE_DIR)
    backing = normalize_dir(OPENCODE_STATE_ROOT)
    result = []
    for directory in directories:
        mapped = backing if directory == target else directory
        if mapped not in result:
            result.append(mapped)
    return result


def platform_state(environ=None, system=None, which=None):
    """Beschreibt die Sandbox-Fähigkeit der Plattform als gemeinsame Quelle.

    ``environ``, ``system`` und ``which`` sind injizierbar, damit Tests Linux
    mit und ohne bubblewrap sowie Windows (mit/ohne WSL) und macOS simulieren
    können. ``available`` ist nur bei ``linux_bwrap`` wahr; alle anderen
    Zustände sind ausdrücklich "nicht verfügbar", nie "aus".
    """
    env = os.environ if environ is None else environ
    system_value = platform.system() if system is None else str(system)
    finder = shutil.which if which is None else which
    wsl = any(
        str(env.get(marker) or "").strip() for marker in ("WSL_DISTRO_NAME", "WSLENV", "IS_WSL")
    )
    bwrap = env.get("VIBE_BWRAP") or finder("bwrap")
    if system_value == "Linux":
        state = "linux_bwrap" if bwrap else "linux_no_bwrap"
    elif system_value == "Windows":
        state = "windows_wsl" if wsl else "windows_no_wsl"
    elif system_value == "Darwin":
        state = "macos"
    else:
        state = "other"
    return {
        "system": system_value,
        "wsl": bool(wsl),
        "available": state == "linux_bwrap",
        "bwrap": bwrap,
        "state": state,
    }


def status(project, project_read_only=False):
    """Beschreibt die Sandbox-Konfiguration, ohne Programme zu starten.

    ``project_read_only`` nimmt das Projektverzeichnis selbst aus den
    Schreibzielen; der Zustandsordner und die opencode-DB bleiben an das
    Projekt gebunden.
    """
    project = os.path.realpath(project)
    values = read_env_file(os.path.join(project, ".vibe", "project.env"))
    enabled = values.get("SANDBOX", "off").strip().lower() in (
        "on",
        "1",
        "true",
        "yes",
    )
    error = None
    try:
        tools = normalize_tools(values.get("SANDBOX_TOOLS", ""))
    except ValueError as exception:
        tools = []
        error = str(exception)
    try:
        permitted = project_write_dirs(project)
    except ValueError as exception:
        permitted = []
        error = str(exception) if not error else error + "; " + str(exception)
    state = state_dir(project)
    if enabled:
        try:
            caches = _cache_dirs(tools)
        except ValueError as exception:
            caches = []
            error = str(exception) if not error else error + "; " + str(exception)
        write_dirs = list(permitted)
        defaults = [normalize_dir(WRITE_DIRS_DEFAULT)] + caches + [state]
        if not project_read_only:
            defaults.insert(0, project)
        for value in defaults:
            if value not in write_dirs:
                write_dirs.append(value)
    else:
        caches = []
        write_dirs = list(permitted)
    if project_read_only:
        write_dirs = [directory for directory in write_dirs if directory != project]
    write_dirs = _map_opencode_write_dir(write_dirs)
    bwrap = os.environ.get("VIBE_BWRAP") or shutil.which("bwrap")
    if not bwrap:
        sandbox_state = "unavailable"
    elif enabled:
        sandbox_state = "active"
    else:
        sandbox_state = "inactive"
    return {
        "project": project,
        "enabled": enabled,
        "state": sandbox_state,
        "tools": tools,
        "tool_caches": caches,
        "write_dirs": write_dirs,
        "state_dir": state,
        "state_bytes": state_usage(state),
        "bwrap": bwrap,
        "missing_tools": [tool for tool in tools if shutil.which(tool) is None],
        "error": error,
    }


def _bwrap_ok(path):
    return bool(path) and os.path.isfile(path) and os.access(path, os.X_OK)


def _ensure_dir(path):
    try:
        os.makedirs(path, exist_ok=True)
        return None
    except OSError as error:
        return f"Verzeichnis nicht anlegbar ({path}): {error}"


# AP1: Nur diese Tabellen tragen Zugangsdaten aus der Host-DB; Sitzungen,
# Nachrichten, Blobs und der kv-Katalog bleiben außen vor.
CREDENTIAL_TABLES = (
    "credential",
    "account",
    "account_state",
    "control_account",
)
# Der Migrations-Ledger wird nur in eine neu angelegte Sandbox-DB kopiert,
# damit opencode bereits angewandte Migrationen nicht erneut ausführt. In
# eine bestehende DB schreibt vibe keine Ledger-Zeilen (siehe
# _seed_opencode_credentials): opencode vertraut dem Ledger und seine
# Spaltenmigrationen sind ungeschützte ``ALTER TABLE ADD COLUMN``.
AUTH_TABLES = CREDENTIAL_TABLES + ("migration",)


def _sql_name(name):
    """Identifikator für eine SQLite-Anfrage quotieren (kein Wert)."""
    return '"' + str(name).replace('"', '""') + '"'


def _opencode_source_db():
    """Host-DB vor dem Sandbox-XDG_DATA_HOME; nur als Lesequelle."""
    base = os.environ.get("XDG_DATA_HOME")
    if base:
        candidate = os.path.join(os.path.expanduser(base), "opencode", "opencode.db")
        if os.path.isfile(candidate):
            return candidate
    return os.path.expanduser("~/.local/share/opencode/opencode.db")


def _apply_auth_schema(connection, schema, existing):
    """Legt fehlende Tabellen/Indizes an; sqlite_*-Objekte entstehen selbst."""
    for _kind, name, sql in schema:
        if name.startswith("sqlite_") or name in existing:
            continue
        connection.execute(sql)


def _apply_auth_rows(connection, payload, tables=None):
    """Fügt nur Zugangszeilen ein; vorhandene Zeilen bleiben erhalten.

    ``tables`` beschränkt die Übernahme auf die genannten Tabellen; eine
    bestehende Sandbox-DB erhält damit nur Zugangsdaten, keinen
    Migrations-Ledger. Weicht das Ziel-Schema vom Quellschema ab (ältere
    Sandbox-DB), werden nur die gemeinsamen Spalten eingefügt; ohne
    gemeinsame Spalte bleibt die Tabelle unangetastet.
    """
    for table, (columns, rows) in payload.items():
        if tables is not None and table not in tables:
            continue
        if not rows:
            continue
        target_columns = {
            row[1] for row in connection.execute("PRAGMA table_info(" + _sql_name(table) + ")")
        }
        if not target_columns:
            continue
        shared = [column for column in columns if column in target_columns]
        if not shared:
            continue
        positions = {column: index for index, column in enumerate(columns)}
        values = [tuple(row[positions[column]] for column in shared) for row in rows]
        names = ", ".join(_sql_name(column) for column in shared)
        placeholders = ", ".join("?" for _column in shared)
        connection.executemany(
            "INSERT OR IGNORE INTO "
            + _sql_name(table)
            + " ("
            + names
            + ") VALUES ("
            + placeholders
            + ")",
            values,
        )


def _seed_opencode_credentials(data_home):
    """Kopiert Zugangsdaten in die sandbox-lokale opencode-DB (AP1).

    Neue DB: atomar über Tempdatei mit Modus 0600 als vollständige
    Schema-Kopie; danach werden alle :data:`AUTH_TABLES` inklusive des
    Migrations-Ledgers übernommen. Bestehende DB: Schema und Ledger bleiben
    opencode überlassen; fehlende Host-Zugangszeilen werden bei jedem Start
    per INSERT OR IGNORE in vorhandene Zugangsdatentabellen nachgezogen, ohne
    sandbox-lokale Zugangsdaten oder Sitzungen zu verändern. Alle Fehler
    werden auf stderr gemeldet; die Sandbox läuft ohne Zugangsdaten weiter
    (der Agent sieht dann nur die frei verfügbaren Modelle).
    """
    target_dir = os.path.join(data_home, "opencode")
    problem = _ensure_dir(target_dir)
    if problem:
        print("Warnung: opencode-Zugangsdaten nicht kopiert: " + problem, file=sys.stderr)
        return
    target = os.path.join(target_dir, "opencode.db")
    source = _opencode_source_db()
    if not os.path.isfile(source):
        return
    source_uri = "file:" + quote(os.path.realpath(source)) + "?mode=ro&immutable=1"
    try:
        with closing(sqlite3.connect(source_uri, uri=True)) as src:
            schema = src.execute(
                "SELECT type, name, sql FROM sqlite_master "
                "WHERE sql IS NOT NULL AND TRIM(sql) <> ''"
            ).fetchall()
            # Tabellen zuerst, dann Indizes; sqlite_autoindex entsteht beim
            # Anlegen der Tabelle automatisch und hat ohnehin kein SQL.
            schema.sort(key=lambda row: 0 if row[0] == "table" else 1)
            table_names = {
                row[0] for row in src.execute("SELECT name FROM sqlite_master WHERE type = 'table'")
            }
            payload = {}
            for table in AUTH_TABLES:
                if table not in table_names:
                    continue
                columns = [
                    row[1] for row in src.execute("PRAGMA table_info(" + _sql_name(table) + ")")
                ]
                if not columns:
                    continue
                selected = ", ".join(_sql_name(column) for column in columns)
                payload[table] = (
                    columns,
                    src.execute("SELECT " + selected + " FROM " + _sql_name(table)).fetchall(),
                )

        if os.path.isfile(target):
            # Bestehende Sandbox-DB: Schema und Migrations-Ledger gehören
            # opencode. Würde vibe eine Ledger-Zeile nachziehen, ohne die von
            # ihr vorausgesetzte Spalte anzulegen, hielte opencode die
            # Migration für erledigt, überspränge sie und Prompt-Inserts
            # scheiterten (z. B. "table session_inbox has no column named
            # wake_on_restart"). Auch das Anlegen fehlender Tabellen ist
            # unsicher, weil opencode-Migrationen plain ``CREATE TABLE``
            # enthalten; deshalb bleibt das Schema ganz bei opencode. Vibe
            # zieht nur fehlende Host-Zugangszeilen in bereits vorhandene
            # Zugangsdatentabellen nach.
            with closing(sqlite3.connect(target)) as dst:
                dst.execute("BEGIN")
                try:
                    _apply_auth_rows(dst, payload, tables=CREDENTIAL_TABLES)
                    dst.commit()
                except Exception:
                    dst.rollback()
                    raise
            return

        descriptor, temporary = tempfile.mkstemp(
            prefix="opencode.db.", suffix=".tmp", dir=target_dir
        )
        os.close(descriptor)
        os.chmod(temporary, 0o600)
        try:
            with closing(sqlite3.connect(temporary)) as dst:
                dst.execute("BEGIN")
                try:
                    _apply_auth_schema(dst, schema, set())
                    _apply_auth_rows(dst, payload)
                    dst.commit()
                except Exception:
                    dst.rollback()
                    raise
            os.replace(temporary, target)
        finally:
            if os.path.exists(temporary):
                os.unlink(temporary)
    except Exception as error:  # pylint: disable=broad-exception-caught
        # Best effort: Die Sandbox läuft auch ohne zusätzliche Zugangsdaten.
        print(
            "Warnung: opencode-Zugangsdaten konnten nicht kopiert werden: " + str(error),
            file=sys.stderr,
        )


SANDBOX_NOT_STARTABLE_PREFIX = "Sandbox nicht startbar"


def is_not_startable_message(message):
    """Erkennt die Preflight-Meldung einer nicht startbaren Sandbox (GH-370).

    Einzige Quelle für das Präfix: ``check`` baut die Meldung daraus, und
    ``vibe_web._post_run`` ordnet einen gescheiterten Lauf darüber dem
    stabilen Fehlercode ``sandbox_not_startable`` zu.
    """
    return str(message or "").startswith(SANDBOX_NOT_STARTABLE_PREFIX)


def check(project):
    """Prüft Konfiguration, bubblewrap und die konfigurierten Werkzeuge."""
    state = status(project)
    problems = []
    if state["error"]:
        problems.append(state["error"])
    if not state["enabled"]:
        return {
            "ok": True,
            "enabled": False,
            "message": "Sandbox ist aus (SANDBOX=off). Der Befehl läuft ohne bubblewrap.",
            "missing_tools": [],
            "bwrap": state["bwrap"],
            "write_dirs": state["write_dirs"],
            "tools": state["tools"],
            "error": None,
        }
    if not _bwrap_ok(state["bwrap"]):
        problems.append(
            "bubblewrap (bwrap) fehlt oder ist nicht ausführbar; "
            "installiere bubblewrap im Container oder deaktiviere die Sandbox."
        )
    elif state["missing_tools"]:
        problems.append("Fehlende Build-Werkzeuge: " + ", ".join(state["missing_tools"]))
    if not problems:
        for directory in state["write_dirs"]:
            problem = _ensure_dir(directory)
            if problem:
                problems.append(problem)
    if not problems:
        try:
            probe = subprocess.run(
                [
                    state["bwrap"],
                    "--ro-bind",
                    "/",
                    "/",
                    "--dev",
                    "/dev",
                    "--proc",
                    "/proc",
                    "--tmpfs",
                    "/tmp",
                    "--remount-ro",
                    "/tmp",
                    "--unshare-pid",
                    "--die-with-parent",
                    "--new-session",
                    "/bin/true",
                ],
                capture_output=True,
                text=True,
                timeout=15,
                check=False,
            )
        except (OSError, subprocess.SubprocessError) as error:
            problems.append("bubblewrap startet nicht: " + str(error))
        else:
            if probe.returncode != 0:
                output = (probe.stdout + probe.stderr).strip()
                problems.append(
                    "bubblewrap startet nicht (unprivilegierte Benutzernamensräume "
                    "erlaubt?): " + (output or "Exit-Code " + str(probe.returncode))
                )
    if problems:
        message = SANDBOX_NOT_STARTABLE_PREFIX + ": " + "; ".join(problems)
        ok = False
    else:
        message = "Sandbox bereit: " + ", ".join(state["tools"] or ["keine Build-Werkzeuge"]) + "."
        ok = True
    return {
        "ok": ok,
        "enabled": True,
        "message": message,
        "missing_tools": state["missing_tools"],
        "bwrap": state["bwrap"],
        "write_dirs": state["write_dirs"],
        "tools": state["tools"],
        "error": state["error"],
    }


def runtime_dir():
    """Laufzeitordner wie ``vibe-run.sh``: ``VIBE_RUNTIME`` oder ``$VIBE/_logs``."""
    value = os.environ.get("VIBE_RUNTIME")
    if value:
        return os.path.abspath(os.path.expanduser(value))
    base = os.environ.get("VIBE")
    if base:
        return os.path.join(os.path.abspath(os.path.expanduser(base)), "_logs")
    return ""


def _runtime_paths(runtime):
    """Ermittelt Rückfrageordner und Autonomiedatei; legt den Ordner an (F16)."""
    if not runtime:
        return "", ""
    runtime_base = os.path.abspath(os.path.expanduser(str(runtime)))
    questions = os.path.join(runtime_base, "questions")
    autonomous = os.path.join(runtime_base, "autonomous.json")
    problem = _ensure_dir(questions)
    if problem:
        raise ValueError(problem)
    return questions, autonomous


def _write_directories(state, project, chdir, extra_write_dirs):
    """Sammelt, normalisiert und entdoppelt alle beschreibbaren Verzeichnisse."""
    directories = []
    opencode_target = normalize_dir(SANDBOX_OPENCODE_DIR)
    opencode_backing = normalize_dir(OPENCODE_STATE_ROOT)
    for value in extra_write_dirs:
        directory = os.path.abspath(os.path.expanduser(str(value)))
        if os.path.realpath(directory) == opencode_target:
            directory = opencode_backing
        if directory not in directories:
            directories.append(directory)
    for value in state["write_dirs"]:
        directory = os.path.realpath(os.path.abspath(os.path.expanduser(value)))
        if directory not in directories:
            directories.append(directory)
    state_path = state["state_dir"]
    if state_path not in directories:
        directories.append(state_path)
    # In einer Arbeitskopie liegt der beschreibbare Git-Zustand im
    # Integrationsprojekt; ohne diese Freigabe scheitert jeder Commit. Gebunden
    # werden gezielt nur die schreibbaren Teile (AP9-T2), nicht der ganze
    # gemeinsame Ordner mit config/hooks/info.
    for directory in git_write_dirs(project, chdir=chdir):
        if directory not in directories:
            directories.append(directory)
    for directory in directories:
        problem = _ensure_dir(directory)
        if problem:
            raise ValueError(problem)
    return directories


def _state_homes(state_path):
    """Legt Daten-, Cache-, Zustands- und Temporärordner der Sandbox an."""
    data_home = os.path.join(state_path, "data")
    cache_home = os.path.join(state_path, "cache")
    state_home = os.path.join(state_path, "state")
    tmp_home = os.path.join(state_path, "tmp")
    for directory in (data_home, cache_home, state_home, tmp_home):
        problem = _ensure_dir(directory)
        if problem:
            raise ValueError(problem)
    return data_home, cache_home, state_home, tmp_home


def _tool_devices(tools):
    """Listet die von den Werkzeugen benötigten Geräte ohne Wiederholungen."""
    devices = []
    for tool in tools:
        for device in TOOL_DEVICES.get(tool, []):
            if device not in devices:
                devices.append(device)
    return devices


def _base_arguments(executable, directories, project, chdir):
    """Fester Kopf: Lesewurzel, private Geräte, Isolation und Arbeitsverzeichnis."""
    argv = [
        executable,
        "--ro-bind",
        "/",
        "/",
        "--dev",
        "/dev",
        "--proc",
        "/proc",
        "--tmpfs",
        "/tmp",
    ]
    # /dev/shm (Bug B5) vor allen Bindungen: bubblewrap stapelt Mounts in
    # Argumentreihenfolge. Bindungen auf Pfade unter /dev/shm (z. B. ein
    # Rückfrageordner oder ein Projekt im Prüf-tmpfs) müssen in der
    # isolierten Ansicht ansetzen, sonst überschattet der frische Mount die
    # Bindung. Ohne Freigabe bleibt das Host-Verzeichnis aus (der Agent
    # konnte dort außerhalb der erlaubten Verzeichnisse schreiben); mit
    # Freigabe übernimmt die Bindungsschleife unten die Rolle.
    if "/dev/shm" not in directories:
        argv += ["--tmpfs", "/dev/shm"]
    argv += [
        "--unshare-pid",
        "--die-with-parent",
        "--new-session",
        "--chdir",
        os.path.abspath(os.path.expanduser(str(chdir))) if chdir else project,
    ]
    return argv


def _write_bindings(directories):
    """Bindet die Schreibziele; die opencode-Ablage erscheint als ``/tmp/opencode``."""
    opencode_target = normalize_dir(SANDBOX_OPENCODE_DIR)
    opencode_backing = normalize_dir(OPENCODE_STATE_ROOT)
    argv = []
    for directory in directories:
        if os.path.realpath(directory) == opencode_backing:
            # Die opencode-CLI erwartet den festen Pfad /tmp/opencode; die
            # Quelle liegt aber pro Instanz unter /dev/shm (Quelle != Ziel),
            # damit kein geteilter Host-Ordner beschrieben wird (F1-1/F1-2).
            # Listet jemand die Backing-Wurzel selbst als Schreibverzeichnis,
            # erscheint sie in der Sandbox unter /tmp/opencode (Alias, nicht
            # an ihrem Host-Pfad).
            argv += ["--bind", opencode_backing, opencode_target]
        else:
            argv += ["--bind", directory, directory]
    return argv


def _runtime_bindings(questions, autonomous, directories):
    """Bindet den Rückfrageordner schreibbar; der Autonomiezustand bleibt lesbar."""
    argv = []
    # Rückfragen des Agenten (F16): nur der eigene Unterordner ist
    # beschreibbar, nicht der Laufzeitordner mit Token, Protokollen und
    # Laufregister. Die Bindung steht vor dem Schreibschutz von /tmp, weil
    # bubblewrap den Einhängepunkt im privaten tmpfs anlegen muss; ein
    # Laufzeitordner unter /tmp bleibt dadurch erreichbar, während der übrige
    # Inhalt von /tmp schreibgeschützt wird.
    if questions and questions not in directories:
        argv += ["--bind", questions, questions]
    # Der Autonomiezustand steuert das Warten des Agenten; er bleibt lesbar,
    # darf aber aus der Sandbox nicht verändert werden (B17).
    if autonomous:
        argv += ["--ro-bind-try", autonomous, autonomous]
    return argv


def _guard_bindings(directories, project):
    """Schützt ``/tmp`` und die projektseitige Sandbox-Konfiguration vor Schreiben."""
    argv = []
    # /tmp ist ein privater tmpfs, aber kein erlaubtes Schreibziel. Nach dem
    # Binden der erlaubten Verzeichnisse wird er wieder schreibgeschützt;
    # Werkzeuge legen Temporärdateien über TMPDIR im Zustandsordner ab.
    if "/tmp" not in directories:
        argv += ["--remount-ro", "/tmp"]
    # .vibe/project.env und .vibe/permissions.json steuern die Sandbox des
    # nächsten Laufs. Ein schreibender Agent dürfte sie nicht ändern, sonst
    # könnte er seine eigene Grenze für spätere Läufe aufheben.
    vibe_dir = os.path.join(project, ".vibe")
    if project in directories and os.path.isdir(vibe_dir):
        argv += ["--ro-bind", vibe_dir, vibe_dir]
    return argv


def _device_bindings(devices):
    """Bindet die für die Werkzeuge nötigen Geräte, sofern der Host sie hat."""
    argv = []
    for device in devices:
        argv += ["--dev-bind-try", device, device]
    return argv


def _credential_bindings(data_home, state_path):
    """Bindet Anmeldedaten lesend und richtet Pis beschreibbaren Agentenordner ein."""
    argv = []
    auth = os.path.expanduser("~/.local/share/opencode/auth.json")
    if os.path.isfile(auth):
        target = os.path.join(data_home, "opencode", "auth.json")
        problem = _ensure_dir(os.path.dirname(target))
        if problem:
            raise ValueError(problem)
        argv += ["--ro-bind", auth, target]
    # Pi folgt nicht XDG_*: Es liest und schreibt sein Agentenverzeichnis
    # unter ``~/.pi/agent`` — auch im Print-Modus mit ``--no-session``
    # (Sperrdatei ``trust.json.lock`` beim Lesen der Vertrauensliste;
    # Bug B4). Das Wurzel-Dateisystem der Sandbox ist nur lesend; Pi
    # erhält deshalb hier den eigenen, beschreibbaren Agentenordner unter
    # dem Zustandsort. Die Umgebungsvariable ``PI_CODING_AGENT_DIR`` ist
    # die von Pi auswertbare Umleitung. Eine bereits umgebungsseitig
    # gesetzte Belegung überschreibt die Sandbox bewusst, damit die
    # Schreibgrenze deterministisch bleibt.
    pi_agent = os.path.join(state_path, "pi", "agent")
    problem = _ensure_dir(pi_agent)
    if problem:
        raise ValueError(problem)
    argv += ["--setenv", "PI_CODING_AGENT_DIR", pi_agent]
    # Anmeldedaten der Modellprovider liegen in ``~/.pi/agent/auth.json``.
    # Ohne Lesegabe bleibt Pi ohne Provider; die Datei wird in den
    # Agentenordner nur lesend gebunden, damit Pi sie nicht über die
    # Sandbox-Grenze hinaus verändern kann. Fehlt sie, startet Pi ohne
    # Anmeldung; der Lauf endet dann sichtbar mit der Meldung von Pi, dass
    # keine Modelle verfügbar sind.
    pi_auth = os.path.expanduser("~/.pi/agent/auth.json")
    if os.path.isfile(pi_auth):
        argv += ["--ro-bind", pi_auth, os.path.join(pi_agent, "auth.json")]
    return argv


def _environment_arguments(data_home, cache_home, state_home, tmp_home):
    """Setzt die Sandbox-Umgebung und schließt die Optionen mit ``--`` ab."""
    # AP6 (T-BR2): Marker für jeden in der Sandbox gestarteten Prozess. Die
    # Endprüfung erkennt damit eine verschachtelte Sandbox (bwrap kann in
    # dieser Umgebung keine weitere Benutzernamensraum anlegen) und überspringt
    # bwrap-abhängige Fälle mit Begründung. Nur innerhalb der Sandbox gesetzt;
    # außerhalb bleibt die Variable unberührt, das Verhalten ändert sich nicht.
    return [
        "--setenv",
        "VIBE_SANDBOX_ACTIVE",
        "1",
        "--setenv",
        "XDG_DATA_HOME",
        data_home,
        "--setenv",
        "XDG_CACHE_HOME",
        cache_home,
        "--setenv",
        "XDG_STATE_HOME",
        state_home,
        "--setenv",
        "TMPDIR",
        tmp_home,
        "--",
    ]


def bwrap_argv(
    project,
    command,
    bwrap=None,
    runtime=None,
    extra_write_dirs=(),
    chdir=None,
    project_read_only=False,
):
    """Baut die bubblewrap-Argumentliste; verändert keine Projektdateien.

    ``runtime`` bindet ausschließlich den Rückfrageordner ``questions``
    beschreibbar ein (F16); ``autonomous.json`` bleibt nur lesbar. Der
    restliche Laufzeitordner mit Protokollen, Token und Laufregister bleibt
    unerreichbar; ohne ``runtime`` entstehen keine Bindungen.
    ``extra_write_dirs`` sind zusätzlich beschreibbar (z. B. die Paket-
    Arbeitskopie), ``chdir`` überschreibt das Arbeitsverzeichnis der Sandbox.
    ``project_read_only`` nimmt das Projekt selbst aus den Schreibzielen und
    bindet vom Git-Zustand nur ``objects``, ``refs``, ``logs`` und den
    Git-Ordner einer verknüpften Arbeitskopie. Ohne die neuen Angaben bleibt
    die Argumentliste unverändert.
    """
    if not command:
        raise ValueError("Kein Befehl angegeben")
    state = status(project, project_read_only=project_read_only)
    if not state["enabled"]:
        raise ValueError("Sandbox ist aus")
    if state["error"]:
        raise ValueError(state["error"])
    executable = bwrap or state["bwrap"]
    if not _bwrap_ok(executable):
        raise ValueError(
            "bubblewrap (bwrap) fehlt oder ist nicht ausführbar; "
            "die Sandbox bricht ab, statt ohne Schutz zu starten."
        )
    questions, autonomous = _runtime_paths(runtime)
    directories = _write_directories(state, project, chdir, extra_write_dirs)
    data_home, cache_home, state_home, tmp_home = _state_homes(state["state_dir"])
    # AP1: Vor dem bwrap-Aufbau die sandbox-lokale opencode-DB vorbereiten.
    # Die Host-DB bleibt readonly; die Sandbox schreibt in ihre eigene Kopie.
    _seed_opencode_credentials(data_home)

    argv = _base_arguments(executable, directories, state["project"], chdir)
    argv += _write_bindings(directories)
    argv += _runtime_bindings(questions, autonomous, directories)
    argv += _guard_bindings(directories, state["project"])
    argv += _device_bindings(_tool_devices(state["tools"]))
    argv += _credential_bindings(data_home, state["state_dir"])
    argv += _environment_arguments(data_home, cache_home, state_home, tmp_home)
    argv += list(command)
    return argv


def run(
    project,
    command,
    runtime=None,
    extra_write_dirs=(),
    chdir=None,
    project_read_only=False,
):
    """Führt den Befehl aus; bei aktiver Sandbox ausschließlich über bwrap."""
    if not command:
        print("Kein Befehl angegeben.", file=sys.stderr)
        return 2
    state = status(project)
    if not state["enabled"]:
        try:
            os.execvpe(command[0], list(command), os.environ)
        except OSError as error:
            print("Befehl nicht ausführbar: " + str(error), file=sys.stderr)
            return 2
    checked = check(project)
    if not checked["ok"]:
        print(checked["message"], file=sys.stderr)
        return 2
    # AP6: Jeder Sandbox-Start (Agent und privater Server) begrenzt zuvor den
    # angesammelten temporären Zustand; status/check/--print-command ändern
    # dagegen nichts.
    trim_state(state["state_dir"])
    runtime = runtime if runtime is not None else runtime_dir()
    if runtime:
        problem = _ensure_dir(
            os.path.join(os.path.abspath(os.path.expanduser(str(runtime))), "questions")
        )
        if problem:
            # Ohne Rückfrageordner bleibt der Lauf möglich, aber der Agent
            # kann keine Rückfrage stellen; das wird ausdrücklich gemeldet.
            print("Rückfragen nicht verfügbar: " + problem, file=sys.stderr)
            runtime = ""
    try:
        argv = bwrap_argv(
            project,
            command,
            runtime=runtime,
            extra_write_dirs=extra_write_dirs,
            chdir=chdir,
            project_read_only=project_read_only,
        )
    except ValueError as error:
        print(str(error), file=sys.stderr)
        return 2
    try:
        os.execvpe(argv[0], argv, os.environ)
    except OSError as error:
        print("bubblewrap nicht ausführbar: " + str(error), file=sys.stderr)
        return 2
    # execvpe ersetzt das Prozessbild; ein Ende im selben Pythonprozess gibt
    # es nicht. Diese Rückgabe ist konsistenzhalber vorhanden.
    return 2


def _print_status(state):
    print(
        "Sandbox für "
        + os.path.basename(state["project"])
        + ": "
        + ("an" if state["enabled"] else "aus")
    )
    print("bubblewrap:", state["bwrap"] or "fehlt")
    print("Build-Werkzeuge:", " ".join(state["tools"]) or "(keine)")
    if state["missing_tools"]:
        print("Fehlende Werkzeuge:", ", ".join(state["missing_tools"]))
    print("Schreibverzeichnisse:")
    for directory in state["write_dirs"]:
        print("  " + directory)
    print("opencode-Zustand:", state["state_dir"])
    if state["error"]:
        print("Fehler:", state["error"])
    print(
        "Grenze: Schreiben nur in diesen Verzeichnissen und Tool-Caches; "
        "/tmp ist privat und schreibgeschützt, Temporärdateien liegen im "
        "Zustandsordner. Netzwerk, MCP und Lesezugriffe bleiben verfügbar."
    )


def main(argv=None):
    """Kommandozeileneinstieg; Rückgabe ist der Prozessende-Code (siehe Modulkopf)."""
    arguments = list(sys.argv[1:] if argv is None else argv)
    if not arguments or arguments[0] in ("-h", "--help"):
        print(__doc__.strip())
        return 0
    project = os.path.abspath(os.path.expanduser(arguments.pop(0)))
    if not os.path.isdir(project):
        print("Projektordner fehlt: " + project, file=sys.stderr)
        return 2
    as_json = False
    do_check = False
    print_command = False
    enabled_only = False
    remove_state_only = False
    runtime_opt = None
    chdir_opt = None
    extra_dirs = []
    project_read_only = False
    command = []
    while arguments:
        argument = arguments.pop(0)
        if argument == "--":
            command = arguments
            break
        if argument in ("--runtime", "--chdir", "--write-dir"):
            if not arguments:
                print("Wert fehlt für " + argument, file=sys.stderr)
                return 2
            value = arguments.pop(0)
            if argument == "--runtime":
                runtime_opt = value
            elif argument == "--chdir":
                chdir_opt = value
            else:
                extra_dirs.append(value)
        elif argument == "--json":
            as_json = True
        elif argument == "--check":
            do_check = True
        elif argument == "--enabled":
            enabled_only = True
        elif argument == "--print-command":
            print_command = True
        elif argument == "--project-read-only":
            project_read_only = True
        elif argument == "--remove-state":
            remove_state_only = True
        elif argument in ("-h", "--help"):
            print(__doc__.strip())
            return 0
        else:
            print("Unbekannte Option: " + argument, file=sys.stderr)
            return 2
    if remove_state_only:
        remove_state(project)
        return 0
    if enabled_only:
        enabled = status(project)["enabled"]
        print("on" if enabled else "off")
        return 0 if enabled else 1
    if do_check:
        result = check(project)
        if as_json:
            print(json.dumps(result, ensure_ascii=False, indent=1))
        else:
            print(result["message"])
        return 0 if result["ok"] else 1
    if print_command:
        if not command:
            print("Kein Befehl angegeben.", file=sys.stderr)
            return 2
        state = status(project, project_read_only=project_read_only)
        runtime = runtime_opt if runtime_opt is not None else runtime_dir()
        if runtime:
            problem = _ensure_dir(
                os.path.join(os.path.abspath(os.path.expanduser(str(runtime))), "questions")
            )
            if problem:
                print("Rückfragen nicht verfügbar: " + problem, file=sys.stderr)
                runtime = ""
        try:
            if state["enabled"]:
                print(
                    shlex.join(
                        bwrap_argv(
                            project,
                            command,
                            runtime=runtime,
                            extra_write_dirs=extra_dirs,
                            chdir=chdir_opt,
                            project_read_only=project_read_only,
                        )
                    )
                )
            else:
                print(shlex.join(command))
        except ValueError as error:
            print(str(error), file=sys.stderr)
            return 2
        return 0
    if not command:
        state = status(project, project_read_only=project_read_only)
        if as_json:
            print(json.dumps(state, ensure_ascii=False, indent=1))
        else:
            _print_status(state)
        return 0
    return run(
        project,
        command,
        runtime=runtime_opt,
        extra_write_dirs=extra_dirs,
        chdir=chdir_opt,
        project_read_only=project_read_only,
    )


if __name__ == "__main__":
    sys.exit(main())
