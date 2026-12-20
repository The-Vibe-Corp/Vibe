"""Laufzustand in der Oberfläche: eine gemeinsame Label-Tabelle.

Geprüft wird der Anzeigevertrag der Lauf-Pillen (Ausgabe, Projekt-Held und
Projektkarte): Alle Pillen übersetzen denselben Effektivzustand über
dieselben deutschen Labels, statt je nach Ansicht zwischen „läuft“ und
„gestoppt“ zu wechseln oder den Zustand zu erfinden. Die Prüfung ist statisch
(wie die i18n-Abdeckung) und hängt nicht am Namen der gemeinsamen Tabelle
oder Hilfsfunktion.

Aufruf: python3 -m unittest tests.unit.test_run_state_display -v
"""

import re
import unittest
from pathlib import Path

from tests.unit.test_i18n_coverage import _english_entries

REPO = Path(__file__).resolve().parents[2]
WEB = REPO / "bin" / "web"

EXPECTED_LABELS = {
    "starting": "startet",
    "running": "läuft",
    "finished": "abgeschlossen",
    "stopped": "gestoppt",
    "paused": "pausiert",
    "failed": "fehlgeschlagen",
    "ended": "abgebrochen",
    "blocked": "blockiert",
}

PILL_FILES = (
    "nova-output.js",
    "nova-project.js",
    "nova-project-core.js",
    "nova-home.js",
)

BINARY_LABEL_PATTERNS = (
    re.compile(r"tr\(\s*[A-Za-z_.]*running\s*\?\s*'läuft'\s*:\s*'gestoppt'\s*\)"),
    re.compile(r"\?\s*tr\('läuft'\)\s*:\s*tr\('gestoppt'\)"),
)


def _brace_block(text, open_index):
    """Return the brace block starting at ``open_index`` (strings/comments aware)."""
    depth = 0
    quote = None
    escaped = False
    index = open_index
    while index < len(text):
        char = text[index]
        nxt = text[index + 1] if index + 1 < len(text) else ""
        if quote:
            if escaped:
                escaped = False
            elif char == "\\":
                escaped = True
            elif char == quote:
                quote = None
        elif char in "'\"`":
            quote = char
        elif char == "/" and nxt == "/":
            end = text.find("\n", index)
            index = len(text) if end < 0 else end
            continue
        elif char == "/" and nxt == "*":
            end = text.find("*/", index + 2)
            index = len(text) if end < 0 else end + 2
            continue
        elif char == "{":
            depth += 1
        elif char == "}":
            depth -= 1
            if depth == 0:
                return text[open_index:index + 1]
        index += 1
    return text[open_index:]


def _has_pair_mapping(block):
    return all(
        re.search(r"\b%s\s*:\s*['\"]%s['\"]" % (re.escape(state), re.escape(label)), block)
        for state, label in EXPECTED_LABELS.items())


def _has_all_states_and_labels(block):
    return all(
        ("'%s'" % state in block or '"%s"' % state in block)
        and ("'%s'" % label in block or '"%s"' % label in block)
        for state, label in EXPECTED_LABELS.items())


def _label_units():
    """Named tables/functions that map every run state to its German label.

    Accepts an object literal assigned to a variable as well as a function
    (``function name(...)`` or ``NV.name = function (...)``) whose body
    switches over all states. Returns ``(name, file_name)`` pairs.
    """
    units = []
    for path in sorted(WEB.glob("*.js")):
        text = path.read_text(encoding="utf-8")
        for match in re.finditer(
                r"\b(?:var|let|const)\s+([A-Za-z_$][\w$]*)\s*=\s*\{", text):
            block = _brace_block(text, match.end() - 1)
            if _has_pair_mapping(block):
                units.append((match.group(1), path.name))
        for match in re.finditer(
                r"\bfunction\s+([A-Za-z_$][\w$]*)\s*\([^)]*\)\s*\{", text):
            block = _brace_block(text, match.end() - 1)
            if _has_all_states_and_labels(block):
                units.append((match.group(1), path.name))
        for match in re.finditer(
                r"(?:\bNV\.|window\.)([A-Za-z_$][\w$]*)\s*=\s*function\s*\([^)]*\)\s*\{",
                text):
            block = _brace_block(text, match.end() - 1)
            if _has_all_states_and_labels(block):
                units.append((match.group(1), path.name))
    return units


class RunStateLabelTableTest(unittest.TestCase):
    """Alle Lauf-Pillen nutzen dieselbe Label-Tabelle."""

    def test_a_common_label_table_covers_every_run_state(self):
        """Vorbedingung: Web-Assets. Aktion: Tabellen/Helfer suchen, die alle
        acht Zustände abbilden. Erwartung: mindestens eine solche gemeinsame
        Einheit existiert mit genau den kanonischen Labels. Fehlerfall:
        Jede Ansicht erfindet ihre Zustandsnamen neu.
        """
        units = _label_units()
        self.assertTrue(
            units,
            "Keine gemeinsame Zustand->Label-Tabelle für alle acht "
            "Laufzustände in bin/web/*.js gefunden")

    def test_every_run_pill_uses_the_common_table(self):
        """Vorbedingung: gemeinsame Tabelle. Aktion: Pillen-Dateien prüfen.
        Erwartung: Höchstens eine Pillen-Datei definiert die Tabelle selbst;
        jede andere verweist auf dieselbe Einheit, und keine Datei fällt
        auf die alte Zweiteilung läuft/gestoppt zurück. Fehlerfall: Ausgabe,
        Held und Projektkarte zeigen für denselben Lauf verschiedene Labels.
        """
        units = _label_units()
        self.assertTrue(units, "keine gemeinsame Label-Tabelle gefunden")
        names = {name for name, _file in units}
        defining_pill_files = {
            file_name for _name, file_name in units if file_name in PILL_FILES}
        self.assertLessEqual(
            len(defining_pill_files), 1,
            "Mehrere Pillen-Dateien definieren je eine eigene Label-Tabelle: "
            "%r (Einheiten: %r)" % (sorted(defining_pill_files), units))
        for file_name in PILL_FILES:
            with self.subTest(file=file_name):
                text = (WEB / file_name).read_text(encoding="utf-8")
                if file_name not in defining_pill_files:
                    referenced = [
                        name for name in names
                        if re.search(r"\b%s\b" % re.escape(name), text)]
                    self.assertTrue(
                        referenced,
                        "%s nutzt die gemeinsame Label-Tabelle nicht "
                        "(Einheiten: %r)" % (file_name, units))
                for pattern in BINARY_LABEL_PATTERNS:
                    self.assertIsNone(
                        pattern.search(text),
                        "%s fällt auf die alte läuft/gestoppt-Zweiteilung "
                        "zurück: %s" % (file_name, pattern.pattern))

    def test_all_german_run_labels_have_english_translations(self):
        """Vorbedingung: wirksames EN-Wörterbuch. Aktion: jeden kanonischen
        deutschen Zustand-Label nachschlagen. Erwartung: eine echte,
        nicht leere englische Fassung je Label. Fehlerfall: EN-Nutzer sehen
        deutsche Zustandsnamen in den Pillen.
        """
        entries = _english_entries()
        missing = [
            label for label in EXPECTED_LABELS.values()
            if not entries.get(label, "").strip() or entries.get(label) == label]
        self.assertEqual(
            [], missing,
            "Englische Überschlüssel fehlen für: %r" % missing)


if __name__ == "__main__":
    unittest.main()
