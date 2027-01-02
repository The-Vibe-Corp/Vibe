#!/usr/bin/env python3
"""Gemeinsame Storage-Schicht für Konfigurationen und Agenten (V-005).

Die Dateien von vibe (Agenten, MCP-Konfigurationen, Projektlisten, Profile)
werden über eine einzige Schicht geschrieben:

* Schreiben über eine temporäre Datei im Zielordner, ``fsync`` und
  ``os.replace``. Ein abgebrochener Schreibvorgang hinterlässt höchstens eine
  temporäre Datei, nie eine halb geschriebene Zieldatei.
* Eine Sperrdatei (``flock``) serialisiert Schreibvorgänge. Zusätzlich wird
  eine erwartete Prüfsumme geprüft, sodass eine Änderung zwischen Lesen und
  Schreiben als Konflikt erkannt wird statt still überschrieben zu werden.
* Sicherungen erhalten Namen aus Zeitstempel, Mikrosekunden, Zufallsteil und
  einem Zähler und werden mit ``O_EXCL`` angelegt. Zwei Sicherungen im selben
  Augenblick können sich daher nicht überschreiben.
* Wiederherstellung schreibt die Sicherung atomar zurück und legt vorher eine
  Sicherung des aktuellen Stands an.

Wichtig: Auf FUSE-/NTFS-/Netz-Dateisystemen sind atomare Ersetzungen und
Unix-Dateirechte nicht garantiert. ``filesystem_notes()`` liefert den
tatsächlichen Dateisystemtyp und eine ehrliche Einordnung; die Schicht
verspricht dort weder Atomarität noch Rechtewirkung. Die gleiche Vorsicht
gilt für ``flock``: Fehlt es, bleibt die Prüfsummenkontrolle, aber keine
gegenseitige Ausschließung.
"""

import contextlib
import hashlib
import os
import re
import secrets
import stat
import tempfile
import threading
import time
from collections.abc import Iterator
from typing import Any, Optional

# flock ist nicht überall verfügbar (Import auf Nicht-POSIX, Fehlen auf manchen
# Dateisystemen). Fehlt es, bleibt die Prüfsummenkontrolle bestehen, aber ohne
# gegenseitige Ausschließung; deshalb wird der Import bewusst abgefangen.
fcntl: Any
try:
    import fcntl
except ImportError:  # pragma: no cover - Umgebung ohne flock (z. B. Windows)
    fcntl = None

TMP_PREFIX = ".vibe-"
TMP_SUFFIX = ".tmp"
LOCK_DIR_ENV = "VIBE_STORAGE_LOCK_DIR"

# Gültige Branch-Namen (Git-Refname-Teilmenge): kein führendes "-", keine
# Punkte-Sequenz, kein ".lock"-Ende, keine Leer- oder Steuerzeichen. Die
# Prüfung liegt hier, weil vibe_github und vibe_runs sie gemeinsam brauchen.
BRANCH_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._/-]*$")


def valid_branch_name(value):
    """Prüft einen Branch-Namen; normalisiert ihn nicht, sondern meldet Gültigkeit."""
    text = str(value or "").strip()
    return bool(
        text
        and BRANCH_RE.match(text)
        and ".." not in text
        and not text.endswith((".lock", "/", "."))
    )


# Dateisysteme, bei denen eine Ersetzung im selben Ordner als atomar gilt und
# Unix-Dateirechte wirken (lokale Linux-Dateisysteme).
ATOMIC_FILESYSTEMS = {
    "ext2",
    "ext3",
    "ext4",
    "xfs",
    "btrfs",
    "f2fs",
    "jfs",
    "reiserfs",
    "tmpfs",
    "ramfs",
    "zfs",
    "overlay",
    "bcachefs",
    "nilfs2",
}
# Dateisysteme ohne verlässliche Unix-Rechte bzw. ohne garantierte Atomarität.
UNSAFE_PREFIXES = (
    "fuse",
    "ntfs",
    "cifs",
    "smb",
    "nfs",
    "vfat",
    "exfat",
    "9p",
    "sshfs",
    "davfs",
    "afs",
    "ceph",
    "glusterfs",
    "lustre",
    "webdav",
)


class StorageError(Exception):
    """Basisfehler der Storage-Schicht."""


class ConcurrentChangeError(StorageError, ValueError):
    """Die Datei wurde seit dem Lesen verändert (oder entfernt/angelegt)."""


class BackupError(StorageError):
    """Eine Sicherung konnte nicht gelesen oder angelegt werden."""


class _Missing:
    """Sentinel: Die Datei darf zum Schreibzeitpunkt nicht existieren."""

    def __repr__(self) -> str:
        return "MISSING"

    def __bool__(self) -> bool:
        return False


MISSING = _Missing()


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def digest_bytes(data: Any) -> str:
    """SHA-256 über Rohbytes."""
    return _sha(bytes(data))


def file_digest(path: str) -> Optional[str]:
    """SHA-256 der Datei oder ``None``, wenn sie nicht existiert."""
    try:
        with open(path, "rb") as handle:
            digest = hashlib.sha256()
            for chunk in iter(lambda: handle.read(1024 * 1024), b""):
                digest.update(chunk)
        return digest.hexdigest()
    except FileNotFoundError:
        return None


def read_snapshot(path: str, encoding: str = "utf-8", errors: str = "replace") -> "Snapshot":
    """Liest eine Datei unverändert als Bytes und Text mit Prüfsumme.

    ``text`` wird ohne Zeilenenden-Umwandlung dekodiert; ``data`` enthält die
    Rohbytes für Sicherungen. Nicht vorhandene Dateien liefern
    ``exists=False``, ``digest=None`` und ``text=None``.
    """
    try:
        with open(path, "rb") as handle:
            data = handle.read()
        info = os.stat(path)
    except FileNotFoundError:
        return Snapshot(
            path=os.fspath(path), exists=False, digest=None, size=0, mode=None, data=b"", text=None
        )
    return Snapshot(
        path=os.fspath(path),
        exists=True,
        digest=_sha(data),
        size=len(data),
        mode=stat.S_IMODE(info.st_mode),
        data=data,
        text=data.decode(encoding, errors),
    )


class Snapshot:
    """Zustand einer Datei zu einem Zeitpunkt."""

    __slots__ = ("path", "exists", "digest", "size", "mode", "data", "text")

    def __init__(
        self,
        path: str,
        exists: bool,
        digest: Optional[str],
        size: int,
        mode: Optional[int],
        data: bytes,
        text: Optional[str],
    ) -> None:
        self.path = path
        self.exists = exists
        self.digest = digest
        self.size = size
        self.mode = mode
        self.data = data
        self.text = text

    def __repr__(self) -> str:
        return (
            f"Snapshot(path={self.path!r}, exists={self.exists!r}, "
            f"digest={self.digest!r}, size={self.size!r})"
        )

    def as_dict(self) -> dict[str, Any]:
        """Kennungen für Protokolle und Oberfläche: Pfad, Existenz, Prüfsumme."""
        return {"path": self.path, "exists": self.exists, "digest": self.digest, "size": self.size}


def expected_digest(value: Any) -> Any:
    """Normalisiert ``expected`` auf ``None``, ``MISSING`` oder einen Hash."""
    if value is None or value is MISSING:
        return value
    if isinstance(value, Snapshot):
        return value.digest if value.exists else MISSING
    return str(value)


def check_expected(path: str, current: Snapshot, expected: Any) -> None:
    """Prüft eine erwartete Prüfsumme gegen den aktuellen Snapshot."""
    expected = expected_digest(expected)
    if expected is None:
        return
    if expected is MISSING:
        if current.exists:
            raise ConcurrentChangeError(
                "Datei existiert bereits und wurde nicht überschrieben: " + str(path)
            )
        return
    if not current.exists:
        raise ConcurrentChangeError("Datei wurde zwischenzeitlich entfernt: " + str(path))
    if current.digest != expected:
        raise ConcurrentChangeError("Datei wurde zwischenzeitlich geändert: " + str(path))


def _lock_uid() -> Any:
    getuid = getattr(os, "getuid", None)
    if getuid is None:
        return "user"
    try:
        return getuid()
    except OSError:  # pragma: no cover - getuid liefert auf POSIX immer eine Zahl
        return "user"


def _usable_lock_base(candidate: str) -> bool:
    """Wahr, wenn ``candidate`` ein vorhandener, beschreibbarer Ordner ist."""
    if not candidate or not os.path.isabs(candidate):
        return False
    try:
        info = os.stat(candidate)
    except OSError:
        return False
    if not stat.S_ISDIR(info.st_mode):
        return False
    return os.access(candidate, os.W_OK)


def _lock_base(uid: Any) -> str:
    """Erster brauchbarer Ablageort für Sperrdateien außerhalb des Arbeitsbaums."""
    candidates = []
    xdg = os.environ.get("XDG_RUNTIME_DIR")
    if xdg:
        candidates.append(xdg)
    candidates.extend((f"/run/user/{uid}", "/dev/shm", "/tmp"))
    for candidate in candidates:
        if _usable_lock_base(candidate):
            return candidate
    return tempfile.gettempdir()


def lock_dir() -> str:
    """Ordner für Sperrdateien; per Umgebung überschreibbar (Tests).

    Ohne ``VIBE_STORAGE_LOCK_DIR`` liegt der Ordner auf einem flüchtigen,
    zentralen Dateisystem (``XDG_RUNTIME_DIR``, ``/run/user/<uid>``,
    ``/dev/shm`` oder ``/tmp``) und nicht unter einem worktree-lokalen
    ``TMPDIR``. Er verschwindet damit mit dem Reboot bzw. dem tmpfs.
    """
    value = os.environ.get(LOCK_DIR_ENV)
    if value:
        return value
    uid = _lock_uid()
    return os.path.join(_lock_base(uid), f"vibe-storage-locks-{uid}")


def prune_locks(max_age: Optional[float] = 3600.0, dry_run: bool = False) -> dict[str, Any]:
    """Entfernt Sperrdateien, deren ``flock`` nicht gehalten wird.

    Es werden ausschließlich reguläre Dateien mit der Endung ``.lock``
    betrachtet. Eine Datei, deren Sperre nicht exklusiv und nicht blockierend
    erworben werden kann, gilt als gehalten und bleibt unangetastet. Vor dem
    Löschen wird geprüft, dass der Pfad noch auf denselben Inode zeigt wie der
    geöffnete Deskriptor; eine zwischenzeitlich ersetzte Datei bleibt stehen.
    ``max_age`` in Sekunden überspringt jüngere Dateien; ``None`` hebt die
    Altersgrenze auf. ``dry_run`` meldet nur, ohne zu löschen.
    """
    directory = lock_dir()
    result: dict[str, Any] = {
        "directory": directory,
        "dry_run": dry_run,
        "removed": [],
        "kept": [],
        "skipped": [],
    }
    try:
        names = os.listdir(directory)
    except OSError:
        return result
    for name in sorted(names):
        if not name.endswith(".lock"):
            continue
        path = os.path.join(directory, name)
        try:
            info = os.lstat(path)
        except OSError:
            continue
        if not stat.S_ISREG(info.st_mode):
            continue
        if max_age is not None and time.time() - info.st_mtime < max_age:
            result["skipped"].append(name)
            continue
        if dry_run:
            result["removed"].append(name)
            continue
        if fcntl is None:
            result["skipped"].append(name)
            continue
        try:
            fd = os.open(path, os.O_RDWR)
        except OSError:
            continue
        try:
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except OSError:
                result["kept"].append(name)
                continue
            try:
                current = os.lstat(path)
                opened = os.fstat(fd)
                same = (
                    stat.S_ISREG(current.st_mode)
                    and current.st_dev == opened.st_dev
                    and current.st_ino == opened.st_ino
                )
                if not same:
                    result["skipped"].append(name)
                    continue
                try:
                    os.unlink(path)
                except OSError:
                    result["skipped"].append(name)
                    continue
                result["removed"].append(name)
            finally:
                try:
                    fcntl.flock(fd, fcntl.LOCK_UN)
                except OSError:
                    pass
        finally:
            try:
                os.close(fd)
            except OSError:
                pass
    return result


@contextlib.contextmanager
def locked(path: str) -> Iterator[bool]:
    """Serialisiert Schreibvorgänge auf ``path`` (best effort, ohne Shell).

    ``flock`` ist auf lokalen Dateisystemen verfügbar. Fehlt es (z. B. auf
    einem FUSE-Mount), wird ohne Sperre weitergearbeitet; die Prüfsummen-
    kontrolle bleibt bestehen. Es wird niemals Atomarität zugesichert, die das
    Dateisystem nicht bietet.
    """
    directory = lock_dir()
    try:
        os.makedirs(directory, exist_ok=True)
        os.chmod(directory, 0o700)
    except OSError:
        pass
    key = hashlib.sha256(os.path.realpath(path).encode("utf-8", "surrogateescape")).hexdigest()
    lock_path = os.path.join(directory, key + ".lock")
    if fcntl is None:
        try:
            lock_fd = os.open(lock_path, os.O_CREAT | os.O_RDWR, 0o600)
        except OSError:
            lock_fd = None
        try:
            yield False
        finally:
            if lock_fd is not None:
                try:
                    os.close(lock_fd)
                except OSError:
                    pass
        return
    fd: Optional[int] = None
    held = False
    for attempt in range(8):
        try:
            fd = os.open(lock_path, os.O_CREAT | os.O_RDWR, 0o600)
        except OSError:
            fd = None
            break
        try:
            fcntl.flock(fd, fcntl.LOCK_EX)
        except OSError:
            held = False
            break
        try:
            current = os.stat(lock_path)
            opened = os.fstat(fd)
            same = current.st_dev == opened.st_dev and current.st_ino == opened.st_ino
        except OSError:
            same = False
        if same:
            held = True
            break
        # Die Datei wurde während des Wartens ersetzt oder entfernt; die
        # Sperre auf dem alten Inode schützt keinen Schreiber mehr.
        if attempt == 7:
            # Best effort: nach acht Versuchen mit der letzten Sperre fortfahren.
            held = True
            break
        try:
            fcntl.flock(fd, fcntl.LOCK_UN)
        except OSError:
            pass
        try:
            os.close(fd)
        except OSError:
            pass
        fd = None
    if fd is None:
        yield False
        return
    try:
        yield held
    finally:
        if held:
            try:
                fcntl.flock(fd, fcntl.LOCK_UN)
            except OSError:
                pass
        try:
            os.close(fd)
        except OSError:
            pass


# Prozesslebenslange Laufzeitsperren: Ein Dashboard hält den Lock bis zum
# Prozessende; andere Prozesse erkennen den Konflikt über den gehaltenen
# ``flock``. Die Registry verhindert, dass derselbe Prozess denselben Lock
# mehrfach öffnet (wiederholte Aufrufe von ``prepare_runtime``).
_RUNTIME_LOCKS: dict[str, Optional[int]] = {}
_RUNTIME_LOCKS_GUARD = threading.Lock()


def _runtime_lock_key(path: Any) -> str:
    return os.path.realpath(os.path.abspath(os.fspath(path)))


def runtime_lock_path(runtime: Any) -> str:
    """Pfad der prozesslebenslangen Laufzeitsperre für ``runtime``."""
    return os.path.join(os.fspath(runtime), "runtime.lock")


def _held_lock_owned(path: Any) -> bool:
    key = _runtime_lock_key(path)
    with _RUNTIME_LOCKS_GUARD:
        return key in _RUNTIME_LOCKS


def acquire_held_lock(path: Any) -> bool:
    """Erwirbt eine exklusive, prozesslebenslange ``flock``-Sperre.

    Ein bereits von diesem Prozess gehaltener Lock gilt als reentrant und
    liefert ``True``. Ein fremder Halter oder ein Dateifehler liefert
    ``False``. Ohne ``fcntl`` (z. B. Windows) wird nur ein Platzhalter
    registriert; die Sperre ist dann best effort.
    """
    key = _runtime_lock_key(path)
    with _RUNTIME_LOCKS_GUARD:
        if key in _RUNTIME_LOCKS:
            return True
        parent = os.path.dirname(key)
        if fcntl is None:
            try:
                if parent:
                    os.makedirs(parent, exist_ok=True)
                placeholder = os.open(key, os.O_CREAT | os.O_RDWR, 0o600)
                os.close(placeholder)
            except OSError:
                pass
            _RUNTIME_LOCKS[key] = None
            return True
        opened: Optional[int] = None
        try:
            if parent:
                os.makedirs(parent, exist_ok=True)
            opened = os.open(key, os.O_CREAT | os.O_RDWR, 0o600)
            try:
                os.chmod(key, 0o600)
            except OSError:
                pass
            fcntl.flock(opened, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            if opened is not None:
                try:
                    os.close(opened)
                except OSError:
                    pass
            return False
        _RUNTIME_LOCKS[key] = opened
        return True


def release_held_lock(path: Any) -> bool:
    """Gibt eine von diesem Prozess gehaltene Laufzeitsperre frei.

    Idempotent: Ein nicht (mehr) gehaltener Lock liefert ``False``. Die
    Sperrdatei bleibt bestehen; entscheidend ist der ``flock``-Zustand.
    """
    key = _runtime_lock_key(path)
    with _RUNTIME_LOCKS_GUARD:
        if key not in _RUNTIME_LOCKS:
            return False
        fd = _RUNTIME_LOCKS.pop(key)
        if fd is not None:
            if fcntl is not None:
                try:
                    fcntl.flock(fd, fcntl.LOCK_UN)
                except OSError:
                    pass
            try:
                os.close(fd)
            except OSError:
                pass
        return True


def _probe_foreign_lock(key: str) -> bool:
    """Prüft per ``flock``, ob ein anderer Prozess ``key`` hält.

    Die Datei wird nie angelegt; ein fehlender Pfad bedeutet keine Sperre.
    Öffnungsfehler werden vorsichtig als gehalten gemeldet.
    """
    try:
        fd = os.open(key, os.O_RDWR)
    except FileNotFoundError:
        return False
    except OSError:
        return True
    try:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            return True
        try:
            fcntl.flock(fd, fcntl.LOCK_UN)
        except OSError:
            pass
        return False
    finally:
        try:
            os.close(fd)
        except OSError:
            pass


def held_lock_active(path: Any) -> bool:
    """Wahr, wenn die Laufzeitsperre von diesem oder einem anderen Prozess
    gehalten wird.

    Die Datei wird nie angelegt: Fehlt sie, ist keine Sperre aktiv. Ein
    unerwarteter Öffnungsfehler wird vorsichtig als aktiv gemeldet. Ohne
    ``fcntl`` gilt die Sperre fail-closed als aktiv.
    """
    key = _runtime_lock_key(path)
    with _RUNTIME_LOCKS_GUARD:
        if key in _RUNTIME_LOCKS:
            return True
    if fcntl is None:
        return True
    return _probe_foreign_lock(key)


def held_lock_foreign(path: Any) -> bool:
    """Wahr, wenn ein anderer Prozess die Laufzeitsperre hält.

    Der eigene Registry-Eintrag dieses Prozesses zählt nicht als fremde
    Sperre. Ohne ``fcntl`` wird keine automatische Wiederherstellung erlaubt:
    Die Funktion liefert dann fail-closed ``True``.
    """
    key = _runtime_lock_key(path)
    if fcntl is None:
        return True
    with _RUNTIME_LOCKS_GUARD:
        if key in _RUNTIME_LOCKS:
            return False
    return _probe_foreign_lock(key)


def fsync_dir(directory: str) -> None:
    """Sichert den Verzeichniseintrag nach ``os.replace`` (best effort).

    Auf Dateisystemen ohne verlässliche Atomarität (FUSE/NTFS) ist die
    Wirkung nicht garantiert; ein unlesbarer oder fehlender Ordner kehrt
    still zurück, statt den Schreibvorgang zu verwerfen.
    """
    try:
        fd = os.open(directory, os.O_RDONLY)
    except OSError:
        return
    try:
        os.fsync(fd)
    except OSError:
        pass
    finally:
        os.close(fd)


def _stage_bytes(directory: str, data: bytes, mode: int) -> str:
    """Schreibt ``data`` in eine temporäre Datei und liefert deren Pfad.

    Fängt keine Ausnahme; ein Fehler propagiert unverändert. Scheitert der
    Aufbau, entfernt das ``finally`` die temporäre Datei best effort über
    :func:`discard_quiet`; ein Aufräumfehler verdeckt den Originalfehler
    nicht.
    """
    fd, tmp = tempfile.mkstemp(prefix=TMP_PREFIX, suffix=TMP_SUFFIX, dir=directory)
    ok = False
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        os.chmod(tmp, mode)
        ok = True
        return tmp
    finally:
        if not ok:
            discard_quiet(tmp)


def discard_quiet(target: str) -> None:
    """Entfernt eine temporäre Datei; Dateisystemfehler bleiben unbeachtet.

    Bewusster Fallback-Aufräumhelfer für Fehlerpfade: Auch wenn das Löschen
    der temporären Datei scheitert (Rechte, FUSE), zählt die Ausnahme, zu
    der er letztlich aufgerufen wurde, und wird nicht verdeckt.
    """
    try:
        os.unlink(target)
    except OSError:
        pass


def stage_bytes(path: str, data: Any, mode: Optional[int] = None) -> str:
    """Schreibt Rohbytes in eine temporäre Datei neben ``path`` (ohne Ersetzen).

    Öffentlich, damit ein abgebrochener Schreibvorgang testbar ist: Die
    Zieldatei bleibt unverändert, bis ``commit_staged`` aufgerufen wird.
    """
    path = os.fspath(path)
    directory = os.path.dirname(os.path.abspath(path))
    os.makedirs(directory, exist_ok=True)
    if mode is None:
        current = read_snapshot(path)
        mode = current.mode if current.exists and current.mode is not None else 0o644
    return _stage_bytes(directory, bytes(data), mode)


def stage_text(path: str, text: str, encoding: str = "utf-8", mode: Optional[int] = None) -> str:
    """Schreibt Text mit dem Encoding ``encoding`` in eine temporäre Datei.

    Codiert ``text`` und legt die temporäre Datei über :func:`stage_bytes`
    an; die Zieldatei ändert sich nicht, bis ``commit_staged`` aufgerufen
    wird.
    """
    return stage_bytes(path, text.encode(encoding), mode=mode)


def discard_staged(staged: str) -> None:
    """Entfernt eine nicht übernommene temporäre Datei."""
    try:
        os.unlink(staged)
    except FileNotFoundError:
        pass


def commit_staged(staged: str, path: str, expected: Any = None, fsync: bool = True) -> Snapshot:
    """Ersetzt ``path`` durch eine zuvor geschriebene temporäre Datei.

    Fängt keine Ausnahme; scheitert ``os.replace``, propagiert der Fehler
    unverändert und das ``finally`` entfernt die gestagte Datei best effort
    über :func:`discard_quiet`; ein Aufräumfehler verdeckt den Originalfehler
    nicht.
    """
    path = os.fspath(path)
    directory = os.path.dirname(os.path.abspath(path))
    with locked(path):
        current = read_snapshot(path)
        check_expected(path, current, expected)
        replaced = False
        try:
            os.replace(staged, path)
            replaced = True
        finally:
            if not replaced:
                discard_quiet(staged)
        if fsync:
            fsync_dir(directory)
    return read_snapshot(path)


def _commit_locked(
    path: str, data: Any, expected: Any, mode: Optional[int]
) -> tuple[Snapshot, Snapshot]:
    """Ersetzen, während ``locked(path)`` bereits gehalten wird.

    Fängt keine Ausnahme; scheitert die erneute Erwartungsprüfung oder
    ``os.replace``, propagiert der Fehler unverändert und das ``finally``
    entfernt die gestagte Datei best effort über :func:`discard_quiet`; ein
    Aufräumfehler verdeckt den Originalfehler nicht.
    """
    directory = os.path.dirname(os.path.abspath(path))
    current = read_snapshot(path)
    check_expected(path, current, expected)
    if mode is None:
        mode = current.mode if current.exists and current.mode is not None else 0o644
    staged = _stage_bytes(directory, bytes(data), mode)
    replaced = False
    try:
        # Erneut prüfen: Auch ein Schreiber ohne diese Sperre wird erkannt.
        check_expected(path, read_snapshot(path), expected)
        os.replace(staged, path)
        replaced = True
    finally:
        if not replaced:
            discard_quiet(staged)
    fsync_dir(directory)
    return read_snapshot(path), current


def write_bytes(path: str, data: Any, expected: Any = None, mode: Optional[int] = None) -> Snapshot:
    """Schreibt Rohbytes atomar über eine temporäre Datei im Zielordner.

    ``expected`` ist ``None`` (keine Prüfung), ``MISSING`` (Datei darf nicht
    existieren), eine Prüfsumme oder ein :class:`Snapshot`. Bei Abweichung
    wird :class:`ConcurrentChangeError` ausgelöst und die Zieldatei bleibt
    unverändert. Die Rechte einer vorhandenen Datei bleiben erhalten.
    """
    path = os.fspath(path)
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    with locked(path):
        snapshot, _ = _commit_locked(path, data, expected, mode)
    return snapshot


def write_text(
    path: str,
    text: str,
    expected: Any = None,
    mode: Optional[int] = None,
    encoding: str = "utf-8",
) -> Snapshot:
    """Wie :func:`write_bytes`, aber für Text (ohne Zeilenenden-Umwandlung)."""
    return write_bytes(path, text.encode(encoding), expected=expected, mode=mode)


def write_text_with_backup(
    path: str,
    text: str,
    backup_dir: str,
    label: Optional[str] = None,
    expected: Any = None,
    mode: Optional[int] = None,
    encoding: str = "utf-8",
) -> tuple[Snapshot, Optional[str]]:
    """Sichert den bisherigen Inhalt und ersetzt die Datei atomar.

    Sicherung und Ersetzen liegen unter derselben Sperre, damit die Sicherung
    genau den Inhalt enthält, der ersetzt wurde. Liefert
    ``(neuer_snapshot, sicherungspfad_oder_None)``.
    """
    path = os.fspath(path)
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    data = text.encode(encoding)
    with locked(path):
        current = read_snapshot(path)
        check_expected(path, current, expected)
        backup = None
        if current.exists:
            backup = backup_bytes(path, current.data, backup_dir, label=label)
        snapshot, _ = _commit_locked(path, data, expected, mode)
    return snapshot, backup


# ---------- Sicherungen ----------
def _backup_stem(target: str, label: Optional[str]) -> tuple[str, str]:
    base = label or os.path.basename(os.fspath(target)) or "sicherung"
    base = re.sub(r"[^A-Za-z0-9_.-]+", "_", base).strip("._-") or "sicherung"
    ext = os.path.splitext(os.fspath(target))[1] or ".bak"
    if base.endswith(ext) and len(base) > len(ext):
        base = base[: -len(ext)]
    return base, ext


def _stamp(now: Optional[float] = None) -> tuple[str, str]:
    when = time.time() if now is None else float(now)
    return (
        time.strftime("%Y%m%d-%H%M%S", time.localtime(when)),
        f"{int((when % 1) * 1_000_000):06d}",
    )


def backup_bytes(
    target: str,
    data: Any,
    backup_dir: str,
    label: Optional[str] = None,
    now: Optional[float] = None,
    mode: int = 0o600,
) -> str:
    """Legt eine kollisionsfreie Sicherung der übergebenen Bytes an.

    Der Name enthält Zeitstempel, Mikrosekunden und einen Zufallsteil. Die
    Datei wird mit ``O_CREAT|O_EXCL`` angelegt; bei einer Kollision (gleicher
    Name) wird mit einem Zähler erneut versucht. ``mode=0600`` ist eine
    bestmögliche Einschränkung, keine Garantie auf FUSE/NTFS.

    Fängt keine Ausnahme; scheitert das Schreiben, propagiert der Fehler
    unverändert und das ``finally`` entfernt den Sicherungskandidaten best
    effort über :func:`discard_quiet`; ein Aufräumfehler verdeckt den
    Originalfehler nicht.
    """
    backup_dir = os.fspath(backup_dir)
    os.makedirs(backup_dir, exist_ok=True)
    try:
        os.chmod(backup_dir, 0o700)
    except OSError:
        pass
    stem, ext = _backup_stem(target, label)
    stamp, micro = _stamp(now)
    for attempt in range(100):
        suffix = f"-{attempt}" if attempt else ""
        name = f"{stem}-{stamp}-{micro}-{secrets.token_hex(2)}{suffix}{ext}"
        candidate = os.path.join(backup_dir, name)
        try:
            fd = os.open(candidate, os.O_WRONLY | os.O_CREAT | os.O_EXCL, mode)
        except FileExistsError:
            continue
        except OSError as error:
            raise BackupError(f"Sicherung nicht möglich ({backup_dir}): {error}") from error
        written = False
        try:
            with os.fdopen(fd, "wb") as handle:
                handle.write(bytes(data))
                handle.flush()
                os.fsync(handle.fileno())
            try:
                os.chmod(candidate, mode)
            except OSError:
                pass
            written = True
        finally:
            if not written:
                discard_quiet(candidate)
        fsync_dir(backup_dir)
        return candidate
    raise BackupError("Keine freie Sicherungsdatei nach 100 Versuchen in " + backup_dir)


def backup_file(
    path: str,
    backup_dir: str,
    label: Optional[str] = None,
    now: Optional[float] = None,
    mode: int = 0o600,
) -> str:
    """Sichert den aktuellen Inhalt einer vorhandenen Datei."""
    snapshot = read_snapshot(path)
    if not snapshot.exists:
        raise BackupError("Datei nicht gefunden, keine Sicherung möglich: " + str(path))
    return backup_bytes(path, snapshot.data, backup_dir, label=label, now=now, mode=mode)


def backup_text(
    target: str,
    text: str,
    backup_dir: str,
    label: Optional[str] = None,
    now: Optional[float] = None,
    mode: int = 0o600,
    encoding: str = "utf-8",
) -> str:
    """Sichert bekannten Text (z. B. den gerade gelesenen Agenteninhalt)."""
    return backup_bytes(target, text.encode(encoding), backup_dir, label=label, now=now, mode=mode)


def list_backups(backup_dir: str, label: Optional[str] = None) -> list[str]:
    """Sicherungsnamen im Ordner, aufsteigend (älteste zuerst)."""
    try:
        names = os.listdir(backup_dir)
    except FileNotFoundError:
        return []
    names = [
        name
        for name in names
        if not name.startswith(".") and os.path.isfile(os.path.join(backup_dir, name))
    ]
    if label:
        base = re.sub(r"[^A-Za-z0-9_.-]+", "_", label).strip("._-")
        prefixes = {base + "-"}
        stem, ext = os.path.splitext(base)
        if ext:
            prefixes.add(stem + "-")
        names = [name for name in names if any(name.startswith(p) for p in prefixes)]
    return sorted(names)


def _resolve_backup(backup_dir: str, name: str) -> str:
    base = os.path.realpath(backup_dir)
    candidate = os.path.realpath(os.path.join(base, os.fspath(name)))
    if os.path.dirname(candidate) != base:
        raise BackupError("Sicherung liegt nicht im Sicherungsordner: " + str(name))
    if not os.path.isfile(candidate):
        raise BackupError("Sicherung nicht gefunden: " + str(name))
    return candidate


def restore_backup(
    backup_dir: str, name: str, target: str, expected: Any = None, label: Optional[str] = None
) -> dict[str, Any]:
    """Stellt eine Sicherung atomar wieder her.

    Vor dem Zurückschreiben wird der aktuelle Stand als neue Sicherung
    abgelegt, damit die Wiederherstellung selbst rückgängig gemacht werden
    kann. ``expected`` schützt zusätzlich vor einer zwischenzeitlichen
    Änderung der Zieldatei.
    """
    source = _resolve_backup(backup_dir, name)
    with open(source, "rb") as handle:
        data = handle.read()
    # Prüfung, Sicherheitskopie und Zurückschreiben liegen unter derselben
    # Sperre. Eine abgelehnte Wiederherstellung verändert den Zustand daher
    # nicht – auch nicht durch eine zusätzliche Sicherung.
    with locked(target):
        target_snapshot = read_snapshot(target)
        check_expected(target, target_snapshot, expected)
        safety = None
        if target_snapshot.exists:
            safety = backup_bytes(
                target,
                target_snapshot.data,
                backup_dir,
                label=label or os.path.basename(os.fspath(target)),
            )
        snapshot, _ = _commit_locked(target, data, expected, None)
    return {"backup": os.path.basename(source), "safety": safety, "snapshot": snapshot}


# ---------- Ehrliche Einordnung des Dateisystems ----------
def _unescape_mount(value: str) -> str:
    def repl(match: "re.Match[str]") -> str:
        return chr(int(match.group(1), 8))

    return re.sub(r"\\([0-7]{3})", repl, value)


def _mount_table(mountinfo: Optional[str] = None) -> Optional[list[tuple[str, str]]]:
    path = mountinfo or "/proc/mounts"
    rows = []
    try:
        with open(path, encoding="utf-8", errors="replace") as handle:
            for line in handle:
                parts = line.split()
                if len(parts) >= 3:
                    rows.append((_unescape_mount(parts[1]), parts[2]))
    except OSError:
        return None
    return rows


def _classify(fstype: Optional[str]) -> tuple[Optional[bool], Optional[bool]]:
    if not fstype:
        return None, None
    name = fstype.lower()
    if name in ATOMIC_FILESYSTEMS:
        return True, True
    if name.startswith(UNSAFE_PREFIXES) or name in UNSAFE_PREFIXES:
        return False, False
    return None, None


def filesystem_notes(path: str, mountinfo: Optional[str] = None) -> dict[str, Any]:
    """Dateisystemtyp und belastbare Aussage zu Atomarität und Rechten.

    ``atomic``/``posix_permissions`` sind ``True``, ``False`` oder ``None``
    (unbekannt). Es wird nur ``True`` geliefert, wenn das Dateisystem die
    Eigenschaft tatsächlich zusichert. ``warning`` ist ein deutscher Satz für
    Oberfläche und Dokumentation; er ist leer, wenn beides zugesichert ist.
    """
    target = os.path.realpath(os.fspath(path))
    table = _mount_table(mountinfo)
    if table is None:
        fstype = None
        mount = None
    else:
        best_base = None
        best_kind = None
        for candidate, kind in table:
            base = candidate.rstrip("/") or "/"
            if target == base or target.startswith(base + "/") or base == "/":
                if best_base is None or len(base) > len(best_base):
                    best_base = base
                    best_kind = kind
        mount, fstype = best_base, best_kind
    atomic, permissions = _classify(fstype)
    if atomic is True and permissions is True:
        warning = ""
    elif fstype is None:
        warning = (
            "Dateisystem unbekannt: atomare Ersetzung und Unix-Dateirechte "
            "werden von vibe nicht zugesichert."
        )
    elif atomic is None:
        warning = (
            f"Dateisystem {fstype} ist unbekannt eingeordnet: atomare "
            "Ersetzung und Unix-Dateirechte sind nicht garantiert."
        )
    else:
        warning = (
            f"Dateisystem {fstype}: atomare Ersetzung und Unix-Dateirechte "
            "sind nicht garantiert. vibe schreibt über eine temporäre Datei "
            "im selben Ordner und erkennt konkurrierende Änderungen, kann "
            "hier aber weder Atomarität noch Rechtewirkung zusichern."
        )
    return {
        "path": target,
        "mount": mount,
        "fstype": fstype,
        "atomic": atomic,
        "posix_permissions": permissions,
        "warning": warning,
    }


# Der Parser ist bewusst identisch zu ``vibe_packages.read_env``; jenes Modul
# bleibt außerhalb dieses Arbeitspakets. Der Hinweis hält den daraus folgenden
# Pylint-Befund duplicate-code aus dem Bericht.
# pylint: disable=duplicate-code
def read_env_file(path: str) -> dict[str, str]:
    """Liest KEY=WERT-Zeilen aus einer Env-Datei.

    - Leerzeilen und Zeilen, die mit "#" beginnen, werden übersprungen.
    - Ein führendes "export " wird entfernt.
    - Umgebende Anführungszeichen (' oder ") werden entfernt.
    - Bei fehlender oder nicht lesbarer Datei wird ein leeres dict zurückgegeben.
    - Rückgabe: dict mit str-Schlüsseln und str-Werten.
    """
    try:
        with open(path, encoding="utf-8") as handle:
            lines = handle.read().splitlines()
    except OSError:
        return {}
    values: dict[str, str] = {}
    for line in lines:
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("export "):
            line = line[7:]
        if "=" not in line:
            continue
        key, value = line.split("=", 1)
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "'\"":
            value = value[1:-1]
        values[key.strip()] = value
    return values
