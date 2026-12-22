"""Agentenverwaltung, Rollen, Metadaten, Projektauswahl und Profile.

Bündelt die datei- und zustandsbezogenen Agentenfunktionen oberhalb der
Textregeln aus ``vibe_agent_rules``. Das Modul gehört zur Domänenschicht
unterhalb der CLI.
"""

import json
import os
import re
import sys

from vibe import vibe_opencode, vibe_paths, vibe_storage, vibe_teams
from vibe.vibe_agent_rules import (
    PERMS,
    ROLE_NAMES,
    _edit_grants_write,
    _front_value,
    _parse_agent_text,
    _rewrite_edit_block,
    _validate_agent_field,
    agent_task_policy,
    agent_validate,
    permission_block,
)
from vibe.vibe_models import models_list
from vibe.vibe_projects import (
    NAME_RE,
    ppath,
    projects,
    ptype,
    safe,
    types,
    write_dirs,
)

AGENT_META_KEYS = ("agents",)

AGENT_META_ENTRY_KEYS = ("result",)

_GLOBAL_AGENTS_TEMPLATE = """# Globale AGENTS.md

Instruktionen, die für **alle** Projekte gelten, ergänzen Sie hier —
zum Beispiel Codestil, Sicherheitsregeln oder Konsolidierungsrichtlinien.

<!-- Ausgangspunkt — passen Sie diesen Block an oder entfernen Sie ihn. -->
"""

STANDARD_PROFILES = ("default", "free", "mid", "high")

DEFAULT_PROFILES = {
    "aktiv": "default",
    # Rollen sind bewusst leer: vibe kennt keine fest eingebauten Agentennamen.
    # Die Zuordnung erfolgt in der Oberfläche oder in profiles.json.
    "rollen": {},
    "profile": {"default": {}, "free": {}, "mid": {}, "high": {}},
}


def require_agent(agent):
    """Bricht bei Agentennamen ab, die keine Shell als ein Wort sehen würde."""
    if not NAME_RE.match(agent or ""):
        sys.exit("Agentenname: nur a-z, 0-9, _ und - (keine Leerzeichen oder Shellzeichen)")
    return agent


def agents_file_view(name):
    """Ansicht der AGENTS.md eines Projekts (F31, GH-101).

    Liefert den vollständigen Dateiinhalt als ``text`` samt Prüfsumme für das
    spätere Speichern. Die Rückgabe enthält ``exists``, ``text``, ``digest`` und
    ``backups``. Eine fehlende Datei oder ein Symlink ergibt ``exists=False``;
    es wird nichts gelesen, was außerhalb des Projekts liegen könnte.
    """
    path = os.path.join(ppath(name), "AGENTS.md")
    backups = agents_file_backups(name)
    if os.path.islink(path) or not os.path.isfile(path):
        return {
            "exists": False,
            "digest": "",
            "text": "",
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
        "backups": backups,
    }


def agents_file_save(name, text, digest):
    """Schreibt die AGENTS.md wörtlich mit Digest-Schutz (F31, GH-101).

    ``text`` ist der vollständige neue Inhalt und muss eine Zeichenkette sein.
    Es gibt keinen verwalteten Block mehr: Marker werden weder erkannt noch
    erzeugt, aktualisiert oder abgelehnt. Der Digest-Schutz der Speicherschicht
    verhindert, dass eine zwischenzeitliche fremde Änderung überschrieben wird;
    bei jeder Ablehnung bleibt die Datei unverändert.
    """
    if not isinstance(text, str):
        raise ValueError("Der Inhalt der AGENTS.md muss Text sein.")
    if not isinstance(digest, str) or not digest:
        raise ValueError("Prüfsumme fehlt. Bitte die Ansicht neu laden.")
    path = os.path.join(ppath(name), "AGENTS.md")
    if os.path.islink(path) or not os.path.isfile(path):
        raise ValueError(
            "AGENTS.md fehlt oder ist ein Symlink; bitte zuerst aus der Vorlage anlegen."
        )
    try:
        # Nur zur Wahrung der bisherigen UTF-8-Fehlerbehandlung lesen; der
        # Inhalt selbst wird nicht umgeschrieben.
        with open(path, encoding="utf-8") as handle:
            handle.read()
    except UnicodeDecodeError as error:
        raise ValueError("AGENTS.md ist nicht UTF-8 kodiert: " + str(error)) from error
    vibe_storage.write_text(path, text, expected=digest)


def agents_file_create(name):
    """Legt eine fehlende AGENTS.md aus der Typ-Vorlage an (F31).

    Vorhandene Dateien bleiben unverändert (Rückgabe ``"kept"``); Symlinks
    werden abgelehnt. Ein unbekannter Projekttyp verwendet die Vorlage
    ``generic`` (eigenes Fallback-Verhalten dieser Funktion; ``cmd_init``
    kopiert für einen gespeicherten Legacy-Typ dagegen keine Typvorlage).
    Geschrieben wird atomar; eine zwischenzeitlich angelegte Datei wird
    nicht überschrieben.
    """
    paths = vibe_paths.current()
    project = ppath(name)
    path = os.path.join(project, "AGENTS.md")
    if os.path.islink(path):
        raise ValueError("AGENTS.md ist ein Symlink und wird nicht verändert.")
    if os.path.lexists(path):
        return "kept"
    typ = ptype(name)
    if typ not in types():
        typ = "generic"
    template = os.path.join(paths.templates, typ, "AGENTS.md")
    try:
        with open(template, encoding="utf-8") as handle:
            content = handle.read().replace("{{NAME}}", name)
    except OSError as error:
        raise ValueError("Vorlage für AGENTS.md fehlt: " + template) from error
    vibe_storage.write_text(path, content, expected=vibe_storage.MISSING)
    return "created"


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
    return os.path.join(vibe_paths.current().state, "global-agents-backups")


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
        raise ValueError("Speichern der globalen AGENTS.md verlangt Text und Prüfsumme.")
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


def agent_dir(scope):
    paths = vibe_paths.current()
    return paths.agents_dir if scope == "global" else vibe_opencode.agent_directory(ppath(scope))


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
    paths = vibe_paths.current()
    snapshot = vibe_storage.read_snapshot(paths.agent_meta_file)
    if not snapshot.exists:
        return {"agents": {}}
    try:
        data = json.loads(snapshot.text)
    except (TypeError, ValueError):
        raise ValueError("Die Agenten-Metadaten sind kein gültiges JSON: " + paths.agent_meta_file)
    return _agent_meta_check(data)


def agent_meta_save(data, expected=None):
    """Schreibt die Agenten-Metadaten atomar und prüft eine erwartete Prüfsumme."""
    paths = vibe_paths.current()
    config = _agent_meta_check(data)
    snapshot = vibe_storage.read_snapshot(paths.agent_meta_file)
    if expected is not None:
        vibe_storage.check_expected(paths.agent_meta_file, snapshot, expected)
    os.makedirs(paths.state, exist_ok=True)
    text = json.dumps(config, indent=1, ensure_ascii=False, sort_keys=True) + "\n"
    vibe_storage.write_text(
        paths.agent_meta_file,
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


def _agent_overlay(rows):
    """Konflikte und wirksame Priorität je Agentenname.

    Ein Projektagent überschreibt einen gleichnamigen globalen Agenten. Der
    globale Agent bleibt in allen anderen Projekten wirksam. Gleichnamige
    Projektagenten verschiedener Projekte überschneiden sich nicht und sind
    deshalb kein Konflikt.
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


PROJECT_AGENTS_VERSION = 3

PROJECT_AGENTS_KEYS = ("version", "aktiv", "modelle", "opencode", "team", "team_per_workpackage")

PROJECT_AGENT_MODEL_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:/@+-]*$")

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
    team = data.get("team", vibe_teams.DEFAULT_TEAM)
    if not isinstance(team, str) or not vibe_teams.TEAM_NAME_RE.match(team):
        raise ValueError("'team' muss ein gültiger Teamname sein: " + repr(team))
    per_workpackage = data.get("team_per_workpackage", False)
    if not isinstance(per_workpackage, bool):
        raise ValueError("'team_per_workpackage' muss ein JSON-Bool sein.")
    return {
        "version": PROJECT_AGENTS_VERSION,
        "aktiv": sorted(set(active)),
        "modelle": dict(sorted(clean_models.items())),
        "opencode": clean_opencode,
        "team": team,
        "team_per_workpackage": per_workpackage,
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
        "team": vibe_teams.DEFAULT_TEAM,
        "team_per_workpackage": False,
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


def project_team_settings(name):
    """Teamauswahl eines Projekts: ``{"team", "per_workpackage"}``."""
    config, _snapshot = project_agents_load(name)
    return {
        "team": config["team"],
        "per_workpackage": config["team_per_workpackage"],
    }


def project_team_set(name, team=None, per_workpackage=None):
    """Speichert die Teamauswahl eines Projekts atomar und liefert sie zurück.

    Die Existenz des Teams wird hier nicht geprüft; das erledigt die
    Weboberfläche gegen ``vibe_teams.list_teams``. Ohne Änderung wird nicht
    geschrieben.
    """
    config, snapshot = project_agents_load(name)
    changed = False
    if team is not None:
        if not isinstance(team, str) or not vibe_teams.TEAM_NAME_RE.match(team):
            raise ValueError("'team' muss ein gültiger Teamname sein: " + repr(team))
        if config["team"] != team:
            config["team"] = team
            changed = True
    if per_workpackage is not None:
        if not isinstance(per_workpackage, bool):
            raise ValueError("'per_workpackage' muss wahr oder falsch sein.")
        if config["team_per_workpackage"] != per_workpackage:
            config["team_per_workpackage"] = per_workpackage
            changed = True
    if changed:
        project_agents_save(
            name, config, expected=snapshot.digest if snapshot.exists else vibe_storage.MISSING
        )
    return {
        "team": config["team"],
        "per_workpackage": config["team_per_workpackage"],
    }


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
            "team": config.get("team", vibe_teams.DEFAULT_TEAM),
            "team_per_workpackage": config.get("team_per_workpackage", False),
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
    """Prüft die Team- bzw. Projektauswahl und liefert das wirksame Modell.

    Sobald eine Teamdatei vorhanden ist, ist das Team maßgeblich: Der Agent
    muss Mitglied des für das Projekt gewählten Teams sein, und es gilt dessen
    Modell (Überschreibung, sonst Agentenstandard). Ohne Teamdatei bleibt das
    bisherige Verhalten der Projektauswahl unverändert.
    """
    state = vibe_paths.current().state
    if vibe_teams.configured(state):
        config, _snapshot = project_agents_load(name)
        team_name = vibe_teams.resolve_team_name(state, config["team"], per_workpackage=False)
        agents = _global_agent_map()
        teams = vibe_teams.list_teams(state, list(agents), vibe_agent_name())
        team = next((entry for entry in teams if entry["name"] == team_name), None)
        if team is None:
            raise ValueError("Team '" + team_name + "' ist nicht definiert.")
        if agent not in {entry["name"] for entry in team["agents"]}:
            raise ValueError(
                "Agent '" + agent + "' ist nicht Mitglied des gewählten Teams '" + team_name + "'."
            )
        defaults = {member: (info.get("model") or "") for member, info in agents.items()}
        resolved = vibe_teams.resolve_models(
            team, defaults, vibe_agent_status().get("model", ""), ""
        )
        return resolved["agents"].get(agent, "")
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


def run_agent_default_model(agent):
    """Standardmodell des Agenten aus der systemweiten Agentendatei oder ``""``."""
    if not agent:
        return ""
    return (_global_agent_map().get(agent) or {}).get("model", "")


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


def agent_backup_dir(scope):
    paths = vibe_paths.current()
    return os.path.join(paths.agent_backups, safe(scope))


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


def profiles_load(return_snapshot=False):
    paths = vibe_paths.current()
    snapshot = vibe_storage.read_snapshot(paths.profiles_file)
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
    paths = vibe_paths.current()
    os.makedirs(paths.state, exist_ok=True)
    vibe_storage.write_text(
        paths.profiles_file, json.dumps(d, indent=1, ensure_ascii=False), expected=expected
    )


def profile_backup_dir():
    """Ablage der Sicherungen von profiles.json."""
    return os.path.join(vibe_paths.current().state, "profile-backups")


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


def default_agent():
    """Erster global konfigurierter Agent mit der Rolle coder, sonst leer."""
    for agent, role in profiles_load().get("rollen", {}).items():
        if role == "coder":
            return agent
    return ""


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
        "team": config.get("team", vibe_teams.DEFAULT_TEAM),
        "team_per_workpackage": config.get("team_per_workpackage", False),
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
