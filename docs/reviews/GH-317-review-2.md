# GH-317 Focused Re-review — Round 2

**Scope:** read-only re-review of branch `feature/m0p/gh-317`, full change set vs start commit `444088b`. Verified via `git diff 444088b`, `git status`, and direct reads. No files edited; no tests run by me.

## Summary

The round-1 Medium finding is resolved. The single production change is a reordering of `selectedProject = value` in `createProject()` from before to after `await syncOnce(); await loadMeta();`, with an explanatory GH-317 comment. The new browser test directly exercises the regression scenario and would fail on the old ordering. No new Critical, High, Medium, or Low findings remain.

**Finding counts:** Critical 0 · High 0 · Medium 0 · Low 0 · Optional 2 (carry-over, acceptable to defer)

## Verification of the Medium finding

**Prior defect:** `nova-setup.js:3244` (old) assigned `selectedProject = value` before `syncOnce()`/`loadMeta()`, both of which call `ensureSelectedProject()` (`2414-2422`, `2537`) with the stale `projects` list and reset the selection to `names[0]`.

**Current code** (`bin/web/nova-setup.js:3241-3250`): `syncOnce()` and `loadMeta()` now run first; `selectedProject = value` is assigned only afterwards, immediately before `await loadProjectGuide(value)`. This guarantees the selection is written after the last `ensureSelectedProject()` call that uses the stale list.

Edge cases checked:
- **Guide-load path:** `loadProjectGuide()`'s `finally` calls `renderProjectPanel()` (`3085`), but `renderProjectPanel()` short-circuits on `if (projectGuide)` (`3140-3143`), so `ensureSelectedProject()` is never reached once the guide is loaded. The assignment is not undone.
- **Skip path:** `skipProjectGuide()` (`3132-3137`) only clears guide state and calls `selectStep('package', false, true)`; `renderPackagePanel()` (`3315-3328`) resolves `selectedProjectName()` against the freshly loaded `projects` and sets `[data-nv-package-project].value = projectName`. New project remains selected.
- **Save path:** `saveProjectGuide()` (`3119-3125`) re-runs `syncOnce()`/`loadMeta()` without reassigning, but by then `projects` already contains the new project from `createProject()`'s `loadMeta()`, so `ensureSelectedProject()` keeps `value`. No regression.
- **Background refresh** during the load window: `renderProjectPanel()` may run, but either `projectGuide` is already set (early return) or `projects` already contains the new name — either way `value` survives.

**New test** (`tests/browser/test_setup_on4_ui.py:856-899`, `test_project_guide_keeps_new_project_selected_for_package_step`): creates pre-existing `on4aaa-vorhanden`, asserts via `GET /api/projects` that it is `rows[0]`, creates `on4zz-guide-neu` through the UI, skips the guide, and asserts the package step's `[data-nv-package-project]` value equals the new name. This is an observable-behavior assertion that necessarily fails with the old ordering (supplied red run: `'on4zz-guide-neu' != 'on4aaa-vorhanden'`, 1 test, 3.772 s) and passes after the fix (supplied: 5 `ProjectStepUITest` cases OK). Precondition makes the regression deterministic rather than name-order-dependent by accident.

## Delta regressions

None found. `git diff` confirms the only production-logic change is the moved assignment plus comment; guide rendering, i18n entries, CSS, docs (other than manifest refresh) and shared helpers (`syncOnce`, `loadMeta`, `selectStep`, `ensureSelectedProject`) are unchanged. Working tree contains the same change set as round 1 plus the saved review file `docs/reviews/GH-317-review-1.md`.

## Manifest

`docs/import-manifest.json` refreshes `nova-setup.js` to `bytes: 196229`, `sha256: 1f388c5951d7411e4c1af45f6f522ea28c25c6043f4b83ace57556095aa7415b`. I could not recompute the digest myself (shell permits only limited `git` commands), but the supplied `bash scripts/verify.sh package` exit 0 with "134 manifest files OK" covers this gate.

## Optional suggestions — position

- **A. EN step titles/questions/help remain German** (`nova-setup.js:2992-2995`, `3013-3018`): **Acceptable to defer.** This mirrors the pre-existing `nova-project-status.js:123-129` behavior and is outside the contract's literal-`tr()`-key requirement; fixing it consistently is a separate cross-file task.
- **B. Brief empty-create-form render before package step; feature doc omits full-run evidence/links** (`nova-setup.js:3121-3123`, `docs/features/GH-317.md:35-42`): **Acceptable to defer.** Cosmetic/documentation completeness only; no behavioral or contract impact.

## Verification limits

No tests re-run by me (read-only role). Test outcomes and the manifest/package gate result are supplied evidence from the tester, not my own observations. The pre-fix full run (`tests=3981 failed_modules=3 baseline_ok=1`, documented `head_of_vibe` baseline) was not repeated after this narrow ordering change; per the task this was not authorized, and the delta is confined to one assignment whose behavior is covered by the new focused test.

Verdict: PASS
