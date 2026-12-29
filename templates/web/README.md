# {{NAME}}

Web-Projekt mit einem minimalen statischen Node.js-Server.

## Start

```bash
npm start
```

Der Server läuft danach unter http://127.0.0.1:8080 und liefert `index.html` aus.
Einen anderen Port wählt man über die Umgebungsvariable `PORT`, zum Beispiel:

```bash
PORT=3000 npm start
```

Die Seite ist dann unter http://127.0.0.1:3000 erreichbar.

## Tests

```bash
npm test
```

Die Tests starten den Server mit `node --test` und prüfen die statischen Dateien und Antworten.
