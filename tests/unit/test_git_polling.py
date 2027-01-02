"""Git polling in the web UI: bounded concurrency, short timeouts and caching.

The UI polls the project list every 5 s and the project detail every 2 s. Under
load, overlapping polls used to start one synchronous git subprocess per
project and request. These tests pin the server-side hardening:

* at most ``vibe_git.GIT_MAX_CONCURRENCY`` git subprocesses run at once,
* UI git calls use a short timeout instead of the 60/120 s CLI defaults,
* ``vibe_services`` caches the per-project git tuple for a short TTL,
  computes a cold value only once for parallel callers and serves a stale
  value while one background thread refreshes it.

Run: python3 -m unittest tests.unit.test_git_polling -v
"""

import inspect
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock
from tests.unit.fixture_support import cleanup_temporary

REPO = Path(__file__).resolve().parents[2]
BIN = REPO / "bin"
SRC = REPO / "src"
PKG = SRC / "vibe"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from vibe import vibe_git  # noqa: E402 - path must be on sys.path first
from vibe import vibe_github  # noqa: E402 - shares the same bin/ modules
from vibe import vibe_services  # noqa: E402

_MISSING = object()
_EMPTY_COMMIT = {"hash": "", "message": "", "relative": ""}


def _commit(hash_="abc1234", message="lokaler Commit", relative="jetzt"):
    """Structured commit payload returned by ``vibe_git.git_info``."""
    return {"hash": hash_, "message": message, "relative": relative}


# ---------------------------------------------------------------------------
# Test doubles for the project-row views
# ---------------------------------------------------------------------------
class _ProjectRowStub:
    """Only the view functions ``project_row`` needs."""

    def __init__(self, info=("main", 0, _commit())):
        self.info = info
        self.git_calls = []

    def git_info(self, name, timeout=60):
        self.git_calls.append(timeout)
        return self.info

    def open_items(self, name):
        return []

    def run_state(self, name):
        return {"running": False}

    def ptype(self, name):
        return "generic"

    def ppath(self, name):
        return "/tmp/" + name

    def is_init(self, name):
        return True

    def logpath(self, name, kind="run"):
        return "/tmp/" + name + "/run.log"

    def pause_after_active(self, name):
        return False


class _BlockingVibe:
    """git_info blocks on ``release`` so parallel callers overlap."""

    def __init__(self, info=("main", 0, _commit(message="msg"))):
        self.info = info
        self.calls = 0
        self.lock = threading.Lock()
        self.entered = threading.Event()
        self.release = threading.Event()

    def git_info(self, name, timeout=60):
        with self.lock:
            self.calls += 1
        self.entered.set()
        self.release.wait(5)
        return self.info


class _RefreshingVibe:
    """Returns ``old`` once, then blocks one refresh and finally returns ``new``."""

    def __init__(
        self,
        old=("main", 0, _commit(hash_="old1111", message="old")),
        new=("main", 1, _commit(hash_="new2222", message="new")),
    ):
        self.old = old
        self.new = new
        self.calls = 0
        self.lock = threading.Lock()
        self.refresh_started = threading.Event()
        self.refresh_finished = threading.Event()
        self.release = threading.Event()

    def git_info(self, name, timeout=60):
        with self.lock:
            self.calls += 1
            calls = self.calls
        if calls == 1:
            return self.old
        if calls == 2:
            # The stale-while-revalidate refresh: block until the test has
            # observed that the main caller was served the old value.
            self.refresh_started.set()
            self.release.wait(5)
            self.refresh_finished.set()
        return self.new


# ---------------------------------------------------------------------------
# Bounded concurrency in vibe_git
# ---------------------------------------------------------------------------
class GitRunConcurrencyTest(unittest.TestCase):
    def test_concurrent_git_run_never_exceeds_max_concurrency(self):
        limit = vibe_git.GIT_MAX_CONCURRENCY
        self.assertGreaterEqual(limit, 1)

        active = 0
        peak = 0
        lock = threading.Lock()
        start = threading.Barrier(12)
        errors = []

        def fake_run(argv, cwd=None, timeout=60, env=None):
            nonlocal active, peak
            with lock:
                active += 1
                peak = max(peak, active)
            # Release the GIL so overlapping calls would really overlap
            # without the gate.
            time.sleep(0.05)
            with lock:
                active -= 1
            return 0, ""

        def worker():
            try:
                start.wait(timeout=5)
                vibe_git.git_run("/tmp/project", "status", "--porcelain")
            except BaseException as error:  # noqa: BLE001 - reported below
                errors.append(error)

        with mock.patch.object(vibe_git, "run", fake_run):
            threads = [threading.Thread(target=worker) for _ in range(12)]
            for thread in threads:
                thread.start()
            for thread in threads:
                thread.join(timeout=10)

        self.assertEqual([], errors, "git_run raised: %r" % (errors,))
        self.assertTrue(all(not thread.is_alive() for thread in threads),
                        "a git_run caller was still running")
        self.assertLessEqual(
            peak, limit,
            "git_run ran %d subprocesses concurrently; the limit is %d"
            % (peak, limit))

    def test_git_run_forwards_its_timeout_to_run(self):
        seen = []

        def fake_run(argv, cwd=None, timeout=60, env=None):
            seen.append(timeout)
            return 0, ""

        with mock.patch.object(vibe_git, "run", fake_run):
            self.assertEqual((0, ""),
                             vibe_git.git_run("/tmp/project", "status",
                                              timeout=3))

        self.assertEqual([3], seen,
                         "git_run must pass its timeout to the subprocess call")

    def test_git_timeout_returns_124_within_the_configured_bound(self):
        # Existing run() contract used by the UI paths: a hanging git call
        # cannot hold a request for minutes once a short timeout is passed.
        started = time.monotonic()
        code, message = vibe_git.run(["sleep", "5"], timeout=0.2)
        elapsed = time.monotonic() - started

        self.assertEqual(124, code, message)
        self.assertLess(elapsed, 3.0,
                        "the timeout bound did not stop the call: %.1fs" % elapsed)


# ---------------------------------------------------------------------------
# vibe_git.git_info forwards its timeout to every git call
# ---------------------------------------------------------------------------
class GitInfoTimeoutTest(unittest.TestCase):
    def _patched_git_info(self, **call_kwargs):
        seen = []

        def fake_git_run(root, *args, **kwargs):
            seen.append(kwargs.get("timeout", _MISSING))
            if args[:1] == ("symbolic-ref",):
                return 0, "main"
            if args[:1] == ("status",):
                return 0, ""
            return 1, ""

        with mock.patch.object(vibe_git, "git_run", fake_git_run), \
                mock.patch.object(vibe_git, "ppath", return_value="/tmp/proj"):
            info = vibe_git.git_info("proj", **call_kwargs)
        return info, seen

    def test_git_info_forwards_explicit_timeout_to_all_git_run_calls(self):
        info, seen = self._patched_git_info(timeout=7)

        self.assertEqual(("main", 0, dict(_EMPTY_COMMIT)), info)
        self.assertEqual(3, len(seen), "expected three git calls")
        self.assertEqual([7, 7, 7], seen,
                         "the explicit timeout must reach every git_run call")

    def test_git_info_default_timeout_remains_sixty_seconds(self):
        _info, seen = self._patched_git_info()

        self.assertEqual([60, 60, 60], seen,
                         "the default timeout must stay at 60 seconds")


# ---------------------------------------------------------------------------
# Structured commit fields and formatting without backend truncation
# ---------------------------------------------------------------------------
class GitInfoCommitFieldsTest(unittest.TestCase):
    """``git_info`` delivers hash, message and relative time separately."""

    def setUp(self):
        if not shutil.which("git"):
            self.skipTest("git is required for the repository fixture")
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(cleanup_temporary, self.tmp)
        self.repo = Path(self.tmp.name) / "proj"
        self.repo.mkdir()
        self.env_patch = mock.patch.dict(
            os.environ,
            {
                "GIT_CONFIG_GLOBAL": os.devnull,
                "GIT_CONFIG_SYSTEM": os.devnull,
                "GIT_CONFIG_NOSYSTEM": "1",
            },
            clear=False,
        )
        self.env_patch.start()
        self.addCleanup(self.env_patch.stop)
        self.git("init", "-q", "-b", "main")

    def git(self, *args, check=True, extra_env=None):
        env = {key: value for key, value in os.environ.items()
               if not key.startswith("GIT_")}
        env.update({
            "GIT_AUTHOR_NAME": "Tester",
            "GIT_AUTHOR_EMAIL": "tester@example.invalid",
            "GIT_COMMITTER_NAME": "Tester",
            "GIT_COMMITTER_EMAIL": "tester@example.invalid",
            "GIT_CONFIG_GLOBAL": os.devnull,
            "GIT_CONFIG_SYSTEM": os.devnull,
            "GIT_CONFIG_NOSYSTEM": "1",
        })
        env.update(extra_env or {})
        return subprocess.run(
            ["git", *args], cwd=str(self.repo), env=env,
            capture_output=True, text=True, check=check,
        )

    def git_info(self):
        with mock.patch.object(vibe_git, "ppath", return_value=str(self.repo)):
            return vibe_git.git_info("proj")

    def test_git_info_returns_full_structured_commit_fields(self):
        long_message = (
            "Projektübersicht: Commit-Betreff mit Klammern (GH-461) und "
            "Hinweis auf (11 minutes ago) sowie vielen weiteren Wörtern, "
            "damit die Nachricht deutlich länger als siebzig Zeichen ist"
        )
        self.assertGreater(len(long_message), 70)
        fixed_date = "2005-04-07T22:13:13Z"
        self.git(
            "commit", "--allow-empty", "-q", "-m", long_message,
            extra_env={
                "GIT_AUTHOR_DATE": fixed_date,
                "GIT_COMMITTER_DATE": fixed_date,
            },
        )
        expected_hash = self.git("rev-parse", "--short", "HEAD").stdout.strip()
        expected_relative = self.git("log", "-1", "--format=%cr").stdout.strip()

        branch, dirty, commit = self.git_info()

        self.assertEqual("main", branch)
        self.assertEqual(0, dirty)
        self.assertEqual({"hash", "message", "relative"}, set(commit))
        self.assertEqual(expected_hash, commit["hash"])
        self.assertEqual(long_message, commit["message"],
                         "the backend must not truncate the commit message")
        self.assertEqual(expected_relative, commit["relative"],
                         "the relative timestamp must be delivered in full")

    def test_git_info_without_commit_returns_empty_fields(self):
        branch, dirty, commit = self.git_info()

        self.assertEqual("main", branch)
        self.assertEqual(0, dirty)
        self.assertEqual(_EMPTY_COMMIT, commit)


class CommitFormattingTest(unittest.TestCase):
    """The shared formatter joins all parts unchanged and handles gaps."""

    def test_format_commit_renders_hash_message_and_relative_time_in_full(self):
        long_message = (
            "Lange Commit-Nachricht für die Projektübersicht (mit Klammern) "
            "und einem Zeitstempel-Hinweis, der nicht abgeschnitten werden darf"
        )
        commit = _commit(message=long_message, relative="11 minutes ago")

        text = vibe_git.format_commit(commit)

        self.assertEqual(
            "abc1234 " + long_message + " (11 minutes ago)", text)
        self.assertIn(long_message, text)
        self.assertGreater(len(text), 70)

    def test_format_commit_handles_missing_parts_and_no_commit(self):
        missing = "(kein Commit vorhanden)"
        self.assertEqual(
            missing,
            vibe_git.format_commit(dict(_EMPTY_COMMIT), missing=missing))
        self.assertEqual(missing, vibe_git.format_commit(None, missing=missing))
        self.assertEqual(
            "abc1234 (2 days ago)",
            vibe_git.format_commit(_commit(message="", relative="2 days ago")))
        self.assertEqual(
            "abc1234 Nur Betreff",
            vibe_git.format_commit(_commit(message="Nur Betreff", relative="")))
        self.assertTrue(vibe_git.format_commit(dict(_EMPTY_COMMIT)).strip())


# ---------------------------------------------------------------------------
# vibe_services snapshot cache: TTL, deduplication, stale-while-revalidate
# ---------------------------------------------------------------------------
class GitInfoSnapshotCacheTest(unittest.TestCase):
    def setUp(self):
        self._saved = {
            "GIT_STATUS_TTL": getattr(vibe_services, "GIT_STATUS_TTL", _MISSING),
            "GIT_UI_TIMEOUT": getattr(vibe_services, "GIT_UI_TIMEOUT", _MISSING),
        }
        self._reset_cache()

    def tearDown(self):
        for name, value in self._saved.items():
            if value is _MISSING:
                if hasattr(vibe_services, name):
                    delattr(vibe_services, name)
            else:
                setattr(vibe_services, name, value)
        self._reset_cache()

    @staticmethod
    def _reset_cache():
        reset = getattr(vibe_services, "reset_git_info_cache", None)
        if reset is not None:
            reset()

    def test_project_row_computes_git_info_once_within_ttl(self):
        ttl = vibe_services.GIT_STATUS_TTL
        self.assertGreater(ttl, 0)
        vibe_services.GIT_STATUS_TTL = 30.0
        vibe = _ProjectRowStub()

        first = vibe_services.project_row(vibe, "proj")
        second = vibe_services.project_row(vibe, "proj")

        self.assertEqual(1, len(vibe.git_calls),
                         "project_row computed git_info again within the TTL")
        self.assertEqual(first["branch"], second["branch"])
        self.assertEqual(first["dirty"], second["dirty"])
        self.assertEqual(first["last"], second["last"])

    def test_project_row_exposes_structured_commit_and_formatted_last(self):
        vibe_services.GIT_STATUS_TTL = 30.0
        long_message = "Sehr langer Commit-Betreff " + "für die Übersicht " * 5
        commit = _commit(message=long_message, relative="11 minutes ago")
        vibe = _ProjectRowStub(info=("main", 2, commit))

        row = vibe_services.project_row(vibe, "proj")

        self.assertEqual(commit, row["last_commit"])
        self.assertEqual(
            "abc1234 " + long_message + " (11 minutes ago)", row["last"])
        self.assertGreater(len(row["last"]), 70)

    def test_project_row_keeps_empty_commit_payload_for_no_commit(self):
        vibe_services.GIT_STATUS_TTL = 30.0
        vibe = _ProjectRowStub(info=("main", 0, dict(_EMPTY_COMMIT)))

        row = vibe_services.project_row(vibe, "proj")

        self.assertEqual(_EMPTY_COMMIT, row["last_commit"])
        self.assertIsInstance(row["last"], str)

    def test_project_row_passes_the_short_ui_timeout(self):
        ui_timeout = vibe_services.GIT_UI_TIMEOUT
        self.assertGreater(ui_timeout, 0)
        self.assertLessEqual(ui_timeout, 10.0,
                             "UI git paths must stay below the 60 s default")
        vibe_services.GIT_STATUS_TTL = 30.0
        vibe = _ProjectRowStub()

        vibe_services.project_row(vibe, "proj")

        self.assertEqual(1, len(vibe.git_calls))
        self.assertLessEqual(
            vibe.git_calls[0], ui_timeout,
            "project_row used the %r s default instead of the UI timeout"
            % (vibe.git_calls[0],))

    def test_reset_git_info_cache_forces_a_fresh_computation(self):
        self.assertTrue(hasattr(vibe_services, "reset_git_info_cache"),
                        "reset_git_info_cache test hook is missing")
        vibe_services.GIT_STATUS_TTL = 30.0
        vibe = _ProjectRowStub()

        vibe_services.project_row(vibe, "proj")
        vibe_services.project_row(vibe, "proj")
        self.assertEqual(1, len(vibe.git_calls))

        vibe_services.reset_git_info_cache()
        vibe_services.project_row(vibe, "proj")
        self.assertEqual(2, len(vibe.git_calls),
                         "reset_git_info_cache must drop the cached tuple")

    def test_snapshot_cache_is_keyed_by_project_name(self):
        vibe_services.GIT_STATUS_TTL = 30.0
        vibe = _ProjectRowStub()

        vibe_services.git_info_snapshot(vibe, "alpha")
        vibe_services.git_info_snapshot(vibe, "beta")
        vibe_services.git_info_snapshot(vibe, "alpha")

        self.assertEqual(2, len(vibe.git_calls),
                         "distinct projects must not share one cached tuple")

    def test_concurrent_cold_snapshot_callers_compute_once(self):
        self.assertTrue(hasattr(vibe_services, "git_info_snapshot"),
                        "git_info_snapshot is missing")
        vibe_services.GIT_STATUS_TTL = 30.0
        vibe = _BlockingVibe()
        count = 12
        start = threading.Barrier(count)
        results = []
        errors = []

        def worker():
            try:
                start.wait(timeout=5)
                results.append(vibe_services.git_info_snapshot(vibe, "proj"))
            except BaseException as error:  # noqa: BLE001 - reported below
                errors.append(error)

        threads = [threading.Thread(target=worker) for _ in range(count)]
        for thread in threads:
            thread.start()
        # All workers leave the barrier together; hold the first computation
        # blocked so the others reach the cold path while it is still running.
        self.assertTrue(vibe.entered.wait(5),
                        "no caller reached git_info")
        time.sleep(0.05)
        self.assertEqual(1, vibe.calls,
                         "parallel cold callers computed git_info more than once")
        vibe.release.set()
        for thread in threads:
            thread.join(timeout=10)

        self.assertEqual([], errors, "a snapshot caller raised: %r" % (errors,))
        self.assertTrue(all(not thread.is_alive() for thread in threads))
        self.assertEqual(count, len(results))
        unique = []
        for result in results:
            if result not in unique:
                unique.append(result)
        self.assertEqual(1, len(unique),
                         "parallel callers received different tuples")
        self.assertEqual(1, vibe.calls)

    def test_stale_snapshot_returns_old_value_while_refresh_runs(self):
        vibe_services.GIT_STATUS_TTL = 0.0  # every cached value is stale
        vibe = _RefreshingVibe()

        # Populate the cache with the old value.
        self.assertEqual(vibe.old, vibe_services.git_info_snapshot(vibe, "proj"))
        self.assertEqual(1, vibe.calls)

        # A stale call must return the cached value immediately and trigger
        # exactly one background refresh.
        started = time.monotonic()
        stale = vibe_services.git_info_snapshot(vibe, "proj")
        elapsed = time.monotonic() - started

        self.assertEqual(vibe.old, stale,
                         "the stale value must be served while refreshing")
        self.assertLess(elapsed, 1.0,
                        "the stale call waited for the refresh (%.1fs)" % elapsed)
        self.assertTrue(vibe.refresh_started.wait(5),
                        "no background refresh was started")
        self.assertFalse(vibe.refresh_finished.is_set(),
                         "the refresh had already completed; the stale path was"
                         " not proven")

        vibe.release.set()
        deadline = time.monotonic() + 5
        observed = vibe_services.git_info_snapshot(vibe, "proj")
        while observed != vibe.new and time.monotonic() < deadline:
            time.sleep(0.005)
            observed = vibe_services.git_info_snapshot(vibe, "proj")

        self.assertTrue(vibe.refresh_finished.is_set(),
                        "the background refresh did not finish")
        self.assertEqual(vibe.new, observed,
                         "the snapshot did not serve the refreshed value")


# ---------------------------------------------------------------------------
# vibe_github local read helpers use the short local timeout
# ---------------------------------------------------------------------------
class GitHubLocalTimeoutTest(unittest.TestCase):
    def test_current_branch_and_remotes_use_local_timeout(self):
        local_timeout = vibe_github.TIMEOUT_GIT_LOCAL
        self.assertGreater(local_timeout, 0)
        self.assertLessEqual(local_timeout, 10.0)
        seen = []

        def fake_git(project_path, *args, **kwargs):
            seen.append(kwargs.get("timeout", _MISSING))
            if args[:1] == ("symbolic-ref",):
                return 0, "main\n"
            if args[:1] == ("remote",):
                return 0, "origin\thttps://example.invalid/p.git (fetch)\n"
            return 0, ""

        with mock.patch.object(vibe_github, "git", fake_git):
            self.assertEqual("main", vibe_github.current_branch("/tmp/proj"))
            vibe_github.remotes("/tmp/proj")

        self.assertEqual(2, len(seen))
        for timeout in seen:
            self.assertIsNot(timeout, _MISSING,
                             "a local read used the function default instead of"
                             " a short explicit timeout")
            self.assertLessEqual(timeout, local_timeout)
            self.assertNotEqual(timeout, vibe_github.TIMEOUT_GIT)

    def test_local_revision_helpers_use_local_timeout(self):
        local_timeout = vibe_github.TIMEOUT_GIT_LOCAL
        seen = []

        def fake_git(project_path, *args, **kwargs):
            seen.append(kwargs.get("timeout", _MISSING))
            if args[:1] == ("rev-parse",):
                return 0, ""
            if args[:1] == ("rev-list",):
                return 0, "1\t2\n"
            return 0, ""

        with mock.patch.object(vibe_github, "git", fake_git):
            self.assertEqual((1, 2),
                             vibe_github._revision_compare_local("/tmp/proj",
                                                                 "a", "b"))
            self.assertEqual((1, 2),
                             vibe_github._local_push_state("/tmp/proj", "main"))

        self.assertEqual(3, len(seen))
        for timeout in seen:
            self.assertIsNot(timeout, _MISSING,
                             "a local revision read used the default timeout")
            self.assertLessEqual(timeout, local_timeout)

    def test_branches_for_each_ref_uses_local_timeout(self):
        local_timeout = vibe_github.TIMEOUT_GIT_LOCAL
        seen = []

        def fake_git(project_path, *args, **kwargs):
            seen.append(([str(arg) for arg in args],
                         kwargs.get("timeout", _MISSING)))
            if args[:1] == ("remote",):
                return 0, ""
            if args[:1] == ("symbolic-ref",):
                return 0, "main"
            if args[:1] == ("for-each-ref",):
                return 0, "main\tabc123\tinitial\n"
            return 0, ""

        with mock.patch.object(vibe_github, "git", fake_git), \
                mock.patch.object(vibe_github, "read_config",
                                  return_value={"enabled": False}), \
                mock.patch.object(vibe_github, "credential_for_git",
                                  return_value=None):
            rows = vibe_github.branches("/tmp/proj", remote=False)

        self.assertEqual(["main"], [row["name"] for row in rows])
        for_each_ref = [timeout for args, timeout in seen
                        if args[:1] == ["for-each-ref"]]
        self.assertEqual(1, len(for_each_ref))
        self.assertIsNot(for_each_ref[0], _MISSING,
                         "branches() used the default timeout for for-each-ref")
        self.assertLessEqual(for_each_ref[0], local_timeout)

    def test_network_git_default_stays_at_the_long_timeout(self):
        self.assertEqual(120, vibe_github.TIMEOUT_GIT)
        default = inspect.signature(vibe_github.git).parameters["timeout"].default
        self.assertEqual(vibe_github.TIMEOUT_GIT, default,
                         "network git calls must keep the long default")


if __name__ == "__main__":
    unittest.main()
