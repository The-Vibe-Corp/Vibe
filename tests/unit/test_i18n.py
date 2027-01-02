"""Internationalisierung: Modul, Metadaten, Sprache in der UI-Konfiguration und globaler Sprachserver.

Aufruf: python3 -m unittest tests.unit.test_i18n -v
"""


# ===========================================================================
# Unit-Abnahme: i18n-Infrastruktur ohne Browser
# ===========================================================================

import http.client
import importlib.machinery
import importlib.util
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from tests.unit.fixture_support import cleanup_temporary

REPO = Path(__file__).resolve().parents[2]
SRC = REPO / "src"
PKG = SRC / "vibe"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))
I18N_JS = REPO / "bin" / "web" / "i18n.js"
INDEX_HTML = REPO / "bin" / "web" / "index.html"
NODE = shutil.which("node")

HARNESS = r"""
const fs = require('fs');
const os = require('os');
const path = require('path');
const {pathToFileURL} = require('url');
const sourcePath = process.argv[1];
const sourceDir = path.dirname(sourcePath);
const navSpec = JSON.parse(process.argv[2] || '{}');
const MODULES = [
  'i18n.js', 'i18n-core.js',
  'i18n-en-1.js', 'i18n-en-2.js', 'i18n-de-1.js', 'i18n-de-2.js'
];

function makeStorage(initial) {
  const map = new Map(Object.entries(initial || {}));
  return {
    get length() { return map.size; },
    key(i) {
      const keys = Array.from(map.keys());
      return i >= 0 && i < keys.length ? keys[i] : null;
    },
    getItem(k) { k = String(k); return map.has(k) ? map.get(k) : null; },
    setItem(k, v) { map.set(String(k), String(v)); },
    removeItem(k) { map.delete(String(k)); },
    clear() { map.clear(); },
    dump() { return Object.fromEntries(map); }
  };
}

class CustomEvent {
  constructor(type, options) {
    this.type = type;
    this.detail = options && options.detail;
  }
}
class Event {
  constructor(type, options) {
    this.type = type;
    this.detail = options && options.detail;
  }
}

function makeDocument() {
  const element = {
    lang: '',
    setAttribute(name, value) { this[name] = String(value); },
    getAttribute(name) { return name in this ? this[name] : null; }
  };
  const document = {
    documentElement: element,
    readyState: 'complete',
    cookie: '',
    addEventListener() {},
    removeEventListener() {},
    dispatchEvent() { return true; },
    querySelector() { return null; },
    querySelectorAll() { return []; },
    getElementById() { return null; },
    createElement() {
      return {style: {}, setAttribute() {}, appendChild() {},
              addEventListener() {}};
    },
    createTextNode() { return {}; },
    head: {appendChild() {}},
    body: {appendChild() {}}
  };
  return {document, element};
}

let bootCount = 0;
async function boot(storage) {
  const {document, element} = makeDocument();
  // Node caches ES modules by URL. A fresh temp directory per boot gives each
  // page load its own module graph while keeping the same dictionary files.
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'vibe-i18n-boot-'));
  for (const name of MODULES) {
    fs.copyFileSync(path.join(sourceDir, name), path.join(dir, name));
  }
  fs.writeFileSync(path.join(dir, 'package.json'), '{"type":"module"}');
  globalThis.document = document;
  globalThis.localStorage = storage;
  Object.defineProperty(globalThis, 'navigator', {
    value: navSpec, configurable: true
  });
  globalThis.CustomEvent = CustomEvent;
  globalThis.Event = Event;
  globalThis.window = globalThis;
  globalThis.self = globalThis;
  globalThis.dispatchEvent = function () { return true; };
  const url = pathToFileURL(path.join(dir, 'i18n.js')).href
    + '?boot=' + (++bootCount);
  await import(url);
  fs.rmSync(dir, {recursive: true, force: true});
  const api = globalThis.VIBE_I18N || globalThis.I18N || null;
  return {api, element};
}

(async () => {
  const out = {modulePresent: false};
  try {
    const storage = makeStorage();
    const first = await boot(storage);
    out.modulePresent = !!first.api;
    out.aliasPresent = !!(globalThis.I18N)
      || !!(globalThis.VIBE_I18N);
    if (first.api) {
      out.functions = ['available', 'current', 'set', 't']
        .filter(name => typeof first.api[name] === 'function');
      out.available = typeof first.api.available === 'function'
        ? first.api.available() : null;
      out.fresh = typeof first.api.current === 'function'
        ? first.api.current() : null;
      out.freshLang = first.element.lang;
      out.unknown = typeof first.api.t === 'function'
        ? first.api.t('ap21.unknown.key.4711') : null;
      out.interpolated = typeof first.api.t === 'function'
        ? first.api.t('ap21.test.{{name}}', {name: 'Vibe'}) : null;
      out.setError = null;
      try {
        first.api.set('de');
      } catch (error) {
        out.setError = String((error && error.message) || error);
      }
      out.afterDe = typeof first.api.current === 'function'
        ? first.api.current() : null;
      out.afterDeLang = first.element.lang;
      out.stored = storage.dump();

      const second = await boot(storage);
      out.persisted = second.api && typeof second.api.current === 'function'
        ? second.api.current() : null;
      try {
        second.api.set('en');
      } catch (error) {
        out.secondSetError = String((error && error.message) || error);
      }
      out.afterEn = second.api && typeof second.api.current === 'function'
        ? second.api.current() : null;
      out.afterEnLang = second.element.lang;
    }
  } catch (error) {
    out.error = String((error && error.stack) || error);
  }
  process.stdout.write(JSON.stringify(out));
})();
"""


@unittest.skipUnless(NODE, "node fehlt: i18n-Unitprüfung nicht ausführbar")
class I18nModuleTest(unittest.TestCase):
    """Reine i18n-Logik aus ``bin/web/i18n.js`` über eine Node-vm."""

    @classmethod
    def setUpClass(cls):
        result = subprocess.run(
            [NODE, "-e", HARNESS, str(I18N_JS),
             json.dumps({"language": "de-DE",
                         "languages": ["de-DE", "de", "en-US", "en"]})],
            capture_output=True, text=True, timeout=60)
        if result.returncode != 0:
            raise AssertionError(
                "Node-vm konnte i18n.js nicht laden (returncode "
                f"{result.returncode}):\n{result.stdout}\n{result.stderr}")
        try:
            cls.data = json.loads(result.stdout or "{}")
        except json.JSONDecodeError as error:
            raise AssertionError(
                "Die i18n-Probe lieferte kein JSON: "
                + repr(result.stdout) + " / " + str(error))

    def test_module_exists_and_exposes_public_api(self):
        """Fall 1: i18n.js stellt VIBE_I18N (Alias I18N) vollständig bereit."""
        self.assertTrue(
            I18N_JS.is_file(),
            "bin/web/i18n.js fehlt (die i18n-Infrastruktur ist nicht "
            "angelegt)")
        data = self.data
        self.assertNotIn("error", data,
                         "i18n.js warf beim Laden einen Fehler: "
                         + repr(data.get("error")))
        self.assertTrue(
            data.get("modulePresent"),
            "window.VIBE_I18N fehlt nach dem Laden von i18n.js: "
            + repr(data))
        self.assertTrue(
            data.get("aliasPresent"),
            "Der Alias I18N ist nicht global erreichbar: " + repr(data))
        self.assertEqual(
            {"available", "current", "set", "t"},
            set(data.get("functions") or []),
            "Die i18n-API ist unvollständig: "
            + repr(data.get("functions")))

    def test_index_html_loads_i18n_before_nova_core(self):
        """Fall 2: index.html lädt /static/i18n.js vor /static/nova-core.js."""
        self.assertTrue(
            INDEX_HTML.is_file(), "bin/web/index.html fehlt")
        html = INDEX_HTML.read_text(encoding="utf-8")
        i18n_pos = html.find('/static/i18n.js')
        app_pos = html.find('/static/nova-core.js')
        self.assertNotEqual(
            -1, i18n_pos,
            "index.html lädt /static/i18n.js nicht")
        self.assertNotEqual(
            -1, app_pos,
            "index.html lädt /static/nova-core.js nicht")
        self.assertLess(
            i18n_pos, app_pos,
            "index.html lädt i18n.js erst nach nova-core.js: "
            + repr(html[max(0, min(i18n_pos, app_pos) - 40):
                        max(i18n_pos, app_pos) + 40]))

    def test_available_languages_include_english_and_german(self):
        """Fall 3: available() enthält en und de, Englisch zuerst."""
        available = self.data.get("available")
        self.assertIsInstance(
            available, list,
            "available() liefert keine Liste: " + repr(available))
        self.assertTrue(
            {"en", "de"}.issubset(set(available)),
            "available() enthält nicht en und de: " + repr(available))
        self.assertEqual(
            "en", available[0] if available else None,
            "available() beginnt nicht mit Englisch: " + repr(available))

    def test_fresh_profile_uses_the_german_browser_locale(self):
        """Fall 4: Ohne gespeicherte Wahl bestimmt die Browser-Sprache.

        Der Browser meldet in der Probe ``de-DE``; die frische Oberfläche
        startet deshalb auf Deutsch (GH-459). Ohne unterstützte Locale bleibt
        Englisch der Standard (siehe ``I18nMetaPriorityTest``).
        """
        self.assertEqual(
            "de", self.data.get("fresh"),
            "current() ist bei frischem Profil mit Browser-Locale de-DE "
            "nicht 'de': " + repr(self.data.get("fresh")))
        self.assertEqual(
            "de", self.data.get("freshLang"),
            "<html lang> ist bei frischem Profil nicht 'de': "
            + repr(self.data.get("freshLang")))

    def test_set_updates_current_and_html_lang(self):
        """Fall 5: set('de')/set('en') stellen current() und lang sofort um."""
        self.assertIsNone(
            self.data.get("setError"),
            "set('de') warf einen Fehler: " + repr(self.data.get("setError")))
        self.assertEqual(
            "de", self.data.get("afterDe"),
            "set('de') stellt current() nicht um: " + repr(self.data))
        self.assertEqual(
            "de", self.data.get("afterDeLang"),
            "set('de') aktualisiert <html lang> nicht: " + repr(self.data))
        self.assertEqual(
            "en", self.data.get("afterEn"),
            "set('en') stellt current() nicht zurück: " + repr(self.data))
        self.assertEqual(
            "en", self.data.get("afterEnLang"),
            "set('en') aktualisiert <html lang> nicht: "
            + repr(self.data.get("afterEnLang")))

    def test_set_persists_choice_for_next_page_load(self):
        """Fall 6: Die Wahl steht in localStorage und überlebt den Neuaufbau."""
        stored = self.data.get("stored") or {}
        self.assertIn(
            "de", list(stored.values()),
            "set('de') speichert die Sprache nicht in localStorage: "
            + repr(stored))
        self.assertEqual(
            "de", self.data.get("persisted"),
            "Ein neuer Seitenaufbau liest die gespeicherte Sprache nicht: "
            + repr(self.data.get("persisted")))

    def test_unknown_key_returns_key(self):
        """Fall 7: t() liefert bei unbekanntem Key den Key selbst."""
        self.assertEqual(
            "ap21.unknown.key.4711", self.data.get("unknown"),
            "Ein unbekannter Key liefert nicht den Key selbst: "
            + repr(self.data.get("unknown")))

    def test_translation_interpolates_variables(self):
        """Fall 8: t(key, vars) ersetzt {{var}}."""
        value = self.data.get("interpolated")
        self.assertIsInstance(
            value, str,
            "t() mit Variablen liefert keinen String: " + repr(value))
        self.assertIn(
            "Vibe", value,
            "Die Interpolation setzt {{name}} nicht ein: " + repr(value))
        self.assertNotIn(
            "{{", value,
            "Die Interpolation lässt einen Platzhalter stehen: "
            + repr(value))


# ---------------------------------------------------------------------------
# AP21 v2: globale, serverseitig persistierte Sprache.
#
# Die Sprache ist keine Projekt- und keine reine Browser-Einstellung mehr:
# Sie liegt zentral in <state>/ui.json unter "language" (Standard "en",
# bei fehlender Wahl aus der Browser-Sprache verhandelt, GH-459).
# Der Server injiziert sie in <html lang> und <meta name="vibe-language">;
# i18n.js liest das Meta-Feld (vollstaendig validiert) vor localStorage und
# nutzt navigator.language/navigator.languages als Rueckfall vor "en".
# ---------------------------------------------------------------------------

META_HARNESS = r"""
const fs = require('fs');
const os = require('os');
const path = require('path');
const {pathToFileURL} = require('url');
const sourcePath = process.argv[1];
const sourceDir = path.dirname(sourcePath);
const metaContent = process.argv[2];           // '' = kein Meta-Feld
let initial = {};
try { initial = JSON.parse(process.argv[3] || '{}'); } catch (e) { initial = {}; }
const navSpec = JSON.parse(process.argv[4] || '{}');
const MODULES = [
  'i18n.js', 'i18n-core.js',
  'i18n-en-1.js', 'i18n-en-2.js', 'i18n-de-1.js', 'i18n-de-2.js'
];

const map = new Map(Object.entries(initial));
const storage = {
  getItem(k) { return map.has(String(k)) ? map.get(String(k)) : null; },
  setItem(k, v) { map.set(String(k), String(v)); },
  removeItem(k) { map.delete(String(k)); },
  clear() { map.clear(); },
  dump() { return Object.fromEntries(map); }
};
const meta = metaContent === '' ? null :
  {getAttribute(n) { return n === 'content' ? metaContent : null; }, content: metaContent};
const element = {
  lang: '',
  setAttribute(name, value) { this[name] = String(value); },
  getAttribute(name) { return name in this ? this[name] : null; }
};
const document = {
  documentElement: element,
  readyState: 'complete',
  cookie: '',
  addEventListener() {}, removeEventListener() {}, dispatchEvent() { return true; },
  querySelector(sel) { return sel.indexOf('vibe-language') !== -1 ? meta : null; },
  querySelectorAll() { return []; },
  getElementById() { return null; },
  createElement() { return {style: {}, setAttribute() {}, appendChild() {}, addEventListener() {}}; },
  createTextNode() { return {}; },
  head: {appendChild() {}}, body: {appendChild() {}}
};
class CustomEvent { constructor(type, options) { this.type = type; this.detail = options && options.detail; } }
class Event { constructor(type, options) { this.type = type; this.detail = options && options.detail; } }

(async () => {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'vibe-i18n-meta-'));
  for (const name of MODULES) {
    fs.copyFileSync(path.join(sourceDir, name), path.join(dir, name));
  }
  fs.writeFileSync(path.join(dir, 'package.json'), '{"type":"module"}');
  globalThis.document = document;
  globalThis.localStorage = storage;
  Object.defineProperty(globalThis, 'navigator', {
    value: navSpec, configurable: true
  });
  globalThis.CustomEvent = CustomEvent;
  globalThis.Event = Event;
  globalThis.window = globalThis;
  globalThis.self = globalThis;
  globalThis.dispatchEvent = function () { return true; };
  await import(pathToFileURL(path.join(dir, 'i18n.js')).href);
  fs.rmSync(dir, {recursive: true, force: true});
  const api = globalThis.VIBE_I18N || globalThis.I18N || null;
  process.stdout.write(JSON.stringify({
    current: api && typeof api.current === 'function' ? api.current() : null,
    lang: element.lang,
    available: api && typeof api.available === 'function' ? api.available() : null,
    stored: storage.dump()
  }));
})();
"""


@unittest.skipUnless(NODE, "node fehlt: Meta-Vorrang-Pruefung nicht ausfuehrbar")
class I18nMetaPriorityTest(unittest.TestCase):
    """i18n.js: Meta 'vibe-language' > localStorage > Browser-Sprache > 'en'."""

    @classmethod
    def setUpClass(cls):
        result = subprocess.run(
            [NODE, "-e", META_HARNESS, str(I18N_JS),
             "de", json.dumps({"vibe_i18n_lang": "en"}),
             json.dumps({"language": "en-US", "languages": ["en-US"]})],
            capture_output=True, text=True, timeout=60)
        if result.returncode != 0:
            raise AssertionError("Node-vm (Meta) fehlgeschlagen: "
                                 + result.stdout + result.stderr)
        cls.de_meta = json.loads(result.stdout)

    def probe(self, meta, storage, nav=None):
        result = subprocess.run(
            [NODE, "-e", META_HARNESS, str(I18N_JS), meta,
             json.dumps(storage), json.dumps(nav or {})],
            capture_output=True, text=True, timeout=60)
        self.assertEqual(0, result.returncode,
                         "Node-vm fehlgeschlagen: " + result.stdout + result.stderr)
        return json.loads(result.stdout)

    def test_meta_language_wins_over_localstorage(self):
        """Gueltiges Meta 'de' schlaegt abweichenden localStorage-Wert."""
        self.assertEqual("de", self.de_meta.get("current"))
        self.assertEqual("de", self.de_meta.get("lang"))

    def test_meta_language_en_overrides_localstorage_de(self):
        data = self.probe("en", {"vibe_i18n_lang": "de"})
        self.assertEqual("en", data.get("current"))
        self.assertEqual("en", data.get("lang"))

    def test_invalid_meta_is_ignored_and_localstorage_used(self):
        """Ungueltiges Meta ('fr') faellt auf den gueltigen localStorage-Wert."""
        data = self.probe("fr", {"vibe_i18n_lang": "de"})
        self.assertEqual("de", data.get("current"))

    def test_invalid_meta_and_invalid_storage_default_to_english(self):
        data = self.probe("fr", {"vibe_i18n_lang": "xx"})
        self.assertEqual("en", data.get("current"))

    def test_no_meta_uses_localstorage(self):
        data = self.probe("", {"vibe_i18n_lang": "de"})
        self.assertEqual("de", data.get("current"))

    def test_no_meta_no_storage_defaults_to_english(self):
        """Ohne Meta, Speicher und Browser-Sprache ist 'en' der Standard."""
        data = self.probe("", {})
        self.assertEqual("en", data.get("current"))
        self.assertEqual("en", data.get("lang"))

    def test_no_meta_no_storage_uses_german_browser_locale(self):
        """Eine frische deutschsprachige Browser-Locale startet Deutsch."""
        data = self.probe(
            "", {},
            {"language": "de-DE", "languages": ["de-DE", "de", "en-US"]})
        self.assertEqual("de", data.get("current"))
        self.assertEqual("de", data.get("lang"))

    def test_no_meta_no_storage_uses_english_browser_locale(self):
        """Eine englischsprachige Browser-Locale bleibt bei Englisch."""
        data = self.probe(
            "", {},
            {"language": "en-US", "languages": ["en-US", "en", "de-DE"]})
        self.assertEqual("en", data.get("current"))
        self.assertEqual("en", data.get("lang"))

    def test_unsupported_or_missing_browser_locale_defaults_to_english(self):
        """Nicht unterstützte oder fehlende Browser-Locale fällt auf 'en'."""
        for nav in (
            {"language": "fr-FR", "languages": ["fr-FR", "fr"]},
            {"language": "es-ES", "languages": ["es-ES"]},
            {"language": "", "languages": []},
            {},
        ):
            with self.subTest(nav=nav):
                data = self.probe("", {}, nav)
                self.assertEqual("en", data.get("current"))
                self.assertEqual("en", data.get("lang"))

    def test_browser_region_variants_map_to_supported_language(self):
        """``de-*`` wird Deutsch, ``en-*`` Englisch."""
        for language, expected in (
            ("de-AT", "de"), ("de-CH", "de"),
            ("en-GB", "en"), ("en-AU", "en"),
        ):
            with self.subTest(language=language):
                data = self.probe(
                    "", {}, {"language": language, "languages": [language]})
                self.assertEqual(expected, data.get("current"))

    def test_navigator_languages_offer_a_supported_fallback(self):
        """``navigator.languages`` wird genutzt, wenn die erste Sprache fehlt."""
        cases = (
            ({"language": "fr-FR", "languages": ["fr-FR", "de-AT", "en-US"]},
             "de"),
            ({"languages": ["fr-FR", "en-GB"]}, "en"),
            ({"language": "fr-FR", "languages": ["fr-FR", "es-ES"]}, "en"),
        )
        for nav, expected in cases:
            with self.subTest(nav=nav):
                data = self.probe("", {}, nav)
                self.assertEqual(expected, data.get("current"))

    def test_meta_and_saved_choice_win_over_browser_locale(self):
        """Explizites Meta und gespeicherte Wahl schlagen die Browser-Locale."""
        cases = (
            ("en", {}, {"language": "de-DE"}, "en"),
            ("de", {}, {"language": "en-US"}, "de"),
            ("", {"vibe_i18n_lang": "de"}, {"language": "en-US"}, "de"),
            ("", {"vibe_i18n_lang": "en"}, {"language": "de-DE"}, "en"),
            ("fr", {"vibe_i18n_lang": "de"}, {"language": "en-US"}, "de"),
        )
        for meta, storage, nav, expected in cases:
            with self.subTest(meta=meta, storage=storage, nav=nav):
                data = self.probe(meta, storage, nav)
                self.assertEqual(expected, data.get("current"))
                self.assertEqual(expected, data.get("lang"))

    def test_invalid_meta_and_storage_fall_back_to_the_browser_locale(self):
        """Ungültiges Meta und ungültiger Speicher fallen auf den Browser zurück."""
        data = self.probe(
            "fr", {"vibe_i18n_lang": "xx"},
            {"language": "de-DE", "languages": ["de-DE"]})
        self.assertEqual("de", data.get("current"))
        self.assertEqual("de", data.get("lang"))


def _load_ui_config():
    """Laedt src/vibe/vibe_ui_config.py direkt."""
    path = PKG / "vibe_ui_config.py"
    loader = importlib.machinery.SourceFileLoader("vibe_ui_config_ap21", str(path))
    spec = importlib.util.spec_from_loader(loader.name, loader)
    module = importlib.util.module_from_spec(spec)
    sys.modules[loader.name] = module
    loader.exec_module(module)
    return module


class UiConfigLanguageTest(unittest.TestCase):
    """vibe_ui_config: LANGUAGES, DEFAULT_LANGUAGE, validate_language, validate."""

    @classmethod
    def setUpClass(cls):
        cls.cfg = _load_ui_config()

    def test_language_constants(self):
        self.assertEqual(("en", "de"), tuple(self.cfg.LANGUAGES))
        self.assertEqual("en", self.cfg.DEFAULT_LANGUAGE)
        self.assertIn(self.cfg.DEFAULT_LANGUAGE, self.cfg.LANGUAGES)

    def test_validate_language_accepts_supported_codes(self):
        self.assertEqual("en", self.cfg.validate_language("en"))
        self.assertEqual("de", self.cfg.validate_language("de"))

    def test_validate_language_rejects_everything_else(self):
        for value in ("fr", "", None, 42, ["de"], "EN", "de "):
            with self.subTest(value=value):
                with self.assertRaises(self.cfg.ConfigError):
                    self.cfg.validate_language(value)

    def test_validate_keeps_language_and_other_known_fields(self):
        cleaned = self.cfg.validate({"language": "de", "ui_port": 8080})
        self.assertEqual("de", cleaned["language"])
        self.assertEqual(8080, cleaned["ui_port"])

    def test_validate_strips_unknown_and_defaults_language_absent(self):
        cleaned = self.cfg.validate({"unknown": "x"})
        self.assertEqual({}, cleaned)
        self.assertNotIn("language", cleaned)

    def test_validate_rejects_invalid_language(self):
        with self.assertRaises(self.cfg.ConfigError):
            self.cfg.validate({"language": "fr"})


def _free_port():
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


class GlobalLanguageServerTest(unittest.TestCase):
    """Echter Dashboard-Prozess: GET/POST /api/language und HTML-Injektion."""

    @classmethod
    def setUpClass(cls):
        cls.cfg = _load_ui_config()
        cls.tmp = tempfile.TemporaryDirectory()
        cls.root = Path(cls.tmp.name)
        cls.state = cls.root / "_state"
        cls.state.mkdir()
        cls.logs = cls.root / "_logs"
        cls.logs.mkdir()
        cls.home = cls.root / "home"
        (cls.home / ".config" / "opencode" / "agents").mkdir(parents=True)
        cls.other_project = cls.root / "other"
        cls.other_project.mkdir()
        (cls.other_project / "FEEDBACK.md").write_text("# FEEDBACK\nunveraendert\n",
                                                       encoding="utf-8")
        cls.port = _free_port()
        env = os.environ.copy()
        for key in list(env):
            if key.startswith("VIBE") or key.startswith("SANDBOX") or key in (
                    "HOME", "XDG_CONFIG_HOME", "PYTHONDONTWRITEBYTECODE", "TMUX",
                    "TMUX_PANE"):
                env.pop(key, None)
        env.update({
            "VIBE": str(cls.root), "VIBE_NO_CONTAINER": "1",
            "VIBE_UI_PORT": str(cls.port), "VIBE_OPENCODE_PORT": str(_free_port()),
            "VIBE_STATE": str(cls.state), "VIBE_INSTALL": str(cls.root),
            "VIBE_RUNTIME": str(cls.logs),
            "VIBE_AGENTS_DIR": str(cls.home / ".config" / "opencode" / "agents"),
            "VIBE_CONFIG_FILE": str(cls.home / ".config" / "vibe" / "config.json"),
            "HOME": str(cls.home), "PYTHONDONTWRITEBYTECODE": "1",
        })
        cls.log_path = cls.root / "server.log"
        cls.log_file = open(cls.log_path, "w", encoding="utf-8")
        cls.proc = subprocess.Popen(
            [sys.executable, str(REPO / "bin" / "vibe-web.py")], env=env,
            stdout=cls.log_file, stderr=subprocess.STDOUT, text=True)
        token_file = cls.logs / "web.token"
        deadline = time.time() + 30
        while time.time() < deadline:
            if cls.proc.poll() is not None:
                raise AssertionError("vibe-web vorzeitig beendet: "
                                     + cls.log_path.read_text(encoding="utf-8",
                                                              errors="replace"))
            if token_file.exists():
                try:
                    with socket.create_connection(("127.0.0.1", cls.port), timeout=0.5):
                        break
                except OSError:
                    pass
            time.sleep(0.05)
        else:
            raise AssertionError("vibe-web nicht erreichbar")
        cls.token = token_file.read_text(encoding="utf-8").strip()

    @classmethod
    def tearDownClass(cls):
        if cls.proc.poll() is None:
            cls.proc.terminate()
            try:
                cls.proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                cls.proc.kill()
                cls.proc.wait()
        cls.log_file.close()
        cleanup_temporary(cls.tmp)

    def setUp(self):
        # Jeder Test beginnt mit dem englischen Standard (Datei + In-Memory).
        status, body, _ = self.request("POST", "/api/language",
                                       {"language": "en"}, self.token)
        assert status == 200, body

    def request(self, method, path, body=None, token=None):
        if body is not None and not isinstance(body, (bytes, bytearray)):
            body = json.dumps(body, ensure_ascii=False).encode("utf-8")
        headers = {"Host": f"127.0.0.1:{self.port}"}
        if token is not None:
            headers["X-Token"] = token
        if body is not None:
            headers["Content-Type"] = "application/json"
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        try:
            conn.request(method, path, body=body, headers=headers)
            resp = conn.getresponse()
            return resp.status, resp.read().decode("utf-8", "replace"), dict(resp.getheaders())
        finally:
            conn.close()

    def ui_json(self):
        path = self.state / "ui.json"
        return json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}

    def test_get_language_payload(self):
        status, body, _ = self.request("GET", "/api/language", token=self.token)
        self.assertEqual(200, status)
        data = json.loads(body)
        self.assertEqual({"ok": True, "language": "en",
                          "languages": ["en", "de"], "default": "en"}, data)

    def test_get_language_requires_auth(self):
        status, body, _ = self.request("GET", "/api/language")
        self.assertEqual(403, status)
        self.assertEqual("unauthorized", json.loads(body)["error"]["code"])

    def test_get_language_reflects_saved_value(self):
        self.request("POST", "/api/language", {"language": "de"}, self.token)
        status, body, _ = self.request("GET", "/api/language", token=self.token)
        self.assertEqual("de", json.loads(body)["language"])

    def test_post_language_ok_persists_and_preserves_other_fields(self):
        # Ein weiteres, bekanntes ui.json-Feld setzen und danach sprachwechseln.
        status, _, _ = self.request("POST", "/api/security",
                                    {"action": "save", "allowlist": ["127.0.0.1"]},
                                    self.token)
        self.assertEqual(200, status)
        status, body, _ = self.request("POST", "/api/language",
                                       {"language": "de"}, self.token)
        self.assertEqual(200, status)
        self.assertEqual({"ok": True, "language": "de",
                          "message": "Sprache gespeichert"}, json.loads(body))
        data = self.ui_json()
        self.assertEqual("de", data["language"])
        self.assertEqual(["127.0.0.1"], data["allowlist"])
        # Andere Projekte sind nicht betroffen.
        self.assertEqual("# FEEDBACK\nunveraendert\n",
                         (self.other_project / "FEEDBACK.md").read_text(encoding="utf-8"))

    def test_post_language_invalid_returns_400_without_change(self):
        before = (self.state / "ui.json").read_bytes()
        for bad in ({"language": "fr"}, {}, {"language": None}, {"language": 7}):
            with self.subTest(bad=bad):
                status, body, _ = self.request("POST", "/api/language", bad, self.token)
                self.assertEqual(400, status)
                self.assertEqual("invalid_language", json.loads(body)["error"]["code"])
                self.assertEqual(before, (self.state / "ui.json").read_bytes())

    def test_post_language_requires_auth(self):
        status, body, _ = self.request("POST", "/api/language", {"language": "de"})
        self.assertEqual(403, status)
        self.assertEqual("unauthorized", json.loads(body)["error"]["code"])

    def test_page_injects_default_language(self):
        status, html, _ = self.request("GET", "/")
        self.assertEqual(200, status)
        # AP22: die neue Shell trägt zusätzlich Theme/Animations-Attribute am
        # <html>-Element; die Sprachplatzhalter bleiben unverändert wirksam.
        self.assertIn('<html lang="en" data-theme="light" data-animations="on">', html)
        self.assertIn('<meta name="vibe-language" content="en">', html)

    def test_page_injects_saved_language(self):
        self.request("POST", "/api/language", {"language": "de"}, self.token)
        status, html, _ = self.request("GET", "/")
        self.assertEqual(200, status)
        self.assertIn('<html lang="de" data-theme="light" data-animations="on">', html)
        self.assertIn('<meta name="vibe-language" content="de">', html)

    def test_ui_json_roundtrip_language_survives_save(self):
        target = self.cfg.save(str(self.state), {**self.ui_json(), "language": "de"})
        self.assertEqual("de", self.cfg.load(str(self.state))["language"])
        self.assertEqual(str(self.state / "ui.json"), target)
        # Ungueltig wird abgelehnt und laesst die Datei unveraendert.
        with self.assertRaises(self.cfg.ConfigError):
            self.cfg.save(str(self.state), {**self.ui_json(), "language": "xx"})
        self.assertEqual("de", self.cfg.load(str(self.state))["language"])


class FreshLanguageNegotiationTest(unittest.TestCase):
    """Fresh state: Accept-Language sets the effective initial language.

    Each case starts its own dashboard process over an empty state directory
    so a negotiated or persisted language cannot leak between cases. A saved
    ``ui.json`` language must still win over every Accept-Language header.
    """

    def setUp(self):
        self._servers = []
        self.addCleanup(self._stop_servers)

    def _stop_servers(self):
        for proc, log_file, tmp in self._servers:
            if proc.poll() is None:
                proc.terminate()
                try:
                    proc.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait()
            log_file.close()
            cleanup_temporary(tmp)
        self._servers = []

    def _start_server(self, ui_data=None):
        tmp = tempfile.TemporaryDirectory()
        root = Path(tmp.name)
        state = root / "_state"
        state.mkdir()
        logs = root / "_logs"
        logs.mkdir()
        home = root / "home"
        (home / ".config" / "opencode" / "agents").mkdir(parents=True)
        if ui_data is not None:
            (state / "ui.json").write_text(
                json.dumps(ui_data, ensure_ascii=False), encoding="utf-8")
        port = _free_port()
        env = os.environ.copy()
        for key in list(env):
            if key.startswith("VIBE") or key.startswith("SANDBOX") or key in (
                    "HOME", "XDG_CONFIG_HOME", "PYTHONDONTWRITEBYTECODE",
                    "TMUX", "TMUX_PANE"):
                env.pop(key, None)
        env.update({
            "VIBE": str(root), "VIBE_NO_CONTAINER": "1",
            "VIBE_UI_PORT": str(port), "VIBE_OPENCODE_PORT": str(_free_port()),
            "VIBE_STATE": str(state), "VIBE_INSTALL": str(root),
            "VIBE_RUNTIME": str(logs),
            "VIBE_AGENTS_DIR": str(home / ".config" / "opencode" / "agents"),
            "VIBE_CONFIG_FILE": str(home / ".config" / "vibe" / "config.json"),
            "HOME": str(home), "PYTHONDONTWRITEBYTECODE": "1",
        })
        log_file = open(root / "server.log", "w", encoding="utf-8")
        proc = subprocess.Popen(
            [sys.executable, str(REPO / "bin" / "vibe-web.py")], env=env,
            stdout=log_file, stderr=subprocess.STDOUT, text=True)
        self._servers.append((proc, log_file, tmp))
        token_file = logs / "web.token"
        deadline = time.time() + 30
        while time.time() < deadline:
            if proc.poll() is not None:
                log_file.flush()
                raise AssertionError(
                    "vibe-web vorzeitig beendet: "
                    + (root / "server.log").read_text(
                        encoding="utf-8", errors="replace"))
            if token_file.exists():
                try:
                    with socket.create_connection(("127.0.0.1", port), timeout=0.5):
                        break
                except OSError:
                    pass
            time.sleep(0.05)
        else:
            raise AssertionError("vibe-web nicht erreichbar")
        token = token_file.read_text(encoding="utf-8").strip()
        return {"port": port, "token": token, "state": state, "root": root}

    def _request(self, server, method, path, body=None, token=None,
                 headers=None):
        extra = dict(headers or {})
        extra.setdefault("Host", "127.0.0.1:%d" % server["port"])
        if token is not None:
            extra["X-Token"] = token
        payload = None
        if body is not None:
            payload = json.dumps(body, ensure_ascii=False).encode("utf-8")
            extra["Content-Type"] = "application/json"
        conn = http.client.HTTPConnection(
            "127.0.0.1", server["port"], timeout=10)
        try:
            conn.request(method, path, body=payload, headers=extra)
            response = conn.getresponse()
            return (response.status,
                    response.read().decode("utf-8", "replace"),
                    dict(response.getheaders()))
        finally:
            conn.close()

    def _session_message(self, server, expected_language):
        status, body, _ = self._request(
            server, "POST", "/api/sessions",
            {"action": "diagnostic-language-probe"}, token=server["token"])
        self.assertEqual(200, status, body)
        message = json.loads(body)["message"]
        if expected_language == "de":
            self.assertIn("Unbekannte Aktion", message)
        else:
            self.assertIn("Unknown action", message)
        return message

    def _assert_effective_language(self, server, expected, source):
        status, body, _ = self._request(
            server, "GET", "/api/language", token=server["token"])
        self.assertEqual(200, status, body)
        self.assertEqual(
            expected, json.loads(body)["language"],
            "%s: /api/language does not agree with the negotiated UI "
            "language" % source)
        self._session_message(server, expected)

    def test_accept_language_selects_the_initial_ui_language(self):
        """Page HTML/meta and API agree for fresh state per Accept-Language.

        ``de-DE``/``de`` select German; ``en-US``/``en`` and unsupported or
        missing headers use English. The detected language becomes the
        effective initial setting (API and backend diagnostics agree).
        """
        cases = (
            ("de-DE,de;q=0.9,en;q=0.8", "de"),
            ("de", "de"),
            ("en-US,en;q=0.9,de;q=0.8", "en"),
            ("fr-FR,fr;q=0.9", "en"),
            (None, "en"),
        )
        for accept, expected in cases:
            with self.subTest(accept=accept, expected=expected):
                server = self._start_server()
                headers = {}
                if accept is not None:
                    headers["Accept-Language"] = accept
                status, html, _ = self._request(
                    server, "GET", "/", headers=headers)
                self.assertEqual(200, status, html)
                self.assertIn('<html lang="%s"' % expected, html)
                self.assertIn(
                    '<meta name="vibe-language" content="%s">' % expected,
                    html)
                self._assert_effective_language(
                    server, expected, "page with Accept-Language %r" % accept)

    def test_api_language_negotiates_accept_language_for_fresh_state(self):
        """An API-first client also receives the negotiated initial language."""
        for accept, expected in (
            ("de-DE,de;q=0.9", "de"),
            ("fr-FR,fr;q=0.9", "en"),
        ):
            with self.subTest(accept=accept, expected=expected):
                server = self._start_server()
                status, body, _ = self._request(
                    server, "GET", "/api/language", token=server["token"],
                    headers={"Accept-Language": accept})
                self.assertEqual(200, status, body)
                self.assertEqual(expected, json.loads(body)["language"])
                self._assert_effective_language(
                    server, expected, "API with Accept-Language %r" % accept)

    def test_stored_language_wins_over_accept_language(self):
        """A saved ui.json language beats conflicting browser headers."""
        cases = (
            ({"language": "en"}, "de-DE,de;q=0.9", "en"),
            ({"language": "de"}, "en-US,en;q=0.9", "de"),
        )
        for stored, accept, expected in cases:
            with self.subTest(stored=stored, accept=accept):
                server = self._start_server(stored)
                status, html, _ = self._request(
                    server, "GET", "/",
                    headers={"Accept-Language": accept})
                self.assertEqual(200, status, html)
                self.assertIn('<html lang="%s"' % expected, html)
                self.assertIn(
                    '<meta name="vibe-language" content="%s">' % expected,
                    html)
                self._assert_effective_language(
                    server, expected, "stored language %s" % stored)

    def test_origin_guard_error_follows_ui_language(self):
        """Origin-guard rejections render without foreign-language fragments."""
        from tests.unit.test_ui_language_consistency import _bt, foreign_hits
        messages = {}
        for lang in ("en", "de"):
            server = self._start_server({"language": lang})
            per_case = {}
            requests = (
                ("foreign_origin", {"Origin": "http://evil.example"}),
                ("cross_site", {"Sec-Fetch-Site": "cross-site"}),
            )
            for name, headers in requests:
                status, body, _ = self._request(
                    server, "POST", "/api/pause",
                    {"name": "proj", "action": "on"},
                    token=server["token"], headers=headers)
                self.assertEqual(403, status, body)
                data = json.loads(body)
                self.assertEqual(
                    "forbidden_origin", data["error"]["code"], data)
                per_case[name + ".error"] = data["error"]["message"]
                per_case[name + ".message"] = data["message"]
            messages[lang] = per_case
        for name in ("foreign_origin", "cross_site"):
            for field in ("error", "message"):
                key = name + "." + field
                for lang in ("en", "de"):
                    raw = messages[lang][key]
                    rendered = (
                        raw if messages["en"][key] != messages["de"][key]
                        else _bt(lang, raw))
                    with self.subTest(
                            case=key, lang=lang, text=rendered):
                        self.assertTrue(rendered.strip())
                        self.assertEqual(
                            [], foreign_hits(lang, rendered),
                            "origin guard error renders foreign text in %s: %r"
                            % (lang, rendered))
                        if lang == "en":
                            for fragment in (
                                    "Anfrage", "fremden", "gehört", "Instanz"):
                                self.assertNotIn(
                                    fragment.lower(), rendered.lower(),
                                    "origin guard error leaks %r in English: %r"
                                    % (fragment, rendered))


if __name__ == "__main__":
    unittest.main()
