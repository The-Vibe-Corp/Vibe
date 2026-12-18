# B15 Review — independent review (round 1)

**Package:** B15 — „Go to check commands" ohne Wirkung (bug, P2)
**Start commit:** `ed244ec` (clean); branch `feature/m0p/b15`
**Reviewer:** independent code-reviewer subagent (read-only)
**Change set reviewed:** modified `bin/web/nova-project-verify.js`,
`tests/browser/test_verify_scripts_ui.py`, `docs/import-manifest.json`,
`docs/features/README.md`, `docs/features/current/verification.md`,
`docs/handbuch.md`; new `docs/features/B15.md`,
`docs/reviews/B15-test-agent-report.md`.

## Summary

The fix replaces the fixed 60 ms timeout in `nvpVerifyGoto` with a bounded
poll (50 ms / 10 s) for the actually rendered verification section, then
scrolls it into view and opens the first (Quick check) editor via
`edit.click()`. The two browser tests encode the agreed interpretation
(section at top of viewport **and** Quick-check editor open) from the
overview card and from the settings warning. Implementation, tests, manifest,
and docs are internally consistent and cover the acceptance criterion.

**Finding counts:** Critical 0 · High 0 · Medium 0 · Minor 3 (suggestions only).

## Scope note / verification limits

- `shell` and Git execution were permission-denied for this reviewer. The diff
  was established by comparing the worktree to the provided scratch baseline
  (`vibe-B15-m27a_lk3-baseline`) with `read`/`grep`/`glob`. No files were
  changed and no tests were re-run by the reviewer.
- Manifest hash/size were **not** recomputed by the reviewer. Evidence:
  supplied `verify.sh quick` output
  `OK: 137 Dateien stimmen mit docs/import-manifest.json überein.`;
  `scripts/check-import-manifest.py:121-129` confirms this check compares
  both `bytes` and `sha256`. Baseline recorded `bytes 23730 / sha f33f2b14…`,
  current `bytes 24409 / sha ca5bd238…`
  (`docs/import-manifest.json:3373-3377`) — consistent with the code delta.
- Full gate was **not** green on the final state: `verify.sh full` without
  flags → Exit 6 (worktree `.vibe/project.env` lacks `VERIFY_TESTS`); with
  documented overrides → Exit 7 (baseline-known `test_bazzite_starter` plus a
  doc-only absolute-path regression in `tests.unit.test_release`, corrected
  and focused-reverified green, no re-run). Per `AGENTS.md` ("A failed `full`
  is not itself a reason to repeat it… after a change with broad or unclear
  impact"), not re-running after a doc-only fix is rule-consistent;
  orchestrator decides on any rerun. This is recorded as a limit, not a
  blocker, because the ticket's acceptance criterion is a browser test, which
  is supplied as green.

## Findings

### Required fixes (Critical / High / Medium)

None.

### Optional suggestions (Minor)

1. **Silent deadline path.** `bin/web/nova-project-verify.js:65-66`: if the
   verification section never becomes visible within 10 s, the handler clears
   `nvpVerifyGotoPending` and returns with no user-visible feedback. A toast
   or log would aid diagnosis of failed data loads. Non-blocking; not part of
   the ticket.
2. **Fixture-viewport-bound geometry assertion.**
   `tests/browser/test_verify_scripts_ui.py:220-221` asserts `top` in
   `[-50,150)` px and `scrollY > 0`; this is explicitly documented for the
   1400×1000 fixture (`docs/reviews/B15-test-agent-report.md:108-109`). An
   assertion based on a stable attribute or relative-position change would be
   more portable across viewports, but the current bounds are justified and
   not weakened.
3. **Stale "current as of" stamp.** `docs/features/current/verification.md:3`
   still reads `Status: current as of 2026-11-25 …` although this living doc
   was updated for B15 (2026-12-17/18). Bumping the date would keep the doc
   self-consistent.

## Acceptance criteria

| # | Criterion | Status | Evidence |
|---|-----------|--------|----------|
| 1 | After clicking "Go to check commands", the verification section is visible (browser test) | **PASS** | `tests/browser/test_verify_scripts_ui.py:255-291` (overview) and `:293-326` (settings) click via `evaluate("node=>node.click()")` to avoid Playwright auto-scroll, then `_assert_verify_goto_opened_quick_editor()` (`:207-253`) asserts section `is_visible()`, `top ∈ [-50,150)`, `scrollY > 0`. Supplied green run: 5 tests OK. |
| 2 | Coordinator decision: section at viewport top **and** `aside[data-nv-editview]` with `[data-nv-verify-editor]` for Quick check open; both buttons share the handler | **PASS** | `nova-project-verify.js:44-79` (handler), `:348` (settings button), `nova-project.js:381-383` (overview button, unchanged from baseline — both bind `nvpVerifyGoto`); helper asserts editor visible and `VERIFY_QUICK` in `aside.inner_text()` (`:225-253`). |
| 3 | Robustness: tab/data-load race, pending guard, repeat clicks, deadline, no hang, missing section, already-in-settings case | **PASS** | `nova-project-verify.js:48-79`: section polled until it has client rects (panel is unhidden only after data load — `nova-project.js:585`), 50 ms/10 s bound, pending set/cleared on both success and deadline, missing-section path returns without error. `NV.navigate` is `location.hash = hash` (`nova-core-shell.js:36`), so clicking the settings tab while already there is a no-op (no re-render race). The edit aside is a persistent shell element (`nova-widgets.js:584-650`), not inside `#nv-main`, so re-renders do not remove the opened panel. |
| 4 | Docs/manifest correct and consistent (English living doc, manifest bytes/hash, index entry, no personal paths/secrets, no false claims) | **PASS** | English `docs/features/B15.md` and `current/verification.md:54-57,84`; German `docs/handbuch.md:355-357`; index entries `docs/features/README.md:145` and `verification.md:84`; manifest work-package entry `docs/import-manifest.json:2-17` lists all changed/new files; no `/home/vibe` in new docs (grep clean); doc claims match code (poll, pending, both handlers, red/green evidence). |

## Checked points from the brief

- **Race / data load:** correct — polling on `getClientRects().length`, not a
  fixed delay; matches the async unhide of `panels.settings`.
- **Pending flag / multi-click / deadline / no hang:** correct; flag released
  on success and at deadline; 200 polling iterations max; no exception thrown
  on missing section.
- **Already in settings tab:** covered by
  `test_verify_goto_in_settings_scrolls_to_verification_and_opens_quick_editor`;
  same-hash navigation is a no-op, so no spurious re-render.
- **Test quality:** assertions test observable behavior (geometry, visibility,
  editor content); no auto-scroll masking (`node.click()` via `evaluate`);
  bounded 10 s poll; clean per-test fixture; `assert_clean_page()` verifies no
  JS errors; preconditions (`scrollY = 0`, no editor) asserted before click.
  Red-phase evidence in `B15-test-agent-report.md:39-82` shows both new tests
  failed only on `editorVisible: False`, with scroll already working — i.e.
  the tests genuinely target the fixed defect.
- **Opening Quick editor from overview:** acceptable and documented
  (`B15.md:36-41`, `current/verification.md:54-57`, `handbuch.md:355-357`);
  matches attachment `39_edit_verify.png`.
- **No weakened checks / gates:** no threshold, baseline, or permission
  changes found; red→green difference is the intended editor panel, with only
  the geometrically justified -50 px lower bound (documented, not a weakening
  of the "scrolled to top" condition).

Verdict: PASS
