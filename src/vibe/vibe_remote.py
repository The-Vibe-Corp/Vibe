#!/usr/bin/env python3
"""Lokaler Git-Remote und ephemere Baseline für vibe (GH-161).

Vibe kennt zwei Abschlusswege, die seit GH-161 denselben Lebenszyklus
teilen: einen entfernten Integrationsstand aktualisieren, den Paketbranch
dort zusammenführen, die lokale Integration per Fast-Forward nachziehen und
die Arbeitskopie aufräumen. Bei GitHub übernimmt das der bestehende
PR-Ablauf; für lokale Projekte liegt der entfernte Stand in einem Bare-Repo
unter ``$VIBE_DATA/git/<projekt>/<projekt>.git``.

Dieses Modul kapselt:

* die Datenwurzel (``VIBE_DATA``, sonst ``$VIBE/_data``),
* den stabilen Projekt-Schlüssel und den Bare-Repo-Pfad,
* die Vorbereitung des lokalen Remotes (anlegen, ``origin`` setzen, seeden),
* die ephemere Baseline aus dem committeten Stand,
* einen gemeinsamen Adaptor für lokale und GitHub-Abschlüsse.

Alle Git-Aufrufe laufen als Argumentliste mit ``GIT_TERMINAL_PROMPT=0`` und
ohne die GitHub-Token-Logik aus ``vibe_github``; es gibt keine Netz-,
Modell- oder Produktionszugriffe. Öffentliche Fehler sind verständliche
``ValueError``-Meldungen, damit die CLI sie ohne Traceback ausgeben kann.
"""

import hashlib
import io
import os
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile

DATA_ENV = "VIBE_DATA"
REMOTE_NAME = "origin"
CLONE_REFSPEC = "+refs/heads/*:refs/remotes/origin/*"
GIT_TIMEOUT = 120


class RemoteError(ValueError):
    """Der lokale Git-Remote ist nicht verfügbar oder nicht vorbereitbar."""


def _git(cwd, *args):
    """Führt git im Ordner ``cwd`` aus und liefert ``CompletedProcess``."""
    env = dict(os.environ)
    env["GIT_TERMINAL_PROMPT"] = "0"
    try:
        return subprocess.run(
            ["git", *[str(arg) for arg in args]],
            cwd=str(cwd),
            env=env,
            capture_output=True,
            text=True,
            timeout=GIT_TIMEOUT,
            check=False,
        )
    except (OSError, subprocess.SubprocessError) as error:
        raise RemoteError("git konnte nicht ausgeführt werden: " + str(error)) from error


def _git_bytes(cwd, *args):
    """Wie :func:`_git`, aber mit unverändertem Binärstrom (``git archive``)."""
    env = dict(os.environ)
    env["GIT_TERMINAL_PROMPT"] = "0"
    try:
        return subprocess.run(
            ["git", *[str(arg) for arg in args]],
            cwd=str(cwd),
            env=env,
            capture_output=True,
            timeout=GIT_TIMEOUT,
            check=False,
        )
    except (OSError, subprocess.SubprocessError) as error:
        raise RemoteError("git konnte nicht ausgeführt werden: " + str(error)) from error


def _output(completed):
    return (completed.stdout or "").strip()


def _detail(label, completed):
    """Schreibt die rohe Git-Ausgabe nur auf ``stderr`` (Diagnose).

    Die zurückgegebenen und gedruckten Meldungen bleiben verständlich; der
    technische Befund erscheint ausschließlich in der Diagnosezeile. Über
    ``sys.stderr.write`` erfasst ihn auch ``contextlib.redirect_stderr``."""
    parts = []
    for name in ("stderr", "stdout"):
        value = getattr(completed, name, None)
        if isinstance(value, bytes):
            value = value.decode("utf-8", "replace")
        text = (value or "").strip()
        if text:
            parts.append(text)
    if parts:
        sys.stderr.write("Detail " + str(label) + ": " + "\n".join(parts) + "\n")
        sys.stderr.flush()


def _url_rewrites(project):
    """Liefert alle ``url.<basis>.insteadOf``/``pushInsteadOf``-Werte."""
    completed = _git(project, "config", "--get-regexp", r"^url\..*\.(insteadof|pushinsteadof)$")
    if completed.returncode != 0:
        return []
    values = []
    for line in (completed.stdout or "").splitlines():
        parts = line.strip().split(None, 1)
        if len(parts) == 2 and parts[1].strip():
            values.append(parts[1].strip())
    return values


def _guard_bare_rewrites(project, bare):
    """Verweigert Git-URL-Umschreibungen, die den Bare-Pfad umleiten.

    Ein fremder ``remote.origin.pushurl`` ist ausdrücklich erlaubt; geprüft
    werden ausschließlich ``url.*.insteadOf``/``pushInsteadOf``, die als
    literales Textpräfix auf den verwalteten Bare-Pfad passen. So kann keine
    Umschreibung einen Push an ein anderes Ziel schicken."""
    bare_text = str(bare)
    bare_real = os.path.realpath(bare_text)
    for value in _url_rewrites(project):
        # Git vergleicht insteadOf/pushInsteadOf als literales Textpräfix der
        # URL, nicht pfadgrenzenbewusst. Deshalb reicht ein Textpräfix auf den
        # exakten ausgehenden Bare-Pfad (z. B. ohne ``.git``).
        candidates = {str(value).strip(), _strip_file_url(str(value).strip())}
        for candidate in candidates:
            if not candidate:
                continue
            if bare_text.startswith(candidate) or bare_real.startswith(candidate):
                raise RemoteError(
                    "Eine Git-URL-Umschreibung zeigt auf den lokalen Remote; der "
                    "lokale Abschluss wird aus Sicherheitsgründen verweigert."
                )


def _managed_bare(project, environ=None):
    """Validiert den Bare-Pfad und prüft Umschreibungen vor jedem Zugriff."""
    bare = bare_repo_path(project, root=data_root(environ))
    if not bare:
        raise RemoteError(
            "Keine Datenablage (VIBE_DATA): der lokale Remote ist nicht " "verfügbar."
        )
    _guard_bare_rewrites(project, bare)
    return bare


def data_root(environ=None):
    """Datenwurzel für dauerhafte Git-Daten; ohne Quelle ``None``.

    ``VIBE_DATA`` hat Vorrang; sonst gilt ``<VIBE>/_data``. Der Rückgabewert
    wird bewusst nicht normalisiert, damit die aufgelöste Konfiguration
    unverändert weitergereicht werden kann."""
    environ = dict(os.environ if environ is None else environ)
    explicit = environ.get(DATA_ENV)
    if explicit:
        return explicit
    workspace = environ.get("VIBE")
    if workspace:
        return os.path.join(workspace, "_data")
    return None


def project_key(project):
    """Stabiler, dateisystemtauglicher Schlüssel für ein Projekt.

    ``<bereinigter Ordnername>-<sha256(realpath)[:12]>`` verhindert
    Kollisionen zwischen gleichnamigen Projekten in verschiedenen Ordnern."""
    real = os.path.realpath(str(project))
    name = re.sub(r"[^A-Za-z0-9_.-]+", "-", os.path.basename(real)).strip("-")
    if not name:
        name = "project"
    digest = hashlib.sha256(real.encode("utf-8")).hexdigest()[:12]
    return name + "-" + digest


def bare_repo_path(project, root=None):
    """Pfad des projekt eigenen Bare-Repos oder ``None`` ohne Datenwurzel."""
    base = root if root is not None else data_root()
    if not base:
        return None
    key = project_key(project)
    return os.path.join(base, "git", key, key + ".git")


def _strip_file_url(url):
    text = str(url or "").strip()
    if text.startswith("file://"):
        return text[len("file://") :]
    return text


def _origin_url(project):
    """URL des Remotes ``origin`` oder ``None``, wenn keiner existiert."""
    completed = _git(project, "remote", "get-url", REMOTE_NAME)
    if completed.returncode != 0:
        return None
    url = _output(completed)
    return url or None


def _same_location(one, two):
    if not one or not two:
        return False
    return os.path.realpath(_strip_file_url(one)) == os.path.realpath(two)


def _config_values(project, key):
    """Alle Werte eines mehrfach belegbaren Git-Schlüssels."""
    completed = _git(project, "config", "--get-all", key)
    if completed.returncode != 0:
        return []
    return [line.strip() for line in (completed.stdout or "").splitlines() if line.strip()]


def _config_value(project, key):
    """Einzelner Git-Konfigurationswert oder leer."""
    completed = _git(project, "config", "--get", key)
    if completed.returncode != 0:
        return ""
    return _output(completed)


def _symbolic_ref(project, ref):
    """Ziel eines symbolischen Refs oder leer."""
    completed = _git(project, "symbolic-ref", "--quiet", ref)
    if completed.returncode != 0:
        return ""
    return _output(completed)


def _is_managed_origin(project, root=None):
    """Prüft, ob ``origin`` auf das verwaltete Bare-Repo zeigt."""
    origin = _origin_url(project)
    bare = bare_repo_path(project, root=root)
    return bool(origin and bare and _same_location(origin, bare))


def _is_managed_clone(project, bare, base):
    """Klon-äquivalenter Zustand für Basisbranch ``base`` liegt bereits vor."""
    if not _same_location(_origin_url(project), bare):
        return False
    if _config_value(project, "branch." + base + ".remote") != REMOTE_NAME:
        return False
    if _config_value(project, "branch." + base + ".merge") != "refs/heads/" + base:
        return False
    remote_ref = "refs/remotes/origin/" + base
    if _git(project, "rev-parse", "--verify", "--quiet", remote_ref).returncode != 0:
        return False
    return _symbolic_ref(project, "refs/remotes/origin/HEAD") == remote_ref


def is_managed_local_remote(project, environ=None):
    """Öffentliche Prüfung: ``origin`` ist der verwaltete lokale Bare-Remote."""
    return _is_managed_origin(project, root=data_root(environ))


def _github_config(project):
    """Liest die GitHub-Konfiguration des Projekts; Fehler bedeuten "aus"."""
    try:
        from vibe import vibe_github  # pylint: disable=import-outside-toplevel

        return vibe_github.read_config(os.path.join(str(project), ".vibe", "project.env"))
    except Exception:  # noqa: BLE001; pylint: disable=broad-exception-caught
        return {}


def _github_enabled(project):
    return bool(_github_config(project).get("enabled"))


def remote_mode(project, environ=None):
    """Ermittelt den Abschlussweg: ``github``, ``local``, ``foreign``, ``skip``."""
    if _github_enabled(project):
        return "github"
    root = data_root(environ)
    if not root:
        return "skip"
    if _is_managed_origin(project, root=root):
        return "local"
    if not _origin_url(project):
        return "local"
    return "foreign"


def _is_work_tree(project):
    completed = _git(project, "rev-parse", "--is-inside-work-tree")
    return completed.returncode == 0 and _output(completed) == "true"


def _ensure_bare(project, base, bare):
    """Legt das Bare-Repo an und seedet den Basisbranch, falls er fehlt."""
    _guard_bare_rewrites(project, bare)
    if not os.path.isdir(bare):
        parent = os.path.dirname(bare)
        try:
            os.makedirs(parent, exist_ok=True)
        except OSError as error:
            raise RemoteError(
                "Datenordner " + parent + " konnte nicht angelegt werden: " + str(error)
            ) from error
        created = _git(project, "init", "--bare", "-q", "-b", base, bare)
        if created.returncode != 0:
            _detail("Bare-Repo anlegen", created)
            raise RemoteError("Bare-Repo " + bare + " konnte nicht angelegt werden.")
    if not _origin_url(project):
        added = _git(project, "remote", "add", REMOTE_NAME, bare)
        if added.returncode != 0:
            _detail("Remote origin setzen", added)
            raise RemoteError("Remote origin konnte nicht gesetzt werden.")
    exists = _git(bare, "show-ref", "--verify", "--quiet", "refs/heads/" + base)
    if exists.returncode == 0:
        return
    # Selbstheilung: Ein fehlender Basisbranch wird aus dem aktuellen
    # Integrationsstand geseedet. Ein vorhandener, abweichender Stand wird
    # nie überschrieben (kein force).
    seeded = _git(project, "push", "--quiet", bare, base + ":" + base)
    if seeded.returncode != 0:
        _detail("Basisbranch seeden", seeded)
        raise RemoteError(
            "Basisbranch " + base + " konnte nicht in den lokalen Remote " "übertragen werden."
        )


def _ensure_tracking(project, bare, base):
    """Richtet klon-äquivalente Verfolgung des Basisbranchs ``base`` ein.

    Eine fremde ``origin``-URL wird nie angefasst: die Refspec wird nur
    ergänzt, wenn sie fehlt, und der Abruf adressiert das validierte Bare-Repo
    direkt. Liefert ``True``, wenn tatsächlich etwas ergänzt wurde."""
    changed = False
    if CLONE_REFSPEC not in _config_values(project, "remote.origin.fetch"):
        added = _git(project, "config", "--add", "remote.origin.fetch", CLONE_REFSPEC)
        if added.returncode != 0:
            _detail("Refspec setzen", added)
            raise RemoteError(
                "Klon-Verfolgung konnte nicht eingerichtet werden "
                "(remote.origin.fetch)."
            )
        changed = True
    fetched = _git(project, "fetch", "--quiet", bare, CLONE_REFSPEC)
    if fetched.returncode != 0:
        _detail("Klon-Verfolgung abrufen", fetched)
        raise RemoteError(
            "Klon-Verfolgung konnte nicht eingerichtet werden: Abruf vom "
            "lokalen Remote fehlgeschlagen."
        )
    remote_ref = "refs/remotes/origin/" + base
    if _git(project, "rev-parse", "--verify", "--quiet", remote_ref).returncode != 0:
        raise RemoteError(
            "Basisbranch " + base + " ist im lokalen Remote nicht vorhanden."
        )
    settings = (
        ("branch." + base + ".remote", REMOTE_NAME),
        ("branch." + base + ".merge", "refs/heads/" + base),
    )
    for key, value in settings:
        if _config_value(project, key) == value:
            continue
        configured = _git(project, "config", key, value)
        if configured.returncode != 0:
            _detail("Verfolgung setzen", configured)
            raise RemoteError(
                "Klon-Verfolgung konnte nicht eingerichtet werden (" + key + ")."
            )
        changed = True
    if _symbolic_ref(project, "refs/remotes/origin/HEAD") != remote_ref:
        linked = _git(project, "symbolic-ref", "refs/remotes/origin/HEAD", remote_ref)
        if linked.returncode != 0:
            _detail("origin/HEAD setzen", linked)
            raise RemoteError(
                "Klon-Verfolgung konnte nicht eingerichtet werden (origin/HEAD)."
            )
        changed = True
    return changed


def _require_work_tree(project):
    if not _is_work_tree(project):
        raise RemoteError(
            project + " ist kein Git-Arbeitsbaum; ein lokaler Remote kann "
            "nicht vorbereitet werden."
        )


def _resolve_base(project, base):
    """Basisbranch: ausdrückliche Angabe vor dem aktuellen Branch."""
    base_name = str(base or "").strip()
    if base_name:
        return base_name
    current = _symbolic_branch(project)
    if not current:
        raise RemoteError("Kein Basisbranch angegeben und der Kopf ist nicht auf einem Branch.")
    return current


def _ensure_local_bare(project, base, environ):
    """Validiert Arbeitsbaum und Datenwurzel und legt das Bare-Repo an."""
    _require_work_tree(project)
    root = data_root(environ)
    if not root:
        raise RemoteError(
            "Keine Datenablage (VIBE_DATA): der lokale Remote ist nicht "
            "verfügbar."
        )
    bare = bare_repo_path(project, root=root)
    _ensure_bare(project, base, bare)
    origin = _origin_url(project)
    if origin and not _same_location(origin, bare):
        raise RemoteError(
            "Origin zeigt auf ein anderes Ziel (" + origin + "); der lokale "
            "Klon-Zustand wird nicht eingerichtet."
        )
    return bare


def make_local_clone(project, base=None, environ=None):
    """Macht aus einem frischen Projekt einen echten Klon des Bare-Remotes.

    Die Arbeitskopie bleibt unverändert (auch unversionierte und ignorierte
    ``.vibe``-Dateien); nur ``.git`` wird durch das geklonte Repository
    ersetzt. Ein bereits eingerichteter Klon wird nicht erneut getauscht."""
    project = str(project)
    _require_work_tree(project)
    base_name = _resolve_base(project, base)
    current = _symbolic_branch(project)
    if current != base_name:
        raise RemoteError(
            "Der aktuelle Branch ("
            + (current or "kein Branch")
            + ") entspricht nicht dem Basisbranch "
            + base_name
            + "; ein Klon wird nicht angelegt."
        )
    project_real = os.path.realpath(project)
    git_path = os.path.join(project_real, ".git")
    if os.path.islink(git_path) or os.path.isfile(git_path):
        raise RemoteError(
            ".git ist eine Datei oder ein symbolischer Link; ein lokaler Klon "
            "wird aus Sicherheitsgründen nicht angelegt."
        )
    if not os.path.isdir(git_path):
        raise RemoteError(project + " hat kein .git-Verzeichnis.")
    bare = _ensure_local_bare(project, base_name, environ)
    head = _git(project, "rev-parse", "--verify", "HEAD")
    if head.returncode != 0:
        _detail("Projektstand lesen", head)
        raise RemoteError("Der Projektstand konnte nicht gelesen werden.")
    head_sha = _output(head)
    if _is_managed_clone(project, bare, base_name):
        changed = _ensure_tracking(project, bare, base_name)
        message = "Klon des lokalen Remotes bereits eingerichtet: " + bare
        if changed:
            message = "Klon-Verfolgung ergänzt: " + bare
        return {
            "mode": "local",
            "bare": bare,
            "base": base_name,
            "changed": changed,
            "message": message,
        }
    parent = os.path.dirname(project_real)
    try:
        staging = tempfile.mkdtemp(prefix=".vibe-clone-", dir=parent)
    except OSError as error:
        raise RemoteError("Klon-Ordner konnte nicht angelegt werden: " + str(error)) from error
    try:
        clone_dir = os.path.join(staging, "clone")
        cloned = _git(
            parent,
            "clone",
            "--quiet",
            "--no-hardlinks",
            "--branch",
            base_name,
            bare,
            clone_dir,
        )
        if cloned.returncode != 0:
            _detail("Klon anlegen", cloned)
            raise RemoteError(
                "Projekt konnte nicht als Klon des lokalen Remotes angelegt werden."
            )
        clone_head = _git(clone_dir, "rev-parse", "--verify", "HEAD")
        if clone_head.returncode != 0 or _output(clone_head) != head_sha:
            raise RemoteError("Der Klon stimmt nicht mit dem Projektstand überein.")
        retired = os.path.join(staging, "altes-git")
        os.rename(git_path, retired)
        try:
            os.rename(os.path.join(clone_dir, ".git"), git_path)
        except OSError:
            os.rename(retired, git_path)
            raise
    except OSError as error:
        raise RemoteError(
            "Projekt konnte nicht als Klon des lokalen Remotes angelegt werden: "
            + str(error)
        ) from error
    finally:
        shutil.rmtree(staging, ignore_errors=True)
    _ensure_tracking(project, bare, base_name)
    return {
        "mode": "local",
        "bare": bare,
        "base": base_name,
        "changed": True,
        "message": "Lokaler Klon des Remotes eingerichtet: " + bare,
    }


def configure_clone_tracking(project, base=None, environ=None):
    """Richtet für ein bestehendes Projekt die Klon-Verfolgung ein.

    Anders als :func:`make_local_clone` wird ``.git`` nicht ersetzt: lokale
    Branches, Hooks und Konfiguration bleiben erhalten."""
    project = str(project)
    _require_work_tree(project)
    root = data_root(environ)
    if not root:
        raise RemoteError(
            "Keine Datenablage (VIBE_DATA): der lokale Remote ist nicht "
            "verfügbar."
        )
    mode = remote_mode(project, environ)
    if mode == "github":
        raise RemoteError(
            "GitHub ist für dieses Projekt aktiv; die lokale Klon-Verfolgung "
            "wird nicht eingerichtet."
        )
    if mode == "foreign":
        raise RemoteError(
            "Origin zeigt auf ein fremdes Ziel; die lokale Klon-Verfolgung "
            "wird nicht eingerichtet. Bitte die Herkunft prüfen."
        )
    base_name = _resolve_base(project, base)
    bare = bare_repo_path(project, root=root)
    _ensure_bare(project, base_name, bare)
    changed = _ensure_tracking(project, bare, base_name)
    return {
        "mode": "local",
        "bare": bare,
        "base": base_name,
        "changed": changed,
        "message": "Klon-Verfolgung eingerichtet: " + bare,
    }


def prepare_local_remote(project, base, environ=None):
    """Bereitet den lokalen Bare-Remote vor und liefert einen Statusbericht.

    Rückgabe: ``{"mode": ..., "message": ..., "bare": <pfad oder None>}``.
    GitHub- und Fremd-Remotes werden nicht verändert. Ohne Datenwurzel wird
    der Lauf bewusst übersprungen."""
    project = str(project)
    if not _is_work_tree(project):
        raise RemoteError(
            project + " ist kein Git-Arbeitsbaum; ein lokaler Remote kann "
            "nicht vorbereitet werden."
        )
    mode = remote_mode(project, environ)
    root = data_root(environ)
    if mode == "github":
        return {
            "mode": "github",
            "bare": None,
            "message": "GitHub ist aktiv: lokaler Bare-Remote nicht nötig.",
        }
    if mode == "skip":
        return {
            "mode": "skip",
            "bare": None,
            "message": "Keine Datenablage (VIBE_DATA): lokaler Remote " "wird übersprungen.",
        }
    if mode == "foreign":
        return {
            "mode": "foreign",
            "bare": None,
            "message": "Origin zeigt auf ein anderes Ziel; der lokale "
            "Bare-Remote bleibt unangetastet. Bitte die "
            "Herkunft prüfen oder das Projekt ohne origin "
            "verwenden.",
        }
    bare = bare_repo_path(project, root=root)
    _ensure_bare(project, base, bare)
    _ensure_tracking(project, bare, base)
    return {"mode": "local", "bare": bare, "message": "Lokaler Remote bereit: " + bare}


def _baseline_members(archive):
    """Archiveinträge ohne jede ``.vibe``-Komponente (auch verschachtelt)."""
    members = []
    for member in archive.getmembers():
        parts = [
            part for part in member.name.replace("\\", "/").split("/") if part not in ("", ".")
        ]
        if ".vibe" in parts:
            continue
        members.append(member)
    return members


def create_baseline(project, base, target):
    """Erzeugt eine beschreibbare Baseline aus dem committeten Stand.

    Quellstand ist ausschließlich der Commit ``base`` (``git archive``); es
    entstehen keine ``.git``-, ``.vibe``- oder unversionierten Dateien. Das
    Ziel wird vor jeder Änderung validiert (kein Symlink, nicht im Projekt,
    Name auf ``-baseline`` endend, noch nicht vorhanden) und anschließend
    atomar aus einem Staging-Ordner ersetzt."""
    project_real = os.path.realpath(str(project))
    target_text = str(target)
    if os.path.islink(target_text):
        raise RemoteError("Das Baseline-Ziel darf kein symbolischer Link sein: " + target_text)
    target_real = os.path.realpath(target_text)
    if target_real == project_real or target_real.startswith(project_real + os.sep):
        raise RemoteError("Die Baseline darf nicht innerhalb des Projekts liegen: " + target_text)
    if not os.path.basename(target_real).endswith("-baseline"):
        raise RemoteError("Das Baseline-Ziel muss auf '-baseline' enden: " + target_text)
    if os.path.lexists(target_text) or os.path.lexists(target_real):
        raise RemoteError(
            "Das Baseline-Ziel existiert bereits und wird nicht überschrieben: " + target_text
        )
    if not _is_work_tree(project):
        raise RemoteError(str(project) + " ist kein Git-Arbeitsbaum; keine Baseline möglich.")
    archived = _git_bytes(project, "archive", "--format=tar", str(base))
    if archived.returncode != 0:
        _detail("Baseline archivieren", archived)
        raise RemoteError("Baseline für " + str(base) + " konnte nicht erzeugt werden.")
    parent = os.path.dirname(os.path.abspath(target_real))
    try:
        os.makedirs(parent, exist_ok=True)
    except OSError as error:
        raise RemoteError(
            "Baseline-Ordner " + parent + " konnte nicht angelegt werden: " + str(error)
        ) from error
    staging = tempfile.mkdtemp(prefix=".baseline-", dir=parent)
    try:
        payload = io.BytesIO(archived.stdout or b"")
        with tarfile.open(fileobj=payload, mode="r:") as archive:
            members = _baseline_members(archive)
            try:
                archive.extractall(path=staging, members=members, filter="data")
            except TypeError:
                # Ältere Python-Stände kennen den filter-Parameter nicht.
                archive.extractall(path=staging, members=members)
        os.replace(staging, target_real)
    except (OSError, tarfile.TarError) as error:
        shutil.rmtree(staging, ignore_errors=True)
        raise RemoteError("Baseline konnte nicht erstellt werden: " + target_text) from error
    except Exception:
        shutil.rmtree(staging, ignore_errors=True)
        raise
    return target_text


def _symbolic_branch(project):
    completed = _git(project, "symbolic-ref", "--quiet", "--short", "HEAD")
    if completed.returncode != 0:
        return ""
    return _output(completed)


def current_branch(project):
    """Aktueller Branch des Projekts (leer bei detached HEAD)."""
    return _symbolic_branch(project)


def merge_abort(worktree):
    """Bricht einen laufenden Merge in ``worktree`` ab (rc, meldung)."""
    completed = _git(worktree, "merge", "--abort")
    if completed.returncode != 0:
        _detail("Merge abbrechen", completed)
        return completed.returncode, "Merge konnte nicht abgebrochen werden."
    return 0, _output(completed)


class RemoteAdaptor:  # pylint: disable=too-few-public-methods
    """Gemeinsamer Abschluss-Lebenszyklus für lokale und GitHub-Remotes."""

    mode = ""

    def __init__(self, project, base=None, environ=None):
        self.project = str(project)
        self.base = base
        self.environ = dict(os.environ if environ is None else environ)

    def _default_base(self):
        base = str(self.base or "").strip()
        if base:
            return base
        configured = str(_github_config(self.project).get("base") or "").strip()
        if configured:
            return configured
        return _symbolic_branch(self.project) or "main"

    def _remove_worktree(self, worktree, warnings):
        completed = _git(self.project, "worktree", "remove", "--force", worktree)
        if completed.returncode == 0:
            return
        _git(self.project, "worktree", "prune")
        retry = _git(self.project, "worktree", "remove", "--force", worktree)
        if retry.returncode != 0:
            warnings.append(
                "WARNUNG: Arbeitskopie " + str(worktree) + " konnte nicht entfernt werden."
            )

    def _branch_in_use(self, branch):
        # Die Prüfung nutzt ausdrücklich ``git worktree list --porcelain``,
        # damit ein anderswo ausgecheckter Branch nicht gelöscht wird.
        listed = _git(self.project, "worktree", "list", "--porcelain")
        if listed.returncode != 0:
            return False
        needle = "branch refs/heads/" + str(branch)
        return any(line.strip() == needle for line in (listed.stdout or "").splitlines())

    def _remove_sandbox_state(self, worktree, warnings):
        """Entfernt den Sandbox-Zustand von Projekt und Arbeitskopie (AP6).

        Das Sandbox-Modul wird erst hier geladen; fehlt es in der Toolchain,
        bleibt der Abschluss erfolgreich. Fehler beim Entfernen werden nur als
        Warnung gemeldet und brechen den Abschluss nicht ab.
        """
        try:
            from vibe import vibe_sandbox  # noqa: PLC0415
        except ImportError:
            return
        for target in (self.project, worktree):
            try:
                vibe_sandbox.remove_state(target)
            except Exception as error:  # noqa: BLE001 - Aufräumen bleibt best effort
                warnings.append(
                    "WARNUNG: Sandbox-Zustand von "
                    + str(target)
                    + " konnte nicht entfernt werden: "
                    + str(error)
                )

    def cleanup(
        self,
        worktree,
        branch,
        verified_squash=False,
        baseline=None,
        remove_sandbox_state=True,
    ):
        """Entfernt Arbeitskopie, Branch, Baseline und Sandbox-Zustand.

        Der Branch wird nur gelöscht, wenn er nicht in einer anderen
        Arbeitskopie ausgecheckt ist. ``branch -d`` schützt nicht gemergte
        Branches; ``branch -D`` ist ausschließlich nach verifiziertem
        Squash-Merge erlaubt. ``remove_sandbox_state=False`` schont den
        Sandbox-Zustand für eine fortgesetzte Modell-Sitzung; sonst werden die
        Zustände von Integrationsprojekt und Arbeitskopie mit entfernt.
        Liefert Warnungen."""
        warnings = []
        self._remove_worktree(str(worktree), warnings)
        branch = str(branch or "").strip()
        if branch:
            if self._branch_in_use(branch):
                warnings.append(
                    "WARNUNG: Branch " + branch + " ist in einer Arbeitskopie "
                    "ausgecheckt; Löschen übersprungen."
                )
            else:
                deleted = _git(self.project, "branch", "-d", branch)
                if deleted.returncode != 0:
                    if verified_squash:
                        warnings.append(
                            "WARNUNG: Branch " + branch + " nach verifiziertem "
                            "Squash-Merge mit -D entfernt."
                        )
                        forced = _git(self.project, "branch", "-D", branch)
                        if forced.returncode != 0:
                            warnings.append(
                                "WARNUNG: Branch " + branch + " konnte nicht entfernt werden."
                            )
                    else:
                        warnings.append(
                            "WARNUNG: Branch " + branch + " konnte nicht entfernt werden."
                        )
        if baseline:
            baseline_text = str(baseline)
            if os.path.isdir(baseline_text) and not os.path.islink(baseline_text):
                shutil.rmtree(baseline_text, ignore_errors=True)
            elif os.path.exists(baseline_text) or os.path.islink(baseline_text):
                try:
                    os.unlink(baseline_text)
                except OSError:
                    pass
        if remove_sandbox_state:
            self._remove_sandbox_state(str(worktree), warnings)
        return warnings


class LocalAdaptor(RemoteAdaptor):
    """Abschluss über den lokalen Bare-Remote (kein Netz, keine Tokens)."""

    mode = "local"

    def ensure_mergeable(self, worktree, base=None):
        result = {"conflict": False, "paths": []}
        wt = str(worktree)
        try:
            bare = _managed_bare(self.project, self.environ)
            base_name = str(base or "").strip() or self._default_base()
            reference = REMOTE_NAME + "/" + base_name
            fetched = _git(
                wt,
                "fetch",
                "--quiet",
                "--prune",
                bare,
                "+refs/heads/" + base_name + ":refs/remotes/" + reference,
            )
            if fetched.returncode != 0:
                _detail("Basis abrufen", fetched)
                return False, "Abruf vom lokalen Remote fehlgeschlagen.", result
            ancestor = _git(wt, "merge-base", "--is-ancestor", reference, "HEAD")
            if ancestor.returncode == 0:
                return (True, "Bereits mergebar (" + reference + " ist Vorfahr von HEAD).", result)
            merged = _git(wt, "merge", "--no-ff", "--no-edit", reference)
            if merged.returncode == 0:
                return True, "Basis " + reference + " gemergt.", result
            conflicts = _git(wt, "diff", "--name-only", "--diff-filter=U")
            paths = [line.strip() for line in (conflicts.stdout or "").splitlines() if line.strip()]
            if paths:
                result["conflict"] = True
                result["paths"] = paths
                return False, "Merge-Konflikt mit " + reference, result
            _detail("Basis mergen", merged)
            return (False, "Merge mit " + reference + " fehlgeschlagen.", result)
        except Exception as error:  # noqa: BLE001; pylint: disable=broad-exception-caught
            return False, "Merge nicht durchführbar: " + str(error), result

    def push(self, branch):
        branch = str(branch or "").strip()
        if not branch:
            return False, "Kein Branch angegeben: Push verweigert."
        try:
            bare = _managed_bare(self.project, self.environ)
        except RemoteError as error:
            return False, str(error)
        completed = _git(self.project, "push", bare, branch)
        if completed.returncode != 0:
            _detail("Branch übertragen", completed)
            return False, ("Branch " + branch + " konnte nicht übertragen " "werden.")
        return True, "Branch " + branch + " zum lokalen Remote übertragen."

    def open_merge_request(self, branch, base=None, package_id=None):
        branch = str(branch or "").strip()
        base_name = str(base or "").strip() or self._default_base()
        result = {"branch": branch, "pr_url": "", "local": True, "base": base_name}
        try:
            bare = _managed_bare(self.project, self.environ)
        except RemoteError as error:
            return False, str(error), result
        reference = REMOTE_NAME + "/" + base_name
        fetched = _git(
            self.project,
            "fetch",
            "--quiet",
            "--prune",
            bare,
            "+refs/heads/" + base_name + ":refs/remotes/" + reference,
        )
        if fetched.returncode != 0:
            _detail("Basis abrufen", fetched)
            return False, "Abruf vom lokalen Remote fehlgeschlagen.", result
        ancestor = _git(self.project, "merge-base", "--is-ancestor", reference, branch)
        if ancestor.returncode != 0:
            return (
                False,
                "Branch "
                + branch
                + " enthält "
                + reference
                + " nicht; der lokale Integrationsstand bleibt "
                "unverändert.",
                result,
            )
        pushed = _git(self.project, "push", bare, branch + ":" + base_name)
        if pushed.returncode != 0:
            _detail("Basis zusammenführen", pushed)
            return (
                False,
                "Branch " + branch + " konnte nicht nach " + base_name + " zusammengeführt werden.",
                result,
            )
        label = str(package_id or branch)
        return (
            True,
            "Branch " + branch + " in " + base_name + " übernommen (" + label + ").",
            result,
        )

    def wait(self):
        return {"waiting": False}

    def ff_pull(self, base=None):
        base_name = str(base or "").strip() or self._default_base()
        try:
            bare = _managed_bare(self.project, self.environ)
        except RemoteError as error:
            return False, str(error)
        reference = REMOTE_NAME + "/" + base_name
        fetched = _git(
            self.project,
            "fetch",
            "--quiet",
            "--prune",
            bare,
            "+refs/heads/" + base_name + ":refs/remotes/" + reference,
        )
        if fetched.returncode != 0:
            _detail("Basis abrufen", fetched)
            return False, "Abruf vom lokalen Remote fehlgeschlagen."
        incoming = _git(self.project, "diff", "--name-only", "HEAD", reference)
        if incoming.returncode != 0:
            _detail("Integrationsstand lesen", incoming)
            return False, "Integrationsstand " + reference + " nicht lesbar."
        incoming_files = [
            line.strip() for line in (incoming.stdout or "").splitlines() if line.strip()
        ]
        dirty = set()
        for args in (("diff", "--name-only", "--cached"), ("diff", "--name-only")):
            completed = _git(self.project, *args)
            if completed.returncode != 0:
                _detail("Arbeitsbaum prüfen", completed)
                return False, "Arbeitsbaum konnte nicht geprüft werden."
            dirty.update(
                line.strip() for line in (completed.stdout or "").splitlines() if line.strip()
            )
        blocked = [name for name in incoming_files if name in dirty]
        if blocked:
            return False, (
                "Fast-Forward auf "
                + reference
                + " verweigert: uncommittete Änderungen würden überschrieben: "
                + ", ".join(blocked)
            )
        merged = _git(self.project, "merge", "--ff-only", reference)
        if merged.returncode != 0:
            _detail("Fast-Forward", merged)
            return False, "Fast-Forward auf " + reference + " nicht möglich."
        return True, "Integrationsstand auf " + reference + " nachgezogen."


class GitHubAdaptor(RemoteAdaptor):
    """Abschluss über den bestehenden GitHub-PR-Ablauf (unverändert)."""

    mode = "github"

    def _github(self):
        from vibe import vibe_github  # pylint: disable=import-outside-toplevel

        return vibe_github

    def ensure_mergeable(self, worktree, base=None):
        github = self._github()
        return github.ensure_mergeable(self.project, str(worktree), base=str(base or ""))

    def push(self, branch):
        return self._github().push(self.project, str(branch))

    def open_merge_request(self, branch, base=None, package_id=None):
        performed, ok, message, result = self._github().complete_package(
            self.project, str(branch), package_id=package_id
        )
        return ok, message, result

    def wait(self):
        return {"waiting": True}

    def ff_pull(self, base=None):
        _performed, ok, message = self._github().pull_integration(self.project)
        return ok, message


def adaptor(project, base=None, environ=None):
    """Wählt den passenden Adaptor oder ``None`` ohne Remote-Lebenszyklus."""
    mode = remote_mode(project, environ)
    if mode == "github":
        return GitHubAdaptor(project, base=base, environ=environ)
    if mode == "local":
        return LocalAdaptor(project, base=base, environ=environ)
    return None
