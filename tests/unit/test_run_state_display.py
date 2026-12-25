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

VERIFY_LABEL = "Prüfung fehlgeschlagen"
# Dateien, die das Label aus anderen Gründen enthalten dürfen (Setup-Check,
# Fehlerhilfe); der gemeinsame Lauf-Label-Helfer gehört in die Pill-/Karten-
# oder Kern-Dateien der Oberfläche.
VERIFY_HELPER_EXCLUDED = {"nova-errors.js", "nova-setup.js"}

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


def _named_function_blocks(text):
    """Named functions (declaration, ``var=x=function``, ``NV.x=function``)."""
    blocks = []
    patterns = (
        r"\bfunction\s+([A-Za-z_$][\w$]*)\s*\([^)]*\)\s*\{",
        r"(?:\bNV\.|window\.)([A-Za-z_$][\w$]*)\s*=\s*function\s*\([^)]*\)\s*\{",
        r"\b(?:var|let|const)\s+([A-Za-z_$][\w$]*)\s*=\s*function\s*\([^)]*\)\s*\{",
    )
    for pattern in patterns:
        for match in re.finditer(pattern, text):
            blocks.append((match.group(1), _brace_block(text, match.end() - 1)))
    return blocks


def _named_block(text, name):
    for found, block in _named_function_blocks(text):
        if found == name:
            return block
    return ""


def _verify_label_units():
    """(name, file, aliases) of units mapping failed+verify to the label.

    Name-agnostic: a unit is a named function or table whose block mentions
    the ``verify`` error class, the ``failed`` state and the German verify
    label. ``window.``/``NV.`` aliases of a defining name count as references.
    """
    units = []
    aliases = {}
    for path in sorted(WEB.glob("*.js")):
        if path.name in VERIFY_HELPER_EXCLUDED or path.name.startswith("i18n-"):
            continue
        text = path.read_text(encoding="utf-8")
        candidates = _named_function_blocks(text)
        for match in re.finditer(r"\b(?:var|let|const)\s+([A-Za-z_$][\w$]*)\s*=\s*\{", text):
            candidates.append(
                (match.group(1), _brace_block(text, match.end() - 1)))
        for name, block in candidates:
            if ("'verify'" in block or '"verify"' in block) \
                    and VERIFY_LABEL in block and "failed" in block:
                units.append((name, path.name))
        for match in re.finditer(
                r"(?:\bwindow\.|\bNV\.)([A-Za-z_$][\w$]*)\s*=\s*([A-Za-z_$][\w$]*)\s*;", text):
            aliases.setdefault(match.group(2), set()).add(match.group(1))
    result = []
    for name, file_name in units:
        result.append((name, file_name, aliases.get(name, set())))
    return result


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


class VerifyRunStateLabelTest(unittest.TestCase):
    """failed + error_class verify zeigt überall „Prüfung fehlgeschlagen“."""

    def _names(self, units):
        names = set()
        for name, _file, aliases in units:
            names.add(name)
            names.update(aliases)
        return names

    def _references(self, text, names, block=""):
        haystack = block or text
        return any(re.search(r"\b%s\b" % re.escape(name), haystack) for name in names)

    def _call_pattern(self, names):
        return r"(?:%s)\s*\(" % "|".join(re.escape(name) for name in sorted(names))

    def test_failed_verify_runs_use_one_common_label_helper_everywhere(self):
        """Vorbedingung: Web-Assets. Aktion: Helfer suchen, der den Zustand
        ``failed`` mit Fehlerklasse ``verify`` auf das Label „Prüfung
        fehlgeschlagen“ abbildet. Erwartung: genau eine definierende
        Einheit; Projekt-Held (Pillen-Zuweisung in nova-project.js) und
        Sitzungszeile (nova-project.js), Ausgabe-Hauptagent (syncMainMeta
        in nova-output.js), Auswertungen-Laufzeile (nvEvalStateBadge in
        nova-evals.js), Home-Projektkarten-Pille (projects.forEach in
        nova-home.js) und Held-Poll (nvpStartRunPoll in
        nova-project-core.js) verweisen mit ``error_class``-Argument auf
        sie. Die Roh-Labels der Tabelle (failed → „fehlgeschlagen“)
        bleiben unverändert. Fehlerfall: Jede Ansicht erfindet die
        Verify-Anzeige neu oder zeigt weiter nur „fehlgeschlagen“ für
        eine integrierte Arbeit.
        """
        units = _verify_label_units()
        self.assertTrue(
            units,
            "Kein gemeinsamer Helfer bildet failed+verify auf %r ab "
            "(gesucht in bin/web/*.js außer Fehlerhilfe/Setup/i18n)" % VERIFY_LABEL)
        defining_files = {file_name for _name, file_name, _aliases in units}
        self.assertEqual(
            1, len(defining_files),
            "Die Verify-Label-Regel ist mehrfach definiert: %r" % (units,))
        names = self._names(units)

        output_text = (WEB / "nova-output.js").read_text(encoding="utf-8")
        self.assertTrue(
            self._references(output_text, names, _named_block(output_text, "syncMainMeta")),
            "syncMainMeta (Ausgabe-Hauptagent) nutzt den gemeinsamen "
            "Verify-Label-Helfer nicht: %r" % (units,))

        evals_text = (WEB / "nova-evals.js").read_text(encoding="utf-8")
        self.assertTrue(
            self._references(evals_text, names, _named_block(evals_text, "nvEvalStateBadge")),
            "nvEvalStateBadge (Auswertungen) nutzt den gemeinsamen "
            "Verify-Label-Helfer nicht: %r" % (units,))

        project_text = (WEB / "nova-project.js").read_text(encoding="utf-8")
        self.assertTrue(
            self._references(project_text, names,
                               _named_block(project_text, "nvpSessionLine")),
            "Sitzungszeile in nova-project.js nutzt den gemeinsamen "
            "Verify-Label-Helfer nicht: %r" % (units,))
        occurrences = sum(
            len(re.findall(r"\b%s\b" % re.escape(name), project_text))
            for name in names)
        expected_min = 3 if "nova-project.js" in defining_files else 2
        self.assertGreaterEqual(
            occurrences, expected_min,
            "nova-project.js muss den Helfer für Held-Pille und "
            "Sitzungszeile verwenden (mind. %d Referenzen inkl. Definition "
            "in der Datei, gefunden %d): %r"
            % (expected_min, occurrences, units))
        # GH-421-Review-Minor 2: Die Held-Pille selbst (statementgenau,
        # statt nur Referenzen zu zählen) ruft den Helfer auf.
        self.assertRegex(
            project_text,
            r"pill\.textContent\s*=[^;]{0,200}?%s" % self._call_pattern(names),
            "Die Held-Pille in nova-project.js setzt ihr Label nicht über "
            "den gemeinsamen Verify-Label-Helfer: %r" % (units,))

        home_text = (WEB / "nova-home.js").read_text(encoding="utf-8")
        home_match = re.search(
            r"projects\.forEach\s*\(\s*function\s*\([^)]*\)\s*\{", home_text)
        home_block = _brace_block(home_text, home_match.end() - 1) if home_match else ""
        self.assertTrue(
            self._references(home_text, names, home_block)
            and "error_class" in home_block,
            "Home-Projektkarten-Pille (projects.forEach in nova-home.js) "
            "nutzt den gemeinsamen Verify-Label-Helfer nicht mit "
            "error_class: %r" % (units,))

        core_text = (WEB / "nova-project-core.js").read_text(encoding="utf-8")
        core_block = _named_block(core_text, "nvpStartRunPoll")
        self.assertTrue(
            self._references(core_text, names, core_block)
            and "error_class" in core_block,
            "Held-Poll (nvpStartRunPoll in nova-project-core.js) nutzt den "
            "gemeinsamen Verify-Label-Helfer nicht mit error_class: %r"
            % (units,))
        self.assertRegex(
            core_block,
            r"pill\.textContent\s*=[^;]{0,200}?%s" % self._call_pattern(names),
            "Die Held-Pille im Poll (nvpStartRunPoll) setzt ihr Label "
            "nicht über den gemeinsamen Verify-Label-Helfer: %r" % (units,))

    def test_verify_label_has_an_english_translation(self):
        """Vorbedingung: wirksames EN-Wörterbuch. Aktion: „Prüfung
        fehlgeschlagen“ nachschlagen. Erwartung: echte, nicht leere
        englische Fassung. Fehlerfall: EN-Nutzer sehen das deutsche
        Verify-Label in den Pillen."""
        entries = _english_entries()
        value = entries.get(VERIFY_LABEL, "")
        self.assertTrue(value.strip() and value != VERIFY_LABEL,
                        "Kein englischer Eintrag für %r" % VERIFY_LABEL)


if __name__ == "__main__":
    unittest.main()
