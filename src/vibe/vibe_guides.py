#!/usr/bin/env python3
"""Geführte Übergangskarten für Orte außerhalb von Vibe (GH-297).

Die Inhalte der drei Karten liegen als Datenpakete je Sprache unter
``data/guides/<id>.<lang>.json``. Dieses Modul lädt und prüft sie, erkennt die
Plattform für die passenden Befehle, baut kopierbare Paketbefehle und erkennt
den Rückkehrzustand aus OpenCode- und Doctor-Zuständen.

Es werden weder Programme gestartet noch Befehle ausgeführt. Jeder Aufruf ist
lesend; Zugangsdaten, Tokens und Zwischenablageinhalte werden nie gelesen oder
gespeichert.
"""

import json
import os
import platform as _platform
import shlex
from urllib.parse import urlparse

from vibe import vibe_distro, vibe_paths

GUIDES = ("dashboard", "provider", "packages")
LANGS = ("de", "en")
ALLOWED_DOMAINS = (
    "opencode.ai",
    "docs.opencode.ai",
    "git-scm.com",
    "www.python.org",
    "nodejs.org",
)
DISCLAIMER = "Die Anbieterseite kann sich ändern."

# Plattformabschnitte, die eine Karte zwingend für die Befehlsauswahl braucht.
DASHBOARD_PLATFORMS = ("linux", "windows", "macos")
PACKAGES_PLATFORMS = (
    "linux-debian",
    "linux-fedora",
    "linux-arch",
    "linux-suse",
    "linux-immutable",
    "macos",
    "windows",
)

# Werkzeugschlüssel des Setup-Plans -> Systempakete. ``npm`` braucht auf allen
# Linux-Paketmanagern zusätzlich die Node.js-Laufzeit.
_PACKAGE_MAP = {
    "git": ("git",),
    "tmux": ("tmux",),
    "flock": ("util-linux",),
    "curl": ("curl",),
    "bwrap": ("bubblewrap",),
    "npm": ("nodejs", "npm"),
    "python3": ("python3",),
}

# Prüfschlüssel -> Python-Paket. Diese Pakete kommen aus pip, nie aus dem
# Systempaketmanager.
_PYTHON_PACKAGES = {
    "cryptography": "cryptography",
}

_PACKAGE_LABELS = {
    "git": "Git",
    "tmux": "tmux",
    "flock": "util-linux (flock)",
    "curl": "curl",
    "bwrap": "bubblewrap (bwrap)",
    "npm": "Node.js + npm",
    "python3": "Python 3",
    "cryptography": "Python-Paket cryptography",
}

# Hinweise je Befehlsart und Sprache. Ohne sudo bleibt ein
# Paketmanager-Befehl sichtbar, wird aber als nicht ohne Weiteres ausführbar
# gekennzeichnet; Python-Pakete nennen die nutzerlokale Alternative. Interne
# Prüfschlüssel ohne Befehl verweisen auf die Doctor-Prüfzeile.
_NOTES = {
    "de": {
        "no_sudo": (
            "Ohne sudo nicht ausführbar: den Befehl mit Administratorrechten (sudo) ausführen."
        ),
        "user_pip": (
            "Ohne Administratorrechte nutzerlokal installiert (--user); sudo ist nicht nötig."
        ),
        "check_row": ("Kein Paketbefehl: die passende Abhilfe steht in der Doctor-Prüfzeile."),
        "container": (
            "Auf unveränderlichen Systemen im Container installieren (Toolbx oder Distrobox)."
        ),
    },
    "en": {
        "no_sudo": ("Not runnable without sudo: run the command with administrator rights (sudo)."),
        "user_pip": (
            "Installed user-local without administrator rights (--user); sudo is not needed."
        ),
        "check_row": ("No package command: see the Doctor check row for the matching remedy."),
        "container": ("On immutable systems install inside a container (Toolbx or Distrobox)."),
    },
}

_PLATFORM_MANAGERS = {
    "linux-debian": "debian",
    "linux-fedora": "fedora",
    "linux-arch": "arch",
    "linux-suse": "suse",
    "macos": "brew",
    "windows": "winget",
}

_DEBIAN_IDS = {"debian", "ubuntu", "linuxmint", "pop", "raspbian"}
_FEDORA_IDS = {"fedora", "rhel", "centos", "rocky", "almalinux"}
_ARCH_IDS = {"arch", "manjaro", "endeavouros"}
_SUSE_IDS = {"suse", "opensuse", "opensuse-leap", "opensuse-tumbleweed", "sles"}

_PRIVILEGE_NOTES = {
    "de": (
        "Dieser Befehl braucht Administratorrechte. Gib im Terminal dein "
        "Passwort ein, wenn danach gefragt wird."
    ),
    "en": (
        "This command needs administrator rights. Enter your password in the "
        "terminal when prompted."
    ),
}


class GuideError(Exception):
    """Fachlicher Fehler einer Übergangskarte mit stabilem Fehlercode."""

    def __init__(self, code, message):
        super().__init__(message)
        self.code = code
        self.message = message


def _resolved(paths):
    return paths or vibe_paths.current()


def guides_dir(paths=None):
    """Ordner der Kartenpakete: installiert vor Quellbaum (wie ``demo_data``)."""
    resolved = _resolved(paths)
    return resolved.guides_data


def _guide_path(guide_id, lang, paths=None):
    return os.path.join(guides_dir(paths), guide_id + "." + lang + ".json")


def _is_allowed_url(value):
    if not isinstance(value, str) or not value.startswith("https://"):
        return False
    try:
        hostname = urlparse(value).hostname
    except ValueError:
        return False
    return hostname in ALLOWED_DOMAINS


def _is_text(value):
    return isinstance(value, str) and bool(value.strip())


def _entry_problems(label, entry, fields):
    problems = []
    if not isinstance(entry, dict):
        return [label + " muss ein Objekt sein"]
    for field in fields:
        if not _is_text(entry.get(field)):
            problems.append(label + "." + field + " fehlt oder ist leer")
    return problems


def validate(data):
    """Prüft ein Kartenpaket; eine leere Liste bedeutet gültig."""
    if not isinstance(data, dict):
        return ["Kartenpaket muss ein JSON-Objekt sein"]
    problems = []
    if data.get("schema") != 1:
        problems.append("schema muss 1 sein")
    guide_id = data.get("id")
    if guide_id not in GUIDES:
        problems.append("id ist unbekannt: " + repr(guide_id))
    if data.get("lang") not in LANGS:
        problems.append("lang ist unbekannt: " + repr(data.get("lang")))
    stand = data.get("stand")
    if not isinstance(stand, str) or len(stand) != 10 or stand[4] != "-" or stand[7] != "-":
        problems.append("stand muss ein Datum im Format YYYY-MM-DD sein")
    for field in ("title", "why", "duration", "success", "english_only_hint"):
        if not _is_text(data.get(field)):
            problems.append(field + " fehlt oder ist leer")

    steps = data.get("steps")
    if not isinstance(steps, list) or not steps:
        problems.append("steps muss eine nicht leere Liste sein")
    else:
        for index, step in enumerate(steps):
            problems.extend(_entry_problems("steps[" + str(index) + "]", step, ("title", "text")))

    action = data.get("action")
    if not isinstance(action, dict):
        problems.append("action muss ein Objekt sein")
    else:
        kind = action.get("kind")
        if kind not in ("link", "command"):
            problems.append("action.kind muss link oder command sein")
        if not _is_text(action.get("label")):
            problems.append("action.label fehlt oder ist leer")
        if kind == "link" and not _is_allowed_url(action.get("url")):
            problems.append("action.url ist nicht https oder nicht erlaubt")

    problems.extend(_entry_problems("return", data.get("return"), ("label",)))
    problems.extend(_entry_problems("skip", data.get("skip"), ("label", "text")))

    troubleshooting = data.get("troubleshooting")
    if not isinstance(troubleshooting, list) or not troubleshooting:
        problems.append("troubleshooting muss eine nicht leere Liste sein")
    else:
        for index, item in enumerate(troubleshooting):
            problems.extend(
                _entry_problems("troubleshooting[" + str(index) + "]", item, ("title", "text"))
            )

    disclaimer = data.get("disclaimer")
    if data.get("lang") == "de":
        if disclaimer != DISCLAIMER:
            problems.append("disclaimer ist nicht der verbindliche Satz")
    elif data.get("lang") == "en":
        if not _is_text(disclaimer) or disclaimer == DISCLAIMER:
            problems.append("disclaimer fehlt oder ist nicht englisch")

    links = data.get("links")
    if not isinstance(links, list):
        problems.append("links muss eine Liste sein")
    else:
        for index, link in enumerate(links):
            label = "links[" + str(index) + "]"
            problems.extend(_entry_problems(label, link, ("label",)))
            if not _is_allowed_url((link or {}).get("url") if isinstance(link, dict) else None):
                problems.append(label + ".url ist nicht https oder nicht erlaubt")

    platforms = data.get("platforms")
    if platforms is not None:
        if not isinstance(platforms, dict):
            problems.append("platforms muss ein Objekt sein")
        else:
            required = ()
            if guide_id == "dashboard":
                required = DASHBOARD_PLATFORMS
            elif guide_id == "packages":
                required = PACKAGES_PLATFORMS
            for name in required:
                if name not in platforms:
                    problems.append("platforms." + name + " fehlt")
            for name, entry in platforms.items():
                if not isinstance(entry, dict):
                    problems.append("platforms." + name + " muss ein Objekt sein")
                    continue
                for field in ("label", "terminal", "note"):
                    if not _is_text(entry.get(field)):
                        problems.append("platforms." + name + "." + field + " fehlt")
                if guide_id == "dashboard":
                    checklist = entry.get("checklist")
                    if not isinstance(checklist, list) or not checklist:
                        problems.append("platforms." + name + ".checklist fehlt")
                    elif not all(_is_text(item) for item in checklist):
                        problems.append("platforms." + name + ".checklist enthält leere Einträge")
    elif guide_id in ("dashboard", "packages"):
        problems.append("platforms fehlt")

    return problems


def load(guide_id, lang="de", paths=None):
    """Lädt ein geprüftes Kartenpaket oder wirft :class:`GuideError`."""
    if guide_id not in GUIDES:
        raise GuideError("unknown_guide", "Unbekannte Übergangskarte: " + repr(guide_id))
    if lang not in LANGS:
        raise GuideError("unknown_lang", "Unbekannte Sprache: " + repr(lang))
    target = _guide_path(guide_id, lang, paths)
    try:
        with open(target, encoding="utf-8") as handle:
            text = handle.read()
    except FileNotFoundError as error:
        raise GuideError("guide_missing", "Kartenpaket fehlt: " + target) from error
    except OSError as error:
        raise GuideError("guide_invalid", "Kartenpaket ist nicht lesbar: " + str(error)) from error
    try:
        data = json.loads(text)
    except (UnicodeDecodeError, json.JSONDecodeError) as error:
        raise GuideError(
            "guide_invalid", "Kartenpaket ist kein gültiges JSON: " + str(error)
        ) from error
    problems = validate(data)
    if problems:
        raise GuideError("guide_invalid", "Kartenpaket ist ungültig: " + "; ".join(problems))
    return data


def catalog(paths=None):
    """Liste der Karten mit den tatsächlich vorhandenen Sprachen."""
    directory = guides_dir(paths)
    result = []
    for guide_id in GUIDES:
        langs = [
            lang
            for lang in LANGS
            if os.path.isfile(os.path.join(directory, guide_id + "." + lang + ".json"))
        ]
        result.append({"id": guide_id, "langs": langs})
    return result


def _family_from_release(release):
    """Ordnet die Kennungen aus ``os-release`` einer Paketmanager-Familie zu."""
    identifiers = []
    if release.get("ID"):
        identifiers.append(str(release["ID"]).lower())
    identifiers.extend(part.lower() for part in str(release.get("ID_LIKE", "")).split() if part)
    for token in identifiers:
        if token in _DEBIAN_IDS:
            return "debian"
        if token in _FEDORA_IDS:
            return "fedora"
        if token in _ARCH_IDS:
            return "arch"
        if token in _SUSE_IDS or token.startswith("opensuse") or token.startswith("suse"):
            return "suse"
    return None


def _has_ostree_token(release):
    """Erkennt das generische ``ostree``-Token in ``os-release``-Feldern."""
    for key in ("VARIANT_ID", "ID"):
        if str(release.get(key, "")).strip().lower() == "ostree":
            return True
    return any(part.lower() == "ostree" for part in str(release.get("ID_LIKE", "")).split())


def detect_platform(paths=None, system=None, os_release=None, exists=None, env=None):
    """Erkennt die Plattform für die Auswahl der Befehlsabschnitte.

    ``system``, ``os_release``, ``exists`` und ``env`` sind wie bei
    ``scripts/setup-vibe.py::detect_platform`` injizierbar, damit Tests ohne
    echte Systemdateien laufen. ``paths`` bleibt der dokumentierte Standard.
    """
    del paths, env  # Nur zur Vertragssignatur; die Erkennung braucht sie nicht.
    system_name = str(system if system is not None else _platform.system()).lower()
    exists = exists or os.path.exists

    if system_name.startswith("win"):
        return "windows"
    if system_name == "darwin" or system_name.startswith("mac"):
        return "macos"
    if not system_name.startswith("linux"):
        return "other"

    if os_release is None:
        if vibe_distro.is_immutable(exists=exists):
            return "linux-immutable"
        # ``vibe_distro.detect`` liefert teils Aliasse wie ``ubuntu``; dieselbe
        # Familienzuordnung wie beim injizierten Pfad normalisiert sie.
        family = _family_from_release({"ID": vibe_distro.detect()})
    else:
        release = os_release if isinstance(os_release, dict) else {}
        if exists("/run/ostree-booted") or _has_ostree_token(release):
            return "linux-immutable"
        family = _family_from_release(release)

    if family == "debian":
        return "linux-debian"
    if family == "fedora":
        return "linux-fedora"
    if family == "arch":
        return "linux-arch"
    if family == "suse":
        return "linux-suse"
    return "linux-generic"


def _doctor_field(entry, field):
    """Liest ein nicht leeres Textfeld aus einem Doctor-Eintrag."""
    if not isinstance(entry, dict):
        return None
    value = entry.get(field)
    if isinstance(value, str) and value.strip():
        return value
    return None


def package_commands(missing_keys, platform=None, doctor_entries=None, sudo=None, lang="de"):
    """Baut je fehlendem Werkzeug einen kopierbaren Paketbefehl.

    Die Zuordnung ist je Prüfschlüssel und Betriebssystem: Systempakete kommen
    vom Paketmanager, Python-Pakete von ``pip`` (ohne Administratorrechte
    nutzerlokal mit ``--user``) und interne Prüfschlüssel übernehmen die
    ``remediation`` ihrer Doctor-Prüfung. Ohne Befehl trägt ``note`` einen
    Hinweis auf die Prüfzeile. Auf unveränderlichen Systemen gibt es keinen
    kopierbaren Befehl; der Eintrag trägt ``container: True`` und verweist auf
    Toolbx/Distrobox. ``lang`` wählt die Sprache der ``note``-Texte (Fallback
    Deutsch). Der ``no_sudo``-Hinweis erscheint nur bei Befehlen, die
    tatsächlich ``sudo`` benötigen.
    """
    notes = _NOTES.get(lang, _NOTES["de"])
    selected = platform or detect_platform()
    doctor_by_key = {}
    for entry in doctor_entries or []:
        if not isinstance(entry, dict):
            continue
        key = entry.get("key")
        if isinstance(key, str) and key and key not in doctor_by_key:
            doctor_by_key[key] = entry
    resolved_sudo = vibe_distro.sudo_available() if sudo is None else bool(sudo)
    entries = []
    seen = set()
    for key in missing_keys or []:
        key = str(key).strip()
        if not key or key in seen:
            continue
        seen.add(key)
        doctor_entry = doctor_by_key.get(key)
        label = _doctor_field(doctor_entry, "label") or _PACKAGE_LABELS.get(key, key)
        packages = []
        container = False
        if key in _PACKAGE_MAP:
            packages = list(_PACKAGE_MAP[key])
            container = selected == "linux-immutable"
            if container:
                command = None
                label = label + " (Container)"
                note = notes["container"]
            else:
                command = vibe_distro.install_command(
                    packages, manager=_PLATFORM_MANAGERS.get(selected)
                )
                note = "" if resolved_sudo or not _needs_admin(command) else notes["no_sudo"]
        elif key in _PYTHON_PACKAGES:
            command = vibe_distro.pip_install_command(_PYTHON_PACKAGES[key], sudo=resolved_sudo)
            note = "" if resolved_sudo else notes["user_pip"]
        else:
            command = _doctor_field(doctor_entry, "remediation")
            note = "" if command else notes["check_row"]
        category = "system" if (key in _PACKAGE_MAP or _needs_admin(command)) else "user"
        entries.append(
            {
                "key": key,
                "packages": packages,
                "command": command,
                "container": container,
                "label": label,
                "note": note or "",
                "category": category,
            }
        )
    return _dedupe_install_commands(entries)


def _npm_install_family(command):
    """Groups ``npm install -g <pkg> [--prefix <dir>]`` commands.

    Returns ``(family, prefixed)`` or ``None`` when the command is not a
    global npm tool install. The prefix is not part of the family so one
    prefixed and one unprefixed remediation collapse into one record.
    """
    if not isinstance(command, str) or not command.strip():
        return None
    try:
        tokens = shlex.split(command)
    except ValueError:
        return None
    if len(tokens) < 4 or tokens[:3] != ["npm", "install", "-g"]:
        return None
    prefixed = "--prefix" in tokens[3:]
    if prefixed:
        index = tokens.index("--prefix", 3)
        base = tokens[:index]
    else:
        base = tokens
    return " ".join(base), prefixed


def _dedupe_install_commands(entries):
    """Keeps one record per npm tool install, preferring a prefixed variant."""
    result = []
    families = {}
    for entry in entries:
        family = _npm_install_family(entry.get("command"))
        if family is None:
            result.append(entry)
            continue
        base, prefixed = family
        if base not in families:
            families[base] = len(result)
            result.append(entry)
            continue
        index = families[base]
        existing = result[index]
        existing_family = _npm_install_family(existing.get("command"))
        existing_prefixed = bool(existing_family and existing_family[1])
        if prefixed and not existing_prefixed:
            result[index] = entry
    return result


def _needs_admin(command):
    """Meldet, ob ein angezeigter Befehl das Token ``sudo`` enthält."""
    if not isinstance(command, str) or not command.strip():
        return False
    try:
        tokens = shlex.split(command)
    except ValueError:
        return False
    return "sudo" in tokens


def _missing_required_keys(doctor_entries):
    keys = []
    for entry in doctor_entries or []:
        if not isinstance(entry, dict):
            continue
        if entry.get("group") != "required" or entry.get("ok"):
            continue
        key = entry.get("key")
        if isinstance(key, str) and key and key not in keys:
            keys.append(key)
    return keys


def _key_check_result(key_check):
    """Normalisiert den Prüfstand als Ergebniszeichenkette (oder leer)."""
    if isinstance(key_check, dict):
        return str(key_check.get("result") or "").strip().lower()
    if key_check is None:
        return ""
    return str(key_check).strip().lower()


def return_state(guide_id, opencode_letter=None, doctor_entries=None, key_check=None):
    """Erkennt den Rückkehrzustand der Karte nach der externen Aktion."""
    if guide_id == "dashboard":
        return {"state": "open", "code": "dashboard_terminal", "params": {}}
    if guide_id == "provider":
        # GH-373: Das Ergebnis der leichten Schlüsselprüfung hat Vorrang vor
        # dem bloßen Zustandsbuchstaben der OpenCode-Ansicht.
        check = _key_check_result(key_check)
        if check == "rejected":
            return {"state": "blocked", "code": "provider_key_rejected", "params": {}}
        if check in ("unchecked", "pending"):
            return {"state": "open", "code": "provider_key_unchecked", "params": {}}
        letter = str(opencode_letter or "").strip().upper()
        if letter in ("E", "F"):
            return {"state": "done", "code": "provider_connected", "params": {}}
        if letter in ("A", "B", "X"):
            return {
                "state": "blocked",
                "code": "provider_harness_" + letter,
                "params": {},
            }
        return {"state": "open", "code": "provider_key_missing", "params": {}}
    if guide_id == "packages":
        keys = _missing_required_keys(doctor_entries)
        if keys:
            return {
                "state": "open",
                "code": "packages_missing",
                "params": {"keys": keys},
            }
        return {"state": "done", "code": "packages_ok", "params": {}}
    raise GuideError("unknown_guide", "Unbekannte Übergangskarte: " + repr(guide_id))


def _platform_info(data, platform):
    platforms = data.get("platforms") or {}
    if platform in platforms:
        return platforms[platform]
    if str(platform).startswith("linux") and "linux" in platforms:
        return platforms["linux"]
    return None


def _progress_view(progress):
    if not isinstance(progress, dict):
        return {"state": "open", "updated": None}
    state = progress.get("state")
    updated = progress.get("updated")
    return {
        "state": state if state in ("waiting", "skipped") else "open",
        "updated": updated if isinstance(updated, str) else None,
    }


def card(
    guide_id,
    lang,
    paths=None,
    platform=None,
    progress=None,
    opencode_letter=None,
    doctor_entries=None,
    key_check=None,
):
    """Führt Datenpaket, Plattform, Fortschritt und Rückkehrzustand zusammen."""
    data = load(guide_id, lang, paths)
    selected = platform or detect_platform(paths)
    action = dict(data["action"])
    if action.get("kind") == "command":
        missing = _missing_required_keys(doctor_entries)
        action["commands"] = package_commands(
            missing, selected, doctor_entries=doctor_entries, lang=lang
        )
        if any(_needs_admin(entry.get("command")) for entry in action["commands"]):
            action["privilege_note"] = _PRIVILEGE_NOTES.get(lang, _PRIVILEGE_NOTES["de"])
        else:
            # Der Schlüssel bleibt für die Payload-Stabilität erhalten.
            action["privilege_note"] = ""
    return {
        "id": data["id"],
        "lang": data["lang"],
        "platform": selected,
        "title": data["title"],
        "why": data["why"],
        "duration": data["duration"],
        "steps": data["steps"],
        "action": action,
        "success": data["success"],
        "return": data["return"],
        "troubleshooting": data["troubleshooting"],
        "skip": data["skip"],
        "stand": data["stand"],
        "disclaimer": data["disclaimer"],
        "english_only_hint": data["english_only_hint"],
        "links": data["links"],
        "platform_info": _platform_info(data, selected),
        "progress": _progress_view(progress),
        "return_state": return_state(guide_id, opencode_letter, doctor_entries, key_check),
    }
