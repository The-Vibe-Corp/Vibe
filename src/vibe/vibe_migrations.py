#!/usr/bin/env python3
"""Einmalige Datenmigrationen des Zustandsordners (GH-257).

Beim Wechsel auf die überarbeitete Team-Funktion entfallen die gespeicherten
Modell-Profile und die zugehörigen Feature-Schalter. Diese Migration räumt den
Altbestand genau einmal auf:

* ``profiles.json`` — alle gespeicherten Profile werden geleert
  (``profile`` → ``{}``, ``aktiv`` → ``"default"``); die Agent→Rollen-Zuordnung
  ``rollen`` bleibt erhalten.
* ``profile-backups`` — alte Profil-Sicherungen werden entfernt.
* ``settings.json`` — nur die veralteten Feature-IDs ``profiles`` und ``teams``
  werden aus ``settings.features`` entfernt; alle übrigen Werte bleiben.

Der Abschluss-Marker ``migrations.json`` verhindert einen zweiten Lauf. Eine
fehlende oder unlesbare Datei führt nie zum Abbruch; geschrieben wird atomar
über die Speicherschicht mit erwarteter Prüfsumme. Beim Import werden keine
Dateien berührt.
"""

import json
import os
import shutil

from vibe import vibe_storage

MIGRATION_ID = "gh257"
MARKER_FILENAME = "migrations.json"
PROFILES_FILENAME = "profiles.json"
SETTINGS_FILENAME = "settings.json"
PROFILE_BACKUP_DIRNAME = "profile-backups"
LEGACY_FEATURE_IDS = ("profiles", "teams")
DEFAULT_ACTIVE_PROFILE = "default"


def _marker_done(state_dir):
    """Wahr, wenn der Marker die Migration bereits als erledigt ausweist."""
    target = os.path.join(state_dir, MARKER_FILENAME)
    try:
        snapshot = vibe_storage.read_snapshot(target)
    except OSError:
        return False
    if not snapshot.exists:
        return False
    try:
        data = json.loads(snapshot.text or "")
    except (ValueError, TypeError, RecursionError):
        return False
    if not isinstance(data, dict):
        return False
    entry = data.get(MIGRATION_ID)
    return isinstance(entry, dict) and entry.get("applied") is True


def _write_marker(state_dir):
    """Schreibt den Abschluss-Marker; ein vorhandener Stand wird ersetzt."""
    target = os.path.join(state_dir, MARKER_FILENAME)
    try:
        snapshot = vibe_storage.read_snapshot(target)
    except OSError:
        snapshot = None
    document = {MIGRATION_ID: {"applied": True}}
    text = json.dumps(document, ensure_ascii=False, indent=2) + "\n"
    if snapshot is None:
        expected = None
    else:
        expected = snapshot if snapshot.exists else vibe_storage.MISSING
    vibe_storage.write_text(target, text, expected=expected)


def _clear_profiles(state_dir):
    """Leert gespeicherte Profile, lässt ``rollen`` und andere Schlüssel stehen."""
    target = os.path.join(state_dir, PROFILES_FILENAME)
    try:
        snapshot = vibe_storage.read_snapshot(target)
    except OSError:
        return
    if not snapshot.exists:
        return
    try:
        data = json.loads(snapshot.text or "")
    except (ValueError, TypeError, RecursionError):
        data = None
    if isinstance(data, dict):
        data["profile"] = {}
        data["aktiv"] = DEFAULT_ACTIVE_PROFILE
        if not isinstance(data.get("rollen"), dict):
            data["rollen"] = {}
    else:
        # Defekter Inhalt wird durch ein gültiges, leeres Profil-Dokument
        # ersetzt; das ist sicherer als eine dauerhaft unlesbare Datei.
        data = {
            "aktiv": DEFAULT_ACTIVE_PROFILE,
            "rollen": {},
            "profile": {},
        }
    text = json.dumps(data, ensure_ascii=False, indent=1) + "\n"
    try:
        vibe_storage.write_text(target, text, expected=snapshot)
    except (OSError, vibe_storage.ConcurrentChangeError):
        pass


def _remove_profile_backups(state_dir):
    """Entfernt das Verzeichnis alter Profil-Sicherungen (best effort)."""
    target = os.path.join(state_dir, PROFILE_BACKUP_DIRNAME)
    try:
        shutil.rmtree(target, ignore_errors=True)
    except OSError:
        pass


def _strip_legacy_features(state_dir):
    """Entfernt nur die veralteten Feature-IDs aus ``settings.features``."""
    target = os.path.join(state_dir, SETTINGS_FILENAME)
    try:
        snapshot = vibe_storage.read_snapshot(target)
    except OSError:
        return
    if not snapshot.exists:
        return
    try:
        data = json.loads(snapshot.text or "")
    except (ValueError, TypeError, RecursionError):
        return
    if not isinstance(data, dict):
        return
    settings = data.get("settings")
    if not isinstance(settings, dict):
        return
    features = settings.get("features")
    if not isinstance(features, dict):
        return
    if not any(feature_id in features for feature_id in LEGACY_FEATURE_IDS):
        return
    for feature_id in LEGACY_FEATURE_IDS:
        features.pop(feature_id, None)
    text = json.dumps(data, ensure_ascii=False, indent=2) + "\n"
    try:
        vibe_storage.write_text(target, text, expected=snapshot)
    except (OSError, vibe_storage.ConcurrentChangeError):
        pass


def apply(state_dir):
    """Führt die einmalige Migration aus.

    Liefert ``{"applied": True}`` beim ersten Lauf und ``{"applied": False}``,
    wenn der Marker die Migration bereits als erledigt ausweist. Ein zweiter
    Lauf verändert keine Datei.
    """
    state_dir = os.fspath(state_dir)
    if _marker_done(state_dir):
        return {"applied": False, "migration": MIGRATION_ID}
    _clear_profiles(state_dir)
    _remove_profile_backups(state_dir)
    _strip_legacy_features(state_dir)
    _write_marker(state_dir)
    return {"applied": True, "migration": MIGRATION_ID}
