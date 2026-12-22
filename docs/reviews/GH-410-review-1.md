# GH-410 Independent Review

- **Reviewer:** independent read-only reviewer
- **Date:** 2026-12-22
- **Scope:** full working-tree diff against starting commit `e47f088` (7 modified files + new `docs/features/GH-410.md`; nothing committed). Verified with `git status --short`, `git diff e47f088`, and `git diff --numstat e47f088`.

## Summary

The implementation fulfils the ticket expectation and the decided design: on stop 6 the existing `[data-nv-tour-next]` `<button>` stays enabled, is relabelled *Tour beenden* / *End tour* on every render (including language changes), and calls `nvDemoTourClose()`. Replaced stop-6 assertions encode the fixed contract rather than weakening coverage. JS logic, i18n tables, CSS overflow handling, docs, manifest entry, and scope were checked; no Critical, High, or Medium findings remain. Two non-blocking Minor documentation/edge-case suggestions are recorded.

**Finding counts:** Critical 0 · High 0 · Medium 0 · Minor 2 (suggestions)

## Acceptance criteria

| Criterion | Implementation location | Verification evidence |
|---|---|---|
| Last stop offers a labelled finish via the existing primary button (enabled, *Tour beenden* / *End tour*) instead of a disabled *Weiter* | `bin/web/nova-demo.js:404-408` (`nvDemoTourReveal`), `:593` (en), `:641` (de); button created at `:361-363` as `type: 'button'` | `tests/browser/test_demo_ui.py:365-394` (`end_tour_via_primary_button`: asserts enabled, exact label, hides `[data-nv-tour]`), invoked at `:588` (DE) and `:620` (EN); supplied red run (`2 failures`, `AssertionError: False is not true : Der Primärknopf auf Station 6 ist deaktiviert`) and green 4-case run |
| Clicking primary button on last stop closes the tour with the same effect as `nvDemoTourClose()` | `bin/web/nova-demo.js:521-529` (`nvDemoTourNext`), `:537-542` (`nvDemoTourClose`: `active=false`, `cancel+=1`, `root.hidden=true`) | Helper asserts `[data-nv-tour]` hidden after primary click; `×` path still covered by `tests/browser/test_demo_ui.py:437` in `test_de_create_tour_disabled_actions_and_remove` (green in 4-case bundle) |
| Stops 1–5, *Zurück*, progress, glossary, assistant preview, `×` unchanged | Diff in `bin/web/nova-demo.js` limited to `nvDemoTourReveal`, `nvDemoTourNext`, and the two i18n tables | `tests/browser/test_demo_ui.py:373-382` verifies 6→5 via *Zurück*, 5→6 via *Weiter*, and progress `6`; `test_de_create_tour_disabled_actions_and_remove` and station-6 cases cover progress, glossaries, preview, and `×`; green 4-case run |
| Label derived on every render and on `vibe:langchange`; i18n complete in both tables | `bin/web/nova-demo.js:392-409`, `:562-566`, `:569-667`; `setTx` stores `__i18n`/`__i18nOwn` (`bin/web/nova-core-base.js:101-115`) used by `retranslateDOM` (`bin/web/nova-core-shell.js:729-749`) | Exact DE/EN labels asserted in browser tests; supplied `tests.unit.test_ui_language_consistency` 30 OK and `bash scripts/verify.sh quick` green |
| No adverse consequence of `tour.cancel += 1` on a legitimate finish | `tour.cancel` consumed only in `nvDemoTourNavigate` poll (`:471`) and `nvDemoTourGo` callback (`:502`) to invalidate stale in-flight navigation; when finishing on revealed stop 6 no poll is in flight, so effect matches the `×` path | Static inspection of both consumers; tour close via `NV.demo.close()` unchanged (`:544-557`) |
| Button remains a real `<button>`; no overflow at 390 px with longer label | `bin/web/nova-demo.js:361-363`; `.nv-tour-actions`/`.nv-btn` wrap rules in `bin/web/nova.css:4078-4090`, `:4105-4114` | `tests/browser/test_demo_ui.py:722-794` walks all six stations in DE and EN at 390×844 checking `[data-nv-tour] button` bounds and `scrollWidth`; green in 4-case bundle |
| No other tour-like component left inconsistent beyond the documented known issue | Only other tour component is the setup tutorial in `bin/web/nova-setup.js:794-873` (`active.next.disabled` at `:809`, guard at `:854`, `×` at `:838-842`) | Recorded accurately in `docs/known-issues.md:333-356` with correct line references and topic labels (`NV_TUTORIAL_TOPICS`, `:694-745`); repo-wide search found no other tour/next-step component |
| Docs accuracy and manifest completeness/hash | `docs/features/GH-410.md`, `docs/features/README.md:241`, `docs/features/current/ui-shell.md:218-224`, `docs/handbuch.md:213`, `docs/import-manifest.json:2-17`, `:3746-3752` | All statements match code and supplied check outputs; `aenderungen` entry lists all 8 changed files; byte count `27700` exactly matches `27487` + diff delta (`+356 -143 = +213`); supplied `verify.sh quick` green (manifest 141 files OK), `test_documentation_contract` 16 OK |
| Scope limited to ticket files; no secrets/temp artifacts | `git status --short`, `git diff --numstat e47f088` | Exactly 8 files (7 modified + `docs/features/GH-410.md`), all GH-410 related; no secrets or temporary files in diff |

## Findings

### Required fixes

None.

### Optional suggestions (Minor)

1. **Premature finish during in-flight navigation to stop 6** — `bin/web/nova-demo.js:488-506` and `:521-529`. **Evidence:** `nvDemoTourGo(6)` sets `tour.step = 6` before the step is revealed; while all step nodes are hidden and navigation is polling (up to the 20 s fallback), the primary button still reads *Weiter*, but `nvDemoTourNext()` treats `tour.step >= 6` as the last stop and calls `nvDemoTourClose()`. **Consequence:** an impatient click during that window can close the tour before stop 6 is ever displayed (previously a no-op). **Recommended correction:** gate the finish branch on the last step actually being revealed (e.g. check `!tour.nodes[NV_DEMO_TOUR_STEPS.length - 1].hidden`) or advance `tour.step` only in `nvDemoTourReveal()`.

2. **Inaccurate Escape/close claim in known-issues entry** — `docs/known-issues.md:344-347`. **Evidence:** the entry states "the `×` control and the Escape/close path still end the tutorial", but `nvTutorialClose()` is wired only to `[data-nv-tutorial-close]` and to `nvTutorialStart()` (`bin/web/nova-setup.js:835`, `:838-842`, `:873`); the Escape handlers in `nova-core-shell.js:298-301` and `:828-836` close the bell/sidebar, not the tutorial. **Consequence:** documentation overstates the ways a user can exit a setup tutorial. **Recommended correction:** remove "and the Escape/close path", leaving only the `×` control (and starting another tutorial).

## Verification limits

The reviewer did not execute tests or checks (read-only role). Check results are supplied tester evidence, sanity-checked against the diff; the green `verify.sh quick` (Exit 0, 141 manifest files OK) covers manifest integrity including the SHA-256 of `bin/web/nova-demo.js`, but the hash was not independently recomputed here because shell access was restricted to Git read commands; the byte count was independently confirmed from the diff delta. Runtime JS/CSS behavior was assessed by static inspection plus the supplied browser test results.

Verdict: PASS
