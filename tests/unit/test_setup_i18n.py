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


OPENCODE_CONSTANTS = (
    "NV_OPENCODE_STATE_MESSAGES",
    "NV_OPENCODE_HINT_MESSAGES",
    "NV_OPENCODE_REASONS",
    "NV_OPENCODE_TEST_RESULTS",
    "NV_OPENCODE_ERRORS",
)

# GH-296 (ON-8): die beiden Voraussetzungen, die der OpenCode-Schritt bei der
# Harness-Frage nennt. Die deutschen Quelltexte sind die Schlüssel im
# ``VIBE_I18N.extend``-Block; der Coder legt sie exakt so an und rendert sie
# via ``tr(...)`` im OpenCode-Schritt.
OPENCODE_PREREQUISITE_KEYS = (
    "Voraussetzung: OpenCode ist installiert (npm install -g @opencode/cli).",
    "Voraussetzung: Modell-Provider oder OAuth-Anmeldung (vibe models).",
)

# GH-324: Hinweise des Tresor-Bootstraps, darunter der neue Fall „Schlüssel ist
# bereits verfügbar“, den ``createVaultKey`` anhand ``answer.source`` wählt.
VAULT_BOOTSTRAP_KEYS = (
    "Tresorschlüssel anlegen",
    "Tresorschlüssel angelegt.",
    "Tresorschlüssel ist bereits verfügbar.",
    "Der Tresorschlüssel konnte nicht angelegt werden.",
)

# GH-420: Texte der getrennten Zustände „Schlüssel gespeichert“,
# „Anbieter erreichbar“ und „Modell funktioniert“. Die deutschen
# Quellschlüssel werden von der OpenCode-Ansicht via ``tr(...)`` bzw. über
# ``NV_OPENCODE_HINT_MESSAGES``/``NV_OPENCODE_TEST_RESULTS`` gerendert und
# müssen in beiden Tabellen des ``VIBE_I18N.extend``-Blocks von
# ``nova-setup.js`` mit exakt diesen Werten registriert sein.
OPENCODE_CHECK_TEXTS = {
    "Erreichbar": "Reachable",
    "Nicht erreichbar": "Not reachable",
    "Modell prüfen": "Check model",
    "Modell geprüft": "Model checked",
    "Mitgliedschaft abgelaufen.": "Membership expired.",
}
OPENCODE_PROVIDER_UNCHECKED_HINT = (
    "Mindestens ein verbundener Anbieter wurde noch nicht geprüft. "
    "Ob ein Modell wirklich antwortet, ist noch nicht sicher."
)
OPENCODE_PROVIDER_UNCHECKED_HINT_EN = (
    "At least one connected provider has not been checked yet. "
    "Whether a model really responds is not yet certain."
)

# GH-338: Beschriftungen der vier Installationspfade, die der
# Entwicklungsordner-Schritt aus ``GET /api/paths`` anzeigt. Links steht der
# deutsche Quellschlüssel, rechts die Beschriftung der englischen Oberfläche.
WORKSPACE_SETUP_PATH_LABELS = {
    "Arbeitsbereich": "Workspace",
    "Installationsort": "Install location",
    "Logverzeichnis": "Log directory",
    "Datenablage": "Data location",
}

# Die ON-2-Tabellen haben nackte Schlüssel (``A: '...'``), keine
# Zeichenketten-Schlüssel wie der Extend-Block.
BARE_PAIR = re.compile(
    r"^\s*([A-Za-z_][A-Za-z0-9_]*)\s*:\s*([\"'])((?:\\.|(?!\2).)*)\2",
    re.MULTILINE | re.DOTALL,
)


def _bare_pairs(body):
    for match in BARE_PAIR.finditer(body):
        yield (match.group(1),
               _unescape_js_string(match.group(2), match.group(3)))


def _opencode_constant_entries():
    """German source texts referenced as ``tr(VAR[key])`` in the setup module.

    These values are identifiers at the call site, not string literals, so the
    literal-pair scan in ``_setup_extend_entries`` cannot see them.
    """
    if not SETUP_JS.is_file():
        return []
    text = SETUP_JS.read_text(encoding="utf-8")
    entries = []
    for name in OPENCODE_CONSTANTS:
        marker = re.search(r"\b" + re.escape(name) + r"\s*=\s*\{", text)
        if marker is None:
            continue
        for key, value in _bare_pairs(_object_after(text, marker.end() - 1)):
            entries.append((name, key, value))
    return entries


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

    def test_finish_step_and_option_labels_are_bilingual(self):
        """GH-341: Der Abschlussschritt und seine vier Optionen sind DE/EN.

        Die englischen Werte folgen dem Vertrag; beim Arbeitspaket wird die
        bestehende Schreibweise ``First work package`` ebenfalls akzeptiert.
        """
        en, de = _setup_extend_entries()

        expected = {
            "Fertig": "Finish",
            "Erstes Projekt": "First project",
            "Erste Agenten": "First agents",
            "Erstes Team": "First team",
        }
        for key, english in expected.items():
            with self.subTest(key=key):
                self.assertIn(key, de, "Deutscher Schlüssel fehlt: " + key)
                self.assertIn(key, en, "Englischer Schlüssel fehlt: " + key)
                self.assertEqual(de[key], key)
                self.assertEqual(english, en[key])

        package_key = "Erstes Arbeitspaket"
        self.assertIn(package_key, de)
        self.assertIn(package_key, en)
        self.assertIn(
            en[package_key],
            ("First workpackage", "First work package"),
            "Die Arbeitspaket-Option ist nicht englisch beschriftet: "
            + repr(en[package_key]))

        hint = "Zuerst ein Projekt anlegen."
        self.assertIn(hint, de, "Der Sperrhinweis fehlt auf Deutsch")
        self.assertIn(hint, en, "Der Sperrhinweis fehlt auf Englisch")
        self.assertTrue(de[hint].strip())
        self.assertNotEqual(de[hint], en[hint],
                            "Der Sperrhinweis ist nicht übersetzt")

    def test_opencode_access_missing_code_texts_are_bilingual(self):
        """GH-492: Der neue Code ``opencode_access_missing`` ist DE/EN da.

        Vorbedingung: die Code-Tabellen ``NV_SETUP_CODE_MESSAGES`` und
        ``NV_SETUP_CODE_HINTS`` in ``nova-setup.js`` sowie der
        ``VIBE_I18N.extend``-Block derselben Datei.
        Aktion: beide Tabelleneinträge zum Code lesen und ihre deutschen
        Quelltexte in beiden Sprachen des Extend-Blocks nachschlagen.
        Erwartung: Meldung und Hinweis sind vorhanden, nicht leer, auf
        Deutsch der Quelltext selbst und auf Englisch übersetzt, mit
        gleichen Platzhaltern; die Meldung nennt in beiden Sprachen den
        fehlenden Provider-/Zugangszusammenhang. Fehlerfall: der Schritt
        oder der Abschluss zeigt den deutschen Text im Englischen (oder
        umgekehrt) oder einen rohen Code.
        """
        text = SETUP_JS.read_text(encoding="utf-8") if SETUP_JS.is_file() else ""
        tables = {}
        for name in ("NV_SETUP_CODE_MESSAGES", "NV_SETUP_CODE_HINTS"):
            marker = re.search(r"\b" + re.escape(name) + r"\s*=\s*\{", text)
            self.assertIsNotNone(marker, "Tabelle %s fehlt" % name)
            tables[name] = dict(_bare_pairs(
                _object_after(text, marker.end() - 1)))

        en_entries, de_entries = _setup_extend_entries()
        for table_name, table in tables.items():
            with self.subTest(table=table_name):
                self.assertIn(
                    "opencode_access_missing", table,
                    "%s kennt opencode_access_missing nicht" % table_name)
                german = table["opencode_access_missing"]
                self.assertTrue(german.strip(), table_name)
                self.assertEqual(german, de_entries.get(german),
                                 "Deutsch ist nicht der Quelltext selbst")
                english = en_entries.get(german, "")
                self.assertTrue(english.strip(), table_name)
                self.assertNotEqual(german, english, table_name)
                self.assertEqual(
                    _placeholders(german), _placeholders(english), table_name)

        # Die Schleife oben hat den Code in beiden Tabellen belegt.
        message_de = tables["NV_SETUP_CODE_MESSAGES"][
            "opencode_access_missing"]
        message_en = en_entries.get(message_de, "")
        self.assertRegex(
            message_de, r"(?i)anbieter|zugang|provider", message_de)
        self.assertRegex(
            message_de,
            r"(?i)nicht verbunden|kein[^.]*?(verbunden|anbieter|zugang|provider)"
            r"|noch nicht|fehlt|nicht eingerichtet",
            message_de)
        self.assertRegex(
            message_en, r"(?i)provider|access", message_en)
        self.assertRegex(
            message_en,
            r"(?i)not connected|no [^.]*connected|missing|not yet"
            r"|no (provider|access)",
            message_en)

    def test_vibe_agent_step_and_panel_labels_are_bilingual(self):
        """GH-339: Der neue Pflichtschritt und seine Formularfelder DE/EN.

        Die Registerkarte heißt auf Deutsch ``Vibe-Agent`` und auf Englisch
        ``Vibe agent``; Name, Prompt, Anlegen-Knopf und die optional
        eingeklappte Modellliste tragen eigene Übersetzungen.
        """
        en, de = _setup_extend_entries()
        expected = {
            "Vibe-Agent": "Vibe agent",
            "Name des Vibe-Agenten": "Vibe agent name",
            "Prompt für den Vibe-Agenten": "Prompt for the vibe agent",
            "Vibe-Agent anlegen": "Create vibe agent",
            "Modelle (optional)": "Models (optional)",
        }
        for key, english in expected.items():
            with self.subTest(key=key):
                self.assertIn(key, de, "Deutscher Schlüssel fehlt: " + key)
                self.assertIn(key, en, "Englischer Schlüssel fehlt: " + key)
                self.assertEqual(key, de[key])
                self.assertEqual(english, en[key])

    def test_workspace_setup_path_labels_are_bilingual(self):
        """GH-338: Die vier Installationspfade sind in DE und EN beschriftet.

        Der Entwicklungsordner-Schritt zeigt Arbeitsbereich, Installationsort,
        Logverzeichnis und Datenablage aus ``GET /api/paths``; fehlt eine
        Beschriftung in einer Sprache, fällt sie auf den deutschen Quelltext
        zurück. Die Suche umfasst alle Frontend-Wörterbücher, damit die
        Registrierung im Setup-Modul oder in den globalen i18n-Dateien zählt.
        """
        en, de = _translation_maps()
        missing = [
            "%s: %r" % (lang, key)
            for key in WORKSPACE_SETUP_PATH_LABELS
            for lang, entries in (("en", en), ("de", de))
            if key not in entries or not entries[key].strip()
        ]
        self.assertEqual(
            [], missing,
            "Beschriftungen der Installationspfade ohne Übersetzung:\n"
            + "\n".join(missing),
        )
        for key, english in WORKSPACE_SETUP_PATH_LABELS.items():
            with self.subTest(label=key):
                self.assertEqual(key, de[key])
                self.assertEqual(english, en[key])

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


    def test_too_broad_error_states_the_rule_and_an_example_in_both_languages(self):
        """Precondition: the ``path_too_broad`` entries of
        ``NV_WORKSPACE_ERRORS`` and ``NV_FS_ERRORS``.

        Action: look each German source text up in the unified en/de
        dictionaries, render it with a rejected path (and an example path
        wherever the text asks for one), and check the rule groups.
        Expected: in German the folder rule (contains the project folders
        as subfolders; system folders and the home directory itself are
        too broad) and a concrete valid example path; in English the same
        content, actually translated, with identical placeholders. The
        German rendering is the source text itself (identity in ``de``),
        so the German UI cannot fall back to the English text. Failure:
        the user is only told the path is too broad, or sees the other
        language (the PO finding behind this ticket).
        """
        text = SETUP_JS.read_text(encoding="utf-8") if SETUP_JS.is_file() else ""
        en, de = _translation_maps()

        def render(value):
            def replace(match):
                name = match.group(1)
                if name == "path":
                    return "/home/user"
                if name == "example":
                    return "/home/user/Entwicklung"
                return "beispiel"
            return PLACEHOLDER.sub(replace, value)

        for table_name in ("NV_WORKSPACE_ERRORS", "NV_FS_ERRORS"):
            with self.subTest(table=table_name):
                marker = re.search(
                    r"\b" + re.escape(table_name) + r"\s*=\s*\{", text)
                self.assertIsNotNone(
                    marker, "Tabelle %s fehlt in nova-setup.js" % table_name)
                entries = dict(_bare_pairs(
                    _object_after(text, marker.end() - 1)))
                self.assertIn(
                    "path_too_broad", entries,
                    "%s ohne path_too_broad" % table_name)
                source = entries["path_too_broad"]
                for lang, mapping in (("en", en), ("de", de)):
                    self.assertIn(
                        source, mapping,
                        "%s.path_too_broad ohne %s-Eintrag: %r"
                        % (table_name, lang, source))
                    self.assertTrue(
                        mapping[source].strip(),
                        "%s.path_too_broad %s-Text ist leer" % (table_name, lang))
                # The German source text renders as itself; English differs.
                self.assertEqual(source, de[source],
                                 "Der deutsche Zu-breiter-Text ist nicht "
                                 "der Quelltext selbst: " + table_name)
                self.assertNotEqual(source, en[source],
                                    "Der englische Zu-breiter-Text ist "
                                    "nicht übersetzt: " + table_name)
                self.assertEqual(
                    _placeholders(source), _placeholders(en[source]),
                    "Platzhalter EN weichen ab: " + table_name)

                de_low = render(de[source]).lower()
                self.assertTrue(
                    any(w in de_low for w in
                        ("enthält", "enthaelt", "beinhaltet")),
                    "DE nennt die Enthält-Regel nicht: " + repr(de[source]))
                self.assertTrue(
                    any(w in de_low for w in ("projektordner", "unterordner")),
                    "DE nennt Projektordner/Unterordner nicht: "
                    + repr(de[source]))
                self.assertIn(
                    "systemordner", de_low,
                    "DE nennt Systemordner nicht: " + repr(de[source]))
                self.assertTrue(
                    any(w in de_low for w in (
                        "benutzerverzeichnis", "home-verzeichnis",
                        "homeverzeichnis")),
                    "DE nennt das Benutzerverzeichnis nicht: "
                    + repr(de[source]))
                self.assertTrue(
                    any(m in de_low for m in (
                        "z. b.", "z.b.", "beispiel", "~/", "/home/user",
                        "/users/", "c:\\users")),
                    "DE nennt kein Beispiel für einen gültigen Pfad: "
                    + repr(de[source]))
                self.assertNotIn(
                    "too broad", de_low,
                    "DE zeigt den englischen Text: " + repr(de[source]))

                en_low = render(en[source]).lower()
                self.assertTrue(
                    any(w in en_low for w in ("contains", "containing")),
                    "EN nennt die Contains-Regel nicht: " + repr(en[source]))
                self.assertTrue(
                    any(w in en_low for w in ("project folder", "subfolder")),
                    "EN nennt project folders/subfolders nicht: "
                    + repr(en[source]))
                self.assertIn(
                    "system folder", en_low,
                    "EN nennt system folders nicht: " + repr(en[source]))
                self.assertTrue(
                    any(w in en_low for w in ("home directory", "home folder")),
                    "EN nennt die home directory nicht: " + repr(en[source]))
                self.assertTrue(
                    any(m in en_low for m in (
                        "for example", "example", "e.g.", "~/", "/home/user",
                        "/users/", "c:\\users")),
                    "EN nennt kein Beispiel für einen gültigen Pfad: "
                    + repr(en[source]))
                self.assertNotIn(
                    "zu allgemein", en_low,
                    "EN zeigt den deutschen Text: " + repr(en[source]))

    def test_workspace_explanation_states_the_folder_rule_in_both_languages(self):
        """Precondition: the dev-folder explanation rendered at
        ``data-nv-workspace-explanation`` in ``nova-setup.js``.

        Action: extract its ``tr(...)`` source key and look it up in both
        languages. Expected: the text still says Vibe runs no commands and
        deletes nothing, and now also states the rule — a folder that
        contains the project folders as subfolders; if the folder itself
        is a repository it counts as a project. Failure: the user cannot
        tell why a repository folder showed 0 projects.
        """
        text = SETUP_JS.read_text(encoding="utf-8") if SETUP_JS.is_file() else ""
        key = None
        match = re.search(
            r"data-nv-workspace-explanation.*?tr\(\s*'((?:\\.|[^'\\])*)'",
            text, re.DOTALL)
        if match:
            key = _unescape_js_string("'", match.group(1))
        if not key:
            match = re.search(
                r"'(Vibe sucht dort nach Git-Projekten[^']*)'", text)
            if match:
                key = match.group(1)
        self.assertTrue(
            key, "Die Entwicklungsordner-Erklärung wurde nicht gefunden")

        en, de = _translation_maps()
        for lang, mapping in (("en", en), ("de", de)):
            self.assertIn(key, mapping, "Erklärung ohne %s-Eintrag" % lang)
            self.assertTrue(mapping[key].strip(),
                            "Erklärung %s-Text ist leer" % lang)
        self.assertEqual(key, de[key],
                         "Die deutsche Erklärung ist nicht der Quelltext")
        self.assertNotEqual(key, en[key],
                            "Die englische Erklärung ist nicht übersetzt")

        de_low = de[key].lower()
        self.assertIn(
            "keine befehle", de_low,
            "DE-Erklärung nennt weiterhin ‚keine Befehle‘ nicht: "
            + repr(de[key]))
        self.assertTrue(
            any(w in de_low for w in ("löscht nichts", "loescht nichts")),
            "DE-Erklärung nennt ‚löscht nichts‘ nicht mehr: " + repr(de[key]))
        self.assertTrue(
            any(w in de_low for w in ("enthält", "enthaelt", "beinhaltet")),
            "DE-Erklärung nennt die Enthält-Regel nicht: " + repr(de[key]))
        self.assertTrue(
            any(w in de_low for w in ("projektordner", "unterordner")),
            "DE-Erklärung nennt Projektordner/Unterordner nicht: "
            + repr(de[key]))
        self.assertIn(
            "selbst", de_low,
            "DE-Erklärung sagt nicht ‚der Ordner selbst‘: " + repr(de[key]))
        self.assertTrue(
            any(w in de_low for w in
                ("repository", "git-repository", "git-projekt", "repo")),
            "DE-Erklärung nennt das Repository nicht: " + repr(de[key]))
        self.assertTrue(
            any(w in de_low for w in (
                "als projekt", "zählt", "zaehlt", "gilt als", "erkannt",
                "wird gefunden")),
            "DE-Erklärung sagt nicht, dass der Ordner selbst ein Projekt "
            "ist: " + repr(de[key]))

        en_low = en[key].lower()
        self.assertIn(
            "no commands", en_low,
            "EN-Erklärung nennt ‚no commands‘ nicht mehr: " + repr(en[key]))
        self.assertTrue(
            any(w in en_low for w in ("deletes nothing", "does not delete")),
            "EN-Erklärung nennt das Löschen-Verbot nicht: " + repr(en[key]))
        self.assertTrue(
            any(w in en_low for w in ("contains", "containing")),
            "EN-Erklärung nennt die Contains-Regel nicht: " + repr(en[key]))
        self.assertTrue(
            any(w in en_low for w in ("project folder", "subfolder")),
            "EN-Erklärung nennt project folders/subfolders nicht: "
            + repr(en[key]))
        self.assertIn(
            "itself", en_low,
            "EN-Erklärung sagt nicht ‚itself‘: " + repr(en[key]))
        self.assertTrue(
            any(w in en_low for w in ("repository", "git project", "repo")),
            "EN-Erklärung nennt das Repository nicht: " + repr(en[key]))
        self.assertTrue(
            any(w in en_low for w in (
                "counts as", "is a project", "recognised", "recognized",
                "is counted", "is found")),
            "EN-Erklärung sagt nicht, dass der Ordner selbst ein Projekt "
            "ist: " + repr(en[key]))

    def test_opencode_constant_texts_are_registered_in_both_languages(self):
        """Precondition: the five ON-2 message dictionaries in ``nova-setup.js``.

        Action: collect every string value and look it up as a key of the
        module's ``VIBE_I18N.extend`` block. Expected: en and de each contain
        every key, so ``tr(CONSTANTS[key])`` resolves in both languages.
        Failure: a state code, reason, test result or error code renders as
        its raw key in one language.
        """
        entries = _opencode_constant_entries()
        found = {name for name, _key, _value in entries}
        self.assertEqual(
            set(OPENCODE_CONSTANTS), found,
            "ON-2-Nachrichtentabellen fehlen: "
            + ", ".join(sorted(set(OPENCODE_CONSTANTS) - found)),
        )
        self.assertGreater(len(entries), 0, "Keine ON-2-Texte gefunden")

        en_entries, de_entries = _setup_extend_entries()
        for lang, translations in (("en", en_entries), ("de", de_entries)):
            missing = sorted(
                "%s.%s: %r" % (name, key, value)
                for name, key, value in entries
                if value not in translations
            )
            self.assertEqual(
                [], missing,
                "ON-2-Texte ohne " + lang + "-Eintrag:\n" + "\n".join(missing),
            )

    def test_not_connected_error_code_has_german_and_english_texts(self):
        """GH-419 Runde 5: ``not_connected`` ist in ``NV_OPENCODE_ERRORS`` DE/EN.

        Vorbedingung: die Fehlercode-Tabelle ``NV_OPENCODE_ERRORS`` in
        ``nova-setup.js`` und die vereinigten Frontend-Wörterbücher.
        Aktion: den Schlüssel ``not_connected`` in der Tabelle suchen und
        seinen deutschen Quelltext in beiden Sprachen nachschlagen.
        Erwartung: Der Code ist mit einem nicht leeren deutschen Text
        vorhanden; dieser Text ist als Schlüssel in ``de`` (Wert = der
        Quelltext selbst) und in ``en`` (Übersetzung, nicht leer und
        nicht der deutsche Text) registriert, damit
        ``openCodeErrorMessage`` nicht auf die unübersetzte
        Servermeldung zurückfällt. Fehlerfall: Der Code fehlt in der
        Tabelle oder in einer Sprache.
        """
        entries = [
            value
            for name, key, value in _opencode_constant_entries()
            if name == "NV_OPENCODE_ERRORS" and key == "not_connected"
        ]
        self.assertEqual(
            1, len(entries),
            "NV_OPENCODE_ERRORS kennt den Code 'not_connected' nicht",
        )
        german_text = entries[0]
        self.assertTrue(german_text.strip())

        en_entries, de_entries = _translation_maps()
        self.assertIn(german_text, de_entries)
        self.assertEqual(german_text, de_entries[german_text])
        self.assertIn(german_text, en_entries)
        self.assertTrue(en_entries[german_text].strip())
        self.assertNotEqual(
            de_entries[german_text], en_entries[german_text],
            "Der Text zu 'not_connected' ist nicht übersetzt",
        )

    def test_opencode_prerequisite_texts_are_bilingual_with_matching_placeholders(self):
        """Precondition: GH-296 prerequisite texts in the setup extend block.

        Action: look up each German source key in both dictionaries of that
        block, require non-empty values, and compare their ``{{...}}``
        placeholders. Expected: both texts exist in en and de with identical
        placeholders. Failure: a prerequisite falls back to the other language,
        renders blank, or loses a placeholder in one translation.
        """
        en_entries, de_entries = _setup_extend_entries()
        missing, empty, mismatched = [], [], []
        for key in OPENCODE_PREREQUISITE_KEYS:
            for lang, entries in (("en", en_entries), ("de", de_entries)):
                if key not in entries:
                    missing.append("%s: %r" % (lang, key))
                elif not entries[key].strip():
                    empty.append("%s: %r" % (lang, key))
            if key in en_entries and key in de_entries:
                en_placeholders = _placeholders(en_entries[key])
                de_placeholders = _placeholders(de_entries[key])
                if en_placeholders != de_placeholders:
                    mismatched.append(
                        "%r: en=%r, de=%r"
                        % (key, en_placeholders, de_placeholders)
                    )
        self.assertEqual(
            [], missing,
            "OpenCode-Voraussetzungen ohne Übersetzung:\n" + "\n".join(missing),
        )
        self.assertEqual(
            [], empty,
            "Leere OpenCode-Voraussetzungen:\n" + "\n".join(empty),
        )
        self.assertEqual(
            [], mismatched,
            "Unterschiedliche Platzhalter in OpenCode-Voraussetzungen:\n"
            + "\n".join(mismatched),
        )

    def test_vault_bootstrap_toasts_are_bilingual(self):
        """Precondition: the vault-bootstrap strings in the setup extend block.

        Action: look up each GH-324 bootstrap message in both dictionaries.
        Expected: the new existing-key toast is registered and non-empty in en
        and de, just like the create button and its success/error messages.
        Failure: the existing-source branch falls back to the other language.
        """
        en_entries, de_entries = _setup_extend_entries()
        missing = [
            "%s: %r" % (lang, key)
            for key in VAULT_BOOTSTRAP_KEYS
            for lang, entries in (("en", en_entries), ("de", de_entries))
            if key not in entries or not entries[key].strip()
        ]
        self.assertEqual(
            [], missing,
            "Tresor-Bootstrap-Hinweise ohne Übersetzung:\n" + "\n".join(missing),
        )

    def test_model_saved_messages_are_count_based_bilingual_and_truthful(self):
        """Precondition: the OpenCode model-saved messages in the setup
        extend block and their ``tr(...)`` call sites.

        Action: look up the singular and plural count messages in both
        languages, check their ``tr()`` usage, and check that the old
        apply-all claim is neither registered nor used.
        Expected: ``Modell gespeichert: 1 Agent aktualisiert.`` (singular,
        own key) and ``Modell gespeichert: {{count}} Agenten aktualisiert.``
        (plural) exist in en and de with matching placeholders;
        ``Alle Agenten verwenden jetzt {{model}}.`` is gone, so an
        apply-all success reports the actual count instead of claiming
        every agent now uses the model. Failure: the success toast
        overstates coverage or a singular count reads as plural.
        """
        en_entries, de_entries = _setup_extend_entries()
        singular = "Modell gespeichert: 1 Agent aktualisiert."
        plural = "Modell gespeichert: {{count}} Agenten aktualisiert."
        removed = "Alle Agenten verwenden jetzt {{model}}."
        for key in (singular, plural):
            with self.subTest(key=key):
                self.assertIn(key, de_entries, "Deutscher Schlüssel fehlt: " + key)
                self.assertIn(key, en_entries, "Englischer Schlüssel fehlt: " + key)
                self.assertEqual(key, de_entries[key])
                self.assertTrue(en_entries[key].strip())
                self.assertNotEqual(key, en_entries[key])
                self.assertEqual(
                    _placeholders(en_entries[key]), _placeholders(de_entries[key])
                )
        self.assertIn("1", en_entries.get(singular, ""))
        for lang, entries in (("en", en_entries), ("de", de_entries)):
            self.assertNotIn(
                removed, entries,
                "Entfernter Apply-all-Schlüssel ist noch registriert (" + lang + ")",
            )
        text = SETUP_JS.read_text(encoding="utf-8") if SETUP_JS.is_file() else ""
        for key in (singular, plural):
            pattern = r"\btr\(\s*['\"]" + re.escape(key) + r"['\"]"
            self.assertRegex(
                text, pattern,
                "Modell-Gespeichert-Schlüssel wird nicht via tr(...) verwendet: "
                + key,
            )
        removed_pattern = r"\btr\(\s*['\"]" + re.escape(removed) + r"['\"]"
        self.assertIsNone(
            re.search(removed_pattern, text),
            "Die Apply-all-Meldung behauptet weiter pauschal "
            "„Alle Agenten verwenden jetzt …“",
        )

    def test_opencode_check_labels_are_bilingual_in_setup_module(self):
        """GH-420: Die Prüf-Labels des OpenCode-Schritts sind DE/EN fixiert.

        Action: look up each new check label (reachable/not reachable,
        check-model button, model checked, membership expired) and the
        provider-unchecked hint in both dictionaries of the setup
        module's extend block. Expected: German source key as ``de``
        value, the exact English wording as ``en`` value, identical
        placeholders. Failure: a check status falls back to the other
        language or the wording drifts from the browser contract.
        """
        en_entries, de_entries = _setup_extend_entries()
        expected = dict(OPENCODE_CHECK_TEXTS)
        expected[OPENCODE_PROVIDER_UNCHECKED_HINT] = (
            OPENCODE_PROVIDER_UNCHECKED_HINT_EN
        )
        missing, mismatched = [], []
        for key, english in expected.items():
            with self.subTest(key=key):
                self.assertIn(key, de_entries, "Deutscher Schlüssel fehlt: " + key)
                self.assertIn(key, en_entries, "Englischer Schlüssel fehlt: " + key)
                self.assertEqual(key, de_entries[key])
                self.assertEqual(english, en_entries[key])
                if _placeholders(en_entries[key]) != _placeholders(de_entries[key]):
                    mismatched.append(key)
        self.assertEqual([], mismatched, "Platzhalter-Abweichung bei: " + ", ".join(mismatched))

    def test_opencode_check_constants_carry_the_new_texts(self):
        """GH-420: Hint- und Testresult-Tabellen tragen die neuen Texte.

        Action: collect the ON-2 constant tables. Expected:
        ``NV_OPENCODE_HINT_MESSAGES.provider_unchecked`` holds the exact
        hint sentence and ``NV_OPENCODE_TEST_RESULTS.subscription_expired``
        holds ``Mitgliedschaft abgelaufen.`` so the UI renders them via
        ``tr(NV_OPENCODE_HINT_MESSAGES[...])`` /
        ``tr(NV_OPENCODE_TEST_RESULTS[...])``. Failure: the hint or the
        expired-membership reason is missing from a table (the generic
        registration check above would then also miss its translation).
        """
        entries = {
            (name, key): value for name, key, value in _opencode_constant_entries()
        }
        self.assertEqual(
            OPENCODE_PROVIDER_UNCHECKED_HINT,
            entries.get(("NV_OPENCODE_HINT_MESSAGES", "provider_unchecked")),
        )
        self.assertEqual(
            "Mitgliedschaft abgelaufen.",
            entries.get(("NV_OPENCODE_TEST_RESULTS", "subscription_expired")),
        )

    def test_opencode_step_uses_prerequisite_keys_via_tr(self):
        """Precondition: the OpenCode step in ``nova-setup.js``.

        Action: search the module for ``tr('...')`` calls whose literal key is
        each GH-296 prerequisite source text (single or double quoted).
        Expected: both keys are rendered through ``tr()`` so they are
        translated. Failure: a key exists only in the dictionary but is never
        used, or is hard-coded as plain text.
        """
        text = SETUP_JS.read_text(encoding="utf-8") if SETUP_JS.is_file() else ""
        missing = []
        for key in OPENCODE_PREREQUISITE_KEYS:
            pattern = r"\btr\(\s*['\"]" + re.escape(key) + r"['\"]"
            if re.search(pattern, text) is None:
                missing.append(key)
        self.assertEqual(
            [], missing,
            "OpenCode-Voraussetzungen werden nicht via tr(...) verwendet:\n"
            + "\n".join(missing),
        )


# ---------------------------------------------------------------------------
# ON-4: neue Nachrichtentabellen (Validierung, Typbeschreibung, Phasen)
# ---------------------------------------------------------------------------
# Die GH-292-Tabellen liegen jetzt in ``bin/web/nova-setup.js`` und werden
# von ``test_gh292_message_and_template_tables_are_bilingual`` geprüft. Der
# Check below findet dynamisch ``tr(TABELLE[schluessel])``/``bt(TABELLE[schluessel])``-
# Aufrufe in allen nova-Dateien und prüft jeden Tabellenwert als Quellschlüssel
# in beiden Sprachen. Sobald eine neue Tabelle hinzukommt, wird sie ohne
# Änderung dieses Tests erfasst. Bereits bestehende Tabellen sind als
# Baseline ausgenommen, damit der Test nicht an altem, nicht zu GH-292
# gehörendem Verhalten hängt.

WEB = REPO / "bin" / "web"
WEB_JS = sorted(WEB.glob("*.js"))
DYNAMIC_TR = re.compile(r"\b(?:tr|bt)\(\s*([A-Z][A-Z0-9_]*)\s*\[")
BARE_PAIR_INLINE = re.compile(
    r"\b([A-Za-z_][A-Za-z0-9_]*)\s*:\s*([\"'])((?:\\.|(?!\2).)*)\2",
    re.DOTALL,
)
BASELINE_DYNAMIC_TABLES = frozenset({
    "NAV_KEYS",
    "NV_EVAL_STATE_LABELS",
    "NVP_TYPE_HELP",
    "NV_SETTINGS_FEATURE_HELP",
    "NV_SETTINGS_GATE_HELP",
    "NV_SETUP_STEP_NAMES",
    "NV_SETUP_STATE_LABELS",
    "NV_SETUP_CODE_MESSAGES",
    "NV_SETUP_STATE_MESSAGES",
    *OPENCODE_CONSTANTS,
})


def _table_pairs(body):
    """Beliebig formatierte ``schluessel: 'text'``-Paare einer Tabelle."""
    for match in BARE_PAIR_INLINE.finditer(body):
        yield (
            match.group(1),
            _unescape_js_string(match.group(2), match.group(3)),
        )


def _dynamic_constant_tables():
    """``{tabellenname: [(key, quelltext), ...]}`` aller tr/bt-Tabellen."""
    tables = {}
    for path in WEB_JS:
        if path.name.startswith("i18n-"):
            continue
        text = path.read_text(encoding="utf-8")
        for name in sorted(set(DYNAMIC_TR.findall(text))):
            marker = re.search(r"\b" + re.escape(name) + r"\s*=\s*\{", text)
            if marker is None:
                continue
            entries = list(_table_pairs(_object_after(text, marker.end() - 1)))
            if entries:
                tables.setdefault(name, []).extend(entries)
    return tables


JS_LITERAL = re.compile(r"([\"'])((?:\\.|(?!\1).)*)\1", re.DOTALL)

# Diese Tabellen werden nicht direkt als ``tr(TABELLE[key])`` referenziert,
# sondern über eine Zuordnung (Fehlercode → Text) bzw. ein Unterobjekt
# (Vorlage → Titel/Ziel/Kriterien). Sie werden deshalb namentlich geprüft.
GH292_CONSTANT_TABLES = (
    "NV_WORKSPACE_ERRORS",
    "NV_PROJECT_ERRORS",
    "NV_PROJECT_TYPE_DESCRIPTIONS",
    "NV_PACKAGE_TEMPLATES",
)


def _table_string_values(body):
    """Alle Textwerte eines (auch verschachtelten) Tabellenkörpers.

    Zeichenketten-Schlüssel werden übersprungen: ihnen folgt ein Doppelpunkt,
    kein Trenn- oder Abschlusszeichen.
    """
    values = []
    for match in JS_LITERAL.finditer(body):
        if body[match.end():].lstrip().startswith(":"):
            continue
        try:
            value = _unescape_js_string(match.group(1), match.group(2))
        except ValueError:
            continue
        if value.strip():
            values.append(value)
    return values


def _translation_maps():
    """Vereinigte ``en``/``de``-Wörterbücher aller Frontend-Quellen."""
    en, de = {}, {}
    for name, target in (
        ("i18n-en-1.js", en), ("i18n-en-2.js", en),
        ("i18n-de-1.js", de), ("i18n-de-2.js", de),
    ):
        text = (WEB / name).read_text(encoding="utf-8")
        marker = re.search(r"\b(?:en1|en2|de1|de2)\s*=\s*\{", text)
        if marker is None:
            continue
        for key, value in _pairs(_object_after(text, marker.start())):
            target[key] = value
    for path in WEB_JS:
        if path.name.startswith("i18n-"):
            continue
        text = path.read_text(encoding="utf-8")
        for call in EXTEND_CALL.finditer(text):
            tail = text[call.end():]
            en_marker = re.search(r"\ben\s*:\s*\{", tail)
            de_marker = re.search(r"\bde\s*:\s*\{", tail)
            if not en_marker or not de_marker:
                continue
            for key, value in _pairs(_object_after(tail, en_marker.start())):
                en[key] = value
            for key, value in _pairs(_object_after(tail, de_marker.start())):
                de[key] = value
    mcp = WEB / "nova-settings-mcp.js"
    if mcp.is_file():
        text = mcp.read_text(encoding="utf-8")
        marker = re.search(r"NV_SETTINGS_TEXTS\s*=\s*\{", text)
        if marker is not None:
            for key, value in _pairs(_object_after(text, marker.start())):
                en[key] = value
    return en, de


class NewConstantTableI18nTest(unittest.TestCase):
    """Neue dynamisch referenzierte Texte sind in DE und EN vollständig."""

    def test_dynamic_table_collector_sees_the_known_baseline(self):
        """Vorbedingung: bestehende Nachrichtentabellen im Frontend.

        Aktion: dynamisch alle ``tr(TABELLE[...])``/``bt(...)``-Tabellen
        sammeln. Erwartung: die als Baseline bekannten Tabellen werden
        gefunden, damit der neue Check nicht leer durchläuft.
        """
        found = _dynamic_constant_tables()
        self.assertTrue(
            BASELINE_DYNAMIC_TABLES & set(found),
            "Der Collector findet keine bekannten Tabellen: " + repr(sorted(found)),
        )

    def test_new_dynamic_tables_have_bilingual_entries_and_equal_placeholders(self):
        """Vorbedingung: alle nicht zur Baseline gehörenden tr/bt-Tabellen.

        Aktion: jeder Tabellenwert wird als Quellschlüssel in den
        vereinigten ``en``- und ``de``-Wörterbüchern gesucht und die
        Platzhalter von Quelle, EN und DE verglichen.
        Erwartung: jede Nachricht, Typbeschreibung und Phasenerklärung hat
        Einträge in beiden Sprachen mit identischen Platzhaltern. Neue
        Tabellen werden automatisch erfasst, sobald sie im Frontend liegen.
        """
        tables = {
            name: entries
            for name, entries in _dynamic_constant_tables().items()
            if name not in BASELINE_DYNAMIC_TABLES
        }
        en, de = _translation_maps()
        missing, mismatched = [], []
        for name in sorted(tables):
            for key, source in tables[name]:
                label = "%s.%s (%r)" % (name, key, source)
                if source not in en:
                    missing.append("en: " + label)
                if source not in de:
                    missing.append("de: " + label)
                variants = _placeholders(source)
                for lang, mapping in (("en", en), ("de", de)):
                    if source in mapping:
                        actual = _placeholders(mapping[source])
                        if actual != variants:
                            mismatched.append(
                                "%s: %s quell=%r %s=%r"
                                % (label, lang, variants, lang, actual)
                            )
        self.assertEqual([], missing,
                         "Neue Texte ohne Übersetzung:\n" + "\n".join(missing))
        self.assertEqual(
            [], mismatched,
            "Unterschiedliche Platzhalter in neuen Texten:\n"
            + "\n".join(mismatched),
        )

    def test_gh292_message_and_template_tables_are_bilingual(self):
        """Vorbedingung: GH-292-Nachrichten-, Typ- und Vorlagentabellen.

        Aktion: alle Textwerte der Tabellen (auch verschachtelte Vorlagen)
        werden in den vereinigten ``en``/``de``-Wörterbüchern gesucht und
        Platzhalter von Quelle, EN und DE verglichen.
        Erwartung: jeder Wert ist in beiden Sprachen registriert und verwendet
        dieselben Platzhalter. Fehlende Tabellen werden für diesen statischen
        Check übersprungen; ihre tatsächliche Darstellung prüft die
        Browser-Runde.
        """
        setup_js = SETUP_JS.read_text(encoding="utf-8") if SETUP_JS.is_file() else ""
        en, de = _translation_maps()
        checked, missing, mismatched = 0, [], []
        for name in GH292_CONSTANT_TABLES:
            marker = re.search(r"\b" + re.escape(name) + r"\s*=\s*\{", setup_js)
            if marker is None:
                continue
            checked += 1
            for source in _table_string_values(
                _object_after(setup_js, marker.end() - 1)
            ):
                label = "%s: %r" % (name, source)
                if source not in en:
                    missing.append("en: " + label)
                if source not in de:
                    missing.append("de: " + label)
                variants = _placeholders(source)
                for lang, mapping in (("en", en), ("de", de)):
                    if source in mapping:
                        actual = _placeholders(mapping[source])
                        if actual != variants:
                            mismatched.append(
                                "%s -> %s %r (erwartet %r)"
                                % (label, lang, actual, variants)
                            )
        self.assertGreater(
            checked, 0,
            "Keine der GH-292-Tabellen gefunden: "
            + ", ".join(GH292_CONSTANT_TABLES),
        )
        self.assertEqual([], missing,
                         "GH-292-Texte ohne Übersetzung:\n" + "\n".join(missing))
        self.assertEqual(
            [], mismatched,
            "Unterschiedliche Platzhalter in GH-292-Texten:\n"
            + "\n".join(mismatched),
        )

    def test_project_type_help_covers_every_template_type_bilingually(self):
        """Vorbedingung: ``NVP_TYPE_HELP`` in der Projektstatus-Ansicht.

        Aktion: die Einträge der Tabelle lesen und gegen die vereinigten
        Übersetzungen prüfen. Erwartung: ``generic``, ``android``,
        ``docker``, ``web`` und ``rebuild`` haben eigene, vom
        ``generic``-Text verschiedene Einträge; die Texte der drei
        früheren Lücken (``docker``/``web``/``rebuild``) sind in beiden
        Sprachen registriert und verwenden dieselben Platzhalter.
        """
        entries = dict(_dynamic_constant_tables().get("NVP_TYPE_HELP", []))
        self.assertTrue(
            entries, "NVP_TYPE_HELP wurde nicht als tr()-Tabelle gefunden"
        )
        for typ in ("generic", "android", "docker", "web", "rebuild"):
            self.assertIn(typ, entries, "NVP_TYPE_HELP ohne Eintrag für " + typ)
            self.assertTrue(
                entries[typ].strip(), "NVP_TYPE_HELP.%s ist leer" % typ
            )
        for typ in ("docker", "web", "rebuild"):
            self.assertNotEqual(
                entries["generic"], entries[typ],
                "NVP_TYPE_HELP.%s wiederholt den generic-Text" % typ,
            )
        en, de = _translation_maps()
        missing, mismatched = [], []
        for typ in ("docker", "web", "rebuild"):
            source = entries[typ]
            for lang, mapping in (("en", en), ("de", de)):
                if source not in mapping:
                    missing.append("%s: NVP_TYPE_HELP.%s (%r)" % (lang, typ, source))
                elif _placeholders(mapping[source]) != _placeholders(source):
                    mismatched.append(
                        "%s: NVP_TYPE_HELP.%s Platzhalter %r statt %r"
                        % (lang, typ, _placeholders(mapping[source]),
                           _placeholders(source))
                    )
        self.assertEqual(
            [], missing,
            "Typ-Hilfetexte ohne Übersetzung:\n" + "\n".join(missing),
        )
        self.assertEqual(
            [], mismatched,
            "Typ-Hilfetexte mit abweichenden Platzhaltern:\n"
            + "\n".join(mismatched),
        )


PROVIDER_CATALOG_ATTRS = (
    "data-nv-opencode-provider-catalog",
    "data-nv-opencode-provider-search",
    "data-nv-opencode-provider-option",
    "data-nv-opencode-provider-doc",
    "data-nv-opencode-provider-custom",
)
TR_OR_BT_LITERAL = re.compile(
    r"\b(?:tr|bt)\(\s*(['\"])((?:\\.|(?!\1).)*)\1", re.DOTALL
)


def _catalog_explorer_body():
    """Körper der Funktion, die den Anbieter-Explorer rendert."""
    if not SETUP_JS.is_file():
        return ""
    text = SETUP_JS.read_text(encoding="utf-8")
    marker = text.find("'data-nv-opencode-provider-catalog'")
    if marker < 0:
        marker = text.find('"data-nv-opencode-provider-catalog"')
    if marker < 0:
        return ""
    start = text.rfind("function ", 0, marker)
    if start < 0:
        return ""
    return _object_after(text, text.find("{", start))


def _explorer_translation_keys():
    """Alle ``tr``/``bt``-Quelltexte im Explorer (als Registrierungsschlüssel).

    Literale und dynamische Tabellen (``tr(TABELLE[schluessel])``) sind beide
    zulässig; die Prüfung hängt nicht an der Aufrufform.
    """
    body = _catalog_explorer_body()
    keys = []
    for match in TR_OR_BT_LITERAL.finditer(body):
        try:
            value = _unescape_js_string(match.group(1), match.group(2))
        except ValueError:
            continue
        if value.strip() and value not in keys:
            keys.append(value)
    if keys:
        return keys
    text = SETUP_JS.read_text(encoding="utf-8") if SETUP_JS.is_file() else ""
    for name in DYNAMIC_TR.findall(body):
        marker = re.search(r"\b" + re.escape(name) + r"\s*=\s*\{", text)
        if marker is None:
            continue
        for _key, value in _bare_pairs(_object_after(text, marker.end() - 1)):
            if value.strip() and value not in keys:
                keys.append(value)
    return keys


class ProviderCatalogI18nTest(unittest.TestCase):
    """Der neue Anbieter-Explorer ist verdrahtet und zweisprachig registriert."""

    def test_provider_catalog_hooks_exist_in_setup_module(self):
        """Vorbedingung: ``nova-setup.js`` mit dem OpenCode-Schritt.

        Aktion: statisch nach den Vertrags-Selektoren des Explorers suchen.
        Erwartung: Container, Suchfeld, Optionen, Doku-Link und die manuelle
        Karte sind im Modul vorhanden. Fehlerfall: der Explorer wurde nicht
        eingebaut oder ein Selektor ist falsch geschrieben.
        """
        text = SETUP_JS.read_text(encoding="utf-8") if SETUP_JS.is_file() else ""
        missing = [attr for attr in PROVIDER_CATALOG_ATTRS if attr not in text]
        self.assertEqual(
            [], missing, "Explorer-Selektoren fehlen: " + ", ".join(missing)
        )

    def test_explorer_texts_are_registered_and_used_via_tr(self):
        """Vorbedingung: die ``tr``/``bt``-Texte der Explorer-Funktion.

        Aktion: alle Quelltexte sammeln und in den vereinigten ``en``/``de``-
        Wörterbüchern nachschlagen, Platzhalter vergleichen. Erwartung: jeder
        neue Text ist in beiden Sprachen registriert und nicht leer.
        Fehlerfall: ein Explorer-Text fällt in einer Sprache auf den Rohschlüssel
        zurück oder verliert einen Platzhalter.
        """
        keys = _explorer_translation_keys()
        self.assertTrue(
            keys, "Der Explorer verwendet keine übersetzten Texte via tr()/bt()"
        )
        en, de = _translation_maps()
        missing, empty, mismatched = [], [], []
        for key in keys:
            for lang, mapping in (("en", en), ("de", de)):
                if key not in mapping:
                    missing.append("%s: %r" % (lang, key))
                elif not mapping[key].strip():
                    empty.append("%s: %r" % (lang, key))
            if (key in en and key in de
                    and _placeholders(en[key]) != _placeholders(de[key])):
                mismatched.append(
                    "%r: en=%r, de=%r"
                    % (key, _placeholders(en[key]), _placeholders(de[key]))
                )
        self.assertEqual(
            [], missing, "Explorer-Texte ohne Übersetzung:\n" + "\n".join(missing)
        )
        self.assertEqual(
            [], empty, "Leere Explorer-Texte:\n" + "\n".join(empty)
        )
        self.assertEqual(
            [], mismatched,
            "Unterschiedliche Platzhalter in Explorer-Texten:\n"
            + "\n".join(mismatched),
        )

    def test_opencode_zen_is_no_longer_hardcoded(self):
        """Vorbedingung: Frontend-Modul und Backend-Layer des OpenCode-Schritts.

        Aktion: beide Quellen nach dem veralteten Namen durchsuchen. Erwartung:
        „OpenCode Zen“ kommt in keiner der beiden Dateien mehr vor.
        Fehlerfall: eine hart codierte Namedefinition bleibt bestehen.
        """
        sources = [SETUP_JS, REPO / "src" / "vibe" / "vibe_setup_opencode.py"]
        offenders = [
            str(path.relative_to(REPO))
            for path in sources
            if path.is_file() and "OpenCode Zen" in path.read_text(encoding="utf-8")
        ]
        self.assertEqual(
            [], offenders,
            "Veralteter Anbietername «OpenCode Zen» gefunden in: "
            + ", ".join(offenders),
        )

    def test_opencode_go_is_a_catalog_name_not_a_translation(self):
        """Vorbedingung: eingebetteter Fallback-Katalog im Backend.

        Aktion: den Namen ``OpenCode Go`` im Backend suchen und prüfen, dass er
        nicht als Übersetzungsschlüssel im Frontend registriert ist. Erwartung:
        Katalognamen kommen aus dem Katalog und werden nie übersetzt.
        Fehlerfall: der Name fehlt im Fallback oder steht in der i18n-Tabelle.
        """
        backend = REPO / "src" / "vibe"
        sources = [
            path.read_text(encoding="utf-8")
            for path in sorted(backend.glob("*.py")) if path.is_file()
        ]
        self.assertTrue(
            any("OpenCode Go" in text for text in sources),
            "Der Fallback-Katalog nennt opencode-go nicht «OpenCode Go»",
        )
        en, de = _translation_maps()
        for lang, mapping in (("en", en), ("de", de)):
            self.assertNotIn(
                "OpenCode Go", mapping,
                "Ein Katalogname wurde als Übersetzungsschlüssel registriert ("
                + lang + ")",
            )


if __name__ == "__main__":
    unittest.main()
