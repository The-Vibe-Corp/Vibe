"""Begriffshilfe (ON-6): Glossardaten und Übersetzungsabdeckung.

Der Test liest ``bin/web/nova-glossary.js`` statisch (wie
``tests.unit.test_i18n_coverage``) und prüft die vertraglichen Daten: die
16 stabilen Schlüssel in fester Reihenfolge, die deutschen Quelltexte aus
dem Ticket, die Anzeigenamen und einen vollständigen DE/EN-Block in
``VIBE_I18N.extend``. Außerdem werden Modul-Ladeordnung und Route geprüft.

Aufruf: python3 -m unittest tests.unit.test_glossary_i18n -v
"""

import re
import unittest
from pathlib import Path

from tests.unit.test_i18n_coverage import (
    JS_STRING,
    PLACEHOLDER_RE,
    _object_after,
    _pairs,
    _unescape_js_string,
)

REPO = Path(__file__).resolve().parents[2]
WEB = REPO / "bin" / "web"
GLOSSARY = WEB / "nova-glossary.js"
INDEX = WEB / "index.html"
SHELL = WEB / "nova-core-shell.js"

IDENTIFIER_PAIR = re.compile(
    r"""(["']?)([A-Za-z_][A-Za-z0-9_]*)\1\s*:\s*(["'])((?:\\.|(?!\3).)*)\3""",
    re.DOTALL,
)

TERMS = (
    "harness", "opencode", "provider", "api_key", "model", "agent", "team",
    "work_package", "run", "runner", "worktree", "verification", "mcp",
    "sandbox", "pull_request", "assistant",
)

DEFINITIONS = {
    "harness": "Das Programm, das die KI-Modelle ansteuert und im Projekt arbeitet. "
               "Vibe nutzt aktuell OpenCode.",
    "opencode": "Ein Programm für KI-gestütztes Programmieren. Vibe startet und überwacht es.",
    "provider": "Die Firma, bei der du KI-Modelle nutzt, z. B. über einen API-Schlüssel.",
    "api_key": "Ein geheimer Zugangscode, mit dem OpenCode bei deinem Anbieter Modelle "
               "nutzen darf.",
    "model": "Das KI-Modell, das die Arbeit ausführt. Es unterscheidet sich in Qualität, "
             "Geschwindigkeit und Preis.",
    "agent": "Eine Rolle mit festen Anweisungen, z. B. Programmierer oder Prüfer.",
    "team": "Eine Zusammenstellung von Agenten, optional mit eigenem Modell je Agent.",
    "work_package": "Eine abgegrenzte Aufgabe mit Ziel und Akzeptanzkriterien.",
    "run": "Ein Durchlauf, in dem ein Agent ein Arbeitspaket bearbeitet.",
    "runner": "Der Teil von Vibe, der Pakete, Arbeitsordner, Prüfungen und Abschluss "
              "koordiniert.",
    "worktree": "Ein eigener Arbeitsordner für ein Paket, damit dein Hauptstand "
                "unberührt bleibt.",
    "verification": "Automatische Prüfungen, die bestanden sein müssen, bevor ein Paket "
                    "als fertig gilt.",
    "mcp": "Eine Schnittstelle, über die Agenten zusätzliche Werkzeuge nutzen können.",
    "sandbox": "Eine Schutzgrenze, die dem Agenten nur das Schreiben in erlaubten Ordnern "
               "erlaubt.",
    "pull_request": "Der Vorschlag, die Änderung zu übernehmen, und die tatsächliche "
                    "Übernahme.",
    "assistant": "Das schwebende Chat-Fenster unten rechts beantwortet Fragen zu Vibe "
                 "und deinen Projekten. Es nutzt den globalen Vibe-Agenten.",
}

LABELS = {
    "harness": "Harness",
    "opencode": "OpenCode",
    "provider": "Anbieter",
    "api_key": "API-Schlüssel",
    "model": "Modell",
    "agent": "Agent",
    "team": "Team",
    "work_package": "Arbeitspaket",
    "run": "Run",
    "runner": "Runner",
    "worktree": "Worktree",
    "verification": "Verifikation und Gate",
    "mcp": "MCP",
    "sandbox": "Sandbox",
    "pull_request": "Pull Request und Merge",
    "assistant": "Vibe-Assistent",
}


def _source():
    return GLOSSARY.read_text(encoding="utf-8") if GLOSSARY.is_file() else ""


def _array_after(text, marker_pos):
    """Inhalt des ersten ``[...]`` nach marker_pos (ohne Klammern)."""
    start = text.find("[", marker_pos)
    if start < 0:
        return ""
    depth = 0
    quote = None
    escaped = False
    for index in range(start, len(text)):
        char = text[index]
        if quote:
            if escaped:
                escaped = False
            elif char == "\\":
                escaped = True
            elif char == quote:
                quote = None
        elif char in "'\"`":
            quote = char
        elif char == "[":
            depth += 1
        elif char == "]":
            depth -= 1
            if depth == 0:
                return text[start + 1:index]
    return text[start + 1:]


def _string_array(text, name):
    marker = re.search(r"\b" + re.escape(name) + r"\s*=\s*\[", text)
    if not marker:
        return None
    values = []
    for hit in JS_STRING.finditer(_array_after(text, marker.start())):
        values.append(_unescape_js_string(hit.group(1), hit.group(2)))
    return values


def _pairs_any(body):
    """Object-Einträge mit zitierten oder einfachen Bezeichnern als Schlüssel."""
    result = dict(_pairs(body))
    for hit in IDENTIFIER_PAIR.finditer(body):
        result[hit.group(2)] = _unescape_js_string(hit.group(3), hit.group(4))
    return result


def _string_map(text, name):
    marker = re.search(r"\b" + re.escape(name) + r"\s*=\s*\{", text)
    if not marker:
        return {}
    return _pairs_any(_object_after(text, marker.start()))


def _extend_entries(text, expected_keys):
    """Wählt den extend-Block mit der größten Überdeckung der erwarteten Keys.

    Die Datei kann mehrere ``VIBE_I18N.extend``-Aufrufe enthalten (z. B. den
    Glossar-Block und einen separaten Block für die Tooltip-Labels). Gewählt
    wird der Block, der die meisten der erwarteten deutschen Quelltexte
    übersetzt — nicht einfach der letzte im File.
    """
    best = ({}, {})
    best_score = -1
    for call in re.finditer(r"(?:VIBE_I18N\.)?extend\s*\(\s*\{", text):
        tail = text[call.end():]
        en_marker = re.search(r"\ben\s*:\s*\{", tail)
        de_marker = re.search(r"\bde\s*:\s*\{", tail)
        if not en_marker or not de_marker:
            continue
        en = dict(_pairs(_object_after(tail, en_marker.start())))
        de = dict(_pairs(_object_after(tail, de_marker.start())))
        score = len(expected_keys.intersection(en)) + len(expected_keys.intersection(de))
        if score > best_score:
            best_score = score
            best = (en, de)
    return best


class GlossaryDataTest(unittest.TestCase):
    """Die Datenquelle des Glossars ist vollständig und stabil."""

    @classmethod
    def setUpClass(cls):
        cls.text = _source()

    def setUp(self):
        self.assertTrue(GLOSSARY.is_file(), "bin/web/nova-glossary.js fehlt")

    def test_module_exists_with_exactly_the_sixteen_expected_keys_in_order(self):
        """Vorbedingung: ``nova-glossary.js`` ist ausgeliefert.

        Aktion: ``NV_GLOSSARY_TERMS`` statisch lesen. Erwartung: genau die
        16 vertraglichen Schlüssel in der festgelegten Reihenfolge. Fehlerfall:
        die Glossarseite kann Begriffe nicht stabil adressieren.
        """
        self.assertTrue(GLOSSARY.is_file(), "bin/web/nova-glossary.js fehlt")
        terms = _string_array(self.text, "NV_GLOSSARY_TERMS")
        self.assertEqual(list(TERMS), terms, "NV_GLOSSARY_TERMS ist unvollständig")

    def test_german_definitions_and_display_labels_match_the_ticket(self):
        """Vorbedingung: die Datenobjekte im Glossarmodul.

        Aktion: ``NV_GLOSSARY`` und ``NV_GLOSSARY_LABELS`` lesen. Erwartung:
        die deutschen Quelltexte und Labels entsprechen dem Ticket und sind
        nicht leer. Fehlerfall: die Begriffshilfe erklärt nicht das
        Vereinbarte oder zeigt leere Einträge.
        """
        definitions = _string_map(self.text, "NV_GLOSSARY")
        labels = _string_map(self.text, "NV_GLOSSARY_LABELS")
        self.assertEqual(DEFINITIONS, definitions, "NV_GLOSSARY weicht vom Ticket ab")
        self.assertEqual(LABELS, labels, "NV_GLOSSARY_LABELS weicht vom Ticket ab")
        empty = [key for key in TERMS if not definitions.get(key, "").strip()
                 or not labels.get(key, "").strip()]
        self.assertEqual([], empty, "leere Glossareinträge: " + repr(empty))

    def test_module_is_loaded_and_the_glossary_route_is_registered(self):
        """Vorbedingung: Dashboard-Assets. Aktion: Ladeordnung und Router lesen.

        Erwartung: ``index.html`` lädt das Modul, der Router bildet
        ``#/glossary`` auf ``{view: 'glossary'}`` ab, und das Modul definiert
        ``NV.views.glossary``. Fehlerfall: der Link ins Glossar läuft ins Leere.
        """
        html = INDEX.read_text(encoding="utf-8")
        self.assertIn(
            "/static/nova-glossary.js", html,
            "index.html lädt bin/web/nova-glossary.js nicht")
        shell = SHELL.read_text(encoding="utf-8")
        self.assertRegex(
            shell, r"head\s*===\s*'glossary'",
            "nova-core-shell.js kennt die Route #/glossary nicht")
        self.assertRegex(
            shell, r"\{\s*view\s*:\s*'glossary'\s*\}",
            "die Route #/glossary liefert keinen Glossar-View")
        self.assertRegex(
            self.text, r"NV\.views\.glossary\s*=",
            "NV.views.glossary ist nicht definiert")


class GlossaryTranslationTest(unittest.TestCase):
    """Jeder Begriff ist in beiden Sprachen vollständig übersetzt."""

    @classmethod
    def setUpClass(cls):
        cls.text = _source()
        cls.definitions = _string_map(cls.text, "NV_GLOSSARY")
        cls.labels = _string_map(cls.text, "NV_GLOSSARY_LABELS")
        expected = set(cls.definitions.values()) | set(cls.labels.values())
        cls.en, cls.de = _extend_entries(cls.text, expected)

    def setUp(self):
        self.assertTrue(GLOSSARY.is_file(), "bin/web/nova-glossary.js fehlt")

    def test_every_definition_and_label_has_an_english_and_german_value(self):
        """Vorbedingung: der extend-Block des Glossarmoduls.

        Aktion: en- und de-Objekt Schlüssel für Schlüssel vergleichen.
        Erwartung: alle 16 Definitionen und alle 16 Labels sind in beiden
        Sprachen vorhanden und nicht leer. Fehlerfall: ein Begriff zeigt in
        einer Sprache den deutschen Quelltext oder nichts.
        """
        source_keys = set(DEFINITIONS.values()) | set(LABELS.values())
        self.assertTrue(source_keys.issubset(self.en),
                        "englisch fehlen: " + repr(sorted(source_keys - set(self.en))))
        self.assertTrue(source_keys.issubset(self.de),
                        "deutsch fehlen: " + repr(sorted(source_keys - set(self.de))))
        empty = [key for key in sorted(source_keys)
                 if not self.en[key].strip() or not self.de[key].strip()]
        self.assertEqual([], empty, "leere Übersetzungswerte: " + repr(empty))

    def test_german_entries_are_identity_and_english_definitions_are_translated(self):
        """Vorbedingung: die geladenen Datenobjekte.

        Aktion: deutsche Übersetzungswerte mit den Quelltexten vergleichen und
        prüfen, dass die englischen Definitionen nicht einfach kopiert wurden.
        Erwartung: de ist identisch mit der Quelle; die 16 englischen
        Definitionen sind echte Übersetzungen. Fehlerfall: englische Nutzer
        sehen deutsche Definitionen.
        """
        for key, value in DEFINITIONS.items():
            with self.subTest(term=key):
                self.assertEqual(value, self.de.get(value),
                                 "deutsche Identität fehlt für " + key)
                self.assertNotEqual(value, self.en.get(value),
                                    "englische Definition ist deutsch: " + key)
        for key, value in LABELS.items():
            with self.subTest(term=key):
                self.assertEqual(value, self.de.get(value),
                                 "deutsches Label fehlt für " + key)

    def test_placeholders_match_between_languages(self):
        """Vorbedingung: die Übersetzungswerte.

        Aktion: ``{{...}}``-Platzhalter beider Sprachen vergleichen.
        Erwartung: gleiche Mengen. Fehlerfall: eine Interpolation bricht in
        einer Sprache ab.
        """
        mismatch = [
            "%r: en=%s de=%s" % (key, sorted(PLACEHOLDER_RE.findall(self.en[key])),
                                 sorted(PLACEHOLDER_RE.findall(self.de[key])))
            for key in sorted(set(DEFINITIONS.values()) | set(LABELS.values()))
            if sorted(PLACEHOLDER_RE.findall(self.en[key]))
            != sorted(PLACEHOLDER_RE.findall(self.de[key]))
        ]
        self.assertEqual([], mismatch, "unterschiedliche Platzhalter:\n" + "\n".join(mismatch))


if __name__ == "__main__":
    unittest.main()
