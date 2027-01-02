"""ON-2/S2: Serverargumente für den Key-Sync ohne echten Server.

``vibe_runner._key_sync_server_args`` entscheidet nur anhand der Konfiguration
und des gepatchten ``server_is_up``. Es gibt keine Netzwerk- oder
Prozessaufrufe; das Kennwort bleibt in einer temporären Datei bzw. im
Konfigurationsfeld und darf nie in einem Rückgabewert auftauchen.

Aufruf: python3 -m unittest tests.unit.test_key_sync_server_args -v
"""

import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock
from tests.unit.fixture_support import cleanup_temporary

REPO = Path(__file__).resolve().parents[2]
SRC = REPO / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from vibe import vibe_runner  # noqa: E402


class KeySyncServerArgsTest(unittest.TestCase):
    """Hermetische Fälle zur Serveroptionen-Hilfsfunktion."""

    PASSWORD = "s2key"  # kurzer Platzhalter, kein Scanner-Treffer

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.password_file = str(self.root / "server.password")
        Path(self.password_file).write_text(self.PASSWORD + "\n", encoding="utf-8")
        self.addCleanup(cleanup_temporary, self.tmp)

    def config(self, private_server=0, port=4096, password_file=""):
        return SimpleNamespace(
            private_server=private_server,
            opencode_port=port,
            password_file=password_file,
            opencode_server_password=self.PASSWORD,
        )

    @staticmethod
    def summary(server_args=None):
        return SimpleNamespace(server_args=server_args or [])

    def args(self, config, summary, up):
        with mock.patch.object(vibe_runner, "server_is_up", return_value=up):
            return vibe_runner._key_sync_server_args(config, summary)

    def assert_password_hidden(self, options):
        self.assertNotIn(self.PASSWORD, repr(options))
        for item in options:
            self.assertNotIn(self.PASSWORD, str(item))

    def test_no_reachable_server_returns_no_options(self):
        """Vorbedingung: kein privater Server, kein gemeinsamer Server.

        Erwartung: leere Liste, damit der Sync den Dateiweg unverändert nutzt.
        """
        options = self.args(self.config(), self.summary(), up=False)

        self.assertEqual([], options)
        self.assert_password_hidden(options)

    def test_private_server_url_and_password_file_are_passed(self):
        """Vorbedingung: privater Server mit URL in ``summary.server_args``."""
        config = self.config(private_server=1, password_file=self.password_file)
        summary = self.summary(["--server", "http://127.0.0.1:4123/"])

        options = self.args(config, summary, up=False)

        self.assertEqual(
            ["--server-url", "http://127.0.0.1:4123",
             "--server-password-file", self.password_file],
            options,
        )
        self.assert_password_hidden(options)

    def test_shared_server_port_is_used_without_private_url(self):
        """Vorbedingung: privat gewünscht, aber keine URL; Server antwortet."""
        config = self.config(private_server=1, port=4111,
                             password_file=self.password_file)

        options = self.args(config, self.summary(), up=True)

        self.assertEqual(
            ["--server-url", "http://127.0.0.1:4111",
             "--server-password-file", self.password_file],
            options,
        )
        self.assert_password_hidden(options)

    def test_without_password_file_only_the_url_is_passed(self):
        """Vorbedingung: erreichbarer Server, aber keine Passwortdatei."""
        config = self.config(private_server=1, port="4099", password_file="")

        options = self.args(config, self.summary(), up=True)

        self.assertEqual(["--server-url", "http://127.0.0.1:4099"], options)
        self.assert_password_hidden(options)


if __name__ == "__main__":
    unittest.main()
