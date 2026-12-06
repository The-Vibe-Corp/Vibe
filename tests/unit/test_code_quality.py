"""Codequalität: Pylint-Bericht für das vibe-Paket.

Aufruf: python3 -m unittest tests.unit.test_code_quality -v

Seit ARCH-001 liegen die Anwendungsmodule in ``src/vibe``. Geprüft wird
weiterhin die etablierte Modulliste (jetzt als Paketmodule, ``vibe-web.py``
heißt dort ``vibe_web.py``). Zusätzlich muss der Kern frei von
``wrong-import-position`` sein; das ersetzt die frühere Sonderbehandlung der
Bindestrich-Einstiegsdatei, die nur bewies, dass pylint die Datei tatsächlich
gelesen hat.
"""

# ===========================================================================
# Akzeptanztests für Arbeitspaket: Code-Verbesserungen gemäß pylint-Bericht
# ===========================================================================

import json
import os
import pathlib
import shutil
import subprocess
import tempfile
import unittest

WERKZEUGWURZEL = pathlib.Path(__file__).resolve().parents[2]
PAKET = WERKZEUGWURZEL / "src" / "vibe"

# Baselisten aus docs/reviews/F28-pylint-baseline_2026_11_10.txt, ergänzt um
# das AP13-Modul vibe_ui_config.py, damit auch es in der Baseline gelintet
# wird (die Ausnahmeliste wird dafür nicht erweitert). ARCH-001 verschiebt die
# Dateien unverändert nach src/vibe; ``vibe-web.py`` wird dort ``vibe_web.py``.
MODULE = [
    "vibe_web.py",
    "vibe_autonomous.py",
    "vibe_github.py",
    "vibe_guide.py",
    "vibe_harness.py",
    "vibe_mcp.py",
    "vibe_models.py",
    "vibe_opencode.py",
    "vibe_packages.py",
    "vibe_paths.py",
    "vibe_ui_config.py",
    "vibe_questions.py",
    "vibe_runs.py",
    "vibe_sandbox.py",
    "vibe_services.py",
    "vibe_storage.py",
]

# CORE-001: Die neuen Domänenmodule (``vibe_git``, ``vibe_agent_rules``,
# ``vibe_agents``, ``vibe_costs``) bleiben bewusst außerhalb dieser Liste.
# pylint meldet dort Befunde außerhalb der Ausnahmeliste (u. a.
# missing-function-docstring, protected-access, raise-missing-from); sie hier
# aufzunehmen würde das bestehende Gate ohne vorherige Bereinigung rot machen.
# ``ruff check src/vibe`` prüft sie bereits.

# Der Kern trug die dynamische Importreihenfolge (sys.path.insert plus
# Kopfimporte der Geschwistermodule). Nach dem Umzug in ein Paket darf es
# diese Unterdrückung nicht mehr geben.
KERN_MODULE = ("vibe_core.py", "vibe_web.py")

# Offene Ausnahmeliste (siehe Moduldokumentation):
AUSNAHMEN_SYMBOLE = {
    "too-many-branches",
    "too-many-locals",
    "too-many-arguments",
    "too-many-positional-arguments",
    "too-many-statements",
    "too-many-return-statements",
    "too-many-nested-blocks",
    "too-many-boolean-expressions",
    "too-many-lines",
    "line-too-long",
}

PYLINT_PRIMAER = "/usr/bin/pylint"
PRUEF_TIMEOUT_S = 600


def _pylint_starten(pylint, module, umgebung):
    return subprocess.run(
        [pylint, "--output-format=json", "-j", "1", *module],
        cwd=str(PAKET),
        capture_output=True,
        text=True,
        timeout=PRUEF_TIMEOUT_S,
        env=umgebung,
    )


def _befunde_lesen(lauf):
    try:
        return json.loads(lauf.stdout)
    except ValueError as fehler:
        raise AssertionError(
            f"pylint lief, aber lieferte keine gültige JSON-Ausgabe "
            f"(rc={lauf.returncode}, stderr={lauf.stderr[:200]!r}): {fehler}"
        ) from fehler


class F28PylintQualitaet(unittest.TestCase):
    """AK1: pylint-Qualität der Paketmodule in src/vibe."""

    @classmethod
    def setUpClass(cls):
        pylintpfad = PYLINT_PRIMAER if os.path.isfile(PYLINT_PRIMAER) else shutil.which("pylint")
        if pylintpfad is None:
            raise unittest.SkipTest(
                "pylint nicht verfügbar (/usr/bin/pylint fehlt und kein 'pylint' "
                "im PATH). Prüfung laut Vorgabe mit skipTest übersprungen."
            )
        cls.pylint = pylintpfad
        fehlende = [n for n in MODULE + list(KERN_MODULE) if not (PAKET / n).is_file()]
        if fehlende:
            raise AssertionError("Paketmodule für die Prüfung fehlen in src/vibe/: " f"{fehlende}")
        # GH-89/F1: Artefaktordner unter dem Temporärverzeichnis statt im
        # geteilten Host-Ordner /tmp/opencode; er wird nach der Klasse
        # wieder entfernt. Inhalt und PYLINTHOME-Logik bleiben unverändert.
        cls.artefaktordner = tempfile.mkdtemp(prefix="f28-test-agent-")
        cls.addClassCleanup(shutil.rmtree, cls.artefaktordner, ignore_errors=True)
        # Keine produktive HOME-Pylint-Konfiguration in die Prüfung ziehen:
        umgebung = dict(os.environ)
        umgebung["PYLINTHOME"] = os.path.join(cls.artefaktordner, ".pylint-home")
        # Die Paketmodule importieren einander als ``vibe.*``. pylint läuft mit
        # cwd=src/vibe; ohne das Elternverzeichnis auf dem Importpfad meldet es
        # import-error statt die Paketauflösung zu prüfen.
        umgebung["PYTHONPATH"] = str(WERKZEUGWURZEL / "src")
        cls.umgebung = umgebung
        cls.befehl = list(MODULE)
        cls.lauf = _pylint_starten(cls.pylint, cls.befehl, umgebung)
        cls.befunde = _befunde_lesen(cls.lauf)
        cls.hygiene_befehl = list(KERN_MODULE)
        cls.hygiene_lauf = _pylint_starten(cls.pylint, cls.hygiene_befehl, umgebung)
        cls.hygiene_befunde = _befunde_lesen(cls.hygiene_lauf)

    def test_ak1_pylint_ausfuehrung_gesichert(self):
        """AK1/Schutzgitter: Der Lauf ist wirklich gesichert worden.

        Vorbedingung: pylint vorhanden, die Paketmodule existieren in
        src/vibe/, Lauf mit derselben Modulliste und demselben
        Arbeitsverzeichnis wie die Baseline.
        Aktion: Exit-Code, Befundmenge und Nachweis prüfen, dass der Kern
        (``vibe_core.py``, ``vibe_web.py``) Teil des Laufs war und von pylint
        gelesen wurde.
        Erwartet: rc im Befundberbereich (1,2,3,4,8,16,31,32), >= 1 Befund
        im Qualitätslauf, kein ``fatal``-Befund (der entsteht bei einer
        fehlenden oder unlesbaren Zieldatei).
        Fehlerfall: rc=0 (ergebnisloser Lauf) oder übersprungene
        Kerndatei → AssertionError.
        """
        rc = self.lauf.returncode
        # pylint-Exitcodes sind eine Bitmaske (fatal=1, error=2, warning=4,
        # refactor=8, convention=16, usagesfehler=32): jeder Nicht-null-Wert
        # unter 32 ist ein normaler Lauf mit Befunden; 32 wäre ein
        # Befehlsbenutzungsfehler und damit keine gültige Messung.
        self.assertTrue(
            0 < rc < 32,
            f"ungewöhnlicher pylint-Exitcode {rc}; " f"stderr={self.lauf.stderr[:200]!r}",
        )
        self.assertTrue(
            self.befunde, "ergebnisloser pylint-Lauf (0 Befundzeilen) — Messung unbrauchbar"
        )
        for kandidat in KERN_MODULE:
            self.assertIn(
                kandidat, self.hygiene_befehl, f"{kandidat} war nicht Teil des Paket-Laufs"
            )
        self.assertIn("vibe_web.py", self.befehl)
        fatal = [
            befund
            for befund in self.befunde + self.hygiene_befunde
            if befund.get("symbol") == "fatal"
        ]
        self.assertEqual(
            fatal,
            [],
            "pylint konnte eine Zieldatei nicht lesen (fatal); "
            f"die Messung ist unbrauchbar: {fatal[:3]}",
        )
        # Die Paketimporte müssen auflösbar sein, sonst prüft der Lauf die
        # Importreihenfolge an einem import-error vorbei.
        import_fehler = [
            befund
            for befund in self.befunde + self.hygiene_befunde
            if befund.get("symbol") == "import-error"
        ]
        self.assertEqual(
            import_fehler,
            [],
            "pylint meldet import-error; PYTHONPATH für src/vibe greift nicht: "
            f"{[(b.get('path'), b.get('message')) for b in import_fehler[:3]]}",
        )

    def test_ak1_keine_befunde_ausser_ausnahmen(self):
        """AK1/Haupttest: kein pylint-Befund außerhalb der Ausnahmeliste.

        Vorbedingung: Lauf in setUpClass gesichert (siehe Test oben).
        Aktion: alle Befunde des Qualitätslaufs gegen AUSNAHMEN_SYMBOLE
        prüfen. Modulnamen sind im Paket gültig, daher gibt es keinen
        invalid-name-Sonderfall mehr.
        Erwartet: Liste der Verletzungen ist leer.
        Fehlerfall: AssertionError mit Kategoriauszählung und bis zu 10
        Beispielen (pfad:zeile [symbol]: meldung).
        """
        verletzte = []
        for befund in self.befunde:
            symbol = befund.get("symbol", "")
            pfad = befund.get("path", "")
            meldung = str(befund.get("message", ""))
            if symbol in AUSNAHMEN_SYMBOLE:
                continue
            verletzte.append((symbol, pfad, befund.get("line"), meldung))
        if verletzte:
            kategorien = {}
            for symbol, _pfad, _zeile, _meldung in verletzte:
                kategorien[symbol] = kategorien.get(symbol, 0) + 1
            zeilen = [
                f"{pfad}:{zeile} [{symbol}]: {meldung}"
                for symbol, pfad, zeile, meldung in verletzte[:10]
            ]
            beispiele = "\n".join(zeilen)
            self.fail(
                f"AK1 verletzt: {len(verletzte)} pylint-Befunde außerhalb der "
                f"Ausnahmeliste. Kategorien: {kategorien}. Beispiele:\n{beispiele}"
            )

    def test_ak1_kein_wrong_import_position_im_kern(self):
        """ARCH-001: Der Kern braucht keine Importreihenfolge-Ausnahme mehr.

        ``vibe_core.py`` und ``vibe_web.py`` importierten Geschwistermodule
        erst nach ``sys.path.insert`` und unterdrückten dafür
        ``wrong-import-position``. Im Paket sind die Importe gewöhnlich; jeder
        verbleibende Befund ist ein Rückschritt.
        """
        treffer = [
            befund
            for befund in self.hygiene_befunde
            if befund.get("symbol") == "wrong-import-position"
        ]
        self.assertEqual(
            treffer,
            [],
            "wrong-import-position in src/vibe/: "
            + ", ".join(f"{befund.get('path')}:{befund.get('line')}" for befund in treffer[:10]),
        )


if __name__ == "__main__":
    unittest.main()
