"""Abnahme V-016: Dashboard und opencode haben getrennte Lebenszyklen.

Geprüft wird mit echten, isolierten tmux-Sitzungen (eigener ``TMUX_TMPDIR``),
einem echten Dashboard-Prozess auf einem freien Port und Attrappen für
opencode. Es werden keine Modell-, Router- oder Android-Aufrufe ausgeführt.

Die Tests belegen:

* Dashboard beenden stoppt weder Agentenläufe noch opencode.
* opencode stoppen beendet nicht das Dashboard.
* Nur Sitzungen mit der vibe-Markierung werden beendet.
* Aktive SSE-Streams enden beim Beenden sauber; ein geschlossener Browser-Tab
  beendet keine Hintergrundprozesse.
* Ein belegter Port und ein fremder Dienst werden erkannt.
* Ein Neustart des Dashboards lässt Läufe und opencode unberührt.
"""
import http.client
import importlib.machinery
import importlib.util
import itertools
import json
import os
import shlex
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest import mock
from pathlib import Path
from urllib.parse import quote

from tests.unit import env_support

from tests.unit.package_support import load_cli_surface
from tests.unit.fixture_support import cleanup_temporary

REPO = Path(__file__).resolve().parents[2]
SRC = REPO / "src"
PKG = SRC / "vibe"
CLI = REPO / "bin" / "vibe"
WEB = REPO / "bin" / "vibe-web.py"
RUNS = PKG / "vibe_runs.py"

FAKE_OPENCODE = """#!/usr/bin/env bash
if [ "$1" = "--version" ]; then
  echo 'opencode v2.1.4'
  exit 0
fi
if [ "$1" = "models" ]; then
  echo 'opencode/model-a'
  exit 0
fi
echo "unerwarteter Aufruf: $*" >&2
exit 2
"""

# Dashboard und opencode-Server bleiben auf dem Standard-Server. Agentenläufe
# (V-026) liegen auf einem eigenen Server, dessen Socket wie die Sitzung heißt.
DASHBOARD_SESSIONS = ("vibe-ui", "vibe-ui-dev", "vibe-server", "vibe-server-dev")




def free_port():
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def wait_for(predicate, timeout=15, interval=0.1):
    deadline = time.time() + timeout
    while time.time() < deadline:
        if predicate():
            return True
        time.sleep(interval)
    return False


class FakeHandler(BaseHTTPRequestHandler):
    def do_GET(self):
        body = getattr(self.server, "body", b"fremd")
        self.send_response(200)
        self.send_header("Content-Type", "text/plain")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


class LifecycleFixture(unittest.TestCase):
    """Isolierte Umgebung mit eigenem tmux-Server und freien Ports."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.home = self.root / "home"
        self.home.mkdir()
        self.runtime = self.root / "_logs"
        self.runtime.mkdir()
        self.install = self.root / "_toolchain"
        self.install.mkdir()
        self.ui_port = free_port()
        self.oc_port = free_port()
        self.project = self.root / "proj"
        (self.project / ".vibe").mkdir(parents=True)
        (self.project / ".vibe" / "project.env").write_text(
            'TYPE=generic\nAGENT=tester\nVERIFY_FULL="true"\n', encoding="utf-8"
        )
        (self.project / "FEEDBACK.md").write_text("# FEEDBACK\n", encoding="utf-8")
        fakebin = self.root / "fakebin"
        fakebin.mkdir()
        opencode = fakebin / "opencode"
        opencode.write_text(FAKE_OPENCODE, encoding="utf-8")
        opencode.chmod(0o755)
        self.tmux_dir = self.root / "tmux"
        self.tmux_dir.mkdir()
        # tmux akzeptiert TMUX_TMPDIR nur ohne fremde Schreibrechte.
        self.tmux_dir.chmod(0o700)
        self.env = env_support.isolated_environ()
        self.env["PYTHONPATH"] = str(SRC)
        for key in ("TMUX", "TMUX_PANE"):
            self.env.pop(key, None)
        self.env.update(
            {
                "HOME": str(self.home),
                "VIBE": str(self.root),
                "VIBE_NO_CONTAINER": "1",
                "VIBE_RUNTIME": str(self.runtime),
                "VIBE_INSTALL": str(self.install),
                "VIBE_UI_PORT": str(self.ui_port),
                "VIBE_OPENCODE_PORT": str(self.oc_port),
                "PATH": str(fakebin) + os.pathsep + self.env.get("PATH", ""),
                "TMUX_TMPDIR": str(self.tmux_dir),
                "TERM": self.env.get("TERM", "xterm"),
            }
        )
        self.fake_servers = []
        self._extra_tmux_dirs = []

    def tearDown(self):
        self.tmux("kill-server")
        # V-026: Die Laufsitzung liegt auf einem eigenen Server.
        self.tmux("-L", "vibe-proj", "kill-server")
        for directory in self._extra_tmux_dirs:
            self.kill_tmux_dir(directory)
        for server in self.fake_servers:
            server.shutdown()
            server.server_close()
        cleanup_temporary(self.tmp)

    # -- Prozesse und Sitzungen -------------------------------------------
    def tmux(self, *args):
        """Ruft tmux auf; Run-Sitzungen auf ihrem eigenen Socket (V-026)."""
        prefix = []
        for flag in ("-t", "-s"):
            if flag in args:
                name = args[args.index(flag) + 1]
                # Exakte Ziele tragen ein fuehrendes "="; fuer die Socket-Wahl
                # zaehlt der Sitzungsname ohne dieses Praefix.
                lookup = name[1:] if name.startswith("=") else name
                if lookup not in DASHBOARD_SESSIONS:
                    prefix = ["-L", lookup]
                break
        return subprocess.run(
            ["tmux", *prefix, *args],
            env=self.env,
            capture_output=True,
            text=True,
            timeout=30,
        )

    def cli(self, *args, timeout=60):
        return subprocess.run(
            [sys.executable, str(CLI), *args],
            env=self.env,
            capture_output=True,
            text=True,
            timeout=timeout,
        )

    def cli_with(self, overrides, *args, timeout=60):
        """CLI-Aufruf mit abweichender Umgebung (``None`` entfernt Schlüssel)."""
        env = self.cli_env(**overrides)
        return subprocess.run(
            [sys.executable, str(CLI), *args],
            env=env,
            capture_output=True,
            text=True,
            timeout=timeout,
        )

    def cli_env(self, **overrides):
        env = dict(self.env)
        for key, value in overrides.items():
            if value is None:
                env.pop(key, None)
            else:
                env[key] = str(value)
        return env

    def session_exists(self, name):
        # Exakter Sitzungsname: tmux wuerde sonst "vibe-ui" als Praefix von
        # "vibe-ui-dev" treffen.
        return self.tmux("has-session", "-t", "=" + name).returncode == 0

    def tmux_in(self, directory, *args):
        """tmux-Aufruf in einem ausdrücklichen Namensraum."""
        env = dict(self.env)
        env.pop("TMUX", None)
        env.pop("TMUX_PANE", None)
        env["TMUX_TMPDIR"] = str(directory)
        return subprocess.run(
            ["tmux", *args],
            env=env,
            capture_output=True,
            text=True,
            timeout=30,
        )

    def session_exists_in(self, directory, name, socket_name=None):
        args = (["-L", socket_name] if socket_name else []) + [
            "has-session", "-t", "=" + name,
        ]
        return self.tmux_in(directory, *args).returncode == 0

    def managed_session_in(self, directory, name, kind, runtime=None, profile=None,
                           socket_name=None):
        args = (["-L", socket_name] if socket_name else []) + [
            "new-session", "-d", "-s", name, "-e", "VIBE_MANAGED=" + kind,
        ]
        if runtime is not None:
            args += ["-e", "VIBE_RUNTIME=" + str(runtime)]
        if profile is not None:
            args += ["-e", "VIBE_PROFILE=" + str(profile)]
        args += ["--", "bash", "-lc", "sleep 120"]
        result = self.tmux_in(directory, *args)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue(self.session_exists_in(directory, name, socket_name))

    def kill_tmux_dir(self, directory):
        if Path(directory).is_dir():
            self.tmux_in(directory, "kill-server")

    def track_tmux_dir(self, directory):
        if Path(directory) not in self._extra_tmux_dirs:
            self._extra_tmux_dirs.append(Path(directory))

    def make_tmux_namespace(self, name):
        directory = self.root / name
        directory.mkdir()
        directory.chmod(0o700)
        self.track_tmux_dir(directory)
        return directory

    def fake_tmux_bin(self, has_rc=1, has_error="", marker_kind="", runtime_marker=""):
        """Kleines tmux-Skript, das Aufrufe samt Umgebung protokolliert."""
        directory = self.root / "fake-tmux-bin"
        directory.mkdir()
        log = self.root / "fake-tmux-log.txt"
        script = directory / "tmux"
        script.write_text(
            "#!/bin/sh\n"
            "printf 'TMUX=%s|PANE=%s|TMP=%s|ARGS=%s\\n' "
            '"${TMUX-}" "${TMUX_PANE-}" "${TMUX_TMPDIR-}" "$*" >> '
            + shlex.quote(str(log)) + "\n"
            'if [ "$1" = "-L" ]; then shift 2; fi\n'
            'if [ "$1" = "has-session" ]; then\n'
            + (
                "  printf '%s\\n' " + shlex.quote(has_error) + " >&2\n"
                if has_error else ""
            )
            + "  exit " + str(has_rc) + "\n"
            "fi\n"
            'if [ "$1" = "show-environment" ]; then\n'
            "  case \"$*\" in\n"
            "    *VIBE_RUNTIME*) printf 'VIBE_RUNTIME=%s\\n' "
            + shlex.quote(runtime_marker) + " ;;\n"
            "    *VIBE_PROFILE*) printf 'VIBE_PROFILE=prod\\n' ;;\n"
            "    *VIBE_MANAGED*) printf 'VIBE_MANAGED=%s\\n' "
            + shlex.quote(marker_kind) + " ;;\n"
            "    *) printf 'VIBE_MANAGED=%s\\nVIBE_RUNTIME=%s\\n' "
            + shlex.quote(marker_kind) + " " + shlex.quote(runtime_marker) + " ;;\n"
            "  esac\n"
            "  exit 0\n"
            "fi\n"
            'if [ "$1" = "new-session" ] || [ "$1" = "kill-session" ]; then exit 0; fi\n'
            "exit 0\n",
            encoding="utf-8",
        )
        script.chmod(0o755)
        return directory, log

    def stateful_fake_tmux_bin(self, marker_kind, persistent=False):
        """Zustandsbehaftete tmux-Attrappe fuer den Stopp nach ``kill-session``.

        Vor dem Kill meldet ``has-session`` die Sitzung als vorhanden und
        ``show-environment`` liefert die vibe-Markierungen der Art
        ``marker_kind`` fuer die aktuelle Runtime und das Profil ``prod``.
        ``kill-session`` beendet erfolgreich und merkt sich diesen Zustand.
        Danach meldet das erste ``has-session`` mit Exit 1 und
        ``server exited unexpectedly`` den asynchronen Server-Abriss als
        nicht pruefbar (``None``); erst das naechste ``has-session`` bestaetigt
        die Abwesenheit mit ``can't find session``. Mit ``persistent=True``
        bleibt dagegen jedes ``has-session`` nach dem Kill bei
        ``server exited unexpectedly``.
        """
        directory = self.root / "stateful-fake-tmux-bin"
        directory.mkdir()
        state = self.root / "stateful-fake-tmux-state"
        state.mkdir()
        log = self.root / "stateful-fake-tmux-log.txt"
        script = directory / "tmux"
        if persistent:
            post_kill = (
                "    printf '%s\\n' "
                + shlex.quote("server exited unexpectedly")
                + " >&2\n"
                "    exit 1\n"
            )
        else:
            post_kill = (
                '    if [ "$count" = "1" ]; then\n'
                "      printf '%s\\n' "
                + shlex.quote("server exited unexpectedly")
                + " >&2\n"
                "      exit 1\n"
                "    fi\n"
                "    printf '%s\\n' "
                + shlex.quote("can't find session: vibe-server")
                + " >&2\n"
                "    exit 1\n"
            )
        script.write_text(
            "#!/bin/sh\n"
            "printf 'ARGS=%s\\n' \"$*\" >> "
            + shlex.quote(str(log)) + "\n"
            'if [ "$1" = "-L" ]; then shift 2; fi\n'
            'if [ "$1" = "has-session" ]; then\n'
            "  if [ -f " + shlex.quote(str(state / "killed")) + " ]; then\n"
            "    count=$(cat " + shlex.quote(str(state / "count")) + ")\n"
            "    count=$((count + 1))\n"
            "    printf '%s' \"$count\" > " + shlex.quote(str(state / "count")) + "\n"
            + post_kill
            + "  fi\n"
            "  exit 0\n"
            "fi\n"
            'if [ "$1" = "kill-session" ]; then\n'
            "  : > " + shlex.quote(str(state / "killed")) + "\n"
            "  printf '0' > " + shlex.quote(str(state / "count")) + "\n"
            "  exit 0\n"
            "fi\n"
            'if [ "$1" = "show-environment" ]; then\n'
            "  case \"$*\" in\n"
            "    *VIBE_RUNTIME*) printf 'VIBE_RUNTIME=%s\\n' "
            + shlex.quote(str(self.runtime)) + " ;;\n"
            "    *VIBE_PROFILE*) printf 'VIBE_PROFILE=prod\\n' ;;\n"
            "    *VIBE_MANAGED*) printf 'VIBE_MANAGED=%s\\n' "
            + shlex.quote(marker_kind) + " ;;\n"
            "    *) printf 'VIBE_MANAGED=%s\\nVIBE_RUNTIME=%s\\n' "
            + shlex.quote(marker_kind) + " " + shlex.quote(str(self.runtime)) + " ;;\n"
            "  esac\n"
            "  exit 0\n"
            "fi\n"
            'if [ "$1" = "new-session" ]; then exit 0; fi\n'
            "exit 0\n",
            encoding="utf-8",
        )
        script.chmod(0o755)
        return directory, log

    def install_strict_tmux_wrapper(self):
        """PATH-Attrappe, die jeden tmux-Aufruf ohne eigenen Namensraum abweist.

        Die neue Abmachung verlangt fuer jeden tmux-Aufruf ein effektives
        ``TMUX_TMPDIR`` und das Entfernen geerbter Client-Variablen. Die
        Attrappe verhindert zugleich, dass ein alter Stand versehentlich den
        gemeinsamen Standard-Server unter ``/tmp`` anfasst.
        """
        real_tmux = shutil.which("tmux")
        self.assertIsNotNone(real_tmux)
        guard_bin = self.root / "tmux-guard-bin"
        guard_bin.mkdir()
        script = guard_bin / "tmux"
        script.write_text(
            "#!/bin/bash\n"
            'if [ -n "${TMUX:-}" ] || [ -n "${TMUX_PANE:-}" ]; then\n'
            '  echo "test-tmux-guard: inherited TMUX/TMUX_PANE" >&2\n'
            "  exit 97\n"
            "fi\n"
            'if [ -z "${TMUX_TMPDIR:-}" ]; then\n'
            '  echo "test-tmux-guard: TMUX_TMPDIR unset" >&2\n'
            "  exit 96\n"
            "fi\n"
            "exec " + shlex.quote(real_tmux) + ' "$@"\n',
            encoding="utf-8",
        )
        script.chmod(0o755)
        self.env["PATH"] = str(guard_bin) + os.pathsep + self.env.get("PATH", "")
        return guard_bin

    def instances_path(self, runtime=None):
        return Path(runtime or self.runtime) / "instances.json"

    def write_instances(self, entries, runtime=None):
        path = self.instances_path(runtime)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(
            json.dumps({"version": 1, "instances": entries}, indent=1) + "\n",
            encoding="utf-8",
        )
        return path

    def read_instances(self, runtime=None):
        path = self.instances_path(runtime)
        data = json.loads(path.read_text(encoding="utf-8"))
        return data.get("instances", [])

    def instance_entry(
        self, instance_id, kind="ui", session=None, tmux_tmpdir=None, pid=None,
        profile="prod", runtime=None, tmux_server="default", **extra
    ):
        runtime = runtime or self.runtime
        entry = {
            "id": instance_id,
            "kind": kind,
            "profile": profile,
            "session": session or (
                "vibe-ui" if kind == "ui" else "vibe-server"
            ),
            "tmux_server": tmux_server,
            "tmux_tmpdir": str(tmux_tmpdir or (Path(runtime) / "tmux")),
            "socket": "",
            "pid": pid,
            "started": "2026-12-30T00:00:00+0000",
            "runtime": str(runtime),
            "install": str(self.install),
            "workspace": str(self.root),
        }
        if kind == "ui":
            entry["ui_port"] = self.ui_port
            entry["ui_bind"] = "127.0.0.1"
        else:
            entry["opencode_port"] = self.oc_port
        entry.update(extra)
        return entry

    def dead_pid(self):
        process = subprocess.Popen([sys.executable, "-c", "pass"])
        process.wait()
        return process.pid

    def started_dashboard_health(self, port=None, timeout=20):
        target = self.ui_port if port is None else port
        self.assertTrue(wait_for(lambda: self.health_at(target), timeout))
        return self.health_at(target)

    def managed_session(self, name, kind):
        result = self.tmux(
            "new-session", "-d", "-s", name, "-e", "VIBE_MANAGED=" + kind,
            "--", "bash", "-lc", "sleep 120",
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue(self.session_exists(name))

    def unmanaged_session(self, name):
        result = self.tmux(
            "new-session", "-d", "-s", name, "--", "bash", "-lc", "sleep 120"
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue(self.session_exists(name))

    def kill_session(self, name):
        self.tmux("kill-session", "-t", name)

    def reset_sessions(self):
        for name in ("vibe-ui", "vibe-server", "vibe-proj"):
            self.tmux("kill-session", "-t", name)
        for path in (
            self.runtime / "runs.json",
            self.runtime / "runs.lock",
            self.runtime / "runner.active",
        ):
            if path.exists():
                path.unlink()

    def create_record(self, session="vibe-proj"):
        """Legt nur den Registereintrag an, ohne eine Sitzung zu starten."""
        result = subprocess.run(
            [
                sys.executable, str(RUNS), "start",
                "--runtime", str(self.runtime),
                "--project", str(self.project),
                "--name", "proj",
                "--key", "proj",
                "--agent", "tester",
                "--session", session,
            ],
            env=self.env,
            capture_output=True,
            text=True,
            timeout=30,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        return result.stdout.strip().splitlines()[-1]

    def start_run(self):
        """Startet einen laufenden Agentenprozess als verwaltete Sitzung.

        Der Prozessinhalt ist für die Lebenszyklusprüfung unerheblich; wichtig
        ist, dass es eine von vibe markierte Sitzung mit Registereintrag ist.
        """
        self.managed_session("vibe-proj", "run")
        return self.create_record()

    def start_managed_server(self):
        self.managed_session("vibe-server", "server")

    def start_dashboard(self):
        result = self.cli("ui", "start")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertTrue(wait_for(self.health, 20), result.stdout + result.stderr)

    def health(self):
        return self.health_at(self.ui_port)

    def health_at(self, port):
        try:
            connection = http.client.HTTPConnection(
                "127.0.0.1", port, timeout=2
            )
            connection.request("GET", "/api/health")
            response = connection.getresponse()
            body = response.read()
            connection.close()
        except OSError:
            return None
        if response.status != 200:
            return None
        try:
            return json.loads(body)
        except ValueError:
            return None

    def token(self):
        return (self.runtime / "web.token").read_text(encoding="utf-8").strip()

    def post(self, path, payload=None):
        body = json.dumps(payload or {}).encode("utf-8")
        connection = http.client.HTTPConnection("127.0.0.1", self.ui_port, timeout=5)
        connection.request(
            "POST",
            path,
            body=body,
            headers={
                "Content-Type": "application/json",
                "Content-Length": str(len(body)),
                "X-Token": self.token(),
                "Origin": "http://127.0.0.1:" + str(self.ui_port),
                "Sec-Fetch-Site": "same-origin",
            },
        )
        response = connection.getresponse()
        data = json.loads(response.read())
        connection.close()
        return response.status, data

    def open_stream(self):
        connection = http.client.HTTPConnection("127.0.0.1", self.ui_port, timeout=5)
        connection.request(
            "GET",
            "/api/stream?name=proj&kind=run&t=" + quote(self.token()),
        )
        connection.sock.settimeout(10)
        response = connection.getresponse()
        self.assertEqual(response.status, 200)
        return connection, response

    def read_stream_to_end(self, response):
        chunks = []
        while True:
            try:
                line = response.readline()
            except (OSError, socket.timeout):
                break
            if not line:
                break
            chunks.append(line)
        return b"".join(chunks)

    def fake_server(self, port, body):
        server = ThreadingHTTPServer(("127.0.0.1", port), FakeHandler)
        server.daemon_threads = True
        server.body = body
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        self.fake_servers.append(server)
        return server

    def start_direct_web(self, port, name="direct-web", **overrides):
        """Startet ``vibe_web.py`` direkt, protokolliert und räumt auf."""
        env = self.cli_env(VIBE_UI_PORT=str(port), **overrides)
        log_path = self.root / f"{name}-{port}.log"
        handle = open(log_path, "w", encoding="utf-8")
        self.addCleanup(handle.close)
        process = subprocess.Popen(
            [sys.executable, str(WEB)],
            env=env,
            stdout=handle,
            stderr=subprocess.STDOUT,
            text=True,
        )
        self.addCleanup(self.stop_process, process)
        return process, log_path

    def stop_process(self, process):
        if process.poll() is None:
            process.terminate()
            try:
                process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait(timeout=5)

    def log_text(self, path):
        try:
            return Path(path).read_text(encoding="utf-8")
        except OSError:
            return ""

    def load_cli_module(self):
        old = {key: os.environ.get(key) for key in self.env}
        os.environ.update(self.env)
        try:
            module = load_cli_surface(CLI, "vibe_lifecycle_under_test")
            return module
        finally:
            for key, value in old.items():
                if value is None:
                    os.environ.pop(key, None)
                else:
                    os.environ[key] = value


class ManagedProcessTest(LifecycleFixture):
    """Nur verwaltete Prozesse werden beendet; alle Kombinationen."""

    def stop(self, target, run_id=None):
        if target == "ui":
            return self.cli("ui", "stop")
        if target == "server":
            return self.cli("server", "stop")
        if run_id:
            return self.cli("stop", "proj", run_id)
        return self.cli("stop", "proj")

    def test_every_combination_of_running_processes(self):
        names = ("ui", "server", "run")
        subsets = [
            set(combination)
            for count in range(len(names) + 1)
            for combination in itertools.combinations(names, count)
        ]
        for target in names:
            for present in subsets:
                with self.subTest(target=target, running=sorted(present)):
                    self.reset_sessions()
                    run_id = None
                    if "ui" in present:
                        self.managed_session("vibe-ui", "ui")
                    if "server" in present:
                        self.managed_session("vibe-server", "server")
                    if "run" in present:
                        run_id = self.start_run()

                    result = self.stop(target, run_id)

                    self.assertEqual(
                        result.returncode, 0, result.stdout + result.stderr
                    )
                    self.assertEqual(
                        self.session_exists("vibe-ui"),
                        "ui" in present and target != "ui",
                        "ui nach Stopp von " + target,
                    )
                    self.assertEqual(
                        self.session_exists("vibe-server"),
                        "server" in present and target != "server",
                        "server nach Stopp von " + target,
                    )
                    self.assertEqual(
                        self.session_exists("vibe-proj"),
                        "run" in present and target != "run",
                        "Lauf nach Stopp von " + target,
                    )

    def test_foreign_sessions_with_the_same_name_are_not_stopped(self):
        for target in ("ui", "server", "run"):
            with self.subTest(target=target):
                self.reset_sessions()
                self.unmanaged_session("vibe-ui")
                self.unmanaged_session("vibe-server")
                self.unmanaged_session("vibe-proj")
                run_id = None
                if target == "run":
                    # Ein Registereintrag allein darf eine fremde Sitzung nicht
                    # zu einer verwalteten machen.
                    run_id = self.create_record()

                result = self.stop(target, run_id)

                self.assertNotEqual(
                    result.returncode, 0, result.stdout + result.stderr
                )
                self.assertIn("gehört nicht", result.stdout + result.stderr)
                self.assertTrue(self.session_exists("vibe-ui"))
                self.assertTrue(self.session_exists("vibe-server"))
                self.assertTrue(self.session_exists("vibe-proj"))

    def test_start_refuses_a_foreign_tmux_session(self):
        self.unmanaged_session("vibe-ui")
        self.unmanaged_session("vibe-server")

        ui = self.cli("ui", "start")
        server = self.cli("server", "start")

        self.assertNotEqual(ui.returncode, 0, ui.stdout + ui.stderr)
        self.assertIn("gehört nicht", ui.stdout + ui.stderr)
        self.assertNotEqual(server.returncode, 0, server.stdout + server.stderr)
        self.assertIn("gehört nicht", server.stdout + server.stderr)
        self.assertTrue(self.session_exists("vibe-ui"))
        self.assertTrue(self.session_exists("vibe-server"))

    def test_projects_named_ui_or_server_do_not_use_their_sessions(self):
        for name in ("ui", "server"):
            project = self.root / name
            (project / ".vibe").mkdir(parents=True)
            (project / ".vibe" / "project.env").write_text(
                "TYPE=generic\nAGENT=tester\n", encoding="utf-8"
            )
        module = self.load_cli_module()

        self.assertNotEqual(module.run_key("ui"), "ui")
        self.assertNotEqual(module.run_key("server"), "server")
        self.assertNotEqual(module.sess("ui"), module.ui_session())
        self.assertNotEqual(module.sess("server"), module.server_session())


class SessionMarkerUnitTest(LifecycleFixture):
    """Die Startbefehle markieren ihre tmux-Sitzung als von vibe verwaltet."""

    def fake_run(self, calls):
        def run(argv, **kwargs):
            calls.append(list(argv))
            if "has-session" in argv:
                return 1, ""
            return 0, ""

        return run

    def test_run_start_marks_the_session(self):
        module = self.load_cli_module()
        calls = []

        class Registry:
            def start(self, **kwargs):
                return {"id": "proj-test"}

            def finish(self, *args, **kwargs):
                return None

        with mock.patch.multiple(
            module.vibe_cli,
            run=self.fake_run(calls),
            project_map=lambda: {"proj": str(self.project)},
            ppath=lambda name: str(self.project),
            is_init=lambda name: True,
            sandbox_status=lambda name: {"enabled": False},
            pause_after_active=lambda name: False,
            penv=lambda name: {"AGENT": "tester"},
            default_agent=lambda: "tester",
            run_key=lambda name: "proj",
            logpath=lambda name, kind="run": str(self.runtime / (name + ".log")),
            run_registry=lambda: Registry(),
        ), mock.patch.object(
            module.vibe_runs, "rotate_log", lambda *args, **kwargs: None
        ):
            module.cmd_run("proj")

        new_sessions = [call for call in calls if "new-session" in call]
        self.assertEqual(len(new_sessions), 1, calls)
        self.assertIn("-e", new_sessions[0])
        self.assertIn("VIBE_MANAGED=run", new_sessions[0])
        self.assertIn("VIBE_RUNTIME=" + str(self.runtime), new_sessions[0])
        self.assertIn("VIBE_PROFILE=prod", new_sessions[0])

    def test_ui_start_marks_the_session(self):
        module = self.load_cli_module()
        calls = []
        with mock.patch.multiple(
            module.vibe_cli,
            run=self.fake_run(calls),
            # AP13: Produktion ruft dashboard_health(bind, port).
            dashboard_health=lambda *args, **kwargs: None,
            port_in_use=lambda host, port: False,
        ), mock.patch.object(module.time, "sleep", lambda seconds: None):
            module.cmd_ui("start")

        new_sessions = [call for call in calls if "new-session" in call]
        self.assertEqual(len(new_sessions), 1, calls)
        self.assertIn("-e", new_sessions[0])
        self.assertIn("VIBE_MANAGED=ui", new_sessions[0])
        self.assertIn("VIBE_RUNTIME=" + str(self.runtime), new_sessions[0])
        self.assertIn("VIBE_PROFILE=prod", new_sessions[0])

    def test_server_start_marks_the_session(self):
        module = self.load_cli_module()
        calls = []
        with mock.patch.multiple(
            module.vibe_cli,
            run=self.fake_run(calls),
            server_health=lambda: None,
            port_in_use=lambda host, port: False,
        ), mock.patch.object(
            module.time, "sleep", lambda seconds: None
        ), mock.patch.object(
            module.vibe_opencode,
            "server_command",
            lambda port: ["opencode", "serve"],
        ):
            module.cmd_server("start")

        new_sessions = [call for call in calls if "new-session" in call]
        self.assertEqual(len(new_sessions), 1, calls)
        self.assertIn("-e", new_sessions[0])
        self.assertIn("VIBE_MANAGED=server", new_sessions[0])
        self.assertIn("VIBE_RUNTIME=" + str(self.runtime), new_sessions[0])
        self.assertIn("VIBE_PROFILE=prod", new_sessions[0])


class InstanceRegistryStartTest(LifecycleFixture):
    """Das Instanzregister beschreibt Dashboard und opencode-Server."""

    def read_registry(self, runtime=None):
        return json.loads(
            (Path(runtime or self.runtime) / "instances.json").read_text(encoding="utf-8")
        )

    def test_ui_start_records_instance_and_uses_runtime_tmux_namespace(self):
        self.install_strict_tmux_wrapper()
        runtime_tmux = self.runtime / "tmux"
        self.track_tmux_dir(runtime_tmux)

        result = self.cli_with(
            {
                "TMUX_TMPDIR": None,
                "TMUX": "/tmp/kein-tmux-socket,1,0",
                "TMUX_PANE": "%9",
            },
            "ui", "start",
        )

        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        health = self.started_dashboard_health()
        self.assertIsNotNone(health)
        self.assertTrue(self.session_exists_in(runtime_tmux, "vibe-ui"))
        self.assertFalse(self.session_exists("vibe-ui"))

        data = self.read_registry()
        self.assertEqual(data.get("version"), 1, data)
        instances = data.get("instances", [])
        self.assertEqual(len(instances), 1, instances)
        entry = instances[0]
        self.assertEqual(entry.get("kind"), "ui", entry)
        self.assertEqual(entry.get("profile"), "prod", entry)
        self.assertEqual(entry.get("session"), "vibe-ui", entry)
        self.assertEqual(entry.get("tmux_server"), "default", entry)
        self.assertEqual(
            Path(entry.get("tmux_tmpdir", "")).resolve(), runtime_tmux.resolve(), entry
        )
        self.assertIsInstance(entry.get("socket"), str, entry)
        pid = entry.get("pid")
        self.assertTrue(
            pid is None or (isinstance(pid, int) and not isinstance(pid, bool) and pid > 0),
            entry,
        )
        self.assertEqual(entry.get("ui_port"), self.ui_port, entry)
        self.assertEqual(entry.get("ui_bind"), "127.0.0.1", entry)
        self.assertTrue(str(entry.get("started") or "").strip(), entry)
        self.assertEqual(Path(entry.get("runtime", "")).resolve(), self.runtime.resolve())
        self.assertEqual(Path(entry.get("install", "")).resolve(), self.install.resolve())
        self.assertEqual(Path(entry.get("workspace", "")).resolve(), self.root.resolve())

        instance_id = entry.get("id")
        self.assertIsInstance(instance_id, str)
        self.assertTrue(instance_id)
        web_instance = (self.runtime / "web.instance").read_text(encoding="utf-8").strip()
        self.assertEqual(web_instance, instance_id)
        self.assertEqual(health.get("instance"), instance_id)

        for name, expected in (
            ("VIBE_MANAGED", "ui"),
            ("VIBE_PROFILE", "prod"),
            ("VIBE_WEB_INSTANCE", instance_id),
        ):
            shown = self.tmux_in(
                runtime_tmux, "show-environment", "-t", "vibe-ui", name
            )
            self.assertEqual(shown.returncode, 0, shown.stderr)
            self.assertEqual(shown.stdout.strip(), name + "=" + expected)
        runtime_marker = self.tmux_in(
            runtime_tmux, "show-environment", "-t", "vibe-ui", "VIBE_RUNTIME"
        )
        self.assertEqual(runtime_marker.returncode, 0, runtime_marker.stderr)
        self.assertEqual(
            Path(runtime_marker.stdout.strip().split("=", 1)[-1]).resolve(),
            self.runtime.resolve(),
        )

    def test_server_start_records_server_instance_in_explicit_namespace(self):
        fake_dir, log = self.fake_tmux_bin(has_error="can't find session")
        path = str(fake_dir) + os.pathsep + self.env.get("PATH", "")

        result = self.cli_with(
            {
                "PATH": path,
                "TMUX_TMPDIR": str(self.tmux_dir),
                "TMUX": "/tmp/kein-tmux-socket,1,0",
                "TMUX_PANE": "%4",
            },
            "server",
            "start",
            timeout=60,
        )

        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        data = self.read_registry()
        self.assertEqual(data.get("version"), 1, data)
        instances = data.get("instances", [])
        self.assertEqual(len(instances), 1, instances)
        entry = instances[0]
        self.assertEqual(entry.get("kind"), "server", entry)
        self.assertEqual(entry.get("profile"), "prod", entry)
        self.assertEqual(entry.get("session"), "vibe-server", entry)
        self.assertEqual(entry.get("tmux_server"), "default", entry)
        self.assertEqual(entry.get("tmux_tmpdir"), str(self.tmux_dir), entry)
        self.assertEqual(entry.get("opencode_port"), self.oc_port, entry)
        self.assertTrue(str(entry.get("id") or "").strip(), entry)
        self.assertTrue(str(entry.get("started") or "").strip(), entry)
        self.assertIsInstance(entry.get("socket"), str, entry)
        pid = entry.get("pid")
        self.assertTrue(
            pid is None or (isinstance(pid, int) and not isinstance(pid, bool) and pid > 0),
            entry,
        )
        self.assertEqual(Path(entry.get("runtime", "")).resolve(), self.runtime.resolve())

        calls = log.read_text(encoding="utf-8").splitlines()
        new_sessions = [line for line in calls if "new-session" in line]
        self.assertEqual(len(new_sessions), 1, calls)
        self.assertIn("VIBE_MANAGED=server", new_sessions[0])
        self.assertIn("VIBE_RUNTIME=" + str(self.runtime), new_sessions[0])
        self.assertIn("VIBE_PROFILE=prod", new_sessions[0])
        self.assertIn("TMUX=|PANE=|TMP=" + str(self.tmux_dir), new_sessions[0])

    def test_ui_start_ignores_a_stale_registry_entry(self):
        fake_dir, log = self.fake_tmux_bin(has_error="can't find session")
        stale = self.instance_entry(
            "veraltet-ui",
            kind="ui",
            session="vibe-ui",
            tmux_tmpdir=self.tmux_dir,
            pid=self.dead_pid(),
        )
        self.write_instances([stale])
        path = str(fake_dir) + os.pathsep + self.env.get("PATH", "")

        result = self.cli_with(
            {
                "PATH": path,
                "TMUX_TMPDIR": str(self.tmux_dir),
                "TMUX": "/tmp/kein-tmux-socket,1,0",
                "TMUX_PANE": "%4",
            },
            "ui",
            "start",
            timeout=60,
        )

        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        instances = self.read_instances()
        self.assertEqual(len(instances), 1, instances)
        self.assertNotEqual(instances[0].get("id"), "veraltet-ui", instances)
        self.assertEqual(instances[0].get("kind"), "ui", instances)
        self.assertEqual(instances[0].get("ui_port"), self.ui_port, instances)
        calls = log.read_text(encoding="utf-8").splitlines()
        new_sessions = [line for line in calls if "new-session" in line]
        self.assertEqual(len(new_sessions), 1, calls)
        self.assertIn("TMUX=|PANE=|TMP=" + str(self.tmux_dir), new_sessions[0])

    def test_ui_start_refuses_an_uncheckable_existing_instance(self):
        fake_dir, log = self.fake_tmux_bin(
            has_error="error connecting to tmux socket (No such file or directory)"
        )
        existing = self.instance_entry(
            "unklar-ui",
            kind="ui",
            session="vibe-ui",
            tmux_tmpdir=self.tmux_dir,
            pid=os.getpid(),
        )
        self.write_instances([existing])
        path = str(fake_dir) + os.pathsep + self.env.get("PATH", "")

        result = self.cli_with(
            {
                "PATH": path,
                "TMUX_TMPDIR": str(self.tmux_dir),
                "TMUX": None,
                "TMUX_PANE": None,
            },
            "ui",
            "start",
            timeout=60,
        )

        self.assertNotEqual(result.returncode, 0, result.stdout + result.stderr)
        fingerprint = (self.runtime / "instances.json").read_text(encoding="utf-8")
        self.assertEqual(json.loads(fingerprint)["instances"], [existing])
        calls = log.read_text(encoding="utf-8").splitlines()
        self.assertFalse(
            [line for line in calls if "new-session" in line],
            "Eine vorhandene, nicht prüfbare Instanz darf keinen zweiten Start auslösen",
        )


class InstanceRegistryStopTest(LifecycleFixture):
    """Stopp/Start finden verwaltete Sitzungen über Namensraum und Register."""

    def test_ui_start_refuses_a_duplicate_instance_and_reports_actual_port(self):
        first = self.cli("ui", "start")
        self.assertEqual(first.returncode, 0, first.stdout + first.stderr)
        health = self.started_dashboard_health()
        entries = self.read_instances()
        self.assertEqual(len(entries), 1, entries)
        instance_id = entries[0].get("id")
        web_instance = (self.runtime / "web.instance").read_text(encoding="utf-8").strip()
        web_token = (self.runtime / "web.token").read_text(encoding="utf-8").strip()
        self.assertEqual(web_instance, instance_id)
        self.assertEqual(health.get("instance"), instance_id)
        other_port = free_port()

        second = self.cli_with(
            {"VIBE_UI_PORT": str(other_port), "TMUX_TMPDIR": str(self.tmux_dir)},
            "ui", "start",
        )

        text = second.stdout + second.stderr
        self.assertNotEqual(second.returncode, 0, text)
        self.assertIn(
            str(self.ui_port), text,
            "Die Meldung muss den tatsächlichen Port der vorhandenen Instanz nennen",
        )
        self.assertIn(
            f"http://127.0.0.1:{self.ui_port}/", text,
            "Die Meldung muss die URL der vorhandenen Instanz nennen",
        )
        self.assertIn(
            "vibe ui stop", text,
            "Die Meldung muss den Weg zum Beenden nennen",
        )
        remaining = self.read_instances()
        self.assertEqual(len(remaining), 1, remaining)
        self.assertEqual(remaining[0].get("id"), instance_id)
        self.assertTrue(self.session_exists("vibe-ui"))
        self.assertEqual(
            (self.runtime / "web.instance").read_text(encoding="utf-8").strip(),
            web_instance,
            "Ein abgelehnter Doppelstart darf web.instance nicht überschreiben",
        )
        self.assertEqual(
            (self.runtime / "web.token").read_text(encoding="utf-8").strip(),
            web_token,
            "Ein abgelehnter Doppelstart darf web.token nicht überschreiben",
        )
        after = self.health()
        self.assertIsNotNone(after)
        self.assertEqual(after.get("instance"), instance_id)
        self.assertIsNone(self.health_at(other_port))

    def test_ui_stop_uses_recorded_explicit_namespace_when_caller_differs(self):
        recorded = self.make_tmux_namespace("r")
        caller = self.make_tmux_namespace("c")
        self.managed_session_in(
            recorded, "vibe-ui", "ui", runtime=self.runtime, profile="prod"
        )
        self.write_instances(
            [
                self.instance_entry(
                    "inst-ui-1",
                    kind="ui",
                    session="vibe-ui",
                    tmux_tmpdir=recorded,
                    pid=None,
                )
            ]
        )

        result = self.cli_with(
            {"TMUX_TMPDIR": str(caller), "TMUX": None, "TMUX_PANE": None},
            "ui", "stop",
        )

        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertFalse(self.session_exists_in(recorded, "vibe-ui"))
        self.assertFalse(self.session_exists_in(caller, "vibe-ui"))
        self.assertEqual(self.read_instances(), [])

    def test_ui_stop_reports_unreachable_namespace_as_error_and_preserves_entry(self):
        unreachable = self.root / "u"
        self.assertFalse(unreachable.exists())
        caller = self.make_tmux_namespace("c")
        entry = self.instance_entry(
            "inst-ui-weg",
            kind="ui",
            session="vibe-ui",
            tmux_tmpdir=unreachable,
            pid=os.getpid(),
        )
        self.write_instances([entry])

        result = self.cli_with(
            {"TMUX_TMPDIR": str(caller), "TMUX": None, "TMUX_PANE": None},
            "ui", "stop",
        )

        text = result.stdout + result.stderr
        self.assertNotEqual(result.returncode, 0, text)
        self.assertNotIn("Dashboard beendet", text)
        self.assertNotIn("Dashboard läuft nicht", text)
        self.assertTrue(
            "nicht erreichbar" in text.lower() or "nicht prüfbar" in text.lower(),
            "Ein nicht erreichbarer Namensraum muss als Fehler gemeldet werden:\n" + text,
        )
        self.assertEqual(self.read_instances(), [entry])

    def test_ui_stop_kills_all_ui_entries_and_keeps_other_kinds(self):
        first_ns = self.make_tmux_namespace("a")
        second_ns = self.make_tmux_namespace("b")
        stale_ns = self.make_tmux_namespace("s")
        caller = self.make_tmux_namespace("c")
        self.managed_session_in(
            first_ns, "vibe-ui", "ui", runtime=self.runtime, profile="prod"
        )
        self.managed_session_in(
            second_ns, "vibe-ui-alt", "ui", runtime=self.runtime, profile="prod"
        )
        self.managed_session_in(
            first_ns, "vibe-server", "server", runtime=self.runtime, profile="prod"
        )
        self.managed_session_in(
            first_ns, "vibe-proj", "run", runtime=self.runtime, profile="prod",
            socket_name="vibe-proj",
        )
        other_runtime = self.root / "_logs-other"
        self.managed_session_in(
            first_ns, "vibe-ui-dev", "ui", runtime=self.runtime, profile="dev"
        )
        self.managed_session_in(
            second_ns, "vibe-ui-other", "ui", runtime=other_runtime, profile="prod"
        )
        foreign = self.tmux_in(
            first_ns, "new-session", "-d", "-s", "fremd", "--",
            "bash", "-lc", "sleep 120",
        )
        self.assertEqual(foreign.returncode, 0, foreign.stderr)
        entries = [
            self.instance_entry(
                "ui-first", kind="ui", session="vibe-ui", tmux_tmpdir=first_ns
            ),
            self.instance_entry(
                "ui-second", kind="ui", session="vibe-ui-alt", tmux_tmpdir=second_ns
            ),
            self.instance_entry(
                "ui-stale", kind="ui", session="vibe-ui-stale", tmux_tmpdir=stale_ns,
                pid=self.dead_pid(),
            ),
            self.instance_entry(
                "server-first", kind="server", session="vibe-server",
                tmux_tmpdir=first_ns,
            ),
            self.instance_entry(
                "ui-dev", kind="ui", session="vibe-ui-dev", tmux_tmpdir=first_ns,
                profile="dev",
            ),
            self.instance_entry(
                "ui-other", kind="ui", session="vibe-ui-other", tmux_tmpdir=second_ns,
                runtime=other_runtime,
            ),
        ]
        self.write_instances(entries)

        result = self.cli_with(
            {"TMUX_TMPDIR": str(caller), "TMUX": None, "TMUX_PANE": None},
            "ui", "stop",
        )

        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertFalse(self.session_exists_in(first_ns, "vibe-ui"))
        self.assertFalse(self.session_exists_in(second_ns, "vibe-ui-alt"))
        self.assertTrue(self.session_exists_in(first_ns, "vibe-server"))
        self.assertTrue(
            self.session_exists_in(first_ns, "vibe-proj", "vibe-proj")
        )
        self.assertTrue(self.session_exists_in(first_ns, "fremd"))
        self.assertTrue(self.session_exists_in(first_ns, "vibe-ui-dev"))
        self.assertTrue(self.session_exists_in(second_ns, "vibe-ui-other"))
        remaining = self.read_instances()
        self.assertEqual(
            {entry.get("id") for entry in remaining},
            {"server-first", "ui-dev", "ui-other"},
            remaining,
        )

    def test_ui_stop_reports_a_session_that_survives_the_kill(self):
        fake_dir, _log = self.fake_tmux_bin(
            has_rc=0, marker_kind="ui", runtime_marker=str(self.runtime)
        )
        survivor = self.instance_entry(
            "ui-widerstand",
            kind="ui",
            session="vibe-ui",
            tmux_tmpdir=self.tmux_dir,
        )
        self.write_instances([survivor])
        path = str(fake_dir) + os.pathsep + self.env.get("PATH", "")

        result = self.cli_with(
            {
                "PATH": path,
                "TMUX_TMPDIR": str(self.tmux_dir),
                "TMUX": None,
                "TMUX_PANE": None,
            },
            "ui", "stop",
        )

        text = result.stdout + result.stderr
        self.assertNotEqual(result.returncode, 0, text)
        self.assertNotIn("Dashboard beendet", text)
        self.assertTrue(
            "nicht" in text.lower() or "fehl" in text.lower() or "noch" in text.lower(),
            "Das Überleben der Sitzung muss ehrlich gemeldet werden:\n" + text,
        )
        self.assertEqual(self.read_instances(), [survivor])

    def test_server_stop_uses_registry_and_keeps_ui_and_run(self):
        first_ns = self.make_tmux_namespace("a")
        caller = self.make_tmux_namespace("c")
        self.managed_session_in(
            first_ns, "vibe-server", "server", runtime=self.runtime, profile="prod"
        )
        self.managed_session_in(
            first_ns, "vibe-ui", "ui", runtime=self.runtime, profile="prod"
        )
        self.managed_session_in(
            first_ns, "vibe-proj", "run", runtime=self.runtime, profile="prod",
            socket_name="vibe-proj",
        )
        entries = [
            self.instance_entry(
                "server-1", kind="server", session="vibe-server",
                tmux_tmpdir=first_ns,
            ),
            self.instance_entry(
                "ui-1", kind="ui", session="vibe-ui", tmux_tmpdir=first_ns
            ),
        ]
        self.write_instances(entries)

        result = self.cli_with(
            {"TMUX_TMPDIR": str(caller), "TMUX": None, "TMUX_PANE": None},
            "server", "stop",
        )

        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertFalse(self.session_exists_in(first_ns, "vibe-server"))
        self.assertTrue(self.session_exists_in(first_ns, "vibe-ui"))
        self.assertTrue(
            self.session_exists_in(first_ns, "vibe-proj", "vibe-proj")
        )
        remaining = self.read_instances()
        self.assertEqual([entry.get("id") for entry in remaining], ["ui-1"], remaining)

    def test_ui_stop_partial_failure_kills_reachable_and_reports_unreachable(self):
        reachable = self.make_tmux_namespace("a")
        unreachable = self.root / "u"
        caller = self.make_tmux_namespace("c")
        self.managed_session_in(
            reachable, "vibe-ui", "ui", runtime=self.runtime, profile="prod"
        )
        gone_entry = self.instance_entry(
            "ui-weg", kind="ui", session="vibe-ui-weg",
            tmux_tmpdir=unreachable, pid=os.getpid(),
        )
        ok_entry = self.instance_entry(
            "ui-ok", kind="ui", session="vibe-ui", tmux_tmpdir=reachable
        )
        self.write_instances([ok_entry, gone_entry])

        result = self.cli_with(
            {"TMUX_TMPDIR": str(caller), "TMUX": None, "TMUX_PANE": None},
            "ui", "stop",
        )

        text = result.stdout + result.stderr
        self.assertNotEqual(result.returncode, 0, text)
        self.assertFalse(self.session_exists_in(reachable, "vibe-ui"))
        remaining = self.read_instances()
        self.assertEqual(
            [entry.get("id") for entry in remaining], ["ui-weg"], remaining
        )
        self.assertTrue(
            "nicht erreichbar" in text.lower() or "nicht prüfbar" in text.lower(),
            text,
        )

    def test_registry_stop_retries_transient_unverifiable_post_kill_state(self):
        fake_dir, _log = self.stateful_fake_tmux_bin(marker_kind="server")
        entry = self.instance_entry(
            "server-transient",
            kind="server",
            session="vibe-server",
            tmux_tmpdir=self.tmux_dir,
        )
        self.write_instances([entry])
        path = str(fake_dir) + os.pathsep + self.env.get("PATH", "")

        result = self.cli_with(
            {
                "PATH": path,
                "TMUX_TMPDIR": str(self.tmux_dir),
                "TMUX": None,
                "TMUX_PANE": None,
            },
            "server", "stop",
        )

        text = result.stdout + result.stderr
        self.assertEqual(result.returncode, 0, text)
        self.assertIn("opencode-Server beendet", text)
        self.assertNotIn("nicht prüfbar", text)
        self.assertEqual(self.read_instances(), [])

    def test_legacy_stop_retries_transient_unverifiable_post_kill_state(self):
        fake_dir, _log = self.stateful_fake_tmux_bin(marker_kind="server")
        path = str(fake_dir) + os.pathsep + self.env.get("PATH", "")

        result = self.cli_with(
            {
                "PATH": path,
                "TMUX_TMPDIR": str(self.tmux_dir),
                "TMUX": None,
                "TMUX_PANE": None,
            },
            "server", "stop",
        )

        text = result.stdout + result.stderr
        self.assertEqual(result.returncode, 0, text)
        self.assertIn("opencode-Server beendet", text)
        self.assertNotIn("nicht prüfbar", text)

    def test_registry_stop_fails_and_preserves_entry_when_post_kill_state_stays_unverifiable(self):
        fake_dir, _log = self.stateful_fake_tmux_bin(
            marker_kind="server", persistent=True
        )
        entry = self.instance_entry(
            "server-unpruefbar",
            kind="server",
            session="vibe-server",
            tmux_tmpdir=self.tmux_dir,
        )
        self.write_instances([entry])
        path = str(fake_dir) + os.pathsep + self.env.get("PATH", "")

        result = self.cli_with(
            {
                "PATH": path,
                "TMUX_TMPDIR": str(self.tmux_dir),
                "TMUX": None,
                "TMUX_PANE": None,
            },
            "server", "stop",
            timeout=60,
        )

        text = result.stdout + result.stderr
        self.assertNotEqual(result.returncode, 0, text)
        self.assertIn("nicht prüfbar", text)
        self.assertNotIn("opencode-Server beendet", text)
        self.assertEqual(self.read_instances(), [entry])


class UiStatusTest(LifecycleFixture):
    """``vibe ui status`` meldet aktive Instanzen ohne Nebeneffekte."""

    def test_status_without_dashboard_reports_not_running_and_creates_nothing(self):
        result = self.cli_with(
            {"TMUX_TMPDIR": None, "TMUX": None, "TMUX_PANE": None},
            "ui", "status",
        )

        text = result.stdout + result.stderr
        self.assertEqual(result.returncode, 0, text)
        self.assertIn("läuft nicht", text.lower(), text)
        self.assertEqual(
            list(self.runtime.iterdir()),
            [],
            "vibe ui status darf keine Laufzeitdateien oder tmux-Ordner anlegen",
        )

    def test_status_lists_active_dashboard_url_and_instance(self):
        first = self.cli("ui", "start")
        self.assertEqual(first.returncode, 0, first.stdout + first.stderr)
        self.started_dashboard_health()
        entries = self.read_instances()
        self.assertEqual(len(entries), 1, entries)
        instance_id = entries[0].get("id")
        other_port = free_port()

        result = self.cli_with(
            {"VIBE_UI_PORT": str(other_port)}, "ui", "status"
        )

        text = result.stdout + result.stderr
        self.assertEqual(result.returncode, 0, text)
        self.assertIn(f"http://127.0.0.1:{self.ui_port}/", text)
        self.assertIn(instance_id, text)
        self.assertNotIn(f"http://127.0.0.1:{other_port}/", text)


class DashboardOwnerTest(LifecycleFixture):
    """Direkte Dashboard-Prozesse respektieren die Laufzeitbindung."""

    def test_second_direct_dashboard_is_refused_and_preserves_runtime_binding(self):
        first = self.cli("ui", "start")
        self.assertEqual(first.returncode, 0, first.stdout + first.stderr)
        health = self.started_dashboard_health()
        instance_id = health.get("instance")
        web_instance = (self.runtime / "web.instance").read_text(encoding="utf-8").strip()
        web_token = (self.runtime / "web.token").read_text(encoding="utf-8").strip()
        self.assertEqual(web_instance, instance_id)
        other_port = free_port()

        process, log_path = self.start_direct_web(other_port, name="second")
        exited = wait_for(lambda: process.poll() is not None, 10)
        output = self.log_text(log_path)
        if not exited:
            self.stop_process(process)
            self.fail(
                "Ein zweiter direkter vibe-web-Prozess lief trotz aktiver "
                "Dashboard-Instanz weiter:\n" + self.log_text(log_path)
            )

        self.assertNotEqual(process.returncode, 0, output)
        self.assertIn(instance_id, output)
        self.assertIn(f"http://127.0.0.1:{self.ui_port}/", output)
        self.assertIn("vibe ui stop", output)
        self.assertEqual(
            (self.runtime / "web.instance").read_text(encoding="utf-8").strip(),
            web_instance,
            "Der abgelehnte Direktstart darf web.instance nicht überschreiben",
        )
        self.assertEqual(
            (self.runtime / "web.token").read_text(encoding="utf-8").strip(),
            web_token,
            "Der abgelehnte Direktstart darf web.token nicht überschreiben",
        )
        after = self.health()
        self.assertIsNotNone(after)
        self.assertEqual(after.get("instance"), instance_id)
        self.assertIsNone(self.health_at(other_port))

    def test_stale_owner_is_taken_over_after_crash(self):
        first_port = free_port()
        first, first_log = self.start_direct_web(first_port, name="crash")
        self.assertTrue(
            wait_for(lambda: self.health_at(first_port), 20),
            "Erster direkter vibe-web-Prozess startete nicht:\n"
            + self.log_text(first_log),
        )
        first_instance = self.health_at(first_port).get("instance")
        self.assertTrue(first_instance)

        first.kill()
        first.wait(timeout=5)
        self.assertTrue(wait_for(lambda: self.health_at(first_port) is None, 5))

        second_port = free_port()
        second, second_log = self.start_direct_web(second_port, name="takeover")
        self.assertTrue(
            wait_for(lambda: self.health_at(second_port), 20),
            "Nach einem abgestürzten Vorgänger muss ein neuer Start möglich sein:\n"
            + self.log_text(second_log),
        )
        second_health = self.health_at(second_port)
        second_instance = second_health.get("instance")
        self.assertNotEqual(first_instance, second_instance)
        self.assertEqual(
            (self.runtime / "web.instance").read_text(encoding="utf-8").strip(),
            second_instance,
        )
        owner_path = self.runtime / "web.owner"
        self.assertTrue(
            owner_path.exists(),
            "prepare_runtime muss die Laufzeitbindung in web.owner festhalten",
        )
        owner_text = owner_path.read_text(encoding="utf-8")
        self.assertIn(str(second.pid), owner_text)
        self.assertIn(second_instance, owner_text)

    def test_owner_is_taken_over_after_ui_stop(self):
        first = self.cli("ui", "start")
        self.assertEqual(first.returncode, 0, first.stdout + first.stderr)
        first_health = self.started_dashboard_health()
        first_instance = first_health.get("instance")

        stopped = self.cli("ui", "stop")
        self.assertEqual(stopped.returncode, 0, stopped.stdout + stopped.stderr)
        self.assertTrue(wait_for(lambda: not self.session_exists("vibe-ui"), 10))

        port = free_port()
        process, log_path = self.start_direct_web(port, name="after-stop")
        self.assertTrue(
            wait_for(lambda: self.health_at(port), 20),
            "Nach vibe ui stop muss ein direkter Start möglich sein:\n"
            + self.log_text(log_path),
        )
        health = self.health_at(port)
        self.assertNotEqual(first_instance, health.get("instance"))
        owner_path = self.runtime / "web.owner"
        self.assertTrue(
            owner_path.exists(),
            "prepare_runtime muss die Laufzeitbindung in web.owner festhalten",
        )
        owner_text = owner_path.read_text(encoding="utf-8")
        self.assertIn(str(process.pid), owner_text)
        self.assertIn(health.get("instance"), owner_text)


class TwoRuntimeIsolationTest(LifecycleFixture):
    """Gleicher Sitzungsname in getrennten Laufzeiten kollidiert nicht."""

    def test_prod_and_dev_dashboards_with_separate_paths_are_independent(self):
        self.install_strict_tmux_wrapper()
        dev_root = self.root / "dev"
        dev_workspace = dev_root / "workspace"
        dev_workspace.mkdir(parents=True)
        dev_install = dev_root / "_toolchain"
        dev_install.mkdir()
        dev_runtime = dev_root / "_logs"
        dev_runtime.mkdir()
        dev_port = free_port()
        dev_oc_port = free_port()
        self.track_tmux_dir(self.runtime / "tmux")
        self.track_tmux_dir(dev_runtime / "tmux")
        base = {"TMUX_TMPDIR": None, "TMUX": None, "TMUX_PANE": None}

        first = self.cli_with(base, "ui", "start")
        self.assertEqual(first.returncode, 0, first.stdout + first.stderr)
        prod_health = self.started_dashboard_health(self.ui_port)
        second = self.cli_with(
            {
                **base,
                "VIBE_PROFILE": "dev",
                "VIBE": str(dev_workspace),
                "VIBE_INSTALL": str(dev_install),
                "VIBE_RUNTIME": str(dev_runtime),
                "VIBE_UI_PORT": str(dev_port),
                "VIBE_OPENCODE_PORT": str(dev_oc_port),
            },
            "ui", "start",
        )
        self.assertEqual(second.returncode, 0, second.stdout + second.stderr)
        dev_health = self.started_dashboard_health(dev_port)

        self.assertNotEqual(prod_health.get("instance"), dev_health.get("instance"))
        self.assertTrue(self.session_exists_in(self.runtime / "tmux", "vibe-ui"))
        self.assertTrue(
            self.session_exists_in(dev_runtime / "tmux", "vibe-ui-dev")
        )
        prod_entries = self.read_instances(self.runtime)
        dev_entries = self.read_instances(dev_runtime)
        self.assertEqual(len(prod_entries), 1, prod_entries)
        self.assertEqual(len(dev_entries), 1, dev_entries)
        self.assertEqual(prod_entries[0].get("profile"), "prod", prod_entries)
        self.assertEqual(dev_entries[0].get("profile"), "dev", dev_entries)
        self.assertEqual(
            (self.runtime / "web.instance").read_text(encoding="utf-8").strip(),
            prod_health.get("instance"),
        )
        self.assertEqual(
            (dev_runtime / "web.instance").read_text(encoding="utf-8").strip(),
            dev_health.get("instance"),
        )

    def test_two_runtimes_with_same_ui_session_name_are_independent(self):
        self.install_strict_tmux_wrapper()
        other_runtime = self.root / "r2"
        other_runtime.mkdir()
        other_port = free_port()
        other_oc_port = free_port()
        self.track_tmux_dir(self.runtime / "tmux")
        self.track_tmux_dir(other_runtime / "tmux")
        base = {"TMUX_TMPDIR": None, "TMUX": None, "TMUX_PANE": None}

        first = self.cli_with(base, "ui", "start")
        self.assertEqual(first.returncode, 0, first.stdout + first.stderr)
        self.started_dashboard_health(self.ui_port)
        second = self.cli_with(
            {
                **base,
                "VIBE_RUNTIME": str(other_runtime),
                "VIBE_UI_PORT": str(other_port),
                "VIBE_OPENCODE_PORT": str(other_oc_port),
            },
            "ui", "start",
        )
        self.assertEqual(second.returncode, 0, second.stdout + second.stderr)
        self.started_dashboard_health(other_port)

        self.assertTrue(self.session_exists_in(self.runtime / "tmux", "vibe-ui"))
        self.assertTrue(self.session_exists_in(other_runtime / "tmux", "vibe-ui"))
        self.assertEqual(len(self.read_instances(self.runtime)), 1)
        self.assertEqual(len(self.read_instances(other_runtime)), 1)

        stopped = self.cli_with(
            {
                "TMUX_TMPDIR": str(self.tmux_dir),
                "TMUX": None,
                "TMUX_PANE": None,
            },
            "ui", "stop",
        )

        self.assertEqual(stopped.returncode, 0, stopped.stdout + stopped.stderr)
        self.assertFalse(self.session_exists_in(self.runtime / "tmux", "vibe-ui"))
        self.assertTrue(self.session_exists_in(other_runtime / "tmux", "vibe-ui"))
        self.assertIsNotNone(self.health_at(other_port))
        self.assertEqual(self.read_instances(self.runtime), [])
        entries = self.read_instances(other_runtime)
        self.assertEqual(len(entries), 1, entries)
        self.assertEqual(entries[0].get("ui_port"), other_port, entries)


class PortTest(LifecycleFixture):
    """Ein belegter Port und ein fremder Dienst werden nicht für vibe gehalten."""

    def test_dashboard_start_refuses_a_foreign_service_on_its_port(self):
        self.fake_server(self.ui_port, b"<html>fremder Dienst</html>")

        result = self.cli("ui", "start")

        self.assertNotEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("belegt", result.stdout + result.stderr)
        self.assertFalse(self.session_exists("vibe-ui"))

    def test_dashboard_start_refuses_a_foreign_vibe_lookalike(self):
        (self.runtime / "web.instance").write_text("echte-instanz\n", encoding="utf-8")
        self.fake_server(
            self.ui_port,
            b'{"ok":true,"app":"vibe","api":1,"instance":"fremde-instanz"}',
        )

        result = self.cli("ui", "start")

        self.assertNotEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("belegt", result.stdout + result.stderr)
        self.assertFalse(self.session_exists("vibe-ui"))

    def test_opencode_start_refuses_a_foreign_service_on_its_port(self):
        self.fake_server(self.oc_port, b"<html>fremder Dienst</html>")

        result = self.cli("server", "start")

        self.assertNotEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("belegt", result.stdout + result.stderr)
        self.assertFalse(self.session_exists("vibe-server"))

    def test_opencode_status_requires_a_healthy_opencode_answer(self):
        self.fake_server(self.oc_port, b"<html>fremder Dienst</html>")
        foreign = self.cli("server", "status")
        self.assertIn("aus", foreign.stdout)

        server = self.fake_servers.pop()
        server.shutdown()
        server.server_close()
        self.fake_server(
            self.oc_port, b'{"healthy":true,"version":"2.1.4"}'
        )
        healthy = self.cli("server", "status")
        self.assertIn("läuft", healthy.stdout)


class DashboardLifecycleTest(LifecycleFixture):
    """Dashboard beenden lässt Läufe und opencode am Leben."""

    def setUp(self):
        super().setUp()
        self.run_id = self.start_run()
        self.start_managed_server()
        self.start_dashboard()

    def test_shutdown_ends_streams_and_keeps_run_and_opencode(self):
        connection, response = self.open_stream()
        first = response.readline()
        self.assertTrue(first.startswith(b"data: "), first)

        status, data = self.post("/api/shutdown")
        self.assertEqual(status, 200, data)
        self.assertTrue(data["ok"])

        rest = self.read_stream_to_end(response)
        connection.close()
        self.assertIn("Dashboard wird beendet".encode(), rest)
        self.assertTrue(wait_for(lambda: not self.session_exists("vibe-ui"), 10))
        self.assertTrue(self.session_exists("vibe-proj"))
        self.assertTrue(self.session_exists("vibe-server"))

    def test_dashboard_stop_command_keeps_run_and_opencode(self):
        result = self.cli("ui", "stop")

        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertTrue(wait_for(lambda: not self.session_exists("vibe-ui"), 10))
        self.assertTrue(self.session_exists("vibe-proj"))
        self.assertTrue(self.session_exists("vibe-server"))

    def test_opencode_stop_keeps_dashboard_and_run(self):
        result = self.cli("server", "stop")

        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertFalse(self.session_exists("vibe-server"))
        self.assertTrue(self.session_exists("vibe-ui"))
        self.assertTrue(self.session_exists("vibe-proj"))
        self.assertIsNotNone(self.health())

    def test_closed_browser_tab_keeps_dashboard_and_run_alive(self):
        connection, response = self.open_stream()
        self.assertTrue(response.readline().startswith(b"data: "))
        connection.close()

        time.sleep(2.5)

        self.assertIsNotNone(self.health())
        self.assertTrue(self.session_exists("vibe-ui"))
        self.assertTrue(self.session_exists("vibe-proj"))

    def test_restart_keeps_run_and_opencode(self):
        before = self.health()
        self.assertIsNotNone(before)
        status, data = self.post("/api/shutdown")
        self.assertEqual(status, 200, data)
        self.assertTrue(wait_for(lambda: not self.session_exists("vibe-ui"), 10))

        self.start_dashboard()

        after = self.health()
        self.assertIsNotNone(after)
        self.assertNotEqual(before["instance"], after["instance"])
        self.assertTrue(self.session_exists("vibe-proj"))
        self.assertTrue(self.session_exists("vibe-server"))

    def test_sigterm_ends_streams_cleanly(self):
        # Das Dashboard aus setUp belegt den Port bereits; für den direkten
        # Prozess wird ein eigener Port verwendet.
        self.cli("ui", "stop")
        # wait_for pollt und kehrt bei Erfolg sofort zurück; grosszuegige
        # Frist fuer Parallel-Last (8 Jobs), keine verschenkte Zeit im
        # Normalfall.
        self.assertTrue(wait_for(lambda: not self.session_exists("vibe-ui"), 60))

        port = free_port()
        env = dict(self.env)
        env["VIBE_UI_PORT"] = str(port)
        process = subprocess.Popen(
            [sys.executable, str(WEB)],
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
        )
        self.addCleanup(lambda: process.poll() is None and process.kill())

        def direct_health():
            try:
                connection = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
                connection.request("GET", "/api/health")
                response = connection.getresponse()
                ok = response.status == 200
                response.read()
                connection.close()
                return ok
            except OSError:
                return False

        # Der separate vibe-web-Prozess braucht unter Parallel-Last
        # deutlich laenger als 20 s bis zur ersten gesunden Antwort;
        # wait_for beendet sofort, sobald healthy.
        self.assertTrue(wait_for(direct_health, 60))
        token = (self.runtime / "web.token").read_text(encoding="utf-8").strip()
        connection = http.client.HTTPConnection("127.0.0.1", port, timeout=30)
        connection.request(
            "GET", "/api/stream?name=proj&kind=run&t=" + quote(token)
        )
        connection.sock.settimeout(30)
        response = connection.getresponse()
        self.assertEqual(response.status, 200)
        self.assertTrue(response.readline().startswith(b"data: "))

        process.terminate()
        rest = self.read_stream_to_end(response)
        connection.close()
        output = process.communicate(timeout=60)[0]

        self.assertEqual(process.returncode, 0, output)
        self.assertIn("vibe-web beendet.", output)
        self.assertIn("Dashboard wird beendet".encode(), rest)
        self.assertTrue(self.session_exists("vibe-proj"))
        self.assertTrue(self.session_exists("vibe-server"))


if __name__ == "__main__":
    unittest.main()
