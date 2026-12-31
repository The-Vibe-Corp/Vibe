#!/usr/bin/env python3
"""Erkennt die Linux-Distribution und baut passende Installationsbefehle.

Die Erkennung liest ausschließlich ``os-release`` (standardmäßig
``/etc/os-release``) und startet keine Programme. Der Pfad ist injizierbar,
damit Tests simulierte Dateien verwenden können. Die Befehle sind einzelne,
kopierbare Zeilen für den erkannten Paketmanager.
"""

import os
import platform as _platform
import shlex
import shutil

DEFAULT_PATH = "/etc/os-release"

# Unveränderliche Systeme erkennt die Karte generisch am OSTree-Marker oder
# am ``ostree``-Token in ``os-release`` (GH-297, GH-530).
OSTREE_MARKER = "/run/ostree-booted"

# Distributionen mit demselben Paketmanager werden auf einen stabilen Namen
# abgebildet. ``ID`` und ``ID_LIKE`` werden gemeinsam ausgewertet.
_ALIASES = {
    "debian": "debian",
    "ubuntu": "ubuntu",
    "linuxmint": "debian",
    "pop": "debian",
    "raspbian": "debian",
    "fedora": "fedora",
    "rhel": "fedora",
    "centos": "fedora",
    "rocky": "fedora",
    "almalinux": "fedora",
    "arch": "arch",
    "manjaro": "arch",
    "endeavouros": "arch",
    "suse": "suse",
    "opensuse": "suse",
    "opensuse-leap": "suse",
    "opensuse-tumbleweed": "suse",
    "sles": "suse",
}

_MANAGERS = {
    "debian": "sudo apt-get install -y",
    "ubuntu": "sudo apt-get install -y",
    "fedora": "sudo dnf install -y",
    "arch": "sudo pacman -S --noconfirm",
    "suse": "sudo zypper install -y",
    # Außerhalb von Linux nennt die Übergangskarte den passenden Manager.
    "brew": "brew install",
    "winget": "winget install",
}


def _parse_os_release(text):
    """Liest einfache ``KEY=VALUE``-Zeilen; Anführungszeichen werden entfernt."""
    values = {}
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
            value = value[1:-1]
        values[key] = value
    return values


def _match(value):
    """Ordnet eine Kennung einer unterstützten Distribution zu."""
    token = str(value or "").strip().lower()
    if not token:
        return None
    if token in _ALIASES:
        return _ALIASES[token]
    for prefix in ("opensuse", "suse"):
        if token.startswith(prefix):
            return "suse"
    return None


def detect(path=DEFAULT_PATH):
    """Liefert ``debian``/``fedora``/``arch``/``suse`` oder ``unknown``."""
    try:
        with open(path, encoding="utf-8") as handle:
            values = _parse_os_release(handle.read())
    except (OSError, UnicodeDecodeError):
        return "unknown"
    for key in ("ID", "ID_LIKE"):
        for token in str(values.get(key, "")).split():
            found = _match(token)
            if found:
                return found
    return "unknown"


def is_immutable(path=None, exists=None):
    """Erkennt ein unveränderliches Root-Dateisystem (GH-297).

    Gelesen wird ausschließlich ``os-release`` (``VARIANT_ID``/``ID``/``ID_LIKE``)
    und der OSTree-Marker ``/run/ostree-booted``. ``path`` und ``exists`` sind
    injizierbar; es werden keine Programme gestartet.
    """
    target = DEFAULT_PATH if path is None else path
    exists = exists or os.path.exists
    if exists(OSTREE_MARKER):
        return True
    try:
        with open(target, encoding="utf-8") as handle:
            values = _parse_os_release(handle.read())
    except (OSError, UnicodeDecodeError):
        return False
    for key in ("VARIANT_ID", "ID"):
        if str(values.get(key, "")).strip().lower() == "ostree":
            return True
    for token in str(values.get("ID_LIKE", "")).split():
        if token.strip().lower() == "ostree":
            return True
    return False


def install_command(packages, path=None, manager=None):
    """Baut einen kopierbaren Installationsbefehl für die erkannte Distribution.

    ``manager`` wählt den Paketmanager ausdrücklich (z. B. ``debian`` oder
    ``brew``); ohne Angabe entscheidet ``os-release`` wie bisher.
    """
    names = [str(package).strip() for package in packages or [] if str(package).strip()]
    packages = " ".join(shlex.quote(name) for name in names)
    if manager is None:
        distro = detect(DEFAULT_PATH if path is None else path)
        prefix = _MANAGERS.get(distro)
    else:
        prefix = _MANAGERS.get(str(manager).strip().lower())
    if not prefix:
        # Unbekannte Distribution: kein falscher Paketmanager, aber ein
        # nicht leerer Hinweis mit den benötigten Paketen.
        return "# Distribution nicht erkannt; bitte manuell installieren: " + packages
    return (prefix + " " + packages).strip()


def sudo_available(system=None, which=None, euid=None):
    """Meldet, ob ``sudo`` auf diesem System verfügbar wäre.

    Vibe führt ``sudo`` nicht aus; geprüft wird ausschließlich die
    Anwesenheit des Befehls. Unter Linux gilt sudo als verfügbar, wenn das
    Binary vorhanden oder der Prozess root ist. Außerhalb von Linux (Windows,
    macOS) gibt es kein sudo-Konzept der Übergangskarte, dort ist der Wert
    immer wahr. ``system``, ``which`` und ``euid`` sind injizierbar, damit
    Tests ohne echten Systemzustand laufen.
    """
    system_name = str(system if system is not None else _platform.system()).lower()
    if not system_name.startswith("linux"):
        return True
    which = which or shutil.which
    uid = euid
    if uid is None:
        geteuid = getattr(os, "geteuid", None)
        uid = geteuid() if geteuid is not None else 0
    if uid == 0:
        return True
    return bool(which("sudo"))


def pip_install_command(package, sudo=None):
    """Baut den pip-Befehl für ein Python-Paket.

    Python-Pakete kommen nie aus dem Systempaketmanager. Ohne
    Administratorrechte entsteht die nutzerlokale ``--user``-Variante;
    ``sudo=None`` erkennt die Verfügbarkeit über :func:`sudo_available`.
    """
    name = shlex.quote(str(package).strip())
    if sudo is None:
        sudo = sudo_available()
    parts = ["python3", "-m", "pip", "install"]
    if not sudo:
        parts.append("--user")
    parts.append(name)
    return " ".join(parts)
