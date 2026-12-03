"""Schreibrechte, ``write_dirs`` und Sandbox-Werkzeuge (GH-152).

Die Funktionen werden beim Laden von ``bin/vibe`` an dessen
Laufzeit-Namensraum gebunden; dieses Modul importiert ``vibe`` nicht.
"""


def _norm_write_dir(value):
    """Prüft und normalisiert ein erlaubtes Schreibverzeichnis (Quelle: vibe_sandbox)."""
    import vibe_sandbox

    return vibe_sandbox.normalize_dir(value)


def write_dirs_path(name):
    return os.path.join(ppath(name), ".vibe", "permissions.json")


def write_dirs_default(name):
    import vibe_sandbox

    return [
        vibe_sandbox.normalize_dir(vibe_sandbox.WRITE_DIRS_DEFAULT),
        os.path.realpath(ppath(name)),
    ]


def write_dirs_custom(name):
    return os.path.exists(write_dirs_path(name))


def write_dirs(name):
    """Erlaubte Schreibverzeichnisse des Projekts; ohne Datei gelten die Standards."""
    import vibe_sandbox

    return vibe_sandbox.project_write_dirs(ppath(name))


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


def _write_dirs_expectation(name):
    snapshot = vibe_storage.read_snapshot(write_dirs_path(name))
    return snapshot.digest if snapshot.exists else vibe_storage.MISSING


def write_dirs_add(name, path):
    expected = _write_dirs_expectation(name)
    dirs = write_dirs(name)
    target = _norm_write_dir(path)
    if target in dirs:
        raise ValueError("Verzeichnis ist bereits erlaubt: " + target)
    return write_dirs_save(name, dirs + [target], expected=expected)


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


def sandbox_tools_default(typ):
    import vibe_sandbox

    return list(vibe_sandbox.TOOL_DEFAULTS.get(typ, vibe_sandbox.TOOL_DEFAULTS["generic"]))


def sandbox_status(name):
    """Sandbox-Zustand eines Projekts; lesend, ohne Programme zu starten."""
    import vibe_sandbox

    return vibe_sandbox.status(ppath(name))


def sandbox_check(name):
    import vibe_sandbox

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


def sandbox_tools(name, tools):
    import vibe_sandbox

    normalized = vibe_sandbox.normalize_tools(tools)
    set_env_values(name, {"SANDBOX_TOOLS": " ".join(normalized)})
    return sandbox_status(name)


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


def _edit_rules(write_dirs):
    """edit-Regeln mit breiter Deny-Regel zuerst, dann je Verzeichnis allow."""
    rules = [("edit", "*", "deny")]
    for directory in write_dirs or []:
        rules.append(("edit", directory, "allow"))
        rules.append(("edit", directory + "/**", "allow"))
    return rules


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


def edit_permission_lines(write_dirs):
    """v2-YAML-Zeilen für edit-Rechte, die nur die erlaubten Verzeichnisse zulassen."""
    return _rules_lines(_edit_rules(write_dirs))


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


def permission_block(perm="lesen", write_dirs=None):
    """v2-Regelblock als Zeichenkette (ohne die Kopfzeile ``permissions:``)."""
    return "\n".join(_rules_lines(_permission_rules(perm, write_dirs)))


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
