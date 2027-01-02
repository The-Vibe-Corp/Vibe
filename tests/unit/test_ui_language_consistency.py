"""UI language consistency (GH-376): no foreign-language text in ``en``/``de``.

The existing i18n suites prove dictionary parity for literal ``tr()`` keys
(``test_i18n_coverage``), the setup extend block (``test_setup_i18n``) and the
error-help table (``test_error_i18n``). They do not prove what a user
actually reads for surfaces whose text comes from the Python backend, from
dynamic/concatenated frontend keys, or from fields rendered without
``tr()``/``bt()``. This module closes that gap at unit level (no browser):

* Setup: the ``cryptography`` systemcheck hint (rendered via ``bt()``) and
  the setup step messages/hints of the systemcheck, security and workspace
  probes (rendered via the frontend code tables or ``bt()`` fallback).
* Preflight: option lists and question bodies of the assist and barrier
  questions, including the findings embedded in the body.
* Toasts: ``Antwort gespeichert: ...``, sandbox on/off/tools messages, the
  ``verify_not_configured`` run error and the verify-background message --
  all rendered through ``bt()`` in the frontend.
* Chat answers: the question-answer message of ``_post_questions``
  without an explicit ``lang`` follows the configured UI language (or
  ``DEFAULT_LANGUAGE`` when none is configured), an explicit ``lang``
  still wins, and ``chatAnswerQuestion`` sends ``lang`` with its POST.
* Sandbox: the project-settings description (a concatenated ``tr()`` key)
  and the ``Sandbox-Status: ...`` line.
* Project guide: step titles (both frontends, incl. the ``(optional)``
  suffix) and the rendered question/help texts.
* Default language: without a configured UI language (no ``language``
  argument, missing/empty ``ui.json``) the backend findings and question
  texts follow ``vibe_ui_config.DEFAULT_LANGUAGE`` (``en``) -- the same
  default the dashboard shows -- and a defective ``ui.json`` falls back
  to that default while unexpected loading errors propagate.
* Runner headings: the heading ``preflight_with_assist`` hands to the
  packages CLI via ``--assist-reason`` (start preflight and the
  integration/final-check heading) follows the UI language.
* Runner barrier: the repair-limit question body built from the real
  runner-supplied ``--reason`` (package-test and completion-gate findings)
  through the packages ``barrier`` CLI follows the UI language.
* Backend toasts (GH-412): the session-limit messages of ``_sessions_set``
  and the team / ticket-team success messages of the web handlers follow
  the configured UI language in the backend text itself (not only through
  ``bt()`` fragment substitutions); pure CLI output (the missing-vibe-agent
  ``SystemExit`` text) stays German.
* Persisted notifications (GH-412): a toast that is stored as a bell entry
  in one UI language renders in the other language after a language switch
  (the verify-scripts save toast), instead of keeping the rendered text of
  the creating session.
* Output view (GH-412): the continue button's ``title`` and hint are marked
  for ``retranslateDOM`` so a live language switch retranslates them.
* Diagnostics, git status and origin guard (GH-459): doctor rows/hints
  (including the opencode diagnostics), the
  missing-opencode model listing error, the git ``(noch kein Commit)``
  status shown in the project card, and the origin-guard error surface
  render without German fragments in English mode (backend-localized or via
  the frontend ``bt()`` source-key dictionary).
* Project guide headings (GH-459): the generated SPEC.md headings and
  boilerplate follow the active UI language; legacy English headings stay
  readable and fillable (covered in ``test_project_guide``).

For every surface both languages are collected and the *rendered* text is
checked with a small foreign-language detector (German/English marker
words and German umlauts). Rendering follows the production path:

1. If a backend entry point accepts a ``language``/``lang`` argument, it is
   called per language. The global UI language is also offered through the
   established channels (``ui.json`` in the state directory,
   ``VIBE_UI_LANGUAGE``/``VIBE_LANGUAGE`` environment, ``vibe_web.UI_DATA``
   for web handlers, ``vibe_paths.current().state``), so a backend that
   reads the configured UI language is exercised as configured.
2. Otherwise the German backend source string is resolved through the
   frontend the way the rendering site does it: ``bt()`` (exact English
   dictionary lookup, then the ``NEWS_PHRASES`` substitutions from
   ``nova-core-base.js``) for toast/backend messages, ``tr()`` (dictionary
   lookup with English fallback) for frontend-owned keys, or verbatim for
   fields the frontend renders raw. A field that is still rendered raw is
   only accepted when the backend already returned language-specific text;
   that is detected by comparing the ``en`` and ``de`` backend results and
   is asserted explicitly.

Known exceptions (documented allowlist): role and product names that are
spelled the same in both languages (Coder, Reviewer, Tester, Vibe agent),
technical identifiers and file names (``VERIFY_PACKAGE``, ``SANDBOX=off``,
``.vibe/project.env``, ``cryptography``, ``bubblewrap``) and words that are
identical in both languages (Sandbox, Agent, Status, optional, Guide,
Team). The guide's generated SPEC.md headings follow the active UI
language since GH-459 (covered by ``test_project_guide``); the rendered step
*titles* remain in scope here as well.

Call: python3 -m unittest tests.unit.test_ui_language_consistency -v
"""

import contextlib
import importlib
import inspect
import io
import json
import os
import re
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest import mock

REPO = Path(__file__).resolve().parents[2]
SRC = REPO / "src"
WEB = REPO / "bin" / "web"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import runner_support as support  # noqa: E402

from tests.unit.fixture_support import cleanup_temporary  # noqa: E402
from tests.unit.test_i18n_coverage import _call_arguments, _object_after  # noqa: E402
from tests.unit.test_setup_i18n import _bare_pairs, _translation_maps  # noqa: E402

from vibe import (  # noqa: E402
    vibe_agents,
    vibe_cli,
    vibe_git,
    vibe_guide,
    vibe_harness,
    vibe_opencode,
    vibe_packages,
    vibe_paths,
    vibe_permissions,
    vibe_projects,
    vibe_runner,
    vibe_sandbox,
    vibe_services,
    vibe_setup,
    vibe_setup_opencode,
    vibe_ui_config,
    vibe_web,
)

WIDGETS_JS = WEB / "nova-widgets.js"
CHAT_JS = WEB / "nova-chat.js"
CORE_BASE_JS = REPO / "bin" / "web" / "nova-core-base.js"
SETUP_JS = WEB / "nova-setup.js"
PROJECT_STATUS_JS = WEB / "nova-project-status.js"
PROJECT_DETAIL_JS = WEB / "nova-project-detail.js"

LANGS = ("en", "de")

# ---------------------------------------------------------------------------
# Foreign-language detector
#
# Marker words are deliberately unambiguous: homographs that are legitimate
# in the other language (``was``, ``will``, ``Problem``, ``in``, ``am``,
# ``project``) are not listed. A single strong marker or an umlaut flags a
# string; weak markers need at least two hits.
# ---------------------------------------------------------------------------

# Documented exceptions: identical spelling in both languages, role and
# product names, and technical identifiers. Detector tokens in this set are
# ignored; all-caps tokens (``VERIFY_PACKAGE``, ``SANDBOX``, ``TODO``) are
# ignored as identifiers as well.
ALLOWLIST_WORDS = frozenset({
    # Role and product names (may appear in either language unchanged).
    "coder", "reviewer", "tester", "vibe-agent", "vibe",
    # Words spelled the same in English and German UI text.
    "sandbox", "agent", "agents", "status", "optional", "guide",
    "team", "preflight", "token", "tokens", "terminal",
    # Technical identifiers, file names and tool names.
    "opencode", "cryptography", "bubblewrap", "git", "tmux", "curl",
    "flock", "python", "pip", "docker", "podman", "wsl", "linux",
    "windows", "macos", "java", "spec", "md", "env", "api",
})

GERMAN_STRONG = frozenset({
    "der", "die", "das", "und", "nicht", "ist", "sind", "ein", "eine",
    "einen", "einem", "eines", "für", "ohne", "wird", "werden", "können",
    "kann", "muss", "müssen", "bitte", "erneut", "prüfen", "prüfung",
    "prüfbefehle", "prüfbefehl", "lauf", "abbrechen", "behebt", "beheben",
    "befunde", "befund", "paket", "überspringen", "fortsetzen", "antwort",
    "gespeichert", "ausgeschaltet", "eingeschaltet", "werkzeuge",
    "werkzeug", "keine", "kein", "keinen", "ersetzen", "verschlüsselt",
    "produktziel", "projektziel", "projekt", "projekte", "zielgruppe",
    "nutzung", "funktionsumfang", "umfang", "zielumgebung", "qualität",
    "abnahme", "offene", "fragen", "schritt", "schritte", "leitfaden",
    "projektordner", "arbeitsbaum", "verfügbar", "vorhanden",
    "eingerichtet", "fehlende", "fehlt", "benötigten", "benötigt",
    "wählen", "wähle", "welches", "welche", "welcher", "welchen", "wer",
    "löst", "nutzt", "läuft", "gehört", "genannten", "danach", "stellt",
    "her", "beauftragt", "ausdrücklich", "voraussetzungen", "unabhängige",
    "nicht", "kein", "echt", "echten", "echter", "enthält", "enthalten",
    "läuft", "ohne", "während",
})

GERMAN_WEAK = frozenset({
    "mit", "den", "von", "zu", "zum", "zur", "bei", "nach", "auch",
    "noch", "nur", "schon", "mehr", "neue", "neuen", "neuem", "ersten",
    "zweiten", "letzten", "diesem", "diesen", "dieser", "sich", "als",
    "wenn", "aber", "oder", "weil", "dass", "damit", "bevor", "zwischen",
    "innerhalb", "ausserhalb", "außerhalb", "genau", "bereits", "bisher",
    "weiter", "wieder", "soll", "sollte", "wurde", "worden", "kannst",
    "kann", "musst", "sind", "war", "hat",
})

ENGLISH_STRONG = frozenset({
    "the", "and", "is", "are", "you", "your", "we", "our", "this", "that",
    "these", "those", "with", "without", "please", "again", "check",
    "answer", "saved", "open", "locked", "decisions", "decision",
    "questions", "question", "goal", "scope", "functional", "target",
    "quality", "acceptance", "audience", "which", "what", "when",
    "where", "does", "environment", "inside", "outside", "around",
    "from", "into", "over", "under", "for",
})

ENGLISH_WEAK = frozenset({
    "work", "new", "first", "second", "free", "turned", "off", "on",
    "runs", "run", "missing", "required", "available", "ready", "done",
    "skip", "abort", "retry", "package",
})

_WORD_RE = re.compile(r"[A-Za-zÄÖÜäöüß]+")


def _detector_words(text):
    """Lowercase word tokens, minus allowlisted words and all-caps tokens."""
    words = []
    for match in _WORD_RE.finditer(text or ""):
        token = match.group(0)
        if len(token) >= 2 and token.isupper():
            continue  # identifier such as VERIFY_PACKAGE, SANDBOX, TODO
        lowered = token.lower()
        if lowered in ALLOWLIST_WORDS:
            continue
        words.append(lowered)
    return words


def foreign_hits(lang, text):
    """Return detector hits for foreign text in ``text`` (``[]`` = clean)."""
    words = _detector_words(text)
    hits = []
    if lang == "en":
        if re.search(r"[ÄÖÜäöüß]", text or ""):
            hits.append("umlaut")
        hits.extend("de:%s" % word for word in words if word in GERMAN_STRONG)
        if len(hits) < 1:
            weak = [word for word in words if word in GERMAN_WEAK]
            if len(weak) >= 2:
                hits.extend("de-weak:%s" % word for word in weak)
    elif lang == "de":
        hits.extend("en:%s" % word for word in words if word in ENGLISH_STRONG)
        if len(hits) < 1:
            weak = [word for word in words if word in ENGLISH_WEAK]
            if len(weak) >= 2:
                hits.extend("en-weak:%s" % word for word in weak)
    else:  # pragma: no cover - guard against typos in this module
        raise ValueError("unknown language: " + repr(lang))
    return hits


# ---------------------------------------------------------------------------
# Frontend rendering simulation (bt/tr as implemented in bin/web)
# ---------------------------------------------------------------------------

_EN_MAP, _DE_MAP = _translation_maps()
_MAPS = {"en": _EN_MAP, "de": _DE_MAP}


def _news_phrases():
    """The ``NEWS_PHRASES`` substitutions ``bt()`` applies in English mode."""
    text = CORE_BASE_JS.read_text(encoding="utf-8")
    marker = re.search(r"NEWS_PHRASES\s*=\s*\[", text)
    if not marker:
        return []
    body = text[marker.start():]
    pairs = re.findall(
        r"\[\s*(['\"])((?:\\.|(?!\1).)*)\1\s*,\s*(['\"])((?:\\.|(?!\3).)*)\3\s*\]",
        body,
        re.DOTALL,
    )
    result = []
    for _q1, german, _q2, english in pairs:
        result.append((german, english))
    return result


NEWS_PHRASES = _news_phrases()


def _interpolate(text, params=None):
    for key, value in (params or {}).items():
        if isinstance(value, (list, tuple)):
            value = ", ".join(str(item) for item in value)
        text = text.replace("{{" + str(key) + "}}", str(value))
    return text


def _tr(lang, key, params=None):
    """Simulate ``t(key)``: current dictionary, English fallback, the key."""
    text = _MAPS[lang].get(key)
    if text is None:
        text = _MAPS["en"].get(key, key)
    return _interpolate(str(text), params)


def _bt(lang, text):
    """Simulate ``bt()``: unchanged outside English; in English an exact
    dictionary lookup, else the NEWS_PHRASES substitutions."""
    text = str(text or "")
    if lang != "en":
        return text
    if text in _EN_MAP:
        return _EN_MAP[text]
    out = text
    for german, english in NEWS_PHRASES:
        out = out.replace(german, english)
    return out


# ---------------------------------------------------------------------------
# Backend language channels
# ---------------------------------------------------------------------------

class _FakePaths:
    """Minimal ``vibe_paths.current()`` stand-in pointing at a temp state."""

    def __init__(self, state_dir, workspace=None):
        self.state = str(state_dir)
        self.runtime = self.state
        self.workspace = str(workspace) if workspace is not None else self.state
        self.data = self.state
        self.install = self.state
        self.verify_dir = self.state
        self.agents_dir = self.state
        self.guides_data = str(REPO / "data" / "guides")
        self.container = "vibe-test"
        self.ui_port = None
        self.ui_bind = "127.0.0.1"

    def __getattr__(self, _name):
        return self.state


@contextlib.contextmanager
def _backend_language(lang, state_dir, workspace=None):
    """Offer ``lang`` through every established global-language channel."""
    state_dir = Path(state_dir)
    state_dir.mkdir(parents=True, exist_ok=True)
    (state_dir / "ui.json").write_text(
        json.dumps({"language": lang}), encoding="utf-8")
    saved_env = {
        key: os.environ.get(key)
        for key in ("VIBE_UI_LANGUAGE", "VIBE_LANGUAGE")
    }
    os.environ["VIBE_UI_LANGUAGE"] = lang
    os.environ["VIBE_LANGUAGE"] = lang
    saved_ui_data = dict(vibe_web.UI_DATA)
    vibe_web.UI_DATA["language"] = lang
    fake_paths = _FakePaths(state_dir, workspace=workspace)
    with mock.patch.object(
            vibe_paths, "current", return_value=fake_paths):
        try:
            yield
        finally:
            vibe_web.UI_DATA.clear()
            vibe_web.UI_DATA.update(saved_ui_data)
            for key, value in saved_env.items():
                if value is None:
                    os.environ.pop(key, None)
                else:
                    os.environ[key] = value


@contextlib.contextmanager
def _state_only(state_dir):
    """Point ``vibe_paths.current()`` at ``state_dir`` without a language.

    Unlike ``_backend_language`` no ``ui.json`` is written and no language
    environment/UI_DATA value is offered: the backend must resolve the
    language from the state directory's configuration alone (which may be
    missing, empty or defective, exactly as the caller arranged).
    """
    state_dir = Path(state_dir)
    state_dir.mkdir(parents=True, exist_ok=True)
    saved_env = {
        key: os.environ.get(key)
        for key in ("VIBE_UI_LANGUAGE", "VIBE_LANGUAGE")
    }
    for key in saved_env:
        os.environ.pop(key, None)
    saved_ui_data = dict(vibe_web.UI_DATA)
    vibe_web.UI_DATA.pop("language", None)
    with mock.patch.object(
            vibe_paths, "current", return_value=_FakePaths(state_dir)):
        try:
            yield
        finally:
            vibe_web.UI_DATA.clear()
            vibe_web.UI_DATA.update(saved_ui_data)
            for key, value in saved_env.items():
                if value is None:
                    os.environ.pop(key, None)
                else:
                    os.environ[key] = value


def _call(func, lang, *args, **kwargs):
    """Call ``func`` with a ``language``/``lang`` argument if it accepts one."""
    try:
        parameters = inspect.signature(func).parameters
    except (TypeError, ValueError):
        parameters = {}
    if "language" in parameters:
        kwargs["language"] = lang
    elif "lang" in parameters:
        kwargs["lang"] = lang
    return func(*args, **kwargs)


def _module_translator():
    """A ``vibe_i18n`` translator ``(lang, text) -> text``, if one exists.

    Probed with a known backend string; only a callable that actually
    translates it (in either argument order) is accepted.
    """
    try:
        module = importlib.import_module("vibe.vibe_i18n")
    except ImportError:
        return None
    sample = "Antwort gespeichert"
    for name in ("translate", "t", "gettext", "tr", "format", "loc"):
        func = getattr(module, name, None)
        if not callable(func):
            continue
        for candidate in (
                lambda lang, text, f=func: f(lang, text),
                lambda lang, text, f=func: f(text, lang),
        ):
            try:
                result = candidate("en", sample)
            except (TypeError, ValueError, KeyError):
                continue
            if isinstance(result, str) and result and result != sample:
                return candidate
    return None


_TRANSLATOR = _module_translator()


def _localized_texts(texts_by_lang):
    """Apply a backend translator module to identical per-language texts."""
    if _TRANSLATOR is None:
        return texts_by_lang
    if texts_by_lang.get("en") == texts_by_lang.get("de"):
        return {
            lang: [_TRANSLATOR(lang, text) for text in texts]
            for lang, texts in texts_by_lang.items()
        }
    return texts_by_lang


def _effective(lang, raw_by_lang, source_text, *, wrapped, mode="bt"):
    """Rendered text for one backend string under one language.

    ``raw_by_lang`` holds the backend results per language. Language-
    specific backend results are used verbatim; identical results go
    through the frontend translation (``bt``/``tr``) when the rendering
    site wraps the field, else they surface verbatim.
    """
    if raw_by_lang.get("en") != raw_by_lang.get("de"):
        return raw_by_lang[lang]
    if wrapped:
        return _bt(lang, source_text) if mode == "bt" else _tr(lang, source_text)
    return source_text


# ---------------------------------------------------------------------------
# Shared fixture: temp state/projects for the backend collectors
# ---------------------------------------------------------------------------

class UiLanguageConsistencyBase(unittest.TestCase):
    """Temp directories and per-language backend collectors shared by areas."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cleanup_temporary, cls.tmp)
        cls.root = Path(cls.tmp.name)
        cls.state_dirs = {
            lang: cls.root / ("state-" + lang) for lang in LANGS
        }
        for state_dir in cls.state_dirs.values():
            state_dir.mkdir(parents=True)

        # Project for guide state and sandbox checks.
        cls.guide_project = cls.root / "guide-proj"
        (cls.guide_project / ".vibe").mkdir(parents=True)
        (cls.guide_project / ".vibe" / "project.env").write_text(
            "TYPE=generic\nAGENT=tester\nSANDBOX=off\n", encoding="utf-8")

        # Git project with a dirty worktree for preflight errors.
        cls.preflight_project = cls.root / "preflight-proj"
        support.init_repo(cls.preflight_project)
        cls.agents_dir = cls.root / "agents"
        support.write_agents(cls.agents_dir, "test-agent", "code-reviewer")
        support.write_project(
            cls.preflight_project,
            "TYPE=generic\nAGENT=tester\nTESTER=test-agent\n"
            "REVIEWER=code-reviewer\n"
            'VERIFY_PACKAGE="true"\nVERIFY_FULL="true"\n',
        )
        support.commit_all(cls.preflight_project, "Ausgangsstand")
        (cls.preflight_project / "unfertig.txt").write_text(
            "unfertig\n", encoding="utf-8")

    def assert_language(self, lang, surface, text):
        """Assert ``text`` contains no foreign-language markers for ``lang``."""
        with self.subTest(surface=surface, lang=lang, text=str(text)[:90]):
            self.assertTrue(
                str(text).strip(),
                "rendered text is empty: %s (%s)" % (surface, lang))
            hits = foreign_hits(lang, str(text))
            self.assertEqual(
                [], hits,
                "%s renders foreign text in %s: %r (hits: %s)"
                % (surface, lang, text, hits))

    # -- backend collectors (per language) --------------------------------

    @classmethod
    def guide_steps_by_lang(cls):
        result = {}
        for lang in LANGS:
            with _backend_language(lang, cls.state_dirs[lang]):
                state = _call(
                    vibe_guide.state, lang, cls.guide_project, name="proj")
            result[lang] = state["steps"]
        return _localized_texts_steps(result)

    def preflight_errors_by_lang(self):
        result = {}
        for lang in LANGS:
            with _backend_language(lang, self.state_dirs[lang]):
                errors = _call(
                    vibe_packages.preflight_errors, lang,
                    str(self.preflight_project),
                    agents_dir=str(self.agents_dir), tester="test-agent",
                    reviewer="code-reviewer",
                    state_dir=str(self.state_dirs[lang]))
            result[lang] = _string_list(errors)
        return result

    def assist_options_by_lang(self):
        return _option_values("ASSIST_OPTIONS")

    def barrier_options_by_lang(self):
        return _option_values("BARRIER_OPTIONS")

    def assist_text_by_lang(self):
        errors_by_lang = self.preflight_errors_by_lang()
        result = {}
        for lang in LANGS:
            with _backend_language(lang, self.state_dirs[lang]):
                result[lang] = _call(
                    vibe_packages._assist_text, lang, "proj",
                    errors_by_lang[lang])
        return _localized_scalar(result)

    def barrier_text_by_lang(self):
        errors_by_lang = self.preflight_errors_by_lang()
        reason = {
            lang: (errors[0] if errors else "REVIEWER fehlt")
            for lang, errors in errors_by_lang.items()
        }
        result = {}
        for lang in LANGS:
            with _backend_language(lang, self.state_dirs[lang]):
                result[lang] = _call(
                    vibe_packages._barrier_text, lang, "proj", "AP-1",
                    reason[lang])
        return _localized_scalar(result)


def _string_list(value):
    return [str(item) for item in (value or [])]


def _localized_scalar(texts_by_lang):
    if _TRANSLATOR is None:
        return texts_by_lang
    if texts_by_lang.get("en") == texts_by_lang.get("de"):
        return {
            lang: _TRANSLATOR(lang, text)
            for lang, text in texts_by_lang.items()
        }
    return texts_by_lang


def _localized_texts_steps(steps_by_lang):
    """Apply a translator module to guide steps if backend text is monolingual."""
    if _TRANSLATOR is None:
        return steps_by_lang
    def _flatten(steps):
        return [
            (step.get("title", ""), step.get("question", ""),
             step.get("help", ""))
            for step in steps
        ]
    if _flatten(steps_by_lang["en"]) == _flatten(steps_by_lang["de"]):
        result = {}
        for lang, steps in steps_by_lang.items():
            translated = []
            for step in steps:
                copied = dict(step)
                for field in ("title", "question", "help"):
                    copied[field] = _TRANSLATOR(lang, str(step.get(field, "")))
                translated.append(copied)
            result[lang] = translated
        return result
    return steps_by_lang


def _option_values(name):
    """Option list of ``vibe_packages`` per language (constant/dict/callable)."""
    value = getattr(vibe_packages, name, None)
    result = {}
    for lang in LANGS:
        if callable(value):
            with _backend_language(lang, _option_state_dir(lang)):
                raw = _call(value, lang)
        elif isinstance(value, dict):
            raw = value.get(lang) or value.get("en") or []
        else:
            raw = value
        result[lang] = _string_list(raw)
    return _localized_texts(result)


_STATE_ROOT = None


def _option_state_dir(lang):
    global _STATE_ROOT
    if _STATE_ROOT is None:
        _STATE_ROOT = Path(tempfile.mkdtemp(prefix="vibe-ui-lang-"))
    return _STATE_ROOT / lang


def _bare_table(text, name):
    """Parse a ``var NAME = {ident: 'text', ...}`` table from JS source."""
    marker = re.search(r"\b" + re.escape(name) + r"\s*=\s*\{", text)
    if not marker:
        return {}
    return dict(_bare_pairs(_object_after(text, marker.end() - 1)))


def _question_card_source():
    """The ``NV.questionCard`` function body of nova-widgets.js."""
    text = WIDGETS_JS.read_text(encoding="utf-8")
    start = text.find("NV.questionCard")
    if start < 0:
        return ""
    tail = text[start:]
    end = tail.find("\nNV.", 1)
    return tail[:end] if end > 0 else tail


def _widgets_wrap(field_pattern):
    return re.search(field_pattern, _question_card_source()) is not None


def _wrapper_mode(source, field_pattern):
    """``bt``/``tr`` when ``field_pattern`` is wrapped by it, else ``None``."""
    match = re.search(
        r"\b(bt|tr)\s*\([^)]*?(?:%s)\b" % field_pattern, source)
    return match.group(1) if match else None


# ---------------------------------------------------------------------------
# Detector self-check: the guard must not be a no-op
# ---------------------------------------------------------------------------

class ForeignLanguageDetectorTest(unittest.TestCase):
    """The detector flags known leaks and accepts clean texts, both ways."""

    def test_detector_flags_german_text_in_english_mode(self):
        for sample in (
                "Antwort gespeichert: Erneut prüfen",
                "Die Sandbox ist ausgeschaltet.",
                "Neue GitHub-Token können nicht verschlüsselt werden.",
                "Produktziel",
                "Welche Funktionen gehören zum Produkt?",
        ):
            with self.subTest(sample=sample):
                self.assertNotEqual([], foreign_hits("en", sample), sample)

    def test_detector_flags_english_text_in_german_mode(self):
        for sample in (
                "Answer saved: Check again",
                "Decisions Locked",
                "Sandbox is off. The command runs without bubblewrap.",
                "Product goal",
        ):
            with self.subTest(sample=sample):
                self.assertNotEqual([], foreign_hits("de", sample), sample)

    def test_detector_accepts_clean_texts_in_both_languages(self):
        clean = {
            "en": (
                "Answer saved.",
                "The sandbox is off. The command runs without bubblewrap.",
                "Sandbox status: active",
                "No verification commands in .vibe/project.env: "
                "VERIFY_PACKAGE or VERIFY_FULL must contain a real "
                "verification command (replace TODO).",
                "Test configuration is missing: VERIFY_TESTS must name "
                "test directories or specs in .vibe/project.env "
                "(replace TODO).",
                "Locked decisions (optional)",
            ),
            "de": (
                "Antwort gespeichert.",
                "Die Sandbox ist ausgeschaltet.",
                "Sandbox-Status: aktiv",
                "Keine Prüfbefehle in .vibe/project.env: VERIFY_PACKAGE "
                "oder VERIFY_FULL muss einen echten Prüfbefehl enthalten "
                "(TODO ersetzen).",
                "Testkonfiguration fehlt: VERIFY_TESTS muss in "
                ".vibe/project.env Testverzeichnisse oder Spezifikationen "
                "nennen (TODO ersetzen).",
                "Offene Fragen (optional)",
            ),
        }
        for lang, samples in clean.items():
            for sample in samples:
                with self.subTest(lang=lang, sample=sample):
                    self.assertEqual([], foreign_hits(lang, sample), sample)


# ---------------------------------------------------------------------------
# Setup: systemcheck row (doctor label table + bt hint)
# ---------------------------------------------------------------------------

class SetupSystemcheckLanguageTest(UiLanguageConsistencyBase):
    """The cryptography doctor row reads in the UI language, hint included."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        text = SETUP_JS.read_text(encoding="utf-8")
        cls.labels_en = _bare_table(text, "NV_DOCTOR_LABELS_EN")
        cls.labels_de = _bare_table(text, "NV_DOCTOR_LABELS_DE")
        cls.hint_by_lang = {}
        cls.label_by_lang = {}
        for lang in LANGS:
            entry = cls._cryptography_entry(lang)
            cls.hint_by_lang[lang] = entry["hint"]
            cls.label_by_lang[lang] = entry["label"]

    @classmethod
    def _cryptography_entry(cls, lang):
        root = cls.root
        fake_paths = types.SimpleNamespace(
            workspace=str(root / "ws"), state=str(cls.state_dirs[lang]),
            verify_dir=str(root / "verify"), agents_dir=str(root / "agents"),
            container="vibe-test",
            guides_data=str(REPO / "data" / "guides"),
            ui_port=None, ui_bind="127.0.0.1")
        # ``test-agent`` carries the ``vibe`` role and its file exists
        # under ``agents_dir`` (see setUpClass); ``code-reviewer`` proves
        # other roles are not checked by doctor.
        profiles = {
            "rollen": {"test-agent": "vibe", "code-reviewer": "reviewer"}}
        patchers = [
            mock.patch.object(
                vibe_cli.vibe_paths, "current", return_value=fake_paths),
            mock.patch.object(
                vibe_cli, "profiles_load", return_value=profiles),
            mock.patch.object(
                vibe_agents, "profiles_load", return_value=profiles),
            # Hermetic legacy seams (see test_setup_systemcheck): doctor
            # must not emit per-project rows from these inputs.
            mock.patch.object(
                vibe_cli, "projects", return_value=["demo", "second"]),
            mock.patch.object(
                vibe_cli, "sandbox_status", return_value={"state_bytes": 0}),
            mock.patch.object(
                vibe_cli, "models_info",
                return_value={"models": {"m": {}}, "findings": ["x"]}),
            mock.patch.object(
                vibe_cli.vibe_harness, "read_selection",
                return_value="opencode"),
            mock.patch.object(
                vibe_cli.vibe_harness, "definition",
                return_value={
                    "name": "OpenCode", "binary": "opencode",
                    "npm_package": "@opencode/cli", "hint": "opencode",
                    "official": "https://example.invalid/docs",
                }),
            mock.patch.object(
                vibe_cli.vibe_harness, "probe",
                return_value={
                    "status": "ready", "version": "1.2.3",
                    "installed": True, "message": "",
                }),
            mock.patch.object(
                vibe_cli.vibe_harness, "user_npm_prefix", return_value=None),
            mock.patch.object(vibe_cli.vibe_github, "AESGCM", None),
        ]
        for patcher in patchers:
            patcher.start()
        try:
            with _backend_language(lang, cls.state_dirs[lang]):
                entries = _call(vibe_cli.doctor_entries, lang)
        finally:
            for patcher in reversed(patchers):
                patcher.stop()
        return next(e for e in entries if e["key"] == "cryptography")

    def test_doctor_label_tables_cover_the_cryptography_row_in_both_languages(self):
        """Precondition: NV_DOCTOR_LABELS_EN/DE in nova-setup.js.
        Action: look up the stable ``cryptography`` key in both tables.
        Expected: both tables carry the row (the frontend translates the
        label by key in English mode and falls back to the German table
        otherwise). Failure: the label falls back to the backend text.
        """
        self.assertIn("cryptography", self.labels_en)
        self.assertIn("cryptography", self.labels_de)

    def test_doctor_label_tables_cover_exactly_the_final_doctor_keys(self):
        """Both UI label tables cover exactly the general doctor keys:
        the 14 required rows (including ``vibe_agent``) and the 2 optional
        disk rows — no ``java``, no per-agent or per-project rows."""
        final_keys = {
            "workspace_writable", "python3", "git", "tmux", "curl", "flock",
            "cryptography", "port", "harness_selection", "harness",
            "opencode_version", "vibe_agent", "models_catalog",
            "models_findings", "disk_workspace", "disk_home",
        }
        self.assertEqual(final_keys, set(self.labels_en))
        self.assertEqual(final_keys, set(self.labels_de))
        self.assertIn("vibe_agent", self.labels_en)
        self.assertIn("vibe_agent", self.labels_de)
        self.assertNotIn("java", self.labels_en)
        self.assertNotIn("java", self.labels_de)

    def test_cryptography_label_and_hint_render_in_the_ui_language(self):
        """Precondition: doctor entry for a missing cryptography package.
        Action: render the label through the key table (as ``nvDoctorLabel``
        does) and the hint through ``bt()`` (as ``nvDoctorRow`` does), in
        both languages. Expected: no foreign text in either direction.
        Failure: the systemcheck reason stays German in English mode (or
        appears in English in German mode).
        """
        tables = {"en": self.labels_en, "de": self.labels_de}
        for lang in LANGS:
            with self.subTest(lang=lang):
                label = tables[lang]["cryptography"]
                self.assert_language(
                    lang, "systemcheck cryptography label", label)
                self.assert_language(
                    lang, "systemcheck cryptography hint",
                    self._rendered_cryptography_hint(lang))

    def _rendered_cryptography_hint(self, lang):
        hint = self.hint_by_lang[lang]
        if self.hint_by_lang["en"] == self.hint_by_lang["de"]:
            return _bt(lang, hint)
        return hint

    def test_cryptography_label_names_github_tokens_not_the_vault_key(self):
        """The row names the actual consumer (GitHub tokens), not the vault key."""
        for lang in LANGS:
            table = self.labels_de if lang == "de" else self.labels_en
            with self.subTest(lang=lang):
                label = table["cryptography"]
                self.assertIn("github", label.lower(), label)
                for forbidden in (
                    "schlüsseltresor", "tresorschlüssel", "key vault", "vault",
                ):
                    self.assertNotIn(forbidden, label.lower(), label)

    def test_cryptography_hint_explains_the_vault_key_is_unaffected(self):
        """Missing cryptography only prevents encrypting new GitHub tokens;
        the vault key still works without it."""
        for lang in LANGS:
            with self.subTest(lang=lang):
                hint = self._rendered_cryptography_hint(lang)
                low = hint.lower()
                self.assertIn("github", low, hint)
                if lang == "de":
                    self.assertRegex(low, r"tresorschlüssel|schlüsseltresor", hint)
                    self.assertRegex(
                        low,
                        r"unabhängig|weiter|bleibt|unberührt|funktioniert|"
                        r"betroffen|nicht nötig|nicht erforderlich|"
                        r"nicht benötigt|benötigt.*nicht|erfordert.*nicht",
                        hint,
                    )
                else:
                    self.assertIn("vault", low, hint)
                    self.assertRegex(
                        low,
                        r"unaffected|independent|unrelated|continues|still|"
                        r"keeps|does not depend|not affected|not required|"
                        r"not needed|no effect",
                        hint,
                    )


# ---------------------------------------------------------------------------
# Setup: step messages/hints of the backend probes
# ---------------------------------------------------------------------------

class SetupStepMessagesLanguageTest(UiLanguageConsistencyBase):
    """Setup step messages follow the UI language via code tables or bt()."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        text = SETUP_JS.read_text(encoding="utf-8")
        cls.messages = _bare_table(text, "NV_SETUP_CODE_MESSAGES")
        cls.hints = _bare_table(text, "NV_SETUP_CODE_HINTS")

    # -- collectors ---------------------------------------------------------

    def _probes_by_lang(self):
        probes = {}
        for lang in LANGS:
            with _backend_language(lang, self.state_dirs[lang]):
                probes[lang] = {
                    "systemcheck_ok": self._systemcheck_probe(
                        lang, entries=[], fresh=True),
                    "systemcheck_missing": self._systemcheck_probe(
                        lang,
                        entries=[{"group": "required", "ok": False,
                                  "key": "cryptography"}],
                        fresh=True),
                    "systemcheck_restart": self._systemcheck_probe(
                        lang,
                        entries=[{"group": "required", "ok": False,
                                  "key": "cryptography"}],
                        fresh=False),
                    "security_off": self._security_probe(
                        available=True, names=["proj"], enabled=False,
                        consent=None),
                    "security_no_project": self._security_probe(
                        available=True, names=[], enabled=False,
                        consent=None),
                    "security_no_sandbox": self._security_probe(
                        available=False, names=["proj"], enabled=False,
                        consent=None),
                    "security_unavailable_acknowledged": self._security_probe(
                        available=False, names=["proj"], enabled=False,
                        consent="2026-01-01T00:00:00Z"),
                    "security_acknowledged": self._security_probe(
                        available=True, names=["proj"], enabled=False,
                        consent="2026-01-01T00:00:00Z"),
                    "security_ok": self._security_probe(
                        available=True, names=["proj"], enabled=True,
                        consent=None),
                    "workspace_missing": self._workspace_probe(ready=False),
                    "workspace_ok": self._workspace_probe(ready=True),
                }
        return probes

    def _systemcheck_probe(self, lang, entries, fresh):
        with mock.patch.object(
                vibe_cli, "doctor_fresh",
                return_value={"entries": entries, "fresh": fresh}):
            return _call(vibe_setup._systemcheck_probe, lang, None)

    def _security_probe(self, available, names, enabled, consent):
        paths = types.SimpleNamespace(state=str(self.root / "state"))
        with mock.patch.object(
                vibe_setup, "load_progress",
                return_value={"sandbox_consent": consent}), \
            mock.patch.object(
                vibe_sandbox, "platform_state",
                return_value={"state": "x", "available": available}), \
            mock.patch.object(
                vibe_projects, "projects", return_value=names), \
            mock.patch.object(
                vibe_permissions, "sandbox_status",
                return_value={"enabled": enabled}):
            return vibe_setup._security_probe(paths)

    def _workspace_probe(self, ready):
        with mock.patch.object(
                vibe_projects, "conf_extra", return_value=ready), \
            mock.patch.object(
                vibe_projects, "workspace_override", return_value=False):
            return vibe_setup._workspace_probe(None)

    # -- rendering (mirrors nvSetupMessage/nvSetupHint) ---------------------

    def _rendered(self, lang, probe):
        code = str(probe.get("code") or "")
        params = probe.get("params") or {}
        params = {
            key: (", ".join(str(v) for v in value)
                  if isinstance(value, (list, tuple)) else value)
            for key, value in params.items()
        }
        if code in self.messages:
            message = _tr(lang, self.messages[code], params)
        else:
            message = _bt(lang, probe.get("message", ""))
        hint_source = self.hints.get(code)
        if hint_source:
            hint = _tr(lang, hint_source, params)
        else:
            hint = _bt(lang, probe.get("hint", ""))
        return message, hint

    def test_setup_step_messages_and_hints_render_in_the_ui_language(self):
        """Precondition: backend probes for systemcheck/security/workspace.
        Action: render each probe's message and hint through the frontend
        code tables (``nvSetupMessage``/``nvSetupHint``) with ``bt()``
        fallback, in both languages.
        Expected: every rendered text is free of foreign markers.
        Failure: a step message (e.g. the sandbox-off security message)
        stays German in English mode or leaks English in German mode.
        """
        probes = self._probes_by_lang()
        expected_codes = set(probes["en"])
        self.assertGreater(len(expected_codes), 5)
        for lang in LANGS:
            for name, probe in probes[lang].items():
                with self.subTest(lang=lang, probe=name):
                    self.assertEqual(name, probe.get("code"), probe)
                message, hint = self._rendered(lang, probe)
                if self._backend_localized(probes, name):
                    message, hint = probe.get("message", ""), probe.get("hint", "")
                self.assert_language(
                    lang, "setup %s message" % name, message)
                if hint:
                    self.assert_language(
                        lang, "setup %s hint" % name, hint)

    def test_opencode_access_missing_message_and_hint_render_in_ui_language(self):
        """GH-492: Die Meldung zu ``opencode_access_missing`` ist DE/EN sauber.

        Precondition: the frontend code tables ``NV_SETUP_CODE_MESSAGES``
        and ``NV_SETUP_CODE_HINTS`` from ``nova-setup.js``.
        Action: render a step carrying the new code through the frontend
        code tables (``nvSetupMessage``/``nvSetupHint``) in both languages.
        Expected: both the message and the hint exist, are non-empty, differ
        between the languages, render without foreign-language markers, and
        name the missing provider/access in each language. Failure: the
        installed-but-not-connected OpenCode step stays German in English
        mode, leaks English in German mode, or shows a raw code.
        """
        probe = {
            "code": "opencode_access_missing",
            "params": {"version": "2.7.0"},
            "message": "",
            "hint": "",
        }
        self.assertIn(
            "opencode_access_missing", self.messages,
            "NV_SETUP_CODE_MESSAGES ohne opencode_access_missing")
        self.assertIn(
            "opencode_access_missing", self.hints,
            "NV_SETUP_CODE_HINTS ohne opencode_access_missing")

        rendered = {lang: self._rendered(lang, probe) for lang in LANGS}
        self.assertNotEqual(rendered["de"][0], rendered["en"][0], rendered)
        self.assertNotEqual(rendered["de"][1], rendered["en"][1], rendered)
        for lang in LANGS:
            message, hint = rendered[lang]
            self.assert_language(
                lang, "opencode_access_missing message", message)
            self.assert_language(
                lang, "opencode_access_missing hint", hint)
        self.assertRegex(
            rendered["de"][0], r"(?i)anbieter|zugang|provider",
            rendered["de"][0])
        self.assertRegex(
            rendered["en"][0], r"(?i)provider|access", rendered["en"][0])

    def test_security_no_sandbox_hint_asks_to_install_bubblewrap_or_consent(self):
        """Precondition: the ``security_no_sandbox`` probe and hint table.
        Action: read the frontend hint and the backend probe hint.
        Expected: both carry the exact prerequisite/contact hint naming the
        bubblewrap package, sudo/admin rights and the administrator/IT
        contact path (the platform message is unchanged), and the hint
        resolves in English without German remnants.
        Failure: the hint still recommends Docker/Podman/WSL as a sandbox,
        omits the prerequisites/contact path, or stays German in English.
        """
        expected = (
            "Die Sandbox braucht das Paket bubblewrap und Adminrechte "
            "(sudo). Lass bubblewrap von einer Administratorin, einem "
            "Administrator oder eurer IT installieren oder bestätige den "
            "Betrieb ohne Sandbox."
        )
        self.assertEqual(expected, self.hints.get("security_no_sandbox"))
        self.assertEqual(
            "Auf diesem System ist keine Sandbox verfügbar.",
            self.messages.get("security_no_sandbox"))
        probe = self._security_probe(
            available=False, names=["proj"], enabled=False, consent=None)
        self.assertEqual("security_no_sandbox", probe.get("code"))
        self.assertEqual(
            "Auf diesem System ist keine Sandbox verfügbar.",
            probe.get("message"))
        self.assertEqual(expected, probe.get("hint"))
        self.assertIs(False, probe["params"]["available"], probe)
        self.assertIn("state", probe["params"], probe)
        rendered_en = _tr("en", expected)
        self.assertNotEqual(expected, rendered_en)
        self.assertIn("bubblewrap", rendered_en.lower())
        self.assertIn("sandbox", rendered_en.lower())
        self.assertRegex(rendered_en.lower(), r"admin|it\b")
        self.assert_language("en", "security_no_sandbox hint (en)", rendered_en)
        rendered_de = _tr("de", expected)
        self.assert_language("de", "security_no_sandbox hint (de)", rendered_de)

    def test_security_unavailable_acknowledged_keeps_status_in_both_languages(self):
        """Precondition: platform unavailable, consent stored.
        Action: read the backend probe and the frontend message table, then
        render the message in both languages as ``nvSetupMessage`` does.
        Expected: new code ``security_unavailable_acknowledged`` with the
        exact German message, empty hint and ``available=False`` params; the
        available-platform ``security_acknowledged`` wording is unchanged.
        The rendered text is German in German mode and English (sandbox not
        available, agents without a write boundary) in English mode.
        Failure: the unavailable case collapses into the generic
        acknowledged message or stays German in English mode.
        """
        probe = self._security_probe(
            available=False, names=["proj"], enabled=False,
            consent="2026-01-01T00:00:00Z")
        self.assertEqual("security_unavailable_acknowledged",
                         probe.get("code"), probe)
        self.assertEqual("done", probe.get("state"), probe)
        expected_de = (
            "Sandbox nicht verfügbar: Agenten laufen ohne Schreibgrenze; "
            "die Zustimmung ist gespeichert."
        )
        self.assertEqual(expected_de, probe.get("message"))
        self.assertEqual("", probe.get("hint"))
        self.assertIs(False, probe["params"]["available"], probe)
        self.assertIn("state", probe["params"], probe)
        self.assertEqual(expected_de,
                         self.messages.get("security_unavailable_acknowledged"))
        self.assertIn(self.hints.get("security_unavailable_acknowledged"),
                      (None, ""))
        message_de, hint_de = self._rendered("de", probe)
        message_en, hint_en = self._rendered("en", probe)
        self.assertEqual(expected_de, message_de)
        self.assertNotEqual(message_de, message_en)
        self.assertIn("sandbox", message_en.lower())
        self.assertRegex(message_en.lower(),
                         r"not available|unavailable|without a write boundary")
        self.assert_language(
            "de", "security_unavailable_acknowledged message", message_de)
        self.assert_language(
            "en", "security_unavailable_acknowledged message", message_en)
        self.assertEqual("", hint_de)
        self.assertEqual("", hint_en)
        # Available platform with stored consent keeps its previous wording.
        available = self._security_probe(
            available=True, names=["proj"], enabled=False,
            consent="2026-01-01T00:00:00Z")
        self.assertEqual("security_acknowledged", available.get("code"))
        self.assertEqual(
            "Agenten laufen ohne Sandbox; die Zustimmung ist gespeichert.",
            available.get("message"))
        self.assertEqual(
            "Agenten laufen ohne Sandbox; die Zustimmung ist gespeichert.",
            self.messages.get("security_acknowledged"))

    def test_too_broad_workspace_error_renders_in_the_ui_language(self):
        """Precondition: ``NV_WORKSPACE_ERRORS``/``NV_FS_ERRORS`` from the
        setup module. Action: render ``path_too_broad`` through ``tr()``
        (dictionary lookup in the UI language, English fallback) the way
        ``nvSetupErrorMessage`` does, with the rejected path and a valid
        example path as parameters, in ``de`` and in ``en``. Expected: the
        German rendering is German and states the folder rule, the English
        rendering is English and states the same rule; neither leaks the
        other language. Failure: the German UI shows the English text
        (the PO finding: “The path … is too broad” in a German UI), or
        the error only says the path is too broad without the rule.
        """
        text = SETUP_JS.read_text(encoding="utf-8")
        params = {"path": "/home/user", "example": "/home/user/Entwicklung"}
        for table_name in ("NV_WORKSPACE_ERRORS", "NV_FS_ERRORS"):
            with self.subTest(table=table_name):
                table = _bare_table(text, table_name)
                self.assertIn(
                    "path_too_broad", table,
                    "%s ohne path_too_broad" % table_name)
                source = table["path_too_broad"]
                rendered = {
                    lang: _tr(lang, source, params) for lang in LANGS
                }
                self.assertIn("/home/user", rendered["de"], rendered)
                self.assertIn("/home/user", rendered["en"], rendered)
                self.assertNotEqual(
                    rendered["de"], rendered["en"],
                    "%s rendert in beiden Sprachen gleich: %r"
                    % (table_name, rendered["de"]))
                self.assertNotIn(
                    "too broad", rendered["de"].lower(),
                    "DE zeigt den englischen Zu-breiter-Text: "
                    + repr(rendered["de"]))
                self.assertNotIn(
                    "zu allgemein", rendered["en"].lower(),
                    "EN zeigt den deutschen Zu-breiter-Text: "
                    + repr(rendered["en"]))
                de_low = rendered["de"].lower()
                self.assertTrue(
                    any(w in de_low for w in
                        ("enthält", "enthaelt", "beinhaltet")),
                    "DE nennt die Enthält-Regel nicht: " + repr(rendered["de"]))
                self.assertTrue(
                    any(w in de_low for w in ("projektordner", "unterordner")),
                    "DE nennt Projektordner/Unterordner nicht: "
                    + repr(rendered["de"]))
                self.assertIn(
                    "systemordner", de_low,
                    "DE nennt Systemordner nicht: " + repr(rendered["de"]))
                en_low = rendered["en"].lower()
                self.assertTrue(
                    any(w in en_low for w in ("contains", "containing")),
                    "EN nennt die Contains-Regel nicht: "
                    + repr(rendered["en"]))
                self.assertTrue(
                    any(w in en_low for w in ("subfolder", "project folder")),
                    "EN nennt subfolders/project folders nicht: "
                    + repr(rendered["en"]))
                self.assertIn(
                    "system folder", en_low,
                    "EN nennt system folders nicht: " + repr(rendered["en"]))
                self.assert_language(
                    "de", "%s path_too_broad" % table_name, rendered["de"])
                self.assert_language(
                    "en", "%s path_too_broad" % table_name, rendered["en"])

    def _backend_localized(self, probes, name):
        return (probes["en"][name].get("message", "")
                != probes["de"][name].get("message", ""))


# ---------------------------------------------------------------------------
# Preflight: options and question body (assist + barrier)
# ---------------------------------------------------------------------------

class PreflightLanguageTest(UiLanguageConsistencyBase):
    """Preflight questions read entirely in the chosen UI language."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        card = _question_card_source()
        cls.options_mode = _wrapper_mode(card, r"(?:label|option)") or (
            "bt" if _widgets_wrap(r"\.map\(\s*bt\s*\)") else
            "tr" if _widgets_wrap(r"\.map\(\s*tr\s*\)") else None)
        cls.options_wrapped = cls.options_mode is not None
        cls.text_mode = _wrapper_mode(card, r"q\.text")
        cls.text_wrapped = cls.text_mode is not None

    def test_preflight_rendering_path_is_explicit(self):
        """Precondition: nova-widgets.js question card rendering.
        Action: check whether options/text go through bt()/tr() there.
        Expected: each field is either translated in the frontend or the
        backend delivers language-specific question records (asserted in
        the neighbouring tests). Failure: the card would show the raw
        backend text while this suite assumed translation.
        """
        localized = self.assist_options_by_lang()
        backend_localized = localized["en"] != localized["de"]
        self.assertTrue(
            self.options_wrapped or backend_localized,
            "question options are rendered raw and the backend does not "
            "localize them; the UI cannot follow the chosen language")
        texts = self.assist_text_by_lang()
        self.assertTrue(
            self.text_wrapped or texts["en"] != texts["de"],
            "question text is rendered raw and the backend does not "
            "localize it; the UI cannot follow the chosen language")

    def test_assist_and_barrier_options_render_in_the_ui_language(self):
        """Precondition: ASSIST_OPTIONS/BARRIER_OPTIONS of vibe_packages.
        Action: render each option through bt() when the question card
        translates options (or verbatim when the backend localized them).
        Expected: three options per question, no foreign markers in either
        language. Failure: e.g. \"Check again\" next to German buttons, or
        German options in English mode.
        """
        for collector, name in (
                (self.assist_options_by_lang, "assist"),
                (self.barrier_options_by_lang, "barrier")):
            by_lang = collector()
            for lang in LANGS:
                self.assertEqual(3, len(by_lang[lang]), name)
                for index, option in enumerate(by_lang[lang]):
                    rendered = _effective(
                        lang, by_lang, option,
                        wrapped=self.options_wrapped,
                        mode=self.options_mode or "bt")
                    self.assert_language(
                        lang, "%s option %d" % (name, index), rendered)

    def test_assist_and_barrier_question_bodies_render_in_the_ui_language(self):
        """Precondition: a dirty worktree produces a real preflight finding.
        Action: build the assist and barrier question texts from the
        per-language findings and render them as the question card does.
        Expected: the whole body -- intro, finding, explanation -- is free
        of foreign markers in both languages.
        Failure: the body (or the embedded finding) stays German in
        English mode.
        """
        for label, texts in (
                ("assist body", self.assist_text_by_lang()),
                ("barrier body", self.barrier_text_by_lang())):
            for lang in LANGS:
                rendered = _effective(
                    lang, texts, texts[lang],
                    wrapped=self.text_wrapped,
                    mode=self.text_mode or "bt")
                self.assert_language(lang, label, rendered)


# ---------------------------------------------------------------------------
# Missing VERIFY_TESTS: mandatory finding and settings link per language
# ---------------------------------------------------------------------------

class MissingVerifyTestsLanguageTest(UiLanguageConsistencyBase):
    """The shared preflight fixture has no VERIFY_TESTS: the mandatory
    finding and the project-settings link in the assist text must read
    in the UI language in both ``en`` and ``de``."""

    def test_missing_verify_tests_finding_renders_in_the_ui_language(self):
        errors_by_lang = self.preflight_errors_by_lang()

        self.assertIn(
            "Testkonfiguration fehlt: VERIFY_TESTS muss in "
            ".vibe/project.env Testverzeichnisse oder Spezifikationen "
            "nennen (TODO ersetzen).",
            errors_by_lang["de"],
        )
        self.assertIn(
            "Test configuration is missing: VERIFY_TESTS must name test "
            "directories or specs in .vibe/project.env (replace TODO).",
            errors_by_lang["en"],
        )
        for lang in LANGS:
            for error in errors_by_lang[lang]:
                self.assert_language(lang, "preflight finding", error)

    def test_missing_verify_tests_assist_text_links_to_project_settings(self):
        texts = self.assist_text_by_lang()
        expected_line = {
            "de": "Für die Prüfkonfiguration: "
                  "[Projekteinstellungen](#/project/proj/settings) öffnen.",
            "en": "For the verification configuration: open "
                  "[Project settings](#/project/proj/settings).",
        }
        closing = {
            "de": "Bitte die genannten Voraussetzungen",
            "en": "Please establish the prerequisites",
        }
        for lang in LANGS:
            with self.subTest(lang=lang):
                text = texts[lang]
                self.assertIn(expected_line[lang], text)
                self.assertEqual(1, text.count(expected_line[lang]), text)
                self.assertLess(
                    text.index(expected_line[lang]),
                    text.index(closing[lang]),
                    text,
                )
                self.assert_language(lang, "assist body", text)


# ---------------------------------------------------------------------------
# Default language: no configured UI language -> DEFAULT_LANGUAGE (en)
# ---------------------------------------------------------------------------

class DefaultUiLanguageTest(UiLanguageConsistencyBase):
    """Without a configured UI language the backend uses the UI default.

    ``vibe_ui_config.DEFAULT_LANGUAGE`` is ``en`` and the dashboard shows
    English on a fresh state directory, so backend-generated preflight
    findings and question texts must do the same instead of falling back
    to a hardcoded German. An explicit ``de`` configuration stays German.
    A defective ``ui.json`` (``ConfigError``/invalid content) also falls
    back to the default language under the planned fix, while unexpected
    errors while loading it (anything other than ``ConfigError`` /
    ``OSError`` / ``ValueError``) propagate instead of being swallowed.
    """

    def _fresh_state(self, name, ui_json=None):
        state_dir = self.root / name
        state_dir.mkdir(parents=True, exist_ok=True)
        if ui_json is not None:
            (state_dir / "ui.json").write_text(ui_json, encoding="utf-8")
        return state_dir

    def _preflight_errors(self, state_dir):
        # No ``language`` argument: resolution is entirely up to the
        # state directory configuration passed as ``state_dir``.
        return _string_list(vibe_packages.preflight_errors(
            str(self.preflight_project),
            agents_dir=str(self.agents_dir), tester="test-agent",
            reviewer="code-reviewer", state_dir=str(state_dir)))

    def test_missing_ui_language_uses_the_english_default_in_findings(self):
        """Precondition: state directory without ``ui.json`` (and, in the
        second case, with an empty ``{}`` object -- no ``language`` key);
        the dashboard default ``vibe_ui_config.DEFAULT_LANGUAGE`` is
        ``en``. Action: ``preflight_errors`` without a language argument.
        Expected: English findings (the established UI default).
        Failure today: the hardcoded German fallback renders German
        findings under an English dashboard.
        """
        self.assertEqual("en", vibe_ui_config.DEFAULT_LANGUAGE)
        for name, ui_json in (
                ("state-missing-ui-json", None),
                ("state-empty-ui-json", "{}")):
            with self.subTest(case=name):
                state_dir = self._fresh_state(name, ui_json)
                if ui_json is None:
                    self.assertFalse((state_dir / "ui.json").exists())
                with _state_only(state_dir):
                    errors = self._preflight_errors(state_dir)
                self.assertTrue(errors, "dirty worktree must produce a finding")
                for error in errors:
                    self.assert_language(
                        "en", "finding without configured UI language", error)
                self.assertIn(
                    "Working tree is not empty", "\n".join(errors))

    def test_assist_text_without_ui_language_uses_the_english_default(self):
        """Precondition: no ``ui.json`` in the current state directory
        (``_assist_text`` resolves the language through
        ``vibe_paths.current().state``). Action: build the assist
        question text without a language argument. Expected: English
        intro and body. Failure today: German intro/body under the
        English dashboard default.
        """
        state_dir = self._fresh_state("state-assist-default")
        with _state_only(state_dir):
            text = vibe_packages._assist_text("proj", ["unfertig.txt"])
        self.assert_language(
            "en", "assist text without configured UI language", text)
        self.assertIn("did not pass", text)

    def test_explicit_german_ui_language_stays_german_without_argument(self):
        """Precondition: ``ui.json`` with ``{"language": "de"}``.
        Action: ``preflight_errors``/``_assist_text`` without a language
        argument. Expected: German findings and question text (control
        case: the default-language fix must not change an explicit
        configuration). Failure: English findings despite ``de``.
        """
        state_dir = self._fresh_state(
            "state-explicit-de", json.dumps({"language": "de"}))
        with _state_only(state_dir):
            errors = self._preflight_errors(state_dir)
            text = vibe_packages._assist_text("proj", errors)
        self.assertTrue(errors)
        for error in errors:
            self.assert_language(
                "de", "finding with explicit German UI language", error)
        self.assertIn("Arbeitsbaum", "\n".join(errors))
        self.assert_language(
            "de", "assist text with explicit German UI language", text)
        self.assertIn("nicht bestanden", text)

    def test_defective_ui_json_falls_back_to_the_english_default(self):
        """Precondition: a defective ``ui.json`` -- invalid JSON, a
        non-object document, or an unsupported ``language`` value.
        Action: ``_ui_language``/``preflight_errors`` without a language
        argument. Expected from the planned fix: the config defect
        (``vibe_ui_config.ConfigError``, a ``ValueError``) is caught
        narrowly and the effective language is
        ``vibe_ui_config.DEFAULT_LANGUAGE`` (``en``), neither German nor
        a propagated error. Failure today: the broad fallback returns
        German for every defect.
        """
        cases = {
            "invalid-json": "{ kaputt",
            "non-object": "[1, 2]",
            "invalid-language": json.dumps({"language": "fr"}),
        }
        for name, content in cases.items():
            with self.subTest(case=name):
                state_dir = self._fresh_state(
                    "state-defective-" + name, content)
                with _state_only(state_dir):
                    effective = vibe_packages._ui_language(
                        None, str(state_dir))
                    errors = self._preflight_errors(state_dir)
                self.assertEqual(
                    vibe_ui_config.DEFAULT_LANGUAGE, effective, name)
                self.assertTrue(errors, name)
                for error in errors:
                    self.assert_language(
                        "en", "finding with defective ui.json (%s)" % name,
                        error)

    def test_unexpected_ui_config_errors_propagate_not_swallowed(self):
        """Precondition: loading ``ui.json`` fails unexpectedly.
        Expected from the planned fix: an ``OSError`` falls back to
        ``DEFAULT_LANGUAGE`` (like ``ConfigError``/``ValueError``), but
        any other exception (here ``RuntimeError``) propagates instead
        of being swallowed by a broad ``except Exception`` into a
        language fallback. Failure today: both are swallowed and German
        is returned.
        """
        state_dir = self._fresh_state("state-config-error-kind")
        with mock.patch.object(
                vibe_ui_config, "load",
                side_effect=OSError("ui.json nicht lesbar")):
            self.assertEqual(
                vibe_ui_config.DEFAULT_LANGUAGE,
                vibe_packages._ui_language(None, str(state_dir)))
        with mock.patch.object(
                vibe_ui_config, "load",
                side_effect=RuntimeError("unerwartet")):
            with self.assertRaises(RuntimeError):
                vibe_packages._ui_language(None, str(state_dir))


# ---------------------------------------------------------------------------
# Runner headings: preflight_with_assist --assist-reason in the UI language
# ---------------------------------------------------------------------------

class RunnerPreflightHeadingTest(UiLanguageConsistencyBase):
    """The runner-supplied preflight heading follows the UI language.

    Seam (decided for the planned fix): ``preflight_with_assist(config,
    phase)`` called without a caller intro builds the heading for that
    phase itself -- the ``start`` default heading and, for ``end``, the
    integration/final-check heading that the call site formerly passed
    as a hardcoded German sentence -- resolves the effective UI language
    through the shared ``vibe_packages`` helper (state directory from
    the run config), and hands the heading to the packages CLI via
    ``--assist-reason``. The packages subprocess is patched out
    (``_capture_both``), mirroring ``test_runner_package_phases``.
    """

    def _assist_reason_heading(self, lang, phase, empty_state=False):
        case_dir = Path(tempfile.mkdtemp(
            prefix="runner-heading-", dir=str(self.root)))
        bin_dir = case_dir / "bin"
        bin_dir.mkdir(parents=True)
        for module_name in (
                "vibe_questions.py", "vibe_autonomous.py",
                "vibe_storage.py"):
            (bin_dir / module_name).write_text("# test seam\n",
                                                 encoding="utf-8")
        state_dir = case_dir / "state"
        state_dir.mkdir()
        config = support.runner_config(
            vibe_runner,
            project=str(case_dir / "proj"),
            runtime=str(case_dir / "runtime"),
            bin_dir=str(bin_dir),
            packages_py=str(bin_dir / "vibe_packages.py"),
            name="proj",
            state_dir=str(state_dir),
            preflight_action_file=str(
                case_dir / "runtime" / "proj.preflight-action.json"),
            assist_max_rounds=3,
        )
        captured = []

        def fake_capture_both(argv, cwd=None, env=None):
            captured.append([str(part) for part in argv])
            return 0, ""

        language_context = (
            _state_only(state_dir) if empty_state
            else _backend_language(lang, state_dir))
        with language_context, \
            mock.patch.dict(
                os.environ, {"VIBE_PREFLIGHT_ASSIST": "1"}), \
            mock.patch.object(
                vibe_runner, "_capture_both", fake_capture_both):
            os.environ.pop("VIBE_KEEP_CHANGES", None)
            result = vibe_runner.preflight_with_assist(config, phase, "")
        self.assertEqual(0, result.returncode, captured)
        self.assertTrue(captured, "packages CLI was never invoked")
        argv = captured[0]
        self.assertIn(
            "--assist-reason", argv,
            "no assist heading handed to the packages CLI: %r" % (argv,))
        return argv[argv.index("--assist-reason") + 1]

    def test_runner_default_preflight_heading_follows_the_ui_language(self):
        """Precondition: ``ui.json`` language ``en`` resp. ``de`` in the
        run's state directory; assist enabled. Action:
        ``preflight_with_assist(config, "start", "")`` with the packages
        subprocess patched out. Expected: the ``--assist-reason``
        heading names the project and is entirely in the UI language.
        Failure today: the heading is the hardcoded German sentence in
        both configurations -- a mixed-language preflight in English
        mode.
        """
        for lang in LANGS:
            with self.subTest(lang=lang):
                heading = self._assist_reason_heading(lang, "start")
                self.assertIn("proj", heading)
                self.assert_language(
                    lang, "runner default preflight heading", heading)

    def test_runner_integration_heading_follows_the_ui_language(self):
        """Precondition: as above, but phase ``end``. Action:
        ``preflight_with_assist(config, "end", "")``. Expected: the
        heading is the integration/final-check heading (not the start
        default), names the project, mentions the integration/final
        check (``integration``/``completion``/``final`` resp.
        ``Abschluss``/``Integration``) and is entirely in the UI
        language. Failure today: German start-default heading for both
        phases/languages; after moving the former call-site sentence
        into the phase-aware heading construction it must be localized.
        """
        concepts = {
            "en": r"integration|completion|closing|final",
            "de": r"abschluss|integration",
        }
        for lang in LANGS:
            with self.subTest(lang=lang):
                start_heading = self._assist_reason_heading(lang, "start")
                heading = self._assist_reason_heading(lang, "end")
                self.assertIn("proj", heading)
                self.assertNotEqual(
                    start_heading, heading,
                    "phase 'end' must not reuse the start heading")
                self.assertRegex(heading, "(?i)" + concepts[lang])
                self.assert_language(
                    lang, "runner integration heading", heading)

    def test_runner_heading_uses_english_default_without_ui_language(self):
        """Precondition: run state directory without any ``ui.json``
        language (fresh installation; the dashboard shows English).
        Action: ``preflight_with_assist(config, "start", "")``.
        Expected: English heading (``DEFAULT_LANGUAGE`` via the shared
        helper). Failure today: German heading.
        """
        heading = self._assist_reason_heading(None, "start", empty_state=True)
        self.assertIn("proj", heading)
        self.assert_language(
            "en", "runner heading without configured UI language", heading)


# ---------------------------------------------------------------------------
# Runner barrier: repair-limit --reason through the packages barrier CLI
# ---------------------------------------------------------------------------

class RunnerBarrierReasonLanguageTest(UiLanguageConsistencyBase):
    """The runner-supplied repair-limit barrier reason follows the UI language.

    Contract expected after the fix: the reason the runner hands to the
    packages ``barrier`` CLI -- repair-limit sentence plus finding fragment
    (package tests not green / completion gate not met) -- reaches the user
    in the effective UI language, so the barrier question body contains no
    foreign-language sentence in ``en`` and keeps its German wording in
    ``de``. Where the localization lives is deliberately not pinned: the
    runner/localization seam may produce the reason in the effective UI
    language (e.g. resolved through ``vibe_packages.ui_language`` from the
    run's state directory, as the preflight heading does), or pass a
    structured code that the packages side translates when it builds the
    question. Either way the argv -> question contract below must hold, the
    reason content (package, repair rounds, finding kind) must survive, and
    a free-form ``--reason`` from other callers stays verbatim (control case
    at the end of this class).

    Seam used: the real runner construction path
    ``_package_verify_phase`` (which builds the finding fragment) ->
    ``repair_package_finding`` -> ``barrier_repair_round`` (which builds the
    ``--reason`` payload), with the process helper ``_capture_stdout``
    patched out exactly as in ``test_runner_package_phases``, so no packages
    subprocess runs. The captured ``barrier`` argv is then fed through the
    real packages parser into ``command_barrier``/``assist_barrier`` with
    ``_question_modules`` faked to capture the question text. This exercises
    both construction sites (finding fragment and repair-limit sentence)
    without prescribing which one the fix localizes.
    """

    PACKAGE_ID = "AP-1"
    REPAIR_ROUNDS = 2

    def _runner_barrier_argv(self, lang, finding_kind, *, empty_state=False):
        """Run the verify phase up to the repair limit; capture barrier argv."""
        case_dir = Path(tempfile.mkdtemp(
            prefix="runner-barrier-", dir=str(self.root)))
        bin_dir = case_dir / "bin"
        bin_dir.mkdir(parents=True)
        state_dir = case_dir / "state"
        state_dir.mkdir()
        runtime_dir = case_dir / "runtime"
        runtime_dir.mkdir()
        project_dir = case_dir / "proj"
        project_dir.mkdir()
        config = support.runner_config(
            vibe_runner,
            project=str(project_dir),
            runtime=str(runtime_dir),
            bin_dir=str(bin_dir),
            packages_py=str(bin_dir / "vibe_packages.py"),
            name="proj",
            state_dir=str(state_dir),
            log=str(case_dir / "run.log"),
            gate_override="ask",
            repair_max_rounds=self.REPAIR_ROUNDS,
        )
        state = support.runner_state(
            vibe_runner,
            package_id=self.PACKAGE_ID,
            worktree=str(project_dir),
            repair_rounds=self.REPAIR_ROUNDS,
        )
        summary = support.runner_summary(vibe_runner)
        captured = []

        def fake_capture_stdout(cfg, argv, cwd=None, env=None):
            captured.append([str(part) for part in argv])
            return 0, json.dumps({"action": "abort"})

        if finding_kind == "package-tests":
            tests_result = vibe_runner.CommandResult(1, "kaputt")
            gate_result = vibe_runner.CommandResult(0, "")
        else:
            tests_result = vibe_runner.CommandResult(0, "")
            gate_result = vibe_runner.CommandResult(1, "Schranke rot")
        language_context = (
            _state_only(state_dir) if empty_state
            else _backend_language(lang, state_dir))
        with language_context, \
            mock.patch.dict(
                os.environ, {"VIBE_BARRIER_QUESTION_TIMEOUT": "60"}), \
            mock.patch.object(
                vibe_runner, "guard_transported_files",
                lambda *args, **kwargs: vibe_runner.GuardResult(ok=True)), \
            mock.patch.object(
                vibe_runner, "run_package_tests",
                lambda *args, **kwargs: tests_result), \
            mock.patch.object(
                vibe_runner, "gate_ok",
                lambda *args, **kwargs: gate_result), \
            mock.patch.object(
                vibe_runner, "_capture_stdout", fake_capture_stdout), \
            mock.patch.object(
                vibe_runner, "_write_raw", lambda *args, **kwargs: None):
            vibe_runner._package_verify_phase(config, state, summary)
        self.assertTrue(captured, "runner never invoked the barrier CLI")
        argv = captured[0]
        self.assertIn("barrier", argv, "no barrier call captured: %r" % (argv,))
        return argv, state_dir

    def _barrier_question_text(self, lang, argv, state_dir, *, empty_state=False):
        """Feed the captured runner argv through the real barrier CLI path."""
        tail = argv[argv.index("barrier") + 1:]
        args = vibe_packages.build_parser().parse_args(["barrier"] + tail)
        created = {}
        error_type = type("AutonomousActiveError", (Exception,), {})

        def fake_create(runtime, project=None, agent=None, text=None,
                        options=None, free_text=None, **kwargs):
            created["text"] = text
            created["options"] = options
            return "q-barrier-test"

        def fake_wait_for(*args, **kwargs):
            return "timeout", {}

        fake_questions = types.SimpleNamespace(
            AutonomousActiveError=error_type,
            create=fake_create,
            wait_for=fake_wait_for)
        fake_autonomous = types.SimpleNamespace(
            is_enabled=lambda *args, **kwargs: False)
        language_context = (
            _state_only(state_dir) if empty_state
            else _backend_language(lang, state_dir))
        out = io.StringIO()
        with language_context, \
            mock.patch.object(
                vibe_packages, "_question_modules",
                return_value=(fake_questions, fake_autonomous)), \
            contextlib.redirect_stdout(out), \
            contextlib.redirect_stderr(io.StringIO()):
            vibe_packages.command_barrier(args)
        text = created.get("text") or ""
        self.assertTrue(
            str(text).strip(),
            "no barrier question text was created; stdout=%r" % out.getvalue())
        return text

    def _assert_reason_line(self, lang, finding_kind, text):
        """The reason line keeps package, rounds and the finding kind."""
        concepts = {
            ("package-tests", "en"): r"package\s+tests?",
            ("package-tests", "de"): r"Pakettests?",
            ("gate", "en"): r"gate",
            ("gate", "de"): r"Abschlussschranke|Schranke",
        }
        repair_concepts = {
            "en": r"repair|limit",
            "de": r"Reparaturlimit|Runden",
        }
        lines = [
            line for line in text.splitlines()
            if self.PACKAGE_ID in line
            and str(self.REPAIR_ROUNDS) in line
        ]
        self.assertTrue(
            lines,
            "no reason line naming package and rounds in: %r" % (text,))
        line = lines[0]
        self.assertRegex(line, "(?i)" + concepts[(finding_kind, lang)])
        self.assertRegex(line, repair_concepts[lang])

    def test_runner_barrier_question_body_follows_the_ui_language(self):
        """Precondition: the runner reaches the repair limit for a package
        whose package tests are not green (resp. whose completion gate is
        not met), with the UI language configured ``en`` resp. ``de``.
        Action: run the real verify phase into ``barrier_repair_round``
        (capturing its ``barrier`` argv), then feed that argv through the
        packages ``barrier`` CLI and capture the question text.
        Expected after the fix: the whole body -- intro, reason line with
        the finding fragment, explanation -- is free of foreign markers in
        both languages, and the reason line still names the package, the
        repair rounds and the finding kind; ``de`` keeps working unchanged.
        Failure today: the runner-supplied sentence (repair limit plus the
        hardcoded German finding fragment) is embedded verbatim after
        ``Reason:``, so the English body mixes German into English text.
        """
        for finding_kind in ("package-tests", "gate"):
            for lang in LANGS:
                with self.subTest(finding=finding_kind, lang=lang):
                    argv, state_dir = self._runner_barrier_argv(
                        lang, finding_kind)
                    text = self._barrier_question_text(lang, argv, state_dir)
                    self.assert_language(
                        lang,
                        "runner barrier question body (%s)" % finding_kind,
                        text)
                    self._assert_reason_line(lang, finding_kind, text)

    def test_runner_barrier_question_uses_the_english_default_without_ui_language(self):
        """Precondition: the run's state directory carries no ``ui.json``
        language (fresh installation; the dashboard shows English).
        Action: as above with a package-tests finding, but without any
        configured UI language at either seam (runner state directory and
        packages state resolution).
        Expected after the fix: an entirely English barrier question body
        following ``vibe_ui_config.DEFAULT_LANGUAGE``.
        Failure today: the German runner sentence leaks into the English
        body exactly as in the configured-``en`` case.
        """
        argv, state_dir = self._runner_barrier_argv(
            "en", "package-tests", empty_state=True)
        text = self._barrier_question_text(
            "en", argv, state_dir, empty_state=True)
        self.assert_language(
            "en", "runner barrier question without configured UI language",
            text)
        self._assert_reason_line("en", "package-tests", text)

    def test_free_form_barrier_reason_from_other_callers_stays_verbatim(self):
        """Precondition: a direct packages caller passes its own free-form
        ``--reason`` text (not produced by the runner).
        Action: build the barrier text directly in both languages.
        Expected: the free-form reason appears verbatim in the body in both
        languages -- the fix localizes the runner-supplied reason (or a
        structured code for it), it must not rewrite or drop unknown
        caller text. The caller's wording is the caller's responsibility,
        so no detector assertion is made on the German body here.
        Failure: the reason is mangled, dropped or replaced.
        """
        reason = "Manual note 42 from a direct CLI caller."
        for lang in LANGS:
            with self.subTest(lang=lang):
                with _backend_language(lang, self.state_dirs[lang]):
                    text = _call(
                        vibe_packages._barrier_text, lang, "proj",
                        self.PACKAGE_ID, reason)
                self.assertIn(reason, text)
                if lang == "en":
                    self.assert_language(
                        lang, "barrier body with free-form reason", text)


# ---------------------------------------------------------------------------
# Toasts: backend success/error messages rendered via bt()
# ---------------------------------------------------------------------------

class ToastLanguageTest(UiLanguageConsistencyBase):
    """Toast messages from the web handlers follow the UI language."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        # _post_run resolves "proj" via vibe.ppath under the workspace
        # root; provide a real project directory there.
        (cls.root / "proj" / ".vibe").mkdir(parents=True, exist_ok=True)
        cls.messages_by_lang = {
            lang: cls._handler_messages(lang) for lang in LANGS
        }
        cls.messages_by_lang["en"]["sandbox_check"] = cls._sandbox_check("en")
        cls.messages_by_lang["de"]["sandbox_check"] = cls._sandbox_check("de")
        cls.messages_by_lang["en"]["verify_bg"] = cls._verify_bg("en")
        cls.messages_by_lang["de"]["verify_bg"] = cls._verify_bg("de")

    @classmethod
    def _handler_messages(cls, lang):
        option_text = _option_values("ASSIST_OPTIONS")[lang][0]
        handler = vibe_web.H
        with _backend_language(lang, cls.state_dirs[lang],
                               workspace=cls.root):
            with mock.patch.object(
                    vibe_web.vibe_demo, "is_demo_project",
                    return_value=False), \
                mock.patch.object(
                    vibe_web.vibe, "projects", return_value=["proj"],
                    create=True), \
                mock.patch.object(
                    vibe_web.vibe, "sandbox_set",
                    lambda name, enabled: {"enabled": bool(enabled)},
                    create=True), \
                mock.patch.object(
                    vibe_web.vibe, "sandbox_tools", return_value={},
                    create=True), \
                mock.patch.object(
                    vibe_web.vibe, "verify_command", return_value="",
                    create=True), \
                mock.patch.object(
                    vibe_web.vibe_questions, "answer",
                    return_value={"option_text": option_text, "text": ""}), \
                mock.patch.object(
                    vibe_web.vibe_questions, "open_questions",
                    return_value=[]):
                messages = {}
                messages["sandbox_off"] = handler._post_sandbox(
                    object(), {"name": "proj", "action": "off",
                                 "lang": lang})[1]
                messages["sandbox_on"] = handler._post_sandbox(
                    object(), {"name": "proj", "action": "on",
                                "lang": lang})[1]
                messages["sandbox_tools"] = handler._post_sandbox(
                    object(), {"name": "proj", "action": "tools",
                                 "tools": "git", "lang": lang})[1]
                messages["answer_saved"] = handler._post_questions(
                    object(), {"action": "answer", "id": "q1", "option": 0,
                                 "lang": lang})[1]
                messages["run_not_configured"] = handler._post_run(
                    object(), {"name": "proj", "lang": lang})[1]
        return messages

    @classmethod
    def _sandbox_check(cls, lang):
        with _backend_language(lang, cls.state_dirs[lang]):
            checked = _call(vibe_sandbox.check, lang, str(cls.guide_project))
        return checked["message"]

    @classmethod
    def _verify_bg(cls, lang):
        fake_vibe = types.SimpleNamespace(
            verify_argv=lambda name, mode: [])
        with _backend_language(lang, cls.state_dirs[lang]):
            _ok, message = _call(
                vibe_services.verify_bg, lang, fake_vibe, "proj", "package")
        return message

    def test_toast_messages_render_in_the_ui_language(self):
        """Precondition: real _post_* handler results (sandbox, questions,
        run) plus the sandbox check and verify-background messages.
        Action: render each message through bt() as the frontend toast path
        (``nvpPost``/question card) does, in both languages.
        Expected: no foreign markers -- in particular no mixed toast such
        as \"Antwort saved: Erneut prüfen\" and no German sandbox or
        verify-configuration text in English mode.
        Failure: a toast surfaces in the other language.
        """
        expected = {
            "answer_saved", "sandbox_off", "sandbox_on", "sandbox_tools",
            "sandbox_check", "run_not_configured", "verify_bg",
        }
        self.assertEqual(expected, set(self.messages_by_lang["en"]))
        for lang in LANGS:
            for name, message in self.messages_by_lang[lang].items():
                with self.subTest(lang=lang, toast=name):
                    self.assertTrue(str(message).strip(), name)
                rendered = _bt(lang, message)
                self.assert_language(lang, "toast %s" % name, rendered)


# ---------------------------------------------------------------------------
# Chat answers: _post_questions without lang + chatAnswerQuestion payload
# ---------------------------------------------------------------------------

class ChatAnswerLanguageTest(UiLanguageConsistencyBase):
    """The question-answer message follows the configured UI language.

    Seam: ``vibe_web.H._post_questions`` with ``vibe_questions.answer``
    and ``open_questions`` patched out (as in ``ToastLanguageTest``), but
    -- unlike the toast test -- the body carries no ``lang`` unless the
    case says so. The handler must then resolve the configured UI
    language itself (``ui.json`` language, else
    ``vibe_ui_config.DEFAULT_LANGUAGE``) instead of defaulting to
    German; an explicit ``lang`` in the body still wins over the
    configuration. The language is offered through every established
    channel (``_backend_language``/``_state_only``), exactly as a
    configured installation offers it. The frontend half is covered by
    a source-level contract on ``chatAnswerQuestion`` in
    ``nova-chat.js`` -- the honest unit-level proxy for the JS payload,
    tolerant of formatting.
    """

    OPTION_TEXT = "Erneut prüfen"
    MESSAGE_PREFIX = {
        "en": "Answer saved:",
        "de": "Antwort gespeichert:",
    }

    def _answer_message(self, language_context, body):
        payload = {"action": "answer", "id": "q1", "option": 0}
        payload.update(body)
        with language_context, \
            mock.patch.object(
                vibe_web.vibe_questions, "answer",
                return_value={"option_text": self.OPTION_TEXT, "text": ""}), \
            mock.patch.object(
                vibe_web.vibe_questions, "open_questions", return_value=[]):
            ok, message, _extra = vibe_web.H._post_questions(
                object(), payload)
        self.assertTrue(ok, message)
        return message

    def _assert_answer_message(self, lang, message):
        prefix = self.MESSAGE_PREFIX[lang]
        self.assertTrue(
            str(message).startswith(prefix),
            "expected a %s answer message starting with %r, got %r"
            % (lang, prefix, message))
        self.assert_language(
            lang, "chat answer message without explicit lang", message)

    def test_answer_message_without_lang_follows_the_configured_ui_language(self):
        """Precondition: ``ui.json`` language ``en`` resp. ``de`` (offered
        through every established backend channel). Action:
        ``_post_questions`` for an answer *without* a ``lang`` key.
        Expected: the ``Answer saved: ...`` message under ``en`` and the
        ``Antwort gespeichert: ...`` message under ``de``. Failure today:
        the missing ``lang`` defaults to German, so the English
        configuration still gets the German message.
        """
        for lang in LANGS:
            with self.subTest(lang=lang):
                message = self._answer_message(
                    _backend_language(lang, self.state_dirs[lang]), {})
                self._assert_answer_message(lang, message)

    def test_answer_message_without_lang_or_ui_language_uses_the_default(self):
        """Precondition: a state directory without any ``ui.json``
        language (no file at all; no environment/UI_DATA language
        offered) and ``vibe_ui_config.DEFAULT_LANGUAGE`` is ``en``.
        Action: ``_post_questions`` for an answer without a ``lang`` key.
        Expected: the message follows ``DEFAULT_LANGUAGE`` (English).
        Failure today: the hardcoded German fallback renders German
        under the English dashboard default.
        """
        self.assertEqual("en", vibe_ui_config.DEFAULT_LANGUAGE)
        state_dir = self.root / "state-chat-answer-default"
        state_dir.mkdir(parents=True, exist_ok=True)
        self.assertFalse(
            (state_dir / "ui.json").exists(),
            "precondition: no ui.json language configured")
        message = self._answer_message(_state_only(state_dir), {})
        self._assert_answer_message(
            vibe_ui_config.DEFAULT_LANGUAGE, message)

    def test_explicit_lang_wins_over_the_configured_ui_language(self):
        """Precondition: ``ui.json`` language opposite to the body's
        ``lang`` (``en`` config with ``de`` body and vice versa).
        Action: ``_post_questions`` with an explicit ``lang``. Expected:
        the explicit ``lang`` wins in both directions (control case:
        resolving the configured language must not override a caller
        that already stated its language). Failure: the configured
        language overrides the body ``lang``.
        """
        for configured, explicit in (("en", "de"), ("de", "en")):
            with self.subTest(configured=configured, explicit=explicit):
                message = self._answer_message(
                    _backend_language(
                        configured, self.state_dirs[configured]),
                    {"lang": explicit})
                self._assert_answer_message(explicit, message)

    def test_chat_answer_question_sends_lang_with_the_answer_post(self):
        """Precondition: ``chatAnswerQuestion`` in ``nova-chat.js``
        builds the body of its ``POST /api/questions`` request.
        Action: extract that function and look for ``lang`` in the
        answer body construction before the ``api(...)`` call (object
        key, ``body.lang``/``body['lang']`` assignment or shorthand --
        formatting is not prescribed), mirroring ``nova-widgets.js``.
        Expected: ``lang`` is sent with the answer. Failure today: the
        chat card posts without ``lang``, so the handler cannot know
        the UI language from the request and falls back to German.
        """
        text = CHAT_JS.read_text(encoding="utf-8")
        start = text.find("function chatAnswerQuestion")
        self.assertGreaterEqual(
            start, 0, "chatAnswerQuestion not found in nova-chat.js")
        tail = text[start:]
        end = tail.find("\nfunction ", 1)
        source = tail[:end] if end > 0 else tail
        api_at = source.find("/api/questions")
        self.assertGreater(
            api_at, 0,
            "chatAnswerQuestion does not post to /api/questions: %r"
            % (source[:200],))
        then_at = source.find(".then", api_at)
        construction = source[:then_at] if then_at > api_at else source
        self.assertIn("body", construction)
        lang_pattern = (
            r"(?:\blang\s*:|['\"]lang['\"]\s*:|\.\s*lang\s*="
            r"|\[\s*['\"]lang['\"]\s*\]\s*=|\{\s*[^}]*\blang\s*[,}])")
        self.assertRegex(
            construction, lang_pattern,
            "chatAnswerQuestion must include lang in its answer payload "
            "(mirroring nova-widgets.js); body construction is: %r"
            % (construction,))


# ---------------------------------------------------------------------------
# Sandbox project settings: concatenated tr() key + status line
# ---------------------------------------------------------------------------

class SandboxSettingsLanguageTest(UiLanguageConsistencyBase):
    """The sandbox section of the project settings follows the UI language."""

    SANDBOX_PARAMS = {"dirs": "/tmp/example", "tools": "git"}

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        text = PROJECT_DETAIL_JS.read_text(encoding="utf-8")
        marker = text.find("function nvpSandboxSection")
        if marker < 0:
            raise AssertionError("nvpSandboxSection not found")
        # Function body up to the next top-level function/comment block.
        tail = text[marker:]
        end = tail.find("\nfunction ", 1)
        cls.section = tail[:end] if end > 0 else tail
        cls.keys = cls._sandbox_tr_keys(cls.section)
        if len(cls.keys) <= 3:
            raise AssertionError(
                "no tr() keys in sandbox section: " + repr(cls.keys))

    @staticmethod
    def _sandbox_tr_keys(section):
        """Keys of every literal/concatenated ``tr(...)`` call in the section.

        A concatenated argument (``tr('...: ' + 'Lesen ...')``) yields the
        concatenated key exactly as the browser builds it -- the shape the
        literal-key collector in test_i18n_coverage cannot see.
        """
        keys = []
        for match in re.finditer(r"\btr\s*\(", section):
            args = _call_arguments(section, match.end() - 1)
            if not args:
                continue
            first = args[0]
            literals = re.findall(
                r"""(['"])((?:\\.|(?!\1).)*)\1""", first, re.DOTALL)
            remainder = re.sub(
                r"""(['"])((?:\\.|(?!\1).)*)\1""", "", first, flags=re.DOTALL)
            if re.sub(r"[\s+()]", "", remainder):
                continue  # dynamic argument; not a static sandbox text
            key = "".join(literal[1] for literal in literals)
            if key.strip():
                keys.append(key)
        return keys

    def test_sandbox_section_texts_render_in_the_ui_language(self):
        """Precondition: every static tr() text of nvpSandboxSection,
        including the concatenated description sentence.
        Action: resolve each key through tr() semantics with sample values
        for the {{dirs}}/{{tools}} placeholders, in both languages.
        Expected: the description and bullets carry no foreign markers.
        Failure: the German description sentence surfaces in English mode.
        """
        description = [key for key in self.keys
                       if key.startswith("Die Sandbox grenzt")]
        self.assertTrue(
            description,
            "concatenated sandbox description not found in the section: "
            + repr(self.keys))
        for lang in LANGS:
            for key in self.keys:
                rendered = _tr(lang, key, self.SANDBOX_PARAMS)
                self.assert_language(
                    lang, "sandbox settings %r" % key[:40], rendered)

    def test_sandbox_status_line_renders_in_the_ui_language(self):
        """Precondition: the status line keys of the sandbox section.
        Action: compose ``<Sandbox-Status>: <aktiv|inaktiv>`` through tr()
        for both states, in both languages.
        Expected: clean status lines such as \"Sandbox status: active\"
        and \"Sandbox-Status: aktiv\". Failure: a mixed-language status.
        """
        for lang in LANGS:
            for state_key in ("aktiv", "inaktiv"):
                rendered = "%s: %s" % (
                    _tr(lang, "Sandbox-Status"), _tr(lang, state_key))
                self.assert_language(
                    lang, "sandbox status (%s)" % state_key, rendered)


# ---------------------------------------------------------------------------
# Project guide: titles (both frontends), question/help, optional suffix
# ---------------------------------------------------------------------------

class ProjectGuideLanguageTest(UiLanguageConsistencyBase):
    """Guide step titles, questions and help texts follow the UI language."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.steps_by_lang = cls.guide_steps_by_lang()
        cls.status_text = PROJECT_STATUS_JS.read_text(encoding="utf-8")
        cls.setup_text = SETUP_JS.read_text(encoding="utf-8")

    def _field_wrapped(self, source, field):
        return re.search(
            r"\b(?:bt|tr)\s*\([^)]*?\bstep\.%s\b" % field, source) is not None

    def test_guide_steps_are_collected_for_both_languages(self):
        """Precondition: guide state of a fresh project.
        Action: collect the eight steps per language from the backend.
        Expected: a non-empty step list with title/question/help each, so
        the following checks cannot pass vacuously.
        """
        for lang in LANGS:
            steps = self.steps_by_lang[lang]
            self.assertEqual(8, len(steps), lang)
            for step in steps:
                for field in ("title", "question", "help"):
                    self.assertTrue(
                        str(step.get(field, "")).strip(),
                        "%s step %r has no %s" % (lang, step.get("id"), field))

    def test_guide_titles_render_in_the_ui_language_in_both_frontends(self):
        """Precondition: backend step titles (title field of guide state).
        Action: render titles as the two frontends do -- project assistant
        (``nvpGuideTitle``: Produktziel -> ``tr('Projektziel')``, else
        ``tr(raw)``, plus the ``(optional)`` suffix for optional steps in
        heading and nav button) and setup guide (``projectGuideTitle``:
        ``tr(raw)`` plus ``{{title}} (optional)`` for optional steps) --
        in both languages. Expected: no foreign markers; the optional
        steps carry the ``(optional)`` suffix in both renderings, the
        required steps in neither.
        Failure: German titles (or the English \"Decisions Locked\") leak
        into the other language's guide, or an optional step reads like a
        required one.
        """
        self.assertIn("tr(raw)", self.status_text)
        self.assertIn("tr(raw)", self.setup_text)
        for lang in LANGS:
            steps = self.steps_by_lang[lang]
            backend_localized = (
                [s.get("title") for s in self.steps_by_lang["en"]]
                != [s.get("title") for s in self.steps_by_lang["de"]])
            for step in steps:
                raw = str(step.get("title", ""))
                # Project assistant (nova-project-status.js).
                if backend_localized:
                    assistant_title = raw
                elif raw == "Produktziel":
                    assistant_title = _tr(lang, "Projektziel")
                else:
                    assistant_title = _tr(lang, raw)
                if step.get("required") is False:
                    assistant_title = "%s (optional)" % assistant_title
                    self.assertIn("(optional)", assistant_title)
                else:
                    self.assertNotIn("(optional)", assistant_title)
                self.assert_language(
                    lang, "guide title (assistant) %s" % step.get("id"),
                    assistant_title)
                # Setup guide (nova-setup.js), incl. the optional suffix.
                setup_title = raw if backend_localized else _tr(lang, raw)
                if step.get("required") is False:
                    setup_title = _tr(
                        lang, "{{title}} (optional)",
                        {"title": setup_title})
                    self.assertIn("(optional)", setup_title)
                self.assert_language(
                    lang, "guide title (setup) %s" % step.get("id"),
                    setup_title)

    def test_guide_questions_and_help_render_in_the_ui_language(self):
        """Precondition: backend question/help texts of the guide steps.
        Action: render them as both frontends do -- verbatim today
        (``String(step.question)``), or through bt()/tr() resp. verbatim
        language-specific backend text when a field is wrapped/localized.
        Expected: no foreign markers in either frontend/language.
        Failure: German guide questions in English mode (or vice versa).
        """
        frontends = (
            ("assistant", self.status_text),
            ("setup", self.setup_text),
        )
        localized = (
            [(s.get("question"), s.get("help"))
             for s in self.steps_by_lang["en"]]
            != [(s.get("question"), s.get("help"))
                for s in self.steps_by_lang["de"]])
        for _name, source in frontends:
            for field in ("question", "help"):
                with self.subTest(frontend=_name, field=field):
                    self.assertTrue(
                        self._field_wrapped(source, field) or localized,
                        "%s renders step.%s verbatim and the backend does "
                        "not localize it" % (_name, field))
        for lang in LANGS:
            for step in self.steps_by_lang[lang]:
                for field in ("question", "help"):
                    raw = str(step.get(field, ""))
                    for frontend_name, source in frontends:
                        mode = _wrapper_mode(
                            source, r"step\.%s\b" % field)
                        rendered = _effective(
                            lang,
                            {l: str(s.get(field, "")) for l, steps
                             in self.steps_by_lang.items()
                             for s in steps if s.get("id") == step.get("id")},
                            raw, wrapped=mode is not None,
                            mode=mode or "bt") \
                            if not localized else raw
                        self.assert_language(
                            lang,
                            "guide %s (%s) %s"
                            % (field, frontend_name, step.get("id")),
                            rendered)


# ---------------------------------------------------------------------------
# GH-412: backend toast messages (session limit, teams) follow ui_language()
# ---------------------------------------------------------------------------

class SessionLimitAndTeamMessagesLanguageTest(UiLanguageConsistencyBase):
    """Web-handler backend messages are localized in the backend itself.

    Seam: ``vibe_web._sessions_set`` called directly and the
    ``_post_teams``/``_post_ticket`` handlers with their domain calls
    patched out (mirroring ``ToastLanguageTest``), each under a configured
    UI language. The rendered toast goes through ``bt()`` in the frontend,
    so both the raw backend text and its ``bt()`` rendering are asserted:
    the raw text must already follow the UI language (the ``NEWS_PHRASES``
    fragment substitution must not be what makes the toast readable --
    it produced mixed texts such as "Session-Limit für Projekt 'demo'
    auf 5 set"), and ``bt()`` must pass the localized text through
    unchanged in both modes.
    """

    def _session_messages_by_lang(self):
        result = {}
        for lang in LANGS:
            with _backend_language(lang, self.state_dirs[lang]), \
                mock.patch.object(
                    vibe_web.vibe, "ppath",
                    return_value=str(self.root / "demo"), create=True):
                result[lang] = {
                    "global": vibe_web._sessions_set("limit", 5)["message"],
                    "project": vibe_web._sessions_set(
                        "limit", 5, "demo")["message"],
                    "invalid": vibe_web._sessions_set(
                        "limit", 0, "demo")["message"],
                    "unknown": vibe_web._sessions_set("bogus", 5)["message"],
                }
        return result

    def _team_messages_by_lang(self):
        stub = types.SimpleNamespace(
            _send=lambda code, body: (code, body))
        result = {}
        for lang in LANGS:
            with _backend_language(lang, self.state_dirs[lang]), \
                mock.patch.object(
                    vibe_web.vibe_agents, "agents_all",
                    return_value=[{"name": "agent-one", "scope": "global"}]), \
                mock.patch.object(
                    vibe_web.vibe_agents, "vibe_agent_name",
                    return_value="vibe-agent"), \
                mock.patch.object(
                    vibe_web.vibe_agents, "vibe_agent_status",
                    return_value={"model": "test-model"}), \
                mock.patch.object(
                    vibe_web.vibe_teams, "create_team",
                    return_value={"name": "demo-team"}), \
                mock.patch.object(
                    vibe_web.vibe_teams, "save_team",
                    return_value={"name": "demo-team"}), \
                mock.patch.object(
                    vibe_web.vibe_teams, "delete_team", return_value=None), \
                mock.patch.object(
                    vibe_web.vibe_services, "teams_info", return_value={}):
                result[lang] = {
                    "created": vibe_web.H._post_teams(
                        stub, {"action": "create", "name": "demo-team"}
                    )[1]["message"],
                    "saved": vibe_web.H._post_teams(
                        stub, {"action": "save", "team": {"name": "demo-team"}}
                    )[1]["message"],
                    "deleted": vibe_web.H._post_teams(
                        stub, {"action": "delete", "name": "demo-team"}
                    )[1]["message"],
                    "unknown": vibe_web.H._post_teams(
                        stub, {"action": "bogus", "name": "demo-team"}
                    )[1]["message"],
                }
        return result

    def _ticket_team_message_by_lang(self):
        stub = types.SimpleNamespace(
            _send=lambda code, body: (code, body))
        result = {}
        for lang in LANGS:
            with _backend_language(lang, self.state_dirs[lang]), \
                mock.patch.object(
                    vibe_web.vibe_demo, "is_demo_project", return_value=False), \
                mock.patch.object(vibe_web, "known", lambda name: name), \
                mock.patch.object(
                    vibe_web.vibe_agents, "project_team_settings",
                    return_value={"per_workpackage": True}), \
                mock.patch.object(
                    vibe_web, "team_names", return_value=["demo-team"]), \
                mock.patch.object(
                    vibe_web.vibe, "ticket_update",
                    return_value=None, create=True), \
                mock.patch.object(
                    vibe_web.vibe_services, "project_team_info",
                    return_value={}):
                result[lang] = vibe_web.H._post_ticket(
                    stub,
                    {"action": "team", "name": "proj",
                     "team": "demo-team", "id": "AP-1"})[1]["message"]
        return result

    def _assert_backend_and_bt_clean(self, by_lang, surface):
        for lang in LANGS:
            raw = str(by_lang[lang] or "")
            self.assertTrue(raw.strip(), "%s (%s) is empty" % (surface, lang))
            self.assert_language(lang, surface + " backend text", raw)
            rendered = _bt(lang, raw)
            self.assertEqual(
                raw, rendered,
                "%s: bt() must pass the localized backend text through "
                "unchanged in %s mode: %r -> %r" % (surface, lang, raw, rendered))
        self.assertNotEqual(
            by_lang["en"], by_lang["de"],
            "%s is identical in both languages (backend not localized): %r"
            % (surface, by_lang["en"]))

    def test_session_limit_messages_follow_the_ui_language(self):
        """Precondition: ``_sessions_set`` under ``en``/``de`` UI language.
        Action: global and project-scoped success, invalid limit and
        unknown action. Expected: every message is entirely in the UI
        language (no "Session-Limit für Projekt 'demo' auf 5 set" mix)
        and keeps its payload (limit 5 is stored). Failure today: the
        backend always returns the German sentence and only the
        ``bt()`` fragments ``gesetzt``->``set`` apply.
        """
        by_lang = self._session_messages_by_lang()
        for name in ("global", "project", "invalid", "unknown"):
            with self.subTest(message=name):
                self._assert_backend_and_bt_clean(
                    {lang: by_lang[lang][name] for lang in LANGS},
                    "session-limit %s message" % name)
        self.assertIn("5", by_lang["en"]["project"])
        self.assertIn("demo", by_lang["en"]["project"])

    def test_team_messages_follow_the_ui_language(self):
        """Precondition: ``_post_teams`` (create/save/delete and an
        unknown action) under ``en``/``de`` UI language with the team
        domain patched out. Action: read the handler ``message`` fields.
        Expected: the success messages name the team and every message
        (including the unknown-action error) is entirely in the UI
        language, with ``bt()`` passing it through unchanged. Failure:
        "Team 'demo-team' gespeichert/angelegt/gelöscht" -- or a German
        unknown-action text -- is returned verbatim in English mode.
        """
        by_lang = self._team_messages_by_lang()
        for name in ("created", "saved", "deleted", "unknown"):
            with self.subTest(message=name):
                self._assert_backend_and_bt_clean(
                    {lang: by_lang[lang][name] for lang in LANGS},
                    "team %s message" % name)
                if name != "unknown":
                    self.assertIn("demo-team", by_lang["en"][name])

    def test_ticket_team_message_follows_the_ui_language(self):
        """Precondition: ``_post_ticket`` with ``action: team`` under
        ``en``/``de`` UI language, domain calls patched out. Action:
        read the success ``message``. Expected: "AP-1: Team saved" resp.
        the German text, entirely in the UI language. Failure today:
        "AP-1: Team gespeichert" in English mode.
        """
        by_lang = self._ticket_team_message_by_lang()
        self._assert_backend_and_bt_clean(by_lang, "ticket-team message")

    def test_cli_vibe_agent_missing_message_stays_german(self):
        """Precondition: UI language ``en`` configured, but the pure CLI
        path (``vibe_cli._resolve_run_agent``) reaches the missing-vibe-agent
        exit. Action: call it with no agent available. Expected: the CLI
        text stays German (localization happens at the web boundary, not
        in CLI output) and stays detectable through the stable
        ``is_vibe_agent_missing_message`` prefix check the web layer maps
        to the ``vibe_agent_missing`` error code. Failure: English CLI
        text or a message the web mapping no longer recognizes.
        """
        with _backend_language("en", self.state_dirs["en"]), \
            mock.patch.object(
                vibe_cli, "vibe_agent_status",
                return_value={"name": "", "configured": False}), \
            mock.patch.object(vibe_cli, "default_agent", return_value=None):
            with self.assertRaises(SystemExit) as caught:
                vibe_cli._resolve_run_agent("proj", None, {}, io.StringIO())
        message = str(caught.exception.code or "")
        self.assert_language(
            "de", "CLI vibe-agent-missing message", message)
        self.assertTrue(
            vibe_cli.is_vibe_agent_missing_message(message),
            "CLI message lost its stable detection prefix: %r" % message)


# ---------------------------------------------------------------------------
# GH-412: persisted notifications (bell) retranslate after a language switch
# ---------------------------------------------------------------------------

def _function_source(text, marker):
    """Source slice of the function starting at ``marker`` (next function)."""
    start = text.find(marker)
    if start < 0:
        return ""
    tail = text[start:]
    end = tail.find("\nfunction ", 1)
    return tail[:end] if end > 0 else tail


def _explicit_key_persisted_call(js_text):
    """True when a persistent notification call passes an explicit ``key``.

    ``NV.notify`` is always persistent; ``toast`` is persistent only with
    ``persist: true``. Calls are split with the existing JS argument parser so
    nested parentheses/braces in the message remain intact.
    """
    for pattern, needs_persist in ((r"\bNV\.notify\s*\(", False),
                                   (r"\btoast\s*\(", True)):
        for match in re.finditer(pattern, js_text):
            args = _call_arguments(js_text, match.end() - 1)
            options = args[1:] if len(args) > 1 else []
            if not any(re.search(r"\bkey\s*:", arg) for arg in options):
                continue
            if not needs_persist or any(
                    re.search(r"\bpersist\s*:\s*true\b", arg)
                    for arg in options):
                return True
    return False


class PersistedNotificationLanguageTest(UiLanguageConsistencyBase):
    """A stored bell entry follows a later language switch.

    The persistent channel (``NV.notify`` or ``toast`` with ``persist:true``)
    stores an i18n source key alongside the rendered text so the bell can
    re-translate the entry when the language changes later. Transient toasts
    are not stored and are therefore not simulated here. Representative key:
    ``Neue Rückfrage`` (the persistent question notification, kind
    ``question``), registered in both language dictionaries.

    Expected behaviour: the notification carries its i18n source (the boxed
    ``tr()`` key or an explicit key option) through storage, and the bell
    renders it through ``tr()``/``bt()`` -- the entry is neither lost nor left
    in the creating session's language. The check simulates exactly that
    production path (stored value -> bell rendering) from the JS sources, as
    the other classes in this module simulate ``bt()``/``tr()``.
    """

    KEY = "Neue Rückfrage"

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        base_text = (WEB / "nova-core-base.js").read_text(encoding="utf-8")
        cls.toast_source = _function_source(base_text, "function toast(")
        cls.persist_source = _function_source(
            base_text, "function persistNotification(")
        cls.notify_source = _function_source(base_text, "NV.notify =")
        cls.read_source = _function_source(
            base_text, "function readNotifications(")
        cls.bell_source = _function_source(
            (WEB / "nova-core-shell.js").read_text(encoding="utf-8"),
            "function renderBell(")
        cls.bell_mode = cls._detect_bell_mode()
        all_web = "\n".join(
            path.read_text(encoding="utf-8") for path in sorted(WEB.glob("*.js")))
        cls.key_preserved = cls._detect_key_preserved(all_web)

    @classmethod
    def _detect_key_preserved(cls, all_web):
        """True when the persistent notification path stores the i18n source
        key, not only the rendered text: either the boxed ``__i18n`` key
        survives ``toast``/``persistNotification``/``NV.notify``, or a
        persistent call site passes an explicit ``key`` option -- and
        ``readNotifications`` carries a key field back out of storage."""
        explicit_key = _explicit_key_persisted_call(all_web)
        boxed_key = any(
            "__i18n" in source
            for source in (cls.toast_source, cls.persist_source,
                           cls.notify_source))
        read_carries_key = re.search(r"\bkey\s*:", cls.read_source) is not None
        # Also acceptable: the source key is stored in the text field
        # itself and the bell translates ``entry.text`` -- then the
        # stored value is the key, not the rendered text.
        bell_translates_text = cls.bell_mode == "tr"
        return bool(
            (explicit_key or boxed_key)
            and (read_carries_key or bell_translates_text))

    @classmethod
    def _detect_bell_mode(cls):
        """``tr``/``bt`` when ``renderBell`` translates the stored entry,
        else ``None`` (verbatim ``entry.text``)."""
        if re.search(
                r"\b(?:tr|setTx|setAttrTx\w*)\s*\([^)]*?\bentry\.(?:text|key)\b",
                cls.bell_source):
            return "tr"
        if re.search(
                r"\bbt\s*\([^)]*?\bentry\.(?:text|key)\b", cls.bell_source):
            return "bt"
        return None

    def _rendered_after_switch(self, created_lang, render_lang):
        """Bell text for a notification created in ``created_lang`` and
        rendered after switching to ``render_lang`` (production path:
        storage content -> bell rendering)."""
        stored = self.KEY if self.key_preserved else _tr(created_lang, self.KEY)
        if self.bell_mode == "tr":
            return _tr(render_lang, stored)
        if self.bell_mode == "bt":
            return _bt(render_lang, stored)
        return stored

    def test_persisted_notification_key_is_registered_in_both_languages(self):
        """Precondition: the dictionaries. Action: resolve the persistent
        notification key through ``tr()`` semantics in both languages.
        Expected (control case, already true today): the English text is
        "New question" and the German text is the source key.
        """
        self.assertEqual("New question", _tr("en", self.KEY))
        self.assertEqual(self.KEY, _tr("de", self.KEY))

    def test_stored_notification_renders_in_the_switched_language(self):
        """Precondition: a persistent notification created under one UI
        language (its stored form follows the production persistence path).
        Action: render the stored bell entry under the other language.
        Expected: the German text in German mode and "New question" in English
        mode -- in both switch directions. Failure today: the rendered text of
        the creating session is stored verbatim, so "New question" stays in
        the German UI (and the German text in the English UI).
        """
        for created_lang, render_lang in (("en", "de"), ("de", "en")):
            with self.subTest(created=created_lang, rendered=render_lang):
                rendered = self._rendered_after_switch(
                    created_lang, render_lang)
                self.assert_language(
                    render_lang,
                    "stored notification (%s->%s)"
                    % (created_lang, render_lang),
                    rendered)
                self.assertEqual(_tr(render_lang, self.KEY), rendered)


# ---------------------------------------------------------------------------
# GH-412: output view continue button retranslates on a live language switch
# ---------------------------------------------------------------------------

class ContinueButtonRetranslationTest(UiLanguageConsistencyBase):
    """The continue button title/hint follow a live language switch.

    ``syncContinue`` in ``nova-output.js`` assigns ``continueButton.title``
    directly; a direct property assignment carries no ``__i18n`` mark, so
    ``retranslateDOM`` never rewrites the title on a language switch (and
    the mark left over from creation describes the no-session text). The
    hint already goes through ``setTx`` and is the control case. Expected
    after the fix: the title is updated through the marked attribute path
    (``setAttrTx``/``setAttrTxVars``) or the view re-syncs on
    ``vibe:langchange``.
    """

    OUTPUT_JS = WEB / "nova-output.js"

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.text = cls.OUTPUT_JS.read_text(encoding="utf-8")
        cls.sync_source = _function_source(cls.text, "function syncContinue()")

    def test_continue_title_is_marked_for_retranslation(self):
        """Precondition: ``syncContinue`` in ``nova-output.js``. Action:
        check how the title is written. Expected: a marked attribute
        update (``setAttrTx``/``setAttrTxVars`` on ``title``) or a
        ``vibe:langchange`` listener that re-syncs the button. Failure
        today: only the direct ``continueButton.title = ...`` assignment,
        which ``retranslateDOM`` cannot rewrite.
        """
        self.assertTrue(
            self.sync_source,
            "syncContinue not found in nova-output.js")
        marked_attr = re.search(
            r"setAttrTx\w*\(\s*continueButton\s*,\s*['\"]title['\"]",
            self.sync_source) is not None
        listener_at = self.text.find("vibe:langchange")
        resync_on_switch = False
        if listener_at >= 0:
            listener_tail = self.text[listener_at:listener_at + 600]
            resync_on_switch = (
                "syncContinue" in listener_tail
                or "syncControls" in listener_tail)
        self.assertTrue(
            marked_attr or resync_on_switch,
            "continueButton.title is not marked for retranslation: a live "
            "language switch cannot update it (syncContinue writes it "
            "only via direct assignment)")

    def test_continue_hint_and_titles_render_clean_in_both_languages(self):
        """Precondition: the output module's registered texts. Action:
        render the no-session and with-session titles and both hint
        variants through ``tr()`` semantics in both languages, and check
        the hint is written through the marked ``setTx`` path (control
        case, already true). Expected: no foreign markers in either
        state/language. Failure: a missing dictionary entry would leave
        the German source (or the English text) in the other UI.
        """
        self.assertIn("setTx(continueHint", self.sync_source)
        for lang in LANGS:
            with self.subTest(lang=lang):
                no_session = _tr(
                    lang, "Keine Sitzung – Fortsetzen nicht möglich.")
                self.assert_language(
                    lang, "continue title without session", no_session)
                with_session = _tr(lang, "Sitzung") + ": ses_123"
                self.assert_language(
                    lang, "continue title with session", with_session)
                hint_with = _tr(
                    lang, "Sendet ‚weiter‘ an die laufende Sitzung")
                self.assert_language(
                    lang, "continue hint with session", hint_with)
                hint_without = _tr(
                    lang, "Ohne Sitzung kann der Lauf nicht fortgesetzt werden.")
                self.assert_language(
                    lang, "continue hint without session", hint_without)


# ---------------------------------------------------------------------------
# GH-459: diagnostics, git metadata and origin-guard errors in English mode
# ---------------------------------------------------------------------------

class DoctorDiagnosticsLanguageTest(UiLanguageConsistencyBase):
    """Real doctor/probe diagnostics and their production renderings.

    The fixture drives the real ``vibe_harness.definition`` table and the
    real ``vibe_harness.probe`` / ``vibe_cli.doctor_entries`` code; only the
    external process call and installation path lookup are replaced. This
    avoids hand-written "expected" probe messages diverging from the strings
    production actually emits.
    """

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        text = SETUP_JS.read_text(encoding="utf-8")
        cls.labels_en = _bare_table(text, "NV_DOCTOR_LABELS_EN")
        cls.labels_de = _bare_table(text, "NV_DOCTOR_LABELS_DE")
        cls.probe_cases = {
            "opencode_unknown_installed": {
                "selection": "opencode",
                "binary": "/usr/bin/opencode",
                "run": (0, "opencode-dev"),
            },
            "opencode_missing": {
                "selection": "opencode",
                "binary": None,
                "run": (127, ""),
            },
            "opencode_timeout": {
                "selection": "opencode",
                "binary": None,
                "run": (124, ""),
            },
            "opencode_error": {
                "selection": "opencode",
                "binary": None,
                "run": (1, "boom"),
            },
            "pi_missing": {
                "selection": "pi",
                "binary": None,
                "run": (127, ""),
            },
        }
        cls.entries = {}
        for case, config in cls.probe_cases.items():
            cls.entries[case] = {}
            for lang in LANGS:
                entries = cls._doctor_entries(lang, config)
                cls.entries[case][lang] = {
                    entry["key"]: entry for entry in entries
                }

    @staticmethod
    def _which(tool, *args, **kwargs):
        name = str(tool)
        if name in ("opencode", "pi", "npm"):
            return None
        return "/usr/bin/" + name

    @classmethod
    def _doctor_entries(cls, lang, config):
        root = cls.root
        fake_paths = types.SimpleNamespace(
            workspace=str(root / "ws"), state=str(cls.state_dirs[lang]),
            verify_dir=str(root / "verify"), agents_dir=str(root / "agents"),
            container="vibe-test",
            guides_data=str(REPO / "data" / "guides"),
            ui_port=None, ui_bind="127.0.0.1")

        def fake_run_command(argv, timeout, **_kwargs):
            return config["run"]

        # ``test-agent`` carries the ``vibe`` role and its file exists
        # under ``agents_dir`` (see setUpClass); ``code-reviewer`` proves
        # other roles are not checked by doctor.
        profiles = {
            "rollen": {"test-agent": "vibe", "code-reviewer": "reviewer"}}
        patchers = [
            mock.patch.object(
                vibe_cli.vibe_paths, "current", return_value=fake_paths),
            mock.patch.object(
                vibe_cli, "profiles_load", return_value=profiles),
            mock.patch.object(
                vibe_agents, "profiles_load", return_value=profiles),
            # Hermetic legacy seams (see test_setup_systemcheck): doctor
            # must not emit per-project rows from these inputs.
            mock.patch.object(
                vibe_cli, "projects", return_value=["demo", "second"]),
            mock.patch.object(
                vibe_cli, "sandbox_status", return_value={"state_bytes": 0}),
            mock.patch.object(
                vibe_cli, "models_info",
                return_value={"models": {"m": {}}, "findings": ["x"]}),
            mock.patch.object(
                vibe_cli.vibe_harness, "read_selection",
                return_value=config["selection"]),
            mock.patch.object(
                vibe_cli.vibe_harness, "binary_path",
                return_value=config["binary"]),
            mock.patch.object(
                vibe_cli.vibe_harness, "user_npm_prefix", return_value=None),
            mock.patch.object(
                vibe_cli.shutil, "disk_usage",
                lambda _path: types.SimpleNamespace(free=100 * 2**30)),
            mock.patch.object(vibe_cli.shutil, "which", cls._which),
            mock.patch.object(
                vibe_opencode, "run_command", fake_run_command),
            mock.patch.object(vibe_cli.vibe_github, "AESGCM", None),
        ]
        for patcher in patchers:
            patcher.start()
        try:
            with _backend_language(
                    lang, cls.state_dirs[lang],
                    workspace=cls.root / "ws"):
                return _call(vibe_cli.doctor_entries, lang)
        finally:
            for patcher in reversed(patchers):
                patcher.stop()

    def _render_systemcheck_label(self, lang, case, key):
        row = self.entries[case][lang][key]
        raw = str(row.get("label") or "")
        other_lang = "de" if lang == "en" else "en"
        if raw != str(self.entries[case][other_lang][key].get("label") or ""):
            return raw
        params = row.get("params") if isinstance(row.get("params"), dict) else {}
        if lang == "en" and key in self.labels_en:
            return _tr(lang, self.labels_en[key], params)
        if lang == "de" and not raw and key in self.labels_de:
            return _tr(lang, self.labels_de[key], params)
        return _bt(lang, raw)

    def _render_hint(self, lang, case, key):
        row = self.entries[case][lang][key]
        raw = str(row.get("hint") or "")
        other_lang = "de" if lang == "en" else "en"
        other = str(self.entries[case][other_lang][key].get("hint") or "")
        return raw if raw != other else _bt(lang, raw)

    def _render_diagnostics_value(self, lang, case, key, field):
        row = self.entries[case][lang][key]
        raw = str(row.get(field) or "")
        other_lang = "de" if lang == "en" else "en"
        other = str(
            self.entries[case][other_lang][key].get(field) or "")
        return raw if raw != other else _bt(lang, raw)

    GERMAN_REMAINDERS = (
        "opencode installiert", "installiert (", "Agentendatei fehlt",
        "Modellkatalog", "Datenpartition", "Benutzerordner",
        "Arbeitsbereich fehlt", "freier Platz",
        "wurde nicht gefunden", "unter 10 GB", "unter 5 GB",
        "Zeitüberschreitung", "endete mit Exit", "nicht erkannt",
        "Ordner beschreibbar",
    )

    def _assert_clean_german_remainders(self, lang, surface, text):
        if lang != "en":
            return
        for fragment in self.GERMAN_REMAINDERS:
            self.assertNotIn(
                fragment.lower(), str(text).lower(),
                "%s leaks %r: %r" % (surface, fragment, text))

    def test_systemcheck_rows_and_hints_have_no_german_fragments_in_english(self):
        """Precondition: real doctor entries per language from real harness
        definitions and the real probe path for unknown-installed, missing,
        timeout, error and Pi-missing states. Action: render each row label
        as ``nvDoctorLabel`` does (key table in English, backend label
        otherwise) and each hint through ``bt()``. Expected: no German
        fragments remain in English, and German mode stays clean.
        """
        for case in self.probe_cases:
            for lang in LANGS:
                for key in sorted(self.entries[case][lang]):
                    with self.subTest(case=case, lang=lang, key=key):
                        label = self._render_systemcheck_label(lang, case, key)
                        self.assert_language(
                            lang, "systemcheck %s label %s" % (case, key),
                            label)
                        hint = self._render_hint(lang, case, key)
                        if hint:
                            self.assert_language(
                                lang, "systemcheck %s hint %s" % (case, key),
                                hint)
                        self._assert_clean_german_remainders(
                            lang, "systemcheck %s label %s" % (case, key),
                            label)
                        self._assert_clean_german_remainders(
                            lang, "systemcheck %s hint %s" % (case, key),
                            hint)

    def test_evals_diagnostic_rows_and_hints_render_in_the_ui_language(self):
        """The evaluations environment list renders doctor labels and hints
        through ``nvEvalBackend`` (= ``bt``) without the setup table. All
        deterministic rows from the real doctor run must be clean in both
        languages."""
        for case in self.probe_cases:
            for lang in LANGS:
                for key in sorted(self.entries[case][lang]):
                    with self.subTest(case=case, lang=lang, key=key):
                        label = self._render_diagnostics_value(
                            lang, case, key, "label")
                        self.assert_language(
                            lang, "diagnostics %s label %s" % (case, key),
                            label)
                        self._assert_clean_german_remainders(
                            lang, "diagnostics %s label %s" % (case, key),
                            label)
                        hint = self._render_diagnostics_value(
                            lang, case, key, "hint")
                        if hint:
                            self.assert_language(
                                lang, "diagnostics %s hint %s" % (case, key),
                                hint)
                            self._assert_clean_german_remainders(
                                lang, "diagnostics %s hint %s" % (case, key),
                                hint)

    def test_raw_doctor_entries_are_localized_by_the_backend(self):
        """The backend entries themselves (``doctor_entries(lang=...)``)
        are localized — no frontend ``bt()``/label-table fallback needed:
        English labels/hints (including the real probe message) contain
        no German fragments, German ones contain no English fragments,
        and the textual labels differ between the languages. Doctor
        carries exactly the final general keys (no java, no per-agent
        rows for the ``reviewer`` role, no per-project sandbox rows)."""
        final_keys = {
            "workspace_writable", "python3", "git", "tmux", "curl", "flock",
            "cryptography", "port", "harness_selection", "harness",
            "opencode_version", "vibe_agent", "models_catalog",
            "models_findings", "disk_workspace", "disk_home",
        }
        for case in ("opencode_missing", "opencode_unknown_installed"):
            for lang in LANGS:
                self.assertEqual(
                    final_keys, set(self.entries[case][lang]),
                    "%s/%s keys" % (case, lang))
            for key in sorted(final_keys):
                with self.subTest(case=case, key=key):
                    en_row = self.entries[case]["en"][key]
                    de_row = self.entries[case]["de"][key]
                    self.assert_language(
                        "en", "raw %s label %s" % (case, key),
                        en_row.get("label") or "")
                    self.assert_language(
                        "de", "raw %s label %s" % (case, key),
                        de_row.get("label") or "")
                    if en_row.get("hint"):
                        self.assert_language(
                            "en", "raw %s hint %s" % (case, key),
                            en_row["hint"])
                    if de_row.get("hint"):
                        self.assert_language(
                            "de", "raw %s hint %s" % (case, key),
                            de_row["hint"])
                    self._assert_clean_german_remainders(
                        "en", "raw %s label %s" % (case, key),
                        en_row.get("label") or "")
        for key in ("harness", "workspace_writable", "vibe_agent",
                    "models_catalog", "disk_workspace"):
            with self.subTest(differ=key):
                self.assertNotEqual(
                    self.entries["opencode_missing"]["en"][key]["label"],
                    self.entries["opencode_missing"]["de"][key]["label"],
                    key)
        en_harness = self.entries["opencode_missing"]["en"]["harness"]
        de_harness = self.entries["opencode_missing"]["de"]["harness"]
        self.assertIn("not found", en_harness["hint"].lower(), en_harness)
        self.assertIn(
            "nicht gefunden", de_harness["hint"].lower(), de_harness)

    def test_unknown_installed_opencode_label_is_localized_in_diagnostics(self):
        """The diagnostics list (``nvEvalBackend`` = ``bt``) must not show
        ``opencode installiert`` in English mode."""
        for lang in LANGS:
            with self.subTest(lang=lang):
                row = self.entries["opencode_unknown_installed"][lang][
                    "opencode_version"]
                raw = str(row.get("label") or "")
                other_lang = "de" if lang == "en" else "en"
                other = str(self.entries["opencode_unknown_installed"][
                    other_lang]["opencode_version"].get("label") or "")
                rendered = raw if raw != other else _bt(lang, raw)
                self.assert_language(
                    lang, "diagnostics opencode_version label", rendered)
                if lang == "en":
                    self.assertNotIn("opencode installiert", rendered.lower())

    def test_probe_messages_follow_the_ui_language_for_both_harnesses(self):
        """Real ``vibe_harness.probe`` messages for opencode and Pi in all
        deterministic outcomes (missing/timeout/error/unknown) are rendered
        the way setup/diagnostics show them (backend-localized text or
        ``bt()``). Expected: no German in English, German clean in German.
        """
        outcomes = {
            "missing": (127, ""),
            "timeout": (124, ""),
            "error": (1, "boom"),
            "unknown_version": (0, "tool-dev"),
        }
        for name in ("opencode", "pi"):
            for outcome, (code, output) in outcomes.items():
                messages = {}
                for lang in LANGS:
                    def runner(argv, timeout, code=code, output=output):
                        return code, output

                    with _backend_language(lang, self.state_dirs[lang]):
                        result = _call(
                            vibe_harness.probe, lang, name,
                            binary=name, runner=runner)
                    messages[lang] = str(result.get("message") or "")
                    self.assertTrue(
                        messages[lang].strip(),
                        "probe %s %s produced no message: %r"
                        % (name, outcome, result))
                for lang in LANGS:
                    raw = messages[lang]
                    rendered = (
                        raw if messages["en"] != messages["de"]
                        else _bt(lang, raw))
                    with self.subTest(
                            harness=name, outcome=outcome, lang=lang,
                            rendered=rendered):
                        self.assert_language(
                            lang, "probe %s %s message" % (name, outcome),
                            rendered)
                        if lang == "en":
                            for fragment in (
                                    "wurde nicht gefunden", "Zeitüberschreitung",
                                    "endete mit Exit", "nicht erkannt",
                                    "ist vorhanden"):
                                self.assertNotIn(
                                    fragment.lower(), rendered.lower(),
                                    "probe %s %s leaks %r: %r"
                                    % (name, outcome, fragment, rendered))

    def test_missing_opencode_model_listing_error_is_localized(self):
        """Precondition: real ``vibe_opencode.list_models`` with exit 127
        (binary missing). Action: collect the error per UI language and
        render it the way the setup/diagnostic view does (language-specific
        backend text or ``bt()``). Expected: no German fragment in English
        mode, German stays German.
        """
        errors = {}
        for lang in LANGS:
            def runner(argv, timeout=30):
                return 127, "Programm nicht gefunden: opencode"

            with _backend_language(lang, self.state_dirs[lang]):
                result = _call(
                    vibe_opencode.list_models, lang, binary="opencode",
                    runner=runner)
            self.assertFalse(result["ok"])
            errors[lang] = str(result.get("error") or "")
            self.assertTrue(errors[lang].strip())
        for lang in LANGS:
            raw = errors[lang]
            rendered = (
                raw if errors["en"] != errors["de"] else _bt(lang, raw))
            with self.subTest(lang=lang, rendered=rendered):
                self.assert_language(
                    lang, "opencode models missing error", rendered)
                if lang == "en":
                    self.assertNotIn("nicht gefunden", rendered.lower())
                    self.assertNotIn("opencode wurde", rendered.lower())

    def test_missing_pi_model_listing_error_is_localized(self):
        """Precondition: real ``vibe_harness.list_models("pi")`` with exit
        127 (binary missing). Action: collect the error per UI language and
        render it the way the models/diagnostic view does. Expected: no
        German fragment in English mode, German stays German.
        """
        errors = {}
        for lang in LANGS:
            def runner(argv, timeout=30):
                return 127, "Programm nicht gefunden: pi"

            with _backend_language(lang, self.state_dirs[lang]):
                result = _call(
                    vibe_harness.list_models, lang, "pi",
                    binary="pi", runner=runner)
            self.assertFalse(result["ok"])
            errors[lang] = str(result.get("error") or "")
            self.assertTrue(errors[lang].strip())
        for lang in LANGS:
            raw = errors[lang]
            rendered = (
                raw if errors["en"] != errors["de"] else _bt(lang, raw))
            with self.subTest(lang=lang, rendered=rendered):
                self.assert_language(
                    lang, "pi models missing error", rendered)
                if lang == "en":
                    self.assertNotIn("nicht gefunden", rendered.lower())
                    self.assertNotIn("pi wurde", rendered.lower())

    def test_missing_auth_list_error_is_localized(self):
        """Precondition: real ``vibe_setup_opencode._auth_list_default``
        with ``opencode auth list`` exiting 127. Action: collect the emitted
        error per UI language and render it the way the OpenCode setup view
        reports diagnostics (backend-localized text or ``bt()``). Expected:
        no German fragment in English mode, German stays German.
        """
        errors = {}
        for lang in LANGS:
            def runner(argv, timeout, code=127, output=""):
                return code, output

            with _backend_language(lang, self.state_dirs[lang]):
                result = _call(
                    vibe_setup_opencode._auth_list_default, lang,
                    {"run_command": runner})
            errors[lang] = str(result.get("error") or "")
            self.assertTrue(errors[lang].strip())
        for lang in LANGS:
            raw = errors[lang]
            rendered = (
                raw if errors["en"] != errors["de"] else _bt(lang, raw))
            with self.subTest(lang=lang, rendered=rendered):
                self.assert_language(
                    lang, "opencode auth-list missing error", rendered)
                if lang == "en":
                    self.assertNotIn("nicht gefunden", rendered.lower())
                    self.assertNotIn("opencode wurde", rendered.lower())


class SetupOpencodeDiagnosticsLanguageTest(UiLanguageConsistencyBase):
    """Fallback diagnostics of the OpenCode setup view follow the UI language.

    ``vibe_setup_opencode._probe_view`` / ``_harness_view`` emit these
    messages on deterministic error paths; the setup view renders them via
    ``bt()`` (state B/X).
    """

    def _probe_message(self, lang, probe_value):
        paths = types.SimpleNamespace(state=str(self.state_dirs[lang]))

        def runner(*_args):
            if isinstance(probe_value, Exception):
                raise probe_value
            return probe_value

        # ``_probe_view`` calls ``deps["probe"](HARNESS_ID, state)``.
        with _backend_language(lang, self.state_dirs[lang]):
            result = _call(
                vibe_setup_opencode._probe_view, lang,
                {"probe": runner}, paths)
        return str(result.get("message") or "")

    def _harness_message(self, lang, value):
        def selection(*_args):
            if isinstance(value, Exception):
                raise value
            return value

        with _backend_language(lang, self.state_dirs[lang]):
            result = _call(
                vibe_setup_opencode._harness_view, lang,
                {"harness_selection": selection})
        return str(result.get("error") or "")

    def test_setup_opencode_fallback_messages_render_in_the_ui_language(self):
        cases = (
            ("probe_error", self._probe_message, RuntimeError("boom")),
            ("probe_invalid", self._probe_message, []),
            ("probe_empty_error", self._probe_message,
             {"status": "error", "installed": False, "version": "",
              "message": ""}),
            ("probe_ready_without_version", self._probe_message,
             {"status": "ready", "installed": True, "version": "",
              "message": ""}),
            ("harness_invalid", self._harness_message, []),
            ("harness_foreign", self._harness_message,
             {"selected": "pi", "error": ""}),
        )
        fragments = (
            "Konnte nicht geprüft", "Prüfantwort", "antwortet nicht",
            "vorhanden, die Version", "unlesbar", "unterstützt nur",
        )
        for name, collector, value in cases:
            messages = {
                lang: collector(lang, value) for lang in LANGS
            }
            for lang in LANGS:
                raw = messages[lang]
                rendered = (
                    raw if messages["en"] != messages["de"] else _bt(lang, raw))
                with self.subTest(case=name, lang=lang, rendered=rendered):
                    self.assertTrue(raw.strip())
                    self.assert_language(
                        lang, "setup opencode %s message" % name, rendered)
                    if lang == "en":
                        for fragment in fragments:
                            self.assertNotIn(
                                fragment.lower(), rendered.lower(),
                                "setup opencode %s leaks %r: %r"
                                % (name, fragment, rendered))


class GitMetadataStatusLanguageTest(UiLanguageConsistencyBase):
    """``git_info`` returns structured no-commit fields; the card localizes them."""

    def _last_commit_status_by_lang(self):
        status = {}
        for lang in LANGS:
            def fake_git_run(root, *args, **kwargs):
                if args[:1] == ("symbolic-ref",):
                    return 0, "main"
                if args[:1] == ("status",):
                    return 0, ""
                return 1, ""

            with mock.patch.object(
                    vibe_git, "ppath", return_value="/tmp/proj"), \
                mock.patch.object(vibe_git, "git_run", fake_git_run), \
                _backend_language(lang, self.state_dirs[lang]):
                _branch, _dirty, commit = _call(
                    vibe_git.git_info, lang, "proj")
            self.assertIsInstance(
                commit, dict,
                "git_info must return a structured commit payload")
            parts = [
                str(commit.get(key) or "").strip()
                for key in ("hash", "message", "relative")
            ]
            self.assertEqual(
                ["", "", ""], parts,
                "a repository without commits has empty commit fields")
            # The project card renders the localized no-commit key when the
            # structured payload is empty.
            status[lang] = vibe_git.format_commit(commit) if any(parts) else ""
        return status

    def test_git_status_without_commit_renders_in_the_ui_language(self):
        """Precondition: a git repository without any commit (``git log``
        fails). Action: resolve ``vibe_git.git_info`` per language and render
        the last-commit field as the project card does (empty structured
        payload falls back to the localized ``Kein Commit vorhanden`` key).
        Expected: English shows an English no-commit status, never
        ``(noch kein Commit)``; German stays German.
        """
        status = self._last_commit_status_by_lang()
        for lang in LANGS:
            raw = status[lang]
            if not raw:
                rendered = _tr(lang, "Kein Commit vorhanden")
            elif status["en"] != status["de"]:
                rendered = raw
            else:
                rendered = _bt(lang, raw)
            with self.subTest(lang=lang, rendered=rendered):
                self.assertTrue(rendered.strip())
                self.assert_language(
                    lang, "project card last-commit status", rendered)
                if lang == "en":
                    self.assertNotIn("noch kein commit", rendered.lower())
                    self.assertRegex(
                        rendered.lower(), r"no commit|commit yet|not yet")


if __name__ == "__main__":
    unittest.main()
