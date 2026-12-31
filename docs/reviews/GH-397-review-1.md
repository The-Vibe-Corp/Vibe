# Independent Review — GH-397

## Summary

The work package implements `VERIFY_TESTS` as a fourth, mandatory verification
entry across backend, web API, dashboard UI, preflight, tests, and
documentation. All four acceptance criteria are supported by implementation and
verification evidence; the Q1–Q3 janitor corrections are present, and no test
expectation was weakened. No Critical, High, or Medium findings.

**Finding counts:** Critical 0 · High 0 · Medium 0 · Minor 3 (optional
suggestions)

## Acceptance criteria

| Criterion | Status | Implementation location | Verification evidence |
|---|---|---|---|
| UI field reads `VERIFY_TESTS` from `.vibe/project.env`, saves changes there, preserves all other entries | **PASS** | `src/vibe/vibe_verify_scripts.py:22-28,73,195-217,273-290,305-345`; `src/vibe/vibe_web.py:3572-3592`; `bin/web/nova-project-verify.js:13-25,143-220,357-377` | `tests/unit/test_verify_scripts.py:61-103,207-367` (whitespace normalization, CRLF/comments/other keys preserved, invalid values rejected without writing); `tests/unit/test_verify_scripts_api.py:129-196`; `tests/browser/test_verify_scripts_ui.py:17-156` (7 OK supplied) |
| Missing/empty `VERIFY_TESTS` reported in UI and preflight as missing mandatory configuration with direct edit path | **PASS** | `bin/web/nova-project-verify.js:63-109,379-423` (two alert items, `verify-goto-tests` opens tests editor); `src/vibe/vibe_packages.py:925-936,976-993` (DE/EN finding + `#/project/<name>/settings` assist link); `bin/web/nova-core-shell.js:14-16` confirms route | `tests/unit/test_preflight.py:317-418,2829-2898`; `tests/unit/test_ui_language_consistency.py:680-710,1058-1103`; `tests/browser/test_verify_scripts_ui.py:53-143` |
| Project without valid `VERIFY_TESTS` cannot be completed as fully verified | **PASS** | `src/vibe/vibe_verify_scripts.py:263-302` (`tests_check`, `warning = not (package_ok and tests_ok)`); `src/vibe/vibe_packages.py:925-936` (preflight blocks run start); `src/vibe/vibe_services.py:250-263`; `bin/web/nova-project.js:401-409` | `tests/unit/test_verify_scripts.py:208-297`; `tests/preflight` + `test_ui_language_consistency` + `test_i18n_coverage` 106 OK (supplied); browser overview readiness test `tests/browser/test_verify_scripts_ui.py:186-219`; `scripts/verify_engine.py:756-757` unchanged, still exit 6 |
| After setting via UI, `bash scripts/verify.sh full` runs configured tests instead of exit 6 | **PASS** | `bin/web/nova-project-verify.js:194-220` posts to `/api/verify-scripts` → `src/vibe/vibe_web.py:3585-3592` → `vibe_verify_scripts.save_script` writes `VERIFY_TESTS`; `scripts/verify_engine.py` consumes it | `tests/unit/test_verify_scripts_api.py:198-243` asserts exit 6 with `VERIFY_TESTS` before save, then exit 0 with `VERIFY_RESULT: ... tests=1` after saving `"tests"` through the same UI API path |

Design details verified: four-key defaults with empty `tests` suggestion,
key-aware `normalize`/`validate`/`package_check`/`tests_check` sharing
`status()`, `build_prompt` tests-specific rules, `vibe_services` fallback with
`tests`/`tests_ok`, tests editor without shell AI help, pending-guard/goto
fallback fix (Q1–Q3), unchanged shipped templates, unchanged
`scripts/verify_engine.py`, and manifest entry/hashes
(`docs/import-manifest.json:3-48,3743+`).

## Findings

### Required fixes

None.

### Optional suggestions (Minor, non-blocking)

1. **`docs/handbuch.md:355-358`** — The sentence listing the four entries
   followed by "…mehrzeiliger Editor und eine KI-Hilfe" can be read as applying
   AI help to `VERIFY_TESTS`, which intentionally has none
   (`bin/web/nova-project-verify.js:339-349`). Consequence: minor user-facing
   ambiguity. Suggestion: state explicitly that AI help is available only for
   the three command entries.
2. **`bin/web/nova-project.js:399`** — Comment still says "Die fehlende
   Paketprüfung ist von hier aus erreichbar" although the overview warning now
   covers both package command and `VERIFY_TESTS`. Consequence: stale comment
   only. Suggestion: mention both entries.
3. **`bin/web/nova-project-verify.js:209`** — Saving `VERIFY_TESTS` shows the
   toast `Prüfbefehl gespeichert` ("Check command saved"), although the value
   is a test-spec list, not a command. Consequence: slight wording mismatch.
   Suggestion: use an entry-neutral or tests-specific toast when
   `key === 'tests'`.

## Reviewed revision and verification limits

- **Change set:** HEAD `28e6d81e9cafa95945115c8827838c0915ed7ccc`, all package
  changes uncommitted in
  `/home/nutzer/vibe-workspace/_logs/worktrees/vibe-GH-397-tdcsrmix`, compared
  against the adjacent committed scratch baseline
  `vibe-GH-397-tdcsrmix-baseline`. Manifest GH-397 lists 40 changed/new files
  (5 program files, 30 test files, 5 docs incl. new `docs/features/GH-397.md`
  and `docs/import-manifest.json`); reviewed core diffs, test changes/fixtures,
  docs, and manifest structure.
- **Verification evidence:** Supplied observed runs — `verify.sh quick` and
  `verify.sh package` exit 0 plain green (manifest 141 files, syntax 235
  Python / 8 Bash / 14 JSON, no secrets); focused suites 51 + 106 + 7 browser
  + 202 + 56 + 88 + 49 + 58 OK; sweep suites 141 + 240 + 166 + 147 + 112 + 49
  OK; `git diff --check` clean. Documented unrelated pre-existing environment
  effects (`test_setup_ui` opencode-on-PATH, combined-process `test_vibe_paths`
  path leakage) are recorded in `docs/features/GH-397.md` and
  `docs/known-issues.md`.
- **Limits:** Shell/Git execution was denied in this review session, so I could
  not independently rerun tests, recompute SHA-256/size fields in
  `docs/import-manifest.json`, or enumerate changed files via `git diff`;
  inspection used read/grep against the scratch baseline, and execution
  evidence is the supplied check output rather than independently reproduced
  runs.

Verdict: PASS
