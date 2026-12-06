"""GitHub-CLI: Parser, Renderer und Handler (GH-184).

Die Schicht kennt weder den CLI-Dispatch noch die übrigen Befehle. Der
Handler liefert einen Exit-Code; nur ``cmd_github`` und ``github_cli``
beenden den Prozess mit ``sys.exit``.
"""

import getpass
import sys
from dataclasses import dataclass

from vibe import vibe_github
from vibe.output import col
from vibe.vibe_cli_usage import USAGE
from vibe.vibe_github import (
    github_branches,
    github_link,
    github_pr,
    github_status,
    github_unlink,
)
from vibe.vibe_issues import github_issues_state, github_issues_sync
from vibe.vibe_projects import ppath


@dataclass
class GithubCommand:
    """Geparster Aufruf von ``vibe github``."""

    project: str
    action: str
    value: str
    state: str
    options: dict


def _join(*parts):
    """Bildet die Zeile, die ``print(*parts)`` erzeugt hätte."""
    return " ".join(str(part) for part in parts)


def render_github_status(name, status):
    """Zeilen des GitHub-Status, exakt wie die frühere ``print``-Ausgabe."""
    state = "verknüpft mit " + status["repo"] if status["repo"] else "nicht verknüpft"
    lines = [col("b", "GitHub für " + name + ": ") + state]
    lines.append(
        _join(
            "Aktiv:",
            "ja" if status["enabled"] else "nein",
            " Label:",
            status["label"],
            " API:",
            status["api"],
        )
    )
    lines.append(
        _join(
            "Branch:",
            status["branch"],
            "Ahead/Behind: %d/%d" % (status["ahead"], status["behind"]),
            "(ungesendete Commits)" if status["unpushed"] else "",
        )
    )
    for remote in status["remotes"]:
        lines.append("Remote " + remote["name"] + ": " + remote["url"])
    auth = status.get("auth") or {}
    lines.append(
        _join(
            "Zugangstoken:",
            (auth.get("source") or "-") + (" (hinterlegt)" if auth.get("set") else "(kein Token)"),
        )
    )
    lines.append(
        _join(
            "Auto-Merge:",
            (
                "ja (Läufer mergt freigegebene Merge-Requests selbst)"
                if status["auto_merge"]
                else "nein (PR-only: Eigentümer mergt und schließt mit 'vibe package close')"
            ),
        )
    )
    lines.append(
        _join(
            "Issues-Sync:",
            (
                "aktiv (Label: "
                + status.get("issues_in_progress_label", "in-progress")
                + ", Ready: "
                + status.get("issues_ready_label", "ready")
                + ")"
                if status.get("issues_enabled")
                else "aus (GITHUB_ISSUES_ENABLED=1)"
            ),
        )
    )
    lines.append("Branchübersicht: vibe github " + name + " branches")
    return lines


def render_github_branches(rows):
    """Zeilen der lokalen Branchübersicht; leere Liste meldet den Alttext."""
    if not rows:
        return ["Keine lokalen Branches."]
    lines = []
    for row in rows:
        mark = "*" if row["current"] else " "
        lines.append(
            f"{mark} {row['name']:24} Ahead/Behind: {row['ahead']}/{row['behind']}  "
            f"{row['last'][:60]}"
        )
    return lines


def parse_github_cli(rest):
    """CLI-Optionen (--confirm, --label/--title/--base/--branch Wert, Position)."""
    options = {"label": None, "title": None, "base": None, "branch": None, "confirm_on": False}
    positional = []
    index = 0
    while index < len(rest):
        token = rest[index]
        if token == "--confirm":
            options["confirm_on"] = True
        elif token in ("--label", "--title", "--base", "--branch"):
            if index + 1 >= len(rest):
                raise ValueError("Option " + token + " erwartet einen Wert")
            options[
                {"--label": "label", "--title": "title", "--base": "base", "--branch": "branch"}[
                    token
                ]
            ] = rest[index + 1]
            index += 1
        else:
            positional.append(token)
        index += 1
    if len(positional) < 1:
        raise ValueError("Projekt fehlt: vibe github <projekt> [aktion]")
    return GithubCommand(
        project=positional[0],
        action=(positional[1] if len(positional) > 1 else "status"),
        value=(positional[2] if len(positional) > 2 else None),
        state=(positional[3] if len(positional) > 3 else None),
        options=options,
    )


def _handle_github_token(name, value, line):
    if value in ("clear", "--clear"):
        vibe_github.delete_project_token(ppath(name))
        line("GitHub-Token für dieses Projekt entfernt")
    elif value in (None, ""):
        if sys.stdin.isatty():
            token = getpass.getpass("GitHub-Token für dieses Projekt (Eingabe bleibt unsichtbar): ")
        else:
            # Nicht-interaktive Nutzung (Skripte/Tests): Eine Zeile
            # aus der Standardeingabe; der Inhalt wird nie echoen.
            token = sys.stdin.readline().rstrip("\r\n")
        vibe_github.save_project_token(ppath(name), token)
        line("GitHub-Token für dieses Projekt gespeichert (verschlüsselt)")
    else:
        raise ValueError(
            "Token nie als Argument angeben. Befehle: "
            '"vibe github <projekt> token" (Eingabe, unsichtbar) '
            'oder "vibe github <projekt> token clear"'
        )
    return 0


def handle_github(command, out):
    """Führt eine GitHub-Aktion aus und liefert 0 (ok) oder 1 (Fehler)."""

    def line(*parts):
        print(*parts, file=out)

    name = command.project
    action = command.action
    value = command.value
    state = command.state
    options = command.options

    if action in (None, "", "status"):
        for text in render_github_status(name, github_status(name)):
            line(text)
        return 0
    if action == "link":
        if not value:
            raise ValueError(
                "URL fehlt: vibe github <projekt> link https://github.com/owner/name.git"
            )
        github_link(name, value)
        line("Verknüpft: " + vibe_github.mask_url(value))
        return 0
    if action == "unlink":
        github_unlink(name)
        line("Verknüpfung gelöst (Remote origin entfernt)")
        return 0
    if action == "branches":
        for text in render_github_branches(github_branches(name)):
            line(text)
        return 0
    if action == "fetch":
        ok, message = vibe_github.fetch(ppath(name))
        line(message)
        return 0 if ok else 1
    if action == "pull":
        ok, message = vibe_github.pull(ppath(name))
        line(message)
        return 0 if ok else 1
    if action == "push":
        ok, message = vibe_github.push(ppath(name), branch=value or "")
        line(message)
        return 0 if ok else 1
    if action == "checkout":  # AP9: bewusster Branch-Wechsel
        if not value:
            raise ValueError("Branch fehlt: vibe github <projekt> checkout <branch>")
        ok, message = vibe_github.checkout_branch(ppath(name), value)
        line(message)
        return 0 if ok else 1
    if action == "test":  # AP9: Verbindungsprüfung für den Nutzer
        view = vibe_github.connection(ppath(name))
        line("Verbindung: " + ("OK" if view["ok"] else "FEHLER"))
        line(str(view["message"] or ""))
        return 0 if view["ok"] else 1
    if action == "token":  # B7/AP9: Token je Projekt (nicht als Argument)
        return _handle_github_token(name, value, line)
    if action == "issues-sync":
        ok, message = github_issues_sync(name)
        line(message)
        return 0 if ok else 1
    if action == "issues-state":
        if value is None or state is None:
            raise ValueError(
                "ID und Zustand fehlen: vibe github <projekt> "
                "issues-state <id> draft|ready|in-progress|open"
            )
        ok, message = github_issues_state(name, value, state)
        line(message)
        return 0 if ok else 1
    if action == "pr":
        result = github_pr(
            name,
            title=options["title"],
            base=options["base"],
            branch=options["branch"],
            confirm=options["confirm_on"],
        )
        line(result["message"])
        return 0
    raise ValueError(
        'Aktion unbekannt: "%s" (status|link|unlink|branches|'
        "fetch|pull|push|checkout|test|"
        "issues-sync|issues-state|token|pr)" % action
    )


def cmd_github(
    name=None,
    action="status",
    value=None,
    label=None,
    title=None,
    base=None,
    branch=None,
    confirm=False,
    out=None,
    state=None,
):
    """CLI-Zugang zu den GitHub-Funktionen (optional, pro Projekt)."""
    if name is None:
        print(USAGE)
        sys.exit(2)
    out = out or sys.stdout
    command = GithubCommand(
        project=name,
        action=action,
        value=value,
        state=state,
        options={
            "label": label,
            "title": title,
            "base": base,
            "branch": branch,
            "confirm_on": confirm,
        },
    )
    try:
        result = handle_github(command, out)
    except ValueError as error:
        sys.exit(str(error))
    except Exception as error:  # GitHubError u. a.: verständlich, ohne Token
        sys.exit(str(error))
    if result == 1:
        sys.exit(1)


def github_cli(rest):
    """CLI-Dispatch: vibe github <projekt> [aktion|optionen]."""
    try:
        command = parse_github_cli(rest)
    except ValueError as error:
        sys.exit(str(error))
    cmd_github(
        command.project,
        command.action,
        command.value,
        label=command.options["label"],
        title=command.options["title"],
        base=command.options["base"],
        branch=command.options["branch"],
        confirm=command.options["confirm_on"],
        state=command.state,
    )
