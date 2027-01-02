"""Tests für die gemeinsamen Testhilfen ``fixture_support`` und ``env_support``.

Aufruf: python3 -m unittest tests.unit.test_fixture_support -v

Geprüft werden der strenge ``cleanup_temporary``-Helfer, die zentrale
Lastfrist ``TEST_LOAD_TIMEOUT`` samt Umgebungsvariable sowie der kombinierte
Linux-Namespace-Guard ``requires_linux_namespaces``, der mit sichtbarem
Skip-Grund vor ``setUp`` überspringt, und sein Probe-Cache.
"""
import contextlib
import errno
import io
import os
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from tests.unit import env_support, fixture_support

REPO = Path(__file__).resolve().parents[2]


class CleanupTemporaryTest(unittest.TestCase):
    def test_cleanup_success_calls_once(self):
        tmp = tempfile.TemporaryDirectory()
        path = Path(tmp.name)
        fixture_support.cleanup_temporary(tmp)
        self.assertFalse(path.exists())

    def test_retries_transient_enotempty_until_success(self):
        class FlakyTemporary:
            def __init__(self):
                self.calls = 0

            def cleanup(self):
                self.calls += 1
                if self.calls <= 2:
                    raise OSError(errno.ENOTEMPTY, "Directory not empty")

        tmp = FlakyTemporary()
        fixture_support.cleanup_temporary(tmp, timeout=2)
        self.assertEqual(3, tmp.calls)

    def test_persistent_enotempty_propagates_after_timeout(self):
        class BlockedTemporary:
            def __init__(self):
                self.calls = 0

            def cleanup(self):
                self.calls += 1
                raise OSError(errno.ENOTEMPTY, "Directory not empty")

        tmp = BlockedTemporary()
        started = time.monotonic()
        with self.assertRaises(OSError) as raised:
            fixture_support.cleanup_temporary(tmp, timeout=0.05)
        self.assertEqual(errno.ENOTEMPTY, raised.exception.errno)
        self.assertGreaterEqual(tmp.calls, 2)
        self.assertLess(time.monotonic() - started, 2)

    def test_non_transient_error_propagates_immediately(self):
        class DeniedTemporary:
            def __init__(self):
                self.calls = 0

            def cleanup(self):
                self.calls += 1
                raise OSError(errno.EACCES, "Permission denied")

        tmp = DeniedTemporary()
        with self.assertRaises(OSError) as raised:
            fixture_support.cleanup_temporary(tmp, timeout=30)
        self.assertEqual(errno.EACCES, raised.exception.errno)
        self.assertEqual(1, tmp.calls)


class LoadTimeoutTest(unittest.TestCase):
    def test_default_without_environment(self):
        self.assertEqual(
            fixture_support.DEFAULT_TEST_LOAD_TIMEOUT,
            fixture_support.load_timeout({}),
        )

    def test_environment_override(self):
        self.assertEqual(
            42.5, fixture_support.load_timeout({"VIBE_TEST_TIMEOUT": "42.5"})
        )

    def test_invalid_values_fall_back_to_default(self):
        for value in ("", "  ", "abc", "0", "-3", "nan", "inf"):
            with self.subTest(value=value):
                self.assertEqual(
                    fixture_support.DEFAULT_TEST_LOAD_TIMEOUT,
                    fixture_support.load_timeout({"VIBE_TEST_TIMEOUT": value}),
                )

    def test_module_constant_is_read_from_environment(self):
        environment = dict(os.environ)
        environment["VIBE_TEST_TIMEOUT"] = "7.25"
        result = subprocess.run(
            [
                sys.executable,
                "-c",
                "from tests.unit import fixture_support; "
                "print(fixture_support.TEST_LOAD_TIMEOUT)",
            ],
            cwd=str(REPO),
            env=environment,
            capture_output=True,
            text=True,
            timeout=30,
        )
        self.assertEqual(0, result.returncode, result.stderr)
        self.assertEqual(7.25, float(result.stdout.strip()))
        self.assertGreater(
            fixture_support.TEST_LOAD_TIMEOUT,
            0,
            "Die gemeinsame Lastfrist muss positiv sein",
        )


class LinuxNamespaceGuardTest(unittest.TestCase):
    def reason(self, *, platform=True, nested=False, bwrap="/usr/bin/bwrap", probe=True):
        with mock.patch.object(
            env_support,
            "_platform_supports_linux_namespaces",
            return_value=platform,
        ), mock.patch.object(
            env_support, "sandbox_nested", return_value=nested
        ), mock.patch.object(
            env_support, "system_bwrap", return_value=bwrap
        ), mock.patch.object(
            env_support, "_bwrap_pid_namespace_probe", return_value=probe
        ):
            return env_support.linux_namespaces_unavailable_reason()

    def test_reason_none_when_namespaces_are_available(self):
        self.assertIsNone(self.reason())

    def test_reason_for_missing_linux_proc(self):
        self.assertIn("Linux mit /proc", self.reason(platform=False))

    def test_reason_for_nested_sandbox(self):
        reason = self.reason(nested=True)
        self.assertIn("VIBE_SANDBOX_ACTIVE", reason)

    def test_reason_for_missing_bwrap(self):
        self.assertIn("bubblewrap", self.reason(bwrap=None))

    def test_reason_for_failed_namespace_probe(self):
        reason = self.reason(probe=False)
        self.assertIn("--unshare-pid", reason)

    def test_guard_skips_visibly_with_test_id_and_reason(self):
        reason = "Testgrund: Namespaces gesperrt"
        ran = []

        output = io.StringIO()
        with contextlib.redirect_stdout(output), mock.patch.object(
            env_support, "linux_namespaces_unavailable_reason", return_value=reason
        ):
            class Guarded(unittest.TestCase):
                def setUp(self):
                    raise AssertionError("setUp darf bei Skip nicht laufen")

                @env_support.requires_linux_namespaces
                def test_skipped(self):
                    ran.append(True)

            suite = unittest.defaultTestLoader.loadTestsFromTestCase(Guarded)
            test_id = list(suite)[0].id()
        result = unittest.TestResult()
        with contextlib.redirect_stdout(output):
            suite.run(result)
        self.assertEqual([], ran)
        self.assertEqual(1, len(result.skipped))
        self.assertEqual(reason, result.skipped[0][1])
        self.assertEqual([], result.failures + result.errors)
        self.assertIn("SKIP " + test_id + ": " + reason, output.getvalue())

    def test_guard_skips_before_setup_for_assistant_bwrap_style_fixture(self):
        # Regression: ohne echtes bwrap darf ein Fixture wie AssistantBwrapTest
        # (REAL_BWRAP = None) nicht erst in setUp mit TypeError scheitern.
        reason = (
            "bubblewrap (bwrap) ist nicht verfügbar; die echte "
            "Sandbox-Grenze ist nicht prüfbar"
        )
        setup_calls = []

        output = io.StringIO()
        with contextlib.redirect_stdout(output), mock.patch.object(
            env_support, "linux_namespaces_unavailable_reason", return_value=reason
        ):
            class AssistantBwrapStyle(unittest.TestCase):
                REAL_BWRAP = None

                def setUp(self):
                    setup_calls.append(True)
                    self.environ = {"VIBE_BWRAP": self.REAL_BWRAP}
                    os.environ.update(self.environ)

                @env_support.requires_linux_namespaces
                def test_real_sandbox(self):
                    raise AssertionError("Der Test durfte nicht laufen")

            suite = unittest.defaultTestLoader.loadTestsFromTestCase(
                AssistantBwrapStyle
            )
            test_id = list(suite)[0].id()
        result = unittest.TestResult()
        with mock.patch.dict(os.environ, {}, clear=False):
            with contextlib.redirect_stdout(output):
                suite.run(result)
        self.assertEqual([], setup_calls, "setUp lief trotz fehlendem bwrap")
        self.assertEqual(1, len(result.skipped))
        self.assertEqual(reason, result.skipped[0][1])
        self.assertEqual([], result.failures + result.errors)
        self.assertIn("SKIP " + test_id + ": " + reason, output.getvalue())

    def test_class_guard_skips_all_tests_before_setup_and_prints_ids(self):
        reason = "Testgrund: Klasse gesperrt"
        setup_calls = []

        output = io.StringIO()
        with contextlib.redirect_stdout(output), mock.patch.object(
            env_support, "linux_namespaces_unavailable_reason", return_value=reason
        ):
            @env_support.requires_linux_namespaces
            class GuardedClass(unittest.TestCase):
                def setUp(self):
                    setup_calls.append(True)

                def test_eins(self):
                    raise AssertionError("Der Test durfte nicht laufen")

                def test_zwei(self):
                    raise AssertionError("Der Test durfte nicht laufen")

            suite = unittest.defaultTestLoader.loadTestsFromTestCase(GuardedClass)
            test_ids = [test.id() for test in suite]
        result = unittest.TestResult()
        with contextlib.redirect_stdout(output):
            suite.run(result)
        self.assertEqual([], setup_calls, "setUp lief trotz Klassen-Skip")
        self.assertEqual(2, len(result.skipped))
        self.assertEqual([reason, reason], [why for _, why in result.skipped])
        self.assertEqual([], result.failures + result.errors)
        for test_id in test_ids:
            self.assertIn("SKIP " + test_id + ": " + reason, output.getvalue())

    def test_guard_runs_test_when_namespaces_are_available(self):
        ran = []

        with mock.patch.object(
            env_support, "linux_namespaces_unavailable_reason", return_value=None
        ):
            class Guarded(unittest.TestCase):
                @env_support.requires_linux_namespaces
                def test_runs(self):
                    ran.append(True)

            suite = unittest.defaultTestLoader.loadTestsFromTestCase(Guarded)
        result = unittest.TestResult()
        suite.run(result)
        self.assertEqual([True], ran)
        self.assertEqual(1, result.testsRun)
        self.assertEqual([], result.skipped)

    def test_runtime_skip_helper_prints_reason_then_skips(self):
        class RuntimeSkip(unittest.TestCase):
            def test_case(self):
                env_support.skip_with_reason(self, "Grund der Laufzeit")

        test = RuntimeSkip("test_case")
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            with self.assertRaises(unittest.SkipTest):
                test.test_case()
        self.assertIn("SKIP " + test.id() + ": Grund der Laufzeit", output.getvalue())

    def test_namespace_probe_success_is_cached_per_bwrap_path(self):
        env_support._bwrap_pid_namespace_probe.cache_clear()
        try:
            with mock.patch.object(
                env_support.subprocess,
                "run",
                return_value=SimpleNamespace(returncode=0),
            ) as run:
                self.assertTrue(
                    env_support._bwrap_pid_namespace_probe("/fake/bwrap-eins")
                )
                self.assertTrue(
                    env_support._bwrap_pid_namespace_probe("/fake/bwrap-eins")
                )
                self.assertTrue(
                    env_support._bwrap_pid_namespace_probe("/fake/bwrap-zwei")
                )
            self.assertEqual(2, run.call_count)
        finally:
            env_support._bwrap_pid_namespace_probe.cache_clear()

    def test_failed_or_timed_out_namespace_probe_is_retried(self):
        env_support._bwrap_pid_namespace_probe.cache_clear()
        try:
            with mock.patch.object(
                env_support.subprocess,
                "run",
                side_effect=[
                    subprocess.TimeoutExpired(cmd="bwrap", timeout=5),
                    SimpleNamespace(returncode=1),
                    SimpleNamespace(returncode=0),
                    SimpleNamespace(returncode=1),
                ],
            ) as run:
                self.assertFalse(
                    env_support._bwrap_pid_namespace_probe("/fake/bwrap-retry")
                )
                self.assertFalse(
                    env_support._bwrap_pid_namespace_probe("/fake/bwrap-retry")
                )
                self.assertTrue(
                    env_support._bwrap_pid_namespace_probe("/fake/bwrap-retry")
                )
                # Nach dem Erfolg ist der Pfad dauerhaft gecacht.
                self.assertTrue(
                    env_support._bwrap_pid_namespace_probe("/fake/bwrap-retry")
                )
            self.assertEqual(3, run.call_count)
        finally:
            env_support._bwrap_pid_namespace_probe.cache_clear()


if __name__ == "__main__":
    unittest.main()
