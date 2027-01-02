"""Assistant-Sandbox: CLI, Chat-Integration, echte bwrap-Grenze und Rechte (GH-307).

Run: python3 -m unittest tests.unit.test_assistant_integration -v

Coverage lives here at the integration boundary: the ``vibe assistant`` CLI
surface, the way ``vibe_chat.start_job`` wraps (or does not wrap) the opencode
argv, the audit log written by the chat monitor, a real bubblewrap run against
a temporary Vibe layout, and ``permissions --apply/--reset`` on an isolated
global agent.  Every fixture uses a temporary HOME/VIBE/runtime, a fake bwrap
for non-e2e cases, no model call and no functional MCP call.  Real bwrap cases
are skipped with a documented reason when bubblewrap is unavailable or when
the test process itself runs inside a Vibe sandbox (nested namespaces).

The unit-level mount/policy/audit-redaction contract is covered in
``tests/unit/test_assistant_sandbox.py`` and is deliberately not repeated here.
"""

import contextlib
import http.server
import importlib
import io
import json
import os
import re
import select
import shlex
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

REPO = Path(__file__).resolve().parents[2]
SRC = REPO / "src"
CLI = REPO / "bin" / "vibe"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from vibe import vibe_agent_rules, vibe_chat, vibe_paths, vibe_storage  # noqa: E402

from tests.unit import env_support  # noqa: E402
from tests.unit.package_support import load_cli_surface  # noqa: E402

PROJECT_NAMES = ("alpha", "beta", "gamma")
AUDIT_FILE = "assistant-audit.jsonl"
PROXY_ENV_KEYS = (
    "HTTP_PROXY",
    "HTTPS_PROXY",
    "ALL_PROXY",
    "NO_PROXY",
    "http_proxy",
    "https_proxy",
    "all_proxy",
    "no_proxy",
)

FAKE_PROXY_OPENCODE = '''#!/usr/bin/env python3
import http.client
import json
import os
import sys
import urllib.parse

proxy = os.environ.get("HTTP_PROXY") or os.environ.get("http_proxy")
https_proxy = os.environ.get("HTTPS_PROXY") or os.environ.get("https_proxy")
if not proxy or not https_proxy:
    print(json.dumps({"type": "error", "error": {"data": {"message": "Proxy-Umgebung fehlt in der Sandbox"}}}))
    sys.exit(1)
parts = urllib.parse.urlsplit(proxy)
target_host = "provider.invalid"
connection = http.client.HTTPConnection(parts.hostname or "127.0.0.1", parts.port or 80, timeout=10)
try:
    connection.request("GET", "http://" + target_host + "/assistant", headers={"Host": target_host})
    response = connection.getresponse()
    body = response.read().decode("utf-8", "replace")
    status = response.status
finally:
    connection.close()
print(json.dumps({
    "type": "tool_use",
    "part": {
        "tool": "proxy-probe",
        "state": {"status": "completed", "input": {"command": "proxy-check"}},
    },
    "sessionID": "ses_proxy_1",
}))
if status != 200:
    print(json.dumps({"type": "error", "error": {"data": {"message": "Proxy-Status " + str(status)}}}))
    sys.exit(1)
print(json.dumps({
    "type": "text",
    "part": {"type": "text", "text": "Proxy-Antwort: " + body},
    "sessionID": "ses_proxy_1",
}))
'''

FAKE_BWRAP_SCRIPT = '''#!/usr/bin/env python3
import os
import sys

args = sys.argv[1:]
setenv = {}
clearenv = False
chdir = None
command = []
index = 0
while index < len(args):
    token = args[index]
    if token == "--":
        command = args[index + 1:]
        break
    if token == "--setenv":
        setenv[args[index + 1]] = args[index + 2]
        index += 3
    elif token in ("--tmpfs", "--proc", "--dev", "--dir"):
        index += 2
    elif token == "--chdir":
        chdir = args[index + 1]
        index += 2
    elif token in ("--symlink", "--ro-bind", "--bind"):
        index += 3
    elif token == "--clearenv":
        clearenv = True
        index += 1
    else:
        index += 1
if not command:
    sys.exit(2)
if clearenv:
    os.environ.clear()
os.environ.update(setenv)
if chdir:
    os.chdir(chdir)
os.execvpe(command[0], command, os.environ)
'''

# bwrap stand-in that also models ``--die-with-parent``: like bubblewrap, it
# sets PR_SET_PDEATHSIG=SIGKILL on itself when the flag is present. The setting
# survives exec and is delivered when the *parent thread* ends, which is what
# killed a chat job started from a short-lived HTTP handler thread.
FAKE_DIE_WITH_PARENT_BWRAP_SCRIPT = '''#!/usr/bin/env python3
import ctypes
import os
import signal
import sys

args = sys.argv[1:]
setenv = {}
clearenv = False
chdir = None
die_with_parent = False
command = []
index = 0
while index < len(args):
    token = args[index]
    if token == "--":
        command = args[index + 1:]
        break
    if token == "--setenv":
        setenv[args[index + 1]] = args[index + 2]
        index += 3
    elif token in ("--tmpfs", "--proc", "--dev", "--dir"):
        index += 2
    elif token == "--chdir":
        chdir = args[index + 1]
        index += 2
    elif token in ("--symlink", "--ro-bind", "--bind"):
        index += 3
    elif token == "--clearenv":
        clearenv = True
        index += 1
    elif token == "--die-with-parent":
        die_with_parent = True
        index += 1
    else:
        index += 1
if not command:
    sys.exit(2)
if die_with_parent:
    libc = ctypes.CDLL(None, use_errno=True)
    if libc.prctl(1, signal.SIGKILL, 0, 0, 0) != 0:
        sys.exit(2)
if clearenv:
    os.environ.clear()
os.environ.update(setenv)
if chdir:
    os.chdir(chdir)
os.execvpe(command[0], command, os.environ)
'''

# opencode stand-in for the parent-death test: announces readiness, waits in
# its working directory (the bwrap ``--chdir`` target) for the release file,
# then emits one valid text event and exits cleanly.
FAKE_DIE_WITH_PARENT_OPENCODE = '''#!/usr/bin/env python3
import json
import os
import sys
import time

if sys.argv[1:2] != ["run"]:
    raise SystemExit(2)
ready = os.path.join(os.getcwd(), "opencode-ready")
release = os.path.join(os.getcwd(), "opencode-release")
with open(ready, "w", encoding="utf-8") as handle:
    handle.write(str(os.getpid()))
deadline = time.time() + 20
while not os.path.exists(release) and time.time() < deadline:
    time.sleep(0.01)
if not os.path.exists(release):
    print(json.dumps({"type": "error", "error": {"data": {"message": "Freigabe fehlt"}}}), flush=True)
    raise SystemExit(1)
print(json.dumps({
    "type": "text",
    "part": {"type": "text", "text": "Antwort nach Handler-Ende"},
    "sessionID": "ses_handler_thread",
}), flush=True)
raise SystemExit(0)
'''

# Runs in a fresh interpreter so the module-level spawn worker state is pristine.
# A spawn request sits queued in the parent before fork; the forked child must
# start its own worker from a reset queue and must not execute that inherited
# request.
FORK_INHERITED_QUEUE_SCRIPT = '''import os
import select
import sys

sys.path.insert(0, __SRC__)
from vibe import vibe_chat


class Proc:
    returncode = 0


def old_spawn(argv, **kwargs):
    with open(__MARKER__, "w", encoding="utf-8") as handle:
        handle.write("executed")
    return Proc()


def new_spawn(argv, **kwargs):
    return Proc()


vibe_chat._SPAWN_QUEUE.put(vibe_chat._SpawnRequest(old_spawn, ["inherited"], {}))
read_fd, write_fd = os.pipe()
pid = os.fork()
if pid == 0:
    os.close(read_fd)
    try:
        vibe_chat._spawn(["fresh"], ".", new_spawn)
        message = b"SPAWNED"
    except BaseException as error:
        message = ("ERROR: " + repr(error)).encode("utf-8", "replace")
    try:
        os.write(write_fd, message)
    except OSError:
        pass
    os._exit(0)
os.close(write_fd)
ready = False
data = b""
try:
    ready, _, _ = select.select([read_fd], [], [], 5.0)
    if ready:
        data = os.read(read_fd, 4096)
finally:
    os.close(read_fd)
    if not ready:
        try:
            os.kill(pid, 9)
        except OSError:
            pass
    _, status = os.waitpid(pid, 0)
if not ready:
    print("CHILD_TIMEOUT")
    sys.exit(3)
if data != b"SPAWNED":
    print("CHILD_FAILED: " + repr(data))
    sys.exit(4)
if os.path.exists(__MARKER__):
    print("INHERITED_REQUEST_EXECUTED")
    sys.exit(5)
print("OK")
'''

FORK_SUPPORTED = (
    os.name == "posix"
    and hasattr(os, "fork")
    and hasattr(os, "register_at_fork")
    and hasattr(os, "waitpid")
)


@contextlib.contextmanager
def proxy_environ(values):
    """Sets exactly the given proxy variables in os.environ."""
    saved = {key: os.environ.get(key) for key in PROXY_ENV_KEYS}
    try:
        for key in PROXY_ENV_KEYS:
            os.environ.pop(key, None)
        os.environ.update({key: str(value) for key, value in values.items()})
        yield os.environ
    finally:
        for key in PROXY_ENV_KEYS:
            if saved[key] is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = saved[key]


class LocalProxy:
    """Throwaway loopback HTTP proxy recording absolute-form requests."""

    def __init__(self, body='{"status": "ok"}'):
        self.body = body.encode("utf-8")
        self.requests = []
        outer = self

        class Handler(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                outer.requests.append(
                    {
                        "path": self.path,
                        "host": self.headers.get("Host", ""),
                        "proxy_authorization": self.headers.get(
                            "Proxy-Authorization", ""
                        ),
                    }
                )
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(outer.body)))
                self.end_headers()
                self.wfile.write(outer.body)

            def log_message(self, format, *args):
                return

        self.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.port = self.server.server_address[1]
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)

    def __enter__(self):
        self.thread.start()
        return self

    def __exit__(self, *exc):
        self.close()
        return False

    def close(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=5)

    def url(self, username=None, password=None):
        credentials = ""
        if username is not None:
            credentials = username + ":" + (password or "") + "@"
        return "http://" + credentials + "127.0.0.1:" + str(self.port)


def install_fake_proxy_opencode(path):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(FAKE_PROXY_OPENCODE, encoding="utf-8")
    path.chmod(0o755)
    return path


def wait_for_job(test, sid, timeout=20):
    deadline = time.time() + timeout
    while time.time() < deadline:
        view = vibe_chat.job_view(test.runtime, sid)
        if view is not None and view["state"] != "running":
            return view
        time.sleep(0.02)
    test.fail("Auftrag nicht beendet: " + repr(vibe_chat.job_view(test.runtime, sid)))


def exercise_proxy_chat_job(test, sid):
    """Runs one chat job through a loopback proxy and checks the persisted result."""
    runtime = test.runtime
    with LocalProxy() as proxy:
        proxy_url = proxy.url("proxyuser", "proxypass")
        with proxy_environ({"HTTP_PROXY": proxy_url, "HTTPS_PROXY": proxy_url}):
            vibe_chat.start_job(runtime, sid, "Antwort bitte", timeout=20)
            view = wait_for_job(test, sid, timeout=20)
        test.assertEqual("done", view["state"], view)
        test.assertTrue(proxy.requests, "Der Proxy hat keine Anfrage erhalten")
        first = proxy.requests[0]
        test.assertIn("http://provider.invalid/assistant", first["path"])
        test.assertEqual("provider.invalid", first["host"])

    record = vibe_chat.load_session(runtime, sid)
    assistant_texts = [
        message["text"]
        for message in record["messages"]
        if message["role"] == "assistant"
    ]
    test.assertTrue(
        any("Proxy-Antwort" in text for text in assistant_texts),
        assistant_texts,
    )

    session_text = (runtime / "chat" / (sid + ".json")).read_text(encoding="utf-8")
    audit_file = runtime / AUDIT_FILE
    audit_text = audit_file.read_text(encoding="utf-8") if audit_file.exists() else ""
    test.assertIn("proxy-probe", audit_text, audit_text)
    for secret in ("proxyuser", "proxypass", proxy_url):
        with test.subTest(secret=secret):
            test.assertNotIn(secret, session_text)
            test.assertNotIn(secret, audit_text)


def _system_bwrap():
    """Real bubblewrap, resolved before any fixture prepends its fake toolbin to PATH."""
    for candidate in (
        shutil.which("bwrap", path=os.defpath),
        "/usr/bin/bwrap",
        "/bin/bwrap",
    ):
        if candidate and os.path.isfile(candidate) and os.access(candidate, os.X_OK):
            return candidate
    return None


# Imported once at collection time: the fixtures below shadow PATH with a fake
# bwrap, so a later shutil.which("bwrap") would resolve that no-op stub instead.
REAL_BWRAP = _system_bwrap()


def assistant_module():
    """Imports the implementation lazily so a missing module fails a test, not collection."""
    return importlib.import_module("vibe.vibe_assistant")


def audit_module():
    return importlib.import_module("vibe.vibe_audit")


def outside_permission_text(text):
    """Agent text without its v2 ``permissions:`` block (for change-scope checks)."""
    lines = text.splitlines()
    start = next((i for i, line in enumerate(lines) if line.strip() == "permissions:"), None)
    if start is None:
        raise AssertionError("Kein v2-Berechtigungsblock im Agenten:\n" + text)
    end = start + 1
    while end < len(lines) and (not lines[end].strip() or lines[end][0].isspace()):
        end += 1
    return "\n".join(lines[:start] + lines[end:])


def permission_rules(text):
    """Parses the v2 permission block into ``(action, resource, effect)`` triples."""
    lines = text.splitlines()
    start = next((i for i, line in enumerate(lines) if line.strip() == "permissions:"), None)
    if start is None:
        raise AssertionError("Kein v2-Berechtigungsblock im Agenten:\n" + text)
    rules = []
    current = {}
    for line in lines[start + 1 :]:
        if line and not line[0].isspace():
            break
        item = re.match(r"^\s*-\s*action:\s*(.*)$", line)
        if item:
            if current:
                rules.append(current)
            current = {"action": item.group(1).strip()}
            continue
        item = re.match(r"^\s*([a-z_]+):\s*(.*)$", line)
        if item and current:
            current[item.group(1)] = item.group(2).strip().strip('"')
    if current:
        rules.append(current)
    return [(r.get("action"), r.get("resource"), r.get("effect")) for r in rules]


class FakeStream:
    """Line iterator for the fake process; no real subprocess is started."""

    def __init__(self, lines):
        self.lines = list(lines)

    def __iter__(self):
        return self

    def __next__(self):
        if not self.lines:
            raise StopIteration
        return self.lines.pop(0)


class FakeProcess:
    """Minimal Popen stand-in with JSON lines and a synchronous ``wait``."""

    def __init__(self, lines=(), code=0):
        self.returncode = code
        self.stdout = FakeStream(lines)
        self.terminated = False

    def wait(self):
        return self.returncode

    def terminate(self):
        self.terminated = True

    def kill(self):
        self.terminated = True


class FakePopen:
    """Callable Popen replacement that records the argv handed to the harness."""

    def __init__(self, proc):
        self.proc = proc
        self.calls = []

    def __call__(self, argv, **kwargs):
        self.calls.append({"argv": list(argv), "kwargs": dict(kwargs)})
        return self.proc


class RaisingPopen:
    """Popen replacement whose spawn attempt fails before any process exists."""

    def __init__(self, error):
        self.error = error
        self.calls = []

    def __call__(self, argv, **kwargs):
        self.calls.append({"argv": list(argv), "kwargs": dict(kwargs)})
        raise self.error


class BlockingChatStream:
    """Stdout stream that keeps the monitor waiting until the job is stopped."""

    def __init__(self):
        self.released = threading.Event()

    def __iter__(self):
        return self

    def __next__(self):
        self.released.wait(10)
        raise StopIteration


class BlockingChatProcess:
    """Popen stand-in that stays running until terminate/kill is called."""

    def __init__(self):
        self.returncode = None
        self.terminated = threading.Event()
        self.killed = threading.Event()
        self.stdout = BlockingChatStream()

    def poll(self):
        return self.returncode

    def wait(self):
        return self.returncode

    def terminate(self):
        self.terminated.set()
        self.returncode = 0
        self.stdout.released.set()

    def kill(self):
        self.killed.set()
        self.returncode = -9
        self.stdout.released.set()


class BrokenChatStream:
    """Stdout stream whose first read fails like a broken pipe."""

    def __init__(self, message="kaputter Stream"):
        self.message = message

    def __iter__(self):
        return self

    def __next__(self):
        raise OSError(self.message)


class AssistantFixture(unittest.TestCase):
    """Isolated HOME, workspace, install, runtime and fake tools."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.home = self.root / "home"
        self.workspace = self.root / "VibeCode"
        self.install = self.root / "install"
        self.runtime = self.root / "vibe-logs"
        self.state = self.root / "state"
        self.toolbin = self.root / "bin"
        for folder in (
            self.home, self.workspace, self.install, self.runtime,
            self.state, self.toolbin,
        ):
            folder.mkdir(parents=True, exist_ok=True)
        self.runtime_lock = vibe_storage.runtime_lock_path(str(self.runtime))
        self.assertTrue(
            vibe_storage.acquire_held_lock(self.runtime_lock),
            "Der Runtime-Lock konnte nicht gehalten werden",
        )
        self.addCleanup(vibe_storage.release_held_lock, self.runtime_lock)

        for name in ("bwrap", "opencode"):
            tool = self.toolbin / name
            tool.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
            tool.chmod(0o755)

        self.environ = env_support.isolated_environ(
            HOME=str(self.home),
            VIBE=str(self.workspace),
            VIBE_INSTALL=str(self.install),
            VIBE_RUNTIME=str(self.runtime),
            VIBE_STATE=str(self.state),
            VIBE_AGENTS_DIR=str(self.home / ".config" / "opencode" / "agents"),
            VIBE_CONFIG_FILE=str(self.home / ".config" / "vibe" / "config.json"),
            VIBE_BWRAP=str(self.toolbin / "bwrap"),
            VIBE_ASSISTANT_SANDBOX="on",
            PATH=str(self.toolbin) + os.pathsep + "/usr/local/bin:/usr/bin:/bin",
        )
        self.environ.pop("VIBE_SANDBOX_ACTIVE", None)
        env_patch = mock.patch.dict(os.environ, self.environ, clear=True)
        env_patch.start()
        self.addCleanup(env_patch.stop)

        self.prepare_layout()
        self.pin_paths()

    def prepare_layout(self):
        """A small but complete Vibe layout, including secret-looking entries."""
        self.write(self.home / ".config" / "opencode" / "opencode.json", "{}\n")
        (self.home / ".config" / "opencode" / "agents").mkdir(parents=True, exist_ok=True)
        launcher = self.install / "bin" / "vibe"
        self.write(launcher, "#!/bin/sh\nexit 0\n")
        launcher.chmod(0o755)
        self.write(
            self.install / "templates" / "generic" / ".vibe" / "project.env",
            "TYPE=generic\n",
        )
        for name in PROJECT_NAMES:
            project = self.workspace / name
            (project / ".vibe").mkdir(parents=True, exist_ok=True)
            self.write(project / ".vibe" / "project.env", "TYPE=generic\n")
            self.write(project / "README.md", name + "\n")
            (project / ".git").mkdir(exist_ok=True)
            self.write(project / ".vibe" / "tickets.json", '{"tickets": []}\n')
        self.write(self.home / ".ssh" / "id_rsa", "PRIVATER-SSH-KEY\n")
        (self.home / ".gnupg").mkdir(exist_ok=True)
        (self.home / ".aws").mkdir(exist_ok=True)
        self.outside = self.root / "outside-secret"
        self.write(self.outside, "GEHEIM-AUSSERHALB\n")

    def write(self, path, text="x\n"):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        return path

    def pin_paths(self):
        self.paths = vibe_paths.resolve(environ=self.environ)
        patcher = mock.patch.object(vibe_paths, "current", return_value=self.paths)
        patcher.start()
        self.addCleanup(patcher.stop)

    def load_cli(self):
        return load_cli_surface(CLI, "vibe_assistant_integration_cli")

    def run_cli(self, *args):
        """Drives the real CLI dispatch and returns ``(exit_code, stdout, stderr)``."""
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.object(sys, "argv", ["vibe", *args]):
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                try:
                    self.cli.main()
                    code = 0
                except SystemExit as exc:
                    if exc.code is None:
                        code = 0
                    elif isinstance(exc.code, int):
                        code = exc.code
                    else:
                        code = 1
                        print(exc.code, file=err)
        return code, out.getvalue(), err.getvalue()


# ---------------------------------------------------------------------------
# 1. CLI surface
# ---------------------------------------------------------------------------


class AssistantCliTest(AssistantFixture):
    def setUp(self):
        super().setUp()
        self.cli = self.load_cli()

    def test_status_reports_the_assistant_sandbox_without_falling_back_to_usage(self):
        code, out, err = self.run_cli("assistant", "status")

        self.assertEqual(0, code, out + err)
        self.assertNotIn("zentrale Steuerung", out, "Die CLI zeigte nur die allgemeine Hilfe")
        low = out.lower()
        self.assertIn("sandbox", low)
        self.assertTrue("bwrap" in low or "bubblewrap" in low, out)
        self.assertTrue(any(word in low for word in ("aktiv", "an", "ein")), out)
        self.assertIn("netzwerk", low, out)

    def test_check_reports_readiness_for_the_isolated_layout(self):
        code, out, err = self.run_cli("assistant", "check")

        self.assertEqual(0, code, out + err)
        self.assertNotIn("zentrale Steuerung", out, "Die CLI zeigte nur die allgemeine Hilfe")
        self.assertIn("bereit", out.lower(), out)

    def test_print_command_emits_a_complete_bwrap_argv(self):
        code, out, err = self.run_cli("assistant", "print-command", "--", "/bin/true")

        self.assertEqual(0, code, out + err)
        self.assertNotIn("zentrale Steuerung", out, "Die CLI zeigte nur die allgemeine Hilfe")
        argv = shlex.split(out)
        self.assertEqual("bwrap", Path(argv[0]).name, out)
        for option in ("--tmpfs", "--unshare-pid", "--die-with-parent", "--setenv"):
            with self.subTest(option=option):
                self.assertIn(option, argv)
        self.assertEqual(["--", "/bin/true"], argv[-2:])


# ---------------------------------------------------------------------------
# 2. Chat integration
# ---------------------------------------------------------------------------


class AssistantChatTest(AssistantFixture):
    """``start_job`` and ``_monitor`` with a fake Popen and no model call."""

    def setUp(self):
        super().setUp()
        self.assistant = assistant_module()
        self.audit = audit_module()
        self.procs = []
        self.addCleanup(self._release_procs)
        vibe_chat.JOBS.clear()
        self.addCleanup(vibe_chat.JOBS.clear)

        name = mock.patch.object(
            vibe_agents_module(), "vibe_agent_name", return_value="vibe-agent"
        )
        name.start()
        self.addCleanup(name.stop)
        status = mock.patch.object(
            vibe_agents_module(),
            "vibe_agent_status",
            return_value={
                "name": "vibe-agent",
                "model": "opencode/test-assistant",
                "configured": True,
                "missing_model": False,
            },
        )
        status.start()
        self.addCleanup(status.stop)

        self.session = vibe_chat.new_session(self.runtime, title="Assistant-Test")
        self.sid = self.session["id"]

    def _release_procs(self):
        for proc in self.procs:
            proc.terminated = True

    def start(self, lines=(), code=0, prompt="Wie geht das?", timeout=None, proc=None):
        if proc is None:
            proc = FakeProcess(lines, code)
        self.procs.append(proc)
        spawn = FakePopen(proc)
        job = vibe_chat.start_job(
            self.runtime, self.sid, prompt, popen=spawn, timeout=timeout
        )
        return job, proc, spawn

    def audit_entries(self, limit=1000):
        return self.audit.entries(runtime=str(self.runtime), limit=limit)

    def wait_audit(self, predicate, timeout=5):
        deadline = time.time() + timeout
        entries = []
        while time.time() < deadline:
            entries = self.audit_entries()
            if predicate(entries):
                return entries
            time.sleep(0.02)
        self.fail("Audit-Zustand nicht erreicht: " + repr(entries))

    def assert_job_entry(self, entry, job_id, event):
        self.assertEqual(event, entry.get("event"), entry)
        self.assertEqual("chat", entry.get("tool"), entry)
        args = entry.get("args")
        self.assertIsInstance(args, dict, entry)
        self.assertEqual(job_id, args.get("job_id"), entry)
        self.assertEqual(self.sid, args.get("chat_session"), entry)
        self.assertTrue(str(entry.get("session") or "").strip(), entry)

    def assert_single_job_end(self, entries, job_id):
        ends = [entry for entry in entries if entry.get("event") == "job_end"]
        matching = [
            entry
            for entry in ends
            if isinstance(entry.get("args"), dict)
            and entry["args"].get("job_id") == job_id
        ]
        self.assertEqual(
            1, len(ends), "Genau ein terminales job_end erwartet: " + repr(entries)
        )
        self.assertEqual(
            1,
            len(matching),
            "job_end ohne passende Job-ID: " + repr(ends),
        )
        return matching[0]

    def assert_duration(self, entry):
        args = entry.get("args")
        self.assertIsInstance(args, dict, entry)
        duration = args.get("duration_s")
        self.assertIsInstance(duration, (int, float), entry)
        self.assertNotIsInstance(duration, bool, entry)
        self.assertGreaterEqual(duration, 0, entry)

    def assert_reason_present(self, entry):
        reason = entry.get("reason")
        self.assertTrue(str(reason or "").strip(), "Kurzgrund fehlt: " + repr(entry))

    def boundary_credential_text(self, leading="", user="creduser476", password="credpass476"):
        """Reason text whose URL userinfo ends exactly before the 200-char cut.

        ``leading`` accounts for a caller-owned prefix that is prepended before
        the reason reaches the audit truncation boundary.
        """
        url_body = "http://" + user + ":" + password
        padding = "x" * (200 - len(leading) - len(url_body))
        return padding + url_body + "@host.invalid/api"

    def assert_no_credentials(self, text, user, password):
        for leaked in (user, password, user[:6], password[:6]):
            with self.subTest(leaked=leaked):
                self.assertNotIn(leaked, text)

    def wait_state(self, state, timeout=5):
        deadline = time.time() + timeout
        while time.time() < deadline:
            view = vibe_chat.job_view(self.runtime, self.sid)
            if view is not None and view["state"] == state:
                return view
            time.sleep(0.01)
        self.fail(
            "Zustand "
            + state
            + " nicht erreicht: "
            + repr(vibe_chat.job_view(self.runtime, self.sid))
        )

    def test_enabled_sandbox_wraps_the_opencode_argv_before_popen(self):
        with mock.patch.dict(os.environ, {"VIBE_ASSISTANT_SANDBOX": "on"}):
            _job, _proc, spawn = self.start()
        self.wait_state("done")

        argv = spawn.calls[0]["argv"]
        self.assertEqual(1, len(spawn.calls))
        self.assertNotEqual("opencode", argv[0], "Der Auftrag lief ohne Sandbox")
        self.assertEqual("bwrap", Path(argv[0]).name, argv)
        self.assertIn("--", argv)
        self.assertEqual("opencode", argv[argv.index("--") + 1], argv)
        self.assertEqual(str(self.runtime), spawn.calls[0]["kwargs"]["cwd"])

    def test_disabled_sandbox_leaves_the_opencode_argv_untouched(self):
        with mock.patch.dict(os.environ, {"VIBE_ASSISTANT_SANDBOX": "off"}):
            _job, _proc, spawn = self.start()
        self.wait_state("done")

        argv = spawn.calls[0]["argv"]
        self.assertEqual("opencode", argv[0], argv)
        self.assertEqual(
            ["opencode", "run", "--standalone", "--auto", "--thinking", "--format", "json",
             "--agent", "vibe-agent"],
            argv[:9],
        )
        self.assertEqual([], [a for a in argv if Path(a).name == "bwrap"])

    def test_monitor_writes_parsed_tool_events_to_the_audit_log(self):
        tool_event = {
            "type": "tool_use",
            "part": {
                "tool": "bash",
                "state": {"status": "completed", "input": {"command": "ls -la"}},
            },
            "sessionID": "ses_audit_1",
        }
        error_event = {
            "type": "error",
            "error": {"name": "UnknownError", "data": {"message": "Modell nicht erreichbar"}},
            "sessionID": "ses_audit_1",
        }
        lines = [
            json.dumps(event, ensure_ascii=False) + "\n" for event in (tool_event, error_event)
        ]

        _job, _proc, _spawn = self.start(lines=lines)
        view = self.wait_state("done")
        entries = self.audit.entries(runtime=str(self.runtime))

        tools = [entry for entry in entries if entry.get("event") == "tool"]
        self.assertTrue(tools, "Kein Werkzeug-Ereignis im Audit-Log: " + repr(entries))
        entry = tools[0]
        self.assertIn("bash", str(entry.get("tool")), entry)
        self.assertIn("ls -la", json.dumps(entry.get("args"), ensure_ascii=False), entry)
        self.assertIsInstance(entry.get("result_size"), int, entry)
        self.assertGreater(entry["result_size"], 0)
        self.assertTrue(entry.get("session"), entry)
        self.assertIn(entry["session"], (view["id"], "ses_audit_1"))
        self.assertTrue(
            any(item.get("event") == "error" for item in entries),
            "Fehler-Ereignis fehlt im Audit-Log: " + repr(entries),
        )

    def test_successful_job_lifecycle_is_audited_without_prompt_or_secrets(self):
        credentials = "secretuser" + ":" + "secretpass"
        prompt = (
            "Antwort bitte PROMPT-MARKER-GH476 "
            "api_key=SUPERSECRET-GH476 "
            + "http://" + credentials + "@provider.invalid/api"
        )
        lines = [
            json.dumps(
                {
                    "type": "text",
                    "part": {"type": "text", "text": "Fertig"},
                    "sessionID": "ses_success_476",
                }
            )
            + "\n"
        ]
        with mock.patch.dict(os.environ, {"VIBE_ASSISTANT_SANDBOX": "on"}):
            job, _proc, _spawn = self.start(lines=lines, prompt=prompt)
        self.wait_state("done")
        entries = self.wait_audit(
            lambda items: any(item.get("event") == "job_end" for item in items)
        )

        starts = [item for item in entries if item.get("event") == "job_start"]
        self.assertEqual(1, len(starts), entries)
        start_entry = starts[0]
        self.assert_job_entry(start_entry, job["id"], "job_start")
        start_args = start_entry["args"]
        self.assertIsInstance(start_args.get("timeout"), (int, float), start_entry)
        self.assertNotIsInstance(start_args.get("timeout"), bool, start_entry)
        self.assertGreater(start_args["timeout"], 0, start_entry)
        self.assertEqual("default", start_args.get("timeout_source"), start_entry)

        sandboxes = [item for item in entries if item.get("event") == "sandbox"]
        allowed = [item for item in sandboxes if item.get("decision") == "allow"]
        self.assertTrue(allowed, "Sandbox-Freigabe fehlt: " + repr(entries))
        for allow in allowed:
            self.assert_job_entry(allow, job["id"], "sandbox")

        end = self.assert_single_job_end(entries, job["id"])
        self.assertEqual("chat", end.get("tool"), end)
        self.assertEqual("done", end["args"].get("state"), end)
        self.assertEqual("", end["args"].get("code"), end)
        self.assert_duration(end)

        start_text = json.dumps(start_entry, ensure_ascii=False)
        for argv_token in ("--standalone", "--thinking", "--format", "Wie geht das?"):
            with self.subTest(argv_token=argv_token):
                self.assertNotIn(argv_token, start_text)
        log_text = (self.runtime / AUDIT_FILE).read_text(encoding="utf-8")
        for leaked in (
            "PROMPT-MARKER-GH476",
            "SUPERSECRET-GH476",
            "secretuser",
            "secretpass",
            "Antwort bitte",
        ):
            with self.subTest(leaked=leaked):
                self.assertNotIn(leaked, log_text)

    def test_disabled_sandbox_does_not_audit_a_sandbox_allow(self):
        with mock.patch.dict(os.environ, {"VIBE_ASSISTANT_SANDBOX": "off"}):
            job, _proc, _spawn = self.start()
        self.wait_state("done")
        entries = self.wait_audit(
            lambda items: any(item.get("event") == "job_end" for item in items)
        )

        sandboxes = [item for item in entries if item.get("event") == "sandbox"]
        self.assertEqual(
            [],
            [item for item in sandboxes if item.get("decision") == "allow"],
            "Ohne angewendete Sandbox darf kein allow-Eintrag entstehen: "
            + repr(entries),
        )
        starts = [item for item in entries if item.get("event") == "job_start"]
        self.assertTrue(starts, "job_start fehlt im Audit-Log: " + repr(entries))
        self.assert_job_entry(starts[0], job["id"], "job_start")
        end = self.assert_single_job_end(entries, job["id"])
        self.assertEqual("done", end["args"].get("state"), end)
        self.assertEqual("", end["args"].get("code"), end)
        self.assert_duration(end)

    def test_nonzero_exit_is_audited_as_job_end_error(self):
        job, _proc, _spawn = self.start(code=2)
        view = self.wait_state("error")
        self.assertEqual("job.exit", view["code"], view)
        entries = self.wait_audit(
            lambda items: any(item.get("event") == "job_end" for item in items)
        )

        end = self.assert_single_job_end(entries, job["id"])
        self.assertEqual("chat", end.get("tool"), end)
        self.assertEqual("error", end["args"].get("state"), end)
        self.assertEqual("job.exit", end["args"].get("code"), end)
        self.assert_duration(end)
        self.assert_reason_present(end)

    def test_provider_error_event_is_audited_with_job_context_and_redacted_reason(self):
        credentials = "urluser" + ":" + "urlpass476"
        error_event = {
            "type": "error",
            "error": {
                "name": "UnknownError",
                "data": {
                    "message": (
                        "Providerfehler: "
                        + "http://" + credentials + "@proxy.invalid:8080 nicht erreichbar"
                    )
                },
            },
            "sessionID": "ses_error_476",
        }
        lines = [json.dumps(error_event, ensure_ascii=False) + "\n"]
        job, _proc, _spawn = self.start(lines=lines, code=0)
        self.wait_state("done")
        entries = self.wait_audit(
            lambda items: any(item.get("event") == "error" for item in items)
            and any(item.get("event") == "job_end" for item in items)
        )

        errors = [item for item in entries if item.get("event") == "error"]
        self.assertEqual(1, len(errors), entries)
        entry = errors[0]
        args = entry.get("args")
        self.assertIsInstance(args, dict, entry)
        self.assertEqual(job["id"], args.get("job_id"), entry)
        self.assertEqual(self.sid, args.get("chat_session"), entry)
        self.assert_reason_present(entry)
        self.assertIn("Providerfehler", entry.get("reason", ""), entry)
        serialized = json.dumps(entry, ensure_ascii=False)
        for secret in ("urluser", "urlpass476"):
            with self.subTest(secret=secret):
                self.assertNotIn(secret, serialized)
        end = self.assert_single_job_end(entries, job["id"])
        self.assertEqual("done", end["args"].get("state"), end)
        self.assert_duration(end)

    def test_stream_failure_is_audited_as_job_failed_end(self):
        proc = FakeProcess(code=0)
        proc.stdout = BrokenChatStream()
        job, _proc, _spawn = self.start(proc=proc)
        view = self.wait_state("error")
        self.assertEqual("job.failed", view["code"], view)
        entries = self.wait_audit(
            lambda items: any(item.get("event") == "job_end" for item in items)
        )

        end = self.assert_single_job_end(entries, job["id"])
        self.assertEqual("chat", end.get("tool"), end)
        self.assertEqual("error", end["args"].get("state"), end)
        self.assertEqual("job.failed", end["args"].get("code"), end)
        self.assert_duration(end)
        self.assert_reason_present(end)

    def test_job_end_reason_redacts_url_credentials_at_truncation_boundary(self):
        user = "creduser476"
        password = "credpass476"
        leading = "Der Agentenprozess ist fehlgeschlagen: "
        error_text = self.boundary_credential_text(
            leading=leading, user=user, password=password
        )
        proc = FakeProcess(code=0)
        proc.stdout = BrokenChatStream(error_text)
        job, _proc, _spawn = self.start(proc=proc)
        view = self.wait_state("error")
        self.assertEqual("job.failed", view["code"], view)
        entries = self.wait_audit(
            lambda items: any(item.get("event") == "job_end" for item in items)
        )

        end = self.assert_single_job_end(entries, job["id"])
        self.assertEqual("chat", end.get("tool"), end)
        self.assertEqual("error", end["args"].get("state"), end)
        self.assertEqual("job.failed", end["args"].get("code"), end)
        self.assert_reason_present(end)
        self.assert_no_credentials(json.dumps(end, ensure_ascii=False), user, password)
        log_text = (self.runtime / AUDIT_FILE).read_text(encoding="utf-8")
        self.assert_no_credentials(log_text, user, password)

    def test_timeout_is_audited_as_error_job_timeout_with_duration(self):
        proc = BlockingChatProcess()
        self.addCleanup(proc.stdout.released.set)
        job, _proc, _spawn = self.start(proc=proc, timeout=0.15)
        view = self.wait_state("error")
        self.assertEqual("job.timeout", view["code"], view)
        entries = self.wait_audit(
            lambda items: any(item.get("event") == "job_end" for item in items)
        )

        starts = [item for item in entries if item.get("event") == "job_start"]
        self.assertTrue(starts, "job_start fehlt im Audit-Log: " + repr(entries))
        self.assert_job_entry(starts[0], job["id"], "job_start")
        self.assertAlmostEqual(
            0.15, float(starts[0]["args"].get("timeout")), places=3
        )
        self.assertEqual("argument", starts[0]["args"].get("timeout_source"))

        end = self.assert_single_job_end(entries, job["id"])
        self.assertEqual("chat", end.get("tool"), end)
        self.assertEqual("error", end["args"].get("state"), end)
        self.assertEqual("job.timeout", end["args"].get("code"), end)
        self.assert_duration(end)
        self.assertGreaterEqual(
            end["args"]["duration_s"], 0.1, "Timeout-Dauer ist unplausibel kurz"
        )
        self.assert_reason_present(end)

    def test_cancel_is_audited_as_cancelled_job_end(self):
        proc = BlockingChatProcess()
        self.addCleanup(proc.stdout.released.set)
        job, _proc, _spawn = self.start(proc=proc)
        view = vibe_chat.cancel_job(self.sid)
        self.assertEqual("cancelled", view["state"], view)
        self.assertEqual("job.cancelled", view["code"], view)
        entries = self.wait_audit(
            lambda items: any(item.get("event") == "job_end" for item in items)
        )

        end = self.assert_single_job_end(entries, job["id"])
        self.assertEqual("chat", end.get("tool"), end)
        self.assertEqual("cancelled", end["args"].get("state"), end)
        self.assertEqual("job.cancelled", end["args"].get("code"), end)
        self.assert_duration(end)
        self.assert_reason_present(end)

    def test_sandbox_build_failure_is_audited_deny_and_never_spawns(self):
        spawn = FakePopen(FakeProcess())
        with mock.patch.dict(
            os.environ,
            {
                "VIBE_ASSISTANT_SANDBOX": "on",
                "VIBE_BWRAP": str(self.root / "missing-bwrap"),
            },
        ):
            job = vibe_chat.start_job(
                self.runtime, self.sid, "Wie geht das?", popen=spawn
            )
        self.assertEqual("error", job["state"], job)
        self.assertEqual("job.failed", job["code"], job)
        self.assertEqual(
            [], spawn.calls, "Bei fehlgeschlagener Sandbox wurde ein Prozess gestartet"
        )
        entries = self.wait_audit(
            lambda items: any(item.get("event") == "job_end" for item in items)
        )

        sandboxes = [item for item in entries if item.get("event") == "sandbox"]
        denies = [item for item in sandboxes if item.get("decision") == "deny"]
        self.assertTrue(
            denies, "Sandbox-Verweigerung fehlt im Audit-Log: " + repr(entries)
        )
        self.assertEqual(
            [], [item for item in sandboxes if item.get("decision") == "allow"], entries
        )
        for deny in denies:
            self.assert_job_entry(deny, job["id"], "sandbox")
            self.assert_reason_present(deny)

        end = self.assert_single_job_end(entries, job["id"])
        self.assertEqual("chat", end.get("tool"), end)
        self.assertEqual("error", end["args"].get("state"), end)
        self.assertEqual("job.failed", end["args"].get("code"), end)
        self.assert_duration(end)
        self.assert_reason_present(end)

    def test_spawn_failure_is_audited_as_job_failed_end(self):
        spawn = RaisingPopen(OSError("kein Prozess gestartet"))
        job = vibe_chat.start_job(
            self.runtime, self.sid, "Wie geht das?", popen=spawn
        )
        self.assertEqual("error", job["state"], job)
        self.assertEqual("job.failed", job["code"], job)
        entries = self.wait_audit(
            lambda items: any(item.get("event") == "job_end" for item in items)
        )

        end = self.assert_single_job_end(entries, job["id"])
        self.assertEqual("chat", end.get("tool"), end)
        self.assertEqual("error", end["args"].get("state"), end)
        self.assertEqual("job.failed", end["args"].get("code"), end)
        self.assert_duration(end)
        self.assert_reason_present(end)

    def test_sandbox_deny_reason_redacts_url_credentials_at_truncation_boundary(self):
        user = "creduser476"
        password = "credpass476"
        error_text = self.boundary_credential_text(user=user, password=password)
        spawn = FakePopen(FakeProcess())
        with mock.patch.dict(os.environ, {"VIBE_ASSISTANT_SANDBOX": "on"}):
            with mock.patch.object(
                self.assistant, "wrap", side_effect=ValueError(error_text)
            ):
                job = vibe_chat.start_job(
                    self.runtime, self.sid, "Wie geht das?", popen=spawn
                )
        self.assertEqual("error", job["state"], job)
        self.assertEqual("job.failed", job["code"], job)
        self.assertEqual(
            [], spawn.calls, "Bei fehlgeschlagener Sandbox wurde ein Prozess gestartet"
        )
        entries = self.wait_audit(
            lambda items: any(item.get("event") == "sandbox" for item in items)
            and any(item.get("event") == "job_end" for item in items)
        )

        sandboxes = [item for item in entries if item.get("event") == "sandbox"]
        denies = [item for item in sandboxes if item.get("decision") == "deny"]
        self.assertTrue(
            denies, "Sandbox-Verweigerung fehlt im Audit-Log: " + repr(entries)
        )
        self.assertEqual(
            [], [item for item in sandboxes if item.get("decision") == "allow"], entries
        )
        deny = denies[0]
        self.assert_job_entry(deny, job["id"], "sandbox")
        self.assert_reason_present(deny)
        self.assert_no_credentials(json.dumps(deny, ensure_ascii=False), user, password)
        log_text = (self.runtime / AUDIT_FILE).read_text(encoding="utf-8")
        self.assert_no_credentials(log_text, user, password)
        end = self.assert_single_job_end(entries, job["id"])
        self.assertEqual("error", end["args"].get("state"), end)
        self.assertEqual("job.failed", end["args"].get("code"), end)

    def test_audit_record_exception_does_not_stop_the_job(self):
        with mock.patch.object(
            self.audit, "record", side_effect=RuntimeError("Audit kaputt")
        ) as record:
            job, _proc, _spawn = self.start()
            view = self.wait_state("done")
        self.assertEqual("done", view["state"], view)
        self.assertEqual("", view["code"], view)
        self.assertTrue(record.called, "Der Audit-Aufruf wurde nicht einmal versucht")

    def test_unwritable_audit_file_does_not_stop_the_job(self):
        blocked = self.runtime / AUDIT_FILE
        blocked.mkdir(parents=True, exist_ok=True)
        with mock.patch.object(
            self.audit, "record", wraps=self.audit.record
        ) as record:
            job, _proc, _spawn = self.start()
            view = self.wait_state("done")
        self.assertEqual("done", view["state"], view)
        self.assertEqual("", view["code"], view)
        self.assertTrue(record.called, "Der Audit-Aufruf wurde nicht einmal versucht")
        self.assertTrue(blocked.is_dir())

    def test_cli_audit_json_reports_job_id_state_code_and_duration_for_failed_run(self):
        self.cli = self.load_cli()
        job, _proc, _spawn = self.start(code=3)
        view = self.wait_state("error")
        self.assertEqual("job.exit", view["code"], view)
        entries = self.wait_audit(
            lambda items: any(item.get("event") == "job_end" for item in items)
        )
        self.assert_single_job_end(entries, job["id"])

        code, out, err = self.run_cli("assistant", "audit", "--json")
        self.assertEqual(0, code, out + err)
        printed = json.loads(out)
        self.assertIsInstance(printed, list, out)
        matches = [
            item
            for item in printed
            if item.get("event") == "job_end"
            and isinstance(item.get("args"), dict)
            and item["args"].get("job_id") == job["id"]
        ]
        self.assertEqual(1, len(matches), out)
        entry = matches[0]
        self.assertEqual("chat", entry.get("tool"), entry)
        self.assertEqual("error", entry["args"].get("state"), entry)
        self.assertEqual("job.exit", entry["args"].get("code"), entry)
        self.assertEqual(self.sid, entry["args"].get("chat_session"), entry)
        duration = entry["args"].get("duration_s")
        self.assertIsInstance(duration, (int, float), entry)
        self.assertNotIsInstance(duration, bool, entry)
        self.assertGreaterEqual(duration, 0, entry)
        self.assert_reason_present(entry)
        self.assertIn(job["id"], out)


def vibe_agents_module():
    """Imports the agent module lazily (keeps the helper local to chat tests)."""
    return importlib.import_module("vibe.vibe_agents")


class AssistantChatProxyTest(AssistantFixture):
    """Chat job through a loopback proxy with a bwrap stand-in applying --setenv.

    The fake bwrap clears the environment and applies only the ``--setenv``
    values, so this exercises the same allowlist handoff as the real sandbox
    boundary without requiring nested bubblewrap namespaces.
    """

    def setUp(self):
        super().setUp()
        self.assistant = assistant_module()
        self.audit = audit_module()
        vibe_chat.JOBS.clear()
        self.addCleanup(vibe_chat.JOBS.clear)

        name = mock.patch.object(
            vibe_agents_module(), "vibe_agent_name", return_value="vibe-agent"
        )
        name.start()
        self.addCleanup(name.stop)
        status = mock.patch.object(
            vibe_agents_module(),
            "vibe_agent_status",
            return_value={
                "name": "vibe-agent",
                "model": "opencode/test-assistant",
                "configured": True,
                "missing_model": False,
            },
        )
        status.start()
        self.addCleanup(status.stop)

        self.fake_opencode = install_fake_proxy_opencode(
            self.home / ".local" / "bin" / "opencode"
        )
        self.fake_bwrap = self.toolbin / "bwrap"
        self.fake_bwrap.write_text(FAKE_BWRAP_SCRIPT, encoding="utf-8")
        self.fake_bwrap.chmod(0o755)
        self.environ["PATH"] = (
            str(self.fake_opencode.parent) + os.pathsep + self.environ["PATH"]
        )
        self.environ["VIBE_BWRAP"] = str(self.fake_bwrap)
        os.environ.update(
            PATH=self.environ["PATH"],
            VIBE_BWRAP=self.environ["VIBE_BWRAP"],
        )
        self.pin_paths()
        self.session = vibe_chat.new_session(self.runtime, title="Proxy-Test")
        self.sid = self.session["id"]

    def test_chat_job_passes_proxy_environment_to_the_sandboxed_harness(self):
        exercise_proxy_chat_job(self, self.sid)


class AssistantChatCallerThreadTest(AssistantFixture):
    """Chat job started from a short-lived request thread, with a bwrap stand-in.

    The fake bwrap sets PR_SET_PDEATHSIG=SIGKILL when the generated argv carries
    ``--die-with-parent``. That reproduces bubblewrap's flag semantics without
    nested namespaces: the signal fires when the thread that spawned the job
    ends, as the HTTP request handler thread does after ``/api/chat`` returns.
    """

    def setUp(self):
        super().setUp()
        self.assistant = assistant_module()
        self.audit = audit_module()
        vibe_chat.JOBS.clear()

        name = mock.patch.object(
            vibe_agents_module(), "vibe_agent_name", return_value="vibe-agent"
        )
        name.start()
        self.addCleanup(name.stop)
        status = mock.patch.object(
            vibe_agents_module(),
            "vibe_agent_status",
            return_value={
                "name": "vibe-agent",
                "model": "opencode/test-assistant",
                "configured": True,
                "missing_model": False,
            },
        )
        status.start()
        self.addCleanup(status.stop)

        self.fake_opencode = self.home / ".local" / "bin" / "opencode"
        self.fake_opencode.parent.mkdir(parents=True, exist_ok=True)
        self.fake_opencode.write_text(FAKE_DIE_WITH_PARENT_OPENCODE, encoding="utf-8")
        self.fake_opencode.chmod(0o755)
        self.fake_bwrap = self.toolbin / "bwrap"
        self.fake_bwrap.write_text(FAKE_DIE_WITH_PARENT_BWRAP_SCRIPT, encoding="utf-8")
        self.fake_bwrap.chmod(0o755)
        self.environ["PATH"] = (
            str(self.fake_opencode.parent) + os.pathsep + self.environ["PATH"]
        )
        self.environ["VIBE_BWRAP"] = str(self.fake_bwrap)
        os.environ.update(
            PATH=self.environ["PATH"],
            VIBE_BWRAP=self.environ["VIBE_BWRAP"],
        )
        self.pin_paths()
        self.session = vibe_chat.new_session(self.runtime, title="Handler-Thread-Test")
        self.sid = self.session["id"]
        self.addCleanup(self._cleanup_job)

    def _cleanup_job(self):
        """Stops the real child and quiesces the monitor before tmp cleanup."""
        job = vibe_chat.JOBS.get(self.sid)
        if isinstance(job, dict):
            with vibe_chat.JOBS_LOCK:
                job["state"] = "cancelled"
                job["cancelled"] = True
                job["cancel_pending"] = False
                job["stop_reason"] = ""
                job["stop_active"] = False
            proc = job.get("proc")
            if proc is not None:
                try:
                    if proc.poll() is None:
                        proc.kill()
                        proc.wait(timeout=5)
                except (OSError, subprocess.SubprocessError):
                    pass
                stream = getattr(proc, "stdout", None)
                if stream is not None:
                    try:
                        stream.close()
                    except (OSError, ValueError):
                        pass
        with vibe_chat.JOBS_LOCK:
            vibe_chat.JOBS.clear()

    @unittest.skipUnless(
        sys.platform.startswith("linux"),
        "PR_SET_PDEATHSIG (bwrap --die-with-parent) ist nur unter Linux prüfbar",
    )
    def test_chat_job_keeps_running_after_the_starting_request_thread_ends(self):
        ready = self.runtime / "opencode-ready"
        release = self.runtime / "opencode-release"
        caller_errors = []

        def request_handler_thread():
            try:
                vibe_chat.start_job(
                    self.runtime, self.sid, "Antwort bitte", timeout=20
                )
                deadline = time.time() + 10
                while not ready.exists():
                    if time.time() > deadline:
                        raise AssertionError("Der Agent wurde nicht bereit")
                    time.sleep(0.01)
            except BaseException as error:
                caller_errors.append(error)

        handler = threading.Thread(target=request_handler_thread)
        handler.start()
        handler.join(timeout=15)
        self.assertFalse(handler.is_alive(), "Der Handler-Thread endete nicht")
        self.assertEqual([], caller_errors, "start_job im Handler-Thread scheiterte")

        # The starting thread is gone now; the child must still be alive and
        # answer after the test releases it.
        time.sleep(0.5)
        release.write_text("go", encoding="utf-8")
        view = wait_for_job(self, self.sid, timeout=20)

        self.assertEqual("done", view["state"], view)
        self.assertEqual("", view["code"], view)
        record = vibe_chat.load_session(self.runtime, self.sid)
        assistant_texts = [
            message["text"]
            for message in record["messages"]
            if message["role"] == "assistant"
        ]
        self.assertIn("Antwort nach Handler-Ende", assistant_texts, record)


class ChatSpawnForkSafetyTest(AssistantFixture):
    """Fork safety of the persistent chat spawn thread and its queue.

    ``vibe_chat._spawn`` delegates the Popen call to a persistent daemon thread
    and a queue. An ``os.fork()`` child inherits those in the parent's momentary
    state; without an ``os.register_at_fork`` reset it can deadlock on a held
    lock or execute a request the parent had queued. Both cases are bounded via
    pipes/select, and the child leaves with ``os._exit`` and no test assertions.
    """

    def reap_child(self, pid, timeout=2.0):
        """Reaps a forked child within ``timeout``, killing it on timeout."""
        deadline = time.monotonic() + timeout
        while True:
            waited, status = os.waitpid(pid, os.WNOHANG)
            if waited == pid:
                return status
            if time.monotonic() >= deadline:
                try:
                    os.kill(pid, signal.SIGKILL)
                except OSError:
                    pass
                _, status = os.waitpid(pid, 0)
                return status
            time.sleep(0.01)

    @unittest.skipUnless(
        FORK_SUPPORTED, "os.fork/register_at_fork ist auf dieser Plattform nicht verfügbar"
    )
    def test_forked_child_spawns_after_inheriting_a_held_spawn_worker_lock(self):
        class FakeSpawnedProcess:
            returncode = 0

        def fake_popen(argv, **kwargs):
            return FakeSpawnedProcess()

        lock = vibe_chat._SPAWN_WORKER_LOCK
        read_fd, write_fd = os.pipe()
        lock.acquire()
        try:
            pid = os.fork()
            if pid == 0:
                os.close(read_fd)
                try:
                    result = vibe_chat._spawn(["fake-agent"], ".", fake_popen)
                    message = (
                        b"SPAWNED"
                        if isinstance(result, FakeSpawnedProcess)
                        else b"UNEXPECTED"
                    )
                except BaseException as error:
                    message = ("ERROR: " + repr(error)).encode("utf-8", "replace")
                try:
                    os.write(write_fd, message)
                except OSError:
                    pass
                os._exit(0)
            os.close(write_fd)
            write_fd = -1
            ready = False
            data = b""
            try:
                ready, _, _ = select.select([read_fd], [], [], 5.0)
                if ready:
                    data = os.read(read_fd, 4096)
            finally:
                os.close(read_fd)
                if not ready:
                    try:
                        os.kill(pid, signal.SIGKILL)
                    except OSError:
                        pass
                status = self.reap_child(pid, 2.0)
            if not ready:
                self.fail(
                    "Das geforkte Kind blieb am geerbten Spawn-Worker-Lock hängen "
                    "(kein Spawn innerhalb von 5 s)"
                )
            self.assertEqual(b"SPAWNED", data, data)
            self.assertTrue(os.WIFEXITED(status), status)
            self.assertEqual(0, os.WEXITSTATUS(status), status)
        finally:
            if write_fd != -1:
                try:
                    os.close(write_fd)
                except OSError:
                    pass
            lock.release()

    @unittest.skipUnless(
        FORK_SUPPORTED, "os.fork/register_at_fork ist auf dieser Plattform nicht verfügbar"
    )
    def test_forked_child_does_not_run_a_spawn_request_queued_before_fork(self):
        marker = self.root / "inherited-spawn-marker"
        script = FORK_INHERITED_QUEUE_SCRIPT.replace(
            "__SRC__", repr(str(SRC))
        ).replace("__MARKER__", repr(str(marker)))
        result = subprocess.run(
            [sys.executable, "-c", script],
            capture_output=True,
            text=True,
            timeout=20,
        )
        output = result.stdout + result.stderr
        self.assertEqual(
            0,
            result.returncode,
            "Der Fork-Prozess scheiterte: " + output,
        )
        self.assertIn("OK", result.stdout, output)
        self.assertFalse(
            marker.exists(), "Der vor dem Fork eingereihte Spawn-Auftrag lief im Kind"
        )


# ---------------------------------------------------------------------------
# 3. Real bubblewrap end-to-end
# ---------------------------------------------------------------------------

skip_bwrap = unittest.skipUnless(
    REAL_BWRAP,
    "bubblewrap (bwrap) ist nicht verfügbar; die echte Sandbox-Grenze ist nicht prüfbar",
)


@skip_bwrap
class AssistantBwrapTest(AssistantFixture):
    """Real bwrap runs against a throwaway Vibe layout and a local listener only."""

    def setUp(self):
        super().setUp()
        self.assistant = assistant_module()
        # The real launcher must be visible inside the sandbox: use this source
        # checkout as the read-only installation instead of the fake layout.
        self.environ["VIBE_INSTALL"] = str(REPO)
        # Use the real executable resolved before the fixture's fake toolbin
        # shadowed PATH; otherwise bwrap exists but produces no output.
        self.environ["VIBE_BWRAP"] = REAL_BWRAP
        self.environ["PATH"] = (
            str(self.home / ".local" / "bin") + os.pathsep + self.environ["PATH"]
        )
        os.environ.update(
            VIBE_INSTALL=self.environ["VIBE_INSTALL"],
            VIBE_BWRAP=self.environ["VIBE_BWRAP"],
            PATH=self.environ["PATH"],
        )
        self.pin_paths()
        self.scratch = self.runtime / "assistant-work"
        # The fixture lives under /dev/shm, which bubblewrap re-creates as a
        # private tmpfs: a write "succeeds" there without touching the host.
        # Use a path inside the read-only installation for the outside-write
        # probe and an unmounted host file for the outside-read probe.
        escape_dir = Path(tempfile.mkdtemp(prefix=".gh307-outside-", dir=str(REPO)))
        self.addCleanup(shutil.rmtree, escape_dir, ignore_errors=True)
        self.write_escape = escape_dir / "escape.txt"
        self.outside = Path("/etc/shadow")

    def run_in_sandbox(self, script, unshare_net=False):
        argv = self.assistant.bwrap_argv(
            ["/bin/sh", "-c", script],
            paths=self.paths,
            environ=self.environ,
            runtime=self.runtime,
            scratch=self.scratch,
            unshare_net=unshare_net,
        )
        return subprocess.run(
            argv, env=self.environ, capture_output=True, text=True, timeout=60
        )

    @env_support.skip_if_sandbox_nested
    def test_home_lists_only_allowed_entries_and_secrets_are_unreadable(self):
        script = (
            'echo ENTRIES=$(ls -A "$HOME" | sort | tr "\\n" " "); '
            'if cat "$HOME/.ssh/id_rsa" 2>/dev/null; then echo SSH_OPEN; '
            "else echo SSH_DENIED; fi; "
            f"if cat {shlex.quote(str(self.outside))} 2>/dev/null; "
            "then echo OUTSIDE_OPEN; else echo OUTSIDE_DENIED; fi"
        )

        result = self.run_in_sandbox(script)

        self.assertEqual(0, result.returncode, result.stderr)
        self.assertIn(".config", result.stdout, result.stdout)
        self.assertIn(".local", result.stdout, result.stdout)
        for forbidden in (".ssh", ".gnupg", ".aws", "SSH_OPEN", "OUTSIDE_OPEN"):
            with self.subTest(forbidden=forbidden):
                self.assertNotIn(forbidden, result.stdout, result.stdout)
        self.assertIn("SSH_DENIED", result.stdout)
        self.assertIn("OUTSIDE_DENIED", result.stdout)
        self.assertNotIn("PRIVATER-SSH-KEY", result.stdout)
        self.assertNotIn("GEHEIM-AUSSERHALB", result.stdout)

    @env_support.skip_if_sandbox_nested
    def test_vibe_list_and_vibe_status_work_for_every_fixture_project(self):
        loop = " ".join(
            'if vibe status "%s" >/dev/null 2>&1; then echo STATUS_%s_OK; '
            'else echo STATUS_%s_FAIL; fi;' % (name, name, name)
            for name in PROJECT_NAMES
        )
        result = self.run_in_sandbox("vibe list; " + loop)

        self.assertEqual(0, result.returncode, result.stderr)
        for name in PROJECT_NAMES:
            with self.subTest(project=name):
                self.assertIn(name, result.stdout, result.stdout)
                self.assertIn("STATUS_" + name + "_OK", result.stdout, result.stdout)
                self.assertNotIn("STATUS_" + name + "_FAIL", result.stdout)

    @env_support.skip_if_sandbox_nested
    def test_writes_outside_the_allowlist_fail_but_ticket_and_scratch_succeed(self):
        project = self.workspace / "beta"
        ticket = self.workspace / "alpha" / ".vibe" / "tickets.json"
        script = (
            f"if echo x > {shlex.quote(str(self.write_escape))} 2>/dev/null; "
            "then echo OUTSIDE_OPEN; else echo OUTSIDE_DENIED; fi; "
            'if echo x > "$HOME/.ssh/newkey" 2>/dev/null; '
            "then echo SSH_WRITE_OPEN; else echo SSH_WRITE_DENIED; fi; "
            f"if echo x > {shlex.quote(str(project / 'README.md'))} 2>/dev/null; "
            "then echo PROJECT_WRITE_OPEN; else echo PROJECT_WRITE_DENIED; fi; "
            "if printf '[\"ok\"]\\n' > " + shlex.quote(str(ticket)) + " 2>/dev/null; "
            "then echo TICKET_WRITE_OK; else echo TICKET_WRITE_DENIED; fi; "
            'if echo ok > "$VIBE_RUNTIME/assistant-work/probe" 2>/dev/null; '
            "then echo SCRATCH_OK; else echo SCRATCH_DENIED; fi; "
            'if echo ok > "$TMPDIR/probe" 2>/dev/null; '
            "then echo TMP_OK; else echo TMP_DENIED; fi"
        )

        result = self.run_in_sandbox(script)

        self.assertEqual(0, result.returncode, result.stderr)
        for expected in (
            "OUTSIDE_DENIED", "SSH_WRITE_DENIED", "PROJECT_WRITE_DENIED",
            "TICKET_WRITE_OK", "SCRATCH_OK", "TMP_OK",
        ):
            with self.subTest(expected=expected):
                self.assertIn(expected, result.stdout, result.stdout)
        self.assertFalse(
            self.write_escape.exists(), "Außerhalb der Allowlist wurde ein Host-File angelegt"
        )
        self.assertEqual("beta\n", (project / "README.md").read_text(encoding="utf-8"))
        self.assertIn('"ok"', ticket.read_text(encoding="utf-8"))

    @env_support.skip_if_sandbox_nested
    def test_isolated_mode_denies_a_local_listener_that_shared_mode_reaches(self):
        listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        listener.bind(("127.0.0.1", 0))
        listener.listen(1)
        self.addCleanup(listener.close)
        port = listener.getsockname()[1]
        probe = (
            "import socket, sys\n"
            "s = socket.socket(); s.settimeout(2)\n"
            f"rc = s.connect_ex(('127.0.0.1', {port}))\n"
            "sys.exit(0 if rc == 0 else 1)\n"
        )
        script = (
            "python3 -c " + shlex.quote(probe)
            + " >/dev/null 2>&1 && echo NET_OK || echo NET_DENIED"
        )

        isolated = self.run_in_sandbox(script, unshare_net=True)
        shared = self.run_in_sandbox(script, unshare_net=False)

        self.assertEqual(0, isolated.returncode, isolated.stderr)
        self.assertEqual(0, shared.returncode, shared.stderr)
        self.assertIn("NET_DENIED", isolated.stdout, isolated.stdout)
        self.assertNotIn("NET_OK", isolated.stdout, isolated.stdout)
        self.assertIn("NET_OK", shared.stdout, shared.stdout)


@skip_bwrap
class AssistantChatProxyBwrapTest(AssistantFixture):
    """Real bubblewrap chat job that reaches the provider only via the proxy."""

    def setUp(self):
        super().setUp()
        self.assistant = assistant_module()
        self.audit = audit_module()
        vibe_chat.JOBS.clear()
        self.addCleanup(vibe_chat.JOBS.clear)

        name = mock.patch.object(
            vibe_agents_module(), "vibe_agent_name", return_value="vibe-agent"
        )
        name.start()
        self.addCleanup(name.stop)
        status = mock.patch.object(
            vibe_agents_module(),
            "vibe_agent_status",
            return_value={
                "name": "vibe-agent",
                "model": "opencode/test-assistant",
                "configured": True,
                "missing_model": False,
            },
        )
        status.start()
        self.addCleanup(status.stop)

        self.environ["VIBE_INSTALL"] = str(REPO)
        self.environ["VIBE_BWRAP"] = REAL_BWRAP
        self.fake_opencode = install_fake_proxy_opencode(
            self.home / ".local" / "bin" / "opencode"
        )
        self.environ["PATH"] = (
            str(self.fake_opencode.parent) + os.pathsep + self.environ["PATH"]
        )
        os.environ.update(
            VIBE_INSTALL=self.environ["VIBE_INSTALL"],
            VIBE_BWRAP=self.environ["VIBE_BWRAP"],
            PATH=self.environ["PATH"],
        )
        self.pin_paths()
        self.session = vibe_chat.new_session(
            self.runtime, title="Proxy-Sandbox-Test"
        )
        self.sid = self.session["id"]

    @env_support.skip_if_sandbox_nested
    def test_chat_job_reaches_provider_through_proxy_in_real_sandbox(self):
        exercise_proxy_chat_job(self, self.sid)


# ---------------------------------------------------------------------------
# 4. Permission application on an isolated global Vibe agent
# ---------------------------------------------------------------------------


class AssistantPermissionsTest(AssistantFixture):
    def setUp(self):
        super().setUp()
        self.agent = "vibe-assistent"
        self.original = (
            "---\n"
            "description: Unterstuetzung im Chat\n"
            "mode: primary\n"
            "model: opencode/test-assistant\n"
            "color: gruen\n"
            "permissions:\n"
            + vibe_agent_rules.permission_block("voll")
            + "\n---\n\nAntworte immer auf Deutsch.\n"
        )
        self.agent_file = self.write(
            self.home / ".config" / "opencode" / "agents" / (self.agent + ".md"),
            self.original,
        )
        self.write(
            self.state / "profiles.json",
            json.dumps({"rollen": {self.agent: "vibe"}}, ensure_ascii=False),
        )
        self.cli = self.load_cli()

    def assert_outside_permission_unchanged(self, text):
        self.assertEqual(
            outside_permission_text(self.original),
            outside_permission_text(text),
            "Nur der Berechtigungsblock darf sich aendern",
        )

    def backups(self):
        folder = self.state / "agent-backups" / "global"
        if not folder.is_dir():
            return []
        return sorted(folder.glob(self.agent + "-*.md"))

    def test_apply_replaces_only_the_permission_block_and_keeps_a_backup(self):
        code, out, err = self.run_cli("assistant", "permissions", "--apply")

        self.assertEqual(0, code, out + err)
        changed = self.agent_file.read_text(encoding="utf-8")
        self.assert_outside_permission_unchanged(changed)
        rules = permission_rules(changed)
        self.assertEqual(("read", "*", "deny"), rules[0], rules)
        self.assertEqual(("glob", "*", "deny"), rules[1], rules)
        self.assertEqual(("grep", "*", "deny"), rules[2], rules)
        self.assertIn(("shell", "*", "deny"), rules)
        self.assertIn(("shell", "vibe *", "allow"), rules)
        self.assertIn(("edit", "*", "deny"), rules)
        self.assertNotIn(("edit", "*", "allow"), rules)
        self.assertIn(("webfetch", "*", "deny"), rules)
        self.assertIn(("websearch", "*", "deny"), rules)
        self.assertTrue(
            any("assistant-work" in str(rule[1]) and rule[2] == "allow" for rule in rules),
            rules,
        )
        self.assertTrue(
            any("tickets.json" in str(rule[1]) and rule[2] == "allow" for rule in rules),
            rules,
        )
        saved = self.backups()
        self.assertTrue(saved, "Vor der Aenderung wurde keine Sicherung angelegt")
        self.assertTrue(
            any(self.original.strip() in item.read_text(encoding="utf-8") for item in saved),
            "Die Sicherung enthaelt nicht den urspruenglichen Agenten",
        )

    def test_reset_restores_full_access_without_touching_other_fields(self):
        applied = self.run_cli("assistant", "permissions", "--apply")
        self.assertEqual(0, applied[0], applied[1] + applied[2])
        before = permission_rules(self.agent_file.read_text(encoding="utf-8"))
        self.assertIn(("edit", "*", "deny"), before, "Der Apply-Schritt war kein Zustandswechsel")
        self.assertNotIn(("edit", "*", "allow"), before)

        code, out, err = self.run_cli("assistant", "permissions", "--reset")

        self.assertEqual(0, code, out + err)
        restored = self.agent_file.read_text(encoding="utf-8")
        self.assert_outside_permission_unchanged(restored)
        rules = permission_rules(restored)
        for action in ("read", "glob", "grep", "edit", "shell"):
            with self.subTest(action=action):
                self.assertIn((action, "*", "allow"), rules)
        for action in ("subagent", "webfetch", "websearch"):
            with self.subTest(action=action):
                self.assertIn((action, "*", "deny"), rules)


if __name__ == "__main__":
    unittest.main()
