# B15 — Test-Agent-Bericht (Rot- und Grünphase)

Datum: 2026-12-17. Worktree/Branch: `vibe-B15-m27a_lk3` / `feature/m0p/b15`.
Umfang: nur Tests + dieser Bericht; kein Produktionscode geändert, kein Commit.

## Neue Testfälle

Datei: `tests/browser/test_verify_scripts_ui.py` (Klasse
`VerifyScriptsUiTest`, Fixture-Projekt ohne VERIFY_PACKAGE/VERIFY_FULL, also
Warnhinweis sichtbar). Fachliche Auslegung des Koordinators: Nach dem Klick
muss der Verifikationsbereich oben im Viewport sichtbar sein und das
Editor-Panel mit dem ersten „Bearbeiten“-Knopf (Quick check / VERIFY_QUICK)
geöffnet sein.

| Testfall | Ausgangslage / Aktion | Erwartung (beobachtbares Verhalten) |
|---|---|---|
| `test_verify_goto_from_overview_scrolls_to_verification_and_opens_quick_editor` | Überblick-Tab, Seite auf `scrollY = 0` gesetzt und geprüft, kein Editor offen; Klick auf `[data-nv-ppanel='overview'] [data-nv-action='verify-goto']` („Prüfbefehle einrichten“) | `section[data-nv-ppanel='settings']` sichtbar; `[data-nv-psection='verification']` sichtbar, `top` in [-50, 150) px und `window.scrollY > 0`; `aside[data-nv-editview]` mit `[data-nv-verify-editor]` sichtbar offen und mit VERIFY_QUICK beschriftet; `assert_clean_page()` |
| `test_verify_goto_in_settings_scrolls_to_verification_and_opens_quick_editor` | Einstellungen-Tab geöffnet, Warnhinweis sichtbar, Seite auf `scrollY = 0` gesetzt und geprüft, kein Editor offen; Klick auf `[data-nv-verify-alert] [data-nv-action='verify-goto']` („Zu den Prüfbefehlen“) | Verifikationsbereich wie oben oben im Viewport sichtbar und gescrollt; Editor-Panel für VERIFY_QUICK sichtbar offen (Wait auf Sichtbarkeit); `assert_clean_page()` |

Gemeinsame Prüfung in `_assert_verify_goto_opened_quick_editor()` (pollt bis
zu 10 s, damit auch eine asynchrone Tab-Navigation plus Scrollen plus
Panel-Öffnung im grünen Lauf nicht flackern kann):

- Editor: `aside[data-nv-editview] [data-nv-verify-editor]` ist sichtbar;
  das Aside enthält „VERIFY_QUICK“ (unterscheidet den Quick-Editor von
  Paket-/Vollprüfung, ohne auf interne Titeltexte zu bestehen).
- Scroll: `getBoundingClientRect().top` des Verifikationsbereichs liegt in
  [-50, 150) px und `window.scrollY > 0`. Die Untergrenze -50 erlaubt den
  kleinen Overshoot unter der Sticky-Kopfleiste bzw. durch den Fokus auf
  den ersten Bearbeiten-Knopf (im Ist-Stand bei -12/-5 px beobachtet, siehe
  unten); die Obergrenze 150 px ist die eigentliche „oben angescrollt“-
  Bedingung und bleibt streng.
- Beide Klicks erfolgen per `evaluate("node => node.click()")`, nachdem die
  Seite auf den Anfang gesetzt wurde: Ein normaler Playwright-Klick würde
  den Knopf erst selbst in die Sichtbarkeit scrollen und damit den
  Scroll-Effekt des Handlers verdecken. Vor dem Klick wird jeweils geprüft,
  dass noch kein `[data-nv-verify-editor]` existiert.

## Rotphase

Befehl (Lauf 1, ganze Datei, unveränderter Produktionsstand):

    mkdir -p /dev/shm/b15tmp
    env -u VIBE_RUNTIME PYTHONDONTWRITEBYTECODE=1 TMPDIR=/dev/shm/b15tmp \
      python3 -m unittest tests.browser.test_verify_scripts_ui -v

Ergebnis Lauf 1: Exit 1, `Ran 5 tests in 34.016s`, `FAILED (failures=2)`.

- Bestehende Tests grün: `test_verification_section_edits_and_clears_the_warning`,
  `test_verify_editor_fields_use_shared_input_style`,
  `test_verify_ai_chat_is_visible_and_clickable_over_the_edit_view` — alle `ok`.
- Neu rot (beide) mit derselben Ursache, Zustand aus der Fehlermeldung:

      test_verify_goto_from_overview_... FAIL
      AssertionError: verify-goto öffnet kein sichtbares Editor-Panel mit
      [data-nv-verify-editor] (Zustand: {'found': True, 'top': -12,
      'bottom': 500.17, 'scrollY': 691, 'viewportHeight': 1000,
      'editorVisible': False})

      test_verify_goto_in_settings_... FAIL
      AssertionError: ... (Zustand: {'found': True, 'top': -4,
      'bottom': 508.17, 'scrollY': 683, 'viewportHeight': 1000,
      'editorVisible': False})

Anpassung nach Lauf 1 (dokumentiert, keine Abschwächung der Sache):
Die erste Fassung verlangte `top >= 0`. Der Ist-Stand landet reproduzierbar
bei `top = -12` bzw. `-4` px (kleiner Overshoot durch Sticky-Kopfleiste/
Fokus). Diese 12 px sind nicht ticketrelevant — „oben angescrollt“ ist
erfüllt. Die Untergrenze wurde daher auf -50 px gelockert (siehe oben);
Obergrenze 150 px, `scrollY > 0` und die Editor-Bedingung blieben unverändert.

Befehl (Lauf 2, nur die beiden neuen Tests nach dieser Anpassung):

    env -u VIBE_RUNTIME PYTHONDONTWRITEBYTECODE=1 TMPDIR=/dev/shm/b15tmp \
      python3 -m unittest \
      tests.browser.test_verify_scripts_ui.VerifyScriptsUiTest.test_verify_goto_from_overview_scrolls_to_verification_and_opens_quick_editor \
      tests.browser.test_verify_scripts_ui.VerifyScriptsUiTest.test_verify_goto_in_settings_scrolls_to_verification_and_opens_quick_editor -v

Ergebnis Lauf 2: Exit 1, `Ran 2 tests in 26.352s`, `FAILED (failures=2)` —
unverändert nur am fehlenden Editor-Panel:
Überblick `{'top': -12, 'scrollY': 691, 'editorVisible': False}`,
Einstellungen `{'top': -5, 'scrollY': 684, 'editorVisible': False}`.

## Interpretation des Ist-Zustands

- Der Scroll-Anteil funktioniert im Ist-Stand bereits: Aus `scrollY = 0`
  heraus landet der Verifikationsbereich bei beiden Knöpfen mit
  `scrollY ≈ 685–691` und `top ≈ -12…-5` px oben im Viewport. Die neuen
  Tests sichern diesen Anteil gegen Rückschritte ab (Obergrenze 150 px).
- Der fehlende Teil ist das Panel: Der Klick öffnet kein
  `aside[data-nv-editview]` mit `[data-nv-verify-editor]` — genau der
  beobachtete Defekt („kein Panel“) aus fachlicher Sicht des Koordinators.
  Beide neuen Tests schlagen ausschließlich daran fehl (erste Assertion in
  `_assert_verify_goto_opened_quick_editor()`), wie die Zustandsausgaben
  oben belegen. Kein JS-Fehler wurde dabei erzeugt (sonst wäre die
  Geometrie-/Panel-Messung nicht stabil gewesen; `assert_clean_page()` wird
  im grünen Lauf zusätzlich geprüft).

## Grenzen / nächste Schritte

- Kein Grünlauf möglich (Tester ändert keinen Produktionscode). Der Coder
  muss nach der Umsetzung beide neuen Tests grün fahren und die bestehenden
  drei Fälle der Datei mitlaufen lassen; ein Full-Run erfolgt nur auf
  Anweisung des Orchestrators.
- Fehler-Toasts werden über `assert_clean_page()` (keine JS-Fehler) wie in
  den Bestandstests abgesichert; ein eigener Toast-Selektor wird nicht
  behauptet.
- Die Scroll-Geometrie gilt für den Fixture-Viewport (1400×1000); andere
  Viewports sind nicht Teil dieser Abnahme.

## Grünphase

Datum: 2026-12-17. Der Coder hat `nvpVerifyGoto` in
`bin/web/nova-project-verify.js` umgesetzt; der Koordinator hat
`docs/features/B15.md`, `docs/features/current/verification.md`,
`docs/handbuch.md`, `docs/features/README.md` und
`docs/import-manifest.json` aktualisiert. Der Tester hat in dieser Phase
keinen Produktionscode und keine Testlogik geändert, nur die folgenden
Befehle ausgeführt und diesen Abschnitt ergänzt.

### 1. `bash scripts/verify.sh quick`

Ergebnis: Exit 0.

    OK: 137 Dateien stimmen mit docs/import-manifest.json überein.
    OK: 231 Python-, 8 Bash- und 13 JSON-Datei(en) syntaktisch geprüft.
    OK: keine Geheimnisse erkannt.
    OK: Prüfung 'quick' erfolgreich. (Exit 0)

### 2. Browser-Tests Verifikationsbereich

Befehl:

    env -u VIBE_RUNTIME PYTHONDONTWRITEBYTECODE=1 TMPDIR=/dev/shm/b15tmp \
      python3 -m unittest tests.browser.test_verify_scripts_ui -v

Ergebnis: Exit 0, `Ran 5 tests in 10.182s`, `OK`. Alle drei Bestandstests
sowie beide neuen B15-Fälle grün, darunter
`test_verify_goto_from_overview_scrolls_to_verification_and_opens_quick_editor`
und `test_verify_goto_in_settings_scrolls_to_verification_and_opens_quick_editor`
— jeweils `ok`. Die in der Rotphase gemessenen Scroll-Werte werden im
grünen Lauf durch das jetzt geöffnete Editor-Panel ergänzt (Panel sichtbar,
VERIFY_QUICK im Aside, `assert_clean_page()` ohne JS-Fehler).

### 3. Settings-Reihenfolge / Projektansicht (kleine Auswahl)

Befehl:

    env -u VIBE_RUNTIME PYTHONDONTWRITEBYTECODE=1 TMPDIR=/dev/shm/b15tmp \
      python3 -m unittest \
      tests.browser.test_project_ui.SettingsTest.test_settings_section_order \
      tests.browser.test_project_ui.ProjectTabsTest.test_tabs_switch_panels_and_expose_aria -v

Ergebnis: Exit 0, `Ran 2 tests in 6.856s`, `OK`.

- `SettingsTest.test_settings_section_order` — `ok`: vertragliche
  Reihenfolge `agentsfile, basics, verification, sandbox, team, github,
  writeaccess, session-limit` unverändert erfüllt.
- `ProjectTabsTest.test_tabs_switch_panels_and_expose_aria` — `ok`
  (ergänzend gewählt, da `verify-goto` den Settings-Tab anspringt):
  Tabwechsel und ARIA-Auszeichnung unverändert.

### 4. `bash scripts/verify.sh full` (ohne Flags)

Ergebnis: Exit 6 — Abbruch vor dem Testlauf, kein BASELINE-OK und keine
FAIL/ERROR-Modulliste, weil gar keine Tests ausgeführt wurden:

    === vibe-Prüfung: full ===
    FEHLT: VERIFY_TESTS fehlt in <worktree>/.vibe/project.env. Ohne Teststruktur ist der Testnachweis unvollständig.
    HINWEIS: VERIFY_FULL wird von der Prüfung nicht gelesen und nur vom Läufer verbatim als verify.sh-Wrapper ausgeführt.
    EXIT:6

Einordnung: Exit 6 bedeutet „Testnachweis fehlt/unvollständig“
(`scripts/verify_engine.py`: `EXIT_TESTS = 6`; `run_full` scheitert in
`require_test_structure(..., "VERIFY_TESTS", ...)` vor dem Test-Runner).
Die lokale `.vibe/project.env` dieses Worktrees enthält VERIFY_QUICK /
VERIFY_PACKAGE / VERIFY_FULL, aber kein VERIFY_TESTS. Das ist eine
fehlende Umgebungskonfiguration des Worktrees und **kein B15-bezogener
Testfehler**: Es liefen weder die neuen noch bestehende Tests in diesem
Lauf, es gibt keine FAIL/ERROR-Signaturen und keine Baseline-Abweichung
einzuordnen. Weder Baseline noch Checks wurden geändert oder
abgeschwächt; ein zweiter Full-Lauf wurde nicht ausgeführt. Der
Full-Nachweis muss in einer Umgebung mit vollständiger
`.vibe/project.env` (inkl. VERIFY_TESTS) durch den Orchestrator/Läufer
nachgeholt werden.

### 4a. Nachtrag: Full mit dokumentierten CLI-Overrides

Datum: 2026-12-18 (vom Orchestrator angeordneter Nachlauf zu Abschnitt 4).

Begründung der Flags: `docs/features/GH-357.md` (Verification) und
`docs/features/GH-360.md` (Verification) dokumentieren für genau diese
Worktree-Situation denselben Aufruf. Die runner-eigene, read-only
`.vibe/project.env` dieses Worktrees enthält weder `VERIFY_TESTS` noch
`VERIFY_ENV`, sodass der flaglose `full`-Lauf mit Exit 6 vor den Tests
abbricht (Abschnitt 4). `--tests tests/unit` liefert die fehlende
Teststruktur und `--env head_of_vibe` das bekannte Umgebungs-Label, gegen
dessen Sektion in `tests/verify-baseline.json` verglichen wird. Die Flags
ändern keine Schwellen, Gates oder Baselines; es wurde keine Baseline
geändert und kein Check abgeschwächt.

Befehl:

    bash scripts/verify.sh full --tests tests/unit --env head_of_vibe

Ergebnis: **Exit 7** (kein `BASELINE-OK` in diesem Lauf):

    Gesamt: 4068 Tests, 121/123 Module bestanden, 2 fehlgeschlagen
    Fehlgeschlagene Module: tests.unit.test_bazzite_starter, tests.unit.test_release
    FEHLT: Prüfung 'full' ergab neue Regressionen gegenüber der Baseline. (Exit 7)
    Neue Regression: tests.unit.test_release (AssertionError, sha256:bf18b63cde867591ec840bb891ec703b249e0bbed5998f6b5e653044057512ad).
    Bekannt rot: tests.unit.test_bazzite_starter.
    VERIFY_RESULT: mode=full tests=4068 failed_modules=2

Einordnung der beiden Fehlmodule:

- `tests.unit.test_bazzite_starter` — **vorbestehend / baseline-bekannt**
  („Bekannt rot“ gegen die `head_of_vibe`-Baseline; 6 Errors mit
  `xdg-open wurde nicht gefunden` in dieser Umgebung). Dasselbe Modul ist
  in GH-357/GH-360 als bekannter Baseline-Fall dokumentiert. Nicht
  B15-bezogen.
- `tests.unit.test_release` — **neue Regression, aber durch diesen
  Testbericht verursacht, nicht durch B15-Produktionscode oder
  Testlogik**: `test_repository_content_has_no_personal_home_paths_or_secrets`
  fand in der damaligen Fassung dieses Berichts (Abschnitt 4) den
  wörtlich zitierten absoluten Worktree-Pfad als „absoluter Home-Pfad
  eines Benutzers“. Diese lokalisierte Doku-Ursache wurde nach dem
  Full-Lauf im Bericht behoben (Pfad durch `<worktree>/.vibe/project.env`
  ersetzt; keine Baseline-/Check-Änderung). Fokussierte Nachprüfung
  grün: `python3 -m unittest tests.unit.test_release.ReleaseBuildTest.test_repository_content_has_no_personal_home_paths_or_secrets -v`
  → `Ran 1 test in 2.972s`, `OK`, Exit 0.

Der formale Full-Lauf bleibt damit wie ausgeführt mit **Exit 7**
dokumentiert; ein erneuter Full-Lauf nach der Berichtskorrektur wurde
nicht ausgeführt und ein `BASELINE-OK` wird für diesen Stand nicht
behauptet. Ob ein erneuter Overrides-Lauf angeordnet wird, entscheidet
der Orchestrator.

### Fazit Grünphase

- Akzeptanz (Browser): beide neuen `verify-goto`-Fälle grün — der Bereich
  ist nach dem Klick oben im Viewport sichtbar und das Quick-Editor-Panel
  ist geöffnet.
- `verify.sh quick`: grün (Manifest, Syntax, Secrets).
- Settings-Vertragstest und Tab-Switch-Regressionstest: grün.
- `verify.sh full` ohne Flags: Exit 6 wegen fehlendem VERIFY_TESTS in der
  Worktree-Umgebung (vorbestehend/umgebungsbedingt, nicht B15).
- `verify.sh full --tests tests/unit --env head_of_vibe` (dokumentierte
  Overrides, GH-357/GH-360): `VERIFY_RESULT: mode=full tests=4068
  failed_modules=2`, Exit 7 — `test_bazzite_starter` baseline-bekannt
  rot (vorbestehend), `test_release` neue Regression allein durch einen
  absoluten Pfad in diesem Bericht; Ursache im Bericht behoben und
  fokussiert grün nachverifiziert, Full-Lauf danach nicht wiederholt.
