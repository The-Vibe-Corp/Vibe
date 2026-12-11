"""Low-Level-Regeln für Agentendateien (Frontmatter und Rechte).

Enthält nur Textverarbeitung: Frontmatter-Parsing, Feld-/Rechte-Rendering und
Validierung. Das Modul bleibt unterhalb von ``vibe_agents`` und importiert es
nicht; ``write_dirs`` und ``NAME_RE`` kommen aus ``vibe_projects``.
"""

import json
import re

from vibe import vibe_opencode
from vibe.vibe_projects import NAME_RE, write_dirs

FRONTMATTER_RE = re.compile(r"---[ \t]*\r?\n(.*?)\r?\n---[ \t]*(?:\r?\n|$)", re.S)

FRONT_KEY_RE = re.compile(r"^([A-Za-z_][A-Za-z0-9_-]*):[ \t]*(.*)$")

AGENT_FIELDS = ("description", "mode", "model", "temperature", "steps")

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

# GH-236/CORE-012: v1 permission blocks can still be migrated to v2, so these
# presets stay until v1 support ends.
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


def _unique_strings(values):
    """Eindeutige, nicht leere Zeichenketten in Eingabereihenfolge."""
    result = []
    for value in values or ():
        text = str(value).strip()
        if text and text not in result:
            result.append(text)
    return result


def assistant_rules(read_paths, write_paths, shell_allow=("vibe *",)):
    """Geordnete v2-Regeln der Assistant-Sandbox (GH-307).

    Lesen ist auf die übergebenen Pfade (und deren Inhalte) begrenzt,
    Shell ausschließlich auf die Allowlist samt ``vibe *``, Schreiben nur
    auf die übergebenen Pfade (Scratch und Ticket-Speicher). Jede Aktion
    beginnt mit einer breiten ``deny``-Regel; Netzzugriff und Subagenten
    bleiben gesperrt. Die statischen Vorlagen :data:`PERMS` bleiben
    unverändert.
    """
    reads = _unique_strings(read_paths)
    writes = _unique_strings(write_paths)
    shell_patterns = _unique_strings(shell_allow)
    if "vibe *" not in shell_patterns:
        shell_patterns.append("vibe *")
    rules = []
    for action in ("read", "glob", "grep"):
        rules.append((action, "*", "deny"))
    for action in ("read", "glob", "grep"):
        for path in reads:
            rules.append((action, path, "allow"))
            rules.append((action, path + "/**", "allow"))
    rules.append(("shell", "*", "deny"))
    for pattern in shell_patterns:
        rules.append(("shell", pattern, "allow"))
    rules.append(("edit", "*", "deny"))
    for path in writes:
        rules.append(("edit", path, "allow"))
        rules.append(("edit", path + "/**", "allow"))
    for action in ("webfetch", "websearch", "subagent"):
        rules.append((action, "*", "deny"))
    return rules


ROLE_NAMES = ("coder", "reviewer", "vibe", "tester", "analyst", "sonstiges", "content-creator")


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
        if value and value not in vibe_opencode.AGENT_MODES:
            raise ValueError("mode muss " + ", ".join(vibe_opencode.AGENT_MODES) + " sein.")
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
        lines.append(f"    {json.dumps(d + '/**', ensure_ascii=False)}: allow")
    lines.append('    "*": deny')
    return lines


def permission_block(perm="lesen", write_dirs=None):
    """v2-Regelblock als Zeichenkette (ohne die Kopfzeile ``permissions:``)."""
    return "\n".join(_rules_lines(_permission_rules(perm, write_dirs)))
