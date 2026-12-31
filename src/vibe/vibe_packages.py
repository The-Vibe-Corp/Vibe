#!/usr/bin/env python3
"""Paketauswahl und Abschlussschranke für den vibe-Paketläufer.

Der Läufer benutzt dieses Modul, damit Auswahl, Vorabprüfung, Bewertung des
Agentenergebnisses und Abschlussbericht versioniert und testbar sind. Die
Datei arbeitet ansonsten ausschließlich lokal: keine Modellaufrufe, keine
Netzverbindung. Seit B16 liefert ``branch-name`` den Branch-Namen eines Pakets
nach den Repository-Regeln. Ausnahme seit AP9: Die Unterbefehle ``github-pull``
(Aktualisierung des Haupt-Branches vor einem Arbeitspaket) und
``github-complete`` (Push und Merge-Request nach dem Abschluss) nutzen die
GitHub-Ebene aus ``vibe_github`` — nur wenn das Projekt dies ausdrücklich
konfiguriert hat (``GITHUB_ENABLED``), sonst überspringen sie bewusst.
Sie schreibt nur den projektlokalen Auswahlstand unter ``.vibe/tmp/``; der
Paketabschluss wird seit GH-48 in den Ticketspeicher ``.vibe/tickets.json``
übernommen. Die Arbeitskopie erhält das aktuelle Ticket als sichtbare Datei
``TICKET-<ID>.json`` und eine Kopie der Arbeitsnotiz ``AGENTS.md``.
"""

import argparse
import json
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

from vibe import vibe_paths, vibe_tickets, vibe_ui_config, vibe_verify_scripts

EXIT_OK = 0
EXIT_NONE = 1
EXIT_USAGE = 2


class VerifyConfigError(ValueError):
    """Prüfkonfiguration ist unvollständig oder nur ein Platzhalter."""


VERIFY_MODES = ("quick", "package", "full")


def _github_module():
    """Lädt die GitHub-Ebene träge (AP9).

    Das Modul liegt im selben Verzeichnis wie dieses Skript. In Teil-
    installationen (Prüfumgebungen, ältere Toolchains) kann ``vibe_github.py``
    fehlen; dann dürfen die übrigen Subkommandos (gate, copy-notes, select)
    nicht beeinträchtigt werden. Die GitHub-Befehle melden das als klar
    benannten Fehlschlag statt das ganze Skript abbrechen zu lassen."""
    try:
        from vibe import vibe_github  # pylint: disable=import-outside-toplevel
    except ImportError as error:
        raise SystemExit(
            "GitHub-Befehl nicht verfügbar: vibe_github.py fehlt in der "
            "Installation (" + str(error) + ")"
        ) from error
    return vibe_github


def _issues_module():
    """Lädt den Issues-Sync träge (B1).

    Wie :func:`_github_module`: In Teilinstallationen darf ``vibe_issues.py``
    fehlen; die übrigen Subkommandos (gate, copy-notes, select) dürfen davon
    nicht beeinträchtigt werden."""
    try:
        from vibe import vibe_issues  # pylint: disable=import-outside-toplevel
    except ImportError as error:
        raise SystemExit(
            "Issues-Sync nicht verfügbar: vibe_issues.py fehlt in der "
            "Installation (" + str(error) + ")"
        ) from error
    return vibe_issues


def _remote_module():
    """Lädt den lokalen Remote-Adaptor träge (GH-161).

    Wie bei den GitHub- und Issues-Ebenen bleiben die übrigen Subkommandos
    unberührt, wenn ``vibe_remote.py`` in einer älteren Installation fehlt;
    nur die Remote-Befehle melden den fehlenden Baustein verständlich."""
    try:
        from vibe import vibe_remote  # pylint: disable=import-outside-toplevel
    except ImportError as error:
        raise SystemExit(
            "Remote-Befehl nicht verfügbar: vibe_remote.py fehlt in der "
            "Installation (" + str(error) + ")"
        ) from error
    return vibe_remote


# F22: Ein blockierter Preflight darf den Nutzer über F16 nach einer
# Entscheidung fragen. Die Assistenz ist nur im Produktpfad ``vibe run``
# aktiv; ein direkter Läuferaufruf und Tests ohne die Variable bleiben beim
# bisherigen sofortigen Abbruch.
ASSIST_OPTIONS = ["Erneut prüfen", "Lauf abbrechen", "Agent behebt die Befunde"]
ASSIST_AGENT_OPTION = 2
ASSIST_DEFAULT_TIMEOUT = 600.0
ASSIST_MAX_ROUNDS = 10
# Im autonomen Modus gibt es keine Rückfrage. Der Preflight beauftragt den
# Agenten deshalb genau einmal mit den Befunden; bleibt der Befund bestehen,
# blockiert der Lauf mit dem letzten Stand.
ASSIST_AUTONOMOUS_REPAIR_ROUNDS = 1
# AP10: Feste Optionen der Schranken-Rückfrage an blockierten Paketen. Die
# Nummerierung ist nullbasiert (wie in vibe_questions.answer): 0 überspringt
# das Paket, 1 bricht den Lauf ab, 2 beauftragt den Agenten; Freitext hat
# Vorrang und wird als Anweisung übergeben.
BARRIER_OPTIONS = [
    "Paket überspringen und Lauf fortsetzen",
    "Lauf abbrechen",
    "Agent behebt die Befunde",
]
BARRIER_SKIP_OPTION = 0
BARRIER_ABORT_OPTION = 1
BARRIER_AGENT_OPTION = 2


def ui_language(language=None, state_dir=None):
    """Bestimmt die UI-Sprache; ohne Konfiguration gilt der UI-Standard."""
    if language in vibe_ui_config.LANGUAGES:
        return language
    try:
        directory = state_dir if state_dir is not None else vibe_paths.current().state
        data = vibe_ui_config.load(directory)
        value = data.get("language") if isinstance(data, dict) else None
        if value in vibe_ui_config.LANGUAGES:
            return value
    except (ValueError, OSError):
        # ConfigError ist ein ValueError; defekte oder unlesbare ui.json
        # fällt auf den UI-Standard zurück. Andere Fehler bleiben sichtbar.
        pass
    return vibe_ui_config.DEFAULT_LANGUAGE


_ui_language = ui_language

# GH-48: Keine Markdown-Marker mehr — Zustand, Priorität und Abhängigkeiten
# sind Felder im Ticketspeicher (.vibe/tickets.json). Die Kennungsform bleibt
# für Branch-Namen und Platzhalter relevant.
ID_PATTERN = re.compile(r"[A-Za-z][A-Za-z0-9_-]*\d+")
# Agentennamen werden wie im Läufer und in der Agentenverwaltung geprüft.
# profiles.json ist Nutzerzustand; ein Name mit Pfadanteilen darf nie in eine
# Dateiprüfung außerhalb der Agentenordner führen.
AGENT_NAME_PATTERN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]*$")
VERDICT_PATTERN = re.compile(r"(?im)^\s*(?:[-*]\s*)?verdict\s*:\s*\**\s*PASS\b")

# Arbeitsnotizen sind Laufzeitstand, kein versionierter Produktinhalt. Seit
# GH-48 ist AGENTS.md die einzige Arbeitsnotiz; die getrennten Ledger
# TICKETS.md/FEEDBACK.md sind entfallen. Die sichtbare Einzeldatei
# TICKET-<ID>.json am Projektstamm zählt ebenso als Laufzeitstand.
WORK_NOTE_FILES = ("AGENTS.md",)
# Projekt-spezifische Regeldatei: Sie ist nicht immer versioniert, soll aber
# wie die Arbeitsnotizen in die Paket-Arbeitskopie übernommen werden (B2).
PROJECT_RULES_FILE = "AGENTS.md"
WORK_COPY_FILES = WORK_NOTE_FILES
# GH-48: Sichtbare Ticketdatei am Projektstamm (Laufzeitstand, nie committet).
TICKET_FILE_RE = re.compile(r"^TICKET-[A-Za-z0-9_.-]+\.json$")
# AP5: .vibe/project.env ist Laufzeitstand wie die Arbeitsnotizen, wird aber
# nur read-only einwegig in die Arbeitskopie transportiert. Die Datei des
# Hauptprojekts bleibt autoritativ; .vibe/_secrets.env wird nie transportiert.
# GH-46: Der AP7-Baseline-Transport ist entfallen; Arbeitskopien beziehen die
# Baseline aus der committeten tests/verify-baseline.json des Branchs (der
# lokale Bootstrap-Vorschlag ist ephemeral und wird nicht dauerhaft transportiert).
PROJECT_ENV_REL = os.path.join(".vibe", "project.env")
TRANSPORTED_PATHS = (PROJECT_ENV_REL,)

QUOTA_PATTERNS = (
    r"\bquota\b",
    r"rate[\s_-]?limit",
    r"insufficient[_\s-]?(?:quota|credits?)",
    r"\b429\b",
    r"too many requests",
    r"out of credits?",
)
AUTH_PATTERNS = (
    r"\b401\b",
    r"\b403\b",
    r"unauthori[sz]ed",
    r"forbidden",
    r"invalid[_\s-]?api[_\s-]?key",
    r"authentication (?:failed|required)",
    r"\binvalid[_\s-]+token\b",
    r"\blogin required\b",
    r"reconnect\s+opencode\s+console\b",
)
NETWORK_PATTERNS = (
    r"\b(?:econnreset|econnrefused|etimedout|eai_again|enotfound|epipe)\b",
    r"network (?:error|unreachable)",
    r"connection (?:reset|refused|closed|timed out)",
    r"temporary failure in name resolution",
    r"\b50[234]\b",
    r"timed? out",
    r"timeout",
)


def read_text(path):
    """Liest eine Datei als Text; bei Lesefehler eine leere Zeichenkette."""
    try:
        return Path(path).read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""


def write_text_atomic(path, text):
    """Schreibt Text über eine temporäre Datei, damit kein Halbstand bleibt."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".tmp")
    temporary.write_text(text, encoding="utf-8")
    os.replace(temporary, path)


def run_git(project, *args):
    """Führt Git im Projektordner aus; Aufrufer werten den Exitcode aus."""
    return subprocess.run(
        ["git", "-C", str(project), *args],
        capture_output=True,
        text=True,
        check=False,  # bewusst: fehlgeschlagene Prüfungen werten die Aufrufer über returncode aus
    )


def is_work_note_path(path):
    """True, wenn ein Git-Statuspfad eine Arbeitsnotiz im Projektstamm ist."""
    value = path.strip().strip('"').replace("\\", "/")
    if " -> " in value:
        value = value.split(" -> ", 1)[1].strip().strip('"')
    # Nur Dateien am Projektstamm; gleichnamige Dateien in Unterordnern sind
    # normale Projektdateien. AGENTS.md ist Arbeitsnotiz (B2); die sichtbare
    # Ticketdatei TICKET-<ID>.json ist Laufzeitstand (GH-48).
    if value in WORK_COPY_FILES:
        return True
    return "/" not in value and bool(TICKET_FILE_RE.match(value))


def dirty_report(project):
    """Git-Status ohne Arbeitsnotizen; andere Änderungen bleiben sichtbar."""
    status = run_git(project, "status", "--porcelain", "--untracked-files=all")
    if status.returncode != 0:
        return ""
    return "\n".join(
        line
        for line in status.stdout.splitlines()
        if not (len(line) > 3 and is_work_note_path(line[3:]))
    )


def _dirty_entries(dirty):
    """(Status, Pfad) je Porcelain-Zeile; Pfade ohne Statuscodes."""
    entries = []
    for line in dirty.splitlines():
        if len(line) < 4:
            continue
        value = line[3:].strip().strip('"').replace("\\", "/")
        if " -> " in value:
            value = value.split(" -> ", 1)[1].strip().strip('"').replace("\\", "/")
        if value:
            entries.append((line[:2], value))
    return entries


def _dirty_finding(dirty, en=False):
    """Formuliert den Befund eines nicht leeren Arbeitsbaums in Klartext."""
    entries = _dirty_entries(dirty)
    paths = [path for _status, path in entries]
    docs = [name for name in ("README.md", "SPEC.md") if name in set(paths)]
    if (
        docs
        and len(docs) == len(paths)
        and all(status == "??" for status, _path in entries)
    ):
        if en:
            if len(docs) == 2:
                return (
                    "Two files generated by the project assistant ("
                    + ", ".join(docs)
                    + ") are not committed yet."
                )
            return (
                "One file generated by the project assistant ("
                + docs[0]
                + ") is not committed yet."
            )
        if len(docs) == 2:
            return (
                "Zwei vom Assistenten erzeugte Dateien ("
                + ", ".join(docs)
                + ") sind noch nicht committet."
            )
        return (
            "Eine vom Assistenten erzeugte Datei ("
            + docs[0]
            + ") ist noch nicht committet."
        )
    listing = "\n".join("  " + path for path in paths)
    if en:
        return "Working tree is not empty. These files are not committed yet:\n" + listing
    return "Arbeitsbaum ist nicht leer. Diese Dateien sind noch nicht committet:\n" + listing


def _file_has_uncommitted_changes(project, name):
    """True, wenn ``name`` im Projekt gestagt oder ungestagt geändert ist."""
    for extra in (("--name-only",), ("--name-only", "--cached")):
        result = run_git(project, "diff", *extra, "--", name)
        if result.returncode == 0 and name in result.stdout.splitlines():
            return True
    return False


def copy_work_notes(project, worktree):
    """Kopiert vorhandene Arbeitsnotizen in die Paket-Arbeitskopie.

    F27: Eine uncommittet geänderte ``AGENTS.md`` gehört dem Nutzer. Sie wird
    weder kopiert noch im Paketbranch committet noch vom Abschluss-Merge
    überschrieben; der Paketbranch arbeitet mit dem committeten Stand (die
    Arbeitskopie entsteht ohnehin aus HEAD). Rückgabe: (copied, skipped).
    """
    project, worktree = Path(project), Path(worktree)
    copied, skipped = [], []
    for name in WORK_COPY_FILES:
        source = project / name
        if not source.is_file():
            continue
        if name == PROJECT_RULES_FILE and _file_has_uncommitted_changes(project, name):
            skipped.append(name)
            continue
        write_text_atomic(worktree / name, read_text(source))
        copied.append(name)
    return copied, skipped


def _exclude_rel_paths(worktree, rel_paths):
    """Trägt die Relativpfade idempotent in die Git-Exclude des Worktrees ein.

    Liefert ``False`` bei einem Git- oder Schreibfehler, ohne zu werfen; die
    transportierten Dateien bleiben davon unberührt.
    """
    result = run_git(worktree, "rev-parse", "--git-path", "info/exclude")
    if result.returncode != 0:
        return False
    path = Path(result.stdout.strip())
    if not path.is_absolute():
        path = worktree / path
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        lines = path.read_text(encoding="utf-8").splitlines() if path.is_file() else []
        stripped = {line.strip() for line in lines}
        additions = [rel for rel in rel_paths if rel not in stripped]
        if not additions:
            return True
        with open(path, "a", encoding="utf-8") as handle:
            if lines and lines[-1].strip():
                handle.write("\n")
            handle.write("\n".join(additions) + "\n")
        return True
    except OSError:
        return False


def transport_project_env(project, worktree):
    """Transportiert ``.vibe/project.env`` read-only einwegig in die
    Arbeitskopie (AP5).

    Für die vorhandene Quelldatei wird ``<worktree>/.vibe/`` angelegt, der
    Inhalt 1:1 kopiert und best effort schreibgeschützt (0444). Danach wird der
    transportierte Pfad idempotent in die Git-Exclude des Worktrees
    eingetragen. Ohne Quelldatei geschieht nichts — insbesondere entsteht kein
    ``.vibe/``-Ordner. Transportiert wird ausschließlich diese eine Datei;
    ``_secrets.env`` und andere ``.vibe/``-Dateien bleiben zurück. Liefert
    ``(transported_paths, exclude_ok)``.
    """
    project, worktree = Path(project), Path(worktree)
    transported = []
    for rel in TRANSPORTED_PATHS:
        source = project / rel
        if not source.is_file():
            continue
        target = worktree / rel
        write_text_atomic(target, read_text(source))
        # Best effort Schreibschutz: auf FUSE/NTFS können Unix-Rechte wirkungslos
        # sein; ein OSError ist dort kein Transportfehler (SPEC-Konvention).
        try:
            os.chmod(target, 0o444)
        except OSError:
            pass
        transported.append(rel)
    if not transported:
        return transported, True
    return transported, _exclude_rel_paths(worktree, transported)


def transport_ticket(project, worktree, pid):
    """Schreibt das aktuelle Ticket als ``TICKET-<ID>.json`` in die Arbeitskopie.

    Die Datei liegt sichtbar in der Wurzel und wird idempotent in die
    Git-Exclude des Worktrees eingetragen (best effort). Fehlt das Ticket im
    Projekt-Speicher, liefert ``(False, True)`` und legt nichts an.
    """
    project, worktree = Path(project), Path(worktree)
    record = vibe_tickets.find(vibe_tickets.load(project), pid)
    if record is None:
        return False, True
    name = vibe_tickets.ticket_file_name(pid)
    vibe_tickets.write_ticket_file(worktree / name, record)
    exclude_ok = _exclude_rel_paths(worktree, [name])
    return True, exclude_ok


def sync_ticket(project, worktree, pid, require_commit=True, confirm_done=True):
    """Übernimmt den Abschluss (state/commit/test/pr_url) in den Ticketspeicher.

    Quelle ist ``<worktree>/TICKET-<ID>.json``; Ziel ist der Projekt-Speicher.
    Der Nachweis wird nur übernommen, wenn er vollständig ist. Liefert
    ``(changed, message)``; bei ``changed=False`` bleibt der Speicher
    unverändert. Mit ``require_commit=False`` (``package close``) entfällt die
    Prüfung auf einen im Projekt vorhandenen Nachweis-Commit. ``confirm_done``
    ist die ausdrückliche Erfolgsbestätigung des Aufrufers (Standard ``True``
    aus Kompatibilität: dieser Befehl ist selbst der bestätigte Abschluss).
    """
    project, worktree = Path(project), Path(worktree)
    source = worktree / vibe_tickets.ticket_file_name(pid)
    if not source.is_file():
        return False, "Ticket-Datei " + str(source) + " fehlt in der Arbeitskopie."
    try:
        record = vibe_tickets.read_ticket_file(source)
    except ValueError as error:
        return False, "Ticket-Datei ist nicht lesbar: " + str(error)
    if record.get("state") != "done":
        return False, "Ticket " + pid + " ist in der Arbeitskopie nicht erledigt."
    commit = record.get("commit") or ""
    if require_commit and not commit_exists(project, commit):
        return False, "Nachweis-Commit für " + pid + " fehlt oder ist nicht vorhanden."
    if vibe_tickets.find(vibe_tickets.load(project), pid) is None:
        return False, "Ticket " + pid + " fehlt im Ticketspeicher."
    vibe_tickets.update(
        project,
        pid,
        confirm_done=confirm_done,
        state="done",
        commit=commit,
        test=record.get("test") or "",
        pr_url=record.get("pr_url") or "",
        blocked_reason="",
        waiting_note="",
    )
    return True, pid + " in den Ticketspeicher übernommen."


def read_env(path):
    """Liest ``SCHLUESSEL=WERT``-Zeilen aus einer Env-Datei."""
    values = {}
    for line in read_text(path).splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("export "):
            line = line[7:]
        if "=" not in line:
            continue
        key, value = line.split("=", 1)
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "'\"":
            value = value[1:-1]
        values[key.strip()] = value
    return values


def commit_exists(project, revision):
    """True, wenn der Commit im Projektordner vorhanden ist."""
    if not revision:
        return False
    return run_git(project, "cat-file", "-e", revision + "^{commit}").returncode == 0


def commit_subject(project, revision):
    """Liefert die Betreffzeile eines Commits oder ``""``."""
    if not revision:
        return ""
    result = run_git(project, "log", "-1", "--format=%s", revision)
    return result.stdout.strip() if result.returncode == 0 else ""


def commit_is_ancestor(project, revision, base):
    """True, wenn ``revision`` bereits im Stand ``base`` enthalten ist."""
    if not revision or not base:
        return False
    return run_git(project, "merge-base", "--is-ancestor", revision, base).returncode == 0


def priority(record):
    """Priorität als Zahl (0-8); ohne Angabe 9 (hinter allen genannten).

    GH-133: Entwürfe tragen keine Priorität. Ein Legacy-Wert im Speicher
    beeinflusst die Ordnung nicht mehr; Entwürfe bleiben in Speicherreihenfolge.
    """
    if record.get("state") == "draft":
        return 9
    value = (record.get("priority") or "").strip()
    match = re.fullmatch(r"P(\d)", value)
    return int(match.group(1)) if match else 9


# GH-115: Implementierungsreihenfolge der nicht geschlossenen Zustände.
# Innerhalb einer Statusgruppe ordnet die Priorität (P0..P8), erst danach die
# Position im Speicher. ``in-progress`` läuft immer vor ``open``/Ready, egal
# welche Priorität gesetzt ist. ``done`` ist erledigt und entfällt.
# ``draft`` wird nie implementiert: ``select_package`` wählt ihn nicht, und die
# mobile Priorisierungsleiste blendet ihn aus. In der Anzeige-Standardordnung
# bleibt er als „Entwurf“ sichtbar (GH-47) und steht nach allen
# implementierbaren Status. Ein explizites ``PACKAGE_ORDER`` bleibt davon
# unberührt verbindlich.
STATUS_PRECEDENCE = ("in-progress", "open", "blocked", "waiting-merge")
STATUS_RANK = {state: rank for rank, state in enumerate(STATUS_PRECEDENCE)}
DRAFT_RANK = len(STATUS_PRECEDENCE)


def status_rank(record):
    """Rang in der Implementierungsreihenfolge; ``None`` für draft/done/unbekannt."""
    return STATUS_RANK.get(record.get("state"))


def processing_key(record, index):
    """Sortierschlüssel ``(Statusrang, Priorität, Speicherposition)`` oder ``None``.

    Für die Auswahl: ``draft``, ``done`` und unbekannte Zustände haben keinen
    Rang und werden nie automatisch gewählt.
    """
    rank = status_rank(record)
    if rank is None:
        return None
    return (rank, priority(record), index)


def standard_key(record, index):
    """Sortierschlüssel der Anzeige-Standardordnung; ``None`` für done/unbekannt.

    Wie :func:`processing_key`, aber ``draft`` bleibt als sichtbarer Entwurf
    erhalten und steht nach allen implementierbaren Status; die Priorität
    ordnet auch dort nur sekundär.
    """
    rank = status_rank(record)
    if rank is None:
        if record.get("state") != "draft":
            return None
        rank = DRAFT_RANK
    return (rank, priority(record), index)


ORDER_KEY = "PACKAGE_ORDER"
ORDER_SPLIT = re.compile(r"[,;\s]+")

# B16: Paket-Branches folgen den Repository-Regeln. Das Muster kommt aus
# .vibe/project.env (PACKAGE_BRANCH_PATTERN), der Standard gilt ohne Eintrag.
DEFAULT_PACKAGE_BRANCH_PATTERN = "feature/{owner}/{id}"
PACKAGE_BRANCH_PATTERN_KEY = "PACKAGE_BRANCH_PATTERN"
BRANCH_PLACEHOLDER_RE = re.compile(r"\{([^{}]*)\}")
MAX_BRANCH_LENGTH = 200
MAX_BRANCH_COLLISIONS = 100
BRANCH_SEGMENT_RE = re.compile(r"^[a-z0-9-]+$")


def package_order(project):
    """Je Projekt konfigurierte Priorisierung, Dubletten in Eintragsreihenfolge.

    Gelesen wird ``PACKAGE_ORDER`` aus ``.vibe/project.env``. Trenner sind
    Komma, Semikolon und Leerraum. Eine fehlende oder leere Einstellung
    bedeutet: keine Priorisierung, der Läufer wählt nach Standardordnung.
    Unbekannte Kennungen bleiben stehen; sie werden bei der Auswahl
    übersprungen und beim Ablegen über die Oberfläche bzw. CLI abgelehnt.
    """
    values = read_env(Path(project) / ".vibe" / "project.env")
    order, seen = [], set()
    for token in ORDER_SPLIT.split(values.get(ORDER_KEY, "")):
        if token and token not in seen:
            seen.add(token)
            order.append(token)
    return order


def _kebab(value):
    """Kleinbuchstaben; jeder Lauf von Nicht-[a-z0-9] wird ein Bindestrich."""
    return re.sub(r"[^a-z0-9]+", "-", str(value or "").lower()).strip("-")


def _package_title(project, pid):
    """Tickettitel aus dem Ticketspeicher; leerer Wert, wenn unbekannt."""
    record = vibe_tickets.find(vibe_tickets.load(project), pid)
    return (record.get("title") or "") if record else ""


def _validate_branch_name(name):
    """Prüft einen Branch-Namen gegen die Repository-Regeln (B16)."""
    if not name or len(name) > MAX_BRANCH_LENGTH:
        raise ValueError(
            "Branch-Name ist leer oder länger als "
            + str(MAX_BRANCH_LENGTH)
            + " Zeichen: "
            + repr(name)
        )
    if ".." in name or name.endswith(".lock"):
        raise ValueError("Branch-Name enthält unerlaubte Zeichenfolgen: " + name)
    segments = name.split("/")
    if any(not segment for segment in segments):
        raise ValueError("Branch-Name enthält ein leeres Segment: " + name)
    if any(not BRANCH_SEGMENT_RE.match(segment) for segment in segments):
        raise ValueError(
            "Branch-Name darf nur Kleinbuchstaben, Ziffern und Bindestriche "
            "enthalten ('/' trennt Segmente): " + name
        )
    if any(segment.startswith("-") or segment.endswith("-") for segment in segments):
        raise ValueError(
            "Branch-Segment darf nicht mit einem Bindestrich beginnen oder enden: " + name
        )


def validate_branch_pattern(pattern):
    """Prüft ein Branch-Muster und liefert ``None``; ungültig wirft ``ValueError``."""
    text = str(pattern or "")
    if not text.strip():
        raise ValueError("Ungültiges Branch-Muster: Muster ist leer.")

    def substitute(match):
        key = match.group(1)
        if key not in ("owner", "id", "slug"):
            raise ValueError("Unbekanntes Platzhalter-Muster im Branch-Muster: " + "{" + key + "}")
        return key

    rendered = BRANCH_PLACEHOLDER_RE.sub(substitute, text)
    if "{" in rendered or "}" in rendered:
        raise ValueError("Branch-Muster enthält unerlaubte geschweifte Klammern: " + text)
    _validate_branch_name(rendered)


def _package_branch_owner(project, values):
    """Owner-Teil des Branch-Namens: project.env > git config > GITHUB_REPO > vibe."""
    author = str(values.get("GIT_AUTHOR_NAME", "")).strip()
    if author:
        return author
    configured = run_git(project, "config", "--get", "user.name").stdout.strip()
    if configured:
        return configured
    repo = str(values.get("GITHUB_REPO", "")).strip()
    if repo:
        owner = repo.split("/", 1)[0].strip()
        if owner:
            return owner
    return "vibe"


def package_branch_name(project, pid, pattern=None):
    """Branch-Name eines Pakets nach dem konfigurierten Muster (B16).

    Platzhalter sind ``{owner}``, ``{id}`` und ``{slug}`` (Tickettitel, auf
    24 Zeichen gekürzt). Der Owner kommt aus ``GIT_AUTHOR_NAME`` in
    ``.vibe/project.env``, sonst aus ``git config user.name``, sonst aus dem
    Owner-Teil von ``GITHUB_REPO``, sonst aus dem Produkt-Fallback ``vibe``.
    Ein ungültiges Muster oder Ergebnis wirft ``ValueError``; lokale
    Kollisionen werden mit ``-2``, ``-3``, ... aufgelöst.
    """
    values = read_env(Path(project) / ".vibe" / "project.env")
    if pattern is None:
        pattern = values.get(PACKAGE_BRANCH_PATTERN_KEY) or DEFAULT_PACKAGE_BRANCH_PATTERN
    if not str(pattern).strip():
        raise ValueError("Ungültiges Branch-Muster: Muster ist leer.")

    owner = _kebab(_package_branch_owner(project, values)) or "vibe"
    slug = _kebab(_package_title(project, pid))[:24].rstrip("-") or "paket"
    replacements = {
        "owner": owner,
        "id": _kebab(pid),
        "slug": slug,
    }

    def substitute(match):
        key = match.group(1)
        if key not in ("owner", "id", "slug"):
            raise ValueError("Unbekanntes Platzhalter-Muster im Branch-Muster: " + "{" + key + "}")
        return replacements[key]

    name = BRANCH_PLACEHOLDER_RE.sub(substitute, str(pattern))
    _validate_branch_name(name)

    # AP4 (T-G5): Auch Fern-Refs (refs/remotes/origin/...) und in einer
    # Arbeitskopie ausgecheckte Branches sind Kollisionen — nicht nur lokale
    # refs/heads/. Die Worktree-Liste wird einmal gelesen und wiederverwendet.
    worktree_branches = set()
    listing = run_git(project, "worktree", "list", "--porcelain")
    if listing.returncode == 0:
        for line in listing.stdout.splitlines():
            if line.startswith("branch "):
                branch = line[len("branch ") :].strip()
                if branch.startswith("refs/heads/"):
                    branch = branch[len("refs/heads/") :]
                worktree_branches.add(branch)

    for attempt in range(1, MAX_BRANCH_COLLISIONS + 1):
        candidate = name if attempt == 1 else name + "-" + str(attempt)
        if len(candidate) > MAX_BRANCH_LENGTH:
            break
        exists = (
            run_git(
                project, "rev-parse", "--verify", "--quiet", "refs/heads/" + candidate
            ).returncode
            == 0
            or run_git(
                project, "rev-parse", "--verify", "--quiet", "refs/remotes/origin/" + candidate
            ).returncode
            == 0
            or candidate in worktree_branches
        )
        if not exists:
            return candidate
    raise ValueError(
        "Kein freier Branch-Name für "
        + name
        + " nach "
        + str(MAX_BRANCH_COLLISIONS)
        + " Versuchen gefunden."
    )


def select_package(project, skip=None, state_path=None, prefer="", closed=None):
    """Liefert das nächste offene Paket oder ``None``.

    Steht in ``.vibe/project.env`` eine Priorisierung (``PACKAGE_ORDER``),
    wählt der Läufer zuerst den ersten Eintrag dieser Liste, der offen, nicht
    übersprungen und bereit ist; er ist damit verbindlich vor der
    Standardordnung. Erledigte, blockierte, wartende, abhängigkeitsgeblockte
    oder unbekannte Einträge werden der Priorisierung entnommen, ohne die Wahl
    aufzuhalten. Ohne geeigneten Eintrag gilt die Standardordnung: Kandidaten
    sind ``open`` und ``in-progress``; sortiert wird nach Statusvorrang
    (``in-progress`` vor ``open``), dann nach Priorität (P0..P8, ohne Angabe
    hinten) und zuletzt nach der Position im Ticketspeicher. Ein Paket wird
    nur gewählt, wenn alle bekannten Abhängigkeiten erledigt sind.

    ``closed`` nennt Pakete, die in diesem Lauf bereits abgeschlossen sind,
    aber im Speicher noch nicht auf ``done`` stehen (B2). Sie sind keine
    Kandidaten, gelten für Abhängigkeiten aber als erledigt.

    ``prefer`` (AP4/T-W1) nennt ein ausdrücklich bevorzugtes Paket (Reattach):
    Ist es im Kandidatenbestand und noch nicht erledigt, wird es vorrangig
    gewählt — auch wenn es als blockiert vermerkt ist (bewusste
    Nutzer-Intention). Sonst wird ``prefer`` ignoriert und normal gewählt.
    """
    project = Path(project)
    if isinstance(skip, str):
        skip = {item for item in skip.split(",") if item}
    else:
        skip = set(skip or [])
    if isinstance(closed, str):
        closed = {item for item in closed.split(",") if item}
    else:
        closed = set(closed or [])
    skip |= closed
    tickets = vibe_tickets.load(project)
    located = {}
    for record in tickets:
        pid = record.get("id")
        if pid and pid not in located:
            located[pid] = record
    done = {
        pid for pid, record in located.items() if record.get("state") == "done" or pid in closed
    }

    def _ready(pid):
        record = located[pid]
        if record.get("state") not in ("open", "in-progress"):
            return False
        return not any(
            dep in located and dep not in done for dep in (record.get("dependencies") or [])
        )

    chosen = None
    preferred = str(prefer or "").strip()
    if preferred and preferred in located and preferred not in done and preferred not in skip:
        chosen = (preferred, False)
    if chosen is None:
        for pid in package_order(project):
            if pid in skip or pid not in located or not _ready(pid):
                continue
            chosen = (pid, True)
            break
    if chosen is None:
        candidates = []
        for index, record in enumerate(tickets):
            pid = record.get("id")
            if not pid or pid in skip or not _ready(pid):
                continue
            key = processing_key(record, index)
            if key is None:
                continue
            candidates.append((key, pid))
        if candidates:
            candidates.sort(key=lambda item: item[0])
            chosen = (candidates[0][1], False)
    if chosen is None:
        return None
    pid, ordered = chosen
    record = located[pid]
    selected = {
        "id": pid,
        "type": record.get("type"),
        "title": record.get("title"),
        "description": record.get("description") or "",
        "priority": record.get("priority") or "",
        "ordered": ordered,
        "github": record.get("github"),
    }
    target = Path(state_path) if state_path else project / ".vibe" / "tmp" / "next-package.json"
    write_text_atomic(target, json.dumps(selected, ensure_ascii=False, indent=1) + "\n")
    return selected


def agent_available(name, project, agents_dir):
    """True, wenn die Agentendatei im Projekt oder im globalen Ordner liegt."""
    if not name:
        return False
    candidates = [
        Path(project) / ".opencode" / "agents" / (name + ".md"),
        Path(agents_dir) / (name + ".md"),
    ]
    return any(candidate.is_file() for candidate in candidates)


def ensure_project_exclude(project):
    """Hält Auswahlstand und Arbeitsnotizen aus dem Git-Status heraus.

    Die Notizen bleiben so auch dann unsichtbar, wenn sie (noch) nicht
    versioniert sind; ein späteres ``git add`` ist weiterhin möglich.
    """
    git_dir = run_git(project, "rev-parse", "--absolute-git-dir")
    if git_dir.returncode != 0:
        return
    exclude = Path(git_dir.stdout.strip()) / "info" / "exclude"
    exclude.parent.mkdir(parents=True, exist_ok=True)
    lines = read_text(exclude).splitlines()
    missing = [entry for entry in (".vibe/tmp/", ".vibe/") + WORK_NOTE_FILES if entry not in lines]
    if missing:
        text = read_text(exclude)
        if text and not text.endswith("\n"):
            text += "\n"
        write_text_atomic(exclude, text + "\n".join(missing) + "\n")


def role_agents(state_dir, role):
    """Namen der Agenten mit dieser Rolle aus ``<state_dir>/profiles.json``.

    Die Reihenfolge der Datei bleibt erhalten. Eine fehlende oder unlesbare
    Datei ist kein Fehler, sondern liefert keine Kandidaten; der Aufrufer
    meldet dann wie bisher die fehlende Zuordnung.
    """
    if not state_dir:
        return []
    try:
        with open(Path(state_dir) / "profiles.json", encoding="utf-8") as handle:
            data = json.load(handle)
    except (OSError, ValueError):
        return []
    roles = data.get("rollen") if isinstance(data, dict) else None
    if not isinstance(roles, dict):
        return []
    return [
        name
        for name, value in roles.items()
        if isinstance(name, str) and value == role and AGENT_NAME_PATTERN.match(name)
    ]


def agent_for_role(role, state_dir, project, agents_dir):
    """Erster verfügbarer Agent mit dieser Rolle, sonst erster Kandidat.

    Ein veralteter Rolleneintrag ohne Agentendatei darf einen späteren,
    verfügbaren Eintrag nicht blockieren. Bleibt kein Kandidat verfügbar,
    wird der erste zurückgegeben, damit der Preflight ihn als nicht verfügbar
    melden kann.
    """
    candidates = role_agents(state_dir, role)
    for name in candidates:
        if agent_available(name, project, agents_dir):
            return name
    return candidates[0] if candidates else ""


def _preflight_check(
    project, agents_dir, tester, reviewer, state_dir=None, allow_dirty=False, language=None
):
    """Liefert ``(Fehlerliste, nur_Arbeitsbaum)`` für den Preflight."""
    en = ui_language(language, state_dir) == "en"
    project = Path(project)
    errors = []
    top = run_git(project, "rev-parse", "--show-toplevel")
    if top.returncode != 0:
        prefix = "No Git repository: " if en else "Kein Git-Repository: "
        return [prefix + str(project)], False
    if os.path.realpath(top.stdout.strip()) != os.path.realpath(project):
        errors.append(
            "Project folder is not the root of the Git repository."
            if en
            else "Projektordner ist nicht die Wurzel des Git-Repositorys."
        )
    branch = run_git(project, "symbolic-ref", "--quiet", "--short", "HEAD")
    if branch.returncode != 0:
        errors.append(
            "Detached HEAD: a run requires an integration branch."
            if en
            else "Detached HEAD: Der Lauf braucht einen Integrationsbranch."
        )
    ensure_project_exclude(project)
    dirty = dirty_report(project)
    dirty_finding = bool(dirty and not allow_dirty)
    if dirty_finding:
        errors.append(_dirty_finding(dirty, en))

    env = read_env(project / ".vibe" / "project.env")
    tester = tester or env.get("TESTER", "")
    reviewer = reviewer or env.get("REVIEWER", "")
    agents_dir = agents_dir or os.path.join(
        os.path.expanduser("~"), ".config", "opencode", "agents"
    )
    if not tester:
        tester = agent_for_role("tester", state_dir, project, agents_dir)
    if not reviewer:
        reviewer = agent_for_role("reviewer", state_dir, project, agents_dir)
    if not tester:
        errors.append(
            "TESTER is missing: the independent test agent is not configured."
            if en
            else "TESTER fehlt: Der unabhängige Test-Agent ist nicht konfiguriert."
        )
    elif not agent_available(tester, project, agents_dir):
        errors.append(
            ("TESTER '" + tester + "' is not available (agent file missing).")
            if en
            else ("TESTER '" + tester + "' ist nicht verfügbar (Agentendatei fehlt).")
        )
    if not reviewer:
        errors.append(
            "REVIEWER is missing: the independent review agent is not configured."
            if en
            else "REVIEWER fehlt: Der unabhängige Review-Agent ist nicht konfiguriert."
        )
    elif not agent_available(reviewer, project, agents_dir):
        errors.append(
            ("REVIEWER '" + reviewer + "' is not available (agent file missing).")
            if en
            else ("REVIEWER '" + reviewer + "' ist nicht verfügbar (Agentendatei fehlt).")
        )

    # Dieselbe Regel wie die Verifikationsansicht im Dashboard (GH-272/422):
    # Ein Platzhalter bleibt auf jeder der drei Stufen ein solcher und blockiert mit
    # eigener Meldung; die Präsenzmeldung gilt nur, wenn weder VERIFY_PACKAGE
    # noch VERIFY_FULL gesetzt ist.
    verify_scripts = {
        "quick": env.get("VERIFY_QUICK", ""),
        "package": env.get("VERIFY_PACKAGE", ""),
        "full": env.get("VERIFY_FULL", ""),
    }
    for key in vibe_verify_scripts.placeholder_keys(verify_scripts):
        detail = (
            vibe_verify_scripts.PLACEHOLDER_MESSAGE_EN
            if en
            else vibe_verify_scripts.PLACEHOLDER_MESSAGE_DE
        )
        errors.append(
            vibe_verify_scripts.ENV_KEYS[key] + " (.vibe/project.env): " + detail
        )
    if not (
        str(verify_scripts["package"]).strip()
        or str(verify_scripts["full"]).strip()
    ):
        if en:
            errors.append(
                "Package check is missing: VERIFY_PACKAGE or VERIFY_FULL must contain a "
                "real verification command in .vibe/project.env (replace TODO)."
            )
        else:
            errors.append(
                "Paketprüfung fehlt: VERIFY_PACKAGE oder VERIFY_FULL muss in "
                ".vibe/project.env einen echten Prüfbefehl enthalten (TODO ersetzen)."
            )
    if not vibe_verify_scripts.tests_check({"tests": env.get("VERIFY_TESTS", "")}):
        if en:
            errors.append(
                "Test configuration is missing: VERIFY_TESTS must name test "
                "directories or specs in .vibe/project.env (replace TODO)."
            )
        else:
            errors.append(
                "Testkonfiguration fehlt: VERIFY_TESTS muss in "
                ".vibe/project.env Testverzeichnisse oder Spezifikationen "
                "nennen (TODO ersetzen)."
            )
    return errors, dirty_finding and len(errors) == 1


def preflight_errors(
    project, agents_dir, tester, reviewer, state_dir=None, allow_dirty=False, language=None
):
    """Prüft die Startbedingungen und liefert alle Befunde als Liste.

    Eine fehlende TESTER-Zuordnung wird aus der Rolle ``tester`` in
    ``<state_dir>/profiles.json`` ergänzt. Ebenso wird eine fehlende
    REVIEWER-Zuordnung aus der Rolle ``reviewer`` ergänzt. Ein ausdrücklich
    gesetzter TESTER oder REVIEWER (Argument oder project.env) bleibt
    vorrangig.

    ``allow_dirty`` überspringt ausschließlich den Befund eines unsauberen
    Arbeitsbaums. Alle anderen Startbedingungen bleiben unverändert streng;
    die Änderungen selbst werden weder gelesen noch verändert.
    """
    return _preflight_check(
        project, agents_dir, tester, reviewer, state_dir, allow_dirty, language
    )[0]


def _question_modules():
    """Lädt die F16-Module; eine unvollständige Installation ist kein Absturz."""
    try:
        # Späte Einbindung ist Absicht: Ein unvollständiger Auslieferungsstand
        # ohne F16 darf bereits das Laden dieses Moduls nicht abbrechen.
        from vibe import (  # noqa: PLC0415  # pylint: disable=import-outside-toplevel
            vibe_autonomous,
            vibe_questions,
        )
    except ImportError:
        return None, None
    return vibe_questions, vibe_autonomous


def _assist_text(project_name, errors, intro="", language=None, state_dir=None):
    """Formuliert die Rückfrage aus den aktuellen Preflight-Befunden."""
    en = ui_language(language, state_dir) == "en"
    if not intro:
        if en:
            intro = "The preflight for '" + project_name + "' did not pass."
        else:
            intro = "Der Preflight für '" + project_name + "' ist nicht bestanden."
    lines = [intro, ""]
    for error in errors:
        lines.append("- " + str(error).replace("\n", "\n  "))
    lines.append("")
    # Nur bei TESTER-/REVIEWER-Befunden verweist die Rückfrage auf die
    # Agentenverwaltung; der Link steht im Fragetext, die CLI bleibt Klartext.
    if any(str(error).startswith(("TESTER", "REVIEWER")) for error in errors):
        if en:
            lines.append("For roles and team: open [Agents & Teams](#/agents).")
        else:
            lines.append(
                "Für Rollen und Team: [Agenten & Teams](#/agents) öffnen."
            )
        lines.append("")
    # Bei Befunden zur Prüfkonfiguration führt die Rückfrage direkt in die
    # Projekteinstellungen; wie oben steht der Link nur im Fragetext.
    if any(
        any(token in str(error) for token in ("VERIFY_TESTS", "VERIFY_PACKAGE", "VERIFY_FULL"))
        for error in errors
    ):
        settings_link = "#/project/" + str(project_name) + "/settings"
        if en:
            lines.append(
                "For the verification configuration: open "
                "[Project settings](" + settings_link + ")."
            )
        else:
            lines.append(
                "Für die Prüfkonfiguration: "
                "[Projekteinstellungen](" + settings_link + ") öffnen."
            )
        lines.append("")
    if en:
        lines.append(
            "Please establish the prerequisites listed above and then choose 'Check again'."
        )
        lines.append(
            "'Agent fixes the findings' instructs the agent to fix the findings in the "
            "project folder; then it is checked again. Alternatively send an instruction "
            "as a free answer: it takes precedence and is passed to the agent as an "
            "instruction."
        )
    else:
        lines.append(
            "Bitte die genannten Voraussetzungen herstellen und danach 'Erneut prüfen' wählen."
        )
        lines.append(
            "'Agent behebt die Befunde' beauftragt den Agenten, die Befunde im "
            "Projektordner zu beheben; danach wird erneut geprüft. Alternativ "
            "eine Anweisung als freie Antwort senden: Sie hat Vorrang und wird "
            "dem Agenten als Anweisung übergeben."
        )
    text = "\n".join(lines).strip()
    if len(text) > 3900:
        text = text[:3899] + "…"
    return text


def _agent_instruction(errors):
    """Auftrag an den Agenten, der ohne Freitext aus den Befunden entsteht."""
    lines = ["Behebe die folgenden Befunde im Projektordner, ohne fremde Änderungen zu verwerfen:"]
    for error in errors:
        lines.append("- " + str(error).replace("\n", "\n  "))
    return "\n".join(lines)


def _assist_result(errors, action, instruction="", source=""):
    """Ergebnis der Assistenz für den Aufrufer und die Aktionsdatei.

    ``source`` unterscheidet die Nutzeranweisung (``user``) von der aus den
    Befunden abgeleiteten Anweisung (``findings``) und der autonomen
    Entscheidung (``autonomous``), damit das Protokoll die Herkunft korrekt
    benennt.
    """
    return {
        "errors": errors,
        "action": action,
        "instruction": instruction,
        "source": source,
    }


def _autonomous_result(errors, rounds):
    """Entscheidet im autonomen Modus ohne Rückfrage über die Reparatur.

    Vor der ersten Runde entsteht ein Auftrag aus den Befunden. Danach ist
    genau eine autonome Reparatur versucht; ein weiterer identischer Auftrag
    würde nur Kosten verursachen. Der Lauf blockiert dann mit dem letzten
    Befund.
    """
    if rounds >= ASSIST_AUTONOMOUS_REPAIR_ROUNDS:
        print(
            "PREFLIGHT: Autonome Reparatur nach "
            + str(ASSIST_AUTONOMOUS_REPAIR_ROUNDS)
            + " Runde beendet; der Befund besteht weiter."
        )
        return _assist_result(
            errors
            + [
                "Autonome Reparatur nach "
                + str(ASSIST_AUTONOMOUS_REPAIR_ROUNDS)
                + " Runde beendet; der Befund besteht weiter."
            ],
            "max",
        )
    print(
        "PREFLIGHT: Autonomer Modus aktiv; Agent wird ohne Rückfrage mit der "
        "Behebung der Befunde beauftragt."
    )
    return _assist_result(errors, "agent", _agent_instruction(errors), "autonomous")


def assist_preflight(
    project,
    agents_dir,
    tester,
    reviewer,
    state_dir=None,
    runtime=None,
    project_name="",
    timeout=ASSIST_DEFAULT_TIMEOUT,
    rounds=0,
    allow_dirty=False,
    intro="",
    max_rounds=None,
):
    """Führt den Preflight mit F16-Rückfragen zu einem startbaren Stand.

    Liefert ein Ergebnis mit den zuletzt bestehenden Befunden und der nächsten
    Aktion. Eine leere Fehlerliste bedeutet, dass der Preflight bestanden ist.
    Eine freie Antwort ist eine Anweisung an den Agenten; der Aufrufer führt
    sie im Projektordner aus und ruft diese Funktion danach erneut auf. Die
    Option ``Agent behebt die Befunde`` erzeugt denselben Agentenauftrag aus
    den aktuellen Befunden. Ist der autonome Modus aktiv, entsteht keine
    Rückfrage: Die Assistenz liefert einen Auftrag aus den Befunden
    (``source="autonomous"``) und lässt ihn genau eine Runde ausführen. Ohne
    nutzbare F16-Module oder nach einem Abbruch/Zeitlimit bleiben die Befunde
    bestehen.
    ``intro`` ersetzt den Einleitungssatz, wenn die Assistenz nicht am
    Laufstart, sondern an der Abschlussprüfung eingesetzt wird. ``max_rounds``
    begrenzt die Agentenrunden ausdrücklich (AP10: ``assist_rounds``); ohne
    Angabe gilt der Modulstandard.
    """
    language = ui_language(None, state_dir)
    questions, autonomous = _question_modules()
    errors, dirty_only = _preflight_check(
        project,
        agents_dir,
        tester,
        reviewer,
        state_dir,
        allow_dirty=allow_dirty,
        language=language,
    )
    if not errors:
        return _assist_result([], "pass")
    if questions is None or autonomous is None or not runtime:
        return _assist_result(errors, "unavailable")
    limit = ASSIST_MAX_ROUNDS if max_rounds is None else max_rounds
    name = project_name or os.path.basename(os.path.normpath(str(project)))
    if autonomous.is_enabled(runtime, name):
        return _autonomous_result(errors, rounds)
    if rounds >= limit:
        return _assist_result(
            errors + ["Rückfrage-Assistenz nach " + str(limit) + " Runden beendet."], "max"
        )

    for _round in range(limit):
        default_option = ASSIST_AGENT_OPTION if dirty_only else None
        try:
            qid = questions.create(
                runtime,
                project=name,
                agent="vibe",
                text=_assist_text(name, errors, intro, language=language, state_dir=state_dir),
                options=ASSIST_OPTIONS,
                free_text=True,
                default_option=default_option,
            )
        except questions.AutonomousActiveError:
            print("PREFLIGHT: Autonomer Modus aktiv; keine Rückfrage gestellt.")
            return _autonomous_result(errors, rounds)
        except (OSError, ValueError) as error:
            print("PREFLIGHT: Rückfrage konnte nicht gestellt werden: " + str(error))
            return _assist_result(errors, "unavailable")
        print(
            "PREFLIGHT: Rückfrage " + qid + " gestellt; Antwort im Dashboard "
            "oder mit: vibe answer --runtime "
            + runtime
            + " "
            + qid
            + ' --option <1|2|3> oder --text "Anweisung"'
        )
        try:
            mode, answer = questions.wait_for(
                runtime,
                qid,
                timeout=timeout,
                stop=lambda: autonomous.is_enabled(runtime, name),
            )
        except ValueError as error:
            print("PREFLIGHT: Rückfrage " + qid + " nicht lesbar: " + str(error))
            return _assist_result(
                errors + ["Rückfrage " + qid + " nicht lesbar; Lauf abgebrochen."], "invalid"
            )
        if mode == "stop":
            return _autonomous_result(errors, rounds)
        if mode != "answer":
            print(
                "PREFLIGHT: Keine Antwort auf Rückfrage "
                + qid
                + " innerhalb von "
                + f"{timeout:g}"
                + " s."
            )
            return _assist_result(
                errors + ["Rückfrage " + qid + " blieb ohne Antwort; Lauf abgebrochen."], "timeout"
            )
        option = answer.get("option")
        text = answer.get("text")
        instruction = text.strip() if isinstance(text, str) else ""
        if instruction:
            # Freitext hat Vorrang: Der Nutzer gibt dem Agenten eine Anweisung,
            # wie die Befunde zu beheben sind. Die Ausführung übernimmt der
            # Aufrufer im Projektordner; danach wird erneut geprüft.
            print("PREFLIGHT: Anweisung des Nutzers erhalten; Agent wird beauftragt.")
            return _assist_result(errors, "agent", instruction, "user")
        if option == 1:
            print("PREFLIGHT: Lauf auf Wunsch abgebrochen.")
            return _assist_result(errors, "abort")
        if option == ASSIST_AGENT_OPTION:
            print("PREFLIGHT: Agent wird beauftragt, die Befunde zu beheben.")
            return _assist_result(errors, "agent", _agent_instruction(errors), "findings")
        if option != 0:
            print(
                "PREFLIGHT: Ungültige Antwort auf Rückfrage "
                + qid
                + " (Option "
                + repr(option)
                + "); Lauf abgebrochen."
            )
            return _assist_result(
                errors + ["Ungültige Antwort auf Rückfrage " + qid + "; Lauf abgebrochen."],
                "invalid",
            )
        errors, dirty_only = _preflight_check(
            project,
            agents_dir,
            tester,
            reviewer,
            state_dir,
            allow_dirty=allow_dirty,
            language=language,
        )
        if not errors:
            return _assist_result([], "pass")
        if autonomous.is_enabled(runtime, name):
            return _autonomous_result(errors, rounds)
    return _assist_result(
        errors + ["Rückfrage-Assistenz nach " + str(limit) + " Runden beendet."], "max"
    )


def _barrier_text(project_name, package_id, reason, language=None, state_dir=None):
    """Formuliert die Rückfrage an der blockierten Schranke."""
    en = ui_language(language, state_dir) == "en"
    if en:
        reason_text = (
            reason.strip()
            if isinstance(reason, str) and reason.strip()
            else "not specified"
        )
        lines = [
            "Project '"
            + project_name
            + "', work package "
            + package_id
            + ": the completion gate is not met; the package is blocked.",
            "",
            "Reason: " + reason_text,
            "",
            "'Skip package and continue run' leaves the package blocked without "
            "merging and continues with the other packages. 'Abort run' stops the "
            "run (previous behavior).",
            "'Agent fixes the findings' starts another repair round in the worktree; "
            "then it is checked again. Alternatively send an instruction as a free "
            "answer: it takes precedence and is passed to the agent as an instruction.",
        ]
    else:
        lines = [
            "Projekt '"
            + project_name
            + "', Arbeitspaket "
            + package_id
            + ": Die Abschlussschranke ist nicht erfüllt; das Paket ist "
            "blockiert.",
            "",
            "Grund: "
            + (reason.strip() if isinstance(reason, str) and reason.strip() else "nicht angegeben"),
            "",
            "'Paket überspringen und Lauf fortsetzen' lässt das Paket ungemergt "
            "blockiert zurück und arbeitet mit den weiteren Paketen weiter. "
            "'Lauf abbrechen' hält den Lauf an (bisheriges Verhalten).",
            "'Agent behebt die Befunde' startet eine weitere Reparaturrunde im "
            "Arbeitsbaum; danach wird erneut geprüft. Alternativ eine Anweisung "
            "als freie Antwort senden: Sie hat Vorrang und wird dem Agenten als "
            "Anweisung übergeben.",
        ]
    text = "\n".join(lines).strip()
    if len(text) > 3900:
        text = text[:3899] + "…"
    return text


def assist_barrier(
    project,
    package_id,
    reason="",
    runtime=None,
    project_name="",
    timeout=ASSIST_DEFAULT_TIMEOUT,
    state_dir=None,
):
    """Stellt die Schranken-Rückfrage für ein blockiertes Paket (AP10).

    Analog ``assist_preflight`` über F16, aber unabhängig von
    ``VIBE_PREFLIGHT_ASSIST``: Bei einem blockierten Paket (Reparaturlimit
    erreicht oder Reparatur-/Schrankenbefund endgültig) fragt die Funktion,
    wie weiter zu verfahren ist. Die Optionen sind in ``BARRIER_OPTIONS``
    festgelegt; eine freie Antwort ist eine Anweisung an den Agenten und hat
    Vorrang. Liefert ein Ergebnis mit ``action``:

    * ``skip`` — Paket überspringen; der Aufrufer setzt mit dem nächsten
      Paket fort (die Abschlussschranke bleibt unangetastet, das Paket wird
      nicht gemergt).
    * ``abort`` — Lauf abbrechen (bisheriges Verhalten).
    * ``agent`` — weitere Reparaturrunde; ``instruction`` trägt die
      Nutzeranweisung (``source`` = ``user``) oder ist leer für die aus dem
      Befund abgeleitete Anweisung (``source`` = ``findings``).
    * ``autonomous`` — der Agent entscheidet selbst und überspringt.
    * ``timeout`` — die Rückfrage blieb ohne Antwort.
    * ``unavailable`` — ohne nutzbare F16-Module oder Laufzeit; der Aufrufer
      blockiert wie bisher.
    * ``invalid`` — die Antwort war nicht lesbar oder ungültig.
    """
    questions, autonomous = _question_modules()
    language = ui_language(None, state_dir)
    errors = [reason] if isinstance(reason, str) and reason.strip() else []
    if questions is None or autonomous is None or not runtime:
        return _assist_result(errors, "unavailable")
    name = project_name or os.path.basename(os.path.normpath(str(project)))
    if autonomous.is_enabled(runtime, name):
        print(
            "BARRIER: Autonomer Modus aktiv für "
            + name
            + "; der Agent überspringt das blockierte Paket."
        )
        return _assist_result(errors, "autonomous")
    try:
        qid = questions.create(
            runtime,
            project=name,
            agent="vibe",
            text=_barrier_text(name, package_id, reason, language=language, state_dir=state_dir),
            options=BARRIER_OPTIONS,
            free_text=True,
        )
    except questions.AutonomousActiveError:
        print("BARRIER: Autonomer Modus aktiv; keine Rückfrage gestellt.")
        return _assist_result(errors, "autonomous")
    except (OSError, ValueError) as error:
        print("BARRIER: Rückfrage konnte nicht gestellt werden: " + str(error))
        return _assist_result(errors, "unavailable")
    print(
        "BARRIER: Rückfrage " + qid + " gestellt; Antwort im Dashboard "
        "oder mit: vibe answer --runtime "
        + runtime
        + " "
        + qid
        + ' --option <1|2|3> oder --text "Anweisung"'
    )
    try:
        mode, answer = questions.wait_for(
            runtime,
            qid,
            timeout=timeout,
            stop=lambda: autonomous.is_enabled(runtime, name),
        )
    except ValueError as error:
        print("BARRIER: Rückfrage " + qid + " nicht lesbar: " + str(error))
        return _assist_result(
            errors + ["Rückfrage " + qid + " nicht lesbar; Lauf abgebrochen."], "invalid"
        )
    if mode == "stop":
        print("BARRIER: Autonomer Modus aktiv; keine Rückfrage mehr.")
        return _assist_result(errors, "autonomous")
    if mode != "answer":
        print(
            "BARRIER: Keine Antwort auf Rückfrage "
            + qid
            + " innerhalb von "
            + f"{timeout:g}"
            + " s."
        )
        return _assist_result(
            errors + ["Rückfrage " + qid + " blieb ohne Antwort; Lauf abgebrochen."], "timeout"
        )
    option = answer.get("option")
    text = answer.get("text")
    instruction = text.strip() if isinstance(text, str) else ""
    if instruction:
        print("BARRIER: Anweisung des Nutzers erhalten; Agent wird beauftragt.")
        return _assist_result(errors, "agent", instruction, "user")
    if option == BARRIER_SKIP_OPTION:
        print(
            "BARRIER: Paket "
            + package_id
            + " wird auf Nutzerentscheidung übersprungen; der Lauf setzt fort."
        )
        return _assist_result(errors, "skip")
    if option == BARRIER_ABORT_OPTION:
        print("BARRIER: Lauf auf Nutzerentscheidung abgebrochen.")
        return _assist_result(errors, "abort")
    if option == BARRIER_AGENT_OPTION:
        print("BARRIER: Agent wird beauftragt, die Befunde zu beheben.")
        return _assist_result(errors, "agent", "", "findings")
    print(
        "BARRIER: Ungültige Antwort auf Rückfrage "
        + qid
        + " (Option "
        + repr(option)
        + "); Lauf abgebrochen."
    )
    return _assist_result(
        errors + ["Ungültige Antwort auf Rückfrage " + qid + "; Lauf abgebrochen."], "invalid"
    )


def mark_blocked(project, pid, note):
    """Setzt ``state=blocked`` und ``blocked_reason=note`` am Ticket (idempotent).

    Liefert ``(changed, message)``; ein bereits blockiertes Ticket wird nicht
    erneut geändert.
    """
    project = Path(project)
    record = vibe_tickets.find(vibe_tickets.load(project), pid)
    if record is None:
        return False, "Ticket " + pid + " fehlt im Ticketspeicher."
    if record.get("state") == "blocked":
        return False, "Ticket " + pid + " ist bereits als blockiert vermerkt."
    vibe_tickets.update(project, pid, state="blocked", blocked_reason=note)
    return True, "Ticket " + pid + " als blockiert vermerkt."


def mark_waiting_merge(project, pid, note, pr_url=""):
    """Setzt ``state=waiting-merge``, ``waiting_note`` und ggf. ``pr_url``
    (idempotent). Liefert ``(changed, message)``.
    """
    project = Path(project)
    record = vibe_tickets.find(vibe_tickets.load(project), pid)
    if record is None:
        return False, "Ticket " + pid + " fehlt im Ticketspeicher."
    if record.get("state") == "waiting-merge":
        return False, "Ticket " + pid + " wartet bereits auf den Merge."
    fields = {"state": "waiting-merge", "waiting_note": note}
    if pr_url:
        fields["pr_url"] = pr_url
    vibe_tickets.update(project, pid, **fields)
    return True, "Ticket " + pid + " wartet auf den Merge."


def mark_start(project, pid):
    """Setzt ``state=in-progress`` am offenen Ticket (idempotent).

    ``mark_start`` ist der einzige automatische Übergang ``open`` →
    ``in-progress`` (B1): Der Läufer markiert den Bearbeitungsbeginn, die
    Oberfläche ändert weiterhin nie einen Zustand. Bei aktivem Issues-Sync und
    GitHub-Bezug wird zusätzlich das In-Progress-Label am Issue gesetzt
    (GH-47); ein REST-Fehlschlag lässt den lokalen Zustand trotzdem wechseln
    (best effort, der Sync gleicht das Label später ab). Liefert
    ``(changed, message)``.
    """
    project = Path(project)
    record = vibe_tickets.find(vibe_tickets.load(project), pid)
    if record is None:
        return False, "Ticket " + pid + " fehlt im Ticketspeicher."
    if record.get("state") == "in-progress":
        return False, "Ticket " + pid + " ist bereits in Bearbeitung."
    if record.get("state") != "open":
        return False, (
            "Ticket " + pid + " wird nicht gestartet (nur offene Tickets beginnen die Bearbeitung)."
        )

    github = _github_module()
    config = github.read_config(project / ".vibe" / "project.env")
    number = record.get("github")
    if config.get("issues_enabled") and number is not None:
        try:
            _issues_module().set_issue_state(project, config, pid, "in-progress")
        except github.GitHubError:
            vibe_tickets.update(project, pid, state="in-progress")
            return True, (
                "Ticket " + pid + " lokal in Bearbeitung gesetzt; "
                "das GitHub-Label konnte nicht gesetzt werden "
                "(best effort, der Sync gleicht später ab)."
            )
        return True, "Ticket " + pid + " in Bearbeitung."

    vibe_tickets.update(project, pid, state="in-progress")
    return True, "Ticket " + pid + " in Bearbeitung."


def review_order(path):
    """Sortierschlüssel für ``<ID>-review-N.md``; höhere Nummer ist neuer."""
    match = re.search(r"-review-?(\d+)", path.name)
    return (int(match.group(1)) if match else -1, path.name)


def gate_errors(project, pid, base):
    """Prüft die Abschlussschranke eines Pakets und liefert alle Befunde.

    Statt der alten Markdown-Blöcke liest die Schranke die sichtbare Datei
    ``TICKET-<ID>.json`` in der Arbeitskopie: vorhanden, lesbar, ``state``
    ``done``, ``commit`` im Repository (oder Already-Integrated) und ``test``
    nicht leer. Die übrigen Prüfungen (Commit-Präfix, Feature-Doku, jüngstes
    Review PASS, saubere Arbeitskopie) bleiben unverändert.
    """
    project = Path(project)
    errors = []
    head = run_git(project, "rev-parse", "HEAD")
    if head.returncode != 0:
        return ["HEAD ist nicht lesbar."]
    log = run_git(project, "log", "--format=%H%x09%s", base + "..HEAD")
    commits = []
    if log.returncode == 0:
        for line in log.stdout.splitlines():
            if "\t" in line:
                commits.append(tuple(line.split("\t", 1)))

    ticket_name = vibe_tickets.ticket_file_name(pid)
    record = None
    if not (project / ticket_name).is_file():
        errors.append("Ticket-Datei " + ticket_name + " fehlt in der Arbeitskopie.")
    else:
        try:
            record = vibe_tickets.read_ticket_file(project / ticket_name)
        except ValueError as error:
            errors.append("Ticket-Datei " + ticket_name + " ist nicht lesbar: " + str(error))

    commit = ""
    if record is not None:
        if record.get("state") != "done":
            errors.append("Ticket " + pid + " ist nicht erledigt (state muss 'done' sein).")
        commit = record.get("commit") or ""
        if not record.get("test"):
            errors.append("Nachweis für " + pid + " fehlt: das test-Feld ist leer.")

    # Ein Paket kann bereits in den Integrationsstand gemergt sein; dann gibt
    # es keine neuen Commits, aber der Nachweis-Commit liegt als Vorfahre der
    # Basis vor. Dieser Fall ist kein fehlender Paketabschluss.
    already_integrated = (
        not commits
        and bool(commit)
        and commit_subject(project, commit).startswith(pid + ":")
        and commit_is_ancestor(project, commit, base)
    )
    if not already_integrated:
        if not commits:
            errors.append("Kein Commit seit dem Integrationsstand.")
        if not any(subject.startswith(pid + ":") for _, subject in commits):
            errors.append("Commit mit Präfix '" + pid + ":' fehlt.")
    if (
        record is not None
        and commit
        and not commit_exists(project, commit)
        and not already_integrated
    ):
        errors.append("Nachweis-Commit " + commit + " ist im Repository nicht vorhanden.")

    feature = project / "docs" / "features" / (pid + ".md")
    if not feature.is_file() or not read_text(feature).strip():
        errors.append("docs/features/" + pid + ".md fehlt oder ist leer.")

    reviews = project / "docs" / "reviews"
    review_ok = False
    if reviews.is_dir():
        paths = sorted(reviews.glob(pid + "-review*.md"), key=review_order)
        # Das jüngste Review entscheidet: ein früheres PASS darf einen neueren
        # Einwand nicht überdecken.
        if paths and VERDICT_PATTERN.search(read_text(paths[-1])):
            review_ok = True
    if not review_ok:
        errors.append(
            "Jüngstes Review mit 'Verdict: PASS' fehlt (docs/reviews/" + pid + "-review*.md)."
        )

    dirty = dirty_report(project)
    if dirty:
        errors.append("Arbeitskopie ist nicht sauber:\n" + dirty)
    return errors


def classify_output(exit_code, text):
    """Ordnet einen Agentenfehler einer Behandlungsart zu."""
    if exit_code == 0:
        return "ok"
    lowered = text.lower()
    for pattern in QUOTA_PATTERNS:
        if re.search(pattern, lowered):
            return "quota"
    for pattern in AUTH_PATTERNS:
        if re.search(pattern, lowered):
            return "auth"
    for pattern in NETWORK_PATTERNS:
        if re.search(pattern, lowered):
            return "network"
    return "other"


def status_report(project):
    """Liefert offene, wartende, blockierte, erledigte und Entwurf-Pakete."""
    report = {"open": [], "waiting": [], "blocked": [], "done": [], "draft": []}
    for record in vibe_tickets.load(project):
        pid = record.get("id")
        if not pid:
            continue
        state = record.get("state")
        if state == "done":
            report["done"].append(pid)
        elif state == "blocked":
            report["blocked"].append(pid)
        elif state == "waiting-merge":
            report["waiting"].append(pid)
        elif state == "draft":
            report["draft"].append(pid)
        else:
            report["open"].append(pid)
    return report


def closed_pending_path(project):
    """Pfad des projektlokalen Markers: in diesem Lauf geschlossen, noch nicht erledigt."""
    return Path(project) / ".vibe" / "tmp" / "closed-pending.json"


def read_closed_pending(project):
    """Liest die IDs aus ``closed-pending.json``; fehlende/defekte Datei ergibt []."""
    try:
        data = json.loads(closed_pending_path(project).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    if not isinstance(data, list):
        return []
    seen = set()
    result = []
    for item in data:
        if not isinstance(item, str) or not item or item in seen:
            continue
        seen.add(item)
        result.append(item)
    return result


def write_closed_pending(project, ids):
    """Schreibt die Geschlossen-Marker-Liste atomar."""
    write_text_atomic(
        closed_pending_path(project),
        json.dumps(list(ids), ensure_ascii=False, indent=1) + "\n",
    )


def add_closed_pending(project, package_id):
    """Merkt ein in diesem Lauf geschlossenes Paket (noch nicht erledigt).

    Best-effort: ein nicht beschreibbarer Marker bricht den Lauf nicht.
    Bestehende Einträge bleiben erhalten.
    """
    package_id = str(package_id or "")
    if not package_id:
        return
    ids = read_closed_pending(project)
    if package_id not in ids:
        ids.append(package_id)
        try:
            write_closed_pending(project, ids)
        except (OSError, ValueError):
            pass


def remove_closed_pending(project, package_id):
    """Entfernt ein erneut gewähltes Paket aus dem Geschlossen-Marker.

    Best-effort: ein nicht beschreibbarer Marker bricht die Auswahl nicht;
    andere Einträge bleiben erhalten.
    """
    package_id = str(package_id or "")
    if not package_id:
        return
    ids = read_closed_pending(project)
    if package_id in ids:
        try:
            write_closed_pending(
                project, [item for item in ids if item != package_id]
            )
        except (OSError, ValueError):
            pass


def priority_view(project):
    """Priorisierung je Projekt: konfigurierte Einträge und wirksame Ordnung.

    Liefert ``order`` mit Status je konfiguriertem Eintrag (erledigt, gesperrt,
    wartet auf Merge, Entwurf, offen oder fehlt), ``queue`` mit der effektiven
    Abarbeitungsreihenfolge aller bereiten offenen Pakete und ``standard`` mit
    der Standardordnung über alle implementierbaren Pakete. Die Ansicht ändert
    nichts; sie nutzt dieselbe Auswahllogik wie der Läufer. Die
    Standardordnung folgt dem Statusvorrang aus :data:`STATUS_PRECEDENCE`
    (``in-progress`` vor ``open`` vor ``blocked`` vor ``waiting-merge``) und
    sortiert innerhalb einer Statusgruppe nach Priorität und Speicherposition.
    Entwürfe behalten in ``order`` ihre konfigurierte Stelle mit Status
    „Entwurf“ (GH-160), damit die Oberfläche die selbst gewählte Reihenfolge
    lesen und speichern kann. Sie nehmen nicht an ``queue`` teil und werden
    nie gewählt; in ``standard`` bleiben sie als sichtbarer Entwurf am Ende
    (GH-47). ``done`` entfällt. ``closed_pending`` nennt Pakete, die in
    diesem Lauf geschlossen wurden, aber im Ticketspeicher noch nicht als
    erledigt stehen; die Übersicht zeigt sie als geschlossen. Veraltete
    Marker für fehlende oder inzwischen erledigte Tickets werden
    ausgeblendet.
    """
    project = Path(project)
    tickets = vibe_tickets.load(project)
    located = {}
    for record in tickets:
        pid = record.get("id")
        if pid and pid not in located:
            located[pid] = record

    def _status(record):
        state = record.get("state")
        if state == "done":
            return "erledigt"
        if state == "blocked":
            return "gesperrt"
        if state == "waiting-merge":
            return "wartet auf Merge"
        if state == "draft":
            return "Entwurf"
        return "offen"

    entries = []
    for pid in package_order(project):
        entry = {"id": pid}
        record = located.get(pid)
        if record is None:
            entry["status"] = "fehlt"
        else:
            entry["title"] = record.get("title")
            entry["status"] = _status(record)
        entries.append(entry)
    skip = set()
    queue = []
    with tempfile.TemporaryDirectory() as folder:
        state = Path(folder) / "next-package.json"
        while True:
            selected = select_package(project, skip=skip, state_path=state)
            if selected is None:
                break
            queue.append(
                {
                    "id": selected["id"],
                    "ordered": selected["ordered"],
                    "title": selected["title"],
                }
            )
            skip.add(selected["id"])
    # Standardordnung wie im Fallback von select_package, ohne Ready-Prüfung,
    # damit gesperrte/wartende Pakete ihre spätere Position behalten. Der
    # Statusvorrang steht vor der Priorität; Entwürfe bleiben sichtbar am Ende,
    # done entfällt.
    standard = []
    candidates = []
    for index, record in enumerate(tickets):
        if not record.get("id"):
            continue
        key = standard_key(record, index)
        if key is None:
            continue
        candidates.append((key, record))
    candidates.sort(key=lambda item: item[0])
    for _, record in candidates:
        standard.append(
            {
                "id": record["id"],
                "title": record.get("title"),
                "status": _status(record),
            }
        )
    closed_pending = [
        pid
        for pid in read_closed_pending(project)
        if pid in located and located[pid].get("state") != "done"
    ]
    return {
        "key": ORDER_KEY,
        "order": entries,
        "queue": queue,
        "standard": standard,
        "closed_pending": closed_pending,
    }


def normalize_order(project, text):
    """Erzwingt eine gültige Priorisierung; Dubletten entfallen.

    ``text`` ist eine Liste von Kennungen mit denselben Trennern wie
    ``PACKAGE_ORDER``. Jede Kennung muss im Ticketspeicher existieren; die
    Reihenfolge bleibt erhalten. Entwürfe werden wie jede andere bekannte
    Kennung übernommen (GH-160), damit ihre gewählte Reihenfolge erhalten
    bleibt. Liefert die bereinigte Liste oder wirft ``ValueError`` mit den
    unbekannten Kennungen.
    """
    records = {}
    for record in vibe_tickets.load(project):
        pid = record.get("id")
        if pid and pid not in records:
            records[pid] = record
    order, seen, unknown = [], set(), []
    for token in ORDER_SPLIT.split(text or ""):
        if not token:
            continue
        record = records.get(token)
        if record is None:
            if token not in unknown:
                unknown.append(token)
            continue
        if token not in seen:
            seen.add(token)
            order.append(token)
    if unknown:
        raise ValueError("Unbekannte Kennungen (nicht im Ticketspeicher): " + ", ".join(unknown))
    return order


def command_select(args):
    """Befehl ``select``: wählt ein Paket und gibt seine Kennung aus."""
    selected = select_package(
        args.project,
        skip=args.skip,
        state_path=args.state,
        prefer=getattr(args, "prefer", "") or "",
        closed=getattr(args, "closed", "") or "",
    )
    if selected is None:
        return EXIT_NONE
    print(selected["id"])
    return EXIT_OK


def command_preflight(args):
    """Befehl ``preflight``: prüft die Startbedingungen und meldet Befunde."""
    if args.assist:
        result = assist_preflight(
            args.project,
            args.agents_dir,
            args.tester,
            args.reviewer,
            args.state,
            runtime=args.runtime,
            project_name=args.project_name,
            timeout=args.timeout,
            rounds=args.assist_rounds,
            allow_dirty=args.allow_dirty,
            intro=args.assist_reason,
            max_rounds=args.assist_max,
        )
        errors = result["errors"]
        if args.action_file:
            try:
                with open(args.action_file, "w", encoding="utf-8") as handle:
                    json.dump(result, handle, ensure_ascii=False)
            except OSError as exc:
                print("PREFLIGHT: Aktionsdatei nicht schreibbar: " + str(exc))
                return EXIT_USAGE
    else:
        errors = preflight_errors(
            args.project,
            args.agents_dir,
            args.tester,
            args.reviewer,
            args.state,
            allow_dirty=args.allow_dirty,
            language="de",
        )
    if args.allow_dirty:
        dirty = dirty_report(args.project)
        if dirty:
            print(
                "HINWEIS: Lauf trotz nicht committeter Änderungen; sie "
                "bleiben unverändert:\n" + dirty
            )
    for error in errors:
        print("BLOCKIERT: " + error)
    return EXIT_USAGE if errors else EXIT_OK


def command_copy_notes(args):
    """Befehl ``copy-notes``: übernimmt Arbeitsnotizen und ggf. das Ticket.

    Mit ``--id <pid>`` wird zusätzlich das aktuelle Ticket als sichtbare Datei
    ``TICKET-<ID>.json`` in die Arbeitskopie transportiert; ein fehlendes
    Ticket ist ein Fehler (``FEHLT:``, Exit 1). Ohne ``--id`` bleibt der
    Transport von AGENTS.md/.vibe/project.env wie bisher.
    """
    pid = (getattr(args, "id", None) or "").strip()
    if pid:
        ok, _exclude = transport_ticket(args.project, args.worktree, pid)
        if not ok:
            print("FEHLT: Ticket " + pid + " fehlt im Ticketspeicher.")
            return EXIT_NONE
        print("OK: " + vibe_tickets.ticket_file_name(pid) + " in die Arbeitskopie übernommen.")
    copied, skipped = copy_work_notes(args.project, args.worktree)
    for name in copied:
        print("OK: " + name + " in die Arbeitskopie übernommen.")
    for name in skipped:
        print(
            "HINWEIS: " + name + " hat nicht committete Änderungen; "
            "sie wurden nicht in die Arbeitskopie übernommen."
        )
    # AP5: read-only Einweg-Transport von .vibe/project.env (nie zurück).
    transported, exclude_ok = transport_project_env(args.project, args.worktree)
    if transported:
        names = " und ".join(transported)
        if exclude_ok:
            print("OK: " + names + " read-only in die Arbeitskopie übernommen.")
        else:
            print(
                "WARNUNG: " + names + " wurde kopiert, aber der "
                "Git-Exclude-Eintrag ist fehlgeschlagen."
            )
    return EXIT_OK


def command_sync_ticket(args):
    """Befehl ``sync-ticket``: übernimmt den Abschluss in den Ticketspeicher."""
    changed, message = sync_ticket(
        args.project,
        args.worktree,
        args.id,
        confirm_done=getattr(args, "confirm_done", True),
    )
    if not changed:
        print("FEHLT: " + message)
        return EXIT_NONE
    print("OK: " + message)
    return EXIT_OK


def command_branch_name(args):
    """Befehl ``branch-name``: gibt den Paket-Branch nach Repository-Regeln aus.

    Nur der Name geht auf stdout; ein ungültiges Muster oder Ergebnis meldet
    ``FEHLT: <Grund>`` und endet mit Exit 1 (B16).
    """
    try:
        name = package_branch_name(args.project, args.id)
    except ValueError as error:
        print("FEHLT: " + str(error))
        return EXIT_NONE
    print(name)
    return EXIT_OK


def command_gate(args):
    """Befehl ``gate``: prüft die Abschlussschranke eines Pakets."""
    errors = gate_errors(args.project, args.id, args.base)
    for error in errors:
        print("FEHLT: " + error)
    if errors:
        print("BLOCKIERT: Abschlussschranke für " + args.id + " nicht erfüllt.")
        return EXIT_NONE
    print("OK: Abschlussschranke für " + args.id + " erfüllt.")
    return EXIT_OK


def command_barrier(args):
    """Befehl ``barrier``: stellt die Schranken-Rückfrage eines Pakets (AP10).

    Der Läufer ruft dies auf, wenn ein Arbeitspaket an der Reparatur-
    schranke blockiert ist und ``override="ask"`` wirksam ist. Diagnosen der
    Rückfrage gehen auf die Standardfehlerausgabe, damit die Standardausgabe
    ausschließlich das Ergebnis als JSON enthält und der Läufer sie parsen
    kann.
    """
    real_stdout = sys.stdout
    try:
        sys.stdout = sys.stderr
        result = assist_barrier(
            args.project,
            args.id,
            reason=args.reason,
            runtime=args.runtime,
            project_name=args.project_name,
            timeout=args.timeout,
        )
    finally:
        sys.stdout = real_stdout
    print(json.dumps(result, ensure_ascii=False))
    return EXIT_OK


def command_mark_blocked(args):
    """Befehl ``mark-blocked``: vermerkt ein Paket als blockiert (AP10).

    Wird vom Läufer genutzt, wenn der Nutzer das Überspringen eines
    blockierten Pakets entschieden hat; die Blockierungsmarke verhindert die
    erneute Auswahl im Projektordner.
    """
    changed, message = mark_blocked(args.project, args.id, args.note)
    print(("OK: " if changed else "HINWEIS: ") + message)
    return EXIT_OK if changed else EXIT_NONE


def command_mark_waiting(args):
    """Befehl ``mark-waiting``: vermerkt ein Paket als wartend (AP5 4a).

    Wird vom Läufer im PR-only-Abschluss genutzt; die Marke verhindert die
    erneute Auswahl, lässt den Eigentümer das Paket aber nach dem Merge über
    ``vibe package close`` abschließen.
    """
    changed, message = mark_waiting_merge(args.project, args.id, args.note, pr_url=args.pr_url)
    print(("OK: " if changed else "HINWEIS: ") + message)
    return EXIT_OK if changed else EXIT_NONE


def command_mark_start(args):
    """Befehl ``mark-start``: vermerkt den Bearbeitungsbeginn eines Pakets (B1).

    Nur ``open`` → ``in-progress``; idempotent und nicht blockierend. Der
    Läufer ruft ihn nach der Worktree-Registrierung auf.
    """
    changed, message = mark_start(args.project, args.id)
    print(("OK: " if changed else "HINWEIS: ") + message)
    return EXIT_OK if changed else EXIT_NONE


def command_classify(args):
    """Befehl ``classify``: ordnet einen Agentenfehler einer Kategorie zu."""
    text = ""
    if args.log:
        lines = read_text(args.log).splitlines()
        text = "\n".join(lines[args.since :])
    else:
        text = sys.stdin.read()
    print(classify_output(args.exit_code, text))
    return EXIT_OK


def command_status(args):
    """Befehl ``status``: gibt den Paketstand als JSON aus."""
    print(json.dumps(status_report(args.project), ensure_ascii=False))
    return EXIT_OK


def command_github_pull(args):
    """Befehl ``github-pull``: Integrationsstand vor einem Arbeitspaket aktualisieren.

    Bei einem verwalteten lokalen Bare-Remote wird per Fast-Forward vom
    lokalen Remote nachgezogen; sonst gilt der bestehende GitHub-Weg. Ohne
    Konfiguration bewusster Skip (Exit 0); ein Fehlschlag meldet sich
    verständlich und endet mit 1, wirft aber niemals."""
    remote = _remote_module()
    if remote.is_managed_local_remote(args.project):
        adaptor = remote.LocalAdaptor(args.project)
        ok, message = adaptor.ff_pull()
        print("Lokal: " + message)
        return EXIT_OK if ok else EXIT_NONE
    performed, ok, message = _github_module().pull_integration(args.project)
    print(("GitHub: " if performed else "Skip: ") + message)
    return EXIT_OK if ok else EXIT_NONE


def _current_branch(project):
    """Aktueller Branch des Projekts (leer bei detached HEAD)."""
    rc, out = _github_module().git(project, "symbolic-ref", "--quiet", "--short", "HEAD")
    return (out or "").strip() if rc == 0 else ""


def command_github_complete(args):
    """Befehl ``github-complete``: Branch pushen und Abschluss melden.

    Seit B16 ist ein Fehlschlag eine echte Abschlussschranke: Der Läufer
    blockiert das Paket (Exit 1) statt einen bloßen Hinweis zu melden. Bei
    einem verwalteten lokalen Bare-Remote wird der Branch gepusht und der
    Integrationsbranch im Bare-Repo aktualisiert; auf GitHub bleibt der
    bestehende PR-Ablauf. Die letzte Ausgabezeile nennt immer Branch und
    Merge-Request-URL."""
    remote = _remote_module()
    if remote.is_managed_local_remote(args.project):
        adaptor = remote.LocalAdaptor(args.project)
        ok, message = adaptor.push(args.branch)
        if ok:
            config = _github_module().read_config(
                os.path.join(args.project, ".vibe", "project.env")
            )
            base = config.get("base") or _current_branch(args.project)
            ok, message, result = adaptor.open_merge_request(
                args.branch, base=base or None, package_id=args.id
            )
        else:
            result = {"branch": args.branch, "pr_url": ""}
        print("Lokal: " + message)
        print("REMOTE: local")
        branch = result.get("branch") or args.branch
        print("ABGABE: Branch " + str(branch) + ", Merge-Request keine")
        return EXIT_OK if ok else EXIT_NONE
    performed, ok, message, result = _github_module().complete_package(
        args.project, args.branch, package_id=args.id
    )
    print(("GitHub: " if performed else "Skip: ") + message)
    print("REMOTE: github" if performed else "REMOTE: skip")
    branch = result.get("branch") or args.branch
    pr_url = result.get("pr_url") or "keine"
    print("ABGABE: Branch " + str(branch) + ", Merge-Request " + str(pr_url))
    return EXIT_OK if ok else EXIT_NONE


def command_remote_prepare(args):
    """Befehl ``remote-prepare``: lokalen Bare-Remote vorbereiten (GH-161)."""
    remote = _remote_module()
    try:
        result = remote.prepare_local_remote(args.project, args.base)
    except (ValueError, OSError) as error:
        print("FEHLT: " + str(error))
        return EXIT_NONE
    message = str(result.get("message") or "").strip()
    if message:
        print(message)
    print("REMOTE: " + str(result.get("mode") or "skip"))
    return EXIT_OK


def command_remote_ff_pull(args):
    """Befehl ``remote-ff-pull``: Integrationsstand per Fast-Forward nachziehen."""
    remote = _remote_module()
    if remote.is_managed_local_remote(args.project):
        adaptor = remote.LocalAdaptor(args.project, base=args.base or None)
        ok, message = adaptor.ff_pull(args.base or None)
        print("Lokal: " + message)
        print("REMOTE: local")
        return EXIT_OK if ok else EXIT_NONE
    performed, ok, message = _github_module().pull_integration(args.project)
    print(("GitHub: " if performed else "Skip: ") + message)
    print("REMOTE: github" if performed else "REMOTE: skip")
    return EXIT_OK if ok else EXIT_NONE


def command_baseline(args):
    """Befehl ``baseline``: ephemere Baseline aus dem committeten Stand."""
    remote = _remote_module()
    try:
        target = remote.create_baseline(args.project, args.base, args.target)
    except (ValueError, OSError) as error:
        print("FEHLT: " + str(error))
        return EXIT_NONE
    print("BASELINE: " + target)
    return EXIT_OK


def command_remote_cleanup(args):
    """Befehl ``remote-cleanup``: Arbeitskopie, Branch und Baseline aufräumen."""
    remote = _remote_module()
    adaptor = remote.RemoteAdaptor(args.project)
    warnings = adaptor.cleanup(
        args.worktree,
        args.branch,
        verified_squash=args.verified_squash,
        baseline=args.baseline or None,
        remove_sandbox_state=not args.keep_sandbox_state,
    )
    for warning in warnings:
        print(warning)
    return EXIT_OK


def command_github_push(args):
    """Befehl ``github-push``: Branch nach origin übertragen (Retry-Pfad).

    Wrappt ``vibe_github.push``; Exit 0 bei Erfolg, 1 bei Fehlschlag."""
    ok, message = _github_module().push(args.project, args.branch)
    print(message)
    return EXIT_OK if ok else EXIT_NONE


def command_github_merge(args):
    """Befehl ``github-merge``: offenen Merge-Request per REST squash-mergen.

    Exit 0 = gemergt, Exit 2 = Konflikt (der Läufer erkennt den begrenzten
    Reparaturpfad), Exit 1 = sonstiger Fehler. Die letzte Zeile ist die
    maschinenlesbare ``MERGE:``-Zeile."""
    ok, message, result = _github_module().merge_pull_request(
        args.project, args.branch, package_id=args.id
    )
    print(message)
    state = "ok" if ok else ("konflikt" if result.get("conflict") else "fehler")
    sha = result.get("sha") or ""
    print("MERGE: " + state + (" " + sha if sha else ""))
    if ok:
        return EXIT_OK
    if result.get("conflict"):
        return 2
    return EXIT_NONE


def command_ensure_mergeable(args):
    """Befehl ``ensure-mergeable``: Basis in den Paketbranch mergen (T-G7).

    Exit 0 = mergebar/Skip, Exit 2 = Konflikt (je Pfad eine ``KONFLIKT:``-
    Zeile), Exit 1 = Fehler. ``--abort`` bricht einen laufenden Merge ab.
    Bei einem verwalteten lokalen Bare-Remote nutzt der Befehl den lokalen
    Adaptor; sonst bleibt der GitHub-Weg unverändert."""
    remote = _remote_module()
    worktree = args.worktree or args.project
    if getattr(args, "abort", False):
        rc, out = remote.merge_abort(worktree)
        if rc != 0:
            print("FEHLT: merge --abort: " + (out or "unbekannter Fehler"))
            return EXIT_NONE
        print("OK: Merge abgebrochen.")
        return EXIT_OK
    if remote.is_managed_local_remote(args.project):
        adaptor = remote.LocalAdaptor(args.project)
        ok, message, result = adaptor.ensure_mergeable(
            worktree, base=getattr(args, "base", "") or None
        )
    else:
        gh = _github_module()
        ok, message, result = gh.ensure_mergeable(
            args.project, worktree, base=getattr(args, "base", "") or ""
        )
    if result.get("conflict"):
        for path in result.get("paths") or []:
            print("KONFLIKT: " + str(path))
        print("KONFLIKT: " + message)
        return 2
    if ok:
        print("OK: " + message)
        return EXIT_OK
    print("FEHLT: " + message)
    return EXIT_NONE


def build_parser():
    """Baut die argparse-Befehlszeile aller Unterbefehle."""
    parser = argparse.ArgumentParser(
        description="Paketauswahl und Abschlussschranke für vibe-run.sh"
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    select = subparsers.add_parser("select", help="nächstes offenes Paket wählen")
    select.add_argument("--project", required=True)
    select.add_argument("--skip", default="")
    select.add_argument("--state", default=None)
    select.add_argument("--prefer", default="", help="bevorzugtes Paket (Reattach), falls offen")
    select.add_argument(
        "--closed",
        default="",
        help="in diesem Lauf abgeschlossene Pakete (gelten als erledigt)",
    )
    select.set_defaults(handler=command_select)

    preflight = subparsers.add_parser("preflight", help="Startbedingungen prüfen")
    preflight.add_argument("--project", required=True)
    preflight.add_argument("--agents-dir", default=None)
    preflight.add_argument("--tester", default="")
    preflight.add_argument("--reviewer", default="")
    preflight.add_argument(
        "--state",
        default=None,
        help="Zustandsordner mit profiles.json für die Rollenauflösung",
    )
    preflight.add_argument(
        "--assist",
        action="store_true",
        help="bei Befunden über F16 nachfragen und den Preflight wiederholen",
    )
    preflight.add_argument(
        "--runtime",
        default=None,
        help="Laufzeitordner für Rückfragen (F22)",
    )
    preflight.add_argument(
        "--project-name",
        default="",
        help="Projektname für die Rückfrage (F22)",
    )
    preflight.add_argument(
        "--timeout",
        type=float,
        default=ASSIST_DEFAULT_TIMEOUT,
        help="Wartezeit je Rückfrage in Sekunden (F22)",
    )
    preflight.add_argument(
        "--action-file",
        default=None,
        help="schreibt die nächste Aktion der Assistenz als JSON (F22)",
    )
    preflight.add_argument(
        "--assist-rounds",
        type=int,
        default=0,
        help="bereits ausgeführte Agentenrunden der Assistenz (F22)",
    )
    preflight.add_argument(
        "--assist-max",
        type=int,
        default=None,
        help="Höchstzahl der Agentenrunden der Assistenz (AP10)",
    )
    preflight.add_argument(
        "--assist-reason",
        default="",
        help="Einleitungssatz der Rückfrage (Standard: Preflight)",
    )
    preflight.add_argument(
        "--allow-dirty",
        action="store_true",
        help="unsauberen Arbeitsbaum ausdrücklich zulassen (F27)",
    )
    preflight.set_defaults(handler=command_preflight)

    gate = subparsers.add_parser("gate", help="Abschlussschranke prüfen")
    gate.add_argument("--project", required=True)
    gate.add_argument("--id", required=True)
    gate.add_argument("--base", required=True)
    gate.set_defaults(handler=command_gate)

    branch_name_parser = subparsers.add_parser(
        "branch-name", help="Branch-Name eines Pakets nach Repository-Regeln (B16)"
    )
    branch_name_parser.add_argument("--project", required=True)
    branch_name_parser.add_argument("--id", required=True)
    branch_name_parser.set_defaults(handler=command_branch_name)

    copy_notes = subparsers.add_parser(
        "copy-notes", help="Arbeitsnotizen in die Arbeitskopie übernehmen"
    )
    copy_notes.add_argument("--project", required=True)
    copy_notes.add_argument("--worktree", required=True)
    copy_notes.add_argument(
        "--id", default="", help="zusätzlich das Ticket TICKET-<id>.json transportieren"
    )
    copy_notes.set_defaults(handler=command_copy_notes)

    sync_ticket_parser = subparsers.add_parser(
        "sync-ticket", help="Paketabschluss in den Ticketspeicher übernehmen"
    )
    sync_ticket_parser.add_argument("--project", required=True)
    sync_ticket_parser.add_argument("--worktree", required=True)
    sync_ticket_parser.add_argument("--id", required=True)
    sync_ticket_parser.add_argument(
        "--confirm-done",
        action=argparse.BooleanOptionalAction,
        default=True,
        help="ausdrückliche Erfolgsbestätigung für state=done (Standard: an)",
    )
    sync_ticket_parser.set_defaults(handler=command_sync_ticket)

    classify = subparsers.add_parser("classify", help="Agentenfehler einordnen")
    classify.add_argument("--exit-code", type=int, required=True)
    classify.add_argument("--log", default=None)
    classify.add_argument("--since", type=int, default=0)
    classify.set_defaults(handler=command_classify)

    barrier = subparsers.add_parser(
        "barrier",
        help="Schranken-Rückfrage für ein blockiertes Paket stellen (AP10)",
    )
    barrier.add_argument("--project", required=True)
    barrier.add_argument("--id", required=True)
    barrier.add_argument("--reason", default="")
    barrier.add_argument("--runtime", default=None)
    barrier.add_argument("--project-name", default="")
    barrier.add_argument("--timeout", type=float, default=ASSIST_DEFAULT_TIMEOUT)
    barrier.set_defaults(handler=command_barrier)

    mark_blocked_parser = subparsers.add_parser(
        "mark-blocked",
        help="Arbeitspaket als blockiert vermerken (AP10)",
    )
    mark_blocked_parser.add_argument("--project", required=True)
    mark_blocked_parser.add_argument("--id", required=True)
    mark_blocked_parser.add_argument("--note", required=True)
    mark_blocked_parser.set_defaults(handler=command_mark_blocked)

    mark_waiting_parser = subparsers.add_parser(
        "mark-waiting",
        help="Arbeitspaket als auf Merge wartend vermerken (AP5)",
    )
    mark_waiting_parser.add_argument("--project", required=True)
    mark_waiting_parser.add_argument("--id", required=True)
    mark_waiting_parser.add_argument("--note", required=True)
    mark_waiting_parser.add_argument("--pr-url", default="")
    mark_waiting_parser.set_defaults(handler=command_mark_waiting)

    mark_start_parser = subparsers.add_parser(
        "mark-start",
        help="Bearbeitungsbeginn eines Pakets vermerken (open → in-progress)",
    )
    mark_start_parser.add_argument("--project", required=True)
    mark_start_parser.add_argument("--id", required=True)
    mark_start_parser.set_defaults(handler=command_mark_start)

    status = subparsers.add_parser("status", help="Paketstand ausgeben")
    status.add_argument("--project", required=True)
    status.set_defaults(handler=command_status)

    github_pull = subparsers.add_parser(
        "github-pull",
        help="Haupt-Branch vor einem Arbeitspaket aktualisieren (AP9)",
    )
    github_pull.add_argument("--project", required=True)
    github_pull.set_defaults(handler=command_github_pull)

    github_complete = subparsers.add_parser(
        "github-complete",
        help="Paket-Branch pushen und Merge-Request stellen (AP9)",
    )
    github_complete.add_argument("--project", required=True)
    github_complete.add_argument("--branch", required=True)
    github_complete.add_argument("--id", default=None)
    github_complete.set_defaults(handler=command_github_complete)

    github_push = subparsers.add_parser(
        "github-push",
        help="Paket-Branch nach origin übertragen (Retry-Pfad)",
    )
    github_push.add_argument("--project", required=True)
    github_push.add_argument("--branch", required=True)
    github_push.set_defaults(handler=command_github_push)

    github_merge = subparsers.add_parser(
        "github-merge",
        help="offenen Merge-Request per REST squash-mergen (AP4)",
    )
    github_merge.add_argument("--project", required=True)
    github_merge.add_argument("--branch", required=True)
    github_merge.add_argument("--id", default=None)
    github_merge.set_defaults(handler=command_github_merge)

    ensure_mergeable = subparsers.add_parser(
        "ensure-mergeable",
        help="Basis in den Paketbranch mergen, Konflikte stehen lassen (AP4)",
    )
    ensure_mergeable.add_argument("--project", required=True)
    ensure_mergeable.add_argument("--worktree", default="")
    ensure_mergeable.add_argument("--base", default="")
    ensure_mergeable.add_argument("--abort", action="store_true")
    ensure_mergeable.set_defaults(handler=command_ensure_mergeable)

    remote_prepare = subparsers.add_parser(
        "remote-prepare",
        help="lokalen Bare-Remote vorbereiten und origin setzen (GH-161)",
    )
    remote_prepare.add_argument("--project", required=True)
    remote_prepare.add_argument("--base", required=True)
    remote_prepare.set_defaults(handler=command_remote_prepare)

    remote_ff_pull = subparsers.add_parser(
        "remote-ff-pull",
        help="Integrationsstand per Fast-Forward vom Remote nachziehen (GH-161)",
    )
    remote_ff_pull.add_argument("--project", required=True)
    remote_ff_pull.add_argument("--base", default="")
    remote_ff_pull.set_defaults(handler=command_remote_ff_pull)

    baseline = subparsers.add_parser(
        "baseline",
        help="ephemere Baseline aus dem committeten Stand erzeugen (GH-161)",
    )
    baseline.add_argument("--project", required=True)
    baseline.add_argument("--base", required=True)
    baseline.add_argument("--target", required=True)
    baseline.set_defaults(handler=command_baseline)

    remote_cleanup = subparsers.add_parser(
        "remote-cleanup",
        help="Arbeitskopie, Branch und Baseline aufräumen (GH-161)",
    )
    remote_cleanup.add_argument("--project", required=True)
    remote_cleanup.add_argument("--worktree", required=True)
    remote_cleanup.add_argument("--branch", required=True)
    remote_cleanup.add_argument("--verified-squash", action="store_true")
    remote_cleanup.add_argument("--baseline", default="")
    remote_cleanup.add_argument(
        "--keep-sandbox-state",
        action="store_true",
        help="Sandbox-Zustand für eine fortgesetzte Sitzung behalten",
    )
    remote_cleanup.set_defaults(handler=command_remote_cleanup)

    return parser


def main(argv=None):
    """Führt den gewählten Unterbefehl aus und liefert seinen Exitcode."""
    parser = build_parser()
    args = parser.parse_args(argv)
    return args.handler(args)


if __name__ == "__main__":
    sys.exit(main())
