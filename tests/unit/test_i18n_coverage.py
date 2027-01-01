"""i18n coverage for the dashboard web assets.

English coverage (``EnglishTranslationCoverageTest``): every literal
``tr('German source text')`` call in ``bin/web/*.js`` must have
an entry in the *effective* English dictionary. Dynamic/non-literal tr()
calls are deliberately skipped. The check is static (no Node VM, no browser)
and stays stable when translations or views are added.

Effective English sources (all three are required):
* the English dictionary modules ``bin/web/i18n-en-1.js`` and
  ``bin/web/i18n-en-2.js``;
* every ``extend({ en: {...} })`` block in any web JS file, including the
  internal ``extend()`` calls near the end of ``i18n.js`` and the
  ``VIBE_I18N.extend`` calls in the view modules;
* ``NV_SETTINGS_TEXTS`` in ``nova-settings-mcp.js`` — this object populates
  ``var en`` that is handed to ``VIBE_I18N.extend({en: en, de: de})`` there.

Some source strings are intentionally identical in English (proper nouns and
technical terms such as URL, Status, Header, Default, Agent, Git); most of
them already exist as identity entries in the dictionary above and therefore
need no special treatment. Only strings that are genuinely absent from every
English source and must stay identical are listed in ALLOW_LIST.

German coverage of the verify-scripts module
(``VerifyModuleGermanCoverageTest``): every German source key in the module's
``VIBE_I18N.extend`` ``en`` object must also have an entry in the same block's
``de`` object, so German mode never falls back to the English dictionary
(``t()`` in ``bin/web/i18n-core.js`` uses English as its fallback). A ``de``
value must not be empty, and where ``en`` contains a real English translation
(``en[key] != key``) the ``de`` value must not be that English text. German
rewording is allowed; only English leakage and empty values are rejected.

German coverage of the central dictionaries
(``CentralGermanDictionaryCoverageTest``): the same contract for the merged
central dictionaries ``bin/web/i18n-en-1.js``/``i18n-en-2.js`` versus
``bin/web/i18n-de-1.js``/``i18n-de-2.js``. The module ``extend`` blocks are
out of scope here (the verify block has its own test above); only the central
dictionaries are compared, key for key, so a missing central ``de`` entry --
which makes ``t()`` fall back to the English text in German mode -- cannot
slip through.

Call: python3 -m unittest tests.unit.test_i18n_coverage -v
"""

import json
import re
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
WEB = REPO / "bin" / "web"
WEB_JS = sorted(WEB.glob("*.js"))

# Proper nouns / identifiers that have no distinct English form and are not
# present in any English dictionary block. Keep this list short: adding a
# translation for one of these is optional, removing one from the dictionary
# is not silently accepted for any other key.
ALLOW_LIST = frozenset({
    "AGENTS.md",  # file name, intentionally spelled the same in both languages
})

# JS-string-aware key/value matcher: backreferences keep the closing quote
# distinct from escaped quotes of the same kind inside the literal (e.g.
# "nur Android: Vorlage aus \"android create --list\""). DOTALL allows values
# that span source lines.
PAIR = re.compile(
    r"""(["'])((?:\\.|(?!\1).)*)\1\s*:\s*(["'])((?:\\.|(?!\3).)*)\3""",
    re.DOTALL,
)
TR_SINGLE = re.compile(r"""tr\(\s*(')((?:\\.|[^'\\])*)\1\s*(?:,|\))""")
TR_DOUBLE = re.compile(r"""tr\(\s*(")((?:\\.|[^"\\])*)\1\s*(?:,|\))""")
JS_STRING = re.compile(r"""(["'])((?:\\.|(?!\1).)*)\1""", re.DOTALL)
SET_ATTR_TX_CALL = re.compile(r"\bsetAttrTx(?:Vars)?\s*\(")


def _unescape_js_string(quote, inner):
    """Decode a JS string literal body into the value the browser sees.

    JSON string syntax is a subset of JS string syntax for the escapes used
    here. Single-quoted JS strings are converted first: ``\\'`` becomes ``'``
    and unescaped double quotes are escaped for JSON.
    """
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
    """Return the body of the first balanced ``{...}`` after marker_pos.

    Braces inside quoted strings and escaped quotes are ignored, so multi-line
    translation values are handled correctly.
    """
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


def _english_entries():
    """Map source strings to their English value across all effective sources."""
    entries = {}

    # 1. The English dictionary modules i18n-en-1.js and i18n-en-2.js.
    for name in ("i18n-en-1.js", "i18n-en-2.js"):
        text = (WEB / name).read_text(encoding="utf-8")
        marker = re.search(r"\b(?:en1|en2)\s*=\s*\{", text)
        for key, value in _pairs(_object_after(text, marker.start())):
            entries[key] = value

    # 2. Every extend({ en: {...} }) block in every web JS file.
    for path in WEB_JS:
        text = path.read_text(encoding="utf-8")
        for call in re.finditer(r"(?:VIBE_I18N\.)?extend\s*\(\s*\{", text):
            tail = text[call.end():]
            en_marker = re.search(r"\ben\s*:\s*\{", tail)
            if not en_marker or tail[en_marker.end() - 1] != "{":
                continue  # e.g. nova-settings uses ``en: en`` (source 3)
            for key, value in _pairs(_object_after(tail, en_marker.start())):
                entries[key] = value

    # 3. nova-settings-mcp.js builds ``var en`` from NV_SETTINGS_TEXTS.
    text = (WEB / "nova-settings-mcp.js").read_text(encoding="utf-8")
    marker = re.search(r"NV_SETTINGS_TEXTS\s*=\s*\{", text)
    for key, value in _pairs(_object_after(text, marker.start())):
        entries[key] = value

    return entries


def _literal_tr_keys():
    """Map each literal tr() key to the files that call it."""
    used = {}
    for path in WEB_JS:
        text = path.read_text(encoding="utf-8")
        for pattern in (TR_SINGLE, TR_DOUBLE):
            for match in pattern.finditer(text):
                key = _unescape_js_string(match.group(1), match.group(2))
                used.setdefault(key, set()).add(path.name)
    return used


def _call_arguments(text, open_paren):
    """Split a JS call's arguments at top-level commas, ignoring strings and
    nested (), [] and {} groups. ``open_paren`` is the index of the ``(``.
    """
    args = []
    current = []
    depth = 0
    quote = None
    escaped = False
    for index in range(open_paren, len(text)):
        char = text[index]
        if quote:
            current.append(char)
            if escaped:
                escaped = False
            elif char == "\\":
                escaped = True
            elif char == quote:
                quote = None
        elif char in "'\"`":
            quote = char
            current.append(char)
        elif char in "([{":
            depth += 1
            current.append(char)
        elif char in ")]}":
            depth -= 1
            if char == ")" and depth == 0:
                args.append("".join(current))
                return args
            current.append(char)
        elif char == "," and depth == 1:
            args.append("".join(current))
            current = []
        else:
            current.append(char)
    return args


def _set_attr_tx_keys():
    """Map literal keys passed as the text argument of setAttrTx/setAttrTxVars
    to their ``file:line`` call sites.

    setAttrTx calls tr(key) internally, so these keys are not found by the
    tr() collector. The text argument may be a literal, a ternary with literals
    in both branches (possibly nested or spanning lines), or a variable; all
    string literals in that argument are collected, and variable keys are
    skipped.
    """
    used = {}
    for path in WEB_JS:
        text = path.read_text(encoding="utf-8")
        for call in SET_ATTR_TX_CALL.finditer(text):
            args = _call_arguments(text, call.end() - 1)
            if len(args) < 3:
                continue  # definition or malformed call
            line = text.count("\n", 0, call.start()) + 1
            for literal in JS_STRING.finditer(args[2]):
                key = _unescape_js_string(literal.group(1), literal.group(2))
                used.setdefault(key, set()).add("%s:%d" % (path.name, line))
    return used


def _central_dictionary_entries():
    """Return the merged central ``en`` and ``de`` dictionaries.

    Only the four central dictionary modules are parsed (``en1``/``en2`` in
    ``i18n-en-1.js``/``i18n-en-2.js``, ``de1``/``de2`` in ``i18n-de-1.js``/
    ``i18n-de-2.js``), so module ``extend`` blocks cannot satisfy or break
    this check.
    """
    entries = {}
    for lang, names in (
        ("en", (("i18n-en-1.js", "en1"), ("i18n-en-2.js", "en2"))),
        ("de", (("i18n-de-1.js", "de1"), ("i18n-de-2.js", "de2"))),
    ):
        merged = {}
        for name, variable in names:
            text = (WEB / name).read_text(encoding="utf-8")
            marker = re.search(r"\b" + variable + r"\s*=\s*\{", text)
            if marker is None:
                continue
            for key, value in _pairs(_object_after(text, marker.start())):
                merged[key] = value
        entries[lang] = merged
    return entries["en"], entries["de"]


VERIFY_MODULE = "nova-project-verify.js"


def _verify_extend_entries():
    """Return the ``en`` and ``de`` key/value maps of the verify extend block.

    ``nova-project-verify.js`` registers its texts through a single
    ``VIBE_I18N.extend({ en: {...}, de: {...} })`` call near the end of the
    file. Both objects are parsed from that same call, so the check stays
    scoped to this module and ignores every other German dictionary.
    """
    text = (WEB / VERIFY_MODULE).read_text(encoding="utf-8")
    for call in re.finditer(r"(?:VIBE_I18N\.)?extend\s*\(\s*\{", text):
        tail = text[call.end():]
        en_marker = re.search(r"\ben\s*:\s*\{", tail)
        de_marker = re.search(r"\bde\s*:\s*\{", tail)
        if not en_marker or not de_marker:
            continue
        en_entries = dict(_pairs(_object_after(tail, en_marker.start())))
        de_entries = dict(_pairs(_object_after(tail, de_marker.start())))
        return en_entries, de_entries
    return {}, {}


RESULT_MARK = "/* GH-293 Ergebnis-Karte */"
PLACEHOLDER_RE = re.compile(r"\{\{\s*([^{}]+?)\s*\}\}")


def _module_extend_entries(filename):
    """Return the ``en``/``de`` maps of a web module's extend block.

    The module registers its texts through a
    ``VIBE_I18N.extend({ en: {...}, de: {...} })`` call (the order of the two
    language objects may differ per module). Both objects are parsed from
    that same call, so the check stays scoped to the named module and does
    not depend on any other dictionary.
    """
    text = (WEB / filename).read_text(encoding="utf-8")
    for call in re.finditer(r"VIBE_I18N\.extend\s*\(\s*\{", text):
        body = _object_after(text, call.start())
        en_marker = re.search(r"\ben\s*:\s*\{", body)
        de_marker = re.search(r"\bde\s*:\s*\{", body)
        if not en_marker or not de_marker:
            continue
        en_entries = dict(_pairs(_object_after(body, en_marker.start())))
        de_entries = dict(_pairs(_object_after(body, de_marker.start())))
        return en_entries, de_entries
    return {}, {}


def _result_card_extend_entries():
    """Return the ``en``/``de`` maps of the marked result-card extend block.

    ``bin/web/i18n.js`` holds several extend calls. Only the one carrying the
    ``/* GH-293 Ergebnis-Karte */`` marker (inside its object or directly in
    front of it) is in scope; parsing both languages from that one call keeps
    the check independent of other dictionaries.
    """
    text = (WEB / "i18n.js").read_text(encoding="utf-8")
    marker = text.find(RESULT_MARK)
    if marker < 0:
        return {}, {}
    calls = list(re.finditer(r"(?:VIBE_I18N\.)?extend\s*\(\s*\{", text))
    chosen = None
    for call in calls:
        start = text.find("{", call.start())
        body = _object_after(text, call.start())
        if start <= marker <= start + len(body) + 1:
            chosen = call
            break
    if chosen is None:
        chosen = next((call for call in calls if call.start() > marker), None)
    if chosen is None:
        return {}, {}
    tail = text[chosen.end():]
    en_marker = re.search(r"\ben\s*:\s*\{", tail)
    de_marker = re.search(r"\bde\s*:\s*\{", tail)
    if not en_marker or not de_marker:
        return {}, {}
    en_entries = dict(_pairs(_object_after(tail, en_marker.start())))
    de_entries = dict(_pairs(_object_after(tail, de_marker.start())))
    return en_entries, de_entries


class ResultCardI18nCoverageTest(unittest.TestCase):
    """The marked result-card translations are complete in both languages."""

    def test_result_card_has_matching_keys_values_and_placeholders_in_de_and_en(self):
        """Precondition: the GH-293 marked extend block in ``i18n.js``.
        Action: compare its ``en`` and ``de`` objects key by key.
        Expected: identical key sets, no empty value, and identical ``{{...}}``
        placeholders for each key. Failure: a result-card text falls back to
        the other language, renders empty, or loses a placeholder.
        """
        en_entries, de_entries = _result_card_extend_entries()

        self.assertGreater(
            len(en_entries), 0, "GH-293 result-card extend block not found or empty"
        )
        self.assertEqual(
            set(en_entries), set(de_entries),
            "result-card keys differ between en and de: missing in de=%s, missing in en=%s"
            % (sorted(set(en_entries) - set(de_entries)),
               sorted(set(de_entries) - set(en_entries))),
        )
        empty = [
            key for key in sorted(en_entries)
            if not en_entries[key].strip() or not de_entries[key].strip()
        ]
        self.assertEqual([], empty, "result-card keys with an empty value: " + repr(empty))
        mismatched = [
            "%s: en=%s, de=%s" % (
                key,
                sorted(PLACEHOLDER_RE.findall(en_entries[key])),
                sorted(PLACEHOLDER_RE.findall(de_entries[key])),
            )
            for key in sorted(en_entries)
            if sorted(PLACEHOLDER_RE.findall(en_entries[key]))
            != sorted(PLACEHOLDER_RE.findall(de_entries[key]))
        ]
        self.assertEqual(
            [], mismatched,
            "result-card placeholders differ between en and de:\n" + "\n".join(mismatched),
        )


class EnglishTranslationCoverageTest(unittest.TestCase):
    """Literal UI strings used by the web app resolve in English mode."""

    def test_audit_collects_dictionary_and_call_sites(self):
        """Precondition: the web assets and their dictionaries exist.
        Action: run the static collectors.
        Expected: a substantial number of entries and literal tr() keys, so a
        regex regression cannot silently turn the coverage test into a no-op.
        Failure: the audit found too little data to be meaningful.
        """
        entries = _english_entries()
        used = _literal_tr_keys()
        attr_keys = _set_attr_tx_keys()
        self.assertGreater(len(entries), 1000, "too few English entries collected")
        self.assertGreater(len(used), 100, "too few literal tr() keys collected")
        self.assertGreater(len(attr_keys), 0, "no setAttrTx keys collected")

    def test_every_literal_tr_key_has_an_english_entry(self):
        """Precondition: all literal tr() calls in ``bin/web/*.js``.
        Action: look up each key in the effective English dictionary.
        Expected: every key resolves, except the explicitly documented
        ALLOW_LIST entries; dynamic/non-literal tr() calls are skipped.
        Failure: a German source string would still be shown in English mode.
        """
        entries = _english_entries()
        used = _literal_tr_keys()
        missing = []
        for key in sorted(used):
            if key in entries or key in ALLOW_LIST:
                continue
            missing.append(
                "%r (used in %s)" % (key, ", ".join(sorted(used[key])))
            )
        self.assertEqual(
            [], missing,
            "literal tr() keys without an English entry:\n" + "\n".join(missing),
        )

    def test_sandbox_header_warning_label_has_the_contracted_english_entry(self):
        """Precondition: the effective English dictionaries.
        Action: look up the header sandbox-warning label.
        Expected: the German source label resolves to the contracted
        English label ("No sandbox active – agents without a write
        boundary"). Failure: the header still says "Sandbox warning".
        """
        entries = _english_entries()
        self.assertEqual(
            "No sandbox active – agents without a write boundary",
            entries.get("Keine Sandbox aktiv – Agenten ohne Schreibgrenze"))

    def test_unavailable_sandbox_header_warning_label_has_contracted_english_entry(self):
        """Precondition: the effective English dictionaries.
        Action: look up the unavailable-platform header label and the
        ``security_unavailable_acknowledged`` message.
        Expected: the header label resolves exactly to "Sandbox not
        available – agents without a write boundary" and the acknowledged
        message resolves to a different, non-empty English text naming the
        unavailable sandbox / missing write boundary. Failure: the
        permanent header warning or the finish message stays German in
        English mode, or collapses into the generic acknowledged text.
        """
        entries = _english_entries()
        self.assertEqual(
            "Sandbox not available – agents without a write boundary",
            entries.get("Sandbox nicht verfügbar – Agenten ohne Schreibgrenze"))
        english = entries.get(
            "Sandbox nicht verfügbar: Agenten laufen ohne Schreibgrenze; "
            "die Zustimmung ist gespeichert.")
        self.assertTrue(english, "no English entry for the unavailable message")
        low = english.lower()
        self.assertIn("sandbox", low)
        self.assertRegex(low, r"not available|unavailable|without a write boundary")

    def test_new_sandbox_without_bwrap_texts_have_english_entries(self):
        """Precondition: the effective English dictionaries.
        Action: look up each new German security-step text (the
        only-sandbox line, the sudo lines, the no-admin block and the
        unavailable-platform lines, plus the ``security_no_sandbox``
        hint, which reaches ``tr()`` only dynamically).
        Expected: every text has a non-empty English entry that differs
        from the German source. Failure: a new text stays German in
        English mode.
        """
        entries = _english_entries()
        german_texts = (
            "Bubblewrap ist die einzige Sandbox in Vibe; Podman und Docker werden nicht als Sandbox verwendet.",
            "Dieses Konto hat keine Adminrechte (sudo). Der Befehl braucht Administratorrechte; bitte eine Administratorin oder einen Administrator ausführen lassen.",
            "Der Befehl braucht Administratorrechte (sudo).",
            "Ohne Adminrechte ohne Sandbox weiterfahren",
            "Ohne Sandbox laufen Agenten ohne Schreibgrenze: Sie lesen und schreiben überall, wo dieses Konto Zugriff hat – nicht nur im Projektordner.",
            "Das gilt für diese Installation, solange bubblewrap fehlt, und nicht nur in einer Testumgebung. Eine weitere Sandbox-Option gibt es derzeit nicht.",
            "Mit dem Häkchen unten setzt du ohne Sandbox fort; das Warnsymbol ⚠ in der Kopfzeile bleibt, bis eine Sandbox aktiv ist.",
            "Vibe nutzt bubblewrap als einzige Sandbox; Podman und Docker werden nicht als Sandbox verwendet.",
            "Unter Windows kannst du Vibe in WSL betreiben und dort bubblewrap installieren; auf macOS gibt es derzeit keine Sandbox.",
            "Die Sandbox braucht das Paket bubblewrap und Adminrechte (sudo). Lass bubblewrap von einer Administratorin, einem Administrator oder eurer IT installieren oder bestätige den Betrieb ohne Sandbox.",
            "Sandbox nicht verfügbar: Agenten laufen ohne Schreibgrenze; die Zustimmung ist gespeichert.",
        )
        for german in german_texts:
            with self.subTest(german=german):
                english = entries.get(german)
                self.assertTrue(
                    english, "no English entry for: " + german)
                self.assertNotEqual(
                    german, english,
                    "the English entry is the German text: " + german)

    def test_every_set_attr_tx_key_has_an_english_entry(self):
        """Precondition: literal text arguments of setAttrTx/setAttrTxVars in
        ``bin/web/*.js``, including both branches of ternaries.
        Action: look up each key in the effective English dictionary.
        Expected: every key resolves, except the documented ALLOW_LIST;
        variable keys that are not literals are skipped.
        Failure: an aria-label/title would stay German in English mode.
        """
        entries = _english_entries()
        used = _set_attr_tx_keys()
        missing = []
        for key in sorted(used):
            if key in entries or key in ALLOW_LIST:
                continue
            missing.append(
                "%r (used in %s)" % (key, ", ".join(sorted(used[key])))
            )
        self.assertEqual(
            [], missing,
            "setAttrTx keys without an English entry:\n" + "\n".join(missing),
        )


class RunQuestionOriginEnglishCoverageTest(unittest.TestCase):
    """Question cards that target a waiting run agent resolve in English."""

    def test_run_question_origin_texts_have_english_entries(self):
        """Precondition: the effective English dictionaries.
        Action: look up the run-origin badge, target note, output link label
        and post-answer status text.
        Expected: badge and link resolve to their contracted English labels;
        both sentences have a non-empty English entry without German
        fragments. Failure: the run-agent hint stays German in English mode.
        """
        entries = _english_entries()
        contracted = {
            "Agent im Lauf": "Agent in the run",
            "Laufprotokoll öffnen": "Open run log",
        }
        for german, english in contracted.items():
            with self.subTest(german=german):
                self.assertEqual(english, entries.get(german))

        german_sentences = (
            "Deine Antwort geht an den wartenden Lauf-Agenten, nicht an den "
            "Chat. Fortschritt und Ergebnis erscheinen im Laufprotokoll.",
            "Antwort an den Agenten im Lauf gesendet. Fortschritt und Ergebnis "
            "im Laufprotokoll.",
        )
        for german in german_sentences:
            with self.subTest(german=german):
                english = entries.get(german)
                self.assertTrue(english, "no English entry for: " + german)
                self.assertNotEqual(german, english)
                for fragment in (
                    "Laufprotokoll", "Fortschritt", "Deine Antwort", "gesendet"
                ):
                    self.assertNotIn(fragment, english)


class GermanRemnantIdentityCoverageTest(unittest.TestCase):
    """German UI remnants resolve as German identities in German mode."""

    KEYS = (
        "Erledigte anzeigen",
        "Angeheftet",
        "Nur geänderte Felder werden gespeichert.",
        "Änderungen speichern",
        "Projektzuordnungen",
        "Erledigte ausblenden",
        "Projektzuordnungen werden beim Aufklappen geladen",
        "Angeheftete Agenten",
    )

    def test_german_remnants_have_identity_entries_in_base_dictionaries(self):
        """Precondition: the German dictionary modules ``i18n-de-1.js`` and
        ``i18n-de-2.js``.

        Action: look up the eight German UI strings reported as leaked
        English remnants.
        Expected: each key exists in the effective German base dictionaries
        (``de1``/``de2``) with itself as value, so German mode never falls
        back to the English dictionary. Failure: one of the texts stays in
        English in German mode.
        """
        entries = {}
        for name, marker in (("i18n-de-1.js", "de1"),
                             ("i18n-de-2.js", "de2")):
            text = (WEB / name).read_text(encoding="utf-8")
            match = re.search(
                r"\b" + marker + r"\s*=\s*\{", text)
            self.assertIsNotNone(
                match, f"German dictionary marker {marker} fehlt in {name}")
            for key, value in _pairs(_object_after(text, match.start())):
                entries[key] = value
        missing = [key for key in self.KEYS if key not in entries]
        self.assertEqual(
            [], missing,
            "German UI remnants without a German dictionary entry:\n"
            + "\n".join(missing),
        )
        wrong = [
            "%r -> %r" % (key, entries[key])
            for key in self.KEYS if entries[key] != key
        ]
        self.assertEqual(
            [], wrong,
            "German UI remnants do not resolve to themselves in German "
            "mode:\n" + "\n".join(wrong),
        )


class VerifyModuleGermanCoverageTest(unittest.TestCase):
    """Verify-scripts UI strings resolve in German mode."""

    def test_placeholder_problem_sentence_has_german_and_english_entries(self):
        """Precondition: the verify module's VIBE_I18N.extend block.
        Action: look up the placeholder problem sentence in both maps.
        Expected: the German source sentence is registered in ``de``
        (non-empty, not the English text) and in ``en`` with a non-empty
        English translation that names the placeholder. Failure: the
        editor would still show the old TODO wording or fall back to the
        other language for the placeholder problem.
        """
        en_entries, de_entries = _verify_extend_entries()
        key = (
            "Dieser Befehl prüft nichts (Platzhalter). "
            "Bitte einen echten Test- oder Build-Befehl eintragen."
        )
        self.assertIn(key, en_entries)
        self.assertIn(key, de_entries)
        self.assertTrue(de_entries[key].strip())
        self.assertTrue(en_entries[key].strip())
        self.assertNotEqual(key, en_entries[key])
        self.assertNotEqual(en_entries[key], de_entries[key])
        self.assertIn("placeholder", en_entries[key])

    def test_every_verify_english_key_has_a_german_entry(self):
        """Precondition: the verify module's single VIBE_I18N.extend block.
        Action: compare the keys and values of that block's ``en`` and ``de``
        objects.
        Expected: every German source key in ``en`` also has an entry in the
        same block's ``de`` object. This also applies to keys that already
        exist in a base German dictionary, because the test checks the
        module's own block. No ``de`` value is empty, and for keys with a real
        English translation (``en[key] != key``) the ``de`` value is not that
        English text. German rewording remains allowed.
        Failure: a verify UI string falls back to English in German mode,
        renders empty, or its German entry was replaced by the English text.
        """
        en_entries, de_entries = _verify_extend_entries()
        self.assertGreater(
            len(en_entries), 0,
            "verify module extend block not found or has no English entries",
        )
        missing = [key for key in en_entries if key not in de_entries]
        self.assertEqual(
            [], missing,
            "verify module strings without a German entry:\n" + "\n".join(missing),
        )
        empty = [key for key in en_entries if not de_entries[key].strip()]
        self.assertEqual(
            [], empty,
            "verify module strings with an empty German value:\n" + "\n".join(empty),
        )
        english = [
            "%r: de=%r, en=%r" % (key, de_entries[key], en_entries[key])
            for key in sorted(en_entries)
            if en_entries[key] != key and de_entries[key] == en_entries[key]
        ]
        self.assertEqual(
            [], english,
            "verify module German values equal to the English text:\n"
            + "\n".join(english),
        )

    def test_generic_template_hint_key_replaces_unknown_type_key(self):
        """Precondition: the verify module's ``en`` and ``de`` objects.
        Action: look up the new template-hint key and the former
        unknown-type key in both objects of the same extend block.
        Expected: the new key is present in both languages, keeps its
        ``{{type}}`` placeholder in the English translation, is the
        identity in ``de`` and differs from the German key in ``en``;
        the former key is gone from both objects. Failure: a ``generic``
        project still renders the unknown-type wording, the type is not
        interpolated, or a language falls back to the other one.
        """
        en_entries, de_entries = _verify_extend_entries()
        new_key = (
            "Für den Typ {{type}} gibt es keine Prüf-Vorlage "
            "– bitte Befehle manuell eintragen.")
        old_key = "Unbekannter Projekttyp: keine Vorlage verfügbar."

        self.assertNotIn(
            old_key, en_entries,
            "former unknown-type key still registered in en: " + old_key)
        self.assertNotIn(
            old_key, de_entries,
            "former unknown-type key still registered in de: " + old_key)
        self.assertIn(
            new_key, en_entries, "new template-hint key missing in en")
        self.assertIn(
            new_key, de_entries, "new template-hint key missing in de")
        self.assertIn(
            "{{type}}", en_entries[new_key],
            "English template-hint loses the {{type}} placeholder: "
            + en_entries[new_key])
        self.assertEqual(
            new_key, de_entries[new_key],
            "German template-hint is not the identity of its key")
        self.assertNotEqual(
            new_key, en_entries[new_key],
            "English template-hint is still the German key text")


class CentralGermanDictionaryCoverageTest(unittest.TestCase):
    """Central dictionary strings resolve in German mode (no English fallback)."""

    # The strings reported in the mixed-language dashboard: the German source
    # key and the (already registered) English text. In German mode each key
    # must render as the German source itself, never as the English text.
    REPORTED_STRINGS = {
        "Angeheftet": "Pinned",
        "Angeheftete Agenten": "Pinned agents",
        "Erledigte anzeigen": "Show done",
        "Nur geänderte Felder werden gespeichert.": "Only changed fields are saved.",
        "Änderungen speichern": "Save changes",
        "Projektzuordnungen": "Project assignments",
        "Projektzuordnungen werden beim Aufklappen geladen":
            "Project assignments are loaded when expanded",
    }

    def test_every_central_english_key_has_a_german_entry(self):
        """Precondition: the central dictionaries i18n-en-1/2.js and
        i18n-de-1/2.js. Action: compare the merged central key sets and
        values. Expected: every central English key also has a German entry
        (identity entries for terms spelled the same in both languages are
        fine), no value is empty, the ``{{...}}`` placeholders match, and a
        German value is never the English text of a real translation.
        Failure: a dashboard string falls back to English in German mode
        (``t()`` in ``bin/web/i18n-core.js`` uses the English dictionary as
        its fallback), renders empty, or loses a placeholder.
        """
        en_entries, de_entries = _central_dictionary_entries()
        self.assertGreater(
            len(en_entries), 1000,
            "central English dictionary not found or suspiciously small",
        )
        self.assertGreater(
            len(de_entries), 1000,
            "central German dictionary not found or suspiciously small",
        )
        missing = [key for key in en_entries if key not in de_entries]
        self.assertEqual(
            [], missing,
            "central strings without a German entry "
            "(German mode falls back to English):\n" + "\n".join(sorted(missing)),
        )
        empty = [key for key in en_entries if not de_entries[key].strip()]
        self.assertEqual(
            [], empty,
            "central strings with an empty German value:\n" + "\n".join(empty),
        )
        mismatched = [
            "%s: en=%s, de=%s" % (
                key,
                sorted(PLACEHOLDER_RE.findall(en_entries[key])),
                sorted(PLACEHOLDER_RE.findall(de_entries[key])),
            )
            for key in sorted(en_entries)
            if sorted(PLACEHOLDER_RE.findall(en_entries[key]))
            != sorted(PLACEHOLDER_RE.findall(de_entries[key]))
        ]
        self.assertEqual(
            [], mismatched,
            "central placeholders differ between en and de:\n"
            + "\n".join(mismatched),
        )
        english = [
            "%r: de=%r, en=%r" % (key, de_entries[key], en_entries[key])
            for key in sorted(en_entries)
            if en_entries[key] != key and de_entries[key] == en_entries[key]
        ]
        self.assertEqual(
            [], english,
            "central German values equal to the English text:\n"
            + "\n".join(english),
        )

    def test_reported_strings_render_in_german_in_german_mode(self):
        """Precondition: the central dictionaries. Action: look up the
        reported dashboard strings (``Angeheftet``, ``Erledigte anzeigen``,
        ``Nur geänderte Felder werden gespeichert.``, ``Änderungen
        speichern``, ``Projektzuordnungen``) in both central dictionaries.
        Expected: the English entry keeps its contracted English text
        (``Pinned``, ``Show done``, ...) and the German entry is the German
        source text itself, so German mode shows German. Failure: the
        German entry is missing and German mode shows ``Pinned``,
        ``Show done (0)``, ``Only changed fields are saved.``,
        ``Save changes`` or ``Project assignments``.
        """
        en_entries, de_entries = _central_dictionary_entries()
        for key, english in self.REPORTED_STRINGS.items():
            with self.subTest(key=key):
                self.assertEqual(english, en_entries.get(key))
                self.assertEqual(key, de_entries.get(key))


class GermanThemeAndRunLabelsTest(unittest.TestCase):
    """The header theme toggle and the run-phase heading are German in
    German mode and unchanged in English mode."""

    def test_theme_button_german_label_is_darstellung_and_english_stays_theme(self):
        """Precondition: the ``VIBE_I18N.extend`` block of
        ``nova-core-shell.js``. Action: look up the ``Theme`` key in both
        languages. Expected: ``de`` renders ``Darstellung`` while ``en``
        stays ``Theme``. Failure: the German header still shows the
        English word ``Theme`` on the toggle button.
        """
        en_entries, de_entries = _module_extend_entries("nova-core-shell.js")
        self.assertEqual("Darstellung", de_entries.get("Theme"))
        self.assertEqual("Theme", en_entries.get("Theme"))

    def test_theme_toggle_tooltip_german_is_darstellung_wechseln_and_english_is_toggle_theme(
            self):
        """Precondition: the ``VIBE_I18N.extend`` block of
        ``nova-core-shell.js``. Action: look up the ``Theme wechseln`` key
        in both languages. Expected: ``de`` renders ``Darstellung
        wechseln`` (the toggle's tooltip/aria-label) while ``en`` stays
        ``Toggle theme``. Failure: the German tooltip still says
        ``Theme wechseln``.
        """
        en_entries, de_entries = _module_extend_entries("nova-core-shell.js")
        self.assertEqual("Darstellung wechseln", de_entries.get("Theme wechseln"))
        self.assertEqual("Toggle theme", en_entries.get("Theme wechseln"))

    def test_run_phase_heading_german_is_lauf_and_english_stays_run(self):
        """Precondition: the ``VIBE_I18N.extend`` block of ``nova-output.js``.
        Action: look up the ``Run`` key in both languages. Expected: ``de``
        renders ``Lauf`` while ``en`` stays ``Run``. Failure: the German
        run-phases help still heads the first phase with the English word
        ``Run``.
        """
        en_entries, de_entries = _module_extend_entries("nova-output.js")
        self.assertEqual("Lauf", de_entries.get("Run"))
        self.assertEqual("Run", en_entries.get("Run"))

    def test_theme_and_run_keys_are_used_at_their_call_sites(self):
        """Precondition: ``nova-core-shell.js`` and ``nova-output.js``.
        Action: look for the label keys at their call sites. Expected: the
        theme button label goes through ``tr('Theme')``, its tooltip/aria
        key ``Theme wechseln`` is handed to ``setChromeLabel`` (which sets
        aria-label/title through ``tr()``), and the run-phase heading goes
        through ``tr('Run')``. Failure: a label is hardcoded instead of
        translated, so the dictionary entries above never reach the UI.
        """
        shell = (WEB / "nova-core-shell.js").read_text(encoding="utf-8")
        output = (WEB / "nova-output.js").read_text(encoding="utf-8")
        self.assertRegex(shell, r"tr\(\s*'Theme'\s*\)")
        self.assertRegex(
            shell,
            r"setChromeLabel\(\s*themeToggle\s*,\s*'Theme wechseln'\s*\)")
        self.assertRegex(output, r"tr\(\s*'Run'\s*\)")


if __name__ == "__main__":
    unittest.main()
