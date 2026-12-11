# Independent Review — GH-292 (ON-4: Entwicklungsordner, erstes Projekt, erstes Arbeitspaket)

## Summary

I inspected the complete uncommitted change set against the supplied starting commit `eccd4c1b65a89dcd0ab6192a4bc41bc053a7b07b`, using the writable baseline copy at `vibe-GH-292-hb4nvuqu-baseline` for file-by-file comparison (Git commands were not permitted in this session). All 14 modified and 3 new files were read, including the backend API contracts, all three frontend modules, CSS, tests, handbook, import manifest, and feature record.

**Finding counts:** Critical 0 · High 0 · Medium 0 · Low 0 · Optional 3 (non-blocking).

## Acceptance criteria

| # | Criterion | Status | Implementation / verification evidence |
|---|---|---|---|
| 1 | New user reaches a started run without terminal/config file | **PASS** | `bin/web/nova-setup.js:630-646` (run button + three explanatory sentences), `:1801-1844` (`startRun` → `POST /api/run` → `#/project/<name>/output`); project creation → F9 assistant at `:2142-2147`; `tests/browser/test_setup_on4_ui.py:401-446` stubs `POST /api/run`, asserts request body `name`, navigation to output and the three phases. Supplied browser run: 31 tests OK. |
| 2 | Folder step changes/deletes no project files (checksum test) | **PASS** | `src/vibe/vibe_projects.py:424-451` (`root_add` only validates and appends to config), `:473-478` (`roots_save` writes only `vibe.json` in the data area); `tests/unit/test_onboarding_api.py:180-205` and `tests/browser/test_setup_on4_ui.py:153-188` compare SHA-256 of all files before/after add/scan/remove. |
| 3 | Without verification config the run does not start and the message names the setting | **PASS** | `src/vibe/vibe_web.py:2890-2902` returns HTTP 400 `verify_not_configured` naming `.vibe/project.env`, `VERIFY_PACKAGE`, `VERIFY_FULL`; `tests/unit/test_run_control.py:4359-4383` asserts no tmux session created; `tests/browser/test_setup_on4_ui.py:368-399` asserts no `POST /api/run` and that the message names both variables; client precheck at `bin/web/nova-setup.js:1797-1799, 1815-1817, 1827-1830` plus settings link at `:1779-1783`. |

### Ticket-scope checks (all supported)

- **Stable root errors:** `RootPathError` with codes `path_required`, `path_too_broad`, `path_not_found`, `workspace_not_removable` (`src/vibe/vibe_projects.py:52-58, 424-470`), mapped to `error.code` + `params.path` in `src/vibe/vibe_web.py:2404-2440`; dispatcher envelope preserves specific codes (`vibe_web.py:1646-1652`). Tests: `tests/unit/test_onboarding_api.py:77-205`.
- **Project creation errors:** `name_required`, `name_invalid`, `type_unknown`, `project_exists` pre-validation in `vibe_web.py:2371-2388`; tests `test_onboarding_api.py:208-273`.
- **Concurrent ticket IDs:** 8 parallel adds assert AP1..AP8 and store contents (`tests/unit/test_onboarding_api.py:276-324`); ID allocation is inside a single `add`/`_create` transaction (`src/vibe/vibe_tickets.py:573-623`).
- **Package step:** non-draft tickets counted across projects (`src/vibe/vibe_setup.py:362-392`), tested in `tests/unit/test_setup.py:581-649`.
- **F9 progress `{{n}}/6 Pflichtschritte`:** `bin/web/nova-project-status.js:169-182` filters `step.required` (six required entries confirmed in `src/vibe/vibe_guide.py:60-116`); DE/EN maps at `nova-project-status.js:775, 786`; browser assertion `tests/browser/test_project_ui.py:2771-2901`.
- **Output phases:** `bin/web/nova-output.js:305-324`, translations at `:755-762` (de) and `:809-816` (en).
- **i18n:** new DE/EN pairs for all ON-4 strings (`bin/web/nova-setup.js:2777-2854` en, `:2862-3110` de); new message/template tables at `:170-247`; parity and placeholder tests `tests/unit/test_setup_i18n.py:148-507`; no sign of weakened assertions — tests were added, not relaxed.
- **Accessibility:** labelled fields with `aria-describedby`, `aria-invalid`, `role=status/alert`, live regions (`nova-setup.js:1930-1950, 2056-2071, 2225-2233, 1771-1789`); 390 px wrapping in `bin/web/nova.css:3118-3234`, exercised in `test_setup_on4_ui.py:123-151, 456-501`.
- **Security:** all three new/changed POST routes keep default `envelope` and no `public=True` (`vibe_web.py:1372, 1378, 1380`); token check at `:1629`, Host/Origin/Sec-Fetch-Site guard at `:1505-1518` — unchanged. OS example paths use placeholder `user` (`nova-setup.js:513-519`); no personal paths, tokens or secrets found; no new external links introduced.
- **Documentation:** `docs/features/GH-292.md`, German handbook sections `docs/handbuch.md:139-153`, and a GH-292 work-package entry with refreshed file hashes in `docs/import-manifest.json:2764-2775` (supplied `quick` reports 117 files matching).

## Findings

### Required fixes
None.

### Optional suggestions (non-blocking)

1. **Stale comment in i18n test** — `tests/unit/test_setup_i18n.py:279-285` still states "Die GH-292-Tabellen sind noch nicht im Frontend angelegt", while the tables now exist at `bin/web/nova-setup.js:170-247` and are covered by `test_gh292_message_and_template_tables_are_bilingual` (`:460-507`). Suggest updating the comment so future readers do not infer the check is a no-op.
2. **Name-rule mismatch UI vs API** — the UI enforces `/^[a-z0-9][a-z0-9-]*$/` (`bin/web/nova-setup.js:2044`) and the handbook documents a–z/0-9/- (`docs/handbuch.md:145`), but `POST /api/new` pre-validation accepts underscore via `[a-z0-9][a-z0-9_-]*` (`src/vibe/vibe_web.py:2376`, matching legacy `NAME_RE`). This is consistent with CLI behaviour, so it is not a defect; consider aligning the API contract or documenting underscore explicitly.
3. **Trillium documentation status** — `AGENTS.md:38` requires a German Trillium page per work package. Read-only search of the knowledge base found pages for GH-289/290/291 but none for GH-292 (queries `GH-292`, `ON-4 Entwicklungsordner`, `Erstes Arbeitspaket Einrichtung`). Repository documentation is complete, so this is not a code defect; the coordinator should create/verify the German page before handoff.

## Verification limits

- No tests were run by me; the shell tool was denied in this session. All test results cited above are **supplied check output**, not my own runs: `quick` exit 0, `full` exit 0 with `BASELINE-OK` (`VERIFY_RESULT: mode=full tests=3673 failed_modules=8 baseline_ok=1 env=head_of_vibe`, eight documented baseline modules), focused unit 38 + 320 + 12 OK, browser 31 + 36 OK.
- Diff comparison used the `<worktree>-baseline` copy, not `git diff`; content matches the stated starting commit's committed state as far as the baseline copy represents it.
- Code-janitor could not run (configured model `opencode/flint-40b-free` unavailable), as reported.
- Trillium was queried read-only only; no page was created or modified by the reviewer.

Verdict: PASS
