#!/usr/bin/env python3
"""Allgemeiner Paket-Läufer. Aufruf: vibe-run.sh <projektordner> [agent] [modell]

Dieses Modul ist die nach Python verlagerte Logik von ``bin/vibe-run.sh``
(GH-150). Die Shell bleibt ein dünner Wrapper, der nur den Interpreter findet
und dieses Modul mit denselben Argumenten und derselben Umgebung startet.

Kostenbremse: MAX_PACKAGES in .vibe/project.env (oder Umgebungsvariable
VIBE_MAX_PACKAGES) begrenzt die Zahl der bearbeiteten Pakete; MAX_RETRIES
begrenzt die Wiederholungen je Arbeitspaket. Wiederholungen zählen nicht als
eigenes Paket.

Abschluss-Gates: Der Lauf startet nur auf einem sauberen Git-Integrationsstand
(Preflight). Jedes Paket läuft in einer eigenen Arbeitskopie unter
$VIBE_RUNTIME/worktrees/<ID>. Erst wenn Commit, Ticket-Nachweis,
Feature-Dokumentation, Review mit "Verdict: PASS", saubere Arbeitskopie und
Paketprüfung vorliegen, wird der Paketbranch per Fast-Forward gemergt und die
Arbeitskopie entfernt. Quota- und Anmeldefehler halten sofort an; Netz- und
sonstige Fehler werden begrenzt wiederholt. Fehlt der Test- oder Review-Agent,
ist das Paket blockiert.
"""

import hashlib
import json
import os
import re
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path

from vibe import vibe_opencode
from vibe import vibe_runner_git as git
from vibe import vibe_runner_tmux as tmux

# GH-226: Der Läufer läuft auch in Testinstallationen und älteren Ständen, die
# nur die bisherigen Läufermodule mitbringen. Fehlen Team-/Agentenmodule, bleibt
# die Teamauflösung aus; der bestehende Projektpfad ist davon unberührt.
try:
    from vibe import vibe_agents, vibe_teams, vibe_tickets
except ImportError:  # pragma: no cover - unvollständige Installation
    vibe_agents = None
    vibe_teams = None
    vibe_tickets = None

# B17: Produktivpfade gehören ausschließlich in den UI-/Service-Prozess.
# Agenten und Prüfungen erhalten eine bereinigte Umgebung; Laufsteuerung wie
# VIBE_LOGNAME bleibt erhalten. Der Laufzeitordner wird dereferenziert, damit
# Sandbox-Bindungen und der Rückfrage-Hinweis denselben Pfad nennen.
# AP6 (T-BR1): VIBE_UI_BIND/VIBE_UI_PORT leitet vibe_paths aus ui.json ab; das
# Dashboard vererbt sie an den Läufer. Ungefiltert zwingen sie Testserver an
# die produktive LAN-Bindung. GITHUB_AUTO_MERGE kommt über `set -a` aus der
# Projektdatei; Prüfungen und Harnesses erwarten den Standard PR-only. HOME
# bleibt bewusst gesetzt: git-Identität und opencode-Daten brauchen es.
VIBE_CLEAN_ENV = [
    "VIBE",
    "VIBE_PROFILE",
    "VIBE_INSTALL",
    "VIBE_STATE",
    "VIBE_RUNTIME",
    "VIBE_DATA",
    "VIBE_CONFIG_FILE",
    "VIBE_AGENTS_DIR",
    "VIBE_UI_BIND",
    "VIBE_UI_PORT",
    "GITHUB_AUTO_MERGE",
]

# Pfade und Laufzustand. Die Werte werden von ``_main`` gesetzt; die
# Vorgaben machen die Moduloberfläche auch beim Import und in Fehlerpfaden
# (EXIT-Aufräumen) benutzbar.
P = ""
VIBE_ROOT = ""
INSTALL = ""
RUNTIME = ""
V = ""
BIN = ""
RUNS_PY = ""
PACKAGES_PY = ""
OPENCODE_PORT = ""
PASSWORD_FILE = ""
CURL_AUTH: list[str] = []
HAS_SERVER_PASSWORD = 0
OPENCODE_SERVER_PASSWORD = ""
NAME = ""
LOG = ""
VLOG = ""
PAUSE_FLAG = ""
REPORT = ""
SERVER_JSON = ""
SERVER_LOG = ""
SERVER_PID_FILE = ""
SERVER_FAILED_FILE = ""
SERVER_ARGS = ["--standalone"]
PRIVATE_SERVER = 0
SANDBOX_STATE = "off"
HAS_PROJECT_MODELS = 0
HAS_MCP_OVERRIDES = 0
BASE_OPENCODE_CONFIG_CONTENT = ""
HOST_OPENCODE_CONFIG_CONTENT = ""
BASE_MODEL = ""
BASE_MODEL_ARGS: list[str] = []
STREAM_FILTER = ["cat"]
RUN_ID = ""
RUN_SESSION = ""
AGENT = ""
MODEL = ""
MODEL_ARGS: list[str] = []
CONTINUE_SESSION = ""
RESUME_PACKAGE = ""
STATE = ""
HARNESS = "opencode"
HARNESS_CLI = ""
GATES_CLI = ""
GATE_PACKAGES = ""
GATE_RETRIES = ""
GATE_REPAIR_ROUNDS = ""
GATE_ASSIST_ROUNDS = ""
GATE_OVERRIDE_EFF = ""
MAXP = 80
MAXR = 2
RETRY_DELAY = 0
TRIES_PER_ITEM = 3
QUESTION_HINT = ""
HASHFILE = ""
PREFLIGHT_ACTION_FILE = ""
REPAIR_MAX_ROUNDS = "2"
ASSIST_MAX_ROUNDS = "10"
RESUME_SESSION = ""
RESUME_WORKTREE = ""
CONTINUE_PENDING = ""
BASE_BRANCH = ""
PAUSED = 0
LAST_ID = ""
STOP = 0
PACKAGES = 0
SKIP = ""
CLOSED: list[str] = []
CLOSED_BRANCH: list[str] = []
CLOSED_COMMIT: list[str] = []
CLOSED_PR: list[str] = []
BLOCKED_IDS: list[str] = []
BLOCKED_REPORT: list[str] = []
BLOCK_REASON = ""
WAITING_MERGE: list[str] = []
VERIFIED_SQUASH = 0
BASELINE = ""
REMOTE_MODE = ""
REMOTE_OUT = ""
PACKAGE_BASE = ""
GIT_CONFIG_DIGEST = ""
WT = ""
BRANCH = ""
RECONNECT = 0
ID = ""
TICKET_TYPE = ""
TITLE = ""
DESCRIPTION = ""
PRIORITY = ""
ORDERED = 0
ATTEMPT = 0
PACKAGE_DONE = 0
REPAIR_ROUNDS = 0
REPAIR_ERROR = ""
REPAIR_FINDING = ""
REPAIR_DETAILS = ""
REPAIR_RC = 0
PACKAGE_OK = 0
PACKAGE_TEST_OUT = ""
GATE_OUT = ""
BARRIER_ACTION = ""
BARRIER_INSTRUCTION = ""
BARRIER_NOTE = ""
PKG_HASH_PROJECT_ENV = ""
TAMPERED_FILE = ""
EXTERN_ENDED = 0
AGENT_PID = ""
_AGENT_PROC = None
ASSIST_ROUNDS = 0
PREFLIGHT_OUT = ""
PREFLIGHT_RC = 0
PREFLIGHT_ACTION = ""
PREFLIGHT_INSTRUCTION = ""
PREFLIGHT_SOURCE = ""
ASSIST_ORIGIN = ""
ASSIST_PROMPT = ""
ASSIST_RC = 0
DIRTY_NOW = ""
INTEGRATION_DIRTY = ""
INTEGRATION_RC = 0
VOUT = ""
VRC = 0
RC = 0
CLASS = ""
LOG_START_LINE = 0
BASE_SESSION = ""
ATTEMPT_SESSION = ""
STORED_SESSION = ""
GH_COMPLETE_OUT = ""
GH_COMPLETE_RC = 0
GH_MERGE_OUT = ""
GH_MERGE_RC = 0
PR_URL = ""
WT_SESSION = ""
REMOTE_PULL_OUT = ""
REMOTE_PREPARE_OUT = ""
REMOTE_PREPARE_RC = 0
RUN_MODE = ""
PROMPT = ""
REPAIR_LOG_START = 0
PLATFORM_INSTRUCTIONS_PATH = ""
PROJECT_MODELS_FLAG = ""

_QUESTION_BASE = (
    "Wenn eine fachliche Entscheidung offen ist, stelle eine Rückfrage mit "
    'vibe ask "Frage" --option "A" --option "B"; sie erscheint im Dashboard. '
    "Ohne Antwort im Zeitlimit endet der Befehl mit Exit-Code 3, die Frage "
    "bleibt offen; setze danach mit vibe ask --wait <id> fort. Im autonomen "
    "Modus sind Rückfragen nicht möglich: vibe ask meldet das direkt und du "
    "entscheidest selbst; der Nutzer ist nicht erreichbar. Wird der Modus "
    "während des Wartens eingeschaltet, endet das Warten sofort; dokumentiere "
    'die Entscheidung mit vibe answer <id> --text "..." --by agent.'
)


# --------------------------------------------------------------------------
# Ausgabe und Hilfsprozesse
# --------------------------------------------------------------------------


def _append_text(path, text):
    if not path:
        return
    try:
        with open(path, "a", encoding="utf-8", errors="replace") as handle:
            handle.write(text)
    except OSError:
        pass


def _append_bytes(path, data):
    if not path:
        return
    try:
        with open(path, "ab") as handle:
            handle.write(data)
    except OSError:
        pass


def _write_stdout_bytes(data):
    stream = getattr(sys.stdout, "buffer", None)
    try:
        if stream is not None:
            stream.write(data)
            stream.flush()
        else:
            sys.stdout.write(data.decode("utf-8", "replace"))
            sys.stdout.flush()
    except (OSError, ValueError):
        # A closed tmux pty or a vanished consumer must not abort the runner
        # (and especially not the signal path); the log still receives it.
        pass


def _write_raw(text):
    try:
        sys.stdout.write(text)
        sys.stdout.flush()
    except (OSError, ValueError):
        pass


def tee(message, *extra_paths):
    """``printf '%s\\n' "$message" | tee -a LOG [extra...]``."""
    text = str(message)
    _write_raw(text + "\n")
    _append_text(LOG, text + "\n")
    for path in extra_paths:
        _append_text(path, text + "\n")


def log_only(message):
    """Write one line to the run log only."""
    _append_text(LOG, str(message) + "\n")


def _run_logged(argv, cwd=None, env=None):
    """Run with stdout+stderr appended to the run log."""
    with open(LOG, "ab") as handle:
        return subprocess.run(
            argv,
            cwd=cwd,
            env=env,
            stdout=handle,
            stderr=subprocess.STDOUT,
            check=False,
        ).returncode


def _capture_stdout(argv, cwd=None, env=None):
    """Capture stdout, append stderr to the run log (``2>>LOG``)."""
    with open(LOG, "ab") as handle:
        result = subprocess.run(
            argv,
            cwd=cwd,
            env=env,
            stdout=subprocess.PIPE,
            stderr=handle,
            text=True,
            errors="replace",
            check=False,
        )
    return result.returncode, (result.stdout or "").rstrip("\n")


def _capture_stdout_silent_stderr(argv, cwd=None, env=None):
    result = subprocess.run(
        argv,
        cwd=cwd,
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        text=True,
        errors="replace",
        check=False,
    )
    return result.returncode, (result.stdout or "").rstrip("\n")


def _capture_both(argv, cwd=None, env=None):
    """Capture stdout+stderr together (``$(... 2>&1)``)."""
    result = subprocess.run(
        argv,
        cwd=cwd,
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        errors="replace",
        check=False,
    )
    return result.returncode, (result.stdout or "").rstrip("\n")


def _clean_env():
    return {key: value for key, value in os.environ.items() if key not in VIBE_CLEAN_ENV}


def _python(script, *arguments):
    """Startet ein Paketmodul als ``-m`` statt über seinen Dateipfad.

    Alle Programmodule liegen im Paketordner ``BIN``. Ein dortiger Pfad wird
    als ``python3 -m vibe.<stem>`` ausgeführt; Kindprozesse erben das
    ``PYTHONPATH`` des Launchers. Pfade außerhalb dieses Ordners (etwa aus
    Tests oder älteren Installationen) bleiben unverändert Dateiaufrufe.
    """
    text = str(script)
    if BIN:
        package_dir = os.path.realpath(BIN)
        resolved = os.path.realpath(text)
        if os.path.dirname(resolved) == package_dir and resolved.endswith(".py"):
            stem = os.path.splitext(os.path.basename(resolved))[0]
            return ["python3", "-m", "vibe." + stem, *[str(argument) for argument in arguments]]
    return ["python3", text, *[str(argument) for argument in arguments]]


def _export_if_present(name, value):
    """Update an already exported shell variable like a bash reassignment."""
    if name in os.environ:
        os.environ[name] = str(value)


# --------------------------------------------------------------------------
# Projektdatei (set -a / . .vibe/project.env)
# --------------------------------------------------------------------------

_PROJECT_ENV_NOISE = {"PWD", "OLDPWD", "SHLVL", "_", "BASH_EXECUTION_STRING"}


def load_project_env(path):
    """Read ``.vibe/project.env`` with bash ``set -a`` semantics.

    The file is sourced by bash so quoting, comments and expansions behave
    exactly as before; only variables that the file added or changed are
    copied into ``os.environ`` (already exported values stay untouched).
    """
    if not os.path.isfile(path):
        return
    before = dict(os.environ)
    result = subprocess.run(
        ["bash", "-c", 'set -a; . "$1"; env -0', "_", str(path)],
        cwd=P,
        env=before,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        check=False,
    )
    for chunk in result.stdout.split(b"\0"):
        if not chunk:
            continue
        raw_key, separator, raw_value = chunk.partition(b"=")
        if not separator:
            continue
        key = raw_key.decode("utf-8", "surrogateescape")
        if key in _PROJECT_ENV_NOISE or key.startswith("BASH_FUNC_"):
            continue
        value = raw_value.decode("utf-8", "surrogateescape")
        if before.get(key) == value:
            continue
        os.environ[key] = value


# --------------------------------------------------------------------------
# Privater opencode-Server (B13/AP1)
# --------------------------------------------------------------------------


def _curl_ok(argv):
    try:
        return (
            subprocess.run(
                argv,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                check=False,
            ).returncode
            == 0
        )
    except OSError:
        return False


def server_is_up():
    command = [
        "curl",
        "-sf",
        "--max-time",
        "2",
        *CURL_AUTH,
        "http://127.0.0.1:%s/api/info" % OPENCODE_PORT,
    ]
    if _curl_ok(command):
        return True
    if CURL_AUTH:
        return False
    return _curl_ok(
        [
            "curl",
            "-sf",
            "--max-time",
            "2",
            "http://127.0.0.1:%s/global/health" % OPENCODE_PORT,
        ]
    )


def _baseline_identity():
    """Identität der aktuellen Baseline für die Server-Wiederverwendung."""
    if not BASELINE or not os.path.isdir(BASELINE):
        return None
    try:
        info = os.stat(BASELINE)
    except OSError:
        return None
    return {
        "path": os.path.realpath(BASELINE),
        "device": info.st_dev,
        "inode": info.st_ino,
    }


def private_server_url():
    try:
        with open(SERVER_JSON, encoding="utf-8") as handle:
            data = json.load(handle)
    except (OSError, ValueError):
        return ""
    url = data.get("url") if isinstance(data, dict) else None
    if not isinstance(url, str) or not url.startswith("http://127.0.0.1:"):
        return ""
    return url.rstrip("/")


def private_server_healthy(directory):
    if not directory:
        return False
    url = private_server_url()
    if not url:
        return False
    if not _curl_ok(
        [
            "curl",
            "-sf",
            "--max-time",
            "2",
            "-u",
            "opencode:" + OPENCODE_SERVER_PASSWORD,
            url + "/api/info",
        ]
    ):
        return False
    try:
        with open(SERVER_JSON, encoding="utf-8") as handle:
            data = json.load(handle)
    except (OSError, ValueError):
        return False
    if not isinstance(data, dict):
        return False
    recorded = data.get("write_dir")
    if not isinstance(recorded, str) or not recorded:
        return False
    if os.path.realpath(recorded) != os.path.realpath(directory):
        return False
    return data.get("baseline") == _baseline_identity()


def private_free_port():
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
            sock.bind(("127.0.0.1", 0))
            return sock.getsockname()[1]
    except OSError:
        return 0


def private_server_file_write(url, port, directory):
    if not directory:
        return False
    data = {
        "url": url,
        "port": int(port),
        "password_file": PASSWORD_FILE,
        "write_dir": os.path.realpath(directory),
        "baseline": _baseline_identity(),
    }
    try:
        with open(SERVER_JSON, "w", encoding="utf-8") as handle:
            json.dump(data, handle, ensure_ascii=False)
            handle.write("\n")
    except OSError:
        return False
    return True


def _kill_group_or_pid(pid, signum):
    try:
        os.killpg(pid, signum)
        return
    except OSError:
        pass
    try:
        os.kill(pid, signum)
    except OSError:
        pass


def stop_private_server():
    pid = ""
    if SERVER_PID_FILE:
        try:
            pid = Path(SERVER_PID_FILE).read_text(encoding="utf-8", errors="replace").strip()
        except OSError:
            pid = ""
    if pid.isdigit():
        _kill_group_or_pid(int(pid), signal.SIGTERM)
        time.sleep(1)
        try:
            os.killpg(int(pid), signal.SIGKILL)
        except OSError:
            pass
    for path in (SERVER_JSON, SERVER_PID_FILE):
        if path:
            try:
                os.unlink(path)
            except OSError:
                pass


def start_private_server(directory):
    port = private_free_port()
    if not port:
        return False
    url = "http://127.0.0.1:%s" % port
    wrap = []
    if SANDBOX_STATE == "on":
        write_dirs = ["--write-dir", directory]
        if BASELINE and os.path.isdir(BASELINE):
            write_dirs.extend(["--write-dir", BASELINE])
        wrap = _python(
            os.path.join(BIN, "vibe_sandbox.py"),
            P,
            "--runtime",
            RUNTIME,
            "--chdir",
            directory,
            "--project-read-only",
            *write_dirs,
            "--",
        )
    for path in (SERVER_JSON, SERVER_PID_FILE):
        try:
            os.unlink(path)
        except OSError:
            pass
    with open(SERVER_LOG, "wb"):
        pass
    command = [
        "opencode",
        "serve",
        "--hostname",
        "127.0.0.1",
        "--port",
        str(port),
    ]
    environment = _clean_env()
    pid_writer = [
        "bash",
        "-c",
        'echo "$$" > "$1"; shift; exec "$@"',
        "_",
        SERVER_PID_FILE,
    ]
    with open(SERVER_LOG, "ab") as log_handle:
        if shutil.which("setsid"):
            subprocess.run(
                ["setsid", "--fork", *pid_writer, *wrap, *command],
                cwd=directory,
                env=environment,
                stdin=subprocess.DEVNULL,
                stdout=log_handle,
                stderr=subprocess.STDOUT,
                check=False,
            )
        else:
            subprocess.Popen(
                [*pid_writer, *wrap, *command],
                cwd=directory,
                env=environment,
                stdin=subprocess.DEVNULL,
                stdout=log_handle,
                stderr=subprocess.STDOUT,
            )
    deadline = time.monotonic() + 15
    while time.monotonic() < deadline:
        if _curl_ok(
            [
                "curl",
                "-sf",
                "--max-time",
                "2",
                "-u",
                "opencode:" + OPENCODE_SERVER_PASSWORD,
                url + "/api/info",
            ]
        ):
            if private_server_file_write(url, port, directory):
                return True
            tee("ABBRUCH: Serverdatei %s konnte nicht geschrieben werden." % SERVER_JSON)
            stop_private_server()
            return False
        time.sleep(0.2)
    tee(
        "ABBRUCH: Der private opencode-Server wurde unter %s nicht gesund; "
        "ohne erreichbaren Server startet kein Agent." % url
    )
    stop_private_server()
    return False


def ensure_private_server(directory):
    global SERVER_ARGS
    if PRIVATE_SERVER != 1:
        return True
    if private_server_healthy(directory):
        SERVER_ARGS = ["--server", private_server_url()]
        return True
    stop_private_server()
    if not start_private_server(directory):
        _append_text(
            SERVER_FAILED_FILE,
            "Der private opencode-Server konnte nicht gestartet werden.\n",
        )
        return False
    url = private_server_url()
    if not url:
        _append_text(
            SERVER_FAILED_FILE,
            "Der private opencode-Server hat keine gültige Serverdatei " "geschrieben.\n",
        )
        stop_private_server()
        return False
    SERVER_ARGS = ["--server", url]
    return True


# --------------------------------------------------------------------------
# Agentengruppe und Signalende
# --------------------------------------------------------------------------


def _child_pids():
    """Direct child PIDs of this process (``jobs -p`` analogue, Linux)."""
    path = "/proc/self/task/%s/children" % os.getpid()
    try:
        raw = Path(path).read_text(encoding="utf-8")
    except OSError:
        return []
    result = []
    for token in raw.split():
        try:
            result.append(int(token))
        except ValueError:
            continue
    return result


def _terminate_group(pgid):
    if not pgid or pgid == os.getpgrp():
        return
    try:
        os.killpg(pgid, signal.SIGTERM)
    except OSError:
        try:
            os.kill(pgid, signal.SIGTERM)
        except OSError:
            return
    time.sleep(1)
    try:
        os.killpg(pgid, signal.SIGKILL)
    except OSError:
        try:
            os.kill(pgid, signal.SIGKILL)
        except OSError:
            pass


def stop_agent_group():
    """Stop the current agent process group and the private server (B11/B13).

    A signal can fire between starting the agent and assigning ``AGENT_PID``;
    the running Popen and the direct children are used as the fallback, like
    ``jobs -p`` in the shell version.
    """
    global AGENT_PID, _AGENT_PROC
    pgid = AGENT_PID
    if not pgid and _AGENT_PROC is not None:
        try:
            pgid = _AGENT_PROC.pid
        except AttributeError:
            pgid = ""
    if not pgid:
        for pid in _child_pids():
            try:
                candidate = os.getpgid(pid)
            except OSError:
                continue
            _terminate_group(candidate)
        stop_private_server()
        return
    AGENT_PID = ""
    try:
        pgid = int(pgid)
    except (TypeError, ValueError):
        pgid = 0
    _terminate_group(pgid)
    stop_private_server()


def _restore_signal_defaults():
    for signum in (signal.SIGHUP, signal.SIGTERM, signal.SIGINT):
        try:
            signal.signal(signum, signal.SIG_DFL)
        except (OSError, ValueError):
            pass


def external_end(sig, code):
    """Handle HUP/TERM/INT: log, finish only-live, stop the agent, exit."""
    global EXTERN_ENDED
    if EXTERN_ENDED == 1:
        return
    EXTERN_ENDED = 1
    _restore_signal_defaults()
    try:
        tee("ABBRUCH: Lauf extern beendet (Signal %s)." % sig)
        register_finish(code, "ended", "extern beendet (Signal %s)" % sig, only_live=True)
    finally:
        # The agent group must end even if the log/registry write fails or the
        # tmux pty is already gone.
        stop_agent_group()
        try:
            sys.stdout.flush()
            sys.stderr.flush()
        except (OSError, ValueError):
            pass
        os._exit(code)


def _install_signal_handlers():
    signal.signal(signal.SIGHUP, lambda _signum, _frame: external_end("HUP", 129))
    signal.signal(signal.SIGTERM, lambda _signum, _frame: external_end("TERM", 143))
    signal.signal(signal.SIGINT, lambda _signum, _frame: external_end("INT", 130))


# --------------------------------------------------------------------------
# Laufregister
# --------------------------------------------------------------------------


def register_start():
    global RUN_ID
    if not os.path.isfile(RUNS_PY):
        return
    arguments = [
        "start",
        "--runtime",
        RUNTIME,
        "--project",
        P,
        "--name",
        NAME,
        "--key",
        NAME,
        "--agent",
        AGENT,
        "--session",
        RUN_SESSION,
        "--log",
        LOG,
        "--verify-log",
        VLOG,
    ]
    if RUN_ID:
        _run_logged(_python(RUNS_PY, *arguments, "--id", RUN_ID, "--state", "running"))
        return
    _rc, output = _capture_stdout(_python(RUNS_PY, *arguments, "--state", "running"))
    RUN_ID = output


def register_finish(code, state, note="", only_live=False):
    if not os.path.isfile(RUNS_PY) or not RUN_ID:
        return
    arguments = [
        "finish",
        "--runtime",
        RUNTIME,
        "--id",
        RUN_ID,
        "--exit-code",
        str(code),
        "--state",
        state,
    ]
    if note:
        arguments.extend(["--note", note])
    if only_live:
        arguments.append("--only-live")
    _run_logged(_python(RUNS_PY, *arguments))
    _run_logged(
        _python(
            RUNS_PY,
            "sessions-finish",
            "--runtime",
            RUNTIME,
            "--run-id",
            RUN_ID,
            "--state",
            state,
        )
    )


# --------------------------------------------------------------------------
# Prüfungen und Auswahl
# --------------------------------------------------------------------------


def check_hash():
    if os.environ.get("TYPE", "") != "android":
        return
    if os.path.isfile(HASHFILE):
        result = subprocess.run(
            ["sha256sum", "-c", HASHFILE, "--quiet"],
            cwd=V,
            check=False,
        )
        if result.returncode == 0:
            return
    print("ABBRUCH: Abnahme-Dateien fehlen oder wurden verändert.")
    raise SystemExit(3)


def _shell_code(code):
    if code is not None and code < 0:
        return 128 + (-code)
    return code or 0


def verify_run(directory, command, capture=False):
    baseline_write = []
    if BASELINE and os.path.isdir(BASELINE):
        baseline_write = ["--write-dir", BASELINE]
    environment = _clean_env()
    environment["VIBE_VERIFY_RUNTIME"] = RUNTIME
    if SANDBOX_STATE == "on":
        argv = [
            *_python(
                os.path.join(BIN, "vibe_sandbox.py"),
                P,
                "--runtime",
                RUNTIME,
                "--chdir",
                directory,
                "--write-dir",
                directory,
                "--project-read-only",
            ),
            *baseline_write,
            "--",
            "bash",
            "-lc",
            command,
        ]
        run_options = {"env": environment, "check": False}
    else:
        argv = ["bash", "-lc", command]
        run_options = {"cwd": directory, "env": environment, "check": False}
    if capture:
        result = subprocess.run(
            argv,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            errors="replace",
            **run_options,
        )
        return _shell_code(result.returncode), ((result.stdout or "").rstrip("\n"))
    result = subprocess.run(argv, **run_options)
    return _shell_code(result.returncode), ""


def final_verify(capture=True):
    command = os.environ.get("VERIFY_FULL", "")
    if command and "TODO" in command:
        message = (
            "ABBRUCH: VERIFY_FULL ist nur ein Platzhalter (TODO); es wird "
            "keine Prüfung ausgeführt."
        )
        if capture:
            return 3, message
        print(message)
        return 3, message
    if command:
        return verify_run(P, command, capture=capture)
    if os.environ.get("TYPE", "") == "android" and os.path.isfile(os.path.join(V, "verify.sh")):
        android = 'bash "%s/verify.sh" "%s" full' % (V, P)
        return verify_run(P, android, capture=capture)
    message = (
        "FEHLT: keine VERIFY_FULL-Prüfung in .vibe/project.env definiert "
        "(und keine Android-Abnahme für TYPE=%s)." % (os.environ.get("TYPE", "") or "generic")
    )
    if capture:
        return 3, message
    print(message)
    return 3, message


def select_item():
    global ID, TICKET_TYPE, TITLE, DESCRIPTION, PRIORITY, ORDERED
    state = os.path.join(P, ".vibe", "tmp", "next-package.json")
    prefer = ["--prefer", RESUME_PACKAGE] if RESUME_PACKAGE else []
    if (
        _run_logged(
            _python(
                PACKAGES_PY,
                "select",
                "--project",
                P,
                "--state",
                state,
                "--skip",
                SKIP,
                *prefer,
            )
        )
        != 0
    ):
        return False
    try:
        with open(state, encoding="utf-8") as handle:
            data = json.load(handle)
    except (OSError, ValueError):
        return False
    ID = str(data.get("id", ""))
    TICKET_TYPE = str(data.get("type") or "")
    TITLE = str(data.get("title") or "")
    DESCRIPTION = str(data.get("description") or "")
    PRIORITY = str(data.get("priority") or "")
    ORDERED = 1 if data.get("ordered") else 0
    return True


def ensure_baseline():
    if not BASELINE:
        return False
    if os.path.islink(BASELINE):
        try:
            os.unlink(BASELINE)
        except OSError:
            return False
    elif os.path.exists(BASELINE):
        try:
            if os.path.isdir(BASELINE):
                shutil.rmtree(BASELINE)
            else:
                os.unlink(BASELINE)
        except OSError:
            return False
    ok = (
        _run_logged(
            _python(
                PACKAGES_PY,
                "baseline",
                "--project",
                P,
                "--base",
                PACKAGE_BASE,
                "--target",
                BASELINE,
            )
        )
        == 0
    )
    if ok and SERVER_JSON:
        stop_private_server()
    return ok


def _safe_component(value):
    return re.sub(r"[^A-Za-z0-9_.-]", "-", value)


def git_config_digest():
    """SHA-256 of the project's shared git config, or ``""`` if unavailable.

    The runner snapshots this value when the package worktree is created and
    re-checks it before the merge. A changed ``P/.git/config`` (for example a
    hook path) means the package altered the integration checkout's Git
    configuration, so the merge is refused (AP9-T2).
    """
    common = git.rev_parse(P, "--path-format=absolute", "--git-common-dir")
    if common.returncode != 0:
        return ""
    path = (common.stdout or "").strip()
    if not path:
        return ""
    return package_file_hash(os.path.join(path, "config"))


def create_worktree():
    global WT, BRANCH, PACKAGE_BASE, BASELINE, RECONNECT, GIT_CONFIG_DIGEST
    safe_name = _safe_component(NAME)
    safe_id = _safe_component(ID)
    wt_root = os.path.join(RUNTIME, "worktrees")
    os.makedirs(wt_root, exist_ok=True)
    RECONNECT = 0
    rc, branch = _capture_stdout(_python(PACKAGES_PY, "branch-name", "--project", P, "--id", ID))
    if rc != 0:
        log_only(branch)
        return False
    BRANCH = branch
    if not BRANCH:
        log_only("FEHLT: branch-name lieferte keinen Branch-Namen für %s." % ID)
        return False
    if os.path.isfile(RUNS_PY):
        _rc, existing = _capture_stdout(
            _python(
                RUNS_PY,
                "worktree-get",
                "--runtime",
                RUNTIME,
                "--project",
                P,
                "--id",
                ID,
            )
        )
        if existing and existing != "none":
            try:
                data = json.loads(existing)
            except ValueError:
                data = {}
            if not isinstance(data, dict):
                data = {}
            wt_candidate = str(data.get("path") or "")
            branch_candidate = str(data.get("branch") or "")
            base_candidate = str(data.get("base_commit") or "")
            listed = git.worktree_list_porcelain(P, LOG)
            if (
                wt_candidate
                and branch_candidate
                and os.path.isdir(wt_candidate)
                and ("worktree " + wt_candidate) in listed.splitlines()
                and git.branch_exists(P, branch_candidate)
            ):
                WT = wt_candidate
                BRANCH = branch_candidate
                if base_candidate:
                    PACKAGE_BASE = base_candidate
                BASELINE = WT + "-baseline"
                if not ensure_baseline():
                    log_only(
                        "FEHLT: Baseline für %s konnte nicht erzeugt werden; "
                        "nächster Lauf versucht es erneut." % ID
                    )
                    return False
                RECONNECT = 1
                tee(
                    "RECONNECT: Arbeitskopie %s (Branch %s) wird " "wiederverwendet." % (WT, BRANCH)
                )
                GIT_CONFIG_DIGEST = git_config_digest()
                return True
            _run_logged(
                _python(
                    RUNS_PY,
                    "worktree-unregister",
                    "--runtime",
                    RUNTIME,
                    "--project",
                    P,
                    "--id",
                    ID,
                )
            )
    WT = tempfile.mkdtemp(prefix="%s-%s-" % (safe_name, safe_id), dir=wt_root)
    if not git.worktree_add(P, BRANCH, WT, PACKAGE_BASE, LOG):
        shutil.rmtree(WT, ignore_errors=True)
        git.worktree_prune(P, LOG)
        return False
    BASELINE = WT + "-baseline"
    if not ensure_baseline():
        shutil.rmtree(WT, ignore_errors=True)
        git.worktree_prune(P, LOG)
        shutil.rmtree(BASELINE, ignore_errors=True)
        return False
    GIT_CONFIG_DIGEST = git_config_digest()
    return True


# --------------------------------------------------------------------------
# Agentenlauf
# --------------------------------------------------------------------------


def _stream_agent_output(agent, directory):
    """Run the capture filter pipeline and return the agent exit code."""
    log_handle = open(LOG, "ab")
    filter_process = None
    try:
        if STREAM_FILTER and STREAM_FILTER != ["cat"]:
            filter_process = subprocess.Popen(
                STREAM_FILTER,
                cwd=directory,
                stdin=agent.stdout,
                stdout=subprocess.PIPE,
                stderr=None,
            )
            agent.stdout.close()
            source = filter_process.stdout
        else:
            source = agent.stdout
        # ``read(n)`` on a pipe blocks until n bytes or EOF; the dashboard's
        # live view would stay empty while the agent runs. ``read1`` returns
        # as soon as any data is available, so each chunk reaches stdout and
        # the log immediately. Fall back to ``read`` for sources without it.
        read = getattr(source, "read1", None) or source.read
        try:
            while True:
                chunk = read(65536)
                if not chunk:
                    break
                _write_stdout_bytes(chunk)
                log_handle.write(chunk)
                log_handle.flush()
        finally:
            if filter_process is not None:
                filter_process.wait()
            if source is not None:
                source.close()
    finally:
        log_handle.close()
        agent.wait()
    code = agent.returncode
    if code is not None and code < 0:
        code = 128 + (-code)
    return code or 0


def run_agent_in(directory, prompt, title=None):
    global AGENT_PID, _AGENT_PROC, SERVER_ARGS
    if title is None:
        title = "%s %s" % (NAME, ID)
    wrap = []
    baseline_write = []
    if BASELINE and os.path.isdir(BASELINE):
        baseline_write = ["--write-dir", BASELINE]
    if SANDBOX_STATE == "on":
        wrap = _python(
            os.path.join(BIN, "vibe_sandbox.py"),
            P,
            "--runtime",
            RUNTIME,
            "--chdir",
            directory,
            "--write-dir",
            directory,
            "--project-read-only",
            *baseline_write,
            "--",
        )
    if PRIVATE_SERVER == 1:
        if not ensure_private_server(directory):
            return 2
    if os.path.isfile(os.path.join(BIN, "vibe_keys.py")):
        if (
            _run_logged(
                _python(
                    os.path.join(BIN, "vibe_keys.py"),
                    "sync",
                    "--state",
                    STATE,
                    "--harness",
                    HARNESS,
                )
            )
            != 0
        ):
            log_only("AP23: Key-Sync fehlgeschlagen; Agent nicht gestartet")
            return 2
    if HARNESS == "pi":
        arguments = _python(
            HARNESS_CLI,
            "run",
            "--harness",
            "pi",
            "--json",
            "--project",
            directory,
            "--agent",
            AGENT,
            "--title",
            title,
            "--prompt",
            prompt,
        )
        if MODEL:
            arguments.extend(["--model", MODEL])
        if os.environ.get("VIBE_AGENTS_DIR"):
            arguments.extend(["--agents-dir", os.environ["VIBE_AGENTS_DIR"]])
        argv = [*wrap, *arguments]
    else:
        arguments = ["opencode", "run", *SERVER_ARGS, "--format", "json", "--auto", "--thinking"]
        if RESUME_SESSION:
            arguments.extend(["--session", RESUME_SESSION])
        arguments.extend(["--agent", AGENT, *MODEL_ARGS, "--title", title, prompt])
        argv = [*wrap, *arguments]
    environment = _clean_env()
    try:
        agent = subprocess.Popen(
            argv,
            cwd=directory,
            env=environment,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            start_new_session=True,
        )
    except OSError as error:
        message = ("%s: %s\n" % (argv[0], error)).encode("utf-8", "replace")
        _write_stdout_bytes(message)
        _append_bytes(LOG, message)
        return 127
    AGENT_PID = agent.pid
    _AGENT_PROC = agent
    try:
        code = _stream_agent_output(agent, directory)
    except (KeyboardInterrupt, SystemExit):
        # Abort signals must not be treated like a normal stream failure, but
        # an interrupted stream (for example a broken pty while the runner is
        # being stopped) must not leave the agent group behind either.
        stop_agent_group()
        raise
    except (OSError, ValueError):
        # Expected stream failures (closed pty/pipe, broken log handle) clean
        # up the group and still propagate.
        stop_agent_group()
        raise
    except Exception:  # noqa: BLE001 - never orphan the agent group
        # Safety net for unexpected normal errors. Abort signals are no
        # ``Exception`` subclasses and are handled explicitly above, so they
        # never reach this branch.
        stop_agent_group()
        raise
    finally:
        AGENT_PID = ""
        _AGENT_PROC = None
    if os.path.isfile(os.path.join(BIN, "vibe_keys.py")):
        _run_logged(
            _python(
                os.path.join(BIN, "vibe_keys.py"),
                "sync",
                "--reset",
                "--state",
                STATE,
                "--harness",
                HARNESS,
            )
        )
    return code


def _package_ticket_team(project, tid):
    """Team des aktuellen Pakettickets oder ``""`` (nur lokal gespeichert)."""
    if vibe_tickets is None:
        return ""
    try:
        tickets = vibe_tickets.load(project)
    except (OSError, ValueError):
        return ""
    record = vibe_tickets.find(tickets, tid)
    if not record:
        return ""
    team = record.get("team")
    return team if isinstance(team, str) else ""


def _apply_package_team():
    """Wendet die Teamauswahl des aktuellen Pakets erneut an (fail closed).

    Liefert 0, wenn nichts zu tun ist oder die Konfiguration angewendet wurde,
    sonst 2. In diesem Fall darf das Paket nicht mit einem falschen Modell
    starten.
    """
    global MODEL_ARGS, MODEL
    # Jeder Aufruf startet wieder vom Lauf-Baseline (Projekt bzw. Standard).
    # Sonst bliebe das Ticket-Team des vorigen Pakets in MODEL, MODEL_ARGS und
    # OPENCODE_CONFIG_CONTENT hängen, wenn das nächste Paket kein Team hat.
    MODEL = BASE_MODEL
    MODEL_ARGS = list(BASE_MODEL_ARGS)
    os.environ["OPENCODE_CONFIG_CONTENT"] = BASE_OPENCODE_CONFIG_CONTENT
    if (
        HARNESS != "opencode"
        or not STATE
        or vibe_teams is None
        or not vibe_teams.configured(STATE)
    ):
        return 0
    config_path = os.path.join(P, ".vibe", "agents.json")
    try:
        project = _read_project_agents_config(config_path)
    except ValueError as error:
        log_only("Teamauswahl nicht lesbar: %s" % error)
        return 2
    if project.get("team_per_workpackage") is not True:
        return 0
    ticket_team = _package_ticket_team(P, ID)
    if not ticket_team:
        return 0
    try:
        team_name, team, resolved = _resolve_team_for_project(
            STATE, project, ticket_team, HARNESS
        )
    except ValueError as error:
        message = "Teamauswahl für %s ungültig: %s" % (ID, error)
        log_only(message)
        tee("ABBRUCH: " + message)
        return 2
    if AGENT not in {entry["name"] for entry in team["agents"]}:
        message = (
            "Agent '%s' ist nicht Mitglied des Teams '%s'; das Paket wird "
            "nicht gestartet." % (AGENT, team_name)
        )
        log_only(message)
        tee("ABBRUCH: " + message)
        return 2
    # Das Ticket-Team wird vom Host-Baseline neu zusammengeführt, nicht von der
    # Projektkonfiguration. Sonst bliebe das Projekt-Team-Modell für Mitglieder
    # ohne Ticket-Override in der Inline-Konfiguration stehen, obwohl das
    # Ticket-Team für sie kein Modell auflöst. merge_project_config ergänzt
    # Plattform-Anweisungen und MCP-Stubs erneut.
    os.environ["OPENCODE_CONFIG_CONTENT"] = HOST_OPENCODE_CONFIG_CONTENT
    merged, error = merge_project_config(
        config_path,
        PLATFORM_INSTRUCTIONS_PATH,
        PROJECT_MODELS_FLAG,
        teams_dir=STATE,
        ticket_team=ticket_team,
    )
    try:
        os.unlink(PROJECT_MODELS_FLAG)
    except OSError:
        pass
    if error:
        _append_text(LOG, error + "\n")
    if not merged:
        message = (
            "Teamkonfiguration für %s konnte nicht angewendet werden; Details "
            "im Protokoll %s." % (ID, LOG)
        )
        log_only(message)
        tee("ABBRUCH: " + message)
        return 2
    os.environ["OPENCODE_CONFIG_CONTENT"] = merged
    model = resolved["agents"].get(AGENT, "")
    MODEL = model
    MODEL_ARGS = ["--model", model] if model else []
    return 0


def run_agent():
    if _apply_package_team() != 0:
        return 2
    return run_agent_in(WT, PROMPT, "%s %s" % (NAME, ID))


# --------------------------------------------------------------------------
# Paketwächter, Prüfung, Reparatur
# --------------------------------------------------------------------------


def package_file_hash(path):
    try:
        with open(path, "rb") as handle:
            return hashlib.sha256(handle.read()).hexdigest()
    except OSError:
        return ""


def guard_transported_files():
    global TAMPERED_FILE
    TAMPERED_FILE = ""
    if PKG_HASH_PROJECT_ENV:
        target = os.path.join(WT, ".vibe", "project.env")
        if not os.path.isfile(target):
            TAMPERED_FILE = ".vibe/project.env"
        elif PKG_HASH_PROJECT_ENV != package_file_hash(target):
            TAMPERED_FILE = ".vibe/project.env"
    return not TAMPERED_FILE


def run_package_tests():
    global PACKAGE_TEST_OUT
    command = os.environ.get("VERIFY_PACKAGE") or os.environ.get("VERIFY_FULL", "")
    tee("=== Paketprüfung für %s ===" % ID)
    rc, output = verify_run(WT, command, capture=True)
    _append_text(LOG, output + "\n")
    PACKAGE_TEST_OUT = output
    return rc


def gate_ok():
    global GATE_OUT
    rc, output = _capture_both(
        _python(
            PACKAGES_PY,
            "gate",
            "--project",
            WT,
            "--id",
            ID,
            "--base",
            PACKAGE_BASE,
        )
    )
    tee(output)
    GATE_OUT = output
    return rc


def repair_round(finding, details, round_number, instruction=""):
    global REPAIR_LOG_START, REPAIR_ERROR
    tee(
        "REPARATUR: %s (Runde %s/%s) im Arbeitsbaum %s."
        % (finding, round_number, REPAIR_MAX_ROUNDS, WT)
    )
    try:
        REPAIR_LOG_START = Path(LOG).read_bytes().count(b"\n")
    except OSError:
        REPAIR_LOG_START = 0
    prompt = (
        "Die Abschlussprüfung für Arbeitspaket %s ist nicht bestanden.\n"
        "Befund: %s\n"
        "Details:\n"
        "%s\n" % (ID, finding, details)
    )
    if instruction:
        prompt += "Anweisung:\n%s\n" % instruction
    prompt += (
        "\nBehebe ausschließlich diesen Befund in der Arbeitskopie %s. "
        "Verwirf keine fremden Änderungen. Bearbeite keine anderen "
        "Arbeitspakete, starte keinen neuen Lauf, merge oder pushe nicht und "
        "schwäche die Abnahme nicht ab. Committe mit dem Präfix '%s:'. Beende "
        "danach deine Arbeit; Paketprüfung und Abschlussschranke werden "
        "erneut ausgeführt." % (WT, ID)
    )
    rc = run_agent_in(WT, prompt, "%s %s Reparatur" % (NAME, ID))
    if rc != 0:
        _rc, repair_class = _capture_stdout(
            _python(
                PACKAGES_PY,
                "classify",
                "--exit-code",
                str(rc),
                "--log",
                LOG,
                "--since",
                str(REPAIR_LOG_START),
            )
        )
        if repair_class == "quota":
            REPAIR_ERROR = (
                "Quota/Kontingent beim Reparaturauftrag für %s; der Lauf " "hält sofort an." % ID
            )
        elif repair_class == "auth":
            REPAIR_ERROR = (
                "Anmeldung/Autorisierung beim Reparaturauftrag für %s "
                "fehlgeschlagen; der Lauf hält sofort an." % ID
            )
        else:
            REPAIR_ERROR = "Reparatur für %s fehlgeschlagen (Exit-Code %s)." % (
                ID,
                rc,
            )
        return False
    return True


def barrier_repair_round(finding, details):
    global REPAIR_ERROR, REPAIR_ROUNDS, BARRIER_ACTION
    global BARRIER_INSTRUCTION, BARRIER_NOTE
    if GATE_OVERRIDE_EFF != "ask":
        REPAIR_ERROR = "Reparaturlimit für %s nach %s Runden erreicht." % (ID, REPAIR_MAX_ROUNDS)
        return 1
    timeout = (
        os.environ.get("VIBE_BARRIER_QUESTION_TIMEOUT")
        or os.environ.get("VIBE_PREFLIGHT_QUESTION_TIMEOUT")
        or "60"
    )
    rc, output = _capture_stdout(
        _python(
            PACKAGES_PY,
            "barrier",
            "--project",
            P,
            "--id",
            ID,
            "--reason",
            "Reparaturlimit für %s nach %s Runden erreicht. %s" % (ID, REPAIR_MAX_ROUNDS, finding),
            "--runtime",
            RUNTIME,
            "--project-name",
            NAME,
            "--timeout",
            timeout,
        )
    )
    if rc != 0 or not output:
        REPAIR_ERROR = (
            "Reparaturlimit für %s nach %s Runden erreicht. "
            "(Rückfrage nicht möglich.)" % (ID, REPAIR_MAX_ROUNDS)
        )
        return 1
    try:
        data = json.loads(output)
    except ValueError:
        data = {}
    if not isinstance(data, dict):
        data = {}
    BARRIER_ACTION = data.get("action") if isinstance(data.get("action"), str) else ""
    BARRIER_INSTRUCTION = (
        data.get("instruction") if isinstance(data.get("instruction"), str) else ""
    )
    if BARRIER_ACTION == "skip":
        BARRIER_NOTE = (
            "auf Nutzerentscheidung übersprungen (Reparaturlimit für %s "
            "nach %s Runden erreicht)" % (ID, REPAIR_MAX_ROUNDS)
        )
        return 2
    if BARRIER_ACTION == "autonomous":
        BARRIER_NOTE = (
            "autonome Entscheidung: übersprungen (Reparaturlimit für %s "
            "nach %s Runden erreicht)" % (ID, REPAIR_MAX_ROUNDS)
        )
        return 2
    if BARRIER_ACTION == "agent":
        tee("SCHRANKE: Nutzerentscheidung — zusätzliche Reparaturrunde läuft.")
        REPAIR_ROUNDS += 1
        return 0 if repair_round(finding, details, REPAIR_ROUNDS, BARRIER_INSTRUCTION) else 1
    REPAIR_ERROR = "Reparaturlimit für %s nach %s Runden erreicht." % (ID, REPAIR_MAX_ROUNDS)
    return 1


def repair_package_finding(finding, details):
    global REPAIR_ROUNDS
    if REPAIR_ROUNDS >= int(REPAIR_MAX_ROUNDS):
        return barrier_repair_round(finding, details)
    REPAIR_ROUNDS += 1
    return 0 if repair_round(finding, details, REPAIR_ROUNDS) else 1


# --------------------------------------------------------------------------
# Merge, Abschluss und Aufräumen
# --------------------------------------------------------------------------


def ensure_mergeable_package():
    global REPAIR_ERROR, REPAIR_ROUNDS
    rc = _run_logged(_python(PACKAGES_PY, "ensure-mergeable", "--project", P, "--worktree", WT))
    if rc == 0:
        return True
    if rc == 2:
        instruction = (
            "Der Läufer hat 'git merge origin/<base>' in die Arbeitskopie "
            "gestartet und es gibt Merge-Konflikte. Starte KEINEN neuen Merge "
            "und brich den Merge des Läufers NICHT ab. Löse die Konflikte in "
            "der Arbeitskopie %s, 'git add' die gelösten Dateien und schließe "
            "mit 'git merge --continue' (oder 'git commit') ab. Nutze niemals "
            "global --ours/--theirs, niemals rebase, force-push oder push. "
            "Committe mit dem Präfix '%s:' falls eigene Commits nötig." % (WT, ID)
        )
        REPAIR_ROUNDS += 1
        if repair_round(
            "Merge-Konflikt mit der Basis in %s" % WT,
            instruction,
            REPAIR_ROUNDS,
            instruction,
        ):
            rc = _run_logged(
                _python(
                    PACKAGES_PY,
                    "ensure-mergeable",
                    "--project",
                    P,
                    "--worktree",
                    WT,
                )
            )
            if rc == 0:
                return True
        _run_logged(
            _python(
                PACKAGES_PY,
                "ensure-mergeable",
                "--project",
                P,
                "--worktree",
                WT,
                "--abort",
            )
        )
        REPAIR_ERROR = "Merge-Konflikt mit der Basis für %s nicht behoben." % ID
        return False
    return True


def merge_package():
    # Checked before any checkout or diff: a tampered ``P/.git/config`` must
    # block the merge before the runner touches files. The reconnect path
    # re-snapshots the digest after the sandbox kept ``config`` read-only, so a
    # continued package is covered as well.
    if GIT_CONFIG_DIGEST and git_config_digest() != GIT_CONFIG_DIGEST:
        tee(
            "ABBRUCH: Die Git-Konfiguration von %s wurde während des Pakets "
            "verändert; der Merge wird verweigert." % P
        )
        return False
    if not GIT_CONFIG_DIGEST:
        log_only(
            "HINWEIS: Kein Git-Konfigurations-Digest für %s; die Prüfung vor "
            "dem Merge entfällt." % P
        )
    merge_files = git.diff_name_only(P, "HEAD", BRANCH, log=LOG)
    dirty_first = git.diff_name_only(P, log=LOG)
    dirty_second = git.diff_name_only(P, "--cached", log=LOG)
    dirty_files = "\n".join(part for part in (dirty_first, dirty_second) if part)
    dirty_set = set(dirty_files.splitlines())
    discarded = ""
    all_notes = 1
    for filename in merge_files.splitlines():
        if not filename:
            continue
        if filename not in dirty_set:
            continue
        discarded += " " + filename
        if filename != "AGENTS.md":
            all_notes = 0
        git.checkout_head_file(P, filename, LOG)
    if discarded:
        if all_notes == 1:
            tee(
                "WARNUNG: Uncommittete Änderungen an Arbeitsnotizen werden "
                "für den Merge verworfen:%s" % discarded
            )
        else:
            tee(
                "WARNUNG: Uncommittete Änderungen an Dateien werden für den "
                "Merge verworfen:%s" % discarded
            )
    if not git.merge_ff_only(P, BRANCH, LOG):
        tee("FEHLT: Merge von %s nach %s fehlgeschlagen." % (BRANCH, BASE_BRANCH))
        return False
    return True


def sync_work_notes():
    return _run_logged(
        _python(
            PACKAGES_PY,
            "sync-ticket",
            "--project",
            P,
            "--worktree",
            WT,
            "--id",
            ID,
        )
    )


def cleanup_worktree():
    extra = []
    if VERIFIED_SQUASH == 1:
        extra.append("--verified-squash")
    if BASELINE:
        extra.extend(["--baseline", BASELINE])
    # AP6: Eine fortgesetzte Modell-Sitzung braucht den Sandbox-Zustand des
    # Integrationsprojekts weiter; der normale Abschluss entfernt ihn.
    if CONTINUE_SESSION:
        extra.append("--keep-sandbox-state")
    _rc, warnings = _capture_stdout(
        _python(
            PACKAGES_PY,
            "remote-cleanup",
            "--project",
            P,
            "--worktree",
            WT,
            "--branch",
            BRANCH,
            *extra,
        )
    )
    if warnings:
        tee(warnings)
    return True


# --------------------------------------------------------------------------
# Inline-Projektmodelle und Plattform-Anweisungen
# --------------------------------------------------------------------------


def _strip_comments(text):
    """Remove // and /* */ comments outside string literals."""
    result = []
    index = 0
    length = len(text)
    in_string = False
    while index < length:
        character = text[index]
        if in_string:
            result.append(character)
            if character == "\\" and index + 1 < length:
                result.append(text[index + 1])
                index += 1
            elif character == '"':
                in_string = False
            index += 1
            continue
        if character == '"':
            in_string = True
            result.append(character)
            index += 1
            continue
        if character == "/" and index + 1 < length and text[index + 1] == "/":
            index += 2
            while index < length and text[index] not in "\r\n":
                index += 1
            continue
        if character == "/" and index + 1 < length and text[index + 1] == "*":
            index += 2
            while index + 1 < length and not (text[index] == "*" and text[index + 1] == "/"):
                index += 1
            if index + 1 >= length:
                raise ValueError(
                    "Nicht abgeschlossener Blockkommentar in der " "Inline-Konfiguration."
                )
            index += 2
            result.append(" ")
            continue
        result.append(character)
        index += 1
    return "".join(result)


def _strip_trailing_commas(text):
    """Remove commas immediately before } or ] outside string literals."""
    result = []
    index = 0
    length = len(text)
    in_string = False
    while index < length:
        character = text[index]
        if in_string:
            result.append(character)
            if character == "\\" and index + 1 < length:
                result.append(text[index + 1])
                index += 1
            elif character == '"':
                in_string = False
            index += 1
            continue
        if character == '"':
            in_string = True
            result.append(character)
            index += 1
            continue
        if character == ",":
            look = index + 1
            while look < length and text[look] in " \t\r\n":
                look += 1
            if look < length and text[look] in "}]":
                index += 1
                continue
        result.append(character)
        index += 1
    return "".join(result)


def jsonc_to_json(text):
    return _strip_trailing_commas(_strip_comments(text))


_MODEL_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:/@+-]*$")


def _mcp_disabled_stubs():
    """Geheimnisfreie Stubs für in vibe deaktivierte MCP-Server.

    Gelesen werden die globale opencode-Konfiguration, die Projektkonfiguration
    und eine bereits gesetzte ``OPENCODE_CONFIG_CONTENT``. Die Auswertung ist
    best effort: Fehler dürfen den Agentenlauf nicht verhindern.
    """
    try:
        inline = os.environ.get("OPENCODE_CONFIG_CONTENT", "")
        bases = [os.path.expanduser("~/.config/opencode")]
        if P:
            bases.append(P)
        return vibe_opencode.mcp_disabled_stubs(bases, inline)
    except Exception as error:  # pylint: disable=broad-exception-caught
        log_only("MCP-Stubs nicht ermittelbar: %s: %s" % (type(error).__name__, error))
        return {}


def _disabled_mcp_requires_private_server():
    """Testnaht: True, wenn ein deaktivierter Server einen eigenen Server verlangt.

    Die Laufzeitentscheidung nutzt ``HAS_MCP_OVERRIDES`` aus
    ``merge_project_config``; diese Funktion beantwortet dieselbe Frage direkt
    aus der Konfiguration und dient den Tests als Naht.
    """
    return bool(_mcp_disabled_stubs())


def _read_project_agents_config(config_path):
    """Liest die Projekt-Agentenauswahl als JSON-Objekt (Fehler als ValueError)."""
    try:
        with open(config_path, encoding="utf-8") as handle:
            raw = handle.read()
    except FileNotFoundError:
        raw = "{}"
    except OSError as error:
        raise ValueError(
            "Die Agentenauswahl " + config_path + " ist nicht lesbar."
        ) from error
    try:
        project = json.loads(raw)
    except ValueError as error:
        raise ValueError(
            "Die Agentenauswahl in " + config_path + " ist kein gültiges JSON."
        ) from error
    if not isinstance(project, dict):
        raise ValueError("Die Agentenauswahl muss ein JSON-Objekt sein.")
    return project


def _resolve_team_for_project(teams_dir, project, ticket_team, harness):
    """Wirksames Team und Modelle für ein Projekt (``ValueError`` bei Defekten)."""
    agents = vibe_agents._global_agent_map()
    project_team = project.get("team")
    if not isinstance(project_team, str):
        project_team = ""
    per_workpackage = project.get("team_per_workpackage") is True
    team_name = vibe_teams.resolve_team_name(
        teams_dir,
        project_team,
        ticket_team if isinstance(ticket_team, str) else "",
        per_workpackage,
    )
    teams = vibe_teams.list_teams(
        teams_dir, list(agents), vibe_agents.vibe_agent_name()
    )
    team = next((entry for entry in teams if entry["name"] == team_name), None)
    if team is None:
        raise ValueError("Team '" + team_name + "' ist nicht definiert.")
    defaults = {name: (info.get("model") or "") for name, info in agents.items()}
    resolved = vibe_teams.resolve_models(
        team, defaults, vibe_agents.vibe_agent_status().get("model", ""), harness
    )
    return team_name, team, resolved


def merge_project_config(
    config_path, platform_path, flag_path, teams_dir=None, ticket_team=""
):
    """Lift the embedded merge script from vibe-run.sh into this module.

    Returns ``(merged_text, error_message)``. On success the effective flag
    file is written when project configuration exists.
    """
    global HAS_MCP_OVERRIDES

    def fail(message):
        return None, message

    try:
        project = _read_project_agents_config(config_path)
    except ValueError as error:
        return fail(str(error))
    team_mode = bool(teams_dir) and vibe_teams is not None and vibe_teams.configured(teams_dir)
    team_disabled = []
    if team_mode:
        try:
            _team_name, _team, resolved = _resolve_team_for_project(
                teams_dir, project, ticket_team, "opencode"
            )
        except ValueError as error:
            return fail(str(error))
        clean = {
            name: model for name, model in resolved["agents"].items() if model
        }
        opencode_models = {}
        opencode_disabled = []
        for name, entry in resolved["opencode"].items():
            if entry["enabled"]:
                if entry["model"]:
                    opencode_models[name] = entry["model"]
            else:
                opencode_disabled.append(name)
        # GH-226: Ein Team ist die vollständige Agentenmenge. Globale Agenten,
        # die nicht Mitglied sind, dürfen nicht mit ihrem eigenen Modell laufen
        # und werden deshalb deaktiviert. general/explore steuert die Team-
        # konfiguration separat und bleibt hier unberührt.
        members = {entry["name"] for entry in _team["agents"]}
        team_disabled = sorted(
            set(vibe_agents._global_agent_map())
            - members
            - set(vibe_teams.OPENCODE_AGENTS)
        )
    else:
        models = project.get("modelle", {})
        if not isinstance(models, dict):
            return fail(
                "'modelle' in der Agentenauswahl muss ein Objekt mit Agentenname " "und Modell sein."
            )
        clean = {}
        for agent, model in models.items():
            if not isinstance(agent, str) or not agent:
                return fail("Ungültiger Agentenname in 'modelle' der Agentenauswahl.")
            if not isinstance(model, str):
                return fail("Das Modell in der Agentenauswahl muss eine Zeichenkette sein.")
            value = model.strip()
            if not value:
                continue
            if not _MODEL_RE.match(value):
                return fail("Das Modell in der Agentenauswahl darf keine Leerzeichen " "enthalten.")
            clean[agent] = value
        opencode = project.get("opencode", {})
        if opencode is None:
            opencode = {}
        if not isinstance(opencode, dict):
            return fail("'opencode' in der Agentenauswahl muss ein Objekt mit " "general/explore sein.")
        opencode_models = {}
        opencode_disabled = []
        for name in ("general", "explore"):
            entry = opencode.get(name)
            if entry is None:
                continue
            if not isinstance(entry, dict):
                return fail(
                    "Der opencode-Eintrag '" + name + "' in der Agentenauswahl " "muss ein Objekt sein."
                )
            aktiv = entry.get("aktiv", True)
            if not isinstance(aktiv, bool):
                return fail("'aktiv' des opencode-Agenten '" + name + "' muss ein " "JSON-Bool sein.")
            modell = entry.get("modell", "")
            if modell is None:
                modell = ""
            if not isinstance(modell, str):
                return fail(
                    "Das Modell des opencode-Agenten '" + name + "' muss eine " "Zeichenkette sein."
                )
            modell = modell.strip()
            if modell and not _MODEL_RE.match(modell):
                return fail(
                    "Das Modell des opencode-Agenten '" + name + "' in der "
                    "Agentenauswahl darf keine Leerzeichen enthalten."
                )
            if aktiv:
                if modell:
                    opencode_models[name] = modell
            else:
                opencode_disabled.append(name)
    if clean or opencode_models or opencode_disabled:
        try:
            with open(flag_path, "w", encoding="utf-8") as handle:
                handle.write("1\n")
        except OSError:
            return fail("Die wirksame Projektkonfiguration konnte nicht vermerkt " "werden.")
    merged = {}
    existing = os.environ.get("OPENCODE_CONFIG_CONTENT", "")
    if existing.strip():
        try:
            merged = json.loads(jsonc_to_json(existing))
        except ValueError:
            return fail("OPENCODE_CONFIG_CONTENT ist keine mergefähige " "Inline-Konfiguration.")
        if not isinstance(merged, dict):
            return fail("OPENCODE_CONFIG_CONTENT muss ein JSON-Objekt sein.")

    def ensure_map(config, key):
        entry = config.get(key)
        if entry is None:
            entry = {}
            config[key] = entry
        elif not isinstance(entry, dict):
            raise ValueError("OPENCODE_CONFIG_CONTENT: '" + key + "' muss ein Objekt sein.")
        return entry

    def set_entry(mapping, name, key, value):
        entry = mapping.get(name)
        if entry is None:
            entry = {}
            mapping[name] = entry
        elif not isinstance(entry, dict):
            raise ValueError(
                "OPENCODE_CONFIG_CONTENT: Eintrag für '" + name + "' muss " "ein Objekt sein."
            )
        entry[key] = value

    try:
        if "agent" in merged or "agents" in merged:
            agent_map = ensure_map(merged, "agent") if "agent" in merged else None
            agents_map = ensure_map(merged, "agents") if "agents" in merged else None
        else:
            agent_map = ensure_map(merged, "agent") if clean else None
            agents_map = None
        for agent, model in clean.items():
            for mapping in (agent_map, agents_map):
                if mapping is None:
                    continue
                set_entry(mapping, agent, "model", model)
        for name, model in opencode_models.items():
            set_entry(ensure_map(merged, "agent"), name, "model", model)
            set_entry(ensure_map(merged, "agents"), name, "model", model)
        for name in opencode_disabled:
            set_entry(ensure_map(merged, "agents"), name, "disabled", True)
        if team_disabled:
            agents_map = ensure_map(merged, "agents")
            for name in team_disabled:
                set_entry(agents_map, name, "disabled", True)
        instructions = merged.get("instructions")
        if instructions is None:
            merged["instructions"] = [platform_path]
        elif isinstance(instructions, list):
            if platform_path not in instructions:
                merged["instructions"] = instructions + [platform_path]
        else:
            return fail("OPENCODE_CONFIG_CONTENT: 'instructions' muss eine Liste sein.")
    except ValueError as error:
        return fail(str(error))
    # GH-224: Deaktivierte Server werden für jeden opencode-Aufruf (Agent und
    # privater Server) durch geheimnisfreie Stubs ersetzt. Die Stubs landen in
    # OPENCODE_CONFIG_CONTENT und damit in beiden Startwegen.
    stubs = _mcp_disabled_stubs()
    if stubs:
        mcp = merged.get("mcp")
        if mcp is None:
            mcp = {}
            merged["mcp"] = mcp
        elif not isinstance(mcp, dict):
            return fail("OPENCODE_CONFIG_CONTENT: 'mcp' muss ein Objekt sein.")
        servers = mcp.get("servers")
        if servers is None:
            servers = {}
            mcp["servers"] = servers
        elif not isinstance(servers, dict):
            return fail("OPENCODE_CONFIG_CONTENT: 'mcp.servers' muss ein Objekt sein.")
        servers.update(stubs)
        HAS_MCP_OVERRIDES = 1
    return json.dumps(merged, ensure_ascii=False), ""


# --------------------------------------------------------------------------
# Preflight
# --------------------------------------------------------------------------


def read_state_session():
    try:
        with open(LOG + ".state.json", encoding="utf-8") as handle:
            data = json.load(handle)
    except (OSError, ValueError):
        return ""
    session = data.get("session") if isinstance(data, dict) else None
    return session if isinstance(session, str) else ""


def _read_action_file():
    try:
        with open(PREFLIGHT_ACTION_FILE, encoding="utf-8") as handle:
            data = json.load(handle)
    except (OSError, ValueError):
        data = {}
    if not isinstance(data, dict):
        data = {}
    action = data.get("action") or "abort"
    instruction = data.get("instruction")
    source = data.get("source")
    return (
        action if isinstance(action, str) else "abort",
        instruction if isinstance(instruction, str) else "",
        source if isinstance(source, str) else "",
    )


def preflight_with_assist(phase, intro):
    global ASSIST_ROUNDS, PREFLIGHT_OUT, PREFLIGHT_RC
    global PREFLIGHT_ACTION, PREFLIGHT_INSTRUCTION, PREFLIGHT_SOURCE
    global ASSIST_ORIGIN, ASSIST_PROMPT, ASSIST_RC
    heading = intro or ("Der Preflight für '%s' ist nicht bestanden." % NAME)
    arguments = [
        "preflight",
        "--project",
        P,
        "--agents-dir",
        os.environ.get("VIBE_AGENTS_DIR")
        or (os.environ.get("HOME", "") + "/.config/opencode/agents"),
        "--tester",
        os.environ.get("TESTER", ""),
        "--reviewer",
        os.environ.get("REVIEWER", ""),
        "--state",
        STATE,
    ]
    if phase == "start" and os.environ.get("VIBE_KEEP_CHANGES", "0") == "1":
        arguments.append("--allow-dirty")
    if (
        os.environ.get("VIBE_PREFLIGHT_ASSIST", "0") == "1"
        and os.path.isfile(os.path.join(BIN, "vibe_questions.py"))
        and os.path.isfile(os.path.join(BIN, "vibe_autonomous.py"))
        and os.path.isfile(os.path.join(BIN, "vibe_storage.py"))
    ):
        arguments.extend(
            [
                "--assist",
                "--runtime",
                RUNTIME,
                "--project-name",
                NAME,
                "--timeout",
                os.environ.get("VIBE_PREFLIGHT_QUESTION_TIMEOUT") or "600",
                "--action-file",
                PREFLIGHT_ACTION_FILE,
                "--assist-reason",
                heading,
                "--assist-max",
                str(ASSIST_MAX_ROUNDS),
            ]
        )
    ASSIST_ROUNDS = 0
    while True:
        try:
            os.unlink(PREFLIGHT_ACTION_FILE)
        except OSError:
            pass
        PREFLIGHT_RC, PREFLIGHT_OUT = _capture_both(
            _python(
                PACKAGES_PY,
                *arguments,
                "--assist-rounds",
                str(ASSIST_ROUNDS),
            )
        )
        if PREFLIGHT_RC == 0:
            try:
                os.unlink(PREFLIGHT_ACTION_FILE)
            except OSError:
                pass
            return 0
        (
            PREFLIGHT_ACTION,
            PREFLIGHT_INSTRUCTION,
            PREFLIGHT_SOURCE,
        ) = _read_action_file()
        try:
            os.unlink(PREFLIGHT_ACTION_FILE)
        except OSError:
            pass
        if PREFLIGHT_ACTION == "agent":
            ASSIST_ROUNDS += 1
            if PREFLIGHT_SOURCE == "findings":
                ASSIST_ORIGIN = "einer aus den Befunden abgeleiteten Anweisung"
            elif PREFLIGHT_SOURCE == "autonomous":
                ASSIST_ORIGIN = "einer autonomen Entscheidung"
            else:
                ASSIST_ORIGIN = "der Anweisung des Nutzers"
            tee(
                "PREFLIGHT: Agent wird mit %s beauftragt (Runde %s/%s)."
                % (ASSIST_ORIGIN, ASSIST_ROUNDS, ASSIST_MAX_ROUNDS)
            )
            ASSIST_PROMPT = (
                "%s\nBefunde:\n%s\n\nAnweisung:\n%s\n\nBehebe ausschließlich "
                "diese Befunde im Projektordner. Verwirf keine fremden "
                "Änderungen. Committe nur, wenn die Anweisung es verlangt. "
                "Ändere keine Arbeitspakete und starte keinen neuen Lauf. "
                "Beende danach deine Arbeit; der Preflight wird erneut "
                "geprüft." % (heading, PREFLIGHT_OUT, PREFLIGHT_INSTRUCTION)
            )
            ASSIST_RC = run_agent_in(P, ASSIST_PROMPT, "%s Preflight" % NAME)
            if ASSIST_RC != 0:
                tee(
                    "ABBRUCH: Preflight-Agent fehlgeschlagen (Exit-Code %s); "
                    "die Befunde sind nicht behoben." % ASSIST_RC
                )
                return 2
            continue
        tee(PREFLIGHT_OUT)
        return 1


# --------------------------------------------------------------------------
# Abschlussbericht und Paketschleife
# --------------------------------------------------------------------------


def record_block(identifier, reason):
    BLOCKED_IDS.append(identifier)
    BLOCKED_REPORT.append("%s (%s)" % (identifier, reason))


def pr_only_fallback(reason=""):
    global STOP
    note = (
        "PR-only: wartet auf Merge des Eigentümers; Merge-Request %s; danach "
        "'vibe package close %s %s'" % (PR_URL, NAME, ID)
    )
    if reason:
        note = "PR-only-Rückfall (%s): %s" % (reason, note)
    _run_logged(
        _python(
            PACKAGES_PY,
            "mark-waiting",
            "--project",
            P,
            "--id",
            ID,
            "--note",
            note,
            "--pr-url",
            PR_URL,
        )
    )
    record_block(ID, "PR-only: wartet auf Merge (Merge-Request %s)" % PR_URL)
    WAITING_MERGE.append(
        "%s — Merge-Request %s; danach: vibe package close %s %s" % (ID, PR_URL, NAME, ID)
    )
    tee(
        "WARTET AUF MERGE: %s — Merge-Request %s; danach: vibe package close "
        "%s %s" % (ID, PR_URL, NAME, ID)
    )
    STOP = 1


def finish_closed_package():
    global BLOCK_REASON, PACKAGE_DONE
    if sync_work_notes() != 0:
        BLOCK_REASON = (
            "Ticket-Nachweis für %s konnte nicht in den Projektordner " "geschrieben werden." % ID
        )
        record_block(ID, BLOCK_REASON)
        tee("BLOCKIERT: %s" % BLOCK_REASON)
        return False
    if os.path.isfile(RUNS_PY):
        if (
            _run_logged(
                _python(
                    RUNS_PY,
                    "sessions-finish-package",
                    "--keep-registry",
                    "--runtime",
                    RUNTIME,
                    "--project",
                    P,
                    "--id",
                    ID,
                )
            )
            != 0
        ):
            BLOCK_REASON = "Kosten/Sessions für %s konnten nicht abgeschlossen werden." % ID
            record_block(ID, BLOCK_REASON)
            tee("BLOCKIERT: %s" % BLOCK_REASON)
            return False
    cleanup_worktree()
    if os.path.isfile(RUNS_PY):
        _run_logged(
            _python(
                RUNS_PY,
                "worktree-unregister",
                "--runtime",
                RUNTIME,
                "--project",
                P,
                "--id",
                ID,
            )
        )
    CLOSED.append(ID)
    CLOSED_BRANCH.append(BRANCH)
    CLOSED_COMMIT.append(git.short_head(P))
    CLOSED_PR.append(PR_URL)
    PACKAGE_DONE = 1
    return True


def work_note_noise(text):
    pattern = re.compile(r"^.. (AGENTS\.md|TICKET-[A-Za-z0-9_.-]+\.json)$")
    return "\n".join(line for line in text.splitlines() if not pattern.match(line))


def _last_prefixed(output, prefix):
    result = ""
    for line in output.splitlines():
        if line.startswith(prefix):
            result = line[len(prefix) :]
    return result


def _first_line(output):
    return output.split("\n", 1)[0]


def report():
    global BLOCK_REASON
    open_list = "keine"
    _rc, status_json = _capture_stdout(_python(PACKAGES_PY, "status", "--project", P))
    try:
        data = json.loads(status_json)
    except ValueError:
        data = {}
    if isinstance(data, dict):
        open_list = ", ".join(data.get("open", [])) or "keine"
    open_filtered = ""
    if open_list != "keine":
        for identifier in open_list.split(","):
            identifier = identifier.replace(" ", "")
            if not identifier:
                continue
            if identifier in BLOCKED_IDS:
                continue
            open_filtered = (open_filtered + ", " + identifier) if open_filtered else identifier
    open_filtered = open_filtered or "keine"
    lines = ["=== Abschlussbericht ==="]
    if not CLOSED:
        lines.append("Geschlossen: keine")
    else:
        for index, identifier in enumerate(CLOSED):
            if CLOSED_PR[index]:
                lines.append(
                    "Geschlossen: %s — Branch %s, Commit %s, Merge-Request %s"
                    % (
                        identifier,
                        CLOSED_BRANCH[index],
                        CLOSED_COMMIT[index],
                        CLOSED_PR[index],
                    )
                )
            else:
                lines.append(
                    "Geschlossen: %s — Branch %s, Commit %s, Merge-Request: "
                    "keine (GitHub nicht aktiv oder kein origin)"
                    % (identifier, CLOSED_BRANCH[index], CLOSED_COMMIT[index])
                )
    if not BLOCKED_REPORT:
        lines.append("Blockiert: keine")
    else:
        for blocked in BLOCKED_REPORT:
            lines.append("Blockiert: %s" % blocked)
    if not WAITING_MERGE:
        lines.append("Wartet auf Merge: keine")
    else:
        for waiting in WAITING_MERGE:
            lines.append("Wartet auf Merge: %s" % waiting)
    lines.append("Offen: %s" % open_filtered)
    if BLOCK_REASON:
        lines.append("Grund: %s" % BLOCK_REASON)
    lines.append(
        "Integrationsbranch: %s @ %s"
        % (BASE_BRANCH or "unbekannt", git.short_head(P) or "unbekannt")
    )
    for line in lines:
        tee(line, REPORT)


# --------------------------------------------------------------------------
# Hauptablauf
# --------------------------------------------------------------------------


def _setup_paths(argv):
    global P, VIBE_ROOT, INSTALL, RUNTIME, V, BIN, RUNS_PY, PACKAGES_PY
    global OPENCODE_PORT, PASSWORD_FILE, CURL_AUTH, HAS_SERVER_PASSWORD
    global OPENCODE_SERVER_PASSWORD, NAME, LOG, VLOG, PAUSE_FLAG, REPORT
    global SERVER_JSON, SERVER_LOG, SERVER_PID_FILE, SERVER_FAILED_FILE
    global RUN_ID, RUN_SESSION, HASHFILE

    if len(argv) < 1 or not argv[0]:
        sys.stderr.write("bash: 1: Projektordner: parameter null or not set\n")
        return False
    project_argument = argv[0]
    if not os.path.isdir(project_argument):
        return False
    P = os.path.abspath(project_argument)
    if not os.environ.get("VIBE"):
        sys.stderr.write("ABBRUCH: VIBE nicht gesetzt.\n")
        return False
    VIBE_ROOT = os.environ["VIBE"]
    INSTALL = os.environ.get("VIBE_INSTALL") or os.path.join(VIBE_ROOT, "_toolchain")
    RUNTIME = os.environ.get("VIBE_RUNTIME") or os.path.join(VIBE_ROOT, "_logs")
    OPENCODE_PORT = os.environ.get("VIBE_OPENCODE_PORT") or "4096"
    if not re.match(r"^[0-9]+$", OPENCODE_PORT) or not (1 <= int(OPENCODE_PORT) <= 65535):
        sys.stderr.write(
            "ABBRUCH: VIBE_OPENCODE_PORT muss eine Zahl zwischen 1 und 65535 " "sein.\n"
        )
        raise SystemExit(2)
    V = os.path.join(INSTALL, "verify")
    BIN = os.path.join(INSTALL, "src", "vibe")
    RUNS_PY = os.path.join(BIN, "vibe_runs.py")
    PACKAGES_PY = os.path.join(BIN, "vibe_packages.py")
    os.makedirs(RUNTIME, exist_ok=True)
    RUNTIME = str(Path(RUNTIME).resolve())
    PASSWORD_FILE = os.path.join(RUNTIME, "opencode.password")
    os.environ.pop("OPENCODE_PASSWORD", None)
    CURL_AUTH = []
    HAS_SERVER_PASSWORD = 0
    OPENCODE_SERVER_PASSWORD = ""
    try:
        readable = os.access(PASSWORD_FILE, os.R_OK)
        size = os.path.getsize(PASSWORD_FILE)
    except OSError:
        readable = False
        size = 0
    if readable and size > 0:
        try:
            OPENCODE_SERVER_PASSWORD = (
                Path(PASSWORD_FILE).read_text(encoding="utf-8", errors="replace").rstrip("\n")
            )
        except OSError:
            OPENCODE_SERVER_PASSWORD = ""
        os.environ["OPENCODE_SERVER_PASSWORD"] = OPENCODE_SERVER_PASSWORD
        CURL_AUTH = ["-u", "opencode:" + OPENCODE_SERVER_PASSWORD]
        if any(not character.isspace() for character in OPENCODE_SERVER_PASSWORD):
            HAS_SERVER_PASSWORD = 1
    NAME = os.environ.get("VIBE_LOGNAME", "")
    if not NAME and os.path.isfile(RUNS_PY):
        _rc, NAME = _capture_stdout_silent_stderr(_python(RUNS_PY, "key", P, RUNTIME))
    if not NAME:
        NAME = re.sub(r"[^A-Za-z0-9_\n-]", "_", os.path.basename(P))
    LOG = os.path.join(RUNTIME, NAME + ".log")
    VLOG = os.path.join(RUNTIME, NAME + ".verify.log")
    PAUSE_FLAG = os.path.join(RUNTIME, NAME + ".pause-after")
    REPORT = os.path.join(RUNTIME, NAME + ".report.txt")
    SERVER_JSON = LOG + ".server.json"
    SERVER_LOG = LOG + ".server.log"
    SERVER_PID_FILE = LOG + ".server.pid"
    SERVER_FAILED_FILE = LOG + ".server.failed"
    try:
        os.unlink(SERVER_FAILED_FILE)
    except OSError:
        pass
    RUN_ID = os.environ.get("VIBE_RUN_ID", "")
    RUN_SESSION = tmux.run_session(NAME, os.environ.get("VIBE_SESSION"), os.environ)
    _export_if_present("RUN_ID", RUN_ID)
    _export_if_present("RUN_SESSION", RUN_SESSION)
    return True


def _load_settings(argv):
    global AGENT, MODEL, MODEL_ARGS, CONTINUE_SESSION, RESUME_PACKAGE
    global RESUME_WORKTREE, CONTINUE_PENDING
    global STATE, HARNESS, HARNESS_CLI, GATES_CLI, GATE_PACKAGES
    global GATE_RETRIES, GATE_REPAIR_ROUNDS, GATE_ASSIST_ROUNDS
    global GATE_OVERRIDE_EFF, MAXP, MAXR, RETRY_DELAY, TRIES_PER_ITEM
    global QUESTION_HINT, PREFLIGHT_ACTION_FILE, REPAIR_MAX_ROUNDS
    global ASSIST_MAX_ROUNDS, HASHFILE

    HASHFILE = os.environ.get("HOME", "") + "/.config/schreibfuchs-verify.sha"
    if not os.path.isfile(PACKAGES_PY):
        tee("ABBRUCH: %s fehlt. Installation aktualisieren (Setup --update)." % PACKAGES_PY)
        return False
    AGENT = (argv[1] if len(argv) > 1 and argv[1] else "") or os.environ.get("AGENT", "")
    if not AGENT:
        tee("ABBRUCH: Kein Agent angegeben (2. Argument oder AGENT in " ".vibe/project.env).")
        return False
    if not re.match(r"^[A-Za-z0-9][A-Za-z0-9_-]*$", AGENT):
        tee("ABBRUCH: Agentenname ungültig (erlaubt: Buchstaben, Ziffern, _ " "und -).")
        return False
    MODEL = (argv[2] if len(argv) > 2 and argv[2] else "") or os.environ.get("VIBE_MODEL", "")
    MODEL_ARGS = []
    if MODEL:
        if not re.match(r"^[A-Za-z0-9][A-Za-z0-9._:/@+-]*$", MODEL):
            tee("ABBRUCH: Modellangabe ungültig (erlaubt: Buchstaben, Ziffern, " ". _ : / @ + -).")
            return False
        MODEL_ARGS = ["--model", MODEL]
    CONTINUE_SESSION = os.environ.get("VIBE_CONTINUE_SESSION", "")
    if not re.match(r"^[A-Za-z0-9_-]*$", CONTINUE_SESSION):
        CONTINUE_SESSION = ""
    RESUME_PACKAGE = os.environ.get("VIBE_RESUME_PACKAGE", "")
    if not re.match(r"^[A-Za-z0-9_-]*$", RESUME_PACKAGE):
        RESUME_PACKAGE = ""
    RESUME_WORKTREE = os.environ.get("VIBE_RESUME_WORKTREE", "")
    CONTINUE_PENDING = CONTINUE_SESSION
    STATE = os.environ.get("VIBE_STATE") or INSTALL
    HARNESS = "opencode"
    HARNESS_CLI = os.path.join(BIN, "vibe_harness.py")
    if os.path.isfile(HARNESS_CLI):
        rc, selected = _capture_stdout(_python(HARNESS_CLI, "selected", "--state", STATE))
        if rc != 0:
            tee(
                "ABBRUCH: Harness-Auswahl in %s/harness.json konnte nicht "
                "gelesen werden." % STATE
            )
            return False
        HARNESS = selected
        if HARNESS not in ("opencode", "pi"):
            tee("ABBRUCH: Unbekannter Harness '%s' (erlaubt: opencode, pi)." % HARNESS)
            return False
    GATES_CLI = os.path.join(BIN, "vibe_gates.py")
    GATE_PACKAGES = ""
    GATE_RETRIES = ""
    GATE_REPAIR_ROUNDS = ""
    GATE_ASSIST_ROUNDS = ""
    GATE_OVERRIDE_EFF = ""
    if os.path.isfile(GATES_CLI):
        _rc, gates_json = _capture_stdout(
            _python(GATES_CLI, "json", "--state", STATE, "--project", P)
        )
        try:
            gate_data = json.loads(gates_json)
        except ValueError:
            gate_data = {}
        gates = gate_data.get("gates") if isinstance(gate_data, dict) else None
        if isinstance(gates, dict):
            values = {}
            for key, name in (
                ("packages", "GATE_PACKAGES"),
                ("retries", "GATE_RETRIES"),
                ("repair_rounds", "GATE_REPAIR_ROUNDS"),
                ("assist_rounds", "GATE_ASSIST_ROUNDS"),
                ("override", "GATE_OVERRIDE_EFF"),
            ):
                entry = gates.get(key)
                value = entry.get("value") if isinstance(entry, dict) else entry
                values[name] = "" if value is None else str(value)
            GATE_PACKAGES = values["GATE_PACKAGES"]
            GATE_RETRIES = values["GATE_RETRIES"]
            GATE_REPAIR_ROUNDS = values["GATE_REPAIR_ROUNDS"]
            GATE_ASSIST_ROUNDS = values["GATE_ASSIST_ROUNDS"]
            GATE_OVERRIDE_EFF = values["GATE_OVERRIDE_EFF"]
    if not GATE_OVERRIDE_EFF:
        GATE_OVERRIDE_EFF = os.environ.get("GATE_OVERRIDE", "ask")
    if HARNESS == "pi" and not os.path.isfile(HARNESS_CLI):
        tee(
            "ABBRUCH: Harness pi gewählt, aber %s fehlt. Installation "
            "aktualisieren (Setup --update)." % HARNESS_CLI
        )
        return False
    maxp = (
        os.environ.get("VIBE_MAX_PACKAGES")
        or os.environ.get("MAX_PACKAGES")
        or GATE_PACKAGES
        or "80"
    )
    if not re.match(r"^[0-9]+$", maxp):
        tee("ABBRUCH: MAX_PACKAGES muss eine Zahl sein.")
        return False
    MAXP = int(maxp)
    maxr = os.environ.get("MAX_RETRIES") or GATE_RETRIES or "2"
    if not re.match(r"^[0-9]+$", maxr):
        tee("ABBRUCH: MAX_RETRIES muss eine Zahl sein.")
        return False
    MAXR = int(maxr)
    retry_delay = os.environ.get("VIBE_RETRY_DELAY") or "0"
    if not re.match(r"^[0-9]+$", retry_delay):
        tee("ABBRUCH: VIBE_RETRY_DELAY muss eine Zahl (Sekunden) sein.")
        return False
    RETRY_DELAY = int(retry_delay)
    TRIES_PER_ITEM = MAXR + 1
    QUESTION_HINT = _QUESTION_BASE + (
        ' Wichtig: In diesem Lauf immer vibe ask --runtime %s "Frage" '
        '--option "A" verwenden und mit vibe ask --wait <id> --runtime %s '
        "fortsetzen; Antworten mit vibe answer --runtime %s <id> --text "
        '"..." --by agent dokumentieren. Den aktuellen Zustand prüfst du mit '
        "vibe autonomous status --runtime %s." % (RUNTIME, RUNTIME, RUNTIME, RUNTIME)
    )
    if os.path.isfile(RUNS_PY):
        for target in (LOG, VLOG):
            subprocess.run(
                _python(RUNS_PY, "rotate", target),
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                check=False,
            )
    PREFLIGHT_ACTION_FILE = os.path.join(RUNTIME, NAME + ".preflight-action.json")
    REPAIR_MAX_ROUNDS = GATE_REPAIR_ROUNDS or "2"
    ASSIST_MAX_ROUNDS = GATE_ASSIST_ROUNDS or "10"
    for name, value in (
        ("AGENT", AGENT),
        ("MODEL", MODEL),
        ("STATE", STATE),
        ("HARNESS", HARNESS),
        ("HARNESS_CLI", HARNESS_CLI),
        ("GATES_CLI", GATES_CLI),
        ("GATE_PACKAGES", GATE_PACKAGES),
        ("GATE_RETRIES", GATE_RETRIES),
        ("GATE_REPAIR_ROUNDS", GATE_REPAIR_ROUNDS),
        ("GATE_ASSIST_ROUNDS", GATE_ASSIST_ROUNDS),
        ("GATE_OVERRIDE_EFF", GATE_OVERRIDE_EFF),
        ("MAXP", MAXP),
        ("MAXR", MAXR),
        ("RETRY_DELAY", RETRY_DELAY),
        ("TRIES_PER_ITEM", TRIES_PER_ITEM),
        ("CONTINUE_SESSION", CONTINUE_SESSION),
        ("RESUME_PACKAGE", RESUME_PACKAGE),
        ("QUESTION_HINT", QUESTION_HINT),
        ("PREFLIGHT_ACTION_FILE", PREFLIGHT_ACTION_FILE),
        ("REPAIR_MAX_ROUNDS", REPAIR_MAX_ROUNDS),
        ("ASSIST_MAX_ROUNDS", ASSIST_MAX_ROUNDS),
        ("HASHFILE", HASHFILE),
    ):
        _export_if_present(name, value)
    return True


def _build_stream_filter(with_run=False, with_worktree=False):
    if not os.path.isfile(RUNS_PY):
        return ["cat"]
    arguments = [
        "stream",
        "--state",
        LOG + ".state.json",
        "--attempt",
        "--sessions",
        os.path.join(RUNTIME, "sessions.json"),
        "--session-project",
        P,
        "--session-name",
        NAME,
    ]
    if with_run:
        arguments.extend(["--session-run", RUN_ID])
    arguments.extend(["--session-agent", AGENT, "--session-harness", HARNESS])
    if with_worktree:
        arguments.extend(
            [
                "--session-worktree",
                WT,
                "--session-package",
                ID,
                "--session-branch",
                BRANCH,
            ]
        )
    return _python(RUNS_PY, *arguments)


def _setup_environment():
    global SANDBOX_STATE, SERVER_ARGS, PRIVATE_SERVER, HAS_PROJECT_MODELS
    global STREAM_FILTER, PLATFORM_INSTRUCTIONS_PATH, PROJECT_MODELS_FLAG
    global HAS_MCP_OVERRIDES, BASE_OPENCODE_CONFIG_CONTENT
    global HOST_OPENCODE_CONFIG_CONTENT

    # Host-Baseline vor dem Projekt-Merge: nur sie ist frei von den Modellen
    # des Projekt-Teams. Ein Ticket-Team wird später hierauf neu aufgebaut.
    HOST_OPENCODE_CONFIG_CONTENT = os.environ.get("OPENCODE_CONFIG_CONTENT", "")
    if HARNESS == "opencode":
        BASE_OPENCODE_CONFIG_CONTENT = os.environ.get("OPENCODE_CONFIG_CONTENT", "")
        rc, platform_output = _capture_stdout(
            _python(
                os.path.join(BIN, "vibe_harness.py"),
                "platform-instructions",
                "--directory",
                STATE,
            )
        )
        lines = platform_output.splitlines()
        PLATFORM_INSTRUCTIONS_PATH = lines[-1] if lines else ""
        if not PLATFORM_INSTRUCTIONS_PATH or not os.path.isfile(PLATFORM_INSTRUCTIONS_PATH):
            tee(
                "ABBRUCH: Die Plattform-Anweisungen konnten nicht geschrieben "
                "werden; Details im Protokoll %s." % LOG
            )
            return False
        PROJECT_MODELS_FLAG = LOG + ".projektmodelle"
        try:
            os.unlink(PROJECT_MODELS_FLAG)
        except OSError:
            pass
        HAS_MCP_OVERRIDES = 0
        merged, error = merge_project_config(
            os.path.join(P, ".vibe", "agents.json"),
            PLATFORM_INSTRUCTIONS_PATH,
            PROJECT_MODELS_FLAG,
            teams_dir=STATE,
        )
        if error:
            _append_text(LOG, error + "\n")
        if merged is None:
            tee(
                "ABBRUCH: Projektmodelle und Plattform-Anweisungen konnten "
                "nicht angewendet werden; Details im Protokoll %s." % LOG
            )
            return False
        if not merged:
            tee(
                "ABBRUCH: Die Plattform-Anweisungen konnten nicht in die "
                "Inline-Konfiguration übernommen werden; Details im Protokoll "
                "%s." % LOG
            )
            return False
        HAS_PROJECT_MODELS = 0
        try:
            if os.path.getsize(PROJECT_MODELS_FLAG) > 0:
                HAS_PROJECT_MODELS = 1
        except OSError:
            HAS_PROJECT_MODELS = 0
        try:
            os.unlink(PROJECT_MODELS_FLAG)
        except OSError:
            pass
        os.environ["OPENCODE_CONFIG_CONTENT"] = merged
    SERVER_ARGS = ["--standalone"]
    SANDBOX_STATE = "off"
    PRIVATE_SERVER = 0
    sandbox_module = os.path.join(BIN, "vibe_sandbox.py")
    if os.path.isfile(sandbox_module):
        rc, verdict = _capture_stdout(_python(sandbox_module, P, "--enabled"))
        verdict = verdict.strip()
        if rc == 0 and verdict == "on":
            SANDBOX_STATE = "on"
        elif rc == 1 and verdict == "off":
            SANDBOX_STATE = "off"
        else:
            tee("ABBRUCH: Sandbox-Zustand nicht lesbar (Exit %s, Antwort " "'%s')." % (rc, verdict))
            return False
    elif os.environ.get("SANDBOX", "") not in ("", "off"):
        tee(
            "ABBRUCH: SANDBOX ist in .vibe/project.env gesetzt, aber %s "
            "fehlt. Der Lauf startet nicht ungeschützt." % sandbox_module
        )
        return False
    if SANDBOX_STATE == "on":
        SERVER_ARGS = ["--standalone"]
        _rc, check_output = _capture_both(_python(sandbox_module, P, "--check"))
        tee(check_output)
        if _rc != 0:
            tee(
                "ABBRUCH: Sandbox ist eingeschaltet, aber nicht startbar. Der "
                "Agent läuft nicht ohne Sandbox."
            )
            return False
    elif (
        HAS_MCP_OVERRIDES != 1
        and HAS_PROJECT_MODELS != 1
        and HAS_SERVER_PASSWORD == 1
        and server_is_up()
    ):
        SERVER_ARGS = [
            "--server",
            "http://127.0.0.1:%s" % OPENCODE_PORT,
        ]
    if HARNESS == "opencode" and HAS_SERVER_PASSWORD == 1:
        if SANDBOX_STATE == "on" or SERVER_ARGS == ["--standalone"]:
            PRIVATE_SERVER = 1
    STREAM_FILTER = ["cat"]
    if os.path.isfile(RUNS_PY):
        STREAM_FILTER = _build_stream_filter()
    return True


def _package_select_phase():
    """Prüft den Integrationsstand und wählt das nächste Arbeitspaket aus.

    ``"break"`` beendet die äußere Paketschleife, ``"proceed"`` übergibt an
    die Vorbereitung.
    """
    global PAUSED, DIRTY_NOW, STOP, BLOCK_REASON

    check_hash()
    if os.path.isfile(PAUSE_FLAG):
        try:
            os.unlink(PAUSE_FLAG)
        except OSError:
            pass
        PAUSED = 1
        if LAST_ID:
            tee("PAUSE: Arbeitspaket %s beendet. Kein neues Paket " "gestartet." % LAST_ID)
        else:
            tee("PAUSE: Pause war vor dem Start angefordert. Kein " "Arbeitspaket gestartet.")
        return "break"
    DIRTY_NOW = work_note_noise(git.status_porcelain(P))
    if DIRTY_NOW and os.environ.get("VIBE_KEEP_CHANGES", "0") == "1":
        tee(
            "HINWEIS: Nicht committete Änderungen bleiben unverändert; "
            "die Gesamtprüfung verlangt weiterhin einen sauberen "
            "Integrationsstand."
        )
        DIRTY_NOW = ""
    if DIRTY_NOW:
        block_reason_value = "Integrationsstand ist nicht sauber: %s" % DIRTY_NOW
        BLOCK_REASON = block_reason_value
        record_block("INTEGRATION", block_reason_value)
        tee("BLOCKIERT: %s" % block_reason_value)
        STOP = 1
        return "break"
    if not select_item():
        tee("Keine offenen Arbeitspakete mehr.")
        return "break"
    if ORDERED == 1:
        tee("Auswahl aus projektweiser Priorisierung (PACKAGE_ORDER, " "verbindlich).")
    if RESUME_PACKAGE and ID != RESUME_PACKAGE:
        tee(
            "HINWEIS: Resume-Paket %s ist nicht mehr offen (geschlossen); "
            "normale Auswahl." % RESUME_PACKAGE
        )
    return "proceed"


def _package_prepare_phase():
    """Bereitet das gewählte Paket vor: Remote-Stand, Arbeitskopie, Notizen."""
    global REMOTE_PREPARE_RC, REMOTE_PREPARE_OUT, REMOTE_MODE
    global PACKAGES, PACKAGE_BASE, BLOCK_REASON, STOP
    global PKG_HASH_PROJECT_ENV, PROMPT

    REMOTE_PREPARE_RC, REMOTE_PREPARE_OUT = _capture_stdout(
        _python(
            PACKAGES_PY,
            "remote-prepare",
            "--project",
            P,
            "--base",
            BASE_BRANCH,
        )
    )
    tee(REMOTE_PREPARE_OUT)
    REMOTE_MODE = _last_prefixed(REMOTE_PREPARE_OUT, "REMOTE: ")
    if REMOTE_PREPARE_RC != 0:
        reason = _first_line(REMOTE_PREPARE_OUT) or "Details im Protokoll"
        block_reason_value = "Git-Remote für %s nicht bereit: %s" % (ID, reason)
        BLOCK_REASON = block_reason_value
        record_block(ID, block_reason_value)
        tee("BLOCKIERT: %s" % block_reason_value)
        STOP = 1
        return "break"
    if _run_logged(_python(PACKAGES_PY, "github-pull", "--project", P)) != 0:
        tee(
            "HINWEIS: GitHub-Pull des Haupt-Branchs vor %s fehlgeschlagen; "
            "es wird mit dem aktuellen Stand weitergearbeitet." % ID
        )
    PACKAGES += 1
    base_result = git.rev_parse(P, "HEAD")
    PACKAGE_BASE = base_result.stdout.rstrip("\n") if base_result.returncode == 0 else ""
    tee(
        "=== [%s] Arbeitspaket %s, Durchgang %s/%s  %s ==="
        % (NAME, ID, PACKAGES, MAXP, time.strftime("%H:%M:%S"))
    )
    if not create_worktree():
        block_reason_value = "Arbeitskopie/Branch für %s konnte nicht angelegt werden." % ID
        BLOCK_REASON = block_reason_value
        record_block(ID, block_reason_value)
        tee("BLOCKIERT: %s" % block_reason_value)
        STOP = 1
        return "break"
    if os.path.isfile(RUNS_PY):
        _run_logged(
            _python(
                RUNS_PY,
                "worktree-register",
                "--runtime",
                RUNTIME,
                "--project",
                P,
                "--id",
                ID,
                "--branch",
                BRANCH,
                "--path",
                WT,
                "--base-commit",
                PACKAGE_BASE,
            )
        )
    _run_logged(_python(PACKAGES_PY, "mark-start", "--project", P, "--id", ID))
    if os.path.isfile(RUNS_PY):
        STREAM_FILTER[:] = _build_stream_filter(with_run=True, with_worktree=True)
    if RECONNECT == 1:
        log_only("RECONNECT: copy-notes übersprungen (Arbeitskopie ist " "kanonisch).")
    elif (
        _run_logged(
            _python(
                PACKAGES_PY,
                "copy-notes",
                "--project",
                P,
                "--worktree",
                WT,
                "--id",
                ID,
            )
        )
        != 0
    ):
        block_reason_value = "Arbeitsnotizen konnten nicht in die Arbeitskopie " "übernommen werden."
        BLOCK_REASON = block_reason_value
        record_block(ID, block_reason_value)
        tee("BLOCKIERT: %s" % block_reason_value)
        STOP = 1
        return "break"
    PKG_HASH_PROJECT_ENV = ""
    project_env_in_worktree = os.path.join(WT, ".vibe", "project.env")
    if os.path.isfile(project_env_in_worktree):
        PKG_HASH_PROJECT_ENV = package_file_hash(project_env_in_worktree)
    PROMPT = (
        "Arbeitspaket %s. Das Ticket liegt als maschinenlesbare Datei "
        "%s/TICKET-%s.json vor.\n"
        "Titel: %s\n"
        "Beschreibung: %s\n"
        "Bearbeite NUR dieses Arbeitspaket gemäß deinem Workflow. Du "
        "arbeitest in der isolierten Arbeitskopie %s auf dem Branch %s; "
        "der Integrationsstand %s bleibt unberührt. Eine ephemere, "
        "beschreibbare Baseline des Startstands (nur committete Dateien, "
        "ohne .vibe) liegt unter %s. Sie ist reine Scratch-Fläche für "
        "Tests, fließt nicht zurück und wird am Paketende gelöscht. "
        "Committe im Paketbranch mit dem Präfix '%s:'.\n"
        "Vor dem Abschluss müssen im Paketbranch vorliegen: ein Commit mit "
        "Präfix '%s:', das Ticket in %s/TICKET-%s.json mit state \"done\" "
        "und ausgefüllten Feldern commit (Hash im Paketbranch) und test "
        "(Methode oder Datei), docs/features/%s.md und ein Review unter "
        "docs/reviews/%s-review-*.md mit 'Verdict: PASS'. TICKET-%s.json "
        "ist Laufzeitstand und wird nie committet; die Arbeitskopie muss "
        "sauber sein. Sonst gilt das Paket als BLOCKIERT und der Lauf hält "
        "an.\n%s"
        % (
            ID,
            WT,
            ID,
            TITLE,
            DESCRIPTION,
            WT,
            BRANCH,
            P,
            BASELINE,
            ID,
            ID,
            WT,
            ID,
            ID,
            ID,
            ID,
            QUESTION_HINT,
        )
    )
    return "proceed"


def _package_prepare_attempt_state():
    """Setzt Versuchszähler und die GH-179-Fortsetzungskette zurück."""
    global ATTEMPT, PACKAGE_DONE, RESUME_SESSION, CONTINUE_PENDING, STORED_SESSION

    ATTEMPT = 0
    PACKAGE_DONE = 0
    # GH-179: Die fortzusetzende Sitzung gehört zu genau einem Paket. Ohne
    # Resume-Paket gilt sie nur für das erste Paket; Folgepakete starten
    # frisch. Ein benanntes Resume-Paket verbraucht sie erst, wenn es
    # erreicht ist.
    RESUME_SESSION = ""
    if CONTINUE_PENDING and (not RESUME_PACKAGE or ID == RESUME_PACKAGE):
        RESUME_SESSION = CONTINUE_PENDING
        CONTINUE_PENDING = ""
    # GH-179: Eine Sitzung, deren Arbeitskopie nicht mehr die aktuelle
    # ist, lässt sich nicht fortsetzen; der Hinweis nennt beide Pfade.
    if RESUME_SESSION and RESUME_WORKTREE:
        if os.path.realpath(RESUME_WORKTREE) != os.path.realpath(WT):
            tee(
                "HINWEIS: Sitzungsarbeitskopie %s ist nicht der aktuelle "
                "Arbeitsbaum %s; die Sitzung wird nicht fortgesetzt." % (RESUME_WORKTREE, WT)
            )
            RESUME_SESSION = ""
    if not RESUME_SESSION and HARNESS != "pi" and os.path.isfile(RUNS_PY):
        _rc, STORED_SESSION = _capture_stdout(
            _python(
                RUNS_PY,
                "sessions-resume",
                "--project",
                P,
                "--id",
                ID,
            )
        )
        if not re.match(r"^[A-Za-z0-9_-]*$", STORED_SESSION):
            STORED_SESSION = ""
        if STORED_SESSION:
            RESUME_SESSION = STORED_SESSION
    if RESUME_SESSION and HARNESS != "pi":
        tee("Fortsetzung in Session %s" % RESUME_SESSION)


def _package_run_attempts():
    """Führt die Versuche eines vorbereiteten Pakets aus.

    Die Attempt-Schleife gehört hierher; der aufrufende Paket-Loop setzt
    anschließend ``LAST_ID`` und prüft die äußere Abbruchbedingung.
    """
    global ATTEMPT, LOG_START_LINE, BASE_SESSION, RC, BLOCK_REASON, STOP
    global REPAIR_ROUNDS, REPAIR_ERROR, REPAIR_FINDING, PACKAGE_OK, REPAIR_RC

    while ATTEMPT < TRIES_PER_ITEM:
        ATTEMPT += 1
        tee("--- Versuch %s/%s für %s in %s ---" % (ATTEMPT, TRIES_PER_ITEM, ID, WT))
        try:
            LOG_START_LINE = Path(LOG).read_bytes().count(b"\n")
        except OSError:
            LOG_START_LINE = 0
        BASE_SESSION = read_state_session()
        if not re.match(r"^[A-Za-z0-9_-]*$", BASE_SESSION):
            BASE_SESSION = ""
        RC = run_agent()
        tee("=== Agent beendet, Exit-Code %s ===" % RC)
        if os.path.isfile(SERVER_FAILED_FILE):
            try:
                reason = (
                    Path(SERVER_FAILED_FILE)
                    .read_text(encoding="utf-8", errors="replace")
                    .rstrip("\n")
                )
            except OSError:
                reason = ""
            BLOCK_REASON = reason
            record_block(ID, reason)
            tee("ABBRUCH: %s" % reason)
            STOP = 1
            break
        if RC == 0:
            REPAIR_ROUNDS = 0
            REPAIR_ERROR = ""
            REPAIR_FINDING = ""
            PACKAGE_OK = 0
            REPAIR_RC = 0
            if _package_verify_phase() != "ready":
                break
            _package_finish_phase()
            break
        if _package_classify_retry() == "break":
            break


def _package_verify_phase():
    """Führt Pakettests, Abschlussschranke und Reparaturrunden aus."""
    global REPAIR_FINDING, REPAIR_DETAILS, PACKAGE_OK, REPAIR_RC
    global STOP, BLOCK_REASON, SKIP

    while True:
        if not guard_transported_files():
            block_reason_value = (
                "Transportierte Konfiguration wurde verändert oder "
                "entfernt: %s" % TAMPERED_FILE
            )
            BLOCK_REASON = block_reason_value
            record_block(ID, block_reason_value)
            tee("BLOCKIERT: %s" % block_reason_value)
            STOP = 1
            break
        if run_package_tests() != 0:
            REPAIR_FINDING = "Pakettests für %s sind nicht grün." % ID
            REPAIR_DETAILS = PACKAGE_TEST_OUT
        elif gate_ok() != 0:
            REPAIR_FINDING = "Abschlussschranke für %s nicht erfüllt." % ID
            REPAIR_DETAILS = GATE_OUT
        else:
            PACKAGE_OK = 1
            break
        REPAIR_RC = repair_package_finding(REPAIR_FINDING, REPAIR_DETAILS)
        if REPAIR_RC != 0:
            break
    if STOP == 1:
        return "blocked"
    if REPAIR_RC == 2:
        if (
            _run_logged(
                _python(
                    PACKAGES_PY,
                    "mark-blocked",
                    "--project",
                    P,
                    "--id",
                    ID,
                    "--note",
                    BARRIER_NOTE,
                )
            )
            != 0
        ):
            tee(
                "WARNUNG: Blockievermerk für %s konnte nicht "
                "geschrieben werden; das Paket wird nur in diesem "
                "Lauf übersprungen." % ID
            )
        SKIP = SKIP + "," + ID
        record_block(ID, BARRIER_NOTE)
        tee("BLOCKIERT: %s %s." % (ID, BARRIER_NOTE))
        return "skip"
    if PACKAGE_OK != 1:
        if REPAIR_ERROR:
            block_reason_value = "%s %s" % (
                REPAIR_ERROR,
                REPAIR_FINDING,
            )
        else:
            block_reason_value = REPAIR_FINDING
        BLOCK_REASON = block_reason_value
        record_block(ID, block_reason_value)
        tee("BLOCKIERT: %s" % block_reason_value)
        STOP = 1
        return "blocked"
    return "ready"


def _package_finish_phase():
    """Schließt ein geprüftes Paket ab: Merge, PR, Aufräumen, Nachweis."""
    global GH_COMPLETE_OUT, GH_COMPLETE_RC, GH_MERGE_OUT, GH_MERGE_RC
    global REMOTE_OUT, PR_URL, WT_SESSION, REMOTE_PULL_OUT, VERIFIED_SQUASH
    global BLOCK_REASON, STOP

    if not ensure_mergeable_package():
        block_reason_value = REPAIR_ERROR
        BLOCK_REASON = block_reason_value
        record_block(ID, block_reason_value)
        tee("BLOCKIERT: %s" % block_reason_value)
        STOP = 1
        return "blocked"
    GH_COMPLETE_RC, GH_COMPLETE_OUT = _capture_stdout(
        _python(
            PACKAGES_PY,
            "github-complete",
            "--project",
            P,
            "--branch",
            BRANCH,
            "--id",
            ID,
        )
    )
    _append_text(LOG, GH_COMPLETE_OUT + "\n")
    REMOTE_OUT = _last_prefixed(GH_COMPLETE_OUT, "REMOTE: ")
    if GH_COMPLETE_RC != 0:
        reason = _first_line(GH_COMPLETE_OUT)
        if not reason:
            reason = (
                "keine Ausgabe des Unterbefehls (Details im "
                "Protokoll; fehlt vibe_github.py in der "
                "Installation?)"
            )
        if REMOTE_OUT == "local":
            block_reason_value = "Lokaler Git-Abschluss für %s fehlgeschlagen: %s" % (
                ID,
                reason,
            )
        else:
            block_reason_value = (
                "GitHub-Abschluss für %s fehlgeschlagen "
                "(Push/Merge-Request): %s" % (ID, reason)
            )
        BLOCK_REASON = block_reason_value
        record_block(ID, block_reason_value)
        tee("BLOCKIERT: %s" % block_reason_value)
        STOP = 1
        return "blocked"
    PR_URL = ""
    for line in GH_COMPLETE_OUT.splitlines():
        match = re.match(r"^ABGABE: .*, Merge-Request (.*)$", line)
        if match:
            PR_URL = match.group(1)
    if PR_URL == "keine":
        PR_URL = ""
    if os.path.isfile(RUNS_PY):
        WT_SESSION = read_state_session()
        _run_logged(
            _python(
                RUNS_PY,
                "worktree-register",
                "--runtime",
                RUNTIME,
                "--project",
                P,
                "--id",
                ID,
                "--branch",
                BRANCH,
                "--path",
                WT,
                "--base-commit",
                PACKAGE_BASE,
                "--pr-url",
                PR_URL,
                "--session",
                WT_SESSION,
            )
        )
    if REMOTE_OUT == "local":
        REMOTE_PULL_OUT = ""
        if not _remote_ff_pull():
            _append_text(LOG, REMOTE_PULL_OUT + "\n")
            reason = _first_line(REMOTE_PULL_OUT) or ("Details im Protokoll")
            block_reason_value = (
                "Lokaler Git-Abschluss für %s fehlgeschlagen "
                "(Fast-Forward): %s" % (ID, reason)
            )
            BLOCK_REASON = block_reason_value
            record_block(ID, block_reason_value)
            tee("BLOCKIERT: %s" % block_reason_value)
            STOP = 1
            return "blocked"
        tee(REMOTE_PULL_OUT)
        VERIFIED_SQUASH = 0
        if not finish_closed_package():
            STOP = 1
            return "blocked"
        return "finished"
    if PR_URL:
        if os.environ.get("GITHUB_AUTO_MERGE", "") == "1":
            GH_MERGE_RC, GH_MERGE_OUT = _capture_stdout(
                _python(
                    PACKAGES_PY,
                    "github-merge",
                    "--project",
                    P,
                    "--branch",
                    BRANCH,
                    "--id",
                    ID,
                )
            )
            _append_text(LOG, GH_MERGE_OUT + "\n")
            if GH_MERGE_RC == 2:
                if ensure_mergeable_package():
                    _run_logged(
                        _python(
                            PACKAGES_PY,
                            "github-push",
                            "--project",
                            P,
                            "--branch",
                            BRANCH,
                        )
                    )
                    GH_MERGE_RC, GH_MERGE_OUT = _capture_stdout(
                        _python(
                            PACKAGES_PY,
                            "github-merge",
                            "--project",
                            P,
                            "--branch",
                            BRANCH,
                            "--id",
                            ID,
                        )
                    )
                    _append_text(LOG, GH_MERGE_OUT + "\n")
            if GH_MERGE_RC == 0:
                VERIFIED_SQUASH = 1
                _run_logged(_python(PACKAGES_PY, "github-pull", "--project", P))
                if not finish_closed_package():
                    STOP = 1
                    return "blocked"
                if os.path.isfile(RUNS_PY):
                    _run_logged(
                        _python(
                            RUNS_PY,
                            "sessions-forget-worktree",
                            "--runtime",
                            RUNTIME,
                            "--worktree",
                            WT,
                        )
                    )
                return "finished"
            pr_only_fallback("Auto-Merge nicht möglich (Merge-Request steht " "offen)")
            return "waiting"
        pr_only_fallback()
        return "waiting"
    if not merge_package():
        block_reason_value = "Merge für %s fehlgeschlagen." % ID
        BLOCK_REASON = block_reason_value
        record_block(ID, block_reason_value)
        tee("BLOCKIERT: %s" % block_reason_value)
        STOP = 1
        return "blocked"
    VERIFIED_SQUASH = 0
    if not finish_closed_package():
        STOP = 1
        return "blocked"
    return "finished"


def _package_classify_retry():
    """Klassifiziert einen Agentenfehler und steuert Stop oder Wiederholung."""
    global CLASS, BLOCK_REASON, STOP, SKIP, ATTEMPT_SESSION, RESUME_SESSION

    _rc, CLASS = _capture_stdout(
        _python(
            PACKAGES_PY,
            "classify",
            "--exit-code",
            str(RC),
            "--log",
            LOG,
            "--since",
            str(LOG_START_LINE),
        )
    )
    if CLASS in ("quota", "auth"):
        if CLASS == "quota":
            block_reason_value = "Quota/Kontingent bei %s; der Lauf hält sofort an." % ID
        else:
            block_reason_value = (
                "Anmeldung/Autorisierung bei %s fehlgeschlagen; der "
                "Lauf hält sofort an." % ID
            )
        BLOCK_REASON = block_reason_value
        record_block(ID, block_reason_value)
        tee("BLOCKIERT: %s" % block_reason_value)
        STOP = 1
        return "break"
    _write_raw("\a\a\a")
    tee("Agent mit Fehler beendet (Fehlerklasse '%s')." % CLASS)
    if ATTEMPT >= TRIES_PER_ITEM:
        tee(
            "Überspringe %s nach %s Versuchen (%s Wiederholungen, "
            "Wiederholungslimit erreicht, von Hand prüfen)." % (ID, TRIES_PER_ITEM, MAXR)
        )
        record_block(ID, "Agentenfehler (%s)" % CLASS)
        SKIP = SKIP + "," + ID
        return "break"
    ATTEMPT_SESSION = read_state_session()
    if not re.match(r"^[A-Za-z0-9_-]*$", ATTEMPT_SESSION):
        ATTEMPT_SESSION = ""
    if ATTEMPT_SESSION and ATTEMPT_SESSION != BASE_SESSION:
        RESUME_SESSION = ATTEMPT_SESSION
    if RESUME_SESSION:
        tee(
            "Wiederhole %s nach Fehlerklasse '%s' (Versuch %s/%s); die "
            "Session %s wird fortgesetzt."
            % (ID, CLASS, ATTEMPT, TRIES_PER_ITEM, RESUME_SESSION)
        )
    else:
        tee(
            "Wiederhole %s nach Fehlerklasse '%s' (Versuch %s/%s)."
            % (ID, CLASS, ATTEMPT, TRIES_PER_ITEM)
        )
    if RETRY_DELAY > 0:
        time.sleep(RETRY_DELAY)
    return "retry"


def _run_package_loop():
    """Wählt Pakete und delegiert Vorbereitung, Versuche und Abschluss."""
    global LAST_ID

    while PACKAGES < MAXP and STOP == 0:
        if _package_select_phase() == "break":
            break
        if _package_prepare_phase() == "break":
            break
        _package_prepare_attempt_state()
        _package_run_attempts()
        LAST_ID = ID


def _remote_ff_pull():
    global REMOTE_PULL_OUT
    rc, REMOTE_PULL_OUT = _capture_stdout(
        _python(
            PACKAGES_PY,
            "remote-ff-pull",
            "--project",
            P,
            "--base",
            BASE_BRANCH,
        )
    )
    return rc == 0


def _main(argv):
    global RUN_ID, RUN_SESSION, BASE_BRANCH, STREAM_FILTER, RUN_MODE
    global PAUSED, LAST_ID, STOP, PACKAGES, SKIP, CLOSED, CLOSED_BRANCH
    global CLOSED_COMMIT, CLOSED_PR, BLOCKED_IDS, BLOCKED_REPORT
    global BLOCK_REASON, WAITING_MERGE, VERIFIED_SQUASH, BASELINE
    global REMOTE_MODE, REMOTE_OUT, PREFLIGHT_RC, INTEGRATION_DIRTY
    global INTEGRATION_RC, VOUT, VRC, VIBE_ROOT, INSTALL
    global BASE_OPENCODE_CONFIG_CONTENT, BASE_MODEL, BASE_MODEL_ARGS

    if not _setup_paths(argv):
        return 1
    if not os.path.isdir(P):
        return 1
    os.chdir(P)
    load_project_env(os.path.join(P, ".vibe", "project.env"))
    os.environ.pop("OPENCODE_PASSWORD", None)
    # _setup_paths already read the password and session; project.env must
    # not override the runner paths, so only the project values are loaded.
    if not _load_settings(argv):
        return 2
    if not _setup_environment():
        return 2
    # Lauf-Baseline einmal nach der Umgebung festhalten. _apply_package_team()
    # stellt sie vor jedem Paket wieder her, damit ein Ticket-Team des vorigen
    # Pakets nicht in ein Paket ohne eigenes Team leckt. Die Inline-Konfiguration
    # enthält hier bereits die zusammengeführten Projekt-/Standardmodelle und
    # die Plattform-Anweisungen.
    BASE_OPENCODE_CONFIG_CONTENT = os.environ.get("OPENCODE_CONFIG_CONTENT", "")
    BASE_MODEL = MODEL
    BASE_MODEL_ARGS = list(MODEL_ARGS)
    _install_signal_handlers()
    PREFLIGHT_RC = preflight_with_assist("start", "")
    if PREFLIGHT_RC != 0:
        tee("ABBRUCH: Preflight nicht bestanden. Es wurde kein Arbeitspaket " "gestartet.")
        register_finish(2, "blocked")
        return 2
    BASE_BRANCH = git.symbolic_ref_short(P)
    git.worktree_prune(P, LOG)
    if os.path.isfile(RUNS_PY):
        _run_logged(
            _python(
                RUNS_PY,
                "prune",
                "--runtime",
                RUNTIME,
                "--project",
                P,
                "--note",
                "extern beendet (Sitzung fehlt)",
            )
        )
    register_start()
    if os.path.isfile(RUNS_PY):
        STREAM_FILTER[:] = _build_stream_filter(with_run=True)
    if HARNESS == "pi":
        RUN_MODE = "Pi --print"
    elif PRIVATE_SERVER == 1:
        RUN_MODE = "privater opencode-Server"
    else:
        RUN_MODE = " ".join(SERVER_ARGS)
    tee(
        "Lauf: %s, Harness: %s, Modus: %s, Agent: %s, Sandbox: %s, höchstens "
        "%s Pakete, höchstens %s Wiederholungen je Paket"
        % (
            RUN_ID or "ohne Register",
            HARNESS,
            RUN_MODE,
            AGENT,
            SANDBOX_STATE,
            MAXP,
            MAXR,
        )
    )
    PAUSED = 0
    LAST_ID = ""
    STOP = 0
    PACKAGES = 0
    SKIP = ""
    CLOSED = []
    CLOSED_BRANCH = []
    CLOSED_COMMIT = []
    CLOSED_PR = []
    BLOCKED_IDS = []
    BLOCKED_REPORT = []
    BLOCK_REASON = ""
    WAITING_MERGE = []
    VERIFIED_SQUASH = 0
    BASELINE = ""
    _export_if_present("BASELINE", BASELINE)
    REMOTE_MODE = ""
    REMOTE_OUT = ""
    _run_package_loop()
    if STOP == 0 and PAUSED != 1 and os.path.isfile(PAUSE_FLAG):
        try:
            os.unlink(PAUSE_FLAG)
        except OSError:
            pass
        PAUSED = 1
        tee("PAUSE: Pause angefordert. Kein weiteres Arbeitspaket gestartet.")
    if STOP == 1:
        report()
        register_finish(1, "blocked")
        tee("ABBRUCH: Der Lauf ist blockiert. Siehe Abschlussbericht und " "Protokoll %s." % LOG)
        return 1
    if PAUSED == 1:
        report()
        register_finish(0, "paused")
        _write_raw("\a")
        tee(
            "Angehalten auf Wunsch. Die Abschlussprüfung wurde nicht "
            "ausgeführt. Nächster Start: vibe run %s" % NAME
        )
        return 0
    INTEGRATION_DIRTY = work_note_noise(git.status_porcelain(P))
    if INTEGRATION_DIRTY:
        INTEGRATION_RC = preflight_with_assist(
            "end",
            "Der Abschluss für '%s' ist nicht möglich: Der Integrationsstand "
            "ist nicht sauber." % NAME,
        )
        INTEGRATION_DIRTY = work_note_noise(git.status_porcelain(P))
        if INTEGRATION_RC != 0 or INTEGRATION_DIRTY:
            block_reason_value = "Integrationsstand ist nicht sauber: %s" % INTEGRATION_DIRTY
            BLOCK_REASON = block_reason_value
            record_block("INTEGRATION", block_reason_value)
            report()
            register_finish(1, "blocked")
            tee("ABBRUCH: %s" % block_reason_value)
            return 1
    tee("=== Abschlussprüfung ===", VLOG)
    VRC, VOUT = final_verify(capture=True)
    tee(VOUT, VLOG)
    if VRC == 0:
        report()
        register_finish(0, "finished")
        _write_raw("\a")
        tee("FERTIG: Abnahme bestanden. Jetzt selbst auf dem Zielgerät prüfen.")
        return 0
    report()
    register_finish(VRC, "failed")
    tee(
        "Noch Lücken (oder Durchgangsgrenze erreicht), Prüfung Exit-Code %s. "
        "Blockierte/übersprungene Punkte in der Ticketübersicht (Dashboard) "
        "prüfen." % VRC
    )
    return VRC


def remove_continued_sandbox_state():
    """Entfernt den Sandbox-Zustand am Ende einer fortgesetzten Sitzung.

    Während eines fortsetzenden Laufs bleibt ``state_dir(P)`` erhalten; danach
    wird er hier best effort entfernt. Fehler brechen den Laufabschluss nicht
    ab (AP6).
    """
    if not CONTINUE_SESSION or not BIN or not P or not os.path.isdir(P):
        return
    try:
        _capture_stdout_silent_stderr(
            _python(os.path.join(BIN, "vibe_sandbox.py"), P, "--remove-state")
        )
    except Exception:  # noqa: BLE001 - Aufräumen bleibt best effort
        pass


def main(argv=None):
    arguments = list(sys.argv[1:] if argv is None else argv)
    try:
        return _main(arguments)
    finally:
        stop_agent_group()
        remove_continued_sandbox_state()


if __name__ == "__main__":
    sys.exit(main())
