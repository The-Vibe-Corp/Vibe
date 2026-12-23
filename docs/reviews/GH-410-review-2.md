# GH-410 Independent Review — Round 2

- **Reviewer:** independent read-only reviewer
- **Date:** 2026-12-22
- **Scope:** round-2 delta against starting commit `e47f088` — the five changes addressing the two Minor suggestions in `docs/reviews/GH-410-review-1.md`; the rest of the package was not re-audited.

## Summary

Both round-1 Minor suggestions are resolved without regressions. The in-flight gate in `nvDemoTourNext()` is minimal and uses the same `hidden` attribute that `nvDemoTourBuild()`, `nvDemoTourReveal()`, and the `vibe:langchange` rebuild use to hide/unhide stations; it does not touch `tour.step`, `tour.cancel`, or the navigation poll, so an ignored in-flight click still lets stop 6 reveal and a post-reveal click still closes the tour. Stops 1–5 advance through the unchanged `nvDemoTourGo(tour.step + 1)` branch. The new browser case pins the contract deterministically through the DOM attribute `nvDemoStepReady()` actually reads, with a red run before the code fix and a green run after; docs and the manifest entry are accurate. No Critical, High, or Medium findings; no new suggestions.

**Finding counts:** Critical 0 · High 0 · Medium 0 · Minor 0

| Round-2 change | Implementation location | Verification evidence |
|---|---|---|
| 1. In-flight finish gate (`last` node `hidden` check + German comment; navigation untouched) | `bin/web/nova-demo.js:521-533` (`nvDemoTourNext`); interacts with `nvDemoTourGo`:488-506, `nvDemoTourReveal`:392-409, `nvDemoTourBuild`:372-390, `vibe:langchange`:566-570 | Static check of all rebuild/reveal paths: `nvDemoTourBuild()` recreates nodes with `hidden`; `nvDemoTourReveal()` removes it only for the revealed station; `nvDemoTourGo(6)` hides all nodes until poll/reveal (or 20 s fallback); `tour.visited[6]` still calls reveal synchronously; language change rebuilds and reveals synchronously. Gate returns before `nvDemoTourClose()` and before any `tour.cancel` change. Supplied red run (`AssertionError: … vorzeitiger Abschluss im In-flight-Fenster`) and green 3-case bundle (`Ran 3 tests in 17.730s — OK`), original 2-case bundle (`Ran 2 tests in 16.689s — OK`) |
| 2. New browser case pinning the in-flight contract | `tests/browser/test_demo_ui.py:623-730` (`test_second_primary_click_while_navigating_to_stop_six_does_not_close_the_tour`); helper `end_tour_via_primary_button`:365-394 unchanged from round 1; no prior assertions weakened (`git diff e47f088 -- tests/browser/test_demo_ui.py` is purely additive after round-1 replacements) | Asserts `data-nv-view='settings'` before blocking (proves the sync point is effective), enters the in-flight state (step 5 and 6 both hidden, tour visible), holds it across 300 ms / ~3 poll cycles, dispatches the second click via `node.click()` on the real button (wired by `el()` `addEventListener('click', …)` in `bin/web/nova-core-base.js:72-75`), asserts the tour stays open, then restores the attribute and asserts stop 6 reveals, progress `Station 6 von 6`, enabled *Tour beenden*, close via `primary.click()`, and `assert_clean_page()`. Supplied red-before/green-after runs; 4-case bundle and `verify.sh quick` green |
| 3. Known-issues Impact sentence corrected | `docs/known-issues.md:344-347` | Escape claim removed; remaining claims verified in `bin/web/nova-setup.js`: `×` calls `nvTutorialClose()` (`:838-842`), `nvTutorialStart()` calls `nvTutorialClose()` before replacing the open tutorial (`:835`); line references `:809`, `:850-857`, `:838-843` match the code |
| 4. Feature doc implementation bullet and 5-row verification table | `docs/features/GH-410.md:28-35` (new bullet), `:48-54` (5 rows) | Bullet matches `nvDemoTourGo`/`nvDemoTourNext` behavior; table rows match the supplied 4-case, 3-case, `test_documentation_contract` (16 OK), `test_ui_language_consistency` (30 OK), and `verify.sh quick` (Exit 0, 141 manifest files OK) results |
| 5. Manifest hash/bytes refreshed; GH-410 `aenderungen` entry unchanged | `docs/import-manifest.json:3748-3752` (`bytes: 27974`, `sha256: 0b69cc830d830ac955ace6e1bf68569fc9da8f17c51c817cba31e470e6194322`); entry `:3-17` | Byte count independently confirmed from the diff delta: `27487 + (630 added − 143 removed) = 27974`; supplied `verify.sh quick` green (manifest 141 files OK) validates the SHA-256; `git diff e47f088 -- docs/import-manifest.json` shows only the new GH-410 entry and the two refreshed fields |

## Findings

### Required fixes

None.

### Optional suggestions (Minor)

None.

## Verification limits

This was a read-only review: no tests or checks were executed by the reviewer; all test/check results cited above are supplied tester evidence, cross-checked against the diff and code. Shell access was limited to Git read commands, so the SHA-256 of `bin/web/nova-demo.js` was not independently recomputed here (it is covered by the supplied green `verify.sh quick` manifest check); the byte count was independently derived from the Git diff delta. Runtime DOM/JS behavior was assessed by static inspection plus the supplied red/green browser runs. Scope remains GH-410 only (`git status --short` and `git diff --numstat e47f088`: 7 modified files + untracked `docs/features/GH-410.md` and review reports; no unrelated changes).

Verdict: PASS
