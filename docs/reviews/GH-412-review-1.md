# Review report GH-412

**Worktree:** `/home/nutzer/vibe-workspace/_logs/worktrees/vibe-GH-412-enm0hbfo` (branch `feature/m0p/gh-412`)
**Change set:** 14 modified files + `docs/features/GH-412.md`
**Method:** read-only static review; the worktree was compared against the baseline copy `<worktree>-baseline` (start state) file by file. No shell tool is available in this review session, so I could not run git, unittest or verify.sh, and I changed nothing.

## 1. Core behavior

- **Session-limit messages** (`src/vibe/vibe_web.py:1407-1462`): the language is resolved once via `vibe_packages.ui_language(None)`; success (global/project), invalid-limit and unknown-action texts are returned in the UI language. The German branch keeps the previous wording (`src/vibe/vibe_web.py:1437,1455-1456`), so the German UI is unchanged. Default English matches `vibe_ui_config.DEFAULT_LANGUAGE` (`src/vibe/vibe_ui_config.py:40-41`). The registry's own `ValueError` texts remain German, but the web-side pre-check covers the invalid-limit case before the registry is called.
- **Teams / ticket team** (`src/vibe/vibe_web.py:2789-2837`, `3037-3070`): create/save/delete and the unknown-action branch are localized; the baseline `else` branch returned German unconditionally (`-baseline` line 2802), which matches the reported G1 fix. `_post_ticket` localizes only the success message; the broad `except` (3043-3070) pre-exists.
- **`vibe_agent_missing`** (`src/vibe/vibe_web.py:3574-3584`): detection still happens on the untouched CLI message via `vibe_cli.is_vibe_agent_missing_message`, the stable `error.code` is kept, and only the web-facing text is replaced for `en`. The CLI prefix (`src/vibe/vibe_cli.py:654-668` is unchanged; the German branch keeps the original message.
- **Installer** (`scripts/setup-vibe.py:2894-2903`): the write is after the dry-run return (`2786`), after `install_program_files` (`2858`), and before the dashboard start (`2997`), so a started dashboard sees the language. `vibe_ui_config.load/save` preserve all known fields (language, currency, usd_rate, ui_port, ui_bind, allowlist, password_hash - `src/vibe/vibe_ui_config.py:144-174`). Config errors only produce a warning (`scripts/setup-vibe.py:2902-2903`).
- **Toasts/bell** (`bin/web/nova-core-base.js:207-272`, `bin/web/nova-core-shell.js:534-539`): boxed `tr()` strings keep `key`/`vars` through storage and are re-translated on render; entries without a key keep `entry.text` (legacy behavior). `vars` are interpolated by `t()` (`bin/web/i18n-core.js:31-40`).
- **Continue button** (`bin/web/nova-output.js:452-467`, `797-800`): the title is a marked attribute in the no-session branch and the stale attribute mark is deleted in the has-session branch; the `vibe:langchange` listener re-runs `syncControls()`. The listener is removed in `nvOutCleanup` (`bin/web/nova-output.js:158-161`).
- **German dictionary**: `i18n-de-1.js`/`i18n-de-2.js` now have 1177 entry lines in total - exactly the same count as `i18n-en-1.js`+`i18n-en-2.js`, and exactly 100 more than the baseline (1077). The file structure is regular (every entry line ends with `,` except the final entry; no stray lines). Spot checks (`Angeheftet`, `Erledigte anzeigen`, `Nur geänderte Felder werden gespeichert.`, `Änderungen speichern`, `Projektzuordnungen`) show correct German identity entries, and no duplicate occurrences for those keys.

## 2. Tests

- Existing tests were not weakened: `test_run_control.py` keeps all baseline assertions and adds language pinning around them (compare `-baseline:4528-4553` with worktree `4541-4561`); `test_i18n_coverage.py`, `test_ui_language_consistency.py` and `test_setup_vibe.py` only gain new tests/bullets (the pre-existing classes and assertions are unchanged).
- The new tests are behavior-oriented where possible: `_assert_backend_and_bt_clean` (`tests/unit/test_ui_language_consistency.py:2120-2133`) requires non-empty text, no foreign-language markers, `bt()` pass-through and a real `en != de` difference; the `vibe_agent_missing` test (`tests/unit/test_run_control.py:4563-4605`) checks code stability, message equality with `error.message`, both languages and the detector.
- The JS-side tests (`PersistedNotificationLanguageTest` at 2221, `ContinueButtonRetranslationTest` at 2348) are source simulations, not browser executions - this is explicitly documented (`docs/features/GH-412.md:107-108`). They are meaningful structural guards (baseline has no `__i18n` in `toast`, no key field in `readNotifications`, no bell `tr()`, no title marking/listener) but cannot prove runtime DOM behavior.

## 3. Documentation and manifest

- `docs/features/GH-412.md` matches the actual diff in all substantive claims I checked (backend spots, setup order, frontend spots, tests).
- `docs/import-manifest.json` has exactly 141 `"path"` records, and all seven changed program files have updated byte counts and hashes compared with the baseline manifest (e.g. `i18n-de-1.js` 31814→31880, `i18n-de-2.js` 39393→47071, `vibe_web.py` 201922→203689, `setup-vibe.py` 127880→128429). The `aenderungen` entry lists all 15 changed files and its `grund` describes exactly the observed changes. I could not recompute the SHA-256 values in this session.

## 4. Non-blocking suggestions

1. `docs/features/README.md:171` - GH-412 is indexed under *Security, permissions, and sandbox* (section at line 155), although it is a UI-language change; the related `AP21.md` sits under *Dashboard UI shell* (line 224).
2. `scripts/setup-vibe.py:424,668` - `help_lang` still says "Ausgabesprache"/"output language"; after this change `--lang` also configures the dashboard language.
3. `scripts/setup-vibe.py:2894-2903` - a persisted default `en` is indistinguishable from a user choice, so a later `--lang de` is ignored. That is the documented decision (`docs/features/GH-412.md:71-76`), but the consequence for re-runs could be stated explicitly.
4. `bin/web/nova-core-base.js:259-264` - only boxed `tr()` results carry a key; plain backend text passed through `bt()` in German mode is stored without a key and is therefore not re-translated. `docs/features/GH-412.md:50-52` describes the persisted-notification behavior slightly more broadly than the implementation.
5. `src/vibe/vibe_web.py:3056` - language resolution happens inside the broad `except Exception` of `_post_ticket`; an unexpected `ui.json` error would be reported as a failed ticket update even though `ticket_update` already succeeded.
6. Verification evidence - `tests/unit/test_install_lifecycle.py`, which exercises the installer's write paths and could observe the new `ui.json`, is not part of the documented runs (`docs/features/GH-412.md:91-99`). `verify.sh quick` is static only (`scripts/verify_engine.py:673-690`), so this is a real coverage gap, even if my static reading of the lifecycle tests found no assertion that the new file would break.

## 5. Limitations of this review

- No test execution was possible here (no shell tool); the reported green runs in `docs/features/GH-412.md` were not reproduced.
- Manifest sizes/hashes were compared against the baseline manifest, not recomputed.

None of the suggestions above is a demonstrated correctness blocker in the reviewed behavior.

Verdict: PASS
