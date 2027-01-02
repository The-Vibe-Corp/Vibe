"""Unit tests for the assistant bubblewrap sandbox (GH-307).

Run: python3 -m unittest tests.unit.test_assistant_sandbox -v

Scope: unit level only.  Mount derivation, the central path policy, the
JSONL audit log, assistant permission rules and the status/check fail-closed
contract.  Browser/e2e sandbox behaviour is covered separately.

Every fixture uses a temporary HOME, a temporary Vibe workspace and a fake
bwrap executable.  No personal project, no production runtime and no real
bubblewrap run is used.
"""

import contextlib
import importlib
import json
import os
import stat
import sys
import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from unittest import mock
from tests.unit.fixture_support import cleanup_temporary

REPO = Path(__file__).resolve().parents[2]
SRC = REPO / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from vibe import vibe_agent_rules, vibe_paths, vibe_projects  # noqa: E402

from tests.unit import env_support  # noqa: E402

AUDIT_FILE = "assistant-audit.jsonl"
ON_VALUES = ("on", "true", "1", "yes")
OFF_VALUES = ("off", "false", "0", "no")


def load_module(name):
    """Import a package module by its short name."""
    return importlib.import_module("vibe." + name)


class TempHomeFixture(unittest.TestCase):
    """Isolated HOME, workspace, install, runtime and fake tools."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(cleanup_temporary, self.tmp)
        self.root = Path(self.tmp.name)

        self.home = self.root / "home"
        self.workspace = self.root / "VibeCode"
        self.install = self.root / "install"
        self.runtime = self.root / "vibe-logs"
        self.state = self.root / "state"
        self.toolbin = self.root / "bin"
        for folder in (
            self.home,
            self.workspace,
            self.install,
            self.runtime,
            self.state,
            self.toolbin,
        ):
            folder.mkdir(parents=True, exist_ok=True)

        # A harmless fake executable stands in for bwrap/opencode/vibe.  Tests
        # that need "no bwrap" clear VIBE_BWRAP explicitly; no real sandbox is
        # ever executed here.
        for name in ("bwrap", "opencode", "vibe"):
            tool = self.toolbin / name
            tool.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
            tool.chmod(0o755)

        self.environ = env_support.isolated_environ(
            HOME=str(self.home),
            VIBE=str(self.workspace),
            VIBE_INSTALL=str(self.install),
            VIBE_RUNTIME=str(self.runtime),
            VIBE_STATE=str(self.state),
            XDG_CONFIG_HOME=str(self.home / ".config"),
            VIBE_BWRAP=str(self.toolbin / "bwrap"),
            VIBE_ASSISTANT_SANDBOX="auto",
            PATH=str(self.toolbin) + os.pathsep + os.environ.get("PATH", ""),
        )
        self.environ.pop("VIBE_SANDBOX_ACTIVE", None)

        env_patch = mock.patch.dict(os.environ, self.environ, clear=True)
        env_patch.start()
        self.addCleanup(env_patch.stop)

        # vibe_projects.roots() reads vibe_paths.current(); pin it to the temp
        # paths so no personal configuration can leak into the derivation.
        self.paths = vibe_paths.resolve(environ=self.environ)
        current_patch = mock.patch.object(
            vibe_paths, "current", return_value=self.paths
        )
        current_patch.start()
        self.addCleanup(current_patch.stop)

        self.prepare_vibe_layout()

    def prepare_vibe_layout(self):
        """A small but complete Vibe layout, including secret-looking entries."""
        self.opencode_config = self.home / ".config" / "opencode"
        self.make_dirs(self.opencode_config / "agents")
        self.write(self.opencode_config / "opencode.json", "{}\n")
        self.write(
            self.opencode_config / "agents" / "assistant.md",
            "---\ndescription: test\n---\nPrompt\n",
        )
        for name in (".ssh", ".gnupg", ".aws"):
            self.write(self.home / name / "secret", "SECRET-" + name + "\n")
        self.write(self.home / ".config" / "other" / "token", "TOKEN\n")

        self.write(self.install / "bin" / "vibe", "#!/bin/sh\nexit 0\n")
        self.write(
            self.install / "templates" / "generic" / ".vibe" / "project.env",
            "TYPE=generic\n",
        )

        self.project_a = self.workspace / "alpha"
        self.project_b = self.workspace / "beta"
        self.write(self.project_a / "README.md", "alpha\n")
        self.ticket_a = self.project_a / ".vibe" / "tickets.json"
        self.write(self.ticket_a, '{"tickets": []}\n')
        self.write(self.project_b / "README.md", "beta\n")

    def make_dirs(self, *paths):
        for path in paths:
            path.mkdir(parents=True, exist_ok=True)

    def write(self, path, text="x\n"):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        return path

    def set_extra_roots(self, *roots):
        self.write(
            self.state / "vibe.json",
            json.dumps({"roots": [str(root) for root in roots]}),
        )

    def no_bwrap(self):
        self.environ["VIBE_BWRAP"] = ""
        os.environ["VIBE_BWRAP"] = ""

    @contextlib.contextmanager
    def env_overrides(self, **values):
        values = {key: str(value) for key, value in values.items()}
        with mock.patch.dict(os.environ, values):
            yield dict(self.environ, **values)

    def status(self, **values):
        with self.env_overrides(**values) as environ:
            return self._assistant.status(paths=self.paths, environ=environ)

    def check(self, **values):
        with self.env_overrides(**values) as environ:
            return self._assistant.check(paths=self.paths, environ=environ)


# ---------------------------------------------------------------------------
# 1. Mount derivation
# ---------------------------------------------------------------------------


class MountSpecTest(TempHomeFixture):
    def setUp(self):
        super().setUp()
        self._assistant = load_module("vibe_assistant")

    def mounts(self, **kwargs):
        kwargs.setdefault("paths", self.paths)
        kwargs.setdefault("environ", self.environ)
        kwargs.setdefault("runtime", self.runtime)
        kwargs.setdefault(
            "scratch", self._assistant.scratch_dir(runtime=self.runtime)
        )
        return self._assistant.mount_spec(**kwargs)

    def test_dynamic_project_roots_are_derived_from_vibe_roots(self):
        self.assertIn(str(self.workspace), {m.target for m in self.mounts()})

        extra = self.root / "extra-root"
        self.write(extra / "gamma" / "README.md", "gamma\n")
        self.set_extra_roots(extra)

        targets = {m.target for m in self.mounts()}
        self.assertIn(str(extra), targets)
        self.assertNotIn(str(self.root / "not-a-root"), targets)

    def test_install_opencode_config_and_roots_are_read_only(self):
        by_target = {m.target: m for m in self.mounts()}
        for path in (self.install, self.opencode_config, self.workspace):
            with self.subTest(path=path):
                self.assertIn(str(path), by_target)
                self.assertEqual(by_target[str(path)].mode, "ro")
                self.assertEqual(by_target[str(path)].source, str(path))

    def test_runtime_scratch_and_existing_ticket_store_are_read_write(self):
        by_target = {m.target: m for m in self.mounts()}
        scratch = self._assistant.scratch_dir(runtime=self.runtime)
        for path in (self.runtime, scratch, self.ticket_a):
            with self.subTest(path=path):
                self.assertIn(str(path), by_target)
                self.assertEqual(by_target[str(path)].mode, "rw")

        # Only projects that actually have a ticket store get the file bind.
        self.assertNotIn(str(self.project_b / ".vibe" / "tickets.json"), by_target)

    def test_symlinked_ticket_store_never_exposes_the_secret(self):
        """A ``.vibe/tickets.json`` pointing at a secret is not a writable bind.

        ``os.path.isfile`` follows symlinks, so a naive derivation would bind
        the private key itself as a read-write ticket store.  Either fail
        closed with ``ValueError`` or drop that store entirely.
        """
        secret = self.home / ".ssh" / "id_rsa"
        self.write(secret, "PRIVATE KEY\n")
        linked_store = self.project_b / ".vibe" / "tickets.json"
        linked_store.parent.mkdir(parents=True, exist_ok=True)
        linked_store.symlink_to(secret)

        try:
            mounts = self.mounts()
        except ValueError:
            return  # Fail closed is an accepted outcome.

        secret_real = os.path.realpath(str(secret))
        for mount in mounts:
            with self.subTest(mount=mount):
                self.assertNotEqual(os.path.realpath(mount.source), secret_real)
                self.assertNotEqual(os.path.realpath(mount.target), secret_real)
        targets = {mount.target for mount in mounts}
        sources = {mount.source for mount in mounts}
        self.assertNotIn(str(linked_store), targets)
        self.assertNotIn(str(linked_store), sources)

    def test_home_and_secret_entries_are_never_mounted(self):
        targets = {m.target for m in self.mounts()}
        self.assertNotIn(str(self.home), targets)
        for name in (".ssh", ".gnupg", ".aws"):
            secret = str(self.home / name)
            with self.subTest(name=name):
                self.assertFalse(
                    any(target == secret or target.startswith(secret + os.sep)
                        for target in targets),
                    "Geheimverzeichnis wurde eingebunden: " + secret,
                )
        config = str(self.home / ".config")
        self.assertNotIn(config, targets)
        other = str(self.home / ".config" / "other")
        self.assertFalse(
            any(target == other or target.startswith(other + os.sep)
                for target in targets)
        )
        self.assertIn(str(self.opencode_config), targets)

    def test_mount_spec_refuses_a_root_containing_home_or_a_deny_entry(self):
        """A project root must not expose $HOME or a deny root through a bind.

        Both the temporary workspace root (which contains HOME) and HOME
        itself (which contains ~/.ssh) are injected as if they came from
        ``vibe roots``.  Mounting either would hand the assistant the whole
        home directory; the spec must fail closed with a named root.
        """
        for offending in (self.root, self.home):
            with self.subTest(root=offending):
                environ = dict(self.environ, VIBE=str(offending))
                offending_paths = vibe_paths.resolve(environ=environ)
                with mock.patch.object(
                    vibe_paths, "current", return_value=offending_paths
                ), mock.patch.object(
                    vibe_projects, "roots", return_value=[str(offending)]
                ):
                    with self.assertRaises(ValueError) as caught:
                        self._assistant.mount_spec(
                            paths=offending_paths,
                            environ=environ,
                            runtime=self.runtime,
                            scratch=self._assistant.scratch_dir(
                                runtime=self.runtime
                            ),
                        )
                message = str(caught.exception)
                self.assertTrue(message.strip(), "Die Ausnahme hat keine Begründung")
                self.assertTrue(
                    str(offending) in message
                    or os.path.realpath(str(offending)) in message,
                    "Fehlermeldung nennt die beanstandete Wurzel nicht: " + message,
                )
                self.assertTrue(
                    any(
                        token in message.lower()
                        for token in (
                            "home",
                            "ssh",
                            "verweig",
                            "denied",
                            "abgelehnt",
                            "enthaelt",
                            "enthält",
                            "contains",
                        )
                    ),
                    "Fehlermeldung nennt keinen Grund: " + message,
                )

    def test_mounts_are_deduplicated_and_order_is_deterministic(self):
        first = self.mounts()
        self.assertEqual(first, self.mounts())
        keys = [(m.target, m.mode) for m in first]
        self.assertEqual(len(keys), len(set(keys)))

        extra = self.root / "extra-root"
        self.write(extra / "gamma" / "README.md", "gamma\n")
        self.set_extra_roots(extra)
        with mock.patch.object(
            vibe_projects,
            "roots",
            return_value=[str(self.workspace), str(extra), str(self.workspace)],
        ):
            ordered = self.mounts()
        with mock.patch.object(
            vibe_projects,
            "roots",
            return_value=[str(extra), str(self.workspace), str(extra)],
        ):
            reversed_order = self.mounts()
        self.assertEqual(ordered, reversed_order)
        self.assertEqual(len(ordered), len({(m.target, m.mode) for m in ordered}))

    def test_scratch_dir_lies_in_runtime_and_not_in_a_project(self):
        scratch = Path(self._assistant.scratch_dir(runtime=self.runtime))
        self.assertEqual(scratch.parent, self.runtime)
        self.assertEqual(scratch.name, "assistant-work")
        self.assertNotEqual(scratch, self.project_a)
        self.assertNotIn(self.project_a, scratch.parents)


# ---------------------------------------------------------------------------
# 2. Central path policy
# ---------------------------------------------------------------------------


class PathPolicyTest(TempHomeFixture):
    def setUp(self):
        super().setUp()
        self._assistant = load_module("vibe_assistant")
        self.read_root = self.workspace / "allowed"
        self.write_root = self.runtime / "writable"
        self.denied = self.home / ".ssh"
        self.outside = self.root / "outside"
        self.make_dirs(self.read_root / "sub", self.write_root / "sub", self.denied)
        self.write(self.read_root / "file.txt", "read\n")
        self.write(self.write_root / "file.txt", "write\n")
        self.write(self.denied / "id_rsa", "PRIVATE\n")
        self.write(self.outside / "secret.txt", "outside\n")

    def policy(self, **kwargs):
        kwargs.setdefault("read_roots", [str(self.read_root)])
        kwargs.setdefault("write_roots", [str(self.write_root)])
        kwargs.setdefault("deny_roots", [str(self.denied)])
        return self._assistant.PathPolicy(**kwargs)

    def test_allow_inside_roots_and_deny_outside(self):
        policy = self.policy()
        allowed = policy.check(str(self.read_root / "file.txt"))
        self.assertTrue(allowed["allowed"])
        self.assertEqual(allowed["path"], os.path.realpath(str(self.read_root / "file.txt")))
        self.assertIsInstance(allowed["reason"], str)
        self.assertFalse(policy.check(str(self.outside / "secret.txt"))["allowed"])
        self.assertFalse(policy.check("/etc/passwd")["allowed"])

    def test_deny_roots_win_even_inside_an_allowed_parent(self):
        policy = self._assistant.PathPolicy(
            read_roots=[str(self.home)],
            write_roots=[str(self.home)],
            deny_roots=[str(self.denied)],
        )
        self.assertTrue(policy.check(str(self.home / "ordinary"))["allowed"])
        self.assertFalse(policy.check(str(self.denied / "id_rsa"))["allowed"])
        self.assertFalse(policy.check(str(self.denied / "id_rsa"), write=True)["allowed"])

    def test_write_is_allowed_only_inside_write_roots(self):
        policy = self.policy()
        self.assertTrue(policy.check(str(self.write_root / "file.txt"), write=True)["allowed"])
        self.assertFalse(policy.check(str(self.read_root / "file.txt"), write=True)["allowed"])
        self.assertTrue(policy.check(str(self.read_root / "file.txt"))["allowed"])

    def test_dotdot_escape_is_resolved_before_the_decision(self):
        escape = os.path.join(
            str(self.read_root), "..", "..", "outside", "secret.txt"
        )
        result = self.policy().check(escape)
        self.assertFalse(result["allowed"])
        self.assertEqual(result["path"], os.path.realpath(escape))

    def test_symlink_escape_to_a_denied_dir_is_rejected(self):
        link = self.read_root / "link-to-ssh"
        link.symlink_to(self.denied, target_is_directory=True)
        target = str(link / "id_rsa")
        result = self.policy().check(target)
        self.assertFalse(result["allowed"])
        self.assertEqual(result["path"], os.path.realpath(target))

    def test_symlink_escape_to_an_unlisted_dir_is_rejected(self):
        link = self.read_root / "link-to-outside"
        link.symlink_to(self.outside, target_is_directory=True)
        target = str(link / "secret.txt")
        self.assertFalse(self.policy().check(target)["allowed"])

    def test_sibling_prefix_trick_is_not_treated_as_inside_the_root(self):
        sibling = self.root / "VibeCode-evil"
        self.write(sibling / "secret.txt", "evil\n")
        policy = self._assistant.PathPolicy(
            read_roots=[str(self.workspace)], write_roots=[], deny_roots=[]
        )
        self.assertTrue(policy.check(str(self.workspace / "README.md"))["allowed"])
        self.assertFalse(policy.check(str(sibling / "secret.txt"))["allowed"])
        self.assertFalse(policy.check(str(self.workspace / ".." / "VibeCode-evil"))["allowed"])

    def test_empty_and_invalid_paths_are_denied(self):
        policy = self.policy()
        for invalid in ("", "   ", None, "\x00"):
            with self.subTest(invalid=invalid):
                result = policy.check(invalid)
                self.assertFalse(result["allowed"])
                self.assertTrue(result["reason"])

    def test_require_raises_with_the_reason_when_denied(self):
        policy = self.policy()
        inside = str(self.read_root / "file.txt")
        self.assertEqual(policy.require(inside), os.path.realpath(inside))
        with self.assertRaises(ValueError):
            policy.require(str(self.outside / "secret.txt"))
        with self.assertRaises(ValueError):
            policy.require(str(self.denied / "id_rsa"), write=True)


class PathPolicyFromMountsTest(TempHomeFixture):
    def setUp(self):
        super().setUp()
        self._assistant = load_module("vibe_assistant")

    def test_policy_from_mounts_allows_vibe_only_and_denies_secrets(self):
        policy = self._assistant.path_policy(paths=self.paths, environ=self.environ)
        for path in (
            str(self.workspace),
            str(self.project_a / "README.md"),
            str(self.opencode_config / "opencode.json"),
            str(self.runtime),
        ):
            with self.subTest(allowed=path):
                self.assertTrue(policy.check(path)["allowed"], path)

        for path in (
            str(self.home),
            str(self.home / ".ssh" / "secret"),
            str(self.home / ".gnupg" / "secret"),
            str(self.home / ".aws" / "secret"),
            str(self.home / ".config" / "other" / "token"),
            "/etc/passwd",
        ):
            with self.subTest(denied=path):
                self.assertFalse(policy.check(path)["allowed"], path)

        self.assertTrue(policy.check(str(self.ticket_a), write=True)["allowed"])
        self.assertFalse(
            policy.check(str(self.project_a / "README.md"), write=True)["allowed"]
        )


# ---------------------------------------------------------------------------
# 3. JSONL audit log
# ---------------------------------------------------------------------------


class AuditTest(TempHomeFixture):
    def setUp(self):
        super().setUp()
        self._audit = load_module("vibe_audit")

    def test_session_id_prefers_environment_and_is_never_empty(self):
        self.assertEqual(
            self._audit.session_id(
                {"OPENCODE_SESSION_ID": "op-1", "VIBE_SESSION_ID": "v-1"}
            ),
            "op-1",
        )
        self.assertEqual(self._audit.session_id({"VIBE_SESSION_ID": "v-1"}), "v-1")
        self.assertEqual(self._audit.session_id({}), "assistant")
        for blank in ("", "   "):
            with self.subTest(blank=blank):
                self.assertEqual(
                    self._audit.session_id({"OPENCODE_SESSION_ID": blank}),
                    "assistant",
                )

    def test_record_writes_all_fields_and_entries_reads_them_back(self):
        entry = self._audit.record(
            "tool",
            tool="bash",
            args={"command": "vibe list"},
            result_size=42,
            decision="allow",
            reason="erlaubt",
            session="session-1",
            runtime=str(self.runtime),
        )
        for key in (
            "ts",
            "session",
            "event",
            "tool",
            "args",
            "result_size",
            "decision",
            "reason",
        ):
            self.assertIn(key, entry)
        self.assertEqual(entry["session"], "session-1")
        self.assertEqual(entry["event"], "tool")
        self.assertEqual(entry["tool"], "bash")
        self.assertEqual(entry["args"], {"command": "vibe list"})
        self.assertEqual(entry["result_size"], 42)
        self.assertEqual(entry["decision"], "allow")
        self.assertEqual(entry["reason"], "erlaubt")
        datetime.fromisoformat(str(entry["ts"]).replace("Z", "+00:00"))

        log = self.runtime / AUDIT_FILE
        self.assertTrue(log.is_file())
        if os.name == "posix":
            self.assertEqual(stat.S_IMODE(log.stat().st_mode), 0o600)
        stored = [json.loads(line) for line in log.read_text(encoding="utf-8").splitlines() if line.strip()]
        self.assertEqual(len(stored), 1)
        for key in (
            "ts",
            "session",
            "event",
            "tool",
            "args",
            "result_size",
            "decision",
            "reason",
        ):
            self.assertEqual(stored[0][key], entry[key], key)

        read_back = self._audit.entries(runtime=str(self.runtime))
        self.assertEqual(len(read_back), 1)
        self.assertEqual(read_back[0]["tool"], "bash")

    def test_redact_masks_nested_secrets_and_truncates_long_strings(self):
        payload = {
            "Authorization": "Bearer abc",
            "nested": {"token": "tok-1", "safe": "ok"},
            "items": [{"password": "pw-1"}, {"api_key": "key-1"}, {"apikey": "key-2"}],
            "secret": "sec-1",
            "long": "x" * 700,
        }
        clean = self._audit.redact(payload)
        text = json.dumps(clean)
        for secret in ("abc", "tok-1", "pw-1", "key-1", "key-2", "sec-1"):
            self.assertNotIn(secret, text)
        self.assertEqual(clean["Authorization"], "***")
        self.assertEqual(clean["nested"]["token"], "***")
        self.assertEqual(clean["nested"]["safe"], "ok")
        self.assertEqual(clean["items"][0]["password"], "***")
        self.assertEqual(len(clean["long"]), 500)
        for odd in (None, 5, "plain", [1, None], {"x": object()}):
            with self.subTest(odd=type(odd).__name__):
                json.dumps(self._audit.redact(odd))

    def test_record_redacts_arguments_before_writing(self):
        entry = self._audit.record(
            "deny",
            tool="read",
            args={"token": "SUPERSECRET", "path": "/tmp"},
            decision="deny",
            reason="ausserhalb der Allowlist",
            runtime=str(self.runtime),
        )
        self.assertEqual(entry["args"]["token"], "***")
        text = (self.runtime / AUDIT_FILE).read_text(encoding="utf-8")
        self.assertNotIn("SUPERSECRET", text)
        self.assertIn("ausserhalb der Allowlist", text)

    def test_redact_masks_proxy_values_and_credentials_in_urls(self):
        payload = {
            "HTTP_PROXY": "http://user:pwp1@proxy.example:8080",
            "https_proxy": "http://user:pwp2@proxy.example:8080",
            "ALL_PROXY": "socks5://user:pwp3@proxy.example:1080",
            "NO_PROXY": "localhost,.internal",
            "note": (
                "Verbindung über http://urluser:urlpass@proxy.example:8080 "
                "fehlgeschlagen"
            ),
        }
        clean = self._audit.redact(payload)
        text = json.dumps(clean)
        for key in ("HTTP_PROXY", "https_proxy", "ALL_PROXY", "NO_PROXY"):
            with self.subTest(key=key):
                self.assertEqual("***", clean[key])
        for secret in ("pwp1", "pwp2", "pwp3", "urlpass"):
            with self.subTest(secret=secret):
                self.assertNotIn(secret, text)
        self.assertIn("Verbindung", clean["note"])

    def test_record_redacts_proxy_credentials_in_args_and_error_reason(self):
        entry = self._audit.record(
            "error",
            tool="proxy",
            args={
                "HTTP_PROXY": "http://user:pwp4@proxy.example:8080",
                "https_proxy": "http://user:pwp5@proxy.example:8080",
            },
            decision="deny",
            reason=(
                "Verbindung fehlgeschlagen: "
                "http://user:pwp6@proxy.example:8080"
            ),
            runtime=str(self.runtime),
        )
        log_text = (self.runtime / AUDIT_FILE).read_text(encoding="utf-8")
        serialized = json.dumps(entry)
        for secret in ("pwp4", "pwp5", "pwp6"):
            with self.subTest(secret=secret):
                self.assertNotIn(secret, serialized)
                self.assertNotIn(secret, log_text)
        self.assertIn("Verbindung fehlgeschlagen", entry["reason"])

    def test_entries_return_last_items_oldest_first_and_skip_corrupt_lines(self):
        for index in range(3):
            self._audit.record("tool", tool="t%d" % index, runtime=str(self.runtime))
        log = self.runtime / AUDIT_FILE
        with log.open("a", encoding="utf-8") as handle:
            handle.write("{kein json\n")
        self._audit.record("tool", tool="last", runtime=str(self.runtime))

        self.assertEqual(
            [item["tool"] for item in self._audit.entries(runtime=str(self.runtime))],
            ["t0", "t1", "t2", "last"],
        )
        self.assertEqual(
            [item["tool"] for item in self._audit.entries(runtime=str(self.runtime), limit=2)],
            ["t2", "last"],
        )

    def test_record_rotates_the_log_when_it_exceeds_max_bytes(self):
        with mock.patch.object(self._audit, "MAX_BYTES", 120):
            self._audit.record(
                "tool", tool="first", args={"blob": "a" * 200}, runtime=str(self.runtime)
            )
            self._audit.record(
                "tool", tool="second", args={"blob": "b" * 200}, runtime=str(self.runtime)
            )
        log = self.runtime / AUDIT_FILE
        rotated = Path(str(log) + ".1")
        self.assertTrue(rotated.is_file(), "Die Audit-Datei wurde nicht rotiert")
        self.assertIn("first", rotated.read_text(encoding="utf-8"))
        self.assertIn("second", log.read_text(encoding="utf-8"))

    def test_write_errors_do_not_raise(self):
        blocked = self.root / "not-a-directory"
        blocked.write_text("x\n", encoding="utf-8")
        entry = self._audit.record("tool", tool="x", runtime=str(blocked))
        self.assertEqual(entry["event"], "tool")
        self.assertFalse(entry["written"])
        self.assertEqual(self._audit.entries(runtime=str(blocked)), [])


# ---------------------------------------------------------------------------
# 4. Assistant permission rules
# ---------------------------------------------------------------------------


class AssistantRulesTest(unittest.TestCase):
    READ = "/sandbox/project"
    WRITE = "/sandbox/assistant-work"

    def rules(self, read_paths=None, write_paths=None, **kwargs):
        return vibe_agent_rules.assistant_rules(
            read_paths if read_paths is not None else [self.READ],
            write_paths if write_paths is not None else [self.WRITE],
            **kwargs,
        )

    @staticmethod
    def indexes(rules, action):
        return [index for index, rule in enumerate(rules) if rule[0] == action]

    def test_every_action_starts_with_a_deny_rule(self):
        rules = self.rules()
        for action in (
            "read",
            "glob",
            "grep",
            "edit",
            "shell",
            "webfetch",
            "websearch",
            "subagent",
        ):
            with self.subTest(action=action):
                indexes = self.indexes(rules, action)
                self.assertTrue(indexes, action)
                self.assertEqual(rules[indexes[0]], (action, "*", "deny"))

    def test_read_glob_and_grep_are_scoped_to_read_paths(self):
        second = "/sandbox/second-project"
        rules = self.rules(read_paths=[self.READ, second], write_paths=[])
        for action in ("read", "glob", "grep"):
            for path in (self.READ, second):
                with self.subTest(action=action, path=path):
                    self.assertIn((action, path, "allow"), rules)
                    self.assertIn((action, path + "/**", "allow"), rules)
            self.assertNotIn((action, self.WRITE, "allow"), rules)

    def test_edit_is_scoped_to_write_paths_only(self):
        ticket = "/sandbox/tickets.json"
        rules = self.rules(read_paths=[self.READ], write_paths=[self.WRITE, ticket])
        self.assertIn(("edit", self.WRITE, "allow"), rules)
        self.assertIn(("edit", self.WRITE + "/**", "allow"), rules)
        self.assertIn(("edit", ticket, "allow"), rules)
        self.assertIn(("edit", ticket + "/**", "allow"), rules)
        self.assertNotIn(("edit", self.READ, "allow"), rules)
        self.assertNotIn(("edit", self.READ + "/**", "allow"), rules)
        deny = self.indexes(rules, "edit")[0]
        first_allow = next(
            index
            for index, rule in enumerate(rules)
            if rule[0] == "edit" and rule[2] == "allow"
        )
        self.assertLess(deny, first_allow)

    def test_shell_allows_vibe_and_only_configured_patterns(self):
        rules = self.rules()
        allowed = {rule[1] for rule in rules if rule[0] == "shell" and rule[2] == "allow"}
        self.assertIn("vibe *", allowed)
        self.assertLessEqual(allowed, {"vibe *"})

        custom = self.rules(shell_allow=("vibe *", "git status --short"))
        allowed = {rule[1] for rule in custom if rule[0] == "shell" and rule[2] == "allow"}
        self.assertEqual(allowed, {"vibe *", "git status --short"})
        self.assertNotIn(("shell", "git push *", "allow"), custom)

    def test_webfetch_websearch_and_subagent_are_always_denied(self):
        rules = self.rules()
        for action in ("webfetch", "websearch", "subagent"):
            with self.subTest(action=action):
                self.assertEqual(
                    [rule for rule in rules if rule[0] == action],
                    [(action, "*", "deny")],
                )


# ---------------------------------------------------------------------------
# 5. status()/check() and fail-closed argv construction
# ---------------------------------------------------------------------------


class AssistantStatusTest(TempHomeFixture):
    def setUp(self):
        super().setUp()
        self._assistant = load_module("vibe_assistant")

    def test_status_has_the_documented_shape(self):
        result = self._assistant.status(paths=self.paths, environ=self.environ)
        self.assertIsInstance(result, dict)
        for key in ("enabled", "bwrap", "mounts", "scratch", "runtime", "network", "error"):
            self.assertIn(key, result)
        self.assertIsInstance(result["mounts"], list)
        self.assertTrue(all(isinstance(mount, dict) for mount in result["mounts"]))
        self.assertIn(result["network"], ("shared", "isolated"))

    def test_disabled_values_disable_the_sandbox(self):
        for value in OFF_VALUES:
            with self.subTest(value=value):
                self.assertFalse(self.status(VIBE_ASSISTANT_SANDBOX=value)["enabled"])

    def test_enabled_values_activate_the_sandbox_with_bwrap_available(self):
        for value in ON_VALUES:
            with self.subTest(value=value):
                result = self.status(VIBE_ASSISTANT_SANDBOX=value)
                self.assertTrue(result["enabled"])
                self.assertEqual(result["bwrap"], str(self.toolbin / "bwrap"))
                self.assertEqual(str(result["runtime"]), str(self.runtime))
                self.assertTrue(str(result["scratch"]).endswith("assistant-work"))

    def test_status_fails_closed_without_bwrap(self):
        self.no_bwrap()
        result = self.status(VIBE_ASSISTANT_SANDBOX="auto")
        self.assertFalse(result["enabled"])
        self.assertTrue(result["error"])
        self.assertIn("bwrap", str(result["error"]).lower())

    def test_check_shape_and_fail_closed_without_bwrap(self):
        self.no_bwrap()
        result = self.check(VIBE_ASSISTANT_SANDBOX="auto")
        self.assertIsInstance(result, dict)
        self.assertIsInstance(result["ok"], bool)
        self.assertIsInstance(result["message"], str)
        self.assertFalse(result["ok"])
        self.assertTrue(result["message"])

    def test_check_succeeds_with_a_fake_bwrap_and_isolated_layout(self):
        result = self.check(VIBE_ASSISTANT_SANDBOX="on")
        self.assertTrue(result["ok"], result["message"])

    def test_bwrap_argv_is_deterministic_and_fails_closed_without_bwrap(self):
        common = dict(
            bwrap=str(self.toolbin / "bwrap"),
            paths=self.paths,
            environ=self.environ,
            runtime=self.runtime,
            chdir=str(self.workspace),
        )
        first = self._assistant.bwrap_argv(["/bin/true"], **common)
        self.assertEqual(first, self._assistant.bwrap_argv(["/bin/true"], **common))
        self.assertEqual(first[0], str(self.toolbin / "bwrap"))
        self.assertEqual(first[-2:], ["--", "/bin/true"])
        for option in ("--tmpfs", "--unshare-pid", "--die-with-parent", "--new-session", "--chdir"):
            self.assertIn(option, first)
        self.assertIn("--unshare-net", self._assistant.bwrap_argv(
            ["/bin/true"], unshare_net=True, **common
        ))
        with self.assertRaises(ValueError):
            self._assistant.bwrap_argv(
                ["/bin/true"],
                bwrap="",
                paths=self.paths,
                environ=dict(self.environ, VIBE_BWRAP=""),
                runtime=self.runtime,
            )

    def test_command_env_points_into_sandbox_local_opencode_dirs(self):
        argv = self._assistant.bwrap_argv(
            ["/bin/true"],
            bwrap=str(self.toolbin / "bwrap"),
            paths=self.paths,
            environ=self.environ,
            runtime=self.runtime,
        )
        values = {}
        for index, token in enumerate(argv):
            if token == "--setenv" and index + 2 < len(argv):
                values[argv[index + 1]] = argv[index + 2]
        for key in (
            "HOME",
            "VIBE",
            "VIBE_INSTALL",
            "VIBE_RUNTIME",
            "VIBE_STATE",
            "XDG_DATA_HOME",
            "XDG_CACHE_HOME",
            "XDG_STATE_HOME",
            "TMPDIR",
        ):
            self.assertIn(key, values)
        scratch = str(self._assistant.scratch_dir(runtime=self.runtime))
        for key in ("XDG_DATA_HOME", "XDG_CACHE_HOME", "XDG_STATE_HOME", "TMPDIR"):
            with self.subTest(key=key):
                self.assertTrue(values[key].startswith(scratch), (key, values[key]))

    def test_bwrap_argv_clears_environment_and_passes_only_an_allowlist(self):
        """No host-only secret may survive into the sandbox environment."""
        environ = dict(self.environ)
        environ["OPENCODE_PASSWORD"] = "host-opencode-secret"
        environ["AWS_SECRET_ACCESS_KEY"] = "host-aws-secret"
        environ["HOST_ONLY_NOTE"] = "not-for-the-assistant"
        argv = self._assistant.bwrap_argv(
            ["/bin/true"],
            bwrap=str(self.toolbin / "bwrap"),
            paths=self.paths,
            environ=environ,
            runtime=self.runtime,
        )

        self.assertIn("--clearenv", argv)
        setenv = {}
        for index, token in enumerate(argv):
            if token == "--setenv" and index + 2 < len(argv):
                setenv[argv[index + 1]] = argv[index + 2]
        for key in ("OPENCODE_PASSWORD", "AWS_SECRET_ACCESS_KEY", "HOST_ONLY_NOTE"):
            with self.subTest(secret_key=key):
                self.assertNotIn(key, setenv)
        for secret in ("host-opencode-secret", "host-aws-secret", "not-for-the-assistant"):
            self.assertNotIn(secret, argv)
        for key in (
            "HOME",
            "PATH",
            "VIBE",
            "VIBE_INSTALL",
            "VIBE_RUNTIME",
            "VIBE_STATE",
            "XDG_DATA_HOME",
            "XDG_CACHE_HOME",
            "XDG_STATE_HOME",
            "TMPDIR",
        ):
            with self.subTest(allowed_key=key):
                self.assertIn(key, setenv)
                self.assertTrue(setenv[key])
        self.assertEqual(setenv["HOME"], str(self.home))


class AssistantProxyEnvTest(TempHomeFixture):
    """Proxy allowlist: trimmed values in, host secrets and other env out."""

    PROXY_KEYS = (
        "HTTP_PROXY",
        "HTTPS_PROXY",
        "ALL_PROXY",
        "NO_PROXY",
        "http_proxy",
        "https_proxy",
        "all_proxy",
        "no_proxy",
    )

    def setUp(self):
        super().setUp()
        self._assistant = load_module("vibe_assistant")

    def proxy_environ(self, **overrides):
        """Fixture env without inherited proxies, plus explicit overrides."""
        environ = dict(self.environ)
        for key in self.PROXY_KEYS:
            environ.pop(key, None)
        for key, value in overrides.items():
            if value is None:
                environ.pop(key, None)
            else:
                environ[key] = value
        return environ

    def test_proxy_variables_are_passed_when_set_and_trimmed(self):
        environ = self.proxy_environ(
            HTTP_PROXY="  http://proxy.example:3128  ",
            HTTPS_PROXY="http://secure.example:8443",
            ALL_PROXY="socks5://proxy.example:1080",
            NO_PROXY="localhost,127.0.0.1",
            http_proxy="http://lower.example:3128",
            https_proxy=" http://lower-secure.example:8443 ",
            all_proxy="socks5://lower.example:1080",
            no_proxy=" .internal ",
        )
        env = self._assistant.sandbox_env(
            paths=self.paths, environ=environ, runtime=self.runtime
        )
        expected = {
            "HTTP_PROXY": "http://proxy.example:3128",
            "HTTPS_PROXY": "http://secure.example:8443",
            "ALL_PROXY": "socks5://proxy.example:1080",
            "NO_PROXY": "localhost,127.0.0.1",
            "http_proxy": "http://lower.example:3128",
            "https_proxy": "http://lower-secure.example:8443",
            "all_proxy": "socks5://lower.example:1080",
            "no_proxy": ".internal",
        }
        for key, value in expected.items():
            with self.subTest(key=key):
                self.assertEqual(value, env.get(key))

    def test_empty_or_whitespace_proxy_variables_are_omitted(self):
        values = {
            key: ("" if index % 2 == 0 else "   ")
            for index, key in enumerate(self.PROXY_KEYS)
        }
        environ = self.proxy_environ(**values)
        env = self._assistant.sandbox_env(
            paths=self.paths, environ=environ, runtime=self.runtime
        )
        argv = self._assistant.bwrap_argv(
            ["/bin/true"],
            bwrap=str(self.toolbin / "bwrap"),
            paths=self.paths,
            environ=environ,
            runtime=self.runtime,
        )
        for key in self.PROXY_KEYS:
            with self.subTest(key=key):
                self.assertNotIn(key, env)
                self.assertNotIn(key, argv)

    def test_bwrap_argv_passes_proxy_variables_but_no_other_host_environment(self):
        secret_values = (
            "host-opencode-secret",
            "host-aws-secret",
            "/tmp/host-agent.sock",
            "not-for-the-assistant",
            "host-only-value",
        )
        secret_keys = (
            "OPENCODE_PASSWORD",
            "AWS_SECRET_ACCESS_KEY",
            "SSH_AUTH_SOCK",
            "HOST_ONLY_NOTE",
            "UNRELATED_HOST_SETTING",
        )
        environ = self.proxy_environ(
            HTTP_PROXY="http://user:secpw@proxy.example:8080",
            https_proxy=" http://lower.example:3128 ",
            NO_PROXY="localhost,.invalid",
            OPENCODE_PASSWORD=secret_values[0],
            AWS_SECRET_ACCESS_KEY=secret_values[1],
            SSH_AUTH_SOCK=secret_values[2],
            HOST_ONLY_NOTE=secret_values[3],
            UNRELATED_HOST_SETTING=secret_values[4],
        )
        env = self._assistant.sandbox_env(
            paths=self.paths, environ=environ, runtime=self.runtime
        )
        argv = self._assistant.bwrap_argv(
            ["/bin/true"],
            bwrap=str(self.toolbin / "bwrap"),
            paths=self.paths,
            environ=environ,
            runtime=self.runtime,
        )

        self.assertIn("--clearenv", argv)
        setenv = {}
        for index, token in enumerate(argv):
            if token == "--setenv" and index + 2 < len(argv):
                setenv[argv[index + 1]] = argv[index + 2]
        self.assertEqual(
            "http://user:secpw@proxy.example:8080", setenv.get("HTTP_PROXY")
        )
        self.assertEqual("http://lower.example:3128", setenv.get("https_proxy"))
        self.assertEqual("localhost,.invalid", setenv.get("NO_PROXY"))
        for key in secret_keys:
            with self.subTest(secret_key=key):
                self.assertNotIn(key, env)
                self.assertNotIn(key, setenv)
                self.assertNotIn(key, argv)
        for value in secret_values:
            with self.subTest(secret_value=value):
                self.assertNotIn(value, env.values())
                self.assertNotIn(value, argv)


class AssistantWrapRunTest(TempHomeFixture):
    """Fail-closed integration wrappers, still exercised at unit level."""

    def setUp(self):
        super().setUp()
        self._assistant = load_module("vibe_assistant")

    def test_wrap_fails_closed_when_explicitly_enabled_without_bwrap(self):
        environ = dict(self.environ, VIBE_BWRAP="", VIBE_ASSISTANT_SANDBOX="on")
        with self.assertRaises(ValueError):
            self._assistant.wrap(
                ["opencode", "run", "--standalone"],
                paths=self.paths,
                environ=environ,
                runtime=self.runtime,
            )

    def test_wrap_auto_without_bwrap_returns_the_original_argv(self):
        environ = dict(self.environ, VIBE_BWRAP="", VIBE_ASSISTANT_SANDBOX="auto")
        command = ["opencode", "run", "--standalone"]
        self.assertEqual(
            self._assistant.wrap(
                command, paths=self.paths, environ=environ, runtime=self.runtime
            ),
            command,
        )

    def test_run_refuses_an_outside_chdir_and_records_a_deny(self):
        outside = self.root / "outside-chdir"
        self.write(outside / "file.txt", "not-in-the-policy\n")
        with mock.patch.object(self._assistant.os, "execvpe") as execvpe:
            result = self._assistant.run(
                ["/bin/true"],
                paths=self.paths,
                environ=self.environ,
                runtime=self.runtime,
                chdir=str(outside),
            )
        self.assertEqual(result, 2)
        execvpe.assert_not_called()

        denied = [
            entry
            for entry in self._assistant.vibe_audit.entries(runtime=str(self.runtime))
            if entry.get("decision") == "deny"
        ]
        self.assertTrue(denied, "Keine verweigerte Ausführung protokolliert")
        self.assertIn(str(outside), json.dumps(denied[0].get("args")))


if __name__ == "__main__":
    unittest.main()
