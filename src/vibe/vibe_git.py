"""Git-Primitive und Projekt-Auschecken.

Stellt den subprozessfreien Ausführungshelfer (``run``), die begrenzte
Git-Ausführung (``git_run``) und die Projektübernahme nach dem Auschecken
bereit. Das Modul gehört zur Domänenschicht unterhalb der CLI.
"""

import os
import re
import shutil
import subprocess
import threading

from vibe import vibe_github, vibe_packages, vibe_paths, vibe_storage
from vibe.vibe_agents import _remap_project_agents
from vibe.vibe_projects import (
    MANAGED_ENV_KEYS,
    NAME_RE,
    _detect_project_type,
    _pm,
    apply_sandbox_default,
    copy_tree,
    default_workspace,
    ensure_gitignore,
    ppath,
    project_map,
    set_env_values,
    types,
)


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


DEFAULT_MISSING_COMMIT = "(noch kein Commit)"


def format_commit(commit, missing=DEFAULT_MISSING_COMMIT):
    """Formatiert strukturierte Commit-Felder in eine vollständige Zeile.

    Hash, Nachricht und relative Zeit bleiben ungekürzt; leere Teile werden
    ohne doppelte Leerzeichen oder leere Klammern zusammengefügt. Fehlt der
    Commit oder ist der Wert kein Objekt, wird ``missing`` geliefert.
    """
    if not isinstance(commit, dict):
        return missing
    hash_ = str(commit.get("hash") or "").strip()
    raw_message = commit.get("message")
    message = "" if raw_message is None else str(raw_message)
    if not message.strip():
        message = ""
    relative = str(commit.get("relative") or "").strip()
    head = " ".join(part for part in (hash_, message) if part)
    if relative:
        head = head + " (" + relative + ")" if head else "(" + relative + ")"
    return head or missing


def git_info(name, timeout=60):
    """Kurzstatus aus Branch, Änderungen und letztem Commit.

    Liefert ``(branch, dirty, commit)``; ``commit`` enthält ``hash``,
    ``message`` und ``relative`` getrennt und ungekürzt (leere Felder, wenn
    kein Commit lesbar ist). ``timeout`` gilt für alle drei Git-Aufrufe. Die
    CLI behält den bisherigen 60-s-Default; die Weboberfläche reicht einen
    kurzen Wert durch.
    """
    p = ppath(name)
    rc, out = git_run(p, "symbolic-ref", "--short", "HEAD", timeout=timeout)
    br = out if rc == 0 and out else "-"
    rc, out = git_run(p, "status", "--porcelain", timeout=timeout)
    dirty = len([line for line in out.splitlines() if line.strip()]) if rc == 0 else 0
    commit = {"hash": "", "message": "", "relative": ""}
    rc, out = git_run(p, "log", "-1", "--format=%h%x1f%s%x1f%cr", timeout=timeout)
    if rc == 0 and out:
        parts = out.split("\x1f")
        if len(parts) == 3:
            commit = {
                "hash": parts[0].strip(),
                "message": parts[1].strip(),
                "relative": parts[2].strip(),
            }
    return br, dirty, commit


def pending_changes(project):
    """Nicht committete Projektänderungen ohne die verwalteten Arbeitsnotizen."""
    return vibe_packages.dirty_report(project)


def changed_file(project, name):
    """True, wenn genau diese Datei nicht committete Änderungen hat."""
    result = vibe_packages.run_git(project, "status", "--porcelain", "--", name)
    return result.returncode == 0 and bool(result.stdout.strip())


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


TEST_AGENT_REL = os.path.join(".opencode", "agents", "test-agent.md")


def checkout_from_github(url, name=None, branch=None, token=None):
    """Checkt ein Repository aus und richtet es als neues Projekt ein.

    Mit ``branch`` wird genau dieser Branch ausgecheckt (AP9); ohne Angabe
    gilt der Standard-Branch des Remotes. Mit ``token`` wird ein privates
    Repository auf einem unterstützten Host (github.com, Codeberg, Forgejo)
    direkt mit diesem Token ausgecheckt und der Token verschlüsselt als
    Projekt-Token gespeichert (der Inhalt erscheint in keiner Meldung und
    keiner Datei im Projekt).

    Liefert (Name, Zusammenfassung). Fehler werden als ValueError mit
    verständlicher Meldung geworfen; ein fehlgeschlagener Aufruf hinterlässt
    kein halbes Projekt (Auschecken und Übernahme räumen den Zielordner auf,
    wenn er vorher nicht existierte). Adressen mit ``owner/name``-Slug auf
    github.com, Codeberg oder einem Forgejo-Host werden zusätzlich verknüpft
    (GITHUB_REPO/GITHUB_ENABLED wie bei „vibe github link“), ohne einen
    GitHub-REST-API-Aufruf oder Token zu benötigen; die Plattform wird später
    aus der Origin abgeleitet. Das Setzen des Remote-Standard-Branch fragt den
    Git-Remote selbst ab. Andere Remotes bleiben ohne GitHub-Schlüssel.
    """
    vibe_paths.current()
    url = str(url or "").strip()
    if not url:
        raise ValueError("Remote-Adresse fehlt")
    supplied = vibe_github.clean_token(token)
    slug = vibe_github.parse_remote_url(url)
    if supplied and not slug:
        raise ValueError(
            "Ein GitHub-Token kann nur für unterstützte GitHub-/Forge-Adressen "
            "(github.com, Codeberg, Forgejo) verwendet werden"
        )
    name = _checkout_name(url, name)
    target = os.path.join(default_workspace(), name)
    _pm.clear()
    if os.path.lexists(target):
        raise ValueError("Zielordner existiert bereits: " + target + " — anderen Namen wählen")
    if name in project_map():
        raise ValueError("Projektname ist bereits vergeben: " + name)
    # AP9: Der optionale Branch wird nur weitergereicht, wenn er gesetzt ist;
    # der AP8-Standardaufruf bleibt unverändert. Ein Token wird ebenfalls nur
    # übergeben, wenn er angegeben wurde.
    if branch and supplied:
        rc, out = vibe_github.clone(url, target, branch=branch, token=supplied)
    elif branch:
        rc, out = vibe_github.clone(url, target, branch=branch)
    elif supplied:
        rc, out = vibe_github.clone(url, target, token=supplied)
    else:
        rc, out = vibe_github.clone(url, target)
    if rc != 0:
        shutil.rmtree(target, ignore_errors=True)
        if supplied:
            # Defensiv: ein früherer Rest für denselben Zielpfad darf nach
            # einem fehlgeschlagenen Checkout nicht liegen bleiben.
            vibe_github.delete_project_token(target)
            out = vibe_github.mask_token(out, supplied)
        raise ValueError("Auschecken fehlgeschlagen: " + (out or "unbekannter Fehler"))
    _pm.clear()
    if supplied:
        try:
            vibe_github.save_project_token(target, supplied)
        except (ValueError, OSError, vibe_storage.StorageError):
            shutil.rmtree(target, ignore_errors=True)
            vibe_github.delete_project_token(target)
            _pm.clear()
            raise
    try:
        notes = _adopt_checked_out_project(target, name)
        if slug:
            set_env_values(name, {"GITHUB_ENABLED": "1", "GITHUB_REPO": slug})
            vibe_github.set_head_default(target)
            notes.append("GitHub verknüpft: " + slug)
    except (OSError, ValueError, vibe_storage.StorageError) as error:
        # Das Projekt ist angelegt, aber nicht vollständig übernommen; ohne
        # Aufräumen bliebe ein halbes Projekt zurück und ein erneuter Versuch
        # scheiterte am Zielordner. Nur der frisch erzeugte Ordner wird
        # entfernt — bestehende Ordner wurden oben abgelehnt. ValueError
        # schließt die in _adopt_checked_out_project gekapselten
        # Übernahmefehler (_adopt_project_env/_remap_project_agents) ein.
        shutil.rmtree(target, ignore_errors=True)
        if supplied:
            vibe_github.delete_project_token(target)
        _pm.clear()
        message = "Übernahme fehlgeschlagen, Zielordner entfernt: " + str(error)
        if supplied:
            message = vibe_github.mask_token(message, supplied)
        raise ValueError(message) from None
    return name, "; ".join(notes) if notes else "Projekt übernommen (keine Anpassungen nötig)"


def _adopt_checked_out_project(project, name):
    """Bringt die vibe-Einstellungen des Projekts auf den lokalen Stand."""
    paths = vibe_paths.current()
    notes = []
    typ = _detect_project_type(project)
    if typ not in types():
        typ = "generic"
    created = copy_tree(os.path.join(paths.templates, "common"), project, name) + copy_tree(
        os.path.join(paths.templates, typ), project, name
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
    paths = vibe_paths.current()
    env_path = os.path.join(project, ".vibe", "project.env")
    if not os.path.isfile(env_path):
        os.makedirs(os.path.dirname(env_path), exist_ok=True)
        vibe_storage.write_text(env_path, "TYPE=" + typ + "\n")
        apply_sandbox_default(project)
        return "Projekteinstellungen angelegt (Typ " + typ + ")"
    template_env = os.path.join(paths.templates, typ, ".vibe", "project.env")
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
    apply_sandbox_default(project)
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


def _test_agent_created(created):
    """C5: True, wenn die Vorlage den Test-Agent neu angelegt hat."""
    return TEST_AGENT_REL in created
