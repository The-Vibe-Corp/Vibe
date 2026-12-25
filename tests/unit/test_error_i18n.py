"""Verständliche Fehler (ON-6): stabile Klassen und Übersetzungsabdeckung.

Der Test parst ``bin/web/nova-errors.js`` statisch nach demselben Muster wie
``tests.unit.test_i18n_coverage``. Geprüft werden die sieben Fehlerklassen
(inkl. ``verify`` für eine fehlgeschlagene Abschlussprüfung),
die deutschen Quelltexte aus der Ticket-Tabelle und die vollständige DE/EN-
Übersetzung. Die Zuordnung läuft ausschließlich über stabile Codes — nirgends
über angezeigten Text.

Aufruf: python3 -m unittest tests.unit.test_error_i18n -v
"""

import re
import unittest
from pathlib import Path

from tests.unit.test_i18n_coverage import (
    PLACEHOLDER_RE,
    _english_entries,
    _object_after,
    _pairs,
    _unescape_js_string,
)

REPO = Path(__file__).resolve().parents[2]
WEB = REPO / "bin" / "web"
ERRORS = WEB / "nova-errors.js"
INDEX = WEB / "index.html"

IDENTIFIER_PAIR = re.compile(
    r"""(["']?)([A-Za-z_][A-Za-z0-9_]*)\1\s*:\s*(["'])((?:\\.|(?!\3).)*)\3""",
    re.DOTALL,
)

CLASSES = ("auth", "quota", "network", "other", "signal", "opencode_version",
           "verify")

# Nur die im Ticket festgelegten Quelltexte. Freie Felder (hint, target) werden
# über ihre Bedeutung geprüft, damit die Übersetzung Spielraum behält. Die
# Auth-Meldung wird bewusst nicht wörtlich festgeschrieben: Geprüft wird ihre
# Bedeutung (Anbieter-Schlüssel als Ursache), die Handlung dagegen exakt.
SOURCE = {
    "auth": {
        "action": "Anbieter-Schlüssel prüfen/erneuern",
    },
    "quota": {
        "message": "Das Kontingent bei deinem Anbieter ist aufgebraucht.",
        "action": "Anderes Modell wählen",
    },
    "network": {
        "message": "Die Verbindung zum Anbieter ist fehlgeschlagen.",
        "action": "Erneut versuchen",
    },
    "other": {
        "message": "Der Lauf wurde wegen eines unerwarteten Fehlers beendet.",
        "action": "Protokoll ansehen",
    },
    "signal": {
        "message": "Der Lauf wurde von außen beendet (Signal {{name}}).",
    },
    "opencode_version": {
        "action": "Neu prüfen",
    },
}


def _source():
    return ERRORS.read_text(encoding="utf-8") if ERRORS.is_file() else ""


def _array_after(text, marker_pos):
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
    body = _array_after(text, marker.start())
    return [hit.group(2) for hit in re.finditer(r"""(["'])((?:\\.|(?!\1).)*)\1""", body, re.DOTALL)]


def _pairs_any(body):
    """Object-Einträge mit zitierten oder einfachen Bezeichnern als Schlüssel."""
    result = dict(_pairs(body))
    for hit in IDENTIFIER_PAIR.finditer(body):
        result[hit.group(2)] = _unescape_js_string(hit.group(3), hit.group(4))
    return result


def _help_table(text):
    """Map every stable class code to its ``{message, action, target, hint}``."""
    marker = re.search(r"\bNV_ERROR_HELP\s*=\s*\{", text)
    if not marker:
        return {}
    body = _object_after(text, marker.start())
    result = {}
    for code in CLASSES:
        entry = re.search(
            r"['\"]?" + re.escape(code) + r"['\"]?\s*:\s*\{", body)
        if not entry:
            continue
        result[code] = _pairs_any(_object_after(body, entry.start()))
    return result


def _extend_entries(text, expected_keys):
    """Wählt den extend-Block mit der größten Überdeckung der Quelltexte."""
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


class ErrorClassDataTest(unittest.TestCase):
    """Die Fehlerklassen sind stabile Schlüssel mit festen Quelltexten."""

    @classmethod
    def setUpClass(cls):
        cls.text = _source()
        cls.table = _help_table(cls.text)

    def setUp(self):
        self.assertTrue(ERRORS.is_file(), "bin/web/nova-errors.js fehlt")

    def test_module_is_loaded_and_exposes_exactly_the_stable_classes(self):
        """Vorbedingung: ``nova-errors.js``. Aktion: Klassenliste und Tabelle lesen.

        Erwartung: genau die vertraglichen Codes (inkl. ``verify``), und jeder
        Code hat einen Eintrag in ``NV_ERROR_HELP``. Fehlerfall: die UI muss
        auf angezeigten Text statt auf einen Code reagieren.
        """
        self.assertTrue(ERRORS.is_file(), "bin/web/nova-errors.js fehlt")
        html = INDEX.read_text(encoding="utf-8")
        self.assertIn("/static/nova-errors.js", html,
                      "index.html lädt bin/web/nova-errors.js nicht")
        codes = _string_array(self.text, "NV_ERROR_CLASSES")
        self.assertEqual(list(CLASSES), codes, "NV_ERROR_CLASSES ist unvollständig")
        self.assertEqual(set(CLASSES), set(self.table),
                         "NV_ERROR_HELP deckt nicht alle Fehlerklassen ab")

    def test_german_messages_and_actions_match_the_ticket_table(self):
        """Vorbedingung: ``NV_ERROR_HELP``. Aktion: Meldung und Aktion je Klasse lesen.

        Erwartung: die Quelltexte der Ticket-Tabelle, ``{{name}}`` nur beim
        Signal, ein Setup-Ziel für auth/quota/opencode_version, ein
        Kontingent-Hinweis bei quota und ein Internet-Hinweis bei network.
        Fehlerfall: eine Klasse führt nicht in den passenden Schritt.
        """
        for code in CLASSES:
            with self.subTest(error_class=code):
                entry = self.table.get(code, {})
                for field in ("message", "action", "target", "hint"):
                    self.assertIn(field, entry,
                                  "%s hat kein Feld %s" % (code, field))
                for field, value in SOURCE.get(code, {}).items():
                    self.assertEqual(value, entry.get(field),
                                     "%s.%s weicht vom Ticket ab" % (code, field))
                self.assertTrue(entry.get("message", "").strip(),
                                "%s hat keine Meldung" % code)
        self.assertEqual(["name"], PLACEHOLDER_RE.findall(
            self.table["signal"]["message"]), "Signal braucht genau {{name}}")
        for code in ("auth", "quota", "opencode_version"):
            self.assertTrue(
                self.table[code]["target"].startswith("#/setup/opencode"),
                code + " verlinkt nicht in die OpenCode-Einrichtung")
        self.assertRegex(self.table["quota"]["hint"], "(?i)anbieter|kontingent|quota",
                         "quota erklärt nicht, dass das Kontingent beim Anbieter zu erhöhen ist")
        self.assertRegex(self.table["network"]["hint"], "(?i)internet|verbindung",
                         "network nennt keinen Internet-Hinweis")
        self.assertRegex(self.table["opencode_version"]["message"], "(?i)opencode|version",
                         "opencode_version benennt die Ursache nicht")

    def test_auth_card_names_provider_key_cause_action_and_target(self):
        """Vorbedingung: ``NV_ERROR_HELP['auth']``. Aktion: Felder lesen.

        Erwartung: Die Meldung nennt den Anbieter-Schlüssel als ungültig oder
        abgelaufen (Ursache), die Handlung lautet exakt „Anbieter-Schlüssel
        prüfen/erneuern“, das Ziel ist der OpenCode-Einrichtungsschritt und
        der Hinweis erklärt das Vorgehen. Fehlerfall: Nutzer sehen nur eine
        allgemeine Stopp-Meldung und finden den Schritt nicht.
        """
        entry = self.table.get("auth", {})
        self.assertRegex(
            entry.get("message", ""), "(?i)anbieter[- ]?schlüssel",
            "Auth-Meldung nennt den Anbieter-Schlüssel nicht als Ursache: %r" % entry)
        self.assertRegex(
            entry.get("message", ""), "(?i)ungültig|abgelaufen",
            "Auth-Meldung sagt nicht, dass der Schlüssel ungültig/abgelaufen ist: %r" % entry)
        self.assertEqual("Anbieter-Schlüssel prüfen/erneuern", entry.get("action"), entry)
        self.assertEqual("#/setup/opencode", entry.get("target"), entry)
        self.assertRegex(
            entry.get("hint", ""), "(?i)schlüssel|anbieter",
            "Auth-Hinweis erklärt das Vorgehen am Anbieter-Schlüssel nicht: %r" % entry)

    def test_verify_card_explains_failed_check_and_recovery_action(self):
        """Vorbedingung: ``NV_ERROR_HELP['verify']``. Aktion: Felder lesen.

        Erwartung: Nachricht, Handlung, Ziel und Hinweis sind vorhanden; die
        Meldung nennt die (Abschluss-)Prüfung, die Handlung und der Hinweis
        führen zum Korrigieren/Prüfen von VERIFY_FULL und zum Wiederholen
        des Laufs. Das Ziel ist exakt die Ausgabeansicht des Projekts
        (``#/project/{{name}}/output``). Fehlerfall: Die
        Fehlerkarte erklärt eine fehlgeschlagene Abschlussprüfung nicht
        oder führt nicht zur Wiederholung.
        """
        entry = self.table.get("verify", {})
        for field in ("message", "action", "target", "hint"):
            self.assertTrue(entry.get(field, "").strip(),
                            "verify hat kein Feld %s: %r" % (field, entry))
        self.assertRegex(entry["message"], "(?i)prüfung|verify|abschluss",
                         "Verify-Meldung nennt die Prüfung nicht: %r" % entry)
        self.assertRegex(entry["action"],
                         "(?i)prüf|wiederhol|erneut|verify_full|lauf",
                         "Verify-Handlung führt nicht zur Prüfung/Wiederholung: %r" % entry)
        self.assertRegex(entry["hint"], "(?i)verify_full|abschlussprüfung|wiederhol",
                         "Verify-Hinweis erklärt das Vorgehen nicht: %r" % entry)
        self.assertEqual("#/project/{{name}}/output", entry["target"],
                         "Verify-Ziel weicht von der Ausgabeansicht ab: %r"
                         % entry["target"])

    def test_logic_is_keyed_by_code_not_by_displayed_text(self):
        """Vorbedingung: die Hilfetabelle. Aktion: Schlüssel prüfen.

        Erwartung: die Tabelle enthält ausschließlich Codes, nie einen
        übersetzbaren Text als Schlüssel. Fehlerfall: ein Sprachwechsel
        zerstört die Fehlererkennung.
        """
        for code, entry in self.table.items():
            self.assertIn(code, CLASSES, "unbekannter Tabellenschlüssel: " + repr(code))
            for value in entry.values():
                self.assertNotEqual(code, value, "Code als Anzeigetext: " + code)


class ErrorTranslationTest(unittest.TestCase):
    """Meldungen, Aktionen und Hinweise sind in DE und EN vollständig."""

    @classmethod
    def setUpClass(cls):
        cls.text = _source()
        cls.table = _help_table(cls.text)
        expected = set()
        for entry in cls.table.values():
            # ``target`` is a route, not a translatable source string.
            expected.update(value for field, value in entry.items()
                            if field != "target" and value.strip())
        cls.en, cls.de = _extend_entries(cls.text, expected)
        # Die englische Fassung darf im wirksamen Wörterbuch (i18n-en-*.js
        # oder ein extend-Block) stehen; entscheidend ist, dass die
        # Übersetzung zur Laufzeit gefunden wird, nicht ihr Ablageort.
        cls.en = {**_english_entries(), **cls.en}

    def setUp(self):
        self.assertTrue(ERRORS.is_file(), "bin/web/nova-errors.js fehlt")

    def test_all_messages_actions_and_hints_have_both_languages(self):
        """Vorbedingung: der extend-Block des Fehlermoduls.

        Aktion: en- und de-Objekt vergleichen. Erwartung: jeder nicht leere
        Quelltext aus ``NV_ERROR_HELP`` ist in beiden Sprachen vorhanden,
        ohne leere Werte, mit identischen Platzhaltern. Fehlerfall: eine
        Fehlermeldung bleibt in der jeweils anderen Sprache.
        """
        source_keys = set()
        for entry in self.table.values():
            source_keys.update(value for field, value in entry.items()
                               if field != "target" and value.strip())
        self.assertTrue(source_keys.issubset(self.en),
                        "englisch fehlen: " + repr(sorted(source_keys - set(self.en))))
        self.assertTrue(source_keys.issubset(self.de),
                        "deutsch fehlen: " + repr(sorted(source_keys - set(self.de))))
        empty = [key for key in sorted(source_keys)
                 if not self.en[key].strip() or not self.de[key].strip()]
        self.assertEqual([], empty, "leere Übersetzungswerte: " + repr(empty))
        mismatch = [
            "%r: en=%s de=%s" % (key, sorted(PLACEHOLDER_RE.findall(self.en[key])),
                                 sorted(PLACEHOLDER_RE.findall(self.de[key])))
            for key in sorted(source_keys)
            if sorted(PLACEHOLDER_RE.findall(self.en[key]))
            != sorted(PLACEHOLDER_RE.findall(self.de[key]))
        ]
        self.assertEqual([], mismatch,
                         "unterschiedliche Platzhalter:\n" + "\n".join(mismatch))

    def test_english_messages_are_not_the_german_source(self):
        """Vorbedingung: die Übersetzungswerte. Aktion: de und en vergleichen.

        Erwartung: alle sechs englischen Meldungen sind echte Übersetzungen
        (nicht einfach kopierte deutsche Sätze). Fehlerfall: englische Nutzer
        lesen deutsche Fehlermeldungen.
        """
        copied = [code for code in CLASSES
                  if self.en.get(self.table[code]["message"])
                  == self.table[code]["message"]]
        self.assertEqual([], copied,
                         "englische Meldung ist deutsch: " + repr(copied))

    def test_english_auth_card_names_provider_key_cause_and_action(self):
        """Vorbedingung: wirksame EN-Übersetzungen der Auth-Karte.
        Aktion: Meldung und Handlung übersetzen. Erwartung: englischer Text
        nennt den Provider-Schlüssel als ungültig/abgelaufen und die
        Handlung als Prüfen/Erneuern dieses Schlüssels. Fehlerfall:
        EN-Nutzer sehen die deutsche Ursache oder eine allgemeine Meldung.
        """
        auth = self.table.get("auth", {})
        message_en = self.en.get(auth.get("message", ""), "")
        action_en = self.en.get(auth.get("action", ""), "")
        self.assertRegex(message_en, "(?i)provider[- ]?key|api[- ]?key",
                         "EN-Auth-Meldung nennt den Schlüssel nicht: %r" % message_en)
        self.assertRegex(message_en, "(?i)invalid|expired",
                         "EN-Auth-Meldung nennt die Ursache nicht: %r" % message_en)
        self.assertRegex(action_en, "(?i)provider[- ]?key|api[- ]?key",
                         "EN-Auth-Handlung nennt den Schlüssel nicht: %r" % action_en)
        self.assertRegex(action_en, "(?i)check|renew|refresh|update|verify",
                         "EN-Auth-Handlung nennt Prüfen/Erneuern nicht: %r" % action_en)


if __name__ == "__main__":
    unittest.main()
