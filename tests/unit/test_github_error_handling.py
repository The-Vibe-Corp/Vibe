"""Error handling in ``vibe_github.py``: narrow catches, unexpected visible.

Eight places in ``src/vibe/vibe_github.py`` used to catch ``Exception``
(partly with ``noqa: BLE001``/``pylint: disable=broad-exception-caught``).
They now name the expected operational failures (I/O, configuration, malformed
Git output, GitHub errors) and keep their established graceful result shape.
Unexpected errors — programming defects — are no longer swallowed; they reach
the caller.

Aufruf: python3 -m unittest tests.unit.test_github_error_handling -v

All REST and Git calls are stubs; no model, server, or network is used.
"""

import ast
import builtins
import importlib.machinery
import importlib.util
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock
from tests.unit.fixture_support import cleanup_temporary

REPO = Path(__file__).resolve().parents[2]
GITHUB_SOURCE = REPO / "src" / "vibe" / "vibe_github.py"

ISOLATED_ENV = (
    "VIBE", "VIBE_NO_CONTAINER", "VIBE_PROFILE", "VIBE_INSTALL", "VIBE_RUNTIME",
    "VIBE_STATE", "VIBE_AGENTS_DIR", "VIBE_CONFIG_FILE", "VIBE_CONFIG_DIR",
    "VIBE_UI_PORT", "VIBE_OPENCODE_PORT", "VIBE_UI_BIND", "VIBE_CONTAINER",
    "VIBE_HARNESS", "GITHUB_TOKEN", "GH_TOKEN", "GIT_TERMINAL_PROMPT",
    "GIT_ASKPASS", "SSH_ASKPASS", "GIT_CONFIG_GLOBAL", "GIT_CONFIG_SYSTEM",
    "GIT_CONFIG_NOSYSTEM", "http_proxy", "https_proxy", "all_proxy",
    "VIBE_GITHUB_CREDENTIAL",
)

_MODULE = None


def load_github_module():
    """Loads ``src/vibe/vibe_github.py`` as a test fixture (no installation)."""
    global _MODULE
    source_root = str(REPO / "src")
    if source_root not in sys.path:
        sys.path.insert(0, source_root)
    if _MODULE is None:
        loader = importlib.machinery.SourceFileLoader(
            "vibe_github_error_handling_under_test", str(GITHUB_SOURCE))
        spec = importlib.util.spec_from_loader(loader.name, loader)
        module = importlib.util.module_from_spec(spec)
        sys.modules[loader.name] = module
        loader.exec_module(module)
        _MODULE = module
    return _MODULE


def parse_github_source():
    return ast.parse(GITHUB_SOURCE.read_text(encoding="utf-8"))


def top_level_functions(tree):
    return {
        node.name: node for node in tree.body
        if isinstance(node, ast.FunctionDef)
    }


def handlers_in(node):
    return [
        child for child in ast.walk(node)
        if isinstance(child, ast.ExceptHandler)
    ]


def handler_type_names(handler):
    """Names of the caught type, e.g. ``OSError`` from ``(OSError, ValueError)``."""
    names = set()
    for node in ast.walk(handler.type):
        if isinstance(node, ast.Name):
            names.add(node.id)
        elif isinstance(node, ast.Attribute):
            names.add(node.attr)
    return names


class GithubErrorCase(unittest.TestCase):
    """Isolated environment: temporary VIBE_STATE, no tokens, no network."""

    def setUp(self):
        self.gh = load_github_module()
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(cleanup_temporary, self.tmp)
        self.base = Path(self.tmp.name)
        self.state = self.base / "state"
        self.state.mkdir()
        self.project = self.base / "project"
        self.project.mkdir()
        self.saved_env = {key: os.environ.get(key) for key in ISOLATED_ENV}
        self.addCleanup(self.restore_env)
        for key in ISOLATED_ENV:
            os.environ.pop(key, None)
        os.environ.update({
            "VIBE_STATE": str(self.state),
            "GIT_CONFIG_GLOBAL": os.devnull,
            "GIT_CONFIG_SYSTEM": os.devnull,
            "GIT_CONFIG_NOSYSTEM": "1",
            "GIT_TERMINAL_PROMPT": "0",
        })

    def restore_env(self):
        for key, value in self.saved_env.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value

    def write_project_env(self, text='GITHUB_ENABLED="1"\nGITHUB_REPO="owner/name"\n'):
        path = self.project / ".vibe" / "project.env"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        return path


class NarrowExceptionHandlerGuardTest(unittest.TestCase):
    """Static contracts of the error handling in ``vibe_github.py``."""

    # Expected operational failures per narrowed handler. The tuple follows
    # the code: I/O and configuration (OSError/ValueError), GitHubError and
    # ConfigError are ValueError subclasses, and the optional paths module
    # import can fail with ImportError.
    EXPECTED_ERRORS = {
        "token_state_dir": {"ImportError", "OSError", "ValueError"},
        "integration_state": {"OSError", "ValueError"},
        "complete_package": {"OSError", "ValueError"},
        "merged_pull_request": {"OSError", "ValueError"},
        "merge_pull_request": {"OSError", "ValueError"},
        "_ensure_mergeable": {"OSError", "ValueError"},
        "ensure_mergeable": {"OSError", "ValueError"},
    }

    def setUp(self):
        self.source = GITHUB_SOURCE.read_text(encoding="utf-8")
        self.tree = parse_github_source()
        self.functions = top_level_functions(self.tree)

    def test_no_handler_catches_exception_or_is_bare(self):
        """No ``except Exception``/``BaseException`` and no bare ``except:``.

        A broad handler would swallow programming defects again; the module
        must only name the concrete expected failures.
        """
        broad = []
        for handler in (
            node for node in ast.walk(self.tree)
            if isinstance(node, ast.ExceptHandler)
        ):
            if handler.type is None:
                broad.append("except: (line %s)" % handler.lineno)
                continue
            caught = handler_type_names(handler)
            for name in ("Exception", "BaseException"):
                if name in caught:
                    broad.append(
                        "except %s (line %s)" % (name, handler.lineno))
        self.assertEqual([], broad, "Broad exception handling found")

    def test_broad_exception_waivers_and_their_comments_are_gone(self):
        """The ``noqa``/``pylint`` waivers and their comments are removed.

        The waiver comments described the removed broad catches; leaving them
        next to a narrow handler would misdocument the code.
        """
        markers = (
            "BLE001",
            "pylint: disable=broad-exception-caught",
            "broad-exception-caught",
        )
        for marker in markers:
            with self.subTest(marker=marker):
                self.assertNotIn(
                    marker, self.source,
                    "Stale broad-exception marker remains: " + marker)

    def test_each_narrowed_function_names_its_expected_errors(self):
        """Every former broad site names the expected concrete failures.

        Expected: the handler set of each function contains the operational
        errors it handles today. Precondition: the source is parsed as AST.
        Failure: a site catches too little (its documented graceful result
        would no longer be produced) or still catches everything.
        """
        for name, expected in self.EXPECTED_ERRORS.items():
            with self.subTest(function=name):
                self.assertIn(
                    name, self.functions,
                    "%s is missing in %s" % (name, GITHUB_SOURCE))
                handlers = handlers_in(self.functions[name])
                self.assertTrue(
                    handlers, "%s has no error path any more" % name)
                names = set()
                for handler in handlers:
                    self.assertIsNotNone(
                        handler.type, "%s still has a bare except:" % name)
                    caught = handler_type_names(handler)
                    self.assertNotIn(
                        "Exception", caught,
                        "%s still catches Exception" % name)
                    names |= caught
                self.assertTrue(
                    expected <= names,
                    "%s does not name %s (found: %s)"
                    % (name, sorted(expected), sorted(names)))


class TokenStateDirFallbackTest(GithubErrorCase):
    """``token_state_dir`` keeps its fallback for an unresolvable state path."""

    def fallback_state_dir(self):
        return os.path.join(os.path.expanduser("~"), ".local", "state", "vibe")

    def test_falls_back_when_the_paths_module_cannot_be_imported(self):
        """An import failure of ``vibe_paths`` yields the fallback directory.

        Precondition: ``VIBE_STATE`` is empty, the import of ``vibe_paths``
        fails with ``ImportError``.
        Action: ``token_state_dir(environ={})``.
        Expected: the documented fallback below ``~/.local/state/vibe``.
        Failure: the token handling stops with an ImportError.
        """
        real_import = builtins.__import__

        def failing_import(name, globals=None, locals=None, fromlist=(), level=0):
            if name == "vibe" and fromlist and "vibe_paths" in fromlist:
                raise ImportError("vibe_paths is not available")
            return real_import(name, globals, locals, fromlist, level)

        with mock.patch("builtins.__import__", failing_import):
            state_dir = self.gh.token_state_dir(environ={})

        self.assertEqual(self.fallback_state_dir(), state_dir)

    def test_falls_back_when_path_resolution_raises_oserror_or_valueerror(self):
        """A failing path resolution yields the fallback, never an error.

        Precondition: ``VIBE_STATE`` is empty; ``vibe_paths.resolve`` raises
        ``OSError``/``ValueError`` (unreadable or invalid configuration).
        Action: ``token_state_dir(environ={})``.
        Expected: the documented fallback directory for both cases.
        Failure: the token handling stops with the resolution error.
        """
        from vibe import vibe_paths  # noqa: PLC0415 - module under test area

        for error in (
            OSError("state directory is not readable"),
            ValueError("state directory is invalid"),
        ):
            with self.subTest(error=type(error).__name__):
                with mock.patch.object(vibe_paths, "resolve", side_effect=error):
                    state_dir = self.gh.token_state_dir(environ={})
                self.assertEqual(self.fallback_state_dir(), state_dir)


class IntegrationStateFailureTest(GithubErrorCase):
    """``integration_state`` reports expected failures, not exceptions."""

    def state_with_git(self, answer, branch="feature/x", base="main"):
        with mock.patch.object(self.gh, "git", answer):
            return self.gh.integration_state(str(self.project), branch, base=base)

    def assert_not_inspectable(self, state):
        self.assertEqual(
            {"ok", "message", "ahead", "behind"}, set(state),
            "result dict keys expected")
        self.assertFalse(state["ok"], state["message"])
        self.assertTrue(str(state["message"]).strip())

    def test_malformed_rev_list_output_is_not_inspectable(self):
        """Empty, one-field, or non-numeric ``rev-list`` output is a finding.

        Precondition: ``git`` answers rc 0; ``rev-list --left-right --count``
        returns output that has no two integer fields.
        Action: ``integration_state(project, "feature/x", base="main")``.
        Expected: ``ok=False`` with the four-key dict; no ``IndexError`` or
        ``ValueError`` escapes.
        Failure: the parse error aborts the completion barrier.
        """
        for output in ("", "3", "drei\tnull"):
            with self.subTest(output=output):

                def fake_git(project, *argv, **kwargs):
                    if "rev-list" in argv:
                        return 0, output
                    return 0, ""

                self.assert_not_inspectable(self.state_with_git(fake_git))

    def test_unreadable_config_falls_back_to_the_default_base(self):
        """A broken ``project.env`` still resolves a base and reports the state.

        Precondition: ``read_config`` raises ``ValueError``, ``default_base``
        answers ``main``, and the Git stub reports 2 ahead / 0 behind.
        Action: ``integration_state(project, "feature/x")`` without ``base``.
        Expected: the config failure is tolerated; ``ok=True`` with 2/0.
        Failure: a malformed config blocks or aborts the barrier.
        """

        def fake_git(project, *argv, **kwargs):
            if "rev-list" in argv:
                return 0, "2\t0"
            return 0, ""

        with mock.patch.object(
            self.gh, "read_config", side_effect=ValueError("config broken")
        ), mock.patch.object(
            self.gh, "default_base", return_value="main"
        ), mock.patch.object(
            self.gh, "git", fake_git
        ):
            state = self.gh.integration_state(str(self.project), "feature/x")

        self.assertTrue(state["ok"], state["message"])
        self.assertEqual((2, 0), (state["ahead"], state["behind"]))

    def test_a_git_error_is_reported_as_not_inspectable(self):
        """A failing Git call keeps the result shape and blocks.

        Precondition: ``git`` raises ``OSError``.
        Action: ``integration_state(project, "feature/x", base="main")``.
        Expected: ``ok=False`` and a message naming the unverifiable state.
        Failure: the barrier aborts with an OSError.
        """

        def failing_git(project, *argv, **kwargs):
            raise OSError("git is not executable")

        state = self.state_with_git(failing_git)

        self.assert_not_inspectable(state)
        self.assertIn("nicht prüfbar", state["message"])

    def test_unexpected_errors_propagate(self):
        """A programming defect is no longer converted into a finding.

        Precondition: ``git`` raises ``TypeError`` (not an expected failure).
        Action: ``integration_state(project, "feature/x", base="main")``.
        Expected: ``TypeError`` reaches the caller.
        Failure: the defect is swallowed and looks like a normal barrier result.
        """

        def broken_git(project, *argv, **kwargs):
            raise TypeError("programming defect")

        with self.assertRaises(TypeError):
            self.state_with_git(broken_git)


class CompletePackageFailureTest(GithubErrorCase):
    """``complete_package`` keeps its four-tuple for expected failures."""

    def test_unreadable_config_returns_the_four_tuple(self):
        """A ``ValueError`` from ``read_config`` is reported as a failure.

        Precondition: ``read_config`` raises ``ValueError``.
        Action: ``complete_package(project, "feature/x")``.
        Expected: ``(True, False, message, {"branch", "pr_url"})`` with the
        established "Übertragung fehlgeschlagen" message.
        Failure: the completion aborts with an exception.
        """
        with mock.patch.object(
            self.gh, "read_config", side_effect=ValueError("config broken")
        ):
            result = self.gh.complete_package(str(self.project), "feature/x")

        self.assertEqual(4, len(tuple(result)), "4-tuple expected")
        performed, ok, message, extra = result
        self.assertTrue(performed)
        self.assertFalse(ok)
        self.assertIn("Übertragung fehlgeschlagen", message)
        self.assertEqual({"branch", "pr_url"}, set(extra))
        self.assertEqual("", extra["pr_url"])

    def test_unexpected_errors_propagate(self):
        """A programming defect is no longer reported as a normal failure.

        Precondition: ``read_config`` raises ``RuntimeError``.
        Action: ``complete_package(project, "feature/x")``.
        Expected: ``RuntimeError`` reaches the caller.
        Failure: the defect is disguised as ``ok=False``.
        """
        with mock.patch.object(
            self.gh, "read_config", side_effect=RuntimeError("programming defect")
        ):
            with self.assertRaises(RuntimeError):
                self.gh.complete_package(str(self.project), "feature/x")


class MergedPullRequestFailureTest(GithubErrorCase):
    """``merged_pull_request`` reports expected REST failures as not found."""

    def assert_not_found(self, result):
        self.assertEqual(
            {"found", "state", "merged", "url", "number"}, set(result))
        self.assertFalse(result["found"])
        self.assertFalse(result["merged"])
        self.assertEqual("", result["url"])
        self.assertIsNone(result["number"])

    def test_invalid_branch_name_returns_not_found(self):
        """An invalid branch (``branch_name`` ValueError) is not found.

        Precondition: GitHub is enabled and a repository is configured.
        Action: ``merged_pull_request(project, "feature/x y")``.
        Expected: the empty result dict, no exception.
        Failure: the invalid name aborts the check.
        """
        self.write_project_env()

        result = self.gh.merged_pull_request(str(self.project), "feature/x y")

        self.assert_not_found(result)

    def test_rest_failures_return_not_found(self):
        """A failing REST call (``ValueError``/``OSError``) is not found.

        Precondition: GitHub is enabled and a repository is configured; the
        REST call raises ``GitHubError`` (a ``ValueError``) or ``OSError``.
        Action: ``merged_pull_request(project, "feature/x")``.
        Expected: ``found=False`` with the five-key result dict.
        Failure: an unreachable or rejecting API aborts the check.
        """
        self.write_project_env()
        for error in (
            ValueError("GitHub-Fehler 401: Bad credentials"),
            OSError("network is unreachable"),
        ):
            with self.subTest(error=type(error).__name__):
                with mock.patch.object(self.gh, "_http_json", side_effect=error):
                    result = self.gh.merged_pull_request(
                        str(self.project), "feature/x")
                self.assert_not_found(result)

    def test_unexpected_errors_propagate(self):
        """A programming defect is no longer reported as "not found".

        Precondition: the REST call raises ``TypeError``.
        Action: ``merged_pull_request(project, "feature/x")``.
        Expected: ``TypeError`` reaches the caller.
        Failure: the defect looks like a legitimate "no PR found".
        """
        self.write_project_env()
        with mock.patch.object(
            self.gh, "_http_json", side_effect=TypeError("programming defect")
        ):
            with self.assertRaises(TypeError):
                self.gh.merged_pull_request(str(self.project), "feature/x")


class MergePullRequestFailureTest(GithubErrorCase):
    """``merge_pull_request`` reports expected REST failures as a finding."""

    def assert_failed_merge(self, outcome):
        ok, message, result = outcome
        self.assertFalse(ok)
        self.assertIn("Automatischer Merge fehlgeschlagen", message)
        self.assertEqual(
            {"branch", "number", "sha", "pr_url", "conflict"}, set(result))
        self.assertFalse(result["conflict"])

    def test_unreadable_config_reports_a_failed_merge(self):
        """A ``ValueError`` from ``read_config`` becomes a failed merge.

        Precondition: ``read_config`` raises ``ValueError``.
        Action: ``merge_pull_request(project, "feature/x")``.
        Expected: ``(False, message, result)`` with the established message.
        Failure: the automatic merge aborts with an exception.
        """
        with mock.patch.object(
            self.gh, "read_config", side_effect=ValueError("config broken")
        ):
            outcome = self.gh.merge_pull_request(str(self.project), "feature/x")

        self.assert_failed_merge(outcome)

    def test_rest_failures_report_a_failed_merge(self):
        """A failing REST call (``ValueError``/``OSError``) is a finding.

        Precondition: GitHub is enabled and a repository is configured; the
        REST call raises ``GitHubError`` (a ``ValueError``) or ``OSError``.
        Action: ``merge_pull_request(project, "feature/x")``.
        Expected: ``ok=False`` with the established message and result keys.
        Failure: an unreachable or rejecting API aborts the merge.
        """
        self.write_project_env()
        for error in (
            ValueError("GitHub-Fehler 403: Forbidden"),
            OSError("network is unreachable"),
        ):
            with self.subTest(error=type(error).__name__):
                with mock.patch.object(self.gh, "_http_json", side_effect=error):
                    outcome = self.gh.merge_pull_request(
                        str(self.project), "feature/x")
                self.assert_failed_merge(outcome)


class EnsureMergeableFailureTest(GithubErrorCase):
    """``ensure_mergeable``/``_ensure_mergeable`` keep their failure findings."""

    def setUp(self):
        super().setUp()
        self.worktree = self.base / "worktree"
        self.worktree.mkdir()

    def test_low_level_git_error_reports_merge_not_possible(self):
        """A Git ``ValueError`` in the low-level merge becomes a finding.

        Precondition: ``git`` raises ``ValueError``.
        Action: ``_ensure_mergeable(worktree, "origin/main")``.
        Expected: ``(False, "Merge nicht durchführbar: ...", result)`` with
        ``conflict``/``paths``.
        Failure: the merge check aborts with an exception.
        """
        with mock.patch.object(
            self.gh, "git", side_effect=ValueError("git call failed")
        ):
            ok, message, result = self.gh._ensure_mergeable(
                str(self.worktree), "origin/main")

        self.assertFalse(ok)
        self.assertIn("Merge nicht durchführbar", message)
        self.assertIn("git call failed", message)
        self.assertEqual({"conflict", "paths"}, set(result))
        self.assertFalse(result["conflict"])

    def test_unreadable_config_reports_not_inspectable(self):
        """A ``ValueError`` from ``read_config`` becomes a finding.

        Precondition: no explicit ``base``; ``read_config`` raises
        ``ValueError``.
        Action: ``ensure_mergeable(project, worktree)``.
        Expected: ``(False, "Mergeability nicht prüfbar: ...", result)``.
        Failure: the check aborts with an exception.
        """
        with mock.patch.object(
            self.gh, "read_config", side_effect=ValueError("config broken")
        ):
            ok, message, result = self.gh.ensure_mergeable(
                str(self.project), str(self.worktree))

        self.assertFalse(ok)
        self.assertIn("Mergeability nicht prüfbar", message)
        self.assertFalse(result["conflict"])

    def test_remote_lookup_error_reports_not_inspectable(self):
        """An ``OSError`` from the remote lookup becomes a finding.

        Precondition: an explicit ``base``; ``remotes`` raises ``OSError``.
        Action: ``ensure_mergeable(project, worktree, base="origin/main")``.
        Expected: ``(False, "Mergeability nicht prüfbar: ...", result)``.
        Failure: the check aborts with an exception.
        """
        with mock.patch.object(
            self.gh, "remotes", side_effect=OSError("remote list unreadable")
        ):
            ok, message, result = self.gh.ensure_mergeable(
                str(self.project), str(self.worktree), base="origin/main")

        self.assertFalse(ok)
        self.assertIn("Mergeability nicht prüfbar", message)
        self.assertFalse(result["conflict"])


if __name__ == "__main__":
    unittest.main()
