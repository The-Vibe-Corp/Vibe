# Handbuch

Stand: 2026-12-11
Gilt für: vibe 0.20.0 (Repositorystand, siehe `VERSION`)

Dieses Handbuch beschreibt die tägliche Bedienung von vibe über die
Weboberfläche und die CLI. Technische Details zu Pfaden, Prozessen,
Installation und Diagnose stehen in `docs/betrieb.md`. Bekannte Grenzen und
nicht zugesagte Funktionen stehen in `docs/grenzen.md`.

## Was vibe ist

vibe ist eine lokale Entwicklungszentrale für KI-gestützte Projekte. Es
verwaltet Entwicklungsordner, Projekte, Arbeitspakete, Feedback, Agenten,
Modelle, MCP-Server, Agentenläufe und Prüfungen. Die Weboberfläche läuft nur
auf Loopback; opencode bleibt eine getrennte, austauschbare
Ausführungsschnittstelle.

## Voraussetzungen

- Linux-Host mit Python 3 in der Ausführungsumgebung, `git`, `tmux` und
  `flock`.
- Ein Container (z. B. Distrobox) ist optional und wird nur verwendet, wenn er
  ausdrücklich konfiguriert ist (Konfigurationsschlüssel `container` oder
  `VIBE_CONTAINER`); ohne Konfiguration nimmt Vibe keinen Container an.
- Ein aktueller Browser (getestet mit Chromium 153).
- opencode für Agentenläufe. Vibe gibt keine OpenCode-Version vor: Der
  OpenCode-Schritt der Einrichtung installiert auf Wunsch (nach Zustimmung) die
  neueste Version von `@opencode/cli` ohne Versionsbindung über npm, global
  oder nutzerlokal unter `~/.local` (`--prefix ~/.local`). Während der
  Installation weist die Oberfläche auf die erwartete Dauer von 1–3 Minuten
  hin. Die installierte Version wird zur Diagnose angezeigt; sie wird nicht
  gegen eine getestete Version verglichen oder als abweichend gemeldet.

## Starten

Über das Startmenü oder direkt:

```
vibe ui            # Dashboard starten und URL mit Token ausgeben
vibe ui stop       # ausschließlich das Dashboard beenden
vibe ui password   # Anmeldekennwort anzeigen (gesetzt / nicht gesetzt)
vibe ui password set      # Kennwort unsichtbar eingeben und bestätigen
vibe ui password clear    # Kennwort entfernen
```

Das Kennwort wird unsichtbar eingegeben und nie als Befehlszeilenargument
entgegen genommen; für Skripte liest `vibe ui password set --stdin` genau eine
Zeile von der Standardeingabe. Es ist mindestens 8 Zeichen lang und liegt nur
als gesalzener Hash in `ui.json`. Ein laufendes Dashboard übernimmt die
Änderung bei der nächsten Anmeldung, ohne neu gestartet zu werden. Details:
`docs/features/AP18.md`.

Läuft das Dashboard bereits, öffnet der Starter nur den Browser. Ein fremder
Dienst auf dem Dashboard-Port wird erkannt und nicht übernommen. Details:
`docs/features/V-017.md`.

Nach dem Start zeigt die Konsole eine URL der Form
`http://127.0.0.1:8787/#t=<token>`. Das Token wird nicht in Logs geschrieben.
Ein direkter Aufruf ohne Token wird abgewiesen.

Statt mit dem Token kann die Anmeldung auch über das Anmeldekennwort
erfolgen, sobald es gesetzt ist (`vibe ui password set`, siehe oben). Beide
Wege stellen dieselbe Sitzung; das Kennwort lässt sich jederzeit ändern oder
entfernen.

### Auf einer Remote-VM oder ohne Browser

Auf einer Remote-VM oder einem Rechner ohne Display/Browser wird die
Installation mit `--no-start` ausgeführt, damit weder Dashboard noch Browser
automatisch gestartet werden. Das Dashboard startet danach separat mit
`vibe ui`; die Konsole gibt die URL mit Token aus (`#t=<token>`). Das Token
liegt außerdem in `$VIBE/_logs/web.token` (Standard-Workspace
`~/vibe-workspace`, also `~/vibe-workspace/_logs/web.token`) und wird bei
jedem Dashboard-Start neu erzeugt. Alternativ lässt sich mit
`vibe ui password set` ein Anmeldekennwort setzen; dann genügt im
Anmeldeformular Kennwort oder Token.

Das Dashboard bindet standardmäßig nur an `127.0.0.1:8787` und ist damit vom
eigenen Rechner nicht direkt erreichbar. Der Zugriff erfolgt über eine
SSH-Portweiterleitung, zum Beispiel:

```
ssh -L 8787:127.0.0.1:8787 user@vm
```

Danach `http://127.0.0.1:8787/` lokal im Browser öffnen. Für Zugriff aus dem
lokalen Netzwerk gibt es `vibe ui --bind <IPv4-Literal>`, zum Beispiel
`vibe ui --bind 192.168.1.20`: Die Bind-Adresse muss ein IPv4-Literal sein
(oder `localhost`), kein DNS-Hostname und kein IPv6; eine IP/CIDR-Allowlist
kann Clients einschränken, Loopback bleibt dabei erlaubt. Vor einer Netzwerkbindung ein
Anmeldekennwort setzen. Ein öffentlicher Zugriff aus dem Internet ist nicht
vorgesehen; siehe `docs/SECURITY.md` und `docs/INSTALLATION.md`.

## Orientierung in der Oberfläche

Die Kopfzeile hat fünf Bereiche:

| Bereich | Inhalt |
| --- | --- |
| Start | Projektliste, angeheftete Projekte, Entwicklungsordner, neues Projekt |
| Agenten & Teams | Agenten (primärer Reiter), Teams als Karten mit Details, Anlegen und Bearbeiten sowie bei aktivem Funktionsschalter der Modellkatalog |
| Aktivität | laufende und beendete Läufe, offene Rückfragen |
| Auswertungen | Kosten, Laufregister, Umgebung |
| Globale Einstellungen | globale AGENTS.md, Darstellung, Zugriff, Schranken, MCP, Harness |

Die Kopfzeilen-Aktionen (Einrichtung, Darstellung, Animation, Meldungen, Fragen,
Sandbox-Warnung) zeigen auf breiten Desktopansichten neben ihrer Glyphe eine
sichtbare Textbeschriftung; ab schmaleren Breiten bleiben Glyphe, Tooltip und
zugänglicher Name. Der globale Navigationspunkt heißt „Globale Einstellungen“,
der Projekt-Reiter heißt „Projekt-Einstellungen“ (`Global settings` /
`Project settings` in Englisch), damit beide nicht verwechselt werden.

Eine statische Seitenleiste gibt es nicht. Ergänzende Inhalte – etwa das
Postfach der Rückfragen, ein Bearbeitungsformular oder der Preis-Editor –
öffnen sich im situativen Panel am rechten Rand und schließen mit ×, Escape
oder einem Klick auf den Hintergrund. Solange ein modales Panel (Bearbeitungsansicht
oder Bestätigungsdialog) offen ist, sind Kopfzeile, Hauptfläche und übrige
Seiteninhalte nicht bedienbar (`inert`); Chat und Toasts bleiben erreichbar.
Nach dem Schließen ist der Hintergrund wieder bedienbar.

Benachrichtigungen gibt es an genau einer Stelle: kurze Bestätigungen wie
„Antwort gespeichert“, „Sprache gespeichert“, „Prüfbefehl gespeichert“ oder
„Prüfung gestartet“ erscheinen nur als flüchtiger Toast oben rechts unter der
Glocke und werden nicht gespeichert. Fehler, Warnungen und Handlungsbedarf –
etwa offene Rückfragen, blockierte Pakete, fehlgeschlagene Läufe oder
Prüfungen – werden zusätzlich als dauerhafter Eintrag in der Glocke gesammelt.
Wichtige Hinweise stehen dort vor gewöhnlichen Info-Meldungen. Jeder Eintrag
lässt sich einzeln schließen, „Alle als gelesen“ leert die gespeicherte Liste,
und der Zähler zeigt die ungelesenen gespeicherten Einträge plus die sichtbaren
Live-Hinweise.

Rückfragen von Agenten sind zentral sichtbar: als Banner unter der Kopfzeile,
als hervorgehobener Zähler in der Kopfzeile, als Eintrag in der Glocke und als
Postfach im situativen Panel. Antworten erfolgen per Option oder Freitext und
entfernen die Frage, ohne die Ansicht neu zu laden. Rechts oben stehen
opencode- und Dashboard-Zustand.


## Einrichtungsassistent

Der Einrichtungsassistent führt beim ersten Start durch sechs Schritte: Systemcheck, OpenCode, Vibe-Agent, Sicherheit (Sandbox), Entwicklungsordner und Fertig. Der letzte Schritt bündelt die optionalen nächsten Schritte. Er ist jederzeit über den Knopf in der Kopfzeile oder die Schnellaktion „Einrichtung öffnen“ auf der Startseite erreichbar (`#/setup`).

### Installation: Sprache und Standard-Workspace

Der Installer wählt seine Ausgabesprache aus der Systemumgebung (`LANG`, unter Windows die Oberflächensprache) und fällt auf Englisch zurück; `--lang de|en` erzwingt Deutsch oder Englisch. Befehle, Pfade, Anbieternamen und Modell-IDs bleiben unübersetzt.

Ist `$VIBE` nicht gesetzt, schlägt der Installer den dokumentierten Standard-Workspace `~/vibe-workspace` vor. Im interaktiven Lauf zeigt er den Pfad und verwendet ihn erst nach deiner Bestätigung; im nicht-interaktiven Lauf gilt er nur mit ausdrücklichem `--yes`, das `install-vibe.sh` mitgibt. Ein gesetztes `$VIBE` oder eine vorhandene Konfiguration gewinnt immer und wird nie durch einen Standardwert ersetzt.

Nach erfolgreicher Installation startet der Installer Vibe, wartet auf `/api/health` und öffnet den Browser unter `http://127.0.0.1:8787/#/setup`. Schlägt der Start fehl, nennt die Abschlussmeldung diese Adresse zum manuellen Öffnen. Mit `--no-start` entfallen Start und Browser.

### Geführte Übergänge

An drei Stellen muss der Nutzer Vibe verlassen. Dort zeigt der Assistent eine Übergangskarte mit demselben Aufbau: Warum Vibe den Schritt nicht selbst erledigen kann, was zu tun ist, eine Aktion (Seite öffnen oder Befehl kopieren), woran der Erfolg zu erkennen ist, ein Knopf „Ich bin fertig, jetzt prüfen“, Hilfe bei Problemen und die Möglichkeit, den Schritt zu überspringen und später fortzusetzen.

1. **Dashboard und Installer:** README und Installer-Ausgabe nennen je Betriebssystem die Checkliste (Terminal, Python, Git, Installationsbefehl kopieren). Der Installer prüft Python und Git zuerst, fragt vor jeder Werkzeuginstallation nach Zustimmung und öffnet am Ende den Browser. Vor dem ersten Start kann Vibe selbst nicht führen; diese Führung besteht aus README und Installer-Ausgabe.
2. **Anbieter-Schlüssel:** In Zustand D des OpenCode-Schritts zeigt ein durchsuchbarer Explorer die von OpenCode unterstützten Anbieter. Der Katalog stammt aus OpenCode/models.dev und greift ohne lokalen Cache auf einen eingebetteten Fallback zurück; Katalognamen werden nicht übersetzt. Nach der Auswahl führt die Karte über die Dokumentationsseite des Anbieters, Anmeldung, bei Bedarf Abrechnung, Schlüssel erzeugen und kopieren, zurück zu Vibe und Einfügen. Links der Übergangskarte stammen nur aus der erlaubten Liste; der Doku-Link im Anbieter-Explorer stammt aus dem lokalen Katalog und wird ausschließlich als https-Ziel angezeigt; die Karte liest niemals die Zwischenablage und speichert einen Schlüssel nur nach ausdrücklicher Eingabe im verschlüsselten Tresor.
3. **Systempakete und benutzerlokale Werkzeuge:** Fehlt ein Pflichtpaket, nennt die Karte den kopierbaren Befehl für den erkannten Paketmanager (z. B. `dnf`, `apt`, `pacman`, `brew`, `winget`). Die Karte trennt **Systempakete (Administratorrechte)** von **Benutzerlokalen Werkzeugen (ohne Administratorrechte)**: `pip`- und `npm --prefix`-Befehle stehen nie unter der Administratorrechte-Überschrift. Für OpenCode erscheint genau ein Befehl, der zu den Schreibrechten passt (`npm install -g @opencode/cli` bzw. mit `--prefix ~/.local`, wenn der globale npm-Prefix nicht beschreibbar ist), nicht zusätzlich ein unbrauchbarer globaler Befehl. Auf unveränderlichen Systemen verweist sie auf Container, Toolbx oder Distrobox statt auf einen Host-Befehl. Vibe hebt nie selbst Rechte an: kein `sudo` aus der Weboberfläche.

Rückkehr: Beim Wechsel zurück in den Browser-Tab prüft Vibe den Zustand sofort (`visibilitychange`) und während die Karte sichtbar ist alle fünf Sekunden; bei verstecktem Tab pausiert die Prüfung. „Ich bin fertig, jetzt prüfen“ löst dieselbe Prüfung aus. Ein erledigter Schritt wird als erledigt angezeigt, ein offener bleibt „wartet auf externe Aktion“.

Überspringen und Fortsetzen: „Später fortsetzen“ markiert die Karte als wartend auf eine externe Aktion (gespeichert als `waiting` im Setup-Fortschritt `<Daten>/setup.json`) und überlebt Neuladen und Neustart. „Fortsetzen“ entfernt diesen Eintrag wieder. Gespeichert werden nur Zustand und Zeitstempel, keine Zugangsdaten.

Ein Klick auf „Später fortsetzen“ bestätigt sichtbar per Toast und speichert den Zustand `waiting`; die Karte bleibt an Ort und Stelle und behält „Fortsetzen“. Läuft noch eine Prüfung, wird der Klick gemerkt und nach deren Ende ausgeführt, statt still verloren zu gehen; der Klick zeigt sofort einen Toast, dass die Aktion gleich folgt.

Grenzen: Vibe öffnet Links der Übergangskarten nur aus der erlaubten Anbieterliste in einem neuen Tab (`rel="noopener noreferrer"`); der Doku-Link im Anbieter-Explorer stammt aus dem lokalen Katalog und wird ausschließlich als https-Ziel angezeigt. Vibe führt keine privilegierten Befehle selbst aus und liest keine Zwischenablage. Die Kartentexte liegen als Datenpakete in `data/guides/<id>.<lang>.json` in Deutsch und Englisch vor und nennen „Stand“ sowie den Hinweis „Die Anbieterseite kann sich ändern.“

### Die sechs Schritte

<img src="features/GH-296-assistent.png" alt="Einrichtungsassistent am Desktop in englischer Oberfläche mit den sechs Schritten vom Systemcheck bis zum Abschluss" width="900">

*Der Einrichtungsassistent am Desktop (englische Oberfläche): die sechs Schritte vom Systemcheck bis zum Abschluss „Fertig“.*

<img src="features/GH-296-assistent-de-mobil.png" alt="Einrichtungsassistent in deutscher Oberfläche am mobilen Bildschirm mit Schrittleiste und aktuellem Schritt" width="320">

*Am mobilen Bildschirm (deutsche Oberfläche, 390 × 844 px): Schrittleiste und aktueller Schritt brechen um, ohne horizontal zu scrollen.*

Voraussetzung für Schritt 2 ist OpenCode: `npm install -g @opencode/cli` (neueste Version ohne Versionsbindung) oder das Systempaket der Distribution. Für den Zugang reicht ein API-Schlüssel im Tresor (`vibe keys add`, dann `vibe keys select`) oder eine OAuth-Anmeldung direkt in OpenCode (`opencode auth login` bzw. `/connect`); Vibe prüft die Anmeldung, führt sie aber nicht selbst aus. Alternativ trägt ein keyloses Free-Modell des OpenCode-Harness den Zugang ohne Schlüssel: Ein Modell mit Anbieter `opencode`, Katalogpreis `kostenlos`, aktivem Status und Eintrag in der Live-Modellliste ist auch ohne `auth.json` oder Tresorschlüssel nutzbar, und der Schritt bietet es direkt zur Auswahl an. Bezahlte OpenCode-Modelle und Free-Modelle fremder Anbieter bleiben ohne Anmeldung nicht nutzbar. Der ausgewählte API-Schlüssel wird im Zugangsdatenspeicher des installierten OpenCode registriert und bleibt dort, solange er ausgewählt ist; `vibe keys remove <name>` meldet den Eintrag seines Anbieters ab, `python3 bin/vibe_keys.py sync-reset --state <Zustand>` alle Vibe-Einträge, und ein Schlüsselwechsel räumt die alten Einträge beim nächsten Sync ab. Die Modellwahl ist im Schritt optional und standardmäßig eingeklappt; nutzbare Modelle zeigt auch `vibe models`. Details stehen in der englischen Seite `docs/OPENCODE.md`.

Jeder Schritt zeigt einen Zustand: offen, erledigt, übersprungen, fehlerhaft oder wartet auf externe Aktion. Der Einrichtungsassistent bietet keine „Überspringen“- oder „Zurücksetzen“-Knöpfe an; beide Aktionen bleiben über `POST /api/setup` für Skripte verfügbar. Der Assistent prüft beim Öffnen und beim Zurückkehren in den Browser-Tab die tatsächliche Umgebung neu. Ist OpenCode nachträglich installiert, aber noch kein Zugang verbunden, bleibt Schritt 2 offen (Code `opencode_access_missing`) und die erkannte Version wird trotzdem gemeldet und gespeichert; als erledigt erscheint der Schritt erst, wenn Installation und nutzbarer Zugang verbunden sind. Solange der Zugang fehlt, nennen Abschlussschritt und Fortschrittsanzeige den OpenCode-Schritt und den fehlenden Vibe-Agenten als offen. Die Zugangsprüfung des Assistenten läuft leichtgewichtig und wird je Zustandsordner höchstens zwei Sekunden zwischengespeichert; Aktionen im OpenCode-Schritt verwerfen den Zwischenspeicher sofort, eine externe Anmeldung (z. B. `opencode auth login`) wird nach spätestens zwei Sekunden übernommen.

Der Fortschritt liegt serverseitig in `<Daten>/setup.json` und enthält nur Schritt-Zustände, Zeitstempel, die erkannte OpenCode-Version, die Zustände der Übergangskarten und optional den Vermerk des Projektleitfadens – keine Zugangsdaten. Eine fremde Änderung an der Datei wird über eine Prüfsumme erkannt und nicht still überschrieben; erst ein `reset` über `POST /api/setup` erlaubt einen Neuanfang. Ein Vibe-Update ändert den gespeicherten Fortschritt nicht.

Auf der Startseite ersetzt eine Fortschrittskarte das frühere Banner („Einrichtung: 3 von 6 Schritten erledigt“); die Schritt-Chips verlinken direkt auf den jeweiligen Schritt. Nur beim allerersten Start ohne Fortschritt und ohne Projekt leitet die Startseite automatisch auf `#/setup` um, danach nie wieder.

Der Assistent ist per Tastatur bedienbar: Die Schrittleiste ist eine Registerkartenliste (Pfeiltasten, Pos1, Ende), der Fokus ist sichtbar, und die Ansicht funktioniert bei 390 px Breite in beiden Sprachen ohne horizontales Scrollen.

API für Skripte: `GET /api/setup` liefert den neu berechneten Zustand samt optionalem `project_guide`, `POST /api/setup` verarbeitet die Aktionen `skip`, `reset`, `sync`, `seen` und `project_guide` (mit `name` und `state` in `open`, `saved` oder `skipped`). Beide Routen verlangen das Dashboard-Token; unbekannte Schritte, Aktionen oder ungültige Leitfadenwerte werden abgelehnt; ein Prüfsummenkonflikt antwortet mit 409 und lässt die Datei unberührt.

### OpenCode einrichten

Der Schritt „OpenCode" erklärt sichtbar, dass Vibe die Arbeit plant, startet und prüft, während OpenCode die Programmierarbeit erledigt. Aktuell unterstützt Vibe nur OpenCode; eine Pi-Auswahl erscheint in diesem Schritt nicht. Eine Statusleiste zeigt drei Punkte: Installiert (Version), Zugang (Anbieter) und Modell (ID), jeweils grün, gelb oder rot.

Der Schritt folgt dem tatsächlichen Zustand:

- **A – nicht installiert:** Ist `npm` vorhanden, wählt „Jetzt installieren“ das zu den Schreibrechten passende Kommando: Ist der globale npm-Prefix beschreibbar, läuft `npm install -g @opencode/cli`; ist er nicht beschreibbar (z. B. `/usr/local`), läuft direkt `npm install -g @opencode/cli --prefix ~/.local` – ohne vorherigen globalen Fehlversuch. Beide Befehle sind ungepinnt (neueste Version) und laufen nach einem Zustimmungsdialog; während der Installation weist der Schritt auf die erwartete Dauer von 1–3 Minuten hin. Zusätzlich gibt es den getrennten Knopf „Lokal installieren (nach ~/.local)“ (Aktion `install_local`), bei dem das Präfix serverseitig fest auf `--prefix ~/.local` gesetzt ist. Scheitert die Installation tatsächlich (Exit ungleich 0), zeigt der Schritt weiterhin Ursache und Originalmeldung. Nach erfolgreicher Installation hängt Vibe das erkannte npm-Prefix-bin (`~/.local/bin`) an den `PATH` des Dashboard-Prozesses und findet `opencode` in `PATH` oder `<HOME>/.local/bin`; auch `vibe doctor` löst `~/.local/bin` auf, sodass die Installation ohne Neustart als installiert erkannt wird (Launcher-Erkennung) und Agentenläufe sowie der private OpenCode-Server den Befehl finden. Fehlt `npm`, verweist der Schritt auf die Installation als Systempaket.
- **B – Version nicht lesbar:** OpenCode antwortet nicht oder liefert keine erkennbare Version. Vibe arbeitet dann nicht damit; „Neu prüfen" wiederholt die Abfrage.
- **C – Hinweis:** OpenCode meldet eine nur angenommene Version. Vibe nutzt sie mit Hinweis; „Weiter" bleibt erlaubt. Eine getestete Zielversion gibt es nicht. Ein keyloses Free-Modell gilt auch hier als Zugang.
- **D – kein Zugang:** Anbieter im durchsuchbaren Explorer auswählen und den API-Schlüssel aus dem Anbieterkonto eingeben. Der Katalog stammt aus OpenCode/models.dev (lokaler Cache mit eingebettetem Fallback); Katalognamen werden nicht übersetzt. Der Schlüssel wird verschlüsselt im Tresor gespeichert und bei OpenCode registriert; „Schlüssel speichern“ speichert ihn, „Ich habe noch keinen Schlüssel“ erklärt den Weg zu Konto und Schlüssel. Gibt es ein keyloses Free-Modell, erreicht der Schritt stattdessen direkt Zustand F und zeigt einen sofort sichtbaren Weg, es zu wählen. Der Einrichtungsschritt gilt in Zustand D nicht als erledigt und meldet in der Navigation den Code `opencode_access_missing` mit dem Hinweis, einen Anbieter zu verbinden oder ein nutzbares Free-Modell zu wählen.
- **E – kein Modell (entfällt seit GH-339):** Diesen Zustand erzeugt der Schritt nicht mehr; ein verbundener Anbieter oder ein keyloses Free-Modell führt direkt zu F. Die Modellliste ist optional und standardmäßig eingeklappt („Modelle (optional)“); sie zeigt nutzbare Modelle, fremde Anbieter erscheinen ausgegraut mit Begründung.
- **F – bereit:** Zusammenfassung, „Anmeldung prüfen“ (ohne Modellaufruf) und optional „Testanfrage senden“. Anbieterwechsel und Schlüsselverwaltung bleiben erreichbar, die Modellliste ist eingeklappt. Bei keylosem Zugang steht statt „Nicht verbunden“ die Beschriftung „Kostenloses Modell ohne Schlüssel“ und ein sichtbarer Knopf pro nutzbarem Free-Modell wählt es ohne Umweg über die Modellliste. Die Testanfrage nennt vorher Anbieter und mögliche Kosten und startet nur nach Zustimmung.

In allen Zuständen A–F bleibt eine Entscheidungshilfe sichtbar. Sie nennt das Minimum (mindestens ein verbundener Anbieter per OAuth-Anmeldung, API-Schlüssel im Tresor oder – falls verfügbar – ein keyloses Free-Modell; die Modellwahl ist optional), den Einsteigerweg (OAuth ohne Schlüsselkopieren), die Kosten (Vibe verursacht keine Anbieterkosten; die Anbieter rechnen nach eigenen Preisen ab; die Modelltabelle zeigt Preis und Datenbedingungen aus dem lokalen Katalog ohne Gewähr) und die kostenlose lokale Option Ollama (kostenlos und lokal, erfordert Installation, Start und Einrichtung in OpenCode, ersetzt aber keinen verbundenen Anbieter). Ohne keyloses Free-Modell sagt sie eindeutig, dass ein Provider-Konto und ein API-Schlüssel (oder OAuth) nötig sind; mit keylosem Free-Modell nennt sie diesen Weg; in Zustand A ergänzt sie, dass nach der Installation geprüft wird, ob ein keyloses Free-Modell verfügbar ist, und sonst ein Provider-Konto und API-Schlüssel nötig sind. Ein Link führt zur Ollama-Dokumentation.

Fehlermeldungen von OpenCode oder `npm` stehen im Original unter „Originalmeldung"; darüber erklärt eine übersetzte Zeile den Fehler. Anbieternamen und Modell-IDs werden nie übersetzt.

### OpenCode installieren

In der Oberfläche wählt „Jetzt installieren“ das zu den Schreibrechten passende Kommando: `npm install -g @opencode/cli` bei beschreibbarem globalem npm-Prefix, sonst direkt `npm install -g @opencode/cli --prefix ~/.local`; der Knopf „Lokal installieren (nach ~/.local)“ setzt `--prefix ~/.local` serverseitig fest. Beide Befehle sind ohne Versionsbindung (die neueste Version) und laufen nach Zustimmungsdialog. Nach erfolgreicher Installation hängt Vibe `~/.local/bin` an den `PATH` des Dashboard-Prozesses und erkennt den Launcher in `~/.local/bin` auch ohne Neustart. Alternativ ist die Installation als Systempaket über den Paketmanager der Distribution möglich. Die offizielle Anleitung steht unter <https://opencode.ai/docs/>. Während der npm-Installation weist die Oberfläche auf die erwartete Dauer von 1–3 Minuten hin. Die installierte Version wird zur Diagnose angezeigt, aber nicht gegen eine getestete Version geprüft. Ohne lesbare Version arbeitet Vibe nicht mit OpenCode; das betrifft Serverstart, Modellliste und schreibende MCP-Aktionen.

### Vibe-Agent

Der Schritt legt den zentralen Vibe-Agenten an, der für alle Projekte arbeitet. Die Oberfläche ordnet Name, Modellauswahl und Prompt: Zuerst den Namen eingeben, dann eines der nutzbaren Modelle wählen (dazu zählen auch keylose Free-Modelle des OpenCode-Harness), danach den Prompt prüfen. Nach der Modellwahl füllt der Assistent einen editierbaren Standard-Prompt vor; es wird kein Modell aufgerufen, um ihn zu erzeugen. Nur nutzbare Modelle erscheinen als Knöpfe; fehlt ein nutzbares Modell, verweist der Schritt auf Schritt 2 und nennt das Minimum: „Keine nutzbaren Modelle. Richte zuerst den OpenCode-Schritt ein – mindestens ein verbundener Anbieter.“

Technische Angaben setzt Vibe fest und zeigt sie nicht als Optionen: Der Agent wird als primärer Agent (`mode: primary`) mit vollem Schreib- und Shell-Recht und vollständiger Subagenten-Freigabe (`subagent * allow`) angelegt und erhält die Rolle `vibe`. Der Schritt ist Pflicht; erst ein globaler Agent mit Rolle `vibe` und Modell gilt als erledigt. `GET`/`POST /api/setup/vibe_agent` liefern Status und nutzbare Modelle und prüfen Name, Modell und vorhandene Namen vor dem Schreiben; `POST /api/setup` kann den Schritt für Skripte weiterhin überspringen.

Ist bereits ein Vibe-Agent eingerichtet, zeigt der Assistent ihn nur an. Änderungen an Name, Modell oder Prompt erfolgen über die Agentenverwaltung.

### Systemcheck

Der Schritt „Systemcheck“ zeigt die Prüfungen von `vibe doctor` in zwei Gruppen: **Pflicht** (u. a. Python, Schreibrechte im VIBE-Ordner, Port, Git, OpenCode, das Python-Paket `cryptography` für die Verschlüsselung neuer GitHub-Token) und **Optional** (u. a. freier Speicherplatz). `cryptography` ist nicht für den Tresorschlüssel nötig: Der Tresorschlüssel und die Anlage „Tresorschlüssel anlegen“ nutzen das eigene AES-GCM von Vibe und funktionieren auch, wenn `cryptography` fehlt. Die Zuordnung hängt an stabilen Schlüsseln der Serverantwort, nie am angezeigten Text; deshalb ist sie in Deutsch und Englisch identisch. Oben steht eine Zusammenfassung: Nur fehlgeschlagene Pflichtprüfungen zählen als Aufmerksamkeit („1 Punkt braucht Aufmerksamkeit“ bzw. „{{n}} Punkte brauchen Aufmerksamkeit“). Sind alle Pflichtprüfungen erfüllt, lautet sie „Alles Wichtige ist bereit“, wenn nur optionale Prüfungen fehlen, sonst „Alles bereit“. Optionale Fehlschläge erscheinen als Hinweis (Marke „i“ und „Hinweis“) statt als Alarm; in der Auswertungsansicht „Umgebung“ tragen sie eine Hinweis-Marke (`HINW` statt `FEHL`, auf Englisch `HINT` statt `FAIL`), und die Einträge werden in die aktive Oberflächensprache übersetzt. Die CLI ist dagegen standardmäßig englisch: `vibe doctor` gibt `OK`/`FAIL`/`HINT` aus (optionale Fehlschläge als `HINT` statt `FAIL`), und `--lang de` lokalisiert nur die Eintragstexte (Label und Hinweis); Überschrift, Statuswörter und Aufrufhilfe bleiben englisch.

Jede fehlgeschlagene Zeile nennt einen Hinweis und eine kopierbare Abhilfe. Benutzerlokale Befehle (`pip`, `npm --prefix`) werden als benutzerlokal ohne Administratorrechte gekennzeichnet, Systempakete als Administratorrechte-Befehl. Fehlt ein Systempaket, öffnet sich der geführte Übergang mit dem passenden Installationsbefehl für die erkannte Distribution (z. B. `sudo dnf install -y tmux`). „Erneut prüfen“ liest die Umgebung neu ein. Die OpenCode-Zeile verlinkt auf Schritt 2; fehlt OpenCode, zeigt der Systemcheck genau einen passenden Installationsbefehl für die vorhandenen Schreibrechte.

### Sicherheit (Sandbox)

Der Schritt „Sicherheit (Sandbox)“ erklärt in Alltagssprache: Die Sandbox sorgt dafür, dass der KI-Agent nur im Projektordner schreiben kann; Lesen und Netzwerk bleiben erlaubt. Ist bubblewrap vorhanden, steht dort „Sandbox verfügbar (bubblewrap ist installiert).“.

- **Linux mit bubblewrap:** Projekt wählen, Zustand ansehen, „Prüfen“, „Einschalten“ oder „Ausschalten“. Die Änderung gilt nur für das gewählte Projekt (`POST /api/sandbox`). Der Schalter „Sandbox für alle Projekte einschalten“ schaltet alle vorbereiteten Projekte auf einmal (`POST /api/setup/security` mit `sandbox_all`); Demo-Projekte und noch nicht vorbereitete Projekte bleiben ausgespart. Der Zustand wird als `sandbox_default` in `<Zustand>/settings.json` gespeichert: Bei `false` erhalten neu vorbereitete Projekte `SANDBOX=off`, bei `true` bleibt der Vorlagenwert `SANDBOX=on` unverändert. Eine im Assistenten gespeicherte Zustimmung zum Verzicht gilt ebenfalls als Vorgabe: Solange die Plattform keine Sandbox bietet, erhalten neu vorbereitete Projekte `SANDBOX=off`; sonst bleibt die Vorlage unverändert. Die Sandbox-Sektion der Projekteinstellungen ist immer sichtbar und nicht mehr an einen Funktionsschalter gebunden.
- **Linux ohne bubblewrap:** Der Schritt nennt den kopierbaren Installationsbefehl der Distribution und weist darauf hin, dass er Administratorrechte (sudo) braucht. Mit Adminrechten lässt sich bubblewrap mit diesem Befehl installieren; ohne Adminrechte kann eine Administratorin oder ein Administrator bubblewrap installieren, sonst lässt sich ohne Sandbox weiterfahren. Ohne Adminrechte ist die Sandbox nicht aktivierbar. Der Voraussetzungsblock nennt bubblewrap, sudo/Adminrechte, den Installationsbefehl und den Kontakt zu Administratorin, Administrator oder IT. Der Grenzen-Block erklärt: Ohne Sandbox laufen Agenten ohne Schreibgrenze und dürfen überall schreiben, wo das Konto Zugriff hat – im Projektordner, in Home, in anderen Projekten und sogar in `.vibe`-Dateien; der Schutz von `.vibe` sowie die Schreibgrenze für Läufe und die Paketprüfung entfallen; Lesen und Netzwerk sind auch mit Sandbox nicht eingeschränkt und bleiben erlaubt. Ein eigener Block stellt klar, dass es keinen user-lokalen oder containerbasierten Fallback gibt: Podman und Docker werden nicht als Sandbox verwendet. Das gilt für diese Installation, solange bubblewrap fehlt, und ist eine Systemeigenschaft (fehlendes bubblewrap), keine Eigenheit einer Testumgebung. Der Block „Ohne Adminrechte ohne Sandbox weiterfahren“ erklärt das in drei Absätzen. Einschalten ist erst nach der Installation möglich; Ausschalten bleibt erlaubt. Testweg auf einem frischen Fedora-Cloud-Image: `sudo dnf install -y bubblewrap`, dann `bwrap --version` und `bwrap --ro-bind / / -- true`, anschließend Sicherheitsschritt sowie `vibe sandbox <projekt> status`/`check`; ohne sudo müssen die Hinweise und die dauerhafte Anzeige erscheinen und erhalten bleiben.
- **Windows ohne WSL und macOS:** „Auf diesem System ist keine Sandbox verfügbar.“ Vibe nutzt bubblewrap als einzige Sandbox; Podman und Docker werden nicht als Sandbox verwendet, sondern sind nur Werkzeuge. Unter Windows kann Vibe in WSL betrieben und dort bubblewrap installiert werden; auf macOS gibt es derzeit keine Sandbox. Eine solche Plattform wird nie als „aus“ gemeldet.

Die aufklappbare Hilfe „Mehr über die Sandbox“ erklärt die Schreibgrenze: Schreiben nur in erlaubten Ordnern, unbeschränktes Lesen, erlaubtes Netzwerk, das schreibgeschützte `.vibe` und dass die Sandbox keine vollständige Isolation ist.

Scheitert „Arbeit starten“ an einer nicht startbaren Sandbox, öffnet sich ein Dialog mit der Servermeldung und dem Knopf „Sandbox für dieses Projekt deaktivieren“. In englischer Oberfläche lautet das bekannte Präfix `Sandbox cannot start`. Ein Klick schaltet die Sandbox des Projekts aus, schließt den Dialog und aktualisiert die Ansicht; „Abbrechen“ schließt ihn ohne Änderung.

Ist die Sandbox nicht für alle vorbereiteten Projekte aktiv, ist der Haken „Ich verstehe, dass Agenten ohne Sandbox ohne Schreibgrenze laufen.“ mit dem Hinweis „Zustimmung erforderlich, um fortzufahren.“ Pflicht; ohne gespeicherte Zustimmung bleibt „Weiter“ gesperrt. Die Bestätigung wird mit Zeitstempel in `<Daten>/setup.json` gespeichert. Bei verfügbarer Plattform trägt das Warnsymbol ⚠ in der Kopfzeile den Titel „Keine Sandbox aktiv – Agenten ohne Schreibgrenze“ und bleibt, bis eine Sandbox aktiv ist. Ist die Plattform nicht verfügbar, bleibt die Warnung unabhängig von der Zustimmung dauerhaft sichtbar und trägt das Kurzlabel „Sandbox nicht verfügbar“ sowie den Titel „Sandbox nicht verfügbar – Agenten ohne Schreibgrenze“; mit gespeicherter Zustimmung lautet die Meldung im Schritt „Sandbox nicht verfügbar: Agenten laufen ohne Schreibgrenze; die Zustimmung ist gespeichert.“

### Entwicklungsordner

Der Schritt bindet die Ordner ein, in denen deine Git-Projekte liegen. Er nennt zuerst die Pfade der laufenden Installation: Arbeitsbereich, Installationsort, Logverzeichnis und Datenablage, jeweils mit dem tatsächlichen Wert aus `GET /api/paths`; Pfade werden nie übersetzt. Ist der Abruf nicht möglich, steht dort ein kurzer Hinweis, und der Schritt bleibt mit Ordnerliste und allen Bedienelementen nutzbar. Ein Beispielpfad für das erkannte Betriebssystem (Windows, macOS oder Linux) erscheint nur noch als Platzhalter im Eingabefeld. „Hinzufügen“ liest den Ordner ein, „Neu suchen“ aktualisiert die Liste, „Entfernen“ nimmt ihn aus Vibe heraus. „Durchsuchen“ öffnet einen Dateibrowser, der das Dateisystem durchsucht (nur Ordner), und übernimmt den gewählten Ordner ins Eingabefeld; im Browser lassen sich auch neue Ordner anlegen. Fehlt der eingegebene Ordner, bietet die Oberfläche „Ordner anlegen und hinzufügen“ an. Der Standardordner lässt sich entfernen, sobald ein weiterer Ordner eingebunden ist: Eine Warnung erklärt, dass nur die Vibe-Konfiguration geändert wird und Dateien auf der Platte erhalten bleiben; der nächste Ordner wird automatisch Standard. Vibe sucht dort nur nach Git-Projekten: Es führt keine Befehle aus und löscht nichts. Entfernen aus der Liste löscht keine Dateien. Die Erklärung nennt auch die Ordnerregel: Ein Entwicklungsordner enthält die Projektordner als Unterordner; ist der Ordner selbst ein Git-Repository (oder enthält er `.vibe`), zählt er als Projekt. Zu breite Pfade (zum Beispiel das Benutzerverzeichnis oder `/`) werden mit einer Begründung abgelehnt, die die Regel und ein Beispiel für einen gültigen Pfad nennt.

### Fertig: die nächsten Schritte

Der Abschluss „Fertig“ ist erledigt, sobald die fünf Pflichtschritte erledigt oder übersprungen sind. Meldet der Sicherheitsschritt, dass die Sandbox nicht verfügbar ist, zeigt „Fertig“ dauerhaft den Status „Sandbox nicht verfügbar“ mit der Folge „Agenten laufen ohne Schreibgrenze“ und einem Knopf in den Sicherheitsschritt – unabhängig von der Zustimmung und auch im erledigten Zustand; bei verfügbarer Sandbox fehlt dieser Block. Solange Pflichtschritte offen sind, listet der Abschluss jeden offenen Schritt mit Name, aktueller Meldung und dem Knopf „Schritt öffnen“ auf, der direkt in den jeweiligen Schritt springt. Darunter stehen die optionalen nächsten Schritte als vier Knöpfe: „Erstes Projekt“, „Erstes Arbeitspaket“, „Erste Agenten“ und „Erstes Team“. Jeder Knopf startet eine eigene geführte Tour durch die jeweilige Ansicht. „Erstes Arbeitspaket“ ist erst bedienbar, wenn ein Projekt vorhanden ist; der Knopf nennt den Grund in seinem Titel. Die Touren sind reine Oberflächenhilfen: Sie senden keine Anfrage, schreiben nichts und starten keinen Lauf. Ein Sprachwechsel baut ihre Texte neu auf.

Darunter steht „Demo ansehen“ mit einer Erklärung: Der Knopf legt das schreibgeschützte Demo-Projekt an oder öffnet es und startet sofort die geführte Demo-Tour – ein zusätzlicher Klick auf „Tour starten“ ist nicht nötig.

Unter den Knöpfen bleibt das Projektformular sichtbar: Name und Typ des ersten Projekts. Der Name wird schon beim Tippen geprüft: Erlaubt sind a–z, 0–9 und `-`, und er muss mit einem Buchstaben oder einer Ziffer beginnen. Jeder Typ hat einen Satz Erklärung (generic, web, android, docker und weitere Typen aus den Vorlagen). „Projekt anlegen“ erstellt das Projekt und bleibt im Abschlussschritt. Direkt darunter erscheint der optionale Projektleitfaden mit acht Feldern (Produktziel, Zielgruppe, Funktionsumfang, Nicht im Umfang, Zielumgebung, Qualität und Abnahme sowie optional Entscheidungen und offene Fragen). Die beiden optionalen Schritte sind im Leitfaden und im Projektassistenten (Register „Beschreibung“) mit „(optional)“ gekennzeichnet; der Fortschritt zählt Pflicht- und optionale Schritte getrennt (z. B. „1/6 Pflichtschritte · 2 optional“), und ein Hinweis erklärt, dass „Mit Agent entwerfen“ ein eingerichtetes Modell in OpenCode erfordert. „Leitfaden speichern“ schreibt die Antworten in `SPEC.md` und legt fehlende Projektdateien an; „Ohne Leitfaden weiter“ überspringt den Leitfaden, ohne eine Datei zu schreiben. Beides bleibt im Abschlussschritt; der vollständige Projektassistent ist weiterhin in der Projektansicht erreichbar. Vibe vermerkt den offenen Leitfaden serverseitig im Setup-Fortschritt, sodass ein Neuladen der Seite den Leitfaden für dasselbe Projekt im Abschlussschritt wiederherstellt, bis er gespeichert oder übersprungen wurde; ein gespeicherter oder übersprungener Leitfaden kommt nach dem Neuladen nicht zurück.

Sobald ein Projekt vorhanden ist, erscheint im selben Abschlussschritt das Arbeitspaketformular: Titel, Ziel und mindestens ein Akzeptanzkriterium (eine Zeile pro Kriterium). „Vorlage einsetzen“ füllt die Felder passend zum Projekttyp in der gewählten Sprache; die Vorlage lässt sich frei umschreiben. Gespeichert wird der eingegebene Text mit der Überschrift `## Akzeptanzkriterien` und den Kriterien als `- [ ]`-Liste: Das Paket entsteht als Ticket mit dem Status „offen“ in `.vibe/tickets.json`, und die vergebene Kennung wird angezeigt.

### Arbeit starten und Ausgabe

Ein Lauf startet in der Projektansicht über „Arbeit starten“, nicht im Einrichtungsassistenten. Voraussetzung ist, dass OpenCode bereit ist und mindestens ein Projekt existiert. Ist die Verifikation nicht konfiguriert (fehlende Paketprüfung oder fehlendes `VERIFY_TESTS`), startet der Lauf nicht: Die Meldung nennt `VERIFY_PACKAGE`/`VERIFY_FULL` sowie `VERIFY_TESTS` in `.vibe/project.env` und verlinkt auf die Projekteinstellungen. Fehlt ein Agent mit der Rolle `vibe`, öffnet sich ein Dialog mit der Servermeldung und dem Knopf „Agentenverwaltung öffnen“; ein Klick führt direkt zur Agentenverwaltung (`#/agents`), „Abbrechen“ schließt den Dialog ohne Änderung. In englischer Oberfläche sind die bekannten Präfixe der Servermeldungen übersetzt (z. B. `Sandbox cannot start`, `No Vibe agent defined…`), während der dynamische Detailtext unverändert bleibt. Nach dem Start öffnet sich das Register „Ausgabe“ mit dem Live-Log und einer Erklärung der drei Phasen: Lauf (der Agent bearbeitet das Paket), Verifikation (die Prüfungen laufen gegen das Ergebnis) und Integration (Merge oder Pull Request).

## Demo-Projekt

„Demo ansehen“ im Abschlussschritt des Assistenten oder auf der leeren Startseite legt ohne KI-Zugang ein Beispielprojekt `demo-vibe` im Laufzeitbereich an (`GET/POST /api/demo`). Im Abschlussschritt startet der Knopf zusätzlich sofort die geführte Tour; im Demo-Projekt lässt sie sich über „Tour starten“ erneut öffnen. Es enthält fünf fiktive Tickets in verschiedenen Zuständen, einen abgeschlossenen Beispiel-Lauf mit Protokoll und eine fertige Ergebniskarte. Die Demo braucht weder installiertes OpenCode noch Netzwerk und ruft kein Modell auf.

Das Demo-Projekt ist nur lesbar. Aktionen, die einen Agenten starten oder Daten ändern würden, sind deaktiviert und erklären warum: „In der Demo startet kein echter Lauf.“ bzw. „Das Demo-Projekt ist schreibgeschützt.“ Schreibzugriffe beschränken sich auf das Demo-Projekt selbst; andere Projekte, Entwicklungsordner und gemeinsame Laufzeitdateien bleiben unberührt.

„Tour starten“ führt durch sechs Stationen: Projektliste, Ticketbrett, Run-Ausgabe, Ergebniskarte, Einstellungen und Vibe-Assistent. Auf der letzten Station heißt der Primärknopf „Tour beenden“ statt „Weiter“ und schließt die Tour; der kleine „×“-Knopf oben rechts beendet sie weiterhin und trägt den Tooltip „Tour schließen“. Jede Station nutzt die Begriffshilfe aus dem Glossar. Die letzte Station erklärt das schwebende Chat-Fenster des Assistenten und zeigt den echten Einstieg: Ist ein globaler Vibe-Agent eingerichtet, öffnet der Knopf „Assistent“ den Chat; ohne Vibe-Agenten ist er deaktiviert, und die Station erklärt, dass der Einstieg erst mit dem Agenten erscheint. Das Öffnen sendet keine Nachricht und ruft kein Modell auf.

Beim Anlegen übernimmt die Demo die aktuelle Oberflächensprache. Demo-Tickets und Beispiel-Log sind Inhalte und bleiben in dieser Anlegesprache gespeichert; ein späterer Sprachwechsel übersetzt nur Tour- und Oberflächentexte. Die Demo erklärt das. „Demo entfernen“ löscht ausschließlich das Demo-Projekt.

## Schlüsseltresor

API-Schlüssel für Modellanbieter liegen verschlüsselt im Tresor `<Zustand>/keys.json` (AES-GCM, Dateirechte 0600). Der 32-Byte-Tresorschlüssel kommt aus dem OS-Schlüsselbund (Linux: `secret-tool`), aus der Umgebungsvariable `VIBE_KEYS_VAULT_KEY` (Base64) oder aus `<Zustand>/vault.key` (0600). Fehlt der Schlüssel, erklärt die Oberfläche das im Einrichtungsschritt und bietet „Tresorschlüssel anlegen“ an: Vibe legt ihn einmalig an – bevorzugt im OS-Schlüsselbund, sonst als lokale Datei `<Zustand>/vault.key`. Liegen bereits verschlüsselte Einträge vor, wird kein neuer Schlüssel erzeugt; dann muss der bisherige Schlüssel bereitgestellt werden. Die Anlage des Tresorschlüssels ist unabhängig vom Python-Paket `cryptography`; das Paket wird nur für die Verschlüsselung neuer GitHub-Token benötigt.

Verwaltung:

```
vibe keys add <name> --provider <anbieter>   # Schlüssel verdeckt eingeben
vibe keys select <name>                     # auswählen; Sync registriert bei OpenCode
vibe keys list                             # Name, Anbieter, Maske
vibe keys remove <name>                     # Eintrag entfernen, Vibe-Registrierung abmelden
python3 bin/vibe_keys.py sync-reset --state <Zustand>   # alle Vibe-Einträge bei OpenCode entfernen
```

Der ausgewählte Eintrag wird im Zugangsdatenspeicher der installierten OpenCode-CLI (Kennzeichnung `vibe`) und für ältere OpenCode-Versionen zusätzlich in `auth.json` hinterlegt; die Store-Registrierung bleibt bestehen, solange der Eintrag ausgewählt ist. Nach einem Agentenlauf räumt der Läufer Vibe-eigene `auth.json`- und Sitzungseinträge auf, lässt die Store-Registrierung aber stehen (`sync --reset --keep-store`). Der Schlüssel erscheint nie in Antworten, Logs, Fehlermeldungen oder auf der Kommandozeile.

## Projekte

### Entwicklungsordner und Projekte

- „Einlesen“ fügt einen Entwicklungsordner hinzu; „Neu einlesen“ aktualisiert
  die Liste. Das Einlesen führt keine Builds oder Projektbefehle aus.
- Der Standardordner ist der erste Eintrag. Er lässt sich entfernen, sobald
  ein weiterer Ordner vorhanden ist; der nächste Ordner übernimmt automatisch.
- Gleichnamige Projekte in unterschiedlichen Ordnern bleiben getrennt.
- Das Entfernen eines Entwicklungsordners löscht keine Projektdateien.
- Ein Punkt ● neben dem Namen bedeutet: noch nicht für vibe vorbereitet.
  „Für vibe vorbereiten“ ergänzt fehlende Dateien, ohne vorhandene zu
  überschreiben.

### Neues Projekt

Name (a-z, 0-9, `-`), Typ und optional eine Android-Vorlage wählen. „Anlegen und
Assistent öffnen“ startet direkt den Projektassistenten. Die Oberfläche erlaubt
a–z, 0–9 und `-`; die API und die CLI akzeptieren zusätzlich `_`. Typen:
`vibe types`. Eigene Typen entstehen über Vorlagen unter `templates/`.

### Projektdetail

Das Detail gliedert sich in fünf Register:

| Register | Inhalt |
| --- | --- |
| Überblick | autonomer Modus, Kacheln zum Zustand, letztes Arbeitspaket, Sitzungen je Arbeitspaket mit Fortsetzen |
| Arbeit | Pakete, Bugs und Feedback in einer filterbaren Liste, Priorisierung |
| Ausgabe | Live-Log, Agentenübersicht, Fokus, Fortsetzen, Stoppen, Erklärung der Phasen Lauf, Verifikation und Integration |
| Assistent („Beschreibung“) | fachliche Schritte für ein neues Projekt, Entwurf von SPEC und Agenten; optionale Schritte sind mit „(optional)“ gekennzeichnet, „Mit Agent entwerfen“ braucht ein eingerichtetes Modell in OpenCode |
| Projekt-Einstellungen | AGENTS.md, Basics, Sandbox, Team, GitHub, Schreibzugriff, Session-Limit |

Die Register lassen sich mit Maus und Tastatur bedienen (Pfeiltasten, Home,
Ende). Kopfaktionen und Laufzustand bleiben in jedem Register sichtbar.
Speichern-Knöpfe benennen ihren Zusammenhang (z. B. „Paket speichern“,
„Projekt-AGENTS.md speichern“, „Session-Grenze speichern“), damit sie nicht
mit gleichnamigen Knöpfen hinter einem offenen Dialog verwechselt werden.

## Arbeiten mit Paketen und Feedback

- **Arbeitspakete**, **Bugs** und **Feedback** stehen im Register „Arbeit“ in
  einer gemeinsamen, filterbaren Liste. Ein Badge und eine farbige Kante
  unterscheiden die Typen; die Bedienung ist für alle gleich.
- Eine Suche filtert die Liste und schließt erledigte Einträge ausdrücklich
  ein, auch wenn „Erledigte anzeigen“ ausgeschaltet ist.
- Die Priorisierung enthält alle offenen Einträge; manuell priorisierte stehen
  oben, erledigte und geschlossene nie. Beim Ziehen zeigt eine Einfügemarke die
  Zielposition, die neue Reihenfolge wird nach dem Ablegen sofort gespeichert.
- Abgeschlossene Einträge bleiben als Nachweis erhalten und lassen sich nicht
  löschen; offene bleiben löschbar. Im Detailpanel eines erledigten Eintrags
  öffnet „Ticket wieder öffnen“ es erneut (Zustand offen; bei GitHub-Bezug mit
  geöffnetem Issue und passenden Labels); die bisherigen Nachweise bleiben
  erhalten.
- Ein **Entwurf** ist noch nicht zur Bearbeitung freigegeben. **Ohne Nachweis**
  bedeutet, dass ein erledigter Eintrag weder Prüfung noch Commit vorweisen
  kann. Beides erklärt ein Tooltip direkt am Eintrag.
- `BLOCKIERT` bleibt offen und wird nicht als erledigt interpretiert.

### Ergebnis eines Pakets

Jedes Ticketdetail enthält die Karte **Ergebnis**. Sie erklärt in Klartext,
was nach dem Lauf gilt, ohne dass man Logs oder Diffs lesen muss:

- **Status:** der Zustand in verständlichen Worten, zum Beispiel „Wartet auf
  Freigabe (Pull Request offen)“ statt `waiting-merge`. Der Hinweis, dass ein
  fertiger Agent die Änderung noch nicht übernommen hat, erscheint nur, wenn
  für das Ticket ein belegter Lauf oder Nachweis vorliegt (etwa Session,
  Commit, Prüfung, PR, Worktree oder eine erfasste Sitzung); bei bereiten oder
  offenen Tickets ohne Lauf fehlt er. Ein blockiertes Paket erscheint nie als
  erledigt.
- **Änderungen:** Anzahl Commits und Dateien sowie eine gekürzte Dateiliste.
  Die Commit-Anzahl wird nur bei bekannter Zahl angezeigt und die Dateizahl
  getrennt; „unbekannt“ steht nur, wenn beide Angaben fehlen. Ein einzelner
  Nachweis-Commit zählt als ein Commit. Bei hinterlegter PR-URL erscheint der
  Link zum Pull Request; ohne PR-URL steht „unbekannt“, wenn GitHub für das
  Projekt konfiguriert ist oder ein GitHub-Remote existiert, sonst
  „nicht konfiguriert (lokaler Merge)“.
- **Akzeptanzkriterien:** jedes Kriterium mit Marke und Label sowie der
  Nachweisangabe (Befehl, Ergebnis und Grenzen der Aussage). Ein abgehaktes
  `[x]`-Kriterium trägt Haken und „Nachgewiesen“. Bei einem erledigten Paket
  zeigt ein nicht abgehaktes `[ ]`- oder unmarkiertes Kriterium den neutralen
  Zustand „Nicht einzeln geprüft“ statt eines Fehlers; bei anderen Zuständen
  steht „Offen“. Die Aussage bei erledigtem Paket mit Testbefehl lautet
  „Nachweis vorhanden – Kriterien nicht einzeln geprüft“, bei vollständig
  abgehakten Kriterien „Nachweis vorhanden“; ohne Testbefehl bleibt es bei
  „nicht belegt“, bei blockierten Paketen bei „blockiert – nicht erledigt“.
  Der Quellenhinweis nennt die Ticket-Checkboxen als Grundlage und weist auf
  die fehlende Einzelprüfung je Kriterium hin. Gelesen werden die Einträge
  unter der Überschrift `Akzeptanzkriterien` oder `Acceptance criteria`;
  fehlt diese Überschrift, zählen bestehende `- [ ]`/`- [x]`-Checkboxlisten
  in der ganzen Beschreibung als Kriterien, einfache Aufzählungen ohne
  Checkbox dagegen nicht.
- **Kosten:** der Wert aus „Auswertungen → Kosten“ für dieses Paket mit
  Währung und Einheit; bei unbekanntem Modellpreis steht ein Hinweis.
- **Abnahme (Web-Projekte):** Nach erfolgreichem Stand (erledigt, wartet auf
  Freigabe oder abgeschlossener letzter Lauf) zeigt die Karte einen
  kopierbaren Startbefehl (`npm start` oder `node server.js`), den Testbefehl
  (`npm test`) und, wenn ein Port erkennbar ist, die Vorschau-Adresse (zum
  Beispiel `http://127.0.0.1:8080`). Die Angaben werden aus `package.json`,
  `.vibe/project.env` und `server.js` gelesen und nie ausgeführt. Neu
  angelegte Web-Projekte enthalten dieselbe Start-/Testanleitung auch in ihrer
  `README.md`.

Fehlen Daten, steht dort ausdrücklich „unbekannt“ statt einer leeren Zeile.
Der deterministische Teil funktioniert ohne Agent. Optional lässt sich mit
**Zusammenfassung entwerfen** ein Agentenentwurf erzeugen; er erscheint in der
Oberflächensprache, wird aber erst nach **Übernehmen** Teil der Karte und
lässt sich mit **Verwerfen** wegwerfen. Der Prompt verbietet erfundene
Fakten; Nichtbelegbares wird als `UNBEKANNT` gekennzeichnet. Der Lauf nutzt
dieselbe Sandbox-Prüfung wie andere Agentenaufträge.

## Agentenläufe

```
vibe run <projekt> [agent]   # Lauf in tmux starten
vibe attach <projekt>        # an den Lauf anhängen
vibe logs <projekt>          # Lauf-Log verfolgen
vibe stop <projekt> [lauf]   # nur diesen Lauf beenden
vibe pause <projekt> [on|off]
vibe runs [list|prune]       # Läufe anzeigen; verwaiste Einträge aufräumen
```

- Ein Lauf hat eine eindeutige ID, ein eigenes Log und ein eigenes
  Prüfprotokoll. Gleichnamige Projekte kollidieren nicht.
- „Pause“ stoppt den laufenden Agenten nicht. Nach dem aktuellen Arbeitspaket
  wird kein neues begonnen; die Anforderung gilt einmalig.
- „Stoppen“ beendet ausschließlich den gewählten Lauf.
- `vibe runs` zeigt Registereinträge mit Zustand, Sitzungsstatus und
  Projektpfad. `vibe runs prune` markiert Einträge, deren tmux-Sitzung nicht
  mehr existiert, als beendet – auch wenn das Projektverzeichnis fehlt. Es
  werden dabei niemals Sitzungen beendet.
- „Dashboard beenden“ beendet weder Agentenläufe noch opencode. opencode wird
  getrennt über `vibe server stop` beendet.
- „Aktivität“ zeigt laufende und beendete Läufe mit Projekt, Zustand und
  „Öffnen“. „Auswertungen → Läufe“ bietet dasselbe Register mit Suche und
  Statusfilter sowie „Verwaiste beenden“ (prüft die tmux-Sitzung) und
  „Abgeschlossene entfernen“ (löscht nur beendete Einträge).

### Rückfragen und autonomer Modus

Ein Agent kann mit `vibe ask "Frage" --option "A" --option "B"` eine Rückfrage
stellen. Sie ist im Dashboard zentral sichtbar – Banner unter der Kopfzeile,
Zähler in der Kopfzeile, Eintrag in der Glocke und Postfach im situativen
Panel – und lässt sich dort mit Option oder Freitext beantworten. Im autonomen
Modus entscheidet der Agent selbst und dokumentiert die Entscheidung:

```
vibe autonomous on|off|status [--projekt <p>]
vibe questions
vibe answer <id> --option 1 --by nutzer
```

## Prüfungen

Pro Projekt sind `VERIFY_QUICK`, `VERIFY_PACKAGE`, `VERIFY_FULL` und
`VERIFY_TESTS` in `.vibe/project.env` konfiguriert. Die Ausgabe erscheint im
Register „Ausgabe“. Die automatische Abschlussprüfung eines Laufs und eine
manuelle Prüfung schreiben denselben Prüfzustand und erscheinen daher beide
oberhalb des Agentenprotokolls in derselben Ergebniskarte – ohne manuellen
Zusatzlauf, sobald die Abschlussprüfung endet. Die Karte kennzeichnet
„Automatische Prüfung des Laufs“ bzw. „Manuelle Prüfung“ und zeigt Status
(läuft, bestanden oder fehlgeschlagen), Befehl, Exit-Code, Start- und
Endzeitpunkt sowie das Prüfprotokoll (gekürzt oder vollständig einblendbar);
ein Fehlschlag ist hervorgehoben. Exitcodes werden unverändert angezeigt; ein fehlender
Prüfbefehl ist ein Fehler, kein Erfolg. Im Dashboard pflegt der Bereich
„Verifikation“ der Projekteinstellungen die vier Einträge: Status,
Vorlage aus dem erkannten Projekttyp, mehrzeiliger Editor und für die drei
Befehls-Einträge eine KI-Hilfe, deren Vorschlag erst nach ausdrücklicher
Übernahme gespeichert wird (`VERIFY_TESTS` hat keine KI-Hilfe). Leere
Werte werden abgelehnt; TODO-Platzhalter auf einer der drei Stufen werden
mit dem klaren Hinweis abgelehnt, dass der Befehl nichts prüft, und
blockieren den Laufstart bereits im Preflight. Der Warnhinweis in den
Einstellungen verlinkt direkt ins betroffene Feld. Die Warnung der
Paketprüfung verschwindet, sobald `VERIFY_PACKAGE` oder `VERIFY_FULL` einen
echten Befehl enthält und keiner der drei Werte ein TODO-Platzhalter ist.
`VERIFY_TESTS` enthält durch Leerzeichen getrennte Testverzeichnisse bzw.
-spezifikationen (z. B. `tests/unit tests/browser`), die der Vollmodus über
den Testläufer ausführt; es ist kein Shell-Befehl. Die Einstellung ist
verpflichtend: Fehlt ein gültiger Wert, gilt die Prüfkonfiguration als
unvollständig. Die Warnung im Bereich listet die betroffenen Punkte direkt;
ein fehlender Paketbefehl führt über „Zu den Prüfbefehlen“ zum Quick-Editor,
ein fehlender Testeintrag über seinen eigenen Knopf direkt in den
`VERIFY_TESTS`-Editor. Im Überblick erscheint „Verfügbar“ nur, wenn
Paketbefehl und `VERIFY_TESTS` gültig sind. Ein Lauf startet nicht bei
unvollständiger Prüfkonfiguration; auch der Preflight meldet ein fehlendes
oder ungültiges `VERIFY_TESTS` auf Deutsch und Englisch als Pflichtbefund und
verweist in der Assistentenfrage auf die Projekteinstellungen. Neue Projekte
aus den mitgelieferten Vorlagen enthalten nur die drei Befehls-Platzhalter
und zeigen die Warnung, bis `VERIFY_TESTS` gesetzt ist. Die Schaltflächen
„Prüfbefehle einrichten“ im Überblick und „Zu den Prüfbefehlen“ in der
Warnung scrollen zum Verifikationsbereich und öffnen den Editor der
Quick-Prüfung. Der Speichern-Knopf im Prüfbefehl-Editor heißt „Prüfbefehl
speichern“ (`Save check command`), der der Session-Grenze „Session-Grenze
speichern“.
Details zur Prüfumgebung: `docs/betrieb.md`, Abschnitt „Prüfungen und
Nachweise“.

## Einstellungen

Die Einstellungen nutzen den verfügbaren Platz über eine eigene Navigation und
gliedern sich in sieben Bereiche:

| Bereich | Inhalt |
| --- | --- |
| Globale AGENTS.md | Regeln für alle Projekte, einklappbar, mit Vorlage und Sicherung |
| Darstellung | Akzentfarbe (Farbmuster mit Vorschau), Sprache, Währung und Kurs |
| Zugriffssicherheit | Anmeldung, Token und Kennwort |
| Funktionen | optionale Funktionsschalter |
| Schranken | Werte global oder je Projekt, mit Abweichungsanzeige |
| MCP-Server | Karten mit Status, Umschalter, Test, Bearbeiten im Panel |
| Harness | Auswahl opencode oder Pi |

Die früheren Bereiche „Profile“ und „Teams“ wurden entfernt. Teams werden im
Bereich „Agenten & Teams“ verwaltet; gespeicherte Modellprofile werden beim
ersten Start nach dem Update einmalig gelöscht (die Agent-Rollen bleiben
erhalten).

„Schranken“ speichert alle Werte einer Ansicht gemeinsam und atomar; ein
ungültiger Wert ändert nichts. Jede Zeile nennt in der Hilfe den gültigen
Wertebereich und den Standard aus `/api/gates`; der Hinweis erklärt, dass der
Standard vom Runner kommt, ein globaler Wert den Standard überschreibt, ein
Projektwert global überschreibt und ein leeres Projektfeld auf den globalen
Wert oder Standard zurückfällt. Weitere Speichern-Knöpfe benennen ihren
Zusammenhang (z. B. „AGENTS.md speichern“, „Währung speichern“,
„Zugriffssicherheit speichern“, „MCP-Server speichern“). Kosten, Laufregister und Umgebung liegen nicht
mehr in den Einstellungen, sondern unter „Auswertungen“.

## Agenten, Modelle und Teams

- Globale Agenten liegen unter `~/.config/opencode/agents`, Projektagenten
  unter `<projekt>/.opencode/agents`. Projektagenten überschreiben gleichnamige
  globale Agenten; die Oberfläche macht die tatsächliche Priorität sichtbar.
- Der Agenteneditor bietet strukturierte Felder und Rohtext. Ungültige Eingaben
  verändern die bestehende Datei nicht. Vor Änderungen entstehen Sicherungen;
  `vibe agent backups|restore` stellt sie wieder her.
- Der Modellkatalog liegt im Bereich „Agenten & Teams“ unter dem Reiter
  „Modelle“ (`#/models`); er erscheint nur bei aktivem Funktionsschalter
  `models` unter „Einstellungen → Funktionen“. Die Werkzeugleiste enthält den
  Aktualisieren-Knopf, darunter folgen Schnellfilter, der Filter „Nur
  konfigurierte Modelle“ und die Modelltabelle. Der Katalog trennt Fakten,
  Messungen und Einschätzungen und nennt Quelle und Datum. „Unbekannt“ ist ein
  zulässiger Wert.
- **Teams** bündeln globale Agenten und legen fest, welche Modelle ein Lauf
  verwendet. Sie liegen im Bereich „Agenten & Teams“ unter dem Reiter „Teams“.
  Jedes Team erscheint als Karte mit Mitgliedern, Anzahl, Modellüberschreibungen
  und aktiven opencode-Agenten. Details öffnen im Kontext-Panel; Anlegen und
  Bearbeiten laufen zweistufig in der Bearbeitungsansicht. Es gibt immer ein
  Standardteam `default`; es ist editierbar, aber nie löschbar. Ein gespeichertes
  Team enthält mindestens einen Agenten. Stufe 1 wählt Name und Agenten
  (Pflicht, filterbar), Stufe 2 optional je Agent ein Modell. Leer bedeutet:
  Standardmodell des Agenten.
- Ist opencode der Harness, kann ein Team zusätzlich die festen Agenten
  `general` und `explore` aktivieren. Sie sind standardmäßig aus und benötigen
  beim Aktivieren ein Modell; Vorgabe ist das Modell des Vibe-Agenten.
- Jedes Projekt wählt in seinen Einstellungen ein Standardteam (Vorgabe
  `default`) und kann dort „Teams pro Arbeitspaket“ freischalten. Ist der
  Schalter aktiv, tragen Arbeitspaket-Karten in Entwurf oder Bereit eine
  Teamauswahl zwischen Titel und Aktionen; Vorgabe ist das Projektteam. Die
  Auswahl wird nur lokal in `.vibe/tickets.json` gespeichert und nicht mit
  GitHub abgeglichen. Karten in Umsetzung oder Erledigt sowie Bugs und Feedback
  haben keine Auswahl.
- Die Auflösung ist: Team am Arbeitspaket > Team am Projekt > Standardteam >
  Standardmodell des Agenten. Der Läufer setzt die Modelle für alle
  Teammitglieder durch; ein Agent kann kein anderes Modell wählen.
- Die frühere Profilverwaltung ist aus der Oberfläche entfernt. Beim ersten
  Start nach dem Update werden gespeicherte Modellprofile einmalig gelöscht; die
  Agent-Rollen bleiben erhalten. Die Legacy-Befehle `vibe profile` und
  `/api/profiles` bestehen ohne Dashboard-Oberfläche fort.

### AGENTS.md (Regeln für Agenten)

Jedes Projekt hat eine `AGENTS.md`. Sie entsteht beim Anlegen mit `vibe init`
aus der Vorlage des Projekttyps (`templates/<typ>/AGENTS.md`). Hat der
gespeicherte Typ keine eigene Vorlage (Legacy), bleibt er unverändert und
`vibe init` kopiert keine `templates/generic`-Vorlage; ein Wechsel auf einen
unbekannten Typ ohne Vorlage wird abgelehnt. Darin stehen ausschließlich
projektspezifische Hinweise.

Die verbindlichen Regeln für laufzeitgesteuerte Agentenarbeit (Arbeitskopie,
Prüfungen, Nachweise, Review, Ticketabschluss und Git-Operationen des Läufers)
liefert vibe getrennt: Der Läufer schreibt sie bei jedem opencode-Lauf als
versteckte Datei `platform_instructions.md` in den Zustandsordner und übergibt
sie opencode als zusätzliche `instructions`-Quelle. Sie liegen außerhalb jedes
Projekts und der persönlichen opencode-Konfiguration und haben höhere Priorität
als eine `AGENTS.md`. `vibe init`, `vibe new` und `vibe clone` ergänzen in
`AGENTS.md` keinen Regelblock; vorhandene Dateien bleiben unverändert.

Im Projektdetail unter „Einstellungen“ steht die Karte „AGENTS.md“ als erster
Bereich und zeigt den Inhalt:

- Die beiden Textfelder enthalten die freien Teile vor und nach einem noch
  vorhandenen Legacy-Block. Beide Teile sind immer bearbeitbar; „Speichern“
  schreibt die Datei.
- Ein Legacy-Block (`<!-- vibe:general-rules -->` bis
  `<!-- /vibe:general-rules -->`) aus älteren Projekten bleibt beim Speichern
  byte-identisch erhalten und wird nicht über die Oberfläche geändert. Neue
  Dateien enthalten keinen solchen Block.
- Fehlt die Datei, legt „Aus Vorlage anlegen“ sie aus der Typvorlage an.

## MCP-Server

```
vibe mcp list|show|test|on|off|rm|backups|restore [name] [global|<projekt>]
```

- Lokale Server: Programm und Argumente als Liste, Umgebungsvariablen.
- Remote Server: URL, Header, unterstützte Authentisierung.
- Vor dem Test wird erklärt, dass ein Programm gestartet oder eine
  Netzverbindung aufgebaut wird. Der Test prüft nur `initialize` und
  `tools/list`, keine fachlichen Werkzeuge.
- Maskierte Geheimnisse bleiben beim Speichern unverändert. Nicht
  unterstützte Felder werden nicht blind angeboten.
- Der Umschalter auf der Serverkarte schreibt den neuen Zustand in die
  Konfigurationsdatei und übernimmt den zurückgemeldeten Serverzustand; Karte,
  `GET /api/mcp` und Datei stimmen auch nach einem Neuladen überein. Ein
  deaktivierter Server wird nicht verbunden und der Verbindungstest meldet die
  Deaktivierung.

## Kosten

„Auswertungen → Kosten“ zeigt Tokens und Kosten je Projekt und Arbeitspaket,
aufgeschlüsselt nach Eingabe, Cache und Ausgabe, mit Monatssummen und dem
Anteil am Gesamtbetrag. Fehlt ein Preis, markiert die Zeile „Preis fehlt“ und
verlinkt in den Preis-Editor. Die Währung (EUR/USD samt Umrechnungskurs) wird
unter „Einstellungen → Darstellung“ gewählt. Unbekannte Preise bleiben
unbekannt; eingegebene Preise überschreiben sie nachvollziehbar. Der Katalog
enthält keine erfundenen Preise. Die Werte stammen aus den gespeicherten
Kosten der Arbeitspakete; mehrere Sitzungen eines Pakets werden zusammengefasst.
Die Monatssummen sind aufklappbar: Paket- und Sitzungszeilen erscheinen gruppiert
unter ihrem Monat erst nach dem Aufklappen, die Monatszeile selbst bleibt
unverändert. Pakete ohne Monat stehen in einer abschließenden Gruppe „Ohne
Monat“.
Nach erfolgreichem Abschluss eines Pakets bleiben seine Kosten erhalten, auch
wenn die zugehörigen Sitzungen entfernt wurden. Nicht eindeutig zuzuordnende
Altdaten übernimmt `vibe sessions migrate <Projekt>` nicht; die Ausgabe nennt
die betroffenen Sitzungskennungen.

## Umgebung und Release

„Auswertungen → Umgebung“ zeigt:

- die Releasebasis: Version, Commit und Herkunft der Kennung (Installation oder
  Quelle),
- die Umgebungsprüfung (`vibe doctor`): Schreibbarkeit, Werkzeuge,
  opencode-Version, das Python-Paket `cryptography` für die Verschlüsselung
  neuer GitHub-Token,
  Katalog, freier Platz.

`/api/health` liefert dieselbe Releasekennung ohne Geheimnisse und dient dem
Starter zur Erkennung einer echten vibe-Instanz.

### Harness auswählen (opencode/Pi)

Neben opencode (Standard und Initialwert) ist Pi verfügbar, wenn das Programm
im PATH liegt: `npm install -g --ignore-scripts @earendil-works/pi-coding-agent`.
Nicht installierte Harnesses erscheinen deaktiviert mit der Anzeige
„(nicht installiert)“; die Statuszeilen der Harnesses werden „Installiert“
oder „Nicht installiert“ nennbar. Für nicht installierte Harnesses ist ein
Installieren-Knopf sichtbar: Er führt den Registry-Befehl aus, prüft danach
erneut (npm läuft, Version wird geprüft) und meldet Rückmeldung im
Feedback-Bereich — bei Erfolg ist die Option aktiviert und der Status
„Installiert“. Das Speichern eines nicht installierten Harness als Auswahl
wird abgelehnt („Auswahl nicht gespeichert.“); die Ansicht zeigt immer den
tatsächlich persistierten Zustand (`harness.json`), nicht den lokalen
Wunschzustand. Das CLI `vibe harness use` bleibt unverändert.

## Glossar und Begriffshilfe

Fachbegriffe sind in der Oberfläche gepunktet unterstrichen. Ein Hover oder
Tastaturfokus öffnet die Erklärung; Klick, Antippen sowie Enter und Leertaste
schalten sie um, Escape schließt sie. Jede Erklärung verlinkt mit „Mehr im
Glossar“ auf die Glossarseite im Dashboard (`#/glossary`). Pro Ansicht ist nur
das erste Vorkommen eines Begriffs markiert. Die Oberfläche und die
Glossarseite sind auf Deutsch und Englisch verfügbar; die englische
Dokumentation steht in `docs/GLOSSARY.md`.

| Begriff | Erklärung |
| --- | --- |
| Harness | Das Programm, das die KI-Modelle ansteuert und im Projekt arbeitet. Vibe nutzt aktuell OpenCode. |
| OpenCode | Ein Programm für KI-gestütztes Programmieren. Vibe startet und überwacht es. |
| Anbieter | Die Firma, bei der du KI-Modelle nutzt, z. B. über einen API-Schlüssel. |
| API-Schlüssel | Ein geheimer Zugangscode, mit dem OpenCode bei deinem Anbieter Modelle nutzen darf. |
| Modell | Das KI-Modell, das die Arbeit ausführt. Es unterscheidet sich in Qualität, Geschwindigkeit und Preis. |
| Agent | Eine Rolle mit festen Anweisungen, z. B. Programmierer oder Prüfer. |
| Team | Eine Zusammenstellung von Agenten, optional mit eigenem Modell je Agent. |
| Arbeitspaket | Eine abgegrenzte Aufgabe mit Ziel und Akzeptanzkriterien. |
| Run | Ein Durchlauf, in dem ein Agent ein Arbeitspaket bearbeitet. |
| Runner | Der Teil von Vibe, der Pakete, Arbeitsordner, Prüfungen und Abschluss koordiniert. |
| Worktree | Ein eigener Arbeitsordner für ein Paket, damit dein Hauptstand unberührt bleibt. |
| Verifikation und Gate | Automatische Prüfungen, die bestanden sein müssen, bevor ein Paket als fertig gilt. |
| MCP | Eine Schnittstelle, über die Agenten zusätzliche Werkzeuge nutzen können. |
| Sandbox | Eine Schutzgrenze, die dem Agenten nur das Schreiben in erlaubten Ordnern erlaubt. |
| Einrichtungsassistent | Der geführte Erststart unter `#/setup` mit sechs Schritten vom Systemcheck bis zum Abschluss „Fertig“ samt optionalen nächsten Schritten. |
| OAuth-Token | Ein zeitlich begrenztes Anmelde-Token eines Anbieters oder von OpenCode. Es liegt außerhalb des Repositories und erscheint nie in Logs oder Kommandozeilenargumenten. |
| Workspace | Der Ordner, in dem Vibe Einstellungen und Laufzeitdaten ablegt. Er ist von den Projektquellen getrennt. |
| Pull Request und Merge | Der Vorschlag, die Änderung zu übernehmen, und die tatsächliche Übernahme. |

## Beenden und Daten

- Dashboard: Knopf im Dashboard oder `vibe ui stop`.
- opencode: `vibe server stop`.
- Agentenlauf: `vibe stop <projekt> [lauf]`.
- Laufzeitdaten und Sicherungen bleiben bei einem Update und bei einem
  Uninstall erhalten. Wo sie liegen und wie sie gesichert werden, steht in
  `docs/betrieb.md`.

## Weiterlesen

- `docs/betrieb.md` — Betrieb, Diagnose, Installation, Release.
- `docs/grenzen.md` — bekannte Grenzen und nicht zugesagte Funktionen.
- `docs/checkliste.md` — Abnahmecheckliste mit Versionen und Ergebnissen.
- `docs/abnahme.md` — dokumentierte manuelle Abnahme des Starters.
- `docs/features/V-020.md` — fachliche und technische Dokumentation dieses
  Arbeitspakets.
- `docs/features/README.md` — Index der Feature-Dokumentation: aktuelles
  Verhalten je Feature und die Nachweise je Arbeitspaket.
