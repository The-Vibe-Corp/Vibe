#!/usr/bin/env python3
"""Nutzungstexte, Zeitgrenzen und Editor-Aufruf der CLI (CORE-104).

Die Texte gehören zur Kommandooberfläche und nicht in die Domänenmodule.
``vibe_gates`` bleibt optional, damit eine Teilinstallation ohne dieses
Modul weiterhin startet.
"""

import os
import shutil
import subprocess
from types import ModuleType
from typing import Optional

vibe_gates: Optional[ModuleType]
try:  # AP10: Ältere Installationen ohne vibe_gates.py dürfen weiterhin starten.
    from vibe import vibe_gates
except ImportError:  # pragma: no cover - unvollständige Installation
    vibe_gates = None

USAGE: str = """vibe — zentrale Steuerung für alle Vibe-Coding-Projekte (nur Python-Standardbibliothek).

Aufruf:  vibe                 interaktives Menü
         vibe list            alle Projekte mit Status
         vibe status <p>      offene Arbeitspakete, Git, Lauf
         vibe run <p> [agent] Agentenlauf in tmux starten
         vibe attach <p>      an laufende Sitzung anhängen
         vibe logs <p>        Log verfolgen
         vibe stop <p> [lauf-id]  Lauf beenden (ohne ID: der letzte laufende Lauf)
         vibe runs [list|prune]  Läufe anzeigen; prune markiert verwaiste Einträge als beendet
         vibe sessions [list] [--limit N] [--project NAME] [suchtext]  erfasste Sessions auflisten
         vibe sessions limit [N]  Standardlimit der Sessionliste zeigen/setzen
         vibe sessions resume <p> (--session ID | --last | --aborted)  Session fortsetzen
         vibe pause <p> [on|off]  nach dem aktuellen Arbeitspaket anhalten
         vibe ask "Frage" [--option "A" ...] [--project <p>] [--timeout <s>] [--no-wait]
                              Rückfrage an den Nutzer (erscheint im Dashboard)
         vibe ask --wait <id> [--timeout <s>]  auf die Antwort einer Rückfrage warten
         vibe questions       offene Rückfragen anzeigen
         vibe answer <id> [--option <nummer>|--text "..."] [--by <quelle>]  Rückfrage beantworten
         vibe autonomous [on|off|status] [--project <p>] [--runtime <laufzeitordner>]  autonomer Modus (Agent entscheidet selbst)
         vibe verify <p> [quick|package|full]
         vibe feedback <p>    neues Feedback-Ticket im Ticketspeicher anlegen
         vibe new <name> <typ> [vorlage]   Typen: vibe types
         vibe clone <url> [name] [--branch <b>]  Projekt aus Git/GitHub auschecken und mit den lokalen Einstellungen einrichten
         vibe remote-clone <projekt|pfad> [--base <branch>]  lokalen Klon-Zustand (Upstream, origin/HEAD) für ein bestehendes Projekt einrichten
         vibe init <p> [typ]  vorhandenes Projekt für vibe vorbereiten (ergänzt fehlende Dateien)
         vibe roots [add <pfad>|rm <pfad>]  Entwicklungsordner verwalten und Projekte einlesen
         vibe agents          alle Agenten (global und projektspezifisch)
         vibe agent new|edit|show|rm|backups|restore <name> [global|<projekt>] [sicherung]
         vibe project-agents <projekt>   Agentenauswahl und Modellüberschreibungen des Projekts
         vibe rights <projekt> [list|add <pfad>|rm <pfad>|reset]  erlaubte Schreibverzeichnisse
         vibe priority <p> [list|set <Kennungen>|clear]  verbindliche Reihenfolge der Arbeitspakete (je Projekt, PACKAGE_ORDER in .vibe/project.env); erledigte Aufgaben werden der Priorisierung entnommen
         vibe sandbox <projekt> [status|on|off|tools "<liste>"|check]  Shell-Sandbox (bubblewrap)
         vibe sandbox prune [--dry-run]  verwaiste Sandbox-Zustände (/dev/shm) aufräumen
         vibe storage prune-locks [--dry-run] [--older-than SEKUNDEN]  alte Sperrdateien ohne gehaltene Sperre entfernen
         vibe models          Modellübersicht mit Einschätzung und Preis
         vibe model <agent> <modell> [global|<projekt>]
         vibe profile [list|use <name>]   Modellprofile (z. B. kostenlos / bezahlt) für Rollen
         vibe costs [<projekt>]  Kosten je Arbeitspaket und Projekt (Tokens, Euro)
         vibe mcp list|show|test|on|off|rm|backups|restore [name] [global|<projekt>] [sicherung]   MCP-Tools verwalten
         vibe emu start|stop  Emulator (Android)
         vibe paths [prod|dev] [--json]   Profil, Pfade und Ports anzeigen
         vibe ui [start|stop] [--port <n>] [--bind <ip>]   Dashboard starten/beenden; Standard Loopback, Netz-Bindung nur als IP-Literal (Allowlist/Kennwort in der Karte „Zugriffssicherheit")
         vibe ui password [set [--stdin]|clear|status]  Anmeldekennwort des Dashboards setzen (Eingabe unsichtbar, nie als Argument), entfernen oder anzeigen
         vibe server [start|stop|status]  gemeinsamer opencode-Server mit Weboberfläche
         vibe harness [status|list|use <name>|setup [name]]  Harness (opencode/Pi) wählen und einrichten
         vibe keys [add <name> [--provider P] [--secret S]|select <name>|list|remove <name>]  Secrets im lokalen Vault verwalten (ohne --secret: versteckte Eingabe)
         vibe gates [status] [<schranke> <wert>]  Schranken des Läufers zeigen oder setzen (global oder mit --project <p> je Projekt)
         vibe github <p> [status|token [clear]|link <url>|unlink|branches|fetch|pull|push [branch]|checkout <branch>|test|issues-sync|issues-state <id> <zustand>|pr]  GitHub-Verknüpfung (optional je Projekt); alle Aktionen bewusst, Merge-Request nur mit --confirm; Token wird je Projekt verschlüsselt gespeichert (AP9), test prüft die Verbindungen
         vibe types           verfügbare Projekttypen
         vibe platform-instructions --directory <ordner>  versteckte Plattform-Regeln für Agentenläufe schreiben
         vibe doctor          Umgebung prüfen
"""

GATES_USAGE = (
    "Aufruf: vibe gates [--project <projekt>] [status] "
    "[<schranke> <wert>]  Schranken: " + ", ".join(vibe_gates.DEFAULTS)
    if vibe_gates
    else "Aufruf: vibe gates — vibe_gates.py fehlt in der Installation"
)

UI_PASSWORD_USAGE = "Aufruf: vibe ui password [set [--stdin]|clear|status]"

ASK_DEFAULT_TIMEOUT = 90.0

ASK_AUTONOMOUS_HINT = (
    "Der Nutzer ist nicht erreichbar. Entscheide selbst und "
    "dokumentiere die Entscheidung in deinem Abschlussbericht."
)


def _editor(path):
    ed = os.environ.get("EDITOR") or shutil.which("nano") or shutil.which("vi") or "vi"
    subprocess.run([ed, path])
