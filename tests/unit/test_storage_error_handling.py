"""Fehlerpfade in ``vibe_storage.py``: Aufräumen im ``finally``, kein Verdecken.

Vier Stellen fingen früher ``BaseException`` (``_stage_bytes``,
``commit_staged``, ``_commit_locked`` und ``backup_bytes``). Sie räumen jetzt in
einem ``finally`` mit Erfolgs-Flag auf und fangen keine Ausnahme mehr: Ein
``OSError``, ``KeyboardInterrupt``, ``SystemExit`` oder ein unerwarteter
Programmierfehler schlägt unverändert beim Aufrufer auf, die Zieldatei bleibt
unberührt und die temporäre Datei bzw. der Sicherungskandidat verschwindet.
Scheitert das Aufräumen selbst (``OSError`` beim ``unlink``), bleibt die
ursprüngliche Ausnahme sichtbar. Erfolgspfade und das Verhalten bei
Prozessabbruch bleiben unverändert.

Aufruf: python3 -m unittest tests.unit.test_storage_error_handling -v

Alle Dateien liegen in temporären Verzeichnissen; kein Modell, Server oder
Netz wird verwendet.
"""

import ast
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock
from tests.unit.fixture_support import cleanup_temporary

REPO = Path(__file__).resolve().parents[2]
STORAGE_SOURCE = REPO / "src" / "vibe" / "vibe_storage.py"

sys.path.insert(0, str(REPO / "src"))

from vibe import vibe_storage  # noqa: E402

# Stellen, die früher ``except BaseException`` hatten und jetzt im ``finally``
# aufräumen.
CLEANUP_SITES = ("_stage_bytes", "commit_staged", "_commit_locked", "backup_bytes")

# Ausnahmen, die aus dem fehlschlagenden Aufruf propagieren müssen: erwartbare
# Betriebsfehler, Abbruchsignale und ein unerwarteter Programmierfehler.
PROPAGATED_ERRORS = (
    ("OSError", lambda: OSError("Schreiben fehlgeschlagen")),
    ("KeyboardInterrupt", lambda: KeyboardInterrupt()),
    ("SystemExit", lambda: SystemExit(3)),
    ("RuntimeError", lambda: RuntimeError("Programmierfehler")),
)


def parse_storage_source():
    return ast.parse(STORAGE_SOURCE.read_text(encoding="utf-8"))


def top_level_functions(tree):
    return {
        node.name: node
        for node in tree.body
        if isinstance(node, ast.FunctionDef)
    }


def handlers_in(node):
    return [
        child for child in ast.walk(node)
        if isinstance(child, ast.ExceptHandler)
    ]


def handler_type_names(handler):
    """Aufgeführte Typnamen, z. B. ``{"OSError"}`` aus ``(OSError, ValueError)``."""
    names = set()
    for node in ast.walk(handler.type):
        if isinstance(node, ast.Name):
            names.add(node.id)
        elif isinstance(node, ast.Attribute):
            names.add(node.attr)
    return names


def broad_handlers(node):
    """Handler, die ``BaseException``/``Exception`` oder ein nacktes ``except:`` fangen."""
    found = []
    for handler in handlers_in(node):
        if handler.type is None:
            found.append(handler)
            continue
        caught = handler_type_names(handler)
        if caught & {"Exception", "BaseException"}:
            found.append(handler)
    return found


def is_discard_quiet_call(node):
    if not isinstance(node, ast.Call):
        return False
    func = node.func
    if isinstance(func, ast.Name):
        return func.id == "discard_quiet"
    if isinstance(func, ast.Attribute):
        return func.attr == "discard_quiet"
    return False


def guarded_cleanup_calls(finalbody):
    """``discard_quiet``-Aufrufe, die in ``finalbody`` unter einer ``if``-Bedingung stehen.

    Die Bedingung ist das Erfolgs-Flag: Nur ein nicht erreichter Erfolg darf
    die temporäre Datei entfernen. Ein unbedingtes Aufräumen im ``finally``
    würde sonst den erfolgreich erzeugten Temp-Pfad bzw. die Sicherung löschen.
    """
    calls = []
    for statement in finalbody:
        for node in ast.walk(statement):
            if isinstance(node, ast.If):
                for inner in ast.walk(node):
                    if is_discard_quiet_call(inner):
                        calls.append(inner)
    return calls


class NarrowCleanupGuardTest(unittest.TestCase):
    """Strukturelle Verträge des Aufräumens in ``vibe_storage.py``."""

    def setUp(self):
        self.source = STORAGE_SOURCE.read_text(encoding="utf-8")
        self.tree = parse_storage_source()
        self.functions = top_level_functions(self.tree)

    def test_no_handler_catches_exception_or_base_exception_or_is_bare(self):
        """Kein ``except Exception``/``BaseException`` und kein nacktes ``except:``.

        Ein breiter Handler würde Programmierfehler wieder verschlucken; die
        Aufräumstellen dürfen keine Ausnahme mehr fangen.
        """
        broad = []
        for handler in broad_handlers(self.tree):
            if handler.type is None:
                caught = "except: (nackt)"
            else:
                caught = "/".join(sorted(handler_type_names(handler)))
            broad.append("%s (line %s)" % (caught, handler.lineno))
        self.assertEqual([], broad, "Weiterhin breite Ausnahme-Handler gefunden")

    def test_cleanup_sites_discard_only_in_a_conditional_finally(self):
        """Jede Aufräumstelle räumt über ein bedingtes ``finally`` auf.

        Erwartet: pro Stelle ein ``Try`` mit ``finalbody``, das ``discard_quiet``
        nur unter einer ``if``-Bedingung (Erfolgs-Flag) aufruft. Zusätzlich darf
        die Funktion keinen breiten Handler mehr enthalten.
        """
        for name in CLEANUP_SITES:
            with self.subTest(function=name):
                self.assertIn(
                    name, self.functions, "%s fehlt in %s" % (name, STORAGE_SOURCE)
                )
                function = self.functions[name]
                self.assertEqual(
                    [], broad_handlers(function),
                    "%s enthält noch einen breiten Handler" % name,
                )
                calls = []
                for node in ast.walk(function):
                    if isinstance(node, ast.Try) and node.finalbody:
                        calls.extend(guarded_cleanup_calls(node.finalbody))
                self.assertTrue(
                    calls,
                    "%s räumt nicht in einem bedingten finally mit discard_quiet auf"
                    % name,
                )


class StorageErrorCase(unittest.TestCase):
    """Temporäres Ziel, temporäre Sicherungen und eigener Sperrordner."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(cleanup_temporary, self.tmp)
        self.dir = Path(self.tmp.name)
        self.target = self.dir / "config.json"
        self.backups = self.dir / "backups"
        self.env = mock.patch.dict(
            os.environ, {"VIBE_STORAGE_LOCK_DIR": str(self.dir / "locks")}
        )
        self.env.start()
        self.addCleanup(self.env.stop)

    def temps(self):
        return sorted(
            p.name for p in self.dir.iterdir()
            if p.name.startswith(vibe_storage.TMP_PREFIX)
        )

    def backup_files(self):
        if not self.backups.exists():
            return []
        return sorted(p.name for p in self.backups.iterdir())


class StageBytesErrorTest(StorageErrorCase):
    """``_stage_bytes`` räumt die temporäre Datei auf und wirft weiter."""

    def test_failure_removes_the_temp_file_and_propagates_the_same_error(self):
        """Jede Ausnahme aus dem Schreiben lässt höchstens keine Datei zurück.

        Vorbedingung: ``os.chmod`` (letzter Schritt von ``_stage_bytes``) wirft.
        Aktion: ``stage_text`` in ein leeres Zielverzeichnis.
        Erwartet: dieselbe Ausnahme-Instanz propagiert, keine Temp-Datei, das
        Ziel entsteht nicht.
        Fehler: die Temp-Datei bleibt liegen oder die Ausnahme wird verschluckt.
        """
        for label, factory in PROPAGATED_ERRORS:
            with self.subTest(error=label):
                error = factory()
                with mock.patch(
                    "vibe.vibe_storage.os.chmod", side_effect=error
                ):
                    with self.assertRaises(type(error)) as raised:
                        vibe_storage.stage_text(self.target, "inhalt")
                self.assertIs(raised.exception, error)
                self.assertFalse(self.target.exists())
                self.assertEqual([], self.temps())

    def test_cleanup_failure_does_not_mask_the_original_error(self):
        """Scheitert das Löschen, propagiert trotzdem der ursprüngliche Fehler.

        Vorbedingung: ``os.chmod`` wirft den ursprünglichen ``OSError``;
        ``os.unlink`` (Aufräumen) wirft ebenfalls ``OSError``.
        Aktion: ``stage_text``.
        Erwartet: der ursprüngliche Fehler erreicht den Aufrufer unverändert.
        Fehler: der Aufräumfehler ersetzt die ursprüngliche Ausnahme.
        """
        original = OSError("Schreiben fehlgeschlagen")
        cleanup = OSError("Aufräumen fehlgeschlagen")
        with mock.patch("vibe.vibe_storage.os.chmod", side_effect=original), \
                mock.patch("vibe.vibe_storage.os.unlink", side_effect=cleanup):
            with self.assertRaises(OSError) as raised:
                vibe_storage.stage_text(self.target, "inhalt")
        self.assertIs(raised.exception, original)


class CommitStagedErrorTest(StorageErrorCase):
    """``commit_staged`` räumt die gestagte Datei auf und wirft weiter."""

    def test_failure_keeps_the_target_and_propagates_the_same_error(self):
        """Jede Ausnahme aus ``os.replace`` lässt das Ziel unverändert.

        Vorbedingung: Ziel enthält ``original``; ``os.replace`` wirft.
        Aktion: ``commit_staged`` der zuvor gestagten neuen Fassung.
        Erwartet: dieselbe Ausnahme-Instanz, Ziel unverändert, keine Temp-Datei.
        Fehler: Ziel wird ersetzt, Temp bleibt liegen oder Ausnahme verschwindet.
        """
        vibe_storage.write_text(self.target, "original")
        for label, factory in PROPAGATED_ERRORS:
            with self.subTest(error=label):
                staged = vibe_storage.stage_text(self.target, "neu")
                error = factory()
                with mock.patch(
                    "vibe.vibe_storage.os.replace", side_effect=error
                ):
                    with self.assertRaises(type(error)) as raised:
                        vibe_storage.commit_staged(staged, str(self.target))
                self.assertIs(raised.exception, error)
                self.assertFalse(Path(staged).exists())
                self.assertEqual("original", self.target.read_text(encoding="utf-8"))
                self.assertEqual([], self.temps())

    def test_cleanup_failure_does_not_mask_the_original_error(self):
        """Ein fehlschlagendes Aufräumen verdeckt den Ersetzungsfehler nicht.

        Vorbedingung: ``os.replace`` wirft den ursprünglichen ``OSError``;
        ``os.unlink`` (Aufräumen) wirft ``OSError``.
        Aktion: ``commit_staged``.
        Erwartet: der ursprüngliche Fehler propagiert.
        Fehler: der Aufräumfehler ersetzt die ursprüngliche Ausnahme.
        """
        vibe_storage.write_text(self.target, "original")
        staged = vibe_storage.stage_text(self.target, "neu")
        original = OSError("Ersetzen fehlgeschlagen")
        cleanup = OSError("Aufräumen fehlgeschlagen")
        with mock.patch("vibe.vibe_storage.os.replace", side_effect=original), \
                mock.patch("vibe.vibe_storage.os.unlink", side_effect=cleanup):
            with self.assertRaises(OSError) as raised:
                vibe_storage.commit_staged(staged, str(self.target))
        self.assertIs(raised.exception, original)


class CommitLockedErrorTest(StorageErrorCase):
    """``_commit_locked`` (über ``write_text``) räumt auf und wirft weiter."""

    def test_failure_keeps_the_target_and_propagates_the_same_error(self):
        """Jede Ausnahme aus ``os.replace`` lässt die Zieldatei unverändert.

        Vorbedingung: Ziel enthält ``original``; ``os.replace`` wirft.
        Aktion: ``write_text`` schreibt ``neu``.
        Erwartet: dieselbe Ausnahme-Instanz, Ziel unverändert, keine Temp-Datei.
        Fehler: Ziel wird ersetzt, Temp bleibt liegen oder Ausnahme verschwindet.
        """
        vibe_storage.write_text(self.target, "original")
        for label, factory in PROPAGATED_ERRORS:
            with self.subTest(error=label):
                error = factory()
                with mock.patch(
                    "vibe.vibe_storage.os.replace", side_effect=error
                ):
                    with self.assertRaises(type(error)) as raised:
                        vibe_storage.write_text(self.target, "neu")
                self.assertIs(raised.exception, error)
                self.assertEqual("original", self.target.read_text(encoding="utf-8"))
                self.assertEqual([], self.temps())

    def test_cleanup_failure_does_not_mask_the_original_error(self):
        """Ein fehlschlagendes Aufräumen verdeckt den Ersetzungsfehler nicht.

        Vorbedingung: ``os.replace`` wirft den ursprünglichen ``OSError``;
        ``os.unlink`` (Aufräumen) wirft ``OSError``.
        Aktion: ``write_text``.
        Erwartet: der ursprüngliche Fehler propagiert.
        Fehler: der Aufräumfehler ersetzt die ursprüngliche Ausnahme.
        """
        vibe_storage.write_text(self.target, "original")
        original = OSError("Ersetzen fehlgeschlagen")
        cleanup = OSError("Aufräumen fehlgeschlagen")
        with mock.patch("vibe.vibe_storage.os.replace", side_effect=original), \
                mock.patch("vibe.vibe_storage.os.unlink", side_effect=cleanup):
            with self.assertRaises(OSError) as raised:
                vibe_storage.write_text(self.target, "neu")
        self.assertIs(raised.exception, original)


class BackupBytesErrorTest(StorageErrorCase):
    """``backup_bytes`` räumt den Sicherungskandidaten auf und wirft weiter."""

    def test_failure_removes_the_candidate_and_propagates_the_same_error(self):
        """Jede Ausnahme beim Schreiben der Sicherung lässt keinen Kandidaten zurück.

        Vorbedingung: ``os.fsync`` (im Schreibblock) wirft.
        Aktion: ``backup_bytes`` für ``b"alt"``.
        Erwartet: dieselbe Ausnahme-Instanz, keine Datei im Sicherungsordner.
        Fehler: ein halber Sicherungskandidat bleibt liegen.
        """
        for label, factory in PROPAGATED_ERRORS:
            with self.subTest(error=label):
                error = factory()
                with mock.patch(
                    "vibe.vibe_storage.os.fsync", side_effect=error
                ):
                    with self.assertRaises(type(error)) as raised:
                        vibe_storage.backup_bytes(
                            self.target, b"alt", self.backups, label="agent"
                        )
                self.assertIs(raised.exception, error)
                self.assertEqual([], self.backup_files())

    def test_cleanup_failure_does_not_mask_the_original_error(self):
        """Ein fehlschlagendes Löschen verdeckt den Sicherungsfehler nicht.

        Vorbedingung: ``os.fsync`` wirft den ursprünglichen ``OSError``;
        ``os.unlink`` (Aufräumen) wirft ``OSError``.
        Aktion: ``backup_bytes``.
        Erwartet: der ursprüngliche Fehler propagiert.
        Fehler: der Aufräumfehler ersetzt die ursprüngliche Ausnahme.
        """
        original = OSError("Schreiben fehlgeschlagen")
        cleanup = OSError("Aufräumen fehlgeschlagen")
        with mock.patch("vibe.vibe_storage.os.fsync", side_effect=original), \
                mock.patch("vibe.vibe_storage.os.unlink", side_effect=cleanup):
            with self.assertRaises(OSError) as raised:
                vibe_storage.backup_bytes(
                    self.target, b"alt", self.backups, label="agent"
                )
        self.assertIs(raised.exception, original)


class StorageSuccessPathTest(StorageErrorCase):
    """Erfolgspfade bleiben: das bedingte Aufräumen löscht nichts Gültiges."""

    def test_stage_returns_an_existing_temporary_file(self):
        """``stage_text`` liefert eine beschriebene, vorhandene Temp-Datei.

        Aktion: ``stage_text`` ohne Fehler.
        Erwartet: die zurückgegebene Temp-Datei existiert mit dem Inhalt; das
        Ziel ist noch nicht entstanden.
        Fehler: das ``finally`` räumt den erfolgreichen Pfad weg.
        """
        staged = vibe_storage.stage_text(self.target, "inhalt")
        self.assertTrue(Path(staged).exists())
        self.assertEqual(b"inhalt", Path(staged).read_bytes())
        self.assertFalse(self.target.exists())

    def test_stage_bytes_returns_an_existing_temporary_file(self):
        """``stage_bytes`` liefert eine beschriebene, vorhandene Temp-Datei.

        Aktion: ``stage_bytes`` ohne Fehler.
        Erwartet: die zurückgegebene Temp-Datei existiert mit den Rohbytes.
        Fehler: das ``finally`` räumt den erfolgreichen Pfad weg.
        """
        staged = vibe_storage.stage_bytes(self.target, b"roh")
        self.assertTrue(Path(staged).exists())
        self.assertEqual(b"roh", Path(staged).read_bytes())

    def test_commit_replaces_the_target_and_leaves_no_temp_file(self):
        """``commit_staged`` ersetzt erfolgreich und hinterlässt keine Temp-Datei.

        Aktion: ``stage_text`` plus ``commit_staged``.
        Erwartet: Ziel enthält den neuen Inhalt, keine Temp-Datei mehr.
        Fehler: das ``finally`` räumt die gestagte Datei vor dem Ersetzen weg
        oder lässt sie liegen.
        """
        staged = vibe_storage.stage_text(self.target, "neu")
        vibe_storage.commit_staged(staged, str(self.target))
        self.assertEqual("neu", self.target.read_text(encoding="utf-8"))
        self.assertEqual([], self.temps())

    def test_backup_creates_a_readable_backup(self):
        """``backup_bytes`` legt eine lesbare Sicherung mit den Bytes an.

        Aktion: ``backup_bytes`` ohne Fehler.
        Erwartet: genau eine lesbare Datei mit den übergebenen Bytes.
        Fehler: das ``finally`` löscht die erfolgreiche Sicherung.
        """
        backup = vibe_storage.backup_bytes(
            self.target, b"alt", self.backups, label="agent"
        )
        self.assertTrue(Path(backup).exists())
        self.assertEqual(b"alt", Path(backup).read_bytes())
        self.assertEqual([Path(backup).name], self.backup_files())


if __name__ == "__main__":
    unittest.main()
