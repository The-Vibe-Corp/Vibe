# Unabhängiges Review — GH-373, Runde 2

## Scope

- Ticket, Projektregeln (Root-`AGENTS.md`, Worktree-`AGENTS.md`, `docs/AGENTS.md`, `platform_instructions.md`) und Review-1 gelesen.
- Vollständige Änderungsmenge geprüft: Commit `4a059e6` (15 Dateien laut `git show --stat`), Merge `50bb32d` (`origin/dev` = `14ba83c` in den Branch gemergt; Merge-Basis `469b114`) sowie der uncommittete Refactor-Diff gegen `50bb32d`.
- `git status --short`: nur `docs/import-manifest.json` und `src/vibe/vibe_setup_opencode.py` modifiziert; keine unversionierten Dateien; keine Konfliktmarker (`<<<<<<<`/`=======`/`>>>>>>>`) in `.py/.css/.js/.json/.md` vorhanden.
- Schwerpunkt wie gefordert: (A) Merge-Auflösung, (B) Verhaltensneutralität der drei Refactors. Runde-1-Findings nur insoweit neu geprüft, als die Minors 6/7/8 und die known-issues-Doku betroffen sind.

## Funde

### Blocker / Major / Medium

Keine.

### Minor

Keine. (Die beiden theoretischen Differenzen und die Doku-Präzision sind unten als Nit aufgeführt.)

### Nit (optional, nicht blockierend)

1. **`src/vibe/vibe_setup_opencode.py:486-508` — latenter Fußangel im new Helper.** `_write_key_check_pending_for_selected` löst bei *teilweise* gefüllten Argumenten (`name` xor `provider`) einen Vault-Lookup aus und überschreibt die übergebenen Werte. Beide aktuellen Aufrufer sind sauber (`add_key` :1197 übergibt beide Werte, `select_key` :1235 übergibt keine), daher nicht erreichbar. Optional: Parameter als Paar validieren oder nur den Fall „beide leer" zulassen.
2. **`src/vibe/vibe_setup_opencode.py:1352-1362` / `:1371` — hypothetische Abweichung bei fehlerhaftem `run_command`-Rückgabewert.** Vor dem Refactor wurde ein nicht in zwei Werte entpackbarer Rückgabewert im `try` von `_action_test_request` als `(1, str(error))` abgefangen; jetzt entpackt der Aufrufer außerhalb des Helper-`try`, sodass ein solcher `ValueError` durchgienge. Mit dem dokumentierten Vertrag (`vibe_opencode.run_command` gibt stets 2-Tupel zurück; alle Test-Fakes ebenfalls — `vibe_opencode.py:180-219`, `tests/unit/test_setup_opencode.py:234`) nicht erreichbar; `check_key` normalisiert explizit und bleibt identisch.
3. **`docs/known-issues.md:145-151` — veraltete Zeilennummern nach dem Refactor.** Die Aussagen des Abschnitts „GH-373 key check: residual review findings" stimmen inhaltlich weiterhin, aber die Referenzen auf `vibe_setup_opencode.py:1417-1458`, `:1417-1441` und `:1454-1458` (sync/run/reset, Sync-Fehler, Reset-Fehler) zeigen jetzt auf ~`:1452-1481`. Die übrigen Referenzen (`:451-472`, `:728-733`, `:1292-1322`) sind unverändert (der erste Diff-Hunk beginnt bei 483). Optional auf Symbolsuche umstellen oder Zahlen nachziehen.

## Bewertung der Akzeptanzkriterien

| Kriterium | Status | Evidenz |
|---|---|---|
| AC1 — abgelehnter Schlüssel ergibt kein „Connected" | **PASS** | Gating in `_access_view`/Guides unverändert; durch Refactor nicht berührt. Fokussiert `KeyCheckGatingTest` (6), `KeyCheckActionTest` (9) grün; UI-Fall `KeyCheckAfterSaveUITest` grün. |
| AC2 — Offline zeigt „nicht geprüft" | **PASS** | `_normalize_sync_result` (`:1413-1419`) logisch identisch zum ursprünglichen Inline-Block; Sync-Fehlerpfad `:1452-1468` unverändert. `unchecked`-Zuordnung und UI-Anzeige unverändert; `PendingInvalidationTest` (2) grün. |
| AC3 — gültiger Schlüssel wird „Connected" | **PASS** | `ok`-Zuordnung unverändert; `_run_opencode_probe` reprodudziert argv und `(1, str(error))`-Fehlerpfad; `finally`-Sync-Reset (`:1477-1481`) unverändert. API-/Browserfälle für gültigen Schlüssel grün. |

Die Akzeptanzkriterien werden durch die gelieferten fokussierten Läufe (17 + 7 Tests) getragen; das Refactor ändert keine der drei Pfade.

## Evidenz

**Eigene Prüfungen (read-only, Git):**

- **A — Merge:** `git diff 4a059e6 50bb32d -- bin/web/nova.css src/vibe/vibe_web.py` enthält ausschließlich die dev-Seite: `.nv-dialog`-Block in `nova.css` und `sandbox_not_startable`-Block in `vibe_web.py:3373-3375`. `git diff 469b114 14ba83c` für beide Dateien ist byte-identisch zu diesen Hunks → dev-Inhalt exakt übernommen. Da der Merge-Diff gegenüber `4a059e6` nur **Additionen** enthält, sind alle GH-373-Hunks erhalten: `key_check`-Ableitung in `vibe_web.py:2331-2359`, `.nv-opencode-key-check*`-Regeln in `nova.css:2858-2874`. Beide Dateien im Working Tree sauber gegenüber `50bb32d`. Keine Konfliktmarker.
- **B — Refactor, Pfad für Pfad:**
  - `_write_key_check_pending_for_selected`: `add_key` (`provider` in `:1147` bereinigt und `:1164-1169` validiert, `name` aus `:1181-1185`) liefert stets nichtleere Strings → Helper überspringt Lookup, schreibt `_write_key_check_pending(paths, _text(name), _text(provider))`; `_text` ist auf Strings ein No-op und `_key_check_record` (`:440-449`) wendet `_text` ohnehin intern an. Identisch zum Originalaufruf. `select_key` (`:1235`) ohne Argumente führt exakt den ursprünglichen `vault_selected` → `vibe_keys.selected_entry`-Fallback aus (`:491-508`); der Schreibvorgang liegt jetzt außerhalb des `isinstance`-Blocks, aber `name`/`provider` bleiben bei keinem Treffer `""`, also kein Schreib — äquivalent.
  - `_run_opencode_probe` (`:1352-1362`): `test_request` (`:1371`) baut argv über `_run_argv(model)` und ruft `_call(run_command, argv, TEST_TIMEOUT)`; Exception → `(1, str(error))` wie zuvor. `check_key` (`:1470-1476`) kombiniert Helper-Rückgabe mit der unveränderten expliziten Tupel-Normalisierung; `finally`-Reset `:1477-1481` und Fehlerpfad `(1, str(error))` unverändert. `_classify_test` bleibt außerhalb der try/except-Abfangung wie im Original.
  - `_normalize_sync_result` (`:1413-1419`): identische Logik zum ursprünglichen Inline-Block (`bool(sync_result[0]) if sync_result else False`, `_text(...[1])` bei `len>1`).
- **Manifest:** Eintrag im `files`-Abschnitt `:3798-3802` (`bytes: 56134`, `sha256: 2886d61e…3c4c4`). `scripts/check-import-manifest.py:120-130` verifiziert sowohl `stat().st_size` als auch `sha256_file()` gegen den Eintrag mit Exit 1 bei Abweichung. Beide GH-373- und dev-Arbeitspaketeintraege (GH-369/370/371/373) sind nach dem Merge erhalten.
- **Runde-1-Minors 6/7/8 behoben:** `docs/features/current/ui-shell.md:89-92` qualifiziert „nur bei `ok`" jetzt mit „ohne passenden Datensatz … unverändert"; `docs/features/GH-373.md:90` verlinkt `current/ui-shell.md` (statt `../current/ui-shell.md`); beide Docs listen `pending` (`GH-373.md:27-32`, `ui-shell.md:88-89`). Auch Minor 13 (Verifikationsstand) ist mit `GH-373.md:67-81` nachgezogen.

**Gelieferte Prüfergebnisse (nicht selbst ausgeführt):**

- `bash scripts/verify.sh quick` ohne Flags: Exit 0 (`137 Dateien … überein`, `231/8/13` Syntax, keine Geheimnisse). Damit ist der Manifest-Eintrag für `vibe_setup_opencode.py` über den konfigurierten Gate verifiziert.
- `python3 -m unittest tests.unit.test_setup_opencode tests.unit.test_setup_opencode_api tests.unit.test_guides`: 156 Tests OK; fokussierte Akzeptanzklassen 17 Tests OK; fokussierte Browserfälle 7 Tests OK.
- Browser-Vollmodule `test_setup_ui`/`test_guides_ui`: 58 Tests, 9 Failures/3 Errors, **kein** GH-373-KeyCheck-Fall darunter; Signaturen (`RemoteDisconnected`, DOM-detached, Platzhalter-`opencode` vs. `opencode v2.6.5`) umgebungsbedingt; in Runde 1 per Baseline-Gegenlauf als präexistent mit identischer Signatur belegt. Der Refactor ist Python-only und verhaltensneutral; die GH-373-Browserfälle sind im Endstand grün. **Bewertung:** berührt den GH-373-Nachweis nicht; als umgebungsbedingte, nicht belegte Vorbedingung einzuordnen, kein Blocker. In Runde 2 wurde kein Baseline-Gegenlauf gefahren — einschlägige Limitation, aber ohne Auswirkung auf die akzeptanzrelevanten Fälle.

## Verifikationsgrenzen

- Kein shellsseitiges Nachrechnen von `wc`/`sha256sum`/`stat`/`python3` möglich (Shell auf Git-Subcommands beschränkt; `echo`, `sha256sum`, `python3`, `git hash-object`, `git branch`, `git merge-base` verweigert). Bytezahl/Hash wurden daher nicht **eigenständig** neu berechnet, sondern über den gelieferten, am Endstand grünen `check-import-manifest.py`-Gate (mechanismusseitig verifiziert) bestätigt. Es liegt keine widersprüchliche Evidenz vor.
- Keine Tests selbst ausgeführt (wie instructed); alle Testresultate stammen vom Tester.

Verdict: PASS
