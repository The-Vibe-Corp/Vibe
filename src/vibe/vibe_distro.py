#!/usr/bin/env python3
"""Erkennt die Linux-Distribution und baut passende Installationsbefehle.

Die Erkennung liest ausschließlich ``os-release`` (standardmäßig
``/etc/os-release``) und startet keine Programme. Der Pfad ist injizierbar,
damit Tests simulierte Dateien verwenden können. Die Befehle sind einzelne,
kopierbare Zeilen für den erkannten Paketmanager.
"""

import os
import shlex

DEFAULT_PATH = "/etc/os-release"

# Unveränderliche Systeme erkennt die Karte an diesen Kennungen oder am
# OSTree-Marker (GH-297).
_IMMUTABLE_IDS = {"bazzite", "kinoite", "silverblue", "sericea", "ublue", "ostree"}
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

    Gelesen wird ausschließlich ``os-release`` (``VARIANT_ID``/``ID``) und der
    OSTree-Marker ``/run/ostree-booted``. ``path`` und ``exists`` sind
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
        token = str(values.get(key, "")).strip().lower()
        if token in _IMMUTABLE_IDS:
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
