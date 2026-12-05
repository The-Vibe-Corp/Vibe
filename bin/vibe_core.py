#!/usr/bin/env python3
"""vibe — zentrale Steuerung für alle Vibe-Coding-Projekte (nur Python-Standardbibliothek).

Aufruf:  vibe                 interaktives Menü
         vibe list            alle Projekte mit Status
         vibe status <p>      offene Arbeitspakete, Git, Lauf
         vibe run <p> [agent] Agentenlauf in tmux starten
         vibe attach <p>      an laufende Sitzung anhängen
         vibe logs <p>        Log verfolgen
         vibe stop <p> [lauf-id]  Lauf beenden (ohne ID: der letzte laufende Lauf)
         vibe runs [list|prune]  Läufe anzeigen; prune markiert verwaiste Einträge als beendet
         vibe sessions [list] [--limit N] [--project NAME] [suchtext]  erfasste Sessions auflisten
         vibe sessions limit [N]  Standardlimit der Sessionliste zeigen/setzen
         vibe sessions resume <p> (--session ID | --last | --aborted)  Session fortsetzen
         vibe pause <p> [on|off]  nach dem aktuellen Arbeitspaket anhalten
         vibe ask "Frage" [--option "A" ...] [--project <p>] [--timeout <s>] [--no-wait]
                              Rückfrage an den Nutzer (erscheint im Dashboard)
         vibe ask --wait <id> [--timeout <s>]  auf die Antwort einer Rückfrage warten
         vibe questions       offene Rückfragen anzeigen
         vibe answer <id> [--option <nummer>|--text "..."] [--by <quelle>]  Rückfrage beantworten
         vibe autonomous [on|off|status] [--project <p>] [--runtime <laufzeitordner>]  autonomer Modus (Agent entscheidet selbst)
         vibe verify <p> [quick|package|full]
         vibe feedback <p>    neues Feedback-Ticket im Ticketspeicher anlegen
         vibe new <name> <typ> [vorlage]   Typen: vibe types
         vibe clone <url> [name] [--branch <b>]  Projekt aus Git/GitHub auschecken und mit den lokalen Einstellungen einrichten
         vibe remote-clone <projekt|pfad> [--base <branch>]  lokalen Klon-Zustand (Upstream, origin/HEAD) für ein bestehendes Projekt einrichten
         vibe init <p> [typ]  vorhandenes Projekt für vibe vorbereiten (ergänzt fehlende Dateien)
         vibe roots [add <pfad>|rm <pfad>]  Entwicklungsordner verwalten und Projekte einlesen
         vibe agents          alle Agenten (global und projektspezifisch)
         vibe agent new|edit|show|rm|backups|restore <name> [global|<projekt>] [sicherung]
         vibe project-agents <projekt>   Agentenauswahl und Modellüberschreibungen des Projekts
         vibe rights <projekt> [list|add <pfad>|rm <pfad>|reset]  erlaubte Schreibverzeichnisse
         vibe priority <p> [list|set <Kennungen>|clear]  verbindliche Reihenfolge der Arbeitspakete (je Projekt, PACKAGE_ORDER in .vibe/project.env); erledigte Aufgaben werden der Priorisierung entnommen
         vibe sandbox <projekt> [status|on|off|tools "<liste>"|check]  Shell-Sandbox (bubblewrap)
         vibe sandbox prune [--dry-run]  verwaiste Sandbox-Zustände (/dev/shm) aufräumen
         vibe storage prune-locks [--dry-run] [--older-than SEKUNDEN]  alte Sperrdateien ohne gehaltene Sperre entfernen
         vibe models          Modellübersicht mit Einschätzung und Preis
         vibe model <agent> <modell> [global|<projekt>]
         vibe profile [list|use <name>]   Modellprofile (z. B. kostenlos / bezahlt) für Rollen
         vibe costs [<projekt>]  Kosten je Arbeitspaket und Projekt (Tokens, Euro)
         vibe mcp list|show|test|on|off|rm|backups|restore [name] [global|<projekt>] [sicherung]   MCP-Tools verwalten
         vibe emu start|stop  Emulator (Android)
         vibe paths [prod|dev] [--json]   Profil, Pfade und Ports anzeigen
         vibe ui [start|stop] [--port <n>] [--bind <ip>]   Dashboard starten/beenden; Standard Loopback, Netz-Bindung nur als IP-Literal (Allowlist/Kennwort in der Karte „Zugriffssicherheit")
         vibe ui password [set [--stdin]|clear|status]  Anmeldekennwort des Dashboards setzen (Eingabe unsichtbar, nie als Argument), entfernen oder anzeigen
         vibe server [start|stop|status]  gemeinsamer opencode-Server mit Weboberfläche
         vibe harness [status|list|use <name>|setup [name]]  Harness (opencode/Pi) wählen und einrichten
         vibe keys [add <name> [--provider P] [--secret S]|select <name>|list|remove <name>]  Secrets im lokalen Vault verwalten (ohne --secret: versteckte Eingabe)
         vibe gates [status] [<schranke> <wert>]  Schranken des Läufers zeigen oder setzen (global oder mit --project <p> je Projekt)
         vibe github <p> [status|token [clear]|link <url>|unlink|branches|fetch|pull|push [branch]|checkout <branch>|test|issues-sync|issues-state <id> <zustand>|pr]  GitHub-Verknüpfung (optional je Projekt); alle Aktionen bewusst, Merge-Request nur mit --confirm; Token wird je Projekt verschlüsselt gespeichert (AP9), test prüft die Verbindungen
         vibe types           verfügbare Projekttypen
         vibe platform-instructions --directory <ordner>  versteckte Plattform-Regeln für Agentenläufe schreiben
         vibe doctor          Umgebung prüfen
"""

import datetime
import json
import math
import os
import re
import secrets
import shutil
import socket
import subprocess
import sys
import threading
import time
from types import ModuleType
from typing import Any, Optional

sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))
import vibe_github
import vibe_harness
import vibe_issues
import vibe_models
import vibe_opencode
import vibe_packages
import vibe_paths
import vibe_storage
import vibe_tickets

vibe_gates: Optional[ModuleType]
try:  # AP10: Ältere Installationen ohne vibe_gates.py dürfen weiterhin starten.
    import vibe_gates
except ImportError:  # pragma: no cover - unvollständige Installation
    vibe_gates = None

vibe_ui_config: Optional[ModuleType]
try:  # AP13: Ältere Installationen ohne vibe_ui_config.py dürfen weiterhin starten.
    import vibe_ui_config
except ImportError:  # pragma: no cover - unvollständige Installation
    vibe_ui_config = None

# Quellen (BIN), Installation (TOOLS), Laufzeit (LOGS) und Zustand (CONF,
# PROFILES_FILE, BACKUPS) sind getrennte Rollen; siehe bin/vibe_paths.py.
# state bleibt standardmäßig der Installationsordner, damit bestehende
# Installationen ihre Einstellungen und Sicherungen wiederfinden.
#
# AP-REFACTOR-02: Der Import dieses Moduls löst keine Pfade und führt keine
# Dateisystem- oder Konfigurationsarbeit aus. ``get_paths()`` löst genau
# einmal auf und legt die abgeleiteten Namen im Modulnamensraum ab; bereits
# gesetzte Werte (etwa ``vibe_core.TPL`` aus Tests) bleiben dabei erhalten.
_PATHS = None
# Die Umgebung wird beim Import nur gelesen (kein Pfad, keine Datei): Die
# spätere Auflösung sieht damit dieselben Variablen wie zuvor die Auflösung
# im Modulkopf. Das hält Test- und Neustartverhalten unverändert.
_PATHS_ENVIRON = dict(os.environ)
_PATH_GLOBALS = {
    "VIBE": lambda paths: paths.workspace,
    "TOOLS": lambda paths: paths.install,
    "BIN": lambda paths: paths.code_bin,
    "TPL": lambda paths: os.path.join(paths.install, "templates"),
    "VERIFY": lambda paths: os.path.join(paths.install, "verify"),
    "CONF": lambda paths: os.path.join(paths.state, "vibe.json"),
    "MODELS_FILE": lambda paths: os.path.join(paths.install, "models.json"),
    "PROFILES_FILE": lambda paths: os.path.join(paths.state, "profiles.json"),
    "BACKUPS": lambda paths: os.path.join(paths.state, "agent-backups"),
    "LOGS": lambda paths: paths.runtime,
    "INSTFILE": lambda paths: os.path.join(paths.runtime, "web.instance"),
    "AGENTS_DIR": lambda paths: paths.agents_dir,
    "CONTAINER": lambda paths: paths.container,
    "OC_URL": lambda paths: paths.opencode_url,
    "UI_PORT": lambda paths: paths.ui_port,
    "UI_BIND": lambda paths: paths.ui_bind,
    "AGENT_META_FILE": lambda paths: os.path.join(paths.state, "agent-meta.json"),
    "MODELS_CACHE_FILE": lambda paths: os.path.join(paths.state, "models-cache.json"),
    "COSTS_FILE": lambda paths: os.path.join(paths.install, "costs.json"),
    "PRICES_FILE": lambda paths: os.path.join(paths.install, "prices.json"),
    "GLOBAL_PRICES_FILE": lambda paths: os.path.join(paths.state, "global-prices.json"),
}
# Statische Startwerte, damit die abgeleiteten Pfadnamen für Ruff und mypy
# sichtbar sind. ``None`` bedeutet "noch nicht aufgelöst"; ``get_paths()``
# ersetzt nur diese Werte und lässt bereits gesetzte Testwerte stehen.
VIBE = TOOLS = BIN = TPL = VERIFY = CONF = None
MODELS_FILE = PROFILES_FILE = BACKUPS = LOGS = INSTFILE = AGENTS_DIR = None
CONTAINER = OC_URL = UI_PORT = UI_BIND = AGENT_META_FILE = None
MODELS_CACHE_FILE = COSTS_FILE = PRICES_FILE = GLOBAL_PRICES_FILE = None


def _init_path_globals():
    for name, derive in _PATH_GLOBALS.items():
        if globals().get(name) is None:
            globals()[name] = derive(_PATHS)


def get_paths():
    """Löst die Pfade beim ersten Bedarf auf und liefert sie danach gecacht."""
    global _PATHS
    if _PATHS is None:
        try:
            _PATHS = vibe_paths.resolve(environ=_PATHS_ENVIRON)
        except vibe_paths.ConfigError as error:
            sys.exit("Pfadkonfiguration: " + str(error))
        _init_path_globals()
    return _PATHS


def __getattr__(name):
    """PEP 562: PATHS und abgeleitete Namen bleiben ohne Import-Nebenwirkung lesbar."""
    if name == "PATHS":
        return get_paths()
    if name in _PATH_GLOBALS:
        get_paths()
        return globals()[name]
    raise AttributeError(name)


MANAGED_VAR = "VIBE_MANAGED"
NAME_RE = re.compile(r"^[a-z0-9][a-z0-9_-]*$")
# GH-76: Die code-gewirkten Vorgaben für laufzeitgesteuerte Agentenarbeit
# stehen nicht mehr in einer sichtbaren AGENTS.md. Der Läufer schreibt diesen
# Text in eine versteckte Datei außerhalb jedes Projekts und übergibt sie
# opencode als zusätzliche `instructions`-Quelle (höhere Priorität als
# AGENTS.md).
PLATFORM_INSTRUCTIONS = vibe_harness.PLATFORM_INSTRUCTIONS
FRONTMATTER_RE = re.compile(r"---[ \t]*\r?\n(.*?)\r?\n---[ \t]*(?:\r?\n|$)", re.S)
FRONT_KEY_RE = re.compile(r"^([A-Za-z_][A-Za-z0-9_-]*):[ \t]*(.*)$")
AGENT_FIELDS = ("description", "mode", "model", "temperature", "steps")
_AGENT_VERSION = None
C = {
    "g": "\033[32m",
    "r": "\033[31m",
    "y": "\033[33m",
    "b": "\033[1m",
    "d": "\033[2m",
    "0": "\033[0m",
}


def run(argv, cwd=None, timeout=60, env=None):
    """Startet ein Programm ohne Shell und liefert (Exitcode, Ausgabe).

    ``argv`` ist eine Liste aus Programm und Argumenten. Namen, Pfade und
    Agenten bleiben getrennte Listenelemente und werden nie von einer Shell
    ausgewertet. Exitcode 127 bedeutet "Programm nicht gefunden", 124 eine
    Zeitüberschreitung.
    """
    if (
        not isinstance(argv, (list, tuple))
        or not argv
        or not all(isinstance(arg, str) for arg in argv)
    ):
        raise ValueError("Argumentliste erwartet: Programm und Argumente als Zeichenketten")
    argv = list(argv)
    try:
        p = subprocess.run(argv, cwd=cwd, env=env, capture_output=True, text=True, timeout=timeout)
        return p.returncode, (p.stdout + p.stderr).strip()
    except FileNotFoundError:
        return 127, "Programm nicht gefunden: " + argv[0]
    except subprocess.TimeoutExpired:
        return 124, f"Zeitüberschreitung nach {timeout:g} s: {argv[0]}"
    except OSError as error:
        return 126, f"Programm nicht ausführbar: {argv[0]}: {error}"


GIT_MAX_CONCURRENCY = 2
# Die Weboberfläche pollt mehrere Projekte parallel. Das Semaphor begrenzt die
# gleichzeitigen Git-Unterprozesse prozessweit, damit sich unter Last keine
# beliebig vielen ``git``-Aufrufe stapeln (AP6-B1/B3).
_GIT_SEMAPHORE = threading.BoundedSemaphore(GIT_MAX_CONCURRENCY)


def git_run(root, *args, timeout=60):
    """Liest Git-Informationen, ohne Projekt-Hooks (core.fsmonitor) auszuführen.

    Höchstens ``GIT_MAX_CONCURRENCY`` Git-Aufrufe laufen gleichzeitig; weitere
    warten, bis ein Platz im Semaphor frei wird. ``timeout`` begrenzt den
    einzelnen Subprozess und erlaubt den kurzen UI-Grenzwert.
    """
    with _GIT_SEMAPHORE:
        return run(
            ["git", "--no-pager", "-c", "core.fsmonitor=false", *args],
            cwd=root,
            timeout=timeout,
        )


def require_agent(agent):
    """Bricht bei Agentennamen ab, die keine Shell als ein Wort sehen würde."""
    if not NAME_RE.match(agent or ""):
        sys.exit("Agentenname: nur a-z, 0-9, _ und - (keine Leerzeichen oder Shellzeichen)")
    return agent


def in_container():
    return os.path.exists("/run/.containerenv") or bool(os.environ.get("CONTAINER_ID"))


def safe(name):
    return re.sub(r"[^A-Za-z0-9_-]", "_", name)


def port_in_use(host, port):
    """Erkennt einen bereits lauschenden Dienst auf einem Loopback-Port."""
    try:
        with socket.create_connection((str(host), int(port)), timeout=0.5):
            return True
    except OSError:
        return False


def dashboard_health(bind=None, port=None):
    """Health-Antwort des eigenen Dashboards; fremde Dienste zählen nicht.

    Der Health-Endpunkt ist absichtlich ohne Token lesbar. ``bind``/``port``
    erlauben die Abfrage gegen erneut aufgelöste Werte (AP13: ui.json). Zusätzlich
    zur App-Kennung muss die Instanzkennung der laufenden Laufzeit entsprechen;
    ein fremder Dienst auf dem Port wird dadurch nicht für vibe gehalten.
    """
    get_paths()
    bind = UI_BIND if bind is None else bind
    port = UI_PORT if port is None else port
    rc, out = run(["curl", "-sf", "--max-time", "2", f"http://{bind}:{port}/api/health"])
    if rc != 0:
        return None
    try:
        data = json.loads(out)
    except ValueError:
        return None
    if not isinstance(data, dict) or data.get("app") != "vibe":
        return None
    try:
        expected = open(INSTFILE, encoding="utf-8").read().strip()
    except OSError:
        expected = ""
    if expected and data.get("instance") != expected:
        return None
    return data


# ---------- Entwicklungsordner (Roots) und Projekte ----------
BAD_ROOTS = {
    "/",
    "/usr",
    "/etc",
    "/bin",
    "/sbin",
    "/lib",
    "/lib64",
    "/proc",
    "/sys",
    "/dev",
    "/boot",
    "/root",
    "/run",
    "/var",
    "/tmp",
    "/home",
    "/opt",
    "/mnt",
    "/media",
}


_pm: dict[str, Any] = {}


def reset():
    """Setzt den prozessweiten Laufzeitzustand zurück (Tests laden den Entrypoint mehrfach)."""
    global _PATHS, _PATHS_ENVIRON, _AGENT_VERSION
    _PATHS = None
    _PATHS_ENVIRON = dict(os.environ)
    _AGENT_VERSION = None
    _pm.clear()
    for name in _PATH_GLOBALS:
        globals().pop(name, None)


# GH-154: zentrale Implementierung in vibe_storage; der Name bleibt als
# Kompatibilitätsalias erhalten (Tests rufen cli.read_env direkt auf).
read_env = vibe_storage.read_env_file


# Datei-Marker je Projekttyp; gemeinsam für die Typ-Erkennung registrierter
# Projekte (ptype) und frisch ausgecheckter Projekte (AP8, _detect_project_type).
TYPE_MARKERS = (
    ("gradlew", "android"),
    ("pubspec.yaml", "flutter"),
    ("package.json", "web"),
    ("pyproject.toml", "python"),
    ("docker-compose.yml", "docker"),
    ("compose.yaml", "docker"),
)


# ---------- Arbeitspakete und Feedback (Ticketspeicher) ----------
# Seit GH-48 liegen Arbeitspakete, Bugs und Feedback einheitlich und
# maschinenlesbar im Ticketspeicher (.vibe/tickets.json). Die getrennten
# Markdown-Ledger TICKETS.md/FEEDBACK.md sind entfallen; die Oberflächen
# lesen und schreiben ausschließlich über bin/vibe_tickets.


# ---------- Schreibrechte je Projekt ----------
WRITE_DIRS_DEFAULT = "/tmp/opencode"


# ---------- Priorisierung der Arbeitspakete (AP11) ----------
# Die Reihenfolge der Arbeitspakete/Feedback/Bugs ist je Projekt einstellbar
# (PACKAGE_ORDER in .vibe/project.env) und für die Agentenläufe verbindlich.

# ---------- Shell-Sandbox je Projekt ----------


# ---------- GitHub-Verknüpfung je Projekt (AP6) ----------
def github_env_path(name):
    return os.path.join(ppath(name), ".vibe", "project.env")


def github_status(name):
    """Zustandsansicht mit bewusstem Fern-Abgleich: ls-remote (kein Merge)."""
    return vibe_github.status(ppath(name))


def github_branches(name):
    return vibe_github.branches(ppath(name))


def github_link(name, url):
    """Neue/aktualisierte GitHub-Verknüpfung: Remote origin + Konfiguration."""
    slug = vibe_github.parse_remote_url(url)
    rc, out = vibe_github.git(ppath(name), "remote", "get-url", "origin")
    if rc == 0:
        rc, out = vibe_github.git(ppath(name), "remote", "set-url", "origin", url)
    else:
        rc, out = vibe_github.git(ppath(name), "remote", "add", "origin", url)
    if rc != 0:
        raise ValueError("Git-Remote konnte nicht gesetzt werden: " + (out or "unbekannt"))
    # origin/HEAD gleich mit versorgen, damit der Merge-Request-Fluss
    # (auch aus der Oberfläche) ohne Vorarbeit eine Basis kennt.
    vibe_github.set_head_default(ppath(name))
    # AP4 (T-G3): Upstream für lokale Branches mit origin-Pendant best effort
    # setzen; Fehler werden gesammelt und sind nicht fatal.
    upstream_errors = []
    rc, out = vibe_github.git(
        ppath(name), "for-each-ref", "refs/heads", "--format=%(refname:short)"
    )
    if rc == 0:
        for local_branch in out.splitlines():
            local_branch = local_branch.strip()
            if not local_branch:
                continue
            rc_remote, _ = vibe_github.git(
                ppath(name),
                "rev-parse",
                "--verify",
                "--quiet",
                "refs/remotes/origin/" + local_branch,
            )
            if rc_remote != 0:
                continue
            rc_set, set_out = vibe_github.git(
                ppath(name), "branch", "--set-upstream-to", "origin/" + local_branch, local_branch
            )
            if rc_set != 0:
                upstream_errors.append(local_branch + ": " + (set_out or "unbekannter Fehler"))
    for error in upstream_errors:
        print("WARNUNG: Upstream konnte nicht gesetzt werden: " + error, file=sys.stderr)
    values = {"GITHUB_ENABLED": "1"}
    if slug:
        values["GITHUB_REPO"] = slug
    set_env_values(name, values)
    return github_status(name)


def github_unlink(name):
    """Löst die GitHub-Verknüpfung (Remote origin + Schlüssel) ohne Fremdänderungen."""
    rc, out = vibe_github.git(ppath(name), "remote", "remove", "origin")
    if rc != 0 and "No such remote" not in out:
        raise ValueError("Git-Remote konnte nicht entfernt werden: " + (out or "unbekannt"))
    set_env_values(name, {"GITHUB_ENABLED": "", "GITHUB_REPO": ""})
    return github_status(name)


def github_issues_sync(name):
    """Führt den Issues-Sync aus (Pull + Push + Close); Opt-in-Pflicht."""
    project = ppath(name)
    config = vibe_github.read_config(github_env_path(name))
    if not config["issues_enabled"]:
        raise ValueError(
            "Issues-Sync ist für dieses Projekt nicht aktiv " "(GITHUB_ISSUES_ENABLED=1)."
        )
    stats = vibe_issues.sync_issues(project, config)
    return True, vibe_issues.sync_message(stats)


def github_issues_state(name, ticket_id, state):
    """Setzt den Issues-Zustand (draft/ready/in-progress/open)."""
    project = ppath(name)
    config = vibe_github.read_config(github_env_path(name))
    if not config["issues_enabled"]:
        raise ValueError(
            "Issues-Sync ist für dieses Projekt nicht aktiv " "(GITHUB_ISSUES_ENABLED=1)."
        )
    number = vibe_issues.set_issue_state(project, config, ticket_id, state)
    return True, (
        "Zustand von "
        + str(ticket_id)
        + " (Issue #"
        + str(number)
        + ") auf "
        + str(state)
        + " gesetzt."
    )


def github_pr(name, title=None, base=None, branch=None, confirm=False):
    """Merge-Request stellen; Push und API nur mit ausdrücklicher Freigabe."""
    config = vibe_github.read_config(github_env_path(name))
    if not config["enabled"]:
        raise ValueError("GitHub ist für dieses Projekt nicht aktiv (GITHUB_ENABLED=1)")
    if not config["repo"]:
        raise ValueError("Kein Repository verknüpft: GITHUB_REPO fehlt")
    project = ppath(name)
    branch = (branch or vibe_github.current_branch(project)).strip()
    if not branch:
        raise ValueError("Kein Branch ausgecheckt: Merge-Request verweigert")
    if not confirm:
        planned_base = (
            base
            or config["base"]
            or vibe_github.default_base(project)
            or "(unbekannt; --base angeben)"
        )
        return {
            "ok": False,
            "planned": branch + " -> " + planned_base,
            "message": "Vorgesehener Merge-Request: "
            + branch
            + " -> "
            + planned_base
            + "  (ausführen mit --confirm bzw. Bestätigung in der Oberfläche)",
        }
    ok, message = vibe_github.push(project, branch)
    if not ok:
        raise ValueError(message)
    if not (base or config["base"]) and not vibe_github.default_base(project):
        # Bewusster, einmaliger Nachversuch in der bestätigten Aktion:
        # origin/HEAD nachziehen, statt mit unbekannter Basis zu scheitern.
        vibe_github.set_head_default(project)
    request = vibe_github.create_pull_request(
        project,
        config["repo"],
        branch,
        base=base or config["base"] or None,
        title=title or ("Merge-Request: " + branch),
        body=None,
        api=config["api"],
    )
    return {
        "ok": True,
        "branch": branch,
        "base": request.get("base"),
        "number": request.get("number"),
        "url": request.get("url"),
        "message": "Merge-Request erstellt: " + (request.get("url") or branch),
    }


# ---------- Laufregister und Laufzustand ----------


# ---------- Pause nach dem aktuellen Arbeitspaket ----------


def git_info(name, timeout=60):
    """Kurzstatus aus Branch, Änderungen und letztem Commit.

    ``timeout`` gilt für alle drei Git-Aufrufe. Die CLI behält den bisherigen
    60-s-Default; die Weboberfläche reicht einen kurzen Wert durch.
    """
    p = ppath(name)
    rc, out = git_run(p, "symbolic-ref", "--short", "HEAD", timeout=timeout)
    br = out if rc == 0 and out else "-"
    rc, out = git_run(p, "status", "--porcelain", timeout=timeout)
    dirty = len([line for line in out.splitlines() if line.strip()]) if rc == 0 else 0
    rc, last = git_run(p, "log", "-1", "--format=%h %s (%cr)", timeout=timeout)
    last = last[:70] if rc == 0 and last else "(noch kein Commit)"
    return br, dirty, last


def default_agent():
    """Erster global konfigurierter Agent mit der Rolle coder, sonst leer."""
    for agent, role in profiles_load().get("rollen", {}).items():
        if role == "coder":
            return agent
    return ""


def pending_changes(project):
    """Nicht committete Projektänderungen ohne die verwalteten Arbeitsnotizen."""
    return vibe_packages.dirty_report(project)


def changed_file(project, name):
    """True, wenn genau diese Datei nicht committete Änderungen hat."""
    result = vibe_packages.run_git(project, "status", "--porcelain", "--", name)
    return result.returncode == 0 and bool(result.stdout.strip())


class VerifyConfigError(ValueError):
    """Prüfkonfiguration ist unvollständig oder nur ein Platzhalter."""


VERIFY_MODES = ("quick", "package", "full")


# ---------- Typen, neue und vorhandene Projekte ----------


def copy_tree(src, dst, name):
    created = []
    if not os.path.isdir(src):
        return created
    for root, _, files in os.walk(src):
        for f in files:
            s = os.path.join(root, f)
            rel = os.path.relpath(s, src)
            d = os.path.join(dst, rel)
            # lexists erhält auch kaputte Symlinks; ein normales exists würde
            # beim Schreiben dem Link nach außerhalb des Projekts folgen.
            if os.path.lexists(d):
                continue
            os.makedirs(os.path.dirname(d), exist_ok=True)
            with open(s, encoding="utf-8") as source:
                content = source.read().replace("{{NAME}}", name)
            with open(d, "w", encoding="utf-8") as target:
                target.write(content)
            if f.endswith(".sh"):
                os.chmod(d, 0o755)
            created.append(rel)
    return created


def _write_text_atomic(path, text, expected=None):
    """Schreibt über die gemeinsame Storage-Schicht (V-005), nie halb geschrieben."""
    return vibe_storage.write_text(path, text, expected=expected)


def ensure_gitignore(project):
    """Stellt sicher, dass ``.vibe/`` nicht versioniert wird (GH-48).

    Eine fehlende ``.gitignore`` wird mit der Zeile ``.vibe/`` angelegt; eine
    vorhandene Datei wird nie überschrieben, sondern nur ergänzt, wenn weder
    ``.vibe/`` noch ``/.vibe/`` noch ``.vibe`` als (gestrippte) Zeile vorhanden
    ist. Liefert ``"created"``, ``"appended"`` oder ``False``. Symlinks werden
    nicht verfolgt, damit nichts außerhalb des Projekts geschrieben wird.
    """
    path = os.path.join(project, ".gitignore")
    if os.path.islink(path):
        return False
    if not os.path.isfile(path):
        _write_text_atomic(path, ".vibe/\n", expected=vibe_storage.MISSING)
        return "created"
    try:
        with open(path, encoding="utf-8") as handle:
            text = handle.read()
    except UnicodeDecodeError:
        # Kein UTF-8: lieber unverändert lassen als ungültige Bytes ersetzen.
        return False
    stripped = {line.strip() for line in text.splitlines()}
    if stripped & {".vibe/", "/.vibe/", ".vibe"}:
        return False
    expected = vibe_storage.file_digest(path)
    updated = text if text.endswith("\n") else text + "\n"
    updated += ".vibe/\n"
    _write_text_atomic(path, updated, expected=expected)
    return "appended"


def agents_file_view(name):
    """Ansicht der AGENTS.md eines Projekts (F31, GH-101).

    Liefert den vollständigen Dateiinhalt als ``text`` samt Prüfsumme für das
    spätere Speichern. ``before``, ``after`` und ``managed`` bleiben nur als
    Kompatibilitätsfelder für die eingefrorene klassische UI erhalten:
    ``before`` ist der Gesamttext, ``after`` leer und ``managed`` immer
    ``None``. Eine fehlende Datei oder ein Symlink ergibt ``exists=False``; es
    wird nichts gelesen, was außerhalb des Projekts liegen könnte.
    """
    path = os.path.join(ppath(name), "AGENTS.md")
    backups = agents_file_backups(name)
    if os.path.islink(path) or not os.path.isfile(path):
        return {
            "exists": False,
            "digest": "",
            "text": "",
            "before": "",
            "managed": None,
            "after": "",
            "backups": backups,
        }
    digest = vibe_storage.file_digest(path)
    try:
        with open(path, encoding="utf-8") as handle:
            text = handle.read()
    except UnicodeDecodeError as error:
        raise ValueError("AGENTS.md ist nicht UTF-8 kodiert: " + str(error)) from error
    return {
        "exists": True,
        "digest": digest,
        "text": text,
        "before": text,
        "managed": None,
        "after": "",
        "backups": backups,
    }


def agents_file_save(name, text, digest, before=None, after=None):
    """Schreibt die AGENTS.md wörtlich mit Digest-Schutz (F31, GH-101).

    ``text`` ist der vollständige neue Inhalt. Fehlt ``text`` (``None``),
    werden ``before`` und ``after`` für die eingefrorene klassische UI wörtlich
    konkateniert. Es gibt keinen verwalteten Block mehr: Marker werden weder
    erkannt noch erzeugt, aktualisiert oder abgelehnt. Der Digest-Schutz der
    Speicherschicht verhindert, dass eine zwischenzeitliche fremde Änderung
    überschrieben wird; bei jeder Ablehnung bleibt die Datei unverändert.
    """
    if text is None:
        if not isinstance(before, str) or not isinstance(after, str):
            raise ValueError("Ohne Text müssen vorheriger und nachfolgender Teil Text sein.")
        content = before + after
    elif isinstance(text, str):
        content = text
    else:
        raise ValueError("Der Inhalt der AGENTS.md muss Text sein.")
    if not isinstance(digest, str) or not digest:
        raise ValueError("Prüfsumme fehlt. Bitte die Ansicht neu laden.")
    path = os.path.join(ppath(name), "AGENTS.md")
    if os.path.islink(path) or not os.path.isfile(path):
        raise ValueError(
            "AGENTS.md fehlt oder ist ein Symlink; bitte zuerst aus der " "Vorlage anlegen."
        )
    try:
        # Nur zur Wahrung der bisherigen UTF-8-Fehlerbehandlung lesen; der
        # Inhalt selbst wird nicht umgeschrieben.
        with open(path, encoding="utf-8") as handle:
            handle.read()
    except UnicodeDecodeError as error:
        raise ValueError("AGENTS.md ist nicht UTF-8 kodiert: " + str(error)) from error
    vibe_storage.write_text(path, content, expected=digest)


def agents_file_create(name):
    """Legt eine fehlende AGENTS.md aus der Typ-Vorlage an (F31).

    Vorhandene Dateien bleiben unverändert (Rückgabe ``"kept"``); Symlinks
    werden abgelehnt. Ein unbekannter Projekttyp verwendet wie ``cmd_init``
    die Vorlage ``generic``. Geschrieben wird atomar; eine zwischenzeitlich
    angelegte Datei wird nicht überschrieben.
    """
    get_paths()
    project = ppath(name)
    path = os.path.join(project, "AGENTS.md")
    if os.path.islink(path):
        raise ValueError("AGENTS.md ist ein Symlink und wird nicht verändert.")
    if os.path.lexists(path):
        return "kept"
    typ = ptype(name)
    if typ not in types():
        typ = "generic"
    template = os.path.join(TPL, typ, "AGENTS.md")
    try:
        with open(template, encoding="utf-8") as handle:
            content = handle.read().replace("{{NAME}}", name)
    except OSError as error:
        raise ValueError("Vorlage für AGENTS.md fehlt: " + template) from error
    vibe_storage.write_text(path, content, expected=vibe_storage.MISSING)
    return "created"


# AP5 (C5): Relativer Pfad der Test-Agent-Vorlage, wie ``copy_tree`` ihn in
# ``created`` liefert (``os.path.relpath``). Es wird bewusst kein Test-Agent
# hardcoded angelegt und kein ``TESTER=`` geschrieben (Commit 35233ff);
# gemeldet wird nur, wenn eine Vorlage die Datei tatsächlich neu kopiert hat.
TEST_AGENT_REL = os.path.join(".opencode", "agents", "test-agent.md")


def agents_file_backup_dir(name):
    """Verzeichnis der AGENTS.md-Sicherungen im Projekt (``.vibe/agents-backups``)."""
    return os.path.join(ppath(name), ".vibe", "agents-backups")


def agents_file_backups(name):
    """Vorhandene AGENTS.md-Sicherungen dieses Projekts, neueste zuerst.

    Liefert nur die Dateinamen (die bereits einen Zeitstempel tragen) und
    keinen Dateiinhalt, damit keine Geheimnisse aus einer Sicherung in die
    Ansicht gelangen. Die Sortierung ist stabil (Änderungszeit, dann Name).
    """
    directory = agents_file_backup_dir(name)
    items = vibe_storage.list_backups(directory)
    items.sort(
        key=lambda item: (os.path.getmtime(os.path.join(directory, item)), item), reverse=True
    )
    return [{"name": item} for item in items]


def agents_file_backup(name):
    """Sichert die AGENTS.md des Projekts; die Datei bleibt unverändert.

    Der Sicherungsname trägt einen Zeitstempel und ist kollisionsfrei. Die
    Sicherung liegt im Projekt unter ``.vibe/agents-backups`` und wird von
    ``agents_file_restore`` nur auf ausdrücklichen Namen wiederhergestellt.
    """
    target = os.path.join(ppath(name), "AGENTS.md")
    return vibe_storage.backup_file(target, agents_file_backup_dir(name), label="AGENTS.md")


def agents_file_restore(name, backup_name):
    """Stellt genau die benannte AGENTS.md-Sicherung des Projekts wieder her.

    Nur Sicherungen aus ``.vibe/agents-backups`` dieses Projekts werden
    akzeptiert; unbekannte, fehlende oder fremde Namen werden abgelehnt, ohne
    die Datei zu verändern. Es gibt keine implizite Auswahl der neuesten
    Sicherung. Vor dem Zurückschreiben legt die Speicherschicht den aktuellen
    Stand als Safety-Sicherung ab.
    """
    if not isinstance(backup_name, str) or not backup_name:
        raise ValueError("Name der AGENTS.md-Sicherung fehlt.")
    directory = agents_file_backup_dir(name)
    if backup_name not in vibe_storage.list_backups(directory):
        raise ValueError("AGENTS.md-Sicherung nicht gefunden: " + backup_name)
    target = os.path.join(ppath(name), "AGENTS.md")
    return vibe_storage.restore_backup(directory, backup_name, target, label="AGENTS.md")


_GLOBAL_AGENTS_TEMPLATE = """# Globale AGENTS.md

Instruktionen, die für **alle** Projekte gelten, ergänzen Sie hier —
zum Beispiel Codestil, Sicherheitsregeln oder Konsolidierungsrichtlinien.

<!-- Ausgangspunkt — passen Sie diesen Block an oder entfernen Sie ihn. -->
"""


def global_agents_path(environ=None):
    """Ort der universellen AGENTS.md im opencode-Konfigurationsordner (WP6.3).

    Auflösungsreihenfolge: ``VIBE_GLOBAL_AGENTS`` →
    ``XDG_CONFIG_HOME/opencode/AGENTS.md`` → ``~/.config/opencode/AGENTS.md``.
    Nur auflösen, nie anlegen.
    """
    env = dict(os.environ if environ is None else environ)
    override = env.get("VIBE_GLOBAL_AGENTS")
    if vibe_paths._given(override):
        return os.path.abspath(vibe_paths._expand_user(override, vibe_paths._home(env)))
    home = vibe_paths._home(env)
    xdg = env.get("XDG_CONFIG_HOME")
    base = (
        vibe_paths._expand_user(xdg, home)
        if vibe_paths._given(xdg)
        else os.path.join(home, ".config")
    )
    return os.path.join(base, "opencode", "AGENTS.md")


def global_agents_backup_dir():
    """Ablage der Sicherungen der universellen AGENTS.md."""
    return os.path.join(get_paths().state, "global-agents-backups")


def global_agents_view():
    """Ansicht der universellen AGENTS.md: ``exists``, ``digest``, ``text``, ``path_hint``.

    Eine fehlende Datei ist kein Fehler (``exists`` falsch, Text leer); ein
    Symlink wird nicht gelesen. ``backups`` listet vorhandene Sicherungen.
    """
    path = global_agents_path(None)
    backups = vibe_storage.list_backups(global_agents_backup_dir())
    if os.path.islink(path):
        return {
            "exists": False,
            "digest": "",
            "text": "",
            "path_hint": "Symlink wird nicht gelesen: " + str(path),
            "backups": backups,
        }
    snapshot = vibe_storage.read_snapshot(path)
    if not snapshot.exists:
        return {
            "exists": False,
            "digest": "",
            "text": "",
            "path_hint": str(path),
            "backups": backups,
        }
    return {
        "exists": True,
        "digest": snapshot.digest,
        "text": snapshot.text,
        "path_hint": str(path),
        "backups": backups,
    }


def global_agents_save(text, digest):
    """Schreibt die universelle AGENTS.md atomar mit Digest-Schutz.

    Ein überholter Digest wird abgelehnt (``ConcurrentChangeError``), Symlinks
    werden nicht verfolgt. Liefert ``{"ok", "message", "digest"}``.
    """
    if not isinstance(text, str) or not isinstance(digest, str) or not digest:
        raise ValueError("Speichern der globalen AGENTS.md verlangt Text und " "Prüfsumme.")
    path = global_agents_path(None)
    if os.path.islink(path):
        raise ValueError("Symlink wird nicht überschrieben.")
    vibe_storage.write_text(path, text, expected=digest)
    return {
        "ok": True,
        "message": "Gespeichert",
        "digest": vibe_storage.digest_bytes(text.encode("utf-8")),
    }


def global_agents_create():
    """Legt eine minimale universelle AGENTS.md an, falls die Datei fehlt.

    Vorhandene Dateien bleiben unverändert (``"kept"``); Symlinks werden
    abgelehnt. Geschrieben wird atomar.
    """
    path = global_agents_path(None)
    if os.path.islink(path):
        raise ValueError("Symlink wird nicht überschrieben.")
    if os.path.lexists(path):
        return "kept"
    vibe_storage.write_text(path, _GLOBAL_AGENTS_TEMPLATE, expected=vibe_storage.MISSING)
    return "created"


def _init_git(p):
    """Legt das Projekt-Repository an; jeder Schritt ist ein eigener Aufruf."""
    ident = (
        []
        if run(["git", "config", "user.email"])[1]
        else ["-c", "user.name=vibe", "-c", "user.email=vibe@localhost"]
    )
    rc, out = 0, ""
    for argv in (
        ["git", "init", "-q"],
        ["git", "config", "core.fileMode", "false"],
        ["git", "add", "-A"],
        ["git"] + ident + ["commit", "-q", "-m", "init: vibe-Vorlage"],
    ):
        rc, out = run(argv, cwd=p)
        if rc != 0:
            break
    return rc, out


# ---------- Auschecken aus GitHub (AP8) ----------
# Ein ausgechecktes Projekt bekommt die lokale vibe-Konfiguration: Vorlagen,
# allgemeine Regeln, Test-Agent und die Agentenauswahl werden auf den lokalen
# Stand gebracht. Mit dem Repository mitgelieferte vibe-Einstellungen
# überschreiben die lokalen Einstellungen nie — jeder Nutzer passt die
# Einstellungen je Projekt individuell an seine vibe-Instanz an (analog zu
# einer IDE). Managed-Schlüssel in .vibe/project.env stammen deshalb aus der
# lokalen Vorlage; fremde, nicht verwaltete Schlüssel bleiben erhalten.


# Schlüssel in .vibe/project.env, die beim Auschecken konsequent auf den
# lokalen Stand gebracht werden (Projektordination); alle anderen Schlüssel
# eines mitgelieferten project.env bleiben unangetastet.
MANAGED_ENV_KEYS = (
    "TYPE",
    "REVIEWER",
    "TESTER",
    "SANDBOX",
    "SANDBOX_TOOLS",
    "VERIFY_QUICK",
    "VERIFY_PACKAGE",
    "VERIFY_FULL",
)


def _detect_project_type(project):
    """Erkennt den Projekttyp anhand von Markern (ohne project.env)."""
    return type_from_markers(project)


def checkout_from_github(url, name=None, branch=None):
    """Checkt ein Repository aus und richtet es als neues Projekt ein.

    Mit ``branch`` wird genau dieser Branch ausgecheckt (AP9); ohne Angabe
    gilt der Standard-Branch des Remotes.

    Liefert (Name, Zusammenfassung). Fehler werden als ValueError mit
    verständlicher Meldung geworfen; ein fehlgeschlagener Aufruf hinterlässt
    kein halbes Projekt (Auschecken und Übernahme räumen den Zielordner auf,
    wenn er vorher nicht existierte). github.com-Adressen werden zusätzlich
    verknüpft (GITHUB_REPO/GITHUB_ENABLED wie bei „vibe github link“), ohne
    einen GitHub-REST-API-Aufruf oder Token zu benötigen; das Setzen des
    Remote-Standard-Branch fragt den Git-Remote selbst ab. Andere Remotes
    bleiben ohne GitHub-Schlüssel.
    """
    get_paths()
    url = str(url or "").strip()
    if not url:
        raise ValueError("Remote-Adresse fehlt")
    slug = vibe_github.parse_remote_url(url)
    name = _checkout_name(url, name)
    target = os.path.join(VIBE, name)
    _pm.clear()
    if os.path.lexists(target):
        raise ValueError("Zielordner existiert bereits: " + target + " — anderen Namen wählen")
    if name in project_map():
        raise ValueError("Projektname ist bereits vergeben: " + name)
    # AP9: Der optionale Branch wird nur weitergereicht, wenn er gesetzt ist;
    # der AP8-Standardaufruf bleibt unverändert.
    if branch:
        rc, out = vibe_github.clone(url, target, branch=branch)
    else:
        rc, out = vibe_github.clone(url, target)
    if rc != 0:
        shutil.rmtree(target, ignore_errors=True)
        raise ValueError("Auschecken fehlgeschlagen: " + (out or "unbekannter Fehler"))
    _pm.clear()
    try:
        notes = _adopt_checked_out_project(target, name)
        if slug:
            set_env_values(name, {"GITHUB_ENABLED": "1", "GITHUB_REPO": slug})
            vibe_github.set_head_default(target)
            notes.append("GitHub verknüpft: " + slug)
    except (OSError, vibe_storage.StorageError) as error:
        # Das Projekt ist angelegt, aber nicht vollständig übernommen; ohne
        # Aufräumen bliebe ein halbes Projekt zurück und ein erneuter Versuch
        # scheiterte am Zielordner. Nur der frisch erzeugte Ordner wird
        # entfernt — bestehende Ordner wurden oben abgelehnt.
        shutil.rmtree(target, ignore_errors=True)
        _pm.clear()
        raise ValueError("Übernahme fehlgeschlagen, Zielordner entfernt: " + str(error)) from None
    return name, "; ".join(notes) if notes else "Projekt übernommen (keine Anpassungen nötig)"


# ---------- Agenten (global und projektspezifisch) ----------
# v2-Regelblöcke: Jede Regel ist (action, resource, effect). Die Reihenfolge
# bleibt erhalten, weil in opencode v2 'die letzte passende Regel gewinnt'.
PERMS = {
    "voll": [
        ("read", "*", "allow"),
        ("glob", "*", "allow"),
        ("grep", "*", "allow"),
        ("edit", "*", "allow"),
        ("shell", "*", "allow"),
        ("subagent", "*", "deny"),
        ("webfetch", "*", "deny"),
        ("websearch", "*", "deny"),
    ],
    "lesen": [
        ("read", "*", "allow"),
        ("glob", "*", "allow"),
        ("grep", "*", "allow"),
        ("edit", "*", "deny"),
        ("shell", "*", "deny"),
        ("subagent", "*", "deny"),
        ("webfetch", "*", "deny"),
        ("websearch", "*", "deny"),
    ],
    "lesen_git": [
        ("read", "*", "allow"),
        ("glob", "*", "allow"),
        ("grep", "*", "allow"),
        ("edit", "*", "deny"),
        ("shell", "*", "deny"),
        ("shell", "git status --short", "allow"),
        ("shell", "git diff *", "allow"),
        ("shell", "git show *", "allow"),
        ("shell", "git log *", "allow"),
        ("subagent", "*", "deny"),
        ("webfetch", "*", "deny"),
        ("websearch", "*", "deny"),
    ],
}
# v1-Vorlagen nur noch zur Migration bestehender Dateien; Neuerzeugung ist v2.
V1_PERMS = {
    "voll": "  read: allow\n  glob: allow\n  grep: allow\n  list: allow\n  edit: allow\n  bash: allow\n  webfetch: deny\n  websearch: deny",
    "lesen": "  read: allow\n  glob: allow\n  grep: allow\n  list: allow\n  edit: deny\n  bash: deny\n  task: deny\n  webfetch: deny\n  websearch: deny",
    "lesen_git": '  read: allow\n  glob: allow\n  grep: allow\n  list: allow\n  edit: deny\n  bash:\n    "*": deny\n    "git status --short": allow\n    "git diff *": allow\n    "git show *": allow\n    "git log *": allow\n  task: deny\n  webfetch: deny\n  websearch: deny',
}
PERM_LABELS = {
    "voll": "Voll (lesen, schreiben, Shell)",
    "lesen": "Nur lesen",
    "lesen_git": "Nur lesen + Git lesend",
}
PERM_LABELS_PROJECT = dict(
    PERM_LABELS, voll="Voll (edit nur in erlaubten Verzeichnissen, Shell erlaubt)"
)


def agent_dir(scope):
    get_paths()
    return AGENTS_DIR if scope == "global" else vibe_opencode.agent_directory(ppath(scope))


# ---------- Agenten-Metadaten (AP03) ----------
# Ergebnis und Rolle sind keine opencode-Frontmatter-Felder. Sie werden deshalb
# getrennt vom Agenten gepflegt; eine Änderung an "Ergebnis" verändert niemals
# die Agentendatei. Der Zustand liegt im persönlichen Zustandsordner.
AGENT_META_KEYS = ("agents",)
AGENT_META_ENTRY_KEYS = ("result",)
ROLE_NAMES = ("coder", "reviewer", "vibe", "tester", "analyst", "sonstiges", "content-creator")


def _agent_meta_check(data):
    """Prüft und normalisiert die Metadaten ohne sie zu schreiben."""
    if not isinstance(data, dict):
        raise ValueError("Agenten-Metadaten müssen ein JSON-Objekt sein.")
    unknown = sorted(set(data) - set(AGENT_META_KEYS))
    if unknown:
        raise ValueError("Unbekannte Felder in den Agenten-Metadaten: " + ", ".join(unknown))
    agents = data.get("agents", {})
    if not isinstance(agents, dict):
        raise ValueError("'agents' muss ein Objekt mit Agentenname und Ergebnis sein.")
    clean = {}
    for name, entry in agents.items():
        if not isinstance(name, str) or not NAME_RE.match(name):
            raise ValueError("Ungültiger Agentenname in den Metadaten: " + repr(name))
        if not isinstance(entry, dict):
            raise ValueError("Metadaten von '" + name + "' müssen ein Objekt sein.")
        entry_unknown = sorted(set(entry) - set(AGENT_META_ENTRY_KEYS))
        if entry_unknown:
            raise ValueError("Unbekannte Felder bei '" + name + "': " + ", ".join(entry_unknown))
        result = entry.get("result", "")
        if not isinstance(result, str):
            raise ValueError("Das Ergebnis von '" + name + "' muss eine Zeichenkette sein.")
        if result.strip():
            clean[name] = {"result": result}
    return {"agents": dict(sorted(clean.items()))}


def agent_meta_load():
    """Liest die Agenten-Metadaten; eine fehlende Datei ist der leere Zustand."""
    get_paths()
    snapshot = vibe_storage.read_snapshot(AGENT_META_FILE)
    if not snapshot.exists:
        return {"agents": {}}
    try:
        data = json.loads(snapshot.text)
    except (TypeError, ValueError):
        raise ValueError("Die Agenten-Metadaten sind kein gültiges JSON: " + AGENT_META_FILE)
    return _agent_meta_check(data)


def agent_meta_save(data, expected=None):
    """Schreibt die Agenten-Metadaten atomar und prüft eine erwartete Prüfsumme."""
    get_paths()
    config = _agent_meta_check(data)
    snapshot = vibe_storage.read_snapshot(AGENT_META_FILE)
    if expected is not None:
        vibe_storage.check_expected(AGENT_META_FILE, snapshot, expected)
    os.makedirs(get_paths().state, exist_ok=True)
    text = json.dumps(config, indent=1, ensure_ascii=False, sort_keys=True) + "\n"
    vibe_storage.write_text(
        AGENT_META_FILE,
        text,
        expected=snapshot.digest if snapshot.exists else vibe_storage.MISSING,
    )
    return config


def agent_result(name):
    """Ergebnis eines Agenten oder ein leerer Wert."""
    if not NAME_RE.match(name or ""):
        raise ValueError("Name: nur a-z, 0-9, _ und -")
    return agent_meta_load()["agents"].get(name, {}).get("result", "")


def agent_result_set(name, result):
    """Setzt oder entfernt das Ergebnis eines Agenten."""
    if not NAME_RE.match(name or ""):
        raise ValueError("Name: nur a-z, 0-9, _ und -")
    if not isinstance(result, str):
        raise ValueError("Das Ergebnis muss eine Zeichenkette sein.")
    data = agent_meta_load()
    agents = dict(data["agents"])
    if result.strip():
        agents[name] = {"result": result}
    else:
        agents.pop(name, None)
    agent_meta_save({"agents": agents})
    return result


def agent_role_set(name, role):
    """Setzt die Rolle eines globalen Agenten; genau ein Agent trägt 'vibe'."""
    if not NAME_RE.match(name or ""):
        raise ValueError("Name: nur a-z, 0-9, _ und -")
    role = str(role or "").strip()
    if role and role not in ROLE_NAMES:
        raise ValueError("Unbekannte Rolle: " + role)
    if not os.path.exists(agent_path("global", name)):
        raise ValueError("Agent nicht gefunden: " + name)
    if role == "vibe":
        # F32: Der Vibe-Agent darf keine Subagenten seines eigenen Typs
        # erlauben. Die Invariante wird hier zentral für jede Rollenzuweisung
        # erzwungen (auch action:'role' aus der Agentenliste).
        try:
            policy = agent_task_policy(agent_read("global", name))
        except ValueError:
            # Defekte Datei ohne lesbares Frontmatter: bisheriges Verhalten
            # bleibt (Rolle zuweisbar); eine Selbstfreigabe ist darin nicht
            # nachweisbar. Lesbares Frontmatter wird dagegen geprüft, auch
            # wenn die Datei sonst ungültig ist (z. B. fehlende description).
            policy = {"mode": "none", "allowed": []}
        if policy["mode"] == "custom" and name in policy["allowed"]:
            raise ValueError(
                "Agent '" + name + "' erlaubt bereits Subagenten seines "
                "eigenen Typs und kann deshalb nicht der Vibe-Agent werden."
            )
    data, before = profiles_load(return_snapshot=True)
    roles = dict(data.get("rollen", {}))
    if roles.get(name) == "vibe" and role != "vibe":
        others = [agent for agent, value in roles.items() if value == "vibe" and agent != name]
        if not others:
            raise ValueError(
                "Der letzte Vibe-Agent kann nicht entfernt werden. Zuerst einem anderen Agenten die Rolle 'vibe' zuweisen."
            )
    if role == "vibe":
        for agent, value in list(roles.items()):
            if value == "vibe" and agent != name:
                roles.pop(agent)
    if role:
        roles[name] = role
    else:
        roles.pop(name, None)
    if roles == data.get("rollen", {}):
        return roles
    data["rollen"] = roles
    profiles_save(data, expected=before.digest if before.exists else vibe_storage.MISSING)
    return roles


def vibe_agent_name():
    """Name des globalen Agenten mit der reservierten Rolle 'vibe' oder ''."""
    for name, role in profiles_load().get("rollen", {}).items():
        if role == "vibe":
            return name
    return ""


def vibe_agent_status():
    """Zustand des Vibe-Agenten für Start und Oberfläche."""
    name = vibe_agent_name()
    if not name:
        return {"name": "", "model": "", "configured": False, "missing_model": True}
    model = ""
    try:
        parsed = _parse_agent_text(agent_read("global", name))
        model = (parsed.get("model") or "").strip()
    except ValueError:
        pass
    configured = bool(model)
    return {"name": name, "model": model, "configured": configured, "missing_model": not configured}


def _frontmatter_parts(text):
    """Zerlegt einen Agenten in Frontmatter, Prompt und Zeilen.

    Der Parser ist bewusst zeilenorientiert: Er ändert nur die ausdrücklich
    bearbeiteten Felder und erhält alle anderen Zeilen (auch unbekannte Felder,
    Kommentare und Reihenfolge) unverändert. Doppelte Top-Level-Felder werden
    abgelehnt, weil sonst nicht eindeutig wäre, welcher Wert gilt.
    """
    m = FRONTMATTER_RE.match(text)
    if not m:
        raise ValueError("Die Datei muss mit einem Frontmatter-Block beginnen (--- ... ---).")
    fm, body = m.group(1), text[m.end() :]
    lines = fm.splitlines()
    seen = set()
    for section in _front_sections(lines):
        if section["key"] in seen:
            raise ValueError("Feld '" + section["key"] + "' ist doppelt im Frontmatter.")
        seen.add(section["key"])
    return m, fm, body, lines


def _front_sections(lines):
    """Top-Level-Felder mit ihren eingerückten Folgezeilen."""
    out, i = [], 0
    while i < len(lines):
        match = FRONT_KEY_RE.match(lines[i])
        if not match:
            i += 1
            continue
        start, key, inline = i, match.group(1), match.group(2).strip()
        i += 1
        while i < len(lines):
            if lines[i][:1] in (" ", "\t"):
                i += 1
            elif not lines[i].strip() and i + 1 < len(lines) and lines[i + 1][:1] in (" ", "\t"):
                i += 1
            else:
                break
        out.append({"key": key, "inline": inline, "start": start, "end": i})
    return out


def _unquote(value):
    value = (value or "").strip()
    if len(value) >= 2 and value[0] == value[-1] == '"':
        try:
            return json.loads(value)
        except ValueError:
            return value[1:-1]
    if len(value) >= 2 and value[0] == value[-1] == "'":
        # YAML maskiert ein einfaches Anführungszeichen durch Verdopplung.
        return value[1:-1].replace("''", "'")
    return value


def _v2_rules(lines):
    """Geordnete Regeln eines v2-``permissions``-Blocks; ``None`` ohne Block.

    ``lines`` ist die Frontmatter-Zeilenliste. Jede Regel ist ein Dict mit
    ``action``, ``resource`` und ``effect``; die Reihenfolge bleibt erhalten.
    """
    section = next((s for s in _front_sections(lines) if s["key"] == "permissions"), None)
    if section is None:
        return None
    rules, current = [], None
    for line in lines[section["start"] + 1 : section["end"]]:
        if re.match(r"^[ \t]*-[ \t]+", line):
            if current is not None:
                rules.append(current)
            current = {}
        item = re.match(r"^[ \t]*(?:-[ \t]+)?([A-Za-z_][\w-]*):[ \t]*(.*)$", line)
        if not item:
            continue
        if current is None:
            current = {}
        current[item.group(1)] = _unquote(item.group(2))
    if current is not None:
        rules.append(current)
    return rules


def _parse_agent_text(text):
    """Liest die bearbeitbaren Felder und die unbekannten Schlüssel."""
    _m, _fm, body, lines = _frontmatter_parts(text)
    sections = _front_sections(lines)
    by_key = {section["key"]: section for section in sections}

    def inline(key):
        section = by_key.get(key)
        return _unquote(section["inline"]) if section else ""

    def block(key):
        section = by_key.get(key)
        return "\n".join(lines[section["start"] : section["end"]]) if section else ""

    fields = {key: inline(key) for key in AGENT_FIELDS}
    permission = by_key.get("permission")
    fields["permission"] = block("permission")
    fields["permission_inline"] = bool(permission and permission["inline"])
    permissions = by_key.get("permissions")
    fields["permissions"] = block("permissions")
    fields["permissions_inline"] = bool(permissions and permissions["inline"])
    fields["prompt"] = body.strip("\n")
    known = set(AGENT_FIELDS) | {"permission", "permissions"}
    fields["unknown"] = sorted(
        {section["key"] for section in sections if section["key"] not in known}
    )
    return fields


def _same_block(left, right):
    def normalized(value):
        return [line.rstrip() for line in value.splitlines() if line.strip()]

    return normalized(left) == normalized(right)


def agent_fields(scope, text):
    """Strukturierte Sicht auf einen Agenten für den Editor.

    ``permission`` ist die passende Vorlage oder ein leerer Wert, wenn der
    Rechteblock individuell ist. ``unknown`` nennt alle Felder, die der
    strukturierte Editor nicht kennt und deshalb unverändert stehen lässt.
    Ein v1-``permission``-Block gilt als individuell; v2-``permissions``-Blöcke
    werden gegen die Vorlagen verglichen.
    """
    parsed = _parse_agent_text(text)
    raw_permissions = parsed["permissions"]
    preset = ""
    if raw_permissions and not parsed["permissions_inline"]:
        try:
            dirs = None if scope == "global" else write_dirs(scope)
        except ValueError:
            dirs = None
        for key in PERMS:
            candidate = "permissions:\n" + permission_block(key, dirs)
            if _same_block(raw_permissions, candidate):
                preset = key
                break
    has_block = bool(raw_permissions) or bool(parsed["permission"])
    parsed["permission"] = preset
    parsed["permission_custom"] = has_block and not preset
    return parsed


def _validate_agent_field(key, value):
    """Prüft ein einzelnes bearbeitbares Feld; gibt den bereinigten Wert zurück."""
    value = str(value if value is not None else "").strip()
    if key == "description":
        if not value:
            raise ValueError("Die Beschreibung (description) darf nicht leer sein.")
        if value in ("Kurzbeschreibung eintragen", "Beschreibung fehlt"):
            raise ValueError(
                "Bitte die Beschreibung (description) anpassen, sie ist noch der Platzhalter."
            )
    elif key == "mode":
        if value and value not in vibe_opencode.TESTED_PROFILE["agent_modes"]:
            raise ValueError(
                "mode muss " + ", ".join(vibe_opencode.TESTED_PROFILE["agent_modes"]) + " sein."
            )
    elif key == "model":
        if value and not re.match(r"^[A-Za-z0-9][A-Za-z0-9._:/@+-]*$", value):
            raise ValueError("Das Modell muss die Form 'anbieter/modell' ohne Leerzeichen haben.")
    elif key == "temperature":
        if value:
            try:
                number = float(value)
            except ValueError:
                raise ValueError("Temperatur muss eine Zahl zwischen 0 und 2 sein.")
            if not 0 <= number <= 2:
                raise ValueError("Temperatur muss zwischen 0 und 2 liegen.")
    elif key == "steps":
        if value:
            if not re.match(r"^\d+$", value) or int(value) < 1:
                raise ValueError("Max. Schritte muss eine ganze Zahl ab 1 sein.")
    return value


def _front_value(value):
    value = str(value).strip()
    if "\n" in value or "\r" in value or "\x00" in value:
        raise ValueError("Ein Feldwert darf keinen Zeilenumbruch enthalten.")
    # YAML-Indikatoren am Zeilenanfang würden den Wert als Sequenz, Mapping,
    # Alias, Anker, Tag, Block oder Direktive deuten. "..." beendet zudem ein
    # Dokument. Solche Werte werden als JSON-String zitiert.
    if (
        value.startswith(tuple("-?:,[]{}#&*!|>'\"%@`"))
        or value == "..."
        or ":" in value
        or "#" in value
    ):
        return json.dumps(value, ensure_ascii=False)
    return value


def _apply_agent_fields(text, values, permission_lines=None):
    """Schreibt bekannte Felder in den Rohtext, ohne unbekannte zu verlieren."""
    m, fm, body, lines = _frontmatter_parts(text)
    sep = "\r\n" if "\r\n" in fm else "\n"

    def sections():
        return {section["key"]: section for section in _front_sections(lines)}

    def replace_inline(key, value):
        value = str(value).strip()
        section = sections().get(key)
        if not value:
            if section:
                del lines[section["start"] : section["end"]]
            return
        line = f"{key}: {_front_value(value)}"
        section = sections().get(key)
        if section:
            lines[section["start"] : section["end"]] = [line]
        else:
            lines.append(line)

    for key in AGENT_FIELDS:
        if key in values:
            replace_inline(key, values[key])
    if permission_lines is not None:
        # Inline-Formen beider Schlüssel werden nicht stillschweigend verändert.
        for key in ("permission", "permissions"):
            section = sections().get(key)
            if section and section["inline"]:
                raise ValueError(
                    key
                    + ": wird nur in Blockform unterstützt; Inline-Rechte werden nicht verändert."
                )
        block = ["permissions:"] + list(permission_lines)
        # Ein vorhandener v1- oder v2-Block wird durch den v2-Block ersetzt.
        target = sections().get("permissions") or sections().get("permission")
        if target:
            lines[target["start"] : target["end"]] = block
        else:
            lines.extend(block)
    new_body = body
    if "prompt" in values:
        prompt = str(values["prompt"]).strip("\n")
        if not prompt.strip():
            raise ValueError("Der Prompt darf nicht leer sein.")
        # Immer mit einem Zeilenumbruch an den Frontmatter-Block anschließen:
        # Dateien ohne Prompt enden direkt mit "---" und würden sonst zu
        # ungültigem Frontmatter ("---Neuer Prompt").
        new_body = sep + prompt + sep
    return text[: m.start(1)] + sep.join(lines) + text[m.end(1) : m.end()] + new_body


def agent_render_fields(scope, text, values):
    """Wendet strukturierte Eingaben auf Rohtext an, ohne zu speichern."""
    if not isinstance(values, dict):
        raise ValueError("Felder müssen als Objekt übergeben werden.")
    clean = {}
    for key in AGENT_FIELDS:
        if key in values and values[key] is not None:
            clean[key] = _validate_agent_field(key, values[key])
    if "prompt" in values and values["prompt"] is not None:
        prompt = str(values["prompt"])
        if not prompt.strip():
            raise ValueError("Der Prompt darf nicht leer sein.")
        clean["prompt"] = prompt
    permission_lines = None
    subagent_policy = None
    permission = values.get("permission")
    if permission:
        if permission not in PERMS:
            raise ValueError("Unbekannte Rechte-Vorlage: " + str(permission))
        dirs = None if scope == "global" else write_dirs(scope)
        permission_lines = permission_block(permission, dirs).splitlines()
        # Subagenten-Policy der EINGABE vorab erfassen: Jede Vorlage enthält als
        # Standard "subagent * deny" und würde sonst die Freigabe der
        # Bestandsdatei stillschweigend zurücksetzen (B7).
        subagent_policy = agent_task_policy(text)
    new_text = _apply_agent_fields(text, clean, permission_lines)
    if permission_lines is not None and subagent_policy["mode"] != "none":
        # Rechte-Vorlage und Subagenten-Rechte sind unabhängige Dimensionen:
        # Nur die Nicht-subagent-Regeln kommen aus der Vorlage, die
        # Subagenten-Regeln geben die Policy der Eingabedatei wieder. Ohne
        # vorhandene Freigabe (mode "none") bleibt der Vorlagen-Standard
        # "subagent * deny" unangetastet, damit der Block weiterhin als reine
        # Vorlage erkennbar bleibt.
        new_text = _subagent_policy_to_v2(new_text, subagent_policy)
    agent_validate(new_text)
    return new_text


def _subagent_policy_to_v2(text, policy):
    """Ersetzt in einem v2-``permissions``-Block nur die ``subagent``-Regeln.

    Nach dem Anwenden einer Rechte-Vorlage liegt immer ein v2-Block vor; dessen
    ``subagent``-Regeln werden durch den Freigabestand aus ``policy`` ersetzt,
    sodass die Subagenten-Policy der Eingabedatei erhalten bleibt. Gibt es
    wider Erwarten keinen v2-Block, bleibt der Text unverändert.
    """
    m, fm, _body, lines = _frontmatter_parts(text)
    sep = "\r\n" if "\r\n" in fm else "\n"
    v2 = next(
        (section for section in _front_sections(lines) if section["key"] == "permissions"),
        None,
    )
    if v2 is None or v2["inline"]:
        return text
    rules = [rule for rule in (_v2_rules(lines) or []) if rule.get("action") != "subagent"]
    rules += _subagent_rules(policy["allowed"], allow_all=policy["mode"] == "all")
    lines[v2["start"] : v2["end"]] = ["permissions:"] + _rules_lines(rules)
    return text[: m.start(1)] + sep.join(lines) + text[m.end(1) :]


def _subagent_policy(rules):
    """Wertet geordnete v2-``subagent``-Regeln aus; die letzte passende Regel gewinnt."""
    mode, allowed = "none", set()
    for rule in rules:
        resource = rule.get("resource")
        effect = (rule.get("effect") or "").lower()
        if resource == "*":
            mode = "all" if effect == "allow" else "none"
            allowed = set()
        elif effect == "allow":
            allowed.add(resource)
            if mode != "all":
                mode = "custom"
        else:
            allowed.discard(resource)
    if mode == "all":
        return {"mode": "all", "allowed": []}
    unique = sorted(allowed)
    return {"mode": "custom" if unique else "none", "allowed": unique}


def agent_task_policy(text):
    """Liest Subagenten-Rechte als Modus und erlaubte Namen.

    Bei einem v2-``permissions``-Block gelten die ``subagent``-Regeln (die
    letzte passende Regel gewinnt). Ohne v2-Block bleibt der bisherige
    v1-``permission.task``-Fallback wirksam. ``all`` bedeutet alles erlaubt,
    ``none`` gesperrt (auch der Standard ohne Eintrag) und ``custom`` nennt die
    ausdrücklich erlaubten Namen. Unbekannte Werte werden sicher gesperrt.
    """
    _m, _fm, _body, lines = _frontmatter_parts(text)
    v2 = next(
        (section for section in _front_sections(lines) if section["key"] == "permissions"), None
    )
    if v2 is not None:
        rules = _v2_rules(lines) or []
        return _subagent_policy([rule for rule in rules if rule.get("action") == "subagent"])
    permission = next(
        (section for section in _front_sections(lines) if section["key"] == "permission"),
        None,
    )
    if not permission:
        return {"mode": "none", "allowed": []}
    block = lines[permission["start"] : permission["end"]]
    task_index, task_indent, task_inline = None, 0, ""
    for index, line in enumerate(block):
        match = re.match(r"^([ \t]+)task:[ \t]*(.*)$", line)
        if match:
            task_index = index
            task_indent = len(match.group(1))
            task_inline = match.group(2).strip()
            break
    if task_index is None:
        return {"mode": "none", "allowed": []}
    if task_inline:
        value = _unquote(task_inline).lower()
        if value == "allow":
            return {"mode": "all", "allowed": []}
        return {"mode": "none", "allowed": []}
    allowed, star = [], False
    for line in block[task_index + 1 :]:
        if not line.strip():
            continue
        indent = len(line) - len(line.lstrip(" \t"))
        if indent <= task_indent:
            break
        match = re.match(r"^[ \t]+([^:]+):[ \t]*(.*)$", line)
        if not match:
            continue
        key = _unquote(match.group(1).strip())
        value = _unquote(match.group(2).strip()).lower()
        if key == "*":
            star = value == "allow"
            continue
        if value == "allow":
            allowed.append(key)
    if star:
        return {"mode": "all", "allowed": []}
    unique = sorted(set(allowed))
    return {"mode": "custom" if unique else "none", "allowed": unique}


def _global_agent_map():
    """Alle systemweiten Agenten mit Rohtext; projektlokale bleiben außen vor."""
    folder = agent_dir("global")
    if not os.path.isdir(folder):
        return {}
    agents = {}
    for filename in sorted(os.listdir(folder)):
        if not filename.endswith(".md"):
            continue
        name = filename[:-3]
        if not NAME_RE.match(name):
            continue
        try:
            with open(os.path.join(folder, filename), encoding="utf-8", errors="replace") as handle:
                text = handle.read()
            parsed = _parse_agent_text(text)
        except (OSError, ValueError):
            continue
        agents[name] = {
            "name": name,
            "scope": "global",
            "model": (parsed.get("model") or "").strip(),
            "mode": parsed.get("mode") or "",
            "description": (parsed.get("description") or "")[:110],
            "text": text,
        }
    return agents


def agent_validate_hierarchy(name, allowed, own_text=None, vibe_agent=None):
    """Prüft erlaubte Subagenten auf Existenz, Modus und Zyklen.

    F32 erlaubt den Selbstaufruf: Ein Agent darf Subagenten seines eigenen
    Typs aufrufen, wenn er selbst im Modus ``subagent`` oder ``all`` läuft und
    nicht der Vibe-Agent ist. ``own_text`` ist der gerade gespeicherte Entwurf
    und hat Vorrang vor der vorhandenen Datei. ``vibe_agent`` überschreibt die
    Auflösung über die Rolle (``""`` schaltet die Vibe-Prüfung ab).
    """
    if not NAME_RE.match(name or ""):
        raise ValueError("Name: nur a-z, 0-9, _ und -")
    if not isinstance(allowed, list) or any(
        not isinstance(agent, str) or not NAME_RE.match(agent) for agent in allowed
    ):
        raise ValueError("Erlaubte Subagenten müssen eine Liste gültiger Agentennamen sein.")
    if vibe_agent is None:
        vibe_agent = vibe_agent_name()
    elif not isinstance(vibe_agent, str):
        raise ValueError("Vibe-Agent muss ein Name oder eine leere Zeichenkette sein.")
    global_agents = _global_agent_map()
    for target in allowed:
        if target == name:
            # F32: Der Selbstaufruf ist zulässig, aber die Vibe-Rolle und der
            # eigene Modus bleiben verbindlich (Vibe-Prüfung zuerst).
            if name == vibe_agent:
                raise ValueError(
                    "Der Vibe-Agent darf keine Subagenten seines eigenen Typs aufrufen."
                )
            if own_text is not None:
                own_mode = (_parse_agent_text(own_text).get("mode") or "").strip()
            else:
                own_info = global_agents.get(name)
                if not own_info:
                    raise ValueError("Unbekannter oder nicht systemweiter Subagent: " + name)
                own_mode = own_info["mode"]
            if own_mode not in ("subagent", "all", ""):
                raise ValueError(
                    "Agent '"
                    + name
                    + "' ist kein Subagent (mode "
                    + own_mode
                    + ") und darf nicht aufgerufen werden."
                )
            continue
        info = global_agents.get(target)
        if not info:
            raise ValueError("Unbekannter oder nicht systemweiter Subagent: " + target)
        mode = info["mode"] or "all"
        if mode not in ("subagent", "all"):
            raise ValueError(
                "Agent '"
                + target
                + "' ist kein Subagent (mode "
                + mode
                + ") und darf nicht aufgerufen werden."
            )
    graph = {
        agent: {t for t in agent_task_policy(info["text"])["allowed"] if t != agent}
        for agent, info in global_agents.items()
    }

    def reachable(start, goal, seen):
        if start == goal:
            return True
        if start in seen or start not in graph:
            return False
        seen.add(start)
        return any(reachable(nxt, goal, seen) for nxt in graph[start])

    for target in allowed:
        if target == name:
            continue  # F32: eine Selbstkante ist kein Zyklus
        if reachable(target, name, set()):
            raise ValueError(
                "Zyklus in der Agentenhierarchie: '"
                + name
                + "' ruft '"
                + target
                + "' auf, der wiederum zurückruft."
            )
    return sorted(set(allowed))


def _subagent_rules(allowed, allow_all=False):
    """Geordnete v2-``subagent``-Regeln für den gewünschten Freigabestand."""
    if allow_all:
        return [("subagent", "*", "allow")]
    names = sorted(set(allowed))
    if not names:
        return [("subagent", "*", "deny")]
    return [("subagent", "*", "deny")] + [("subagent", name, "allow") for name in names]


def agent_render_task(scope, text, allowed, allow_all=False):
    """Schreibt Subagenten-Rechte (v2, sonst v1-Fallback) und erhält alles andere."""
    if not allow_all:
        if not isinstance(allowed, list) or any(
            not isinstance(agent, str) or not NAME_RE.match(agent) for agent in allowed
        ):
            raise ValueError("Erlaubte Subagenten müssen eine Liste gültiger Agentennamen sein.")
    m, fm, _body, lines = _frontmatter_parts(text)
    sep = "\r\n" if "\r\n" in fm else "\n"
    sections = _front_sections(lines)
    v2 = next((section for section in sections if section["key"] == "permissions"), None)
    if v2 is not None:
        if v2["inline"]:
            raise ValueError(
                "permissions: wird nur in Blockform unterstützt; Inline-Rechte werden nicht verändert."
            )
        rules = [rule for rule in (_v2_rules(lines) or []) if rule.get("action") != "subagent"]
        rules += _subagent_rules(allowed, allow_all)
        lines[v2["start"] : v2["end"]] = ["permissions:"] + _rules_lines(rules)
        return text[: m.start(1)] + sep.join(lines) + text[m.end(1) :]
    permission = next((section for section in sections if section["key"] == "permission"), None)
    if permission is None:
        # Kein Rechteblock vorhanden: komplett als v2 anlegen.
        lines.extend(["permissions:"] + _rules_lines(_subagent_rules(allowed, allow_all)))
        return text[: m.start(1)] + sep.join(lines) + text[m.end(1) :]
    if permission["inline"]:
        raise ValueError(
            "permission: wird nur in Blockform unterstützt; Inline-Rechte werden nicht verändert."
        )
    # v1-Block: Passt er zu einer Vorlage, wird komplett auf v2 migriert;
    # ein individueller Block behält die v1-task-Syntax (Verhalten erhalten).
    raw_permission = "\n".join(lines[permission["start"] : permission["end"]])
    preset = None
    for key in V1_PERMS:
        if _same_block(raw_permission, "permission:\n" + V1_PERMS[key]):
            preset = key
            break
    if preset is not None:
        try:
            dirs = None if scope == "global" else write_dirs(scope)
        except ValueError:
            dirs = None
        rules = [rule for rule in _permission_rules(preset, dirs) if rule[0] != "subagent"]
        rules += _subagent_rules(allowed, allow_all)
        lines[permission["start"] : permission["end"]] = ["permissions:"] + _rules_lines(rules)
        return text[: m.start(1)] + sep.join(lines) + text[m.end(1) :]
    if allow_all:
        task_lines = ["  task: allow"]
    else:
        names = sorted(set(allowed))
        if not names:
            task_lines = ["  task: deny"]
        else:
            task_lines = ["  task:", '    "*": deny']
            task_lines += ["    " + agent + ": allow" for agent in names]
    start, end = permission["start"], permission["end"]
    task_index = None
    for index in range(start + 1, end):
        if re.match(r"^[ \t]+task:", lines[index]):
            task_index = index
            break
    if task_index is None:
        lines[end:end] = task_lines
    else:
        indent = len(lines[task_index]) - len(lines[task_index].lstrip(" \t"))
        task_end = task_index + 1
        while task_end < end:
            if not lines[task_end].strip():
                task_end += 1
                continue
            if len(lines[task_end]) - len(lines[task_end].lstrip(" \t")) <= indent:
                break
            task_end += 1
        while task_end > task_index + 1 and not lines[task_end - 1].strip():
            task_end -= 1
        lines[task_index:task_end] = task_lines
    return text[: m.start(1)] + sep.join(lines) + text[m.end(1) :]


def agent_prompt_scaffold(aufgabe, ergebnis, grenzen=""):
    """Gerüst, das die Aufgabe in den Mittelpunkt stellt und sie abkapselt."""
    aufgabe = str(aufgabe or "").strip()
    ergebnis = str(ergebnis or "").strip()
    if not aufgabe or not ergebnis:
        raise ValueError("Aufgabe und Ergebnis müssen beschrieben sein.")
    limits = str(grenzen or "").strip() or (
        "Der Agent entscheidet Ausführung und Detailtiefe selbst, aber nur "
        "innerhalb seines eigenen Bereichs."
    )
    return (
        "## Aufgabe\n" + aufgabe + "\n\n"
        "## Ergebnis\n" + ergebnis + "\n\n"
        "## Grenzen\n" + limits + "\n\n"
        "Die Aufgabe ist abzukapseln: Der Agent bearbeitet ausschließlich "
        "seinen eigenen Bereich und trifft keine Entscheidungen außerhalb davon.\n"
    )


def agent_version(refresh=False):
    """Erkennt die opencode-Version einmal je Prozess."""
    global _AGENT_VERSION
    if refresh or _AGENT_VERSION is None:
        _AGENT_VERSION = vibe_opencode.probe()
    return _AGENT_VERSION


def agent_version_warning():
    """Hinweis, wenn die installierte opencode-Version nicht exakt geprüft ist.

    Die Agentenregeln und das Verzeichnis ``.opencode/agents`` gelten
    unabhängig von der erkannten Version (V-007). Ein harter Riegel würde die
    Agentenverwaltung nach jedem opencode-Update ohne fachlichen Grund sperren;
    deshalb wird der Unterschied nur gemeldet (F26). Auch eine über ein
    Fallback-Profil behandelte Version (assumed) bleibt eine ungeprüfte
    Version und wird gemeldet.
    """
    info = agent_version()
    if info.checked:
        return ""
    return (
        info.message + " Die Agentenregeln gelten unverändert; "
        "der Schreibvorgang wird nicht gesperrt."
    )


def _agent_overlay(rows):
    """Konflikte und wirksame Priorität je Agentenname.

    Geprüfte opencode-Priorität (2.1.4): Ein Projektagent überschreibt einen
    gleichnamigen globalen Agenten. Der globale Agent bleibt in allen anderen
    Projekten wirksam. Gleichnamige Projektagenten verschiedener Projekte
    überschneiden sich nicht und sind deshalb kein Konflikt.
    """
    scopes = {}
    for row in rows:
        scopes.setdefault(row["name"], []).append(row["scope"])
    result = {}
    for name, entries in scopes.items():
        project_scopes = sorted(scope for scope in entries if scope != "global")
        has_global = "global" in entries
        result[name] = {
            "global": has_global,
            "projects": project_scopes,
            "conflict": has_global and bool(project_scopes),
            "overrides": "global" if has_global and project_scopes else "",
            "overridden_in": project_scopes if has_global else [],
        }
    return result


def agents_all():
    out, scopes = [], ["global"] + projects()
    roles = profiles_load().get("rollen", {})
    meta = agent_meta_load().get("agents", {})
    for scope in scopes:
        try:
            d = agent_dir(scope)
        except SystemExit:
            continue
        if not os.path.isdir(d):
            continue
        for f in sorted(os.listdir(d)):
            if not f.endswith(".md"):
                continue
            n = f[:-3]
            with open(os.path.join(d, f), encoding="utf-8", errors="replace") as fh:
                text = fh.read()
            try:
                parsed = _parse_agent_text(text)
                agent_validate(text)
                valid = True
            except ValueError:
                try:
                    parsed = _parse_agent_text(text)
                except ValueError:
                    parsed = {}
                valid = False
            raw_model = (parsed.get("model") or "").strip()
            policy = agent_task_policy(text)
            out.append(
                {
                    "name": n,
                    "scope": scope,
                    "model": raw_model or "-",
                    "mode": parsed.get("mode") or "all",
                    "description": (parsed.get("description") or "")[:110],
                    "valid": valid,
                    "role": roles.get(n, "") if scope == "global" else "",
                    "result": meta.get(n, {}).get("result", "") if scope == "global" else "",
                    "is_vibe": scope == "global" and roles.get(n) == "vibe",
                    "model_missing": not raw_model,
                    "allowed_agents": policy["allowed"] if scope == "global" else [],
                    "task_mode": policy["mode"] if scope == "global" else "none",
                }
            )
    overlay = _agent_overlay(out)
    for row in out:
        info = overlay[row["name"]]
        row["conflict"] = info["conflict"]
        row["shadow"] = info["conflict"]
        row["overrides"] = info["overrides"]
        row["overridden_in"] = list(info["overridden_in"])
        if row["scope"] == "global":
            row["priority"] = (
                ("wird überschrieben in: " + ", ".join(info["overridden_in"]))
                if info["overridden_in"]
                else "gilt global"
            )
        else:
            row["priority"] = (
                "überschreibt global" if info["global"] else "gilt nur in " + row["scope"]
            )
    return out


# ---------- Agentenauswahl je Projekt (F17/AP03) ----------
# Projekte verwenden ausschließlich systemweite Agenten. Gespeichert wird in
# Version 2 die ausdrückliche Liste der aktiven Agenten (``aktiv``) sowie
# optionale Modellüberschreibungen (``modelle``). Ohne Datei ist nur der
# Vibe-Agent aktiv. Version 1 (``deaktiviert``) wird beim Lesen migriert.
PROJECT_AGENTS_VERSION = 3
PROJECT_AGENTS_KEYS = ("version", "aktiv", "modelle", "opencode")
PROJECT_AGENT_MODEL_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:/@+-]*$")
# opencode-eigene Subagenten (AP2-Korbat): keine Dateiagenten, werden allein
# über die opencode-Subagenten-Mechanik gesteuert (disabled/model je Projekt).
OPENCODE_AGENTS = ("general", "explore")
OPENCODE_AGENT_DESCRIPTIONS = {
    "general": "Allzweck-Subagent für Recherche, Code-Suche und mehrstufige Aufgaben.",
    "explore": "Schneller Subagent, der Codebestände gezielt durchsucht (Dateien, Muster, Begriffe).",
}


def project_agents_path(name):
    """Ablage der projektspezifischen Agentenauswahl."""
    return os.path.join(ppath(name), ".vibe", "agents.json")


def _project_agents_check(data):
    """Prüft und normalisiert die Projektkonfiguration ohne sie zu schreiben."""
    if not isinstance(data, dict):
        raise ValueError("Die Agentenauswahl muss ein JSON-Objekt sein.")
    unknown = sorted(set(data) - set(PROJECT_AGENTS_KEYS))
    if unknown:
        raise ValueError("Unbekannte Felder in der Agentenauswahl: " + ", ".join(unknown))
    version = data.get("version", PROJECT_AGENTS_VERSION)
    if version != PROJECT_AGENTS_VERSION:
        raise ValueError(f"Unbekannte Version der Agentenauswahl: {version!r}")
    active = data.get("aktiv", [])
    if not isinstance(active, list) or any(not isinstance(item, str) for item in active):
        raise ValueError("'aktiv' muss eine Liste von Agentennamen sein.")
    for item in active:
        if not NAME_RE.match(item):
            raise ValueError("Ungültiger Agentenname in 'aktiv': " + repr(item))
        if item in OPENCODE_AGENTS:
            raise ValueError(
                "Der opencode-Agent '"
                + item
                + "' ist kein Startagent und darf nicht in 'aktiv' stehen."
            )
    models = data.get("modelle", {})
    if not isinstance(models, dict):
        raise ValueError("'modelle' muss ein Objekt mit Agentenname und Modell sein.")
    clean_models = {}
    for agent, model in models.items():
        if not isinstance(agent, str) or not NAME_RE.match(agent):
            raise ValueError("Ungültiger Agentenname in 'modelle': " + repr(agent))
        if not isinstance(model, str):
            raise ValueError("Das Modell muss eine Zeichenkette sein.")
        value = model.strip()
        if value:
            if not PROJECT_AGENT_MODEL_RE.match(value):
                raise ValueError(
                    "Das Modell muss die Form 'anbieter/modell' ohne Leerzeichen haben."
                )
            clean_models[agent] = value
    opencode = data.get("opencode", {})
    if not isinstance(opencode, dict):
        raise ValueError("'opencode' muss ein Objekt mit den Agenten general/explore sein.")
    opencode_unknown = sorted(set(opencode) - set(OPENCODE_AGENTS))
    if opencode_unknown:
        raise ValueError("Unbekannte opencode-Agenten: " + ", ".join(opencode_unknown))
    clean_opencode = {}
    for name in OPENCODE_AGENTS:
        entry = opencode.get(name, {"aktiv": True, "modell": ""})
        if not isinstance(entry, dict):
            raise ValueError("Der opencode-Eintrag '" + name + "' muss ein Objekt sein.")
        entry_unknown = sorted(set(entry) - {"aktiv", "modell"})
        if entry_unknown:
            raise ValueError(
                "Unbekannte Felder beim opencode-Agenten '"
                + name
                + "': "
                + ", ".join(entry_unknown)
            )
        aktiv = entry.get("aktiv", True)
        if not isinstance(aktiv, bool):
            raise ValueError("'aktiv' des opencode-Agenten '" + name + "' muss ein JSON-Bool sein.")
        modell = entry.get("modell", "")
        if not isinstance(modell, str):
            raise ValueError("Das Modell muss eine Zeichenkette sein.")
        value = modell.strip()
        if value:
            if not PROJECT_AGENT_MODEL_RE.match(value):
                raise ValueError(
                    "Das Modell muss die Form 'anbieter/modell' ohne Leerzeichen haben."
                )
            clean_opencode[name] = {"aktiv": aktiv, "modell": value}
        else:
            clean_opencode[name] = {"aktiv": aktiv, "modell": ""}
    return {
        "version": PROJECT_AGENTS_VERSION,
        "aktiv": sorted(set(active)),
        "modelle": dict(sorted(clean_models.items())),
        "opencode": clean_opencode,
    }


def _default_opencode():
    return {name: {"aktiv": True, "modell": ""} for name in OPENCODE_AGENTS}


def _project_agents_default():
    vibe = vibe_agent_name()
    return {
        "version": PROJECT_AGENTS_VERSION,
        "aktiv": [vibe] if vibe else [],
        "modelle": {},
        "opencode": _default_opencode(),
    }


def _project_agents_read(snapshot):
    """Liest die Agentenauswahl aus einem Snapshot; fehlend heißt Standardzustand."""
    if not snapshot.exists:
        return _project_agents_default()
    try:
        data = json.loads(snapshot.text)
    except (TypeError, ValueError):
        raise ValueError("Die Agentenauswahl ist kein gültiges JSON: " + snapshot.path)
    if not isinstance(data, dict):
        raise ValueError("Die Agentenauswahl muss ein JSON-Objekt sein.")
    version = data.get("version", 1)
    if version == 1:
        unknown = sorted(set(data) - {"version", "deaktiviert", "modelle"})
        if unknown:
            raise ValueError("Unbekannte Felder in der Agentenauswahl: " + ", ".join(unknown))
        disabled = data.get("deaktiviert", [])
        if not isinstance(disabled, list) or any(not isinstance(item, str) for item in disabled):
            raise ValueError("'deaktiviert' muss eine Liste von Agentennamen sein.")
        names = set(_global_agent_map())
        active = names - set(disabled)
        vibe = vibe_agent_name()
        if vibe:
            active.add(vibe)
        data = {
            "version": PROJECT_AGENTS_VERSION,
            "aktiv": sorted(active),
            "modelle": data.get("modelle", {}),
        }
    elif version == 2:
        data = dict(data)
        data["version"] = PROJECT_AGENTS_VERSION
        data.setdefault("opencode", _default_opencode())
    return _project_agents_check(data)


def project_agents_load(name, snapshot=None):
    """Liefert (Konfiguration, Snapshot); eine fehlende Datei bleibt unverändert."""
    snapshot = snapshot or vibe_storage.read_snapshot(project_agents_path(name))
    return _project_agents_read(snapshot), snapshot


def project_agents_save(name, data, expected=None):
    """Schreibt die Agentenauswahl atomar und prüft eine erwartete Prüfsumme."""
    config = _project_agents_check(data)
    text = json.dumps(config, indent=1, ensure_ascii=False, sort_keys=True) + "\n"
    vibe_storage.write_text(project_agents_path(name), text, expected=expected)
    return config


def project_agent_inventory(name):
    """Verfügbare Agenten eines Projekts: ausschließlich systemweite Agenten."""
    return {
        agent: {key: value for key, value in info.items() if key != "text"}
        for agent, info in _global_agent_map().items()
    }


def project_agent_rows(name):
    """Agenten eines Projekts mit Auswahl, Überschreibung und wirksamem Modell."""
    global_agents = _global_agent_map()
    inventory = {
        agent: {key: value for key, value in info.items() if key != "text"}
        for agent, info in global_agents.items()
    }
    config, _snapshot = project_agents_load(name)
    active = set(config["aktiv"])
    overrides = config["modelle"]
    roles = profiles_load().get("rollen", {})
    meta = agent_meta_load().get("agents", {})
    rows = []
    for agent in sorted(inventory):
        row = dict(inventory[agent])
        is_vibe = roles.get(agent) == "vibe"
        configured = agent in active or is_vibe
        base = row["model"] or "-"
        override = overrides.get(agent, "")
        policy = agent_task_policy(global_agents[agent]["text"])
        row.update(
            configured=configured,
            selected=configured,
            is_vibe=is_vibe,
            model=base,
            override=override,
            effective_model=override or base,
            result=meta.get(agent, {}).get("result", ""),
            role=roles.get(agent, ""),
            allowed_agents=policy["allowed"] if policy["mode"] == "custom" else [],
            task_mode=policy["mode"],
        )
        rows.append(row)
    # opencode-eigene Subagenten general/explore: keine Dateiagenten, werden
    # allein über die Projektkonfiguration (aktiv/modell) gesteuert.
    opencode = config.get("opencode", {})
    for agent in OPENCODE_AGENTS:
        entry = opencode.get(agent, {"aktiv": True, "modell": ""})
        aktiv = entry.get("aktiv", True)
        modell = entry.get("modell", "")
        rows.append(
            {
                "name": agent,
                "scope": "opencode",
                "opencode": True,
                "model": "",
                "mode": "subagent",
                "description": OPENCODE_AGENT_DESCRIPTIONS.get(agent, ""),
                "configured": aktiv,
                "selected": aktiv,
                "is_vibe": False,
                "override": modell,
                "effective_model": modell,
                "result": "",
                "role": "",
                "allowed_agents": [],
                "task_mode": "none",
            }
        )
    return rows


def project_agent_set(name, agent, selected=None, model=None):
    """Ändert Auswahl oder Modellüberschreibung genau eines Agenten.

    Es wird ausschließlich die Projektdatei geschrieben; Agentendateien und
    andere Projekte bleiben unverändert. Der Vibe-Agent bleibt immer aktiv.
    Für ``general``/``explore`` wird nur der opencode-Abschnitt geschrieben.
    """
    if not NAME_RE.match(agent or ""):
        raise ValueError("Agentenname: nur a-z, 0-9, _ und -")
    if selected is not None and not isinstance(selected, bool):
        raise ValueError("'selected' muss wahr oder falsch sein.")
    if agent in OPENCODE_AGENTS:
        return _opencode_agent_set(name, agent, selected, model)
    inventory = project_agent_inventory(name)
    if agent not in inventory:
        raise ValueError(f"Agent '{agent}' ist für dieses Projekt nicht verfügbar.")
    config, snapshot = project_agents_load(name)
    active = set(config["aktiv"])
    vibe = vibe_agent_name()
    if vibe:
        active.add(vibe)
    models = dict(config["modelle"])
    if selected is not None:
        if selected:
            active.add(agent)
        else:
            if agent == vibe:
                raise ValueError("Der Vibe-Agent kann nicht abgewählt werden.")
            active.discard(agent)
    if model is not None:
        if not isinstance(model, str):
            raise ValueError("Das Modell muss eine Zeichenkette sein.")
        value = model.strip()
        if value:
            if not PROJECT_AGENT_MODEL_RE.match(value):
                raise ValueError(
                    "Das Modell muss die Form 'anbieter/modell' ohne Leerzeichen haben."
                )
            models[agent] = value
        else:
            models.pop(agent, None)
    if active == set(config["aktiv"]) and models == config["modelle"]:
        return config
    return project_agents_save(
        name,
        {
            "version": PROJECT_AGENTS_VERSION,
            "aktiv": sorted(active),
            "modelle": models,
            "opencode": config.get("opencode", {}),
        },
        expected=snapshot.digest if snapshot.exists else vibe_storage.MISSING,
    )


def _opencode_agent_set(name, agent, selected, model):
    """Schreibt nur den opencode-Abschnitt für general/explore."""
    config, snapshot = project_agents_load(name)
    opencode = {key: dict(value) for key, value in config.get("opencode", {}).items()}
    entry = opencode.setdefault(agent, {"aktiv": True, "modell": ""})
    changed = False
    if selected is not None and entry.get("aktiv", True) != selected:
        entry["aktiv"] = selected
        changed = True
    if model is not None:
        if not isinstance(model, str):
            raise ValueError("Das Modell muss eine Zeichenkette sein.")
        value = model.strip()
        if value:
            if not PROJECT_AGENT_MODEL_RE.match(value):
                raise ValueError(
                    "Das Modell muss die Form 'anbieter/modell' ohne Leerzeichen haben."
                )
            if entry.get("modell", "") != value:
                entry["modell"] = value
                changed = True
        elif entry.get("modell", ""):
            entry["modell"] = ""
            changed = True
    if not changed:
        return config
    new_config = dict(config)
    new_config["opencode"] = opencode
    return project_agents_save(
        name, new_config, expected=snapshot.digest if snapshot.exists else vibe_storage.MISSING
    )


def run_agent_selection(name, agent):
    """Prüft die Projektauswahl und liefert die Modellüberschreibung (oder '').

    Erst mit einem definierten Vibe-Agenten gilt die Projektauswahl. Solange
    keiner eingerichtet ist, bleibt ein ausdrücklich gewählter systemweiter
    Agent lauffähig; so starten bestehende Installationen vor der
    Rollenzuweisung weiterhin.
    """
    config, _snapshot = project_agents_load(name)
    active = set(config["aktiv"])
    vibe = vibe_agent_name()
    if vibe:
        active.add(vibe)
        if agent not in active:
            raise ValueError(
                f"Agent '{agent}' ist für dieses Projekt nicht ausgewählt oder nicht konfiguriert."
            )
    return config["modelle"].get(agent, "")


def repair_project_agent(name, agent):
    """Setzt AGENT in .vibe/project.env ohne Anführungszeichen und erhält alle anderen Zeilen.

    Der Startagent wird bewusst unquoted geschrieben, damit die von Hand
    gepflegte Projektdatei ihr bisheriges Format behält. Die Prüfsumme
    verhindert, dass eine gleichzeitige Änderung still überschrieben wird.
    """
    if not NAME_RE.match(agent or ""):
        raise ValueError("Ungültiger Agentenname für den Start: " + repr(agent))
    fp = os.path.join(ppath(name), ".vibe", "project.env")
    snapshot = vibe_storage.read_snapshot(fp)
    if not snapshot.exists:
        raise ValueError("Nicht für vibe vorbereitet: " + fp)
    text = snapshot.text
    newline = "\r\n" if "\r\n" in text else "\n"
    pattern = re.compile(r"^(\s*)AGENT[ \t]*=[^\r\n]*(\r\n|\n|\r|$)", re.M)
    if pattern.search(text):
        updated = pattern.sub(
            lambda hit: hit.group(1) + "AGENT=" + agent + hit.group(2),
            text,
            count=1,
        )
    else:
        if text and not text.endswith(("\n", "\r")):
            text += newline
        updated = text + "AGENT=" + agent + newline
    if updated == snapshot.text:
        return
    vibe_storage.write_text(fp, updated, expected=snapshot.digest)


def effective_agent(name, scope="global"):
    """Bereich, dessen Datei für einen Agentennamen tatsächlich gilt."""
    if not NAME_RE.match(name or ""):
        raise ValueError("Name: nur a-z, 0-9, _ und -")
    if scope != "global" and os.path.exists(agent_path(scope, name)):
        return scope
    if os.path.exists(agent_path("global", name)):
        return "global"
    raise ValueError("Agent nicht gefunden: " + name)


def agent_path(scope, name):
    if not NAME_RE.match(name or ""):
        raise ValueError("Name: nur a-z, 0-9, _ und -")
    return os.path.join(agent_dir(scope), name + ".md")


def agent_read(scope, name):
    p = agent_path(scope, name)
    if not os.path.exists(p):
        raise ValueError("Agent nicht gefunden: " + name)
    with open(p, encoding="utf-8") as fh:
        return fh.read()


def agent_validate(text):
    parsed = _parse_agent_text(text)
    for key in AGENT_FIELDS:
        value = parsed.get(key, "")
        if value:
            _validate_agent_field(key, value)
    if not parsed.get("description"):
        raise ValueError("Im Frontmatter fehlt 'description' (Pflichtfeld in opencode).")
    fm = {key: parsed[key] for key in AGENT_FIELDS if parsed.get(key)}
    vibe_opencode.validate_agent(fm, parsed["prompt"])
    return fm


def agent_backup_dir(scope):
    get_paths()
    return os.path.join(BACKUPS, safe(scope))


def agent_backups(scope, name):
    """Vorhandene Sicherungen eines Agenten, älteste zuerst."""
    if not NAME_RE.match(name or ""):
        raise ValueError("Name: nur a-z, 0-9, _ und -")
    # list_backups() arbeitet mit Präfixen. "tester-2-..." beginnt ebenfalls
    # mit "tester-" und wäre sonst eine Sicherung des Agenten "tester".
    # Deshalb wird der vollständige Sicherungsname geprüft.
    pattern = re.compile(r"^" + re.escape(name) + r"-\d{8}-\d{6}-\d{6}-[0-9a-f]{4}(?:-\d+)?\.md$")
    return [
        item
        for item in vibe_storage.list_backups(agent_backup_dir(scope), label=name)
        if pattern.match(item)
    ]


def agent_backup(scope, name):
    """Sichert die unveränderte Agentendatei im Bereichssicherungsordner.

    Unbekannte Agenten und unsichere Namen werfen ``ValueError``; keine
    Sicherung wird angelegt. Die Agentendatei selbst bleibt byte-identisch.
    """
    p = agent_path(scope, name)
    if not vibe_storage.read_snapshot(p).exists:
        raise ValueError("Agent nicht gefunden: " + str(name))
    return vibe_storage.backup_file(p, agent_backup_dir(scope), label=name)


def agent_restore(scope, name, backup=None):
    """Stellt eine Sicherung wieder her; ohne Angabe die neueste."""
    items = agent_backups(scope, name)
    if not items:
        raise ValueError(f"Keine Sicherung für Agent '{name}' in {agent_backup_dir(scope)}")
    chosen = backup or items[-1]
    if chosen not in items:
        raise ValueError("Sicherung gehört nicht zu diesem Agenten: " + chosen)
    p = agent_path(scope, name)
    current = vibe_storage.read_snapshot(p)
    expected = current.digest if current.exists else vibe_storage.MISSING
    return vibe_storage.restore_backup(
        agent_backup_dir(scope), chosen, p, expected=expected, label=name
    )


def agent_snapshot(scope, name):
    """Inhalt und Prüfsumme eines Agenten für konfliktfreies Speichern."""
    p = agent_path(scope, name)
    snapshot = vibe_storage.read_snapshot(p)
    if not snapshot.exists:
        raise ValueError("Agent nicht gefunden: " + name)
    return snapshot


def agent_write(scope, name, text, create=False, expected=None):
    fm = agent_validate(text)
    p = agent_path(scope, name)
    snapshot = vibe_storage.read_snapshot(p)
    if create and snapshot.exists:
        raise ValueError(f"Agent '{name}' existiert in diesem Bereich schon.")
    if expected is not None:
        vibe_storage.check_expected(p, snapshot, expected)
    content = text if text.endswith("\n") else text + "\n"
    vibe_storage.write_text_with_backup(
        p,
        content,
        agent_backup_dir(scope),
        label=name,
        expected=snapshot.digest if snapshot.exists else vibe_storage.MISSING,
    )
    warn = []
    version_warning = agent_version_warning()
    if version_warning:
        warn.append(version_warning)
    ml = models_list()
    if fm.get("model") and ml and fm["model"] not in ml:
        warn.append(
            f"Modell '{fm['model']}' steht nicht in 'opencode models' (Anbieter verbunden?)."
        )
    notes = vibe_storage.filesystem_notes(p)
    if notes["warning"]:
        warn.append(notes["warning"])
    return warn


def agent_delete(scope, name):
    p = agent_path(scope, name)
    # Sicherung und Löschen unter derselben Sperre: kein Speichervorgang kann
    # dazwischen den neuesten Stand schreiben, der dann nicht gesichert wäre.
    with vibe_storage.locked(p):
        snapshot = vibe_storage.read_snapshot(p)
        if not snapshot.exists:
            raise ValueError("Agent nicht gefunden: " + name)
        vibe_storage.backup_bytes(p, snapshot.data, agent_backup_dir(scope), label=name)
        os.remove(p)


def agent_copy(scope, name, to_scope):
    if scope == to_scope:
        raise ValueError("Quelle und Ziel sind gleich.")
    text = agent_read(scope, name)
    if to_scope != "global" and _edit_grants_write(text):
        text = _rewrite_edit_block(text, write_dirs(to_scope))
    return agent_write(to_scope, name, text, create=True, expected=vibe_storage.MISSING)


def agent_template(
    description,
    mode="subagent",
    model="",
    temperature="",
    steps="",
    perm="lesen",
    prompt="",
    write_dirs=None,
):
    if perm not in PERMS:
        perm = "lesen"
    # Ein Entwurf darf den Platzhalter "Beschreibung fehlt" enthalten; erst
    # agent_write/agent_validate verlangt eine echte Beschreibung. Geprüft wird
    # hier nur, was das Frontmatter zerstören würde (Zeilenumbrüche, YAML-Sonderzeichen).
    description = str(description or "").strip()
    description = description or "Beschreibung fehlt"
    mode = _validate_agent_field("mode", mode or "subagent")
    model = _validate_agent_field("model", model) if str(model or "").strip() else ""
    temperature = (
        _validate_agent_field("temperature", temperature) if str(temperature or "").strip() else ""
    )
    steps = _validate_agent_field("steps", steps) if str(steps or "").strip() else ""
    lines = ["---", f"description: {_front_value(description)}", f"mode: {mode}"]
    if model:
        lines.append(f"model: {model}")
    if temperature:
        lines.append(f"temperature: {temperature}")
    if steps:
        lines.append(f"steps: {steps}")
    lines += [
        "permissions:",
        permission_block(perm, write_dirs),
        "---",
        "",
        prompt.strip()
        or "You are a helpful agent. Describe the task, rules and output format here.",
    ]
    return "\n".join(lines) + "\n"


def _models_cache():
    """Gelesener Modell-Cache oder ``None`` (fehlend/unlesbar)."""
    get_paths()
    snapshot = vibe_storage.read_snapshot(MODELS_CACHE_FILE)
    if not snapshot.exists:
        return None
    try:
        data = json.loads(snapshot.text)
    except (TypeError, ValueError):
        return None
    if not isinstance(data, dict) or not isinstance(data.get("models"), list):
        return None
    info = data.get("info")
    if not isinstance(info, dict):
        info = {}
    incomplete = data.get("info_unvollstaendig")
    if not isinstance(incomplete, list):
        incomplete = []
    providers = data.get("providers")
    if not isinstance(providers, list):
        providers = []
    return {
        "models": [str(model) for model in data["models"]],
        "providers": [str(provider) for provider in providers],
        "stand": str(data.get("stand") or ""),
        "info": info,
        "info_unvollstaendig": [str(model) for model in incomplete],
    }


def models_list():
    """Alle Modelle des aktiven Harness; ein vorhandener Cache hat Vorrang."""
    cached = _models_cache()
    if cached is not None:
        return list(cached["models"])
    return vibe_harness.list_models(state_dir=get_paths().state)["models"]


def models_state():
    """Modelle samt Cache-Stand, Details und Fehlermeldung des Live-Laufs."""
    cached = _models_cache()
    if cached is not None:
        return {
            "models": list(cached["models"]),
            "providers": list(cached["providers"]),
            "stand": cached["stand"],
            "error": "",
            "info": cached["info"],
            "info_unvollstaendig": list(cached["info_unvollstaendig"]),
        }
    try:
        result = vibe_harness.list_models(state_dir=get_paths().state)
    except vibe_harness.HarnessError as error:
        return {
            "models": [],
            "providers": [],
            "stand": "",
            "error": str(error),
            "info": {},
            "info_unvollstaendig": [],
        }
    live = [str(model) for model in (result.get("models") or [])]
    enriched = vibe_models.enrich(models_info().get("models") or [], live)
    return {
        "models": live,
        "providers": _model_providers(live, result.get("providers")),
        "stand": "",
        "error": str(result.get("error") or ""),
        "info": enriched["info"],
        "info_unvollstaendig": enriched["info_unvollstaendig"],
    }


def _model_providers(models, harness_providers=None):
    """Anbieter aus Harness-Antwort und Modell-ID-Präfixen, ohne Duplikate."""
    providers = []
    for value in harness_providers or []:
        name = str(value or "").strip()
        if name and name not in providers:
            providers.append(name)
    for model_id in models or []:
        if "/" not in model_id:
            continue
        name = model_id.split("/", 1)[0].strip()
        if name and name not in providers:
            providers.append(name)
    return providers


def _seed_previous_details(enriched, previous, live, details):
    """Übernimmt zuvor gespeicherte Details für Modelle ohne frische Daten.

    Nur aktuell verfügbare Modelle werden betrachtet; Angaben zu entfernten
    Modellen oder Anbietern wandern nicht in den neuen Cache. Die frische
    Katalog-Anreicherung füllt fehlende Felder, ohne die gespeicherten Werte zu
    überschreiben. Liefert die Liste der ergänzten Modell-IDs.
    """
    if not isinstance(previous, dict):
        return []
    prior_info = previous.get("info")
    if not isinstance(prior_info, dict):
        return []
    prior_incomplete = set(previous.get("info_unvollstaendig") or [])
    info = enriched.setdefault("info", {})
    incomplete = enriched.setdefault("info_unvollstaendig", [])
    seeded = []
    for model_id in live:
        if model_id in details:
            continue
        prior = prior_info.get(model_id)
        if not isinstance(prior, dict):
            continue
        base = dict(prior)
        fresh = info.get(model_id)
        if isinstance(fresh, dict):
            for key, value in fresh.items():
                if key == "fakten":
                    fakten = dict(value or {})
                    prior_fakten = base.get("fakten")
                    if isinstance(prior_fakten, dict):
                        fakten.update(prior_fakten)
                    base["fakten"] = fakten
                elif key == "preis":
                    status = (value or {}).get("status") if isinstance(value, dict) else ""
                    if status in ("bekannt", "kostenlos") or not base.get("preis"):
                        base["preis"] = value
                elif key == "hinweis":
                    continue
                elif key not in base or base.get(key) in ("", None, [], {}):
                    base[key] = value
        info[model_id] = base
        seeded.append(model_id)
        if model_id in prior_incomplete and model_id not in incomplete:
            incomplete.append(model_id)
    return seeded


def _merge_model_details(enriched, details, live, seed_ids=()):
    """models.dev-Felder gewinnen; lokale Katalogdaten füllen Lücken."""
    info = dict(enriched.get("info") or {})
    incomplete = list(enriched.get("info_unvollstaendig") or [])
    seeded = set(seed_ids or ())
    for model_id in live:
        detail = details.get(model_id)
        if not isinstance(detail, dict) and model_id not in seeded:
            continue
        base = dict(info.get(model_id) or {})
        for key, value in (detail or {}).items():
            if key == "fakten":
                fakten = dict(base.get("fakten") or {})
                fakten.update(value or {})
                base["fakten"] = fakten
            elif key == "quelldaten":
                base["quelldaten"] = dict(value)
            elif key == "preis":
                status = (value or {}).get("status") if isinstance(value, dict) else ""
                if status in ("bekannt", "kostenlos") or not base.get("preis"):
                    base["preis"] = value
            elif key == "bild":
                base["bild"] = bool(value)
            elif value not in ("", None):
                base[key] = value
        price = base.get("preis") if isinstance(base.get("preis"), dict) else {}
        complete = (
            bool(base.get("name"))
            and bool(base.get("anbieter"))
            and price.get("status") in ("bekannt", "kostenlos")
        )
        if complete:
            base["hinweis"] = ""
            if model_id in incomplete:
                incomplete.remove(model_id)
        elif not base.get("hinweis"):
            base["hinweis"] = "Angaben zu diesem Modell sind unvollständig."
        info[model_id] = base
    return info, incomplete


def _models_refresh_message(persisted, models, providers, incomplete, errors, stand):
    """Deutschsprachige Zusammenfassung des Refresh-Ergebnisses."""
    if persisted:
        text = (
            "Modelle aktualisiert: "
            + str(len(models))
            + " Modelle von "
            + str(len(providers))
            + " Anbietern (Stand "
            + stand
            + ")."
        )
        if incomplete:
            text += (
                " "
                + str(len(incomplete))
                + " der "
                + str(len(models))
                + " Modelle haben unvollständige Daten."
            )
        elif models:
            text += " Alle " + str(len(models)) + " Modelle haben vollständige Daten."
        if errors:
            text += " Nicht alle Quellen waren erreichbar: " + " | ".join(errors)
        return text
    text = "Modellaktualisierung fehlgeschlagen."
    if models:
        text += " " + str(len(models)) + " Modelle wurden geladen, aber nicht gespeichert."
    if errors:
        text += " Fehler: " + " | ".join(errors)
    else:
        text += " Keine Modelle vom Harness erhalten."
    return text


def models_refresh():
    """Holt alle Modelle und Anbieter live und schreibt den Cache neu.

    Ein erfolgreicher Lauf ersetzt die Daten vollständig. Zuvor gespeicherte
    Details bleiben nur für Modelle erhalten, für die models.dev diesmal keine
    frischen Angaben liefert. Fehler einzelner Quellen werden gesammelt;
    brauchbare Harness-Daten bleiben erhalten. Nur ein Lauf mit Modellen
    schreibt.
    """
    get_paths()
    previous = _models_cache()
    errors = []
    models = []
    harness_providers = []
    try:
        result = vibe_harness.list_models(state_dir=get_paths().state)
    except Exception as error:  # pylint: disable=broad-exception-caught
        result = None
        errors.append("Harness: " + (str(error) or type(error).__name__))
    if isinstance(result, dict):
        if result.get("ok"):
            models = [str(model) for model in (result.get("models") or [])]
            harness_providers = result.get("providers") or []
        else:
            errors.append(
                "Harness: " + str(result.get("error") or "Modelle konnten nicht geladen werden")
            )

    dev_providers = {}
    try:
        dev = vibe_models.load_models_dev()
    except Exception as error:  # pylint: disable=broad-exception-caught
        dev = None
        errors.append("models.dev: " + (str(error) or type(error).__name__))
    if isinstance(dev, dict):
        if dev.get("ok"):
            dev_providers = dev.get("providers") or {}
        elif dev.get("error"):
            errors.append(str(dev.get("error")))
        else:
            errors.append("models.dev: Katalog konnte nicht geladen werden")

    providers = _model_providers(models, harness_providers)
    stand = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    if not models:
        if not errors:
            errors.append("Harness: Keine Modelle erhalten")
        return {
            "ok": False,
            "errors": errors,
            "models": [],
            "providers": providers,
            "stand": stand,
            "persisted": False,
            "partial": bool(errors),
            "message": _models_refresh_message(False, [], providers, [], errors, stand),
        }

    matched = vibe_models.match_models_dev(dev_providers, models)
    details = matched.get("details") or {}
    enriched = vibe_models.enrich(models_info().get("models") or [], models)
    seeded = _seed_previous_details(enriched, previous, models, details)
    info, incomplete = _merge_model_details(enriched, details, models, seeded)
    payload = {
        "stand": stand,
        "models": models,
        "providers": providers,
        "info": info,
        "info_unvollstaendig": incomplete,
    }
    persisted = False
    try:
        vibe_storage.write_text(MODELS_CACHE_FILE, json.dumps(payload, ensure_ascii=False))
        persisted = True
    except (OSError, vibe_storage.StorageError) as error:
        errors.append("Cache: " + str(error))
    return {
        "ok": persisted,
        "errors": errors,
        "models": models,
        "providers": providers,
        "stand": stand,
        "persisted": persisted,
        "partial": bool(errors),
        "message": _models_refresh_message(persisted, models, providers, incomplete, errors, stand),
    }


def _cache_age_seconds(cache, now=None):
    """Alter des Cache-Stands in Sekunden; ``None`` bei fehlendem Datum."""
    stand = str((cache or {}).get("stand") or "")
    try:
        moment = datetime.datetime.strptime(stand, "%Y-%m-%dT%H:%M:%SZ").replace(
            tzinfo=datetime.timezone.utc
        )
    except (TypeError, ValueError):
        return None
    now = now or datetime.datetime.now(datetime.timezone.utc)
    if now.tzinfo is None:
        now = now.replace(tzinfo=datetime.timezone.utc)
    return (now - moment).total_seconds()


def models_refresh_if_due(force=False, now=None, max_age_seconds=86400):
    """Aktualisiert nur bei fehlendem, unlesbarem oder zu altem Cache."""
    cache = _models_cache()
    age = _cache_age_seconds(cache, now)
    if not force and cache is not None and age is not None and age <= max_age_seconds:
        return {
            "ok": True,
            "message": "Modell-Cache ist aktuell.",
            "errors": [],
            "models": list(cache["models"]),
            "providers": list(cache["providers"]),
            "stand": cache["stand"],
            "persisted": False,
            "partial": False,
            "skipped": True,
        }
    result = dict(models_refresh())
    result["skipped"] = False
    return result


def models_start_refresh_scheduler(interval_seconds=86400, on_tick=None):
    """Startet den täglichen Modell-Refresh als Daemon und liefert das Stop-Event."""
    stop = threading.Event()

    def notify(result):
        if on_tick is None:
            return
        try:
            on_tick(result)
        except Exception:  # pylint: disable=broad-exception-caught
            pass

    def run():
        try:
            notify(models_refresh())
        except Exception as error:  # pylint: disable=broad-exception-caught
            notify({"ok": False, "message": str(error), "errors": [str(error)]})
        while not stop.wait(interval_seconds):
            try:
                notify(models_refresh_if_due())
            except Exception as error:  # pylint: disable=broad-exception-caught
                notify({"ok": False, "message": str(error), "errors": [str(error)]})

    threading.Thread(target=run, daemon=True, name="vibe-models-refresh").start()
    return stop


def models_info():
    """Modellkatalog als normalisierte Sicht inklusive Prüfbefunden."""
    get_paths()
    return vibe_models.load(MODELS_FILE)


def models_info_map():
    return {m["id"]: m for m in models_info().get("models", [])}


def _editor(path):
    ed = os.environ.get("EDITOR") or shutil.which("nano") or shutil.which("vi") or "vi"
    subprocess.run([ed, path])


def _model_value(model, section, key):
    node = (model.get(section) or {}).get(key)
    return vibe_models.assertion_text(node)


def _model_sources(info):
    """Eindeutige Quellen mit Datum aus Katalogkopf und Angaben."""
    rows, seen = [], set()
    for item in info.get("quellen") or []:
        if not isinstance(item, dict):
            continue
        name, datum = str(item.get("name") or "").strip(), str(item.get("datum") or "").strip()
        if name and (name, datum) not in seen:
            seen.add((name, datum))
            rows.append((name, datum))
    if rows:
        return rows
    for model in info.get("models") or []:
        for section in ("fakten", "einschaetzungen"):
            for node in (model.get(section) or {}).values():
                if not isinstance(node, dict):
                    continue
                name, datum = (
                    str(node.get("quelle") or "").strip(),
                    str(node.get("datum") or "").strip(),
                )
                if name and (name, datum) not in seen:
                    seen.add((name, datum))
                    rows.append((name, datum))
    return rows


def _model_detail(model):
    print(col("b", model.get("name") or model.get("id")) + "  " + col("d", model.get("id", "")))
    print(
        "Anbieter:",
        model.get("anbieter") or "unbekannt",
        "| ID-Status:",
        model.get("id_status") or "unbekannt",
    )
    beleg = model.get("id_beleg") or {}
    if beleg:
        print(col("d", f"  ID-Beleg: {beleg.get('quelle', '?')} ({beleg.get('datum', '?')})"))
    price = model.get("preis") or {}
    line = "Preis: " + vibe_models.price_text(price)
    if price.get("status") != "unbekannt":
        line += f" | Quelle: {price.get('quelle', '?')} | Stand: {price.get('stand', '?')}"
    elif price.get("grund"):
        line += " | Grund: " + str(price.get("grund"))
    print(line)
    print("Fakten:")
    for key, node in (model.get("fakten") or {}).items():
        text = vibe_models.assertion_text(node)
        if vibe_models.is_unknown(node.get("wert") if isinstance(node, dict) else None):
            print(f"  {key}: {text}")
        else:
            print(
                f"  {key}: {text} [{node.get('art', '?')}] Quelle: {node.get('quelle', '?')}, Datum: {node.get('datum', '?')}"
            )
    print("Einschätzungen:")
    for key, node in (model.get("einschaetzungen") or {}).items():
        text = vibe_models.assertion_text(node)
        if vibe_models.is_unknown(node.get("wert") if isinstance(node, dict) else None):
            print(f"  {key}: {text}")
        else:
            print(
                f"  {key}: {text} [{node.get('art', '?')}] Quelle: {node.get('quelle', '?')}, Datum: {node.get('datum', '?')}"
            )
    for key, label in (("staerken", "Stärken"), ("schwaechen", "Schwächen")):
        rows = model.get(key) or []
        print(label + ":")
        if not rows:
            print("  keine Angaben")
        for node in rows:
            print(
                f"  - {vibe_models.assertion_text(node)} [{node.get('art', '?')}] Quelle: {node.get('quelle', '?')}, Datum: {node.get('datum', '?')}"
            )


# ---------- Profile: Modelle pro Rolle umschalten (Standard / kostenlos / mittel / hoch) ----------
# Die Standardprofile beginnen ohne Modellwerte: Jede Rolle fällt dann auf die
# Agent-Einstellungen und schließlich auf das Modell des Vibe-Agenten zurück.
STANDARD_PROFILES = ("default", "free", "mid", "high")
DEFAULT_PROFILES = {
    "aktiv": "default",
    # Rollen sind bewusst leer: vibe kennt keine fest eingebauten Agentennamen.
    # Die Zuordnung erfolgt in der Oberfläche oder in profiles.json.
    "rollen": {},
    "profile": {"default": {}, "free": {}, "mid": {}, "high": {}},
}


def profiles_load(return_snapshot=False):
    get_paths()
    snapshot = vibe_storage.read_snapshot(PROFILES_FILE)
    try:
        d = (
            json.loads(snapshot.text)
            if snapshot.exists
            else json.loads(json.dumps(DEFAULT_PROFILES))
        )
    except Exception:
        d = json.loads(json.dumps(DEFAULT_PROFILES))
    if not isinstance(d, dict):
        d = json.loads(json.dumps(DEFAULT_PROFILES))
    for k, v in DEFAULT_PROFILES.items():
        d.setdefault(k, json.loads(json.dumps(v)))
    if not isinstance(d.get("profile"), dict):
        d["profile"] = {}
    # Standardprofile werden nur ergänzt; nutzerdefinierte Profile bleiben.
    for name in STANDARD_PROFILES:
        d["profile"].setdefault(name, {})
    if d.get("aktiv") not in d["profile"]:
        d["aktiv"] = "default"
    return (d, snapshot) if return_snapshot else d


def profiles_save(d, expected=None):
    get_paths()
    os.makedirs(get_paths().state, exist_ok=True)
    vibe_storage.write_text(
        PROFILES_FILE, json.dumps(d, indent=1, ensure_ascii=False), expected=expected
    )


def profile_backup_dir():
    """Ablage der Sicherungen von profiles.json."""
    return os.path.join(get_paths().state, "profile-backups")


def default_role_models():
    """Rolle → Modell des ersten globalen Agenten mit dieser Rolle.

    Ohne Zuordnung oder ohne Modell bleibt der Wert leer; die Fallback-Kette
    überspringt ihn dann, statt einen Platzhalter zu schreiben.
    """
    result = {}
    for row in agents_all():
        if row.get("scope") != "global":
            continue
        role = row.get("role") or ""
        if not role or role in result:
            continue
        model = row.get("model") or ""
        result[role] = "" if model == "-" else model
    return result


def profile_apply(name):
    d, before = profiles_load(return_snapshot=True)
    if name not in d["profile"]:
        raise ValueError("Unbekanntes Profil: " + name)
    prof, ml, done, skipped = d["profile"][name], models_list(), [], []
    defaults = default_role_models()
    vibe_model = vibe_agent_status().get("model", "")
    resolved = []
    for agent, role in d["rollen"].items():
        # Wirksame Kette: Profilwert → Default-Profil (Agent-Einstellungen) →
        # Modell des Vibe-Agenten. Erst alle Werte prüfen, dann schreiben.
        model = prof.get(role) or defaults.get(role) or vibe_model
        resolved.append((agent, role, model))
        if not model:
            skipped.append(f"{agent}: für Rolle '{role}' ist kein Modell gesetzt")
            continue
        if ml and model not in ml:
            raise ValueError(
                f"Modell '{model}' ist beim aktiven Harness nicht verfügbar. Anbieter zuerst verbinden (opencode: /connect oder 'opencode auth login'; Pi: /login). Nichts wurde geändert."
            )
    for agent, role, model in resolved:
        if not model:
            continue
        try:
            snapshot = agent_snapshot("global", agent)
        except ValueError:
            skipped.append(f"{agent}: Agent nicht gefunden")
            continue
        t = snapshot.text
        m = re.search(r"^model:[ \t]*(\S+)", t, flags=re.M)
        agent_write(
            "global",
            agent,
            t.replace(m.group(1), model) if m else t.replace("\n---", f"\nmodel: {model}\n---", 1),
            expected=snapshot.digest,
        )
        done.append(f"{agent} -> {model}")
    d["aktiv"] = name
    profiles_save(d, expected=before.digest if before.exists else vibe_storage.MISSING)
    return done, skipped


# ---------- Kostenermittlung je Arbeitspaket und Projekt (F12) ----------
# Preise werden in Euro je 1 Mio. Tokens geführt. Unbekannte Preise werden mit
# 0 angesetzt; die Eingabe des Nutzers je Projekt überschreibt systemische
# Werte. Die opencode-Datenbank wird ausschließlich lesend geöffnet.
COSTS_CURRENCY = "EUR"
COSTS_UNIT_TOKENS = 1_000_000
COSTS_MAX_PRICE = 1_000_000.0
PRICE_FIELDS = ("input", "cached_input", "output")


def _zero_tokens():
    return {"input": 0, "cached": 0, "output": 0}


def _add_tokens(target, source):
    for field in ("input", "cached", "output"):
        target[field] += source[field]


def _month_key(epoch):
    """Kalendermonat (YYYY-MM, UTC) einer Sitzung; unlesbare Zeit bleibt leer."""
    try:
        value = int(epoch)
    except (TypeError, ValueError, OverflowError):
        return ""
    if value <= 0:
        return ""
    return time.strftime("%Y-%m", time.gmtime(value))


def _month_bucket():
    """Zähler für einen Monat: Tokens, Kosten, Sitzungen."""
    return {"tokens": _zero_tokens(), "cost": 0.0, "sessions": 0}


def _add_month(target, month, tokens, cost=0.0, sessions=0):
    """Fügt einem Monatszähler Tokens, Kosten und Sitzungen hinzu."""
    bucket = target.setdefault(month, _month_bucket())
    _add_tokens(bucket["tokens"], tokens)
    bucket["cost"] += cost
    bucket["sessions"] += sessions


def _month_rows(months):
    """Monatsliste, neueste zuerst (additiv zu den bestehenden Feldern)."""
    return [
        dict(month=month, **_month_view(months[month])) for month in sorted(months, reverse=True)
    ]


def _month_view(bucket):
    """Kopie eines Monatszählers ohne interne Referenzen."""
    return {
        "tokens": dict(bucket["tokens"]),
        "cost": bucket["cost"],
        "sessions": bucket["sessions"],
    }


def _int_tokens(value):
    """Nichtnegative Ganzzahl; kaputte Werte zählen als 0."""
    try:
        number = int(value)
    except (TypeError, ValueError):
        return 0
    return number if number > 0 else 0


def package_catalog(name):
    """Bekannte Paket-IDs mit Kurztitel aus dem Ticketspeicher.

    Grundlage ist der Ticketspeicher (``.vibe/tickets.json``); die erste
    Fundstelle gewinnt.
    """
    root = project_map().get(name)
    if not root:
        return {}
    found = {}
    for record in vibe_tickets.load(root):
        pid = record.get("id")
        if pid:
            found.setdefault(pid, (record.get("title") or "")[:80])
    return found


def package_ids(name):
    return set(package_catalog(name))


def package_for_title(title, ids):
    """Ordnet einen Sitzungstitel dem genannten Paket zu.

    Es zählt die früheste Fundstelle einer bekannten Paket-ID als eigenes
    Wort; bei gleicher Stelle gewinnt die längere ID (F12 vor F1).
    """
    text = title or ""
    best = None
    for pid in ids:
        if not pid:
            continue
        match = re.search(r"(?<![A-Za-z0-9_-])" + re.escape(pid) + r"(?![A-Za-z0-9_-])", text)
        if not match:
            continue
        key = (match.start(), -len(pid))
        if best is None or key < best[0]:
            best = (key, pid)
    return best[1] if best else ""


def _normalize_price(price):
    """Prüft einen Preis (Euro je 1 Mio. Tokens) und liefert ihn als Zahlen."""
    if not isinstance(price, dict):
        raise ValueError("Preis muss ein Objekt mit input, cached_input und output sein")
    extra = set(price) - set(PRICE_FIELDS)
    if extra:
        raise ValueError("Unbekannte Preisfelder: " + ", ".join(sorted(map(str, extra))))
    out = {}
    for field in PRICE_FIELDS:
        if field not in price:
            raise ValueError("Preis unvollständig: " + field + " fehlt")
        value = price[field]
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise ValueError("Preis für " + field + " muss eine Zahl sein")
        number = float(value)
        if not math.isfinite(number) or number < 0:
            raise ValueError("Preis für " + field + " muss eine nichtnegative Zahl sein")
        if number > COSTS_MAX_PRICE:
            raise ValueError("Preis für " + field + " ist unrealistisch hoch")
        out[field] = number
    return out


def _costs_data():
    """Nutzerpreise lesen; liefert (Daten, Snapshot) ohne still zu reparieren."""
    get_paths()
    snapshot = vibe_storage.read_snapshot(COSTS_FILE)
    if not snapshot.exists:
        return {"version": 1, "projects": {}}, snapshot
    try:
        data = json.loads(snapshot.text)
    except ValueError:
        raise ValueError("Preisdatei ist nicht lesbar (kein gültiges JSON): " + COSTS_FILE)
    if not isinstance(data, dict) or not isinstance(data.get("projects", {}), dict):
        raise ValueError("Preisdatei hat ein unbekanntes Format: " + COSTS_FILE)
    data.setdefault("version", 1)
    data.setdefault("projects", {})
    return data, snapshot


def _project_prices_from(data, name):
    entry = data["projects"].get(name)
    if not isinstance(entry, dict):
        return {}
    models = entry.get("models")
    if not isinstance(models, dict):
        return {}
    out = {}
    for model, price in models.items():
        try:
            out[str(model)] = _normalize_price(price)
        except ValueError:
            continue
    return out


def project_prices(name):
    data, _ = _costs_data()
    return _project_prices_from(data, name)


def _known_project(name):
    path = project_map().get(name)
    if not path:
        raise ValueError("Unbekanntes Projekt: " + str(name))
    return path


def _normalize_prices(prices):
    """Validiert eine Preis-Map und liefert ``Modell-ID → Preis oder None``.

    ``None`` entfernt die Nutzereingabe. Ungültige Eingaben lösen ``ValueError``
    aus und schreiben nichts; die Meldungen sind Teil des API-Vertrags.
    """
    if not isinstance(prices, dict):
        raise ValueError("prices muss ein Objekt sein")
    normalized = {}
    for model, price in prices.items():
        model = str(model).strip()
        if not model:
            raise ValueError("Modellname fehlt")
        if len(model) > 200 or any(char in model for char in "\r\n\t"):
            raise ValueError("Modellname ist ungültig: " + model[:60])
        normalized[model] = None if price is None else _normalize_price(price)
    return normalized


def costs_set_prices(name, prices, expected=None):
    """Speichert Nutzerpreise für genau ein Projekt.

    ``prices`` bildet Modell-ID auf ``{input, cached_input, output}`` ab. Ein
    Wert ``None`` entfernt die Nutzereingabe, sodass wieder der systemische
    Preis gilt. Ungültige Eingaben ändern die Datei nicht.
    """
    get_paths()
    _known_project(name)
    normalized = _normalize_prices(prices)
    data, snapshot = _costs_data()
    entry = data["projects"].get(name)
    if not isinstance(entry, dict):
        entry = {"models": {}}
    models = entry.get("models")
    if not isinstance(models, dict):
        models = {}
    for model, price in normalized.items():
        if price is None:
            models.pop(model, None)
        else:
            models[model] = price
    entry["models"] = models
    if models:
        data["projects"][name] = entry
    else:
        data["projects"].pop(name, None)
    if expected is None:
        expected = snapshot.digest if snapshot.exists else vibe_storage.MISSING
    os.makedirs(TOOLS, exist_ok=True)
    vibe_storage.write_text(
        COSTS_FILE, json.dumps(data, indent=1, ensure_ascii=False) + "\n", expected=expected
    )
    return project_prices(name)


def costs_set_global_prices(prices):
    """Speichert persönliche globale Modellpreise im Zustandsordner.

    ``prices`` bildet Modell-ID auf ``{input, cached_input, output}`` ab; ein
    ``None``-Wert entfernt den Eintrag. Ungültige Eingaben lösen
    ``ValueError`` aus und schreiben nichts. Liefert ``global_prices()``.
    """
    get_paths()
    normalized = _normalize_prices(prices)
    kept = {model: price for model, price in normalized.items() if price is not None}
    vibe_storage.write_text(
        GLOBAL_PRICES_FILE, json.dumps(kept, indent=1, ensure_ascii=False, sort_keys=True) + "\n"
    )
    return global_prices()


def global_prices():
    """Globale Nutzerpreise: Modell → ``{input, cached_input, output}``.

    Fehlende Datei ist das leere Objekt. Rangfolge bei der Berechnung:
    Projektpreise > globale Nutzerpreise > Katalog.
    """
    get_paths()
    snapshot = vibe_storage.read_snapshot(GLOBAL_PRICES_FILE)
    if not snapshot.exists:
        return {}
    try:
        data = json.loads(snapshot.text)
    except ValueError:
        raise ValueError(
            "Globale Preise sind nicht lesbar (kein gültiges JSON): " + GLOBAL_PRICES_FILE
        )
    if not isinstance(data, dict):
        raise ValueError("Globale Preise haben ein unbekanntes Format: " + GLOBAL_PRICES_FILE)
    out = {}
    for model, price in data.items():
        try:
            out[str(model)] = _normalize_price(price)
        except ValueError:
            continue
    return out


def _global_user_prices(name):
    """Nutzerpreise mit globalen Preisen: Projekt überlagert global."""
    merged = global_prices()
    merged.update(project_prices(name))
    return merged


def _system_prices():
    """Optionale systemische Preise in Euro aus ``_toolchain/prices.json``.

    Eine andere Währung wird nicht als Euro ausgegeben; solche Einträge gelten
    als unbekannt. Ungültige Einzelpreise werden übersprungen.
    """
    get_paths()
    try:
        with open(PRICES_FILE, encoding="utf-8") as handle:
            data = json.load(handle)
    except (OSError, ValueError):
        return {}
    if not isinstance(data, dict):
        return {}
    currency = str(data.get("waehrung") or "").strip().upper()
    if currency and currency != COSTS_CURRENCY:
        return {}
    models = data.get("modelle")
    if not isinstance(models, dict):
        return {}
    out = {}
    for model, price in models.items():
        try:
            out[str(model)] = _normalize_price(price)
        except ValueError:
            continue
    return out


def _price_for(model, user_prices, system_prices, catalog):
    """Preis und Herkunft: Nutzer vor systemisch vor kostenlos vor unbekannt."""
    if model in user_prices:
        return dict(user_prices[model]), "user"
    if model in system_prices:
        return dict(system_prices[model]), "system"
    info = catalog.get(model)
    if vibe_models.is_free(info):
        return {"input": 0.0, "cached_input": 0.0, "output": 0.0}, "kostenlos"
    return {"input": 0.0, "cached_input": 0.0, "output": 0.0}, "unbekannt"


def _cost_of(tokens, price):
    """Euro-Kosten; gecachte Eingabe wird zum Cachepreis gerechnet."""
    uncached = max(tokens["input"] - tokens["cached"], 0)
    return (
        uncached / COSTS_UNIT_TOKENS * price["input"]
        + tokens["cached"] / COSTS_UNIT_TOKENS * price["cached_input"]
        + tokens["output"] / COSTS_UNIT_TOKENS * price["output"]
    )


def _session_month(usage, costs, session_id):
    """Monat einer Session: gespeicherter Monat, sonst Flush-Zeitpunkt."""
    month = usage.get("month") if isinstance(usage, dict) else None
    if isinstance(month, str) and re.fullmatch(r"\d{4}-\d{2}", month):
        return month
    months = costs.get("months") if isinstance(costs, dict) else None
    if isinstance(months, dict):
        fallback = months.get(session_id)
        if isinstance(fallback, str) and re.fullmatch(r"\d{4}-\d{2}", fallback):
            return fallback
    return ""


def _project_stats(name, tickets, user_prices, system_prices, catalog):
    """Paket- und Modellstatistik aus den persistierten Paketkosten (GH-99).

    Die opencode-Datenbank ist keine Quelle der Übersicht mehr; sie wird nur
    beim Spülen gelesen. Ein Paket erscheint, sobald es gespeicherten Verbrauch
    besitzt. Monatsbuckets kommen aus dem gespeicherten Session-Monat, sonst
    aus dem beim Spülen festgehaltenen Rückfallmonat.
    """
    packages = {}
    for record in tickets:
        pid = str(record.get("id") or "")
        if not pid:
            continue
        costs = vibe_tickets.usage_of(record)
        sessions = costs.get("sessions") if isinstance(costs, dict) else {}
        if not isinstance(sessions, dict) or not sessions:
            continue
        package = packages.setdefault(
            pid,
            {
                "id": pid,
                "title": str(record.get("title") or ""),
                "sessions": 0,
                "models": {},
                "tokens": _zero_tokens(),
                "cost": 0.0,
                "_months": {},
                "_month_sessions": {},
            },
        )
        for session_id, usage in sessions.items():
            if not isinstance(usage, dict):
                continue
            package["sessions"] += 1
            month = _session_month(usage, costs, session_id)
            if month:
                package["_month_sessions"][month] = package["_month_sessions"].get(month, 0) + 1
            models = usage.get("models")
            if not isinstance(models, dict):
                continue
            for model, entry in models.items():
                if not isinstance(entry, dict):
                    continue
                agent = str(entry.get("agent") or "")
                tokens = {
                    "input": _int_tokens(entry.get("input")),
                    "cached": _int_tokens(entry.get("cached_input")),
                    "output": _int_tokens(entry.get("output")),
                }
                model_entry = package["models"].setdefault(
                    (agent, model),
                    {
                        "agent": agent,
                        "model": model,
                        "tokens": _zero_tokens(),
                        "cost": 0.0,
                        "_by_month": {},
                    },
                )
                _add_tokens(model_entry["tokens"], tokens)
                if month:
                    _add_month(model_entry["_by_month"], month, tokens)
    total = {
        "tokens": _zero_tokens(),
        "cost": 0.0,
        "sessions": sum(p["sessions"] for p in packages.values()),
    }
    total_months = {}
    models = {}
    for package in packages.values():
        for key in sorted(package["models"]):
            entry = package["models"][key]
            price, source = _price_for(entry["model"], user_prices, system_prices, catalog)
            entry["price"] = price
            entry["price_source"] = source
            entry["cost"] = _cost_of(entry["tokens"], price)
            for month, bucket in entry.pop("_by_month", {}).items():
                tokens = bucket["tokens"]
                month_cost = _cost_of(tokens, price)
                _add_month(package["_months"], month, tokens, month_cost)
                _add_month(total_months, month, tokens, month_cost)
            _add_tokens(package["tokens"], entry["tokens"])
            package["cost"] += entry["cost"]
            aggregated = models.setdefault(
                entry["model"],
                {
                    "model": entry["model"],
                    "agents": [],
                    "tokens": _zero_tokens(),
                    "cost": 0.0,
                    "price": price,
                    "price_source": source,
                },
            )
            if entry["agent"] not in aggregated["agents"]:
                aggregated["agents"].append(entry["agent"])
            _add_tokens(aggregated["tokens"], entry["tokens"])
            aggregated["cost"] += entry["cost"]
        for month, count in package.pop("_month_sessions").items():
            _add_month(package["_months"], month, _zero_tokens(), 0.0, count)
            _add_month(total_months, month, _zero_tokens(), 0.0, count)
        _add_tokens(total["tokens"], package["tokens"])
        total["cost"] += package["cost"]
        package["months"] = {
            month: _month_view(bucket) for month, bucket in package.pop("_months").items()
        }
        monthly = _month_rows(package["months"])
        package["monthly"] = monthly
        package["month"] = monthly[0]["month"] if monthly else ""
        package["models"] = [package["models"][key] for key in sorted(package["models"])]
    ordered = [
        packages[pid] for pid in sorted(packages, key=lambda pid: (pid == "", _natural_key(pid)))
    ]
    return {
        "packages": ordered,
        "total": total,
        "models": [models[key] for key in sorted(models)],
        "monthly": _month_rows(total_months),
    }


def _natural_key(value):
    return [
        int(part) if part.isdigit() else part.lower() for part in re.split(r"(\d+)", value or "")
    ]


def costs_project(name):
    """Kostenübersicht eines Projekts aus den persistierten Paketkosten."""
    path = _known_project(name)
    tickets = vibe_tickets.load(path)
    stats = _project_stats(
        name, tickets, _global_user_prices(name), _system_prices(), models_info_map()
    )
    return {
        "available": True,
        "message": "",
        "db": "",
        "currency": COSTS_CURRENCY,
        "unit": "1M",
        "project": name,
        "sessions": stats["total"]["sessions"],
        "packages": stats["packages"],
        "total": stats["total"],
        "models": stats["models"],
        "monthly": stats["monthly"],
        "user_prices": project_prices(name),
        "global_prices": global_prices(),
    }


def costs_overview():
    """Kostenübersicht aller Projekte aus den persistierten Paketkosten."""
    projects = {name: path for name, path in project_map().items()}
    system_prices = _system_prices()
    catalog = models_info_map()
    rows = []
    total = {"tokens": _zero_tokens(), "cost": 0.0, "sessions": 0}
    monthly = {}
    for name in sorted(projects):
        try:
            tickets = vibe_tickets.load(projects[name])
        except (OSError, ValueError):
            tickets = []
        stats = _project_stats(name, tickets, _global_user_prices(name), system_prices, catalog)
        row = {
            "name": name,
            "packages": len(stats["packages"]),
            "sessions": stats["total"]["sessions"],
            "tokens": stats["total"]["tokens"],
            "cost": stats["total"]["cost"],
            "monthly": stats["monthly"],
        }
        rows.append(row)
        for entry in stats["monthly"]:
            _add_month(monthly, entry["month"], entry["tokens"], entry["cost"], entry["sessions"])
        _add_tokens(total["tokens"], row["tokens"])
        total["cost"] += row["cost"]
        total["sessions"] += row["sessions"]
    return {
        "available": True,
        "message": "",
        "db": "",
        "currency": COSTS_CURRENCY,
        "unit": "1M",
        "projects": rows,
        "total": total,
        "monthly": _month_rows(monthly),
        "global_prices": global_prices(),
    }


def _num(value):
    return f"{int(value):,}".replace(",", ".")


def _euro(value):
    return f"{value:,.4f}".replace(",", "X").replace(".", ",").replace("X", ".") + " €"


# ---------- Emulator, Server, Dashboard, Doctor ----------


def server_health():
    """Nur ein gesunder opencode-Server zählt; ein fremder 200er nicht.

    opencode antwortet auf ``/global/health`` mit einem JSON-Objekt, das
    ``healthy: true`` und eine Version enthält. Ein beliebiger Webserver auf
    demselben Port darf nicht als laufender opencode-Server gelten.
    """
    get_paths()
    argv = ["curl", "-sf", "--max-time", "2"]
    try:
        with open(opencode_password_path(), encoding="utf-8") as handle:
            password = handle.read().strip()
    except OSError:
        password = ""
    if password:
        # Der lokale opencode-Server ist seit F19 mit Basic-Auth geschützt.
        # Ohne Anmeldung würde der Gesundheitscheck fälschlich "aus" melden.
        argv.extend(["-u", "opencode:" + password])
    # opencode v2 antwortet auf /api/info mit Version und Prozessdaten; der
    # frühere Endpunkt /global/health wird nur noch ohne Kennwort als
    # Rückfall für ältere Installationen geprüft.
    endpoints = [(OC_URL + "/api/info", True)]
    if not password:
        endpoints.append((OC_URL + "/global/health", False))
    for url, modern in endpoints:
        rc, out = run(argv + [url])
        if rc != 0:
            continue
        try:
            data = json.loads(out)
        except ValueError:
            continue
        if not isinstance(data, dict):
            continue
        version = data.get("version")
        if not isinstance(version, str) or not version.strip():
            continue
        if modern or data.get("healthy") is True:
            return out
    return None


def server_session():
    return profile_session("vibe-server")


def opencode_password_path():
    get_paths()
    return os.path.join(LOGS, "opencode.password")


def ensure_opencode_password():
    """Legt das Kennwort des lokalen opencode-Servers an oder liest es.

    Das Kennwort bleibt in der Laufzeit; es wird nie als Argument übergeben.
    Der Serverprozess liest es beim Start über eine Datei-Referenz. Auf
    FUSE/NTFS sind Unix-Rechte nicht garantiert; die Datei wird trotzdem mit
    restriktiven Rechten angelegt, soweit das Dateisystem sie trägt.
    """
    get_paths()
    path = opencode_password_path()
    try:
        with open(path, encoding="utf-8") as handle:
            existing = handle.read().strip()
    except OSError:
        existing = ""
    if existing:
        return path
    value = secrets.token_urlsafe(24)
    try:
        os.makedirs(LOGS, exist_ok=True)
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(value + "\n")
    except OSError as error:
        sys.exit("opencode-Kennwort konnte nicht angelegt werden: " + str(error))
    return path


# ---------- Schrankeneinstellungen des Läufers (AP10) ----------
# Die Schranken sind global in <Zustand>/gates.json abgelegt und können je
# Projekt in .vibe/project.env optional abweichen (Priorität: Projekt >
# global > Voreinstellung). Sie steuern Reparaturrunden, Assistenzrunden,
# Wiederholungen, das Durchgangslimit und die Rückfrage an blockierten Paketen.
GATES_USAGE = (
    "Aufruf: vibe gates [--project <projekt>] [status] "
    "[<schranke> <wert>]  Schranken: " + ", ".join(vibe_gates.DEFAULTS)
    if vibe_gates
    else "Aufruf: vibe gates — vibe_gates.py fehlt in der Installation"
)


def _gates_show(project_name=None):
    """Zeigt die wirksamen Schranken samt Herkunft (AP10)."""
    if vibe_gates is None:
        sys.exit("vibe_gates.py fehlt in der Installation; " "bitte Setup --update ausführen.")
    project_dir = None
    if project_name is not None:
        project_dir = ppath(project_name)
    else:
        project_name, project_dir = project_for_cwd()
    result = vibe_gates.effective(get_paths().state, project_dir)
    where = f" (Projekt: {project_name})" if project_name else ""
    print(col("b", "Wirksame Schranken des Läufers" + where + ":"))
    for key, entry in result["gates"].items():
        print(f"  {key:<14}{str(entry['value']):<6}{entry['origin']}")
    for message in result["problems"]:
        print(col("y", "Hinweis: " + message))


def ui_session():
    return profile_session("vibe-ui")


UI_PASSWORD_USAGE = "Aufruf: vibe ui password [set [--stdin]|clear|status]"


# ---------- Rückfragen (F16) ----------
ASK_DEFAULT_TIMEOUT = 90.0
ASK_AUTONOMOUS_HINT = (
    "Der Nutzer ist nicht erreichbar. Entscheide selbst und "
    "dokumentiere die Entscheidung in deinem Abschlussbericht."
)


# ---------- Menü ----------


def conf_extra():
    get_paths()
    try:
        with open(CONF, encoding="utf-8") as f:
            return [str(x) for x in json.load(f).get("roots", [])]
    except Exception:
        return []


def _real(path):
    """Vergleichspfad für Verzeichnisse; Symlink-Aliase gelten als gleich."""
    return os.path.realpath(os.path.abspath(os.path.expanduser(path)))


def roots():
    get_paths()
    out = [VIBE]
    seen = {_real(VIBE)}
    for r in conf_extra():
        p = os.path.abspath(os.path.expanduser(r))
        real = _real(p)
        if real in seen or not os.path.isdir(p):
            continue
        seen.add(real)
        out.append(p)
    return out


def _project_rank(path, name):
    """Bevorzugt den echten Projektpfad gegenüber einem Symlink-Alias."""
    return (os.path.islink(path), os.path.basename(os.path.realpath(path)) != name)


def _project_candidates(root):
    try:
        names = sorted(os.listdir(root))
    except OSError:
        return
    for n in names:
        if n.startswith(("_", ".")):
            continue
        p = os.path.join(root, n)
        try:
            if not os.path.isdir(p):
                continue
            if not (
                os.path.exists(os.path.join(p, ".git")) or os.path.isdir(os.path.join(p, ".vibe"))
            ):
                continue
            real = os.path.realpath(p)
        except OSError:
            continue
        yield n, p, real


def _project_key(name, root, taken):
    """Macht gleiche Projektnamen aus mehreren Wurzeln eindeutig und stabil."""
    if name not in taken:
        return name
    base = os.path.basename(os.path.normpath(root)) or "root"
    key = f"{name}@{base}"
    counter = 2
    while key in taken:
        key = f"{name}@{base}-{counter}"
        counter += 1
    return key


def project_map():
    if _pm.get("t", 0) > time.time() - 2:
        return _pm["m"]
    found = {}
    for root in roots():
        for name, path, real in _project_candidates(root):
            current = found.get(real)
            if current is None or _project_rank(path, name) < _project_rank(current[0], current[1]):
                found[real] = (path, name, root)
    m = {}
    for real in sorted(found, key=lambda item: (found[item][1], found[item][2], item)):
        path, name, root = found[real]
        m[_project_key(name, root, m)] = path
    _pm["t"], _pm["m"] = time.time(), m
    return m


def projects():
    return list(project_map())


def ppath(name):
    p = project_map().get(name)
    if not p:
        sys.exit(f"Projekt '{name}' nicht gefunden. Entwicklungsordner: {', '.join(roots())}")
    return p


def penv(name):
    return vibe_storage.read_env_file(os.path.join(ppath(name), ".vibe", "project.env"))


def ptype(name):
    p = ppath(name)
    t = penv(name).get("TYPE")
    if t:
        return t
    return type_from_markers(p)


def type_from_markers(project):
    """Erkennt den Projekttyp anhand von Datei-Markern im Projektordner."""
    for f, ty in TYPE_MARKERS:
        if os.path.exists(os.path.join(project, f)):
            return ty
    return "generic"


def project_for_cwd():
    """Name und Pfad des Projekts, in dem der Aufruf läuft (oder None, None).

    Ein Projekt gilt als gefunden, wenn der aktuelle Ordner der registrierte
    Projektpfad ist oder darin liegt. So zeigt `vibe gates status` im
    Projektordner automatisch dessen abweichende Werte.
    """
    cwd = os.path.realpath(os.getcwd())
    for name, path in project_map().items():
        real = os.path.realpath(path)
        if cwd == real or cwd.startswith(real + os.sep):
            return name, real
    return None, None


def set_env_values(name, values, quote=True):
    """Ersetzt oder ergänzt Schlüssel in .vibe/project.env und erhält alle anderen Zeilen.

    ``quote=False`` schreibt die Werte ohne Anführungszeichen (AP10-Schranken:
    reine Zahlen und ``ask``/``off`` brauchen keine Quotierung und der
    Abnahmetest verlangt die Zeilenform ``SCHLUESSEL=WERT``).
    """
    fp = os.path.join(ppath(name), ".vibe", "project.env")
    snapshot = vibe_storage.read_snapshot(fp)
    if not snapshot.exists:
        raise ValueError("Nicht für vibe vorbereitet: " + fp)
    text = snapshot.text
    newline = "\r\n" if "\r\n" in text else "\n"
    lines = text.splitlines(True)
    for key, value in values.items():
        if not re.fullmatch(r"[A-Z_]+", key):
            raise ValueError("Ungültiger Einstellungsschlüssel: " + key)
        if value is None:
            # AP10: Ein leerer Projektwert entfernt die Zeile vollständig,
            # damit die Schranke wieder als „nicht gesetzt“ gilt.
            pattern = re.compile(r"^\s*" + re.escape(key) + r"\s*=")
            lines = [line for line in lines if not pattern.match(line)]
            continue
        text_value = str(value)
        if any(c in text_value for c in ("\x00", "\n", "\r")):
            raise ValueError("Einstellung enthält unerlaubte Steuerzeichen: " + key)
        if quote:
            line = f'{key}="{text_value}"' if text_value else f'{key}=""'
        else:
            line = f"{key}={text_value}"
        pattern = re.compile(r"^\s*" + re.escape(key) + r"\s*=")
        replaced = False
        target = None
        for i, current in enumerate(lines):
            if pattern.match(current):
                target = i
        if target is not None:
            current = lines[target]
            ending = (
                "\r\n" if current.endswith("\r\n") else ("\n" if current.endswith("\n") else "")
            )
            lines[target] = line + ending
            replaced = True
        if not replaced:
            if lines and not lines[-1].endswith(("\n", "\r")):
                lines[-1] += newline
            lines.append(line + newline)
    _write_text_atomic(fp, "".join(lines), expected=snapshot.digest)


def _edit_grants_write(text):
    """True, wenn das Frontmatter Schreiben erlaubt (keine edit-Regel = Standard allow)."""
    try:
        _m, _fm, _body, lines = _frontmatter_parts(text)
    except ValueError:
        return False
    v2 = next(
        (section for section in _front_sections(lines) if section["key"] == "permissions"), None
    )
    if v2 is not None and not v2["inline"]:
        edit = [rule for rule in (_v2_rules(lines) or []) if rule.get("action") == "edit"]
        if not edit:
            return True
        return any(rule.get("effect") == "allow" for rule in edit)
    for i, line in enumerate(lines):
        inline = re.match(r"^permission:[ \t]*(.*)$", line)
        if inline and inline.group(1).strip():
            value = re.search(r"\bedit\s*:\s*[\"']?([A-Za-z]+)", inline.group(1))
            return value is None or value.group(1) != "deny"
        hit = re.match(r"^  edit:[ \t]*(.*)$", line)
        if not hit:
            continue
        value = hit.group(1).strip()
        if value:
            return value != "deny"
        for follow in lines[i + 1 :]:
            if follow and not follow.startswith((" ", "\t")):
                break
            if re.match(r"^ {0,2}\S", follow):
                break
            sub = re.match(r'^ {4}"?[^"]*"?[ \t]*:[ \t]*(\S+)\s*$', follow)
            if sub and sub.group(1) != "deny":
                return True
        return False
    return True


def _edit_rules(write_dirs):
    """edit-Regeln mit breiter Deny-Regel zuerst, dann je Verzeichnis allow."""
    rules = [("edit", "*", "deny")]
    for directory in write_dirs or []:
        rules.append(("edit", directory, "allow"))
        rules.append(("edit", directory + "/**", "allow"))
    return rules


def _permission_rules(perm="lesen", write_dirs=None):
    """Geordnete v2-Regeln einer Vorlage; 'voll' ggf. verzeichnisbeschränkt."""
    if perm not in PERMS:
        perm = "lesen"
    rules = [tuple(rule) for rule in PERMS[perm]]
    if perm == "voll" and write_dirs is not None:
        edit = _edit_rules(write_dirs)
        index = next((i for i, rule in enumerate(rules) if rule[0] == "edit"), len(rules))
        rules[index : index + 1] = edit
    return rules


def _rewrite_edit_block(text, write_dirs):
    """Ersetzt im Frontmatter nur die edit-Regeln und erhält alle anderen Zeilen."""
    m, fm, _body, lines = _frontmatter_parts(text)
    sep = "\r\n" if "\r\n" in fm else "\n"
    v2 = next(
        (section for section in _front_sections(lines) if section["key"] == "permissions"), None
    )
    if v2 is not None:
        if v2["inline"]:
            raise ValueError(
                "permissions: wird nur in Blockform unterstützt; Inline-Rechte werden nicht verändert."
            )
        rules = [rule for rule in (_v2_rules(lines) or []) if rule.get("action") != "edit"]
        rules += _edit_rules(write_dirs)
        lines[v2["start"] : v2["end"]] = ["permissions:"] + _rules_lines(rules)
        return text[: m.start(1)] + sep.join(lines) + text[m.end(1) :]
    for line in lines:
        inline = re.match(r"^permission:[ \t]*(.*)$", line)
        if inline and inline.group(1).strip():
            raise ValueError(
                "permission: wird nur in Blockform unterstützt; Inline-Rechte werden nicht verändert."
            )
    p_idx = next((i for i, line in enumerate(lines) if re.match(r"^permission:\s*$", line)), None)
    if p_idx is None:
        # Ohne jeden Rechteblock wird ein neuer v2-Block angelegt (Neuerzeugung ist v2).
        new_fm = sep.join(lines + ["permissions:"] + _rules_lines(_edit_rules(write_dirs)))
        return text[: m.start(1)] + new_fm + text[m.end(1) :]
    block = _v1_edit_lines(write_dirs)
    p_end = p_idx + 1
    while p_end < len(lines) and (lines[p_end].startswith((" ", "\t")) or not lines[p_end].strip()):
        p_end += 1
    while p_end > p_idx + 1 and not lines[p_end - 1].strip():
        p_end -= 1
    e_idx = next((i for i in range(p_idx + 1, p_end) if re.match(r"^  edit:.*$", lines[i])), None)
    if e_idx is None:
        lines[p_idx + 1 : p_idx + 1] = block
    else:
        e_end = e_idx + 1
        while e_end < p_end and (
            lines[e_end].startswith(("   ", "\t")) or not lines[e_end].strip()
        ):
            e_end += 1
        while e_end > e_idx + 1 and not lines[e_end - 1].strip():
            e_end -= 1
        lines[e_idx:e_end] = block
    return text[: m.start(1)] + sep.join(lines) + text[m.end(1) :]


def _rule_lines(action, resource, effect):
    """Eine v2-Regel als drei eingerückte YAML-Zeilen."""
    return [
        "  - action: " + action,
        "    resource: " + json.dumps(resource, ensure_ascii=False),
        "    effect: " + effect,
    ]


def _rules_lines(rules):
    lines = []
    for rule in rules:
        if isinstance(rule, dict):
            action, resource, effect = rule.get("action"), rule.get("resource"), rule.get("effect")
        else:
            action, resource, effect = rule
        lines += _rule_lines(action, resource, effect)
    return lines


def _v1_edit_lines(write_dirs):
    """v1-Zeilen für edit-Rechte (Kompatibilität für v1-Bestandsblöcke)."""
    if not write_dirs:
        return ["  edit: deny"]
    lines = ["  edit:"]
    for d in write_dirs:
        lines.append(f"    {json.dumps(d, ensure_ascii=False)}: allow")
        lines.append(f'    {json.dumps(d + "/**", ensure_ascii=False)}: allow')
    lines.append('    "*": deny')
    return lines


def permission_block(perm="lesen", write_dirs=None):
    """v2-Regelblock als Zeichenkette (ohne die Kopfzeile ``permissions:``)."""
    return "\n".join(_rules_lines(_permission_rules(perm, write_dirs)))


def write_dirs(name):
    """Erlaubte Schreibverzeichnisse des Projekts; ohne Datei gelten die Standards."""
    import vibe_sandbox

    return vibe_sandbox.project_write_dirs(ppath(name))


def _adopt_checked_out_project(project, name):
    """Bringt die vibe-Einstellungen des Projekts auf den lokalen Stand."""
    get_paths()
    notes = []
    typ = _detect_project_type(project)
    if typ not in types():
        typ = "generic"
    created = copy_tree(os.path.join(TPL, "common"), project, name) + copy_tree(
        os.path.join(TPL, typ), project, name
    )
    if created:
        notes.append("Fehlende Vorlagedateien ergänzt: " + ", ".join(created))
    gitignore = ensure_gitignore(project)
    if gitignore:
        notes.append(
            ".gitignore "
            + ("angelegt" if gitignore == "created" else "ergänzt")
            + ": .vibe/ wird nicht versioniert"
        )
    if _test_agent_created(created):
        notes.append("Unabhängiger Test-Agent ergänzt (" + TEST_AGENT_REL + ")")
    try:
        env_note = _adopt_project_env(project, name, typ)
        notes.append(env_note)
        agents_note = _remap_project_agents(name, project)
        if agents_note:
            notes.append(agents_note)
    except (OSError, vibe_storage.StorageError) as error:
        raise ValueError(
            "Lokale Einstellungen konnten nicht übernommen werden: " + str(error)
        ) from None
    return notes


def _adopt_project_env(project, name, typ):
    """Vereinheitlicht .vibe/project.env auf die lokale Vorlage.

    Fehlt die Datei, entsteht sie aus der Vorlage des erkannten Typs
    (kopiert von copy_tree) oder minimal. Existiert sie (mit dem Repository
    mitgeliefert), werden nur abweichende verwaltete Schlüssel auf die
    lokalen Vorlagewerte gesetzt; identische Zeilen bleiben im bisherigen
    Format, sonstige Schlüssel und Kommentare bleiben erhalten.
    """
    get_paths()
    env_path = os.path.join(project, ".vibe", "project.env")
    if not os.path.isfile(env_path):
        os.makedirs(os.path.dirname(env_path), exist_ok=True)
        vibe_storage.write_text(env_path, "TYPE=" + typ + "\n")
        return "Projekteinstellungen angelegt (Typ " + typ + ")"
    template_env = os.path.join(TPL, typ, ".vibe", "project.env")
    values = vibe_storage.read_env_file(template_env) if os.path.isfile(template_env) else {}
    values["TYPE"] = typ
    current = vibe_storage.read_env_file(env_path)
    # Nur verwaltete Schlüssel gewinnen: Mit dem Repository mitgelieferte
    # Werte werden auf den lokalen Vorlagestand gebracht, fremde Schlüssel
    # (z. B. projektspezifische Zusätze) bleiben erhalten.
    diff = {
        key: value
        for key, value in values.items()
        if key in MANAGED_ENV_KEYS and current.get(key) != value
    }
    if diff:
        set_env_values(name, diff)
    return "Projekteinstellungen auf den lokalen Stand gebracht (Typ " + typ + ")"


def _checkout_name(url, name):
    """Prüft einen gegebenen Namen oder leitet ihn aus der Adresse ab."""
    name = str(name or "").strip()
    if name:
        if not NAME_RE.match(name):
            raise ValueError(
                "Projektname: nur a-z, 0-9, _ und -, beginnend mit "
                "Buchstabe oder Ziffer (erhalten: " + repr(name) + ")"
            )
        return name
    raw = str(url).split("?", 1)[0].split("#", 1)[0].rstrip("/")
    part = re.split(r"[/\\:]", raw)[-1]
    part = re.sub(r"\.git$", "", part, flags=re.IGNORECASE)
    part = re.sub(r"[^a-z0-9_-]+", "-", part.lower())
    part = re.sub(r"-{2,}", "-", part).strip("-_")[:64]
    if not NAME_RE.match(part):
        raise ValueError(
            "Aus der Adresse lässt sich kein Projektname ableiten: "
            "Namen angeben (" + vibe_github.mask_url(url) + ")"
        )
    return part


def _remap_project_agents(name, project):
    """Bildet die aktiven Agenten des Projekts auf lokale Agenten ab.

    Agenten, die es lokal nicht gibt, verlieren die Aktivierung und ihre
    Modellüberschreibung; der Vibe-Agent bleibt immer aktiv. Eine unlesbare
    Auswahl bleibt unverändert und wird gemeldet, statt sie still zu
    überschreiben.
    """
    path = os.path.join(project, ".vibe", "agents.json")
    if not os.path.isfile(path):
        return ""
    try:
        config, snapshot = project_agents_load(name)
    except ValueError as error:
        return "Agentenauswahl unlesbar, bleibt unverändert (" + str(error) + ")"
    inventory = project_agent_inventory(name)
    vibe = vibe_agent_name()
    active = [agent for agent in config["aktiv"] if agent in inventory]
    if vibe and vibe not in active:
        active.append(vibe)
    models = {agent: model for agent, model in config["modelle"].items() if agent in inventory}
    removed = sorted(set(config["aktiv"]) - set(active) | set(config["modelle"]) - set(models))
    clean = {
        "version": PROJECT_AGENTS_VERSION,
        "aktiv": sorted(set(active)),
        "modelle": models,
        "opencode": config.get("opencode", {}),
    }
    if clean == config:
        return (
            ""
            if not removed
            else "Aktive Agenten: bereits auf die lokal konfigurierten Agenten begrenzt"
        )
    project_agents_save(
        name, clean, expected=snapshot.digest if snapshot.exists else vibe_storage.MISSING
    )
    return "Aktive Agenten auf die lokal konfigurierten Agenten angepasst" + (
        "; entfernt: " + ", ".join(removed) if removed else ""
    )


def _test_agent_created(created):
    """C5: True, wenn die Vorlage den Test-Agent neu angelegt hat."""
    return TEST_AGENT_REL in created


def col(c, s, stream=None):
    return f"{C[c]}{s}{C['0']}" if (stream or sys.stdout).isatty() else s


def types():
    get_paths()
    return (
        sorted(t for t in os.listdir(TPL) if t != "common" and os.path.isdir(os.path.join(TPL, t)))
        if os.path.isdir(TPL)
        else []
    )


def profile_session(base):
    """Eigene tmux-Sitzung je Profil, damit Dev und Prod parallel laufen."""
    return base if get_paths().profile == "prod" else base + "-" + get_paths().profile
