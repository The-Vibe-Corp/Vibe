#!/usr/bin/env python3
"""Universeller, interaktiver Setup für vibe.

Aufruf:
    python3 scripts/setup-vibe.py
    py -3 scripts\\setup-vibe.py            (Windows)

Der Setup erkennt Linux (Ubuntu/Debian, Fedora, Arch), Container
(Docker/Podman/Toolbx/Distrobox) und Windows. Er prüft die benötigten
Werkzeuge, bietet deren Installation über den vorhandenen Paketmanager an,
installiert die vibe-Programmdateien und kann eine bestehende Installation
wiederverwenden, ohne Laufzeitdaten oder persönliche Einstellungen zu
überschreiben.

Nur Python-Standardbibliothek. Es werden keine Projektbefehle, Modellaufrufe
oder Router-Aktionen ausgeführt.

Seit V-018 kennt der Setup zusätzlich Vorschau, Versionskennung, Sicherung,
Rollback und Uninstall. Eine Aktualisierung wird nur ausgeführt, wenn kein
Agentenlauf aktiv ist; mit ``--force`` lässt sich diese Sperre ausdrücklich
aufheben. Laufzeitdaten, persönliche Konfiguration, Sicherungen und Projekte
werden weder beim Update noch beim Uninstall entfernt.
"""
import argparse
import hashlib
import json
import os
import platform as _platform
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

KIT = Path(__file__).resolve().parent.parent
MIN_PYTHON = (3, 8)
if str(KIT / "src") not in sys.path:
    sys.path.insert(0, str(KIT / "src"))
from vibe import vibe_harness, vibe_paths, vibe_ui_config  # noqa: E402 - KIT/src nach sys.path

LAUNCHER_FILES = (
    "vibe",
    "vibe-run.sh",
    "vibe-web.py",
)
PACKAGE_FILES = (
    "__init__.py",
    "output.py",
    # GH-238: gemeinsamer HTTP-Client für den lokalen opencode-Server.
    "opencode_client.py",
    "vibe_runner.py",
    "vibe_runner_git.py",
    "vibe_runner_tmux.py",
    "vibe_harness.py",
    "vibe_keys.py",
    "vibe_gates.py",
    "vibe_runs.py",
    "vibe_packages.py",
    # GH-278: Support-Chat als eigenes Backend-Modul hinter /api/chat.
    "vibe_chat.py",
    "vibe_web.py",
    "vibe_mcp.py",
    "vibe_opencode.py",
    "vibe_models.py",
    # GH-185: Modell-Laufzeit, Kosten und Git-Domäne aus dem Kern ausgelagert.
    "vibe_costs.py",
    # GH-291: Distribution und Paketmanager für Doctor-Abhilfen.
    "vibe_distro.py",
    "vibe_git.py",
    # GH-297: Datenpakete der geführten Übergangskarten und ihre Prüfung.
    "vibe_guides.py",
    "vibe_sandbox.py",
    "vibe_paths.py",
    "vibe_ui_config.py",
    "vibe_migrations.py",
    "vibe_settings.py",
    "vibe_setup.py",
    # GH-512: Fortschritts-/Zustandsverwaltung des Erststart-Assistenten, von
    # vibe_setup und vibe_projects gemeinsam ohne Importzyklus genutzt.
    "vibe_setup_state.py",
    # GH-315: Anbieterkatalog des OpenCode-Schritts aus models.dev-Cache mit Fallback.
    "vibe_providers.py",
    # GH-290: Zustand und Aktionen des OpenCode-Schritts im Erststart-Assistenten.
    "vibe_setup_opencode.py",
    # GH-339: Vibe-Agent-Schritt des Erststart-Assistenten.
    "vibe_setup_vibe_agent.py",
    "vibe_storage.py",
    "vibe_teams.py",
    "vibe_tickets.py",
    "vibe_usage.py",
    "vibe_guide.py",
    # GH-293: Klartext-Ergebnis je Arbeitspaket (deterministische Karte + Entwurf).
    "vibe_results.py",
    # GH-295: Lesbares Demo-Projekt ohne Modellzugang.
    "vibe_demo.py",
    "vibe_questions.py",
    "vibe_autonomous.py",
    "vibe_cli.py",
    # GH-184: Parser/Renderer/Handler der drei großen CLI-Befehle.
    "vibe_cli_github.py",
    "vibe_cli_run.py",
    "vibe_cli_sessions.py",
    "vibe_cli_usage.py",
    "vibe_permissions.py",
    "vibe_projects.py",
    # GH-185: Agentenregeln und Agentenverwaltung als eigene Domänenmodule.
    "vibe_agent_rules.py",
    "vibe_agents.py",
    # GH-307: Sandbox-Kontext und Auditprotokoll des unabhängigen Assistant.
    "vibe_assistant.py",
    "vibe_audit.py",
    "vibe_tmux.py",
    "vibe_services.py",
    "vibe_github.py",
    "vibe_remote.py",
    "vibe_issues.py",
    # GH-272: Prüf-Makros und KI-Hilfe der Projekt-Einstellungen.
    "vibe_verify_scripts.py",
    "vibe_verify_ai.py",
)
WEB_FILES = (
    "index.html", "i18n.js",
    # Design-System und Ansichtsdateien der Oberfläche. Die Freigabeliste
    # bleibt ausdrücklich — es gibt keinen Wildcard-Zugriff.
    "nova.css", "nova-core.js", "nova-setup.js", "nova-home.js",
    "nova-project.js", "nova-output.js", "nova-agents.js",
    "nova-activity.js", "nova-settings.js", "nova-settings-teams.js",
    # F34: Auswertungen (WP3 ersetzt den Platzhalter inhaltlich).
    "nova-evals.js",
    # F33: Combobox-Widget und Logo/Favicon (auch als /static/vibe.svg ausgeliefert).
    "nova-widgets.js", "vibe.svg",
    # GH-294: Begriffshilfe mit Glossardaten und Glossarseite sowie die
    # Fehlerkarten mit stabilen Fehlerklassen.
    "nova-glossary.js", "nova-errors.js",
    # GH-295: Demo-Knopf, Tour und schreibgeschützte Demo-Aktionen.
    "nova-demo.js",
    # ES-Module der Sprachdateien und der aufgeteilten Nova-Dateien.
    "i18n-core.js", "i18n-en-1.js", "i18n-en-2.js", "i18n-de-1.js", "i18n-de-2.js",
    "nova-core-base.js", "nova-core-shell.js",
    "nova-project-core.js", "nova-project-list.js", "nova-project-actions.js",
    "nova-project-status.js", "nova-project-detail.js", "nova-project-verify.js",
    "nova-settings-base.js", "nova-models.js", "nova-settings-mcp.js",
    "nova-chat.js",
    "nova-boot.js",
)
RUNTIME_FILES = ("vibe.json", "models.json", "profiles.json", "costs.json")
VERSION_FILE = "VERSION"
VERSION_META = "version.json"
BACKUP_META = "backup.json"
UNINSTALL_BACKUP_PREFIX = "backup-uninstall-"
UNKNOWN_VERSION = "unbekannt"
LIVE_RUN_STATES = ("starting", "running")
OFFICIAL_OPENCODE = "https://opencode.ai/docs/"
OPENCODE_NPM_PACKAGE = "@opencode/cli"
OFFICIAL_PI = "https://pi.dev/docs/latest"
PI_NPM_PACKAGE = "@earendil-works/pi-coding-agent"
PI_NODE_MINIMUM = "22.19"
BAD_TARGETS = {
    "/", "/usr", "/etc", "/bin", "/sbin", "/lib", "/lib64", "/proc", "/sys",
    "/dev", "/boot", "/root", "/run", "/var", "/tmp", "/home", "/opt", "/mnt",
    "/media",
}
DEBIAN_IDS = {"ubuntu", "debian", "linuxmint", "pop", "elementary", "zorin", "kali", "neon"}
FEDORA_IDS = {"fedora", "rhel", "centos", "rocky", "almalinux"}
ARCH_IDS = {"arch", "manjaro", "endeavouros", "cachyos", "garuda"}

# GH-296: Sprache und dokumentierter Workspace-Standard.
SUPPORTED_LANGUAGES = ("de", "en")
DEFAULT_LANGUAGE = "en"
DEFAULT_WORKSPACE_NAME = "vibe-workspace"
START_TIMEOUT_SECONDS = 30
START_INTERVAL_SECONDS = 0.5
# Begrenzte Anzahl Versuche statt echter Zeitmessung: Der Test injiziert ein
# schlafendes sleep(), damit ein nicht bereites Dashboard den Lauf nicht
# blockiert; im Betrieb ergibt das rund 30 Sekunden Wartezeit.
START_ATTEMPTS = max(1, int(START_TIMEOUT_SECONDS / START_INTERVAL_SECONDS))

# Kleiner Meldungskatalog für die Laufzeitausgabe. Befehle, Pfade und
# Produktnamen bleiben unübersetzt; Platzhalter werden mit str.format gefüllt.
MESSAGES = {
    "de": {
        "banner": "vibe-Setup",
        "detected": "Erkannt: {label}",
        # GH-297: Gerüst des geführten Übergangs vor dem Dashboard. Die
        # Karteninhalte selbst stehen in data/guides/dashboard.de.json.
        "guide_header": "Geführter Einstieg vor dem Dashboard",
        "guide_why": "Warum: {text}",
        "guide_duration": "Dauer: {text}",
        "guide_platform": "Dein Betriebssystem: {label}",
        "guide_terminal": "Terminal: {terminal} – {note}",
        "guide_checklist_header": "Checkliste:",
        "guide_checklist_item": "  [ ] {text}",
        "guide_action": "Aktion: {label} ({url})",
        "guide_install_command": "Installationsbefehl (kopierbar): {command}",
        "guide_success": "Woran du es erkennst: {text}",
        "guide_return": (
            "Rückkehr: Am Ende startet der Installer Vibe und öffnet den Browser; "
            "damit endet der Terminal-Teil."
        ),
        "guide_troubleshooting_header": "Wenn es hakt:",
        "guide_troubleshooting_item": "  - {title}: {text}",
        "guide_stand": "Stand: {stand}; {disclaimer}",
        "container_note": "Umgebung: Container; Installation erfolgt im Container.",
        "wsl_note": "Umgebung: Windows-Subsystem für Linux (WSL).",
        "immutable_note": "Hinweis: Unveränderliches System; Systempakete werden nicht auf dem Host installiert.",
        "python_too_old": (
            "FEHLER: Python 3.8 oder neuer wird benötigt. "
            "Bitte Python aktualisieren und den Setup erneut ausführen."
        ),
        "non_interactive_requires_yes": (
            "FEHLER: Ohne Terminal ist kein interaktiver Setup möglich. "
            "Nutze --yes (optional mit --install-deps)."
        ),
        "error": "FEHLER: {text}",
        "workspace_prompt": "Workspace (Projektordner) [{default}]: ",
        "install_prompt": "Installationsort (Programme, Vorlagen, Einstellungen) [{default}]: ",
        "logs_prompt": "Logverzeichnis (Logs, Laufzeitzustand) [{default}]: ",
        "data_prompt": "Datenablage (lokale Git-Repos) [{default}]: ",
        "default_workspace_note": (
            "Hinweis: VIBE ist nicht gesetzt; der Standard-Workspace {path} wird verwendet. "
            "Setze VIBE=<Pfad>, um einen anderen Workspace zu wählen."
        ),
        "workspace_label": "Workspace:        {path}",
        "install_label": "Installationsort: {path}",
        "logs_label": "Logverzeichnis:   {path}",
        "data_label": "Datenablage:      {path}",
        "guard_running_install": (
            "Schutz der laufenden Instanz: Für --update auf dieses Installationsziel "
            "ist eine autorisierte Quelle nötig. --source <verzeichnis> angeben oder "
            "mit --install ein eigenes Ziel verwenden."
        ),
        "backup_requires_rollback": "FEHLER: --backup ist nur zusammen mit --rollback zulässig.",
        "rollback_dry_run": "(dry-run) Rollback aus {name}; es wird nichts geändert.",
        "rollback_in_use": "FEHLER: Die Installation wird gerade verwendet; nichts zurückgerollt.",
        "rollback_force_hint": "Beende die Läufe/Sitzungen oder nutze --force für einen bewussten Rollback.",
        "rollback_failed": "FEHLER: Rollback fehlgeschlagen: {error}",
        "rollback_done": "Rollback: {name}",
        "restored_count": "Wiederhergestellt: {count} Datei(en)",
        "removed_new": "Entfernt (neu seit dem Update): {count} Datei(en)",
        "uninstall_dry_run_head": "(dry-run) Uninstall würde {count} Datei(en)/Bereich(e) entfernen:",
        "uninstall_templates_note": "(dry-run) Angepasste Vorlagen würden vorher gesichert.",
        "uninstall_runtime_note": "(dry-run) Laufzeitdaten, Sicherungen und Projekte bleiben erhalten.",
        "uninstall_requires_yes": (
            "FEHLER: Uninstall löscht Programmdateien; ohne Terminal ist --yes erforderlich."
        ),
        "uninstall_prompt": "Programmdateien entfernen? Laufzeitdaten und Projekte bleiben erhalten. [j/N]: ",
        "uninstall_cancelled": "Uninstall abgebrochen; nichts geändert.",
        "uninstall_in_use": "FEHLER: Die Installation wird gerade verwendet; nichts entfernt.",
        "uninstall_force_hint": "Beende die Läufe/Sitzungen oder nutze --force für ein bewusstes Entfernen.",
        "uninstall_failed": "FEHLER: Uninstall fehlgeschlagen: {error}",
        "uninstall_missing": "Keine Installation gefunden; nichts entfernt.",
        "uninstall_done": "Uninstall: {count} Datei(en)/Bereich(e) entfernt.",
        "templates_backed_up": "Vorlagen gesichert: {path}",
        "launcher_removed": "Startbefehl entfernt: {path}",
        "kept": "Erhalten: {names}",
        "projects_untouched": "Projekte und Laufzeitdaten wurden nicht verändert.",
        "harness_prompt": "Harness für Agentenläufe: OpenCode [opencode]: ",
        "harness_prereq": (
            "Voraussetzungen für OpenCode:\n"
            f"  npm install -g {OPENCODE_NPM_PACKAGE}\n"
            "  Modell-Provider oder OAuth-Anmeldung über `vibe models`."
        ),
        "harness_label": "Harness: {harness}",
        "existing_found": (
            "Bestehende Installation gefunden: {launchers}/{total_launchers} Launcher, "
            "{packages}/{total_packages} Paketmodule, Laufzeitdaten: {runtime}"
        ),
        "existing_prompt": (
            "Bestehende Installation [w]iederverwenden, [a]ktualisieren oder [q] abbrechen? [w]: "
        ),
        "setup_cancelled": "Setup abgebrochen; nichts geändert.",
        "unknown_choice": "Unbekannte Auswahl; Setup abgebrochen.",
        "tools_header": "Werkzeuge:",
        "tool_present": "  OK    {name:<8} {why}",
        "tool_missing": "  FEHLT {name:<8} {why}",
        "tool_hint": "        -> {hint}",
        "install_commands_header": "Sammelbefehl (kopierbar):",
        "install_commands_no_privileges": (
            "Hinweis: Keine root/sudo-Rechte erkannt; die Befehle gegebenenfalls "
            "mit sudo ausführen."
        ),
        "dry_run_harness_hint": "Harness-Hinweis: {hint}",
        "dry_run_harness_official": "Harness offiziell: {official}",
        "dry_run_harness_install": "(dry-run) Harness einrichten: {command}",
        "dry_run_profile_kept": (
            "(dry-run) profiles.prod bleibt unverändert: die Konfiguration zeigt auf "
            "die Installation {path}; --set-default setzt sie auf dieses Ziel."
        ),
        "dry_run_config": (
            "(dry-run) Konfiguration {path}: profiles.prod.workspace={workspace}, "
            "install={install}, runtime={logs}, data={data}"
        ),
        "dry_run_tail": (
            "(dry-run) Ziel: {target}; Workspace: {workspace}; Logs: {logs}; "
            "Daten: {data}; Modus: {mode}; es wird nichts geändert."
        ),
        "in_use_update": "FEHLER: Die Installation wird gerade verwendet; nichts geändert.",
        "update_force_hint": "Beende die Läufe/Sitzungen oder nutze --force für eine bewusste Aktualisierung.",
        "install_deps_prompt": "Fehlende Abhängigkeiten jetzt installieren? [j/N]: ",
        "no_privileges": (
            "Keine Installationsrechte (root/sudo) für den Paketmanager; "
            "bitte die Hinweise oben befolgen."
        ),
        "executing": "Führe aus: {command}",
        "command_timeout": "FEHLER: {program} hat nach 30 Minuten nicht geendet.",
        "command_start_error": "FEHLER beim Start von {program}: {error}",
        "command_failed": "FEHLER: {program} endete mit Code {code}",
        "command_failed_detail": "FEHLER: {program} endete mit Code {code}: {detail}",
        "register_prompt": "Vorhandene Projektordner registrieren? [J/n]: ",
        "install_failed": "FEHLER: Installation fehlgeschlagen: {error}",
        "restore_failed": "FEHLER: Wiederherstellung fehlgeschlagen: {error}",
        "install_aborted_restored": (
            "FEHLER: Installation abgebrochen, vorheriger Stand wiederhergestellt: {error}"
        ),
        "install_aborted_nothing": "FEHLER: Installation abgebrochen; nichts geändert: {error}",
        "harness_save_failed": "FEHLER: Harness-Auswahl konnte nicht gespeichert werden: {error}",
        "config_not_changed": (
            "Konfiguration nicht geändert: profiles.prod zeigt auf die Installation {install}. "
            "Mit --set-default oder über die Umgebungsvariablen "
            "VIBE/VIBE_INSTALL/VIBE_RUNTIME/VIBE_DATA lässt sie sich auf dieses Ziel umstellen."
        ),
        "config_fallback": (
            "Setze stattdessen VIBE={workspace}, VIBE_INSTALL={install}, "
            "VIBE_RUNTIME={logs} und VIBE_DATA={data} in deiner Shell-Umgebung."
        ),
        "config_updated": "Konfiguration: {path} (profiles.prod: workspace/install/runtime/data)",
        "config_backup": "Vorherige Konfiguration gesichert: {path}",
        "env_override": (
            "Hinweis: {variable}={value} überschreibt die Konfiguration; "
            "Variable anpassen oder entfernen."
        ),
        "warning": "Hinweis: {text}",
        "install_summary": "Installation: {copied} Datei(en) kopiert, {skipped} unverändert.",
        "version_line": "Version: {version}",
        "backup_line": "Sicherung: {path} ({count} Datei(en))",
        "launcher_line": "Startbefehl: {path}",
        "launcher_backup_line": "Vorheriger Startbefehl gesichert: {path}",
        "projects_line": "Projekte registriert: {count}",
        "projects_created": " (neu: {names})",
        "check_failed": "Prüfung fehlgeschlagen: {label} -> {hint}",
        "incomplete": "Unvollständig: folgende Werkzeuge fehlen noch: {names}",
        "incomplete_hint": "Bitte die Hinweise oben befolgen und den Setup erneut ausführen.",
        "incomplete_harness_warning": (
            "Hinweis: Diese Harness-Werkzeuge fehlen noch: {names}; das Dashboard "
            "startet trotzdem. Der Setup-Assistent kann OpenCode später installieren."
        ),
        "npm_prefix_note": (
            "Hinweis: Der globale npm-Prefix ist nicht beschreibbar; OpenCode wird "
            "nutzerlokal unter {path} installiert."
        ),
        "npm_prefix_prompt": "OpenCode nutzerlokal unter {path} installieren? [j/N]: ",
        "npm_prefix_declined": (
            "Nutzerlokale Installation abgelehnt; die npm-Werkzeuge werden nicht installiert."
        ),
        "skipped_deps": "Hinweis: Werkzeuge übersprungen (--skip-deps): {names}",
        "completion": "Fertig. Vibe ist eingerichtet.",
        "next_steps": "Nächste Schritte: vibe list | vibe doctor | vibe ui",
        "next_steps_launcher": (
            "Nächste Schritte: {quoted} list | {quoted} doctor | {quoted} ui"
        ),
        "path_hint": (
            "Hinweis: {directory} ist nicht im PATH. Für diese Shell sofort: "
            "export PATH={quoted}:\"$PATH\"; dauerhaft in ~/.profile oder "
            "~/.bashrc ergänzen. Das gilt genauso für Befehle, die "
            "pip install --user in ~/.local/bin ablegt."
        ),
        "windows_note": (
            "Windows-Hinweis: Agentenläufe benötigen tmux und flock. "
            "Nutze dafür WSL2 oder Docker und führe den Setup dort erneut aus."
        ),
        "start_running": "Dashboard wird gestartet ...",
        "start_failed": "Dashboard-Start fehlgeschlagen: {detail}",
        "start_not_ready": "Das Dashboard ist nach {seconds} Sekunden nicht bereit.",
        "start_ready": "Dashboard bereit: {url}",
        "start_manual": "Bitte die Einrichtung manuell im Browser öffnen: {url}",
        "dep_why_git": "Projektverwaltung, Status und Nachweise",
        "dep_why_tmux": "Agentenläufe, Dashboard und opencode-Server",
        "dep_why_flock": "Durchgangssperre für parallele Läufe",
        "dep_why_curl": "Health-Checks und Netzzugriffe",
        "dep_why_opencode": "Agentenläufe und Modellzugriff (Harness opencode)",
        "dep_why_node": "Laufzeit für Pi (mindestens " + PI_NODE_MINIMUM + ")",
        "dep_why_pi": "Agentenläufe mit dem Harness Pi",
        "hint_windows_wsl": (
            "Unter Windows nur über WSL2 oder Docker verfügbar. "
            "Native Windows-Installationen können vibe-Dateien nutzen, "
            "aber keine tmux-Agentenläufe starten."
        ),
        "hint_windows_pi": (
            "Pi benötigt Node.js " + PI_NODE_MINIMUM + "+. Offiziell: "
            + OFFICIAL_PI + " (kein automatisches Netzskript)."
        ),
        "hint_opencode_official": (
            "Bitte offiziell installieren: " + OFFICIAL_OPENCODE + " (kein automatisches Netzskript)."
        ),
        "hint_immutable": (
            "Unveränderliches System (ostree): nicht auf dem Host schichten, sondern im "
            "Container ausführen (im Quellordner: distrobox enter <name> -- "
            "python3 scripts/setup-vibe.py)."
        ),
        "hint_pi": (
            "Pi benötigt Node.js " + PI_NODE_MINIMUM + "+. Offiziell: "
            + OFFICIAL_PI + " (kein automatisches Netzskript)."
        ),
        "hint_manual": "Kein Paket für diese Plattform bekannt; bitte manuell installieren.",
        "help_description": (
            "Interaktiver Setup für vibe (Linux, Container und Windows); Workspace, "
            "Installationsort, Logverzeichnis und Datenablage sind getrennt."
        ),
        "help_version": "Version des Quellstands anzeigen",
        "help_vibe": "Workspace (Projektordner, entspricht VIBE; Standard: ~/" + DEFAULT_WORKSPACE_NAME + ")",
        "help_install": "Installationsort (Programme, Vorlagen, Einstellungen; Standard: <Workspace>/_toolchain)",
        "help_logs": "Log- und Laufzeitverzeichnis (entspricht VIBE_RUNTIME; Standard: <Workspace>/_logs)",
        "help_data": "Datenablage für lokale Git-Repos (entspricht VIBE_DATA; Standard: <Workspace>/_data)",
        "help_source": "autorisiertes Quellverzeichnis für --update (Kit aus diesem Checkout)",
        "help_reuse": "bestehende Installation wiederverwenden",
        "help_update": "Programmdateien aktualisieren (mit Sicherung)",
        "help_rollback": "letzte Sicherung wiederherstellen",
        "help_uninstall": "Programmdateien entfernen; Nutzerdaten bleiben",
        "help_backup": "Sicherung für --rollback (Standard: jüngste)",
        "help_force": "Aktualisierung trotz laufendem Agentenlauf",
        "help_yes": "ohne Rückfragen (Standardwerte verwenden)",
        "help_set_default": (
            "profiles.prod auf dieses Ziel setzen, auch wenn die Konfiguration "
            "auf eine andere Installation zeigt"
        ),
        "help_install_deps": "fehlende Werkzeuge ohne Rückfrage installieren",
        "help_skip_deps": "keine Werkzeuge installieren oder abfragen",
        "help_dry_run": "Vorschau anzeigen, nichts schreiben oder ausführen",
        "help_no_register": "Projektordner nicht registrieren",
        "help_no_launcher": "keinen Startbefehl anlegen",
        "help_no_start": "Dashboard und Browser nach der Installation nicht starten",
        "help_harness": "Harness für Agentenläufe (Standard: gespeicherte Auswahl, sonst opencode)",
        "help_lang": "Sprache für Installer-Ausgabe und Dashboard (de oder en; Standard: LANG/LC_ALL, sonst Englisch)",
    },
    "en": {
        "banner": "vibe setup",
        "detected": "Detected: {label}",
        # GH-297: chrome for the guided transition before the dashboard. The
        # card content itself lives in data/guides/dashboard.en.json.
        "guide_header": "Guided start before the dashboard",
        "guide_why": "Why: {text}",
        "guide_duration": "Duration: {text}",
        "guide_platform": "Your operating system: {label}",
        "guide_terminal": "Terminal: {terminal} – {note}",
        "guide_checklist_header": "Checklist:",
        "guide_checklist_item": "  [ ] {text}",
        "guide_action": "Action: {label} ({url})",
        "guide_install_command": "Install command (copyable): {command}",
        "guide_success": "How you recognize success: {text}",
        "guide_return": (
            "Return: at the end the installer starts Vibe and opens your browser; "
            "the terminal part ends there."
        ),
        "guide_troubleshooting_header": "If something goes wrong:",
        "guide_troubleshooting_item": "  - {title}: {text}",
        "guide_stand": "As of: {stand}; {disclaimer}",
        "container_note": "Environment: container; installation runs inside the container.",
        "wsl_note": "Environment: Windows Subsystem for Linux (WSL).",
        "immutable_note": "Note: immutable system; system packages are not layered on the host.",
        "python_too_old": (
            "ERROR: Python 3.8 or newer is required. "
            "Please update Python and run the setup again."
        ),
        "non_interactive_requires_yes": (
            "ERROR: Without a terminal no interactive setup is possible. "
            "Use --yes (optionally with --install-deps)."
        ),
        "error": "ERROR: {text}",
        "workspace_prompt": "Workspace (project folder) [{default}]: ",
        "install_prompt": "Install location (programs, templates, settings) [{default}]: ",
        "logs_prompt": "Log directory (logs, runtime state) [{default}]: ",
        "data_prompt": "Data location (local Git repositories) [{default}]: ",
        "default_workspace_note": (
            "Note: VIBE is not set; the standard workspace {path} is used. "
            "Set VIBE=<path> to choose a different workspace."
        ),
        "workspace_label": "Workspace:        {path}",
        "install_label": "Install location: {path}",
        "logs_label": "Log directory:    {path}",
        "data_label": "Data location:    {path}",
        "guard_running_install": (
            "Protection of the running instance: --update on this install target "
            "needs an authorized source. Pass --source <directory> or use "
            "--install with a separate target."
        ),
        "backup_requires_rollback": "ERROR: --backup is only allowed together with --rollback.",
        "rollback_dry_run": "(dry-run) rollback from {name}; nothing is changed.",
        "rollback_in_use": "ERROR: The installation is currently in use; nothing rolled back.",
        "rollback_force_hint": "Stop the runs/sessions or use --force for a deliberate rollback.",
        "rollback_failed": "ERROR: rollback failed: {error}",
        "rollback_done": "Rollback: {name}",
        "restored_count": "Restored: {count} file(s)",
        "removed_new": "Removed (new since the update): {count} file(s)",
        "uninstall_dry_run_head": "(dry-run) uninstall would remove {count} file(s)/area(s):",
        "uninstall_templates_note": "(dry-run) customized templates would be backed up first.",
        "uninstall_runtime_note": "(dry-run) runtime data, backups and projects are kept.",
        "uninstall_requires_yes": (
            "ERROR: uninstall deletes program files; without a terminal --yes is required."
        ),
        "uninstall_prompt": "Remove program files? Runtime data and projects are kept. [y/N]: ",
        "uninstall_cancelled": "Uninstall cancelled; nothing changed.",
        "uninstall_in_use": "ERROR: The installation is currently in use; nothing removed.",
        "uninstall_force_hint": "Stop the runs/sessions or use --force for a deliberate removal.",
        "uninstall_failed": "ERROR: uninstall failed: {error}",
        "uninstall_missing": "No installation found; nothing removed.",
        "uninstall_done": "Uninstall: {count} file(s)/area(s) removed.",
        "templates_backed_up": "Templates backed up: {path}",
        "launcher_removed": "Launcher removed: {path}",
        "kept": "Kept: {names}",
        "projects_untouched": "Projects and runtime data were not changed.",
        "harness_prompt": "Harness for agent runs: OpenCode [opencode]: ",
        "harness_prereq": (
            "OpenCode prerequisites:\n"
            f"  npm install -g {OPENCODE_NPM_PACKAGE}\n"
            "  Model provider or OAuth login via `vibe models`."
        ),
        "harness_label": "Harness: {harness}",
        "existing_found": (
            "Existing installation found: {launchers}/{total_launchers} launchers, "
            "{packages}/{total_packages} package modules, runtime data: {runtime}"
        ),
        "existing_prompt": (
            "Existing installation: [r]euse, [u]pdate or [q]uit? [r]: "
        ),
        "setup_cancelled": "Setup cancelled; nothing changed.",
        "unknown_choice": "Unknown choice; setup cancelled.",
        "tools_header": "Tools:",
        "tool_present": "  OK      {name:<8} {why}",
        "tool_missing": "  MISSING {name:<8} {why}",
        "tool_hint": "        -> {hint}",
        "install_commands_header": "Collective installation command (copyable):",
        "install_commands_no_privileges": (
            "Note: no root/sudo rights detected; run the commands with sudo if needed."
        ),
        "dry_run_harness_hint": "Harness note: {hint}",
        "dry_run_harness_official": "Harness official: {official}",
        "dry_run_harness_install": "(dry-run) set up harness: {command}",
        "dry_run_profile_kept": (
            "(dry-run) profiles.prod stays unchanged: the configuration points to "
            "the installation {path}; --set-default moves it to this target."
        ),
        "dry_run_config": (
            "(dry-run) configuration {path}: profiles.prod.workspace={workspace}, "
            "install={install}, runtime={logs}, data={data}"
        ),
        "dry_run_tail": (
            "(dry-run) target: {target}; workspace: {workspace}; logs: {logs}; "
            "data: {data}; mode: {mode}; nothing is changed."
        ),
        "in_use_update": "ERROR: The installation is currently in use; nothing changed.",
        "update_force_hint": "Stop the runs/sessions or use --force for a deliberate update.",
        "install_deps_prompt": "Install missing dependencies now? [y/N]: ",
        "no_privileges": (
            "No installation rights (root/sudo) for the package manager; "
            "please follow the notes above."
        ),
        "executing": "Running: {command}",
        "command_timeout": "ERROR: {program} did not finish within 30 minutes.",
        "command_start_error": "ERROR starting {program}: {error}",
        "command_failed": "ERROR: {program} exited with code {code}",
        "command_failed_detail": "ERROR: {program} exited with code {code}: {detail}",
        "register_prompt": "Register existing project folders? [Y/n]: ",
        "install_failed": "ERROR: installation failed: {error}",
        "restore_failed": "ERROR: restore failed: {error}",
        "install_aborted_restored": (
            "ERROR: installation aborted, previous state restored: {error}"
        ),
        "install_aborted_nothing": "ERROR: installation aborted; nothing changed: {error}",
        "harness_save_failed": "ERROR: harness selection could not be saved: {error}",
        "config_not_changed": (
            "Configuration not changed: profiles.prod points to the installation {install}. "
            "Use --set-default or the environment variables "
            "VIBE/VIBE_INSTALL/VIBE_RUNTIME/VIBE_DATA to point it to this target."
        ),
        "config_fallback": (
            "Instead set VIBE={workspace}, VIBE_INSTALL={install}, "
            "VIBE_RUNTIME={logs} and VIBE_DATA={data} in your shell environment."
        ),
        "config_updated": "Configuration: {path} (profiles.prod: workspace/install/runtime/data)",
        "config_backup": "Previous configuration backed up: {path}",
        "env_override": (
            "Note: {variable}={value} overrides the configuration; "
            "adjust or remove the variable."
        ),
        "warning": "Note: {text}",
        "install_summary": "Installation: {copied} file(s) copied, {skipped} unchanged.",
        "version_line": "Version: {version}",
        "backup_line": "Backup: {path} ({count} file(s))",
        "launcher_line": "Launcher: {path}",
        "launcher_backup_line": "Previous launcher backed up: {path}",
        "projects_line": "Projects registered: {count}",
        "projects_created": " (new: {names})",
        "check_failed": "Check failed: {label} -> {hint}",
        "incomplete": "Incomplete: these tools are still missing: {names}",
        "incomplete_hint": "Follow the notes above and run the setup again.",
        "incomplete_harness_warning": (
            "Note: these harness tools are still missing: {names}; the dashboard "
            "starts anyway. The setup assistant can install OpenCode later."
        ),
        "npm_prefix_note": (
            "Note: the global npm prefix is not writable; OpenCode is installed for "
            "this user under {path}."
        ),
        "npm_prefix_prompt": "Install OpenCode for this user under {path}? [y/N]: ",
        "npm_prefix_declined": (
            "User-local installation declined; the npm tools are not installed."
        ),
        "skipped_deps": "Note: tools skipped (--skip-deps): {names}",
        "completion": "Done. Vibe is set up.",
        "next_steps": "Next steps: vibe list | vibe doctor | vibe ui",
        "next_steps_launcher": (
            "Next steps: {quoted} list | {quoted} doctor | {quoted} ui"
        ),
        "path_hint": (
            "Note: {directory} is not in PATH. For this shell right away: "
            "export PATH={quoted}:\"$PATH\"; add it permanently in ~/.profile or "
            "~/.bashrc. The same applies to commands that pip install --user "
            "places in ~/.local/bin."
        ),
        "windows_note": (
            "Windows note: agent runs need tmux and flock. Use WSL2 or Docker "
            "and run the setup there again."
        ),
        "start_running": "Starting dashboard ...",
        "start_failed": "Dashboard start failed: {detail}",
        "start_not_ready": "The dashboard was not ready after {seconds} seconds.",
        "start_ready": "Dashboard ready: {url}",
        "start_manual": "Please open the setup manually in the browser: {url}",
        "dep_why_git": "Project management, status and evidence",
        "dep_why_tmux": "Agent runs, dashboard and opencode server",
        "dep_why_flock": "Lock against parallel runs",
        "dep_why_curl": "Health checks and network access",
        "dep_why_opencode": "Agent runs and model access (opencode harness)",
        "dep_why_node": "Runtime for Pi (at least " + PI_NODE_MINIMUM + ")",
        "dep_why_pi": "Agent runs with the Pi harness",
        "hint_windows_wsl": (
            "Only available on Windows through WSL2 or Docker. "
            "Native Windows installations can use vibe files but cannot "
            "start tmux agent runs."
        ),
        "hint_windows_pi": (
            "Pi needs Node.js " + PI_NODE_MINIMUM + "+. Official: "
            + OFFICIAL_PI + " (no automatic network script)."
        ),
        "hint_opencode_official": (
            "Please install officially: " + OFFICIAL_OPENCODE + " (no automatic network script)."
        ),
        "hint_immutable": (
            "Immutable system (ostree): do not layer on the host; run inside the "
            "container (in the source folder: distrobox enter <name> -- "
            "python3 scripts/setup-vibe.py)."
        ),
        "hint_pi": (
            "Pi needs Node.js " + PI_NODE_MINIMUM + "+. Official: "
            + OFFICIAL_PI + " (no automatic network script)."
        ),
        "hint_manual": "No package known for this platform; please install manually.",
        "help_description": (
            "Interactive setup for vibe (Linux, containers and Windows); workspace, "
            "install location, log directory and data location are separate."
        ),
        "help_version": "show the version of the source tree",
        "help_vibe": "workspace (project folder, same as VIBE; default: ~/" + DEFAULT_WORKSPACE_NAME + ")",
        "help_install": "install location (programs, templates, settings; default: <workspace>/_toolchain)",
        "help_logs": "log and runtime directory (same as VIBE_RUNTIME; default: <workspace>/_logs)",
        "help_data": "data location for local Git repositories (same as VIBE_DATA; default: <workspace>/_data)",
        "help_source": "authorized source directory for --update (kit from this checkout)",
        "help_reuse": "reuse the existing installation",
        "help_update": "update program files (with backup)",
        "help_rollback": "restore the latest backup",
        "help_uninstall": "remove program files; user data stays",
        "help_backup": "backup for --rollback (default: latest)",
        "help_force": "update even while an agent run is active",
        "help_yes": "no questions (use defaults)",
        "help_set_default": (
            "point profiles.prod to this target even if the configuration "
            "points to another installation"
        ),
        "help_install_deps": "install missing tools without asking",
        "help_skip_deps": "do not install or ask for tools",
        "help_dry_run": "show a preview, write or run nothing",
        "help_no_register": "do not register project folders",
        "help_no_launcher": "do not create a launcher",
        "help_no_start": "do not start the dashboard and browser after installation",
        "help_harness": "harness for agent runs (default: stored selection, else opencode)",
        "help_lang": "language for installer output and dashboard (de or en; default: LANG/LC_ALL, else English)",
    },
}


class Translator:
    """Kleiner Übersetzer für die Laufzeitausgabe (GH-296)."""

    def __init__(self, language=DEFAULT_LANGUAGE):
        self.language = language if language in MESSAGES else DEFAULT_LANGUAGE

    def __call__(self, key, **values):
        template = MESSAGES.get(self.language, {}).get(key)
        if template is None:
            template = MESSAGES[DEFAULT_LANGUAGE].get(key, key)
        return template.format(**values) if values else template


def normalize_language(value):
    """Bildet einen Locale- oder Windows-Sprachwert auf de/en ab; sonst None."""
    if not value or not str(value).strip():
        return None
    text = str(value).strip().lower().replace("-", "_").split(".")[0]
    code = text.split("_")[0]
    return code if code in SUPPORTED_LANGUAGES else None


def resolve_language(flag=None, environ=None, info=None, ui_language=None):
    """Auflösung: Flag > LANG > LC_ALL > Windows-UI-Sprache > Englisch.

    Fehlen LANG und LC_ALL vollständig oder sind sie ausdrücklich leer, gilt
    Englisch; unter Windows zählt dann die übergebene UI-Sprache. Ein Flag hat
    immer Vorrang, Befehle und Pfade bleiben unübersetzt.
    """
    if flag:
        return flag if flag in SUPPORTED_LANGUAGES else DEFAULT_LANGUAGE
    environ = os.environ if environ is None else environ
    for key in ("LANG", "LC_ALL"):
        value = environ.get(key)
        if value:
            return normalize_language(value) or DEFAULT_LANGUAGE
    if info and info.get("os") == "windows":
        return normalize_language(ui_language) or DEFAULT_LANGUAGE
    return DEFAULT_LANGUAGE


def _argv_option(argv, name):
    """Liest einen Optionswert vor dem argparse-Lauf (für lokalisierte Hilfe)."""
    args = list(sys.argv[1:] if argv is None else argv)
    for index, item in enumerate(args):
        if item == name and index + 1 < len(args):
            return args[index + 1]
        if item.startswith(name + "="):
            return item.split("=", 1)[1]
    return None


# GH-297: Der Installer zeigt den geführten Übergang vor dem Dashboard. Die
# Inhalte kommen aus ``data/guides/dashboard.<lang>.json`` relativ zum Skript;
# eine fehlende oder ungültige Datei lässt die bisherige Ausgabe unverändert.
GUIDE_PLATFORMS = ("linux", "windows", "macos")
INSTALL_COMMANDS = {
    "linux": "bash install-vibe.sh",
    "macos": "bash install-vibe.sh",
    "windows": ".\\setup-vibe.cmd",
}


def _guides_dir():
    """Ordner der Kartenpakete, immer relativ zum Skriptstand."""
    return Path(__file__).resolve().parent.parent / "data" / "guides"


def _guide_entry(entry, fields):
    """Prüft einen Karteneintrag auf nicht leere Textfelder."""
    return isinstance(entry, dict) and all(
        isinstance(entry.get(field), str) and entry[field].strip() for field in fields
    )


def _valid_dashboard_guide(data, language):
    """Minimale Strukturprüfung; ``False`` führt zum bisherigen Verhalten."""
    if not isinstance(data, dict):
        return False
    if data.get("id") != "dashboard" or data.get("lang") != language:
        return False
    for field in ("title", "why", "duration", "success", "stand", "disclaimer"):
        if not isinstance(data.get(field), str) or not data[field].strip():
            return False
    if not _guide_entry(data.get("action"), ("label",)):
        return False
    platforms = data.get("platforms")
    if not isinstance(platforms, dict):
        return False
    for name in GUIDE_PLATFORMS:
        entry = platforms.get(name)
        if not _guide_entry(entry, ("label", "terminal", "note")):
            return False
        checklist = entry.get("checklist")
        if not isinstance(checklist, list) or not checklist:
            return False
        if not all(isinstance(item, str) and item.strip() for item in checklist):
            return False
    troubleshooting = data.get("troubleshooting")
    if not isinstance(troubleshooting, list) or not troubleshooting:
        return False
    return all(_guide_entry(item, ("title", "text")) for item in troubleshooting)


def load_dashboard_guide(language):
    """Lädt das Dashboard-Kartenpaket oder gibt ``None`` zurück (GH-297)."""
    path = _guides_dir() / ("dashboard." + language + ".json")
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return data if _valid_dashboard_guide(data, language) else None


def guide_platform_key(info):
    """Bildet den erkannten Systemnamen auf den Kartenabschnitt ab."""
    os_name = str((info or {}).get("os") or "").lower()
    if os_name.startswith("win"):
        return "windows"
    if os_name == "darwin" or os_name.startswith("mac"):
        return "macos"
    if os_name.startswith("linux"):
        return "linux"
    return None


def guide_lines(guide, info, tr):
    """Baut die Ausgabezeilen des geführten Blocks; schreibt selbst nichts."""
    lines = [
        "",
        tr("guide_header"),
        "  " + guide["title"],
        tr("guide_why", text=guide["why"]),
        tr("guide_duration", text=guide["duration"]),
    ]
    platform_key = guide_platform_key(info)
    platform = (guide.get("platforms") or {}).get(platform_key) if platform_key else None
    if platform:
        lines.append(tr("guide_platform", label=platform["label"]))
        lines.append(
            tr("guide_terminal", terminal=platform["terminal"], note=platform["note"])
        )
        lines.append(tr("guide_checklist_header"))
        lines.extend(
            tr("guide_checklist_item", text=item) for item in platform["checklist"]
        )
    action = guide.get("action") or {}
    if action.get("kind") == "link" and action.get("url"):
        lines.append(tr("guide_action", label=action["label"], url=action["url"]))
    command = INSTALL_COMMANDS.get(platform_key, INSTALL_COMMANDS["linux"])
    lines.append(tr("guide_install_command", command=command))
    lines.append(tr("guide_success", text=guide["success"]))
    lines.append(tr("guide_return"))
    lines.append(tr("guide_troubleshooting_header"))
    lines.extend(
        tr("guide_troubleshooting_item", title=item["title"], text=item["text"])
        for item in guide["troubleshooting"][:3]
    )
    lines.append(tr("guide_stand", stand=guide["stand"], disclaimer=guide["disclaimer"]))
    lines.append("")
    return lines


DEPENDENCIES = (
    {
        "name": "git",
        "why": "Projektverwaltung, Status und Nachweise",
        "required": True,
        "packages": {"apt-get": "git", "dnf": "git", "pacman": "git", "winget": ("Git.Git",)},
    },
    {
        "name": "tmux",
        "why": "Agentenläufe, Dashboard und opencode-Server",
        "required": True,
        "packages": {"apt-get": "tmux", "dnf": "tmux", "pacman": "tmux"},
    },
    {
        "name": "flock",
        "why": "Durchgangssperre für parallele Läufe",
        "required": True,
        "packages": {"apt-get": "util-linux", "dnf": "util-linux", "pacman": "util-linux"},
    },
    {
        "name": "curl",
        "why": "Health-Checks und Netzzugriffe",
        "required": True,
        "packages": {"apt-get": "curl", "dnf": "curl", "pacman": "curl"},
    },
    {
        "name": "opencode",
        "why": "Agentenläufe und Modellzugriff (Harness opencode)",
        "required": True,
        "harnesses": ("opencode",),
        "packages": {},
    },
    {
        "name": "node",
        "why": "Laufzeit für Pi (mindestens " + PI_NODE_MINIMUM + ")",
        "required": True,
        "harnesses": ("pi",),
        "packages": {"apt-get": "nodejs", "dnf": "nodejs", "pacman": "nodejs"},
    },
    {
        "name": "pi",
        "why": "Agentenläufe mit dem Harness Pi",
        "required": True,
        "harnesses": ("pi",),
        "packages": {},
    },
)


class SetupError(Exception):
    """Verständlicher Fehler im Setup; die Installation wird nicht fortgesetzt."""


def read_os_release(path=None):
    """Liest /etc/os-release ohne externe Abhängigkeit."""
    target = Path(path) if path else Path("/etc/os-release")
    try:
        text = target.read_text(encoding="utf-8")
    except OSError:
        return {}
    data = {}
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        data[key.strip()] = value.strip().strip('"').strip("'")
    return data


def _read_proc_version():
    try:
        return Path("/proc/version").read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""


def _has_ostree_token(release):
    """Erkennt das generische ``ostree``-Token in ``os-release``-Feldern."""
    for key in ("ID", "VARIANT_ID"):
        if str(release.get(key, "")).strip().lower() == "ostree":
            return True
    return any(
        part.lower() == "ostree" for part in str(release.get("ID_LIKE", "")).split()
    )


def detect_platform(system=None, os_release=None, exists=None, env=None,
                    proc_version=None, which=None):
    """Erkennt Betriebssystem, Distribution, Container und Paketmanager."""
    system = system if system is not None else _platform.system()
    exists = exists or os.path.exists
    env = env if env is not None else os.environ
    which = which or shutil.which
    release = os_release if os_release is not None else read_os_release()
    version_text = proc_version if proc_version is not None else _read_proc_version()

    lowered = (system or "").lower()
    if lowered.startswith("win"):
        os_name = "windows"
    elif lowered == "linux":
        os_name = "linux"
    else:
        os_name = lowered or "unknown"

    identifiers = []
    if release.get("ID"):
        identifiers.append(release["ID"].lower())
    identifiers.extend(part.lower() for part in release.get("ID_LIKE", "").split() if part)
    distro = identifiers[0] if identifiers else ("windows" if os_name == "windows" else "unknown")

    family = None
    if os_name == "windows":
        family = "windows"
    else:
        for candidate, members in (("debian", DEBIAN_IDS), ("fedora", FEDORA_IDS), ("arch", ARCH_IDS)):
            if any(identifier in members for identifier in identifiers):
                family = candidate
                break

    container = bool(
        env.get("container")
        or exists("/.dockerenv")
        or exists("/run/.containerenv")
        or exists("/run/.toolboxenv")
    )
    wsl = bool(
        env.get("WSL_DISTRO_NAME")
        or env.get("WSL_INTEROP")
        or "microsoft" in (version_text or "").lower()
    )
    immutable = bool(
        exists("/run/ostree-booted") or _has_ostree_token(release)
    )

    manager = None
    if os_name == "windows":
        manager = "winget"
    elif immutable and not container:
        manager = None
    elif family == "debian":
        manager = "apt-get"
    elif family == "fedora":
        manager = "dnf"
    elif family == "arch":
        manager = "pacman"

    name = release.get("NAME") or ("Windows" if os_name == "windows" else distro.title())
    version = release.get("VERSION_ID") or ""
    label = (name + " " + version).strip() or os_name
    if container:
        label += " (Container)"
    if wsl:
        label += " (WSL)"

    return {
        "os": os_name,
        "distro": distro,
        "family": family,
        "manager": manager,
        "container": container,
        "immutable": immutable,
        "wsl": wsl,
        "wsl_available": bool(which("wsl.exe") or which("wsl")),
        "npm_available": bool(which("npm")),
        "label": label,
        "release": release,
    }


def python_ok(version=None):
    """Prüft die Python-Mindestversion (3.8)."""
    version = version or sys.version_info
    return tuple(version[:2]) >= MIN_PYTHON


def _dependency_applies(dependency, harness):
    """Ein Harness-spezifisches Werkzeug gilt nur für den gewählten Harness."""
    scoped = dependency.get("harnesses")
    if not scoped:
        return True
    return (harness or "opencode") in scoped


def dependency_report(info, which=None, harness=None, translator=None):
    """Liefert je Werkzeug Präsenz, Installierbarkeit und konkreten Hinweis.

    Werkzeuge mit ``harnesses`` gelten nur für den gewählten Harness; ohne
    Angabe bleibt opencode der Standard, damit bestehende Aufrufer unverändert
    das bisherige Ergebnis erhalten. ``translator`` übersetzt die Texte
    (GH-296); ohne Angabe bleibt es bei den bisherigen deutschen Meldungen.
    """
    tr = translator or Translator(DEFAULT_LANGUAGE)
    which = which or shutil.which
    result = []
    for dependency in DEPENDENCIES:
        if not _dependency_applies(dependency, harness):
            continue
        name = dependency["name"]
        present = bool(which(name))
        installable = False
        hint = ""
        if not present:
            if info["os"] == "windows":
                if "winget" in dependency["packages"]:
                    installable = True
                elif name in ("tmux", "flock"):
                    hint = tr("hint_windows_wsl")
                elif name == "opencode" and info.get("npm_available"):
                    installable = True
                elif name == "pi" and info.get("npm_available"):
                    installable = True
                elif name == "pi":
                    hint = tr("hint_windows_pi")
                else:
                    hint = tr("hint_opencode_official")
            elif info["immutable"] and not info["container"]:
                hint = tr("hint_immutable")
            elif info["manager"] and dependency["packages"].get(info["manager"]):
                installable = True
            elif name == "opencode" and info.get("npm_available"):
                installable = True
            elif name == "pi" and info.get("npm_available"):
                installable = True
            elif name == "opencode":
                hint = tr("hint_opencode_official")
            elif name == "pi":
                hint = tr("hint_pi")
            else:
                hint = tr("hint_manual")
        result.append(
            {
                "name": name,
                "why": tr("dep_why_" + name) if name in (
                    "git", "tmux", "flock", "curl", "opencode", "node", "pi"
                ) else dependency["why"],
                "required": dependency["required"],
                "present": present,
                "installable": installable,
                "hint": hint,
            }
        )
    return result


def privilege_prefix(info, is_root, has_sudo):
    """Ermittelt den Befehlspräfix oder None, wenn keine Installation möglich ist."""
    if info["os"] == "windows":
        return []
    if info["immutable"] and not info["container"]:
        return None
    if is_root:
        return []
    return ["sudo"] if has_sudo else None


def install_commands(info, names, prefix, npm_prefix=None):
    """Baut Argumentlisten für die fehlenden Werkzeuge; niemals eine Shellzeile.

    Das Präfix gilt nur für Systempakete. npm-Werkzeuge werden als normaler
    Benutzer installiert und erhalten daher nie das Privileg-Präfix, auch
    wenn ``prefix`` None ist (GH-334). ``npm_prefix`` ergänzt bei npm-Befehlen
    das nutzerlokale Ziel (``--prefix``).
    """
    if not names:
        return []
    if info["immutable"] and not info["container"]:
        return []
    commands = []
    if info["os"] == "windows":
        if prefix is not None:
            for dependency in DEPENDENCIES:
                if dependency["name"] in names and "winget" in dependency["packages"]:
                    package = dependency["packages"]["winget"][0]
                    commands.append(["winget", "install", "--id", package, "-e"])
    else:
        manager = info.get("manager")
        if manager and prefix is not None:
            packages = []
            for dependency in DEPENDENCIES:
                if dependency["name"] not in names:
                    continue
                package = dependency["packages"].get(manager)
                if package and package not in packages:
                    packages.append(package)
            if packages:
                if manager == "pacman":
                    commands.append(prefix + ["pacman", "-S", "--needed", "--noconfirm"] + packages)
                else:
                    commands.append(prefix + [manager, "install", "-y"] + packages)
    if "opencode" in names and info.get("npm_available"):
        command = ["npm", "install", "-g", OPENCODE_NPM_PACKAGE]
        if npm_prefix:
            command += ["--prefix", str(npm_prefix)]
        commands.append(command)
    if "pi" in names and info.get("npm_available"):
        command = ["npm", "install", "-g", "--ignore-scripts", PI_NPM_PACKAGE]
        if npm_prefix:
            command += ["--prefix", str(npm_prefix)]
        commands.append(command)
    return commands


def _dependency_which(which, home):
    """Ergänzt die injizierte PATH-Suche um ``<home>/.local/bin``.

    Nur die Werkzeugprüfung nutzt diese Sicht; die Plattform- und
    sudo-Erkennung bleibt bei der übergebenen Suche.
    """

    def lookup(name):
        found = which(name)
        if found:
            return found
        if home is None:
            return None
        candidate = Path(home) / ".local" / "bin" / str(name)
        if candidate.is_file() and os.access(str(candidate), os.X_OK):
            return str(candidate)
        return None

    return lookup


def _npm_prefix_runner(runner):
    """Passt ``subprocess.run`` auf ``(argv, timeout) -> (code, output)`` an."""

    def run(argv, timeout=None):
        try:
            completed = runner(
                list(argv), capture_output=True, text=True, timeout=timeout or 60
            )
        except (OSError, subprocess.SubprocessError):
            return 1, ""
        code = getattr(completed, "returncode", 1)
        output = (getattr(completed, "stdout", "") or "") + (
            getattr(completed, "stderr", "") or ""
        )
        return code, output

    return run


def _prepend_user_bin(environ, prefix):
    """Stellt ``<prefix>/bin`` an den Anfang von ``PATH`` (idempotent)."""
    entry = str(Path(prefix) / "bin")
    current = environ.get("PATH") or ""
    parts = [part for part in current.split(os.pathsep) if part]
    if parts[:1] == [entry]:
        return
    environ["PATH"] = os.pathsep.join([entry] + [part for part in parts if part != entry])


def _path_contains_directory(path_value, directory):
    """True, wenn ``directory`` als normalisierter Eintrag in ``path_value`` steht."""
    if not path_value:
        return False
    wanted = os.path.abspath(os.path.expanduser(str(directory)))
    for entry in str(path_value).split(os.pathsep):
        if entry and os.path.abspath(os.path.expanduser(entry)) == wanted:
            return True
    return False


def _prod_config(environ=None):
    """Liest die persönliche Konfiguration (Profil prod); fehlerhafte Datei -> SetupError."""
    try:
        config = vibe_paths.load_config(environ=environ)
        return vibe_paths._profile_config(config, "prod", vibe_paths.default_config_path(environ))
    except vibe_paths.ConfigError as error:
        raise SetupError(str(error)) from error


def _configured_path(key, environ_key, environ):
    environ = os.environ if environ is None else environ
    if environ.get(environ_key):
        return Path(os.path.abspath(os.path.expanduser(environ[environ_key])))
    configured = _prod_config(environ).get(key)
    if isinstance(configured, str) and configured.strip():
        return Path(os.path.abspath(os.path.expanduser(configured.strip())))
    return None


def default_install(workspace, environ=None):
    """Standard-Installationsort: VIBE_INSTALL, Konfiguration, sonst <workspace>/_toolchain."""
    return _configured_path("install", "VIBE_INSTALL", environ) or (Path(workspace) / "_toolchain")


def default_logs(workspace, environ=None):
    """Standard-Logverzeichnis: VIBE_RUNTIME, Konfiguration, sonst <workspace>/_logs."""
    return _configured_path("runtime", "VIBE_RUNTIME", environ) or (Path(workspace) / "_logs")


def default_data(workspace, environ=None):
    """Standard-Datenablage: VIBE_DATA, Konfiguration, sonst <workspace>/_data."""
    return _configured_path("data", "VIBE_DATA", environ) or (Path(workspace) / "_data")


def validate_install(value, workspace, kit, home):
    """Wie validate_target; getrennt vom Workspace (Workspace nicht im Installationsort)."""
    install = Path(validate_target(value, kit, home))
    workspace = Path(workspace).resolve(strict=False)
    if install == workspace:
        raise SetupError(
            "Installationsort und Workspace dürfen nicht identisch sein "
            "(Vorschlag: <Workspace>/_toolchain oder ein eigener Ordner)."
        )
    if install in workspace.parents:
        raise SetupError("Der Workspace darf nicht innerhalb des Installationsorts liegen.")
    return str(install)


def validate_logs(value, workspace, install, kit, home):
    """Wie validate_target; das Logverzeichnis ist weder Workspace noch Installationsort."""
    logs = Path(validate_target(value, kit, home))
    for label, other in (("Workspace", workspace), ("Installationsort", install)):
        other = Path(other).resolve(strict=False)
        if logs == other:
            raise SetupError(f"Das Logverzeichnis darf nicht mit dem {label} identisch sein.")
        if logs in other.parents:
            raise SetupError(f"Der {label} darf nicht innerhalb des Logverzeichnisses liegen.")
    return str(logs)


def validate_data(value, workspace, install, logs, kit, home):
    """Wie validate_target; die Datenablage ist weder Workspace, Installation noch Logs.

    Innerhalb des Workspaces ist sie erlaubt, weil der Standard <Workspace>/_data
    dort liegt; gleich oder übergeordnet darf sie den anderen Pfaden aber nicht sein.
    """
    data = Path(validate_target(value, kit, home))
    for label, other in (
        ("Workspace", workspace),
        ("Installationsort", install),
        ("Logverzeichnis", logs),
    ):
        other = Path(other).resolve(strict=False)
        if data == other:
            raise SetupError(f"Die Datenablage darf nicht mit dem {label} identisch sein.")
        if data in other.parents:
            raise SetupError(f"Der {label} darf nicht innerhalb der Datenablage liegen.")
    return str(data)


def _same_install_target(first, second):
    """Vergleicht zwei Installationsziele ohne Auflösungszwang."""
    return Path(first).resolve(strict=False) == Path(second).resolve(strict=False)


def _default_profile_install(environ=None):
    """Installationsziel aus ``profiles.prod`` der persönlichen Konfiguration.

    Fehlt das Profil, der Eintrag oder die ganze Datei, kommt ``None`` zurück.
    Eine ungültige Datei wird hier ebenfalls zu ``None``; ``save_paths_config``
    meldet sie im Schreibpfad weiterhin wie bisher.
    """
    environ = os.environ if environ is None else environ
    try:
        config = vibe_paths.load_config(environ=environ)
    except vibe_paths.ConfigError:
        return None
    profiles = config.get("profiles")
    if not isinstance(profiles, dict):
        return None
    prod = profiles.get("prod")
    if not isinstance(prod, dict):
        return None
    value = prod.get("install")
    if not isinstance(value, str) or not value.strip():
        return None
    return Path(os.path.abspath(os.path.expanduser(value.strip())))


def save_paths_config(workspace, install, logs, timestamp=None, environ=None, data=None):
    """Trägt Pfade unter profiles.prod der persönlichen Konfiguration ein.

    ``runtime`` wird nur gespeichert, wenn es vom Standard <workspace>/_logs
    abweicht; ``data`` nur, wenn es vom Standard <workspace>/_data abweicht.
    Ohne ``data`` bleibt ein vorhandener Eintrag unverändert. Andere
    Einstellungen bleiben erhalten; eine vorhandene Datei wird vorher gesichert;
    eine ungültige Datei wird nicht überschrieben.
    """
    environ = os.environ if environ is None else environ
    timestamp = timestamp or time.strftime("%Y%m%d-%H%M%S")
    path = Path(vibe_paths.default_config_path(environ))
    try:
        config = vibe_paths.load_config(str(path), environ)
    except vibe_paths.ConfigError as error:
        raise SetupError(f"Konfiguration nicht geändert: {error}") from error
    profiles = config.get("profiles")
    if profiles is None:
        profiles = {}
    if not isinstance(profiles, dict):
        raise SetupError(f"Konfiguration {path}: 'profiles' muss ein Objekt sein; nicht geändert.")
    prod = profiles.get("prod")
    if prod is None:
        prod = {}
    if not isinstance(prod, dict):
        raise SetupError(f"Konfiguration {path}: 'profiles.prod' muss ein Objekt sein; nicht geändert.")
    wanted = {"workspace": str(workspace), "install": str(install)}
    if Path(logs) != Path(workspace) / "_logs":
        wanted["runtime"] = str(logs)
    if data is not None and Path(data) != Path(workspace) / "_data":
        wanted["data"] = str(data)
    updated = dict(prod)
    updated.update(wanted)
    if "runtime" not in wanted:
        updated.pop("runtime", None)
    if data is not None and "data" not in wanted:
        updated.pop("data", None)
    if updated == prod:
        return {"path": str(path), "changed": False, "backup": None}
    profiles["prod"] = updated
    config["profiles"] = profiles
    backup = None
    if path.is_file():
        backup_path = path.with_name(path.name + f".bak-{timestamp}")
        counter = 1
        while backup_path.exists():
            backup_path = path.with_name(path.name + f".bak-{timestamp}-{counter}")
            counter += 1
        shutil.copy2(str(path), str(backup_path))
        backup = str(backup_path)
    _write_text_atomic(path, json.dumps(config, indent=2, ensure_ascii=False) + "\n")
    return {"path": str(path), "changed": True, "backup": backup}


def validate_target(value, kit, home):
    """Lehnt allgemeine, gefährliche und mit dem Quellcode identische Ziele ab."""
    if value is None or not str(value).strip():
        raise SetupError("Kein Zielordner angegeben.")
    path = Path(os.path.abspath(os.path.expanduser(str(value).strip())))
    resolved = path.resolve(strict=False)
    kit_path = Path(os.path.abspath(str(kit))).resolve(strict=False)
    home_path = Path(os.path.abspath(str(home))).resolve(strict=False)
    if str(path) in BAD_TARGETS or str(resolved) in BAD_TARGETS:
        raise SetupError(f"Zielordner zu allgemein: {path}")
    if resolved == home_path:
        raise SetupError("Der Home-Ordner selbst ist kein geeigneter vibe-Arbeitsbereich.")
    if resolved == kit_path:
        raise SetupError("Der Quellcode-Ordner kann nicht gleichzeitig Zielordner sein.")
    if kit_path in resolved.parents:
        raise SetupError("Der Zielordner darf nicht innerhalb des Quellcode-Ordners liegen.")
    if resolved.exists() and not resolved.is_dir():
        raise SetupError(f"Ziel ist keine Ordner: {resolved}")
    return str(resolved)


def detect_existing(vibe_root):
    """Erfasst eine vorhandene Installation, ohne etwas zu verändern."""
    toolchain = Path(vibe_root)
    launchers = [name for name in LAUNCHER_FILES if (toolchain / "bin" / name).is_file()]
    packages = [
        name for name in PACKAGE_FILES if (toolchain / "src" / "vibe" / name).is_file()
    ]
    web = [name for name in WEB_FILES if (toolchain / "bin" / "web" / name).is_file()]
    runtime = [name for name in RUNTIME_FILES if (toolchain / name).is_file()]
    return {
        "toolchain": toolchain.is_dir(),
        "launchers": launchers,
        "packages": packages,
        "programs": launchers + packages,
        "web": web,
        "runtime": runtime,
        "complete": len(launchers) == len(LAUNCHER_FILES)
        and len(packages) == len(PACKAGE_FILES)
        and len(web) == len(WEB_FILES),
    }


def read_kit_version(kit=None, runner=None):
    """Liest Version und Commit des Quellstands; rät nichts, wenn Angaben fehlen."""
    kit = Path(kit) if kit else KIT
    version = UNKNOWN_VERSION
    version_file = kit / VERSION_FILE
    if version_file.is_file():
        try:
            text = version_file.read_text(encoding="utf-8").strip()
        except OSError:
            text = ""
        if text:
            version = text
    commit = None
    if (kit / ".git").exists():
        runner = runner or subprocess.run
        try:
            completed = runner(
                ["git", "-C", str(kit), "rev-parse", "--short", "HEAD"],
                capture_output=True,
                text=True,
                timeout=10,
            )
        except (OSError, subprocess.SubprocessError):
            completed = None
        if completed is not None and getattr(completed, "returncode", 1) == 0:
            text = (getattr(completed, "stdout", "") or "").strip()
            if re.fullmatch(r"[0-9a-f]{7,40}", text):
                commit = text
    return {"version": version, "commit": commit}


def read_installed_version(vibe_root):
    """Liest die Versionskennung einer Installation; None heißt nicht installiert."""
    path = Path(vibe_root) / VERSION_META
    if not path.is_file():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"version": UNKNOWN_VERSION, "error": f"{path} ist nicht lesbar"}
    if not isinstance(data, dict):
        return {"version": UNKNOWN_VERSION, "error": f"{path} enthält kein Objekt"}
    data.setdefault("version", UNKNOWN_VERSION)
    return data


def _version_payload(kit, mode, timestamp, runner=None):
    kit_info = read_kit_version(kit, runner=runner)
    return {
        "version": kit_info["version"],
        "commit": kit_info["commit"],
        "installed_at": timestamp,
        "mode": mode,
        "source": str(Path(kit).resolve()),
    }


def _install_sources(kit):
    """Liefert (relativer Pfad, Quelldatei, ausführbar) für alle Programmdateien."""
    for name in LAUNCHER_FILES:
        yield f"bin/{name}", Path(kit) / "bin" / name, True
    for name in PACKAGE_FILES:
        yield f"src/vibe/{name}", Path(kit) / "src" / "vibe" / name, False
    for name in WEB_FILES:
        yield f"bin/web/{name}", Path(kit) / "bin" / "web" / name, False
    templates = Path(kit) / "templates"
    if templates.is_dir():
        for source in sorted(templates.rglob("*")):
            if source.is_file():
                yield source.relative_to(kit).as_posix(), source, False
    yield "models.json", Path(kit) / "data" / "models.json", False
    demo = Path(kit) / "data" / "demo"
    if demo.is_dir():
        # GH-295: Die Sprachpakete der Demo liegen installiert unter
        # ``<install>/demo`` und werden von vibe_paths.demo_data gefunden.
        for source in sorted(demo.glob("*.json")):
            yield f"demo/{source.name}", source, False
    guides = Path(kit) / "data" / "guides"
    if guides.is_dir():
        # GH-297: Kartenpakete liegen installiert unter ``<install>/guides``
        # und werden von vibe_paths.guides_data gefunden.
        for source in sorted(guides.glob("*.json")):
            yield f"guides/{source.name}", source, False
    verify = Path(kit) / "data" / "verify"
    if verify.is_dir():
        # GH-355: Die Android-Abnahme-Artefakte liegen installiert unter
        # ``<install>/verify``; der Läufer prüft dort relativ zur Installation.
        for source in sorted(verify.iterdir()):
            if source.is_file():
                yield f"verify/{source.name}", source, False


def build_install_plan(kit, vibe_root, mode="update", timestamp=None, runner=None):
    """Berechnet die Installation, ohne eine Datei zu schreiben.

    Die Vorschau und die tatsächliche Installation verwenden dieselbe Planung;
    dadurch kann die Vorschau nicht von der Ausführung abweichen.
    """
    if mode not in ("reuse", "update"):
        raise SetupError(f"Unbekannter Modus: {mode}")
    kit = Path(kit)
    vibe_root = Path(vibe_root)
    source_program = kit / "bin" / "vibe"
    if not source_program.is_file():
        raise SetupError(f"Unvollständiges Quellverzeichnis: {source_program} fehlt")
    toolchain = vibe_root
    plan = {
        "target": str(toolchain),
        "mode": mode,
        "files": [],
        "warnings": [],
        "version": {
            "from": read_installed_version(vibe_root),
            "to": _version_payload(kit, mode, timestamp or time.strftime("%Y%m%d-%H%M%S"), runner),
        },
    }
    for relative, source, executable in _install_sources(kit):
        if not source.is_file():
            if relative == "models.json":
                plan["warnings"].append(
                    "data/models.json fehlt im Quellverzeichnis; der Modellkatalog wird nicht installiert."
                )
                continue
            raise SetupError(f"Unvollständiges Quellverzeichnis: {source} fehlt")
        destination = toolchain / relative
        if relative == "models.json" and destination.exists():
            action = "skip"
            reason = "Laufzeitdatei bleibt erhalten"
        elif destination.exists():
            if mode == "reuse":
                action = "skip"
                reason = "vorhanden (wird wiederverwendet)"
            elif destination.is_file() and destination.read_bytes() == source.read_bytes():
                action = "skip"
                reason = "unverändert"
            else:
                action = "backup"
                reason = "wird gesichert und ersetzt"
        else:
            action = "copy"
            reason = "neu"
        plan["files"].append(
            {
                "path": relative,
                "action": action,
                "reason": reason,
                "source": str(source),
                "executable": executable,
            }
        )
    return plan


def describe_plan(plan):
    """Formatiert eine Vorschau als Zeilen; schreibt nichts."""
    before = plan["version"]["from"]
    before_text = (before or {}).get("version", UNKNOWN_VERSION) if before else "nicht installiert"
    after = plan["version"]["to"]["version"]
    lines = [
        f"Vorschau: Ziel {plan['target']} (Modus {plan['mode']})",
        f"Version: {before_text} -> {after}",
    ]
    symbols = {"copy": "+", "backup": "~", "skip": "="}
    for entry in plan["files"]:
        lines.append(f"  {symbols[entry['action']]} {entry['path']} ({entry['reason']})")
    for warning in plan["warnings"]:
        lines.append("Hinweis: " + warning)
    return lines


def _copy_file(source, destination):
    """Atomarer Dateikopiervorgang innerhalb des Zielordners."""
    destination = Path(destination)
    destination.parent.mkdir(parents=True, exist_ok=True)
    handle, temporary = tempfile.mkstemp(prefix=".vibe-setup-", dir=str(destination.parent))
    os.close(handle)
    try:
        shutil.copyfile(str(source), temporary)
        try:
            shutil.copymode(str(source), temporary)
        except OSError:
            pass
        os.replace(temporary, str(destination))
    finally:
        if os.path.exists(temporary):
            try:
                os.unlink(temporary)
            except OSError:
                pass


def _write_text_atomic(path, text):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    handle, temporary = tempfile.mkstemp(prefix=".vibe-setup-", dir=str(path.parent))
    try:
        with os.fdopen(handle, "w", encoding="utf-8", newline="") as stream:
            stream.write(text)
        os.replace(temporary, str(path))
    finally:
        if os.path.exists(temporary):
            try:
                os.unlink(temporary)
            except OSError:
                pass


def _make_executable(path):
    try:
        os.chmod(str(path), 0o755)
    except OSError:
        pass


def _backup_file(source, backup_root, relative):
    """Sichert eine vorhandene Datei kollisionsfrei unter dem relativen Pfad."""
    target = Path(backup_root) / relative
    counter = 1
    while target.exists():
        target = Path(backup_root) / (relative + f".{counter}")
        counter += 1
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(str(source), str(target))
    return target.relative_to(Path(backup_root)).as_posix()


def _next_backup_root(toolchain, timestamp):
    base = Path(toolchain) / f"backup-{timestamp}"
    if not base.exists():
        return base
    counter = 2
    while (Path(toolchain) / f"backup-{timestamp}-{counter}").exists():
        counter += 1
    return Path(toolchain) / f"backup-{timestamp}-{counter}"


def _remove_empty_parents(path, stop):
    """Entfernt leere Elternordner bis ``stop``; andere Dateien bleiben."""
    path = Path(path).parent
    stop = Path(stop)
    while path != stop and stop in path.parents:
        try:
            path.rmdir()
        except OSError:
            return
        path = path.parent


def _restore_file(source, destination):
    """Setzt eine gesicherte Datei atomar zurück, unabhängig vom Kopierpfad des Updates."""
    destination = Path(destination)
    destination.parent.mkdir(parents=True, exist_ok=True)
    handle, temporary = tempfile.mkstemp(prefix=".vibe-restore-", dir=str(destination.parent))
    os.close(handle)
    try:
        shutil.copy2(str(source), temporary)
        os.replace(temporary, str(destination))
    finally:
        if os.path.exists(temporary):
            try:
                os.unlink(temporary)
            except OSError:
                pass


def _safe_relative(relative):
    """Nur einfache relative Pfade innerhalb der Installation zulassen."""
    if not isinstance(relative, str) or not relative:
        return None
    path = Path(relative)
    if path.is_absolute() or any(part == ".." for part in path.parts):
        return None
    return path.as_posix()


def _checked_paths(values):
    """Validiert Pfadlisten aus einer Sicherung, bevor etwas geschrieben wird."""
    checked = []
    for relative in values:
        safe = _safe_relative(relative)
        if safe is None:
            raise SetupError(f"Sicherung enthält einen ungültigen Pfad: {relative!r}")
        checked.append(safe)
    return checked


def _restore_backup(toolchain, backup_root):
    """Stellt eine Sicherung wieder her und entfernt nur deren neu angelegte Dateien."""
    toolchain = Path(toolchain)
    backup_root = Path(backup_root)
    meta_path = backup_root / BACKUP_META
    meta = {}
    if meta_path.is_file():
        try:
            loaded = json.loads(meta_path.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                meta = loaded
        except (OSError, ValueError):
            meta = {}
    backed_up = meta.get("backed_up")
    if not isinstance(backed_up, list):
        backed_up = [
            path.relative_to(backup_root).as_posix()
            for path in sorted(backup_root.rglob("*"))
            if path.is_file() and path.name != BACKUP_META
        ]
    backed_up = _checked_paths(backed_up)
    created = meta.get("created") if isinstance(meta.get("created"), list) else []
    created = _checked_paths(created)
    restored = []
    removed = []
    for relative in backed_up:
        source = backup_root / relative
        if not source.is_file():
            continue
        destination = toolchain / relative
        _restore_file(source, destination)
        if relative.startswith("bin/"):
            _make_executable(destination)
        restored.append(relative)
    for relative in created:
        destination = toolchain / relative
        if destination.is_file() or destination.is_symlink():
            destination.unlink()
            removed.append(relative)
            _remove_empty_parents(destination, toolchain)
    version_path = toolchain / VERSION_META
    if "version_before_existed" in meta:
        before = meta.get("version_before")
        if meta.get("version_before_existed") and isinstance(before, dict):
            _write_text_atomic(
                version_path,
                json.dumps(before, indent=1, ensure_ascii=False) + "\n",
            )
        elif not meta.get("version_before_existed") and version_path.exists():
            version_path.unlink()
    return {"restored": restored, "removed": removed}


def _undo_install(vibe_root, result, launcher=None):
    """Nimmt eine geschriebene, aber nicht fertiggestellte Installation zurück.

    Gibt ``restored`` zurück, wenn eine Sicherung eingespielt wurde, sonst
    ``removed``, wenn die neu angelegten Dateien entfernt wurden.
    """
    toolchain = Path(vibe_root)
    if launcher:
        path = Path(launcher["path"])
        if launcher.get("backed_up"):
            _restore_file(Path(launcher["backed_up"]), path)
        elif launcher.get("created"):
            try:
                if path.is_symlink() or path.is_file():
                    path.unlink()
            except OSError:
                pass
    backup = result.get("backup")
    if backup:
        _restore_backup(toolchain, Path(backup))
        return "restored"
    for relative in result.get("copied", []):
        destination = toolchain / relative
        if destination.is_file() or destination.is_symlink():
            destination.unlink()
            _remove_empty_parents(destination, toolchain)
    version = toolchain / VERSION_META
    if result.get("wrote_version") and version.is_file():
        version.unlink()
    if not result.get("existing_before"):
        try:
            toolchain.rmdir()
        except OSError:
            pass
    return "removed"


def install_program_files(kit, vibe_root, mode="update", timestamp=None, runner=None):
    """Kopiert Programmdateien und Vorlagen; Laufzeitdaten bleiben unangetastet.

    Bei einem Update werden ersetzte Dateien vorher gesichert. Schlägt der
    Vorgang ab, wird der vorherige Stand aus dieser Sicherung wiederhergestellt.
    Die Sicherung selbst bleibt für einen späteren Rollback erhalten.
    """
    timestamp = timestamp or time.strftime("%Y%m%d-%H%M%S")
    plan = build_install_plan(kit, vibe_root, mode=mode, timestamp=timestamp, runner=runner)
    kit = Path(kit)
    vibe_root = Path(vibe_root)
    toolchain = vibe_root
    changed = [entry for entry in plan["files"] if entry["action"] in ("copy", "backup")]
    existing_before = toolchain.is_dir()
    result = {
        "copied": [],
        "skipped": [],
        "backed_up": [],
        "created": [],
        "warnings": list(plan["warnings"]),
        "backup": None,
        "version": plan["version"],
        "plan": plan,
        "existing_before": existing_before,
        "wrote_version": False,
    }
    backup_root = None
    if mode == "update" and existing_before:
        backup_root = _next_backup_root(toolchain, timestamp)
        try:
            backup_root.mkdir(parents=True, exist_ok=True)
            meta = {
                "timestamp": timestamp,
                "mode": mode,
                "version_before": plan["version"]["from"],
                "version_before_existed": (toolchain / VERSION_META).is_file(),
                "version_after": plan["version"]["to"],
                "backed_up": [],
                "created": [],
            }
            for entry in changed:
                destination = toolchain / entry["path"]
                if entry["action"] == "backup":
                    relative = _backup_file(destination, backup_root, entry["path"])
                    meta["backed_up"].append(relative)
                    result["backed_up"].append(relative)
                elif entry["action"] == "copy":
                    meta["created"].append(entry["path"])
                    result["created"].append(entry["path"])
            _write_text_atomic(
                backup_root / BACKUP_META,
                json.dumps(meta, indent=1, ensure_ascii=False) + "\n",
            )
        except OSError as error:
            if backup_root.is_dir():
                shutil.rmtree(str(backup_root), ignore_errors=True)
            raise SetupError(
                f"Sicherung konnte nicht angelegt werden; nichts geändert: {error}"
            ) from error
        result["backup"] = str(backup_root)

    wrote_version = False
    try:
        for entry in changed:
            destination = toolchain / entry["path"]
            _copy_file(Path(entry["source"]), destination)
            if entry["executable"]:
                _make_executable(destination)
            result["copied"].append(entry["path"])
        result["skipped"] = [
            entry["path"] for entry in plan["files"] if entry["action"] == "skip"
        ]
        if mode == "update" or not existing_before:
            _write_text_atomic(
                toolchain / VERSION_META,
                json.dumps(plan["version"]["to"], indent=1, ensure_ascii=False) + "\n",
            )
            wrote_version = True
            result["wrote_version"] = True
    except Exception as error:
        if backup_root is not None:
            try:
                _restore_backup(toolchain, backup_root)
            except OSError as restore_error:
                raise SetupError(
                    f"Update abgebrochen; Wiederherstellung fehlgeschlagen: {restore_error}"
                ) from error
            raise SetupError(
                f"Update abgebrochen, vorheriger Stand wiederhergestellt: {error}"
            ) from error
        for relative in result["copied"]:
            destination = toolchain / relative
            if destination.is_file():
                try:
                    destination.unlink()
                except OSError:
                    pass
                _remove_empty_parents(destination, toolchain)
        if wrote_version and (toolchain / VERSION_META).exists():
            try:
                (toolchain / VERSION_META).unlink()
            except OSError:
                pass
        raise SetupError(f"Installation abgebrochen: {error}") from error
    return result


def _backup_sort_key(path):
    """Sortiert Sicherungen nach Zeitstempel und numerischem Zähler."""
    match = re.match(r"^(\d{8}-\d{6})(?:-(\d+))?$", path.name[len("backup-"):])
    if match:
        return (1, match.group(1), int(match.group(2) or 1))
    return (0, path.name, 0)


def select_backup(vibe_root, backup=None):
    """Wählt die jüngste oder eine ausdrücklich benannte Sicherung."""
    toolchain = Path(vibe_root)
    if not toolchain.is_dir():
        raise SetupError(f"Keine Installation unter {toolchain} gefunden.")
    candidates = sorted(
        (
            path
            for path in toolchain.iterdir()
            if path.is_dir()
            and path.name.startswith("backup-")
            and not path.name.startswith(UNINSTALL_BACKUP_PREFIX)
        ),
        key=_backup_sort_key,
    )
    if not candidates:
        raise SetupError(f"Keine Sicherung unter {toolchain} gefunden; nichts zurückgerollt.")
    if backup:
        chosen = Path(backup)
        if not chosen.is_absolute():
            chosen = toolchain / chosen
        try:
            chosen.resolve().relative_to(toolchain.resolve())
        except ValueError:
            raise SetupError(f"Sicherung liegt außerhalb der Installation: {backup}")
        if (
            not chosen.is_dir()
            or not chosen.name.startswith("backup-")
            or chosen.name.startswith(UNINSTALL_BACKUP_PREFIX)
        ):
            raise SetupError(f"Unbekannte Sicherung: {backup}")
        return chosen
    return candidates[-1]


def rollback(vibe_root, backup=None):
    """Stellt die jüngste oder eine benannte Sicherung wieder her."""
    toolchain = Path(vibe_root)
    chosen = select_backup(vibe_root, backup)
    report = _restore_backup(toolchain, chosen)
    report["backup"] = chosen.name
    return report


def uninstall(vibe_root, home=None, remove_launcher=False, timestamp=None):
    """Entfernt Programmdateien und Vorlagen; Laufzeitdaten und Projekte bleiben.

    Vorlagen werden vor dem Entfernen unter
    ``<Installationsort>/backup-uninstall-<Zeitstempel>/`` gesichert, damit auch
    persönlich angepasste Vorlagen erhalten bleiben.
    """
    vibe_root = Path(vibe_root)
    toolchain = vibe_root
    report = {"removed": [], "kept": [], "missing": False, "launchers": [], "backup": None}
    if not toolchain.is_dir():
        report["missing"] = True
        return report
    templates = toolchain / "templates"
    if templates.is_dir():
        stamp = timestamp or time.strftime("%Y%m%d-%H%M%S")
        backup_root = _next_backup_root(toolchain, f"uninstall-{stamp}")
        try:
            shutil.copytree(str(templates), str(backup_root / "templates"))
        except OSError as error:
            raise SetupError(
                f"Vorlagen konnten nicht gesichert werden; nichts entfernt: {error}"
            ) from error
        report["backup"] = str(backup_root)
    for name in LAUNCHER_FILES:
        path = toolchain / "bin" / name
        if path.is_file() or path.is_symlink():
            path.unlink()
            report["removed"].append(f"bin/{name}")
    for name in PACKAGE_FILES:
        path = toolchain / "src" / "vibe" / name
        if path.is_file() or path.is_symlink():
            path.unlink()
            report["removed"].append(f"src/vibe/{name}")
    package_dir = toolchain / "src" / "vibe"
    if package_dir.is_dir():
        try:
            package_dir.rmdir()
            report["removed"].append("src/vibe")
        except OSError:
            pass
    source_dir = toolchain / "src"
    if source_dir.is_dir():
        try:
            source_dir.rmdir()
            report["removed"].append("src")
        except OSError:
            pass
    for name in WEB_FILES:
        path = toolchain / "bin" / "web" / name
        if path.is_file() or path.is_symlink():
            path.unlink()
            report["removed"].append(f"bin/web/{name}")
    web_dir = toolchain / "bin" / "web"
    if web_dir.is_dir():
        try:
            web_dir.rmdir()
            report["removed"].append("bin/web")
        except OSError:
            pass
    if templates.is_dir():
        shutil.rmtree(str(templates))
        report["removed"].append("templates")
    version = toolchain / VERSION_META
    if version.is_file():
        version.unlink()
        report["removed"].append(VERSION_META)
    if remove_launcher and home:
        launcher = Path(home) / ".local" / "bin" / "vibe"
        if launcher.is_symlink():
            try:
                target = launcher.resolve()
            except OSError:
                target = None
            if target == (toolchain / "bin" / "vibe").resolve():
                launcher.unlink()
                report["launchers"].append(str(launcher))
        command = vibe_root / "vibe.cmd"
        if command.is_file():
            command.unlink()
            report["launchers"].append(str(command))
    bin_dir = toolchain / "bin"
    if bin_dir.is_dir():
        try:
            bin_dir.rmdir()
            report["removed"].append("bin")
        except OSError:
            pass
    for child in sorted(toolchain.iterdir(), key=lambda item: item.name.lower()):
        report["kept"].append(child.name)
    return report


def _guard_pid_alive(pid):
    """True, wenn die PID zu einem lebenden Prozess gehoert."""
    if isinstance(pid, bool) or not isinstance(pid, int) or pid <= 0:
        return False
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    except OSError:
        return False
    return True


def running_installation(logs_dir, runner=None, which=None):
    """Nennt laufende Agentenläufe und Dashboard-/Server-Sitzungen dieser Installation.

    Ein Registereintrag in ``starting``/``running`` gilt nur dann als laufend,
    wenn seine tmux-Sitzung tatsächlich existiert. Ein nicht erreichbarer
    Socket oder eine unklare Abfrage wird aber nie als verwaist gewertet:
    Live-Einträge aus ``instances.json``/``runs.json`` sperren dann
    konservativ als ``nicht prüfbar``. Nur bestätigt fehlende Sitzungen mit
    toter/fehlender PID gelten als veraltet.

    Eine vorhandene, aber leere (oder nur aus Leerraum bestehende) ``runs.json``
    oder ``instances.json`` enthält nachweislich keine Einträge und sperrt wie
    eine fehlende Datei nicht. Nur nicht-leerer Inhalt, der nicht
    lesbar/auswertbar ist, bleibt ein Sperrgrund (``… ist nicht lesbar``).
    """
    reasons = []
    which = which or shutil.which
    tmux = which("tmux")
    runner = runner or subprocess.run
    logs_text = os.path.abspath(str(logs_dir))
    own_runtime = os.path.realpath(logs_text)
    explicit = str(os.environ.get("TMUX_TMPDIR") or "").strip()
    shared_ns = os.path.abspath(explicit) if explicit else os.path.join(logs_text, "tmux")

    def guard_env(namespace=None, legacy=False):
        env = dict(os.environ)
        env.pop("TMUX", None)
        env.pop("TMUX_PANE", None)
        if namespace is not None:
            env["TMUX_TMPDIR"] = os.path.abspath(str(namespace))
        elif legacy:
            pass
        return env

    def session_state(
        session, own_socket=False, tmux_tmpdir=None, legacy=False, tmux_server=None
    ):
        """True/False, wenn tmux die Sitzung prüfen kann; sonst None.

        Agentenläufe liegen seit V-026 auf einem eigenen tmux-Server; der
        Socket-Name ist dort der Sitzungsname. Dashboard und opencode-Server
        bleiben auf dem Standard-Server. Exit 1 ist nur bei nachweisbarer
        Abwesenheit (``can't find session``/``no server running``/leere
        Alt-Attrappe) ``False``; Verbindungsfehler sind ``None``.
        """
        if not tmux or not session:
            return None
        command = [tmux]
        if own_socket:
            command += ["-L", session]
        elif tmux_server and str(tmux_server) not in ("default", ""):
            command += ["-L", str(tmux_server)]
        command += ["has-session", "-t", session]
        kwargs = {"capture_output": True, "text": True, "timeout": 5}
        if tmux_tmpdir is not None:
            kwargs["env"] = guard_env(namespace=tmux_tmpdir)
        elif legacy:
            kwargs["env"] = guard_env(legacy=True)
        try:
            completed = runner(command, **kwargs)
        except (OSError, subprocess.SubprocessError):
            return None
        code = getattr(completed, "returncode", None)
        if code == 0:
            return True
        if code != 1:
            return None
        output = (
            str(getattr(completed, "stdout", "") or "")
            + str(getattr(completed, "stderr", "") or "")
        ).strip().lower()
        if not output:
            return False
        if "can't find session" in output or "cant find session" in output:
            return False
        if "no server running" in output:
            return False
        return None

    def runtime_marker(session, env):
        if not tmux or not session:
            return None
        command = [tmux, "show-environment", "-t", session, "VIBE_RUNTIME"]
        try:
            completed = runner(
                command, capture_output=True, text=True, timeout=5, env=env
            )
        except (OSError, subprocess.SubprocessError):
            return None
        if getattr(completed, "returncode", None) != 0:
            return None
        output = str(getattr(completed, "stdout", "") or "")
        prefix = "VIBE_RUNTIME="
        for line in reversed(output.strip().splitlines()):
            text = line.strip()
            if text.startswith(prefix):
                value = text[len(prefix) :].strip()
                return value or None
        return None

    runs_path = Path(logs_dir) / "runs.json"
    data = None
    if runs_path.exists():
        # B4: Eine leere (oder nur-Leerraum-) runs.json enthält nachweislich
        # keine Läufe und sperrt wie eine fehlende Datei nicht. Nur Inhalt,
        # der nicht lesbar/auswertbar ist, bleibt ein Sperrgrund.
        try:
            text = runs_path.read_text(encoding="utf-8")
        except OSError:
            reasons.append(f"Laufzustand {runs_path} ist nicht lesbar")
        else:
            if text.strip():
                try:
                    data = json.loads(text)
                except ValueError:
                    reasons.append(f"Laufzustand {runs_path} ist nicht lesbar")
    if isinstance(data, dict):
        for record in data.get("runs", []):
            if not isinstance(record, dict):
                continue
            if record.get("state") not in LIVE_RUN_STATES:
                continue
            run_id = record.get("id", "?")
            session = str(record.get("session") or "")
            recorded = str(record.get("tmux_tmpdir") or "").strip()
            if recorded:
                state = session_state(
                    session,
                    own_socket=True,
                    tmux_tmpdir=os.path.abspath(recorded),
                )
            else:
                state = session_state(session, own_socket=True, legacy=True)
            if state is False:
                continue
            if state is None:
                reasons.append(
                    f"Agentenlauf {run_id} ist {record.get('state')}; "
                    f"tmux-Sitzung {session or '(ohne Angabe)'} nicht prüfbar"
                )
            else:
                reasons.append(f"Agentenlauf {run_id} ist {record.get('state')}")

    instances_path = Path(logs_dir) / "instances.json"
    instances = []
    if instances_path.exists():
        try:
            text = instances_path.read_text(encoding="utf-8")
        except OSError:
            reasons.append(f"Instanzregister {instances_path} ist nicht lesbar")
        else:
            if text.strip():
                try:
                    registry = json.loads(text)
                except ValueError:
                    reasons.append(f"Instanzregister {instances_path} ist nicht lesbar")
                else:
                    if not isinstance(registry, dict) or not isinstance(
                        registry.get("instances"), list
                    ):
                        reasons.append(
                            f"Instanzregister {instances_path} ist nicht lesbar"
                        )
                    else:
                        instances = registry.get("instances", [])
    for entry in instances:
        if not isinstance(entry, dict):
            continue
        instance_id = entry.get("id", "?")
        kind = entry.get("kind", "?")
        session = str(entry.get("session") or "").strip()
        recorded = str(entry.get("tmux_tmpdir") or "").strip()
        namespace = os.path.abspath(recorded) if recorded else os.path.join(logs_text, "tmux")
        server = str(entry.get("tmux_server") or "default")
        state = session_state(
            session, own_socket=False, tmux_tmpdir=namespace, tmux_server=server
        )
        if state is True:
            reasons.append(
                f"Instanz {instance_id} ({kind}) läuft; tmux-Sitzung {session} vorhanden"
            )
        elif state is None:
            reasons.append(
                f"Instanz {instance_id} ({kind}): tmux-Sitzung "
                f"{session or '(ohne Angabe)'} im Namensraum {namespace} "
                "nicht prüfbar (nicht erreichbar)"
            )
        elif state is False and _guard_pid_alive(entry.get("pid")):
            reasons.append(
                f"Instanz {instance_id} ({kind}): tmux-Sitzung {session} fehlt, "
                f"Prozess {entry.get('pid')} lebt noch; nicht prüfbar"
            )

    shared_env = guard_env(namespace=shared_ns)
    legacy_env = guard_env(legacy=True)
    contexts = [shared_env]
    if legacy_env.get("TMUX_TMPDIR") != shared_env.get("TMUX_TMPDIR"):
        contexts.append(legacy_env)
    for session in ("vibe-ui", "vibe-ui-dev", "vibe-server", "vibe-server-dev"):
        blocking = False
        for env in contexts:
            namespace = env.get("TMUX_TMPDIR") or None
            state = session_state(
                session,
                legacy=namespace is None,
                **( {"tmux_tmpdir": namespace} if namespace else {} ),
            )
            if state is not True:
                continue
            marker = runtime_marker(session, env)
            if marker and os.path.realpath(os.path.abspath(marker)) != own_runtime:
                continue
            blocking = True
            break
        if blocking:
            reasons.append(f"tmux-Sitzung {session} läuft")
    return reasons


def install_launcher(vibe_root, home, info, timestamp=None):
    """Legt den Startbefehl an; vorhandene Dateien werden gesichert, nie gelöscht."""
    vibe_root = Path(vibe_root)
    home = Path(home)
    timestamp = timestamp or time.strftime("%Y%m%d-%H%M%S")
    if info.get("os") == "windows":
        launcher = vibe_root / "vibe.cmd"
        content = (
            "@echo off\r\n"
            "setlocal\r\n"
            "py -3 \"%~dp0bin\\vibe\" %*\r\n"
        )
        backed_up = None
        existed = launcher.exists()
        if launcher.exists():
            existing = launcher.read_text(encoding="utf-8", errors="replace").replace("\r\n", "\n")
            if existing != content.replace("\r\n", "\n"):
                backup = launcher.with_name(f"vibe.cmd.bak-{timestamp}")
                counter = 1
                while backup.exists():
                    backup = launcher.with_name(f"vibe.cmd.bak-{timestamp}-{counter}")
                    counter += 1
                os.replace(str(launcher), str(backup))
                backed_up = str(backup)
        _write_text_atomic(launcher, content)
        return {"path": str(launcher), "backed_up": backed_up, "created": not existed}

    target = vibe_root / "bin" / "vibe"
    launcher = home / ".local" / "bin" / "vibe"
    launcher.parent.mkdir(parents=True, exist_ok=True)
    backed_up = None
    if launcher.exists() or launcher.is_symlink():
        try:
            already_linked = launcher.is_symlink() and launcher.resolve() == target.resolve()
        except OSError:
            already_linked = False
        if already_linked:
            return {"path": str(launcher), "backed_up": None, "created": False}
        backup = launcher.with_name(f"vibe.bak-{timestamp}")
        counter = 1
        while backup.exists():
            backup = launcher.with_name(f"vibe.bak-{timestamp}-{counter}")
            counter += 1
        os.replace(str(launcher), str(backup))
        backed_up = str(backup)
    os.symlink(str(target), str(launcher))
    return {"path": str(launcher), "backed_up": backed_up, "created": True}


def register_projects(workspace, install):
    """Ergänzt fehlende .vibe/project.env im Workspace; Vorlagen kommen aus dem Installationsort."""
    vibe_root = Path(workspace)
    toolchain = Path(install)
    result = {"projects": [], "created": [], "warnings": []}
    if not vibe_root.is_dir():
        return result
    for child in sorted(vibe_root.iterdir(), key=lambda item: item.name.lower()):
        if child.name.startswith(("_", ".")) or not child.is_dir():
            continue
        if not (child / ".git").exists():
            continue
        entry = {"project": child.name, "type": None, "created": False}
        project_env = child / ".vibe" / "project.env"
        if project_env.exists():
            result["projects"].append(entry)
            continue
        project_type = "android" if (child / "gradlew").exists() else "generic"
        source = toolchain / "templates" / project_type / ".vibe" / "project.env"
        if not source.is_file():
            source = toolchain / "templates" / "generic" / ".vibe" / "project.env"
        if not source.is_file():
            result["warnings"].append(
                f"Vorlage für {child.name} fehlt; .vibe/project.env wurde nicht angelegt."
            )
            result["projects"].append(entry)
            continue
        project_env.parent.mkdir(parents=True, exist_ok=True)
        _copy_file(source, project_env)
        entry["type"] = project_type
        entry["created"] = True
        result["created"].append(child.name)
        result["projects"].append(entry)
    return result


def verify_installation(vibe_root):
    """Prüft die installierten Dateien und die Python-Version."""
    toolchain = Path(vibe_root)
    checks = []
    for name in LAUNCHER_FILES:
        path = toolchain / "bin" / name
        checks.append(
            {
                "label": f"Launcher bin/{name}",
                "ok": path.is_file(),
                "hint": "Setup erneut ausführen",
            }
        )
    for name in PACKAGE_FILES:
        path = toolchain / "src" / "vibe" / name
        checks.append(
            {
                "label": f"Paketmodul src/vibe/{name}",
                "ok": path.is_file(),
                "hint": "Setup erneut ausführen",
            }
        )
    for name in WEB_FILES:
        path = toolchain / "bin" / "web" / name
        checks.append({"label": f"Webdatei bin/web/{name}", "ok": path.is_file(), "hint": "Setup erneut ausführen"})
    for name in ("vibe", "vibe-run.sh"):
        path = toolchain / "bin" / name
        checks.append({"label": f"Ausführbar bin/{name}", "ok": path.is_file() and os.access(str(path), os.X_OK), "hint": "chmod +x setzen"})
    template = toolchain / "templates" / "generic" / ".vibe" / "project.env"
    checks.append({"label": "Vorlagen installiert", "ok": template.is_file(), "hint": "Setup erneut ausführen"})
    checks.append(
        {
            "label": "Versionskennung version.json",
            "ok": read_installed_version(vibe_root) is not None,
            "hint": "Setup --update ausführen",
        }
    )
    checks.append({"label": f"Python {MIN_PYTHON[0]}.{MIN_PYTHON[1]}+", "ok": python_ok(), "hint": "Python aktualisieren"})
    verify_dir = toolchain / "verify"
    marker = verify_dir / "verify-marker.txt"
    hash_file = verify_dir / "verify.sha256"
    for name in ("verify-marker.txt", "verify.sha256"):
        checks.append(
            {
                "label": f"Android-Abnahme verify/{name}",
                "ok": (verify_dir / name).is_file(),
                "hint": "Setup erneut ausführen",
            }
        )
    consistent = False
    if marker.is_file() and hash_file.is_file():
        try:
            digest = hashlib.sha256(marker.read_bytes()).hexdigest()
            first_line = hash_file.read_text(encoding="utf-8").splitlines()[0]
            consistent = first_line.strip() == f"{digest}  verify-marker.txt"
        except (OSError, IndexError):
            consistent = False
    checks.append(
        {
            "label": "Android-Abnahme verify/ stimmig",
            "ok": consistent,
            "hint": "Setup erneut ausführen",
        }
    )
    return checks


def parse_args(argv=None, lang=DEFAULT_LANGUAGE):
    t = Translator(lang)
    parser = argparse.ArgumentParser(
        prog="setup-vibe.py",
        description=t("help_description"),
    )
    try:
        version_text = (KIT / VERSION_FILE).read_text(encoding="utf-8").strip() or UNKNOWN_VERSION
    except OSError:
        version_text = UNKNOWN_VERSION
    parser.add_argument(
        "--version",
        action="version",
        version=f"vibe-Setup {version_text}",
        help=t("help_version"),
    )
    parser.add_argument("--vibe", "--workspace", dest="vibe", metavar="PFAD",
                        help=t("help_vibe"))
    parser.add_argument("--install", metavar="PFAD", help=t("help_install"))
    parser.add_argument("--logs", metavar="PFAD", help=t("help_logs"))
    parser.add_argument("--data", metavar="PFAD", help=t("help_data"))
    parser.add_argument("--source", metavar="VERZEICHNIS", help=t("help_source"))
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--reuse", action="store_true", help=t("help_reuse"))
    mode.add_argument("--update", action="store_true", help=t("help_update"))
    mode.add_argument("--rollback", action="store_true", help=t("help_rollback"))
    mode.add_argument("--uninstall", action="store_true", help=t("help_uninstall"))
    parser.add_argument("--backup", metavar="NAME", help=t("help_backup"))
    parser.add_argument("--force", action="store_true", help=t("help_force"))
    parser.add_argument("--yes", "-y", action="store_true", help=t("help_yes"))
    parser.add_argument("--set-default", action="store_true", help=t("help_set_default"))
    parser.add_argument("--install-deps", action="store_true", help=t("help_install_deps"))
    parser.add_argument("--skip-deps", action="store_true", help=t("help_skip_deps"))
    parser.add_argument(
        "--dry-run",
        "--preview",
        dest="dry_run",
        action="store_true",
        help=t("help_dry_run"),
    )
    parser.add_argument("--no-register", action="store_true", help=t("help_no_register"))
    parser.add_argument("--no-launcher", action="store_true", help=t("help_no_launcher"))
    parser.add_argument(
        "--no-start",
        action="store_true",
        help=t("help_no_start"),
    )
    parser.add_argument(
        "--lang",
        choices=SUPPORTED_LANGUAGES,
        help=t("help_lang"),
    )
    parser.add_argument(
        "--harness",
        choices=vibe_harness.harness_ids(),
        help=t("help_harness"),
    )
    return parser.parse_args(argv)


def _health_probe(url, timeout=0.5):
    """Prüft den Health-Endpunkt des Dashboards ohne Zusatzabhängigkeit."""
    import urllib.request

    try:
        with urllib.request.urlopen(url, timeout=timeout) as response:
            status = getattr(response, "status", None)
            if status is None:
                status = response.getcode()
            return status == 200
    except (OSError, ValueError):
        return False


def _open_browser(url):
    """Öffnet die Einrichtungsseite im Standardbrowser."""
    import webbrowser

    return webbrowser.open(url)


def _dashboard_urls(environ):
    """Health- und Einrichtungsadresse aus aufgelösten Ports und Bindung."""
    bind = str(environ.get("VIBE_UI_BIND") or vibe_paths.DEFAULT_UI_BIND)
    port = str(environ.get("VIBE_UI_PORT") or vibe_paths.PROFILE_UI_PORTS.get("prod", 8787))
    try:
        paths = vibe_paths.resolve(environ=environ)
    except (vibe_paths.ConfigError, OSError):
        paths = None
    if paths is not None:
        bind = str(paths.ui_bind)
        port = str(paths.ui_port)
    probe_host = "127.0.0.1" if bind in ("0.0.0.0", "::", "[::]") else bind
    return (
        f"http://{probe_host}:{port}/api/health",
        f"http://{probe_host}:{port}/#/setup",
    )


def _start_dashboard(launcher, target, environ, runner, health_probe, opener, sleep, tr, output):
    """Startet das Dashboard, wartet auf /api/health und öffnet #/setup.

    Schlägt Start oder Bereitschaft fehl, nennt die Ausgabe die manuelle
    Adresse; der Setup selbst bleibt erfolgreich (Exit 0). Tests injizieren
    ``runner``, ``health_probe``, ``opener`` und ``sleep`` und öffnen so weder
    Prozesse noch Netzwerk oder Browser.
    """
    health_url, manual_url = _dashboard_urls(environ)
    command = [
        str(launcher) if launcher else str(Path(target) / "bin" / "vibe"),
        "ui",
        "start",
    ]
    output(tr("start_running"))
    detail = ""
    started = False
    try:
        completed = runner(command, capture_output=True, text=True, timeout=120)
    except subprocess.TimeoutExpired:
        detail = "timeout"
    except OSError as error:
        detail = str(error)
    else:
        if getattr(completed, "returncode", 1) == 0:
            started = True
        else:
            lines = (
                (getattr(completed, "stderr", "") or getattr(completed, "stdout", "") or "")
                .strip()
                .splitlines()
            )
            detail = lines[0] if lines else f"exit {completed.returncode}"
    if not started:
        output(tr("start_failed", detail=detail))
        output(tr("start_manual", url=manual_url))
        return
    ready = False
    for _ in range(START_ATTEMPTS):
        if health_probe(health_url):
            ready = True
            break
        sleep(START_INTERVAL_SECONDS)
    if not ready:
        output(tr("start_not_ready", seconds=START_TIMEOUT_SECONDS))
        output(tr("start_manual", url=manual_url))
        return
    try:
        opened = opener(manual_url)
    except Exception:
        output(tr("start_manual", url=manual_url))
        return
    if opened is False:
        output(tr("start_manual", url=manual_url))
        return
    output(tr("start_ready", url=manual_url))


def main(argv=None, input_fn=None, output=print, which=None, runner=None,
         platform_info=None, home=None, kit=None, interactive=None,
         is_root=None, has_sudo=None, environ=None, ui_language=None,
         health_probe=None, opener=None, sleep=None, python_version=None):
    """Führt den Setup aus und liefert 0 (fertig), 1 (Fehler) oder 2 (unvollständig).

    ``environ`` ist die einzige Quelle für Pfadauflösungen; ``None`` behält
    das Verhalten der Prozessumgebung. So kann ein Test den Setup mit einer
    bereinigten Umgebung und eigenen Temp-Pfaden aufrufen, ohne die laufende
    Installation zu berühren (B17). ``ui_language``, ``health_probe``,
    ``opener`` und ``sleep`` sind injizierbare Abhängigkeiten für Sprache und
    Dashboard-Start (GH-296).
    """
    environ = os.environ if environ is None else environ
    # GH-447: Der ursprüngliche PATH des Aufrufers; _prepend_user_bin mutiert
    # environ später, die Ausgabe muss aber zur Shell des Nutzers passen.
    caller_path = environ.get("PATH") or ""
    input_fn = input_fn or input
    which = which or shutil.which
    runner = runner or subprocess.run
    info = platform_info or detect_platform(which=which)
    language = resolve_language(_argv_option(argv, "--lang"), environ, info, ui_language)
    options = parse_args(argv, lang=language)
    language = resolve_language(options.lang, environ, info, ui_language)
    tr = Translator(language)
    # Eine ausdrücklich benannte Quelle hat Vorrang vor dem übergebenen Kit.
    kit = Path(options.source) if options.source else (Path(kit) if kit else KIT)
    home = Path(home) if home else Path(
        environ.get("HOME") or os.path.expanduser("~")
    )
    interactive = sys.stdin.isatty() if interactive is None else interactive
    is_root = os.geteuid() == 0 if is_root is None and hasattr(os, "geteuid") else bool(is_root)
    has_sudo = shutil.which("sudo") is not None if has_sudo is None else has_sudo
    timestamp = time.strftime("%Y%m%d-%H%M%S")

    # GH-296: Der Python-Check läuft vor allen Schreibvorgängen.
    current_python = python_ok(python_version)
    if not current_python:
        output(tr("python_too_old"))
        return 1

    if not interactive and not options.yes and not options.dry_run:
        output(tr("non_interactive_requires_yes"))
        return 1

    output(tr("banner"))
    output(tr("detected", label=info["label"]))
    if info.get("container"):
        output(tr("container_note"))
    if info.get("wsl"):
        output(tr("wsl_note"))
    if info.get("immutable") and not info.get("container"):
        output(tr("immutable_note"))

    try:
        if options.vibe:
            raw_workspace = options.vibe
        else:
            configured_workspace = _configured_path("workspace", "VIBE", environ)
            default_ws = configured_workspace or (Path(home) / DEFAULT_WORKSPACE_NAME)
            if interactive and not options.yes:
                answer = input_fn(tr("workspace_prompt", default=default_ws)).strip()
                raw_workspace = answer or str(default_ws)
            else:
                raw_workspace = str(default_ws)
                if configured_workspace is None:
                    output(tr("default_workspace_note", path=default_ws))
        workspace = Path(validate_target(raw_workspace, kit, home))

        if options.install:
            raw_install = options.install
        else:
            default_inst = default_install(workspace, environ=environ)
            if interactive and not options.yes:
                answer = input_fn(tr("install_prompt", default=default_inst)).strip()
                raw_install = answer or str(default_inst)
            else:
                raw_install = str(default_inst)
        target = Path(validate_install(raw_install, workspace, kit, home))

        if options.logs:
            raw_logs = options.logs
        else:
            default_log = default_logs(workspace, environ=environ)
            if interactive and not options.yes:
                answer = input_fn(tr("logs_prompt", default=default_log)).strip()
                raw_logs = answer or str(default_log)
            else:
                raw_logs = str(default_log)
        logs_dir = Path(validate_logs(raw_logs, workspace, target, kit, home))

        if options.data is not None:
            raw_data = options.data
        else:
            default_data_dir = default_data(workspace, environ=environ)
            if interactive and not options.yes:
                answer = input_fn(tr("data_prompt", default=default_data_dir)).strip()
                raw_data = answer or str(default_data_dir)
            else:
                raw_data = str(default_data_dir)
        data_dir = Path(validate_data(raw_data, workspace, target, logs_dir, kit, home))
    except SetupError as error:
        output(tr("error", text=str(error)))
        return 1
    output(tr("workspace_label", path=workspace))
    output(tr("install_label", path=target))
    output(tr("logs_label", path=logs_dir))
    output(tr("data_label", path=data_dir))

    # B17: Ein --update darf die laufende Instanz nicht verändern. Das gilt
    # auch für ein ausdrückliches --install, wenn es auf dieselbe Installation
    # zeigt (VIBE_INSTALL aus environ/Konfiguration). Nur Ziele außerhalb der
    # laufenden Installation sind ohne --source erlaubt. Die Vorschau bleibt
    # gefahrlos möglich und erklärt die Autorisierung.
    # Nur der produktive Pfad aus der übergebenen Umgebung markiert die
    # laufende Installation; ein zuvor in der Testkonfiguration gespeicherter
    # Pfad ist gerade kein Produktivpfad.
    running_install = environ.get("VIBE_INSTALL")
    implicit_running = not options.install and detect_existing(target)["toolchain"]
    explicit_running = bool(running_install) and (
        Path(target).resolve(strict=False)
        == Path(os.path.abspath(os.path.expanduser(str(running_install)))).resolve(strict=False)
    )
    if options.update and not options.source and (implicit_running or explicit_running):
        guard = tr("guard_running_install")
        if not options.dry_run:
            output(tr("error", text=guard))
            return 1
        output("(dry-run) " + guard)

    if options.backup and not options.rollback:
        output(tr("backup_requires_rollback"))
        return 1
    if options.rollback:
        try:
            chosen = select_backup(target, options.backup)
        except SetupError as error:
            output(tr("error", text=str(error)))
            return 1
        if options.dry_run:
            output(tr("rollback_dry_run", name=chosen.name))
            return 0
        if not options.force:
            reasons = running_installation(logs_dir, runner=runner, which=which)
            if reasons:
                output(tr("rollback_in_use"))
                for reason in reasons:
                    output("  - " + reason)
                output(tr("rollback_force_hint"))
                return 1
        try:
            report = rollback(target, options.backup)
        except (SetupError, OSError) as error:
            output(tr("rollback_failed", error=str(error)))
            return 1
        output(tr("rollback_done", name=report["backup"]))
        output(tr("restored_count", count=len(report["restored"])))
        if report["removed"]:
            output(tr("removed_new", count=len(report["removed"])))
        return 0
    if options.uninstall:
        if options.dry_run:
            toolchain = target
            removable = [
                f"bin/{name}" for name in LAUNCHER_FILES if (toolchain / "bin" / name).exists()
            ]
            removable += [
                f"src/vibe/{name}"
                for name in PACKAGE_FILES
                if (toolchain / "src" / "vibe" / name).exists()
            ]
            if (toolchain / "templates").is_dir():
                removable.append("templates")
            if (toolchain / VERSION_META).is_file():
                removable.append(VERSION_META)
            output(tr("uninstall_dry_run_head", count=len(removable)))
            for relative in removable:
                output("  - " + relative)
            if (toolchain / "templates").is_dir():
                output(tr("uninstall_templates_note"))
            output(tr("uninstall_runtime_note"))
            return 0
        if not options.yes and not interactive:
            output(tr("uninstall_requires_yes"))
            return 1
        if interactive and not options.yes:
            answer = input_fn(tr("uninstall_prompt")).strip().lower()
            if not (answer.startswith("j") or answer.startswith("y")):
                output(tr("uninstall_cancelled"))
                return 1
        if not options.force:
            reasons = running_installation(logs_dir, runner=runner, which=which)
            if reasons:
                output(tr("uninstall_in_use"))
                for reason in reasons:
                    output("  - " + reason)
                output(tr("uninstall_force_hint"))
                return 1
        try:
            report = uninstall(target, home=home, remove_launcher=not options.no_launcher)
        except (SetupError, OSError) as error:
            output(tr("uninstall_failed", error=str(error)))
            return 1
        if report["missing"]:
            output(tr("uninstall_missing"))
            return 0
        output(tr("uninstall_done", count=len(report["removed"])))
        if report["backup"]:
            output(tr("templates_backed_up", path=report["backup"]))
        for launcher in report["launchers"]:
            output(tr("launcher_removed", path=launcher))
        if report["kept"]:
            output(tr("kept", names=", ".join(report["kept"])))
        output(tr("projects_untouched"))
        return 0

    # Harness-Auswahl (AP04): Eine gespeicherte Auswahl bleibt bei Updates
    # erhalten; --harness setzt sie bewusst neu. Ohne Datei und ohne Angabe
    # bleibt opencode der Standard, damit bestehende Installationen ihr
    # Verhalten nicht ändern. GH-296: Die interaktive Frage nennt nur OpenCode
    # und dessen Voraussetzungen; --harness bleibt rückwärtskompatibel.
    state_dir = target
    selection_file = Path(vibe_harness.selection_path(state_dir))
    stored_harness = None
    if selection_file.exists():
        try:
            stored_harness = vibe_harness.read_selection(state_dir)
        except vibe_harness.HarnessError as error:
            output(tr("error", text=str(error)))
            return 1
    if options.harness:
        chosen_harness = options.harness
    elif stored_harness:
        chosen_harness = stored_harness
    elif interactive and not options.yes:
        answer = input_fn(tr("harness_prompt")).strip()
        try:
            chosen_harness = vibe_harness.definition(answer or vibe_harness.DEFAULT_HARNESS)["id"]
        except vibe_harness.HarnessError as error:
            output(tr("error", text=str(error)))
            return 1
        if chosen_harness == "opencode":
            output(tr("harness_prereq"))
    else:
        chosen_harness = vibe_harness.DEFAULT_HARNESS
    output(tr("harness_label", harness=chosen_harness))

    existing = detect_existing(target)
    if options.reuse:
        mode = "reuse"
    elif options.update:
        mode = "update"
    elif existing["toolchain"]:
        if interactive:
            runtime = ", ".join(existing["runtime"]) or "-"
            output(
                tr(
                    "existing_found",
                    launchers=len(existing["launchers"]),
                    total_launchers=len(LAUNCHER_FILES),
                    packages=len(existing["packages"]),
                    total_packages=len(PACKAGE_FILES),
                    runtime=runtime,
                )
            )
            answer = input_fn(tr("existing_prompt")).strip().lower()
            if answer in ("q", "abbrechen", "quit"):
                output(tr("setup_cancelled"))
                return 1
            if answer in ("a", "aktualisieren", "update", "u"):
                mode = "update"
            elif answer in ("", "w", "wiederverwenden", "reuse", "r"):
                mode = "reuse"
            else:
                output(tr("unknown_choice"))
                return 1
        else:
            mode = "reuse"
    else:
        mode = "update"

    # GH-297: Der geführte Übergang steht vor der Werkzeugprüfung. Fehlt oder
    # fehlerhaft ist das Kartenpaket, bleibt die bisherige Ausgabe erhalten.
    guide = load_dashboard_guide(language)
    if guide:
        try:
            guide_output = guide_lines(guide, info, tr)
        except (AttributeError, KeyError, TypeError, ValueError):
            guide_output = []
        for line in guide_output:
            output(line)

    report = dependency_report(
        info, _dependency_which(which, home), harness=chosen_harness, translator=tr
    )
    missing = [item for item in report if item["required"] and not item["present"]]
    output(tr("tools_header"))
    for item in report:
        status = "tool_present" if item["present"] else "tool_missing"
        output(tr(status, name=item["name"], why=item["why"]))
        if not item["present"] and item["hint"]:
            output(tr("tool_hint", hint=item["hint"]))
    installable = [item["name"] for item in missing if item["installable"]]

    # GH-366: Ist der globale npm-Prefix nicht beschreibbar, bietet der Setup
    # die nutzerlokale Installation an. Die Abfrage ist rein lesend und läuft
    # nur, wenn ein npm-installierbares Harness-Werkzeug fehlt.
    npm_prefix = None
    if not options.skip_deps and any(name in ("opencode", "pi") for name in installable):
        npm_prefix = vibe_harness.user_npm_prefix(
            runner=_npm_prefix_runner(runner), environ=environ
        )
    if npm_prefix:
        output(tr("npm_prefix_note", path=npm_prefix))

    # GH-296: Auch ohne Zustimmung zur Installation zeigt der Setup den
    # kopierbaren Sammelbefehl der fehlenden Werkzeuge (OS-spezifisch).
    command_prefix = privilege_prefix(info, is_root, has_sudo)
    display_commands = install_commands(
        info, installable, command_prefix, npm_prefix=npm_prefix
    )
    if installable and not display_commands and not options.skip_deps:
        display_commands = install_commands(info, installable, [], npm_prefix=npm_prefix)
        if display_commands:
            output(tr("install_commands_no_privileges"))
    if display_commands:
        output(tr("install_commands_header"))
        for command in display_commands:
            output("  " + " ".join(command))

    # F1-7: Die persönliche Konfiguration gehört der laufenden Installation.
    # Ein Installationsziel, das von profiles.prod abweicht, lässt sie
    # unverändert; nur --set-default schreibt den neuen Standard.
    configured_install = _default_profile_install(environ)
    keep_default_profile = bool(
        configured_install
        and not options.set_default
        and not _same_install_target(configured_install, target)
    )

    if options.dry_run:
        try:
            plan = build_install_plan(
                kit, target, mode=mode, timestamp=timestamp, runner=runner
            )
        except SetupError as error:
            output(tr("error", text=str(error)))
            return 1
        harness_plan = vibe_harness.setup_plan(chosen_harness, npm_prefix=npm_prefix)
        output(tr("dry_run_harness_hint", hint=harness_plan["hint"]))
        output(tr("dry_run_harness_official", official=harness_plan["official"]))
        if harness_plan["install_command"]:
            output(tr("dry_run_harness_install", command=" ".join(harness_plan["install_command"])))
        for line in describe_plan(plan):
            output(line)
        if keep_default_profile:
            output(tr("dry_run_profile_kept", path=configured_install))
        else:
            output(
                tr(
                    "dry_run_config",
                    path=vibe_paths.default_config_path(environ),
                    workspace=workspace,
                    install=target,
                    logs=logs_dir,
                    data=data_dir,
                )
            )
        output(
            tr(
                "dry_run_tail",
                target=target,
                workspace=workspace,
                logs=logs_dir,
                data=data_dir,
                mode=mode,
            )
        )
        return 0

    if mode == "update" and existing["toolchain"] and not options.force:
        reasons = running_installation(logs_dir, runner=runner, which=which)
        if reasons:
            output(tr("in_use_update"))
            for reason in reasons:
                output("  - " + reason)
            output(tr("update_force_hint"))
            return 1

    dependency_failed = False
    if missing and installable and not options.skip_deps:
        do_install = bool(options.install_deps)
        if interactive and not options.yes and not options.install_deps:
            answer = input_fn(tr("install_deps_prompt")).strip().lower()
            do_install = answer.startswith("j") or answer.startswith("y")
        if do_install:
            npm_declined = False
            if npm_prefix and interactive and not options.yes and not options.install_deps:
                answer = input_fn(tr("npm_prefix_prompt", path=npm_prefix)).strip().lower()
                if not (answer.startswith("j") or answer.startswith("y")):
                    output(tr("npm_prefix_declined"))
                    npm_declined = True
            commands = install_commands(
                info,
                installable,
                command_prefix,
                npm_prefix=npm_prefix if not npm_declined else None,
            )
            if npm_declined:
                commands = [
                    command for command in commands if command[:2] != ["npm", "install"]
                ]
            if not commands and not npm_declined:
                output(tr("no_privileges"))
            for command in commands:
                output(tr("executing", command=" ".join(command)))
                try:
                    completed = runner(command, capture_output=True, text=True, timeout=1800)
                except subprocess.TimeoutExpired:
                    output(tr("command_timeout", program=command[0]))
                    dependency_failed = True
                    continue
                except OSError as error:
                    output(tr("command_start_error", program=command[0], error=str(error)))
                    dependency_failed = True
                    continue
                if completed.returncode != 0:
                    detail = (completed.stderr or completed.stdout or "").strip().splitlines()
                    if detail:
                        output(
                            tr(
                                "command_failed_detail",
                                program=command[0],
                                code=completed.returncode,
                                detail=detail[0],
                            )
                        )
                    else:
                        output(tr("command_failed", program=command[0], code=completed.returncode))
                    dependency_failed = True
                elif (
                    npm_prefix
                    and not npm_declined
                    and command[:2] == ["npm", "install"]
                ):
                    _prepend_user_bin(environ, npm_prefix)

    files = None
    launcher = None
    try:
        files = install_program_files(kit, target, mode=mode, timestamp=timestamp, runner=runner)
        if not options.no_launcher:
            launcher = install_launcher(target, home, info, timestamp=timestamp)
        registration = None
        if not options.no_register:
            if interactive and not options.yes:
                answer = input_fn(tr("register_prompt")).strip().lower()
                if not answer.startswith("n"):
                    registration = register_projects(workspace, target)
            else:
                registration = register_projects(workspace, target)
    except (SetupError, OSError) as error:
        if files is not None:
            try:
                state = _undo_install(target, files, launcher=launcher)
            except (SetupError, OSError) as undo_error:
                output(tr("install_failed", error=str(error)))
                output(tr("restore_failed", error=str(undo_error)))
                return 1
            if state == "restored":
                output(tr("install_aborted_restored", error=str(error)))
            else:
                output(tr("install_aborted_nothing", error=str(error)))
            return 1
        output(tr("install_failed", error=str(error)))
        return 1

    # Eine bestehende Auswahl wird beim Update nicht neu geschrieben; ohne
    # Datei oder mit --harness wird die getroffene Wahl gespeichert.
    if options.harness or not selection_file.exists():
        try:
            vibe_harness.write_selection(state_dir, chosen_harness)
        except (vibe_harness.HarnessError, OSError) as error:
            output(tr("harness_save_failed", error=str(error)))
            return 1

    # GH-412: Die vom Setup aufgelöste Sprache in ui.json übernehmen, solange
    # dort noch keine Sprache konfiguriert ist. Eine bestehende Nutzerwahl und
    # andere Felder (Kennwort-Hash, Allowlist, ...) bleiben unverändert.
    try:
        ui_data = vibe_ui_config.load(state_dir)
        if not ui_data.get("language"):
            ui_data["language"] = language
            vibe_ui_config.save(state_dir, ui_data)
    except (vibe_ui_config.ConfigError, OSError) as error:
        output(tr("warning", text=str(error)))

    try:
        for directory in (workspace, logs_dir, data_dir):
            directory.mkdir(parents=True, exist_ok=True)
        if keep_default_profile:
            saved = {
                "path": str(vibe_paths.default_config_path(environ)),
                "changed": False,
                "backup": None,
            }
            output(tr("config_not_changed", install=configured_install))
        else:
            saved = save_paths_config(
                workspace, target, logs_dir, timestamp=timestamp, environ=environ, data=data_dir
            )
    except (SetupError, OSError) as error:
        output(tr("error", text=str(error)))
        output(
            tr(
                "config_fallback",
                workspace=workspace,
                install=target,
                logs=logs_dir,
                data=data_dir,
            )
        )
        return 2
    if saved["changed"]:
        output(tr("config_updated", path=saved["path"]))
        if saved["backup"]:
            output(tr("config_backup", path=saved["backup"]))
    for variable, chosen in (
        ("VIBE", workspace),
        ("VIBE_INSTALL", target),
        ("VIBE_RUNTIME", logs_dir),
        ("VIBE_DATA", data_dir),
    ):
        value = environ.get(variable)
        if value and os.path.abspath(os.path.expanduser(value)) != str(chosen):
            output(tr("env_override", variable=variable, value=value))
    for warning in files["warnings"]:
        output(tr("warning", text=warning))
    output(tr("install_summary", copied=len(files["copied"]), skipped=len(files["skipped"])))
    version = files["version"]["to"]
    version_line = tr("version_line", version=version["version"])
    if version.get("commit"):
        version_line += f" (Commit {version['commit']})"
    output(version_line)
    if files["backed_up"]:
        output(tr("backup_line", path=files["backup"], count=len(files["backed_up"])))
    if launcher:
        output(tr("launcher_line", path=launcher["path"]))
        if launcher.get("backed_up"):
            output(tr("launcher_backup_line", path=launcher["backed_up"]))
    if registration is not None:
        line = tr("projects_line", count=len(registration["projects"]))
        if registration["created"]:
            line += tr("projects_created", names=", ".join(registration["created"]))
        output(line)
        for warning in registration["warnings"]:
            output(tr("warning", text=warning))

    checks = verify_installation(target)
    for check in checks:
        if not check["ok"]:
            output(tr("check_failed", label=check["label"], hint=check["hint"]))

    report = dependency_report(
        info, _dependency_which(which, home), harness=chosen_harness, translator=tr
    )
    remaining = [item for item in report if item["required"] and not item["present"]]
    # --skip-deps nimmt die Werkzeugprüfung aus dem Lauf heraus; fehlende
    # Werkzeuge werden weiterhin gemeldet, sollen den Setup aber nicht als
    # unvollständig markieren (B17: isolierte Läufe schalten die Prüfung ab).
    harness_scoped = {
        dependency["name"]
        for dependency in DEPENDENCIES
        if dependency.get("harnesses") and dependency["name"] in ("opencode", "pi")
    }
    remaining_names = {item["name"] for item in remaining}
    if (remaining or dependency_failed) and not options.skip_deps:
        # GH-366: Fehlt nur der Harness, startet das Dashboard trotzdem; der
        # Setup-Assistent kann OpenCode später nachinstallieren. Systemwerkzeuge
        # und fehlgeschlagene Installationen bleiben ein harter Abbruch.
        if remaining and not dependency_failed and remaining_names <= harness_scoped:
            output(tr("incomplete_harness_warning", names=", ".join(sorted(remaining_names))))
        else:
            output(tr("incomplete", names=", ".join(item["name"] for item in remaining)))
            output(tr("incomplete_hint"))
            return 2
    if remaining and options.skip_deps:
        output(tr("skipped_deps", names=", ".join(item["name"] for item in remaining)))
    output(tr("completion"))
    if not options.no_start:
        _start_dashboard(
            (launcher or {}).get("path"),
            target,
            environ,
            runner,
            health_probe or _health_probe,
            opener or _open_browser,
            sleep or time.sleep,
            tr,
            output,
        )
    launcher_dir = Path(launcher["path"]).parent if launcher else None
    if (
        launcher_dir is not None
        and info.get("os") != "windows"
        and not _path_contains_directory(caller_path, launcher_dir)
    ):
        output(tr("next_steps_launcher", quoted=shlex.quote(str(launcher["path"]))))
        output(
            tr(
                "path_hint",
                directory=str(launcher_dir),
                quoted=shlex.quote(str(launcher_dir)),
            )
        )
    else:
        output(tr("next_steps"))
    if info.get("os") == "windows":
        output(tr("windows_note"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
