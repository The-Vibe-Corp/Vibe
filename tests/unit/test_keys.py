"""Schlüsselverwaltung: AES-GCM-Vektoren und Vault.

Aufruf: python3 -m unittest tests.unit.test_keys -v
"""


# ===========================================================================
# Unabhängige Unit-Tests für das Arbeitspaket „Key Management“ (``vibe keys``)
# ===========================================================================

import base64
import contextlib
import inspect
import io
import json
import os
import stat
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock
from tests.unit.fixture_support import cleanup_temporary

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "src"))

from vibe import vibe_keys, vibe_opencode  # noqa: E402

# GH-419: Injizierbare OpenCode-Store-Naht. Der Vertrag nennt die Naht
# ("injectable command runner, defaulting to vibe_opencode.run_command"),
# aber keinen Parameternamen; die Helfer unten akzeptieren die plausiblen
# Namen und patchen zusätzlich ``vibe_opencode.run_command``. Die Produktion
# muss den Default zur Aufrufzeit über ``vibe_opencode.run_command`` auflösen,
# sonst greift die Patch-Seite nicht (siehe Tester-Bericht zu GH-419).
OPENCODE_RUNNER_NAMES = (
    "opencode_runner",
    "command_runner",
    "store_runner",
    "opencode_command_runner",
    "credential_runner",
)
KEEP_STORE_NAMES = ("keep_store", "keep_opencode_store", "keep_credential_store")


def _kwargs_for(function, candidates):
    """Übergibt ``candidates`` nur unter Namen, die die Funktion annimmt."""
    try:
        parameters = inspect.signature(function).parameters
    except (TypeError, ValueError):
        return dict(candidates)
    accepted = {}
    for name, value in candidates.items():
        if name in parameters:
            accepted[name] = value
    return accepted


def _unavailable_store(argv, *args, **kwargs):
    """Attrappe eines OpenCode ohne ``auth import`` (Eltern-Hilfe, Exit 0)."""
    argv = [str(part) for part in argv]
    if "--help" in argv:
        return 0, "Usage: opencode auth [list|logout]"
    return 1, "unknown auth command"


class FakeOpenCodeStore:
    """Zustandsbehaftete Attrappe des OpenCode-Credential-Stores (GH-419).

    Vertrag wie ``vibe_opencode.run_command``: ``(exitcode, output)``;
    das Geheimnis kommt nur über ``stdin`` herein und wird nie in argv
    oder Ausgaben gespiegelt. Die Liste folgt dem belegten Format von
    ``opencode auth list --standalone --format json``.
    """

    def __init__(self, credentials=(), supported=True, import_adds=True,
                 import_code=0, logout_code=0):
        self.credentials = [dict(item) for item in credentials]
        self.supported = supported
        self.import_adds = import_adds
        self.import_code = import_code
        self.logout_code = logout_code
        self.calls = []

    def __call__(self, argv, *args, **kwargs):
        argv = [str(part) for part in argv]
        stdin = kwargs.get("stdin", kwargs.get("input"))
        if stdin is None and len(args) >= 3:
            stdin = args[2]
        self.calls.append({"argv": argv, "stdin": stdin, "kwargs": kwargs})
        tail = argv[1:]
        if tail[:2] == ["auth", "import"] and "--help" in tail:
            if self.supported:
                return 0, "import credentials exported by auth export\nUsage: opencode auth import"
            return 0, "Usage: opencode auth [list|logout]\nCommands: list, logout"
        if tail[:2] == ["auth", "list"]:
            grouped = {}
            order = []
            for credential in self.credentials:
                integration = credential["integration"]
                if integration not in grouped:
                    grouped[integration] = {
                        "id": integration,
                        "name": integration,
                        "connections": [],
                    }
                    order.append(integration)
                grouped[integration]["connections"].append({
                    "type": "credential",
                    "id": credential["id"],
                    "label": credential["label"],
                    "method": "key",
                })
            return 0, json.dumps([grouped[name] for name in order])
        if tail[:2] == ["auth", "logout"]:
            if self.logout_code:
                return self.logout_code, "logout failed"
            integration = tail[tail.index("--standalone") + 1] if "--standalone" in tail else ""
            credential_id = tail[-1]
            self.credentials = [
                item for item in self.credentials
                if not (item["integration"] == integration and item["id"] == credential_id)
            ]
            return 0, "removed"
        if tail[:2] == ["auth", "import"]:
            if self.import_code:
                return self.import_code, "import failed"
            text = stdin.decode("utf-8") if isinstance(stdin, (bytes, bytearray)) else str(stdin or "")
            records = json.loads(text) if text.strip() else []
            for record in records:
                known = {item["id"] for item in self.credentials}
                if record.get("id") in known or not self.import_adds:
                    continue
                self.credentials.append({
                    "integration": record["integrationID"],
                    "id": record["id"],
                    "label": record.get("label", ""),
                })
            return 0, "imported"
        return 1, "unexpected argv: " + " ".join(argv)

    def calls_for(self, *prefix):
        return [call for call in self.calls if call["argv"][1:1 + len(prefix)] == list(prefix)]

    def vibe_credentials(self):
        return [item for item in self.credentials if item["label"] == "vibe"]


class TestAP23Keys(unittest.TestCase):
    """Vertragsfälle aus ``docs/features/AP23.md`` für ``bin/vibe_keys.py``."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name)
        self.state = self.tmp / "state"
        self.state.mkdir()
        self.vault = self.state / "keys.json"
        self.env = {"VIBE_KEYS_VAULT_KEY": base64.b64encode(os.urandom(32)).decode()}
        self.secret = b"ghp_test_secret_for_ap23_0000000001"
        # GH-419: Sync berührt den OpenCode-Store; die bestehenden Fälle
        # bleiben hermetisch hinter einer funktionierenden Attrappe, damit
        # kein echter opencode-Prozess und kein Nutzerspeicher entsteht.
        self.store = FakeOpenCodeStore()
        self._store_patch = mock.patch.object(
            vibe_opencode, "run_command", self.store)
        self._store_patch.start()
        self.addCleanup(self._store_patch.stop)

    def tearDown(self):
        cleanup_temporary(self._tmp)

    @staticmethod
    def _text(value):
        """Wandelt bytes nach str (Masken-Prüfung auf bytes- und str-Wert)."""
        if isinstance(value, (bytes, bytearray)):
            return value.decode()
        return str(value)

    # ------------------------------------------------------------------ A) AES-GCM

    def test_aes_128_gcm_empty_vector(self):
        key = bytes(16)
        nonce = bytes(12)
        ciphertext, tag = vibe_keys.aes_gcm_encrypt(key, nonce, b"")
        self.assertEqual(tag, bytes.fromhex("58e2fccefa7e3061367f1d57a4e7455a"))
        self.assertEqual(vibe_keys.aes_gcm_decrypt(key, nonce, ciphertext, tag), b"")

    def test_aes_128_gcm_one_block_vector(self):
        key = bytes(16)
        nonce = bytes(12)
        plaintext = bytes(16)
        ciphertext, tag = vibe_keys.aes_gcm_encrypt(key, nonce, plaintext)
        self.assertEqual(ciphertext, bytes.fromhex("0388dace60b6a392f328c2b971b2fe78"))
        self.assertEqual(tag, bytes.fromhex("ab6e47d42cec13bdf53a67b21257bddf"))
        self.assertEqual(vibe_keys.aes_gcm_decrypt(key, nonce, ciphertext, tag), plaintext)

    def test_aes_gcm_roundtrip_256(self):
        key = os.urandom(32)
        for payload in (b"", b"ghp_abc123", os.urandom(1024)):
            nonce = os.urandom(12)
            ciphertext, tag = vibe_keys.aes_gcm_encrypt(key, nonce, payload)
            self.assertEqual(vibe_keys.aes_gcm_decrypt(key, nonce, ciphertext, tag), payload)

    def test_aes_gcm_tamper_detected(self):
        key = os.urandom(32)
        nonce = os.urandom(12)
        payload = b"integrity-check-payload"
        ciphertext, tag = vibe_keys.aes_gcm_encrypt(key, nonce, payload)
        tampered = bytearray(ciphertext)
        tampered[0] ^= 0x01
        self.assertIsNone(vibe_keys.aes_gcm_decrypt(key, nonce, bytes(tampered), tag))
        wrong_tag = bytes([tag[0] ^ 0x01]) + tag[1:]
        self.assertIsNone(vibe_keys.aes_gcm_decrypt(key, nonce, ciphertext, wrong_tag))
        self.assertIsNone(vibe_keys.aes_gcm_decrypt(key, nonce, ciphertext, bytes(len(tag))))

    def test_aes_gcm_aad_bound(self):
        key = os.urandom(32)
        nonce = os.urandom(12)
        payload = b"aad-bound-payload"
        ciphertext, tag = vibe_keys.aes_gcm_encrypt(key, nonce, payload, aad=b"ctx-1")
        self.assertEqual(vibe_keys.aes_gcm_decrypt(key, nonce, ciphertext, tag, aad=b"ctx-1"), payload)
        self.assertIsNone(vibe_keys.aes_gcm_decrypt(key, nonce, ciphertext, tag, aad=b"ctx-2"))
        ciphertext2, tag2 = vibe_keys.aes_gcm_encrypt(key, nonce, payload)
        self.assertEqual(vibe_keys.aes_gcm_decrypt(key, nonce, ciphertext2, tag2, aad=b""), payload)
        self.assertIsNone(vibe_keys.aes_gcm_decrypt(key, nonce, ciphertext2, tag2, aad=b"ctx-1"))

    # ------------------------------------------------------------------ B) Vault / Einträge

    def test_vault_key_env(self):
        raw = os.urandom(32)
        env = {"VIBE_KEYS_VAULT_KEY": base64.b64encode(raw).decode()}
        key = vibe_keys.vault_key(environ=env)
        self.assertEqual(len(key), 32)
        self.assertEqual(key, raw)

    def test_vault_key_missing(self):
        with self.assertRaises(Exception) as ctx:
            vibe_keys.vault_key(environ={})
        self.assertIn("VIBE_KEYS_VAULT_KEY", str(ctx.exception))

    def test_add_entry_persists_and_encrypts(self):
        entry = vibe_keys.add_entry(self.state, "n", "p", self.secret, environ=self.env)
        self.assertEqual(entry["name"], "n")
        self.assertEqual(entry["provider"], "p")
        self.assertTrue(entry["id"])
        vault_text = self.vault.read_text()
        json.loads(vault_text)  # muss gültiges JSON sein
        self.assertNotIn(self.secret.decode(), vault_text)
        self.assertEqual(stat.S_IMODE(os.stat(self.vault).st_mode), 0o600)

    def test_add_entry_requires_key(self):
        with self.assertRaises(Exception):
            vibe_keys.add_entry(self.state, "n", "p", self.secret, environ={})

    def test_add_entry_duplicate_rejected(self):
        vibe_keys.add_entry(self.state, "n", "p", self.secret, environ=self.env)
        with self.assertRaises(Exception):
            vibe_keys.add_entry(self.state, "n", "p2", b"another-secret-value-12345", environ=self.env)

    def test_list_entries_masks(self):
        vibe_keys.add_entry(self.state, "n", "p", self.secret, environ=self.env)
        vibe_keys.add_entry(self.state, "m", "q", b"ab", environ=self.env)
        entries = vibe_keys.list_entries(self.state, environ=self.env)
        by_name = {e["name"]: e for e in entries}
        self.assertEqual(set(by_name), {"n", "m"})
        for name, value, provider in (("n", self.secret, "p"), ("m", b"ab", "q")):
            entry = by_name[name]
            self.assertEqual(entry["provider"], provider)
            masked = self._text(entry["masked"])
            plain = self._text(value)
            self.assertNotEqual(masked, plain)
            self.assertIn(str(len(value)), masked)
            self.assertIn(self._text(value[:3]), masked)

    def test_list_entries_empty_ok(self):
        self.assertEqual(vibe_keys.list_entries(self.state, environ=self.env), [])
        self.assertEqual(vibe_keys.list_entries(self.state), [])

    def test_select_and_selected_entry(self):
        vibe_keys.add_entry(self.state, "n", "p", self.secret, environ=self.env)
        selected = vibe_keys.select_entry(self.state, "n", environ=self.env)
        self.assertEqual(selected["name"], "n")
        self.assertIsNotNone(vibe_keys.selected_entry(self.state))
        self.assertEqual(vibe_keys.selected_entry(self.state)["name"], "n")

    def test_select_unknown_rejected(self):
        vibe_keys.add_entry(self.state, "n", "p", self.secret, environ=self.env)
        with self.assertRaises(Exception):
            vibe_keys.select_entry(self.state, "missing", environ=self.env)

    def test_remove_entry_clears_selection(self):
        vibe_keys.add_entry(self.state, "n", "p", self.secret, environ=self.env)
        vibe_keys.select_entry(self.state, "n", environ=self.env)
        ok, message = vibe_keys.remove_entry(self.state, "n", environ=self.env)
        self.assertTrue(ok)
        self.assertIsNone(vibe_keys.selected_entry(self.state))
        self.assertEqual(vibe_keys.list_entries(self.state, environ=self.env), [])

    def test_remove_unknown(self):
        vibe_keys.add_entry(self.state, "n", "p", self.secret, environ=self.env)
        ok, message = vibe_keys.remove_entry(self.state, "missing", environ=self.env)
        self.assertFalse(ok)

    # ------------------------------------------------------------------ C) Harness-Sync (opencode)

    def _write_auth(self, auth_path, data):
        auth_path = Path(auth_path)
        auth_path.parent.mkdir(parents=True, exist_ok=True)
        auth_path.write_text(json.dumps(data))

    def _read_auth(self, auth_path):
        return json.loads(Path(auth_path).read_text())

    def test_sync_opencode_writes_auth_json(self):
        vibe_keys.add_entry(self.state, "n", "p", self.secret, environ=self.env)
        vibe_keys.select_entry(self.state, "n", environ=self.env)
        auth_path = self.tmp / "opencode" / "auth.json"
        ok, message = vibe_keys.sync(self.state, "opencode", environ=self.env, auth_path=auth_path)
        self.assertTrue(ok)
        data = self._read_auth(auth_path)
        self.assertIn("p", data)
        self.assertIn(self._text(self.secret), json.dumps(data["p"]))
        self.assertFalse(any(".tmp" in f.name for f in auth_path.parent.iterdir()))

    def test_sync_opencode_preserves_other_providers(self):
        auth_path = self.tmp / "opencode2" / "auth.json"
        self._write_auth(auth_path, {"other": {"key": "other-key"}})
        vibe_keys.add_entry(self.state, "n", "p", self.secret, environ=self.env)
        vibe_keys.select_entry(self.state, "n", environ=self.env)
        ok, message = vibe_keys.sync(self.state, "opencode", environ=self.env, auth_path=auth_path)
        self.assertTrue(ok)
        data = self._read_auth(auth_path)
        self.assertIn("p", data)
        self.assertIn("other", data)

    def test_sync_empty_selection_noop(self):
        auth_path = self.tmp / "opencode3" / "auth.json"
        ok, message = vibe_keys.sync(self.state, "opencode", environ=self.env, auth_path=auth_path)
        self.assertTrue(ok)
        self.assertFalse(auth_path.exists())

    def test_sync_pi_unsupported(self):
        vibe_keys.add_entry(self.state, "n", "p", self.secret, environ=self.env)
        vibe_keys.select_entry(self.state, "n", environ=self.env)
        ok, message = vibe_keys.sync(self.state, "pi", environ=self.env, auth_path=self.tmp / "pi" / "auth.json")
        self.assertFalse(ok)
        self.assertIn("pi", str(message).lower())

    def test_sync_requires_vault_key(self):
        vibe_keys.add_entry(self.state, "n", "p", self.secret, environ=self.env)
        vibe_keys.select_entry(self.state, "n", environ=self.env)
        ok, message = vibe_keys.sync(self.state, "opencode", environ={}, auth_path=self.tmp / "opencode4" / "auth.json")
        self.assertFalse(ok)
        self.assertIn("vault", str(message).lower())

    def test_sync_reset_removes_provider(self):
        auth_path = self.tmp / "opencode5" / "auth.json"
        self._write_auth(auth_path, {"other": {"key": "other-key"}})
        vibe_keys.add_entry(self.state, "n", "p", self.secret, environ=self.env)
        vibe_keys.add_entry(self.state, "m", "q", b"other-secret-12345", environ=self.env)
        vibe_keys.select_entry(self.state, "n", environ=self.env)
        ok, _ = vibe_keys.sync(self.state, "opencode", environ=self.env, auth_path=auth_path)
        self.assertTrue(ok)
        self.assertIn("p", self._read_auth(auth_path))
        ok, _ = vibe_keys.sync_reset(self.state, "opencode", environ=self.env, auth_path=auth_path)
        self.assertTrue(ok)
        data = self._read_auth(auth_path)
        self.assertNotIn("p", data)
        self.assertIn("other", data)
        names = {e["name"] for e in vibe_keys.list_entries(self.state, environ=self.env)}
        self.assertIn("m", names)

    def test_sync_reset_without_selection(self):
        vibe_keys.add_entry(self.state, "n", "p", self.secret, environ=self.env)
        auth_path = self.tmp / "opencode6" / "auth.json"
        self._write_auth(auth_path, {"other": {"key": "other-key"}})
        ok, _ = vibe_keys.sync_reset(self.state, "opencode", environ=self.env, auth_path=auth_path)
        self.assertTrue(ok)
        self.assertIn("other", self._read_auth(auth_path))

    # ------------------------------------------------------------------ D) CLI

    def test_cli_sync_and_reset(self):
        vibe_keys.add_entry(self.state, "n", "p", self.secret, environ=self.env)
        vibe_keys.select_entry(self.state, "n", environ=self.env)
        auth_path = self.tmp / "opencode7" / "auth.json"
        rc = vibe_keys.main(["sync", "--state", str(self.state), "--harness", "opencode", "--auth-path", str(auth_path)])
        self.assertEqual(rc, 0)
        self.assertIn("p", self._read_auth(auth_path))
        rc = vibe_keys.main(["sync-reset", "--state", str(self.state), "--harness", "opencode", "--auth-path", str(auth_path)])
        self.assertEqual(rc, 0)
        self.assertNotIn("p", self._read_auth(auth_path))

    def test_cli_sync_no_selection(self):
        state2 = self.tmp / "state2"
        state2.mkdir()
        auth_path = self.tmp / "opencode8" / "auth.json"
        rc = vibe_keys.main(["sync", "--state", str(state2), "--harness", "opencode", "--auth-path", str(auth_path)])
        self.assertEqual(rc, 0)


class TestS2ServerSync(unittest.TestCase):
    """GH-290/S2: optionaler OpenCode-Serverweg ohne Netz und echten Server.

    ``server_request`` ist eine Attrappe: sie protokolliert Aufrufe und
    liefert vorbereitete Antworten. Der Tresor bleibt echt, aber liegt in
    einem temporären Zustandsordner mit künstlichem Schlüssel.
    """

    SERVER = "http://127.0.0.1:4096"
    PASSWORD = "s2pw"
    PROVIDER = "p"
    SECRET = b"ghp_s2_placeholder_secret_000001"

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.state = self.root / "state"
        self.state.mkdir()
        self.auth_path = self.root / "opencode" / "auth.json"
        self.environ = {
            "VIBE_KEYS_VAULT_KEY": base64.b64encode(os.urandom(32)).decode("ascii")
        }
        # GH-419: Der Store-Pfad ist verfügbar nur über die Attrappe "nicht
        # unterstützt" – nur dann darf der dokumentierte Server-Fallback
        # laufen, den diese Klasse prüft. Ohne diese Naht würde ein
        # installiertes opencode auf dem Entwicklungsrechner den POST
        # verdrängen oder in den echten Nutzerspeicher schreiben.
        self._store_patch = mock.patch.object(
            vibe_opencode, "run_command", _unavailable_store)
        self._store_patch.start()
        self.addCleanup(self._store_patch.stop)
        vibe_keys.add_entry(
            self.state, "n", self.PROVIDER, self.SECRET, environ=self.environ
        )
        vibe_keys.select_entry(self.state, "n", environ=self.environ)
        self.addCleanup(cleanup_temporary, self.tmp)

    def server(self, answers):
        """Attrappe mit protokollierten Aufrufen und fester Antwortfolge."""
        calls = []
        remaining = list(answers)

        def request(method, url, password, body):
            calls.append((method, url, password, body))
            if not remaining:
                return 200, b"[]"
            return remaining.pop(0)

        return request, calls

    @staticmethod
    def body_text(body):
        return body.decode("utf-8") if isinstance(body, (bytes, bytearray)) else str(body)

    def sync(self, answers, **extra):
        request, calls = self.server(answers)
        result = vibe_keys.sync(
            self.state,
            "opencode",
            environ=self.environ,
            auth_path=self.auth_path,
            server_url=self.SERVER,
            server_password=self.PASSWORD,
            server_request=request,
            **extra,
        )
        return result, calls

    def test_server_sync_posts_credential_and_keeps_auth_json(self):
        """Vorbedingung: ausgewählter Tresoreintrag, Server antwortet 200.

        Aktion: ``sync`` mit server_url. Erwartung: genau ein POST auf
        ``/api/credential`` mit dem dokumentierten JSON-Body, weiterhin eine
        gefüllte auth.json und kein Secret in Ergebnis oder Meldung.
        """
        (ok, message), calls = self.sync([(200, b'{"id":"cred-1"}')])

        self.assertTrue(ok, message)
        self.assertEqual(1, len(calls))
        method, url, password, body = calls[0]
        self.assertEqual("POST", method)
        self.assertEqual(self.SERVER + "/api/credential", url)
        self.assertEqual(self.PASSWORD, password)
        payload = json.loads(self.body_text(body))
        self.assertEqual(self.PROVIDER, payload["integrationID"])
        self.assertEqual("vibe", payload["label"])
        self.assertEqual("key", payload["value"]["type"])
        self.assertEqual(self.SECRET.decode(), payload["value"]["key"])
        self.assertIs(True, payload["activate"])
        data = json.loads(self.auth_path.read_text(encoding="utf-8"))
        self.assertEqual(self.SECRET.decode(), data[self.PROVIDER]["key"])
        self.assertNotIn(self.SECRET.decode(), message)
        self.assertNotIn(self.SECRET.decode(), json.dumps((ok, message)))

    def test_server_404_is_success_with_hint_and_auth_json_stays(self):
        """Vorbedingung: älterer OpenCode ohne ``/api/credential``."""
        (ok, message), calls = self.sync([(404, b"not found")])

        self.assertTrue(ok, message)
        self.assertEqual("POST", calls[0][0])
        self.assertTrue(message)
        self.assertIn("404", message)
        self.assertNotIn(self.SECRET.decode(), message)
        self.assertTrue(self.auth_path.exists())

    def test_server_500_fails_without_echoing_secret_or_response(self):
        """Vorbedingung: Serverfehler, dessen Rumpf das Secret enthält."""
        body = ("internal error: " + self.SECRET.decode()).encode("utf-8")
        (ok, message), _calls = self.sync([(500, body)])

        self.assertFalse(ok)
        self.assertIn("500", message)
        self.assertNotIn(self.SECRET.decode(), message)
        self.assertNotIn("internal error", message)

    def test_reset_deletes_only_vibe_credentials_and_hides_response_body(self):
        """Vorbedingung: Serverliste mit einem Vibe- und einem fremden Eintrag.

        Aktion: ``sync_reset`` mit server_url. Erwartung: GET der Liste und
        genau ein DELETE für den Eintrag mit passender ``integrationID`` und
        ``label == 'vibe'``; der fremde Eintrag desselben Providers bleibt.
        """
        self.auth_path.parent.mkdir(parents=True, exist_ok=True)
        self.auth_path.write_text(
            json.dumps({self.PROVIDER: {"type": "api", "key": self.SECRET.decode()}}),
            encoding="utf-8",
        )
        listing = [
            {"id": "cred-vibe", "integrationID": self.PROVIDER, "label": "vibe"},
            {"id": "cred-other", "integrationID": self.PROVIDER, "label": "manually-added"},
        ]
        server, calls = self.server([
            (200, (self.SECRET.decode() + " " + json.dumps(listing)).encode("utf-8")),
            (200, b"ok"),
        ])
        ok, message = vibe_keys.sync_reset(
            self.state,
            "opencode",
            environ=self.environ,
            auth_path=self.auth_path,
            server_url=self.SERVER,
            server_password=self.PASSWORD,
            server_request=server,
        )

        self.assertTrue(ok, message)
        self.assertEqual("GET", calls[0][0])
        self.assertEqual(self.SERVER + "/api/credential", calls[0][1])
        deletes = [call for call in calls if call[0] == "DELETE"]
        self.assertEqual(1, len(deletes), repr(calls))
        self.assertEqual(
            self.SERVER + "/api/credential/cred-vibe", deletes[0][1]
        )
        self.assertNotIn(self.SECRET.decode(), message)
        self.assertNotIn("manually-added", message)
        self.assertNotIn(self.PROVIDER, json.loads(
            self.auth_path.read_text(encoding="utf-8")
        ))

    def test_cli_reads_password_from_file_and_never_prints_it(self):
        """Vorbedingung: Passwortdatei statt Passwort in argv.

        Aktion: CLI ``sync`` mit ``--server-url`` und
        ``--server-password-file``; der dokumentierte Standard-Serveraufruf
        wird durch eine Attrappe ersetzt. Erwartung: das Passwort kommt beim
        Server an und erscheint weder in argv noch in der Ausgabe.
        """
        password_file = self.root / "server.password"
        password_file.write_text(self.PASSWORD + "\n", encoding="utf-8")
        request, calls = self.server([(200, b'{"id":"cred-1"}')])
        patched = None
        for name in (
            "server_request",
            "_server_request",
            "opencode_server_request",
            "http_request",
        ):
            if hasattr(vibe_keys, name):
                patched = mock.patch.object(vibe_keys, name, request)
                break
        if patched is None:
            self.fail("Kein dokumentierter Standard-Serveraufruf in vibe_keys vorhanden")

        argv = [
            "sync",
            "--state", str(self.state),
            "--harness", "opencode",
            "--auth-path", str(self.auth_path),
            "--server-url", self.SERVER,
            "--server-password-file", str(password_file),
        ]
        output = io.StringIO()
        with patched, mock.patch.dict(os.environ, self.environ), contextlib.redirect_stdout(output):
            code = vibe_keys.main(argv)

        self.assertEqual(0, code, output.getvalue())
        self.assertEqual(1, len(calls))
        self.assertEqual(self.PASSWORD, calls[0][2])
        self.assertNotIn(self.PASSWORD, output.getvalue())
        self.assertNotIn(self.PASSWORD, " ".join(argv))

    def test_missing_vault_key_stays_an_error_with_server_url(self):
        """Vorbedingung: Tresorschlüssel fehlt, server_url ist gesetzt."""
        request, calls = self.server([])
        ok, message = vibe_keys.sync(
            self.state,
            "opencode",
            environ={},
            runner=lambda command: type("R", (), {"stdout": ""})(),
            auth_path=self.auth_path,
            server_url=self.SERVER,
            server_password=self.PASSWORD,
            server_request=request,
        )

        self.assertFalse(ok)
        self.assertIn("Vault", message)
        self.assertEqual([], calls, "Ohne Schlüssel darf kein Serveraufruf erfolgen")
        self.assertNotIn(self.SECRET.decode(), message)


class TestVaultKeyBootstrap(unittest.TestCase):
    """GH-314: Ein fehlender Tresorschlüssel blockiert das Speichern im Erststart.

    Ohne ``VIBE_KEYS_VAULT_KEY`` und ohne OS-Schlüsselbund darf der Erststart
    nicht in einer deaktivierten Schaltfläche enden: Vibe legt einmalig einen
    lokalen Tresorschlüssel an und verwendet ihn danach wieder.
    """

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.state = Path(self._tmp.name)

    def tearDown(self):
        cleanup_temporary(self._tmp)

    def _write_file_key(self, key):
        path = self.state / vibe_keys.FILE_KEY_NAME
        path.write_text(base64.b64encode(key).decode() + "\n", encoding="utf-8")
        os.chmod(path, 0o600)
        return path

    def test_file_key_is_used_without_env_and_keyring(self):
        key = os.urandom(32)
        self._write_file_key(key)
        self.assertEqual(vibe_keys.vault_key(environ={}, state_dir=self.state), key)

    def test_env_key_wins_over_file_key(self):
        self._write_file_key(os.urandom(32))
        raw = os.urandom(32)
        env = {"VIBE_KEYS_VAULT_KEY": base64.b64encode(raw).decode()}
        self.assertEqual(vibe_keys.vault_key(environ=env, state_dir=self.state), raw)

    def test_ensure_creates_private_file_key_without_keyring(self):
        source = vibe_keys.ensure_vault_key(self.state, environ={})
        self.assertEqual("file", source)
        path = self.state / vibe_keys.FILE_KEY_NAME
        self.assertTrue(path.exists())
        self.assertEqual(stat.S_IMODE(os.stat(path).st_mode), 0o600)
        self.assertEqual(32, len(vibe_keys.vault_key(environ={}, state_dir=self.state)))

    def test_ensure_reuses_existing_key(self):
        key = os.urandom(32)
        self._write_file_key(key)
        self.assertEqual("existing", vibe_keys.ensure_vault_key(self.state, environ={}))
        self.assertEqual(key, vibe_keys.vault_key(environ={}, state_dir=self.state))

    def test_ensure_reuses_a_valid_env_key_without_a_file_key(self):
        env = {vibe_keys.ENV_KEY: base64.b64encode(os.urandom(32)).decode("ascii")}
        self.assertEqual("existing", vibe_keys.ensure_vault_key(self.state, environ=env))
        self.assertFalse((self.state / vibe_keys.FILE_KEY_NAME).exists())

    def _assert_invalid_env_key_is_not_replaced(self, raw, fragment):
        calls = []

        def runner(command, **kwargs):
            calls.append((command, kwargs))
            return type("Result", (), {"stdout": ""})()

        env = {vibe_keys.ENV_KEY: raw}
        with mock.patch.object(vibe_keys.shutil, "which", return_value="/usr/bin/secret-tool"):
            with self.assertRaises(ValueError) as ctx:
                vibe_keys.ensure_vault_key(self.state, environ=env, runner=runner)
        self.assertIn(vibe_keys.ENV_KEY, str(ctx.exception))
        self.assertIn(fragment, str(ctx.exception))
        self.assertFalse((self.state / vibe_keys.FILE_KEY_NAME).exists())
        self.assertEqual([], calls, "ungültiger Umgebungsschlüssel löst keinen Keyring-Zugriff aus")

    def test_ensure_rejects_malformed_env_key(self):
        self._assert_invalid_env_key_is_not_replaced("!!!kein-base64!!!", "Base64")

    def test_ensure_rejects_wrong_length_env_key(self):
        raw = base64.b64encode(b"too-short").decode("ascii")
        self._assert_invalid_env_key_is_not_replaced(raw, "32 Bytes")

    def test_ensure_tightens_the_parent_directory(self):
        os.chmod(self.state, 0o755)
        vibe_keys.ensure_vault_key(self.state, environ={})
        self.assertEqual(0o700, stat.S_IMODE(os.stat(self.state).st_mode))

    def test_ensure_stores_in_keyring_when_available(self):
        calls = []

        def runner(command, **kwargs):
            calls.append((command, kwargs))
            return type("Result", (), {"stdout": ""})()

        with mock.patch.object(vibe_keys.shutil, "which", return_value="/usr/bin/secret-tool"):
            source = vibe_keys.ensure_vault_key(
                self.state, environ={}, runner=runner
            )
        self.assertEqual("keyring", source)
        self.assertFalse((self.state / vibe_keys.FILE_KEY_NAME).exists())
        self.assertEqual(2, len(calls))
        lookup_command, lookup_kwargs = calls[0]
        store_command, store_kwargs = calls[1]
        self.assertEqual("lookup", lookup_command[1])
        self.assertEqual({}, lookup_kwargs, "Lesezugriffe übergeben kein input")
        self.assertIn("store", store_command)
        self.assertIn(vibe_keys.KEYRING_SERVICE, store_command)
        secret = store_kwargs.get("input")
        self.assertIsInstance(secret, str)
        self.assertEqual(32, len(base64.b64decode(secret, validate=True)))

    def test_ensure_refuses_to_orphan_existing_entries(self):
        env = {"VIBE_KEYS_VAULT_KEY": base64.b64encode(os.urandom(32)).decode()}
        vibe_keys.add_entry(self.state, "n", "p", b"secret", environ=env)
        with self.assertRaises(ValueError) as ctx:
            vibe_keys.ensure_vault_key(self.state, environ={})
        self.assertIn("VIBE_KEYS_VAULT_KEY", str(ctx.exception))
        self.assertFalse((self.state / vibe_keys.FILE_KEY_NAME).exists())

    def test_add_entry_works_with_bootstrapped_file_key(self):
        vibe_keys.ensure_vault_key(self.state, environ={})
        entry = vibe_keys.add_entry(self.state, "n", "p", b"secret", environ={})
        self.assertEqual("n", entry["name"])
        names = {item["name"] for item in vibe_keys.list_entries(self.state, environ={})}
        self.assertEqual({"n"}, names)

    def test_file_key_wins_over_an_available_keyring(self):
        """Die Reihenfolge ist Umgebung → Datei → Keyring, auch wenn dieser lesbar wäre."""
        file_key = os.urandom(32)
        self._write_file_key(file_key)
        calls = []

        def runner(command):
            calls.append(command)
            return type("Result", (), {"stdout": base64.b64encode(os.urandom(32)).decode()})()

        with mock.patch.object(vibe_keys.shutil, "which", return_value="/usr/bin/secret-tool"):
            key = vibe_keys.vault_key(environ={}, runner=runner, state_dir=self.state)

        self.assertEqual(file_key, key)
        self.assertEqual([], calls, "der Keyring darf bei vorhandener Datei nicht konsultiert werden")

    def test_ensure_falls_back_to_file_when_keyring_store_fails(self):
        """Ein fehlgeschlagener Keyring-Schreibzugang blockiert den Erststart nicht."""
        def runner(command, **kwargs):
            if "store" in command:
                raise OSError("keyring nicht beschreibbar")
            return type("Result", (), {"stdout": ""})()

        with mock.patch.object(vibe_keys.shutil, "which", return_value="/usr/bin/secret-tool"):
            source = vibe_keys.ensure_vault_key(self.state, environ={}, runner=runner)

        self.assertEqual("file", source)
        self.assertTrue((self.state / vibe_keys.FILE_KEY_NAME).exists())

    def test_select_and_sync_work_with_bootstrapped_file_key(self):
        """Auch select und der Harness-Sync entschlüsseln mit dem Datei-Schlüssel."""
        vibe_keys.ensure_vault_key(self.state, environ={})
        vibe_keys.add_entry(self.state, "n", "p", b"secret", environ={})
        vibe_keys.select_entry(self.state, "n", environ={})

        session = json.loads((self.state / vibe_keys.SESSION_NAME).read_text(encoding="utf-8"))
        self.assertEqual("n", session["name"])
        self.assertEqual(b"secret", base64.b64decode(session["secret"]))

        auth_path = self.state / "auth.json"
        with mock.patch.object(vibe_opencode, "run_command", FakeOpenCodeStore()):
            ok, _message = vibe_keys.sync(
                self.state, "opencode", environ={}, auth_path=auth_path
            )
        self.assertTrue(ok)
        self.assertEqual("secret", json.loads(auth_path.read_text())["p"]["key"])


class TestGH419OpenCodeStoreSync(unittest.TestCase):
    """GH-419: Der Schlüssel muss im Store landen, den OpenCode liest.

    Vorbedingung je Fall: ein Tresoreintrag für ``opencode-go`` ist gewählt,
    der OpenCode-Store ist die zustandsbehaftete Attrappe oben (kein echter
    Prozess, kein echtes HOME). Erwartung: alte ``vibe``-Credentials werden
    zuerst entfernt, der neue Schlüssel geht als JSON auf stdin an
    ``auth import``, die Rückmeldung über ``auth list`` bestätigt den
    Anbieter, und das Geheimnis steht nie in argv oder Meldung.
    """

    PROVIDER = "opencode-go"
    SECRET = b"ghp_dummy_store_secret_419_000001"

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(cleanup_temporary, self.tmp)
        self.root = Path(self.tmp.name)
        self.state = self.root / "state"
        self.state.mkdir()
        self.auth_path = self.root / "opencode" / "auth.json"
        self.environ = {
            "VIBE_KEYS_VAULT_KEY": base64.b64encode(os.urandom(32)).decode("ascii")
        }
        vibe_keys.add_entry(
            self.state, "go", self.PROVIDER, self.SECRET, environ=self.environ
        )
        vibe_keys.select_entry(self.state, "go", environ=self.environ)

    @staticmethod
    def _server(answers):
        calls = []
        remaining = list(answers)

        def request(method, url, password, body):
            calls.append((method, url, password, body))
            return remaining.pop(0) if remaining else (200, b"[]")

        return request, calls

    def sync_with(self, store, **extra):
        kwargs = _kwargs_for(
            vibe_keys.sync, {name: store for name in OPENCODE_RUNNER_NAMES})
        kwargs.update(extra)
        with mock.patch.object(vibe_opencode, "run_command", store):
            return vibe_keys.sync(
                self.state, "opencode", environ=self.environ,
                auth_path=self.auth_path, **kwargs)

    def reset_with(self, store, keep_store=False, **extra):
        kwargs = _kwargs_for(
            vibe_keys.sync_reset, {name: store for name in OPENCODE_RUNNER_NAMES})
        keep_kwargs = _kwargs_for(
            vibe_keys.sync_reset,
            {name: keep_store for name in KEEP_STORE_NAMES})
        kwargs.update(keep_kwargs)
        kwargs.update(extra)
        with mock.patch.object(vibe_opencode, "run_command", store):
            return vibe_keys.sync_reset(
                self.state, "opencode", environ=self.environ,
                auth_path=self.auth_path, **kwargs)

    def assert_secret_only_on_stdin(self, store, message):
        self.assertNotIn(self.SECRET.decode(), str(message))
        for call in store.calls:
            self.assertNotIn(self.SECRET.decode(), " ".join(call["argv"]), repr(call))

    def test_sync_registers_key_in_store_after_removing_old_vibe_credentials(self):
        store = FakeOpenCodeStore(credentials=[
            {"integration": self.PROVIDER, "id": "cred-old-go", "label": "vibe"},
            {"integration": "anthropic", "id": "cred-old-other", "label": "vibe"},
            {"integration": self.PROVIDER, "id": "cred-manual", "label": "hand"},
        ])

        ok, message = self.sync_with(store)

        self.assertTrue(ok, message)
        # auth.json bleibt für ältere Versionen erhalten.
        data = json.loads(self.auth_path.read_text(encoding="utf-8"))
        self.assertEqual(self.SECRET.decode(), data[self.PROVIDER]["key"])
        self.assertEqual("api", data[self.PROVIDER]["type"])
        # Zuerst alle vibe-Credentials (jeder Anbieter), dann genau ein Import.
        imports = store.calls_for("auth", "import")
        # Die Hilfe-Abfrage trägt ebenfalls "auth import"; der echte Import
        # ist der Aufruf ohne --help.
        real_imports = [c for c in imports if "--help" not in c["argv"]]
        self.assertEqual(1, len(real_imports), repr(store.calls))
        logouts = store.calls_for("auth", "logout")
        removed = {(c["argv"][-2], c["argv"][-1]) for c in logouts}
        self.assertEqual(
            {(self.PROVIDER, "cred-old-go"), ("anthropic", "cred-old-other")},
            removed, repr(store.calls))
        def position(call):
            # Identität statt Gleichheit: zwei ``auth list``-Aufrufe sind
            # als Dicts gleich, ``list.index`` fände immer den ersten.
            return next(i for i, item in enumerate(store.calls) if item is call)

        logout_indexes = [position(c) for c in logouts]
        self.assertLess(max(logout_indexes), position(real_imports[0]))
        # Der Schlüssel steht nur im stdin-JSON des Imports.
        stdin = real_imports[0]["stdin"]
        text = stdin.decode("utf-8") if isinstance(stdin, (bytes, bytearray)) else str(stdin or "")
        records = json.loads(text)
        self.assertEqual(1, len(records))
        record = records[0]
        self.assertTrue(record.get("id"), "Die Import-ID ist Pflicht")
        self.assertEqual(self.PROVIDER, record["integrationID"])
        self.assertEqual("vibe", record["label"])
        self.assertEqual("key", record["value"]["type"])
        self.assertEqual(self.SECRET.decode(), record["value"]["key"])
        self.assert_secret_only_on_stdin(store, message)
        # Verifikation: Liste vor und nach dem Import, neuer Eintrag sichtbar,
        # fremder manueller Eintrag unangetastet.
        lists = store.calls_for("auth", "list")
        self.assertGreaterEqual(len(lists), 2, repr(store.calls))
        self.assertGreater(position(lists[-1]), position(real_imports[0]),
                           "Die Verifikationsliste muss NACH dem Import laufen")
        remaining = {(c["integration"], c["id"], c["label"]) for c in store.credentials}
        self.assertIn((self.PROVIDER, "cred-manual", "hand"), remaining)
        self.assertIn((self.PROVIDER, record["id"], "vibe"), remaining)
        self.assertEqual(1, len(store.vibe_credentials()))

    def test_sync_fails_when_opencode_does_not_report_the_provider_after_import(self):
        store = FakeOpenCodeStore(import_adds=False)

        ok, message = self.sync_with(store)

        self.assertFalse(ok)
        self.assertTrue(message)
        self.assertIn(self.PROVIDER, message)
        self.assert_secret_only_on_stdin(store, message)
        # Die Legacy-Datei wurde trotzdem geschrieben (unverändertes Verhalten).
        self.assertTrue(self.auth_path.exists())

    def test_sync_without_supported_store_and_without_server_keeps_auth_json(self):
        """Altes OpenCode ohne Import-Unterstützung: auth.json bleibt der Weg.

        Erwartung: kein Importversuch (Erkennung über den Hilfeinhalt, nicht
        den Exit-Code), ``auth.json`` wird geschrieben und die Meldung wirft
        das Geheimnis nicht aus. ``ok`` bleibt wie beim Server-404-Hinweis
        wahr; falls die Umsetzung hier ``false`` mit Warnung wählt, ist das
        eine Vertragsfrage für den Orchestrator (Tester-Bericht, Punkt d).
        """
        store = FakeOpenCodeStore(supported=False)

        ok, message = self.sync_with(store)

        self.assertTrue(ok, message)
        # Erkennung über den Hilfeinhalt: die Abfrage muss stattgefunden
        # haben, auch wenn sie den Import ablehnt.
        self.assertTrue(
            [c for c in store.calls_for("auth", "import") if "--help" in c["argv"]],
            "Keine Hilfe-Abfrage zur Store-Erkennung: " + repr(store.calls))
        self.assertEqual([], [c for c in store.calls_for("auth", "import")
                              if "--help" not in c["argv"]])
        data = json.loads(self.auth_path.read_text(encoding="utf-8"))
        self.assertEqual(self.SECRET.decode(), data[self.PROVIDER]["key"])
        self.assert_secret_only_on_stdin(store, message)

    def test_server_fallback_only_when_store_is_unavailable(self):
        store = FakeOpenCodeStore(supported=False)
        request, calls = self._server([(200, b'{"id":"cred-1"}')])

        ok, message = self.sync_with(
            store, server_url="http://127.0.0.1:4096", server_password="pw",
            server_request=request)

        self.assertTrue(ok, message)
        self.assertEqual(1, len(calls))
        self.assertEqual("POST", calls[0][0])
        self.assertTrue(
            [c for c in store.calls_for("auth", "import") if "--help" in c["argv"]],
            "Keine Hilfe-Abfrage zur Store-Erkennung: " + repr(store.calls))
        self.assertEqual([], [c for c in store.calls_for("auth", "import")
                              if "--help" not in c["argv"]])
        self.assertNotIn(self.SECRET.decode(), message)

    def test_server_fallback_also_when_the_import_fails(self):
        store = FakeOpenCodeStore(import_code=1)
        request, calls = self._server([(200, b'{"id":"cred-1"}')])

        ok, message = self.sync_with(
            store, server_url="http://127.0.0.1:4096", server_password="pw",
            server_request=request)

        self.assertTrue(ok, message)
        self.assertEqual(1, len(calls))
        self.assertEqual("POST", calls[0][0])
        # Der Fallback läuft erst nach einem gescheiterten Importversuch.
        self.assertEqual(
            1, len([c for c in store.calls_for("auth", "import")
                    if "--help" not in c["argv"]]), repr(store.calls))
        self.assert_secret_only_on_stdin(store, message)

    def test_no_server_call_when_the_store_succeeds(self):
        store = FakeOpenCodeStore()
        request, calls = self._server([(500, b"must not be called")])

        ok, message = self.sync_with(
            store, server_url="http://127.0.0.1:4096", server_password="pw",
            server_request=request)

        self.assertTrue(ok, message)
        self.assertEqual([], calls)
        self.assertEqual(1, len(store.vibe_credentials()))

    def _seed_auth_json_and_store(self, store):
        self.auth_path.parent.mkdir(parents=True, exist_ok=True)
        self.auth_path.write_text(json.dumps({
            self.PROVIDER: {"type": "api", "key": self.SECRET.decode()},
            "other": {"type": "api", "key": "other-key"},
        }), encoding="utf-8")
        # Die Sitzungsdatei gehört zur Ausgangslage; ein früherer Reset im
        # selben Fall hat sie gelöscht, daher hier frisch (neu) anlegen
        # statt ihre Existenz vorauszusetzen.
        vibe_keys.select_entry(self.state, "go", environ=self.environ)
        self.assertTrue((self.state / vibe_keys.SESSION_NAME).exists())

    def test_sync_reset_removes_all_vibe_store_credentials_and_cleans_up(self):
        store = FakeOpenCodeStore(credentials=[
            {"integration": self.PROVIDER, "id": "cred-go", "label": "vibe"},
            {"integration": "anthropic", "id": "cred-other", "label": "vibe"},
            {"integration": self.PROVIDER, "id": "cred-manual", "label": "hand"},
        ])
        self._seed_auth_json_and_store(store)

        ok, message = self.reset_with(store)

        self.assertTrue(ok, message)
        self.assertEqual([], store.vibe_credentials())
        self.assertIn((self.PROVIDER, "cred-manual", "hand"),
                      {(c["integration"], c["id"], c["label"]) for c in store.credentials})
        data = json.loads(self.auth_path.read_text(encoding="utf-8"))
        self.assertNotIn(self.PROVIDER, data)
        self.assertIn("other", data)
        self.assertFalse((self.state / vibe_keys.SESSION_NAME).exists())
        self.assert_secret_only_on_stdin(store, message)

    def test_sync_reset_with_keep_store_keeps_store_but_still_cleans_up(self):
        # Gegenprobe im selben Fall: ohne --keep-store wird derselbe
        # Store-Eintrag entfernt (sonst wäre "behalten" inhaltslos).
        probe = FakeOpenCodeStore(credentials=[
            {"integration": self.PROVIDER, "id": "cred-go", "label": "vibe"},
        ])
        self._seed_auth_json_and_store(probe)
        ok_probe, _ = self.reset_with(probe, keep_store=False)
        self.assertTrue(ok_probe)
        self.assertEqual([], probe.vibe_credentials())
        probe_data = json.loads(self.auth_path.read_text(encoding="utf-8"))
        self.assertNotIn(self.PROVIDER, probe_data)
        self.assertFalse((self.state / vibe_keys.SESSION_NAME).exists())

        store = FakeOpenCodeStore(credentials=[
            {"integration": self.PROVIDER, "id": "cred-go", "label": "vibe"},
        ])
        self._seed_auth_json_and_store(store)

        ok, message = self.reset_with(store, keep_store=True)

        self.assertTrue(ok, message)
        self.assertEqual([], store.calls_for("auth", "logout"))
        self.assertEqual(1, len(store.vibe_credentials()))
        data = json.loads(self.auth_path.read_text(encoding="utf-8"))
        self.assertNotIn(self.PROVIDER, data)
        self.assertFalse((self.state / vibe_keys.SESSION_NAME).exists())

    def test_sync_reset_with_keep_store_does_not_reset_server_credentials(self):
        """GH-419 Runde 5: ``--keep-store`` schützt auch den Serverweg.

        Vorbedingung: Store-Credential vorhanden, Server-URL gesetzt und
        Server-Attrappe protokolliert jeden Aufruf. Erwartung bei
        ``keep_store=True``: kein Server-Reset (null Aufrufe – der
        Server-POST schreibt in dieselbe ``opencode.db``, die der
        Läufer-Reset mit ``--keep-store`` gerade erhalten muss) und kein
        CLI-Store-Logout; auth.json-Eintrag und Sitzungsdatei werden wie
        bisher entfernt. Fehlerfall: Der Server-Reset löscht die
        Registrierung, die der Store-Logout verschont.
        """
        store = FakeOpenCodeStore(credentials=[
            {"integration": self.PROVIDER, "id": "cred-go", "label": "vibe"},
        ])
        self._seed_auth_json_and_store(store)
        listing = [
            {"id": "cred-go", "integrationID": self.PROVIDER, "label": "vibe"},
        ]
        request, calls = self._server([
            (200, json.dumps(listing).encode("utf-8")),
            (200, b"ok"),
        ])

        ok, message = self.reset_with(
            store, keep_store=True,
            server_url="http://127.0.0.1:4096", server_password="pw",
            server_request=request)

        self.assertTrue(ok, message)
        self.assertEqual([], calls)
        self.assertEqual([], store.calls_for("auth", "logout"))
        self.assertEqual(1, len(store.vibe_credentials()))
        data = json.loads(self.auth_path.read_text(encoding="utf-8"))
        self.assertNotIn(self.PROVIDER, data)
        self.assertFalse((self.state / vibe_keys.SESSION_NAME).exists())

    def test_sync_reset_without_keep_store_still_resets_server_credentials(self):
        """Gegenprobe: Ohne ``keep_store`` läuft der Server-Reset weiter.

        Vorbedingung wie oben, aber ``keep_store=False``. Erwartung:
        genau ein GET der Credential-Liste und ein DELETE des
        ``vibe``-Eintrags über den Server, dazu der CLI-Store-Logout;
        auth.json-Eintrag und Sitzungsdatei sind entfernt. Dieses
        Verhalten muss unverändert bleiben (siehe auch
        ``TestS2ServerSync.test_reset_deletes_only_vibe_credentials...``).
        """
        store = FakeOpenCodeStore(credentials=[
            {"integration": self.PROVIDER, "id": "cred-go", "label": "vibe"},
        ])
        self._seed_auth_json_and_store(store)
        listing = [
            {"id": "cred-go", "integrationID": self.PROVIDER, "label": "vibe"},
            {"id": "cred-other", "integrationID": self.PROVIDER,
             "label": "manually-added"},
        ]
        request, calls = self._server([
            (200, json.dumps(listing).encode("utf-8")),
            (200, b"ok"),
        ])

        ok, message = self.reset_with(
            store, keep_store=False,
            server_url="http://127.0.0.1:4096", server_password="pw",
            server_request=request)

        self.assertTrue(ok, message)
        self.assertEqual("GET", calls[0][0])
        deletes = [call for call in calls if call[0] == "DELETE"]
        self.assertEqual(1, len(deletes), repr(calls))
        self.assertEqual(
            "http://127.0.0.1:4096/api/credential/cred-go", deletes[0][1])
        self.assertEqual([], store.vibe_credentials())
        data = json.loads(self.auth_path.read_text(encoding="utf-8"))
        self.assertNotIn(self.PROVIDER, data)
        self.assertFalse((self.state / vibe_keys.SESSION_NAME).exists())
        self.assert_secret_only_on_stdin(store, message)

    def test_cli_sync_reset_keep_store_flag(self):
        store = FakeOpenCodeStore(credentials=[
            {"integration": self.PROVIDER, "id": "cred-go", "label": "vibe"},
        ])
        self._seed_auth_json_and_store(store)

        with mock.patch.object(vibe_opencode, "run_command", store):
            rc = vibe_keys.main([
                "sync", "--reset", "--keep-store",
                "--state", str(self.state), "--harness", "opencode",
                "--auth-path", str(self.auth_path),
            ])

        self.assertEqual(0, rc)
        self.assertEqual(1, len(store.vibe_credentials()))
        data = json.loads(self.auth_path.read_text(encoding="utf-8"))
        self.assertNotIn(self.PROVIDER, data)
        self.assertFalse((self.state / vibe_keys.SESSION_NAME).exists())

    def test_cli_sync_reset_without_keep_store_removes_store_credentials(self):
        store = FakeOpenCodeStore(credentials=[
            {"integration": self.PROVIDER, "id": "cred-go", "label": "vibe"},
        ])
        self._seed_auth_json_and_store(store)

        with mock.patch.object(vibe_opencode, "run_command", store):
            rc = vibe_keys.main([
                "sync-reset",
                "--state", str(self.state), "--harness", "opencode",
                "--auth-path", str(self.auth_path),
            ])

        self.assertEqual(0, rc)
        self.assertEqual([], store.vibe_credentials())

    def test_remove_entry_unregisters_the_provider_store_credential(self):
        store = FakeOpenCodeStore(credentials=[
            {"integration": self.PROVIDER, "id": "cred-go", "label": "vibe"},
            {"integration": "anthropic", "id": "cred-other", "label": "vibe"},
            {"integration": self.PROVIDER, "id": "cred-manual", "label": "hand"},
        ])
        kwargs = _kwargs_for(
            vibe_keys.remove_entry, {name: store for name in OPENCODE_RUNNER_NAMES})

        with mock.patch.object(vibe_opencode, "run_command", store):
            ok, message = vibe_keys.remove_entry(
                self.state, "go", environ=self.environ, **kwargs)

        self.assertTrue(ok, message)
        # Erfolg ohne Warnung: die Meldung bleibt unverändert, wenn die
        # Store-Abmeldung gelingt (GH-419 Runde 5, Gegenprobe zum
        # Warnfall unten).
        self.assertEqual("Eintrag 'go' entfernt", message)
        self.assertEqual([], vibe_keys.list_entries(self.state, environ=self.environ))
        remaining = {(c["integration"], c["id"], c["label"]) for c in store.credentials}
        self.assertNotIn((self.PROVIDER, "cred-go", "vibe"), remaining)
        # Nur der Anbieter des entfernten Eintrags wird abgemeldet; der
        # Vertragswortlaut ("removed entry's provider") ist an dieser Stelle
        # enger als beim vollen sync_reset – siehe Tester-Bericht, Punkt d.
        self.assertIn(("anthropic", "cred-other", "vibe"), remaining)
        self.assertIn((self.PROVIDER, "cred-manual", "hand"), remaining)

    def test_remove_entry_still_succeeds_when_the_store_unregister_fails(self):
        """GH-419 Runde 5: Fehlgeschlagene Store-Abmeldung wird sichtbar.

        Vorbedingung: Der Store-Logout scheitert (Exit 1). Erwartung: Der
        Eintrag ist entfernt und das Ergebnis bleibt Erfolg, aber die
        Meldung trägt die sichtbare Warnung, dass OpenCode den Anbieter
        möglicherweise noch hält – statt des stillen Erfolgs wie bisher.
        Wortlaut der Warnung ist hier festgeschrieben:
        ``; Achtung: OpenCode meldet den Anbieter noch nicht ab``.
        """
        store = FakeOpenCodeStore(
            credentials=[
                {"integration": self.PROVIDER, "id": "cred-go", "label": "vibe"},
            ],
            logout_code=1,
        )
        kwargs = _kwargs_for(
            vibe_keys.remove_entry, {name: store for name in OPENCODE_RUNNER_NAMES})

        with mock.patch.object(vibe_opencode, "run_command", store):
            ok, message = vibe_keys.remove_entry(
                self.state, "go", environ=self.environ, **kwargs)

        self.assertTrue(ok, message)
        self.assertEqual(
            "Eintrag 'go' entfernt; "
            "Achtung: OpenCode meldet den Anbieter noch nicht ab",
            message,
        )
        self.assertEqual([], vibe_keys.list_entries(self.state, environ=self.environ))


if __name__ == "__main__":
    unittest.main()
