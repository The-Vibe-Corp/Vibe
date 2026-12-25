# Harness- und opencode-Kompatibilität

Stand: 2026-12-06 (GH-224)
Harness: **opencode** (installierte Version); **Pi** als alternative
Harness-Schicht
Adapter: `src/vibe/vibe_opencode.py` (opencode),
`src/vibe/vibe_harness.py` (Auswahl und Start beider Harnesses)
Bezug: `SPEC.md` (Abschnitte „Modelle und Anbieter“, „MCP-Verwaltung“,
„Diagnose“)

## Zweck

vibe behandelt das Coding-Harness als austauschbare externe Schnittstelle.
Alle Annahmen über Unterbefehle, Ausgabeformate, Konfigurationsschema und
Agentenregeln liegen deshalb in Adaptern. Ändert sich ein Harness, wird zuerst
der zugehörige Adapter und diese Datei geprüft und angepasst — nicht
verstreuter Code in CLI, Web-API oder MCP-Verwaltung.

Geprüft ist die opencode-Version `TESTED_OPENCODE_VERSION` (`2.1.4`,
`src/vibe/vibe_setup_opencode.py`). Ohne ausdrückliche Versionsangabe
verwendet vibe die installierte opencode-CLI und installiert die aktuelle
2.x-CLI aus dem npm-Paket `@opencode/cli` (das alte `opencode-ai`-Paket
liefert nur die 1.x-Linie); eine bereits installierte Version wird dabei nicht
ersetzt. Für die getestete Version gibt es einen gepinnten Installationsweg:
`install` und `install_local` akzeptieren optional `version` und installieren
dann exakt `@opencode/cli@<version>` (lokal weiterhin mit `--prefix ~/.local`).
Eine gepinnte Installation läuft auch dann, wenn bereits ein Binary vorhanden
ist, und kann so auf die getestete Version wechseln. Ungültige Versionsangaben
werden vor jedem Installationslauf abgelehnt (HTTP 400, Code
`invalid_version`). Es werden keine geprüften Profile geführt; die
installierte Version darf in der Diagnose angezeigt werden, ist aber keine
Voraussetzung für Modelle, Serverstart, MCP-Schreiben oder Agentenspeichern.

Ausnahme rein informativ (GH-382, ergänzt GH-414): die Einrichtungs-Statusleiste
nennt die geprüfte Version `TESTED_OPENCODE_VERSION` und zeigt bei abweichender,
lesbarer Version den Hinweis „ungeprüfte Version (geprüft: 2.1.4)“ als Warnung.
Ein kurzer Erklärtext sagt, dass die Version nicht gegen diese Vibe-Version
getestet ist, funktionieren kann, aber nicht garantiert ist, und empfiehlt bei
Problemen die getestete Version. Eine Schaltfläche installiert die getestete
Version über den gepinnten npm-Weg (nach Zustimmung); während der
npm-Installation nennt die Statusmeldung die erwartete Dauer von 1–3 Minuten.
Der Hinweis blockiert nichts; Zustandsbuchstaben und Schritte bleiben
unverändert, und bei gleicher oder nicht lesbarer Version erscheinen Erklärung
und Aktion nicht.

## Harness-Schicht

`src/vibe/vibe_harness.py` kapselt die Auswahl und den Start des Harness:

| Aufgabe | Verhalten |
| --- | --- |
| Auswahl | `harness.json` im Zustandsordner; `VIBE_HARNESS` überschreibt sie für einen Prozess. Fehlt die Datei, bleibt opencode der Default. |
| Diagnose | `probe` ruft `<binary> --version` ohne Modellaufruf auf und meldet `ready`, `missing`, `timeout`, `error` oder `unknown`. |
| Einrichtung | `setup_plan` nennt offiziellen Bezug, Hinweis und Installationsbefehl als Argumentliste. |
| Modellliste | opencode über den Adapter; Pi über `pi --list-models`. |
| Agentenlauf | `run_argv` baut die Argumentliste für opencode oder Pi. |

Die Auswahl ist in `setup-vibe.py` (`--harness`, interaktive Frage bei der
ersten Installation) und in der Oberfläche (Umgebungsansicht, `/api/harness`)
änderbar. Ein Update ohne `--harness` behält die gespeicherte Auswahl.

### Pi 1.5.0

Pi wird über `@earendil-works/pi-coding-agent` installiert und benötigt
Node.js 22.19 oder neuer. vibe startet es im Print-Modus:

```
pi --print --no-session [--model <provider/modell>] [--name <titel>] -- <prompt>
```

Der Prompt-Text der gewählten opencode-Agentendatei wird der Aufgabe
vorangestellt; Frontmatter wird nicht mitgesendet. `--no-session` allein
machte den Lauf **nicht** Sandbox-verträglich: Pi liest und schreibt sein
Agentenverzeichnis `~/.pi/agent` unabhängig von `XDG_*` — auch ohne
Sitzungsdateien, zum Beispiel die Sperrdatei `trust.json.lock` beim Lesen
der Vertrauensliste (Bug B4). Die Scratch-Sandbox (F7) legt deshalb vor
jedem Lauf den eigenen, beschreibbaren Agentenordner
`<Sandbox-Zustandsort>/pi/agent` an, legt ihn über die von Pi
ausgewertete Umgebungsvariable `PI_CODING_AGENT_DIR` als Agentenverzeichnis
fest und bindet die reale `~/.pi/agent/auth.json` in diesen Ordner
ausschließlich lesend ein, damit Pi beim Lauf auf die angemeldeten
Modellprovider zugreifen kann. Ohne Sandbox (`SANDBOX=off`) läuft Pi
unverändert mit dem normalen `~/.pi/agent`.

Bekannte Grenzen von Pi in vibe:

- Pi liest keine opencode-Agentendateien und keine Subagenten-/Rechteprüfung;
  vibe übergibt deshalb nur den Prompt-Text.
- Mit Sandbox enthält der Pi-Agentenordner nur `auth.json` (lesend
  gebunden) und die vom Lauf erzeugten Dateien. Nutzerbezogene
  Konfigurationen wie `settings.json` und `models-store.json` werden
  bewusst nicht gebunden: Schreibzugriffe von Pi innerhalb der Sandbox
  sollen im Sandbox-Zustandsort landen, nicht in `~/.pi/agent`. Pi im
  Lauf kennt deshalb keine davon abgeleiteten Voreinstellungen
  (Standardmodell, benutzerdefinierte Anbieter); vibe setzt `--model`
  ausdrücklich, und die Anmeldung kommt allein aus `auth.json`.
- Die Oberfläche zur Agentenverwaltung bleibt auf das opencode-Dateiformat
  ausgelegt. Pi nutzt dieselben Dateien als Prompt-Quelle.
- Pi-Projektkonfiguration unter `.pi` wird im Print-Modus ohne
  Vertrauensentscheidung nicht geladen; `AGENTS.md` wird weiterhin gelesen.
- MCP-Konfiguration und opencode-Server bleiben opencode-spezifisch. Bei
  gewähltem Pi meldet `/api/server` `server_supported:false` und die
  Oberfläche blendet die opencode-Server-Steuerung sowie den
  opencode-Weboberflächen-Link aus (F20).
- Zusatzanweisungen während des Laufs sind opencode-bezogen. Bei gewähltem
  Pi lehnt die API `/api/steer` die Anweisung ab (Print-Modus, keine
  fortsetzbare Session) und versucht keine Zustellung; die Steuerkarte
  nennt die Grenze vorab und sendet bei Pi nicht (F20, AP14).
- Das Steuern und Fortsetzen sind Fähigkeiten des Harness: nur opencode
  unterstützt beide (`steer`, `continue`); Pi läuft im Print-Modus
  (`--no-session`) ohne fortsetzbare Session. Die Ausgabeansicht bietet bei
  Pi weiterhin die Live-Verfolgung über den Ereignisstrom; Steuern und
  Fortsetzen bleiben mit klarer Nichtverfügbarkeitsmeldung gesperrt (AP14).
- Die Kostenerfassung liest weiterhin die opencode-Sitzungsdatenbank; für
  Pi-Läufe gibt es noch keine Kostenzuordnung.
- Pi-Sitzungen werden nicht fortgesetzt (`--no-session`); jeder Agentenlauf
  ist eigenständig, und der Läufer übergibt dem Pi-Zweig nie `--session`
  (AP14).
- Die Session-Auflistung (AP19) listet keine Pi-Läufe, weil der Protokollfilter
  deren flüchtige Kennung bewusst nicht erfasst; Fortsetzen wird in CLI, API
  und Karte bei Pi nicht angeboten (Hinweis mit „Pi“ und „--no-session“).

## Was der Adapter kapselt

Der Adapter verwendet feste, validierte Befehle und Regeln:

| Bereich | Umsetzung |
| --- | --- |
| Modelllisting | `opencode models --standalone`, Zeilen `anbieter/modell` |
| Serverstart | `opencode serve --hostname <host> --port <port>` als Argumentliste |
| Agenten | Projektverzeichnis `.opencode/agents`; Frontmatter-Prüfung mit Pflichtfeld `description`, festen `mode`-Werten (`primary`, `subagent`, `all`) und nichtleerem Prompt |
| MCP-Schema | Erkennung ausschließlich aus der vorhandenen Konfiguration; eine leere oder fehlende Konfiguration verwendet `mcp.servers` |
| MCP-Status | `enabled` und `disabled` werden gleichwertig ausgewertet und beim Schreiben konsistent in beiden Schlüsseln geführt |

Es gibt keine Versionsprüfung, keinen Profil-Fallback und keinen
Versionsriegel. Fehlendes Programm, Fehlercode und Zeitüberschreitung werden
bei Modelllisting und Diagnose weiterhin getrennt gemeldet.

### Modelllisting

Der Adapter verwendet `opencode models --standalone`. Der eigene Server
verhindert eine Kollision mit einem bereits laufenden verwalteten
opencode-Dienst.

Unerwartete Ausgabe (Exit 0, aber keine erkennbare Modell-ID) gilt als Fehler,
nicht als leere Erfolgsliste. Ein leerer Katalog ohne Ausgabe bleibt eine
gültige leere Liste. Fehlendes Programm, Fehlercode und Zeitüberschreitung
werden getrennt gemeldet; das Ergebnis trägt keine Versionsinformation und
keine Versionswarnung.

### MCP-Schema

`vibe_mcp` erkennt das Schema ausschließlich aus der vorhandenen
Konfiguration. Die Reihenfolge ist:

1. Vorhandene Konfiguration mit `mcp.servers` → Schema `servers`.
2. Vorhandene Konfiguration mit Serverobjekten direkt unter `mcp` → Schema
   `classic`.
3. Nicht zuordenbare Einträge unter `mcp` → Schema unbekannt; es wird nichts
   geschrieben. Das gilt auch für gemischte Blöcke mit Serverobjekten und
   weiteren Objekten, damit kein unbekannter Eintrag verloren geht.
4. Leere oder fehlende Konfiguration → Schema `servers` mit leerer Serverliste;
   beim Schreiben wird `mcp.servers` angelegt.

Eine Versionsermittlung findet dabei nicht statt.

### MCP-Status und deaktivierte Server

Der Aktiv-Zustand ist layout-neutral. Ein Server gilt als deaktiviert, wenn
`disabled` `true` oder `enabled` `false` ist; alle anderen Fälle gelten als
aktiv. Beim Speichern und Umschalten schreibt vibe beide Schlüssel konsistent.
Die Anzeige führt `enabled` und `disabled` als zueinander negierte Werte.

Ein dauerhaft deaktivierter Server wird nicht verbunden: `vibe mcp test`
verweigert den Test vor jedem Prozessstart oder HTTP-Aufruf. Ein ausdrücklich
übergebener Entwurf (etwa aus dem Formular) bleibt testbar.

Der Paket-Läufer erzwingt die Sperre für jeden opencode-Aufruf. Er liest die
deaktivierten Server aus der globalen Konfiguration, der Projektkonfiguration
und einer bereits gesetzten `OPENCODE_CONFIG_CONTENT`. Für jeden Treffer
schreibt er einen geheimnisfreien Stub in `OPENCODE_CONFIG_CONTENT`:

- lokal: `{"type": "local", "command": ["/bin/false"], "enabled": false,
  "disabled": true}`
- remote: `{"type": "remote", "url": "http://127.0.0.1:1/", "enabled": false,
  "disabled": true}`

Befehle, URLs, Header, Umgebung und OAuth-Geheimnisse des deaktivierten
Servers werden nie übernommen. Innerhalb der Konfigurationsdateien gewinnt die
spätere Definition: ein aktiver Eintrag einer späteren Datei hebt einen
früheren Stub auf. Ein geerbter aktiver Eintrag in
`OPENCODE_CONFIG_CONTENT` kann dagegen keinen Server wieder aktivieren, den
die globale oder die Projektkonfiguration deaktiviert hat; ein deaktivierter
Inline-Eintrag fügt weiterhin einen Stub hinzu. Weil
`OPENCODE_CONFIG_CONTENT` sowohl für `opencode run` als auch für den privaten
Server gilt, sind die Stubs in beiden Startwegen wirksam. Solange Stubs vorhanden sind, verwendet der Läufer keinen
bereits laufenden gemeinsamen opencode-Server, sondern startet einen eigenen
Server mit derselben Inline-Konfiguration.

### MCP-Konfigurationsdateien

`opencode mcp add` sucht die Konfiguration in dieser Reihenfolge und verwendet
die erste vorhandene Datei:

1. `<basis>/opencode.json`
2. `<basis>/opencode.jsonc`
3. `<basis>/.opencode/opencode.json`
4. `<basis>/.opencode/opencode.jsonc`

Ohne Treffer wird `<basis>/opencode.json` angelegt. Für globale Server ist
`<basis>` das opencode-Konfigurationsverzeichnis (`~/.config/opencode`), für
projektbezogene Server das Projektverzeichnis. `vibe_mcp.cfg_path()` bildet
genau diese Reihenfolge ab, damit vibe nicht eine andere Datei bearbeitet als
opencode zuerst liest.

### MCP-Verbindungstests

Der Verbindungstest prüft ausschließlich `initialize`, sendet
`notifications/initialized` und fragt `tools/list` ab. Ein `tools/call` wird
nie automatisch ausgelöst; die Oberfläche und die CLI weisen vor dem Test auf
gestartete Programme beziehungsweise Netzverbindungen hin.

Unterstützt werden genau zwei Transporte:

| Typ | Transport | Ablauf |
| --- | --- | --- |
| `local` | Standard-Ein-/Ausgabe (stdio) | Programm aus `command` starten, JSON-RPC je Zeile |
| `remote` | Streamable HTTP | POST mit JSON; Antwort als JSON oder Server-Sent Events |

Andere Transporte (z. B. WebSocket oder ein klassischer SSE-Endpunkt per
`GET /sse`) werden nicht getestet. Sie werden als „nicht unterstützt“
gemeldet und nicht als defekter Server dargestellt.

Die Fehlerarten sind getrennt: `program` (Programm fehlt oder startet nicht),
`timeout`, `dns`, `tls`, `network`, `http`, `auth`, `protocol`, `config` und
`unsupported_transport`. Jedes Ergebnis nennt den Transport und die
Fehlerart. Eine JSON-RPC-Antwort ohne objektförmiges `result` wird als
`protocol` gemeldet und nicht als Ausnahme weitergereicht.

OAuth: vibe führt keine Anmeldung durch, startet keinen Browser und liest
keine Tokens. Bei einem Server mit OAuth muss die Anmeldung vorher mit
`opencode mcp auth <name>` erfolgen. Der Test kann ohne gültige Anmeldung mit
HTTP 401 enden; das ist kein Hinweis auf einen defekten Server.

Limits: Der Test wartet höchstens 90 s (`local`) beziehungsweise 60 s
(`remote`), mindestens jedoch 5 s; das Feld `timeout` wird darauf begrenzt.
`timeout` darf eine positive Millisekundenzahl oder ein Objekt mit positiven
Werten für `startup`, `catalog` und `execution` sein; für das Zeitlimit gilt
`execution` vor `catalog` vor `startup`. Bei `remote` gilt die Frist je Anfrage
einschließlich des Wartens auf Status und Header; die
`initialized`-Benachrichtigung hat zusätzlich höchstens 5 s.
Werkzeuglisten werden auf 200 Einträge und Beschreibungen auf 160 Zeichen
gekürzt, HTTP-Antworten auf 1 MiB und die Stdio-Ausgabe auf 4 MiB. Die
Diagnoseausgabe ist zusätzlich auf 4000 Zeichen stderr, 1000 Zeichen Fehler
und 2000 Zeichen Hinweis begrenzt.

Prozesscleanup: `local`-Tests starten in einer eigenen Prozessgruppe. Nach
dem Test wird die ganze Gruppe beendet; damit enden auch von einem
Mockserver gestartete Kindprozesse. Ein Dauerstream im
`remote`-Test wird nach der gesuchten Antwort beendet, statt unbegrenzt
weiterzulesen.

Geheimnisse: Werte aus `environment`, geheimen `headers`, geheimen
URL-Parametern, `oauth.clientSecret` und geheimen Argumenten werden aus
Schritten, Fehlern, Hinweisen und Serverangaben entfernt. Zusätzlich werden
`Bearer`-/`Basic`-Werte und Zuweisungen wie `token=…` maskiert. Ein
unbenanntes positionales Argument in `command` ist nicht als Geheimnis
erkennbar; solche Werte gehören in `environment`, Header oder benannte
Optionen.

### Verlustarme Bearbeitung

`vibe_mcp` ersetzt beim Speichern nicht den gesamten `mcp`-Block. Es ändert nur
den betroffenen Servereintrag und dessen geänderte Felder. Dadurch bleiben
JSONC-Kommentare, Trailing Commas, Formatierung und unbekannte Einstellungen
außerhalb des geänderten Feldes erhalten. Unveränderte Servereinträge werden
nicht neu geschrieben; maskierte Geheimnisse werden vor dem Schreiben aus dem
bisherigen Eintrag wiederhergestellt. Lässt sich ein maskiertes Geheimnis
nicht zuordnen (fehlender bisheriger Schlüssel oder URL-Parameter), bricht der
Schreibvorgang ab, statt `***` oder einen leeren Wert zu speichern.

Beim Bearbeiten bleiben alle nicht gelieferten Felder des bisherigen Eintrags
erhalten, einschließlich unbekannter Felder und aktueller Schemafelder wie
einem objektförmigen `timeout`, `codemode`, `protocol` oder `pool`. Es gibt
keine Feld-Whitelist; geprüft werden nur die strukturellen Typen.

### Agenten

Der Adapter liefert das Projektverzeichnis `.opencode/agents` und prüft
Frontmatter und Prompt gegen feste Regeln. Die globalen Agenten liegen
weiterhin unter `~/.config/opencode/agents` (über das Pfadmodell
konfigurierbar).

### Serverstart

Der Adapter baut die Argumentliste
`opencode serve --hostname <host> --port <port>`; der tmux-Aufruf quotet sie
mit `shlex.join`. Der Serverstart prüft keine Version und gibt keinen
Versionshinweis aus.

## Grenzen

- Die Prüfung bezieht sich auf die CLI von opencode, nicht auf jede
  Weboberfläche oder API-Version.
- `opencode models` kann je nach Anbieter-Anmeldung unvollständig sein; die
  Liste ist keine Nutzungsberechtigung.
- Agentenregeln und das Projektverzeichnis `.opencode/agents` gelten
  unabhängig von einer opencode-Version.
- Die MCP-Sperre des Läufers deckt die von vibe verwalteten Konfigurationen
  und die Inline-Konfiguration ab. Eine von System- oder Managed-Konfiguration
  eingebrachte Serverdefinition sowie ein Agent mit Shell-Zugriff, der die
  Konfiguration selbst umgeht, liegen außerhalb dieses Schutzgeländers.
- `vibe models` zeigt nur die Liste. Fehler des Adapters erscheinen über
  `vibe doctor`; die Modellansicht bleibt bei einem Fehler leer.
- `opencode session list` im Projektmenü umgeht den Adapter weiterhin. Der
  Agentenstart läuft über `src/vibe/vibe_harness.py`.
