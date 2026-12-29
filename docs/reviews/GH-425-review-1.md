# GH-425 Review — Round 1

Reviewer: independent read-only review (agent `code-reviewer`; configured `reviewer` model was unavailable in this environment). Change set: working tree relative to starting commit `28e6d81` on branch `feature/m0p/gh-425`.

## Summary

Review of GH-425 (Finding 18) against starting commit `28e6d81`. All four acceptance criteria are implemented with matching unit and browser coverage, living docs, and updated import manifest. No Critical, High, or Medium findings.

**Finding counts:** Critical 0, High 0, Medium 0, Minor 0 (1 optional suggestion below).

## Acceptance criteria

**(a) Question header counter matches visible question state — PASS.**
`bin/web/nova-core-shell.js:605-606,654-705,712-724` adds `questionsGeneration` and `questionsReloadPending`: `NV.questions.remove()` bumps the generation, updates `questionsState.list`, header counter, banner and bell via `updateQuestionUI()`/`renderBell()`, and triggers a reload; an in-flight `GET /api/questions` from an older generation is discarded instead of restoring answered questions. Verified by `tests/browser/test_questions_ui.py` (`F34QuestionsStalePollRaceTest`: stale poll in inbox and activity views, asserting counter, banner, bell, inbox cards, and `NV.questions.count`).

**(b) Run actions only appear when sensible or explain themselves — PASS.**
`bin/web/nova-project.js:65,166-170,341-344`, `bin/web/nova-project-core.js:379-383`, `bin/web/i18n.js:66,72` give the pause and start buttons state-aware titles (pause effect on next run; *Starts a new run* vs *A run is already active*). `bin/web/nova-output.js:288-291,447-470,848,904` keeps Stop/Continue mutually exclusive and makes the Continue hint depend on run state, including `failed`; German and English translations are registered. Verified by `tests/browser/test_project_ui.py` (`RunActionHintsTest`, 9 cases incl. failed state, de/en) and `tests/browser/test_output_ui.py` (`ControlsTest`, incl. `failed` and English hint).

**(c) Overview and output show the same session/package state — PASS.**
`src/vibe/vibe_web.py:2017-2032` stops dropping unassigned sessions from the flat `sessions` list while keeping `packages` limited to stored assignments; `bin/web/nova-project.js:479-580` and `bin/web/i18n-en-1.js:320` group them under *Ohne Arbeitspaket*/*No package* and show *Keine Sitzungen vorhanden* only when no sessions exist. `src/vibe/vibe_packages.py:1570-1635,1727-1738` and `src/vibe/vibe_runner.py:1297,2994` maintain a best-effort `closed-pending.json` marker, and `bin/web/nova-project.js:382-430` labels the last overview package *Geschlossen*/*Closed* accordingly instead of *Bereit*. `bin/web/nova-project-core.js:355-395` plus soft render in `bin/web/nova-project.js:28,225-230,669-678` re-render the Work view on any run-state change. Verified by `tests/unit/test_sessions_api.py`, `tests/unit/test_work_packages.py`, `tests/unit/test_runner_package_phases.py`, `tests/browser/test_project_ui.py` (`OverviewTest`, `SessionGroupingUiTest`), and `tests/browser/test_work_ui.py`.

**(d) German language remnants removed — PASS.**
Root cause (missing German identity keys falling back to `DEFAULT_LANG='en'` in `bin/web/i18n-core.js:31-36`) fixed in `bin/web/i18n-de-1.js:14` and `bin/web/i18n-de-2.js:384-386,492-494`, covering all five reported strings plus related ones; English translations live in `i18n-en-1.js`/`i18n-en-2.js`. Verified by `tests/unit/test_i18n_coverage.py` (`GermanRemnantIdentityCoverageTest`). No reported English source strings remain in `bin/web/nova-*.js`.

## Required fixes

None.

## Optional suggestions (non-blocking)

- `questionsGeneration` protects only the answering tab; another browser tab answering a question can still show the old counter until the next 5 s poll. Documenting that scope in `docs/features/GH-425.md` or cross-tab sync would be a future enhancement, not a ticket gap.

## Reviewed change set and verification limits

Inspected the complete `git status --short` change set relative to `28e6d81`: 23 modified files plus untracked `docs/features/GH-425.md` (the handoff mentioned 25 modified files; actual status shows 23 M + 1 ??), including `docs/import-manifest.json`. One existing assertion in `tests/browser/test_output_ui.py` was updated to the intended new Continue hint; no checks were weakened. Supplied check evidence (`verify.sh quick` Exit 0, 141 manifest files, 277 unit and 24 browser tests, manifest script OK) is plausible given the manifest entries/hashes and added tests, but was not rerun; this review was read-only and did not execute browser or unit suites.

Verdict: PASS
