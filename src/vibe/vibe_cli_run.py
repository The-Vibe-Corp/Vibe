"""Lauf-CLI: Parser, Runner-Innenteil und Renderer (GH-184).

Das Modul startet keinen Lauf. Es prüft die Argumente und liefert die
Bausteine, die ``vibe_cli.cmd_run`` für den tmux-Aufruf und die Ausgabe
verwendet.
"""

import base64
import re
import shlex
from dataclasses import dataclass

from vibe.output import col
from vibe.vibe_tmux import child_exports

RESUME_ID_RE = re.compile(r"[A-Za-z0-9_-]+")
INSTRUCTION_MAX_CHARS = 4000
RUN_USAGE = "vibe run <projekt> [agent] [--keep-changes]"


@dataclass
class RunCommand:
    """Geparster Aufruf von ``vibe run``."""

    name: str
    agent: str
    keep_changes: bool


def parse_run_args(args):
    """``vibe run <projekt> [agent] [--keep-changes]`` ohne Positionsverwechslung.

    Die Option darf vor oder nach dem Agenten stehen. Unbekannte Optionen
    werden abgelehnt, statt als Agentenname zu gelten.
    """
    keep_changes = False
    positional = []
    for arg in args:
        if arg == "--keep-changes":
            if keep_changes:
                raise ValueError("--keep-changes darf nur einmal angegeben werden.")
            keep_changes = True
        elif arg.startswith("-"):
            raise ValueError("Unbekannte Option für vibe run: " + arg)
        else:
            positional.append(arg)
    if not positional:
        raise ValueError("Projektname fehlt: " + RUN_USAGE)
    if len(positional) > 2:
        raise ValueError("Aufruf: " + RUN_USAGE)
    return RunCommand(
        name=positional[0],
        agent=positional[1] if len(positional) > 1 else None,
        keep_changes=keep_changes,
    )


def validate_resume_ids(continue_session, resume_package):
    """Prüft Session- und Paketkennung der Fortsetzung (AP14/AP4)."""
    if continue_session is not None and not RESUME_ID_RE.fullmatch(continue_session):
        raise ValueError("Ungültige Session-Kennung für die Fortsetzung: " + continue_session)
    if resume_package is not None and not RESUME_ID_RE.fullmatch(resume_package):
        raise ValueError("Ungültige Paket-Kennung für die Fortsetzung: " + resume_package)


def validate_instruction(instruction):
    """Prüft und normalisiert die optionale Anschluss-Anweisung.

    ``None`` und reiner Leerraum bedeuten keine Anweisung. Der Text wird
    um Rand-Leerraum bereinigt und darf höchstens 4000 Zeichen lang sein;
    ein ungültiger Wert wirft ``ValueError``.
    """
    if instruction is None:
        return ""
    if not isinstance(instruction, str):
        raise ValueError("Die Anschluss-Anweisung muss ein Text sein.")
    text = instruction.strip()
    if not text:
        return ""
    if len(text) > INSTRUCTION_MAX_CHARS:
        raise ValueError(f"Die Anschluss-Anweisung ist länger als {INSTRUCTION_MAX_CHARS} Zeichen.")
    return text


def runner_inner(
    keep_changes,
    continue_session,
    resume_package,
    resume_worktree,
    resume_branch,
    instruction=None,
):
    """Bildet den Innenteil des Läuferbefehls für ``bash -lc``."""
    keep_export = " export VIBE_KEEP_CHANGES=1;" if keep_changes else ""
    # AP14: Fortsetzung in derselben Session nur als geprüfte Umgebungs-
    # variable übergeben; sie wird im Läufer nie als Kommando ausgewertet.
    continue_export = (
        " export VIBE_CONTINUE_SESSION=" + continue_session + ";" if continue_session else ""
    )
    # AP4 (T-W1): Worktree-Anhang als Resume-Hinweise übergeben. Die Werte
    # stammen aus dem Session-Register und werden im Läufer erneut geprüft;
    # Pfad/Branch werden zusätzlich shell-sicher quotiert, damit Leer- oder
    # Sonderzeichen den Export-Befehl nicht zerreißen. Paket-/Session-Kennung
    # unterliegen bereits der harten Zeichenklasse weiter oben.
    resume_export = ""
    if resume_worktree:
        resume_export += " export VIBE_RESUME_WORKTREE=" + shlex.quote(resume_worktree) + ";"
    if resume_package:
        resume_export += " export VIBE_RESUME_PACKAGE=" + resume_package + ";"
    if resume_branch:
        resume_export += " export VIBE_RESUME_BRANCH=" + shlex.quote(resume_branch) + ";"
    instruction_export = ""
    if instruction:
        encoded = base64.b64encode(instruction.encode("utf-8")).decode("ascii")
        instruction_export = " export VIBE_INSTRUCTION_B64=" + encoded + ";"
    return (
        "if [ -f ~/.bashrc ]; then source ~/.bashrc; fi; "
        + child_exports()
        + keep_export
        + continue_export
        + resume_export
        + instruction_export
        + ' export VIBE_PREFLIGHT_ASSIST=1 VIBE_LOGNAME="$1" VIBE_RUN_ID="$2" '
        + 'VIBE_SESSION="$3" VIBE_MODEL="$7"; bash "$4" "$5" "$6" "$7"'
    )


def render_pending_changes(pending):
    """Meldung, dass ein Neustart vorhandene Änderungen unverändert lässt."""
    return col(
        "y",
        "Lauf startet trotz nicht committeter Änderungen; sie bleiben unverändert:\n" + pending,
    )


def render_pause_requested(name, stream=None):
    """Meldung, dass die Pause den Start eines Arbeitspakets verhindert."""
    return col(
        "y",
        "Pause angefordert: der Lauf startet kein Arbeitspaket. Aufheben: vibe pause "
        + name
        + " off",
        stream,
    )


def render_already_running(name):
    """Meldung für ein Projekt mit laufender Sitzung."""
    return "Läuft bereits. vibe attach " + name


def render_started(run_id, session, agent, model="", warning=""):
    """Meldung nach erfolgreichem Start des Laufs."""
    text = f"Gestartet: Lauf {run_id}, tmux-Sitzung {session}, Agent {agent}"
    if model:
        text += f", Modell {model}"
    lines = [col("g", text)]
    if warning:
        lines.append(col("y", warning))
    return "\n".join(lines)


def render_start_failed(output, stream=None):
    """Meldung, wenn tmux den Lauf nicht starten konnte."""
    return col("r", output, stream)


def render_watch(name):
    """Hinweiszeile zum Anhängen und Logverfolgen."""
    return f"Zuschauen: vibe attach {name} | Log: vibe logs {name}"
