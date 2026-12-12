# GH-317 Independent Review — Report

**Reviewed change set:** branch `feature/m0p/gh-317`, HEAD diff against start commit `444088b` (5 modified + 1 new file: `bin/web/nova-setup.js`, `bin/web/nova.css`, `docs/handbuch.md`, `docs/import-manifest.json`, `tests/browser/test_setup_on4_ui.py`, `docs/features/GH-317.md`). The complete diff and the new file were read directly.

## Summary

The implementation correctly removes the jump to `#/project/<name>/assistant`, adds the optional project guide in the project step, and wires save/skip to the package step with translated status output. Browser tests assert observable behavior and the supplied red run confirms they fail on the old behavior. One Medium behavioral defect was found in the interaction with shared `syncOnce`/`loadMeta` state: when a project is created while other projects already exist, the newly created project can lose the "selected project" role before the guide is shown, so the following package step targets a different project.

**Finding counts:** Critical 0 · High 0 · Medium 1 · Low 0 · Optional 2

## Acceptance criteria

| # | Criterion | Status | Location / evidence |
|---|---|---|---|
| 1 | After creation stay in `#/setup`, no jump to project assistant | PASS | `nova-setup.js:3238-3249` (old `NV.navigate` replaced). Test `test_project_creation_stays_in_setup_and_shows_guide_fields` asserts `#/setup` and absence of `#/project/`. |
| 2 | Project step shows 8 textareas keyed by step id, save/skip/status | PASS | `nova-setup.js:2991-3061`, `3064-3087`; server IDs confirmed in `vibe_guide.py:55-111`. Test asserts count=8, exact ID set, `tagName == textarea`, presence of save/skip/status. |
| 3 | Save POSTs `/api/guide {action:'save', answers}`, writes SPEC.md, selects package step | PASS | `nova-setup.js:3089-3130`. Test `test_project_guide_save_writes_spec_and_continues_to_package` asserts POST payload (`action`, all 8 answers), SPEC.md contents, `#/setup/package` and `aria-selected` on the package tab. |
| 4 | Skip posts nothing, writes nothing, selects package step | PASS | `nova-setup.js:3132-3137`. Test `test_project_guide_skip_writes_nothing_and_continues_to_package` asserts `guide_posts == []`, no SPEC.md, package step selected. |
| 5 | Genuinely optional/skippable; remaining onboarding steps not skipped | PASS | Skip enabled unless busy (`3045`); both paths call `selectStep('package', false, true)`; no `NV.navigate` remains on this path. |
| 6 | Errors visible; stale token / 403 paths | PASS (with note) | Status line `role=status`/`aria-live=polite` (`3027-3034`); load/save errors rendered (`3077-3083`, `3105-3117`). 403/stale early returns match the established pattern elsewhere in the file (e.g. `3254`, `3620`), so no new regression. |
| 7 | DE/EN translations, matching placeholders | PASS (literal keys) | `nova-setup.js:3992-4002` / `4299-4309`; all `{{title}}`, `{{message}}` placeholders identical in both languages. Supplied i18n unit run: 16 tests OK. See Optional A for server-provided strings. |
| 8 | Accessibility and 390 px layout, CSS scope | PASS | Labels `for`/`id`, `aria-label` on textareas, button `type=button`; `.nv-project-guide*` selectors scoped (`nova.css:3266-3276`). Test `assert_no_horizontal_scroll` (`test_setup_on4_ui.py:87-101`) measured in both languages. |
| 9 | Documentation accuracy | PASS | `docs/handbuch.md` "Erstes Projekt" accurately describes the new flow; `docs/features/GH-317.md` is a short English delivery record. |
| 10 | Import manifest structure/entry | PASS (entry) / hash values NOT VERIFIED | New GH-317 entry present; byte deltas plausible (+8001 JS, +387 CSS). Recomputation of SHA-256/byte counts was blocked by shell permissions; relied on supplied `verify.sh quick` exit 0, which checks the manifest. |
| 11 | Test quality, no weakened assertions | PASS | Replaced test removed the old assistant-navigation expectation; new assertions are stricter (exact step IDs, POST payload, file contents). Supplied red run (3 cases fail on old behavior, 38.9 s) and green runs (4/19/28/16 tests, quick and full exit 0 with documented baseline) were provided; I did not re-run tests. |
| 12 | No regressions in shared `syncOnce`/`loadMeta`/`selectStep` | CHANGES REQUIRED | See Medium finding below. `selectStep` itself (`3556-3585`) remains idempotent and uses `replaceState`, so no double navigation. |

## Required fixes

**Medium — newly created project can lose selection when other projects already exist.**
`bin/web/nova-setup.js:3244` sets `selectedProject = value`, but `await syncOnce()` at `3247` calls `renderData()` → `updatePanel()` → `renderProjectPanel()` → `ensureSelectedProject()` (`2414-2422`) while the old `projects` array still lacks the new name. `ensureSelectedProject()` then replaces `selectedProject` with `names[0]`. `await loadMeta()` (`3248`, with `ensureSelectedProject()` at `2537`) sees that different project in `names` and keeps it. The guide itself still loads for `value` (closure), so save/skip work, but after `selectStep('package')` the package step and subsequent run operate on the wrong project — a wrong-project data write in the multi-project case. The first-run case is unaffected because `projects` is empty and `loadMeta()` reselects `names[0]` (the new project); the current tests only cover that case. This also contradicts the delivery record's claim at `docs/features/GH-317.md:15-17`.
**Correction:** set `selectedProject = value` after `await syncOnce(); await loadMeta();` (or otherwise guard `ensureSelectedProject` during the guide flow), and add a browser case that creates a second project from the setup step and asserts the package step targets the new project.

## Optional suggestions (non-blocking)

- **A.** Server-provided step titles, questions and help strings are passed through as data (`2992-2995`, `3013-3018`); there is no EN translation for e.g. `Produktziel`, `Decisions Locked`, so EN users see German labels in this section. This mirrors existing `nova-project-status.js:123-129` behavior, so it is not a new regression, but a server-side `lang` parameter or a shared title map would close the gap consistently.
- **B.** On successful save, `projectGuide = null` before `syncOnce()`/`loadMeta()` (`3121-3123`) causes a brief render of the empty create form before `selectStep('package')`; re-render the guide or defer clearing until the step switch. Also, `docs/features/GH-317.md:35-42` omits the green full-run result and links to related feature docs.

## Verification limits

Read-only review: no files edited, no tests re-run. Shell permissions allowed `git diff/status/branch/rev-parse` and direct reads/greps only; `sha256sum`/`wc`/`python3`/`grep` via shell were rejected, so the manifest's refreshed hashes and byte counts could not be independently recomputed. The supplied check outputs (red run, green module/i18n/quick/full runs) are treated as tester-supplied evidence, not as the reviewer's own observations.

Verdict: CHANGES REQUIRED
