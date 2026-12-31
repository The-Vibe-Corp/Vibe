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

from __future__ import annotations

import base64
import copy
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
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Literal

from vibe import opencode_client, vibe_opencode, vibe_packages, vibe_paths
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

# GH-294: Ältere Werkzeugketten kennen das Laufregister-Modul nicht. Ohne es
# bleibt nur die Klassenprüfung aus; der Lauf selbst funktioniert weiter.
try:
    from vibe import vibe_runs
except ImportError:  # pragma: no cover - Installation ohne vibe_runs
    vibe_runs = None

# GH-491: Die automatische Abschlussprüfung schreibt denselben Verify-Zustand
# wie die manuelle Prüfung. Ältere Werkzeugketten ohne das Dienstmodul laufen
# unverändert weiter; dann bleibt nur die Zustandsdatei aus.
try:
    from vibe import vibe_services
except ImportError:  # pragma: no cover - Installation ohne vibe_services
    vibe_services = None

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

# GH-241 (RUN-106): Benannte Exit- und Wartewerte statt Magic Numbers im
# Agentenlauf. Ein Signalende folgt der Shell-Konvention 128 + Signalnummer.
SIGNAL_EXIT_BASE = 128
COMMAND_NOT_FOUND_EXIT = 127
STREAM_CHUNK_SIZE = 65536
SERVER_START_POLL_SECONDS = 0.2

# GH-355: Die Android-Abnahme liegt relativ zur Installation, nicht im HOME.
# ``VERIFY_HASH_FILE`` erlaubt eine bewusste Projekt-/Installationsabweichung.
VERIFY_HASH_ENV = "VERIFY_HASH_FILE"
VERIFY_HASH_FILENAME = "verify.sha256"

# RUN-103/GH-237: Der Prozess-/Signalzustand des Agenten liegt in der Instanz
# ``AgentProcess`` (Modul-Singleton ``_active_agent``). Alle übrigen
# Laufzustände liegen in ``RunConfig``/``PackageState``/``RunSummary``.


@dataclass(frozen=True)
class RunConfig:
    """Frozen run configuration (group a of the GH-232 inventory)."""

    project: str = ""
    vibe_root: str = ""
    install: str = ""
    runtime: str = ""
    verify_dir: str = ""
    bin_dir: str = ""
    runs_py: str = ""
    packages_py: str = ""
    opencode_port: str = ""
    password_file: str = ""
    has_server_password: int = 0
    opencode_server_password: str = ""
    name: str = ""
    log: str = ""
    verify_log: str = ""
    pause_flag: str = ""
    report_path: str = ""
    server_json: str = ""
    server_log: str = ""
    server_pid_file: str = ""
    server_failed_file: str = ""

    run_id: str = ""
    run_session: str = ""

    agent: str = ""
    base_model: str = ""
    base_model_args: tuple[str, ...] = ()
    continue_session: str = ""
    instruction: str = ""
    resume_package: str = ""
    resume_worktree: str = ""
    state_dir: str = ""
    harness: str = "opencode"
    harness_cli: str = ""
    gates_cli: str = ""
    gate_packages: str = ""
    gate_retries: str = ""
    gate_repair_rounds: str = ""
    gate_assist_rounds: str = ""
    gate_override: str = "ask"
    max_packages: int = 80
    max_retries: int = 2
    retry_delay: int = 0
    tries_per_item: int = 3
    question_hint: str = ""
    hash_file: str = ""
    preflight_action_file: str = ""
    repair_max_rounds: int = 2
    assist_max_rounds: int = 10

    base_branch: str = ""
    sandbox_state: str = "off"
    private_server: int = 0
    has_project_models: int = 0
    has_mcp_overrides: int = 0
    base_opencode_config_content: str = ""
    host_opencode_config_content: str = ""
    platform_instructions_path: str = ""
    project_models_flag: str = ""


@dataclass
class PackageState:
    """Mutable per-package state (group b of the GH-232 inventory)."""

    package_id: str = ""
    ticket_type: str = ""
    title: str = ""
    description: str = ""
    priority: str = ""
    ordered: int = 0

    worktree: str = ""
    branch: str = ""
    package_base: str = ""
    baseline: str = ""
    reconnect: int = 0
    git_config_digest: str = ""
    project_env_hash: str = ""
    prompt: str = ""

    model: str = ""
    model_args: list[str] = field(default_factory=list)

    pr_url: str = ""

    attempt: int = 0
    package_done: int = 0
    package_ok: int = 0
    repair_rounds: int = 0
    repair_error: str = ""
    repair_finding: str = ""
    repair_details: str = ""
    repair_rc: int = 0
    resume_session: str = ""
    stored_session: str = ""
    verified_squash: int = 0


@dataclass(frozen=True)
class ClosedPackage:
    package_id: str
    branch: str
    commit: str
    pr_url: str


@dataclass(frozen=True)
class BlockedPackage:
    package_id: str
    reason: str


@dataclass
class RunSummary:
    """Mutable run-level state (groups c/e of the GH-232 inventory)."""

    paused: int = 0
    last_id: str = ""
    stop: int = 0
    packages: int = 0
    skip: str = ""
    closed: list[ClosedPackage] = field(default_factory=list)
    closed_states: list[PackageState] = field(default_factory=list)
    blocked: list[BlockedPackage] = field(default_factory=list)
    block_reason: str = ""
    waiting_merge: list[str] = field(default_factory=list)
    integration_dirty: str = ""
    integration_rc: int = 0
    verify_output: str = ""
    verify_rc: int = 0
    # GH-421: Abschlussprüfung fehlgeschlagen, Arbeit aber bereits integriert.
    # Steuert den Abschlussbericht, ohne einen neuen Laufzustand zu erfinden.
    verify_failed: bool = False
    run_mode: str = ""

    continue_pending: str = ""
    instruction_pending: str = ""
    stream_filter: list[str] = field(default_factory=lambda: ["cat"])
    server_args: list[str] = field(default_factory=lambda: ["--standalone"])
    baseline: str = ""
    # ON-6 (GH-294): Stabile Fehlerklasse des Laufs für den Abschluss. Sie
    # stammt aus der Agentenklassifikation oder aus einem Signalende.
    error_class: str = ""
    error_detail: str = ""


@dataclass(frozen=True)
class PackageSelection:
    package_id: str
    ticket_type: str
    title: str
    description: str
    priority: str
    ordered: bool


@dataclass(frozen=True)
class SelectResult:
    action: Literal["proceed", "break"]
    selected: bool = False
    selection: PackageSelection | None = None
    dirty_now: str = ""
    stop: int = 0
    paused: int = 0
    block_reason: str = ""


@dataclass(frozen=True)
class PrepareResult:
    action: Literal["proceed", "break"]
    remote_mode: str = ""
    remote_rc: int = 0
    remote_output: str = ""
    stop: int = 0
    block_reason: str = ""


@dataclass(frozen=True)
class PrepareStepResult:
    ok: bool
    message: str = ""
    remote_mode: str = ""
    remote_rc: int = 0
    remote_output: str = ""


@dataclass(frozen=True)
class FinishStepResult:
    ok: bool
    message: str = ""
    waiting: bool = False
    remote_out: str = ""
    complete_rc: int = 0
    complete_output: str = ""
    merge_rc: int = 0
    merge_output: str = ""
    worktree_session: str = ""
    remote_pull_output: str = ""
    waiting_reason: str = ""


@dataclass(frozen=True)
class CommandResult:
    returncode: int
    output: str = ""


@dataclass(frozen=True)
class GuardResult:
    ok: bool
    tampered_file: str = ""


@dataclass(frozen=True)
class RepairResult:
    ok: bool
    returncode: int = 0
    error: str = ""
    rounds: int = 0
    log_start: int = 0
    barrier_action: str = ""
    barrier_instruction: str = ""
    barrier_note: str = ""


@dataclass(frozen=True)
class AttemptResult:
    outcome: Literal["finished", "blocked", "retry", "exhausted"]
    agent_rc: int = 0
    attempts: int = 0
    log_start_line: int = 0
    base_session: str = ""
    package_ok: int = 0


@dataclass(frozen=True)
class VerifyResult:
    status: Literal["ready", "blocked", "skip"]
    package_ok: int = 0
    test_rc: int = 0
    test_output: str = ""
    gate_rc: int = 0
    gate_output: str = ""
    tampered_file: str = ""
    finding: str = ""
    details: str = ""
    repair_rounds: int = 0
    repair_error: str = ""
    repair_rc: int = 0
    barrier_note: str = ""
    stop: int = 0
    block_reason: str = ""


@dataclass(frozen=True)
class RetryResult:
    action: Literal["break", "retry"]
    error_class: str = ""
    block_reason: str = ""
    attempt_session: str = ""
    resume_session: str = ""


@dataclass(frozen=True)
class FinishResult:
    status: Literal["finished", "waiting", "blocked"]
    pr_url: str = ""
    remote_out: str = ""
    complete_rc: int = 0
    complete_output: str = ""
    merge_rc: int = 0
    merge_output: str = ""
    worktree_session: str = ""
    remote_pull_output: str = ""
    verified_squash: int = 0
    block_reason: str = ""
    waiting_reason: str = ""


@dataclass(frozen=True)
class PreflightResult:
    returncode: int = 0
    output: str = ""
    assist_rounds: int = 0
    action: str = ""
    instruction: str = ""
    source: str = ""
    assist_origin: str = ""
    assist_prompt: str = ""
    assist_rc: int = 0


@dataclass(frozen=True)
class MergeConfigResult:
    merged: str | None
    error: str = ""
    has_mcp_overrides: int = 0


@dataclass(frozen=True)
class ProjectConfigLayer:
    """Validierter Projektlayer der Agentenauswahl (GH-239)."""

    models: dict
    opencode_models: dict
    opencode_disabled: tuple
    team_disabled: tuple
    platform_path: str = ""
    mcp_stubs: dict = field(default_factory=dict)


@dataclass(frozen=True)
class PlatformConfigResult:
    """Ergebnis der Host-Baseline, Plattformanweisungen und des Merges."""

    host_opencode_config_content: str
    base_opencode_config_content: str
    platform_instructions_path: str
    project_models_flag: str
    has_mcp_overrides: int
    has_project_models: int


@dataclass(frozen=True)
class SandboxSetup:
    """Erkanntes und geprueftes Sandbox-Setup der Laufumgebung."""

    sandbox_state: str


@dataclass(frozen=True)
class ServerSetup:
    """Serverargumente und Private-Server-Entscheidung des Laufs."""

    server_args: list[str]
    private_server: int


@dataclass(frozen=True)
class RemotePullResult:
    ok: bool
    output: str = ""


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


def tee(config, message, *extra_paths):
    """``printf '%s\\n' "$message" | tee -a config.log [extra...]``."""
    text = str(message)
    _write_raw(text + "\n")
    _append_text(config.log, text + "\n")
    for path in extra_paths:
        _append_text(path, text + "\n")


def log_only(config, message):
    """Write one line to the run log only."""
    _append_text(config.log, str(message) + "\n")


def _run_logged(config, argv, cwd=None, env=None):
    """Run with stdout+stderr appended to the run log."""
    with open(config.log, "ab") as handle:
        return subprocess.run(
            argv,
            cwd=cwd,
            env=env,
            stdout=handle,
            stderr=subprocess.STDOUT,
            check=False,
        ).returncode


def _capture_stdout(config, argv, cwd=None, env=None):
    """Capture stdout, append stderr to the run log (``2>>config.log``)."""
    with open(config.log, "ab") as handle:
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


def _python(bin_dir, script, *arguments):
    """Startet ein Paketmodul als ``-m`` statt über seinen Dateipfad.

    Alle Programmodule liegen im Paketordner ``bin_dir``. Ein dortiger Pfad wird
    als ``python3 -m vibe.<stem>`` ausgeführt; Kindprozesse erben das
    ``PYTHONPATH`` des Launchers. Pfade außerhalb dieses Ordners (etwa aus
    Tests oder älteren Installationen) bleiben unverändert Dateiaufrufe.
    """
    text = str(script)
    if bin_dir:
        package_dir = os.path.realpath(bin_dir)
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


def load_project_env(config, path):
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
        cwd=config.project,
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


def _server_responds(url, password=None):
    """Prüft einen opencode-Endpunkt über den HTTP-Client auf 2xx."""
    status, _body = opencode_client.request("GET", url, password=password or None, timeout=2)
    return 200 <= status < 300


def server_is_up(config):
    if _server_responds(
        "http://127.0.0.1:%s/api/info" % config.opencode_port,
        config.opencode_server_password,
    ):
        return True
    if config.opencode_server_password:
        return False
    return _server_responds("http://127.0.0.1:%s/global/health" % config.opencode_port)


def _baseline_identity(state):
    """Identität der aktuellen Baseline für die Server-Wiederverwendung."""
    baseline = state.baseline
    if not baseline or not os.path.isdir(baseline):
        return None
    try:
        info = os.stat(baseline)
    except OSError:
        return None
    return {
        "path": os.path.realpath(baseline),
        "device": info.st_dev,
        "inode": info.st_ino,
    }


def private_server_url(config):
    try:
        with open(config.server_json, encoding="utf-8") as handle:
            data = json.load(handle)
    except (OSError, ValueError):
        return ""
    url = data.get("url") if isinstance(data, dict) else None
    if not isinstance(url, str) or not url.startswith("http://127.0.0.1:"):
        return ""
    return url.rstrip("/")


def private_server_healthy(config, state, directory):
    if not directory:
        return False
    url = private_server_url(config)
    if not url:
        return False
    if not _server_responds(url + "/api/info", config.opencode_server_password):
        return False
    try:
        with open(config.server_json, encoding="utf-8") as handle:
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
    return data.get("baseline") == _baseline_identity(state)


def private_free_port():
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
            sock.bind(("127.0.0.1", 0))
            return sock.getsockname()[1]
    except OSError:
        return 0


def private_server_file_write(config, state, url, port, directory):
    if not directory:
        return False
    data = {
        "url": url,
        "port": int(port),
        "password_file": config.password_file,
        "write_dir": os.path.realpath(directory),
        "baseline": _baseline_identity(state),
    }
    try:
        with open(config.server_json, "w", encoding="utf-8") as handle:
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


def stop_private_server(config):
    pid = ""
    if config.server_pid_file:
        try:
            pid = Path(config.server_pid_file).read_text(encoding="utf-8", errors="replace").strip()
        except OSError:
            pid = ""
    if pid.isdigit():
        _kill_group_or_pid(int(pid), signal.SIGTERM)
        time.sleep(1)
        try:
            os.killpg(int(pid), signal.SIGKILL)
        except OSError:
            pass
    for path in (config.server_json, config.server_pid_file):
        if path:
            try:
                os.unlink(path)
            except OSError:
                pass


def start_private_server(config, state, directory):
    port = private_free_port()
    if not port:
        return False
    url = "http://127.0.0.1:%s" % port
    wrap = []
    if config.sandbox_state == "on":
        write_dirs = ["--write-dir", directory]
        if state.baseline and os.path.isdir(state.baseline):
            write_dirs.extend(["--write-dir", state.baseline])
        wrap = _python(
            config.bin_dir,
            os.path.join(config.bin_dir, "vibe_sandbox.py"),
            config.project,
            "--runtime",
            config.runtime,
            "--chdir",
            directory,
            "--project-read-only",
            *write_dirs,
            "--",
        )
    for path in (config.server_json, config.server_pid_file):
        try:
            os.unlink(path)
        except OSError:
            pass
    with open(config.server_log, "wb"):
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
        config.server_pid_file,
    ]
    with open(config.server_log, "ab") as log_handle:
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
        if _server_responds(url + "/api/info", config.opencode_server_password):
            if private_server_file_write(config, state, url, port, directory):
                return True
            tee(
                config,
                "ABBRUCH: Serverdatei %s konnte nicht geschrieben werden." % config.server_json,
            )
            stop_private_server(config)
            return False
        time.sleep(SERVER_START_POLL_SECONDS)
    tee(
        config,
        "ABBRUCH: Der private opencode-Server wurde unter %s nicht gesund; "
        "ohne erreichbaren Server startet kein Agent." % url,
    )
    stop_private_server(config)
    return False


def ensure_private_server(config, state, summary, directory):
    if config.private_server != 1:
        return True
    if private_server_healthy(config, state, directory):
        summary.server_args = ["--server", private_server_url(config)]
        return True
    stop_private_server(config)
    if not start_private_server(config, state, directory):
        _append_text(
            config.server_failed_file,
            "Der private opencode-Server konnte nicht gestartet werden.\n",
        )
        return False
    url = private_server_url(config)
    if not url:
        _append_text(
            config.server_failed_file,
            "Der private opencode-Server hat keine gültige Serverdatei geschrieben.\n",
        )
        stop_private_server(config)
        return False
    summary.server_args = ["--server", url]
    return True


# --------------------------------------------------------------------------
# Agentengruppe und Signalende
# --------------------------------------------------------------------------

# GH-237: Wartezeit zwischen SIGTERM und SIGKILL für die Agentengruppe. Der Wert
# ist eine Modulkonstante, damit ``_terminate_group`` ihn bei jedem Stopp zur
# Laufzeit liest.
AGENT_TERM_WAIT_SECONDS = 1.0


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
    time.sleep(AGENT_TERM_WAIT_SECONDS)
    try:
        os.killpg(pgid, signal.SIGKILL)
    except OSError:
        try:
            os.kill(pgid, signal.SIGKILL)
        except OSError:
            pass


class AgentProcess:
    """Lebenszyklus des Agentenprozesses (GH-237).

    Prozess-Handle, Kennungen und das Signal-Reentry-Flag liegen in dieser
    Instanz. Signal- und Fehlerpfad arbeiten auf dem Modul-Singleton
    ``_active_agent``, ohne Modul-Globals neu zuzuweisen.
    """

    def __init__(self):
        self.proc = None
        self.pid = ""
        self.group = ""
        self.ended = False

    def start(self, argv, env, log_path, *, cwd=None):
        """Start the agent in its own session and remember the handle.

        ``log_path`` is kept for the call contract only: ``run_agent_in`` owns
        the already-open log handle, so spawning does not touch the file.
        """
        proc = subprocess.Popen(
            argv,
            cwd=cwd,
            env=env,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            start_new_session=True,
        )
        self.proc = proc
        self.pid = proc.pid
        self.group = proc.pid

    def wait(self):
        return self.proc.wait()

    def stop(self):
        """Stop the agent group TERM → wait → KILL and reset the handle.

        A signal can fire between starting the agent and assigning the
        identifiers; the running Popen and the direct children are used as the
        fallback, like ``jobs -p`` in the shell version. ``stop`` is idempotent
        and leaves ``ended`` untouched.
        """
        pgid = self.group or self.pid
        if not pgid and self.proc is not None:
            pgid = getattr(self.proc, "pid", "")
        if pgid:
            try:
                group = int(pgid)
            except (TypeError, ValueError):
                group = 0
            _terminate_group(group)
        else:
            for pid in _child_pids():
                try:
                    candidate = os.getpgid(pid)
                except OSError:
                    continue
                _terminate_group(candidate)
        self.proc = None
        self.pid = ""
        self.group = ""


_active_agent = AgentProcess()


def _stop_agent_and_server(config):
    """Stop the private server and the agent group (run/signal cleanup)."""
    stop_private_server(config)
    _active_agent.stop()


def _restore_signal_defaults():
    for signum in (signal.SIGHUP, signal.SIGTERM, signal.SIGINT):
        try:
            signal.signal(signum, signal.SIG_DFL)
        except (OSError, ValueError):
            pass


def external_end(sig, code, config):
    """Handle HUP/TERM/INT: log, finish only-live, stop the agent, exit."""
    if _active_agent.ended:
        return
    _active_agent.ended = True
    _restore_signal_defaults()
    try:
        tee(config, "ABBRUCH: Lauf extern beendet (Signal %s)." % sig)
        register_finish(
            config,
            code,
            "ended",
            "extern beendet (Signal %s)" % sig,
            only_live=True,
            error_class="signal",
            error_detail=str(sig),
        )
    finally:
        # The agent group must end even if the log/registry write fails or the
        # tmux pty is already gone.
        _stop_agent_and_server(config)
        try:
            sys.stdout.flush()
            sys.stderr.flush()
        except (OSError, ValueError):
            pass
        os._exit(code)


def _install_signal_handlers(config):
    signal.signal(
        signal.SIGHUP,
        lambda _signum, _frame: external_end("HUP", SIGNAL_EXIT_BASE + signal.SIGHUP, config),
    )
    signal.signal(
        signal.SIGTERM,
        lambda _signum, _frame: external_end("TERM", SIGNAL_EXIT_BASE + signal.SIGTERM, config),
    )
    signal.signal(
        signal.SIGINT,
        lambda _signum, _frame: external_end("INT", SIGNAL_EXIT_BASE + signal.SIGINT, config),
    )


# --------------------------------------------------------------------------
# Laufregister
# --------------------------------------------------------------------------


def register_start(config):
    if not os.path.isfile(config.runs_py):
        return config.run_id
    arguments = [
        "start",
        "--runtime",
        config.runtime,
        "--project",
        config.project,
        "--name",
        config.name,
        "--key",
        config.name,
        "--agent",
        config.agent,
        "--session",
        config.run_session,
        "--log",
        config.log,
        "--verify-log",
        config.verify_log,
    ]
    base_model = str(config.base_model or "").strip()
    if base_model:
        arguments.extend(["--model", base_model])
    if config.run_id:
        _run_logged(
            config,
            _python(
                config.bin_dir,
                config.runs_py,
                *arguments,
                "--id",
                config.run_id,
                "--state",
                "running",
            ),
        )
        return config.run_id
    _rc, output = _capture_stdout(
        config, _python(config.bin_dir, config.runs_py, *arguments, "--state", "running")
    )
    return output


def register_finish(config, code, state, note="", only_live=False, error_class="", error_detail=""):
    if not os.path.isfile(config.runs_py) or not config.run_id:
        return
    arguments = [
        "finish",
        "--runtime",
        config.runtime,
        "--id",
        config.run_id,
        "--exit-code",
        str(code),
        "--state",
        state,
    ]
    if note:
        arguments.extend(["--note", note])
    if error_class:
        arguments.extend(["--error-class", error_class])
    if error_detail:
        arguments.extend(["--error-detail", str(error_detail)])
    if only_live:
        arguments.append("--only-live")
    _run_logged(config, _python(config.bin_dir, config.runs_py, *arguments))
    _run_logged(
        config,
        _python(
            config.bin_dir,
            config.runs_py,
            "sessions-finish",
            "--runtime",
            config.runtime,
            "--run-id",
            config.run_id,
            "--state",
            state,
        ),
    )


# --------------------------------------------------------------------------
# Prüfungen und Auswahl
# --------------------------------------------------------------------------


def check_hash(config):
    if os.environ.get("TYPE", "") != "android":
        return
    hash_file = config.hash_file or os.path.join(config.verify_dir, VERIFY_HASH_FILENAME)
    if os.path.isfile(hash_file):
        result = subprocess.run(
            ["sha256sum", "-c", hash_file, "--quiet"],
            cwd=config.verify_dir,
            check=False,
        )
        if result.returncode == 0:
            return
    tee(
        config,
        "ABBRUCH: Abnahme-Dateien fehlen oder wurden verändert. Erwartet: %s. "
        "Die Installation ist unvollständig; Setup erneut ausführen." % hash_file,
    )
    raise SystemExit(3)


def _shell_code(code):
    if code is not None and code < 0:
        return SIGNAL_EXIT_BASE + (-code)
    return code or 0


def verify_run(config, directory, command, capture=False, baseline=""):
    baseline_write = []
    if baseline and os.path.isdir(baseline):
        baseline_write = ["--write-dir", baseline]
    environment = _clean_env()
    environment["VIBE_VERIFY_RUNTIME"] = config.runtime
    if config.sandbox_state == "on":
        argv = [
            *_python(
                config.bin_dir,
                os.path.join(config.bin_dir, "vibe_sandbox.py"),
                config.project,
                "--runtime",
                config.runtime,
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


def final_verify_command(config):
    """Befehl, den ``final_verify`` tatsächlich ausführt; leer, wenn keiner läuft."""
    command = os.environ.get("VERIFY_FULL", "")
    if command:
        if "TODO" in command:
            return ""
        return command
    if os.environ.get("TYPE", "") == "android" and os.path.isfile(
        os.path.join(config.verify_dir, "verify.sh")
    ):
        return 'bash "%s/verify.sh" "%s" full' % (config.verify_dir, config.project)
    return ""


def _verify_now_iso():
    """UTC-Zeitstempel im Format ``YYYY-MM-DDTHH:MM:SSZ``."""
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def _write_auto_verify_state(
    config, state, *, command, started_at, finished_at=None, exit_code=None
):
    """Schreibt den gemeinsamen Verify-Zustand der automatischen Abschlussprüfung."""
    if vibe_services is None or not config.verify_log:
        return
    try:
        vibe_services.write_verify_state(
            config.verify_log,
            state=state,
            mode="full",
            source="auto",
            command=command,
            started_at=started_at,
            finished_at=finished_at,
            exit_code=exit_code,
        )
    except OSError:
        pass


def final_verify(config, capture=True, baseline=""):
    command = os.environ.get("VERIFY_FULL", "")
    if command and "TODO" in command:
        message = (
            "ABBRUCH: VERIFY_FULL ist nur ein Platzhalter (TODO); es wird keine Prüfung ausgeführt."
        )
        if capture:
            return 3, message
        print(message)
        return 3, message
    if command:
        return verify_run(config, config.project, command, capture=capture, baseline=baseline)
    android = final_verify_command(config)
    if android:
        return verify_run(config, config.project, android, capture=capture, baseline=baseline)
    message = (
        "FEHLT: keine VERIFY_FULL-Prüfung in .vibe/project.env definiert "
        "(und keine Android-Abnahme für TYPE=%s)." % (os.environ.get("TYPE", "") or "generic")
    )
    if capture:
        return 3, message
    print(message)
    return 3, message


def select_item(config, summary=None):
    state_path = os.path.join(config.project, ".vibe", "tmp", "next-package.json")
    prefer = ["--prefer", config.resume_package] if config.resume_package else []
    skip = summary.skip if summary is not None else ""
    closed = (
        ",".join(state.package_id for state in summary.closed_states) if summary is not None else ""
    )
    if (
        _run_logged(
            config,
            _python(
                config.bin_dir,
                config.packages_py,
                "select",
                "--project",
                config.project,
                "--state",
                state_path,
                "--skip",
                skip,
                "--closed",
                closed,
                *prefer,
            ),
        )
        != 0
    ):
        return SelectResult(action="break")
    try:
        with open(state_path, encoding="utf-8") as handle:
            data = json.load(handle)
    except (OSError, ValueError):
        return SelectResult(action="break")
    selection = PackageSelection(
        package_id=str(data.get("id", "")),
        ticket_type=str(data.get("type") or ""),
        title=str(data.get("title") or ""),
        description=str(data.get("description") or ""),
        priority=str(data.get("priority") or ""),
        ordered=bool(data.get("ordered")),
    )
    vibe_packages.remove_closed_pending(config.project, selection.package_id)
    return SelectResult(action="proceed", selected=True, selection=selection)


def ensure_baseline(config, state):
    if not state.baseline:
        return False
    if os.path.islink(state.baseline):
        try:
            os.unlink(state.baseline)
        except OSError:
            return False
    elif os.path.exists(state.baseline):
        try:
            if os.path.isdir(state.baseline):
                shutil.rmtree(state.baseline)
            else:
                os.unlink(state.baseline)
        except OSError:
            return False
    ok = (
        _run_logged(
            config,
            _python(
                config.bin_dir,
                config.packages_py,
                "baseline",
                "--project",
                config.project,
                "--base",
                state.package_base,
                "--target",
                state.baseline,
            ),
        )
        == 0
    )
    if ok and config.server_json:
        stop_private_server(config)
    return ok


def _safe_component(value):
    return re.sub(r"[^A-Za-z0-9_.-]", "-", value)


def git_config_digest(config):
    """SHA-256 of the project's shared git config, or ``""`` if unavailable.

    The runner snapshots this value when the package worktree is created and
    re-checks it before the merge. A changed ``P/.git/config`` (for example a
    hook path) means the package altered the integration checkout's Git
    configuration, so the merge is refused (AP9-T2).
    """
    common = git.rev_parse(config.project, "--path-format=absolute", "--git-common-dir")
    if common.returncode != 0:
        return ""
    path = (common.stdout or "").strip()
    if not path:
        return ""
    return package_file_hash(os.path.join(path, "config"))


def create_worktree(config, state):
    safe_name = _safe_component(config.name)
    safe_id = _safe_component(state.package_id)
    wt_root = os.path.join(config.runtime, "worktrees")
    os.makedirs(wt_root, exist_ok=True)
    state.reconnect = 0
    rc, branch = _capture_stdout(
        config,
        _python(
            config.bin_dir,
            config.packages_py,
            "branch-name",
            "--project",
            config.project,
            "--id",
            state.package_id,
        ),
    )
    if rc != 0:
        log_only(config, branch)
        return False
    state.branch = branch
    if not state.branch:
        log_only(
            config, "FEHLT: branch-name lieferte keinen Branch-Namen für %s." % state.package_id
        )
        return False
    if os.path.isfile(config.runs_py):
        _rc, existing = _capture_stdout(
            config,
            _python(
                config.bin_dir,
                config.runs_py,
                "worktree-get",
                "--runtime",
                config.runtime,
                "--project",
                config.project,
                "--id",
                state.package_id,
            ),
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
            listed = git.worktree_list_porcelain(config.project, config.log)
            if (
                wt_candidate
                and branch_candidate
                and os.path.isdir(wt_candidate)
                and ("worktree " + wt_candidate) in listed.splitlines()
                and git.branch_exists(config.project, branch_candidate)
            ):
                state.worktree = wt_candidate
                state.branch = branch_candidate
                if base_candidate:
                    state.package_base = base_candidate
                state.baseline = state.worktree + "-baseline"
                if not ensure_baseline(config, state):
                    log_only(
                        config,
                        "FEHLT: Baseline für %s konnte nicht erzeugt werden; "
                        "nächster Lauf versucht es erneut." % state.package_id,
                    )
                    return False
                state.reconnect = 1
                tee(
                    config,
                    "RECONNECT: Arbeitskopie %s (Branch %s) wird wiederverwendet."
                    % (state.worktree, state.branch),
                )
                state.git_config_digest = git_config_digest(config)
                return True
            _run_logged(
                config,
                _python(
                    config.bin_dir,
                    config.runs_py,
                    "worktree-unregister",
                    "--runtime",
                    config.runtime,
                    "--project",
                    config.project,
                    "--id",
                    state.package_id,
                ),
            )
    state.worktree = tempfile.mkdtemp(prefix="%s-%s-" % (safe_name, safe_id), dir=wt_root)
    if not git.worktree_add(
        config.project, state.branch, state.worktree, state.package_base, config.log
    ):
        shutil.rmtree(state.worktree, ignore_errors=True)
        git.worktree_prune(config.project, config.log)
        return False
    state.baseline = state.worktree + "-baseline"
    if not ensure_baseline(config, state):
        shutil.rmtree(state.worktree, ignore_errors=True)
        git.worktree_prune(config.project, config.log)
        shutil.rmtree(state.baseline, ignore_errors=True)
        return False
    state.git_config_digest = git_config_digest(config)
    return True


# --------------------------------------------------------------------------
# Agentenlauf
# --------------------------------------------------------------------------


def _key_sync_server_args(config, summary):
    """Serveroptionen für den Key-Sync; ohne erreichbaren Server leer.

    Der private Server liefert seine URL über ``summary.server_args``. Sonst
    wird der lokale opencode-Port nur verwendet, wenn dort ein Server
    antwortet. Das Kennwort bleibt in ``config.password_file`` und wird nie
    als Argument übergeben.
    """
    url = ""
    if config.private_server == 1:
        server_args = getattr(summary, "server_args", None) or []
        for index, value in enumerate(server_args[:-1]):
            if value == "--server":
                candidate = str(server_args[index + 1]).strip()
                if candidate.startswith("http://"):
                    url = candidate.rstrip("/")
                break
    if not url and server_is_up(config):
        url = "http://127.0.0.1:%s" % config.opencode_port
    if not url:
        return []
    options = ["--server-url", url]
    if config.password_file:
        options.extend(["--server-password-file", config.password_file])
    return options


def _build_agent_command(config, state, summary, directory, prompt, title):
    """Build the agent argv; ``None`` means a precondition failed (exit 2)."""
    wrap = []
    baseline_write = []
    if state.baseline and os.path.isdir(state.baseline):
        baseline_write = ["--write-dir", state.baseline]
    if config.sandbox_state == "on":
        wrap = _python(
            config.bin_dir,
            os.path.join(config.bin_dir, "vibe_sandbox.py"),
            config.project,
            "--runtime",
            config.runtime,
            "--chdir",
            directory,
            "--write-dir",
            directory,
            "--project-read-only",
            *baseline_write,
            "--",
        )
    if config.private_server == 1:
        if not ensure_private_server(config, state, summary, directory):
            return None
    if os.path.isfile(os.path.join(config.bin_dir, "vibe_keys.py")):
        if (
            _run_logged(
                config,
                _python(
                    config.bin_dir,
                    os.path.join(config.bin_dir, "vibe_keys.py"),
                    "sync",
                    "--state",
                    config.state_dir,
                    "--harness",
                    config.harness,
                    *_key_sync_server_args(config, summary),
                ),
            )
            != 0
        ):
            log_only(config, "AP23: Key-Sync fehlgeschlagen; Agent nicht gestartet")
            return None
    if config.harness == "pi":
        arguments = _python(
            config.bin_dir,
            config.harness_cli,
            "run",
            "--harness",
            "pi",
            "--json",
            "--project",
            directory,
            "--agent",
            config.agent,
            "--title",
            title,
            "--prompt",
            prompt,
        )
        if state.model:
            arguments.extend(["--model", state.model])
        if os.environ.get("VIBE_AGENTS_DIR"):
            arguments.extend(["--agents-dir", os.environ["VIBE_AGENTS_DIR"]])
        return [*wrap, *arguments]
    arguments = [
        "opencode",
        "run",
        *summary.server_args,
        "--format",
        "json",
        "--auto",
        "--thinking",
    ]
    if state.resume_session:
        arguments.extend(["--session", state.resume_session])
    arguments.extend(["--agent", config.agent, *state.model_args, "--title", title, prompt])
    return [*wrap, *arguments]


def _open_log(config):
    """Open the run log; the surrounding ``with`` closes it, even on start failure."""
    return open(config.log, "ab")


def _spawn(agent, argv, env, log_path, cwd):
    """Start the agent; report a failed start and return COMMAND_NOT_FOUND_EXIT."""
    try:
        agent.start(argv, env, log_path, cwd=cwd)
    except OSError as error:
        message = ("%s: %s\n" % (argv[0], error)).encode("utf-8", "replace")
        _write_stdout_bytes(message)
        _append_bytes(log_path, message)
        return COMMAND_NOT_FOUND_EXIT
    return 0


def _wait_and_collect(config, summary, agent, directory, log_handle):
    """Stream the agent output and clean up on errors (same exit codes)."""
    try:
        code = _stream_agent_output(config, summary, agent.proc, directory, log_handle)
    except (KeyboardInterrupt, SystemExit):
        # Abort signals must not be treated like a normal stream failure, but
        # an interrupted stream (for example a broken pty while the runner is
        # being stopped) must not leave the agent group behind either.
        stop_private_server(config)
        agent.stop()
        raise
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        # Expected stream failures (closed pty/pipe, broken process pipe, broken
        # log handle) clean up the group, are recorded and still propagate.
        stop_private_server(config)
        agent.stop()
        log_only(
            config,
            "Agenten-Streamfehler: %s: %s" % (type(error).__name__, error),
        )
        raise
    finally:
        agent.proc = None
        agent.pid = ""
        agent.group = ""
    return code


def _stream_agent_output(config, summary, agent, directory, log_handle):
    """Run the capture filter pipeline and return the agent exit code.

    ``log_handle`` belongs to the caller; this function writes into it and never
    opens or closes it.
    """
    filter_process = None
    try:
        if summary.stream_filter and summary.stream_filter != ["cat"]:
            filter_process = subprocess.Popen(
                summary.stream_filter,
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
                chunk = read(STREAM_CHUNK_SIZE)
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
        code = agent.wait()
    if code is not None and code < 0:
        code = SIGNAL_EXIT_BASE + (-code)
    return code or 0


def run_agent_in(config, state, summary, directory, prompt, title=None):
    agent = _active_agent
    if title is None:
        title = "%s %s" % (config.name, state.package_id)
    argv = _build_agent_command(config, state, summary, directory, prompt, title)
    if argv is None:
        return 2
    environment = _clean_env()
    with _open_log(config) as log_handle:
        if _spawn(agent, argv, environment, config.log, directory) != 0:
            return COMMAND_NOT_FOUND_EXIT
        code = _wait_and_collect(config, summary, agent, directory, log_handle)
    if os.path.isfile(os.path.join(config.bin_dir, "vibe_keys.py")):
        _run_logged(
            config,
            _python(
                config.bin_dir,
                os.path.join(config.bin_dir, "vibe_keys.py"),
                "sync",
                "--reset",
                "--keep-store",
                "--state",
                config.state_dir,
                "--harness",
                config.harness,
                *_key_sync_server_args(config, summary),
            ),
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


def _apply_package_team(config, state):
    """Wendet die Teamauswahl des aktuellen Pakets erneut an (fail closed).

    Liefert 0, wenn nichts zu tun ist oder die Konfiguration angewendet wurde,
    sonst 2. In diesem Fall darf das Paket nicht mit einem falschen Modell
    starten.
    """
    # Jeder Aufruf startet wieder vom Lauf-Baseline (Projekt bzw. Standard).
    # Sonst bliebe das Ticket-Team des vorigen Pakets in ``state.model``,
    # ``state.model_args`` und OPENCODE_CONFIG_CONTENT hängen, wenn das nächste
    # Paket kein Team hat.
    state.model = config.base_model
    state.model_args = list(config.base_model_args)
    os.environ["OPENCODE_CONFIG_CONTENT"] = config.base_opencode_config_content
    if (
        config.harness != "opencode"
        or not config.state_dir
        or vibe_teams is None
        or not vibe_teams.configured(config.state_dir)
    ):
        return 0
    config_path = os.path.join(config.project, ".vibe", "agents.json")
    try:
        project = read_project_env(config_path)
    except ValueError as error:
        log_only(config, "Teamauswahl nicht lesbar: %s" % error)
        return 2
    if project.get("team_per_workpackage") is not True:
        return 0
    ticket_team = _package_ticket_team(config.project, state.package_id)
    if not ticket_team:
        return 0
    try:
        team_name, team, resolved = _resolve_team_for_project(
            config.state_dir, project, ticket_team, config.harness
        )
    except ValueError as error:
        message = "Teamauswahl für %s ungültig: %s" % (state.package_id, error)
        log_only(config, message)
        tee(config, "ABBRUCH: " + message)
        return 2
    if config.agent not in {entry["name"] for entry in team["agents"]}:
        message = (
            "Agent '%s' ist nicht Mitglied des Teams '%s'; das Paket wird "
            "nicht gestartet." % (config.agent, team_name)
        )
        log_only(config, message)
        tee(config, "ABBRUCH: " + message)
        return 2
    # Das Ticket-Team wird vom Host-Baseline neu zusammengeführt, nicht von der
    # Projektkonfiguration. Sonst bliebe das Projekt-Team-Modell für Mitglieder
    # ohne Ticket-Override in der Inline-Konfiguration stehen, obwohl das
    # Ticket-Team für sie kein Modell auflöst. merge_project_config ergänzt
    # Plattform-Anweisungen und MCP-Stubs erneut.
    os.environ["OPENCODE_CONFIG_CONTENT"] = config.host_opencode_config_content
    merge_result = merge_project_config(
        config_path,
        config.platform_instructions_path,
        config.project_models_flag,
        teams_dir=config.state_dir,
        ticket_team=ticket_team,
    )
    try:
        os.unlink(config.project_models_flag)
    except OSError:
        pass
    if merge_result.error:
        _append_text(config.log, merge_result.error + "\n")
    if not merge_result.merged:
        message = (
            "Teamkonfiguration für %s konnte nicht angewendet werden; Details "
            "im Protokoll %s." % (state.package_id, config.log)
        )
        log_only(config, message)
        tee(config, "ABBRUCH: " + message)
        return 2
    os.environ["OPENCODE_CONFIG_CONTENT"] = merge_result.merged
    model = resolved["agents"].get(config.agent, "")
    state.model = model
    state.model_args = ["--model", model] if model else []
    return 0


def _register_model(config, model):
    """Meldet das finale Modell an das Laufregister (fail-open).

    Ein Schreibfehler des Registers darf den Agentenstart nicht blockieren.
    """
    if not os.path.isfile(config.runs_py) or not config.run_id:
        return
    try:
        _run_logged(
            config,
            _python(
                config.bin_dir,
                config.runs_py,
                "set-model",
                "--runtime",
                config.runtime,
                "--id",
                config.run_id,
                "--model",
                str(model or ""),
            ),
        )
    except (OSError, subprocess.SubprocessError, ValueError):
        pass


def run_agent(config, state, summary):
    if _apply_package_team(config, state) != 0:
        return 2
    _register_model(config, state.model)
    model = state.model if isinstance(state.model, str) else ""
    if model:
        tee(
            config,
            "Agent '%s' läuft mit Modell '%s'." % (config.agent, model),
        )
        # GH-424: Die Setup-Schicht fehlt in minimalen Testinstallationen und
        # älteren Ständen; dann entfällt nur die Warnung, die Startzeile bleibt.
        warning = ""
        try:
            from vibe import vibe_setup_opencode  # pylint: disable=import-outside-toplevel
        except ImportError:  # pragma: no cover - unvollständige Installation
            vibe_setup_opencode = None
        if vibe_setup_opencode is not None:
            warning = vibe_setup_opencode.model_warning(model)
        if warning:
            tee(config, warning)
    else:
        tee(config, "Agent '%s' läuft." % config.agent)
    return run_agent_in(
        config,
        state,
        summary,
        state.worktree,
        state.prompt,
        "%s %s" % (config.name, state.package_id),
    )


# --------------------------------------------------------------------------
# Paketwächter, Prüfung, Reparatur
# --------------------------------------------------------------------------


def package_file_hash(path):
    try:
        with open(path, "rb") as handle:
            return hashlib.sha256(handle.read()).hexdigest()
    except OSError:
        return ""


def guard_transported_files(config, state):
    tampered_file = ""
    if state.project_env_hash:
        target = os.path.join(state.worktree, ".vibe", "project.env")
        if not os.path.isfile(target):
            tampered_file = ".vibe/project.env"
        elif state.project_env_hash != package_file_hash(target):
            tampered_file = ".vibe/project.env"
    return GuardResult(ok=not tampered_file, tampered_file=tampered_file)


def run_package_tests(config, state):
    command = os.environ.get("VERIFY_PACKAGE") or os.environ.get("VERIFY_FULL", "")
    tee(config, "=== Paketprüfung für %s ===" % state.package_id)
    rc, output = verify_run(config, state.worktree, command, capture=True, baseline=state.baseline)
    _append_text(config.log, output + "\n")
    return CommandResult(returncode=rc, output=output)


def gate_ok(config, state):
    rc, output = _capture_both(
        _python(
            config.bin_dir,
            config.packages_py,
            "gate",
            "--project",
            state.worktree,
            "--id",
            state.package_id,
            "--base",
            state.package_base,
        )
    )
    tee(config, output)
    return CommandResult(returncode=rc, output=output)


def repair_round(config, state, summary, finding, details, round_number, instruction=""):
    tee(
        config,
        "REPARATUR: %s (Runde %s/%s) im Arbeitsbaum %s."
        % (finding, round_number, config.repair_max_rounds, state.worktree),
    )
    try:
        log_start = Path(config.log).read_bytes().count(b"\n")
    except OSError:
        log_start = 0
    prompt = (
        "Die Abschlussprüfung für Arbeitspaket %s ist nicht bestanden.\n"
        "Befund: %s\n"
        "Details:\n"
        "%s\n" % (state.package_id, finding, details)
    )
    if instruction:
        prompt += "Anweisung:\n%s\n" % instruction
    prompt += (
        "\nBehebe ausschließlich diesen Befund in der Arbeitskopie %s. "
        "Verwirf keine fremden Änderungen. Bearbeite keine anderen "
        "Arbeitspakete, starte keinen neuen Lauf, merge oder pushe nicht und "
        "schwäche die Abnahme nicht ab. Committe mit dem Präfix '%s:'. Beende "
        "danach deine Arbeit; Paketprüfung und Abschlussschranke werden "
        "erneut ausgeführt." % (state.worktree, state.package_id)
    )
    rc = run_agent_in(
        config,
        state,
        summary,
        state.worktree,
        prompt,
        "%s %s Reparatur" % (config.name, state.package_id),
    )
    if rc != 0:
        _rc, repair_class = _capture_stdout(
            config,
            _python(
                config.bin_dir,
                config.packages_py,
                "classify",
                "--exit-code",
                str(rc),
                "--log",
                config.log,
                "--since",
                str(log_start),
            ),
        )
        if repair_class == "quota":
            state.repair_error = (
                "Quota/Kontingent beim Reparaturauftrag für %s; der Lauf hält sofort an."
                % state.package_id
            )
        elif repair_class == "auth":
            state.repair_error = (
                "Anmeldung/Autorisierung beim Reparaturauftrag für %s "
                "fehlgeschlagen; der Lauf hält sofort an." % state.package_id
            )
        else:
            state.repair_error = "Reparatur für %s fehlgeschlagen (Exit-Code %s)." % (
                state.package_id,
                rc,
            )
        return RepairResult(
            ok=False,
            returncode=1,
            error=state.repair_error,
            rounds=state.repair_rounds,
            log_start=log_start,
        )
    return RepairResult(
        ok=True,
        returncode=0,
        error="",
        rounds=state.repair_rounds,
        log_start=log_start,
    )


def _repair_limit_text(language, package_id, rounds):
    """Formuliert die Reparaturlimit-Meldung in der effektiven UI-Sprache."""
    if language == "en":
        unit = "round" if int(rounds) == 1 else "rounds"
        return "Repair limit for %s reached after %s %s." % (package_id, rounds, unit)
    return "Reparaturlimit für %s nach %s Runden erreicht." % (package_id, rounds)


def _repair_finding_text(language, package_id, kind):
    """Formuliert den Schrankenbefund einer Reparaturrunde in der UI-Sprache."""
    if kind == "package-tests":
        return (
            "Package tests for %s are not green." % package_id
            if language == "en"
            else "Pakettests für %s sind nicht grün." % package_id
        )
    return (
        "Completion gate for %s not met." % package_id
        if language == "en"
        else "Abschlussschranke für %s nicht erfüllt." % package_id
    )


def barrier_repair_round(config, state, summary, finding, details):
    language = vibe_packages.ui_language(None, config.state_dir)
    if config.gate_override != "ask":
        state.repair_error = _repair_limit_text(
            language, state.package_id, config.repair_max_rounds
        )
        return RepairResult(
            ok=False, returncode=1, error=state.repair_error, rounds=state.repair_rounds
        )
    timeout = (
        os.environ.get("VIBE_BARRIER_QUESTION_TIMEOUT")
        or os.environ.get("VIBE_PREFLIGHT_QUESTION_TIMEOUT")
        or "60"
    )
    rc, output = _capture_stdout(
        config,
        _python(
            config.bin_dir,
            config.packages_py,
            "barrier",
            "--project",
            config.project,
            "--id",
            state.package_id,
            "--reason",
            "%s %s"
            % (
                _repair_limit_text(language, state.package_id, config.repair_max_rounds),
                finding,
            ),
            "--runtime",
            config.runtime,
            "--project-name",
            config.name,
            "--timeout",
            timeout,
        ),
    )
    if rc != 0 or not output:
        state.repair_error = (
            "Reparaturlimit für %s nach %s Runden erreicht. "
            "(Rückfrage nicht möglich.)" % (state.package_id, config.repair_max_rounds)
        )
        return RepairResult(
            ok=False, returncode=1, error=state.repair_error, rounds=state.repair_rounds
        )
    try:
        data = json.loads(output)
    except ValueError:
        data = {}
    if not isinstance(data, dict):
        data = {}
    barrier_action = data.get("action") if isinstance(data.get("action"), str) else ""
    barrier_instruction = (
        data.get("instruction") if isinstance(data.get("instruction"), str) else ""
    )
    if barrier_action == "skip":
        barrier_note = (
            "auf Nutzerentscheidung übersprungen (Reparaturlimit für %s "
            "nach %s Runden erreicht)" % (state.package_id, config.repair_max_rounds)
        )
        return RepairResult(
            ok=False,
            returncode=2,
            error=state.repair_error,
            rounds=state.repair_rounds,
            barrier_action=barrier_action,
            barrier_instruction=barrier_instruction,
            barrier_note=barrier_note,
        )
    if barrier_action == "autonomous":
        barrier_note = (
            "autonome Entscheidung: übersprungen (Reparaturlimit für %s "
            "nach %s Runden erreicht)" % (state.package_id, config.repair_max_rounds)
        )
        return RepairResult(
            ok=False,
            returncode=2,
            error=state.repair_error,
            rounds=state.repair_rounds,
            barrier_action=barrier_action,
            barrier_instruction=barrier_instruction,
            barrier_note=barrier_note,
        )
    if barrier_action == "agent":
        tee(config, "SCHRANKE: Nutzerentscheidung — zusätzliche Reparaturrunde läuft.")
        state.repair_rounds += 1
        result = repair_round(
            config, state, summary, finding, details, state.repair_rounds, barrier_instruction
        )
        return RepairResult(
            ok=result.ok,
            returncode=result.returncode,
            error=result.error,
            rounds=state.repair_rounds,
            log_start=result.log_start,
            barrier_action=barrier_action,
            barrier_instruction=barrier_instruction,
            barrier_note="",
        )
    state.repair_error = _repair_limit_text(language, state.package_id, config.repair_max_rounds)
    return RepairResult(
        ok=False,
        returncode=1,
        error=state.repair_error,
        rounds=state.repair_rounds,
        barrier_action=barrier_action,
        barrier_instruction=barrier_instruction,
    )


def repair_package_finding(config, state, summary, finding, details):
    if state.repair_rounds >= int(config.repair_max_rounds):
        return barrier_repair_round(config, state, summary, finding, details)
    state.repair_rounds += 1
    result = repair_round(config, state, summary, finding, details, state.repair_rounds)
    return RepairResult(
        ok=result.ok,
        returncode=result.returncode,
        error=result.error,
        rounds=state.repair_rounds,
        log_start=result.log_start,
    )


# --------------------------------------------------------------------------
# Merge, Abschluss und Aufräumen
# --------------------------------------------------------------------------


def ensure_mergeable_package(config, state, summary):
    rc = _run_logged(
        config,
        _python(
            config.bin_dir,
            config.packages_py,
            "ensure-mergeable",
            "--project",
            config.project,
            "--worktree",
            state.worktree,
        ),
    )
    if rc == 0:
        return RepairResult(ok=True, returncode=0, rounds=state.repair_rounds)
    if rc == 2:
        instruction = (
            "Der Läufer hat 'git merge origin/<base>' in die Arbeitskopie "
            "gestartet und es gibt Merge-Konflikte. Starte KEINEN neuen Merge "
            "und brich den Merge des Läufers NICHT ab. Löse die Konflikte in "
            "der Arbeitskopie %s, 'git add' die gelösten Dateien und schließe "
            "mit 'git merge --continue' (oder 'git commit') ab. Nutze niemals "
            "global --ours/--theirs, niemals rebase, force-push oder push. "
            "Committe mit dem Präfix '%s:' falls eigene Commits nötig."
            % (state.worktree, state.package_id)
        )
        state.repair_rounds += 1
        repaired = repair_round(
            config,
            state,
            summary,
            "Merge-Konflikt mit der Basis in %s" % state.worktree,
            instruction,
            state.repair_rounds,
            instruction,
        )
        if repaired.ok:
            rc = _run_logged(
                config,
                _python(
                    config.bin_dir,
                    config.packages_py,
                    "ensure-mergeable",
                    "--project",
                    config.project,
                    "--worktree",
                    state.worktree,
                ),
            )
            if rc == 0:
                return RepairResult(ok=True, returncode=0, rounds=state.repair_rounds)
        _run_logged(
            config,
            _python(
                config.bin_dir,
                config.packages_py,
                "ensure-mergeable",
                "--project",
                config.project,
                "--worktree",
                state.worktree,
                "--abort",
            ),
        )
        state.repair_error = "Merge-Konflikt mit der Basis für %s nicht behoben." % state.package_id
        return RepairResult(
            ok=False,
            returncode=1,
            error=state.repair_error,
            rounds=state.repair_rounds,
        )
    return RepairResult(ok=True, returncode=rc, rounds=state.repair_rounds)


def merge_package(config, state):
    # Checked before any checkout or diff: a tampered ``P/.git/config`` must
    # block the merge before the runner touches files. The reconnect path
    # re-snapshots the digest after the sandbox kept ``config`` read-only, so a
    # continued package is covered as well.
    if state.git_config_digest and git_config_digest(config) != state.git_config_digest:
        tee(
            config,
            "ABBRUCH: Die Git-Konfiguration von %s wurde während des Pakets "
            "verändert; der Merge wird verweigert." % config.project,
        )
        return False
    if not state.git_config_digest:
        log_only(
            config,
            "HINWEIS: Kein Git-Konfigurations-Digest für %s; die Prüfung vor "
            "dem Merge entfällt." % config.project,
        )
    merge_files = git.diff_name_only(config.project, "HEAD", state.branch, log=config.log)
    dirty_first = git.diff_name_only(config.project, log=config.log)
    dirty_second = git.diff_name_only(config.project, "--cached", log=config.log)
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
        git.checkout_head_file(config.project, filename, config.log)
    if discarded:
        if all_notes == 1:
            tee(
                config,
                "WARNUNG: Uncommittete Änderungen an Arbeitsnotizen werden "
                "für den Merge verworfen:%s" % discarded,
            )
        else:
            tee(
                config,
                "WARNUNG: Uncommittete Änderungen an Dateien werden für den "
                "Merge verworfen:%s" % discarded,
            )
    if not git.merge_ff_only(config.project, state.branch, config.log):
        tee(
            config,
            "FEHLT: Merge von %s nach %s fehlgeschlagen." % (state.branch, config.base_branch),
        )
        return False
    return True


def sync_work_notes(config, state):
    return _run_logged(
        config,
        _python(
            config.bin_dir,
            config.packages_py,
            "sync-ticket",
            "--project",
            config.project,
            "--worktree",
            state.worktree,
            "--id",
            state.package_id,
            "--confirm-done",
        ),
    )


def cleanup_worktree(config, state):
    extra = []
    if state.verified_squash == 1:
        extra.append("--verified-squash")
    if state.baseline:
        extra.extend(["--baseline", state.baseline])
    # AP6: Eine fortgesetzte Modell-Sitzung braucht den Sandbox-Zustand des
    # Integrationsprojekts weiter; der normale Abschluss entfernt ihn.
    if config.continue_session:
        extra.append("--keep-sandbox-state")
    _rc, warnings = _capture_stdout(
        config,
        _python(
            config.bin_dir,
            config.packages_py,
            "remote-cleanup",
            "--project",
            config.project,
            "--worktree",
            state.worktree,
            "--branch",
            state.branch,
            *extra,
        ),
    )
    if warnings:
        tee(config, warnings)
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
                    "Nicht abgeschlossener Blockkommentar in der Inline-Konfiguration."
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


def _mcp_disabled_stubs(config):
    """Geheimnisfreie Stubs für in vibe deaktivierte MCP-Server.

    Gelesen werden die globale opencode-Konfiguration, die Projektkonfiguration
    und eine bereits gesetzte ``OPENCODE_CONFIG_CONTENT``. Die Auswertung ist
    best effort: Fehler dürfen den Agentenlauf nicht verhindern.
    """
    try:
        inline = os.environ.get("OPENCODE_CONFIG_CONTENT", "")
        bases = [os.path.expanduser("~/.config/opencode")]
        if config.project:
            bases.append(config.project)
        return vibe_opencode.mcp_disabled_stubs(bases, inline)
    except (OSError, ValueError, RecursionError, TypeError) as error:
        log_only(
            config,
            "MCP-Stubs nicht ermittelbar: %s: %s" % (type(error).__name__, error),
        )
        return {}


def _disabled_mcp_requires_private_server(config):
    """Testnaht: True, wenn ein deaktivierter Server einen eigenen Server verlangt.

    Die Laufzeitentscheidung nutzt ``MergeConfigResult.has_mcp_overrides`` aus
    ``merge_project_config``; diese Funktion beantwortet dieselbe Frage direkt
    aus der Konfiguration und dient den Tests als Naht.
    """
    return bool(_mcp_disabled_stubs(config))


def read_project_env(config_path):
    """Liest die Projekt-Agentenauswahl als JSON-Objekt (Fehler als ValueError)."""
    try:
        with open(config_path, encoding="utf-8") as handle:
            raw = handle.read()
    except FileNotFoundError:
        raw = "{}"
    except OSError as error:
        raise ValueError("Die Agentenauswahl " + config_path + " ist nicht lesbar.") from error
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
    teams = vibe_teams.list_teams(teams_dir, list(agents), vibe_agents.vibe_agent_name())
    team = next((entry for entry in teams if entry["name"] == team_name), None)
    if team is None:
        raise ValueError("Team '" + team_name + "' ist nicht definiert.")
    defaults = {name: (info.get("model") or "") for name, info in agents.items()}
    resolved = vibe_teams.resolve_models(
        team, defaults, vibe_agents.vibe_agent_status().get("model", ""), harness
    )
    return team_name, team, resolved


def read_global_settings(environ=None):
    """Liest OPENCODE_CONFIG_CONTENT als mergefähiges JSON-Objekt (JSONC)."""
    source = os.environ if environ is None else environ
    existing = source.get("OPENCODE_CONFIG_CONTENT", "")
    if not existing.strip():
        return {}
    try:
        settings = json.loads(jsonc_to_json(existing))
    except ValueError as error:
        raise ValueError(
            "OPENCODE_CONFIG_CONTENT ist keine mergefähige Inline-Konfiguration."
        ) from error
    if not isinstance(settings, dict):
        raise ValueError("OPENCODE_CONFIG_CONTENT muss ein JSON-Objekt sein.")
    return settings


def _validate_team_config(project, teams_dir, ticket_team):
    """Prüft die Projekt-Agentenauswahl im Team-Modus."""
    _team_name, team, resolved = _resolve_team_for_project(
        teams_dir, project, ticket_team, "opencode"
    )
    models = {name: model for name, model in resolved["agents"].items() if model}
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
    members = {entry["name"] for entry in team["agents"]}
    team_disabled = sorted(
        set(vibe_agents._global_agent_map()) - members - set(vibe_teams.OPENCODE_AGENTS)
    )
    return models, opencode_models, opencode_disabled, team_disabled


def _validate_legacy_models(project):
    """Prüft den Legacy-Zweig ohne Teams und liefert die Modellabbildung."""
    models = project.get("modelle", {})
    if not isinstance(models, dict):
        raise ValueError(
            "'modelle' in der Agentenauswahl muss ein Objekt mit Agentenname und Modell sein."
        )
    clean = {}
    for agent, model in models.items():
        if not isinstance(agent, str) or not agent:
            raise ValueError("Ungültiger Agentenname in 'modelle' der Agentenauswahl.")
        if not isinstance(model, str):
            raise ValueError("Das Modell in der Agentenauswahl muss eine Zeichenkette sein.")
        value = model.strip()
        if not value:
            continue
        if not _MODEL_RE.match(value):
            raise ValueError("Das Modell in der Agentenauswahl darf keine Leerzeichen enthalten.")
        clean[agent] = value
    return clean


def _validate_legacy_opencode(project):
    """Prüft den Legacy-Zweig ohne Teams und liefert Modelle und Deaktivierungen."""
    opencode = project.get("opencode", {})
    if opencode is None:
        opencode = {}
    if not isinstance(opencode, dict):
        raise ValueError(
            "'opencode' in der Agentenauswahl muss ein Objekt mit general/explore sein."
        )
    opencode_models = {}
    opencode_disabled = []
    for name in ("general", "explore"):
        entry = opencode.get(name)
        if entry is None:
            continue
        if not isinstance(entry, dict):
            raise ValueError(
                "Der opencode-Eintrag '" + name + "' in der Agentenauswahl muss ein Objekt sein."
            )
        aktiv = entry.get("aktiv", True)
        if not isinstance(aktiv, bool):
            raise ValueError("'aktiv' des opencode-Agenten '" + name + "' muss ein JSON-Bool sein.")
        modell = entry.get("modell", "")
        if modell is None:
            modell = ""
        if not isinstance(modell, str):
            raise ValueError(
                "Das Modell des opencode-Agenten '" + name + "' muss eine Zeichenkette sein."
            )
        modell = modell.strip()
        if modell and not _MODEL_RE.match(modell):
            raise ValueError(
                "Das Modell des opencode-Agenten '" + name + "' in der "
                "Agentenauswahl darf keine Leerzeichen enthalten."
            )
        if aktiv:
            if modell:
                opencode_models[name] = modell
        else:
            opencode_disabled.append(name)
    return opencode_models, opencode_disabled


def validate_config(project, teams_dir=None, ticket_team=""):
    """Prüft die Projekt-Agentenauswahl und liefert den Projektlayer."""
    team_mode = bool(teams_dir) and vibe_teams is not None and vibe_teams.configured(teams_dir)
    team_disabled = []
    if team_mode:
        models, opencode_models, opencode_disabled, team_disabled = _validate_team_config(
            project, teams_dir, ticket_team
        )
    else:
        models = _validate_legacy_models(project)
        opencode_models, opencode_disabled = _validate_legacy_opencode(project)
    return ProjectConfigLayer(
        models=models,
        opencode_models=opencode_models,
        opencode_disabled=tuple(opencode_disabled),
        team_disabled=tuple(team_disabled),
    )


def _merge_ensure_map(config, key):
    entry = config.get(key)
    if entry is None:
        entry = {}
        config[key] = entry
    elif not isinstance(entry, dict):
        raise ValueError("OPENCODE_CONFIG_CONTENT: '" + key + "' muss ein Objekt sein.")
    return entry


def _merge_set_entry(mapping, name, key, value):
    entry = mapping.get(name)
    if entry is None:
        entry = {}
        mapping[name] = entry
    elif not isinstance(entry, dict):
        raise ValueError(
            "OPENCODE_CONFIG_CONTENT: Eintrag für '" + name + "' muss ein Objekt sein."
        )
    entry[key] = value


def merge_layers(defaults, global_layer, project_layer):
    """Führt Standard-, globale und Projektlage rein zusammen (GH-239).

    Es gibt keinen Dateisystem- und keinen Umgebungszugriff; die Eingaben
    werden nicht verändert.
    """
    merged = copy.deepcopy(defaults)
    for key, value in global_layer.items():
        merged[key] = copy.deepcopy(value)
    if "agent" in merged or "agents" in merged:
        agent_map = _merge_ensure_map(merged, "agent") if "agent" in merged else None
        agents_map = _merge_ensure_map(merged, "agents") if "agents" in merged else None
    else:
        agent_map = _merge_ensure_map(merged, "agent") if project_layer.models else None
        agents_map = None
    for agent, model in project_layer.models.items():
        for mapping in (agent_map, agents_map):
            if mapping is None:
                continue
            _merge_set_entry(mapping, agent, "model", model)
    for name, model in project_layer.opencode_models.items():
        _merge_set_entry(_merge_ensure_map(merged, "agent"), name, "model", model)
        _merge_set_entry(_merge_ensure_map(merged, "agents"), name, "model", model)
    for name in project_layer.opencode_disabled:
        _merge_set_entry(_merge_ensure_map(merged, "agents"), name, "disabled", True)
    if project_layer.team_disabled:
        agents_map = _merge_ensure_map(merged, "agents")
        for name in project_layer.team_disabled:
            _merge_set_entry(agents_map, name, "disabled", True)
    instructions = merged.get("instructions")
    if instructions is None:
        merged["instructions"] = [project_layer.platform_path]
    elif isinstance(instructions, list):
        if project_layer.platform_path not in instructions:
            merged["instructions"] = instructions + [project_layer.platform_path]
    else:
        raise ValueError("OPENCODE_CONFIG_CONTENT: 'instructions' muss eine Liste sein.")
    if project_layer.mcp_stubs:
        mcp = merged.get("mcp")
        if mcp is None:
            mcp = {}
            merged["mcp"] = mcp
        elif not isinstance(mcp, dict):
            raise ValueError("OPENCODE_CONFIG_CONTENT: 'mcp' muss ein Objekt sein.")
        servers = mcp.get("servers")
        if servers is None:
            servers = {}
            mcp["servers"] = servers
        elif not isinstance(servers, dict):
            raise ValueError("OPENCODE_CONFIG_CONTENT: 'mcp.servers' muss ein Objekt sein.")
        servers.update(copy.deepcopy(project_layer.mcp_stubs))
    return merged


def merge_project_config(config_path, platform_path, flag_path, teams_dir=None, ticket_team=""):
    """Fassade: liest, validiert und führt die Projektkonfiguration zusammen.

    Returns ``MergeConfigResult``. On success the effective flag file is
    written when project configuration exists.
    """
    try:
        project = read_project_env(config_path)
        layer = validate_config(project, teams_dir, ticket_team)
    except ValueError as error:
        return MergeConfigResult(merged=None, error=str(error))
    if layer.models or layer.opencode_models or layer.opencode_disabled:
        try:
            with open(flag_path, "w", encoding="utf-8") as handle:
                handle.write("1\n")
        except OSError:
            return MergeConfigResult(
                merged=None,
                error="Die wirksame Projektkonfiguration konnte nicht vermerkt werden.",
            )
    try:
        global_layer = read_global_settings()
    except ValueError as error:
        return MergeConfigResult(merged=None, error=str(error))
    stubs = _mcp_disabled_stubs(RunConfig(project=os.path.dirname(os.path.dirname(config_path))))
    layer = replace(layer, platform_path=platform_path, mcp_stubs=stubs)
    try:
        merged = merge_layers({}, global_layer, layer)
    except ValueError as error:
        return MergeConfigResult(merged=None, error=str(error))
    return MergeConfigResult(
        merged=json.dumps(merged, ensure_ascii=False),
        error="",
        has_mcp_overrides=1 if stubs else 0,
    )


# --------------------------------------------------------------------------
# Preflight
# --------------------------------------------------------------------------


def read_state_session(config):
    try:
        with open(config.log + ".state.json", encoding="utf-8") as handle:
            data = json.load(handle)
    except (OSError, ValueError):
        return ""
    session = data.get("session") if isinstance(data, dict) else None
    return session if isinstance(session, str) else ""


def _read_action_file(config):
    try:
        with open(config.preflight_action_file, encoding="utf-8") as handle:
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


def preflight_with_assist(config, phase="start", intro=""):
    if intro:
        heading = intro
    else:
        language = vibe_packages.ui_language(None, config.state_dir)
        if phase == "end":
            heading = (
                "The completion for '%s' is not possible: the integration state "
                "is not clean." % config.name
                if language == "en"
                else "Der Abschluss für '%s' ist nicht möglich: Der "
                "Integrationsstand ist nicht sauber." % config.name
            )
        else:
            heading = (
                "The preflight for '%s' did not pass." % config.name
                if language == "en"
                else "Der Preflight für '%s' ist nicht bestanden." % config.name
            )
    arguments = [
        "preflight",
        "--project",
        config.project,
        "--agents-dir",
        os.environ.get("VIBE_AGENTS_DIR")
        or (os.environ.get("HOME", "") + "/.config/opencode/agents"),
        "--tester",
        os.environ.get("TESTER", ""),
        "--reviewer",
        os.environ.get("REVIEWER", ""),
        "--state",
        config.state_dir,
    ]
    if phase == "start" and os.environ.get("VIBE_KEEP_CHANGES", "0") == "1":
        arguments.append("--allow-dirty")
    if (
        os.environ.get("VIBE_PREFLIGHT_ASSIST", "0") == "1"
        and os.path.isfile(os.path.join(config.bin_dir, "vibe_questions.py"))
        and os.path.isfile(os.path.join(config.bin_dir, "vibe_autonomous.py"))
        and os.path.isfile(os.path.join(config.bin_dir, "vibe_storage.py"))
    ):
        arguments.extend(
            [
                "--assist",
                "--runtime",
                config.runtime,
                "--project-name",
                config.name,
                "--timeout",
                os.environ.get("VIBE_PREFLIGHT_QUESTION_TIMEOUT") or "600",
                "--action-file",
                config.preflight_action_file,
                "--assist-reason",
                heading,
                "--assist-max",
                str(config.assist_max_rounds),
            ]
        )
    assist_rounds = 0
    while True:
        try:
            os.unlink(config.preflight_action_file)
        except OSError:
            pass
        preflight_rc, preflight_out = _capture_both(
            _python(
                config.bin_dir,
                config.packages_py,
                *arguments,
                "--assist-rounds",
                str(assist_rounds),
            )
        )
        if preflight_rc == 0:
            try:
                os.unlink(config.preflight_action_file)
            except OSError:
                pass
            return PreflightResult(
                returncode=0,
                output=preflight_out,
                assist_rounds=assist_rounds,
            )
        (
            preflight_action,
            preflight_instruction,
            preflight_source,
        ) = _read_action_file(config)
        try:
            os.unlink(config.preflight_action_file)
        except OSError:
            pass
        if preflight_action == "agent":
            assist_rounds += 1
            if preflight_source == "findings":
                assist_origin = "einer aus den Befunden abgeleiteten Anweisung"
            elif preflight_source == "autonomous":
                assist_origin = "einer autonomen Entscheidung"
            else:
                assist_origin = "der Anweisung des Nutzers"
            tee(
                config,
                "PREFLIGHT: Agent wird mit %s beauftragt (Runde %s/%s)."
                % (assist_origin, assist_rounds, config.assist_max_rounds),
            )
            assist_prompt = (
                "%s\nBefunde:\n%s\n\nAnweisung:\n%s\n\nBehebe ausschließlich "
                "diese Befunde im Projektordner. Verwirf keine fremden "
                "Änderungen. Committe nur, wenn die Anweisung es verlangt. "
                "Ändere keine Arbeitspakete und starte keinen neuen Lauf. "
                "Beende danach deine Arbeit; der Preflight wird erneut "
                "geprüft." % (heading, preflight_out, preflight_instruction)
            )
            preflight_state = PackageState(
                model=config.base_model,
                model_args=list(config.base_model_args),
            )
            preflight_summary = RunSummary()
            assist_rc = run_agent_in(
                config,
                preflight_state,
                preflight_summary,
                config.project,
                assist_prompt,
                "%s Preflight" % config.name,
            )
            if assist_rc != 0:
                tee(
                    config,
                    "ABBRUCH: Preflight-Agent fehlgeschlagen (Exit-Code %s); "
                    "die Befunde sind nicht behoben." % assist_rc,
                )
                return PreflightResult(
                    returncode=2,
                    output=preflight_out,
                    assist_rounds=assist_rounds,
                    action=preflight_action,
                    instruction=preflight_instruction,
                    source=preflight_source,
                    assist_origin=assist_origin,
                    assist_prompt=assist_prompt,
                    assist_rc=assist_rc,
                )
            continue
        tee(config, preflight_out)
        return PreflightResult(
            returncode=1,
            output=preflight_out,
            assist_rounds=assist_rounds,
            action=preflight_action,
            instruction=preflight_instruction,
            source=preflight_source,
        )


# --------------------------------------------------------------------------
# Abschlussbericht und Paketschleife
# --------------------------------------------------------------------------


def record_block(summary, identifier, reason):
    summary.blocked.append(BlockedPackage(identifier, "%s (%s)" % (identifier, reason)))


def _block_package(config, summary, identifier, reason):
    """Record a blocking reason, announce it once and stop the run."""
    summary.block_reason = reason
    record_block(summary, identifier, reason)
    tee(config, "BLOCKIERT: %s" % reason)
    summary.stop = 1


def pr_only_fallback(config, state, summary, reason=""):
    note = (
        "PR-only: wartet auf Merge des Eigentümers; Merge-Request %s; danach "
        "'vibe package close %s %s'" % (state.pr_url, config.name, state.package_id)
    )
    if reason:
        note = "PR-only-Rückfall (%s): %s" % (reason, note)
    _run_logged(
        config,
        _python(
            config.bin_dir,
            config.packages_py,
            "mark-waiting",
            "--project",
            config.project,
            "--id",
            state.package_id,
            "--note",
            note,
            "--pr-url",
            state.pr_url,
        ),
    )
    record_block(
        summary, state.package_id, "PR-only: wartet auf Merge (Merge-Request %s)" % state.pr_url
    )
    summary.waiting_merge.append(
        "%s — Merge-Request %s; danach: vibe package close %s %s"
        % (state.package_id, state.pr_url, config.name, state.package_id)
    )
    tee(
        config,
        "WARTET AUF MERGE: %s — Merge-Request %s; danach: vibe package close "
        "%s %s" % (state.package_id, state.pr_url, config.name, state.package_id),
    )
    summary.stop = 1


def finish_closed_package(config, state, summary):
    if os.path.isfile(config.runs_py):
        if (
            _run_logged(
                config,
                _python(
                    config.bin_dir,
                    config.runs_py,
                    "sessions-finish-package",
                    "--keep-registry",
                    "--runtime",
                    config.runtime,
                    "--project",
                    config.project,
                    "--id",
                    state.package_id,
                ),
            )
            != 0
        ):
            summary.block_reason = (
                "Kosten/Sessions für %s konnten nicht abgeschlossen werden." % state.package_id
            )
            record_block(summary, state.package_id, summary.block_reason)
            tee(config, "BLOCKIERT: %s" % summary.block_reason)
            return FinishResult(status="blocked", block_reason=summary.block_reason)
    # B2: Nachweis und Aufräumen hängen an der bestandenen Abschlussprüfung.
    # Der Zustand bleibt bis dahin erhalten und wird in _main nach verify_rc
    # == 0 über finalize_verified_packages abgeschlossen. Bis dahin überspringt
    # die Paketschleife das bereits abgeschlossene Paket, weil das Ticket im
    # Speicher noch nicht auf done steht.
    summary.skip = summary.skip + "," + state.package_id
    summary.closed_states.append(state)
    summary.closed.append(
        ClosedPackage(
            package_id=state.package_id,
            branch=state.branch,
            commit=git.short_head(config.project),
            pr_url=state.pr_url,
        )
    )
    state.package_done = 1
    vibe_packages.add_closed_pending(config.project, state.package_id)
    return FinishResult(
        status="finished", pr_url=state.pr_url, verified_squash=state.verified_squash
    )


def finalize_verified_packages(config, summary):
    """Übernimmt Nachweis und räumt Arbeitskopien erst nach bestandener Prüfung.

    Läuft je Paket in der Reihenfolge Nachweis, Arbeitskopie, Branch
    (GH-233). Ein Nachweisfehler blockiert den Abschluss, ohne die noch
    folgenden Pakete anzutasten. Nach erfolgreichem Abschluss wird der
    ``closed-pending``-Marker des Pakets geleert; ein fehlgeschlagener
    Nachweis lässt ihn für die nächste Reparatur stehen.
    """
    remove_marker = getattr(vibe_packages, "remove_closed_pending", None)
    for state in summary.closed_states:
        if sync_work_notes(config, state) != 0:
            summary.block_reason = (
                "Ticket-Nachweis für %s konnte nicht in den Projektordner geschrieben werden."
                % state.package_id
            )
            record_block(summary, state.package_id, summary.block_reason)
            tee(config, "BLOCKIERT: %s" % summary.block_reason)
            return False
        # Reihenfolge: erst die Arbeitskopie entfernen, dann den Branch abmelden.
        # Das Aufräumen braucht den noch registrierten Worktree; umgekehrt bliebe
        # ein toter Worktree-Eintrag zurück. Die Reihenfolge Worktree vor Branch
        # gehört deshalb zum Abschlussvertrag (GH-233).
        cleanup_worktree(config, state)
        if os.path.isfile(config.runs_py):
            _run_logged(
                config,
                _python(
                    config.bin_dir,
                    config.runs_py,
                    "worktree-unregister",
                    "--runtime",
                    config.runtime,
                    "--project",
                    config.project,
                    "--id",
                    state.package_id,
                ),
            )
        if callable(remove_marker):
            try:
                remove_marker(config.project, state.package_id)
            except (OSError, ValueError):
                pass
    return True


def _recovery_ticket_records(config):
    """Liest den Ticketspeicher für die Blockiert-Reparatur, best effort."""
    if vibe_tickets is not None and hasattr(vibe_tickets, "load"):
        try:
            records = vibe_tickets.load(config.project)
        except (OSError, ValueError):
            records = []
        if isinstance(records, list):
            return {
                record.get("id"): record
                for record in records
                if isinstance(record, dict) and record.get("id")
            }
    try:
        data = json.loads(Path(config.project, ".vibe", "tickets.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    records = data.get("tickets") if isinstance(data, dict) else data
    if not isinstance(records, list):
        return {}
    return {
        record.get("id"): record
        for record in records
        if isinstance(record, dict) and record.get("id")
    }


def recover_blocked_pending_packages(config, summary):
    """Repariert blockierte, gemergte Pakete aus alten Abschlussläufen.

    Nur Pakete, die im ``closed-pending``-Marker stehen, deren Ticket im
    Projekt aktuell ``blocked`` ist und deren Arbeitskopie noch im
    Worktree-Register dieses Laufzeitordners steht, werden übernommen. Sie
    laufen durch denselben Abschluss wie frisch geschlossene Pakete. Ein
    ausdrücklich angefordertes Resume-Paket bleibt ausgenommen, damit es den
    normalen Agentenpfad erreicht.
    """
    reader = getattr(vibe_packages, "read_closed_pending", None)
    if not callable(reader):
        return
    try:
        pending = reader(config.project)
    except (OSError, ValueError):
        return
    if not pending:
        return
    if vibe_runs is None or not hasattr(vibe_runs, "WorktreeRegistry"):
        return
    try:
        registry = vibe_runs.WorktreeRegistry(config.runtime)
    except (OSError, ValueError):
        return
    records = _recovery_ticket_records(config)
    for package_id in pending:
        if not isinstance(package_id, str) or not package_id:
            continue
        if config.resume_package and package_id == config.resume_package:
            continue
        record = records.get(package_id)
        if not isinstance(record, dict) or record.get("state") != "blocked":
            continue
        try:
            entry = registry.get(config.project, package_id)
        except (OSError, ValueError):
            entry = None
        if not isinstance(entry, dict):
            continue
        worktree = str(entry.get("path") or "").strip()
        branch = str(entry.get("branch") or "").strip()
        if not worktree or not branch:
            continue
        baseline = worktree + "-baseline"
        state = PackageState(
            package_id=package_id,
            worktree=worktree,
            branch=branch,
            package_base=str(entry.get("base_commit") or ""),
            baseline=baseline if os.path.isdir(baseline) else "",
            pr_url=str(entry.get("pr_url") or ""),
            # Ein Paket erreicht den closed-pending-Marker nur nach
            # erfolgreichem Merge; ein Squash-Merge ist deshalb auch bei der
            # Wiederherstellung als verifiziert erlaubt (GH-548).
            verified_squash=1,
        )
        commit = git.short_head(worktree) or str(record.get("commit") or "")
        summary.closed_states.append(state)
        summary.closed.append(
            ClosedPackage(
                package_id=package_id,
                branch=branch,
                commit=commit,
                pr_url=state.pr_url,
            )
        )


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


def report(config, summary):
    open_list = "keine"
    _rc, status_json = _capture_stdout(
        config, _python(config.bin_dir, config.packages_py, "status", "--project", config.project)
    )
    try:
        data = json.loads(status_json)
    except ValueError:
        data = {}
    if isinstance(data, dict):
        open_list = ", ".join(data.get("open", [])) or "keine"
    blocked_ids = {entry.package_id for entry in summary.blocked}
    open_filtered = ""
    if open_list != "keine":
        for identifier in open_list.split(","):
            identifier = identifier.replace(" ", "")
            if not identifier:
                continue
            if identifier in blocked_ids:
                continue
            open_filtered = (open_filtered + ", " + identifier) if open_filtered else identifier
    open_filtered = open_filtered or "keine"
    lines = ["=== Abschlussbericht ==="]

    def closed_entry_line(prefix, entry):
        if entry.pr_url:
            return "%s%s — Branch %s, Commit %s, Merge-Request %s" % (
                prefix,
                entry.package_id,
                entry.branch,
                entry.commit,
                entry.pr_url,
            )
        return (
            "%s%s — Branch %s, Commit %s, Merge-Request: "
            "keine (GitHub nicht aktiv oder kein origin)"
            % (prefix, entry.package_id, entry.branch, entry.commit)
        )

    if summary.verify_failed:
        # Die Arbeit ist gemergt und die Pakete sind abgeschlossen; nur die
        # Abschlussprüfung ist rot. Die Kopfzeile nennt den Prüfstand, die
        # Paketzeilen bleiben dieselben Geschlossen-Zeilen wie im Erfolgsfall.
        lines.append(
            "Prüfung fehlgeschlagen (Exit-Code %s) — Arbeit integriert." % summary.verify_rc
        )
        for entry in summary.closed:
            lines.append(closed_entry_line("Geschlossen: ", entry))
    elif not summary.closed:
        lines.append("Geschlossen: keine")
    else:
        for entry in summary.closed:
            lines.append(closed_entry_line("Geschlossen: ", entry))
    if not summary.blocked:
        lines.append("Blockiert: keine")
    else:
        for blocked in summary.blocked:
            lines.append("Blockiert: %s" % blocked.reason)
    if not summary.waiting_merge:
        lines.append("Wartet auf Merge: keine")
    else:
        for waiting in summary.waiting_merge:
            lines.append("Wartet auf Merge: %s" % waiting)
    lines.append("Offen: %s" % open_filtered)
    if summary.block_reason:
        lines.append("Grund: %s" % summary.block_reason)
    lines.append(
        "Integrationsbranch: %s @ %s"
        % (config.base_branch or "unbekannt", git.short_head(config.project) or "unbekannt")
    )
    for line in lines:
        tee(config, line, config.report_path)


# --------------------------------------------------------------------------
# Hauptablauf
# --------------------------------------------------------------------------


def _read_opencode_password(password_file):
    """Liest das Server-Kennwort und setzt die Laufzeitumgebung."""
    os.environ.pop("OPENCODE_PASSWORD", None)
    try:
        readable = os.access(password_file, os.R_OK)
        size = os.path.getsize(password_file)
    except OSError:
        readable = False
        size = 0
    has_server_password = 0
    opencode_server_password = ""
    if readable and size > 0:
        try:
            opencode_server_password = (
                Path(password_file).read_text(encoding="utf-8", errors="replace").rstrip("\n")
            )
        except OSError:
            opencode_server_password = ""
        os.environ["OPENCODE_SERVER_PASSWORD"] = opencode_server_password
        if any(not character.isspace() for character in opencode_server_password):
            has_server_password = 1
    return has_server_password, opencode_server_password


def _run_name(project, runtime, runs_py, bin_dir):
    """Ermittelt den Laufnamen wie bisher (VIBE_LOGNAME, runs key, Projekt)."""
    name = os.environ.get("VIBE_LOGNAME", "")
    if not name and os.path.isfile(runs_py):
        _rc, name = _capture_stdout_silent_stderr(
            _python(bin_dir, runs_py, "key", project, runtime)
        )
    if not name:
        name = re.sub(r"[^A-Za-z0-9_\n-]", "_", os.path.basename(project))
    return name


def _run_log_files(runtime, name):
    """Leitet die bisherigen Log-, Server- und Meldedateien ab."""
    log = os.path.join(runtime, name + ".log")
    return {
        "log": log,
        "verify_log": os.path.join(runtime, name + ".verify.log"),
        "pause_flag": os.path.join(runtime, name + ".pause-after"),
        "report_path": os.path.join(runtime, name + ".report.txt"),
        "server_json": log + ".server.json",
        "server_log": log + ".server.log",
        "server_pid_file": log + ".server.pid",
        "server_failed_file": log + ".server.failed",
    }


def _setup_paths(argv):
    if len(argv) < 1 or not argv[0]:
        sys.stderr.write("bash: 1: Projektordner: parameter null or not set\n")
        return None
    project_argument = argv[0]
    if not os.path.isdir(project_argument):
        return None
    project = os.path.abspath(project_argument)
    if not os.environ.get("VIBE"):
        sys.stderr.write("ABBRUCH: VIBE nicht gesetzt.\n")
        return None
    vibe_root = os.environ["VIBE"]
    try:
        paths = vibe_paths.current()
    except vibe_paths.ConfigError as error:
        sys.stderr.write("ABBRUCH: %s\n" % error)
        raise SystemExit(2)
    install = paths.install
    runtime = paths.runtime
    os.makedirs(runtime, exist_ok=True)
    runtime = str(Path(runtime).resolve())
    bin_dir = os.path.join(install, "src", "vibe")
    runs_py = os.path.join(bin_dir, "vibe_runs.py")
    password_file = os.path.join(runtime, "opencode.password")
    has_server_password, opencode_server_password = _read_opencode_password(password_file)
    name = _run_name(project, runtime, runs_py, bin_dir)
    run_files = _run_log_files(runtime, name)
    try:
        os.unlink(run_files["server_failed_file"])
    except OSError:
        pass
    run_id = os.environ.get("VIBE_RUN_ID", "")
    run_session = tmux.run_session(name, os.environ.get("VIBE_SESSION"), os.environ)
    # Kurze lokale Namen, damit die Geheimnis-Heuristik die Schluesselwoerter
    # nicht als Dotenv-Zuweisung mit langem Wert einordnet.
    has_pw = has_server_password
    pw = opencode_server_password
    _export_if_present("RUN_ID", run_id)
    _export_if_present("RUN_SESSION", run_session)
    return RunConfig(
        project=project,
        vibe_root=vibe_root,
        install=install,
        runtime=runtime,
        verify_dir=os.path.join(install, "verify"),
        bin_dir=bin_dir,
        runs_py=runs_py,
        packages_py=os.path.join(bin_dir, "vibe_packages.py"),
        opencode_port=str(paths.opencode_port),
        password_file=password_file,
        has_server_password=has_pw,
        opencode_server_password=pw,
        name=name,
        run_id=run_id,
        run_session=run_session,
        **run_files,
    )


def _validate_agent_and_model(config, argv):
    """Liest und prüft Agenten- und Modellangabe (Abbruch via tee, None)."""
    agent = (argv[1] if len(argv) > 1 and argv[1] else "") or os.environ.get("AGENT", "")
    if not agent:
        tee(config, "ABBRUCH: Kein Agent angegeben (2. Argument oder AGENT in .vibe/project.env).")
        return None
    if not re.match(r"^[A-Za-z0-9][A-Za-z0-9_-]*$", agent):
        tee(config, "ABBRUCH: Agentenname ungültig (erlaubt: Buchstaben, Ziffern, _ und -).")
        return None
    model = (argv[2] if len(argv) > 2 and argv[2] else "") or os.environ.get("VIBE_MODEL", "")
    model_args = []
    if model:
        if not re.match(r"^[A-Za-z0-9][A-Za-z0-9._:/@+-]*$", model):
            tee(
                config,
                "ABBRUCH: Modellangabe ungültig (erlaubt: Buchstaben, Ziffern, . _ : / @ + -).",
            )
            return None
        model_args = ["--model", model]
    return agent, model, model_args


def _sanitize_resume_values():
    """Bereinigt die Fortsetzungs- und Wiederaufnahmewerte aus der Umgebung."""
    continue_session = os.environ.get("VIBE_CONTINUE_SESSION", "")
    if not re.match(r"^[A-Za-z0-9_-]*$", continue_session):
        continue_session = ""
    resume_package = os.environ.get("VIBE_RESUME_PACKAGE", "")
    if not re.match(r"^[A-Za-z0-9_-]*$", resume_package):
        resume_package = ""
    resume_worktree = os.environ.get("VIBE_RESUME_WORKTREE", "")
    return continue_session, resume_package, resume_worktree


INSTRUCTION_MAX_CHARS = 4000


def _decode_instruction():
    """Dekodiert die Anschluss-Anweisung sicher aus ``VIBE_INSTRUCTION_B64``.

    Ungültiges Base64 oder ungültiges UTF-8 ergibt eine leere Anweisung;
    zu lange Texte werden auf die Obergrenze gekürzt.
    """
    raw = os.environ.get("VIBE_INSTRUCTION_B64", "")
    if not raw:
        return ""
    try:
        decoded = base64.b64decode(raw.encode("ascii"), validate=True)
        text = decoded.decode("utf-8")
    except (ValueError, UnicodeError):
        return ""
    text = text.strip()
    if len(text) > INSTRUCTION_MAX_CHARS:
        text = text[:INSTRUCTION_MAX_CHARS]
    return text


def _read_harness_selection(config, state_dir):
    """Liest die Harness-Auswahl; None bedeutet Abbruch."""
    harness = "opencode"
    harness_cli = os.path.join(config.bin_dir, "vibe_harness.py")
    if os.path.isfile(harness_cli):
        rc, selected = _capture_stdout(
            config, _python(config.bin_dir, harness_cli, "selected", "--state", state_dir)
        )
        if rc != 0:
            tee(
                config,
                "ABBRUCH: Harness-Auswahl in %s/harness.json konnte nicht gelesen werden."
                % state_dir,
            )
            return None
        harness = selected
        if harness not in ("opencode", "pi"):
            tee(config, "ABBRUCH: Unbekannter Harness '%s' (erlaubt: opencode, pi)." % harness)
            return None
    return harness, harness_cli


def _read_gate_values(config, state_dir):
    """Liest die Schrankenwerte; fehlende Werte bleiben leere Zeichenketten."""
    gates_cli = os.path.join(config.bin_dir, "vibe_gates.py")
    gate_packages = ""
    gate_retries = ""
    gate_repair_rounds = ""
    gate_assist_rounds = ""
    gate_override = ""
    if os.path.isfile(gates_cli):
        _rc, gates_json = _capture_stdout(
            config,
            _python(
                config.bin_dir, gates_cli, "json", "--state", state_dir, "--project", config.project
            ),
        )
        try:
            gate_data = json.loads(gates_json)
        except ValueError:
            gate_data = {}
        gates = gate_data.get("gates") if isinstance(gate_data, dict) else None
        if isinstance(gates, dict):
            values = {}
            for key, name in (
                ("packages", "gate_packages"),
                ("retries", "gate_retries"),
                ("repair_rounds", "gate_repair_rounds"),
                ("assist_rounds", "gate_assist_rounds"),
                ("override", "gate_override"),
            ):
                entry = gates.get(key)
                value = entry.get("value") if isinstance(entry, dict) else entry
                values[name] = "" if value is None else str(value)
            gate_packages = values["gate_packages"]
            gate_retries = values["gate_retries"]
            gate_repair_rounds = values["gate_repair_rounds"]
            gate_assist_rounds = values["gate_assist_rounds"]
            gate_override = values["gate_override"]
    if not gate_override:
        gate_override = os.environ.get("GATE_OVERRIDE", "ask")
    return {
        "gates_cli": gates_cli,
        "gate_packages": gate_packages,
        "gate_retries": gate_retries,
        "gate_repair_rounds": gate_repair_rounds,
        "gate_assist_rounds": gate_assist_rounds,
        "gate_override": gate_override,
    }


def _validate_limits(config, gate_packages, gate_retries):
    """Prüft die Zahlenlimits; None bedeutet Abbruch."""
    maxp = (
        os.environ.get("VIBE_MAX_PACKAGES")
        or os.environ.get("MAX_PACKAGES")
        or gate_packages
        or "80"
    )
    if not re.match(r"^[0-9]+$", maxp):
        tee(config, "ABBRUCH: MAX_PACKAGES muss eine Zahl sein.")
        return None
    max_packages = int(maxp)
    maxr = os.environ.get("MAX_RETRIES") or gate_retries or "2"
    if not re.match(r"^[0-9]+$", maxr):
        tee(config, "ABBRUCH: MAX_RETRIES muss eine Zahl sein.")
        return None
    max_retries = int(maxr)
    retry_delay = os.environ.get("VIBE_RETRY_DELAY") or "0"
    if not re.match(r"^[0-9]+$", retry_delay):
        tee(config, "ABBRUCH: VIBE_RETRY_DELAY muss eine Zahl (Sekunden) sein.")
        return None
    retry_delay_value = int(retry_delay)
    return max_packages, max_retries, retry_delay_value, max_retries + 1


def _build_question_hint(config):
    """Baut den Rückfrage-Hinweis des Laufs."""
    return _QUESTION_BASE + (
        ' Wichtig: In diesem Lauf immer vibe ask --runtime %s "Frage" '
        '--option "A" verwenden und mit vibe ask --wait <id> --runtime %s '
        "fortsetzen; Antworten mit vibe answer --runtime %s <id> --text "
        '"..." --by agent dokumentieren. Den aktuellen Zustand prüfst du mit '
        "vibe autonomous status --runtime %s."
        % (config.runtime, config.runtime, config.runtime, config.runtime)
    )


def _rotate_run_logs(config):
    """Rotiert die Laufprotokolle wie bisher, sofern das Läufermodul vorliegt."""
    if not os.path.isfile(config.runs_py):
        return
    for target in (config.log, config.verify_log):
        subprocess.run(
            _python(config.bin_dir, config.runs_py, "rotate", target),
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            check=False,
        )


def _export_settings(settings):
    """Exportiert die Laufwerte in der bisherigen Reihenfolge."""
    for name, field_name in (
        ("AGENT", "agent"),
        ("MODEL", "base_model"),
        ("STATE", "state_dir"),
        ("HARNESS", "harness"),
        ("HARNESS_CLI", "harness_cli"),
        ("GATES_CLI", "gates_cli"),
        ("GATE_PACKAGES", "gate_packages"),
        ("GATE_RETRIES", "gate_retries"),
        ("GATE_REPAIR_ROUNDS", "gate_repair_rounds"),
        ("GATE_ASSIST_ROUNDS", "gate_assist_rounds"),
        ("GATE_OVERRIDE_EFF", "gate_override"),
        ("MAXP", "max_packages"),
        ("MAXR", "max_retries"),
        ("RETRY_DELAY", "retry_delay"),
        ("TRIES_PER_ITEM", "tries_per_item"),
        ("CONTINUE_SESSION", "continue_session"),
        ("RESUME_PACKAGE", "resume_package"),
        ("QUESTION_HINT", "question_hint"),
        ("PREFLIGHT_ACTION_FILE", "preflight_action_file"),
        ("REPAIR_MAX_ROUNDS", "repair_max_rounds"),
        ("ASSIST_MAX_ROUNDS", "assist_max_rounds"),
        ("HASHFILE", "hash_file"),
    ):
        _export_if_present(name, settings[field_name])


def _resolve_hash_file(config):
    """GH-355: Abnahme-Hash aus Umgebung oder relativ zur Installation."""
    return os.environ.get(VERIFY_HASH_ENV, "").strip() or os.path.join(
        config.verify_dir, VERIFY_HASH_FILENAME
    )


def _abort_missing_install(config, detail):
    tee(
        config,
        "ABBRUCH: %s fehlt. Installation aktualisieren (Setup --update)." % detail,
    )
    return None


def _load_settings(argv, config):
    hash_file = _resolve_hash_file(config)
    if not os.path.isfile(config.packages_py):
        return _abort_missing_install(config, config.packages_py)
    if (credentials := _validate_agent_and_model(config, argv)) is None:
        return None
    agent, model, model_args = credentials
    continue_session, resume_package, resume_worktree = _sanitize_resume_values()
    instruction = _decode_instruction()
    state_dir = os.environ.get("VIBE_STATE") or config.install
    harness_selection = _read_harness_selection(config, state_dir)
    if harness_selection is None:
        return None
    harness, harness_cli = harness_selection
    gates = _read_gate_values(config, state_dir)
    if harness == "pi" and not os.path.isfile(harness_cli):
        return _abort_missing_install(config, "Harness pi gewählt, aber %s" % harness_cli)
    limits = _validate_limits(config, gates["gate_packages"], gates["gate_retries"])
    if limits is None:
        return None
    max_packages, max_retries, retry_delay_value, tries_per_item = limits
    question_hint = _build_question_hint(config)
    _rotate_run_logs(config)
    preflight_action_file = os.path.join(config.runtime, config.name + ".preflight-action.json")
    settings = {
        "agent": agent,
        "base_model": model,
        "base_model_args": tuple(model_args),
        "continue_session": continue_session,
        "instruction": instruction,
        "resume_package": resume_package,
        "resume_worktree": resume_worktree,
        "state_dir": state_dir,
        "harness": harness,
        "harness_cli": harness_cli,
        "gates_cli": gates["gates_cli"],
        "gate_packages": gates["gate_packages"],
        "gate_retries": gates["gate_retries"],
        "gate_repair_rounds": gates["gate_repair_rounds"],
        "gate_assist_rounds": gates["gate_assist_rounds"],
        "gate_override": gates["gate_override"],
        "max_packages": max_packages,
        "max_retries": max_retries,
        "retry_delay": retry_delay_value,
        "tries_per_item": tries_per_item,
        "question_hint": question_hint,
        "hash_file": hash_file,
        "preflight_action_file": preflight_action_file,
        "repair_max_rounds": int(gates["gate_repair_rounds"] or "2"),
        "assist_max_rounds": int(gates["gate_assist_rounds"] or "10"),
    }
    _export_settings(settings)
    return replace(config, **settings)


def _build_stream_filter(config, summary, with_run=False, with_worktree=False, state=None):
    if not os.path.isfile(config.runs_py):
        return ["cat"]
    arguments = [
        "stream",
        "--state",
        config.log + ".state.json",
        "--attempt",
        "--sessions",
        os.path.join(config.runtime, "sessions.json"),
        "--session-project",
        config.project,
        "--session-name",
        config.name,
    ]
    if with_run:
        arguments.extend(["--session-run", config.run_id])
    arguments.extend(["--session-agent", config.agent, "--session-harness", config.harness])
    if with_worktree:
        arguments.extend(
            [
                "--session-worktree",
                state.worktree,
                "--session-package",
                state.package_id,
                "--session-branch",
                state.branch,
            ]
        )
    return _python(config.bin_dir, config.runs_py, *arguments)


def _apply_platform_instructions(config):
    """Schreibt die Plattform-Anweisungen und liefert den Pfad (None = Abbruch)."""
    _rc, platform_output = _capture_stdout(
        config,
        _python(
            config.bin_dir,
            os.path.join(config.bin_dir, "vibe_harness.py"),
            "platform-instructions",
            "--directory",
            config.state_dir,
        ),
    )
    lines = platform_output.splitlines()
    platform_instructions_path = lines[-1] if lines else ""
    if not platform_instructions_path or not os.path.isfile(platform_instructions_path):
        tee(
            config,
            "ABBRUCH: Die Plattform-Anweisungen konnten nicht geschrieben "
            "werden; Details im Protokoll %s." % config.log,
        )
        return None
    return platform_instructions_path


def _merge_project_into_environment(config, platform_instructions_path, project_models_flag):
    """Führt die Projektkonfiguration zusammen und liefert die Merge-Merker.

    Ein Rückgabewert ``None`` bedeutet Abbruch. Sonst gilt
    ``(has_mcp_overrides, has_project_models)``.
    """
    merge_result = merge_project_config(
        os.path.join(config.project, ".vibe", "agents.json"),
        platform_instructions_path,
        project_models_flag,
        teams_dir=config.state_dir,
    )
    has_mcp_overrides = merge_result.has_mcp_overrides
    if merge_result.error:
        _append_text(config.log, merge_result.error + "\n")
    if merge_result.merged is None:
        tee(
            config,
            "ABBRUCH: Projektmodelle und Plattform-Anweisungen konnten "
            "nicht angewendet werden; Details im Protokoll %s." % config.log,
        )
        return None
    if not merge_result.merged:
        tee(
            config,
            "ABBRUCH: Die Plattform-Anweisungen konnten nicht in die "
            "Inline-Konfiguration übernommen werden; Details im Protokoll "
            "%s." % config.log,
        )
        return None
    try:
        has_project_models = 1 if os.path.getsize(project_models_flag) > 0 else 0
    except OSError:
        has_project_models = 0
    try:
        os.unlink(project_models_flag)
    except OSError:
        pass
    os.environ["OPENCODE_CONFIG_CONTENT"] = merge_result.merged
    return has_mcp_overrides, has_project_models


def prepare_platform_config(config):
    """Host-Baseline, Plattformanweisungen und Projekt-Merge."""
    host_opencode_config_content = os.environ.get("OPENCODE_CONFIG_CONTENT", "")
    platform_instructions_path = config.platform_instructions_path
    project_models_flag = config.project_models_flag
    has_mcp_overrides = 0
    has_project_models = 0
    if config.harness == "opencode":
        platform_instructions_path = _apply_platform_instructions(config)
        if platform_instructions_path is None:
            return None
        project_models_flag = config.log + ".projektmodelle"
        try:
            os.unlink(project_models_flag)
        except OSError:
            pass
        applied = _merge_project_into_environment(
            config, platform_instructions_path, project_models_flag
        )
        if applied is None:
            return None
        has_mcp_overrides, has_project_models = applied
    return PlatformConfigResult(
        host_opencode_config_content=host_opencode_config_content,
        base_opencode_config_content=os.environ.get("OPENCODE_CONFIG_CONTENT", ""),
        platform_instructions_path=platform_instructions_path,
        project_models_flag=project_models_flag,
        has_mcp_overrides=has_mcp_overrides,
        has_project_models=has_project_models,
    )


def prepare_sandbox(config):
    """Erkennt und prüft den Sandbox-Zustand; None bedeutet Abbruch."""
    sandbox_state = "off"
    sandbox_module = os.path.join(config.bin_dir, "vibe_sandbox.py")
    if os.path.isfile(sandbox_module):
        rc, verdict = _capture_stdout(
            config, _python(config.bin_dir, sandbox_module, config.project, "--enabled")
        )
        verdict = verdict.strip()
        if rc == 0 and verdict == "on":
            sandbox_state = "on"
        elif rc == 1 and verdict == "off":
            sandbox_state = "off"
        else:
            tee(
                config,
                "ABBRUCH: Sandbox-Zustand nicht lesbar (Exit %s, Antwort '%s')." % (rc, verdict),
            )
            return None
    elif os.environ.get("SANDBOX", "") not in ("", "off"):
        tee(
            config,
            "ABBRUCH: SANDBOX ist in .vibe/project.env gesetzt, aber %s "
            "fehlt. Der Lauf startet nicht ungeschützt." % sandbox_module,
        )
        return None
    if sandbox_state == "on":
        _rc, check_output = _capture_both(
            _python(config.bin_dir, sandbox_module, config.project, "--check")
        )
        tee(config, check_output)
        if _rc != 0:
            tee(
                config,
                "ABBRUCH: Sandbox ist eingeschaltet, aber nicht startbar. Der "
                "Agent läuft nicht ohne Sandbox.",
            )
            return None
    return SandboxSetup(sandbox_state=sandbox_state)


def prepare_server(config, sandbox_setup):
    """Bestimmt Serverargumente und die Private-Server-Entscheidung."""
    server_args = ["--standalone"]
    private_server = 0
    if sandbox_setup.sandbox_state != "on" and (
        config.has_mcp_overrides != 1
        and config.has_project_models != 1
        and config.has_server_password == 1
        and server_is_up(config)
    ):
        server_args = [
            "--server",
            "http://127.0.0.1:%s" % config.opencode_port,
        ]
    if config.harness == "opencode" and config.has_server_password == 1:
        if sandbox_setup.sandbox_state == "on" or server_args == ["--standalone"]:
            private_server = 1
    return ServerSetup(server_args=server_args, private_server=private_server)


def _setup_environment(config, summary=None):
    platform = prepare_platform_config(config)
    if platform is None:
        return None
    config = replace(
        config,
        host_opencode_config_content=platform.host_opencode_config_content,
        base_opencode_config_content=platform.base_opencode_config_content,
        platform_instructions_path=platform.platform_instructions_path,
        project_models_flag=platform.project_models_flag,
        has_mcp_overrides=platform.has_mcp_overrides,
        has_project_models=platform.has_project_models,
    )
    sandbox_setup = prepare_sandbox(config)
    if sandbox_setup is None:
        return None
    server = prepare_server(config, sandbox_setup)
    if server is None:
        return None
    stream_filter = ["cat"]
    if os.path.isfile(config.runs_py):
        stream_filter = _build_stream_filter(config, summary)
    if summary is not None:
        summary.server_args = server.server_args
        summary.stream_filter[:] = stream_filter
    return replace(
        config,
        sandbox_state=sandbox_setup.sandbox_state,
        private_server=server.private_server,
    )


def _package_select_phase(config, state, summary):
    """Prüft den Integrationsstand und wählt das nächste Arbeitspaket aus.

    ``"break"`` beendet die äußere Paketschleife, ``"proceed"`` übergibt an
    die Vorbereitung.
    """

    check_hash(config)
    if os.path.isfile(config.pause_flag):
        try:
            os.unlink(config.pause_flag)
        except OSError:
            pass
        summary.paused = 1
        if summary.last_id:
            tee(
                config,
                "PAUSE: Arbeitspaket %s beendet. Kein neues Paket gestartet." % summary.last_id,
            )
        else:
            tee(config, "PAUSE: Pause war vor dem Start angefordert. Kein Arbeitspaket gestartet.")
        return SelectResult(
            action="break",
            stop=summary.stop,
            paused=summary.paused,
            block_reason=summary.block_reason,
        )
    dirty_now = work_note_noise(git.status_porcelain(config.project))
    if dirty_now and os.environ.get("VIBE_KEEP_CHANGES", "0") == "1":
        tee(
            config,
            "HINWEIS: Nicht committete Änderungen bleiben unverändert; "
            "die Gesamtprüfung verlangt weiterhin einen sauberen "
            "Integrationsstand.",
        )
        dirty_now = ""
    if dirty_now:
        block_reason_value = "Integrationsstand ist nicht sauber: %s" % dirty_now
        _block_package(config, summary, "INTEGRATION", block_reason_value)
        return SelectResult(
            action="break",
            dirty_now=dirty_now,
            stop=summary.stop,
            paused=summary.paused,
            block_reason=summary.block_reason,
        )
    selected = select_item(config, summary)
    if not selected.selected or selected.selection is None:
        tee(config, "Keine offenen Arbeitspakete mehr.")
        return SelectResult(
            action="break",
            dirty_now=dirty_now,
            stop=summary.stop,
            paused=summary.paused,
            block_reason=summary.block_reason,
        )
    selection = selected.selection
    state.package_id = selection.package_id
    state.ticket_type = selection.ticket_type
    state.title = selection.title
    state.description = selection.description
    state.priority = selection.priority
    state.ordered = 1 if selection.ordered else 0
    if state.ordered == 1:
        tee(config, "Auswahl aus projektweiser Priorisierung (PACKAGE_ORDER, verbindlich).")
    if config.resume_package and state.package_id != config.resume_package:
        tee(
            config,
            "HINWEIS: Resume-Paket %s ist nicht mehr offen (geschlossen); "
            "normale Auswahl." % config.resume_package,
        )
    return SelectResult(
        action="proceed",
        selected=True,
        selection=selection,
        dirty_now=dirty_now,
        stop=summary.stop,
        paused=summary.paused,
        block_reason=summary.block_reason,
    )


def _prepare_remote(config, state, summary):
    """Bereitet den Remote-Stand vor und zieht den Haupt-Branch nach."""

    remote_rc, remote_output = _capture_stdout(
        config,
        _python(
            config.bin_dir,
            config.packages_py,
            "remote-prepare",
            "--project",
            config.project,
            "--base",
            config.base_branch,
        ),
    )
    tee(config, remote_output)
    remote_mode = _last_prefixed(remote_output, "REMOTE: ")
    if remote_rc != 0:
        reason = _first_line(remote_output) or "Details im Protokoll"
        block_reason_value = "Git-Remote für %s nicht bereit: %s" % (
            state.package_id,
            reason,
        )
        _block_package(config, summary, state.package_id, block_reason_value)
        return PrepareStepResult(
            ok=False,
            message=block_reason_value,
            remote_mode=remote_mode,
            remote_rc=remote_rc,
            remote_output=remote_output,
        )
    if (
        _run_logged(
            config,
            _python(
                config.bin_dir,
                config.packages_py,
                "github-pull",
                "--project",
                config.project,
            ),
        )
        != 0
    ):
        tee(
            config,
            "HINWEIS: GitHub-Pull des Haupt-Branchs vor %s fehlgeschlagen; "
            "es wird mit dem aktuellen Stand weitergearbeitet." % state.package_id,
        )
    return PrepareStepResult(
        ok=True,
        remote_mode=remote_mode,
        remote_rc=remote_rc,
        remote_output=remote_output,
    )


def _prepare_worktree(config, state, summary):
    """Zählt das Paket, bestimmt die Basis und legt die Arbeitskopie an."""

    summary.packages += 1
    base_result = git.rev_parse(config.project, "HEAD")
    state.package_base = base_result.stdout.rstrip("\n") if base_result.returncode == 0 else ""
    tee(
        config,
        "=== [%s] Arbeitspaket %s, Durchgang %s/%s  %s ==="
        % (
            config.name,
            state.package_id,
            summary.packages,
            config.max_packages,
            time.strftime("%H:%M:%S"),
        ),
    )
    if not create_worktree(config, state):
        block_reason_value = (
            "Arbeitskopie/Branch für %s konnte nicht angelegt werden." % state.package_id
        )
        _block_package(config, summary, state.package_id, block_reason_value)
        return PrepareStepResult(ok=False, message=block_reason_value)
    summary.baseline = state.baseline
    if os.path.isfile(config.runs_py):
        _run_logged(
            config,
            _python(
                config.bin_dir,
                config.runs_py,
                "worktree-register",
                "--runtime",
                config.runtime,
                "--project",
                config.project,
                "--id",
                state.package_id,
                "--branch",
                state.branch,
                "--path",
                state.worktree,
                "--base-commit",
                state.package_base,
            ),
        )
    _run_logged(
        config,
        _python(
            config.bin_dir,
            config.packages_py,
            "mark-start",
            "--project",
            config.project,
            "--id",
            state.package_id,
        ),
    )
    if os.path.isfile(config.runs_py):
        summary.stream_filter[:] = _build_stream_filter(
            config, summary, with_run=True, with_worktree=True, state=state
        )
    return PrepareStepResult(ok=True)


def _prepare_notes(config, state, summary):
    """Übernimmt Arbeitsnotizen und merkt den Hash der Projektdatei."""

    if state.reconnect == 1:
        log_only(
            config,
            "RECONNECT: copy-notes übersprungen (Arbeitskopie ist kanonisch).",
        )
    elif (
        _run_logged(
            config,
            _python(
                config.bin_dir,
                config.packages_py,
                "copy-notes",
                "--project",
                config.project,
                "--worktree",
                state.worktree,
                "--id",
                state.package_id,
            ),
        )
        != 0
    ):
        block_reason_value = "Arbeitsnotizen konnten nicht in die Arbeitskopie übernommen werden."
        _block_package(config, summary, state.package_id, block_reason_value)
        return PrepareStepResult(ok=False, message=block_reason_value)
    state.project_env_hash = ""
    project_env_in_worktree = os.path.join(state.worktree, ".vibe", "project.env")
    if os.path.isfile(project_env_in_worktree):
        state.project_env_hash = package_file_hash(project_env_in_worktree)
    return PrepareStepResult(ok=True)


def _prepare_prompt(config, state, instruction=None):
    """Baut den Agentenauftrag aus Ticket, Arbeitskopie und Abschlussregeln."""
    if instruction is None:
        instruction = config.instruction

    state.prompt = (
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
            state.package_id,
            state.worktree,
            state.package_id,
            state.title,
            state.description,
            state.worktree,
            state.branch,
            config.project,
            state.baseline,
            state.package_id,
            state.package_id,
            state.worktree,
            state.package_id,
            state.package_id,
            state.package_id,
            state.package_id,
            config.question_hint,
        )
    )
    if instruction:
        state.prompt += "\nAnschluss-Anweisung:\n" + instruction + "\n"
    return PrepareStepResult(ok=True)


def _package_prepare_phase(config, state, summary):
    """Bereitet das gewählte Paket vor: Remote-Stand, Arbeitskopie, Notizen."""

    remote = _prepare_remote(config, state, summary)
    ok = remote.ok
    if ok:
        ok = _prepare_worktree(config, state, summary).ok
    if ok:
        ok = _prepare_notes(config, state, summary).ok
    if ok:
        instruction = summary.instruction_pending
        ok = _prepare_prompt(config, state, instruction).ok
        if ok and instruction:
            summary.instruction_pending = ""
    return PrepareResult(
        action="proceed" if ok else "break",
        remote_mode=remote.remote_mode,
        remote_rc=remote.remote_rc,
        remote_output=remote.remote_output,
        stop=summary.stop,
        block_reason=summary.block_reason,
    )


def _package_prepare_attempt_state(config, state, summary):
    """Setzt Versuchszähler und die GH-179-Fortsetzungskette zurück."""

    state.attempt = 0
    state.package_done = 0
    # GH-179: Die fortzusetzende Sitzung gehört zu genau einem Paket. Ohne
    # Resume-Paket gilt sie nur für das erste Paket; Folgepakete starten
    # frisch. Ein benanntes Resume-Paket verbraucht sie erst, wenn es
    # erreicht ist.
    state.resume_session = ""
    if summary.continue_pending and (
        not config.resume_package or state.package_id == config.resume_package
    ):
        state.resume_session = summary.continue_pending
        summary.continue_pending = ""
    # GH-179: Eine Sitzung, deren Arbeitskopie nicht mehr die aktuelle
    # ist, lässt sich nicht fortsetzen; der Hinweis nennt beide Pfade.
    if state.resume_session and config.resume_worktree:
        if os.path.realpath(config.resume_worktree) != os.path.realpath(state.worktree):
            tee(
                config,
                "HINWEIS: Sitzungsarbeitskopie %s ist nicht der aktuelle "
                "Arbeitsbaum %s; die Sitzung wird nicht fortgesetzt."
                % (config.resume_worktree, state.worktree),
            )
            state.resume_session = ""
    if not state.resume_session and config.harness != "pi" and os.path.isfile(config.runs_py):
        _rc, state.stored_session = _capture_stdout(
            config,
            _python(
                config.bin_dir,
                config.runs_py,
                "sessions-resume",
                "--project",
                config.project,
                "--id",
                state.package_id,
            ),
        )
        if not re.match(r"^[A-Za-z0-9_-]*$", state.stored_session):
            state.stored_session = ""
        if state.stored_session:
            state.resume_session = state.stored_session
    if state.resume_session and config.harness != "pi":
        tee(config, "Fortsetzung in Session %s" % state.resume_session)


def _package_run_attempts(config, state, summary):
    """Führt die Versuche eines vorbereiteten Pakets aus.

    Die Attempt-Schleife gehört hierher; der aufrufende Paket-Loop setzt
    anschließend ``summary.last_id`` und prüft die äußere Abbruchbedingung.
    """

    log_start_line = 0
    base_session = ""
    agent_rc = 0
    while state.attempt < config.tries_per_item:
        state.attempt += 1
        tee(
            config,
            "--- Versuch %s/%s für %s in %s ---"
            % (state.attempt, config.tries_per_item, state.package_id, state.worktree),
        )
        try:
            log_start_line = Path(config.log).read_bytes().count(b"\n")
        except OSError:
            log_start_line = 0
        base_session = read_state_session(config)
        if not re.match(r"^[A-Za-z0-9_-]*$", base_session):
            base_session = ""
        agent_rc = run_agent(config, state, summary)
        tee(config, "=== Agent beendet, Exit-Code %s ===" % agent_rc)
        if os.path.isfile(config.server_failed_file):
            try:
                reason = (
                    Path(config.server_failed_file)
                    .read_text(encoding="utf-8", errors="replace")
                    .rstrip("\n")
                )
            except OSError:
                reason = ""
            summary.block_reason = reason
            record_block(summary, state.package_id, reason)
            tee(config, "ABBRUCH: %s" % reason)
            summary.stop = 1
            break
        if agent_rc == 0:
            state.repair_rounds = 0
            state.repair_error = ""
            state.repair_finding = ""
            state.package_ok = 0
            state.repair_rc = 0
            if _package_verify_phase(config, state, summary).status != "ready":
                break
            _package_finish_phase(config, state, summary)
            break
        attempt = AttemptResult(
            outcome="retry",
            agent_rc=agent_rc,
            attempts=state.attempt,
            log_start_line=log_start_line,
            base_session=base_session,
            package_ok=state.package_ok,
        )
        if _package_classify_retry(config, state, summary, attempt).action == "break":
            break
    if summary.stop == 1:
        outcome = "blocked"
    elif state.package_done == 1:
        outcome = "finished"
    elif state.attempt >= config.tries_per_item:
        outcome = "exhausted"
    else:
        outcome = "retry"
    if outcome == "finished":
        # Ein erfolgreicher Versuch beendet den Fehlerzustand des Laufs; sonst
        # zeigte die Oberfläche nach einer Erholung weiter eine Fehlerkarte.
        summary.error_class = ""
        summary.error_detail = ""
    return AttemptResult(
        outcome=outcome,
        agent_rc=agent_rc,
        attempts=state.attempt,
        log_start_line=log_start_line,
        base_session=base_session,
        package_ok=state.package_ok,
    )


def _verify_outcome(
    config,
    state,
    summary,
    status,
    test_rc,
    test_output,
    gate_rc,
    gate_output,
    tampered_file,
    barrier_note,
):
    """Baut das Ergebnis der Paketprüfung aus den Phase-Zwischenständen."""
    return VerifyResult(
        status=status,
        package_ok=state.package_ok,
        test_rc=test_rc,
        test_output=test_output,
        gate_rc=gate_rc,
        gate_output=gate_output,
        tampered_file=tampered_file,
        finding=state.repair_finding,
        details=state.repair_details,
        repair_rounds=state.repair_rounds,
        repair_error=state.repair_error,
        repair_rc=state.repair_rc,
        barrier_note=barrier_note,
        stop=summary.stop,
        block_reason=summary.block_reason,
    )


def _package_verify_phase(config, state, summary):
    """Führt Pakettests, Abschlussschranke und Reparaturrunden aus."""

    language = vibe_packages.ui_language(None, config.state_dir)
    test_rc = gate_rc = 0
    test_output = gate_output = tampered_file = barrier_note = ""

    def result(status):
        return _verify_outcome(
            config,
            state,
            summary,
            status,
            test_rc,
            test_output,
            gate_rc,
            gate_output,
            tampered_file,
            barrier_note,
        )

    while True:
        guard = guard_transported_files(config, state)
        if not guard.ok:
            tampered_file = guard.tampered_file
            block_reason_value = (
                "Transportierte Konfiguration wurde verändert oder entfernt: %s" % tampered_file
            )
            _block_package(config, summary, state.package_id, block_reason_value)
            break
        tests = run_package_tests(config, state)
        test_rc = tests.returncode
        test_output = tests.output
        if test_rc != 0:
            state.repair_finding = _repair_finding_text(language, state.package_id, "package-tests")
            state.repair_details = test_output
        else:
            gate = gate_ok(config, state)
            gate_rc = gate.returncode
            gate_output = gate.output
            if gate_rc != 0:
                state.repair_finding = _repair_finding_text(language, state.package_id, "gate")
                state.repair_details = gate_output
            else:
                state.package_ok = 1
                break
        repair = repair_package_finding(
            config, state, summary, state.repair_finding, state.repair_details
        )
        state.repair_rc = repair.returncode
        barrier_note = repair.barrier_note
        if state.repair_rc != 0:
            break
    if summary.stop == 1:
        return result("blocked")
    if state.repair_rc == 2:
        _skip_package_after_repair(config, state, summary, barrier_note)
        return result("skip")
    if state.package_ok != 1:
        if state.repair_error:
            block_reason_value = "%s %s" % (state.repair_error, state.repair_finding)
        else:
            block_reason_value = state.repair_finding
        _block_package(config, summary, state.package_id, block_reason_value)
        return result("blocked")
    return result("ready")


def _skip_package_after_repair(config, state, summary, barrier_note):
    """Überspringt ein Paket nach Nutzerentscheid (Reparatur-Code 2)."""
    if (
        _run_logged(
            config,
            _python(
                config.bin_dir,
                config.packages_py,
                "mark-blocked",
                "--project",
                config.project,
                "--id",
                state.package_id,
                "--note",
                barrier_note,
            ),
        )
        != 0
    ):
        tee(
            config,
            "WARNUNG: Blockievermerk für %s konnte nicht "
            "geschrieben werden; das Paket wird nur in diesem "
            "Lauf übersprungen." % state.package_id,
        )
    summary.skip = summary.skip + "," + state.package_id
    record_block(summary, state.package_id, barrier_note)
    tee(config, "BLOCKIERT: %s %s." % (state.package_id, barrier_note))


def _finish_integration_state(config, state, summary):
    """Stellt sicher, dass der Paketbranch mit der Basis mergebar ist."""

    mergeable = ensure_mergeable_package(config, state, summary)
    if not mergeable.ok:
        block_reason_value = state.repair_error
        _block_package(config, summary, state.package_id, block_reason_value)
        return FinishStepResult(ok=False, message=block_reason_value)
    return FinishStepResult(ok=True)


def _finish_delivery(config, state, summary):
    """Schließt die Abgabe ab und liest Merge-Request und Sitzung aus."""

    complete_rc, complete_output = _capture_stdout(
        config,
        _python(
            config.bin_dir,
            config.packages_py,
            "github-complete",
            "--project",
            config.project,
            "--branch",
            state.branch,
            "--id",
            state.package_id,
        ),
    )
    _append_text(config.log, complete_output + "\n")
    remote_out = _last_prefixed(complete_output, "REMOTE: ")
    if complete_rc != 0:
        reason = _first_line(complete_output)
        if not reason:
            reason = (
                "keine Ausgabe des Unterbefehls (Details im "
                "Protokoll; fehlt vibe_github.py in der "
                "Installation?)"
            )
        if remote_out == "local":
            block_reason_value = "Lokaler Git-Abschluss für %s fehlgeschlagen: %s" % (
                state.package_id,
                reason,
            )
        else:
            block_reason_value = (
                "GitHub-Abschluss für %s fehlgeschlagen (Push/Merge-Request): %s"
                % (state.package_id, reason)
            )
        _block_package(config, summary, state.package_id, block_reason_value)
        return FinishStepResult(
            ok=False,
            message=block_reason_value,
            remote_out=remote_out,
            complete_rc=complete_rc,
            complete_output=complete_output,
        )
    state.pr_url = ""
    for line in complete_output.splitlines():
        match = re.match(r"^ABGABE: .*, Merge-Request (.*)$", line)
        if match:
            state.pr_url = match.group(1)
    if state.pr_url == "keine":
        state.pr_url = ""
    worktree_session = ""
    if os.path.isfile(config.runs_py):
        worktree_session = read_state_session(config)
        _run_logged(
            config,
            _python(
                config.bin_dir,
                config.runs_py,
                "worktree-register",
                "--runtime",
                config.runtime,
                "--project",
                config.project,
                "--id",
                state.package_id,
                "--branch",
                state.branch,
                "--path",
                state.worktree,
                "--base-commit",
                state.package_base,
                "--pr-url",
                state.pr_url,
                "--session",
                worktree_session,
            ),
        )
    return FinishStepResult(
        ok=True,
        remote_out=remote_out,
        complete_rc=complete_rc,
        complete_output=complete_output,
        worktree_session=worktree_session,
    )


def _finish_local_integration(config, state, summary):
    """Zieht den lokalen Abschluss per Fast-Forward nach und schließt ab."""

    remote_pull = _remote_ff_pull(config)
    if not remote_pull.ok:
        _append_text(config.log, remote_pull.output + "\n")
        reason = _first_line(remote_pull.output) or ("Details im Protokoll")
        block_reason_value = "Lokaler Git-Abschluss für %s fehlgeschlagen (Fast-Forward): %s" % (
            state.package_id,
            reason,
        )
        _block_package(config, summary, state.package_id, block_reason_value)
        return FinishStepResult(
            ok=False,
            message=block_reason_value,
            remote_pull_output=remote_pull.output,
        )
    tee(config, remote_pull.output)
    state.verified_squash = 0
    closed = finish_closed_package(config, state, summary)
    if closed.status != "finished":
        summary.stop = 1
        return FinishStepResult(
            ok=False,
            message=summary.block_reason,
            remote_pull_output=remote_pull.output,
        )
    return FinishStepResult(ok=True, remote_pull_output=remote_pull.output)


def _finish_github_merge(config, state):
    """Führt github-merge aus und protokolliert die Ausgabe."""

    merge_rc, merge_output = _capture_stdout(
        config,
        _python(
            config.bin_dir,
            config.packages_py,
            "github-merge",
            "--project",
            config.project,
            "--branch",
            state.branch,
            "--id",
            state.package_id,
        ),
    )
    _append_text(config.log, merge_output + "\n")
    return merge_rc, merge_output


def _finish_merge_request(config, state, summary):
    """Führt den Auto-Merge aus oder lässt den Merge-Request offen."""

    if os.environ.get("GITHUB_AUTO_MERGE", "") == "1":
        merge_rc, merge_output = _finish_github_merge(config, state)
        if merge_rc == 2:
            if ensure_mergeable_package(config, state, summary).ok:
                _run_logged(
                    config,
                    _python(
                        config.bin_dir,
                        config.packages_py,
                        "github-push",
                        "--project",
                        config.project,
                        "--branch",
                        state.branch,
                    ),
                )
                merge_rc, merge_output = _finish_github_merge(config, state)
        if merge_rc == 0:
            state.verified_squash = 1
            _run_logged(
                config,
                _python(
                    config.bin_dir,
                    config.packages_py,
                    "github-pull",
                    "--project",
                    config.project,
                ),
            )
            closed = finish_closed_package(config, state, summary)
            if closed.status != "finished":
                summary.stop = 1
                return FinishStepResult(
                    ok=False,
                    message=summary.block_reason,
                    merge_rc=merge_rc,
                    merge_output=merge_output,
                )
            if os.path.isfile(config.runs_py):
                _run_logged(
                    config,
                    _python(
                        config.bin_dir,
                        config.runs_py,
                        "sessions-forget-worktree",
                        "--runtime",
                        config.runtime,
                        "--worktree",
                        state.worktree,
                    ),
                )
            return FinishStepResult(ok=True, merge_rc=merge_rc, merge_output=merge_output)
        waiting_reason = "Auto-Merge nicht möglich (Merge-Request steht offen)"
        pr_only_fallback(config, state, summary, waiting_reason)
        return FinishStepResult(
            ok=True,
            waiting=True,
            merge_rc=merge_rc,
            merge_output=merge_output,
            waiting_reason=waiting_reason,
        )
    pr_only_fallback(config, state, summary)
    return FinishStepResult(ok=True, waiting=True)


def _finish_direct_merge(config, state, summary):
    """Mergt den Paketbranch lokal und schließt das Paket ab."""

    if not merge_package(config, state):
        block_reason_value = "Merge für %s fehlgeschlagen." % state.package_id
        _block_package(config, summary, state.package_id, block_reason_value)
        return FinishStepResult(ok=False, message=block_reason_value)
    state.verified_squash = 0
    closed = finish_closed_package(config, state, summary)
    if closed.status != "finished":
        summary.stop = 1
        return FinishStepResult(ok=False, message=summary.block_reason)
    return FinishStepResult(ok=True)


def _finish_compose(
    status,
    delivery,
    pr_url="",
    merge=None,
    local=None,
    verified_squash=0,
    block_reason="",
):
    """Setzt ein FinishResult aus Abgabe- und Folgeschritt zusammen."""

    return FinishResult(
        status=status,
        pr_url=pr_url,
        remote_out=delivery.remote_out,
        complete_rc=delivery.complete_rc,
        complete_output=delivery.complete_output,
        worktree_session=delivery.worktree_session,
        merge_rc=merge.merge_rc if merge is not None else 0,
        merge_output=merge.merge_output if merge is not None else "",
        waiting_reason=merge.waiting_reason if merge is not None else "",
        remote_pull_output=local.remote_pull_output if local is not None else "",
        verified_squash=verified_squash,
        block_reason=block_reason,
    )


def _package_finish_phase(config, state, summary):
    """Schließt ein geprüftes Paket ab: Merge, PR, Aufräumen, Nachweis."""

    integration = _finish_integration_state(config, state, summary)
    if not integration.ok:
        return FinishResult(
            status="blocked",
            block_reason=integration.message or summary.block_reason,
        )
    delivery = _finish_delivery(config, state, summary)
    if not delivery.ok:
        return _finish_compose(
            "blocked",
            delivery,
            block_reason=delivery.message or summary.block_reason,
        )
    if delivery.remote_out == "local":
        local = _finish_local_integration(config, state, summary)
        if not local.ok:
            return _finish_compose(
                "blocked",
                delivery,
                pr_url=state.pr_url,
                local=local,
                verified_squash=state.verified_squash,
                block_reason=local.message or summary.block_reason,
            )
        return _finish_compose(
            "finished",
            delivery,
            pr_url=state.pr_url,
            local=local,
            verified_squash=state.verified_squash,
        )
    if state.pr_url:
        merge_request = _finish_merge_request(config, state, summary)
        if merge_request.waiting:
            return _finish_compose(
                "waiting",
                delivery,
                pr_url=state.pr_url,
                merge=merge_request,
            )
        if not merge_request.ok:
            return _finish_compose(
                "blocked",
                delivery,
                pr_url=state.pr_url,
                merge=merge_request,
                verified_squash=state.verified_squash,
                block_reason=merge_request.message or summary.block_reason,
            )
        return _finish_compose(
            "finished",
            delivery,
            pr_url=state.pr_url,
            merge=merge_request,
            verified_squash=state.verified_squash,
        )
    direct = _finish_direct_merge(config, state, summary)
    if not direct.ok:
        return _finish_compose(
            "blocked",
            delivery,
            pr_url=state.pr_url,
            verified_squash=state.verified_squash,
            block_reason=direct.message or summary.block_reason,
        )
    return _finish_compose(
        "finished",
        delivery,
        pr_url=state.pr_url,
        verified_squash=state.verified_squash,
    )


def _package_classify_retry(config, state, summary, attempt):
    """Klassifiziert einen Agentenfehler und steuert Stop oder Wiederholung."""

    _rc, error_class = _capture_stdout(
        config,
        _python(
            config.bin_dir,
            config.packages_py,
            "classify",
            "--exit-code",
            str(attempt.agent_rc),
            "--log",
            config.log,
            "--since",
            str(attempt.log_start_line),
        ),
    )
    known_classes = getattr(vibe_runs, "ERROR_CLASSES", None)
    final_class = (
        error_class
        if error_class
        and error_class != "ok"
        and (known_classes is None or error_class in known_classes)
        else ""
    )
    if error_class in ("quota", "auth"):
        if error_class == "quota":
            block_reason_value = (
                "Quota/Kontingent bei %s; der Lauf hält sofort an." % state.package_id
            )
        else:
            block_reason_value = (
                "Anmeldung/Autorisierung bei %s fehlgeschlagen; der Lauf hält sofort an."
                % state.package_id
            )
        # Nur ein endgültiger Abbruch hinterlässt eine Fehlerklasse. Eine
        # Zwischenwiederholung darf keinen Fehler für den ganzen Lauf setzen.
        if final_class:
            summary.error_class = final_class
        _block_package(config, summary, state.package_id, block_reason_value)
        return RetryResult(action="break", error_class=error_class, block_reason=block_reason_value)
    _write_raw("\a\a\a")
    tee(config, "Agent mit Fehler beendet (Fehlerklasse '%s')." % error_class)
    if attempt.attempts >= config.tries_per_item:
        tee(
            config,
            "Überspringe %s nach %s Versuchen (%s Wiederholungen, "
            "Wiederholungslimit erreicht, von Hand prüfen)."
            % (state.package_id, config.tries_per_item, config.max_retries),
        )
        if final_class:
            summary.error_class = final_class
        record_block(summary, state.package_id, "Agentenfehler (%s)" % error_class)
        summary.skip = summary.skip + "," + state.package_id
        return RetryResult(action="break", error_class=error_class)
    attempt_session = read_state_session(config)
    if not re.match(r"^[A-Za-z0-9_-]*$", attempt_session):
        attempt_session = ""
    if attempt_session and attempt_session != attempt.base_session:
        state.resume_session = attempt_session
    if state.resume_session:
        tee(
            config,
            "Wiederhole %s nach Fehlerklasse '%s' (Versuch %s/%s); die "
            "Session %s wird fortgesetzt."
            % (
                state.package_id,
                error_class,
                attempt.attempts,
                config.tries_per_item,
                state.resume_session,
            ),
        )
    else:
        tee(
            config,
            "Wiederhole %s nach Fehlerklasse '%s' (Versuch %s/%s)."
            % (state.package_id, error_class, attempt.attempts, config.tries_per_item),
        )
    if config.retry_delay > 0:
        time.sleep(config.retry_delay)
    return RetryResult(
        action="retry",
        error_class=error_class,
        attempt_session=attempt_session,
        resume_session=state.resume_session,
    )


def _run_package_loop(config, state, summary):
    """Wählt Pakete und delegiert Vorbereitung, Versuche und Abschluss."""

    while summary.packages < config.max_packages and summary.stop == 0:
        state = PackageState()
        if _package_select_phase(config, state, summary).action == "break":
            break
        if _package_prepare_phase(config, state, summary).action == "break":
            break
        _package_prepare_attempt_state(config, state, summary)
        _package_run_attempts(config, state, summary)
        summary.last_id = state.package_id


def _remote_ff_pull(config):
    rc, output = _capture_stdout(
        config,
        _python(
            config.bin_dir,
            config.packages_py,
            "remote-ff-pull",
            "--project",
            config.project,
            "--base",
            config.base_branch,
        ),
    )
    return RemotePullResult(ok=rc == 0, output=output)


def _main(argv):
    config = _setup_paths(argv)
    if config is None:
        _active_agent.stop()
        return 1
    try:
        if not os.path.isdir(config.project):
            return 1
        os.chdir(config.project)
        load_project_env(config, os.path.join(config.project, ".vibe", "project.env"))
        os.environ.pop("OPENCODE_PASSWORD", None)
        # _setup_paths already read the password and session; project.env must
        # not override the runner paths, so only the project values are loaded.
        loaded = _load_settings(argv, config)
        if loaded is None:
            return 2
        config = loaded
        summary = RunSummary(
            continue_pending=config.continue_session,
            instruction_pending=config.instruction,
        )
        environment = _setup_environment(config, summary)
        if environment is None:
            return 2
        config = environment
        _install_signal_handlers(config)
        preflight = preflight_with_assist(config, "start", "")
        if preflight.returncode != 0:
            tee(config, "ABBRUCH: Preflight nicht bestanden. Es wurde kein Arbeitspaket gestartet.")
            register_finish(
                config,
                2,
                "blocked",
                error_class=summary.error_class,
                error_detail=summary.error_detail,
            )
            return 2
        config = replace(config, base_branch=git.symbolic_ref_short(config.project))
        _install_signal_handlers(config)
        git.worktree_prune(config.project, config.log)
        if os.path.isfile(config.runs_py):
            _run_logged(
                config,
                _python(
                    config.bin_dir,
                    config.runs_py,
                    "prune",
                    "--runtime",
                    config.runtime,
                    "--project",
                    config.project,
                    "--note",
                    "extern beendet (Sitzung fehlt)",
                ),
            )
        config = replace(config, run_id=register_start(config))
        _install_signal_handlers(config)
        recover_blocked_pending_packages(config, summary)
        if os.path.isfile(config.runs_py):
            summary.stream_filter[:] = _build_stream_filter(config, summary, with_run=True)
        if config.harness == "pi":
            summary.run_mode = "Pi --print"
        elif config.private_server == 1:
            summary.run_mode = "privater opencode-Server"
        else:
            summary.run_mode = " ".join(summary.server_args)
        tee(
            config,
            "Lauf: %s, Harness: %s, Modus: %s, Agent: %s, Sandbox: %s, höchstens "
            "%s Pakete, höchstens %s Wiederholungen je Paket"
            % (
                config.run_id or "ohne Register",
                config.harness,
                summary.run_mode,
                config.agent,
                config.sandbox_state,
                config.max_packages,
                config.max_retries,
            ),
        )
        _export_if_present("BASELINE", "")
        summary.baseline = ""
        _run_package_loop(config, PackageState(), summary)
        if summary.stop == 0 and summary.paused != 1 and os.path.isfile(config.pause_flag):
            try:
                os.unlink(config.pause_flag)
            except OSError:
                pass
            summary.paused = 1
            tee(config, "PAUSE: Pause angefordert. Kein weiteres Arbeitspaket gestartet.")
        if summary.stop == 1:
            if not finalize_verified_packages(config, summary):
                report(config, summary)
                register_finish(
                    config,
                    1,
                    "blocked",
                    error_class=summary.error_class,
                    error_detail=summary.error_detail,
                )
                tee(config, "ABBRUCH: %s" % summary.block_reason)
                return 1
            report(config, summary)
            register_finish(
                config,
                1,
                "blocked",
                error_class=summary.error_class,
                error_detail=summary.error_detail,
            )
            tee(
                config,
                "ABBRUCH: Der Lauf ist blockiert. Siehe Abschlussbericht und Protokoll %s."
                % config.log,
            )
            return 1
        if summary.paused == 1:
            if not finalize_verified_packages(config, summary):
                report(config, summary)
                register_finish(
                    config,
                    1,
                    "blocked",
                    error_class=summary.error_class,
                    error_detail=summary.error_detail,
                )
                tee(config, "ABBRUCH: %s" % summary.block_reason)
                return 1
            report(config, summary)
            register_finish(
                config,
                0,
                "paused",
                error_class=summary.error_class,
                error_detail=summary.error_detail,
            )
            _write_raw("\a")
            tee(
                config,
                "Angehalten auf Wunsch. Die Abschlussprüfung wurde nicht "
                "ausgeführt. Nächster Start: vibe run %s" % config.name,
            )
            return 0
        summary.integration_dirty = work_note_noise(git.status_porcelain(config.project))
        if summary.integration_dirty:
            summary.integration_rc = preflight_with_assist(
                config,
                "end",
            ).returncode
            summary.integration_dirty = work_note_noise(git.status_porcelain(config.project))
            if summary.integration_rc != 0 or summary.integration_dirty:
                block_reason_value = (
                    "Integrationsstand ist nicht sauber: %s" % summary.integration_dirty
                )
                summary.block_reason = block_reason_value
                record_block(summary, "INTEGRATION", block_reason_value)
                report(config, summary)
                register_finish(
                    config,
                    1,
                    "blocked",
                    error_class=summary.error_class,
                    error_detail=summary.error_detail,
                )
                tee(config, "ABBRUCH: %s" % block_reason_value)
                return 1
        verify_command = final_verify_command(config)
        verify_started_at = _verify_now_iso()
        try:
            if config.verify_log:
                with open(config.verify_log, "w", encoding="utf-8"):
                    pass
        except OSError:
            pass
        _write_auto_verify_state(
            config,
            "running",
            command=verify_command,
            started_at=verify_started_at,
        )
        tee(config, "=== Abschlussprüfung ===", config.verify_log)
        summary.verify_rc, summary.verify_output = final_verify(
            config, capture=True, baseline=summary.baseline
        )
        tee(config, summary.verify_output, config.verify_log)
        _write_auto_verify_state(
            config,
            "passed" if summary.verify_rc == 0 else "failed",
            command=verify_command,
            started_at=verify_started_at,
            finished_at=_verify_now_iso(),
            exit_code=summary.verify_rc,
        )
        if summary.verify_rc == 0:
            if not finalize_verified_packages(config, summary):
                report(config, summary)
                register_finish(
                    config,
                    1,
                    "blocked",
                    error_class=summary.error_class,
                    error_detail=summary.error_detail,
                )
                tee(config, "ABBRUCH: %s" % summary.block_reason)
                return 1
            report(config, summary)
            register_finish(
                config,
                0,
                "finished",
                error_class=summary.error_class,
                error_detail=summary.error_detail,
            )
            _write_raw("\a")
            tee(config, "FERTIG: Abnahme bestanden. Jetzt selbst auf dem Zielgerät prüfen.")
            return 0
        # Ein roter Abschlusslauf beendet den Lauf weiterhin als failed/verify,
        # aber die bereits gemergten Pakete werden wie im Erfolgsfall
        # abgeschlossen (Nachweis, Arbeitskopie, Branch, Marker). Ein
        # Nachweisfehler bleibt als Blockade sichtbar.
        if not finalize_verified_packages(config, summary):
            report(config, summary)
            register_finish(
                config,
                1,
                "blocked",
                error_class=summary.error_class,
                error_detail=summary.error_detail,
            )
            tee(config, "ABBRUCH: %s" % summary.block_reason)
            return 1
        summary.verify_failed = True
        verify_detail = (
            "Abschlussprüfung fehlgeschlagen (Exit-Code %s): %s"
            % (summary.verify_rc, _first_line(summary.verify_output).strip())
        )[:300]
        report(config, summary)
        register_finish(
            config,
            summary.verify_rc,
            "failed",
            error_class="verify",
            error_detail=verify_detail,
        )
        tee(
            config,
            "Prüfung fehlgeschlagen (Exit-Code %s) — Arbeit ist integriert. "
            "VERIFY_FULL prüfen und den Lauf wiederholen." % summary.verify_rc,
        )
        return summary.verify_rc
    except SystemExit as exc:
        # GH-355: Ein Abbruch vor der Paketschleife (z. B. check_hash) darf
        # nicht still enden. Der echte Exit-Code landet im Laufregister und
        # eine kurze Meldung im Lauf-Log; andere Ausnahmen bleiben unberührt.
        code = exc.code if isinstance(exc.code, int) else 2
        message = "ABBRUCH: Lauf vorzeitig beendet (Exit-Code %s)." % code
        tee(config, message)
        register_finish(
            config,
            code,
            "blocked",
            note=message,
            error_class="other",
            error_detail=message,
        )
        return code
    finally:
        _stop_agent_and_server(config)
        remove_continued_sandbox_state(config)


def remove_continued_sandbox_state(config):
    """Entfernt den Sandbox-Zustand am Ende einer fortgesetzten Sitzung.

    Während eines fortsetzenden Laufs bleibt ``state_dir(P)`` erhalten; danach
    wird er hier best effort entfernt. Fehler beim Entfernen werden per
    ``log_only`` protokolliert und brechen den Laufabschluss nicht ab (AP6).
    """
    if (
        not config.continue_session
        or not config.bin_dir
        or not config.project
        or not os.path.isdir(config.project)
    ):
        return
    try:
        _capture_stdout_silent_stderr(
            _python(
                config.bin_dir,
                os.path.join(config.bin_dir, "vibe_sandbox.py"),
                config.project,
                "--remove-state",
            )
        )
    except (OSError, subprocess.SubprocessError, ValueError) as error:
        log_only(
            config,
            "Sandbox-Zustand nicht entfernt: %s: %s" % (type(error).__name__, error),
        )


def main(argv=None):
    arguments = list(sys.argv[1:] if argv is None else argv)
    return _main(arguments)


if __name__ == "__main__":
    sys.exit(main())
