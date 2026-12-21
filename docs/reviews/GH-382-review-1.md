# Review GH-382 – Round 1

- Ticket: GH-382 „Hinweis bei ungeprüfter OpenCode-Version“
- Worktree: `vibe-GH-382-xzc364ew`, Branch `feature/m0p/gh-382`
- Startcommit: `469b114`
- Reviewer: unabhängiger Reviewer (read-only)
- Vom Orchestrator autorisierter Check: `bash scripts/verify.sh quick` → Exit 0, grün (137 Manifest-Dateien OK, Syntax OK, keine Geheimnisse); Baseline-Nachweis und Akzeptanz-Tests durch den Tester (siehe unten)

## Bericht (wortwörtlich)

**Geprüfter Umfang**

Ich habe den aktuellen Worktree gelesen: `src/vibe/vibe_setup_opencode.py` vollständig, die relevanten Stellen in `bin/web/nova-setup.js` (Statuswerte, Statusleiste, F-Zusammenfassung, I18N-Blöcke), die neuen Unit- und Browser-Cases, `docs/features/GH-382.md`, `docs/compatibility.md`, `docs/handbuch.md:25`, `docs/import-manifest.json` sowie die Umfeldstellen (CSS-Zustände, F-State, Weiter-Knopf, Doctor-Zeile). Einschränkung: In dieser Umgebung gibt es keine Shell/Git – ich konnte daher keinen Diff gegen `469b114` erzeugen und die Manifest-Hashes/Bytezahlen nicht selbst nachrechnen; der laut Auftrag ausgeführte `verify.sh quick` (Exit 0, 137 Manifest-Dateien OK) wird als gelieferter Nachweis gewertet.

**Befundliste**

| # | Datei:Zeile | Schwere | Befund |
|---|---|---|---|
| 1 | `bin/web/nova-setup.js:2307-2317` | Niedrig | Die Bereit-Zusammenfassung in Zustand F nutzt `status.installed.value`; dadurch erscheint der neue Hinweis zusätzlich außerhalb der Statusleiste mitten im Satz („Bereit: OpenCode 2.6.0 · ungeprüfte Version (geprüft: 2.1.4) mit …“). Kein Fehlverhalten, aber doppelte Anzeige und sprachlich holprig; für die Zusammenfassung wäre die reine Version besser. |
| 2 | `src/vibe/vibe_setup_opencode.py:868-869` mit `bin/web/nova-setup.js:1518-1520` | Niedrig | `version_tested` wird vom UI nicht verwendet (dort wird aus `tested_version` erneut verglichen), sondern nur von Unit-Tests. Zwei Wahrheitsquellen; entweder die UI auf das Feld stützen oder das Feld streichen. |
| 3 | `tests/browser/test_setup_ui.py:1230-1232` | Niedrig | Der positive Fall prüft den Hinweis nur im gesamten Paneltext. Da derselbe Wert auch in der Bereit-Zusammenfassung landet, würde der Test nicht bemerken, wenn der Hinweis aus der Statusleiste verschwindet. Besser direkt `[data-nv-opencode-status-item='installed'] .nv-opencode-status-value` prüfen (die Akzeptanz nennt ausdrücklich die Statusleiste). |
| 4 | `tests/browser/test_setup_ui.py:61` mit `:43` | Trivial | Der Versions-Fallback des Bash-Fakes ist als Literal `2.1.4` hinterlegt, getrennt von `FAKE_VERSION`; eine künftige Änderung der Konstante erreicht die Attrappe nicht. |
| 5 | `tests/browser/test_setup_screenshot.py:63` | Niedrig | Bleibt bei `9.8.7`. Ein Lauf dieses Tests erzeugt die GH-296-Screenshots jetzt mit Warnhinweis und ändert damit verfolgte PNGs außerhalb dieses Pakets. Entweder Fixture anpassen oder Screenshots bewusst aktualisieren. |
| 6 | `docs/compatibility.md:31` | Trivial | Grammatik: „bei gleicher oder nicht lesbare Version“ → „nicht lesbarer Version“. |
| 7 | `docs/import-manifest.json:15` | Trivial | „ungepuelter“ statt „ungeprüfter“; außerdem „bei abweichender lesbare Version“ → „lesbarer“. |

**Akzeptanz**

- **Abweichende Version ≠ 2.1.4:** erfüllt. Payload liefert `tested_version`/`version_tested` (`vibe_setup_opencode.py:867-869`), das UI setzt den Installiert-Punkt auf `warn` und hängt „ungeprüfte Version (geprüft: 2.1.4)“ an (`nova-setup.js:1519-1538`); belegt durch `test_setup_opencode.py:406-424` und `test_setup_ui.py:1202-1242`.
- **Gleiche Version:** erfüllt, kein Hinweis und Punkt `ok` (`test_setup_opencode.py:426-444`, `test_setup_ui.py:1244-1277`).
- **Unbekannte/leere Version:** erfüllt, keine Ableitung eines Hinweises (`nova-setup.js:1519` verlangt eine nichtleere Version; `test_setup_opencode.py:446-464`, `test_setup_ui.py:1279-1308`).
- **Schritt bleibt nutzbar / kein neues Verhalten:** bestätigt. Zustandsbuchstaben-Logik (`vibe_setup_opencode.py:837-852`) ist unverändert, der `warn`-Zustand steuert nur die Anzeige, der Weiter-Knopf bleibt aktiv; der Test navigiert erfolgreich zum nächsten Schritt. Der Doctor-Systemcheck bleibt bewusst unverändert und ist in `docs/features/GH-382.md:46-52` als Grenze dokumentiert.
- **Doku/Konsistenz:** `docs/handbuch.md:25` passt zur Konstante; `docs/compatibility.md:27-32` beschreibt die Ausnahme korrekt; `docs/features/GH-382.md` ist proportional und belegt.
- **Manifest:** Arbeitspaket-Eintrag vorhanden und nennt alle sieben geänderten Dateien; die zwei geänderten Programmdateien sind mit Bytes/SHA-256 im `files`-Abschnitt geführt. Die Werte selbst konnte ich hier nicht unabhängig nachrechnen; der ausgeführte Quick-Check meldet laut Auftrag 137 Dateien OK.

Verdict: PASS
