"""Plattformerkennung für die Sandbox (ON-3, Greifen #134).

Der Test simuliert Linux mit und ohne bubblewrap, Windows mit und ohne WSL,
macOS und eine unbekannte Plattform. ``vibe_sandbox.platform_state`` erhält
alle Umgebungswerte injiziert; es wird kein echtes bwrap, kein reales
Betriebssystem und keine persönliche Konfiguration verwendet.

Aufruf: python3 -m unittest tests.unit.test_sandbox_platform -v
"""

import sys
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
SRC = REPO / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from vibe import vibe_sandbox  # noqa: E402

STATE_VALUES = frozenset({
    "linux_bwrap",
    "linux_no_bwrap",
    "windows_no_wsl",
    "windows_wsl",
    "macos",
    "other",
})
RESULT_KEYS = frozenset({"system", "wsl", "available", "bwrap", "state"})


def _which_bwrap(name):
    return "/usr/bin/bwrap" if name == "bwrap" else None


def _which_none(_name):
    return None


class PlatformStateTest(unittest.TestCase):
    """Five simulated platforms; no real binary or host OS is consulted."""

    def _state(self, system, environ=None, which=_which_none):
        return vibe_sandbox.platform_state(
            environ={} if environ is None else environ,
            system=system,
            which=which,
        )

    def test_linux_with_bwrap_is_available(self):
        result = self._state("Linux", which=_which_bwrap)

        self.assertEqual("linux_bwrap", result["state"])
        self.assertTrue(result["available"])
        self.assertTrue(result["bwrap"])

    def test_linux_without_bwrap_is_unavailable_but_has_a_guided_state(self):
        result = self._state("Linux")

        self.assertEqual("linux_no_bwrap", result["state"])
        self.assertFalse(result["available"])
        self.assertFalse(result["bwrap"])

    def test_windows_without_wsl_is_unavailable(self):
        result = self._state("Windows")

        self.assertEqual("windows_no_wsl", result["state"])
        self.assertFalse(result["available"])
        self.assertFalse(result["wsl"])

    def test_windows_with_wsl_is_unavailable_but_recognized(self):
        environ = {"WSL_DISTRO_NAME": "Ubuntu", "WSLENV": "1", "IS_WSL": "1"}
        result = self._state("Windows", environ=environ)

        self.assertEqual("windows_wsl", result["state"])
        self.assertFalse(result["available"])
        self.assertTrue(result["wsl"])

    def test_macos_is_unavailable(self):
        result = self._state("Darwin")

        self.assertEqual("macos", result["state"])
        self.assertFalse(result["available"])

    def test_unknown_platform_is_unavailable(self):
        result = self._state("FreeBSD")

        self.assertEqual("other", result["state"])
        self.assertFalse(result["available"])

    def test_every_simulation_has_the_full_contract_shape(self):
        cases = (
            ("Linux", {}, _which_bwrap),
            ("Linux", {}, _which_none),
            ("Windows", {}, _which_none),
            ("Windows", {"WSL_DISTRO_NAME": "Ubuntu"}, _which_none),
            ("Darwin", {}, _which_none),
            ("Plan9", {}, _which_none),
        )
        for system, environ, which in cases:
            with self.subTest(system=system, environ=environ):
                result = self._state(system, environ, which)
                self.assertEqual(RESULT_KEYS, set(result))
                self.assertIn(result["state"], STATE_VALUES)
                self.assertIsInstance(result["available"], bool)
                self.assertIsInstance(result["wsl"], bool)

    def test_unavailable_platforms_are_never_reported_as_off(self):
        cases = (
            ("Linux", {}, _which_none, "linux_no_bwrap"),
            ("Windows", {}, _which_none, "windows_no_wsl"),
            ("Windows", {"WSL_DISTRO_NAME": "Ubuntu"}, _which_none, "windows_wsl"),
            ("Darwin", {}, _which_none, "macos"),
            ("FreeBSD", {}, _which_none, "other"),
        )
        for system, environ, which, state in cases:
            with self.subTest(system=system, environ=environ):
                result = self._state(system, environ, which)

                self.assertFalse(result["available"])
                # Die Guided-Transition wird über den Zustand gewählt, nicht
                # über ein "off" und nicht über "available".
                self.assertEqual(state, result["state"])
                self.assertNotIn("off", result["state"].lower())
                self.assertNotIn("off", str(result["bwrap"]).lower())


if __name__ == "__main__":
    unittest.main()
