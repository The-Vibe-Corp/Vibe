#!/usr/bin/env python3
"""Sandbox-Kontext des unabhängigen Vibe Assistant (GH-307).

Der Assistant läuft im OpenCode-Runtime ohne Projektbindung. Diese Sandbox
ersetzt das bisher offene ``$HOME`` durch eine minimale, Vibe-bezogene
Sicht: die Vibe-Installation, die OpenCode-Konfiguration, alle registrierten
Projektwurzeln, wenige Systempfade für den Start sowie die schreibbare
Laufzeit und ein eigenes Arbeitsverzeichnis. Alles andere — insbesondere
``~/.ssh``, ``~/.gnupg``, ``~/.aws``, ``~/.config`` außer ``opencode`` und
fremde Verzeichnisse — bleibt unerreichbar.

Die Betriebssystemgrenze ist bubblewrap; die Regeln in
:func:`vibe_agent_rules.assistant_rules` sind eine zweite, weichere Schicht.
:class:`PathPolicy` ist die gemeinsame, testbare Pfadprüfung: deny-first,
mit ``os.path.realpath`` aufgelöst, Grenzen über ``os.path.commonpath``
statt Zeichenkettenanfang. Eine ausdrücklich aktivierte Sandbox bricht ohne
bubblewrap mit :class:`ValueError` ab; im Modus ``auto`` liefert
:func:`wrap` ohne bubblewrap unverändert die Eingabeargumente, ohne einen
Schutz zu behaupten.

Die Mount-Ableitung ist deterministisch und nach ``(target, mode)``
dedupliziert. Sie wird aus ``vibe_projects.roots()`` und den aufgelösten
Vibe-Pfaden abgeleitet, nicht hartkodiert. Jede Einhängequelle wird mit
``os.path.realpath`` aufgelöst; Quellen in Sperrbereichen und
Ticket-Speicher außerhalb ihres Projektordners brechen mit
:class:`ValueError` ab, statt Geheimnisse einzubinden.
"""

import os
import shutil
import sys
from dataclasses import asdict, dataclass

from vibe import vibe_audit, vibe_paths, vibe_projects, vibe_sandbox

ASSISTANT_WORK = "assistant-work"
BWRAP = "bwrap"
OPENCODE = "opencode"
OPENCODE_DIRS = ("data", "cache", "state", "tmp")
SYSTEM_DIRS = ("/usr", "/bin", "/sbin", "/lib", "/lib32", "/lib64")
ETC_ENTRIES = (
    "passwd",
    "group",
    "nsswitch.conf",
    "ld.so.cache",
    "ld.so.conf",
    "ld.so.conf.d",
    "localtime",
    "resolv.conf",
    "hosts",
    "ssl",
)
SPECIAL_MOUNTS = ("/proc", "/dev")
OFF_VALUES = ("off", "false", "0", "no")
DENY_HOME_ENTRIES = (".ssh", ".gnupg", ".aws")
DENY_CONFIG_NAME = ".config"
NETWORK_ISOLATED_VALUES = ("isolated", "isolate", "none", "off", "0", "false", "no")
OPENCODE_CONFIG_REL = os.path.join(".config", OPENCODE)
SANDBOX_PATH_DIRS = ("/usr/local/bin", "/usr/bin", "/bin", "/usr/local/sbin", "/usr/sbin", "/sbin")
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
ENV_PASSTHROUGH = ("LANG", "LC_ALL", "LC_CTYPE", "TERM", "TZ", *PROXY_ENV_KEYS)


@dataclass(frozen=True)
class Mount:
    """Ein bubblewrap-Einhängepunkt; ``source == target`` bei normalen Mounts."""

    source: str
    target: str
    mode: str


def _environ(environ):
    return dict(os.environ if environ is None else environ)


def _paths(paths):
    return vibe_paths.current() if paths is None else paths


def _norm(path):
    try:
        text = os.fspath(path)
    except TypeError as error:
        raise ValueError(f"Pfad ist ungültig: {path!r}") from error
    if isinstance(text, bytes):
        text = os.fsdecode(text)
    return os.path.abspath(os.path.expanduser(str(text)))


def _is_same_or_ancestor(path, target):
    """True, wenn ``path`` gleich ``target`` ist oder es als Verzeichnis umfasst."""
    try:
        return os.path.commonpath([path, target]) == path
    except ValueError:
        return False


def _home(environ):
    return _norm(environ.get("HOME") or "~")


def _bwrap_path(environ):
    """bubblewrap aus der Umgebung; ein ausdrücklich leerer Wert gilt als "kein bwrap"."""
    if "VIBE_BWRAP" in environ:
        value = str(environ.get("VIBE_BWRAP") or "").strip()
        return value or None
    return shutil.which(BWRAP, path=environ.get("PATH"))


def _platform(environ):
    """Fähigkeit der Plattform; ein leeres ``VIBE_BWRAP`` deaktiviert sie ausdrücklich."""
    explicit = str(environ.get("VIBE_BWRAP") or "")
    if "VIBE_BWRAP" in environ and not explicit.strip():
        return vibe_sandbox.platform_state(environ=environ, which=lambda name: None)
    return vibe_sandbox.platform_state(
        environ=environ, which=lambda name: shutil.which(name, path=environ.get("PATH"))
    )


def _mode(environ):
    value = str(environ.get("VIBE_ASSISTANT_SANDBOX") or "auto").strip().lower()
    return value or "auto"


def _network(environ):
    value = str(environ.get("VIBE_ASSISTANT_NETWORK") or "shared").strip().lower()
    return "isolated" if value in NETWORK_ISOLATED_VALUES else "shared"


def _opencode_layout(scratch):
    base = os.path.join(_norm(scratch), OPENCODE)
    return {name: os.path.join(base, name) for name in OPENCODE_DIRS}


def scratch_dir(runtime=None):
    """Schreibbares Arbeitsverzeichnis des Assistants (``<runtime>/assistant-work``)."""
    base = vibe_paths.current().runtime if runtime is None else runtime
    return os.path.join(_norm(base), ASSISTANT_WORK)


def _deny_source(real_path, deny_roots):
    """Gibt den Sperrbereich zurück, der ``real_path`` umfasst (oder ``None``)."""
    for root in deny_roots:
        if _is_same_or_ancestor(os.path.realpath(root), real_path):
            return root
    return None


def _ticket_stores(roots, deny_roots):
    """Vorhandene ``.vibe/tickets.json`` je Projekt unterhalb der Wurzeln.

    Ein Speicher wird nur eingebunden, wenn sein ``realpath`` im besitzenden
    Projektordner bleibt und nicht in einem Sperrbereich liegt. Andernfalls
    bricht der Aufbau mit :class:`ValueError` ab (fail closed), damit ein
    Symlink auf ``~/.ssh`` niemals als Schreibbindung endet.
    """
    stores = []
    for root in roots:
        base = _norm(root)
        projects = [base]
        try:
            projects += [
                os.path.join(base, name)
                for name in sorted(os.listdir(base))
                if not name.startswith((".", "_"))
            ]
        except OSError:
            pass
        for project in projects:
            store = os.path.join(project, ".vibe", "tickets.json")
            if not os.path.isfile(store):
                continue
            real_project = os.path.realpath(project)
            real_store = os.path.realpath(store)
            if not _is_same_or_ancestor(real_project, real_store):
                raise ValueError(
                    "Ticket-Speicher "
                    + store
                    + " liegt nach Auflösung außerhalb des Projektordners "
                    + project
                    + "; die Assistant-Sandbox bricht ab, statt fremde Pfade "
                    "einzubinden."
                )
            denied = _deny_source(real_store, deny_roots)
            if denied:
                raise ValueError(
                    "Ticket-Speicher "
                    + store
                    + " liegt im gesperrten Bereich "
                    + denied
                    + "; die Assistant-Sandbox bricht ab, statt Geheimnisse "
                    "einzubinden."
                )
            stores.append(_norm(store))
    return sorted(stores)


def mount_spec(paths=None, environ=None, runtime=None, scratch=None):
    """Deterministische, nach ``(target, mode)`` deduplizierte Einhängepunkte."""
    paths = _paths(paths)
    environ = _environ(environ)
    runtime_path = _norm(paths.runtime if runtime is None else runtime)
    scratch_path = _norm(scratch if scratch is not None else scratch_dir(runtime=runtime_path))
    home = _home(environ)
    deny_roots = _deny_roots(home, environ)
    candidates = []

    def add(source, target, mode):
        real_source = os.path.realpath(_norm(source))
        denied = _deny_source(real_source, deny_roots)
        if denied:
            raise ValueError(
                "Einhängequelle "
                + real_source
                + " liegt im gesperrten Bereich "
                + denied
                + "; die Assistant-Sandbox bricht ab, statt Geheimnisse "
                "einzubinden."
            )
        candidates.append(Mount(real_source, _norm(target), mode))

    if paths.install:
        add(paths.install, paths.install, "ro")
    config = os.path.join(home, OPENCODE_CONFIG_REL)
    add(config, config, "ro")
    opencode_bin = shutil.which(OPENCODE, path=environ.get("PATH"))
    if opencode_bin:
        add(opencode_bin, os.path.realpath(opencode_bin), "ro")
    roots = [_norm(root) for root in vibe_projects.roots()]
    protected = [home, *deny_roots]
    for root in roots:
        real_root = os.path.realpath(root)
        for target in protected:
            if _is_same_or_ancestor(real_root, os.path.realpath(target)):
                raise ValueError(
                    "Projektwurzel "
                    + root
                    + " ist gleich oder umfasst den gesperrten Bereich "
                    + target
                    + "; die Assistant-Sandbox bricht ab, statt Geheimnisse "
                    "einzubinden."
                )
    for root in roots:
        add(root, root, "ro")
    for name in SYSTEM_DIRS:
        if os.path.exists(name):
            add(os.path.realpath(name), name, "ro")
    for name in ETC_ENTRIES:
        target = os.path.join("/etc", name)
        if os.path.exists(target):
            add(target, target, "ro")
    for name in SPECIAL_MOUNTS:
        if os.path.exists(name):
            add(name, name, "ro")

    add(runtime_path, runtime_path, "rw")
    add(scratch_path, scratch_path, "rw")
    for store in _ticket_stores(roots, deny_roots):
        add(store, store, "rw")
    for directory in _opencode_layout(scratch_path).values():
        add(directory, directory, "rw")

    unique = {}
    for mount in candidates:
        unique.setdefault((mount.target, mount.mode), mount)
    return [unique[key] for key in sorted(unique)]


def _policy_root(target):
    """Systempfade dienen dem Start, gehören aber nicht zur Assistant-Allowlist."""
    if target in SYSTEM_DIRS or target in SPECIAL_MOUNTS:
        return False
    return not (target == "/etc" or target.startswith("/etc" + os.sep))


def _deny_roots(home, environ):
    """Sperrbereiche: Secret-Verzeichnisse, fremdes ``.config`` und Host-OpenCode-Daten."""
    roots = [os.path.join(home, name) for name in DENY_HOME_ENTRIES]
    config = os.path.join(home, DENY_CONFIG_NAME)
    try:
        config_names = sorted(os.listdir(config))
    except OSError:
        config_names = []
    for name in config_names:
        if name == OPENCODE:
            continue
        roots.append(os.path.join(config, name))
    for key, fallback in (
        ("XDG_DATA_HOME", os.path.join(".local", "share")),
        ("XDG_STATE_HOME", os.path.join(".local", "state")),
        ("XDG_CACHE_HOME", ".cache"),
    ):
        base = environ.get(key)
        base = _norm(base) if base else os.path.join(home, fallback)
        roots.append(os.path.join(base, OPENCODE))
    return roots


class PathPolicy:
    """Deny-first-Pfadprüfung mit realpath und gemeinsamer Pfadwurzel."""

    def __init__(self, read_roots, write_roots, deny_roots=()):
        self.read_roots = self._normalize(read_roots)
        self.write_roots = self._normalize(write_roots)
        self.deny_roots = self._normalize(deny_roots)

    @staticmethod
    def _normalize(roots):
        result = []
        for root in roots or ():
            try:
                text = _norm(root)
            except (TypeError, ValueError):
                continue
            if text:
                result.append(os.path.realpath(text))
        return tuple(dict.fromkeys(result))

    @staticmethod
    def _within(path, root):
        try:
            return path == root or os.path.commonpath([path, root]) == root
        except ValueError:
            return False

    def check(self, path, write=False):
        """Ergebnis ``{"allowed", "path", "reason"}`` für einen Pfad."""
        try:
            if path is None:
                raise ValueError("Pfad fehlt")
            text = os.fspath(path)
            if isinstance(text, bytes):
                text = os.fsdecode(text)
            if not text.strip():
                raise ValueError("Pfad ist leer")
            if "\x00" in text:
                raise ValueError("Pfad enthält ein Steuerzeichen")
            real = os.path.realpath(os.path.abspath(os.path.expanduser(text)))
        except (TypeError, ValueError, OSError) as error:
            return {
                "allowed": False,
                "path": "",
                "reason": "Pfad ist leer oder ungültig: " + str(error),
            }
        for root in self.deny_roots:
            if self._within(real, root):
                return {
                    "allowed": False,
                    "path": real,
                    "reason": "Pfad liegt in einem gesperrten Bereich: " + root,
                }
        allowed = self.write_roots if write else self.read_roots + self.write_roots
        for root in allowed:
            if self._within(real, root):
                return {"allowed": True, "path": real, "reason": "Pfad ist erlaubt: " + root}
        return {
            "allowed": False,
            "path": real,
            "reason": "Pfad liegt außerhalb der erlaubten Wurzeln",
        }

    def require(self, path, write=False):
        """Liefert den realpath oder wirft ``ValueError`` mit dem Grund."""
        result = self.check(path, write=write)
        if not result["allowed"]:
            raise ValueError(result["reason"])
        return result["path"]


def path_policy(paths=None, environ=None):
    """Pfadprüfung aus den Einhängepunkten plus ausdrücklichen Sperrbereichen."""
    paths = _paths(paths)
    environ = _environ(environ)
    mounts = mount_spec(paths=paths, environ=environ, runtime=paths.runtime)
    read_roots = [
        mount.target for mount in mounts if mount.mode == "ro" and _policy_root(mount.target)
    ]
    write_roots = [mount.target for mount in mounts if mount.mode == "rw"]
    return PathPolicy(read_roots, write_roots, _deny_roots(_home(environ), environ))


def command_env(paths=None, environ=None, runtime=None, scratch=None):
    """Umgebung des Sandbox-Prozesses mit sandbox-lokalen OpenCode-Orten."""
    paths = _paths(paths)
    environ = _environ(environ)
    runtime_path = _norm(paths.runtime if runtime is None else runtime)
    scratch_path = _norm(scratch if scratch is not None else scratch_dir(runtime=runtime_path))
    layout = _opencode_layout(scratch_path)
    return {
        "HOME": _home(environ),
        "VIBE": _norm(paths.workspace),
        "VIBE_INSTALL": _norm(paths.install),
        "VIBE_RUNTIME": runtime_path,
        "VIBE_STATE": _norm(paths.state),
        "XDG_DATA_HOME": layout["data"],
        "XDG_CACHE_HOME": layout["cache"],
        "XDG_STATE_HOME": layout["state"],
        "TMPDIR": layout["tmp"],
    }


def _job_token_value(job_token):
    """Sicherer, nichtleerer String-Token oder ``""`` für ungültige Eingaben."""
    if not isinstance(job_token, str):
        return ""
    return job_token if job_token.strip() else ""


def sandbox_env(paths=None, environ=None, runtime=None, scratch=None, job_token=None):
    """Kontrollierte Kindumgebung: fester Grundstock statt des Host-Environments.

    Host-Zugangsdaten (Provider-Schlüssel, ``OPENCODE_PASSWORD``,
    ``SSH_AUTH_SOCK`` und Ähnliches) gelangen nie in die Sandbox. Übernommen
    werden nur der sichere ``PATH``, Sprach-/Terminalvariablen, die
    Standard-Proxyvariablen (:data:`PROXY_ENV_KEYS`, getrimmt und nur wenn
    nicht leer) und die sandbox-lokalen Vibe-Pfade aus :func:`command_env`.
    Proxywerte werden nicht ausgegeben. Ein explizit übergebener Job-Token
    wird als einziger auftragsspezifischer Wert ergänzt.
    """
    environ = _environ(environ)
    values = command_env(paths=paths, environ=environ, runtime=runtime, scratch=scratch)
    home = _home(environ)
    values["PATH"] = os.pathsep.join([os.path.join(home, ".local", "bin"), *SANDBOX_PATH_DIRS])
    for key in ENV_PASSTHROUGH:
        value = str(environ.get(key) or "").strip()
        if value:
            values[key] = value
    token = _job_token_value(job_token)
    if token:
        values["VIBE_CHAT_JOB_TOKEN"] = token
    return values


def _executable(path):
    return bool(path) and os.path.isfile(path) and os.access(path, os.X_OK)


def _vibe_launcher(paths, environ):
    """realpath des Vibe-Starters, damit der Link im Sandbox-Home das Install findet."""
    candidates = [
        os.path.join(paths.install, "bin", "vibe") if paths.install else "",
        shutil.which("vibe", path=environ.get("PATH")) or "",
        os.path.join(paths.code_bin, "vibe") if paths.code_bin else "",
    ]
    for candidate in candidates:
        if candidate and os.path.exists(candidate):
            return os.path.realpath(candidate)
    return None


def _unshare_net(environ, unshare_net):
    if unshare_net is None:
        return _network(environ) == "isolated"
    return bool(unshare_net)


def bwrap_argv(
    command,
    bwrap=None,
    paths=None,
    environ=None,
    runtime=None,
    scratch=None,
    chdir=None,
    unshare_net=None,
    job_token=None,
):
    """Baut die deterministische bubblewrap-Argumentliste; fail closed."""
    command = list(command)
    if not command:
        raise ValueError("Kein Befehl angegeben")
    paths = _paths(paths)
    environ = _environ(environ)
    executable = _bwrap_path(environ) if bwrap is None else (str(bwrap).strip() or None)
    if not _executable(executable):
        raise ValueError(
            "bubblewrap (bwrap) fehlt oder ist nicht ausführbar; die "
            "Assistant-Sandbox bricht ab, statt ohne Schutz zu starten."
        )
    runtime_path = _norm(paths.runtime if runtime is None else runtime)
    scratch_path = _norm(scratch if scratch is not None else scratch_dir(runtime=runtime_path))
    layout = _opencode_layout(scratch_path)
    for directory in [scratch_path, *layout.values()]:
        problem = vibe_sandbox._ensure_dir(directory)
        if problem:
            raise ValueError(problem)
    # Sandbox-lokale OpenCode-Datenbank: nur Zugangsdaten, keine Host-Sitzungen.
    vibe_sandbox._seed_opencode_credentials(layout["data"])

    mounts = mount_spec(paths=paths, environ=environ, runtime=runtime_path, scratch=scratch_path)
    home = _home(environ)
    argv = [
        executable,
        "--clearenv",
        "--tmpfs",
        "/",
        "--proc",
        "/proc",
        "--dev",
        "/dev",
        "--tmpfs",
        "/tmp",
    ]
    for directory in (
        home,
        os.path.join(home, ".config"),
        os.path.join(home, ".local"),
        os.path.join(home, ".local", "bin"),
    ):
        if directory != "/":
            argv += ["--dir", directory]
    launcher = _vibe_launcher(paths, environ)
    if launcher:
        argv += ["--symlink", launcher, os.path.join(home, ".local", "bin", "vibe")]
    for mount in mounts:
        if mount.target in SPECIAL_MOUNTS:
            continue
        argv += ["--ro-bind" if mount.mode == "ro" else "--bind", mount.source, mount.target]
    argv += ["--unshare-pid", "--die-with-parent", "--new-session"]
    if _unshare_net(environ, unshare_net):
        argv += ["--unshare-net"]
    argv += ["--chdir", _norm(chdir) if chdir else scratch_path]
    for key, value in sandbox_env(
        paths=paths,
        environ=environ,
        runtime=runtime_path,
        scratch=scratch_path,
        job_token=job_token,
    ).items():
        argv += ["--setenv", key, value]
    argv += ["--"] + command
    return argv


def status(paths=None, environ=None):
    """Beschreibt die Assistant-Sandbox, ohne Prozesse zu starten."""
    paths = _paths(paths)
    environ = _environ(environ)
    platform = _platform(environ)
    mode = _mode(environ)
    if mode in OFF_VALUES:
        enabled = False
        error = None
    elif platform["available"]:
        enabled = True
        error = None
    else:
        enabled = False
        error = (
            "bubblewrap (bwrap) fehlt oder ist nicht ausführbar; die "
            "Assistant-Sandbox startet nicht ohne Schutz."
        )
    scratch = scratch_dir(runtime=paths.runtime)
    mounts = mount_spec(paths=paths, environ=environ, runtime=paths.runtime, scratch=scratch)
    return {
        "enabled": enabled,
        "bwrap": platform["bwrap"],
        "mounts": [asdict(mount) for mount in mounts],
        "scratch": scratch,
        "runtime": paths.runtime,
        "network": _network(environ),
        "error": error,
    }


def check(paths=None, environ=None):
    """Prüft bwrap, Einhängequellen und die deny-first-Pfadprüfung."""
    paths = _paths(paths)
    environ = _environ(environ)
    platform = _platform(environ)
    if not platform["available"]:
        state = status(paths=paths, environ=environ)
        return {
            "ok": False,
            "message": state["error"]
            or "bubblewrap (bwrap) fehlt; die Assistant-Sandbox ist nicht startbar.",
        }
    runtime_path = _norm(paths.runtime)
    scratch_path = scratch_dir(runtime=runtime_path)
    layout = _opencode_layout(scratch_path)
    for directory in [scratch_path, *layout.values()]:
        problem = vibe_sandbox._ensure_dir(directory)
        if problem:
            return {"ok": False, "message": "Arbeitsverzeichnis nicht anlegbar: " + problem}
    mounts = mount_spec(paths=paths, environ=environ, runtime=runtime_path, scratch=scratch_path)
    for mount in mounts:
        if not os.path.exists(mount.source):
            return {"ok": False, "message": "Einhängequelle fehlt: " + mount.source}
    policy = path_policy(paths=paths, environ=environ)
    home = _home(environ)
    denied = [
        home,
        os.path.join(home, ".ssh", "id_rsa"),
        os.path.join(home, ".gnupg", "secret"),
        os.path.join(home, ".aws", "secret"),
        os.path.join(home, DENY_CONFIG_NAME, "other", "token"),
    ]
    for target in denied:
        if policy.check(target)["allowed"]:
            return {
                "ok": False,
                "message": "Pfadprüfung erlaubt einen gesperrten Pfad: " + target,
            }
    escape = os.path.join(paths.workspace, "..", "assistant-sandbox-escape")
    if policy.check(escape)["allowed"]:
        return {
            "ok": False,
            "message": "Pfadprüfung erlaubt einen ..-Ausbruch: " + escape,
        }
    link = os.path.join(scratch_path, "escape-check")
    try:
        if os.path.lexists(link):
            os.unlink(link)
        os.symlink(os.path.join(home, ".ssh"), link)
        if policy.check(os.path.join(link, "id_rsa"))["allowed"]:
            return {
                "ok": False,
                "message": "Pfadprüfung erlaubt einen Symlink-Ausbruch: " + link,
            }
    except OSError:
        pass
    finally:
        try:
            if os.path.islink(link):
                os.unlink(link)
        except OSError:
            pass
    return {
        "ok": True,
        "message": "Assistant-Sandbox ist bereit: %d Einhängepunkte, bubblewrap %s."
        % (len(mounts), platform["bwrap"]),
    }


def run(
    command,
    bwrap=None,
    paths=None,
    environ=None,
    runtime=None,
    scratch=None,
    chdir=None,
    unshare_net=None,
    job_token=None,
):
    """Startet den Befehl in der Sandbox über ``os.execvpe``; 2 bei Fehlern."""
    command = list(command)
    if not command:
        print("Kein Befehl angegeben.", file=sys.stderr)
        return 2
    paths = _paths(paths)
    environ = _environ(environ)
    runtime_path = _norm(paths.runtime if runtime is None else runtime)
    session = vibe_audit.session_id(environ)
    if chdir:
        decision = path_policy(paths=paths, environ=environ).check(chdir)
        if not decision["allowed"]:
            vibe_audit.record(
                "sandbox",
                tool="assistant",
                args={"command": command, "chdir": chdir},
                decision="deny",
                reason=decision["reason"],
                session=session,
                runtime=runtime_path,
            )
            print("Arbeitsverzeichnis verweigert: " + decision["reason"], file=sys.stderr)
            return 2
    try:
        argv = bwrap_argv(
            command,
            bwrap=bwrap,
            paths=paths,
            environ=environ,
            runtime=runtime_path,
            scratch=scratch,
            chdir=chdir,
            unshare_net=unshare_net,
            job_token=job_token,
        )
    except ValueError as error:
        print(str(error), file=sys.stderr)
        return 2
    vibe_audit.record(
        "sandbox",
        tool="assistant",
        args={"command": command},
        decision="allow",
        session=session,
        runtime=runtime_path,
    )
    try:
        os.execvpe(argv[0], argv, dict(environ))
    except OSError as error:
        print("Assistant-Sandbox nicht ausführbar: " + str(error), file=sys.stderr)
        return 2
    return 2


def wrap(
    argv,
    cwd=None,
    bwrap=None,
    paths=None,
    environ=None,
    runtime=None,
    scratch=None,
    unshare_net=None,
    job_token=None,
):
    """Sandbox-argv bei aktiver Sandbox, sonst die unveränderte Eingabe.

    ``auto`` ohne bubblewrap läuft unverändert (kein stiller Anspruch auf
    Schutz), eine ausdrücklich aktivierte Sandbox bricht dagegen ab.
    """
    command = list(argv)
    environ = _environ(environ)
    mode = _mode(environ)
    if mode in OFF_VALUES:
        return command
    if not _platform(environ)["available"]:
        if mode == "auto":
            return command
        raise ValueError(
            "bubblewrap (bwrap) fehlt oder ist nicht ausführbar; die "
            "ausdrücklich aktivierte Assistant-Sandbox startet nicht ohne Schutz."
        )
    return bwrap_argv(
        command,
        bwrap=bwrap,
        paths=paths,
        environ=environ,
        runtime=runtime,
        scratch=scratch,
        chdir=cwd,
        unshare_net=unshare_net,
        job_token=job_token,
    )
