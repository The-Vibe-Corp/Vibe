"""Schreibrechte, ``write_dirs`` und Sandbox-Werkzeuge.

Die Funktionen beziehen ihren Zustand direkt aus ``vibe_projects``,
``vibe_agent_rules`` und ``vibe_agents``.
"""

import json
import os

from vibe import vibe_storage
from vibe.vibe_agent_rules import (
    _edit_grants_write,
    _edit_rules,
    _rewrite_edit_block,
    _rules_lines,
    agent_validate,
)
from vibe.vibe_agents import agent_backup_dir, agent_dir, agent_path, agent_read
from vibe.vibe_projects import (
    NAME_RE,
    penv,
    ppath,
    project_map,
    ptype,
    set_env_values,
    write_dirs,
)


def _norm_write_dir(value):
    """Prüft und normalisiert ein erlaubtes Schreibverzeichnis (Quelle: vibe_sandbox)."""
    from vibe import vibe_sandbox

    return vibe_sandbox.normalize_dir(value)


def _planned_write_dirs(scope, name, write_dirs):
    """(Pfad, Snapshot, neu) für einen Agenten mit Schreibrecht; sonst None."""
    p = agent_path(scope, name)
    snapshot = vibe_storage.read_snapshot(p)
    if not snapshot.exists:
        raise ValueError("Agent nicht gefunden: " + name)
    old = snapshot.text
    if not _edit_grants_write(old):
        return None
    new = _rewrite_edit_block(old, write_dirs)
    agent_validate(new)
    if not new.endswith("\n"):
        new += "\n"
    return p, snapshot, new


def _write_dirs_expectation(name):
    snapshot = vibe_storage.read_snapshot(write_dirs_path(name))
    return snapshot.digest if snapshot.exists else vibe_storage.MISSING


def apply_write_dirs(scope, name, write_dirs):
    """Schreibt die erlaubten Verzeichnisse in den edit-Block eines Agenten mit Schreibrecht."""
    planned = _planned_write_dirs(scope, name, write_dirs)
    if planned is None:
        return agent_read(scope, name)
    p, snapshot, new = planned
    vibe_storage.write_text_with_backup(
        p, new, agent_backup_dir(scope), label=name, expected=snapshot.digest
    )
    return new


def apply_write_dirs_to_project(name):
    """Aktualisiert alle schreibberechtigten Projektagenten mit der aktuellen Verzeichnisliste."""
    dirs = write_dirs(name)
    folder = agent_dir(name)
    changed = []
    if not os.path.isdir(folder):
        return changed
    planned = []
    for f in sorted(os.listdir(folder)):
        if not f.endswith(".md") or not NAME_RE.match(f[:-3]):
            continue
        item = _planned_write_dirs(name, f[:-3], dirs)
        if item is not None:
            planned.append((f[:-3], item))
    for agent_name, (p, snapshot, new) in planned:
        vibe_storage.write_text_with_backup(
            p, new, agent_backup_dir(name), label=agent_name, expected=snapshot.digest
        )
        changed.append(agent_name)
    return changed


def edit_permission_lines(write_dirs):
    """v2-YAML-Zeilen für edit-Rechte, die nur die erlaubten Verzeichnisse zulassen."""
    return _rules_lines(_edit_rules(write_dirs))


def sandbox_check(name):
    from vibe import vibe_sandbox

    return vibe_sandbox.check(ppath(name))


def sandbox_set(name, enabled):
    if enabled:
        values = {"SANDBOX": "on"}
        if not penv(name).get("SANDBOX_TOOLS"):
            values["SANDBOX_TOOLS"] = " ".join(sandbox_tools_default(ptype(name)))
        set_env_values(name, values)
    else:
        set_env_values(name, {"SANDBOX": "off"})
    return sandbox_status(name)


def sandbox_status(name):
    """Sandbox-Zustand eines Projekts; lesend, ohne Programme zu starten."""
    from vibe import vibe_sandbox

    return vibe_sandbox.status(ppath(name))


def sandbox_prune(dry_run=False):
    """Entfernt verwaiste Sandbox-Zustände registrierter Projekte (AP6).

    ``dry_run`` entfernt nichts und liefert nur die betroffenen Pfade.
    """
    from vibe import vibe_sandbox

    live = [str(path) for path in project_map().values()]
    if dry_run:
        return vibe_sandbox.orphan_state_dirs(live)
    return vibe_sandbox.prune(live)


def sandbox_tools(name, tools):
    from vibe import vibe_sandbox

    normalized = vibe_sandbox.normalize_tools(tools)
    set_env_values(name, {"SANDBOX_TOOLS": " ".join(normalized)})
    return sandbox_status(name)


def sandbox_tools_default(typ):
    from vibe import vibe_sandbox

    return list(vibe_sandbox.TOOL_DEFAULTS.get(typ, vibe_sandbox.TOOL_DEFAULTS["generic"]))


def write_dirs_add(name, path):
    expected = _write_dirs_expectation(name)
    dirs = write_dirs(name)
    target = _norm_write_dir(path)
    if target in dirs:
        raise ValueError("Verzeichnis ist bereits erlaubt: " + target)
    return write_dirs_save(name, dirs + [target], expected=expected)


def write_dirs_custom(name):
    return os.path.exists(write_dirs_path(name))


def write_dirs_default(name):
    from vibe import vibe_sandbox

    return [
        vibe_sandbox.normalize_dir(vibe_sandbox.WRITE_DIRS_DEFAULT),
        os.path.realpath(ppath(name)),
    ]


def write_dirs_path(name):
    return os.path.join(ppath(name), ".vibe", "permissions.json")


def write_dirs_remove(name, path):
    expected = _write_dirs_expectation(name)
    dirs = write_dirs(name)
    target = _norm_write_dir(path)
    if target not in dirs:
        raise ValueError("Verzeichnis ist nicht in der Liste: " + target)
    return write_dirs_save(name, [d for d in dirs if d != target], expected=expected)


def write_dirs_reset(name):
    fp = write_dirs_path(name)
    if os.path.exists(fp):
        os.remove(fp)
    return write_dirs_default(name)


def write_dirs_save(name, paths, expected=None):
    normalized = []
    for value in paths:
        path = _norm_write_dir(value)
        if path not in normalized:
            normalized.append(path)
    fp = write_dirs_path(name)
    os.makedirs(os.path.dirname(fp), exist_ok=True)
    vibe_storage.write_text(
        fp,
        json.dumps({"write_dirs": normalized}, indent=1, ensure_ascii=False) + "\n",
        expected=expected,
    )
    return normalized
