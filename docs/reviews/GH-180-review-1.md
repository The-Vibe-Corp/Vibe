## Unabhängige Review — Arbeitspaket GH-180

**Änderungsumfang (geprüft):** Branch `feature/korbat/gh-180`, Startcommit `58d3a9a`. Der Änderungsumfang basiert auf dem vom Koordinator gelieferten `git status`: 12 geänderte Dateien + neue Datei `docs/features/GH-180.md`.

**Materiallack bei Nachweisen (Offenlegung):** In dieser Reviewer-Sitzung war Shell/Git-Zugriff durch Berechtigungen vollständig gesperrt (`permission denied: shell`), daher konnte ich den Literal-Diff gegen `58d3a9a` nicht unabhängig erzeugen. Ich habe den aktuellen Zustand jeder Datei in der Änderungsliste vollständig inspiziert (Implementierung, i18n, Manifest, alle vier Dokumentationsdateien, alle vier Testdateien) und das Implementierungsverhalten über die Quelldatei selbst überprüft. Ich kann somit nicht unabhängig ausschließen, dass die Koordinatorenliste etwas weglässt oder dass es innerhalb dieser Dateien andere Diffs gibt; die übermittelten Ergebnisergebnisse für `verify.sh full`/`quick` in genau diesem Baum stützen den Änderungsumfang.

### Zufriedene Kriterien (Gruppierung nach Nachweisart)

**1. Zustands-/Typgrenze — close nur für `kind === 'package'` && Rohzustand `waiting-merge` (Detail-Panel)**
- Implementierung: `bin/web/nova-project-actions.js:343-369` — der Button existiert nur im `blocked || waiting-merge`-Hinweis-Zweig, bewacht von `kind === 'package' && rawState === 'waiting-merge'`; `nvpRowKind` (`nova-project-core.js:219-223`) liefert `'package'` nur für echte Pakete (Feedback-Zeilen werden abgeleitet), `nvpRawState` (`nova-project-core.js:106-117`) normalisiert sowohl `'WARTET AUF MERGE'` als auch `'waiting-merge'`.
- Nachweise: statische Verträge `test_work_packages.py:3047-3088`, `test_github_issues.py:2038-2058`, `test_worktrees.py:1330-1362` (Bereichsüberprüfung: Bewachung in ≤600 Zeichen vor dem Button; Card-/Editor-Bereiche ohne `package-close`/`/api/package`; `ticket-close` im gesamten Nova-Text nicht vorhanden). Verhaltenstests: Browser `test_23` (offen/blockiert → 0 Buttons, Zustand unverändert), `test_12`/`test_34` (GH-82 für offenes Ticket + Editor intakt), `test_detail_offers_no_control_for_in_progress_or_done` (`package-close` zählt 0).

**2. Runner-Hinweis bleibt erhalten**
- Die Hinweis-Pille wird für `blocked` und `waiting-merge` vor dem Button hinzugefügt (`nova-project-actions.js:344-348`); der bestehende Browser-Test `test_runner_owned_blocked_and_waiting_states_have_no_control` (test_work_ui.py:594-635) besteht weiterhin auf count == 1 und Sichtbarkeit für `waiting-merge` — die GH-82-Einschränkung bleibt für den Hinweis selbst bestehen.

**3. Fehlerpfad — Backend-Ablehnung im Fehlerkasten, Panel bleibt offen, Speicherzustand unverändert**
- Implementierung Zeilen 360-364: `nvpShowError(error, ...)` ohne `NV.context.close()`. Verhaltenstest Browser `test_22` (test_work_ui.py:4110-4157): Backend-Ablehnung erscheint im `[data-nv-form-error]`, Panel sichtbar, Store- und Card-`data-nv-state` bleiben `waiting-merge`, `confirm`-Dialog aufgezeichnet. Das entsprechende Backend-Verhalten ist HTTP-Level-getestet (`test_worktrees.py:1458-1474`).
- `nvpPost` (`nova-project-core.js:366-376`) fängt Ablehnungen ab und gibt null zurück, sodass die `then`-Kette des Buttons bei Laufzeitfehlern nicht unbehandelt ablehnen kann; `nvpShowError` mit leerer Nachricht hält den Kasten verborgen.

**4. Erfolgspfad — Panel schließt, re-rendert**
- Implementierung Zeilen 365-366 (`NV.context.close(); NV.render()`), statisch von denselben Unit-Verträgen abgedeckt. Das Backend-End-to-End-Ergebnis (`package_close`, `vibe_tmux.py:65-140`) ist von T-G1/T-W1 abgedeckt.

**5. Kein `/api/ticket action=close`, kein Backend-Umbau**
- Kein `ticket-close` in irgendeinem Nova-Chunk (in Unit-Tests durchgesetzt); die Ticket-API-Ablehnung bleibt verhaltensgetestet (`test_work_packages.py:1937-1956`, beide `confirm`-Varianten). Die Änderungsliste berührt keine Backend-Python-Datei — `/api/package` und `package_close` sind wie von GH-82 belassen.

**6. i18n EN/DE**
- Beide neuen Schlüssel in beiden Wörterbüchern vorhanden: `i18n-en-2.js:509-510`, `i18n-de-2.js:567-568` (DE-Identität, EN übersetzt, `{{id}}`-Platzhalter erhalten). `tr()` (`nova-core-base.js:93-99`) delegiert Variablen an die Engine; `window.confirm(String(question))` in Zeile 357 entpackt das Box-Objekt korrekt. Der `'Abgeschlossen'`-Fallback in Zeile 358 hat keinen EN-Eintrag, ist aber nicht erreichbar: `package_close` gibt bei Erfolg immer eine nicht-leere Nachricht zurück, und der Coverage-Scan erzwingt keine dynamischen `tr()`-Argumente — kein Mangel.

**7. Manifest & Doku**
- `docs/import-manifest.json:3-12`: GH-180-Eintrag mit genau den drei geänderten Web-Dateien, Grund entspricht der Entscheidung; Hash-Registry von `verify.sh quick` (Exit 0, übermittelt) validiert.
- `docs/features/GH-180.md`: proportional, korrekt (Problem, Ergebnis, Entscheidung, übermittelte Übermittlungszahlen, präzise Einschränkung). Supersession-Notiz `GH-82.md:3-7` ist präzise: nur der Detail-Button kehrt zurück; Runner-Owned-Zustände, das Fehlen von `ticket-close` und die Ticket-API-Ablehnung bleiben bestehen. Die Living Docs `current/work-packages.md:16-26,37-42`, `current/github.md:53-58`, `current/ui-shell.md:69-71` sind widerspruchsfrei und stimmen mit der Implementierung überein. Die Änderung erfüllt die SPEC.md-Zeile 86 („manueller Merge und Abschlussbestätigung“).

**8. Testmodifikationen sachgerecht, nicht abgeschwächt**
- Die angepassten `test_github_issues.py`-Erwartungen (F34/legacy-Karten: „`package-close` im Detail, an kind+waiting-merge gebunden“) sind die korrekte Spiegelung der Supersession; GH-82-Assertions wurden überall dort, wo sie noch gelten, verschärft statt gelockert (z.B. `assertNotIn("ticket-close", ...)`, keine Card-/Editor-schließenden Hooks). Kein gültiger Check wurde abgeschwächt.

### Blockierende Probleme

Keine.

### Nebenvorschläge (optional, nicht blockierend)

1. **Doppel-Toast bei abgelehntem Close** — `nova-project-actions.js:358-364` mit `nova-project-core.js:369-370` und `nova-project-core.js:26`: eine Ablehnung (`ok === false`) zeigt dieselbe Backend-Nachricht zweimal als Toast (einmal von `nvpPost`, einmal innerhalb von `nvpShowError`) zusätzlich zum Fehlerkasten. Andere Detail-Aktionen nutzen nur einen Benachrichtigungskanal. Vorschlag: die Nachricht hier ohne erneuten Toast anzeigen. Reines UX-Politurproblem.
2. **UI-Erfolgspfad nur statisch abgedeckt** — Das Schließen des Panels + `NV.render()` bei Erfolg ist nur per Quellcode-Assertion statt durch einen Browser-Test gedeckt; die Einschränkung ist dokumentiert (test_22: „Kein echter Merge oder Netzwerk nötig“). Akzeptabel; falls eine Fixture je nachgeliefert wird, wäre ein verhaltensgetriebener Erfolgsfall der natürliche Ort.

### Übermittelte Ergebnisse (übernommen, nicht erneut ausgeführt, wie angeordnet)

- `verify.sh full` → Exit 0, 2976 Tests, 81/85 Module, 4 Basismodule, Engine `BASELINE-OK`.
- `tests.browser.test_work_ui` → 111 Tests, test_22/test_23 grün, 10 vorbestehende Ap11Priority-Fehler (GH-115/GH-160).
- `tests.browser.test_project_ui` + `tests.browser.test_tickets_ui` → 16 vorbestehende Fehler (GH-128), reproduziert am Startcommit.
- `verify.sh quick` → Exit 0.

Alle Kriterien sind durch Implementierung plus supplied bzw. bestehende Prüfnachweise abgedeckt; keine Critical-, High- oder Medium-Funde bleiben offen.

Verdict: PASS
