"""i18n-Vollständigkeit des Erststart-Assistenten (statisch, ohne Browser).

Geprüft wird der ``VIBE_I18N.extend({en: {...}, de: {...}})``-Block am Ende von
``bin/web/nova-setup.js``:

* jeder ``en``-Schlüssel hat einen ``de``-Eintrag und umgekehrt,
* beide Sprachen verwenden exakt dieselben ``{{platzhalter}}``,
* kein Wert ist leer.

Das Parsing orientiert sich an ``tests/unit/test_i18n_coverage.py``: JS-String-
bewusste Paar-Erkennung und balancierte ``{...}``-Blöcke, therefore ohne Node VM.

Aufruf: python3 -m unittest tests.unit.test_setup_i18n -v
"""

import json
import re
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
SETUP_JS = REPO / "bin" / "web" / "nova-setup.js"

# JS-string-aware key/value matcher: the backreferences keep the closing quote
# distinct from escaped quotes of the same kind inside the literal.
PAIR = re.compile(
    r"""(["'])((?:\\.|(?!\1).)*)\1\s*:\s*(["'])((?:\\.|(?!\3).)*)\3""",
    re.DOTALL,
)
EXTEND_CALL = re.compile(
    r"(?:window\.)?VIBE_I18N\.extend\s*\(\s*\{")
PLACEHOLDER = re.compile(r"\{\{\s*([A-Za-z0-9_.-]+)\s*\}\}")


def _unescape_js_string(quote, inner):
    """Decode a JS string literal body into the value the browser sees."""
    if quote == "'":
        inner = inner.replace("\\'", "'")
        inner = re.sub(r'(?<!\\)"', r'\\"', inner)
    return json.loads('"' + inner + '"')


def _pairs(body):
    """Yield decoded ``(key, value)`` pairs from an object literal body."""
    for match in PAIR.finditer(body):
        yield (
            _unescape_js_string(match.group(1), match.group(2)),
            _unescape_js_string(match.group(3), match.group(4)),
        )


def _object_after(text, marker_pos):
    """Return the body of the first balanced ``{...}`` after marker_pos."""
    start = text.find("{", marker_pos)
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
        elif char == "{":
            depth += 1
        elif char == "}":
            depth -= 1
            if depth == 0:
                return text[start + 1:index]
    return text[start + 1:]


def _setup_extend_entries():
    """Return ``(en, de)`` maps of the setup module's extend block.

    The last ``VIBE_I18N.extend`` call containing both an ``en: {...}`` and a
    ``de: {...}`` object is the module's registration block at the end of the
    file. Both objects are parsed from that same call so unrelated dictionaries
    cannot satisfy the check.
    """
    if not SETUP_JS.is_file():
        return {}, {}
    text = SETUP_JS.read_text(encoding="utf-8")
    for call in reversed(list(EXTEND_CALL.finditer(text))):
        tail = text[call.end():]
        en_marker = re.search(r"\ben\s*:\s*\{", tail)
        de_marker = re.search(r"\bde\s*:\s*\{", tail)
        if not en_marker or not de_marker:
            continue
        en_entries = dict(_pairs(_object_after(tail, en_marker.start())))
        de_entries = dict(_pairs(_object_after(tail, de_marker.start())))
        return en_entries, de_entries
    return {}, {}


def _placeholders(value):
    return tuple(sorted(PLACEHOLDER.findall(value)))


class SetupI18nCoverageTest(unittest.TestCase):
    """Setup strings resolve in both languages with matching placeholders."""

    def test_setup_extend_block_exists_and_is_non_empty(self):
        """Precondition: ``nova-setup.js`` exists with a registration block.

        Action: statically collect the block's ``en`` and ``de`` entries.
        Expected: both dictionaries are found and contain entries, so the
        following checks cannot pass as a no-op.
        Failure: the module (or its extend block) is missing or empty.
        """
        self.assertTrue(
            SETUP_JS.is_file(),
            "bin/web/nova-setup.js fehlt (der Assistent ist nicht angelegt)",
        )
        en_entries, de_entries = _setup_extend_entries()
        self.assertGreater(
            len(en_entries), 0,
            "Kein VIBE_I18N.extend-Block mit en-Einträgen in nova-setup.js gefunden",
        )
        self.assertGreater(
            len(de_entries), 0,
            "Der VIBE_I18N.extend-Block in nova-setup.js hat keine de-Einträge",
        )

    def test_every_english_key_has_a_german_entry(self):
        """Precondition: the setup extend block's dictionaries.

        Action: look up each ``en`` key in the same block's ``de`` object.
        Expected: every key is translated in German.
        Failure: a setup string falls back to English in German mode.
        """
        en_entries, de_entries = _setup_extend_entries()
        missing = sorted(key for key in en_entries if key not in de_entries)
        self.assertEqual(
            [], missing,
            "Setup-Texte ohne de-Eintrag:\n" + "\n".join(missing),
        )

    def test_every_german_key_has_an_english_entry(self):
        """Precondition: the setup extend block's dictionaries.

        Action: look up each ``de`` key in the same block's ``en`` object.
        Expected: every German source key has an English translation.
        Failure: a setup string stays German in English mode.
        """
        en_entries, de_entries = _setup_extend_entries()
        extra = sorted(key for key in de_entries if key not in en_entries)
        self.assertEqual(
            [], extra,
            "Setup-Texte ohne en-Eintrag:\n" + "\n".join(extra),
        )

    def test_no_translation_value_is_empty(self):
        """Precondition: keys present in both setup dictionaries.

        Action: inspect the string values of both languages.
        Expected: no entry is empty or whitespace-only.
        Failure: a button, hint or state label renders blank.
        """
        en_entries, de_entries = _setup_extend_entries()
        empty = [
            "%s (%s)" % (key, lang)
            for key in set(en_entries) & set(de_entries)
            for lang, entries in (("en", en_entries), ("de", de_entries))
            if not entries[key].strip()
        ]
        self.assertEqual(
            [], sorted(empty),
            "Leere Setup-Übersetzungen:\n" + "\n".join(sorted(empty)),
        )

    def test_placeholders_match_between_english_and_german(self):
        """Precondition: keys present in both setup dictionaries.

        Action: compare the sorted ``{{name}}`` placeholders of each pair.
        Expected: both languages use exactly the same variables (e.g. the
        progress text's ``{{n}}`` and ``{{total}}``).
        Failure: interpolation leaves a placeholder unresolved or drops a value.
        """
        en_entries, de_entries = _setup_extend_entries()
        mismatches = []
        for key in sorted(set(en_entries) & set(de_entries)):
            en_placeholders = _placeholders(en_entries[key])
            de_placeholders = _placeholders(de_entries[key])
            if en_placeholders != de_placeholders:
                mismatches.append(
                    "%r: en=%r, de=%r"
                    % (key, en_placeholders, de_placeholders)
                )
        self.assertEqual(
            [], mismatches,
            "Unterschiedliche Platzhalter in Setup-Übersetzungen:\n"
            + "\n".join(mismatches),
        )


if __name__ == "__main__":
    unittest.main()
